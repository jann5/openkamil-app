"""Oznaczenia w Wordzie i PowerPoincie: kolor, komentarz na marginesie oraz przyjęcie albo odrzucenie zmian z recenzji."""

import re
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from lxml import etree

from openkamil import oznaczenia
from openkamil.oznaczenia import AUTOR
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_dokumentu import A, Dokument, W, _nazwa, _ns, _rozetnij, _tekst
from openkamil.zmiany_wspolne import Wzorzec, skrot

_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_RODZAJ = "application/vnd.openxmlformats-officedocument."
MAX_OPISOW = 12


def _w(n: str) -> str:
    return f"{{{W}}}{n}"


# --- kolor -------------------------------------------------------------------------------------------------------------

# Zakreślacz Worda ma stałe kolory; czytelne pod czarnym tekstem są te, reszta idzie jako tło liter.
_ZAKRESLACZ = {"FFFF00": "yellow", "92D050": "green", "92CDDC": "cyan", "FF99CC": "magenta", "D9D9D9": "lightGray"}
# Co w rPr może stać za danym elementem (kolejność ze specyfikacji: Word nie otworzy pliku z inną).
_PO_SHD = ("fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath", "rPrChange")
_PO_HIGHLIGHT = ("u", "effect", "bdr", "shd", *_PO_SHD)
_PO_HIGHLIGHT_A = (
    "uLnTx", "uLn", "uFillTx", "uFill", "latin", "ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst",
)  # fmt: skip


def _wstaw(rodzic: Any, el: Any, przed: tuple[str, ...]) -> None:
    dalszy = next((x for x in rodzic if _nazwa(x) in przed), None)
    rodzic.append(el) if dalszy is None else dalszy.addprevious(el)


def _pokoloruj(r: Any, rgb: str | None) -> None:
    ns = _ns(r)
    wyglad = r.find(f"{{{ns}}}rPr")
    if wyglad is None:
        if rgb is None:
            return
        wyglad = etree.Element(f"{{{ns}}}rPr")
        r.insert(0, wyglad)
    for x in [x for x in wyglad if _nazwa(x) in ("highlight", "shd")]:
        wyglad.remove(x)
    if rgb is None:
        return
    if ns == A:
        el = etree.Element(f"{{{A}}}highlight")
        etree.SubElement(el, f"{{{A}}}srgbClr", val=rgb)
        _wstaw(wyglad, el, _PO_HIGHLIGHT_A)
    elif nazwa := _ZAKRESLACZ.get(rgb):
        _wstaw(wyglad, etree.Element(_w("highlight"), {_w("val"): nazwa}), _PO_HIGHLIGHT)
    else:
        _wstaw(wyglad, etree.Element(_w("shd"), {_w("val"): "clear", _w("color"): "auto", _w("fill"): rgb}), _PO_SHD)


def pokoloruj(d: Dokument, szukane: str, ktore: int | None, kolor: Any) -> str:
    rgb = oznaczenia.kolor(kolor)
    trafienia, ile = d.trafienia(szukane, ktore)
    for n, t in reversed(trafienia):
        for r in _rozetnij(t.akapit, t.od, t.do):
            _pokoloruj(r, rgb)
        d.paczka.zmien(n)
    return f"„{skrot(szukane, 60)}” {oznaczenia.nazwa(rgb)}" + (f" (miejsc: {ile})" if ile > 1 else "")


# --- komentarz ---------------------------------------------------------------------------------------------------------


def _teraz() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _czesc(d: Dokument, do: str, rodzaj: str) -> str | None:
    return next((n for r, n in d.paczka.powiazane(do) if r == rodzaj and n in d.paczka.nazwy), None)


def skomentuj(d: Dokument, szukane: str, ktore: int | None, tresc: str) -> str:
    if not tresc.strip():
        raise BladPamieci("komentarz: treść komentarza")
    trafienia, ile = d.trafienia(szukane, ktore)
    n, t = next((x for x in trafienia if not x[1].zapas), trafienia[0])
    if _ns(t.akapit) == A:
        _komentarz_slajdu(d, n, tresc)
    else:
        _komentarz_worda(d, n, t, tresc)
    reszta = f" (pierwsze z {ile} miejsc; inne wskaż przez ktore)" if ktore is None and ile > 1 else ""
    return f"komentarz przy „{skrot(szukane, 60)}”{reszta}: „{skrot(tresc, 60)}”"


