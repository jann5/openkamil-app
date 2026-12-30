"""Okna, menu, przeciąganie, kilka kroków naraz i praca w tle: na atrapie systemu, bez prawdziwego ekranu.

Atrapa ma dwa programy: Notatki (w tle, tu pracuje Kamil) i Pocztę (z przodu, tu pisze człowiek). Każde użycie prawdziwej
myszy, klawiatury i każda zmiana programu z przodu trafia do `s.ruchy`, więc test widzi, co Kamil zabrał człowiekowi.
"""

import io
import os
import sys
from dataclasses import replace

import pytest
from PIL import Image

from openkamil import config, narzedzia
from openkamil.ekran import cel, reka, tlo
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.ekran import narzedzia_okien as no
from openkamil.ekran import zgody_mac as zm
from openkamil.ekran.dane_okien import Ekran, Okno, Pozycja
from openkamil.pamiec import Gdzie
from openkamil.rozmowa import spoznienie
from openkamil.rozmowa.model import Miejsce

NOTATKI, POCZTA = 10, 20

tylko_w_tle = pytest.mark.skipif(
    sys.platform == "win32",
    reason="praca w tle i wskazywanie po nazwie (element, okno, na_wierzch) są tylko na Macu; na Windowsie tych pól nie ma",
)


class El:
    """Element okna; `czyta` to, co widzi drzewo."""

    def __init__(self, rola, nazwa="", wartosc="", ramka=(0, 0, 50, 20), haslo=False, na_klik=None, w_tle=True):
        self.rola, self.nazwa, self.wartosc, self.ramka, self.haslo = rola, nazwa, wartosc, ramka, haslo
        self.na_klik, self.w_tle = na_klik, w_tle


class Wezel:
    def __init__(self, nr, el):
        self.nr, self.el = nr, el
        self.rola, self.nazwa, self.wartosc, self.ramka, self.haslo = el.rola, el.nazwa, el.wartosc, el.ramka, el.haslo

    def linia(self):
        w = f" = „{self.wartosc}”" if self.wartosc and not self.haslo else ""
        return f"[{self.nr}] {self.rola} „{self.nazwa}”{w}"


