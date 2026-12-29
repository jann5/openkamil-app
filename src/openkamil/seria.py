"""Seria dokumentów: jeden wzór i lista, z której każdy wiersz daje osobny plik (umowy, certyfikaty, pisma, rozliczenia).

Wzór wypełniają te same zmiany co w plik_zmien. W ich wartościach {Nazwa kolumny} to dane z wiersza, więc dane idą z
listy prosto do pliku i model ich nie przepisuje. Pola, które we wzorze nazywają się tak jak kolumny ({{Imię}}, «Imię»,
pole formularza PDF, pole korespondencji seryjnej Worda), wypełniają się same.
"""

from __future__ import annotations

import csv
import io
import os
import re
import shutil
import tempfile
import unicodedata
import zipfile
from collections import Counter
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any

from openkamil import arkusz_wyniki, nazwy_plikow, rodzaje_plikow, zmiany_arkusza, zmiany_dokumentu, zmiany_pdf
from openkamil import pliki as pl
from openkamil.jezyk_okna import dwa, polacz
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import Paczka, skrot

MAX_DOKUMENTOW = 300
MAX_LUZEM = 10  # tyle plików idzie do rozmowy osobno; więcej: jedna paczka ZIP
MAX_NAGLOWEK = 30  # nagłówek listy bywa pod tytułem i datą, ale nie niżej
W = zmiany_dokumentu.W
POLE = re.compile(r"\{([^{}\n]{1,80})\}")
_LP = "lp"


def klucz(nazwa: object) -> str:
    """Nazwa kolumny do porównań: „Imię_i_nazwisko”, „imię i nazwisko ” i „IMIE I NAZWISKO” to ta sama."""
    t = unicodedata.normalize("NFKD", str(nazwa).casefold().replace("ł", "l"))
    t = "".join(z for z in t if not unicodedata.combining(z))
    return re.sub(r"[\s_:*]+", " ", t).strip()


# --- wartość tak, jak widać ją w arkuszu ---------------------------------------------------------------------------------


def _liczba(v: float | int | Decimal, format_: str) -> str:
    wzor = re.sub(r'\[[^\]]*\]|\\.|_.|\*.|"[^"]*"', "", format_ or "").partition(";")[0]
    ulamek = re.search(r"\.([0#?]+)", wzor)
    procent = "%" in wzor
    d = Decimal(str(v)) * (100 if procent else 1)
    if not re.search(r"[0#]", wzor) or "E" in wzor.upper().replace("GENERAL", ""):
        t = f"{d.normalize():f}" if isinstance(v, int) else f"{Decimal(f'{v:.10g}'):f}"
        return t.replace(".", ",")
    if re.fullmatch(r"0{2,}", wzor):  # kod z zerami na początku, np. 00123
        return f"{int(d):0{len(wzor)}d}"
    miejsc = len(ulamek[1]) if ulamek else 0
    d = d.quantize(Decimal(1).scaleb(-miejsc), rounding="ROUND_HALF_UP")
    t = f"{d:,.{miejsc}f}" if "#,##" in wzor or "# ##" in wzor else f"{d:.{miejsc}f}"
    t = t.replace(",", "\u00a0").replace(".", ",")
    if ulamek and (zbedne := len(ulamek[1]) - len(ulamek[1].rstrip("#"))):
        while zbedne and t.endswith("0"):
            t, zbedne = t[:-1], zbedne - 1
        t = t.rstrip(",")
    if procent:
        return t + "%"
    waluta = re.search(r"zł|€|\$(?=[^\]]*(?:$|\s))|EUR|USD|PLN|£", (format_ or "").partition(";")[0])
    return f"{t}\u00a0{waluta.group()}" if waluta else t


def tekst(v: object, format_: str = "") -> str:
    match v:
        case None:
            return ""
        case bool():
            return "tak" if v else "nie"
        case datetime():
            return f"{v:%d.%m.%Y}" if v.time() == time() else f"{v:%d.%m.%Y %H:%M}"
        case date():
            return f"{v:%d.%m.%Y}"
        case time():
            return f"{v:%H:%M}"
        case int() | float() | Decimal():
            return _liczba(v, format_)
    return str(v).strip()


# --- lista --------------------------------------------------------------------------------------------------------------


@dataclass
class Wiersz:
    nr: int  # numer w arkuszu; w danych wpisanych przez Kamila kolejny
    teksty: dict[str, str]
    surowe: dict[str, Any]


