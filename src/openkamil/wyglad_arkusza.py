"""To, co człowiek widzi w Excelu poza wartościami: kolory, komentarze, ukryte wiersze, filtr, scalenia, pola tekstowe.

„Zsumuj te na żółto”, „popraw według komentarzy” i „czemu mi wychodzi inaczej” (bo filtr chowa połowę wierszy) nie mają
odpowiedzi w samych wartościach. Arkusz czytamy strumieniem, bez wczytywania całego do pamięci.
"""

from __future__ import annotations

import colorsys
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil import obrazy_w_tresci
from openkamil.oznaczenia import nazwa_koloru
from openkamil.tresc_word import _a, _dziecko, _n, _odnosniki
from openkamil.zmiany_wspolne import Paczka, skrot

log = logging.getLogger(__name__)

MAX_MIEJSC = 25  # tyle zakresów jednego koloru wypisujemy
MAX_WPISOW = 60  # komentarze, pola tekstowe
MAX_LINKOW = 20
MAX_PROSTOKATOW = 5000
OSTATNIA_KOLUMNA = 16384

# --- kolory ------------------------------------------------------------------------------------------------------------


class _Kolory:
    """Kolor z zapisu Excela: wprost, z palety motywu (z rozjaśnieniem) albo ze starej palety numerów."""

    def __init__(self, motyw: Any) -> None:
        schemat = next((x for x in motyw.iter() if _n(x) == "clrScheme"), ()) if motyw is not None else ()
        lista = [next((_a(k, "lastClr") or _a(k, "val") for k in x), "") for x in schemat]
        # W pliku ciemny jest przed jasnym, w numeracji kolorów odwrotnie.
        self.motyw = [lista[1], lista[0], lista[3], lista[2], *lista[4:]] if len(lista) >= 4 else []

    def rgb(self, el: Any) -> str:
        if el is None or el.get("auto"):
            return ""
        if el.get("rgb"):
            wynik = el.get("rgb")[-6:]
        elif el.get("theme"):
            nr = int(el.get("theme"))
            wynik = self.motyw[nr] if nr < len(self.motyw) else ""
        elif el.get("indexed"):
            from openpyxl.styles.colors import COLOR_INDEX

            nr = int(el.get("indexed"))
            wynik = COLOR_INDEX[nr][-6:] if nr < len(COLOR_INDEX) else ""
        else:
            return ""
        odcien = float(el.get("tint") or 0)
        if odcien and re.fullmatch(r"[0-9A-Fa-f]{6}", wynik):
            h, j, n = colorsys.rgb_to_hls(*(int(wynik[i : i + 2], 16) / 255 for i in (0, 2, 4)))
            j = j * (1 + odcien) if odcien < 0 else j * (1 - odcien) + odcien
            wynik = "".join(f"{round(x * 255):02X}" for x in colorsys.hls_to_rgb(h, j, n))
        return wynik

    def tlo(self, fill: Any) -> str:
        wzor = _dziecko(fill, "patternFill")
        if wzor is not None:
            rodzaj = wzor.get("patternType")
            if rodzaj in ("none", "gray125"):
                return ""
            # W regułach (dxf) kolor jest w tle i bez rodzaju wzoru, w zwykłej komórce na wierzchu.
            kolejnosc = ("fgColor", "bgColor") if rodzaj else ("bgColor", "fgColor")
            return next((k for n in kolejnosc if (k := nazwa_koloru(self.rgb(_dziecko(wzor, n))))), "")
        return nazwa_koloru(self.rgb(_dziecko(fill, "gradientFill", "stop", "color")))

    def litery(self, font: Any) -> str:
        kolor = _dziecko(font, "color")
        if kolor is None or kolor.get("theme") in ("0", "1", "10", "11"):  # zwykły tekst i linki
            return ""
        nazwa = nazwa_koloru(self.rgb(kolor))
        if (
            not nazwa
            or nazwa.endswith(("czarny", "szary"))
            or (nazwa == "niebieski" and _dziecko(font, "u") is not None)
        ):
            return ""
        return f"litery: {nazwa}"


