"""Pliki w zleceniu (PELNA_PRACA_PLAN.md, E2): czytanie załączników i gotowe pliki do wątku.

- Załączniki z wątku leżą w katalogu wejścia zlecenia (kładzie je warstwa rozmowy). Kamil czyta je przez `czytaj`:
  CSV, XLSX, PDF, DOCX, TXT i MD jako tekst, a starsze i rzadsze rodzaje czyta rodzaje_plikow.py. Zdjęcia i obrazy (`obrazy.OBRAZY`) model ogląda: idą z poleceniem albo
  w wyniku `plik_czytaj` (obrazy.py).
- Gotowe pliki (XLSX z formułami, PDF oferty, PDF i DOCX pisma) powstają w katalogu wyników zlecenia, który zostaje
  po zleceniu (np. na załącznik do maila po zatwierdzeniu). Do rozmowy idzie ten, który wskaże Kamil (wybor_plikow.py).
- Kwoty liczy kod (Decimal, zaokrąglenie połówkowe w górę do groszy), nie model: model dostaje sumy w wyniku narzędzia
  i przepisuje je do odpowiedzi.
"""

from __future__ import annotations

import csv
import io
import itertools
import logging
import re
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

from openkamil import (
    nagrania,
    obrazy,
    obrazy_w_tresci,
    pliki_rozmowy,
    rodzaje_plikow,
    sciezki,
    tresc_pdf,
    uklad_kolumn,
)
from openkamil.pamiec import BladPamieci
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)
CZCIONKI = Path(__file__).parent / "czcionki"
MAX_TEKST = 20000  # znaków z jednego pliku do modelu naraz; dalsze kawałki: od_znaku
MAX_ROZMIAR_WEJSCIA = 20 * 1024 * 1024  # tyle plik_czytaj czyta tekstem; większe pliki otwiera program (kod_uruchom)
MAX_Z_ROZMOWY = 100 * 1024 * 1024  # plik z wątku Slacka albo Teams, który Kamil bierze do pracy
NAZWA = re.compile(r"^[\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ][\w ąćęłńóśźżĄĆĘŁŃÓŚŹŻ.,()-]{0,99}$")
GROSZ = Decimal("0.01")


# --- kwoty ------------------------------------------------------------------------------------------------------------
def kwota(x: object) -> Decimal:
    """Liczba z tekstu albo liczby: "1 900,00", "1900.00", 1900 -> Decimal. Błąd do pokazania modelowi."""
    if isinstance(x, bool):
        raise BladPamieci(f"„{x}” to nie liczba")
    if isinstance(x, int | float | Decimal):
        return Decimal(str(x))
    t = str(x or "").strip().replace(" ", "").replace(" ", "").removesuffix("zł").removesuffix("PLN")
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    t = t.replace(",", ".")
    try:
        return Decimal(t)
    except InvalidOperation:
        raise BladPamieci(f"„{x}” to nie liczba") from None


def grosze(x: Decimal) -> Decimal:
    return x.quantize(GROSZ, rounding=ROUND_HALF_UP)


def liczba(x: Decimal) -> str:
    """14391 -> "14 391,00" (twarda spacja między tysiącami)."""
    return f"{grosze(x):,.2f}".replace(",", " ").replace(".", ",")


def zl(x: Decimal) -> str:
    return f"{liczba(x)} zł"


def _procent(x: Decimal) -> str:
    return f"{x.normalize():f}".replace(".", ",") + "%"


# --- katalogi ---------------------------------------------------------------------------------------------------------
def nazwa_pliku(nazwa: str, rozszerzenie: str) -> str:
    n = Path((nazwa or "").strip()).name
    if n.lower().endswith(rozszerzenie):
        n = n[: -len(rozszerzenie)]
    if not NAZWA.match(n) or ".." in n:
        raise BladPamieci("nazwa pliku: litery, cyfry, spacja, kropka, myślnik, bez ukośników, do 100 znaków")
    return n + rozszerzenie


class SpozaMaca(BladPamieci):
    """Pełna ścieżka, której Kamil nie otworzy na Macu: może to ścieżka z programu, więc liczy się sama nazwa."""


class Katalogi(list[Path]):
    """Foldery plików zlecenia. `z_maca` bierze do zlecenia plik podany pełną ścieżką (dysk.wez), więc każde narzędzie,
    które czyta pliki, przyjmuje też plik z komputera właściciela, bez osobnego kroku."""

    def __init__(self, katalogi: Iterable[Path], z_maca: Callable[[str], Path] | None = None) -> None:
        super().__init__(katalogi)
        self.z_maca = z_maca


def znajdz(nazwa: str, katalogi: list[Path]) -> Path:
    """Plik zlecenia po nazwie albo plik z komputera właściciela po pełnej ścieżce."""
    z_maca = getattr(katalogi, "z_maca", None)
    if z_maca is None or not sciezki.pelna((nazwa or "").strip()):
        return _w_zleceniu(nazwa, katalogi)
    try:
        return z_maca(nazwa.strip())
    except SpozaMaca as e:
        powod = str(e)
    try:
        return _w_zleceniu(nazwa, katalogi)
    except BladPamieci as e:
        raise BladPamieci(f"{e}. {powod}") from None


def _w_zleceniu(nazwa: str, katalogi: list[Path]) -> Path:
    n = Path((nazwa or "").strip()).name
    for k in katalogi:
        p = k / n
        if n and p.is_file() and p.resolve().parent == k.resolve():
            return p
    for k in katalogi:
        if co_dalej := pliki_rozmowy.co_z_brakujacym(k, n):
            raise BladPamieci(co_dalej)
    dostepne = ", ".join(lista(katalogi)) or "brak plików"
    raise BladPamieci(f"nie ma pliku „{n}” wśród plików tego zlecenia ani Twoich gotowych plików; dostępne: {dostepne}")


def lista(katalogi: list[Path]) -> list[str]:
    return sorted({p.name for k in katalogi if k.is_dir() for p in k.iterdir() if p.is_file()})


