"""Programy na prawdziwym Windowsie przez PowerShell 5.1: znaki, zgody, schowek, limit czasu, cudze okna, Office.

Bez Office'a sprawdza, że Kamil mówi, co dalej; z Office'em robi też mały arkusz i dokument. Przy błędzie wypisuje cały
wynik skryptu, wersję systemu i procesy, więc da się go naprawić bez dostępu do komputera.
"""

from __future__ import annotations

import contextlib
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from openkamil.dwa_teksty import BladDzialania
from openkamil.ekran import odczyt_windows, windows_skrypty
from openkamil.ekran import windows_apki as wa
from openkamil.pamiec import BladPamieci

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="prawdziwy Windows")

PROCESY = "ping", "notepad", "OpenWith", "EXCEL", "WINWORD", "powershell", "OUTLOOK"


def _goly_powershell(polecenie: str) -> str:
    r = subprocess.run(  # noqa: S603
        [*wa._powershell(), "-NoProfile", "-Command", polecenie], capture_output=True, timeout=60, check=False
    )
    return (r.stdout + r.stderr).decode("oem", errors="replace").strip()


@contextlib.contextmanager
def raport(w: wa.Wynik | None = None):
    """Do błędu dokleja to, bez czego nie da się go naprawić z daleka."""
    try:
        yield
    except (AssertionError, BladPamieci, OSError, subprocess.SubprocessError, ValueError, KeyError) as e:
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            stan = _goly_powershell(
                "$PSVersionTable | Out-String; $ExecutionContext.SessionState.LanguageMode; Get-ExecutionPolicy -List | Out-String; "
                f"Get-Process {', '.join(PROCESY)} -ErrorAction SilentlyContinue | "
                "Format-Table Id, Name, StartTime, MainWindowHandle, MainWindowTitle -AutoSize | Out-String -Width 160; "
                "'notepad w PATH:'; Get-Command notepad -All -ErrorAction SilentlyContinue | ForEach-Object { $_.Source }; "
                "'PATH:'; ($env:PATH -split ';' | Select-Object -First 12)"
            )
            raise AssertionError(f"{type(e).__name__}: {e}\n\nwynik: {w}\n\n{platform.platform()}\n{stan}") from e
        raise


def ok(skrypt: str, dane: dict | None = None, **a) -> str:
    w = wa.uruchom(skrypt, dane, **a)
    with raport(w):
        assert w.ok, wa.co_dalej(w)
    return w.wyjscie


def nie_wyszlo(skrypt: str) -> str:
    """Tekst dla modelu z nieudanego polecenia; to błąd, nie wynik, więc karta nie mówi „Zrobione”."""
    with raport(), pytest.raises(BladDzialania) as e:
        wa.polecenie(None, {"polecenie": skrypt, "co": "x"})
    return e.value.dla_modelu


@pytest.fixture
def folder(tmp_path, monkeypatch) -> Path:
    f = tmp_path / "Żółte pliki 2026"
    f.mkdir()
    monkeypatch.setattr(wa, "_korzenie", lambda: [str(f)])
    return f


def _zyje(pid: int) -> bool:
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, timeout=30, check=False)  # noqa: S603, S607
    return str(pid) in r.stdout.decode("oem", errors="replace")


def _zabij(*pidy: int) -> None:
    for pid in pidy:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True, timeout=30, check=False)  # noqa: S603, S607


def _jest(klasa: str) -> bool:
    import winreg

    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, klasa + r"\CLSID"):
        return True
    return False


# --- znaki, dane, wynik -----------------------------------------------------------------------------------------------
def test_znaki_cudzyslowy_i_dane():
    skrypt = "'zażółć „gęślą” jaźń 😀'; $Dane.a; \"b `\"c`\" %PATH% ^ & | <>\"; 1.5; $true; [datetime]'2026-01-02'"
    t = ok(skrypt, {"a": "x „y” 'z' \"ż\""})
    with raport():
        assert t.splitlines() == [
            "zażółć „gęślą” jaźń 😀", "x „y” 'z' \"ż\"", 'b "c" %PATH% ^ & | <>', "1.5", "True", "2026-01-02 00:00:00",
        ]  # fmt: skip