@dataclass
class Lista:
    kolumny: list[str]
    wiersze: list[Wiersz]
    skad: str
    uwagi: list[str] = field(default_factory=list)
    arkusz: str = ""
    miejsca: dict[str, int] = field(default_factory=dict)  # klucz kolumny -> jej numer w arkuszu
    naglowek: int = 0  # numer wiersza z nazwami kolumn
    ukryte: int = 0  # ile wierszy arkusza jest ukrytych, także gdy są na liście
    plik: Path | None = None


Komorka = tuple[Any, str]  # wartość i format liczby z arkusza
Surowa = tuple[str, list[tuple[int, list[Komorka]]], int]  # arkusz, wiersze (numer, komórki), ile ukrytych pominięto


def _z_excela(plik: Path, z_ukrytymi: bool = False) -> list[Surowa]:
    from openpyxl import load_workbook

    zrodlo = plik
    with tempfile.TemporaryDirectory(prefix="lista-") as t:
        if pl._ma_formuly(plik):  # lista z programu bywa bez wyników formuł; plik człowieka zostaje, jaki był
            zrodlo = Path(t) / "lista.xlsx"
            shutil.copyfile(plik, zrodlo)
            arkusz_wyniki.przelicz(zrodlo)
        try:
            with zrodlo.open("rb") as f:
                wb = load_workbook(f, data_only=True)
        except (zipfile.BadZipFile, KeyError, ValueError) as e:
            raise BladPamieci(f"{plik.name}: tej listy nie da się otworzyć (uszkodzona albo z hasłem)") from e
        wynik = []
        for ark in wb.worksheets:
            wiersze, ukryte = [], 0
            for nr, w in enumerate(ark.iter_rows(), 1):
                if not any(k.value is not None for k in w):
                    continue
                if ark.row_dimensions[nr].hidden:
                    ukryte += 1
                    if not z_ukrytymi:
                        continue
                wiersze.append((nr, [(k.value, k.number_format or "") for k in w]))
            wynik.append((ark.title, wiersze, ukryte))
        wb.close()
        return wynik


def _z_tekstu(nazwa: str, wiersze: list[list[str]]) -> Surowa:
    return nazwa, [(i, [(x, "") for x in w]) for i, w in enumerate(wiersze, 1) if any(x.strip() for x in w)], 0


def _surowe(plik: Path, z_ukrytymi: bool = False, uwagi: dict[str, list[str]] | None = None) -> list[Surowa]:
    """Arkusze pliku. Do `uwagi` trafia to, co trzeba wiedzieć o tabeli z PDF-a albo Worda, pod jej nazwą."""
    roz = rodzaje_plikow.rodzaj(plik)
    if plik.stat().st_size > pl.MAX_ROZMIAR_WEJSCIA:
        raise BladPamieci(f"lista „{plik.name}” ma ponad 20 MB; zrób z niej mniejszy arkusz programem (kod_uruchom)")
    if roz in (".xlsx", ".xlsm"):
        return _z_excela(plik, z_ukrytymi)
    if roz == ".xls":
        return [_z_tekstu(n, w) for n, w in rodzaje_plikow.arkusze_xls(plik)]
    if roz == ".csv":
        t = rodzaje_plikow.dekoduj(plik.read_bytes()).removeprefix("\ufeff")
        try:
            dialekt: Any = csv.Sniffer().sniff(t[:4096], delimiters=",;\t")
        except csv.Error:
            dialekt = csv.excel
        return [_z_tekstu("", list(csv.reader(io.StringIO(t), dialekt)))]
    from openkamil import tabele_pliku  # on sam korzysta z list

    if roz in tabele_pliku.CZYTANE:
        o = tabele_pliku.czytaj(plik)
        nazwy = tabele_pliku.nazwy(o.tabele)
        if uwagi is not None:
            uwagi |= {n: tabele_pliku.uwagi(t, o) for n, t in zip(nazwy, o.tabele, strict=True)}
        return [_z_tekstu(n, [t.kolumny, *t.wiersze]) for n, t in zip(nazwy, o.tabele, strict=True)]
    raise BladPamieci(
        f"listę czytam z Excela, CSV albo tabeli w PDF, Wordzie i na zdjęciu, a „{plik.name}” nie jest takim plikiem; przeczytaj go "
        "(plik_czytaj) i podaj wiersze w polu dane"
    )


def _nazwy(w: list[Komorka]) -> list[str]:
    return [re.sub(r"\s+", " ", tekst(v)).strip() for v, _ in w]


