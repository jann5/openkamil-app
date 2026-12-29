"""Programy otwarte człowiekowi na prawdziwym Windowsie: przeżywają zabicie całego drzewa procesów Kamila.

Kamila udaje osobny Python, który otwiera Notatnik tak samo jak narzędzia. Test zabija go razem z dziećmi (`taskkill /T`),
tak jak robi to aplikacja przy zamykaniu. Przy błędzie wypisuje drzewo procesów, okna i wersję Windowsa.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import subprocess
import sys
import time
import warnings
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="prawdziwy Windows")

if sys.platform == "win32":
    from openkamil import procesy
    from openkamil.ekran import windows as win
    from openkamil.ekran import windows_apki as wa
    from openkamil.ekran import windows_system as ws
    from openkamil.ekran import zasady_windows as zw

SRC = str(Path(__file__).parents[2] / "src")
KAMIL = """
import sys, time
from openkamil.ekran import windows_apki as wa, windows_system as ws
co, plik = sys.argv[1:]
notatnik = ws.program_typu(".txt")
if co == "bez-pulpitu":
    def nie(*_): raise OSError("pulpit nie działa")
    ws._przez_pulpit = nie
if co == "tylko-pulpit":
    def nie(*_): raise OSError("pulpit nie otworzył, a miał")
    ws._przez_posrednika = nie
if co == "skrypt":
    print("start", flush=True)
    print(wa.uruchom(f"Start-Process notepad -ArgumentList '\\"{plik}\\"'; 'dalej'; Start-Sleep 60", sekundy=70), flush=True)
elif co == "skrypt-plik":
    print("start", flush=True)
    print(wa.uruchom(f"Start-Process '{plik}'; 'dalej'; Start-Sleep 60", sekundy=70), flush=True)
else:
    ws.na_watku(lambda: ws.uruchom(plik))
