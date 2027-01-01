"""Kamil na Macu właściciela: otwiera programy, prosi o zgody macOS i widzi pliki z katalogu domowego.

Bez prawdziwego ekranu: system (open, zgody, bezczynność) podmieniamy, sprawdzamy narzędzia i ich wyniki. Na Windowsie
te same testy podmieniają menu Start zamiast programów Maca.
"""

import dataclasses
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openkamil import config, dostepy, dysk, dysk_windows, komputer_windows, narzedzia
from openkamil.ekran import dostepy_mac, windows_apki
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran import system as system_komputera
from openkamil.ekran import zgody_mac as zm
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa import spoznienie

tylko_powloka_maca = pytest.mark.skipif(sys.platform == "win32", reason="mac_polecenie działa tylko na Macu")
tylko_zgody_maca = pytest.mark.skipif(
    sys.platform == "win32",
    reason="zgody macOS (Dostępność, Nagrywanie ekranu); na Windowsie ich nie ma i Kamil o nie nie prosi",
)
# Program, który ma każdy komputer z tym systemem, i końcówka, z którą człowiek czasem go podaje.
PROGRAM, KONCOWKA = ("Microsoft Edge", ".exe") if sys.platform == "win32" else ("Safari", ".app")


def _narzedzie(nazwa):
    return next(n for n in ne.narzedzia() if n.nazwa == nazwa)


def _praca(osoba="wlasciciel", **kw):
    return narzedzia.Praca(Gdzie(osoba), kto="slack:T:U", **kw)


@pytest.fixture
def system(monkeypatch):
    """Komputer bez prawdziwego ekranu: zapis otwartych programów i stan zgód do ustawienia w teście."""
    stan = {"zgody": {zm.DOSTEPNOSC: True, zm.NAGRYWANIE: True}, "otwarte": [], "ustawienia": [], "bezczynnosc": 0.0}
    stan["okno"] = True  # czy Ustawienia naprawdę stoją na ekranie
    monkeypatch.setattr(ne.zm, "stan", lambda z: stan["zgody"].get(z))
    programy = system_komputera.programy_komputera()  # na Macu to `zm`, na Windowsie moduł z menu Start

    def otworz(n, w_tle=False):
        stan["otwarte"].append(n)
        return system_komputera.windows() or None  # Windows mówi jeszcze, czy okno już widać; Mac nie zwraca nic

    monkeypatch.setattr(programy, "otworz_program", otworz)
    monkeypatch.setattr(programy, "programy", lambda: ["Calculator", PROGRAM, "Signal Beta", "LibreOffice"])
    monkeypatch.setattr(zm, "otworz_ustawienia", stan["ustawienia"].append)
    monkeypatch.setattr(zm, "ustawienia_na_ekranie", lambda: stan["okno"])
    monkeypatch.setattr(zm, "odmowiono", lambda _z: False)
    monkeypatch.setattr(zm, "popros_systemowo", lambda z: None)
    monkeypatch.setattr(zm, "bezczynnosc_s", lambda: stan["bezczynnosc"])
    monkeypatch.setattr(ne.time, "sleep", lambda _s: None)
    return stan


def _bez_programu(monkeypatch):
    def brak(n, **_):
        raise subprocess.CalledProcessError(1, n)

    monkeypatch.setattr(system_komputera.programy_komputera(), "otworz_program", brak)


# --- dostępność narzędzi ---------------------------------------------------------------------------------------------
def test_narzedzia_ekranu_od_razu_dla_wlasciciela_na_jego_macu(monkeypatch):
    monkeypatch.delenv("OPENKAMIL_EKRAN", raising=False)
    config.ustawienia.cache_clear()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    for n in ("ekran_otworz_program", "ekran_popros_o_zgode", "ekran_drzewo", "ekran_kliknij", "ekran_otworz"):
        t = _narzedzie(n)
        assert t.dostepne(_praca())
        assert not t.dostepne(_praca("slack:T:KOLEGA"))  # kolega nie steruje komputerem właściciela
        assert not t.dostepne(_praca(przeglad=True))


def test_bez_ekranu_na_hostingu_i_po_wylaczeniu(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: False)  # nasz hosting, kontener
    assert not ne.wlaczone()
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    monkeypatch.setenv("OPENKAMIL_EKRAN", "0")
    config.ustawienia.cache_clear()
    assert not ne.wlaczone()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("OPENKAMIL_EKRAN")
    config.ustawienia.cache_clear()
    assert not ne.wlaczone()


# --- otwieranie programów --------------------------------------------------------------------------------------------
def test_otwiera_program_i_mowi_co_dalej(system):
    wynik = _narzedzie("ekran_otworz_program").wykonaj(_praca(), {"nazwa": PROGRAM + KONCOWKA})
    assert system["otwarte"] == [PROGRAM]
    assert "ekran_drzewo" in wynik and PROGRAM in wynik
    assert ("z przodu" if sys.platform == "win32" else "w tle") in wynik


@pytest.mark.skipif(sys.platform == "win32", reason="Windows nie ma zgody na dostępność; niżej test, że o nią nie pyta")
def test_otwarty_program_bez_zgody_dostepnosci_prowadzi_do_prosby(system):
    system["zgody"][zm.DOSTEPNOSC] = False
    wynik = _narzedzie("ekran_otworz_program").wykonaj(_praca(), {"nazwa": "Safari"})
    assert system["otwarte"] == ["Safari"]
    assert "ekran_popros_o_zgode" in wynik and "zgoda=dostepnosc" in wynik
    assert "to gotowe" in wynik  # samo otwarcie nie potrzebuje zgody, więc nie ma o co prosić


