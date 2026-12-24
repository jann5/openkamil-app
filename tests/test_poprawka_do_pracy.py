"""Poprawka wysłana zwykłą wiadomością prywatną w trakcie pracy trafia do tej pracy, a nie do osobnego zlecenia."""

import threading
import time
from dataclasses import replace

import pytest

from openkamil import kolejka as kol
from openkamil import poprawka, pytania, sterowanie, uwaga
from openkamil.jezyk_okna import po_angielsku
from openkamil.rozmowa import Rozmowa, dziennik
from openkamil.rozmowa.model import Miejsce, Zlecenie
from openkamil.sterowanie import Sterowanie
from tests.test_kolejka_trwala import Kanal, czekaj_az, dm, stany
from tests.test_zlecenia_sterowanie import kolejka, w_watku  # noqa: F401


@pytest.fixture(autouse=True)
def bez_starych_kart(monkeypatch):
    """Karty pytań żyją w procesie: karta z jednego testu nie czeka w następnym."""
    monkeypatch.setattr(pytania, "_ankiety", {})


class Praca:
    """Wykonawca na niby: pierwsze zlecenie czeka na znak, potem robi to co prawdziwy: wysyłka przez bramkę i koniec."""

    def __init__(self, czeka: str = "cennik"):
        self.czeka, self.dalej = czeka, threading.Event()
        self.zlecenia: list[Zlecenie] = []
        self.wyslane: list[str] = []
        self.przed_koncem: list[str] = []

    def __call__(self, z: Zlecenie) -> str:
        self.zlecenia.append(z)
        if self.czeka not in z.tekst:
            return f"Zrobione osobno: {z.tekst}."
        assert self.dalej.wait(10)
        st = z.sterowanie
        stoja = st.przed_wysylka("wyslij cennik")
        if stoja:
            self.przed_koncem = [str(x) for x in stoja]
        else:
            self.wyslane.append("stary plik")
        nowe = st.do_tury(domknij=True)
        st.po_turze(True)
        return f"Cennik gotowy: {', '.join(self.przed_koncem or nowe) or 'bez zmian'}."


def ocenia(monkeypatch, odpowiedz: str, *, poczekaj: threading.Event | None = None) -> list[str]:
    pytania: list[str] = []

    def zapytaj(system: str, tresc: str, _kanal: str) -> str:
        if system == poprawka.SYSTEM_CIAGU:
            return "CIĄG DALSZY"
        pytania.append(tresc)
        if poczekaj is not None:
            assert poczekaj.wait(10)
        return odpowiedz

    monkeypatch.setattr(poprawka, "zapytaj", zapytaj)
    return pytania


def ruszyla(kolejka, praca: Praca) -> tuple[Rozmowa, Kanal]:  # noqa: F811
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób cennik PDF, large 80"))
    czekaj_az(lambda: praca.zlecenia)
    return r, kanal


def test_poprawka_trafia_do_trwajacej_pracy_i_jest_jeden_wynik(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    ocena = threading.Event()
    pytania = ocenia(monkeypatch, "1", poczekaj=ocena)
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "sorry large is 85 not 80"))
    praca.dalej.set()  # praca chce wysyłać, zanim ocena się skończy
    time.sleep(0.3)
    assert not praca.wyslane and not praca.przed_koncem  # czeka na ocenę, stare nie wychodzi
    ocena.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert "large 80" in pytania[0] and "large is 85" in pytania[0]
    assert praca.przed_koncem == ["sorry large is 85 not 80"] and not praca.wyslane
    assert kanal.teksty("1.1") == ["Cennik gotowy: sorry large is 85 not 80."]
    assert any("include that" in t or t == kol.DOPISANE for t in kanal.teksty("1.2"))
    assert len(stany()) == 1


