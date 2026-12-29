"""Okienka stron (confirm, prompt, alert, „opuścić stronę?”) w narzędziach Kamila.

Atrapa okna zachowuje się jak prawdziwa karta: otwarte okienko zatrzymuje każde polecenie na niej. Prawdziwe strony w
Chrome i w oknie aplikacji sprawdza test_przegladarka_na_zywo.py, a stronę okna aplikacji desktop/okienka-strony.test.js.
"""

import pytest

from openkamil import dwa_teksty, narzedzia, szkice
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import dopytanie
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony
from openkamil.przegladarka.okienka import Okienka
from openkamil.przegladarka.strona import okienko_wymaga_zgody
from tests.test_przegladarka import ANIA, GDZIE, WATEK, Atrapa, nr, wywolaj
from tests.test_przegladarka import baza as baza  # noqa: PLC0414 - fixture (czyste ustawienia i baza)


class Strona(Atrapa):
    """Klik w przycisk otwiera okienko z `po_kliku[nazwa]`; odpowiedzi zbiera `odpowiedzi`."""

    def __init__(self, po_kliku: dict[str, list[dict]]):
        super().__init__([{"rola": "button", "nazwa": n} for n in po_kliku])
        self.po_kliku = {k: list(v) for k, v in po_kliku.items()}
        self.otwarte: dict | None = None
        self.nastepne: list[dict] = []
        self.odpowiedzi: list[tuple] = []
        self.teksty: list[str] = []
        self.powtorz = False
        self.licznik = 0

    def _nastepne(self):
        self.otwarte = None
        while self.nastepne:
            o = self.nastepne.pop(0)
            if o["typ"] == "komunikat":
                self.teksty.append(o["tekst"])
                continue
            self.licznik += 1
            self.otwarte = {"id": f"o{self.licznik}", "domyslny": "", "strona": "sklep.example", **o}
            return

    def _stoi(self):
        if self.otwarte:
            raise OkienkoStrony(self.otwarte)

    def js(self, karta, op, **a):
        self._stoi()
        wynik = super().js(karta, op, **a)
        if op == "cel" and wynik:
            self._cel, wynik = self.znaczniki[f"{a['znacznik']}:{a['nr']}"], wynik | {"x": 1, "y": 2}
        return wynik

    def mysz(self, karta, x, y):
        self._stoi()
        super().mysz(karta, x, y)
        self.nastepne = self.po_kliku.get(self.klikniete[-1], [])
        self._nastepne()
        self._stoi()

    def komunikaty(self, karta):  # noqa: ARG002
        t, self.teksty = self.teksty, []
        return t

    def odpowiedz_okienku(self, karta, id_, ok, tekst=""):  # noqa: ARG002
        if not self.otwarte or self.otwarte["id"] != id_:
            return {"jest": False, "powtorz": False}
        self.odpowiedzi.append((self.otwarte["tekst"], ok, tekst))
        self._nastepne()
        return {"jest": True, "powtorz": self.powtorz}


@pytest.fixture(autouse=True)
def bez_pamieci_zgod(monkeypatch):
    monkeypatch.setattr(npz, "OKIENKO_PO_CHWILI_S", 0.001)
    monkeypatch.setattr(npz, "USTALENIE_S", 0)
    npz._zatwierdzone.clear()
    npz._odrzucone.clear()
    npz._strona_przed.clear()


@pytest.fixture
def otworz(monkeypatch):
    def _otworz(po_kliku, slowa=()):
        s = Strona(po_kliku)
        monkeypatch.setattr(npz, "_okno", s)
        p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK, slowa=slowa)
        odczyt, blad = wywolaj(p, "przegladarka_otworz", adres="https://sklep.example/")
        assert not blad, odczyt
        return s, p, odczyt

    return _otworz


def pytanie(tekst, typ="pytanie", **a):
    return {"typ": typ, "tekst": tekst, **a}


