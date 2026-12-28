#!/usr/bin/env python3
"""Wydanie dla własnych serwerów: pliki do wgrania, a potem podpis na osobnym komputerze. Niczego nie wysyła.

  wydanie.py spakuj  WERSJA OBRAZ@sha256:… ROZMIAR KLUCZ_PUBLICZNY KATALOG
  wydanie.py podpisz KATALOG KLUCZ_PRYWATNY        komputer z kluczem wydań, nie ten, który buduje obraz

ROZMIAR to bajty do pobrania dla jednego procesora (suma warstw z manifestu w rejestrze). Kolejność wgrywania: README.md."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "src/openkamil"
sys.path.insert(0, str(REPO / "src"))

WSPOLNY = ("__init__", "aktualizacja", "centrala", "klucz_danych", "kontener", "obraz", "powody")
WLASNY = ("__init__", "instalator", "maszyna", "polecenia", "skrzynka", "terminal", "wydanie")
START = "import sys\n\nfrom openkamil.serwer_wlasny.polecenia import main\n\nsys.exit(main(sys.argv[1:]))\n"


def narzedzia(klucz_publiczny: bytes, ustawienia: dict) -> bytes:
    """Jeden plik dla Pythona z systemu. Te same źródła dają zawsze te same bajty, więc skrót da się sprawdzić z repo."""
    pliki = {"__main__.py": START.encode(), "openkamil/__init__.py": b""}
    for paczka, moduly in (("serwer_wspolny", WSPOLNY), ("serwer_wlasny", WLASNY)):
        pliki |= {f"openkamil/{paczka}/{n}.py": (SRC / paczka / f"{n}.py").read_bytes() for n in moduly}
    kontener = REPO / "deploy/wlasny/obraz"
    pliki |= {
        "openkamil/serwer_wlasny/dane/podpisujacy": klucz_publiczny,
        "openkamil/serwer_wlasny/dane/ustawienia.json": json.dumps(ustawienia, sort_keys=True).encode(),
        "openkamil/serwer_wlasny/dane/seccomp.json": (kontener / "seccomp.json").read_bytes(),
        "openkamil/serwer_wlasny/dane/apparmor": (kontener / "apparmor").read_bytes(),
    }
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for nazwa, tresc in sorted(pliki.items()):
            z.writestr(zipfile.ZipInfo(nazwa, (2026, 1, 1, 0, 0, 0)), tresc, zipfile.ZIP_DEFLATED)
    return b.getvalue()


def spakuj(
    wersja: str,
    obraz: str,
    rozmiar: int,
    klucz_publiczny: Path,
    cel: Path,
    adres: str = "https://openkamil.com",
    srodowisko: dict | None = None,
    numer: int | None = None,
) -> dict:
    from openkamil.serwer_wlasny.wydanie import _opis

    klucz = klucz_publiczny.read_text().strip()
    if not klucz.startswith("wydania@openkamil ssh-ed25519 ") or "'" in klucz or "\n" in klucz:
        raise SystemExit("Klucz publiczny ma być jednym wierszem: wydania@openkamil ssh-ed25519 …")
    numer = numer or int(time.time())
    n = narzedzia(klucz.encode() + b"\n", {"adres": adres, "srodowisko": srodowisko or {}})
    opis = {
        "numer": numer,
        "wersja": wersja,
        "obraz": obraz,
        "rozmiar": rozmiar,
        "narzedzia": hashlib.sha256(n).hexdigest(),
        "narzedzia_rozmiar": len(n),
    }
    dane = json.dumps(opis).encode()
    _opis(dane)  # to samo sprawdzi maszyna
    cel.mkdir(parents=True, exist_ok=True)
    (cel / f"narzedzia-{numer}.pyz").write_bytes(n)
    (cel / "wydanie.json").write_bytes(dane)
    shutil.copy(REPO / "deploy/wlasny/obraz/seccomp.json", cel)
    shutil.copy(REPO / "deploy/wlasny/compose.yml", cel)
    skrypt = (REPO / "deploy/wlasny/serwer.sh").read_text()
    (cel / "serwer.sh").write_text(skrypt.replace("@ADRES@", adres).replace("@KLUCZ_WYDAN@", klucz))
    return opis


def podpisz(cel: Path, klucz: Path) -> None:
    """Podpisujemy to, co naprawdę przyszło: skrót narzędzi liczymy tu jeszcze raz."""
    d = json.loads((cel / "wydanie.json").read_text())
    if hashlib.sha256((cel / f"narzedzia-{d['numer']}.pyz").read_bytes()).hexdigest() != d["narzedzia"]:
        raise SystemExit("Narzędzia nie zgadzają się z opisem. Nie podpisuję.")
    (cel / "wydanie.json.sig").unlink(missing_ok=True)
    a = ["ssh-keygen", "-Y", "sign", "-f", str(klucz), "-n", "openkamil-wydanie", str(cel / "wydanie.json")]
    subprocess.run(a, check=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 6 and a[0] == "spakuj":
        print(json.dumps(spakuj(a[1], a[2], int(a[3]), Path(a[4]), Path(a[5])), indent=1))
    elif len(a) == 3 and a[0] == "podpisz":
        podpisz(Path(a[1]), Path(a[2]))
    else:
        sys.exit(__doc__)
