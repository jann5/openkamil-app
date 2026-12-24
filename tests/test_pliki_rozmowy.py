"""Kamil wie, który plik przyszedł z tą wiadomością, a które są wcześniejsze: na każdym kanale, bez ukrywania żadnego."""

import os
import time
from pathlib import Path

import pytest

from openkamil import kolejka, narzedzia, obrazy, pliki_rozmowy, pliki_zlecen, wykonawca, zachowanie
from openkamil.db.modele import ZlecenieWKolejce
from openkamil.kanaly import slack as kanal_slacka
from openkamil.pamiec import Gdzie
from openkamil.pliki_rozmowy import Pochodzenie
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.rozmowa.obsluga import SAME_PLIKI

from .atrapa_discorda import wiadomosc as dc_wiadomosc
from .atrapa_slacka import ANIA, BARTEK, KAMIL
from .atrapa_teams import aktywnosc, plik_od
from .atrapa_telegrama import wiadomosc as tg_wiadomosc
from .test_discord import _zalacznik, dc  # noqa: F401  (fixture)
from .test_email_kanal import e  # noqa: F401  (fixture)
from .test_obrazy import kolor, zapisz
from .test_slack_poprawki import CSV, bez_nazw_kanalow, bot, plik_slacka, pobrane  # noqa: F401  (fixtures)
from .test_teams_pliki import t  # noqa: F401  (fixture)
from .test_telegram import tg  # noqa: F401  (fixture)

TERAZ = 1_790_000_000.0
DZIEN = 24 * 3600


def ts(przed: float = 0) -> str:
    return f"{TERAZ - przed:.6f}"


def podglad(cel: dict):
    """Wykonawca zapisuje, co Kamil widzi: listy plików i ich treść."""

    def wykonaj(z: Zlecenie):
        cel["linie"] = pliki_rozmowy.linie(z.zalaczniki)
        cel["pliki"] = {p.name: p.read_bytes() for p in z.zalaczniki.iterdir()} if z.zalaczniki else {}
        return "Gotowe."

    return wykonaj


def linia(linie: list[str], poczatek: str) -> str:
    return next((w for w in linie if w.startswith(poczatek)), "")


NOWE, DAWNE, STARE = "Pliki z tej wiadomości: ", "Wcześniejsze pliki w rozmowie", "Starsze pliki w rozmowie"


# --- Slack ------------------------------------------------------------------------------------------------------------
def slack_rozmowa(bot, teraz: list[dict], wczesniej: list[dict]) -> dict:  # noqa: F811
    bot.atrapa.wiadomosci["conversations.replies"] = [{"ts": ts(), "user": ANIA, "files": teraz}]
    bot.atrapa.wiadomosci["conversations.history"] = wczesniej
    cel: dict = {}
    bot.wynik = podglad(cel)
    bot.wyslij("uporządkuj to", ts())
    return cel


def test_slack_plik_z_prosby_osobno_a_wczesniejsze_dalej_widoczne(bot, pobrane):  # noqa: F811
    pliki, _ = pobrane
    pliki |= {"lista.csv": b"lista", "wydatki.csv": b"wydatki", "umowa.csv": b"umowa"}
    w = slack_rozmowa(
        bot,
        [plik_slacka("F3", "lista.csv")],
        [
            {"ts": ts(1200), "user": ANIA, "files": [plik_slacka("F1", "umowa.csv")]},
            {"ts": ts(300), "user": ANIA, "files": [plik_slacka("F2", "wydatki.csv")]},
        ],
    )
    assert w["linie"][0] == NOWE + "lista.csv"
    dawne = linia(w["linie"], DAWNE)
    assert dawne.index("wydatki.csv") < dawne.index("umowa.csv")  # od najnowszego
    assert "lista.csv" not in dawne and "od osoby, która teraz zleca" in dawne
    assert time.strftime("%d.%m.%Y %H:%M", time.localtime(TERAZ - 300)) in dawne
    assert set(w["pliki"]) == {"lista.csv", "wydatki.csv", "umowa.csv"}  # nic nie ukryte


def test_slack_prosba_bez_pliku_widzi_plik_wyslany_chwile_wczesniej(bot, pobrane):  # noqa: F811
    pobrane[0]["wydatki.csv"] = b"wydatki"
    w = slack_rozmowa(bot, [], [{"ts": ts(60), "user": ANIA, "files": [plik_slacka("F1", "wydatki.csv")]}])
    assert w["linie"][0] == NOWE + "brak"
    assert "wydatki.csv" in linia(w["linie"], DAWNE) and w["pliki"] == {"wydatki.csv": b"wydatki"}