class Komputer:
    """Moduł ekranu i moduł okien w jednym: `okna()` bez argumentów oddaje moduł, jak w mac.py."""

    def __init__(self):
        self.przod, self.zablokowane, self.bezruch, self.mysz = POCZTA, False, 0.0, (500.0, 500.0)
        self.ruchy, self.kliki, self.wpisane, self.klawisze, self.z_menu, self.w_tle = [], [], [], [], [], []
        self.programy = {NOTATKI: "Notatki", POCZTA: "Poczta"}
        self.kategoria = "productivity"
        self.kursor_w = {NOTATKI: None, POCZTA: None}
        self.kursor_tekstu = (0, 0)
        self.odporny = False  # program ignoruje pisanie w tle
        self.imie = El("TextField", "Imię", ramka=(20, 100, 200, 20))
        self.opis = El("TextArea", "Opis", ramka=(20, 140, 200, 80))
        self.tajne = El("TextField", "Hasło", "tajne123", ramka=(20, 240, 200, 20), haslo=True)
        self.dodaj = El("Button", "Dodaj", ramka=(20, 280, 80, 20), na_klik=self._dodaj)
        self.zapisz = El("Button", "Zapisz", ramka=(120, 280, 80, 20), na_klik=lambda: self.kliki.append("ZAPIS"))
        self.lista = El("StaticText", "", "lista pusta", ramka=(20, 320, 200, 20))
        self.karta = El("Cell", "Karta A", ramka=(300, 100, 60, 20))
        self.kolumna = El("Group", "Gotowe", ramka=(500, 100, 100, 200))
        self.elementy = {
            1: [
                self.imie,
                self.opis,
                self.tajne,
                self.dodaj,
                self.zapisz,
                self.lista,
                self.karta,
                self.kolumna,
            ],
            2: [El("StaticText", "", "druga notatka")],
            3: [El("TextArea", "Wiadomość")],
        }
        self.lista_okien = [
            Okno(POCZTA, "Poczta", "Nowa wiadomość", (0.0, 25.0, 900.0, 700.0), z_przodu=True, id=3, el="o3"),
            Okno(NOTATKI, "Notatki", "Zakupy", (100.0, 50.0, 800.0, 600.0), id=1, el="o1"),
            Okno(NOTATKI, "Notatki", "Praca", (200.0, 60.0, 400.0, 300.0), id=2, el="o2"),
        ]
        self.lista_ekranow = [Ekran(1, (0.0, 0.0, 1600.0, 900.0), True, "Wbudowany", 1, (0.0, 25.0, 1600.0, 800.0))]
        self.pozycje = {
            NOTATKI: [
                Pozycja(("Plik", "Nowa"), skrot="cmd+n"),
                Pozycja(("Plik", "Usuń"), skrot="cmd+backspace"),
                Pozycja(("Plik", "Archiwizuj"), skrot="cmd+s"),
                Pozycja(("Edycja", "Cofnij"), czynna=False, skrot="cmd+z"),
                Pozycja(("Widok", "Sortuj", "Nazwa")),
                Pozycja(("Widok", "Grupuj", "Nazwa"), zaznaczona=True),
            ],
            POCZTA: [],
        }

    def _dodaj(self):
        self.lista.wartosc = f"dodano {self.imie.wartosc}"

    # --- moduł ekranu ---
    def pid_aplikacji(self, nazwa):
        return next((p for p, n in self.programy.items() if n == nazwa), None)

    def program_z_przodu(self, _pid=None):
        return {"kategoria": self.kategoria, "schematy": [], "rozmowy": False}

    def _okno_drzewa(self, pid, el):
        return next(o for o in self.lista_okien if (o.el == el if el else o.pid == pid))

    def drzewo(self, pid=None, maks=0, okno=None):
        o = self._okno_drzewa(pid or self.przod, okno)
        wezly = [Wezel(i, e) for i, e in enumerate(self.elementy[o.id], start=1)]
        naglowek = f"Aplikacja: {o.program}; okno: „{o.tytul}”; elementów: {len(wezly)}"
        return "\n".join([naglowek, *(w.linia() for w in wezly)]), wezly

    def _prawdziwe(self, co):
        self.ruchy.append(co)

    def kliknij_wezel(self, w):
        self._prawdziwe(f"mysz {w.el.nazwa}")
        self._klik(w.el)
        return f"kliknięto [{w.nr}] {w.rola} „{w.nazwa}”"

    def _klik(self, el):
        self.kliki.append(el.nazwa)
        if el.rola in cel.POLA:
            self.kursor_w[self.przod] = el
        if el.na_klik:
            el.na_klik()

    def kliknij(self, x, y, razy=1):
        self._prawdziwe(f"mysz {x:.0f},{y:.0f} ×{razy}")

    def wpisz(self, tekst):
        self._prawdziwe("klawiatura")
        self.wpisane.append(tekst)
        if (el := self.kursor_w[self.przod]) is not None:
            el.wartosc += tekst

    wklej = wpisz

    def klawisz(self, skrot):
        self._prawdziwe(f"klawisz {skrot}")
        self.klawisze.append(skrot)
        if skrot == "backspace" and self.kursor_w[self.przod] is not None:
            self.kursor_w[self.przod].wartosc = ""

    # --- moduł okien ---
    def okna(self, *pid):
        if not pid:
            return self
        pierwsze = next((o.el for o in self.lista_okien if o.pid == self.przod), None)
        return [replace(o, z_przodu=o.el == pierwsze) for o in self.lista_okien if pid[0] in (None, o.pid)]

    def ekrany(self):
        return self.lista_ekranow

    def uruchomione(self):
        return [(p, n, p == self.przod, False) for p, n in self.programy.items()] + [(30, "Finder", False, False)]

    def odswiez(self, o):
        return next(x for x in self.lista_okien if x.el == o.el)

    def _zmien(self, o, **kw):
        i = next(i for i, x in enumerate(self.lista_okien) if x.el == o.el)
        self.lista_okien[i] = replace(self.lista_okien[i], **kw)
        return self.lista_okien[i]

    def ustaw_ramke(self, o, ramka):
        return self._zmien(o, ramka=tuple(map(float, ramka)))

    def stan_okna(self, o, stan):
        if stan == "zwin":
            self._zmien(o, zwiniete=True)
        elif stan == "przywroc":
            self._zmien(o, zwiniete=False, ukryte=False)
        elif stan == "na_przod":
            self.lista_okien.sort(key=lambda x: x.el != o.el)
            self.na_przod(o.pid)

    def z_przodu(self):
        return self.przod, self.programy.get(self.przod, "Finder")

    def na_przod(self, pid):
        self.ruchy.append(f"przód {self.programy[pid]}")
        self.przod = pid
        return True

    def kursor(self):
        return self.mysz

    def ustaw_kursor(self, x, y):
        self.mysz = (x, y)

    def menu(self, pid, _od=""):
        return self.pozycje[pid]

    def wybierz_z_menu(self, _pid, x):
        self.z_menu.append(x.sciezka)

    def kliknij_prawym(self, x, y):
        self._prawdziwe(f"prawy {x:.0f},{y:.0f}")

    def przeciagnij(self, z, do, _s=0.6):
        self._prawdziwe(f"przeciąganie {z[0]:.0f},{z[1]:.0f} -> {do[0]:.0f},{do[1]:.0f}")

    def umie_nacisnac(self, el):
        return el.w_tle and el.rola == "Button"

    def nacisnij(self, el):
        self._klik(el)
        return True

    def wpisz_w(self, el, tekst):
        if self.odporny:
            return False
        el.wartosc += tekst
        return True

    def zastap_w(self, el, tekst):
        el.wartosc = "" if self.odporny else tekst
        return not self.odporny

    def podnies(self, el):
        pass

    def fokus_na(self, el):
        self.kursor_w[NOTATKI] = el
        return True

    def _opis(self, el, pid):
        if el is None:
            return {}
        return {"rola": el.rola, "nazwa": el.nazwa, "wartosc": el.wartosc, "haslo": el.haslo, "el": el, "pid": pid}

    def fokus(self, *pid):
        return self._opis(self.kursor_w[pid[0] if pid else self.przod], pid[0] if pid else self.przod)

    def zaznaczenie(self, _pid):
        return self.kursor_tekstu

    def zaznacz_wszystko(self, pid):
        el = self.kursor_w[pid]
        self.kursor_tekstu = (0, len(el.wartosc)) if el else self.kursor_tekstu
        return bool(el and el.wartosc)

    def element_w(self, x, y, pid=None):
        for o in self.lista_okien:
            if pid is None and o.pid != self.przod and any(k.pid == self.przod for k in self.lista_okien):
                continue
            if pid is not None and o.pid != pid:
                continue
            for e in self.elementy[o.id]:
                if e.ramka[0] <= x <= e.ramka[0] + e.ramka[2] and e.ramka[1] <= y <= e.ramka[1] + e.ramka[3]:
                    return self._opis(e, o.pid)
            return {"rola": "Window", "nazwa": o.tytul, "pid": o.pid}
        return {}

    def klawisz_do(self, pid, skrot):
        self.w_tle.append((pid, skrot))

    def zablokowany(self):
        return self.zablokowane

    def bez_ruchu_s(self):
        return self.bezruch

    def obraz_okna(self, o):
        return Image.new("RGB", (int(o.ramka[2] * 2), int(o.ramka[3] * 2)), "white")

    def obraz_ekranu(self, _e):
        return Image.new("RGB", (1600, 900), "white")

    def pola_hasel(self, _o=None):
        return [self.tajne.ramka]


