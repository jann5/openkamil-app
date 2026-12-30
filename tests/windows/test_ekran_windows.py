"""Ekran na prawdziwym Windowsie: Notatnik, okna „Zapisz jako” i „Otwórz”, okno Win32 z hasłem, zrzut, schowek.

Działa na każdym języku Windowsa i bez Office'a. Przy błędzie wypisuje wersję, ekrany, okna i drzewo okna z przodu.
"""

from __future__ import annotations

import contextlib
import ctypes
import faulthandler
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="prawdziwy Windows")

TEKST = "Zażółć gęślą jaźń"

if sys.platform == "win32":
    from openkamil.ekran import windows as win
    from openkamil.ekran import windows_system as ws


@contextlib.contextmanager
def raport():
    try:
        yield
    except BaseException as e:
        try:
            stan = win.diagnostyka()
        except BaseException as d:  # noqa: BLE001
            stan = f"diagnostyka też nie wyszła: {type(d).__name__}: {d}"
        raise AssertionError(f"{type(e).__name__}: {e}\n\n--- stan ekranu ---\n{stan}") from e


def _zabij(pid: int | None) -> None:
    if pid:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=20)  # noqa: S603, S607
        time.sleep(0.5)


def _czekaj(warunek, sekundy: float = 10):
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        if w := warunek():
            return w
        time.sleep(0.3)
    raise AssertionError("nie doczekałem się: " + (warunek.__doc__ or warunek.__name__))


def _wezel(rola: str, nazwa: str = "", pid: int | None = None):
    _, wezly = win.drzewo(pid)
    return next((w for w in wezly if w.rola == rola and (not nazwa or w.nazwa == nazwa)), None)


@pytest.fixture
def notatnik():
    if win.pid_aplikacji("Notatnik"):
        pytest.skip("Notatnik jest już otwarty przez kogoś innego")
    with raport():
        assert win.otworz_program("Notatnik"), "okno Notatnika się nie pokazało"
        pid = win.pid_aplikacji("Notatnik")
        assert pid
    yield pid
    _zabij(pid)


def test_numery_ui_automation():
    """Numery, których używa odczyt, zgadzają się z biblioteką systemu."""

    def spis():
        u = ws._uia()[0]
        return {n: getattr(u, n) for n in dir(u) if n.startswith("UIA_") and n.endswith("ControlTypeId")}

    with raport():
        numery = ws.na_watku(spis)
        assert numery["UIA_ButtonControlTypeId"] == 50000
        assert numery["UIA_EditControlTypeId"] == 50004
        assert numery["UIA_DocumentControlTypeId"] == 50030
        assert set(numery.values()) - {50039, 50040} <= set(win._ROLE), numery


def test_ekrany_i_zrzut(tmp_path):
    from PIL import Image

    with raport():
        assert ws.na_watku(ws.pulpit_dostepny)
        x, y, szer, wys = win.ekran_zrzutu()
        assert szer >= 640 and wys >= 480, (x, y, szer, wys)
        plik = win.zrzut(tmp_path / "ekran.png", 800)
        with Image.open(plik) as o:
            assert o.format == "PNG" and o.width <= 800
        assert (win.bezczynnosc_s() or 0) >= 0


def _o_pliku(plik) -> str:
    if not plik.exists():
        return "nie ma pliku"
    return f"stan {ws.stan_pliku(plik)}, treść {plik.read_bytes()[:200]!r}"


def _zmienione(od: float, rdzen: str) -> str:
    """Pliki o tej nazwie i wszystkie *.txt zmienione od `od`: folder domowy z podfolderami i miejsca domyślne okna."""
    koniec, uwaga, pliki = time.monotonic() + 25, "przejrzane całe", {}
    plytko = [Path.cwd(), Path(win.exe_programu("Notatnik") or "C:/Windows/notepad.exe").parent, Path("C:/")]
    plytko += win.foldery_czlowieka()
    for start in (*plytko, Path.home()):
        for folder, podfoldery, nazwy in os.walk(start):
            if start in plytko:
                podfoldery.clear()
            for n in nazwy:
                if rdzen.casefold() in n.casefold() or n.casefold().endswith(".txt"):
                    with contextlib.suppress(OSError):
                        p = Path(folder, n)
                        if (s := p.stat()).st_mtime >= od - 2:
                            pliki[p] = s.st_size
            if time.monotonic() > koniec:
                uwaga = f"przerwane na {folder}"
                break
    miejsca = ", ".join(map(str, (*plytko, Path.home())))
    opis = "\n  ".join(f"{p} ({r} B)" for p, r in pliki.items()) or "nic"
    return f"{uwaga} ({miejsca}):\n  {opis}"