def test_slack_wczorajszy_plik_jest_na_liscie_i_da_sie_pobrac(bot, pobrane):  # noqa: F811
    pliki, prosby = pobrane
    pliki |= {"dzis.csv": b"dzis", "wczoraj.csv": b"wczoraj"}
    wczoraj = plik_slacka("F1", "wczoraj.csv")
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {"ts": ts(), "user": ANIA, "files": [plik_slacka("F2", "dzis.csv")]}
    ]
    bot.atrapa.wiadomosci["conversations.history"] = [{"ts": ts(DZIEN), "user": ANIA, "files": [wczoraj]}]
    w: dict = {}

    def wykonaj(z: Zlecenie):
        w["linie"] = pliki_rozmowy.linie(z.zalaczniki)
        w["do_pobrania"] = pliki_rozmowy.do_pobrania(z.zalaczniki)
        w["pobrane na start"] = len(prosby)
        _, uwagi = kanal_slacka.zapisz_pliki(list(w["do_pobrania"].values()), z.zalaczniki, "t")
        w["po"], w["uwagi"] = pliki_rozmowy.linie(z.zalaczniki), uwagi
        return "Gotowe."

    bot.wynik = wykonaj
    bot.wyslij("porównaj z tym, co wysłałem wczoraj", ts())
    assert w["linie"][0] == NOWE + "dzis.csv" and w["pobrane na start"] == 1
    stare = linia(w["linie"], STARE)
    assert "wczoraj.csv" in stare and "numer F1" in stare and "rozmowa_szukaj" in stare
    assert list(w["do_pobrania"]) == ["F1"] and w["uwagi"] == []
    assert "wczoraj.csv" in linia(w["po"], DAWNE) and not linia(w["po"], STARE)


def test_slack_te_same_nazwy_zostaja_dwoma_plikami_takze_przy_drugim_pobraniu(tmp_path):
    kat = tmp_path / "wejscie"
    kat.mkdir()
    pliki_rozmowy.zacznij(kat, ts(), ANIA, TERAZ)
    tresci = {"nowy": b"nowa wersja", "stary": b"stara wersja"}

    def pobierz(adres, token, limit=0):  # noqa: ARG001
        return tresci["nowy" if "F2" in adres else "stary"]

    nowy = {**plik_slacka("F2", "faktura.csv"), "url_private_download": "https://files.slack.com/F2"}
    stary = {**plik_slacka("F1", "faktura.csv"), "url_private_download": "https://files.slack.com/F1"}
    lista = [
        {**stary, "_ts": ts(60), "_wiadomosc": ts(60), "_autor": ANIA},
        {**nowy, "_ts": ts(), "_wiadomosc": ts(), "_autor": ANIA},
    ]
    for _ in range(2):
        zapisane, uwagi = kanal_slacka.zapisz_pliki(lista, kat, "t", pobierz)
        assert uwagi == [] and zapisane == ["faktura.csv", "faktura (2).csv"]
        assert (kat / "faktura.csv").read_bytes() == b"nowa wersja"
        assert (kat / "faktura (2).csv").read_bytes() == b"stara wersja"
        assert len(list(kat.iterdir())) == 2
    linie = pliki_rozmowy.linie(kat)
    assert linie[0] == NOWE + "faktura.csv" and "faktura (2).csv (w rozmowie: faktura.csv, " in linie[1]


def test_slack_limit_obcina_najstarsze_a_nie_plik_z_prosby(bot, pobrane, monkeypatch):  # noqa: F811
    pliki, _ = pobrane
    monkeypatch.setattr(kanal_slacka, "MAX_PLIKOW", 2)
    pliki |= {"nowy.csv": b"n", "a.csv": b"a", "b.csv": b"b"}
    w = slack_rozmowa(
        bot,
        [plik_slacka("F9", "nowy.csv")],
        [
            {"ts": ts(900), "user": ANIA, "files": [plik_slacka("F1", "a.csv")]},
            {"ts": ts(60), "user": ANIA, "files": [plik_slacka("F2", "b.csv")]},
        ],
    )
    assert set(w["pliki"]) == {"nowy.csv", "b.csv"}


