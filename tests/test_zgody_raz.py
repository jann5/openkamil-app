"""Każda zgoda systemu, Mac i Windows, w każdej sytuacji: prośba pada raz, a zadanie wraca samo.

Lista zgód jest brana z kodu, więc nowa zgoda wchodzi do tych testów bez dopisywania.
"""

import dataclasses
import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from openkamil import dostepy, narzedzia
from openkamil.ekran import dostepy_mac, dostepy_windows
from openkamil.ekran import zgody_mac as zm
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import spoznienie

_brakujace = dostepy._brakujace  # testy domyślnie jej nie wołają (conftest)
MAC, WINDOWS = "mac", "windows"
MACA = [(MAC, z) for z, d in dostepy_mac.wszystkie().items() if d.na_stale]
WINDOWSA = [(WINDOWS, z) for z, d in dostepy_windows.wszystkie().items() if d.na_stale]
KAZDA = pytest.mark.parametrize(("system", "zgoda"), MACA + WINDOWSA, indirect=["system"])
PROGRAM = "com.apple.Notes"
DOBA = 86400


class Komputer:
    """System na niby: co jest włączone, na co człowiek powiedział „nie” i co Kamil przez cały ten czas zrobił."""

    def __init__(self, system: str, monkeypatch):
        self.jest: set[str] = set()
        self.odmowione: set[str] = set()
        self.wiadomosci: list[str] = []
        self.okna: list[tuple[tuple[str, ...], bool]] = []
        self.odlozone: list[tuple[str, ...]] = []
        self.mp = monkeypatch
        self.modul = dostepy_mac if system == MAC else dostepy_windows
        zgody = self.modul.wszystkie

        def otworz(ids, naprawa, _ktos):
            self.okna.append((ids, naprawa))
            return dostepy.OKNO

        monkeypatch.setattr(self.modul, "wszystkie", lambda: self._z_oknem(zgody(), otworz))
        monkeypatch.setattr(dostepy, "_system", lambda: self.modul)
        monkeypatch.setattr(dostepy, "_brakujace", _brakujace)
        monkeypatch.setattr(dostepy, "_odmowy", {})
        monkeypatch.setattr(dostepy, "_kolejka", self._kolejka)
        monkeypatch.setattr(dostepy.time, "sleep", lambda _s: None)
        monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
        monkeypatch.setattr(zm, "stan", lambda z: z in self.jest)
        monkeypatch.setattr(zm, "odmowiono", lambda z: z in self.odmowione)
        monkeypatch.setattr(zm, "stan_programu", lambda _b: zm.AUTOMATYZACJA in self.jest)
        monkeypatch.setattr(zm, "program_odmowiony", lambda _b: zm.AUTOMATYZACJA in self.odmowione)
        monkeypatch.setattr(dostepy_mac, "_programy", {PROGRAM: "Notatki"})
        monkeypatch.setattr(dostepy_windows, "_rejestr", lambda *_a: 1)  # ochrona folderów włączona
        monkeypatch.setattr(dostepy_windows, "_da_sie_zapisac", lambda: dostepy_windows.FOLDERY in self.jest)
        monkeypatch.setattr(dostepy_windows, "_proby", [])
        monkeypatch.setattr(dostepy_windows, "_ODSTEPY_S", (0,))

    @staticmethod
    def _z_oknem(zgody, otworz):
        return {k: dataclasses.replace(d, otworz=otworz) for k, d in zgody.items()}

    def _kolejka(self, funkcja, _praca, rodzaje):
        if funkcja == "czeka_na_zgode":
            self.odlozone.append(tuple(rodzaje))
        return True

    def potrzebuje(self, zgoda: str, **kw) -> str:
        """Nowe zlecenie, w którym system odmówił i Kamil woła narzędzie o zgodę."""
        d = dostepy.systemowe()[zgoda]
        if zgoda not in self.jest:
            dostepy.zapisz_odmowe(d)
        p = narzedzia.Praca(
            Gdzie("wlasciciel"), kto="slack:T:wlasciciel", start=datetime.now(UTC), postep=self.wiadomosci.append
        )
        return dostepy.popros(p, d, sekundy=0, **kw)

    def wlacza(self, zgoda: str) -> None:
        self.jest.add(zgoda)

    def minelo(self, sekundy: float) -> None:
        plik = dostepy._plik()
        if plik.exists():
            d = json.loads(plik.read_text(encoding="utf-8"))
            dostepy._zapisz({k: {c: t - sekundy for c, t in v.items()} for k, v in d.items()})

    def restart(self) -> None:
        dostepy._odmowy.clear()
        dostepy_windows._proby.clear()
        self.mp.setattr(dostepy, "_START", dostepy.time.time())

    def aktualizacja(self, *zabrane: str) -> None:
        self.jest -= set(zabrane)
        dostepy._zapisz(
            {"zgody": dict.fromkeys(zabrane, dostepy.BYLA), "staly": True},
            dostepy._plik_aktualizacji(),
        )
        self.restart()

    def czeka(self, zgoda: str) -> str:
        return dostepy.czekanie(list(self.odlozone[-1] if self.odlozone else (zgoda,)))


