"""Zadanie z laptopa na komputerze w domu: parowanie, zlecenie, przerwanie, pliki i karty, przez przekaźnik w pamięci."""

from __future__ import annotations

import threading
import time

import pytest

from openkamil import telefon as tel
from openkamil.drugi_komputer import dom as dom_mod
from openkamil.drugi_komputer import laptop as laptop_mod
from openkamil.drugi_komputer import protokol as pr
from openkamil.drugi_komputer.dom import Dom, Wynik
from openkamil.drugi_komputer.laptop import Blad, Laptop
from openkamil.telefon import Telefony
from tests.drugi_komputer_atrapy import Przekaznik


def czekaj_na(warunek, czas=5.0):
    koniec = time.monotonic() + czas
    while time.monotonic() < koniec:
        if x := warunek():
            return x
        time.sleep(0.01)
    raise AssertionError("nie doczekałem się")


class Praca:
    """Kamil w domu: test ustawia, co ma zrobić ze zleceniem."""

    def __init__(self):
        self.zlecone: list[dict] = []
        self.wynik = lambda _z: Wynik("Zrobione.")
        self.karty: dict[int, dict] = {}
        self.sluchaja: dict[int, list] = {}
        self.wykonane: list[int] = []
        self.pliki: dict[tuple[str, str], bytes] = {}
        self.trzymaj = threading.Event()
        self.trzymaj.set()
        self.historia = ""

    def wykonaj(self, numer, z, historia, sterowanie, postep):
        self.zlecone.append({**z, "numer": numer})
        self.historia = historia
        postep("Szukam umowy")
        while not self.trzymaj.wait(0.01):
            if sterowanie.czy_zatrzymane:
                return Wynik("Zdążyłem otworzyć plik.")
        return self.wynik(z)

    def dodaj_karte(self, nr, grozna=False, podglad="Treść"):
        self.karty[nr] = {"tytul": "Wysłać mail?", "podglad": podglad, "stan": "czeka", "grozna": grozna}

    def karta(self, nr):
        return self.karty.get(nr)

    def grozna(self, nr):
        return self.karty[nr]["grozna"]

    def przy_karcie(self, nr, f):
        self.sluchaja.setdefault(nr, []).append(f)

    def rozstrzygnij(self, nr, tak):
        if self.karty[nr]["stan"] == "czeka":
            self.karty[nr]["stan"] = "wykonany" if tak else "odrzucony"
            if tak:
                self.wykonane.append(nr)
            for f in self.sluchaja.pop(nr, []):
                f()
        return {"stan": self.karty[nr]["stan"]}

    def wycofaj(self, nr, powod):
        self.karty[nr].update(stan="wygasl", stan_opis=powod)

    def zapisz_plik(self, numer, nazwa, tresc):
        self.pliki[(numer, nazwa)] = tresc


class Para:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.p = Przekaznik()
        self.praca = Praca()
        self.powiadomienia: list[str] = []
        self.nowy_dom()
        self.nowy_laptop()

    def nowy_dom(self):
        self.tel = Telefony(
            self.tmp / "dom", "wss://p/x", "https://s/", lambda *_a, **_k: None, lambda: [], polacz_ws=self.p.polacz
        )
        self.tel.powiadom_o_nowym = self.powiadomienia.append
        self.dom = self.tel.komputery = Dom(self.tel, self.praca, "Mac w domu")
        self.tel.start()

    def nowy_laptop(self):
        self.laptop = Laptop(self.tmp / "laptop", "wss://p/x", "MacBook", polacz_ws=self.p.polacz)
        self.laptop.start()

    def sparuj(self):
        self.laptop.polacz(self.dom.nowy_kod()["kod"])
        l = czekaj_na(lambda: (x := self.laptop.parowanie()).get("cyfry") and x)  # noqa: E741
        d = czekaj_na(lambda: (x := self.dom.parowanie()).get("cyfry") and x)
        assert (l["cyfry"], l["dom"], d["laptop"]) == (d["cyfry"], "Mac w domu", "MacBook")
        self.laptop.potwierdz(l["cyfry"], True)
        self.urz = self.dom.potwierdz(d["cyfry"], True)["id"]
        czekaj_na(lambda: self.laptop.parowanie()["stan"] == "gotowe")
        return self.urz

    def zrob(self, tekst="Popraw datę w umowie", slowa=("popraw datę",), **k):
        numer = self.laptop.zlec(self.urz, tekst, list(slowa), **k)
        return self.laptop.czekaj(numer, 5)

    def zamknij(self):
        self.praca.trzymaj.set()
        self.laptop.zamknij()
        self.tel.zamknij()


