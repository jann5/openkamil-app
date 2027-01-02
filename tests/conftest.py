"""Wspólne przygotowanie testów.

Domyślnie każdy test dostaje świeży plik SQLite. Gdy ustawione jest OPENKAMIL_TEST_BAZA_URL
(CI i `docker compose`), testy idą na prawdziwym PostgreSQL, a schemat jest czyszczony przed każdym testem.
"""

import ipaddress
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from dataclasses import replace
from pathlib import Path
from typing import NoReturn

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from openkamil import (
    config,
    cudze_pliki,
    dostepy,
    dysk,
    dysk_windows,
    na_pdf,
    narzedzia,
    nowosci,
    opis_wyjatku,
    poprawka,
    straznik,
    tekst_skanu,
    windows,
    zgody,
)
from openkamil.db import polaczenie as sesja_mod
from openkamil.ekran import zgody_mac
from openkamil.kanaly import zewnetrzne
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import narzedzia_przegladarki, zajete_karty
from openkamil.szkice import Podglad

from . import miejsce_testow

try:
    import Quartz  # tylko macOS
except ImportError:
    Quartz = None

BAZA_TESTOWA = os.environ.get("OPENKAMIL_TEST_BAZA_URL")
DOM_CZLOWIEKA = Path.home()

if BAZA_TESTOWA:
    # Na cały przebieg, także między testami: wątek, który został po poprzednim teście, otwierałby wtedy pusty plik
    # SQLite, a tak otwarta baza potrafi trafić do następnego testu („no such table: meta”).
    os.environ["OPENKAMIL_BAZA_URL"] = BAZA_TESTOWA

if hasattr(time, "tzset"):
    # Przed wczytaniem testów, bo część z nich liczy godziny już na górze pliku. Sama zmienna nie wystarcza: Mac i Linux
    # czytają ją dopiero na to wezwanie.
    os.environ["TZ"] = "Europe/Warsaw"
    time.tzset()

if sys.platform == "win32":
    windows._cierpliwe_pliki()  # to samo robi start Kamila: antywirus trzyma świeży plik przez ułamek sekundy


@pytest.hookimpl(tryfirst=True)  # przed tym, jak pytest wybierze miejsce na `tmp_path`
def pytest_configure(config):
    config.addinivalue_line("markers", "tylko_sqlite: test zachowania właściwego dla SQLite")
    config.addinivalue_line(
        "markers", "naprawde_na_macu: test celowo uruchamia program systemu Maca i pracuje tylko w folderze tymczasowym"
    )
    if os.environ.get(miejsce_testow.ZOSTAW) or hasattr(config, "workerinput"):
        return
    miejsce = miejsce_testow.Miejsce()
    if not config.option.basetemp:
        config.option.basetemp = str(miejsce.folder / "p")
    config.add_cleanup(miejsce.koniec)


def pytest_collection_modifyitems(config, items):  # noqa: ARG001
    if not BAZA_TESTOWA:
        return
    pomin = pytest.mark.skip(reason="test SQLite, a ten przebieg jest na PostgreSQL")
    for item in items:
        if "tylko_sqlite" in item.keywords:
            item.add_marker(pomin)


@pytest.fixture
def monkeypatch(tmp_path):  # noqa: ARG001
    """Podmiany z testu cofają się przed skasowaniem jego folderu: bez tego sprzątanie czyta dysk podmienioną
    funkcją (`os.scandir`), a folder, w którym test stoi, na Windowsie nie daje się usunąć."""
    with pytest.MonkeyPatch.context() as m:
        yield m


@pytest.fixture(autouse=True)
def dawne_wzory(request, monkeypatch):
    """Testy zapisów sprzed `decyzje_zgody` tworzą je tak, jak robiły to wydane wersje (`tests/dawne_wzory.py`)."""
    from tests import dawne_wzory as dawne

    if request.path.stem in dawne.PLIKI and request.function.__name__ not in dawne.BEZ_WZOROW:
        dawne.wlacz(monkeypatch)


@pytest.fixture(autouse=True)
def bez_oceny_poprawek(monkeypatch):
    """Ocena „czy to poprawka do trwającej pracy” pyta model; w testach nie ma prawdziwego, więc test, który jej
    potrzebuje, sam podstawia odpowiedź."""

    def brak(_system: str, _tresc: str, _kanal: str) -> str:
        return "0"

    monkeypatch.setattr(poprawka, "zapytaj", brak)


@pytest.fixture(autouse=True)
def program_wczytal_narzedzia(monkeypatch):
    """Podstawiony program AI nie łączy się z serwerem narzędzi (zwykle nic tam nie słucha), a Kamil bez tego odrzuca
    odpowiedź modelu. Tu przyjmujemy, że się połączył. Prawdziwe wykrywanie przywraca i sprawdza
    tests/ai/test_narzedzia_wczytane.py."""
    prawdziwe = narzedzia.wczytane
    monkeypatch.setattr(narzedzia, "wczytane", lambda *_: True)
    return prawdziwe