def test_slack_plik_oddany_przez_kamila_jest_wczesniejszy_i_od_kamila(bot, pobrane):  # noqa: F811
    pobrane[0].update({"stary.csv": b"kamila", "nowy.csv": b"od Ani"})
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {"ts": ts(500), "user": KAMIL, "files": [plik_slacka("F1", "stary.csv") | {"name": "ceny.csv"}]},
        {"ts": ts(), "user": ANIA, "files": [plik_slacka("F2", "nowy.csv") | {"name": "ceny.csv"}]},
    ]
    w: dict = {}
    bot.wynik = podglad(w)
    bot.wyslij("popraw ten", ts())
    assert w["linie"][0] == NOWE + "ceny.csv" and w["pliki"]["ceny.csv"] == b"od Ani"
    assert "ceny (2).csv (w rozmowie: ceny.csv, " in linia(w["linie"], DAWNE)
    assert linia(w["linie"], DAWNE).endswith("od Kamil)")


def test_slack_plik_innej_osoby_z_watku_jest_wczesniejszy_i_podpisany(bot, pobrane):  # noqa: F811
    pobrane[0]["faktury.csv"] = CSV
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {"ts": ts(500), "user": BARTEK, "files": [plik_slacka("F1", "faktury.csv")]},
        {"ts": ts(), "user": ANIA},
    ]
    w: dict = {}
    bot.wynik = podglad(w)
    bot.wyslij("policz to", ts())
    assert w["linie"][0] == NOWE + "brak" and f"od {BARTEK}" in linia(w["linie"], DAWNE)


def test_sam_plik_bez_slow_pyta_tylko_o_ten_plik(bot, pobrane):  # noqa: F811
    pliki, _ = pobrane
    pliki |= {"nowy.csv": b"n", "dawny.csv": b"d"}
    bot.atrapa.wiadomosci["conversations.replies"] = [
        {"ts": ts(), "user": ANIA, "files": [plik_slacka("F2", "nowy.csv")]}
    ]
    bot.atrapa.wiadomosci["conversations.history"] = [
        {"ts": ts(60), "user": ANIA, "files": [plik_slacka("F1", "dawny.csv")]}
    ]
    bot.wyslij("", ts())
    assert bot.teksty()[-1] == SAME_PLIKI.format(pliki="nowy.csv")


# --- Teams i e-mail ---------------------------------------------------------------------------------------------------
def test_teams_plik_z_prosby_i_wczesniejszy(t):  # noqa: F811
    w: dict = {}
    t.rozmowa.wykonawca = podglad(w)
    t.wyslij(aktywnosc(t.atrapa, "1001", "", attachments=[plik_od(t.atrapa, "wydatki.csv", b"w")]))
    t.wyslij(aktywnosc(t.atrapa, "1002", "Uporządkuj", attachments=[plik_od(t.atrapa, "lista.csv", b"l")]))
    assert w["linie"][0] == NOWE + "lista.csv" and "wydatki.csv" in linia(w["linie"], DAWNE)
    t.wyslij(aktywnosc(t.atrapa, "1003", "A teraz porównaj oba"))
    assert w["linie"][0] == NOWE + "brak"
    dawne = linia(w["linie"], DAWNE)
    assert dawne.index("lista.csv") < dawne.index("wydatki.csv") and set(w["pliki"]) == {"lista.csv", "wydatki.csv"}


def test_email_zalacznik_z_tego_maila_i_z_poprzedniego_o_tej_samej_nazwie(e):  # noqa: F811
    w: dict = {}
    e.wynik = podglad(w)
    e.odebrano(zalaczniki=[("faktura.csv", "text/csv", b"stara")])
    assert w["linie"] == [NOWE + "faktura.csv"]
    for p in (e.kanal.katalog / "zalaczniki").rglob("*.csv"):
        os.utime(p, (time.time() - DZIEN,) * 2)
    e.odebrano(
        msgid="<m2@test.local>",
        temat="Re: Raport",
        In_Reply_To="<m1@test.local>",
        References="<m1@test.local>",
        zalaczniki=[("faktura.csv", "text/csv", b"nowa")],
    )
    assert w["pliki"] == {"faktura.csv": b"nowa", "faktura (2).csv": b"stara"}
    assert w["linie"][0] == NOWE + "faktura.csv" and "faktura (2).csv" in linia(w["linie"], DAWNE)


# --- Telegram i Discord -----------------------------------------------------------------------------------------------
def test_telegram_plik_z_prosby_i_wczesniejsze_tego_samego_dnia(tg):  # noqa: F811
    tg.polacz_wlasciciela()
    w: dict = {}
    tg.odpowiedz = podglad(w)
    tg.atrapa.pliki.update({"F1": b"stara", "F2": b"nowa"})
    tg.wyslij(tg_wiadomosc(document={"file_id": "F1", "file_name": "faktura.csv", "file_size": 5}))
    for p in tg.m.kanal().pliki.lista():  # wysłany kilka godzin wcześniej
        p.czas -= 5 * 3600
    dok = {"file_id": "F2", "file_name": "faktura.csv", "file_size": 4}
    tg.wyslij(tg_wiadomosc(document=dok, caption="porównaj z poprzednią"))
    assert w["pliki"] == {"faktura.csv": b"nowa", "faktura (2).csv": b"stara"}
    assert w["linie"][0] == NOWE + "faktura.csv" and "faktura (2).csv" in linia(w["linie"], DAWNE)


