"""Zgoda na wysyłanie obejmuje zwykłą treść, także terminy i obietnice. Oferta, umowa, zobowiązanie pieniężne, dane, cudze
źródło, nowy odbiorca i wyjątek dalej czekają na karcie, a karta mówi, czego zgoda nie obejmuje."""

from __future__ import annotations

import pytest

from openkamil import decyzje, narzedzia, szkice, zgody
from openkamil.decyzje import NIE_PYTAJ, PYTAJ, WYSYLKA, Wpis
from openkamil.poczta import w_przegladarce
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.zgody import Dzialanie
from tests.test_decyzje import KTO
from tests.test_poczta_na_stronie import Poczta
from tests.test_rutyny import swiat  # noqa: F401
from tests.test_rutyny_cicho import bez_sieci, dzien, kamil  # noqa: F401
from tests.test_wpis_na_kanal import C, czytaj, zadanie, zespol  # noqa: F401
from tests.test_zakres import poczta  # noqa: F401
from tests.test_zgoda_zapisz import SOC, _kanaly, d, odmowa, praca, zapisz  # noqa: F401

pytestmark = pytest.mark.usefixtures("zespol", "poczta")

OLA, NOWA = "ola.wojcik@biblioteka.test", "nowa@firma.pl"
STALE = f"Maile do Oli z biblioteki, {OLA}, wysyłaj od teraz bez pytania"
NA_OLE = {"rodzaj": "mail", "nazwa": "Oli", "id": OLA}
TERMIN = "Dzień dobry, 8 stycznia przyjadę 40 minut przed przedstawieniem i potrzebuję jednego gniazdka."
ZWYKLE = [
    TERMIN,
    "Odeślę książki jutro do 12:00, obiecuję.",
    "Ustaliliśmy, że spotykamy się w czwartek o 17. Zrobię listę gości do środy.",
    "I promise to send the photos tomorrow. The deadline is Friday.",
]
PYTA = [
    ("Oferta: 20 biletów po 35 zł za sztukę, rabat 10%.", "ofertę lub cenę"),
    ("W załączeniu umowa do podpisu na wynajem sali.", "umowę"),
    ("Obiecuję, że zapłacę 500 zł do piątku.", "zobowiązanie pieniężne"),
    ("Dajemy dwuletnią gwarancję na sprzęt.", "zobowiązanie pieniężne"),
    ("Mój PESEL to 44051401359.", "dane"),
    ("Hasło do panelu: Kot!4821xz", "hasło, PIN lub klucz"),
]
WZMIANKI = PYTA[:2]


@pytest.fixture(autouse=True)
def mac(monkeypatch):
    monkeypatch.setattr("sys.platform", "darwin")
    monkeypatch.setattr(npz, "CZEKANIE_NA_WYSLANIE", 0.9)


def zgoda(slowa: str = STALE, **a) -> None:
    zapisz(praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, NA_OLE, jak_dlugo="na_stale", slowa_na_stale="od teraz", **a))


def wyslij(p, tresc: str = TERMIN, **a) -> str:
    pola = {"do": OLA, "temat": "Przedstawienie", "tresc": tresc, **a}
    return narzedzia._uruchom(p, narzedzia._po_nazwie("poczta_wyslij", p=p), pola)


def powod(p) -> str:
    return szkice.szkic(p.szkice[-1]).powod or ""


# --- poczta -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tresc", ZWYKLE)
def test_zwykla_tresc_z_terminem_idzie_sama(poczta, tresc):  # noqa: F811
    zgoda()
    p = praca("napisz Oli z biblioteki, co ustaliliśmy", "2000.1")
    wynik = wyslij(p, tresc)
    assert "bez karty" in wynik and p.szkice == [] and poczta == [OLA], wynik