def test_na_windowsie_otwarty_program_nie_pyta_o_zgode_maca(monkeypatch):
    monkeypatch.setattr(system_komputera, "windows", lambda: True)
    monkeypatch.setattr(system_komputera.programy_komputera(), "otworz_program", lambda _n: True)
    monkeypatch.setattr(ne.time, "sleep", lambda _s: None)
    monkeypatch.setattr(zm, "jest", lambda _z: False)
    wynik = _narzedzie("ekran_otworz_program").wykonaj(_praca(), {"nazwa": "Microsoft Edge"})
    assert "ekran_drzewo" in wynik and "ekran_popros_o_zgode" not in wynik and "macOS" not in wynik


def test_brak_programu_podaje_podobne(system, monkeypatch):
    _bez_programu(monkeypatch)
    with pytest.raises(BladPamieci) as e:
        _narzedzie("ekran_otworz_program").wykonaj(_praca(), {"nazwa": "signal"})
    assert "Signal Beta" in str(e.value) and "ekran_otworz_program" in str(e.value)


def test_brak_programu_bez_podobnych_podaje_liste_i_droge(system, monkeypatch):
    _bez_programu(monkeypatch)
    with pytest.raises(BladPamieci) as e:
        _narzedzie("ekran_otworz_program").wykonaj(_praca(), {"nazwa": "Zoom"})
    tekst = str(e.value)
    assert "Calculator" in tekst and "LibreOffice" in tekst and "zainstalować" in tekst


@pytest.mark.parametrize("zla", ["", "-n", "/Applications/Safari.app", "../Safari"])
def test_nazwa_programu_nie_jest_opcja_ani_sciezka(system, zla):
    with pytest.raises(BladPamieci, match="nazwę programu"):
        _narzedzie("ekran_otworz_program").wykonaj(_praca(), {"nazwa": zla})
    assert system["otwarte"] == []


def test_podobne_po_polsku_i_z_literowka():
    wszystkie = ["Calculator", "Safari", "Signal", "Siri"]
    assert zm.podobne("kalkulator", wszystkie)[0] == "Calculator"
    assert zm.podobne("signal", wszystkie)[0] == "Signal"
    assert zm.podobne("Safarii", wszystkie)[0] == "Safari"


def test_programy_z_katalogow_mac(tmp_path, monkeypatch):
    (tmp_path / "Signal.app").mkdir()
    (tmp_path / "Office").mkdir()
    (tmp_path / "Office" / "Word.app").mkdir()
    (tmp_path / ".ukryty").mkdir()
    (tmp_path / ".ukryty" / "Zly.app").mkdir()
    monkeypatch.setattr(zm, "KATALOGI_PROGRAMOW", (tmp_path, tmp_path / "nie-ma"))
    assert zm.programy() == ["Signal", "Word"]


# --- zgody macOS -----------------------------------------------------------------------------------------------------
@tylko_zgody_maca
def test_brak_dostepnosci_w_narzedziach_ekranu_prowadzi_do_prosby(system, monkeypatch):
    system["zgody"][zm.DOSTEPNOSC] = False
    monkeypatch.setattr(ne, "_mac", lambda: pytest.fail("bez zgody nie dotykamy ekranu"))
    for nazwa, a in (("ekran_drzewo", {}), ("ekran_kliknij", {"x": 1, "y": 1}), ("ekran_wpisz", {"tekst": "a"})):
        with pytest.raises(BladPamieci) as e:
            _narzedzie(nazwa).wykonaj(_praca(), a)
        assert "ekran_popros_o_zgode" in str(e.value) and "Dostępność" in str(e.value)


@tylko_zgody_maca
def test_zrzut_bez_nagrywania_prowadzi_do_prosby(system):
    system["zgody"][zm.NAGRYWANIE] = False
    with pytest.raises(BladPamieci) as e:
        _narzedzie("ekran_zrzut").wykonaj(_praca(), {})
    assert "ekran_popros_o_zgode" in str(e.value) and "zgoda=nagrywanie" in str(e.value)


@tylko_zgody_maca
def test_zgoda_juz_jest_nic_nie_pisze_i_nie_otwiera(system):
    wyslane = []
    wynik = _narzedzie("ekran_popros_o_zgode").wykonaj(_praca(postep=wyslane.append), {"zgoda": "dostepnosc"})
    assert "już jest" in wynik
    assert wyslane == [] and system["ustawienia"] == []


@tylko_zgody_maca
@pytest.mark.parametrize("okno", [True, False])
def test_prosba_otwiera_ustawienia_i_mowi_o_tym_tylko_gdy_naprawde_stoja(system, monkeypatch, okno):
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47999")
    system["zgody"][zm.DOSTEPNOSC], system["okno"] = False, okno
    monkeypatch.setattr(dostepy.time, "sleep", lambda _s: system["zgody"].update({zm.DOSTEPNOSC: True}))
    wyslane = []
    p = _praca(postep=wyslane.append)
    wynik = _narzedzie("ekran_popros_o_zgode").wykonaj(p, {"zgoda": "dostepnosc"})
    assert system["ustawienia"] == ["dostepnosc"]
    assert len(wyslane) == 1 and "Dostępność" in wyslane[0] and "OpenKamil" in wyslane[0]
    assert ("Otworzyłem" in wyslane[0]) is okno
    # Link tylko wtedy, gdy okna nie ma: inaczej człowiek dostałby dwie drogi do tego samego.
    assert ("http://127.0.0.1:47999/ekran/zgoda?co=dostepnosc&bilet=" in wyslane[0]) is not okno
    assert ("włączona. Kontynuuj" in wynik) is okno


def _popros(p=None, **a):
    return _narzedzie("ekran_popros_o_zgode").wykonaj(p or _praca(), {"zgoda": "dostepnosc", "sekundy": 1, **a})


