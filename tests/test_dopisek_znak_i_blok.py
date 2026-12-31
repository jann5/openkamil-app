"""Nowa wiadomość w trakcie pracy: blok „Kamil pracuje” schodzi pod nią, znak znika z końcem zlecenia, a długie
czekanie w narzędziu kończy się od razu, żeby model ją przeczytał."""

import threading
import time
from types import SimpleNamespace

import pytest

from openkamil import narzedzia_filmu, uwaga
from openkamil.przegladarka import narzedzia_przegladarki
from openkamil.rozmowa import Miejsce, Rozmowa
from openkamil.rozmowa.postep import Postep, Stan
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany
from tests.test_zlecenia_sterowanie import kolejka, w_watku  # noqa: F401

M = Miejsce("slack", "T1", "D1", "1.0")


class KanalPostepu:
    nazwa = "slack"

    def __init__(self):
        self.pokazane: list[tuple[Stan, tuple[str, ...], str | None]] = []
        self.usuniete: list[str] = []
        self.nie_wyjdzie = False

    def pokaz_postep(self, miejsce, w, nr):
        if self.nie_wyjdzie:
            raise RuntimeError("Slack nie odpowiada")
        self.pokazane.append((w.stan, w.linie, nr))
        return nr or f"500.{len(self.pokazane)}"


class ZUsuwaniem(KanalPostepu):
    def usun_postep(self, miejsce, nr):
        self.usuniete.append(nr)


def blok(kanal, zapisane):
    p = Postep(kanal, M, lambda nr, t: zapisane.append((nr, t)), tik_s=None, przenies_po_s=0)
    p.start()
    p.dodaj("Czytam faktury.")
    return p


def test_blok_pracy_przechodzi_pod_nowa_wiadomosc():
    kanal, zapisane = ZUsuwaniem(), []
    p = blok(kanal, zapisane)
    stary = p.nr
    p.przenies()
    assert p.nr != stary and kanal.usuniete == [stary]
    assert kanal.pokazane[-1] == (Stan.PRACUJE, ("Czytam faktury.",), None)  # nowa wiadomość, te same kroki
    assert zapisane[-1] == (stary, None)


def test_bez_usuwania_stary_blok_przestaje_mowic_ze_pracuje():
    kanal = KanalPostepu()
    p = blok(kanal, [])
    stary = p.nr
    p.przenies()
    assert p.nr != stary
    assert kanal.pokazane[-1] == (Stan.KROK, ("Czytam faktury.",), stary)


def test_gdy_nowy_blok_nie_wychodzi_zostaje_stary():
    kanal = ZUsuwaniem()
    p = blok(kanal, [])
    stary = p.nr
    kanal.nie_wyjdzie = True
    p.przenies()
    assert p.nr == stary and kanal.usuniete == []


def test_skonczonej_pracy_nie_przenosimy():
    kanal = ZUsuwaniem()
    p = blok(kanal, [])
    p.zakoncz(Stan.ODPOWIEDZ)
    ile = len(kanal.pokazane)
    p.przenies()
    assert len(kanal.pokazane) == ile and kanal.usuniete == []


def test_stop_zlecenia_w_kolejce_zdejmuje_znak_z_dopisku(kolejka):  # noqa: F811
    k = kolejka(naraz=1)
    puszczaj = threading.Event()

    def wykonawca(z) -> str:
        puszczaj.wait(5)
        return "Gotowe."

    kanal = Kanal()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("2.1", "U_ANIA", "pierwsze"))
    czekaj_az(lambda: "pracuje" in stany().values())
    r.przyjmij(dm("2.2", "U_BARTEK", "drugie", rozmowa="D2"))
    r.przyjmij(w_watku("2.2", "2.3", "U_BARTEK", "tylko z listopada", rozmowa="D2"))
    assert kanal.znak("2.3") == [True]
    r.przyjmij(w_watku("2.2", "2.4", "U_BARTEK", "stop", rozmowa="D2"))
    czekaj_az(lambda: kanal.znak("2.3") == [True, False])
    puszczaj.set()
    czekaj_az(lambda: "pracuje" not in stany().values())


@pytest.mark.parametrize("dopisala", [True, False])
def test_czekanie_na_czlowieka_w_przegladarce_konczy_sie_na_nowa_wiadomosc(dopisala):
    okno = SimpleNamespace(stan_przejecia=lambda _: uwaga.CZEKA)
    praca = SimpleNamespace(bramka=SimpleNamespace(obudz=lambda: dopisala))
    start = time.monotonic()
    assert narzedzia_przegladarki._czekaj(praca, okno, "x", 2) == uwaga.CZEKA  # noqa: SLF001
    assert (time.monotonic() - start < 0.5) is dopisala


def test_czekanie_na_film_konczy_sie_na_nowa_wiadomosc():
    w = SimpleNamespace(
        koniec=threading.Event(), postep=SimpleNamespace(czesc=0.0, co="składam obraz"), start=time.monotonic()
    )
    praca = SimpleNamespace(bramka=SimpleNamespace(obudz=lambda: True))
    start = time.monotonic()
    wynik = narzedzia_filmu._poczekaj(praca, w, "demo", "film_zrob")  # noqa: SLF001
    assert time.monotonic() - start < 3
    assert "jeszcze powstaje" in wynik and "film_zrob" in wynik