@pytest.fixture(autouse=True)
def nikt_nie_uzywal_kart():
    """Każdy test zaczyna z przeglądarką, w której nikt jeszcze nie pracował i nikt nie zatwierdził żadnego kroku."""
    zajete_karty.zapomnij()
    narzedzia_przegladarki._zatwierdzone.clear()


@pytest.fixture(autouse=True)
def bez_budzika_pytan(request, monkeypatch):
    """Karta z pytaniami po 10 minutach ciszy rusza sama: w długim biegu testów ruszyłaby w cudzym teście."""
    if not any(plik in request.node.nodeid for plik in ("test_pytania_cisza", "test_pytania_w_toku", "test_formularz")):
        monkeypatch.setattr("openkamil.pytania._nastaw", lambda *_: None)


@pytest.fixture(autouse=True)
def bez_budzikow_z_innych_testow():
    """Budzik (`threading.Timer`) nastawiony w teście kończy się razem z nim. Ten od kart drugiego komputera dzwoni po
    10 minutach: w długim biegu testów wycofałby w cudzym teście kartę o tym samym numerze."""
    dawne = set(threading.enumerate())
    yield
    for budzik in threading.enumerate():
        if isinstance(budzik, threading.Timer) and budzik not in dawne:
            budzik.cancel()


@pytest.fixture(autouse=True)
def bez_cofniec_z_innych_testow(monkeypatch):
    """Test, który nie kończy swojej pracy, zostawiałby cofnięcie czekające na zapis, a cudzy test pytałby o wszystko."""
    monkeypatch.setattr("openkamil.zgoda_start._cofane", {})


@pytest.fixture
def najpierw_karta(monkeypatch):
    """Test samej karty (treść, poprawki, powtórki, kliknięcie): zlecenie nie nazwało tej rzeczy, więc zmiana czeka.
    Kiedy karta w ogóle przychodzi, sprawdza test_jedna_decyzja."""
    prawdziwa = zgody._ocen_skutek

    def ocen(d: zgody.Dzialanie) -> zgody.Decyzja:
        r = prawdziwa(d)
        return zgody.Decyzja(False, zgody.PYTA, "w zleceniu nie było o tym mowy wprost") if r.sam else r

    monkeypatch.setattr(zgody, "_ocen_skutek", ocen)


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


@pytest.fixture(autouse=True)
def pobrane_nie_czlowieka(tmp_path, monkeypatch):
    """Testy nie zaglądają do prawdziwych Pobranych: na Macu system pyta wtedy człowieka o zgodę, a wynik zależy od tego,
    co ktoś ma na dysku. Test, który podstawia własny folder domowy, dalej używa swojego."""

    def pobrane() -> Path:
        dom = Path.home()
        return (tmp_path / "dom" if dom == DOM_CZLOWIEKA else dom) / "Downloads" / "Kamil"

    monkeypatch.setattr(narzedzia_przegladarki, "pobrane_kamila", pobrane)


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


# Programy, które działają na prawdziwym Macu tej osoby: okna, schowek, ustawienia, hasła, usypianie, inne programy.
PROGRAMY_MACA = frozenset(
    "osascript open defaults launchctl pbcopy pbpaste screencapture shortcuts automator tccutil security say killall "
    "pkill diskutil networksetup scutil pmset mdutil softwareupdate sudo".split()
)
POWLOKI = frozenset(("sh", "bash", "zsh", "dash", "ksh"))
DOM = Path.home()
_uruchom_proces = subprocess.Popen.__init__


def _w_tymczasowym(sciezka: object) -> bool:
    p = Path(str(sciezka)).resolve()
    return any(p.is_relative_to(Path(x).resolve()) for x in (tempfile.gettempdir(), "/tmp"))  # noqa: S108


def _dotyka_maca(argv: object, shell: bool, cwd: object) -> str | None:
    """Co z tego polecenia zadziałałoby na prawdziwym Macu; None: nic."""
    czesci = [os.fsdecode(x) for x in argv] if isinstance(argv, list | tuple) else [os.fsdecode(argv)]
    program = Path(czesci[0]).name if czesci else ""
    tekst = czesci[0] if shell else ""
    if program in POWLOKI and len(czesci) > 2 and czesci[1].startswith("-") and "c" in czesci[1]:
        tekst = czesci[2]
    if not tekst:
        return program if program in PROGRAMY_MACA else None
    if tekst == straznik._SKRYPT:  # nasz strażnik: tylko kończy programy, które sami uruchomiliśmy
        return None
    if not _w_tymczasowym(cwd or Path.cwd()):
        return "polecenie w Terminalu poza folderem tymczasowym"
    try:
        slowa = shlex.split(tekst.replace(";", " ; ").replace("|", " | ").replace("&", " & "))
    except ValueError:
        slowa = tekst.split()
    return next((Path(s).name for s in slowa if Path(s).name in PROGRAMY_MACA), None)


def _macos_nie_zapisal(_kopia: Path, oryginal: Path) -> NoReturn:
    raise BladPamieci(f"„{oryginal.name}”: macOS nie zapisał go jako PDF.")


