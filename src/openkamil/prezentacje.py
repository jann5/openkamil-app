"""Prezentacje PPTX z opisu slajdów: układ, wielkość tekstu i kolory dobiera kod, a Kamil podaje treść.

- Wykresy i tabele są prawdziwe (człowiek zmieni liczby w PowerPoincie, Keynote albo Google Slides), nie obrazki.
- Kolory i czcionki idą z motywu pliku, więc ta sama treść pasuje do własnego wyglądu i do szablonu firmy.
- Tekst dostaje największy rozmiar, który mieści się w polu. Gdy nie mieści się nawet najmniejszy, `sprawdz` to zgłasza.
- `sprawdz` działa dla każdej prezentacji, także zrobionej przez kogoś innego: tekst poza polem, elementy poza slajdem,
  puste pola szablonu, zbyt mały druk.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from openkamil import obrazy, wykresy
from openkamil import pliki as pl
from openkamil.lamanie import nie_rozdzielaj
from openkamil.pamiec import BladPamieci
from openkamil.uklad_kolumn import liczbowa

MAX_SLAJDOW = 40
MAX_WIERSZY, MAX_KOLUMN = 14, 8
CZCIONKA = "Arial"  # jest na Macu, w Windows i w Google Slides: slajd wszędzie wygląda tak samo
CAL = 914400
SZER, WYS = 13.333, 7.5
MARGINES = 0.7
ROZMIARY = (22, 20, 18, 16, 14)
NAJMNIEJSZY_CZYTELNY = 11
DLUGA_OS = 10  # od takiej rozpiętości PowerPoint dzieli oś co najmniej co 1
BOLD = re.compile(r"\*\*(.+?)\*\*")

_TEKSTY = {"type": "array", "items": {"type": "string"}}
SLAJD = {
    "type": "object",
    "properties": {
        "rodzaj": {
            "type": "string",
            "enum": ["tresc", "tytulowy", "rozdzial"],
            "description": "brak: tresc. tytulowy: pierwszy slajd (tytul, podtytul); rozdzial: przekładka z tytułem",
        },
        "tytul": {"type": "string", "description": "najlepiej wniosek ze slajdu, np. „Sprzedaż wzrosła o 18%”"},
        "podtytul": {"type": "string"},
        "tekst": {"type": "string", "description": "akapit; **pogrubienie**"},
        "punkty": {**_TEKSTY, "description": "krótkie punkty, zwykle 3 do 5; **pogrubienie**"},
        "liczby": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"wartosc": {"type": "string"}, "opis": {"type": "string"}},
                "required": ["wartosc", "opis"],
            },
            "description": "2 do 4 dużych liczb, np. „+18%” i „sprzedaż rok do roku”",
        },
        "kolumny": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"tytul": {"type": "string"}, "punkty": _TEKSTY},
                "required": ["tytul", "punkty"],
            },
            "description": "2 do 4 kolumn obok siebie: porównanie, warianty, etapy",
        },
        "wykres": {
            "type": "object",
            "properties": wykresy.SCHEMAT_DANYCH,
            "required": ["typ", "kategorie", "serie"],
        },
        "tabela": {
            "type": "object",
            "properties": {"naglowki": _TEKSTY, "wiersze": {"type": "array", "items": _TEKSTY}},
            "required": ["naglowki", "wiersze"],
            "description": f"do {MAX_WIERSZY} wierszy i {MAX_KOLUMN} kolumn; więcej daj w XLSX",
        },
        "obraz": {"type": "string", "description": "nazwa pliku PNG albo JPG ze zlecenia"},
        "wniosek": {"type": "string", "description": "jedno zdanie na dole slajdu: co z tego wynika"},
        "zrodlo": {"type": "string", "description": "skąd są dane, drobnym drukiem"},
        "notatki": {"type": "string", "description": "notatki prelegenta, niewidoczne na slajdzie"},
    },
    "required": ["tytul"],
}


@dataclass(frozen=True)
class Pole:
    x: float
    y: float
    w: float
    h: float


# --- mierzenie tekstu ---------------------------------------------------------------------------------------------------
@lru_cache(maxsize=64)
def _font(pt: int, gruby: bool):  # noqa: ANN202
    from PIL import ImageFont

    return ImageFont.truetype(str(pl.CZCIONKI / ("DejaVuSans-Bold.ttf" if gruby else "DejaVuSans.ttf")), pt * 4)


def linie(tekst: str, pt: float, szer: float, gruby: bool = False) -> int:
    """Ile linii zajmie tekst w polu o szerokości `szer` cali. Mierzy DejaVu, która jest szersza od Arial: zwykła o 12%,
    pogrubiona o 16%. Poprawka zostawia mały zapas na inną czcionkę szablonu."""
    f = _font(max(1, round(pt)), gruby)
    miejsce = max(szer, 0.2) * 72 * 4
    waska = 0.86 if gruby else 0.9
    razem = 0
    for akapit in tekst.split("\n"):
        ile, zajete = 1, 0.0
        for slowo in akapit.split(" "):  # twarda spacja nie łamie linii
            d = f.getlength(slowo + " ") * waska
            if zajete and zajete + d > miejsce:
                ile, zajete = ile + 1, 0.0
            zajete += d
            while zajete > miejsce * 1.02 and d > miejsce:  # słowo dłuższe niż linia (np. adres)
                ile, zajete, d = ile + 1, zajete - miejsce, d - miejsce
        razem += ile
    return razem


def _wysokosc(
    akapity: list[str], pt: float, szer: float, odstep: float, wciecie: float = 0.0, gruby: bool = False
) -> float:
    return sum(linie(BOLD.sub(r"\1", a), pt, szer - wciecie, gruby) * pt * 1.2 / 72 + odstep * pt / 72 for a in akapity)


def _dobierz(
    akapity: list[str], pole: Pole, rozmiary: tuple[int, ...], odstep: float, wciecie: float = 0.0, gruby: bool = False
) -> int:
    return next((r for r in rozmiary if _wysokosc(akapity, r, pole.w, odstep, wciecie, gruby) <= pole.h), rozmiary[-1])


# --- rysowanie ----------------------------------------------------------------------------------------------------------
class _Rysunek:
    """Prezentacja w budowie: własny wygląd albo szablon firmy."""

    def __init__(self, szablon: Path | None, kolor: str, logo: Path | None) -> None:
        from pptx import Presentation

        self.wlasny = szablon is None
        try:
            self.p = Presentation(str(szablon) if szablon else None)
        except Exception as e:  # noqa: BLE001 - uszkodzony albo nie-PPTX
            raise BladPamieci(f"szablon się nie otwiera ({type(e).__name__}): potrzebny jest plik PPTX") from e
        self.logo = logo
        if self.wlasny:
            self._wlasny_wyglad(kolor)
        else:
            self._usun_slajdy()
        self.szer, self.wys = self.p.slide_width / CAL, self.p.slide_height / CAL
        self.uklad_tresci, self.uklad_tytulu = self._uklady()

    def _wlasny_wyglad(self, kolor: str) -> None:
        from pptx.opc.constants import RELATIONSHIP_TYPE as RT
        from pptx.util import Emu, Inches

        stara = self.p.slide_width
        self.p.slide_width, self.p.slide_height = Emu(int(SZER * CAL)), Inches(WYS)
        self.p.part._element.sldSz.attrib.pop("type", None)  # noqa: SLF001 - zostałoby „ekran 4:3”
        for warstwa in (self.p.slide_master, *self.p.slide_layouts):  # domyślny plik ma układ 4:3
            for sh in warstwa.placeholders:
                if sh.width:
                    sh.left, sh.width = (
                        int(sh.left * self.p.slide_width / stara),
                        int(sh.width * self.p.slide_width / stara),
                    )
        motyw = self.p.slide_master.part.part_related_by(RT.THEME)
        xml = motyw.blob.decode("utf-8")
        akcenty = [kolor, *(c for c in wykresy.PALETA if c != kolor)]
        for i in range(6):
            xml = re.sub(
                rf"(<a:accent{i + 1}>).*?(</a:accent{i + 1}>)",
                rf'\g<1><a:srgbClr val="{akcenty[i]}"/>\g<2>',
                xml,
                flags=re.S,
            )
        xml = re.sub(r"(<a:dk1>).*?(</a:dk1>)", r'\g<1><a:srgbClr val="1B2333"/>\g<2>', xml, flags=re.S)
        xml = re.sub(r"(<a:dk2>).*?(</a:dk2>)", r'\g<1><a:srgbClr val="5B6577"/>\g<2>', xml, flags=re.S)
        xml = re.sub(r'(<a:(?:major|minor)Font>\s*<a:latin typeface=")[^"]*', rf"\g<1>{CZCIONKA}", xml)
        motyw._blob = xml.encode("utf-8")  # noqa: SLF001 - python-pptx nie ma edycji motywu

    def _usun_slajdy(self) -> None:
        lista = self.p.slides._sldIdLst  # noqa: SLF001
        for el in list(lista):
            self.p.part.drop_rel(el.rId)
            lista.remove(el)

    def _uklady(self):  # noqa: ANN202
        from pptx.enum.shapes import PP_PLACEHOLDER as PH

        stopka = {PH.DATE, PH.FOOTER, PH.SLIDE_NUMBER}
        uklady = list(self.p.slide_layouts)

        def pola(u) -> list:  # noqa: ANN001
            return [x.placeholder_format.type for x in u.placeholders if x.placeholder_format.type not in stopka]

        z_tytulem = [u for u in uklady if {PH.TITLE, PH.CENTER_TITLE} & set(pola(u))]
        if not z_tytulem:
            raise BladPamieci(
                "szablon nie ma układu slajdu z tytułem; zrób prezentację bez szablonu albo podaj inny plik"
            )
        tresc = min(z_tytulem, key=lambda u: (PH.TITLE not in pola(u), len(pola(u))))
        tytul = next((u for u in z_tytulem if PH.SUBTITLE in pola(u)), tresc)
        return tresc, tytul

    # --- elementy ---
    def kolor(self, wypelnienie, nr: int = 1, jasnosc: float = 0.0) -> None:  # noqa: ANN001
        from pptx.enum.dml import MSO_THEME_COLOR as K

        wypelnienie.theme_color = {0: K.TEXT_1, -1: K.BACKGROUND_1, -2: K.TEXT_2}.get(nr) or getattr(K, f"ACCENT_{nr}")
        if jasnosc:
            wypelnienie.brightness = jasnosc

    def tekst(
        self,
        slajd,  # noqa: ANN001
        pole: Pole,
        akapity: list[str],
        *,
        rozmiar: int,
        punkty: bool = False,
        gruby: bool = False,
        kolor: int = 0,
        odstep: float = 0.0,
        srodek: bool = False,
        pion: str = "top",
    ):  # noqa: ANN202
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        from pptx.util import Inches

        ksztalt = slajd.shapes.add_textbox(Inches(pole.x), Inches(pole.y), Inches(pole.w), Inches(pole.h))
        r = ksztalt.text_frame
        r.word_wrap = True
        r.margin_left = r.margin_right = r.margin_top = r.margin_bottom = 0
        r.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}[pion]
        for i, a in enumerate(akapity):
            par = r.paragraphs[0] if i == 0 else r.add_paragraph()
            self._akapit(par, a, rozmiar, gruby, kolor)
            if srodek:
                par.alignment = PP_ALIGN.CENTER
            if odstep and i < len(akapity) - 1:
                from pptx.util import Pt

                par.space_after = Pt(rozmiar * odstep)
        if punkty:
            self._punktory(ksztalt, rozmiar)
        return ksztalt

    def _akapit(self, par, tekst: str, rozmiar: int, gruby: bool, kolor: int) -> None:  # noqa: ANN001
        from pptx.util import Pt

        for i, kawalek in enumerate(BOLD.split(tekst)):
            if not kawalek:
                continue
            run = par.add_run()
            run.text = kawalek
            run.font.size = Pt(rozmiar)
            run.font.bold = True if gruby or i % 2 else None
            self.kolor(run.font.color, kolor)

    @staticmethod
    def _punktory(ksztalt, rozmiar: int) -> None:  # noqa: ANN001
        """Punktory w stylu listy pola, nie w akapitach: podgląd na Macu rysuje wcięcie z akapitu podwójnie."""
        from pptx.oxml import parse_xml
        from pptx.oxml.ns import nsdecls, qn

        wc = int(rozmiar * 1.1 * 12700)
        styl = parse_xml(
            f'<a:lstStyle {nsdecls("a")}><a:lvl1pPr marL="{wc}" indent="-{wc}"><a:buClr><a:schemeClr val="accent1"/></a:buClr>'
            '<a:buFont typeface="Arial"/><a:buChar char="•"/></a:lvl1pPr></a:lstStyle>'
        )
        cialo = ksztalt.text_frame._txBody  # noqa: SLF001
        stary = cialo.find(qn("a:lstStyle"))
        if stary is not None:
            cialo.remove(stary)
        cialo.find(qn("a:bodyPr")).addnext(styl)

    def ramka(self, slajd, pole: Pole, nr: int, jasnosc: float):  # noqa: ANN001, ANN202
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.oxml.ns import qn
        from pptx.util import Inches

        k = slajd.shapes.add_shape(MSO_SHAPE.RECTANGLE, *(Inches(v) for v in (pole.x, pole.y, pole.w, pole.h)))
        k.fill.solid()
        self.kolor(k.fill.fore_color, nr, jasnosc)
        k.line.fill.background()
        efekt = k._element.find(f".//{qn('a:effectRef')}")  # noqa: SLF001 - bez cienia ze stylu kształtu
        if efekt is not None:
            efekt.set("idx", "0")
        return k

    def obraz(self, slajd, plik: Path, pole: Pole, *, prawo: bool = False):  # noqa: ANN001, ANN202
        import io

        from pptx.util import Inches

        o = obrazy.przygotuj(plik)  # HEIC, WEBP i duże zdjęcia: do postaci, którą czyta każdy PowerPoint
        skala = min(pole.w / o.szer, pole.h / o.wys)
        w, h = o.szer * skala, o.wys * skala
        x = pole.x + (pole.w - w if prawo else (pole.w - w) / 2)
        ob = slajd.shapes.add_picture(io.BytesIO(o.dane), *(Inches(v) for v in (x, pole.y + (pole.h - h) / 2, w, h)))
        ob._element.nvPicPr.cNvPr.set("descr", plik.stem)  # noqa: SLF001 - opis dla czytników ekranu
        return ob

    # --- slajdy ---
    def tytulowy(self, s: dict) -> None:
        rozdzial = s.get("rodzaj") == "rozdzial"
        if not self.wlasny:
            self._tytulowy_szablon(s)
            return
        slajd = self.p.slides.add_slide(self.uklad_tresci)
        tlo = slajd.background.fill
        tlo.solid()
        self.kolor(tlo.fore_color, 1, 0.88 if rozdzial else 0.0)
        kolor = 0 if rozdzial else -1
        pole = Pole(1.0, 1.9, self.szer - 2.6, 2.3)
        tytul = _tekst(s, "tytul")
        self._tytul(slajd, tytul, pole, _dobierz([tytul], pole, (46, 40, 36, 32, 28), 0, gruby=True), kolor, "bottom")
        pod = _tekst(s, "podtytul") or _tekst(s, "tekst")
        if pod:
            p2 = Pole(1.0, 4.5, self.szer - 2.6, 1.6)
            self.tekst(
                slajd,
                p2,
                pod.split("\n"),
                rozmiar=_dobierz(pod.split("\n"), p2, (22, 20, 18, 16), 0.2),
                kolor=kolor,
                odstep=0.2,
            )
        if self.logo and not rozdzial:
            # Logo na białym polu: kolorowe logo na kolorowym tle bywa nieczytelne.
            self.ramka(slajd, Pole(self.szer - 3.3, 0.55, 2.6, 1.1), -1, 0)
            self.obraz(slajd, self.logo, Pole(self.szer - 3.15, 0.65, 2.3, 0.9))
        self._notatki(slajd, s)

    def _tytulowy_szablon(self, s: dict) -> None:
        slajd = self.p.slides.add_slide(self.uklad_tytulu)
        if slajd.shapes.title is not None:
            slajd.shapes.title.text = _tekst(s, "tytul")
        pod = _tekst(s, "podtytul") or _tekst(s, "tekst")
        inne = [x for x in slajd.placeholders if x.placeholder_format.idx != 0 and x.has_text_frame]
        for i, x in enumerate(inne):
            if i == 0 and pod:
                x.text = pod
            else:
                x._element.getparent().remove(x._element)  # noqa: SLF001 - puste pole szablonu
        self._notatki(slajd, s)

    def _tytul(self, slajd, tekst: str, pole: Pole | None, rozmiar: int, kolor: int = 0, pion: str = "middle") -> None:  # noqa: ANN001
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        from pptx.util import Inches

        t = slajd.shapes.title
        t.left, t.top, t.width, t.height = (Inches(v) for v in (pole.x, pole.y, pole.w, pole.h))
        r = t.text_frame
        r.word_wrap = True
        r.margin_left = r.margin_right = r.margin_top = r.margin_bottom = 0
        r.vertical_anchor = MSO_ANCHOR.BOTTOM if pion == "bottom" else MSO_ANCHOR.MIDDLE
        self._akapit(r.paragraphs[0], tekst, rozmiar, True, kolor)
        r.paragraphs[0].alignment = PP_ALIGN.LEFT

    def tresc(self, s: dict, nr: int) -> None:
        slajd = self.p.slides.add_slide(self.uklad_tresci)
        for x in list(slajd.placeholders):
            if x.placeholder_format.idx != 0:
                x._element.getparent().remove(x._element)  # noqa: SLF001 - puste pola układu
        tytul, m = _tekst(s, "tytul"), MARGINES
        if self.wlasny:
            pole_t = Pole(m, 0.45, self.szer - 2 * m, 0.95)
            self._tytul(slajd, tytul, pole_t, _dobierz([tytul], pole_t, (30, 28, 26, 24, 22, 20), 0, gruby=True))
            gora, lewo, szer = 1.65, m, self.szer - 2 * m
        else:
            t = slajd.shapes.title
            t.text = tytul
            gora = min((t.top + t.height) / CAL + 0.2, self.wys * 0.4)
            lewo, szer = m * self.szer / SZER, self.szer - 2 * m * self.szer / SZER
        dol = self.wys - (0.75 if self.wlasny else 0.9)
        if _tekst(s, "podtytul"):
            self.tekst(slajd, Pole(lewo, gora - 0.2, szer, 0.35), [_tekst(s, "podtytul")], rozmiar=16, kolor=-2)
            gora += 0.35
        if _tekst(s, "zrodlo"):
            self.tekst(
                slajd,
                Pole(lewo, self.wys - 0.6, szer - 1, 0.25),
                [f"Źródło: {_tekst(s, 'zrodlo')}"],
                rozmiar=11,
                kolor=-2,
            )
        if self.wlasny:
            numer = self.tekst(
                slajd, Pole(self.szer - m - 0.6, self.wys - 0.6, 0.6, 0.25), [str(nr)], rozmiar=11, kolor=-2
            )
            from pptx.enum.text import PP_ALIGN

            numer.text_frame.paragraphs[0].alignment = PP_ALIGN.RIGHT
        if _tekst(s, "wniosek"):
            w = _tekst(s, "wniosek")
            h = 0.3 + linie(w, 18, szer - 0.5, True) * 18 * 1.2 / 72
            self.ramka(slajd, Pole(lewo, dol - h, szer, h), 1, 0.88)
            self.ramka(slajd, Pole(lewo, dol - h, 0.08, h), 1, 0)
            self.tekst(slajd, Pole(lewo + 0.3, dol - h, szer - 0.5, h), [w], rozmiar=18, gruby=True, pion="middle")
            dol -= h + 0.25
        self._zawartosc(slajd, s, Pole(lewo, gora, szer, dol - gora), nr)
        self._notatki(slajd, s)

    def _zawartosc(self, slajd, s: dict, pole: Pole, nr: int) -> None:  # noqa: ANN001
        tekst = [a for a in _tekst(s, "tekst").split("\n") if a.strip()]
        punkty = _teksty(s.get("punkty"), nr, "punkty")
        wizualne = [k for k in ("wykres", "tabela", "obraz", "kolumny") if s.get(k)]
        if s.get("liczby"):
            sam = not (tekst or punkty or wizualne)
            h = min(2.6, pole.h) if sam else 1.45
            self._liczby(slajd, s["liczby"], Pole(pole.x, pole.y + (0.5 if sam else 0), pole.w, h), nr)
            pole = Pole(pole.x, pole.y + h + 0.3, pole.w, pole.h - h - 0.3)
        obok = [k for k in wizualne if k != "kolumny"]
        if len(wizualne) > 2 or (len(wizualne) == 2 and (tekst or punkty)):
            raise BladPamieci(
                f"slajd {nr}: za dużo naraz ({', '.join(wizualne)}{' i tekst' if tekst or punkty else ''}). Na jednym "
                "slajdzie zmieszczą się dwie części; resztę daj na kolejny"
            )
        if "kolumny" in wizualne and (obok or tekst or punkty):
            raise BladPamieci(
                f"slajd {nr}: kolumny zajmują cały slajd; tekst wpisz do kolumn, a wykres daj na kolejny slajd"
            )
        if len(obok) == 2 or (obok and (tekst or punkty)):
            w1 = (pole.w - 0.5) * (0.5 if len(obok) == 2 else 0.6)
            lewe, prawe = Pole(pole.x, pole.y, w1, pole.h), Pole(pole.x + w1 + 0.5, pole.y, pole.w - w1 - 0.5, pole.h)
        else:
            lewe = prawe = pole
        for k, miejsce in zip(obok, (lewe, prawe), strict=False):
            getattr(self, f"_{k}")(slajd, s[k], miejsce, nr)
        if "kolumny" in wizualne:
            self._kolumny(slajd, s["kolumny"], pole, nr)
        if tekst or punkty:
            self._opis(slajd, tekst, punkty, prawe)

    def _opis(self, slajd, tekst: list[str], punkty: list[str], pole: Pole) -> None:  # noqa: ANN001
        rozmiar = next(
            (
                r
                for r in ROZMIARY
                if _wysokosc(tekst, r, pole.w, 0.5) + _wysokosc(punkty, r, pole.w, 0.5, r * 1.1 / 72) <= pole.h
            ),
            ROZMIARY[-1],
        )
        y = pole.y
        if tekst:
            h = _wysokosc(tekst, rozmiar, pole.w, 0.5)
            self.tekst(slajd, Pole(pole.x, y, pole.w, min(h, pole.h)), tekst, rozmiar=rozmiar, odstep=0.5)
            y += h
        if punkty:
            self.tekst(
                slajd,
                Pole(pole.x, y, pole.w, max(0.4, pole.y + pole.h - y)),
                punkty,
                rozmiar=rozmiar,
                punkty=True,
                odstep=0.5,
            )

    def _liczby(self, slajd, lista: object, pole: Pole, nr: int) -> None:  # noqa: ANN001
        pary = (
            [(_tekst(x, "wartosc"), _tekst(x, "opis")) for x in lista if isinstance(x, dict)]
            if isinstance(lista, list)
            else []
        )
        if not 1 <= len(pary) <= 4:
            raise BladPamieci(f"slajd {nr}: liczby: od 1 do 4 pozycji z polami wartosc i opis")
        w = (pole.w - 0.3 * (len(pary) - 1)) / len(pary)
        duze = min(
            _dobierz([v], Pole(0, 0, w - 0.5, pole.h * 0.55), (48, 40, 34, 28, 24), 0, gruby=True) for v, _ in pary
        )
        for i, (v, opis) in enumerate(pary):
            x = pole.x + i * (w + 0.3)
            self.ramka(slajd, Pole(x, pole.y, w, pole.h), 1, 0.9)
            self.tekst(
                slajd,
                Pole(x + 0.25, pole.y + 0.1, w - 0.5, pole.h * 0.55),
                [v],
                rozmiar=duze,
                gruby=True,
                kolor=1,
                pion="middle",
            )
            p2 = Pole(x + 0.25, pole.y + pole.h * 0.62, w - 0.5, pole.h * 0.33)
            self.tekst(slajd, p2, [opis], rozmiar=_dobierz([opis], p2, (18, 16, 14, 12), 0))

    def _kolumny(self, slajd, lista: object, pole: Pole, nr: int) -> None:  # noqa: ANN001
        kol = (
            [(_tekst(k, "tytul"), _teksty(k.get("punkty"), nr, "kolumny")) for k in lista if isinstance(k, dict)]
            if isinstance(lista, list)
            else []
        )
        if not 2 <= len(kol) <= 4:
            raise BladPamieci(f"slajd {nr}: kolumny: od 2 do 4, każda z polami tytul i punkty")
        w = (pole.w - 0.3 * (len(kol) - 1)) / len(kol)
        wn = w - 0.5
        h_tyt = max(linie(t, 20, wn, True) for t, _ in kol) * 20 * 1.2 / 72
        srodek = Pole(0, 0, wn, pole.h - h_tyt - 0.75)
        rozmiar = min(_dobierz(p, srodek, (20, 18, 16, 14, 12), 0.45, 0.28) for _, p in kol)
        h = min(pole.h, h_tyt + 0.75 + max(_wysokosc(p, rozmiar, wn, 0.45, 0.28) for _, p in kol) + 0.1)
        for i, (t, p) in enumerate(kol):
            x = pole.x + i * (w + 0.3)
            self.ramka(slajd, Pole(x, pole.y, w, h), 1, 0.92)
            self.ramka(slajd, Pole(x, pole.y, w, 0.07), 1, 0)
            self.tekst(slajd, Pole(x + 0.25, pole.y + 0.28, wn, h_tyt), [t], rozmiar=20, gruby=True)
            if p:
                self.tekst(
                    slajd,
                    Pole(x + 0.25, pole.y + 0.28 + h_tyt + 0.2, wn, h - h_tyt - 0.65),
                    p,
                    rozmiar=rozmiar,
                    punkty=True,
                    odstep=0.45,
                )

    def _tabela(self, slajd, t: object, pole: Pole, nr: int) -> None:  # noqa: ANN001
        from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
        from pptx.util import Inches, Pt

        t = t if isinstance(t, dict) else {}
        nag = [_ladnie(str(x)) for x in t.get("naglowki") or []]
        wiersze = [
            [("" if c is None else _ladnie(str(c))) for c in w] for w in t.get("wiersze") or [] if isinstance(w, list)
        ]
        if not 1 <= len(nag) <= MAX_KOLUMN or not 1 <= len(wiersze) <= MAX_WIERSZY:
            raise BladPamieci(
                f"slajd {nr}: tabela mieści do {MAX_KOLUMN} kolumn i {MAX_WIERSZY} wierszy (jest {len(nag)} i "
                f"{len(wiersze)}); pokaż najważniejsze, a całość daj w XLSX (xlsx_utworz)"
            )
        if any(len(w) != len(nag) for w in wiersze):
            raise BladPamieci(f"slajd {nr}: każdy wiersz tabeli musi mieć tyle pól, ile jest nagłówków ({len(nag)})")
        wszystkie = [nag, *wiersze]
        dlug = [max(4.0, *(_font(12, w is nag).getlength(w[i]) / 48 for w in wszystkie)) for i in range(len(nag))]
        dlug = [min(d, 40) for d in dlug]
        szer = [pole.w * d / sum(dlug) for d in dlug]

        def wysokosci(pt: int) -> list[float]:
            return [
                max(linie(c, pt, szer[i] - 0.25, w is nag) for i, c in enumerate(w)) * pt * 1.2 / 72 + 0.16
                for w in wszystkie
            ]

        pt = next((r for r in (16, 14, 13, 12, 11) if sum(wysokosci(r)) <= pole.h), 11)
        wys = wysokosci(pt)
        luz = min(0.14, max(0.0, (pole.h - sum(wys)) / len(wys)))
        wys = [h + luz for h in wys]
        ksztalt = slajd.shapes.add_table(
            len(wszystkie), len(nag), *(Inches(v) for v in (pole.x, pole.y, pole.w, sum(wys)))
        )
        tab = ksztalt.table
        liczbowe = [liczbowa([w[i] for w in wiersze]) for i in range(len(nag))]
        for i, w in enumerate(szer):
            tab.columns[i].width = Inches(w)
        for j, wiersz in enumerate(wszystkie):
            tab.rows[j].height = Inches(wys[j])
            razem = j == len(wszystkie) - 1 and wiersz[0].strip().casefold() in ("razem", "suma", "łącznie")
            for i, c in enumerate(wiersz):
                kom = tab.cell(j, i)
                kom.vertical_anchor = MSO_ANCHOR.MIDDLE
                kom.margin_left = kom.margin_right = Inches(0.12)
                kom.margin_top = kom.margin_bottom = Inches(0.04)
                kom.fill.solid()
                self.kolor(
                    kom.fill.fore_color,
                    *((1, 0.0) if j == 0 else (1, 0.85) if razem else (1, 0.94) if j % 2 == 0 else (-1, 0.0)),
                )
                par = kom.text_frame.paragraphs[0]
                self._akapit(par, c, pt, j == 0 or razem, -1 if j == 0 else 0)
                par.font.size = Pt(pt)
                par.alignment = PP_ALIGN.RIGHT if liczbowe[i] else PP_ALIGN.LEFT

    def _obraz(self, slajd, nazwa: object, pole: Pole, nr: int) -> None:  # noqa: ANN001
        if not isinstance(nazwa, Path):
            raise BladPamieci(f"slajd {nr}: obraz: podaj nazwę pliku PNG albo JPG")
        self.obraz(slajd, nazwa, pole)

    def _wykres(self, slajd, opis: object, pole: Pole, nr: int) -> None:  # noqa: ANN001
        from pptx.chart.data import CategoryChartData, XyChartData
        from pptx.enum.chart import XL_CHART_TYPE as T
        from pptx.enum.chart import XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_LABEL_POSITION, XL_TICK_MARK
        from pptx.util import Inches, Pt

        try:
            d = wykresy.dane(opis)
        except BladPamieci as e:
            raise BladPamieci(f"slajd {nr}: {e}") from None
        typ = {
            wykresy.SLUPKI: T.COLUMN_CLUSTERED,
            wykresy.POZIOME: T.BAR_CLUSTERED,
            wykresy.SKUMULOWANE: T.COLUMN_STACKED,
            wykresy.LINIA: T.LINE_MARKERS if len(d.kategorie) <= 24 else T.LINE,
            wykresy.OBSZAR: T.AREA,
            wykresy.KOLO: T.DOUGHNUT,
            wykresy.PUNKTY: T.XY_SCATTER,
        }[d.typ]
        j = d.jednostka.replace('"', "").replace("\\", "")  # znaki zapisu formatu: plik wymagałby naprawy
        jedn = f'"{j}"' if j == "%" else f'" {j}"' if j else ""
        form = "#,##0" + ("." + "0" * d.po_przecinku if d.po_przecinku else "") + jedn
        if d.typ == wykresy.PUNKTY:
            cd = XyChartData(number_format=form)
            for s in d.serie:
                seria = cd.add_series(s.nazwa)
                for x, y in zip(d.x, s.wartosci, strict=True):
                    if y is not None:
                        seria.add_data_point(x, y)
        else:
            cd = CategoryChartData(number_format=form)
            cd.categories = d.kategorie
            for s in d.serie:
                cd.add_series(s.nazwa, s.wartosci)
        w = slajd.shapes.add_chart(typ, *(Inches(v) for v in (pole.x, pole.y, pole.w, pole.h)), cd).chart
        w.has_title = False
        w.font.size = Pt(14 if pole.w > 6 else 12)
        self.kolor(w.font.color, 0)
        kolo = d.typ == wykresy.KOLO
        w.has_legend = len(d.serie) > 1 or kolo
        if w.has_legend:
            w.legend.position = XL_LEGEND_POSITION.RIGHT if kolo else XL_LEGEND_POSITION.TOP
            w.legend.include_in_layout = False
        wykres = w.plots[0]
        if d.typ in (wykresy.SLUPKI, wykresy.POZIOME, wykresy.SKUMULOWANE):
            wykres.gap_width = 55
            wykres.overlap = 100 if d.typ == wykresy.SKUMULOWANE else 0
        etykiety = kolo or (
            len(d.serie) == 1
            and len(d.kategorie) <= wykresy.ETYKIETY_DO
            and d.typ in (wykresy.SLUPKI, wykresy.POZIOME, wykresy.LINIA)
        )
        if etykiety:
            wykres.has_data_labels = True
            e = wykres.data_labels
            e.number_format, e.number_format_is_linked = form, False
            e.show_value = True
            e.font.size = Pt(13)
            if kolo:
                self.kolor(e.font.color, -1)
                e.font.bold = True
            else:
                self.kolor(e.font.color, 0)
                e.position = XL_LABEL_POSITION.ABOVE if d.typ == wykresy.LINIA else XL_LABEL_POSITION.OUTSIDE_END
        self._kolory_wykresu(wykres, d)
        if kolo:
            return
        wart, kat = w.value_axis, w.category_axis
        wart.format.line.fill.background()
        wart.major_tick_mark = kat.major_tick_mark = XL_TICK_MARK.NONE
        kat.format.line.color.rgb = _rgb("C3CAD6")
        kat.tick_label_position = XL_TICK_LABEL_POSITION.LOW
        kat.has_major_gridlines = False
        # na długiej osi podziałka stoi na pełnych liczbach: „20 tys. zł”, a nie „20,0 tys. zł”
        w_osi = [v for s in d.serie for v in s.wartosci if v is not None]
        pelne = w_osi and max(*w_osi, 0) - min(*w_osi, 0 if d.typ != wykresy.LINIA else max(w_osi)) >= DLUGA_OS
        os_ = "#,##0" + jedn if pelne else form
        wart.tick_labels.number_format, wart.tick_labels.number_format_is_linked = os_, False
        if d.typ == wykresy.POZIOME:
            kat.reverse_order = True
        if etykiety and d.typ != wykresy.LINIA:
            wart.visible = False
            wart.has_major_gridlines = False
        else:
            wart.has_major_gridlines = True
            wart.major_gridlines.format.line.color.rgb = _rgb("E4E8EF")
        if d.typ in (wykresy.SLUPKI, wykresy.POZIOME, wykresy.OBSZAR) and all(
            (v or 0) >= 0 for s in d.serie for v in s.wartosci
        ):
            wart.minimum_scale = 0

    def _kolory_wykresu(self, wykres, d: wykresy.Dane) -> None:  # noqa: ANN001
        from pptx.enum.chart import XL_MARKER_STYLE
        from pptx.util import Pt

        osobne = wykresy.kolory(d)
        if d.typ == wykresy.KOLO or osobne:
            for i in range(len(d.kategorie)):
                f = wykres.series[0].points[i].format.fill
                f.solid()
                if osobne and d.kategorie[i] != d.wyroznij:
                    f.fore_color.rgb = _rgb(wykresy.SZARY)
                else:
                    self._akcent(f.fore_color, 0 if osobne else i)
            if d.typ == wykresy.KOLO or d.typ in (wykresy.SLUPKI, wykresy.POZIOME):
                return
        for i, s in enumerate(wykres.series):
            if d.typ == wykresy.LINIA:
                s.smooth = False
                s.format.line.width = Pt(2.75)
                self._akcent(s.format.line.color, i)
            if d.typ in (wykresy.LINIA, wykresy.PUNKTY):
                if d.typ == wykresy.PUNKTY:
                    s.format.line.fill.background()
                s.marker.style, s.marker.size = XL_MARKER_STYLE.CIRCLE, 9 if d.typ == wykresy.PUNKTY else 7
                s.marker.format.fill.solid()
                self._akcent(s.marker.format.fill.fore_color, i)
                s.marker.format.line.fill.background()
            else:
                s.format.fill.solid()
                self._akcent(s.format.fill.fore_color, i)
                if d.typ != wykresy.OBSZAR:
                    s.invert_if_negative = False

    def _akcent(self, kolor, i: int) -> None:  # noqa: ANN001
        """Kolejne serie w kolorach motywu; siódma i dalsze (motyw ma sześć) jaśniej."""
        self.kolor(kolor, i % 6 + 1, 0.4 if i >= 6 else 0.0)

    @staticmethod
    def _notatki(slajd, s: dict) -> None:  # noqa: ANN001
        if _tekst(s, "notatki"):
            slajd.notes_slide.notes_text_frame.text = _tekst(s, "notatki")


def _rgb(hexa: str):  # noqa: ANN202
    from pptx.dml.color import RGBColor

    return RGBColor.from_string(hexa)


def _ladnie(t: str) -> str:
    return nie_rozdzielaj(re.sub(r"[ \t]+", " ", t).strip())


def _tekst(s: dict, pole: str) -> str:
    return _ladnie(str(s.get(pole) or "").replace("\r", ""))


def _teksty(lista: object, nr: int, pole: str) -> list[str]:
    if lista in (None, ""):
        return []
    if not isinstance(lista, list):
        raise BladPamieci(f"slajd {nr}: {pole}: podaj listę tekstów")
    return [t for t in (_ladnie(re.sub(r"^\s*[-•*]\s+", "", " ".join(str(x).split()))) for x in lista) if t]


def zrob(
    sciezka: Path,
    slajdy: object,
    *,
    kolor: str = "",
    logo: Path | None = None,
    szablon: Path | None = None,
    plik: object = None,
) -> int:
    """Zapisuje prezentację, zwraca liczbę slajdów. `plik(nazwa)` zamienia nazwę obrazu na ścieżkę w zleceniu."""
    if (
        not isinstance(slajdy, list)
        or not 1 <= len(slajdy) <= MAX_SLAJDOW
        or not all(isinstance(s, dict) for s in slajdy)
    ):
        raise BladPamieci(f"slajdy: lista od 1 do {MAX_SLAJDOW} slajdów, każdy z polem tytul")
    hexa = (kolor or "").strip().lstrip("#").upper() or wykresy.PALETA[0]
    if not re.fullmatch(r"[0-9A-F]{6}", hexa):
        raise BladPamieci("kolor: zapis szesnastkowy, np. #2F5BEA")
    if _jasnosc(hexa) > 0.6:
        raise BladPamieci(
            f"kolor #{hexa} jest za jasny: biały tekst na nim byłby nieczytelny; podaj ciemniejszy odcień"
        )
    r = _Rysunek(szablon, hexa, logo)
    for nr, s in enumerate(slajdy, 1):
        if not _tekst(s, "tytul"):
            raise BladPamieci(f"slajd {nr}: brakuje tytułu")
        if s.get("obraz") and callable(plik):
            s = {**s, "obraz": plik(str(s["obraz"]))}
        if s.get("rodzaj") in ("tytulowy", "rozdzial"):
            r.tytulowy(s)
        else:
            r.tresc(s, nr)
    r.p.core_properties.title = _tekst(slajdy[0], "tytul")[:250]
    r.p.core_properties.author = ""
    r.p.core_properties.created = r.p.core_properties.modified = datetime.now(UTC).replace(tzinfo=None)
    zakresy_w_calosci(r.p)
    wzorzec_notatek(r.p)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    r.p.save(str(sciezka))
    return len(slajdy)


_ZAKRES = re.compile(r"\d[\d.,]*[–-]\d[\d.,]*%?")


def zakresy_w_calosci(p) -> None:  # noqa: ANN001
    """„1–3” nie zostaje na dwóch liniach: program łamie przy kresce, więc zakres z końca linii przechodzi do następnej.
    Nie wstawiamy niewidocznych znaków, bo wtedy człowiek nie znajdzie „1–3” wyszukiwarką."""
    for slajd in p.slides:
        for k in slajd.shapes:
            if not k.has_text_frame or k.is_placeholder or not k.width:
                continue
            r = k.text_frame
            szer = (k.width - r.margin_left - r.margin_right) / CAL
            for par in r.paragraphs:
                rozmiar = max((x.font.size.pt for x in par.runs if x.font.size), default=0)
                gruby = all(x.font.bold for x in par.runs)
                if rozmiar and (gdzie := _na_dwoch_liniach(par.text, rozmiar, szer, gruby)) is not None:
                    _nowa_linia(par, gdzie)


def _na_dwoch_liniach(tekst: str, pt: float, szer: float, gruby: bool) -> int | None:
    """Początek zakresu, w którym wypada koniec linii. Kilka szerokości pisma, bo komputer może mieć inną czcionkę."""
    f = _font(max(1, round(pt)), gruby)
    miejsce = szer * 72 * 4
    for waska in (0.84, 0.87, 0.9, 0.94):
        zajete, od = 0.0, 0
        for slowo in re.split(r"(?<=[ \v])", tekst):
            d = f.getlength(slowo.rstrip(" \v")) * waska
            if zajete and zajete + d > miejsce:
                m = _ZAKRES.search(slowo)
                poczatek = re.search(r"[–-]", slowo)
                if m and poczatek and zajete + f.getlength(slowo[: poczatek.start()]) * waska <= miejsce:
                    return od
                zajete = 0.0
            zajete = 0.0 if slowo.endswith("\v") else zajete + f.getlength(slowo) * waska
            od += len(slowo)
    return None


def _nowa_linia(par, gdzie: int) -> None:  # noqa: ANN001
    """Miękki koniec linii przed znakiem `gdzie`, bez zmiany wyglądu tekstu po obu stronach."""
    from copy import deepcopy

    from pptx.oxml.ns import qn

    for el in par._p.iterchildren(qn("a:r"), qn("a:br")):  # noqa: SLF001
        ile = len(el.findtext(qn("a:t"), "")) if el.tag == qn("a:r") else 1
        if gdzie >= ile:
            gdzie -= ile
            continue
        r = next(x for x in par.runs if x._r is el)  # noqa: SLF001
        przed, po = r.text[:gdzie].rstrip(" "), r.text[gdzie:]
        nowy = deepcopy(r._r)  # noqa: SLF001
        r.text = przed
        nowy.find(qn("a:t")).text = po
        lamanie = r._r.makeelement(qn("a:br"), {})  # noqa: SLF001
        if (wyglad := r._r.find(qn("a:rPr"))) is not None:  # noqa: SLF001
            lamanie.append(deepcopy(wyglad))
        r._r.addnext(lamanie)  # noqa: SLF001
        lamanie.addnext(nowy)
        return


def wzorzec_notatek(p) -> None:  # noqa: ANN001
    """python-pptx dokłada notatki, ale nie wpisuje ich wzorca do prezentacji: podgląd na Macu (Finder, Mail) wtedy wisi."""
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx.oxml.ns import qn

    el = p.part._element  # noqa: SLF001
    if el.find(qn("p:notesMasterIdLst")) is not None:
        return
    rid = next((k for k, r in p.part.rels.items() if r.reltype == RT.NOTES_MASTER), None)
    if rid is None:
        return
    lista = el.makeelement(qn("p:notesMasterIdLst"), {})
    lista.append(lista.makeelement(qn("p:notesMasterId"), {qn("r:id"): rid}))
    el.find(qn("p:sldMasterIdLst")).addnext(lista)


def _jasnosc(hexa: str) -> float:
    k = [int(hexa[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    k = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in k]
    return 0.2126 * k[0] + 0.7152 * k[1] + 0.0722 * k[2]


# --- sprawdzenie układu -------------------------------------------------------------------------------------------------
def sprawdz(plik: Path) -> list[str]:
    """Co wygląda źle na slajdach, policzone z pliku: tekst poza polem, elementy poza slajdem, puste pola, mały druk."""
    from pptx import Presentation

    p = Presentation(str(plik))
    uwagi = []
    for nr, slajd in enumerate(p.slides, 1):
        for k in slajd.shapes:
            if k.width is None or k.left is None:
                continue
            nazwa = (k.text_frame.text.strip().replace("\n", " ")[:40] if k.has_text_frame else "") or k.name
            zapas = CAL // 50
            if (
                k.left < -zapas
                or k.top < -zapas
                or k.left + k.width > p.slide_width + zapas
                or k.top + k.height > p.slide_height + zapas
            ):
                uwagi.append(f"slajd {nr}: „{nazwa}” wystaje poza slajd")
            if not k.has_text_frame:
                continue
            if k.is_placeholder and not k.text_frame.text.strip():
                uwagi.append(f"slajd {nr}: puste pole „{k.name}” (usuń je albo wypełnij)")
                continue
            uwagi += [f"slajd {nr}: {u}" for u in _uwagi_tekstu(k, nazwa)]
    return uwagi


def _uwagi_tekstu(k, nazwa: str) -> list[str]:  # noqa: ANN001
    r = k.text_frame
    h, najmniejszy = 0.0, 999.0
    szer = (k.width - r.margin_left - r.margin_right) / CAL
    for par in r.paragraphs:
        rozmiary = [x.font.size.pt for x in par.runs if x.font.size]
        if not par.text.strip():
            continue
        if not rozmiary:
            return []  # rozmiar z szablonu: PowerPoint sam go dopasowuje, nie zgadujemy
        pt = max(rozmiary)
        najmniejszy = min(najmniejszy, *rozmiary)
        odstep = par.space_after.pt if par.space_after is not None and hasattr(par.space_after, "pt") else 0
        h += linie(par.text, pt, szer, all(x.font.bold for x in par.runs)) * pt * 1.2 / 72 + odstep / 72
    wynik = []
    miejsce = (k.height - r.margin_top - r.margin_bottom) / CAL
    if miejsce > 0 and h > miejsce * 1.08 + 0.05:  # pole bez wysokości rośnie samo z tekstem
        wynik.append(
            f"tekst „{nazwa}” nie mieści się w polu (potrzeba ok. {round(h / miejsce * 100)}% miejsca): skróć go albo podziel na dwa slajdy"
        )
    if najmniejszy < NAJMNIEJSZY_CZYTELNY:
        wynik.append(f"tekst „{nazwa}” ma {najmniejszy:g} pt: z ekranu nie da się go przeczytać")
    return wynik
