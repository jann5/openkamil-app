"""Zadania dla ludzi (zadania_osob.py): lista jest prawdą, a wiadomość z przyciskami za nią idzie."""

import re

import pytest

from openkamil import listy, narzedzia, szkice, tablica, zadania_osob
from openkamil.db import sesja
from openkamil.kanaly import slack_kanal, slack_zadania
from tests.atrapa_kanalow import ZARZAD, ZESPOL, SlackKanalow, nie, praca, zrob
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_zbieranie import SZEF, biuro, blad, przyciski, tresc  # noqa: F401

PRZYDZIEL, STAN = "zadanie_przydziel", "zadanie_stan"
UMOWA = {"zadanie": "Wysłać umowę", "osoba": "@Ania Nowak", "termin": "2026-12-18"}


@pytest.fixture
def slack(biuro, monkeypatch):  # noqa: F811
    biuro.slack = SlackKanalow()
    monkeypatch.setattr(tablica, "_teraz", biuro.zegar)
    monkeypatch.setattr(tablica, "_w_tle", lambda zrob_: zrob_())
    monkeypatch.setattr(slack_kanal, "_wspolne", {})
    monkeypatch.setattr(slack_kanal, "_goscie", {})
    yield biuro.slack
    biuro.spokoj()


def przydziel(*zadania, p=None, **a) -> str:
    return zrob(p or praca("daj Ani Nowak zadanie: wysłać umowę"), PRZYDZIEL, zadania=list(zadania or [UMOWA]), **a)


def klik(slack, w: dict, napis: str, osoba: str) -> None:
    e = przyciski(w)[napis]
    body = {
        "user": {"id": osoba},
        "team": {"id": "T1"},
        "container": {"channel_id": w["channel"], "message_ts": w["ts"]},
        "actions": [{"value": e["value"], "action_id": e["action_id"]}],
    }
    obsluga = {}

    class App:
        def action(self, wzor):
            return lambda f: obsluga.setdefault(wzor, f)

    slack_zadania.zarejestruj(App())
    (f,) = [f for wzor, f in obsluga.items() if re.fullmatch(wzor, e["action_id"])]
    f(ack=lambda: None, body=body, client=slack)


def lista(nazwa: str = "Zadania #zespol", p=None) -> listy.Widok:
    p = p or praca()
    return next(w for w in listy.moje(p.gdzie, p.miejsce) if w.nazwa == nazwa)


def wiersz(nr: int = 1, **k) -> dict:
    with sesja() as s:
        return listy._otworz(s, lista(**k).id, None).dane(nr)


def stan(p, **a) -> str:
    return zrob(p, "narzedzia_wywolaj", nazwa=STAN, argumenty=a)


# --- przydział ----------------------------------------------------------------------------------------------------
def test_zadanie_na_kanale_ma_przyciski_a_lista_termin_i_link(slack):
    wynik = przydziel()
    (w,) = slack.na(ZESPOL)
    assert w["watek"] == "1.1" and list(przyciski(w)) == ["Biorę", "Zrobione", "Nie mogę"]
    for slowo in ("Wysłać umowę", "Dla: <@U_ANIA>", "Termin: ", "Stan: do zrobienia", "Zleca: <@U_SZEF>"):
        assert slowo in tresc(w), tresc(w)
    d = wiersz()
    assert (d["Zadanie"], d["Osoba"], d["Stan"]) == ("Wysłać umowę", "Ania Nowak", "do zrobienia")
    assert d["Termin"].startswith("2026-12-18") and d["Link"].startswith("https://firma.slack.com/archives/C1ZESPOL/")
    assert "Zadania #zespol" in wynik and slack.u("U_ANIA") == []


