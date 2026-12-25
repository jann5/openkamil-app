"""Podgląd pliku w oknie aplikacji: człowiek klika plik i od razu widzi, co w nim jest, bez pobierania i szukania programu.

- PDF i zdjęcia: strona po stronie jako obraz (ten sam kod, którym Kamil ogląda swoje pliki: podglad_plikow, obrazy).
- Word, Excel, prezentacja i inne dokumenty: Szybki podgląd macOS (`qlmanage`) jako HTML, w całości i z każdą kartą
  arkusza. Człowiek widzi więc to samo, co po naciśnięciu spacji w Finderze. RTF i ODT zamienia `textutil` z macOS.
  Bez qlmanage (serwer, Windows) dokument staje się PDF-em przez LibreOffice i widać go strona po stronie, a CSV jest
  zwykłą tabelą.
- Zwykły tekst: sama treść.
- Reszta: brak podglądu z powodem; okno proponuje wtedy otwarcie w programie albo folder.

Powód jest kodem, nie zdaniem: słowa dobiera okno w języku człowieka. Dokument bywa od obcej osoby, więc HTML nie ma
skryptów, a jego CSP nie pozwala niczego wczytać z sieci; okno pokazuje go w ramce `sandbox`.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import html
import io
import mimetypes
import re
import shutil
import subprocess  # noqa: S404 - tylko qlmanage, textutil i otwarcie pliku w programie, stałe argv
import sys
import tempfile
import threading
from collections import OrderedDict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from openkamil import nagrania, obrazy, podglad_plikow
from openkamil.pamiec import BladPamieci

Rodzaj = Literal["strony", "dokument", "tekst", "brak"]
Powod = Literal["nieznany", "nie_da_sie", "za_duzy"]

DOKUMENTY = podglad_plikow.BIURO | {".csv"}
TEKST = {".txt", ".md", ".log", ".json", ".xml", ".yaml", ".yml", ".tsv", ".sql", ".srt", ".vtt", ".ics", ".vcf"}
MAX_TEKST = 300_000  # znaków; dłuższy tekst i tak czyta się w edytorze
MAX_DOKUMENT = 20 * 1024 * 1024  # plik do Szybkiego podglądu
CZAS_PODGLADU = 30
MAX_HTML = 15 * 1024 * 1024  # wszystkie karty razem
# Otwieramy same dokumenty i nagrania. Programy, skrypty, strony i arkusze z makrami zostają przy „Pokaż w folderze”.
OTWIERANE = (
    (DOKUMENTY - {".xlsm"})
    | obrazy.OBRAZY
    | nagrania.DZWIEK
    | {".pdf", ".txt", ".md", ".ics", ".vcf", ".pages", ".numbers", ".key"}
)
MAX_WIERSZY = 4096  # Szybki podgląd po cichu kończy na tym wierszu każdą kartę arkusza
TEXTUTIL = {".rtf", ".odt"}  # Szybki podgląd nie zapisuje ich jako HTML
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; font-src data:"
_GLOWA = f'<meta http-equiv="Content-Security-Policy" content="{CSP}"><base target="_blank">'

# Szybki podgląd rysuje w punktach i od samego brzegu. Powiększamy do rozmiaru z Worda i Excela i dajemy marginesy,
# a kartkę i slajd stawiamy na środku. W wąskim oknie bez powiększenia, żeby nie trzeba było przewijać w bok.
_WYGLAD = "<style>html{zoom:1.33}@media(max-width:840px){html{zoom:1}}body{margin:%s!important;%s}</style>"
_KARTKA = _WYGLAD % ("12px auto", "width:fit-content")
_ARKUSZ = _WYGLAD % ("12px", "")
_CIAGLY = _WYGLAD % ("24px auto", "max-width:560px;padding:0 16px")

_KARTA = re.compile(r'<div class="TabHeader">(.*?)</div>\s*<a href="([^"/]+\.html)"', re.S)
_SKRYPT = re.compile(r"<script\b.*?</script\s*>", re.S | re.I)
_STYL = re.compile(r'<link\b[^>]*?\bhref="([^"/]+\.css)"[^>]*>', re.I)
_ZASOB = re.compile(r"""(?<=["'(])[\w.-]+\.(?:png|jpe?g|gif|tiff?|bmp|svg|pdf|webp)(?=["')])""", re.I)


@dataclass(frozen=True)
class Karta:
    nazwa: str
    html: str
    urwana: bool = False  # długa karta arkusza: jest sam początek


@dataclass(frozen=True)
class Podglad:
    rodzaj: Rodzaj
    stron: int = 0
    proporcje: float | None = None  # szerokość do wysokości pierwszej strony: miejsce na strony, zanim się wczytają
    karty: list[Karta] = field(default_factory=list)
    tekst: str = ""
    uciety: bool = False
    powod: Powod | None = None


def _brak(powod: Powod) -> Podglad:
    return Podglad("brak", powod=powod)


def przygotuj(p: Path) -> Podglad:
    roz = p.suffix.lower()
    if roz in obrazy.OBRAZY:
        return Podglad("strony", stron=1) if p.stat().st_size <= obrazy.MAX_ROZMIAR_PLIKU else _brak("za_duzy")
    if roz == ".pdf":
        return _pdf(p)
    if roz in TEKST:
        return _tekst(p)
    if roz in DOKUMENTY:
        return _dokument(p)
    return _brak("nieznany")


def strona(p: Path, nr: int) -> tuple[bytes, str]:
    """Obraz strony PDF-a albo samo zdjęcie (HEIC jako JPG). BladPamieci, gdy się nie da."""
    if p.suffix.lower() in obrazy.OBRAZY:
        o = obrazy.przygotuj(p)
        return o.dane, o.mime
    with jako_pdf(p) as pdf:
        o = podglad_plikow.podglad(pdf, [nr])
        return o.dane, o.mime


def _pdf(p: Path) -> Podglad:
    try:
        stron, proporcje = podglad_plikow.strony_pdf(p)
    except BladPamieci:
        return _brak("nie_da_sie")
    return Podglad("strony", stron=stron, proporcje=proporcje)


def _tekst(p: Path) -> Podglad:
    with p.open("rb") as f:
        dane = f.read(MAX_TEKST * 4)
    for kodowanie in ("utf-8-sig", "cp1250"):
        try:
            t = dane.decode(kodowanie)
            break
        except UnicodeDecodeError as e:
            # Ucięty w połowie znak na końcu dużego pliku to nadal UTF-8.
            if kodowanie == "utf-8-sig" and e.start > len(dane) - 4:
                t = dane[: e.start].decode(kodowanie)
                break
    else:
        t = dane.decode("utf-8", "replace")
    return Podglad("tekst", tekst=t[:MAX_TEKST], uciety=len(t) > MAX_TEKST or p.stat().st_size > len(dane))


def _qlmanage() -> str | None:
    return shutil.which("qlmanage", path="/usr/bin") if sys.platform == "darwin" else None


def _dokument(p: Path) -> Podglad:
    if _qlmanage() is None and p.suffix.lower() != ".csv" and not podglad_plikow.ma_czym(p.suffix.lower()):
        return _brak("nieznany")
    if p.stat().st_size > MAX_DOKUMENT:
        return _brak("za_duzy")
    if _qlmanage() is None:
        return _tabela(p) if p.suffix.lower() == ".csv" else _strony_dokumentu(p)
    try:
        karty = karty_html(p, _wyglad(p.suffix.lower()))
    except (OSError, subprocess.SubprocessError):
        return _brak("nie_da_sie")
    if sum(len(k.html) for k in karty) > MAX_HTML:
        return _brak("za_duzy")
    return Podglad("dokument", karty=karty)


# Zamiana trwa kilka sekund, a okno pyta o każdą stronę osobno, więc ostatnie PDF-y czekają. W pamięci, nie na dysku:
# po usuniętym dokumencie nie zostaje kopia.
_GOTOWE = 48 * 1024 * 1024
_pdfy: OrderedDict[str, bytes] = OrderedDict()
_zamiana = threading.Lock()


def _pdf_dokumentu(p: Path) -> bytes:
    from openkamil import na_pdf  # na_pdf korzysta z tego pliku

    with p.open("rb") as f:
        klucz = hashlib.file_digest(f, "sha256").hexdigest() + p.name
    with _zamiana:
        if klucz not in _pdfy:
            with tempfile.TemporaryDirectory(prefix="podglad-") as tmp:
                _pdfy[klucz] = na_pdf.zamien([p], Path(tmp), do_wgladu=True).pliki[p].read_bytes()
        _pdfy.move_to_end(klucz)
        while len(_pdfy) > 1 and sum(map(len, _pdfy.values())) > _GOTOWE:
            _pdfy.popitem(last=False)
        return _pdfy[klucz]


def stronami(p: Path) -> bool:
    """Czy okno pokazuje ten plik jako strony PDF-a."""
    return p.suffix.lower() == ".pdf" or (p.suffix.lower() in podglad_plikow.BIURO and _qlmanage() is None)


@contextmanager
def jako_pdf(p: Path) -> Iterator[Path]:
    """PDF, którego strony widać w oknie: ten plik albo dokument zamieniony przez LibreOffice."""
    if p.suffix.lower() not in podglad_plikow.BIURO:
        yield p
        return
    with tempfile.TemporaryDirectory(prefix="podglad-") as tmp:
        pdf = Path(tmp) / "plik.pdf"
        pdf.write_bytes(_pdf_dokumentu(p))
        yield pdf


def _strony_dokumentu(p: Path) -> Podglad:
    try:
        with jako_pdf(p) as pdf:
            stron, proporcje = podglad_plikow.strony_pdf(pdf)
    except BladPamieci:
        return _brak("nie_da_sie")
    return Podglad("strony", stron=stron, proporcje=proporcje)


def _tabela(p: Path) -> Podglad:
    from openkamil import rodzaje_plikow

    tekst = rodzaje_plikow.dekoduj(p.read_bytes())
    try:
        dialekt: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(tekst[:4096], delimiters=",;\t")
    except csv.Error:
        dialekt = csv.excel
    wiersze = []
    try:
        for w in csv.reader(io.StringIO(tekst), dialekt):
            if len(wiersze) == MAX_WIERSZY:
                break
            wiersze.append("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in w) + "</tr>")
    except csv.Error:  # np. pole dłuższe niż 128 KB
        return _tekst(p)
    styl = "<style>body{font:10px sans-serif}td{border:1px solid #d0d0d0;padding:2px 6px;white-space:nowrap}</style>"
    strona_ = f"{_GLOWA}{styl}<table style='border-collapse:collapse'>{''.join(wiersze)}</table>{_ARKUSZ}"
    if len(strona_) > MAX_HTML:
        return _brak("za_duzy")
    return Podglad("dokument", karty=[Karta(p.stem, strona_, urwana=len(wiersze) == MAX_WIERSZY)])


def karty_html(p: Path, wyglad: str) -> list[Karta]:
    """Dokument jako samodzielne strony HTML z dopisanym stylem `wyglad`. OSError albo SubprocessError: macOS go nie
    otworzył."""
    with tempfile.TemporaryDirectory(prefix="podglad-") as tmp:
        # Kopia pod prostą nazwą: nazwa od człowieka nie trafia do argumentów programu.
        kopia = Path(tmp) / f"plik{p.suffix.lower()}"
        shutil.copyfile(p, kopia)
        wynik = Path(f"{kopia}.qlpreview")
        argv = [_qlmanage() or "qlmanage", "-p", "-o", tmp, str(kopia)]
        if p.suffix.lower() in TEXTUTIL:
            wynik.mkdir()
            argv = ["/usr/bin/textutil", "-convert", "html", "-output", str(wynik / "Preview.html"), str(kopia)]
        subprocess.run(argv, capture_output=True, timeout=CZAS_PODGLADU, check=True)  # noqa: S603 - jw.
        return _karty(wynik, p.stem, wyglad)


def _wyglad(roz: str) -> str:
    if roz in TEXTUTIL:
        return _CIAGLY
    return _KARTKA if roz in {".doc", ".docx", ".ppt", ".pptx"} else _ARKUSZ


def _karty(katalog: Path, nazwa: str, wyglad: str) -> list[Karta]:
    """Wynik Szybkiego podglądu jako samodzielne strony: arkusz ma stronę na kartę, inny dokument jedną."""
    glowna = (katalog / "Preview.html").read_text("utf-8", "replace")
    arkusz = Path(katalog.stem).suffix in podglad_plikow.ARKUSZE  # „plik.xlsx.qlpreview”

    def karta(n: str, strona_: str) -> Karta:
        urwana = arkusz and len(re.findall(r"<tr\b", strona_)) >= MAX_WIERSZY
        return Karta(n, _samodzielna(strona_, katalog) + wyglad, urwana)

    zakladki = [(html.unescape(n).strip(), plik) for n, plik in _KARTA.findall(glowna)]
    if not zakladki:
        return [karta(nazwa, glowna)]
    return [karta(n, (katalog / plik).read_text("utf-8", "replace")) for n, plik in zakladki]


def _samodzielna(strona_: str, katalog: Path) -> str:
    """Style i obrazy z plików obok wchodzą do środka, skrypty wypadają, a na początku stoi zakaz sieci.

    Bez `<!doctype>`: Szybki podgląd pisze szerokości bez jednostek, które działają tylko w dawnym trybie strony."""

    def zasob(m: re.Match[str]) -> str:
        plik = katalog / m.group(0)
        if not plik.is_file():
            return m.group(0)
        mime = mimetypes.guess_type(plik.name)[0] or "application/octet-stream"
        return f"data:{mime};base64,{base64.b64encode(plik.read_bytes()).decode()}"

    def styl(m: re.Match[str]) -> str:
        plik = katalog / m.group(1)
        return f"<style>{plik.read_text('utf-8', 'replace')}</style>" if plik.is_file() else ""

    return _GLOWA + _ZASOB.sub(zasob, _STYL.sub(styl, _SKRYPT.sub("", strona_)))


def otwiera(p: Path) -> bool:
    return p.suffix.lower() in OTWIERANE


def otworz(p: Path) -> bool:
    """Otwiera dokument w programie człowieka (Word, Excel, Podgląd…). False: nie ma tu programu do takich plików."""
    if not otwiera(p):
        return False
    try:
        if sys.platform == "win32":
            from openkamil.ekran import windows_system

            windows_system.na_watku(lambda: windows_system.uruchom(str(p)))
            return True
        program = "/usr/bin/open" if sys.platform == "darwin" else "xdg-open"
        return subprocess.run([program, str(p)], capture_output=True, timeout=20).returncode == 0  # noqa: S603, S607
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return False