_WALUTA = re.compile(r"\[\$([^\]\-]+)[^\]]*\]|(zł|PLN|€|EUR|USD|£|GBP|CHF|Kč|CZK|₴|UAH|\$)")
_TA_SAMA = {"PLN": "zł", "EUR": "€", "USD": "$", "GBP": "£", "CZK": "Kč", "UAH": "₴"}


def _z_formatu(kod: str) -> str:
    kod = re.sub(r"\[\$-[^\]]*\]", "", kod).partition(";")[0]
    if m := _WALUTA.search(kod):
        znak = (m[1] or m[2]).strip()
        return f"waluta {_TA_SAMA.get(znak, znak)}"
    return "procent" if "%" in kod else ""


# --- zakresy -----------------------------------------------------------------------------------------------------------


@dataclass
class _Zakresy:
    """Komórki jednej cechy jako prostokąty, składane wiersz po wierszu."""

    gotowe: list[list[int]] = field(default_factory=list)  # [wiersz od, kolumna od, wiersz do, kolumna do]
    _otwarte: dict[tuple[int, int], list[int]] = field(default_factory=dict)

    def dodaj(self, wiersz: int, kolumny: list[tuple[int, int]]) -> None:
        nowe = {}
        for od, do in kolumny:
            p = self._otwarte.get((od, do))
            if p is not None and p[2] == wiersz - 1:
                p[2] = wiersz
            elif len(self.gotowe) < MAX_PROSTOKATOW:
                p = [wiersz, od, wiersz, do]
                self.gotowe.append(p)
            else:
                continue
            nowe[od, do] = p
        self._otwarte = nowe

    def przytnij(self, wiersz: int, kolumna: int) -> None:
        self.gotowe = [
            [a, b, min(c, wiersz), min(d, kolumna)] for a, b, c, d in self.gotowe if a <= wiersz and b <= kolumna
        ]


def _adres(p: list[int]) -> str:
    from openpyxl.utils import get_column_letter as litera

    a, b, c, d = p
    poczatek, koniec = f"{litera(b)}{a}", f"{litera(d)}{c}"
    return poczatek if poczatek == koniec else f"{poczatek}:{koniec}"


def _wypisz(p: list[list[int]]) -> str:
    reszta = f" i {len(p) - MAX_MIEJSC} innych miejsc" if len(p) > MAX_MIEJSC else ""
    return ", ".join(map(_adres, p[:MAX_MIEJSC])) + reszta


def _ciagi(n: list[int]) -> list[tuple[int, int]]:
    wynik: list[tuple[int, int]] = []
    for i in n:
        if wynik and i == wynik[-1][1] + 1:
            wynik[-1] = (wynik[-1][0], i)
        else:
            wynik.append((i, i))
    return wynik


def _kolumna(adres: bytes) -> int:
    n = 0
    for z in adres:
        if z < 65:  # cyfra: koniec liter
            break
        n = n * 26 + z - 64
    return n


# --- arkusz ------------------------------------------------------------------------------------------------------------


