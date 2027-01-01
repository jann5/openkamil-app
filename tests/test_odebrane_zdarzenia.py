"""Zdarzenie z przekaźnika jest potwierdzone dopiero po zapisie, a powtórka nic nie robi drugi raz, także po
restarcie. Przekaźnik udaje lista wiadomości, Slacka lokalny serwer HTTP. Drugą stronę sprawdza
deploy/przekaznik/potwierdzenia.test.mjs."""

# ruff: noqa: F811  (fixtury z innych testów)

import json
import time
from urllib.parse import quote

import pytest

from openkamil import config, odebrane_zdarzenia, szkice
from openkamil.odebrane_zdarzenia import Odebrane
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from tests.atrapa_slacka import ANIA, BARTEK
from tests.system import tylko_wlasciciel
from tests.test_slack_centrala import (  # noqa: F401
    PrzekaznikOtwarty,
    czekaj,
    instalacja,
    od_slacka,
    podlaczony,
    slack,
    wiadomosc_prywatna,
)
from tests.test_telefon import kamil, od_telefonu, odpowiedzi, para, teraz_ms  # noqa: F401

M = {"typ": "wiadomosc", "od": "slack", "nr": "n1", "dane": "tajna treść"}


@pytest.fixture
def zapis(tmp_path):
    wyslane = []

    def zrob(skad="slack") -> Odebrane:  # każde wywołanie to jak nowe uruchomienie aplikacji
        return Odebrane(tmp_path, skad, wyslane.append)

    return zrob, wyslane


def bajty(katalog) -> bytes:
    return b"".join(p.read_bytes() for p in (katalog / odebrane_zdarzenia.FOLDER).iterdir())


# --- sam zapis ------------------------------------------------------------------------------------
def test_powtorka_jest_potwierdzona_ale_nic_nie_robi_takze_po_restarcie(zapis):
    zrob, wyslane = zapis
    o = zrob()
    assert o.przyjmij(M) is True
    o.koniec(M)
    assert o.przyjmij(M) is False and zrob().przyjmij({**M, "z_kolejki": True}) is False
    assert wyslane == [{"typ": "odebrane", "nr": "n1"}] * 3  # inaczej przekaźnik trzymałby je do końca ważności


