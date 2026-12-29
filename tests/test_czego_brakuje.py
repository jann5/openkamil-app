"""Zatwierdzona karta, a coś nie jest podłączone: człowiek czyta zdanie do siebie, w swoim języku, z jednym krokiem,
a karta czeka dalej. Po podłączeniu wystarczy kliknąć tę samą. Gdy nie wiadomo, czy coś wyszło, drugiej próby nie ma."""

import threading
from dataclasses import replace

import pytest

from openkamil import config, czego_brakuje, narzedzia, szkice
from openkamil.__main__ import migruj
from openkamil.kanaly import karty_tekstowe, teams
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie, NieWiadomo
from openkamil.poczta import konta
from openkamil.przegladarka import narzedzia_przegladarki
from openkamil.rozmowa.model import Miejsce

KTO = "slack:T1:U0WL"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="U0WL")
MODULY = sorted(czego_brakuje.BRAKI)
POLA = {"co": ("string", True, "co zrobić")}
DLA_MODELU = ("Jak włączyć", "człowiek", "narzedzia_szukaj", "wywołaj")


@pytest.fixture
def swiat(monkeypatch):
    """Jedno narzędzie z karty, które można odłączyć (`jest`) albo zepsuć (`blad`)."""
    config.ustawienia.cache_clear()
    migruj()
    s = type("Swiat", (), {"jest": True, "blad": None, "zrobione": []})()
    s.zrobione = []

    def zrob(_p, a):
        if s.blad is not None:
            raise s.blad
        s.zrobione.append(a["co"])
        return "gotowe"

    def modul(nazwa: str):
        def wlaczone() -> bool:
            return s.jest

        wlaczone.__module__ = nazwa
        n = narzedzia.Narzedzie(
            "probne_zrob", "x", POLA, zrob, wlaczone=wlaczone, podglad=lambda _p, _a: szkice.Podglad("Zrobić", "x")
        )
        monkeypatch.setattr(narzedzia, "NARZEDZIA", [n])

    s.modul = modul
    modul(MODULY[0])
    return s


def _karta(en: bool = False, kto: str = KTO) -> szkice.WidokSzkicu:
    tytul = "Send the list?" if en else "Wysłać listę?"
    return szkice.zapisz(
        GDZIE, kto, "probne_zrob", {"co": "raz"}, szkice.Podglad(tytul, "x"), Miejsce("slack", "T1", "C1", "1.1"), en=en
    )


@pytest.mark.parametrize("modul", MODULY)
@pytest.mark.parametrize("en", [False, True])
def test_kazdy_brak_mowi_do_czlowieka_a_karta_czeka(swiat, monkeypatch, modul, en):
    swiat.modul(modul)
    sz = _karta(en)
    swiat.jest = False
    r = szkice.zatwierdz(sz.id, KTO)
    assert not r.ok and r.brak and r.stan == szkice.CZEKA and szkice.szkic(sz.id).stan == szkice.CZEKA
    assert not any(x in r.tekst for x in DLA_MODELU), r.tekst
    if en:
        assert r.tekst.startswith("I haven’t done anything yet.") and "approve again" in r.tekst
        assert not set("ąćęłńóśźż") & set(r.tekst), r.tekst
    else:
        assert r.tekst.startswith("Jeszcze nic nie zrobiłem.") and "zatwierdź jeszcze raz" in r.tekst
    # Kamil dostaje te same dwa zdania, ze swoim wstępem.
    brak = czego_brakuje.BRAKI[modul]
    model = narzedzia._po_nazwie("probne_zrob") or narzedzia.NARZEDZIA[0]
    if modul == "openkamil.poczta.narzedzia_poczty":  # bez skrzynki Kamil robi pocztę w przeglądarce, nie prosi o nią
        # przeglądarkę Kamila daje aplikacja (na Macu także bez niej)
        monkeypatch.setattr(narzedzia_przegladarki, "w_aplikacji", lambda: True)
        assert "w swojej przeglądarce" in model.niedostepne() and str(brak.fakt) not in model.niedostepne()
    else:
        assert model.niedostepne() == brak.dla_modelu and str(brak.fakt) in model.niedostepne()
    swiat.jest = True
    assert szkice.zatwierdz(sz.id, KTO).ok and swiat.zrobione == ["raz"]
    assert not szkice.zatwierdz(sz.id, KTO).ok and swiat.zrobione == ["raz"]


def test_nie_wlasciciel_dowiaduje_sie_kogo_poprosic(swiat, monkeypatch):
    from openkamil import zgody

    monkeypatch.setattr(zgody, "_jest_wlascicielem", lambda kto: kto in (KTO, WLASCICIEL))
    swiat.modul("openkamil.bazy.narzedzia_baz")
    sz = _karta(kto="slack:T1:UANIA")
    swiat.jest = False
    tekst = szkice.zatwierdz(sz.id, "slack:T1:UANIA").tekst
    assert "tylko właściciel" in tekst and "Otwórz w aplikacji" not in tekst


def test_niepewny_wynik_nie_daje_drugiej_proby(swiat):
    sz = _karta()
    swiat.blad = NieWiadomo("zerwane połączenie")
    r = szkice.zatwierdz(sz.id, KTO)
    assert r.stan == szkice.BLAD and r.niepewne and not r.brak
    swiat.blad = None
    assert not szkice.zatwierdz(sz.id, KTO).ok and swiat.zrobione == []


