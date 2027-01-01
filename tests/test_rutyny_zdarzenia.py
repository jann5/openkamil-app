"""Czekanie na zdarzenie (plik, strona, sygnał, pora) i łańcuch kroków z wynikiem i błędem."""

# ruff: noqa: F811  (fixtury z innych testów rutyn)

from __future__ import annotations

import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from openkamil import czekanie_na_system as cz
from openkamil import narzedzia, plan_zadania, rutyny, slad_pracy
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie, Zlecenie
from openkamil.rutyny import aplikacja, czekanie, harmonogram, warunki, zaczep, zdarzenia
from tests.test_rutyny import START, swiat  # noqa: F401
from tests.test_rutyny_slowami import ANIA, praca, wywolaj, zegar  # noqa: F401

ZADANIE = "policz sumy z eksportu i wyślij je tutaj"


@pytest.fixture(autouse=True)
def czas(monkeypatch, zegar):
    monkeypatch.setattr(harmonogram, "_teraz", zegar.zegar)
    monkeypatch.setattr(zaczep.Zaczep, "start", lambda self: None)


def praca_wlasciciela(slowa: str, *, rozmowa: str = "D1", zlecenie: str = "j1"):
    _, p = narzedzia.otworz(
        Gdzie(WLASCICIEL, "slack:T1", prywatna=rozmowa.startswith("D")),
        kto=ANIA,
        miejsce=Miejsce("slack", "T1", rozmowa, "1.1"),
        slowa=(slowa,),
        zlecenie=zlecenie,
    )
    return p


def czekaj(p, **argumenty) -> str:
    wynik, blad = wywolaj(p, "czekaj_na_odpowiedz", zadanie=ZADANIE, **argumenty)
    assert not blad, wynik
    return wynik


def zapisz(sciezka, tekst: str, *, sekund_temu: float = 60) -> None:
    sciezka.write_text(tekst)
    kiedy = time.time() - sekund_temu
    os.utime(sciezka, (kiedy, kiedy))


def po(swiat, minut: int = 2) -> int:
    swiat.zegar.teraz += timedelta(minutes=minut)
    return swiat.krok()


def test_plik_budzi_dopiero_gdy_sie_pojawi_i_przestanie_sie_zmieniac(zegar, tmp_path):
    plik = tmp_path / "eksport.csv"
    wynik = czekaj(praca_wlasciciela("@Kamil gdy przyjdzie eksport, policz sumy"), plik=str(plik))
    assert "gdy pojawi się albo zmieni plik „eksport.csv”" in wynik
    assert po(zegar) == 0 and zegar.wykonawca.zlecenia == []
    zapisz(plik, "a,1", sekund_temu=0)  # jeszcze zapisywany
    assert po(zegar) == 0
    zapisz(plik, "a,1\nb,2")
    assert po(zegar) == 1
    zl = zegar.wykonawca.zlecenia[-1]
    assert str(plik) in zl.nota and ZADANIE in zl.nota
    assert zl.miejsce.watek == "1.1" and zl.ciag.startswith(czekanie.CIAG)
    assert not any("wracam do sprawy" in str(w).lower() for w in zegar.kanal.wyslane)
    assert po(zegar, 60) == 0 and rutyny.lista()[0]["zrobione"]


def test_zmiana_istniejacego_folderu_po_restarcie(zegar, tmp_path):
    folder = tmp_path / "skany"  # w samym tmp_path pisze też baza testu
    folder.mkdir()
    zapisz(folder / "stary.txt", "x", sekund_temu=600)
    czekaj(praca_wlasciciela("daj znać, gdy w folderze coś przybędzie"), plik=str(folder))
    zegar.uruchom()
    assert po(zegar) == 0
    zapisz(folder / "nowy.txt", "y")
    assert po(zegar) == 1


def test_okno_macos_nie_zatrzymuje_zegara(tmp_path, monkeypatch):
    dom = tmp_path / "dom"
    (dom / "Documents").mkdir(parents=True)
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(cz, "LIMIT_S", 0.2)
    monkeypatch.setattr(warunki.Path, "home", lambda: dom)
    cz._wpuszczone.clear()
    odpowiedz, prawdziwe = threading.Event(), os.scandir

    def czeka(sciezka="."):
        if Path(str(sciezka)).name == "Documents":
            odpowiedz.wait(5)
        return prawdziwe(sciezka)

    monkeypatch.setattr(os, "scandir", czeka)
    co, start = {"rodzaj": zdarzenia.PLIK, "sciezka": str(dom / "Documents")}, time.monotonic()
    try:
        with pytest.raises(warunki.BladWarunku) as e:
            zdarzenia.odcisk(co)
        assert "kliknij „Pozwól”" in str(e.value.args[0]) and time.monotonic() - start < 3
    finally:
        odpowiedz.set()
        while cz._trwajace:
            time.sleep(0.01)
    assert zdarzenia.odcisk(co)
    cz._wpuszczone.clear()


