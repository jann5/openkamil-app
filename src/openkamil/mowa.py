"""Dyktowanie: nagranie głosu z aplikacji zamienia się w tekst na tym komputerze.

Liczy otwarty model Whisper (faster-whisper, licencja MIT) na komputerze człowieka: głos nie wychodzi poza komputer
i nie trzeba żadnego płatnego klucza. Model (ok. 1,6 GB) pobiera się raz, przy pierwszym nagraniu, do katalogu danych.
Na Macu z procesorem Apple liczy karta graficzna (kilkanaście sekund mowy w 1–2 s), gdzie indziej procesor.
Po 10 minutach bez dyktowania model zwalnia pamięć; następne nagranie wczytuje go z dysku w 2–3 s.

Ten sam model przepisuje głosówki i nagrania z rozmów (nagrania.py): długie nagranie idzie kawałkami, więc dyktowanie
nie czeka na koniec godzinnego spotkania.

Treści nagrań ani tekstu nie zapisujemy i nie logujemy."""

from __future__ import annotations

import io
import logging
import os
import platform
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from openkamil.jeden import jeden_na_proces

log = logging.getLogger(__name__)

MAX_NAGRANIE = 25 * 1024 * 1024  # ok. 25 minut nagrania Opus z przeglądarki
MAX_SEKUND = 15 * 60
BEZCZYNNOSC_S = 600
CZEKAJ_NA_MODEL_S = 1800  # pierwsze pobranie na wolnym łączu
PROBKI_NA_SEKUNDE = 16000
# Przybliżone rozmiary modeli: do paska postępu przy pierwszym pobraniu.
ROZMIARY = {
    "large-v3-turbo": 1_624_000_000,
    "large-v3": 3_087_000_000,
    "medium": 1_528_000_000,
    "small": 484_000_000,
    "base": 145_000_000,
    "tiny": 75_000_000,
}
# Whisper na ciszy albo szumie „słyszy” podpisy z filmów, na których się uczył. Taki tekst to nie dyktowanie.
ZMYSLONE = (
    "napisy stworzone przez społeczność amara.org",
    "napisy wykonane przez społeczność amara.org",
    "subtitles by the amara.org community",
    "dziękuję za uwagę.",
    "dzięki za obejrzenie!",
    "thank you for watching.",
    "thanks for watching!",
)
NIE_POBRANO = "Nie udało się pobrać rozpoznawania mowy. Sprawdź internet i spróbuj jeszcze raz."
NIE_ODCZYTANO = "Nie mogę odczytać tego nagrania. Nagraj jeszcze raz."


class BladMowy(Exception):
    def __init__(self, komunikat: str, status: int = 400) -> None:
        super().__init__(komunikat)
        self.komunikat = komunikat
        self.status = status


@dataclass(frozen=True)
class StanMowy:
    gotowe: bool
    # Procent pierwszego pobrania modelu; None, gdy nic się nie pobiera.
    pobieranie: int | None
    blad: str | None


@dataclass(frozen=True)
class Odcinek:
    start: float  # sekundy od początku kawałka
    tekst: str


class Model(Protocol):
    def przepisz(self, dane: bytes, jezyk: str | None) -> str: ...

    def odcinki(self, dzwiek: Any, jezyk: str | None) -> list[Odcinek]: ...


def _rozmiar(katalog: Path) -> int:
    n = 0
    for p in katalog.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                n += p.stat().st_size
        except OSError:
            continue
    return n


