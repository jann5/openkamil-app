"""Kilka przeglądarek na żywo: ta sama strona zalogowana na dwa konta naraz, także po restarcie aplikacji.

Prawdziwe okna (ukryte okno aplikacji w Electronie i osobne okno Chrome), tymczasowe dane i lokalna strona z logowaniem.
Nic nie idzie do internetu. Pomijane tak samo jak test_przegladarka_na_zywo.py.
"""

import contextlib
import functools
import json
import os
import select
import subprocess
import sys
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from openkamil import config, dane_osoby, pamiec_procesow
from openkamil.__main__ import migruj
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.aplikacja import CzlowiekMaOkno, OknoAplikacji
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import BladPrzegladarki, Przegladarka, znajdz
from openkamil.przegladarka.przegladarki import GLOWNA
from tests.test_przegladarka_na_zywo import BINARKA, DESKTOP, ELECTRON

pytestmark = pytest.mark.skipif(os.environ.get("OPENKAMIL_BEZ_PRZEGLADARKI") == "1", reason="bez przeglądarki")


class Konta(BaseHTTPRequestHandler):
    """Strona z kontami jak w prawdziwej usłudze: formularz, trwałe ciasteczko i strona „Zalogowano: …”."""

    def log_message(self, *_):
        pass

    def _strona(self, tresc: str, **naglowki: str) -> None:
        dane = f'<!doctype html><html lang="pl"><meta charset="utf-8"><title>Konta</title>{tresc}</html>'.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        for k, v in naglowki.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):  # noqa: N802
        konto = SimpleCookie(self.headers.get("Cookie") or "").get("konto")
        if konto:
            self._strona(f"<h1>Zalogowano: {konto.value}</h1>")
        else:
            self._strona('<form method="post"><input name="konto"><button>Zaloguj</button></form>')

    def do_POST(self):  # noqa: N802
        konto = parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())["konto"][0]
        self._strona("<h1>Witaj</h1>", Set_Cookie=f"konto={konto}; Max-Age=86400; Path=/; HttpOnly")


@pytest.fixture
def strona():
    s = ThreadingHTTPServer(("127.0.0.1", 0), Konta)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}/"
    s.shutdown()


@contextlib.contextmanager
def _aplikacja(dane: Path, monkeypatch):
    """Jedno uruchomienie aplikacji na tych danych. Koniec tak jak przy zamknięciu aplikacji; dane zostają."""
    if ELECTRON is None:
        pytest.skip("okno aplikacji: brak Electrona")
    dane.mkdir(parents=True, exist_ok=True)
    (dane / "jezyk.json").write_text('{"jezyk":"pl"}', "utf-8")  # niezależnie od języka systemu
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ELECTRON_", "OPENKAMIL_PRZEGLADARKA"))}
    proces = subprocess.Popen(  # noqa: S603 - Electron z testu i nasz skrypt
        [str(ELECTRON), str(DESKTOP / "przegladarka.js"), "--przegladarka-sam", f"--dane={dane}"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        text=True,
    )
    try:
        gotowe, _, _ = select.select([proces.stdout], [], [], 60)
        assert gotowe, "Electron nie podał mostu w 60 s"
        most = json.loads(proces.stdout.readline())
        monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA_MOST", most["adres"])
        monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA_KLUCZ", most["klucz"])
        config.ustawienia.cache_clear()
        _zapomnij(monkeypatch)
        assert isinstance(npz.okno(), OknoAplikacji)
        yield
    finally:
        proces.terminate()
        try:
            proces.wait(15)
        except subprocess.TimeoutExpired:
            proces.kill()
            proces.wait(5)


@contextlib.contextmanager
def _chrome(dane: Path, monkeypatch):
    """Jedno uruchomienie bez aplikacji: osobne okna Chrome na profilach z katalogu danych."""
    if pamiec_procesow.LINUX and znajdz() is not None:
        assert npz.na_serwerze()  # na Linuksie ta sama próba idzie na oknie serwera
    elif BINARKA is None or sys.platform != "darwin":
        pytest.skip("okno Chrome: macOS z Chrome, Edge, Brave albo Chromium, albo Linux z Chromium")
    else:
        flagi = (
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--use-mock-keychain",
        )
        monkeypatch.setattr(npz, "Przegladarka", functools.partial(Przegladarka, dodatkowe=flagi))
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(dane))
    config.ustawienia.cache_clear()
    _zapomnij(monkeypatch)
    try:
        yield
    finally:
        for w in npz.przegladarki():
            npz._zamknij_okno(npz.okno(w["id"]))


