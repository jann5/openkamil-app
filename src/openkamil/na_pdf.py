"""Gotowy Word, Excel albo prezentacja jako PDF.

- LibreOffice, gdy jest zainstalowany: układ jak w oryginale. Arkusz dostaje przedtem druk na szerokość strony, bo bez
  tego tabela szersza niż kartka rozpada się na kilka stron i nie da się jej czytać.
- Na Windowsie najpierw Word, Excel i PowerPoint z tego komputera (`na_pdf_windows`), potem LibreOffice, a gdy nie ma
  żadnego, prostszy układ z bibliotek z paczki (`na_pdf_prosty`).
- Bez niego na Macu: Szybki podgląd macOS zapisany do PDF przez systemowy WebKit, a slajdy jako obrazy. Treść jest cała,
  układ prostszy, więc mówi o tym uwaga.

Plik człowieka zostaje bez zmian: pracujemy na kopii.
"""

from __future__ import annotations

import errno
import logging
import re
import shutil
import subprocess  # noqa: S404 - tylko LibreOffice i osascript, stałe argv
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil import cudze_pliki, podglad_okna, podglad_plikow, rodzaje_plikow
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu
from openkamil.zmiany_wspolne import Paczka

log = logging.getLogger(__name__)

RODZAJE = podglad_plikow.BIURO
NARAZ = 10  # tyle plików w jednym uruchomieniu LibreOffice
LIMIT_S = 120
DROBNY = 0.5  # przy takim zmniejszeniu 11 punktów z arkusza ma na kartce mniej niż 6

_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_PIKSELI_NA_CAL = 96
_A4 = (8.27, 11.69)

RECZNIE = (
    "Poproś o zapisanie go jako PDF: w Wordzie, Excelu i PowerPoincie Plik, Zapisz jako, PDF, a w Pages, Numbers i Keynote "
    "Plik, Eksportuj jako, PDF"
)
UPROSZCZONY = (
    "Na tym Macu nie ma LibreOffice, więc PDF powstał z podglądu macOS: {co}. Obejrzyj go i powiedz o tym człowiekowi. "
    "Gdy wygląd musi być identyczny, niech zapisze plik sam (Plik, Zapisz jako, PDF) albo zainstaluje bezpłatny "
    "LibreOffice: wtedy zrobisz to dokładnie."
)
_UKLAD = "treść {n} jest cała, ale układ, łamanie stron i ramki tabel mogą być inne niż w oryginale"
_SLAJDY = "slajdy z {n} są obrazami, więc tekstu nie da się z nich zaznaczyć ani skopiować"


@dataclass
class Wynik:
    pliki: dict[Path, Path] = field(default_factory=dict)  # plik człowieka -> PDF
    uwagi: list[str] = field(default_factory=list)
    urwane: list[str] = field(default_factory=list)  # karty, z których PDF ma tylko początek
    ciecia: list[str] = field(default_factory=list)  # ile z nich weszło z ilu (prostszy sposób)
    prosty: bool = False  # układ prostszy niż w oryginale, więc strony mogą się łamać gdzie indziej


class Powod(BladPamieci):
    """Jak zwykły błąd, a `dla_czlowieka` to zdanie do okna aplikacji, gdy znamy powód."""

    def __init__(self, tekst: str, dla_czlowieka: str = "") -> None:
        super().__init__(tekst)
        self.dla_czlowieka = dla_czlowieka


# Zdania do okna (tłumaczenia w teksty_en).
HASLO = "Ten plik ma hasło. Otwórz go i zapisz jako PDF w programie, w którym powstał."
ZEPSUTY = "Ten plik jest uszkodzony. Otwórz go i zapisz jako PDF w programie, w którym powstał."
NIE_CALY = "PDF nie byłby cały, bo plik jest za długi albo za szeroki. Otwórz go i zapisz jako PDF w programie, w którym powstał."
NIE_ULOZONY = "Ten plik się otwiera, ale nie umiem rozłożyć go na strony. Otwórz go i zapisz jako PDF w programie, w którym powstał."


def umie(plik: Path) -> bool:
    return rodzaje_plikow.rodzaj(plik) in RODZAJE