@pytest.fixture
def s(monkeypatch):
    from openkamil.__main__ import migruj

    k = Komputer()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("OPENKAMIL_EKRAN", raising=False)
    config.ustawienia.cache_clear()
    migruj()
    monkeypatch.setattr(spoznienie, "na_komputerze", lambda: True)
    monkeypatch.setattr(ne, "_mac", lambda: k)
    k.zgody = {zm.DOSTEPNOSC: True, zm.NAGRYWANIE: True}
    monkeypatch.setattr(ne.zm, "stan", lambda z: k.zgody.get(z))
    monkeypatch.setattr(zm, "otworz_program", lambda n, **_: None)
    zegar = {"t": 1000.0}  # czas płynie tylko we śnie, więc czekanie na człowieka niczego nie kosztuje
    k.co_sekunde = lambda: None

    def spij(ile):
        zegar["t"] += ile
        k.co_sekunde()

    for m in (tlo.time, ne.time, no.time, reka.time):
        monkeypatch.setattr(m, "sleep", spij)
        monkeypatch.setattr(m, "monotonic", lambda: zegar["t"])
    monkeypatch.setattr(tlo, "_kamil", 0.0)
    monkeypatch.setattr(tlo, "_czlowiek", -1e9)
    return k


@pytest.fixture
def p():
    return narzedzia.Praca(
        Gdzie("wlasciciel", "slack:T1", autor="UANIA"),
        kto="slack:T1:UANIA",
        miejsce=Miejsce("slack", "T1", "C1", "1.1"),
    )


def wywolaj(p, nazwa, a):
    if nazwa in {n.nazwa for n in no.narzedzia()}:  # z katalogu Kamil woła je pośrednio
        nazwa, a = "narzedzia_wywolaj", {"nazwa": nazwa, "argumenty": a}
    return narzedzia.wywolaj(p, nazwa, a)


def ok(p, narz, **a):
    wynik, blad = wywolaj(p, narz, a)
    assert not blad, wynik
    return wynik


def zle(p, nazwa, **a):
    wynik, blad = wywolaj(p, nazwa, a)
    assert blad, wynik
    return wynik


# --- rejestr ---------------------------------------------------------------------------------------------------------
def test_nowe_narzedzia_sa_w_katalogu_i_tylko_dla_wlasciciela(s, p):
    lista = {n.nazwa: n for n in no.narzedzia()}
    assert set(lista) == {"ekran_okna", "ekran_okno", "ekran_menu", "ekran_przeciagnij", "ekran_kroki", "ekran_nagraj"}
    obcy = narzedzia.Praca(Gdzie("slack:T:KOLEGA"), kto="slack:T:KOLEGA")
    for n in lista.values():
        assert n.w_katalogu and n.dostepne(p) and not n.dostepne(obcy), n.nazwa
    assert [n.nazwa for n in lista.values() if n.czyta] == ["ekran_okna"]


def test_bez_zgody_systemu_nowe_narzedzia_prowadza_do_prosby(s, p):
    s.zgody[zm.DOSTEPNOSC] = False
    assert "ekran_popros_o_zgode" in zle(p, "ekran_okna")
    s.zgody = {zm.DOSTEPNOSC: True, zm.NAGRYWANIE: False}
    assert "Nagrywanie" in zle(p, "ekran_nagraj", akcja="start")


def test_system_bez_ukladania_okien_mowi_co_dziala(s, p, monkeypatch):
    monkeypatch.setattr(ne, "_mac", lambda: object())
    assert "ekran_kliknij" in zle(p, "ekran_okna") and "ekran_zrzut" in zle(p, "ekran_kroki", kroki=[{"co": "klawisz"}])


