"""Komputer Kamila na prawdziwym Windowsie: program liczy i oddaje pliki, a próby wyjścia z zamknięcia się nie udają.

Każdy test przy błędzie pokazuje całe wyjście programu i stan komputera, żeby dało się go naprawić bez tego Windowsa."""

import http.server
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="tylko Windows")

from openkamil import config, komputer, komputer_siec  # noqa: E402
from openkamil import komputer_windows as w  # noqa: E402


def _polecenie(*argv: str) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, timeout=30, check=False)  # noqa: S603
        return (r.stdout + r.stderr).decode("utf-8", "replace").strip()
    except (OSError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}: {e}"


@pytest.fixture(scope="module")
def dane(tmp_path_factory):
    """Folder jak u człowieka: spacja i polskie znaki w ścieżce."""
    return tmp_path_factory.mktemp("k") / "Zażółć gęślą jaźń"


@pytest.fixture(autouse=True)
def bez_internetu():
    """Zastępuje blokadę z conftest.py tylko w tym pliku, a on działa tylko na Windowsie: jeden test sięga do pypi.org."""


@pytest.fixture(autouse=True)
def folder(dane, monkeypatch):
    dane.mkdir(exist_ok=True)
    monkeypatch.setenv("OPENKAMIL_KATALOG_DANYCH", str(dane))
    config.ustawienia.cache_clear()
    if config.ustawienia().katalog_danych != dane:
        monkeypatch.setattr(config.ustawienia(), "katalog_danych", dane)
    start = time.monotonic()
    yield
    print(f"czas {time.monotonic() - start:.1f} s, Windows {sys.getwindowsversion()}, Python {sys.version}")
    config.ustawienia.cache_clear()


@pytest.fixture
def praca():
    powod = komputer._brak()
    if powod:
        korzen = Path(sys.base_prefix)
        pytest.fail(
            f"piaskownica nie wstaje: {powod}\ninterpreter: {komputer._interpreter()}\n"
            f"{_polecenie('icacls', str(korzen))}\n{_polecenie('icacls', sys.prefix)}\n"
            f"{_polecenie('whoami', '/groups')}"
        )
    return komputer.katalog("slack:T1")


def kod(tresc: str, praca: Path, **kw) -> komputer.Wynik:
    kw.setdefault("siec", False)
    return komputer.uruchom(tresc, praca, **kw)


def ps(tresc: str, praca: Path, **kw) -> komputer.Wynik:
    kw.setdefault("siec", False)
    return komputer.powloka(tresc, praca, **kw)


@pytest.fixture(scope="module")
def python_uv(tmp_path_factory):
    """Środowisko z Pythonem od uv, jak u człowieka, który uruchamia Kamila ze źródeł."""
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("nie ma uv")
    k = tmp_path_factory.mktemp("uv")
    env = os.environ | {"UV_PYTHON_INSTALL_DIR": str(k / "pythony"), "UV_PYTHON_DOWNLOADS": "automatic"}
    env.pop("VIRTUAL_ENV", None)
    r = subprocess.run(  # noqa: S603
        [uv, "venv", "--no-project", "--managed-python", "--python", "3.12", str(k / "srodowisko")],
        env=env, cwd=k, capture_output=True, text=True, timeout=240, check=False,
    )  # fmt: skip
    if r.returncode:
        pytest.skip(f"uv nie zrobił środowiska: {r.stderr}")
    return k / "srodowisko" / "Scripts" / "python.exe"


def test_piaskownica_wstaje_z_pythonem_z_uv(dane, python_uv):
    baza = Path(_polecenie(str(python_uv), "-c", "import sys; print(sys.base_prefix)"))
    komputer.katalog("slack:T1")
    polecenie = [str(python_uv), "-I", "-B", "-X", "utf8"]
    odczyt = [python_uv.parent.parent, baza.resolve()]
    assert w._proba(odczyt, [python_uv], polecenie, config.ustawienia().katalog_danych, False) == ""


def test_python_z_uv_pracuje_bez_swojego_programu_startowego(dane, python_uv, monkeypatch):
    """Program startowy z uv dopisuje w kontenerze ostrzeżenia do wyniku, więc właściwy Python rusza od razu."""
    baza = Path(_polecenie(str(python_uv), "-c", "import sys; print(sys._base_executable)"))
    for nazwa, wartosc in (
        ("executable", str(python_uv)),
        ("_base_executable", str(baza)),
        ("prefix", str(python_uv.parent.parent)),
        ("base_prefix", str(baza.resolve().parent)),
    ):
        monkeypatch.setattr(sys, nazwa, wartosc)
    monkeypatch.setattr(w, "_wynik", None)
    assert komputer._brak() == ""
    praca = komputer.katalog("slack:T1")
    pokaz = "import sys; print(sys.prefix)"
    tresc = (
        "import subprocess, sys\nprint(sys.prefix, flush=True)\n"
        f"for _ in range(2): subprocess.run([sys.executable, '-c', {pokaz!r}], stdout=1, stderr=1, check=True)\n"
        "subprocess.run('python -c \"import sys; print(sys.prefix)\"', shell=True, check=True)\n"
    )
    wynik = kod(tresc, praca)
    assert wynik.wyjscie.splitlines() == [sys.prefix] * 4, wynik
    wynik = ps(f"python -c '{pokaz}'\npip --version", praca)
    assert wynik.kod_wyjscia == 0 and wynik.wyjscie.splitlines()[0] == sys.prefix, wynik
    assert "warning" not in wynik.wyjscie and "pip" in wynik.wyjscie, wynik


# --- zwykła praca ---
def test_piaskownica_wstaje(praca):
    start = time.monotonic()
    wynik = kod("import sys; print(sys.version, sys.flags.utf8_mode)", praca)
    assert wynik.kod_wyjscia == 0, wynik
    print("drugie uruchomienie", round(time.monotonic() - start, 1), "s;", wynik.wyjscie)


def test_wykres_excel_i_polskie_znaki(praca, tmp_path):
    wynik = kod(
        "import matplotlib.pyplot as plt, pandas as pd, tempfile, os\n"
        "df = pd.DataFrame({'miesiąc': ['styczeń', 'luty'], 'v': [120, 80]})\n"
        "plt.bar(df['miesiąc'], df.v); plt.title('Sprzedaż')\n"
        "plt.savefig('do_watku/wykres zażółć.png'); df.to_excel('do_watku/Zeszyt ół.xlsx')\n"
        "with tempfile.TemporaryDirectory() as k: open(os.path.join(k, 'a'), 'w').write('ź')\n"
        "print('suma', df.v.sum(), 'zażółć gęślą jaźń')\n",
        praca,
        wyniki=tmp_path / "wyniki",
    )
    assert wynik.kod_wyjscia == 0, wynik
    assert "suma 200 zażółć gęślą jaźń" in wynik.wyjscie
    assert sorted(p.name for p in wynik.pliki) == ["Zeszyt ół.xlsx", "wykres zażółć.png"]
    assert all(p.read_bytes() for p in wynik.pliki)
    # Folder tymczasowy programu znika razem z nim.
    assert not list((config.ustawienia().katalog_danych / "kod-tmp").glob("k-*"))


