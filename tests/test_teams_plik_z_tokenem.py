"""Od 1 marca 2027 Microsoft daje plik z Teams tylko z tokenem bota. Ma go centrala, więc gdy sam link nie wystarczy,
komputer prosi o plik ją. Centralę udaje serwer na tym komputerze; nic nie idzie do internetu."""

import http.client
import http.server
import io
import json
import threading
import urllib.error
from types import SimpleNamespace

import pytest

from openkamil.kanaly import teams
from openkamil.kanaly.teams import adres_pliku_dozwolony, obsluz_akcje, zalaczniki_z
from openkamil.kanaly.teams_centrala import _LaczeCentrali
from openkamil.rozmowa import Odpowiedz

from .atrapa_teams import aktywnosc, plik_od, zgoda_na_plik
from .test_teams_pliki import _png, karty_plikow, t  # noqa: F401  (fixture)


@pytest.fixture
def centrala():
    c = SimpleNamespace(kod=200, tresc=b"a;b", rodzaj="text/csv", dokad="", prosby=[], oddane=[])

    class Obsluga(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            cialo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            c.prosby.append((self.path, cialo, dict(self.headers)))
            self.send_response(c.kod)
            if c.dokad:
                self.send_header("Location", c.dokad)
            self.send_header("Content-Type", c.rodzaj)
            self.send_header("Content-Length", str(len(c.tresc)))
            self.end_headers()
            self.wfile.write(c.tresc)

        def do_PUT(self):  # noqa: N802
            c.oddane.append((self.path, self.rfile.read(int(self.headers["Content-Length"])), dict(self.headers)))
            self.send_response(c.kod)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Obsluga)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    c.adres = f"http://127.0.0.1:{s.server_port}"
    c.lacze = _LaczeCentrali(SimpleNamespace(centrala=c.adres))
    yield c
    s.shutdown()
    s.server_close()


def z_przepustka(t, nr, tekst="Podsumuj", nazwa="raport.csv"):  # noqa: F811
    plik = plik_od(t.atrapa, nazwa, b"wprost")
    return aktywnosc(t.atrapa, nr, tekst, attachments=[{**plik, "przepustka": "org~1~podpis"}])


def test_dzialajacy_link_nie_idzie_przez_centrale(t, centrala):  # noqa: F811
    t.kanal.lacze.pobierz_plik = centrala.lacze.pobierz_plik
    t.wyslij(z_przepustka(t, "1001"))
    assert t.widziane == [{"raport.csv": b"wprost"}] and centrala.prosby == []


def test_gdy_microsoft_odmowi_plik_daje_centrala(t, centrala):  # noqa: F811
    t.kanal.lacze.pobierz_plik = centrala.lacze.pobierz_plik
    a = z_przepustka(t, "1001")
    t.atrapa.pliki.clear()  # link bez tokenu nie działa
    t.wyslij(a)
    assert t.widziane == [{"raport.csv": b"a;b"}] and t.zlecenia[0].uwagi == ()
    ((sciezka, cialo, naglowki),) = centrala.prosby
    assert sciezka == "/teams/plik" and "Authorization" not in naglowki
    assert cialo == {"adres": a["attachments"][0]["content"]["downloadUrl"], "przepustka": "org~1~podpis"}


@pytest.mark.parametrize("kod", [403, 405, 503])
def test_odmowa_centrali_zostawia_prosbe_o_ten_plik(t, centrala, kod):  # noqa: F811
    centrala.kod = kod  # 405: starsza centrala, 503: centrala bez certyfikatu
    t.kanal.lacze.pobierz_plik = centrala.lacze.pobierz_plik
    a = z_przepustka(t, "1001")
    t.atrapa.pliki.clear()
    t.wyslij(a)
    assert t.widziane == [{}] and "raport.csv" in " ".join(t.zlecenia[0].uwagi)
    assert len(centrala.prosby) == 1  # drugi raz o ten sam plik nie pyta


def test_chwilowy_klopot_centrali_nie_przekresla_pliku(t, centrala):  # noqa: F811
    centrala.kod = 502
    t.kanal.lacze.pobierz_plik = centrala.lacze.pobierz_plik
    a = z_przepustka(t, "1001")
    t.atrapa.pliki.clear()
    t.wyslij(a)
    assert t.widziane[-1] == {}
    centrala.kod = 200
    t.wyslij(aktywnosc(t.atrapa, "1002", "Spróbuj jeszcze raz"))
    assert t.widziane[-1] == {"raport.csv": b"a;b"}


