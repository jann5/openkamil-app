"""Zgoda raz na całe zadanie na stronach: formularze i wpisy bez kart, a strony, odbiorców i pieniędzy pilnuje kod."""

from types import SimpleNamespace

import pytest

from openkamil import narzedzia, szkice, zakres, zakres_strona
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from tests.test_przegladarka import Atrapa
from tests.test_zakres import arkusz, dzien_pozniej, poczta, praca, zrob  # noqa: F401

KLIK = "przegladarka_zatwierdz_klik"
POLECENIE = "codziennie wysyłaj raport przez formularz na https://www.firma.example/raport, bez przerwy"
RAPORT = [
    {"rola": "textbox", "nazwa": "Imię i nazwisko", "pole": True, "form": 1, "wartosc": "Jan Nowak"},
    {"rola": "textbox", "nazwa": "Treść", "pole": True, "form": 1, "wartosc": "Wszystko działa."},
    {"rola": "button", "nazwa": "Wyślij", "form": 1},
]


@pytest.fixture(autouse=True)
def mac(monkeypatch):
    monkeypatch.setattr(npz, "sys", SimpleNamespace(platform="darwin"))  # tylko przeglądarka: pliki idą po systemowemu


@pytest.fixture
def okno(monkeypatch):
    def pokaz(elementy=RAPORT, adres="https://firma.example/raport", tekst="", luzem=False):
        a = Atrapa([dict(e) for e in elementy], adres=adres)
        js = a.js

        def z_tekstem(karta, op, **k):
            w = js(karta, op, **k)
            return w | {"tekst": tekst, "luzem": luzem} if op == "formularz" and w else w

        a.js = z_tekstem
        monkeypatch.setattr(npz, "_okno", a)
        return a

    return pokaz


def kliknij(p, a, co="wyślę raport") -> str:
    zrob(p, "przegladarka_odczyt")
    nr = next(i for i, e in enumerate(a.elementy, start=1) if e["rola"] == "button")
    return zrob(p, KLIK, nr=nr, co=co)


def zgoda(p, slowa=POLECENIE, **a) -> zakres.Zakres:
    wynik = zrob(p, "zadanie_zgoda", cytat=slowa, dzialania=[KLIK], **a)
    assert "Zapisane" in wynik, wynik
    return zakres.zakresy(p)[0]


def test_trzy_dni_formularza_bez_pytania(okno):
    for dzien in range(3):
        a = okno()
        a.elementy[1]["wartosc"] = f"Dzień {dzien}"
        p = praca(POLECENIE)
        if not dzien:
            zgoda(p, komu=["https://www.firma.example/raport"])
        wynik = kliknij(p, a)
        assert "bez karty" in wynik and a.klikniete == ["Wyślij"], wynik
        assert not p.szkice
        dzien_pozniej()


def test_ten_sam_formularz_po_przerwaniu_nie_idzie_drugi_raz(okno):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno()
    kliknij(p, a)
    wynik = kliknij(praca(POLECENIE), a, co="innymi słowami")
    assert "dokładnie to samo" in wynik and a.klikniete == ["Wyślij"]
    a.elementy[1]["wartosc"] = "Poprawiona treść, bo strona zgłosiła błąd"
    assert "bez karty" in kliknij(p, a)


@pytest.mark.parametrize(
    "adres",
    ["https://inna.example/raport", "https://firma.example.zly.test/raport", "https://nie-firma.example/raport"],
)
def test_inna_strona_czeka_na_karcie(okno, adres):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno(adres=adres)
    wynik = kliknij(p, a)
    assert "poza zgodą na całe zadanie" in wynik and a.klikniete == [] and len(p.szkice) == 1


def test_poddomena_tej_samej_strony_wchodzi(okno):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno(adres="https://formularze.firma.example/krok-1")
    assert "bez karty" in kliknij(p, a)