@tylko_zgody_maca
def test_prosba_gdy_nikt_nie_patrzy_nie_czeka_i_nie_otwiera_okien(system):
    system["zgody"][zm.NAGRYWANIE] = False
    system["bezczynnosc"] = 3600.0
    wyslane = []
    wynik = _popros(_praca(postep=wyslane.append), zgoda="nagrywanie")
    assert system["ustawienia"] == [] and len(wyslane) == 1 and "Otworzyłem" not in wyslane[0]
    assert "jeszcze nie ma" in wynik and "Zrób teraz wszystko" in wynik


@tylko_zgody_maca
def test_prosba_bez_wiadomosci_w_watku_daje_tekst_do_odpowiedzi(system):
    system["zgody"][zm.DOSTEPNOSC] = False
    system["bezczynnosc"] = 3600.0
    wynik = _popros()
    assert "Napisz właścicielowi" in wynik and "Prywatność i ochrona › Dostępność" in wynik


@tylko_zgody_maca
def test_w_oknie_aplikacji_instrukcja_jest_w_odpowiedzi(system):
    """Wiadomości z czasu pracy są tam zwinięte po jej końcu: „instrukcja wyżej” prowadziłaby donikąd."""
    system["zgody"][zm.DOSTEPNOSC] = False
    wyslane = []
    wynik = _popros(_praca(postep=wyslane.append, aplikacja="z1"))
    assert len(wyslane) == 1 and f"dokładnie to: „{wyslane[0]}”" in wynik
    assert "już w wątku" not in wynik


@tylko_zgody_maca
def test_o_zgode_prosi_raz_takze_w_nastepnym_zleceniu(system):
    system["zgody"][zm.DOSTEPNOSC] = False
    wyslane = []
    _popros(_praca(postep=wyslane.append))
    for _ in range(3):  # nowe zlecenia, po drodze mógł być restart: pamięć jest w pliku
        wynik = _popros(_praca(postep=wyslane.append))
        assert "nie powtarzaj prośby" in wynik and "Zrób teraz wszystko" in wynik
    assert system["ustawienia"] == ["dostepnosc"] and len(wyslane) == 1
    with pytest.raises(BladPamieci, match="nie prosi drugi raz"):
        _narzedzie("ekran_drzewo").wykonaj(_praca(), {})


@tylko_zgody_maca
def test_zgoda_ktora_byla_i_przepadla_to_jedno_zdanie_a_nie_nowa_prosba(system, monkeypatch):
    monkeypatch.setattr(ne, "_mac", lambda: pytest.fail("dalej już nie idziemy"))
    system["zgody"][zm.DOSTEPNOSC] = False
    _popros()
    system["zgody"][zm.DOSTEPNOSC] = True
    monkeypatch.setattr(ne, "_mac", lambda: None)
    _narzedzie("ekran_otworz_program").wykonaj(_praca(), {"nazwa": "Safari"})  # zwykła praca widzi zgodę
    monkeypatch.setattr(ne, "_mac", lambda: pytest.fail("dalej już nie idziemy"))
    system["zgody"][zm.DOSTEPNOSC] = False  # aktualizacja
    wyslane = []
    for _ in range(3):
        _popros(_praca(postep=wyslane.append))
    assert len(wyslane) == 1 and "Nie będę o nią więcej pytać" in wyslane[0]
    assert system["ustawienia"] == ["dostepnosc"]


@tylko_zgody_maca
def test_stale_zadanie_nie_otwiera_okien_i_wspomina_o_zgodzie_raz(system):
    system["zgody"][zm.DOSTEPNOSC] = False
    rutyna = _praca(slowa=("Co rano sprawdź kalendarz.",))
    rutyna.rutyna = 7
    assert "Napisz właścicielowi" in _popros(rutyna)
    assert "nie powtarzaj prośby" in _popros(rutyna)
    _popros()  # zwykłe zlecenie to nie powód do drugiej prośby
    assert system["ustawienia"] == []
    _popros(pokaz=True)  # człowiek sam pyta, jak ją włączyć
    assert system["ustawienia"] == ["dostepnosc"]


@tylko_zgody_maca
def test_wlaczona_a_macos_odmawia_najpierw_restart_potem_stary_wpis(system, monkeypatch):
    """Właściciel: „jest włączony przecież”. Przełącznik i restart, a dopiero gdy to nie pomoże: stary wpis."""
    system["zgody"][zm.DOSTEPNOSC] = False
    wyslane = []
    _popros(_praca(postep=wyslane.append))
    assert "wlaczona=true" in _popros(_praca(postep=wyslane.append))
    wynik = _popros(_praca(postep=wyslane.append), wlaczona=True)
    assert "Zrób teraz wszystko" in wynik
    for _ in range(2):
        assert "nie powtarzaj prośby" in _popros(_praca(postep=wyslane.append), wlaczona=True)
    assert len(wyslane) == 2 and "otwórz ponownie" in wyslane[1] and "przyciskiem −" not in wyslane[1]
    monkeypatch.setattr(dostepy, "_START", dostepy.time.time())  # zrobił to, a system dalej odmawia
    for _ in range(2):
        _popros(_praca(postep=wyslane.append), wlaczona=True)
    assert len(wyslane) == 3 and "usuń go przyciskiem −" in wyslane[2]
    assert system["ustawienia"] == ["dostepnosc"] * 2


@tylko_zgody_maca
def test_wlaczona_i_dziala_nie_ma_o_czym_pisac(system):
    wyslane = []
    assert "już jest" in _popros(_praca(postep=wyslane.append), wlaczona=True)
    assert wyslane == [] and system["ustawienia"] == []


