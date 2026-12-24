"""Zmiany w gotowym pliku Excela: wartości, przeliczenie zakresu, dopisane i usunięte wiersze, podmiana tekstu.

Zmieniamy tylko te komórki, o które chodzi, prosto w plikach w środku paczki. openpyxl przy zapisie gubi to, czego nie
zna (kształty, fragmenty wykresów, nowsze formatowanie warunkowe), a człowiek ma dostać ten sam plik ze zmianą.
"""

import re
import time
import zipfile
from bisect import bisect_left
from collections.abc import Iterable, Sequence
from copy import deepcopy
from datetime import date
from decimal import Decimal
from html import escape, unescape
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil import arkusz_wyniki
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import Paczka, Wzorzec, podobne, skrot

G = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
XM = "http://schemas.microsoft.com/office/excel/2006/main"
MAX_KOMOREK = 50_000  # jednej zmiany; więcej liczy program
MAX_WIERSZY = 5_000

_ZAKRES = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?")
_KOLUMNY = re.compile(r"\$?([A-Z]{1,3}):\$?([A-Z]{1,3})")
_ODWOLANIE = re.compile(r"(\$?[A-Z]{1,3}\$?)(\d+)(?::(\$?[A-Z]{1,3}\$?)(\d+))?", re.IGNORECASE)
_WIERSZE_ODW = re.compile(r"(\$?)(\d+):(\$?)(\d+)")
_FUNKCJE_DATY = {"TODAY", "DATE", "DATEVALUE", "EDATE", "EOMONTH", "WORKDAY", "WORKDAY.INTL"}
_X = re.compile(r"(?<![A-Za-z0-9_.$!\"'])X(?![A-Za-z0-9_.(!:\"'])")


def _q(n: str) -> str:
    return f"{{{G}}}{n}"


def _nazwa(el: Any) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _litery(k: int) -> str:
    from openpyxl.utils import get_column_letter

    return get_column_letter(k)


def _adres(w: int, k: int) -> str:
    return f"{_litery(k)}{w}"


def _ciag(numery: list[int]) -> str:
    return ", ".join(map(str, numery[:10])) + (f" i {len(numery) - 10} dalszych" if len(numery) > 10 else "")


def _rozbij(adres: str) -> tuple[int, int]:
    m = _ZAKRES.fullmatch(adres)
    if m is None:
        raise BladPamieci(f"niezrozumiały adres komórki „{adres}”")
    return int(m[2]), arkusz_wyniki._kolumna(m[1])


# --- odwołania po wstawieniu albo usunięciu wierszy ---------------------------------------------------------------------


class Przesuniecie:
    """Gdzie po zmianie leżą wiersze: `ile` nowych pod wierszem `po` albo bez usuniętych `usun`."""

    def __init__(self, po: int = 0, ile: int = 0, usun: Iterable[int] | None = None):
        self.po, self.ile = po, ile
        self.usun = None if usun is None else sorted(set(usun))

    def miejsce(self, w: int) -> int:
        """Jak `wiersz`, ale dla usuniętego: gdzie stoi teraz pierwszy ocalały pod nim."""
        if self.usun is None:
            return w + self.ile if w > self.po else w
        return w - bisect_left(self.usun, w)

    def usuniety(self, w: int) -> bool:
        return self.usun is not None and (i := bisect_left(self.usun, w)) < len(self.usun) and self.usun[i] == w

    def wiersz(self, w: int) -> int | None:
        return None if self.usuniety(w) else self.miejsce(w)

    def zakres(self, a: int, b: int, rosnie: bool = True) -> tuple[int, int] | None:
        """Wiersze a..b po zmianie. Zakres, pod którego ostatnim wierszem dopisujemy, rośnie (suma, filtr, wykres)."""
        a, b = min(a, b), max(a, b)
        if self.usun is None and b == self.po and rosnie:
            return a, b + self.ile
        nowe_a, nowe_b = self.miejsce(a), self.miejsce(b) - self.usuniety(b)
        return None if nowe_a > nowe_b else (nowe_a, nowe_b)

    def adresy(self, tekst: str, rosnie: bool = True) -> str | None:
        """„A1:B5 D7” (sqref) po zmianie; None, gdy nic nie zostało."""
        nowe = []
        for kawalek in tekst.split():
            m = _ODWOLANIE.fullmatch(kawalek)
            if m is None:
                nowe.append(kawalek)
            elif (n := self._odwolanie(m, rosnie)) is not None:
                nowe.append(n)
        return " ".join(nowe) or None

    def _odwolanie(self, m: re.Match[str], rosnie: bool = True) -> str | None:
        if m[3] is None:
            w = self.wiersz(int(m[2]))
            return None if w is None else f"{m[1]}{w}"
        z = self.zakres(int(m[2]), int(m[4]), rosnie)
        return None if z is None else f"{m[1]}{z[0]}:{m[3]}{z[1]}"

    def formula(self, f: str, tu: str | None, cel: str) -> str:
        """Formuła z arkusza `tu` (None: nazwa zdefiniowana, wykres) po zmianie w arkuszu `cel`."""
        from openpyxl.formula import Tokenizer
        from openpyxl.formula.tokenizer import Token

        try:
            t = Tokenizer("=" + f)
        except Exception:  # noqa: BLE001 - formuła, której nie rozumiemy, zostaje taka, jaka była
            return f
        zmiana = False
        for z in t.items:
            if z.type != Token.OPERAND or z.subtype != Token.RANGE:
                continue
            arkusz, wykrzyknik, reszta = z.value.rpartition("!")
            if (arkusz.strip("'").replace("''", "'") if wykrzyknik else tu or "").casefold() != cel.casefold():
                continue
            if m := _ODWOLANIE.fullmatch(reszta):
                nowe = self._odwolanie(m) or "#REF!"
            elif m := _WIERSZE_ODW.fullmatch(reszta):
                w = self.zakres(int(m[2]), int(m[4]))
                nowe = f"{m[1]}{w[0]}:{m[3]}{w[1]}" if w else "#REF!"
            else:
                continue
            if nowe != reszta:
                z.value, zmiana = (arkusz + wykrzyknik + nowe), True
        return t.render()[1:] if zmiana else f


# --- arkusz ------------------------------------------------------------------------------------------------------------