def zamien(pliki: list[Path], tmp: Path, *, przyjmij_zmiany: bool = False, do_wgladu: bool = False) -> Wynik:
    """PDF-y w folderze `tmp`, który sprząta wywołujący. `przyjmij_zmiany`: Word ze śledzonymi zmianami jako czysty tekst
    po poprawkach. `do_wgladu`: PDF tylko do obejrzenia, więc może mieć sam początek bardzo długiej karty (`urwane`);
    bez tego taki arkusz to błąd, bo człowiek dostałby niepełny plik."""
    w = Wynik()
    program = podglad_plikow._soffice()
    if program is None and sys.platform not in ("darwin", "win32"):
        raise BladPamieci(
            f"na tym komputerze nie mam czym zamienić „{pliki[0].name}” na PDF. {RECZNIE}. Gdy ma to działać zawsze, "
            f"wystarczy zainstalować tu bezpłatny LibreOffice.{cudze_pliki.brak_biura()}"
        )
    kopie: dict[Path, Path] = {}
    for i, p in enumerate(pliki):
        folder = tmp / f"we{i}"
        folder.mkdir()
        # Nazwa zostaje, bo bywa wydrukowana w stopce; końcówka zgodna z treścią, bo po niej program poznaje format.
        kopia = folder / f"{p.stem}{rodzaje_plikow.rodzaj(p)}"
        shutil.copyfile(p, kopia)
        if kopia.suffix == ".docx":
            _zmiany_worda(kopia, p.name, przyjmij_zmiany, w.uwagi)
        kopie[p] = kopia
    if sys.platform == "win32":
        _na_windowsie(program, kopie, tmp, w, do_wgladu)
        return w
    if program is None:
        w.prosty = True
        for p, kopia in kopie.items():
            w.pliki[p], urwane = _przez_system(kopia, p)
            if urwane and not do_wgladu:
                raise BladPamieci(
                    f"„{p.name}”: karta {', '.join(urwane[:3])} ma ponad {podglad_okna.MAX_WIERSZY} wierszy, a bez "
                    "LibreOffice macOS pokazuje tylko tyle, więc PDF nie byłby cały. Zrób kopię z wierszami, które są potrzebne (np. jeden "
                    f"miesiąc albo podsumowanie), i zamień ją. Gdy ma być wszystko: {RECZNIE[0].lower() + RECZNIE[1:]}, "
                    "albo zainstalujcie tu bezpłatny LibreOffice"
                )
            w.urwane += urwane
        co = []
        for wzor, czy_slajdy in ((_UKLAD, False), (_SLAJDY, True)):
            if nazwy := [f"„{p.name}”" for p, k in kopie.items() if (k.suffix == ".pptx") is czy_slajdy]:
                reszta = f" i {len(nazwy) - 5} innych" if len(nazwy) > 5 else ""
                co.append(wzor.format(n=", ".join(nazwy[:5]) + reszta))
        w.uwagi.append(UPROSZCZONY.format(co="; ".join(co)))
        return w
    gotowe = _przez_libreoffice(program, kopie, tmp, w.uwagi)
    for p in kopie:
        if p not in gotowe:
            raise BladPamieci(f"„{p.name}” się nie otwiera: plik jest uszkodzony albo ma hasło. {RECZNIE}")
        w.pliki[p] = gotowe[p]
    return w


def _przez_libreoffice(program: str, kopie: dict[Path, Path], tmp: Path, uwagi: list[str]) -> dict[Path, Path]:
    """plik człowieka -> PDF, tylko dla tych, które się udały. `kopie` po zmianie pokazują na to, co poszło do druku."""
    stare = [k for k in kopie.values() if k.suffix in (".xls", ".ods")]
    nowe = _libreoffice(program, stare, tmp, "xlsx") if stare else {}
    for p, kopia in kopie.items():
        kopie[p] = kopia = nowe.get(kopia, kopia)
        if kopia.suffix in (".xlsx", ".xlsm"):
            na_szerokosc(kopia, p.name, uwagi)
    gotowe = _libreoffice(program, list(kopie.values()), tmp, "pdf")
    wynik = {}
    for p, kopia in kopie.items():
        if kopia in gotowe:
            wynik[p] = gotowe[kopia]
            _policz_strony(kopia, gotowe[kopia], p.name, uwagi)
    return wynik


# --- Windows: Office, LibreOffice, a na końcu biblioteki z paczki ------------------------------------------------------


