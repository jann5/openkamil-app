"""Plik przysłany przed ponownym uruchomieniem OpenKamil dalej trafia do zlecenia: Telegram, Discord i Teams."""

import time
from types import SimpleNamespace

import pytest

from openkamil import config, przechowywanie
from openkamil.kanaly import pamiec_plikow
from openkamil.kanaly.telegram import PAMIEC_PLIKOW_S, PlikTg

from .atrapa_discorda import wiadomosc as dc_wiadomosc
from .atrapa_teams import aktywnosc, plik_od
from .atrapa_telegrama import wiadomosc as tg_wiadomosc
from .system import tylko_wlasciciel
from .test_discord import Dc, _zalacznik, dc  # noqa: F401  (fixture)
from .test_pliki_rozmowy import DAWNE, NOWE, linia, podglad
from .test_teams_pliki import Teams, t  # noqa: F401  (fixture)
from .test_telegram import Tg, tg  # noqa: F401  (fixture)


def folder():
    return config.ustawienia().katalog_danych / pamiec_plikow.FOLDER


def pamiec(nazwa: str = "telegram-1") -> pamiec_plikow.PamiecPlikow[PlikTg]:
    return pamiec_plikow.PamiecPlikow(nazwa, PlikTg, PAMIEC_PLIKOW_S, 3)


def plik(nr: str, czas: float | None = None) -> PlikTg:
    return PlikTg("1", "1", "7", time.time() if czas is None else czas, nr, f"tajna-{nr}.csv", 1, "dokument", nr)


def sprawdz(w: dict) -> None:
    assert w["pliki"] == {"wydatki.csv": b"w"}
    assert w["linie"][0] == NOWE + "brak" and "wydatki.csv" in linia(w["linie"], DAWNE)


def test_telegram_po_restarcie(tg):  # noqa: F811
    tg.polacz_wlasciciela()
    tg.atrapa.pliki["F1"] = b"w"
    tg.wyslij(tg_wiadomosc(document={"file_id": "F1", "file_name": "wydatki.csv", "file_size": 1}))
    tg.m.zamknij()
    nowy, w = Tg(tg.atrapa), {}
    nowy.odpowiedz = podglad(w)
    assert nowy.m.start()
    try:
        nowy.wyslij(tg_wiadomosc("podsumuj ten plik"))
    finally:
        nowy.m.zamknij()
    sprawdz(w)
    nowy.m.odlacz()  # bot nie działa, a jego zapis i tak znika
    assert list(folder().iterdir()) == []


def test_discord_po_restarcie(dc):  # noqa: F811
    dc.dodaj_serwer()
    dc.wyslij(dc_wiadomosc("", attachments=[_zalacznik(dc, "F1", "wydatki.csv", b"w")]))
    dc.m.zamknij()
    nowy, w = Dc(dc.atrapa), {}
    nowy.odpowiedz = podglad(w)
    assert nowy.m.start()
    try:
        nowy.dodaj_serwer()
        nowy.wyslij(dc_wiadomosc("podsumuj ten plik"))
    finally:
        nowy.m.zamknij()
    sprawdz(w)


def test_teams_po_restarcie(t, tmp_path):  # noqa: F811
    t.wyslij(aktywnosc(t.atrapa, "1001", "", attachments=[plik_od(t.atrapa, "wydatki.csv", b"w")]))
    nowy, w = Teams(t.atrapa, tmp_path), {}
    nowy.rozmowa.wykonawca = podglad(w)
    nowy.wyslij(aktywnosc(t.atrapa, "1002", "podsumuj ten plik"))
    sprawdz(w)


def test_zapis_jest_zaszyfrowany_i_tylko_dla_wlasciciela():
    pamiec().dodaj([plik("F1")])
    (p,) = folder().iterdir()
    assert b"tajna" not in p.read_bytes()
    tylko_wlasciciel(p)
    assert pamiec().lista() == [plik("F1", pamiec().lista()[0].czas)]
    assert pamiec("telegram-2").lista() == []  # inny bot, inne pliki


def test_stare_pliki_wypadaja_i_lista_ma_limit():
    pamiec().dodaj([plik("S", time.time() - PAMIEC_PLIKOW_S - 1), plik("A")])
    m = pamiec()
    for nr in "BCDE":
        m.dodaj([plik(nr)])
    assert [p.file_id for p in pamiec().lista()] == ["B", "C", "D", "E"]


@pytest.mark.parametrize("tresc", [b"", b"nie-base64!", b"AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"])
def test_uszkodzony_zapis_nie_zatrzymuje_pracy(tresc):
    pamiec().dodaj([plik("A")])
    next(folder().iterdir()).write_bytes(tresc)
    m = pamiec()
    assert m.lista() == []
    m.dodaj([plik("B")])
    assert [p.file_id for p in pamiec().lista()] == ["B"]


def test_bez_zapisu_na_dysku_plik_zostaje_w_pamieci():
    folder().parent.mkdir(parents=True, exist_ok=True)
    folder().write_text("tu nie powstanie folder")
    m = pamiec()
    m.dodaj([plik("A")])
    assert [p.file_id for p in m.lista()] == ["A"]


def test_usun_moje_dane_czysci_dysk_i_dzialajaca_aplikacje():
    from openkamil import dane_osoby

    m = pamiec()
    m.dodaj([plik("A")])
    dane_osoby._usun_pliki(SimpleNamespace(pliki=0, nie_udalo_sie=[]))  # noqa: SLF001
    assert m.lista() == [] and not folder().exists()
    assert pamiec_plikow.FOLDER in przechowywanie.KATALOGI_PLIKOW


# --- usunięta wiadomość -----------------------------------------------------------------------------------------------
def test_discord_plik_z_usunietej_wiadomosci_nie_wraca(dc):  # noqa: F811
    dc.dodaj_serwer()
    w: dict = {}
    dc.odpowiedz = podglad(w)
    zly = dc_wiadomosc("", attachments=[_zalacznik(dc, "F1", "zly.csv", b"z")])
    dc.wyslij(zly)
    dc.wyslij(dc_wiadomosc("", attachments=[_zalacznik(dc, "F2", "dobry.csv", b"d")]))
    usun = {"id": zly["id"], "channel_id": zly["channel_id"]}
    assert dc.m.obsluz("MESSAGE_DELETE", usun) == "dopisz"
    assert dc.m.obsluz("MESSAGE_DELETE", {**usun, "id": "1"}) == "pomin"  # wiadomość, której Kamil nie zna
    dc.wyslij(dc_wiadomosc("podsumuj"))
    assert w["pliki"] == {"dobry.csv": b"d"}


def test_teams_plik_z_usunietej_wiadomosci_nie_wraca(t):  # noqa: F811
    w: dict = {}
    t.rozmowa.wykonawca = podglad(w)
    t.wyslij(aktywnosc(t.atrapa, "1001", "", attachments=[plik_od(t.atrapa, "zly.csv", b"z")]))
    t.wyslij(aktywnosc(t.atrapa, "1002", "", attachments=[plik_od(t.atrapa, "dobry.csv", b"d")]))
    t.wyslij({**aktywnosc(t.atrapa, "1001", ""), "type": "messageDelete"})
    t.wyslij(aktywnosc(t.atrapa, "1003", "podsumuj"))
    assert w["pliki"] == {"dobry.csv": b"d"}
