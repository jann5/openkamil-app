"""Wspólne przygotowanie testów.

Domyślnie każdy test dostaje świeży plik SQLite. Gdy ustawione jest OPENKAMIL_TEST_BAZA_URL
(CI i `docker compose`), testy idą na prawdziwym PostgreSQL, a schemat jest czyszczony przed każdym testem.
"""

import ipaddress
import os
import re
import socket
import sys
import time
from dataclasses import replace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from openkamil import config, narzedzia, nowosci, opis_wyjatku, poprawka, tekst_skanu, windows
from openkamil.db import polaczenie as sesja_mod
from openkamil.kanaly import zewnetrzne
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad

BAZA_TESTOWA = os.environ.get("OPENKAMIL_TEST_BAZA_URL")

if hasattr(time, "tzset"):
    # Przed wczytaniem testów, bo część z nich liczy godziny już na górze pliku. Sama zmienna nie wystarcza: Mac i Linux
    # czytają ją dopiero na to wezwanie.
    os.environ["TZ"] = "Europe/Warsaw"
    time.tzset()

if sys.platform == "win32":
    windows._cierpliwe_pliki()  # to samo robi start Kamila: antywirus trzyma świeży plik przez ułamek sekundy


def pytest_configure(config):  # noqa: ARG001
    config.addinivalue_line("markers", "tylko_sqlite: test zachowania właściwego dla SQLite")


def pytest_collection_modifyitems(config, items):  # noqa: ARG001
    if not BAZA_TESTOWA:
        return
    pomin = pytest.mark.skip(reason="test SQLite, a ten przebieg jest na PostgreSQL")
    for item in items:
        if "tylko_sqlite" in item.keywords:
            item.add_marker(pomin)


@pytest.fixture(autouse=True)
def bez_oceny_poprawek(monkeypatch):
    """Ocena „czy to poprawka do trwającej pracy” pyta model; w testach nie ma prawdziwego, więc test, który jej
    potrzebuje, sam podstawia odpowiedź."""

    def brak(_system: str, _tresc: str, _kanal: str) -> str:
        return "0"

    monkeypatch.setattr(poprawka, "zapytaj", brak)


@pytest.fixture(autouse=True)
def bez_opisu_wyjatkow(monkeypatch):
    """Czy przy zgodzie na stałe jest wyjątek, opisuje też model; w testach go nie ma, więc zostaje to, co widzi
    program. Test, który potrzebuje opisu, sam podstawia odpowiedź."""

    def brak(_system: str, _tresc: str, _kanal: str) -> str:
        raise RuntimeError("w testach nie ma modelu")

    monkeypatch.setattr(opis_wyjatku, "zapytaj", brak)
    monkeypatch.setattr(opis_wyjatku, "_nieudane", {})


@pytest.fixture(autouse=True)
def nowosci_wlaczone(monkeypatch):
    """Nowe funkcje (nowosci.py) mogą startować wyłączone, a ich testy sprawdzają, jak działają włączone. Przełączniki i
    wartości początkowe ma test_nowosci.py. Test samej listy narzędzi nie zakłada bazy, więc nikt nic w niej nie ustawił."""
    czytaj = nowosci._zapisane

    def zapisane() -> dict[str, str]:
        try:
            return czytaj()
        except DBAPIError:
            return {}

    monkeypatch.setattr(nowosci, "_zapisane", zapisane)
    monkeypatch.setattr(nowosci, "NOWOSCI", tuple(replace(n, domyslnie=True) for n in nowosci.NOWOSCI))


@pytest.fixture(autouse=True)
def strefa_warszawska(monkeypatch):
    """Godziny w testach są liczone dla komputera w Warszawie, a maszyny do testów stoją zwykle w UTC."""
    monkeypatch.setenv("TZ", "Europe/Warsaw")


@pytest.fixture(autouse=True)
def bez_czytania_skanow(monkeypatch):
    """Tekst z obrazu czyta system Maca, a testy mają dawać to samo na każdym komputerze. Test, który go potrzebuje, sam
    podstawia odczyt."""
    monkeypatch.setattr(tekst_skanu, "mozna", lambda: False)


# --- narzędzie próbne (tylko w testach): „bez kliknięcia nic, po kliknięciu dokładnie raz” ----------------------------
# Włącza je OPENKAMIL_NARZEDZIE_PROBNE=1. W kodzie Kamila go nie ma, więc model w produkcji nigdy go nie zobaczy.
PLIK_PROBNY = re.compile(r"^[\w-][\w.-]{0,59}$")


def _plik_probny(a: dict):  # noqa: ANN202
    nazwa = (a.get("plik") or "").strip()
    if not PLIK_PROBNY.match(nazwa) or ".." in nazwa:
        raise BladPamieci("nazwa pliku: litery, cyfry, kropka, myślnik, bez ukośników, np. proba.txt")
    linia = a.get("linia") or ""
    if not linia.strip() or "\n" in linia or "\r" in linia or len(linia) > 500:
        raise BladPamieci("linia: jeden wiersz tekstu, do 500 znaków")
    return config.ustawienia().katalog_danych / "proba" / nazwa, linia