def _komentarz_worda(d: Dokument, n: str, t: Any, tresc: str) -> None:
    p = t.akapit
    if n != d.czesci[0] or next(p.iterancestors(_w("txbxContent")), None) is not None:
        raise BladPamieci(
            f"„{skrot(_tekst(p), 60)}” stoi w nagłówku, stopce, przypisie albo ramce, a komentarz da się dodać tylko w "
            "głównej treści. Podaj tekst z akapitu obok"
        )
    czesc = _czesc(d, n, "comments")
    if czesc is None:
        czesc = "word/comments.xml" if "word/comments.xml" not in d.paczka.nazwy else "word/komentarze.xml"
        d.paczka.dodaj(
            czesc,
            etree.Element(_w("comments"), nsmap={"w": W}),
            f"{_RODZAJ}wordprocessingml.comments+xml",
            n,
            f"{_REL}/comments",
        )
    komentarze = d.paczka.xml(czesc)
    nr = str(max((int(x.get(_w("id")) or 0) for x in komentarze), default=-1) + 1)
    k = etree.SubElement(
        komentarze, _w("comment"), {_w("id"): nr, _w("author"): AUTOR, _w("date"): _teraz(), _w("initials"): AUTOR[0]}
    )
    for linia in tresc.strip().splitlines():
        el = etree.SubElement(etree.SubElement(etree.SubElement(k, _w("p")), _w("r")), _w("t"))
        el.text = linia
        el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    kawalki = _rozetnij(p, t.od, t.do)

    def na_poziomie_akapitu(el: Any) -> Any:
        while el.getparent() is not p and _nazwa(el.getparent()) != "ins":
            el = el.getparent()
        return el

    na_poziomie_akapitu(kawalki[0]).addprevious(etree.Element(_w("commentRangeStart"), {_w("id"): nr}))
    koniec = etree.Element(_w("commentRangeEnd"), {_w("id"): nr})
    na_poziomie_akapitu(kawalki[-1]).addnext(koniec)
    znak = etree.Element(_w("r"))
    etree.SubElement(znak, _w("commentReference"), {_w("id"): nr})
    koniec.addnext(znak)
    d.paczka.zmien(n)


def _komentarz_slajdu(d: Dokument, slajd: str, tresc: str) -> None:
    if any("threadedcomment" in n.lower() or "/comments/modern" in n.lower() for n in d.paczka.nazwy):
        raise BladPamieci(
            "ta prezentacja ma komentarze w nowym zapisie PowerPointa, do którego nie dopiszę następnego. Zaznacz "
            "miejsce kolorem, a uwagi wypisz człowiekowi w odpowiedzi"
        )
    glowna = next(n for n, t in d.paczka.rodzaje().items() if "presentationml" in t and t.endswith(".main+xml"))
    autorzy = _czesc(d, glowna, "commentAuthors")
    if autorzy is None:
        autorzy = "ppt/commentAuthors.xml"
        d.paczka.dodaj(
            autorzy,
            etree.Element(f"{{{_P}}}cmAuthorLst", nsmap={"p": _P}),
            f"{_RODZAJ}presentationml.commentAuthors+xml",
            glowna,
            f"{_REL}/commentAuthors",
        )
    lista = d.paczka.xml(autorzy)
    ja = next((x for x in lista if x.get("name") == AUTOR), None)
    if ja is None:
        nr = str(max((int(x.get("id") or 0) for x in lista), default=-1) + 1)
        ja = etree.SubElement(lista, f"{{{_P}}}cmAuthor", id=nr, name=AUTOR, initials=AUTOR[0], lastIdx="0", clrIdx=nr)
    ja.set("lastIdx", str(int(ja.get("lastIdx") or 0) + 1))
    czesc = _czesc(d, slajd, "comments")
    if czesc is None:
        czesc = d.paczka.wolna_nazwa("ppt/comments/comment{}.xml")
        d.paczka.dodaj(
            czesc,
            etree.Element(f"{{{_P}}}cmLst", nsmap={"p": _P}),
            f"{_RODZAJ}presentationml.comments+xml",
            slajd,
            f"{_REL}/comments",
        )
    komentarze = d.paczka.xml(czesc)
    ile = len(komentarze)
    k = etree.SubElement(
        komentarze, f"{{{_P}}}cm", authorId=ja.get("id"), dt=_teraz().rstrip("Z") + ".000", idx=ja.get("lastIdx")
    )
    etree.SubElement(k, f"{{{_P}}}pos", x=str(10 + 150 * (ile % 10)), y="10")
    etree.SubElement(k, f"{{{_P}}}text").text = tresc.strip()