def test_zwykle_pytanie_kamil_zalatwia_sam_i_widzi_strone_potem(otworz):
    s, p, odczyt = otworz({"Dalej": [pytanie("Twoja sesja wygasa. Zostać zalogowanym?")]})
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    assert not blad and "Treść okienka: „Twoja sesja wygasa." in tekst and "[1] przycisk „OK”" in tekst, tekst
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert not blad and "Kliknięto „OK” w okienku strony." in tekst and "Napisz do nas" in tekst, tekst
    assert s.odpowiedzi == [("Twoja sesja wygasa. Zostać zalogowanym?", True, "")]


def test_ostateczne_pytanie_czeka_na_czlowieka_a_odmowa_nie(otworz):
    s, p, odczyt = otworz({"Porządki": [pytanie("Czy na pewno usunąć 14 faktur?")]})
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Porządki"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and "usuwa na stałe" in tekst and "przegladarka_zatwierdz_klik" in tekst and s.odpowiedzi == []
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="usunę 14 faktur")
    assert not blad and "czeka na zgodę" in tekst, tekst
    sz = szkice.szkic(p.szkice[-1])
    assert sz.tytul == "Kliknąć „OK” w okienku strony sklep.example"
    assert "Strona pyta: „Czy na pewno usunąć 14 faktur?”" in sz.podglad and s.odpowiedzi == []
    assert "To na stałe: Kamil nie będzie mógł tego cofnąć." in sz.podglad
    r = szkice.zatwierdz(sz.id, ANIA)
    assert r.ok and "Kliknięto „OK” w okienku" in r.tekst, r.tekst
    assert [o[1] for o in s.odpowiedzi] == [True]

    s, p, odczyt = otworz({"Porządki": [pytanie("Czy na pewno usunąć 14 faktur?")]})
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Porządki"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=2)
    assert not blad and [o[1] for o in s.odpowiedzi] == [False], tekst


def test_karta_na_okienko_po_angielsku(otworz, monkeypatch):
    monkeypatch.setattr(narzedzia.Praca, "en", True)
    _, p, odczyt = otworz({"Porządki": [pytanie("Delete 14 invoices?", "pole")]})
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Porządki"))
    wywolaj(p, "przegladarka_wpisz", nr=3, tekst="DELETE")
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="I’ll delete 14 invoices")
    sz = szkice.szkic(p.szkice[-1])
    assert "The page asks: “Delete 14 invoices?”" in sz.podglad and "Kamil’s answer: “DELETE”" in sz.podglad
    assert "This is permanent: Kamil won’t be able to undo it." in sz.podglad
    assert not any(x in sz.podglad for x in ("Strona", "Odpowiedź", "To na stałe"))


def test_zgoda_na_klikniecie_obejmuje_dopytanie_strony(otworz):
    s, p, odczyt = otworz({"Usuń": [pytanie("Usunąć „Oferta 7”?"), pytanie("", "komunikat") | {"tekst": "Usunięto."}]})
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń"), co="usunę „Oferta 7”")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and "Strona zapytała jeszcze raz: „Usunąć „Oferta 7”?”, więc potwierdziłem." in r.tekst, r.tekst
    assert "komunikatem: „Usunięto.”. Jest już zamknięte" in r.tekst, r.tekst
    assert s.odpowiedzi == [("Usunąć „Oferta 7”?", True, "")]


def test_wynik_po_zgodzie_w_jezyku_karty_a_wskazowka_tylko_dla_modelu(otworz, monkeypatch):
    monkeypatch.setattr(narzedzia.Praca, "en", True)
    komunikat = pytanie("", "komunikat") | {"tekst": "Usunięto."}
    s, p, odczyt = otworz({"Usuń": [pytanie("Usunąć „Oferta 7”?"), komunikat]})
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń"), co="I’ll delete “Oferta 7”")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert "The page asked again: “Usunąć „Oferta 7”?”, so I confirmed it." in r.tekst, r.tekst
    assert "Teraz" not in r.tekst and [o[1] for o in s.odpowiedzi] == [True]

    s, p, odczyt = otworz({"Usuń": [pytanie("Usunąć wszystkie oferty?")]})
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń"), co="I’ll delete “Oferta 7”")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert "Not finished yet: the page asked “Usunąć wszystkie oferty?”. That’s more than this card" in r.tekst, r.tekst
    assert "przegladarka_" not in r.tekst and "Teraz" not in r.tekst
    assert "Zrób przegladarka_odczyt" in dwa_teksty.wynik_dla_modelu(szkice.szkic(p.szkice[-1]))
    assert [o[1] for o in s.odpowiedzi] == [False]

    s, p, odczyt = otworz({"Porządki": [pytanie("Delete 14 invoices?"), komunikat]})
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Porządki"))
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="I’ll delete 14 invoices")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and "Clicked “OK” in the pop-up “Delete 14 invoices?”. Now: " in r.tekst, r.tekst
    assert "The page showed a pop-up message: “Usunięto.”. It’s closed now." in r.tekst
    assert not any(x in r.tekst for x in ("Kliknięto", "Teraz", "Strona pokazała"))


