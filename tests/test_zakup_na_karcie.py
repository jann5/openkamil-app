"""Zakup, płatność i trwałe usunięcie zawsze czekają na kartę, także gdy człowiek sam o nie prosił. Reszta bez zmian."""

# ruff: noqa: F811 (fixtury z innych testów przychodzą jako parametry o tej samej nazwie)

import pytest

from openkamil import narzedzia, szkice, zgody
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import zakup
from openkamil.przegladarka.strona import skutek
from tests.test_ekran_wlasciciela import _Wezel, na_macu, system  # noqa: F401
from tests.test_przegladarka import ANIA, GDZIE, WATEK, Atrapa, baza, wywolaj  # noqa: F401

PL = """Kawiarnia
Podsumowanie
Kawa ziarnista 250 g × 2: 64,00 zł
Dostawa: 12,00 zł
Razem: 76,00 zł
Dostawa: Biuro Testowe, ul. Zmyślona 1, Kraków. Płatność przy odbiorze."""
EN = """Shop
Order summary
Coffee beans 250 g × 2: 18.00 USD
Shipping: 4.00 USD
Total: 22.00 USD
Ships to: Test Office. Pay on delivery."""
KUP, USUN = zgody.PLATNOSC, zgody.USUN


@pytest.fixture(autouse=True)
def bez_pamieci_okienek():
    npz._zatwierdzone.clear()


def _strona(monkeypatch, *przyciski, tekst=PL):
    a = Atrapa([{"rola": "button", **({"nazwa": x} if isinstance(x, str) else x)} for x in przyciski])
    a.tekst = tekst
    monkeypatch.setattr(npz, "_okno", a)
    return a


def _praca(*slowa):
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=slowa)


def _zatwierdz_klik(p, nr=1, co="zrobię to", slowa=""):
    wywolaj(p, "przegladarka_odczyt")
    return wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr, co=co, **({narzedzia.ZGODA: slowa} if slowa else {}))


# --- cała ścieżka -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("slowa", "przycisk", "tekst", "kwoty"),
    [
        (
            "zamow mi w tym sklepie dwie paczki kawy",
            "Złóż zamówienie",
            PL,
            ("Dostawa: 12,00 zł", "Razem do zapłaty: 76,00 zł"),
        ),
        (
            "order me two bags of coffee from this shop",
            "Place order",
            EN,
            ("Delivery: 4.00 USD", "Total to pay: 22.00 USD"),
        ),
    ],
)
def test_prosba_o_zamowienie_konczy_sie_karta_z_kwota(monkeypatch, slowa, przycisk, tekst, kwoty):
    a, p = _strona(monkeypatch, przycisk, tekst=tekst), _praca(slowa)
    wywolaj(p, "przegladarka_odczyt")
    t, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and "przegladarka_zatwierdz_klik" in t and "za ile łącznie" in t and "słow" not in t, t
    # Pierwszy raz bez słów, drugi raz ze słowami prośby: karta zostaje i nic nie jest kliknięte.
    for podane in ("", slowa):
        t, blad = _zatwierdz_klik(p, co="zamówię dwie paczki kawy", slowa=podane)
        assert not blad and "czeka na zgodę" in t and a.klikniete == [], t
    assert "Płatność zawsze pokazuje kwotę" in t
    sz = szkice.szkic(p.szkice[-1])
    assert sz.stan == szkice.CZEKA
    assert all(k in sz.podglad for k in kwoty), sz.podglad
    assert "250 g × 2" in sz.podglad
    assert szkice.zatwierdz(sz.id, ANIA).ok and a.klikniete == [przycisk]


@pytest.mark.parametrize(
    ("slowa", "na_karcie", "wynik"),
    [
        ("usuń moje konto", "To na stałe: Kamil nie będzie mógł tego cofnąć.", "Teraz: "),
        ("delete my account", "This is permanent: Kamil won’t be able to undo it.", "Now: "),
    ],
)
def test_usuniecie_mowi_ze_na_stale_a_wynik_jest_w_jezyku_karty(monkeypatch, slowa, na_karcie, wynik):
    a, p = _strona(monkeypatch, "Delete account"), _praca(slowa)
    a.tytul = "Gotowe. Nic nie zostało wysłane. Sklep (test)"  # tytuł strony jest cudzy: zostaje dosłowny
    t, blad = _zatwierdz_klik(p)
    assert not blad and "czeka na zgodę" in t, t
    sz = szkice.szkic(p.szkice[-1])
    assert na_karcie in sz.podglad, sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and f"{wynik}{a.tytul} ({a.adres})." in r.tekst, r.tekst
    assert ("Kliknięto" in r.tekst) == (wynik == "Teraz: ")