# --- zmiany z recenzji ---------------------------------------------------------------------------------------------------

_DOPISANE, _SKRESLONE = ("ins", "moveTo"), ("del", "moveFrom")
_WYGLADU = {
    "rPrChange", "pPrChange", "tblPrChange", "tcPrChange", "trPrChange", "sectPrChange", "tblGridChange",
    "tblPrExChange", "numberingChange",
}  # fmt: skip
_KOMOREK = ("cellIns", "cellDel", "cellMerge")
# Zostają przy odrzuceniu zmiany wyglądu: w starym zapisie ich nie ma, bo nie należą do zmiany.
_POZA_ZMIANA = {
    "pPrChange": ("rPr", "sectPr"),
    "sectPrChange": ("headerReference", "footerReference"),
    "trPrChange": ("ins", "del"),
}


def _zmiana(el: Any) -> bool:
    return _nazwa(el) in (*_DOPISANE, *_SKRESLONE, *_WYGLADU, *_KOMOREK) and _ns(el) == W


@dataclass
class _Grupa:
    """Jedna zmiana w oczach człowieka: skreślone „3 200” i dopisane obok „3 900”."""

    akapit: Any
    zmiany: list[Any] = field(default_factory=list)

    @property
    def autor(self) -> str:
        return next((a for x in self.zmiany if (a := x.get(_w("author")))), "")

    def tekst(self, nazwy: tuple[str, ...]) -> str:
        return "".join(
            t.text or ""
            for x in self.zmiany
            if _nazwa(x) in nazwy
            for t in x.iter(_w("t"), _w("delText"))
            if not any(_nazwa(y) in _SKRESLONE for y in t.iterancestors() if y is not x) or nazwy is _SKRESLONE
        )

    def opis(self) -> str:
        bylo, jest = self.tekst(_SKRESLONE), self.tekst(_DOPISANE)
        if not bylo.strip() and not jest.strip():
            return "wygląd" if any(_nazwa(x) in _WYGLADU for x in self.zmiany) else "układ akapitu albo tabeli"
        return f"„{skrot(bylo, 50) or 'nic'}” → „{skrot(jest, 50) or 'nic'}”"


def _grupy(korzen: Any) -> list[_Grupa]:
    """Zmiany po kolei; sąsiednie, bez zwykłego tekstu pomiędzy, to jedna."""
    grupy: list[_Grupa] = []
    otwarta: dict[Any, _Grupa] = {}
    for el in korzen.iter():
        if not _zmiana(el):
            if _nazwa(el) == "r" and not any(_zmiana(x) for x in el.iterancestors()) and _ma_tresc(el):
                otwarta.pop(next(el.iterancestors(_w("p")), None), None)
            continue
        if any(_nazwa(x) in (*_DOPISANE, *_SKRESLONE) for x in el.iterancestors() if _zmiana(x)):
            continue  # zmiana w dopisanym albo skreślonym tekście należy do niego
        p = next(el.iterancestors(_w("p")), None)
        if p is None or _nazwa(el) in _WYGLADU or _nazwa(el.getparent()) == "rPr":
            grupy.append(_Grupa(p, [el]))
        elif p in otwarta:
            otwarta[p].zmiany.append(el)
        else:
            otwarta[p] = _Grupa(p, [el])
            grupy.append(otwarta[p])
    return _z_akapitami(grupy)


