"""API ekranu „Listy” (Wiedza w aplikacji): listy, które Kamil prowadzi na stałe (listy.py).

W rozmowie listę zmienia Kamil. Tu robi to człowiek: ogląda tabelę, szuka, układa, pobiera Excela, poprawia, dopisuje
i usuwa. Widać to samo, co Kamil widzi w zleceniu z okna aplikacji: listy zespołu i prywatne listy właściciela. Listy
z zamkniętej rozmowy zostają w tej rozmowie.

Każdą zmianę da się cofnąć, ale tylko dopóki nikt nie zmienił listy później: „Cofnij” z okna nie rusza cudzej pracy."""

from __future__ import annotations

import base64
import json
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from openkamil import listy, tablica
from openkamil.ai.api import tylko_lokalnie
from openkamil.db.modele import WierszListy, ZmianaListy
from openkamil.db.polaczenie import sesja
from openkamil.listy import Kolumna, Widok
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.pamiec_api import AUTOR, z_okna

router = APIRouter(prefix="/ai/listy", tags=["listy"], dependencies=[Depends(tylko_lokalnie), Depends(z_okna)])

NA_STRONIE = 100  # wierszy naraz; dalsze po „Pokaż więcej”
_ZAPIS = threading.Lock()  # dwa kliknięcia naraz: drugie widzi już wynik pierwszego

Pole = str | bool | None
Zakres = Literal["osoba", "zespol", "rozmowa"]


class KolumnaApi(BaseModel):
    nazwa: str
    typ: Literal["tekst", "liczba", "kwota", "data", "tak_nie", "wybor"]
    opcje: list[str]


class ListaApi(BaseModel):
    id: int
    nazwa: str
    dopisek: str  # opis od Kamila albo człowieka, nie zdanie programu
    zakres: Zakres
    kolumny: list[KolumnaApi]
    klucz: list[str]  # po tych kolumnach Kamil poznaje ten sam wiersz, więc nie mogą być puste ani się powtarzać
    wierszy: int
    zmieniono: datetime


class SpisList(BaseModel):
    listy: list[ListaApi]
    usuniete: list[ListaApi]
    dni_cofania: int


class WierszApi(BaseModel):
    nr: int
    pola: dict[str, Pole]  # liczby jako tekst z kropką, daty RRRR-MM-DD
    kto: str | None  # imię osoby; None: właściciel
    dodano: datetime


class WierszeListy(BaseModel):
    lista: ListaApi
    wiersze: list[WierszApi]
    razem: int  # ile wierszy pasuje, nie tylko te na stronie


class ZapisWiersza(BaseModel):
    nr: int | None = None  # brak: nowy wiersz
    pola: dict[Annotated[str, Field(max_length=80)], Annotated[str, Field(max_length=20_000)] | bool | None]
    bylo: dict[str, Pole] | None = None  # co człowiek miał przed oczami, gdy zaczął poprawiać


class NumerWiersza(BaseModel):
    nr: int


class NumerZmiany(BaseModel):
    zmiana: int


class WynikZmiany(BaseModel):
    nr: int | None = None
    zmiana: int | None  # do „Cofnij”; None: nic się nie zmieniło


def _ja() -> Gdzie:
    return Gdzie(WLASCICIEL, None, autor=AUTOR)


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _lista(w: Widok) -> ListaApi:
    return ListaApi(
        id=w.id,
        nazwa=w.nazwa,
        dopisek=w.opis,
        zakres=w.zakres,
        kolumny=[KolumnaApi(**k.slownik()) for k in w.kolumny],
        klucz=list(w.klucz_wiersza),
        wierszy=w.wierszy,
        zmieniono=_utc(w.zmieniono),
    )


def _wez(id_: int, *, usuniete: bool = False) -> Widok:
    for w in listy.moje(_ja(), usuniete=usuniete):
        if w.id == id_:
            return w
    raise HTTPException(404, "Tej listy już nie ma. Wróć do spisu list.")


def _nieznany(e: BladPamieci) -> HTTPException:
    listy.log.info("lista z okna: %s", e)
    return HTTPException(400, "Nie udało się zapisać. Wczytaj listę jeszcze raz i spróbuj ponownie.")