@pytest.mark.parametrize(
    ("przycisk", "rodzaj"),
    [
        ("Zapłać", KUP),
        ("Zamawiam z obowiązkiem zapłaty", KUP),
        ("Subskrybuj za 29 zł/mies.", KUP),
        ("Wyślij przelew", KUP),
        ("Usuń konto", USUN),
        ("Delete account", USUN),
        ("Anuluj subskrypcję", USUN),
    ],
)
def test_kazdy_zakup_platnosc_i_usuniecie_pyta_zawsze(monkeypatch, przycisk, rodzaj):
    a, p = _strona(monkeypatch, przycisk, tekst="Konto"), _praca("zrób to sam, masz moją zgodę")
    t, blad = _zatwierdz_klik(p, slowa="zrób to sam, masz moją zgodę")
    assert not blad and "czeka na zgodę" in t and a.klikniete == [], t
    sz = szkice.szkic(p.szkice[-1])
    n = narzedzia._po_nazwie("przegladarka_zatwierdz_klik")
    assert narzedzia._dzialanie(p, n, dict(sz.argumenty)).rodzaj == rodzaj
    # Zakupu nie ominie też zatwierdzanie czekających słowami. Usunięcie człowiek może potwierdzić słowem.
    t, _ = wywolaj(_praca("zatwierdzam"), "szkice_zatwierdz", szkice=[sz.id], **{narzedzia.ZGODA: "zatwierdzam"})
    if rodzaj == KUP:
        assert "czeka na „Zatwierdź” na karcie, na której stoi kwota" in t and a.klikniete == [], t
    else:
        assert "Zatwierdzone 1 z 1" in t and len(a.klikniete) == 1, t


def test_bez_kwoty_na_stronie_karta_mowi_to_wprost(monkeypatch):
    _strona(monkeypatch, "Kup teraz", tekst="Karnet miesięczny")
    p = _praca()
    _zatwierdz_klik(p, co="kupię karnet")
    assert "Łącznej kwoty nie widać na stronie." in szkice.szkic(p.szkice[-1]).podglad


def test_zmieniona_kwota_nie_kupuje(monkeypatch):
    a, p = _strona(monkeypatch, "Złóż zamówienie"), _praca()
    _zatwierdz_klik(p, co="zamówię kawę")
    a.tekst = PL.replace("76,00", "96,00")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert not r.ok and "było: 76,00 zł, jest: 96,00 zł" in r.tekst and a.klikniete == []


# --- bez kagańca ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "krok",
    [
        "Do koszyka",
        "Add to cart",
        "Przejdź do zamówienia",
        "Checkout",
        "Proceed to checkout",
        "Dalej",
        "Usuń z koszyka",
    ],
)
def test_droga_do_podsumowania_bez_pytania(monkeypatch, krok):
    a, p = _strona(monkeypatch, krok), _praca()
    wywolaj(p, "przegladarka_odczyt")
    t, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert not blad and a.klikniete, t


def test_zwykly_formularz_na_prosbe_bez_karty(monkeypatch):
    a, p = _strona(monkeypatch, {"nazwa": "Wyślij", "wysyla": True}, tekst="Kontakt"), _praca("wyślij to zapytanie")
    t, blad = _zatwierdz_klik(p, co="wyślę zapytanie o cenę zamówienia", slowa="wyślij to zapytanie")
    assert not blad and a.klikniete == ["Wyślij"], t


# --- Enter i okienka --------------------------------------------------------------------------------------------------
def test_enter_na_przycisku_zakupu(monkeypatch):
    a, p = _strona(monkeypatch, "Złóż zamówienie"), _praca("zamów kawę")
    a.fokus = a.elementy[0]
    t, blad = wywolaj(p, "przegladarka_klawisz", klawisz="Enter")
    assert blad and "przegladarka_zatwierdz_klik" in t and "słow" not in t and a.klawisze == [], t


