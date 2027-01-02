"""Przeglądarka Kamila na serwerze: prośba do człowieka, przejęcie z telefonu i trwały profil (bez prawdziwego Chromium)."""

import json
import sys
import time
from types import SimpleNamespace

import pytest

from openkamil import pamiec_procesow, telefon_api, uwaga
from openkamil.przegladarka import na_zywo, serwer, zdalnie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.aplikacja import CzlowiekMaOkno
from openkamil.przegladarka.cdp import BladCDP
from openkamil.przegladarka.okno import BladPrzegladarki

from .test_przejmij_przegladarke import okno  # noqa: F401 - fixture
from .test_telefon import kamil, od_telefonu, odpowiedzi, para, teraz_ms  # noqa: F401 - fixture


@pytest.fixture
def na_serwerze(monkeypatch):
    monkeypatch.setattr(pamiec_procesow, "LINUX", True)
    monkeypatch.setattr(npz, "w_aplikacji", lambda: False)
    monkeypatch.setattr(npz, "ustawienia", lambda: SimpleNamespace(przegladarka=True, tryb_dostawcow="client_runtime"))


def test_wlaczona_na_serwerze_jednego_klienta_a_nie_na_wspolnym(monkeypatch, na_serwerze):
    assert npz.wlaczone() and npz.czlowiek_przejmie() and zdalnie.dziala()
    u = SimpleNamespace(przegladarka=True, tryb_dostawcow="kamil_hosted", kontener_dedykowany=True)
    monkeypatch.setattr(npz, "ustawienia", lambda: u)
    assert npz.wlaczone()
    u.kontener_dedykowany = False
    assert not npz.wlaczone() and not zdalnie.dziala()


# --- przejęcie z telefonu ---------------------------------------------------------------------------------------------
class Urzadzenie:
    def __init__(self, t, nazwa):
        self.t, self.p, self.n = t, para(t.paruj(nazwa)["adres"]), 0

    def __call__(self, typ, **dane):
        self.n += 1
        mid = f"{self.p[1][:6]}{self.n}"
        self.t._ws.wyslane.clear()
        od_telefonu(self.t, *self.p, {"id": mid, "czas": teraz_ms(), "typ": typ, **dane})
        return odpowiedzi(self.t, *self.p, 1)[0]


@pytest.fixture
def przejecie(okno, kamil, na_serwerze, monkeypatch):  # noqa: F811
    t, _ = kamil
    t.api = lambda *a, **k: None
    monkeypatch.setattr(okno, "klatka_przejecia", lambda id_, najwyzej=None: type(okno).klatka_przejecia(okno, id_))
    return okno, Urzadzenie(t, "iPhone Ani"), Urzadzenie(t, "iPhone Bartka")


def _bilet(okno):  # noqa: F811
    uwaga.zapisz("j1", "logowanie", "Zaloguj się do sklepu.", "sklep.example", "slack:T1:U1", "")
    okno.stany["j1"] = "czeka"
    b = na_zywo.adres("j1")
    return b.rpartition("=")[2] if "#przejmij=" in b else b.rpartition("/")[2]


def test_telefon_widzi_karte_klika_i_konczy(przejecie, caplog):
    okno, ania, _ = przejecie  # noqa: F811
    b = _bilet(okno)
    k = ania("okno_klatka", bilet=b)
    assert k["tytul"] and k["strona"] == "sklep.example" and k["szerokosc"] == 1280 and k["obraz"]
    # Ten sam obraz drugi raz nie jedzie, przychodzi tylko nowy numer.
    k2 = ania("okno_klatka", bilet=b, mam=k["skrot"])
    assert "obraz" not in k2 and k2["nr"] > k["nr"]
    caplog.set_level("DEBUG")
    assert ania("okno_ruch", bilet=b, nr=k2["nr"], ruch={"rodzaj": "tekst", "tekst": "tajne-haslo-9"})["ok"] is True
    assert okno.ruchy == [{"rodzaj": "tekst", "tekst": "tajne-haslo-9", "shift": False}]
    w = ania("okno_koniec", bilet=b, stan="zrobione")
    assert w["ok"] is True and okno.zamkniete == [("j1", "zrobione")]
    koniec = ania("okno_klatka", bilet=b)["stan_okna"]
    assert koniec["koniec"] is True and koniec["tekst"]
    assert "tajne-haslo-9" not in caplog.text


def test_prosbe_przejmuje_jedno_urzadzenie(przejecie):
    okno, ania, bartek = przejecie  # noqa: F811
    b = _bilet(okno)
    nr = ania("okno_klatka", bilet=b)["nr"]
    assert bartek("okno_klatka", bilet=b)["stan_okna"]["koniec"] is True
    assert "stan_okna" in bartek("okno_ruch", bilet=b, nr=nr, ruch={"rodzaj": "tekst", "tekst": "x"})
    assert "stan_okna" in bartek("okno_koniec", bilet=b, stan="anulowane")
    assert okno.ruchy == [] and okno.zamkniete == []


def test_spozniony_albo_zmyslony_ruch_nie_trafia_na_strone(przejecie, monkeypatch):
    okno, ania, _ = przejecie  # noqa: F811
    b = _bilet(okno)
    nr = ania("okno_klatka", bilet=b)["nr"]
    klik = {"rodzaj": "klik", "x": 0.5, "y": 0.5}
    for zly in (nr + 1, None, True, "1"):
        s = ania("okno_ruch", bilet=b, nr=zly, ruch=klik)["stan_okna"]
        assert s["koniec"] is False and s["tekst"] == zdalnie.STARY_RUCH
    monkeypatch.setattr(zdalnie, "WAZNOSC_KLATKI_S", -1)
    en = ania("okno_ruch", bilet=b, nr=nr, ruch=klik, jezyk="en")["stan_okna"]["tekst"]
    assert en and en != zdalnie.STARY_RUCH
    monkeypatch.setattr(zdalnie, "WAZNOSC_KLATKI_S", 60)
    zly_ruch = ania("okno_ruch", bilet=b, nr=nr, ruch={"rodzaj": "skok"})["stan_okna"]
    assert zly_ruch["koniec"] is False and okno.ruchy == []


