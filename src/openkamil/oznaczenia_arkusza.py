"""Oznaczenia w Excelu: kolor i notatki w komórkach oraz wybór wierszy warunkiem, tak samo jak w tabela_policz."""

import re
from typing import TYPE_CHECKING, Any

from lxml import etree

from openkamil import oznaczenia
from openkamil.oznaczenia import AUTOR
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_arkusza import MAX_KOMOREK, Ark, Skoroszyt, _adres, _litery, _nazwa, _q
from openkamil.zmiany_wspolne import Wzorzec, podobne, skrot

if TYPE_CHECKING:
    from openkamil.seria import Lista

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAX_NOTATEK = 200
_PO_DYMKACH = (
    "legacyDrawingHF", "drawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst",
)  # fmt: skip
_VML = (
    '<xml xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
    'xmlns:x="urn:schemas-microsoft-com:office:excel"><o:shapelayout v:ext="edit"><o:idmap v:ext="edit" data="1"/>'
    "</o:shapelayout></xml>"
)
_KSZTALT = (
    '<v:shapetype xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
    'id="_x0000_t202" coordsize="21600,21600" o:spt="202" path="m,l,21600r21600,l21600,xe"><v:stroke '
    'joinstyle="miter"/><v:path gradientshapeok="t" o:connecttype="rect"/></v:shapetype>'
)


# --- wiersze wybrane warunkiem -------------------------------------------------------------------------------------------


class Wybor:
    """Wiersze pasujące do warunków: ich numery w pliku po dotychczasowych zmianach i opis dla modelu."""

    def __init__(self, s: Skoroszyt, ark: Ark, gdzie: Any):
        from openkamil import seria, tabela

        gdzie = gdzie if isinstance(gdzie, list) else [gdzie]
        potrzebne = {seria.klucz(w.get("kolumna")) for w in gdzie if isinstance(w, dict)} - tabela.DODANE
        klucz = ark.nazwa, frozenset(potrzebne)
        if klucz not in s.listy:  # warunki patrzą na plik, który człowiek widział, a nie na zmiany z tej listy
            lista = seria.wczytaj(s.paczka.plik, ark.nazwa, potrzebne, z_ukrytymi=True)
            s.listy[klucz] = lista, tabela.dodaj_wyglad(lista)
        lista, dopiski = s.listy[klucz]
        w = tabela.wybierz(lista, gdzie, dopiski)
        uwagi = [u for x in w.warunki for u in x.uwagi(w.dane) if u.startswith("UWAGA")]
        self.opis = "; ".join(x.opis() for x in w.warunki)
        if not w.wybrane:
            raise BladPamieci(
                " ".join([f"żaden z {len(w.dane)} wierszy nie pasuje ({self.opis})", *uwagi]).rstrip(". ")
            )
        s.uwagi += [u for u in uwagi if u not in s.uwagi]
        self.lista: Lista = lista
        self.numery = [n for x in w.wybrane if (n := s.teraz(ark, x.nr)) is not None]
        if not self.numery:
            raise BladPamieci(f"wiersze, które pasują ({self.opis}), usunęła już wcześniejsza zmiana")
        self.opis = f"{len(self.numery)} z {len(w.dane)} wierszy ({self.opis}): {seria._numery(self.numery)}"

    def kolumny(self) -> tuple[int, int]:
        numery = list(self.lista.miejsca.values()) or [1, len(self.lista.kolumny)]
        return min(numery), max(numery)


# --- kolor i notatka -----------------------------------------------------------------------------------------------------


def oznacz(s: Skoroszyt, z: dict) -> str:
    """Kolor i notatka w komórkach: pod adresem, z podanym tekstem albo w wierszach wybranych warunkiem."""
    from openkamil.zmiany_arkusza import _miejsce

    rgb = oznaczenia.kolor(z["kolor"]) if z.get("kolor") else None
    if z.get("znajdz"):
        miejsca, opis = _z_tekstem(s, z)
        pod_notatke = miejsca
    elif z.get("komorki"):
        ark, adres = _miejsce(s, z)
        wybor = Wybor(s, ark, z["wiersze_gdzie"]) if z.get("wiersze_gdzie") else None
        miejsca = [(ark, *m) for m in s.zakres(ark, adres, set(wybor.numery) if wybor else None)]
        opis = f"{ark.nazwa}!{adres.upper()}" + (f", {wybor.opis}" if wybor else "")
        # Notatka do zakresu to jedna uwaga do całości; przy warunku każdy wybrany wiersz dostaje swoją.
        pod_notatke = miejsca if wybor else miejsca[:1]
    else:
        ark = s.arkusz(z.get("arkusz"))
        wybor = Wybor(s, ark, z["wiersze_gdzie"])
        od, do = wybor.kolumny()
        if len(wybor.numery) * (do - od + 1) > MAX_KOMOREK:
            raise BladPamieci(
                f"to ponad {MAX_KOMOREK} komórek; zaznacz jedną kolumnę (komorki, np. {_litery(od)}:{_litery(od)})"
            )
        miejsca = [(ark, w, k) for w in wybor.numery for k in range(od, do + 1)]
        opis = f"{ark.nazwa}, całe wiersze, {wybor.opis}"
        pod_notatke = [(ark, w, od) for w in wybor.numery]
    czesci = []
    if z.get("kolor"):
        for ark, w, k in miejsca:
            s.tlo(ark, w, k, rgb)
        czesci.append(oznaczenia.nazwa(rgb))
    if z.get("komentarz"):
        tresc = str(z["komentarz"]).strip()
        cele = list(dict.fromkeys((a, *a.pierwsza_ze_scalonej(w, k)) for a, w, k in pod_notatke))
        if len(cele) > MAX_NOTATEK:
            raise BladPamieci(
                f"komentarz trafiłby do {len(cele)} komórek, najwięcej {MAX_NOTATEK}. Zaznacz je kolorem albo dopisz uwagę "
                "w nowej kolumnie"
            )
        for ark, w, k in cele:
            _notatka(s, ark, w, k, tresc)
        gdzie = f" w {_adres(*cele[0][1:])}" if len(cele) == 1 else ""
        czesci.append(f"komentarz{gdzie} „{skrot(tresc, 60)}”")
    return f"{opis}: {' i '.join(czesci)}"