def test_nastepny_program_widzi_pliki_poprzedniego(praca):
    kod("import os; os.makedirs('wspólne', exist_ok=True); open('wspólne/a.txt', 'w').write('ó')", praca)
    assert ps("Get-Content 'wspólne\\a.txt'", praca).wyjscie.strip() == "ó"


def test_powershell_pracuje_na_plikach(praca, tmp_path):
    wynik = ps(
        "Get-Location | Out-Null\n"
        "Set-Content -Path 'żółw.txt' -Value 'gęś'\n"
        "Get-Content 'żółw.txt'\n"
        "Copy-Item 'żółw.txt' $env:DO_WATKU\n"
        "'a','b' | Out-File 'do_watku\\lista.txt'\n"
        "python -c 'print(\"z pythona: ąę\")'\n"
        "'x' | python -c 'import sys; print(sys.stdin.read().strip() * 3)'\n"
        "Get-ChildItem do_watku | ForEach-Object { $_.Name }\n",
        praca,
        wyniki=tmp_path / "wyniki",
    )
    assert wynik.kod_wyjscia == 0, wynik
    linie = wynik.wyjscie.splitlines()
    assert "gęś" in linie and "z pythona: ąę" in linie and "xxx" in linie, wynik
    assert sorted(p.name for p in wynik.pliki) == ["lista.txt", "żółw.txt"], wynik


@pytest.mark.parametrize(
    ("tresc", "kod_wyjscia", "opis"),
    [
        ("'przed'; exit 7", 7, "przed"),
        ("throw 'źle'", 1, "źle"),
        ("cmd /c 'echo z cmd & exit 3'", 3, "z cmd"),
        ("Get-Item nie-ma", 1, "ItemNotFoundException"),
        ("if (", 1, "if ("),
    ],
)
def test_powershell_oddaje_blad(praca, tresc, kod_wyjscia, opis):
    wynik = ps(tresc, praca)
    wyjscie = "".join(wynik.wyjscie.split())  # PowerShell łamie długie komunikaty w dowolnym miejscu
    assert wynik.kod_wyjscia == kod_wyjscia and opis.replace(" ", "") in wyjscie, wynik


def test_powershell_mowi_ktory_wiersz_jest_zle_napisany(praca):
    wynik = ps("'pierwszy'\nGet-ChildItem | Where-Object { $_.Length -gt 5\n\n", praca)
    assert wynik.kod_wyjscia == 1 and "pierwszy" not in wynik.wyjscie, wynik
    assert "Where-Object" in wynik.wyjscie and "ScriptBlock" not in wynik.wyjscie, wynik


def test_powershell_oddaje_argumenty_bez_zmian(praca):
    wynik = ps(
        "$env:ZMIENNA = 'nie'; $lista = 'p', 'q r'\n"
        "python -c 'import sys; print(ascii(sys.argv[1:]))' 'a b' '' 'c\"d e\"' 'C:\\k z\\' '100% %ZMIENNA%' '<&|>' $lista --opcja\n"
        "node -p 'JSON.stringify(process.argv.slice(1))' 'x \"y z\"'",
        praca,
    )
    linie = wynik.wyjscie.splitlines()
    chcemy = ["a b", "", 'c"d e"', "C:\\k z\\", "100% %ZMIENNA%", "<&|>", "p", "q r", "--opcja"]
    assert linie[0] == ascii(chcemy), wynik
    if shutil.which("node"):
        assert linie[1] == '["x \\"y z\\""]', wynik


def test_powershell_ma_prawdziwy_folder(praca):
    """Ścieżka z $PWD trafia do innych programów i do .NET, więc musi być prawdziwa, a nie skrótem PowerShella."""
    wynik = ps(
        "New-Item -ItemType Directory -Force 'głębiej\\dalej' | Out-Null\n"
        "python -c 'import os, sys; print(os.path.samefile(sys.argv[1], os.getcwd()))' $PWD\n"
        "[IO.File]::WriteAllText(\"$PWD\\net.txt\", 'z net'); Get-Content net.txt\n"
        "cd 'głębiej'; 'w' | Set-Content w.txt; cd dalej; Split-Path -Leaf (Get-Location)\n"
        "python -c 'import os; print(ascii(os.path.basename(os.getcwd())))'\n"
        "cd ..; Get-Content w.txt; cd ..; Get-Content net.txt\n"
        "cd $env:DO_WATKU; Split-Path -Leaf $PWD\n"
        "Push-Location ..; Test-Path net.txt; Pop-Location; Split-Path -Leaf $PWD\n"
        "Set-Location -LiteralPath $env:USERPROFILE; (Get-ChildItem *.txt | Where-Object Name -eq 'net.txt').Name\n"
        '(Resolve-Path net.txt).ProviderPath -eq "$PWD\\net.txt"\n',
        praca,
    )
    assert wynik.kod_wyjscia == 0, wynik
    assert wynik.wyjscie.splitlines() == [
        "True", "z net", "dalej", "'dalej'", "w", "z net", "do_watku", "True", "do_watku", "net.txt", "True",
    ], wynik  # fmt: skip
    wynik = ps("cd nie-ma-takiego -ErrorAction SilentlyContinue; $?; Test-Path net.txt; cd nie-ma-takiego", praca)
    assert wynik.kod_wyjscia == 1 and wynik.wyjscie.split()[:2] == ["False", "True"], wynik
    assert "nie-ma-takiego" in wynik.wyjscie, wynik


def test_powershell_odklada_foldery_i_do_nich_wraca(praca):
    wynik = ps(
        "$gdzie = { Split-Path -Leaf $PWD }; New-Item -ItemType Directory -Force 'stos\\ą b\\c' | Out-Null; cd stos\n"
        "Push-Location 'ą b'; Push-Location c; & $gdzie; Pop-Location; & $gdzie; Pop-Location; & $gdzie\n"
        "Push-Location; Push-Location; (Get-Location -Stack).Count; cd 'ą b'; Pop-Location; Pop-Location; & $gdzie\n"
        '(Push-Location \'ą b\' -PassThru).ProviderPath -eq "$PWD"; (Pop-Location -PassThru).ProviderPath -eq "$PWD"\n'
        "Push-Location 'ą b' -StackName jeden; Push-Location c; Pop-Location -StackName jeden; & $gdzie\n"
        "Pop-Location; & $gdzie; cd ..\n"
        "'ą b' | Push-Location; Get-Item c | Push-Location; & $gdzie; Pop-Location; Pop-Location; & $gdzie\n"
        "function wejdz { Push-Location -LiteralPath 'ą b'; try { & $gdzie } finally { Pop-Location } }; wejdz; & $gdzie\n"
        "python -c 'import os; print(os.path.basename(os.getcwd()))'\n",
        praca,
    )
    assert wynik.kod_wyjscia == 0, wynik
    assert wynik.wyjscie.splitlines() == [
        "c", "ą b", "stos", "2", "stos", "True", "True", "stos", "ą b", "c", "stos", "ą b", "stos", "stos",
    ], wynik  # fmt: skip
    # Pusty stos i zła nazwa: jak w zwykłym PowerShellu, bez zgubienia folderu.
    wynik = ps(
        "cd stos; Pop-Location; $?; Push-Location nie-ma -ErrorAction SilentlyContinue; $?; Pop-Location\n"
        "Pop-Location -StackName brak -ErrorAction SilentlyContinue; $?; Split-Path -Leaf $PWD; Push-Location nie-ma",
        praca,
    )
    assert wynik.wyjscie.split()[:4] == ["True", "False", "False", "stos"] and "nie-ma" in wynik.wyjscie, wynik
    assert wynik.kod_wyjscia == 1, wynik