@pytest.mark.parametrize(
    ("zmiana", "co", "reszta"),
    [
        ({"nazwa": "Zapłać 49 zł"}, "wyślę", {}),
        ({"nazwa": "Zamawiam"}, "wyślę", {}),
        ({"nazwa": "Usuń konto"}, "wyślę", {}),
        ({"nazwa": "Podpisz umowę"}, "wyślę", {}),
        ({"nazwa": "Dalej"}, "opłacę fakturę", {}),
        ({"nazwa": "Dalej"}, "wyślę", {"tekst": "Podsumowanie\nDo zapłaty: 129,00 zł"}),
        ({"nazwa": "Potwierdź"}, "wyślę", {"adres": "https://firma.example/koszyk/dostawa"}),
        *(
            ({"nazwa": n}, "wyślę", {})
            for n in (
                "Złóż zamówienie",
                "Składam zamówienie",
                "Potwierdź zamówienie",
                "Wyślij zamówienie",
                "Zamówienie z obowiązkiem zapłaty",
                "Realizuj płatność",
                "Deaktywuj konto",
                "Jetzt kaufen",
                "Zahlungspflichtig bestellen",
                "Konto löschen",
                "Supprimer",
            )
        ),
        # kwota przy znanym słowie wysłania, bez „razem” przed nią i w każdym zapisie
        *(
            ({}, "wyślę", {"tekst": t})
            for t in ("Gesamt 49,00 €", "Cena 49 zł", "Total $ 49", "€49", "1 299,00 PLN", "Summe 49,- €", "149 Kč")
        ),
    ],
)
def test_platnosc_usuniecie_i_umowa_pytaja_mimo_zgody(okno, zmiana, co, reszta):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno([*RAPORT[:2], RAPORT[2] | zmiana], **reszta)
    wynik = kliknij(p, a, co=co)
    assert "czeka na zgodę" in wynik and "zadanie_zgoda" not in wynik and a.klikniete == []


@pytest.mark.parametrize("pole", [{"nazwa": "Kwota", "wartosc": "20"}, {"nazwa": "PIN", "wartosc": "x", "haslo": True}])
def test_pole_z_pieniedzmi_albo_haslem_pyta(okno, pole):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno([RAPORT[0] | pole, *RAPORT[1:]])
    assert "czeka na zgodę" in kliknij(p, a) and a.klikniete == []


def test_osoba_w_formularzu_musi_byc_w_zadaniu(okno):
    slowa = "zapraszaj codziennie ola@test.local na https://firma.example"
    p = praca(slowa)
    zgoda(p, slowa, komu=["firma.example", "ola@test.local"])
    zapros = [RAPORT[0] | {"nazwa": "E-mail", "wartosc": "obcy@zly.test"}, RAPORT[2] | {"nazwa": "Zaproś"}]
    a = okno(zapros)
    assert "obcy@zly.test nie jest odbiorcą" in kliknij(p, a) and a.klikniete == []
    a = okno([zapros[0] | {"wartosc": "ola@test.local"}, zapros[1]])
    assert "bez karty" in kliknij(p, a)


@pytest.mark.parametrize(
    ("elementy", "reszta"),
    [
        ([RAPORT[1], RAPORT[2]], {"adres": "https://firma.example/czat/ola"}),  # rozmowa z kimś, a nie z tą stroną
        (RAPORT, {"luzem": True, "adres": "https://firma.example/messages/7"}),
        ([RAPORT[1], RAPORT[2] | {"nazwa": "Udostępnij"}], {}),  # komuś, a nie wiadomo komu
        ([RAPORT[1], RAPORT[2] | {"nazwa": "Zaproś"}], {}),
        ([RAPORT[1], RAPORT[2] | {"nazwa": "Przekaż dalej"}], {}),
    ],
)
def test_strona_nazwana_w_zleceniu_nie_mowi_do_ktorej_osoby(okno, elementy, reszta):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno(elementy, **reszta)
    assert "czeka na zgodę" in kliknij(p, a) and a.klikniete == []