# --- czytanie ---------------------------------------------------------------------------------------------------------
def _przytnij(t: str, od: int = 0, ile: int | None = None, *, calosc: bool = True) -> str:
    """Kawałek treści od znaku `od` (najwyżej `ile` znaków), cięty na końcu linii, z tym, skąd czytać dalej. Długą umowę da się tak przeczytać
    do końca, a nie tylko jej początek. `calosc`: False, gdy po `t` są jeszcze skany albo obrazy, których nikt nie czytał."""
    if not calosc and od >= len(t):
        return (
            f"(do tego miejsca skan albo obraz jeszcze się czyta; zawołaj jeszcze raz z tym samym miejscem, dalej: od_znaku={od}. "
            "To, co już przeczytane, nie czyta się drugi raz)"
        )
    if od < 0 or (od and od >= len(t)):
        raise BladPamieci(f"od_znaku poza plikiem: treść ma {len(t)} znaków")
    ile = ile or MAX_TEKST
    kawalek = t[od : od + ile]
    dalej = od + len(kawalek)
    if dalej >= len(t) and calosc:
        return kawalek + ("\n(koniec pliku)" if od else "")
    if dalej < len(t) and (linia := kawalek.rfind("\n")) > ile // 2:
        kawalek, dalej = kawalek[:linia], od + linia + 1
    ze = str(len(t)) if calosc else "nieznanej liczby, bo dalsze skany i obrazy czytam po kolei"
    return (
        f"{kawalek}\n(…znaki {od}-{dalej} z {ze}; to nie koniec pliku, dalej: od_znaku={dalej}. Dużą tabelę policz "
        "programem w kod_uruchom, nie z tego fragmentu)"
    )


def _w_komorce(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime) and v.time() == time():
        return str(v.date())  # sama data w arkuszu: bez „00:00:00”
    return str(v)


MAX_PUSTYCH = 30  # tyle pustych pól z rzędu widać jako „| |”; dłuższą przerwę opisujemy


def _wiersz_arkusza(w: list[object]) -> str:
    """Wiersz do ostatniego zapisanego pola. Jedna zabłąkana komórka na końcu arkusza (kolumna XFD) dawała tysiące
    pustych pól, w których ginęła treść."""
    pola: list[str] = []
    pustych = 0
    for v in w:
        if v is None:
            pustych += 1
            continue
        pola += [""] * pustych if pustych <= MAX_PUSTYCH else [f"[{pustych} pustych pól]"]
        pola.append(_w_komorce(v))
        pustych = 0
    return " | ".join(pola)


def _wiersze_tekstem(wiersze: list[list[object]]) -> str:
    return "\n".join(" | ".join(_w_komorce(v) for v in w) for w in wiersze)


BEZ_WARTOSCI = "[formuła bez zapisanego wyniku]"


def _ma_formuly(p: Path) -> bool:
    """Czy w skoroszycie jest formuła (bez wczytywania go drugi raz, gdy ma same wartości)."""
    try:
        with zipfile.ZipFile(p) as z:
            for n in z.namelist():
                if n.startswith("xl/worksheets/") and n.endswith(".xml"):
                    with z.open(n) as f:
                        koniec = b""
                        while kawalek := f.read(1 << 20):
                            if b"<f>" in koniec + kawalek or b"<f " in koniec + kawalek:
                                return True
                            koniec = kawalek[-3:]
    except (OSError, zipfile.BadZipFile):
        return False
    return False


def _skoroszyt(p: Path, obrazki: obrazy_w_tresci.Zbior | None = None) -> str:
    from openpyxl import load_workbook

    from openkamil import wyglad_arkusza

    # Otwarty plik zamiast ścieżki: po ścieżce openpyxl odmawia przy innej końcówce nazwy (XLSX zapisany jako .xls).
    with p.open("rb") as wartosci, p.open("rb") as formuly:
        wb = load_workbook(wartosci, read_only=True, data_only=True)
        wzory = load_workbook(formuly, read_only=True) if _ma_formuly(p) else None
        return _arkusze_tekstem(wb, wzory, wyglad_arkusza.czytaj(p), obrazki)


_ADRES_W_FORMULE = re.compile(r"(?<![\w.])(\$?)([A-Z]{1,3})(\$?)(\d{1,7})(?![\w(.])")
MAX_FORMUL_W_OPISIE = 40
JAK_CZYTAC_ARKUSZ = " (na początku numer wiersza, pola od kolumny A)"


class _Formuly:
    """Formuły arkusza w skrócie: ta sama formuła przeciągnięta w dół to jeden wpis („F2:F20 =D2*E2”)."""

    def __init__(self) -> None:
        self._grupy: list[list] = []  # [kolumna, od wiersza, do wiersza, formuła, formuła względem swojego miejsca]
        self._ostatnia: dict[int, list] = {}

    def dodaj(self, w: int, k: int, formula: str) -> None:
        from openpyxl.utils import column_index_from_string

        wzgledna = _ADRES_W_FORMULE.sub(
            lambda m: (
                f"{m[2] if m[1] else column_index_from_string(m[2]) - k}{m[1]};{m[4] if m[3] else int(m[4]) - w}{m[3]}"
            ),
            formula,
        )
        g = self._ostatnia.get(k)
        if g is not None and g[2] == w - 1 and g[4] == wzgledna:
            g[2] = w
            return
        self._ostatnia[k] = [k, w, w, formula, wzgledna]
        self._grupy.append(self._ostatnia[k])

    def tekst(self) -> list[str]:
        from openpyxl.utils import get_column_letter

        if not self._grupy:
            return []
        opisy = [
            f"{get_column_letter(k)}{od}{f':{get_column_letter(k)}{do}' if do > od else ''} {_w_komorce(f)[:200]}"
            for k, od, do, f, _ in self._grupy[:MAX_FORMUL_W_OPISIE]
        ]
        reszta = len(self._grupy) - len(opisy)
        return ["Formuły: " + "; ".join(opisy) + (f"; i {reszta} innych" if reszta else "")]


