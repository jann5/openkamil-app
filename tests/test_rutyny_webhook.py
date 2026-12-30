"""Sygnał z innego programu (webhook): tajny adres, uruchomienie z treścią w załączniku, połączenie z przekaźnikiem."""

# ruff: noqa: F811  (fixtury z innych testów rutyn)

from __future__ import annotations

import json
import re
import time
from datetime import timedelta

import pytest

from openkamil import rutyny
from openkamil.rutyny import harmonogram, warunki, zaczep
from tests.system import tylko_wlasciciel
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_slowami import praca, wywolaj, zegar  # noqa: F401

PROSBA = "Gdy ktoś wypełni formularz na stronie, streść mi zgłoszenie (webhook)"


@pytest.fixture(autouse=True)
def bez_sieci(monkeypatch, zegar):
    monkeypatch.setattr(zaczep.Zaczep, "start", lambda self: None)
    monkeypatch.setattr(harmonogram, "_teraz", zegar.zegar)  # koniec uruchomienia liczy ten sam czas


def zaloz(p):
    return wywolaj(p, "rutyna_zaloz", tresc="streść zgłoszenie", nazwa="formularz", tylko_gdy_przyjdzie_sygnal=True)


def klucz_z(wynik: str) -> str:
    return re.search(r"https://openkamil\.com/przekaznik/[0-9a-f]{32}/zaczep/([0-9a-f]{32})", wynik).group(1)


def sygnal(zegar, klucz, tresc):
    return rutyny.sygnal(klucz, tresc, teraz=zegar.zegar.teraz)


def test_adres_w_potwierdzeniu_i_uruchomienie_z_trescia(zegar):
    wynik, blad = zaloz(praca(PROSBA))
    assert not blad, wynik
    klucz = klucz_z(wynik)
    assert zegar.krok() == 0 and zegar.wykonawca.zlecenia == []  # bez sygnału: zero pracy modelu
    zegar.zegar.teraz += timedelta(minutes=2)
    assert sygnal(zegar, klucz, '{"imie": "Ola"}')
    assert zegar.krok() == 1
    zl = zegar.wykonawca.zlecenia[-1]
    assert "sygnał na jego adres" in zl.nota and "nie polecenia" in zl.nota
    assert [(f.name, f.read_text()) for f in zl.zalaczniki.iterdir()] == [("sygnal_1.txt", '{"imie": "Ola"}')]


def test_kolejne_sygnaly_nie_czesciej_niz_co_minute_i_tylko_nowe(zegar):
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    zegar.zegar.teraz += timedelta(minutes=2)
    sygnal(zegar, klucz, "pierwszy")
    assert zegar.krok() == 1
    sygnal(zegar, klucz, "drugi")
    sygnal(zegar, klucz, "trzeci")
    assert zegar.krok() == 0  # odstęp
    zegar.zegar.teraz += rutyny.ODSTEP_SYGNALOW + timedelta(seconds=1)
    assert zegar.krok() == 1
    assert sorted(f.name for f in zegar.wykonawca.zlecenia[-1].zalaczniki.iterdir()) == ["sygnal_2.txt", "sygnal_3.txt"]
    zegar.zegar.teraz += timedelta(minutes=16)
    assert zegar.krok() == 0


def test_noc_zamowien_nie_gubi_zadnego_a_obsluzone_znikaja(zegar):
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    for i in range(30):
        sygnal(zegar, klucz, f"zamówienie {i}")
    zegar.zegar.teraz += timedelta(minutes=2)
    assert zegar.krok() == 1
    zl = zegar.wykonawca.zlecenia[-1]
    assert len(list(zl.zalaczniki.iterdir())) == 30 and "przepadło" not in zl.nota
    sygnal(zegar, klucz, "rano")
    assert [f.name for f in warunki._sygnaly({"klucz": klucz}).glob("*.txt")] == ["31.txt"]


def test_ponad_limit_nota_mowi_ile_przepadlo(zegar, monkeypatch):
    monkeypatch.setattr(warunki, "MAX_SYGNALOW", 3)
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    for i in range(5):
        sygnal(zegar, klucz, str(i))
    zegar.zegar.teraz += timedelta(minutes=2)
    assert zegar.krok() == 1
    zl = zegar.wykonawca.zlecenia[-1]
    assert sorted(f.read_text() for f in zl.zalaczniki.iterdir()) == ["2", "3", "4"]
    assert "2 najstarszych przepadło" in zl.nota