def _podglad_dopisz(_p, a: dict) -> Podglad:  # noqa: ANN001
    sciezka, linia = _plik_probny(a)
    return Podglad(f"Dopisać linię do pliku {sciezka.name}", linia, str(sciezka))


def _dopisz(_p, a: dict) -> str:  # noqa: ANN001
    sciezka, linia = _plik_probny(a)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    with sciezka.open("a", encoding="utf-8") as f:
        f.write(linia + "\n")
    return f"Dopisano linię do {sciezka.name}."


if not any(n.nazwa == "plik_dopisz" for n in narzedzia.NARZEDZIA):
    narzedzia.NARZEDZIA.append(
        narzedzia.Narzedzie(
            "plik_dopisz",
            "Dopisz jedną linię tekstu do pliku próbnego OpenKamil (narzędzie testowe). Działa dopiero po zatwierdzeniu "
            "przez człowieka.",
            {
                "plik": ("string", True, "nazwa pliku, np. proba.txt"),
                "linia": ("string", True, "jeden wiersz tekstu"),
            },
            _dopisz,
            "Wywołanie tworzy szkic do zgody; powiedz człowiekowi, że czeka na jego „Zatwierdź”.",
            podglad=_podglad_dopisz,
            w_zakresie="dopisywać do pliku próbnego",
            wlaczone=lambda: os.environ.get("OPENKAMIL_NARZEDZIE_PROBNE", "").lower() in ("1", "true"),
        )
    )


_polacz = socket.socket.connect


def _tylko_lokalnie(self, adres):  # noqa: ANN001
    """Testy nie wychodzą do internetu. Wolno: localhost, sieci prywatne (baza w CI), gniazda unixowe."""
    if self.family in (socket.AF_INET, socket.AF_INET6):
        host = adres[0]
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = ipaddress.ip_address(socket.gethostbyname(host))
        if not (ip.is_loopback or ip.is_private):
            raise RuntimeError(f"test próbował połączyć się z {host}; testy nie mogą wychodzić do sieci")
    return _polacz(self, adres)


@pytest.fixture(autouse=True)
def bez_internetu(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _tylko_lokalnie)


@pytest.fixture(autouse=True)
def rozmowa_zespolu(monkeypatch):
    """Testy nie pytają komunikatora, czy kanał jest wspólny z inną firmą. Sprawdza to test_kanaly_zewnetrzne.py."""
    monkeypatch.setattr(zewnetrzne, "_sprawdz", lambda m, osoba, znana: False)


def _wyczysc_postgres(url: str) -> None:
    silnik = create_engine(url)
    with silnik.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
    silnik.dispose()


@pytest.fixture(autouse=True)
def czyste_ustawienia(tmp_path, monkeypatch):
    """Każdy test ma własny katalog danych, czystą bazę i świeże ustawienia, bez tokenów z otoczenia ani z .env."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path / "dane"))
    for zmienna in ("OPENKAMIL_BAZA_URL", "SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"):
        monkeypatch.delenv(zmienna, raising=False)
    if BAZA_TESTOWA:
        _wyczysc_postgres(BAZA_TESTOWA)
        monkeypatch.setenv("OPENKAMIL_BAZA_URL", BAZA_TESTOWA)
    config.ustawienia.cache_clear()
    sesja_mod.silnik.cache_clear()
    yield
    if sesja_mod.silnik.cache_info().currsize:
        sesja_mod.silnik().dispose()
    config.ustawienia.cache_clear()
    sesja_mod.silnik.cache_clear()


@pytest.fixture(autouse=True)
def spoznienia_na_komputerze(tmp_path, monkeypatch):
    """Testy udają aplikację na komputerze człowieka, także gdy same biegną w kontenerze; zapisy o tym, kiedy program
    działał (podpowiedź o serwerze), zaczyna każdy test od nowa (to stan procesu)."""
    from openkamil import podpowiedz_serwera
    from openkamil.rozmowa import spoznienie

    monkeypatch.setattr(spoznienie, "DOCKER", tmp_path / "brak-dockerenv")
    for stan in ("_widziany", "_zapisany", "_oferta"):
        monkeypatch.setattr(podpowiedz_serwera, stan, None)


@pytest.fixture(autouse=True)
def bez_cudzego_slacka(monkeypatch):
    """Klient Slacka (slack_wpis) to stan procesu. Zostawiony przez wcześniejszy test ma już zamknięty adres, więc każde
    pytanie o nazwę kanału czekałoby na ponowienie; każdy test zaczyna bez niego."""
    from openkamil.kanaly import slack_wpis

    monkeypatch.setattr(slack_wpis, "_klienci", {})
    monkeypatch.setattr(slack_wpis, "_ostatni", None)


@pytest.fixture(autouse=True)
def bez_kamili_zespolu():
    """Kamil–Kamil (kamile.biezace) to stan procesu: każdy test zaczyna i kończy bez niego."""
    from openkamil import kamile

    kamile.ustaw(None)
    yield
    kamile.ustaw(None)