def _arkusze_tekstem(wb, wzory, wyglad, obrazki=None) -> str:  # noqa: ANN001 - skoroszyty openpyxl
    czesci, bez_wyniku = [], 0
    for ark in wb.worksheets:
        wiersze: list[str] = []
        # Zakres zapisany w pliku bywa całym arkuszem (miliardy pustych pól). Bez niego wiersz kończy się tam, gdzie dane.
        ark.reset_dimensions()
        formuly = _Formuly()
        if wzory:
            wzory[ark.title].reset_dimensions()
        drugie = wzory[ark.title].iter_rows(values_only=True) if wzory else itertools.repeat(())
        for nr, (w, f) in enumerate(zip(ark.iter_rows(values_only=True), drugie, strict=False), 1):
            wiersz = list(w)
            for i, v in enumerate(f):
                if not isinstance(v, str) or not v.startswith("="):
                    continue
                formuly.dodaj(nr, i + 1, v)
                if i < len(wiersz) and wiersz[i] is None:
                    wiersz[i] = f"{v} {BEZ_WARTOSCI}"
                    bez_wyniku += 1
            if any(v is not None for v in wiersz):
                wiersze.append(f"{nr}: {_wiersz_arkusza(wiersz)}")
        w = wyglad.get(ark.title)
        ukryty = " (ukryty, człowiek go nie widzi)" if w and w.ukryty else ""
        naglowek = f"Arkusz „{ark.title}”{ukryty}, {len(wiersze)} wierszy{JAK_CZYTAC_ARKUSZ}:"
        # Przed wierszami, bo długi arkusz jest przycinany i jego koniec model widzi dopiero, gdy czyta dalej.
        na_arkuszu = [
            f"Przy {gdzie}: {znak}"
            for gdzie, czesc, wyciecie in (w.obrazki if w and obrazki else ())
            if (znak := obrazki.znak(czesc, wyciecie))
        ]
        czesci.append("\n".join([*(w.opis() if w else ()), naglowek, *wiersze, *formuly.tekst(), *na_arkuszu]))
    wb.close()
    if wzory:
        wzory.close()
    uwaga = (
        f"UWAGA: {bez_wyniku} formuł nie ma zapisanego wyniku. Excel je policzy po otwarciu, ale podgląd w Slacku, "
        "Teams i telefonie pokaże 0 albo pustą komórkę. Gdy to Twój plik, zapisz go z wynikami (xlsx_utworz z sumy "
        "robi to sam; w kod_uruchom: xlsxwriter, write_formula z value).\n"
        if bez_wyniku
        else ""
    )
    return uwaga + ("\n\n".join(czesci) or "pusty skoroszyt")


def docx_tekst(p: Path, *, do_porownania: bool = False, obrazki: obrazy_w_tresci.Zbior | None = None) -> str:
    """Cała treść Worda w takiej kolejności, w jakiej stoi. `do_porownania`: bez numerów nadanych przez Worda (jeden
    wstawiony punkt przesuwa wszystkie następne) i tak, jakby zmiany z recenzji były przyjęte."""
    from openkamil import tresc_word

    return tresc_word.tekst(p, _wiersze_tekstem, numery=not do_porownania, po_zmianach=do_porownania, obrazy=obrazki)


def _nie_tekst(p: Path) -> str:
    """Pliku nie da się przeczytać jako tekst: co z nim zrobić na tym komputerze."""
    from openkamil import komputer

    co = f"„{p.name}” to nie tekst ani dokument, który czytam wprost"
    if komputer.wlaczone():
        return (
            f"{co}. Otwórz go programem: kod_uruchom albo powloka_uruchom (pliki z rozmowy leżą tam w "
            f"{komputer.ZALACZNIKI}/). Archiwa RAR, 7Z i TAR rozpakuje tar -xf, film bez dźwięku przeczyta ffmpeg, a do "
            f"innych rodzajów doinstalujesz pakiet (pip install). Gdy to nie pomoże, powiedz osobie, w jakim formacie "
            "przysłać plik"
        )
    return tu(
        f"{co}, a programy na tym komputerze są wyłączone. Poproś o ten plik zapisany jako PDF, DOCX, XLSX, CSV albo "
        "zdjęcie"
    )