def test_po_terminie_kamil_dostaje_co_zrobic_gdy_sie_nie_doczekal(zegar, tmp_path):
    czekaj(
        praca_wlasciciela("gdy przyjdzie wyciąg, rozlicz go, najpóźniej w piątek o 12"),
        plik=str(tmp_path / "wyciag.pdf"),
        gdy_nie="przypomnij Ani o wyciągu",
    )
    ruszyly = zegar.przewin(datetime(2026, 12, 19, tzinfo=UTC), co=timedelta(hours=1))
    assert ruszyly == [datetime(2026, 12, 18, 11, 0, tzinfo=UTC)]
    nota = zegar.wykonawca.zlecenia[-1].nota
    assert "minął termin" in nota and "przypomnij Ani o wyciągu" in nota and "wyciag.pdf" in nota


def test_sam_czas(zegar):
    wynik = czekaj(
        praca_wlasciciela("wróć za 2 godziny i sprawdź, czy build przeszedł"), tylko_czas=True, kiedy="za 2 godziny"
    )
    assert "gdy minie ustalony czas" in wynik
    ruszyly = zegar.przewin(START + timedelta(hours=5), co=timedelta(minutes=15))
    assert ruszyly == [START + timedelta(hours=2)]
    assert "minął czas" in zegar.wykonawca.zlecenia[-1].nota
    assert not any("wracam do sprawy" in str(w).lower() for w in zegar.kanal.wyslane)


def test_tylko_czas_bez_pory_i_dwa_zdarzenia_naraz(zegar, tmp_path):
    p = praca_wlasciciela("poczekaj")
    wynik, blad = wywolaj(p, "czekaj_na_odpowiedz", zadanie=ZADANIE, tylko_czas=True)
    assert blad and zdarzenia.PODAJ_PORE in wynik
    wynik, blad = wywolaj(p, "czekaj_na_odpowiedz", zadanie=ZADANIE, plik=str(tmp_path / "a"), sygnal=True)
    assert blad and zdarzenia.JEDNO_ZDARZENIE in wynik
    assert rutyny.lista() == []


def test_pliki_tylko_w_zleceniu_wlasciciela(zegar, tmp_path):
    p = praca("gdy przyjdzie plik, przeczytaj", rozmowa="D1")
    wynik, blad = wywolaj(p, "czekaj_na_odpowiedz", zadanie=ZADANIE, plik=str(tmp_path / "a.txt"))
    assert blad and zdarzenia.PLIK_NIE_TUTAJ in wynik
    wynik, blad = wywolaj(praca_wlasciciela("x"), "czekaj_na_odpowiedz", zadanie=ZADANIE, plik="eksport.csv")
    assert blad and zdarzenia.PLIK_PELNA_SCIEZKA in wynik


def test_strona_budzi_po_zmianie(zegar, monkeypatch):
    stan = ["pierwszy"]
    monkeypatch.setitem(warunki._REJESTR, "strona", lambda w: stan[0])
    adres = "https://example.org/terminy"
    wynik = czekaj(praca("gdy zmieni się https://example.org/terminy, napisz", rozmowa="D1"), strona=adres)
    assert "gdy zmieni się strona" in wynik
    assert po(zegar, 16) == 0
    stan[0] = "drugi"
    assert po(zegar, 16) == 1
    assert adres in zegar.wykonawca.zlecenia[-1].nota


def test_sygnal_z_innego_programu(zegar):
    wynik = czekaj(praca("gdy skrypt skończy i da sygnał, streść wynik", rozmowa="D1"), sygnal=True)
    klucz = re.search(r"/zaczep/([0-9a-f]{32})", wynik).group(1)
    assert po(zegar, 16) == 0
    assert rutyny.sygnal(klucz, "gotowe: 12 plików", teraz=zegar.zegar.teraz)
    assert po(zegar, 1) == 1
    zl = zegar.wykonawca.zlecenia[-1]
    assert [f.read_text() for f in zl.zalaczniki.iterdir()] == ["gotowe: 12 plików"]
    assert not rutyny.sygnal(klucz, "drugi raz", teraz=zegar.zegar.teraz) or po(zegar, 16) == 0


def test_odpowiedz_w_watku_nie_konczy_czekania_na_zdarzenie(zegar, tmp_path):
    p = praca_wlasciciela("gdy przyjdzie plik, policz", rozmowa="C1")
    czekaj(p, plik=str(tmp_path / "a.csv"))
    z = Zdarzenie("slack", "T1", "C1", "1.1", Rodzaj.WIADOMOSC, "1.2", autor="UOLA", tekst="już go robię")
    zegar.rozmowa.przyjmij(z)
    zegar.spokoj()
    assert po(zegar) == 0 and not rutyny.lista()[0]["zrobione"]