def wczytaj(plik: Path, arkusz: str, potrzebne: set[str], *, z_ukrytymi: bool = False) -> Lista:
    """Lista z pliku. Nagłówek to wiersz, w którym jest najwięcej potrzebnych nazw: nad nim bywa tytuł i data."""
    dopiski: dict[str, list[str]] = {}
    arkusze = _surowe(plik, z_ukrytymi, dopiski)
    if arkusz.strip():
        wybrane = [a for a in arkusze if a[0].casefold() == arkusz.strip().casefold()]
        if not wybrane:
            raise BladPamieci(f"na liście nie ma arkusza „{arkusz}”; są: {', '.join(a[0] for a in arkusze)}")
        arkusze = wybrane

    def ocena(k: tuple[int, int]) -> tuple[int, int, int, int]:
        nazwy = [n for n in _nazwy(arkusze[k[0]][1][k[1]][1]) if n]
        slowa = sum(not re.fullmatch(r"[\d\s.,:%-]+", n) for n in nazwy)
        return len({klucz(n) for n in nazwy} & potrzebne), min(slowa, 3), -k[0], -k[1]

    kandydaci = [(a, w) for a, (_, wiersze, _) in enumerate(arkusze) for w in range(min(len(wiersze), MAX_NAGLOWEK))]
    if not kandydaci:
        raise BladPamieci(f"lista „{plik.name}” jest pusta")
    a, w = max(kandydaci, key=ocena)
    nazwa, wiersze, ukryte = arkusze[a]
    lista = _zloz(_nazwy(wiersze[w][1]), wiersze[w + 1 :], f"„{plik.name}”" + (f", arkusz „{nazwa}”" if nazwa else ""))
    lista.arkusz, lista.naglowek, lista.ukryte, lista.plik = nazwa, wiersze[w][0], ukryte, plik
    lista.uwagi += dopiski.get(nazwa, [])
    if ukryte and not z_ukrytymi:
        lista.uwagi.append(dwa("Na liście jest {} ukrytych wierszy (filtr albo ukrycie), pomijam je.", ukryte))
    return lista


def z_danych(dane: dict) -> Lista:
    kolumny, wiersze = dane.get("kolumny"), dane.get("wiersze")
    if not isinstance(kolumny, list) or not isinstance(wiersze, list) or not all(isinstance(w, list) for w in wiersze):
        raise BladPamieci('dane: {"kolumny": ["Imię", "Kwota"], "wiersze": [["Ewa", "100"]]}')
    for i, w in enumerate(wiersze, 1):
        if len(w) > len(kolumny):
            raise BladPamieci(f"dane: wiersz {i} ma {len(w)} wartości, a kolumn jest {len(kolumny)}")
    return _zloz(
        [str(k).strip() for k in kolumny], [(i, [(v, "") for v in w]) for i, w in enumerate(wiersze, 1)], "dane"
    )


def _zloz(kolumny: list[str], wiersze: list[tuple[int, list[Komorka]]], skad: str) -> Lista:
    ile = Counter(klucz(k) for k in kolumny if k)
    lista = Lista([k for k in kolumny if k], [], skad)
    lista.miejsca = {klucz(k): i for i, k in enumerate(kolumny, 1) if k and ile[klucz(k)] == 1}
    for nr, w in wiersze:
        pola = {klucz(k): x for k, x in zip(kolumny, w, strict=False) if k and ile[klucz(k)] == 1}
        teksty = {k: tekst(v, f) for k, (v, f) in pola.items()}
        if any(teksty.values()):
            lista.wiersze.append(Wiersz(nr, teksty, {k: v for k, (v, _) in pola.items()}))
    if podwojne := [k for k in lista.kolumny if ile[klucz(k)] > 1]:
        lista.uwagi.append(
            dwa("Kolumny o tej samej nazwie pomijam, bo nie wiadomo, która jest właściwa: {}.", ", ".join(podwojne))
        )
    return lista


def z_reszta(teksty: list[str], sep: str = ", ", ile: int = 12) -> str:
    """Pierwsze pozycje i liczba pozostałych, w obu językach."""
    t = polacz(*teksty[:ile], sep=sep)
    return polacz(t, dwa(" i jeszcze {}", len(teksty) - ile)) if len(teksty) > ile else t