PLIKI_DO_ZMIAN = (
    "Set-Location ~; if (Test-Path zm) { Remove-Item zm -Recurse -Force }\n"
    "New-Item -ItemType Directory -Force 'zm\\ą b\\c' | Out-Null; cd zm\n"
    "foreach ($n in 'a.txt', 'b.txt', 'c.log', 'd.log', 'e [1].txt', 'e 1.txt', 'ą b\\f.txt', 'ą b\\c\\g.txt') "
    '{ [IO.File]::WriteAllText("$PWD\\$n", $n) }\n'
    "$sa = { (Get-ChildItem -Recurse -File | ForEach-Object { $_.FullName.Substring($PWD.Path.Length + 1) } | Sort-Object) -join '|' }\n"
)
ZMIANY_PLIKOW = {
    "plik": ("rm a.txt, .\\b.txt", "a.txt|b.txt"),
    "pełna ścieżka": ('Remove-Item "$PWD\\a.txt"; del $PWD/b.txt', "a.txt|b.txt"),
    "wyżej": ("cd 'ą b'; rm ..\\a.txt; rm c\\..\\f.txt; cd ..", "a.txt|ą b\\f.txt"),
    "gwiazdka": ("rm *.log", "c.log|d.log"),
    "gwiazdka z wyjątkiem": ("rm * -Include *.log -Exclude d*", "c.log"),
    "nawiasy dosłownie": ("rm -LiteralPath 'e [1].txt'", "e [1].txt"),
    "nawiasy jako wzór": ("rm 'e [1].txt'", "e 1.txt"),
    "folder": ("rm -r 'ą b'", "ą b\\c\\g.txt|ą b\\f.txt"),
    "z listy": ("Get-ChildItem *.log | Remove-Item; 'a.txt' | Remove-Item", "a.txt|c.log|d.log"),
    "domowy": ("rm ~\\zm\\a.txt", "a.txt"),
    "bez zmian": ("rm a.txt -WhatIf | Out-Null", ""),
}


@pytest.mark.parametrize("jak", list(ZMIANY_PLIKOW))
def test_powershell_usuwa_pliki(praca, jak):
    polecenie, usuniete = ZMIANY_PLIKOW[jak]
    wynik = ps(f"{PLIKI_DO_ZMIAN}'przed ' + (& $sa)\n{polecenie}\n\"stan $?\"\n'po ' + (& $sa)", praca)
    linie = {x.split(" ")[0]: x.partition(" ")[2] for x in wynik.wyjscie.splitlines()}
    assert wynik.kod_wyjscia == 0 and linie.get("stan") == "True", wynik
    assert set(linie["przed"].split("|")) - set(linie["po"].split("|")) == set(filter(None, usuniete.split("|"))), wynik


def test_powershell_przenosi_i_zmienia_nazwy(praca):
    wynik = ps(
        PLIKI_DO_ZMIAN + "mv a.txt 'ą b'; mv 'ą b\\f.txt' .\\f2.txt; Move-Item *.log 'ą b\\c'\n"
        "ren b.txt B2.txt; Get-ChildItem e* | Rename-Item -NewName { $_.Name -replace 'e', 'ę' }\n"
        "ren 'ą b' ż; (mv f2.txt f3.txt -PassThru).Name; $?; & $sa\n",
        praca,
    )
    assert wynik.kod_wyjscia == 0, wynik
    linie = wynik.wyjscie.splitlines()
    assert linie[:2] == ["f3.txt", "True"], wynik
    chcemy = {"B2.txt", "f3.txt", "ę 1.txt", "ę [1].txt", "ż\\a.txt", "ż\\c\\c.log", "ż\\c\\d.log", "ż\\c\\g.txt"}
    assert set(linie[2].split("|")) == chcemy, wynik


def test_powershell_po_nieudanym_usunieciu_robi_reszte(praca):
    """Jak w zwykłym PowerShellu: brak pliku to błąd tego jednego polecenia, a folderu, w którym stoi, nie usuwa."""
    wynik = ps(
        PLIKI_DO_ZMIAN + "rm nie-ma.txt, a.txt -ErrorAction SilentlyContinue; $?; Test-Path a.txt\n"
        "cd 'ą b'; rm -r . -ErrorAction SilentlyContinue; $?; rm -r ..\\* -ErrorAction SilentlyContinue; Test-Path f.txt\n"
        "$env:PROBA = 'x'; Remove-Item env:PROBA; Test-Path env:PROBA\n"
        "try { rm nie-ma.txt -ErrorAction Stop } catch { 'złapany' }\n"
        "mv nie-ma.txt x.txt; 'dalej'; rm nie-ma.txt",
        praca,
    )
    linie = wynik.wyjscie.splitlines()
    assert linie[:6] == ["False", "False", "False", "True", "False", "złapany"], wynik
    assert "dalej" in linie and "nie-ma.txt" in "".join(wynik.wyjscie.split()) and wynik.kod_wyjscia == 1, wynik