def _zapomnij(monkeypatch) -> None:
    monkeypatch.setattr(npz, "_okno", None)
    monkeypatch.setattr(npz, "_inne", {})


@pytest.fixture(params=["aplikacja", "chrome"])
def uruchom(request, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "0")
    monkeypatch.delenv("OPENKAMIL_PRZEGLADARKA_MOST", raising=False)
    monkeypatch.delenv("OPENKAMIL_PRZEGLADARKA_KLUCZ", raising=False)
    config.ustawienia.cache_clear()
    migruj()
    jak = _aplikacja if request.param == "aplikacja" else _chrome
    yield functools.partial(jak, tmp_path / "dane-okien", monkeypatch)
    config.ustawienia.cache_clear()


def _js(b: Przegladarka, karta: str, wyrazenie: str):
    with b._strona(karta) as c:
        r = c.wyslij("Runtime.evaluate", {"expression": wyrazenie, "returnByValue": True})
    return (r.get("result") or {}).get("value")


def _zaloguj(b: Przegladarka, adres: str, konto: str) -> None:
    karta = b.karta()
    b.nawiguj(karta, adres)
    assert _js(b, karta, "!!document.querySelector('input[name=konto]')"), "ta przeglądarka jest już zalogowana"
    _js(b, karta, f"localStorage.setItem('firma', '{konto}'); document.querySelector('input').value = '{konto}'; 1")
    _js(b, karta, "document.querySelector('button').click()")
    _czekaj(lambda: _js(b, karta, "document.body.innerText") == "Witaj")


def _czekaj(warunek, s: float = 10) -> None:
    koniec = time.monotonic() + s
    while time.monotonic() < koniec:
        with contextlib.suppress(BladCDP):
            if warunek():
                return
        time.sleep(0.2)
    raise AssertionError("nie doczekałem się")


def _kto(b: Przegladarka, adres: str) -> tuple[str, str]:
    """(kogo widzi strona po ciasteczku, co strona zapisała u siebie w localStorage)."""
    karta = b.karta()
    b.nawiguj(karta, adres)
    return _js(b, karta, "document.body.innerText.trim()"), _js(b, karta, "localStorage.getItem('firma')")


def test_dwa_konta_tej_samej_strony_naraz_i_po_restarcie(uruchom, strona):
    with uruchom():
        assert [w["nazwa"] for w in npz.przegladarki()] == ["Główna"]
        _zaloguj(npz.okno(), strona, "ania@firma-a.pl")
        firma_b = npz.dodaj_przegladarke("Firma B")["id"]
        _zaloguj(npz.okno(firma_b), strona, "ania@firma-b.pl")  # pusta: logowanie z pierwszej tu nie przeszło
        assert _kto(npz.okno(), strona) == ("Zalogowano: ania@firma-a.pl", "ania@firma-a.pl")
        assert _kto(npz.okno(firma_b), strona) == ("Zalogowano: ania@firma-b.pl", "ania@firma-b.pl")
        # Każda widzi tylko swoje karty.
        assert not {k["id"] for k in npz.okno().karty()} & {k["id"] for k in npz.okno(firma_b).karty()}

    with uruchom():  # restart: nikt nie loguje się od nowa
        assert [(w["id"], w["nazwa"]) for w in npz.przegladarki()] == [(GLOWNA, "Główna"), (firma_b, "Firma B")]
        npz.zmien_przegladarke(firma_b, nazwa="Firma B sp. z o.o.")
        assert _kto(npz.okno(firma_b), strona) == ("Zalogowano: ania@firma-b.pl", "ania@firma-b.pl")
        assert _kto(npz.okno(), strona) == ("Zalogowano: ania@firma-a.pl", "ania@firma-a.pl")

        # Usunięcie jednej: jej logowanie znika, druga zostaje, a stare id nie prowadzi do żadnej innej.
        npz.usun_przegladarke(firma_b)
        with pytest.raises(BladPrzegladarki, match="nie ma takiej przeglądarki. Są: „Główna”"):
            npz.okno(firma_b)
        assert _kto(npz.okno(), strona)[0] == "Zalogowano: ania@firma-a.pl"

    with uruchom():
        nowa = npz.dodaj_przegladarke("Firma B")["id"]
        assert nowa != firma_b
        _zaloguj(npz.okno(nowa), strona, "ola@firma-b.pl")