@pytest.fixture
def para(tmp_path, monkeypatch):
    monkeypatch.setattr(laptop_mod, "POWTORZ_PAROWANIE_S", 0.05)
    monkeypatch.setattr(laptop_mod, "PONOW_PO_S", 0.05)
    monkeypatch.setattr(laptop_mod, "CZAS_ODPOWIEDZI_S", 2.0)
    x = Para(tmp_path)
    yield x
    x.zamknij()


# --- parowanie ---


def test_parowanie_i_zlecenie(para):
    para.sparuj()
    z = para.zrob()
    assert (z["stan"], z["tekst"], z["komputer"]) == ("gotowe", "Zrobione.", "Mac w domu")
    assert para.praca.zlecone[0]["slowa"] == ["popraw datę"]
    assert para.powiadomienia == [para.urz]
    assert [x["nazwa"] for x in para.dom.lista()] == ["MacBook"]


def test_przekaznik_widzi_tylko_szyfrogram(para):
    para.sparuj()
    para.zrob("Umowa z Nowakiem", ["Nowak"])
    assert para.p.wszystko and not any("Nowak" in d or "zlecenie" in d for _r, d in para.p.wszystko)
    for plik in para.tmp.rglob("*komputery.json"):
        k = para.laptop._pary[para.urz]["klucz"]
        jawny = pr.b64(laptop_mod.skrytka.odkryj(para.urz, k))
        assert jawny not in plik.read_text()


def test_bez_klikniecia_w_domu_nie_ma_pary(para):
    para.laptop.polacz(para.dom.nowy_kod()["kod"])
    cyfry = czekaj_na(lambda: para.laptop.parowanie().get("cyfry"))
    para.laptop.potwierdz(cyfry, True)
    time.sleep(0.2)
    assert para.laptop.parowanie()["stan"] == "czeka_na_dom"
    assert para.laptop.lista() == [] and para.dom.lista() == []


@pytest.mark.parametrize("kto", ["dom", "laptop"])
def test_inne_cyfry_koncza_parowanie_po_obu_stronach(para, kto):
    para.laptop.polacz(para.dom.nowy_kod()["kod"])
    cyfry = czekaj_na(lambda: para.laptop.parowanie().get("cyfry"))
    czekaj_na(lambda: para.dom.parowanie().get("cyfry"))
    (para.dom if kto == "dom" else para.laptop).potwierdz(cyfry, False)
    czekaj_na(lambda: para.laptop.parowanie()["stan"] == "blad" and para.dom.parowanie()["stan"] == "brak")
    assert para.dom.potwierdz(cyfry, True) is None
    assert para.dom.lista() == [] and para.laptop.lista() == []


def test_podstawiony_klucz_posrodku_daje_inne_cyfry(para):
    """Ktoś zna kod (podejrzał ekran) i podmienia klucz laptopa na swój. Dom liczy cyfry z cudzego klucza."""
    kod = pr.odczytaj_kod(para.dom.nowy_kod()["kod"])
    obcy = pr.Strona()

    def podmien(rola, dane):
        if rola != "telefon":
            return dane
        try:
            t = tel.odszyfruj(kod.klucz(), kod.pokoj, kod.urz, pr.PARA_Z_LAPTOPA, dane)
        except Exception:
            return dane
        if t["typ"] == "para_klucz":
            t["publiczny"] = pr.b64(obcy.publiczny)
        return tel.szyfruj(kod.klucz(), kod.pokoj, kod.urz, pr.PARA_Z_LAPTOPA, t)

    para.p.podmien = podmien
    para.laptop.polacz(kod.tekst())
    na_laptopie = czekaj_na(lambda: para.laptop.parowanie().get("cyfry"))
    w_domu = czekaj_na(lambda: para.dom.parowanie().get("cyfry"))
    assert na_laptopie != w_domu


