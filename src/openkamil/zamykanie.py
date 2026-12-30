"""Koniec Kamila na Windowsie: najpierw dokończony zapis, potem sprzątanie po sobie, a okna człowieka zostają.

Windows nie ma sygnału „skończ, proszę”, więc prośbą jest jedna z trzech rzeczy:
- aplikacja zamyka wejście (stdin) Kamila: człowiek zamknął OpenKamil albo zaczyna się aktualizacja;
- aplikacja zniknęła, np. po awarii (`_pilnuj_rodzica` w `__main__`);
- system się wyłącza albo człowiek się wylogowuje: mówi o tym komunikat do ukrytego okna.

Potem serwer nie przyjmuje nowych zapytań i kończy zaczęte, ale najwyżej `ZAPIS_S`. Na końcu znikają programy Kamila
(`procesy.zakoncz_swoje`) i on sam. Aplikacja czeka trochę dłużej (desktop/windows.js) i dopiero wtedy kończy go siłą.
Na Macu i Linuksie nic z tego nie działa: tam jest SIGTERM.
"""

import ctypes
import logging
import os
import stat
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import uvicorn

from openkamil import procesy

log = logging.getLogger(__name__)

ODPOWIEDZI_S = 2  # tyle uvicorn czeka na zaczęte odpowiedzi, zanim je przerwie
ZAPIS_S = 3.0  # tyle razem mają odpowiedzi i zapisy w wątkach; ZAPIS_MS w desktop/windows.js musi być większe

_prosba = threading.Event()
_po_serwerze = threading.Event()
_serwer: uvicorn.Server | None = None
_przy_koncu: Callable[[], None] | None = None


def popros() -> None:
    """Kamil ma skończyć. Można wołać wiele razy i z każdego wątku."""
    _prosba.set()


def _dokoncz() -> None:
    _prosba.wait()
    koniec = time.monotonic() + ZAPIS_S
    if _przy_koncu is not None:
        try:
            _przy_koncu()
        except Exception:  # noqa: BLE001 - zamykanie idzie dalej
            log.warning("nie udało się przygotować zamknięcia", exc_info=True)
    while not _po_serwerze.wait(0.05) and time.monotonic() < koniec:
        if _serwer is not None:  # przy starcie jeszcze go nie ma
            _serwer.should_exit = True
    try:
        procesy.zakoncz_swoje()
    finally:
        os._exit(0)  # zwykłe wyjście czekałoby na wątki, które pracują bez końca


def _przejmij_wejscie() -> int | None:
    """Osobny numer dla potoku od aplikacji. Zwykłym wejściem staje się pustka: program uruchomiony przez Kamila
    dostałby inaczej ten sam potok i na Windowsie zawisłby na nim przy starcie."""
    try:
        if not stat.S_ISFIFO(os.fstat(0).st_mode):
            return None  # uruchomiony ręcznie albo bez wejścia
    except OSError:
        return None
    potok = os.dup(0)
    pustka = os.open(os.devnull, os.O_RDONLY)
    os.dup2(pustka, 0)
    os.close(pustka)
    if sys.platform == "win32":
        import msvcrt

        ctypes.WinDLL("kernel32").SetStdHandle(ctypes.c_uint32(-10), ctypes.c_void_p(msvcrt.get_osfhandle(0)))
    return potok


def _czytaj(potok: int) -> None:
    try:
        while os.read(potok, 64):
            pass
    except OSError:
        pass
    popros()


_KONIEC_SESJI = 0x0016  # WM_ENDSESSION


def _okno_systemu() -> None:
    """Ukryte okno, bo program bez okien Windows przy wyłączaniu i wylogowaniu kończy bez uprzedzenia."""
    u, d, c = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
    user, jadro = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")  # type: ignore[attr-defined]
    procedura = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, u, d, ctypes.c_size_t, ctypes.c_ssize_t)  # type: ignore[attr-defined]

    class Klasa(ctypes.Structure):  # WNDCLASSW
        _fields_ = [
            ("styl", d),
            ("procedura", procedura),
            ("dodatek_klasy", c),
            ("dodatek_okna", c),
            ("program", u),
            ("ikona", u),
            ("kursor", u),
            ("tlo", u),
            ("menu", ctypes.c_wchar_p),
            ("nazwa", ctypes.c_wchar_p),
        ]

    user.DefWindowProcW.restype = ctypes.c_ssize_t
    user.DefWindowProcW.argtypes = (u, d, ctypes.c_size_t, ctypes.c_ssize_t)
    user.CreateWindowExW.restype = u
    user.CreateWindowExW.argtypes = (d, ctypes.c_wchar_p, ctypes.c_wchar_p, d, c, c, c, c, u, u, u, u)
    user.GetMessageW.argtypes = (u, u, d, d)
    user.DispatchMessageW.argtypes = (u,)
    jadro.GetModuleHandleW.restype, jadro.GetModuleHandleW.argtypes = u, (ctypes.c_wchar_p,)

    @procedura
    def obsluga(okno: Any, co: int, w: int, x: int) -> int:
        if co == _KONIEC_SESJI and w:
            popros()
            time.sleep(ZAPIS_S + 1)  # powrót stąd to zgoda na natychmiastowy koniec; `_dokoncz` skończy wcześniej
            return 0
        return user.DefWindowProcW(okno, co, w, x)

    klasa = Klasa(procedura=obsluga, program=jadro.GetModuleHandleW(None), nazwa="OpenKamilSerwer")
    user.RegisterClassW(ctypes.byref(klasa))
    if not user.CreateWindowExW(0, "OpenKamilSerwer", "OpenKamil", 0, 0, 0, 0, 0, None, None, klasa.program, None):
        return
    jadro.SetProcessShutdownParameters(0x200, 0)  # zwykłe programy mają 0x280: Kamil kończy po swojej aplikacji
    komunikat = ctypes.create_string_buffer(64)  # MSG
    while user.GetMessageW(komunikat, None, 0, 0) > 0:
        user.DispatchMessageW(komunikat)


def wlacz() -> None:
    """Na początku serwera, zanim uruchomi on jakikolwiek program."""
    potok = _przejmij_wejscie()
    watki: list[tuple[Any, tuple]] = [(_dokoncz, ())]
    if potok is not None:
        watki.append((_czytaj, (potok,)))
    if sys.platform == "win32":
        watki.append((_okno_systemu, ()))
    for f, argumenty in watki:
        threading.Thread(target=f, args=argumenty, name=f"zamykanie{f.__name__}", daemon=True).start()


def uruchom(api: Any, *, przy_koncu: Callable[[], None] | None = None, **ustawienia: Any) -> None:
    """To samo co `uvicorn.run`, ale serwer kończy pracę po `popros()`. `przy_koncu` rusza zaraz po prośbie: zwalnia
    odpowiedzi, które czekają na coś nowego."""
    global _serwer, _przy_koncu
    _przy_koncu = przy_koncu
    _serwer = uvicorn.Server(uvicorn.Config(api, timeout_graceful_shutdown=ODPOWIEDZI_S, **ustawienia))
    try:
        _serwer.run()
    except KeyboardInterrupt:
        pass
    _po_serwerze.set()
    if _prosba.is_set():
        time.sleep(ZAPIS_S + 1)  # resztę robi `_dokoncz`, które kończy cały proces
    if not _serwer.started:
        sys.exit(3)  # jak uvicorn.run
