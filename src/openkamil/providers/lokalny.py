"""Model na komputerze człowieka: Ollama albo LM Studio. Nic nie wychodzi do internetu i nie ma limitu dostawcy.

Kamil pracuje na nim tak samo jak na ChatGPT: rozmowę prowadzi ten sam program (Codex) z naszymi narzędziami, tylko
zamiast serwera OpenAI pyta serwer na 127.0.0.1. Nie ma logowania, więc „konto” to jeden działający program (Ollama albo
LM Studio), a jego stan to odpowiedź tego programu.

Według dokumentacji (Codex config-reference, Ollama i LM Studio „Responses API”, 12.2026); nie sprawdzone na żywo:
- własny dostawca w Codeksie: `model_provider` i `model_providers.<id>` z `wire_api="responses"`,
- Ollama ma `/v1/responses` od 0.13.3; w tym zapytaniu nie da się podać długości rozmowy, a domyślna (od 4 tys. tokenów)
  po cichu ucina początek, czyli zasady pracy. Dlatego Kamil dopisuje w Ollamie własny wpis modelu z ustawioną długością
  (`/api/create` z `from` i `num_ctx`; wagi są wspólne, nic się nie pobiera),
- modele „w chmurze” Ollamy (`remote_model`, `remote_host`) wysyłają rozmowę poza komputer, więc ich nie bierzemy.

Na własnym serwerze człowieka program z modelem działa na innym komputerze w jego sieci, pod adresem podanym wprost
(`adres_modelu.py`). Wszystko inne jest takie samo.
"""

from __future__ import annotations

import http.client
import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace

from openkamil import pamiec_procesow
from openkamil.zdania_serwera import tu

from . import opisy
from .accounts import Account
from .adres_modelu import Adres, Adresy, ZlyAdres, sprawdz
from .base import RunRequest, Status
from .codex import CodexAdapter
from .events import Event, error_event

log = logging.getLogger("openkamil.providers")

DOSTAWCA = "wlasny_lokalny"  # nazwa wpisu w konfiguracji Codexa; `ollama` i `lmstudio` są tam zastrzeżone
SERWER = "SERWER"  # plik w katalogu konta: który program (klucz z SERWERY)
MIN_OKNO = 32_000  # krócej nie mieszczą się zasady pracy, narzędzia i załączniki
DUZE_OKNO = 65_536
GB = 1024**3
_STAN = {"ollama": "/api/version", "lmstudio": "/api/v1/models"}  # pytanie, na które program odpowiada od razu
_WPIS = "openkamil-"  # początek nazw naszych wpisów w Ollamie
_MAX_ODPOWIEDZ = 8 * 1024 * 1024
MAX_SLUG = 120


@dataclass(frozen=True)
class Serwer:
    nazwa: str
    port: int
    wylaczony: str  # zdanie bez kropki, środkowa część wiadomości o przerwaniu
    wlacz: str  # co człowiek ma zrobić
    bez_modelu: str
    pobierz: str


SERWERY: dict[str, Serwer] = {
    "ollama": Serwer(
        "Ollama",
        11434,
        "program Ollama jest wyłączony",
        "Włącz program Ollama.",
        "w Ollamie nie ma modelu, który umie korzystać z narzędzi",
        "Pobierz w Ollamie model ze znaczkiem „tools” i spróbuj jeszcze raz.",
    ),
    "lmstudio": Serwer(
        "LM Studio",
        1234,
        "serwer w LM Studio jest wyłączony",
        "Otwórz LM Studio i włącz w nim serwer lokalny.",
        "w LM Studio nie ma modelu, który umie korzystać z narzędzi",
        "Pobierz w LM Studio model z obsługą narzędzi („tool use”) i spróbuj jeszcze raz.",
    ),
}


class BladLokalny(Exception):
    """Model na komputerze nie może teraz pracować. `powod`: zdanie bez kropki, `krok`: co zrobić."""

    def __init__(self, powod: str, krok: str = "", *, odpowiada: bool = False):
        super().__init__(powod)
        self.powod, self.krok, self.odpowiada = powod, krok, odpowiada

    @property
    def zdanie(self) -> str:
        return f"{self.powod[0].upper()}{self.powod[1:]}. {self.krok}".strip()


class WymagaHasla(BladLokalny):
    """Program odpowiada, ale jego serwer jest zamknięty hasłem."""


def pamiec() -> int | None:
    """Pamięć komputera w bajtach; None, gdy system jej nie podaje."""
    return pamiec_procesow.pamiec_dostepna()