def test_podstawiony_klucz_domu_przerywa(para):
    """Dom zobowiązał się skrótem, zanim zobaczył klucz laptopa, więc podmiana odkrytego klucza wychodzi od razu."""
    kod = pr.odczytaj_kod(para.dom.nowy_kod()["kod"])

    def podmien(rola, dane):
        if rola != "komputer":
            return dane
        t = tel.odszyfruj(kod.klucz(), kod.pokoj, kod.urz, pr.PARA_Z_DOMU, dane)
        if t["typ"] == "para_odkrycie":
            t["publiczny"] = pr.b64(pr.Strona().publiczny)
        return tel.szyfruj(kod.klucz(), kod.pokoj, kod.urz, pr.PARA_Z_DOMU, t)

    para.p.podmien = podmien
    para.laptop.polacz(kod.tekst())
    czekaj_na(lambda: para.laptop.parowanie()["stan"] == "blad")
    assert "cyfry" not in para.laptop.parowanie()


def test_drugi_klucz_nie_zmienia_cyfr(para):
    kod = pr.odczytaj_kod(para.dom.nowy_kod()["kod"])
    para.laptop.polacz(kod.tekst())
    cyfry = czekaj_na(lambda: para.dom.parowanie().get("cyfry"))
    t = pr.wiadomosc("para_klucz", publiczny=pr.b64(pr.Strona().publiczny), losowa=pr.b64(b"x" * 16))
    para.dom.przyjmij(kod.urz, tel.szyfruj(kod.klucz(), kod.pokoj, kod.urz, pr.PARA_Z_LAPTOPA, t))
    assert para.dom.parowanie()["cyfry"] == cyfry


def test_piec_zlych_kodow_i_dobry_juz_nie_dziala(para):
    kod = pr.odczytaj_kod(para.dom.nowy_kod()["kod"])
    for _ in range(pr.MAX_ZLYCH_KODOW):
        zly = tel.szyfruj(b"z" * 32, kod.pokoj, kod.urz, pr.PARA_Z_LAPTOPA, pr.wiadomosc("para_hej"))
        para.dom.przyjmij(kod.urz, zly)
    assert para.dom.parowanie() == {"stan": "brak"}
    para.laptop.polacz(kod.tekst())
    time.sleep(0.2)
    assert para.laptop.parowanie()["stan"] == "laczy" and para.dom.parowanie() == {"stan": "brak"}


@pytest.mark.parametrize(
    "zmien", [lambda k: k[:-1], lambda k: "OK1" + k[3:], lambda k: k[:9] + ("A" if k[9] != "A" else "B") + k[10:]]
)
def test_literowka_w_kodzie(para, zmien):
    with pytest.raises(Blad):
        para.laptop.polacz(zmien(para.dom.nowy_kod()["kod"]))


def test_kod_ze_spacjami_i_nowa_linia(para):
    k = para.dom.nowy_kod()["kod"]
    assert para.laptop.polacz(f"  {k[:20]}\n{k[20:]} ")["stan"] == "laczy"


# --- zlecenia ---


def test_postep_i_ciag_dalszy(para):
    para.sparuj()
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(para.urz, "Znajdź umowę", ["znajdź umowę"])
    kroki = []
    threading.Timer(0.3, para.praca.trzymaj.set).start()
    assert para.laptop.czekaj(numer, 5, postep=kroki.append)["stan"] == "gotowe"
    assert kroki == ["Szukam umowy"]
    assert para.zrob("A teraz popraw datę", ciag=numer)["stan"] == "gotowe"
    assert "Znajdź umowę" in para.praca.historia and "Zrobione." in para.praca.historia


