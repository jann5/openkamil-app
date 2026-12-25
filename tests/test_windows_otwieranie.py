"""Programy i pliki otwierane człowiekowi na Windowsie: poza drzewem procesów Kamila. I czynność, na którą nikt już nie
czeka. Windows jest tu podstawiony; prawdziwy: tests/windows/test_otwieranie.py."""

from __future__ import annotations

import ctypes
import os
import runpy
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from openkamil import podglad_okna
from openkamil.ekran import windows as win
from openkamil.ekran import windows_skrypty
from openkamil.ekran import windows_system as ws

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="na Windowsie: tests/windows")

VT_UI4 = 19


class _Wariant:
    def __init__(self) -> None:
        self.vt, self._ = 0, SimpleNamespace(VT_UI4=None)


class Pulpit:
    """Tyle Eksploratora, ile potrzeba do `ShellExecute` z okna pulpitu."""

    def __init__(self) -> None:
        self.otwarte: list[tuple] = []
        self.dziala = True
        self.Document = SimpleNamespace(Application=SimpleNamespace(ShellExecute=self._otworz))

    def _otworz(self, *a) -> None:
        self.otwarte.append(a)

    def program(self, nazwa: str, dynamic: bool = False):
        assert (nazwa, dynamic) == ("Shell.Application", True)
        return SimpleNamespace(Windows=lambda: SimpleNamespace(Item=self._okno))

    def _okno(self, numer: _Wariant):
        assert (numer.vt, numer._.VT_UI4) == (VT_UI4, 8), "zwykła ósemka to ósme okno folderu, a nie pulpit"
        return self if self.dziala else None


@pytest.fixture
def pulpit(monkeypatch):
    p = Pulpit()
    automatyzacja, klient = ModuleType("comtypes.automation"), ModuleType("comtypes.client")
    automatyzacja.VARIANT, automatyzacja.VT_UI4, klient.CreateObject = _Wariant, VT_UI4, p.program
    for nazwa, m in (("comtypes", ModuleType("comtypes")), ("comtypes.automation", automatyzacja), ("comtypes.client", klient)):  # fmt: skip
        monkeypatch.setitem(sys.modules, nazwa, m)
    monkeypatch.setattr(ws, "_uia", lambda: None)
    monkeypatch.setattr(ws, "_o_typie", lambda _typ, _co, _czynnosc=None, **_k: r"C:\W\program.exe")
    monkeypatch.setattr(ws, "Path", lambda _p: SimpleNamespace(is_dir=lambda: False, is_file=lambda: True, suffix=".x"))

    def nie_wprost(*_a, **_k):
        pytest.fail("program człowieka byłby dzieckiem Kamila")

    monkeypatch.setattr(ws.subprocess, "Popen", nie_wprost)
    monkeypatch.setattr(ws.subprocess, "run", nie_wprost)
    monkeypatch.setattr(os, "startfile", nie_wprost, raising=False)
    return p


@pytest.fixture
def posrednik(monkeypatch, pulpit):
    """Wiersz poleceń pośrednika i kod, z jakim się skończy."""
    p = SimpleNamespace(wywolania=[], kod=0)

    def run(argv, **_k):
        p.wywolania.append(argv)
        return SimpleNamespace(returncode=p.kod)

    monkeypatch.setattr(ws.subprocess, "run", run)
    monkeypatch.setattr(ctypes, "FormatError", lambda nr: f"błąd {nr} ", raising=False)
    return p


def test_otwiera_pulpit_a_nie_kamil(pulpit):
    ws.uruchom(r"C:\D\Oferta 1.docx")
    ws.uruchom(r"C:\O\EXCEL.EXE", r"C:\D\Oferta 1.csv")
    ws.uruchom("shell:AppsFolder\\Notatnik!App")
    ws.uruchom("shell:AppsFolder\\Notatnik!App", r"C:\D\a.txt")
    ws.uruchom("https://example.com/a?b=c")
    assert pulpit.otwarte == [
        (r"C:\D\Oferta 1.docx", "", r"C:\D", "open", 1),
        (r"C:\O\EXCEL.EXE", r'"C:\D\Oferta 1.csv"', r"C:\O", "open", 1),
        ("shell:AppsFolder\\Notatnik!App", "", "", "open", 1),
        ("shell:AppsFolder\\Notatnik!App", r"C:\D\a.txt", "", "open", 1),
        ("https://example.com/a?b=c", "", "", "open", 1),
    ]