# --- spis i wybór okna -----------------------------------------------------------------------------------------------
def test_spis_okien_pokazuje_ekran_numery_i_program_bez_okna(s, p):
    s.lista_okien[2] = replace(s.lista_okien[2], zwiniete=True)
    t = ok(p, "ekran_okna")
    assert "1 (główny) „Wbudowany” 1600×900 w (0,0)" in t
    assert "[1] Notatki: „Zakupy”, 800×600 w (100,50)" in t
    assert "„Praca”, 400×300 w (200,60), zwinięte" in t and "z przodu, tu pisze człowiek" in t
    assert "Uruchomione bez okna: Finder" in t
    assert s.ruchy == []
    assert "Poczta" not in ok(p, "ekran_okna", aplikacja="Notatki")
    assert "Bez szukaj" in ok(p, "ekran_okna", szukaj="nie ma takiego")


def test_okno_po_tytule_i_numerze_a_niejednoznaczne_wymienia_numery(s, p):
    assert "druga notatka" in ok(p, "ekran_drzewo", okno="Praca")
    assert "Imię" in ok(p, "ekran_drzewo", okno="1")
    t = zle(p, "ekran_drzewo", okno="a")
    assert "okno 1" in t and "okno 2" in t
    assert "ekran_okna" in zle(p, "ekran_drzewo", okno="Faktury")


@tylko_w_tle
def test_wybrane_okno_zostaje_celem_nastepnych_krokow(s, p):
    ok(p, "ekran_drzewo", okno="Zakupy")
    s.przod = POCZTA  # człowiek wrócił do poczty
    ok(p, "ekran_kliknij", element="Dodaj")
    assert s.kliki == ["Dodaj"] and s.ruchy == []


def test_zrzut_okna_w_tle_przelicza_punkty_i_zaslania_haslo(s, p):
    from openkamil.ekran.narzedzia_ekranu import _zrzut

    opis, png = _zrzut(p, {"okno": "Zakupy"})
    ob = Image.open(io.BytesIO(png)).convert("RGB")
    assert ob.width == reka.MAX_BOK and "x = 100 + 0.625·px, y = 50 + 0.625·py" in opis
    # pole hasła (20..220, 240..260) na ekranie to w tym oknie (100,50) część przycięta z lewej
    assert ob.getpixel((round((150 - 100) / 0.625), round((250 - 50) / 0.625))) == (0, 0, 0)
    assert ob.getpixel((round((400 - 100) / 0.625), round((250 - 50) / 0.625))) == (255, 255, 255)
    assert "zasłonięte" in opis and s.ruchy == []


# --- układanie okien -------------------------------------------------------------------------------------------------
def test_dwa_okna_obok_siebie_bez_zabierania_ekranu(s, p):
    ok(p, "ekran_okno", okno="Zakupy", uklad="lewa")
    ok(p, "ekran_okno", aplikacja="Poczta", uklad="prawa")
    r = {o.tytul: o.ramka for o in s.lista_okien}
    assert r["Zakupy"] == (0.0, 25.0, 800.0, 800.0) and r["Nowa wiadomość"] == (800.0, 25.0, 800.0, 800.0)
    assert s.ruchy == []


def test_okno_na_drugi_ekran_i_poza_ekran(s, p):
    s.lista_ekranow.append(Ekran(2, (1600.0, 0.0, 1000.0, 800.0), False, "Duży"))
    ok(p, "ekran_okno", okno="Praca", ekran=2)
    assert s.lista_okien[2].ramka == (1900.0, 250.0, 400.0, 300.0)
    assert "nie byłoby widać" in zle(p, "ekran_okno", okno="Praca", x=5000, y=100)
    assert "80×60" in zle(p, "ekran_okno", okno="Praca", szer=10, wys=10)
    assert "nie ma ekranu 3" in zle(p, "ekran_okno", okno="Praca", ekran=3)


def test_okno_ktore_nie_chce_rozmiaru_mowi_jaki_ma(s, p, monkeypatch):
    prawdziwe = s.ustaw_ramke
    monkeypatch.setattr(s, "ustaw_ramke", lambda o, r: prawdziwe(o, (r[0], r[1], 500, 400)), raising=False)
    t = ok(p, "ekran_okno", okno="Praca", szer=300, wys=200)
    assert "500×400" in t and "nie pozwolił" in t


def test_zwiniete_okno_trzeba_najpierw_przywrocic(s, p):
    assert "zwinięte" in ok(p, "ekran_okno", okno="Praca", akcja="zwin")
    assert "akcja=przywroc" in zle(p, "ekran_okno", okno="Praca", uklad="lewa")
    ok(p, "ekran_okno", okno="Praca", uklad="lewa", akcja="przywroc")
    assert not s.lista_okien[2].zwiniete and s.lista_okien[2].ramka[2] == 800.0