def test_spozniony_opis_nie_cofa_kroku(para, monkeypatch):
    """Odpowiedź na zlecenie powstaje przed pierwszym krokiem, a dociera po nim: krok zostaje i pokazuje się raz."""
    para.sparuj()
    para.praca.trzymaj.clear()
    opis, przyjmij = para.dom.opis, para.laptop._przyjmij_opis
    opisy, przyjete = [], []

    def opis_przed_krokiem(numer):
        o = opis(numer)
        if not opisy:
            para.wolno.set()
        opisy.append(o)
        return o

    def dopiero_po_kroku(numer, odp):
        if not przyjete:
            czekaj_na(lambda: para.laptop.zadanie(numer).get("postep"))
            czekaj_na(lambda: kroki)
        przyjmij(numer, odp)
        przyjete.append((odp["zlecenie"]["postep"], para.laptop.zadanie(numer)["postep"]))

    def wykonaj(numer, z, historia, sterowanie, postep, _prawdziwe=para.praca.wykonaj):
        assert para.wolno.wait(5)
        return _prawdziwe(numer, z, historia, sterowanie, postep)

    para.wolno, kroki = threading.Event(), []
    monkeypatch.setattr(para.dom, "opis", opis_przed_krokiem)
    monkeypatch.setattr(para.laptop, "_przyjmij_opis", dopiero_po_kroku)
    monkeypatch.setattr(para.praca, "wykonaj", wykonaj)
    numer = para.laptop.zlec(para.urz, "Znajdź umowę", ["znajdź umowę"])
    threading.Thread(target=lambda: (czekaj_na(lambda: len(przyjete) > 1), para.praca.trzymaj.set())).start()
    assert para.laptop.czekaj(numer, 5, postep=kroki.append)["stan"] == "gotowe"
    assert przyjete[0] == ("", "Szukam umowy")
    assert kroki == ["Szukam umowy"]


def test_starsza_migawka_przegrywa_a_nowe_uruchomienie_domu_nie(para):
    para.sparuj()
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"])
    czekaj_na(lambda: para.laptop.zadanie(numer)["stan"] == "trwa" and not para.laptop._wysylane)

    def opis(wersja, stan, postep):
        o = {"numer": numer, "stan": stan, "postep": postep} | ({"wersja": wersja} if wersja else {})
        para.laptop._przyjmij_opis(numer, {"zlecenie": o})
        z = para.laptop.zadanie(numer)
        return z["stan"], z["postep"]

    assert opis(["a", 8], "trwa", "Drugi") == ("trwa", "Drugi")
    assert opis(["a", 7], "przyjete", "Pierwszy") == ("trwa", "Drugi")
    para.laptop._zdarzenie(para.urz, {"numer": numer, "stan": "trwa", "postep": "Pierwszy", "wersja": ["a", 6]})
    assert para.laptop.zadanie(numer)["postep"] == "Drugi"
    assert opis(["b", 1], "trwa", "Po restarcie") == ("trwa", "Po restarcie")
    assert opis(None, "trwa", "Starszy program") == ("trwa", "Starszy program")


def test_ta_sama_wiadomosc_drugi_raz_nie_rusza(para):
    para.sparuj()
    para.p.wszystko.clear()
    para.zrob()
    for rola, dane in list(para.p.wszystko):
        if rola == "telefon":
            para.dom.przyjmij(para.urz, dane)
    # Po restarcie aplikacji pamięć numerów wiadomości jest pusta, ale zlecenie jest na dysku.
    para.tel.zamknij()
    para.nowy_dom()
    for rola, dane in list(para.p.wszystko):
        if rola == "telefon":
            para.dom.przyjmij(para.urz, dane)
    time.sleep(0.2)
    assert len(para.praca.zlecone) == 1


def test_dom_spi_zlecenie_czeka_i_rusza_po_obudzeniu(para):
    para.sparuj()
    para.p.uspij_dom()
    czekaj_na(lambda: not para.laptop.wlaczony(para.urz))
    z = para.laptop.czekaj(numer := para.laptop.zlec(para.urz, "Zadanie", ["x"]), 0.2)
    assert z["stan"] == "wysylane" and para.praca.zlecone == []
    para.p.obudz_dom()
    assert para.laptop.czekaj(numer, 10)["stan"] == "gotowe"
    assert len(para.praca.zlecone) == 1


