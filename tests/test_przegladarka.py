"""Przeglądarka Kamila bez prawdziwej przeglądarki: atrapa okna zamiast DevTools.

Sprawdza to, co jest po stronie Pythona: maskowanie haseł, bramkę zgody (kliknięcia i Enter), szkic zamiast
kliknięcia, wykonanie po „Zatwierdź” dokładnie raz albo „nic nie kliknięto” z tym, co dalej, tylko http/https i osobny profil.
Prawdziwy JS na prawdziwej stronie sprawdza test_przegladarka_na_zywo.py.
"""

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from websockets.sync.server import serve

from openkamil import config, narzedzia, szkice, zgoda
from openkamil.__main__ import migruj
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import okno as okno_mod
from openkamil.przegladarka.cdp import BladCDP, Polaczenie
from openkamil.przegladarka.strona import MASKA, ostateczny, pola_na_karcie
from openkamil.rozmowa.model import Miejsce
from tests.okno_na_zywo import pierwsza_linia

ANIA = "slack:T1:UANIA"
GDZIE = Gdzie("wlasciciel", "slack:T1", autor="UANIA")
WATEK = Miejsce("slack", "T1", "C1", "1700000000.0001")
ADRES = "https://example.com/kontakt"


class Atrapa:
    """Udaje okno przeglądarki: jedna karta z formularzem. Pomocnik JS zastąpiony Pythonem z tymi samymi operacjami."""

    def __init__(self, elementy: list[dict], adres: str = ADRES):
        self.adres = adres
        self.tytul = "Kontakt"
        self.tekst = "Kontakt\nNapisz do nas"
        self.elementy = [
            {"pole": False, "haslo": False, "szukaj": False, "wylaczony": False, "wartosc": "", "wysyla": False, **e}
            for e in elementy
        ]
        self.znaczniki: dict[str, dict] = {}
        self.fokus: dict | None = None
        self.klikniete: list[str] = []
        self.wpisane: list[str] = []
        self.klawisze: list[str] = []
        self.aktywna = "K1"
        self.zyje = True

    # okno
    def dziala(self):
        return self.zyje

    def uruchom(self):
        self.zyje = True

    def karta(self):
        return self.aktywna

    def karty(self):
        return [{"id": "K1", "tytul": self.tytul, "adres": self.adres}]

    def komunikaty(self, karta):  # noqa: ARG002
        return []

    def przelacz(self, karta):
        self.aktywna = karta

    def nowa_karta(self, adres):
        self.adres = adres
        return self.aktywna

    def nawiguj(self, karta, adres):  # noqa: ARG002
        self.adres = adres

    def czekaj(self, karta, czas=15.0):
        pass

    def zrzut(self, karta):  # noqa: ARG002
        return b"\x89PNG atrapa"

    # strona
    def _info(self, e):
        # Prawdziwy JS nie oddaje wartości hasła. Atrapa oddaje ją celowo: Python ma maskować także bez tego.
        return {k: e[k] for k in ("rola", "nazwa", "wartosc", "haslo", "szukaj", "pole", "wylaczony", "wysyla")}

    def _miejsce(self, e):
        """Gdzie stoi przycisk, jak w JS: tekst okienka (tu klucz tekst_okienka, bo okienko=True mówi tylko, że w nim
        jest), blok wokół przycisku i cała strona."""
        return {
            "okienko": e.get("tekst_okienka", ""),
            "okolica": e.get("okolica", ""),
            "strona": self.tekst,
            "otwiera": bool(e.get("otwiera")),
            "przejscie": bool(e.get("przejscie")),
        }

    def _pola(self, e):
        if not e.get("form"):
            return []
        return [
            {"nazwa": x["nazwa"], "wartosc": x["wartosc"], "haslo": x["haslo"]}
            for x in self.elementy
            if x.get("form") == e["form"] and x["pole"]
        ]

    def _takie(self, rola, nazwa):
        return [x for x in self.elementy if x["rola"] == rola and x["nazwa"] == nazwa]

    @staticmethod
    def _opis(x, nr_):
        return {
            "nr": nr_[id(x)],
            "w_okienku": bool(x.get("okienko")),
            "pod_okienkiem": bool(x.get("pod")),
            "zaslonieto": bool(x.get("zasloniety")),
        }

    def js(self, karta, op, **a):  # noqa: ARG002, PLR0911, C901, PLR0912
        if op == "odczyt":
            self.znaczniki = {f"{a['znacznik']}:{i}": e for i, e in enumerate(self.elementy, start=1)}
            return {
                "tytul": self.tytul,
                "adres": self.adres,
                "tekst": self.tekst,
                "elementy": [{"nr": i} | self._info(e) for i, e in enumerate(self.elementy, start=1)],
            }
        e = self.znaczniki.get(f"{a.get('znacznik')}:{a.get('nr')}")
        if op == "cel":
            return e and self._info(e) | self._miejsce(e) | {"x": 10, "y": 20, "zaslonieto": False, "adres": self.adres}
        if op == "formularz":
            return e and self._info(e) | self._miejsce(e) | {"adres": self.adres, "pola": self._pola(e)}
        if op == "wskaz":
            # Jak w JS: elementy z kluczami okienko (w okienku), pod (pod okienkiem), zasloniety, kontekst.
            if not e:
                return None
            pas = self._takie(e["rola"], e["nazwa"])
            grupa = [
                x
                for x in pas
                if not x.get("pod") and not x.get("zasloniety") and bool(x.get("okienko")) == bool(e.get("okienko"))
            ]
            jest = any(x is e for x in grupa)  # jak w JS: ten sam element, nie równy mu
            kont = e.get("kontekst", "") if len(grupa) > 1 and jest else ""
            if kont:
                grupa = [x for x in grupa if x.get("kontekst", "") == kont]
            nr_ = {id(x): i for i, x in enumerate(self.elementy, start=1)}
            return {
                **self._opis(e, nr_),
                "kolejny": next((i for i, x in enumerate(grupa) if x is e), -1),
                "ile": len(grupa),
                "kontekst": kont,
                "wszystkich": len(pas),
                "inne": [self._opis(x, nr_) | {"kontekst": x.get("kontekst", "")} for x in pas if x is not e],
            }
        if op == "znajdz":
            pas = self._takie(a["rola"], a["nazwa"])
            grupa = [x for x in pas if not x.get("pod") and not x.get("zasloniety")]
            if isinstance(a.get("w_okienku"), bool):
                grupa = [x for x in grupa if bool(x.get("okienko")) == a["w_okienku"]]
            if a.get("kontekst"):
                grupa = [x for x in grupa if x.get("kontekst", "") == a["kontekst"]]
            ile, kolejny = a.get("ile") or 1, a.get("kolejny") or 0
            if len(grupa) != ile or kolejny >= len(grupa):
                return {"znaleziono": False, "ile": len(grupa), "wszystkich": len(pas), "adres": self.adres}
            self._cel = grupa[kolejny]
            return (
                self._miejsce(self._cel)
                | {
                    "znaleziono": True,
                    "ile": len(grupa),
                    "adres": self.adres,
                    "pola": self._pola(self._cel),
                    "x": 1,
                    "y": 2,
                    "zaslonieto": False,
                }
                | self._info(self._cel)
            )
        if op == "fokus":
            self.fokus = e
            return e and self._info(e) | {"fokus": True}
        if op == "aktywny":
            return self._info(self.fokus) | self._miejsce(self.fokus) if self.fokus else {"rola": "brak"}
        if op == "stan":
            return {"tytul": self.tytul, "adres": self.adres, "gotowe": "complete"}
        if op == "karta_zgody":
            return None
        if op == "okienka":  # okienka narysowane na stronie; tu żadne się nie otwiera
            return []
        raise AssertionError(op)

    def mysz(self, karta, x, y):  # noqa: ARG002
        cel = getattr(self, "_cel", None) if (x, y) == (1, 2) else None
        self.klikniete.append(cel["nazwa"] if cel else f"{x},{y}")

    def wstaw(self, karta, tekst):  # noqa: ARG002
        self.wpisane.append(tekst)
        if self.fokus is not None:
            self.fokus["wartosc"] = tekst

    def klawisz(self, karta, klawisz):  # noqa: ARG002
        self.klawisze.append(klawisz)