@pytest.mark.parametrize("zamrozony", [False, True])
def test_bez_pulpitu_otwiera_krotki_proces(pulpit, posrednik, monkeypatch, zamrozony):
    monkeypatch.setattr(sys, "frozen", zamrozony, raising=False)
    pulpit.dziala = False
    ws.uruchom(r"C:\O\EXCEL.EXE", r"C:\D\a b.csv")
    poczatek = ["otworz"] if zamrozony else ["-m", "openkamil.ekran.windows_system"]
    assert posrednik.wywolania == [[sys.executable, *poczatek, r"C:\O\EXCEL.EXE", r'"C:\D\a b.csv"', r"C:\O"]]


@pytest.mark.parametrize(
    ("nr", "zdanie"),
    [(1155, "podaj program w polu aplikacja"), (1223, "nikt się nie zgodził"), (5, "Windows odmówił otwarcia: błąd 5")],
)
def test_nieznany_rodzaj_pliku_ma_droge_dalej(pulpit, posrednik, monkeypatch, nr, zdanie):
    """Eksplorator nie oddaje błędu, więc taki plik otwiera pośrednik, a numer błędu wraca w jego kodzie wyjścia."""
    monkeypatch.setattr(ws, "_o_typie", lambda _typ, _co, _czynnosc=None, **_k: "")
    posrednik.kod = ws.BLAD_WINDOWSA | nr
    with pytest.raises(OSError) as e:
        ws.uruchom(r"C:\D\a.dziwny")
    assert not pulpit.otwarte and posrednik.wywolania
    e.value.winerror = nr  # poza Windowsem Python go nie ustawia
    monkeypatch.setattr(ws, "uruchom", lambda *_a: (_ for _ in ()).throw(e.value))
    with pytest.raises(win.BladEkranu, match=zdanie):
        win._uruchom(r"C:\D\a.dziwny")


@pytest.mark.parametrize("typ", [".x", ""])
def test_pliku_bez_programu_nie_otwiera_na_niby(pulpit, posrednik, monkeypatch, typ):
    """Windows pokazałby pytanie „Czym otworzyć?” i zgłosił sukces. Kamil nie pokazuje pytania, tylko oddaje błąd."""
    pytania = []

    def o_typie(rozszerzenie, _co, _czynnosc=None, flagi=0x400):
        pytania.append(rozszerzenie)
        return "" if flagi else r"C:\Windows\system32\OpenWith.exe"

    monkeypatch.setattr(ws, "_o_typie", o_typie)
    monkeypatch.setattr(ws, "Path", lambda _p: SimpleNamespace(is_dir=lambda: False, is_file=lambda: True, suffix=typ))
    with pytest.raises(OSError, match="żaden program") as e:
        ws.uruchom(r"C:\D\a" + typ)
    assert e.value.args[0] == 0 and not pulpit.otwarte and not posrednik.wywolania and "" not in pytania


def test_program_typu_pyta_o_to_co_zrobi_otwarcie(monkeypatch):
    """Otwieramy czynnością „open”, więc o nią trzeba pytać, nawet gdy domyślna jest „edytuj”."""
    monkeypatch.setattr(ws, "_o_typie", lambda _t, _co, czynnosc=None, **_k: "py.exe" if czynnosc else "notepad.exe")
    assert ws.program_typu(".py") == "py.exe"


