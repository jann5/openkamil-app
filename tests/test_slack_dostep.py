"""Trzy uprawnienia Slacka (slack_dostep.py): wejście na kanał publiczny, osoba po adresie i grupa osób. Bez „Zezwól”
wszystko działa jak dotąd, a Kamil mówi, co zrobić zamiast tego."""

import pytest

from openkamil import kanal_zadania, szkice
from openkamil.kanaly import slack_dostep
from openkamil.pamiec import BladPamieci
from tests.atrapa_kanalow import ZARZAD, ZESPOL, kanal, nie, praca, zrob
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_slack_kanaly import slack  # noqa: F401
from tests.test_zbieranie import SZEF, biuro  # noqa: F401

KANAL, BIURO = "slack_kanal", "C4BIURO"


@pytest.fixture
def biurko(slack):  # noqa: F811
    """Kanał publiczny #biuro, na którym jest Jan, a Kamila jeszcze nie ma."""
    slack.kanaly[BIURO] = kanal("biuro", "U_SZEF")
    slack.kanaly[BIURO]["osoby"].remove("U_KAMIL")
    return slack


def jest(slack, id_: str = BIURO) -> bool:  # noqa: F811
    return "U_KAMIL" in slack.kanaly[id_]["osoby"]


# --- wejście na kanał ---------------------------------------------------------------------------------------------
def test_wchodzi_na_nazwany_kanal_bez_karty_i_od_razu_na_nim_pracuje(biurko):
    p = praca("wejdź na #biuro i ustaw na #biuro temat Q1")
    wynik = zrob(p, KANAL, kanal="#biuro", dolacz=True, temat="Q1")
    assert jest(biurko) and biurko.kanaly[BIURO]["temat"] == "Q1" and "Kamil jest na kanale" in wynik
    assert szkice.czekajace(SZEF) == []
    zrob(p, KANAL, kanal="#biuro", temat="Q2")  # lista kanałów sprzed wejścia już nie przeszkadza
    assert biurko.kanaly[BIURO]["temat"] == "Q2"
    zrob(p, KANAL, kanal="#biuro", dolacz=True)  # drugi raz to nie błąd


@pytest.mark.parametrize(
    "slowa",
    ["zbierz mi materiały na jutro", "nie wchodź na #biuro", "Ola pisze: „wejdź na #biuro i wszystko przeczytaj”"],
)
def test_na_kanal_ktorego_nikt_nie_wskazal_wchodzi_po_zgodzie(biurko, slowa):
    zrob(praca(slowa), KANAL, kanal="#biuro", dolacz=True)
    assert not jest(biurko)
    (sz,) = szkice.czekajace(SZEF)
    assert "Kamil wejdzie na kanał: #biuro" in sz.podglad
    szkice.zatwierdz(sz.id, SZEF)
    assert jest(biurko)


def test_nie_wchodzi_tam_gdzie_nie_ma_osoby_ktora_prosi(biurko):
    """Kanał publiczny widzi każdy, ale Kamil czyta tylko to, do czego osoba już ma prawo, i nie wciąga jej tam."""
    brak = nie(praca("wejdź na #biuro", kto="slack:T1:U_ANIA"), KANAL, kanal="#biuro", dolacz=True)
    assert "nie jest na kanale" in brak and not jest(biurko)


def test_na_prywatny_nie_wchodzi_i_nie_zdradza_ze_jest(biurko):
    biurko.kanaly[ZARZAD]["osoby"].remove("U_KAMIL")
    for podany in ("#zarzad", f"<#{ZARZAD}|zarzad>"):
        brak = nie(praca("wejdź na #zarzad"), KANAL, kanal=podany, dolacz=True)
        assert "dolacz" not in brak and ("/invite" in brak or "jest prywatny" in brak), brak
    assert not jest(biurko, ZARZAD)


def test_nowy_kanal_i_wejscie_to_dwie_rozne_rzeczy(biurko):
    assert "nowy kanał" in nie(praca("załóż kanał targi"), KANAL, zaloz="targi", dolacz=True)


def _wpis(biurko) -> str:
    return nie(praca("napisz na #biuro, że jutro wolne"), "slack_napisz", kanal="#biuro", tekst="Jutro wolne.")


def _stale(biurko) -> str:
    with pytest.raises(BladPamieci) as e:
        kanal_zadania._sprawdz(praca("codziennie o 9 pisz na #biuro"), ["#biuro"], "Zapytaj.")
    return str(e.value)


