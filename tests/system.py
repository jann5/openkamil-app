"""To samo sprawdzenie na każdym systemie: kto czyta plik, czy proces żyje, z jakim środowiskiem go uruchomić."""

import ctypes
import os
import stat
import subprocess
from pathlib import Path

NA_WINDOWS = os.name == "nt"  # nie `sys.platform`: testy podstawiają w nim inny system
BIURKO = "Pulpit" if NA_WINDOWS else "Biurko"
# Narzędzie, którym Kamil uruchamia polecenia na komputerze człowieka, i to samo usunięcie w jego powłoce.
POLECENIE = "windows_polecenie" if NA_WINDOWS else "mac_polecenie"
USUN_STARE_FAKTURY = (
    r"Remove-Item ~\Documents\stare-faktury -Recurse -Force" if NA_WINDOWS else "rm -rf ~/Documents/stare-faktury"
)
TYLKO_POWLOKA_MACA = "polecenia powłoki Maca, narzędzia mac_* na Windowsie nie ma; to samo dla PowerShella sprawdza test_bez_pytan_windows"


def po(bash: str, powershell: str) -> str:
    """To samo polecenie w powłoce, w której działa tu Kamil: bash na Macu i Linuksie, Windows PowerShell na Windowsie."""
    return powershell if NA_WINDOWS else bash


def tresc(plik: Path) -> str:
    """Tekst z pliku od polecenia. Windows PowerShell przy `>` zawsze stawia na początku znacznik UTF-8."""
    return Path(plik).read_text(encoding="utf-8-sig")


def dom_czlowieka(monkeypatch, dom: Path) -> Path:
    """Folder domowy człowieka na czas testu. Mac i Linux biorą go z HOME, Windows z USERPROFILE.

    Pulpit, Dokumenty i Pobrane Windows podaje osobno, więc bez ostatniego wiersza pokazałby te prawdziwe."""
    from openkamil import dysk_windows

    monkeypatch.setenv("HOME", str(dom))
    monkeypatch.setenv("USERPROFILE", str(dom))
    monkeypatch.setattr(dysk_windows, "znany_folder", lambda _n: None)
    return dom


def stare_pliki(monkeypatch) -> None:
    """Wszystko, co kasuje polecenie z testu, leżało na komputerze przed zadaniem, choć tych plików tu nie ma.

    Mac i Windows poznają własne rzeczy zadania inaczej, a ocena obu poleceń działa na każdym systemie, więc podmieniamy
    oba sprawdzenia. Że to działa, pilnuje test_skutek_windows.py."""
    from openkamil.ekran import skutek_polecenia, wlasne_windows

    monkeypatch.setattr(skutek_polecenia, "_z_tego_zadania", lambda _rzecz, _od: False)
    monkeypatch.setattr(wlasne_windows, "z_tego_zadania", lambda _rzecz, _od: False)


def tylko_wlasciciel(sciezka: Path, prawa: int | None = None) -> None:
    """Mac i Linux: prawa 0600 pliku i 0700 folderu (albo podane). Windows: żadne inne konto ani grupa nie ma dostępu.

    Na Windowsie pilnuje tego folder danych (`prawa_windows.tylko_to_konto`), a plik w środku dziedziczy."""
    if NA_WINDOWS:
        from openkamil import prawa_windows

        obcy = prawa_windows.obcy(Path(sciezka))
        assert not obcy, (str(sciezka), obcy, prawa_windows.zapis(Path(sciezka)))
        return
    s = Path(sciezka).stat()
    ma, chce = stat.S_IMODE(s.st_mode), prawa or (0o700 if stat.S_ISDIR(s.st_mode) else 0o600)
    assert ma == chce, f"{sciezka}: {ma:o} zamiast {chce:o}"


def dziala(pid: int) -> bool:
    """Czy proces jeszcze jest. Na Windowsie `os.kill(pid, 0)` nie pyta, tylko wysyła Ctrl+C.

    Zakończony proces zostaje tam widoczny, dopóki ktoś trzyma do niego uchwyt, więc pytamy, czy się skończył."""
    if NA_WINDOWS:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype, k.OpenProcess.argtypes = (
            ctypes.c_void_p,
            (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32),
        )
        k.WaitForSingleObject.restype, k.WaitForSingleObject.argtypes = (
            ctypes.c_uint32,
            (ctypes.c_void_p, ctypes.c_uint32),
        )
        k.CloseHandle.argtypes = (ctypes.c_void_p,)
        p = k.OpenProcess(0x100000, 0, pid)  # SYNCHRONIZE
        if not p:
            return ctypes.get_last_error() == 5  # brak dostępu: jest, ale cudzy
        try:
            return k.WaitForSingleObject(p, 0) == 0x102  # WAIT_TIMEOUT: jeszcze się nie skończył
        finally:
            k.CloseHandle(p)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def z_potomnymi(pid: int) -> list[int]:
    """Ten proces i wszystko, co uruchomił. Program na Windowsie bywa skryptem, a pracuje dopiero jego dziecko."""
    if NA_WINDOWS:
        from openkamil import procesy

        rodzice = procesy._windows().rodzice()
    else:
        ps = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=True)  # noqa: S607
        rodzice = dict(tuple(map(int, x.split())) for x in ps.stdout.splitlines())
    wynik = [pid]
    for p in wynik:
        wynik += [d for d, r in rodzice.items() if r == p and d not in wynik]
    return wynik


def srodowisko(dom: Path, **zmienne: str) -> dict[str, str]:
    """Czyste środowisko dla osobnego procesu: własny folder domowy i żadnych programów człowieka w PATH.

    Windows bez kilku swoich zmiennych nie daje programowi nawet sieci (WinError 10106)."""
    if not NA_WINDOWS:
        return {"HOME": str(dom), "PATH": "/usr/bin:/bin", **zmienne}
    system = {
        k: v for k in ("SYSTEMROOT", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "TEMP", "TMP") if (v := os.environ.get(k))
    }
    return {
        **system,
        "PATH": str(Path(system["SYSTEMROOT"]) / "System32"),
        "PYTHONUTF8": "1",  # tak samo działa spakowana aplikacja
        "USERPROFILE": str(dom),
        "APPDATA": str(dom / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(dom / "AppData" / "Local"),
        **zmienne,
    }
