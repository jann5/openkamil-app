"""Pismo z tekstu w Markdown jako PDF albo Word (DOCX): te same elementy w obu formatach.

Tekst czytamy raz do prostych klocków (nagłówek, akapit, lista, tabela, cytat, kod, obraz, linia), a każdy format tylko
je rysuje. Dzięki temu tabela, numerowana lista i zdjęcie wyglądają tak samo w PDF i w Wordzie, a nowy element dodaje
się w jednym miejscu. Czego nie da się pokazać wiernie (za długi wiersz tabeli, tabela bez linii pod nagłówkiem),
kończy się błędem, który mówi, co poprawić: treść nie znika po cichu.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from openkamil import obrazy, tabele_word
from openkamil.lamanie import nie_rozdzielaj
from openkamil.pamiec import BladPamieci
from openkamil.uklad_kolumn import liczbowa

ObrazZPliku = Callable[[str], Path]  # nazwa z ![](nazwa) -> plik zlecenia

_LICZBA = re.compile(r"[-+−–]?\d[\d\s.,]*(?:\s?(?:zł|PLN|EUR|USD|€|\$|%))?")
_BR = re.compile(r"<br\s*/?>", re.I)
_KRESKI = re.compile(r"^[\s_]*_{3,}[\s_]*$")


# --- klocki -----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Kawalek:
    tekst: str  # "\n": nowa linia w tym samym akapicie
    gruby: bool = False
    pochyly: bool = False
    skreslony: bool = False
    kod: bool = False
    link: str = ""


Linia = list[Kawalek]


@dataclass
class Naglowek:
    poziom: int
    tresc: Linia


@dataclass
class Akapit:
    tresc: Linia


@dataclass
class Lista:
    punkty: list[list[Klocek]]
    od: int | None = None  # pierwszy numer; None: lista punktowana
    po_numerze: str = "."


@dataclass
class Tabela:
    naglowek: list[Linia]  # pusty: tabela bez nagłówka i bez ramek (np. miejsca na podpisy)
    wiersze: list[list[Linia]]
    strony: list[str]  # left, center, right dla każdej kolumny

    @property
    def wszystkie(self) -> list[list[Linia]]:
        return ([self.naglowek] if self.naglowek else []) + self.wiersze


@dataclass
class Cytat:
    klocki: list[Klocek]


@dataclass
class Kod:
    tekst: str


@dataclass
class ObrazKlocek:
    dane: bytes
    szer: int
    wys: int
    opis: str


@dataclass
class Kreska:
    pass


Klocek = Naglowek | Akapit | Lista | Tabela | Cytat | Kod | ObrazKlocek | Kreska


def _tekst(linia: Linia) -> str:
    return "".join(k.tekst for k in linia)


# --- tekst -> klocki --------------------------------------------------------------------------------------------------
def _przygotuj(tresc: str) -> str:
    """Zapis, którego Markdown nie zna, a ludzie i modele używają: „• ” jako punkt, linia z podkreśleń na podpis."""
    linie = []
    for linia in (tresc or "").replace("\r\n", "\n").expandtabs(4).split("\n"):
        if _KRESKI.match(linia):
            linia = linia.replace("_", "\\_")  # kreska do podpisania, nie linia przez całą stronę
        linie.append(re.sub(r"^(\s*)[•◦‣] ", r"\1- ", linia))
    return "\n".join(linie)


def pola(linia: str) -> list[str]:
    s = linia.strip()
    pola = re.split(r"(?<!\\)\|", s)
    if s.startswith("|"):
        pola = pola[1:]
    if len(pola) > 1 and not pola[-1].strip():
        pola = pola[:-1]
    return pola


def _sprawdz_tabele(linie: list[str]) -> None:
    """Markdown obcina pola ponad nagłówek bez słowa. W cenniku zniknęłaby cena, więc mówimy, który wiersz poprawić."""
    ile = len(pola(linie[1]))
    for linia in linie[2:]:
        if (n := len(pola(linia))) > ile:
            raise BladPamieci(
                f"tabela: wiersz „{linia.strip()[:80]}” ma {n} pól, a nagłówek {ile}. Dopisz kolumnę w nagłówku i w "
                "linii pod nim albo popraw wiersz; znak | w samym tekście zapisz jako \\|"
            )


class _Czytnik:
    def __init__(self, obraz: ObrazZPliku | None) -> None:
        self.obraz = obraz
        self.linie: list[str] = []

    def czytaj(self, tresc: str) -> list[Klocek]:
        from markdown_it import MarkdownIt
        from markdown_it.tree import SyntaxTreeNode

        zrodlo = _przygotuj(tresc)
        self.linie = zrodlo.split("\n")
        md = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])
        # Wcięcie w piśmie to wcięcie, nie kod; kreska pod akapitem to kreska, nie nagłówek; „[1]: adres” to przypis.
        md.disable(["code", "lheading", "reference", "html_block", "html_inline"])
        return self._klocki(SyntaxTreeNode(md.parse(zrodlo)).children)

    def _klocki(self, wezly) -> list[Klocek]:  # noqa: ANN001
        wynik: list[Klocek] = []
        for w in wezly:
            wynik += self._klocek(w)
        return wynik

    def _klocek(self, w) -> list[Klocek]:  # noqa: ANN001
        if w.type == "heading":
            return [Naglowek(min(int(w.tag[1]), 3), self._linia(w)[0])]
        if w.type == "paragraph":
            return self._akapit(w)
        if w.type in ("bullet_list", "ordered_list"):
            punkty = [self._klocki(p.children) or [Akapit([])] for p in w.children]
            if w.type == "bullet_list":
                return [Lista(punkty)]
            return [Lista(punkty, int(w.attrs.get("start", 1)), w.children[0].markup or ".")]
        if w.type == "table":
            return [self._tabela(w)]
        if w.type == "blockquote":
            return [Cytat(self._klocki(w.children))]
        if w.type == "fence":
            return [Kod(w.content.rstrip("\n"))]
        if w.type == "hr":
            return [Kreska()]
        return self._klocki(w.children)

    def _akapit(self, w) -> list[Klocek]:  # noqa: ANN001
        od, do = w.map or (0, 0)
        if do - od > 1 and all(x.strip().startswith("|") for x in self.linie[od:do]):
            raise BladPamieci(
                f"tabela „{self.linie[od].strip()[:60]}” nie ma pod nagłówkiem linii |---|---| z tyloma polami, ile "
                "jest kolumn; dopisz ją"
            )
        tresc, zdjecia = self._linia(w)
        return ([Akapit(tresc)] if _tekst(tresc).strip() else []) + zdjecia

    def _tabela(self, w) -> Tabela:  # noqa: ANN001
        od, do = w.map
        _sprawdz_tabele(self.linie[od:do])
        wiersze = [[self._pole(k) for k in tr.children] for cz in w.children for tr in cz.children]
        strony = [str(k.attrs.get("style", "")).removeprefix("text-align:") for k in w.children[0].children[0].children]
        naglowek, reszta = wiersze[0], wiersze[1:]
        for j, strona in enumerate(strony):
            pola = [t for r in reszta if (t := _tekst(r[j]).strip())]
            if not strona:
                strony[j] = "right" if liczbowa(pola) else "left"
        for r in reszta:
            for j, linia in enumerate(r):
                if _LICZBA.fullmatch(_tekst(linia).strip()):  # „1 200,00 zł” nie łamie się w środku
                    r[j] = [_zmien(k, k.tekst.replace(" ", "\u00a0")) for k in linia]
        return Tabela(naglowek if any(_tekst(x).strip() for x in naglowek) else [], reszta, strony)

    def _pole(self, w) -> Linia:  # noqa: ANN001
        tresc, zdjecia = self._linia(w)
        if zdjecia:
            raise BladPamieci("obraz w polu tabeli się nie zmieści; daj go w osobnej linii pod tabelą")
        return tresc

    def _linia(self, w) -> tuple[Linia, list[Klocek]]:  # noqa: ANN001
        tresc: Linia = []
        zdjecia: list[Klocek] = []

        def idz(wezly, **styl) -> None:  # noqa: ANN001, ANN003
            for x in wezly:
                if x.type in ("inline", "text") and x.children:
                    idz(x.children, **styl)
                elif x.type == "text":
                    tresc.append(Kawalek(_BR.sub("\n", x.content), **styl))
                elif x.type in ("softbreak", "hardbreak"):
                    tresc.append(Kawalek("\n", **styl))
                elif x.type == "code_inline":
                    tresc.append(Kawalek(x.content, **{**styl, "kod": True}))
                elif x.type == "strong":
                    idz(x.children, **{**styl, "gruby": True})
                elif x.type == "em":
                    idz(x.children, **{**styl, "pochyly": True})
                elif x.type == "s":
                    idz(x.children, **{**styl, "skreslony": True})
                elif x.type == "link":
                    adres = str(x.attrs.get("href", ""))
                    prawdziwy = re.match(r"(?:https?|mailto|tel):", adres, re.I)
                    idz(x.children, **({**styl, "link": adres} if prawdziwy else styl))
                elif x.type == "image":
                    zdjecia.append(self._obraz(str(x.attrs.get("src", "")), x.content))

        idz(w.children)
        if tresc and (m := re.match(r"\[([ xX])\] ", tresc[0].tekst)) and w.parent and w.parent.type == "list_item":
            tresc[0] = _zmien(tresc[0], ("☐ " if m[1] == " " else "☑ ") + tresc[0].tekst[4:])
        return _bez_rozdzielania(tresc), zdjecia

    def _obraz(self, nazwa: str, opis: str) -> ObrazKlocek:
        from urllib.parse import unquote

        nazwa = unquote(nazwa)
        if self.obraz is None or re.match(r"[a-z]+:", nazwa, re.I):
            raise BladPamieci(
                f"obraz „{nazwa[:80]}”: wstawię tylko plik z tego zlecenia (załącznik albo Twój gotowy plik), np. "
                "![](wykres.png). Obraz z internetu najpierw pobierz i zapisz w kod_uruchom w do_watku/"
            )
        o = obrazy.przygotuj(self.obraz(nazwa))
        return ObrazKlocek(o.dane, o.szer, o.wys, opis.strip())


def _bez_rozdzielania(linia: Linia) -> Linia:
    """Twarde spacje na całej linii naraz: w „**4 975** zł” liczba i jednostka są w osobnych kawałkach."""
    calosc, wynik, od = nie_rozdzielaj(_tekst(linia)), [], 0
    for k in linia:
        wynik.append(k if k.kod else _zmien(k, calosc[od : od + len(k.tekst)]))
        od += len(k.tekst)
    return wynik


def _zmien(k: Kawalek, tekst: str) -> Kawalek:
    return Kawalek(tekst, k.gruby, k.pochyly, k.skreslony, k.kod, k.link)


def czytaj(tytul: str, tresc: str, obraz: ObrazZPliku | None = None) -> list[Klocek]:
    klocki = _Czytnik(obraz).czytaj(tresc)
    tytul = tytul.strip()
    if not tytul:
        return klocki
    if klocki and isinstance(klocki[0], Naglowek) and _tekst(klocki[0].tresc).strip() == tytul:
        klocki = klocki[1:]  # tytuł powtórzony w treści: raz wystarczy
    return [Naglowek(1, [Kawalek(tytul)]), *klocki]


# --- szerokości kolumn ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Uklad:
    szerokosci: list[float]
    rozmiar: float  # czcionki w tabeli


ODSTEP = 5.0  # z lewej i prawej strony pola, w punktach
ROZMIARY = (10.0, 9.0, 8.0)


def _szerokosci(t: Tabela, miejsce: float) -> _Uklad | None:
    """Kolumny według treści: najpierw tyle, żeby żadne słowo się nie łamało, reszta miejsca tam, gdzie jest więcej
    tekstu. Gdy się nie mieści, mniejsza czcionka. None: nie mieści się nawet najmniejsza."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    n = len(t.strony)
    slowa, cale = [0.0] * n, [0.0] * n
    for nr, wiersz in enumerate(t.wszystkie):
        for j, linia in enumerate(wiersz):
            gruby = (nr == 0 and bool(t.naglowek)) or any(k.gruby for k in linia)
            czcionka = "Kamil-B" if gruby else "Kamil"
            for akapit in _tekst(linia).split("\n"):
                cale[j] = max(cale[j], stringWidth(akapit, czcionka, 1))
                for slowo in akapit.split(" "):
                    slowa[j] = max(slowa[j], stringWidth(slowo, czcionka, 1))
    for r in ROZMIARY:
        najmniej = [s * r + 2 * ODSTEP + 1 for s in slowa]
        chce = [c * r + 2 * ODSTEP + 1 for c in cale]
        if sum(najmniej) > miejsce:
            continue
        zapas = [c - m for c, m in zip(chce, najmniej, strict=True)]
        if sum(chce) <= miejsce:
            return _Uklad([c + (miejsce - sum(chce)) * c / sum(chce) for c in chce], r)
        reszta = miejsce - sum(najmniej)
        return _Uklad([m + reszta * z / sum(zapas) for m, z in zip(najmniej, zapas, strict=True)], r)
    return None