@dataclass
class Wyglad:
    ukryty: bool = False
    miejsca: dict[str, _Zakresy] = field(default_factory=dict)  # cecha -> gdzie
    kolory_wierszy: dict[int, dict[str, int]] = field(default_factory=dict)  # wiersz -> kolor -> pierwsza kolumna
    ukryte_wiersze: list[int] = field(default_factory=list)
    ukryte_kolumny: list[tuple[int, int]] = field(default_factory=list)
    filtry: list[str] = field(default_factory=list)
    scalone: list[str] = field(default_factory=list)
    komentarze: list[str] = field(default_factory=list)
    ramki: list[str] = field(default_factory=list)
    linki: list[str] = field(default_factory=list)
    wybor: list[str] = field(default_factory=list)
    reguly: list[str] = field(default_factory=list)
    wykresy: int = 0
    obrazy: int = 0
    obrazki: list[tuple[str, str, tuple[float, ...]]] = field(default_factory=list)  # komórka, część pliku, wycięcie
    ostatnia: tuple[int, int] = (0, 0)  # ostatni wiersz i kolumna z wartością

    def kolory(self, wiersz: int) -> str:
        """Kolory wiersza po przecinku, bez tych, które są tylko na prawo od danych."""
        return ", ".join(k for k, od in self.kolory_wierszy.get(wiersz, {}).items() if od <= self.ostatnia[1])

    def opis(self) -> list[str]:
        linie = []

        def lista(tytul: str, co: list[str], ile: int = MAX_WPISOW, lacznik: str = "; ") -> None:
            if co:
                reszta = f"{lacznik}i {len(co) - ile} innych" if len(co) > ile else ""
                linie.append(f"{tytul}{lacznik.join(co[:ile])}{reszta}")

        if self.ukryte_wiersze:
            n = [str(a) if a == b else f"{a}-{b}" for a, b in _ciagi(self.ukryte_wiersze)]
            lista(f"Ukryte wiersze (człowiek ich nie widzi, razem {len(self.ukryte_wiersze)}): ", n, 40, ", ")
        lista("Włączony filtr: ", self.filtry)
        kolumny = [_adres([1, a, 1, b]).replace("1", "") for a, b in self.ukryte_kolumny]
        lista("Ukryte kolumny: ", kolumny, 40, ", ")
        cechy = {k: _wypisz(z.gotowe) for k, z in self.miejsca.items() if z.gotowe}
        lista("Kolor tła: ", [f"{k} {m}" for k, m in cechy.items() if _jest_kolorem(k)])
        lista("Kolor liter: ", [f"{k[8:]} {m}" for k, m in cechy.items() if k.startswith("litery: ")])
        lista("Kolor z reguły (przy komórkach go nie widać, sprawdź warunek): ", self.reguly, 15)
        lista("Przekreślone: ", [m for k, m in cechy.items() if k == "przekreślone"])
        lista("Waluta z formatu komórek: ", [f"{k[7:]} {m}" for k, m in cechy.items() if k.startswith("waluta ")])
        lista("W procentach (0,23 widać jako 23%): ", [m for k, m in cechy.items() if k == "procent"])
        lista("Scalone w pionie (wartość z góry dotyczy wszystkich tych wierszy): ", self.scalone, 40, ", ")
        lista("Lista wyboru: ", self.wybor, 15)
        lista("Linki: ", self.linki, MAX_LINKOW)
        lista("Komentarze:\n- ", self.komentarze, lacznik="\n- ")
        lista("Pola tekstowe na arkuszu:\n- ", self.ramki, lacznik="\n- ")
        if self.wykresy or self.obrazy:
            co = [f"{n}: {ile}" for n, ile in (("wykresy", self.wykresy), ("obrazy", self.obrazy)) if ile]
            linie.append(f"Na arkuszu są też {', '.join(co)} (zobaczysz je przez plik_podglad)")
        return linie


def _jest_kolorem(k: str) -> bool:
    return k not in ("przekreślone", "procent") and not k.startswith(("litery: ", "waluta "))


class _Style:
    """Numer stylu komórki -> co z niego widać."""

    def __init__(self, style: Any, kolory: _Kolory) -> None:
        czesci = {_n(x): list(x) for x in style} if style is not None else {}
        tla = [kolory.tlo(x) for x in czesci.get("fills", [])]
        litery = [kolory.litery(x) for x in czesci.get("fonts", [])]
        skreslone = [self._skreslony(x) for x in czesci.get("fonts", [])]
        formaty = {x.get("numFmtId"): _z_formatu(x.get("formatCode") or "") for x in czesci.get("numFmts", [])}
        formaty |= {"9": "procent", "10": "procent"}
        self.cechy: dict[bytes, tuple[str, ...]] = {}
        for i, xf in enumerate(czesci.get("cellXfs", [])):
            tlo, font = int(xf.get("fillId") or 0), int(xf.get("fontId") or 0)
            cechy = (
                tla[tlo] if tlo < len(tla) else "",
                litery[font] if font < len(litery) else "",
                "przekreślone" if font < len(skreslone) and skreslone[font] else "",
                formaty.get(xf.get("numFmtId"), ""),
            )
            if any(cechy):
                self.cechy[str(i).encode()] = tuple(c for c in cechy if c)
        self.reguly = [self._regula(x, kolory) for x in czesci.get("dxfs", [])]

    @staticmethod
    def _skreslony(font: Any) -> bool:
        x = _dziecko(font, "strike")
        return x is not None and x.get("val") not in ("0", "false")

    @staticmethod
    def _regula(dxf: Any, kolory: _Kolory) -> str:
        tlo, font = _dziecko(dxf, "fill"), _dziecko(dxf, "font")
        return (kolory.tlo(tlo) if tlo is not None else "") or (kolory.litery(font) if font is not None else "")