def _ma_tresc(r: Any) -> bool:
    return any(_nazwa(x) not in ("rPr", "lastRenderedPageBreak", "commentReference") for x in r)


def _z_akapitami(grupy: list[_Grupa]) -> list[_Grupa]:
    """Znak końca dopisanego akapitu i cały wiersz tabeli idą razem ze swoim tekstem: osobno zostałoby puste miejsce."""
    wynik: list[_Grupa] = []
    znaki, wiersze = {}, {}
    for g in grupy:
        el = g.zmiany[0]
        wiersz = None if g.akapit is None else next((t for t in g.akapit.iterancestors(_w("tr")) if t in wiersze), None)
        if wiersz is not None:
            wiersze[wiersz].zmiany += g.zmiany
            continue
        if g.akapit is None and _nazwa(el.getparent()) == "trPr" and _nazwa(el) not in _WYGLADU:
            wiersze[el.getparent().getparent()] = g
        elif g.akapit is not None and _nazwa(el) in (*_DOPISANE, *_SKRESLONE) and _nazwa(el.getparent()) == "rPr":
            znaki[g.akapit] = g
        elif (z := znaki.get(g.akapit)) is not None and _nazwa(el) not in _WYGLADU and _caly(g):
            z.zmiany += g.zmiany
            continue
        wynik.append(g)
    return wynik


def _caly(g: _Grupa) -> bool:
    """Czy poza tą grupą w akapicie nie ma innego tekstu."""
    swoje = {r for x in g.zmiany for r in x.iter(_w("r"))}
    return all(r in swoje or not _ma_tresc(r) for r in g.akapit.iter(_w("r")))


def _pasuje(g: _Grupa, wzor: Wzorzec) -> bool:
    return any(wzor.znajdz(g.tekst(n)) for n in (_DOPISANE, _SKRESLONE))


def _zdania(p: Any) -> Iterator[str]:
    """Akapit po zmianach i sprzed zmian: człowiek wskaże miejsce raz jednym, raz drugim."""
    for nie in (_SKRESLONE, _DOPISANE):
        yield "".join(
            t.text or ""
            for t in p.iter(_w("t"), _w("delText"))
            if not any(_nazwa(x) in nie for x in t.iterancestors()) and next(t.iterancestors(_w("p"))) is p
        )


def recenzja(d: Dokument, co: str, szukane: str | None, autor: str | None) -> str:
    """Przyjmij albo odrzuć zmiany: wszystkie, jednego autora albo w podanym miejscu."""
    if _ns(d.paczka.xml(d.czesci[0], zmiana=False)) != W:
        if co == "usun_komentarze" and not szukane and not autor:
            return _komentarze_slajdow_precz(d)
        raise BladPamieci(
            "w PowerPoincie da się tylko usunąć wszystkie komentarze naraz (usun_komentarze bez znajdz i autor); zmian z "
            "recenzji do przyjęcia tam nie ma"
        )
    if co == "usun_komentarze":
        return _usun_komentarze(d, szukane, autor)
    wszystkie = [(n, g) for n in d.czesci for g in _grupy(d.paczka.xml(n, zmiana=False))]
    if not wszystkie:
        raise BladPamieci("w pliku nie ma zmian z recenzji do przyjęcia ani odrzucenia")
    wybrane = [(n, g) for n, g in wszystkie if not autor or autor.strip().casefold() in g.autor.casefold()]
    if not wybrane:
        kto = ", ".join(dict.fromkeys(g.autor or "bez podpisu" for _, g in wszystkie))
        raise BladPamieci(f"nie ma zmian autora „{autor}”; są: {kto}")
    if szukane:
        wzor = Wzorzec(szukane)
        w_zmianie = [(n, g) for n, g in wybrane if _pasuje(g, wzor)]
        wybrane = w_zmianie or [
            (n, g) for n, g in wybrane if g.akapit is not None and any(wzor.znajdz(t) for t in _zdania(g.akapit))
        ]
        if not wybrane:
            raise BladPamieci(
                f"żadna zmiana z recenzji nie dotyczy „{skrot(szukane)}”. Zmiany w pliku: "
                + "; ".join(g.opis() for _, g in wszystkie[:MAX_OPISOW])
            )
    opisy = [g.opis() for _, g in wybrane]
    for n, g in wybrane:
        d.paczka.zmien(n)
        for el in reversed(g.zmiany):  # znak końca akapitu i wiersz tabeli po swojej treści
            _rozstrzygnij(el, co == "przyjmij")
    for n in {n for n, _ in wybrane}:
        for x in list(
            d.paczka.xml(n).iter(*(_w(f"{r}Range{k}") for r in ("moveFrom", "moveTo") for k in ("Start", "End")))
        ):
            if len(wybrane) == len(wszystkie):
                x.getparent().remove(x)
    d.uwagi = [u for u in d.uwagi if not u.startswith("Nierozstrzygnięte")]
    if zostalo := len(wszystkie) - len(wybrane):
        d.uwagi.append(f"Nierozstrzygnięte zmiany z recenzji, które zostały w pliku: {zostalo}")
    slowo = "przyjęte" if co == "przyjmij" else "odrzucone"
    reszta = f" i {len(opisy) - MAX_OPISOW} innych" if len(opisy) > MAX_OPISOW else ""
    return f"{slowo} zmiany z recenzji ({len(opisy)}): {', '.join(opisy[:MAX_OPISOW])}{reszta}"