def _uklad(t: Tabela, miejsce: float) -> _Uklad:
    if u := _szerokosci(t, miejsce):
        return u
    # Bardzo długie słowa (adresy, numery): kolumny po równo z tego, co zostaje, a słowa się łamią.
    return _Uklad([miejsce / len(t.strony)] * len(t.strony), ROZMIARY[-1])


def _tabele(klocki: list[Klocek]) -> list[Tabela]:
    wynik = []
    for k in klocki:
        if isinstance(k, Tabela):
            wynik.append(k)
        elif isinstance(k, Lista):
            wynik += [t for p in k.punkty for t in _tabele(p)]
        elif isinstance(k, Cytat):
            wynik += _tabele(k.klocki)
    return wynik


def tabele_z_tytulami(klocki: list[Klocek]) -> list[tuple[Linia, Tabela]]:
    """Tabele po kolei, każda z nagłówkiem albo zdaniem, które stoi tuż nad nią (bez niego: pusta linia)."""
    wynik: list[tuple[Linia, Tabela]] = []
    nad: Linia = []
    for k in klocki:
        if isinstance(k, Tabela):
            wynik.append((nad, k))
        elif isinstance(k, Lista):
            wynik += [x for p in k.punkty for x in tabele_z_tytulami(p)]
        elif isinstance(k, Cytat):
            wynik += tabele_z_tytulami(k.klocki)
        nad = k.tresc if isinstance(k, Naglowek | Akapit) else []
    return wynik