@pytest.mark.parametrize(
    ("slowa", "nazwa", "adres", "idzie"),
    [
        ("napisz do Oli na firma.example, że będę o 9", "Wyślij", "https://firma.example/czat/ola", True),
        ("napisz do Oli na firma.example, że będę o 9", "Odpowiedz", "https://firma.example/czat/ola", True),
        ("napisz do Oli na firma.example, że będę o 9", "Wyślij", "https://firma.example/czat/ewa", False),
        ("napisz na czacie firma.example, czy jest termin", "Wyślij", "https://firma.example/czat", True),
        ("wyślij zgłoszenie na firma.example", "Wyślij", "https://firma.example/czat", False),
        ("napisz do Oli na whatsappie, że będę o 9", "Wyślij", "https://web.whatsapp.com/", False),  # nie widać z kim
        ("udostępnij ten raport na firma.example", "Udostępnij", "https://firma.example/raport", True),
        ("zapraszaj zespół na firma.example", "Zaproś", "https://firma.example/zespol", True),
        ("wrzuć zdjęcie na instagram.com", "Udostępnij", "https://instagram.com/create", True),
        ("odpowiadaj na komentarze na facebook.com", "Odpowiedz", "https://facebook.com/firma", True),
        ("odpisz Oli na whatsappie", "Odpowiedz", "https://web.whatsapp.com/", False),
        ("codziennie klikaj dalej na https://firma.example/publikuj", "Opublikuj", "https://inna.example/", False),
        ("opublikuj wpis na facebook.com", "Opublikuj", "https://facebook.com/", True),
        ("wyślij wniosek przez formularz na firma.example", "Wyślij", "https://firma.example/raport", True),
    ],
)
def test_zlecenie_nazywa_rozmowe_albo_czynnosc(okno, slowa, nazwa, adres, idzie):
    p = praca(slowa)
    a = okno([RAPORT[1], RAPORT[2] | {"nazwa": nazwa}], adres=adres)
    wynik = kliknij(p, a)
    assert (a.klikniete == [nazwa]) is idzie and ("czeka na zgodę" in wynik) is not idzie, wynik


@pytest.mark.parametrize(("pole", "idzie"), [("Napisz do Ola Nowak", True), ("Napisz do Ewa Lis", False)])
def test_rozmowce_widac_po_polu_wiadomosci(okno, pole, idzie):
    p = praca("napisz do Oli na whatsappie, że będę o 9")
    a = okno([RAPORT[1] | {"nazwa": pole}, RAPORT[2]], adres="https://web.whatsapp.com/")
    kliknij(p, a)
    assert (a.klikniete == ["Wyślij"]) is idzie


def test_nic_nie_widac_ale_strona_jest_w_zleceniu(okno):
    """Zgoda na całe zadanie tego nie obejmuje, więc liczy się samo zlecenie: strona, którą nazwało, wystarcza."""
    potwierdz = [RAPORT[2] | {"nazwa": "Potwierdź"}]
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno(potwierdz)
    kliknij(p, a)
    assert a.klikniete == ["Potwierdź"]


@pytest.mark.parametrize("nazwa", ["Weiter", "Dalej", "OK", "Jatka", "Potwierdź"])
def test_nieznany_przycisk_w_zleconym_formularzu_to_zwykly_krok(okno, nazwa):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno([*RAPORT[:2], RAPORT[2] | {"nazwa": nazwa}])
    assert "bez karty" in kliknij(p, a) and a.klikniete == [nazwa]
    a = okno([*RAPORT[:2], RAPORT[2] | {"nazwa": nazwa}], tekst="Do zapłaty: 129,00 zł")
    assert "czeka na zgodę" in kliknij(p, a) and a.klikniete == []


@pytest.mark.parametrize("nazwa", ["Zarezerwuj", "Wyślij", "Opublikuj"])
def test_przycisk_do_obcych_na_niewskazanej_stronie_pyta(okno, nazwa):
    a = okno([*RAPORT[:2], RAPORT[2] | {"nazwa": nazwa}], adres="https://inna.example/raport")
    assert "czeka na zgodę" in kliknij(praca(POLECENIE), a) and a.klikniete == []


@pytest.mark.parametrize("nazwa", ["Wyślij zgłoszenie", "Opublikuj", "Dodaj ogłoszenie", "Zapisz", "Send", "Absenden"])
def test_znane_slowo_wyslania_idzie_samo(okno, nazwa):
    p = praca(POLECENIE)
    zgoda(p, komu=["firma.example"])
    a = okno(
        [*RAPORT[:2], RAPORT[2] | {"nazwa": nazwa}], tekst="Mamy 25 lat doświadczenia i 3 euroregiony. Tel. 22 100"
    )
    assert "bez karty" in kliknij(p, a) and a.klikniete == [nazwa]


def test_wpis_w_bloku_bez_formularza(okno):
    slowa = "publikuj codziennie wpis na firma.example"
    p = praca(slowa)
    zgoda(p, slowa, komu=["firma.example"])
    a = okno([RAPORT[1], RAPORT[2] | {"nazwa": "Opublikuj"}], luzem=True)
    assert "bez karty" in kliknij(p, a, co="opublikuję wpis")


