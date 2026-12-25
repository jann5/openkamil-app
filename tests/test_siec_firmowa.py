"""Firma z pośrednikiem sieciowym (proxy): programy AI i polecenia Kamila wychodzą przez niego, a hasło nie wycieka."""

import base64
import http.server
import json
import logging
import os
import socket
import sys
import threading
from pathlib import Path

import pytest

from openkamil import komputer, siec_firmowa
from openkamil import komputer_siec as ks

from .test_komputer_siec import _pobierz, serwer  # noqa: F401  (fixture)

sys.path.insert(0, str(Path(__file__).parent / "providers"))
from helpers import fake_adapter, new_store  # noqa: E402

from openkamil.providers import RunRequest  # noqa: E402

HASLO = "Zima%402026"  # w adresie zapisane po internetowemu, naprawdę Zima@2026
KTO = "Basic " + base64.b64encode(b"kamil:Zima@2026").decode()


class _Proxy(http.server.BaseHTTPRequestHandler):
    """Pośrednik firmy: wpuszcza z hasłem, zapisuje, o co proszono, a każdą nazwę prowadzi do serwera testowego."""

    def _wpusc(self):
        self.server.prosby.append((self.command, self.path))
        if self.headers.get("Proxy-Authorization") != KTO:
            self.send_error(407)
            return None
        if "zakazane" in self.path:
            self.send_error(403)
            return None
        return socket.create_connection(("127.0.0.1", self.server.cel), 5)

    def do_CONNECT(self):
        if (s := self._wpusc()) is None:
            return
        self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Firma: tak\r\n\r\n")
        s.sendall(self.connection.recv(65536))
        while dane := s.recv(65536):
            self.connection.sendall(dane)
        s.close()
        self.close_connection = True

    def do_GET(self):
        if (s := self._wpusc()) is None:
            return
        s.close()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"przez firme")

    def log_message(self, *_):
        pass


@pytest.fixture
def firma(serwer, monkeypatch):  # noqa: F811
    for k in [k for k in os.environ if k.lower().endswith("_proxy") or k in siec_firmowa.CERTYFIKATY]:
        monkeypatch.delenv(k)
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Proxy)
    s.prosby, s.cel = [], serwer
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.adres = f"http://kamil:{HASLO}@127.0.0.1:{s.server_address[1]}"
    monkeypatch.setenv("HTTPS_PROXY", s.adres)
    monkeypatch.setenv("http_proxy", s.adres)
    yield s
    s.shutdown()
    s.server_close()


def _dns(adres="93.184.216.34"):
    return lambda host, port: [(socket.AF_INET, (adres, port))]


def _nieznana(host, port):
    raise socket.gaierror("nie ma takiej nazwy")


# --- programy AI ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("dostawca", ["claude", "codex"])
def test_program_ai_wychodzi_przez_firme_a_do_kamila_wprost(firma, serwer, dostawca):  # noqa: F811
    store = new_store()
    konto = store.account(dostawca, "ania", owner="U_ANIA")
    polecenie = f"SIEC:http://api.dostawca.example/v1 http://127.0.0.1:{serwer}/mcp"
    zd = list(fake_adapter(dostawca, store).run(konto, RunRequest(prompt=polecenie, cwd=str(konto.home))))
    assert "przez firme | ok z serwera" in " ".join(z.text for z in zd if z.kind == "text")
    assert firma.prosby == [("GET", "http://api.dostawca.example/v1")]


def test_blad_programu_ai_nie_pokazuje_hasla(firma):
    store = new_store()
    konto = store.account("claude", "ania", owner="U_ANIA")
    zd = list(
        fake_adapter("claude", store).run(
            konto, RunRequest(prompt="SIEC:http://zakazane.example/", cwd=str(konto.home))
        )
    )
    razem = " ".join(z.text for z in zd)
    assert "BLAD" in razem and "***@127.0.0.1" in razem and HASLO not in razem and "Zima" not in razem


def _oba(*nazwy: str) -> list[str]:
    """Programy czytają zmienne w obu pisowniach. Windows nie rozróżnia wielkości liter: tam jedna wystarcza."""
    return [*nazwy, *(() if sys.platform == "win32" else (n.lower() for n in nazwy))]