def _w_poziomie(klocki: list[Klocek], miejsce: float) -> bool:
    """Tabela za szeroka na pionową kartkę nawet małą czcionką: cały dokument poziomo."""
    return any(_szerokosci(t, miejsce) is None for t in _tabele(klocki))


# --- PDF --------------------------------------------------------------------------------------------------------------
MARGINES = 56.7  # 20 mm
TLO_NAGLOWKA = "EEF1F5"
KOLOR_RAMKI = "B8C0CC"
KOLOR_LINKU = "1A5FB4"


def _esc(t: str) -> str:
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return re.sub(r" {2,}", lambda m: "\u00a0" * len(m[0]), t)  # kilka spacji (np. między podpisami) zostaje


def _html(linia: Linia) -> str:
    czesci = []
    for k in linia:
        h = _esc(k.tekst).replace("\n", "<br/>")
        for warunek, znacznik in ((k.gruby, "b"), (k.pochyly, "i"), (k.skreslony, "strike")):
            if warunek:
                h = f"<{znacznik}>{h}</{znacznik}>"
        if k.link:
            adres = _esc(k.link).replace('"', "%22")
            h = f'<a href="{adres}" color="#{KOLOR_LINKU}">{h}</a>'
        czesci.append(h)
    return "".join(czesci)