def _na_windowsie(program: str | None, kopie: dict[Path, Path], tmp: Path, w: Wynik, do_wgladu: bool) -> None:
    from openkamil import na_pdf_prosty, na_pdf_windows

    zadania = []  # (plik człowieka, program Office, kopia, PDF)
    for i, (p, kopia) in enumerate(kopie.items()):
        # Gdy końcówka z treści nic programowi nie mówi (tabela HTML zapisana jako .xls), decyduje nazwa człowieka.
        if nazwa := na_pdf_windows.program(kopia.suffix if kopia.suffix in RODZAJE else p.suffix):
            if kopia.suffix in (".xlsx", ".xlsm"):
                na_szerokosc(kopia, p.name, w.uwagi)
            (folder := tmp / f"office{i}").mkdir()
            zadania.append((p, nazwa, kopia, folder / f"{kopia.stem}.pdf"))
    udane = na_pdf_windows.zamien([(nazwa, kopia, cel) for _, nazwa, kopia, cel in zadania]) if zadania else set()
    for p, _, kopia, cel in zadania:
        if cel in udane:
            w.pliki[p] = cel
            _policz_strony(kopia, cel, p.name, w.uwagi)
    reszta = {p: k for p, k in kopie.items() if p not in w.pliki}
    if reszta and program:
        w.pliki |= _przez_libreoffice(program, reszta, tmp, w.uwagi)
    proste = []
    for i, (p, kopia) in enumerate(reszta.items()):
        if p in w.pliki:
            continue
        if kopia.suffix == ".zaszyfrowany":
            raise Powod(f"„{p.name}” ma hasło, więc nie da się go tu zamienić. {RECZNIE}", HASLO)
        if not na_pdf_prosty.umie(kopia.suffix):
            raise BladPamieci(
                tu(
                    f"„{p.name}” nie dał się zamienić: stary format {kopia.suffix} potrzebuje programu Office albo "
                    f"LibreOffice, a na tym komputerze nie ma takiego, który by go otworzył. {RECZNIE}, albo jako DOCX "
                    "czy PPTX. Pomoże też zainstalowanie bezpłatnego LibreOffice"
                )
            )
        cel = tmp / f"prosty{i}" / f"{kopia.stem}.pdf"
        try:
            urwane, brak, ciecia = na_pdf_prosty.zrob(kopia, cel)
        except BladPamieci:
            raise
        except Exception as e:  # noqa: BLE001 - plik z zewnątrz: różne wyjątki bibliotek
            log.info("prostszy PDF: %s", type(e).__name__)
            raise _czemu(e, p.name) from None
        if urwane and not do_wgladu:
            raise Powod(
                f"„{p.name}”: PDF nie byłby cały ({'; '.join(ciecia[:3])}). Zrób kopię z tym, co potrzebne (np. jeden "
                f"miesiąc albo podsumowanie), i zamień ją. Gdy ma być wszystko: {RECZNIE[0].lower() + RECZNIE[1:]}",
                NIE_CALY,
            )
        w.pliki[p], w.prosty = cel, True
        w.urwane += urwane
        w.ciecia += ciecia
        nie_ma = f" (bez: {', '.join(brak)})" if brak else ""
        proste.append(f"„{p.name}”{nie_ma}")
    if proste:
        inne = f" i {len(proste) - 5} innych" if len(proste) > 5 else ""
        w.uwagi.append(
            tu(
                f"Na tym komputerze nie było czym otworzyć {', '.join(proste[:5])}{inne} tak jak w oryginale (brak "
                "programu Office i LibreOffice albo nie dały rady), więc PDF powstał prostszym sposobem: treść jest, ale "
                "układ, łamanie stron i ramki są inne. Obejrzyj go i powiedz o tym człowiekowi. Gdy wygląd musi być "
                "identyczny, niech zapisze plik sam (Plik, Zapisz jako, PDF) albo zainstaluje bezpłatny LibreOffice."
            )
        )


def _czemu(e: Exception, nazwa: str) -> Powod:
    """Prawdziwy powód, dla którego prostszy sposób nie dał PDF-a. Gdy go nie znamy, mówimy to, a nie zgadujemy."""
    from openkamil import na_pdf_prosty

    if isinstance(e, na_pdf_prosty.NieUlozony):
        return Powod(
            f"„{nazwa}” się otwiera, ale prostszy sposób nie umie rozłożyć go na strony (np. przez bardzo dużą scaloną "
            f"komórkę). {RECZNIE}",
            NIE_ULOZONY,
        )
    if isinstance(e, OSError) and e.errno == errno.ENOSPC:
        return Powod(
            f"„{nazwa}”: nie udało się zapisać PDF-a, bo na dysku nie ma miejsca. Zwolnij miejsce i spróbuj jeszcze raz"
        )
    if isinstance(e, (zipfile.BadZipFile, etree.XMLSyntaxError)):
        return Powod(f"„{nazwa}” jest uszkodzony: nie da się odczytać tego, co ma w środku. {RECZNIE}", ZEPSUTY)
    if type(e).__name__ == "XLRDError" and "encrypted" in str(e):
        return Powod(f"„{nazwa}” ma hasło, więc nie da się go tu zamienić. {RECZNIE}", HASLO)
    return Powod(
        f"„{nazwa}”: prostszy sposób nie dał rady go zamienić (błąd {type(e).__name__}). To nie musi znaczyć, że plik "
        f"jest zepsuty. {RECZNIE}"
    )


