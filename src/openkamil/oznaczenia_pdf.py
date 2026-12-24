"""Oznaczenia w PDF: zakreślony tekst i komentarze, które widać i da się usunąć w każdym czytniku. Treść strony zostaje."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from openkamil import oznaczenia, uwagi_pdf
from openkamil.oznaczenia import AUTOR
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

_DOMYSLNY = "żółty"
_ZAKRESLENIA = ("/Highlight", "/Underline", "/Squiggly", "/StrikeOut")
_DYMEK = 18.0
Prostokat = tuple[float, float, float, float]


def oznacz(d: Any, z: dict) -> str:
    """Kolor i komentarz przy tekście (znajdz) albo sam komentarz w miejscu strony (strona, x i y)."""
    tresc = str(z.get("komentarz") or "").strip()
    if "komentarz" in z and z["komentarz"] is not None and not tresc:
        raise BladPamieci("komentarz: treść komentarza")
    if not z.get("znajdz"):
        if not tresc:
            raise BladPamieci(
                "kolor w PDF zaznacza tekst: podaj też znajdz. W wybranym miejscu strony da się dać komentarz"
            )
        nr, x, y = d.punkt(z)
        _dodaj(d, nr, "/Text", (x, y - _DYMEK, x + _DYMEK, y), "FFFF00", tresc)
        return f"komentarz na stronie {nr + 1}: „{skrot(tresc, 60)}”"
    szukane, ktore = str(z["znajdz"]), z.get("ktore")
    trafienia = d.szukaj(szukane, z.get("strona"))
    ile = len(trafienia)
    if ktore is not None:
        trafienia = [d.jedno(trafienia, szukane, ktore)]
    rgb = oznaczenia.kolor(z.get("kolor") or _DOMYSLNY)
    if rgb is None:
        if tresc:
            raise BladPamieci(
                "komentarz w PDF stoi przy zaznaczonym tekście, więc podaj kolor inny niż „brak” albo żaden"
            )
        return _bez_koloru(d, trafienia, szukane)
    reszta = ""
    if tresc and not z.get("kolor"):  # sam komentarz to jedna uwaga; kolor obejmuje wszystkie miejsca
        if ktore is None and ile > 1:
            reszta = f" (pierwsze z {ile} miejsc; inne wskaż przez ktore)"
        trafienia = trafienia[:1]
    zostaly: set[str] = set()
    for i, (k, s, od, do) in enumerate(trafienia):
        linie = _linie(s, od, do)
        nowe = _litery(s, linie)
        pod = [o for o in _zakreslenia(d, k) if nowe & _litery(s, o.pola)]
        if z.get("kolor"):  # znika tylko kolor tego samego fragmentu; szerszy, węższy i cudza uwaga zostają
            stare = [o for o in pod if not o.uwaga and _litery(s, o.pola) == nowe]
            _usun(d, k, [o.wpis for o in stare])
            zostaly |= {o.barwa for o in pod if o not in stare}
        barwa = rgb if z.get("kolor") or not pod else pod[-1].rgb
        _dodaj(
            d,
            k,
            "/Highlight",
            _obrys(linie),
            barwa,
            tresc if i == 0 else "",
            linie,
            kreska=bool(pod) and not z.get("kolor"),
        )
    strony = ", ".join(str(n + 1) for n in sorted({t[0] for t in trafienia}))
    opis = []
    if z.get("kolor"):
        opis.append(
            f"„{skrot(szukane, 60)}” {oznaczenia.nazwa(rgb)}" + (f" (miejsc: {ile})" if len(trafienia) > 1 else "")
        )
    if tresc:
        opis.append(f"komentarz przy „{skrot(szukane, 60)}”{reszta}: „{skrot(tresc, 60)}”")
    if zostaly:
        opis.append(
            f"zostało tu też wcześniejsze zaznaczenie ({', '.join(sorted(zostaly))}), bo obejmuje inny tekst albo ma "
            "komentarz; kolory się nakładają"
        )
    return "; ".join(opis) + f" (strona {strony})"


def _bez_koloru(d: Any, trafienia: list, szukane: str) -> str:
    """Zdejmij każde zaznaczenie, które obejmuje ten tekst, i powiedz, co zniknęło razem z nim."""
    zdjete, wiecej = 0, []
    for nr in dict.fromkeys(t[0] for t in trafienia):
        strona = next(s for k, s, _, _ in trafienia if k == nr)
        chciane = {x for k, s, od, do in trafienia if k == nr for x in _litery(s, _linie(s, od, do))}
        usuwane = [o for o in _zakreslenia(d, nr) if chciane & _litery(strona, o.pola)]
        for o in usuwane:
            litery = _litery(strona, o.pola)
            if litery - chciane:
                tekst = " ".join(strona.tekst[min(litery) : max(litery) + 1].split())
                wiecej.append(f"zdjęte zaznaczenie ({o.barwa}) obejmowało więcej tekstu: „{skrot(tekst, 200)}”")
            if o.uwaga:
                wiecej.append(f"razem z zaznaczeniem zniknął komentarz: „{skrot(o.uwaga, 100)}”")
        _usun(d, nr, [o.wpis for o in usuwane])
        zdjete += len(usuwane)
    if not zdjete:
        raise BladPamieci(f"„{skrot(szukane, 60)}” nie jest w tym pliku zaznaczone, więc nie ma czego zdejmować")
    return "; ".join([f"„{skrot(szukane, 60)}” bez koloru", *wiecej])


def recenzje(d: Any, co: Any, autor: Any) -> str:
    if co != "usun_komentarze":
        raise BladPamieci(
            "PDF nie ma zmian do przyjęcia ani odrzucenia; da się w nim tylko usunąć komentarze (usun_komentarze)"
        )
    kto = str(autor or "").strip().casefold()
    ile, autorzy = 0, set()
    for nr, strona in enumerate(d.w.pages):
        usuwane = []
        for a in _adnotacje(strona):
            o = a.get_object()
            if o.get("/Subtype") != "/Text" and not (
                o.get("/Subtype") in _ZAKRESLENIA and str(o.get("/Contents") or "").strip()
            ):
                continue
            autorzy.add(str(o.get("/T") or "bez podpisu"))
            if not kto or kto in str(o.get("/T") or "").casefold():
                usuwane.append(a)
        ile += len(usuwane)
        _usun(d, nr, usuwane)
    if not ile:
        kogo = f" osoby „{autor}”; są od: {', '.join(sorted(autorzy))}" if autorzy else ""
        raise BladPamieci(f"w tym PDF nie ma komentarzy{kogo}")
    return f"usunięte komentarze: {ile}"


# --- miejsca ---------------------------------------------------------------------------------------------------------------


def _linie(s: Any, od: int, do: int) -> list[Prostokat]:
    """Prostokąt na każdą linię tekstu. Na obróconej stronie linia biegnie w pionie, więc wystarczy wspólny bok."""
    linie: list[Prostokat] = []
    for i in range(od, do):
        b = s.boki[i]
        if not s.tekst[i].strip() or b[2] <= b[0] or b[3] <= b[1]:
            continue
        if linie:
            o = linie[-1]
            w_poziomie = min(o[3], b[3]) - max(o[1], b[1]) > 0.5 * min(o[3] - o[1], b[3] - b[1])
            w_pionie = min(o[2], b[2]) - max(o[0], b[0]) > 0.8 * max(o[2] - o[0], b[2] - b[0])
            if w_poziomie or w_pionie:
                linie[-1] = (min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3]))
                continue
        linie.append(b)
    if not linie:
        raise BladPamieci("tego tekstu nie widać na stronie, więc nie ma czego zaznaczyć. Podaj sąsiedni tekst")
    return linie


def _obrys(linie: list[Prostokat]) -> Prostokat:
    return min(x[0] for x in linie), min(x[1] for x in linie), max(x[2] for x in linie), max(x[3] for x in linie)


def _litery(s: Any, pola: list[Prostokat]) -> set[int]:
    """Litery i cyfry strony, których środek leży w tych prostokątach. Porównujemy tekst, nie pola: każdy program rysuje
    zaznaczenie trochę innej wysokości, a wspólny obrys kilku linii obejmuje też to, czego nikt nie zaznaczył."""
    return {
        i
        for i, (x0, y0, x1, y1) in enumerate(s.boki)
        if s.tekst[i].isalnum() and any(a <= (x0 + x1) / 2 <= c and b <= (y0 + y1) / 2 <= e for a, b, c, e in pola)
    }


# --- adnotacje -------------------------------------------------------------------------------------------------------------


def _adnotacje(strona: Any) -> list[Any]:
    lista = strona.get("/Annots")
    return [] if lista is None else [a for a in lista.get_object() if a.get_object() is not None]


def _usun(d: Any, nr: int, usuwane: list[Any]) -> None:
    from pypdf.generic import ArrayObject, NameObject

    if not usuwane:
        return
    strona = d.w.pages[nr]
    martwe = [a.get_object() for a in usuwane]

    def zostaje(a: Any) -> bool:
        o = a.get_object()
        nad = o.get("/Parent") if o.get("/Subtype") == "/Popup" else o.get("/IRT")  # okienko i odpowiedzi idą za uwagą
        return not any(o is m or (nad is not None and nad.get_object() is m) for m in martwe)

    strona[NameObject("/Annots")] = ArrayObject([a for a in _adnotacje(strona) if zostaje(a)])
    d.zmienione.add(nr)


@dataclass(frozen=True)
class _Zakreslenie:
    wpis: Any
    pola: list[Prostokat]  # prostokąt na każdą linię
    rgb: str
    uwaga: str  # komentarz pod zaznaczeniem

    @property
    def barwa(self) -> str:
        return oznaczenia.nazwa_koloru(self.rgb) or "inny kolor"


def _zakreslenia(d: Any, nr: int) -> list[_Zakreslenie]:
    wynik = []
    for a in _adnotacje(d.w.pages[nr]):
        o = a.get_object()
        if o.get("/Subtype") != "/Highlight":
            continue
        r = uwagi_pdf.liczby(o, "/Rect")
        caly = [(min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))] if len(r) == 4 else []
        rgb = "".join(f"{round(x * 255):02X}" for x in uwagi_pdf.liczby(o, "/C"))
        wynik.append(
            _Zakreslenie(
                a,
                uwagi_pdf.pola_linii(o) or caly,
                rgb if len(rgb) == 6 else "FFFF00",
                str(o.get("/Contents") or "").strip(),
            )
        )
    return wynik


def _dodaj(
    d: Any,
    nr: int,
    rodzaj: str,
    r: Prostokat,
    rgb: str,
    tresc: str,
    linie: list[Prostokat] | None = None,
    *,
    kreska: bool = False,
) -> None:
    """Adnotacja z własnym wyglądem: bez niego część czytników (i podgląd) nie pokazuje jej wcale. `kreska`: sam
    komentarz na pokolorowanym już tekście, więc zamiast drugiej warstwy koloru cienka linia pod nim."""
    from pypdf.generic import ArrayObject, DictionaryObject, FloatObject, NameObject, NumberObject, StreamObject
    from pypdf.generic import create_string_object as tekst

    def liczby(xs: Any) -> ArrayObject:
        return ArrayObject([FloatObject(round(float(x), 3)) for x in xs])

    kolor = [int(rgb[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    farba = " ".join(f"{x:.3f}" for x in kolor)
    if linie and kreska:
        rysunek = ["/G gs 0.25 G 1 w"] + [f"{a:.2f} {b + 1:.2f} m {c:.2f} {b + 1:.2f} l S" for a, b, c, _ in linie]
    elif linie:
        rysunek = [f"/G gs {farba} rg"] + [f"{a:.2f} {b:.2f} {c - a:.2f} {e - b:.2f} re f" for a, b, c, e in linie]
    else:
        a, b, c, e = r
        kreski = [f"{a + 4:.2f} {e - y:.2f} m {c - 4:.2f} {e - y:.2f} l S" for y in (5.5, 9, 12.5)]
        rysunek = [f"{farba} rg 0.35 G 0.8 w {a + 1:.2f} {b + 1:.2f} {c - a - 2:.2f} {e - b - 2:.2f} re B", *kreski]
    wyglad = StreamObject()
    wyglad.set_data("\n".join(rysunek).encode())
    stan = DictionaryObject({NameObject("/BM"): NameObject("/Multiply" if linie else "/Normal")})
    wyglad.update(
        {
            NameObject("/Type"): NameObject("/XObject"),
            NameObject("/Subtype"): NameObject("/Form"),
            NameObject("/BBox"): liczby(r),
            NameObject("/Resources"): DictionaryObject(
                {NameObject("/ExtGState"): DictionaryObject({NameObject("/G"): stan})}
            ),
        }
    )
    strona = d.w.pages[nr]
    kiedy = tekst(datetime.now(UTC).strftime("D:%Y%m%d%H%M%SZ"))
    a = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/Subtype"): NameObject(rodzaj),
            NameObject("/Rect"): liczby(r),
            NameObject("/C"): liczby(kolor),
            NameObject("/F"): NumberObject(4),  # drukuje się razem ze stroną
            NameObject("/T"): tekst(AUTOR),
            NameObject("/M"): kiedy,
            NameObject("/CreationDate"): kiedy,
            NameObject("/AP"): DictionaryObject({NameObject("/N"): d.w._add_object(wyglad)}),
        }
    )
    if strona.indirect_reference is not None:
        a[NameObject("/P")] = strona.indirect_reference
    if tresc:
        a[NameObject("/Contents")] = tekst(tresc)
    if linie:  # kolejność rogów jak w Acrobacie: górne, potem dolne
        a[NameObject("/QuadPoints")] = liczby(x for p, q, s, t in linie for x in (p, t, s, t, p, q, s, q))
    else:
        a[NameObject("/Name")] = NameObject("/Comment")
    strona[NameObject("/Annots")] = ArrayObject([*_adnotacje(strona), d.w._add_object(a)])
    d.zmienione.add(nr)
