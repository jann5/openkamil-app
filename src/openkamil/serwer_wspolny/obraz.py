"""Obraz Kamila z podpisem. Maszyna przyjmuje tylko obraz, którego opis (manifest.json) podpisał klucz wydań OpenKamil.

Podpis sprawdza `ssh-keygen -Y verify`: jest w każdym Ubuntu, a klucz publiczny leży na maszynie od przygotowania. Prywatny
nie leży ani na maszynie budującej, ani na serwerach, ani w magazynie, więc podmieniony plik z magazynu tu nie wejdzie.
`numer` w opisie rośnie z każdym wydaniem: starszego niż ostatnio przyjęty maszyna nie weźmie (nikt nie cofnie jej do
wersji z dziurą). Własne cofnięcie po nieudanej aktualizacji idzie z obrazu, który już jest na maszynie."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .centrala import Centrala, Odmowa
from .kontener import Kontener

PRZESTRZEN = "openkamil-obraz"
PODPISUJACY = "wydania@openkamil"
WERSJA = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,63}")
MAX_OBRAZ = 6 * 1024**3


class ZlyObraz(Exception):
    """`powod`: zly_podpis, stara_wersja, brak_wersji albo malo_dysku."""

    def __init__(self, powod: str):
        super().__init__(powod)
        self.powod = powod


@dataclass(frozen=True)
class Obraz:
    wersja: str
    numer: int
    obraz: str  # nazwa w Dockerze, np. openkamil-serwer:2026.12.22
    rozmiar: int
    sha256: str


def sprawdz_podpis(
    dane: bytes, podpis: Path, klucze: Path, program: str = "ssh-keygen", przestrzen: str = PRZESTRZEN
) -> bool:
    a = [program, "-Y", "verify", "-f", str(klucze), "-I", PODPISUJACY, "-n", przestrzen, "-s", str(podpis)]
    try:
        return subprocess.run(a, input=dane, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def opis(dane: bytes, wersja: str) -> Obraz:
    try:
        d = json.loads(dane)
        o = Obraz(d["wersja"], d["numer"], d["obraz"], d["rozmiar"], d["sha256"])
        dobry = (
            o.wersja == wersja
            and o.obraz == f"openkamil-serwer:{wersja}"
            and type(o.numer) is int
            and type(o.rozmiar) is int
            and 0 < o.rozmiar <= MAX_OBRAZ
            and bool(re.fullmatch(r"[0-9a-f]{64}", o.sha256))
        )
    except (ValueError, KeyError, TypeError):
        dobry = False
    if not dobry:
        raise ZlyObraz("zly_podpis")
    return o


def pobierz(c: Centrala, k: Kontener, wersja: str, klucze: Path, ostatni_numer: int, robocze: Path) -> Obraz:
    """Sprawdza podpis, zanim pobierze cokolwiek dużego, i skrót całego pliku, zanim odda go Dockerowi."""
    if not WERSJA.fullmatch(wersja):
        raise ZlyObraz("brak_wersji")
    baza, plik, podpis = f"/maszyna/obraz/{wersja}", robocze / "obraz.tar.gz", robocze / "manifest.sig"
    try:
        manifest = c.maly_plik(f"{baza}/manifest.json")
        podpis.write_bytes(c.maly_plik(f"{baza}/manifest.json.sig"))
        if not sprawdz_podpis(manifest, podpis, klucze):
            raise ZlyObraz("zly_podpis")
        o = opis(manifest, wersja)
        if o.numer < ostatni_numer:
            raise ZlyObraz("stara_wersja")
        if k.ma_obraz(o.obraz):
            return o
        if shutil.disk_usage(robocze).free < 4 * o.rozmiar:  # plik i rozpakowane warstwy
            raise ZlyObraz("malo_dysku")
        c.pobierz(f"{baza}/obraz.tar.gz", plik, o.rozmiar, o.sha256)
        k.wczytaj_obraz(plik)
        if not k.ma_obraz(o.obraz):
            raise ZlyObraz("zly_podpis")
        return o
    except Odmowa:
        raise ZlyObraz("brak_wersji") from None
    finally:
        podpis.unlink(missing_ok=True)
        plik.unlink(missing_ok=True)
