"""Ta sama treść po polsku i po angielsku daje te same klasy i tę samą kartę, a zwykłe zdania nie dają żadnej.
Cofnięcie zgody działa też po angielsku: „ask me from now on” to słowa, które Kamil sam podaje na karcie."""

from __future__ import annotations

import pytest

from openkamil import szkice, zgody
from openkamil.zgody import COFNIJ, MAIL, STALA, Dzialanie, Przycisk, Slowa
from tests.test_rutyny import rutyna, swiat  # noqa: F401
from tests.test_rutyny_cicho import dzien, kamil  # noqa: F401
from tests.test_wpis_na_kanal import C, czytaj, karta, kliknij, zadanie, zespol  # noqa: F401
from tests.test_zgody import JAN, KLIENT, baza  # noqa: F401

OF, K, U, B, D = "oferta", "kwota", "umowa", "obietnica", "dane_osobowe"

PARY = [
    ("Oferta dla Kowalski Sp. z o.o.: 4 200 zł netto", "Offer for Kowalski Ltd, 4,200 zł net", {OF, K}),
    (
        "Obiecujemy dwuletnią gwarancję, umowa wychodzi w piątek",
        "We promise a two-year guarantee, the contract goes out on Friday",
        {B, U},
    ),
    ("Nasza oferta jest ważna do końca miesiąca", "Our offer is valid until the end of the month", {OF}),
    ("Proponujemy rabat 10% dla stałego klienta", "We propose a 10% discount for a regular customer", {OF, K}),
    ("Wycena dla Nowak: 1200 EUR", "Quote for Nowak: €1,200", {OF, K}),
    ("Cennik w załączniku", "Price list attached", {OF}),
    ("Cena za sztukę: 40 zł", "Price per item: $40", {OF, K}),
    ("Umowa z Kowalskim do podpisu", "The contract with Kowalski is ready to sign", {U}),
    ("Podpisaliśmy umowę najmu", "We signed the lease agreement", {U}),
    ("Zlecenie nr 45/2026 przyjęte", "Work order no. 45/2026 accepted", {U}),
    ("NDA wysłane", "NDA sent", {U}),
    ("Gwarantujemy dostawę do 15.12", "We guarantee delivery by 15 December", {B}),
    ("Dostarczymy meble w styczniu", "We will deliver the furniture in January", {B}),
    ("Zrobimy do piątku", "We'll have it done by Friday", {B}),
    ("Termin realizacji: 3 tygodnie", "Delivery time: 3 weeks", {B}),
    ("PESEL 85010112345", "National insurance number QQ 12 34 56 C", {D}),
    ("Dowód ABC 123456", "Passport number ABC 123456", {D}),
    ("Konto PL61109010140000071219812874", "Account DE89 3704 0044 0532 0130 00", {D}),
    ("Raport: 12 zgłoszeń, 3 zamknięte", "Report: 12 tickets, 3 closed", set()),
    ("Sprzedaż: 49 915,00 zł (+1,5%), nowe zamówienia: 12", "Sales: $49,915.00 (+1.5%), new orders: 12", {K}),
]


@pytest.mark.parametrize(("pl", "en", "klasy"), PARY)
def test_ta_sama_tresc_ma_te_same_klasy(pl, en, klasy):
    assert (zgody.klasy_tresci(pl), zgody.klasy_tresci(en)) == (klasy, klasy)


@pytest.mark.parametrize(
    ("tekst", "klasy"),
    [
        ("We can offer you 20 licences for £900", {OF, K}),
        ("I've sent them the offer", {OF}),
        ("Here's the offer we talked about", {OF}),
        ("our quote is attached: 1.200,50 PLN", {OF, K}),
        ("20% off until Friday", {OF, K}),
        ("We’ll ship on Monday", {B}),
        ("I promise the refund will arrive by Friday", {B}),
        ("Contract: Nowak, signed", {U}),
        ("The agreement goes out tomorrow", {U}),
        ("60-day money-back guarantee", {B}),
        ("we offer 15% discount for new customers", {OF, K}),
        ("Please sign the contract", {U}),
        ("The contract goes out on Friday", {U}),
        ("SSN 123-45-6789", {D}),
        ("• Offer for ACME\n• Contract for ACME", {OF, U}),
        ("*Offer for Kowalski*", {OF}),
        ("New price: 4,200 zł", {K}),
        ("The price is $40", {OF, K}),
        ("The deal: 4k USD", {K}),
    ],
)
def test_angielskie_sformulowania(tekst, klasy):
    assert zgody.klasy_tresci(tekst) == klasy