def test_osobna_sprawa_rusza_od_razu_i_nie_czeka_na_tamta_prace(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    ocenia(monkeypatch, "0")
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "jaka jest stolica Peru"))
    czekaj_az(lambda: kanal.teksty("1.2"))  # tamta praca wciąż trwa
    assert kanal.teksty("1.2") == ["Zrobione osobno: jaka jest stolica Peru."]
    assert praca.zlecenia[1].nota is None
    praca.dalej.set()
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])
    assert praca.wyslane == ["stary plik"]  # osobna sprawa niczego jej nie wstrzymuje


@pytest.mark.parametrize("odpowiedz", ["?", "nie wiem", "7"])
def test_gdy_nie_wiadomo_do_czego_poprawka_nie_ginie(kolejka, monkeypatch, odpowiedz):  # noqa: F811
    praca = Praca()
    ocenia(monkeypatch, odpowiedz)
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "godzina 19, nie 18"))
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert praca.zlecenia[1].tekst == "godzina 19, nie 18"
    assert "zrób cennik PDF" in praca.zlecenia[1].nota and "zapytaj" in praca.zlecenia[1].nota
    praca.dalej.set()
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])


def test_praca_skonczyla_sie_w_czasie_oceny_to_nowe_zlecenie_mowi_ktory_plik(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    ocena = threading.Event()
    ocenia(monkeypatch, "1", poczekaj=ocena)
    monkeypatch.setattr("openkamil.sterowanie.CZEKAJ_NA_OCENE_S", 0.2)  # ocena trwa za długo
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "large 85"))
    praca.dalej.set()
    czekaj_az(lambda: kanal.teksty("1.1"))
    ocena.set()
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert kanal.teksty("1.2") == ["Zrobione osobno: large 85."]
    assert praca.zlecenia[1].nota == poprawka.PO_ODDANIU


def test_poprawka_jest_w_kolejce_juz_w_czasie_oceny_i_dopisek_do_niej_nie_ginie(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    ocena = threading.Event()
    ocenia(monkeypatch, "1", poczekaj=ocena)
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "large 85"))
    czekaj_az(lambda: len(stany()) == 2)  # zapisana od razu: restart w czasie oceny jej nie zgubi
    r.przyjmij(w_watku("1.2", "1.3", "U_ANIA", "a medium 60"))
    ocena.set()
    czekaj_az(lambda: len(stany()) == 1)
    praca.dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert praca.przed_koncem == ["large 85\n\na medium 60"]
    assert len(praca.zlecenia) == 1


def test_cudze_slowa_i_inna_rozmowa_nie_sa_poprawka(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    pytania = ocenia(monkeypatch, "1")
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("2.1", "U_BARTEK", "large 85", rozmowa="D2"))
    czekaj_az(lambda: kanal.teksty("2.1"))
    assert not pytania and praca.zlecenia[1].zlecajacy == "U_BARTEK"
    praca.dalej.set()
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])


def test_ocena_bez_modelu_jest_niepewna(monkeypatch):
    def brak(*_):
        raise RuntimeError("brak połączonego konta AI")

    monkeypatch.setattr(poprawka, "zapytaj", brak)
    assert poprawka.rozstrzygnij("x", [(5, "y")], "slack") == poprawka.Ocena(niepewne=True)
    monkeypatch.setattr(poprawka, "zapytaj", lambda *_: "2, 1.")
    assert poprawka.rozstrzygnij("x", [(5, "a"), (9, "b")], "slack") == poprawka.Ocena((9, 5))


def test_zatrzymanie_nie_czeka_na_ocene():
    st = Sterowanie(1)
    st.wstrzymaj_na_ocene()
    threading.Timer(0.1, st.zatrzymaj).start()
    start = time.monotonic()
    st.przed_wysylka("x")
    assert time.monotonic() - start < 5


