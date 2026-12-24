"""Widać łączną kwotę i wybraną zapłatę: krok sklepu wydaje pieniądze, jakkolwiek nazywa się przycisk, więc jest karta.
Bez wybranej zapłaty koszyk i przejście do kasy idą dalej bez pytania."""

# ruff: noqa: F811 (fixtury z innych testów przychodzą jako parametry o tej samej nazwie)

import pytest

from openkamil import szkice, zgody
from openkamil.przegladarka.strona import skutek_elementu, wymaga_zgody
from tests.test_przegladarka import ANIA, baza, wywolaj  # noqa: F401
from tests.test_zakup_na_karcie import _praca, _strona, _zatwierdz_klik

PL = "Podsumowanie zamówienia\nKubek: 64,00 zł\nDostawa: 12,00 zł\nRazem do zapłaty: 76,00 zł\n"
EN = "Order summary\nBlue mug: $20.00\nShipping: $4.00\nTotal: $24.00\n"
KOSZYK_PL = (
    "Koszyk\nKubek: 64,00 zł\nRazem: 64,00 zł\nAkceptujemy Visa\nMetody płatności\nVisa\nMastercard\nBLIK\nPayPal"
)
KOSZYK_EN = (
    "Your cart\nBlue mug: $20.00\nTotal: $20.00\nWe accept Visa, Mastercard and PayPal\nPayment\nVisa\nMastercard"
)
ZAPISANE = (
    PL + "Płatność: karta kończąca się na 4242",
    PL + "Metoda płatności\nBLIK\nZmień",
    PL + "Sposób zapłaty: za pobraniem",
    EN + "Payment method\nVisa •••• 4242",
    EN + "Visa ending in 4242",
    EN + "Payment method: PayPal\nChange",
)


def _wybor(nazwa, pole="", **reszta):
    return {"rodzaj": "wybor", "nazwa": nazwa, "pole": pole, **reszta}


OPCJE = (
    _wybor("Karta płatnicza"),
    _wybor("BLIK"),
    _wybor("Przy odbiorze (+5 zł)"),
    _wybor("Google Pay"),
    _wybor("Cash on delivery"),
    _wybor("Kapıda ödeme", "payment_method cod"),
    {"rodzaj": "pole", "nazwa": "IBAN", "pole": "iban"},
)
WPISANE = (
    {"rodzaj": "pole", "nazwa": "Numer karty", "pole": "cc-number"},
    {"rodzaj": "pole", "nazwa": "Kod BLIK", "pole": "code"},
    {"rodzaj": "ramka", "nazwa": "Secure card number input frame", "pole": ""},
)


def _el(nazwa, strona, **reszta):
    return {"nazwa": nazwa, "rola": "button", "strona": strona, "okolica": "", **reszta}


@pytest.mark.parametrize("strona", ZAPISANE)
@pytest.mark.parametrize(
    "nazwa",
    ["Checkout", "Secure checkout", "Proceed to checkout", "Do kasy", "Przejdź do realizacji zamówienia", "Zur Kasse"],
)
def test_przejscie_do_kasy_z_zapisana_zaplata_to_zakup(strona, nazwa):
    assert skutek_elementu(_el(nazwa, strona)) == zgody.PLATNOSC


KOD = WPISANE[1]


def _przyciski(nazwa, strona, wybrane):
    """Ten sam napis jako główny przycisk i jako wysłanie formularza z zapłatą."""
    return (
        _el(nazwa, strona, wybrane=[wybrane], glowny=True),
        _el(nazwa, strona, wybrane=[wybrane | {"w_formularzu": True}], wysyla=True, wlasne_pola=True),
    )


@pytest.mark.parametrize("wybrane", WPISANE)
@pytest.mark.parametrize("nazwa", ["Checkout", "Dalej", "Continue", "Siparişi onayla", "注文する"])
def test_wpisana_karta_i_dowolny_napis(wybrane, nazwa):
    for strona in (PL, EN):
        assert [skutek_elementu(x) for x in _przyciski(nazwa, strona, wybrane)] == [zgody.PLATNOSC] * 2
        assert skutek_elementu(_el(nazwa, "Produkty", wybrane=[wybrane], glowny=True)) is None  # nie widać kwoty


