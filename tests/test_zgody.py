"""Model zgód: kiedy Kamil pyta, a kiedy działa sam."""

from datetime import UTC, datetime, timedelta

import pytest

from openkamil import config, zgody
from openkamil.__main__ import migruj
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.zgody import (
    BEZ_PYTANIA,
    COFNIJ,
    MAIL,
    PYTA,
    SLACK_DM,
    SLACK_WPIS,
    STALA,
    ZAWSZE_PYTA,
    BladZgody,
    Dzialanie,
    Przycisk,
    Slowa,
)

JAN = "slack:T1:UJAN"
OLA = "slack:T1:UOLA"
KLIENT = "kowalski@hurtownia-demo.pl"


@pytest.fixture(autouse=True)
def baza():
    config.ustawienia.cache_clear()
    migruj()
    zgody.dodaj_wlasny_adres(JAN, "jan@firma-demo.pl", "skrzynka")


def mail(do=(KLIENT,), tresc="Raport dzienny: 12 nowych zgłoszeń.", kto=JAN, **kw):
    return Dzialanie(kto, MAIL, tuple(do), tresc, tytul="Raport", **kw)


# --- rozpoznawanie słów -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tekst",
    [
        "wysyłaj bez pytania",
        "Wyślij to Kowalskiemu, i następne też bez pytania.",
        "nie pytaj mnie o to",
        "Już nie musisz mnie pytać, wysyłaj",
        "przestań pytać o raport",
        "masz stałą zgodę na te maile",
    ],
)
def test_zgoda_stala_w_slowach(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is not None and z.intencja == STALA


@pytest.mark.parametrize(
    "tekst",
    [
        "od teraz pytaj mnie przed wysłaniem",
        "nie wysyłaj bez pytania",
        "nic bez pytania!",
        "jednak pytaj",
        "cofam zgodę na maile",
    ],
)
def test_cofniecie_w_slowach(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is not None and z.intencja == COFNIJ


@pytest.mark.parametrize(
    "tekst",
    ["wyślij raport do Kowalskiego", "zapytaj Kowalskiego o cenę", "czy mogę wysłać bez załącznika?", "ok"],
)
def test_zwykle_slowa_to_nie_zgoda(tekst):
    assert zgody.rozpoznaj(tekst) is None


def test_rodzaj_w_slowach_zaweza():
    assert zgody.rozpoznaj("maile wysyłaj bez pytania").rodzaje == {MAIL}
    assert zgody.rozpoznaj("wysyłaj bez pytania").rodzaje == frozenset()


# --- ocena ryzyka bez zgody -------------------------------------------------------------------------------------------
def test_bez_pytania_odczyt_notatka_plik():
    for r in (zgody.ODCZYT, zgody.PAMIEC, zgody.PLIK):
        assert zgody.ocen(Dzialanie(JAN, r)).sam


def test_do_siebie_bez_pytania_mail_i_dm():
    assert zgody.ocen(mail(do=("jan@firma-demo.pl",))).poziom == BEZ_PYTANIA
    assert zgody.ocen(Dzialanie(JAN, SLACK_DM, (JAN,), "raport")).sam


def test_pierwszy_kontakt_z_zewnatrz_pyta():
    d = zgody.ocen(mail())
    assert not d.sam and d.poziom == PYTA and "kowalski@hurtownia-demo.pl" in d.powod


def test_cena_i_wielu_odbiorcow_pyta():
    d = zgody.ocen(mail(do=(KLIENT, "nowak@demo.pl"), tresc="Oferta: 13 000,00 zł netto"))
    assert not d.sam and "2 odbiorców" in d.powod and "ofertę" in d.powod and "kwoty" in d.powod


def test_platnosc_i_usuwanie_zawsze_pytaja():
    for r in (zgody.PLATNOSC, zgody.USUN):
        assert zgody.ocen(Dzialanie(JAN, r, (JAN,))).poziom == ZAWSZE_PYTA
        with pytest.raises(BladZgody):
            zgody.udziel(Dzialanie(JAN, r, (JAN,)), Przycisk(JAN))


# --- zgoda stała ------------------------------------------------------------------------------------------------------
def test_wysylaj_bez_pytania_potem_bez_karty():
    z = zgody.udziel(mail(), Slowa(JAN, f"Wyślij raport do {KLIENT}, dalej wysyłaj bez pytania"))
    assert z.zrodlo == "slowa" and z.odbiorcy == ("mail:kowalski@hurtownia-demo.pl",)
    d = zgody.ocen(mail(tresc="Raport dzienny: 9 nowych zgłoszeń."))
    assert d.sam and d.zgoda == z.id


def test_nowy_odbiorca_spoza_zgody_zawsze_pyta():
    zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    d = zgody.ocen(mail(do=(KLIENT, "nowak@demo.pl")))
    assert d.poziom == ZAWSZE_PYTA and "nowak@demo.pl" in d.powod


def test_tresc_inna_niz_zgoda_zawsze_pyta():
    zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    d = zgody.ocen(mail(tresc="Raport dzienny. Przy okazji oferta: 13 000,00 zł netto"))
    assert d.poziom == ZAWSZE_PYTA and "ofertę" in d.powod


def test_raport_z_kwotami_przy_zgodzie_nie_pyta_codziennie():
    """Raport sprzedaży ma kwoty codziennie; pytać trzeba dopiero, gdy pojawi się oferta albo umowa."""
    zgody.udziel(mail(tresc="Raport sprzedaży"), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    assert zgody.ocen(mail(tresc="Sprzedaż: 49 915,00 zł (+1,5%), nowe zamówienia: 12")).sam
    assert not zgody.ocen(mail(tresc="Sprzedaż 49 915,00 zł. W załączniku umowa do podpisu.")).sam


@pytest.mark.parametrize(
    ("tekst", "klasy"),
    [
        ("Proponujemy rabat 10% dla stałego klienta", {"oferta", "kwota"}),
        ("PESEL 85010112345", {"dane_osobowe"}),
        ("Gwarantujemy dostawę do 15.12", {"obietnica"}),
        ("Raport: 12 zgłoszeń, 3 zamknięte", set()),
    ],
)
def test_klasy_tresci(tekst, klasy):
    assert zgody.klasy_tresci(tekst) == klasy


def test_zgoda_nie_przechodzi_na_inny_rodzaj_ani_osobe():
    zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    assert not zgody.ocen(Dzialanie(JAN, SLACK_WPIS, ("slack:T1:C9",), "raport")).sam
    assert not zgody.ocen(mail(kto=OLA)).sam


def test_zgoda_ze_slow_tylko_dla_odbiorcow_z_tych_slow():
    with pytest.raises(BladZgody, match="spoza słów"):
        zgody.udziel(mail(), Slowa(JAN, "Wyślij Kowalskiemu raport, dalej wysyłaj bez pytania"))
    assert zgody.spoza_slow(mail(), Slowa(JAN, "wysyłaj bez pytania")) == (f"mail:{KLIENT}",)
    s = Slowa(JAN, "tutaj wrzucaj bez pytania", "slack:T1:C1")
    assert zgody.udziel(Dzialanie(JAN, SLACK_WPIS, ("slack:T1:C1",)), s).odbiorcy == ("slack:T1:C1",)


def test_cudze_slowa_nie_daja_zgody():
    with pytest.raises(BladZgody):
        zgody.udziel(mail(), Slowa(OLA, "wysyłaj bez pytania"))


def test_bez_slow_zgody_nie_ma_zgody():
    """Model nie wystawi sobie zgody: bez rozpoznanych słów osoby albo przycisku zapis się nie uda."""
    for tekst in ("wyślij raport do Kowalskiego", "nie wysyłaj bez pytania"):
        with pytest.raises(BladZgody):
            zgody.udziel(mail(), Slowa(JAN, tekst))
    with pytest.raises(BladZgody):
        zgody.udziel(mail(), "wysyłaj bez pytania")  # type: ignore[arg-type]
    assert zgody.lista(JAN) == []


def test_rodzaj_w_slowach_musi_pasowac():
    with pytest.raises(BladZgody):
        zgody.udziel(Dzialanie(JAN, SLACK_WPIS, ("slack:T1:C9",)), Slowa(JAN, "maile wysyłaj bez pytania"))


def test_przycisk_osoby_albo_wlasciciela():
    with pytest.raises(BladZgody):
        zgody.udziel(mail(), Przycisk(OLA))
    assert zgody.udziel(mail(), Przycisk(OLA, wlasciciel=True)).zrodlo == "przycisk"


def test_ta_sama_zgoda_nie_dubluje_sie():
    a = zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    b = zgody.udziel(mail(), Przycisk(JAN))
    assert a.id == b.id and len(zgody.lista(JAN)) == 1


def test_zgoda_wygasa():
    zgody.udziel(mail(), Przycisk(JAN), wazna_do=datetime.now(UTC) + timedelta(seconds=-1))
    assert not zgody.ocen(mail()).sam


# --- cofanie ----------------------------------------------------------------------------------------------------------
def test_cofniecie_przyciskiem_dziala_od_razu():
    z = zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    assert zgody.ocen(mail()).sam
    assert not zgody.cofnij(z.id, OLA)  # cudza osoba nie cofa
    assert zgody.cofnij(z.id, JAN)
    assert not zgody.ocen(mail()).sam
    assert zgody.lista(JAN) == [] and zgody.lista(JAN, z_cofnietymi=True)[0].cofnieto


def test_cofniecie_slowami_tylko_wymieniony_rodzaj():
    zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    zgody.udziel(Dzialanie(JAN, SLACK_WPIS, ("slack:T1:C9",)), Przycisk(JAN))
    cofniete = zgody.cofnij_slowami(Slowa(JAN, "maile od teraz pytaj mnie przed wysłaniem"))
    assert [z.rodzaj for z in cofniete] == [MAIL]
    assert [z.rodzaj for z in zgody.lista(JAN)] == [SLACK_WPIS]
    assert zgody.cofnij_slowami(Slowa(JAN, "od teraz pytaj mnie")) and zgody.lista(JAN) == []


def test_slowa_innej_osoby_nie_cofaja():
    zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    assert zgody.cofnij_slowami(Slowa(OLA, "od teraz pytaj mnie")) == []
    assert zgody.ocen(mail()).sam


# --- rutyny -----------------------------------------------------------------------------------------------------------
def test_rutyna_zalozona_slowami_to_zgoda_tylko_dla_powiedzianych_odbiorcow():
    s = Slowa(JAN, f"codziennie o 9 wysyłaj raport na maila mi i do {KLIENT}", "slack:T1:C1")
    z = zgody.dla_rutyny(7, s, MAIL, ["jan@firma-demo.pl", KLIENT, "obcy@spam.pl"], "Raport dzienny")
    assert set(z.odbiorcy) == {"mail:jan@firma-demo.pl", f"mail:{KLIENT}"} and z.rutyna == "7"
    assert zgody.ocen(mail(rutyna=7)).sam
    assert not zgody.ocen(mail(rutyna=8)).sam  # zgoda rutyny 7 nie działa w innej rutynie
    assert zgody.ocen(mail(do=("obcy@spam.pl",), rutyna=7)).poziom == ZAWSZE_PYTA
    assert zgody.cofnij_rutyne(7) == 1 and not zgody.ocen(mail(rutyna=7)).sam


def test_rutyna_na_tym_kanale():
    s = Slowa(JAN, "co piątek o 15 wrzucaj tutaj raport sprzedaży", "slack:T1:C1")
    assert zgody.dla_rutyny("r1", s, SLACK_WPIS, ["slack:T1:C1"]).odbiorcy == ("slack:T1:C1",)
    assert zgody.dla_rutyny("r2", s, SLACK_WPIS, ["slack:T1:C2"]) is None


def test_slowa_z_pracy():
    from openkamil import narzedzia

    _, p = narzedzia.otworz(Gdzie(), kto=JAN, miejsce=Miejsce("slack", "T1", "C1", "1.1"), slowa=("tak", "wcześniej"))
    s = Slowa.z_pracy(p)
    assert (s.kto, s.tekst, s.rozmowa) == (JAN, "tak", "slack:T1:C1")


def test_potwierdzenie_jednym_zdaniem():
    s = Slowa(JAN, "codziennie o 9 wysyłaj mi raport na maila")
    z = zgody.dla_rutyny(1, s, MAIL, ["jan@firma-demo.pl"])
    t = zgody.potwierdzenie(z, "codziennie o 9:00", "raport")
    assert t.startswith("Codziennie o 9:00 wyślę Ci raport na maila bez pytania.")
    assert "od teraz pytaj mnie" in t


# --- ślad -------------------------------------------------------------------------------------------------------------
def test_slad_i_podsumowanie():
    z = zgody.udziel(mail(), Slowa(JAN, f"do {KLIENT} wysyłaj bez pytania"))
    for _ in range(3):
        d = mail()
        zgody.zapisz_slad(d, zgody.ocen(d), wynik="wysłane", szkic=None)
    d = Dzialanie(JAN, SLACK_DM, (JAN,), "raport")
    zgody.zapisz_slad(d, zgody.ocen(d))
    zgody.zapisz_slad(mail(do=("nowy@demo.pl",)), zgody.ocen(mail(do=("nowy@demo.pl",))))  # z kartą: bez wpisu
    wpisy = zgody.dziennik(JAN)
    assert len(wpisy) == 4 and wpisy[-1].zgoda == z.id
    t = zgody.podsumowanie(JAN)
    assert "3× mail do kowalski@hurtownia-demo.pl" in t and "1× wiadomość do Ciebie" in t
    assert zgody.podsumowanie(OLA) is None