def test_okienko_ktorego_juz_nie_ma_po_angielsku(otworz, monkeypatch):
    monkeypatch.setattr(narzedzia.Praca, "en", True)
    s, p, odczyt = otworz({"Porządki": [pytanie("Delete 14 invoices?")]})
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Porządki"))
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="I’ll delete 14 invoices")
    s.otwarte = None  # człowiek odpowiedział sam w oknie
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert "this pop-up is gone: someone answered it" in r.tekst and "okienka" not in r.tekst, r.tekst


ZGODA = narzedzia.ZGODA


@pytest.mark.parametrize(
    ("slowa", "pytanie_strony", "co", "na_karcie"),
    [
        ("zamów mi tę kawę", "Czy na pewno złożyć zamówienie za 76,00 zł?", "złożę zamówienie na kawę", "76,00 zł"),
        ("usuń ten plik", "Na pewno usunąć?", "usunę umowa.pdf", "Na pewno usunąć?"),
        ("opłać abonament", "Pay $22.00 now?", "opłacę abonament", "$22.00"),
        ("skasuj stare projekty", "Permanently delete 3 projects?", "skasuję 3 projekty", "3 projects"),
        ("tak, zrób to", "Kontynuować?", "zapłacę za rezerwację", "Łącznej kwoty nie widać"),
    ],
)
def test_zakup_i_usuniecie_w_okienku_na_karte_mimo_slow(otworz, slowa, pytanie_strony, co, na_karcie):
    s, p, odczyt = otworz({"Dalej": [pytanie(pytanie_strony)]}, slowa=(slowa,))
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and "przegladarka_zatwierdz_klik" in tekst, tekst
    if pytanie_strony != "Kontynuować?":  # o słowach nie mówi, bo i tak nic nie dadzą
        assert "słow" not in tekst and "zgoda_czlowieka" not in tekst, tekst
    for _ in range(2):
        tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co=co, **{ZGODA: slowa})
        assert not blad and "czeka na zgodę" in tekst and s.odpowiedzi == [], tekst
    assert na_karcie in szkice.szkic(p.szkice[-1]).podglad
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok and [o[1] for o in s.odpowiedzi] == [True]


def test_inne_ostateczne_pytanie_przechodzi_ze_slowami(otworz):
    s, p, odczyt = otworz({"Dalej": [pytanie("Wysłać zgłoszenie do biura?")]}, slowa=("wyślij to zgłoszenie",))
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    assert "przegladarka_zatwierdz_klik" in wywolaj(p, "przegladarka_kliknij", nr=1)[0] and s.odpowiedzi == []
    slowa = {ZGODA: "wyślij to zgłoszenie"}
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="wyślę zgłoszenie do biura", **slowa)
    assert not blad and not p.szkice and len(s.odpowiedzi) == 1, tekst


