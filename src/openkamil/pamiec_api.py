"""API ekranów „Pamięć” i „Firma” w aplikacji OpenKamil.

Tu zmienia człowiek, nie model AI: może przenieść fakt do zespołu, usunąć go na zawsze, zmienić konto i NIP firmy.
Dlatego trasy działają tylko z okna aplikacji na tym komputerze albo przez bramkę serwera (kontener tej osoby),
nigdy ze strony w internecie. Każda zmiana zostawia wersję i da się ją cofnąć.

Właściciel Kamila to w aplikacji „wlasciciel”, a w Slacku i Teams także jego konto w zespole. Ekran pokazuje
wszystko, co widzi którakolwiek z tych tożsamości, i zmienia fakt oczami tej, która go widzi.
"""

from __future__ import annotations

import base64
import binascii
import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from openkamil import pamiec, pamiec_firma, pamiec_md, pamiec_o_pytaniu, przypiete
from openkamil import pliki as pl
from openkamil.ai.api import LOKALNE, tylko_lokalnie
from openkamil.config import ustawienia
from openkamil.ludzki_tekst import ludzki, z_powrotem
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

AUTOR = "Ty, w aplikacji"
MAX_PLIKU = 5 * 1024 * 1024  # cennik CSV/XLSX
ROZSZERZENIA = (".csv", ".xlsx", ".txt")


def z_okna(request: Request) -> None:
    """Okno aplikacji na tym komputerze albo bramka serwera; strona w internecie (nawet zaufana) nie."""
    if ustawienia().brama_sekret is not None:
        return  # tylko_lokalnie sprawdziło już sekret bramki
    origin = request.headers.get("origin")
    if origin is not None and (urlsplit(origin).hostname or "").lower() not in LOKALNE:
        raise HTTPException(403, tu("Pamięć i dane firmy zmienisz w aplikacji OpenKamil na tym komputerze."))


router = APIRouter(prefix="/ai", tags=["pamięć"], dependencies=[Depends(tylko_lokalnie), Depends(z_okna)])


def _ja() -> list[Gdzie]:
    """Tożsamości właściciela: aplikacja i jego konta w zespołach (Slack, Teams), w których pisał do Kamila."""
    return pamiec_md.wlasciciel(AUTOR)


def _blad(e: BladPamieci) -> HTTPException:
    return HTTPException(400, str(e)[:1].upper() + str(e)[1:])


def _dla_faktu(id_: int) -> Gdzie:
    for g in _ja():
        if pamiec.widoczny(g, id_):
            return g
    raise HTTPException(404, "Nie ma takiego wpisu w pamięci.")


# --- pamięć -----------------------------------------------------------------------------------------------------------
Zakres = Literal["osoba", "zespol", "ograniczony"]


class FaktApi(BaseModel):
    id: int
    tekst: str
    zakres: Zakres
    rodzaj: str
    temat: str | None
    kto_obiecal: str | None
    termin: str | None
    zrobione: bool
    stan: str
    zmieniono: str
    przypiety: bool = False
    o_pytaniu: str | None = None  # „bez_pytania”: to nie jest zgoda; „pozniejsza_zgoda”: osoba dała ją po tej prośbie


class ProceduraApi(BaseModel):
    nazwa: str
    opis: str
    tresc: str
    wersja: int
    zakres: Zakres


class StanPamieci(BaseModel):
    fakty: list[FaktApi]
    procedury: list[ProceduraApi]


class NowyFakt(BaseModel):
    tekst: str = Field(min_length=1, max_length=pamiec.MAX_FAKT)
    zakres: Literal["osoba", "zespol"] = "osoba"
    rodzaj: Literal["fakt", "preferencja", "ustalenie"] = "fakt"


class ZmianaFaktu(BaseModel):
    tekst: str = Field(min_length=1, max_length=pamiec.MAX_FAKT)


class Przeniesienie(BaseModel):
    zakres: Literal["osoba", "zespol"]


