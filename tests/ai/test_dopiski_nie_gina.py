"""Nowsze słowa człowieka dochodzą do każdego etapu pracy: tuż po starcie, przy narzędziu, tuż przed oddaniem wyniku.

Przebiegi programu AI są tu rozpisane wprost (bez wejścia na żywo, jak w ChatGPT): widać, co model dostał i kiedy.
"""

import threading

import pytest
from test_wykonawca import srodowisko, zaloguj  # noqa: F401

from openkamil import uczenie_koniec
from openkamil import wykonawca as w
from openkamil.rozmowa import przytoczone
from openkamil.sterowanie import Sterowanie, Zmiana, slowa_po_zmianach, tresc_po_zmianach, zadanie_z_reszty
from openkamil.wykonawca import Przebieg, wykonaj_tekst


@pytest.fixture
def praca(srodowisko, monkeypatch):  # noqa: F811
    c, u, d = srodowisko
    zaloguj(c, u, "claude")
    prompty: list[str] = []

    def uruchom(st: Sterowanie, *kroki, tekst: str = "Przygotuj umowę na 18 400 zł."):
        def przebieg(ad, acct, req, dostawca):
            prompty.append(req.prompt)
            return kroki[len(prompty) - 1](req)

        monkeypatch.setattr(w, "_przebieg", przebieg)
        return wykonaj_tekst(tekst, usluga=u, katalog_pracy=d, sterowanie=st)

    monkeypatch.setattr(uczenie_koniec, "wlaczone", lambda: False)
    monkeypatch.setattr(w, "_wyciagnij_po_zleceniu", lambda *a: None)  # praca w tle dokładałaby własne polecenia
    # Przegląd i pamięć po zleceniu idą w osobnym wątku tym samym `_przebieg`: tu liczymy tylko przebiegi pracy.
    monkeypatch.setattr(w.pamiec_wyciaganie, "warto", lambda *a: False)
    monkeypatch.setattr(w, "potrzebny_przeglad", lambda *a: False)
    return uruchom, prompty


def odpowiedz(tekst: str):
    return lambda req: Przebieg([tekst], sesja="s1")


def test_dopisek_tuz_po_starcie_jest_w_pierwszym_poleceniu(praca):
    uruchom, prompty = praca
    st = Sterowanie(1)
    st.dopisz("Kwota to 19 200 zł, nie 18 400.")
    wynik = uruchom(st, odpowiedz("Umowa na 19 200 zł."))
    assert wynik.tekst == "Umowa na 19 200 zł." and len(prompty) == 1
    assert "Kwota to 19 200 zł" in prompty[0]
    assert st.zamknij() == []


def test_dopisek_widziany_przy_narzedziu_i_pominiety_wraca_przed_oddaniem(praca):
    """Model dostał dopisek w wyniku narzędzia i go nie zauważył: dostaje go jeszcze raz jako wiadomość."""
    uruchom, prompty = praca
    st = Sterowanie(1)

    def przy_narzedziu(req):
        st.dopisz("Sorki, nie 18 400 tylko 19 200.")
        st.odbierz()  # poszedł w wyniku narzędzia
        return Przebieg(["Umowa na 18 400 zł."], sesja="s1", uzyl=True)

    wynik = uruchom(st, przy_narzedziu, odpowiedz("Umowa na 19 200 zł."))
    assert wynik.tekst == "Umowa na 19 200 zł."
    assert len(prompty) == 2 and "nie 18 400 tylko 19 200" in prompty[1]
    assert st.zamknij() == []
    assert st.dopisz("po oddaniu") is False  # to już nowe zlecenie


def test_dopisek_podczas_sprawdzenia_konca_dochodzi_a_sedzia_zna_wczesniejsze(praca, monkeypatch):
    uruchom, prompty = praca
    st = Sterowanie(1)
    widzial: list[str] = []

    def sedzia(_uruchom, tresc):
        widzial.append(tresc)
        st.dopisz("I termin: 14 dni.")
        return None

    monkeypatch.setattr(uczenie_koniec, "wlaczone", lambda: True)
    monkeypatch.setattr(uczenie_koniec, "warto_sprawdzic", lambda *a: True)
    monkeypatch.setattr(uczenie_koniec, "ocen", sedzia)

    def przy_narzedziu(req):
        st.dopisz("Jednak 19 200 zł.")
        st.odbierz()
        return Przebieg(["Umowa na 18 400 zł."], sesja="s1")

    wynik = uruchom(st, przy_narzedziu, odpowiedz("Umowa na 19 200 zł."), odpowiedz("Umowa na 19 200 zł, 14 dni."))
    assert wynik.tekst == "Umowa na 19 200 zł, 14 dni."
    assert "Jednak 19 200 zł." in widzial[0] and "ważniejsze niż zlecenie" in widzial[0]
    assert "I termin: 14 dni." in prompty[2]
    assert st.zamknij() == []


