"""Etykiety prosto z listy: towar z kodem kreskowym albo QR, ceny, adresy, identyfikatory. PDF pasuje do arkusza naklejek
A4 albo do drukarki etykiet z rolki.

Dane idą z listy prosto na etykietę. Kod, który by się nie zeskanował albo znaczył co innego, nie jest drukowany: wiersz
wraca w pominiętych z powodem.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil import pliki as pl
from openkamil import seria
from openkamil.pamiec import BladPamieci

MM = 72 / 25.4
A4 = (210.0, 297.0)
MAX_ETYKIET = 5000
MAX_KOPII = 1000
EAN13, EAN8, CODE128, QR = "EAN-13", "EAN-8", "Code 128", "QR"
RODZAJE = ("auto", EAN13, EAN8, CODE128, QR)
WIELKOSCI = {"duża": 1.9, "zwykła": 1.0, "mała": 0.8}
MIN_KRESKA = 0.19  # mm; cieńszych kresek zwykły czytnik i drukarka nie rozróżniają
MIN_PUNKT = 0.38  # mm; najmniejszy kwadracik QR, który łapie telefon
MIN_PISMO, MAX_PISMO = 5.0, 26.0


@dataclass(frozen=True)
class Arkusz:
    """Rozkład naklejek na kartce w milimetrach; siatka stoi na środku kartki, jak na gotowych arkuszach."""

    szer: float
    wys: float
    kolumn: int
    rzedow: int
    odstep: float = 0
    kartka: tuple[float, float] = A4

    @property
    def na_stronie(self) -> int:
        return self.kolumn * self.rzedow

    @property
    def opis(self) -> str:
        if self.na_stronie == 1:
            return f"{_mm(self.szer)}×{_mm(self.wys)} mm, każda na osobnej stronie (rolka)"
        return f"{_mm(self.szer)}×{_mm(self.wys)} mm, {self.kolumn}×{self.rzedow}, {self.na_stronie} na kartce A4"

    def miejsce(self, i: int) -> tuple[float, float]:
        """Lewy górny róg i-tej naklejki, od lewej i od góry."""
        k, r = i % self.kolumn, i // self.kolumn
        lewo = (self.kartka[0] - self.kolumn * self.szer - (self.kolumn - 1) * self.odstep) / 2
        gora = (self.kartka[1] - self.rzedow * self.wys) / 2
        return lewo + k * (self.szer + self.odstep), gora + r * self.wys


# Popularne arkusze A4 z polskich sklepów papierniczych.
ARKUSZE = (
    Arkusz(70, 37, 3, 8),
    Arkusz(70, 36, 3, 8),
    Arkusz(63.5, 38.1, 3, 7, 2.54),
    Arkusz(99.1, 38.1, 2, 7, 2.5),
    Arkusz(99.1, 67.7, 2, 4, 2.5),
    Arkusz(38.1, 21.2, 5, 13, 2.54),
    Arkusz(48.5, 25.4, 4, 11),
    Arkusz(52.5, 29.7, 4, 10),
    Arkusz(70, 29.7, 3, 10),
    Arkusz(70, 42.4, 3, 7),
    Arkusz(105, 37, 2, 8),
    Arkusz(105, 42.4, 2, 7),
    Arkusz(105, 57, 2, 5),
    Arkusz(105, 74, 2, 4),
    Arkusz(105, 148.5, 2, 2),
    Arkusz(210, 297, 1, 1),
)


@dataclass(frozen=True)
class Linia:
    tekst: str
    wielkosc: float = 1.0
    gruba: bool = False


@dataclass
class Etykieta:
    nr: int  # wiersz listy
    linie: list[Linia]
    kod: str = ""
    kopii: int = 1


@dataclass
class Wynik:
    arkusz: Arkusz
    skad: str
    etykiet: int = 0
    stron: int = 0
    rodzaj: str = ""
    pominiete: list[str] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)


def _mm(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def arkusz(
    rozmiar: str, *, rolka: bool = False, kolumn: int = 0, rzedow: int = 0, odstep: float | None = None
) -> Arkusz:
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*[x×*na ]+\s*(\d+(?:[.,]\d+)?)\s*(?:mm)?\s*", rozmiar.lower())
    if not m:
        raise BladPamieci("rozmiar: szerokość x wysokość naklejki w mm, np. „70x37”, „50x30”")
    szer, wys = (float(x.replace(",", ".")) for x in m.groups())
    if not (15 <= szer <= 210 and 8 <= wys <= 297):
        raise BladPamieci("rozmiar naklejki: szerokość od 15 do 210 mm, wysokość od 8 do 297 mm")
    if rolka:
        return Arkusz(szer, wys, 1, 1, 0, (szer, wys))
    if not (kolumn or rzedow or odstep is not None):
        for a in ARKUSZE:
            if abs(a.szer - szer) < 0.3 and abs(a.wys - wys) < 0.3:
                return a
    odstep = odstep or 0
    kolumn = kolumn or int((A4[0] + odstep + 0.5) // (szer + odstep))
    rzedow = rzedow or int((A4[1] + 0.5) // wys)
    if kolumn * szer + (kolumn - 1) * odstep > A4[0] + 0.6 or rzedow * wys > A4[1] + 0.6:
        raise BladPamieci(
            f"{kolumn}×{rzedow} naklejek {_mm(szer)}×{_mm(wys)} mm nie mieści się na A4 (210×297 mm); sprawdź liczby na "
            "opakowaniu"
        )
    return Arkusz(szer, wys, kolumn, rzedow, odstep)


# --- kody --------------------------------------------------------------------------------------------------------------


def _ean_ok(t: str) -> bool:
    if not re.fullmatch(r"\d{8}|\d{13}", t):
        return False
    c = [int(x) for x in reversed(t)]
    return (sum(c[2::2]) + 3 * sum(c[1::2]) + c[0]) % 10 == 0


def _ean(t: str) -> str:
    """EAN gotowy do druku albo pusto. Zera z początku gubi Excel, a 12 cyfr z USA to ten sam kod z zerem na początku."""
    cyfry = re.sub(r"[\s-]", "", t)
    if _ean_ok(cyfry):
        return cyfry
    if re.fullmatch(r"\d{9,12}", cyfry) and _ean_ok(cyfry.zfill(13)):
        return cyfry.zfill(13)
    return ""


def _rodzaj(kody: list[str], chciany: str) -> str:
    """Jeden rodzaj kodu dla całej listy. Gdy większość to poprawne EAN-y, reszta jest pomyłką, a nie innym kodem."""
    if chciany != "auto":
        return chciany
    ean = [_ean(k) for k in kody]
    if sum(map(bool, ean)) * 2 >= len(kody):
        return EAN8 if all(len(k) == 8 for k in ean if k) else EAN13
    if any(len(k) > 32 or not re.fullmatch(r"[ -~]+", k) for k in kody):
        return QR
    return CODE128


def _sprawdz_kod(kod: str, rodzaj: str) -> tuple[str, str]:
    """Kod gotowy do druku i powód, gdy się nie nadaje."""
    if rodzaj in (EAN13, EAN8):
        cyfry = re.sub(r"[\s-]", "", kod)
        if gotowy := _ean(cyfry):
            if rodzaj == EAN8 and len(gotowy) != 8:
                return "", f"kod {kod} ma {len(cyfry)} cyfr, a EAN-8 ma 8"
            return gotowy, ""
        if not cyfry.isdigit():
            return "", f"„{kod}” to nie EAN, bo ma inne znaki niż cyfry"
        if len(cyfry) not in (8, 13):
            return "", f"kod {kod} ma {len(cyfry)} cyfr, a EAN ma 13 albo 8"
        return "", f"kod {kod} ma pomyłkę w którejś cyfrze (nie zgadza się cyfra kontrolna)"
    if rodzaj == CODE128 and not re.fullmatch(r"[ -~]{1,80}", kod):
        return "", f"„{kod[:40]}” ma polskie litery albo jest za długi na kod kreskowy; użyj QR"
    if rodzaj == QR and len(kod.encode()) > 800:
        return "", "treść jest za długa na kod QR (do 800 znaków)"
    return kod, ""


@dataclass(frozen=True)
class _Kod:
    """Kod kreskowy: miejsca i szerokości kresek w modułach albo siatka QR."""

    modulow: int
    kreski: tuple[tuple[int, int], ...] = ()
    siatka: tuple[tuple[bool, ...], ...] = ()


_L = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
_PARZYSTOSC = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")


def _kod_ean(t: str) -> _Kod:
    def cyfra(c: str, zestaw: str) -> str:
        w = _L[int(c)]
        if zestaw == "L":
            return w
        prawy = "".join("10"[int(x)] for x in w)
        return prawy if zestaw == "R" else prawy[::-1]

    lewe, prawe = (t[1:7], t[7:]) if len(t) == 13 else (t[:4], t[4:])
    zestawy = _PARZYSTOSC[int(t[0])] if len(t) == 13 else "LLLL"
    bity = "101" + "".join(map(cyfra, lewe, zestawy)) + "01010" + "".join(cyfra(c, "R") for c in prawe) + "101"
    return _Kod(len(bity), tuple((m.start(), len(m[0])) for m in re.finditer("1+", bity)))


def _kod(t: str, rodzaj: str) -> _Kod:
    if rodzaj in (EAN13, EAN8):
        return _kod_ean(t)
    if rodzaj == CODE128:
        from reportlab.graphics.barcode.code128 import Code128

        k = Code128(t, barWidth=1, barHeight=1, quiet=0)
        k.validate()
        k.encode()
        k.decompose()
        x, kreski = 0, []
        for z in k.decomposed:  # duże litery to kreski, małe to przerwy; A/a = 1 moduł
            szer = ord(z.lower()) - 96
            if z.isupper():
                kreski.append((x, szer))
            x += szer
        return _Kod(x, tuple(kreski))
    from reportlab.graphics.barcode.qrencoder import QR8bitByte, QRCode, QRErrorCorrectLevel

    q = QRCode(None, QRErrorCorrectLevel.M)
    q.addData(t if t.isascii() else QR8bitByte(t))
    q.make()
    n = q.getModuleCount()
    return _Kod(n, siatka=tuple(tuple(bool(q.isDark(r, k)) for k in range(n)) for r in range(n)))


# --- rysowanie ---------------------------------------------------------------------------------------------------------


def _szerokosc(t: str, pismo: float, gruba: bool) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return stringWidth(t, "Kamil-B" if gruba else "Kamil", pismo)


def _zlam(t: str, pismo: float, gruba: bool, szer: float) -> list[str]:
    """Tekst w wierszach nie szerszych niż miejsce. Za długie słowo (np. symbol) dzieli się w środku."""
    wiersze, biezacy = [], ""
    for slowo in t.split():
        proba = f"{biezacy} {slowo}".strip()
        if _szerokosc(proba, pismo, gruba) <= szer:
            biezacy = proba
            continue
        if biezacy:
            wiersze.append(biezacy)
        while _szerokosc(slowo, pismo, gruba) > szer and len(slowo) > 1:
            n = len(slowo) - 1
            while n > 1 and _szerokosc(slowo[:n], pismo, gruba) > szer:
                n -= 1
            wiersze.append(slowo[:n])
            slowo = slowo[n:]
        biezacy = slowo
    return [*wiersze, biezacy] if biezacy else wiersze


INTERLINIA = 1.2


def _uloz(linie: list[Linia], pismo: float, szer: float) -> tuple[list[tuple[str, float, bool]], float]:
    wiersze = []
    for x in linie:
        p = pismo * x.wielkosc
        wiersze += [(t, p, x.gruba) for t in _zlam(x.tekst, p, x.gruba, szer)]
    return wiersze, sum(p * INTERLINIA for _, p, _ in wiersze)


def _dziala(linie: list[Linia], pismo: float, szer: float, wys: float) -> bool:
    if _uloz(linie, pismo, szer)[1] > wys:
        return False
    # Słowo przecięte w środku to za duże pismo, chyba że nawet najmniejsze go nie zmieści.
    return pismo <= MIN_PISMO or all(
        _szerokosc(s, pismo * x.wielkosc, x.gruba) <= szer for x in linie for s in x.tekst.split()
    )


def _pismo(linie: list[Linia], szer: float, wys: float) -> float:
    """Największe pismo, przy którym cały tekst się mieści; 0, gdy nie mieści się nawet najmniejsze."""
    if not linie:
        return MAX_PISMO
    p = MAX_PISMO
    while p >= MIN_PISMO:
        if _dziala(linie, p, szer, wys):
            return p
        p -= 0.5
    return 0


@dataclass(frozen=True)
class _Uklad:
    """Gdzie na etykiecie jest tekst, a gdzie kod (w punktach, od lewego górnego rogu naklejki)."""

    tekst: tuple[float, float, float, float]
    kod: tuple[float, float, float, float] | None
    srodek: bool


def _uklad(a: Arkusz, rodzaj: str, jest_tekst: bool, srodek: bool | None) -> _Uklad:
    w, h = a.szer * MM, a.wys * MM
    m = min(3.0, max(1.2, min(a.szer, a.wys) * 0.07)) * MM
    # Zwykła drukarka nie drukuje do 4 mm od brzegu kartki, a przy naklejkach bez marginesu to brzeg naklejki.
    boczny = max(m, 4 * MM - a.miejsce(0)[0] * MM) if a.na_stronie > 1 else m
    x, y, szer, wys = boczny, m, w - 2 * boczny, h - 2 * m
    if not rodzaj:
        return _Uklad((x, y, szer, wys), None, bool(srodek))
    if rodzaj == QR:
        if not jest_tekst:
            bok = min(szer, wys)
            return _Uklad((x, y, 0, 0), ((w - bok) / 2, (h - bok) / 2, bok, bok), True)
        if w >= h * 1.2:  # leżąca: kod z lewej, tekst obok
            bok = min(wys, szer * 0.45)
            odstep = 2 * MM
            return _Uklad(
                (x + bok + odstep, y, szer - bok - odstep, wys), (x, y + (wys - bok) / 2, bok, bok), bool(srodek)
            )
        bok = min(szer, wys * 0.6)
        return _Uklad((x, y, szer, wys - bok - MM), ((w - bok) / 2, y + wys - bok, bok, bok), srodek is not False)
    wys_kodu = wys if not jest_tekst else max(min(wys * 0.5, 22 * MM), min(9 * MM, wys * 0.6))
    return _Uklad((x, y, szer, wys - wys_kodu - 0.6 * MM), (x, y + wys - wys_kodu, szer, wys_kodu), srodek is not False)


def _modul(u: _Uklad, k: _Kod, rodzaj: str) -> float:
    """Szerokość jednej kreski w mm razem z pustym polem po bokach, bez którego czytnik nie złapie kodu."""
    _, _, szer, wys = u.kod
    if rodzaj == QR:
        return min(szer, wys) / (k.modulow + 4) / MM
    puste = 18 if rodzaj == EAN13 else 14 if rodzaj == EAN8 else 20
    return min(szer / (k.modulow + puste) / MM, 0.4)


def _rysuj_kod(c: Any, x0: float, y0: float, u: _Uklad, k: _Kod, tresc: str, rodzaj: str) -> None:
    x, y, szer, wys = u.kod
    m = _modul(u, k, rodzaj) * MM
    if rodzaj == QR:
        bok = m * k.modulow
        lewo, gora = x0 + x + (szer - bok) / 2, y0 - y - (wys - bok) / 2
        sciezka = c.beginPath()
        for r, wiersz in enumerate(k.siatka):
            od = None
            for i, ciemny in enumerate((*wiersz, False)):
                if ciemny and od is None:
                    od = i
                elif not ciemny and od is not None:
                    sciezka.rect(lewo + od * m, gora - (r + 1) * m, (i - od) * m, m * 1.02)
                    od = None
        c.drawPath(sciezka, stroke=0, fill=1)
        return
    pismo = min(9.0, max(6.0, wys * 0.2))
    while (ile := _szerokosc(tresc, pismo, False)) > szer and pismo > 4:
        pismo -= 0.5
    lewo = x0 + x + (szer - m * k.modulow) / 2
    dol = y0 - y - wys + pismo * 1.1
    sciezka = c.beginPath()
    for od, dl in k.kreski:
        sciezka.rect(lewo + od * m, dol, dl * m, wys - pismo * 1.1)
    c.drawPath(sciezka, stroke=0, fill=1)
    c.setFont("Kamil", pismo)
    c.drawString(x0 + x + (szer - ile) / 2, dol - pismo * 0.9, tresc)


def _rysuj_tekst(c: Any, x0: float, y0: float, u: _Uklad, linie: list[Linia], pismo: float) -> None:
    x, y, szer, wys = u.tekst
    wiersze, razem = _uloz(linie, pismo, szer)
    gora = y0 - y - max(wys - razem, 0) / 2
    for t, p, gruba in wiersze:
        c.setFont("Kamil-B" if gruba else "Kamil", p)
        c.drawString(x0 + x + ((szer - _szerokosc(t, p, gruba)) / 2 if u.srodek else 0), gora - p * 0.95, t)
        gora -= p * INTERLINIA


# --- całość ------------------------------------------------------------------------------------------------------------


def _wypelnij(szablon: str, dane: seria._Dane, w: seria.Wiersz, i: int) -> str:
    """Tekst z danymi z wiersza; pusty, gdy wszystkie pola są puste („ul. {Ulica}” bez ulicy znika w całości)."""
    pola = [m[1] for m in seria.POLE.finditer(szablon)]
    if pola and not any(dane.wartosc(n, w, i).strip() for n in pola):
        return ""
    return " ".join(seria.POLE.sub(lambda m: dane.wartosc(m[1], w, i), szablon).split())


def _kopii(t: str, nr: int) -> tuple[int, str]:
    t = t.strip()
    m = re.fullmatch(r"(\d[\d\s]*)(?:[.,]0+)?(?:\s*szt\.?)?", t)
    if not m:
        return 0, f"liczba etykiet „{t}” to nie liczba" if t else "brak liczby etykiet"
    n = int(re.sub(r"\s", "", m[1]))
    return n, f"liczba etykiet {n}, a najwięcej {MAX_KOPII} na wiersz" if n > MAX_KOPII else ""


def zrob(
    cel: Path,
    lista: seria.Lista,
    a: Arkusz,
    linie: list[Linia],
    *,
    kod: str = "",
    rodzaj: str = "auto",
    kopie: str = "1",
    wiersze: str = "",
    od_naklejki: int = 1,
    srodek: bool | None = None,
    ramka: bool = False,
) -> Wynik:
    dane, wynik = seria._Dane(lista, "1"), Wynik(a, lista.skad)
    etykiety: list[Etykieta] = []
    for i, w in enumerate(seria._wybrane(wiersze, lista)):
        gotowe = [Linia(t, x.wielkosc, x.gruba) for x in linie if (t := _wypelnij(x.tekst, dane, w, i))]
        tresc = _wypelnij(kod, dane, w, i) if kod else ""
        ile, zle = _kopii(_wypelnij(kopie, dane, w, i), w.nr)
        if kod and not tresc:
            zle = "brak kodu"
        elif not gotowe and not tresc:
            continue
        if zle:
            wynik.pominiete.append(f"wiersz {w.nr}{f' ({gotowe[0].tekst[:40]})' if gotowe else ''}: {zle}")
        elif ile:
            etykiety.append(Etykieta(w.nr, gotowe, tresc, ile))
    if etykiety and kod:
        wynik.rodzaj = _rodzaj([e.kod for e in etykiety], rodzaj)
        dobre = []
        for e in etykiety:
            e.kod, zle = _sprawdz_kod(e.kod, wynik.rodzaj)
            if zle:
                wynik.pominiete.append(f"wiersz {e.nr}{f' ({e.linie[0].tekst[:40]})' if e.linie else ''}: {zle}")
            else:
                dobre.append(e)
        etykiety = dobre
    if not etykiety:
        raise BladPamieci(
            "żadnej etykiety nie da się zrobić. "
            + ("; ".join(wynik.pominiete[:10]) or "Lista nie ma danych w tych polach")
        )
    wynik.etykiet = sum(e.kopii for e in etykiety)
    if wynik.etykiet > MAX_ETYKIET:
        raise BladPamieci(f"to {wynik.etykiet} etykiet, a naraz robię do {MAX_ETYKIET}; zrób je częściami (wiersze)")
    if not 1 <= od_naklejki <= a.na_stronie:
        raise BladPamieci(f"od_naklejki: od 1 do {a.na_stronie}, bo tyle naklejek ma kartka")
    _narysuj(cel, a, etykiety, wynik, od_naklejki - 1, srodek, ramka)
    if wynik.rodzaj not in (EAN13, EAN8):  # zera na początku EAN-u wracają same
        wynik.uwagi += seria._zgubione_cyfry(lista, dane.uzyte)
    wynik.uwagi += [u for u in lista.uwagi if "ukrytych wierszy" not in u]
    return wynik


def _narysuj(
    cel: Path, a: Arkusz, etykiety: list[Etykieta], wynik: Wynik, pomin: int, srodek: bool | None, ramka: bool
) -> None:
    from reportlab.pdfgen import canvas

    pl._czcionki()
    jest_tekst = any(e.linie for e in etykiety)
    kody = [_kod(e.kod, wynik.rodzaj) if wynik.rodzaj else None for e in etykiety]
    u = _uklad(a, wynik.rodzaj, jest_tekst, srodek)
    if wynik.rodzaj:
        modul = min(_modul(u, k, wynik.rodzaj) for k in kody)
        prog = MIN_PUNKT if wynik.rodzaj == QR else MIN_KRESKA
        if modul < prog:
            najdluzszy = max(etykiety, key=lambda e: len(e.kod)).kod
            inny = "większą naklejkę" if wynik.rodzaj == QR else "większą naklejkę albo rodzaj_kodu QR"
            raise BladPamieci(
                f"kod „{najdluzszy[:40]}” na naklejce {_mm(a.szer)}×{_mm(a.wys)} mm byłby za drobny dla czytnika; weź "
                f"{inny}"
            )
    pisma = [_pismo(e.linie, u.tekst[2], u.tekst[3]) if e.linie else MAX_PISMO for e in etykiety]
    if zle := [e.nr for e, p in zip(etykiety, pisma, strict=True) if not p]:
        raise BladPamieci(
            f"tekst z wierszy {seria._numery(zle)} nie mieści się na naklejce {_mm(a.szer)}×{_mm(a.wys)} mm nawet drobnym "
            "pismem; daj mniej linii albo większą naklejkę"
        )
    # Wspólne pismo dla całej listy: mniejsze mają tylko te etykiety, na których tekst jest wyjątkowo długi.
    wspolne = sorted(pisma)[len(pisma) // 10]
    if drobne := [e.nr for e, p in zip(etykiety, pisma, strict=True) if p < 6]:
        wynik.uwagi.append(f"Bardzo drobne pismo przez długi tekst: wiersze {seria._numery(drobne)}.")
    c = canvas.Canvas(str(cel), pagesize=(a.kartka[0] * MM, a.kartka[1] * MM))
    c.setTitle(cel.stem)
    i = pomin
    for e, k, p in zip(etykiety, kody, pisma, strict=True):
        for _ in range(e.kopii):
            if i == a.na_stronie:
                c.showPage()
                i = 0
            lewo, gora = a.miejsce(i)
            x0, y0 = lewo * MM, (a.kartka[1] - gora) * MM
            if ramka:
                c.setLineWidth(0.3)
                c.setStrokeGray(0.7)
                c.rect(x0, y0 - a.wys * MM, a.szer * MM, a.wys * MM)
            if e.linie:
                _rysuj_tekst(c, x0, y0, u, e.linie, min(p, wspolne))
            if k:
                _rysuj_kod(c, x0, y0, u, k, e.kod, wynik.rodzaj)
            i += 1
    wynik.stron = c.getPageNumber()
    c.save()