# --- LibreOffice -------------------------------------------------------------------------------------------------------


def _libreoffice(program: str, pliki: list[Path], tmp: Path, format_: str) -> dict[Path, Path]:
    """Kilka plików w jednym uruchomieniu. Gdy któryś zatrzymał resztę, każdy brakujący próbujemy jeszcze raz sam."""
    gotowe: dict[Path, Path] = {}
    porcje: list[list[Path]] = []
    for p in pliki:
        miejsce = next((x for x in porcje if len(x) < NARAZ and all(p.stem != y.stem for y in x)), None)
        if miejsce is None:
            porcje.append([p])
        else:
            miejsce.append(p)
    for porcja in porcje:
        gotowe |= _uruchom(program, porcja, tmp, format_)
        if len(porcja) > 1:
            for p in porcja:
                if p not in gotowe:
                    gotowe |= _uruchom(program, [p], tmp, format_)
    return gotowe


def _uruchom(program: str, porcja: list[Path], tmp: Path, format_: str) -> dict[Path, Path]:
    cel = tmp / f"wy-{format_}-{sum(1 for _ in tmp.iterdir())}"
    cel.mkdir()
    # Osobny profil: nie rusza okna LibreOffice, które człowiek ma otwarte.
    argv = [program, f"-env:UserInstallation={(tmp / 'profil').as_uri()}", "--headless", "--convert-to", format_]
    w = cudze_pliki.uruchom([*argv, "--outdir", str(cel), *map(str, porcja)], tmp, LIMIT_S)
    # Czego nie ma w `cel`, to się nie udało.
    gotowe = {p: x for p in porcja if (x := cel / f"{p.stem}.{format_}").is_file() and x.stat().st_size}
    if cudze_pliki.LINUX and w.powod and len(porcja) == 1 and not gotowe:
        raise cudze_pliki.NieOtwarty(
            f"„{porcja[0].name}” jest za ciężki dla tego serwera, więc przerwałem zamianę ({w.powod}). Zrób mniejszą "
            f"kopię (np. same potrzebne strony, slajdy albo wiersze) i zamień ją. Inaczej: {RECZNIE}"
        )
    return gotowe


def _policz_strony(kopia: Path, pdf: Path, nazwa: str, uwagi: list[str]) -> None:
    """Word zapisuje w pliku, ile miał stron. Inna liczba w PDF-ie to znak, że tekst przełamał się inaczej."""
    if kopia.suffix != ".docx":
        return
    try:
        with zipfile.ZipFile(kopia) as z:
            m = re.search(rb"<Pages>(\d+)</Pages>", z.read("docProps/app.xml"))
            wordem = re.search(rb"<Application>Microsoft", z.read("docProps/app.xml"))
    except (KeyError, OSError, zipfile.BadZipFile):
        return
    jest = podglad_plikow.strony_pdf(pdf)[0]
    if m and wordem and int(m[1]) > 1 and int(m[1]) != jest:
        uwagi.append(
            f"„{nazwa}” miał w Wordzie {int(m[1])} str., a PDF ma {jest}: obejrzyj, czy podpis albo tabela nie "
            "przeszły na inną stronę."
        )


# --- arkusz na szerokość strony ----------------------------------------------------------------------------------------

_PRZED_USTAWIENIEM = (
    "sheetData sheetCalcPr sheetProtection protectedRanges scenarios autoFilter sortState dataConsolidate "
    "customSheetViews mergeCells phoneticPr conditionalFormatting dataValidations hyperlinks printOptions pageMargins"
).split()
_DANE = re.compile(rb"<((?:\w+:)?sheetData)\b[^>]*?(?:/>|>.*?</\1\s*>)", re.S)