def test_centrala_nie_przekieruje_i_nie_da_strony_zamiast_pliku(centrala):
    centrala.kod, centrala.dokad = 302, f"{centrala.adres}/gdzie-indziej"
    with pytest.raises(PermissionError):
        centrala.lacze.pobierz_plik("https://firma.sharepoint.com/x", "p", 10)
    assert len(centrala.prosby) == 1
    centrala.kod, centrala.dokad, centrala.rodzaj = 200, "", "text/html"
    with pytest.raises(PermissionError):
        centrala.lacze.pobierz_plik("https://firma.sharepoint.com/x", "p", 10)
    centrala.rodzaj = "text/csv"
    with pytest.raises(OSError, match="limit"):
        centrala.lacze.pobierz_plik("https://firma.sharepoint.com/x", "p", 2)


def test_bez_przepustki_zostaje_dotychczasowa_droga(t, centrala):  # noqa: F811
    t.kanal.lacze.pobierz_plik = centrala.lacze.pobierz_plik
    a = aktywnosc(t.atrapa, "1001", "Podsumuj", attachments=[plik_od(t.atrapa, "raport.csv", b"w")])
    t.atrapa.pliki.clear()
    t.wyslij(a)
    assert centrala.prosby == [] and "raport.csv" in " ".join(t.zlecenia[0].uwagi)


def test_przepustki_nie_widac_w_logach_i_dziala_po_restarcie(t):  # noqa: F811
    a = z_przepustka(t, "1001")
    (z,) = zalaczniki_z(a)
    assert z.przepustka == "org~1~podpis" and "podpis" not in repr(z)
    t.wyslij(a)
    t.kanal.zalaczniki._pliki = None  # noqa: SLF001  (jak po restarcie: czyta z dysku)
    assert [x.przepustka for x in t.kanal.zalaczniki.lista()] == ["org~1~podpis"]
    assert adres_pliku_dozwolony("https://firma.sharepoint.com/x")


def zezwol(t, tmp_path, przepustka="org~1~podpis", nr="1001"):  # noqa: F811
    gotowy = tmp_path / "oferta.pdf"
    gotowy.write_bytes(b"%PDF")
    t.wynik = Odpowiedz("Gotowe.", pliki=(gotowy,))
    t.wyslij(aktywnosc(t.atrapa, nr, "Zrób ofertę"))
    a = zgoda_na_plik(t.atrapa, karty_plikow(t)[-1]["content"]["acceptContext"], nazwa="oferta.pdf")
    a["value"]["uploadInfo"]["przepustka"] = przepustka
    obsluz_akcje(a, t.rozmowa, t.kanal)
    return a["value"]["uploadInfo"]["uploadUrl"]


def odmowa(*_):
    raise PermissionError


def test_plik_od_kamila_idzie_przez_centrale_dopiero_po_odmowie(t, centrala, tmp_path):  # noqa: F811
    t.kanal.lacze.oddaj_plik = centrala.lacze.oddaj_plik
    zezwol(t, tmp_path)
    assert len(t.atrapa.wgrane) == 1 and centrala.oddane == []
    t.kanal.wyslij_plik = odmowa
    adres = zezwol(t, tmp_path, nr="1002")
    ((sciezka, tresc, naglowki),) = centrala.oddane
    assert (sciezka, tresc) == ("/teams/plik", b"%PDF") and "Authorization" not in naglowki
    assert (naglowki["X-Plik-Adres"], naglowki["X-Plik-Przepustka"]) == (adres, "org~1~podpis")
    assert t.atrapa.wiadomosci()[-1][1]["attachments"][0]["name"] == "oferta.pdf"  # karta gotowego pliku


@pytest.mark.parametrize(("kod", "przepustka"), [(503, "org~1~podpis"), (403, "org~1~podpis"), (200, "")])
def test_gdy_plik_nie_wyjdzie_kamil_mowi_gdzie_jest(t, centrala, tmp_path, kod, przepustka):  # noqa: F811
    centrala.kod = kod
    t.kanal.lacze.oddaj_plik = centrala.lacze.oddaj_plik
    t.kanal.wyslij_plik = odmowa
    zezwol(t, tmp_path, przepustka)
    assert "Nie udało mi się wysłać pliku oferta.pdf. Plik jest zapisany" in t.teksty()[-1]
    assert len(centrala.oddane) == (1 if przepustka else 0)


@pytest.mark.parametrize(("kod", "blad"), [(401, PermissionError), (500, urllib.error.HTTPError)])
def test_tylko_odmowa_onedrive_kieruje_do_centrali(monkeypatch, kod, blad):
    def urlopen(req, timeout):  # noqa: ARG001
        raise urllib.error.HTTPError(req.full_url, kod, "", {}, io.BytesIO())

    monkeypatch.setattr(teams.urllib.request, "urlopen", urlopen)
    with pytest.raises(blad):
        teams._wyslij_http("https://firma-my.sharepoint.com/x", b"x")  # noqa: SLF001