def test_posrednik_ktory_nie_ruszyl_to_nie_sukces(pulpit, posrednik):
    pulpit.dziala, posrednik.kod = False, 1
    with pytest.raises(ws.BladSystemu, match="spróbuj jeszcze raz"):
        ws.uruchom(r"C:\D\a.docx")


@pytest.mark.parametrize(("dobrze", "kod"), [(1, 0), (0, ws.BLAD_WINDOWSA | 1155)])
def test_wejscie_spakowanej_aplikacji_otwiera_i_konczy(monkeypatch, dobrze, kod):
    otwarte = []

    def _f(_dll, nazwa, *_typy):
        def otworz(i):
            i = i._obj
            otwarte.append((i.lpFile, i.lpParameters, i.lpDirectory, i.lpVerb, bool(i.fMask & 0x100)))
            return dobrze

        return otworz if nazwa == "ShellExecuteExW" else lambda *_a: 0

    monkeypatch.setattr(ws, "_f", _f)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 1155, raising=False)
    monkeypatch.setattr(sys, "argv", ["kamil", "otworz", r"C:\D\a.docx", "", r"C:\D"])
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(Path(__file__).parents[1] / "desktop" / "kamil_wejscie.py"), run_name="__main__")
    assert e.value.code == kod
    assert otwarte == [(r"C:\D\a.docx", None, r"C:\D", None, True)]


def test_plik_z_okna_kamila_tez_otwiera_pulpit(pulpit, monkeypatch):
    monkeypatch.setattr(podglad_okna.sys, "platform", "win32")
    monkeypatch.setattr(ws, "_prawdziwe_piksele", lambda: None)
    assert podglad_okna.otworz(Path("/D/Oferta.docx"))
    assert pulpit.otwarte[0][0] == "/D/Oferta.docx"


# --- Start-Process w skryptach Kamila -----------------------------------------------------------------------------------
def test_start_process_oddaje_program_pulpitowi():
    """Samą funkcję sprawdza prawdziwy PowerShell (tests/windows); tu pilnujemy, że jest i czego nie rusza."""
    s = windows_skrypty.WSTEP
    funkcja = s[s.index("if ($OkWindows -and -not $OkCzytanie) {\n  function Start-Process") :]
    funkcja = funkcja[: funkcja.index("\n}\n")]
    assert funkcja.index("OkDlaCzlowieka $args") < funkcja.rindex(
        r"Microsoft.PowerShell.Management\Start-Process @args"
    )
    assert ".Windows().Item([uint32]8).Document.Application" in s
    znane = s[s.index("$gdzie = @{") :].split("}")[0]
    assert not any(x in znane for x in ("wait", "passthru", "verb", "windowstyle", "credential"))


# --- czynność, na którą nikt już nie czeka ------------------------------------------------------------------------------
@pytest.fixture
def wejscie(monkeypatch):
    """Zdarzenia, które dostałby Windows: (klawisz albo znak, czy wciśnięty) i ustawienia kursora."""
    z: list[tuple] = []

    def _f(_dll, nazwa, *_typy):
        def wyslij(ile, tab, _rozmiar):
            for i in tab[:ile]:
                if i.type == 1:
                    z.append((i.u.ki.wVk or chr(i.u.ki.wScan), not i.u.ki.dwFlags & 2))
                else:
                    z.append(("mysz", bool(i.u.mi.dwFlags & 0x0A)))
            return ile

        def inne(*a):
            if nazwa in ("SetCursorPos", "ShowWindowAsync", "SetForegroundWindow", "EmptyClipboard"):
                z.append((nazwa, *a))
            return 1

        return wyslij if nazwa == "SendInput" else inne

    monkeypatch.setattr(ws, "_f", _f)
    monkeypatch.setattr(ws, "_prawdziwe_piksele", lambda: None)
    monkeypatch.setattr(ws, "_watek", None)
    return z


