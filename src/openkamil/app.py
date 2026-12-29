"""API serwera zespołu (FastAPI). Z tego opisu OpenAPI generujemy typy dla aplikacji w TypeScripcie."""

import os

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import text
from starlette.types import Receive, Scope, Send

from openkamil import (
    __version__,
    dane_osoby,
    formularze_api,
    karta_klienta_api,
    listy_api,
    mowa_api,
    narzedzia,
    pamiec_api,
    panele_api,
    podpowiedz_serwera_api,
    przypomnienia_api,
    specjalisci_gotowi_api,
    umiejetnosci_api,
    zbieranie_api,
)
from openkamil.ai.api import CorsStronyKonfiguracji
from openkamil.ai.api import obecnosc as router_obecnosci
from openkamil.ai.api import router as router_ai
from openkamil.aplikacje.api import router as router_aplikacji
from openkamil.bazy.api import router as router_baz
from openkamil.bez_usypiania import trwa as kamil_pracuje
from openkamil.config import ustawienia
from openkamil.db import silnik
from openkamil.drugi_komputer import api as drugi_komputer_api
from openkamil.ekran.narzedzia_ekranu import router as router_ekranu
from openkamil.jezyk_okna import JezykOkna
from openkamil.polacz_strona import router as router_polacz
from openkamil.projekty.pokaz import router as router_projektow
from openkamil.przegladarka import pokaz_strony
from openkamil.przegladarka.na_zywo import router as router_na_zywo
from openkamil.przegladarka.narzedzia_przegladarki import router as router_przegladarki
from openkamil.rozmowy_aplikacji import router as router_rozmow
from openkamil.rutyny_api import router as router_rutyn
from openkamil.urzadzenia import api as urzadzenia_api
from openkamil.urzadzenia import okno_api
from openkamil.urzadzenia.okno import TylkoOkno
from openkamil.wiedza.api import router as router_wiedzy
from openkamil.zlecenia_api import router as router_zlecen


class Zdrowie(BaseModel):
    status: str
    wersja: str
    baza: bool
    slack: bool
    pracuje: bool
    uruchomienie: str | None  # znak od aplikacji na komputer: po nim poznaje swojego Kamila