def test_w_aplikacji_naprawa_to_jeden_przelacznik(monkeypatch):
    monkeypatch.setattr(zm, "w_aplikacji", lambda z: z in zm.NA_LISCIE)
    tekst = str(dostepy.naprawa(dostepy_mac.dostep(zm.DOSTEPNOSC), dostepy.OKNO))
    # Wpis usuwa aplikacja, dopiero po kliknięciu człowieka: Kamil nie pisze, że już to zrobił.
    assert "„Napraw teraz”" in tekst and "Usunąłem" not in tekst and "przyciskiem −" not in tekst
    bez = str(dostepy.naprawa(dostepy_mac.dostep(zm.DOSTEPNOSC)))
    assert "Ustawienia › Dostęp do Maca" in bez and "„Nie działa?”" in bez


@tylko_zgody_maca
def test_link_z_biletem_nie_idzie_na_wspolny_kanal(system, monkeypatch):
    monkeypatch.setattr(narzedzia, "_adres", "http://127.0.0.1:47999")
    system["zgody"][zm.DOSTEPNOSC], system["okno"] = False, False
    kanal = narzedzia.Praca(Gdzie("wlasciciel", "slack:T"), kto="slack:T:U")
    prywatna = narzedzia.Praca(Gdzie("wlasciciel", "slack:T", prywatna=True), kto="slack:T:U")
    for a in ({}, {}, {"wlaczona": True}):
        assert "bilet=" not in _popros(kanal, **a)
    assert "bilet=" in _popros(prywatna, pokaz=True)


@tylko_zgody_maca
def test_gdy_macos_nie_odpowiada_kamil_probuje_zamiast_prosic(system, monkeypatch):
    """Zgoda dana, a sprawdzenie się nie udało (osascript nie zdążył): to nie powód, żeby o nią pytać."""
    system["zgody"][zm.DOSTEPNOSC] = None
    doszlo = []

    class Mac:
        drzewo = staticmethod(lambda _pid: doszlo.append("drzewo") or ("okno", []))

    monkeypatch.setattr(ne, "_mac", lambda: Mac)
    assert _narzedzie("ekran_drzewo").wykonaj(_praca(), {}) == "okno" and doszlo == ["drzewo"]
    assert "nie proszę" in _popros()
    assert system["ustawienia"] == []


@pytest.mark.parametrize("blad", [subprocess.TimeoutExpired("osascript", 15), RuntimeError("osascript")])
def test_nieudane_sprawdzenie_to_nie_brak_zgody(monkeypatch, blad):
    def jxa(*_a, **_kw):
        raise blad

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(zm, "_funkcja", lambda *_a: lambda: False)
    monkeypatch.setattr(zm, "jxa", jxa)
    for zgoda in (zm.DOSTEPNOSC, zm.NAGRYWANIE, zm.KALENDARZ, zm.KONTAKTY):
        assert zm.stan(zgoda) is None and not zm.jest(zgoda)


@tylko_zgody_maca
def test_wiadomosc_idzie_nawet_gdy_ustawienia_sie_nie_otworza(system, monkeypatch):
    def nie(_z, _naprawa=False):
        raise subprocess.CalledProcessError(1, ["/usr/bin/open"])

    system["zgody"][zm.DOSTEPNOSC] = False
    monkeypatch.setattr(zm, "otworz_ustawienia", nie)
    wyslane = []
    _popros(_praca(postep=wyslane.append))
    assert len(wyslane) == 1 and "Otworzyłem" not in wyslane[0]


@tylko_zgody_maca
def test_zla_zgoda(system):
    with pytest.raises(BladPamieci, match="dostepnosc"):
        _narzedzie("ekran_popros_o_zgode").wykonaj(_praca(), {"zgoda": "kamera"})


@tylko_zgody_maca
def test_link_z_czatu_otwiera_ustawienia_tylko_z_biletem(system):
    api = FastAPI()
    api.include_router(ne.router)
    c = TestClient(api)
    assert c.get(ne.SCIEZKA_ZGODY, params={"co": "dostepnosc", "bilet": "zly"}).status_code == 403
    assert c.get(ne.SCIEZKA_ZGODY, params={"co": "kamera", "bilet": ne._BILET}).status_code == 403
    assert system["ustawienia"] == []
    r = c.get(ne.SCIEZKA_ZGODY, params={"co": "nagrywanie", "bilet": ne._BILET})
    assert r.status_code == 200 and "Nagrywanie ekranu" in r.text
    assert system["ustawienia"] == ["nagrywanie"]


@tylko_zgody_maca
def test_link_z_czatu_po_wskazowce_prowadzi_do_naprawy(system, monkeypatch):
    otwarte = []
    otworz = lambda zgody, naprawa, _ktos: otwarte.append((*zgody, naprawa)) or dostepy.OKNO  # noqa: E731
    d = dataclasses.replace(dostepy_mac.dostep(zm.NAGRYWANIE), otworz=otworz)
    monkeypatch.setattr(ne, "_dostepy", lambda: {d.id: d})
    api = FastAPI()
    api.include_router(ne.router)
    adres = {"co": "nagrywanie", "bilet": ne._BILET}
    TestClient(api).get(ne.SCIEZKA_ZGODY, params=adres)
    system["zgody"][zm.NAGRYWANIE] = True
    dostepy.zapisz_odmowe(dostepy_mac.dostep(zm.NAGRYWANIE))  # przełącznik mówi „jest”, a zrzut nie wyszedł
    _popros(zgoda="nagrywanie")  # wskazówka o restarcie, który nic nie dał
    monkeypatch.setattr(dostepy, "_START", dostepy.time.time())
    _popros(zgoda="nagrywanie")
    r = TestClient(api).get(ne.SCIEZKA_ZGODY, params=adres)
    assert r.status_code == 200 and "przyciskiem −" in r.text
    assert otwarte == [("nagrywanie", False), ("nagrywanie", True), ("nagrywanie", True)]