def _liczba(x) -> int | None:
    return x if isinstance(x, int) and not isinstance(x, bool) and x > 0 else None


def _slownik(x) -> dict:
    return x if isinstance(x, dict) else {}


def _lista(x) -> list[dict]:
    return [e for e in x if isinstance(e, dict)] if isinstance(x, list) else []


@dataclass(frozen=True)
class Model:
    slug: str
    nazwa: str
    rozmiar: int | None = None
    max_okno: int | None = None
    dziala: str | None = None  # pod jaką nazwą model już działa (w Ollamie także nasz wpis)
    okno: int | None = None  # i z jaką długością rozmowy


def _wpis(slug: str) -> str:
    """Początek nazwy wpisu, który Kamil dopisuje w Ollamie dla tego modelu; dalej jest długość rozmowy („32k”)."""
    return f"{_WPIS}{re.sub(r'[^a-z0-9]+', '-', slug.lower()).strip('-')[:60]}-"


class LokalnyAdapter(CodexAdapter):
    name = "lokalny"
    robi_obrazy = False
    przyjmuje_obrazy = False
    # Jeden komputer liczy jedną odpowiedź naraz: dwa zlecenia obok siebie idą wolniej niż jedno po drugim.
    rownolegle_max = 1
    rownolegle = 1
    stderr_auth = re.compile(r"(?!)")  # logowania nie ma, więc żaden komunikat o nim nie dotyczy tego konta

    def __init__(self, store, executable: list[str] | None = None, porty: dict[str, int] | None = None):
        super().__init__(store, executable)
        self.porty = {k: s.port for k, s in SERWERY.items()} | (porty or {})
        self.adresy = Adresy(store.base)

    # --- rozmowa z programem na tym komputerze albo pod podanym adresem -----------------------
    def rozpoznaj(self, adres: Adres) -> tuple[str, Adres]:
        """Który program odpowiada pod adresem i jaki to dokładnie adres (z portem). `ZlyAdres`, gdy adres nie jest w
        sieci właściciela; `BladLokalny`, gdy nikt tam nie odpowiada."""
        sprawdz(adres)
        for serwer, s in SERWERY.items():
            pelny = replace(adres, port=adres.port or s.port)
            try:
                o = self._zapytaj(serwer, "GET", _STAN[serwer], adres=pelny)
            except WymagaHasla:
                raise
            except BladLokalny:
                continue
            if ("version" if serwer == "ollama" else "models") in o:
                return serwer, pelny
        raise BladLokalny(
            "pod tym adresem nie odpowiada ani Ollama, ani LM Studio",
            "Sprawdź, czy tamten komputer jest włączony, jego zapora przepuszcza ten port, a program przyjmuje połączenia "
            "z sieci (Ollama: OLLAMA_HOST=0.0.0.0, LM Studio: „Serve on Local Network”).",
        )

    def _nie_dziala(self, serwer: str) -> tuple[str, str]:
        """(powód, krok), gdy program milczy."""
        s = SERWERY[serwer]
        if self.adresy.get(serwer) is None:
            return s.wylaczony, s.wlacz
        return (
            f"program {s.nazwa} w podanym miejscu w sieci nie odpowiada",
            "Sprawdź, czy tamten komputer jest włączony, a program przyjmuje połączenia z sieci.",
        )

    def _za_stary(self, serwer: str) -> BladLokalny:
        n = SERWERY[serwer].nazwa
        powod = tu(f"program {n} na tym komputerze jest za stary")
        if self.adresy.get(serwer) is not None:
            powod = f"program {n} jest za stary"
        return BladLokalny(powod, f"Zaktualizuj program {n}.", odpowiada=True)

    def _zapytaj(
        self,
        serwer: str,
        metoda: str,
        sciezka: str,
        dane: dict | None = None,
        timeout: float = 4,
        *,
        adres: Adres | None = None,
    ) -> dict:
        """Zawsze wprost, bez ustawień pośrednika z systemu: rozmowa nie opuszcza komputera albo sieci właściciela."""
        s = SERWERY[serwer]
        a = adres or self.adresy.get(serwer)
        if a is None:
            p = http.client.HTTPConnection("127.0.0.1", self.porty[serwer], timeout=timeout)
        else:
            try:
                sprawdz(a)  # nazwa mogła od wczoraj zacząć prowadzić gdzie indziej
            except ZlyAdres as e:
                raise BladLokalny(*self._nie_dziala(serwer)) from e
            klasa = http.client.HTTPSConnection if a.https else http.client.HTTPConnection
            p = klasa(a.host, a.port, timeout=timeout)
        try:
            tresc = json.dumps(dane).encode() if dane is not None else None
            p.request(metoda, sciezka, tresc, {"Content-Type": "application/json"} if tresc else {})
            o = p.getresponse()
            kod, cialo = o.status, o.read(_MAX_ODPOWIEDZ)
        except (OSError, http.client.HTTPException) as e:
            raise BladLokalny(*self._nie_dziala(serwer)) from e
        finally:
            p.close()
        if kod in (401, 403):
            raise WymagaHasla(
                f"program {s.nazwa} wymaga hasła do serwera",
                "Wyłącz je w ustawieniach jego serwera lokalnego.",
                odpowiada=True,
            )
        if kod == 404 and metoda == "GET":
            raise self._za_stary(serwer)
        try:
            wynik = json.loads(cialo) if cialo.strip() else {}
        except ValueError:
            wynik = {}
        if kod >= 400:
            blad = _slownik(wynik).get("error")
            opis = str(_slownik(blad).get("message") or blad or "")[:200]
            log.warning("%s: %s %s, kod %s", s.nazwa, metoda, sciezka, kod)
            raise BladLokalny(f"program {s.nazwa} zgłosił błąd {kod}" + (f" ({opis})" if opis else ""), odpowiada=True)
        return _slownik(wynik)

    @staticmethod
    def zapisz_serwer(acct: Account, serwer: str) -> None:
        (acct.root / SERWER).write_text(serwer, encoding="utf-8")

    @staticmethod
    def serwer(acct: Account) -> str | None:
        try:
            s = (acct.root / SERWER).read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return s if s in SERWERY else None

    # --- modele -------------------------------------------------------------------------------
    def _modele_ollama(self) -> list[Model]:
        wersja = str(self._zapytaj("ollama", "GET", "/api/version").get("version") or "")
        cyfry = tuple(int(x) for x in re.findall(r"\d+", wersja)[:3])
        if cyfry and cyfry != (0, 0, 0) and cyfry < (0, 13, 3):
            raise self._za_stary("ollama")
        dzialaja = {
            str(m.get("model") or m.get("name")): _liczba(m.get("context_length"))
            for m in _lista(self._zapytaj("ollama", "GET", "/api/ps").get("models"))
        }
        out = []
        for m in _lista(self._zapytaj("ollama", "GET", "/api/tags").get("models")):
            slug = str(m.get("model") or m.get("name") or "")
            if not slug or slug.startswith(_WPIS) or m.get("remote_model") or m.get("remote_host"):
                continue
            try:
                opis = self._zapytaj("ollama", "POST", "/api/show", {"model": slug})
            except BladLokalny as e:
                if not e.odpowiada:
                    raise
                continue
            if opis.get("remote_model") or opis.get("remote_host") or "tools" not in (opis.get("capabilities") or []):
                continue
            okna = [_liczba(v) for k, v in _slownik(opis.get("model_info")).items() if k.endswith(".context_length")]
            nasz = re.compile(re.escape(_wpis(slug)) + r"\d+k(?::latest)?")
            dziala = next((n for n in dzialaja if nasz.fullmatch(n)), slug if slug in dzialaja else None)
            out.append(
                Model(slug, slug.removesuffix(":latest"), _liczba(m.get("size")), next(filter(None, okna), None),
                      dziala, dzialaja.get(dziala))
            )  # fmt: skip
        return out

    def _modele_lmstudio(self) -> list[Model]:
        out = []
        for m in _lista(self._zapytaj("lmstudio", "GET", "/api/v1/models").get("models")):
            slug = str(m.get("key") or "")
            if not slug or m.get("type") != "llm":
                continue
            if not _slownik(m.get("capabilities")).get("trained_for_tool_use"):
                continue
            dziala = max(
                (
                    (_liczba(_slownik(i.get("config")).get("context_length")) or 0, str(i.get("id") or slug))
                    for i in _lista(m.get("loaded_instances"))
                ),
                default=(None, None),
            )
            out.append(
                Model(slug, str(m.get("display_name") or slug), _liczba(m.get("size_bytes")),
                      _liczba(m.get("max_context_length")), dziala[1], dziala[0])
            )  # fmt: skip
        return out

    def dostepne(self, serwer: str) -> list[Model]:
        """Modele, na których Kamil może pracować: umieją korzystać z narzędzi, mieszczą jego zasady i liczą się tutaj."""
        wszystkie = self._modele_ollama() if serwer == "ollama" else self._modele_lmstudio()
        return [m for m in wszystkie if len(m.slug) <= MAX_SLUG and (m.max_okno is None or m.max_okno >= MIN_OKNO)]

    def _pamiec(self, serwer: str) -> int | None:
        """Pamięć komputera, na którym liczy model. O cudzym komputerze w sieci nic nie wiemy."""
        return pamiec() if self.adresy.get(serwer) is None else None

    @staticmethod
    def najlepszy(modele: list[Model], ram: int | None) -> Model | None:
        """Model, który już działa; potem największy, jaki swobodnie mieści się w pamięci; potem najmniejszy. Bez
        wiedzy o pamięci: pierwszy z listy programu."""
        dziala = next((m for m in modele if m.dziala), None)
        if dziala is not None or not modele:
            return dziala
        znane = [m for m in modele if m.rozmiar]
        if ram is None or not znane:
            return modele[0]
        mieszcza = [m for m in znane if m.rozmiar <= ram * 0.6]
        return max(mieszcza, key=lambda m: m.rozmiar) if mieszcza else min(znane, key=lambda m: m.rozmiar)

    def models(self, acct: Account, timeout: int = 60) -> list[dict] | None:  # noqa: ARG002
        serwer = self.serwer(acct)
        if serwer is None:
            return None
        try:
            modele = self.dostepne(serwer)
        except BladLokalny:
            return None
        najlepszy = self.najlepszy(modele, self._pamiec(serwer))
        return [
            {
                "slug": m.slug,
                "nazwa": m.nazwa,
                "opis": f"Zajmuje {max(1, round(m.rozmiar / GB))} GB" if m.rozmiar else None,
                "poziom": opisy.ZROWNOWAZONY if m is najlepszy else None,
                "domyslny_wysilek": None,
                "wysilki": [],
            }
            for m in modele
        ]

    # --- stan „konta” -------------------------------------------------------------------------
    def status(self, acct: Account, timeout: int = 30) -> Status:  # noqa: ARG002
        serwer = self.serwer(acct)
        if serwer is None:
            return Status(False)
        nazwa = SERWERY[serwer].nazwa
        try:
            self._zapytaj(serwer, "GET", _STAN[serwer])
        except BladLokalny as e:
            # Wyłączony program to nie odłączone konto: wróci, gdy człowiek go włączy.
            return Status(False, nazwa, detail=e.zdanie, sprawdzone=False)
        return Status(True, nazwa)

    def status_komputera(self, timeout: int = 30) -> Status:  # noqa: ARG002
        return Status(False)

    def logout(self, acct: Account, timeout: int = 30) -> Status:  # noqa: ARG002
        """Odłączenie: Kamil sprząta w Ollamie własne wpisy modeli. Modeli człowieka nie rusza."""
        if self.serwer(acct) == "ollama":
            try:
                for m in _lista(self._zapytaj("ollama", "GET", "/api/tags").get("models")):
                    nazwa = str(m.get("model") or m.get("name") or "")
                    if nazwa.startswith(_WPIS):
                        self._zapytaj("ollama", "DELETE", "/api/delete", {"model": nazwa})
            except BladLokalny as e:
                log.info("odłączanie Ollamy: wpisy Kamila zostają (%s)", e.powod)
        return Status(False)

    # --- zlecenie -----------------------------------------------------------------------------
    def _okno(self, serwer: str, m: Model) -> int:
        """Długość rozmowy dobrana do pamięci komputera: dłuższa zajmuje kilka GB więcej. W sieci zawsze krótsza."""
        ram = self._pamiec(serwer)
        duzo = ram >= 30 * GB if ram is not None else self.adresy.get(serwer) is None
        return min(m.max_okno or DUZE_OKNO, DUZE_OKNO if duzo else 32_768)

    def _wlacz(self, serwer: str, m: Model) -> tuple[str, int]:
        """Włącza model z wystarczająco długą rozmową. Zwraca (nazwa do zapytań, długość)."""
        s = SERWERY[serwer]
        if m.dziala and m.okno and m.okno >= MIN_OKNO:
            return m.dziala, m.okno
        okno = self._okno(serwer, m)
        try:
            if serwer == "ollama":
                wpis = f"{_wpis(m.slug)}{okno // 1024}k"
                self._zapytaj(
                    serwer, "POST", "/api/create",
                    {"model": wpis, "from": m.slug, "parameters": {"num_ctx": okno}, "stream": False}, timeout=60,
                )  # fmt: skip
                # Puste polecenie tylko wczytuje model do pamięci: brak miejsca wychodzi od razu, a nie w środku pracy.
                self._zapytaj(serwer, "POST", "/api/generate", {"model": wpis, "stream": False}, timeout=300)
                return wpis, okno
            if m.dziala:
                raise BladLokalny(
                    f"model {m.nazwa} działa w LM Studio z za krótką pamięcią rozmowy",
                    "Wyłącz go w LM Studio („Eject”), a Kamil włączy go sam z dłuższą.",
                    odpowiada=True,
                )
            o = self._zapytaj(
                serwer, "POST", "/api/v1/models/load", {"model": m.slug, "context_length": okno}, timeout=300
            )
            return str(o.get("instance_id") or m.slug), okno
        except BladLokalny as e:
            if e.krok:
                raise
            raise BladLokalny(
                f"model {m.nazwa} nie włączył się w programie {s.nazwa}, pewnie brakuje pamięci",
                "Zamknij duże programy albo wybierz mniejszy model.",
                odpowiada=True,
            ) from e

    def prepare(self, req: RunRequest, acct: Account) -> None:
        serwer = self.serwer(acct)
        if serwer is None:
            raise BladLokalny("nie wiem, którego programu z modelem użyć", "Dodaj go jeszcze raz w Kontach AI.")
        modele = self.dostepne(serwer)
        model = next((m for m in modele if m.slug == req.model), None) or self.najlepszy(modele, self._pamiec(serwer))
        if model is None:
            raise BladLokalny(SERWERY[serwer].bez_modelu, SERWERY[serwer].pobierz, odpowiada=True)
        nazwa, okno = self._wlacz(serwer, model)
        req.workdir_state["lokalny"] = {"serwer": serwer, "model": nazwa, "okno": okno}
        super().prepare(req, acct)

    def run_env(self, req: RunRequest) -> dict[str, str]:
        a = self.adresy.get(req.workdir_state["lokalny"]["serwer"])
        wprost = "127.0.0.1,localhost" + (f",{a.host}" if a else "")
        return {**super().run_env(req), "NO_PROXY": wprost, "no_proxy": wprost}

    def run_args(self, req: RunRequest, acct: Account) -> list[str]:
        w = req.workdir_state["lokalny"]
        d = f"model_providers.{DOSTAWCA}"
        a = self.adresy.get(w["serwer"])
        adres = a.url if a else f"http://127.0.0.1:{self.porty[w['serwer']]}"
        ustawienia = (
            f'model_provider="{DOSTAWCA}"',
            f'{d}.name="{SERWERY[w["serwer"]].nazwa}"',
            f'{d}.base_url="{adres}/v1"',
            f'{d}.wire_api="responses"',
            f"{d}.request_max_retries=1",
            f"{d}.stream_max_retries=1",
            # Długie polecenie model na komputerze czyta nawet kilka minut, zanim odezwie się pierwszy raz.
            f"{d}.stream_idle_timeout_ms=900000",
            f"model_context_window={w['okno']}",
            f"model_auto_compact_token_limit={w['okno'] * 8 // 10}",
        )
        # Wyszukiwarka i poziomy dokładności należą do modeli OpenAI.
        arg = super().run_args(replace(req, model=w["model"], effort=None, internet=False), acct)
        return [arg[0], *[x for u in ustawienia for x in ("-c", u)], *arg[1:]]

    def run(self, acct: Account, req: RunRequest) -> Iterator[Event]:
        serwer = self.serwer(acct)
        try:
            for ev in super().run(acct, req):
                if ev.kind == "auth_expired":
                    continue
                if ev.kind == "error" and ev.data.get("category") == "overloaded" and serwer is not None:
                    s = SERWERY[serwer]
                    krok = self._nie_dziala(serwer)[1]
                    ev = error_event("lokalny", f"program {s.nazwa} przestał odpowiadać w trakcie pracy", krok=krok)
                elif ev.kind == "error" and ev.data.get("category") in ("auth", "rate_limit", "billing"):
                    ev = replace(ev, data={**ev.data, "category": "other"})  # u siebie nie ma logowania ani limitu
                yield ev
        except BladLokalny as e:
            yield error_event("lokalny", e.powod, krok=e.krok)
            yield Event("done", data={"ok": False})
