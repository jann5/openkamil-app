"""Karta klienta: składa się z pamięci i list, liczy wpłaty, nie myli firm i nie wynosi prywatnych rzeczy. Dane fikcyjne."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from openkamil import listy, narzedzia, pamiec, pamiec_encje
from openkamil.app import utworz_api
from openkamil.karta_klienta import karta, klienci, placone, role
from openkamil.pamiec import WLASCICIEL, Gdzie
from tests.test_listy import DM, KANAL, OLA, OLA_DM, baza, praca, uzyj  # noqa: F401

DZIS = date(2026, 12, 10)
FAKTURY = [
    {"nazwa": "Numer"},
    {"nazwa": "Klient"},
    {"nazwa": "Kwota brutto", "typ": "kwota"},
    {"nazwa": "Termin płatności", "typ": "data"},
    {"nazwa": "Zapłacona", "typ": "tak_nie"},
]
SPRAWY = [
    {"nazwa": "Klient"},
    {"nazwa": "Zadanie"},
    {"nazwa": "Do kiedy", "typ": "data"},
    {"nazwa": "Zrobione", "typ": "tak_nie"},
    {"nazwa": "Opiekun"},
]


def lista(nazwa, kolumny, wiersze, p=None, **k):
    t = uzyj(p or praca(OLA), "lista_zaloz", nazwa=nazwa, kolumny=kolumny, wiersze=wiersze, **k)
    assert "wiersz" in t, t


def widok(*kolumny, nazwa="Faktury", opis=""):
    ks = tuple(listy.Kolumna(n, t, tuple(o)) for n, t, o in kolumny)
    return type("W", (), {"kolumny": ks, "nazwa": nazwa, "opis": opis})()


def faktury(p=None, **k):
    lista("Faktury", FAKTURY, [
        {"Numer": "FV 1/12", "Klient": "Nowak Sp. z o.o.", "Kwota brutto": 1200, "Termin płatności": "2026-12-01"},
        {"Numer": "FV 2/12", "Klient": "NOWAK", "Kwota brutto": "300,50", "Termin płatności": "2026-12-20"},
        {"Numer": "FV 3/11", "Klient": "Nowak", "Kwota brutto": 500, "Termin płatności": "2026-11-20", "Zapłacona": True},
        {"Numer": "FV 4/12", "Klient": "Nowak Transport", "Kwota brutto": 9000, "Termin płatności": "2026-12-02"},
    ], p, **k)  # fmt: skip


# --- znaczenie kolumn -------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("tekst", "wynik"),
    [
        ("zapłacona", "tak"),
        ("Niezapłacona", "nie"),
        ("nie zapłacono", "nie"),
        ("Do zapłaty", "nie"),
        ("częściowo zapłacona", "czesc"),
        ("po terminie", "nie"),
        ("wysłana", "nie"),
        ("anulowana", "anulowane"),
        ("Paid", "tak"),
        ("unpaid", "nie"),
        ("Partially paid", "czesc"),
        ("overdue", "nie"),
        ("w toku", None),
        ("", None),
    ],
)
def test_status_platnosci(tekst, wynik):
    assert placone(tekst) == wynik


def test_role_kolumn_po_polsku_i_angielsku():
    r = role(widok(("Numer faktury", "tekst", ()), ("Kontrahent", "tekst", ()), ("NIP klienta", "tekst", ()),
                   ("Kwota netto", "kwota", ()), ("Kwota brutto", "kwota", ()), ("Data wystawienia", "data", ()),
                   ("Termin", "data", ()), ("Status", "wybor", ("wystawiona", "zapłacona"))))  # fmt: skip
    assert (r.klient, r.kwota, r.numer) == ("Kontrahent", "Kwota brutto", "Numer faktury")
    assert (r.termin, r.zaplacono, r.platnosci, r.zadania) == ("Termin", "Status", True, False)
    r = role(widok(("Invoice number", "tekst", ()), ("Customer", "tekst", ()), ("Amount EUR", "kwota", ()),
                   ("Due date", "data", ()), ("Paid", "tak_nie", ())))  # fmt: skip
    assert (r.klient, r.kwota, r.termin, r.zaplacono) == ("Customer", "Amount EUR", "Due date", "Paid") and r.platnosci
    r = role(widok(("Klient", "tekst", ()), ("Etap", "wybor", ("oferta", "wygrana", "przegrana")), ("Wartość", "kwota", ()),
                   ("Następny krok", "tekst", ()), ("Data następnego kontaktu", "data", ()), nazwa="Szanse"))  # fmt: skip
    assert (r.krok, r.kiedy_krok, r.platnosci, r.zadania) == ("Następny krok", "Data następnego kontaktu", False, False)
    assert role(widok(("Zadanie", "tekst", ()), ("Zrobione", "tak_nie", ()))).zadania


def test_koszty_to_nie_naleznosci():
    kolumny = (("Firma", "tekst", ()), ("Kwota", "kwota", ()), ("Zapłacono", "tak_nie", ()))
    assert role(widok(*kolumny)).platnosci and not role(widok(*kolumny, nazwa="Koszty 2026")).platnosci


# --- karta ------------------------------------------------------------------------------------------------------------
def test_karta_sklada_sie_sama_i_nie_myli_firm():
    faktury()
    lista("Sprawy", SPRAWY, [
        {"Klient": "Nowak", "Zadanie": "Wysłać umowę", "Do kiedy": "2026-12-12", "Opiekun": "Ola"},
        {"Klient": "Nowak", "Zadanie": "Zadzwonić", "Do kiedy": "2026-12-05", "Zrobione": True},
        {"Klient": "Nowak Transport", "Zadanie": "Cudza sprawa", "Do kiedy": "2026-12-01"},
    ])  # fmt: skip
    lista("Kontakty", [{"nazwa": "Firma"}, {"nazwa": "Osoba kontaktowa"}, {"nazwa": "Telefon"}, {"nazwa": "E-mail"},
                       {"nazwa": "Opiekun"}, {"nazwa": "Uwagi"}],
          [{"Firma": "Nowak", "Osoba kontaktowa": "Anna Przykładowa", "Telefon": "600 100 200", "E-mail": "anna@nowak.example",
            "Opiekun": "Ola", "Uwagi": "woli rano"}])  # fmt: skip
    pamiec_encje.zapisz_encje(OLA, "klient", "Nowak", opis="biuro rachunkowe")
    pamiec.zapisz_fakt(OLA, "Nowak płaci w 14 dni", encje=["klient: Nowak"])
    pamiec.zapisz_fakt(OLA, "Dla Nowaka oferta do piątku", rodzaj="ustalenie", kto_obiecal="Ola",
                       termin=datetime(2026, 12, 11, 12, tzinfo=UTC), encje=["klient: Nowak"])  # fmt: skip
    pamiec.zapisz_fakt(OLA, "Nowak Transport zmienia adres")
    pamiec.zapisz_fakt(OLA, "Nowak poleca nas firmie Nowak Transport")

    k = karta(OLA, "nowak", DZIS)
    assert (k.nazwa, k.opis) == ("Nowak", "biuro rachunkowe")
    assert [(x.rodzaj, x.wartosc) for x in k.kontakt] == [
        ("osoba", "Anna Przykładowa"), ("telefon", "600 100 200"), ("email", "anna@nowak.example")]  # fmt: skip
    assert [(s.tekst, s.termin.day, s.kto) for s in k.kroki] == [
        ("Dla Nowaka oferta do piątku", 11, "Ola"), ("Wysłać umowę", 12, "Ola")]  # fmt: skip
    assert [s.tekst for s in k.zrobione] == ["Zadzwonić"]
    assert (k.kroki[1].kolumna, k.kroki[1].gotowe, k.kroki[1].skad.wiersz) == ("Zrobione", True, 1)
    [s] = k.sumy
    assert (s.waluta, s.zostalo, s.po_terminie, s.zaplacono) == ("PLN", Decimal("1500.5"), 1200, 500)
    assert [x.nazwa for x in k.wplaty] == ["FV 1/12", "FV 2/12", "FV 3/11"]
    assert [w.tekst for w in k.wiedza] == ["Nowak poleca nas firmie Nowak Transport", "Nowak płaci w 14 dni"]
    [inna] = k.inne
    assert inna.skad.nazwa == "Kontakty" and [c.nazwa for c, _ in inna.wiersze[0][1]] == ["Opiekun", "Uwagi"]


def test_wplaty_czesciowe_waluty_i_ta_sama_faktura_dwa_razy():
    kolumny = [{"nazwa": "Faktura"}, {"nazwa": "Klient"}, {"nazwa": "Kwota", "typ": "kwota"}, {"nazwa": "Waluta"},
               {"nazwa": "Wpłacono", "typ": "kwota"}, {"nazwa": "Status"}]  # fmt: skip
    lista("Rozliczenia", kolumny, [
        {"Faktura": "A/1", "Klient": "Kos", "Kwota": 1000, "Wpłacono": 400, "Status": "częściowo"},
        {"Faktura": "A/2", "Klient": "Kos", "Kwota": 200, "Waluta": "EUR", "Status": "wysłana"},
        {"Faktura": "A/3", "Klient": "Kos", "Kwota": 70, "Status": "anulowana"},
    ])  # fmt: skip
    lista("Faktury 2", FAKTURY, [
        {"Numer": "A/1", "Klient": "Kos", "Kwota brutto": 1000, "Zapłacona": True},
        {"Numer": "A/9", "Klient": "Kos", "Kwota brutto": 50, "Zapłacona": True},
    ])  # fmt: skip
    k = karta(OLA, "Kos", DZIS)
    sumy = {s.waluta: (s.zostalo, s.zaplacono) for s in k.sumy}
    assert sumy["EUR"] == (200, 0) and sumy["PLN"] == (0, 1050)  # A/1 raz, według świeższej listy
    assert {x.nazwa for x in k.wplaty} == {"A/1", "A/2", "A/9"}


def test_nieznany_status_nie_wchodzi_do_sumy():
    kolumny = [{"nazwa": "Klient"}, {"nazwa": "Kwota", "typ": "kwota"},
               {"nazwa": "Status", "typ": "wybor", "opcje": ["zapłacona", "u księgowej"]}]  # fmt: skip
    lista("Faktury", kolumny, [{"Klient": "Kos", "Kwota": 100, "Status": "u księgowej"}, {"Klient": "Kos", "Kwota": 40, "Status": "zapłacona"}])  # fmt: skip
    k = karta(OLA, "Kos", DZIS)
    assert k.bez_statusu == 1 and k.sumy[0].zaplacono == 40 and k.sumy[0].zostalo == 0


def test_kontakt_z_tekstu_bez_pomylki_z_numerem_konta():
    pamiec_encje.zapisz_encje(OLA, "klient", "Kos")
    pamiec.zapisz_fakt(OLA, "Kos: telefon do biura 601 202 303, NIP 123-456-32-18, pisać na biuro@kos.example")
    k = karta(OLA, "Kos", DZIS)
    assert {(x.rodzaj, x.wartosc) for x in k.kontakt} == {
        ("telefon", "601 202 303"), ("nip", "123-456-32-18"), ("email", "biuro@kos.example")}  # fmt: skip


def test_spis_klientow_z_pamieci_i_list():
    faktury()
    pamiec_encje.zapisz_encje(OLA, "klient", "Żuk")
    pamiec_encje.zapisz_encje(OLA, "osoba", "Jan Przykładowy")
    pamiec.zapisz_fakt(OLA, "Żuk: oddać próbki", rodzaj="ustalenie", termin=datetime(2026, 12, 1, 12, tzinfo=UTC),
                       encje=["klient: Żuk"])  # fmt: skip
    assert {(k.nazwa, k.po_terminie) for k in klienci(OLA, DZIS)} == {
        ("Nowak", True), ("Nowak Transport", True), ("Żuk", True)}  # fmt: skip
    assert not any(k.po_terminie for k in klienci(OLA, date(2026, 11, 1)))


# --- prywatność -------------------------------------------------------------------------------------------------------
def test_osobiste_rzeczy_nie_ida_na_kanal():
    faktury(praca(OLA_DM, DM), dla_zespolu=False)
    pamiec.zapisz_fakt(OLA_DM, "Nowak: TAJNE", "osoba")
    pamiec.zapisz_fakt(OLA, "Nowak lubi krótkie maile")
    prywatnie = karta(OLA_DM, "Nowak", DZIS, DM)
    assert prywatnie.sumy and {w.tekst for w in prywatnie.wiedza} == {"Nowak: TAJNE", "Nowak lubi krótkie maile"}
    assert next(w for w in prywatnie.wiedza if "TAJNE" in w.tekst).skad.prywatne
    kanal = karta(OLA, "Nowak", DZIS, KANAL, prywatnie=False)
    assert not kanal.sumy and [w.tekst for w in kanal.wiedza] == ["Nowak lubi krótkie maile"]


def test_kamil_dostaje_policzone_rozliczenie(monkeypatch):
    from openkamil import o_kliencie

    faktury()
    monkeypatch.setattr(o_kliencie, "ZRODLA", tuple(z for z in o_kliencie.ZRODLA if z[1] is o_kliencie._rozliczenie))
    t, blad = narzedzia.wywolaj(praca(OLA), "klient_sprawdz", {"nazwa": "Nowaka"})
    assert not blad and "zostało do zapłaty: 1 500,50 zł" in t and "zapłacono 500,00 zł" in t


# --- okno -------------------------------------------------------------------------------------------------------------
@pytest.fixture
def okno():
    with TestClient(
        utworz_api(), base_url="http://localhost", client=("127.0.0.1", 50000), headers={"X-OpenKamil": "1"}
    ) as c:
        yield c


def test_okno(okno):
    ja = Gdzie(WLASCICIEL, None, autor="aplikacja")
    faktury(praca(ja, None))
    assert okno.get("/ai/klienci", params={"dzis": "2026-12-10"}).json()[0]["po_terminie"] is True
    k = okno.get("/ai/klienci/karta", params={"nazwa": "nowak", "dzis": "2026-12-10"}).json()
    assert k["sumy"] == [{"waluta": "PLN", "zostalo": 1500.5, "po_terminie": 1200.0, "zaplacono": 500.0}]
    assert [w["spozniona"] for w in k["wplaty"]] == [True, False, False] and k["wplat_razem"] == 3
    r = okno.get("/ai/klienci/karta", params={"nazwa": "Nikt taki"}, headers={"Accept-Language": "en"})
    assert r.status_code == 404 and "all clients" in r.json()["detail"]
