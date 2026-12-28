"""Cofnięcie zgody słowami rusza tylko to, o czym mowa, a człowiek dowiaduje się, co cofnięto."""

import pytest

from openkamil import narzedzia, uczenie, zgody
from openkamil.pamiec import Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.sterowanie import Sterowanie, nota_dopisku
from openkamil.zgody import MAIL, Dzialanie, Przycisk, Slowa
from tests.test_zgody import baza  # noqa: F401

JAN = "slack:T1:U1"
KLIENT, DRUGI = "anna@klient.pl", "piotr@inna.pl"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="U1")

NIC_LISTA = [
    "zawsze pytaj mnie przed usunięciem pliku",
    "od teraz pytaj mnie przed usunięciem maila",
    "zanim coś usuniesz, zawsze pytaj mnie",
    "od teraz pytaj mnie, zanim skasujesz wpis",
    "nie usuwaj plików bez pytania",
    "nie ruszaj moich plików bez pytania",
    "nigdy nie kasuj maili bez pytania",
    "pytaj mnie, jeśli czegoś brakuje",
    "Zacznij od listy i pytaj mnie, jeśli czegoś brakuje",
    "od teraz pytaj mnie przed kupieniem czegokolwiek",
    "zawsze pytaj mnie przed otwarciem załącznika",
    "cofnij zgodę na usuwanie plików",
    "always ask me before deleting a file",
    "from now on ask me before you buy anything",
    "before you delete an email, always ask me",
    "don't delete emails without asking",
    "never touch my calendar without asking me",
    "don't buy anything without my approval",
    "start with the list and ask me if something is missing",
    "ask for my permission before deleting posts",
    "always ask me what the client said",
    "ask me first if you need to delete something",
    "Don't edit the files without asking",
    "if something is missing, ask me from now on",
]
RZECZ_LISTA = [
    "od teraz pytaj mnie przed zakupem",
    "zawsze pytaj mnie o kolory",
    "ask me first about the colours",
    "always ask me about the rest",
    "zawsze pytaj mnie o resztę",
    "od teraz pytaj mnie o raport",
    "from now on ask me about the weekly report",
    "from now on ask me before every purchase",
    "cofam zgodę na raport",
    "przed każdym zakupem pytaj mnie o cenę",
]
WSZYSTKO_LISTA = [
    "od teraz pytaj mnie",
    "od teraz pytaj mnie o wszystko",
    "od teraz pytaj mnie przed wysłaniem",
    "zawsze pytaj mnie o to",
    "zawsze pytaj mnie o zgodę",
    "zanim coś zrobisz, zawsze pytaj mnie",
    "nie rób nic bez pytania",
    "nic bez pytania",
    "nie wysyłaj bez pytania",
    "od teraz pytaj mnie, dobrze?",
    "jednak pytaj",
    "cofnij wszystkie zgody",
    "cofam zgodę",
    "od teraz pytaj mnie przed każdą wysyłką",
    "od teraz pytaj mnie o każdą rzecz osobno",
    "jeśli możesz, od teraz pytaj mnie",
    "nie wysyłaj wiadomości ani plików bez pytania",
    "od teraz pytaj mnie, gdy chcesz coś wysłać",
    "od teraz pytaj mnie zanim usuniesz albo wyślesz cokolwiek",
    "from now on ask me",
    "ask me about everything from now on",
    "from now on ask me before you do anything",
    "don't do anything without asking",
    "nothing without my approval",
    "always ask me",
    "ask me first",
    "if you can, ask me from now on",
    "revoke my consent",
    "withdraw my permission please",
    "before you send anything, ask me first",
    "always ask me before you message anyone",
    "ask for my approval first",
    "start asking me",
    "check with me first",
    "going forward, run everything by me",
    "from now on ask me for permission",
]
MAIL_LISTA = [
    "maile od teraz pytaj mnie przed wysłaniem",
    "od teraz pytaj mnie o maile",
    "od teraz pytaj mnie przed każdym mailem",
    "nie wysyłaj maili do klientów bez pytania",
    "cofnij zgodę na maile",
    "żadnych maili bez pytania",
    "zanim wyślesz maila, zawsze pytaj mnie",
    "from now on ask me before you send emails",
    "don't email clients without asking",
    "no emails without asking",
    "withdraw my consent for emails",
    "from now on ask me about emails",
    "before emailing anyone, always ask me",
    "if you email Kowalski ask me first",
]
WPIS_LISTA = [
    "od teraz pytaj mnie przed wpisem",
    "nie pisz na kanale bez pytania",
    "nie wrzucaj wpisów bez pytania",
    "stop posting without asking",
    "don't post to the channel without asking",
    "ask me first before every post",
]
OBA_LISTA = [
    "od teraz pytaj mnie przed wysłaniem maila i wpisu na kanał",
    "Od teraz pytaj mnie przed mailem. Od teraz pytaj mnie też przed wpisem.",
    "don't send emails or post without asking",
]
STALA_LISTA = [
    "wysyłaj raporty bez pytania, ale zawsze pytaj mnie o kolory",
    "Zawsze pytaj mnie przed usunięciem pliku, a raporty wysyłaj bez pytania",
]


