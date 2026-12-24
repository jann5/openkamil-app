"""Stałe zadanie z wynikiem na maila: kilka skrzynek i nazwa własnego specjalisty. Bez serwera i bez sieci."""

from dataclasses import replace

import pytest

from openkamil import narzedzia, specjalisci
from openkamil.pamiec import WLASCICIEL, Gdzie
from openkamil.poczta import konta, ktora, narzedzia_poczty, smtp
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import zgody_rutyn
from tests.test_poczta_wysylka import konto
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_poczta import ANIA, praca, zaloz, zegar  # noqa: F401

PIERWSZA, DRUGA = "jan@firma-a.pl", "jan@firma-b.pl"
M = Miejsce("slack", "T1", "D1", "")


@pytest.fixture
def poczta(zegar, monkeypatch):  # noqa: F811, ARG001
    wyslane = []

    def wyslij(k, m):
        wyslane.append((k.adres, str(m["To"]), m.get_body(("plain",)).get_content()))
        return [str(m["To"])]

    monkeypatch.setattr(smtp, "wyslij", wyslij)
    monkeypatch.setattr(narzedzia_poczty, "_zapisz_w_wyslanych", lambda *_: "", raising=False)
    return wyslane


def _konto(adres):
    return replace(konto(), adres=adres, login=adres)


@pytest.mark.parametrize("ile", [1, 2])
def test_wynik_wychodzi_takze_przy_dwoch_skrzynkach(poczta, ile):
    konta.dodaj(_konto(PIERWSZA), "x")
    wynik, blad = zaloz("codziennie o 9 wysyłaj mi raport na maila", tresc="raport", nazwa="raport")
    assert not blad, wynik
    if ile == 2:
        konta.dodaj(_konto(DRUGA), "x")
    cel = zgody_rutyn.cel_wysylki(1, object(), M, "Trzy faktury.", (), set())
    assert cel.ok, cel.tekst
    assert [(a, b) for a, b, _ in poczta] == [(PIERWSZA, PIERWSZA)]


def test_wynik_do_siebie_idzie_z_tej_skrzynki_na_ktora_ma_dojsc():
    konta.dodaj(_konto(PIERWSZA), "x")
    konta.dodaj(_konto(DRUGA), "x")
    assert ktora.dla_wyniku([DRUGA]).adres == DRUGA
    assert ktora.dla_wyniku([PIERWSZA, DRUGA]).adres == PIERWSZA
    assert ktora.dla_wyniku(["klient@example.com"]).adres == PIERWSZA


def test_mail_nie_niesie_nazwy_wlasnego_specjalisty(poczta):
    konta.dodaj(_konto(PIERWSZA), "x")
    p = praca("codziennie o 9 wysyłaj mi raport na maila")
    p.gdzie = Gdzie(WLASCICIEL, "slack:T1", autor=ANIA.rsplit(":", 1)[-1], prywatna=True)
    n = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "specjalista_zapisz")
    n.wykonaj(p, {"nazwa": "Rozwód", "rola": "sprawy domowe"})
    assert specjalisci.widoczni(p.gdzie, M)
    zaloz("codziennie o 9 wysyłaj mi raport na maila", tresc="Rozwód: raport", nazwa="raport")
    cel = zgody_rutyn.cel_wysylki(
        1, object(), M, "**Rozwód:** Trzy faktury.\n\n**Rozwód:**\n- termin w piątek", (), set()
    )
    assert cel.ok, cel.tekst
    assert "Rozwód" not in poczta[0][2] and "termin w piątek" in poczta[0][2] and "Trzy faktury." in poczta[0][2]


def test_puste_miejsce_w_mailu_do_klienta_czeka_na_karcie_a_do_siebie_idzie(poczta):
    konta.dodaj(_konto(PIERWSZA), "x")
    klient = "klient@example.com"
    zaloz(f"codziennie o 9 wysyłaj raport na {klient}", tresc="raport", nazwa="raport", do=klient)
    zaloz("codziennie o 9 wysyłaj mi wzór na maila", tresc="wzór", nazwa="wzór")
    pusty = "Dzień dobry [imię], trzy sprawy na dziś."
    cel = zgody_rutyn.cel_wysylki(1, object(), M, pusty, (), set())
    assert poczta == [] and len(cel.szkice) == 1
    assert f"maila na {klient} nie wysyłam sam, bo w treści zostały puste miejsca: [imię]." in cel.tekst
    assert zgody_rutyn.cel_wysylki(2, object(), M, pusty, (), set()).szkice == ()
    assert [b for _, b, _ in poczta] == [PIERWSZA]
    assert zgody_rutyn.cel_wysylki(1, object(), M, "Dzień dobry, trzy sprawy na dziś.", (), set()).szkice == ()
    assert [b for _, b, _ in poczta] == [PIERWSZA, klient]
