"""API „Połącz konto AI” (`/ai/*`). Tylko z localhost: to jest sterowanie logowaniem do cudzej subskrypcji.

Zabezpieczenia (bez panelu z logowaniem, który jeszcze nie istnieje):
- adres klienta musi być pętlą zwrotną, a nagłówki Host i Origin muszą wskazywać localhost (ochrona przed obcą stroną
  otwartą w tej samej przeglądarce i przed „DNS rebinding”);
- każde żądanie zmieniające (POST, DELETE) wymaga nagłówka `X-OpenKamil`, co wymusza zapytanie wstępne CORS, którego serwer
  nie przepuszcza, więc obca strona nie może go wysłać;
- kod logowania jest czytany z surowego ciała żądania, żeby żaden komunikat błędu go nie powtórzył;
- strona OpenKamil (`zaufane_strony`) nie steruje Kamilem: może tylko sprawdzić, czy działa na tym komputerze
  (`GET /ai/obecnosc`, bez żadnych danych). Resztę konfiguracji człowiek kończy w oknie aplikacji. Żądanie z Origin
  strony do każdego innego adresu dostaje 403, a CORS dostaje tylko adres obecności.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import time
from collections import deque
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import UTC, datetime
from functools import partial
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from openkamil import dlugie, polecenia, przerwanie, samo_tak
from openkamil.ai.komunikatory import Dostawca, Kanal, UstawieniaKanalu, WyborPracy, odmowa, wczytaj, zapisz
from openkamil.ai.logowanie import BladAi, LogowanieAi, domyslna_usluga
from openkamil.config import ustawienia
from openkamil.czynnosci import Czynnosc
from openkamil.providers import opisy
from openkamil.zdania_serwera import tu

LOKALNE = {"localhost", "127.0.0.1", "::1"}
NAGLOWEK = "X-OpenKamil"


def _host(adres: str) -> str:
    return (urlsplit("//" + adres).hostname or "").lower()


NAGLOWEK_BRAMY = "X-OpenKamil-Brama"


def zaufana_strona(origin: str | None) -> bool:
    """Strona OpenKamil, która może sterować Kamilem na tym komputerze (dokładne porównanie schematu i hosta)."""
    if not origin or ustawienia().brama_sekret is not None:
        return False
    return origin.rstrip("/") in {s.rstrip("/") for s in ustawienia().zaufane_strony}


OBECNOSC = "/ai/obecnosc"


class CorsStronyKonfiguracji:
    """CORS tylko dla adresu obecności i tylko dla zaufanych stron, z nagłówkiem dostępu do sieci prywatnej (Chrome
    pyta o zgodę, zanim strona z internetu połączy się z 127.0.0.1). Inne adresy i strony nie dostają nagłówków CORS."""

    METODY = "GET"
    NAGLOWKI = "X-OpenKamil"

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].rstrip("/") != OBECNOSC:
            return await self.app(scope, receive, send)
        h = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        origin = h.get("origin")
        if not zaufana_strona(origin):
            return await self.app(scope, receive, send)
        zgoda = [(b"access-control-allow-origin", origin.encode("latin-1")), (b"vary", b"Origin")]
        if scope["method"] == "OPTIONS" and "access-control-request-method" in h:
            naglowki = [
                *zgoda,
                (b"access-control-allow-methods", self.METODY.encode()),
                (b"access-control-allow-headers", self.NAGLOWKI.encode()),
                (b"access-control-max-age", b"600"),
            ]
            if "access-control-request-private-network" in h:
                naglowki.append((b"access-control-allow-private-network", b"true"))
            await send({"type": "http.response.start", "status": 204, "headers": naglowki})
            return await send({"type": "http.response.body", "body": b""})

        async def wyslij(wiadomosc):
            if wiadomosc["type"] == "http.response.start":
                wiadomosc = {**wiadomosc, "headers": [*wiadomosc.get("headers", []), *zgoda]}
            await send(wiadomosc)

        return await self.app(scope, receive, wyslij)


def tylko_lokalnie(request: Request) -> None:
    sekret = ustawienia().brama_sekret
    if sekret is not None:
        # Kontener osoby na naszym serwerze: żądania przychodzą tylko przez bramkę (sieć wewnętrzna Dockera), która
        # sprawdziła sesję gościa i pochodzenie żądania. Bez poprawnego sekretu bramki nic nie przechodzi.
        if not hmac.compare_digest(
            request.headers.get(NAGLOWEK_BRAMY, "").encode(), sekret.get_secret_value().encode()
        ):
            raise HTTPException(403, "Żądanie spoza bramki odrzucone.")
        if request.method not in ("GET", "HEAD") and NAGLOWEK not in request.headers:
            raise HTTPException(403, f"Brak nagłówka {NAGLOWEK}.")
        return
    klient = request.client.host if request.client else None
    if klient not in ("127.0.0.1", "::1"):
        raise HTTPException(403, tu("Ten ekran działa tylko z komputera, na którym działa Kamil."))
    if _host(request.headers.get("host", "")) not in LOKALNE:
        raise HTTPException(403, "Otwórz Kamila przez adres localhost.")
    origin = request.headers.get("origin")
    if origin is not None and (urlsplit(origin).hostname or "").lower() not in LOKALNE:
        # Także strona OpenKamil: sterowanie Kamilem (zlecenia, szkice, konta AI, komunikatory) tylko z okna aplikacji.
        raise HTTPException(403, tu("Ta funkcja działa tylko w aplikacji OpenKamil na tym komputerze."))
    if request.method not in ("GET", "HEAD") and NAGLOWEK not in request.headers:
        raise HTTPException(403, f"Brak nagłówka {NAGLOWEK}.")


def obecnosc_lokalnie(request: Request) -> None:
    """Jedyny adres dla strony OpenKamil: ten sam warunek co `tylko_lokalnie`, ale Origin może być też zaufaną stroną."""
    if ustawienia().brama_sekret is not None:
        return tylko_lokalnie(request)
    klient = request.client.host if request.client else None
    if klient not in ("127.0.0.1", "::1") or _host(request.headers.get("host", "")) not in LOKALNE:
        raise HTTPException(403, tu("Ten adres działa tylko na komputerze, na którym działa Kamil."))
    origin = request.headers.get("origin")
    if origin is not None and not ((urlsplit(origin).hostname or "").lower() in LOKALNE or zaufana_strona(origin)):
        raise HTTPException(403, "Żądanie z obcej strony odrzucone.")


class Obecnosc(BaseModel):
    dziala: bool


obecnosc = APIRouter(prefix="/ai", tags=["konto AI"], dependencies=[Depends(obecnosc_lokalnie)])


@obecnosc.get("/obecnosc", response_model=Obecnosc)
def czy_dziala() -> Obecnosc:
    """Strona pobierania sprawdza, czy Kamil już działa na tym komputerze. Bez danych: tylko „tak”."""
    return Obecnosc(dziala=True)


_POSREDNIKI = ("x-forwarded-for", "x-forwarded-host", "forwarded", "cf-connecting-ip", "x-real-ip")


def bez_posrednika(request: Request) -> None:
    """Konto z tego komputera tylko z tego komputera: żądanie przez tunel lub bramkę (nagłówki pośrednika) odrzucamy.
    Inaczej każdy, kto zna adres tunelu, mógłby użyć cudzej, już zalogowanej subskrypcji."""
    if any(h in request.headers for h in _POSREDNIKI):
        raise HTTPException(
            403, tu("Konta z tego komputera można używać tylko, otwierając Kamila bezpośrednio na tym komputerze.")
        )


def usluga() -> LogowanieAi:
    return domyslna_usluga()


class OknoLimitu(BaseModel):
    nazwa: str  # "5h", "tydzien", "miesiac" albo inne okno dostawcy
    procent: int  # zużyte, 0-100
    reset: int | None = None  # kiedy okno się odnowi (sekundy unix)


class LimitKonta(BaseModel):
    okna: list[OknoLimitu]
    plan: str | None = None
    odczytano: int


class LimitAi(BaseModel):
    dostawca: str
    konto: str
    limit: LimitKonta | None = None


class KontoAi(BaseModel):
    dostawca: str
    nazwa: str
    konto: str
    etykieta: str | None
    dostepny: bool
    powod: str | None
    zalogowany: bool
    tozsamosc: str | None
    metoda: str | None
    wygasa: str | None
    wygaslo: bool = Field(False, description="konto jest, ale logowanie wygasło: przycisk „Połącz ponownie”")
    logowanie_w_toku: bool
    aplikacja_odebrala: bool = Field(
        False, description="metoda „aplikacja”: aplikacja OpenKamil na komputerze odebrała bilet i otworzyła logowanie"
    )
    wymaga_kodu: bool
    kod_awaryjny: bool
    z_komputera: bool  # konto korzysta z logowania człowieka na tym komputerze (np. własny Claude Code)
    # Aplikacja na komputer: program dostawcy jeszcze niepobrany ("potrzebna"), pobiera się ("trwa") albo się nie udało.
    instalacja: str | None = None
    pobrano: int | None = Field(None, description="gdy program się pobiera: ile bajtów już jest")
    rozmiar: int | None = Field(None, description="rozmiar całości w bajtach; None: dostawca go nie podał")
    # Ostatnio znane zużycie limitów subskrypcji (bez pytania dostawcy). Odświeża GET /ai/limity.
    limit: LimitKonta | None = None
    wskazowka: str | None = Field(None, description="konto jest, ale teraz nie może pracować: co się stało i co zrobić")


class ProgramLokalny(BaseModel):
    """Ollama albo LM Studio na tym komputerze: model bez konta, limitu i internetu."""

    serwer: str
    nazwa: str
    modele: int = Field(description="ile modeli nadaje się do pracy Kamila")
    polaczony: bool
    powod: str | None = Field(description="dlaczego nie można na nim teraz pracować i co zrobić")


class ProgramWSieci(BaseModel):
    """Ollama albo LM Studio na innym komputerze w sieci właściciela (tylko jego własny serwer)."""

    serwer: str
    nazwa: str
    adres: str


class AdresModelu(BaseModel):
    adres: str = Field(min_length=1, max_length=300)


class KontoKomputera(BaseModel):
    dostawca: str
    nazwa: str
    tozsamosc: str | None
    metoda: str | None


class StartLogowania(BaseModel):
    dostawca: str
    konto: str
    adres: str
    kod_urzadzenia: str | None
    wymaga_kodu: bool
    kod_awaryjny: bool
    limit_s: int
    przegladarka: Literal["lokalna", "zdalna"]  # położenie przeglądarki człowieka, którego użyto
    wklej: (
        Literal["kod", "adres"] | None
    )  # co człowiek wkleja do Kamila (None: nic, np. kod urządzenia wpisuje na stronie OpenAI)
    # ChatGPT zdalnie: „adres” (bez ustawień konta) albo „kod” (kod urządzenia). ChatGPT i Gemini zdalnie: „aplikacja”.
    metoda: Literal["adres", "kod", "aplikacja"] | None
    # Metoda „aplikacja”: jednorazowy bilet do openkamil://polacz (tylko dla strony, która zaczęła logowanie).
    bilet: str | None = None


class BiletPrzekaznika(BaseModel):
    dostawca: str
    nazwa: str
    adres: str  # adres logowania u dostawcy (aplikacja otwiera go w przeglądarce człowieka)
    host: str  # adres zwrotny na komputerze człowieka: host, port i ścieżka, na których aplikacja czeka na powrót
    port: int
    sciezka: str
    limit_s: int


Usluga = Annotated[LogowanieAi, Depends(usluga)]
# Konto osoby u dostawcy: bez parametru działa konto domyślne osoby. Małe litery, cyfry, „-” i „_”.
Konto = Annotated[str | None, Query(max_length=40, description="identyfikator konta; domyślnie konto domyślne osoby")]

log = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["konto AI"], dependencies=[Depends(tylko_lokalnie)])


def _wywolaj(f, *a, **kw):
    try:
        return f(*a, **kw)
    except BladAi as e:
        raise HTTPException(e.status, e.komunikat) from None


class WpisHistorii(BaseModel):
    kto: Literal["ty", "kamil"]
    tekst: str  # dowolnie długi: `dlugie.historia` skraca wpisy, zamiast odrzucać całą rozmowę
    id: int | None = None  # numer wiadomości w rozmowie: skasowanej Kamil nie dostaje


class NoweZlecenie(BaseModel):
    tekst: str = Field(min_length=1, max_length=dlugie.MAX_WIADOMOSC)
    historia: list[WpisHistorii] = Field(default_factory=list)
    # Wybór z okna aplikacji. Bez dostawcy: wybór zapisany na komputerze. Model i wysiłek sprawdzamy z katalogu konta.
    dostawca: Dostawca | None = None
    konto: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9_-]+$")
    model: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9._:/@-]+$")
    wysilek: str | None = Field(default=None, max_length=20, pattern=r"^[a-z]+$")
    # Zlecenie w oknie aplikacji: Kamil widzi pliki dołączone do niego wcześniej (POST /ai/zlecenia/{id}/pliki).
    zlecenie: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    # Wiadomość „Kamil pracuje…” w tej rozmowie: tu Kamil sam zapisuje wynik (rozmowy_aplikacji.wpisz_wynik), więc
    # odpowiedź nie ginie po zamknięciu okna i widać ją od razu na telefonie. `uwagi`: dopisek pod odpowiedzią.
    odpowiedz: int | None = Field(default=None, ge=0)
    uwagi: str = Field(default="", max_length=8000)
    # Numer tej wiadomości w rozmowie i to, co w niej wpisała osoba, gdy resztę ułożył program (slowa_rozmow.py).
    wiadomosc: int | None = Field(default=None, ge=0)
    wlasne: str | None = Field(default=None, max_length=dlugie.MAX_WIADOMOSC)
    # Prośba czekała na konto AI i rusza sama po jego połączeniu: od kiedy czekała (WynikZlecenia.czeka_na_konto).
    od: float | None = Field(default=None, ge=0)


class PoziomWysilku(BaseModel):
    id: str  # tak, jak nazywa go CLI (np. "high", "ultra")
    opis: str | None


class ModelAi(BaseModel):
    slug: str | None  # "plan" (opisy.MODEL_PLANU): model, który CLI wybiera samo
    nazwa: str = Field(description="prawdziwa nazwa z wersją, od dostawcy")
    opis: str | None
    domyslny_wysilek: str | None
    wysilki: list[PoziomWysilku]
    poziom: str | None = Field(None, description="mocny, zrownowazony, oszczedny, starszy, plan; None: nie wiadomo")
    zalecany: bool = Field(False, description="domyślny: na nim Kamil pracuje, gdy człowiek nic nie wybrał")
    zapisany: bool = Field(False, description="skrót albo „plan” z dawnego wyboru: poza listą, chyba że jest wybrany")


class ModeleKonta(BaseModel):
    dostawca: str
    konto: str
    modele: list[ModelAi]  # w kolejności z katalogu dostawcy; jeden ma `zalecany`. Pusta: model z planu


class PrzyciskSzkicu(BaseModel):
    klucz: str
    nazwa: str


class SzkicApi(BaseModel):
    """Szkic do zgody w aplikacji: ta sama treść co karta w Slacku."""

    id: int
    tytul: str
    co: str
    komu: str | None
    gdzie: str | None = None
    podglad: str
    plik: str | None
    stan: str
    stan_opis: str
    skad: Literal["slack", "teams", "telegram", "discord", "aplikacja"]
    utworzono: str
    wynik: str | None
    wybory: list[PrzyciskSzkicu] = Field([], description="przyciski zamiast „Zatwierdź”; ostatni jest najwęższy")
    odmowa: str = Field("", description="napis zamiast „Odrzuć” na karcie z wyborem")
    wycofana: bool = Field(False, description="odrzucona bez kliknięcia: karta została wycofana")
    jezyk: Literal["pl", "en"] = Field(
        "pl", description="język całej karty: okna, a gdy karty w nim nie ma, jej własny"
    )
    pogrub: bool = Field(False, description="`**tekst**` w podglądzie dojdzie do ludzi jako pogrubienie")
    brak: str | None = Field(None, description="czekająca karta: czego teraz brakuje, żeby to wyszło, i co kliknąć")
    w_komunikatorze: bool = Field(
        False, description="czekająca karta dotarła do podłączonego komunikatora, więc ekran główny o niej nie mówi"
    )


class PlikNaDysku(BaseModel):
    """Prawdziwy plik zlecenia na tym komputerze: zrobiony przez Kamila albo dołączony w aplikacji."""

    klucz: str = Field(
        description="ścieżka względem katalogu danych; po niej aplikacja pobiera plik i pokazuje go w folderze"
    )
    nazwa: str
    rozmiar: int
    zmieniono: float = Field(description="czas zmiany pliku (sekundy unix)")
    od: Literal["kamil", "ty"]
    zlecenie: str | None = Field(None, description="zlecenie z aplikacji, do którego dołączono plik")
    zachowany: bool = Field(False, description="„Zachowaj”: plik nie znika sam")
    zniknie: float | None = Field(
        None,
        description="ekran „Pliki”: kiedy plik zniknie sam (sekundy unix); None, gdy nie zniknie albo nie sprawdzano",
    )
    folder: str = Field("", description="ekran „Pliki”: folder, do którego go odłożono; pusty, gdy do żadnego")


class ZapamietaneApi(BaseModel):
    id: int
    tekst: str
    zakres: Literal["osoba", "zespol"]


class LogowanieUslugi(BaseModel):
    id: str
    nazwa: str


class PolaczUsluge(BaseModel):
    usluga: str = Field(max_length=80)


class AdresLogowaniaUslugi(BaseModel):
    adres: str


class WznowienieProsby(BaseModel):
    polecenie: str | None = Field(description="zlecenie, które wznawia pracę; None, gdy wzięło je już inne okno")


class ProsbaApi(BaseModel):
    """Kamil prosi o pomoc na stronie (logowanie, kod…): kafelek „Przejmij przeglądarkę” pod odpowiedzią."""

    id: str
    tytul: str
    opis: str
    stan: str
    adres: str | None = Field(None, description="względny link podglądu na żywo, póki prośba czeka")
    polecenie: str | None = Field(None, description="po „Gotowe”: zlecenie, które wznawia pracę w tym wątku")
    blad: str | None = Field(None, description="po „Gotowe”: co się nie udało i co zrobić (np. logowanie do poczty)")
    rodzaj: Literal["przegladarka", "mozliwosc"] = Field(
        "przegladarka", description="mozliwosc: Kamil prosi o włączenie możliwości; bez przycisku „Przejmij”"
    )
    barwa: str | None = Field(None, description="kolor przeglądarki Kamila (#rrggbb), gdy jest ich kilka")
    logowanie: bool = Field(False, description="Kamil prosi o samo zalogowanie na stronie (nie o płatność ani zagadkę)")
    usluga: str = Field(
        "", description="co podłączyć (polaczenia.py); wtedy kafelek ma „Połącz…”, a zadanie rusza samo"
    )
    nazwa: str = Field("", description="nazwa własna usługi („Notion”); pusta dla poczty, bazy i folderów")
    ekran: str = Field("", description="ekran ustawień, na którym się ją podłącza")
    logowania: list[LogowanieUslugi] = Field(default_factory=list, description="gdzie wystarczy się zalogować")


class KoniecProsby(BaseModel):
    stan: Literal["zrobione", "anulowane"]


class CzynnoscApi(BaseModel):
    """Co Kamil robi, wzięte z użytego narzędzia (czynnosci.py). Aplikacja wybiera język."""

    pl: str
    en: str
    szczegol: str = ""


class Przebieg(BaseModel):
    """Zapis pracy nad zleceniem z okna aplikacji: kroki (narzędzie postep), czas i model."""

    kroki: list[str] = Field(default_factory=list)
    czynnosci: list[CzynnoscApi] = Field(default_factory=list, description="co robił, z użytych narzędzi")
    sekundy: float = 0
    model: str | None = Field(None, description="nazwa modelu; None: model z planu, którego program nie nazwał")
    wysilek: str | None = None


class PostepZlecenia(BaseModel):
    pracuje: bool
    kroki: list[str]
    sekundy: float
    teraz: CzynnoscApi | None = Field(None, description="co robi w tej chwili, z ostatniego użytego narzędzia")
    zadania: list[int] = Field(
        default_factory=list, description="jak w WynikZlecenia; „Zatrzymaj” działa już w trakcie"
    )
    formularze: list[str] = Field(
        default_factory=list, description="formularze tej pracy, które już czekają na człowieka (formularze_api.py)"
    )


class WynikZatrzymania(BaseModel):
    ok: bool
    tekst: str


class WynikZlecenia(BaseModel):
    tekst: str
    dostawca: str | None
    ok: bool
    polacz_ponownie: str | None = Field(None, description="konto bez ważnego logowania: przycisk „Połącz ponownie”")
    czeka_na_konto: float | None = Field(
        None,
        description="zabrakło połączonego konta AI: od kiedy prośba czeka (sekundy epoki); rusza sama po połączeniu",
    )
    polacz_poczte: bool = Field(
        False, description="Kamil napisał, że potrzebuje skrzynki, a jej nie ma: przycisk „Połącz Gmail / Outlook”"
    )
    poczta_przegladarka: bool = Field(
        False, description="przyciski „Zaloguj się do Gmaila / Outlooka” w przeglądarce Kamila zamiast kreatora"
    )
    szkice: list[SzkicApi] = Field(
        default_factory=list, description="karty Zatwierdź / Odrzuć / Popraw pod odpowiedzią"
    )
    pliki: list[PlikNaDysku] = Field(
        default_factory=list, description="gotowe pliki Kamila: kafelek „Pobierz” / „Pokaż w folderze” pod odpowiedzią"
    )
    pamiec: list[ZapamietaneApi] = Field(
        default_factory=list,
        description="co Kamil zapamiętał w tym zleceniu: pod odpowiedzią „Cofnij”, „Tylko dla mnie”",
    )
    prosby: list[ProsbaApi] = Field(default_factory=list, description="kafelki „Przejmij przeglądarkę” pod odpowiedzią")
    formularze: list[str] = Field(
        default_factory=list, description="formularze pod odpowiedzią, które czekają na człowieka (formularze_api.py)"
    )
    zadania: list[int] = Field(
        default_factory=list, description="zgody na całe zadanie z tego zlecenia: „Zmień” i „Zatrzymaj” pod odpowiedzią"
    )
    przebieg: Przebieg | None = Field(None, description="co Kamil robił: kroki, czas, model (zwijane pod odpowiedzią)")
    zatrzymane: bool = Field(False, description="zlecenie zatrzymano przyciskiem „Zatrzymaj” w oknie aplikacji")
    wraca: bool = Field(
        False, description="praca stanęła i ruszy sama: wynik przyjdzie do rozmowy, okno dalej pokazuje „pracuje”"
    )


class ZadanieApi(BaseModel):
    """Zadanie, które Kamil robi sam, bez pytania o każdą rzecz (zakres.py)."""

    id: int
    aktualne: int = Field(description="numer zgody, która obowiązuje teraz (po „Zmień” jest nowa)")
    opis: str
    dziala: bool
    zrobione: int = Field(0, description="ile rzeczy Kamil już zrobił w tym zadaniu")


class ZmianaZadania(BaseModel):
    uwaga: str = Field(min_length=1, max_length=2000)


class WynikZadania(BaseModel):
    ok: bool
    tekst: str = Field("", description="zdanie dla człowieka")
    polecenie: str | None = Field(None, description="po „Zmień”: zlecenie, które idzie dalej w tej rozmowie")


def _pamiec_api(ids) -> list[ZapamietaneApi]:
    from openkamil import pamiec
    from openkamil.ludzki_tekst import ludzki

    if not ids:
        return []
    g = pamiec.Gdzie(prywatna=True)
    return [
        ZapamietaneApi(id=f.id, tekst=ludzki(g.osoba, f.tekst), zakres="osoba" if f.zakres == "osoba" else "zespol")
        for f in pamiec.fakty_o_numerach(g, ids)
    ]


# Przycisk „Połącz Gmail / Outlook” pod odpowiedzią. O tym, że skrzynka jest potrzebna, mówi odpowiedź Kamila, a nie samo
# słowo „mail” w prośbie: ktoś mógł chcieć tylko treść do wklejenia.
_POCZTA = re.compile(r"\b(?:poczt|poczc|skrzyn|e-?mail|gmail|outlook|mailbox|inbox)", re.I)
_PODLACZ = re.compile(
    r"\b(?:podłącz|połącz)(?!on|en)|\bzaloguj|\bconnect (?:your|an?|the|gmail|outlook)\b|\b(?:sign|log) in\b", re.I
)
_NIEPODLACZONA = re.compile(
    r"(?:\bnie|n[’']t\b|\bnot?\b|\bbez\b|\bwithout\b).*?(?:podłączon|połączon|zalogowan|dostęp|connected|access|signed in)",
    re.I,
)
_SZKIC = re.compile(r"\b(?:szkic|draft)", re.I)
_ZDANIE = re.compile(r"(?<=[.!?…])\s+|\n+")


def _polacz_poczte(prosba: str, odpowiedz: str) -> bool:
    from openkamil import wlasne_slowa
    from openkamil.poczta import konta, w_przegladarce

    if konta.lista() or w_przegladarce.zalogowane():
        return False
    zdania = [z for z in _ZDANIE.split(odpowiedz) if _POCZTA.search(z)]
    if any(map(_PODLACZ.search, zdania)):
        return True
    # Sama uwaga „skrzynka nie jest podłączona” to jeszcze nie potrzeba, gdy człowiek chciał szkic albo „nie wysyłaj”.
    tylko_tresc = bool(_SZKIC.search(prosba)) or wlasne_slowa.zakazuje(prosba)
    return not tylko_tresc and any(map(_NIEPODLACZONA.search, zdania))


def _brak_karty(sz) -> str | None:
    from openkamil import narzedzia
    from openkamil.jezyk_okna import wersja

    brak = narzedzia.czego_brakuje_karcie(sz)
    return wersja(brak.dla_czlowieka(), sz.en) if brak is not None else None


def _szkic_api(sz) -> SzkicApi:
    from openkamil import karty_w_komunikatorze, szkice, zastapione, zgoda
    from openkamil.jezyk_okna import OKNO_PO_ANGIELSKU
    from openkamil.kanaly import slowa_kart

    zapisana, sz = sz, szkice.w_jezyku(sz, OKNO_PO_ANGIELSKU.get())
    j, o = slowa_kart.w_jezyku(sz), slowa_kart.opis(sz)
    if sz is not zapisana:  # seria trzyma „komu” i „gdzie” przy pozycjach, w języku, w którym powstała
        o = replace(o, komu=zapisana.druga.get("komu") or o.komu, gdzie=zapisana.druga.get("dokad") or o.gdzie)
    stan = szkice.CZEKA if zastapione.powstaje(sz) else sz.stan  # może jeszcze wrócić, więc karta zostaje, jak jest
    return SzkicApi(
        id=sz.id,
        jezyk="en" if sz.en else "pl",
        tytul=o.co,
        co=o.co,
        komu=o.komu,
        gdzie=o.gdzie,
        podglad=sz.podglad,
        plik=sz.plik,
        stan=stan,
        stan_opis=j(zgoda.stan_karty(sz) if stan == sz.stan else zgoda.stan_po_ludzku(stan)),
        skad=sz.kanal if sz.kanal in ("slack", "teams", "telegram", "discord") else "aplikacja",
        utworzono=sz.utworzono.isoformat(),
        wynik=slowa_kart.wynik(sz) if sz.wynik else sz.wynik,
        wybory=[PrzyciskSzkicu(klucz=k, nazwa=n) for k, n in sz.wybory],
        odmowa=sz.odmowa,
        wycofana=bool(sz.wycofana) and not sz.odmowa_slowem,
        pogrub=slowa_kart.pogrubia(sz),
        brak=_brak_karty(sz) if stan == szkice.CZEKA else None,
        w_komunikatorze=karty_w_komunikatorze.stoi_w_komunikatorze(sz),
    )


def _szkice_api(ids) -> list[SzkicApi]:
    from openkamil import szkice

    return [_szkic_api(sz) for i in ids if (sz := szkice.szkic(i)) is not None]


class _PracaOkna:
    """Zlecenie z okna aplikacji albo telefonu w toku: „Zatrzymaj”, dopiski w wątku i kroki pracy, które oba czytają."""

    def __init__(self, sterowanie=None, zid: str | None = None):
        from openkamil.sterowanie import Sterowanie

        self.zid, self.od = zid, datetime.now(UTC)
        self.odpowiedz: int | None = None  # wiadomość „Kamil pracuje…”, w której miejsce wejdzie wynik
        self.sterowanie = sterowanie if sterowanie is not None else Sterowanie()
        self.sterowanie.napisano = self.od.timestamp()
        self.kroki: list[str] = []
        self.czynnosci: deque[Czynnosc] = deque(maxlen=30)
        self.sterowanie.przy_czynnosci.append(self.czynnosc)
        if zid:
            self.sterowanie.odpisz_pod = self.odpisz_pod
        self.start = time.monotonic()

    def odpisz_pod(self, tekst: str, pliki: tuple = ()) -> str | None:
        """Jak w wątku komunikatora: odpowiedź w trakcie pracy z plikami. None: doszło; tekst: czemu pliki nie."""
        from openkamil import formularze_okna, rozmowy_aplikacji

        jest, z_plikami = rozmowy_aplikacji.odpowiedz_w_trakcie(self.zid, formularze_okna._numer(), tekst, pliki)
        if not jest:
            self.postep(tekst)  # rozmowy nie ma jeszcze na komputerze: zdanie nie może przepaść
        return None if not pliki or (jest and z_plikami) else tu("nie da się tu jeszcze pokazać tego pliku")

    def postep(self, tekst: str) -> None:
        from openkamil.rozmowa.postep import PLAN, dopisz_linie

        t = str(tekst).strip()[:500]
        if t and [x for x in self.kroki if x.startswith(PLAN) == t.startswith(PLAN)][-1:] != [t]:
            self.kroki = dopisz_linie(self.kroki, t)
            self._na_zywo(t)

    def czynnosc(self, c: Czynnosc) -> None:
        if not self.czynnosci or self.czynnosci[-1] != c:
            self.czynnosci.append(c)
            self._na_zywo()

    def _na_zywo(self, nowe: str = "") -> None:
        """To samo, o co okno i telefon pytają co kilka sekund, a telefon z otwartą rozmową dostaje od razu."""
        from openkamil.zmiany_rozmow import Pisze, zmiany

        if self.zid and _PRACE_OKNA.get(self.zid) is self:
            teraz = self.czynnosci[-1].zapis() if self.czynnosci else None
            zmiany.pisze(Pisze(self.zid, self.odpowiedz, nowe or (self.kroki[-1] if self.kroki else ""), teraz))

    @property
    def teraz(self) -> CzynnoscApi | None:
        return CzynnoscApi(**self.czynnosci[-1].zapis()) if self.czynnosci else None

    @property
    def sekundy(self) -> float:
        return round(time.monotonic() - self.start, 1)

    @property
    def zadania(self) -> list[int]:
        """Przyciski pod odpowiedzią to dodatek: gdy baza ich teraz nie odda, gotowa odpowiedź i tak dochodzi."""
        from sqlalchemy.exc import DBAPIError

        from openkamil import zakres

        try:
            return zakres.w_rozmowie(self.zid, self.od)
        except DBAPIError:
            log.warning("zgody na całe zadanie niedostępne (zajęta baza albo brak migracji?)")
            return []


# Rozmowa z aplikacji (okno albo telefon) -> praca w toku. Jedna naraz na rozmowę: kolejkę trzyma okno albo telefon.
_PRACE_OKNA: dict[str, _PracaOkna] = {}


# Rozmowa z okna -> ostatnia odpowiedź, jej pliki i czynności. Z tym porównujemy następny krok (krok_a_wynik.py).
_ODDANE_W_OKNIE: dict[str, tuple[str, tuple, tuple[str, ...]]] = {}
MAX_ODDANYCH = 50


def _zapamietaj_oddane(zid: str, tekst: str, pliki: tuple, czynnosci: tuple[str, ...]) -> None:
    _ODDANE_W_OKNIE.pop(zid, None)
    _ODDANE_W_OKNIE[zid] = (tekst, pliki, czynnosci)
    for stara in list(_ODDANE_W_OKNIE)[:-MAX_ODDANYCH]:
        _ODDANE_W_OKNIE.pop(stara, None)


@contextmanager
def praca_w_rozmowie(zid: str | None, sterowanie=None):
    """Praca w tej rozmowie: póki trwa, okno i telefon widzą jej kroki, mogą ją zatrzymać i coś dopisać."""
    praca = zacznij_prace(zid, sterowanie)
    try:
        yield praca
    finally:
        koniec_pracy(zid, praca)


def zacznij_prace(zid: str | None, sterowanie=None) -> _PracaOkna:
    praca = _PracaOkna(sterowanie, zid)
    if zid:
        _PRACE_OKNA[zid] = praca
        praca.sterowanie.slad = f"aplikacja|{zid}"
    return praca


def koniec_pracy(zid: str | None, praca: _PracaOkna) -> None:
    praca.sterowanie.zamknij()
    if zid and _PRACE_OKNA.get(zid) is praca:
        del _PRACE_OKNA[zid]
        from openkamil.zmiany_rozmow import zmiany

        zmiany.koniec_pisania(zid)


def praca_okna(zid: str) -> _PracaOkna | None:
    """Praca, która w tej rozmowie właśnie trwa."""
    return _PRACE_OKNA.get(zid)


def rozmowy_w_toku() -> list[str]:
    """Rozmowy, w których Kamil teraz pracuje albo do których wróci sam (zlecone w oknie albo na telefonie)."""
    from openkamil.zlecenia_okna import rozmowy_w_kolejce

    return sorted({*_PRACE_OKNA, *rozmowy_w_kolejce()})


@router.post("/zlecenie", response_model=WynikZlecenia)
async def zlecenie(z: NoweZlecenie, u: Usluga):
    """Zlecenie z okna aplikacji OpenKamil: Kamil robi je na połączonym koncie AI i oddaje wynik. Bez modelu
    Kamil pracuje na domyślnym modelu konta (nie na najmocniejszym z planu)."""
    from openkamil import formularze_okna, pliki_zlecen, slowa_rozmow, zlecenia_okna
    from openkamil.rozmowa.spoznienie import po_przerwie
    from openkamil.telefon import wczytaj_wybor
    from openkamil.usuniete_wiadomosci import bez_usunietych, skasowane
    from openkamil.wykonawca import wykonaj_tekst

    skreslone = await run_in_threadpool(skasowane, z.zlecenie)
    z = z.model_copy(update={"historia": bez_usunietych(skreslone, ((w.id, w) for w in z.historia))})
    # Okno nie podało konta (np. jeszcze się wczytuje): wybór zapisany na komputerze, a nie pierwsze konto z brzegu.
    if z.dostawca is None and (w := wczytaj_wybor(ustawienia().katalog_danych)):
        z = z.model_copy(update=w)
    historia = dlugie.historia((w.kto, w.tekst) for w in z.historia)
    nota = po_przerwie(z.od) if z.od else ""
    katalog = ustawienia().katalog_danych / "praca"
    skad = tu("okno aplikacji OpenKamil")
    wczesniej = [(w.id, w.tekst) for w in reversed(z.historia) if w.kto != "kamil"][: slowa_rozmow.Z_HISTORII]
    slowa = (
        await run_in_threadpool(slowa_rozmow.przyjmij, z.zlecenie, z.wiadomosc, z.tekst, z.wlasne),
        *await run_in_threadpool(slowa_rozmow.z_historii, z.zlecenie, wczesniej),
    )
    polecenie, wznowienie = z.tekst, None
    if slowa[0] and (f := await run_in_threadpool(formularze_okna.odpowiedz_zdaniem, z.zlecenie, z.tekst)):
        polecenie, slowa, wznowienie = formularze_okna.po_zdaniu(f, z.tekst, slowa)
    zalaczniki = pliki_zlecen.wejscie(z.zlecenie, z.tekst, bool(z.historia))
    wybor = z.model_dump(include={"dostawca", "konto", "model", "wysilek"})
    with (
        praca_w_rozmowie(z.zlecenie) as praca,
        zlecenia_okna.kopia(
            z.zlecenie,
            z.odpowiedz,
            praca.sterowanie,
            tekst=polecenie,
            historia=historia,
            slowa=slowa,
            zalaczniki=zalaczniki,
            skad=skad,
            wybor=wybor,
            nota=nota,
            uwagi=z.uwagi,
            wznowienie=wznowienie,
        ) as kopia,
    ):
        praca.odpowiedz = z.odpowiedz
        praca.sterowanie.poprzednia = samo_tak.z_rozmowy((w.kto, w.tekst) for w in z.historia)
        w = await run_in_threadpool(
            partial(
                wykonaj_tekst,
                dostawca=z.dostawca,
                konto_ai=z.konto,
                model=z.model,
                wysilek=z.wysilek,
                skad=skad,
                slowa=slowa,
                zadanie=polecenie,
                zalaczniki=zalaczniki,
                aplikacja=z.zlecenie or "",
                postep=praca.postep,
                sterowanie=praca.sterowanie,
                zlecenie=kopia.ciag,
                w_kolejce=lambda nr: praca.postep(tu(zlecenia_okna.CZEKA_NA_KONTO_AI, nr)),
                wznowienie=wznowienie,
            ),
            f"{polecenie}\n\n{nota}" if nota else polecenie,
            historia,
            None,
            u,
            katalog,
        )
        if await run_in_threadpool(kopia.przejmij, w, praca.sterowanie):
            return WynikZlecenia(tekst=tu(zlecenia_okna.WROCE), dostawca=w.dostawca, ok=True, wraca=True)
        praca.sterowanie.zamknij()  # późny dopisek dostaje „nie”, a okno wysyła go jako nowe zlecenie
        wynik = wynik_pracy(w, u, praca, z.tekst, z.model_dump(include={"konto", "model", "wysilek"}))
        if z.zlecenie:
            _zapamietaj_oddane(z.zlecenie, w.tekst, tuple(w.pliki), praca.sterowanie.zrobione())
        if z.zlecenie and z.odpowiedz is not None:
            # Jeszcze w trakcie pracy: rozmowa nigdy nie jest „w toku” bez wyniku i bez pracy.
            await run_in_threadpool(zapisz_wynik, z.zlecenie, z.odpowiedz, wynik, z.tekst, z.uwagi)
    return wynik


def zapisz_wynik(zid: str, odpowiedz: int, wynik: WynikZlecenia, zadanie: str, uwagi: str) -> None:
    from openkamil import rozmowy_aplikacji

    try:
        rozmowy_aplikacji.wpisz_wynik(zid, odpowiedz, wynik, zadanie, uwagi)
    except Exception:  # noqa: BLE001  (okno i tak dostaje wynik w odpowiedzi i zapisze go samo)
        log.exception("wynik zlecenia nie zapisał się w rozmowie")


def czeka_na_konto(w) -> float | None:
    """Zabrakło konta AI: od kiedy zlecenie czeka. Z tym znakiem okno samo wraca do niego po połączeniu konta."""
    return time.time() if w.przerwanie and w.przerwanie.powod in przerwanie.KONTO else None


def wynik_pracy(w, u: LogowanieAi, praca: _PracaOkna, zadanie: str, wybor: dict) -> WynikZlecenia:
    """Wynik pracy Kamila w kształcie dla aplikacji (ten sam w oknie i na telefonie)."""
    from openkamil import formularze_okna, historia_pracy, pliki_zlecen, prosby_okna, slowa_rozmow
    from openkamil.projekty import pokaz
    from openkamil.rozmowa.postep import po_skonczeniu

    # Ten sam wybór co w wykonawcy: bez modelu domyślny, potem sprawdzenie z katalogiem.
    konto, model, wysilek = wybor.get("konto"), wybor.get("model"), wybor.get("wysilek")
    kroki = po_skonczeniu(praca.kroki)
    if not kroki and (not w.ok or praca.sterowanie.czy_zatrzymane):
        kroki = praca.kroki  # przerwana bez żadnego zdania: widać, gdzie stanęła
    if not w.ok:
        historia_pracy.powod(praca.sterowanie.slad, w.przerwanie.dlaczego() if w.przerwanie else w.tekst)
    if w.dostawca and not model:
        model, zal = u.zalecane(w.dostawca, konto)
        wysilek = wysilek or zal
    slug, wysilek = u.ustawienia_pracy(w.dostawca, konto, model, wysilek) if w.dostawca else (None, None)
    przebieg = (
        None
        if not w.dostawca
        else Przebieg(
            kroki=kroki[-30:],
            czynnosci=[CzynnoscApi(**c.zapis()) for c in list(praca.czynnosci)],
            sekundy=praca.sekundy,
            model=opisy.nazwa_modelu(w.model) if w.model else u.nazwa_modelu(w.dostawca, konto, slug),
            wysilek=wysilek,
        )
    )
    polacz = w.ok and not w.prosby and _polacz_poczte(slowa_rozmow.z_rozmowy(praca.zid, zadanie), w.tekst)
    if praca.sterowanie.okno is not None and not praca.sterowanie.czy_zatrzymane:
        prosby_okna.po_pracy(praca.sterowanie.okno(), w.prosby, bool(polacz))
    return WynikZlecenia(
        przebieg=przebieg,
        zatrzymane=praca.sterowanie.czy_zatrzymane,
        tekst=pokaz.z_linkami(w.tekst, w.projekty),
        dostawca=w.dostawca,
        ok=w.ok,
        polacz_ponownie=w.polacz_ponownie,
        czeka_na_konto=czeka_na_konto(w),
        polacz_poczte=polacz,
        poczta_przegladarka=polacz and _przegladarka_kamila(),
        szkice=_szkice_api(w.szkice),
        pliki=[PlikNaDysku(**o) for p in w.pliki if (o := pliki_zlecen.opis(p))],
        pamiec=_pamiec_api(w.pamiec),
        prosby=_prosby_api(w.prosby, zadanie),
        formularze=formularze_okna.pod_wynikiem(getattr(w, "pytania", ()), praca.sterowanie),
        zadania=praca.zadania,
    )


class Dopisek(BaseModel):
    tekst: str = Field(min_length=1, max_length=dlugie.MAX_WIADOMOSC)
    wiadomosc: int | None = Field(default=None, ge=0, description="numer tej wiadomości w rozmowie")
    wlasne: str | None = Field(default=None, max_length=dlugie.MAX_WIADOMOSC, description="co wpisała sama osoba")


class DopisekPrzyjety(BaseModel):
    ok: bool = Field(description="False: Kamil już skończył to zlecenie, więc wiadomość trzeba wysłać jako nowe")


@router.post("/zlecenia/{zid}/dopisek", response_model=DopisekPrzyjety)
async def dopisek(zid: Annotated[str, Path(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")], d: Dopisek):
    """Wiadomość w wątku aplikacji, w którym Kamil pracuje: trafia do zlecenia w toku przy najbliższym kroku."""
    from openkamil import formularze_okna, slowa_rozmow, zlecenia_okna
    from openkamil.rozmowa import slowa_stop

    p = _PRACE_OKNA.get(zid)
    pauza = slowa_stop.pauza(d.tekst)
    stop = p is not None and (pauza or slowa_stop.cala_wiadomosc(d.tekst))
    if stop and not p.sterowanie.czy_zatrzymane:  # od razu, zanim cokolwiek trafi do bazy
        p.sterowanie.wstrzymane = pauza
        _zatrzymaj_w_tle(p, zid)
    zmiana = await run_in_threadpool(slowa_rozmow.zmiana, zid, d.wiadomosc, d.tekst, d.wlasne)
    if stop:  # przed formularzem: to nie odpowiedź
        return DopisekPrzyjety(ok=True)
    # Kliknięta podpowiedź nie jest odpowiedzią na formularz: te odpowiedzi czyta się jak słowa osoby.
    if zmiana.slowa and await run_in_threadpool(formularze_okna.do_trwajacej, zid, d.tekst):
        return DopisekPrzyjety(ok=True)
    p = _PRACE_OKNA.get(zid)
    if p is not None:
        return DopisekPrzyjety(ok=p.sterowanie.dopisz(zmiana))
    return DopisekPrzyjety(ok=await run_in_threadpool(zlecenia_okna.dopisz, zid, zmiana))


class OCoDalej(BaseModel):
    prosba: str = Field(max_length=8000)
    odpowiedz: str = Field(min_length=1, max_length=60_000)
    pliki: list[Annotated[str, Field(max_length=300)]] = Field(default_factory=list, max_length=50)
    dostawca: Dostawca | None = None
    konto: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9_-]+$")
    zlecenie: str | None = Field(default=None, max_length=64, description="rozmowa: jej ostatnie pliki i czynności")


class CoDalej(BaseModel):
    propozycje: list[str] = Field(
        description="Gotowe wiadomości do Kamila, najwyżej trzy; pusta lista: nic nie pokazuj"
    )


@router.post("/co-dalej", response_model=CoDalej)
def co_dalej(o: OCoDalej, u: Usluga):
    """Następne kroki pod gotową odpowiedzią. Człowiek klika, poprawia i sam wysyła."""
    from openkamil import co_dalej as cd
    from openkamil import krok_a_wynik, slowa_rozmow
    from openkamil.wykonawca import zapytaj_obok

    def model(system: str, tresc: str) -> str:
        return zapytaj_obok(u, o.dostawca, o.konto, system, tresc, cd.LIMIT_S)

    tekst, pliki, czynnosci = _ODDANE_W_OKNIE.get(o.zlecenie or "", ("", (), ()))
    if tekst.strip() == o.odpowiedz.strip():
        oddane = krok_a_wynik.z_pracy(pliki, czynnosci)
    else:  # po restarcie albo gdy w rozmowie jest już nowsza odpowiedź: same nazwy z okna
        oddane = krok_a_wynik.Oddane(tuple((n, "") for n in o.pliki))
    propozycje = cd.podpowiedz(model, o.prosba, o.odpowiedz, oddane)
    return CoDalej(propozycje=slowa_rozmow.zapisz_podpowiedzi(o.zlecenie, propozycje))


class PlikZlecenia(BaseModel):
    nazwa: str = Field(description="nazwa, pod którą Kamil widzi plik (bez znaków niedozwolonych w nazwie)")
    rozmiar: int
    klucz: str | None = Field(None, description="klucz pliku do podglądu i pobrania z rozmowy")


@router.post("/zlecenia/{zid}/pliki", response_model=PlikZlecenia)
async def dolacz_plik(
    request: Request,
    zid: Annotated[str, Path(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
    nazwa: Annotated[str, Query(min_length=1, max_length=200)],
):
    """Plik dołączony do zlecenia w oknie aplikacji: surowa treść w ciele żądania. Leży w katalogu wejścia zlecenia,
    który dostaje Kamil (ta sama droga co pliki z wątku w Slacku)."""
    from openkamil import pliki as pl
    from openkamil import pliki_zlecen

    dlugosc = request.headers.get("content-length")
    if dlugosc is not None and dlugosc.isdigit() and int(dlugosc) > pl.MAX_Z_ROZMOWY:
        raise HTTPException(413, pliki_zlecen.za_duzy(nazwa).komunikat)
    tresc = bytearray()
    async for kawalek in request.stream():
        tresc += kawalek
        if len(tresc) > pl.MAX_Z_ROZMOWY:
            raise HTTPException(413, pliki_zlecen.za_duzy(nazwa).komunikat)
    try:
        p = await run_in_threadpool(pliki_zlecen.zapisz, zid, nazwa, tresc)
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None
    return PlikZlecenia(nazwa=p.name, rozmiar=p.stat().st_size, klucz=pliki_zlecen.klucz(p))


def _logowania(usluga: str) -> list[LogowanieUslugi]:
    """Przyciski logowania na kafelku. Poczta tylko z przeglądarką Kamila: bez niej podłącza się ją w ustawieniach."""
    from openkamil import polaczenia
    from openkamil.poczta.w_przegladarce import USLUGI

    if usluga == polaczenia.POCZTA:
        pary = [(k, u.nazwa) for k, u in USLUGI.items()] if _przegladarka_kamila() else []
    else:
        pary = polaczenia.do_logowania(usluga)
    return [LogowanieUslugi(id=k, nazwa=n) for k, n in pary]


def _wznowienie(p) -> str:  # noqa: ANN001
    from openkamil import slowa_rozmow, uwaga

    slowa = slowa_rozmow.z_rozmowy(p.rozmowa, p.zadanie) if p.slowa is None else p.slowa
    return polecenia.zapamietaj(uwaga.polecenie_wznowienia(p), slowa)


def _prosba_api(id_: str) -> ProsbaApi | None:
    from openkamil import polaczenia, uwaga
    from openkamil.przegladarka import na_zywo
    from openkamil.przegladarka.narzedzia_przegladarki import LOGOWANIA

    uwaga.sprawdz_usluge(id_)
    stan = na_zywo.stan(id_)
    p = uwaga.prosba(id_)
    if p is None:
        return None
    blad = None
    if (
        stan != uwaga.CZEKA and p.z_przegladarki
    ):  # „Zaloguj się do Gmaila”: po „Gotowe” sprawdzamy, czy karta naprawdę jest w skrzynce
        from openkamil.pamiec import BladPamieci
        from openkamil.poczta import w_przegladarce

        try:
            w_przegladarce.po_prosbie(id_, stan)
        except BladPamieci as e:
            blad = str(e)
    return ProsbaApi(
        rodzaj="przegladarka" if p.z_przegladarki else "mozliwosc",
        blad=blad,
        id=p.id,
        tytul=p.tytul,
        opis=p.opis,
        stan=stan,
        adres=na_zywo.sciezka(p.id) if stan == uwaga.CZEKA else None,
        # Koniec widzą naraz wszystkie okna: do zadania wraca serwer (prosby_okna) albo jedno z nich (/wznow).
        polecenie=_wznowienie(p) if uwaga.dla_okna(p) and not p.usluga else None,
        barwa=p.barwa or None,
        logowanie=p.z_przegladarki and p.powod in LOGOWANIA,
        **(
            {
                "usluga": p.usluga,
                "nazwa": polaczenia.nazwa(p.usluga),
                "ekran": polaczenia.ekran(p.usluga) if polaczenia.ma_przycisk(p.usluga) else "",
                "logowania": _logowania(p.usluga) if stan == uwaga.CZEKA else [],
            }
            if p.usluga
            else {}
        ),
    )


def _prosby_api(ids, zadanie: str) -> list[ProsbaApi]:
    from openkamil import karty_po_restarcie, uwaga

    for i in ids:
        uwaga.ustaw_zadanie(i, uwaga.zadanie_z(zadanie))
        karty_po_restarcie.zapamietaj_okno(i)
    return [pa for i in ids if (pa := _prosba_api(i)) is not None]


@router.get("/prosby/{id_}", response_model=ProsbaApi)
def prosba_pomocy(id_: Annotated[str, Path(max_length=40)]):
    """Stan prośby o pomoc z okna aplikacji (kafelek sprawdza, czy człowiek skończył także w samym oknie)."""
    pa = _prosba_api(id_)
    if pa is None:
        raise HTTPException(404, "Tej prośby już nie ma (aplikacja została uruchomiona ponownie albo minęło 10 minut).")
    return pa


@router.post("/prosby/{id_}/koniec", response_model=ProsbaApi)
def koniec_prosby(id_: Annotated[str, Path(max_length=40)], k: KoniecProsby):
    """„Gotowe” albo „Anuluj” na kafelku w aplikacji: aplikacja działa u właściciela, więc rozstrzyga za zlecającego."""
    from openkamil import uwaga

    p = uwaga.prosba(id_)
    if p is None:
        raise HTTPException(404, "Tej prośby już nie ma (aplikacja została uruchomiona ponownie albo minęło 10 minut).")
    w = uwaga.rozstrzygnij(id_, k.stan, p.kto)
    pa = _prosba_api(id_)
    if not w.ok and (pa is None or pa.stan == uwaga.CZEKA):
        raise HTTPException(409, w.tekst)
    return pa


@router.post("/prosby/{id_}/polacz", response_model=AdresLogowaniaUslugi)
def polacz_z_prosby(id_: Annotated[str, Path(max_length=40)], w: PolaczUsluge, request: Request):
    """„Połącz…” na kafelku: adres logowania dostawcy, który okno otwiera w przeglądarce człowieka."""
    from openkamil import polaczenia, uwaga
    from openkamil.pamiec import BladPamieci

    p = uwaga.prosba(id_)
    if p is None:
        raise HTTPException(404, "Tej prośby już nie ma (aplikacja została uruchomiona ponownie albo minęło 10 minut).")
    if w.usluga not in [u for u, _ in polaczenia.do_logowania(p.usluga)]:
        raise HTTPException(409, "Tej usługi nie da się podłączyć tym przyciskiem.")
    try:
        return AdresLogowaniaUslugi(adres=polaczenia.zacznij_logowanie(w.usluga, request.url.port or 80))
    except BladPamieci as e:
        raise HTTPException(502, str(e)) from None


@router.post("/prosby/{id_}/wznow", response_model=WznowienieProsby)
def wznow_po_podlaczeniu(id_: Annotated[str, Path(max_length=40)]):
    """Usługa podłączona albo pomoc na stronie skończona: polecenie, którym okno samo wraca do zadania. Tylko dla
    pierwszego, kto zapyta."""
    from openkamil import uwaga

    p = uwaga.prosba(id_)
    if p is None:
        raise HTTPException(404, "Tej prośby już nie ma (aplikacja została uruchomiona ponownie albo minęło 10 minut).")
    return WznowienieProsby(polecenie=_wznowienie(p) if uwaga.odbierz_wznowienie(id_) else None)


class StanSlacka(BaseModel):
    polaczony: bool
    nazwa_zespolu: str | None
    link_rozmowy: str | None
    link_nowej_aplikacji: str
    czeka: bool = Field(False, description="otwarto „Dodaj do Slacka”, czekamy na „Zezwól” w Slacku")
    nie_dodano: Literal["anulowane", "zgoda_admina", "blad", "wygaslo"] | None = Field(
        None,
        description="czemu ostatnie „Dodaj do Slacka” się nie udało; None: czekamy, udało się albo nikt nie klikał",
    )
    sposob: Literal["przycisk", "tokeny"] | None = None
    problem: Literal["inny_komputer", "przekaznik"] | None = Field(
        None,
        description="czemu wiadomości mogą tu nie docierać mimo podłączonego Slacka: inny_komputer (Slack kieruje je "
        "do innego komputera), przekaznik (brak połączenia z przekaźnikiem od ponad minuty)",
    )


class AdresDodania(BaseModel):
    adres: str


class DodanieSlacka(BaseModel):
    # "osoba": kolega z zaproszenia dołącza do workspace'u, w którym Kamil już jest (tylko jego wiadomości).
    tryb: Literal["zespol", "osoba"] = "zespol"
    zespol: str | None = Field(default=None, pattern=r"^[TE][A-Z0-9]{1,20}$")


class TokenySlacka(BaseModel):
    token_bota: str = Field(min_length=10, max_length=300)
    token_aplikacji: str = Field(min_length=10, max_length=300)


def _tylko_u_siebie() -> None:
    if ustawienia().brama_sekret is not None:
        raise HTTPException(404, "Na serwerze OpenKamil Slack podłącza się przyciskiem „Dodaj do Slacka”.")


def _stan_slacka() -> dict:
    """Slack dodany przyciskiem (centrala) ma pierwszeństwo; bez niego stan ścieżki z tokenami."""
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer

    lokalny, c = menedzer().stan(), centrala().stan()
    if c["polaczony"]:
        return {**lokalny, **c, "sposob": "przycisk"}
    return {
        **lokalny,
        "czeka": c["czeka"],
        "nie_dodano": c["nie_dodano"],
        "sposob": "tokeny" if lokalny["polaczony"] else None,
    }


@router.get("/slack", response_model=StanSlacka, dependencies=[Depends(_tylko_u_siebie)])
def slack_stan():
    return _stan_slacka()


class UprawnieniaSlacka(BaseModel):
    brakuje: list[str] = Field(description="czego Slack nie dał Kamilowi do prowadzenia kanałów; puste: ma wszystko")


@router.get("/slack/uprawnienia", response_model=UprawnieniaSlacka, dependencies=[Depends(_tylko_u_siebie)])
def slack_uprawnienia():
    """Osobno od stanu Slacka: to pytanie idzie do Slacka, a stan okno sprawdza co chwilę."""
    from openkamil.kanaly.slack_zarzadzaj import brakuje

    client = _klient_slacka()
    return {"brakuje": brakuje(client) if client is not None else []}


@router.post("/slack/dodaj", response_model=AdresDodania, dependencies=[Depends(_tylko_u_siebie)])
def slack_dodaj(d: DodanieSlacka | None = None):
    """Adres „Dodaj do Slacka” (otwiera się w przeglądarce): jedna zgoda w Slacku i Kamil sam się podłącza."""
    from openkamil.kanaly.slack_centrala import centrala

    d = d or DodanieSlacka()
    return {"adres": centrala().dodaj(d.tryb, d.zespol)}


@router.delete("/slack", response_model=StanSlacka, dependencies=[Depends(_tylko_u_siebie)])
def slack_odlacz():
    """„Odłącz Slacka” w aplikacji: Kamil przestaje odpisywać z tego komputera. Aplikację z workspace'u usuwa się
    w Slacku (tam decyduje administrator)."""
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer

    centrala().odlacz()
    menedzer().odlacz()
    return _stan_slacka()


@router.post("/slack", response_model=StanSlacka, dependencies=[Depends(_tylko_u_siebie)])
async def slack_polacz(t: TokenySlacka):
    """Dwa tokeny z aplikacji Slacka (manifest Kamila): sprawdzamy w Slacku, zapisujemy i od razu uruchamiamy bota."""
    from openkamil.kanaly.slack_lokalny import menedzer
    from openkamil.podlaczenie import BladPolaczenia

    try:
        await run_in_threadpool(menedzer().polacz, t.token_bota, t.token_aplikacji)
    except BladPolaczenia as e:
        raise HTTPException(400, str(e)) from None
    return _stan_slacka()


class StanTeams(BaseModel):
    polaczony: bool
    czeka: bool = Field(False, description="otwarto „Dodaj do Teams”, czekamy na „Połącz KOD” w Teams")
    laczenie: Literal["trwa", "gotowe", "odmowa", "wygaslo"] | None = Field(
        None, description="co z łączeniem zaczętym tu ostatnio; stare połączenie nie robi z niego „gotowe”"
    )
    nazwa: str | None = Field(None, description="kto połączył (imię z Teams)")
    tryb: Literal["zespol", "osoba"] | None = None
    link_rozmowy: str | None = None
    przekaznik: bool = False
    problem: Literal["przekaznik"] | None = Field(None, description="czemu wiadomości z Teams tu teraz nie docierają")


def _teams_u_siebie() -> None:
    if ustawienia().brama_sekret is not None:
        raise HTTPException(404, tu("Teams podłącza się w aplikacji OpenKamil na komputerze."))


@router.get("/teams", response_model=StanTeams, dependencies=[Depends(_teams_u_siebie)])
def teams_stan():
    from openkamil.kanaly.teams_centrala import teams_centrala

    return teams_centrala().stan()


class DodanieTeams(BaseModel):
    kod: bool = Field(
        True, description="łączenie wiadomością „Połącz KOD”; false: przyciskiem z Teams, który otwiera aplikację"
    )


@router.post("/teams/dodaj", response_model=AdresDodania, dependencies=[Depends(_teams_u_siebie)])
def teams_dodaj(d: DodanieTeams | None = None):
    """Adres strony „Dodaj do Teams” w centrali: instalacja aplikacji i połączenie jej z tym komputerem."""
    from openkamil.kanaly.teams_centrala import teams_centrala

    return {"adres": teams_centrala().dodaj(kod=d.kod if d else True)}


class LinkTeams(BaseModel):
    z: str = Field(max_length=64, description="jednorazowy link z przycisku „Połącz z tym komputerem” w Teams")
    zaczynam: bool = Field(False, description="człowiek potwierdził, że sam zaczyna łączenie z Teams")


class LaczenieTeams(BaseModel):
    """Rozmowa z oknem: „zacznij” (nikt tu nie zaczął dodawania), „kto” (pytanie), „laczy” albo „odmowa” z powodem."""

    etap: Literal["zacznij", "kto", "laczy", "odmowa"]
    nazwa: str | None = None
    login: str | None = Field(None, description="pełny login z Teams, tylko do pokazania w pytaniu")
    od_linku: bool = Field(False, description="dodawanie zaczęło się od linku, nie od „Dodaj do Teams” w aplikacji")
    zastapi: bool = Field(False, description="na tym komputerze jest teraz połączona inna osoba")
    obecnie: str | None = Field(None, description="kto jest połączony teraz, gdy to inna osoba i znamy jej imię")
    potwierdz: bool = Field(False, description="osoba musi jeszcze potwierdzić zmianę komputera w Teams")
    powod: Literal["link", "za_duzo", "teams", "inna_osoba", "siec", "gosc"] | None = None


@router.post("/teams/polacz/kto", response_model=LaczenieTeams, dependencies=[Depends(_teams_u_siebie)])
def teams_polacz_kto(d: LinkTeams):
    """Z kim łączy link z Teams. Niczego nie łączy. Telefon tego nie woła: link należy do tego komputera."""
    from openkamil.kanaly.teams_centrala import teams_centrala

    return teams_centrala().link.kto(d.z, d.zaczynam)


@router.post("/teams/polacz", response_model=LaczenieTeams, dependencies=[Depends(_teams_u_siebie)])
def teams_polacz(d: LinkTeams):
    """„Połącz” w pytaniu: tylko osoba, którą okno właśnie pokazało."""
    from openkamil.kanaly.teams_centrala import teams_centrala

    return teams_centrala().link.polacz(d.z)


@router.delete("/teams/polacz", response_model=StanTeams, dependencies=[Depends(_teams_u_siebie)])
def teams_polacz_nie():
    """„To nie ja”: koniec tego łączenia, obecne połączenie z Teams zostaje."""
    from openkamil.kanaly.teams_centrala import teams_centrala

    t = teams_centrala()
    t.link.nie()
    return t.stan()


@router.delete("/teams", response_model=StanTeams, dependencies=[Depends(_teams_u_siebie)])
def teams_odlacz():
    """„Odłącz Teams”: Kamil przestaje odpisywać w Teams z tego komputera. Aplikację usuwa się w Teams."""
    from openkamil.kanaly.teams_centrala import teams_centrala

    t = teams_centrala()
    t.odlacz()
    return t.stan()


class StanTelegrama(BaseModel):
    polaczony: bool
    bot: str | None = Field(None, description="nazwa bota w Telegramie (bez @)")
    nazwa: str | None = Field(None, description="wyświetlana nazwa bota")
    wlasciciel: str | None = Field(None, description="kto kliknął „Start” w linku z aplikacji")
    link_rozmowy: str | None = Field(None, description="rozmowa z Kamilem z kodem połączenia (pierwsze „Start”)")
    link_grupy: str | None = Field(None, description="wybór grupy w Telegramie, do której dodać Kamila")
    grupy: list[str] = Field(default_factory=list, description="grupy zespołu, w których pracuje Kamil")
    dolaczanie_do_grup: bool = True
    link_botfather: str
    blad: str | None = Field(None, description="ostatni problem z połączeniem, prostymi słowami")
    krok: str | None = Field(None, description="co naprawi połączenie (kanaly/naprawa.py); okno mówi to po swojemu")


class TokenTelegrama(BaseModel):
    token: str = Field(min_length=20, max_length=200, description="token bota z @BotFather")


def _telegram_u_siebie() -> None:
    if ustawienia().brama_sekret is not None:
        raise HTTPException(404, tu("Telegram podłącza się w aplikacji OpenKamil na komputerze."))


@router.get("/telegram", response_model=StanTelegrama, dependencies=[Depends(_telegram_u_siebie)])
def telegram_stan():
    from openkamil.kanaly.telegram_lokalny import menedzer

    return menedzer().stan()


@router.post("/telegram", response_model=StanTelegrama, dependencies=[Depends(_telegram_u_siebie)])
async def telegram_polacz(t: TokenTelegrama):
    """Token bota z @BotFather: sprawdzamy w Telegramie, zapisujemy zaszyfrowany i od razu uruchamiamy Kamila."""
    from openkamil.kanaly.telegram_lokalny import BladPolaczenia, menedzer

    try:
        return await run_in_threadpool(menedzer().polacz, t.token)
    except BladPolaczenia as e:
        raise HTTPException(400, str(e), headers={"X-Krok": e.krok}) from None


@router.delete("/telegram", response_model=StanTelegrama, dependencies=[Depends(_telegram_u_siebie)])
def telegram_odlacz():
    """„Odłącz Telegram”: Kamil przestaje odpisywać z tego komputera. Samego bota usuwa się w @BotFather."""
    from openkamil.kanaly.telegram_lokalny import menedzer

    m = menedzer()
    m.odlacz()
    return m.stan()


class StanDiscorda(BaseModel):
    polaczony: bool
    bot: str | None = Field(None, description="nazwa bota na Discordzie")
    nazwa: str | None = Field(None, description="nazwa aplikacji w Developer Portal")
    wlasciciel: str | None = Field(
        None, description="właściciel aplikacji w Discordzie (na jego koncie AI pracuje Kamil)"
    )
    link_dodania: str | None = Field(None, description="„Dodaj na serwer”: wybór serwera w Discordzie")
    link_portalu: str = Field(description="ustawienia bota w Discord Developer Portal")
    link_rozmowy: str | None = Field(None, description="profil bota (wiadomość prywatna do Kamila)")
    serwery: list[str] = Field(default_factory=list, description="serwery zespołu, na których pracuje Kamil")
    tresc_wiadomosci: bool = Field(False, description="włączony „Message Content Intent”")
    blad: str | None = Field(None, description="ostatni problem z połączeniem, prostymi słowami")
    krok: str | None = Field(None, description="co naprawi połączenie (kanaly/naprawa.py); okno mówi to po swojemu")


class TokenDiscorda(BaseModel):
    token: str = Field(min_length=50, max_length=200, description="token bota z Discord Developer Portal")


def _discord_u_siebie() -> None:
    if ustawienia().brama_sekret is not None:
        raise HTTPException(404, tu("Discord podłącza się w aplikacji OpenKamil na komputerze."))


@router.get("/discord", response_model=StanDiscorda, dependencies=[Depends(_discord_u_siebie)])
def discord_stan():
    from openkamil.kanaly.discord_lokalny import menedzer

    return menedzer().stan()


@router.post("/discord", response_model=StanDiscorda, dependencies=[Depends(_discord_u_siebie)])
async def discord_polacz(t: TokenDiscorda):
    """Token prywatnego bota: sprawdzamy w Discordzie, zapisujemy zaszyfrowany i od razu uruchamiamy Kamila."""
    from openkamil.kanaly.discord_lokalny import BladPolaczenia, menedzer

    try:
        return await run_in_threadpool(menedzer().polacz, t.token)
    except BladPolaczenia as e:
        raise HTTPException(400, str(e), headers={"X-Krok": e.krok}) from None


@router.post("/discord/ponow", response_model=StanDiscorda, dependencies=[Depends(_discord_u_siebie)])
async def discord_ponow():
    """„Sprawdź ponownie”: po zmianie ustawień bota w Developer Portal ten sam bot łączy się od nowa."""
    from openkamil.kanaly.discord_lokalny import menedzer

    return await run_in_threadpool(menedzer().ponow)


@router.delete("/discord", response_model=StanDiscorda, dependencies=[Depends(_discord_u_siebie)])
def discord_odlacz():
    """„Odłącz Discord”: Kamil przestaje odpisywać z tego komputera. Samą aplikację usuwa się w Developer Portal."""
    from openkamil.kanaly.discord_lokalny import menedzer

    m = menedzer()
    m.odlacz()
    return m.stan()


class Urzadzenie(BaseModel):
    id: str
    nazwa: str
    dodano: str
    ostatnio: str | None
    powiadomienia: bool = Field(False, description="czy ten telefon dostaje powiadomienia, gdy Kamil skończy")


class StanTelefonu(BaseModel):
    polaczony: bool = Field(description="czy Kamil jest połączony z przekaźnikiem (telefon go widzi)")
    urzadzenia: list[Urzadzenie]


class NowyTelefon(BaseModel):
    nazwa: str = Field("Telefon", max_length=40)
    wlasciciel: bool = Field(False, description="tylko serwer jednej osoby: urządzenie sparowane przez jej konto")


class ParowanieTelefonu(BaseModel):
    id: str
    adres: str = Field(description="adres do otwarcia na telefonie; klucz jest po znaku #")
    qr_svg: str


def _tylko_okno_aplikacji(request: Request) -> None:
    """Parowanie daje telefonowi stały dostęp do Kamila, więc tylko z okna aplikacji na tym komputerze: nie ze strony
    w internecie (nawet zaufanej) i nie na serwerze OpenKamil."""
    _tylko_u_siebie()
    origin = request.headers.get("origin")
    if origin is not None and (urlsplit(origin).hostname or "").lower() not in LOKALNE:
        raise HTTPException(403, tu("Ta funkcja jest dostępna w aplikacji OpenKamil na tym komputerze."))


ZidOkna = Annotated[str, Path(max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("/zlecenie/{zid}/postep", response_model=PostepZlecenia)
def postep_zlecenia(zid: ZidOkna):
    """Co Kamil robi teraz w zleceniu z okna aplikacji (kroki z narzędzia postep). Po końcu pracy: pracuje=False."""
    from openkamil import formularze_okna, zlecenia_okna

    p, czekaja = _PRACE_OKNA.get(zid), formularze_okna.w_toku(zid)
    if p is None:
        # Zlecenie, które czeka w kolejce: okno pokazuje prawdziwy powód zamiast „przerwane”.
        powod = zlecenia_okna.powod(zid)
        return PostepZlecenia(pracuje=powod is not None, kroki=[powod] if powod else [], sekundy=0, formularze=czekaja)
    stan = {"kroki": p.kroki[-30:], "sekundy": p.sekundy, "teraz": p.teraz, "zadania": p.zadania}
    return PostepZlecenia(pracuje=True, **stan, formularze=czekaja)


# --- zadania, które Kamil robi sam ------------------------------------------------------------------------------------
@router.get("/zadania/{id_}", response_model=ZadanieApi, dependencies=[Depends(_tylko_u_siebie)])
def zadanie_samo(id_: int):
    """Stan karty „Kamil robi to sam” pod odpowiedzią."""
    from openkamil import zakres, zakres_przyciski, zgody
    from openkamil.pamiec import WLASCICIEL

    if (stan := zakres_przyciski.stan_w_aplikacji(id_)) is not None:
        z, opis = stan
        return ZadanieApi(id=id_, aktualne=z.id, opis=opis, dziala=True, zrobione=zakres.ile_razem(z))
    dawna = zgody.zgoda(id_) if zakres.czyja(id_) == WLASCICIEL else None
    if dawna is None:
        raise HTTPException(404, "Tego zadania już nie ma.")
    return ZadanieApi(id=id_, aktualne=id_, opis=dawna.opis, dziala=False)


@router.post(
    "/zlecenie/{zid}/zatrzymaj", response_model=WynikZatrzymania, dependencies=[Depends(_tylko_okno_aplikacji)]
)
def zatrzymaj_zlecenie_okna(zid: ZidOkna):
    """„Zatrzymaj” w oknie aplikacji: praca kończy się w kilka sekund, a Kamil oddaje to, co zdążył zrobić."""
    from openkamil import zlecenia_okna

    p = _PRACE_OKNA.get(zid)
    if p is None and zlecenia_okna.zatrzymaj(zid):
        return WynikZatrzymania(ok=True, tekst=tu(zlecenia_okna.ZATRZYMANE))
    if p is None or p.sterowanie.czy_zatrzymane:
        return WynikZatrzymania(ok=p is not None, tekst=ZA_POZNO if p is None else ZATRZYMUJE_OKNO)
    _zatrzymaj_w_tle(p, zid)
    return WynikZatrzymania(ok=True, tekst=ZATRZYMUJE_OKNO)


def _zatrzymaj_w_tle(p: _PracaOkna, zid: str) -> None:
    """Kończenie programu AI trwa do 2 s na proces: w tle, żeby okno dostało odpowiedź od razu."""
    import threading

    threading.Thread(target=p.sterowanie.zatrzymaj, name=f"zatrzymaj-okno-{zid}", daemon=True).start()


ZATRZYMUJE_OKNO = "Zatrzymuję. Za kilka sekund Kamil przestanie pracować i napisze, co zdążył zrobić."
ZA_POZNO = "Kamil już skończył to zlecenie, więc nie ma czego zatrzymywać."


class OdpowiedzDoPliku(BaseModel):
    tekst: str = Field(min_length=1, max_length=dlugie.MAX_WIADOMOSC, description="odpowiedź Kamila z rozmowy")
    rodzaj: Literal["docx", "pdf", "xlsx"]
    tytul: str = Field("", max_length=300, description="tytuł rozmowy: nazwa pliku, gdy odpowiedź nie ma nagłówka")


@router.post(
    "/zlecenia/{zid}/odpowiedz-plik", response_model=PlikNaDysku, dependencies=[Depends(_tylko_okno_aplikacji)]
)
def odpowiedz_do_pliku(zid: ZidOkna, o: OdpowiedzDoPliku, request: Request):
    """„Zapisz jako” pod odpowiedzią: Word, PDF albo Excel z tej samej treści, bez pytania modelu."""
    from openkamil import odpowiedz_plik, pliki_zlecen

    en = (request.headers.get("accept-language") or "").lower().startswith("en")
    try:
        p = odpowiedz_plik.zapisz(zid, o.tekst, o.rodzaj, o.tytul, en)
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None
    return PlikNaDysku(**pliki_zlecen.opis(p))


@router.get("/pliki", response_model=list[PlikNaDysku], dependencies=[Depends(_tylko_okno_aplikacji)])
async def pliki_na_dysku():
    """Ekran „Pliki”: prawdziwe pliki zleceń na tym komputerze, od najnowszych (bez przykładów)."""
    from openkamil import pliki_zlecen

    return await run_in_threadpool(pliki_zlecen.lista)


def _plik(klucz: str):
    from openkamil import pliki_zlecen

    try:
        return pliki_zlecen.sciezka(klucz)
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None


@router.get("/pliki/pobierz", dependencies=[Depends(_tylko_okno_aplikacji)])
async def pobierz_plik(klucz: Annotated[str, Query(min_length=1, max_length=400)]):
    """„Pobierz”: plik zlecenia jako załącznik do zapisania."""
    from fastapi.responses import FileResponse

    p = _plik(klucz)
    return FileResponse(p, filename=p.name, content_disposition_type="attachment")


class KluczPliku(BaseModel):
    klucz: str = Field(min_length=1, max_length=400)


@router.post("/pliki/pokaz", status_code=204, dependencies=[Depends(_tylko_okno_aplikacji)])
async def pokaz_plik(k: KluczPliku):
    """„Pokaż w folderze”: Finder (Eksplorator) z zaznaczonym plikiem na tym komputerze."""
    from openkamil import pliki_zlecen

    p = _plik(k.klucz)
    try:
        pliki_zlecen.pokaz_w_folderze(p)
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None


class PdfZPliku(PlikNaDysku):
    uproszczony: bool = Field(False, description="treść jest cała, ale układ może się różnić od oryginału")


@router.post("/pliki/pdf", response_model=PdfZPliku, dependencies=[Depends(_tylko_okno_aplikacji)])
def plik_na_pdf(k: KluczPliku):
    """„Zrób z tego PDF”: nowy plik obok oryginału, na ekranie „Pliki”."""
    from openkamil import pdf_pliku, pliki_zlecen

    try:
        p, uproszczony = pdf_pliku.zrob(_plik(k.klucz))
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None
    return PdfZPliku(**pliki_zlecen.opis(p), uproszczony=uproszczony)


class KluczePlikow(BaseModel):
    klucze: list[Annotated[str, Field(min_length=1, max_length=400)]] = Field(min_length=1, max_length=500)


class IdPlikow(BaseModel):
    id: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(min_length=1, max_length=2000)


class UsunietyPlik(BaseModel):
    id: str
    nazwa: str
    rozmiar: int
    usunieto: float = Field(description="kiedy (sekundy unix)")
    zniknie: float = Field(description="od tej chwili pliku nie da się przywrócić (sekundy unix)")


class WynikUsuwania(BaseModel):
    """Pliki idą po jednym: kłopot z jednym nie zatrzymuje reszty."""

    usuniete: list[UsunietyPlik] = Field(default_factory=list)
    przywrocone: list[PlikNaDysku] = Field(default_factory=list)
    bledy: list[str] = Field(
        default_factory=list, description="zdania dla człowieka o plikach, z którymi się nie udało"
    )


def _po_kolei(co, lista: list[str]) -> tuple[list, list[str]]:
    from openkamil import pliki_zlecen

    wyniki, bledy = [], []
    for x in dict.fromkeys(lista):
        try:
            wyniki.append(co(x))
        except pliki_zlecen.BladPliku as e:
            bledy.append(e.komunikat)
    return wyniki, list(dict.fromkeys(bledy))


class DoZachowania(KluczePlikow):
    tak: bool = Field(True, description="False: pliki znowu wygasają jak inne")


class WynikZachowania(BaseModel):
    bledy: list[str] = Field(default_factory=list, description="zdania dla człowieka o plikach, których już nie ma")


@router.post("/pliki/zachowaj", response_model=WynikZachowania, dependencies=[Depends(_tylko_okno_aplikacji)])
async def zachowaj_pliki(d: DoZachowania):
    """„Zachowaj”: plik ze zlecenia nie znika sam po terminie przechowywania."""
    from openkamil import pliki_zachowane, pliki_zlecen

    try:
        return WynikZachowania(bledy=await run_in_threadpool(pliki_zachowane.zachowaj, d.klucze, d.tak))
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None


class DoFolderow(BaseModel):
    zmiany: dict[Annotated[str, Field(min_length=1, max_length=400)], Annotated[str, Field(max_length=200)]] = Field(
        min_length=1, max_length=2000, description="klucz pliku i folder; pusty folder wyjmuje plik z folderu"
    )


class WynikFolderow(BaseModel):
    wczesniej: dict[str, str] = Field(description="gdzie były przeniesione pliki; te same zmiany cofają ten ruch")
    bledy: list[str] = Field(default_factory=list, description="zdania dla człowieka o plikach, których już nie ma")


@router.post("/pliki/foldery", response_model=WynikFolderow, dependencies=[Depends(_tylko_okno_aplikacji)])
async def pliki_do_folderow(d: DoFolderow):
    """„Przenieś do folderu”, zmiana nazwy folderu i „Cofnij” na ekranie „Pliki”."""
    from openkamil import pliki_foldery, pliki_zlecen

    try:
        wczesniej, bledy = await run_in_threadpool(pliki_foldery.przenies, d.zmiany)
    except pliki_zlecen.BladPliku as e:
        raise HTTPException(e.status, e.komunikat) from None
    return WynikFolderow(wczesniej=wczesniej, bledy=bledy)


@router.get("/pliki/usuniete", response_model=list[UsunietyPlik], dependencies=[Depends(_tylko_okno_aplikacji)])
async def usuniete_pliki():
    """„Ostatnio usunięte” na ekranie „Pliki”."""
    from openkamil import pliki_usuniete

    return await run_in_threadpool(pliki_usuniete.lista)


@router.post("/pliki/usun", response_model=WynikUsuwania, dependencies=[Depends(_tylko_okno_aplikacji)])
async def usun_pliki(k: KluczePlikow):
    """„Usuń”: pliki schodzą z „Plików” i od Kamila, a przez 30 dni da się je przywrócić."""
    from openkamil import pliki_usuniete

    usuniete, bledy = await run_in_threadpool(_po_kolei, pliki_usuniete.usun, k.klucze)
    return WynikUsuwania(usuniete=usuniete, bledy=bledy)


@router.post("/pliki/przywroc", response_model=WynikUsuwania, dependencies=[Depends(_tylko_okno_aplikacji)])
async def przywroc_pliki(k: IdPlikow):
    """„Przywróć” i „Cofnij”: pliki wracają na swoje miejsce."""
    from openkamil import pliki_usuniete

    przywrocone, bledy = await run_in_threadpool(_po_kolei, pliki_usuniete.przywroc, k.id)
    return WynikUsuwania(przywrocone=przywrocone, bledy=bledy)


@router.post("/pliki/usun-na-zawsze", response_model=WynikUsuwania, dependencies=[Depends(_tylko_okno_aplikacji)])
async def usun_pliki_na_zawsze(k: IdPlikow):
    """„Usuń na zawsze”: tylko pliki, które człowiek widział na liście i potwierdził."""
    from openkamil import pliki_usuniete

    return WynikUsuwania(bledy=await run_in_threadpool(pliki_usuniete.usun_na_zawsze, k.id))


class KartaPodgladu(BaseModel):
    nazwa: str
    html: str = Field(description="samodzielna strona bez skryptów i bez sieci; okno pokazuje ją w ramce sandbox")
    urwana: bool = Field(False, description="długa karta arkusza: pokazany jest tylko początek")


class PodgladPliku(BaseModel):
    """Co pokazać po kliknięciu pliku. Przy „brak” powód jest kodem, a słowa dobiera okno."""

    rodzaj: Literal["strony", "dokument", "tekst", "brak"]
    stron: int = 0
    proporcje: float | None = Field(None, description="szerokość do wysokości pierwszej strony PDF")
    karty: list[KartaPodgladu] = Field(default_factory=list, description="dokument: arkusz ma po jednej na kartę")
    tekst: str = ""
    uciety: bool = Field(False, description="tekst: pokazany jest tylko początek")
    powod: Literal["nieznany", "nie_da_sie", "za_duzy"] | None = None
    otwiera: bool = Field(description="czy „Otwórz” może otworzyć ten rodzaj pliku w programie na komputerze")


class TrafienieWPliku(BaseModel):
    strona: int
    ramki: list[tuple[float, float, float, float]] = Field(
        description="miejsca do zaznaczenia w ułamkach strony: lewo, góra, szerokość, wysokość"
    )


class ZnalezioneWPliku(BaseModel):
    trafienia: list[TrafienieWPliku]
    wiecej: bool = Field(description="True: jest ich więcej, niż oddajemy naraz")
    bez_tekstu: int = Field(description="ile stron nie ma tekstu, bo to zdjęcie albo skan")


class KawalekStrony(BaseModel):
    tekst: str
    ramka: tuple[float, float, float, float] = Field(description="lewo, góra, szerokość, wysokość w ułamkach strony")
    obrot: Literal[0, 90, 180, 270] = Field(description="w którą stronę biegnie tekst: 0 w prawo, 90 w dół")
    po: Literal["\n", "\t"] = Field(description="koniec wiersza albo następna kolumna")


class TekstStronyPodgladu(BaseModel):
    kawalki: list[KawalekStrony]
    skan: bool = Field(description="True: strona jest zdjęciem albo skanem, więc nie ma tekstu do zaznaczenia")


class OtwartyPlik(BaseModel):
    ok: bool = Field(description="False: na tym komputerze nie ma programu do takich plików")


@router.get("/pliki/podglad", response_model=PodgladPliku, dependencies=[Depends(_tylko_okno_aplikacji)])
async def podglad_pliku_zlecenia(klucz: Annotated[str, Query(min_length=1, max_length=400)]):
    """Kliknięty plik zlecenia: co pokazać w oknie, bez pobierania i bez innego programu."""
    from openkamil import podglad_okna

    p = _plik(klucz)
    w = await run_in_threadpool(podglad_okna.przygotuj, p)
    return PodgladPliku(**asdict(w), otwiera=podglad_okna.otwiera(p))


@router.get("/pliki/podglad/strona", dependencies=[Depends(_tylko_okno_aplikacji)])
async def strona_podgladu(
    klucz: Annotated[str, Query(min_length=1, max_length=400)], nr: Annotated[int, Query(ge=1, le=100_000)] = 1
):
    """Strona PDF-a albo zdjęcie jako obraz. 422: tej strony nie da się pokazać."""
    from openkamil import podglad_okna
    from openkamil.pamiec import BladPamieci

    p = _plik(klucz)
    try:
        dane, mime = await run_in_threadpool(podglad_okna.strona, p, nr)
    except BladPamieci:
        return Response(status_code=422)
    return Response(dane, media_type=mime, headers={"cache-control": "no-store", "x-content-type-options": "nosniff"})


@router.get("/pliki/podglad/szukaj", response_model=ZnalezioneWPliku, dependencies=[Depends(_tylko_okno_aplikacji)])
async def szukaj_w_podgladzie(
    klucz: Annotated[str, Query(min_length=1, max_length=400)], q: Annotated[str, Query(min_length=1, max_length=200)]
):
    """„Znajdź” w PDF-ie: okno ma tylko obrazy stron, więc miejsca z szukanym tekstem podaje serwer. 422: nie da się."""
    from openkamil import podglad_okna, szukanie_pdf
    from openkamil.pamiec import BladPamieci

    p = _plik(klucz)
    if not podglad_okna.stronami(p):
        raise HTTPException(422, "Szukanie na stronach działa w plikach PDF.")

    def szukaj() -> szukanie_pdf.Znalezione:
        with podglad_okna.jako_pdf(p) as pdf:
            return szukanie_pdf.szukaj(pdf, q)

    try:
        return ZnalezioneWPliku(**asdict(await run_in_threadpool(szukaj)))
    except BladPamieci as e:
        raise HTTPException(422, str(e)) from None


@router.get("/pliki/podglad/tekst", response_model=TekstStronyPodgladu, dependencies=[Depends(_tylko_okno_aplikacji)])
async def tekst_strony_podgladu(
    klucz: Annotated[str, Query(min_length=1, max_length=400)], nr: Annotated[int, Query(ge=1, le=100_000)] = 1
):
    """Tekst strony PDF-a z miejscami, żeby na jej obrazie dało się zaznaczać i kopiować. 422: nie da się."""
    from openkamil import szukanie_pdf
    from openkamil.pamiec import BladPamieci

    p = _plik(klucz)
    if p.suffix.lower() != ".pdf":
        raise HTTPException(422, "Tekst do zaznaczania mają strony plików PDF.")
    try:
        return TekstStronyPodgladu(**asdict(await run_in_threadpool(szukanie_pdf.tekst_strony, p, nr)))
    except BladPamieci as e:
        raise HTTPException(422, str(e)) from None


@router.post("/pliki/otworz", response_model=OtwartyPlik, dependencies=[Depends(_tylko_okno_aplikacji)])
async def otworz_plik(k: KluczPliku):
    """„Otwórz”: dokument w programie człowieka (Word, Excel, Podgląd…)."""
    from openkamil import podglad_okna

    return OtwartyPlik(ok=await run_in_threadpool(podglad_okna.otworz, _plik(k.klucz)))


class OsobaZespolu(BaseModel):
    id: str
    kanal: str
    zespol: str
    nazwa: str | None
    rola: Literal["wlasciciel", "bez_konta"] = Field(
        description="wlasciciel: Kamil pracuje na jego koncie AI; bez_konta: pisał, ale nie podłączył swojego konta"
    )


class StanZespolu(BaseModel):
    osoby: list[OsobaZespolu]
    wlasciciel_znany: bool = Field(description="czy wiadomo, czyje konto AI pracuje w Slacku (inaczej „To ja”)")
    adres_zaproszenia: str
    nazwa_zespolu: str | None
    slack: bool = Field(description="czy Kamil jest podłączony do Slacka; bez niego nie ma kogo ani gdzie zaprosić")


class WyborWlasciciela(BaseModel):
    kanal: Literal["slack"] = "slack"
    zespol: str = Field(min_length=1, max_length=40)
    osoba: str = Field(min_length=1, max_length=40)


def _stan_zespolu(nazwy: bool = False) -> dict:
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer
    from openkamil.zespol import zespol

    z = zespol()
    if nazwy:
        z.uzupelnij_nazwy()
    osoby = z.osoby()
    slack = _stan_slacka()
    sposob = slack.get("sposob")
    team = centrala().zespol() if sposob == "przycisk" else menedzer().zespol() if sposob == "tokeny" else None
    znany = any(o["rola"] == "wlasciciel" for o in osoby) or bool(team and centrala().wlasciciel(team))
    return {
        "osoby": osoby,
        "wlasciciel_znany": znany,
        "adres_zaproszenia": z.adres_zaproszenia(team, slack.get("nazwa_zespolu")),
        "nazwa_zespolu": slack.get("nazwa_zespolu"),
        "slack": sposob is not None,
    }


@router.get("/zespol", response_model=StanZespolu, dependencies=[Depends(_tylko_u_siebie)])
def zespol_stan():
    """Kto pisze do Kamila w Slacku i czy ma swoje konto AI, plus link „Zaproś zespół”."""
    return _stan_zespolu(nazwy=True)


@router.post("/zespol/wlasciciel", response_model=StanZespolu, dependencies=[Depends(_tylko_okno_aplikacji)])
def zespol_wlasciciel(w: WyborWlasciciela):
    """„To ja”: osoba przy tym komputerze wskazuje swoje konto Slack, gdy Slack tego nie wie (tokeny, starsza instalacja)."""
    from openkamil.zespol import zespol

    try:
        zespol().ustaw_wlasciciela(w.kanal, w.zespol, w.osoba)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    return _stan_zespolu()


class OsobaDoZaproszenia(BaseModel):
    id: str
    nazwa: str
    stan: Literal["nowa", "zaproszona", "ma_kamila"] = Field(
        description="zaproszona: dostała wiadomość w ostatniej dobie; ma_kamila: ma już własnego Kamila"
    )


class Zaproszenia(BaseModel):
    osoby: list[Annotated[str, Field(pattern=r"^[UW][A-Z0-9]{1,30}$")]] = Field(min_length=1, max_length=30)


class WynikZaproszenia(BaseModel):
    wyslane: list[str]
    wczesniej: list[str]
    spoza: list[str]
    nie_wyszlo: list[str]


def _slack_do_zaproszen() -> tuple:
    """(klient, team, właściciel) do zaproszeń albo 409 z następnym krokiem."""
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer
    from openkamil.zespol import zespol

    sposob = _stan_slacka().get("sposob")
    zrodlo = centrala() if sposob == "przycisk" else menedzer() if sposob == "tokeny" else None
    if zrodlo is None:
        raise HTTPException(
            409, "Kamil nie jest jeszcze w Slacku. Połącz go w Ustawieniach › Komunikatory, a potem zaproś zespół."
        )
    client, team = zrodlo.klient(), zrodlo.zespol()
    if client is None or not team:
        raise HTTPException(409, "Slack teraz nie odpowiada. Spróbuj jeszcze raz za chwilę.")
    if (wlasciciel := zespol().wlasciciel("slack", team)) is None:
        raise HTTPException(
            409,
            "Kamil nie wie jeszcze, które konto Slack jest Twoje. Napisz do niego na Slacku, a potem kliknij tutaj "
            "„To ja” przy swoim nazwisku.",
        )
    return client, team, wlasciciel


@router.get("/zespol/ludzie", response_model=list[OsobaDoZaproszenia], dependencies=[Depends(_tylko_okno_aplikacji)])
def zespol_ludzie():
    """Kogo można zaprosić przyciskiem „Zaproś zespół”: osoby z tego Slacka bez gości i botów."""
    from openkamil.kanaly import slack_zaproszenia

    lista = slack_zaproszenia.ludzie(*_slack_do_zaproszen())
    if lista is None:
        raise HTTPException(
            409,
            "Slack nie pokazał mi listy osób. Zaproś zespół w Slacku: otwórz Kamila, zakładka Home, przycisk "
            "„Zaproś zespół”.",
        )
    return lista


@router.post("/zespol/zapros", response_model=WynikZaproszenia, dependencies=[Depends(_tylko_okno_aplikacji)])
def zespol_zapros(z: Zaproszenia):
    """Kliknięcie właściciela: Kamil pisze do wskazanych osób prywatnie wiadomość z przyciskiem „Połącz swoje AI”."""
    from openkamil.kanaly import slack_zaproszenia

    return asdict(slack_zaproszenia.zapros(*_slack_do_zaproszen(), z.osoby))


@router.get("/telefon", response_model=StanTelefonu, dependencies=[Depends(_tylko_okno_aplikacji)])
def telefon_stan():
    from openkamil.telefon import telefony

    return telefony().stan()


@router.post("/telefon", response_model=ParowanieTelefonu, dependencies=[Depends(_tylko_okno_aplikacji)])
def telefon_paruj(t: NowyTelefon):
    """Nowy telefon: adres z kluczem i kod QR do zeskanowania aparatem."""
    import segno

    from openkamil.telefon import telefony

    if t.wlasciciel and not ustawienia().serwer_osoby:
        raise HTTPException(403, "Takie parowanie działa tylko na serwerze OpenKamil.")
    try:
        p = telefony().paruj(t.nazwa, t.wlasciciel)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    # Bez width/height, tylko viewBox: okno skaluje kod do swojego rozmiaru. Z ustalonym rozmiarem CSS ucinał prawą i dolną
    # część kodu (narożniki do odczytu), więc aparat w telefonie go nie rozpoznawał. Ramka 4 moduły, jak wymaga standard QR.
    qr = segno.make(p["adres"], error="m").svg_inline(omitsize=True, border=4, dark="#0c1030")
    return ParowanieTelefonu(id=p["id"], adres=p["adres"], qr_svg=qr)


@router.delete("/telefon/{urzadzenie}", status_code=204, dependencies=[Depends(_tylko_okno_aplikacji)])
def telefon_odlacz(urzadzenie: str):
    from openkamil.telefon import telefony

    if not telefony().odlacz(urzadzenie):
        raise HTTPException(404, "Nie ma takiego telefonu.")


@router.get("/komunikatory/{kanal}", dependencies=[Depends(_tylko_okno_aplikacji)])
def ustawienia_kanalu(kanal: Kanal) -> dict[str, UstawieniaKanalu | None]:
    try:
        return {"ustawienia": wczytaj(ustawienia().katalog_danych, kanal)}
    except (OSError, ValueError):
        raise HTTPException(500, "Nie udało się odczytać ustawień komunikatora. Połącz go jeszcze raz.") from None


@router.put("/komunikatory/{kanal}", dependencies=[Depends(_tylko_okno_aplikacji)])
def ustaw_kanal(kanal: Kanal, dane: UstawieniaKanalu, u: Usluga) -> UstawieniaKanalu:
    if powod := _wywolaj(odmowa, u, dane):
        raise HTTPException(422, powod)
    zapisz(ustawienia().katalog_danych, kanal, dane)
    return dane


class EmotkaOddania(BaseModel):
    emotka: str | None  # None: wyłączone


@router.get("/oddaj/{kanal}", dependencies=[Depends(_tylko_okno_aplikacji)])
def emotka_oddania(kanal: Literal["slack"]) -> dict:
    """Emotka, którą człowiek oddaje Kamilowi wiadomość na kanale."""
    from openkamil import oddaj

    propozycje = [{"nazwa": n, "znak": z} for n, z in oddaj.PROPOZYCJE]
    return {"emotka": oddaj.emotka(kanal), "domyslna": oddaj.DOMYSLNA, "propozycje": propozycje}


@router.put("/oddaj/{kanal}", dependencies=[Depends(_tylko_okno_aplikacji)])
def ustaw_emotke_oddania(kanal: Literal["slack"], dane: EmotkaOddania) -> dict:
    from openkamil import oddaj

    try:
        oddaj.ustaw_emotke(kanal, dane.emotka)
    except oddaj.ZlaEmotka as e:
        raise HTTPException(422, str(e)) from None
    return emotka_oddania(kanal)


class Przelaczenie(BaseModel):
    wlaczona: bool


@router.get("/nowosci", dependencies=[Depends(_tylko_okno_aplikacji)])
def nowosci_do_wyprobowania() -> list[dict]:
    """Nowe funkcje, które włącza człowiek (nowosci.py): Ustawienia › Komunikatory › Nowości do wypróbowania."""
    from openkamil import nowosci

    stoi = nowosci.wylaczone()
    return [{"id": n.id, "etykieta": n.nazwa, "opis": n.opis, "wlaczona": n.id not in stoi} for n in nowosci.NOWOSCI]


@router.put("/nowosci/{id_}", dependencies=[Depends(_tylko_okno_aplikacji)])
def ustaw_nowosc(id_: str, dane: Przelaczenie) -> Przelaczenie:
    from openkamil import nowosci

    if all(n.id != id_ for n in nowosci.NOWOSCI):
        raise HTTPException(404, "Nie ma takiego ustawienia.")
    return Przelaczenie(wlaczona=nowosci.ustaw(id_, dane.wlaczona))


class ZapisanyWybor(BaseModel):
    wybor: WyborPracy | None  # None: człowiek jeszcze nic nie wybrał


@router.get("/wybor", response_model=ZapisanyWybor, dependencies=[Depends(_tylko_okno_aplikacji)])
def zapisany_wybor():
    """Konto, model i wysiłek, na których Kamil pracuje na tym komputerze."""
    from openkamil.telefon import wczytaj_wybor

    return {"wybor": wczytaj_wybor(ustawienia().katalog_danych)}


@router.put("/wybor", response_model=WyborPracy, dependencies=[Depends(_tylko_okno_aplikacji)])
def wybor_pracy(w: WyborPracy):
    """Konto, model i wysiłek wybrane w oknie aplikacji. Z tym wyborem idą zlecenia z telefonu, który nie wybrał sam."""
    from openkamil.telefon import zapisz_wybor

    zapis = zapisz_wybor(ustawienia().katalog_danych, w.model_dump())
    if zapis is None:
        raise HTTPException(422, "Nieprawidłowy wybór.")
    return zapis


@router.get("", response_model=list[KontoAi])
def lista(u: Usluga):
    """Konto domyślne osoby u każdego dostawcy."""
    return _wywolaj(u.lista)


@router.get("/konta", response_model=list[KontoAi])
def konta(u: Usluga):
    """Wszystkie konta osoby (także kilka u tego samego dostawcy)."""
    return _wywolaj(u.konta)


@router.get("/limity", response_model=list[LimitAi])
def limity(u: Usluga):
    """Zużycie limitów subskrypcji kont osoby, odświeżone u dostawcy, gdy dane są stare (patrz LogowanieAi.limity)."""
    return _wywolaj(u.limity)


@router.get("/komputer", response_model=list[KontoKomputera], dependencies=[Depends(bez_posrednika)])
def komputer(u: Usluga):
    """Logowania, które człowiek już ma na tym komputerze (np. Claude Code): można ich użyć jednym kliknięciem."""
    return _wywolaj(u.komputer)


@router.get("/lokalne", response_model=list[ProgramLokalny], dependencies=[Depends(bez_posrednika)])
def lokalne(u: Usluga):
    """Programy z modelami uruchomione na tym komputerze (Ollama, LM Studio): można ich użyć jednym kliknięciem."""
    return _wywolaj(u.lokalne)


@router.get("/lokalne/adres", response_model=list[ProgramWSieci], dependencies=[Depends(bez_posrednika)])
def adresy_modeli(u: Usluga):
    """Własny serwer: programy z modelami w sieci właściciela, które Kamil już zna. Gdzie indziej 403."""
    return _wywolaj(u.adresy_modeli)


@router.post("/lokalne/adres", response_model=KontoAi, dependencies=[Depends(bez_posrednika)])
def dodaj_adres_modelu(b: AdresModelu, u: Usluga):
    """Własny serwer: Kamil pracuje na modelu z komputera pod tym adresem (Ollama albo LM Studio)."""
    return _wywolaj(u.dodaj_adres, b.adres)


@router.delete("/lokalne/adres/{serwer}", response_model=KontoAi, dependencies=[Depends(bez_posrednika)])
def usun_adres_modelu(serwer: Annotated[str, Path(max_length=20)], u: Usluga):
    """Własny serwer: Kamil zapomina o tym programie. Model zostaje na swoim komputerze."""
    return _wywolaj(u.usun_adres, serwer)


@router.post("/lokalne/{serwer}", response_model=KontoAi, dependencies=[Depends(bez_posrednika)])
def dodaj_lokalny(serwer: Annotated[str, Path(max_length=20)], u: Usluga):
    """Kamil może pracować na modelu z tego komputera. Nic się nie pobiera poza programem Codex, gdy go brakuje."""
    return _wywolaj(u.dodaj_lokalny, serwer)


@router.post("/{dostawca}/komputer", response_model=KontoAi, dependencies=[Depends(bez_posrednika)])
def uzyj_komputera(
    dostawca: str, u: Usluga, konto: Konto = None, etykieta: Annotated[str | None, Query(max_length=60)] = None
):
    """Konto Kamila wskazuje domyślną konfigurację dostawcy na tym komputerze. Nic nie jest kopiowane ani czytane."""
    return _wywolaj(u.uzyj_komputera, dostawca, konto, etykieta)


@router.get("/{dostawca}/modele", response_model=ModeleKonta)
async def modele(dostawca: str, u: Usluga, konto: Konto = None, odswiez: bool = False):
    """Modele i poziomy wysiłku konta, z katalogu CLI dostawcy (lista zmienia się razem z CLI)."""
    return await run_in_threadpool(_wywolaj, u.modele, dostawca, konto, odswiez)


@router.get("/{dostawca}/status", response_model=KontoAi)
def status(dostawca: str, u: Usluga, konto: Konto = None):
    return _wywolaj(u.status, dostawca, konto)


@router.post("/{dostawca}/logowanie", response_model=StartLogowania)
def start(
    dostawca: str,
    u: Usluga,
    konto: Konto = None,
    etykieta: Annotated[str | None, Query(max_length=60)] = None,
    przegladarka: Annotated[
        Literal["lokalna", "zdalna"] | None,
        Query(
            description="gdzie jest przeglądarka człowieka; bez parametru wg trybu serwera (client_runtime: lokalna)"
        ),
    ] = None,
    metoda: Annotated[
        Literal["adres", "kod", "aplikacja"] | None,
        Query(
            description="przeglądarka zdalna: ChatGPT adres (domyślnie) albo kod urządzenia; ChatGPT i Gemini: aplikacja "
            "(przekaźnik przez aplikację OpenKamil na komputerze człowieka)"
        ),
    ] = None,
):
    return _wywolaj(u.start, dostawca, konto, etykieta, przegladarka, metoda)


@router.post("/{dostawca}/kod", response_model=KontoAi)
async def kod(dostawca: str, request: Request, u: Usluga, konto: Konto = None):
    if "application/json" not in request.headers.get("content-type", ""):
        raise HTTPException(415, "Oczekiwano application/json.")
    surowe = await request.body()
    if len(surowe) > 8192:
        raise HTTPException(413, "Kod jest za długi.")
    try:
        k = json.loads(surowe)["kod"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, 'Oczekiwano {"kod": "..."}.') from None
    finally:
        del surowe
    try:
        return await run_in_threadpool(u.kod, dostawca, k, konto)
    except BladAi as e:
        raise HTTPException(e.status, e.komunikat) from None


Bilet = Annotated[str, Path(min_length=40, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("/przekaznik/{bilet}", response_model=BiletPrzekaznika)
def przekaznik_odbior(bilet: Bilet, u: Usluga):
    """Aplikacja OpenKamil na komputerze odbiera jednorazowy bilet logowania (patrz LogowanieAi.przekaznik_odbior)."""
    return _wywolaj(u.przekaznik_odbior, bilet)


@router.post("/przekaznik/{bilet}", response_model=KontoAi)
async def przekaznik_zwrot(bilet: Bilet, request: Request, u: Usluga):
    """Aplikacja odsyła samo zapytanie powrotu z logowania ({"zapytanie": "code=…&state=…"}). Nic nie jest zapisywane,
    logowane ani odsyłane."""
    if "application/json" not in request.headers.get("content-type", ""):
        raise HTTPException(415, "Oczekiwano application/json.")
    surowe = await request.body()
    if len(surowe) > 8192:
        raise HTTPException(413, "Za długie żądanie.")
    try:
        z = json.loads(surowe)["zapytanie"]
    except (ValueError, KeyError, TypeError):
        raise HTTPException(400, 'Oczekiwano {"zapytanie": "..."}.') from None
    finally:
        del surowe
    try:
        return await run_in_threadpool(u.przekaznik_zwrot, bilet, z)
    except BladAi as e:
        raise HTTPException(e.status, e.komunikat) from None


@router.delete("/{dostawca}/logowanie", status_code=204)
def anuluj(dostawca: str, u: Usluga, konto: Konto = None):
    _wywolaj(u.anuluj, dostawca, konto)


@router.delete("/{dostawca}", response_model=KontoAi)
def wyloguj(dostawca: str, u: Usluga, konto: Konto = None, usun: bool = False):
    """Wylogowanie przez program dostawcy. Z `usun=true` konto znika też z listy."""
    return _wywolaj(u.wyloguj, dostawca, konto, usun)


# --- zgoda w aplikacji (A1): karty, które czekają, i te same trzy przyciski co w Slacku ------------------------------
class Rozstrzygniecie(BaseModel):
    ok: bool
    stan: str
    tekst: str
    szkic: SzkicApi | None


class Poprawka(BaseModel):
    uwaga: str = Field(min_length=1, max_length=2000)
    # Rozmowa z okna i numer wiadomości z tą uwagą: w jej historii liczy się potem sama uwaga (slowa_rozmow.py).
    zlecenie: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    wiadomosc: int | None = Field(default=None, ge=0)


class WynikPoprawki(BaseModel):
    rozstrzygniecie: Rozstrzygniecie
    # Szkic z aplikacji: nowa odpowiedź Kamila od razu. Szkic ze Slacka: Kamil poprawia w tamtym wątku (None).
    zlecenie: WynikZlecenia | None = None


def _zgoda_z_tego_komputera(request: Request) -> None:
    """Zatwierdzić może tylko człowiek przy tym komputerze, w oknie aplikacji (nie strona z internetu, nie serwer)."""
    _tylko_u_siebie()
    origin = request.headers.get("origin")
    if origin is not None and (urlsplit(origin).hostname or "").lower() not in LOKALNE:
        raise HTTPException(403, tu("Szkice zatwierdzasz w aplikacji OpenKamil na tym komputerze albo w Slacku."))


@router.post("/zadania/{id_}/zatrzymaj", response_model=WynikZadania, dependencies=[Depends(_zgoda_z_tego_komputera)])
def zadanie_zatrzymaj(id_: int):
    """„Zatrzymaj”: Kamil przestaje od razu, także w połowie pracy, a powiązane stałe zadanie też staje."""
    from openkamil import zakres_przyciski
    from openkamil.pamiec import WLASCICIEL

    ok, tekst = zakres_przyciski.zatrzymaj(id_, WLASCICIEL)
    return WynikZadania(ok=ok, tekst=tekst)


@router.post("/zadania/{id_}/zmien", response_model=WynikZadania, dependencies=[Depends(_zgoda_z_tego_komputera)])
def zadanie_zmien(id_: int, z: ZmianaZadania):
    """„Zmień”: słowa człowieka jako zlecenie, które aplikacja wysyła dalej w tej samej rozmowie."""
    from openkamil import zakres_przyciski

    polecenie, powod = zakres_przyciski.zmien_w_aplikacji(id_, z.uwaga)
    return WynikZadania(ok=not powod, tekst=powod, polecenie=polecenie or None)


def _rozstrzygniecie(r) -> Rozstrzygniecie:
    return Rozstrzygniecie(ok=r.ok, stan=r.stan, tekst=r.tekst, szkic=_szkic_api(r.szkic) if r.szkic else None)


def _klient_slacka():
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer

    return centrala().klient() or menedzer().klient()


def _po_kliknieciu(id_: int, r, uwaga: str | None = None) -> None:
    """Szkic ze Slacka rozstrzygnięty w aplikacji: karta w wątku traci przyciski (tylko po kliknięciu, które
    rozstrzygnęło; kolejne nie zmieniają już karty)."""
    from openkamil.kanaly.slack import odswiez_karte, wygrany
    from openkamil.pamiec import WLASCICIEL

    if not wygrany(r):
        return
    try:
        from openkamil import kopie_karty
        from openkamil.kanaly import karty_tekstowe, teams

        odswiez_karte(_klient_slacka(), id_, WLASCICIEL, uwaga)
        teams.odswiez_karte(id_, WLASCICIEL, uwaga)  # szkic z Teams: karta tam
        karty_tekstowe.odswiez_karte(id_, WLASCICIEL, uwaga)  # szkic z Telegrama albo Discorda
        kopie_karty.zgas_reszte(id_, WLASCICIEL, uwaga)
    except Exception:  # noqa: BLE001  (karta w komunikatorze to dodatek; decyzja już zapisana)
        import logging

        logging.getLogger(__name__).warning("nie odświeżono karty zgody w Slacku", exc_info=True)


@router.get("/szkice", response_model=list[SzkicApi], dependencies=[Depends(_tylko_u_siebie)])
def szkice_czekajace():
    """Wszystkie szkice, które czekają na właściciela tego komputera, skądkolwiek są. Ekran główny mówi tylko o tych,
    których człowiek nie ma w komunikatorze (`w_komunikatorze`)."""
    from openkamil import szkice
    from openkamil.pamiec import WLASCICIEL

    return [_szkic_api(sz) for sz in szkice.czekajace(WLASCICIEL)]


class PropozycjeApi(BaseModel):
    czekaja: list[SzkicApi] = Field(description="karty, na które człowiek jeszcze nie odpowiedział")
    pominiete: list[SzkicApi] = Field(description="odrzucone i wygasłe, które nadal da się ustawić")


@router.get("/propozycje", response_model=PropozycjeApi, dependencies=[Depends(_tylko_u_siebie)])
def propozycje_kamila():
    """„Propozycje Kamila” w „Zaplanowanych”: stałe zadania i przypomnienia, które zaproponował sam."""
    from openkamil import propozycje

    czekaja, pominiete = propozycje.lista()
    return PropozycjeApi(czekaja=[_szkic_api(x) for x in czekaja], pominiete=[_szkic_api(x) for x in pominiete])


@router.post("/propozycje/{id_}/pokaz", response_model=SzkicApi, dependencies=[Depends(_zgoda_z_tego_komputera)])
def propozycja_znowu(id_: int):
    """„Pokaż jeszcze raz”: nowa karta z tą samą treścią. Nic nie ustawia, zgoda jest na karcie."""
    from openkamil import propozycje
    from openkamil.jezyk_okna import OKNO_PO_ANGIELSKU, wersja, z_bledu
    from openkamil.pamiec import BladPamieci

    try:
        return _szkic_api(propozycje.pokaz_znowu(id_))
    except BladPamieci as e:
        raise HTTPException(409, wersja(z_bledu(e), OKNO_PO_ANGIELSKU.get())) from None


@router.get("/szkice/{id_}", response_model=SzkicApi, dependencies=[Depends(_tylko_u_siebie)])
def szkic_jeden(id_: int):
    """Stan jednego szkicu (np. karta w czacie aplikacji, gdy szkic rozstrzygnięto w Slacku)."""
    from openkamil import szkice
    from openkamil.pamiec import WLASCICIEL

    sz = szkice.szkic(id_)
    if sz is None or WLASCICIEL not in (sz.kto, sz.osoba):
        raise HTTPException(404, szkice.nie_ma(id_, WLASCICIEL) if sz is None else szkice.NIE_MA)
    return _szkic_api(sz)


@router.post("/szkice/{id_}/zatwierdz", response_model=Rozstrzygniecie, dependencies=[Depends(_zgoda_z_tego_komputera)])
async def szkic_zatwierdz(id_: int, wybor: str | None = None):
    from openkamil import szkice
    from openkamil.pamiec import WLASCICIEL

    r = await run_in_threadpool(partial(szkice.zatwierdz, id_, WLASCICIEL, wybor=wybor))
    await run_in_threadpool(_po_kliknieciu, id_, r)
    return _rozstrzygniecie(r)


@router.post("/szkice/{id_}/odrzuc", response_model=Rozstrzygniecie, dependencies=[Depends(_zgoda_z_tego_komputera)])
async def szkic_odrzuc(id_: int):
    from openkamil import szkice
    from openkamil.pamiec import WLASCICIEL

    r = await run_in_threadpool(szkice.odrzuc, id_, WLASCICIEL)
    await run_in_threadpool(_po_kliknieciu, id_, r)
    return _rozstrzygniecie(r)


@router.post("/szkice/{id_}/popraw", response_model=WynikPoprawki, dependencies=[Depends(_zgoda_z_tego_komputera)])
async def szkic_popraw(id_: int, p: Poprawka, u: Usluga):
    """„Popraw”: szkic odrzucony z uwagą, a uwaga to nowe zadanie (w aplikacji od razu, przy szkicu ze Slacka
    w tamtym wątku)."""
    from openkamil import slowa_rozmow, szkice, zgoda
    from openkamil.pamiec import WLASCICIEL

    r = await run_in_threadpool(szkice.odrzuc, id_, WLASCICIEL, p.uwaga)
    wynik = WynikPoprawki(rozstrzygniecie=_rozstrzygniecie(r))
    if not r.ok or r.szkic is None:
        return wynik
    sz = r.szkic
    if p.zlecenie:
        await run_in_threadpool(slowa_rozmow.oznacz, p.zlecenie, p.wiadomosc, p.uwaga, p.uwaga.strip())
    await run_in_threadpool(_po_kliknieciu, id_, r, p.uwaga)
    polecenie = zgoda.polecenie_poprawki(sz, p.uwaga)
    if sz.kanal == "slack" and sz.rozmowa and sz.watek:
        await run_in_threadpool(_popraw_w_slacku, sz, polecenie, p.uwaga)
        return wynik
    from openkamil.wykonawca import wykonaj_tekst

    w = await run_in_threadpool(
        partial(wykonaj_tekst, skad=tu("okno aplikacji OpenKamil"), slowa=(p.uwaga.strip(),)),
        polecenie,
        "",
        None,
        u,
        ustawienia().katalog_danych / "praca",
    )
    przerwanie.okno_nie_wroci(w)  # poprawka nie jest zwykłą wiadomością w rozmowie
    wynik.zlecenie = WynikZlecenia(tekst=w.tekst, dostawca=w.dostawca, ok=w.ok, szkice=_szkice_api(w.szkice))
    return wynik


def _popraw_w_slacku(sz, polecenie: str, uwaga: str) -> None:
    from openkamil import po_zgodzie
    from openkamil.kanaly import slack_rozmowa
    from openkamil.kanaly.slack import SlackKanal
    from openkamil.kanaly.slack_centrala import centrala
    from openkamil.kanaly.slack_lokalny import menedzer
    from openkamil.rozmowa.model import Miejsce
    from openkamil.rozmowa.obsluga import Rozmowa

    c, ml = centrala(), menedzer()
    klient, wykonawca, zespol = (
        (c.klient(), c.wykonawca, c.zespol()) if c.klient() is not None else (ml.klient(), ml.wykonawca, ml.zespol())
    )
    if klient is None:
        return
    # Zlecającym jest ta sama osoba, która zleciła szkic (slack:T:U), żeby wynik i bramka zespołu działały jak zawsze.
    osoba = sz.kto.rsplit(":", 1)[1] if sz.kto.startswith("slack:") else (c.wlasciciel() or "")
    m = Miejsce("slack", zespol or "", sz.rozmowa, sz.watek)
    czyja = po_zgodzie.do_poprawki(sz, slack_rozmowa.prywatna(sz.rozmowa))
    Rozmowa(SlackKanal(klient), wykonawca).popraw(m, osoba, polecenie, uwaga, **czyja)


# --- Udostępnione zespołowi (Kamil–Kamil) -----------------------------------------------------------------------------
class ZrodloPuli(BaseModel):
    id: str | None = None
    rodzaj: Literal["folder", "pliki_kamila", "pamiec"]
    tryb: Literal["bez_pytania", "za_zgoda", "nigdy"] = "za_zgoda"
    sciezka: str | None = None
    typy: list[str] | None = None  # None: wszystkie rodzaje plików
    nazwa: str | None = None  # tylko w odpowiedzi
    ile: int | None = None  # tylko w odpowiedzi: ile rzeczy z tego źródła jest teraz w puli


class UstawieniaPuli(BaseModel):
    opis: str = Field(default="", max_length=200)
    zrodla: list[ZrodloPuli] = Field(default_factory=list, max_length=30)
    wykluczone: list[str] = Field(default_factory=list, max_length=5000)


class StanPuli(UstawieniaPuli):
    """Ekran „Udostępnione zespołowi”: ustawienia, rodzaje plików do wyboru i czy Kamile zespołu są dostępne."""

    typy: dict[str, str]  # rodzaj -> nazwa do pokazania (PDF, Word…)
    dostepne: bool  # Kamil jest w Slacku przyciskiem, więc inne Kamile mogą o coś poprosić


class RzeczWPuli(BaseModel):
    id: str
    zrodlo: str
    rodzaj: str
    nazwa: str
    tryb: str
    rozmiar: int
    wykluczona: bool


class WpisDziennikaPuli(BaseModel):
    czas: str
    kto: str
    nazwa: str
    elementy: list[dict]
    po_co: str
    jak: str


class Wykluczenie(BaseModel):
    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    wyklucz: bool = True


def _stan_puli() -> StanPuli:
    from collections import Counter

    from openkamil import kamile
    from openkamil.wspolne import NAZWY_TYPOW, pula

    p = pula()
    u = p.ustawienia()
    ile = Counter(e.zrodlo for e in p.elementy())
    zrodla = [ZrodloPuli(**z.__dict__, nazwa=z.nazwa, ile=ile.get(z.id, 0)) for z in p.zrodla()]
    return StanPuli(
        opis=u.get("opis") or "",
        zrodla=zrodla,
        wykluczone=u.get("wykluczone") or [],
        typy=NAZWY_TYPOW,
        dostepne=kamile.wlaczone(),
    )


def _oglos_pule() -> None:
    """Nowy opis puli do centrali (inne Kamile widzą go w katalogu zespołu)."""
    import threading

    from openkamil.kanaly.slack_centrala import centrala

    threading.Thread(target=centrala().oglos_pule, daemon=True).start()


@router.get("/wspolne", response_model=StanPuli, dependencies=[Depends(_tylko_okno_aplikacji)])
def wspolne_stan():
    """Co Kamil tego komputera oddaje Kamilom innych osób z firmy i na jakich zasadach."""
    return _stan_puli()


@router.put("/wspolne", response_model=StanPuli, dependencies=[Depends(_tylko_okno_aplikacji)])
def wspolne_zapisz(u: UstawieniaPuli):
    """Zmiana działa od razu, także dla próśb, które już czekają."""
    from openkamil.wspolne import BladPuli, pula

    zrodla = [z.model_dump(exclude={"nazwa", "ile", "id"}, exclude_none=True) for z in u.zrodla]
    try:
        pula().zapisz({"opis": u.opis, "zrodla": zrodla, "wykluczone": u.wykluczone})
    except BladPuli as e:
        raise HTTPException(400, str(e)) from e
    _oglos_pule()
    return _stan_puli()


@router.get("/wspolne/podglad", response_model=list[RzeczWPuli], dependencies=[Depends(_tylko_okno_aplikacji)])
def wspolne_podglad(szukaj: Annotated[str | None, Query(max_length=200)] = None):
    """„Co zobaczą Kamile zespołu”: rzeczy z puli (także wykluczone, żeby dało się je przywrócić)."""
    from openkamil.wspolne import pasuje, pula

    p = pula()
    wykluczone = set(p.ustawienia().get("wykluczone") or [])
    wynik = []
    for e in p.elementy(z_wykluczonymi=True):
        if szukaj and not pasuje(szukaj, e.nazwa, e.tekst or ""):
            continue
        wynik.append(
            RzeczWPuli(
                id=e.id,
                zrodlo=e.zrodlo,
                rodzaj=e.rodzaj,
                nazwa=e.nazwa,
                tryb=e.tryb,
                rozmiar=e.rozmiar,
                wykluczona=e.id in wykluczone,
            )
        )
        if len(wynik) >= 500:
            break
    return wynik


@router.post("/wspolne/wyklucz", response_model=StanPuli, dependencies=[Depends(_tylko_okno_aplikacji)])
def wspolne_wyklucz(w: Wykluczenie):
    from openkamil.wspolne import pula

    pula().wyklucz(w.id, w.wyklucz)
    return _stan_puli()


@router.get("/wspolne/dziennik", response_model=list[WpisDziennikaPuli], dependencies=[Depends(_tylko_okno_aplikacji)])
def wspolne_dziennik():
    """„Co wzięły Kamile zespołu”: kto, co, kiedy i po co (z puli bez pytania i po zgodzie)."""
    from openkamil.wspolne import pula

    return pula().dziennik()


# --- „Na co Kamil ma zgodę” (zgody.py): zgody stałe, przycisk „Cofnij” i dziennik „bez pytania” -----------------------
class ZgodaApi(BaseModel):
    id: int
    kto: str
    osoba: str  # „Ty” albo imię z zespołu; bez imienia identyfikator
    rodzaj: str
    opis: str
    odbiorcy: list[str]
    zrodlo: Literal["slowa", "przycisk", "rutyna", "pamiec"]  # „pamiec”: prośba „zawsze pytaj” z dawnego wpisu
    cytat: str | None
    rutyna: str | None
    utworzono: str
    wazna_do: str | None
    cofnieto: str | None


class CzekajacaWysylka(BaseModel):
    id: int  # numer w Zaplanowanych
    co: str  # co i do kogo, już w języku okna
    kiedy: str


class CofnietaZgoda(ZgodaApi):
    czekaja: list[CzekajacaWysylka] = []  # co mimo cofnięcia dalej wyjdzie samo o swojej porze


class WpisBezPytania(BaseModel):
    id: int
    kto: str
    osoba: str
    rodzaj: str
    tytul: str
    odbiorcy: list[str]
    powod: str
    zgoda: int | None
    rutyna: str | None
    kiedy: str


class StanZgod(BaseModel):
    zgody: list[ZgodaApi]
    podsumowanie: str | None = Field(None, description="co Kamil zrobił bez pytania w ostatnich 7 dniach")


def _osoby_zgod() -> Callable[[str], str]:
    """Kto to jest, po ludzku: właściciel to „Ty”, osoby z zespołu po imieniu."""
    from openkamil.pamiec import WLASCICIEL
    from openkamil.zespol import zespol

    nazwy: dict[str, str] = {WLASCICIEL: "Ty"}
    try:
        for o in zespol().osoby():
            klucz = f"{o['kanal']}:{o['zespol']}:{o['id']}"
            nazwy[klucz] = "Ty" if o.get("rola") == "wlasciciel" else o.get("nazwa") or o["id"]
    except Exception:  # noqa: BLE001  (bez imion lista i tak działa)
        import logging

        logging.getLogger(__name__).debug("imiona osób do zgód", exc_info=True)
    return lambda kto: nazwy.get(kto) or kto.rsplit(":", 1)[-1]


def _zgoda_api(z, osoba: Callable[[str], str]) -> ZgodaApi:
    return ZgodaApi(
        id=z.id,
        kto=z.kto,
        osoba=osoba(z.kto),
        rodzaj=z.rodzaj,
        opis=z.opis,
        odbiorcy=list(z.odbiorcy),
        zrodlo=z.zrodlo,
        cytat=z.cytat,
        rutyna=z.rutyna,
        utworzono=z.utworzono.isoformat(),
        wazna_do=z.wazna_do.isoformat() if z.wazna_do else None,
        cofnieto=z.cofnieto.isoformat() if z.cofnieto else None,
    )


def _czyje_zgody() -> frozenset[str] | None:
    """Aplikacja na komputerze pokazuje właścicielowi zgody wszystkich osób. Na serwerze pracuje zespół i każdy ma swoje:
    panel właściciela widzi i cofa tylko jego własne, a reszta osób robi to w rozmowie z Kamilem."""
    from openkamil import zgody

    return zgody.klucze_wlasciciela() if ustawienia().serwer_osoby else None


def _prosby(czyje: frozenset[str] | None) -> list:
    from openkamil import zasada_pytania
    from openkamil.pamiec import WLASCICIEL

    return zasada_pytania.lista(None) if czyje is None else zasada_pytania.jej(WLASCICIEL)


@router.get("/zgody", response_model=StanZgod, dependencies=[Depends(_tylko_u_siebie)])
def zgody_stan(cofniete: bool = False):
    """„Na co Kamil ma zgodę”: zgody stałe (`_czyje_zgody`) i podsumowanie tygodnia."""
    from openkamil import zgoda_lista, zgody

    osoba, czyje = _osoby_zgod(), _czyje_zgody()
    lista = zgody.lista(czyje, z_cofnietymi=cofniete)
    if not cofniete:  # „zawsze pytaj mnie przed…” to nie zgoda, ale tu się ją widzi i cofa
        lista = sorted([*lista, *_prosby(czyje)], key=lambda z: -z.id)
    return StanZgod(
        zgody=[_zgoda_api(z, osoba) for z in [*reversed(zgoda_lista.na_ekran(czyje)), *lista]],
        podsumowanie=zgody.podsumowanie(czyje),
    )


def _czekaja(cofniete: list, en: bool) -> list[CzekajacaWysylka]:
    """Zatwierdzone wcześniej wiadomości właściciela, których dotyczyły te zgody. Cudzych wysyłek okno tu nie pokazuje."""
    from openkamil import zgoda_a_czekajace, zgody
    from openkamil.jezyk_okna import wersja

    moje = [z for z in cofniete if zgody._jest_wlascicielem(z.kto)]
    return [
        CzekajacaWysylka(id=c.id, co=wersja(c.co, en), kiedy=c.o.isoformat()) for c in zgoda_a_czekajace.czekajace(moje)
    ]


@router.post("/zgody/{id_}/cofnij", response_model=CofnietaZgoda, dependencies=[Depends(_zgoda_z_tego_komputera)])
def zgody_cofnij(id_: int, accept_language: Annotated[str, Header(alias="Accept-Language")] = ""):
    """Przycisk „Cofnij”: od tej chwili to działanie znowu idzie przez kartę. Klika właściciel konta. W odpowiedzi także
    to, co zaplanowano wcześniej i co dalej wyjdzie samo."""
    from openkamil import zgoda_lista, zgody
    from openkamil.jezyk_okna import wersja
    from openkamil.pamiec import WLASCICIEL

    en = accept_language.strip().lower() == "en"
    if id_ < 0:  # decyzja o pytaniu (zgoda_lista.na_ekran)
        if (zdjeta := zgoda_lista.cofnij(-id_, _czyje_zgody())) is None:
            raise HTTPException(404, "Nie ma takiej zgody.")
        czekaja = [
            CzekajacaWysylka(id=c.id, co=wersja(c.co, en), kiedy=c.o.isoformat()) for c in zgoda_lista.czekaja(-id_)
        ]
        return CofnietaZgoda(**_zgoda_api(zdjeta, _osoby_zgod()).model_dump(), czekaja=czekaja)
    z, czyje = zgody.zgoda(id_), _czyje_zgody()
    if z is None or (czyje is not None and z.kto not in czyje and id_ not in {x.id for x in _prosby(czyje)}):
        raise HTTPException(404, "Nie ma takiej zgody.")
    zgody.cofnij(id_, WLASCICIEL, wlasciciel=True)  # drugi klik: zgoda już cofnięta, wynik ten sam
    z = zgody.zgoda(id_)
    return CofnietaZgoda(
        **_zgoda_api(z, _osoby_zgod()).model_dump(), czekaja=_czekaja([z], accept_language.strip().lower() == "en")
    )


class SwobodaApi(BaseModel):
    """Ustawienia „bez pytania” właściciela: mail, wiadomości prywatne (Slack, Teams), wpisy na kanałach."""

    mail: bool = False
    wiadomosci: bool = False
    wpisy: bool = False


class SwobodaPoZmianie(SwobodaApi):
    czekaja: list[CzekajacaWysylka] = []


@router.get("/zgody/swoboda", response_model=SwobodaApi, dependencies=[Depends(_tylko_u_siebie)])
def zgody_swoboda():
    """Co Kamil wysyła bez karty z ustawienia właściciela. Usuwanie i płatności pytają zawsze, tu ich nie ma."""
    from openkamil import zgody

    return SwobodaApi(**zgody.swoboda())


@router.put("/zgody/swoboda", response_model=SwobodaPoZmianie, dependencies=[Depends(_zgoda_z_tego_komputera)])
def zgody_swoboda_zapisz(u: SwobodaApi, accept_language: Annotated[str, Header(alias="Accept-Language")] = ""):
    """Zapis przełączników. Włączony: zgoda stała na ten rodzaj do każdego odbiorcy (z listy „Na co Kamil ma zgodę”,
    z przyciskiem „Cofnij”). Wyłączony: cofa ją, od teraz Kamil znowu pyta kartą."""
    from openkamil import zgody

    byly = zgody.lista(zgody.SWOBODA_KTO)
    for nazwa, wl in u.model_dump().items():
        if zgody.swoboda()[nazwa] != wl:
            zgody.ustaw_swobode(nazwa, wl)
    zostaly = {z.id for z in zgody.lista(zgody.SWOBODA_KTO)}
    cofniete = [z for z in byly if z.id not in zostaly]
    return SwobodaPoZmianie(**zgody.swoboda(), czekaja=_czekaja(cofniete, accept_language.strip().lower() == "en"))


@router.get("/zgody/dziennik", response_model=list[WpisBezPytania], dependencies=[Depends(_tylko_u_siebie)])
def zgody_dziennik(dni: int = Query(30, ge=1, le=365)):
    """Co Kamil zrobił bez pytania: kiedy, komu, dlaczego bez karty i na podstawie której zgody."""
    from datetime import timedelta

    from openkamil import zgody

    osoba = _osoby_zgod()
    od = datetime.now(UTC) - timedelta(days=dni)
    return [
        WpisBezPytania(
            id=w.id,
            kto=w.kto,
            osoba=osoba(w.kto),
            rodzaj=w.rodzaj,
            tytul=w.tytul or "",
            odbiorcy=list(w.odbiorcy),
            powod=w.powod or "",
            zgoda=w.zgoda,
            rutyna=w.rutyna,
            kiedy=w.kiedy.isoformat(),
        )
        for w in zgody.dziennik(_czyje_zgody(), od, ile=500)
    ]


# --- poczta: skrzynki właściciela (P1) --------------------------------------------------------------------------------
class SkrzynkaApi(BaseModel):
    """Skrzynka bez hasła: hasło do aplikacji tylko wchodzi (NowaSkrzynka), nigdy nie wraca."""

    id: str
    adres: str
    nazwa: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    login: str
    tls: Literal["ssl", "starttls", "brak"]
    smtp_tls: Literal["ssl", "starttls", "brak"]
    podpis: str
    foldery: list[str] = []
    auth: Literal["haslo", "google", "microsoft"] = "haslo"
    firma: str = ""  # nazwa przeglądarki tej samej firmy; tylko przy kilku skrzynkach


class NowaSkrzynka(BaseModel):
    adres: str = Field(min_length=3, max_length=320)
    nazwa: str = Field("", max_length=120)
    imap_host: str = Field("", max_length=253, description="puste: Kamil sam znajduje serwery z adresu (odkryj.py)")
    imap_port: int = Field(993, ge=1, le=65535)
    smtp_host: str = Field("", max_length=253)
    smtp_port: int = Field(465, ge=1, le=65535)
    login: str = Field("", max_length=320)
    tls: Literal["ssl", "starttls", "brak"] = "ssl"
    smtp_tls: Literal["ssl", "starttls", "brak"] = "ssl"
    podpis: str = Field("", max_length=2000)
    haslo: str = Field(min_length=1, max_length=1000, repr=False)


KrokSkrzynki = Literal["zaloguj", "wlacz", "poczekaj"]


class StanSkrzynki(BaseModel):
    czyta: bool
    wysyla: bool
    krok: KrokSkrzynki | None = Field(description="co naprawi skrzynkę; None, gdy działa albo mówi to „blad”")
    blad: str | None = Field(None, description="dlaczego nie działa (prostymi słowami)")


def _blad_skrzynki(e: Exception) -> HTTPException:
    """Zdanie dla Kamila i człowieka plus nagłówek X-Krok, po którym okno mówi w swoim języku, co zrobić."""
    krok = getattr(e, "krok", None)
    return HTTPException(400, str(e), headers={"X-Krok": krok} if krok else None)


async def _nowe_konto(dane: NowaSkrzynka, nazwa: str = ""):
    """Skrzynka z formularza. Bez podanych serwerów Kamil znajduje je sam, więc człowiek wpisuje tylko adres i hasło."""
    from openkamil.poczta import konta, odkryj

    adres = dane.adres.strip()
    imap_host, smtp_host = dane.imap_host.strip().lower(), dane.smtp_host.strip().lower()
    s = odkryj.Serwery(imap_host, dane.imap_port, dane.tls, smtp_host, dane.smtp_port, dane.smtp_tls)
    if not (imap_host and smtp_host):
        s = await run_in_threadpool(odkryj.serwery, adres)
    if ustawienia().nasz_hosting:  # tylko u nas stoi zapora, o której mówi to sprawdzenie
        await run_in_threadpool(odkryj.sprawdz_z_serwera, s)
    return konta.Konto(
        id=konta.nowe_id(adres),
        adres=adres,
        nazwa=dane.nazwa.strip() or nazwa,
        imap_host=s.imap_host,
        imap_port=s.imap_port,
        smtp_host=s.smtp_host,
        smtp_port=s.smtp_port,
        login=dane.login.strip() or adres,
        tls=s.tls,
        smtp_tls=s.smtp_tls,
        podpis=dane.podpis.strip(),
    )


def _skrzynka_api(k, foldery: list[str] | None = None) -> SkrzynkaApi:
    return SkrzynkaApi(
        id=k.id,
        adres=k.adres,
        nazwa=k.nazwa,
        imap_host=k.imap_host,
        imap_port=k.imap_port,
        smtp_host=k.smtp_host,
        smtp_port=k.smtp_port,
        login=k.login,
        tls=k.tls,
        smtp_tls=k.tls_smtp,
        podpis=k.podpis,
        foldery=foldery or [],
        auth=k.auth,
    )


@router.get("/poczta", response_model=list[SkrzynkaApi], dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_lista():
    from openkamil.poczta import konta, ktora

    return [_skrzynka_api(k).model_copy(update={"firma": ktora.firma(k.adres)}) for k in konta.lista()]


@router.post("/poczta", response_model=SkrzynkaApi, dependencies=[Depends(_tylko_okno_aplikacji)])
async def poczta_dodaj(dane: NowaSkrzynka):
    """Najpierw logowanie na serwer (złe hasło wychodzi od razu), dopiero potem zapis z zaszyfrowanym hasłem."""
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import imap, konta

    try:
        k = await _nowe_konto(dane)
        foldery = await run_in_threadpool(imap.sprawdz_polaczenie, k, dane.haslo)
        k = konta.dodaj(k, dane.haslo)
    except BladPamieci as e:
        raise _blad_skrzynki(e) from None
    return _skrzynka_api(k, [f.nazwa for f in foldery])


@router.get("/poczta/{id_}/stan", response_model=StanSkrzynki, dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_stan(id_: Annotated[str, Path(max_length=80)]):
    """Czy skrzynka teraz naprawdę działa: logowanie do odbioru i do wysyłki, bez czytania i wysyłania maili."""
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import imap, konta, smtp

    k = next((x for x in konta.lista() if x.id == id_), None)
    if k is None:
        raise HTTPException(404, "Nie ma takiej skrzynki.")
    try:
        with imap.Skrzynka(k, czas=15):
            pass
    except BladPamieci as e:
        return StanSkrzynki(czyta=False, wysyla=False, krok=getattr(e, "krok", None), blad=str(e))
    try:
        smtp.sprawdz_wysylke(k)
    except BladPamieci as e:
        return StanSkrzynki(czyta=True, wysyla=False, krok=getattr(e, "krok", None), blad=str(e))
    return StanSkrzynki(czyta=True, wysyla=True, krok=None)


class Rozlaczone(BaseModel):
    """Rzecz, która była połączona i przestała działać. `cel` idzie z powrotem w „Napraw”."""

    cel: str
    nazwa: str
    opis: str


class CelNaprawy(BaseModel):
    cel: str = Field(max_length=200)


class WynikProby(BaseModel):
    """`dziala`: naprawione bez człowieka. `tekst`: co się dzieje, gdy nowe logowanie nic nie da. Inaczej okno otwiera
    logowanie do tej rzeczy."""

    dziala: bool
    tekst: str | None = None


@router.get("/naprawy", response_model=list[Rozlaczone], dependencies=[Depends(_tylko_okno_aplikacji)])
def lista_napraw():
    """Co się rozłączyło: konto AI, komunikatory, poczta, aplikacje. Bez pytania dostawców, więc okno może pytać często."""
    from openkamil import naprawy

    return [Rozlaczone(cel=s.cel, nazwa=s.nazwa, opis=s.opis) for s in naprawy.stany()]


@router.post("/naprawy", response_model=WynikProby, dependencies=[Depends(_tylko_okno_aplikacji)])
def sprobuj_naprawic(c: CelNaprawy):
    """„Napraw” w oknie aplikacji: najpierw próba bez człowieka."""
    from openkamil import naprawy

    dziala, tekst = naprawy.sprobuj(c.cel)
    return WynikProby(dziala=dziala, tekst=tekst)


class ZmianaSkrzynki(BaseModel):
    """Co człowiek zmienia przy podłączonej skrzynce bez ponownego logowania. None: bez zmian, puste: usuń."""

    podpis: str | None = Field(None, max_length=4000)
    nazwa: str | None = Field(None, max_length=120)
    domyslna: Literal[True] | None = Field(None, description="z niej wychodzą i na nią przychodzą wyniki stałych zadań")


@router.patch("/poczta/{id_}", response_model=SkrzynkaApi, dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_zmien(id_: Annotated[str, Path(max_length=80)], dane: ZmianaSkrzynki):
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import konta, ktora

    if not any(k.id == id_ for k in konta.lista()):
        raise HTTPException(404, "Nie ma takiej skrzynki.")
    try:
        k = konta.zmien(id_, podpis=dane.podpis, nazwa=dane.nazwa, domyslna=bool(dane.domyslna))
    except BladPamieci as e:
        raise HTTPException(400, str(e)) from None
    return _skrzynka_api(k).model_copy(update={"firma": ktora.firma(k.adres)})


class ZnalezionyPodpis(BaseModel):
    podpis: str = Field(description="pusty: pod wysłanymi mailami nic się nie powtarza")


@router.get("/poczta/{id_}/podpis", response_model=ZnalezionyPodpis, dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_znajdz_podpis(id_: Annotated[str, Path(max_length=80)]):
    """Podpis, który właściciel ma już pod swoimi mailami. Tylko propozycja do pola: niczego nie zapisuje."""
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import konta, porzadek

    k = next((x for x in konta.lista() if x.id == id_), None)
    if k is None:
        raise HTTPException(404, "Nie ma takiej skrzynki.")
    try:
        return ZnalezionyPodpis(podpis=porzadek.styl(k).podpis)
    except konta.BladSkrzynki as e:
        raise _blad_skrzynki(e) from None
    except porzadek.BrakWyslanych:
        return ZnalezionyPodpis(podpis="")
    except BladPamieci as e:
        raise HTTPException(400, str(e)) from None


@router.delete("/poczta/{id_}", dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_usun(id_: Annotated[str, Path(max_length=80)]):
    from openkamil.pamiec import WLASCICIEL
    from openkamil.poczta import konta

    if not konta.usun(id_, WLASCICIEL):
        raise HTTPException(404, "Nie ma takiej skrzynki.")
    return {"ok": True}


# --- kalendarz właściciela z adresu iCal (kalendarz_adres.py); na Macu jest zamiast tego program Kalendarz -------------
class KalendarzApi(BaseModel):
    id: str
    nazwa: str
    usluga: Literal["google", "outlook", "icloud", "inny"]


class KalendarzeApi(BaseModel):
    dostepny: bool = Field(description="False: na tym komputerze Kamil czyta program Kalendarz, nie ma czego podłączać")
    kalendarze: list[KalendarzApi]


class NowyKalendarz(BaseModel):
    adres: str = Field(min_length=1, max_length=2000, description="tajny adres iCal; nigdy nie wraca do okna")
    strefa: str = Field("", max_length=60, description="strefa czasowa przeglądarki, gdy kalendarz nie podaje swojej")


@router.get("/kalendarz", response_model=KalendarzeApi, dependencies=[Depends(_tylko_okno_aplikacji)])
def kalendarze_wlasciciela():
    from openkamil import kalendarz_adres
    from openkamil.pamiec import WLASCICIEL

    dostepny = kalendarz_adres.dostepny()
    return {"dostepny": dostepny, "kalendarze": kalendarz_adres.lista(WLASCICIEL) if dostepny else []}


@router.post("/kalendarz", response_model=KalendarzApi, dependencies=[Depends(_tylko_okno_aplikacji)])
def kalendarz_podlacz(dane: NowyKalendarz):
    from openkamil import ical, kalendarz_adres
    from openkamil.pamiec import WLASCICIEL, BladPamieci

    try:
        return kalendarz_adres.podlacz(WLASCICIEL, dane.adres, dane.strefa if ical.strefa(dane.strefa) else "")
    except BladPamieci as e:
        raise HTTPException(400, str(e)) from None


@router.delete("/kalendarz/{kalendarz}", dependencies=[Depends(_tylko_okno_aplikacji)])
def kalendarz_odlacz(kalendarz: Annotated[str, Path(max_length=80)]):
    from openkamil import kalendarz_adres
    from openkamil.pamiec import WLASCICIEL

    if not kalendarz_adres.odlacz(WLASCICIEL, kalendarz):
        raise HTTPException(404, "Nie ma takiego kalendarza.")
    return {"ok": True}


# --- e-mail jako kanał Kamila: piszesz do niego mailem, odpisuje w wątku -----------------------------------------------
class PominieteEmail(BaseModel):
    obcy: int = Field(description="maile od adresów spoza listy")
    niepotwierdzony: int = Field(description="maile z listy, których nadawcy serwer nie potwierdził (możliwa podróbka)")
    automat: int = Field(description="odbicia, autorespondery i listy mailingowe")
    za_duzo: int = Field(description="maile ponad limit zleceń na godzinę od jednej osoby")
    za_duzy: int = Field(default=0, description="maile za duże, żeby je przeczytać (z załącznikami)")


class StanEmail(BaseModel):
    wlaczony: bool
    dziala: bool = Field(description="pętla czytająca skrzynkę Kamila działa")
    adres_kamila: str | None = Field(description="adres, na który się pisze do Kamila (jego skrzynka)")
    wlasciciel: str | None = Field(description="adres właściciela: z niego Kamil przyjmuje zlecenia na swoim koncie AI")
    dozwoleni: list[str] = Field(description="dodatkowe adresy albo domeny (@firma.pl), które mogą pisać do Kamila")
    obcy: Literal["cisza", "info"]
    ufam_serwerowi: bool
    blad: str | None = Field(description="dlaczego Kamil nie czyta skrzynki albo nie odpisuje (prostymi słowami)")
    krok: KrokSkrzynki | None = Field(None, description="co naprawi skrzynkę; None: mówi to „blad”")
    czyta: bool = Field(
        True, description="False: „blad” dotyczy czytania; True: Kamil czyta, ale nie wysyła odpowiedzi"
    )
    sprawdzono: float | None = Field(description="kiedy ostatnio sprawdził skrzynkę (sekundy epoki)")
    rozmowy: int
    pominiete: PominieteEmail


class UstawieniaEmailApi(BaseModel):
    wlasciciel: str = Field(min_length=3, max_length=320)
    dozwoleni: list[str] = Field(default_factory=list, max_length=100)
    obcy: Literal["cisza", "info"] = "cisza"
    ufam_serwerowi: bool = False


def _stan_email() -> StanEmail:
    from openkamil.kanaly.email_kanal import email_kanal

    return StanEmail(**email_kanal().stan())


@router.get("/email", response_model=StanEmail, dependencies=[Depends(_tylko_okno_aplikacji)])
def email_stan():
    return _stan_email()


@router.post("/email/skrzynka", response_model=StanEmail, dependencies=[Depends(_tylko_okno_aplikacji)])
async def email_skrzynka(dane: NowaSkrzynka):
    """Własna skrzynka Kamila (osobny adres, nie Twoja poczta). Najpierw logowanie na serwer, potem zapis."""
    from openkamil.kanaly.email_kanal import email_kanal
    from openkamil.pamiec import BladPamieci

    try:
        k = await _nowe_konto(dane, "Kamil")
        await run_in_threadpool(email_kanal().podlacz_skrzynke, k, dane.haslo)
    except BladPamieci as e:
        raise _blad_skrzynki(e) from None
    return _stan_email()


@router.put("/email", response_model=StanEmail, dependencies=[Depends(_tylko_okno_aplikacji)])
def email_zapisz(dane: UstawieniaEmailApi):
    """Włącza kanał z tym właścicielem i listą. Od razu działa, bez restartu."""
    from openkamil.kanaly.email_kanal import email_kanal
    from openkamil.pamiec import BladPamieci

    try:
        email_kanal().zapisz_ustawienia(
            wlasciciel=dane.wlasciciel, dozwoleni=dane.dozwoleni, obcy=dane.obcy, ufam_serwerowi=dane.ufam_serwerowi
        )
    except BladPamieci as e:
        raise HTTPException(400, str(e)) from None
    return _stan_email()


@router.post("/email/wylacz", response_model=StanEmail, dependencies=[Depends(_tylko_okno_aplikacji)])
def email_wylacz():
    """Kamil przestaje czytać swoją skrzynkę (skrzynka i lista zostają)."""
    from openkamil.kanaly.email_kanal import email_kanal

    email_kanal().wylacz()
    return _stan_email()


@router.delete("/email/skrzynka", response_model=StanEmail, dependencies=[Depends(_tylko_okno_aplikacji)])
def email_usun_skrzynke():
    """Wyłącza kanał i usuwa z aplikacji skrzynkę Kamila (hasło też). Maile na serwerze zostają."""
    from openkamil.kanaly.email_kanal import email_kanal
    from openkamil.poczta import konta

    kanal = email_kanal()
    kanal.wylacz()
    if (k := kanal.konto()) is not None:
        konta.usun(k.id)
    return _stan_email()


# --- poczta w przeglądarce Kamila: logowanie jak zwykle, bez hasła do aplikacji -----------------------------------
def _przegladarka_kamila() -> bool:
    from openkamil.przegladarka import narzedzia_przegladarki as np

    return np.czlowiek_przejmie()


class PocztaWPrzegladarce(BaseModel):
    usluga: Literal["gmail", "outlook"]
    nazwa: str
    adres: str | None
    strona: str
    kiedy: str


class StanPocztyWPrzegladarce(BaseModel):
    dostepna: bool = Field(description="człowiek może się zalogować w przeglądarce Kamila (aplikacja albo serwer)")
    zalogowane: list[PocztaWPrzegladarce]


class LogowaniePoczty(BaseModel):
    zadanie: str = Field("", max_length=3000, description="zlecenie z czatu: po „Gotowe” Kamil je dokańcza")
    rozmowa: str = Field("", max_length=64, description="z której rozmowy: Kamil wróci do niej także bez okna")


class WynikLogowaniaPoczty(BaseModel):
    zalogowana: PocztaWPrzegladarce | None = Field(None, description="przeglądarka już była zalogowana")
    prosba: ProsbaApi | None = Field(None, description="kafelek „Przejmij przeglądarkę” z logowaniem")


@router.get(
    "/poczta/przegladarka", response_model=StanPocztyWPrzegladarce, dependencies=[Depends(_tylko_okno_aplikacji)]
)
def poczta_w_przegladarce():
    from openkamil.poczta import w_przegladarce

    return StanPocztyWPrzegladarce(dostepna=_przegladarka_kamila(), zalogowane=w_przegladarce.zalogowane())


@router.post(
    "/poczta/przegladarka/{usluga}",
    response_model=WynikLogowaniaPoczty,
    dependencies=[Depends(_tylko_okno_aplikacji)],
)
def poczta_zaloguj_w_przegladarce(usluga: Literal["gmail", "outlook"], dane: LogowaniePoczty | None = None):
    """„Zaloguj się do Gmaila / Outlooka”: poczta na karcie Kamila i kafelek przejęcia, gdy trzeba się zalogować."""
    from openkamil import jezyk_okna, prosby_okna
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import w_przegladarce
    from openkamil.przegladarka.cdp import BladCDP
    from openkamil.przegladarka.okno import BladPrzegladarki

    try:
        r = w_przegladarce.zacznij(usluga, (dane or LogowaniePoczty()).zadanie)
    except (BladPamieci, BladPrzegladarki, BladCDP) as e:
        raise HTTPException(503, str(e)) from None
    if r["prosba"] and dane is not None and dane.rozmowa:
        prosby_okna.logowanie_do_poczty(r["prosba"], dane.rozmowa, bool(jezyk_okna.OKNO_PO_ANGIELSKU.get()))
    return WynikLogowaniaPoczty(zalogowana=r["zalogowana"], prosba=_prosba_api(r["prosba"]) if r["prosba"] else None)


@router.delete("/poczta/przegladarka/{usluga}", dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_zapomnij_przegladarke(usluga: Literal["gmail", "outlook"]):
    from openkamil.poczta import w_przegladarce

    if not w_przegladarce.zapomnij(usluga):
        raise HTTPException(404, "Ta poczta nie jest zapisana jako zalogowana.")
    return {"ok": True}


# --- poczta: Gmail i Outlook przez OAuth (P3) -------------------------------------------------------------------------
class StartOauth(BaseModel):
    nazwa: str = Field("", max_length=120)
    podpis: str = Field("", max_length=2000)


@router.get("/poczta/oauth", dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_oauth_dostepni() -> dict[str, bool]:
    """Które przyciski „Połącz z …” pokazać (dostawca ma identyfikator klienta w tej wersji)."""
    from openkamil.poczta import oauth

    return oauth.dostepni()


@router.post("/poczta/oauth/{dostawca}", dependencies=[Depends(_tylko_okno_aplikacji)])
def poczta_oauth_start(
    dostawca: Literal["google", "microsoft"], request: Request, dane: StartOauth | None = None
) -> dict[str, str]:
    """Adres logowania u dostawcy. Aplikacja otwiera go w przeglądarce; powrót trafia na /ai/poczta/oauth/powrot."""
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import oauth

    dane = dane or StartOauth()
    try:
        return {"adres": oauth.zacznij(dostawca, request.url.port or 8000, nazwa=dane.nazwa, podpis=dane.podpis)}
    except BladPamieci as e:
        raise HTTPException(400, str(e)) from None


@router.get("/poczta/oauth/powrot", include_in_schema=False)
async def poczta_oauth_powrot(
    request: Request,
    state: Annotated[str, Query(max_length=200)] = "",
    code: Annotated[str, Query(max_length=4000)] = "",
    error: Annotated[str, Query(max_length=200)] = "",
):
    """Powrót z logowania w przeglądarce. Bez nagłówka Origin (zwykłe przejście strony), więc chroni go jednorazowy
    stan z zacznij(): kod przyjmiemy tylko dla logowania rozpoczętego w aplikacji w ciągu 10 minut."""
    from openkamil import strona_powrotu
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import imap, konta, oauth

    _tylko_u_siebie()
    jezyki = request.headers.get("accept-language")
    if error:
        oauth.porzuc(state)
        return strona_powrotu.nie_polaczono("", jezyki, przerwane=True)
    try:
        k, sekret = await run_in_threadpool(oauth.dokoncz, state, code)
        await run_in_threadpool(imap.sprawdz_polaczenie, k, sekret)
        k = konta.dodaj(k, sekret)
    except BladPamieci as e:
        return strona_powrotu.nie_polaczono(str(e), jezyki)
    return strona_powrotu.polaczono(k.adres, jezyki)
