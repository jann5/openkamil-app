"""Dwie drogi nowego urządzenia: kod QR (od razu) i prośba z czterema cyframi. Sama logika, bez sieci i bez listy urządzeń.

Kto jest obcy, ten nie dostaje stąd niczego poza kluczem komputera i odpowiedzią na własną prośbę. Komputer nie pokazuje
cyfr nikomu: wie tylko, czy wpisane są dobre."""

from __future__ import annotations

import hmac
import json
import os
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from . import protokol as p
from .sejf import Sejf

KOD_WAZNY_S = 5 * 60
PROSBA_WAZNA_S = 10 * 60
POMYLEK = 3
OKNO_LIMITU_S = 3600
PROSB_NA_GODZINE = 3
PROSB_JEDNEGO_URZADZENIA = 2  # jedno urządzenie z konta nie zużyje całego limitu komputera
ZAPAS_S = 10 * 60  # „Dodaj urządzenie” otwarte w oknie daje osobny, mały zapas ponad limit
ZAPAS_PROSB = 3
SPRAWDZEN = 60  # pytania do konta o prośby w ciągu 10 minut
SPRAWDZEN_POLACZENIA = (
    5  # w tym z jednego połączenia; numer wybiera ono samo, więc przed uporem chroni nowy adres pokoju
)
SPRAWDZENIA_S = 10 * 60
PRZERWANA_PO_S = 20  # odsłonięcie wartości trwa chwilę; kto tego nie zrobił, przerwał próbę
NAJWIECEJ_W_PAMIECI = 50
_NR = re.compile(r"^[0-9a-f]{32}$")


class Pelno(Exception):
    """Lista urządzeń jest pełna: trzeba najpierw coś odłączyć."""


# (kto, id urządzenia na koncie albo None) -> co ma dostać urządzenie. Rzuca Pelno.
Dodaj = Callable[[p.Gosc, dict | None], dict]


# --- kod QR -----------------------------------------------------------------------------------------
@dataclass
class _Kod:
    sekret: bytes
    od: float
    kto: bytes | None = None  # skrót urządzenia, które go zużyło
    odpowiedz: str = ""


class Kody:
    """Jeden ważny kod naraz, tylko w pamięci: ponowne uruchomienie Kamila go kasuje."""

    def __init__(self, sejf: Sejf, zegar: Callable[[], float], dodaj: Dodaj):
        self._sejf, self._zegar, self._dodaj = sejf, zegar, dodaj
        self._lock = threading.Lock()
        self._kod: _Kod | None = None

    @property
    def _pokoj(self) -> str:
        return self._sejf.dane["pokoje"]["kod"]["pokoj"]

    def nowy(self) -> str:
        """Część adresu po znaku #: pokój, jednorazowy sekret i odcisk klucza komputera."""
        with self._lock:
            self._kod = k = _Kod(os.urandom(32), self._zegar())
        return f"kod={self._pokoj}.{p.b64(k.sekret)}.{p.b64(p.odcisk(self._sejf.publiczny))}"

    def skasuj(self) -> None:
        with self._lock:
            self._kod = None

    def zostalo(self) -> float:
        """Sekundy ważności kodu, z którego jeszcze nikt nie skorzystał."""
        with self._lock:
            k = self._kod
            return 0 if k is None or k.kto is not None else max(0, k.od + KOD_WAZNY_S - self._zegar())

    def zyje(self) -> bool:
        """Kod jest ważny albo ktoś go zużył przed chwilą i może jeszcze poprosić o odpowiedź, która zginęła."""
        with self._lock:
            return self._kod is not None and self._zegar() - self._kod.od < KOD_WAZNY_S + 60

    def przyjmij(self, dane: str) -> str:
        """Szyfrogram od urządzenia, które zeskanowało kod -> szyfrogram dla niego."""
        with self._lock:
            k = self._kod
            if k is None:
                return koniec("kod")
            klucz = p.klucz_kodu(k.sekret, self._pokoj)
            try:
                t = p.otworz(klucz, p.DO_KOMPUTERA, dane)
                gosc = p.Gosc.z(t)
            except p.Zle:
                return koniec("kod")
            if t.get("typ") != "kod" or t.get("wersja") != p.WERSJA:
                return koniec("wersja")
            kto = gosc.skrot()
            if k.kto is not None:  # to samo urządzenie po zgubionej odpowiedzi dostaje dokładnie tę samą
                return k.odpowiedz if hmac.compare_digest(k.kto, kto) and k.odpowiedz else koniec("zuzyty")
            if self._zegar() - k.od >= KOD_WAZNY_S:
                return koniec("kod")
            k.kto = kto  # jedyny zapis: od tej chwili kod jest zużyty, cokolwiek stanie się dalej
            try:
                dostep = self._dodaj(gosc, None)
            except Pelno:
                k.odpowiedz = koniec("pelno")
                return k.odpowiedz
            chwilowy = p.nowy_klucz()
            sesja = p.sesja_kodu(k.sekret, self._pokoj, gosc, self._sejf.klucz, chwilowy)
            witaj = {
                "typ": "witaj",
                "komputer": p.b64(self._sejf.publiczny),
                "chwilowy": p.b64(p.publiczny(chwilowy)),
                "dane": p.zamknij(sesja, p.DO_URZADZENIA, dostep),
            }
            k.odpowiedz = p.zamknij(klucz, p.DO_URZADZENIA, witaj)
            return k.odpowiedz