@pytest.mark.parametrize(("tresc", "czego"), PYTA)
def test_nienazwane_ryzyko_dalej_pyta_i_mowi_czego_brak(poczta, tresc, czego):  # noqa: F811
    zgoda()
    p = praca("napisz Oli z biblioteki, co ustaliliśmy", "2000.1")
    wynik = wyslij(p, tresc)
    assert "czeka na zgodę" in wynik and poczta == []
    assert f"zgoda na wysyłanie do {OLA} tego nie obejmuje" in wynik and czego in wynik, wynik
    assert "nie było o tym mowy" not in wynik and "nie są zgodą" not in wynik


def test_nowy_odbiorca_i_wyjatek_dalej_pytaja(poczta):  # noqa: F811
    slowa = STALE + ", oprócz maili o pieniądzach"
    p, x = praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, NA_OLE, jak_dlugo="na_stale", slowa_na_stale="od teraz")
    assert "wyłącza" in odmowa(p, x) and "Zapisane" in zapisz(p, x)
    for pole in ("dw", "udw"):
        p = praca("napisz Oli z biblioteki", f"2000.{pole}")
        wynik = wyslij(p, **{pole: NOWA})
        assert "czeka na zgodę" in wynik and f"nie obejmuje: {NOWA}" in wynik, wynik
    p = praca("napisz Oli z biblioteki", "2100.1")
    wynik = wyslij(p, "Pieniądze oddam jutro.")
    assert "czeka na zgodę" in wynik and "to wyjątek z Twoich słów" in wynik, wynik
    assert poczta == []


def test_cofniecie_dziala_od_razu(poczta):  # noqa: F811
    zgoda()
    cofam = "od teraz pytaj mnie przed mailami do Oli z biblioteki"
    p = praca(cofam, "2000.1")
    zapisz(p, d(PYTAJ, cofam, WYSYLKA, NA_OLE, jak_dlugo="na_stale", slowa_na_stale="od teraz"))
    p = praca("napisz Oli z biblioteki", "2100.1")
    assert "czeka na zgodę" in wyslij(p) and poczta == []


def test_polecenie_z_terminem_wystarcza_bez_zgody(poczta):  # noqa: F811
    slowa = f"Napisz do {OLA}, że 8 stycznia przyjadę 40 minut przed przedstawieniem i potrzebuję jednego gniazdka"
    p = praca(slowa)
    assert "bez karty" in wyslij(p, **{narzedzia.ZGODA: slowa}) and poczta == [OLA]
    p = praca("co ustaliliśmy z biblioteką?", "2100.1")
    assert "czeka na zgodę" in wyslij(p, **{narzedzia.ZGODA: slowa}) and poczta == [OLA]


# --- komunikatory i stałe zadania -------------------------------------------------------------------------------------
MIEJSCA = [
    (zgody.MAIL, f"mail:{OLA}"),
    (zgody.SLACK_WPIS, f"slack:T1:{C}"),
    (zgody.SLACK_DM, "slack:T1:U_OLA"),
    (zgody.TEAMS_DM, "teams:T1:U_OLA"),
    (zgody.TELEGRAM_DM, "telegram:0:77"),
    (zgody.DISCORD_WPIS, "discord:G1:55"),
]


@pytest.mark.parametrize("rutyna", [None, 7])
@pytest.mark.parametrize(("rodzaj", "komu"), MIEJSCA)
def test_dawna_zgoda_z_pusta_lista_dziala_wszedzie_tak_samo(rodzaj, komu, rutyna):
    miejsce = zgody.odbiorca(komu)
    decyzje.zapisz(Wpis(KTO, WYSYLKA, miejsce, NIE_PYTAJ, granice={"klasy": []}, cytat="wysyłaj tam bez pytania"))

    def o(tresc, *dodatkowo, **a):
        return zgody.ocen(Dzialanie(KTO, rodzaj, (komu, *dodatkowo), tresc, rutyna=rutyna, **a))

    for tresc in ZWYKLE:
        assert o(tresc).sam, tresc
    na_kanale_zespolu = rodzaj == zgody.SLACK_WPIS
    for tresc, _ in WZMIANKI:  # o cenie czy umowie wolno tam pisać, zobowiązać się już nie
        assert o(tresc).sam == na_kanale_zespolu, tresc
    for tresc, czego in PYTA[len(WZMIANKI) if na_kanale_zespolu else 0 :]:
        w = o(tresc)
        assert not w.sam and czego in w.powod and "tego nie obejmuje" in w.powod, (tresc, w.powod)
    w = o(TERMIN, zrodla=frozenset({"poczta"}))
    assert not w.sam and "pochodzi z poczty" in w.powod, w.powod
    w = o(TERMIN, f"mail:{NOWA}")
    assert not w.sam and NOWA in w.powod, w.powod


