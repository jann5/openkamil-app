"""„Zrób z tego PDF” przy pliku: Word, Excel albo prezentacja jako PDF, bez pytania modelu i bez zmiany oryginału."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
import threading
from pathlib import Path

from openkamil import cudze_pliki, na_pdf, pliki_zlecen, podglad_plikow, rodzaje_plikow
from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci

NIE_TEN_RODZAJ = "Z tego rodzaju pliku nie da się zrobić PDF. Da się z Worda, Excela i prezentacji."
NIE_UDALO = "Nie udało się zrobić PDF z tego pliku."
NIE_WYSZLO = (
    f"{NIE_UDALO} Może mieć hasło, być uszkodzony albo mieć bardzo długi arkusz. "
    "Otwórz go i zapisz jako PDF w programie, w którym powstał."
)
NIE_OTWARTY = "Serwer nie dał rady zamienić tego pliku w całości. Napisz do Kamila, żeby zrobił PDF po kawałku, albo zapisz go jako PDF u siebie."
BRAK_MIEJSCA = "Nie udało się tego zapisać. Sprawdź, czy na dysku jest wolne miejsce."
_zapis = threading.Lock()  # dwa szybkie kliknięcia robią jeden plik


def zrob(p: Path) -> tuple[Path, bool]:
    """(PDF wśród plików zleceń, czy układ jest uproszczony). Ten sam plik drugi raz: ten sam PDF."""
    if rodzaje_plikow.rodzaj(p) == ".zaszyfrowany":  # nowy Word czy Excel z hasłem wygląda w środku inaczej
        raise pliki_zlecen.BladPliku(422, f"{NIE_UDALO} {na_pdf.HASLO}")
    if not na_pdf.umie(p):
        raise pliki_zlecen.BladPliku(422, NIE_TEN_RODZAJ)
    znak = hashlib.sha256(str(p.resolve()).encode() + p.read_bytes()).hexdigest()[:16]
    folder = ustawienia().katalog_danych / pliki_zlecen.KORZEN_WYNIKOW / f"pdf-{znak}"
    cel = folder / f"{p.stem}.pdf"
    prosty = not podglad_plikow.wierny(p.suffix.lower())
    with _zapis:
        if cel.is_file():
            return cel, prosty
        with tempfile.TemporaryDirectory() as tmp:
            try:
                gotowy = na_pdf.zamien([p], Path(tmp)).pliki[p]
            except cudze_pliki.NieOtwarty as e:
                raise pliki_zlecen.BladPliku(422, NIE_OTWARTY) from e
            except BladPamieci as e:  # jej zdanie mówi modelowi, co zrobić; człowiekowi mówimy swoje
                raise pliki_zlecen.BladPliku(422, getattr(e, "dla_czlowieka", "") or NIE_WYSZLO) from e
            robocze = folder / ".robocze"  # urwany zapis nie zostawia na liście pół pliku
            try:
                robocze.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(gotowy, robocze / cel.name)
                (robocze / cel.name).replace(cel)
            except OSError as e:
                raise pliki_zlecen.BladPliku(507, BRAK_MIEJSCA) from e
            finally:
                shutil.rmtree(robocze, ignore_errors=True)
    return cel, prosty