@pytest.fixture(autouse=True)
def bez_prawdziwego_maca(request, monkeypatch):
    """Testy nie ruszają komputera, na którym biegną: polecenie w Terminalu, AppleScript, program Maca, klawiatura, mysz
    ani Kosz nie działają naprawdę. Test, który ma to robić, mówi to znacznikiem `naprawde_na_macu` i pracuje w folderze
    tymczasowym; Kosza i Terminala w katalogu domowym nie odblokowuje nawet on. Próba kończy test błędem także wtedy, gdy
    program złapał wyjątek."""
    wolno = request.node.get_closest_marker("naprawde_na_macu") is not None
    proby: list[str] = []

    def nie(co: str):  # noqa: ANN202
        proby.append(co)
        raise OSError(f"test próbował użyć prawdziwego Maca: {co}")

    def start(self, args, *a, **k):  # noqa: ANN001, ANN202
        self.returncode, self._child_created = None, False  # __del__ czyta je także po odmowie
        co = _dotyka_maca(args, bool(k.get("shell")), k.get("cwd"))
        if co and not (wolno and co in PROGRAMY_MACA):
            nie(co)
        return _uruchom_proces(self, args, *a, **k)

    def kosz_testu() -> Path:
        k = kosz()
        return nie("Kosz") if k == DOM / ".Trash" else k

    def do_kosza_testu(f: Path) -> Path:
        """Kosz Windowsa jest jeden na całe konto, więc podstawiony katalog domowy przed nim nie chroni."""
        k = dysk.kosz()
        k.mkdir(parents=True, exist_ok=True)
        cel = k / f.name
        if os.path.lexists(cel):
            cel = k / f"{f.stem} {os.urandom(4).hex()}{f.suffix}"
        os.rename(dysk_windows.dluga(f), dysk_windows.dluga(cel))
        return cel

    kosz = dysk.kosz
    if os.name == "nt" and request.node.path.name != "test_dysk_windows.py":  # tamten test sprawdza sam Kosz
        monkeypatch.setattr(dysk_windows, "do_kosza", do_kosza_testu)
    monkeypatch.setattr(subprocess.Popen, "__init__", start)
    monkeypatch.setattr(dysk, "kosz", kosz_testu)
    monkeypatch.setattr(os, "system", lambda polecenie: nie(f"os.system {polecenie}"))
    # Bez LibreOffice podgląd pliku zapisuje PDF przez sam system (osascript). Na maszynie CI go nie ma, więc test
    # dostaje to, co przy odmowie macOS: brak podglądu. Test, który sprawdza ten zapis, ma znacznik.
    if sys.platform == "darwin" and not wolno and cudze_pliki.soffice() is None:
        monkeypatch.setattr(na_pdf, "_przez_system", _macos_nie_zapisal)
    if Quartz is not None:
        monkeypatch.setattr(Quartz, "CGEventPost", lambda *_a: nie("klawiatura albo mysz"))
    yield proby
    if proby:
        pytest.fail(f"test próbował użyć prawdziwego Maca: {', '.join(proby)}", pytrace=False)


@pytest.fixture(autouse=True)
def bez_pytania_o_zgody_maca(monkeypatch):
    """Zgody komputera, na którym biegną testy, niczego w nich nie zmieniają. Test zgód podstawia własne."""
    monkeypatch.setattr(zgody_mac, "tcc", lambda *_u: None)
    monkeypatch.setattr(zgody_mac, "_odmowily", set())  # odmowy z innych testów nie zostają
    monkeypatch.setattr(dostepy, "_brakujace", list)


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


@pytest.fixture(autouse=True, scope="session")
def bez_prawdziwej_przegladarki():
    """Żaden test nie otwiera strony ani programu w systemie: okna zostawały do końca przebiegu i zabierały mysz testom
    przeglądarki. Na cały przebieg, bo wątek z testu może dojść do tego miejsca już po jego końcu."""
    with pytest.MonkeyPatch.context() as m:
        m.setattr(os, "startfile", lambda *_a, **_k: None, raising=False)
        m.setattr(webbrowser, "open", lambda *_a, **_k: True)
        yield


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
    for zmienna in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"):
        monkeypatch.delenv(zmienna, raising=False)
    if BAZA_TESTOWA:
        monkeypatch.setenv("OPENKAMIL_BAZA_URL", BAZA_TESTOWA)
        _wyczysc_postgres(BAZA_TESTOWA)
    else:
        monkeypatch.delenv("OPENKAMIL_BAZA_URL", raising=False)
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


@pytest.fixture(autouse=True)
def pobrane_kamila_w_tescie(tmp_path, monkeypatch):
    """Plik kliknięty na stronie testowej nie może trafić do prawdziwego folderu Pobrane człowieka."""
    from openkamil.przegladarka import pobrania

    monkeypatch.setattr(pobrania, "katalog_pobranych", lambda: tmp_path / "Pobrane" / "Kamil")