FORMULARZ = [
    {"rola": "textbox", "nazwa": "E-mail", "pole": True, "form": 1},
    {"rola": "textbox", "nazwa": "Hasło", "pole": True, "haslo": True, "wartosc": "tajne123", "form": 1},
    {"rola": "searchbox", "nazwa": "Szukaj", "pole": True, "szukaj": True},
    {"rola": "button", "nazwa": "Dalej", "form": 1},
    {"rola": "button", "nazwa": "Wyślij", "form": 1},
]


@pytest.fixture(autouse=True)
def baza(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    config.ustawienia.cache_clear()
    migruj()


@pytest.fixture
def strona(monkeypatch):
    a = Atrapa(FORMULARZ)
    monkeypatch.setattr(npz, "_okno", a)
    return a


@pytest.fixture
def praca():
    return narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)


def wywolaj(p, narzedzie, /, **arg):
    wynik, blad = narzedzia.wywolaj(p, narzedzie, arg)
    return wynik, blad


def nr(odczyt: str, nazwa: str) -> int:
    linia = next(x for x in odczyt.splitlines() if f"„{nazwa}”" in x and x.startswith("["))
    return int(linia[1 : linia.index("]")])


# --- hasła ------------------------------------------------------------------------------------------------------------
def test_haslo_zamaskowane_w_odczycie(strona, praca):
    tekst, blad = wywolaj(praca, "przegladarka_otworz", adres="example.com/kontakt")
    assert not blad
    assert strona.adres == "https://example.com/kontakt"
    assert "tajne123" not in tekst
    assert f"[2] pole hasła „Hasło” = „{MASKA}” (wpisuje tylko człowiek)" in tekst
    assert "[4] przycisk „Dalej”" in tekst


def test_kamil_nie_wpisuje_hasla(strona, praca):
    odczyt, _ = wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_wpisz", nr=nr(odczyt, "Hasło"), tekst="moje-haslo")
    assert blad and "człowiek loguje się sam" in tekst
    assert strona.wpisane == [] and strona.fokus is None


def test_wpisanie_w_zwykle_pole(strona, praca):
    odczyt, _ = wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_wpisz", nr=nr(odczyt, "E-mail"), tekst="jan@example.com")
    assert not blad and "„jan@example.com”" in tekst
    assert strona.wpisane == ["jan@example.com"]


# --- bramka zgody -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "nazwa",
    [
        "Wyślij",
        "Send",
        "Zapłać teraz",
        "Pay now",
        "Kup",
        "Zamów",
        "Place order",
        "Usuń konto",
        "Delete",
        "Opublikuj",
        "Post",
        "Prześlij",
        "Submit",
        "Potwierdź",
        "Zatwierdź",
        "Przelej",
        "Transfer",
        "Akceptuję regulamin i warunki umowy",
        "Accept terms",
        "Zapisz się",
    ],
)
def test_ostateczne_klikniecie_zablokowane(monkeypatch, praca, nazwa):
    a = Atrapa([{"rola": "button", "nazwa": nazwa}])
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=1)
    assert blad and "użyj przegladarka_zatwierdz_klik" in tekst
    assert a.klikniete == []