_ZNACZNIK = re.compile(rb"<(?:\w+:)?(row|c)\b([^>]*)>(</)?")  # na końcu znak, że element jest pusty
_POLE = re.compile(rb'(?<![\w:])(r|s|hidden|customFormat)="([^"]*)"')
_DANE = re.compile(rb"<((?:\w+:)?)sheetData\b[^>]*>")
_TAK = (b"1", b"true")


def _kawalki(f: Any) -> Iterator[bytes]:
    while k := f.read(1 << 20):
        yield k


def _wiersze(w: Wyglad, style: _Style, znaczniki: Iterator[tuple[bytes, bytes, bytes]]) -> None:
    nr = kolumna = 0
    cechy_wiersza: dict[str, list[int]] = {}
    styl_wiersza: tuple[str, ...] = ()
    pusty = True
    wiersz_do = kolumna_do = 0

    def zamknij() -> None:
        if pusty and styl_wiersza:  # cały wiersz pokolorowany bez ani jednej komórki
            zakresy = {c: [(1, OSTATNIA_KOLUMNA)] for c in styl_wiersza}
        else:
            zakresy = {c: _ciagi(k) for c, k in cechy_wiersza.items()}
        for c, ciagi in zakresy.items():
            w.miejsca.setdefault(c, _Zakresy()).dodaj(nr, ciagi)
            if _jest_kolorem(c) or c.startswith("litery: ") or c == "przekreślone":
                w.kolory_wierszy.setdefault(nr, {})[c] = ciagi[0][0]

    for nazwa, pola, zamkniety in znaczniki:
        a = dict(_POLE.findall(pola))
        if nazwa == b"row":
            if nr:
                zamknij()
            nr = int(a[b"r"]) if b"r" in a else nr + 1
            kolumna, cechy_wiersza, pusty = 0, {}, True
            styl_wiersza = style.cechy.get(a.get(b"s", b""), ()) if a.get(b"customFormat") in _TAK else ()
            if a.get(b"hidden") in _TAK:
                w.ukryte_wiersze.append(nr)
            continue
        kolumna = _kolumna(a[b"r"]) if b"r" in a else kolumna + 1
        pusty = False
        if not zamkniety and not pola.endswith(b"/"):  # komórka z wartością
            wiersz_do, kolumna_do = nr, max(kolumna_do, kolumna)
        for c in style.cechy.get(a.get(b"s", b""), ()):
            cechy_wiersza.setdefault(c, []).append(kolumna)
    if nr:
        zamknij()
    w.ostatnia = (wiersz_do, kolumna_do)
    if kolumna_do:
        for z in w.miejsca.values():
            z.przytnij(wiersz_do, kolumna_do)
        w.ukryte_wiersze = [n for n in w.ukryte_wiersze if n <= wiersz_do]