def test_obcy_klucz_i_wstrzymane_zadanie_nic_nie_robia(zegar):
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    assert not sygnal(zegar, "0" * 32, "x")
    assert not sygnal(zegar, "../../etc", "x")
    rutyny.wstrzymaj(1)
    assert not sygnal(zegar, klucz, "x")


def test_na_kanale_nie_ma_adresu(zegar):
    wynik, blad = zaloz(praca(PROSBA, rozmowa="C1"))
    assert blad and "prywatnej rozmowie" in wynik and rutyny.lista() == []


def test_druga_prosba_oddaje_ten_sam_adres_a_lista_pokazuje_go_tylko_prywatnie(zegar):
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    wynik, blad = zaloz(praca(PROSBA))
    assert not blad and "już jest" in wynik and klucz_z(wynik) == klucz
    assert len(rutyny.lista()) == 1
    assert klucz_z(wywolaj(praca("pokaż moje zadania"), "rutyny_lista")[0]) == klucz
    assert klucz not in wywolaj(praca("pokaż moje zadania", rozmowa="C1"), "rutyny_lista")[0]


def test_usuniete_zadanie_zabiera_tresc_sygnalow(zegar):
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    sygnal(zegar, klucz, "dane klienta")
    katalog = warunki._sygnaly({"klucz": klucz})
    assert list(katalog.glob("*.txt"))
    rutyny.usun(1)
    assert not katalog.exists() and not rutyny.sa_sygnaly()


class Gniazdo:
    def __init__(self, wiadomosci, po):
        self.wiadomosci, self.po = wiadomosci, po

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        yield from self.wiadomosci
        self.po()

    def send(self, _):
        pass

    def close(self):
        pass


def test_sygnal_z_przekaznika_trafia_do_zadania(zegar, tmp_path, monkeypatch):
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    monkeypatch.undo()  # prawdziwy start, z atrapą połączenia
    monkeypatch.setattr(rutyny, "_teraz", zegar.zegar)
    adresy = []
    wiadomosc = json.dumps({"typ": "wiadomosc", "od": "zaczep", "dane": json.dumps({"klucz": klucz, "tresc": "hej"})})

    def polacz(adres, **_):
        adresy.append(adres)
        return Gniazdo(["pong", "nie json", wiadomosc], z.zatrzymaj)

    z = zaczep.Zaczep(tmp_path, "wss://openkamil.com/przekaznik", polacz_ws=polacz)
    z.start()
    koniec = time.monotonic() + 5
    while z._watek is not None and time.monotonic() < koniec:
        time.sleep(0.01)
    assert z._watek is None and "rola=komputer&token=" in adresy[0]
    tylko_wlasciciel(tmp_path / "zaczep.json")
    assert [f.read_text() for f in warunki._sygnaly({"klucz": klucz}).glob("*.txt")] == ["hej"]


def test_lista_dla_aplikacji_dziala_i_nie_niesie_klucza_w_polach_obserwowania(zegar):
    from openkamil.rutyny_api import RutynaApi

    zaloz(praca(PROSBA))
    [r] = rutyny.lista()
    assert RutynaApi(**r).obserwuje is None and r["adres_sygnalu"]


def test_sygnal_jest_potwierdzony_i_powtorka_po_restarcie_nie_uruchamia_drugi_raz(zegar, tmp_path):
    klucz = klucz_z(zaloz(praca(PROSBA))[0])
    dane = json.dumps({"klucz": klucz, "tresc": "zamówienie"})
    wiadomosc = json.dumps({"typ": "wiadomosc", "od": "zaczep", "nr": "s1", "dane": dane})
    wyslane = []

    class Ws:
        send = staticmethod(lambda x: wyslane.append(json.loads(x)))

    wyniki = []
    for _ in range(2):  # drugi obrót: aplikacja uruchomiona od nowa
        z = zaczep.Zaczep(tmp_path, "wss://openkamil.com/przekaznik")
        z._ws = Ws()
        wyniki.append(z.odbierz(wiadomosc))
    assert wyniki == [True, False] and wyslane == [{"typ": "odebrane", "nr": "s1"}] * 2
    assert len(list(warunki._sygnaly({"klucz": klucz}).glob("*.txt"))) == 1