def _z_tekstem(s: Skoroszyt, z: dict) -> tuple[list[tuple[Ark, int, int]], str]:
    from openkamil import porownanie

    szukane, ktore = str(z["znajdz"]), z.get("ktore")
    wzor, liczba = Wzorzec(szukane), porownanie._liczba(szukane, szukane)
    wybrane = (
        [s.arkusz(z["arkusz"])]
        if (z.get("arkusz") or "").strip()
        else [s.arkusz(n) for n in s.sciezki if "worksheets" in s.sciezki[n]]
    )
    miejsca, teksty = [], []
    for ark in wybrane:
        for (w, k), c in sorted(ark.komorki.items()):
            v = s.wartosc(c)
            if isinstance(v, str) and not v.startswith("="):
                teksty.append(v)
                if wzor.znajdz(v):
                    miejsca.append((ark, w, k))
            elif isinstance(v, int | float) and not isinstance(v, bool) and liczba is not None and liczba == v:
                miejsca.append((ark, w, k))
    if not miejsca:
        raise BladPamieci(f"nie ma w arkuszu tekstu „{skrot(szukane)}”.{podobne(szukane, teksty)}")
    if ktore is not None:
        if not 1 <= ktore <= len(miejsca):
            raise BladPamieci(f"„{skrot(szukane)}” jest w {len(miejsca)} komórkach; ktore={ktore} nie ma")
        miejsca = [miejsca[ktore - 1]]
    adresy = ", ".join(f"{a.nazwa}!{_adres(w, k)}" for a, w, k in miejsca[:6])
    return miejsca, f"„{skrot(szukane, 60)}” ({adresy}{' i dalsze' if len(miejsca) > 6 else ''})"  # noqa: PLR2004


def _czesc(s: Skoroszyt, ark: Ark, rodzaj: str) -> str | None:
    return next((n for r, n in s.paczka.powiazane(ark.sciezka) if r == rodzaj and n in s.paczka.nazwy), None)


def _dopisz_tekst(k: Any, tresc: str) -> None:
    t = etree.SubElement(etree.SubElement(k, _q("r")), _q("t"))
    t.text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", tresc)
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


def _notatka(s: Skoroszyt, ark: Ark, w: int, k: int, tresc: str) -> None:
    adres, p = _adres(w, k), s.paczka
    if (watki := _czesc(s, ark, "threadedComment")) and any(
        x.get("ref") == adres for x in p.xml(watki, zmiana=False).iter()
    ):
        raise BladPamieci(
            f"w {ark.nazwa}!{adres} jest rozmowa w komentarzach, do której nie dopiszę odpowiedzi. Daj komentarz w "
            "komórce obok albo zaznacz ją kolorem"
        )
    czesc = _czesc(s, ark, "comments")
    if czesc is None:
        czesc = p.wolna_nazwa("xl/comments{}.xml")
        korzen = etree.Element(_q("comments"), nsmap={None: _q("")[1:-1]})
        etree.SubElement(korzen, _q("authors"))
        etree.SubElement(korzen, _q("commentList"))
        p.dodaj(
            czesc,
            korzen,
            "application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml",
            ark.sciezka,
            f"{_REL}/comments",
        )
    korzen = p.xml(czesc)
    lista = korzen.find(_q("commentList"))
    if (jest := next((x for x in lista if x.get("ref") == adres), None)) is not None:
        _dopisz_tekst(jest.find(_q("text")), f"\n{AUTOR}: {tresc}")
        return
    autorzy = korzen.find(_q("authors"))
    nr = next((i for i, x in enumerate(autorzy) if x.text == AUTOR), None)
    if nr is None:
        etree.SubElement(autorzy, _q("author")).text = AUTOR
        nr = len(autorzy) - 1
    komentarz = etree.Element(_q("comment"), ref=adres, authorId=str(nr))
    _dopisz_tekst(etree.SubElement(komentarz, _q("text")), tresc)
    dalszy = next((x for x in lista if _po(x.get("ref"), w, k)), None)
    lista.append(komentarz) if dalszy is None else dalszy.addprevious(komentarz)
    _dymek(s, ark, w, k, tresc)


