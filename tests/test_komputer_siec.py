"""Internet komputera Kamila: pośrednik wpuszcza tylko adresy publiczne i liczy, dokąd program się łączył."""

import http.server
import socket
import threading
import urllib.error
import urllib.request

import pytest

from openkamil import komputer_siec as ks


@pytest.mark.parametrize(
    "adres",
    [
        "127.0.0.1",
        "10.1.2.3",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",  # metadane chmury
        "100.64.0.1",
        "0.0.0.0",  # noqa: S104
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "fd00:ec2::254",
        "::ffff:127.0.0.1",  # IPv4 w IPv6
        "64:ff9b::a00:1",  # NAT64 do 10.0.0.1
        "2002:7f00:1::",  # 6to4
        "nie-adres",
    ],
)
def test_adresy_wewnetrzne_zablokowane(adres):
    assert not ks.publiczny(adres)


@pytest.mark.parametrize("adres", ["1.1.1.1", "8.8.8.8", "2606:4700:4700::1111", "64:ff9b::808:808"])
def test_adresy_publiczne_dozwolone(adres):
    assert ks.publiczny(adres)


class _Serwer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        tresc = b"ok z serwera"
        self.send_response(200)
        self.send_header("Content-Length", str(len(tresc)))
        self.end_headers()
        self.wfile.write(tresc)

    def log_message(self, *_):
        pass


@pytest.fixture
def serwer():
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Serwer)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    s.server_close()


def _rozwiaz_na(port_docelowy):
    """Udawany DNS: każda nazwa to lokalny serwer testowy (bez internetu w testach)."""

    def rozwiaz(host, port):
        return [(socket.AF_INET, ("127.0.0.1", port_docelowy))]

    return rozwiaz


def _pobierz(posrednik, adres):
    otwieracz = urllib.request.build_opener(urllib.request.ProxyHandler({"http": posrednik.adres}))
    try:
        with otwieracz.open(adres, timeout=10) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def test_przepuszcza_publiczny_i_zapisuje_host(serwer):
    with ks.Posrednik(rozwiaz=_rozwiaz_na(serwer), czy_wolno=lambda a: True) as p:
        kod, tresc = _pobierz(p, "http://przyklad.pl/plik")
    assert (kod, tresc) == (200, b"ok z serwera")
    assert p.hosty == ["przyklad.pl"] and p.bajty > 0


def test_nazwa_wskazujaca_na_siec_lokalna_odrzucona(serwer):
    """Zmiana DNS na adres wewnętrzny (np. 127.0.0.1) nie przechodzi: sprawdzamy adres, z którym się łączymy."""
    with ks.Posrednik(rozwiaz=_rozwiaz_na(serwer)) as p:
        kod, tresc = _pobierz(p, "http://zly.example/")
    assert kod == 403 and "adres wewnętrzny" in tresc.decode()
    assert p.odmowy and "zly.example" in p.odmowy[0]


def test_jeden_adres_wewnetrzny_wsrod_publicznych_odrzuca_nazwe():
    def rozwiaz(host, port):
        return [(socket.AF_INET, ("8.8.8.8", port)), (socket.AF_INET, ("10.0.0.5", port))]

    with ks.Posrednik(rozwiaz=rozwiaz) as p:
        kod, _ = _pobierz(p, "http://mieszany.example/")
    assert kod == 403


def test_inne_porty_odrzucone(serwer):
    with ks.Posrednik(rozwiaz=_rozwiaz_na(serwer), czy_wolno=lambda a: True) as p:
        kod, tresc = _pobierz(p, "http://przyklad.pl:22/")
    assert kod == 403 and "port 22" in tresc.decode()


def test_tunel_https_do_adresu_wewnetrznego_odrzucony(serwer):
    with ks.Posrednik(rozwiaz=_rozwiaz_na(serwer)) as p:
        s = socket.create_connection(("127.0.0.1", p.port), 5)
        s.sendall(b"CONNECT metadata.example:443 HTTP/1.1\r\nHost: metadata.example:443\r\n\r\n")
        odp = s.recv(4096).decode()
        s.close()
    assert odp.startswith("HTTP/1.1 403")


def test_limit_bajtow(serwer):
    with ks.Posrednik(rozwiaz=_rozwiaz_na(serwer), czy_wolno=lambda a: True, max_bajtow=10) as p:
        _pobierz(p, "http://przyklad.pl/")
        kod, _ = _pobierz(p, "http://przyklad.pl/")
    assert kod in (403, 502, 503)
    assert p.odmowy == [ks.LIMIT]  # Kamil wie, czemu plik jest ucięty, i że resztę bierze następnym razem