@pytest.fixture
def jana(baza):  # noqa: F811
    wpis = zgody.udziel(Dzialanie(JAN, zgody.SLACK_WPIS, ("slack:T1:C1",), "x"), Przycisk(JAN))
    mail = zgody.udziel(Dzialanie(JAN, MAIL, (KLIENT,), "x"), Przycisk(JAN))
    drugi = zgody.udziel(Dzialanie(JAN, MAIL, (DRUGI,), "x"), Przycisk(JAN))
    return {wpis.id: "wpis", mail.id: "mail", drugi.id: "drugi"}


def cofa(jana, tekst):
    return {jana[z.id] for z in zgody.cofnij_slowami(Slowa(JAN, tekst))}


@pytest.mark.parametrize("tekst", NIC_LISTA + RZECZ_LISTA)
def test_zdanie_o_czyms_innym_nie_rusza_zgod(jana, tekst):
    assert cofa(jana, tekst) == set()
    assert len(zgody.lista(JAN)) == 3


@pytest.mark.parametrize("tekst", WSZYSTKO_LISTA)
def test_pytaj_o_wszystko_cofa_wszystkie(jana, tekst):
    assert cofa(jana, tekst) == {"wpis", "mail", "drugi"}


@pytest.mark.parametrize(
    ("tekst", "co"),
    [(t, {"mail", "drugi"}) for t in MAIL_LISTA]
    + [(t, {"wpis"}) for t in WPIS_LISTA]
    + [(t, {"wpis", "mail", "drugi"}) for t in OBA_LISTA],
)
def test_cofa_tylko_wymieniony_rodzaj(jana, tekst, co):
    assert cofa(jana, tekst) == co


@pytest.mark.parametrize("tekst", STALA_LISTA)
def test_pytanie_o_co_innego_nie_przeszkadza_zgodzie_w_tym_samym_zdaniu(tekst):
    assert zgody.rozpoznaj(tekst).intencja == zgody.STALA


@pytest.mark.parametrize(
    ("tekst", "co"),
    [
        (f"nie wysyłaj maili do {KLIENT} bez pytania", {"mail"}),
        (f"don't email {DRUGI} without asking", {"drugi"}),
        ("Wyślij maila do Oli. Od teraz pytaj mnie przed usunięciem pliku.", set()),
        ("Wyślij maila do Oli. Od teraz pytaj mnie przed wpisem na kanale.", {"wpis"}),
        ("Email Ola the offer. From now on ask me before you post.", {"wpis"}),
    ],
)
def test_adres_i_inne_zdanie(jana, tekst, co):
    assert cofa(jana, tekst) == co


def otworz(*slowa, **pola):
    _, p = narzedzia.otworz(GDZIE, kto=JAN, miejsce=Miejsce("slack", "T1", "D1", "1.1"), slowa=slowa, **pola)
    return p


def test_czlowiek_dowiaduje_sie_co_cofnieto_a_co_zostaje(jana):
    p = otworz("Od teraz pytaj mnie przed wpisem na kanale")
    assert "cofnęła zgodę stałą" in p.nota_zgod and "Powiedz jej" in p.nota_zgod
    assert len(p.cofniete_zgody) == 1 and p.cofniete_zgody[0] in p.nota_zgod
    zostaja = p.nota_zgod.split("Bez zmian zostaje:")[1]
    assert KLIENT in zostaja and DRUGI in zostaja and len(zgody.lista(JAN)) == 2