def czytaj(
    p: Path,
    od: int = 0,
    poloz: rodzaje_plikow.Poloz | None = None,
    ile: int | None = None,
    *,
    czesci: bool = True,
    skany: bool = True,
    obejrzyj: list[int] | None = None,
) -> str:
    """Treść pliku jako tekst dla modelu (z liczbą wierszy przy tabelach), od znaku `od`, najwyżej `ile`. `poloz` kładzie
    pliki z paczki ZIP i załączniki maila obok plików zlecenia; bez niego jest sama ich lista. `czesci`: długi zapis
    nagrania można zapisać w częściach obok nagrania (nie, gdy to kopia na chwilę). `skany`: strony PDF-a, które są
    obrazem, i obrazy wstawione do pliku czytam z obrazu, gdy ten komputer to umie; bez tego jest sam tekst z pliku. `obejrzyj` dostaje numery stron, których tekstu tu nie ma."""
    roz = rodzaje_plikow.rodzaj(p)
    if roz in obrazy.OBRAZY:
        raise BladPamieci(f"„{p.name}” to obraz, nie tekst: obejrzysz go przez plik_czytaj (obraz przyjdzie w wyniku)")
    if roz in nagrania.DZWIEK:
        return nagrania.dla_modelu(p, min(ile or MAX_TEKST, MAX_TEKST), czesci=czesci)
    if p.stat().st_size > MAX_ROZMIAR_WEJSCIA and roz != ".zip":
        raise BladPamieci(
            "plik jest większy niż 20 MB, więc nie czytam go tu w całości; otwórz go programem w kod_uruchom (pliki z "
            "wątku leżą tam w zalaczniki/) i wypisz potrzebny fragment albo podsumowanie"
        )
    if roz == ".csv":
        tekst = rodzaje_plikow.dekoduj(p.read_bytes())
        try:
            dialekt = csv.Sniffer().sniff(tekst[:4096], delimiters=",;\t")
        except csv.Error:
            dialekt = csv.excel
        wiersze = [w for w in csv.reader(io.StringIO(tekst), dialekt) if any(c.strip() for c in w)]
        return _przytnij(
            f"CSV: nagłówek i {max(len(wiersze) - 1, 0)} wierszy danych:\n" + _wiersze_tekstem(wiersze),
            od,
            ile,
        )
    if roz in Z_OBRAZAMI and skany:
        zbior = obrazy_w_tresci.Zbior(p)
        tekst = Z_OBRAZAMI[roz](p, zbior)
        tekst, calosc, odczytane = obrazy_w_tresci.rozwin(tekst, zbior, od + (ile or MAX_TEKST), tresc_pdf.CZAS_S)
        kawalek = _przytnij(tekst, od, ile, calosc=calosc)
        return odczytane.uwagi(od, od + len(kawalek)) + kawalek
    if roz in (".xlsx", ".xlsm"):
        return _przytnij(_skoroszyt(p), od, ile)
    if roz == ".pdf":
        from pypdf import PdfReader

        r = PdfReader(p)
        if r.is_encrypted and not r.decrypt(""):
            raise BladPamieci(rodzaje_plikow.HASLO_PDF.format(nazwa=p.name))
        tresc = [(s.extract_text() or "").strip() for s in r.pages]
        from openkamil import uwagi_pdf, zmiany_pdf

        pola = ""
        for opis in (uwagi_pdf.opis, zmiany_pdf.opis_pol):
            try:
                pola += opis(p, r)
            except Exception:  # dziwny formularz albo uwaga nie zabiera treści strony
                log.exception("pola i uwagi PDF")
        t = tresc_pdf.zloz(p, tresc, od + (ile or MAX_TEKST), pola, skany=skany)
        if obejrzyj is not None:
            obejrzyj += t.bez_tekstu
        kawalek = _przytnij(t.tekst, od, ile, calosc=t.calosc)
        return tresc_pdf.uwagi(t, od, od + len(kawalek), len(tresc)) + kawalek
    if roz == ".docx":
        return _przytnij(docx_tekst(p), od, ile)
    if roz == ".pptx":
        return _przytnij(slajdy_tekstem(p), od, ile)
    if (tekst := rodzaje_plikow.tekst(p, roz, poloz)) is None:
        raise BladPamieci(_nie_tekst(p))
    return _przytnij(tekst, od, ile)


def slajdy_tekstem(p: Path, *, uwagi: bool = True, obrazki: obrazy_w_tresci.Zbior | None = None) -> str:
    from openkamil import tresc_slajdow

    return tresc_slajdow.czytaj(p, _wiersze_tekstem, uwagi=uwagi, obrazy=obrazki)


# Pliki, w których treść bywa na wklejonym obrazie. PDF ma swoją drogę (tresc_pdf), bo tam obrazem bywa cała strona.
Z_OBRAZAMI: dict[str, Callable[[Path, obrazy_w_tresci.Zbior], str]] = {
    ".docx": lambda p, z: docx_tekst(p, obrazki=z),
    ".pptx": lambda p, z: slajdy_tekstem(p, obrazki=z),
    ".xlsx": _skoroszyt,
    ".xlsm": _skoroszyt,
    ".odt": lambda p, z: rodzaje_plikow.odt(p, z),
}


# --- XLSX -------------------------------------------------------------------------------------------------------------
LICZBA = re.compile(r"^-?(0|[1-9]\d{0,2}(?:[  ]?\d{3})*)(?:[.,]\d+)?$")
DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _z_procentem(v: object) -> object:
    m = PROCENT.match(v.strip()) if isinstance(v, str) else None
    return Procent(kwota(m[1]) / 100) if m else _komorka(v)


PROCENT = re.compile(r"^(-?\d{1,4}(?:[.,]\d{1,4})?) ?%$")


class Procent(Decimal):
    """„23%” w komórce to liczba 0,23 pokazana jako procent, tak jak po wpisaniu w Excelu."""


def _komorka(v: object) -> object:
    """Tekst, który wygląda na liczbę albo datę ISO, idzie do arkusza jako liczba albo data (żeby działały formuły)."""
    if isinstance(v, str):
        s = v.strip()
        if LICZBA.match(s):
            return kwota(s)
        if DATA.match(s):
            try:
                return date.fromisoformat(s)
            except ValueError:
                return s
        return s
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, int | float):
        return Decimal(str(v))
    return str(v)


@dataclass(frozen=True)
class Arkusz:
    nazwa: str
    wiersze: int
    sumy: dict[str, Decimal]
    kolumny: list[str] = field(default_factory=list)
    wzory: list[str] = field(default_factory=list)  # opisy: co z czego się liczy
    podane: dict[int, dict[int, Decimal]] = field(default_factory=dict)  # kolumna ze wzorem od modelu: jego liczby
    podane_obok: list[str] = field(default_factory=list)  # liczby dane, porównywane z kolumną obok: zostały liczbami


@dataclass
class Karta:
    tytul: str
    kolumny: list[str]
    dane: list[list[object]]
    sumy: dict[str, Decimal]
    formuly: dict[tuple[int, int], tuple[str, object]] = field(default_factory=dict)  # (wiersz danych, kolumna)
    daty: set[int] = field(default_factory=set)  # kolumny, w których wzór daje datę
    dni: set[int] = field(default_factory=set)  # różnica dat: liczba dni
    calkowite: set[int] = field(default_factory=set)  # podane bez części ułamkowej: sztuki, numery, dni


_BEZ_DATY = re.compile(r"\b(DAYS|YEAR|MONTH|DAY|NETWORKDAYS|IF)\b", re.I)