def _strumien(f: Any, w: Wyglad, style: _Style) -> bytes:
    """Przechodzi przez dane arkusza; oddaje resztę pliku (wszystko poza wierszami) jako mały XML."""
    poczatek, kawalki = b"", _kawalki(f)
    for k in kawalki:
        poczatek += k
        if m := _DANE.search(poczatek):
            break
    else:
        return poczatek
    przed, reszta = poczatek[: m.start()], poczatek[m.end() :]
    if m[0].endswith(b"/>"):
        return przed + reszta + b"".join(kawalki)
    koniec, po = b"</" + m[1] + b"sheetData>", b""

    def znaczniki() -> Iterator[tuple[bytes, bytes, bytes]]:
        nonlocal po
        bufor = reszta
        while True:
            if (i := bufor.find(koniec)) >= 0:
                po = bufor[i + len(koniec) :]
                yield from _ZNACZNIK.findall(bufor[:i])
                return
            # Ostatnia komórka czeka na następny kawałek: mogła się nie zmieścić cała.
            ciecie = max(bufor.rfind(b"<" + m[1] + x) for x in (b"c ", b"row"))
            yield from _ZNACZNIK.findall(bufor[:ciecie] if ciecie >= 0 else b"")
            nowy = next(kawalki, None)
            if nowy is None:
                return
            bufor = (bufor[ciecie:] if ciecie >= 0 else bufor) + nowy

    _wiersze(w, style, znaczniki())
    return przed + po + b"".join(kawalki)


_POROWNANIA = {
    "greaterThan": "większe niż",
    "greaterThanOrEqual": "co najmniej",
    "lessThan": "mniejsze niż",
    "lessThanOrEqual": "najwyżej",
    "equal": "równe",
    "notEqual": "inne niż",
    "between": "między",
    "notBetween": "poza",
}


def _regula(r: Any, kolory: list[str]) -> str:
    wzory = [x.text or "" for x in r if _n(x) == "formula"]
    rodzaj = r.get("type") or ""
    warunek = {
        "cellIs": f"{_POROWNANIA.get(r.get('operator') or '', r.get('operator') or '')} {' i '.join(wzory)}",
        "containsText": f"zawiera „{r.get('text')}”",
        "notContainsText": f"nie zawiera „{r.get('text')}”",
        "beginsWith": f"zaczyna się od „{r.get('text')}”",
        "endsWith": f"kończy się na „{r.get('text')}”",
        "duplicateValues": "powtórzone",
        "uniqueValues": "niepowtórzone",
        "top10": f"{'najmniejsze' if r.get('bottom') else 'największe'} {r.get('rank')}{'%' if r.get('percent') else ''}",
        "aboveAverage": "poniżej średniej" if r.get("aboveAverage") == "0" else "powyżej średniej",
        "timePeriod": f"data: {r.get('timePeriod')}",
        "containsBlanks": "puste",
        "notContainsBlanks": "niepuste",
        "colorScale": "skala kolorów według wartości",
        "dataBar": "paski według wartości",
        "iconSet": "ikony według wartości",
    }.get(rodzaj, " i ".join(wzory))
    nr = r.get("dxfId")
    kolor = kolory[int(nr)] if nr and int(nr) < len(kolory) else ""
    return skrot(warunek, 120) + (f" → {kolor}" if kolor else "")


def _filtr(el: Any) -> list[str]:
    from openpyxl.utils import get_column_letter, range_boundaries

    try:
        pierwsza = range_boundaries(el.get("ref") or "A1")[0] or 1
    except ValueError:
        return []
    wynik = []
    for k in el:
        if _n(k) != "filterColumn":
            continue
        warunki = []
        for f in k.iter():
            if _n(f) == "filters" and f.get("blank") in ("1", "true"):
                warunki.append("(puste)")
            elif _n(f) == "filter":
                warunki.append(f"„{skrot(f.get('val') or '', 40)}”")
            elif _n(f) == "customFilter":
                warunki.append(f"{_POROWNANIA.get(f.get('operator') or 'equal', '')} „{skrot(f.get('val') or '', 40)}”")
            elif _n(f) == "dateGroupItem":
                warunki.append("-".join(x.zfill(2) for n in ("year", "month", "day") if (x := f.get(n))))
            elif _n(f) in ("colorFilter", "dynamicFilter", "top10", "iconFilter"):
                warunki.append(
                    {"colorFilter": "według koloru", "top10": "skrajne wartości"}.get(_n(f), "według reguły")
                )
        reszta = f" i {len(warunki) - 12} innych" if len(warunki) > 12 else ""
        if warunki:
            wynik.append(
                f"kolumna {get_column_letter(pierwsza + int(k.get('colId') or 0))}: {', '.join(warunki[:12])}{reszta}"
            )
    return wynik


