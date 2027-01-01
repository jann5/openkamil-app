"""OpenKamil uruchomiony prosto z obrazu dysku: jeden właściwy krok zamiast okienek i Ustawień, które nic nie dadzą.

Pilnuje całości, nie jednego zdania: każdej zgody Maca, plików, Kosza, przeglądarki, linku i zgodności słów z aplikacją.
"""

import errno
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from openkamil import config, czekanie_na_system, dostepy, dysk, z_obrazu_dysku
from openkamil.dwa_teksty import bez_wskazowek
from openkamil.ekran import dostepy_mac
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran import zgody_mac as zm
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wlasna
from openkamil.przegladarka.okno import BladPrzegladarki

from .test_dostepy import MACA, _praca, _pros, brak, komputer, mac  # noqa: F401  (fikstury)

REPO = Path(__file__).parents[1]
KROK, EN = str(z_obrazu_dysku.KROK), z_obrazu_dysku.KROK.en
# Słowa, które w tym stanie wysyłają człowieka donikąd.
DONIKAD = re.compile(r"Ustawieni|Prywatność i ochrona|okienk|przycisk|Settings|Privacy|small OpenKamil window", re.I)


@pytest.fixture
def z_obrazu(monkeypatch):
    monkeypatch.setenv("OPENKAMIL_Z_OBRAZU_DYSKU", "true")
    monkeypatch.setenv("OPENKAMIL_ZGODY_W_APLIKACJI", "true")
    config.ustawienia.cache_clear()
    yield
    monkeypatch.undo()
    config.ustawienia.cache_clear()


def _czysto(tekst: str) -> None:
    assert not DONIKAD.search(tekst), tekst


def test_na_swoim_miejscu_nic_sie_nie_zmienia(brak):  # noqa: F811
    assert z_obrazu_dysku.krok() is None
    assert KROK not in str(ne.brak_zgody(zm.DOSTEPNOSC)) + str(dostepy.prosba(dostepy_mac.dostep(zm.DOSTEPNOSC)))


@pytest.mark.parametrize("zgoda", MACA)
def test_kazda_zgoda_prowadzi_do_tego_samego_kroku(brak, z_obrazu, zgoda):  # noqa: F811
    d = dostepy_mac.dostep(zgoda)
    for zdanie in (ne.brak_zgody(zgoda), dostepy.prosba(d), dostepy.naprawa(d)):
        assert KROK in str(zdanie) and EN in zdanie.en
        _czysto(str(zdanie))
        _czysto(zdanie.en)
    # Na karcie nie ma zdań dla modelu, a krok na niej zostaje.
    assert KROK in bez_wskazowek(str(ne.brak_zgody(zgoda)), [dostepy.NARZEDZIE])


def test_prosba_pada_raz_dla_wszystkich_zgod(brak, z_obrazu, monkeypatch):  # noqa: F811
    otwarte, wyslane = [], []
    monkeypatch.setattr(zm, "pokaz_w_aplikacji", lambda *zgody, naprawa=False: otwarte.extend(zgody))
    odp = _pros(zm.DOSTEPNOSC, wyslane, ktos=True)
    assert len(wyslane) == 1 and wyslane[0].endswith(KROK) and otwarte == [zm.DOSTEPNOSC]
    assert "Zrób teraz wszystko" in odp and "jest już w wątku" in odp
    for zgoda in MACA:
        _czysto(_pros(zgoda, wyslane, ktos=True, wlaczona=True))
    assert len(wyslane) == 1 and otwarte == [zm.DOSTEPNOSC]


def test_po_przeniesieniu_prosba_o_zgode_jest_od_nowa(brak, z_obrazu, monkeypatch):  # noqa: F811
    wyslane = []
    monkeypatch.setattr(zm, "pokaz_w_aplikacji", lambda _zgoda: None)
    _pros(zm.DOSTEPNOSC, wyslane)
    monkeypatch.delenv("OPENKAMIL_Z_OBRAZU_DYSKU")
    config.ustawienia.cache_clear()
    _pros(zm.DOSTEPNOSC, wyslane)
    assert len(wyslane) == 2 and KROK not in wyslane[1]