@pytest.mark.parametrize(
    ("okienko", "druga_karta"),
    [
        ("Czy na pewno złożyć zamówienie?", False),
        ("Czy na pewno złożyć zamówienie za 76 zł?", False),
        ("Na pewno?", False),
        ("Czy na pewno złożyć zamówienie za 96,00 zł?", True),
        ("Zamówić też „Ubezpieczenie przesyłki”?", True),
        ("Place the order?", False),
        ("Potwierdzić subskrypcję?", True),
        ("Złożyć zamówienie i zapisać kartę?", True),
        ("Na pewno usunąć wszystkie zamówienia?", True),
    ],
)
def test_jeden_zakup_to_jedna_karta(otworz, okienko, druga_karta):
    s, p, odczyt = otworz({"Zamawiam i płacę": [pytanie(okienko)]}, slowa=("zamów kawę",))
    s.tekst = "Podsumowanie\nKawa ziarnista: 64,00 zł\nDostawa: 12,00 zł\nRazem do zapłaty: 76,00 zł"
    a = {"nr": nr(odczyt, "Zamawiam i płacę"), "co": "zamówię kawę", ZGODA: "zamów kawę"}
    assert "czeka na zgodę" in wywolaj(p, "przegladarka_zatwierdz_klik", **a)[0]
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and [o[1] for o in s.odpowiedzi] == [not druga_karta], r.tekst
    assert ("zapytam osobno" in r.tekst) is druga_karta and ("więc potwierdziłem" in r.tekst) is not druga_karta
    if druga_karta:
        assert "przegladarka_zatwierdz_klik" in dwa_teksty.wynik_dla_modelu(szkice.szkic(p.szkice[-1]))


def test_odmowa_wiekszego_pytania_wraca_na_nowej_karcie_z_jego_trescia(otworz):
    """Strona pyta o całe konto po zgodzie na jedno zamówienie: Kamil odmawia, a nowa karta pokazuje to pytanie."""
    cale = "Usunąć na stałe całe konto i wszystkie zamówienia?"
    s, p, odczyt = otworz({"Usuń zamówienie Z-101": [pytanie(cale)]})
    klik = {"nr": nr(odczyt, "Usuń zamówienie Z-101")}
    wywolaj(p, "przegladarka_zatwierdz_klik", **klik, co="usunę zamówienie Z-101")
    assert "Strona pyta" not in szkice.szkic(p.szkice[-1]).podglad
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert f"strona zapytała „{cale}”" in r.tekst and [o[1] for o in s.odpowiedzi] == [False], r.tekst

    s.po_kliku["Usuń zamówienie Z-101"] = [pytanie(cale)]
    odczyt, _ = wywolaj(p, "przegladarka_odczyt")
    tekst, blad = wywolaj(p, "przegladarka_kliknij", **klik)
    assert blad and len(s.odpowiedzi) == 1, tekst  # bez karty dalej nic
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", **klik, co="usunę całe konto")
    assert not blad and f"Strona pyta: „{cale}”" in szkice.szkic(p.szkice[-1]).podglad, tekst
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and [o[1] for o in s.odpowiedzi] == [False, True], r.tekst


@pytest.mark.parametrize(
    ("po", "odpowiedzi"),
    [
        ("Usunąć konto?", [False]),  # nic o „wszystkim”, ale to inna rzecz
        ("Na pewno? Znikną wszystkie zamówienia.", [False]),
        ("Usunąć zamówienie Z-102?", [False]),
        ("Usunąć zamówienie Z-101? Zostaniesz obciążony kwotą 50 zł.", [False]),
        ("Permanently delete this order Z-101?", [False]),  # innym językiem niż karta: człowiek zobaczy to na nowej
        ("Czy na pewno chcesz trwale usunąć to zamówienie? Tej operacji nie można cofnąć.", [True]),
        ("Usunąć zamówienie? Przepadną punkty lojalnościowe.", []),  # dopisek czyta Kamil i to on decyduje
    ],
)
def test_co_strona_pyta_po_zgodzie_na_jedna_rzecz(otworz, po, odpowiedzi):
    s, p, odczyt = otworz({"Usuń zamówienie Z-101": [pytanie(po)]})
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń zamówienie Z-101"), co="usunę zamówienie Z-101")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and [o[1] for o in s.odpowiedzi] == odpowiedzi, r.tekst
    assert odpowiedzi or "strona dopytuje w okienku" in r.tekst


SERNIK_PL = {"kontekst": "Coś słodkiego na osób: 15 Ewa: sernik (na osób: 15) Popraw Usuń"}
SERNIK_EN = {"kontekst": "Something sweet for 15 Eve: cheesecake (for 15) Edit Delete"}