class EkranyBezPamieci(StaticFiles):
    """Ekrany aplikacji na komputer: przeglądarka okna zawsze pyta Kamila o świeżą wersję (po aktualizacji nowe ekrany)."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        async def wyslij(wiadomosc: dict) -> None:  # type: ignore[type-arg]
            if wiadomosc["type"] == "http.response.start":
                naglowki = [(k, v) for k, v in wiadomosc.get("headers", []) if k.lower() != b"cache-control"]
                naglowki.append((b"cache-control", b"no-cache"))
                wiadomosc = {**wiadomosc, "headers": naglowki}
            await send(wiadomosc)

        await super().__call__(scope, receive, wyslij)


def utworz_api() -> FastAPI:
    # Bez /docs i /openapi.json: lokalne API nie pokazuje mapy wszystkich adresów (typy bierzemy z api.openapi()).
    api = FastAPI(title="OpenKamil", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)

    @api.get("/zdrowie", response_model=Zdrowie)
    def zdrowie() -> Zdrowie:
        try:
            with silnik().connect() as c:
                c.execute(text("SELECT 1"))
            baza = True
        except Exception:  # noqa: BLE001
            baza = False
        return Zdrowie(
            status="ok" if baza else "blad",
            wersja=__version__,
            baza=baza,
            slack=ustawienia().slack_wlaczony,
            pracuje=kamil_pracuje(),
            uruchomienie=os.environ.get("OPENKAMIL_URUCHOMIENIE"),
        )

    api.include_router(router_obecnosci)  # jedyny adres dla strony OpenKamil: „Kamil działa na tym komputerze”
    # Drugi komputer tej samej osoby: łączenie, zadania, „Zatrzymaj”. Przed kontami AI („/ai/{dostawca}/kod”).
    api.include_router(drugi_komputer_api.router)
    api.include_router(urzadzenia_api.router)  # nowe urządzenia: kod QR, prośba z cyframi, wstrzymanie
    api.include_router(okno_api.router)  # Kamil pracuje na innym komputerze, a tu jest samo okno
    api.include_router(router_ai)
    api.include_router(narzedzia.router)  # narzędzia Kamila (MCP) dla programów AI na tym komputerze
    api.include_router(router_baz)  # bazy danych firmy podłączane w oknie aplikacji
    api.include_router(router_wiedzy)  # notatki Obsidian i inne źródła wiedzy
    api.include_router(router_aplikacji)  # podłączone aplikacje (zdalne serwery MCP)
    api.include_router(router_przegladarki)  # link z czatu, który pokazuje człowiekowi okno przeglądarki Kamila
    api.include_router(router_projektow)  # strony i aplikacje zrobione przez Kamila: link z rozmowy i podgląd w oknie
    api.include_router(router_na_zywo)  # „Przejmij przeglądarkę”: podgląd karty prośby na żywo
    api.include_router(pokaz_strony.router)  # „Pokaż Kamilowi”: człowiek robi zadanie, Kamil się go uczy
    api.include_router(router_polacz)  # „Połącz…” z karty prośby: logowanie do poczty, Notion i aplikacji
    api.include_router(router_ekranu)  # link z czatu, który otwiera Ustawienia macOS dla zgody Kamila
    api.include_router(pamiec_api.router)  # ekrany „Pamięć” i „Firma” w aplikacji
    api.include_router(listy_api.router)  # ekran „Listy”: tabele, które Kamil prowadzi na stałe
    api.include_router(panele_api.router)  # ekran „Panele”: liczby, wykresy i tabele, które same się odświeżają
    api.include_router(karta_klienta_api.router)  # karta klienta: kontakt, wpłaty, następny krok, ustalenia
    api.include_router(specjalisci_gotowi_api.router)  # ekran „Umiejętności”: gotowi specjaliści
    api.include_router(umiejetnosci_api.router)  # ekran „Umiejętności”: paczki z plikami, eksport, import, gotowe
    api.include_router(router_zlecen)  # zlecenia w toku, „Zatrzymaj” i „Dokończ”
    api.include_router(router_zlecen, prefix="/ai")  # to samo dla okna aplikacji (okno woła tylko /ai)
    api.include_router(zbieranie_api.router)  # odpowiedzi na „Pytanie do osób” i „Zakończ teraz”
    api.include_router(przypomnienia_api.router)  # komu Kamil przypomina o terminach z listy
    api.include_router(router_rutyn)  # rutyny o stałej porze: lista, Wstrzymaj, Zmień, Usuń
    api.include_router(podpowiedz_serwera_api.router)  # podpowiedź o serwerze po spóźnionym zadaniu
    api.include_router(podpowiedz_serwera_api.router, prefix="/ai")  # to samo dla okna aplikacji i telefonu
    api.include_router(formularze_api.router)  # formularze Kamila w rozmowie: okno i telefon
    api.include_router(router_rozmow)  # rozmowy z listy w aplikacji: przetrwają restart i aktualizację
    api.include_router(dane_osoby.router)  # Ustawienia › Konto: profil, Wyloguj konta AI, Usuń moje dane
    api.include_router(mowa_api.router)  # dyktowanie: mikrofon w polu wiadomości
    if ustawienia().teams_emulator:
        from openkamil.kanaly.teams_lokalny import router as router_teams

        api.include_router(router_teams)  # Teams na emulatorze, tylko z tego komputera
    api.add_middleware(TylkoOkno)
    api.add_middleware(CorsStronyKonfiguracji)
    api.add_middleware(JezykOkna)
    ui = ustawienia().katalog_ui
    if ui is not None and (ui / "index.html").exists():
        # Aplikacja na komputer: ekran konfiguracji z tego samego adresu co API (bez CORS). Na końcu, po trasach API.
        api.mount("/", EkranyBezPamieci(directory=ui, html=True), name="ui")
    return api


api = utworz_api()