def test_logowanie_limity_i_konto_z_komputera_maja_te_sama_siec(firma, monkeypatch, tmp_path):
    cert = tmp_path / "firma.pem"
    cert.write_text("x")
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    store = new_store()
    for dostawca in ("claude", "codex"):
        konto = store.account(dostawca, "ania", owner="U_ANIA")
        ad = fake_adapter(dostawca, store)
        for env in (ad.login_env(konto), ad._env(konto), store.system_env(dostawca)):
            assert {env[k] for k in _oba("HTTPS_PROXY", "HTTP_PROXY")} == {firma.adres}
            assert {env[k] for k in _oba("NO_PROXY")} == {"localhost,127.0.0.1,::1"}
            assert env["NODE_EXTRA_CA_CERTS"] == env["SSL_CERT_FILE"] == str(cert)


def test_zmienne_dla_programow():
    dla = siec_firmowa.dla_programu_ai
    assert dla({"PATH": "/bin", "NO_PROXY": "x"}) == {}  # zwykły komputer: bez zmian
    z = dla({"HTTP_PROXY": "proxy.firma.pl:8080", "no_proxy": ".firma.pl 10.0.0.0/8"})
    assert {z[k] for k in _oba("HTTPS_PROXY")} == {"http://proxy.firma.pl:8080"}  # jak połączenie ze Slackiem
    assert z["NO_PROXY"] == ".firma.pl,10.0.0.0/8,localhost,127.0.0.1,::1"
    assert dla({"HTTPS_PROXY": "http://p:1", "NO_PROXY": "*"})[_oba("NO_PROXY")[-1]] == "*"


def test_certyfikat_podany_dla_claude_dostaje_tez_codex(tmp_path):
    (tmp_path / "f.pem").write_text("x")
    z = siec_firmowa.dla_programu_ai({"NODE_EXTRA_CA_CERTS": str(tmp_path / "f.pem")})
    assert z == {k: str(tmp_path / "f.pem") for k in ("NODE_EXTRA_CA_CERTS", "CODEX_CA_CERTIFICATE")}


# --- brama poleceń ----------------------------------------------------------------------------------------------------
def _tunel(p, host):
    s = socket.create_connection(("127.0.0.1", p.port), 5)
    s.settimeout(5)
    s.sendall(f"CONNECT {host}:443 HTTP/1.1\r\n\r\n".encode())
    odp = s.recv(4096)
    if b" 200 " in odp:
        s.sendall(b"GET / HTTP/1.0\r\n\r\n")
        while dane := s.recv(4096):
            odp += dane
    s.close()
    return odp.decode()


@pytest.mark.parametrize("rozwiaz", [_dns(), _nieznana])  # w części firm zewnętrzne nazwy zna tylko pośrednik
def test_polecenia_wychodza_przez_firme(firma, rozwiaz):
    with ks.Posrednik(rozwiaz=rozwiaz) as p:
        assert _pobierz(p, "http://przyklad.pl/plik?a=1") == (200, b"przez firme")
        assert "ok z serwera" in _tunel(p, "przyklad.pl")
    assert firma.prosby == [("GET", "http://przyklad.pl/plik?a=1"), ("CONNECT", "przyklad.pl:443")]
    assert p.hosty == ["przyklad.pl"] and not p.odmowy


@pytest.mark.parametrize("host", ["metadata.google.internal", "drukarka", "nas.local", "169.254.169.254", "0x7f.1"])
def test_przez_firme_nie_dojdzie_sie_do_sieci_wewnetrznej(firma, host):
    with ks.Posrednik(rozwiaz=_nieznana) as p:
        assert _tunel(p, host).startswith("HTTP/1.1 403")
    with ks.Posrednik(rozwiaz=_dns("10.0.0.5")) as p:
        assert _tunel(p, "intranet.firma.pl").startswith("HTTP/1.1 403")
    assert firma.prosby == []


def test_drugie_zapytanie_w_tym_samym_polaczeniu_nie_dochodzi_do_firmy(firma):
    with ks.Posrednik(rozwiaz=_dns()) as p:
        s = socket.create_connection(("127.0.0.1", p.port), 5)
        s.sendall(b"GET http://a.pl/ HTTP/1.1\r\nHost: a.pl\r\n\r\nGET http://10.0.0.5/ HTTP/1.1\r\n\r\n")
        while s.recv(4096):
            pass
        s.close()
        s = socket.create_connection(("127.0.0.1", p.port), 5)
        s.sendall(b"POST http://b.pl/ HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n")
        assert b"403" in s.recv(4096)
        s.close()
    assert firma.prosby == [("GET", "http://a.pl/")]


