"""Poprawka wysłana zwykłą wiadomością prywatną w trakcie pracy trafia do tej pracy, a nie do osobnego zlecenia."""

import threading
import time
from dataclasses import replace

import pytest

from openkamil import poprawka, pytania, sterowanie, uwaga
from openkamil.rozmowa import Rozmowa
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
    assert kanal.teksty("1.2") == [] and kanal.znak("1.2")[0] is True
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


@pytest.mark.parametrize("tekst", ["cancel the lunch reminder", "listopad", "tak", "just me", "zrób to samo dla Olka"])
def test_wiadomosc_poza_watkiem_karty_to_zawsze_osobne_zlecenie(kolejka, monkeypatch, tekst):  # noqa: F811
    """Czy to odpowiedź, rozstrzyga Kamil w tym zleceniu (karta_slowem.lista_pytan), a nie program przed nim."""
    praca = Praca()
    widziane = ocenia(monkeypatch, "TAK")
    r, kanal, a, wznowione = karta(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", tekst))
    czekaj_az(lambda: kanal.teksty("1.2"))
    assert kanal.teksty("1.2") == [f"Zrobione osobno: {tekst}."]
    assert a.stan == pytania.CZEKA and not a.napisal and not wznowione and not widziane
    glosowka = Zlecenie(
        miejsce=Miejsce("slack", "T1", "D1", "1.5"), zlecajacy="U_ANIA", tekst=tekst, historia=[], prywatna=True
    )
    assert not r._glos_na_karte(glosowka) and a.stan == pytania.CZEKA


@pytest.mark.parametrize("tekst", ["stop", "Kamil, stop", "Kamil: zatrzymaj się"])
def test_stop_nie_jest_odpowiedzia_na_karte(kolejka, monkeypatch, tekst):  # noqa: F811
    widziane = ocenia(monkeypatch, "1")
    r, _, a, wznowione = karta(kolejka, Praca())
    r.przyjmij(dm("1.2", "U_ANIA", tekst))
    czekaj_az(lambda: not stany() or set(stany().values()) <= {"gotowe", "zatrzymane"})
    assert not widziane and not wznowione and a.stan == pytania.CZEKA and not a.napisal


@pytest.mark.parametrize("ocena", ["1", "0"])
def test_przy_pracy_w_toku_ocena_wie_o_czekajacym_pytaniu_a_karty_nie_rusza(kolejka, monkeypatch, ocena):  # noqa: F811
    praca = Praca()
    pytano = ocenia(monkeypatch, ocena)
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
    czekaj_az(lambda: kanal.znak("1.2") if ocena == "1" else kanal.teksty("1.2"))
    [widziane] = pytano
    assert "large 80" in widziane and "Który miesiąc?" in widziane.split("Pytania Kamila w innych sprawach")[1]
    assert a.stan == pytania.CZEKA
    praca.dalej.set()
    czekaj_az(lambda: set(stany().values()) == {"gotowe"})
    if ocena == "1":
        assert praca.przed_koncem == ["large 85"] and len(praca.zlecenia) == 1
    else:
        assert kanal.teksty("1.2") == ["Zrobione osobno: large 85."]


def test_plik_spoza_watku_nie_zamyka_karty(kolejka, monkeypatch):  # noqa: F811
    """Praca przy karcie bierze pliki ze swojego wątku, więc nowszego spoza niego by nie zobaczyła."""
    praca = Praca()
    r, kanal, a, wznowione = karta(kolejka, praca)
    r.przyjmij(replace(dm("1.2", "U_ANIA", "ta faktura"), pliki=("faktura.pdf",)))
    czekaj_az(lambda: kanal.teksty("1.2") and set(stany().values()) <= {"gotowe"})
    assert a.stan == pytania.CZEKA and not wznowione


def test_odpowiedz_w_watku_karty_nie_potrzebuje_oceny(kolejka, monkeypatch):  # noqa: F811
    praca = Praca()
    widziane = ocenia(monkeypatch, "0")
    r, _, a, wznowione = karta(kolejka, praca)
    r.przyjmij(w_watku("1.0", "1.2", "U_ANIA", "listopad"))
    assert wznowione and not widziane and a.stan == pytania.GOTOWE


def test_odpowiedz_wprost_na_wiadomosc_z_karta_trafia_na_karte(kolejka, monkeypatch):  # noqa: F811
    """W Telegramie, Discordzie i Teams „Odpowiedz” pod samą kartą podaje numer wiadomości z kartą, a nie wątku pracy."""
    praca = Praca()
    r, _, a, wznowione = karta(kolejka, praca)
    a.wiadomosc = "1.05"
    r.przyjmij(w_watku("1.05", "1.2", "U_ANIA", "listopad"))
    assert wznowione == [a] and a.napisal == "listopad" and not praca.zlecenia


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
    assert not r._glos_na_karte(glosem)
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


def test_poprawka_w_osobnej_wiadomosci_dostaje_znak_bez_gotowego_zdania(kolejka, monkeypatch):  # noqa: F811
    praca = Praca(czeka="large 80")
    ocenia(monkeypatch, "1")
    k = kolejka()
    kanal = Kanal()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", "zrób cennik PDF, large 80"))
    czekaj_az(lambda: praca.zlecenia)
    r.przyjmij(dm("1.2", "U_ANIA", "sorry, large 85, not 80"))
    czekaj_az(lambda: kanal.znak("1.2") == [True])
    assert kanal.teksty("1.2") == []
    praca.dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    czekaj_az(lambda: kanal.znak("1.2") == [True, False])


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


def w_prywatnej(komunikator: str, ts: str, tekst: str):
    return replace(dm(ts, "U_ANIA", tekst), kanal=komunikator)


@pytest.mark.parametrize("komunikator", ["teams", "slack"])
def test_ponaglenie_trafia_do_trwajacej_pracy_i_nie_robi_jej_drugi_raz(kolejka, monkeypatch, komunikator):  # noqa: F811
    """Poprawka, „?” tuż przed końcem pracy i „odpisuj” tuż po nim. Było: trzy odpowiedzi, dwie pełne listy."""
    praca = Praca(czeka="sobota")
    pytano = ocenia(monkeypatch, "0")  # tak model oceniał pytanie o postęp: osobna sprawa
    k = kolejka(naraz=2)
    kanal = Kanal()
    kanal.nazwa = komunikator
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(w_prywatnej(komunikator, "1.1", "to nie piątek, tylko sobota"))
    czekaj_az(lambda: praca.zlecenia)
    r.przyjmij(w_prywatnej(komunikator, "1.2", "?"))
    assert len(stany()) == 1 and not pytano and kanal.znak("1.2")[0] is True
    praca.dalej.set()
    czekaj_az(lambda: list(stany().values()) == ["gotowe"])
    assert kanal.teksty("1.1") == ["Cennik gotowy: ?."] and kanal.teksty("1.2") == []
    r.przyjmij(w_prywatnej(komunikator, "1.3", "mordo odpisuj"))  # nic już nie trwa: zwykła wiadomość po odpowiedzi
    czekaj_az(lambda: kanal.teksty("1.3"))
    assert len(praca.zlecenia) == 2
    assert any("Cennik gotowy" in w.tekst for w in praca.zlecenia[1].tlo)  # widzi, że odpowiedź już poszła


class WolneOddanie(Kanal):
    """Wynik pierwszej pracy wychodzi dopiero na znak: praca już nie przyjmuje zmian, a jeszcze trwa."""

    def __init__(self, komunikator: str):
        super().__init__()
        self.nazwa = komunikator
        self.wychodzi, self.puscic = threading.Event(), threading.Event()

    def odpisz(self, miejsce, tekst, wzmianka, przycisk=None):
        if tekst.startswith("Cennik gotowy"):
            self.wychodzi.set()
            assert self.puscic.wait(10)
        return super().odpisz(miejsce, tekst, wzmianka, przycisk)


@pytest.mark.parametrize("komunikator", ["teams", "slack"])
@pytest.mark.parametrize(("tekst", "ocena"), [("?", "0"), ("to jeszcze bez logo poproszę", "1")])
def test_wiadomosc_w_chwili_oddawania_wyniku_rusza_dopiero_po_nim(kolejka, monkeypatch, komunikator, tekst, ocena):  # noqa: F811
    praca = Praca()
    ocenia(monkeypatch, ocena)
    k = kolejka(naraz=2)
    kanal = WolneOddanie(komunikator)
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(w_prywatnej(komunikator, "1.1", "zrób cennik PDF"))
    czekaj_az(lambda: praca.zlecenia)
    praca.dalej.set()
    assert kanal.wychodzi.wait(10)
    r.przyjmij(w_prywatnej(komunikator, "1.2", tekst))
    time.sleep(0.5)
    assert len(praca.zlecenia) == 1  # nie rusza obok, zanim wynik wyjdzie
    kanal.puscic.set()
    czekaj_az(lambda: kanal.teksty("1.2"))
    drugie = praca.zlecenia[1]
    assert drugie.nota == poprawka.PO_ODDANIU and "drugi raz" in drugie.nota
    assert any("Cennik gotowy" in w.tekst for w in drugie.tlo)


@pytest.mark.parametrize("praca_skonczona", [False, True])
def test_znak_pracy_z_ponaglenia_w_czasie_oceny_poprawki_znika(kolejka, monkeypatch, praca_skonczona):  # noqa: F811
    """„?” trafia do poprawki wstrzymanej na czas oceny. Ta znika z kolejki, a oczko pod „?” idzie dalej ze słowami."""
    praca = Praca()
    ocena = threading.Event()
    ocenia(monkeypatch, "1", poczekaj=ocena)
    if praca_skonczona:
        monkeypatch.setattr("openkamil.sterowanie.CZEKAJ_NA_OCENE_S", 0.2)
    r, kanal = ruszyla(kolejka, praca)
    r.przyjmij(dm("1.2", "U_ANIA", "large 85"))
    r.przyjmij(dm("1.3", "U_ANIA", "?"))
    assert kanal.znak("1.3") == [True]
    if praca_skonczona:
        praca.dalej.set()
        czekaj_az(lambda: kanal.teksty("1.1"))
    ocena.set()
    praca.dalej.set()
    czekaj_az(lambda: set(stany().values()) == {"gotowe"})
    czekaj_az(lambda: kanal.znak("1.3")[-1] is False and kanal.znak("1.2")[-1] is False)
