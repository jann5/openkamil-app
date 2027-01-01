"""Druga wiadomość w chwili, gdy pierwsze zlecenie się kończy: człowiek dostaje dwie odpowiedzi i nic więcej.

Skończona praca nie przyjmuje już dopisków („uwzględnię to” po wysłanym wyniku było nieprawdą) i nie liczy się jako
zajęte miejsce („jest w kolejce jako nr 1” o zleceniu, które rusza za ułamek sekundy, też)."""

import threading
import time
from contextlib import contextmanager

import pytest

from openkamil import kolejka as kol
from openkamil.rozmowa import Rozmowa
from openkamil.sterowanie import Sterowanie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany
from tests.test_poprawka_do_pracy import bez_starych_kart, ocenia  # noqa: F401
from tests.test_zlecenia_sterowanie import kolejka, w_watku  # noqa: F401

DWIE = ["Zrobione: zrób cennik.", "Zrobione: large 85."]


def druga(jak: str):
    return w_watku("1.1", "1.2", "U_ANIA", "large 85") if jak == "watek" else dm("1.2", "U_ANIA", "large 85")


def wszystko_gotowe() -> bool:
    teraz = stany()  # jeden odczyt: między dwoma wstrzymane zlecenie potrafi zniknąć, zanim powstanie następne
    return len(teraz) == 2 and set(teraz.values()) == {"gotowe"}


@pytest.mark.parametrize("chwila", ["wysylanie", "po_zamknieciu"])
@pytest.mark.parametrize("jak", ["watek", "poprawka", "osobna"])
def test_wiadomosc_w_chwili_konczenia_daje_tylko_dwie_odpowiedzi(kolejka, monkeypatch, chwila, jak):  # noqa: F811
    ocenia(monkeypatch, "0" if jak == "osobna" else "1")
    k = kolejka(naraz=1)
    kanal = Kanal()
    r = Rozmowa(kanal, lambda z: f"Zrobione: {z.tekst}.")
    k.zarejestruj(r)
    poszlo = threading.Event()

    def wtracam():
        if not poszlo.is_set():
            poszlo.set()
            r.przyjmij(druga(jak))

    if chwila == "wysylanie":
        odpisz = kanal.odpisz

        def w_trakcie(m, tekst, wzmianka, przycisk=None):
            nr = odpisz(m, tekst, wzmianka, przycisk)
            if tekst == DWIE[0]:
                wtracam()
            return nr

        kanal.odpisz = w_trakcie
    else:
        zamknij = Sterowanie.zamknij

        def po(self):
            reszta = zamknij(self)
            wtracam()
            return reszta

        monkeypatch.setattr(Sterowanie, "zamknij", po)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób cennik"))
    czekaj_az(wszystko_gotowe)
    assert [tekst for _, tekst in kanal.wyslane] == DWIE


def test_praca_konczaca_sie_w_trakcie_liczenia_kolejki_nie_daje_zapowiedzi(kolejka, monkeypatch):  # noqa: F811
    """To samo, co wyżej, bez liczenia na szczęście: pierwsza praca kończy się dokładnie między odczytem kolejki
    z bazy a sprawdzeniem, czy właśnie się kończy. Wcześniej druga prośba dostawała wtedy „jest w kolejce”."""
    k = kolejka(naraz=1)
    kanal = Kanal()
    r = Rozmowa(kanal, lambda z: f"Zrobione: {z.tekst}.")
    k.zarejestruj(r)
    zamknieta, dalej = threading.Event(), threading.Event()
    zamknij = Sterowanie.zamknij

    def stoi_po_zamknieciu(self):
        reszta = zamknij(self)
        zamknieta.set()
        dalej.wait(10)
        return reszta

    monkeypatch.setattr(Sterowanie, "zamknij", stoi_po_zamknieciu)
    liczy = threading.local()
    zapowiedz, sesja = k._zapowiedz_kolejke, kol.sesja

    def zapowiedz_z_podgladem(*a):
        liczy.teraz = True
        try:
            zapowiedz(*a)
        finally:
            liczy.teraz = False

    @contextmanager
    def sesja_z_podgladem():
        with sesja() as s:
            yield s
        if getattr(liczy, "teraz", False) and zamknieta.is_set() and not dalej.is_set():
            dalej.set()  # odczyt już jest: niech pierwsza praca kończy teraz
            koniec = time.monotonic() + 1
            while k._sterowania and time.monotonic() < koniec:
                time.sleep(0.01)

    monkeypatch.setattr(k, "_zapowiedz_kolejke", zapowiedz_z_podgladem)
    monkeypatch.setattr(kol, "sesja", sesja_z_podgladem)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób cennik"))
    assert zamknieta.wait(10)
    r.przyjmij(druga("watek"))
    assert dalej.is_set()  # podgląd trafił w odczyt kolejki
    czekaj_az(wszystko_gotowe)
    assert [tekst for _, tekst in kanal.wyslane] == DWIE


def test_dopisek_ktorego_praca_nie_wziela_nie_staje_w_kolejce_za_nia_sama(kolejka):  # noqa: F811
    """Dopisek przyjęty w trakcie, a praca go nie uwzględniła: jedno wyjaśnienie, bez „jest w kolejce”."""
    k = kolejka(naraz=1)
    kanal = Kanal()
    ruszyla, dalej = threading.Event(), threading.Event()

    def praca(z):
        ruszyla.set()
        assert dalej.wait(10)
        return f"Zrobione: {z.tekst}."

    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób cennik"))
    assert ruszyla.wait(10)
    r.przyjmij(druga("watek"))
    dalej.set()
    czekaj_az(wszystko_gotowe)
    teksty = [tekst for _, tekst in kanal.wyslane]
    assert [t for t in teksty if t.startswith("Zrobione")] == DWIE
    assert not any("kolejce" in t for t in teksty)


def test_gdy_praca_jeszcze_trwa_wiadomosc_o_kolejce_zostaje(kolejka, monkeypatch):  # noqa: F811
    ocenia(monkeypatch, "0")
    k = kolejka(naraz=1)
    kanal = Kanal()
    ruszyla, dalej = threading.Event(), threading.Event()

    def praca(z):
        ruszyla.set()
        assert dalej.wait(10)
        return f"Zrobione: {z.tekst}."

    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób cennik"))
    assert ruszyla.wait(10)
    r.przyjmij(druga("osobna"))
    czekaj_az(lambda: any("w kolejce jako nr 1" in t for t in kanal.teksty("1.2")))
    dalej.set()
    czekaj_az(wszystko_gotowe)