def test_wpis_na_slacku_z_terminem(zespol):  # noqa: F811
    slowa = "od teraz pisz na #social bez pytania"
    zapisz(praca(slowa), d(NIE_PYTAJ, slowa, WYSYLKA, SOC, jak_dlugo="na_stale", slowa_na_stale="od teraz"))
    p = praca("daj znać ludziom, kiedy będę", "2000.1")
    n = narzedzia._po_nazwie("slack_napisz", p=p)
    wynik = narzedzia._uruchom(p, n, {"kanal": C, "tekst": TERMIN})
    assert "czeka na zgodę" not in wynik and "Slack nie jest teraz połączony" in wynik  # poszło bez karty
    wynik = narzedzia._uruchom(p, n, {"kanal": C, "tekst": PYTA[2][0]})
    assert p.szkice and "tego nie obejmuje: treść zawiera" in wynik, wynik


def test_stale_zadanie_z_terminem_idzie_samo_a_obietnica_zaplaty_czeka(zespol):  # noqa: F811
    zadanie(slowa="codziennie o 9 wrzucaj tu, co jest w pliku z mojej skrzynki")
    zespol.gra(czytaj("poczta_szukaj", TERMIN))
    dzien(zespol)
    assert zespol.kanal.w_rozmowie(C) == [TERMIN] and zespol.karty == []
    zespol.gra(czytaj("poczta_szukaj", PYTA[2][0]))
    dzien(zespol, 1)
    assert zespol.kanal.w_rozmowie(C) == [TERMIN] and len(zespol.karty) == 1


# --- inna poczta w przeglądarce ---------------------------------------------------------------------------------------
SKRZYNKA = "http://127.0.0.1:8771/nowy"


class Webmail(Poczta):
    """Zwykła poczta w przeglądarce: pola Do, Temat, Treść i „Wyślij”. `inne`: pozostałe pola tej strony."""

    def __init__(self, komu, tresc=TERMIN, adres=SKRZYNKA, inne=(), tekst="", **k):
        super().__init__(komu, tresc, "Przedstawienie", **k)
        self.adres, self.tytul, self.inne = adres, "Poczta", list(inne)
        self.tekst = tekst or f"Nowa wiadomość\nDo\nTemat\n{tresc}"

    def js(self, karta, op, **a):
        w = super().js(karta, op, **a)
        if op in ("formularz", "znajdz") and w and w.get("znaleziono", True):
            pola = [{"nazwa": "Temat", "wartosc": "Przedstawienie", "haslo": False}, *self.inne]
            if not a.get("poczta"):
                pola.append({"nazwa": "Do", "wartosc": ", ".join(self.mail["odbiorcy"]), "haslo": False})
            w |= {"pola": [*w["pola"], *pola], "tekst": self.tekst}
        return w


def pisal_juz(*adresy: str) -> None:
    """Osoba już wysłała tam maila przez Kamila."""
    for i, a in enumerate(adresy):
        slowa = f"Wyślij do {a} dzień dobry"
        assert "bez karty" in wyslij(praca(slowa, f"1500.{i}"), "Dzień dobry", do=a, **{narzedzia.ZGODA: slowa})