def test_zwykly_blad_dalej_konczy_karte(swiat):
    sz = _karta()
    swiat.blad = BladPamieci("Nie ma takiego odbiorcy.")
    r = szkice.zatwierdz(sz.id, KTO)
    assert r.stan == szkice.BLAD and "Nie ma takiego odbiorcy" in r.tekst


@pytest.mark.parametrize(("rodzaj", "ma"), [("haslo", "zatwierdź jeszcze raz"), ("polaczenie", "")])
def test_skrzynka_bez_polaczenia_oddaje_karte(swiat, rodzaj, ma):
    sz = _karta()
    swiat.blad = konta.BladSkrzynki(rodzaj, "")
    r = szkice.zatwierdz(sz.id, KTO)
    assert r.brak and r.stan == szkice.CZEKA and ma in r.tekst and r.tekst.count("Jeszcze nic nie zrobiłem") == 1


def test_zlecenie_w_toku_dostaje_powod_dla_kamila(swiat):
    """`wroc=False`: wynik czyta model, więc karta nie wraca, a on dostaje swoją wersję."""
    sz = _karta()
    swiat.jest = False
    r = szkice.zatwierdz(sz.id, KTO, wroc=False)
    assert r.stan == szkice.BLAD and "Jak włączyć (robi to człowiek)" in r.tekst_dla_modelu
    assert "Jak włączyć" not in r.tekst


def test_dwa_kliki_naraz_wykonuja_raz(swiat):
    sz = _karta()
    swiat.jest = False
    szkice.zatwierdz(sz.id, KTO)
    swiat.jest = True
    wyniki = []
    t = [threading.Thread(target=lambda: wyniki.append(szkice.zatwierdz(sz.id, KTO).ok)) for _ in range(2)]
    [x.start() for x in t]
    [x.join() for x in t]
    assert sorted(wyniki) == [False, True] and swiat.zrobione == ["raz"]


def test_odlaczona_aplikacja_i_nieznane_dzialanie(swiat):
    sz = _karta()
    aplikacja = narzedzia.czego_brakuje_karcie(replace(sz, narzedzie="zadania__dodaj"))
    assert "Aplikacje i poczta" in str(aplikacja.krok)
    assert narzedzia.czego_brakuje_karcie(sz) is None
    assert narzedzia.czego_brakuje_karcie(replace(sz, narzedzie="dawne_dzialanie")) is None
    with pytest.raises(BladPamieci, match="nie ma już w tej wersji"):
        narzedzia.wykonaj_zatwierdzone(replace(sz, narzedzie="dawne_dzialanie"))


def test_karta_w_komunikatorze_wraca_z_przyciskami_i_miesci_sie(swiat):
    sz = szkice.zapisz(
        GDZIE,
        KTO,
        "probne_zrob",
        {"co": "raz"},
        szkice.Podglad("Wysłać?", "tekst " * 900),
        Miejsce("slack", "T1", "C1", "1.1"),
    )
    swiat.jest = False
    posrednie = []
    k = karty_tekstowe.klik(f"z:{sz.id}", KTO, None, posrednie.append, limit=1900)
    assert len(posrednie) == 1 and k.komunikat is None or not k.komunikat
    assert "⚠️ Jeszcze nic nie zrobiłem." in k.karta.tekst and len(k.karta.tekst) <= 1900
    assert [g.etykieta for g in k.karta.rzedy[0]] == ["Zatwierdź", "Odrzuć", "Popraw"]
    swiat.jest = True
    k = karty_tekstowe.klik(f"z:{sz.id}", KTO, None, posrednie.append, limit=1900)
    assert k.karta.rzedy == () and swiat.zrobione == ["raz"]


def test_teams_po_czasie_oddaje_przyciski(swiat, monkeypatch):
    sz = _karta()
    swiat.jest = False
    zmiany, start, koniec = [], threading.Event(), threading.Event()
    prawdziwe = szkice.zatwierdz

    def wolno(*a, **k):
        start.wait(5)
        return prawdziwe(*a, **k)

    class Kanal:
        def zmien_karte(self, rozmowa, nr, karta, opis=""):
            zmiany.append((rozmowa, nr, str(karta), opis))
            koniec.set()

    monkeypatch.setattr(szkice, "zatwierdz", wolno)
    monkeypatch.setattr(teams, "CZAS_ODPOWIEDZI_S", 0.02)
    monkeypatch.setattr(teams.zgoda, "karta", lambda _id: ("R1", "77"))
    assert teams._zatwierdz_na_czas(sz.id, KTO, Kanal()) is None  # Teams pokazuje „wykonuję”
    start.set()
    assert koniec.wait(5)
    [(rozmowa, nr, karta, opis)] = zmiany
    assert (rozmowa, nr) == ("R1", "77") and "Jeszcze nic nie zrobiłem" in opis
    assert opis.split(".")[0] in karta and "Zatwierdź" in karta


def test_aplikacja_widzi_brak_przed_kliknieciem(swiat):
    from openkamil.ai.api import _szkic_api

    sz, en = _karta(), _karta(en=True)
    assert _szkic_api(sz).brak is None
    swiat.jest = False
    assert _szkic_api(sz).brak == str(czego_brakuje.BRAKI[MODULY[0]].dla_czlowieka())
    assert "OpenKamil" in _szkic_api(en).brak and "Otwórz" not in _szkic_api(en).brak
    szkice.odrzuc(sz.id, KTO)
    assert _szkic_api(szkice.szkic(sz.id)).brak is None