def test_w_aplikacji_prosba_prowadzi_do_jednego_przejscia(monkeypatch, tmp_path):
    polecenia = []

    def run(cmd, **_kw):
        polecenia.append(cmd[1])
        if cmd[1].startswith("openkamil://"):  # aplikacja pokazała okno i to zapisała
            (tmp_path / "zgody-przejscie.json").write_text(json.dumps({"stan": okno, "czas": dostepy.time.time()}))
        return subprocess.CompletedProcess(cmd, 0)

    okno = "okno"
    monkeypatch.setattr(zm.subprocess, "run", run)
    monkeypatch.setattr(zm, "popros_systemowo", lambda _z: None)
    monkeypatch.setattr(zm, "ustawienia_na_ekranie", lambda: False)
    d = dostepy_mac.dostep(zm.DOSTEPNOSC)
    assert d.otworz((zm.DOSTEPNOSC,), False, True) == ""  # polecenie poszło, a okna nie widać
    assert polecenia == [zm.ZGODY[zm.DOSTEPNOSC].adres]

    monkeypatch.setenv("OPENKAMIL_ZGODY_W_APLIKACJI", "true")
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(tmp_path))
    config.ustawienia.cache_clear()
    try:
        polecenia.clear()
        razem = (zm.DOSTEPNOSC, zm.NAGRYWANIE, zm.DYSK)
        assert d.otworz(razem, False, True) == dostepy.OKNO
        assert d.otworz((zm.DOSTEPNOSC,), True, True) == dostepy.OKNO
        okno = "czeka"  # nikogo nie ma przy Macu: aplikacja trzyma prośbę do jego powrotu
        assert d.otworz(razem, False, False) == dostepy.CZEKA
        jedno = "openkamil://zgoda?co=dostepnosc,nagrywanie,dysk"
        assert polecenia == [jedno, "openkamil://zgoda?co=dostepnosc&naprawa=1", jedno]
        for stan in (dostepy.OKNO, dostepy.CZEKA, ""):
            prosba = dostepy.prosba(d, razem, stan)
            assert "przycisk +" not in str(prosba) and len(prosba) < 400
    finally:
        config.ustawienia.cache_clear()


@pytest.mark.parametrize("zgoda", [zm.DOSTEPNOSC, zm.NAGRYWANIE])
def test_zgode_wlaczona_w_trakcie_pracy_widac_od_razu_i_bez_okna_macos(monkeypatch, zgoda):
    wolane = []
    monkeypatch.setattr(sys, "platform", "darwin")
    # stara odpowiedź działającego procesu
    monkeypatch.setattr(zm, "_funkcja", lambda _b, nazwa, *_a: wolane.append(nazwa) or (lambda: False))
    monkeypatch.setattr(zm, "jxa", lambda skrypt, **_kw: wolane.append(skrypt) or "true")
    assert zm.jest(zgoda)
    monkeypatch.setattr(zm, "jxa", lambda skrypt, **_kw: wolane.append(skrypt) or "false")
    assert not zm.jest(zgoda)
    # AXIsProcessTrusted i CGRequest… pokazują okno macOS, więc nie służą do sprawdzania
    assert all("CGPreflight" in x and "AXIsProcess" not in x and "CGRequest" not in x for x in wolane)


def test_zgody_poza_macem_to_brak():
    assert zm.jest("kamera") is False


# --- pliki właściciela -----------------------------------------------------------------------------------------------
def test_pliki_domyslnie_z_katalogu_domowego(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENKAMIL_EKRAN_KATALOGI", raising=False)
    monkeypatch.delenv("OPENKAMIL_DYSK_FOLDERY", raising=False)
    monkeypatch.setenv("USERPROFILE" if sys.platform == "win32" else "HOME", str(tmp_path))
    config.ustawienia.cache_clear()
    (tmp_path / "Dokumenty").mkdir()
    (tmp_path / "Dokumenty" / "zamowienia.ods").write_bytes(b"x")
    # Windows pyta o Dokumenty system, a nie zmienną: tu leżą w folderze domowym, jak na zwykłym koncie.
    monkeypatch.setattr(ne, "_foldery_czlowieka", lambda: [tmp_path.resolve() / "Dokumenty"])
    assert ne._katalogi() == [tmp_path.resolve()]
    assert ne._sciezka({"sciezka": str(tmp_path / "Dokumenty" / "zamowienia.ods")}).name == "zamowienia.ods"


def test_pliki_ukryte_zostaja_ukryte(tmp_path, monkeypatch):
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "id_ed25519").write_text("klucz")
    monkeypatch.setattr(ne, "_katalogi", lambda: [tmp_path.resolve()])
    with pytest.raises(BladPamieci, match="ukryty"):
        ne._sciezka({"sciezka": str(tmp_path / ".ssh" / "id_ed25519")})


def test_brak_pliku_podaje_podobne_w_folderze(tmp_path, monkeypatch):
    (tmp_path / "zamowienia-2026.ods").write_bytes(b"x")
    monkeypatch.setattr(ne, "_katalogi", lambda: [tmp_path.resolve()])
    with pytest.raises(BladPamieci, match="zamowienia-2026.ods"):
        ne._sciezka({"sciezka": str(tmp_path / "zamowienia.ods")})


