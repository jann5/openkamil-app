"""Teams bez przepisywania kodu: przycisk „Połącz z tym komputerem” od Kamila w Teams → aplikacja → jedno pytanie.

Przycisk prowadzi przez stronę centrali do `openkamil://teams?z=…`. Link jest jednorazowy, krótki i należy do osoby,
której Kamil wysłał go w Teams (deploy/przekaznik/teams_polacz.js). Każdy może go jednak komuś podsunąć, więc:
- link działa tylko w trakcie dodawania Kamila do Teams; gdy nikt go tu nie zaczął, najpierw człowiek sam mówi, że zaczyna;
- zanim cokolwiek się połączy, okno pokazuje imię i pełny login osoby, o których mówi Microsoft, a nie link;
- zgoda dotyczy dokładnie tej osoby: gdy centrala poda kogoś innego, komputer odmawia;
- gość spoza firmy łączy się tylko kodem, a zmianę istniejącego połączenia osoba potwierdza jeszcze w Teams.
Login służy tylko do pytania w oknie: nie trafia do zapisu ani do dziennika.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from openkamil.kanaly.teams_centrala import TeamsPrzezCentrale

log = logging.getLogger(__name__)

_LINK = re.compile(r"[0-9a-f]{64}")
_TENANT = re.compile(r"[0-9a-zA-Z._-]{1,64}")
_OSOBA = re.compile(r"[0-9a-zA-Z:._-]{1,200}")
CZAS_CENTRALI_S = 20.0
MAX_ODPOWIEDZI = 8192
# Odmowa centrali → powód dla okna. Każdy ma w nim swoje zdanie i następny krok.
_POWODY = {403: "gosc", 409: "inna_osoba", 410: "link", 429: "za_duzo", 502: "teams"}


class Odmowa(Exception):
    def __init__(self, powod: str):
        super().__init__(powod)
        self.powod = powod


class LaczenieLinkiem:
    def __init__(self, teams: TeamsPrzezCentrale):
        self.t = teams
        self._pokazany: dict | None = None  # link i osoba, którą człowiek widzi teraz w pytaniu
        self._zgodzono = False  # człowiek kliknął „Połącz” przy tej osobie
        self._potwierdz = False  # centrala czeka, aż ta osoba potwierdzi w Teams zmianę komputera
        self._od_linku = False  # dodawanie zaczęło się od linku, a nie od „Dodaj do Teams” w tej aplikacji

    def kto(self, z: str, zaczynam: bool) -> dict:
        """Z kim ten link łączy. Nic nie łączy i nie zużywa linku."""
        if not _LINK.fullmatch(z):
            return _odmowa("link")
        with self.t._lock:
            if self._zgodzono_na(z) and self.t.laczenie() == "gotowe":
                return self._laczy()  # okno zamknięte przed końcem i otwarte jeszcze raz
            if not self.t._czeka():
                if not zaczynam:
                    return {"etap": "zacznij"}
                self.t.zacznij()
                self._od_linku = True
        self.t.c.polacz()
        try:
            d = self._zapytaj("/teams/polacz/kto", {"z": z})
        except Odmowa as e:
            with self.t._lock:
                # Link zużyty tą zgodą, a okno otwarto jeszcze raz: łączenie nadal trwa.
                if e.powod == "link" and self._zgodzono_na(z):
                    return self._laczy()
            return _odmowa(e.powod)
        tenant, osoba = str(d.get("tenant", "")), str(d.get("osoba", ""))
        nazwa, login = _napis(d.get("nazwa")), _napis(d.get("login"), 256)
        if not (_TENANT.fullmatch(tenant) and _OSOBA.fullmatch(osoba) and nazwa and login):
            return _odmowa("teams")  # samo imię może mieć każdy, więc bez loginu nie ma o co pytać
        with self.t._lock:
            self._zgodzono = self._potwierdz = False
            self._pokazany = {"z": z, "tenant": tenant, "osoba": osoba}
            i = self.t._instalacja() or {}
            inna = bool(i) and (i.get("tenant"), i.get("osoba")) != (tenant, osoba)
            return {
                "etap": "kto",
                "nazwa": nazwa,
                "login": login,
                "od_linku": self._od_linku,
                "zastapi": inna,
                "obecnie": (i.get("nazwa") or None) if inna else None,
            }

    def polacz(self, z: str) -> dict:
        """„Połącz” w pytaniu. Tylko dla linku i osoby, które człowiek właśnie widzi."""
        with self.t._lock:
            p = self._pokazany
            if p is None or p["z"] != z:
                return _odmowa("link")
            if self._gotowe(p):
                return self._laczy()
            if not self.t._czeka():
                return {"etap": "zacznij"}
            self.t.zgodz_sie(p["tenant"], p["osoba"])
            self._zgodzono = True
            dane = {
                "z": z,
                "pokoj": self.t.c.pokoj,
                "n": str(self.t._dane["jednorazowy"]),
                "tenant": p["tenant"],
                "osoba": p["osoba"],
            }
        try:
            odp = self._zapytaj("/teams/polacz", dane)
        except Odmowa as e:
            with self.t._lock:
                # Odpowiedź mogła zginąć po drodze, a połączenie już jest: wtedy odmowa byłaby nieprawdą.
                if self._gotowe(p):
                    return self._laczy()
                if e.powod == "inna_osoba":
                    self._pokazany = None
            return _odmowa(e.powod)
        with self.t._lock:
            if self._pokazany is p:
                self._potwierdz = odp.get("potwierdz") is True
            return self._laczy()

    def _zgodzono_na(self, z: str) -> bool:
        return self._zgodzono and self._pokazany is not None and self._pokazany["z"] == z

    def _laczy(self) -> dict:
        return {"etap": "laczy", "potwierdz": self._potwierdz}

    def nie(self) -> None:
        """„To nie ja”: koniec tego łączenia. Kolejny link znowu najpierw zapyta, czy ktoś tu zaczyna."""
        with self.t._lock:
            self.t.przerwij()

    def zapomnij(self) -> None:
        """Dodawanie zaczęte od nowa w aplikacji, przerwane albo skończone."""
        self._pokazany = None
        self._zgodzono = False
        self._potwierdz = False
        self._od_linku = False

    def _gotowe(self, p: dict) -> bool:
        """Połączenie, na które człowiek się tu zgodził, już przyszło."""
        i = self.t._instalacja() or {}
        ta = (i.get("tenant"), i.get("osoba")) == (p["tenant"], p["osoba"])
        return self._zgodzono and self.t.laczenie() == "gotowe" and ta

    def _zapytaj(self, sciezka: str, dane: dict) -> dict:
        from openkamil.kanaly.teams_centrala import _BezPrzekierowan

        req = urllib.request.Request(  # noqa: S310  (adres centrali z ustawień)
            f"{self.t.centrala}{sciezka}",
            data=json.dumps(dane).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "OpenKamil"},
            method="POST",
        )
        try:
            with urllib.request.build_opener(_BezPrzekierowan).open(req, timeout=CZAS_CENTRALI_S) as r:
                d = json.loads(r.read(MAX_ODPOWIEDZI))
        except urllib.error.HTTPError as e:
            log.info("teams-link: centrala odmówiła (%s)", e.code)
            raise Odmowa(_POWODY.get(e.code, "teams" if e.code >= 500 else "link")) from None
        except ValueError:
            raise Odmowa("teams") from None
        except OSError:
            raise Odmowa("siec") from None
        if not isinstance(d, dict):
            raise Odmowa("teams")
        return d


def _odmowa(powod: str) -> dict:
    return {"etap": "odmowa", "powod": powod}


def _napis(x: object, limit: int = 80) -> str:
    """Nazwisko i login do pytania: jedna linia, bez znaków sterujących i odwracających tekst."""
    czysty = "".join(" " if unicodedata.category(z)[0] in "CZ" else z for z in str(x or ""))
    return " ".join(czysty.split())[:limit]