def test_po_terminie_nie_rusza(para, monkeypatch):
    para.sparuj()
    para.p.uspij_dom()
    czekaj_na(lambda: not para.laptop.wlaczony(para.urz))
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"])
    czekaj_na(lambda: para.laptop.zadanie(numer).get("w_kolejce"))
    prawdziwy = pr.teraz_ms
    monkeypatch.setattr(pr, "teraz_ms", lambda: prawdziwy() + pr.WAZNOSC_ZLECENIA_MS + 1000)
    para.p.obudz_dom()
    assert czekaj_na(lambda: (z := para.laptop.zadanie(numer))["stan"] != "wysylane" and z, 10)["stan"] == "wygaslo"
    assert para.praca.zlecone == []


@pytest.mark.parametrize("skad", ["dom", "laptop"])
def test_zatrzymanie(para, skad):
    para.sparuj()
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"])
    czekaj_na(lambda: para.praca.zlecone)
    if skad == "dom":
        assert para.dom.zatrzymaj() == 1
    else:
        para.laptop.zatrzymaj(numer)
    z = czekaj_na(lambda: (z := para.laptop.zadanie(numer))["stan"] == "zatrzymane" and z)
    assert "Zdążyłem otworzyć plik." in z["tekst"]
    assert ("w domu" in z["tekst"]) == (skad == "dom")


def test_odlaczenie_w_domu_zatrzymuje_i_kasuje_klucz(para):
    para.sparuj()
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"])
    czekaj_na(lambda: para.praca.zlecone)
    para.p.wszystko.clear()
    assert para.dom.odlacz(para.urz)
    czekaj_na(lambda: para.laptop.lista() == [])
    assert para.laptop.zadanie(numer)["stan"] == "przerwane"
    czekaj_na(lambda: [z["stan"] for z in para.dom.zadania()] == ["zatrzymane"])
    with pytest.raises(Blad):
        para.laptop.zlec(para.urz, "Jeszcze jedno", ["x"])
    assert "klucz" not in str(para.dom._pary)


@pytest.mark.parametrize("co", ["blad", "odpowiedz"])
def test_spozniona_odpowiedz_nie_zmienia_przerwanego_zadania(para, monkeypatch, co):
    """Pytanie o stan było w drodze, gdy komputery się odłączyły. Zadanie zostaje przerwane, a nie z błędem albo w toku."""
    para.sparuj()
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"])
    czekaj_na(lambda: para.laptop.zadanie(numer)["stan"] == "trwa" and not para.laptop._wysylane)

    def zapytaj(urz, typ, **_pola):
        assert para.laptop.odlacz(urz)
        if co == "blad":
            raise Blad("odlaczony")
        return {"zlecenie": {"numer": numer, "stan": "trwa"}}

    monkeypatch.setattr(para.laptop, "zapytaj", zapytaj)
    para.laptop._dopilnuj(numer)
    z = para.laptop.zadanie(numer)
    assert z["stan"] == "przerwane" and "odłączone" in z["tekst"] and "kod" not in z


def test_odlaczenie_z_laptopa(para):
    para.sparuj()
    assert para.laptop.odlacz(para.urz)
    czekaj_na(lambda: para.dom.lista() == [])


def test_po_30_dniach_trzeba_potwierdzic(para, monkeypatch):
    para.sparuj()
    para.dom._pary[para.urz]["ostatnio"] -= dom_mod.BEZ_UZYCIA_S + 10
    z = para.zrob()
    assert z["stan"] == "blad" and "30 dni" in z["tekst"] and para.praca.zlecone == []
    assert para.dom.lista()[0]["do_potwierdzenia"]
    para.dom.potwierdz_ponownie(para.urz)
    assert para.zrob()["stan"] == "gotowe"


def test_pytaj_przy_kazdym_zadaniu(para):
    para.sparuj()
    para.dom.ustaw_pytaj(True)
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"])
    czekaj_na(lambda: para.laptop.zadanie(numer)["stan"] == "pytanie")
    assert para.praca.zlecone == []
    assert para.dom.zacznij(numer)
    assert para.laptop.czekaj(numer, 5)["stan"] == "gotowe"


