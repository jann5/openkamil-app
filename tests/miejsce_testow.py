"""Jedno miejsce na pliki tymczasowe przebiegu testów, kasowane na końcu.

Bez tego każdy przebieg zostawiał po sobie foldery w katalogu tymczasowym systemu (`kamil-test-…`, bazy z `tmp_path`),
a przerwany zostawiał wszystko: po kilku dniach robiło się z tego parę gigabajtów. Cały przebieg pracuje więc
w `okt-<pid>-…`. Znika on po testach, a po przebiegu ubitym (brak pamięci, kill) sprząta następny, bo po numerze widzi,
że tamtego procesu już nie ma. Cudzych folderów nie rusza: poznaje tylko tę nazwę.

OPENKAMIL_ZOSTAW_PLIKI_TESTOW=1 wyłącza to na jeden przebieg, gdy po teście trzeba obejrzeć jego pliki.
`tmp_path` zdanego testu pytest kasuje od razu (pyproject.toml), więc żeby obejrzeć także ten folder, dodaj jeszcze
`-o tmp_path_retention_policy=all`. Po nieudanym teście folder zostaje do końca przebiegu.
"""

import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path

# Krótko, bo ścieżka gniazda uniksowego ma na Macu najwyżej 104 znaki.
NAZWA = re.compile(r"okt-(\d+)-[A-Za-z0-9_]+")
ZOSTAW = "OPENKAMIL_ZOSTAW_PLIKI_TESTOW"
ZMIENNE = ("TMPDIR", "TEMP", "TMP")


def zyje(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        jadro = ctypes.windll.kernel32
        uchwyt = jadro.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not uchwyt:
            return jadro.GetLastError() == 5  # odmowa dostępu: proces jest, tylko nie nasz
        kod = ctypes.c_ulong()
        jadro.GetExitCodeProcess(uchwyt, ctypes.byref(kod))
        jadro.CloseHandle(uchwyt)
        return kod.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def usun(folder: Path) -> None:
    """Kasuje też to, czemu test odebrał prawa. Czego się nie da, zostaje następnemu przebiegowi."""
    shutil.rmtree(folder, ignore_errors=True)
    if not folder.exists():
        return
    for katalog, podkatalogi, _ in os.walk(folder):
        for p in (Path(katalog), *(Path(katalog, x) for x in podkatalogi)):
            try:
                if not p.is_symlink():
                    p.chmod(stat.S_IRWXU)
            except OSError:
                continue
    shutil.rmtree(folder, ignore_errors=True)


def posprzataj_stare(gdzie: Path) -> list[str]:
    """Foldery przebiegów, których proces już nie działa."""
    usuniete = []
    for p in sorted(gdzie.iterdir()):
        m = NAZWA.fullmatch(p.name)
        try:
            nasz = m and stat.S_ISDIR(p.lstat().st_mode) and (os.name == "nt" or p.lstat().st_uid == os.getuid())
        except OSError:  # znikł w międzyczasie
            continue
        if nasz and not zyje(int(m[1])):
            usun(p)
            usuniete.append(p.name)
    return usuniete


class Miejsce:
    """Folder tego przebiegu: testy, ich podprocesy i `tmp_path` piszą tylko w nim."""

    def __init__(self) -> None:
        gdzie = Path(tempfile.gettempdir())
        posprzataj_stare(gdzie)
        self.pid = os.getpid()
        self.folder = Path(tempfile.mkdtemp(prefix=f"okt-{self.pid}-", dir=gdzie))
        self._przedtem = (tempfile.tempdir, {z: os.environ.get(z) for z in ZMIENNE})
        tempfile.tempdir = str(self.folder)
        for z in ZMIENNE:
            os.environ[z] = str(self.folder)

    def koniec(self) -> None:
        if os.getpid() != self.pid:  # proces odgałęziony przez test
            return
        tempfile.tempdir, zmienne = self._przedtem
        for z, bylo in zmienne.items():
            if bylo is None:
                os.environ.pop(z, None)
            else:
                os.environ[z] = bylo
        for _ in range(3):  # podproces ostatniego testu może jeszcze dopisywać
            usun(self.folder)
            if not self.folder.exists():
                return
            time.sleep(0.2)
