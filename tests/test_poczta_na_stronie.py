"""Maile wysyłane ze strony Gmaila albo Outlooka: ta sama zgoda na całe zadanie co poczta_wyslij."""

from types import SimpleNamespace

import pytest

from openkamil import narzedzia, szkice, zakres, zakres_strona, zgody
from openkamil.poczta import konta, w_przegladarce
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka import wybor
from tests.test_przegladarka import Atrapa
from tests.test_zakres import arkusz, dzien_pozniej, poczta, praca, zrob  # noqa: F401

KLIK = "przegladarka_zatwierdz_klik"
POLECENIE = "wysyłaj codziennie do 100 maili do osób z klienci.csv, bez przerwy"
GMAIL = "https://mail.google.com/mail/u/0/#inbox?compose=new"


class Poczta(Atrapa):
    """Okno pisania maila. `po`: co strona zrobi po kliknięciu „Wyślij”."""

    def __init__(self, komu, tresc="Dzień dobry, faktura na 500 zł czeka na zapłatę.", temat="Faktura", **k):
        przycisk = {"rola": "button", "nazwa": k.pop("przycisk", "Wyślij"), "form": 1}
        super().__init__(
            [{"rola": "textbox", "nazwa": "Treść", "pole": True, "form": 1, "wartosc": tresc}, przycisk], GMAIL
        )
        self.tytul = k.pop("tytul", "Odebrane (3) - biuro@test.local - Gmail")
        self.po = k.pop("po", "wyslano")
        self.mail = {
            "odbiorcy": [komu] if isinstance(komu, str) else komu,
            "bez_adresu": [],
            "pliki": [],
            "temat": temat,
        }
        self.mail |= {"tresc": tresc} | k
        self.pisze: list[str] = ["Ładowanie…"]

    def js(self, karta, op, **a):
        if op == "komunikaty":
            return list(self.pisze)
        w = super().js(karta, op, **a)
        if op in ("formularz", "znajdz") and w and w.get("znaleziono", True) and a.get("poczta"):
            pola = [{"nazwa": "Do", "wartosc": ", ".join(self.mail["odbiorcy"]), "haslo": False}, *w["pola"]]
            w |= {"mail": dict(self.mail), "pola": pola}
        return w | {"tytul": self.tytul} if op == "formularz" and w else w

    def mysz(self, karta, x, y):
        super().mysz(karta, x, y)
        if self.po == "wyslano":
            self.elementy.clear()
            self.pisze = ["Wysłano wiadomość"]
        elif self.po:
            self.pisze = [self.po]


@pytest.fixture(autouse=True)
def mac(monkeypatch):
    monkeypatch.setattr(npz, "sys", SimpleNamespace(platform="darwin"))  # tylko przeglądarka: pliki idą po systemowemu
    monkeypatch.setattr(npz, "CZEKANIE_NA_WYSLANIE", 0.9)


@pytest.fixture
def okno(monkeypatch):
    def pokaz(komu, **k):
        a = Poczta(komu, **k)
        monkeypatch.setattr(npz, "_okno", a)
        return a

    return pokaz


@pytest.fixture
def bez_skrzynki(monkeypatch):
    """Nic nie jest podłączone, za to człowiek jest zalogowany do Gmaila w przeglądarce Kamila."""
    monkeypatch.setattr(konta, "lista", lambda *_a: [])
    monkeypatch.setattr(konta, "adresy", lambda *_a: [])
    z = {"usluga": "gmail", "nazwa": "Gmail", "adres": "biuro@test.local", "strona": GMAIL, "kiedy": ""}
    monkeypatch.setattr(w_przegladarce, "zalogowane", lambda: [z])


def wyslij(p, a, co="wyślę maila") -> str:
    zrob(p, "przegladarka_odczyt")
    nr = next(i for i, e in enumerate(a.elementy, start=1) if e["rola"] == "button")
    return zrob(p, KLIK, nr=nr, co=co)


def zgoda(p, slowa=POLECENIE, **a) -> zakres.Zakres:
    wynik = zrob(p, "zadanie_zgoda", cytat=slowa, dzialania=["poczta_wyslij"], **a)
    assert "Zapisane" in wynik, wynik
    return zakres.zakresy(p)[0]


def test_trzy_dni_maili_ze_strony_bez_pytania(okno, arkusz):  # noqa: F811
    zapisz, czytaj = arkusz
    for dzien, osoba in enumerate(("a@firma.pl", "b@firma.pl", "nowy@firma.pl")):
        if dzien == 2:
            zapisz("a@firma.pl", "nowy@firma.pl")
        p = praca(POLECENIE)
        if not dzien:
            zgoda(p, zrodlo="klienci.csv", dziennie=100)
        czytaj(p)
        a = okno(osoba)
        wynik = wyslij(p, a)
        assert "bez karty" in wynik and a.klikniete == ["Wyślij"], wynik
        assert osoba in wynik and "biuro@test.local" in wynik and not p.szkice
        dzien_pozniej()