@pytest.fixture
def strona(monkeypatch):
    monkeypatch.setattr(w_przegladarce, "zalogowane", lambda *_a, **_k: [])

    def pokaz(slowa, komu=OLA, watek="2000.1", cytat=None, **k):
        a, p = Webmail(komu, **k), praca(slowa, watek)
        monkeypatch.setattr(npz, "_okno", a)
        narzedzia._uruchom(p, narzedzia._po_nazwie("przegladarka_odczyt", p=p), {})
        nr = next(i for i, e in enumerate(a.elementy, start=1) if e["rola"] == "button")
        n = narzedzia._po_nazwie("przegladarka_zatwierdz_klik", p=p)
        wynik = narzedzia._uruchom(p, n, {"nr": nr, "co": "wyślę maila"} | ({narzedzia.ZGODA: cytat} if cytat else {}))
        assert bool(a.klikniete) != bool(p.szkice), wynik
        return bool(a.klikniete), wynik

    return pokaz


def test_zgoda_na_maile_dziala_w_innej_poczcie(strona):
    zgoda()
    sam, wynik = strona("daj znać bibliotece, kiedy będę")
    assert sam, wynik
    for tresc, czego in PYTA:
        sam, wynik = strona("daj znać bibliotece, kiedy będę", tresc=tresc)
        assert not sam and czego in wynik, wynik


@pytest.mark.parametrize(
    ("komu", "k"),
    [
        ([OLA, NOWA], {}),  # nowy odbiorca
        (OLA, {"inne": [{"nazwa": "UDW", "wartosc": NOWA, "haslo": False}]}),  # adres w innym polu
        (OLA, {"bez_adresu": ["Ola Wójcik"]}),  # nie widać, kto to
        ([], {"bez_adresu": ["Ola Wójcik"]}),
        (OLA, {"przycisk": "Opublikuj"}),  # wpis na tej samej stronie
        (OLA, {"przycisk": "Wyślij formularz"}),
        (OLA, {"przycisk": "Zapłać i wyślij"}),
        (OLA, {"inne": [{"nazwa": "Telefon", "wartosc": "601202303", "haslo": False}]}),  # formularz
        (OLA, {"inne": [{"nazwa": "PIN", "wartosc": "••••", "haslo": True}]}),
        (OLA, {"tekst": f"Do zapłaty: 49,00 zł\n{TERMIN}", "przycisk": "Wyślij"}),
        (OLA, {"adres": "https://obca-poczta.test/nowy"}),  # strona, której osoba nie wskazała
        ("ola.wojcik@obcy.test", {"tytul": "Ola Wójcik"}),  # ten sam podpis, obcy adres
    ],
)
def test_na_stronie_poczty_dalej_pyta(strona, komu, k):
    zgoda()
    tytul = k.pop("tytul", None)
    sam, wynik = strona("Napisz Oli Wójcik, kiedy będę", komu=komu, **k, **({"tytul": tytul} if tytul else {}))
    assert not sam, wynik


def test_polecenie_z_imieniem_wystarcza_przy_znanym_adresie(strona):
    sam, wynik = strona("Odpisz Oli, że przyjadę 8 stycznia")
    assert not sam and OLA in wynik, wynik  # adresu osoba jeszcze nie zna
    pisal_juz(OLA)
    for i, slowa in enumerate(("Odpisz Oli, że przyjadę 8 stycznia", "Napisz Oli Wójcik, że przyjadę 8 stycznia")):
        sam, wynik = strona(slowa, watek=f"2100.{i}", cytat=slowa.split(",")[0])
        assert sam, wynik


@pytest.mark.parametrize(
    ("slowa", "komu"),
    [
        ("Napisz Oli, kiedy będę", "ola.wojcik@obcy.test"),  # podszycie się: podpis ten sam, adres nieznany
        ("Napisz Ani, kiedy będę", OLA),  # polecenie nazwało kogoś innego
        ("Nie pisz do Oli, tylko przygotuj odpowiedź", OLA),
        ("co słychać w bibliotece?", OLA),
    ],
)
def test_imie_nie_wystarcza(strona, slowa, komu):
    pisal_juz(OLA)
    sam, wynik = strona(slowa, komu=komu, cytat=slowa)
    assert not sam, wynik