def _wzory(
    tytul: str, kolumny: list[str], dane: list[list[object]], podane: object, znane: Callable[[], set[str]]
) -> tuple[Karta, Arkusz]:
    """Kolumny liczone wzorem: podane przez model i te, które same wynikają z liczb obok (wzór daje te same liczby)."""
    from openkamil import wzory_kolumn as wk

    lista = podane if isinstance(podane, list) else [podane] if podane else []
    if any(not isinstance(x, dict) or not x.get("kolumna") or not x.get("wzor") for x in lista):
        raise BladPamieci(f"arkusz „{tytul}”: wzory to lista {{kolumna, wzor}}. {wk.JAK_WZOR}")
    wprost = wk.w_kolejnosci([wk.z_tekstu(str(x["kolumna"]), str(x["wzor"]), kolumny) for x in lista], kolumny)
    karta, ark = Karta(tytul, kolumny, dane, {}), Arkusz(tytul, len(dane), {}, kolumny)
    zajete = {w.kolumna for w in wprost}
    for w in wprost:
        ark.podane[w.kolumna] = {i: v for i, x in enumerate(dane) if (v := wk.liczba(x[w.kolumna])) is not None}
        zrodla_dat = {z for z in w.zrodla if any(isinstance(x[z], date) for x in dane) or z in karta.daty}
        if zrodla_dat and not _BEZ_DATY.search(w.tresc):
            (karta.daty if len(zrodla_dat) == 1 else karta.dni).add(w.kolumna)
    razem = wk.wiersz_sumy(dane, len(kolumny)) if not zajete else []
    czyste = dane[:-1] if razem else dane
    same = [w for w, zle in wk.rozpoznaj(czyste, len(kolumny)) if not zle and w.kolumna not in zajete]
    same = [w for w in same if not any(z in zajete for z in w.zrodla)]
    dane_obok = wk.porownane(same, wprost)
    for j in sorted(dane_obok):
        ark.podane_obok.append(kolumny[j])
    same = [w for w in same if w.kolumna not in dane_obok]
    if same:  # kwoty przepisane z pliku człowieka zostają takie, jakie w nim są
        maja = znane()
        same = [w for w in same if kolumny[w.kolumna].strip().casefold() not in maja]
    for w in (*wprost, *same):
        for i in range(w.od, len(czyste)):
            # Pusty wiersz albo odstęp zostaje pusty: wzór pokazałby w nim zero.
            if any(czyste[i][z] not in (None, "") for z in w.zrodla) and (
                w in wprost or czyste[i][w.kolumna] is not None
            ):
                karta.formuly[i, w.kolumna] = w.formula(i, 2, len(czyste) + 1), czyste[i][w.kolumna]
        ark.wzory.append(f"„{kolumny[w.kolumna]}” = {w.opis(kolumny)}")
    for j in razem:
        lit = wk._litery(j + 1)
        karta.formuly[len(dane) - 1, j] = f"=SUM({lit}2:{lit}{len(dane)})", dane[-1][j]
    return karta, ark


def xlsx(sciezka: Path, arkusze: list[dict], znane: Callable[[], set[str]] = set) -> list[Arkusz]:
    """Skoroszyt: nagłówek pogrubiony, liczby jako liczby, wiersz „Razem” z formułą SUMA w kolumnach `sumy`.

    Formuła ma od razu zapisany wynik: podgląd w Slacku, Teams, Finderze i telefonie formuł nie liczy i bez wyniku
    pokazałby 0,00. Kolumny, które wynikają z innych, też mają formuły (wzory_kolumn.py), poza tymi o nazwach `znane`:
    człowiek miał je już jako liczby w swoim pliku. Tekst z załącznika nie staje się formułą ani linkiem (np. =HYPERLINK do obcej strony)."""
    if not isinstance(arkusze, list) or not arkusze:
        raise BladPamieci("arkusze: lista co najmniej jednego arkusza")
    gotowe, wynik, tytuly = [], [], set()
    for i, a in enumerate(arkusze, 1):
        if not isinstance(a, dict):
            raise BladPamieci("każdy arkusz to obiekt {nazwa, kolumny, wiersze, sumy}")
        tytul = re.sub(r"[\[\]:*?/\\]", " ", str(a.get("nazwa") or f"Arkusz {i}")).strip(" '")[:31] or f"Arkusz {i}"
        baza, nr = tytul, 2
        while tytul.casefold() in tytuly:
            tytul = f"{baza[:27]} {nr}"
            nr += 1
        tytuly.add(tytul.casefold())
        kolumny = [str(k) for k in (a.get("kolumny") or [])]
        wiersze = a.get("wiersze") or []
        if not kolumny or not isinstance(wiersze, list) or any(not isinstance(w, list) for w in wiersze):
            raise BladPamieci(f"arkusz „{tytul}”: kolumny to lista nazw, wiersze to lista list wartości")
        if any(len(w) != len(kolumny) for w in wiersze):
            raise BladPamieci(f"arkusz „{tytul}”: każdy wiersz musi mieć {len(kolumny)} wartości (jak kolumny)")
        sumy = [str(s) for s in (a.get("sumy") or [])]
        if nieznane := [s for s in sumy if s not in kolumny]:
            raise BladPamieci(f"arkusz „{tytul}”: nie ma kolumn {', '.join(nieznane)} do zsumowania")
        policzone = {s: Decimal(0) for s in sumy}
        dane = [[_z_procentem(v) for v in w] for w in wiersze]
        karta, ark = _wzory(tytul, kolumny, dane, a.get("wzory"), znane)
        for w in dane:
            for s in sumy:
                v = w[kolumny.index(s)]
                if kolumny.index(s) in ark.podane:
                    continue  # policzy ją wzór
                if v not in (None, "") and not isinstance(v, Decimal):
                    raise BladPamieci(f"arkusz „{tytul}”: w kolumnie {s} jest „{v}”, a to nie liczba")
                policzone[s] += v or Decimal(0)
        karta.sumy = policzone
        karta.calkowite = {
            j for j in range(len(kolumny))
            if all(re.fullmatch(r"\s*-?\d*\s*", str(w[j] if w[j] is not None else "")) for w in wiersze)
        }  # fmt: skip
        ark.sumy.update({s: grosze(v) for s, v in policzone.items()})
        gotowe.append(karta)
        wynik.append(ark)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    _zapisz_xlsx(sciezka, gotowe)
    return wynik