def test_ta_sama_osoba_nie_dostaje_drugi_raz_ze_strony_ani_ze_skrzynki(okno, arkusz, poczta):  # noqa: F811
    p = praca(POLECENIE)
    zgoda(p, zrodlo="klienci.csv")
    arkusz[1](p)
    assert "bez karty" in zrob(p, "poczta_wyslij", do="a@firma.pl", temat="Faktura", tresc="Dzień dobry")
    a = okno("a@firma.pl", tresc="Inna treść")
    assert "już to dostał" in wyslij(p, a) and a.klikniete == []
    b = okno("b@firma.pl")
    assert "bez karty" in wyslij(p, b)
    assert "już to dostał" in zrob(p, "poczta_wyslij", do="b@firma.pl", temat="Faktura", tresc="Znowu")


def test_kto_nie_jest_z_listy_czeka_na_karcie(okno, arkusz):  # noqa: F811
    p = praca(POLECENIE)
    zgoda(p, zrodlo="klienci.csv")
    arkusz[1](p)
    a = okno(["a@firma.pl", "obcy@zly.test"])
    wynik = wyslij(p, a)
    assert "poza zgodą na całe zadanie" in wynik and "obcy@zly.test" in wynik and a.klikniete == []
    sz = szkice.szkic(p.szkice[-1])
    assert "a@firma.pl, obcy@zly.test" in sz.podglad and "skrzynka biuro@test.local" in sz.podglad


@pytest.mark.parametrize(
    ("pola", "powod"),
    [
        ({"bez_adresu": ["Jan Kowalski"]}, "Jan Kowalski"),
        ({"odbiorcy": []}, "do kogo"),
        ({"przycisk": "Gotowe"}, "Gotowe"),
        ({"tresc": "", "temat": ""}, "tematu"),
    ],
)
def test_niepewne_okno_czeka_na_karcie(okno, arkusz, pola, powod):  # noqa: F811
    p = praca(POLECENIE)
    zgoda(p, zrodlo="klienci.csv")
    arkusz[1](p)
    a = okno(pola.pop("odbiorcy", "a@firma.pl"), **pola)
    wynik = wyslij(p, a)
    assert "poza zgodą" in wynik and powod in wynik and a.klikniete == [], wynik


def test_usuniecie_w_poczcie_pyta_mimo_zgody(okno, arkusz):  # noqa: F811
    p = praca(POLECENIE)
    zgoda(p, zrodlo="klienci.csv")
    arkusz[1](p)
    a = okno("a@firma.pl", przycisk="Usuń")
    assert "czeka na zgodę" in wyslij(p, a) and a.klikniete == []


def test_zgoda_na_formularze_nie_obejmuje_maili_a_podpowiedz_mowi_co_podac(okno):
    slowa = "wypełniaj formularze na https://firma.example"
    p = praca(slowa)
    zrob(p, "zadanie_zgoda", cytat=slowa, dzialania=[KLIK], komu=["firma.example"])
    a = okno("a@firma.pl")
    wynik = wyslij(p, a)
    assert "dzialania: poczta_wyslij" in wynik and a.klikniete == []


def test_zadanie_z_jednej_skrzynki_nie_idzie_z_innej(okno, arkusz, bez_skrzynki):  # noqa: F811
    p = praca(POLECENIE)
    zgoda(p, zrodlo="klienci.csv", skrzynka="Biuro@test.local")
    arkusz[1](p)
    a = okno("a@firma.pl", tytul="Odebrane - prywatna@test.local - Gmail")
    wynik = wyslij(p, a)
    assert "prywatna@test.local" in wynik and "otwórz tamtą" in wynik and not p.szkice and a.klikniete == []
    a = okno("a@firma.pl", tytul="Gmail")
    assert "nie widać, z której skrzynki" in wyslij(p, a) and a.klikniete == []
    a = okno("b@firma.pl")
    assert "bez karty" in wyslij(p, a)


