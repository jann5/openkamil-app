"""Które pliki idą do człowieka, wybiera Kamil.

Plik nie wychodzi dlatego, że powstał: źródła, wersje próbne i paczka strony, która działa już pod adresem, zostają u
Kamila. Do rozmowy idzie to, co wskazał `plik_wyslij` z krótkim powodem, albo narzędzie, które z nazwy oddaje plik
(zrzut z do_rozmowy=true, lista z karty). `Praca.pliki` to nadal wszystko, co powstało.

Druga strona: raport, arkusz albo film, o który ktoś prosił, nie może zostać niezauważony. Gdy Kamil zrobił pliki i nic
o nich nie postanowił, przed końcem pytamy jego, nie człowieka (`pytanie`)."""

from __future__ import annotations

import hashlib
import logging
import re
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

NA_LISCIE = 10
_MAX_PDF = 64 * 1024 * 1024
# Data zapisu i numer kopii: ten sam dokument zrobiony drugi raz różni się tylko nimi.
_DATY_PDF = re.compile(
    rb"/(?:CreationDate|ModDate)\s*(?:\([^)]*\)|<[^>]*>)|/ID\s*\[[^\]]*\]"
    rb"|<xmp:(?:CreateDate|ModifyDate|MetadataDate)>[^<]*<|<xmpMM:(?:DocumentID|InstanceID)>[^<]*<"
)


@dataclass
class Wybor:
    pliki: dict[Path, str] = field(default_factory=dict)  # co idzie do człowieka -> dlaczego
    postanowione: bool = False  # Kamil świadomie zdecydował (także: nic nie załączam) i nic nowego nie powstało

    def wskaz(self, plik: Path, powod: str = "", *, samo: bool = False) -> None:
        """`samo`: oddało go narzędzie (zrzut, lista z karty), więc o pozostałych plikach nadal nic nie postanowiono."""
        self.pliki[plik] = powod.strip() or self.pliki.get(plik, "")
        self.postanowione = self.postanowione or not samo

    def cofnij(self, pliki: Iterable[Path] | None = None) -> list[Path]:
        """Tych plików jednak nie wysyłamy (None: żadnego). Zwraca cofnięte."""
        cofniete = [f for f in (list(self.pliki) if pliki is None else pliki) if f in self.pliki]
        for f in cofniete:
            del self.pliki[f]
        return cofniete

    def powstal(self) -> None:
        """Nowy plik: „nic nie załączam” sprzed chwili go nie dotyczy."""
        self.postanowione = self.postanowione and bool(self.pliki)

    def gotowe(self) -> tuple[Path, ...]:
        return tuple(f for f in self.pliki if f.is_file())


def zostaja(wszystkie: Iterable[Path], wybor: Wybor) -> tuple[Path, ...]:
    return tuple(f for f in wszystkie if f not in wybor.pliki and f.is_file())


def nierozstrzygniete(wszystkie: Iterable[Path], wybor: Wybor) -> tuple[Path, ...]:
    """Pliki, o których Kamil jeszcze nic nie postanowił."""
    return () if wybor.postanowione else zostaja(wszystkie, wybor)


def opisane(wybor: Wybor) -> list[str]:
    return [f"{f.name} ({powod})" if powod else f.name for f, powod in wybor.pliki.items()]


def nazwy(pliki: Iterable[Path]) -> str:
    n = [f.name for f in pliki]
    return ", ".join(n[:NA_LISCIE]) + (f" i {len(n) - NA_LISCIE} innych" if len(n) > NA_LISCIE else "")


def pytanie(pliki: Iterable[Path]) -> str:
    """Do Kamila, zanim odpowiedź pójdzie do człowieka: zrobił pliki i o żadnym nie postanowił."""
    return (
        f"Powstały pliki, których jeszcze nie ma w odpowiedzi: {nazwy(pliki)}. Człowiek ich nie dostanie, dopóki ich nie "
        "wskażesz. Zdecyduj teraz: jeżeli któryś jest wynikiem, o który prosił (raport, arkusz, grafika, film, dokument "
        "do otwarcia) albo prosił o sam plik, wywołaj plik_wyslij z tym plikiem i krótkim powodem. Jeżeli to materiał "
        "roboczy, źródła albo paczka czegoś, co już działa pod adresem lub jest zapisane w narzędziu, wywołaj plik_wyslij z "
        "pliki=[]; w odpowiedzi ma wtedy być link albo zdanie, co i gdzie się zmieniło. Nie rób niczego od nowa."
    )


def o_niewyslanych(nazwy_plikow: list[str]) -> str:
    """Dopisek, gdy Kamil wraca do sesji, w której zadał pytania: pliki zrobione przed nimi nie przyszły tu z nim."""
    if not nazwy_plikow:
        return ""
    return (
        f"\n\n[OpenKamil: pliki, które zrobiłeś w tej rozmowie i zostały u Ciebie: {', '.join(nazwy_plikow)}. Gdy któryś "
        "jest wynikiem tego zlecenia, wskaż go przez plik_wyslij.]"
    )


# --- czy to ten sam plik ----------------------------------------------------------------------------------------------
def odcisk(plik: Path) -> str:
    """Skrót treści bez dat zapisu: ten sam arkusz, dokument, PDF albo ZIP zrobiony drugi raz ma ten sam odcisk."""
    try:
        if zipfile.is_zipfile(plik):  # także xlsx, docx i pptx
            with zipfile.ZipFile(plik) as z:
                spis = sorted(
                    (i.filename, i.CRC, i.file_size)
                    for i in z.infolist()
                    if not i.is_dir() and i.filename != "docProps/core.xml"
                )
            if spis:
                return "z" + hashlib.sha256(repr(spis).encode()).hexdigest()
        if plik.suffix.lower() == ".pdf" and plik.stat().st_size <= _MAX_PDF:
            return "p" + hashlib.sha256(_DATY_PDF.sub(b"", plik.read_bytes())).hexdigest()
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError):
        log.debug("odcisk pliku z całej treści", exc_info=True)
    with plik.open("rb") as f:
        return "t" + hashlib.file_digest(f, "sha256").hexdigest()