@pytest.mark.parametrize(
    ("przycisk", "co", "kontekst", "po", "potwierdza"),
    [
        ("Usuń", "usunę sernik Ewy (na 15 osób)", SERNIK_PL, "Czy na pewno usunąć wpis: sernik (Ewa)?", True),
        ("Usuń", "usunę sernik Ewy (na 15 osób)", {}, "Czy na pewno usunąć wpis: sernik (Ewa)?", True),
        ("Usuń", "usunę rezerwację Oli", {}, "Usunąć rekord Ola?", True),
        ("Delete", "I will delete Eve's cheesecake", SERNIK_EN, "Delete this entry: cheesecake (Eve)?", True),
        ("Delete", "I will delete Eve's cheesecake", {}, "Are you sure you want to delete this record?", True),
        # Inna osoba, inna rzecz, więcej rzeczy albo inna liczba: strona pyta o co innego niż karta.
        ("Usuń", "usunę sernik Ewy (na 15 osób)", SERNIK_PL, "Czy na pewno usunąć wpis: sernik (Jan)?", False),
        ("Usuń", "usunę rezerwację Oli", {}, "Usunąć wpis: Olaf?", False),
        ("Usuń", "usunę sernik Ewy (na 15 osób)", SERNIK_PL, "Usunąć wszystkie?", False),
        ("Usuń", "usunę sernik Ewy (na 15 osób)", SERNIK_PL, "Usunąć wszystkie wpisy?", False),
        ("Usuń", "usunę wpis Ewy", {}, "Usunąć wpisy?", False),
        ("Usuń", "usunę wpis Ewy", {}, "Usunąć wpis i konto?", False),
        ("Usuń", "usunę wpis Ewy", {}, "Usunąć 3 wpisy?", False),
        ("Delete", "I will delete Eve's entry", {}, "Delete entries?", False),
        ("Delete", "I will delete Eve's entry", {}, "Delete all?", False),
        ("Delete", "I will delete Eve's entry", {}, "Delete this folder?", False),
    ],
)
def test_na_pewno_o_te_sama_rzecz_miesci_sie_w_jednej_zgodzie(otworz, przycisk, co, kontekst, po, potwierdza):
    """Próba na żywo: strona nazwała rzecz „wpisem”, karta nie, więc po każdej zgodzie przychodziła następna karta."""
    s, p, _ = otworz({przycisk: [pytanie(po)]})
    if kontekst:  # kilka takich samych przycisków: na karcie jest wtedy wiersz, przy którym stoi ten właściwy
        s.elementy[0].update(kontekst)
        s.elementy.append({**s.elementy[0], "kontekst": "Kasia: pierogi"})
    odczyt = wywolaj(p, "przegladarka_odczyt")[0]
    tekst, blad = wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, przycisk), co=co)
    assert not blad, tekst
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and [o[1] for o in s.odpowiedzi] == [potwierdza], r.tekst
    assert ("zapytam osobno" in r.tekst) is not potwierdza, r.tekst


def test_zgoda_obejmuje_jedno_okienko(otworz):
    s, p, odczyt = otworz({"Usuń": [pytanie("Na pewno usunąć?"), pytanie("Usunąć też kopię?")]})
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń"), co="usunę umowa.pdf")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and "strona dopytuje w okienku „Usunąć też kopię?”" in r.tekst and len(s.odpowiedzi) == 1, r.tekst
    tekst, _ = wywolaj(p, "przegladarka_odczyt")
    assert "Usunąć też kopię?" in tekst and "bez drugiej zgody" not in tekst, tekst
    assert wywolaj(p, "przegladarka_kliknij", nr=1)[1] and len(s.odpowiedzi) == 1