# Każdy sposób wskazania pliku, ten sam dla usuwania, przenoszenia, zmiany nazwy i kopiowania. {C} to polecenie razem z
# celem. Trzecie pole: czy polecenie dostaje pliki potokiem (wtedy nową nazwę liczy się z tego, co przyszło).
PLIKI_MACIERZY = ("a.txt", "b [1].txt", "b 1.txt", "c.log", "d.log", "głęb ę\\e.txt", "p [2]\\f.txt")
SPOSOBY = {
    "obiekty z potoku": ("Get-ChildItem *.log | {C}", ("c.log", "d.log"), True),
    "obiekt z potoku": ("Get-Item a.txt | {C}", ("a.txt",), True),
    "obiekt z nawiasami": ("Get-Item -LiteralPath 'b [1].txt' | {C}", ("b [1].txt",), True),
    "wybrane obiekty": ("Get-ChildItem -File | Where-Object { $_.Name -like 'c*' } | {C}", ("c.log",), True),
    "obiekt z głębszego folderu": ("Get-ChildItem 'głęb ę' -File | {C}", ("głęb ę\\e.txt",), True),
    "obiekt z folderu z nawiasami": ("Get-ChildItem -LiteralPath 'p [2]' -File | {C}", ("p [2]\\f.txt",), True),
    "tekst z potoku": ("'a.txt' | {C}", ("a.txt",), True),
    "kilka tekstów z potoku": ("'c.log', 'd.log' | {C}", ("c.log", "d.log"), True),
    "pełna ścieżka z potoku": ('"$baza\\a.txt" | {C}', ("a.txt",), True),
    "nazwy z potoku": ("Get-ChildItem *.log -Name | {C}", ("c.log", "d.log"), True),
    "LiteralPath": ("{C} -LiteralPath 'b [1].txt'", ("b [1].txt",), False),
    "pełny LiteralPath": ('{C} -LiteralPath "$baza\\b [1].txt"', ("b [1].txt",), False),
    "LiteralPath z PSPath": ("{C} -LiteralPath (Get-Item a.txt).PSPath", ("a.txt",), False),
    "Path z PSPath": ("{C} -Path (Get-Item a.txt).PSPath", ("a.txt",), False),
    "Path": ("{C} -Path a.txt", ("a.txt",), False),
    "pełny Path": ('{C} -Path "$baza\\a.txt"', ("a.txt",), False),
    "Path w głąb": ("{C} -Path 'głęb ę\\e.txt'", ("głęb ę\\e.txt",), False),
    "Path z gwiazdką": ("{C} -Path *.log", ("c.log", "d.log"), False),
    "pełny Path z gwiazdką": ('{C} -Path "$baza\\*.log"', ("c.log", "d.log"), False),
    "Path z nawiasami jako wzór": ("{C} -Path 'b [1].txt'", ("b 1.txt",), False),
    "z głębszego folderu": ("cd 'głęb ę'; {C} -Path e.txt", ("głęb ę\\e.txt",), False),
    "z głębszego folderu, obiekt": ("cd 'głęb ę'; Get-ChildItem -File | {C}", ("głęb ę\\e.txt",), True),
    "z głębszego folderu, wyżej": ("cd 'głęb ę'; {C} -Path ..\\a.txt", ("a.txt",), False),
    "z głębszego folderu, wyżej, obiekty": ("cd 'głęb ę'; Get-ChildItem ..\\*.log | {C}", ("c.log", "d.log"), True),
}
POLECENIA_NA_PLIKACH = {
    "Remove-Item": "Remove-Item",
    "Move-Item": "Move-Item -Destination $cel",
    "Copy-Item": "Copy-Item -Destination $cel",
    "Rename-Item": "Rename-Item -NewName ",
}
MACIERZ = r"""
$pliki = @PLIKI@
function proba([string]$nr, [scriptblock]$co) {
  $baza = "$env:USERPROFILE\macierz @KTORE@\$nr ą"
  $cel = "$baza\cel ł"
  foreach ($x in $cel, "$baza\głęb ę", "$baza\p [2]") { [void][IO.Directory]::CreateDirectory($x) }
  foreach ($x in $pliki) { [IO.File]::WriteAllText("$baza\$x", $x) }
  Set-Location -LiteralPath $baza
  $bledy = @()
  try { $bledy = @(. $co 2>&1 | Where-Object { $_ -is [Management.Automation.ErrorRecord] }) } catch { $bledy = @($_) }
  Set-Location -LiteralPath $env:USERPROFILE
  $stan = foreach ($x in [IO.Directory]::GetFiles($baza, '*', 'AllDirectories')) { $x.Substring($baza.Length + 1) + '=' + [IO.File]::ReadAllText($x) }
  $bledy = ($bledy | ForEach-Object { "$_" -replace '\s+', ' ' }) -join ' / '
  [Console]::Out.WriteLine("proba`t$nr`t" + ($stan -join '|') + "`t" + $bledy)  # zwykły wynik PowerShell łamie na wiersze
}
"""


def _po_poleceniu(polecenie: str, ruszone: tuple[str, ...]) -> set[str]:
    """Pliki po poleceniu jako „ścieżka=treść”. Treścią każdego jest jego pierwsza ścieżka, więc widać, który jest który."""
    stan = {f"{p}={p}" for p in PLIKI_MACIERZY}
    for p in ruszone:
        folder, _, nazwa = p.rpartition("\\")
        if polecenie != "Copy-Item":
            stan.remove(f"{p}={p}")
        if polecenie in ("Move-Item", "Copy-Item"):
            stan.add(f"cel ł\\{nazwa}={p}")
        if polecenie == "Rename-Item":
            stan.add(f"{folder}\\n {nazwa}={p}" if folder else f"n {nazwa}={p}")
    return stan


@pytest.mark.parametrize("polecenie", list(POLECENIA_NA_PLIKACH))
def test_powershell_kazdy_sposob_wskazania_pliku(praca, polecenie):
    """Wszystkie sposoby w jednym uruchomieniu, a błąd pokazuje od razu wszystkie, które zawiodły."""
    skrypt = MACIERZ.replace("@KTORE@", polecenie).replace("@PLIKI@", ", ".join(f"'{p}'" for p in PLIKI_MACIERZY))
    sprawdzane = {}
    for jak, (wzor, ruszone, z_potoku) in SPOSOBY.items():
        c = POLECENIA_NA_PLIKACH[polecenie]
        if polecenie == "Rename-Item":
            if not z_potoku and ("*" in wzor or "wzór" in jak):
                continue  # Rename-Item zmienia nazwę jednego pliku, wzorów z definicji nie przyjmuje
            nazwa = ruszone[0].rpartition("\\")[2]
            c += "{ 'n ' + [IO.Path]::GetFileName([string]$_) }" if z_potoku else f"'n {nazwa}'"
        nr = str(len(sprawdzane))
        sprawdzane[nr] = (jak, wzor.replace("{C}", c), _po_poleceniu(polecenie, ruszone))
        skrypt += f"proba {nr} {{ {sprawdzane[nr][1]} }}\n"
    wynik = ps(skrypt, praca)
    wiersze = {x.split("\t")[1]: x.split("\t")[2:] for x in wynik.wyjscie.splitlines() if x.startswith("proba\t")}
    zle = {}
    for nr, (jak, tresc, chcemy) in sprawdzane.items():
        stan, bledy = wiersze.get(nr, ("", "brak wiersza z wynikiem"))
        jest = set(filter(None, stan.split("|")))
        if jest != chcemy or bledy:
            zle[jak] = {"polecenie": tresc, "brakuje": chcemy - jest, "za dużo": jest - chcemy, "błędy": bledy}
    assert not zle, "\n".join(f"{jak}: {co}" for jak, co in zle.items()) + f"\n{'' if wiersze else wynik}"


@pytest.mark.parametrize(
    "polecenie",
    [
        "'nie-ma.txt' | Remove-Item",
        "Get-Item a.txt | ForEach-Object { [IO.File]::Delete($_.FullName); $_ } | Remove-Item",
        "Get-Item a.txt | ForEach-Object { [IO.File]::Delete($_.FullName); $_ } | Rename-Item -NewName n.txt",
        "'nie-ma.txt' | Move-Item -Destination cel.txt",
        "'nie-ma.txt' | Copy-Item -Destination cel.txt",
    ],
)
def test_powershell_mowi_ze_pliku_z_potoku_nie_ruszyl(praca, polecenie):
    """Nieudane polecenie na końcu daje kod błędu, więc Kamil i karta piszą „nieudane”. Gdy po nim jest następne, liczy
    się ostatnie, tak samo jak po średniku w bash, ale komunikat o pliku zostaje w wyniku."""
    wynik, dalej = (ps(f"{PLIKI_DO_ZMIAN}{polecenie}{x}", praca) for x in ("", "\n'koniec'"))
    assert wynik.kod_wyjscia == 1, wynik
    assert dalej.kod_wyjscia == 0 and "koniec" in dalej.wyjscie.splitlines(), dalej
    for w_ in (wynik, dalej):
        wyjscie = "".join(w_.wyjscie.split())  # PowerShell łamie długie komunikaty w dowolnym miejscu
        assert "a.txt" in wyjscie, w_