def na_szerokosc(plik: Path, nazwa: str, uwagi: list[str]) -> None:
    """Każda karta drukuje się na szerokość strony, a szeroka na poziomej. Ustawienia druku zrobione przez człowieka
    (skala, dopasowanie, ręczny podział) zostają."""
    drobne = []
    try:
        with Paczka(plik) as p:
            nazwy = {
                r.get("Id"): r.get("Target", "").lstrip("/")
                for r in p.xml("xl/_rels/workbook.xml.rels", zmiana=False)
                if (r.get("Type") or "").endswith("/worksheet")
            }
            zeszyt = p.xml("xl/workbook.xml", zmiana=False)
            for nr, karta in enumerate(zeszyt.iter(f"{{{_S}}}sheet")):
                cel = nazwy.get(next((v for k, v in karta.attrib.items() if etree.QName(k).localname == "id"), ""))
                if not cel or karta.get("state") in ("hidden", "veryHidden"):
                    continue
                czesc = cel if cel.startswith("xl/") else f"xl/{cel}"
                dane = p.dane(czesc)
                if (ile := _naglowek(dane)) and _powtorz_naglowek(zeszyt, nr, karta.get("name") or "", ile):
                    p.zmien("xl/workbook.xml")
                nowa, skala = _ustaw_druk(dane)
                if nowa is not None:
                    p.podmien(czesc, nowa)
                if skala < DROBNY:
                    drobne.append(f"„{karta.get('name')}” ({skala:.0%})")
            if p.zmienione:
                p.zapisz(plik)
    except (BladPamieci, KeyError, OSError, zipfile.BadZipFile, etree.XMLSyntaxError):
        return  # za duży albo nietypowy: zostaje taki druk, jaki jest w pliku
    if drobne:
        uwagi.append(
            f"„{nazwa}”: karty {', '.join(drobne[:5])} są bardzo szerokie, więc na kartce druk jest drobny. Do czytania "
            "na papierze daj w kopii mniej kolumn, a do liczenia wyślij sam arkusz."
        )


def _naglowek(dane: bytes) -> int:
    """Ile górnych wierszy człowiek zamroził: to nagłówek tabeli."""
    m = re.search(rb"<(?:\w+:)?pane\b[^>]*>", dane[: dane.find(b"sheetData")])
    if m is None or b'state="frozen' not in m[0]:
        return 0
    ile = re.search(rb'\bySplit="(\d+)', m[0])
    return int(ile[1]) if ile and int(ile[1]) <= 10 else 0


def _powtorz_naglowek(zeszyt: Any, nr: int, nazwa: str, ile: int) -> bool:
    """Zamrożony nagłówek na każdej kartce, chyba że człowiek sam wybrał, co się powtarza."""
    tytuly, q = "_xlnm.Print_Titles", f"{{{_S}}}"
    nazwy = zeszyt.find(f"{q}definedNames")
    if nazwy is None:
        nazwy = etree.Element(f"{q}definedNames", nsmap=zeszyt.nsmap)
        przed = [
            x for x in map(zeszyt.find, (f"{q}sheets", f"{q}functionGroups", f"{q}externalReferences")) if x is not None
        ]
        przed[-1].addnext(nazwy)
    elif any(x.get("name") == tytuly and x.get("localSheetId") == str(nr) for x in nazwy):
        return False
    nowa = etree.SubElement(nazwy, f"{q}definedName", name=tytuly, localSheetId=str(nr))
    nowa.text = "'" + nazwa.replace("'", "''") + f"'!$1:${ile}"
    return True