@pytest.fixture
def system(request):
    return request.param


@pytest.fixture
def k(system, monkeypatch):
    return Komputer(system, monkeypatch)


def moze(wynik: str) -> bool:
    """Kamil idzie dalej. Windows nie mówi, kogo wpuszcza, więc tam pewność daje dopiero próba."""
    return "już jest" in wynik or "Spróbuj od razu tego" in wynik


def cisza(k: Komputer, zgoda: str) -> None:
    """Kolejne zlecenia przez dwa miesiące, restart i aktualizacja nie dają ani jednej wiadomości ani okna."""
    ile = len(k.wiadomosci), len(k.okna)
    for minie in (60, 3600, DOBA, 8 * DOBA, 60 * DOBA):
        k.minelo(minie)
        assert not moze(k.potrzebuje(zgoda))
    k.restart()
    k.potrzebuje(zgoda)
    k.aktualizacja()
    k.potrzebuje(zgoda)
    assert (len(k.wiadomosci), len(k.okna)) == ile


@KAZDA
def test_nigdy_niedana_prosba_pada_raz_a_zadanie_czeka(k, zgoda):
    wynik = k.potrzebuje(zgoda)
    assert len(k.wiadomosci) == len(k.okna) == 1
    assert "sam dokończę" in k.wiadomosci[0] and "Napisz do mnie" not in k.wiadomosci[0]
    assert dostepy.SAMO_WROCI in wynik
    assert len(k.wiadomosci[0]) <= 400
    cisza(k, zgoda)
    assert len(k.odlozone) == 8  # każde z tych zadań wróci, choć o zgodę nikt już nie pytał
    assert k.czeka(zgoda) == dostepy.CZEKAJ


@KAZDA
def test_dana_nie_pyta_i_nie_pisze(k, zgoda):
    k.wlacza(zgoda)
    for _ in range(3):
        assert moze(k.potrzebuje(zgoda))
        k.restart()
    assert k.wiadomosci == k.okna == k.odlozone == []


@KAZDA
def test_cofnieta_jedno_zdanie_bez_okna(k, zgoda):
    k.wlacza(zgoda)
    k.potrzebuje(zgoda)
    dostepy.dziala(zgoda)
    k.jest.clear()
    k.potrzebuje(zgoda)
    assert len(k.wiadomosci) == 1
    if zgoda not in k.modul.OSOBNE:  # przy tych inny folder albo program mógł jeszcze nigdy nie mieć zgody
        assert "Nie będę o nią więcej pytać" in k.wiadomosci[0] and k.okna == []
    cisza(k, zgoda)


@pytest.mark.parametrize(("system", "zgoda"), MACA, indirect=["system"])
def test_dana_po_aktualizacji_prawda_raz_i_powrot(k, zgoda):
    k.wlacza(zgoda)
    k.potrzebuje(zgoda)
    dostepy.dziala(zgoda)
    k.aktualizacja(zgoda)
    k.potrzebuje(zgoda)
    k.minelo(8 * DOBA)
    k.potrzebuje(zgoda)
    assert len(k.wiadomosci) == 1 and k.wiadomosci[0].startswith("Po tej aktualizacji") and k.okna == []
    assert k.czeka(zgoda) == dostepy.CZEKAJ
    k.wlacza(zgoda)
    assert k.czeka(zgoda) == dostepy.JEST
    assert moze(k.potrzebuje(zgoda)) and len(k.wiadomosci) == 1


@KAZDA
@pytest.mark.parametrize("minie", [600, 3600, 20 * DOBA])
def test_dana_pozniej_zadanie_wraca_bez_slowa(k, zgoda, minie):
    k.potrzebuje(zgoda)
    k.minelo(minie)
    assert k.czeka(zgoda) == dostepy.CZEKAJ
    k.wlacza(zgoda)
    assert k.czeka(zgoda) == dostepy.JEST
    assert moze(k.potrzebuje(zgoda))
    assert len(k.wiadomosci) == len(k.okna) == 1


@KAZDA
def test_dana_i_ponowne_uruchomienie(k, zgoda):
    """macOS po włączeniu ekranu i dysku sam uruchamia OpenKamil od nowa."""
    k.potrzebuje(zgoda)
    k.wlacza(zgoda)
    k.restart()
    assert k.czeka(zgoda) == dostepy.JEST
    assert moze(k.potrzebuje(zgoda))
    assert len(k.wiadomosci) == len(k.okna) == 1