def _zgubione_cyfry(lista: Lista, uzyte: set[str]) -> list[str]:
    """Numery zapisane w Excelu jako liczby: PESEL bez zera na początku, konto z zerami na końcu."""
    uwagi = []
    for k in lista.kolumny:
        if klucz(k) not in uzyte:
            continue
        liczby = [(w.nr, w.surowe.get(klucz(k)), w.teksty.get(klucz(k), "")) for w in lista.wiersze]
        cale = [
            (nr, t)
            for nr, v, t in liczby
            if isinstance(v, int | float) and not isinstance(v, bool) and re.fullmatch(r"\d{8,}", t)
        ]
        if not cale:
            continue
        dlugosc = max(len(t) for _, _, t in liczby if t.isdigit())
        krotsze = [nr for nr, t in cale if len(t) == dlugosc - 1]
        if 0 < len(krotsze) < len(liczby) and dlugosc <= 15:
            uwagi.append(
                dwa(
                    "„{}”: w wierszach {} brakuje jednej cyfry, Excel mógł zgubić zero na początku. Sprawdź i popraw "
                    "listę.",
                    k,
                    _numery(krotsze),
                )
            )
        if dlugie := [nr for nr, t in cale if len(t) > 15]:
            uwagi.append(
                dwa(
                    "„{}”: w wierszach {} Excel zapisał długi numer jako liczbę i zgubił końcowe cyfry. Poproś o listę z "
                    "tą kolumną zapisaną jako tekst.",
                    k,
                    _numery(dlugie),
                )
            )
    return uwagi


def _numery(n: list[int]) -> str:
    return ", ".join(map(str, n[:10])) + (f" i jeszcze {len(n) - 10}" if len(n) > 10 else "")


def _wybrane(opis: str, lista: Lista) -> list[Wiersz]:
    if not opis.strip():
        return lista.wiersze
    chciane: list[int] = []
    for cz in re.split(r"[,;]\s*|\s+", opis.strip()):
        m = re.fullmatch(r"(\d+)(?:[:-](\d+))?", cz)
        if not m or int(m[2] or m[1]) - int(m[1]) > 100_000:
            raise BladPamieci("wiersze: numery wierszy listy z plik_czytaj, np. 2:15 albo 3, 7, 12")
        chciane += range(int(m[1]), int(m[2] or m[1]) + 1)
    numery = set(chciane)
    wynik = [w for w in lista.wiersze if w.nr in numery]
    if not wynik:
        sa = f"{lista.wiersze[0].nr}:{lista.wiersze[-1].nr}" if lista.wiersze else "brak"
        raise BladPamieci(f"na liście nie ma danych w wierszach {opis}; dane są w wierszach {sa}")
    return wynik


# --- wzór ---------------------------------------------------------------------------------------------------------------

_ZNACZNIK = re.compile(
    r"\{\{\s*([^{}\n]{1,60}?)\s*\}\}|<<\s*([^<>\n]{1,60}?)\s*>>|«\s*([^«»\n]{1,60}?)\s*»|\[\s*([^\[\]\n]{1,60}?)\s*\]"
    r"|\{\s*([^{}\n]{1,60}?)\s*\}|%([^%\s][^%\n]{0,58}?)%|#([^\W\d][^#\n]{0,58}?)#|<\s*([^\W\d][^<>\n]{0,58}?)\s*>"
)


def _znaczniki(teksty: list[str]) -> dict[str, str]:
    """Miejsca we wzorze, które mają nazwę: znacznik -> nazwa."""
    return {m.group(): next(g for g in m.groups() if g) for t in teksty for m in _ZNACZNIK.finditer(t)}


@dataclass
class Wzor:
    plik: Path
    rodzaj: str
    miejsca: dict[str, str] = field(default_factory=dict)  # znacznik albo pole PDF -> nazwa
    komorki: dict[str, str] = field(default_factory=dict)  # Excel: „Arkusz!B2” -> nazwa, gdy znacznik to cała komórka


def _otworz_wzor(plik: Path, roz: str, robocze: Path) -> Wzor:
    w = Wzor(plik, roz)
    if roz == ".pdf":
        from pypdf import PdfReader

        try:
            r = PdfReader(plik)
            if not r.is_encrypted:
                w.miejsca = {p.nazwa: p.nazwa.rpartition(".")[2] for p in zmiany_pdf._pola(r)}
        except Exception:  # czytelny powód da samo wypełnianie
            return w
        return w
    if roz.startswith(".xls"):
        from openpyxl import load_workbook

        with plik.open("rb") as f:
            wb = load_workbook(f)
            for ark in wb.worksheets:
                for k in (k for wiersz in ark.iter_rows() for k in wiersz):
                    if not isinstance(k.value, str) or k.value.startswith("="):
                        continue
                    if (m := _ZNACZNIK.fullmatch(k.value.strip())) is not None:
                        adres = "'" + ark.title.replace("'", "''") + "'!" + k.coordinate
                        w.komorki[adres] = next(g for g in m.groups() if g)
                    else:
                        w.miejsca |= _znaczniki([k.value])
            wb.close()
        return w
    try:
        with Paczka(plik) as paczka:
            d = zmiany_dokumentu._otworz(paczka)
            if _bez_korespondencji(paczka, d.czesci):
                w.plik = robocze / f"wzor{plik.suffix}"
                paczka.zapisz(w.plik)
            w.miejsca = _znaczniki(d.teksty())
    except zipfile.BadZipFile as e:
        raise BladPamieci(f"wzór „{plik.name}” nie daje się otworzyć (uszkodzony albo z hasłem)") from e
    return w