class Ark:
    def __init__(self, nazwa: str, sciezka: str, korzen: Any):
        self.nazwa, self.sciezka, self.korzen = nazwa, sciezka, korzen
        self.dane = korzen.find(_q("sheetData"))
        if self.dane is None:
            raise BladPamieci(f"„{nazwa}” to nie jest zwykły arkusz (np. sam wykres)")
        self.wiersze: dict[int, Any] = {}
        self.komorki: dict[tuple[int, int], Any] = {}
        w = 0
        for r in self.dane.iterchildren(_q("row")):
            w = int(r.get("r") or w + 1)
            r.set("r", str(w))
            r.attrib.pop("spans", None)
            self.wiersze[w] = r
            k = 0
            for c in r.iterchildren(_q("c")):
                k = _rozbij(c.get("r"))[1] if c.get("r") else k + 1
                c.set("r", _adres(w, k))
                self.komorki[w, k] = c
        self._rozwin_wspolne()
        self.stare = {c for c in self.komorki.values() if len(c)}  # pola, w których już coś stało
        self.nowe: list[Any] = []  # wpisane w puste pola bez wyglądu; `nowe_kolumny` da im wygląd listy obok
        self.scalone = [self._wymiary(m.get("ref")) for m in korzen.iter(_q("mergeCell"))]

    @staticmethod
    def _wymiary(ref: str) -> tuple[int, int, int, int]:
        a, _, b = ref.partition(":")
        (w1, k1), (w2, k2) = _rozbij(a), _rozbij(b or a)
        return w1, k1, w2, k2

    def _rozwin_wspolne(self) -> None:
        """Wspólną formułę (zapisaną raz dla całej kolumny) rozpisujemy na komórki: po zmianie jednej z nich reszta
        dalej ma swoją."""
        from openpyxl.formula.translate import Translator

        wzory: dict[str, tuple[str, str]] = {}
        for c in self.komorki.values():
            f = c.find(_q("f"))
            if f is None or f.get("t") != "shared":
                continue
            if f.text:
                wzory[f.get("si")] = ("=" + f.text, c.get("r"))
            elif (w := wzory.get(f.get("si"))) is not None:
                f.text = Translator(w[0], origin=w[1]).translate_formula(c.get("r"))[1:]
            else:
                continue
            for a in ("t", "si", "ref"):
                f.attrib.pop(a, None)

    def wiersz(self, w: int) -> Any:
        if w in self.wiersze:
            return self.wiersze[w]
        r = etree.Element(_q("row"), r=str(w))
        nizszy = next((n for n in sorted(self.wiersze) if n > w), None)
        if nizszy is None:
            self.dane.append(r)
        else:
            self.wiersze[nizszy].addprevious(r)
        self.wiersze[w] = r
        return r

    def komorka(self, w: int, k: int) -> Any:
        if (w, k) in self.komorki:
            return self.komorki[w, k]
        r = self.wiersz(w)
        c = etree.Element(_q("c"), r=_adres(w, k))
        if s := (r.get("s") if r.get("customFormat") else self._styl_kolumny(k)):
            c.set("s", s)
        nastepna = next((x for x in r.iterchildren(_q("c")) if _rozbij(x.get("r"))[1] > k), None)
        if nastepna is None:
            r.append(c)
        else:
            nastepna.addprevious(c)
        self.komorki[w, k] = c
        return c

    def _styl_kolumny(self, k: int) -> str | None:
        return next(
            (x.get("style") for x in self.korzen.iter(_q("col")) if int(x.get("min")) <= k <= int(x.get("max"))), None
        )

    def szerokosc_kolumny(self, k: int) -> str | None:
        """Szerokość ustawiona w pliku; None, gdy kolumna ma zwykłą."""
        return next(
            (
                x.get("width")
                for x in self.korzen.iter(_q("col"))
                if int(x.get("min")) <= k <= int(x.get("max")) and x.get("customWidth") in ("1", "true")
            ),
            None,
        )

    def pierwsza_ze_scalonej(self, w: int, k: int) -> tuple[int, int]:
        return next(((a, b) for a, b, c, d in self.scalone if a <= w <= c and b <= k <= d), (w, k))

    def ostatni_wiersz(self) -> int:
        return max((w for (w, _), c in self.komorki.items() if len(c)), default=0)