class _Pdf:
    def __init__(self, szer: float, wys: float) -> None:
        from reportlab.lib.styles import ParagraphStyle

        self.szer, self.wys = szer, wys
        tekst = ParagraphStyle("tekst", fontName="Kamil", fontSize=10, leading=14, spaceAfter=7)
        gruby = ParagraphStyle("gruby", tekst, fontName="Kamil-B", keepWithNext=1)
        self.tekst = tekst
        self.punkt = ParagraphStyle("punkt", tekst, spaceAfter=2)
        self.podpis = ParagraphStyle("podpis", tekst, fontSize=8.5, leading=11, textColor="#555555")
        self.kod = ParagraphStyle(
            "kod", tekst, fontSize=8.5, leading=11.5, backColor=f"#{TLO_NAGLOWKA}", borderPadding=4
        )
        self.naglowki = {
            1: ParagraphStyle("h1", gruby, fontSize=16, leading=20, spaceAfter=8),
            2: ParagraphStyle("h2", gruby, fontSize=12, leading=16, spaceBefore=8, spaceAfter=4),
            3: ParagraphStyle("h3", gruby, fontSize=10.5, leading=14, spaceBefore=5, spaceAfter=3),
        }

    def rysuj(self, klocki: list[Klocek], szer: float, styl=None) -> list:  # noqa: ANN001
        from reportlab.lib import colors
        from reportlab.platypus import HRFlowable, Image, Indenter, KeepTogether, Paragraph, Spacer, XPreformatted

        styl = styl or self.tekst
        el: list = []
        for k in klocki:
            if isinstance(k, Naglowek):
                el.append(Paragraph(_html(k.tresc), self.naglowki[k.poziom]))
            elif isinstance(k, Akapit):
                el.append(Paragraph(_html(k.tresc), styl))
            elif isinstance(k, Lista):
                el += [self._lista(k, szer), Spacer(1, 5)]
            elif isinstance(k, Tabela):
                el += [self._tabela(k, szer), Spacer(1, 9)]
            elif isinstance(k, Cytat):
                el += [Indenter(left=14), *self.rysuj(k.klocki, szer - 14, styl), Indenter(left=-14)]
            elif isinstance(k, Kod):
                el += [XPreformatted(_esc(k.tekst), self.kod), Spacer(1, 4)]
            elif isinstance(k, Kreska):
                el.append(
                    HRFlowable(width="100%", color=colors.HexColor(f"#{KOLOR_RAMKI}"), spaceBefore=4, spaceAfter=9)
                )
            else:
                w, h = _wymiary(k, szer, self.wys * 0.75)
                zdjecie: list = [Image(io.BytesIO(k.dane), width=w, height=h, hAlign="LEFT")]
                zdjecie.append(Paragraph(_esc(k.opis), self.podpis) if k.opis else Spacer(1, 7))
                el.append(KeepTogether(zdjecie))
        return el

    def _lista(self, k: Lista, szer: float):  # noqa: ANN202
        from reportlab.platypus import ListFlowable, ListItem

        wciecie = 14 if k.od is None else 12 + 6 * len(str(k.od + len(k.punkty)))
        punkty = [ListItem(self.rysuj(p, szer - wciecie, self.punkt)) for p in k.punkty]
        wspolne = {"leftIndent": wciecie, "bulletFontName": "Kamil", "bulletFontSize": 10}
        if k.od is None:
            return ListFlowable(punkty, bulletType="bullet", start="•", **wspolne)
        return ListFlowable(punkty, bulletType="1", start=k.od, bulletFormat=f"%s{k.po_numerze}", **wspolne)

    def _tabela(self, t: Tabela, szer: float):  # noqa: ANN202
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import Paragraph, Table, TableStyle

        u = _uklad(t, szer)
        style = {
            (gruby, strona): ParagraphStyle(
                "pole",
                self.tekst,
                fontName="Kamil-B" if gruby else "Kamil",
                fontSize=u.rozmiar,
                leading=u.rozmiar * 1.35,
                spaceAfter=0,
                alignment={"left": 0, "center": 1, "right": 2}[strona],
            )
            for gruby in (True, False)
            for strona in ("left", "center", "right")
        }
        dane = [
            [Paragraph(_html(p), style[(nr == 0 and bool(t.naglowek), t.strony[j])]) for j, p in enumerate(w)]
            for nr, w in enumerate(t.wszystkie)
        ]
        wyglad = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), ODSTEP),
            ("RIGHTPADDING", (0, 0), (-1, -1), ODSTEP),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        if t.naglowek:
            wyglad += [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor(f"#{KOLOR_RAMKI}")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(f"#{TLO_NAGLOWKA}")),
            ]
        return Table(
            dane,
            colWidths=u.szerokosci,
            repeatRows=1 if t.naglowek else 0,
            splitInRow=1,
            style=TableStyle(wyglad),
            hAlign="LEFT",
        )