_MERGE = re.compile(r'^\s*MERGEFIELD\s+(?:"([^"]+)"|(\S+))', re.IGNORECASE)


def _bez_korespondencji(paczka: Paczka, czesci: list[str]) -> bool:
    """Wzór korespondencji seryjnej Worda: pola na zwykłe «Nazwa» i bez podłączonej listy. Inaczej każdy gotowy plik
    pytałby przy otwarciu o bazę z czyjegoś dysku, a wpisane dane znikałyby po odświeżeniu pól."""
    zmiana = False
    for n in czesci:
        korzen = paczka.xml(n, zmiana=False)
        for el in list(korzen.iter(f"{{{W}}}fldSimple")):
            if m := _MERGE.match(el.get(f"{{{W}}}instr") or ""):
                kawalki = list(el.iter(f"{{{W}}}r"))
                nowy = _kawalek(kawalki[0] if kawalki else None, m[1] or m[2])
                el.getparent().replace(el, nowy)
                paczka.zmien(n)
                zmiana = True
        for akapit in korzen.iter(f"{{{W}}}p"):
            while (pole := _pole_seryjne(akapit)) is not None:
                kawalki, nazwa, wzorzec = pole
                kawalki[0].addprevious(_kawalek(wzorzec, nazwa))
                for r in kawalki:
                    r.getparent().remove(r)
                paczka.zmien(n)
                zmiana = True
    ust = "word/settings.xml"
    if ust in paczka.nazwy:
        korzen = paczka.xml(ust, zmiana=False)
        if (el := korzen.find(f"{{{W}}}mailMerge")) is not None:
            korzen.remove(el)
            paczka.zmien(ust)
            zmiana = True
            rels = "word/_rels/settings.xml.rels"
            if rels in paczka.nazwy:
                for r in list(paczka.xml(rels)):
                    if "mailMerge" in (r.get("Type") or ""):
                        r.getparent().remove(r)
    return zmiana


def _kawalek(wzorzec: Any, nazwa: str) -> Any:
    from lxml import etree

    r = etree.Element(f"{{{W}}}r")
    if wzorzec is not None and (wyglad := wzorzec.find(f"{{{W}}}rPr")) is not None:
        r.append(deepcopy(wyglad))
    etree.SubElement(r, f"{{{W}}}t").text = f"«{nazwa}»"
    return r


def _pole_seryjne(akapit: Any) -> tuple[list[Any], str, Any] | None:
    """Kawałki pierwszego pola MERGEFIELD w akapicie, nazwa kolumny i kawałek, z którego bierzemy wygląd. Pole w innym
    polu (np. „jeżeli kobieta, to Pani”) zostaje: tam liczy je Word."""
    glebokosc, kawalki, instr, wynik, po = 0, [], "", None, False
    for r in akapit.iter(f"{{{W}}}r"):
        zaczelo = False
        for x in r:
            n = zmiany_dokumentu._nazwa(x)
            typ = x.get(f"{{{W}}}fldCharType") if n == "fldChar" else ""
            if typ == "begin":
                glebokosc += 1
                if glebokosc == 1:
                    kawalki, instr, wynik, po, zaczelo = [], "", None, False, True
            elif typ == "separate" and glebokosc == 1:
                po = True
            elif typ == "end" and glebokosc:
                glebokosc -= 1
                if glebokosc == 0:
                    kawalki.append(r)
                    if (m := _MERGE.match(instr)) and _same_pola(kawalki):
                        return kawalki, m[1] or m[2], wynik if wynik is not None else kawalki[0]
                    kawalki = []
            elif n == "instrText" and glebokosc:
                instr += (x.text or "") if glebokosc == 1 else " \x00"
            elif n == "t" and po and glebokosc == 1 and wynik is None:
                wynik = r
        if glebokosc and (not kawalki or kawalki[-1] is not r or zaczelo) and r not in kawalki:
            kawalki.append(r)
    return None


def _same_pola(kawalki: list[Any]) -> bool:
    """Czy w kawałkach pola nie ma zwykłego tekstu sprzed niego albo zza niego (zdarza się, gdy pole stoi w środku
    kawałka); wtedy pole zostaje i wypełni je podmiana tekstu."""
    pierwszy = [zmiany_dokumentu._nazwa(x) for x in kawalki[0] if zmiany_dokumentu._nazwa(x) != "rPr"]
    ostatni = [zmiany_dokumentu._nazwa(x) for x in kawalki[-1] if zmiany_dokumentu._nazwa(x) != "rPr"]
    return pierwszy[:1] == ["fldChar"] and ostatni[-1:] == ["fldChar"]