def _ukryte_rozszerzenia() -> object:
    import winreg

    galaz = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, galaz) as k:
            return winreg.QueryValueEx(k, "HideFileExt")[0]
    except OSError:
        return "brak wpisu, czyli ukryte"


def _przebieg_zapisu(plik: Path, przed: str, od: float) -> str:
    """Wszystko, co potrzebne, żeby powiedzieć, gdzie poszedł zapis: każdy krok, tytuł okna i pliki na dysku."""
    o = ws.na_watku(lambda: win._okno_programu("Notatnik"))
    return "\n".join(
        [
            f"cel: {plik}",
            f"przed: {przed}",
            f"po: {_o_pliku(plik)}",
            f"tytuł programu: {o.tytul if o else None!r}",
            f"HideFileExt: {_ukryte_rozszerzenia()}",
            "kroki:\n  " + "\n  ".join(win._slad),
            f"zmienione pliki, {_zmienione(od, plik.stem)}",
        ]
    )


def test_okna_ktorego_nikt_nie_widzi_nie_ma_na_spisie():
    """Strony Kamila w tle siedzą w otwartym, przezroczystym oknie, przez które przechodzi mysz: to nie jest okno do pracy."""
    wt = ws.wt
    utworz = ws._f(
        "user32",
        "CreateWindowExW",
        wt.HWND,
        *(wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, *[ctypes.c_int] * 4, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID),
    )
    krycie = ws._f("user32", "SetLayeredWindowAttributes", wt.BOOL, wt.HWND, wt.DWORD, wt.BYTE, wt.DWORD)
    h = utworz(0x80020, "Static", "Próba w tle", 0x90000000, 50, 50, 300, 200, None, None, None, None)
    assert h, ctypes.get_last_error()
    try:
        assert krycie(h, 0, 255, 2)
        assert "Próba w tle" in {o.tytul for o in ws.okna()}
        assert krycie(h, 0, 0, 2)
        assert "Próba w tle" not in {o.tytul for o in ws.okna()}
    finally:
        ws._f("user32", "DestroyWindow", wt.BOOL, wt.HWND)(h)


def test_stan_i_odcisk_pliku_widza_zapis_od_razu(tmp_path):
    plik = tmp_path / "żółty.txt"
    assert ws.stan_pliku(plik) is None and ws.odcisk_pliku(plik) is None
    plik.write_bytes(b"a")
    stan, odcisk = ws.stan_pliku(plik), ws.odcisk_pliku(plik)
    assert stan and stan[1] == 1 and odcisk
    with plik.open("ab") as f:  # program jeszcze trzyma otwarty plik
        f.write(b"b")
        f.flush()
        assert ws.stan_pliku(plik)[1] == 2, _o_pliku(plik)
        assert ws.odcisk_pliku(plik) != odcisk
    dlugi = tmp_path.joinpath(*["f" * 60] * 5)
    os.makedirs("\\\\?\\" + str(dlugi))
    with open("\\\\?\\" + str(dlugi / "a.txt"), "wb") as f:
        f.write(b"abc")
    assert ws.stan_pliku(dlugi / "a.txt")[1] == 3 and ws.odcisk_pliku(dlugi / "a.txt")


