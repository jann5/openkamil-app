"""Pytanie nie przerywa pracy: cała klasa narzędzi, które pytają człowieka i nie są zgodą (pytania, formularz).

Karta wychodzi od razu, Kamil robi resztę, a odpowiedź trafia do niego dokładnie raz: w trakcie, tuż przed końcem albo
po końcu pracy. „Zatrzymaj” gasi kartę, a cisza liczy się dopiero od końca pracy i nigdy nie jest zgodą."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from openkamil import formularze_w_toku, karty_po_restarcie, narzedzia, pytania
from openkamil import kolejka as kol
from openkamil.db import sesja
from openkamil.kanaly import slack_wpis
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import Rozmowa, Zlecenie
from openkamil.rozmowa.model import Rodzaj, Zdarzenie
from openkamil.sterowanie import Sterowanie, zadanie_z_reszty

from .test_karty_po_restarcie import DWA, M, ZKartami, restart
from .test_kolejka_trwala import czekaj_az, dm, kolejka, stany  # noqa: F401
from .test_rutyny import swiat  # noqa: F401
from .test_rutyny_cicho import bez_sieci, kamil, zrob  # noqa: F401
from .test_wpis_na_kanal import C, zadanie, zespol  # noqa: F401
from .test_zakres_wpis import rozmowa
from .test_zgoda_na_dane import PREMIE, TAK_PL

ANIA = "slack:T1:U_ANIA"
ZADANIE = "zrób zestawienie faktur"
OKRES, PLIK = DWA
PLIK_JAKI = ("Jaki plik?", ["Excel", "PDF"])
JEZYK = ("Jaki język?", ["pl", "en"])
NARZEDZIA = {
    "pytania_zadaj": ({"pytania": [OKRES]}, "Listopad"),
    "formularz_zadaj": (
        {"nazwa": "formularz_zadaj", "argumenty": {"tytul": "Dane", "pola": [{"etykieta": "Tytuł raportu"}]}},
        "Sprzedaż w listopadzie",
    ),
}


@pytest.fixture(autouse=True)
def czysta_pamiec():
    pytania._ankiety.clear()  # noqa: SLF001  karty zostawione przez wcześniejsze pliki testów
    yield
    pytania._ankiety.clear()  # noqa: SLF001


class Praca:
    """Kamil na niby: pyta narzędziem, robi resztę, dopóki test nie powie „koniec”, i zbiera to, co do niego doszło."""

    def __init__(self, *wywolania: tuple[str, dict], odbiera_na_koniec: bool = True):
        self.wywolania, self.odbiera_na_koniec = wywolania, odbiera_na_koniec
        self.zlecenia: list[Zlecenie] = []
        self.wyniki: list[tuple[str, bool]] = []
        self.doszlo: list[str] = []
        self.zapytal, self.koniec = threading.Event(), threading.Event()
        self.zatrzymana = False
        self.w_pytaniach: list[str] = []

    def __call__(self, z: Zlecenie) -> str:
        self.zlecenia.append(z)
        if len(self.zlecenia) > 1:
            return "Reszta gotowa."
        token, p = narzedzia.otworz(
            Gdzie("wlasciciel", "slack:T1", autor="U_ANIA"), kto=ANIA, miejsce=z.miejsce, postep=lambda _: None
        )
        p.bramka = z.sterowanie
        try:
            for nazwa, argumenty in self.wywolania:
                nazwa = "narzedzia_wywolaj" if nazwa == "formularz_zadaj" else nazwa  # tak woła go model
                self.wyniki.append(narzedzia.wywolaj(p, nazwa, argumenty))
            self.w_pytaniach = list(p.pytania)
        finally:
            narzedzia.zamknij(token)
        self.zapytal.set()
        while not self.koniec.wait(0.02):
            if z.sterowanie.czy_zatrzymane:
                self.zatrzymana = True
                return "Zatrzymane."
            self.doszlo.extend(z.sterowanie.odbierz())
        if self.odbiera_na_koniec:
            self.doszlo.extend(z.sterowanie.odbierz())
            z.sterowanie.do_tury()
            z.sterowanie.po_turze(True)
        return "Zrobiłem resztę."


def ruszaj(kolejka, praca: Praca):  # noqa: F811
    k, kanal = kolejka(), ZKartami()
    r = Rozmowa(kanal, praca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", ZADANIE))
    assert praca.zapytal.wait(5)
    return k, kanal, r


def karta() -> pytania.Ankieta:
    (a,) = pytania._ankiety.values()  # noqa: SLF001
    return a


def odpowiedz(a: pytania.Ankieta, wartosc: str, nr: int = 0) -> None:
    wynik = pytania.wyslij(a.id, [wartosc], ANIA) if a.formularz else pytania.odpowiedz(a.id, nr, wartosc, ANIA)
    assert wynik.ok, wynik.tekst


def skonczone() -> bool:
    return set(stany().values()) == {kol.GOTOWE}


def w_watku(tekst: str) -> Zdarzenie:
    return Zdarzenie("slack", "T1", "D1", "1.1", Rodzaj.WIADOMOSC, "1.9", autor="U_ANIA", tekst=tekst, prywatna=True)


@pytest.mark.parametrize("narzedzie", NARZEDZIA)
def test_odpowiedz_w_trakcie_trafia_do_tej_samej_pracy_raz(kolejka, narzedzie):  # noqa: F811
    argumenty, wartosc = NARZEDZIA[narzedzie]
    praca = Praca((narzedzie, argumenty))
    _, kanal, _ = ruszaj(kolejka, praca)
    ((tekst, blad),) = praca.wyniki
    assert not blad and "pracuj dalej" in tekst.lower() and praca.w_pytaniach == []  # pytanie nie kończy pracy
    a = karta()
    assert kanal.karty == [a.id] and a.w_toku and a.budzik is None  # karta od razu, a cisza jeszcze się nie liczy

    odpowiedz(a, wartosc)
    czekaj_az(lambda: praca.doszlo)
    praca.koniec.set()
    czekaj_az(skonczone)
    assert len(praca.zlecenia) == 1 and len(praca.doszlo) == 1 and f"→ {wartosc}" in praca.doszlo[0]
    assert kanal.karty == [a.id]  # koniec pracy nie pokazuje karty drugi raz


@pytest.mark.parametrize("narzedzie", NARZEDZIA)
def test_odpowiedz_tuz_przed_koncem_nie_ginie(kolejka, narzedzie):  # noqa: F811
    argumenty, wartosc = NARZEDZIA[narzedzie]
    praca = Praca((narzedzie, argumenty), odbiera_na_koniec=False)
    praca.koniec.set()  # Kamil nie zdąży już nic odebrać...
    blokada = threading.Event()
    praca.koniec.wait = lambda _t=None: blokada.wait(5)  # ...ale stoi, dopóki odpowiedź nie przyjdzie
    _, _, _ = ruszaj(kolejka, praca)
    odpowiedz(karta(), wartosc)
    blokada.set()
    czekaj_az(lambda: len(praca.zlecenia) == 2 and skonczone())
    dalej = praca.zlecenia[1].tekst
    assert dalej.count(f"→ {wartosc}") == 1 and ZADANIE in dalej and praca.doszlo == []


@pytest.mark.parametrize("narzedzie", NARZEDZIA)
def test_odpowiedz_po_pracy_wznawia_ja_raz(kolejka, narzedzie):  # noqa: F811
    argumenty, wartosc = NARZEDZIA[narzedzie]
    praca = Praca((narzedzie, argumenty))
    praca.koniec.set()
    ruszaj(kolejka, praca)
    a = karta()
    czekaj_az(lambda: skonczone() and a.budzik is not None)  # dopiero teraz liczy się 10 minut
    assert a.stan == pytania.CZEKA and not a.w_toku
    odpowiedz(a, wartosc)
    czekaj_az(lambda: len(praca.zlecenia) == 2 and skonczone())
    assert f"→ {wartosc}" in praca.zlecenia[1].tekst and pytania.zadanie_z(praca.zlecenia[1].tekst) == ZADANIE


def test_dwa_pytania_po_sobie_to_jedna_karta(kolejka):  # noqa: F811
    pliki = {"pytania": [PLIK]}
    praca = Praca(("pytania_zadaj", {"pytania": [OKRES]}), ("pytania_zadaj", pliki), ("pytania_zadaj", pliki))
    _, kanal, _ = ruszaj(kolejka, praca)
    a = karta()
    assert kanal.karty == [a.id] and [p.tekst for p in a.pytania] == [OKRES["pytanie"], PLIK["pytanie"]]
    assert "razem pytań: 2" in praca.wyniki[1][0] and "już na karcie" in praca.wyniki[2][0]

    odpowiedz(a, "Listopad", 0)
    czekaj_az(lambda: praca.doszlo)
    assert "→ Listopad" in praca.doszlo[0] and "jeszcze nie odpowiedział" in praca.doszlo[0]
    odpowiedz(a, "Excel", 1)
    czekaj_az(lambda: len(praca.doszlo) == 2)
    assert "→ Excel" in praca.doszlo[1] and "Listopad" not in praca.doszlo[1]  # każda odpowiedź dokładnie raz
    praca.koniec.set()
    czekaj_az(skonczone)
    assert len(praca.zlecenia) == 1 and len(praca.doszlo) == 2


def test_dolaczone_pytania_maja_te_sama_granice_i_pamietaja_odpowiedzi():
    a = pytania.zapisz(pytania.sprawdz(DWA), ANIA, ANIA, zlecenie=7, w_toku=True)
    assert pytania.odpowiedz(a.id, 0, "Listopad", ANIA).ok
    wiecej = pytania.sprawdz([{"pytanie": f"Pytanie {i}?", "opcje": ["a", "b"]} for i in range(3)])
    with pytest.raises(pytania.BladPytan, match="najwyżej 2"):
        pytania.dolacz(7, wiecej)
    assert len(a.pytania) == 2
    karta_, ile, juz = pytania.dolacz(7, pytania.sprawdz([OKRES]))
    assert karta_ is a and ile == 0 and juz == [(OKRES["pytanie"], "Listopad")]
    assert pytania.dolacz(8, wiecej) is None and pytania.dolacz(None, wiecej) is None


def test_odpowiedz_slowami_w_watku_idzie_do_trwajacej_pracy(kolejka):  # noqa: F811
    praca = Praca(("pytania_zadaj", {"pytania": DWA}))
    _, _, r = ruszaj(kolejka, praca)
    r.przyjmij(w_watku("za listopad, w Excelu"))
    czekaj_az(lambda: praca.doszlo)
    praca.koniec.set()
    czekaj_az(skonczone)
    assert karta().stan == pytania.GOTOWE and len(praca.zlecenia) == 1
    assert len(praca.doszlo) == 1 and "„za listopad, w Excelu”" in praca.doszlo[0]


@pytest.mark.parametrize("narzedzie", NARZEDZIA)
def test_zatrzymaj_w_trakcie_gasi_karte(kolejka, narzedzie):  # noqa: F811
    argumenty, wartosc = NARZEDZIA[narzedzie]
    praca = Praca((narzedzie, argumenty))
    k, _, r = ruszaj(kolejka, praca)
    a = karta()
    r.przyjmij(w_watku("stop"))
    czekaj_az(lambda: praca.zatrzymana and a.stan == pytania.GOTOWE)
    assert a.budzik is None or a.odpowiedzi == [pytania.ZATRZYMANO]
    assert not pytania.bez_odpowiedzi(a.id, 0) and not pytania.wyslij(a.id, [wartosc], ANIA).ok
    czekaj_az(lambda: not k.w_toku())
    assert len(praca.zlecenia) == 1


def test_stop_po_skonczonej_pracy_gasi_czekajaca_karte(kolejka):  # noqa: F811
    praca = Praca(("pytania_zadaj", {"pytania": [OKRES]}))
    praca.koniec.set()
    _, kanal, r = ruszaj(kolejka, praca)
    a = karta()
    czekaj_az(lambda: skonczone() and not a.w_toku)
    r.przyjmij(w_watku("stop"))
    assert a.stan == pytania.GOTOWE and a.odpowiedzi == [pytania.ZATRZYMANO]
    assert not pytania.bez_odpowiedzi(a.id, 0)
    assert "Zatrzymane: nie wrócę już do tego zadania." in kanal.teksty("1.1")
    assert len(praca.zlecenia) == 1


def test_cisza_po_pracy_nie_jest_zgoda(kolejka):  # noqa: F811
    pyta = ("pytania_zadaj", {"pytania": [{"pytanie": "Wysłać do klienta?", "opcje": ["Tak, wyślij", "Nie"]}]})
    praca = Praca(pyta, pyta)  # za pierwszym razem słyszy, że lepiej od razu pokazać treść na karcie (pytanie_o_skutek)
    praca.koniec.set()
    ruszaj(kolejka, praca)
    a = karta()
    czekaj_az(lambda: skonczone() and not a.w_toku)
    assert pytania.bez_odpowiedzi(a.id, 0)
    czekaj_az(lambda: len(praca.zlecenia) == 2)
    z = praca.zlecenia[1]
    assert "Cisza nie jest zgodą" in z.tekst and "Tak, wyślij" not in z.tekst and z.wlasne == ZADANIE


def test_po_restarcie_w_polowie_pracy_odpowiedzi_dochodza_raz(kolejka):  # noqa: F811
    k0 = kolejka()
    kanal, zlecenia, doszlo = ZKartami(), [], []
    dalej = threading.Event()

    def wykonawca(z: Zlecenie) -> str:
        zlecenia.append(z)
        while not dalej.wait(0.02):
            doszlo.extend(z.sterowanie.odbierz())
        doszlo.extend(z.sterowanie.odbierz())
        z.sterowanie.do_tury()
        z.sterowanie.po_turze(True)
        return "Gotowe."

    r = Rozmowa(kanal, wykonawca)
    k0.zarejestruj(r)
    zl = Zlecenie(miejsce=M, zlecajacy="U1", tekst=ZADANIE, historia=[], prywatna=True)
    id_ = k0.dodaj(r, zl, "1.1", wstrzymane_na=60)  # praca przerwana w połowie czeka w kolejce, a karta wisi
    a = pytania.zapisz(pytania.sprawdz(DWA), ANIA, ANIA, zlecenie=id_, w_toku=True)
    pytania.przypisz(a.id, miejsce=M, zadanie=ZADANIE, wznow=lambda _: None, odswiez=None)
    karty_po_restarcie.zapamietaj(replace(zl, sterowanie=Sterowanie(id_)), a)
    assert pytania.odpowiedz(a.id, 0, "Listopad", ANIA).ok

    k = restart(k0, kanal, wykonawca)
    try:
        a2 = pytania.ankieta(a.id)
        assert a2 is not a and a2.w_toku and a2.budzik is None and a2.przekazane == 1 and a2.zlecenie == id_
        k.pusc_wstrzymane(id_, Rozmowa(kanal, wykonawca), zl)
        czekaj_az(lambda: zlecenia)
        assert pytania.odpowiedz(a.id, 1, "Excel", ANIA).ok
        czekaj_az(lambda: "→ Excel" in "".join(doszlo))
        dalej.set()
        czekaj_az(skonczone)
        time.sleep(0.1)
        wszystko = zlecenia[0].tekst + "".join(doszlo)
        assert len(zlecenia) == 1 and wszystko.count("→ Listopad") == 1 and wszystko.count("→ Excel") == 1
    finally:
        dalej.set()
        k.zatrzymaj()


def _karta_w_toku(*pytan, zadanie_: str, kto: str = ANIA) -> pytania.Ankieta:
    surowe = [{"pytanie": q, "opcje": list(o)} for q, o in pytan]
    a = pytania.zapisz(pytania.sprawdz(surowe), kto, kto, zlecenie=7, w_toku=True)
    a.zadanie = zadanie_
    return a


def test_tak_z_karty_wysyla_raz_takze_po_wznowieniu_i_restarcie(zespol, monkeypatch):  # noqa: F811
    wpisy = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda kto, kanal, tekst, po=None: wpisy.append(tekst) or "Wysłane.")
    zlecenie_ = f"Wrzuć na <#{C}> listę premii"
    id_ = zadanie(zgoda=False)
    a = _karta_w_toku((TAK_PL[0], [TAK_PL[1], "Nie"]), ("Jaki plik?", ["Excel", "PDF"]), zadanie_=zlecenie_)
    p = rozmowa()
    p.po_rutynie, p.zadanie, p.bramka = id_, zlecenie_, Sterowanie()
    a.odpowiedzi.append(TAK_PL[1])
    p.bramka.dopisz(formularze_w_toku.zmiana(a))
    narzedzia.nowe_slowa(p, p.bramka.odbierz())
    for _ in range(2):  # pierwsze wywołanie staje, bo odpowiedź dopiero co doszła
        zrob(p, "slack_napisz", kanal=f"<#{C}>", tekst=PREMIE)
    assert wpisy == [PREMIE] and a.zuzyte == 1

    po_restarcie = Sterowanie()
    po_restarcie.wczytaj([z.zapis() for z in p.bramka.dopiski])
    (z,) = po_restarcie.dopiski
    assert z.zuzyta and z.slowa == "" and z.ankieta == a.id
    assert karty_po_restarcie._karta(a.id, karty_po_restarcie._zapis(a, "")).zuzyte == 1  # noqa: SLF001

    a.w_toku = False
    a.odpowiedzi.append("Excel")
    a.stan = pytania.GOTOWE
    dalej = rozmowa()
    dalej.po_rutynie, dalej.zadanie = id_, pytania.polecenie_wznowienia(a)
    zrob(dalej, "slack_napisz", kanal=f"<#{C}>", tekst=PREMIE)
    assert wpisy == [PREMIE]


def test_zuzyte_tak_z_karty_nie_wraca_z_reszty_jako_nowa_zgoda(zespol, monkeypatch):  # noqa: F811
    """Tura wysłała na „tak” i nie dała tekstu: odpowiedź idzie do dalszego ciągu z „•”, a nowa wysyłka to karta."""
    wpisy = []
    monkeypatch.setattr(slack_wpis, "opublikuj", lambda kto, kanal, tekst, po=None: wpisy.append(tekst) or "Wysłane.")
    zlecenie_ = f"Wrzuć na <#{C}> listę premii"
    id_ = zadanie(zgoda=False)
    a = _karta_w_toku((TAK_PL[0], [TAK_PL[1], "Nie"]), ("Jaki plik?", ["Excel", "PDF"]), zadanie_=zlecenie_)
    p = rozmowa()
    p.po_rutynie, p.zadanie, p.bramka = id_, zlecenie_, Sterowanie()
    a.odpowiedzi.append(TAK_PL[1])
    p.bramka.dopisz(formularze_w_toku.zmiana(a))
    narzedzia.nowe_slowa(p, p.bramka.do_tury())
    for _ in range(2):  # pierwsze wywołanie staje, bo odpowiedź dopiero co doszła
        zrob(p, "slack_napisz", kanal=f"<#{C}>", tekst=PREMIE)
    assert wpisy == [PREMIE]
    p.bramka.po_turze(False)

    dalsze = f"{zadanie_z_reszty(p.bramka.zamknij())}{pytania.ZLECENIE}{zlecenie_}"
    assert f"\n• {TAK_PL[0]} → " in dalsze and pytania.JUZ_UZYTE in dalsze
    assert pytania.z_karty(dalsze) == () and pytania.pary(dalsze) == ()
    dalej = rozmowa()
    dalej.po_rutynie, dalej.zadanie = id_, dalsze
    zrob(dalej, "slack_napisz", kanal=f"<#{C}>", tekst=f"{PREMIE} Jeszcze raz.")
    assert wpisy == [PREMIE]


def test_wpisane_tak_w_trakcie_nie_liczy_sie_szerzej_niz_po_wznowieniu():
    a = _karta_w_toku(("Zrobić je po angielsku?", ["Po polsku", "Po angielsku"]), PLIK_JAKI, zadanie_=ZADANIE)
    a.odpowiedzi.append("tak")
    p = narzedzia.Praca(Gdzie("wlasciciel", "aplikacja"), slowa=(ZADANIE,))
    narzedzia.nowe_slowa(p, [formularze_w_toku.zmiana(a)])
    assert p.slowa == (f"tak\n\n{ZADANIE}",)
    assert narzedzia.zgoda_w_slowach(p, "tak") is None


def test_dwa_szybkie_klikniecia_dochodza_po_razie(kolejka, monkeypatch):  # noqa: F811
    doszlo = []

    class Wolna:
        def sterowanie(self, _):
            return None

        def dopisz(self, _, z):
            time.sleep(0.05)
            doszlo.append(str(z))
            return True

    monkeypatch.setattr(kol, "aktywna", Wolna)
    a = _karta_w_toku(("Za jaki okres?", ["Listopad", "Cały rok"]), PLIK_JAKI, JEZYK, zadanie_=ZADANIE)
    with ThreadPoolExecutor(2) as pula:
        pierwsza = pula.submit(odpowiedz, a, "Listopad", 0)
        time.sleep(0.02)
        pula.submit(odpowiedz, a, "Excel", 1).result()
        pierwsza.result()
    razem = "".join(doszlo)
    assert razem.count("→ Listopad") == 1 and razem.count("→ Excel") == 1 and a.przekazane == 2


def test_po_odpowiedzi_tylko_zmiany_a_w_trakcie_jedna_wiadomosc():
    a = pytania.zapisz(pytania.sprawdz(list(DWA)), ANIA, ANIA, zlecenie=7, w_toku=True)
    a.odpowiedzi.append("Listopad")
    assert pytania.TYLKO_ZMIANY not in pytania.polecenie_wznowienia(a, w_toku=True)
    assert pytania.TYLKO_ZMIANY in pytania.polecenie_wznowienia(a)
    assert pytania.KONIEC_GDY_CZEKASZ in narzedzia.PYTANIA_W_TOKU


@pytest.mark.parametrize("potem", ["stop", "odpowiedz"])
def test_karta_przechodzi_na_dalszy_ciag_pracy(kolejka, potem):  # noqa: F811
    """Praca skończyła się, nie przeczytawszy pierwszej odpowiedzi: dalszy ciąg przejmuje kartę."""
    druga = threading.Event()
    zapytala, pierwsza_koniec = threading.Event(), threading.Event()
    zlecenia, doszlo, zatrzymane = [], [], []

    def wykonawca(z: Zlecenie) -> str:
        zlecenia.append(z)
        if len(zlecenia) == 1:
            token, p = narzedzia.otworz(
                Gdzie("wlasciciel", "slack:T1", autor="U_ANIA"), kto=ANIA, miejsce=z.miejsce, postep=lambda _: None
            )
            p.bramka = z.sterowanie
            narzedzia.wywolaj(p, "pytania_zadaj", {"pytania": list(DWA)})
            narzedzia.zamknij(token)
            zapytala.set()
            pierwsza_koniec.wait(5)
            return "Reszta."
        while not druga.wait(0.02):
            if z.sterowanie.czy_zatrzymane:
                zatrzymane.append(True)
                return "Zatrzymane."
        doszlo.extend(z.sterowanie.do_tury(domknij=True))
        z.sterowanie.po_turze(True)
        return "Koniec."

    k, kanal = kolejka(), ZKartami()
    r = Rozmowa(kanal, wykonawca)
    k.zarejestruj(r)
    r.przyjmij(dm("1.1", "U_ANIA", ZADANIE))
    assert zapytala.wait(5)
    a = karta()
    pierwsze = a.zlecenie
    odpowiedz(a, "Listopad", 0)
    pierwsza_koniec.set()
    czekaj_az(lambda: len(zlecenia) == 2 and a.zlecenie != pierwsze)
    assert a.w_toku and a.budzik is None and not pytania.bez_odpowiedzi(a.id, 1)
    assert pytania.TYLKO_ZMIANY in zlecenia[1].tekst  # poprzednią wiadomość człowiek już ma
    with sesja() as s:
        dane = {i: json.loads(s.get(kol.ZlecenieWKolejce, i).dane) for i in (pierwsze, a.zlecenie)}
    assert karty_po_restarcie.POLE not in dane[pierwsze] and a.id in dane[a.zlecenie][karty_po_restarcie.POLE]
    if potem == "stop":
        r.przyjmij(w_watku("stop"))
        czekaj_az(lambda: zatrzymane and a.stan == pytania.GOTOWE)
        assert a.odpowiedzi == ["Listopad", pytania.ZATRZYMANO]
    else:
        odpowiedz(a, "Excel", 1)
        druga.set()
        czekaj_az(lambda: "→ Excel" in "".join(doszlo))
        assert "→ Listopad" not in "".join(doszlo)
    czekaj_az(skonczone_albo_zatrzymane)
    time.sleep(0.1)
    assert len(zlecenia) == 2


def skonczone_albo_zatrzymane() -> bool:
    return set(stany().values()) <= {kol.GOTOWE, kol.ZATRZYMANE}