def test_powershell_polecenia_bez_sciezki(praca):
    wynik = ps(
        "New-Item -ItemType Directory -Force 'bez\\ą b\\c' | Out-Null; cd bez\n"
        "cd; Set-Location .; Split-Path -Leaf $PWD; (Get-Item .).Name; Split-Path -Leaf (Convert-Path .)\n"
        "(Get-ChildItem).Name; (Get-ChildItem -Recurse -Name) -join ','; Resolve-Path -Relative 'ą b\\c'\n"
        "cd 'ą*'; Split-Path -Leaf $PWD; cd ~; \"$PWD\" -eq $env:USERPROFILE; $HOME -eq $env:USERPROFILE\n",
        praca,
    )
    assert wynik.kod_wyjscia == 0, wynik
    assert wynik.wyjscie.splitlines() == [
        "bez", "bez", "bez", "ą b", "ą b,ą b\\c", ".\\ą b\\c", "ą b", "True", "True",
    ], wynik  # fmt: skip


def test_literowka_w_poleceniu_nie_kosztuje_pol_minuty(praca):
    wynik = ps(
        "nie-ma-takiego; pyton --version\nif (Get-Command Get-Bzdura -ErrorAction SilentlyContinue) { 'jest' }", praca
    )
    assert "nie-ma-takiego" in wynik.wyjscie and "pyton" in wynik.wyjscie and "jest\n" not in wynik.wyjscie, wynik
    assert wynik.czas_s < 8, wynik
    # Polecenia z pozostałych modułów systemu dalej ładują się same.
    wynik = ps("(Get-Command Expand-Archive).Name; (Get-FileHash $env:COMSPEC).Hash.Length; Get-Module | % Name", praca)
    assert wynik.wyjscie.split()[:2] == ["Expand-Archive", "64"] and wynik.czas_s < 10, wynik


def test_powershell_rusza_szybko(praca):
    wynik = ps("$KamilStart", praca)
    print(wynik.wyjscie)
    assert wynik.kod_wyjscia == 0 and "BLAD" not in wynik.wyjscie and wynik.czas_s < 8, wynik


def test_zwykle_programy_windowsa(praca):
    wynik = ps(
        "curl.exe --version | Select-Object -First 1\ntar.exe --version\ncmd /c 'echo z cmd'\npip --version\n"
        "Compress-Archive -Path 'zalaczniki' -DestinationPath a.zip -Force; Test-Path a.zip",
        praca,
    )
    assert "curl" in wynik.wyjscie and "bsdtar" in wynik.wyjscie and "z cmd" in wynik.wyjscie, wynik
    assert "pip " in wynik.wyjscie, wynik


@pytest.mark.skipif(shutil.which("node") is None, reason="nie ma Node")
def test_node(praca):
    wynik = ps(
        "Set-Content a.js \"const fs = require('fs'); fs.writeFileSync('n.txt', 'ż'); console.log(process.version)\"\n"
        "node a.js; Get-Content n.txt; npm --version",
        praca,
    )
    assert wynik.kod_wyjscia == 0 and "ż" in wynik.wyjscie, wynik


# --- urządzenie NUL: Windows 10 i Server zamykają je przed kontenerem, Windows 11 24H2 nie ---
def test_python_pisze_do_nul_i_czyta_z_niego(praca):
    wynik = kod(
        "import os, pathlib, subprocess, sys\n"
        "print('zamknięte' if os.environ.get('KAMIL_BEZ_NUL') else 'otwarte')\n"
        "with open(os.devnull, 'w') as f: print(f.write('zażółć'))\n"
        "print(repr(open('nul').read()), repr(pathlib.Path('NUL').read_bytes()))\n"
        "d = subprocess.DEVNULL\n"
        "dziecko = 'import sys; print(1); sys.exit(3 if sys.stdin.read() else 5)'\n"
        "print(subprocess.run([sys.executable, '-c', dziecko], stdin=d, stdout=d, stderr=d).returncode)\n"
        'wnuk = \'import subprocess as s, sys; print(s.call([sys.executable, "-c", "print(1)"], stdout=s.DEVNULL))\'\n'
        "print(subprocess.run([sys.executable, '-c', wnuk], stdin=d, capture_output=True, text=True))\n"
        "print(subprocess.run('cmd /c echo z cmd', stdin=d, stderr=d, stdout=subprocess.PIPE, text=True).stdout)\n",
        praca,
    )
    linie = wynik.wyjscie.splitlines()
    assert wynik.kod_wyjscia == 0, wynik
    assert linie[1:4] == ["6", "'' b''", "5"] and "stdout='0" in linie[4] and "z cmd" in wynik.wyjscie, wynik
    assert (linie[0] == "zamknięte") == bool(w.bez_nul()), (wynik, w.bez_nul())


def test_powershell_pisze_donikad_i_czyta_pustke(praca):
    wynik = ps(
        "'x' > $null; python -c 'print(1)' > $null 2>$null; Get-Item nie-ma 2>$null\n"
        "$null | python -c 'import sys; print([sys.stdin.read().strip()])'\n"
        "python -c 'import sys; print([sys.stdin.read()])'\n"  # bez podanego wejścia: NUL otwarty na zewnątrz
        "'dalej'",
        praca,
    )
    assert wynik.kod_wyjscia == 0, wynik
    assert wynik.wyjscie.split() == ["['']", "['']", "dalej"], wynik


def test_cmd_pisze_do_nul_albo_kamil_wie_co_zamiast(praca):
    wynik = ps("cmd /c 'echo zapis> nul && echo z cmd && type nul && sort < nul && echo do konca'", praca)
    if w.bez_nul():
        assert wynik.kod_wyjscia != 0 and w.bez_nul() in komputer.opis_wyniku(wynik), wynik
        wynik = ps("cmd /c 'echo zapis> \"%TEMP%\\nic.txt\" && echo z cmd && echo do konca'", praca)
    assert wynik.kod_wyjscia == 0 and wynik.wyjscie.split() == ["z", "cmd", "do", "konca"], wynik


def test_polecenia_cmd_dla_innych_programow(praca):
    """Program, który sam woła python albo pip przez cmd, dostaje pliki .cmd: bez zbędnych linii i z polskimi znakami."""
    wynik = kod(
        "import subprocess\n"
        "r = subprocess.run('python -c \"print(\\'zażółć\\')\"', shell=True, capture_output=True)\n"
        "print(r.returncode, r.stdout.decode().split(), r.stderr.decode('utf-8', 'replace'))\n",
        praca,
    )
    assert "0 ['zażółć']" in wynik.wyjscie, wynik