RAMKA_ARKUSZA, TLO_ARKUSZA = "#D0D5DD", "#EEF1F5"  # jak tabele w PDF i Wordzie


def _zapisz_xlsx(sciezka: Path, arkusze: list[Karta]) -> None:
    from xlsxwriter import Workbook
    from xlsxwriter.utility import xl_col_to_name

    wb = Workbook(str(sciezka))
    gotowe: dict[tuple, object] = {}

    def f(wzor: str = "", *, uklad: dict | None = None, suma: bool = False, naglowek: bool = False):  # noqa: ANN202
        klucz = wzor, tuple((uklad or {}).items()), suma, naglowek
        if klucz not in gotowe:
            wyglad = {"valign": "vcenter" if naglowek else "top", "bottom": 1, "bottom_color": RAMKA_ARKUSZA}
            wyglad |= {"num_format": wzor} if wzor else {"text_wrap": True}
            wyglad |= uklad or {}
            wyglad |= {"bold": True, "bg_color": TLO_ARKUSZA} if naglowek or suma else {}
            gotowe[klucz] = wb.add_format(wyglad)
        return gotowe[klucz]

    for karta in arkusze:
        kolumny, dane, sumy = karta.kolumny, karta.dane, karta.sumy
        ws = wb.add_worksheet(karta.tytul)
        strony = uklad_kolumn.odstepy([_strona(j, dane, karta) for j in range(len(kolumny))])
        for j, k in enumerate(kolumny):
            ws.write_string(0, j, k, f(uklad=strony[j], naglowek=True))
        for i, w in enumerate(dane, 1):
            for j, v in enumerate(w):
                s = strony[j]
                if wz := karta.formuly.get((i - 1, j)):
                    jak = "yyyy-mm-dd" if j in karta.daty else "0" if j in karta.dni else "#,##0.00"
                    ws.write_formula(i, j, wz[0], f(jak, uklad=s), float(wz[1]) if isinstance(wz[1], Decimal) else 0)
                elif isinstance(v, bool):
                    ws.write_boolean(i, j, v, f(uklad=s))
                elif isinstance(v, Procent):
                    ws.write_number(i, j, float(v), f("0%" if v * 100 == int(v * 100) else "0.##%", uklad=s))
                elif isinstance(v, Decimal):
                    ws.write_number(i, j, float(v), f(_wzor_liczby(j, karta), uklad=s))
                elif isinstance(v, int):
                    ws.write_number(i, j, v, f("0", uklad=s))
                elif isinstance(v, date):
                    ws.write_datetime(i, j, v, f("yyyy-mm-dd", uklad=s))
                elif v not in (None, ""):  # pusty tekst w komórce dawałby błąd w każdym wzorze, który ją czyta
                    ws.write_string(i, j, str(v), f(uklad=s))
                else:
                    ws.write_blank(i, j, None, f(uklad=s))
        n = len(dane) + 1
        szer = [
            max([max(map(len, k.split() or [""])), len(k) * 0.6] + [len(_w_komorce(w[j])) for w in dane])
            for j, k in enumerate(kolumny)
        ]
        if sumy:
            for j in range(len(kolumny)):
                ws.write_blank(n, j, None, f(suma=True))
            ws.write_string(n, 0, "Razem", f(suma=True))
            for s, v in sumy.items():
                j = kolumny.index(s)
                kol = xl_col_to_name(j)
                # Bez wierszy danych nie ma czego sumować: zakres nie może objąć samej komórki z sumą.
                zakres = f"=SUM({kol}2:{kol}{n})" if dane else "=0"
                ws.write_formula(n, j, zakres, f(_wzor_liczby(j, karta), uklad={"align": "right"}, suma=True), float(v))
                szer[j] = max(szer[j], len(liczba(v)) + 1)
        szer = [min(max(s + 3, 8), 60) for s in szer]
        szer = uklad_kolumn.zmiesc(
            szer,
            {
                j: uklad_kolumn.najdluzsze_slowo([k, *(w[j] for w in dane if isinstance(w[j], str))])
                for j, k in enumerate(kolumny)
                if not strony[j].get("align") or strony[j]["align"] == "left"
            },
        )
        for j, s in enumerate(szer):
            ws.set_column(j, j, s)
        ws.freeze_panes(1, 0)
        # Wydruk i podgląd: wszystkie kolumny na jednej stronie, a nagłówki na każdej następnej.
        ws.set_paper(9)
        if sum(szer) > 90:
            ws.set_landscape()
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0)
    wb.close()


def _wzor_liczby(j: int, karta: Karta) -> str:
    """118 sztuk to „118”, a nie „118,00”. Kolumna ze wzorem ma dwa miejsca, bo wynik bywa ułamkiem."""
    liczona = any(k == j for _, k in karta.formuly)
    return "#,##0" if j in karta.calkowite and not liczona else "#,##0.00"


def _strona(j: int, dane: list[list[object]], karta: Karta) -> str:
    """Nagłówek stoi nad swoimi danymi: liczby do prawej, daty i krótkie numery pośrodku, tekst do lewej."""
    if j in karta.daty:
        return "center"
    v = [w[j] for w in dane if w[j] not in (None, "")]
    if any((i, j) in karta.formuly for i in range(len(dane))):
        return "right"
    if v and all(isinstance(x, date) for x in v):
        return "center"
    if uklad_kolumn.porzadkowa(v):
        return "center"  # numer porządkowy
    return "right" if v and all(isinstance(x, int | Decimal) and not isinstance(x, bool) for x in v) else ""


# --- PDF --------------------------------------------------------------------------------------------------------------
_czcionki_gotowe = False