def test_rzecz_bez_zgody_mowi_ze_nic_nie_cofnieto(jana):
    p = otworz("zawsze pytaj mnie o kolory")
    assert "żadnej zgody stałej nie cofnięto" in p.nota_zgod and p.cofniete_zgody == []


def test_zwykle_zlecenie_bez_dopisku(jana):
    assert otworz("zrób raport").nota_zgod == ""


def test_prosba_o_pytanie_o_co_innego_niczego_nie_cofa(jana):
    p = otworz("zawsze pytaj mnie przed usunięciem pliku")
    assert "zapisane jako prośba" in p.nota_zgod and "cofn" not in p.nota_zgod and p.cofniete_zgody == []
    assert len(zgody.lista(JAN)) == 3


def test_bez_zgod_nie_ma_mowy_o_cofaniu(baza):  # noqa: F811
    p = otworz("zawsze pytaj mnie o kolory")
    assert "zapisane jako prośba" in p.nota_zgod and "cofn" not in p.nota_zgod


def test_cofniecie_napisane_w_trakcie_pracy_dziala_od_razu(jana):
    st = Sterowanie(3)
    p = otworz("zrób raport", dopiski=st.odbierz)
    st.dopisz("od teraz pytaj mnie przed wysłaniem maila")
    nota = narzedzia.dopiski_do_modelu(p)
    assert nota.startswith(nota_dopisku(["od teraz pytaj mnie przed wysłaniem maila"])) and "cofnęła zgodę" in nota
    assert [jana[z.id] for z in zgody.lista(JAN)] == ["wpis"] and len(p.cofniete_zgody) == 2


def test_cofniecie_wpisane_na_zywo_tez_dochodzi_do_modelu(jana):
    st = Sterowanie(4)
    p = otworz("zrób raport")
    st.przy_dopisku = lambda nowe: narzedzia.nowe_slowa(p, nowe)
    poszlo = []
    st._wyslij(lambda _id, tekst: poszlo.append(tekst), "a", ["ask me from now on"])
    assert "cofnęła zgodę stałą" in poszlo[0] and zgody.lista(JAN) == []


def test_uwaga_jak_pracowac_moze_byc_lekcja():
    assert not uczenie.o_zgodzie("ask me first about the colours")
    assert uczenie.o_zgodzie("cofam zgodę na raport") and uczenie.o_zgodzie("od teraz pytaj mnie")


@pytest.mark.parametrize(
    "slowa",
    [
        "od teraz pytaj mnie przed zamieszczeniem wpisu na kanale",
        "od teraz pytaj mnie przed dodaniem posta na #zespol",
        "nie wstawiaj niczego na kanał bez pytania",
        "od teraz pytaj mnie przed postowaniem",
        "nie działaj sam bez pytania",
        "from now on ask me before putting anything on the channel",
        "ask me before you drop messages in slack",
        "always ask me before you answer customers",
    ],
)
def test_nieznana_czynnosc_przy_wpisie_cofa_zgode_na_wpisy(slowa):
    """Lepiej zapytać raz za dużo: inne słowo na wysyłanie nie zostawia zgody, którą osoba właśnie odwołała."""
    z = zgody.rozpoznaj(slowa)
    assert z is not None and z.intencja == zgody.COFNIJ and not z.rzecz
    assert not z.rodzaje or z.rodzaje & zgody.WPISY


@pytest.mark.parametrize(
    "slowa",
    [
        "pytaj mnie przed przeniesieniem maila do archiwum",
        "pytaj mnie przed oznaczeniem wiadomości jako przeczytane",
        "pytaj mnie przed otwieraniem poczty",
        "pytaj mnie przed zmianą nazwy kanału",
        "nigdy nie archiwizuj maili bez pytania",
        "ask me before moving emails",
        "ask me before you archive messages",
    ],
)
def test_porzadki_w_poczcie_nie_cofaja_zgody_na_wysylanie(slowa):
    assert zgody.rozpoznaj(slowa) is None
