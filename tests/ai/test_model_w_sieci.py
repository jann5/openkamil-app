"""Model lokalny na własnym serwerze człowieka: Ollama albo LM Studio na innym komputerze w jego sieci, pod adresem
podanym wprost. Program jest podstawiony (ta sama atrapa co w test_model_lokalny)."""

import ipaddress
import socket

import pytest
from test_model_lokalny import argumenty, atrapa, lm, lokalne_konta  # noqa: F401  (fikstura)
from test_wykonawca import H, srodowisko  # noqa: F401  (fikstura)

from openkamil import telefon_api
from openkamil.config import ustawienia
from openkamil.jezyk_okna import po_angielsku
from openkamil.providers import adres_modelu
from openkamil.providers.adres_modelu import Adres, Adresy, ZlyAdres, rozbierz, sprawdz
from openkamil.wykonawca import wykonaj_tekst
from tests.system import tylko_wlasciciel


@pytest.fixture
def siec(srodowisko, atrapa, monkeypatch):  # noqa: F811
    """Własny serwer, a atrapa udaje drugi komputer w sieci: jej adres (127.0.0.1) liczy się tu jako domowy."""
    c, u, _ = srodowisko
    monkeypatch.setattr(ustawienia(), "wlasny_serwer", True)
    monkeypatch.setattr(adres_modelu, "SIECI", (*adres_modelu.SIECI, ipaddress.ip_network("127.0.0.0/8")))
    monkeypatch.setattr(adres_modelu, "za_zgoda", lambda ip: True)
    u.adaptery["lokalny"].porty = {"ollama": 1, "lmstudio": 1}  # na samym serwerze nic nie słucha
    return c, u, atrapa


def podaj(c, adres):
    return c.post("/ai/lokalne/adres", headers=H, json={"adres": adres})


@pytest.mark.parametrize(
    "tekst, adres",
    [
        ("192.168.1.20", Adres("192.168.1.20")),
        (" 192.168.1.20:11434 ", Adres("192.168.1.20", 11434)),
        ("http://NAS.lan:1234/v1/", Adres("nas.lan", 1234)),
        ("https://ollama.dom", Adres("ollama.dom", 443, True)),
        ("[fd00::5]:11434", Adres("fd00::5", 11434)),
    ],
)
def test_adres_tak_jak_ludzie_go_wpisuja(tekst, adres):
    assert rozbierz(tekst) == adres
    assert rozbierz(adres.url) == adres


@pytest.mark.parametrize(
    "tekst",
    ["", "ala ma kota", "ftp://nas.lan", "192.168.1.20:99999", "192.168.1", "0x7f.1", "2130706433", "nas.lan/admin"]
    + ["nas.lan:0", "http://nas.lan/?a=1", "http://jan:haslo@nas.lan:11434", 'nas.lan"x', "nas.lan\n"[:-1] + " x"],
)
def test_smieci_zamiast_adresu(tekst):
    with pytest.raises(ZlyAdres):
        rozbierz(tekst)


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1"])
def test_wnetrze_kontenera_ma_swoje_zdanie(ip):
    with pytest.raises(ZlyAdres, match="wnętrze Kamila"):
        sprawdz(Adres(ip, 11434))


@pytest.mark.parametrize("ip", ["8.8.8.8", "169.254.169.254", "255.255.255.255", "::ffff:8.8.8.8", "224.0.0.1"])
def test_poza_siecia_wlasciciela_nie_pytamy(ip):
    with pytest.raises(ZlyAdres, match="nie jest w Twojej sieci"):
        sprawdz(Adres(ip, 11434))


@pytest.mark.parametrize("ip", ["192.168.1.20", "10.8.0.3", "172.20.1.1", "100.100.1.1", "fd00::5"])
def test_siec_domowa_firmowa_i_prywatna(ip):
    sprawdz(Adres(ip, 11434))


def test_nazwa_ktora_prowadzi_tez_na_zewnatrz_odpada(monkeypatch):
    para = [(2, 1, 6, "", ("192.168.1.20", 80)), (2, 1, 6, "", ("8.8.8.8", 80))]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: para)
    with pytest.raises(ZlyAdres):
        sprawdz(Adres("nas.lan", 80))


def test_ollama_z_sieci_od_adresu_do_odpowiedzi(siec):
    c, u, a = siec
    assert c.get("/ai/lokalne/adres").json() == []
    r = podaj(c, f"127.0.0.1:{a.port}")
    assert r.status_code == 200, r.text
    assert r.json()["zalogowany"]
    adres = f"http://127.0.0.1:{a.port}"
    assert c.get("/ai/lokalne/adres").json() == [{"serwer": "ollama", "nazwa": "Ollama", "adres": adres}]
    tylko_wlasciciel(u.adaptery["lokalny"].adresy.plik)

    w = wykonaj_tekst("Cześć", usluga=u, katalog_pracy=u.store.base, dostawca="lokalny", konto_ai="ollama")
    assert w.ok, w.tekst
    arg = argumenty(u)
    assert f'model_providers.wlasny_lokalny.base_url="{adres}/v1"' in arg
    assert "model_context_window=32768" in arg, "pamięci tamtego komputera nie znamy, więc rozmowa jest krótsza"