def _reszta(w: Wyglad, xml: bytes, kolory: list[str], linki: dict[str, str]) -> None:
    """Wszystko, co arkusz trzyma poza wierszami."""
    from openpyxl.utils import range_boundaries

    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    for el in etree.fromstring(xml, parser):
        nazwa = _n(el)
        if nazwa == "cols":
            w.ukryte_kolumny = [
                (int(k.get("min")), min(int(k.get("max")), max(w.ostatnia[1], int(k.get("min")))))
                for k in el
                if k.get("hidden") in ("1", "true") and int(k.get("min")) <= max(w.ostatnia[1], 1)
            ]
        elif nazwa == "autoFilter":
            w.filtry += _filtr(el)
        elif nazwa == "mergeCells":
            for k in el:
                _, a, _, b = range_boundaries(k.get("ref"))
                if b and a and b > a and a <= w.ostatnia[0]:
                    w.scalone.append(k.get("ref"))
        elif nazwa == "conditionalFormatting":
            w.reguly += [f"{el.get('sqref')} {_regula(r, kolory)}" for r in el if _n(r) == "cfRule"]
        elif nazwa == "dataValidations":
            for k in el:
                wzor = "".join(x.text or "" for x in k if _n(x) == "formula1")
                if k.get("type") == "list" and wzor:
                    w.wybor.append(f"{k.get('sqref')}: {skrot(wzor.strip(chr(34)), 200)}")
        elif nazwa == "hyperlinks":
            for k in el:
                cel = linki.get(_a(k, "id"), "")
                if cel and not cel.startswith("mailto:"):
                    w.linki.append(f"{k.get('ref')} {skrot(cel, 200)}")


def _lista(el: Any, nazwa: str) -> list[Any]:
    x = _dziecko(el, nazwa)
    return [] if x is None else list(x)


def _tekst(el: Any) -> str:
    """Tekst z kawałków, akapit od akapitu odstępem; bez podpowiedzi wymowy."""
    czesci = []
    for x in el.iter() if el is not None else ():
        if _n(x) == "t" and not any(_n(r) == "rPh" for r in x.iterancestors()):
            czesci.append(x.text or "")
        elif _n(x) == "p":
            czesci.append(" ")
    return " ".join("".join(czesci).split())


def _komentarze(z: Paczka, czesci: dict[str, list[str]], osoby: dict[str, str]) -> list[str]:
    wynik: list[str] = []
    w_watkach: set[str] = set()
    for czesc in czesci.get("threadedComment", []):
        for k in z.xml(czesc, zmiana=False):
            autor = osoby.get(k.get("personId") or "", "")
            tresc = " ".join((" ".join(x.text or "" for x in k if _n(x) == "text")).split())
            stan = ", załatwione" if k.get("done") in ("1", "true") else ""
            odp = "odpowiedź, " if k.get("parentId") else ""
            w_watkach.add(k.get("ref") or "")
            wynik.append(f"{k.get('ref')} ({odp}{autor or 'bez podpisu'}{stan}): {skrot(tresc, 500)}")
    for czesc in czesci.get("comments", []):
        drzewo = z.xml(czesc, zmiana=False)
        autorzy = [x.text or "" for x in _lista(drzewo, "authors")]
        for k in _lista(drzewo, "commentList"):
            if k.get("ref") in w_watkach:  # ten sam wątek zapisany drugi raz dla starszego Excela
                continue
            nr = int(k.get("authorId") or 0)
            autor = autorzy[nr] if nr < len(autorzy) else ""
            tresc = _tekst(_dziecko(k, "text"))
            tresc = tresc.removeprefix(f"{autor}:").strip() if autor else tresc
            wynik.append(f"{k.get('ref')}{f' ({autor})' if autor else ''}: {skrot(tresc, 500)}")
    return wynik