def test_aplikacja_bez_wyboru_widzi_dom_a_cofniecie_wszystkiego_jest_szanowane(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENKAMIL_EKRAN_KATALOGI", raising=False)
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    monkeypatch.setenv("USERPROFILE" if sys.platform == "win32" else "HOME", str(tmp_path))
    # Windows pyta o te foldery system, a nie zmienną: tu leżą w folderze domowym, jak na zwykłym koncie.
    monkeypatch.setattr(dysk_windows, "znany_folder", lambda n: tmp_path / n)
    config.ustawienia.cache_clear()
    plik = Path(config.ustawienia().katalog_danych) / "foldery-mac.json"
    plik.unlink(missing_ok=True)
    assert dysk.foldery() == [tmp_path]
    assert ne._katalogi() == [tmp_path.resolve()]
    plik.parent.mkdir(parents=True, exist_ok=True)
    plik.write_text(json.dumps([]))
    assert dysk.foldery() == [] and ne._katalogi() == []
    with pytest.raises(BladPamieci, match="Pliki na komputerze" if sys.platform == "win32" else "Pliki na Macu"):
        ne._sciezka({"sciezka": str(tmp_path / "a.ods")})


def test_pulpit_spoza_domu_na_windowsie_widac_tylko_za_zgoda(tmp_path, monkeypatch):
    """Pulpit w OneDrive albo na drugim dysku: domyślnie widoczny, a po cofnięciu zamknięty każdą drogą."""
    dom, pulpit = tmp_path / "dom", tmp_path / "onedrive" / "Desktop"
    for k in (dom / "Documents", pulpit):
        k.mkdir(parents=True)
    (pulpit / "umowa.txt").write_text("treść umowy")
    monkeypatch.delenv("OPENKAMIL_EKRAN_KATALOGI", raising=False)
    monkeypatch.setenv("OPENKAMIL_DYSK_FOLDERY", "desktop")
    monkeypatch.setattr(Path, "home", lambda: dom)
    monkeypatch.setattr(system_komputera, "windows", lambda: True)
    monkeypatch.setattr(dysk_windows, "jest", lambda: True)
    monkeypatch.setattr(dysk_windows, "znany_folder", lambda n: pulpit if n == "Desktop" else dom / n)
    monkeypatch.setattr(ne, "_foldery_czlowieka", lambda: [(dom / "Documents").resolve(), pulpit.resolve()])
    config.ustawienia.cache_clear()
    plik = Path(config.ustawienia().katalog_danych) / "foldery-mac.json"
    plik.unlink(missing_ok=True)
    plik.parent.mkdir(parents=True, exist_ok=True)
    pelna = str(pulpit / "umowa.txt")
    odczyt = {"polecenie": f"Get-Content -LiteralPath {pelna}"}

    assert dysk.foldery() == [dom, pulpit]
    assert ne._katalogi() == [dom.resolve(), pulpit.resolve()]
    assert "treść umowy" in ne._arkusz(None, {"sciezka": pelna})
    assert dysk.sciezka(pelna).name == "umowa.txt"
    if sys.platform == "win32":  # ścieżki Windowsa rozumie tylko Windows
        assert windows_apki.wolno_sciezke(pelna)

    for wybor, powod in (([], "zasobniku obok zegara.*Pliki na komputerze"), ([str(dom)], "poza katalogami")):
        plik.write_text(json.dumps(wybor))
        assert pulpit not in dysk.foldery() and pulpit.resolve() not in ne._katalogi()
        for s in (pelna, "umowa.txt"):  # sama nazwa z tytułu okna też nie otwiera cofniętego Pulpitu
            with pytest.raises(BladPamieci, match=powod):
                ne._arkusz(None, {"sciezka": s})
            with pytest.raises(BladPamieci, match=powod):
                ne._otworz(None, {"sciezka": s})
        with pytest.raises(BladPamieci, match="Poza folderami"):
            dysk.sciezka(pelna)
        assert not windows_apki.wolno_sciezke(pelna) and not windows_apki.tylko_czyta(odczyt)


# --- ostatni krok (wyślij, drukuj, zamknij) i polecenie na Macu: karta, potem dokładnie raz ----------------------
class _Wezel:
    def __init__(self, nr, rola, nazwa, wartosc=""):
        self.nr, self.rola, self.nazwa, self.wartosc, self.haslo = nr, rola, nazwa, wartosc, False


class _Mac:
    """Atrapa modułu mac: program Signal z przyciskiem „Wyślij”; zapisuje kliknięcia i skróty."""

    def __init__(self):
        self.klikniete, self.skroty, self.uruchomione = [], [], {"Signal"}
        self.pod_klawiatura, self.pod_kursorem = {}, {}
        self.wpisane, self.wklejone = [], []
        self.program = {"kategoria": "productivity", "schematy": ["http", "https"], "rozmowy": False}
        self.wezly = [_Wezel(1, "TextArea", "Wiadomość"), _Wezel(2, "Button", "Wyślij"), _Wezel(3, "Button", "Anuluj")]

    def pid_aplikacji(self, nazwa):
        return 42 if nazwa in self.uruchomione else None

    def otworz_aplikacje(self, _nazwa):
        pass

    def drzewo(self, _pid):
        return "okno", self.wezly

    def kliknij_wezel(self, w):
        self.klikniete.append(w.nazwa)
        return f"naciśnięto [{w.nr}] {w.rola} „{w.nazwa}”"

    def klawisz(self, s):
        self.skroty.append(s)

    def wpisz(self, tekst):
        self.wpisane.append(tekst)

    def wklej(self, tekst):
        self.wklejone.append(tekst)

    def program_z_przodu(self):
        return self.program

    def fokus(self):
        return self.pod_klawiatura

    def element_w_punkcie(self, _x, _y):
        return self.pod_kursorem

    def kliknij(self, x, y):
        self.klikniete.append((x, y))


ANIA = "slack:T1:UANIA"


@pytest.fixture
def na_macu(monkeypatch, system):
    from openkamil.__main__ import migruj
    from openkamil.rozmowa.model import Miejsce

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("OPENKAMIL_EKRAN", raising=False)
    config.ustawienia.cache_clear()
    migruj()
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    mac = _Mac()
    monkeypatch.setattr(ne, "_mac", lambda: mac)
    p = narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="UANIA"), kto=ANIA, miejsce=Miejsce("slack", "T1", "C1", "1.1")
    )
    return mac, p


