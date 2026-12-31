"""Teams jednym przyciskiem: „Dodaj do Teams” → aplikacja Kamil w Teams → „Połącz KOD” → Kamil pisze w Teams.

Jak to działa (centrala: deploy/przekaznik/teams.js):
- Jest jedna aplikacja Kamil w Teams. Jej adres wiadomości prowadzi do centrali OpenKamil, która sprawdza token
  Microsoftu i przekazuje aktywności do pokoju tego komputera w przekaźniku.
- Komputer łączy się z pokojem wychodząco tym samym połączeniem co Slack (przekaźnik przyjmuje jedno połączenie
  komputera), więc w domu ani w biurze nie trzeba otwierać portów.
- Przycisk otwiera `/teams/dodaj?pokoj=…&n=…`. Centrala daje krótki kod do wysłania Kamilowi w Teams. Instalację
  z Teams komputer przyjmuje tylko z jednorazowym kodem `n`, który sam wygenerował.
- Hasło bota zna tylko centrala. Komputer odpowiada przez pokój, a przekaźnik wysyła do Teams tylko do rozmów, z których
  ten pokój dostał wiadomość. Praca idzie na koncie AI człowieka, na tym komputerze.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path

from openkamil import klucz_serwera, kolejka
from openkamil.config import Ustawienia
from openkamil.jezyk_okna import wersja, z_przekladem
from openkamil.kanaly import pamiec_plikow, teams_jezyk
from openkamil.kanaly.slack_centrala import SlackPrzezCentrale
from openkamil.kanaly.teams import (
    BladTeams,
    BrakLacza,
    TeamsKanal,
    obsluz,
    obsluz_akcje,
    odpowiedz_tekstem,
    zarejestruj_kanal,
    zespol_z,
)
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.obsluga import Rozmowa, Wykonawca, wykonawca_tymczasowy
from openkamil.siec import moze_poszlo
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

PLIK = "teams_centrala.json"
NAZWA = "teams"  # wiadomości od Teams w pokoju przekaźnika: od == "teams" i typ "teams_wynik"
WAZNOSC_KODU_S = 35 * 60  # centrala daje 30 min na „Połącz KOD”, tu chwila zapasu
# Tyle co skrzynka przekaźnika (3 dni): przekaźnik obiecuje „Odpowie, gdy jego komputer się włączy”, więc po nocy
# czy weekendzie Kamil odpisuje z dopiskiem o spóźnieniu, a nie gubi wiadomości.
STARE_ZDARZENIE_S = 3 * 24 * 3600
CZAS_WYSYLKI_S = 25.0  # ile czekamy, aż przekaźnik potwierdzi wysyłkę do Teams
_TENANT = re.compile(r"^[0-9a-zA-Z._-]{1,64}$")
_OSOBA = re.compile(r"^[0-9a-zA-Z:._-]{1,200}$")
_BOT = re.compile(r"^28:[0-9a-zA-Z._-]{1,80}$")

POLACZONO = z_przekladem(
    tu("Gotowe, połączyłem się z Twoim komputerem. Napisz, w czym mam pomóc."),
    "Done, I’m connected to your computer. Tell me what you need help with.",
)
POLACZONO_OSOBA = z_przekladem(
    tu(
        "Gotowe, połączyłem się z Twoim komputerem. W tej organizacji Kamil działa już u innej osoby, więc z Twojego "
        "komputera odpowiadam tylko Tobie."
    ),
    "Done, I’m connected to your computer. In this organization Kamil already works for someone else, so from your "
    "computer I only reply to you.",
)
NIE_POLACZONY = z_przekladem(
    tu("Kamil nie jest teraz połączony z komputerem. Otwórz aplikację OpenKamil i kliknij „Dodaj do Teams”."),
    tu("Kamil isn’t connected to a computer right now. Open the OpenKamil app and click “Add to Teams”."),
)
BLAD_KLIKNIECIA = z_przekladem(
    "Coś poszło nie tak po mojej stronie. Spróbuj jeszcze raz za chwilę.",
    "Something went wrong on my side. Try again in a moment.",
)


class TeamsPrzezCentrale:
    def __init__(self, u: Ustawienia, polaczenie: SlackPrzezCentrale, wykonawca: Wykonawca = wykonawca_tymczasowy):
        self.u, self.wykonawca, self.c = u, wykonawca, polaczenie
        self.plik = Path(u.katalog_danych) / PLIK
        self.centrala = u.centrala_url.rstrip("/")
        self._lock = threading.RLock()
        self._dane = self._wczytaj()
        self._wyniki: dict[str, tuple[threading.Event, list]] = {}  # wysyłki do Teams czekające na przekaźnik
        self._rozmowa: tuple[Rozmowa, TeamsKanal] | None = None
        self.c.dolacz(NAZWA, self._odbierz, self._potrzebny)

    # --- zapis ------------------------------------------------------------------------------------
    def _wczytaj(self) -> dict:
        try:
            d = json.loads(klucz_serwera.czytaj(self.plik))
            if isinstance(d, dict):
                return d
        except (OSError, ValueError):
            pass
        return {}

    def _zapisz(self) -> None:
        klucz_serwera.zapisz(self.plik, json.dumps(self._dane).encode())

    def _instalacja(self) -> dict | None:
        i = self._dane.get("instalacja")
        return i if isinstance(i, dict) and _TENANT.match(str(i.get("tenant", ""))) else None

    def _czeka(self) -> bool:
        return bool(self._dane.get("jednorazowy")) and time.time() < float(self._dane.get("jednorazowy_do", 0))

    def _potrzebny(self) -> bool:
        """Czy połączenie z pokojem ma trwać ze względu na Teams (połączone albo czeka na „Połącz KOD”)."""
        with self._lock:
            return self._instalacja() is not None or self._czeka()

    # --- API dla okna aplikacji -----------------------------------------------------------------------
    def dodaj(self) -> str:
        """Adres strony „Dodaj do Teams” w centrali. Wygenerowany kod jest jednorazowy i ważny ok. pół godziny."""
        with self._lock:
            self._dane["jednorazowy"] = secrets.token_hex(16)
            self._dane["jednorazowy_do"] = time.time() + WAZNOSC_KODU_S
            self._zapisz()
            adres = f"{self.centrala}/teams/dodaj?pokoj={self.c.pokoj}&n={self._dane['jednorazowy']}"
        self.c.polacz()  # instalacja przyjdzie przez przekaźnik, więc łączymy się już teraz
        return adres

    def stan(self) -> dict:
        with self._lock:
            i = self._instalacja() or {}
            return {
                "polaczony": bool(i),
                "czeka": self._czeka(),
                "nazwa": i.get("nazwa") or None,  # kto połączył (imię z Teams)
                "tryb": i.get("tryb") or None,  # zespol: cała organizacja, osoba: tylko ta osoba
                "link_rozmowy": _link_rozmowy(i.get("bot")),
                "przekaznik": self.c.stan().get("przekaznik", False),
                "problem": "przekaznik" if i and self.c.bez_przekaznika() else None,
            }

    def wlasciciel(self, tenant: str) -> str | None:
        """Kto wysłał „Połącz KOD” w tej organizacji: na jego koncie AI pracuje Kamil z tego komputera."""
        with self._lock:
            i = self._instalacja() or {}
            return (i.get("osoba") or None) if i.get("tenant") == tenant else None

    def tozsamosc(self) -> tuple[str, str] | None:
        """(organizacja, właściciel), gdy Teams jest podłączony na tym komputerze."""
        with self._lock:
            i = self._instalacja() or {}
        return (i["tenant"], i["osoba"]) if i.get("osoba") else None

    def odlacz(self) -> None:
        """Zapomina Teams na tym komputerze (aplikację z Teams usuwa się w Teams)."""
        with self._lock:
            self._dane.pop("instalacja", None)
            self._dane.pop("jednorazowy", None)
            self._dane.pop("jednorazowy_do", None)
            self._zapisz()
            if self._rozmowa is not None:
                zarejestruj_kanal(None)
            self._rozmowa = None
        pamiec_plikow.zapomnij_kanal("teams")

    def start(self) -> bool:
        """Przy starcie serwera: połączenie z pokojem, gdy Teams jest połączone albo czeka. Zwraca, czy działa."""
        if not self._potrzebny():
            return False
        if self._instalacja() is not None:
            self.rozmowa()
        self.c.polacz()
        return self._instalacja() is not None

    def rozmowa(self) -> tuple[Rozmowa, TeamsKanal]:
        with self._lock:
            if self._rozmowa is None:
                kanal = TeamsKanal(_LaczeCentrali(self))
                self._rozmowa = (Rozmowa(kanal, self.wykonawca), kanal)
                zarejestruj_kanal(kanal)  # decyzja w aplikacji zdejmuje przyciski z karty w Teams
                # Bez tego kolejka nie ma komu oddać dalszego ciągu po „Zatwierdź”, stałego zadania ani pracy sprzed
                # restartu: takie zlecenie stałoby w niej bez końca i bez słowa do osoby.
                kolejka.kolejka().zarejestruj(self._rozmowa[0])
            return self._rozmowa

    # --- wysyłka do Teams przez przekaźnik ---------------------------------------------------------------
    def do_teams(self, metoda: str, rozmowa: str, aktywnosc: dict | None, nr: str | None = None) -> str | None:
        """Wysyła (metoda "wyslij") albo zmienia ("zmien") wiadomość w Teams. Zwraca numer wiadomości z Teams."""
        id_ = secrets.token_hex(8)
        gotowe = threading.Event()
        with self._lock:
            self._wyniki[id_] = (gotowe, [])
        try:
            dane = json.dumps(
                {"metoda": metoda, "rozmowa": rozmowa, "nr": nr, "aktywnosc": aktywnosc}, ensure_ascii=False
            )
            if not self.c.wyslij_ws({"typ": "teams", "id": id_, "dane": dane}):
                raise BrakLacza(0, "brak połączenia z centralą OpenKamil")
            if not gotowe.wait(CZAS_WYSYLKI_S):
                raise moze_poszlo(BladTeams(0, "centrala OpenKamil nie potwierdziła wysyłki do Teams"))
            w = self._wyniki[id_][1][0]
        finally:
            with self._lock:
                self._wyniki.pop(id_, None)
        if not w.get("ok"):
            kod = w.get("kod")
            raise BladTeams(kod if isinstance(kod, int) else 0, "Teams nie przyjął wiadomości")
        nr_ = w.get("nr")
        return str(nr_) if nr_ else None

    # --- wiadomości z pokoju ----------------------------------------------------------------------------
    def _odbierz(self, m: dict) -> None:
        """Wywoływane z pętli odbioru połączenia: nic tu nie czeka, praca idzie w osobnym wątku."""
        if m.get("typ") == "teams_wynik":
            with self._lock:
                czeka = self._wyniki.get(str(m.get("id") or ""))
            if czeka is not None:
                czeka[1].append(m)
                czeka[0].set()
            return
        if (praca := self._praca(m)) is None:
            self.c.zrobione(m)
            return

        def w_tle() -> None:
            try:
                praca()
            finally:
                self.c.zrobione(m)

        # Odpowiedź do Teams czeka na potwierdzenie przychodzące tym samym połączeniem: obsługa nie może go blokować.
        threading.Thread(target=w_tle, daemon=True, name="teams-centrala").start()

    def _praca(self, m: dict) -> Callable[[], object] | None:
        if m.get("typ") != "wiadomosc" or not isinstance(m.get("dane"), str):
            return None
        try:
            d = json.loads(m["dane"])
        except ValueError:
            return None
        if not isinstance(d, dict) or not isinstance(d.get("aktywnosc"), dict):
            return None
        id_ = str(m.get("id") or "")[:64] or None
        if d.get("typ") == "instalacja":
            return partial(self._przyjmij_instalacje, d)
        if d.get("typ") == "aktywnosc":
            return partial(self._aktywnosc, d["aktywnosc"], id_, m.get("wylaczony_od"), bool(m.get("z_kolejki")))
        return None

    def _odpowiedz(self, id_: str | None, tresc: dict) -> None:
        if id_:
            self.c.wyslij_ws({"typ": "teams_odpowiedz", "id": id_, "dane": json.dumps(tresc, ensure_ascii=False)})

    def _przyjmij_instalacje(self, d: dict) -> bool:
        kod = str(d.get("jednorazowy", ""))
        tenant, osoba = str(d.get("tenant", "")), str(d.get("osoba", ""))
        a = d["aktywnosc"]
        with self._lock:
            oczekiwany = str(self._dane.get("jednorazowy") or "")
            if not (self._czeka() and oczekiwany and hmac.compare_digest(kod, oczekiwany)):
                log.warning("teams-centrala: odrzucona instalacja (nie zaczęta na tym komputerze albo wygasła)")
                return False
            if not _TENANT.match(tenant) or not _OSOBA.match(osoba) or zespol_z(a) != tenant:
                return False
            self._dane["instalacja"] = {
                "tenant": tenant,
                "osoba": osoba,  # kto połączył: właściciel tego komputera i jego konta AI
                "nazwa": str(d.get("nazwa", ""))[:80],
                "bot": str(d.get("bot", "")) if _BOT.match(str(d.get("bot", ""))) else "",
                "tryb": "osoba" if d.get("tryb") == "osoba" else "zespol",
            }
            self._dane.pop("jednorazowy", None)
            self._dane.pop("jednorazowy_do", None)
            self._zapisz()
            tryb = self._dane["instalacja"]["tryb"]
        log.info("Teams podłączone kodem (organizacja %s)", tenant)
        rozmowa, kanal = self.rozmowa()
        kanal.zapamietaj(a)
        id_rozmowy = str((a.get("conversation") or {}).get("id") or "")
        try:
            kanal.napisz(id_rozmowy, _w_jezyku(a, POLACZONO_OSOBA if tryb == "osoba" else POLACZONO))
            rozmowa.powitaj(tenant, osoba, id_rozmowy)
        except Exception:  # noqa: BLE001  (potwierdzenie to grzeczność; Teams działa i bez niego)
            log.info("teams-centrala: nie wysłano potwierdzenia", exc_info=True)
        return True

    def _aktywnosc(self, a: dict, id_: str | None, wylaczony_od: object = None, z_kolejki: bool = False) -> None:
        """`wylaczony_od`: ostatni znak życia komputera (ms), gdy aktywność czekała w kolejce przekaźnika.
        `z_kolejki`: prośba czekała w przekaźniku (do 30 dni): nie jest „stara”, Kamil odpisuje z dopiskiem o spóźnieniu."""
        i = self._instalacja()
        if i is None or zespol_z(a) != i["tenant"]:
            self._odpowiedz(id_, odpowiedz_tekstem(_w_jezyku(a, NIE_POLACZONY)))
            return
        if id_ is None and not z_kolejki and _stara(a):
            return
        if _odinstalowany_przez(a, i["osoba"]):
            log.info("teams-centrala: Kamil usunięty z Teams przez właściciela")
            self.odlacz()
            return
        rozmowa, kanal = self.rozmowa()
        try:
            if a.get("type") == "invoke":
                kanal.zapamietaj(a)
                self._odpowiedz(id_, obsluz_akcje(a, rozmowa, kanal))
                return
            obsluz(a, rozmowa, kanal, spoznienie.spoznione_od(_czas(a), wylaczony_od))
        except Exception:  # noqa: BLE001
            log.exception("teams-centrala: błąd obsługi aktywności")
            if a.get("type") == "invoke":
                self._odpowiedz(id_, odpowiedz_tekstem(_w_jezyku(a, BLAD_KLIKNIECIA)))


class _LaczeCentrali:
    """Lacze kanału Teams (teams.Lacze) przez pokój w przekaźniku. Adres serviceUrl zna przekaźnik."""

    emulator = False

    def __init__(self, t: TeamsPrzezCentrale):
        self.t = t

    def wyslij(self, service_url: str, rozmowa: str, aktywnosc: dict) -> str | None:  # noqa: ARG002
        return self.t.do_teams("wyslij", rozmowa, aktywnosc)

    def zmien(self, service_url: str, rozmowa: str, id_: str, aktywnosc: dict) -> None:  # noqa: ARG002
        self.t.do_teams("zmien", rozmowa, aktywnosc, id_)

    def usun(self, service_url: str, rozmowa: str, id_: str) -> None:  # noqa: ARG002
        raise BladTeams(501, "usuwanie przez przekaźnik")  # przekaźnik umie tylko wysłać i zmienić

    def obcy(self, service_url: str, rozmowa: str, zespol: str) -> bool:  # noqa: ARG002
        """Przekaźnik oddaje sam werdykt, bez listy osób. Starszy przekaźnik odmawia (BladTeams), bo brak treści."""
        return self.t.do_teams("obcy", rozmowa, None, zespol) != "nie"

    def pobierz_plik(self, adres: str, przepustka: str, limit: int) -> bytes:
        """Plik z rozmowy prywatnej, którego Microsoft nie dał bez tokenu bota: pobiera go centrala, a token zostaje
        u niej. PermissionError: tędy tego pliku nie będzie. Inny OSError: można spróbować jeszcze raz."""
        req = urllib.request.Request(  # noqa: S310  (adres centrali z ustawień)
            f"{self.t.centrala}/teams/plik",
            data=json.dumps({"adres": adres, "przepustka": przepustka}).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "OpenKamil"},
            method="POST",
        )
        try:
            with urllib.request.build_opener(_BezPrzekierowan).open(req, timeout=60) as r:
                if "text/html" in (r.headers.get("Content-Type") or ""):
                    raise PermissionError("strona zamiast pliku")
                tresc = r.read(limit + 1)
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or e.code == 503:  # 503: centrala nie ma certyfikatu do plików
                raise PermissionError(f"centrala nie pobrała pliku ({e.code})") from e
            raise
        if len(tresc) > limit:
            raise OSError("plik większy niż pozwala limit")
        return tresc

    def oddaj_plik(self, adres: str, przepustka: str, tresc: bytes) -> None:
        """Plik od Kamila do OneDrive osoby, gdy Microsoft nie przyjął go bez tokenu bota: wysyła go centrala."""
        req = urllib.request.Request(  # noqa: S310  (adres centrali z ustawień)
            f"{self.t.centrala}/teams/plik",
            data=tresc,
            headers={
                "Content-Type": "application/octet-stream",
                "User-Agent": "OpenKamil",
                "X-Plik-Adres": adres,
                "X-Plik-Przepustka": przepustka,
            },
            method="PUT",
        )
        try:
            with urllib.request.build_opener(_BezPrzekierowan).open(req, timeout=120) as r:
                r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 or e.code == 503:  # tak centrala mówi „nie wysłałam”; 502: nie wiadomo
                raise PermissionError(f"centrala nie wysłała pliku ({e.code})") from e
            raise


class _BezPrzekierowan(urllib.request.HTTPRedirectHandler):
    """Adres pliku i przepustka idą tylko do centrali."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001, ANN201, N802
        return None