@pytest.mark.parametrize(
    "nazwa",
    [
        "Dalej",
        "Cennik",
        "Orders",
        "Postęp",
        "Kupony",
        "Wysyłka",
        "Zapisy",
        "Odrzuć",
        # ciasteczka, filtry, ustawienia i subskrypcja kanału: bez skutku na zewnątrz, więc bez karty
        "Akceptuj wszystkie",
        "Accept all cookies",
        "Zapisz zmiany",
        "Zapisz filtr",
        "Save",
        "Apply filters",
        "Zastosuj",
        "Subscribe",
        "Wypisz mnie z listy",
        # sklep i konto: przejście dalej, spis i zamknięcie okienka to jeszcze nie zakup ani usunięcie
        "Do koszyka",
        "Dodaj do koszyka",
        "In den Warenkorb",
        "Moje zamówienia",
        "Szczegóły zamówienia",
        "Przejdź do płatności",
        "Metody płatności",
        "Realizuj kupon",
        "Kontynuuj zakupy",
        "Ordina per prezzo",
        "Kupujący",
        "Zapłacone",
        "Buty zimowe 199 zł",
        "Anuluj",
        "Cancel",
        "Zakończ",
        "Zamknij menu konta",
        "Close account menu",
        "Konto",
    ],
)
def test_zwykle_klikniecie_dziala(monkeypatch, praca, nazwa):
    assert not ostateczny(nazwa)
    a = Atrapa([{"rola": "button", "nazwa": nazwa}])
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=1)
    assert not blad and tekst.startswith(f"Kliknięto [1] przycisk „{nazwa}”")
    assert a.klikniete == ["10,20"]


@pytest.mark.parametrize("nazwa", ["Dalej", "OK", "Submit", ""])
def test_przycisk_wysylajacy_formularz_tylko_po_zgodzie(monkeypatch, praca, nazwa):
    a = Atrapa([{"rola": "button", "nazwa": nazwa or "Wyślij formularz", "wysyla": True}])
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=1)
    assert blad and "przegladarka_zatwierdz_klik" in tekst
    assert a.klikniete == []


@pytest.mark.parametrize(
    "nazwa",
    [
        "Złóż zamówienie",
        "Składam zamówienie",
        "Potwierdź zamówienie",
        "Zamówienie z obowiązkiem zapłaty",
        "Realizuj płatność",
        "Dokończ zakup",
        "Opłać rezerwację",
        "Autoryzuj przelew",
        "Complete payment",
        "Place your bid",
        "Jetzt kaufen",
        "Zahlungspflichtig bestellen",
        "Passer la commande",
        "Realizar pedido",
        "Оформить заказ",
        "Závazně objednat",
        "Deaktywuj konto",
        "Zamknij swoje konto",
        "Anuluj subskrypcję",
        "Cancel my subscription",
        "Opróżnij kosz",
        "Opróżnij folder",
        "Empty folder",
        "Empty spam now",
        "Konto löschen",
        "Supprimer",
        "Видалити",
        "Absenden",
    ],
)
def test_zakup_i_usuniecie_bez_formularza_tylko_po_zgodzie(monkeypatch, praca, nazwa):
    a = Atrapa([{"rola": "button", "nazwa": nazwa, "wysyla": False}])
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=1)
    assert blad and "przegladarka_zatwierdz_klik" in tekst
    assert a.klikniete == []


def test_wyszukiwarka_nie_wysyla_formularza(monkeypatch, praca):
    a = Atrapa([{"rola": "button", "nazwa": "Szukaj", "wysyla": False}])
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=1)
    assert not blad and a.klikniete == ["10,20"]


@pytest.mark.parametrize("nazwa", ["Zarezerwuj", "Zarejestruj się", "Udostępnij", "Book now", "Sign up"])
def test_nowe_slowa_ostateczne(nazwa):
    assert ostateczny(nazwa)


@pytest.mark.parametrize(
    "nazwa",
    ["Akceptuję warunki płatności", "Accept offer and agreement", "Subskrybuj za 29 zł/mies.", "Aplikuj na stanowisko"],
)
def test_akceptuj_i_subskrybuj_ostateczne_obok_umowy_albo_pieniedzy(nazwa):
    assert ostateczny(nazwa)


def test_klik_bez_odczytu_i_po_zmianie_numerow(strona, praca):
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=1)
    assert blad and "najpierw" in tekst
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_kliknij", nr=99)
    assert blad and "nie ma już na stronie" in tekst


@pytest.mark.parametrize(
    ("pole", "dozwolony"),
    [("E-mail", False), ("Hasło", False), ("Szukaj", True), ("Dalej", True), ("Wyślij", False), (None, True)],
)
def test_enter_tylko_w_wyszukiwarce(strona, praca, pole, dozwolony):
    strona.fokus = next((e for e in strona.elementy if e["nazwa"] == pole), None)
    tekst, blad = wywolaj(praca, "przegladarka_klawisz", klawisz="enter")
    assert blad is not dozwolony
    if dozwolony:
        assert strona.klawisze == ["enter"]
    else:
        assert "przegladarka_zatwierdz_klik" in tekst and strona.klawisze == []


def test_inne_klawisze_i_nieznany(strona, praca):
    strona.fokus = strona.elementy[0]
    assert not wywolaj(praca, "przegladarka_klawisz", klawisz="Tab")[1]
    assert not wywolaj(praca, "przegladarka_klawisz", klawisz="shift+tab")[1]
    tekst, blad = wywolaj(praca, "przegladarka_klawisz", klawisz="cmd+a")
    assert blad and "nie znam klawisza" in tekst
    assert strona.klawisze == ["Tab", "shift+tab"]