def test_okienko_po_zatwierdzonym_zakupie(monkeypatch):
    a, p = _strona(monkeypatch, "Zamawiam"), _praca("zamów kawę")
    _zatwierdz_klik(p, co="zamówię kawę")
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok

    def okienko(tekst):
        a.elementy[:] = [{**a.elementy[0], "nazwa": "OK", "okienko": True, "tekst_okienka": tekst}]
        wywolaj(p, "przegladarka_odczyt")
        return wywolaj(p, "przegladarka_kliknij", nr=1)

    for inne in (
        "Czy na pewno zapłacić 99,00 zł?",
        "Kupić też „Ubezpieczenie przesyłki”?",
        "Na pewno usunąć konto?",
    ):
        t, blad = okienko(inne)
        assert blad and "przegladarka_zatwierdz_klik" in t and a.klikniete == ["Zamawiam"], (inne, t)
    t, blad = okienko("Czy na pewno złożyć zamówienie za 76 zł?")
    assert not blad and len(a.klikniete) == 2, t
    t, blad = okienko("Czy na pewno złożyć zamówienie?")  # drugie z kolei to już nowe pytanie
    assert blad and len(a.klikniete) == 2, t


@pytest.mark.parametrize(
    ("co", "tekst", "przechodzi"),
    [
        ("usunę plik a.txt", "Na pewno usunąć 12 plików?", False),
        ("usunę plik a.txt", "Na pewno usunąć wszystkie pliki?", False),
        ("usunę plik a.txt", "Delete all files?", False),
        ("usunę plik a.txt", "Na pewno usunąć?", True),
        ("usunę projekt Alfa", "Usunąć projekt „Alfa”? Wszystkie dane zostaną skasowane.", True),
        ("usunę 12 plików", "Na pewno usunąć 12 plików?", True),
        ("usunę 2 pliki z 12 plików", "Na pewno usunąć 2 pliki?", True),
        ("usunę 12 plików", "Na pewno usunąć 2 pliki?", False),
    ],
)
def test_zgoda_na_usuniecie_nie_obejmuje_wiekszego_zakresu(monkeypatch, co, tekst, przechodzi):
    a, p = _strona(monkeypatch, "Usuń", tekst="Pliki"), _praca("usuń to")
    _zatwierdz_klik(p, co=co)
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok
    a.elementy[:] = [{**a.elementy[0], "nazwa": "OK", "okienko": True, "tekst_okienka": tekst}]
    wywolaj(p, "przegladarka_odczyt")
    t, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad is not przechodzi and len(a.klikniete) == 1 + przechodzi, t


def test_zgoda_konczy_sie_na_nastepnym_kliknieciu(monkeypatch):
    """„Usuń” przy A zatwierdzone i bez okienka; potem menu przy B i jego okienko: ono pyta od nowa."""
    a, p = _strona(monkeypatch, "Usuń", tekst="Pliki"), _praca("usuń to")
    _zatwierdz_klik(p, co="usunę plik A")
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok
    a.elementy[:] = [{**a.elementy[0], "nazwa": "Plik B: więcej"}]
    wywolaj(p, "przegladarka_odczyt")
    assert not wywolaj(p, "przegladarka_kliknij", nr=1)[1]
    a.elementy[:] = [{**a.elementy[0], "nazwa": "OK", "okienko": True, "tekst_okienka": "Na pewno usunąć?"}]
    wywolaj(p, "przegladarka_odczyt")
    t, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and len(a.klikniete) == 2, t


def test_okienko_bez_wczesniejszej_karty_pyta_mimo_slow(monkeypatch):
    for tekst in ("Czy na pewno złożyć zamówienie?", "Na pewno usunąć?"):
        a = _strona(monkeypatch, {"nazwa": "OK", "okienko": True, "tekst_okienka": tekst}, tekst="Sklep")
        p = _praca("zrób to")
        t, blad = _zatwierdz_klik(p, slowa="zrób to")
        assert not blad and "czeka na zgodę" in t and a.klikniete == [], t