def test_na_komputerze_z_oknem_telefon_nie_dostaje_przegladarki(przejecie, monkeypatch):
    okno, ania, _ = przejecie  # noqa: F811
    b = _bilet(okno)
    assert "okno" in ania("ping")["umie"]
    monkeypatch.setattr(pamiec_procesow, "LINUX", False)
    assert "okno" not in ania("ping")["umie"]
    assert "stan_okna" in ania("okno_klatka", bilet=b)
    assert okno.ruchy == []


def test_prosby_z_telefonu_tylko_na_serwerze(na_serwerze, monkeypatch):
    for m, s in (("GET", "/prosby/j1"), ("POST", "/prosby/j1/koniec"), ("POST", "/prosby/j1/wznow")):
        assert telefon_api.dozwolone(m, s)
    monkeypatch.setattr(pamiec_procesow, "LINUX", False)
    for m, s in (("GET", "/prosby/j1"), ("POST", "/prosby/j1/koniec"), ("POST", "/prosby/j1/wznow")):
        assert not telefon_api.dozwolone(m, s)


# --- okno na serwerze -------------------------------------------------------------------------------------------------
@pytest.fixture
def chromium(tmp_path, monkeypatch):
    monkeypatch.setattr(serwer, "_przejecia", {})
    o = serwer.OknoSerwera(tmp_path / "chromium", tmp_path / "profil")
    monkeypatch.setattr(o, "_przegladarka", lambda *a, **k: {"targetInfos": []})
    monkeypatch.setattr(o, "karty", lambda: [{"id": "k1", "adres": "https://sklep.example/", "tytul": "Sklep"}])
    return o


@pytest.mark.skipif(
    sys.platform == "win32", reason="okno serwera działa tylko na Linuksie, a atrapa Chromium to skrypt sh"
)
def test_powod_awarii_chromium_jest_z_takiego_samego_startu_jak_prawdziwy(chromium):
    """Bez wskazanego profilu Chromium pada wcześniej i na czym innym, więc opiekun szukałby nie tam."""
    chromium.binarka.write_text(
        '#!/bin/sh\ncase "$*" in *--user-data-dir=/*) echo "brakuje biblioteki" >&2; echo "Try --help" >&2;; *) echo "zly trop" >&2;; esac\nexit 1\n'
    )
    chromium.binarka.chmod(0o755)
    assert chromium._czemu_nie() == "brakuje biblioteki | Try --help"


def test_gdy_czlowiek_pomaga_kamil_nie_rusza_tej_karty(chromium):
    r = chromium.przejmij("k1", "logowanie")
    assert r["id"] and r["formularz"] and chromium.stan_przejecia(r["id"]) == uwaga.CZEKA
    assert chromium.przejmij("k1", "kod")["id"] == r["id"]  # ta sama karta, ta sama prośba
    with pytest.raises(CzlowiekMaOkno, match="przegladarka_czekaj_na_czlowieka"):
        chromium._wolne("k1")
    chromium._wolne("k2")  # na innej karcie pracuje dalej
    assert not chromium.bezczynna()
    chromium.zakoncz_przejecie(r["id"], uwaga.ZROBIONE)
    chromium._wolne("k1")
    with pytest.raises(BladPrzegladarki):
        chromium.klatka_przejecia(r["id"])


def test_prosba_wygasa_sama(chromium, monkeypatch):
    r = chromium.przejmij("k1", "logowanie")
    monkeypatch.setattr(serwer, "WAZNOSC_S", -1)
    assert chromium.stan_przejecia(r["id"]) == uwaga.WYGASLO
    chromium._wolne("k1")
    assert chromium.stan_przejecia("nie-ma") == "nie_ma"


def test_bezczynna_zamyka_sie_ale_nie_pod_czekajaca_zgoda(chromium):
    assert not chromium.bezczynna()
    chromium._uzyta = time.monotonic() - serwer.BEZCZYNNA_S - 1
    assert chromium.bezczynna()
    chromium.trzymaj("k1")
    assert not chromium.bezczynna()


def test_zamknieta_z_braku_pamieci_karta_mowi_o_tym(chromium):
    with pytest.raises(BladCDP, match="pamięci"):
        chromium._zdarzenie("k1", {"method": "Inspector.targetCrashed"}, None)
    assert "k1" in chromium._padly


def test_profil_po_nowym_kontenerze_startuje_i_pamieta_karty(chromium):
    d = chromium.profil / "Default"
    d.mkdir(parents=True)
    (d / "Preferences").write_text(json.dumps({"session": {"x": 1}, "profile": {"exit_type": "Crashed"}, "inne": 2}))
    (chromium.profil / "SingletonLock").symlink_to("stary-kontener-17")
    chromium._zdejmij_stary_zamek()
    chromium._wracaj_do_kart()
    assert not (chromium.profil / "SingletonLock").is_symlink()
    p = json.loads((d / "Preferences").read_text())
    assert p["session"] == {"x": 1, "restore_on_startup": 1} and p["inne"] == 2
    assert p["profile"] == {"exit_type": "Normal", "exited_cleanly": True}
    assert "--no-sandbox" not in " ".join(chromium.argv())