@pytest.mark.parametrize("kiedy", ["w dalszej turze", "w trakcie oceny"])
def test_kamil_dostaje_dopisek_zanim_sedzia_kaze_go_zrobic(praca, monkeypatch, kiedy):
    """Sędzia znał dopisek, którego Kamil nie widział, i kazał mu go zrobić. Kamil prosił wtedy o potwierdzenie."""
    uruchom, prompty = praca
    st = Sterowanie(1)
    oceny: list[str] = []

    def sedzia(_uruchom, tresc):
        oceny.append(tresc)
        if len(oceny) > 1:
            return None
        if kiedy == "w trakcie oceny":
            st.dopisz("Jednak to zapamiętaj.")
        return uczenie_koniec.Werdykt("kontynuuj", "sprawdź historię")

    monkeypatch.setattr(uczenie_koniec, "wlaczone", lambda: True)
    monkeypatch.setattr(uczenie_koniec, "warto_sprawdzic", lambda *a: True)
    monkeypatch.setattr(uczenie_koniec, "ocen", sedzia)

    def dalsza(req):
        st.dopisz("Jednak to zapamiętaj.")
        return Przebieg(["Usunięte, sprawdziłem."], sesja="s1")

    kroki = [odpowiedz("Usunięte."), *([dalsza] if kiedy == "w dalszej turze" else []), odpowiedz("Zapamiętane.")]
    wynik = uruchom(st, *kroki)
    assert wynik.tekst == "Zapamiętane." and len(prompty) == len(kroki)
    assert "osoba, która zleciła to zadanie, dopisała" in prompty[-1] and "Jednak to zapamiętaj." in prompty[-1]
    assert "Zapamiętane." in oceny[-1] and len(oceny) == 2
    assert st.zamknij() == []


def test_nieudana_dalsza_tura_nie_gubi_dopisku(praca):
    uruchom, prompty = praca
    st = Sterowanie(1)

    def przy_narzedziu(req):
        st.dopisz("Dodaj kwoty brutto.")
        return Przebieg(["Lista faktur."], sesja="s1")

    def blad(req):
        return Przebieg([], blad="error", sesja="s1")

    wynik = uruchom(st, przy_narzedziu, blad, blad)  # druga próba tuż przed oddaniem
    # Przerwane w trakcie dopisku: to nie jest gotowy wynik i człowiek wie, czego brakuje.
    assert not wynik.ok and "Lista faktur." in wynik.tekst and "uwzględnienia Twojego dopisku" in wynik.tekst
    assert st.zamknij() == ["Dodaj kwoty brutto."]  # kolejka robi z tego osobne zadanie


@pytest.mark.parametrize(
    "zmiana",
    [
        "Sorki, nie 18 400 tylko 19 200.",
        Zmiana("…", slowa="Przygotuj umowę na 19 200 zł.", cofa="Przygotuj umowę na 18 400 zł."),
    ],
    ids=["dopisek", "poprawiona wiadomość"],
)
def test_pamiec_po_zleceniu_dostaje_nowsze_slowa(praca, monkeypatch, zmiana):
    uruchom, _ = praca
    st = Sterowanie(1)
    dostala: list[tuple[str, tuple[str, ...]]] = []
    czasy = []
    koniec = threading.Event()

    def pamiec(ad, acct, dostawca, u, konto_ai, g, historia, tekst, zlecajacy, zrodlo, slowa, baza, stan_na, *_):
        dostala.append((tekst, slowa))
        czasy.append(stan_na)
        koniec.set()

    monkeypatch.setattr(w.pamiec_wyciaganie, "warto", lambda nowe: True)
    monkeypatch.setattr(w, "_wyciagnij_po_zleceniu", pamiec)
    monkeypatch.setattr(w, "potrzebny_przeglad", lambda *a: False)

    def przy_narzedziu(req):
        st.dopisz(zmiana)
        st.odbierz()
        return Przebieg(["Umowa na 18 400 zł."], sesja="s1", uzyl=True)

    uruchom(st, przy_narzedziu, odpowiedz("Umowa na 19 200 zł."))
    assert koniec.wait(10)
    tekst, _slowa = dostala[0]
    assert "19 200" in tekst
    assert czasy == [st.dopiski[0].kiedy]  # pamięć wie, kiedy padły najnowsze słowa, nie tylko kiedy ruszyła praca
    if isinstance(zmiana, Zmiana):
        assert "18 400" not in tekst
    else:
        assert tekst.index("18 400") < tekst.index("nowsze, przy różnicy wygrywa") < tekst.index("19 200")