def test_droga_od_wzięcia_do_konca_i_wiadomosc_dla_zlecajacego(slack):
    przydziel()
    w = slack.na(ZESPOL)[0]
    klik(slack, w, "Biorę", "U_ANIA")
    assert wiersz()["Stan"] == "w toku" and "Stan: w toku" in tresc(w) and "Biorę" not in przyciski(w)
    assert slack.u("U_SZEF") == []  # „biorę” nikogo nie budzi
    klik(slack, w, "Zrobione", "U_ANIA")
    assert wiersz()["Stan"] == "zrobione" and list(przyciski(w)) == ["Otwórz ponownie"]
    (dm,) = slack.u("U_SZEF")
    assert "Wysłać umowę" in dm["text"] and "<@U_ANIA>" in dm["text"]
    klik(slack, w, "Otwórz ponownie", "U_SZEF")
    assert wiersz()["Stan"] == "do zrobienia" and len(slack.u("U_SZEF")) == 1


def test_cudzego_zadania_nikt_nie_odhaczy(slack):
    przydziel()
    w = slack.na(ZESPOL)[0]
    klik(slack, w, "Zrobione", "U_BOB")
    assert wiersz()["Stan"] == "do zrobienia" and slack.szeptem == [("U_BOB", slack_zadania.NIE_TWOJE)]
    slack.konta["U_ANIA"] = {"is_restricted": True}  # gość z zadaniem sprzed zmiany konta
    klik(slack, w, "Zrobione", "U_ANIA")
    assert wiersz()["Stan"] == "do zrobienia" and slack.szeptem[-1][1] == slack_zadania.NIE_Z_KANALU


def test_zadanie_bez_osoby_bierze_pierwsza_chetna(slack):
    przydziel({"zadanie": "Zamówić stoły"}, p=praca("kto weźmie stoły?"))
    w = slack.na(ZESPOL)[0]
    assert list(przyciski(w)) == ["Biorę"] and "kto pierwszy weźmie" in tresc(w)
    stara = {**w, "blocks": list(w["blocks"])}
    klik(slack, w, "Biorę", "U_BOB")
    assert wiersz()["Osoba"] == "Bob Lis" and "Dla: <@U_BOB>" in tresc(w)
    klik(slack, stara, "Biorę", "U_ANIA")  # miała na ekranie starą wersję
    assert wiersz()["Osoba"] == "Bob Lis" and slack.szeptem[-1][0] == "U_ANIA"


def test_prywatnie_do_kazdej_osoby_osobno(slack):
    p = praca("daj zadania: Ani Nowak umowę i Bobowi Lis budżet", rozmowa="D_U_SZEF")
    wynik = przydziel(UMOWA, {"zadanie": "Policzyć budżet", "osoba": "@Bob Lis"}, p=p)
    (a,), (bob,) = slack.u("U_ANIA"), slack.u("U_BOB")
    assert "budżet" not in tresc(a) and "umowę" not in tresc(bob) and slack.na(ZESPOL) == []
    assert "w rozmowach prywatnych" in wynik
    klik(slack, bob, "Nie mogę", "U_BOB")
    assert wiersz(2, nazwa="Przydzielone zadania", p=p)["Stan"] == "nie da się"
    assert "komu przydzielić" in slack.u("U_SZEF")[0]["text"]


def test_osoba_mowi_o_swoim_zadaniu_w_swojej_rozmowie(slack):
    przydziel(p=praca("daj Ani Nowak umowę", rozmowa="D_U_SZEF"))
    ania = praca("umowa poszła", rozmowa="D_U_ANIA", kto="slack:T1:U_ANIA")
    wynik = stan(ania, zadanie="umowe", stan="zrobione")
    assert "Zmienione na liście i pod wiadomością" in wynik and "✓" in tresc(slack.u("U_ANIA")[0])
    assert "Wysłać umowę" in slack.u("U_SZEF")[0]["text"]
    assert "Bez zmian" in stan(ania, zadanie="1", stan="zrobione") and len(slack.u("U_SZEF")) == 1
    # Bob nie widzi zadania Ani, więc nie dowie się nawet, że jest.
    bob = praca("umowa poszła", rozmowa="D_U_BOB", kto="slack:T1:U_BOB")
    wynik, zle = narzedzia.wywolaj(bob, "narzedzia_wywolaj", {"nazwa": STAN, "argumenty": {"zadanie": "1", "stan": "w toku"}})  # fmt: skip
    assert zle and "umow" not in wynik