# --- menu ------------------------------------------------------------------------------------------------------------
def test_menu_spis_i_wybor_w_tle(s, p):
    t = ok(p, "ekran_menu", aplikacja="Notatki")
    assert "Plik > Nowa [cmd+n]" in t and "Cofnij [cmd+z] (nieczynne)" in t and "Grupuj > Nazwa (włączone)" in t
    assert ok(p, "ekran_menu", aplikacja="Notatki", szukaj="nowa").endswith("Plik > Nowa [cmd+n]")
    ok(p, "ekran_menu", sciezka="Nowa")
    assert s.z_menu == [("Plik", "Nowa")] and s.ruchy == []
    assert "Widok > Sortuj > Nazwa; Widok > Grupuj > Nazwa" in zle(p, "ekran_menu", sciezka="Nazwa")
    assert "nieczynne" in zle(p, "ekran_menu", sciezka="Edycja > Cofnij")


@pytest.mark.parametrize("sciezka", ["Plik > Usuń", "Usuń", "Archiwizuj"])
def test_ostateczny_krok_z_menu_idzie_przez_zgode(s, p, sciezka):
    ok(p, "ekran_menu", aplikacja="Notatki")
    assert "ekran_zatwierdz_krok" in zle(p, "ekran_menu", sciezka=sciezka)
    assert s.z_menu == []


# --- praca w tle -----------------------------------------------------------------------------------------------------
@tylko_w_tle
def test_klik_i_pisanie_w_tle_nie_ruszaja_ekranu_ani_kursora(s, p):
    ok(p, "ekran_drzewo", okno="Zakupy")
    assert "w tle" in ok(p, "ekran_wpisz", element="Imię", tekst="Ola")
    assert "w tle" in ok(p, "ekran_wpisz", element="Opis", tekst="raz\ndwa")
    assert "w tle" in ok(p, "ekran_wpisz", element="Imię", tekst="Ewa", zastap=True)
    ok(p, "ekran_kliknij", element="Dodaj")
    ok(p, "ekran_klawisz", skrot="cmd+n")
    assert (s.imie.wartosc, s.opis.wartosc, s.lista.wartosc) == ("Ewa", "raz\ndwa", "dodano Ewa")
    assert s.z_menu == [("Plik", "Nowa")]
    assert s.ruchy == [] and s.przod == POCZTA and s.mysz == (500.0, 500.0)


@tylko_w_tle
def test_w_tle_obowiazuja_te_same_bezpieczniki(s, p):
    ok(p, "ekran_drzewo", okno="Zakupy")
    assert "ekran_zatwierdz_krok" in zle(p, "ekran_kliknij", element="Zapisz")
    assert "hase" in zle(p, "ekran_wpisz", element="Hasło", tekst="abc")
    assert "hase" in zle(p, "ekran_kliknij", element="Hasło")
    assert "ekran_zatwierdz" in zle(p, "ekran_klawisz", skrot="cmd+s")
    assert "tajne123" not in ok(p, "ekran_drzewo", okno="Zakupy")
    s.pozycje[NOTATKI].append(Pozycja(("Plik", "Wyślij"), skrot="cmd+shift+y"))
    assert "ekran_zatwierdz_krok" in zle(p, "ekran_klawisz", skrot="cmd+shift+y")
    assert s.kliki == [] and s.z_menu == [] and s.w_tle == [] and s.ruchy == []


@tylko_w_tle
def test_enter_w_komunikatorze_w_tle_nie_wysyla(s, p):
    s.kategoria = "social-networking"
    ok(p, "ekran_drzewo", okno="Zakupy")
    t = ok(p, "ekran_wpisz", element="Opis", tekst="Cześć\n")
    assert "NIE wysłane" in t and s.opis.wartosc == "Cześć"
    s.kursor_w[NOTATKI] = s.opis
    assert "wysłałby wiadomość" in zle(p, "ekran_klawisz", skrot="enter")
    assert s.w_tle == [] and s.ruchy == []


@tylko_w_tle
def test_gdy_czlowiek_pisze_krok_na_wierzchu_czeka_i_mowi_to_raz(s, p):
    p.postep = lambda t: powiedziane.append(t)
    powiedziane = []
    ok(p, "ekran_drzewo", okno="Zakupy")
    t = zle(p, "ekran_kliknij", element="Karta A")  # nie da się nacisnąć w tle
    assert "Nie zabrałem mu ekranu" in t and "On już o tym wie" in t and "na_wierzchu=teraz" in t
    assert len(powiedziane) == 1 and "Notatki" in powiedziane[0] and "„teraz”" in powiedziane[0]
    zle(p, "ekran_przeciagnij", element="Karta A", do_element="Gotowe")
    assert len(powiedziane) == 1
    assert s.ruchy == [] and s.przod == POCZTA


@tylko_w_tle
def test_przerwa_czlowieka_wystarcza_i_ekran_wraca(s, p):
    ok(p, "ekran_drzewo", okno="Zakupy")
    s.co_sekunde = lambda: setattr(s, "bezruch", s.bezruch + 0.5)
    ok(p, "ekran_kliknij", element="Karta A")
    assert s.ruchy == ["przód Notatki", "mysz Karta A", "przód Poczta"]
    assert s.przod == POCZTA and s.mysz == (500.0, 500.0)


@tylko_w_tle
def test_zgoda_czlowieka_teraz_nie_czeka(s, p):
    ok(p, "ekran_drzewo", okno="Zakupy")
    ok(p, "ekran_kliknij", element="Karta A", na_wierzchu="teraz")
    assert s.ruchy[0] == "przód Notatki" and "mysz Karta A" in s.ruchy