class ZOkienkiem(Atrapa):
    """Klik w pierwszy przycisk otwiera okienko narysowane na stronie."""

    def __init__(self, nazwa, tekst, przyciski=("Anuluj", "Tak, usuń"), pola=0):
        super().__init__([{"rola": "button", "nazwa": nazwa}])
        self.okno = {
            "tekst": tekst,
            "pola": pola,
            "bylo": False,
            "przyciski": [self._guzik(x, i) for i, x in enumerate(przyciski)],
        }
        self.otwarte = False
        self.w_okienku = []

    @staticmethod
    def _guzik(nazwa, i):
        return {"rola": "button", "nazwa": nazwa, "x": 500, "y": i, "zaslonieto": False, "wylaczony": False}

    def js(self, karta, op, **a):
        if op == "okienka":
            return [self.okno] if self.otwarte else []
        return super().js(karta, op, **a)

    def mysz(self, karta, x, y):
        if x == 500:
            self.w_okienku.append(self.okno["przyciski"][y]["nazwa"])
            self.otwarte = False
            return
        super().mysz(karta, x, y)
        self.otwarte = True


@pytest.mark.parametrize(
    ("okienko", "klikniete", "zdanie"),
    [
        ({"tekst": "Usunąć na stałe zamówienie Z-101?"}, ["Tak, usuń"], "więc potwierdziłem: „Tak, usuń”."),
        ({"tekst": "Na pewno?", "przyciski": ("Nie", "Tak")}, ["Tak"], "więc potwierdziłem: „Tak”."),
        ({"tekst": "Usunąć na stałe całe konto i wszystkie zamówienia?"}, [], "zapytam osobno"),
        ({"tekst": "Usunąć konto?"}, [], "zapytam osobno"),
        ({"tekst": "Usunąć zamówienie Z-101?", "przyciski": ("Anuluj", "Tak, usuń wszystko")}, [], "zapytam osobno"),
        ({"tekst": "Usunąć zamówienie Z-101? Wpisz numer.", "pola": 1}, [], "Przyciski: „Anuluj”, „Tak, usuń”."),
        ({"tekst": "Dlaczego rezygnujesz?", "przyciski": ("Za drogo", "Pomiń")}, [], "Przyciski: „Za drogo”, „Pomiń”."),
    ],
)
def test_okienko_narysowane_na_stronie(baza, monkeypatch, okienko, klikniete, zdanie):  # noqa: ARG001
    s = ZOkienkiem("Usuń zamówienie Z-101", **okienko)
    monkeypatch.setattr(npz, "_okno", s)
    p = narzedzia.Praca(GDZIE, kto=ANIA, miejsce=WATEK)
    odczyt, _ = wywolaj(p, "przegladarka_otworz", adres="https://sklep.example/")
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń zamówienie Z-101"), co="usunę zamówienie Z-101")
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert r.ok and s.w_okienku == klikniete and s.klikniete == ["Usuń zamówienie Z-101"], r.tekst
    assert okienko["tekst"] in r.tekst and zdanie in r.tekst and "przegladarka_" not in r.tekst, r.tekst
    if not klikniete:
        dla_modelu = dwa_teksty.wynik_dla_modelu(szkice.szkic(p.szkice[-1]))
        assert "nie otwieraj strony od nowa" in dla_modelu, dla_modelu


@pytest.mark.parametrize("en", [False, True])
def test_karta_bledu_mowi_tylko_do_czlowieka(otworz, monkeypatch, en):
    monkeypatch.setattr(narzedzia.Praca, "en", en)
    s, p, odczyt = otworz({"Usuń": []})

    def milczy(*_):
        raise BladCDP("przeglądarka nie odpowiedziała na Input.dispatchMouseEvent w 20 s")

    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Usuń"), co="usunę umowa.pdf")
    monkeypatch.setattr(s, "mysz", milczy)
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    zle = ("Człowiek", "powtórz", "przegladarka_", "Input.", "zgadywania", "nie powtarzaj")
    assert not r.ok and not any(x in r.tekst for x in zle), r.tekst
    assert ("I don’t know yet whether it went through" if en else "nie wiem, czy strona je przyjęła") in r.tekst, (
        r.tekst
    )
    dla_modelu = dwa_teksty.wynik_dla_modelu(szkice.szkic(p.szkice[-1]))
    assert "przegladarka_odczyt" in dla_modelu and "Input.dispatchMouseEvent" in dla_modelu, dla_modelu

    monkeypatch.setattr(s, "karty", milczy)  # przed kliknięciem
    with pytest.raises(BladPamieci) as e:
        npz._zatwierdzony_klik(p, {"cel": {"adres": "a", "rola": "b", "nazwa": "c", "odcisk": "d"}})
    assert "powtórz" in e.value.dla_modelu and "powtórz" not in str(e.value)