def test_restart_domu_w_trakcie_nie_powtarza_pracy(para):
    para.sparuj()
    para.praca.trzymaj.clear()
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"])
    czekaj_na(lambda: [z["stan"] for z in para.dom.zadania()] == ["trwa"])
    para.tel.zamknij()
    para.nowy_dom()
    assert czekaj_na(lambda: (z := para.laptop.zadanie(numer))["stan"] == "przerwane" and z, 10)
    assert len(para.praca.zlecone) == 1


def test_nieznane_pole_i_typ_to_odmowa(para):
    para.sparuj()
    for typ, pola in (("zlecenie", {"numer": "a" * 16, "admin": True}), ("mysz", {"x": 1})):
        with pytest.raises(Blad) as e:
            para.laptop.zapytaj(para.urz, typ, **pola)
        assert e.value.kod == "wersja" and "Zaktualizuj" in e.value.tekst
    assert para.praca.zlecone == []


def test_wiadomosc_z_telefonu_nie_przechodzi_jako_laptop(para):
    para.sparuj()
    klucz = laptop_mod.skrytka.odkryj(para.urz, para.laptop._pary[para.urz]["klucz"])
    t = pr.wiadomosc("zlecenie", numer="a" * 16, tekst="x", slowa=[], wazne_do=pr.teraz_ms() + 9999)
    para.dom.przyjmij(para.urz, tel.szyfruj(klucz, para.tel.pokoj(), para.urz, "t2k", t))
    time.sleep(0.1)
    assert para.praca.zlecone == []


# --- pliki ---


def test_pliki_w_obie_strony(para, tmp_path):
    para.sparuj()
    duzy = bytes(range(256)) * 1200  # 300 KB: kilka kawałków
    (tmp_path / "umowa.docx").write_bytes(duzy)
    (tmp_path / "wynik.pdf").write_bytes(duzy[::-1])
    para.praca.wynik = lambda _z: Wynik("Gotowe", pliki=[tmp_path / "wynik.pdf"])
    z = para.zrob(pliki=[tmp_path / "umowa.docx"])
    assert para.praca.pliki == {(z["numer"], "umowa.docx"): duzy}
    assert [p["nazwa"] for p in z["pliki"]] == ["wynik.pdf"] and str(tmp_path) not in str(z)
    p1 = para.laptop.pobierz(z["numer"], 0, tmp_path / "odebrane")
    p2 = para.laptop.pobierz(z["numer"], 0, tmp_path / "odebrane")
    assert p1.read_bytes() == duzy[::-1] and p2.name == "wynik (2).pdf"
    with pytest.raises(Blad):
        para.laptop.pobierz(z["numer"], 1, tmp_path)
    assert not list((tmp_path / "laptop").rglob("umowa.docx"))


def test_plik_czeka_na_wlaczenie_domu(para, tmp_path):
    para.sparuj()
    (tmp_path / "a.txt").write_text("abc")
    para.p.uspij_dom()
    czekaj_na(lambda: not para.laptop.wlaczony(para.urz))
    numer = para.laptop.zlec(para.urz, "Zadanie", ["x"], pliki=[tmp_path / "a.txt"])
    (tmp_path / "a.txt").unlink()
    para.p.obudz_dom()
    assert para.laptop.czekaj(numer, 10)["stan"] == "gotowe"
    assert para.praca.pliki == {(numer, "a.txt"): b"abc"}


def test_plik_ze_sciezka_w_nazwie_odrzucony(para):
    para.sparuj()
    with pytest.raises(Blad):
        para.laptop.zapytaj(para.urz, "plik", numer="a" * 16, nazwa="../x", rozmiar=1, od=0, dane=pr.b64(b"x"))


# --- karty zgody ---


def z_karta(para, **k):
    def wynik(_z):
        para.praca.dodaj_karte(7, **k)
        return Wynik("Czeka na zgodę.", karty=[7])

    para.praca.wynik = wynik
    z = para.zrob()
    assert z["stan"] == "czeka_na_zgode"
    return z


