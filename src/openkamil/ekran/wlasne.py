"""Okna samego OpenKamil: tu klika i pisze tylko człowiek.

W tych oknach człowiek zatwierdza działania Kamila, daje mu dostępy i paruje urządzenia. Gdyby Kamil mógł nacisnąć coś w
nich sam, cudzy mail albo strona mogłyby go namówić do zatwierdzenia własnego kroku. Dlatego nie patrzymy na napisy na
przyciskach, tylko na to, czyje jest okno, i pytamy o to tuż przed każdym ruchem (mac.py, mac_okna.py, windows.py).
Czytać, robić zrzuty, przesuwać i chować te okna wolno.
"""

from __future__ import annotations

import os
from pathlib import PureWindowsPath

from openkamil.pamiec import BladPamieci

PAKIETY = "com.openkamil."  # także druga kopia aplikacji na tym komputerze: tam zgody daje ten sam człowiek


def aplikacja() -> int | None:
    """Proces aplikacji, która uruchomiła Kamila i do której należą jej okna. None: Kamil działa bez aplikacji."""
    return os.getppid() if os.environ.get("OPENKAMIL_PILNUJ_RODZICA") == "1" else None


def moje(pid: int | None, pakiet: str = "") -> bool:
    return pid is not None and (pid == aplikacja() or pakiet.startswith(PAKIETY))


def nasz_program(exe: str) -> bool:
    """Windows nie ma identyfikatora pakietu: drugą kopię aplikacji poznajemy po nazwie pliku programu."""
    nazwa = PureWindowsPath(exe).name.lower()
    return nazwa == "openkamil.exe" or nazwa.startswith("openkamil ")


def odmow() -> None:
    raise BladPamieci(
        "to okno OpenKamil. W nim klika i pisze tylko człowiek, bo tu zatwierdza Twoje kroki i daje dostępy, więc nic "
        "nie nacisnąłem. Zgodę, ustawienie albo połączenie, którego potrzebujesz, załatw swoim narzędziem (karta sama "
        "trafi do człowieka) albo napisz mu, co ma kliknąć. Gdy chodziło o inny program, a to okno go zasłania, podaj "
        "aplikacja albo przesuń je przez ekran_okno."
    )