def _szkic_z(p, nazwa, **arg):
    from openkamil import szkice

    wynik, blad = narzedzia.wywolaj(p, nazwa, arg)
    assert not blad and "czeka na zgodę" in wynik, wynik
    return szkice.szkic(p.szkice[-1])


def test_przycisk_wyslij_kieruje_do_zatwierdzenia_kroku():
    with pytest.raises(BladPamieci, match="ekran_zatwierdz_krok z przycisk=„Wyślij”"):
        ne._sprawdz_cel(False, "Wyślij")
    with pytest.raises(BladPamieci, match="ekran_zatwierdz_krok"):
        ne._klawisz(None, {"skrot": "cmd+p"})
    with pytest.raises(BladPamieci, match="ekran_zatwierdz_i_zapisz"):
        ne._klawisz(None, {"skrot": "cmd+s"})


def test_krok_po_zgodzie_klika_przycisk_dokladnie_raz(na_macu):
    from openkamil import szkice

    mac, p = na_macu
    sz = _szkic_z(p, "ekran_zatwierdz_krok", aplikacja="Signal", co="wyślę Ani: Będę o 10", przycisk="Wyślij")
    assert mac.klikniete == [] and sz.tytul == "Signal: wyślę Ani: Będę o 10" and sz.plik is None
    assert "Kamil zrobi to w programie Signal przyciskiem „Wyślij”." in sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and r.stan == szkice.WYKONANY, r.tekst
    assert "Naciśnięto [2] Button „Wyślij” w programie Signal" in r.tekst
    assert mac.klikniete == ["Wyślij"]
    assert not szkice.zatwierdz(sz.id, ANIA).ok
    assert mac.klikniete == ["Wyślij"]


@pytest.mark.usefixtures("najpierw_karta")
def test_krok_skrotem_i_bez_przycisku_po_zgodzie(na_macu):
    from openkamil import szkice

    mac, p = na_macu
    sz = _szkic_z(p, "ekran_zatwierdz_krok", aplikacja="Signal", co="drukuję rozmowę", skrot="Command+Shift+P")
    assert "skrótem klawiszy ⇧⌘P" in sz.podglad and "cmd" not in sz.tytul + sz.podglad
    assert szkice.zatwierdz(sz.id, ANIA).ok and mac.skroty == ["cmd+shift+p"]
    sz = _szkic_z(p, "ekran_zatwierdz_krok", aplikacja="Signal", co="wyślę", przycisk="Wyślij")
    mac.wezly = mac.wezly[:1] + mac.wezly[2:]  # okno się zmieniło, zanim człowiek kliknął
    r = szkice.zatwierdz(sz.id, ANIA)
    assert not r.ok and "nie ma już przycisku „Wyślij”" in r.tekst and "Anuluj" in r.tekst
    assert mac.klikniete == []


@pytest.mark.parametrize("napis", ["Kup teraz", "Złóż zamówienie", "Zapłać", "Pay now", "Place order"])
def test_zakup_w_programie_na_macu_czeka_na_karte(na_macu, napis):
    """Sklep otwarty w Safari człowieka: przycisk, sam tekst na przycisku, punkt na ekranie i klawisz Enter."""
    from openkamil import szkice

    mac, p = na_macu
    monit = f"ekran_zatwierdz_krok z przycisk=„{napis}”"
    for i, w in enumerate((_Wezel(1, "Button", napis), _Wezel(1, "Link", napis), _Wezel(1, "StaticText", "", napis))):
        mac.wezly = [w]
        assert not narzedzia.wywolaj(p, "ekran_drzewo", {"aplikacja": "Signal"})[1]
        wynik, blad = narzedzia.wywolaj(p, "ekran_kliknij", {"nr": 1})
        assert blad and monit in wynik, (i, wynik)
        mac.pod_kursorem = {"rola": w.rola, "nazwa": w.nazwa, "wartosc": w.wartosc}
        wynik, blad = narzedzia.wywolaj(p, "ekran_kliknij", {"x": 5, "y": 5})
        assert blad and monit in wynik, (i, wynik)
    mac.pod_klawiatura = {"rola": "Button", "nazwa": napis}
    for skrot in ("enter", "Space"):
        wynik, blad = narzedzia.wywolaj(p, "ekran_klawisz", {"skrot": skrot})
        assert blad and monit in wynik, wynik
    assert mac.klikniete == [] and mac.skroty == []
    # Po zgodzie Kamil klika to samo: najpierw przycisk o tej nazwie, a gdy go nie ma, jego tekst.
    mac.wezly = [_Wezel(1, "StaticText", "", napis), _Wezel(2, "Button", napis)]
    sz = _szkic_z(p, "ekran_zatwierdz_krok", aplikacja="Signal", co="kupuję toner", przycisk=napis)
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and "[2] Button" in r.tekst, r.tekst


def test_zwykle_klikniecia_i_enter_na_macu_bez_karty(na_macu):
    mac, p = na_macu
    for rola, nazwa, wartosc in (
        ("Button", "Do koszyka", ""),
        ("Link", "Moje zamówienia", ""),
        ("Cell", "zamów catering.docx", ""),  # plik w Finderze to nie przycisk
        ("StaticText", "", "Kup teraz albo później. " * 5),  # akapit
    ):
        mac.wezly = [_Wezel(1, rola, nazwa, wartosc)]
        assert not narzedzia.wywolaj(p, "ekran_drzewo", {"aplikacja": "Signal"})[1]
        wynik, blad = narzedzia.wywolaj(p, "ekran_kliknij", {"nr": 1})
        assert not blad, wynik
    mac.pod_klawiatura = {"rola": "TextArea", "nazwa": "Kup teraz"}
    wynik, blad = narzedzia.wywolaj(p, "ekran_klawisz", {"skrot": "enter"})
    assert not blad and mac.skroty == ["enter"], wynik


