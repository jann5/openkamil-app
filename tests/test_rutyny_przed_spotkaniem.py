"""Stałe zadanie „30 minut przed każdym spotkaniem”: kalendarz sprawdzany kodem, jedna kartka na spotkanie."""

# ruff: noqa: F811  (fixtury z innych testów rutyn)

from datetime import timedelta

import pytest

from openkamil import config, narzedzia, rutyny
from openkamil.jezyk_okna import wersja
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import przed_spotkaniem, slack_rutyn, warunki
from tests.test_mac_apki import mac  # noqa: F401
from tests.test_rutyny import START, swiat  # noqa: F401
from tests.test_rutyny_slowami import ANIA, wywolaj, zegar  # noqa: F401

PROSBA = "30 minut przed każdym spotkaniem przygotuj mnie"
OPIS = "30 min przed każdym spotkaniem z kalendarza"


def praca(slowa=PROSBA, rozmowa="D1", osoba=WLASCICIEL):
    m = Miejsce("slack", "T1", rozmowa, "1.1")
    return narzedzia.otworz(Gdzie(osoba, "slack:T1"), kto=ANIA, miejsce=m, slowa=(slowa,))[1]


@pytest.fixture
def kalendarz(mac, zegar, monkeypatch):
    stan, _ = mac
    stan["wydarzenia"] = []
    monkeypatch.setattr(przed_spotkaniem, "_teraz", zegar.zegar)

    def dodaj(id_, za_min, tytul="Demo", **inne):
        od = (START + timedelta(minutes=za_min)).timestamp()
        w = {"id": id_, "tytul": tytul, "od": od, "do": od + 3600, "caly_dzien": False, "miejsce": "", "notatki": "",
             "kalendarz": "Praca", "osoby": [], "powtarza": False, **inne}  # fmt: skip
        stan["wydarzenia"].append(w)
        return w

    stan["dodaj"] = dodaj
    return stan


def zaloz(p=None, **a):
    a = {"tresc": "Przygotuj mnie na to spotkanie", "nazwa": "spotkania", "przed_spotkaniem_minut": 30, **a}
    return wywolaj(p or praca(), "rutyna_zaloz", **a)


def po(zegar, minut):
    """Zegar idzie do chwili START + minut krokami po 5 minut; zwraca, ile razy zadanie ruszyło."""
    ile = 0
    while zegar.zegar.teraz < START + timedelta(minutes=minut):
        zegar.zegar.teraz += timedelta(minutes=5)
        ile += zegar.krok()
    return ile


def test_zakladanie_mowi_po_ludzku_kiedy(kalendarz, zegar):
    t, blad = zaloz()
    assert not blad, t
    assert OPIS in t and "przed najbliższym spotkaniem" in t and "co 15 min" not in t
    [r] = rutyny.lista()
    assert (r["kiedy"], r["warunek"], r["nastepna"], r["przed_spotkaniem"]) == (OPIS, None, None, True)
    t, _ = wywolaj(praca("jakie mam stałe zadania?"), "rutyny_lista")
    assert OPIS in t and "następnie przed najbliższym spotkaniem" in t and "15 min" not in t
    assert "już jest: nr 1" in zaloz()[0] and len(rutyny.lista()) == 1
    assert (
        wersja(warunki.opis({"rodzaj": "spotkanie", "minut": 30}), True)
        == "30 min before every meeting in the calendar"
    )
    assert (
        wersja(warunki.opis({"rodzaj": "spotkanie", "minut": 120}), True) == "2 h before every meeting in the calendar"
    )


def test_lista_w_slacku_po_polsku_i_angielsku(kalendarz, zegar):
    assert not zaloz()[1]
    [w] = rutyny.lista()
    assert slack_rutyn.opis(w).startswith(f"{OPIS}, prywatnie · następnie przed najbliższym spotkaniem")
    en = slack_rutyn.opis(w, en=True)
    assert en.startswith("30 min before every meeting in the calendar") and "before your next meeting" in en