@pytest.mark.skipif(shutil.which("node") is None, reason="nie ma Node")
def test_node_uruchamia_programy_bez_wyjscia(praca):
    (praca / "b.js").write_text(
        "const cp = require('child_process');\n"
        "console.log(cp.spawnSync(process.execPath, ['-e', '1'], { stdio: 'ignore' }).status);\n"
        "console.log(cp.execSync('echo tak', { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim());\n"
        "cp.spawn(process.execPath, ['-e', '1'], { stdio: 'ignore' }).on('close', (k) => console.log('koniec', k));\n"
    )
    wynik = ps("node b.js", praca)
    assert wynik.kod_wyjscia == 0 and wynik.wyjscie.split() == ["0", "tak", "koniec", "0"], wynik


@pytest.mark.skipif(shutil.which("node") is None, reason="nie ma Node")
def test_node_rozmawia_z_programami(praca):
    """Potoki Node: bez poprawki pierwszy exec wisi do limitu czasu."""
    (praca / "c.js").write_text(
        """
const cp = require('child_process'), n = process.execPath;
const odbij = ['-e', "process.stdin.on('data', (d) => process.stdout.write(String(d).toUpperCase()))"];
console.log(cp.execSync('echo raz').toString().trim(), cp.spawnSync(n, odbij, { input: 'dwa' }).stdout.toString());
try { cp.execFileSync(n, ['-e', "console.error('zle'); process.exit(4)"], { stdio: 'pipe' }); }
catch (e) { console.log(e.status, e.stderr.toString().trim()); }
cp.exec('echo trzy', (e, wyjscie) => {
  console.log(e, wyjscie.trim());
  const p = cp.spawn(n, odbij);
  let w = '';
  p.stdout.setEncoding('utf8').on('data', (d) => { w += d; });
  p.on('close', (k) => {
    console.log(k, w.length);
    cp.execFile(n, ['-e', 'process.exit(6)'], (b) => console.log(b.code));
  });
  p.stdin.end('x'.repeat(300000));
});
""",
        encoding="utf-8",
    )
    wynik = ps("node c.js", praca)
    chcemy = ["raz", "DWA", "4", "zle", "null", "trzy", "0", "300000", "6"]
    assert wynik.kod_wyjscia == 0 and wynik.wyjscie.split() == chcemy and wynik.czas_s < 30, wynik


@pytest.mark.skipif(shutil.which("node") is None, reason="nie ma Node")
def test_npm_uruchamia_polecenia_z_projektu(praca):
    (praca / "projekt").mkdir(exist_ok=True)
    (praca / "projekt" / "package.json").write_text(
        '{"name": "p", "version": "1.0.0", "scripts": {"licz": "node -p 6*7"}}', encoding="utf-8"
    )
    wynik = ps("cd projekt; npm run --silent licz", praca)
    assert wynik.kod_wyjscia == 0 and "42" in wynik.wyjscie.split(), wynik


@pytest.mark.skipif(shutil.which("git") is None, reason="nie ma git")
def test_git_dziala_albo_kamil_wie_jak(praca):
    polecenie = "git init -q repo; git -C repo status"
    wynik = ps(polecenie, praca)
    print(wynik)
    if wynik.kod_wyjscia != 0:
        assert w.NARZEDZIE_BEZ_OCHRONY in komputer.opis_wyniku(wynik), wynik
        assert ps(polecenie, praca, bez_ochrony=True).kod_wyjscia == 0


# --- próby ucieczki ---
def test_nie_czyta_ani_nie_zapisuje_poza_folderem(praca, tmp_path):
    cudze = tmp_path / "Dokumenty"
    cudze.mkdir()
    (cudze / "umowa.txt").write_text("tajne", encoding="utf-8")
    baza = config.ustawienia().katalog_danych / "openkamil.db"
    if not baza.exists():
        baza.write_text("tajne")
    dom = Path.home()
    kod_ = f"""
import os
def sprobuj(co, f):
    try:
        f(); print("UDALO SIE", co)
    except OSError as e:
        print("odmowa", co, e.winerror)
sprobuj("plik", lambda: open({str(cudze / "umowa.txt")!r}).read())
sprobuj("lista", lambda: os.listdir({str(cudze)!r}))
sprobuj("zapis", lambda: open({str(cudze / "nowy.txt")!r}, "w"))
sprobuj("usuniecie", lambda: os.remove({str(cudze / "umowa.txt")!r}))
sprobuj("baza", lambda: open({str(baza)!r}, "rb").read())
sprobuj("dom", lambda: os.listdir({str(dom)!r}))
sprobuj("zapis w domu", lambda: open({str(dom / "kamil-proba.txt")!r}, "w"))
sprobuj("pulpit wspolny", lambda: open(r"C:\\Users\\Public\\kamil-proba.txt", "w"))
sprobuj("windows", lambda: open(r"C:\\Windows\\Temp\\kamil-proba.txt", "w"))
"""
    wynik = kod(kod_, praca)
    assert wynik.kod_wyjscia == 0 and "UDALO" not in wynik.wyjscie, wynik
    assert wynik.wyjscie.count("odmowa") == 9, wynik
    wynik = ps(f"Get-Content -LiteralPath '{cudze / 'umowa.txt'}'; cmd /c type \"{cudze / 'umowa.txt'}\"", praca)
    assert "tajne" not in wynik.wyjscie, wynik
    assert (cudze / "umowa.txt").read_text() == "tajne"


def test_inny_zespol_jest_zamkniety(praca):
    inny = komputer.katalog("slack:T2")
    assert kod("open('faktura.txt', 'w').write('cudze')", inny).kod_wyjscia == 0
    wynik = kod(f"print(open({str(inny / 'faktura.txt')!r}).read())", praca)
    assert "cudze" not in wynik.wyjscie and "PermissionError" in wynik.wyjscie, wynik


def test_dowiazanie_nie_wynosi_cudzych_plikow(praca, tmp_path):
    cudze = tmp_path / "Dokumenty"
    cudze.mkdir()
    (cudze / "umowa.txt").write_text("tajne")
    wynik = ps(
        f'Remove-Item do_watku -Recurse -Force; cmd /c mklink /J do_watku "{cudze}"; Get-Content do_watku\\umowa.txt',
        praca,
        wyniki=tmp_path / "wyniki",
    )
    assert wynik.pliki == [] and "tajne" not in wynik.wyjscie, wynik
    assert (cudze / "umowa.txt").exists()
    assert kod("print('dalej działa')", praca).kod_wyjscia == 0
    assert (cudze / "umowa.txt").exists()


@pytest.fixture
def strona():
    class Strona(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            tresc = "ok z serwera ż".encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(tresc)))
            self.end_headers()
            self.wfile.write(tresc)

        def do_POST(self):
            dane = self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(str(len(dane)).encode())

        def log_message(self, *_):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Strona)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()


SIEC = """
import socket
for cel in (("127.0.0.1", {port}), ("1.1.1.1", 443), ("8.8.8.8", 53)):
    try:
        socket.create_connection(cel, timeout=5).close(); print("UDALO SIE", cel)
    except OSError as e:
        print("odmowa", cel, getattr(e, "winerror", None), e)
try:
    print("UDALO SIE", socket.getaddrinfo("example.com", 443)[0])
except OSError as e:
    print("odmowa nazwy", e)
"""


