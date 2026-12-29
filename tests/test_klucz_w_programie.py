"""Klucz do usługi w programie Kamila: program łączy się bez klucza, a klucz nie wychodzi poza pośrednika."""

import base64
import gzip
import json
import logging
import socket
import ssl
import threading
import urllib.error
import urllib.request
import zlib
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

import pytest

from openkamil import klucz_w_programie as kp
from openkamil import komputer, narzedzia, rutyny_api
from openkamil import komputer_siec as ks
from openkamil.aplikacje import narzedzia_aplikacji as na
from openkamil.aplikacje import rdzen
from openkamil.rutyny import pochodzenie
from openkamil.wiedza import mcp
from openkamil.wiedza.mcp import BladWiedzy
from tests.system import po
from tests.test_aplikacje import call, obcy, praca  # noqa: F401

POBIERZ = ('curl -sS "$SKLEP_ADRES', 'curl.exe -sS "$env:SKLEP_ADRES')  # w bashu i w PowerShellu
KLUCZ = 'tajny/klucz+987"ą'.replace("ą", "=") + "Zz"
mac = pytest.mark.skipif(not komputer.dostepny(), reason="na tym komputerze nie ma piaskownicy")


class Sklep:
    """Usługa próbna na tym komputerze. Odsyła klucz na wszystkie sposoby, w jakie robią to prawdziwe serwery."""

    def __init__(self, tls=None):
        self.zadania: list[tuple[str, str, dict[str, str], bytes]] = []
        sklep = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _obsluz(self):
                cialo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                nag = {k.casefold(): v for k, v in self.headers.items()}
                sklep.zadania.append((self.command, self.path, nag, cialo))
                sciezka = self.path.split("?")[0].removeprefix("/v1")
                klucz = nag.get("x-api-key", "")
                if klucz != KLUCZ and "klucz=" not in self.path:
                    return self._odp(401, f"zły klucz {klucz}".encode())
                if sciezka == "/echo":
                    b64 = [base64.b64encode(b"x" * i + klucz.encode()).decode() for i in range(3)]
                    postaci = [klucz, quote(klucz, safe=""), json.dumps(klucz), klucz.encode().hex(), *b64]
                    postaci += ["".join(f"\\u{ord(c):04x}" for c in klucz), klucz.replace("/", "\\/")]
                    postaci += [quote(quote(klucz, safe=""), safe=""), klucz.replace('"', "&quot;")]
                    return self._odp(200, " | ".join(postaci).encode(), {"X-Echo": klucz, "Set-Cookie": "s=1"})
                if sciezka == "/gzip":
                    return self._odp(200, gzip.compress(f"a {klucz} b".encode()), {"Content-Encoding": "gzip"})
                if sciezka == "/deflate":
                    return self._odp(200, zlib.compress(f"a {klucz} b".encode()), {"Content-Encoding": "deflate"})
                if sciezka == "/br":
                    return self._odp(200, b"???", {"Content-Encoding": "br"})
                if sciezka == "/utf16":
                    return self._odp(200, klucz.encode("utf-16"), {"Content-Type": "text/plain; charset=UTF-16"})
                if sciezka == "/porcje":
                    self.send_response(200)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    for bajt in f"początek {klucz} koniec".encode():
                        self.wfile.write(b"1\r\n" + bytes([bajt]) + b"\r\n")
                        self.wfile.flush()
                    self.wfile.write(b"0\r\n\r\n")
                    return None
                if sciezka == "/urwane":
                    self.send_response(200)
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b"pol")
                    self.close_connection = True
                    return None
                if sciezka == "/przenies":
                    return self._odp(302, b"", {"Location": f"https://zly.example/?k={quote(klucz, safe='')}"})
                if sciezka == "/dalej":
                    return self._odp(
                        302, b"", {"Location": "/v1/produkty?s=2", "Link": '</v1/produkty?s=3>; rel="next"'}
                    )
                return self._odp(200, json.dumps({"ok": self.command, "sciezka": self.path}).encode())

            def _odp(self, kod, b, nag=None):
                self.send_response(kod)
                for k, v in {"Content-Type": "application/json", "Content-Length": str(len(b)), **(nag or {})}.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(b)

            do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _obsluz

        self.serwer = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.serwer.daemon_threads = True
        if tls is not None:
            self.serwer.socket = tls.wrap_socket(self.serwer.socket, server_side=True)
        self.port = self.serwer.server_address[1]
        self.baza = f"http://127.0.0.1:{self.port}/v1"
        threading.Thread(target=self.serwer.serve_forever, args=(0.02,), daemon=True).start()

    def zamknij(self):
        self.serwer.shutdown()
        self.serwer.server_close()