@tylko_w_tle
def test_gdy_nikogo_nie_ma_kamil_pracuje_zwykla_mysza_i_nie_oddaje_ekranu(s, p):
    s.bezruch = 4000.0
    ok(p, "ekran_drzewo", okno="Zakupy")
    ok(p, "ekran_kliknij", element="Dodaj")
    assert s.ruchy == ["przód Notatki", "mysz Dodaj"] and s.przod == NOTATKI


def test_skrot_z_menu_nieczynnego_w_tle_bierze_ekran_w_przerwie(s, p):
    s.kursor_w[NOTATKI] = s.imie
    s.imie.wartosc = "Ola"
    ok(p, "ekran_drzewo", okno="Zakupy")
    assert "zaznaczono całe pole" in ok(p, "ekran_klawisz", skrot="cmd+a")
    assert s.ruchy == [] and s.kursor_tekstu == (0, 3)
    assert "człowiek pracuje" in zle(p, "ekran_klawisz", skrot="cmd+z")  # w tle to skrót bez skutku
    s.bezruch = 60.0
    ok(p, "ekran_klawisz", skrot="cmd+z")
    assert s.ruchy == ["przód Notatki", "klawisz cmd+z", "przód Poczta"] and s.w_tle == []


def test_ruch_kursora_w_polu_liczy_sie_jako_skutek(s, p):
    ok(p, "ekran_drzewo", okno="Zakupy")
    s.klawisz_do = lambda _pid, _k: setattr(s, "kursor_tekstu", (5, 0))
    assert ok(p, "ekran_klawisz", skrot="right").startswith("naciśnięto right")


@tylko_w_tle
def test_zablokowany_ekran_zostawia_prace_w_tle(s, p):
    s.zablokowane, s.bezruch = True, 4000.0
    ok(p, "ekran_drzewo", okno="Zakupy")
    ok(p, "ekran_kliknij", element="Dodaj")
    assert "zablokowany" in zle(p, "ekran_kliknij", element="Karta A")
    assert s.kliki == ["Dodaj"] and s.ruchy == []


def test_klawisz_w_tle_bez_skutku_mowi_co_dalej(s, p):
    ok(p, "ekran_drzewo", okno="Zakupy")
    t = ok(p, "ekran_klawisz", skrot="f5")
    assert s.w_tle == [(NOTATKI, "f5")] and "nic się nie zmieniło" in t and "gdy_wolny" in t


# --- wskazanie elementu ----------------------------------------------------------------------------------------------
@tylko_w_tle
def test_element_ktory_jest_dwa_razy_wymaga_wyboru(s, p):
    s.elementy[1].append(El("Button", "Dodaj", na_klik=lambda: s.kliki.append("drugi")))
    ok(p, "ekran_drzewo", okno="Zakupy")
    assert "ktory=1" in zle(p, "ekran_kliknij", element="Dodaj")
    ok(p, "ekran_kliknij", element="Dodaj", ktory=2)
    assert s.kliki == ["Dodaj", "drugi"]
    assert "Widać m.in.: Imię" in zle(p, "ekran_kliknij", element="Nieznane")


@tylko_w_tle
def test_podpis_obok_pola_wskazuje_pole(s, p):
    pole = El("TextField", "", ramka=(120, 400, 150, 20))
    s.elementy[1] += [El("StaticText", "", "Adres:", ramka=(20, 400, 60, 20)), pole]
    ok(p, "ekran_drzewo", okno="Zakupy")
    ok(p, "ekran_wpisz", element="Adres", tekst="Polna 1")
    assert pole.wartosc == "Polna 1"


# --- przeciąganie ----------------------------------------------------------------------------------------------------
def test_przeciaganie_miedzy_elementami_i_kosz(s, p):
    s.bezruch = 4000.0
    ok(p, "ekran_drzewo", okno="Zakupy")
    t = ok(p, "ekran_przeciagnij", element="Karta A", do_element="Gotowe")
    assert "przeciąganie 330,110 -> 550,200" in s.ruchy and "na „Gotowe”" in t
    s.elementy[1].append(El("Button", "Kosz", ramka=(700, 100, 40, 40)))
    ile = len(s.ruchy)
    assert "ekran_zatwierdz_krok" in zle(p, "ekran_przeciagnij", element="Karta A", do_element="Kosz")
    assert not any(r.startswith("przeciąganie") for r in s.ruchy[ile:])
    assert "gdzie puścić" in zle(p, "ekran_przeciagnij", element="Karta A")


@tylko_w_tle
def test_zaslonietego_miejsca_nie_klika(s, p, monkeypatch):
    s.bezruch = 4000.0
    ok(p, "ekran_drzewo", okno="Zakupy")
    monkeypatch.setattr(s, "element_w", lambda *_: {"rola": "Button", "nazwa": "OK", "pid": POCZTA}, raising=False)
    assert "zasłania" in zle(p, "ekran_kliknij", element="Karta A")
    assert s.kliki == []