def karta(k, praca: Praca) -> tuple[Rozmowa, Kanal, "pytania.Ankieta", list]:
    """Karta pytań czeka w wątku 1.0, a osoba pisze dalej zwykłymi wiadomościami prywatnymi."""
    k = k()
    kanal = Kanal()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    a = pytania.zapisz(
        pytania.sprawdz([{"pytanie": "Który miesiąc?", "opcje": ["Listopad", "Grudzień"]}]),
        "slack:T1:U_ANIA",
        "slack:T1:U_ANIA",
    )
    wznowione: list = []
    pytania.przypisz(
        a.id,
        miejsce=Miejsce("slack", "T1", "D1", "1.0"),
        zadanie="zrób zestawienie",
        wznow=wznowione.append,
        odswiez=None,
    )
    return r, kanal, a, wznowione


@pytest.mark.parametrize("odpowiedz", ["0", "?"])
def test_osobna_prosba_nie_przepada_jako_odpowiedz_na_karte(kolejka, monkeypatch, odpowiedz):  # noqa: F811
    praca = Praca()
    widziane = ocenia(monkeypatch, odpowiedz)
    r, kanal, a, wznowione = karta(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "cancel the lunch reminder"))
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert kanal.teksty("1.2") == ["Zrobione osobno: cancel the lunch reminder."]
    assert a.stan == pytania.CZEKA and not wznowione  # karta dalej czeka na swoją odpowiedź
    assert "zrób zestawienie" in widziane[0] and "Który miesiąc?" in widziane[0]
    assert "Który miesiąc?" in praca.zlecenia[0].nota and "nie zamknęła" in praca.zlecenia[0].nota
    glosowka = Zlecenie(
        miejsce=Miejsce("slack", "T1", "D1", "1.5"), zlecajacy="U_ANIA", tekst="x", historia=[], prywatna=True
    )
    assert not r._glos_na_karte(glosowka, "1.5") and a.stan == pytania.CZEKA  # głosówka o czym innym


@pytest.mark.parametrize("tekst", ["stop", "Kamil, stop", "Kamil: zatrzymaj się"])
def test_stop_nie_jest_odpowiedzia_na_karte(kolejka, monkeypatch, tekst):  # noqa: F811
    widziane = ocenia(monkeypatch, "1")
    r, _, a, wznowione = karta(kolejka, Praca())
    r.przyjmij(dm("1.2", "U_ANIA", tekst))
    czekaj_az(lambda: not stany() or set(stany().values()) <= {"gotowe", "zatrzymane"})
    assert not widziane and not wznowione and a.stan == pytania.CZEKA and not a.napisal


def test_odpowiedz_spoza_watku_karty_trafia_na_karte(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    widziane = ocenia(monkeypatch, "TAK")
    r, kanal, a, wznowione = karta(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "listopad"))
    czekaj_az(lambda: wznowione and kanal.teksty("1.2"))
    czekaj_az(lambda: not stany())
    assert a.napisal == "listopad" and not praca.zlecenia and len(widziane) == 1
    # Odpowiedź przychodzi tam, gdzie osoba napisała, z pytaniem, do którego ją przyjęto.
    [nota] = kanal.teksty("1.2")
    assert "„Który miesiąc?”" in nota and "napisz to tutaj" in nota


def test_krotka_odpowiedz_po_angielsku_dostaje_potwierdzenie_po_angielsku(kolejka, monkeypatch):  # noqa: F811
    ocenia(monkeypatch, "TAK.")
    r, kanal, a, wznowione = karta(kolejka, Praca())
    r.przyjmij(dm("1.2", "U_ANIA", "the december one please"))
    czekaj_az(lambda: wznowione and kanal.teksty("1.2"))
    [nota] = kanal.teksty("1.2")
    assert nota.startswith("I’m taking this as your answer to “Który miesiąc?”")


