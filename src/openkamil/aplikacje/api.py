"""Ekran „Aplikacje” w oknie OpenKamil: lista podłączonych serwerów, dodawanie, logowanie, test i odłączanie.

Tylko z okna aplikacji na tym komputerze (jak „Wiedza i dane”). Klucz i sekret klienta przychodzą tylko tędy i od razu
trafiają zaszyfrowane do pliku; nie wracają w żadnej odpowiedzi. Powrót z logowania przychodzi z przeglądarki na tym
komputerze (zwykłe przejście GET na 127.0.0.1); chroni go jednorazowy, losowy `state`."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from openkamil import powrot_logowania, strona_powrotu
from openkamil.ai.api import _tylko_okno_aplikacji, tylko_lokalnie
from openkamil.aplikacje import katalog, rdzen
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.wiedza.mcp import BladWiedzy

router = APIRouter(
    prefix="/ai/aplikacje",
    tags=["aplikacje"],
    dependencies=[Depends(tylko_lokalnie), Depends(_tylko_okno_aplikacji)],
)

Logowanie = Literal["oauth", "oauth_klient", "klucz", "brak"]


class Test(BaseModel):
    ok: bool
    tekst: str
    kiedy: str | None = None
    krok: str | None = Field(None, description="co naprawi połączenie (rdzen.krok_naprawy); None, gdy działa")


class Aplikacja(BaseModel):
    id: str
    nazwa: str
    adres: str
    rodzaj: Literal["mcp", "api"] = "mcp"
    logowanie: Logowanie
    polaczona: bool = Field(description="działa: publiczna, z kluczem albo zalogowana")
    wylaczona: bool = Field(False, description="człowiek ją wyłączył: logowanie zostaje, Kamil z niej nie korzysta")
    wygaslo: bool = Field(False, description="logowanie wygasło albo cofnięte: trzeba zalogować ponownie")
    zespol: bool = Field(False, description="korzysta cały zespół (inaczej tylko osoba, która podłączyła)")
    dodano: str | None = None
    polaczono: str | None = None
    narzedzi: int = 0
    test: Test | None = None
    katalog: str | None = None
    cudza: bool = Field(False, description="podłączyła ją inna osoba z zespołu: dostęp działa dla niej")
    kto: str | None = Field(None, description="kto podłączył, gdy nie właściciel")


class PozycjaKatalogu(BaseModel):
    id: str
    nazwa: str
    adres: str
    logowanie: Logowanie
    opis: str
    wskazowka: str = ""
    podlaczona: bool = False


class StanAplikacji(BaseModel):
    aplikacje: list[Aplikacja]
    katalog: list[PozycjaKatalogu]
    powrot: str = Field(description="adres powrotu z logowania (do wpisania u dostawcy przy własnej aplikacji OAuth)")


class NowaAplikacja(BaseModel):
    katalog: str | None = Field(None, max_length=60, description="id z katalogu (zamiast adresu)")
    adres: str | None = Field(None, max_length=500)
    nazwa: str | None = Field(None, max_length=60)
    zespol: bool = False
    klucz: str | None = Field(None, max_length=4000, description="klucz albo token; trafia tylko do sejfu")
    naglowek: str | None = Field(None, max_length=100, description="nagłówek klucza (domyślnie Authorization: Bearer)")
    rodzaj: Literal["mcp", "api"] = Field("mcp", description="api: zwykłe API zamiast serwera MCP")
    opis: str | None = Field(None, max_length=400, description="api: co tam jest i gdzie jest dokumentacja")
    sprawdz: str | None = Field(None, max_length=300, description="api: ścieżka do sprawdzenia klucza, np. /me")
    klient_id: str | None = Field(None, max_length=500)
    klient_sekret: str | None = Field(None, max_length=2000)


class Dodana(BaseModel):
    aplikacja: Aplikacja
    tekst: str
    zaloguj: bool = Field(description="trzeba jeszcze zalogować się w przeglądarce")


class WynikTestu(BaseModel):
    aplikacja: Aplikacja
    ok: bool
    tekst: str


class AdresLogowania(BaseModel):
    adres: str


class Klucz(BaseModel):
    klucz: str = Field(min_length=1, max_length=4000)
    dla_innej_osoby: bool = Field(False, description="potwierdzenie: klucz ma działać dla osoby, która podłączyła")


class Zaloguj(BaseModel):
    dla_innej_osoby: bool = Field(False, description="potwierdzenie: logowanie ma działać dla osoby, która podłączyła")


class UstawAplikacje(BaseModel):
    zespol: bool | None = None
    wlaczona: bool | None = Field(None, description="false: Kamil przestaje korzystać, logowanie zostaje")
    nazwa: str | None = Field(None, max_length=60)


class PowrotLogowania(BaseModel):
    state: str = Field(min_length=1, max_length=200)
    code: str | None = Field(None, max_length=4000)
    iss: str | None = Field(None, max_length=500)
    error: str | None = Field(None, max_length=200)


class PolaczonaUsluga(BaseModel):
    nazwa: str


def _powrot(request: Request) -> str:
    return powrot_logowania.adres(request.url.port, rdzen.SCIEZKA_POWROTU)


def _stan(request: Request) -> StanAplikacji:
    aplikacje = rdzen.lista()
    adresy = {a["adres"] for a in aplikacje if not a["cudza"]}
    return StanAplikacji(
        aplikacje=[Aplikacja(**a) for a in aplikacje],
        katalog=[
            PozycjaKatalogu(
                id=k.id,
                nazwa=k.nazwa,
                adres=k.adres,
                logowanie=k.logowanie,
                opis=k.opis,
                wskazowka=k.wskazowka,
                podlaczona=k.adres in adresy,
            )
            for k in katalog.KATALOG
        ],
        powrot=_powrot(request),
    )


def _blad(e: BladWiedzy, kod: int = 400) -> HTTPException:
    """Błąd z krokiem naprawy w nagłówku: okno pokazuje swoje zdanie w języku człowieka, nie tekst serwera."""
    krok = getattr(e, "krok", None)
    return HTTPException(kod, str(e), headers={"X-Krok": krok} if krok else None)


def _jedna(id_: str) -> Aplikacja:
    r = rdzen.rekord(id_)
    if r is None:
        raise HTTPException(404, "Tej aplikacji już nie ma na liście.")
    return Aplikacja(**rdzen.widok(r))


def _kto() -> str:
    """Właściciel w zapisie: jego konto w Slacku, gdy znane (przyciski na karcie w Slacku rozpoznają go po nim)."""
    from openkamil.aplikacje.slack_aplikacji import _wlasciciel_slacka

    try:
        return _wlasciciel_slacka() or WLASCICIEL
    except Exception:  # noqa: BLE001  (Slack niepodłączony: właściciel z okna aplikacji)
        return WLASCICIEL


@router.get("", response_model=StanAplikacji)
def stan(request: Request):
    return _stan(request)


@router.post("", response_model=Dodana)
async def dodaj(n: NowaAplikacja):
    if not (n.adres or n.katalog):
        raise HTTPException(400, "Podaj adres serwera albo wybierz usługę z listy.")
    if n.katalog and katalog.pozycja(n.katalog) is None:
        raise HTTPException(400, "Nie znam tej usługi.")
    kto = await run_in_threadpool(_kto)
    try:
        w, d = await run_in_threadpool(
            lambda: rdzen.dodaj(
                n.nazwa,
                n.adres or "",
                osoba=WLASCICIEL,
                kto=kto,
                zespol=n.zespol,
                klucz=n.klucz or None,
                naglowek=n.naglowek or None,
                klient_id=n.klient_id or None,
                klient_sekret=n.klient_sekret or None,
                katalog_id=n.katalog,
                rodzaj=n.rodzaj,
                opis=n.opis or None,
                sprawdz=n.sprawdz or None,
            )
        )
    except BladWiedzy as e:
        raise _blad(e) from None
    zaloguj = not w["polaczona"]
    tekst = (
        "Kliknij „Zaloguj”, żeby dokończyć połączenie w przeglądarce."
        if zaloguj
        else (d.tekst if n.rodzaj == "api" else "Połączenie działa.")
    )
    return Dodana(aplikacja=Aplikacja(**w), tekst=tekst, zaloguj=zaloguj)


@router.post("/powrot", response_model=PolaczonaUsluga)
async def powrot_z_panelu(p: PowrotLogowania):
    """Serwer klienta: panel oddaje tu to, z czym dostawca odesłał przeglądarkę właściciela (powrot_logowania.py)."""
    try:
        nazwa = await run_in_threadpool(powrot_logowania.dokoncz, p.state, p.code, p.iss, p.error)
    except BladPamieci as e:
        raise HTTPException(409, str(e)) from None
    return PolaczonaUsluga(nazwa=nazwa)


@router.post("/{id_}/zaloguj", response_model=AdresLogowania)
async def zaloguj(id_: str, request: Request, z: Zaloguj | None = None):
    _jedna(id_)
    zgoda = z is not None and z.dla_innej_osoby
    try:
        adres = await run_in_threadpool(lambda: rdzen.zacznij_logowanie(id_, _powrot(request), dla_innej_osoby=zgoda))
        return AdresLogowania(adres=adres)
    except rdzen.CudzaAplikacja as e:
        raise HTTPException(409, str(e)) from None
    except BladWiedzy as e:
        raise _blad(e, 502) from None


@router.post("/{id_}/testuj", response_model=WynikTestu)
async def testuj(id_: str):
    _jedna(id_)
    try:
        d = await run_in_threadpool(rdzen.testuj, id_)
    except BladWiedzy as e:
        raise _blad(e) from None
    return WynikTestu(aplikacja=_jedna(id_), ok=d.stan == "ok", tekst=d.tekst)


@router.put("/{id_}/klucz", response_model=WynikTestu)
async def klucz(id_: str, k: Klucz):
    """Klucz do aplikacji przygotowanej przez Kamila albo wymiana starego. Zapis tylko, gdy połączenie działa."""
    _jedna(id_)
    try:
        w, d = await run_in_threadpool(lambda: rdzen.wpisz_klucz(id_, k.klucz, dla_innej_osoby=k.dla_innej_osoby))
    except rdzen.CudzaAplikacja as e:
        raise HTTPException(409, str(e)) from None
    except BladWiedzy as e:
        raise _blad(e) from None
    return WynikTestu(aplikacja=Aplikacja(**w), ok=True, tekst=d.tekst)


@router.put("/{id_}", response_model=Aplikacja)
def ustaw(id_: str, u: UstawAplikacje):
    _jedna(id_)
    try:
        return Aplikacja(**rdzen.ustaw(id_, zespol=u.zespol, nazwa=u.nazwa, wlaczona=u.wlaczona))
    except BladWiedzy as e:
        raise _blad(e) from None


@router.delete("/{id_}", status_code=204)
async def odlacz(id_: str):
    _jedna(id_)
    try:
        await run_in_threadpool(rdzen.odlacz, id_)
    except BladWiedzy as e:
        raise _blad(e) from None


@router.get("/oauth/powrot", response_class=HTMLResponse, include_in_schema=False)
async def strona_po_logowaniu(
    request: Request, state: str = "", code: str | None = None, iss: str | None = None, error: str | None = None
):
    jezyki = request.headers.get("accept-language")
    try:
        nazwa = await run_in_threadpool(rdzen.dokoncz_logowanie, state[:200], code, iss, error)
    except BladWiedzy as e:
        return strona_powrotu.nie_polaczono(str(e), jezyki, przerwane=error == "access_denied")
    return strona_powrotu.polaczono(nazwa, jezyki)