@pytest.mark.parametrize("wybrane", OPCJE)
def test_zaznaczona_zaplata_wystarcza_do_kasy_ale_nie_do_dowolnego_napisu(wybrane):
    for strona in (PL, EN):
        for nazwa in ("Checkout", "Do kasy", "Checkout $24.00"):
            assert [skutek_elementu(x) for x in _przyciski(nazwa, strona, wybrane)] == [zgody.PLATNOSC] * 2, nazwa
        for nazwa in ("Zapisz fakturę", "Pobierz", "Export", "Mark as shipped"):
            assert zgody.PLATNOSC not in [skutek_elementu(x) for x in _przyciski(nazwa, strona, wybrane)], nazwa


FAKTURA = "Invoice INV-204\nTotal: $49.00\nPayment method\nVisa •••• 4242\nPaid"
FAKTURA_PL = "Faktura FV/12\nRazem: 214,00 zł\nSposób zapłaty: przelew"
PO_ZAKUPIE = "Dziękujemy za zakup\nRazem: 214,00 zł\nMetoda płatności: BLIK\nZamówienie w drodze"
PANEL = "Zamówienie 81\nRazem: 214,00 zł\nMetoda płatności: BLIK\nStatus: opłacone"
MAIL_ZE_SKLEPU = "Odebrane\nTwoje zamówienie 81\nRazem: 214,00 zł\nMetoda płatności: BLIK\nPozdrawiamy, Sklep"


@pytest.mark.parametrize(
    ("strona", "nazwy"),
    [
        (FAKTURA, ("Download", "Download invoice", "Download PDF", "Print", "Export")),
        (FAKTURA_PL, ("Pobierz", "Pobierz PDF", "Zapisz", "Duplikuj", "Dalej")),
        (PO_ZAKUPIE, ("Pobierz fakturę", "Śledź przesyłkę", "Drukuj", "Eksportuj do PDF", "Track package")),
        (PANEL, ("Zmień status", "Zapisz", "Drukuj etykietę", "Oznacz jako wysłane", "Mark as shipped")),
        (MAIL_ZE_SKLEPU, ("Utwórz", "Odpowiedz", "Archiwizuj")),
    ],
)
@pytest.mark.parametrize("wybrane", [[], [_wybor("Przelew")]])
def test_faktura_panel_sklepu_i_mail_o_zamowieniu_to_nie_kasa(strona, nazwy, wybrane):
    for nazwa in nazwy:
        assert not wymaga_zgody(_el(nazwa, strona, wybrane=wybrane, glowny=True)), nazwa
        assert skutek_elementu(_el(nazwa, strona, wybrane=wybrane, glowny=True, wysyla=True)) != zgody.PLATNOSC, nazwa


NOWA_FAKTURA = "Nowa faktura\nNabywca: ABC\nRazem do zapłaty: 1 230,00 zł\nSposób zapłaty: przelew"
NEW_INVOICE = "New invoice\nBill to: ABC\nTotal: $1,230.00\nPayment method: Bank transfer"
ORDER = "Order 81\nTotal: $49.00\nPayment method\nVisa •••• 4242\nStatus: paid"
RECEPCJA = "Rezerwacja 12\nPokój 4\nRazem: 640,00 zł\nPłatność: gotówka"
FRONT_DESK = "Booking 12\nRoom 4\nTotal: $320.00\nPayment: cash"


@pytest.mark.parametrize(
    ("strona", "sposob", "nazwy"),
    [
        (NOWA_FAKTURA, "Przelew", ("Wystaw fakturę", "Zapisz i wyślij", "Podgląd")),
        (NEW_INVOICE, "Bank transfer", ("Create invoice", "Send invoice", "Preview")),
        (PANEL, "BLIK", ("Wygeneruj etykietę", "Oznacz jako wysłane", "Pobierz fakturę", "Drukuj")),
        (ORDER, "Card", ("Track package", "Write a review", "Create label", "Print")),
        (RECEPCJA, "Gotówka", ("Zamelduj gościa", "Wyślij potwierdzenie")),
        (FRONT_DESK, "Cash", ("Check in guest", "Send confirmation")),
    ],
)
def test_praca_w_biurze_na_stronie_z_kwota_i_sposobem_zaplaty_to_nie_zakup(strona, sposob, nazwy):
    for nazwa in nazwy:
        zwykly = _el(nazwa, strona, glowny=True, wysyla=True)
        for el in (zwykly, *_przyciski(nazwa, strona, _wybor(sposob))):
            assert skutek_elementu(el) != zgody.PLATNOSC, nazwa