@pytest.mark.parametrize("ekran", [True, False])
def test_odmowa_w_trakcie_pracy(brak, z_obrazu, monkeypatch, ekran):  # noqa: F811
    monkeypatch.setattr(ne, "wlaczone", lambda: ekran)
    for p in (_praca(), _praca(pomocnik=True)):
        t = dostepy.po_odmowie(p, dostepy_mac.dostep(zm.KALENDARZ))
        assert KROK in t
        _czysto(t)


def test_kopia_z_obrazu_nie_pyta_macos_ani_nie_otwiera_ustawien(z_obrazu, monkeypatch):
    polecenia = []
    monkeypatch.setattr(
        zm.subprocess, "run", lambda cmd, **_k: polecenia.append(cmd) or subprocess.CompletedProcess(cmd, 0)
    )
    monkeypatch.setattr(zm, "popros_systemowo", lambda _z: pytest.fail("pytanie macOS"))
    for zgoda in MACA:
        dostepy_mac.dostep(zgoda).otworz((zgoda,), False, True)
    assert polecenia == [["/usr/bin/open", f"openkamil://zgoda?co={z}"] for z in MACA]


def test_link_z_wiadomosci_pokazuje_krok(brak, z_obrazu, monkeypatch):  # noqa: F811
    monkeypatch.setattr("openkamil.narzedzia._lokalny", lambda _r: True)
    monkeypatch.setattr(ne, "_dostepy", lambda: {zm.NAGRYWANIE: dostepy_mac.dostep(zm.NAGRYWANIE)})
    strona = ne.otworz_ustawienia_z_linku(SimpleNamespace(), co=zm.NAGRYWANIE, bilet=ne._BILET).body.decode()
    assert KROK in strona and "Otworzyłem" not in strona


@pytest.mark.skipif(sys.platform == "win32", reason="otwarcie z obrazu dysku i zgody macOS na foldery są tylko na Macu")
def test_foldery_i_kosz(z_obrazu, monkeypatch, tmp_path):
    folder = tmp_path / "Documents"
    t = dysk.opis_zgody([folder])
    assert t.endswith(KROK)
    _czysto(t)
    monkeypatch.setattr(dostepy, "komputer_wlasciciela", lambda _p: True)
    for en in (False, True):
        p = _praca()
        p.jezyk_karty = en
        for blad in (czekanie_na_system._odmowa(folder, p, ""), czekanie_na_system._czeka(folder, p, "", True)):
            assert KROK in str(blad) and (KROK in blad.dla_modelu or (en and EN in blad.dla_modelu))
            _czysto(str(blad))

    kosz = tmp_path / "Kosz"
    kosz.mkdir()
    plik = tmp_path / "a.txt"
    plik.write_text("a")

    def odmowa(*_a):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(dysk, "kosz", lambda: kosz)
    monkeypatch.setattr(dysk.os, "rename", odmowa)
    with pytest.raises(BladPamieci) as e:
        dysk.do_kosza(plik)
    assert str(e.value) == f"macOS nie wpuszcza OpenKamil do Kosza. {KROK}"
    assert plik.exists()


def test_przegladarka(z_obrazu, monkeypatch):
    (linia,) = npz._uwagi_uprawnien(
        {"uprawnienia": [{"strona": "meet.example.com", "co": "mikrofonu", "stan": "system_odmowil"}]}
    )
    assert KROK in linia
    _czysto(linia)

    def odmowa(*_a, **_k):
        raise PermissionError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(Path, "read_text", odmowa)
    with pytest.raises(BladPrzegladarki) as e:
        wlasna.WlasnaPrzegladarka(wlasna.program("moj-chrome"))._adres()
    assert KROK in str(e.value)
    _czysto(str(e.value))


def test_te_same_slowa_w_oknie_i_na_ekranach():
    aplikacja = (REPO / "desktop/teksty-aplikacji.js").read_text(encoding="utf-8")
    ekrany = [(REPO / f"web/aplikacja/src/i18n/{j}/dostepMaca.ts").read_text(encoding="utf-8") for j in ("pl", "en")]
    assert aplikacja.count(f"przenies: '{KROK}'") == 1 and aplikacja.count(f"przenies: '{EN}'") == 1
    assert f"przenies: '{KROK}'" in ekrany[0] and f"przenies: '{EN}'" in ekrany[1]