class Zrobione(BaseModel):
    zrobione: bool = True


class Przypiecie(BaseModel):
    przypiety: bool = True


class Wynik(BaseModel):
    opis: str


class WersjaFaktuApi(BaseModel):
    tekst: str
    stan: str
    powod_zmiany: str | None
    kto: str | None
    zapisano: str


class ZrodloFaktuApi(BaseModel):
    kanal: str | None
    miejsce: str | None
    kto: str | None
    opis: str | None
    kiedy: str


class HistoriaFaktu(BaseModel):
    id: int
    tekst: str
    stan: str
    zakres: Zakres
    wersje: list[WersjaFaktuApi]
    zrodla: list[ZrodloFaktuApi]


class NowaProcedura(BaseModel):
    nazwa: str = Field(min_length=2, max_length=80)
    tresc: str = Field(min_length=1, max_length=pamiec.MAX_PROCEDURA)
    opis: str = Field(default="", max_length=300)
    zakres: Literal["osoba", "zespol"] = "zespol"


class WersjaProceduryApi(BaseModel):
    wersja: int
    obecna: bool = False
    tresc: str | None = None
    powod: str | None = None
    zapisano: str


class Przywrocenie(BaseModel):
    nazwa: str = Field(min_length=2, max_length=80)
    wersja: int = Field(ge=1)
    id: int | None = Field(default=None, description="która z umiejętności o tej nazwie (prywatna albo zespołu)")


def _data(t: datetime | None) -> str | None:
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).isoformat()


def _o_pytaniu(f: pamiec.WidokFaktu) -> str | None:
    if not (f.stan == pamiec.AKTUALNY and pamiec_o_pytaniu.o_pytaniu(f.tekst)):
        return None
    if pamiec_o_pytaniu.bez_pytania(f.tekst):
        return "bez_pytania"
    return "pozniejsza_zgoda" if f.pozniejsze_zgody() else None


def _iso(t: str | None) -> str:
    """Daty z historii zapisane bez strefy to UTC: aplikacja pokaże je w czasie lokalnym."""
    if not t:
        return ""
    try:
        return _data(datetime.fromisoformat(t)) or ""
    except ValueError:
        return t


def _fakt_api(g: Gdzie, f: pamiec.WidokFaktu) -> FaktApi:
    return FaktApi(
        id=f.id,
        tekst=ludzki(g.osoba, f.tekst),
        zakres=f.zakres,
        rodzaj=f.rodzaj,
        temat=f.temat,
        kto_obiecal=f.kto_obiecal,
        termin=_data(f.termin),
        zrobione=f.zrobione,
        stan=f.stan,
        zmieniono=_data(f.zmieniono) or "",
        przypiety=f.przypiety,
        o_pytaniu=_o_pytaniu(f),
    )


@router.get("/pamiec", response_model=StanPamieci)
def pamiec_stan(
    zapomniane: Annotated[bool, Query(description="także zapomniane i zastąpione (do przywrócenia)")] = False,
):
    """Wszystko, co Kamil pamięta: fakty, ustalenia, lekcje i procedury. Najnowsze pierwsze."""
    stany = (pamiec.AKTUALNY, pamiec.ZASTAPIONY, pamiec.ZAPOMNIANY) if zapomniane else (pamiec.AKTUALNY,)
    fakty: dict[int, FaktApi] = {}
    procedury: dict[tuple[str, str], ProceduraApi] = {}
    for g in _ja():
        for f in pamiec.fakty(g, stany=stany):
            if f.id not in fakty:
                fakty[f.id] = _fakt_api(g, f)
        for p in pamiec.procedury(g):
            procedury.setdefault(
                (p.zakres, p.klucz, p.nazwa),
                ProceduraApi(
                    nazwa=p.nazwa,
                    opis=ludzki(g.osoba, p.opis),
                    tresc=ludzki(g.osoba, p.tresc),
                    wersja=p.wersja,
                    zakres=p.zakres,
                ),
            )
    return StanPamieci(
        fakty=sorted(fakty.values(), key=lambda f: (f.zmieniono, f.id), reverse=True),
        procedury=sorted(procedury.values(), key=lambda p: p.nazwa.casefold()),
    )