@pytest.mark.parametrize("uruchom", ["aplikacja"], indirect=True)
def test_w_aplikacji_stare_logowania_okienka_przejecie_i_czyszczenie(uruchom, strona, tmp_path):
    with uruchom():
        b = npz.okno()
        _zaloguj(b, strona, "ania@firma-a.pl")
        # Dane pierwszej przeglądarki leżą tam, gdzie przed listą, więc po aktualizacji logowania zostają.
        assert {p.name for p in (tmp_path / "dane-okien" / "Partitions").iterdir()} == {"kamil-przegladarka"}

        firma_b = npz.dodaj_przegladarke("Firma B")["id"]
        c = npz.okno(firma_b)
        _zaloguj(c, strona, "ania@firma-b.pl")

        # Nowe okienko otwarte przez stronę zostaje w tej samej przeglądarce.
        przed = {k["id"] for k in c.karty()}
        punkt = _js(
            c,
            c.karta(),
            f"document.body.innerHTML = '<a target=_blank href=\"{strona}?nowe\">Nowe okno</a>';"
            "(() => { const r = document.querySelector('a').getBoundingClientRect(); return [r.x + 5, r.y + 5]; })()",
        )
        c.mysz(c.karta(), *punkt)
        _czekaj(lambda: len(c.karty()) == len(przed) + 1)
        nowe = next(k["id"] for k in c.karty() if k["id"] not in przed)
        _czekaj(lambda: _js(c, nowe, "document.body.innerText.trim()") == "Zalogowano: ania@firma-b.pl")

        # Człowiek pracuje w oknie tej przeglądarki: nie da się jej wtedy usunąć spod ręki.
        c.przelacz(nowe)  # to jest karta, którą człowiek ma przed sobą
        prosba = c.przejmij(c.karta(), "logowanie", "próba", pokaz=False)
        with pytest.raises(CzlowiekMaOkno):
            npz.usun_przegladarke(firma_b)
        # W drugiej przeglądarce Kamil w tym czasie dalej otwiera i czyta strony, a człowiekowi nic nie znika z oczu.
        widoczna = c._stan()["aktywna"]
        w_tle = b.nowa_karta(strona)
        _czekaj(lambda: _js(b, w_tle, "document.body.innerText.trim()") == "Zalogowano: ania@firma-a.pl")
        assert _js(b, w_tle, "innerWidth") == _js(c, c.karta(), "innerWidth") > 300
        assert c._stan()["aktywna"] == widoczna and w_tle not in {k["id"] for k in c.karty()}
        with pytest.raises(CzlowiekMaOkno):
            c.nowa_karta(strona)
        c.zakoncz_przejecie(prosba["id"], "zrobione")
        with pytest.raises(BladCDP, match="nie ma takiej przeglądarki"):
            OknoAplikacji(b.adres, b._klucz, "f" * 32).karta()


@pytest.mark.parametrize("uruchom", ["chrome"], indirect=True)
def test_bez_aplikacji_usun_moje_dane_czysci_wszystkie(uruchom, strona, tmp_path):
    with uruchom():
        _zaloguj(npz.okno(), strona, "ania@firma-a.pl")
        firma_b = npz.dodaj_przegladarke("Firma B")["id"]
        _zaloguj(npz.okno(firma_b), strona, "ania@firma-b.pl")
        u = dane_osoby.Usuniete()
        dane_osoby._usun_przegladarki(u)
        assert u.przegladarki == 2 and u.nie_udalo_sie == []
        assert not list((tmp_path / "dane-okien").glob("przegladarka*"))
        assert [w["nazwa"] for w in npz.przegladarki()] == ["Główna"]
        _zaloguj(npz.okno(), strona, "ola@firma-a.pl")


def test_przelacznik_w_pasku_dodawanie_zmiana_i_usuwanie(tmp_path, strona):
    """Człowiek sam dodaje, wybiera, zmienia i usuwa przeglądarkę w pasku okna (tests/pasek_przegladarek.js)."""
    if ELECTRON is None:
        pytest.skip("okno aplikacji: brak Electrona")
    zrzuty = os.environ.get("OPENKAMIL_ZRZUTY_PASKA")  # katalog: przy okazji zapisz obrazki okna (pokazuje okno)
    r = subprocess.run(  # noqa: S603 - Electron z testu i nasz skrypt
        [
            str(ELECTRON),
            str(Path(__file__).parent / "pasek_przegladarek.js"),
            str(tmp_path),
            strona,
            *([zrzuty] if zrzuty else []),
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env={k: v for k, v in os.environ.items() if not k.startswith("ELECTRON_")},
        text=True,
        timeout=60,
        check=False,
    )
    assert r.returncode == 0, r.stdout[-3000:]