OBRAZ = "https://smba.trafficmanager.net/emea/v3/attachments/abc/views/original"


def wklej(t, nr, **reszta):  # noqa: F811
    obraz = {"contentType": "image/*", "contentUrl": OBRAZ, **reszta}
    t.wyslij(aktywnosc(t.atrapa, nr, "Co jest na zrzucie?", attachments=[obraz]))


def test_wklejony_zrzut_ekranu_daje_centrala(t, centrala, monkeypatch):  # noqa: F811
    monkeypatch.setattr(type(t.kanal.lacze), "pobierz_zalacznik", None)  # przez centralę komputer nie ma tokenu bota
    t.kanal.lacze.pobierz_plik = centrala.lacze.pobierz_plik
    centrala.tresc, centrala.rodzaj = _png(), "image/png"
    wklej(t, "1001", przepustka="org~1~podpis")
    assert t.widziane[-1] == {"obraz.png": _png()} and t.zlecenia[-1].uwagi == ()
    assert [c["adres"] for _, c, _ in centrala.prosby] == [OBRAZ]


def test_wklejony_obraz_przy_starszej_centrali_prosi_o_plik(t, monkeypatch):  # noqa: F811
    monkeypatch.setattr(type(t.kanal.lacze), "pobierz_zalacznik", None)
    wklej(t, "1001")
    assert t.widziane[-1] == {} and "Wyślij go jako plik" in " ".join(t.zlecenia[-1].uwagi)


def klik(t):  # noqa: F811
    a = zgoda_na_plik(t.atrapa, karty_plikow(t)[-1]["content"]["acceptContext"], nazwa="oferta.pdf")
    a["value"]["uploadInfo"]["przepustka"] = "org~1~podpis"
    obsluz_akcje(a, t.rozmowa, t.kanal)


@pytest.mark.parametrize(
    "blad",
    [
        TimeoutError("cisza"),
        ConnectionResetError(),
        http.client.RemoteDisconnected(),
        urllib.error.HTTPError("https://x", 503, "", {}, io.BytesIO()),
    ],
)
def test_gdy_nie_wiadomo_czy_plik_doszedl_kamil_nie_wysyla_go_drugi_raz(t, centrala, tmp_path, blad):  # noqa: F811
    proby = []

    def cisza(*_):
        proby.append(1)
        raise blad

    t.kanal.lacze.oddaj_plik = centrala.lacze.oddaj_plik
    t.kanal.wyslij_plik = cisza
    zezwol(t, tmp_path)
    assert "Nie wiem, czy plik oferta.pdf doszedł" in t.teksty()[-1]
    assert "https://contoso.sharepoint.com/" in t.teksty()[-1]  # gdzie to sprawdzić
    klik(t)
    assert "nie wysyłam go drugi raz" in t.teksty()[-1]
    assert len(proby) == 1 and centrala.oddane == []  # ani drugi raz wprost, ani przez centralę


def test_centrala_bez_potwierdzenia_tez_nie_wysyla_drugi_raz(t, centrala, tmp_path):  # noqa: F811
    centrala.kod = 502
    t.kanal.lacze.oddaj_plik = centrala.lacze.oddaj_plik
    t.kanal.wyslij_plik = odmowa
    zezwol(t, tmp_path)
    assert "Nie wiem, czy plik oferta.pdf doszedł" in t.teksty()[-1]
    klik(t)
    assert len(centrala.oddane) == 1


def test_po_pewnej_odmowie_zezwol_dziala_jeszcze_raz(t, tmp_path):  # noqa: F811
    wprost, t.kanal.wyslij_plik = t.kanal.wyslij_plik, odmowa
    zezwol(t, tmp_path)
    assert "Nie udało mi się wysłać pliku" in t.teksty()[-1] and t.atrapa.wgrane == []
    t.kanal.wyslij_plik = wprost
    klik(t)
    assert len(t.atrapa.wgrane) == 1


def test_dwa_klikniecia_naraz_daja_jeden_plik(t, tmp_path):  # noqa: F811
    wprost = t.kanal.wyslij_plik

    def w_trakcie_drugi_klik(*a):
        t.kanal.wyslij_plik = wprost
        klik(t)
        wprost(*a)

    t.kanal.wyslij_plik = w_trakcie_drugi_klik
    zezwol(t, tmp_path)
    assert len(t.atrapa.wgrane) == 1