# --- wypełnianie --------------------------------------------------------------------------------------------------------


class _Dane:
    def __init__(self, lista: Lista, lp_od: str):
        self.kolumny = {klucz(k): k for k in lista.kolumny}
        self.uzyte: set[str] = set()
        if not re.fullmatch(r"\d{1,9}", lp_od):
            raise BladPamieci("lp_od: numer pierwszego pliku, np. 1, 15 albo 001")
        self._od, self._szer = int(lp_od), len(lp_od)

    def nazwa(self, n: str) -> str:
        k = klucz(n)
        if k in self.kolumny:
            self.uzyte.add(k)
        elif k != _LP:
            raise BladPamieci(f"na liście nie ma kolumny „{n}”; są: {', '.join(self.kolumny.values())} oraz lp (numer)")
        return k

    def wartosc(self, n: str, w: Wiersz, i: int) -> str:
        k = self.nazwa(n)
        return w.teksty.get(k, "") if k in self.kolumny else f"{self._od + i:0{self._szer}d}"

    def wstaw(self, v: Any, w: Wiersz, i: int, surowo: bool) -> Any:
        """Wartość zmiany z danymi z wiersza. Excel dostaje liczbę i datę, nie ich napis, żeby formuły dalej liczyły."""
        if isinstance(v, list):
            return [self.wstaw(x, w, i, surowo) for x in v]
        if not isinstance(v, str):
            return v
        if surowo and (m := POLE.fullmatch(v.strip())) and (k := self.nazwa(m[1])) in self.kolumny:
            s = w.surowe.get(k)
            if isinstance(s, datetime):
                return str(s.date()) if s.time() == time() else f"{s:%Y-%m-%d %H:%M}"
            if isinstance(s, date):
                return str(s)
            return s if isinstance(s, int | float) and not isinstance(s, bool) else w.teksty.get(k, "")
        return POLE.sub(lambda m: self.wartosc(m[1], w, i), v)


_Z_DANYCH = ("zamien", "wartosc", "wstaw", "wiersze")
_NIEDOZWOLONE = re.compile(r"[^\wąćęłńóśźżĄĆĘŁŃÓŚŹŻ .,()-]+")


def _nazwa_pliku(t: str) -> str:
    t = unicodedata.normalize("NFC", t)
    t = re.sub(r"\s+", " ", _NIEDOZWOLONE.sub("-", t)).strip(" .-,")
    return re.sub(r"\.{2,}", ".", t)[:90].rstrip(" .-,")


@dataclass
class Wynik:
    pliki: list[Path] = field(default_factory=list)
    zmiany: list[str] = field(default_factory=list)  # co wpisano w każdym pliku, na przykładzie pierwszego
    uwagi: list[str] = field(default_factory=list)
    pokaz: Path | None = None  # plik z najdłuższymi danymi: tam najłatwiej coś się nie zmieści
    strona: int = 1
    skad: str = ""


