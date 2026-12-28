"""Czy Kamil czyta zdjęcia HEIC z iPhone'a, filmy i nagrania we wszystkich formatach, które obiecuje.

Biblioteki do tego podmienia biblioteki_bez_gpl.sh, więc sprawdzamy je w spakowanym Pythonie. Uruchamia to buduj.sh:
build/kamil/kamil skrypt media_paczki.py
Próbki leżą w tests/probki/media: dwie sekundy tonu 440 Hz, a na zdjęciu i filmach lewa połowa czerwona, prawa niebieska.
HEIC, MOV (HEVC), MP4 (H.264) i M4A zapisały programy Apple. Inny folder ze zdjęciami i filmami: MEDIA_PACZKI=<folder>,
wtedy sprawdzamy tylko, czy każdy plik się otwiera.
"""

import io
import os
from pathlib import Path

import av
import numpy as np
from faster_whisper import decode_audio
from PIL import Image

from openkamil import nagrania, obrazy
from openkamil.pamiec import BladPamieci

PROBKI = Path(__file__).resolve().parents[1] / "tests" / "probki" / "media"


def sprawdz(warunek: object, brak: str) -> None:
    if not warunek:
        raise SystemExit(f"Kamil źle czyta zdjęcia, filmy albo nagrania: {brak}")


def dzwiek(p: Path) -> np.ndarray:
    return np.concatenate([x for _, x in nagrania.kawalki(p.read_bytes(), p.name)])


def ton(x: np.ndarray) -> float:
    return float(np.argmax(np.abs(np.fft.rfft(x))) * nagrania.HZ / len(x))


def polowy(obraz: np.ndarray, nazwa: str) -> None:
    w, s = obraz.shape[0] // 2, obraz.shape[1]
    lewa, prawa = obraz[w, s // 4].astype(int), obraz[w, 3 * s // 4].astype(int)
    sprawdz(lewa[0] > lewa[2] + 100 and prawa[2] > prawa[0] + 100, f"{nazwa}: złe kolory {lewa} {prawa}")


def klatka(p: Path) -> np.ndarray:
    with av.open(str(p)) as k:
        return next(k.decode(video=0)).to_ndarray(format="rgb24")


def probki() -> None:
    zdjecie = Image.open(io.BytesIO(obrazy.przygotuj(PROBKI / "probka.heic").dane))
    sprawdz(zdjecie.width * 3 == zdjecie.height * 4, f"probka.heic: rozmiar {zdjecie.size}")
    polowy(np.asarray(zdjecie.convert("RGB")), "probka.heic")
    for koncowka in sorted(nagrania.DZWIEK):
        p = PROBKI / f"probka{koncowka}"
        x = dzwiek(p)
        sprawdz(1.8 < len(x) / nagrania.HZ < 2.3, f"{p.name}: {len(x) / nagrania.HZ:.2f} s zamiast 2 s")
        sprawdz(abs(ton(x) - 440) < 5, f"{p.name}: ton {ton(x):.0f} Hz zamiast 440")
        sprawdz(len(decode_audio(io.BytesIO(p.read_bytes()))) > 1.8 * nagrania.HZ, f"{p.name}: dyktowanie")
    for film in ("probka.mov", "probka.mp4"):
        polowy(klatka(PROBKI / film), film)
    print(f"Zdjęcie HEIC, 2 filmy i nagrania w {len(nagrania.DZWIEK)} formatach: odczytane.")


def wlasne(folder: Path) -> None:
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() in (".heic", ".heif"):
            try:
                o = obrazy.przygotuj(p)
            except BladPamieci as e:
                print(p.name, "BŁĄD:", e)
                continue
            print(p.name, f"{o.oryg_szer}x{o.oryg_wys}", o.mime)
        elif nagrania.dzwiek(p):
            with av.open(str(p)) as k:
                obraz, glos = bool(k.streams.video), bool(k.streams.audio)
            print(
                p.name,
                klatka(p).shape if obraz else "bez obrazu",
                f"{len(dzwiek(p)) / nagrania.HZ:.1f} s" if glos else "bez dźwięku",
            )


if __name__ == "__main__":
    folder = os.environ.get("MEDIA_PACZKI")
    wlasne(Path(folder)) if folder else probki()
