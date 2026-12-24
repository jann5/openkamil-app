"""Cała treść dokumentu Word jako tekst: to, co człowiek widzi po otwarciu pliku.

Poza akapitami i tabelami są tu numery, które Word nadaje sam („§ 5”, „1.2.”), tekst dopisany i skreślony w recenzji,
komentarze, przypisy, ramki, pola formularza oraz nagłówek i stopka strony. Bez tego umowa odesłana z poprawkami
wyglądałaby na dokument z dziurami: „Kara wynosi  netto”.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil import obrazy_w_tresci
from openkamil.oznaczenia import nazwa_koloru
from openkamil.zmiany_wspolne import Paczka, skrot

MAX_GLEBOKO = 20  # tabela w tabeli, pole w polu: dalej nie schodzimy
MAX_ZAZNACZEN = 40
_DOPISANE = {"ins": "dopisane", "moveTo": "przeniesione tutaj"}
_SKRESLONE = {"del": "skreślone", "moveFrom": "przeniesione stąd"}


@dataclass(frozen=True)
class Akapit:
    tekst: str
    numer: str = ""  # nadany przez Worda, np. „§ 5” albo „a)”; „-” przy punktorze


@dataclass(frozen=True)
class Tabela:
    wiersze: list[list[str]]


@dataclass(frozen=True)
class Komentarz:
    nr: int
    autor: str
    do: str
    tekst: str


@dataclass
class Tresc:
    bloki: list[Akapit | Tabela] = field(default_factory=list)
    przypisy: list[tuple[str, str]] = field(default_factory=list)
    naglowki: list[str] = field(default_factory=list)
    stopki: list[str] = field(default_factory=list)
    komentarze: list[Komentarz] = field(default_factory=list)
    zaznaczone: list[tuple[str, str]] = field(default_factory=list)  # (kolor, tekst)
    zmiany: dict[str, int] = field(default_factory=dict)  # rodzaj -> ile miejsc w recenzji
    autorzy: list[str] = field(default_factory=list)


def _n(el: Any) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _a(el: Any, nazwa: str) -> str:
    """Atrybut po samej nazwie: plik zapisany jako „ścisły” Open XML ma inne przestrzenie nazw."""
    return next((v for k, v in el.attrib.items() if etree.QName(k).localname == nazwa), "")


def _dziecko(el: Any, *droga: str) -> Any:
    for nazwa in droga:
        if el is None:
            return None
        el = next((x for x in el if _n(x) == nazwa), None)
    return el


def _wartosc(el: Any, *droga: str) -> str:
    x = _dziecko(el, *droga)
    return "" if x is None else _a(x, "val")


def _liczba(t: str, brak: int = 0) -> int:
    try:
        return int(t)
    except ValueError:
        return brak


# --- numery nadawane przez Worda ---------------------------------------------------------------------------------------
def _rzymska(n: int) -> str:
    wynik = ""
    for ile, znak in (
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"),
        (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
    ):  # fmt: skip
        wynik += znak * (n // ile)
        n %= ile
    return wynik


def _litera(n: int) -> str:
    """1 → a, 26 → z, 27 → aa: Word po „z” podwaja literę."""
    return chr(ord("a") + (n - 1) % 26) * ((n - 1) // 26 + 1) if 0 < n <= 260 else str(n)


def _zapis(n: int, format_: str) -> str:
    match format_:
        case "none":
            return ""
        case "upperRoman" | "lowerRoman" if 0 < n < 4000:
            return _rzymska(n) if format_ == "upperRoman" else _rzymska(n).lower()
        case "upperLetter":
            return _litera(n).upper()
        case "lowerLetter":
            return _litera(n)
        case "decimalZero":
            return f"{n:02}"
    return str(n)


@dataclass
class _Poziom:
    od: int = 1
    format: str = "decimal"
    wzor: str = ""
    od_nowa_po: int | None = None  # None: po każdym wyższym poziomie, 0: nigdy
    zwykle: bool = False  # wszystkie numery cyframi arabskimi, także rzymskiego paragrafu w „1.2”


class _Numery:
    """Liczniki list. Listy o wspólnym wzorze liczą dalej, chyba że lista każe zacząć od nowa."""

    def __init__(self, numeracja: Any, style: Any):
        self.wzory: dict[str, dict[int, _Poziom]] = {}
        self.ze_stylu: dict[str, dict[str, int]] = {}  # wzór -> styl akapitu -> poziom
        self.listy: dict[str, tuple[str, dict[int, int], dict[int, _Poziom]]] = {}
        self.stany: dict[str, dict[int, int]] = {}
        self.zaczete: set[tuple[str, int]] = set()
        self.style = {_a(s, "styleId"): s for s in (style if style is not None else ()) if _n(s) == "style"}
        self.domyslny = next(
            (k for k, s in self.style.items() if _a(s, "type") == "paragraph" and _a(s, "default") in ("1", "true")), ""
        )
        odeslania: dict[str, str] = {}
        for el in numeracja if numeracja is not None else ():
            if _n(el) == "abstractNum":
                nr = _a(el, "abstractNumId")
                self.wzory[nr] = {}
                self.ze_stylu[nr] = {}
                if styl := _wartosc(el, "numStyleLink"):
                    odeslania[nr] = styl
                for lvl in el:
                    if _n(lvl) == "lvl":
                        i = _liczba(_a(lvl, "ilvl"))
                        self.wzory[nr][i] = _poziom(lvl)
                        if styl := _wartosc(lvl, "pStyle"):
                            self.ze_stylu[nr][styl] = i
        for el in numeracja if numeracja is not None else ():
            if _n(el) == "num":
                starty, wlasne = {}, {}
                for zm in el:
                    if _n(zm) == "lvlOverride":
                        i = _liczba(_a(zm, "ilvl"))
                        if (lvl := _dziecko(zm, "lvl")) is not None:
                            wlasne[i] = _poziom(lvl)
                        if od := _wartosc(zm, "startOverride"):
                            starty[i] = _liczba(od, 1)
                self.listy[_a(el, "numId")] = (_wartosc(el, "abstractNumId"), starty, wlasne)
        for nr, styl in odeslania.items():  # wzór listy trzymany w stylu
            lista = self._ze_stylu(styl)[0]
            if lista in self.listy and self.listy[lista][0] != nr:
                cel = self.listy[lista][0]
                self.wzory[nr], self.ze_stylu[nr] = self.wzory.get(cel, {}), self.ze_stylu.get(cel, {})

    def _ze_stylu(self, styl: str) -> tuple[str, int | None]:
        """(lista, poziom) ustawione w stylu akapitu albo w stylu, z którego on wynika."""
        poziom: int | None = None
        for _ in range(MAX_GLEBOKO):
            s = self.style.get(styl)
            if s is None:
                break
            if (num := _dziecko(s, "pPr", "numPr")) is not None:
                if poziom is None and (i := _wartosc(num, "ilvl")):
                    poziom = _liczba(i)
                if lista := _wartosc(num, "numId"):
                    return lista, poziom
            styl = _wartosc(s, "basedOn")
        return "", poziom

    def numer(self, p: Any) -> str:
        num = _dziecko(p, "pPr", "numPr")
        lista, i = _wartosc(num, "numId"), _wartosc(num, "ilvl")
        poziom = _liczba(i) if i else None
        styl = _wartosc(p, "pPr", "pStyle") or self.domyslny
        if not lista:
            lista, z_stylu = self._ze_stylu(styl)
            poziom = z_stylu if poziom is None else poziom
        if lista not in self.listy:  # także „0”: numer zdjęty z akapitu
            return ""
        wzor, starty, wlasne = self.listy[lista]
        if poziom is None:
            poziom = self.ze_stylu.get(wzor, {}).get(styl, 0)
        poziomy = self.wzory.get(wzor, {}) | wlasne
        if poziom not in poziomy:
            return ""
        stan = self.stany.setdefault(wzor, {})
        if poziom in starty and (lista, poziom) not in self.zaczete:
            self.zaczete.add((lista, poziom))
            stan.pop(poziom, None)
        stan[poziom] = stan[poziom] + 1 if poziom in stan else starty.get(poziom, poziomy[poziom].od)
        for nizszy in [k for k in stan if k > poziom]:
            po = poziomy[nizszy].od_nowa_po if nizszy in poziomy else None
            if po is None or (po and poziom < po):
                del stan[nizszy]
        opis = poziomy[poziom]
        if opis.format == "bullet":
            return "-"

        def pole(m: re.Match[str]) -> str:
            k = int(m[1]) - 1
            wyzszy = poziomy.get(k, _Poziom())
            return _zapis(stan.get(k, wyzszy.od), "decimal" if opis.zwykle and k != poziom else wyzszy.format)

        return re.sub(r"%([1-9])", pole, opis.wzor).strip()


def _poziom(lvl: Any) -> _Poziom:
    po = _wartosc(lvl, "lvlRestart")
    zwykle = _dziecko(lvl, "isLgl")
    return _Poziom(
        _liczba(_wartosc(lvl, "start"), 1) if _wartosc(lvl, "start") else 0,
        _wartosc(lvl, "numFmt") or "decimal",
        _wartosc(lvl, "lvlText"),
        _liczba(po) if po else None,
        zwykle is not None and _a(zwykle, "val") not in ("0", "false"),
    )


# --- tekst -------------------------------------------------------------------------------------------------------------
class _Czytnik:
    def __init__(self, numery: _Numery, po_zmianach: bool, znak_obrazu: Callable[[Any], str] | None = None):
        self.znak_obrazu = znak_obrazu  # element z obrazem -> znak do tekstu
        self.numery, self.po_zmianach = numery, po_zmianach
        self.t = Tresc()
        self.numery_przypisow: dict[tuple[str, str], int] = {}
        self.numery_komentarzy: dict[str, int] = {}
        self.otwarte: dict[str, list[str]] = {}  # komentarz -> tekst, do którego się odnosi
        self.zakresy: dict[str, str] = {}
        self.kolor = ""  # zakreślacz albo tło liter czytanego kawałka
        self.ciag = ""  # kolor, którym kończy się dotychczasowy tekst akapitu

    def bloki(self, el: Any, gleboko: int = 0) -> Iterator[Akapit | Tabela]:
        """Akapity i tabele po kolei, też te w polach formularza (sdt), spisie treści i zmianach recenzji."""
        if gleboko > MAX_GLEBOKO:
            return
        for x in el:
            match _n(x):
                case "p":
                    yield from self._akapit(x, gleboko)
                case "tbl":
                    yield Tabela(self._wiersze(x, gleboko))
                case "sdt" | "sdtContent" | "customXml" | "smartTag" | "ins" | "moveTo":
                    yield from self.bloki(x, gleboko + 1)

    def _akapit(self, p: Any, gleboko: int) -> Iterator[Akapit | Tabela]:
        kawalki: list[tuple[str, str]] = []  # (rodzaj zmiany w recenzji, tekst)
        ramki: list[Any] = []
        self.ciag = ""
        self._zbierz(p, "", kawalki, ramki, 0)
        tekst = self._zloz(kawalki)
        skreslony = _dziecko(p, "pPr", "rPr", "del") is not None  # cały akapit skreślony w recenzji
        numer = "" if self.po_zmianach and skreslony and not tekst.strip() else self.numery.numer(p)
        if tekst.strip() or numer.strip("-"):  # „§ 5” bywa samo w linii, a tytuł stoi dopiero pod nim
            yield Akapit(tekst if tekst.strip() else "", numer)
        for r in ramki:
            yield from self.bloki(r, gleboko + 1)

    def _dopisz(self, kawalki: list[tuple[str, str]], rodzaj: str, tekst: str) -> None:
        if not tekst:
            return
        for zakres in self.otwarte.values():
            zakres.append(tekst)
        if self.kolor and rodzaj not in _SKRESLONE:
            if self.kolor == self.ciag:
                self.t.zaznaczone[-1] = (self.kolor, self.t.zaznaczone[-1][1] + tekst)
            elif tekst.strip():
                self.t.zaznaczone.append((self.kolor, tekst))
        if tekst.strip() or not self.kolor:
            self.ciag = self.kolor
        if kawalki and kawalki[-1][0] == rodzaj:
            kawalki[-1] = (rodzaj, kawalki[-1][1] + tekst)
        else:
            kawalki.append((rodzaj, tekst))

    def _zbierz(self, el: Any, rodzaj: str, kawalki: list[tuple[str, str]], ramki: list[Any], gleboko: int) -> None:
        if gleboko > 4 * MAX_GLEBOKO:
            return
        for x in el:
            n = _n(x)
            match n:
                case "t" | "delText":
                    self._dopisz(kawalki, rodzaj, x.text or "")
                case "tab" | "ptab":
                    self._dopisz(kawalki, rodzaj, "\t")
                case "br" | "cr":
                    self._dopisz(kawalki, rodzaj, "\n")
                case "noBreakHyphen":
                    self._dopisz(kawalki, rodzaj, "-")
                case "sym":
                    self._dopisz(kawalki, rodzaj, _symbol(x))
                case "footnoteReference" | "endnoteReference":
                    klucz = (n.removesuffix("Reference"), _a(x, "id"))
                    nr = self.numery_przypisow.setdefault(klucz, len(self.numery_przypisow) + 1)
                    self._dopisz(kawalki, rodzaj, f"[przypis {nr}]")
                case "commentRangeStart":
                    self.otwarte[_a(x, "id")] = []
                case "commentRangeEnd":
                    self.zakresy[_a(x, "id")] = "".join(self.otwarte.pop(_a(x, "id"), []))
                case "commentReference":
                    nr = self.numery_komentarzy.setdefault(_a(x, "id"), len(self.numery_komentarzy) + 1)
                    if not self.po_zmianach:
                        self._dopisz(kawalki, rodzaj, f"[komentarz {nr}]")
                case "ins" | "moveTo" | "del" | "moveFrom":
                    if (autor := _a(x, "author")) and autor not in self.t.autorzy:
                        self.t.autorzy.append(autor)
                    # Dopisane i potem skreślone zostaje skreślone, w której kolejności by nie stało.
                    zmiana = rodzaj if rodzaj in _SKRESLONE else n
                    self._zbierz(x, zmiana, kawalki, ramki, gleboko + 1)
                case "r":
                    self.kolor = _zaznaczenie(x)
                    self._zbierz(x, rodzaj, kawalki, ramki, gleboko + 1)
                    self.kolor = ""
                case "txbxContent":
                    ramki.append(x)
                case "blip" | "imagedata" if self.znak_obrazu is not None:
                    if rodzaj not in _SKRESLONE and (znak := self.znak_obrazu(x)):
                        kawalki.append((rodzaj, znak))  # obok `_dopisz`: to nie są słowa zakreślone ani komentowane
                case "pPr" | "rPr" | "sdtPr" | "Fallback" | "instrText" | "delInstrText" | "":
                    pass  # wygląd, kod pola i druga kopia tej samej ramki dla starego Worda
                case _:
                    self._zbierz(x, rodzaj, kawalki, ramki, gleboko + 1)

    def _zloz(self, kawalki: list[tuple[str, str]]) -> str:
        wynik = ""
        for rodzaj, tekst in kawalki:
            opis = _DOPISANE.get(rodzaj) or _SKRESLONE.get(rodzaj)
            if opis is None or not tekst.strip():
                wynik += "" if rodzaj in _SKRESLONE else tekst
                continue
            self.t.zmiany[opis] = self.t.zmiany.get(opis, 0) + 1
            if self.po_zmianach:
                wynik += "" if rodzaj in _SKRESLONE else tekst
            else:
                wynik += f"[{opis}: {tekst}]"
        return wynik

    def _wiersze(self, tbl: Any, gleboko: int) -> list[list[str]]:
        wynik: list[list[str]] = []
        nad: dict[int, str] = {}  # kolumna -> tekst komórki scalonej w dół
        for w in _w_srodku(tbl, "tr"):
            if self.po_zmianach and _dziecko(w, "trPr", "del") is not None:
                continue
            pola, kol = [], _liczba(_wartosc(w, "trPr", "gridBefore"))
            for c in _w_srodku(w, "tc"):
                scalona = _dziecko(c, "tcPr", "vMerge")
                if scalona is not None and _a(scalona, "val") != "restart" and kol in nad:
                    tekst = nad[kol]
                else:
                    tekst = "\n".join(filter(None, map(_blok_w_komorce, self.bloki(c, gleboko + 1))))
                    nad.pop(kol, None)
                    if scalona is not None:
                        nad[kol] = tekst
                pola.append(tekst)
                kol += _liczba(_wartosc(c, "tcPr", "gridSpan"), 1) or 1
            wynik.append(pola)
        return wynik


_ZAKRESLACZE = {
    "yellow": "żółty", "green": "zielony", "cyan": "turkusowy", "magenta": "różowy", "blue": "niebieski", "red": "czerwony",
    "darkBlue": "ciemnoniebieski", "darkCyan": "ciemnoturkusowy", "darkGreen": "ciemnozielony", "darkMagenta": "fioletowy",
    "darkRed": "ciemnoczerwony", "darkYellow": "ciemnożółty", "darkGray": "szary", "lightGray": "szary", "black": "czarny",
}  # fmt: skip


def _zaznaczenie(r: Any) -> str:
    """Kolor, którym ktoś zaznaczył ten kawałek; pusty: nie zaznaczył. Szare tło liter to zwykle wygląd wzoru, nie zaznaczenie."""
    if zakreslacz := _wartosc(r, "rPr", "highlight"):
        return _ZAKRESLACZE.get(zakreslacz, "")
    tlo = _dziecko(r, "rPr", "shd")
    nazwa = nazwa_koloru(_a(tlo, "fill")) if tlo is not None else ""
    return "" if "szary" in nazwa or nazwa == "czarny" else nazwa


def _symbol(x: Any) -> str:
    """Znak z czcionki z symbolami. Zaznaczone i puste pola wyboru tłumaczymy, bo w umowach znaczą „tak” i „nie”."""
    kod = _a(x, "char").upper()
    if "WINGDINGS" in _a(x, "font").upper():
        return {"F0FE": "☒", "F0FD": "☒", "F0FC": "✓", "F052": "☑", "F0A8": "☐", "F06F": "☐", "F0A7": "•"}.get(kod, "")
    return ""


def _w_srodku(el: Any, nazwa: str) -> Iterator[Any]:
    """Wiersze tabeli albo komórki wiersza, też te w polu formularza."""
    for x in el:
        if _n(x) == nazwa:
            yield x
        elif _n(x) in ("sdt", "sdtContent", "customXml", "ins", "moveTo"):
            yield from _w_srodku(x, nazwa)


def _linia(a: Akapit) -> str:
    return f"{a.numer} {a.tekst}".strip() if a.numer else a.tekst


def _blok_w_komorce(b: Akapit | Tabela) -> str:
    return _linia(b) if isinstance(b, Akapit) else "; ".join(", ".join(filter(None, w)) for w in b.wiersze)


# --- cały plik ---------------------------------------------------------------------------------------------------------
def _odnosniki(z: Paczka, czesc: str) -> dict[str, tuple[str, str]]:
    """Części podpięte do tej części: id -> (rodzaj, nazwa w paczce)."""
    folder, nazwa = posixpath.split(czesc)
    rel = posixpath.join(folder, "_rels", f"{nazwa}.rels")
    if rel not in z.nazwy:
        return {}
    wynik = {}
    for r in z.xml(rel, zmiana=False):
        if _n(r) == "Relationship" and r.get("TargetMode") != "External":
            cel = r.get("Target", "")
            cel = cel.lstrip("/") if cel.startswith("/") else posixpath.normpath(posixpath.join(folder, cel))
            if cel in z.nazwy:
                wynik[r.get("Id", "")] = (r.get("Type", "").rsplit("/", 1)[-1], cel)
    return wynik


class NumeryWorda:
    """Czy akapit ma numer od Worda i jaki to zapis. Numer jest w przeczytanym tekście, a w treści akapitu go nie ma."""

    def __init__(self, z: Paczka):
        self.drzewa = [
            z.xml(n, zmiana=False) if n in z.nazwy else None for n in ("word/numbering.xml", "word/styles.xml")
        ]

    def bez_numeru(self, p: Any, tekst: str) -> str:
        """`tekst` bez numeru na początku, gdy taki sam (co do zapisu) stawia przed tym akapitem Word."""
        if self.drzewa[0] is None:
            return tekst
        numer = _Numery(*self.drzewa).numer(p)
        if not re.search(r"[^\w\s]", numer):  # samo „1” albo „a”: nie odróżnimy od „2 dni” i „w dniu”
            return tekst
        if numer == "-":
            wzor = r"[-–•]"
        else:
            wzor = "".join(
                r"\d+" if x.isdigit() else r"[^\W\d_]+" if x.isalpha() else r"\s*" if x.isspace() else re.escape(x)
                for x in re.findall(r"\d+|[^\W\d_]+|\s+|.", numer)
            )
        return re.sub(rf"^\s*{wzor}\s+(?=\S)", "", tekst)


def czytaj(
    p: Path, *, numery: bool = True, po_zmianach: bool = False, obrazy: obrazy_w_tresci.Zbior | None = None
) -> Tresc:
    """`po_zmianach`: tekst taki, jakby wszystkie zmiany z recenzji przyjęto; inaczej są w nim oznaczone. `obrazy`:
    zbiera obrazy z dokumentu, a w ich miejscu zostawia znaki dla obrazy_w_tresci.rozwin."""
    with Paczka(p) as z:
        glowna = next((c for r, c in _odnosniki(z, "").values() if r == "officeDocument"), "word/document.xml")
        odnosniki = _odnosniki(z, glowna)
        z_rodzaju = {rodzaj: cel for rodzaj, cel in odnosniki.values()}

        def drzewo(rodzaj: str) -> Any:
            return z.xml(z_rodzaju[rodzaj], zmiana=False) if rodzaj in z_rodzaju else None

        tu = [glowna, odnosniki]  # czytana część i to, co jest do niej podpięte

        def znak_obrazu(el: Any) -> str:
            if obrazy is None or (o := obrazy_w_tresci.z_xml(el)) is None:
                return ""
            return obrazy.znak(tu[1].get(o[0], ("", ""))[1], o[1], margines=tu[0] != glowna)

        def w_czesci(czesc: str) -> Any:
            tu[:] = [czesc, _odnosniki(z, czesc) if obrazy is not None else {}]
            return z.xml(czesc, zmiana=False)

        c = _Czytnik(
            _Numery(drzewo("numbering") if numery else None, drzewo("styles")),
            po_zmianach,
            znak_obrazu if obrazy is not None else None,
        )
        cialo = _dziecko(z.xml(glowna, zmiana=False), "body")
        c.t.bloki = list(c.bloki(cialo if cialo is not None else ()))

        def tekst(el: Any) -> str:
            return "\n".join(filter(None, map(_blok_w_komorce, c.bloki(el))))

        for (rodzaj, nr), widoczny in list(c.numery_przypisow.items()):
            for x in w_czesci(z_rodzaju[f"{rodzaj}s"]) if f"{rodzaj}s" in z_rodzaju else ():
                if _n(x) == rodzaj and _a(x, "id") == nr and (t := tekst(x).strip()):
                    c.t.przypisy.append((f"[przypis {widoczny}]", t))
        for x in cialo.iter() if cialo is not None else ():
            if _n(x) not in ("headerReference", "footerReference"):
                continue
            _, czesc = odnosniki.get(_a(x, "id"), ("", ""))
            gdzie = c.t.naglowki if _n(x) == "headerReference" else c.t.stopki
            if czesc and (t := tekst(w_czesci(czesc)).strip()) and t not in gdzie:
                gdzie.append(t)
        for x in w_czesci(z_rodzaju["comments"]) if "comments" in z_rodzaju else ():
            if _n(x) == "comment" and (nr := c.numery_komentarzy.get(_a(x, "id"))):
                do = " ".join(c.zakresy.get(_a(x, "id"), "").split())
                c.t.komentarze.append(Komentarz(nr, _a(x, "author"), do, " ".join(tekst(x).split())))
        c.t.komentarze.sort(key=lambda k: k.nr)
        return c.t


def tekst(
    p: Path,
    wiersze: Callable[[list[list[str]]], str],
    *,
    numery: bool = True,
    po_zmianach: bool = False,
    obrazy: obrazy_w_tresci.Zbior | None = None,
) -> str:
    """Dokument jako tekst dla modelu. `wiersze` zapisuje tabelę tak samo jak w innych plikach."""
    t = czytaj(p, numery=numery, po_zmianach=po_zmianach, obrazy=obrazy)
    czesci = []
    if t.zmiany and not po_zmianach:
        ile = ", ".join(f"{k} {n}" for k, n in t.zmiany.items())
        kto = f"; autor: {', '.join(t.autorzy[:5])}" if t.autorzy else ""
        czesci.append(
            f"UWAGA: plik ma zmiany z recenzji, których nikt jeszcze nie przyjął ani nie odrzucił ({ile}{kto}). W tekście "
            "stoją w nawiasach, np. [dopisane: …] i [skreślone: …]; tych nawiasów w pliku nie ma."
        )
    czesci += [_linia(b) if isinstance(b, Akapit) else wiersze(b.wiersze) for b in t.bloki]
    czesci += [f"{znak} {x}" for znak, x in t.przypisy]
    if t.komentarze and not po_zmianach:
        czesci.append("Komentarze w pliku:")
        for k in t.komentarze:
            do = f", do „{k.do if len(k.do) <= 120 else k.do[:119] + '…'}”" if k.do else ""
            czesci.append(f"[komentarz {k.nr}{', ' + k.autor if k.autor else ''}{do}] {k.tekst}")
    if t.zaznaczone and not po_zmianach:
        czesci.append("Zaznaczone kolorem w pliku:")
        czesci += [f"[{kolor}] {skrot(x, 200)}" for kolor, x in t.zaznaczone[:MAX_ZAZNACZEN]]
        if len(t.zaznaczone) > MAX_ZAZNACZEN:
            czesci.append(f"i {len(t.zaznaczone) - MAX_ZAZNACZEN} dalszych miejsc")
    czesci += [f"[nagłówek strony] {' / '.join(x.splitlines())}" for x in t.naglowki]
    czesci += [f"[stopka strony] {' / '.join(x.splitlines())}" for x in t.stopki]
    return "\n".join(czesci)