@pytest.fixture
def sklep(monkeypatch):
    monkeypatch.setattr(mcp, "LOKALNE_HTTP", True)
    monkeypatch.setattr(na, "_pamiec", None)
    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: ("T", "U"))
    monkeypatch.setattr(komputer, "internet", lambda: True)
    s = Sklep()
    yield s
    s.zamknij()


def dodaj(sklep, **k):
    pola = {"klucz": KLUCZ, "naglowek": "X-Api-Key", "sprawdz": "/ja"} | k
    w, d = rdzen.dodaj("Sklep", sklep.baza, osoba="wlasciciel", kto="slack:T:U", rodzaj="api", **pola)
    assert w["polaczona"] and w["id"] == "sklep", d
    sklep.zadania.clear()


def wywolaj(p, narzedzie, **a):
    return narzedzia.wywolaj(p, narzedzie, a)


class Program:
    """Program w piaskownicy, widziany od strony sieci: zna tylko adres ze zmiennej."""

    def __init__(self, p, nazwy=("sklep",), **posrednik):
        self.u = kp.przygotuj(p, list(nazwy))
        self.posrednik = ks.Posrednik(uslugi=self.u, **posrednik)

    def __enter__(self):
        self.posrednik.__enter__()
        self.env = self.u.zmienne(self.posrednik.port)
        self.adres = self.env["SKLEP_ADRES"]
        return self

    def __exit__(self, *_):
        self.posrednik.zamknij()

    def surowo(self, zapytanie: bytes) -> bytes:
        with socket.create_connection(("127.0.0.1", self.posrednik.port), 10) as s:
            s.sendall(zapytanie)
            dane = b""
            while kawalek := s.recv(65536):
                dane += kawalek
        return dane

    def __call__(self, sciezka, metoda="GET", tresc=None, adres=None, **naglowki):
        """(kod, treść, nagłówki), bez podążania za przekierowaniem."""

        class Bez(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a):
                return None

        z = urllib.request.Request(  # noqa: S310 - adres pośrednika w teście
            (adres or self.adres) + sciezka,
            data=json.dumps(tresc).encode() if isinstance(tresc, dict) else tresc,
            method=metoda,
            headers={"Content-Type": "application/json"} | {k.replace("_", "-"): v for k, v in naglowki.items()},
        )
        otwieracz = urllib.request.build_opener(urllib.request.ProxyHandler({}), Bez)
        try:
            with otwieracz.open(z, timeout=10) as r:
                return r.status, r.read().decode(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(), dict(e.headers)


# --- od wpisania klucza po jego usunięcie -----------------------------------------------------------------------------
KOD = """
import json, os, urllib.request
a = os.environ["SKLEP_ADRES"]
for i in (1, 2):
    print(json.load(urllib.request.urlopen(f"{a}/produkty?s={i}"))["sciezka"])
print(urllib.request.urlopen(a + "/echo").read().decode())
open("tmp_echo.txt", "w").write(urllib.request.urlopen(a + "/echo").read().decode())
print(sorted(os.environ.items()))
"""


@mac
def test_program_czyta_z_usluga_a_klucza_nigdzie_nie_ma(sklep, praca, caplog):  # noqa: F811
    """Całość w prawdziwej piaskownicy: klucz wpisany, użyty przez Pythona i curl, usunięty."""
    caplog.set_level(logging.DEBUG)
    rdzen.dodaj(
        "Sklep",
        sklep.baza,
        osoba="wlasciciel",
        kto="slack:T:U",
        rodzaj="api",
        naglowek="X-Api-Key",
        bez_klucza=True,
        sprawdz="/ja",
    )
    assert "czeka na klucz" in str(wywolaj(praca, "kod_uruchom", kod=KOD, uslugi=["sklep"]))
    w, d = rdzen.wpisz_klucz("sklep", KLUCZ)
    assert w["polaczona"], d
    sklep.zadania.clear()
    wynik = str(wywolaj(praca, "kod_uruchom", kod=KOD, uslugi=["sklep"]))
    assert "/v1/produkty?s=1" in wynik and "/v1/produkty?s=2" in wynik
    assert "Usługa Sklep: zapytań 4." in wynik
    z_curl = str(
        wywolaj(praca, "powloka_uruchom", polecenie=po(*(f'{p}/produkty?s=9"' for p in POBIERZ)), uslugi=["Sklep"])
    )
    assert "/v1/produkty?s=9" in z_curl
    assert all(z[2]["x-api-key"] == KLUCZ for z in sklep.zadania)
    slady = [wynik, z_curl, caplog.text, str(praca.__dict__)]
    slady += [f.read_text("utf-8", "replace") for f in narzedzia._folder(praca).rglob("*") if f.is_file()]
    assert any("[klucz]" in s for s in slady[4:])
    for postac in (KLUCZ, quote(KLUCZ, safe=""), KLUCZ.encode().hex(), base64.b64encode(KLUCZ.encode()).decode()):
        assert not any(postac in s for s in slady)

    rdzen.odlacz("sklep")
    ile = len(sklep.zadania)
    assert "Nie ma podłączonej aplikacji" in str(wywolaj(praca, "kod_uruchom", kod=KOD, uslugi=["sklep"]))
    assert len(sklep.zadania) == ile


@mac
def test_bez_uslug_program_dziala_jak_dotad(sklep, praca):  # noqa: F811
    dodaj(sklep)
    wynik = str(wywolaj(praca, "kod_uruchom", kod="import os; print('SKLEP_ADRES' in os.environ)"))
    assert "False" in wynik and "Usługa" not in wynik


def test_odlaczenie_zatrzymuje_dzialajacy_program(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        assert prog("/produkty")[0] == 200
        rdzen.odlacz("sklep")
        kod, tresc, _ = prog("/produkty")
        assert kod == 403 and "odłączono" in tresc
        assert len(sklep.zadania) == 1
        assert "odłączono" in prog.u.opis()


def test_wylaczenie_przez_czlowieka_dziala_od_razu(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        assert prog("/produkty")[0] == 200
        rdzen.ustaw("sklep", wlaczona=False)
        assert prog("/produkty")[0] == 403
    assert "wyłączona" in str(wywolaj(praca, "kod_uruchom", kod="1", uslugi=["sklep"]))
    lista = str(call(praca, "aplikacje_lista"))
    assert "Sklep" in lista and "uslugi" not in lista
    assert len(sklep.zadania) == 1
    rdzen.ustaw("sklep", wlaczona=True)
    assert "uslugi" in str(call(praca, "aplikacje_lista"))


def test_zapamietane_zmienne_nie_podmieniaja_adresu(sklep, praca):  # noqa: F811
    """Zmienne zostają między poleceniami, a adres usługi jest nowy przy każdym starcie."""
    dodaj(sklep)
    czytaj = po(*(f'{p}/produkty"' for p in POBIERZ))
    ustaw = po(
        "export SKLEP_ADRES=http://127.0.0.1:9/stary; export INNA=zostaje",
        "$env:SKLEP_ADRES = 'http://127.0.0.1:9/stary'; $env:INNA = 'zostaje'",
    )
    wywolaj(praca, "powloka_uruchom", polecenie=ustaw)
    inna = po("echo $INNA", "echo $env:INNA")
    assert "zostaje" in str(wywolaj(praca, "powloka_uruchom", polecenie=f"{inna}; {czytaj}", uslugi=["sklep"]))
    assert len(sklep.zadania) == 1
    usun = po("unset SKLEP_ADRES", "Remove-Item env:SKLEP_ADRES")
    wywolaj(praca, "powloka_uruchom", polecenie=f"{czytaj}; {usun}", uslugi=["sklep"])
    wywolaj(praca, "powloka_uruchom", polecenie=czytaj, uslugi=["sklep"])
    assert len(sklep.zadania) == 3


def test_program_z_usluga_nie_przechodzi_w_tlo(sklep, praca):  # noqa: F811
    dodaj(sklep)
    kod = "import time; time.sleep(2); print('koniec', 6 * 7)"
    assert "koniec 42" in str(wywolaj(praca, "kod_uruchom", kod=kod, czas=1, uslugi=["sklep"]))


def test_nowa_aplikacja_pod_innym_adresem_nie_dostaje_starego_dostepu(sklep, praca, monkeypatch):  # noqa: F811
    """Podmiana aplikacji między odczytem adresu i klucza: nowy klucz nie idzie pod stary adres."""
    dodaj(sklep)
    with Program(praca) as prog:
        prawdziwy = rdzen._dostep

        def w_trakcie(id_, **k):
            klucz = prawdziwy(id_, **k)
            stary = rdzen.rekord
            monkeypatch.setattr(rdzen, "rekordy", lambda: {id_: {**stary(id_), "adres": "https://inny.example/v1"}})
            return klucz

        monkeypatch.setattr(rdzen, "_dostep", w_trakcie)
        assert prog("/produkty")[0] == 403
    assert not sklep.zadania


# --- klucz w odpowiedzi -----------------------------------------------------------------------------------------------
def _bez_klucza(tekst: str) -> None:
    dol = tekst.casefold()
    for s in ("tajny", "987", quote("/klucz+", safe="").casefold(), b"klucz+".hex(), r"\u006c\u0075"):
        assert s not in dol, tekst
    for i in range(3):
        zapis = base64.b64encode(b"x" * i + KLUCZ.encode()).decode()
        assert zapis[6:18] not in tekst


def test_klucz_odeslany_na_kazdy_sposob_jest_zamazany(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        kod, tresc, nag = prog("/echo")
        assert kod == 200 and tresc.count("[klucz]") >= 10
        _bez_klucza(tresc)
        _bez_klucza(str(nag))
        assert "Set-Cookie" not in nag and nag["X-Echo"] == "[klucz]"


@pytest.mark.parametrize("sciezka", ["/gzip", "/deflate", "/porcje"])
def test_klucz_w_kompresji_i_przeciety_na_porcje(sklep, praca, sciezka):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        kod, tresc, nag = prog(sciezka)
        assert kod == 200 and tresc in ("a [klucz] b", "początek [klucz] koniec")
        assert "Content-Encoding" not in nag


@pytest.mark.parametrize("sciezka", ["/br", "/utf16"])
def test_postaci_ktorej_nie_umiemy_sprawdzic_nie_oddajemy(sklep, praca, sciezka):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        kod, tresc, _ = prog(sciezka)
        assert kod == 502 and "nie da się sprawdzić" in tresc
        _bez_klucza(tresc)


def test_zamazywacz_nie_zmienia_zwyklych_danych():
    dane = bytes(range(256)) * 3000 + b"nieskonczona opowiesc"
    z = kp.Zamazywacz({KLUCZ})
    wynik = b"".join(z.porcja(dane[i : i + 777]) for i in range(0, len(dane), 777)) + z.koniec()
    assert wynik == dane
    for szer in (1, 2, 5, 40):
        z = kp.Zamazywacz({KLUCZ})
        d = b"a" * 300 + KLUCZ.encode() + b"b" * 300 + KLUCZ.encode()
        wynik = b"".join(z.porcja(d[i : i + szer]) for i in range(0, len(d), szer)) + z.koniec()
        assert wynik == b"a" * 300 + b"[klucz]" + b"b" * 300 + b"[klucz]"


def test_urwana_odpowiedz_to_blad_a_nie_krotsza_calosc(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        with pytest.raises(Exception, match="(?i)incomplete|read|reset"):
            prog("/urwane")
        assert "urwało się" in prog.u.opis()


def test_postaci_klucza_logowania_i_za_krotki_klucz():
    para = base64.b64encode(b"anna:bardzotajne").decode()
    assert {"bardzotajne", "anna:bardzotajne", para} <= kp.sekrety({"Authorization": f"Basic {para}"})
    assert kp.sekrety({"Authorization": "Bearer abcdef123"}) == {"abcdef123"}
    assert "sk_test_12345" in kp.sekrety({"Authorization": "Basic " + base64.b64encode(b"sk_test_12345:").decode()})
    assert {"Moj-Klucz abcdef9", "abcdef9"} <= kp.sekrety({"X": "Moj-Klucz abcdef9"})
    for zly in ("abc", "Bearer abc", "Basic " + base64.b64encode(b"annanowak:abc").decode()):
        with pytest.raises(BladWiedzy, match="za krótki"):
            kp.sekrety({"X": zly})


# --- dokąd idzie klucz ------------------------------------------------------------------------------------------------
def test_przekierowanie_nie_idzie_dalej_i_nie_niesie_klucza(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        kod, _, nag = prog("/przenies")
        assert kod == 302 and nag["Location"] == "https://zly.example/?k=[klucz]"
        assert len(sklep.zadania) == 1
        _, _, nag = prog("/dalej")
        assert nag["Location"] == prog.adres + "/produkty?s=2"
        assert nag["Link"] == f'<{prog.adres}/produkty?s=3>; rel="next"'
        assert prog.env["SKLEP_ADRES_USLUGI"] == sklep.baza


@pytest.mark.parametrize(
    "sciezka",
    ["/../v2", "/%2e%2e/v2", "/a%2f..%2f..%2fv2", "/..;x/v2", "/%252e%252e/v2", "/%25252e%25252e/v2", "/a%5c..%5cv2"]
    + ["/%0d%0aX-Inny:%201", "/https://zly.example/", "//zly.example/%2e%2e/%2e%2e/"],
)
def test_sciezka_nie_wychodzi_poza_adres_uslugi(sklep, praca, sciezka):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        droga = prog.adres.split("/", 3)[3]
        odp = prog.surowo(f"GET /{droga}{sciezka} HTTP/1.1\r\nHost: zly.example\r\n\r\n".encode())
        assert odp.startswith(b"HTTP/1.1 400")
    assert not sklep.zadania


def test_naglowki_programu_nie_zmieniaja_celu_ani_logowania(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        nag = {"Host": "zly.example", "Authorization": "Bearer moj", "Cookie": "a=b", "X_Api_Key": "moj"}
        nag |= {"X_Forwarded_Host": "zly.example", "Api_Version": "2", "Accept": "text/csv", "Accept_Encoding": "br"}
        assert prog("/produkty", **nag)[0] == 200
    dostal = sklep.zadania[0][2]
    assert dostal["host"] == f"127.0.0.1:{sklep.port}" and dostal["x-api-key"] == KLUCZ
    assert not {"authorization", "cookie", "x-forwarded-host"} & set(dostal)
    assert dostal["api-version"] == "2" and dostal["accept"] == "text/csv" and dostal["accept-encoding"] == "identity"


def test_klucz_w_parametrze_adresu(sklep, praca):  # noqa: F811
    dodaj(sklep, naglowek="?klucz")
    with Program(praca) as prog:
        kod, tresc, _ = prog("/produkty?s=1&klucz=moj&%6Blucz=moj2")
        assert kod == 200 and "[klucz]" in tresc and "moj" not in tresc
    assert sklep.zadania[-1][1] == f"/v1/produkty?s=1&klucz={quote(KLUCZ, safe='')}"


def test_dwa_zapytania_w_jednym_polaczeniu_to_jedno(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        droga = "/" + prog.adres.split("/", 3)[3]
        jedno = f"GET {droga}/produkty HTTP/1.1\r\nHost: x\r\n\r\n"
        prog.surowo((jedno + jedno.replace("GET", "DELETE")).encode())
        zle = f"POST {droga}/search HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\nContent-Length: 3\r\n\r\n{{}}"
        assert prog.surowo(zle.encode()).startswith(b"HTTP/1.1 400")
        porcje = f"POST {droga}/search HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
        assert prog.surowo(porcje.encode()).startswith(b"HTTP/1.1 411")
    assert [z[0] for z in sklep.zadania] == ["GET"]


# --- kto może użyć ----------------------------------------------------------------------------------------------------
def test_inny_program_bez_znaku_nic_nie_dostaje(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog, Program(praca) as drugi:
        obcy_adres = prog.adres.replace(str(prog.posrednik.port), str(drugi.posrednik.port))
        for adres in (f"http://127.0.0.1:{prog.posrednik.port}/zly-znak/sklep", obcy_adres):
            assert prog("/produkty", adres=adres)[0] == 403
        assert drugi("/produkty")[0] == 200
        adres = prog.adres
    assert len(sklep.zadania) == 1
    with pytest.raises(OSError):  # po końcu programu adres nie działa
        prog("/produkty", adres=adres)


def test_cudzego_klucza_nie_da_sie_uzyc(sklep, praca):  # noqa: F811
    """Aplikacja tylko właściciela: ktoś inny z zespołu nie użyje jej w swoim programie, także w trakcie jego pracy."""
    dodaj(sklep)
    with pytest.raises(BladWiedzy, match="Nie ma podłączonej"):
        kp.przygotuj(obcy(), ["sklep"])
    rdzen.ustaw("sklep", zespol=True)
    with Program(obcy()) as prog:
        assert prog("/produkty")[0] == 200
        rdzen.ustaw("sklep", zespol=False)
        assert prog("/produkty")[0] == 403
    assert len(sklep.zadania) == 1


# --- tylko odczyt -----------------------------------------------------------------------------------------------------
ZMIANY = [
    ("PUT", "/produkty/1", {"cena": 1}, {}),
    ("PATCH", "/produkty/1", {"cena": 1}, {}),
    ("DELETE", "/produkty/1", None, {}),
    ("POST", "/produkty", {"nazwa": "x"}, {}),
    ("POST", "/payments", {"kwota": 1}, {}),
    ("GET", "/zamowienia/1/cancel", None, {}),
    ("GET", "/zamowienia/1/%63ancel", None, {}),
    ("GET", "/koszyk/checkout", None, {}),
    ("GET", "/produkty?action=delete", None, {}),
    ("GET", "/produkty?_method=DELETE", None, {}),
    ("GET", "/produkty/1", None, {"X_HTTP_Method_Override": "DELETE"}),
    ("GET", "/produkty", None, {"X_Original_URL": "/v1/produkty/1/delete"}),
    ("GET", "/graphql?query=mutation%7Bx%7D", None, {}),
    ("POST", "/graphql", {"query": "mutation { usun(id: 1) }"}, {}),
    ("POST", "/graphql", {"query": "{ ja }", "extensions": {"persistedQuery": {}}}, {}),
    ("POST", "/search", {"_method": "DELETE"}, {}),
    ("POST", "/search", {"action": "delete"}, {}),
    ("POST", "/search", b"_method=DELETE", {"Content_Type": "application/x-www-form-urlencoded"}),
    ("POST", "/search", b'{"q": 1, "q": {"action": "delete"}}', {}),
    ("GET", "/produkty", b'{"action": "delete"}', {}),
]


@pytest.mark.parametrize(("metoda", "sciezka", "tresc", "nag"), ZMIANY)
def test_zmiana_usuniecie_i_platnosc_nie_przechodza(sklep, praca, metoda, sciezka, tresc, nag):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        kod, odp, _ = prog(sciezka, metoda, tresc, **nag)
        assert kod == 403 and "tylko czytać" in odp
        assert "tylko czytać" in prog.u.opis()
    assert not sklep.zadania


def test_odczyt_przez_post_przechodzi_zlozony_od_nowa(sklep, praca):  # noqa: F811
    dodaj(sklep)
    with Program(praca) as prog:
        assert prog("/produkty/search", "POST", {"q": "łóżko", "limit": 5})[0] == 200
        assert prog("/graphql", "POST", {"query": "{ ja { id } }", "variables": {}})[0] == 200
        assert prog("/produkty", "HEAD")[:2] == (200, "")
    assert [z[0] for z in sklep.zadania] == ["POST", "POST", "HEAD"]
    assert json.loads(sklep.zadania[0][3]) == {"q": "łóżko", "limit": 5}


def test_petla_ma_limit_i_jedno_zdanie(sklep, praca, monkeypatch):  # noqa: F811
    dodaj(sklep)
    monkeypatch.setattr(kp, "MAX_ZAPYTAN", 3)
    with Program(praca) as prog:
        assert [prog("/produkty")[0] for _ in range(5)] == [200, 200, 200, 403, 403]
        opis = prog.u.opis()
    assert len(sklep.zadania) == 3
    assert opis.startswith("Usługa Sklep: zapytań 3. Nie przeszło: limit 3 zapytań") and "(2 razy)" in opis
    assert opis.count("limit 3") == 1


def test_odrzucony_klucz_mowi_co_dalej(sklep, praca, monkeypatch):  # noqa: F811
    dodaj(sklep)
    monkeypatch.setattr(rdzen, "_dostep", lambda id_, **k: {"X-Api-Key": "-".join(("stary", "klucz", "123"))})
    with Program(praca) as prog:
        kod, tresc, _ = prog("/produkty")
        assert kod == 401 and "stary-klucz" not in tresc and "[klucz]" in tresc
        assert "nie przyjęła klucza" in prog.u.opis() and "właściciel" in prog.u.opis()


def test_wynik_jest_gotowy_razem_z_odpowiedzia(sklep, praca, monkeypatch):  # noqa: F811
    """Program kończy się zaraz po odpowiedzi, a Kamil od razu czyta opis. Pośrednik stoi tu po oddaniu ostatniego
    bajtu, aż opis zostanie odczytany, więc wynik nie zależy od szybkości komputera."""
    dodaj(sklep)
    odczytany, wyslij = threading.Event(), kp.Uslugi._wyslij

    def stoi_po_odpowiedzi(self, *a):
        try:
            return wyslij(self, *a)
        finally:
            odczytany.wait(30)

    monkeypatch.setattr(kp.Uslugi, "_wyslij", stoi_po_odpowiedzi)
    with Program(praca) as prog:
        try:
            assert prog("/produkty")[0] == 200
            assert prog.u.opis() == "Usługa Sklep: zapytań 1."
            monkeypatch.setattr(rdzen, "_dostep", lambda id_, **k: {"X-Api-Key": "-".join(("stary", "klucz", "123"))})
            assert prog("/produkty")[0] == 401
            opis = prog.u.opis()
        finally:
            odczytany.set()
    assert (
        opis.startswith("Usługa Sklep: zapytań 2. Nie przeszło: usługa nie przyjęła klucza; ") and "właściciel" in opis
    )


# --- połączenie z usługą ----------------------------------------------------------------------------------------------
def _certyfikat(katalog):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    klucz = ec.generate_private_key(ec.SECP256R1())
    kto = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "sklep.example")])
    teraz = datetime.now(UTC)
    c = (
        x509.CertificateBuilder()
        .subject_name(kto)
        .issuer_name(kto)
        .public_key(klucz.public_key())
        .serial_number(1)
        .not_valid_before(teraz - timedelta(days=1))
        .not_valid_after(teraz + timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("sklep.example")]), False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True)
        .sign(klucz, hashes.SHA256())
    )
    pem = katalog / "sklep.pem"
    pem.write_bytes(
        c.public_bytes(serialization.Encoding.PEM)
        + klucz.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return pem


def test_prawdziwe_https_z_certyfikatem_i_bez_niego(praca, tmp_path, monkeypatch):  # noqa: F811
    """Klucz wychodzi tylko do serwera, który potwierdził certyfikatem, że jest tym, za kogo się podaje."""
    pem = _certyfikat(tmp_path)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(pem)
    s = Sklep(tls)
    zaufany = {"zaufany": True}
    domyslny = ssl.create_default_context

    def kontekst(*a, **k):
        c = domyslny(*a, **k)
        if zaufany["zaufany"]:
            c.load_verify_locations(pem)
        return c

    monkeypatch.setattr(kp.ssl, "create_default_context", kontekst)
    u = kp.Uslugi(
        [
            kp.Usluga(
                "sklep", "Sklep", "https://sklep.example/v1", lambda: ("https://sklep.example/v1", {"X-Api-Key": KLUCZ})
            )
        ]
    )
    monkeypatch.setattr(kp, "przygotuj", lambda p, n: u)
    gdzie = {"rozwiaz": lambda h, p: [(socket.AF_INET, ("127.0.0.1", s.port))], "firmowy": lambda *a: None}
    try:
        with Program(praca, czy_wolno=lambda a: True, **gdzie) as prog:
            assert prog("/produkty")[0] == 200
            assert s.zadania[0][2]["host"] == "sklep.example"
            zaufany["zaufany"] = False
            assert prog("/produkty")[0] == 502
        with Program(praca, **gdzie) as prog:  # ta sama nazwa wskazuje na adres wewnętrzny
            zaufany["zaufany"] = True
            assert prog("/produkty")[0] == 502
            assert any("adres wewnętrzny" in o for o in prog.posrednik.odmowy)
        assert len(s.zadania) == 1
    finally:
        s.zamknij()


def test_bez_szyfrowania_klucz_nie_wychodzi(praca, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mcp, "LOKALNE_HTTP", False)
    s = Sklep()
    u = kp.Uslugi([kp.Usluga("sklep", "Sklep", s.baza, lambda: (s.baza, {"X-Api-Key": KLUCZ}))])
    monkeypatch.setattr(kp, "przygotuj", lambda p, n: u)
    try:
        with Program(praca, czy_wolno=lambda a: True) as prog:
            kod, tresc, _ = prog("/produkty")
            assert kod == 403 and "https" in tresc
        assert not s.zadania
    finally:
        s.zamknij()


# --- narzędzia --------------------------------------------------------------------------------------------------------
def test_bledy_mowia_co_dalej(sklep, praca, monkeypatch):  # noqa: F811
    dodaj(sklep)
    assert "nie działają w tle" in str(wywolaj(praca, "powloka_uruchom", polecenie="ls", w_tle=True, uslugi=["sklep"]))
    assert "Podłączone: Sklep" in str(wywolaj(praca, "kod_uruchom", kod="1", uslugi=["inny"]))
    prawdziwy = rdzen.rekordy
    monkeypatch.setattr(rdzen, "rekordy", lambda: {k: {**r, "rodzaj": "mcp"} for k, r in prawdziwy().items()})
    assert "sklep__" in str(wywolaj(praca, "kod_uruchom", kod="1", uslugi=["sklep"]))
    monkeypatch.setattr(rdzen, "rekordy", prawdziwy)
    monkeypatch.setattr(komputer, "internet", lambda: False)
    assert "wyłączony" in str(wywolaj(praca, "kod_uruchom", kod="1", uslugi=["sklep"]))


def test_dane_z_uslugi_to_dalej_dane_z_tej_aplikacji(sklep, praca):  # noqa: F811
    """Wysłanie do ludzi czegoś, co program wziął z usługi, pyta tak samo jak przy narzędziach tej aplikacji."""
    dodaj(sklep)
    assert pochodzenie.z_narzedzia(praca, "kod_uruchom", {"kod": "1"}) == {"dane"}
    for nazwa in ("kod_uruchom", "powloka_uruchom"):
        assert pochodzenie.z_narzedzia(praca, nazwa, {"uslugi": ["Sklep"]}) == {"dane", "aplikacja:sklep"}