print("otwarte", flush=True)
time.sleep(90)
"""


def _procesy() -> str:
    r = subprocess.run(  # noqa: S603
        ["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, CommandLine | Format-Table -AutoSize | Out-String -Width 220"],  # noqa: S607
        capture_output=True, timeout=60, check=False,
    )  # fmt: skip
    wiersze = r.stdout.decode("oem", errors="replace").splitlines()
    return "\n".join(
        w
        for w in wiersze
        if any(x in w.casefold() for x in ("notepad", "python", "powershell", "explorer", "openwith"))
    )


def _okno(nazwa: str):
    return next((o for o in ws.na_watku(ws.okna) if nazwa in o.tytul), None)


def _czekaj_na(nazwa: str, sekundy: float = 30):
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        if o := _okno(nazwa):
            return o
        time.sleep(0.3)
    return None


@pytest.mark.parametrize("co", ["zwykle", "tylko-pulpit", "bez-pulpitu", "skrypt", "skrypt-plik"])
def test_notatnik_przezywa_zabicie_drzewa_kamila(tmp_path, co):
    if co == "tylko-pulpit" and "explorer.exe" not in _procesy().casefold():
        pytest.skip("na tym komputerze nie działa Eksplorator, więc nie ma pulpitu")
    plik = tmp_path / f"notatka {co} {os.getpid()}.txt"
    plik.write_text("niezapisana praca", encoding="utf-8")
    wyjscie = tmp_path / "kamil.log"
    kamil, okno, stan = None, None, "nic nie ruszyło"
    try:
        with wyjscie.open("wb") as f:
            kamil = subprocess.Popen(  # noqa: S603
                [sys.executable, "-c", KAMIL, co, str(plik)], stdout=f, stderr=f, stdin=subprocess.DEVNULL,
                creationflags=0x08000000, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": SRC},
            )  # fmt: skip
        okno = _czekaj_na(plik.stem)
        stan = _procesy()
        assert okno, "Notatnik się nie otworzył"
        rodzice = procesy._windows().rodzice()
        rod, przodkowie = okno.pid, []
        while (rod := rodzice.get(rod, 0)) and rod not in przodkowie:
            przodkowie.append(rod)
        assert kamil.poll() is None, "udawany Kamil skończył się sam, więc test niczego nie sprawdza"
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(kamil.pid)], capture_output=True, timeout=30, check=False)  # noqa: S603, S607
        kamil.wait(15)
        time.sleep(1.5)
        zyje = _okno(plik.stem)
        assert zyje and zyje.pid == okno.pid, "Notatnik człowieka zniknął razem z Kamilem"
        assert kamil.pid not in przodkowie, przodkowie
    except (AssertionError, OSError, RuntimeError, subprocess.SubprocessError) as e:
        log = wyjscie.read_text("utf-8", "replace") if wyjscie.exists() else ""
        okna = ""
        with contextlib.suppress(Exception):
            okna = win.diagnostyka()
        raise AssertionError(
            f"{e}\n\nKamil {kamil and kamil.pid}, okno {okno}\n--- Kamil pisał ---\n{log}\n--- procesy przed zabiciem ---\n"
            f"{stan}\n--- teraz ---\n{_procesy()}\n--- okna ---\n{okna}\n{platform.platform()}, .txt: {ws.program_typu('.txt')}"
        ) from e
    finally:
        for pid in (kamil and kamil.pid, okno and okno.pid):
            if pid:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=30, check=False)  # noqa: S603, S607


def test_program_z_argumentem_bez_pulpitu_tez_sie_otwiera(tmp_path, monkeypatch):
    """Nieudany pulpit nie może znaczyć „nie da się”: druga droga otwiera ten sam plik, a jej błąd ma numer Windowsa."""
    monkeypatch.setattr(ws, "_przez_pulpit", lambda *_a: (_ for _ in ()).throw(OSError("nie ma pulpitu")))
    notatnik = os.path.join(os.environ["SYSTEMROOT"], "System32", "notepad.exe")
    plik = tmp_path / f"żółty plik {os.getpid()}.txt"
    plik.write_text("x", encoding="utf-8")
    okno = None
    try:
        ws.na_watku(lambda: ws.uruchom(notatnik, str(plik)))
        okno = _czekaj_na(plik.stem)
        assert okno, _procesy()
    finally:
        if okno:
            subprocess.run(["taskkill", "/F", "/PID", str(okno.pid)], capture_output=True, timeout=30, check=False)  # noqa: S603, S607


@pytest.fixture
def pytania_czym():
    """Numery okienek „Czym otworzyć?”, które doszły w teście. Na koniec je zamyka."""
    s = procesy._windows()

    def teraz() -> set[int]:
        return {p for p in s.rodzice() if (s.plik(p) or "").casefold().endswith("openwith.exe")}

    przed = teraz()
    yield lambda: teraz() - przed
    for pid in teraz() - przed:
        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=30, check=False)  # noqa: S603, S607


def _wiedza(typ: str) -> dict:
    return {
        "open": ws._o_typie(typ, 2, "open"),
        "domyślnie": ws._o_typie(typ, 2),
        "rodzaj": ws._o_typie(typ, 20),
        "z pytaniem": ws._o_typie(typ, 2, flagi=0),
    }


@pytest.mark.parametrize("nazwa", ["plik.niemategotypu", "plik bez typu"])
def test_nieznany_rodzaj_to_blad_a_nie_okienko(tmp_path, pytania_czym, nazwa):
    plik = tmp_path / nazwa
    plik.write_text("x", encoding="utf-8")
    wiedza = _wiedza(plik.suffix or ".")
    with pytest.raises(win.BladEkranu, match="w polu aplikacja") as e:
        win.otworz_plik(plik)
    time.sleep(2)
    assert isinstance(e.value.__cause__, OSError) and e.value.__cause__.winerror == 1155, (str(e.value), wiedza)
    assert not pytania_czym(), wiedza


def test_pytanie_windowsa_nie_uchodzi_za_otwarty_plik(tmp_path, pytania_czym):
    """Rodzaj zapisany w systemie, ale bez programu: Windows pyta człowieka, a zgłasza sukces."""
    import winreg

    klasy, typ, rodzaj = r"Software\Classes", ".okproba", "OkProba.Plik"
    winreg.SetValue(winreg.HKEY_CURRENT_USER, rf"{klasy}\{typ}", winreg.REG_SZ, rodzaj)
    winreg.SetValue(winreg.HKEY_CURRENT_USER, rf"{klasy}\{rodzaj}", winreg.REG_SZ, "Próba")
    try:
        plik = tmp_path / f"a{typ}"
        plik.write_text("x", encoding="utf-8")
        blad = None
        try:
            win.otworz_plik(plik)
        except win.BladEkranu as e:
            blad = str(e)
        stan = f"{_wiedza(typ)}\npytania: {pytania_czym()}\n{win.diagnostyka()}\n{_procesy()}\n{platform.platform()}"
        assert blad and "w polu aplikacja" in blad, f"{blad}\n{stan}"
    finally:
        for k in (typ, rodzaj):
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, rf"{klasy}\{k}")


SKRYPTY = {
    ".py": "open({slad!r}, 'w')\nimport time; time.sleep(5)",
    ".ps1": "Set-Content -LiteralPath '{slad}' x",
    ".vbs": 'CreateObject("Scripting.FileSystemObject").CreateTextFile "{slad}"',
    ".bat": '@echo x> "{slad}"',
}


@pytest.mark.parametrize("typ", SKRYPTY)
def test_skrypt_bez_karty_otwiera_sie_tylko_do_czytania(tmp_path, typ):
    """Gdy Windows otwiera skrypty edytorem, Kamil pokazuje je bez karty. Skrypt nie może wtedy ruszyć."""
    slad, plik = tmp_path / "ruszyl.txt", tmp_path / f"skrypt {os.getpid()}{typ}"
    plik.write_text(SKRYPTY[typ].format(slad=str(slad)), encoding="utf-8")
    if win.wykona_plik(plik):
        pytest.skip(f"{typ} idzie przez kartę: {ws.program_typu(typ)}")
    win.otworz_plik(plik)
    okno = _czekaj_na(plik.stem, 10)
    try:
        time.sleep(2)
        assert not slad.exists(), (typ, _wiedza(typ))
        assert okno, (typ, _wiedza(typ), _procesy())
    finally:
        if okno:
            subprocess.run(["taskkill", "/F", "/PID", str(okno.pid)], capture_output=True, timeout=30, check=False)  # noqa: S603, S607


def test_blad_start_process_wskazuje_linie_skryptu():
    """Kamil otwiera programy własną wersją Start-Process; błąd ma dalej wskazywać miejsce w jego skrypcie."""
    w = wa.uruchom("'przed'\n\nStart-Process nie-ma-takiego-programu\n'po'")
    assert not w.ok and w.wyjscie == "przed", w
    assert "StartProcessCommand" in w.blad["id"] and w.blad["linia"] == 3, w


def test_co_windows_wie_o_rodzajach_plikow():
    wiedza = {
        t: (ws.program_typu(t), ws.grozny_typ(t)) for t in (".txt", ".exe", ".bat", ".js", ".docm", ".xlsm", ".niema")
    }
    print(json.dumps(wiedza, indent=1, ensure_ascii=False))
    assert wiedza[".txt"][0].casefold().endswith(".exe") or not wiedza[".txt"][0], wiedza
    assert wiedza[".niema"] == ("", False), wiedza
    assert wiedza[".exe"][1] and wiedza[".bat"][1] and wiedza[".js"][1], wiedza
    assert not any(wiedza[t][1] for t in (".txt", ".docm", ".xlsm")), wiedza
    zwykle = {t: _wiedza(t) for t in (".txt", ".html", ".zip", ".pdf", ".png", ".jpg", ".docx", ".csv", ".lnk")}
    warnings.warn("rodzaje plików: " + json.dumps(zwykle, ensure_ascii=False), stacklevel=1)
    for t in (".txt", ".html", ".zip"):  # to otwiera każdy Windows, więc Kamil nie może ich odrzucić
        assert not zwykle[t]["z pytaniem"].casefold().endswith(ws.PYTANIE_CZYM), zwykle
    system32 = Path(os.environ["SYSTEMROOT"]) / "System32"
    assert ws.podsystem(str(system32 / "notepad.exe")) == 2 and ws.podsystem(str(system32 / "cmd.exe")) == 3


def test_ktore_pliki_by_sie_wykonaly(tmp_path):
    for typ in (
        ".py .pyw .pyz .xll .wll .xlam .ppam .rdp .diagcab .cab .website .sh .bat .exe .lnk .msi .ps1 .js .reg".split()
    ):
        plik = tmp_path / f"a{typ}"
        plik.write_bytes(b"x")
        # Bez karty tylko wtedy, gdy na tym komputerze skrypt otwiera edytor (wtedy otwieramy wprost w nim).
        do_czytania = zw.edytor(win._rdzen(ws.program_typu(typ)))
        assert win.wykona_plik(plik) != do_czytania, (typ, _wiedza(typ))
        assert not win.wykona_plik(plik, "Notatnik"), typ
        if do_czytania:
            warnings.warn(f"{typ} otwiera tu edytor: {_wiedza(typ)}", stacklevel=1)
    for typ in (".txt", ".pdf", ".docx", ".xlsx", ".xlsm", ".csv", ".jpg", ".png", ".html", ".zip", ".niema", ""):
        plik = tmp_path / f"a{typ}"
        plik.write_bytes(b"x")
        assert not win.wykona_plik(plik), (typ, ws.program_typu(typ) if typ else "")
    notatka = tmp_path / "a.txt"
    for program in ("python", "powershell", "cmd", "wscript", "mshta", "node", "cscript"):
        assert win.wykona_plik(notatka, program), program
    assert not win.wykona_plik(notatka, "WordPad")
