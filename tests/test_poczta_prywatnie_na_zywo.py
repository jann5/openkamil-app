"""Poczta właściciela i ktoś inny z zespołu w prawdziwych oknach Chrome, na lokalnej stronie poczty z logowaniem.

Strona stoi pod poczta.localhost, czyli na tym komputerze. Każda przeglądarka to osobny profil i osobne ciasteczka."""

import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from openkamil import szkice
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from openkamil.przegladarka.okno import Przegladarka
from openkamil.przegladarka.przegladarki import GLOWNA
from tests.okno_na_zywo import brak_okna, skasuj
from tests.test_poczta_prywatnie import MOJA, OLI, ZDANIE, karty, moje, oli
from tests.test_poczta_prywatnie import poczta as poczta  # noqa: PLC0414 - fixture
from tests.test_poczta_prywatnie import slack as slack  # noqa: PLC0414 - fixture
from tests.test_przegladarka import ANIA, wywolaj
from tests.test_przegladarka_aplikacja import baza as baza  # noqa: PLC0414 - fixture
from tests.test_przegladarka_na_zywo import BINARKA
from tests.test_przegladarka_na_zywo import pytestmark as pytestmark  # noqa: PLC0414
from tests.test_przegladarki_wybor import okna as okna  # noqa: PLC0414 - fixture
from tests.test_przegladarki_wybor import otworz, zlecenie

LIST = "Faktura FV/12/2026 od Hurtowni"
SESJE: dict[str, str] = {}


class Poczta(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _daj(self, tresc: str = "", kod: int = 200, **naglowki):
        dane = f"<!doctype html><meta charset=utf-8>{tresc}".encode()
        self.send_response(kod)
        for k, v in naglowki.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(dane)))
        self.end_headers()
        self.wfile.write(dane)

    def do_GET(self):  # noqa: N802
        sesja = (self.headers.get("Cookie") or "").partition("sesja=")[2].partition(";")[0]
        if self.path == "/login":
            return self._daj(
                "<title>Logowanie</title><form method=post action=/login><label>E-mail <input type=email name=email>"
                "</label><label>Hasło <input type=password name=haslo></label><button>Zaloguj się</button></form>"
            )
        if not (login := SESJE.get(sesja)):
            return self._daj(kod=302, Location="/login")
        return self._daj(
            f"<title>Odebrane - {login}</title><nav>{login} <a href=/logout>Wyloguj się</a></nav><p>{LIST}</p>"
        )

    def do_POST(self):  # noqa: N802
        d = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        SESJE[t := secrets.token_hex(8)] = d["email"][0]
        self._daj(kod=302, Location="/", Set_Cookie=f"sesja={t}; Max-Age=86400; Path=/")


@pytest.fixture
def strona(slack, tmp_path, monkeypatch):  # noqa: ARG001, F811
    if BINARKA is None:
        brak_okna("okno Chrome: tylko macOS i Windows z Chrome, Edge, Brave albo Chromium")
    otwarte: list[Przegladarka] = []

    def nowe(id_: str) -> Przegladarka:
        flagi = ("--disable-background-networking", "--disable-component-update", "--disable-sync")
        otwarte.append(Przegladarka(BINARKA, tmp_path / f"profil-{id_}", flagi))
        return otwarte[-1]

    monkeypatch.setattr(npz, "_nowe_okno", nowe)
    monkeypatch.setattr(npz, "_okno", None)
    s = ThreadingHTTPServer(("127.0.0.1", 0), Poczta)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://poczta.localhost:{s.server_address[1]}/"
    s.shutdown()
    for b in otwarte:
        b.zamknij()
    for katalog in tmp_path.glob("profil-*"):
        skasuj(katalog)


def czlowiek_loguje_sie(id_: str, login: str) -> None:
    """To, co człowiek robi w oknie: wpisuje e-mail i hasło i klika „Zaloguj się”."""
    b = npz.okno(id_)
    karta = b.karta()
    with b._pomocnik(karta, "odczyt") as c:
        c.wyslij(
            "Runtime.evaluate",
            {"expression": f"document.querySelector('[name=email]').value='{login}';document.forms[0].submit()"},
        )
    b.czekaj(karta)


def test_poczta_wlasciciela_i_kolezanki_w_prawdziwych_oknach(strona, slack):  # noqa: F811
    # 1. Właściciel bez wskazania przeglądarki: logowanie w jego prywatnej, wspólna zostaje pusta.
    tekst, blad = otworz(p := zlecenie(), strona)
    assert not blad and "„Prywatna” (właśnie powstała)" in tekst
    prywatna = moje()["Prywatna"]["id"]
    czlowiek_loguje_sie(prywatna, MOJA)
    tekst, _ = wywolaj(p, "przegladarka_odczyt")
    assert LIST in tekst and ZDANIE in tekst and "udostępnij zespołowi" in tekst
    assert wybor.zna_poczte(prywatna, "poczta.localhost") and not wybor.poczta_w(GLOWNA)

    # 2. Koleżanka prosi o pocztę: tamtej nie widzi, a do własnej loguje się w swojej prywatnej.
    tekst, blad = otworz(o := oli(), strona)
    assert not blad and LIST not in tekst and MOJA not in tekst and "„Prywatna: Ola”" in tekst and not karty()
    czlowiek_loguje_sie(moje()["Prywatna: Ola"]["id"], OLI)
    tekst, blad = wywolaj(o, "przegladarka_odczyt")
    assert not blad and LIST in tekst and OLI in tekst and MOJA not in tekst and not karty()
    assert not wybor.poczta_w(GLOWNA)


def test_wspolna_z_poczta_wlasciciela_czeka_na_jego_zgode(strona, slack):  # noqa: F811
    otworz(zlecenie(), strona, przegladarka="Główna")
    czlowiek_loguje_sie(GLOWNA, MOJA)
    assert LIST in otworz(zlecenie(), strona, przegladarka="Główna")[0]

    tekst, blad = otworz(oli(), strona)
    assert blad and LIST not in tekst and MOJA not in tekst
    tekst, blad = otworz(oli(), strona, skrzynka="wspolna")
    assert not blad and "Właściciel dostał kartę" in tekst and LIST not in tekst and MOJA not in tekst
    assert len(karty()) == 1
    assert szkice.zatwierdz(karty()[0].id, ANIA, wybor="zawsze").ok
    tekst, blad = otworz(oli("2.0"), strona)
    assert not blad and LIST in tekst