@KAZDA
def test_wlaczona_a_odmawia_restart_potem_naprawa_po_razie(k, zgoda):
    k.potrzebuje(zgoda)
    k.potrzebuje(zgoda, wlaczona=True)
    k.potrzebuje(zgoda, wlaczona=True)
    k.potrzebuje(zgoda, wlaczona=True)
    assert len(k.wiadomosci) == 2 and "otwórz ponownie" in k.wiadomosci[1]
    k.restart()
    k.potrzebuje(zgoda, wlaczona=True)
    if len(k.wiadomosci) == 2:  # tę zgodę da się sprawdzić tylko próbą, więc najpierw próba
        k.potrzebuje(zgoda, wlaczona=True)
    assert len(k.wiadomosci) == 3 and k.okna[1:] == [((zgoda,), True)]
    for _ in range(3):
        k.potrzebuje(zgoda, wlaczona=True)
    cisza(k, zgoda)


@KAZDA
def test_odmowa_wlasciciela_konczy_czekanie_i_pytania(k, zgoda):
    k.potrzebuje(zgoda)
    assert dostepy.BEZ_PYTANIA in k.potrzebuje(zgoda, odmowa=True)
    assert len(k.wiadomosci) == 2 and "Nie będę o nią więcej pytać" in k.wiadomosci[1]
    assert k.czeka(zgoda) == dostepy.KONIEC
    cisza(k, zgoda)
    k.potrzebuje(zgoda, pokaz=True)  # zmienił zdanie i sam pyta, jak ją włączyć
    assert len(k.wiadomosci) == 3 and len(k.okna) == 2


@pytest.mark.parametrize(("system", "zgoda"), MACA, indirect=["system"])
def test_nie_zezwalaj_w_oknie_systemu_to_tez_odmowa(k, zgoda):
    k.potrzebuje(zgoda)
    k.odmowione.add(zgoda)
    assert k.czeka(zgoda) == dostepy.KONIEC
    k.potrzebuje(zgoda)
    assert len(k.wiadomosci) == 2 and "Nie będę o nią więcej pytać" in k.wiadomosci[1] and len(k.okna) == 1
    cisza(k, zgoda)


@pytest.mark.parametrize(("system", "zgoda"), MACA, indirect=["system"])
def test_jedna_prosba_zbiera_wszystko_czego_brakuje(k, zgoda):
    """Którakolwiek zgoda zabraknie pierwsza, następne nie mają już o co pytać."""
    razem = [z for z, d in dostepy.systemowe().items() if d.w_zestawie]
    k.potrzebuje(zgoda)
    if zgoda in razem:
        assert set(k.okna[0][0]) == set(razem) - {zm.PLIKI}  # pełny dostęp do dysku obejmuje foldery
        for inna in razem:
            k.potrzebuje(inna)
        assert len(k.wiadomosci) == len(k.okna) == 1
    k.potrzebuje(zm.AUTOMATYZACJA)
    assert len(k.wiadomosci) <= 2


@pytest.mark.parametrize("system", [MAC], indirect=True)
def test_do_zebranych_nie_wchodza_dane_odmowione_i_wylaczone(k):
    k.wlacza(zm.DOSTEPNOSC)
    k.odmowione.add(zm.KONTAKTY)
    dostepy.dziala(zm.KALENDARZ)
    k.potrzebuje(zm.NAGRYWANIE)
    ids = k.okna[0][0]
    assert zm.NAGRYWANIE in ids and not {zm.DOSTEPNOSC, zm.KONTAKTY, zm.KALENDARZ} & set(ids)


@pytest.mark.parametrize("system", [MAC], indirect=True)
def test_w_trakcie_wlaczania_zadanie_jeszcze_nie_rusza(k):
    """Człowiek włącza zgody po kolei, a macOS może w każdej chwili uruchomić OpenKamil od nowa."""
    k.potrzebuje(zm.NAGRYWANIE)
    k.wlacza(zm.NAGRYWANIE)
    plik = dostepy._plik().with_name("zgody-przejscie.json")
    teraz = dostepy.time.time()
    for stan, czas, ma in (
        ("okno", teraz, dostepy.CZEKAJ),
        ("okno", teraz - dostepy.PRZEJSCIE_S - 1, dostepy.JEST),  # zamknięta aplikacja nie trzyma zadania
        ("koniec", teraz, dostepy.JEST),
    ):
        plik.write_text(json.dumps({"stan": stan, "zgody": [], "czas": czas}), encoding="utf-8")
        assert k.czeka(zm.NAGRYWANIE) == ma


def test_kolega_z_firmy_nie_dostaje_prosby_o_cudzy_komputer(monkeypatch):
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    monkeypatch.setattr(dostepy, "_kolejka", lambda *_a: pytest.fail("zadanie kolegi nie czeka na zgodę właściciela"))
    from openkamil.ekran import narzedzia_ekranu as ne

    monkeypatch.setattr(ne, "wlasciciela", lambda _p: False)
    assert not dostepy.zaczekaj(SimpleNamespace(), (zm.NAGRYWANIE,))