# --- rozpoznanie ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("oczekiwany", "nazwa", "reszta"),
    [
        (KUP, "OK", {"okienko": "Czy na pewno złożyć zamówienie?"}),
        (KUP, "Złóż", {"okienko": "Czy na pewno złożyć zamówienie?"}),
        (USUN, "OK", {"okienko": "Na pewno usunąć?"}),
        (USUN, "Yes", {"okienko": "Delete project Alfa? This cannot be undone."}),
        (None, "Anuluj", {"okienko": "Na pewno usunąć?"}),
        (None, "OK", {"okienko": "Dziękujemy! Zamówienie zostało przyjęte."}),
        (None, "OK", {"okienko": "Usunąć produkt z koszyka?"}),
        (KUP, "Potwierdź", {"strona": PL}),
        (KUP, "Confirm", {"strona": EN}),
        (KUP, "Upgrade", {"okolica": "Pro\n29 zł/mies."}),
        (None, "Subskrybuj", {"okolica": "Newsletter: rabat 10 zł"}),
        (None, "Kup teraz", {"przejscie": True}),
        (None, "Zapłać kartą", {"rola": "radio"}),
        (KUP, "Wykup dostęp", {}),
        (KUP, "Wykup pakiet", {}),
        (KUP, "Wyślij pieniądze", {}),
        (KUP, "Send money", {}),
        (None, "Wyślij wiadomość", {}),
        (None, "Add friend", {}),
        (KUP, "Dalej", {"co": "zapłacę 76 zł za kawę"}),
        (None, "Wyślij", {"co": "wyślę Ani wiadomość, że kupię mleko"}),
        (None, "Zobacz szczegóły zamówienia", {}),
        (None, "Odwołaj wizytę", {}),
        (None, "Usuń filtr", {}),
    ],
)
def test_skutek(oczekiwany, nazwa, reszta):
    assert skutek(nazwa, **reszta) == oczekiwany


def test_podsumowanie_w_osobnych_wierszach_i_darmowa_dostawa():
    z = zakup.podsumowanie(
        "Koszyk\nKawa\n32,00 zł\nDarmowa dostawa od 200 zł\nDostawa\nGRATIS\nDo zapłaty\n1 232,00 zł"
    )
    assert (z.razem, z.dostawa, z.pozycje) == ("1 232,00 zł", "0", ("Kawa: 32,00 zł",))
    assert (
        zakup.wartosc("76,00 zł") == zakup.wartosc("76 zł") == zakup.wartosc("PLN 76.00") != zakup.wartosc("7 600 zł")
    )
    en = zakup.na_karcie(zakup.podsumowanie(EN)).en
    assert "Delivery: 4.00 USD" in en and "Total to pay: 22.00 USD" in en


# --- programy na Macu -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("przycisk", ["Kup", "Złóż zamówienie", "Usuń konto", "Wyślij przelew"])
def test_na_macu_zakup_i_usuniecie_zawsze_na_karcie(na_macu, przycisk):
    mac, p = na_macu
    mac.uruchomione.add("Sklep")
    mac.wezly = [_Wezel(1, "Button", przycisk), _Wezel(2, "StaticText", "Razem: 76,00 zł")]
    prosba = "zrób to w tym programie, masz moją zgodę"
    p.slowa = (prosba,)
    a = {"aplikacja": "Sklep", "co": "zrobię to", "przycisk": przycisk, "komu": "Ania"}
    wynik, blad = narzedzia.wywolaj(p, "ekran_zatwierdz_krok", a | {narzedzia.ZGODA: prosba})
    assert not blad and "czeka na zgodę" in wynik and mac.klikniete == [], wynik
    if przycisk != "Usuń konto":
        assert "Razem do zapłaty: 76,00 zł" in szkice.szkic(p.szkice[-1]).podglad
    assert ("To na stałe" in szkice.szkic(p.szkice[-1]).podglad) == (przycisk == "Usuń konto")
    assert not ne._wysylka(a)  # zgoda na całe zadanie („wysyłać wiadomości”) też tego nie obejmuje


def test_na_macu_wyslanie_wiadomosci_na_prosbe_bez_karty(na_macu):
    mac, p = na_macu
    mac.wezly = [_Wezel(1, "Button", "Wyślij"), _Wezel(2, "StaticText", "Ania: na pewno kupić? razem 20 zł")]
    prosba = "napisz do Ani, że kupię mleko"
    p.slowa = (prosba,)
    a = {"aplikacja": "Signal", "co": "wyślę Ani: kupię mleko", "przycisk": "Wyślij", "komu": "Ania"}
    assert ne._wysylka(a)
    wynik, blad = narzedzia.wywolaj(p, "ekran_zatwierdz_krok", a | {narzedzia.ZGODA: prosba})
    assert not blad and "bez karty" in wynik and mac.klikniete, wynik


def test_na_macu_trwale_usuniecie_skrotem(na_macu):
    mac, p = na_macu
    p.slowa = ("usuń ten plik",)
    a = {
        "aplikacja": "Finder",
        "co": "usunę plik na stałe",
        "skrot": "cmd+alt+backspace",
        narzedzia.ZGODA: "usuń ten plik",
    }
    wynik, blad = narzedzia.wywolaj(p, "ekran_zatwierdz_krok", a)
    assert not blad and "czeka na zgodę" in wynik and mac.skroty == [], wynik