def test_telegram_plik_z_przytoczonej_wiadomosci_nie_udaje_nowego(tg):  # noqa: F811
    tg.polacz_wlasciciela()
    w: dict = {}
    tg.odpowiedz = podglad(w)
    tg.atrapa.pliki["F1"] = b"x"
    dawna = tg_wiadomosc(document={"file_id": "F1", "file_name": "umowa.csv", "file_size": 1})
    dawna["date"] -= 3 * DZIEN
    tg.wyslij(tg_wiadomosc("streść to", odpowiedz_na=dawna))
    assert w["linie"][0] == NOWE + "brak"
    assert time.strftime("umowa.csv (%d.%m.%Y %H:%M", time.localtime(dawna["date"])) in linia(w["linie"], DAWNE)


def test_discord_plik_z_prosby_i_wczesniejszy(dc):  # noqa: F811
    dc.dodaj_serwer()
    w: dict = {}
    dc.odpowiedz = podglad(w)
    dc.wyslij(dc_wiadomosc("", attachments=[_zalacznik(dc, "F1", "wydatki.csv", b"w")]))
    dc.wyslij(dc_wiadomosc("uporządkuj", attachments=[_zalacznik(dc, "F2", "lista.csv", b"l")]))
    assert w["linie"][0] == NOWE + "lista.csv" and "wydatki.csv" in linia(w["linie"], DAWNE)
    dc.wyslij(dc_wiadomosc("a teraz oba"))
    assert w["linie"][0] == NOWE + "brak" and set(w["pliki"]) == {"lista.csv", "wydatki.csv"}


# --- okno aplikacji i telefon -----------------------------------------------------------------------------------------
def test_aplikacja_nowe_pliki_to_te_ktorych_nie_miala_zadna_wczesniejsza_wiadomosc():
    pliki_zlecen.zapisz("r-1", "wydatki.csv", b"w")
    k = pliki_zlecen.wejscie("r-1", "policz", False)
    assert pliki_rozmowy.linie(k) == [NOWE + "wydatki.csv"]
    pliki_zlecen.zapisz("r-1", "lista.csv", b"l")
    for _ in range(2):  # drugi raz: „Spróbuj ponownie” z tą samą wiadomością
        k = pliki_zlecen.wejscie("r-1", "uporządkuj", True)
        linie = pliki_rozmowy.linie(k)
        assert linie[0] == NOWE + "lista.csv" and "wydatki.csv" in linia(linie, DAWNE)
    linie = pliki_rozmowy.linie(pliki_zlecen.wejscie("r-1", "a teraz krócej", True))
    assert linie[0] == NOWE + "brak" and "lista.csv" in linia(linie, DAWNE)


def test_aplikacja_plik_dolaczony_jeszcze_raz_nalezy_do_nowej_wiadomosci():
    """„Popraw” i „Daj Kamilowi” dołączają plik, który rozmowa już ma: Kamil wie, że chodzi o niego, i nie widzi kopii."""
    pliki_zlecen.zapisz("r-3", "wydatki.csv", b"w")
    pliki_zlecen.zapisz("r-3", "lista.csv", b"l")
    pliki_zlecen.wejscie("r-3", "policz", False)
    pliki_zlecen.zapisz("r-3", "wydatki.csv", b"w")
    linie = pliki_rozmowy.linie(pliki_zlecen.wejscie("r-3", "policz jeszcze raz", True))
    assert linie[0] == NOWE + "wydatki.csv" and "lista.csv" in linia(linie, DAWNE)
    linie = pliki_rozmowy.linie(pliki_zlecen.wejscie("r-3", "dziękuję", True))
    assert linie[0] == NOWE + "brak"


def test_aplikacja_rozmowa_sprzed_aktualizacji_nie_bierze_starych_plikow_za_nowe():
    stary = pliki_zlecen.zapisz("r-2", "stary.csv", b"s")
    os.utime(stary, (time.time() - DZIEN,) * 2)
    pliki_zlecen.zapisz("r-2", "nowy.csv", b"n")
    linie = pliki_rozmowy.linie(pliki_zlecen.wejscie("r-2", "policz", True))
    assert linie[0] == NOWE + "nowy.csv" and "stary.csv" in linia(linie, DAWNE)