class Skoroszyt:
    def __init__(self, plik: Path):
        self.paczka = Paczka(plik)
        try:
            self.sciezki = arkusz_wyniki._pliki_arkuszy(self.paczka.z)
        except KeyError as e:
            raise BladPamieci(f"{plik.name}: to nie jest skoroszyt Excela") from e
        self._arkusze: dict[str, Ark] = {}
        self._teksty: list[str] | None = None
        self._style_nowe: dict[tuple[str | None, str], str] = {}
        self.uwagi: list[str] = []
        self.listy: dict[tuple[str, frozenset[str]], tuple[Any, list[str]]] = {}  # tabele do warunków wiersze_gdzie
        self._przesuniecia: dict[str, list[Przesuniecie]] = {}
        self._zapisy: dict[tuple[str, int], Any] = {}  # kolumna z liczbami albo datami jako tekst: jak są zapisane
        self.zapis_kolumn = True

    def teraz(self, ark: Ark, w: int) -> int | None:
        """Gdzie po dotychczasowych zmianach leży wiersz `w` z pliku; None: już go nie ma."""
        for p in self._przesuniecia.get(ark.nazwa, []):
            if (w := p.wiersz(w)) is None:  # type: ignore[assignment]
                return None
        return w

    def arkusz(self, nazwa: str | None) -> Ark:
        if not (nazwa or "").strip():
            if len(self.sciezki) > 1:
                raise BladPamieci(f"podaj arkusz; w pliku są: {', '.join(self.sciezki)}")
            nazwa = next(iter(self.sciezki))
        prawdziwa = next((n for n in self.sciezki if n.casefold() == nazwa.strip().casefold()), None)
        if prawdziwa is None:
            raise BladPamieci(f"nie ma arkusza „{nazwa}”; w pliku są: {', '.join(self.sciezki)}")
        if prawdziwa not in self._arkusze:
            sciezka = self.sciezki[prawdziwa]
            self._arkusze[prawdziwa] = Ark(prawdziwa, sciezka, self.paczka.xml(sciezka))
        return self._arkusze[prawdziwa]

    # --- wartości

    def _wspolne_teksty(self) -> list[str]:
        if self._teksty is None:
            n = next((x for x in self.paczka.nazwy if x.lower() == "xl/sharedstrings.xml"), None)
            self._teksty = (
                []
                if n is None
                else [
                    "".join(t.text or "" for t in si.iter(_q("t")) if _nazwa(t.getparent()) != "rPh")
                    for si in self.paczka.xml(n, zmiana=False).iterchildren(_q("si"))
                ]
            )
        return self._teksty

    def wartosc(self, c: Any) -> Any:
        """Wartość komórki: formuła jako „=…”, tekst, liczba, True/False albo None."""
        f = c.find(_q("f"))
        if f is not None:
            return "=" + (f.text or "")
        if c.get("t") == "inlineStr":
            return "".join(t.text or "" for t in c.iter(_q("t")))
        v = c.findtext(_q("v"))
        if v is None:
            return None
        match c.get("t"):
            case "s":
                return self._wspolne_teksty()[int(v)]
            case "b":
                return v.strip() == "1"
            case "str" | "e" | "d":
                return v
        x = float(v)
        return int(x) if x.is_integer() and abs(x) < 1e15 else x

    def _format(self, s: str | None) -> str:
        from openpyxl.styles.numbers import BUILTIN_FORMATS

        style = self.paczka.xml("xl/styles.xml", zmiana=False)
        xf = style.find(_q("cellXfs"))
        n = int(xf[int(s or 0)].get("numFmtId") or 0) if xf is not None and int(s or 0) < len(xf) else 0
        wlasny = next((x.get("formatCode") for x in style.iter(_q("numFmt")) if x.get("numFmtId") == str(n)), None)
        return wlasny or BUILTIN_FORMATS.get(n, "General")

    def _styl_daty(self, s: str | None) -> str | None:
        """Ten sam wygląd komórki, ale liczba pokazana jako data."""
        from openpyxl.styles.numbers import is_date_format

        return s if is_date_format(self._format(s)) else self._styl_z(s, "14")

    def _styl_z(self, s: str | None, numer: str) -> str:
        """Ten sam wygląd komórki z innym formatem liczby (numer formatu ze skoroszytu)."""
        if (s, numer) not in self._style_nowe:
            xfs = self.paczka.xml("xl/styles.xml").find(_q("cellXfs"))
            nowy = deepcopy(xfs[int(s or 0)])
            nowy.set("numFmtId", numer)
            nowy.set("applyNumberFormat", "1")
            xfs.append(nowy)
            xfs.set("count", str(len(xfs)))
            self._style_nowe[s, numer] = str(len(xfs) - 1)
        return self._style_nowe[s, numer]

    def _numer_formatu(self, kod: str) -> str:
        from openpyxl.styles.numbers import BUILTIN_FORMATS

        if (n := next((n for n, f in BUILTIN_FORMATS.items() if f == kod), None)) is not None:
            return str(n)
        style = self.paczka.xml("xl/styles.xml")
        wlasne = style.find(_q("numFmts"))
        if wlasne is None:
            wlasne = etree.Element(_q("numFmts"))
            style.insert(0, wlasne)
        if (jest := next((x for x in wlasne if x.get("formatCode") == kod), None)) is not None:
            return jest.get("numFmtId")
        numer = str(max([163, *(int(x.get("numFmtId")) for x in wlasne)]) + 1)
        etree.SubElement(wlasne, _q("numFmt"), numFmtId=numer, formatCode=kod)
        wlasne.set("count", str(len(wlasne)))
        return numer

    # --- nowe kolumny obok listy

    def wolna_kolumna(self, ark: Ark, naglowek: int, ostatnia: int, ile: int) -> int:
        """Pierwsza kolumna na `ile` nowych: zaraz za listą, a gdy coś tam stoi, za wszystkim, co jest w arkuszu."""
        zajete = {k for (w, k), c in ark.komorki.items() if w >= naglowek and len(c)}
        zajete |= {k for w1, k1, w2, k2 in ark.scalone if w2 >= naglowek for k in range(k1, k2 + 1)}
        return ostatnia + 1 if not zajete & set(range(ostatnia + 1, ostatnia + ile + 1)) else max(zajete) + 1

    def naglowek(self, ark: Ark, w: int, k: int, nazwa: str, jak: int) -> None:
        """Nazwa nowej kolumny, wyglądem jak nagłówek kolumny `jak`."""
        wzor = ark.komorki.get((w, jak))
        if wzor is not None and wzor.get("s"):
            ark.komorka(w, k).set("s", wzor.get("s"))
        self.ustaw(ark, w, k, nazwa)

    def wyglad(self, ark: Ark, w: int, k: int, jak: int, format_: str, *, tylko_ogolny: bool = False) -> None:
        """Ramka, tło i czcionka z kolumny `jak` w tym wierszu, a liczba pokazana według `format_`."""
        wzor = ark.komorki.get((w, jak))
        s = wzor.get("s") if wzor is not None else ark.komorka(w, k).get("s")
        if tylko_ogolny and self._format(s) != "General":
            return
        ark.komorka(w, k).set("s", self._styl_z(s, self._numer_formatu(format_)))

    def tlo(self, ark: Ark, w: int, k: int, rgb: str | None) -> None:
        """Kolor komórki (None: bez koloru); ramka, czcionka i format zostają."""
        if rgb is None and (w, k) not in ark.komorki:
            return
        self.paczka.zmien(ark.sciezka)
        c = ark.komorka(w, k)
        s = c.get("s")
        if (s, f"#{rgb}") not in self._style_nowe:
            style = self.paczka.xml("xl/styles.xml")
            tla, xfs = style.find(_q("fills")), style.find(_q("cellXfs"))
            if rgb is not None:
                tlo = etree.SubElement(etree.SubElement(tla, _q("fill")), _q("patternFill"), patternType="solid")
                etree.SubElement(tlo, _q("fgColor"), rgb="FF" + rgb)
                etree.SubElement(tlo, _q("bgColor"), indexed="64")
                tla.set("count", str(len(tla)))
            nowy = deepcopy(xfs[int(s or 0)])
            nowy.set("fillId", "0" if rgb is None else str(len(tla) - 1))
            nowy.set("applyFill", "1")
            xfs.append(nowy)
            xfs.set("count", str(len(xfs)))
            self._style_nowe[s, f"#{rgb}"] = str(len(xfs) - 1)
        c.set("s", self._style_nowe[s, f"#{rgb}"])

    def szerokosc(self, ark: Ark, k: int, szer: float) -> None:
        """Kolumna co najmniej tak szeroka; sąsiednie z tego samego wpisu zostają, jakie były."""
        cols = ark.korzen.find(_q("cols"))
        if cols is None:
            cols = etree.Element(_q("cols"))
            ark.dane.addprevious(cols)
        stary = next((c for c in cols if int(c.get("min")) <= k <= int(c.get("max"))), None)
        if stary is None:
            nowy = etree.Element(_q("col"))
            dalsza = next((c for c in cols if int(c.get("min")) > k), None)
            cols.append(nowy) if dalsza is None else dalsza.addprevious(nowy)
        else:
            nowy, a, b = deepcopy(stary), int(stary.get("min")), int(stary.get("max"))
            stary.addprevious(nowy)
            if a < k:
                przed = deepcopy(stary)
                przed.set("max", str(k - 1))
                nowy.addprevious(przed)
            if b > k:
                stary.set("min", str(k + 1))
            else:
                cols.remove(stary)
            nowy.attrib.pop("hidden", None)
        nowy.set("min", str(k))
        nowy.set("max", str(k))
        nowy.set("width", str(max(szer, float(nowy.get("width") or 0) if nowy.get("customWidth") else 0)))
        nowy.set("customWidth", "1")

    def format(self, ark: Ark, w: int, k: int, kod: str) -> None:
        c = ark.komorka(w, k)
        c.set("s", self._styl_z(c.get("s"), self._numer_formatu(kod)))
        self.paczka.zmien(ark.sciezka)

    def ustaw(self, ark: Ark, w: int, k: int, v: Any, *, doslownie: bool = False) -> None:
        """Nowa wartość komórki. `doslownie`: tekst zostaje tekstem, także gdy wygląda jak liczba, data albo formuła."""
        from openkamil.pliki import _komorka

        c = ark.komorka(w, k)
        if isinstance(v, str) and v.startswith("=") and len(v) > 1 and not doslownie:
            f = etree.Element(_q("f"))
            f.text = unescape(arkusz_wyniki._z_przedrostkiem(escape(v[1:], quote=False)))
            nowe, typ = [f], None
        else:
            if (
                not doslownie
                and not isinstance(v, Decimal | date)
                and not (isinstance(v, str) and self._format(c.get("s")) == "@")
            ):
                nowa = _komorka(v)  # komórka z formatem „tekst” trzyma numer z zerem na początku
                v = self._jak_w_kolumnie(ark, w, k, nowa) if isinstance(nowa, Decimal | date) else nowa
            nowe, typ = self._zapis(c, v)
        for x in list(c):
            if _nazwa(x) in ("f", "v", "is"):
                c.remove(x)
        for a in ("t", "cm", "vm"):
            c.attrib.pop(a, None)
        if typ:
            c.set("t", typ)
        for i, x in enumerate(nowe):
            c.insert(i, x)
        self.paczka.zmien(ark.sciezka)

    def _jak_w_kolumnie(self, ark: Ark, w: int, k: int, v: Any) -> Any:
        """Liczba albo data do kolumny, w której człowiek trzyma je jako tekst („1 200,50”, „02.11.2026”), dostaje ten
        sam zapis. Gdy w komórce już stoi ta sama wartość, zmiana dotyczy właśnie zapisu, więc zostaje podana."""
        from openkamil import zapis_danych

        if not self.zapis_kolumn:
            return v
        if (ark.nazwa, k) not in self._zapisy:
            self._zapisy[ark.nazwa, k] = zapis_danych.tekstowa_kolumna(
                [x for a, c in sorted(ark.komorki.items()) if a[1] == k and (x := self.wartosc(c)) is not None]
            )
        kolumna = self._zapisy[ark.nazwa, k]
        klucz = zapis_danych.Pole(v, "").klucz
        if kolumna is None or klucz[0] != kolumna.rodzaj:
            return v
        c = ark.komorki.get((w, k))
        teraz = self.wartosc(c) if c is not None else None
        if isinstance(teraz, str) and zapis_danych.odczytaj(teraz, kolumna.z).klucz == klucz:
            return v
        return kolumna.zapisz(klucz) or v

    def _zapis(self, c: Any, v: Any) -> tuple[list[Any], str | None]:
        if v is None or v == "":
            return [], None
        if isinstance(v, date):
            from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900, to_excel

            od_1904 = any(x.get("date1904") in ("1", "true") for x in self.ksiega(False).iter(_q("workbookPr")))
            v = to_excel(v, CALENDAR_MAC_1904 if od_1904 else CALENDAR_WINDOWS_1900)
            v = int(v) if float(v).is_integer() else v
            if (s := self._styl_daty(c.get("s"))) is not None:
                c.set("s", s)
        if isinstance(v, str):
            el = etree.Element(_q("is"))
            t = etree.SubElement(el, _q("t"))
            t.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", v)
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            return [el], "inlineStr"
        el = etree.Element(_q("v"))
        el.text = str(int(v)) if isinstance(v, bool) else f"{v:f}" if isinstance(v, Decimal) else str(v)
        return [el], "b" if isinstance(v, bool) else None

    def ksiega(self, zmiana: bool = True) -> Any:
        return self.paczka.xml("xl/workbook.xml", zmiana=zmiana)

    # --- działania

    def zakres(self, ark: Ark, tekst: str, wiersze: set[int] | None = None) -> list[tuple[int, int]]:
        """Komórki spod adresu; `wiersze`: tylko z tych wierszy."""
        t = tekst.replace(" ", "").upper()
        if m := _KOLUMNY.fullmatch(t):
            k1, k2 = arkusz_wyniki._kolumna(m[1]), arkusz_wyniki._kolumna(m[2])
            w1, w2 = 1, max(ark.ostatni_wiersz(), 1)
        elif m := _ZAKRES.fullmatch(t):
            w1, k1 = _rozbij(m[1] + m[2])
            w2, k2 = _rozbij(m[3] + m[4]) if m[3] else (w1, k1)
        else:
            raise BladPamieci(f"komorki: podaj adres (B5), zakres (C2:C90) albo kolumnę (C:C), nie „{tekst}”")
        w1, w2, k1, k2 = min(w1, w2), max(w1, w2), min(k1, k2), max(k1, k2)
        if not w1 or w2 > 1_048_576 or k2 > 16_384:
            raise BladPamieci(f"„{tekst}” leży poza arkuszem Excela")
        if (w2 - w1 + 1) * (k2 - k1 + 1) > MAX_KOMOREK:
            raise BladPamieci(
                f"„{tekst}” to ponad {MAX_KOMOREK} komórek. Podaj mniejszy zakres, tylko z danymi (ostatni wiersz: "
                f"{ark.ostatni_wiersz()})"
            )
        cele = [(w, k) for w in range(w1, w2 + 1) if wiersze is None or w in wiersze for k in range(k1, k2 + 1)]
        if not cele:
            raise BladPamieci(f"w „{tekst}” nie ma żadnego z wierszy, które pasują ({_ciag(sorted(wiersze or []))})")
        return cele

    def wpisz(self, ark: Ark, komorki: str, v: Any, wybor: Any = None) -> str:
        """`wybor`: tylko w tych wierszach (warunek wiersze_gdzie)."""
        from openpyxl.formula.translate import Translator

        cele = self.zakres(ark, komorki, set(wybor.numery) if wybor else None)
        if len(cele) == 1 and (glowna := ark.pierwsza_ze_scalonej(*cele[0])) != cele[0]:
            self.uwagi.append(f"{_adres(*cele[0])} należy do scalonej komórki, więc wartość jest w {_adres(*glowna)}")
            cele = [glowna]
        cele = [c for c in cele if ark.pierwsza_ze_scalonej(*c) == c]
        poczatek, stare = _adres(*cele[0]), []
        if wybor and isinstance(v, str) and v.startswith("=") and len(v) > 1:  # formuła dotyczy początku zakresu
            if _KOLUMNY.fullmatch(komorki.replace(" ", "").upper()):
                raise BladPamieci(
                    f"formuła potrzebuje wiersza, od którego się zaczyna: zamiast {komorki} podaj zakres, np. "
                    f"{_adres(cele[0][0], cele[0][1])}:{_adres(ark.ostatni_wiersz(), cele[-1][1])}, i formułę dla jego "
                    "pierwszej komórki"
                )
            poczatek = _adres(*self.zakres(ark, komorki)[0])
        for w, k in cele:
            stare.append(self.wartosc(ark.komorki[w, k]) if (w, k) in ark.komorki else None)
            formula = isinstance(v, str) and v.startswith("=") and len(v) > 1
            c = ark.komorka(w, k)
            if v not in (None, "") and not len(c) and not c.get("s"):
                ark.nowe.append(c)
            x = v
            if formula and (wybor or len(cele) > 1):
                x = Translator(v, origin=poczatek).translate_formula(_adres(w, k))
            self.ustaw(ark, w, k, x)
            if formula and self._format(c.get("s")) == "General" and (f := self._format_daty(ark, x)):
                c.set("s", self._styl_z(c.get("s"), self._numer_formatu(f)))
        gdzie = f"{ark.nazwa}!{komorki.upper()}" + (f", {wybor.opis}" if wybor else "")
        if len(cele) == 1:
            return f"{gdzie}: {_pokaz(stare[0])} → {_pokaz(v)}"
        nadpisane = sum(isinstance(s, str) and s.startswith("=") for s in stare)
        dopisek = f"; {nadpisane} z nich miało formułę" if nadpisane and not str(v).startswith("=") else ""
        return f"{gdzie}: {len(cele)} komórek → {_pokaz(v)}{dopisek}"

    def przelicz(self, ark: Ark, komorki: str, wzor: str, wybor: Any = None) -> str:
        """Nowa wartość każdej liczby z zakresu, X to obecna. Tekst, puste pola i formuły zostają."""
        from openpyxl import Workbook

        wzor = wzor.strip().removeprefix("=")
        if not _X.search(wzor):
            raise BladPamieci("przelicz: wzór z X jako obecną wartością komórki, np. ROUND(X*1.08,2)")
        liczby, formuly, inne = [], 0, 0
        for adres in self.zakres(ark, komorki, set(wybor.numery) if wybor else None):
            v = self.wartosc(ark.komorki[adres]) if adres in ark.komorki else None
            if isinstance(v, int | float) and not isinstance(v, bool):
                liczby.append((adres, v))
            else:
                formuly += isinstance(v, str) and v.startswith("=")
                inne += v is not None and not (isinstance(v, str) and v.startswith("="))
        if not liczby:
            raise BladPamieci(
                f"w {komorki} nie ma liczb do przeliczenia (formuł: {formuly}, tekstów: {inne}). Sprawdź zakres przez "
                "plik_czytaj; gdy są tam formuły, zmień liczby, z których korzystają"
            )
        wb = Workbook()
        ws = wb.active
        for i, (_, v) in enumerate(liczby, 1):
            ws.cell(i, 1, v)
            ws.cell(i, 2, "=" + _X.sub(f"A{i}", wzor))
        licz = arkusz_wyniki.Liczydlo(wb, {}, time.monotonic() + arkusz_wyniki.CZAS_S)
        przyklady = []
        for i, (adres, v) in enumerate(liczby, 1):
            try:
                w = licz.policz((ws.title, i, 2))
            except (arkusz_wyniki.Nieznane, arkusz_wyniki._KoniecCzasu) as e:
                raise BladPamieci(
                    f"przelicz „{wzor}”: {e or 'liczy się za długo'}. Wzór jak w Excelu po angielsku: kropka w liczbach, "
                    "przecinek między argumentami, np. ROUND(X*1.08,2)"
                ) from e
            if isinstance(w, arkusz_wyniki.Blad):
                raise BladPamieci(f"przelicz „{wzor}” daje {w.kod} dla {_adres(*adres)} (teraz {v})")
            self.ustaw(ark, *adres, w)
            if len(przyklady) < 3:
                przyklady.append(f"{_adres(*adres)} {_pokaz(v)} → {_pokaz(w)}")
        reszta = [f"formuł bez zmian: {formuly}"] if formuly else []
        reszta += [f"tekstów bez zmian: {inne}"] if inne else []
        gdzie = f"{ark.nazwa}!{komorki.upper()}" + (f", {wybor.opis}" if wybor else "")
        return f"{gdzie}: przeliczone {len(liczby)} liczb, np. {'; '.join(przyklady)}" + (
            f" ({', '.join(reszta)})" if reszta else ""
        )

    def _format_daty(self, ark: Ark, formula: str) -> str | None:
        """Format daty, gdy wynikiem formuły jest data („=B2+14”, „=EDATE(A2;1)”), inaczej None. Bez niego Excel pokazuje
        46388 zamiast dnia."""
        from openpyxl.formula import Tokenizer
        from openpyxl.formula.tokenizer import Token
        from openpyxl.styles.numbers import is_date_format

        def argumenty(t: list[Any]) -> list[list[Any]]:
            czesci, glebokosc = [[]], 0
            for x in t:
                if x.type == Token.SEP and not glebokosc:
                    czesci.append([])
                    continue
                glebokosc += {Token.OPEN: 1, Token.CLOSE: -1}.get(x.subtype, 0)
                czesci[-1].append(x)
            return czesci

        def pole(adres: str) -> str | None:
            nazwa, _, reszta = adres.rpartition("!")
            m = _ODWOLANIE.fullmatch(reszta)
            if m is None or m[3]:
                return None
            gdzie = self.arkusz(nazwa.strip("'").replace("''", "'")) if nazwa else ark
            c = gdzie.komorki.get(_rozbij(reszta.upper()))
            f = self._format(c.get("s")) if c is not None else "General"
            return f if is_date_format(f) else None

        def wynik(t: list[Any]) -> str | None:
            """Data plus albo minus dni to dalej data, a data minus data to liczba dni."""
            ile, znak, format_, i = 0, 1, None, 0
            while i < len(t):
                x, f = t[i], None
                if x.type == Token.OP_IN:
                    if x.value not in "+-":
                        return None
                    znak = 1 if x.value == "+" else -1
                elif x.type == Token.OPERAND and x.subtype == Token.RANGE:
                    f = pole(x.value)
                elif x.subtype == Token.OPEN:
                    koniec, glebokosc = i, 0
                    while True:
                        glebokosc += {Token.OPEN: 1, Token.CLOSE: -1}.get(t[koniec].subtype, 0)
                        if not glebokosc:
                            break
                        koniec += 1
                    funkcja, czesci = x.value.upper().removesuffix("("), argumenty(t[i + 1 : koniec])
                    if funkcja in _FUNKCJE_DATY:
                        f = "mm-dd-yy"  # krótka data; pokazuje się tak, jak ma ustawione człowiek
                    elif funkcja in ("", "IFERROR", "MIN", "MAX"):
                        f = wynik(czesci[0])
                    elif funkcja == "IF":
                        f = next((w for c in czesci[1:] if (w := wynik(c))), None)
                    i = koniec
                if f:
                    ile, format_ = ile + znak, format_ or f
                i += 1
            return format_ if ile == 1 else None

        try:
            return wynik([x for x in Tokenizer(formula).items if x.type != Token.WSPACE])
        except Exception:  # noqa: BLE001 - formuła, której nie rozumiemy, zostaje bez formatu
            return None

    def nowe_kolumny(self) -> None:
        """Kolumna dopisana tuż obok listy należy do niej: ma jej wygląd, mieści się na szerokość i obejmuje ją tabela
        albo filtr (inaczej sortowanie filtrem rozsypałoby wiersze)."""
        from openpyxl.styles.numbers import is_date_format

        for ark in self._arkusze.values():
            kolumny: dict[int, list[tuple[int, Any]]] = {}
            for c in ark.nowe:
                w, k = _rozbij(c.get("r"))
                if ark.komorki.get((w, k)) is c and len(c):
                    kolumny.setdefault(k, []).append((w, c))
            for k, pola in sorted(kolumny.items()):
                od, do = min(w for w, _ in pola), max(w for w, _ in pola)
                sasiednie = {w: x for w, _ in pola if (x := ark.komorki.get((w, k - 1))) is not None and len(x)}
                pelne = {w for (w, kol), x in ark.komorki.items() if kol == k - 1 and len(x)}
                while od - 1 in pelne:  # cała lista obok, nie tylko wiersze, w które ktoś pisze
                    od -= 1
                while do + 1 in pelne:
                    do += 1
                if not sasiednie or any(ark.komorki.get((w, k)) in ark.stare for w in range(od - 1, do + 2)):
                    continue
                for w, c in pola:
                    wzor = sasiednie[w].get("s") if w in sasiednie else None
                    if not wzor:
                        continue
                    v, f = self.wartosc(c), self._format(wzor)
                    if c.get("s"):  # data dostała swój format przy wpisaniu
                        wzor = self._styl_z(wzor, self._numer_formatu(self._format(c.get("s"))))
                    elif (not isinstance(v, str) or v.startswith("=")) and (is_date_format(f) or "%" in f or f == "@"):
                        wzor = self._styl_z(wzor, "0")
                    c.set("s", wzor)
                napisy = [v for _, c in pola if not str(v := self.wartosc(c)).startswith("=")]
                if ark.szerokosc_kolumny(k) is None:
                    self.szerokosc(ark, k, min(max([10, *(len(str(v)) for v in napisy)]) + 2, 40))
                self._rozszerz_tabele(ark, k)
                self.uwagi.append(f"Nowa kolumna {_litery(k)} w „{ark.nazwa}” ma wygląd kolumny {_litery(k - 1)}.")

    def _rozszerz_tabele(self, ark: Ark, k: int) -> None:
        """Tabela i filtr kończące się tuż przed kolumną `k` obejmują też ją, gdy ma nagłówek."""

        def naglowek(ref: str) -> str:
            w, _, _, k2 = ark._wymiary(ref)
            v = self.wartosc(ark.komorki[w, k]) if k2 == k - 1 and (w, k) in ark.komorki else None
            return v if isinstance(v, str) and v.isprintable() and not v.startswith("=") else ""

        def szerszy(ref: str) -> str:
            w1, k1, w2, _ = ark._wymiary(ref)
            return f"{_adres(w1, k1)}:{_adres(w2, k)}"

        for typ, sciezka in self.paczka.powiazane(ark.sciezka):
            if typ != "table":
                continue
            t = self.paczka.xml(sciezka, zmiana=False)
            kol = t.find(_q("tableColumns"))
            nazwa = naglowek(t.get("ref")) if t.get("headerRowCount") != "0" and kol is not None else ""
            if not nazwa or t.get("tableType") not in (None, "worksheet"):
                continue
            if nazwa.casefold() in {x.get("name", "").casefold() for x in kol}:
                continue  # dwóch kolumn o tej samej nazwie tabela Excela nie przyjmie
            t = self.paczka.xml(sciezka)
            kol = t.find(_q("tableColumns"))
            etree.SubElement(kol, _q("tableColumn"), id=str(max(int(x.get("id")) for x in kol) + 1), name=nazwa)
            kol.set("count", str(len(kol)))
            t.set("ref", szerszy(t.get("ref")))
            if (filtr := t.find(_q("autoFilter"))) is not None:
                filtr.set("ref", szerszy(filtr.get("ref")))
        filtr = ark.korzen.find(_q("autoFilter"))
        if filtr is None or not naglowek(filtr.get("ref")):
            return
        stary, nowy = filtr.get("ref"), szerszy(filtr.get("ref"))
        filtr.set("ref", nowy)
        dolary = lambda ref: re.sub(r"([A-Z]+)(\d+)", r"$\1$\2", ref)  # noqa: E731
        for n in self.ksiega().iter(_q("definedName")):
            if n.get("name") == "_xlnm._FilterDatabase" and (n.text or "").endswith("!" + dolary(stary)):
                nazwa = n.text.rpartition("!")[0].strip("'").replace("''", "'")
                if nazwa.casefold() == ark.nazwa.casefold():
                    n.text = n.text.rpartition("!")[0] + "!" + dolary(nowy)

    def _ostatni_przed_suma(self, ark: Ark) -> int:
        """Ostatni wiersz danych. Gdy pod nimi stoi suma, nowe wiersze idą nad nią."""
        ostatni = ark.ostatni_wiersz()
        for typ, sciezka in self.paczka.powiazane(ark.sciezka):
            if typ == "table" and int((tabela := self.paczka.xml(sciezka, zmiana=False)).get("totalsRowCount") or 0):
                if (koniec := ark._wymiary(tabela.get("ref"))[2]) == ostatni:
                    return koniec - 1
        for (w, k), c in ark.komorki.items():
            if w != ostatni or not isinstance(v := self.wartosc(c), str) or not v.startswith("="):
                continue
            for m in _ODWOLANIE.finditer(v):
                if m[3] and arkusz_wyniki._kolumna(m[1].replace("$", "")) == k and ostatni - 2 <= int(m[4]) < ostatni:
                    return int(m[4])
        return ostatni

    def dopisz(self, ark: Ark, po: str | None, wiersze: list[list[Any]]) -> str:
        from openpyxl.formula.translate import Translator

        if not wiersze or not all(isinstance(w, list) for w in wiersze):
            raise BladPamieci("wiersze: lista wierszy, każdy to lista wartości")
        if len(wiersze) > MAX_WIERSZY:
            raise BladPamieci(f"naraz do {MAX_WIERSZY} wierszy; podziel je na części")
        ostatni = ark.ostatni_wiersz()
        if po is None:
            k = self._ostatni_przed_suma(ark)
        elif str(po).strip().isdigit():
            k = int(str(po).strip())
        else:
            raise BladPamieci("po: w Excelu to numer wiersza, pod którym mają stanąć nowe (np. 12)")
        if k > ostatni:
            raise BladPamieci(f"arkusz „{ark.nazwa}” kończy się na wierszu {ostatni}; po może być najwyżej tyle")
        wzor = k
        dane = {n: self._wiersz(ark, n) for n in (k, k + 1)}
        # Pod nagłówkiem nowy wiersz ma wyglądać jak dane, nie jak nagłówek.
        if dane[k + 1] and all(isinstance(v, str) and not v.startswith("=") for v in dane[k].values()):
            wzor = k + 1
        kolumny = sorted(dane[wzor] or dane[k] or {1: None})
        pierwsza = kolumny[0]
        szeroki = max(map(len, wiersze))
        if dane[k] and szeroki > kolumny[-1] - pierwsza + 1:
            raise BladPamieci(
                f"wiersz {wzor} ma dane w kolumnach {_litery(pierwsza)}-{_litery(kolumny[-1])}, a podajesz {szeroki} "
                "wartości. Podaj tyle wartości, ile jest kolumn; puste pole to pusty tekst"
            )
        zrodlo = ark.wiersze.get(wzor)
        wzorzec = deepcopy(zrodlo) if zrodlo is not None else None
        scalone = [m for m in ark.scalone if m[0] == m[2] == wzor]
        self._przesun(ark, Przesuniecie(k, len(wiersze)))
        skopiowane: set[str] = set()
        for i, wartosci in enumerate(wiersze):
            w = k + 1 + i
            r = ark.wiersz(w)
            if wzorzec is not None:
                for a, v in wzorzec.attrib.items():
                    if a != "r" and not a.endswith("hidden"):
                        r.set(a, v)
                for c in wzorzec.iterchildren(_q("c")):
                    kol = _rozbij(c.get("r"))[1]
                    if c.get("s"):
                        ark.komorka(w, kol).set("s", c.get("s"))
                    f = c.find(_q("f"))
                    podana = kol - pierwsza < len(wartosci) and wartosci[kol - pierwsza] not in (None, "")
                    if f is not None and f.text and f.get("t") is None and not podana and kol >= pierwsza:
                        self.ustaw(
                            ark, w, kol, Translator("=" + f.text, _adres(wzor, kol)).translate_formula(_adres(w, kol))
                        )
                        skopiowane.add(_litery(kol))
            for j, v in enumerate(wartosci):
                if v not in (None, ""):
                    self.ustaw(ark, w, pierwsza + j, v)
            for m in scalone:
                self._scal(ark, w, m[1], w, m[3])
        gdzie = f"{k + 1}" if len(wiersze) == 1 else f"{k + 1}-{k + len(wiersze)}"
        return (
            f"{ark.nazwa}: nowe wiersze {gdzie}, od kolumny {_litery(pierwsza)}"
            + (f"; formuły w {', '.join(sorted(skopiowane))} skopiowane z wiersza obok" if skopiowane else "")
            + ("; wiersze niżej przesunięte razem z formułami" if k < ostatni else "")
        )

    def _wiersz(self, ark: Ark, w: int) -> dict[int, Any]:
        r = ark.wiersze.get(w)
        if r is None:
            return {}
        pary = ((_rozbij(c.get("r"))[1], self.wartosc(c)) for c in r.iterchildren(_q("c")))
        return {k: v for k, v in pary if v is not None}

    @staticmethod
    def _scal(ark: Ark, w1: int, k1: int, w2: int, k2: int) -> None:
        zbior = ark.korzen.find(_q("mergeCells"))
        etree.SubElement(zbior, _q("mergeCell"), ref=f"{_adres(w1, k1)}:{_adres(w2, k2)}")
        zbior.set("count", str(len(zbior)))
        ark.scalone.append((w1, k1, w2, k2))

    def usun(self, ark: Ark, wiersze: str) -> str:
        m = re.fullmatch(r"(\d+)(?:\s*[-:–]\s*(\d+))?", wiersze.strip())
        if m is None:
            raise BladPamieci("usun: w Excelu numer wiersza (5) albo wiersze od-do (5:7)")
        od, do = sorted((int(m[1]), int(m[2] or m[1])))
        if not od or od > ark.ostatni_wiersz():
            raise BladPamieci(f"arkusz „{ark.nazwa}” kończy się na wierszu {ark.ostatni_wiersz()}")
        return f"{ark.nazwa}: usunięte wiersze {od}-{do} ({self._usun_wiersze(ark, range(od, do + 1))})"

    def usun_wybrane(self, ark: Ark, wybor: Any) -> str:
        return f"{ark.nazwa}: usunięte wiersze, {wybor.opis} ({self._usun_wiersze(ark, wybor.numery)})"

    def _usun_wiersze(self, ark: Ark, numery: Sequence[int]) -> str:
        """Usuwa wiersze i zwraca, co stało w pierwszych z nich."""
        stare = "; ".join(" | ".join(_pokaz(v) for v in self._wiersz(ark, w).values()) for w in numery[:3])
        for w in set(numery) & set(ark.wiersze):
            self._usun_wiersz(ark, w)
        self._przesun(ark, Przesuniecie(usun=numery))
        return skrot(stare, 160) + ("…" if len(numery) > 3 else "")

    @staticmethod
    def _usun_wiersz(ark: Ark, w: int) -> None:
        r = ark.wiersze.pop(w)
        for c in r.iterchildren(_q("c")):
            ark.komorki.pop(_rozbij(c.get("r")), None)
        ark.dane.remove(r)

    def podmien(self, ark: Ark | None, szukane: str, nowe: str, ktore: int | None) -> str:
        """Podmień tekst w komórkach z tekstem (wzór z miejscami do wypełnienia), we wszystkich arkuszach albo w jednym."""
        wzor, trafienia = Wzorzec(szukane), []
        teksty: list[str] = []
        for a in [ark] if ark else [self.arkusz(n) for n in self.sciezki if "worksheets" in self.sciezki[n]]:
            for adres in sorted(a.komorki):
                v = self.wartosc(a.komorki[adres])
                if isinstance(v, str) and not v.startswith("="):
                    teksty.append(v)
                    trafienia += [(a, adres, m) for m in wzor.znajdz(v)]
        if not trafienia:
            raise BladPamieci(f"nie ma w arkuszu tekstu „{skrot(szukane)}”.{podobne(szukane, teksty)}")
        if ktore is not None:
            if not 1 <= ktore <= len(trafienia):
                raise BladPamieci(f"„{skrot(szukane)}” jest w {len(trafienia)} miejscach; ktore={ktore} nie ma")
            trafienia = [trafienia[ktore - 1]]
        for a, adres, (od, do) in reversed(trafienia):
            v = self.wartosc(a.komorki[adres])
            calosc = v[:od] + nowe + v[do:]
            self.ustaw(a, *adres, calosc)
        miejsca = ", ".join(dict.fromkeys(f"{a.nazwa}!{_adres(*adres)}" for a, adres, _ in trafienia[:6]))
        return f"„{skrot(szukane, 60)}” → „{skrot(nowe, 60)}”: {miejsca}" + (" i dalsze" if len(trafienia) > 6 else "")

    # --- przesuwanie wierszy

    def _przesun(self, ark: Ark, p: Przesuniecie) -> None:
        self._przesuniecia.setdefault(ark.nazwa, []).append(p)
        self.paczka.zmien(ark.sciezka)
        for w in sorted(ark.wiersze, reverse=p.usun is None):
            nowy = p.wiersz(w)
            if nowy == w or nowy is None:
                continue
            r = ark.wiersze.pop(w)
            r.set("r", str(nowy))
            for c in r.iterchildren(_q("c")):
                k = _rozbij(c.get("r"))[1]
                ark.komorki.pop((w, k), None)
                c.set("r", _adres(nowy, k))
                ark.komorki[nowy, k] = c
            ark.wiersze[nowy] = r
        for n in self.sciezki:
            if "worksheets" not in self.sciezki[n]:
                continue
            a = self.arkusz(n)
            for f in a.korzen.iter(_q("f"), f"{{{XM}}}f", _q("formula"), _q("formula1"), _q("formula2")):
                if f.text and (nowa := p.formula(f.text, n, ark.nazwa)) != f.text:
                    f.text = nowa
                    self.paczka.zmien(a.sciezka)
        self._przesun_miejsca(ark.korzen, p)
        ark.scalone = [ark._wymiary(m.get("ref")) for m in ark.korzen.iter(_q("mergeCell"))]
        for typ, sciezka in list(self.paczka.powiazane(ark.sciezka)):
            if sciezka not in self.paczka.nazwy:
                continue
            if typ in ("table", "comments", "threadedComment"):
                self._przesun_miejsca(self.paczka.xml(sciezka), p)
            elif typ == "drawing":
                for el in self.paczka.xml(sciezka).iter("{*}from", "{*}to"):
                    w = el.find("{*}row")
                    if w is not None:
                        w.text = str(p.miejsce(int(w.text) + 1) - 1)
            elif typ == "vmlDrawing":
                self._przesun_dymki(sciezka, p)
        for n in self.paczka.nazwy:
            if re.match(r"xl/(charts|pivotCache)/[^/]+\.xml$", n):
                self._przesun_obce(n, ark.nazwa, p)
        ksiega = self.ksiega()
        for d in ksiega.iter(_q("definedName")):
            if d.text:
                d.text = p.formula(d.text, None, ark.nazwa)

    @staticmethod
    def _przesun_miejsca(korzen: Any, p: Przesuniecie) -> None:
        """Scalenia, filtry, formatowanie warunkowe, listy wyboru, linki, tabele i komentarze jadą za swoimi wierszami."""
        for el in list(korzen.iter()):
            if _nazwa(el) in ("row", "c", "selection", "pane", "sheetView"):
                continue
            for a in ("ref", "sqref"):
                if (v := el.get(a)) and _ODWOLANIE.fullmatch(v.split()[0]):
                    nowe = p.adresy(v, rosnie=_nazwa(el) != "mergeCell")
                    if nowe is not None and not (_nazwa(el) == "mergeCell" and ":" not in nowe):
                        el.set(a, nowe)
                    elif el.getparent() is not None:
                        rodzic = el.getparent()
                        rodzic.remove(el)
                        if rodzic.get("count"):
                            rodzic.set("count", str(len(rodzic)))
                        if not len(rodzic) and _nazwa(rodzic) != "worksheet" and rodzic.getparent() is not None:
                            rodzic.getparent().remove(rodzic)
                        break
            if el.tag == f"{{{XM}}}sqref" and el.text:
                el.text = p.adresy(el.text) or el.text
            if _nazwa(el) == "brk" and _nazwa(el.getparent()) == "rowBreaks" and el.get("id"):
                el.set("id", str(p.wiersz(int(el.get("id"))) or el.get("id")))

    def _przesun_dymki(self, sciezka: str, p: Przesuniecie) -> None:
        def wiersz(n: str) -> str:
            nowy = p.wiersz(int(n) + 1)
            return n if nowy is None else str(nowy - 1)

        def ramka(m: re.Match[str]) -> str:
            c = [x.strip() for x in m[2].split(",")]
            if len(c) == 8:
                c[2], c[6] = wiersz(c[2]), wiersz(c[6])
            return m[1] + ", ".join(c) + m[3]

        from openkamil.oznaczenia_arkusza import bez_dymkow

        t = bez_dymkow(self.paczka.dane(sciezka).decode("utf-8", "replace"), p.usuniety)
        t = re.sub(r"(<x:Row>)\s*(\d+)\s*(</x:Row>)", lambda m: m[1] + wiersz(m[2]) + m[3], t)
        t = re.sub(r"(<x:Anchor>)([^<]*)(</x:Anchor>)", ramka, t)
        self.paczka.podmien(sciezka, t.encode("utf-8"))

    def _przesun_obce(self, sciezka: str, arkusz: str, p: Przesuniecie) -> None:
        korzen = self.paczka.xml(sciezka, zmiana=False)
        zmiana = False
        for el in korzen.iter("{*}f"):
            if el.text and (nowa := p.formula(el.text, None, arkusz)) != el.text:
                el.text, zmiana = nowa, True
        for el in korzen.iter("{*}worksheetSource"):
            if (el.get("sheet") or "").casefold() == arkusz.casefold() and el.get("ref"):
                el.set("ref", p.adresy(el.get("ref")) or el.get("ref"))
                zmiana = True
        if zmiana:
            self.paczka.zmien(sciezka)

    # --- zapis

    def zapisz(self, cel: Path) -> None:
        self.nowe_kolumny()
        for a in self._arkusze.values():
            if (
                a.sciezka in self.paczka.zmienione
                and (wymiar := a.korzen.find(_q("dimension"))) is not None
                and a.komorki
            ):
                w, k = [x[0] for x in a.komorki], [x[1] for x in a.komorki]
                wymiar.set("ref", f"{_adres(min(w), min(k))}:{_adres(max(w), max(k))}")
        # Kolejność liczenia sprzed zmiany mogłaby wskazywać komórki bez formuł; Excel zrobi ją od nowa.
        self.paczka.usun_czesc("xl/calcChain.xml")
        ksiega = self.ksiega()
        licz = ksiega.find(_q("calcPr"))
        if licz is None:
            licz = etree.Element(_q("calcPr"))
            przed = next((x for x in ksiega if _nazwa(x) in _PO_CALCPR), None)
            if przed is None:
                ksiega.append(licz)
            else:
                przed.addprevious(licz)
        licz.set("fullCalcOnLoad", "1")
        self.paczka.zapisz(cel)


