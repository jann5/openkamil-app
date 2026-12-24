"""Teams daje link do pliku na chwilę: Kamil bierze plik od razu, a gdy go nie ma, wie, o który poprosić."""

import io
import stat
import time
import urllib.error

import pytest

from openkamil import config, pliki_rozmowy, przechowywanie
from openkamil.kanaly import pamiec_plikow, teams
from openkamil.pamiec import BladPamieci, Gdzie

from .atrapa_teams import aktywnosc, plik_od
from .test_pliki_rozmowy import DAWNE, NOWE, linia, podglad
from .test_teams_pliki import Teams, t  # noqa: F401  (fixture)

NIE_MAM = "Wcześniejsze pliki w rozmowie, których nie mam: "


def kopie():
    k = config.ustawienia().katalog_danych / pamiec_plikow.FOLDER / "teams-emulator.kopie"
    return list(k.iterdir()) if k.is_dir() else []


def przyslij(t, nr, nazwa, tresc=b"w"):  # noqa: F811
    t.wyslij(aktywnosc(t.atrapa, nr, "", attachments=[plik_od(t.atrapa, nazwa, tresc)]))


@pytest.fixture
def pozniej(monkeypatch):
    """Przesuwa zegar: linki z Teams już nie działają."""

    def przesun(t, godziny: float):  # noqa: F811
        t.atrapa.pliki.clear()
        teraz = time.time() + godziny * 3600
        monkeypatch.setattr(time, "time", lambda: teraz)

    return przesun


def test_wczorajszy_plik_jest_pod_reka_takze_po_restarcie(t, tmp_path, pozniej):  # noqa: F811
    przyslij(t, "1001", "wydatki.csv")
    (kopia,) = kopie()
    assert stat.S_IMODE(kopia.stat().st_mode) == 0o600 and stat.S_IMODE(kopia.parent.stat().st_mode) == 0o700
    pozniej(t, 30)
    nowy, w = Teams(t.atrapa, tmp_path), {}
    nowy.rozmowa.wykonawca = podglad(w)
    nowy.wyslij(
        aktywnosc(t.atrapa, "1002", "porównaj z wczorajszym", attachments=[plik_od(t.atrapa, "nowe.csv", b"n")])
    )
    assert w["pliki"] == {"nowe.csv": b"n", "wydatki.csv": b"w"}
    assert w["linie"][0] == NOWE + "nowe.csv" and "wydatki.csv (" in linia(w["linie"], DAWNE)


def test_plik_nie_do_pobrania_zostaje_na_liscie_z_data_i_dalszym_krokiem(t, pozniej):  # noqa: F811
    from openkamil.narzedzia import Praca, _plik_czytaj

    t.kanal.w_tle = lambda f: None  # aplikacja nie zdążyła go wziąć
    t.rozmowa.wykonawca = lambda z: "Gotowe."
    t.kanal.pobierz = lambda *a: (_ for _ in ()).throw(OSError("brak sieci"))
    przyslij(t, "1001", "wydatki.csv")
    dzien = time.strftime("%d.%m.%Y %H:%M")
    t.kanal.pobierz = teams._pobierz_http  # noqa: SLF001
    pozniej(t, 2)
    w: dict = {}

    def wykonawca(z):
        w["linie"], w["uwagi"] = pliki_rozmowy.linie(z.zalaczniki), z.uwagi
        p = Praca(kto="teams:x:y", gdzie=Gdzie(), wejscie=z.zalaczniki)
        w["lista"] = _plik_czytaj(p, {})
        with pytest.raises(BladPamieci) as e:
            _plik_czytaj(p, {"nazwa": "Wydatki.csv"})
        w["blad"] = str(e.value)
        return "Gotowe."

    t.rozmowa.wykonawca = wykonawca
    t.wyslij(aktywnosc(t.atrapa, "1002", "podsumuj wydatki"))
    opis = linia(w["linie"], NIE_MAM)
    assert "wydatki.csv (" in opis and dzien[:10] in opis and teams.LINK_WYGASL in opis
    for tekst in (opis, w["lista"], w["blad"]):
        assert "wydatki.csv" in tekst and pliki_rozmowy.POPROS in tekst
    assert w["uwagi"] == ()  # człowiek nie dostaje uwagi o dawnym pliku przy każdej prośbie


def test_wygaslego_linku_nie_probuje_przy_kazdej_prosbie(t, pozniej):  # noqa: F811
    przyslij(t, "1001", "wydatki.csv")
    for k in kopie():
        k.unlink()
    pozniej(t, 2)
    proby = []

    def pobierz(adres, limit, emulator):
        proby.append(adres)
        raise PermissionError

    t.kanal.pobierz = pobierz
    for nr in ("1002", "1003"):
        t.wyslij(aktywnosc(t.atrapa, nr, "cześć"))
    assert len(proby) == 1


def test_usunieta_wiadomosc_i_minony_tydzien_kasuja_kopie(t, pozniej):  # noqa: F811
    przyslij(t, "1001", "a.csv")
    przyslij(t, "1002", "b.csv")
    assert len(kopie()) == 2
    t.wyslij({**aktywnosc(t.atrapa, "1001", ""), "type": "messageDelete"})
    assert [k.read_bytes() for k in kopie()] == [b"w"]
    pozniej(t, 24 * 7 + 1)
    przechowywanie.porzadki(przenies=lambda m: True)
    assert kopie() == []


def test_odlaczenie_teams_kasuje_kopie_a_bez_opisu_nic_nie_zapisuje(t):  # noqa: F811
    przyslij(t, "1001", "a.csv")
    t.kanal.zalaczniki.zapisz_kopie("https://nieznany", b"x")
    assert len(kopie()) == 1
    pamiec_plikow.zapomnij_kanal("teams")
    assert kopie() == [] and t.kanal.zalaczniki.lista() == []


def test_najstarsze_kopie_ustepuja_nowym(t, monkeypatch):  # noqa: F811
    t.kanal.zalaczniki.kopie_razem = 5
    for nr, znak in enumerate((b"a", b"b", b"c")):
        przyslij(t, f"100{nr}", f"{nr}.csv", znak * 2)
    assert sorted(k.read_bytes() for k in kopie()) == [b"bb", b"cc"]
    monkeypatch.setattr(pamiec_plikow, "WOLNE_MIEJSCE", 1 << 62)
    przyslij(t, "1009", "9.csv", b"dd")
    assert b"dd" not in [k.read_bytes() for k in kopie()]


def test_z_kanalu_nic_nie_pobiera_na_zapas(t):  # noqa: F811
    a = aktywnosc(t.atrapa, "1001", "popatrz", rodzaj="channel", wzmianka=True)
    t.kanal.pobierz_od_razu({**a, "attachments": [plik_od(t.atrapa, "a.csv", b"w")]})
    assert kopie() == []


@pytest.mark.parametrize("kod", [401, 403, 404, 410])
def test_kod_wygaslego_linku(monkeypatch, kod):
    class Otwieracz:
        def open(self, req, timeout):  # noqa: ARG002
            raise urllib.error.HTTPError(req.full_url, kod, "", {}, io.BytesIO())

    monkeypatch.setattr(teams.urllib.request, "build_opener", lambda *a: Otwieracz())
    with pytest.raises(PermissionError):
        teams._pobierz_http("https://firma.sharepoint.com/x", 10)  # noqa: SLF001