def test_jedna_kartka_na_spotkanie_i_cisza_bez_spotkan(kalendarz, zegar):
    assert not zaloz()[1]
    assert po(zegar, 60) == 0 and zegar.wykonawca.zlecenia == []  # pusty kalendarz: zero wywołań modelu
    w = kalendarz["dodaj"]("A", 100, "Demo oferta")
    assert po(zegar, 65) == 0
    assert po(zegar, 75) == 1
    nota = zegar.wykonawca.zlecenia[-1].nota
    assert "„" in nota and "Demo oferta" in nota and f"A#{int(w['od'])}" in nota and OPIS in nota
    kalendarz["dodaj"]("B", 110, "Drugie")
    assert po(zegar, 90) == 1  # drugie wchodzi w okno, pierwsze już było
    assert "Drugie" in zegar.wykonawca.zlecenia[-1].nota and "Demo oferta" not in zegar.wykonawca.zlecenia[-1].nota
    assert po(zegar, 180) == 0
    assert len(zegar.kanal.w_rozmowie("D1")) == 2


def test_spotkanie_tuz_przed_nami_przy_zakladaniu_tez_sie_liczy(kalendarz, zegar):
    kalendarz["dodaj"]("A", 20)
    assert not zaloz()[1]
    assert po(zegar, 15) == 1


def test_przesuniete_dostaje_kartke_przed_nowa_pora_a_odwolane_nie(kalendarz, zegar):
    assert not zaloz()[1]
    w = kalendarz["dodaj"]("A", 40)
    assert po(zegar, 15) == 1
    w["od"] += 7200
    w["do"] += 7200
    kalendarz["dodaj"]("X", 60, "Odwołane", stan=3)
    kalendarz["dodaj"]("C", 60, "Urlop", caly_dzien=True)
    assert po(zegar, 120) == 0
    assert po(zegar, 140) == 1


def test_przesuniete_i_cofniete_na_te_sama_godzine_ma_dokladnie_jedna_kartke(kalendarz, zegar):
    assert not zaloz()[1]
    byla, bez = kalendarz["dodaj"]("A", 60, "Już miała"), kalendarz["dodaj"]("B", 90, "Jeszcze nie")
    assert po(zegar, 35) == 1
    for w in (byla, bez):
        w["od"] += 86400
    assert po(zegar, 45) == 0
    for w in (byla, bez):
        w["od"] -= 86400
    assert po(zegar, 55) == 0  # kartka na tę godzinę już jest
    assert po(zegar, 85) == 1
    assert "Jeszcze nie" in zegar.wykonawca.zlecenia[-1].nota


def test_restart_nie_powtarza_a_nieudane_probuje_znowu(kalendarz, zegar):
    assert not zaloz()[1]
    kalendarz["dodaj"]("A", 40)
    zegar.wykonawca.odpowiedz = RuntimeError("limit")
    assert po(zegar, 10) == 1
    zegar.wykonawca.odpowiedz = "Kartka"
    assert po(zegar, 20) == 1  # nic nie dotarło, więc jeszcze raz
    zegar.uruchom()
    assert po(zegar, 60) == 0


def test_kalendarz_bez_zgody_nie_zaklada_a_potem_alarmuje_opisem(kalendarz, zegar):
    kalendarz["kalendarz"] = 2
    t, blad = zaloz()
    assert blad and "Kalendarz" in t and not rutyny.lista()
    kalendarz["kalendarz"] = 3
    assert not zaloz()[1]
    kalendarz["kalendarz"] = 2
    po(zegar, 30)
    [alarm] = zegar.kanal.w_rozmowie("D1")
    assert OPIS in alarm and "15 min" not in alarm


def test_na_kanale_i_nie_dla_wlasciciela_podpowiada_droge(kalendarz, zegar, monkeypatch):
    t, blad = zaloz(praca(rozmowa="C1"))
    assert blad and "prywatnie" in t
    t, blad = zaloz(praca(osoba=ANIA))
    assert blad and "codziennie o 7:30" in t
    monkeypatch.setenv("OPENKAMIL_EKRAN", "0")
    config.ustawienia.cache_clear()
    t, blad = zaloz()
    assert blad and "codziennie o 7:30" in t
    assert not rutyny.lista()