def test_notatnik_od_otwarcia_do_pliku_na_dysku(notatnik, tmp_path):
    plik = tmp_path / "Zamówienie żółte.txt"
    with raport():
        assert win.aplikacja_z_przodu()[0] == notatnik
        win.wpisz(TEKST)
        naglowek, wezly = win.drzewo(notatnik)
        assert any(TEKST in w.wartosc for w in wezly), naglowek
        f = win.fokus()
        assert f["rola"] in ("TextArea", "TextField") and not f["haslo"], f
        assert win.zapisz_jako("Notatnik", plik) == plik
        assert plik.read_text("utf-8-sig") == TEKST

        # istniejący plik zastępujemy tylko wtedy, gdy zgoda o tym mówiła
        win.wpisz("!")
        with pytest.raises(win.BladEkranu, match="już istnieje"):
            win.zapisz_jako("Notatnik", plik)
        przed = _o_pliku(plik)
        od = time.time()
        try:
            win.zapisz_jako("Notatnik", plik, nadpisz=True)
        except win.BladEkranu as e:
            raise AssertionError(f"{e}\n{_przebieg_zapisu(plik, przed, od)}") from e
        assert "!" in plik.read_text("utf-8-sig"), _przebieg_zapisu(plik, przed, od)

        # zwykły zapis otwartego pliku
        win.wpisz("?")
        win.zapisz("Notatnik")
        _czekaj(lambda: "?" in plik.read_text("utf-8-sig"))


def test_nowy_plik_bez_nazwy_pyta_o_miejsce(notatnik):
    with raport():
        win.wpisz("abc")
        with pytest.raises(win.BrakNazwy):
            win.zapisz("Notatnik")
        time.sleep(0.5)
        assert win.fokus()["rola"] in ("TextArea", "TextField")  # okno zapisu się zamknęło


def test_okno_otworz_i_przycisk_domyslny(notatnik, tmp_path):
    plik = tmp_path / "Raport żółty.txt"
    plik.write_text(TEKST, "utf-8")
    with raport():
        with pytest.raises(win.BrakOknaPliku):
            win.wybierz_plik(plik)
        win.klawisz("ctrl+o")
        _czekaj(lambda: ws.na_watku(win._okno_pliku))
        assert win.fokus().get("domyslny"), "okno „Otwórz” ma przycisk domyślny"
        win.wybierz_plik(plik)
        _czekaj(lambda: any(TEKST in w.wartosc for w in win.drzewo(notatnik)[1]))


def test_wklejenie_oddaje_dawny_schowek(notatnik):
    with raport():
        ws.na_watku(lambda: ws.schowek_na_chwile("dawna treść"))
        win.wklej(f"{TEKST}\ndruga linia")
        assert any(TEKST in w.wartosc for w in win.drzewo(notatnik)[1])
        dawne = dict(ws.na_watku(ws.schowek_zapamietaj))
        assert dawne[ws.CF_UNICODETEXT].decode("utf-16-le").rstrip("\0") == "dawna treść"


OKNO_FORMS = r"""
Add-Type -AssemblyName System.Windows.Forms
$f = New-Object Windows.Forms.Form; $f.Text = 'Faktury Testowe'; $f.Width = 420; $f.Height = 260
$n = New-Object Windows.Forms.TextBox; $n.AccessibleName = 'Nabywca'; $n.Top = 10; $n.Left = 10; $n.Width = 200
$h = New-Object Windows.Forms.TextBox; $h.AccessibleName = 'Haslo'; $h.UseSystemPasswordChar = $true
$h.Text = 'tajne-123'; $h.Top = 50; $h.Left = 10; $h.Width = 200
$c = New-Object Windows.Forms.CheckBox; $c.Text = 'Zaplacona'; $c.Top = 90; $c.Left = 10
$b = New-Object Windows.Forms.Button; $b.Text = 'Oblicz'; $b.Top = 130; $b.Left = 10
$b.Add_Click({ $f.Text = 'Faktury Testowe - gotowe' })
$z = New-Object Windows.Forms.Button; $z.Text = 'Wystaw'; $z.Top = 130; $z.Left = 150
$f.Controls.AddRange(@($n, $h, $c, $b, $z)); $f.AcceptButton = $z
#WYGLAD
[void]$f.ShowDialog()
"""