def test_tabela_polecenie_i_kod_programu():
    t = wa.polecenie(None, {"polecenie": "Get-Process -Id $PID | Select-Object Name, Id", "co": "x"})
    with raport():
        assert "Polecenie wykonane." in t and "powershell" in t, t
    t = nie_wyszlo("cmd /c exit 3")
    with raport():
        assert "zwrócił błąd (kod 3)" in t, t
    t = wa.polecenie(None, {"polecenie": "cmd /c \"echo na-bledy 1>&2\"; 'dalej'", "co": "x"})
    with raport():
        assert "Polecenie wykonane." in t and "dalej" in t and "na-bledy" in t, t


def test_robocopy_po_skopiowaniu_to_nie_blad(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    (a / "umowa.txt").write_text("x", encoding="utf-8")
    t = wa.polecenie(None, {"polecenie": f"robocopy '{a}' '{b}' /E", "co": "x"})
    with raport():
        assert "Polecenie wykonane." in t and (b / "umowa.txt").is_file(), t


def test_bledy_z_droga_dalej():
    for skrypt, slowa in (
        ("'przed'; throw 'bum'", ("przed", "bum")),
        ("Get-Process (", ("nic się nie wykonało",)),
        ("Nie-Ma-Tego", ("Nie ma takiego polecenia",)),
        ("Get-ChildItem 'C:\\nie ma tego'", ("Nie ma takiego pliku",)),
        ("New-Object -ComObject Nie.Ma", ("nie jest zainstalowany",)),
        ("Polacz-Program Zupa", ("Nie znam programu",)),
    ):
        w = wa.uruchom(skrypt)
        t = nie_wyszlo(skrypt)
        with raport(w):
            assert "Polecenie nie wyszło." in t and all(s in t for s in slowa), t


# --- zgoda ------------------------------------------------------------------------------------------------------------
def test_skrypt_nie_wylaczy_trybu_czytania():
    for n in ("OkCzytanie", "OkDane", "OkUwagi"):
        w = wa.uruchom(f"${n} = $null; 'po'", czytanie=True)
        with raport(w):
            assert not w.ok and "po" not in w.wyjscie.split() and w.blad["id"] == "VariableNotWritable"


def test_ocena_zna_prawdziwe_polecenia():
    """Każde polecenie dopuszczone do czytania jest tym, za co ocena je bierze: zna jego parametry i skróty nazw."""
    znane = odczyt_windows._ZRODLA | odczyt_windows._SITA
    nasze = {"polacz-program", "otworz-doodczytu", "pokaz-tabele"}
    dane = {
        "polecenia": [{"n": n, "p": list(p.parametry)} for n, p in znane.items() if n not in nasze],
        "aliasy": [[a, c] for a, c in odczyt_windows._ALIASY.items()],
        "programy": list(odczyt_windows._PROGRAMY),
    }
    skrypt = r"""
foreach ($p in $Dane.polecenia) {
  $c = Get-Command $p.n -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $c) { "brak: $($p.n)"; continue }
  if ("$($c.CommandType)" -notin 'Cmdlet', 'Function') { "ZLE: $($p.n) to $($c.CommandType)" }
  $wspolne = 'erroraction', 'erroractionpreference', 'warningaction'
  foreach ($x in $p.p) { if ($c.Parameters.Keys -notcontains $x -and $wspolne -notcontains $x) { "ZLE: $($p.n) nie ma -$x" } }
}
foreach ($a in $Dane.aliasy) {
  $c = Get-Alias | Where-Object { $_.Name -eq $a[0] }
  if (-not $c) { "ZLE: brak skrotu $($a[0])" } elseif ($c.ResolvedCommandName -ne $a[1]) { "ZLE: $($a[0]) to $($c.ResolvedCommandName)" }
}
foreach ($n in $Dane.programy) {
  $c = Get-Command $n -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $c) { "brak: $n" } elseif ("$($c.CommandType)" -ne 'Application' -or $c.Source -notlike "$env:SystemRoot\*") { "ZLE: $n to $($c.CommandType) $($c.Source)" }
}
'koniec'
"""
    t = ok(skrypt, dane, czytanie=True, sekundy=120)
    braki = [w for w in t.splitlines() if w.startswith("brak:")]
    if braki:
        warnings.warn("na tym Windowsie nie ma: " + "; ".join(braki), stacklevel=1)
    with raport():
        assert t.splitlines()[-1] == "koniec" and "ZLE" not in t, t
        assert len(braki) < 12, braki


@pytest.mark.parametrize(
    "skrypt",
    [
        "Get-Process | Sort-Object CPU -Descending | Select-Object -First 5 Name, Id, CPU",
        "Get-CimInstance Win32_LogicalDisk | Select-Object DeviceID, @{n='Wolne'; e={[math]::Round($_.FreeSpace/1GB, 1)}}",
        "Get-ItemProperty 'HKLM:\\Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*' | Select-Object -First 3 DisplayName",
        "ipconfig /all",
        "$e = New-Object -ComObject Shell.Application\n@($e.Windows()).Count",
        "$t = if ($true) { 'tak' } else { 'nie' }; [pscustomobject]@{ A = $t; B = 2 } | ConvertTo-Json",
    ],
)
def test_odczyty_ida_bez_pytania(skrypt):
    assert wa.tylko_czyta({"polecenie": skrypt})
    assert ok(skrypt, czytanie=True)


def test_folder_z_polskimi_znakami_i_spacja(folder):
    (folder / "Koszty za grudzień.xlsx").write_bytes(b"x")
    skrypt = f"Get-ChildItem '{folder}' -Filter *.xlsx | Select-Object Name, Length"
    with raport():
        assert wa.tylko_czyta({"polecenie": skrypt}), f"{folder} / {wa._korzenie()}"
    assert "Koszty za grudzień.xlsx" in ok(skrypt, czytanie=True)
    ok("Set-Content -LiteralPath $Dane.p -Value 'zażółć' -Encoding UTF8", {"p": str(folder / "ę ą.txt")})
    assert "zażółć" in (folder / "ę ą.txt").read_text(encoding="utf-8-sig")


def test_skrot_poza_folder_nie_przechodzi_bez_pytania(folder, tmp_path):
    import _winapi

    obcy = tmp_path / "obcy"
    obcy.mkdir()
    (obcy / "Tajne.xlsx").write_bytes(b"x")
    _winapi.CreateJunction(str(obcy), str(folder / "skrot"))
    plik = folder / "skrot" / "Tajne.xlsx"
    assert plik.exists()
    w = wa.uruchom("Otworz-DoOdczytu $Dane.p", {"p": str(plik)}, czytanie=True)
    with raport(w):
        assert not wa.tylko_czyta({"polecenie": f"Get-ChildItem '{plik.parent}'"})
        assert w.blad["tekst"].startswith("OK_POZA|")
        w = wa.uruchom("Otworz-DoOdczytu $Dane.p", {"p": str(obcy / "Tajne.xlsx")}, czytanie=True)
        assert w.blad["tekst"].startswith("OK_POZA|")
        w = wa.uruchom("Otworz-DoOdczytu $Dane.p", {"p": str(folder / "nie ma.xlsx")}, czytanie=True)
        assert w.blad["tekst"].startswith("OK_BRAK_PLIKU|")


def test_polityka_firmy(monkeypatch):
    """Ograniczony język, jaki narzuca AppLocker: powłoka sama to zauważa i mówi, co dalej."""
    ograniczony = "$ExecutionContext.SessionState.LanguageMode='ConstrainedLanguage';" + windows_skrypty.START
    monkeypatch.setattr(windows_skrypty, "START", ograniczony)
    w = wa.uruchom("'x'")
    with raport(w):
        assert w.blad.get("id") == "polityka"
        assert "polityka firmy" in wa.co_dalej(w)


# --- limit czasu i programy człowieka ---------------------------------------------------------------------------------
def test_limit_czasu_zabiera_programy_w_tle():
    skrypt = "$p = Start-Process ping -ArgumentList '-n 90 127.0.0.1' -WindowStyle Hidden -PassThru; $p.Id; ping -n 90 127.0.0.1"
    t0 = time.monotonic()
    w = wa.uruchom(skrypt, sekundy=8)
    czas = time.monotonic() - t0
    with raport(w):
        assert w.przerwane and czas < 45, czas
        pid = int(w.wyjscie.splitlines()[0])
        assert not _zyje(pid), f"ping {pid} nadal działa"
        zostaly = _goly_powershell(
            "Get-CimInstance Win32_Process -Filter \"Name='PING.EXE'\" | Where-Object CommandLine -match '-n 90' | Measure-Object | % Count"
        )
        assert zostaly == "0", zostaly


def test_okno_otwarte_przez_skrypt_zostaje_u_czlowieka():
    skrypt = (
        "$p = Start-Process notepad -PassThru; $p.Id; "
        "for ($i = 0; $i -lt 40 -and -not $p.HasExited; $i++) { $p.Refresh(); if ($p.MainWindowHandle -ne 0) { 'okno'; break }; Start-Sleep -Milliseconds 200 }; "
        "Start-Sleep 60"
    )
    w = wa.uruchom(skrypt, sekundy=12)
    with raport(w):
        wiersze = w.wyjscie.splitlines()
        assert w.przerwane and wiersze
        pid = int(wiersze[0])
        if "okno" not in wiersze:
            pytest.skip("Notatnik na tym Windowsie pokazuje okno w innym procesie")
        try:
            assert _zyje(pid), "Notatnik człowieka został zamknięty"
        finally:
            _zabij(pid)


def test_notatnik_to_notatnik_takze_z_git_basha(tmp_path, monkeypatch):
    """Git dokłada do PATH plik `notepad` bez rozszerzenia. PowerShell wziąłby go za program, a Windows zapytał, czym go otworzyć."""
    (tmp_path / "notepad").write_text("#!/bin/sh\n", encoding="ascii")
    monkeypatch.setenv("PATH", f"{tmp_path};{os.environ['PATH']}")
    pytanie = "@(Get-Command notepad -CommandType Application)[0].Source"
    warnings.warn(f"notepad bez pierwszeństwa Windowsa: {_goly_powershell(pytanie)}", stacklevel=1)
    for czytanie in (False, True):
        w = wa.uruchom(pytanie, czytanie=czytanie)
        with raport(w):
            assert w.wyjscie.casefold().endswith(r"\windows\system32\notepad.exe")


def test_otwarcie_bez_procesu_mowi_prawde(tmp_path):
    """Pliku bez rozszerzenia nie otwiera żaden program: Windows pokazuje pytanie i nie oddaje procesu."""
    plik = tmp_path / "bez rozszerzenia"
    plik.write_text("x", encoding="ascii")
    skrypt = f"'przed'; Start-Process '{plik}' -PassThru; 'dalej'"
    try:
        w = wa.uruchom(skrypt)
        with raport(w):
            assert not w.ok and w.blad["id"] == "BezProcesu" and w.wyjscie == "przed"
            assert "nie otwieraj drugi raz" in wa.co_dalej(w)
        w = wa.uruchom("Start-Process nie-ma-takiego-programu -PassThru")
        with raport(w):
            assert not w.ok and "StartProcessCommand" in w.blad["id"], "brak programu to nie otwarcie bez procesu"
    finally:
        _goly_powershell(
            "Get-Process OpenWith -ErrorAction SilentlyContinue | "
            "Where-Object StartTime -gt (Get-Date).AddMinutes(-2) | Stop-Process -Force"
        )


def test_sprzata_ukrytego_excela_a_excela_czlowieka_nie(tmp_path):
    """Excela udaje kopia cmd.exe o tej samej nazwie: liczy się nazwa, `-Embedding`, chwila startu i okno."""
    udawany = tmp_path / "EXCEL.EXE"
    shutil.copy(os.path.join(os.environ["SystemRoot"], "System32", "cmd.exe"), udawany)

    def start(dopisek: str) -> subprocess.Popen:
        return subprocess.Popen(  # noqa: S603
            f'"{udawany}" /c "ping -n 60 127.0.0.1 >nul & rem {dopisek}"', creationflags=0x08000000
        )

    wczesniej = start("-Embedding")
    time.sleep(1.5)
    skrypt = (
        "foreach ($d in 'czlowiek', '-Embedding') { "
        "(Start-Process $Dane.exe -ArgumentList ('/c \"ping -n 60 127.0.0.1 >nul & rem ' + $d + '\"') -WindowStyle Hidden -PassThru).Id }"
    )
    pidy: list[int] = []
    try:
        w = wa.uruchom(skrypt, {"exe": str(udawany)})
        with raport(w):
            assert w.ok
            pidy = [int(x) for x in w.wyjscie.split()]
            stan = {
                "wcześniejszy": _zyje(wczesniej.pid),
                "człowieka": _zyje(pidy[0]),
                "ukryty ze skryptu": _zyje(pidy[1]),
            }
            assert stan == {"wcześniejszy": True, "człowieka": True, "ukryty ze skryptu": False}
    finally:
        _zabij(wczesniej.pid, *pidy)


# --- schowek i powiadomienie --------------------------------------------------------------------------------------------
def test_schowek(folder):
    with raport():
        wa.schowek(None, {"akcja": "zapisz", "tekst": "Zażółć „gęślą” 😀\ndruga linia"})
        t = wa.schowek(None, {})
        assert t.endswith("Zażółć „gęślą” 😀\ndruga linia"), t
    plik = folder / "raport końcowy.txt"
    plik.write_text("x", encoding="utf-8")
    ok("Set-Clipboard -LiteralPath $Dane.p", {"p": str(plik)})
    with raport():
        t = wa.schowek(None, {})
        assert str(plik) in t, t
    ok(
        "Add-Type -AssemblyName System.Windows.Forms; $d = New-Object Windows.Forms.DataObject; $d.SetText('haslo-x'); "
        "$d.SetData('ExcludeClipboardContentFromMonitorProcessing', 'x'); [Windows.Forms.Clipboard]::SetDataObject($d, $true)"
    )
    with raport():
        t = wa.schowek(None, {})
        assert "menedżer haseł" in t and "haslo-x" not in t, t


def test_powiadomienie():
    """Serwer może mieć powiadomienia wyłączone: wtedy Kamil ma to powiedzieć, a nie udawać, że je pokazał."""
    with raport():
        try:
            t = wa.powiadom(None, {"tytul": "Próba <1> & „2”", "tekst": "Zażółć gęślą jaźń"})
            assert "wysłane do Windowsa" in t
        except BladPamieci as e:
            t = str(e)
            assert "w odpowiedzi" in t
    warnings.warn(f"powiadomienie: {t}", stacklevel=1)


# --- Office -----------------------------------------------------------------------------------------------------------
def test_bez_office_mowi_co_dalej():
    sprawdzone = 0
    for program, klasa in (("Excel", "Excel.Application"), ("Word", "Word.Application")):
        if _jest(klasa):
            continue
        t = nie_wyszlo(f"$x = Polacz-Program '{program}'; $x.Name")
        with raport():
            assert f"{program} nie jest zainstalowany" in t and "dokumenty" in t, t
        sprawdzone += 1
    if not _jest("Outlook.Application"):
        for f in (lambda: wa.kalendarz(None, {}), lambda: wa.kontakty(None, {"szukaj": "Nowak"})):
            with raport(), pytest.raises(BladPamieci, match="Nowy Outlook"):
                f()
        sprawdzone += 1
    if not sprawdzone:
        pytest.skip("jest cały Office")


def test_kalendarz_komputera_nie_otwiera_outlooka():
    """Zegar stałych zadań: bez Outlooka droga dalej, z zamkniętym spokój, a sam program nigdy nie wstaje."""
    from openkamil.ekran import kalendarz_komputera

    def dziala():
        return _goly_powershell("@(Get-Process OUTLOOK -ErrorAction SilentlyContinue).Count")

    przed, teraz = dziala(), datetime.now().astimezone()
    okres = (teraz, teraz + timedelta(days=1), [])
    with raport():
        if not _jest("Outlook.Application"):
            with pytest.raises(wa.BrakOutlooka, match="moj_kalendarz=true"):
                kalendarz_komputera.wydarzenia(*okres, otworz=False)
            with pytest.raises(wa.BrakOutlooka, match="outlook.office.com"):
                kalendarz_komputera.wydarzenia(*okres)
        elif przed == "0":
            with pytest.raises(wa.OutlookZamkniety):
                kalendarz_komputera.wydarzenia(*okres, otworz=False)
        else:
            assert isinstance(kalendarz_komputera.wydarzenia(*okres, otworz=False), list)
        assert dziala() == przed


@pytest.mark.skipif(sys.platform != "win32" or not _jest("Excel.Application"), reason="wymaga Excela")
def test_excel_od_nowego_pliku_do_odczytu(folder):
    plik = folder / "Koszty grudzień.xlsx"
    ok(
        "$x = Uruchom-Program Excel; $d = $x.Workbooks.Add(); $s = $d.Worksheets.Item(1); $s.Name = 'Zażółć'; "
        "$s.Range('A1').Value2 = 'Prąd'; $s.Range('B1').Value2 = 12.5; $s.Range('B2').Formula = '=SUM(B1,1)'; "
        "$d.SaveAs($Dane.p); $d.Close($false)",
        {"p": str(plik)},
        sekundy=120,
    )
    skrypt = f"$d = Otworz-DoOdczytu '{plik}'; Pokaz-Tabele $d.Worksheets.Item(1).UsedRange"
    assert wa.tylko_czyta({"polecenie": skrypt})
    t = ok(skrypt, czytanie=True, sekundy=120)
    with raport():
        assert "Zażółć!A1:B2" in t and "1\tPrąd\t12" in t and "13" in t, t
    ok(
        "$d = Otworz-DoZmiany $Dane.p; $d.Worksheets.Item(1).Range('A2').Value2 = 'Suma'; $d.Save()",
        {"p": str(plik)},
        sekundy=120,
    )
    t = ok(skrypt, czytanie=True, sekundy=120)
    with raport():
        assert "2\tSuma" in t, t
        ukryte = json.loads(
            _goly_powershell("ConvertTo-Json @(Get-Process EXCEL -EA 0 | ? MainWindowHandle -eq 0).Count")
        )
        assert ukryte == 0


@pytest.mark.skipif(sys.platform != "win32" or not _jest("Word.Application"), reason="wymaga Worda")
def test_word_od_nowego_pliku_do_odczytu(folder):
    plik = folder / "Umowa żółta.docx"
    ok(
        "$x = Uruchom-Program Word; $d = $x.Documents.Add(); $d.Content.Text = $Dane.t; $d.SaveAs2($Dane.p); $d.Close(0)",
        {"p": str(plik), "t": "Zażółć „gęślą” jaźń"},
        sekundy=120,
    )
    skrypt = f"$d = Otworz-DoOdczytu '{plik}'; $d.Content.Text"
    assert wa.tylko_czyta({"polecenie": skrypt})
    t = ok(skrypt, czytanie=True, sekundy=120)
    with raport():
        assert "Zażółć „gęślą” jaźń" in t, t