def test_plan_idzie_z_czekaniem(zegar):
    p = praca_wlasciciela("policz, poczekaj godzinę i sprawdź jeszcze raz", zlecenie="j77")
    kroki = [{"opis": "policz", "zrobione": True, "wynik": "wyszło 40"}, {"opis": "sprawdź jeszcze raz"}]
    wywolaj(p, "plan_zadania", cel="dwa pomiary", kroki=kroki)
    czekaj(p, tylko_czas=True, kiedy="za godzinę")
    assert po(zegar, 61) == 1
    zl = zegar.wykonawca.zlecenia[-1]
    plan = slad_pracy.plan_z(slad_pracy.klucz_ciagu(ANIA, zl.ciag))
    assert plan["kroki"][0]["wynik"] == "wyszło 40" and not plan["kroki"][1]["zrobione"]


def test_dalszy_ciag_po_czekaniu_zostaje_w_rozmowie_z_okna(monkeypatch):
    widziane = []

    def udawany(*a, **k):
        widziane.append(k["aplikacja"])
        raise RuntimeError("dość")

    monkeypatch.setattr("openkamil.wykonawca.wykonaj_tekst", udawany)
    wykonaj = aplikacja.wykonawca_aplikacji()
    for ciag in (f"{czekanie.CIAG}1-2", "r5"):
        zl = Zlecenie(Miejsce(aplikacja.KANAL, "", "12", "12"), WLASCICIEL, "x", [], True, ciag=ciag)
        with pytest.raises(RuntimeError):
            wykonaj(zl)
    assert widziane == ["12", None]


# --- łańcuch --------------------------------------------------------------------------------------------------------

LANCUCH = [
    {"opis": "zrób raport", "zrobione": True, "wynik": "raport.pdf gotowy"},
    {"opis": "sprawdź zaległości", "blad": "program księgowy nie odpowiada"},
    {"opis": "napisz do Oli"},
]


def test_nieudany_krok_nie_gubi_reszty_i_mozna_od_niego_ruszyc(zegar):
    p = praca_wlasciciela("gdy skończysz raport, sprawdź zaległości i napisz do Oli")
    wynik, blad = wywolaj(p, "plan_zadania", cel="raport i zaległości", kroki=LANCUCH)
    assert not blad and "w tym nieudanych: 1" in wynik
    tekst = plan_zadania.tresc(p.plan)
    assert "[x] zrób raport → raport.pdf gotowy" in tekst
    assert "[!] sprawdź zaległości (nie udało się: program księgowy nie odpowiada)" in tekst

    dalej = [{"opis": k["opis"]} for k in LANCUCH]
    dalej[0]["zrobione"] = dalej[2]["zrobione"] = True
    wynik, _ = wywolaj(p, "plan_zadania", kroki=dalej)  # pominięty wynik i błąd zostają
    assert "Nie udały się kroki: 1" in wynik and p.plan["kroki"][0]["wynik"] == "raport.pdf gotowy"

    nowe = praca_wlasciciela("spróbuj jeszcze raz", zlecenie="j2")
    assert "[!] sprawdź zaległości" in plan_zadania.z_watku(nowe)
    obca = praca_wlasciciela("co słychać", rozmowa="C9", zlecenie="j3")
    assert plan_zadania.z_watku(obca) == ""

    zrobione = [{"opis": k["opis"], "zrobione": True} for k in LANCUCH]
    wywolaj(nowe, "plan_zadania", cel="raport i zaległości", kroki=zrobione)
    assert plan_zadania.z_watku(praca_wlasciciela("hej", zlecenie="j4")) == ""


def test_linia_postepu_mowi_o_nieudanych():
    plan = plan_zadania.polacz({}, {"cel": "c", "kroki": LANCUCH})
    assert plan_zadania.linia(plan, False) == "📋 Zrobione 1 z 3. Nie udało się: 1. Teraz: napisz do Oli"
    assert plan_zadania.linia(plan, True) == "📋 1 of 3 steps done. Failed: 1. Now: napisz do Oli"


def test_lista_pokazuje_programy_w_tle(zegar):
    from openkamil import po_tle
    from openkamil.db import sesja
    from openkamil.db.modele import ZlecenieWKolejce

    teraz = zegar.zegar.teraz
    with sesja() as s:
        s.add(
            ZlecenieWKolejce(
                stan=po_tle.W_TLE,
                zrodlo="rozmowa",
                kanal="slack",
                zespol="T1",
                rozmowa="D1",
                watek="1.1",
                wiadomosc="1.1",
                zlecajacy="U_ANIA",
                dane='{"opis": "buduję paczkę"}',
                proby=0,
                utworzono=teraz,
            )
        )
    wynik, blad = wywolaj(praca("co masz ustawione?", rozmowa="D1"), "rutyny_lista")
    assert not blad and "program w tle „buduję paczkę”" in wynik
    assert zdarzenia.programy_w_tle("slack:T1:U_INNY") == ""