def test_strony_z_listy_takze_nowe(okno, arkusz):  # noqa: F811
    slowa = "wysyłaj zapytanie przez formularz kontaktowy do firm z klienci.csv"
    p = praca(slowa)
    zapisz, czytaj = arkusz
    zapisz("https://www.alfa.example/kontakt")
    zgoda(p, slowa, grupa="firmy z klienci.csv", zrodlo="klienci.csv")
    czytaj(p)
    a = okno(adres="https://alfa.example/kontakt")
    assert "bez karty" in kliknij(p, a)
    dzien_pozniej()
    zapisz("https://www.alfa.example/kontakt", "beta.example")
    p = praca(slowa)
    czytaj(p)
    a = okno(adres="https://beta.example/")
    assert "bez karty" in kliknij(p, a)
    a = okno(adres="https://alfa.example/kontakt")
    assert "już to dostał" in kliknij(p, a) and a.klikniete == []  # firma z listy dostaje to raz
    a = okno(adres="https://gamma.example/kontakt")
    assert "nie widzę gamma.example" in kliknij(p, a) and a.klikniete == []


def test_strony_nie_da_sie_dopisac_bez_slow_osoby(okno, monkeypatch):
    slowa = "wystawiaj codziennie ogłoszenie na sklepik"
    p = praca(slowa)
    n = narzedzia._po_nazwie("zadanie_zgoda", p=p)
    with pytest.raises(ValueError, match="nie podała strony zly.example"):
        narzedzia._uruchom(p, n, {"cytat": slowa, "dzialania": [KLIK], "komu": ["zly.example"]})
    with pytest.raises(ValueError, match="nie podała strony sklepik.example"):
        narzedzia._uruchom(p, n, {"cytat": slowa, "dzialania": [KLIK], "komu": ["sklepik.example"]})
    okno()
    id_ = wybor.widoczne(p)[0]["id"]
    wybor.zapisz_konto(id_, "www.sklepik.example", "jan")
    assert zgoda(p, slowa, komu=["sklepik.example"]).odbiorcy == {"strona:sklepik.example"}


def test_zgoda_na_jeden_formularz_u_dostawcy_nie_obejmuje_innych(okno):
    baza = "https://formularze.example/d/e/"
    slowa = f"wypełniaj codziennie {baza}1FAIpQLSd0abcdefgh12345/viewform"
    p = praca(slowa)
    zgoda(p, slowa, komu=[f"{baza}1FAIpQLSd0abcdefgh12345/viewform"])
    a = okno(adres=f"{baza}1FAIpQLSd0abcdefgh12345/formResponse")
    assert "bez karty" in kliknij(p, a)
    a = okno(adres=f"{baza}1FAIpQLSd0zzzzzzzz99999/viewform")
    assert "poza zgodą" in kliknij(p, a) and a.klikniete == []


def test_karta_sprzed_zgody_znika_a_klik_idzie_sam(okno, najpierw_karta):
    p, a = praca(POLECENIE), okno()
    wynik = kliknij(p, a)
    assert "czeka na zgodę" in wynik and "zadanie_zgoda" in wynik
    stary = p.szkice[0]
    zgoda(p, komu=["firma.example"])
    assert not p.szkice and szkice.szkic(stary) is None
    assert "bez karty" in kliknij(p, a) and a.klikniete == ["Wyślij"]


@pytest.mark.parametrize(
    ("adres", "strona"),
    [
        ("https://www.Firma.PL:443/a/b?x=1#y", "strona:firma.pl"),
        ("firma.com.pl", "strona:firma.com.pl"),
        ("https://żółw.example/", "strona:xn--w-uga1v8h.example"),
        ("https://jan@zly.test/firma.pl", "strona:zly.test"),
    ],
)
def test_nazwa_strony(adres, strona):
    assert zakres_strona.strona(adres) == strona


def test_strony_w_tekscie_i_szersze():
    assert zakres_strona.z_tekstu("jan.nowak@firma.pl, www.alfa.pl/x i <https://b.pl|b.pl>.") == {
        "strona:alfa.pl",
        "strona:b.pl",
    }
    assert zakres_strona.szersze("strona:a.b.firma.com.pl") == [
        "strona:a.b.firma.com.pl",
        "strona:b.firma.com.pl",
        "strona:firma.com.pl",
    ]
    assert zakres_strona.szersze("strona:127.0.0.1") == ["strona:127.0.0.1"]