def test_odmowa_firmy_mowi_co_sie_stalo_i_nie_zdradza_hasla(firma, monkeypatch):
    with ks.Posrednik(rozwiaz=_dns()) as p:
        assert "nie przepuścił tego adresu (kod 403)" in _tunel(p, "zakazane.pl")
        monkeypatch.setenv("HTTPS_PROXY", firma.adres.replace(HASLO, "zleHaslo"))
        assert "nie przyjął nazwy i hasła" in _tunel(p, "przyklad.pl")
    assert len(p.odmowy) == 2 and "zleHaslo" not in str(p.odmowy)
    assert all(ks.ZADNA_ZGODA in o for o in p.odmowy)  # karta zgody na adres tu nie pomoże


def test_no_proxy_i_nieobslugiwany_posrednik_lacza_wprost(firma, monkeypatch):
    monkeypatch.setenv("NO_PROXY", ".firma.pl,10.0.0.0/8")
    for host in ("crm.firma.pl", "10.1.2.3", "localhost", "127.0.0.1"):
        assert siec_firmowa.wyjscie("https", host) is None
    assert siec_firmowa.wyjscie("https", "przyklad.pl").logowanie == KTO
    assert siec_firmowa.wyjscie("https", "a.pl", {"ALL_PROXY": "socks5://p:1"}) is None


# --- hasło i certyfikat -----------------------------------------------------------------------------------------------
def test_polecenia_nie_dostaja_hasla(firma, monkeypatch, tmp_path):
    from openkamil.ekran import narzedzia_ekranu as ne

    monkeypatch.setenv("npm_config_https_proxy", firma.adres)
    czyste = firma.adres.replace(f"kamil:{HASLO}@", "")
    env = ne._srodowisko_polecenia()
    znane = {k.lower(): v for k, v in env.items()}  # Windows zapisuje nazwy wielkimi literami
    assert znane["https_proxy"] == znane["http_proxy"] == znane["npm_config_https_proxy"] == czyste
    env |= {"PIASKOWNICA": json.dumps(komputer._srodowisko(tmp_path, tmp_path, tmp_path, "z", 5, None))}
    assert HASLO not in str(env) and "Zima" not in str(env)


def test_certyfikat_firmy_dla_polecen_bez_klucza_prywatnego(firma, monkeypatch, tmp_path):
    if not os.path.isfile(komputer.CERTYFIKATY):
        pytest.skip("magazyn certyfikatów macOS")
    pem = "-----BEGIN CERTIFICATE-----\nFIRMA\n-----END CERTIFICATE-----"
    plik = tmp_path / "f.pem"
    plik.write_text(f"-----BEGIN {'PRIVATE'} KEY-----\nTAJNY\n-----END {'PRIVATE'} KEY-----\n{pem}\n")
    monkeypatch.setenv("NODE_EXTRA_CA_CERTS", str(plik))
    env = komputer._srodowisko(tmp_path, tmp_path, tmp_path, "z", 5, None)
    razem = Path(env["SSL_CERT_FILE"]).read_text("latin-1")
    assert env["PIP_CERT"] == env["NODE_EXTRA_CA_CERTS"] == env["SSL_CERT_FILE"]
    assert pem in razem and "TAJNY" not in razem and razem.count("BEGIN CERTIFICATE") > 20


def test_dziennik_bez_hasla(firma):
    from openkamil.logi import Uchwyt, konfiguracja_uvicorna

    assert {h["class"] for h in konfiguracja_uvicorna()["handlers"].values()} == {"openkamil.logi.Uchwyt"}
    try:
        raise OSError(f"proxy {firma.adres} (Zima@2026, {KTO})")
    except OSError:
        r = logging.LogRecord("x", logging.ERROR, "", 0, "adres %s", (firma.adres,), sys.exc_info())
    t = Uchwyt().format(r)
    assert "Traceback" in t and "127.0.0.1" in t
    assert not any(x in t for x in (HASLO, "Zima@2026", KTO.split()[1]))


def test_adres_bez_hasla():
    assert siec_firmowa.bez_hasla("proxy:8080") == "proxy:8080"
    assert siec_firmowa.bez_hasla("http://a:b@proxy:8080/") == "http://proxy:8080/"
    assert siec_firmowa.bez_hasla("http://a:b@proxy:zly") == ""