def zrob(
    wzor: Path,
    lista_z: Callable[[set[str]], Lista],
    zmiany: list[dict],
    nazwy: str,
    folder: Path,
    *,
    wiersze: str = "",
    lp_od: str = "1",
    puste: list[str] | None = None,
) -> Wynik:
    roz = rodzaje_plikow.rodzaj(wzor)
    with tempfile.TemporaryDirectory(prefix="seria-", dir=folder) as t:
        robocze = Path(t)
        w = _otworz_wzor(wzor, roz, robocze)
        w_zmianach = {klucz(m) for z in zmiany for k in _Z_DANYCH for m in POLE.findall(str(z.get(k) or ""))} | {
            klucz(m) for m in POLE.findall(nazwy)
        }
        potrzebne = w_zmianach | {klucz(n) for n in [*w.miejsca.values(), *w.komorki.values()]}
        lista = lista_z(potrzebne - {_LP})
        dane = _Dane(lista, lp_od)
        zmiany = [*zmiany, *_same(w, dane, zmiany)]
        if not zmiany:
            raise BladPamieci(
                "nie wiem, gdzie wpisać dane: we wzorze nie ma miejsc nazwanych jak kolumny listy "
                f"({', '.join(lista.kolumny)}). Przeczytaj wzór (plik_czytaj) i podaj zmiany, np. "
                '{"znajdz": "......", "zamien": "{' + (lista.kolumny or ["Imię"])[0] + '}"}'
            )
        for z in zmiany:  # literówka w nazwie kolumny wychodzi od razu, nie przy setnym pliku
            for k in _Z_DANYCH:
                for m in POLE.findall(str(z.get(k) or "")):
                    dane.nazwa(m)
        for m in POLE.findall(nazwy):
            dane.nazwa(m)
        if not dane.uzyte:
            raise BladPamieci(
                "żadna zmiana nie bierze danych z listy, więc wszystkie pliki byłyby takie same; w zamien, wartosc albo "
                f"wstaw podaj {{Nazwa kolumny}}, np. {{{(lista.kolumny or ['Imię'])[0]}}}"
            )
        wybrane = _wybrane(wiersze, lista)
        moga = {klucz(x) for x in puste or []}
        wynik = Wynik(skad=lista.skad, uwagi=lista.uwagi)
        pelne = _pelne(wybrane, dane, moga, wynik)
        if not pelne:
            raise BladPamieci(
                f"na liście ({lista.skad}) nie ma wiersza z kompletem danych: "
                f"{', '.join(dane.kolumny[k] for k in dane.uzyte)}. {' '.join(wynik.uwagi)}"
            )
        if len(pelne) > MAX_DOKUMENTOW:
            polowa = pelne[MAX_DOKUMENTOW - 1].nr
            raise BladPamieci(
                f"to {len(pelne)} plików, a naraz robię najwyżej {MAX_DOKUMENTOW}; zrób je częściami, najpierw wiersze "
                f"{pelne[0].nr}:{polowa}, potem od {polowa + 1}"
            )
        wynik.uwagi += _zgubione_cyfry(Lista(lista.kolumny, pelne, ""), dane.uzyte)
        _wypelnij(w, wzor, pelne, dane, zmiany, nazwy, folder, robocze, wynik)
    return wynik


def _same(w: Wzor, dane: _Dane, zmiany: list[dict]) -> list[dict]:
    """Zmiany, których nikt nie musi podawać: miejsce we wzorze nazywa się tak jak kolumna."""
    podane = " ".join(str(z.get("znajdz") or "") for z in zmiany)
    pola = {klucz(str(z.get("pole") or "").rpartition(".")[2]) for z in zmiany}
    adresy = {str(z.get("komorki") or "").replace("'", "").replace("$", "").upper().rpartition("!")[2] for z in zmiany}
    znane = {*dane.kolumny, _LP}
    wynik: list[dict] = []
    for miejsce, nazwa in w.miejsca.items():
        if klucz(nazwa) not in znane:
            continue
        if w.rodzaj == ".pdf":
            if klucz(nazwa) not in pola:
                wynik.append({"pole": miejsce, "wartosc": f"{{{nazwa}}}"})
        elif miejsce not in podane:
            wynik.append({"znajdz": miejsce, "zamien": f"{{{nazwa}}}"})
    for adres, nazwa in w.komorki.items():
        if klucz(nazwa) in znane and adres.rpartition("!")[2] not in adresy and nazwa not in podane:
            wynik.append({"komorki": adres, "wartosc": f"{{{nazwa}}}"})
    return wynik


def _pelne(wybrane: list[Wiersz], dane: _Dane, moga: set[str], wynik: Wynik, bez: str = "Bez pliku") -> list[Wiersz]:
    """Wiersze z kompletem danych. Dokument z pustym miejscem zamiast nazwiska jest gorszy niż jego brak."""
    pelne, braki, sumy = [], [], []
    for w in wybrane:
        brak = [dane.kolumny[k] for k in dane.kolumny if k in dane.uzyte and k not in moga and not w.teksty.get(k)]
        if not brak:
            pelne.append(w)
        elif any(re.match(r"(razem|suma|ogolem|lacznie|total)\b", klucz(t)) for t in w.teksty.values()):
            sumy.append(w.nr)
        else:
            braki.append(dwa("wiersz {} (brak: {})", w.nr, ", ".join(brak)))
    if sumy:
        wynik.uwagi.append(dwa("Wiersz z sumą ({}) pominięty.", _numery(sumy)))
    if braki:
        wynik.uwagi.append(
            polacz(
                dwa(bez + ", bo na liście brakuje danych: {}", z_reszta(braki, "; ")),
                ". Powiedz to człowiekowi; gdy to pole może być puste, podaj je w moze_byc_puste.",
            )
        )
    return pelne