_PO_CALCPR = (
    "oleSize", "customWorkbookViews", "pivotCaches", "smartTagPr", "smartTagTypes", "webPublishing",
    "fileRecoveryPr", "webPublishObjects", "extLst",
)  # fmt: skip


def _pokaz(v: Any) -> str:
    if v is None or v == "":
        return "puste"
    if isinstance(v, bool):
        return "PRAWDA" if v else "FAŁSZ"
    if isinstance(v, float):
        v = f"{v:.10g}"
    return skrot(str(v), 60)


def _pola(z: dict) -> set[str]:
    pola = {k for k, v in z.items() if v is not None and k not in ("arkusz", "ktore")}
    # Puste „wartosc” przy samym adresie to prośba o wyczyszczenie, a nie pole, którego nikt nie podał.
    return pola | {"wartosc"} if pola == {"komorki"} and "wartosc" in z else pola


def zmien(plik: Path, cel: Path, zmiany: list[dict]) -> tuple[list[str], list[str]]:
    """Zrób zmiany po kolei i zapisz do `cel`. Zwraca opisy zmian i uwagi. Gdy któraś się nie uda, pliku nie ma."""
    opisy, s = zrob(plik, cel, zmiany)
    return opisy, s.uwagi


def zrob(
    plik: Path, cel: Path, zmiany: list[dict], *, od: int = 1, zapis_kolumn: bool = True
) -> tuple[list[str], Skoroszyt]:
    """Zmiany i skoroszyt po nich. `od`: numer pierwszej zmiany w błędach; `zapis_kolumn`: liczba i data w kolumnie z
    tekstem dostaje jej zapis."""
    try:
        s = Skoroszyt(plik)
    except zipfile.BadZipFile as e:
        raise BladPamieci(f"{plik.name}: tego pliku nie da się otworzyć jako Excel (uszkodzony albo z hasłem)") from e
    s.zapis_kolumn = zapis_kolumn
    with s.paczka:
        opisy = []
        for i, z in enumerate(zmiany, od):
            try:
                opisy.append(_jedna(s, z))
            except BladPamieci as e:
                raise BladPamieci(
                    f"zmiana {i}: {e}. Pliku nie zapisałem, popraw tę zmianę i podaj wszystkie jeszcze raz"
                ) from e
        s.zapisz(cel)
        return opisy, s


