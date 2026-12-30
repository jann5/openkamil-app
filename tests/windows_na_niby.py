"""Podstawiony Windows do testów ekranu na Macu i Linuksie: okna, elementy, klawiatura, schowek i pliki w pamięci."""

from __future__ import annotations

import hashlib
import itertools
from pathlib import Path

from openkamil.ekran import windows_system as prawdziwy
from openkamil.ekran.windows_system import BladSystemu, El, Okno

PRZYCISK, POLE_WYBORU, LISTA, POLE, TEKST, KOMORKA, DOKUMENT, OKNO, PANEL, TABELA, MENU = (
    50000,
    50002,
    50003,
    50004,
    50020,
    50029,
    50030,
    50032,
    50033,
    50036,
    50011,
)


class Windows:
    """Tyle Windowsa, ile woła `ekran/windows.py`; każda funkcja ma tę samą nazwę co w `windows_system.py`."""

    BladSystemu, El, Okno, POWLOKA, CZAS_S = BladSystemu, El, Okno, prawdziwy.POWLOKA, 30.0
    PYTANIE_CZYM = prawdziwy.PYTANIE_CZYM

    def __init__(self) -> None:
        self.lista: list[Okno] = []
        self.ramki: dict[int, tuple[int, int, int, int]] = {}
        self.korzenie: dict[int, El] = {}
        self.style: dict[int, int] = {}
        self.klawiatura: El | None = None
        self.zdarzenia: list[tuple] = []
        self.administratorzy: set[int] = set()
        self.zablokowany = False
        self.menu_start: list[tuple[str, str]] = []
        self.rejestr: dict[str, str] = {}
        self.typy: dict[str, str] = {}  # „.docx” → program, który otwiera takie pliki
        self.grozne: set[str] = set()
        self.konsolowe: set[str] = set()
        self.monitory = [(0, 0, 1920, 1080)]
        self.schowek: list[tuple[int, bytes]] = []
        self.po_nacisnieciu: dict[int, object] = {}
        self.po_skrocie = lambda _mody, _vk: None
        self.po_uruchomieniu = lambda _adres, _arg: None
        self.zawieszony: set[int] = set()
        self.mikrofon: set[str] = set()
        self.nieswiezy_stan: tuple[int, int, int] | None = None
        self.plik_zajety = False
        self.zaznaczone = False
        self.foldery: dict[str, Path] = {}
        self._numer = itertools.count(1)

    # --- budowanie ---
    def el(self, typ: int, nazwa: str = "", *dzieci: El, ramka=(10, 10, 100, 20), **k) -> El:
        e = El(typ, nazwa, ramka=ramka, id=(7, next(self._numer)), **k)
        e.com = {"dzieci": list(dzieci), "rodzic": None, "domyslny": False}
        for d in dzieci:
            d.com["rodzic"] = e
        return e

    def okno_z(self, tytul: str, exe: str, opis: str, *dzieci: El, klasa="Okno", pid=None, ramka=(0, 0, 800, 600), **k):
        hwnd = 1000 + next(self._numer)
        o = Okno(hwnd, pid or hwnd, tytul, klasa, exe, opis, **k)
        self.lista.insert(0, o)
        self.ramki[hwnd] = ramka
        self.style[hwnd] = 0x00C00000 if tytul else 0
        self.korzenie[hwnd] = self.el(OKNO, tytul, *dzieci, hwnd=hwnd, pid=o.pid, ramka=ramka)
        return o

    def zamknij(self, hwnd: int) -> None:
        self.lista = [o for o in self.lista if o.hwnd != hwnd]

    # --- windows_system ---
    @staticmethod
    def na_watku(f, _czas=30.0):
        return f()

    def okna(self):
        return list(self.lista)

    def okno(self, hwnd):
        return next(o for o in self.lista if o.hwnd == hwnd)

    def okno_z_przodu(self):
        return next((o.hwnd for o in self.lista if not o.zminimalizowane), 0)

    def okno_glowne(self, hwnd):
        return hwnd if any(o.hwnd == hwnd for o in self.lista) else 0

    def okno_w_punkcie(self, x, y):
        for o in self.lista:
            a, b, c, d = self.ramki[o.hwnd]
            if a <= x < c and b <= y < d and not o.zminimalizowane:
                return o.hwnd
        return 0

    def klasa_okna(self, hwnd):
        return next((o.klasa for o in self.lista if o.hwnd == hwnd), "")

    def pid_okna(self, hwnd):
        return next((o.pid for o in self.lista if o.hwnd == hwnd), 0)

    def exe_procesu(self, pid):
        return next((o.exe for o in self.lista if o.pid == pid), "")

    def ramka_okna(self, hwnd):
        return self.ramki[hwnd]

    def istnieje(self, hwnd):
        return any(o.hwnd == hwnd for o in self.lista)

    def stan_pliku(self, plik):
        if self.nieswiezy_stan or not plik.exists():
            return self.nieswiezy_stan
        s = plik.stat()
        return s.st_mtime_ns, s.st_size, s.st_ino

    def odcisk_pliku(self, plik):
        return hashlib.sha256(plik.read_bytes()).hexdigest() if plik.exists() and not self.plik_zajety else None

    def styl(self, hwnd):
        return self.style.get(hwnd, 0)

    def zawieszone(self, hwnd):
        return hwnd in self.zawieszony

    def rozwin(self, hwnd):
        self.okno(hwnd).zminimalizowane = False
        self.zdarzenia.append(("rozwin", hwnd))

    def pokaz(self, hwnd):
        o = self.okno(hwnd)
        o.zminimalizowane = False
        self.lista.remove(o)
        self.lista.insert(0, o)
        self.zdarzenia.append(("przod", o.opis))
        return True

    def pulpit_dostepny(self):
        return not self.zablokowany

    def wyzsze_uprawnienia(self, pid):
        return pid in self.administratorzy

    def ekrany(self):
        return self.monitory

    def obraz(self, ramka):
        from PIL import Image

        self.zdarzenia.append(("obraz", ramka))
        return Image.new("RGBA", (ramka[2] - ramka[0], ramka[3] - ramka[1]))

    def kliknij(self, x, y, razy=1):
        self.zdarzenia.append(("klik", x, y))

    def skrot(self, mody, vk):
        self.zdarzenia.append(("skrot", tuple(mody), vk))
        self.zaznaczone = (tuple(mody), vk) in (((0x11,), 0x41), ((0x10,), 0x24))
        self.po_skrocie(tuple(mody), vk)

    def znak(self, z):
        self.zdarzenia.append(("znak", z))
        if self.klawiatura is not None:
            self.klawiatura.wartosc = z if self.zaznaczone else self.klawiatura.wartosc + z
            self.zaznaczone = False

    def pusc_modyfikatory(self):
        pass

    def bezczynnosc_s(self):
        return 3.0

    def schowek_zapamietaj(self):
        return list(self.schowek)

    def schowek_ustaw(self, formaty):
        self.schowek = list(formaty)

    def schowek_na_chwile(self, tekst):
        self.schowek = [(13, tekst.encode("utf-16-le"))]

    def programy_menu(self):
        return self.menu_start

    def sciezka_z_rejestru(self, exe):
        return self.rejestr.get(exe)

    def program_typu(self, rozszerzenie):
        return self.typy.get(rozszerzenie.casefold(), "")

    def grozny_typ(self, rozszerzenie):
        return rozszerzenie.casefold() in self.grozne

    def podsystem(self, plik):
        return 3 if plik in self.konsolowe else 2

    def uruchom(self, adres, *argumenty):
        self.zdarzenia.append(("uruchom", adres, *argumenty))
        self.po_uruchomieniu(adres, argumenty)

    def uzywa_mikrofonu_i_kamery(self, exe):
        return exe in self.mikrofon

    def znany_folder(self, nazwa):
        return self.foldery.get(nazwa, Path.home() / nazwa)

    def wersja(self):
        return "Windows 10.0.26100"

    # --- UI Automation ---
    def element_okna(self, hwnd):
        return self.korzenie.get(hwnd)

    def dzieci(self, el, limit=400):
        return el.com["dzieci"][:limit]

    def rodzic(self, el):
        return el.com["rodzic"]

    def element_w_punkcie(self, x, y):
        def szukaj(e):
            for d in e.com["dzieci"]:
                if (z := szukaj(d)) is not None:
                    return z
            r = e.ramka
            return e if r and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3] else None

        h = self.okno_w_punkcie(x, y)
        return szukaj(self.korzenie[h]) if h else None

    def element_z_klawiatura(self):
        return self.klawiatura

    def odswiez(self, el):
        if el.com.get("zniknal"):
            raise BladSystemu("tego elementu już nie ma w oknie")
        return el

    def tekst_dokumentu(self, el, limit):
        assert not el.haslo, "treści hasła nie wolno czytać"
        return el.com.get("tekst", "")[:limit]

    def nacisnij(self, el):
        if el.com.get("bez_nacisku"):
            return False
        self.zdarzenia.append(("nacisnij", el.nazwa))
        if f := el.com.get("skutek"):
            f()
        return True

    def przewin_do(self, el):
        if not (nowa := el.com.get("po_przewinieciu")):
            return False
        el.ramka, el.poza_ekranem = nowa, False
        return True

    def ustaw_fokus(self, el):
        self.klawiatura = el

    def przyciski_domyslne(self, el, _limit=80):
        wynik = []

        def zbierz(e):
            if e.typ == PRZYCISK:
                wynik.append((e, e.com["domyslny"]))
            for d in e.com["dzieci"]:
                zbierz(d)

        zbierz(el)
        return wynik


class Zegar:
    """Zamiast modułu `time`: czekanie przesuwa czas, a test nie stoi."""

    def __init__(self) -> None:
        self.teraz = 1000.0

    def sleep(self, s: float) -> None:
        self.teraz += s

    def monotonic(self) -> float:
        return self.teraz

    time = monotonic