@router.post("/pamiec/fakty", response_model=FaktApi)
def pamiec_dodaj(n: NowyFakt):
    try:
        f = pamiec.zapisz_fakt(
            _ja()[0],
            n.tekst,
            n.zakres,
            rodzaj=n.rodzaj,
            zrodlo=pamiec.Zrodlo("aplikacja", opis="dodane na ekranie Pamięć", wlasne=True),
        )
    except BladPamieci as e:
        raise _blad(e) from None
    return _fakt_api(_ja()[0], f)


def _akcja(id_: int, f) -> Wynik:  # noqa: ANN001
    g = _dla_faktu(id_)
    try:
        return Wynik(opis=f(g))
    except BladPamieci as e:
        raise _blad(e) from None


@router.post("/pamiec/fakty/{id_}", response_model=Wynik)
def pamiec_zmien(id_: int, z: ZmianaFaktu):
    def zmien(g: Gdzie) -> str:
        # Okno pokazuje „#social”, a w pamięci stoi kod kanału: to, czego człowiek nie ruszył, zostaje z kodem.
        dawny = pamiec.historia_faktu(g, id_)["tekst"]
        return pamiec.zmien_fakt(g, id_, z_powrotem(dawny, z.tekst), powod="poprawione na ekranie Pamięć")

    return _akcja(id_, zmien)


@router.post("/pamiec/fakty/{id_}/zapomnij", response_model=Wynik)
def pamiec_zapomnij(id_: int):
    """Zapomnij: Kamil przestaje z tego korzystać, ale wpis zostaje w historii do cofnięcia."""
    return _akcja(id_, lambda g: pamiec.zmien_fakt(g, id_, "", powod="zapomniane na ekranie Pamięć"))


@router.post("/pamiec/fakty/{id_}/cofnij", response_model=Wynik)
def pamiec_cofnij(id_: int):
    return _akcja(id_, lambda g: pamiec.cofnij_fakt(g, id_))


@router.post("/pamiec/fakty/{id_}/zakres", response_model=Wynik)
def pamiec_przenies(id_: int, p: Przeniesienie):
    return _akcja(id_, lambda g: pamiec.przenies_fakt(g, id_, p.zakres))


@router.post("/pamiec/fakty/{id_}/zrobione", response_model=Wynik)
def pamiec_zrobione(id_: int, z: Zrobione):
    return _akcja(id_, lambda g: pamiec.oznacz_zrobione(g, id_, z.zrobione))


@router.post("/pamiec/fakty/{id_}/przypnij", response_model=Wynik)
def pamiec_przypnij(id_: int, p: Przypiecie):
    """Przypięty wpis idzie do każdego zlecenia, a nie tylko do pasujących."""
    return _akcja(id_, lambda g: przypiete.przypnij(g, id_, p.przypiety))


@router.get("/pamiec/fakty/{id_}/historia", response_model=HistoriaFaktu)
def pamiec_historia(id_: int):
    g = _dla_faktu(id_)
    h = pamiec.historia_faktu(g, id_)
    h["tekst"] = ludzki(g.osoba, h["tekst"])
    for w in h["wersje"]:
        w["tekst"] = ludzki(g.osoba, w["tekst"])
        w["zapisano"] = _iso(w.get("zapisano"))
    for z in h["zrodla"]:
        z["kiedy"] = _iso(z.get("kiedy"))
    return h


@router.delete("/pamiec/fakty/{id_}", status_code=204)
def pamiec_usun(id_: int):
    """Usuń na zawsze: razem z historią i źródłami. Tego nie da się cofnąć (aplikacja pyta wcześniej)."""
    _akcja(id_, lambda g: pamiec.usun_na_zawsze(g, id_))