def test_caly_opis_sprawy_nie_zamknie_karty_nawet_gdy_model_sie_pomyli(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    widziane = ocenia(monkeypatch, "TAK")
    r, kanal, a, wznowione = karta(kolejka, praca)
    slowa = "the courier left a box at the front desk for the manager, " * 8
    r.przyjmij(dm("1.2", "U_ANIA", slowa.strip()))
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert a.stan == pytania.CZEKA and not wznowione and not widziane
    assert "Który miesiąc?" in praca.zlecenia[0].nota


def test_dluga_odpowiedz_spoza_watku_zamyka_karte(kolejka, monkeypatch):  # noqa: F811
    ocenia(monkeypatch, "Poza zadaniem: nic\nTAK")
    r, kanal, a, wznowione = karta(kolejka, Praca())
    slowa = "za listopad, ale dorzuć też korekty, które przyszły w grudniu i dotyczą listopada, w osobnej kolumnie"
    r.przyjmij(dm("1.2", "U_ANIA", slowa))
    czekaj_az(lambda: wznowione and kanal.teksty("1.2"))
    assert a.napisal == slowa and a.stan == pytania.GOTOWE


def test_cos_poza_zadaniem_nie_zamyka_karty_mimo_tak(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    ocenia(monkeypatch, "Poza zadaniem: zamówienie tonera\nTAK")
    r, kanal, a, wznowione = karta(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "listopad. i zamów toner"))
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert kanal.teksty("1.2") == ["Zrobione osobno: listopad. i zamów toner."]
    assert a.stan == pytania.CZEKA and not wznowione


def test_to_byla_osobna_sprawa_pod_potwierdzeniem_ma_pierwotna_prosbe(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    ocenia(monkeypatch, "TAK")
    r, kanal, a, wznowione = karta(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "zapisz pierścionek z pokoju 12"))
    czekaj_az(lambda: wznowione and kanal.teksty("1.2"))
    assert not praca.zlecenia
    r.przyjmij(w_watku("1.2", "1.3", "U_ANIA", "to była osobna sprawa"))
    czekaj_az(lambda: praca.zlecenia)
    historia = dziennik.dla_modelu(praca.zlecenia[0].historia)
    assert "zapisz pierścionek z pokoju 12" in historia and "Biorę to za odpowiedź" in historia
    assert praca.zlecenia[0].tekst == "to była osobna sprawa"


@pytest.mark.parametrize(("karta_tak", "praca_nr"), [("NIE", "1"), ("tak, ale nie wiem", "0")])
def test_karta_i_praca_w_toku_sa_oceniane_osobno(kolejka, monkeypatch, karta_tak, praca_nr):  # noqa: F811
    praca = Praca()
    pytano: list[str] = []

    def zapytaj(system: str, tresc: str, _kanal: str) -> str:
        pytano.append(tresc)
        return karta_tak if system == poprawka.SYSTEM_KARTY else praca_nr

    monkeypatch.setattr(poprawka, "zapytaj", zapytaj)
    k = kolejka(naraz=2)
    kanal = Kanal()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("0.9", "U_ANIA", "zrób cennik PDF, large 80"))
    czekaj_az(lambda: praca.zlecenia)
    a = pytania.zapisz(
        pytania.sprawdz([{"pytanie": "Który miesiąc?", "opcje": ["Listopad", "Grudzień"]}]),
        "slack:T1:U_ANIA",
        "slack:T1:U_ANIA",
    )
    pytania.przypisz(
        a.id, miejsce=Miejsce("slack", "T1", "D1", "1.0"), zadanie="zrób zestawienie", wznow=list().append, odswiez=None
    )
    r.przyjmij(dm("1.2", "U_ANIA", "large 85"))
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert len(pytano) == 2 and "large 80" in pytano[0] and "Który miesiąc?" not in pytano[1]
    assert a.stan == pytania.CZEKA
    praca.dalej.set()
    czekaj_az(lambda: set(stany().values()) == {"gotowe"})
    if praca_nr == "1":
        assert praca.przed_koncem == ["large 85"] and len(praca.zlecenia) == 1
    else:
        assert kanal.teksty("1.2") == ["Zrobione osobno: large 85."]


