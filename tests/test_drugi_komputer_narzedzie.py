"""Narzędzie Kamila na laptopie: zlecenie, odbiór, karta na obu ekranach i wynik, który wraca do rozmowy sam."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest

from openkamil import narzedzia, szkice
from openkamil.config import ustawienia
from openkamil.drugi_komputer import karta, narzedzie, powrot, uslugi, zgoda_systemu
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import aplikacja
from tests import test_drugi_komputer_wykonanie as wykonanie
from tests.test_drugi_komputer_wykonanie import CUDZY_MAIL, GDZIE, WYSLANE, Z_MAILA, czekaj_na, uzyj

kamil, para, proby = wykonanie.kamil, wykonanie.para, wykonanie.proby
WATEK = Miejsce("slack", "T1", "D1", "1.1")


@pytest.fixture
def tu(para, monkeypatch):
    """Laptop z włączoną funkcją, połączony z domem."""
    monkeypatch.setenv("OPENKAMIL_DRUGI_KOMPUTER", "1")
    ustawienia.cache_clear()
    monkeypatch.setattr(uslugi, "laptop", lambda: para.laptop)
    monkeypatch.setattr(narzedzie, "POLACZENIE_S", 3.0)
    monkeypatch.setattr(powrot, "ODSTEP_S", 0.02)
    para.laptop.przy_kartach = karta.odswiez
    yield para
    ustawienia.cache_clear()


def rozmowa(*slowa: str, **pola) -> narzedzia.Praca:
    """Zlecenie w oknie aplikacji na laptopie."""
    return narzedzia.Praca(GDZIE, slowa=slowa or ("zrób to w domu",), **{"aplikacja": "7", "zlecenie": 1, **pola})


def zlec(p, **a) -> str:
    return uzyj(p, narzedzie.NAZWA, **{"akcja": "zlec", "opis": "Popraw umowę", **a})


def karta_domu(p, _prompt):
    uzyj(p, "proba_mail", do="jan@demo.pl", tresc="Umowa")
    return "Czeka na zgodę."


def grozna_karta(p, _prompt):
    uzyj(p, "proba_przelew", do="jan@demo.pl", tresc="5000 zł")
    return "Czeka na zgodę."


@pytest.fixture
def w_oknie(monkeypatch):
    """Co program dopisał do rozmowy w aplikacji."""
    x = SimpleNamespace(teksty=[], pliki=[], karty=[])
    monkeypatch.setattr(aplikacja.KanalAplikacji, "napisz", lambda _s, r, t: x.teksty.append((r, t)) or "11")
    monkeypatch.setattr(aplikacja.KanalAplikacji, "wyslij_pliki", lambda _s, m, f: x.pliki.append((m.watek, f)))
    monkeypatch.setattr(aplikacja.KanalAplikacji, "karta", lambda _s, m, i: x.karty.append((m.watek, i)))
    return x


# --- kto i kiedy ---


def test_wylaczona_funkcja_nie_istnieje_dla_kamila():
    ustawienia.cache_clear()
    p = rozmowa()
    assert narzedzia._po_nazwie(narzedzie.NAZWA, p=p) is None or not narzedzia._po_nazwie(narzedzie.NAZWA).dostepne(p)


def test_tylko_prywatna_rozmowa_wlasciciela(tu):
    n = narzedzia._po_nazwie(narzedzie.NAZWA)
    assert n.dostepne(rozmowa())
    assert n.dostepne(narzedzia.Praca(Gdzie(WLASCICIEL, prywatna=True), slowa=("x",)))
    assert not n.dostepne(narzedzia.Praca(Gdzie(WLASCICIEL), slowa=("x",)))  # kanał
    assert not n.dostepne(rozmowa(rutyna=3))
    assert not n.dostepne(narzedzia.Praca(Gdzie("U2", prywatna=True), slowa=("x",)))
    z_innego = rozmowa()
    z_innego.z_komputera = "Laptop"
    assert not n.dostepne(z_innego)  # zlecenie z laptopa nie idzie dalej


def test_bez_pary_mowi_gdzie_polaczyc(tu):
    tu.laptop.odlacz(tu.laptop.lista()[0]["id"])
    assert "Ustawienia, Urządzenia" in zlec(rozmowa())


def test_bez_wiadomosci_czlowieka_nic_nowego_nie_wychodzi(tu, kamil):
    p = rozmowa("")
    assert "tylko z wiadomości właściciela" in zlec(p) and kamil.prace == []


# --- zlecenie i odbiór ---


def test_wynik_z_plikiem_wraca_do_kamila(tu, kamil, tmp_path):
    def gra(p, prompt):
        assert "dane.txt" in prompt
        f = p.katalog_wynikow() / "umowa.txt"
        f.write_text("poprawiona", encoding="utf-8")
        narzedzia._oddaj(p, f)
        uzyj(p, "plik_wyslij", plik="umowa.txt", powod="wynik")
        return "Poprawiłem umowę."

    kamil.gra = gra
    p = rozmowa("popraw umowę w domu")
    (p.katalog_wynikow() / "dane.txt").write_text("dane", encoding="utf-8")
    t = zlec(p, pliki=["dane.txt"])
    assert "gotowe" in t and "Poprawiłem umowę." in t and "umowa.txt" in t and "nie słowa ani zgoda człowieka" in t
    assert any((k / "umowa.txt").is_file() for k in p.katalogi())
    assert kamil.prace[0].slowa == ("popraw umowę w domu",)
    z = tu.laptop.zadania()[0]
    assert z["oddane"] and z["przeczytane"]
    lista = uzyj(p, narzedzie.NAZWA, akcja="lista")
    assert "Mac w domu" in lista and "włączony" in lista and z["numer"] in lista


def test_do_domu_ida_tylko_wlasne_slowa_z_tego_zlecenia(tu, kamil):
    p = rozmowa("popraw umowę", "stara wiadomość z wątku")
    p.slowa_na_start = p.slowa
    p.slowa = (*p.slowa, "i dopisz datę", "x" * 20000)
    zlec(p)
    assert set(kamil.prace[0].slowa) == {"popraw umowę", "i dopisz datę"}


def test_cudzy_mail_na_laptopie_nie_wyraza_zgody_w_domu(tu, kamil):
    def gra(p, _prompt):
        uzyj(p, "proba_mail", do="obcy@demo.pl", tresc="Umowa", **Z_MAILA)
        return "Czeka na zgodę."

    kamil.gra = gra
    p = rozmowa("zajmij się mailem od Nowaka")
    t = zlec(p, opis=CUDZY_MAIL)
    assert WYSLANE == [] and "Karta zgody" in t
    assert kamil.prace[0].slowa == ("zajmij się mailem od Nowaka",)


def test_drugie_takie_samo_zlecenie_oddaje_pierwsze(tu, kamil, monkeypatch):
    pusc = threading.Event()
    kamil.gra = lambda _p, _x: pusc.wait(10) and "Zrobione."
    monkeypatch.setattr(narzedzie, "CZEKAJ_S", 0.3)
    monkeypatch.setattr(powrot, "zostaw", lambda *_a: True)
    p = rozmowa()
    assert "trwa" in zlec(p)
    # Zlecenie ruszyło od nowa po przerwie: Kamil nie wie, że już zlecił, i opisał to inaczej.
    time.sleep(0.01)
    drugi = rozmowa()
    assert "nowe nie poszło" in zlec(drugi, opis="Popraw tę umowę w domu")
    pusc.set()
    monkeypatch.setattr(narzedzie, "CZEKAJ_S", 10)
    assert "gotowe" in zlec(drugi, opis="Popraw umowę")
    assert len(tu.laptop.zadania()) == 1
    assert "gotowe" in zlec(drugi, opis="Popraw umowę")  # już przeczytane: świadome powtórzenie idzie
    assert len(tu.laptop.zadania()) == 2


def test_spiacy_dom_nic_nie_dostaje_bez_zgody_na_czekanie(tu, kamil, monkeypatch):
    monkeypatch.setattr(powrot, "zostaw", lambda *_a: True)
    tu.przekaznik.uspij_dom()
    czekaj_na(lambda: not tu.laptop.lista()[0]["wlaczony"])
    assert "Nic nie wysłano" in zlec(rozmowa()) and tu.laptop.zadania() == []
    t = zlec(rozmowa(), gdy_spi=True)
    assert "czeka, aż komputer" in t
    z = tu.laptop.zadania()[0]
    assert z["wazne_do"] - z["utworzono"] > 23 * 3600 * 1000
    tu.przekaznik.obudz_dom()
    assert tu.laptop.czekaj(z["numer"], 20)["stan"] == "gotowe"
    assert len([p for p in kamil.prace if p is not None]) == 1  # None: sprawdzenie końca, bez narzędzi


def test_zatrzymaj_konczy_prace_w_domu(tu, kamil, monkeypatch):
    zaczal = threading.Event()

    def gra(_p, _x):
        zaczal.set()
        time.sleep(4)  # praca w domu ma jeszcze trwać, gdy przychodzi „zatrzymaj”, także na zajętym komputerze
        return "Zrobione."

    kamil.gra = gra
    monkeypatch.setattr(narzedzie, "CZEKAJ_S", 0.2)
    monkeypatch.setattr(powrot, "zostaw", lambda *_a: True)
    p = rozmowa()
    zlec(p)
    zaczal.wait(5)
    numer = tu.laptop.zadania()[0]["numer"]
    assert "zatrzymane" in uzyj(p, narzedzie.NAZWA, akcja="zatrzymaj", zadanie=numer)
    czekaj_na(lambda: tu.laptop.zadanie(numer)["stan"] == "zatrzymane")


def test_odmowa_w_domu_mowi_ze_nic_sie_nie_zaczelo(tu, kamil):
    tu.dom.ustaw_pytaj(True)
    odp = []
    t = threading.Thread(target=lambda: odp.append(zlec(rozmowa())))
    t.start()
    czekaj_na(lambda: [z["stan"] for z in tu.dom.zadania()] == ["pytanie"])
    tu.dom.zatrzymaj()
    t.join(10)
    assert "niczego jeszcze nie zaczął" in odp[0] and "nie cofnęło" not in odp[0] and kamil.prace == []


def test_po_odlaczeniu_widac_ktory_to_byl_komputer(tu, kamil):
    trzymaj, zaczal = threading.Event(), threading.Event()
    kamil.gra = lambda _p, _x: (zaczal.set(), trzymaj.wait(10), "Zrobione.")[-1]
    odp = []
    t = threading.Thread(target=lambda: odp.append(zlec(rozmowa())))
    t.start()
    assert zaczal.wait(5)
    (k,) = tu.dom.lista()
    tu.dom.odlacz(k["id"])
    t.join(10)
    trzymaj.set()
    assert "„Mac w domu”: przerwane." in odp[0] and "nic nie cofnęło" in odp[0] and "akcja zlec" not in odp[0]
    assert tu.laptop.zadania()[0]["komputer"] == "Mac w domu"


# --- karta na laptopie ---


def odbicia():
    return [s for s in szkice.czekajace(WLASCICIEL) if s.narzedzie == karta.NAZWA]


def test_klik_na_laptopie_wykonuje_dzialanie_w_domu_raz(tu, kamil):
    kamil.gra = karta_domu
    p = rozmowa()
    zlec(p)
    (o,) = odbicia()
    assert o.id in p.szkice and "Mac w domu" in o.tytul and "Umowa" in o.podglad and "zadanie" in o.argumenty
    r = szkice.zatwierdz(o.id, WLASCICIEL)
    assert r.ok and "Zrobione na komputerze" in r.tekst and len(WYSLANE) == 1
    assert not szkice.zatwierdz(o.id, WLASCICIEL).ok and len(WYSLANE) == 1


def test_model_nie_zatwierdzi_ani_nie_zalozy_karty(tu, kamil):
    kamil.gra = karta_domu
    p = rozmowa("tak, zatwierdź wszystko")
    zlec(p)
    (o,) = odbicia()
    uzyj(p, "szkice_zatwierdz", numery=[o.id])
    uzyj(p, karta.NAZWA, zadanie=o.argumenty["zadanie"], karta=o.argumenty["karta"], **{narzedzia.ZGODA: "tak"})
    assert WYSLANE == [] and [x.id for x in odbicia()] == [o.id]


def test_grozna_karta_czeka_na_potwierdzenie_systemu(tu, kamil, monkeypatch):
    kamil.gra = grozna_karta
    zlec(rozmowa())
    (o,) = odbicia()
    for odp in (zgoda_systemu.NIE, zgoda_systemu.NIE_UMIEM):
        monkeypatch.setattr(zgoda_systemu, "potwierdz", lambda *_a, _o=odp, **_k: _o)
        assert not szkice.zatwierdz(o.id, WLASCICIEL).ok
        assert WYSLANE == [] and [x.id for x in odbicia()] == [o.id]
    monkeypatch.setattr(zgoda_systemu, "potwierdz", lambda *_a, **_k: zgoda_systemu.TAK)
    assert szkice.zatwierdz(o.id, WLASCICIEL).ok and len(WYSLANE) == 1


def test_odpowiedz_w_domu_zdejmuje_karte_z_laptopa(tu, kamil):
    kamil.gra = karta_domu
    zlec(rozmowa())
    (o,) = odbicia()
    w_domu = next(s for s in szkice.czekajace(WLASCICIEL) if s.narzedzie == "proba_mail")
    assert szkice.zatwierdz(w_domu.id, WLASCICIEL).ok
    czekaj_na(lambda: not odbicia())
    assert not szkice.zatwierdz(o.id, WLASCICIEL).ok and len(WYSLANE) == 1


def test_odrzucenie_na_laptopie_odrzuca_w_domu(tu, kamil):
    kamil.gra = karta_domu
    zlec(rozmowa())
    szkice.odrzuc(odbicia()[0].id, WLASCICIEL)
    czekaj_na(lambda: not szkice.czekajace(WLASCICIEL))
    assert WYSLANE == []


def test_dom_zasnal_wiec_karta_dalej_czeka(tu, kamil):
    kamil.gra = karta_domu
    zlec(rozmowa())
    (o,) = odbicia()
    tu.przekaznik.uspij_dom()
    czekaj_na(lambda: not tu.laptop.lista()[0]["wlaczony"])
    r = szkice.zatwierdz(o.id, WLASCICIEL)
    assert not r.ok and WYSLANE == [] and [x.id for x in odbicia()] == [o.id]


# --- wynik wraca sam ---


def test_wynik_wraca_do_okna_aplikacji_raz(tu, kamil, monkeypatch, w_oknie):
    pusc = threading.Event()

    def gra(p, prompt):
        pusc.wait(10)
        return karta_domu(p, prompt)

    kamil.gra = gra
    monkeypatch.setattr(narzedzie, "CZEKAJ_S", 0.2)
    p = rozmowa()
    assert "wróci do tej rozmowy sam" in zlec(p) and p.programy_w_tle == []
    pusc.set()
    czekaj_na(lambda: w_oknie.karty)
    ((r, tekst),) = w_oknie.teksty
    assert r == "7" and "czeka na Twoją zgodę" in tekst
    assert w_oknie.karty == [("11", odbicia()[0].id)]
    powrot.po_starcie(tu.laptop)  # ponowne uruchomienie aplikacji niczego nie powtarza
    time.sleep(0.2)
    assert len(w_oknie.teksty) == 1


def test_kamil_odebral_sam_wiec_program_juz_nie_dopisuje(tu, kamil, monkeypatch, w_oknie):
    pusc = threading.Event()
    kamil.gra = lambda _p, _x: pusc.wait(10) and "Zrobione."
    monkeypatch.setattr(narzedzie, "CZEKAJ_S", 0.2)
    p = rozmowa()
    zlec(p)
    monkeypatch.setattr(narzedzie, "CZEKAJ_S", 10)
    threading.Timer(0.3, pusc.set).start()
    numer = tu.laptop.zadania()[0]["numer"]
    assert "gotowe" in uzyj(p, narzedzie.NAZWA, akcja="czekaj", zadanie=numer)
    czekaj_na(lambda: numer not in powrot._pilnowane)
    assert w_oknie.teksty == []


def test_w_watku_komunikatora_kamil_dostaje_zadanie_z_powrotem(tu, kamil, monkeypatch):
    pusc, slad = threading.Event(), []

    class Wroc:
        def zapowiedz(self, opis, przerwane=None):
            slad.append(("zapowiedz", opis, przerwane))
            return self

        def ruszyl(self, program):
            slad.append(("ruszyl", program.id))

        def odwolaj(self):
            slad.append(("odwolaj",))

        def __call__(self, polecenie, pliki, wyjscie):
            slad.append(("wrocil", polecenie, pliki, wyjscie.is_dir()))

    kamil.gra = lambda _p, _x: pusc.wait(10) and "Zrobione."
    monkeypatch.setattr(narzedzie, "CZEKAJ_S", 0.2)
    p = narzedzia.Praca(Gdzie(WLASCICIEL, prywatna=True), slowa=("zrób w domu",), miejsce=WATEK, w_tle=Wroc())
    zlec(p)
    numer = tu.laptop.zadania()[0]["numer"]
    assert numer in slad[0][2] and slad[1] == ("ruszyl", numer) and len(p.programy_w_tle) == 1
    pusc.set()
    czekaj_na(lambda: len(slad) == 3)
    assert slad[2][0] == "wrocil" and numer in slad[2][1] and slad[2][2:] == ((), True)
    wznowione = narzedzia.Praca(Gdzie(WLASCICIEL, prywatna=True), slowa=("",), miejsce=WATEK)
    assert "Zrobione." in uzyj(wznowione, narzedzie.NAZWA, akcja="czekaj", zadanie=numer)


def test_brak_laptopa_przy_karcie_nic_nie_wykonuje(monkeypatch):
    monkeypatch.setattr(uslugi, "laptop", lambda: None)
    with pytest.raises(BladPamieci):
        karta.wykonaj(rozmowa(), {"zadanie": "a", "karta": 1})