def test_adres_w_temacie_nie_udaje_skrzynki(monkeypatch):
    monkeypatch.setattr(wybor, "konta", lambda _id: [])
    tytul = "Re - prywatna@test.local - Gmail - biuro@test.local - Gmail"
    assert npz._skrzynka("glowna", "mail.google.com", tytul) == "biuro@test.local"
    assert npz._skrzynka("glowna", "mail.google.com", "Pisz do prywatna@test.local") == ""
    monkeypatch.setattr(wybor, "konta", lambda _id: [{"strona": "mail.google.com", "login": "Biuro@test.local"}])
    assert npz._skrzynka("glowna", "mail.google.com", "Gmail") == "biuro@test.local"


def test_zatrzymane_zadanie_zatrzymuje_tez_strone(okno, arkusz):  # noqa: F811
    p = praca(POLECENIE)
    zgoda(p, zrodlo="klienci.csv")
    arkusz[1](p)
    zrob(p, "zadanie_zgoda", zatrzymaj=True)
    a = okno("a@firma.pl")
    assert "zatrzymał to zadanie" in wyslij(p, a) and a.klikniete == []


@pytest.mark.parametrize(
    "pisze", ["You have reached a limit for sending mail.", "Osiągnięto limit wysyłania wiadomości"]
)
def test_limit_na_stronie_wstrzymuje_reszte(okno, arkusz, pisze):  # noqa: F811
    p = praca(POLECENIE)
    zgoda(p, zrodlo="klienci.csv")
    arkusz[1](p)
    wynik = wyslij(p, okno("a@firma.pl", po=pisze))
    assert "limit dostawcy na dobę" in wynik and pisze in wynik, wynik
    b = okno("b@firma.pl")
    wyslij(p, b)
    assert b.klikniete == []


def test_okno_ktore_zostalo_to_niepewne_wyslanie(okno, arkusz):  # noqa: F811
    p = praca(POLECENIE)
    z = zgoda(p, zrodlo="klienci.csv")
    arkusz[1](p)
    a = okno("a@firma.pl", po="")
    wynik = wyslij(p, a)
    assert "nie potwierdziła wysłania" in wynik and "sprawdzenia" in wynik and a.klikniete == ["Wyślij"], wynik
    assert "już to dostał" in wyslij(p, a) and a.klikniete == ["Wyślij"]
    assert zakres.zakresy(p)[0].id == z.id


def test_bez_podlaczonej_skrzynki_zgoda_obejmuje_strone(okno, bez_skrzynki):
    slowa = "wysyłaj codziennie raport na szef@firma.pl"
    p = praca(slowa)
    assert narzedzia._po_nazwie("poczta_wyslij", p=p) is None
    zgoda(p, slowa, komu=["szef@firma.pl"])
    assert "bez karty" in wyslij(p, okno("szef@firma.pl"))
    raport = zrob(p, "zadanie_zgoda")
    assert "Ze strony poczty wysłane: 1" in raport


def test_zwykly_mail_ze_strony_ma_te_same_zgody_co_ze_skrzynki(okno):
    """Bez zgody na całe zadanie: karta z odbiorcą, a po kliknięciu ta osoba jest już znana."""
    p = praca("odpisz na maila od nowego klienta")
    a = okno("klient@firma.pl")
    assert "czeka na zgodę" in wyslij(p, a)
    r = szkice.zatwierdz(p.szkice[-1], p.zlecajacy)
    assert r.ok and a.klikniete == ["Wyślij"] and "Wysłano wiadomość" in r.tekst, r.tekst
    n = narzedzia._po_nazwie(KLIK, p=p)
    cel = {
        "cel": {"odbiorcy": ["mail:x@y.pl"], "niejasne": "", "mail": {"temat": "Hej", "tresc": "T", "pliki": ["a.pdf"]}}
    }
    d = n.dzialanie(p, cel)
    assert (d.rodzaj, d.odbiorcy, d.zalaczniki) == (zgody.MAIL, ("mail:x@y.pl",), ("a.pdf",))
    assert "mail:klient@firma.pl" in d.znani


def test_inny_przycisk_na_stronie_poczty_nie_ma_opisu():
    k = zakres_strona.klik({"nazwa": "Zastosuj", "adres": GMAIL, "pola": [], "mail": None})
    assert not k.mail and k.niejasne


def test_angielska_karta_nazywa_pola_maila_po_angielsku():
    """„Do” i „DW” dopisuje program, więc idą za językiem karty. Pole ze strony nazywa się tak jak na stronie."""
    from openkamil.przegladarka.strona import pola_na_karcie

    t = pola_na_karcie([{"nazwa": n, "wartosc": "x", "nasza": True} for n in ("Do", "DW", "Załączniki")])
    assert "• Do: x" in t and all(f"• {n}: x" in t.en for n in ("To", "Cc", "Attachments"))
    assert "• Do: y" in pola_na_karcie([{"nazwa": "Do", "wartosc": "y"}]).en