@pytest.mark.parametrize("strona", [KOSZYK_PL, KOSZYK_EN])
@pytest.mark.parametrize("nazwa", ["Do kasy", "Checkout", "Przejdź do zamówienia", "Proceed to checkout"])
@pytest.mark.parametrize(
    "wybrane",
    [[], [_wybor("Paczkomat 24/7", "delivery")], [_wybor("2", "quantity")], [_wybor("Karta podarunkowa", "gift")]],
)
def test_koszyk_z_suma_i_logo_kart_przechodzi(strona, nazwa, wybrane):
    assert not wymaga_zgody(_el(nazwa, strona, wybrane=wybrane, glowny=True))
    assert not wymaga_zgody(_el(nazwa, strona, wybrane=wybrane, wysyla=True))


@pytest.mark.parametrize("strona", ZAPISANE)
@pytest.mark.parametrize(
    ("nazwa", "rola"),
    [
        *(
            (x, "button")
            for x in ("Dodaj do koszyka", "Add to cart", "Wróć do koszyka", "Back to cart", "Zobacz koszyk")
        ),
        *((x, "button") for x in ("Wybierz paczkomat", "Choose delivery", "Zmień", "Change", "Edytuj adres", "+", "−")),
        *((x, "button") for x in ("Zastosuj kupon", "Apply", "Przejdź do dostawy", "Continue to shipping", "Ändern")),
        *((x, "radio") for x in ("Karta płatnicza", "BLIK", "Cash on delivery", "Kurier 12,00 zł")),
        *((x, "checkbox") for x in ("Akceptuję regulamin", "I accept the terms")),
    ],
)
def test_wybor_i_powrot_bez_karty(strona, nazwa, rola):
    assert not wymaga_zgody(_el(nazwa, strona, rola=rola, wybrane=[KOD], glowny=True))


def test_inny_formularz_na_stronie_zaplaty_to_nie_zakup():
    """Adres, logowanie i newsletter obok wybranej zapłaty: własne pola, a zapłata gdzie indziej."""
    for nazwa in ("Zapisz", "Zaloguj się", "Zapisz się do newslettera", "Weiter"):
        el = _el(nazwa, PL, wybrane=[KOD | {"w_formularzu": False}], wysyla=True, wlasne_pola=True)
        assert skutek_elementu(el) is None


@pytest.mark.parametrize("strona", [KOSZYK_PL, KOSZYK_EN, "Sklep"])
@pytest.mark.parametrize(
    "nazwa",
    [
        *("Złóż zamówienie", "Potwierdź zamówienie", "Kupuję i płacę", "Zamówienie z obowiązkiem zapłaty"),
        *("Place order", "Place your order", "Submit order", "Complete purchase", "Place order $24.00"),
        *("Zahlungspflichtig bestellen", "Passer la commande"),
    ],
)
def test_link_ktory_sklada_zamowienie_to_zakup(strona, nazwa):
    assert skutek_elementu(_el(nazwa, strona, rola="link", przejscie=True)) == zgody.PLATNOSC


@pytest.mark.parametrize(
    "nazwa",
    [
        *("Moje zamówienia", "My orders", "Historia zamówień", "Jak złożyć zamówienie", "How to place an order"),
        *("Do kasy", "Checkout", "Koszyk", "Cart", "Kup teraz", "Szczegóły zamówienia", "Order details"),
    ],
)
def test_zwykly_link_w_sklepie_przechodzi(nazwa):
    for strona in (KOSZYK_PL, KOSZYK_EN):
        assert skutek_elementu(_el(nazwa, strona, rola="link", przejscie=True)) is None


@pytest.mark.parametrize(
    ("slowa", "przycisk", "tekst", "kwota"),
    [
        ("kup mi ten kubek", "Do kasy", ZAPISANE[0], "Razem do zapłaty: 76,00 zł"),
        ("buy me this mug", "Checkout", ZAPISANE[3], "Total to pay: $24.00"),
    ],
)
def test_cala_sciezka_konczy_sie_karta(monkeypatch, slowa, przycisk, tekst, kwota):
    a, p = _strona(monkeypatch, przycisk, tekst=tekst), _praca(slowa)
    wywolaj(p, "przegladarka_odczyt")
    t, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and "za ile łącznie" in t and a.klikniete == [], t
    t, blad = _zatwierdz_klik(p, co="kupię kubek", slowa=slowa)  # prośba człowieka nie zastępuje karty
    assert not blad and "czeka na zgodę" in t and a.klikniete == [], t
    sz = szkice.szkic(p.szkice[-1])
    assert kwota in sz.podglad and szkice.zatwierdz(sz.id, ANIA).ok and a.klikniete == [przycisk]