def _po_czasie(czynnosc) -> list:
    """Program wisi, narzędzie odpowiada „nie odpowiedział”, a dopiero potem program się odwiesza."""
    odwieszony, koniec, wynik = threading.Event(), threading.Event(), []

    def f():
        odwieszony.wait(5)
        try:
            wynik.append(czynnosc())
        except Exception as e:  # noqa: BLE001
            wynik.append(e)
        finally:
            koniec.set()

    with pytest.raises(ws.BladSystemu, match="nie odpowiedział"):
        ws.na_watku(f, 0.05)
    odwieszony.set()
    assert koniec.wait(5)
    return wynik


@pytest.mark.parametrize(
    "czynnosc",
    [
        lambda: ws.znak("a"),
        lambda: ws.skrot([0xA2], ord("S")),
        lambda: ws.kliknij(5, 5),
        lambda: ws.pokaz(7),
        lambda: ws.rozwin(7),
        lambda: ws.schowek_na_chwile("x"),
        lambda: ws.ustaw_fokus(ws.El(50004, com=SimpleNamespace(SetFocus=lambda: pytest.fail("fokus")))),
        lambda: ws.uruchom(r"C:\D\a.docx"),
    ],
    ids=["znak", "skrot", "kliknij", "pokaz", "rozwin", "schowek", "fokus", "uruchom"],
)
def test_porzucona_czynnosc_niczego_nie_robi(wejscie, pulpit, czynnosc):
    (wynik,) = _po_czasie(czynnosc)
    assert isinstance(wynik, ws.BladSystemu) and "minął czas" in str(wynik)
    assert not wejscie and not pulpit.otwarte


def test_wcisniety_klawisz_porzucona_czynnosc_jeszcze_puszcza(wejscie, monkeypatch):
    """Czas mija w środku Ctrl+S: S już nie pada, ale Ctrl nie może zostać wciśnięty pod palcami człowieka."""
    spij = time.sleep
    monkeypatch.setattr(ws.time, "sleep", lambda s: spij(0.3 if wejscie == [(0xA2, True)] else s))
    with pytest.raises(ws.BladSystemu, match="nie odpowiedział"):
        ws.na_watku(lambda: ws.skrot([0xA2], ord("S")), 0.1)
    spij(0.6)
    assert wejscie == [(0xA2, True), (0xA2, False)]


def test_czynnosc_z_kolejki_porzuconego_watku_nie_rusza(wejscie):
    odwieszony, bledy = threading.Event(), []

    def czekaj(f, czas):
        try:
            ws.na_watku(f, czas)
        except ws.BladSystemu as e:
            bledy.append(e)

    watki = [
        threading.Thread(target=czekaj, args=(lambda: odwieszony.wait(5), 0.3)),
        threading.Thread(target=czekaj, args=(lambda: ws.znak("b"), 0.1)),
    ]
    for t in watki:
        t.start()
        time.sleep(0.05)
    for t in watki:
        t.join()
    odwieszony.set()
    time.sleep(0.2)
    assert len(bledy) == 2 and not wejscie
    ws.na_watku(lambda: ws.znak("c"), 5)  # następna czynność ma nowy wątek i działa
    assert wejscie == [("c", True), ("c", False)]


def test_lista_typow_pyta_windowsa_a_nie_zgaduje(monkeypatch):
    """„Nieznany rodzaj” to pusta odpowiedź, a nie program z okienkiem „Czym otworzyć?”."""
    pytania = []

    def _f(_dll, nazwa, *_typy):
        def pytaj(flagi, co, typ, czynnosc, b, _ile):
            pytania.append((flagi, co, typ, czynnosc))
            b.value = r"C:\W\notepad.exe"
            return 0 if typ == ".txt" else -2147023741

        return pytaj if nazwa == "AssocQueryStringW" else lambda typ: typ == ".js"

    monkeypatch.setattr(ws, "_f", _f)
    assert ws.program_typu(".txt") == r"C:\W\notepad.exe" and ws.program_typu(".dziwny") == ""
    assert ws.grozny_typ(".js") and not ws.grozny_typ(".txt")
    assert all(flagi == 0x400 for flagi, *_ in pytania)