def _ustaw_druk(dane: bytes) -> tuple[bytes | None, float]:
    """(nowa treść karty albo None, zmniejszenie druku). Wiersze przechodzą bajt w bajt: bywa ich kilkaset tysięcy."""
    m = _DANE.search(dane)
    if m is None:
        return None, 1.0
    pusty = b"<" + m[1] + b"/>"
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    karta = etree.fromstring(dane[: m.start()] + pusty + dane[m.end() :], parser)
    q = lambda n: f"{{{_S}}}{n}"  # noqa: E731
    wlasciwosci, ustawienie = karta.find(q("sheetPr")), karta.find(q("pageSetup"))
    dopasuj = None if wlasciwosci is None else wlasciwosci.find(q("pageSetUpPr"))
    if (
        (dopasuj is not None and dopasuj.get("fitToPage") in ("1", "true"))
        or karta.find(q("colBreaks")) is not None
        or (ustawienie is not None and ustawienie.get("scale", "100") != "100")
    ):
        return None, 1.0
    if wlasciwosci is None:
        wlasciwosci = etree.Element(q("sheetPr"), nsmap=karta.nsmap)
        karta.insert(0, wlasciwosci)
    if dopasuj is None:
        dopasuj = etree.SubElement(wlasciwosci, q("pageSetUpPr"))
    dopasuj.set("fitToPage", "1")
    if ustawienie is None:
        ustawienie = etree.Element(q("pageSetup"), nsmap=karta.nsmap)
        przed = [x for x in karta if isinstance(x.tag, str) and etree.QName(x).localname in _PRZED_USTAWIENIEM]
        przed[-1].addnext(ustawienie)
        ustawienie.set("paperSize", "9")
    ustawienie.set("fitToWidth", "1")
    ustawienie.set("fitToHeight", "0")
    szerokosc = _szerokosc(karta, m[0]) / _PIKSELI_NA_CAL
    brzegi = karta.find(q("pageMargins"))
    brzeg = sum(float(brzegi.get(x, 0.7)) for x in ("left", "right")) if brzegi is not None else 1.4
    if ustawienie.get("orientation", "default") == "default" and szerokosc > _A4[0] - brzeg:
        ustawienie.set("orientation", "landscape")
    miejsce = _A4[ustawienie.get("orientation") == "landscape"] - brzeg
    nowa = etree.tostring(karta, xml_declaration=True, encoding="UTF-8", standalone=True)
    n = _DANE.search(nowa)
    assert n is not None  # noqa: S101 - ten sam element, który wstawiliśmy wyżej
    # Funkcja zamiast tekstu: w treści komórek bywa „\1”.
    return nowa[: n.start()] + m[0] + nowa[n.end() :], min(1.0, miejsce / max(szerokosc, 0.1))


def _szerokosc(karta: Any, wiersze: bytes) -> float:
    """Szerokość kolumn z danymi w pikselach ekranu, tak jak liczy ją Excel."""
    ostatnia = 0
    # Komórki bez treści, z samym wyglądem, się nie drukują.
    for x in {m[1] for m in re.finditer(rb"<(?:\w+:)?c\b[^>]*?\br=\"([A-Z]{1,3})\d+\"[^>]*(?<!/)>", wiersze)}:
        nr = 0
        for znak in x:
            nr = nr * 26 + znak - 64
        ostatnia = max(ostatnia, nr)
    format_ = karta.find(f"{{{_S}}}sheetFormatPr")
    zwykla = float((format_.get("defaultColWidth") if format_ is not None else None) or 9.14)
    szer = {}
    for k in karta.iter(f"{{{_S}}}col"):
        for nr in range(int(k.get("min", 1)), min(int(k.get("max", 1)), ostatnia) + 1):
            szer[nr] = 0.0 if k.get("hidden") in ("1", "true") else float(k.get("width") or zwykla)
    return sum(szer.get(nr, zwykla) * 7 for nr in range(1, ostatnia + 1))


# --- Word ze śledzonymi zmianami ---------------------------------------------------------------------------------------

_USUNIETE = ("del", "moveFrom")
_DOPISANE = ("ins", "moveTo")


def _q(nazwa: str) -> str:
    return f"{{{_W}}}{nazwa}"


def _zmiany_worda(plik: Path, nazwa: str, przyjmij: bool, uwagi: list[str]) -> None:
    try:
        with Paczka(plik) as p:
            czesci = [
                n for n in p.nazwy if re.fullmatch(r"word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml", n)
            ]
            ze_zmianami = [n for n in czesci if re.search(rb"<w:(ins|del|moveFrom|moveTo)\b", p.dane(n))]
            if not ze_zmianami:
                return
            if not przyjmij:
                uwagi.append(
                    f"„{nazwa}” ma śledzone zmiany i w PDF-ie widać je jako skreślenia i dopiski, tak jak w Wordzie. Gdy ma "
                    "iść czysta wersja po poprawkach, zrób to jeszcze raz z przyjmij_zmiany."
                )
                return
            for n in ze_zmianami:
                przyjmij_zmiany(p.xml(n))
            p.zapisz(plik)
    except (OSError, zipfile.BadZipFile, KeyError):
        return  # uszkodzony: powie o tym program, który go otwiera
    uwagi.append(f"„{nazwa}”: śledzone zmiany są w PDF-ie przyjęte, a w Wordzie zostały bez zmian.")


