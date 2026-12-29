"""Wkłada w zainstalowane pakiety av i pillow-heif biblioteki bez x264 i x265, zbudowane przez media_bez_gpl.sh.

Użycie: python media_podmien.py <site-packages> <katalog z media_bez_gpl.sh>

Biblioteki z pakietów (FFmpeg, libheif i wszystko, co przyszło z nimi) znikają, a nasze dostają ich nazwy, bo po nich
szukają ich pakiety Pythona. Spis plików pakietu (RECORD) zostaje prawdziwy. Gdy pakiet przyjdzie z inną serią bibliotek
niż nasza, skrypt staje i mówi, co poprawić. Maca obsługuje biblioteki_bez_gpl.sh.
"""

import base64
import hashlib
import re
import subprocess
import sys
from pathlib import Path

# Nazwa z pakietu: libavcodec-b09587ce.so.61.19.101 (Linux) albo avcodec-61-<32 znaki>.dll (Windows).
LINUX = re.compile(r"^(?P<nazwa>lib[\w+-]+?)-[0-9a-f]{8}\.so\.(?P<seria>\d+)[\d.]*$")
WINDOWS = re.compile(r"^(?P<nazwa>[\w.+-]+)-[0-9a-f]{32}\.dll$")
# Bez tych bibliotek pakiet się nie wczyta, więc każda musi mieć następcę.
POTRZEBNE = re.compile(r"^(lib)?(av(codec|device|filter|format|util)|sw(resample|scale)|heif)\b")


def klucz(nazwa: str) -> str | None:
    """Wspólna nazwa biblioteki z pakietu i naszej, z numerem serii. None: to nie jest dołączona biblioteka."""
    if m := WINDOWS.match(nazwa):
        return m["nazwa"]
    if m := LINUX.match(nazwa):
        return f"{m['nazwa']}.so.{m['seria']}"
    return nazwa if re.fullmatch(r"lib[\w+-]+\.so\.\d+", nazwa) else None


def wpis(sciezka: str, dane: bytes) -> str:
    suma = base64.urlsafe_b64encode(hashlib.sha256(dane).digest()).rstrip(b"=").decode()
    return f"{sciezka},sha256={suma},{len(dane)}"


def podmien(biblioteki: Path, pakiet: str, nasze: Path) -> int:
    record = next(biblioteki.glob(f"{pakiet}-*.dist-info")) / "RECORD"
    wiersze = record.read_text("utf-8").splitlines()
    stare = {}
    for w in wiersze:
        sciezka = w.split(",", 1)[0].strip('"')
        # Dołączone biblioteki leżą w av.libs i pillow_heif.libs albo (pillow-heif na Windowsie) wprost w site-packages.
        p = Path(sciezka)
        if p.parent.as_posix() in (f"{pakiet}.libs", ".") and re.search(r"\.dll$|\.so\.", p.name):
            stare[sciezka] = klucz(p.name)
    if not stare:
        raise SystemExit(f"Pakiet {pakiet} nie ma dołączonych bibliotek, a miał. Sprawdź media_podmien.py.")
    folder = Path(next(iter(stare))).parent
    nazwy = {k: Path(s).name for s, k in stare.items() if k}
    zamiany = {p.name: nazwy.get(klucz(p.name) or "", p.name) for p in sorted(nasze.iterdir())}
    brak = sorted(k for k in nazwy if POTRZEBNE.match(k) and nazwy[k] not in zamiany.values())
    if brak:
        raise SystemExit(
            f"Pakiet {pakiet} ma inną serię bibliotek niż nasza: {', '.join(brak)}. "
            "Popraw wersje i sumy na początku desktop/media_bez_gpl.sh i desktop/biblioteki_bez_gpl.sh."
        )
    # Najpierw usunięcie, potem nowy plik: uv łączy pliki ze swoją pamięcią podręczną, nadpisanie zmieniłoby i ją.
    for s in stare:
        (biblioteki / s).unlink()
    nowe = []
    for nasza, nazwa in zamiany.items():
        cel = biblioteki / folder / nazwa
        dane = (nasze / nasza).read_bytes()
        if nazwa.endswith(".dll"):
            for skad, dokad in zamiany.items():
                dane = dane.replace(skad.encode(), dokad.encode())  # ta sama długość, nic się nie przesuwa
        cel.write_bytes(dane)
        if not nazwa.endswith(".dll"):
            cel.chmod(0o755)
            zmiany = [["--set-soname", nazwa], ["--set-rpath", "$ORIGIN"]]
            zmiany.append([x for z in zamiany.items() if z[0] != z[1] for x in ("--replace-needed", *z)])
            # Każda zmiana osobno: patchelf 0.14 z Debiana, dostając je razem, wpisuje nazwy nie w te pola.
            for zmiana in filter(None, zmiany):
                subprocess.run(["patchelf", *zmiana, str(cel)], check=True)  # noqa: S603, S607
        nowe.append(wpis((folder / nazwa).as_posix(), cel.read_bytes()))
    zostaja = [w for w in wiersze if w.split(",", 1)[0].strip('"') not in stare]
    record.unlink()
    record.write_text("\n".join(zostaja + nowe) + "\n", "utf-8")
    return len(nowe)


def main() -> None:
    biblioteki, nasze = Path(sys.argv[1]), Path(sys.argv[2])
    ile = sum(podmien(biblioteki, p, nasze / p) for p in ("av", "pillow_heif"))
    print(f"Filmy i zdjęcia HEIC: {ile} bibliotek bez x264 i x265.")


if __name__ == "__main__":
    main()