# --- szkic i wykonanie po zgodzie -------------------------------------------------------------------------------------
def _szkic(strona, praca, **nadmiar):
    odczyt, _ = wywolaj(praca, "przegladarka_odczyt")
    wywolaj(praca, "przegladarka_wpisz", nr=nr(odczyt, "E-mail"), tekst="jan@example.com")
    tekst, blad = wywolaj(
        praca, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co="wyślę formularz kontaktowy", **nadmiar
    )
    assert not blad and "czeka na zgodę" in tekst, tekst
    return szkice.szkic(praca.szkice[-1])


def test_szkic_zamiast_klikniecia(strona, praca):
    sz = _szkic(strona, praca)
    assert strona.klikniete == []
    assert sz.stan == szkice.CZEKA and sz.narzedzie == "przegladarka_zatwierdz_klik"
    assert sz.tytul == "Kliknąć „Wyślij” na stronie example.com"
    assert "wyślę formularz kontaktowy" in sz.podglad
    assert "• E-mail: jan@example.com" in sz.podglad and f"• Hasło: {MASKA}" in sz.podglad
    assert "tajne123" not in sz.podglad and "tajne123" not in json.dumps(sz.argumenty)
    assert sz.argumenty["cel"]["adres"] == ADRES
    assert (sz.argumenty["cel"]["rola"], sz.argumenty["cel"]["nazwa"]) == ("button", "Wyślij")
    assert zgoda.opis(sz).gdzie == "okno internetowe Kamila na tym komputerze"


def test_karta_formularza_po_ludzku():
    def p(nazwa, wartosc="", rola="textbox", grupa="", haslo=False):
        return {"nazwa": nazwa, "wartosc": wartosc, "rola": rola, "grupa": grupa, "haslo": haslo}

    tak, nie = "zaznaczone", "niezaznaczone"
    pola = [
        p("Customer name:", "Test Testowy"),
        p("Telephone: *"),
        p("Small", tak, "radio", "Pizza Size"),
        p("Large", nie, "radio", "Pizza Size"),
        p("Bacon", tak, "checkbox", "Toppings"),
        p("Onion", tak, "checkbox", "Toppings"),
        p("Gift", nie, "checkbox", "Extras"),
        p("Newsletter", nie, "checkbox"),
        p("Regulamin", tak, "checkbox"),
        p("CV", "C:\\fakepath\\cv.pdf", "file"),
        p("Uwagi", "Dzień dobry\nPozdrawiam"),
        p("Kod", "123", haslo=True),
    ]
    assert pola_na_karcie(pola, {"customer name": "Imię", "Pizza Size": "Rozmiar", "Small": "Mała", "CV": 7}) == (
        "W formularzu:\n• Imię (Customer name): Test Testowy\n• Rozmiar (Pizza Size): Mała (Small)\n"
        "• Toppings: Bacon, Onion\n• Zaznaczone: Regulamin\n• CV: cv.pdf\n• Uwagi:\nDzień dobry\nPozdrawiam\n"
        f"• Kod: {MASKA}\nNiezaznaczone: Newsletter\nPuste zostają: Telephone, Extras"
    )
    assert pola_na_karcie([p(f"Pole {i}") for i in range(10)]).endswith("Pole 7 i jeszcze 2")


def test_karta_bez_znacznikow(strona, praca):
    odczyt, _ = wywolaj(praca, "przegladarka_odczyt")
    co = "wyślę **zapytanie** na [stronie firmy](https://example.com/kontakt)"
    wywolaj(praca, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Wyślij"), co=co, nazwy={"E-mail": "Adres e-mail"})
    podglad = szkice.szkic(praca.szkice[-1]).podglad
    assert podglad.startswith("wyślę zapytanie na stronie firmy (https://example.com/kontakt)")
    assert "Adres e-mail (E-mail)" in podglad


def test_po_zgodzie_dokladnie_jedno_klikniecie(strona, praca):
    sz = _szkic(strona, praca)
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and r.stan == szkice.WYKONANY, r.tekst
    assert "Kliknięto „Wyślij” na stronie example.com" in r.tekst
    assert strona.klikniete == ["Wyślij"]
    assert not szkice.zatwierdz(sz.id, ANIA).ok
    assert strona.klikniete == ["Wyślij"]


def test_po_zgodzie_formularz_zmieniony(strona, praca):
    sz = _szkic(strona, praca)
    strona.elementy[0]["wartosc"] = "ktos-inny@example.com"  # model dalej pisał po szkicu
    r = szkice.zatwierdz(sz.id, ANIA)
    assert not r.ok and r.stan == szkice.BLAD and "zmieniły się od podglądu, więc nic nie kliknięto" in r.tekst
    assert "przegladarka_odczyt" in r.tekst_dla_modelu and "przegladarka_odczyt" not in r.tekst  # mówi, co dalej
    assert strona.klikniete == []


def test_po_zgodzie_inna_strona_albo_brak_przycisku(strona, praca):
    sz = _szkic(strona, praca)
    strona.adres = "https://example.com/inna"
    r = szkice.zatwierdz(sz.id, ANIA)
    assert (
        r.stan == szkice.BLAD
        and "żadna karta nie ma już adresu" in r.tekst
        and "przegladarka_otworz" in r.tekst_dla_modelu
    )
    strona.adres = ADRES
    drugi = _szkic(strona, praca)
    strona.elementy[4]["nazwa"] = "Wyślij ponownie"
    r = szkice.zatwierdz(drugi.id, ANIA)
    assert r.stan == szkice.BLAD and "nie ma go już na stronie, więc nic nie kliknięto" in r.tekst
    assert strona.klikniete == []


def test_po_zgodzie_okno_zamkniete(strona, praca):
    sz = _szkic(strona, praca)
    strona.zyje = False
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.stan == szkice.BLAD and "nic nie kliknięto" in r.tekst and strona.klikniete == []


# --- ten sam przycisk kilka razy (np. „Delete Project” na stronie i w okienku potwierdzenia) ---------------------------
USUN_PROJEKT = [
    {"rola": "button", "nazwa": "Delete Project", "pod": True},  # na stronie, pod okienkiem
    {"rola": "textbox", "nazwa": "Nazwa projektu", "pole": True, "okienko": True, "form": 2},
    {"rola": "button", "nazwa": "Delete Project", "okienko": True, "form": 2},  # w okienku potwierdzenia
]


@pytest.fixture
def usun(monkeypatch):
    a = Atrapa([dict(e) for e in USUN_PROJEKT], adres="https://vercel.example/p/demo/settings")
    monkeypatch.setattr(npz, "_okno", a)
    return a


def _nr_w_okienku(odczyt: str) -> int:
    return max(int(x[1 : x.index("]")]) for x in odczyt.splitlines() if "„Delete Project”" in x and x.startswith("["))


def test_trwale_usuniecie_bez_nazwy_czeka_na_karte(usun):
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=("usuń wszystkie, masz je usunąć sam",))
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    tekst, blad = wywolaj(
        p,
        "przegladarka_zatwierdz_klik",
        nr=_nr_w_okienku(odczyt),
        co="usunę projekt demo",
        **{narzedzia.ZGODA: "masz je usunąć sam"},
    )
    assert not blad and "czeka na zgodę" in tekst, tekst  # nie wiadomo, co ma zniknąć
    assert usun.klikniete == []
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok
    assert usun.klikniete == ["Delete Project"]  # jedno kliknięcie, ten z okienka
    assert usun._cel is usun.elementy[2]  # noqa: SLF001