@pytest.mark.parametrize(
    ("narzedzie", "a", "metoda"),
    [
        ("przegladarka_historia", {"co": "wstecz"}, "historia"),
        ("przegladarka_historia", {"co": "odswiez"}, "odswiez"),
        ("przegladarka_zamknij_karte", {}, "zamknij_karte"),
    ],
)
def test_wyjscie_ze_strony_konczy_wczesniejsza_zgode(otworz, narzedzie, a, metoda):
    s, p, odczyt = otworz({"Zamawiam i płacę": []})
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=nr(odczyt, "Zamawiam i płacę"), co="zamówię kawę")
    assert szkice.zatwierdz(p.szkice[-1], ANIA).ok and npz._zatwierdzone

    def strona_pyta(*_):
        s.nastepne = [pytanie("Na pewno?")]
        s._nastepne()
        s._stoi()

    setattr(s, metoda, strona_pyta)
    tekst, blad = wywolaj(p, narzedzie, **a)
    assert not blad and "Na pewno?" in tekst and "bez drugiej zgody" not in tekst, tekst
    assert not npz._zatwierdzone


def test_kwota_ze_strony_na_karcie_gdy_okienko_jej_nie_podaje(otworz):
    _, p, odczyt = otworz({"Dalej": [pytanie("Złożyć zamówienie?")]})
    npz._okno.tekst = "Twój koszyk\nKawa ziarnista: 64,00 zł\nDostawa: 12,00 zł\nRazem do zapłaty: 76,00 zł"
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    npz._okno.tekst = ""  # pod otwartym okienkiem strony nie da się czytać
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="złożę zamówienie")
    podglad = szkice.szkic(p.szkice[-1]).podglad
    assert "Strona pyta: „Złożyć zamówienie?”" in podglad and "Razem do zapłaty: 76,00 zł" in podglad, podglad
    assert "To na stałe" not in podglad  # zakup to nie usunięcie


def test_pole_w_okienku_od_wartosci_strony_do_odpowiedzi(otworz):
    s, p, odczyt = otworz({"Nowy folder": [pytanie("Nazwa folderu", "pole", domyslny="Nowy")]})
    tekst, _ = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Nowy folder"))
    assert "[3] pole „odpowiedź” = „Nowy”" in tekst, tekst
    assert wywolaj(p, "przegladarka_kliknij", nr=3)[1] and wywolaj(p, "przegladarka_wpisz", nr=1, tekst="x")[1]
    tekst, blad = wywolaj(p, "przegladarka_wpisz", nr=3, tekst="Faktury 2027")
    assert not blad and "„Faktury 2027”" in tekst
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert not blad and s.odpowiedzi == [("Nazwa folderu", True, "Faktury 2027")], tekst


def test_wyjscie_ze_strony_mowi_ze_trzeba_powtorzyc(otworz):
    s, p, odczyt = otworz({"Kontakt": [pytanie("", "wyjscie")]})
    tekst, _ = wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Kontakt"))
    assert "niezapisane zmiany" in tekst and "[1] przycisk „Wyjdź ze strony”" in tekst, tekst
    s.powtorz = True
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert not blad and "powtórz krok" in tekst, tekst


def test_okienko_zniklo_albo_stoi_na_drodze_kazdy_blad_mowi_co_dalej(otworz):
    s, p, odczyt = otworz({"Dalej": [pytanie("Odświeżyć stronę?")]})
    wywolaj(p, "przegladarka_kliknij", nr=nr(odczyt, "Dalej"))
    for narzedzie, a in (("przegladarka_klawisz", {"klawisz": "Enter"}), ("przegladarka_zrzut", {})):
        tekst, blad = wywolaj(p, narzedzie, **a)
        assert blad and "przegladarka_odczyt" in tekst, (narzedzie, tekst)
    assert "są: [1], [2]" in wywolaj(p, "przegladarka_kliknij", nr=9)[0]
    s.otwarte = None  # człowiek odpowiedział w pasku okna
    tekst, blad = wywolaj(p, "przegladarka_kliknij", nr=1)
    assert blad and "już nie ma" in tekst and "przegladarka_odczyt" in tekst
    assert not wywolaj(p, "przegladarka_odczyt")[1] and p.odczyt_strony.okienko is None