def przyjmij_zmiany(korzen: Any) -> None:
    """Tekst tak, jak po „Zaakceptuj wszystkie zmiany”: skreślenia znikają, dopiski zostają zwykłym tekstem."""
    for tr in list(korzen.iter(_q("tr"))):
        if tr.find(f"{_q('trPr')}/{_q('del')}") is not None:
            tr.getparent().remove(tr)
    for tbl in list(korzen.iter(_q("tbl"))):
        if tbl.find(f".//{_q('tr')}") is None:
            tbl.getparent().remove(tbl)
    skreslone = [
        p
        for p in korzen.iter(_q("p"))
        if any(p.find(f"{_q('pPr')}/{_q('rPr')}/{_q(x)}") is not None for x in _USUNIETE)
    ]
    for el in list(korzen.iter()):
        if not isinstance(el.tag, str) or el.getparent() is None or etree.QName(el).namespace != _W:
            continue
        n = etree.QName(el).localname
        if n in _USUNIETE or (n.endswith("Change") and n != "cellMergeChange") or re.fullmatch(r"move\w+Range\w+", n):
            _wyrzuc(el)
        elif n in _DOPISANE:
            for d in list(el):
                el.addprevious(d)
            _wyrzuc(el)
    for p in reversed(skreslone):  # od końca: kilka skreślonych pod rząd skleja się w jeden
        tresc = [x for x in p if x.tag != _q("pPr")]
        nastepny = p.getnext()
        if nastepny is not None and nastepny.tag == _q("p"):
            miejsce = 1 if len(nastepny) and nastepny[0].tag == _q("pPr") else 0
            for i, x in enumerate(tresc):
                nastepny.insert(miejsce + i, x)
        elif tresc or p.getparent().tag == _q("tc"):
            continue  # komórka musi mieć akapit
        p.getparent().remove(p)


def _wyrzuc(el: Any) -> None:
    rodzic = el.getparent()
    if rodzic is not None:
        rodzic.remove(el)


# --- bez LibreOffice: macOS --------------------------------------------------------------------------------------------

# Szybki podgląd rysuje kartkę razem z marginesami i najmniejszą wysokością; marginesy daje tu wydruk, na każdej stronie.
_DRUK = (
    "<style>*{-webkit-print-color-adjust:exact}html,body{background:#fff!important}body{margin:0!important}"
    "tr,img{break-inside:avoid}%s</style>"
)
_DRUK_KARTKA = _DRUK % "body>div{padding:0!important;min-height:0!important}"
_KOLUMN_W_PIONIE = 8

_JXA = """
ObjC.import('Cocoa'); ObjC.import('WebKit');
function run(a) {
  $.NSApplication.sharedApplication.setActivationPolicy(2);
  const czekaj = s => $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(s));
  const pliki = $.NSFileManager.defaultManager;
  for (let i = 0; i < a.length; i += 4) {
    const lezy = a[i + 2] === '1', brzeg = Number(a[i + 3]);
    const szer = lezy ? 841.89 : 595.28, wys = lezy ? 595.28 : 841.89;
    const druk = $.NSPrintInfo.alloc.init;
    druk.paperSize = $.NSMakeSize(szer, wys);
    druk.orientation = lezy ? 1 : 0;
    druk.topMargin = druk.bottomMargin = druk.leftMargin = druk.rightMargin = brzeg;
    druk.horizontalPagination = 1; druk.verticalPagination = 0;
    druk.horizontallyCentered = false; druk.verticallyCentered = false;
    druk.dictionary.setObjectForKey($.NSPrintSaveJob, $.NSPrintJobDisposition);
    druk.dictionary.setObjectForKey($.NSURL.fileURLWithPath(a[i + 1]), $.NSPrintJobSavingURL);
    const ramka = $.NSMakeRect(0, 0, szer - 2 * brzeg, wys - 2 * brzeg);
    const widok = $.WKWebView.alloc.initWithFrameConfiguration(ramka, $.WKWebViewConfiguration.alloc.init);
    const okno = $.NSWindow.alloc.initWithContentRectStyleMaskBackingDefer(ramka, 0, 2, false);
    okno.contentView = widok;
    const adres = $.NSURL.fileURLWithPath(a[i]);
    widok.loadFileURLAllowingReadAccessToURL(adres, adres);
    czekaj(0.2);
    for (let k = 0; k < 200 && widok.loading; k++) czekaj(0.1);
    czekaj(0.2);
    const zadanie = widok.printOperationWithPrintInfo(druk);
    zadanie.showsPrintPanel = false; zadanie.showsProgressPanel = false;
    zadanie.view.frame = ramka;
    zadanie.runOperationModalForWindowDelegateDidRunSelectorContextInfo(okno, $(), null, null);
    // Druk dopisuje plik po kawałku i na zajętym Macu staje w połowie: cały jest dopiero ten ze znacznikiem końca.
    for (let k = 0; k < 900; k++) {
      czekaj(0.1);
      if (!pliki.fileExistsAtPath(a[i + 1])) {
        if (k > 200) break;
        continue;
      }
      const plik = $.NSFileHandle.fileHandleForReadingAtPath(a[i + 1]);
      plik.seekToFileOffset(Math.max(0, Number(plik.seekToEndOfFile) - 32));
      const koncowka = ObjC.unwrap($.NSString.alloc.initWithDataEncoding(plik.readDataToEndOfFile, 5));
      plik.closeFile;
      if (koncowka && koncowka.includes('%%EOF')) break;
    }
  }
}
"""