@pytest.fixture
def bez_zrzutu_wyjatkow(capfd):
    """Okno WinForms zajęte obsługą zdarzenia zgłasza wyjątek 0x8001010d, który COM sam obsługuje, a odczyt się udaje.

    faulthandler (włącza go pytest, Kamil nie) wypisuje go mimo to jako „Windows fatal exception”. Poza tymi testami
    zostaje włączony.
    """
    if not faulthandler.is_enabled():
        yield
        return
    with capfd.disabled():
        prawdziwe_stderr = os.dup(2)
    faulthandler.disable()
    yield
    faulthandler.enable(prawdziwe_stderr)


@contextlib.contextmanager
def _formularz(tmp_path, wyglad: str = ""):
    skrypt = tmp_path / "okno.ps1"
    skrypt.write_text(OKNO_FORMS.replace("#WYGLAD", wyglad), "utf-8-sig")
    proces = subprocess.Popen(  # noqa: S603
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(skrypt)]  # noqa: S607
    )

    def okno():
        """okno „Faktury Testowe”"""
        return next((o for o in ws.na_watku(ws.okna) if o.tytul == "Faktury Testowe"), None)

    try:
        hwnd = _czekaj(okno, 30).hwnd
        ws.na_watku(lambda: ws.pokaz(hwnd))
        yield okno
    finally:
        _zabij(proces.pid)


def test_zwykle_okno_programu_do_faktur(tmp_path, bez_zrzutu_wyjatkow):
    with _formularz(tmp_path) as okno, raport():
        pid = okno().pid
        tekst, wezly = win.drzewo(pid)
        assert "tajne-123" not in tekst
        haslo = next(w for w in wezly if w.haslo)
        assert "pole hasła" in haslo.linia()

        win.kliknij_wezel(next(w for w in wezly if w.nazwa == "Nabywca"))
        win.wpisz(TEKST)
        f = win.fokus()  # przyciski rysowane przez program nie mówią, który jest domyślny; ma o tym mówić odczyt
        assert f["domyslny"] == "Wystaw" or {"Oblicz", "Wystaw"} <= set(f["nieznany"]), f
        assert f["nazwa"] == "Nabywca" and [win.fokus() for _ in range(5)] == [f] * 5
        assert any(w.wartosc == TEKST for w in win.drzewo(pid)[1])

        win.kliknij_wezel(next(w for w in win.drzewo(pid)[1] if w.haslo))
        assert win.fokus()["haslo"]

        pole = next(w for w in win.drzewo(pid)[1] if w.rola == "CheckBox")
        assert pole.wartosc == "0", pole
        win.kliknij_wezel(pole)
        assert _wezel("CheckBox", pid=pid).wartosc == "1"

        guzik = _wezel("Button", "Oblicz", pid)
        x, y = int(guzik.ramka[0] + guzik.ramka[2] / 2), int(guzik.ramka[1] + guzik.ramka[3] / 2)
        pod = win.element_w_punkcie(x, y)
        assert (pod["rola"], pod["nazwa"]) == ("Button", "Oblicz"), pod
        win.kliknij_wezel(guzik)
        _czekaj(lambda: "gotowe" in win.drzewo(pid)[0].splitlines()[0])


def test_przycisk_domyslny_zwyklego_okna(tmp_path, bez_zrzutu_wyjatkow):
    """Przyciski rysowane przez Windows (jak w programach Win32 i Delphi) mówią, który naciśnie Enter."""
    with _formularz(tmp_path, "$b.FlatStyle = 'System'; $z.FlatStyle = 'System'") as okno, raport():
        win.kliknij_wezel(next(w for w in win.drzewo(okno().pid)[1] if w.nazwa == "Nabywca"))
        f = win.fokus()
        assert f["domyslny"] == "Wystaw", f


def test_spis_programow_i_nieznany_program():
    with raport():
        programy = win.programy()
        assert len(programy) > 5, programy
        assert (win.exe_programu("Notatnik") or "").casefold().endswith("notepad.exe")
        with pytest.raises(subprocess.CalledProcessError):
            win.otworz_program("Program Którego Nie Ma 9000")