def _po(ref: str, w: int, k: int) -> bool:
    from openkamil.zmiany_arkusza import _rozbij

    return _rozbij(ref.partition(":")[0]) > (w, k)


def _dymek(s: Skoroszyt, ark: Ark, w: int, k: int, tresc: str) -> None:
    """Ramka notatki: bez niej Excel notatki nie pokaże."""
    p = s.paczka
    el = ark.korzen.find(_q("legacyDrawing"))
    czesc = _czesc(s, ark, "vmlDrawing") if el is not None else None
    if czesc is None:
        czesc = p.wolna_nazwa("xl/drawings/vmlDrawing{}.vml")
        nr = p.dodaj(
            czesc,
            _VML.encode(),
            "application/vnd.openxmlformats-officedocument.vmlDrawing",
            ark.sciezka,
            f"{_REL}/vmlDrawing",
        )
        if el is None:
            el = etree.Element(_q("legacyDrawing"))
            dalej = next((x for x in ark.korzen if _nazwa(x) in _PO_DYMKACH), None)
            ark.korzen.append(el) if dalej is None else dalej.addprevious(el)
        el.set(f"{{{_REL}}}id", nr)
        p.zmien(ark.sciezka)
    t = p.dane(czesc).decode("utf-8", "replace")
    numery = [int(x) for x in re.findall(r"_x0000_s(\d+)", t)]
    linii = sum(len(x) // 32 + 1 for x in tresc.splitlines()) + 1
    od = max(w - 2, 0)
    ksztalt = (
        '<v:shape xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
        f'xmlns:x="urn:schemas-microsoft-com:office:excel" id="_x0000_s{max(numery, default=1024) + 1}" '
        'type="#_x0000_t202" style="position:absolute;visibility:hidden" fillcolor="#ffffe1" o:insetmode="auto">'
        '<v:fill color2="#ffffe1"/><v:shadow color="black" obscured="t"/><v:path o:connecttype="none"/>'
        '<v:textbox style="mso-direction-alt:auto"><div style="text-align:left"></div></v:textbox>'
        '<x:ClientData ObjectType="Note"><x:MoveWithCells/><x:SizeWithCells/>'
        f"<x:Anchor>{k}, 15, {od}, 2, {k + 3}, 15, {od + max(linii, 4)}, 4</x:Anchor><x:AutoFill>False</x:AutoFill>"
        f"<x:Row>{w - 1}</x:Row><x:Column>{k - 1}</x:Column></x:ClientData></v:shape>"
    )
    if '_x0000_t202"' not in t:
        ksztalt = _KSZTALT + ksztalt
    przed, koniec, po = t.rpartition("</xml>")
    if not koniec:
        raise BladPamieci(f"arkusz „{ark.nazwa}” ma notatki w zapisie, którego nie zmienię. Zaznacz komórki kolorem")
    p.podmien(czesc, (przed + ksztalt + koniec + po).encode("utf-8"))


def usun_komentarze(s: Skoroszyt, arkusz: str | None) -> str:
    ile = 0
    for n in [s.arkusz(arkusz).nazwa] if (arkusz or "").strip() else s.sciezki:
        if "worksheets" not in s.sciezki[n]:
            continue
        ark = s.arkusz(n)
        for rodzaj, czesc in list(s.paczka.powiazane(ark.sciezka)):
            if czesc not in s.paczka.nazwy:
                continue
            if rodzaj == "comments":
                ile += sum(1 for _ in s.paczka.xml(czesc, zmiana=False).iter(_q("comment")))
            if rodzaj in ("comments", "threadedComment"):
                s.paczka.usun_czesc(czesc)
            elif rodzaj == "vmlDrawing":
                t = s.paczka.dane(czesc).decode("utf-8", "replace")
                s.paczka.podmien(czesc, bez_dymkow(t, lambda _: True).encode("utf-8"))
    if not ile:
        raise BladPamieci("w arkuszu nie ma komentarzy")
    return f"usunięte komentarze: {ile}"


def bez_dymkow(vml: str, usunac: Any) -> str:
    """Rysunek bez ramek notatek z wierszy, które wskaże `usunac` (numer wiersza od 1)."""

    def ramka(m: re.Match[str]) -> str:
        w = re.search(r"<x:Row>\s*(\d+)", m[0])
        return "" if 'ObjectType="Note"' in m[0] and w and usunac(int(w[1]) + 1) else m[0]

    return re.sub(r"<v:shape\b.*?</v:shape>", ramka, vml, flags=re.DOTALL)