def _przez_system(kopia: Path, oryginal: Path) -> tuple[Path, list[str]]:
    """(PDF, karty pokazane nie do końca)"""
    roz, folder = kopia.suffix, kopia.parent
    cel = folder / "calosc.pdf"
    if roz == ".pptx":
        _slajdy(kopia, folder, cel)
        return cel, []
    kartka = roz in (".doc", ".docx", ".ppt")
    try:
        karty = podglad_okna.karty_html(kopia, _DRUK_KARTKA if kartka else _DRUK % "")
    except (OSError, subprocess.SubprocessError):
        raise BladPamieci(f"„{oryginal.name}” się nie otwiera: plik jest uszkodzony albo ma hasło. {RECZNIE}") from None
    argv, czesci = [], []
    urwane = [f"„{k.nazwa}”" for k in karty if k.urwana]
    for i, k in enumerate(karty):
        strona, pdf = folder / f"{i}.html", folder / f"{i}.pdf"
        strona.write_text(k.html, "utf-8")
        kolumn = max((w.count("<td") for w in re.split(r"<tr\b", k.html)), default=0)
        lezy = roz == ".ppt" or (roz in podglad_plikow.ARKUSZE and kolumn > _KOLUMN_W_PIONIE)
        argv += [str(strona), str(pdf), "1" if lezy else "0", "36" if roz in podglad_plikow.ARKUSZE else "56"]
        czesci.append(pdf)
    try:
        subprocess.run(  # noqa: S603 - stały skrypt
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", _JXA, *argv],
            capture_output=True,
            timeout=LIMIT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass  # brak pliku niżej mówi to samo
    if not all(_dopisany(x) for x in czesci):
        raise BladPamieci(f"„{oryginal.name}”: macOS nie zapisał go jako PDF. Spróbuj jeszcze raz, a potem: {RECZNIE}")
    from pypdf import PdfWriter

    w = PdfWriter()
    for karta, x in zip(karty, czesci, strict=True):
        od = len(w.pages)
        w.append(str(x), import_outline=False)
        while len(w.pages) > 1 and _pusta(w.pages[-1]):  # wydruk zostawia czasem pustą kartkę na końcu
            w.remove_page(len(w.pages) - 1)
        if len(karty) > 1 and len(w.pages) > od:
            w.add_outline_item(karta.nazwa, od)  # tak samo robi LibreOffice: zakładka na kartę arkusza
    w.write(cel)
    return cel, urwane


def _dopisany(pdf: Path) -> bool:
    """PDF zapisany do końca. Urwany nie ma znacznika na końcu, a czytnik mógłby wziąć z niego tylko część stron."""
    return pdf.is_file() and pdf.read_bytes().rstrip().endswith(b"%%EOF")


def _pusta(strona: Any) -> bool:
    return not strona.extract_text().strip() and not strona.images


def _slajdy(plik: Path, folder: Path, cel: Path) -> None:
    from pptx import Presentation

    ile = len(Presentation(str(plik)).slides)
    if not ile:
        raise BladPamieci(f"„{plik.name}” nie ma żadnego slajdu")
    obrazy = []
    for od in range(1, ile + 1, podglad_plikow.NA_ARKUSZU):
        numery = list(range(od, min(od + podglad_plikow.NA_ARKUSZU, ile + 1)))
        t = folder / f"slajdy{od}"
        t.mkdir()
        for img in podglad_plikow._slajdy_mac(plik, numery, t, 2000).obrazy:
            jpg = t / f"{len(obrazy)}.jpg"
            img.save(jpg, "JPEG", quality=88)
            obrazy.append(jpg)
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(cel))
    for jpg in obrazy:
        szer, wys = ImageReader(str(jpg)).getSize()
        rozmiar = (960, 960 * wys / szer)
        c.setPageSize(rozmiar)
        c.drawImage(str(jpg), 0, 0, *rozmiar)
        c.showPage()
    c.save()