# --- kilka kroków ----------------------------------------------------------------------------------------------------
@tylko_w_tle
def test_kroki_wypelniaja_formularz_i_pokazuja_zmiany(s, p):
    t = ok(
        p,
        "ekran_kroki",
        okno="Zakupy",
        kroki=[
            {"co": "wpisz", "element": "Imię", "tekst": "Ola", "oczekuj": "Ola"},
            {"co": "kliknij", "element": "Dodaj", "oczekuj": "dodano Ola"},
            {"co": "czekaj", "zniknie": "lista pusta"},
        ],
    )
    assert t.startswith("Wykonane wszystkie kroki (3)") and "+ StaticText „” = „dodano Ola”" in t
    assert "- StaticText „” = „lista pusta”" in t and s.ruchy == []


@tylko_w_tle
def test_kroki_staja_na_pierwszym_bledzie(s, p):
    t = ok(
        p,
        "ekran_kroki",
        okno="Zakupy",
        kroki=[
            {"co": "wpisz", "element": "Imię", "tekst": "Ola"},
            {"co": "kliknij", "element": "Zapisz"},
            {"co": "kliknij", "element": "Dodaj"},
        ],
    )
    assert "ZATRZYMANE. Wykonane 1 z 3" in t and "ekran_zatwierdz_krok" in t
    assert "Niewykonane: 2. kliknij „Zapisz”; 3. kliknij „Dodaj”" in t
    assert s.kliki == []


@tylko_w_tle
def test_kroki_staja_gdy_nie_ma_skutku(s, p):
    s.dodaj.na_klik = None
    t = ok(
        p,
        "ekran_kroki",
        okno="Zakupy",
        kroki=[{"co": "kliknij", "element": "Dodaj", "oczekuj": "dodano"}, {"co": "klawisz", "skrot": "f5"}],
    )
    assert "wykonane, ale w oknie nie pojawiło się „dodano”" in t and "Niewykonane: 2. klawisz „f5”" in t
    assert s.w_tle == []


def test_kroki_nieznane_i_ostateczne_nie_ruszaja_niczego(s, p):
    for k in ({"co": "zatwierdz_krok", "przycisk": "Zapisz"}, {"co": "polecenie", "polecenie": "ls"}):
        assert "krok 2" in zle(p, "ekran_kroki", okno="Zakupy", kroki=[{"co": "kliknij", "element": "Dodaj"}, k])
    assert s.kliki == []
    assert "krok 1 (kliknij „Brak”)" in zle(
        p, "ekran_kroki", okno="Zakupy", kroki=[{"co": "kliknij", "element": "Brak"}]
    )


@tylko_w_tle
def test_kroki_oddaja_ekran_raz(s, p):
    s.bezruch = 60.0  # przerwa, ale człowiek jest w pobliżu
    ok(
        p,
        "ekran_kroki",
        okno="Zakupy",
        kroki=[{"co": "kliknij", "element": "Karta A"}, {"co": "kliknij", "element": "Gotowe"}],
    )
    assert s.ruchy == ["przód Notatki", "mysz Karta A", "mysz Gotowe", "przód Poczta"]


@tylko_w_tle
def test_slad_do_filmu_nie_zawiera_wpisanego_tekstu(s, p):
    class Film:
        kroki = []

        def krok(self, co, ramka=None):
            self.kroki.append((co, ramka))

    ok(p, "ekran_drzewo", okno="Zakupy")
    cel.stan(p).nagranie = Film()
    ok(p, "ekran_wpisz", element="Imię", tekst="tajemnica")
    ok(p, "ekran_kliknij", element="Dodaj")
    ok(p, "ekran_menu", sciezka="Nowa")
    assert [k[0] for k in Film.kroki] == ["wpisanie w pole „Imię”", "kliknięcie „Dodaj”", "menu Plik > Nowa"]
    assert Film.kroki[1][1] == s.dodaj.ramka and Film.kroki[2][1] is None


@tylko_w_tle
def test_menu_spod_prawego_przycisku_widac_i_mozna_z_niego_wybrac(s, p, monkeypatch):
    kosz = El("MenuItem", "Przenieś do Kosza")
    menu = [El("MenuItem", "Duplikuj", na_klik=lambda: None), kosz]
    prawy, przod = s.kliknij_prawym, s.na_przod

    def rozwin(x, y):
        prawy(x, y)
        s.elementy[1] += menu

    def zamknij(pid):  # menu znika, gdy z przodu staje inny program
        s.elementy[1] = [e for e in s.elementy[1] if e not in menu]
        return przod(pid)

    monkeypatch.setattr(s, "kliknij_prawym", rozwin)
    monkeypatch.setattr(s, "na_przod", zamknij)
    s.bezruch = 60.0
    wynik = ok(p, "ekran_kliknij", element="Karta A", jak="prawym", okno="Zakupy")
    assert "„Karta A”; w menu: Duplikuj, Przenieś do Kosza." in wynik
    prawym = {"co": "kliknij", "element": "Karta A", "jak": "prawym"}
    assert "Wykonane wszystkie" in ok(p, "ekran_kroki", kroki=[prawym, {"co": "kliknij", "element": "Duplikuj"}])
    assert s.kliki == ["Duplikuj"]
    wynik = ok(p, "ekran_kroki", kroki=[prawym, {"co": "kliknij", "element": "Przenieś do Kosza"}])
    assert "ZATRZYMANE" in wynik and s.kliki == ["Duplikuj"]