def _wymiary(o: ObrazKlocek, szer: float, wys: float) -> tuple[float, float]:
    """Rozmiar w punktach: naturalny (96 px na cal), najwyżej tyle, ile jest miejsca."""
    skala = min(0.75, szer / o.szer, wys / o.wys)
    return o.szer * skala, o.wys * skala


def nieznane_znaki(klocki: list[Klocek]) -> list[str]:
    """Znaki, których nie ma czcionka PDF (np. kolorowe emotikony, chińskie): na stronie byłby pusty prostokąt."""
    from reportlab.pdfbase import pdfmetrics

    znane = pdfmetrics.getFont("Kamil").face.charToGlyph
    zle: dict[str, None] = {}

    def idz(lista: list[Klocek]) -> None:
        for k in lista:
            if isinstance(k, Naglowek | Akapit):
                teksty = [_tekst(k.tresc)]
            elif isinstance(k, Tabela):
                teksty = [_tekst(p) for w in k.wszystkie for p in w]
            elif isinstance(k, Kod):
                teksty = [k.tekst]
            elif isinstance(k, ObrazKlocek):
                teksty = [k.opis]
            else:
                teksty = []
                for p in k.punkty if isinstance(k, Lista) else [k.klocki] if isinstance(k, Cytat) else []:
                    idz(p)
            zle.update(dict.fromkeys(z for t in teksty for z in t if ord(z) not in znane and z not in "\n\ufe0f\u200d"))

    idz(klocki)
    return list(zle)