def test_bez_zapisu_nie_ma_potwierdzenia_ani_pracy(zapis, monkeypatch):
    zrob, wyslane = zapis

    def pelny(_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(odebrane_zdarzenia, "_db", pelny)
    assert zrob().przyjmij(M) is False and wyslane == []
    monkeypatch.undo()
    assert zrob().przyjmij(M) is True and len(wyslane) == 1  # przyszło jeszcze raz, gdy miejsce już było


def test_starszy_przekaznik_nie_nadaje_numerow(zapis, tmp_path):
    zrob, wyslane = zapis
    o, bez = zrob(), {k: v for k, v in M.items() if k != "nr"}
    assert o.przyjmij(bez) and o.przyjmij(bez)
    o.koniec(bez)
    assert wyslane == [] and not (tmp_path / odebrane_zdarzenia.FOLDER).exists()


def test_tresc_jest_zaszyfrowana_i_znika_po_pracy(zapis, tmp_path):
    zrob, _ = zapis
    o = zrob()
    o.przyjmij(M)
    assert b"tajna" not in bajty(tmp_path)
    tylko_wlasciciel(o.plik)
    tylko_wlasciciel(o.plik.parent)
    ile = lambda: odebrane_zdarzenia._db(o.plik).execute("SELECT count(tresc) FROM zdarzenia").fetchone()[0]  # noqa: E731
    assert ile() == 1
    o.koniec(M)
    assert ile() == 0


def test_po_naglym_zamknieciu_rusza_to_czego_nikt_nie_zaczal(zapis, monkeypatch):
    zrob, _ = zapis
    o = zrob()
    o.przyjmij({**M, "nr": "klik"})  # zaczęty: mógł już coś wysłać
    o.przyjmij({**M, "nr": "pisze"}, powtarzalne=True)
    monkeypatch.setattr(Odebrane, "_zacznij", lambda *_: False)
    o.przyjmij({**M, "nr": "czeka"})
    monkeypatch.undo()
    n = zrob()
    assert [m["nr"] for m in n.do_wznowienia()] == ["pisze", "czeka"]
    assert list(n.do_wznowienia()) == []  # raz na uruchomienie, nie przy każdym połączeniu
    assert list(zrob("telefon").do_wznowienia()) == []


def test_zdarzenie_ktore_zamyka_aplikacje_nie_wraca_bez_konca(zapis):
    zrob, _ = zapis
    zrob().przyjmij(M, powtarzalne=True)
    assert [len(list(zrob().do_wznowienia())) for _ in range(4)] == [1, 1, 0, 0]


def test_stare_niedokonczone_przepada_a_numer_zostaje_dluzej_niz_kolejka(zapis, monkeypatch):
    zrob, _ = zapis
    zrob().przyjmij(M, powtarzalne=True)
    teraz = time.time()
    monkeypatch.setattr(time, "time", lambda: teraz + odebrane_zdarzenia.TRESC_S + 60)
    assert list(zrob().do_wznowienia()) == [] and zrob().przyjmij(M) is False
    monkeypatch.setattr(time, "time", lambda: teraz + 31 * 24 * 3600)
    assert zrob().przyjmij(M) is False
    monkeypatch.setattr(time, "time", lambda: teraz + odebrane_zdarzenia.NUMERY_S + 7200)
    assert zrob().przyjmij(M) is True


def test_usun_moje_dane_i_odlaczenie_zabieraja_tresc_a_numery_zostaja(zapis, tmp_path, monkeypatch):
    zrob, _ = zapis
    monkeypatch.setattr(config.ustawienia(), "katalog_danych", tmp_path)
    for zabierz in (odebrane_zdarzenia.zapomnij, zrob().porzuc):
        m = {**M, "nr": zabierz.__name__}
        zrob().przyjmij(m, powtarzalne=True)
        zabierz()
        assert list(zrob().do_wznowienia()) == [] and zrob().przyjmij(m) is False


def test_zepsuty_plik_zaczyna_od_nowa(zapis):
    zrob, _ = zapis
    o = zrob()
    o.plik.parent.mkdir(parents=True)
    o.plik.write_bytes(b"to nie jest baza" * 100)
    assert o.przyjmij(M) is True and o.przyjmij(M) is False


# --- Slack ------------------------------------------------------------------------------------------
def z_numerem(surowa: str, nr: str, **reszta) -> str:
    return json.dumps({**json.loads(surowa), "nr": nr, **reszta})


def odebrane(p) -> list[str]:
    return [m["nr"] for m in p.wyslane if m["typ"] == "odebrane"]


def przerobione(s, ile: int) -> bool:
    """Potwierdzenie wychodzi przed pracą, więc o jej skutki pytamy dopiero, gdy treść wszystkich zdarzeń zniknęła."""
    with odebrane_zdarzenia._lock:
        q = "SELECT count(*), count(tresc) FROM zdarzenia"
        return odebrane_zdarzenia._db(s._odebrane.plik).execute(q).fetchone() == (ile, 0)


def napisz(tekst: str, nr: str, ts: float | None = None) -> str:
    tresc = wiadomosc_prywatna(tekst, ts or time.time(), f"Ev{nr}")
    return z_numerem(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(tresc)}), nr)


def nowy_szkic(linia: str) -> int:
    p = szkice.Podglad("Dopisać linię do pliku proba.txt", linia, "proba.txt")
    gdzie, miejsce = Gdzie(WLASCICIEL, "slack:T1", autor=ANIA), Miejsce("slack", "T1", "D1", "1.1")
    return szkice.zapisz(gdzie, f"slack:T1:{ANIA}", "plik_dopisz", {"plik": "proba.txt", "linia": linia}, p, miejsce).id