def _rozstrzygnij(el: Any, przyjmij: bool) -> None:
    rodzic, nazwa = el.getparent(), _nazwa(el)
    if rodzic is None:
        return
    if nazwa in _WYGLADU:
        if not przyjmij:
            _stary_wyglad(el, rodzic)
        rodzic.remove(el)
        return
    if nazwa in _KOMOREK:
        rodzic.remove(el)
        if nazwa == ("cellDel" if przyjmij else "cellIns") and (tc := rodzic.getparent()) is not None:
            tc.getparent().remove(tc)
        return
    zostaje = nazwa in (_DOPISANE if przyjmij else _SKRESLONE)
    if _nazwa(rodzic) == "trPr":
        rodzic.remove(el)
        if not zostaje:
            tr = rodzic.getparent()
            tabela = tr.getparent()
            tabela.remove(tr)
            if tabela.find(_w("tr")) is None and _nazwa(tabela) == "tbl":
                tabela.getparent().remove(tabela)
        return
    if _nazwa(rodzic) == "rPr":  # znak końca akapitu
        p = next(el.iterancestors(_w("p")))
        rodzic.remove(el)
        if not zostaje and _nazwa(rodzic.getparent()) == "pPr":
            _polacz(p)
        return
    if not zostaje:
        rodzic.remove(el)
        return
    for x in [x for x in el.iter() if _zmiana(x) and x is not el]:  # skreślone w dopisanym i odwrotnie
        _rozstrzygnij(x, przyjmij)
    for x in el.iter(_w("delText"), _w("delInstrText")):
        x.tag = _w("t" if _nazwa(x) == "delText" else "instrText")
    for x in list(el):
        el.addprevious(x)
    rodzic.remove(el)


def _stary_wyglad(el: Any, wyglad: Any) -> None:
    if _nazwa(el) == "numberingChange":
        return
    stary = next(iter(el), None)
    zostaja = [x for x in wyglad if _nazwa(x) in _POZA_ZMIANA.get(_nazwa(el), ()) or x is el]
    for x in list(wyglad):
        if x not in zostaja:
            wyglad.remove(x)
    if stary is None:
        return
    nowe = [deepcopy(x) for x in stary]
    if _nazwa(el) == "sectPrChange":  # odwołania do nagłówków stoją przed resztą
        for x in nowe:
            el.addprevious(x)
    else:
        for i, x in enumerate(nowe):
            wyglad.insert(i, x)


def _polacz(p: Any) -> None:
    """Akapit bez swojego końca: jego treść przechodzi na początek następnego, a pusty znika."""
    tresc = [x for x in p if _nazwa(x) != "pPr"]
    dalej = p.getnext()
    if dalej is not None and _nazwa(dalej) == "p":
        gdzie = dalej.find(_w("pPr"))
        for x in reversed(tresc):
            dalej.insert(0, x) if gdzie is None else gdzie.addnext(x)
    elif tresc and any(_ma_tresc(r) for r in p.iter(_w("r"))):
        return
    if p.find(f"{_w('pPr')}/{_w('sectPr')}") is not None or len(p.getparent().findall(p.tag)) == 1:
        return  # koniec sekcji i jedyny akapit komórki muszą zostać
    p.getparent().remove(p)