def pdf(sciezka: Path, tytul: str, tresc: str, obraz: ObrazZPliku | None = None) -> str:
    """Zapisz PDF. Zwraca uwagę dla Kamila (co poprawić) albo pusty tekst."""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.platypus import SimpleDocTemplate, Spacer

    from openkamil.pliki import _czcionki

    _czcionki()
    klocki = czytaj(tytul, tresc, obraz)
    kartka = landscape(A4) if _w_poziomie(klocki, A4[0] - 2 * MARGINES) else A4
    szer, wys = kartka[0] - 2 * MARGINES, kartka[1] - 2 * MARGINES
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(sciezka),
        pagesize=kartka,
        leftMargin=MARGINES - 6,  # ramka reportlab ma jeszcze 6 punktów odstępu
        rightMargin=MARGINES - 6,
        topMargin=MARGINES - 6,
        bottomMargin=MARGINES - 6,
        title=tytul.strip() or sciezka.stem,
        lang="pl-PL",
    )

    def numer(plotno, d) -> None:  # noqa: ANN001
        plotno.setFont("Kamil", 8.5)
        plotno.drawCentredString(kartka[0] / 2, MARGINES / 2, str(d.page))

    doc.build(_Pdf(szer, wys).rysuj(klocki, szer) or [Spacer(1, 1)], onLaterPages=numer)
    zle = " ".join(nieznane_znaki(klocki)[:10])
    return (
        f"Tych znaków nie ma w czcionce PDF i widać zamiast nich puste miejsce: {zle}. Zamień je (np. ✓ zamiast "
        "kolorowego znaczka) albo zrób dokument Word."
        if zle
        else ""
    )