def klik(id_: int, nr: str, kto: str = ANIA, akcja: str = "kamil_zatwierdz", **reszta) -> str:
    cialo = {
        "type": "block_actions",
        "team": {"id": "T1"},
        "user": {"id": kto, "team_id": "T1"},
        "channel": {"id": "D1"},
        "container": {"message_ts": "9.9", "channel_id": "D1"},
        "message": {"ts": "9.9", "thread_ts": "1.1", "text": "karta", "blocks": []},
        "actions": [{"type": "button", "action_id": akcja, "value": str(id_), "action_ts": "1.2", "block_id": "z"}],
    }
    tresc = {
        "typ": "zdarzenie",
        "typ_tresci": "application/x-www-form-urlencoded",
        "cialo": "payload=" + quote(json.dumps(cialo)),
    }
    return z_numerem(od_slacka(tresc), nr, z_kolejki=True, **reszta)


def linie() -> list[str]:
    plik = config.ustawienia().katalog_danych / "proba" / "proba.txt"
    return plik.read_text(encoding="utf-8").splitlines() if plik.exists() else []


@pytest.fixture
def kamil_slack(slack, tmp_path, monkeypatch):
    from openkamil.__main__ import migruj

    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    monkeypatch.setenv("OPENKAMIL_NARZEDZIE_PROBNE", "1")
    config.ustawienia.cache_clear()
    migruj()
    zrob, atrapa, zlecenia = slack
    p = PrzekaznikOtwarty()
    s = podlaczony(zrob, p)
    otwarte = [(p, s)]

    def restart():
        p, s = otwarte[-1]
        p.close()
        s.zamknij()
        n = PrzekaznikOtwarty()
        s = zrob(polacz_ws=n)
        otwarte.append((n, s))
        return n, s

    yield p, s, restart, zlecenia
    for p, s in otwarte:
        p.close()
        s.zamknij()
    config.ustawienia.cache_clear()


def test_aplikacja_mowi_przekaznikowi_ze_potwierdza(kamil_slack):
    p, *_ = kamil_slack
    assert "&umie=polecenia,zmiany,potwierdzenia,przyjeto" in p.adresy[0]


def test_klikniecie_zatwierdz_dziala_raz_takze_po_restarcie(kamil_slack):
    p, s, restart, _ = kamil_slack
    id_ = nowy_szkic("raz")
    p.kolejka += [klik(id_, "k1"), klik(id_, "k1")]
    assert czekaj(lambda: odebrane(p) == ["k1", "k1"])
    assert czekaj(lambda: linie() == ["raz"] and szkice.szkic(id_).stan == szkice.WYKONANY)
    assert czekaj(lambda: przerobione(s, 1))
    n, s = restart()
    s.start()
    n.kolejka.append(klik(id_, "k1"))
    assert czekaj(lambda: odebrane(n) == ["k1"])
    assert linie() == ["raz"] and szkice.szkic(id_).stan == szkice.WYKONANY


def test_spozniona_zgoda_przechodzi_te_same_sprawdzenia_co_swieza(kamil_slack, monkeypatch):
    p, s, *_ = kamil_slack
    odmowiony, cudzy, wygasly = nowy_szkic("odmowa"), nowy_szkic("cudzy"), nowy_szkic("stary")
    szkice.odrzuc(odmowiony, f"slack:T1:{ANIA}")
    p.kolejka += [klik(odmowiony, "a"), klik(cudzy, "b", BARTEK)]
    assert czekaj(lambda: odebrane(p) == ["a", "b"] and przerobione(s, 2))
    teraz = szkice._teraz()
    monkeypatch.setattr(szkice, "_teraz", lambda: teraz + szkice.WAZNOSC * 1.01)
    p.kolejka.append(klik(wygasly, "c"))
    assert czekaj(lambda: odebrane(p) == ["a", "b", "c"] and przerobione(s, 3))
    time.sleep(0.3)
    assert linie() == [] and szkice.szkic(cudzy).stan == szkice.CZEKA