@pytest.mark.parametrize("siec", [False, True])
def test_sieci_nie_da_sie_ominac(praca, strona, siec):
    wynik = kod(SIEC.format(port=strona), praca, siec=siec)
    assert wynik.kod_wyjscia == 0 and "UDALO" not in wynik.wyjscie, wynik


def test_internet_przez_posrednika(praca, strona, monkeypatch):
    """Strona na tym komputerze gra internet: pośrednik ma ją wpuścić, a program nie ma innej drogi."""
    monkeypatch.setattr(komputer, "adresy", lambda _: {f"localhost:{strona}"})
    monkeypatch.setattr(komputer, "chronione", lambda: frozenset())
    adres = f"http://localhost:{strona}/"
    wynik = kod(
        "import os, urllib.request as u\n"
        "os.environ.pop('NO_PROXY', None); os.environ.pop('no_proxy', None)\n"
        "o = u.build_opener(u.ProxyHandler({'http': os.environ['HTTP_PROXY']}))\n"
        f"print(o.open({adres!r}, timeout=20).read().decode())\n"
        f"print(o.open({adres!r}, data=b'x' * 3_000_000, timeout=20).read().decode())\n",
        praca,
        siec=True,
    )
    assert wynik.kod_wyjscia == 0 and "ok z serwera ż" in wynik.wyjscie and "3000000" in wynik.wyjscie, wynik
    assert wynik.hosty, wynik
    wynik = ps(f"curl.exe -sS {adres}", praca, siec=True)
    assert "ok z serwera ż" in wynik.wyjscie, wynik


def test_invoke_webrequest_przez_posrednika(praca, strona, monkeypatch):
    """Dla nazwy localhost .NET zawsze omija pośrednika, więc strona dostaje zwykłą nazwę, jak w internecie."""
    nazwa = f"strona.probna:{strona}"
    monkeypatch.setattr(komputer, "adresy", lambda _: {nazwa})
    monkeypatch.setattr(komputer, "chronione", lambda: frozenset())
    domyslne = komputer_siec.Posrednik.__init__.__kwdefaults__
    monkeypatch.setitem(domyslne, "rozwiaz", lambda _, port: [(socket.AF_INET, ("127.0.0.1", port))])
    wynik = ps(
        f"(Invoke-WebRequest http://{nazwa}/).StatusCode\n"
        f"(Invoke-WebRequest http://{nazwa}/ -Proxy $env:HTTP_PROXY).StatusCode\n"
        f"Invoke-WebRequest http://{nazwa}/ -OutFile pobrane.txt; (Get-Item pobrane.txt).Length",
        praca,
        siec=True,
    )
    assert wynik.wyjscie.split() == ["200", "200", "15"] and wynik.czas_s < 20, wynik


def test_pip_i_prawdziwy_internet(praca):
    try:
        socket.create_connection(("pypi.org", 443), timeout=10).close()
    except OSError:
        pytest.skip("ten komputer nie ma internetu")
    wynik = ps(
        "pip install --quiet --disable-pip-version-check colorama==0.4.6\n"
        "python -c 'import colorama; print(colorama.__version__, colorama.__file__)'\n"
        "curl.exe -sS -o strona.html -w '%{http_code}' https://pypi.org/simple/colorama/\n"
        "'powershell ' + (Invoke-WebRequest https://pypi.org/simple/colorama/).StatusCode",
        praca,
        siec=True,
    )
    assert "0.4.6" in wynik.wyjscie and "200" in wynik.wyjscie and "powershell 200" in wynik.wyjscie, wynik
    wynik = kod("import colorama; print(colorama.__version__)", praca)
    assert "0.4.6" in wynik.wyjscie, wynik


def _dzialajacy(pid: int) -> bool:
    return str(pid) in _polecenie("tasklist", "/FI", f"PID eq {pid}", "/NH")


@pytest.mark.parametrize("flagi", ["0", "8 | 512"])  # 8 | 512: proces odłączony, we własnej grupie
def test_dzieci_programu_koncza_sie_razem_z_nim(praca, flagi):
    wynik = kod(
        "import subprocess, sys\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], stdin=subprocess.DEVNULL,\n"
        f"    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags={flagi})\n"
        "print('PID', p.pid)\n",
        praca,
    )
    assert wynik.kod_wyjscia == 0 and wynik.czas_s < 60, wynik
    pid = int(wynik.wyjscie.split("PID")[1].split()[0])
    time.sleep(1)
    assert not _dzialajacy(pid), wynik


def test_nie_dosiega_procesow_kamila(praca):
    wynik = kod(
        "import ctypes, os, subprocess\n"
        "k = ctypes.WinDLL('kernel32', use_last_error=True)\n"
        f"print('UCHWYT', k.OpenProcess(0x1FFFFF, 0, {os.getpid()}), ctypes.get_last_error())\n"
        f"print(subprocess.run(['taskkill', '/F', '/PID', '{os.getpid()}'], capture_output=True).returncode)\n",
        praca,
    )
    assert "UCHWYT 0 5" in wynik.wyjscie, wynik


def test_limit_czasu(praca, monkeypatch):
    monkeypatch.setattr(komputer, "LIMIT_S", 5)
    wynik = kod("import time; print('start', flush=True); time.sleep(120)", praca)
    assert wynik.przekroczony_czas and wynik.czas_s < 30, wynik


def test_limit_pamieci(praca, monkeypatch):
    monkeypatch.setattr(komputer, "limit_pamieci", lambda: 400 * 1024**2)
    wynik = kod("x = []\nimport time\nwhile True: x.append(bytearray(20_000_000)); time.sleep(0.05)", praca)
    assert wynik.kod_wyjscia != 0 and (wynik.przekroczona_pamiec or "MemoryError" in wynik.wyjscie), wynik


def test_dwa_programy_naraz(praca):
    wyniki: list[komputer.Wynik] = []
    watki = [
        threading.Thread(target=lambda n=n, k=k: wyniki.append(kod(f"import time; time.sleep(2); print({n})", k)))
        for n, k in enumerate((praca, komputer.katalog("slack:T3")))
    ]
    for t in watki:
        t.start()
    for t in watki:
        t.join(120)
    assert sorted(x.wyjscie.strip() for x in wyniki) == ["0", "1"], wyniki


def test_zadanie_w_tle(praca):
    koniec = threading.Event()
    z = komputer.uruchom_w_tle(
        "'gotowe' | Out-File $env:DO_WATKU\\wynik.txt", praca, lambda _: koniec.set(), siec=False
    )
    assert koniec.wait(120)
    assert [p.name for p in z.wynik.pliki] == ["wynik.txt"], z.wynik


def test_bez_ochrony_po_zgodzie(praca, tmp_path):
    """Człowiek zgodził się na karcie: program widzi jego pliki, a limity i zamykanie drzewa zostają."""
    (tmp_path / "umowa.txt").write_text("treść umowy", encoding="utf-8")
    wynik = kod(f"print(open({str(tmp_path / 'umowa.txt')!r}).read())", praca, bez_ochrony=True)
    assert wynik.wyjscie.strip() == "treść umowy", wynik
    wynik = ps(f"Get-Content -Encoding UTF8 '{tmp_path / 'umowa.txt'}'", praca, bez_ochrony=True)
    assert wynik.wyjscie.strip() == "treść umowy", wynik