def koniec(powod: str, **pola: object) -> str:
    """Jawna odmowa. Przekaźnik może ją podrobić, ale tyle samo zdziała, nie przekazując nic."""
    return json.dumps({"typ": "koniec", "powod": powod, **pola})


# --- prośba z cyframi -------------------------------------------------------------------------------
@dataclass
class Prosba:
    nr: str
    urz: str  # numer połączenia w poczekalni
    gosc: p.Gosc
    zobowiazanie: bytes
    od: float
    konto: dict  # {id, nazwa, odlaczone, podpis} z konta
    zapas: bool
    chwilowy: object = field(default_factory=p.nowy_klucz)
    los: bytes = field(default_factory=lambda: os.urandom(p.DL_LOSU))
    los_urzadzenia: bytes | None = None
    uzgodnione: p.Uzgodnione | None = None
    stan: str = "los"  # los, czeka, dodaje, wpuszczone, koniec
    powod: str = ""
    pomylek: int = 0
    dane: str = ""


class Prosby:
    def __init__(
        self,
        sejf: Sejf,
        zegar: Callable[[], float],
        dodaj: Dodaj,
        sprawdz: Callable[[str], dict | None],
        wyslij: Callable[[str, str], None],
        czeka: Callable[[Prosba], None] = lambda _: None,
    ):
        """`sprawdz(nr)`: które urządzenie z konta zgłosiło tę prośbę (None: żadne albo konto nie odpowiada).
        `czeka`: prośba doszła do wpisywania cyfr."""
        self._sejf, self._zegar, self._dodaj, self._sprawdz = sejf, zegar, dodaj, sprawdz
        self._wyslij, self._czeka = wyslij, czeka
        self._lock = threading.RLock()
        self._prosby: dict[str, Prosba] = {}
        self._policzone: list[tuple[float, str, bool]] = []  # (kiedy, urządzenie na koncie, z zapasu)
        self._sprawdzenia: list[tuple[float, str]] = []  # (kiedy, numer połączenia)
        self._seria = 0  # rośnie, gdy zmienia się adres pokoju próśb
        self._w_sprawdzaniu: set[str] = set()
        self._okno_od: float | None = None

    # --- od urządzenia --------------------------------------------------------------------------
    def przyjmij(self, urz: str, dane: str) -> None:
        try:
            t = json.loads(dane)
        except ValueError:
            return
        if not isinstance(t, dict) or not isinstance(nr := t.get("nr"), str) or not _NR.match(nr):
            return
        try:
            if t.get("typ") == "prosba":
                self._nowa(urz, nr, t)
            else:
                self._dalej(urz, nr, t)
        except p.Zle:
            with self._lock:
                if (pr := self._prosby.get(nr)) is not None and pr.urz == urz:
                    self._zakoncz(pr, "zmiana")
                    self._odpowiedz(pr)

    def _nowa(self, urz: str, nr: str, t: dict) -> None:
        if t.get("wersja") != p.WERSJA:
            return self._wyslij(urz, koniec("wersja", nr=nr))
        if t.get("komputer") != self._sejf.komputer:
            return self._wyslij(urz, koniec("komputer", nr=nr))
        gosc, zob = p.Gosc.z(t), p.z_b64(t.get("zobowiazanie"), 32)
        with self._lock:
            self._posprzataj()
            if (pr := self._prosby.get(nr)) is not None:
                if pr.urz == urz and (pr.gosc != gosc or pr.zobowiazanie != zob):
                    self._zakoncz(pr, "zmiana")
                return self._odpowiedz(pr) if pr.urz == urz else None
            if nr in self._w_sprawdzaniu:
                return None
            teraz = self._zegar()
            self._sprawdzenia = [s for s in self._sprawdzenia if teraz - s[0] < SPRAWDZENIA_S]
            z_polaczenia = sum(u == urz for _, u in self._sprawdzenia)
            if len(self._sprawdzenia) >= SPRAWDZEN or z_polaczenia >= SPRAWDZEN_POLACZENIA:
                return self._wyslij(urz, koniec("limit", nr=nr))
            self._sprawdzenia.append((teraz, urz))
            self._w_sprawdzaniu.add(nr)
            seria = self._seria
        try:
            konto = self._sprawdz(nr)  # sieć, więc bez zamka
        finally:
            with self._lock:
                self._w_sprawdzaniu.discard(nr)
        if konto is None:  # nie z konta właściciela: nic nie liczymy i nikomu tego nie pokazujemy
            return self._wyslij(urz, koniec("konto", nr=nr))
        with self._lock:
            if seria != self._seria:  # w czasie pytania konta ten adres przestał działać
                return None
            # Limit już przy zobowiązaniu: urządzenie, które przerywa po poznaniu wartości komputera, też zużywa próbę.
            zapas = self._policz(str(konto["id"]))
            if zapas is None:
                return self._wyslij(urz, koniec("limit", nr=nr))
            self._prosby[nr] = pr = Prosba(nr, urz, gosc, zob, self._zegar(), konto, zapas)
            self._odpowiedz(pr)
        return None

    def _dalej(self, urz: str, nr: str, t: dict) -> None:
        nowa = None
        with self._lock:
            self._posprzataj()
            pr = self._prosby.get(nr)
            if pr is None:
                return self._wyslij(urz, koniec("wygasla", nr=nr))
            if pr.urz != urz:
                return None
            if t.get("typ") == "odslon" and pr.stan != "koniec":
                los = p.z_b64(t.get("los"), p.DL_LOSU)
                if pr.los_urzadzenia is None:
                    ma_byc = p.zobowiazanie(nr, self._sejf.komputer, self._sejf.publiczny, pr.gosc, los)
                    if not hmac.compare_digest(ma_byc, pr.zobowiazanie):
                        raise p.Zle("zobowiązanie")
                    pr.los_urzadzenia = los
                    pr.uzgodnione = p.uzgodnij_na_komputerze(
                        nr, self._sejf.komputer, pr.gosc, los, pr.los, self._sejf.klucz, pr.chwilowy
                    )
                    pr.stan, nowa = "czeka", pr
                elif los != pr.los_urzadzenia:
                    raise p.Zle("zobowiązanie")
            elif t.get("typ") == "anuluj" and pr.stan in ("los", "czeka"):
                self._zakoncz(pr, "anulowana")
            self._odpowiedz(pr)
        if nowa is not None:
            self._czeka(nowa)
        return None

    def _odpowiedz(self, pr: Prosba) -> None:
        if pr.stan == "los":
            t = {
                "typ": "los",
                "komputer": p.b64(self._sejf.publiczny),
                "chwilowy": p.b64(p.publiczny(pr.chwilowy)),
                "los": p.b64(pr.los),
            }
        elif pr.stan == "wpuszczone":
            t = {"typ": "dostep", "dane": pr.dane}
        elif pr.stan == "koniec":
            t = {"typ": "koniec", "powod": pr.powod}
        else:
            t = {"typ": "czeka"}
        self._wyslij(pr.urz, json.dumps({**t, "nr": pr.nr}))

    # --- limity ---------------------------------------------------------------------------------
    def otworz_okno(self) -> None:
        """Człowiek otworzył „Dodaj urządzenie” na tym komputerze: obce prośby nie zabiorą mu tej drogi."""
        with self._lock:
            teraz = self._zegar()
            if self._okno_od is None or teraz - self._okno_od >= ZAPAS_S:
                self._okno_od = teraz

    def _policz(self, kto: str) -> bool | None:
        """False: zwykła prośba, True: z zapasu, None: odmowa."""
        teraz = self._zegar()
        self._policzone = [x for x in self._policzone if teraz - x[0] < OKNO_LIMITU_S]
        zwykle = [k for _, k, zapas in self._policzone if not zapas]
        if len(zwykle) < PROSB_NA_GODZINE and zwykle.count(kto) < PROSB_JEDNEGO_URZADZENIA:
            zapas = False
        elif self._okno_od is not None and teraz - self._okno_od < ZAPAS_S:
            z_okna = [k for c, k, z in self._policzone if z and c >= self._okno_od]
            if len(z_okna) >= ZAPAS_PROSB or kto in z_okna:
                return None
            zapas = True
        else:
            return None
        self._policzone.append((teraz, kto, zapas))
        return zapas

    # --- decyzja człowieka ----------------------------------------------------------------------
    def lista(self) -> list[dict]:
        with self._lock:
            self._posprzataj()
            return [
                {
                    "nr": pr.nr,
                    "nazwa": p.czysta_nazwa(pr.konto.get("nazwa")) or p.czysta_nazwa(pr.gosc.nazwa),
                    "stan": stan,
                    "powod": pr.powod,
                    "zostalo_prob": POMYLEK - pr.pomylek,
                    "zostalo_s": int(max(0, pr.od + PROSBA_WAZNA_S - self._zegar())),
                }
                for pr in self._prosby.values()
                if (stan := self._stan_dla_czlowieka(pr))
            ]

    def _stan_dla_czlowieka(self, pr: Prosba) -> str:
        """Pusty: nie ma czego pokazać. Próbę przerwaną przez urządzenie też widać, bo zużyła limit i można ją odrzucić."""
        if pr.stan in ("czeka", "dodaje"):
            return "czeka"
        przerwana = pr.powod in ("anulowana", "zmiana") or (pr.los_urzadzenia is None and pr.powod != "odrzucona")
        if pr.stan == "wpuszczone" or not przerwana:
            return pr.stan
        if pr.stan == "los" and self._zegar() - pr.od < PRZERWANA_PO_S:
            return ""
        kolejne = [x for x in self._prosby.values() if x.konto["id"] == pr.konto["id"]]
        return "przerwana" if kolejne[-1] is pr else ""  # to samo urządzenie próbuje dalej: wystarczy jeden wpis

    def wpusc(self, nr: str, cyfry: str) -> dict:
        with self._lock:
            self._posprzataj()
            pr = self._prosby.get(nr)
            if pr is None or pr.stan != "czeka" or pr.uzgodnione is None:
                return {"ok": False, "kod": "nie_czeka"}
            if not hmac.compare_digest(pr.uzgodnione.cyfry.encode(), re.sub(r"\s", "", cyfry).encode()):
                pr.pomylek += 1
                if pr.pomylek >= POMYLEK:
                    self._zakoncz(pr, "pomylki")
                    self._odpowiedz(pr)
                return {"ok": False, "kod": "zle_cyfry", "zostalo": POMYLEK - pr.pomylek}
            pr.stan = "dodaje"
            try:
                dostep = self._dodaj(pr.gosc, pr.konto)
            except Pelno:
                pr.stan = "czeka"  # człowiek odłączy coś i wpisze te same cyfry jeszcze raz
                return {"ok": False, "kod": "pelno"}
            except BaseException:
                pr.stan = "czeka"
                raise
            pr.dane = p.zamknij(pr.uzgodnione.sesja, p.DO_URZADZENIA, dostep)
            pr.stan = "wpuszczone"
            self._odpowiedz(pr)
            return {"ok": True, "urz": dostep["urz"]}

    def odrzuc(self, nr: str) -> bool:
        """„To nie ja”."""
        with self._lock:
            pr = self._prosby.get(nr)
            if pr is None or pr.stan in ("dodaje", "wpuszczone") or pr.powod == "odrzucona":
                return False
            pr.stan, pr.powod, pr.uzgodnione = "koniec", "odrzucona", None  # także próbę przerwaną albo wygasłą
            self._odpowiedz(pr)
            if pr.zapas:  # odrzucona cudza prośba nie zabiera miejsca tej właściwej
                self._policzone = [x for x in self._policzone if not (x[2] and x[1] == str(pr.konto["id"]))]
            return True

    def przerwij(self) -> None:
        """Adres pokoju próśb się zmienia: trwające prośby kończą się, a urządzenie z konta zaczyna od nowa pod nowym."""
        with self._lock:
            self._seria += 1
            for pr in self._prosby.values():
                if pr.stan in ("los", "czeka"):
                    self._zakoncz(pr, "wygasla")
                    self._odpowiedz(pr)

    def _zakoncz(self, pr: Prosba, powod: str) -> None:
        if pr.stan not in ("wpuszczone", "koniec"):
            pr.stan, pr.powod, pr.uzgodnione = "koniec", powod, None

    def _posprzataj(self) -> None:
        teraz = self._zegar()
        for pr in list(self._prosby.values()):
            if teraz - pr.od >= PROSBA_WAZNA_S:
                if pr.stan in ("los", "czeka"):
                    self._zakoncz(pr, "wygasla")
                    self._odpowiedz(pr)
                if teraz - pr.od >= 2 * PROSBA_WAZNA_S:
                    del self._prosby[pr.nr]
        for nr in list(self._prosby)[:-NAJWIECEJ_W_PAMIECI]:
            del self._prosby[nr]