# --- Word -------------------------------------------------------------------------------------------------------------
class _Word:
    def __init__(self, dok) -> None:  # noqa: ANN001
        self.dok = dok
        s = dok.sections[0]
        self.szer = (s.page_width - s.left_margin - s.right_margin) / 12700
        self.wys = (s.page_height - s.top_margin - s.bottom_margin) / 12700

    def rysuj(self, klocki: list[Klocek], poziom: int = 0, styl: str | None = None) -> None:
        from docx.shared import Pt

        for k in klocki:
            if isinstance(k, Naglowek):
                self._wpisz(self.dok.add_heading("", level=k.poziom), k.tresc)
            elif isinstance(k, Akapit):
                self._wpisz(self._akapit(styl, poziom), k.tresc)
            elif isinstance(k, Lista):
                self._lista(k, poziom + 1)
            elif isinstance(k, Tabela):
                self._tabela(k)
            elif isinstance(k, Cytat):
                self.rysuj(k.klocki, poziom, "Quote")
            elif isinstance(k, Kod):
                self._wpisz(self._akapit("No Spacing", poziom), [Kawalek(k.tekst, kod=True)])
                self.dok.add_paragraph().paragraph_format.space_after = Pt(0)
            elif isinstance(k, Kreska):
                self._kreska()
            else:
                w, h = _wymiary(k, self.szer, self.wys * 0.75)
                self.dok.add_picture(io.BytesIO(k.dane), width=Pt(w), height=Pt(h))
                if k.opis:
                    self.dok.inline_shapes[-1]._inline.docPr.set("descr", k.opis)
                    self.dok.paragraphs[-1].paragraph_format.keep_with_next = True
                    self.dok.add_paragraph(k.opis, style="Caption")

    def _akapit(self, styl: str | None, poziom: int):  # noqa: ANN202
        from docx.shared import Pt

        a = self.dok.add_paragraph(style=styl)
        if poziom:
            a.paragraph_format.left_indent = Pt(18 * poziom)
        return a

    def _lista(self, k: Lista, poziom: int) -> None:
        numeracja = self._numeracja(k, poziom)
        for p in k.punkty:
            # Punkt z samą tabelą albo obrazem też ma swój znak na początku.
            pierwszy, reszta = (p[0].tresc, p[1:]) if isinstance(p[0], Akapit) else ([], p)
            a = self.dok.add_paragraph(style="List Paragraph")
            wlasnosci = a._p.get_or_add_pPr().get_or_add_numPr()
            wlasnosci.get_or_add_ilvl().val = 0
            wlasnosci.get_or_add_numId().val = numeracja
            self._wpisz(a, pierwszy)
            self.rysuj(reszta, poziom)

    def _numeracja(self, k: Lista, poziom: int) -> int:
        """Każda lista ma własną numerację: druga lista w piśmie znów zaczyna się od 1, a nie od końca poprzedniej."""
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls, qn

        numbering = self.dok.part.numbering_part.element
        abstrakcyjne = numbering.findall(qn("w:abstractNum"))
        nr = max([int(x.get(qn("w:abstractNumId"))) for x in abstrakcyjne], default=-1) + 1
        if k.od is None:
            format_, od, znak = "bullet", 1, "•" if poziom % 2 else "–"
        else:
            format_, od, znak = "decimal", k.od, f"%1{k.po_numerze}"
        nowy = parse_xml(
            f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{nr}"><w:multiLevelType w:val="singleLevel"/>'
            f'<w:lvl w:ilvl="0"><w:start w:val="{od}"/><w:numFmt w:val="{format_}"/><w:lvlText w:val="{znak}"/>'
            f'<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="{360 * poziom}" w:hanging="360"/></w:pPr></w:lvl>'
            "</w:abstractNum>"
        )
        if abstrakcyjne:
            abstrakcyjne[-1].addnext(nowy)
        else:
            numbering.insert(0, nowy)
        return numbering.add_num(nr).numId

    def _tabela(self, t: Tabela) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls
        from docx.shared import Pt

        u = _uklad(t, self.szer)
        tab = self.dok.add_table(rows=0, cols=len(t.strony), style="Table Grid" if t.naglowek else None)
        tab.autofit = False
        for j, s in enumerate(u.szerokosci):
            tab.columns[j].width = Pt(s)
        strony = {"center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT}
        for nr, wiersz in enumerate(t.wszystkie):
            naglowek = nr == 0 and bool(t.naglowek)
            r = tab.add_row()
            wlasnosci = r._tr.get_or_add_trPr()
            wlasnosci.append(parse_xml(f"<w:cantSplit {nsdecls('w')}/>"))
            if naglowek:
                wlasnosci.append(parse_xml(f"<w:tblHeader {nsdecls('w')}/>"))
            for j, (pole, linia) in enumerate(zip(r.cells, wiersz, strict=True)):
                pole.width = Pt(u.szerokosci[j])
                a = pole.paragraphs[0]
                a.paragraph_format.space_after = Pt(2)
                a.paragraph_format.space_before = Pt(2)
                a.paragraph_format.line_spacing = 1
                a.alignment = strony.get(t.strony[j])
                if naglowek:
                    pole._tc.get_or_add_tcPr().append(
                        parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{TLO_NAGLOWKA}"/>')
                    )
                self._wpisz(a, linia, gruby=naglowek, rozmiar=u.rozmiar)
        self.dok.add_paragraph().paragraph_format.space_after = Pt(4)  # bez tego Word skleja sąsiednie tabele

    def _kreska(self) -> None:
        from docx.oxml import parse_xml
        from docx.oxml.ns import nsdecls

        wlasnosci = self.dok.add_paragraph()._p.get_or_add_pPr()
        wlasnosci.insert_element_before(
            parse_xml(
                f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="4" w:space="1" w:color="{KOLOR_RAMKI}"/></w:pBdr>'
            ),
            "w:shd", "w:tabs", "w:spacing", "w:ind", "w:jc", "w:rPr",
        )  # fmt: skip

    def _wpisz(self, a, linia: Linia, *, gruby: bool = False, rozmiar: float | None = None) -> None:  # noqa: ANN001
        from docx.opc.constants import RELATIONSHIP_TYPE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt, RGBColor

        for k in linia:
            r = a.add_run(k.tekst)
            r.bold = True if gruby or k.gruby else None
            r.italic = True if k.pochyly else None
            r.font.strike = True if k.skreslony else None
            if rozmiar:
                r.font.size = Pt(rozmiar)
            if k.kod:
                r.font.name = "Courier New"
            if k.link:
                r.font.color.rgb = RGBColor.from_string(KOLOR_LINKU)
                r.underline = True
                link = OxmlElement("w:hyperlink")
                link.set(qn("r:id"), a.part.relate_to(k.link, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
                a._p.append(link)
                link.append(r._r)


def _numer_strony(sekcja) -> None:  # noqa: ANN001
    """Numer na dole od drugiej strony: pismo na jedną kartkę go nie potrzebuje."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    sekcja.different_first_page_header_footer = True
    a = sekcja.footer.paragraphs[0]
    a.alignment = WD_ALIGN_PARAGRAPH.CENTER
    a._p.append(parse_xml(f'<w:fldSimple {nsdecls("w")} w:instr=" PAGE "><w:r><w:t>2</w:t></w:r></w:fldSimple>'))


def docx(sciezka: Path, tytul: str, tresc: str, obraz: ObrazZPliku | None = None) -> str:
    """Zapisz dokument Word. Zwraca uwagę dla Kamila albo pusty tekst (tu zawsze pusty: Word dobiera czcionki sam)."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt

    from openkamil.pliki import _czcionki

    _czcionki()  # szerokości kolumn liczymy tą samą czcionką co w PDF
    klocki = czytaj(tytul, tresc, obraz)
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Mm(210), Mm(297)
    s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Mm(20)
    if _w_poziomie(klocki, (s.page_width - s.left_margin - s.right_margin) / 12700):
        s.orientation, s.page_width, s.page_height = WD_ORIENT.LANDSCAPE, Mm(297), Mm(210)
    for jezyk in d.styles.element.iter(qn("w:lang")):
        jezyk.set(qn("w:val"), "pl-PL")
    d.styles["Normal"].paragraph_format.space_after = Pt(8)
    d.styles["Normal"].font.name = "Calibri"  # szablon ma tekst szeryfowy, a nagłówki nie: dwa różne kroje w piśmie
    d.core_properties.title = tytul.strip() or sciezka.stem
    d.core_properties.author = ""
    d.core_properties.comments = ""
    d.core_properties.created = d.core_properties.modified = datetime.now(UTC).replace(tzinfo=None)
    _numer_strony(s)
    _Word(d).rysuj(klocki)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    d.save(str(sciezka))
    tabele_word.wprost(sciezka)
    return ""