# --- odczyt -----------------------------------------------------------------------------------------------------------
def _tekst(t: str) -> str:
    return "'" + t.replace("'", "''") + "'"


def _pasuje(w: Widok, szukaj: str) -> str:
    """Warunek SQL: każde wpisane słowo stoi w którejś kolumnie. Data i kwota też tak, jak człowiek je pisze."""
    slowa = []
    for s in szukaj.replace("\0", "").split()[:8]:
        gdzie = []
        wzor = _tekst("%" + "".join(f"\\{z}" if z in "\\%_" else z for z in s) + "%")
        for k in w.kolumny:
            gdzie.append(f"{listy._q(k.nazwa)} LIKE {wzor} ESCAPE '\\'")
            if k.typ in ("liczba", "kwota", "data"):
                try:
                    v = str(listy.wartosc(k, s))
                except ValueError:
                    continue
                gdzie.append(
                    f"{listy._q(k.nazwa)} LIKE {_tekst(v + '%')}" if k.typ == "data" else f"{listy._q(k.nazwa)} = {v}"
                )
        slowa.append(f"({' OR '.join(gdzie)})")
    return " AND ".join(slowa) or "1"


def _porzadek(w: Widok, sortuj: str | None, *, malejaco: bool, domyslnie: str) -> str:
    kolumna = next((k.nazwa for k in w.kolumny if k.nazwa == sortuj), None)
    if kolumna is None:
        return domyslnie
    q = listy._q(kolumna)
    return f"{q} IS NULL, {q} {'DESC' if malejaco else 'ASC'}, {listy._q(listy.NR)}"


Szukaj = Annotated[str, Query(max_length=200)]
Sortuj = Annotated[str | None, Query(max_length=80)]


@router.get("", response_model=SpisList)
def spis():
    g = _ja()
    return SpisList(
        listy=[_lista(w) for w in listy.moje(g)],
        usuniete=[_lista(w) for w in listy.moje(g, usuniete=True)],
        dni_cofania=listy.DNI_COFANIA,
    )


@router.get("/{id_}", response_model=WierszeListy)
def wiersze(
    id_: int, szukaj: Szukaj = "", sortuj: Sortuj = None, *, malejaco: bool = False, ile: int = Query(NA_STRONIE, ge=1)
):
    """Wiersze do pokazania: bez wybranej kolumny najnowsze na górze."""
    w = _wez(id_)
    nr = listy._q(listy.NR)
    kolejnosc = _porzadek(w, sortuj, malejaco=malejaco, domyslnie=f"{nr} DESC")
    wynik = listy.zapytaj(
        w,
        f"SELECT {nr}, count(*) OVER () FROM lista WHERE {_pasuje(w, szukaj)} ORDER BY {kolejnosc}",  # noqa: S608
        ile=min(ile, listy.MAX_WIERSZY),
    )
    numery = [x[0] for x in wynik.wiersze]
    znane: dict[int, WierszApi] = {}
    with sesja() as s:
        imiona: dict[str | None, str | None] = {None: None, WLASCICIEL: None}
        for x in s.scalars(select(WierszListy).where(WierszListy.lista == id_)):
            if x.autor not in imiona:
                imiona[x.autor] = listy._kto(x.autor)
            znane[x.nr] = WierszApi(nr=x.nr, pola=json.loads(x.dane), kto=imiona[x.autor], dodano=_utc(x.dodano))
    return WierszeListy(
        lista=_lista(w),
        wiersze=[znane[n] for n in numery if n in znane],
        razem=wynik.wiersze[0][1] if wynik.wiersze else 0,
    )


def _excel(id_: int, szukaj: str, sortuj: str | None, *, malejaco: bool) -> tuple[str, bytes]:
    """To, co widać (szukanie i kolejność), ale wszystkie wiersze. Bez wybranej kolejności tak, jak były dopisywane."""
    w = _wez(id_)
    kolumny = ", ".join(listy._q(k.nazwa) for k in w.kolumny)
    kolejnosc = _porzadek(w, sortuj, malejaco=malejaco, domyslnie=listy._q(listy.NR))
    wynik = listy.zapytaj(
        w,
        f"SELECT {kolumny} FROM lista WHERE {_pasuje(w, szukaj)} ORDER BY {kolejnosc}",  # noqa: S608
        ile=listy.MAX_WIERSZY,
    )
    with tempfile.TemporaryDirectory() as k:
        p = Path(k) / "lista.xlsx"
        listy.do_xlsx(p, w, wynik, [])
        tresc = p.read_bytes()
    nazwa = "".join("-" if z in '/\\:*?<>|"' else z for z in w.nazwa).strip(" .") or "Lista"
    return f"{nazwa}.xlsx", tresc