@router.post("/pamiec/procedury", response_model=Wynik)
def pamiec_procedura(n: NowaProcedura):
    """Nowa procedura albo nowa wersja istniejącej (poprzednia zostaje do przywrócenia)."""
    g = _znajdz_procedure(n.nazwa, n.zakres) or _ja()[0]
    tresc, opis = jak_zapisane(g, n.nazwa, n.zakres, n.tresc, n.opis)
    try:
        return Wynik(
            opis=pamiec.zapisz_procedure(g, n.nazwa, tresc, opis=opis, powod="zmienione w aplikacji", zakres=n.zakres)
        )
    except BladPamieci as e:
        raise _blad(e) from None


def jak_zapisane(g: Gdzie, nazwa: str, zakres: str, tresc: str, opis: str) -> tuple[str, str]:
    """Okno pokazuje „#social” zamiast kodu kanału i czynność zamiast nazwy narzędzia, a Kamil czyta jedno i drugie:
    to, czego człowiek nie ruszył, wraca do dawnej postaci. Własna wersja gotowej umiejętności: z tej gotowej."""
    from openkamil import umiejetnosci

    nazwa = pamiec.czysta_nazwa(nazwa)
    moje = (p for p in pamiec.procedury(g) if (p.nazwa, p.zakres, p.klucz) == (nazwa, zakres, g.klucz(zakres)))
    gotowe = (p for p in umiejetnosci.gotowe().values() if p.nazwa.casefold() == nazwa.casefold())
    p = next(moje, None) or next(gotowe, None)
    return (z_powrotem(p.tresc, tresc), z_powrotem(p.opis, opis)) if p else (tresc, opis)


def _znajdz_procedure(nazwa: str, zakres: str | None = None, id_: int | None = None) -> Gdzie | None:
    """Czyimi oczami zmienić procedurę: tożsamość, do której należy (zespół w Slacku albo aplikacja)."""
    for g in _ja():
        for p in pamiec.procedury(g):
            ta = p.nazwa == nazwa.strip() and zakres in (None, p.zakres) and id_ in (None, p.id)
            if ta and p.klucz == g.klucz(p.zakres):
                return g
    return None


@router.get("/pamiec/procedury/historia", response_model=list[WersjaProceduryApi])
def pamiec_procedura_historia(nazwa: Annotated[str, Query(min_length=2, max_length=80)], id: int | None = None):  # noqa: A002
    g = _znajdz_procedure(nazwa, id_=id)
    if g is None:
        raise HTTPException(404, "Nie ma takiej procedury.")
    return [
        WersjaProceduryApi(
            wersja=w["wersja"],
            obecna=bool(w.get("obecna")),
            tresc=ludzki(g.osoba, w["tresc"]) if w.get("tresc") else w.get("tresc"),
            powod=w.get("powod_zmiany_po"),
            zapisano=_iso(w.get("zapisano") or w.get("zmieniono")),
        )
        for w in pamiec.historia_procedury(g, nazwa, id_=id)
    ]


@router.post("/pamiec/procedury/przywroc", response_model=Wynik)
def pamiec_procedura_przywroc(p: Przywrocenie):
    g = _znajdz_procedure(p.nazwa, id_=p.id)
    if g is None:
        raise HTTPException(404, "Nie ma takiej procedury.")
    try:
        return Wynik(opis=pamiec.przywroc_procedure(g, p.nazwa, p.wersja, id_=p.id))
    except BladPamieci as e:
        raise _blad(e) from None


# --- firma ------------------------------------------------------------------------------------------------------------
class DanaFirmy(BaseModel):
    klucz: str
    etykieta: str
    wartosc: str | None
    chroniona: bool = Field(description="konto i NIP: z rozmowy z Kamilem ich nie zmienisz, tylko tutaj")
    uwagi: list[str] = Field(default_factory=list, description="np. NIP nie przechodzi sprawdzenia")
    w_zespolach: list[dict] = Field(default_factory=list, description="inna wartość w zespole (Slack, Teams)")