def _rysunki(z: Paczka, czesci: list[str], w: Wyglad) -> None:
    for czesc in czesci:
        podpiete = _odnosniki(z, czesc)
        for kotwica in z.xml(czesc, zmiana=False):
            od = _dziecko(kotwica, "from")
            wiersz, kolumna = (
                int((_dziecko(od, n).text if _dziecko(od, n) is not None else 0) or 0) for n in ("row", "col")
            )
            for x in kotwica.iter():
                if _n(x) == "sp" and (t := _tekst(_dziecko(x, "txBody"))):
                    w.ramki.append(f"przy {_adres([wiersz + 1, kolumna + 1] * 2)}: {skrot(t, 500)}")
                elif _n(x) == "graphicFrame":
                    w.wykresy += 1
                elif _n(x) == "pic":
                    w.obrazy += 1
                elif (o := obrazy_w_tresci.z_xml(x)) and o[0] in podpiete:
                    w.obrazki.append((_adres([wiersz + 1, kolumna + 1] * 2), podpiete[o[0]][1], o[1]))


def _zewnetrzne(z: Paczka, czesc: str) -> dict[str, str]:
    folder, _, nazwa = czesc.rpartition("/")
    rel = f"{folder}/_rels/{nazwa}.rels"
    if rel not in z.nazwy:
        return {}
    return {r.get("Id"): r.get("Target", "") for r in z.xml(rel, zmiana=False) if r.get("TargetMode") == "External"}


def czytaj(plik: Path) -> dict[str, Wyglad]:
    """Nazwa arkusza -> co na nim widać. Plik o nietypowej budowie daje mniej, a nie błąd: wartości i tak są w treści."""
    wynik: dict[str, Wyglad] = {}
    try:
        with Paczka(plik) as z:
            skoroszyt = next((c for r, c in _odnosniki(z, "").values() if r == "officeDocument"), "xl/workbook.xml")
            czesci = _odnosniki(z, skoroszyt)
            z_rodzaju = {r: c for r, c in czesci.values()}

            def drzewo(rodzaj: str) -> Any:
                return z.xml(z_rodzaju[rodzaj], zmiana=False) if rodzaj in z_rodzaju else None

            style = _Style(drzewo("styles"), _Kolory(drzewo("theme")))
            ludzie = drzewo("person")
            osoby = {x.get("id"): x.get("displayName") or "" for x in ludzie} if ludzie is not None else {}
            for ark in _lista(z.xml(skoroszyt, zmiana=False), "sheets"):
                rodzaj, czesc = czesci.get(_a(ark, "id"), ("", ""))
                if rodzaj != "worksheet":
                    continue
                w = wynik[ark.get("name") or ""] = Wyglad(ukryty=ark.get("state") in ("hidden", "veryHidden"))
                try:
                    _arkusz(z, czesc, w, style, osoby)
                except Exception:  # jedna dziwna część nie zabiera reszty
                    log.exception("wygląd arkusza")
    except Exception:  # treść arkusza czyta kto inny i to on powie, że plik jest uszkodzony
        log.exception("wygląd skoroszytu")
    return wynik


def _arkusz(z: Paczka, czesc: str, w: Wyglad, style: _Style, osoby: dict[str, str]) -> None:
    with z.z.open(czesc) as f:
        reszta = _strumien(f, w, style)
    _reszta(w, reszta, style.reguly, _zewnetrzne(z, czesc))
    obok: dict[str, list[str]] = {}
    for rodzaj, cel in _odnosniki(z, czesc).values():
        obok.setdefault(rodzaj, []).append(cel)
    for tabela in obok.get("table", []):
        for el in z.xml(tabela, zmiana=False):
            if _n(el) == "autoFilter":
                w.filtry += _filtr(el)
    w.komentarze = _komentarze(z, obok, osoby)
    _rysunki(z, obok.get("drawing", []), w)