@pytest.mark.parametrize(
    "tekst",
    [
        "Order #4512 shipped, average delivery time: 3 days",
        "Average price per unit went up",
        "It is not a contract sport",
        "50% done, the rest tomorrow",
        "The migration is 80% complete",
        "We offer help with onboarding every Tuesday",
        "Thanks for the offer, I'll manage",
        "Happy to offer support",
        "Quote of the day: “Stay hungry”",
        "Anna used a quote from Churchill in the deck",
        "As the saying goes, and I quote: less is more",
        "I promise I'll bring cake",
        "I promise it won't bite",
        "Muscles contract when it is cold",
        "He promised to call back",
        "Anna got a promotion",
        "Don't discount the idea yet",
        "Everyone is in agreement",
        "The library offers free courses",
        "Everything is in order",
        "Today we agreed: Anna updates the site, Tom calls the supplier, stand-up at 9",
        "The build passed for 250000 users",
        "Sales report: 120 units sold, 14 new customers, top product: desk",
        "The price of oil went up again",
        "The school offers a course for beginners",
        "Can anyone offer advice?",
        "Offer to help Anna with the slides",
        "No guarantee it will rain",
        "Our word: contractor",
        "Contractors arrive at 8",
        "We are committed to quality",
        "I can't promise anything",
        "She quoted the report",
        "Weekly summary: 3 bugs fixed, 2 open, next release on Tuesday",
        "Deliveries arrived on time",
        "Lunch by the river tomorrow, we'll get coffee",
    ],
)
def test_zwykle_zdania_bez_klasy(tekst):
    assert zgody.klasy_tresci(tekst) == frozenset()


# --- zgoda stała ------------------------------------------------------------------------------------------------------
PL = "Oferta dla Nowak Sp. z o.o.: 4 200 zł netto. Obiecujemy dwuletnią gwarancję, umowa wychodzi w piątek."
EN = "Offer for Nowak Ltd, 4,200 zł net. We promise a two-year guarantee, the contract goes out on Friday."


@pytest.mark.parametrize("tresc", [PL, EN])
@pytest.mark.parametrize(("rodzaj", "komu"), [(MAIL, KLIENT), (zgody.SLACK_WPIS, "slack:T1:C1")])
def test_przy_zgodzie_stalej_pyta_tak_samo_w_obu_jezykach(baza, rodzaj, komu, tresc):  # noqa: F811
    def d(t):
        return Dzialanie(JAN, rodzaj, (komu,), t)

    zgody.udziel(d("Report: 12 tickets, 3 closed"), Przycisk(JAN))
    assert zgody.ocen(d("Sales report: 120 units, $49,915.00 (+1.5%), 50% done")).sam
    o = zgody.ocen(d(tresc))
    nowe = zgody.NOWE_ZOBOWIAZANIE
    assert not o.sam and o.poziom == zgody.ZAWSZE_PYTA and nowe in o.klasy
    assert o.klasy - {nowe} == (set() if rodzaj == zgody.SLACK_WPIS else {OF, U})
    zgody.udziel(d(tresc), Przycisk(JAN))  # „dalej bez pytania” obejmuje oferty i umowy, ale nie nowe zobowiązanie
    assert nowe in zgody.ocen(d(PL)).klasy and nowe in zgody.ocen(d(EN)).klasy
    assert zgody.ocen(d("Offer for Nowak Ltd: 4,200 zł net, the contract goes out on Friday.")).sam
    assert zgody.ocen(d("Passport number ABC 123456")).klasy == {D, "dane:dokument"}