@tylko_w_tle
def test_podpis_obok_pola_trafia_do_filmu(s, p):
    class Film:
        kroki = []

        def krok(self, co, ramka=None):
            self.kroki.append(co)

    s.imie.nazwa = ""
    s.elementy[1].insert(0, El("StaticText", "", "Adres:", ramka=(-80, 100, 60, 20)))
    ok(p, "ekran_drzewo", okno="Zakupy")
    cel.stan(p).nagranie = Film()
    assert "„Adres”" in ok(p, "ekran_wpisz", element="Adres", tekst="Polna 1")
    assert Film.kroki == ["wpisanie w pole „Adres”"]


def test_spis_programow_pyta_jeszcze_raz_gdy_system_chwilowo_nic_nie_zna(monkeypatch):
    pytest.importorskip("Quartz")
    from openkamil.ekran import mac

    class Program:
        def processIdentifier(self):  # noqa: N802
            return os.getpid()

    odpowiedzi = [[], [Program()], [], [], [Program()]]
    monkeypatch.setattr(mac, "_spis_programow", lambda: odpowiedzi.pop(0))
    monkeypatch.setattr(mac.time, "sleep", lambda _s: None)
    mac._znane.clear()
    assert len(mac.programy()) == 1 and len(odpowiedzi) == 3
    assert len(mac.programy()) == 1 and not odpowiedzi
    mac._znane.clear()


@pytest.mark.parametrize(
    ("napis", "pyta"),
    [
        ("Przenieś do Kosza", True),
        ("Przenieś „umowa.pdf” do Kosza", True),
        ("Move to Trash", True),
        ("Move to Bin", True),
        ("Opróżnij Kosz…", True),
        ("Przenieś do folderu", False),
        ("Pokaż Kosz", False),
        ("Move to Binder", False),
    ],
)
def test_kosz_z_menu_pyta_tak_samo_jak_skrot(napis, pyta):
    assert bool(ne.OSTATECZNE.match(napis)) is pyta


# --- okno człowieka zostaje na wierzchu -------------------------------------------------------------------------------
@pytest.fixture
def otwieranie(s, monkeypatch, tmp_path):
    """`open` na niby: bez pracy w tle program wychodzi na wierzch, jak na prawdziwym Macu."""

    def program(nazwa, w_tle=False):
        if not w_tle:
            s.na_przod(s.pid_aplikacji(nazwa))

    def plik(_sciezka, _aplikacja=None, w_tle=False):
        s.lista_okien.append(Okno(NOTATKI, "Notatki", "Plan urlopów.txt", (0.0, 25.0, 300.0, 300.0), id=4, el="o4"))
        s.elementy[4] = [El("StaticText", "", "plan")]
        if not w_tle:
            s.na_przod(NOTATKI)

    monkeypatch.setattr(zm, "otworz_program", program)
    monkeypatch.setattr(zm, "otworz_plik", plik)
    (tmp_path / "Plan urlopów.txt").write_text("plan")
    monkeypatch.setattr(ne, "_sciezka", lambda a: tmp_path / a["sciezka"])
    return s


def test_program_i_plik_otwieraja_sie_za_oknem_czlowieka(otwieranie, p):
    t = ok(p, "ekran_otworz_program", nazwa="Notatki")
    assert otwieranie.przod == POCZTA and otwieranie.ruchy == [] and "w tle" in t
    p.ekran = None
    t = ok(p, "ekran_otworz", sciezka="Plan urlopów.txt")
    assert otwieranie.przod == POCZTA and otwieranie.ruchy == [] and "w tle" in t
    assert "plan" in ok(p, "ekran_drzewo")  # następny odczyt czyta otwarty plik, nie okno człowieka
    ok(p, "ekran_kroki", kroki=[{"co": "otworz_program", "nazwa": "Notatki"}])
    assert otwieranie.przod == POCZTA and otwieranie.ruchy == []


@tylko_w_tle
@pytest.mark.parametrize(
    ("nazwa", "a"),
    [
        ("ekran_otworz_program", {"nazwa": "Notatki", "na_wierzch": True}),
        ("ekran_otworz", {"sciezka": "Plan urlopów.txt", "na_wierzch": True}),
        ("ekran_okno", {"okno": "Zakupy", "akcja": "na_przod"}),
    ],
)
def test_wysuniecie_na_prosbe_mowi_ze_zaslonilo_okno_czlowieka(otwieranie, p, nazwa, a):
    t = ok(p, nazwa, **a)
    assert otwieranie.przod == NOTATKI
    assert "zasłoniło człowiekowi okno programu Poczta" in t and "jednym zdaniem" in t
    assert "zasłoniło" not in ok(p, nazwa, **a)  # już jest z przodu, nie ma o czym mówić drugi raz


@tylko_w_tle
def test_przy_pustym_biurku_nie_ma_komu_mowic_o_zaslonietym_oknie(otwieranie, p):
    otwieranie.bezruch = tlo.NIEOBECNY_S + 60
    assert "zasłoniło" not in ok(p, "ekran_otworz_program", nazwa="Notatki", na_wierzch=True)