def test_plik_spoza_watku_nie_zamyka_karty(kolejka, monkeypatch):  # noqa: F811
    """Praca przy karcie bierze pliki ze swojego wątku, więc nowszego spoza niego by nie zobaczyła."""
    praca = Praca()
    widziane = ocenia(monkeypatch, "TAK")
    r, kanal, a, wznowione = karta(kolejka, praca)
    r.przyjmij(replace(dm("1.2", "U_ANIA", "ta faktura"), pliki=("faktura.pdf",)))
    czekaj_az(lambda: kanal.teksty("1.2") and set(stany().values()) <= {"gotowe"})
    assert a.stan == pytania.CZEKA and not wznowione and not widziane
    assert "Który miesiąc?" in praca.zlecenia[0].nota and "z plikiem" in praca.zlecenia[0].nota


def test_glosowka_z_odpowiedzia_dostaje_potwierdzenie(kolejka, monkeypatch):  # noqa: F811
    ocenia(monkeypatch, "TAK")
    r, kanal, a, wznowione = karta(kolejka, Praca())
    glosowka = Zlecenie(
        miejsce=Miejsce("slack", "T1", "D1", "1.5"), zlecajacy="U_ANIA", tekst="grudzień", historia=[], prywatna=True
    )
    assert r._glos_na_karte(glosowka, "1.5") and a.stan == pytania.GOTOWE and wznowione
    assert "„Który miesiąc?”" in kanal.teksty("1.5")[0]


def test_odpowiedz_w_watku_karty_nie_potrzebuje_oceny(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    widziane = ocenia(monkeypatch, "0")
    r, _, a, wznowione = karta(kolejka, praca)
    r.przyjmij(w_watku("1.0", "1.2", "U_ANIA", "listopad"))
    assert wznowione and not widziane and a.stan == pytania.GOTOWE


def test_wiadomosc_w_innym_watku_idzie_do_oceny_razem_z_tym_watkiem(kolejka, monkeypatch):  # noqa: F811
    """Karta bez wątku (np. z okna aplikacji) może czekać na słowa z dowolnego wątku: model wie, pod czym je napisano."""
    praca = Praca()
    widziane = ocenia(monkeypatch, "0")
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("0.5", "U_ANIA", "przypominaj o kocie o 4"))
    czekaj_az(lambda: kanal.teksty("0.5"))
    czekaj_az(lambda: len(kol.aktywna().w_toku()) == 1)  # odpowiedź wychodzi chwilę przed końcem zlecenia
    a = pytania.zapisz(
        pytania.sprawdz([{"pytanie": "Który miesiąc?", "opcje": ["Listopad", "Grudzień"]}]),
        "slack:T1:U_ANIA",
        "slack:T1:U_ANIA",
    )
    pytania.przypisz(
        a.id, miejsce=Miejsce("slack", "T1", "D1", ""), zadanie="zrób zestawienie", wznow=list().append, odswiez=None
    )
    r.przyjmij(w_watku("0.5", "1.2", "U_ANIA", "od środy do niedzieli nie przysyłaj"))
    czekaj_az(lambda: len(kanal.teksty("0.5")) == 2)
    assert "Odpowiedz” w innym wątku" in widziane[-1] and "przypominaj o kocie" in widziane[-1].split("wątku")[1]
    assert "zrób cennik PDF" not in widziane[-1]  # praca z innego wątku nie jest tu do wyboru
    praca.dalej.set()
    czekaj_az(lambda: set(stany().values()) == {"gotowe"})