def _miejsce(s: Skoroszyt, z: dict) -> tuple[Ark, str]:
    """Arkusz i adres. Arkusz może stać też w adresie, jak w formule: „Podsumowanie!B1” albo „'Dane 2026'!B1”."""
    w_adresie, _, adres = str(z["komorki"]).strip().rpartition("!")
    w_adresie = w_adresie.strip().removeprefix("'").removesuffix("'").replace("''", "'")
    osobno = (z.get("arkusz") or "").strip()
    if w_adresie and osobno and w_adresie.casefold() != osobno.casefold():
        raise BladPamieci(f"arkusz to „{osobno}”, a w adresie komórki stoi „{w_adresie}”. Podaj jeden")
    return s.arkusz(w_adresie or osobno), adres


def _jedna(s: Skoroszyt, z: dict) -> str:
    from openkamil import oznaczenia_arkusza

    pola = _pola(z)
    if pola & {"kolor", "komentarz"} and any(
        pola - {"kolor", "komentarz"} == x
        for x in ({"znajdz"}, {"komorki"}, {"wiersze_gdzie"}, {"komorki", "wiersze_gdzie"})
    ):
        return oznaczenia_arkusza.oznacz(s, z)
    if "wiersze_gdzie" in pola:
        ark, adres = _miejsce(s, z) if "komorki" in pola else (s.arkusz(z.get("arkusz")), "")
        match sorted(pola - {"wiersze_gdzie"}):
            case ["komorki"] if "wartosc" in z:
                return s.wpisz(ark, adres, None, oznaczenia_arkusza.Wybor(s, ark, z["wiersze_gdzie"]))
            case ["komorki", "wartosc"]:
                return s.wpisz(ark, adres, z["wartosc"], oznaczenia_arkusza.Wybor(s, ark, z["wiersze_gdzie"]))
            case ["komorki", "przelicz"]:
                wybor = oznaczenia_arkusza.Wybor(s, ark, z["wiersze_gdzie"])
                return s.przelicz(ark, adres, str(z["przelicz"]), wybor)
            case ["usun"]:
                return s.usun_wybrane(ark, oznaczenia_arkusza.Wybor(s, ark, z["wiersze_gdzie"]))
    match sorted(pola):
        case ["komorki", "wartosc"]:
            return s.wpisz(*_miejsce(s, z), z["wartosc"])
        case ["komorki", "przelicz"]:
            return s.przelicz(*_miejsce(s, z), str(z["przelicz"]))
        case ["wiersze"] | ["po", "wiersze"]:
            return s.dopisz(s.arkusz(z.get("arkusz")), z.get("po"), z["wiersze"])
        case ["usun"]:
            return s.usun(s.arkusz(z.get("arkusz")), str(z["usun"]))
        case ["zamien", "znajdz"]:
            ark = s.arkusz(z["arkusz"]) if (z.get("arkusz") or "").strip() else None
            return s.podmien(ark, str(z["znajdz"]), str(z["zamien"]), z.get("ktore"))
        case ["recenzje"]:
            if z["recenzje"] == "usun_komentarze":
                return oznaczenia_arkusza.usun_komentarze(s, z.get("arkusz"))
            raise BladPamieci("w Excelu z recenzji da się tylko usunąć komentarze: usun_komentarze")
    raise BladPamieci(
        "w Excelu jedna zmiana to: komorki i wartosc, komorki i przelicz, wiersze (i po), usun, znajdz i zamien albo "
        "kolor lub komentarz (z komorki, znajdz albo wiersze_gdzie). Z wiersze_gdzie zmiana dotyczy tylko pasujących "
        f"wierszy: razem z komorki albo z usun; podane pola: {', '.join(sorted(pola)) or 'żadne'}"
    )