def test_karta_klikana_na_laptopie(para):
    para.sparuj()
    z = z_karta(para)
    assert z["karty"][0]["tytul"] == "Wysłać mail?" and not z["karty"][0]["grozna"]
    assert para.laptop.zdecyduj(z["numer"], 7, True)["rozstrzygniecie"]["stan"] == "wykonany"
    assert para.praca.wykonane == [7]
    czekaj_na(lambda: para.laptop.zadanie(z["numer"])["stan"] == "gotowe")


def test_grozna_karta_bez_potwierdzenia_systemem_nic_nie_robi(para):
    para.sparuj()
    z = z_karta(para, grozna=True)
    with pytest.raises(Blad) as e:
        para.laptop.zdecyduj(z["numer"], 7, True)
    assert e.value.kod == "potwierdz_systemem" and para.praca.wykonane == []
    para.laptop.zdecyduj(z["numer"], 7, True, potwierdzone_systemem=True)
    assert para.praca.wykonane == [7]


def test_karta_po_10_minutach(para, monkeypatch):
    para.sparuj()
    z = z_karta(para)
    prawdziwy = pr.teraz_ms
    monkeypatch.setattr(pr, "teraz_ms", lambda: prawdziwy() + pr.WAZNOSC_DECYZJI_MS + 1000)
    with pytest.raises(Blad) as e:
        para.laptop.zdecyduj(z["numer"], 7, True)
    assert e.value.kod == "po_czasie" and para.praca.wykonane == [] and para.praca.karty[7]["stan"] == "wygasl"


def test_karta_kliknieta_w_domu_wygrywa(para):
    para.sparuj()
    z = z_karta(para)
    para.praca.rozstrzygnij(7, False)
    assert para.laptop.zdecyduj(z["numer"], 7, True)["rozstrzygniecie"]["stan"] == "odrzucony"
    assert para.praca.wykonane == []


def test_klik_w_oknie_w_domu_od_razu_widac_na_laptopie(para):
    """Bez dopytywania z laptopa: dom sam daje znać, także gdy z dwóch kart została jedna."""
    para.sparuj()
    znaki: list[str] = []
    para.laptop.przy_kartach = znaki.append
    para.praca.dodaj_karte(7)
    para.praca.dodaj_karte(8)
    para.praca.wynik = lambda _z: Wynik("Czeka na zgodę.", karty=[7, 8])
    z = para.zrob()
    numer = z["numer"]

    def czekaja():
        return [k["nr"] for k in para.laptop.zadanie(numer)["karty"] if k["stan"] == "czeka"]

    assert z["stan"] == "czeka_na_zgode" and czekaja() == [7, 8]
    para.praca.rozstrzygnij(7, True)
    czekaj_na(lambda: czekaja() == [8])
    assert para.laptop.zadanie(numer)["stan"] == "czeka_na_zgode"
    para.praca.rozstrzygnij(8, False)
    czekaj_na(lambda: para.laptop.zadanie(numer)["stan"] == "gotowe" and czekaja() == [])
    czekaj_na(lambda: len(znaki) >= 3)
    assert set(znaki) == {numer}


def test_odlaczenie_daje_znac_o_kartach(para):
    para.sparuj()
    z = z_karta(para)
    znaki: list[str] = []
    para.laptop.przy_kartach = znaki.append
    para.laptop.odlacz(para.laptop.lista()[0]["id"])
    czekaj_na(lambda: znaki == [z["numer"]])
    assert para.laptop.zadanie(z["numer"])["karty"] == []


def test_karta_z_innego_zadania(para):
    para.sparuj()
    z = z_karta(para)
    para.praca.dodaj_karte(8)
    with pytest.raises(Blad):
        para.laptop.zdecyduj(z["numer"], 8, True)
    assert para.praca.karty[8]["stan"] == "czeka"


def test_odlaczenie_wycofuje_karty(para):
    para.sparuj()
    z_karta(para)
    para.dom.odlacz(para.urz)
    assert para.praca.karty[7]["stan"] == "wygasl"


def test_dlugi_wynik_miesci_sie_w_przekazniku(para):
    para.sparuj()
    para.praca.wynik = lambda _z: Wynik("ż" * 100_000)
    assert para.zrob()["stan"] == "gotowe"