class PozycjaApi(BaseModel):
    nazwa: str
    cena: str = Field(description="netto, np. „1 200,00 zł”")
    jednostka: str | None
    vat: str | None
    kod: str | None


class CennikApi(BaseModel):
    id: int
    plik: str
    ile: int
    zapisano: str
    pozycje: list[PozycjaApi]


class WersjaCennikaApi(BaseModel):
    id: int
    plik: str
    autor: str | None
    cofniety: bool
    aktualny: bool
    zapisano: str


class StanFirmy(BaseModel):
    dane: list[DanaFirmy]
    cennik: CennikApi | None
    wersje_cennika: list[WersjaCennikaApi]


class ZmianyFirmy(BaseModel):
    zmiany: dict[str, str | None] = Field(min_length=1, max_length=len(pamiec_firma.KLUCZE))


class CofniecieDanej(BaseModel):
    klucz: str = Field(max_length=20)


class ZmianaFirmyApi(BaseModel):
    id: int
    klucz: str
    etykieta: str
    stara: str | None
    nowa: str | None
    autor: str | None
    zrodlo: str | None
    zapisano: str


class PlikCennika(BaseModel):
    nazwa: str = Field(min_length=1, max_length=200)
    dane: str = Field(description="zawartość pliku w base64", max_length=MAX_PLIKU * 4 // 3 + 8)


class WynikImportu(BaseModel):
    opis: str
    pominiete: list[str]
    cennik: CennikApi


POKAZ_POZYCJI = 300


def _cennik_api(c: pamiec_firma.Cennik, szukaj: str | None = None) -> CennikApi:
    pozycje = pamiec_firma.szukaj_w_cenniku(Gdzie(), szukaj, limit=POKAZ_POZYCJI, c=c) if szukaj else c.pozycje
    return CennikApi(
        id=c.id,
        plik=c.plik,
        ile=len(c.pozycje),
        zapisano=_data(c.zapisano) or "",
        pozycje=[
            PozycjaApi(nazwa=x.nazwa, cena=pl.zl(x.cena), jednostka=x.jednostka, vat=x.vat, kod=x.kod)
            for x in pozycje[:POKAZ_POZYCJI]
        ],
    )


def _stan_firmy(szukaj: str | None = None) -> StanFirmy:
    g = Gdzie(WLASCICIEL, None, autor=AUTOR)
    profil = pamiec_firma.profil(g)
    inne = pamiec_firma.inne_wartosci(g)
    dane = [
        DanaFirmy(
            klucz=k,
            etykieta=pamiec_firma.ETYKIETY[k],
            wartosc=profil.get(k),
            chroniona=k in pamiec_firma.CHRONIONE,
            uwagi=pamiec_firma._uwagi(k, profil[k]) if profil.get(k) else [],  # noqa: SLF001
            w_zespolach=inne.get(k, []),
        )
        for k in pamiec_firma.KLUCZE
    ]
    c = pamiec_firma.cennik(g)
    return StanFirmy(
        dane=dane,
        cennik=_cennik_api(c, szukaj) if c else None,
        wersje_cennika=[
            WersjaCennikaApi(**{k: v for k, v in w.items() if k != "zespol"}) for w in pamiec_firma.wersje_cennika(g)
        ],
    )


@router.get("/firma", response_model=StanFirmy)
def firma_stan(szukaj: Annotated[str | None, Query(max_length=200)] = None):
    """Dane firmy, aktualny cennik (albo pozycje pasujące do `szukaj`) i jego wersje."""
    return _stan_firmy(szukaj)


@router.post("/firma", response_model=StanFirmy)
def firma_zmien(z: ZmianyFirmy):
    """Zmiana danych firmy przez człowieka, także konta i NIP. Działa we wszystkich rozmowach Kamila."""
    try:
        pamiec_firma.ustaw_wszedzie(z.zmiany, autor=AUTOR, wlasne=True)
    except BladPamieci as e:
        raise _blad(e) from None
    return _stan_firmy()


@router.post("/firma/cofnij", response_model=StanFirmy)
def firma_cofnij(c: CofniecieDanej):
    try:
        pamiec_firma.cofnij_wszedzie(c.klucz, autor=AUTOR)
    except BladPamieci as e:
        raise _blad(e) from None
    return _stan_firmy()


@router.get("/firma/historia", response_model=list[ZmianaFirmyApi])
def firma_historia(klucz: Annotated[str | None, Query(max_length=20)] = None):
    return pamiec_firma.historia(Gdzie(zespol=None), klucz)


@router.post("/firma/cennik", response_model=WynikImportu)
def firma_cennik(p: PlikCennika):
    """Nowa wersja cennika z pliku CSV albo XLSX (poprzednia zostaje do przywrócenia)."""
    nazwa = Path(p.nazwa).name
    if not nazwa.lower().endswith(ROZSZERZENIA):
        raise HTTPException(400, "Cennik wczytam z pliku CSV albo XLSX (Excel).")
    try:
        surowe = base64.b64decode(p.dane, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "Nie udało się odczytać pliku. Spróbuj wybrać go jeszcze raz.") from None
    if len(surowe) > MAX_PLIKU:
        raise HTTPException(413, "Plik cennika jest za duży (najwyżej 5 MB).")
    with tempfile.TemporaryDirectory(prefix="openkamil-cennik-") as kat:
        sciezka = Path(kat) / nazwa
        sciezka.write_bytes(surowe)
        try:
            c, pominiete = pamiec_firma.importuj_cennik(Gdzie(zespol=None), sciezka, autor=AUTOR)
        except BladPamieci as e:
            raise _blad(e) from None
    return WynikImportu(
        opis=f"Wczytano {len(c.pozycje)} pozycji z pliku „{c.plik}”.",
        pominiete=pominiete[:20],
        cennik=_cennik_api(c),
    )


@router.post("/firma/cennik/cofnij", response_model=Wynik)
def firma_cennik_cofnij():
    try:
        return Wynik(opis=pamiec_firma.cofnij_cennik(Gdzie(zespol=None)))
    except BladPamieci as e:
        raise _blad(e) from None


@router.post("/firma/cennik/{id_}/przywroc", response_model=Wynik)
def firma_cennik_przywroc(id_: int):
    try:
        return Wynik(opis=pamiec_firma.przywroc_cennik(Gdzie(zespol=None), id_))
    except BladPamieci as e:
        raise _blad(e) from None


@router.delete("/firma/cennik/{id_}", status_code=204)
def firma_cennik_usun(id_: int):
    try:
        pamiec_firma.usun_cennik_na_zawsze(Gdzie(zespol=None), id_)
    except BladPamieci as e:
        raise _blad(e) from None


# --- pliki .md (Obsidian) ---------------------------------------------------------------------------------------------
MAX_PLIKOW_MD = 25 * 1024 * 1024  # łącznie w jednym wczytaniu (pliki .md albo .zip)


class EksportMd(BaseModel):
    nazwa: str
    zip: str = Field(description="archiwum ZIP w base64")
    plikow: int


class PlikMd(BaseModel):
    nazwa: str = Field(min_length=1, max_length=300)
    dane: str = Field(description="zawartość pliku w base64", max_length=MAX_PLIKOW_MD * 4 // 3 + 8)


class PlikiMd(BaseModel):
    pliki: list[PlikMd] = Field(min_length=1, max_length=pamiec_md.MAX_PLIKOW)


class KrokImportu(BaseModel):
    rodzaj: Literal["fakt", "nowy", "zrobione", "firma", "procedura", "nowa_procedura"]
    id: int | None = None
    tekst: str | None = Field(default=None, max_length=pamiec.MAX_FAKT)
    zrobione: bool | None = None
    klucz: str | None = Field(default=None, max_length=160)
    wersja: int | None = None
    nazwa: str | None = Field(default=None, max_length=80)
    zakres: Literal["osoba", "zespol"] | None = None


class WynikImportuMd(BaseModel):
    opis: str
    zmienione: int
    dodane: int
    bez_zmian: int
    pominiete: list[str]
    uwagi: list[str]
    cofnij: list[KrokImportu]


class Cofniecie(BaseModel):
    kroki: list[KrokImportu] = Field(max_length=5000)


class StanKopiiApi(BaseModel):
    folder: str
    zapisano: str | None
    zmienione: list[str]


def _wynik_md(w: pamiec_md.WynikImportu) -> WynikImportuMd:
    return WynikImportuMd(
        opis=w.opis(),
        zmienione=w.zmienione,
        dodane=w.dodane,
        bez_zmian=w.bez_zmian,
        pominiete=w.pominiete,
        uwagi=w.uwagi,
        cofnij=[KrokImportu(**k) for k in w.kroki],
    )


@router.get("/pamiec/pliki", response_model=EksportMd)
def pamiec_eksport():
    """Cała pamięć jako folder .md (zgodny z Obsidianem) w archiwum ZIP."""
    pliki = pamiec_md.eksport(_ja(), do_pobrania=True)
    dzien = datetime.now().astimezone().date().isoformat()
    return EksportMd(nazwa=f"Pamięć Kamila {dzien}.zip", zip=pamiec_md.zip_base64(pliki), plikow=len(pliki))


@router.post("/pamiec/pliki", response_model=WynikImportuMd)
def pamiec_import(p: PlikiMd):
    """Zmiany z plików .md albo .zip: poprawki, nowe wpisy, odhaczone ustalenia. Usunięta linia niczego nie kasuje."""
    przeslane = []
    try:
        for x in p.pliki:
            przeslane.append((x.nazwa, base64.b64decode(x.dane, validate=True)))
    except (binascii.Error, ValueError):
        raise HTTPException(400, "Nie udało się odczytać pliku. Spróbuj wybrać go jeszcze raz.") from None
    if sum(len(d) for _, d in przeslane) > MAX_PLIKOW_MD:
        raise HTTPException(400, "Za dużo naraz: wybierz do 25 MB plików.")
    try:
        pliki = pamiec_md.z_przeslanych(przeslane)
        return _wynik_md(pamiec_md.wczytaj(pliki, _ja(), autor=AUTOR))
    except BladPamieci as e:
        raise _blad(e) from None


@router.post("/pamiec/pliki/cofnij", response_model=Wynik)
def pamiec_import_cofnij(c: Cofniecie):
    try:
        kroki = [k.model_dump(exclude_none=True) for k in c.kroki]
        return Wynik(opis=pamiec_md.cofnij(kroki, _ja(), autor=AUTOR))
    except BladPamieci as e:
        raise _blad(e) from None


def _stan_kopii() -> StanKopiiApi:
    st = pamiec_md.stan_kopii()
    return StanKopiiApi(folder=st.folder, zapisano=_iso(st.zapisano) or None, zmienione=st.zmienione)


@router.get("/pamiec/kopia", response_model=StanKopiiApi)
def pamiec_kopia():
    """Gdzie Kamil trzyma kopię .md i czy ktoś zmienił ją innym programem."""
    return _stan_kopii()


@router.post("/pamiec/kopia/wczytaj", response_model=WynikImportuMd)
def pamiec_kopia_wczytaj():
    """Zmiany zrobione w kopii (np. w Obsidianie) trafiają do pamięci; potem Kamil zapisuje świeżą kopię."""
    try:
        return _wynik_md(pamiec_md.wczytaj_kopie(_ja(), autor=AUTOR))
    except BladPamieci as e:
        raise _blad(e) from None


@router.post("/pamiec/kopia/odswiez", response_model=StanKopiiApi)
def pamiec_kopia_odswiez():
    """Zostaw kopię Kamila: zmiany zrobione w kopii innym programem przepadają, pliki dodane obok zostają."""
    pamiec_md.odswiez_kopie(_ja(), wymus=True)
    return _stan_kopii()