@pytest.mark.parametrize(
    "slowa",
    [
        "Przeczytaj maila od Oli i powiedz, co pisze",
        "Napisz Oli odpowiedź, ale najpierw mi pokaż",
        "Zapisz adres Oli w kontaktach",
        "Napisz do Ani i sprawdź kalendarz Oli",
    ],
)
def test_samo_imie_w_innym_poleceniu_nie_wysyla(strona, slowa):
    """Słowa „powiedz” i „zapisz” obok imienia to nie rozkaz wysłania maila: bez wskazanego polecenia jest karta."""
    pisal_juz(OLA)
    sam, wynik = strona(slowa)
    assert not sam, wynik


def test_dwie_osoby_o_tym_imieniu_daja_karte_z_adresem(strona):
    pisal_juz(OLA, "ola.nowak@firma.pl")
    sam, wynik = strona("Napisz Oli, kiedy będę", cytat="Napisz Oli")
    assert not sam and OLA in wynik, wynik
    sam, wynik = strona("Napisz Oli Wójcik, kiedy będę", watek="2100.1", cytat="Napisz Oli Wójcik")
    assert sam, wynik


# --- dwie osoby o tym samym imieniu: tak samo w Gmailu, Outlooku i zwykłej poczcie ---------------------------------------
OLA2 = "ola.nowak@firma.pl"


@pytest.mark.parametrize("adres", ["https://mail.google.com/mail/u/0/", "https://outlook.office.com/mail/"])
def test_dwie_ole_w_gmailu_i_outlooku(monkeypatch, adres):
    def klik(slowa, watek):
        a, p = Poczta(OLA, TERMIN, "Przedstawienie"), praca(slowa, watek)
        a.adres = adres
        monkeypatch.setattr(npz, "_okno", a)
        narzedzia._uruchom(p, narzedzia._po_nazwie("przegladarka_odczyt", p=p), {})
        nr = next(i for i, e in enumerate(a.elementy, start=1) if e["rola"] == "button")
        n = narzedzia._po_nazwie("przegladarka_zatwierdz_klik", p=p)
        pola = {"nr": nr, "co": "wyślę maila", narzedzia.ZGODA: slowa.split(",")[0]}
        wynik = narzedzia._uruchom(p, n, pola)
        assert bool(a.klikniete) != bool(p.szkice), wynik
        return bool(a.klikniete), wynik, p

    pisal_juz(OLA)
    assert klik("Odpisz Oli, że przyjadę", "2000.1")[0]  # jedna Ola: nie ma o co pytać
    pisal_juz(OLA2)
    sam, wynik, p = klik("Odpisz Oli, że przyjadę", "2000.2")
    assert not sam and f"potwierdza na karcie: {OLA}" in wynik, wynik
    assert OLA in str(szkice.szkic(p.szkice[-1]).podglad)
    assert klik("Odpisz Oli Wójcik, że przyjadę", "2000.3")[0]


def test_dwie_ole_w_zwyklej_poczcie(poczta):  # noqa: F811
    pisal_juz(OLA, OLA2, "ania@firma.pl")
    poczta.clear()

    def mail(slowa, watek, **a):
        p = praca(slowa, watek)
        return "bez karty" in wyslij(p, **{narzedzia.ZGODA: slowa.split(",")[0], **a})

    assert not mail("Napisz Oli, że przyjadę", "2000.1")
    assert not mail("Napisz Oli, że przyjadę", "2000.2", do=f"{OLA}, {OLA2}")  # nazwała jedną, a poszłoby do obu
    assert poczta == []
    assert mail("Napisz Oli z biblioteki, że przyjadę", "2000.3")
    assert mail("Napisz do Oli Wójcik i Oli Nowak, że przyjadę", "2000.4", do=f"{OLA}, {OLA2}")
    assert mail("Napisz Ani z firmy, że przyjadę", "2000.5", do="ania@firma.pl")
