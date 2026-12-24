"""Karta zgody, której nikt nie kliknął na czas, mówi prawdę: w wątku, na karcie i po restarcie aplikacji."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from slack_sdk import WebClient
from sqlalchemy import update

from openkamil import karta_zbiorcza, narzedzia, szkice
from openkamil import kolejka as kol
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.kanaly.slack import SlackKanal

from .test_postep import M, _pasek, _z_karta
from .test_rozmowa import slack  # noqa: F401  (fixture)


def _postarz(id_: int) -> None:
    with sesja() as s:
        s.execute(
            update(Szkic).where(Szkic.id == id_).values(utworzono=datetime.now(UTC) - szkice.WAZNOSC - timedelta(1))
        )


@pytest.fixture
def karty(monkeypatch):
    """Jakie karty w komunikatorze dostały nowy wygląd."""
    odswiezone: list[int] = []
    monkeypatch.setattr(narzedzia, "pokaz_wynik_na_karcie", lambda id_, _kto: odswiezone.append(id_))
    return odswiezone


@pytest.fixture
def bez_wykonania(monkeypatch):
    wykonane: list[int] = []
    monkeypatch.setattr(narzedzia, "wykonaj_zatwierdzone", lambda *_: wykonane.append(1) or "wysłane")
    return wykonane


def _restart(monkeypatch, slack) -> object:  # noqa: F811
    """Po restarcie nikt nie pilnuje pasków w pamięci, a kolejka ma już podłączony komunikator."""
    monkeypatch.setattr(szkice, "_czekaja", {})
    kanal = SlackKanal(WebClient(token="xoxb-test", base_url=slack.klient.adres))  # noqa: S106  (atrapa)
    rozmowa = type("Rozmowa", (), {"kanal": kanal})()
    monkeypatch.setattr(kol, "aktywna", lambda: type("Kolejka", (), {"rozmowa_kanalu": lambda _s, _k: rozmowa})())
    return rozmowa


def test_wygasla_karta_mowi_co_sie_stalo_i_co_dalej(slack, karty, bez_wykonania):  # noqa: F811
    [id_] = _z_karta(slack)
    assert szkice.wygas() == []  # świeża karta zostaje
    assert "Czeka na Twoją zgodę" in _pasek(slack)
    _postarz(id_)
    assert [x.id for x in szkice.wygas()] == [id_]
    assert szkice.szkic(id_).stan == szkice.WYGASL and karty == [id_]
    pasek = _pasek(slack)
    assert "Zgoda wygasła, nic nie zrobione" in pasek and "przygotuj jeszcze raz" in pasek and "Czeka" not in pasek
    assert szkice.wygas() == [] and bez_wykonania == []  # drugi raz nic


@pytest.mark.parametrize("klik", [lambda i: szkice.zatwierdz(i, "U1"), lambda i: szkice.odrzuc(i, "U1")])
def test_klik_w_stara_karte_nic_nie_wykonuje_i_odswieza_ja(slack, karty, bez_wykonania, klik):  # noqa: F811
    [id_] = _z_karta(slack)
    _postarz(id_)
    r = klik(id_)
    assert not r.ok and r.stan == szkice.WYGASL and "wygasł" in r.tekst and "przygotuj jeszcze raz" in r.tekst
    assert bez_wykonania == [] and karty == [id_]
    assert "Zgoda wygasła" in _pasek(slack)
    assert "wygasł" in klik(id_).tekst and karty == [id_]


def test_po_restarcie_wazna_karta_czeka_i_dziala(slack, monkeypatch, karty, bez_wykonania):  # noqa: F811
    [id_] = _z_karta(slack)
    _restart(monkeypatch, slack)
    assert szkice.po_restarcie() == []
    assert szkice.szkic(id_).stan == szkice.CZEKA and "Czeka na Twoją zgodę" in _pasek(slack)
    assert szkice.zatwierdz(id_, "U1").ok and bez_wykonania == [1]
    assert "Gotowe" in _pasek(slack) and "Czeka" not in _pasek(slack)


def test_po_restarcie_niewazna_karta_przestaje_czekac(slack, monkeypatch, karty, bez_wykonania):  # noqa: F811
    [id_] = _z_karta(slack)
    _postarz(id_)
    rozmowa = _restart(monkeypatch, slack)
    k = SimpleNamespace(_karty=szkice.po_restarcie(), _kanaly={})
    assert [x.id for x in k._karty] == [id_] and szkice.szkic(id_).stan == szkice.WYGASL
    kol.KolejkaZlecen._wroc_do_kart(k)
    assert karty == [] and k._karty  # komunikator jeszcze nie działa: karta poczeka
    k._kanaly["slack"] = rozmowa
    kol.KolejkaZlecen._wroc_do_kart(k)
    assert karty == [id_] and k._karty == [] and bez_wykonania == []
    pasek = _pasek(slack)
    assert "Zgoda wygasła" in pasek and "Czeka" not in pasek


def test_pasek_czeka_dopoki_wisi_druga_karta(slack, karty, bez_wykonania):  # noqa: F811
    pierwsza, druga = _z_karta(slack, ile=2)
    _postarz(pierwsza)
    szkice.wygas()
    assert "Czeka na Twoją zgodę" in _pasek(slack)
    szkice.odrzuc(druga, "U1")
    assert "Zgoda wygasła" in _pasek(slack)


def test_zrobiona_i_wygasla_razem_nie_mowia_ze_nic_nie_zrobione(slack, karty, bez_wykonania):  # noqa: F811
    pierwsza, druga = _z_karta(slack, ile=2)
    assert szkice.zatwierdz(pierwsza, "U1").ok
    _postarz(druga)
    szkice.wygas()
    assert "nic nie zrobione" not in _pasek(slack) and "Czeka" not in _pasek(slack)


def test_pozycje_wspolnej_karty_bez_zgody_nie_sa_zaczete(slack):  # noqa: F811
    poz = [{"nr": i, "argumenty": {}, "tytul": str(i), "podglad": ""} for i in (1, 2)]
    for stan in (szkice.WYGASL, szkice.ODRZUCONY):
        p = szkice.Podglad("Wysłać 2 maile?", "")
        nr = szkice.zapisz(
            szkice.Gdzie("wlasciciel", "slack:T1", autor="U1"), "U1", "x", {karta_zbiorcza.KLUCZ: poz}, p, M
        ).id
        with sesja() as s:
            s.execute(update(Szkic).where(Szkic.id == nr).values(stan=stan))
        assert [x.stan for x in karta_zbiorcza.osobno(szkice.szkic(nr))] == [stan, stan]


def test_pasek_po_restarcie_zostaje_po_angielsku(slack, monkeypatch, karty, bez_wykonania):  # noqa: F811
    [id_] = _z_karta(slack)
    zapis = {**szkice.pasek(id_), "en": True}
    szkice.zapamietaj_pasek([id_], zapis)
    _restart(monkeypatch, slack)
    _postarz(id_)
    szkice.wygas()
    assert "Approval expired" in _pasek(slack) and "Zgoda" not in _pasek(slack)


def test_zapis_paska_nie_jest_argumentem_dzialania(slack):  # noqa: F811
    [id_] = _z_karta(slack, temat="raport")
    assert szkice.szkic(id_).argumenty == {"temat": "raport"} and szkice.pasek(id_)["karty"] == [id_]