@router.get("/{id_}/excel")
def excel(id_: int, szukaj: Szukaj = "", sortuj: Sortuj = None, *, malejaco: bool = False):
    nazwa, tresc = _excel(id_, szukaj, sortuj, malejaco=malejaco)
    return Response(
        tresc,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(nazwa)}"},
    )


class PlikListy(BaseModel):
    nazwa: str
    base64: str


@router.get("/{id_}/plik", response_model=PlikListy)
def plik(id_: int, szukaj: Szukaj = "", sortuj: Sortuj = None, *, malejaco: bool = False):
    """Ten sam Excel dla panelu serwera: odpowiedzi jadą tam zaszyfrowanym tekstem (telefon_api.py)."""
    nazwa, tresc = _excel(id_, szukaj, sortuj, malejaco=malejaco)
    return PlikListy(nazwa=nazwa, base64=base64.b64encode(tresc).decode())


# --- zmiany -----------------------------------------------------------------------------------------------------------
ZLE = {
    "data": "„{}”: wpisz datę, na przykład 3.12.2026.",
    "liczba": "„{}”: wpisz samą liczbę, na przykład 1230,50.",
    "kwota": "„{}”: wpisz samą kwotę, na przykład 1230,50.",
    "tak_nie": "„{}”: wybierz tak albo nie.",
    "wybor": "„{}”: wybierz jedną z wartości z listy.",
    "tekst": "„{}”: tekst jest za długi. Mieści się {} znaków.",
}


def _wartosc(k: Kolumna, v: Pole) -> Pole:
    try:
        return listy.wartosc(k, v)
    except (ValueError, ArithmeticError):
        raise HTTPException(422, ZLE[k.typ].format(k.nazwa, listy.MAX_TEKST)) from None


def _ostatnia_zmiana(id_: int) -> int | None:
    with sesja() as s:
        return s.scalar(select(func.max(ZmianaListy.id)).where(ZmianaListy.lista == id_))


def _sprawdz_klucz(w: Widok, dane: dict[int, dict], nr: int | None, nowe: dict) -> None:
    """Kolumna, po której Kamil poznaje wiersz, nie może być pusta ani się powtórzyć: inaczej dopisałby do złego."""
    if not w.klucz_wiersza:
        return
    t = listy._tozsamosc(nowe, w.klucz_wiersza)
    if not all(t):
        raise HTTPException(422, "Uzupełnij „{}”. Po tym Kamil poznaje wiersz.".format(", ".join(w.klucz_wiersza)))
    for inny, d in dane.items():
        if inny != nr and listy._tozsamosc(d, w.klucz_wiersza) == t:
            raise HTTPException(
                409,
                "Na liście jest już wiersz z takim samym „{}”. Znajdź go i popraw zamiast dodawać drugi.".format(
                    ", ".join(w.klucz_wiersza)
                ),
            )


