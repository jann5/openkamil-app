"""Czytanie plików, które ludzie naprawdę przysyłają: stary Excel i Word, XML z programów księgowych, wyciągi z banku,
zapisane maile, strony HTML, OpenOffice, paczki ZIP.

- O rodzaju decyduje treść, nie końcówka nazwy: wiele programów zapisuje pod nazwą „.xls” tabelę HTML albo zwykły tekst.
- Polskie litery: stare programy zapisują tekst w kodowaniach Windows, ISO albo DOS; wybieramy to, które daje polskie
  litery, a nie krzaczki.
- Paczka (ZIP) i załączniki maila trafiają obok, do plików zlecenia, więc każdy z nich czyta się potem jak zwykły plik.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess  # noqa: S404 - tylko textutil i LibreOffice ze stałym argv
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from xml.etree import ElementTree

from openkamil import cudze_pliki, obrazy_w_tresci
from openkamil.pamiec import BladPamieci

Poloz = Callable[[str, bytes], str]  # kładzie plik z paczki obok plików zlecenia i zwraca nazwę, pod którą leży

MAX_W_PACZCE = 300
MAX_PLIK_Z_PACZKI = 100 * 1024 * 1024
MAX_PACZKA = 300 * 1024 * 1024
LIMIT_S = 60
_POLSKIE = frozenset("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ")
_ZWYKLE = frozenset("„”–—…€§°²³×•«»’‘ \xad")
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


# --- co to za plik ----------------------------------------------------------------------------------------------------
def rodzaj(p: Path) -> str:
    """Końcówka, która pasuje do treści (np. „.html” dla tabeli HTML zapisanej jako .xls). Nieznana treść: końcówka
    z nazwy."""
    roz = p.suffix.lower()
    try:
        with p.open("rb") as f:
            poczatek = f.read(4096)
    except OSError:
        return roz
    if poczatek.startswith(b"PK\x03\x04") or poczatek.startswith(b"PK\x05\x06"):
        return _rodzaj_zip(p, roz)
    if poczatek.startswith(_OLE):
        return _rodzaj_ole(p, roz)
    if poczatek.lstrip().startswith(b"%PDF-"):
        return ".pdf"
    if poczatek.startswith(b"{\\rtf"):
        return ".rtf"
    if roz in (".xls", ".xlsx", ".doc", ".docx", ".xml", "") and (tekst := poczatek.lstrip(b"\xef\xbb\xbf \t\r\n")):
        glowka = tekst[:1024].lower()
        if glowka.startswith((b"<!doctype html", b"<html", b"<table", b"<meta")) or b"<html" in glowka:
            return ".html"
        if glowka.startswith(b"<?xml"):
            return ".xml"
        if roz not in (".xml", "") and _tekstowy(poczatek):
            return ".csv" if roz.startswith(".xls") else ".txt"
    return roz


def _rodzaj_zip(p: Path, roz: str) -> str:
    try:
        with zipfile.ZipFile(p) as z:
            nazwy = set(z.namelist())
            if "xl/workbook.xml" in nazwy:
                return roz if roz in (".xlsx", ".xlsm") else ".xlsx"
            if "word/document.xml" in nazwy:
                return ".docx"
            if "ppt/presentation.xml" in nazwy:
                return ".pptx"
            if "mimetype" in nazwy and "content.xml" in nazwy:
                return ".ods" if b"spreadsheet" in z.read("mimetype")[:200] else ".odt"
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return roz
    return ".zip" if roz in (".xlsx", ".xlsm", ".docx", ".xls", ".doc", "") else roz


def _rodzaj_ole(p: Path, roz: str) -> str:
    """Pliki Office sprzed 2007 roku i zaszyfrowane nowe mają ten sam początek; różnią się nazwami części w środku."""
    try:
        with p.open("rb") as f:
            dane = f.read(64 * 1024 * 1024)
    except OSError:
        return roz
    for nazwa, wynik in (
        ("EncryptedPackage", ".zaszyfrowany"),
        ("Workbook", ".xls"),
        ("WordDocument", ".doc"),
        ("PowerPoint Document", ".ppt"),
        ("__substg1.0_", ".msg"),
    ):
        if nazwa.encode("utf-16-le") in dane:
            return wynik
    return roz


# --- tekst w dowolnym kodowaniu ---------------------------------------------------------------------------------------
def _tekstowy(dane: bytes) -> bool:
    if dane.startswith((b"\xff\xfe", b"\xfe\xff")):
        return True
    if b"\0" in dane:
        return False
    sterujace = sum(b < 32 and b not in (9, 10, 12, 13, 26, 27) for b in dane)
    return sterujace * 100 <= len(dane)


def kodowanie(dane: bytes) -> str:
    """Kodowanie tekstu. Gdy to nie UTF-8, wygrywa to, w którym jest najwięcej polskich liter i najmniej krzaczków."""
    for znacznik, kod in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be"), (b"\xef\xbb\xbf", "utf-8-sig")):
        if dane.startswith(znacznik):
            return kod
    try:
        dane.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        pass
    probka = bytes(b for b in dane[: 1 << 20] if b > 127)[:20000]
    # przy remisie Windows: najczęstsze
    return max(("cp1250", "iso8859_2", "cp852"), key=lambda kod: ocena(probka.decode(kod, errors="replace")))


def ocena(tekst: str) -> int:
    """Jak bardzo tekst wygląda na dobrze odczytany: polskie litery na plus, krzaczki na minus."""
    return sum(2 if z in _POLSKIE else 0 if z in _ZWYKLE else -1 for z in tekst if not z.isascii())


def dekoduj(dane: bytes) -> str:
    return dane.decode(kodowanie(dane), errors="replace").removeprefix("\ufeff")


def zwykly_tekst(p: Path) -> str | None:
    """Treść pliku, gdy to tekst pod dowolną końcówką (JSON, wyciąg MT940, log, napisy…); None: to nie tekst."""
    with p.open("rb") as f:
        if not _tekstowy(f.read(8192)):
            return None
    return dekoduj(p.read_bytes())


# --- XML --------------------------------------------------------------------------------------------------------------
def _nazwa(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def xml(p: Path) -> str:
    """Drzewo jako „nazwa: wartość” z wcięciami, bez przestrzeni nazw: kilka razy krótsze od surowego pliku."""
    try:
        korzen = ElementTree.parse(p).getroot()  # noqa: S314 - expat ma własną ochronę przed rozdętymi encjami
    except (ElementTree.ParseError, ValueError, LookupError):
        return "Uwaga: XML ma błąd w budowie, więc to surowa treść.\n" + dekoduj(p.read_bytes())
    linie: list[str] = []
    stos = [(korzen, 0)]
    while stos:
        e, poziom = stos.pop()
        if not isinstance(e.tag, str):  # komentarz albo instrukcja
            continue
        atrybuty = ", ".join(f"{_nazwa(k)}={v}" for k, v in e.attrib.items() if _nazwa(k) != "schemaLocation")
        opis = _nazwa(e.tag) + (f" ({atrybuty})" if atrybuty else "")
        wartosc = " ".join((e.text or "").split())
        # Tekst wpleciony między elementy (np. akapit z pogrubieniem) idzie za swoim elementem.
        ogon = " ".join((e.tail or "").split())
        linie.append("  " * min(poziom, 12) + opis + (f": {wartosc}" if wartosc else ":" if len(e) else ": (puste)"))
        if ogon:
            linie[-1] += f" | {ogon}"
        stos += [(d, poziom + 1) for d in reversed(e)]
    return "XML, pola jako „nazwa: wartość”:\n" + "\n".join(linie)


# --- HTML -------------------------------------------------------------------------------------------------------------
def html(tresc: str) -> str:
    from html.parser import HTMLParser

    blokowe = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "section", "article"}

    class Czytnik(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.czesci: list[str] = []
            self.ukryte = 0
            self.komorek = 0

        def handle_starttag(self, tag: str, attrs: list) -> None:
            if tag in ("script", "style", "head", "template"):
                self.ukryte += 1
            elif tag == "tr":
                self.czesci.append("\n")
                self.komorek = 0
            elif tag in ("td", "th"):
                if self.komorek:
                    self.czesci.append(" | ")
                self.komorek += 1
            elif tag == "body":
                self.ukryte = 0  # niedomknięty <head>
            elif tag in blokowe:
                self.czesci.append(" " if self.komorek else "\n- " if tag == "li" else "\n")

        def handle_endtag(self, tag: str) -> None:
            if tag in ("script", "style", "head", "template"):
                self.ukryte = max(0, self.ukryte - 1)
            elif tag in ("tr", "table"):
                self.komorek = 0
                self.czesci.append("\n")
            elif tag in blokowe and tag != "br":
                self.czesci.append(" " if self.komorek else "\n")

        def handle_data(self, data: str) -> None:
            if not self.ukryte and data:
                self.czesci.append(re.sub(r"\s+", " ", data))

    c = Czytnik()
    c.feed(tresc)
    c.close()
    linie = (re.sub(r"[ \t\xa0]+", " ", w).strip() for w in "".join(c.czesci).split("\n"))
    return "\n".join(w for w in linie if w)


# --- stary Excel i OpenOffice -----------------------------------------------------------------------------------------
def _wiersz(pola: list[str]) -> str:
    while pola and not pola[-1]:
        pola = pola[:-1]
    return " | ".join(pola)


def arkusze_xls(p: Path) -> list[tuple[str, list[list[str]]]]:
    """Arkusze starego Excela: nazwa i niepuste wiersze, daty jako RRRR-MM-DD."""
    import xlrd

    try:
        wb = xlrd.open_workbook(str(p), on_demand=True, logfile=io.StringIO())
    except xlrd.XLRDError as e:
        if "encrypt" in str(e).lower():
            raise BladPamieci(HASLO.format(nazwa=p.name)) from None
        raise BladPamieci(f"„{p.name}” się nie otwiera ({e}); poproś o ten plik zapisany jako XLSX albo CSV") from None
    arkusze = []
    for i in range(wb.nsheets):
        ark = wb.sheet_by_index(i)
        wiersze = []
        for r in range(ark.nrows):
            pola = []
            for typ, v in zip(ark.row_types(r), ark.row_values(r), strict=False):
                if typ == xlrd.XL_CELL_DATE:
                    try:
                        d = xlrd.xldate_as_datetime(v, wb.datemode)
                        v = (
                            f"{d:%Y-%m-%d}"
                            if d.time() == d.min.time()
                            else f"{d:%H:%M}"
                            if v < 1
                            else f"{d:%Y-%m-%d %H:%M}"
                        )
                    except (ValueError, OverflowError, xlrd.XLDateError):
                        v = str(v)
                elif typ == xlrd.XL_CELL_NUMBER:
                    v = str(int(v)) if float(v).is_integer() else str(v)
                elif typ == xlrd.XL_CELL_BOOLEAN:
                    v = "PRAWDA" if v else "FAŁSZ"
                elif typ == xlrd.XL_CELL_ERROR:
                    v = xlrd.error_text_from_code.get(v, "#BŁĄD!")
                pola.append(str(v))
            if any(x.strip() for x in pola):
                wiersze.append(pola)
        arkusze.append((ark.name, wiersze))
        wb.unload_sheet(i)
    return arkusze


def _arkusze(arkusze: list[tuple[str, list[list[str]]]]) -> str:
    czesci = ["\n".join([f"Arkusz „{n}”, {len(w)} wierszy:", *map(_wiersz, w)]) for n, w in arkusze]
    return "\n\n".join(czesci) or "pusty skoroszyt"


def _odf(p: Path) -> ElementTree.Element:
    try:
        with zipfile.ZipFile(p) as z:
            if z.getinfo("content.xml").file_size > MAX_PLIK_Z_PACZKI:
                raise BladPamieci(
                    f"„{p.name}” jest po rozpakowaniu za duży, żeby czytać go w całości; użyj kod_uruchom"
                )
            return ElementTree.fromstring(z.read("content.xml"))  # noqa: S314 - jak w xml()
    except (zipfile.BadZipFile, KeyError, RuntimeError, ElementTree.ParseError):
        raise BladPamieci(HASLO.format(nazwa=p.name)) from None


def _tekst_odf(e: ElementTree.Element) -> str:
    """Treść akapitu: spacje, tabulatory i nowe linie są tam osobnymi elementami, a przypisy i uwagi pomijamy."""
    czesci = [e.text or ""]
    for d in e:
        n = _nazwa(d.tag)
        if n == "s":
            czesci.append(" " * min(int(next((v for k, v in d.attrib.items() if _nazwa(k) == "c"), 1)), 50))
        elif n in ("tab", "line-break"):
            czesci.append(" " if n == "tab" else "\n")
        elif n not in ("annotation", "annotation-end", "tracked-changes"):
            czesci.append(_tekst_odf(d))
        czesci.append(d.tail or "")
    return "".join(czesci)


def _wiersze_odf(tabela: ElementTree.Element) -> list[list[str]]:
    wynik = []
    for w in (e for e in tabela.iter() if _nazwa(e.tag) == "table-row"):
        pola: list[str] = []
        for k in w:
            if _nazwa(k.tag) not in ("table-cell", "covered-table-cell"):
                continue
            tekst = " ".join(_tekst_odf(a).strip() for a in k if _nazwa(a.tag) in ("p", "h", "list")).strip()
            ile = int(next((v for n, v in k.attrib.items() if _nazwa(n) == "number-columns-repeated"), 1))
            pola += [tekst] * min(ile, 1000 if tekst else 50)  # pusty koniec wiersza bywa powtórzony tysiące razy
        if any(pola):
            wynik.append(pola)
    return wynik


def _komentarze_odf(korzen: ElementTree.Element) -> str:
    """Komentarze z autorem i tekstem akapitu albo wiersza, przy którym stoją."""
    linie: list[str] = []

    def idz(e: ElementTree.Element, przy: str) -> None:
        for d in e:
            n = _nazwa(d.tag)
            if n == "tracked-changes":
                continue
            if n == "annotation":
                autor = next((x.text or "" for x in d if _nazwa(x.tag) == "creator"), "")
                tresc = " ".join(" ".join(_tekst_odf(x) for x in d if _nazwa(x.tag) in ("p", "list")).split())
                if tresc:
                    miejsce = f" przy „{przy[:119] + '…' if len(przy) > 120 else przy}”" if przy else ""
                    linie.append(f"- {autor or 'bez podpisu'}{miejsce}: {tresc}")
            elif n in ("p", "h") and not przy:
                idz(d, " ".join(_tekst_odf(d).split()))
            elif n == "table-row":
                pola = (" ".join(_tekst_odf(k).split()) for k in d if _nazwa(k.tag) == "table-cell")
                idz(d, " | ".join(filter(None, pola)))
            else:
                idz(d, przy)

    idz(korzen, "")
    return "\n".join(["Komentarze w pliku:", *linie]) if linie else ""


def ods(p: Path) -> str:
    korzen = _odf(p)
    tabele = (e for e in korzen.iter() if _nazwa(e.tag) == "table")
    tresc = _arkusze(
        [(next((v for k, v in t.attrib.items() if _nazwa(k) == "name"), ""), _wiersze_odf(t)) for t in tabele]
    )
    return "\n\n".join(filter(None, [_komentarze_odf(korzen), tresc]))


def odt(p: Path, obrazki: obrazy_w_tresci.Zbior | None = None) -> str:
    linie: list[str] = []

    def idz(e: ElementTree.Element) -> None:
        for d in e:
            n = _nazwa(d.tag)
            if n in ("p", "h"):
                linie.append(_tekst_odf(d).strip())
            elif n == "table":
                linie.extend(map(_wiersz, _wiersze_odf(d)))
            elif n == "image":  # przypięty do strony, a nie do akapitu
                linie.append(d.text or "")
            elif n not in ("tracked-changes", "annotation"):
                idz(d)

    tresc = next((e for e in _odf(p).iter() if _nazwa(e.tag) == "body"), None)
    if tresc is None:
        return ""
    for e in tresc.iter() if obrazki is not None else ():
        if _nazwa(e.tag) == "image":
            e.text = obrazki.znak(next((v for k, v in e.attrib.items() if _nazwa(k) == "href"), ""))
    idz(tresc)
    return "\n\n".join(filter(None, [_komentarze_odf(tresc), "\n".join(w for w in linie if w)]))


# --- stary Word i RTF -------------------------------------------------------------------------------------------------
def _polecenie(argv: list[str]) -> bytes | None:
    try:
        w = subprocess.run(argv, capture_output=True, timeout=LIMIT_S, check=False)  # noqa: S603 - stałe argv
    except (OSError, subprocess.SubprocessError):
        return None
    return w.stdout if w.returncode == 0 else None


def stary_dokument(p: Path, roz: str) -> str:
    """DOC i RTF: na Macu systemowe textutil, gdzie indziej LibreOffice."""
    with tempfile.TemporaryDirectory(prefix="kamil-dok-") as t:
        kopia = Path(t) / f"plik{roz}"  # stała nazwa z właściwą końcówką: po niej program poznaje format
        shutil.copyfile(p, kopia)
        if sys.platform == "darwin":
            wynik = _polecenie(
                ["/usr/bin/textutil", "-convert", "html", "-encoding", "UTF-8", "-stdout", "-noload", str(kopia)]
            )
            if wynik and (tekst := html(wynik.decode("utf-8", errors="replace"))):
                return tekst
        if program := cudze_pliki.soffice():
            profil = f"-env:UserInstallation={(Path(t) / 'profil').as_uri()}"
            argv = [program, profil, "--headless", "--convert-to", "docx", "--outdir", t, str(kopia)]
            w = cudze_pliki.uruchom(argv, Path(t), LIMIT_S)
            if (nowy := Path(t) / "plik.docx").is_file():
                from openkamil import pliki

                return pliki.docx_tekst(nowy)
            if cudze_pliki.LINUX:
                raise BladPamieci(
                    f"„{p.name}” się nie otworzył: "
                    + (f"jest za ciężki dla tego serwera ({w.powod})" if w.powod else "jest uszkodzony albo ma hasło")
                    + ". Poproś o ten plik zapisany jako DOCX albo PDF (w Wordzie: Plik, Zapisz jako)"
                )
    raise BladPamieci(
        f"„{p.name}” to stary format Worda ({roz}) i na tym komputerze nie mam czym go otworzyć. Poproś o ten plik "
        f"zapisany jako DOCX albo PDF (w Wordzie: Plik, Zapisz jako).{cudze_pliki.brak_biura()}"
    )


_OBRAZ_W_STARYM = re.compile(rb"\x89PNG\r\n\x1a\n|\xff\xd8\xff[\xe0\xe1\xdb\xee]|\x01\x00\x00\x00.{36} EMF", re.S)


def _uwaga_o_obrazach(p: Path, roz: str) -> str:
    """Tekst ze starego Worda wychodzi bez obrazów, a bywa w nim wklejony skan."""
    dane = p.read_bytes()
    if not (b"\\pict" in dane if roz == ".rtf" else _OBRAZ_W_STARYM.search(dane)):
        return ""
    return (
        "UWAGA: w pliku są obrazy, których treści tu nie ma. Obejrzyj go: plik_podglad, jedna strona naraz. Jeśli to skan, "
        "zrzut ekranu albo tabela, należą do treści.\n"
    )


# --- mail zapisany do pliku -------------------------------------------------------------------------------------------
def mail(p: Path, poloz: Poloz | None) -> str:
    from email import policy
    from email.parser import BytesParser

    m = BytesParser(policy=policy.default).parsebytes(p.read_bytes())
    linie = [f"{etyk}: {m[n]}" for n, etyk in _NAGLOWKI if m[n]]
    czesc = m.get_body(preferencelist=("plain", "html"))
    tresc = ""
    if czesc is not None:
        surowe = czesc.get_payload(decode=True) or b""
        try:
            tresc = surowe.decode(czesc.get_content_charset() or "ascii")
        except (UnicodeDecodeError, LookupError):
            tresc = dekoduj(surowe)
        if czesc.get_content_type() == "text/html":
            tresc = html(tresc)
    zalaczniki = []
    for nr, z in enumerate(m.iter_attachments(), 1):
        nazwa = z.get_filename() or f"załącznik {nr}{'.eml' if z.get_content_type() == 'message/rfc822' else ''}"
        dane = z.get_payload(decode=True)
        if dane is None and z.get_content_type() == "message/rfc822":
            dane = z.get_content().as_bytes()
        zalaczniki.append((nazwa, dane or b""))
    linie += ["", tresc.strip() or "(bez treści)"]
    return "\n".join(linie) + (f"\n\n{_obok(zalaczniki, poloz, 'Załączniki maila')}" if zalaczniki else "")


_NAGLOWKI = (("From", "Od"), ("To", "Do"), ("Cc", "DW"), ("Date", "Data"), ("Subject", "Temat"))


def _obok(pliki: list[tuple[str, bytes]], poloz: Poloz | None, tytul: str) -> str:
    if poloz is None:
        return f"{tytul}: " + ", ".join(f"{n} ({_kb(len(d))})" for n, d in pliki) + ". " + ZAIMPORTUJ
    nazwy = [poloz(n, d) for n, d in pliki if d]
    return f"{tytul} są teraz w plikach zlecenia, czytaj je przez plik_czytaj: " + ", ".join(nazwy)


ZAIMPORTUJ = "Żeby je przeczytać, najpierw weź ten plik do zlecenia (dysk_otworz z importuj), a potem plik_czytaj."


def _kb(n: int) -> str:
    return f"{n / 1024**2:.1f} MB".replace(".", ",") if n >= 1024**2 else f"{max(1, round(n / 1024))} KB"


# --- ZIP --------------------------------------------------------------------------------------------------------------
def _nazwa_w_zip(i: zipfile.ZipInfo) -> str:
    """Bez znacznika UTF-8 zipfile czyta nazwę jako cp437; Windows pakuje polskie nazwy w cp852, a Finder w UTF-8."""
    if i.flag_bits & 0x800:
        return i.filename
    try:
        surowe = i.filename.encode("cp437")
    except UnicodeEncodeError:
        return i.filename
    try:
        return surowe.decode("utf-8")
    except UnicodeDecodeError:
        return surowe.decode("cp852")


def paczka(p: Path, poloz: Poloz | None) -> str:
    """Lista plików w ZIP-ie; z `poloz` od razu rozpakowane obok pozostałych plików zlecenia."""
    try:
        z = zipfile.ZipFile(p)
    except zipfile.BadZipFile:
        raise BladPamieci(f"„{p.name}” jest uszkodzony albo to nie ZIP; poproś o przesłanie go jeszcze raz") from None
    with z:
        w_srodku = [
            (i, n)
            for i in z.infolist()
            if not i.is_dir()
            and not (n := _nazwa_w_zip(i)).startswith("__MACOSX/")
            and not Path(n).name.startswith(".")
        ]
        if not w_srodku:
            return "ZIP jest pusty."
        if any(i.flag_bits & 1 for i, _ in w_srodku):
            raise BladPamieci(
                f"„{p.name}” jest zabezpieczony hasłem. Poproś o hasło albo o pliki bez hasła. Z hasłem rozpakujesz go "
                "przez powloka_uruchom (unzip -P), do folderu, z którego czyta kod_uruchom"
            )
        linie, pominiete, razem = [], [], 0
        for i, nazwa in w_srodku:
            if poloz is None:
                linie.append(f"{nazwa} ({_kb(i.file_size)})")
                continue
            if len(linie) >= MAX_W_PACZCE or razem + i.file_size > MAX_PACZKA or i.file_size > MAX_PLIK_Z_PACZKI:
                pominiete.append(nazwa)
                continue
            try:
                with z.open(i) as f:
                    dane = f.read(MAX_PLIK_Z_PACZKI + 1)  # rozmiar z nagłówka może kłamać
            except (zipfile.BadZipFile, NotImplementedError, OSError, EOFError):
                pominiete.append(nazwa)
                continue
            if len(dane) > MAX_PLIK_Z_PACZKI or razem + len(dane) > MAX_PACZKA:
                pominiete.append(nazwa)
                continue
            razem += len(dane)
            nowa = poloz(Path(nazwa.replace("\\", "/")).name, dane)
            linie.append(nowa + (f" (w paczce: {nazwa})" if nowa != nazwa else ""))
    if poloz is None:
        return f"ZIP, plików: {len(linie)}. {ZAIMPORTUJ}\n" + "\n".join(linie)
    tekst = (
        f"ZIP rozpakowany, plików: {len(linie)}. Są teraz w plikach zlecenia: czytaj je przez plik_czytaj. Program "
        "w kod_uruchom widzi samą paczkę i rozpakuje ją sobie przez zipfile.\n" + "\n".join(linie)
    )
    if pominiete:
        reszta = f" i {len(pominiete) - 20} innych" if len(pominiete) > 20 else ""
        tekst += (
            f"\nNie rozpakowałem: {', '.join(pominiete[:20])}{reszta} (za duże, uszkodzone albo ponad "
            f"{MAX_W_PACZCE} plików). Te weź programem w kod_uruchom."
        )
    return tekst


HASLO = (
    "„{nazwa}” jest zabezpieczony hasłem albo uszkodzony. Poproś o wersję bez hasła (w Excelu i Wordzie: Plik, "
    "Informacje, Chroń) albo o hasło: z hasłem otworzysz go programem w kod_uruchom (pakiet msoffcrypto-tool)"
)


HASLO_PDF = (
    "„{nazwa}” jest zabezpieczony hasłem. Poproś o hasło albo o wersję bez hasła. Z hasłem otworzysz go programem w "
    "kod_uruchom (pypdf, PdfReader z password)"
)


def tekst(p: Path, roz: str, poloz: Poloz | None) -> str | None:
    """Treść pliku rodzaju `roz` jako tekst; None: tego rodzaju nie czytam tekstem."""
    if roz == ".zaszyfrowany":
        raise BladPamieci(HASLO.format(nazwa=p.name))
    if roz == ".xls":
        return _arkusze(arkusze_xls(p))
    if roz == ".ods":
        return ods(p)
    if roz == ".odt":
        return odt(p)
    if roz in (".doc", ".rtf"):
        return _uwaga_o_obrazach(p, roz) + stary_dokument(p, roz)
    if roz == ".xml":
        return xml(p)
    if roz in (".html", ".htm"):
        return html(dekoduj(p.read_bytes()))
    if roz == ".eml":
        return mail(p, poloz)
    if roz == ".zip":
        return paczka(p, poloz)
    return zwykly_tekst(p)