def _wypelnij(
    w: Wzor,
    wzor: Path,
    pelne: list[Wiersz],
    dane: _Dane,
    zmiany: list[dict],
    nazwy: str,
    folder: Path,
    robocze: Path,
    wynik: Wynik,
) -> None:
    koncowka = wzor.suffix.lower() or w.rodzaj
    szablon = nazwy.strip() or f"{wzor.stem} {{lp}}"
    if not POLE.search(szablon):
        szablon += " {lp}"
    if Path(szablon).suffix.lower() == koncowka:
        szablon = szablon[: -len(koncowka)]
    zajete = {nazwy_plikow.klucz(wzor.name)} if wzor.parent.resolve() == folder.resolve() else set()
    excel = w.rodzaj.startswith(".xls")
    uwagi: dict[str, list[str]] = {}
    nieudane: list[str] = []
    gotowe: list[tuple[Path, str]] = []
    najdluzszy = -1
    for i, wiersz in enumerate(pelne):
        jego = [
            {
                k: dane.wstaw(v, wiersz, i, excel and k in ("wartosc", "wiersze")) if k in _Z_DANYCH else v
                for k, v in z.items()
            }
            for z in zmiany
        ]
        # Pole, które może być puste: w PDF nie ma czego dopisać, a pusty akapit w Wordzie tylko rozsuwa tekst.
        jego = [
            z for z, wzorzec in zip(jego, zmiany, strict=True) if not wzorzec.get("wstaw") or str(z["wstaw"]).strip()
        ]
        podstawa = _nazwa_pliku(POLE.sub(lambda m: dane.wartosc(m[1], wiersz, i), szablon)) or f"{wzor.stem} {i + 1}"  # noqa: B023
        nazwa, n = podstawa + koncowka, 2
        while nazwy_plikow.klucz(nazwa) in zajete:
            nazwa, n = f"{podstawa} ({n}){koncowka}", n + 1
        plik, strony = robocze / f"{i}{koncowka}", [1]
        try:
            if w.rodzaj == ".pdf":
                opisy, u, strony = zmiany_pdf.zmien(w.plik, plik, jego)
            elif excel:
                opisy, u = zmiany_arkusza.zmien(w.plik, plik, jego)
                if x := arkusz_wyniki.przelicz(plik, od_nowa=True):
                    u.append(x)
            else:
                opisy, u = zmiany_dokumentu.zmien(w.plik, plik, jego)
        except BladPamieci as e:
            powod = str(e).partition(" Pliku nie zapisałem")[0].rstrip(".")
            if not gotowe and i >= min(2, len(pelne) - 1):
                raise BladPamieci(f"wzór „{wzor.name}” nie daje się wypełnić (wiersz {wiersz.nr}): {powod}") from e
            nieudane.append(f"wiersz {wiersz.nr}: {skrot(powod, 200)}")
            continue
        zajete.add(nazwy_plikow.klucz(nazwa))
        gotowe.append((plik, nazwa))
        wynik.zmiany = wynik.zmiany or opisy
        for x in u:
            uwagi.setdefault(x, []).append(nazwa)
        dlugosc = sum(len(wiersz.teksty.get(k, "")) for k in dane.uzyte)
        if dlugosc > najdluzszy:
            najdluzszy, wynik.pokaz, wynik.strona = dlugosc, folder / nazwa, strony[0]
    for plik, nazwa in gotowe:  # dopiero teraz: nieudana seria nie zostawia połowy plików
        os.replace(plik, folder / nazwa)
        wynik.pliki.append(folder / nazwa)
    if nieudane:
        wynik.uwagi.append(
            f"Nie udało się {len(nieudane)}: {'; '.join(nieudane[:8])}"
            + (f" i jeszcze {len(nieudane) - 8}" if len(nieudane) > 8 else "")
            + ". Popraw dane albo zmiany i zrób te wiersze osobno (wiersze)."
        )
    for x, gdzie in list(uwagi.items())[:6]:
        ktore = (
            "wszystkie pliki"
            if len(gdzie) == len(gotowe)
            else ", ".join(gdzie[:3]) + (f" i jeszcze {len(gdzie) - 3}" if len(gdzie) > 3 else "")
        )
        wynik.uwagi.append(f"{x.rstrip('.')} ({ktore}).")


def spakuj(pliki: list[Path], cel: Path, nazwy: list[str] | None = None) -> Path:
    """Paczka ZIP z całą serią, gotowa do otwarcia dwuklikiem; `nazwy` to nazwy w środku, gdy mają być inne niż plików."""
    with tempfile.NamedTemporaryFile(dir=cel.parent, prefix=".paczka-", delete=False) as f:
        tymczasowy = Path(f.name)
        with zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as z:
            for p, nazwa in zip(pliki, nazwy or [p.name for p in pliki], strict=True):
                z.write(p, nazwa)
    tymczasowy.chmod(0o644)
    os.replace(tymczasowy, cel)
    return cel