def _w_jezyku(a: dict, tekst: str) -> str:
    return str(wersja(tekst, bool(teams_jezyk.z_aktywnosci(a))))


def _czas(a: dict) -> float | None:
    """Kiedy osoba napisała (pole `timestamp` aktywności)."""
    try:
        return datetime.fromisoformat(str(a.get("timestamp") or "")).timestamp()
    except ValueError:
        return None


def _stara(a: dict) -> bool:
    czas = _czas(a)
    return czas is not None and time.time() - czas > STARE_ZDARZENIE_S


def _odinstalowany_przez(a: dict, osoba: str) -> bool:
    return (
        a.get("type") == "installationUpdate"
        and str(a.get("action") or "").startswith("remove")
        and (a.get("conversation") or {}).get("conversationType") == "personal"
        and (a.get("from") or {}).get("id") == osoba
    )


def _link_rozmowy(bot: str | None) -> str | None:
    if not bot or not _BOT.match(bot):
        return None
    return "https://teams.microsoft.com/l/chat/0/0?users=" + urllib.parse.quote(bot, safe="")


_teams: TeamsPrzezCentrale | None = None


def teams_centrala() -> TeamsPrzezCentrale:
    """Jedna na proces serwera (aplikacja na komputer), na tym samym połączeniu z pokojem co Slack."""
    global _teams
    if _teams is None:
        from openkamil.config import ustawienia
        from openkamil.kanaly.slack_centrala import centrala
        from openkamil.wykonawca import wykonawca
        from openkamil.zespol import zespol

        u = ustawienia()
        _teams = TeamsPrzezCentrale(u, centrala(), wykonawca(Path(u.katalog_danych) / "praca", bramka=zespol()))
    return _teams