class Mowa:
    def __init__(self, katalog: Path, model: str, wczytaj: Callable[[str, Path], Model] | None = None) -> None:
        self._katalog = katalog
        self._nazwa = model
        self._wczytaj = wczytaj or wczytaj_whisper
        self._model: Model | None = None
        self._watek: threading.Thread | None = None
        self._blad: str | None = None
        self._ostatnio = 0.0
        self._stan = threading.Lock()
        self._licz = threading.Lock()  # jedno przepisywanie naraz: model liczy na całej karcie graficznej

    def stan(self) -> StanMowy:
        with self._stan:
            if self._model is not None:
                return StanMowy(True, None, None)
            laduje = self._watek is not None and self._watek.is_alive()
            blad = self._blad
        procent = None
        if laduje:
            calosc = ROZMIARY.get(self._nazwa)
            procent = 0
            if calosc and self._katalog.exists():
                # Model już na dysku: zostało tylko wczytanie (aplikacja pisze „Uruchamiam…”, nie „Pobieram 97%”).
                procent = 100 if self.na_dysku() else min(99, _rozmiar(self._katalog) * 100 // calosc)
        return StanMowy(False, procent, None if laduje else blad)

    def na_dysku(self) -> bool:
        """Czy model jest już pobrany (inaczej pierwsze nagranie czeka na pobranie ok. 1,6 GB)."""
        if self._model is not None:
            return True
        calosc = ROZMIARY.get(self._nazwa)
        if not calosc or not self._katalog.exists():
            return False
        pobiera = any(p.name.endswith(".incomplete") for p in self._katalog.rglob("*"))
        return not pobiera and _rozmiar(self._katalog) >= calosc * 0.9

    def przygotuj(self) -> StanMowy:
        """Pobiera i wczytuje model w tle (aplikacja woła to już przy naciśnięciu mikrofonu)."""
        with self._stan:
            if self._model is None and not (self._watek and self._watek.is_alive()):
                self._blad = None
                self._watek = threading.Thread(target=self._laduj, name="mowa-model", daemon=True)
                self._watek.start()
        return self.stan()

    def _laduj(self) -> None:
        try:
            m = self._wczytaj(self._nazwa, self._katalog)
        except Exception as e:  # noqa: BLE001
            log.warning("Rozpoznawanie mowy: model %s się nie wczytał (%s)", self._nazwa, type(e).__name__)
            with self._stan:
                self._blad = NIE_POBRANO
            return
        with self._stan:
            self._model = m
            self._ostatnio = time.monotonic()
        threading.Thread(target=self._zwalniaj, name="mowa-zwalnianie", daemon=True).start()

    def _zwalniaj(self) -> None:
        while True:
            time.sleep(60)
            with self._licz, self._stan:
                if self._model is None:
                    return
                if time.monotonic() - self._ostatnio > BEZCZYNNOSC_S:
                    self._model = None
                    return

    def przepisz(self, dane: bytes, jezyk: str | None = None, czekaj_s: float = CZEKAJ_NA_MODEL_S) -> str:
        """Tekst z nagrania. Czeka na pierwsze pobranie modelu (aplikacja pokazuje w tym czasie postęp z `stan`)."""
        if not dane:
            raise BladMowy("Nagranie jest puste. Nagraj jeszcze raz.")
        if len(dane) > MAX_NAGRANIE:
            raise BladMowy("Nagranie jest za długie. Nagraj krócej, do 15 minut.", 413)
        return oczysc(self._z_modelem(lambda m: m.przepisz(dane, jezyk), czekaj_s))

    def odcinki(self, dzwiek: Any, jezyk: str | None = None, czekaj_s: float = CZEKAJ_NA_MODEL_S) -> list[Odcinek]:
        """Kawałek dłuższego nagrania (próbki 16 kHz): zdania z czasem, bez ciszy i zmyślonych podpisów."""
        surowe = self._z_modelem(lambda m: m.odcinki(dzwiek, jezyk), czekaj_s)
        return [Odcinek(o.start, t) for o in surowe if (t := oczysc(o.tekst))]

    def _z_modelem[T](self, licz: Callable[[Model], T], czekaj_s: float) -> T:
        """Jedno liczenie na wczytanym modelu; czeka na pobranie i na swoją kolej."""
        koniec = time.monotonic() + czekaj_s
        self.przygotuj()
        while True:
            with self._licz:
                with self._stan:
                    m, blad = self._model, self._blad
                    laduje = self._watek is not None and self._watek.is_alive()
                    if m is not None:
                        self._ostatnio = time.monotonic()
                if m is not None:
                    wynik = licz(m)
                    with self._stan:
                        self._ostatnio = time.monotonic()
                    return wynik
            if not laduje:
                if blad:
                    raise BladMowy(blad, 503)  # następne nagranie spróbuje pobrać jeszcze raz
                self.przygotuj()  # model zwolnił pamięć w międzyczasie
            if time.monotonic() > koniec:
                raise BladMowy("Rozpoznawanie mowy jeszcze się pobiera. Spróbuj za chwilę.", 503)
            time.sleep(0.25)


def oczysc(tekst: str) -> str:
    t = " ".join(tekst.split())
    return "" if t.lower() in ZMYSLONE else t


class Whisper:
    """faster-whisper: karta graficzna Maca (MPS) z zapasem na procesor, gdy karta odmówi."""

    def __init__(self, nazwa: str, katalog: Path) -> None:
        from faster_whisper import WhisperModel

        self._nazwa, self._katalog, self._klasa = nazwa, katalog, WhisperModel
        self._model: Any = None
        if sys.platform == "darwin" and platform.machine() == "arm64":
            try:
                self._model = WhisperModel(nazwa, device="mps", compute_type="float16", download_root=str(katalog))
            except Exception as e:  # noqa: BLE001
                log.info("Rozpoznawanie mowy: karta graficzna niedostępna (%s), liczę na procesorze", type(e).__name__)
        if self._model is None:
            self._na_procesorze()

    def _na_procesorze(self) -> None:
        self._model = self._klasa(self._nazwa, device="cpu", compute_type="int8", download_root=str(self._katalog))

    def przepisz(self, dane: bytes, jezyk: str | None) -> str:
        from faster_whisper import decode_audio

        try:
            dzwiek = decode_audio(io.BytesIO(dane), sampling_rate=PROBKI_NA_SEKUNDE)
        except Exception:  # noqa: BLE001
            raise BladMowy(NIE_ODCZYTANO) from None
        if len(dzwiek) > MAX_SEKUND * PROBKI_NA_SEKUNDE:
            raise BladMowy("Nagranie jest za długie. Nagraj krócej, do 15 minut.", 413)
        return " ".join(o.tekst for o in self.odcinki(dzwiek, jezyk))

    def odcinki(self, dzwiek: Any, jezyk: str | None) -> list[Odcinek]:
        if not len(dzwiek):
            return []
        try:
            return self._licz(dzwiek, jezyk)
        except BladMowy:
            raise
        except Exception as e:  # noqa: BLE001
            if str(getattr(self._model, "device", "")) == "cpu":
                raise
            log.info("Rozpoznawanie mowy: błąd na karcie graficznej (%s), przechodzę na procesor", type(e).__name__)
            self._na_procesorze()
            return self._licz(dzwiek, jezyk)

    def _licz(self, dzwiek: Any, jezyk: str | None) -> list[Odcinek]:
        # Język rozpoznaje sam model (dyktujesz po polsku albo po angielsku). Gdy nie jest pewny, bierze język aplikacji.
        odcinki, info = self._model.transcribe(dzwiek, language=None, vad_filter=True, beam_size=5)
        if jezyk and info.language != jezyk and info.language_probability < 0.6:
            odcinki, info = self._model.transcribe(dzwiek, language=jezyk, vad_filter=True, beam_size=5)
        return [Odcinek(float(o.start), o.text.strip()) for o in odcinki]


def wczytaj_whisper(nazwa: str, katalog: Path) -> Model:
    # Pobranie zwykłym HTTPS do katalogu danych: bez telemetrii i bez osobnego magazynu w katalogu domowym.
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    katalog.mkdir(parents=True, exist_ok=True)
    return Whisper(nazwa, katalog)


@jeden_na_proces
def mowa() -> Mowa:
    from openkamil.config import ustawienia

    u = ustawienia()
    return Mowa(Path(u.katalog_danych) / "mowa", u.mowa_model)