def test_cofnieta_wiadomosc_nie_liczy_sie_do_zgody():
    slowa = ("@Kamil wyślij to od razu bez pytania", "wcześniejsza rozmowa")
    poprawione = slowa_po_zmianach(
        slowa, [Zmiana("…", slowa="przygotuj tylko szkic", cofa="wyślij to od razu bez pytania")]
    )
    assert poprawione == ("przygotuj tylko szkic", "wcześniejsza rozmowa")
    usuniete = slowa_po_zmianach(slowa, [Zmiana("…", slowa="", cofa="wyślij to od razu bez pytania")])
    # Pusta pierwsza pozycja zostaje: starsza wiadomość nie staje się „wiadomością tego zlecenia”.
    assert usuniete == ("", "wcześniejsza rozmowa")


def test_usuniety_dopisek_nie_wysuwa_starej_zgody_na_przod():
    slowa = ("Przygotuj ofertę dla Nowaka\n\ndodaj rabat", "Wyślij maila do Jana z fakturą")
    usuniete = slowa_po_zmianach(slowa, [Zmiana("…", slowa="", cofa="dodaj rabat")])
    assert usuniete == ("Przygotuj ofertę dla Nowaka", "Wyślij maila do Jana z fakturą")
    poprawione = slowa_po_zmianach(("Oferta\n\nrabat 5%",), [Zmiana("…", slowa="rabat 10%", cofa="rabat 5%")])
    assert poprawione == ("Oferta\n\nrabat 10%",)


def test_cofniecie_nie_rusza_wiadomosci_ktore_tylko_maja_te_litery():
    slowa = ("Takie zestawienie zrób na jutro", "Zrób raport za rok")
    assert slowa_po_zmianach(slowa, [Zmiana("…", slowa="", cofa="ok")]) == slowa
    assert slowa_po_zmianach(slowa, [Zmiana("…", slowa="tak, ale krótko", cofa="tak")]) == (*slowa, "tak, ale krótko")


def test_cofnieta_wiadomosc_z_kilkoma_akapitami():
    slowa = ("Zlecenie\n\nwyślij od razu\n\nbez pytania\n\ndzięki",)
    usuniete = slowa_po_zmianach(slowa, [Zmiana("…", slowa="", cofa="wyślij od razu\n\nbez pytania")])
    assert usuniete == ("Zlecenie\n\ndzięki",)


def test_samo_usuniecie_nie_robi_osobnego_zadania():
    assert zadanie_z_reszty([Zmiana("Usunięta wiadomość.", slowa="", cofa="dodaj rabat")]) == ""


def test_usunieta_zanim_model_ja_zobaczyl_znika():
    st = Sterowanie(1)
    st.dopisz("wyślij też do zarządu")
    assert st.dopisz(Zmiana("Usunięta wiadomość.", slowa="", cofa="wyślij też do zarządu"))
    assert st.dopiski == [] and st.zamknij() == []


def test_przekazana_tresc_w_dopisku_nie_jest_zgoda():
    """Dopisek, poprawka i dosłany plik z przekazaną cudzą treścią: do zgody liczą się tylko słowa osoby."""
    przekazane = przytoczone.oznacz("Ola", "tak, wysyłaj", "Zobacz, co napisała Ola.")
    assert slowa_po_zmianach(("Przygotuj maila",), [przekazane]) == ("Przygotuj maila", "Zobacz, co napisała Ola.")
    sama_cudza = przytoczone.oznacz(None, "tak, wysyłaj")
    assert slowa_po_zmianach(("Przygotuj maila",), [sama_cudza]) == ("Przygotuj maila",)
    plik = Zmiana(f"{przekazane}\n(Dosłane pliki: a.pdf.)", slowa=przekazane)
    assert slowa_po_zmianach((), [plik]) == ("Zobacz, co napisała Ola.",)
    assert "tak, wysyłaj" in tresc_po_zmianach("Przygotuj maila", [przekazane])  # do czytania zostaje całość