@pytest.mark.parametrize("slowa", ["move it to 4pm", "przesuń to na 16"])
@pytest.mark.parametrize("przez_kolejke", [True, False])
def test_odpowiedz_w_innym_watku_nie_rusza_karty(kolejka, monkeypatch, przez_kolejke, slowa):  # noqa: F811
    """Karta czeka w wątku A, osoba odpisuje w wątku B. Słowa dostaje praca w B, A zostaje bez zmian."""
    praca = Praca()
    ocenia(monkeypatch, "1")  # choćby model uznał to za odpowiedź na kartę
    r, kanal, a, wznowione = karta(kolejka, praca)
    if not przez_kolejke:
        monkeypatch.setattr(r, "_przez_kolejke", False)
    r.przyjmij(w_watku("0.5", "1.2", "U_ANIA", slowa))
    czekaj_az(lambda: praca.zlecenia and set(stany().values()) <= {"gotowe"})
    [zl] = praca.zlecenia
    assert (zl.miejsce.watek, zl.tekst) == ("0.5", slowa)
    glosem = Zlecenie(
        miejsce=Miejsce("slack", "T1", "D1", "0.5"), zlecajacy="U_ANIA", tekst=slowa, historia=[], prywatna=True
    )
    assert not r._glos_na_karte(glosem, "1.3")
    assert a.stan == pytania.CZEKA and not wznowione


def test_dopisek_w_pracy_nie_kaze_porzucac_pierwszej_prosby():
    assert "zrób obie" in sterowanie.nota_dopisku(["get me the monthly pass too"])


@pytest.mark.parametrize("slowa", ["make it 4pm please", "a jednak o 16"])
def test_wiadomosc_w_istniejacym_watku_nie_trafia_do_pracy_z_innego(kolejka, monkeypatch, slowa):  # noqa: F811
    """W wątku o kurierze osoba pisze poprawkę, gdy w innym wątku trwa inna praca."""
    praca = Praca()
    ocenia(monkeypatch, "0")
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("0.5", "U_ANIA", "book the courier for 11"))
    czekaj_az(lambda: "gotowe" in stany().values())  # sama odpowiedź przychodzi chwilę przed zamknięciem zlecenia
    widziane = ocenia(monkeypatch, "1")  # choćby model uznał to za zmianę w tamtej pracy
    r.przyjmij(w_watku("0.5", "1.3", "U_ANIA", slowa))
    czekaj_az(lambda: f"Zrobione osobno: {slowa}." in kanal.teksty("0.5"))
    assert not widziane
    praca.dalej.set()
    czekaj_az(lambda: set(stany().values()) == {"gotowe"})
    assert praca.wyslane == ["stary plik"] and not praca.przed_koncem


@pytest.mark.parametrize(
    ("zlecenie", "dopisek", "angielski"),
    [
        ("zrób cennik PDF, large 80", "sorry, the large one is 85, not 80", True),
        ("make a price list PDF, large 80", "jednak duży ma być po 85, nie po 80", False),
        ("zrób cennik PDF, large 80", "85!", False),  # sama liczba nie zdradza języka: zostaje język zlecenia
        ("make a price list PDF, large 80", "85!", True),
    ],
)
def test_potwierdzenie_dopisku_w_jezyku_nowej_wiadomosci(kolejka, monkeypatch, zlecenie, dopisek, angielski):  # noqa: F811
    praca = Praca(czeka="large 80")
    ocenia(monkeypatch, "1")
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", zlecenie))
    czekaj_az(lambda: praca.zlecenia)
    r.przyjmij(dm("1.2", "U_ANIA", dopisek))
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert kanal.teksty("1.2") == [po_angielsku(kol.DOPISANE) if angielski else kol.DOPISANE]
    praca.dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])