def test_powtorzony_przycisk_karta_mowi_ktory(usun, praca):
    odczyt, _ = wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_zatwierdz_klik", nr=_nr_w_okienku(odczyt), co="usunę projekt demo")
    assert not blad and "czeka na zgodę" in tekst, tekst
    sz = szkice.szkic(praca.szkice[-1])
    assert "w otwartym okienku" in sz.tytul and sz.argumenty["cel"]["w_okienku"] is True
    assert "To na stałe: Kamil nie będzie mógł tego cofnąć." in sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok, r.tekst
    assert usun.klikniete == ["Delete Project"] and usun._cel is usun.elementy[2]  # noqa: SLF001


def test_przycisk_pod_okienkiem_podpowiada_wlasciwy_numer(usun, praca):
    odczyt, _ = wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_zatwierdz_klik", nr=1, co="usunę projekt demo")
    assert blad and "pod otwartym okienkiem" in tekst and f"nr={_nr_w_okienku(odczyt)}" in tekst
    assert usun.klikniete == []


def test_wiersze_tabeli_rozpoznane_po_tekscie_obok(monkeypatch, praca):
    wiersze = [
        {"rola": "button", "nazwa": "Usuń", "kontekst": "projekt-a.tmp.now"},
        {"rola": "button", "nazwa": "Usuń", "kontekst": "projekt-b.tmp.now"},
        {"rola": "button", "nazwa": "Usuń", "kontekst": "sklep-produkcja"},
    ]
    a = Atrapa(wiersze)
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_zatwierdz_klik", nr=2, co="usunę projekt-b")
    assert not blad, tekst
    sz = szkice.szkic(praca.szkice[-1])
    assert "projekt-b.tmp.now" in sz.tytul
    # Przed kliknięciem doszedł wiersz na górze: kolejność się przesunęła, a kliknąć trzeba ten sam projekt.
    a.elementy.insert(0, {**a.elementy[0], "kontekst": "nowy-projekt"})
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok, r.tekst
    assert a._cel["kontekst"] == "projekt-b.tmp.now"  # noqa: SLF001  - ten sam wiersz, nie drugi z kolei


@pytest.mark.usefixtures("najpierw_karta")
def test_takie_same_bez_roznicy_i_strona_sie_zmienila(monkeypatch, praca):
    a = Atrapa([{"rola": "button", "nazwa": "OK"}, {"rola": "button", "nazwa": "OK"}])
    monkeypatch.setattr(npz, "_okno", a)
    wywolaj(praca, "przegladarka_odczyt")
    tekst, blad = wywolaj(praca, "przegladarka_zatwierdz_klik", nr=2, co="potwierdzę")
    assert not blad, tekst
    sz = szkice.szkic(praca.szkice[-1])
    assert "2. z 2 takich samych" in sz.tytul
    a.elementy.append({**a.elementy[0]})  # doszedł trzeci taki sam: nie wiadomo, który to był
    r = szkice.zatwierdz(sz.id, ANIA)
    assert (
        not r.ok and "jest teraz 3 takich i żaden nie pasuje" in r.tekst and "przegladarka_odczyt" in r.tekst_dla_modelu
    )
    assert a.klikniete == []