# --- wspólne ----------------------------------------------------------------------------------------------------------
@pytest.fixture
def katalog(tmp_path):
    k = tmp_path / "wejscie"
    k.mkdir()
    pliki_rozmowy.zacznij(k, "m2", ANIA, TERAZ)
    yield k
    pliki_rozmowy.zapomnij(k)


def plik(k: Path, nazwa: str, wiadomosc: str, kiedy: float, autor: str = ANIA) -> Path:
    (k / nazwa).write_bytes(nazwa.encode())
    pliki_rozmowy.dopisz(k / nazwa, Pochodzenie(nazwa, nazwa, kiedy, autor, wiadomosc))
    return k / nazwa


def test_plik_doslany_po_prosbie_liczy_sie_do_niej_tylko_od_tej_samej_osoby(katalog):
    plik(katalog, "doslany.csv", "m3", TERAZ + 20)
    plik(katalog, "cudzy.csv", "m4", TERAZ + 30, BARTEK)
    linie = pliki_rozmowy.linie(katalog)
    assert linie[0] == NOWE + "doslany.csv" and "cudzy.csv" in linia(linie, DAWNE)


def test_pliki_dane_do_zadania_zachowuja_nazwe_a_plik_z_rozmowy_nie_ginie(katalog, tmp_path):
    plik(katalog, "raport.csv", "m1", TERAZ - 60)
    zrodlo = tmp_path / "zadanie"
    zrodlo.mkdir()
    (zrodlo / "raport.csv").write_bytes(b"z zadania")
    for _ in range(2):  # powtórka nic nie dokłada
        pliki_rozmowy.daj_do_zadania(katalog, zrodlo)
    assert (katalog / "raport.csv").read_bytes() == b"z zadania"
    assert (katalog / "raport (2).csv").read_bytes() == b"raport.csv" and len(list(katalog.iterdir())) == 2
    linie = pliki_rozmowy.linie(katalog)
    assert "Pliki dane do tego zadania: raport.csv" in linie and "raport (2).csv" in linia(linie, DAWNE)


def test_polecenie_i_plik_czytaj_pokazuja_te_same_listy(katalog):
    plik(katalog, "nowy.csv", "m2", TERAZ)
    plik(katalog, "dawny.csv", "m1", TERAZ - 60)
    linie = pliki_rozmowy.linie(katalog)
    tekst = wykonawca.polecenie("policz", zalaczniki=["dawny.csv", "nowy.csv"], lista_plikow=linie)
    assert all(x in tekst for x in linie) and "Załączniki w tym zleceniu" not in tekst
    praca = narzedzia.Praca(gdzie=Gdzie(), wejscie=katalog)
    assert narzedzia._plik_czytaj(praca, {}).splitlines()[:2] == linie
    assert pliki_rozmowy.podpisane(katalog) == ["dawny.csv (z wcześniejszej wiadomości)", "nowy.csv"]
    assert "Pliki z tej" not in "".join(zachowanie.kontekst(zalaczniki=["a.csv"]))  # bez spisu: jak dawniej


def test_obraz_z_tej_wiadomosci_idzie_przed_wczesniejszym(katalog, tmp_path):
    zapisz(katalog / "dawny.png", kolor(), "PNG")
    zapisz(katalog / "nowy.png", kolor(), "PNG")
    pliki_rozmowy.dopisz(katalog / "dawny.png", Pochodzenie("1", "dawny.png", TERAZ - 5, ANIA, "m1"))
    pliki_rozmowy.dopisz(katalog / "nowy.png", Pochodzenie("2", "nowy.png", TERAZ, ANIA, "m2"))
    cwd = tmp_path / "praca"
    cwd.mkdir()
    w = obrazy.na_start(katalog, cwd)
    assert [o.nazwa for _, o in w.dolaczone] == ["nowy.png", "dawny.png"]
    d = w.dopisek(dolaczone_widac=True, narzedzia=True)
    nowe, dawne = d.split("Po nich widzisz obrazy z wcześniejszych wiadomości")
    assert "nowy.png" in nowe and "dawny.png" not in nowe and "dawny.png" in dawne


def test_czas_wiadomosci_przezywa_restart_kolejki():
    zl = Zlecenie(Miejsce("teams", "T", "R", "1"), ANIA, "policz", [], True, przyjeto=TERAZ)
    wiersz = ZlecenieWKolejce(dane=kolejka.zapisz(zl, "1"), proby=0)
    assert kolejka.odczytaj(wiersz)[0].przyjeto == TERAZ
