"""W oknach samego OpenKamil klika i pisze tylko człowiek: tam zatwierdza kroki Kamila i daje dostępy."""

import ast
import sys
from pathlib import Path

import pytest

from openkamil.ekran import wlasne
from openkamil.pamiec import BladPamieci

EKRAN = Path(wlasne.__file__).parent
RUCHY = {"CGEventPost", "CGEventPostToPid", "AXUIElementPerformAction", "AXUIElementSetAttributeValue"}
STRAZ = {"nie_wlasne", "_w_punkt", "_z_klawiatury"}
# Układanie okien i puszczanie klawiszy niczego nie naciska; pozostałe wołają tylko funkcje już sprawdzone.
BEZ_STRAZY = {
    "_mysz": "sam ruch; sprawdza kliknij, kliknij_prawym i przeciagnij",
    "_modyfikator": "sam Cmd albo Shift; sprawdza klawisz",
    "_do_programu": "sprawdza klawisz_do",
    "_ustaw": "ramka okna",
    "stan_okna": "zwinięcie i wyjście na wierzch",
    "podnies": "wyjście na wierzch",
    "na_przod": "wyjście na wierzch",
    "zaznacz_wszystko": "samo zaznaczenie",
}


def _wolane(f):
    for n in ast.walk(f):
        if isinstance(n, ast.Call):
            yield n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")


@pytest.mark.parametrize("plik", ["mac.py", "mac_okna.py"])
def test_kazdy_ruch_pyta_czyje_to_okno(plik):
    funkcje = [n for n in ast.parse((EKRAN / plik).read_text("utf-8")).body if isinstance(n, ast.FunctionDef)]
    bez = {f.name for f in funkcje if RUCHY & set(_wolane(f)) and not STRAZ & set(_wolane(f))}
    assert bez <= set(BEZ_STRAZY), f"te funkcje ruszają ekran bez sprawdzenia, czyje to okno: {bez - set(BEZ_STRAZY)}"
    surowe = {f.name for f in funkcje if {"_mysz", "_do_programu"} & set(_wolane(f)) and not STRAZ & set(_wolane(f))}
    assert not surowe


def test_okna_aplikacji_ktora_uruchomila_kamila(monkeypatch):
    monkeypatch.setattr(wlasne.os, "getppid", lambda: 77)
    monkeypatch.delenv("OPENKAMIL_PILNUJ_RODZICA", raising=False)
    assert not wlasne.moje(77)  # uruchomiony z wiersza poleceń: rodzic to zwykły Terminal człowieka
    monkeypatch.setenv("OPENKAMIL_PILNUJ_RODZICA", "1")
    assert wlasne.moje(77) and not wlasne.moje(78) and not wlasne.moje(None)
    assert wlasne.moje(78, "com.openkamil.komputer") and not wlasne.moje(78, "com.apple.finder")


def test_druga_kopia_na_windowsie_po_nazwie_pliku():
    for exe in (r"C:\Users\x\AppData\Local\Programs\OpenKamil\OpenKamil.exe", r"D:\OpenKamil Proba.exe"):
        assert wlasne.nasz_program(exe)
    for exe in ("", r"C:\OpenKamil\excel.exe", r"C:\Windows\openkamilek.exe"):
        assert not wlasne.nasz_program(exe)


@pytest.mark.skipif(sys.platform == "win32", reason="na Windowsie: tests/windows")
@pytest.mark.parametrize("skad", ["proces aplikacji", "nazwa pliku"])
def test_na_windowsie_nic_nie_wychodzi(monkeypatch, skad):
    """To samo na podstawionym Windowsie: ani mysz, ani klawiatura, ani naciśnięcie wprost."""
    from openkamil.ekran import windows as win
    from tests import windows_na_niby as n

    w = n.Windows()
    monkeypatch.setattr(win, "ws", w)
    monkeypatch.setattr(win, "time", n.Zegar())
    exe = r"C:\Programy\OpenKamil.exe" if skad == "nazwa pliku" else r"C:\Programy\electron.exe"
    zatwierdz = w.el(n.PRZYCISK, "Zatwierdź", ramka=(100, 100, 80, 30))
    okno = w.okno_z("OpenKamil", exe, "OpenKamil", zatwierdz)
    if skad == "proces aplikacji":
        monkeypatch.setattr(wlasne, "aplikacja", lambda: okno.pid)
    wyszlo = []
    for nazwa in ("kliknij", "nacisnij", "skrot", "znak", "schowek_na_chwile"):
        monkeypatch.setattr(w, nazwa, lambda *_: wyszlo.append(1))
    [wezel] = [x for x in win.drzewo()[1] if x.nazwa == "Zatwierdź"]  # czytać wolno
    for ruch in (
        lambda: win.kliknij(120, 110),
        lambda: win.kliknij_wezel(wezel),
        lambda: win.klawisz("enter"),
        lambda: win.wpisz("tak"),
        lambda: win.wklej("tak"),
    ):
        with pytest.raises(BladPamieci, match="OpenKamil"):
            ruch()
    assert not wyszlo


def test_odmowa_mowi_co_dalej():
    with pytest.raises(BladPamieci, match="tylko człowiek.*swoim narzędziem"):
        wlasne.odmow()


@pytest.mark.skipif(sys.platform != "darwin", reason="prawdziwe wywołania systemu są tylko na Macu")
def test_na_macu_nic_nie_wychodzi(monkeypatch):
    """Każde okno udaje tu okno OpenKamil, więc żaden ruch nie może dojść do systemu."""
    pytest.importorskip("Quartz")
    from openkamil.ekran import mac, mac_okna
    from openkamil.ekran.dane_okien import Pozycja

    wyszlo = []
    for modul, nazwa in ((mac.Quartz, "CGEventPost"), (mac.Quartz, "CGEventPostToPid")):
        monkeypatch.setattr(modul, nazwa, lambda *_: wyszlo.append(1))
    for nazwa in ("AXUIElementPerformAction", "AXUIElementSetAttributeValue"):
        monkeypatch.setattr(mac.AS, nazwa, lambda *_: wyszlo.append(1) or 0)
    monkeypatch.setattr(wlasne, "moje", lambda pid, pakiet="": pid is not None)
    el = mac.AS.AXUIElementCreateApplication(1)
    # Zablokowany albo wygaszony ekran nie ma żadnych okien, więc to, co pod myszą i z przodu, podaje test.
    monkeypatch.setattr(mac.AS, "AXUIElementCopyElementAtPosition", lambda *_: (0, el))
    monkeypatch.setattr(mac, "aplikacja_z_przodu", lambda: (1, "OpenKamil"))
    wezel = mac.Wezel(1, "Button", "Zatwierdź", "", None, el)
    ruchy = [
        lambda: mac.kliknij(300, 300),
        lambda: mac.kliknij_wezel(wezel),
        lambda: mac.klawisz("enter"),
        lambda: mac.wpisz("tak"),
        lambda: mac_okna.kliknij_prawym(300, 300),
        lambda: mac_okna.przeciagnij((300, 300), (400, 400)),
        lambda: mac_okna.nacisnij(el),
        lambda: mac_okna.fokus_na(el),
        lambda: mac_okna.wpisz_w(el, "tak"),
        lambda: mac_okna.zastap_w(el, "tak"),
        lambda: mac_okna.klawisz_do(1, "enter"),
        lambda: mac_okna.wybierz_z_menu(1, Pozycja(("Plik", "Zamknij"), el=el)),
    ]
    for ruch in ruchy:
        with pytest.raises(BladPamieci, match="OpenKamil"):
            ruch()
    assert not wyszlo