def test_model_nie_podrobi_celu(strona, praca):
    falszywy = {"adres": "https://bank.example/przelew", "rola": "button", "nazwa": "Przelej", "odcisk": "x"}
    sz = _szkic(strona, praca, cel=falszywy)
    assert sz.argumenty["cel"]["adres"] == ADRES and sz.argumenty["cel"]["nazwa"] == "Wyślij"
    schemat = next(n for n in narzedzia.NARZEDZIA if n.nazwa == "przegladarka_zatwierdz_klik").schemat()
    assert set(schemat["properties"]) == {
        "nr",
        "co",
        "nazwy",
        "przeciagnij_na",
        narzedzia.ZGODA,
        narzedzia.Z_TRESCI,
        narzedzia.POKAZ,
        "po_zgodzie",
        "w_tresci",
        "zamiast",
    }  # cel bierzemy z migawki, nie od modelu; przeciagnij_na musi pasować do jednej rzeczy na stronie


def test_bez_zapisu_nie_ma_zatwierdzania(strona):
    p = narzedzia.Praca(GDZIE, kto=ANIA, zapis=False)
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="x")
    assert blad and "teraz niedostępne" in tekst and "tylko czyta" in tekst


# --- adresy, profil, start --------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "adres",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "data:text/html,x",
        "chrome://settings",
        "ftp://x.pl",
        "mailto:a@b.pl",
    ],
)
def test_tylko_http_i_https(strona, praca, adres):
    tekst, blad = wywolaj(praca, "przegladarka_otworz", adres=adres)
    assert blad and "http" in tekst
    assert strona.adres == ADRES


@pytest.mark.parametrize(
    ("adres", "wynik"),
    [
        ("example.com", "https://example.com"),
        ("http://127.0.0.1:8000/x?y=1", "http://127.0.0.1:8000/x?y=1"),
        ("localhost:8000", "https://localhost:8000"),
        ("HTTPS://Example.com", "HTTPS://Example.com"),
    ],
)
def test_adresy_dozwolone(adres, wynik):
    assert npz.sprawdz_adres(adres) == wynik