@router.post("/{id_}/wiersz", response_model=WynikZmiany)
def zapisz_wiersz(id_: int, z: ZapisWiersza):
    """„Zapisz” w oknie wiersza: nowy albo poprawiony."""
    with _ZAPIS:
        w = _wez(id_)
        kolumny = {k.nazwa: k for k in w.kolumny}
        if obce := [n for n in z.pola if n not in kolumny]:
            raise HTTPException(
                409,
                f"Kolumny „{obce[0]}” nie ma już na tej liście. Zamknij to okno i otwórz wiersz jeszcze raz.",
            )
        pola = {n: _wartosc(kolumny[n], v) for n, v in z.pola.items()}
        with sesja() as s:
            dane = {x.nr: json.loads(x.dane) for x in s.scalars(select(WierszListy).where(WierszListy.lista == id_))}
        if z.nr is None:
            if not any(v is not None for v in pola.values()):
                raise HTTPException(422, "Wypełnij choć jedno pole.")
            if len(dane) >= listy.MAX_WIERSZY:
                raise HTTPException(
                    409,
                    f"Ta lista jest pełna: mieści {listy.MAX_WIERSZY} wierszy. Poproś Kamila, żeby założył następną.",
                )
            _sprawdz_klucz(w, dane, None, pola)
        else:
            if z.nr not in dane:
                raise HTTPException(404, "Tego wiersza już nie ma na liście.")
            teraz = dane[z.nr]
            pola = {n: v for n, v in pola.items() if teraz.get(n) != v}
            if z.bylo is not None and (inne := [n for n in pola if teraz.get(n) != z.bylo.get(n)]):
                raise HTTPException(
                    409,
                    f"Ktoś zmienił w tym czasie „{inne[0]}”. Zamknij to okno i otwórz wiersz jeszcze raz.",
                )
            if not pola:
                return WynikZmiany(nr=z.nr, zmiana=None)
            if not any(v is not None for v in (teraz | pola).values()):
                raise HTTPException(422, "Wypełnij choć jedno pole.")
            _sprawdz_klucz(w, dane, z.nr, teraz | pola)
        podane = listy.Podane([("wiersz", z.nr, pola)])
        try:
            zapis = listy.zapisz_z_numerem(_ja(), w, podane, slowa=())
        except BladPamieci as e:
            raise _nieznany(e) from None
        tablica.po_zmianie_listy(id_)  # ta sama lista na kanale zmienia się od razu
        return WynikZmiany(nr=z.nr or next(iter(zapis.nowe), None), zmiana=zapis.zmiana)


@router.post("/{id_}/wiersz/usun", response_model=WynikZmiany)
def usun_wiersz(id_: int, z: NumerWiersza):
    with _ZAPIS:
        w = _wez(id_)
        try:
            zapis = listy.zapisz_z_numerem(_ja(), w, None, [z.nr], slowa=())
        except BladPamieci:
            raise HTTPException(404, "Tego wiersza już nie ma na liście.") from None
        tablica.po_zmianie_listy(id_)
        return WynikZmiany(nr=z.nr, zmiana=zapis.zmiana)


@router.post("/{id_}/usun", response_model=WynikZmiany)
def usun_liste(id_: int):
    with _ZAPIS:
        zmiana = listy.usun(_ja(), _wez(id_))
        tablica.po_zmianie_listy(id_)  # na kanale nie zostaje tablica, która wygląda na aktualną
        return WynikZmiany(zmiana=zmiana)


@router.post("/{id_}/przywroc", response_model=ListaApi)
def przywroc_liste(id_: int):
    """Usunięta lista wraca ze wszystkimi wierszami."""
    with _ZAPIS:
        g = _ja()
        w = _wez(id_, usuniete=True)
        zajete = {listy.seria.klucz(x.nazwa) for x in listy.moje(g) if x.zakres == w.zakres}
        if listy.seria.klucz(w.nazwa) in zajete:
            raise HTTPException(
                409,
                f"Jest już nowa lista „{w.nazwa}”. Poproś Kamila, żeby zmienił jej nazwę, i przywróć tę jeszcze raz.",
            )
        listy.cofnij(g, w)  # usuniętej listy nikt już nie zmienia, więc ostatnia zmiana to samo usunięcie
        tablica.po_zmianie_listy(id_)
        return _lista(_wez(id_))


@router.post("/{id_}/cofnij", response_model=WynikZmiany)
def cofnij(id_: int, z: NumerZmiany):
    """„Cofnij” w dymku po zmianie w oknie. Gdy ktoś zmienił listę później, nic nie rusza."""
    with _ZAPIS:
        w = _wez(id_)
        if _ostatnia_zmiana(id_) != z.zmiana:
            raise HTTPException(
                409, "Nie cofnięto, bo ktoś zmienił tę listę później. Otwórz wiersz i popraw go ręcznie."
            )
        listy.cofnij(_ja(), w)
        tablica.po_zmianie_listy(id_)
        return WynikZmiany(zmiana=None)