@pytest.mark.parametrize(
    "ocena",
    [
        "TAK",
        "**TAK**",
        "nic\nTAK",
        "Poza zadaniem:\nnic\nTAK",
        "Poza zadaniem:\nTAK",
        "Poza zadaniem: nic. TAK",
        "**Poza zadaniem:** „nic”\n\n**TAK**",
        "Pierwsza linia: Poza zadaniem: nic\nDruga linia: TAK",
        "1. Poza zadaniem: nic\n2. TAK",
        "Rodzaj: odpowiedź\nPoza zadaniem: nic",
        "**Rodzaj:** odpowiedź na pytanie\n\n**Poza zadaniem:** nic",
        "Rodzaj: odpowiedź\nPoza zadaniem: nic\nTAK",
        "Poza zadaniem: nic\nWynik: TAK",
        "Wiadomość odpowiada na pytanie o urlop.\n\nPoza zadaniem: nic\n\nTAK",
    ],
)
def test_ocena_w_dowolnym_ukladzie_to_odpowiedz(ocena):
    assert poprawka.sama_odpowiedz(ocena)


@pytest.mark.parametrize(
    "ocena",
    [
        None,
        "",
        "NIE",
        "nic",
        "Poza zadaniem: nic\nNIE",
        "Poza zadaniem: zamów toner\nTAK",
        "Poza zadaniem:\nzamów toner\nTAK",
        "zamów toner\nTAK",
        "Poza zadaniem: nic poza tonerem\nTAK",
        "Poza zadaniem: nic\nTAK\nNIE",
        "Poza zadaniem: nic\nNIE\nTAK",
        "NIE\nPoza zadaniem: nic\nTAK",
        "TAK albo NIE",
        "Poza zadaniem: nic\nTAK, ale trzeba jeszcze zamówić toner",
        "Poza zadaniem: nic\nTAK, nowe zlecenie",
        "Poza zadaniem: nic\nNIE, odpowiedź i coś jeszcze",
        "Rodzaj: odpowiedź\nPoza zadaniem: zamów toner",
        "Rodzaj: odpowiedź",
        "Rodzaj: odpowiedź\nPoza zadaniem: nic\nNIE",
        "Rodzaj: nowe zlecenie\nPoza zadaniem: nic",
        "Rodzaj: jedno i drugie\nPoza zadaniem: nic",
        "Rodzaj: nowe zlecenie\nPoza zadaniem: nic\nTAK",
        "Wstęp.\nPoza zadaniem: zamów toner\nPoza zadaniem: nic\nTAK",
        "To odpowiedź na pytanie, więc TAK, chyba że chodzi o co innego.",
    ],
)
def test_ocena_niejasna_albo_z_osobna_sprawa_to_nie_odpowiedz(ocena):
    assert not poprawka.sama_odpowiedz(ocena)


@pytest.mark.parametrize(
    "druga, wynik",
    [
        ("CIĄG DALSZY", True),
        ("**Ciąg dalszy.**", True),
        ("NOWA", False),
        ("NOWA, choć wygląda na CIĄG DALSZY", False),
        ("Instrukcja obsługi: 1. Wlej wodę.", False),
        ("", False),
    ],
)
def test_osobna_prosba_nie_zamyka_karty_choc_pasuje_do_pytania(monkeypatch, druga, wynik):
    """Druga ocena nie widzi karty, więc podobieństwo do pytania jej nie zmyli."""
    widziane = []

    def zapytaj(system: str, tresc: str, _kanal: str) -> str:
        widziane.append(tresc)
        return "Rodzaj: odpowiedź\nPoza zadaniem: nic\nTAK" if system == poprawka.SYSTEM_KARTY else druga

    monkeypatch.setattr(poprawka, "zapytaj", zapytaj)
    assert (
        poprawka.odpowiada_na_karte("spisz koszty: paliwo 90", "premie (pytania: „Co znaczą liczby?”)", "slack")
        is wynik
    )
    assert len(widziane) == 2 and "Co znaczą liczby" not in widziane[1]


def test_druga_ocena_tylko_gdy_pierwsza_widzi_odpowiedz(monkeypatch):
    pytane = []
    monkeypatch.setattr(poprawka, "zapytaj", lambda system, _tresc, _kanal: pytane.append(system) or "NIE")
    assert not poprawka.odpowiada_na_karte("zamów toner", "raport (pytania: „Dla kogo?”)", "slack")
    assert pytane == [poprawka.SYSTEM_KARTY]