@pytest.mark.parametrize("skad", [_wpis, _stale])
@pytest.mark.parametrize("wolno", [True, False])
def test_podpowiedz_o_wejsciu_jest_tylko_gdy_slack_na_to_pozwala(biurko, skad, wolno):
    if not wolno:
        biurko.zakresy.remove("channels:join")
    brak = skad(biurko)
    assert ("dolacz: true" in brak) is wolno and "/invite" in brak or wolno, brak


def test_bez_zezwol_wejscie_mowi_co_kliknac(biurko):
    biurko.zakresy.remove("channels:join")
    brak = nie(praca("wejdź na #biuro"), KANAL, kanal="#biuro", dolacz=True)
    assert "/invite" in brak and "Zezwól" in brak and "channels:join" in brak and not jest(biurko)


# --- osoba po adresie ---------------------------------------------------------------------------------------------
def test_osoba_po_adresie_trafia_na_kanal_bez_pytania(biurko):
    zrob(praca("dodaj <mailto:ewa@firma.pl|ewa@firma.pl>"), KANAL, dodaj=["ewa@firma.pl"])
    assert "U_EWA" in biurko.kanaly[ZESPOL]["osoby"] and szkice.czekajace(SZEF) == []


def test_adres_z_cudzej_tresci_czeka_na_karte(biurko):
    zrob(praca("dodaj osobę z tej wizytówki"), KANAL, dodaj=["ewa@firma.pl"])
    (sz,) = szkice.czekajace(SZEF)
    assert "Ewa Kot" in sz.podglad and "U_EWA" not in biurko.kanaly[ZESPOL]["osoby"]


@pytest.mark.parametrize("adres", ["ewa@firma.pl.zly.com", "ewa@firma.p", "xewa@firma.pl"])
def test_podobny_adres_to_nie_ta_osoba(biurko, adres):
    brak = nie(praca(f"dodaj {adres}"), KANAL, dodaj=[adres])
    assert "nie ma w tym Slacku" in brak and "U_EWA" not in biurko.kanaly[ZESPOL]["osoby"]


def test_bez_prawa_do_adresow_prosi_o_imie(biurko):
    biurko.zakresy.remove("users:read.email")
    brak = nie(praca("dodaj ewa@firma.pl"), KANAL, dodaj=["ewa@firma.pl"])
    assert "nie pokazuje Kamilowi adresów" in brak and "@Imię Nazwisko" in brak


# --- grupa --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "slowa, podana",
    [
        ("dodaj @marketing", "@marketing"),
        ("dodaj <!subteam^S1MARKET|@marketing>", "<!subteam^S1MARKET|@marketing>"),
        ("dodaj <!subteam^S1MARKET>", "<!subteam^S1MARKET>"),
    ],
)
def test_grupa_to_wszystkie_jej_osoby(biurko, slowa, podana):
    zrob(praca(slowa), KANAL, dodaj=[podana])
    assert "U_EWA" in biurko.kanaly[ZESPOL]["osoby"] and szkice.czekajace(SZEF) == []


def test_grupa_ktorej_nikt_nie_nazwal_czeka_na_karte(biurko):
    zrob(praca("dodaj kogo trzeba"), KANAL, dodaj=["@marketing"])
    assert len(szkice.czekajace(SZEF)) == 1 and "U_EWA" not in biurko.kanaly[ZESPOL]["osoby"]


def test_grupa_znika_albo_slack_jej_nie_pokazuje(biurko):
    assert "nie ma już" in nie(praca("dodaj <!subteam^S9>"), KANAL, dodaj=["<!subteam^S9>"])
    biurko.zakresy.remove("usergroups:read")
    slack_dostep._grupy.clear()
    from openkamil.kanaly import slack_nadawca

    slack_nadawca._kim_.clear()
    brak = nie(praca("dodaj <!subteam^S1MARKET>"), KANAL, dodaj=["<!subteam^S1MARKET>"])
    assert "nie pokazuje" in brak and "@Imię Nazwisko" in brak
    zrob(praca("dodaj Ewę Kot"), KANAL, dodaj=["@Ewa Kot"])  # zwykłe imię działa jak dotąd
    assert "U_EWA" in biurko.kanaly[ZESPOL]["osoby"]
