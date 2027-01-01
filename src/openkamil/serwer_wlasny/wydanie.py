"""Wydanie dla własnych serwerów: mały opis podpisany kluczem wydań. Bez centrali i bez konta.

Opis podaje numer (tylko rośnie), skrót narzędzi i obraz po skrócie (`…@sha256:…`), więc podmienionego obrazu Docker nie
przyjmie, a podmienionego opisu nie przyjmiemy my. Klucz publiczny jest w narzędziach, prywatny tylko u wydającego."""

from __future__ import annotations

import http.client
import json
import re
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from openkamil.serwer_wspolny.centrala import BladSieci, Centrala, Odmowa
from openkamil.serwer_wspolny.kontener import BladDockera, Kontener
from openkamil.serwer_wspolny.obraz import WERSJA, ZlyObraz, sprawdz_podpis

PRZESTRZEN = "openkamil-wydanie"  # inna niż obrazów z naszego hostingu: jednego opisu nie da się podać za drugi
BAZA = "/pobierz/serwer"
OBRAZ = re.compile(r"[a-z0-9][a-z0-9.:/_-]{2,150}@sha256:[0-9a-f]{64}")
PRZERWY_S = (5, 20)  # Docker sprząta po nieudanej próbie dopiero po chwili, a sieć też wraca nie od razu
CISZA_S = 600  # rozpakowanie dużej warstwy na wolnym dysku potrafi długo nic nie mówić


@dataclass(frozen=True)
class Wydanie:
    numer: int
    wersja: str
    obraz: str
    rozmiar: int  # ile Docker ma do pobrania
    narzedzia: str  # sha256
    narzedzia_rozmiar: int


def _opis(dane: bytes) -> Wydanie:
    try:
        d = json.loads(dane)
        w = Wydanie(**{n: d[n] for n in Wydanie.__dataclass_fields__})
        liczby = all(type(n) is int and n > 0 for n in (w.numer, w.rozmiar, w.narzedzia_rozmiar))
        skrot = re.fullmatch(r"[0-9a-f]{64}", w.narzedzia)
        if liczby and skrot and WERSJA.fullmatch(w.wersja) and OBRAZ.fullmatch(w.obraz):
            return w
    except (ValueError, KeyError, TypeError):
        pass
    raise ZlyObraz("zly_podpis")


def najnowsze(c: Centrala, klucz_wydan: bytes, ostatni_numer: int, robocze: Path) -> Wydanie:
    podpis, klucze = robocze / "wydanie.sig", robocze / "podpisujacy"
    try:
        dane = c.maly_plik(f"{BAZA}/wydanie.json")
        podpis.write_bytes(c.maly_plik(f"{BAZA}/wydanie.json.sig"))
        klucze.write_bytes(klucz_wydan)
        if not sprawdz_podpis(dane, podpis, klucze, przestrzen=PRZESTRZEN):
            raise ZlyObraz("zly_podpis")
    except Odmowa:
        raise BladSieci("nie ma wydania") from None
    finally:
        podpis.unlink(missing_ok=True)
        klucze.unlink(missing_ok=True)
    w = _opis(dane)
    if w.numer < ostatni_numer:
        raise ZlyObraz("stara_wersja")
    return w


def pobierz_narzedzia(c: Centrala, w: Wydanie, cel: Path) -> None:
    try:
        c.pobierz(f"{BAZA}/narzedzia-{w.numer}.pyz", cel, w.narzedzia_rozmiar, w.narzedzia)
    except Odmowa:
        raise BladSieci("nie ma narzędzi") from None


class _Gniazdo(http.client.HTTPConnection):
    def __init__(self, sciezka: str):
        super().__init__("docker", timeout=CISZA_S)
        self._sciezka = sciezka

    def connect(self) -> None:
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._sciezka)


def _gniazdo(k: Kontener) -> str:
    gdzie = k.docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}").decode(errors="replace").strip()
    if not gdzie.startswith("unix://"):
        raise BladDockera("docker_nie_odpowiada")
    return gdzie[len("unix://") :]


def pobierz_obraz(k: Kontener, w: Wydanie, postep: Callable[[int], None]) -> None:
    """Przez gniazdo Dockera, bo `docker pull` bez terminala nie mówi, ile zostało. Przerwane pobieranie Docker wznawia
    od gotowych warstw."""
    if k.ma_obraz(w.obraz):
        return
    nazwa, _, skrot = w.obraz.partition("@")
    gniazdo = _gniazdo(k)
    for przerwa in (*PRZERWY_S, None):
        try:
            _pobierz(gniazdo, nazwa, skrot, w.rozmiar, postep)
            break
        except (OSError, ValueError, http.client.HTTPException, BladSieci):
            if przerwa is None:
                raise BladSieci("obraz się nie pobrał") from None
            time.sleep(przerwa)
    if not k.ma_obraz(w.obraz):
        raise ZlyObraz("zly_podpis")


def _pobierz(gniazdo: str, nazwa: str, skrot: str, rozmiar: int, postep: Callable[[int], None]) -> None:
    p, warstwy, ostatnio = _Gniazdo(gniazdo), {}, -1
    try:
        p.request("POST", f"/images/create?fromImage={quote(nazwa, safe='')}&tag={quote(skrot, safe='')}")
        r = p.getresponse()
        if r.status != 200:
            raise BladSieci(f"Docker odpowiedział {r.status}")
        for wiersz in r:
            d = json.loads(wiersz) if wiersz.strip() else {}
            if d.get("error"):
                if "digest" in d["error"] or "verif" in d["error"]:
                    raise ZlyObraz("zly_podpis")
                if "no space left" in d["error"]:
                    raise ZlyObraz("malo_dysku")
                raise BladSieci("Docker nie pobrał obrazu")
            if d.get("status") == "Downloading":
                warstwy[d.get("id")] = (d.get("progressDetail") or {}).get("current") or 0
                procent = min(99, sum(warstwy.values()) * 100 // rozmiar)
                if procent > ostatnio:
                    ostatnio = procent
                    postep(procent)
    finally:
        p.close()