def test_zmieniona_karta_nie_rusza_od_starego_klikniecia(kamil_slack):
    p, s, *_ = kamil_slack
    stary = nowy_szkic("stara treść")
    nowy = szkice.zastap(
        [stary], {"plik": "proba.txt", "linia": "nowa treść"}, szkice.Podglad("Dopisać", "nowa treść", "proba.txt")
    )
    assert nowy is not None and nowy.id != stary
    p.kolejka.append(klik(stary, "a"))
    assert czekaj(lambda: odebrane(p) == ["a"] and przerobione(s, 1))
    time.sleep(0.3)
    assert linie() == [] and szkice.szkic(nowy.id).stan == szkice.CZEKA


def test_wiadomosc_zapisana_przed_zamknieciem_rusza_po_restarcie_raz(kamil_slack, monkeypatch):
    p, s, restart, zlecenia = kamil_slack
    przerwane = []
    with monkeypatch.context() as c:
        c.setattr(type(s), "_przekaz", lambda _, m: przerwane.append(m["nr"]))  # aplikacja ginie zaraz po potwierdzeniu
        p.kolejka.append(napisz("policz faktury", "w1"))
        assert czekaj(lambda: odebrane(p) == ["w1"] and przerwane == ["w1"])
    n, s2 = restart()
    s2.start()
    assert czekaj(lambda: zlecenia == ["policz faktury"])
    assert czekaj(lambda: przerobione(s2, 1))
    n2, s3 = restart()
    s3.start()
    n2.kolejka.append(napisz("a teraz?", "w2"))
    assert czekaj(lambda: len(zlecenia) == 2) and zlecenia[1] == "a teraz?"


def test_instalacja_z_tokenem_nie_zostawia_kopii(kamil_slack):
    p, s, _, _ = kamil_slack
    s.dodaj()
    p.kolejka.append(z_numerem(od_slacka(instalacja(s._dane["jednorazowy"], nazwa_zespolu="Druga")), "i1"))
    assert czekaj(lambda: odebrane(p) == ["i1"])
    assert s.stan()["nazwa_zespolu"] == "Druga"
    wiersze = odebrane_zdarzenia._db(s._odebrane.plik).execute("SELECT nr, tresc FROM zdarzenia").fetchall()
    assert wiersze == [("i1", None)]


def test_gdy_bot_nie_wstal_zdarzenie_zostaje_w_przekazniku_ale_koniec_zgody_nie(kamil_slack):
    p, s, _, zlecenia = kamil_slack
    s._app = None
    p.kolejka.append(napisz("policz", "w1"))
    koniec = {"type": "event_callback", "team_id": "T1", "event": {"type": "app_uninstalled"}}
    p.kolejka.append(z_numerem(od_slacka({"typ": "zdarzenie", "cialo": json.dumps(koniec)}), "z1"))
    assert czekaj(lambda: odebrane(p) == ["z1"] and s._instalacja() is None)
    assert zlecenia == []


# --- telefon ----------------------------------------------------------------------------------------
def test_telefon_zlecenie_raz_a_pytania_o_stan_bez_zapisu(kamil, tmp_path, monkeypatch):
    t, zlecenia = kamil
    pokoj, urz, klucz = para(t.paruj()["adres"])
    prawdziwe = t._odbierz
    monkeypatch.setattr(t, "_odbierz", lambda s: prawdziwe(z_numerem(s, nr)))
    nr = "p1"
    od_telefonu(t, pokoj, urz, klucz, {"id": "p1", "czas": teraz_ms(), "typ": "ping"})
    assert not (tmp_path / odebrane_zdarzenia.FOLDER).exists()
    nr = "z1"
    z = {"id": "z1", "czas": teraz_ms(), "typ": "zlecenie", "tekst": "raz"}
    od_telefonu(t, pokoj, urz, klucz, z)
    assert czekaj(lambda: len(zlecenia) == 1)
    t._widziane.clear()  # jak po restarcie: dotąd chroniła tylko pamięć
    od_telefonu(t, pokoj, urz, klucz, z)
    time.sleep(0.2)
    assert len(zlecenia) == 1
    assert [m["nr"] for m in t._ws.wyslane if m.get("typ") == "odebrane"] == ["p1", "z1", "z1"]