def test_zadania_zamknietego_kanalu_nie_widac_gdzie_indziej(slack):
    przydziel({"zadanie": "Lista zwolnień", "osoba": "@Ewa Kot"}, p=praca("daj Ewie Kot listę", rozmowa=ZARZAD))
    assert len(slack.na(ZARZAD)) == 1
    p = praca("lista gotowa")
    wynik, zle = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": STAN, "argumenty": {"zadanie": "lista", "stan": "zrobione"}})  # fmt: skip
    assert zle and "zwolnień" not in wynik
    assert not [w for w in listy.moje(p.gdzie, p.miejsce) if "zarzad" in w.nazwa]


# --- zgoda --------------------------------------------------------------------------------------------------------
def test_prywatnie_do_nienazwanej_osoby_czeka_na_karte(slack):
    przydziel(p=praca("rozdziel zadania po spotkaniu", rozmowa="D_U_SZEF"))
    assert slack.wiadomosci == [] and not [w for w in listy.moje(praca().gdzie) if "zadania" in w.nazwa.casefold()]
    (sz,) = szkice.czekajace(SZEF)
    assert "Ania Nowak: Wysłać umowę (do 2026-12-18)" in sz.podglad
    szkice.zatwierdz(sz.id, SZEF)
    assert len(slack.u("U_ANIA")) == 1


# --- lista i wiadomość ---------------------------------------------------------------------------------------------
def test_zmiana_na_liscie_zmienia_wiadomosc(slack):
    przydziel()
    p = praca("umowa zrobiona, przypisz ją Bobowi")
    zrob(p, "lista_zapisz", lista="Zadania #zespol", wiersze=[{listy.NR: 1, "Stan": "zrobione"}])
    w = slack.na(ZESPOL)[0]
    assert "Stan: zrobione" in tresc(w) and "~Wysłać umowę~" in tresc(w)
    zrob(p, "lista_zapisz", lista="Zadania #zespol", wiersze=[{listy.NR: 1, "Stan": "w toku", "Osoba": "Bob Lis"}])
    assert "Dla: Bob Lis" in tresc(w) and "U_ANIA" not in tresc(w)
    klik(slack, w, "Zrobione", "U_ANIA")  # to już nie jest jej zadanie
    assert wiersz()["Stan"] == "w toku"
    klik(slack, w, "Zrobione", "U_SZEF")  # zlecający może
    assert wiersz()["Stan"] == "zrobione"


def test_usuniete_zadanie_nie_udaje_ze_jest(slack):
    przydziel()
    w = slack.na(ZESPOL)[0]
    stara = {**w, "blocks": list(w["blocks"])}
    zadania_osob.wycofaj(lista().id, SZEF, [1])
    tablica.po_zmianie_listy(lista().id)
    assert w["text"] == slack_zadania.USUNIETE and przyciski(w) == {}
    klik(slack, stara, "Zrobione", "U_ANIA")
    assert slack.szeptem == [("U_ANIA", slack_zadania.NIEAKTUALNE)]


def test_niewyslane_zadanie_nie_zostaje_na_liscie(slack):
    slack.awaria["D_U_ANIA"] = blad("cannot_dm_bot")
    p = praca("daj zadania: Ania Nowak umowa, Bob Lis budżet", rozmowa="D_U_SZEF")
    wynik = przydziel(UMOWA, {"zadanie": "Policzyć budżet", "osoba": "@Bob Lis"}, p=p)
    assert "Nie przydzielone:\n- Ania Nowak" in wynik
    with sesja() as s:
        assert set(listy._otworz(s, lista("Przydzielone zadania", p).id, None).wiersze) == {2}


def test_gdy_nic_nie_wyszlo_nowej_listy_tez_nie_ma(slack):
    slack.awaria[ZESPOL] = blad("not_in_channel")
    brak = nie(praca("daj Ani Nowak umowę"), PRZYDZIEL, zadania=[UMOWA])
    assert "żadne zadanie nie wyszło" in brak
    p = praca()
    assert not [w for w in listy.moje(p.gdzie, p.miejsce) if "Zadania" in w.nazwa]