def _czcionki() -> None:
    global _czcionki_gotowe
    if _czcionki_gotowe:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    pdfmetrics.registerFont(TTFont("Kamil", str(CZCIONKI / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("Kamil-B", str(CZCIONKI / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("Kamil", normal="Kamil", bold="Kamil-B", italic="Kamil", boldItalic="Kamil-B")
    _czcionki_gotowe = True


def _style():  # noqa: ANN202
    from reportlab.lib.styles import ParagraphStyle

    _czcionki()
    return {
        "tekst": ParagraphStyle("tekst", fontName="Kamil", fontSize=10, leading=14),
        "maly": ParagraphStyle("maly", fontName="Kamil", fontSize=8.5, leading=11.5),
        "tytul": ParagraphStyle("tytul", fontName="Kamil-B", fontSize=16, leading=20, spaceAfter=6),
        "h2": ParagraphStyle("h2", fontName="Kamil-B", fontSize=12, leading=16, spaceBefore=8, spaceAfter=4),
        "prawy": ParagraphStyle("prawy", fontName="Kamil", fontSize=10, leading=14, alignment=2),
    }


def _esc(t: str) -> str:
    return (t or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _linie(t: str) -> str:
    return "<br/>".join(_esc(x.strip()) for x in (t or "").strip().splitlines())


BEZ_PODATKU = {"zw": "Zwolnione z VAT", "np": "Nie podlega VAT"}


@dataclass(frozen=True)
class Stawka:
    """Stawka VAT: „23%” albo sprzedaż bez podatku: zwolniona („zw.”) lub niepodlegająca („np.”)."""

    procent: Decimal
    bez_podatku: str = ""

    def __str__(self) -> str:
        return self.bez_podatku or _procent(self.procent)


def stawka(x: object, domyslna: Stawka | None = None) -> Stawka:
    """„23”, 8, „5%”, „zw” (zwolnione z VAT); puste: `domyslna` albo 23%."""
    t = str(x if x is not None else "").strip().casefold().rstrip(".")
    if not t:
        return domyslna or Stawka(Decimal(23))
    if t in BEZ_PODATKU:
        return Stawka(Decimal(0), f"{t}.")
    try:
        v = kwota(t.removesuffix("%"))
    except BladPamieci:
        raise BladPamieci(f"stawka VAT „{x}”: podaj procent, np. 23 albo 8, albo „zw” dla zwolnionych") from None
    if not 0 <= v <= 100:
        raise BladPamieci("rabat od 0 do 99%, VAT od 0 do 100%")
    return Stawka(v)


def _rabat(x: object) -> Decimal:
    r = kwota(x or 0)
    if not 0 <= r < 100:
        raise BladPamieci("rabat od 0 do 99%, VAT od 0 do 100%")
    return r


@dataclass(frozen=True)
class Pozycja:
    nazwa: str
    ilosc: Decimal
    jednostka: str
    cena: Decimal
    vat: Stawka | None = None  # None: stawka całej oferty
    rabat: Decimal = Decimal(0)  # procent, tylko na tę pozycję

    @property
    def wartosc(self) -> Decimal:
        return grosze(self.ilosc * self.cena * (100 - self.rabat) / 100)

    def tekst(self) -> str:
        t = f"{self.nazwa}: {liczba(self.ilosc)} × {zl(self.cena)}"
        if self.rabat:
            t += f", rabat {_procent(self.rabat)}"
        t += f" = {zl(self.wartosc)}"
        return t + (f" (VAT {self.vat})" if self.vat else "")


@dataclass(frozen=True)
class Vat:
    """Podatek od wszystkich pozycji z jedną stawką."""

    stawka: Stawka
    netto: Decimal  # po rabacie
    kwota: Decimal

    def etykieta(self, *, od: bool) -> str:
        """„VAT 23%”, a gdy stawek jest kilka, także od jakiej kwoty."""
        nazwa = BEZ_PODATKU.get(self.stawka.bez_podatku.rstrip("."), f"VAT {self.stawka}")
        return f"{nazwa} od {zl(self.netto)}" if od else nazwa


@dataclass(frozen=True)
class Sumy:
    netto: Decimal
    rabat_procent: Decimal
    rabat: Decimal
    po_rabacie: Decimal
    stawki: tuple[Vat, ...]

    @property
    def vat(self) -> Decimal:
        return sum((v.kwota for v in self.stawki), Decimal(0))

    @property
    def brutto(self) -> Decimal:
        return self.po_rabacie + self.vat

    def podatki(self) -> list[tuple[str, Decimal]]:
        """Wiersze podsumowania z VAT: po jednym na stawkę, a przy kilku stawkach także ich suma."""
        kilka = len(self.stawki) > 1
        wiersze = [(v.etykieta(od=kilka), v.kwota) for v in self.stawki]
        return [*wiersze, ("Razem VAT", self.vat)] if kilka else wiersze

    def tekst(self) -> str:
        t = f"razem netto {zl(self.netto)}"
        if self.rabat:
            t += f"; rabat {_procent(self.rabat_procent)} {zl(self.rabat)}; po rabacie {zl(self.po_rabacie)}"
        return (
            t
            + "".join(f"; {e} {'= ' * (' od ' in e)}{zl(k)}" for e, k in self.podatki())
            + f"; brutto {zl(self.brutto)}"
        )


def pozycje(lista_: object) -> list[Pozycja]:
    if not isinstance(lista_, list) or not lista_:
        raise BladPamieci("pozycje: lista co najmniej jednej pozycji {nazwa, ilosc, jednostka, cena_netto}")
    wynik = []
    for i, p in enumerate(lista_, 1):
        if not isinstance(p, dict) or not str(p.get("nazwa") or "").strip():
            raise BladPamieci(f"pozycja {i}: obiekt z polem nazwa")
        ilosc = kwota(p.get("ilosc", 1))
        cena = kwota(p.get("cena_netto"))
        if ilosc <= 0 or cena < 0:
            raise BladPamieci(f"pozycja {i}: ilość większa od zera, cena nie mniejsza od zera")
        try:
            vat = stawka(p["vat"]) if str(p.get("vat") if p.get("vat") is not None else "").strip() else None
            rabat = _rabat(p.get("rabat_procent"))
        except BladPamieci as e:
            raise BladPamieci(f"pozycja {i}: {e}") from None
        jednostka = str(p.get("jednostka") or "szt.")[:20]
        wynik.append(Pozycja(str(p["nazwa"]).strip()[:200], ilosc, jednostka, cena, vat, rabat))
    return wynik


def policz(poz: list[Pozycja], rabat_procent: object = 0, vat_procent: object = 23) -> Sumy:
    """Sumy oferty. VAT liczy się od sumy pozycji z tą samą stawką (jak na fakturze), po rabacie."""
    r, domyslna = _rabat(rabat_procent), stawka(vat_procent)
    netto: dict[Stawka, Decimal] = {}
    for p in poz:
        v = p.vat or domyslna
        netto[v] = netto.get(v, Decimal(0)) + p.wartosc
    rabaty = {v: grosze(n * r / 100) for v, n in netto.items()}
    stawki = tuple(
        Vat(v, netto[v] - rabaty[v], grosze((netto[v] - rabaty[v]) * v.procent / 100))
        for v in sorted(netto, key=lambda v: (v.bez_podatku, -v.procent))
    )
    razem, rabat = sum(netto.values(), Decimal(0)), sum(rabaty.values(), Decimal(0))
    return Sumy(razem, r, rabat, razem - rabat, stawki)


def _ilosc(x: Decimal) -> str:
    return f"{x.normalize():f}".replace(".", ",")


def pdf_oferta(
    sciezka: Path,
    *,
    sprzedawca: str,
    klient: str,
    poz: list[Pozycja],
    sumy: Sumy,
    numer: str = "",
    data_: date | None = None,
    warunki: str = "",
    tytul: str = "Oferta",
    logo: Path | None = None,
    domyslny_vat: Stawka | None = None,
) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    s = _style()
    d = data_ or date.today()
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(sciezka),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"{tytul} {numer}".strip(),
        author=(sprzedawca.strip().splitlines() or [""])[0],
    )
    naglowek = Table(
        [
            [
                Paragraph(_linie(sprzedawca), s["tekst"]),
                Paragraph(f"Data: {d:%d.%m.%Y}" + (f"<br/>Nr: {_esc(numer)}" if numer else ""), s["prawy"]),
            ]
        ],
        colWidths=[110 * mm, 64 * mm],
    )
    naglowek.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    # Kolumna ze stawką VAT jest tylko wtedy, gdy stawek jest kilka: przy jednej wystarczy podsumowanie.
    kilka = len(sumy.stawki) > 1
    szerokosci = [10, 62, 22, 14, 32, 34] if kilka else [10, 76, 22, 32, 34]
    tabela = [["Lp.", "Pozycja", "Ilość", *(["VAT"] if kilka else []), "Cena netto", "Wartość netto"]]
    for i, p in enumerate(poz, 1):
        rabat = f'<br/><font size="8.5">rabat {_procent(p.rabat)}</font>' if p.rabat else ""
        tabela.append(
            [
                str(i),
                Paragraph(_esc(p.nazwa) + rabat, s["tekst"]),
                f"{_ilosc(p.ilosc)} {p.jednostka}",
                *([str(p.vat or domyslny_vat)] if kilka else []),
                zl(p.cena),
                zl(p.wartosc),
            ]
        )
    podsum = [("Razem netto", sumy.netto)]
    if sumy.rabat:
        podsum += [(f"Rabat {_procent(sumy.rabat_procent)}", -sumy.rabat), ("Netto po rabacie", sumy.po_rabacie)]
    podsum += [*sumy.podatki(), ("Do zapłaty brutto", sumy.brutto)]
    start = len(tabela)
    for etyk, w in podsum:
        tabela.append([*[""] * (len(szerokosci) - 2), etyk, zl(w)])
    t = Table(tabela, colWidths=[x * mm for x in szerokosci], repeatRows=1)
    t.setStyle(
        TableStyle(
            [
                ("FONT", (0, 0), (-1, -1), "Kamil", 9.5),
                ("FONT", (0, 0), (-1, 0), "Kamil-B", 9.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF1F5")),
                ("GRID", (0, 0), (-1, start - 1), 0.4, colors.HexColor("#B8C0CC")),
                ("ALIGN", (2, 1), (-1, -1), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("FONT", (-2, -1), (-1, -1), "Kamil-B", 10.5),
                ("LINEABOVE", (-3, start), (-1, start), 0.6, colors.black),
                ("LINEABOVE", (-3, -1), (-1, -1), 0.6, colors.black),
            ]
        )
    )
    tresc: list = []
    if logo is not None:
        if logo.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            raise BladPamieci("logo: plik PNG albo JPG")
        from reportlab.lib.utils import ImageReader

        szer, wys = ImageReader(str(logo)).getSize()
        skala = min(45 * mm / szer, 18 * mm / wys)
        obraz = Image(str(logo), width=szer * skala, height=wys * skala)
        obraz.hAlign = "LEFT"
        tresc += [obraz, Spacer(1, 4 * mm)]
    tresc += [
        naglowek,
        Spacer(1, 8 * mm),
        Paragraph(_esc(tytul), s["tytul"]),
        Paragraph("<b>Dla:</b><br/>" + _linie(klient), s["tekst"]),
        Spacer(1, 5 * mm),
        t,
    ]
    if warunki.strip():
        tresc += [Spacer(1, 6 * mm), Paragraph("Warunki", s["h2"]), Paragraph(_linie(warunki), s["tekst"])]
    doc.build(tresc)


def pdf_dokument(sciezka: Path, tytul: str, tresc: str, obraz: Callable[[str], Path] | None = None) -> str:
    from openkamil import dokument

    return dokument.pdf(sciezka, tytul, tresc, obraz)


def docx_dokument(sciezka: Path, tytul: str, tresc: str, obraz: Callable[[str], Path] | None = None) -> str:
    from openkamil import dokument

    return dokument.docx(sciezka, tytul, tresc, obraz)