def test_szkic_na_okienko_ktorego_juz_nie_ma_nic_nie_klika(otworz):
    s, p, odczyt = otworz({"Zamów": [pytanie("Zamówić za 120 zł?")]})
    p.odczyt_strony = None
    s.nastepne = [pytanie("Zamówić za 120 zł?")]
    s._nastepne()
    wywolaj(p, "przegladarka_odczyt")
    wywolaj(p, "przegladarka_zatwierdz_klik", nr=1, co="zamówię")
    s.nastepne = [pytanie("Zamówić za 999 zł?")]
    s._nastepne()  # inne okienko w tym samym miejscu
    r = szkice.zatwierdz(p.szkice[-1], ANIA)
    assert not r.ok and "już nie ma" in r.tekst and s.odpowiedzi == [], r.tekst


@pytest.mark.parametrize(
    ("tekst", "typ", "wymaga"),
    [
        ("Czy na pewno chcesz usunąć ten wpis?", "pytanie", True),
        ("Are you sure you want to delete this?", "pytanie", True),
        ("Zapłacić 120 zł?", "pytanie", True),
        ("Na pewno?", "pytanie", True),  # skutku nie widać, więc pyta człowieka
        ("Kontynuować?", "pytanie", True),
        ("Twoja sesja wygasła. Odświeżyć stronę?", "pytanie", False),
        ("Leave this page?", "pytanie", False),
        ("Nazwa folderu", "pole", False),
        ("Wpisz USUŃ, żeby skasować konto", "pole", True),
        ("Usunąć szkic?", "wyjscie", False),
        ("Smazat tento soubor?", "pytanie", True),
    ],
)
def test_ktore_okienka_wymagaja_zgody(tekst, typ, wymaga):
    assert okienko_wymaga_zgody({"typ": typ, "tekst": tekst}) is wymaga


def test_zdarzenia_devtools_komunikat_zamyka_sie_sam_a_pytanie_czeka():
    o, zamkniete = Okienka(), []

    def otwarcie(typ, tekst, **a):
        m = {"method": "Page.javascriptDialogOpening", "params": {"type": typ, "message": tekst, **a}}
        return o.zdarzenie("K", m, lambda: zamkniete.append(tekst))

    assert otwarcie("alert", "Zapisano") is None and zamkniete == ["Zapisano"] and o.komunikaty("K") == ["Zapisano"]
    assert o.komunikaty("K") == [] and o.otwarte("K") is None
    d = otwarcie("prompt", "Ile?", defaultPrompt="1", url="https://sklep.example/a?b")
    assert (d["typ"], d["domyslny"], d["strona"]) == ("pole", "1", "sklep.example") and o.otwarte("K") == d
    o.zdarzenie("K", {"method": "Page.javascriptDialogClosed", "params": {}}, lambda: None)
    assert o.otwarte("K") is None and zamkniete == ["Zapisano"]


@pytest.mark.parametrize(
    ("tekst", "karta", "wiecej"),
    [
        ("Usunąć projekt „Alfa”? Wszystkie dane zostaną skasowane.", "usunę projekt alfa", False),
        ("Delete project Alfa? All data will be lost.", "delete project alfa", False),
        ("Na pewno? Znikną wszystkie zamówienia.", "usunę zamówienie z-101", True),
        ("Na pewno? Wszystkie dane zostaną skasowane.", "usunę zamówienie z-101", True),
        ("Usunąć zamówienie? Wszystkie dane klientów zostaną skasowane.", "usunę zamówienie z-101", True),
        ("Usunąć zamówienie? Znikną wszystkie zamówienia.", "usunę zamówienie z-101", True),
        ("Delete order? This deletes the entire account.", "delete order z-201", True),
        ("Usunąć wszystkie dane?", "usunę wszystkie dane", False),
    ],
)
def test_wszystko_w_okienku(tekst, karta, wiecej):
    assert dopytanie.wieksze(tekst, karta) is wiecej