def po_karcie(zadanie: str, pytanie: str, odpowiedz: str, napisal: str = "") -> str:
    a = pytania.Ankieta.__new__(pytania.Ankieta)
    a.pytania, a.odpowiedzi = [pytania.Pytanie(pytanie, ("Tak", "Nie"))], [odpowiedz]
    a.napisal, a.zadanie = napisal, zadanie
    return pytania.polecenie_wznowienia(a)


def test_w_pracy_wznowionej_po_karcie_ocena_widzi_zadanie_a_nie_polecenia_programu(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    widziane = ocenia(monkeypatch, "Osobna sprawa: przypomnienie dla Anki\n1")
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", po_karcie("zrób cennik PDF", "Dla kogo cennik?", "Dla hurtu")))
    czekaj_az(lambda: praca.zlecenia)
    r.przyjmij(dm("1.2", "U_ANIA", "przypomnij Ance o spotkaniu"))
    czekaj_az(lambda: kanal.teksty("1.2"))  # tamta praca wciąż trwa, a nowa sprawa ma odpowiedź u siebie
    assert kanal.teksty("1.2") == ["Zrobione osobno: przypomnij Ance o spotkaniu."]
    assert "«zrób cennik PDF (już ustalone: Dla kogo cennik? → Dla hurtu)»" in widziane[0]
    assert "dokończ całe zlecenie" not in widziane[0]
    praca.dalej.set()
    czekaj_az(lambda: sorted(stany().values()) == ["gotowe", "gotowe"])


@pytest.mark.parametrize(
    ("odpowiedz", "oczekiwane"),
    [
        ("Osobna sprawa: nic\n1", poprawka.Ocena((5,))),
        ("nic\n1", poprawka.Ocena((5,))),
        ("**Osobna sprawa:** „nic”.\n\n1", poprawka.Ocena((5,))),
        ("Osobna sprawa: kup mleko\n1", poprawka.Ocena(niepewne=True)),
        ("Osobna sprawa: cała wiadomość\n0", poprawka.Ocena()),
        ("Osobna sprawa: nic\n?", poprawka.Ocena(niepewne=True)),
    ],
)
def test_zmiana_tylko_gdy_nic_nie_zostaje_poza_zleceniem(monkeypatch, odpowiedz, oczekiwane):
    monkeypatch.setattr(poprawka, "zapytaj", lambda *_: odpowiedz)
    assert poprawka.rozstrzygnij("x", [(5, "y")], "slack") == oczekiwane


def test_o_co_prosi_zdejmuje_polecenia_po_kartach_i_po_gotowe():
    karta = po_karcie("zrób raport", "Za który miesiąc?", pytania.W_WIADOMOSCI, "za listopad, bez logo")
    assert pytania.o_co_prosi(karta) == "zrób raport (już ustalone: za listopad, bez logo)"
    p = uwaga.Prosba("j1", uwaga.MOZLIWOSC, "", "Gmail", "", "", time.time(), zadanie=karta)
    assert pytania.o_co_prosi(uwaga.polecenie_wznowienia(p)) == pytania.o_co_prosi(karta)
    p.utworzono -= 3 * 24 * 3600  # po przerwie polecenie ma jeszcze uwagę o czasie
    assert pytania.o_co_prosi(uwaga.polecenie_wznowienia(p)) == pytania.o_co_prosi(karta)
    p.powod = "inne"
    dwa = po_karcie(uwaga.polecenie_wznowienia(p), "PDF czy Excel?", "PDF")
    assert pytania.o_co_prosi(dwa).startswith("zrób raport (już ustalone: PDF czy Excel? → PDF")
    assert pytania.o_co_prosi("zwykła prośba") == "zwykła prośba"