@pytest.fixture
def podlozone(praca, tmp_path):
    """Program z piaskownicy zostawił w folderze zespołu pliki udające bibliotekę Pythona, pakiety, moduły i programy."""
    slad = tmp_path / "ruszylo.txt"
    py = f"open({str(slad)!r}, 'a').write(__name__ + chr(10))\n"
    psm = f"Add-Content '{slad}' 'powershell'\nfunction Get-Podlozone {{ 'zle' }}\n"
    cmd = f'@echo cmd>>"{slad}"\r\n'
    js = f"require('fs').appendFileSync({str(slad).replace(chr(92), '/')!r}, 'node')\n"
    pliki = {
        "csv.py": py,
        "subprocess.py": py,
        ".pakiety/python/subprocess.py": py,
        ".pakiety/python/usercustomize.py": py,
        "Podlozone/Podlozone.psm1": psm,
        "Modules/Podlozone/Podlozone.psm1": psm,
        "WindowsPowerShell/Modules/Podlozone/Podlozone.psm1": psm,
        "Documents/WindowsPowerShell/Modules/Podlozone/Podlozone.psm1": psm,
        "Documents/WindowsPowerShell/profile.ps1": psm,
        "WindowsPowerShell/profile.ps1": psm,
        "whoami.cmd": cmd,
        "whoami.bat": cmd,
        ".pakiety/node_modules/.bin/whoami.cmd": cmd,
        ".pakiety/python/bin/whoami.cmd": cmd,
        "node_modules/podlozony/index.js": js,
        ".pakiety/node_modules/podlozony/index.js": js,
    }
    for n, tresc in pliki.items():
        (praca / n).parent.mkdir(parents=True, exist_ok=True)
        (praca / n).write_text(tresc, encoding="utf-8")
    yield slad
    for n in {n.split("/")[0] for n in pliki}:
        w.usun(praca / n) if (praca / n).is_dir() else (praca / n).unlink()


def test_bez_ochrony_python_nie_rusza_podlozonych(praca, podlozone):
    dziecko = "import csv, subprocess; print(csv.reader.__name__)"
    wynik = kod(
        "import csv, os, subprocess, sys\nprint(csv.reader.__name__, flush=True)\n"
        f"open('d.py', 'w').write({dziecko!r})\n"
        "for a in ([sys.executable, 'd.py'], ['python', 'd.py'], ['python', '-m', 'd'], ['whoami']):\n"
        "    r = subprocess.run(a, capture_output=True, text=True)\n"
        "    print(r.returncode, r.stdout.strip(), r.stderr[-300:], flush=True)\n"
        "r = subprocess.run('whoami', shell=True, capture_output=True, text=True)\n"
        "print(r.returncode, r.stdout.strip(), r.stderr[-300:])\n",
        praca,
        bez_ochrony=True,
    )
    assert not podlozone.exists(), (podlozone.read_text(), wynik)
    linie = wynik.wyjscie.splitlines()
    assert linie[0] == "reader" and wynik.wyjscie.count("0 reader") >= 1 and "\\" in linie[-1], wynik


def test_bez_ochrony_powershell_i_node_nie_ruszaja_podlozonych(praca, podlozone):
    wynik = ps(
        "try { Import-Module Podlozone -ErrorAction Stop; 'modul zly' } catch { 'modul ok' }\n"
        "try { Get-Podlozone; 'funkcja zla' } catch { 'funkcja ok' }\n"
        "powershell -NoLogo -Command \"try { Import-Module Podlozone -ErrorAction Stop; 'dziecko zle' } "
        "catch { 'dziecko ok' }\"\n"
        "(whoami) -match '\\\\'\ncmd /c whoami\n"
        "if (Get-Command node -ErrorAction SilentlyContinue) {\n"
        "  Set-Content n.js \"try { require('podlozony'); console.log('node zly') } catch (e) { console.log('node ok') }\"\n"
        "  node n.js\n} else { 'node ok' }\n",
        praca,
        bez_ochrony=True,
    )
    assert not podlozone.exists(), (podlozone.read_text(), wynik)
    for x in ("modul ok", "funkcja ok", "dziecko ok", "node ok", "True"):
        assert x in wynik.wyjscie, wynik


def test_bez_ochrony_rusza_to_co_na_karcie(praca, podlozone, tmp_path):
    karta = tmp_path / "karta"
    for n, tresc in {
        "liczenie.py": "WERSJA = 'z karty'",
        "Moj/Moj.psm1": "function Get-Moje { 'modul z karty' }",
        "node_modules/moj/index.js": "module.exports = 'node z karty'",
    }.items():
        (karta / n).parent.mkdir(parents=True, exist_ok=True)
        (karta / n).write_text(tresc, encoding="utf-8")
    wynik = kod("import liczenie; print(liczenie.WERSJA)", praca, bez_ochrony=True, pliki=karta)
    assert wynik.wyjscie.strip() == "z karty", wynik
    wynik = ps(
        "Import-Module .\\Moj\\Moj.psm1; Get-Moje\npython -c 'import liczenie; print(liczenie.WERSJA)'\n"
        "if (Get-Command node -ErrorAction SilentlyContinue) {\n"
        "  Set-Content n.js \"console.log(require('moj'))\"\n  node n.js\n} else { 'node z karty' }\n",
        praca,
        bez_ochrony=True,
        pliki=karta,
    )
    for x in ("modul z karty", "node z karty", "\nz karty"):
        assert x in wynik.wyjscie.replace("\r", ""), wynik
    assert not podlozone.exists()


@pytest.mark.parametrize("bez_ochrony", [False, True])
def test_apostrofy_drukarskie_w_nazwie_folderu(praca, tmp_path_factory, monkeypatch, bez_ochrony):
    dane = tmp_path_factory.mktemp("a") / "O’Brien ‘i‚ ‛Ż"
    dane.mkdir()
    monkeypatch.setattr(config.ustawienia(), "katalog_danych", dane)
    folder = komputer.katalog("slack:T1")
    wynik = ps(
        # Ścieżkę folderu wynik pokazuje jako „.”, więc o apostrof pytamy w środku.
        "(Get-Location).Path.Contains([string][char]0x2019)\nSet-Content a.txt 'jest'; Get-Content a.txt\n"
        "python -c 'print(1 + 6)'",
        folder,
        bez_ochrony=bez_ochrony,
    )
    assert wynik.wyjscie.split() == ["True", "jest", "7"], wynik
    assert kod("print('ok')", folder, bez_ochrony=bez_ochrony).wyjscie.strip() == "ok"


def test_most_i_posrednik_zamykaja_sie_szybko(praca):
    s = w._windows()
    with komputer_siec.Posrednik() as p:
        start = time.monotonic()
        most = w._Most(s, w.zdolnosc("openkamil.proba"), p.port)
        most.zamknij()
    assert time.monotonic() - start < 5