def test_krok_wymaga_przycisku_albo_skrotu(na_macu):
    _mac, p = na_macu
    for arg in ({}, {"przycisk": "Wyślij", "skrot": "cmd+enter"}):
        wynik, blad = narzedzia.wywolaj(p, "ekran_zatwierdz_krok", {"aplikacja": "Signal", "co": "x", **arg})
        assert blad and "albo przycisk" in wynik and not p.szkice


@tylko_powloka_maca
@pytest.mark.usefixtures("najpierw_karta")
def test_karta_polecenia_mowi_co_a_wykonuje_dokladnie_to_polecenie(na_macu, tmp_path, monkeypatch):
    from openkamil import szkice

    _mac, p = na_macu
    monkeypatch.setattr(ne.Path, "home", lambda: tmp_path)
    cel = tmp_path / "zrobione.txt"
    polecenie = f"echo gotowe > {cel} && cat {cel}"
    sz = _szkic_z(p, "mac_polecenie", polecenie=polecenie, co="sprawdzam, czy działa")
    assert not cel.exists()
    assert (
        sz.tytul == "Sprawdzam, czy działa" and "echo" not in sz.podglad
    )  # polecenie zostaje w dzienniku, nie na karcie
    assert sz.argumenty["polecenie"] == polecenie
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and "Polecenie wykonane" in r.tekst and "gotowe" in r.tekst
    assert cel.read_text().strip() == "gotowe"


@tylko_powloka_maca
def test_polecenie_z_bledem_i_limitem_czasu(tmp_path, monkeypatch):
    monkeypatch.setattr(ne.Path, "home", lambda: tmp_path)
    with pytest.raises(BladPamieci, match="kod 3(.|\n)*zle"):
        ne._polecenie(None, {"polecenie": "echo zle >&2; exit 3"})
    with pytest.raises(BladPamieci, match="przerwane po 1 s"):
        ne._polecenie(None, {"polecenie": "echo zaczynam; sleep 5", "sekundy": 1})


@tylko_powloka_maca
@pytest.mark.usefixtures("najpierw_karta")
@pytest.mark.parametrize("en", [False, True])
def test_karta_z_nieudanym_poleceniem_nie_mowi_zrobione(na_macu, tmp_path, monkeypatch, en):
    from openkamil import szkice
    from openkamil.kanaly import slowa_kart

    monkeypatch.setattr(ne.Path, "home", lambda: tmp_path)
    _mac, p = na_macu
    p.jezyk_karty = en
    r = szkice.zatwierdz(_szkic_z(p, "mac_polecenie", polecenie="echo zle >&2; rm nie-ma-takiego", co="x").id, ANIA)
    po = slowa_kart.po_decyzji(szkice.szkic(r.szkic.id))
    assert not r.ok and "zle" in po.reszta and po.znak == "warning"
    assert not any(x in f"{r.tekst} {po.glowa} {po.reszta}" for x in ("Zrobione", "Done"))


@pytest.mark.skipif(sys.platform == "win32", reason="zsh i grupy procesów")
def test_polecenie_po_czasie_konczy_tez_programy_potomne(tmp_path, monkeypatch):
    monkeypatch.setattr(ne.Path, "home", lambda: tmp_path)
    od = time.monotonic()
    with pytest.raises(BladPamieci) as e:  # błąd, a nie wynik: karta nie powie „Zrobione”
        ne._polecenie(None, {"polecenie": "sleep 30 & echo potomny=$!; wait", "sekundy": 4})
    r = str(e.value)
    assert "przerwane po 4 s" in r and time.monotonic() - od < 10
    pid = int(re.search(r"potomny=(\d+)", r).group(1))
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    raise AssertionError("program potomny dalej działa")


@tylko_powloka_maca
def test_polecenie_widzi_programy_z_homebrew(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setattr(ne.Path, "is_dir", lambda self: str(self) == "/opt/homebrew/bin")
    assert ne._srodowisko_polecenia()["PATH"] == "/opt/homebrew/bin:/usr/bin:/bin"


@pytest.mark.skipif(sys.platform == "win32", reason="odmowa z powłoki Maca; niżej ten sam test z odmową Windowsa")
def test_odmowa_piaskownicy_wskazuje_narzedzia_na_macu(monkeypatch):
    from openkamil import komputer

    w = komputer.Wynik(kod_wyjscia=126, wyjscie="zsh:1: operation not permitted: open", czas_s=0.1)
    monkeypatch.setattr(ne, "wlaczone", lambda: True)
    assert "ekran_otworz_program" in komputer.opis_wyniku(w) and "mac_polecenie" in komputer.opis_wyniku(w)
    monkeypatch.setattr(ne, "wlaczone", lambda: False)
    t = komputer.opis_wyniku(w)
    assert "mac_polecenie" not in t and "inną drogą" in t


def test_odmowa_piaskownicy_wskazuje_narzedzia_na_windowsie(monkeypatch):
    from openkamil import komputer

    monkeypatch.setattr(komputer_windows, "WINDOWS", True)
    w = komputer.Wynik(kod_wyjscia=1, wyjscie="Start-Process : Access is denied", czas_s=0.1)
    monkeypatch.setattr(ne, "na_komputerze_czlowieka", lambda: True)
    t = komputer.opis_wyniku(w)
    assert "ekran_otworz_program" in t and "windows_polecenie" in t and "mac_polecenie" not in t
    monkeypatch.setattr(ne, "na_komputerze_czlowieka", lambda: False)
    t = komputer.opis_wyniku(w)
    assert "windows_polecenie" not in t and komputer_windows.NARZEDZIE_BEZ_OCHRONY in t