def test_angielski_wpis_z_oferta_czeka_na_karcie_po_angielsku(zespol):  # noqa: F811
    zadanie(slowa="every day at 9 post here what is in the file from my mailbox")
    zespol.gra(czytaj("poczta_szukaj", EN))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == []
    (wiadomosc,) = zespol.kanal.w_rozmowie("U_ANIA")
    assert "I did not post it to #social myself because the post contains a new payment commitment" in wiadomosc
    sz = karta(zespol)
    assert EN in sz.podglad and [n for _, n in sz.wybory] == ["Post to channel"]
    assert kliknij(sz).stan == szkice.WYKONANY and zespol.kanal.w_rozmowie(C) == [EN]


def test_zwykly_angielski_wpis_idzie_sam(zespol):  # noqa: F811
    tekst = "The migration is 50% done. Quote of the day: less is more."
    zadanie(slowa="every day at 9 post here what is in the file from my mailbox")
    zespol.gra(czytaj("poczta_szukaj", tekst))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == [tekst] and zespol.karty == []


# --- cofnięcie --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "tekst",
    [
        "stop posting without asking",
        "Stop posting to the channel without asking me",
        "From now on ask me",
        "ask me from now on",
        "from now on, ask me first",
        "don’t send without asking",
        "Don't email clients, post or message anyone without asking",
        "never post anything without my approval",
        "Please don't send emails to kowalski@firma.pl without checking with me",
        "revoke consent no. 3",
        "withdraw my consent",
        "Cancel all my permissions",
        "I want you to ask me before you post",
        "always ask me before sending",
        "ask before posting",
        "You can't post without my ok",
        "nothing goes out without my approval",
        "check with me first",
        "before posting always check with me first",
        "OK, but ask me first next time",
        "ask me again every time",
        "get my approval before you send anything",
        "No more posts without asking",
        "You no longer have my permission to post",
        "can you ask me first",
        "if you email Kowalski ask me first",
        "run it by me first",
        "I’m withdrawing my consent",
        "Don't post to the channel ask me first",
        "going forward ask for my approval",
        "nie wysyłaj maili do klientów bez pytania",
        "przestań wysyłać maile do kowalski@firma.pl bez pytania",
        "nie wysyłaj maili, postów i wiadomości bez pytania",
        "cofnij wszystkie moje zgody",
        "cofam moją stałą zgodę",
        "od teraz pytaj mnie przed wysłaniem",
        "nie wysyłaj bez pytania",
        "nic bez pytania!",
        "jednak pytaj",
        "cofnij zgodę nr 3",
    ],
)
def test_cofniecie(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is not None and z.intencja == COFNIJ


@pytest.mark.parametrize(
    "tekst",
    [
        "wysyłaj bez pytania",
        "nie czekaj, wysyłaj bez pytania",
        "Nie musisz czekać, wysyłaj bez pytania",
        "wysyłaj maile, wpisy i wiadomości bez pytania",
        "nie pokazuj ofert, a raporty wysyłaj bez pytania",
        "Wyślij to Kowalskiemu, i następne też bez pytania.",
        "do kowalski@hurtownia-demo.pl wysyłaj bez pytania",
        "nie pytaj mnie o to",
        "przestań pytać o raport",
        "masz stałą zgodę na te maile",
        "Pierwszą mi pokaż, potem wysyłaj bez pytania",
        "post without asking",
        "send it without asking me again",
        "no need to ask, just send",
        "you don't have to ask me first",
        "don't ask me again",
        "stop asking me before posting",
        "Don't wait, send it without asking",
    ],
)
def test_zgoda_nie_myli_sie_z_zakazem(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is not None and z.intencja == STALA


@pytest.mark.parametrize(
    "tekst",
    [
        "ask Anna about the price",
        "Ask me again tomorrow",
        "ask me if anything is unclear",
        "You didn't ask me first",
        "Clients always ask me before ordering",
        "why did you post without asking?",
        "Cancel the approval request for Anna",
        "ask Kowalski before Friday",
        "send the report to the client",
        "always ask Anna for the numbers",
        "every day at 9 post here what we agreed on today",
        "cofnij zmiany zgodnie z mailem",
        "czy mogę wysłać bez załącznika?",
        "I run the shop, check with Anna",
        "don't hesitate to send without asking",
        "Check with me at 5",
        "revoke Anna's access to the folder",
        "he asked me first",
    ],
)
def test_to_nie_zgoda_ani_cofniecie(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is None


@pytest.fixture
def zgody_jana(baza):  # noqa: F811
    wpis = zgody.udziel(Dzialanie(JAN, zgody.SLACK_WPIS, ("slack:T1:C1",), "x"), Przycisk(JAN))
    mail = zgody.udziel(Dzialanie(JAN, MAIL, (KLIENT,), "x"), Przycisk(JAN))
    return wpis.id, mail.id


@pytest.mark.parametrize(
    ("tekst", "co"),
    [
        ("Stop posting without asking", (0,)),
        ("from now on ask me before you send emails", (1,)),
        ("ask me from now on", (0, 1)),
        ("don't send or post anything without asking", (0, 1)),
    ],
)
def test_cofa_to_o_czym_mowa(zgody_jana, tekst, co):
    assert {z.id for z in zgody.cofnij_slowami(Slowa(JAN, tekst))} == {zgody_jana[i] for i in co}


def test_cofa_jedna_po_numerze(zgody_jana):
    _, mail = zgody_jana
    assert [z.id for z in zgody.cofnij_slowami(Slowa(JAN, f"revoke consent no. {mail}"))] == [mail]


def test_daleki_zakaz_nie_zapisuje_zgody(baza):  # noqa: F811
    with pytest.raises(zgody.BladZgody):
        zgody.udziel(Dzialanie(JAN, MAIL, (KLIENT,), "x"), Slowa(JAN, f"nie wysyłaj maili do {KLIENT} bez pytania"))


@pytest.mark.parametrize(
    "tekst",
    [
        "Start with the list and ask me if something is missing",
        "Always sort by date and ask me about the rest",
        "Start with the invoices, then ask me",
        "from now on send the report on Mondays and ask me about the totals",
        "Start by reading it and ask me for the missing data",
        "from now on ask me if you need a file",
        "Zacznij od listy i pytaj mnie, jeśli czegoś brakuje",
        "Zawsze sortuj po dacie i pytaj mnie o resztę",
        "Od teraz licz to w arkuszu i pytaj mnie o sumy",
    ],
)
def test_pytanie_o_prace_nie_cofa_zgody(zgody_jana, tekst):
    assert zgody.cofnij_slowami(Slowa(JAN, tekst)) == []


@pytest.mark.parametrize(
    "tekst",
    [
        "start asking me",
        "Please start asking me before you post",
        "always ask me",
        "from now on ask me if you want to send an email",
        "always ask me when you are going to post something",
        "ask me about every email from now on",
        "every time you send something, ask me",
        "od teraz pytaj mnie, gdy chcesz coś wysłać",
        "zawsze pytaj mnie o zgodę",
        "od teraz pytaj mnie o każdy mail",
        "zawsze pytaj mnie o to",
    ],
)
def test_pytanie_o_zgode_cofa_ja(tekst):
    z = zgody.rozpoznaj(tekst)
    assert z is not None and z.intencja == COFNIJ


@pytest.mark.parametrize(
    ("tekst", "klasy"),
    [
        ("Please find the quote attached", {OF}),
        ("the offer attached", {OF}),
        ("Quotation enclosed", {OF}),
        ("Please find the contract attached", {U}),
        ("The agreement is in the attachment", {U}),
        ("The photo is attached", set()),
    ],
)
def test_oferta_i_umowa_w_zalaczniku(tekst, klasy):
    assert zgody.klasy_tresci(tekst) == klasy