def test_wlasna_lista_z_kolumnami_albo_zdanie_czego_brakuje(slack):  # noqa: ARG001
    p = praca("daj Ani Nowak umowę na liście Targi")
    ks = listy.kolumny([{"nazwa": "Co", "typ": "tekst"}, {"nazwa": "Kto", "typ": "tekst"}])
    listy.zaloz(p.gdzie, p.miejsce, "Targi", ks, zakres="zespol")
    brak = nie(p, PRZYDZIEL, zadania=[UMOWA], lista="Targi")
    assert "Stan" in brak and "nie da się" in brak
    ks = listy.kolumny(
        [{"nazwa": "Task", "typ": "tekst"}, {"nazwa": "Owner", "typ": "tekst"}, {"nazwa": "Uwagi", "typ": "tekst"},
         {"nazwa": "Status", "typ": "wybor", "opcje": ["to do", "in progress", "done", "can't do", "backlog"]}]
    )  # fmt: skip
    listy.zaloz(p.gdzie, p.miejsce, "Launch", ks, zakres="zespol")
    przydziel(p=p, lista="Launch")
    d = wiersz(nazwa="Launch")
    assert (d["Task"], d["Owner"], d["Status"]) == ("Wysłać umowę", "Ania Nowak", "to do")


@pytest.mark.parametrize(
    "a, slowo",
    [
        ({"zadania": []}, "zadania:"),
        ({"zadania": [{"zadanie": "x", "osoba": "@Zenon Nikt"}]}, "Zenon Nikt"),
        ({"zadania": [{"zadanie": "x", "osoba": "#zespol"}]}, "jedną osobę"),
        ({"zadania": [{"zadanie": "x", "osoba": "@Ania Nowak", "termin": "kiedyś"}]}, "termin"),
        ({"zadania": [{"zadanie": "x", "osoba": "@Ewa Kot"}]}, "nie ma: Ewa Kot"),
        ({"zadania": [{"zadanie": "x"}], "kanal": "prywatnie"}, "potrzebuje osoby"),
    ],
)
def test_zly_przydzial_mowi_co_poprawic(slack, a, slowo):
    assert slowo in nie(praca("rozdaj zadania"), PRZYDZIEL, **a)
    assert slack.wiadomosci == []


def test_przydzial_nie_trafia_na_kanal_z_obcymi(slack):
    slack.kanaly[ZESPOL]["obcy"] = True
    assert "spoza zespołu" in nie(praca("daj Ani Nowak umowę"), PRZYDZIEL, zadania=[UMOWA])


def test_usun_moje_dane_odpina_osobe(slack):
    przydziel()
    w, l_ = slack.na(ZESPOL)[0], lista().id
    with sesja() as s:
        assert zadania_osob.usun_osoby(s, "T1", "U_SZEF") == 1
    assert zadania_osob.karty(l_)[1].zlecil == "" and zadania_osob.karty(l_)[1].osoba == "U_ANIA"
    with sesja() as s:
        assert zadania_osob.usun_osoby(s, "T1", "U_ANIA") == 1
    assert zadania_osob.karty(l_) == {}
    klik(slack, w, "Zrobione", "U_ANIA")
    assert slack.szeptem == [("U_ANIA", slack_zadania.NIEAKTUALNE)]


def test_po_angielsku(slack):
    p = praca("Please give Ania Nowak a task: send the contract by Friday")
    przydziel({"zadanie": "Send the contract", "osoba": "@Ania Nowak", "termin": "2026-12-18"}, p=p)
    w = slack.na(ZESPOL)[0]
    assert list(przyciski(w)) == ["I’ll take it", "Done", "I can’t"]
    for slowo in ("For: <@U_ANIA>", "Due", "Status: To do", "Assigned by: <@U_SZEF>"):
        assert slowo in tresc(w), tresc(w)
    klik(slack, w, "I can’t", "U_ANIA")
    assert "Can’t be done" in slack.u("U_SZEF")[0]["text"]
    assert wiersz(nazwa="Tasks #zespol")["Status"] == "can't do"
