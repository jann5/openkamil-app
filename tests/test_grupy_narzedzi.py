"""Każde narzędzie ma jawnie podaną grupę, a zawężony specjalista nie sięga poza swoje aplikacje. Dane fikcyjne."""

from types import SimpleNamespace

import pytest

from openkamil import grupy_narzedzi, narzedzia, nieobecnosc, nowa_osoba, o_kliencie, specjalisci
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.specjalisci import Widok

NAZWY = sorted({n.nazwa for n in narzedzia.NARZEDZIA} - {"plik_dopisz"})  # to narzędzie próbne z conftest.py
OLA = Gdzie("slack:T1:UOLA", "slack:T1", autor="UOLA")
WATEK = Miejsce("slack", "T1", "C1", "1.1")
SLACK = (
    "slack_napisz rozmowa_szukaj rozmowa_cala ustalenia_z_rozmowy kanal_odpowiedz kanal_wiedza kanal_wiedza_wlacz "
    "nowa_osoba_wyslij lista_przypominaj tablica_stan tablica_wystaw tablica_zamknij zbierz_odpowiedzi zbieranie_stan "
    "zbieranie_zakoncz zastepstwo_sprawy zastepstwo_przekaz slack_kanal slack_kanal_pokaz zadanie_przydziel "
    "zadanie_stan"
).split()


def praca(aplikacje, kto=True):
    p = narzedzia.Praca(OLA, kto=OLA.osoba, miejsce=WATEK)
    x = Widok(1, "zespol", "slack:T1", "Księgowość", aplikacje=aplikacje) if kto else None
    p.udzial = SimpleNamespace(kto=x, spis=(), oddanie=None)
    return p


def powod(p, nazwa):
    return specjalisci.niedostepne(p, SimpleNamespace(nazwa=nazwa))


def test_kazde_narzedzie_ma_podana_grupe():
    brak = [n for n in NAZWY if grupy_narzedzi.grupa(n) == grupy_narzedzi.NIEZNANA]
    assert not brak, (
        f"Narzędzia bez grupy: {', '.join(brak)}. Dopisz każde w src/openkamil/grupy_narzedzi.py do NARZEDZIA: do grupy "
        "aplikacji, z której czyta albo w której coś robi, albo do DLA_KAZDEGO, gdy ma je mieć każdy specjalista."
    )


def test_spis_grup_nie_ma_powtorek_ani_narzedzi_ktorych_nie_ma():
    spis = [n for nazwy in grupy_narzedzi.NARZEDZIA.values() for n in nazwy.split()]
    assert len(spis) == len(set(spis)), "to samo narzędzie stoi w dwóch grupach"
    assert not set(spis) - set(NAZWY), "tych narzędzi już nie ma: usuń je z grupy_narzedzi.py"
    assert set(grupy_narzedzi.NARZEDZIA) == {*grupy_narzedzi.GRUPY, grupy_narzedzi.DLA_KAZDEGO}


@pytest.mark.parametrize("nazwa", SLACK)
def test_specjalista_od_poczty_nie_czyta_komunikatorow_i_nie_pisze_na_kanalach(nazwa):
    assert nazwa in NAZWY
    p = praca(("poczta",))
    assert "specjalista_oddaj" in powod(p, nazwa) and "ma też korzystać z" in powod(p, nazwa)
    assert powod(praca(("rozmowy",)), nazwa) is None


def test_specjalista_od_poczty_ma_poczte_odpowiedz_w_watku_i_droge_dalej():
    p = praca(("poczta",))
    for n in "poczta_szukaj skrzynka_zgoda plik_wyslij postep pytania_zadaj pamiec_szukaj lista_czytaj".split():
        assert powod(p, n) is None, n
    assert powod(p, "specjalista_oddaj") is None and powod(p, "specjalista_zapisz") is None
    assert powod(praca(("rozmowy",)), "skrzynka_zgoda")


def test_bez_zawezenia_wszystko_jak_dotad():
    for p in (praca(None), praca(None, kto=False)):
        assert not [n for n in NAZWY if n != "specjalista_oddaj" and powod(p, n)]


def test_nieznanego_narzedzia_nie_dostaje_tylko_zawezony():
    assert powod(praca(("poczta",)), "calkiem_nowe") and powod(praca(None), "calkiem_nowe") is None


def test_podlaczona_aplikacja_ma_grupe_ze_swojego_numeru():
    from openkamil.aplikacje.narzedzia_aplikacji import SEP

    assert powod(praca(("trello",)), f"trello{SEP}karta") is None
    assert powod(praca(("poczta",)), f"trello{SEP}karta")


@pytest.mark.parametrize("modul", [o_kliencie, nieobecnosc, nowa_osoba])
def test_narzedzie_z_wielu_zrodel_pomija_te_spoza_aplikacji_specjalisty(modul):
    """„Co z klientem X?” u specjalisty od poczty nie zagląda do Slacka, ale mówi o tym i kto to zrobi."""

    def ktore(aplikacje):
        czytane = []
        zrodla = [
            modul.Zrodlo(nazwa, osobno=osobno, grupa="rozmowy" if nazwa == "Rozmowy z Kamilem" else "")
            for nazwa, _, osobno, *_ in modul.ZRODLA
        ]
        o_kliencie.uruchom_razem(
            [(lambda q, z: czytane.append(z.nazwa), z) for z in zrodla], SimpleNamespace(p=praca(aplikacje))
        )
        assert all(z.skonczone for z in zrodla)
        return set(czytane), {z.nazwa: z.uwagi for z in zrodla if z.uwagi}

    wszystkie, uwagi = ktore(None)
    assert wszystkie == {z[0] for z in modul.ZRODLA} and not uwagi
    czytane, uwagi = ktore(("poczta",))
    obce = {"Slack", "Teams", "Rozmowy z Kamilem", "Dysk", "Notatki"} & wszystkie
    assert czytane == wszystkie - obce and set(uwagi) == obce
    assert all("specjalista_oddaj" in u[0] for u in uwagi.values())


def test_co_z_klientem_nie_pokazuje_dawnych_rozmow_specjaliscie_od_poczty(monkeypatch):
    czytane = []
    slad = lambda nazwa: lambda q, z: czytane.append(nazwa)  # noqa: E731
    rozmowy = slad("Rozmowy z Kamilem")
    monkeypatch.setattr(o_kliencie, "_rozmowy", rozmowy)
    monkeypatch.setattr(
        o_kliencie,
        "ZRODLA",
        tuple((n, rozmowy if n == "Rozmowy z Kamilem" else slad(n), o, w) for n, _, o, w in o_kliencie.ZRODLA),
    )
    q = SimpleNamespace(p=praca(("poczta",)), prywatnie=True, takze_prywatne=False)
    w = o_kliencie.przejrzyj(q)
    assert set(czytane) == {"Pamięć i ustalenia", "Rozliczenie i następny krok", "Listy", "Poczta"}
    assert any(u.startswith("Rozmowy z Kamilem: nie sprawdzam") for u in w.uwagi)