def test_lm_studio_z_sieci(siec):
    c, _, a = siec
    a.wersja, a.lmstudio = None, [lm("qwen/qwen3-8b")]
    a.kody["/api/version"] = 404
    assert podaj(c, f"127.0.0.1:{a.port}/v1").json()["konto"] == "lmstudio"


def test_posrednik_z_systemu_nie_dostaje_rozmowy(siec):
    _, u, _ = siec
    ad = u.adaptery["lokalny"]
    ad.adresy.zapisz("ollama", Adres("192.168.1.20", 11434))
    req = type("R", (), {"workdir_state": {"lokalny": {"serwer": "ollama"}}})()
    rodzic = type(ad).__mro__[1]
    with pytest.MonkeyPatch.context() as m:
        m.setattr(rodzic, "run_env", lambda s, r: {})
        assert ad.run_env(req)["NO_PROXY"].split(",") == ["127.0.0.1", "localhost", "192.168.1.20"]


def test_nieudana_zmiana_zostawia_poprzedni_adres(siec):
    c, u, a = siec
    assert podaj(c, f"127.0.0.1:{a.port}").status_code == 200
    r = podaj(c, "127.0.0.1:1")
    assert r.status_code == 409 and "OLLAMA_HOST=0.0.0.0" in r.json()["detail"]
    a.kody["/api/tags"] = 500
    assert podaj(c, f"localhost:{a.port}").status_code >= 400
    assert u.adaptery["lokalny"].adresy.get("ollama") == Adres("127.0.0.1", a.port)


def test_program_z_haslem_mowi_o_hasle(siec):
    c, _, a = siec
    a.kody["/api/version"] = 401
    r = podaj(c, f"127.0.0.1:{a.port}")
    assert r.status_code == 409 and "wymaga hasła" in r.json()["detail"]


def test_wylaczony_komputer_nie_kasuje_konta(siec):
    c, u, a = siec
    podaj(c, f"127.0.0.1:{a.port}")
    a.wylacz()
    (k,) = lokalne_konta(c)
    assert "w podanym miejscu w sieci nie odpowiada" in k["wskazowka"] and "Włącz program" not in k["wskazowka"]
    assert "sieci" not in po_angielsku(k["wskazowka"])
    assert u.adaptery["lokalny"].adresy.get("ollama")


def test_odlaczenie_zapomina_adres(siec):
    c, u, a = siec
    podaj(c, f"127.0.0.1:{a.port}")
    assert c.delete("/ai/lokalne/adres/ollama", headers=H).status_code == 200
    assert c.get("/ai/lokalne/adres").json() == [] and lokalne_konta(c) == []
    assert u.adaptery["lokalny"].adresy.get("ollama") is None
    assert c.delete("/ai/lokalne/adres/cos", headers=H).status_code == 404


@pytest.mark.parametrize("hosting", [False, True])
def test_tylko_na_wlasnym_serwerze(srodowisko, atrapa, monkeypatch, hosting):  # noqa: F811
    c, u, _ = srodowisko
    if hosting:
        monkeypatch.setattr(ustawienia(), "tryb_dostawcow", "kamil_hosted")
        monkeypatch.setattr(ustawienia(), "kontener_dedykowany", True)
    assert podaj(c, "192.168.1.20").status_code == 403
    assert c.get("/ai/lokalne/adres").status_code == 403
    assert c.delete("/ai/lokalne/adres/ollama", headers=H).status_code == 403
    assert atrapa.pytania == []


def test_panel_serwera_ma_te_sciezki():
    assert telefon_api.dozwolone("GET", "/lokalne/adres", True)
    assert telefon_api.dozwolone("POST", "/lokalne/adres", True)
    assert telefon_api.dozwolone("DELETE", "/lokalne/adres/ollama", True)
    assert not telefon_api.dozwolone("POST", "/lokalne/adres", False), "telefon steruje komputerem, nie serwerem"
    assert not telefon_api.dozwolone("POST", "/lokalne/ollama", True)


def test_uszkodzony_plik_adresow(tmp_path):
    a = Adresy(tmp_path)
    a.plik.write_text('{"ollama": "to nie adres", "x": 1}')
    assert a.get("ollama") is None
    a.plik.write_text("[")
    assert a.get("ollama") is None


def test_zdania_maja_angielski():
    for tekst in ("ala ma kota", "http://a:b@nas.lan"):
        with pytest.raises(ZlyAdres) as e:
            rozbierz(tekst)
        assert po_angielsku(str(e.value)) != str(e.value)
    for ip in ("127.0.0.1", "8.8.8.8"):
        with pytest.raises(ZlyAdres) as e:
            sprawdz(Adres(ip, 1))
        assert po_angielsku(str(e.value)) != str(e.value)