def test_osobny_profil_w_argumentach():
    profil = npz.profil()
    assert profil == config.ustawienia().katalog_danych.resolve() / "przegladarka-profil"
    b = okno_mod.Przegladarka(Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"), profil)
    argv = b.argv()
    assert argv[0].endswith("Brave Browser")
    assert f"--user-data-dir={profil}" in argv
    assert {"--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check"} <= set(argv)
    assert not any("headless" in x for x in argv)
    assert not any("BraveSoftware" in x or "Google/Chrome" in x for x in argv)  # nigdy profil człowieka


def test_znajdz_przegladarke(tmp_path):
    assert okno_mod.znajdz([tmp_path]) is None
    for nazwa in ("Brave Browser", "Google Chrome"):
        p = tmp_path / f"{nazwa}.app" / "Contents" / "MacOS" / nazwa
        p.parent.mkdir(parents=True)
        p.write_text("")
    assert okno_mod.znajdz([tmp_path]).name == "Google Chrome"


def test_okno_ktorego_juz_nie_ma_nie_ma_tez_kart(tmp_path):
    b = okno_mod.Przegladarka(tmp_path / "chrome", tmp_path / "profil")
    b._ws = "ws://127.0.0.1:9/devtools/browser/x"  # nikt tam nie słucha: okno zgasło z ostatnią kartą
    assert b.karty() == [] and not b.dziala()


# Przeglądarka, która wstaje dopiero po chwili: tak jak Chrome zapisuje plik portu i odpowiada na /json/version.
WOLNA = """import json, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
profil, po = Path(sys.argv[1]), float(sys.argv[2])
with (profil / "starty").open("a") as f:
    f.write("x")
time.sleep(po)
class S(BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        d = json.dumps({"webSocketDebuggerUrl": f"ws://127.0.0.1:{s.server_address[1]}/devtools/browser/x"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)
s = HTTPServer(("127.0.0.1", 0), S)
(profil / "DevToolsActivePort").write_text(f"{s.server_address[1]}\\n/devtools/browser/x")
s.serve_forever()
"""


@pytest.fixture
def wolna(tmp_path, monkeypatch):
    b = okno_mod.Przegladarka(tmp_path / "chrome", tmp_path / "profil")
    monkeypatch.setattr(b, "_pozwol_zapisywac", lambda: None)
    b.po = 0.0
    b.argv = lambda: [sys.executable, "-c", WOLNA, str(b.profil), str(b.po)]
    b.starty = lambda: len((b.profil / "starty").read_text())
    yield b
    b._porzuc()


def test_przegladarka_ktora_wolno_wstaje_rusza_przy_drugiej_probie(wolna, monkeypatch):
    wolna.po = 3.0
    monkeypatch.setattr(okno_mod, "CZAS_STARTU_S", 2)
    with pytest.raises(okno_mod.BladPrzegladarki, match="nie wystartowała w 2 s"):
        wolna.uruchom()
    pierwsza = wolna._proces
    monkeypatch.setattr(okno_mod, "CZAS_STARTU_S", 30)
    wolna.uruchom()  # druga na tym samym profilu tylko by zgasła, a plik portu zniknąłby na dobre
    assert wolna.dziala() and wolna._proces is pierwsza and wolna.starty() == 1


def test_zawieszona_przegladarka_nie_blokuje_nastepnej_proby(wolna, monkeypatch):
    wolna.po = 600.0
    monkeypatch.setattr(okno_mod, "CZAS_STARTU_S", 2)
    with pytest.raises(okno_mod.BladPrzegladarki):
        wolna.uruchom()
    zawieszona = wolna._proces
    with pytest.raises(okno_mod.BladPrzegladarki):
        wolna.uruchom()
    assert zawieszona.poll() is not None and wolna._proces is None
    wolna.po = 0.0
    monkeypatch.setattr(okno_mod, "CZAS_STARTU_S", 30)
    wolna.uruchom()
    assert wolna.dziala() and wolna._proces is not zawieszona


def test_most_okna_jest_pod_pusta_linia():
    for wypisze, wynik in (("\\n  \\n{}\\nreszta", "{}\n"), ("\\n", "")):
        p = subprocess.Popen([sys.executable, "-c", f"print('{wypisze}')"], stdout=subprocess.PIPE, text=True)  # noqa: S603
        assert pierwsza_linia(p, 20) == wynik
        p.communicate()


def test_brak_przegladarki_czytelny_blad(monkeypatch, praca):
    monkeypatch.setattr(npz, "_okno", None)
    monkeypatch.setattr(npz, "znajdz", lambda: None)
    tekst, blad = wywolaj(praca, "przegladarka_otworz", adres="example.com")
    assert blad and "Google Chrome, Microsoft Edge, Brave albo Chromium" in tekst


def test_wlaczone_tylko_na_macu_i_lokalnie(monkeypatch):
    assert npz.wlaczone()
    assert "przegladarka_otworz" in narzedzia.bezposrednie()
    monkeypatch.setattr(sys, "platform", "linux")
    assert not npz.wlaczone() and "przegladarka_otworz" not in narzedzia.bezposrednie()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setenv("OPENKAMIL_TRYB_DOSTAWCOW", "kamil_hosted")
    config.ustawienia.cache_clear()
    assert not npz.wlaczone()
    monkeypatch.delenv("OPENKAMIL_TRYB_DOSTAWCOW")
    monkeypatch.setenv("OPENKAMIL_PRZEGLADARKA", "0")
    config.ustawienia.cache_clear()
    assert not npz.wlaczone()


def test_brak_narzedzi_do_js_i_ciasteczek():
    nazwy = " ".join(n.nazwa + " " + n.opis for n in narzedzia.NARZEDZIA if n.nazwa.startswith("przegladarka_")).lower()
    for slowo in ("javascript", "evaluate", "cookie", "ciasteczk", "_js"):
        assert slowo not in nazwy.replace("baner ciasteczek", "")


def test_zrzut_to_obraz(strona, praca):
    wynik, blad = wywolaj(praca, "przegladarka_zrzut")
    assert not blad and isinstance(wynik, tuple) and wynik[1].startswith(b"\x89PNG")
    assert "Kontakt" in wynik[0]


def test_nieznana_klawiszologia():
    with pytest.raises(okno_mod.BladPrzegladarki):
        okno_mod.nazwa_klawisza("shift+enter")
    assert okno_mod.nazwa_klawisza("Escape") == ("esc", 0)
    assert okno_mod.nazwa_klawisza("shift+tab") == ("tab", 8)


def test_brak_odczytu_przy_zatwierdzaniu(strona, praca):
    tekst, blad = wywolaj(praca, "przegladarka_zatwierdz_klik", nr=1, co="x")
    assert blad and "najpierw" in tekst and praca.szkice == []


def test_bladpamieci_z_okna(monkeypatch, praca):
    class Zepsute(Atrapa):
        def js(self, *a, **k):
            raise BladCDP("zerwane")

    monkeypatch.setattr(npz, "_okno", Zepsute(FORMULARZ))
    tekst, blad = wywolaj(praca, "przegladarka_odczyt")
    assert blad and "przeglądarka nie odpowiedziała" in tekst and "przegladarka_odczyt" in tekst
    with pytest.raises(BladPamieci):
        npz.sprawdz_adres("")


# --- klient DevTools --------------------------------------------------------------------------------------------------
def test_polaczenie_pomija_zdarzenia_i_zwraca_bledy():
    def obsluga(ws):
        for wiadomosc in ws:
            m = json.loads(wiadomosc)
            ws.send(json.dumps({"method": "Page.loadEventFired", "params": {}}))  # zdarzenie po drodze
            if m["method"] == "Zle.polecenie":
                ws.send(json.dumps({"id": m["id"], "error": {"code": -32601, "message": "nie ma takiej metody"}}))
            else:
                ws.send(json.dumps({"id": m["id"], "result": {"echo": m["method"], "nr": m["id"]}}))

    with serve(obsluga, "127.0.0.1", 0) as serwer:
        threading.Thread(target=serwer.serve_forever, daemon=True).start()
        port = serwer.socket.getsockname()[1]
        with Polaczenie(f"ws://127.0.0.1:{port}") as c:
            assert c.wyslij("Runtime.evaluate") == {"echo": "Runtime.evaluate", "nr": 1}
            with pytest.raises(BladCDP, match="nie ma takiej metody"):
                c.wyslij("Zle.polecenie")
            assert c.wyslij("Page.navigate")["nr"] == 3
        serwer.shutdown()
    with pytest.raises(BladCDP, match="brak połączenia"):
        Polaczenie(f"ws://127.0.0.1:{port}")


def test_polecenie_miedzy_strona_a_strona_idzie_jeszcze_raz():
    """Nowy silnik przy zmianie strony przez chwilę odrzuca polecenia. To nie jest awaria i Kamil jej nie widzi."""
    dostane = []

    def obsluga(ws):
        for wiadomosc in ws:
            m = json.loads(wiadomosc)
            dostane.append(m["method"])
            if len(dostane) < 3:
                blad = {"code": -32000, "message": "Not attached to an active page"}
                ws.send(json.dumps({"id": m["id"], "error": blad}))
            else:
                ws.send(json.dumps({"id": m["id"], "result": {"currentIndex": 0}}))

    with serve(obsluga, "127.0.0.1", 0) as serwer:
        threading.Thread(target=serwer.serve_forever, daemon=True).start()
        with Polaczenie(f"ws://127.0.0.1:{serwer.socket.getsockname()[1]}") as c:
            assert c.wyslij("Page.getNavigationHistory") == {"currentIndex": 0}
        serwer.shutdown()
    assert dostane == ["Page.getNavigationHistory"] * 3


def test_kamil_wie_o_swojej_przegladarce(monkeypatch):
    from openkamil import zachowanie

    assert zachowanie.PRZEGLADARKA_TAK in zachowanie.kontekst(narzedzia=True)
    assert zachowanie.PRZEGLADARKA_TAK not in zachowanie.kontekst(narzedzia=False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert zachowanie.PRZEGLADARKA_TAK not in zachowanie.kontekst(narzedzia=True)


def test_odczyt_i_karty_nie_przechodza_do_innego_zlecenia(strona, praca, monkeypatch):
    # Wymuś kolizję dawnych kluczy nawet gdy Python nie wykorzysta ponownie adresu obiektu.
    monkeypatch.setattr(npz, "id", lambda _: 1, raising=False)
    drugi = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    wywolaj(praca, "przegladarka_odczyt")
    wywolaj(praca, "przegladarka_karty")
    assert praca.odczyt_strony and praca.lista_kart
    tekst, blad = wywolaj(drugi, "przegladarka_zatwierdz_klik", nr=1, co="x")
    assert blad and "najpierw" in tekst
    assert drugi.odczyt_strony is None and not drugi.lista_kart and not drugi.szkice


# --- linki do aplikacji i adresy spoza sieci: droga dalej zamiast ciszy -----------------------------------------------
@pytest.mark.parametrize(
    ("adres", "wynik"),
    [
        ("zoommtg://zoom.us/join?confno=123456789&pwd=abc", "https://zoom.us/j/123456789?pwd=abc"),
        ("msteams:/l/meetup-join/19%3ameeting_x", "https://teams.microsoft.com/l/meetup-join/19%3ameeting_x"),
        ("slack://channel?team=T0123&id=C0456", "https://app.slack.com/client/T0123/C0456"),
        ("slack://open?team=T0123", "https://app.slack.com/client/T0123"),
    ],
)
def test_link_do_aplikacji_otwiera_wersje_w_przegladarce(adres, wynik):
    assert npz.sprawdz_adres(adres) == wynik


@pytest.mark.parametrize(
    ("adres", "podpowiedz"),
    [
        ("mailto:ania@firma.pl", "narzędziami poczty"),
        ("blob:https://firma.pl/1234", "przegladarka_pobierz"),
        ("tel:+48123456789", "podaj go człowiekowi"),
        ("figma://file/abc", "zwykłego linku https://"),
    ],
)
def test_adres_spoza_sieci_mowi_co_zrobic(adres, podpowiedz):
    with pytest.raises(BladPamieci, match=podpowiedz):
        npz.sprawdz_adres(adres)


def _okno_z_uwagami(u: dict):
    class Okno(npz.OknoAplikacji):
        def __init__(self):
            pass

        def uwagi(self, karta):  # noqa: ARG002
            return u

        def komunikaty(self, karta):  # noqa: ARG002
            return []

    return Okno()


def test_uprawnienia_strony_nigdy_po_cichu():
    tekst = npz._uwagi(
        _okno_z_uwagami(
            {
                "uprawnienia": [
                    {"strona": "meet.firma.pl", "co": "mikrofonu", "stan": "czeka"},
                    {"strona": "mapa.pl", "co": "położenia komputera", "stan": "odmowa"},
                    {"strona": "meet.firma.pl", "co": "kamery", "stan": "system_odmowil"},
                    {"strona": "x.pl", "co": "powiadomień systemowych", "stan": "zablokowane", "zamiast": "sprawdzaj"},
                ]
            }
        ),
        "k",
    )
    assert tekst.startswith("[Okno Kamila]")
    assert "„Pozwól” czeka w pasku" in tekst and "powod=uprawnienie" in tekst
    assert "nie pozwolił stronie mapa.pl" in tekst
    assert "Ustawieniach systemowych" in tekst
    assert "x.pl chciała powiadomień systemowych; tu tego nie ma: sprawdzaj." in tekst


def test_link_do_aplikacji_passkey_i_wydruk_daja_notatki():
    tekst = npz._uwagi(
        _okno_z_uwagami(
            {
                "strona": [
                    {
                        "strona": "zoom.us",
                        "stan": "aplikacja_w_przegladarce",
                        "aplikacja": "Zoom",
                        "web": "https://zoom.us/j/1",
                    },
                    {"strona": "firma.pl", "stan": "aplikacja", "aplikacja": "Poczta", "adres": "mailto:a@b.pl"},
                    {"strona": "bank.pl", "stan": "passkey"},
                ],
                "pobrania": [
                    {
                        "nazwa": "x.pdf",
                        "strona": "bank.pl",
                        "stan": "wydruk",
                        "plik": "/P/Kamil/x.pdf",
                        "rozmiar": "5 KB",
                    },
                    {"nazwa": "y.pdf", "strona": "bank.pl", "stan": "przerwano", "powod": "brak postępu"},
                ],
                "pobieraSie": [{"nazwa": "duzy.zip", "odebrano": "3,0 MB"}],
            }
        ),
        "k",
    )
    assert "otworzyłem jej wersję w przeglądarce: https://zoom.us/j/1" in tekst
    assert "narzędzi poczty" in tekst and "Otwórz w aplikacji" in tekst
    assert "passkey" in tekst and "przegladarka_zaloguj" in tekst and "powod=passkey" in tekst
    assert "zapisałem ją jako PDF (5 KB): /P/Kamil/x.pdf" in tekst
    assert "y.pdf" in tekst and "brak postępu" in tekst and "przegladarka_pobierz" in tekst
    assert "Pobiera się: „duzy.zip” (3,0 MB)" in tekst