def test_tylko_gdy_osoba_o_to_prosila_i_bez_stalej_pory(kalendarz, zegar):
    t, blad = zaloz(praca("ogarnij mi kalendarz"))
    assert blad and "Zapytaj ją" in t
    t, blad = zaloz(praca("codziennie o 8 przygotuj mnie przed spotkaniami"))
    assert blad and "zwykłe zadanie o tej porze" in t
    t, blad = zaloz(przed_spotkaniem_minut=3)
    assert blad and "od 5 minut" in t
    t, blad = zaloz(tylko_gdy_nowy_mail=True)
    assert blad and "jeden warunek" in t
    assert not rutyny.lista()


def test_zmiana_ile_wczesniej_slowami_a_stala_pora_odmowa(kalendarz, zegar):
    assert not zaloz()[1]
    t, blad = wywolaj(
        praca("zmień na 15 minut przed"), "rutyna_zmien", akcja="zmien", numer="1", kiedy="15 minut przed"
    )
    assert not blad and "15 min przed każdym spotkaniem" in t, t
    t, blad = wywolaj(praca("zmień na 9"), "rutyna_zmien", akcja="zmien", numer="1", kiedy="codziennie o 9")
    assert blad and "nie o stałej porze" in t
    assert rutyny.jedna(1)["kiedy"].startswith("15 min przed")
    kalendarz["dodaj"]("A", 40)
    assert po(zegar, 20) == 0 and po(zegar, 25) == 1


def test_wstrzymane_nie_rusza_a_wznowione_tak(kalendarz, zegar):
    assert not zaloz()[1]
    assert not wywolaj(praca("wstrzymaj"), "rutyna_zmien", akcja="wstrzymaj", numer="1")[1]
    kalendarz["dodaj"]("A", 60)
    assert po(zegar, 40) == 0
    t, blad = wywolaj(praca("wznów"), "rutyna_zmien", akcja="wznow", numer="1")
    assert not blad and "następnie przed najbliższym spotkaniem" in t, t
    assert po(zegar, 50) == 1


def test_okno_aplikacji_zmienia_minuty(kalendarz, zegar, monkeypatch):
    from fastapi.testclient import TestClient

    from openkamil import rutyny_api
    from openkamil.app import utworz_api

    monkeypatch.setattr(rutyny_api, "_wlasciciel_w_slacku", lambda: None)
    okno = TestClient(utworz_api(), base_url="http://localhost", client=("127.0.0.1", 1), headers={"X-OpenKamil": "1"})
    assert not zaloz()[1]
    r = okno.patch("/ai/rutyny/1", json={"kiedy": "Godzinę przed spotkaniem"})
    assert r.status_code == 200 and r.json()["kiedy"] == "1 godz. przed każdym spotkaniem z kalendarza", r.text
    r = okno.patch("/ai/rutyny/1", json={"kiedy": "codziennie o 9"})
    assert r.status_code == 422 and "nie o stałej porze" in r.json()["detail"]
    assert okno.patch("/ai/rutyny/1", json={"nazwa": "Kartki"}).json()["nazwa"] == "Kartki"


@pytest.mark.parametrize(
    ("tekst", "ile"),
    [("15 minut przed", 15), ("2 godziny wcześniej", 120), ("godzinę przed", 60), ("pół godziny przed", 30),
     ("kwadrans przed", 15), ("an hour before", 60), ("codziennie o 9", None), ("1,5 godziny przed", None)],
)  # fmt: skip
def test_minuty_ze_slow(tekst, ile):
    assert przed_spotkaniem.minuty(tekst) == ile


def test_inne_warunki_bez_zmian():
    assert warunki.rusza({"rodzaj": "plik"}, "a", "b") and not warunki.rusza({"rodzaj": "plik"}, "a", "a")
    assert warunki.sprawdz_po({"rodzaj": "plik"}, START, START - timedelta(hours=1)) == START
    assert not warunki.zamiast_pory(None)