# --- usuwanie komentarzy -------------------------------------------------------------------------------------------------


def _usun_komentarze(d: Dokument, szukane: str | None, autor: str | None) -> str:
    glowna = d.czesci[0]
    czesc = _czesc(d, glowna, "comments")
    lista = list(d.paczka.xml(czesc, zmiana=False)) if czesc else []
    if not lista:
        raise BladPamieci("w pliku nie ma komentarzy")

    def tresc(k: Any) -> str:
        return " ".join("".join(t.text or "" for t in p.iter(_w("t"))) for p in k.iter(_w("p"))).strip()

    wybrane = [k for k in lista if not autor or autor.strip().casefold() in (k.get(_w("author")) or "").casefold()]
    if szukane:
        wzor = Wzorzec(szukane)
        wybrane = [k for k in wybrane if wzor.znajdz(tresc(k))]
    if not wybrane:
        jakie = "; ".join(f"{k.get(_w('author'))}: „{skrot(tresc(k), 60)}”" for k in lista[:MAX_OPISOW])
        raise BladPamieci(f"nie ma takiego komentarza. W pliku są: {jakie}")
    opis = f"usunięte komentarze: {len(wybrane)} z {len(lista)}"
    if rozszerzone := _czesc(d, glowna, "commentsExtended"):
        wybrane += _odpowiedzi(d, rozszerzone, lista, wybrane)
        opis = f"usunięte komentarze: {len(wybrane)} z {len(lista)}, odpowiedzi razem ze swoim komentarzem"
    numery = {k.get(_w("id")) for k in wybrane}
    for n in d.czesci:
        for x in list(
            d.paczka.xml(n, zmiana=False).iter(_w("commentRangeStart"), _w("commentRangeEnd"), _w("commentReference"))
        ):
            if x.get(_w("id")) not in numery:
                continue
            d.paczka.zmien(n)
            r = x.getparent()
            r.remove(x)
            if _nazwa(r) == "r" and not _ma_tresc(r):
                r.getparent().remove(r)
    if len(wybrane) == len(lista):
        for rodzaj, n in list(d.paczka.powiazane(glowna)):
            if re.fullmatch(r"comments(Extended|Ids|Extensible)?", rodzaj):
                d.paczka.usun_czesc(n)
    else:
        for k in wybrane:
            d.paczka.xml(czesc).remove(k)
    return opis


def _komentarze_slajdow_precz(d: Dokument) -> str:
    ile = 0
    for slajd in d.czesci:
        for rodzaj, n in list(d.paczka.powiazane(slajd)):
            if rodzaj == "comments" and n in d.paczka.nazwy:
                ile += sum(_nazwa(x) == "cm" for x in d.paczka.xml(n, zmiana=False).iter())
                d.paczka.usun_czesc(n)
    if not ile:
        raise BladPamieci("w prezentacji nie ma komentarzy")
    return f"usunięte komentarze: {ile}"


def _odpowiedzi(d: Dokument, czesc: str, lista: list[Any], wybrane: list[Any]) -> list[Any]:
    """Odpowiedzi na usuwane komentarze; ich wpisy w spisie wątków też znikają."""

    def akapit(k: Any) -> str:
        return ([x.get(f"{{{_W14}}}paraId") or "" for x in k.iter(_w("p"))] or [""])[-1]

    def pole(x: Any, nazwa: str) -> str:
        return next((v for a, v in x.attrib.items() if a.endswith("}" + nazwa)), "")

    usuwane = {akapit(k) for k in wybrane} - {""}
    spis = d.paczka.xml(czesc)
    for x in list(spis):
        if pole(x, "paraId") in usuwane or pole(x, "paraIdParent") in usuwane:
            usuwane.add(pole(x, "paraId"))
            spis.remove(x)
    return [k for k in lista if k not in wybrane and akapit(k) in usuwane]
