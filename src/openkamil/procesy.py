"""Program razem ze wszystkim, co sam uruchomił: start jako jedna całość i zamknięcie jednym poleceniem.

- `uruchom(argv, **popen)`: jak `subprocess.Popen`, ale program i jego przyszłe dzieci tworzą jedną grupę;
- `wykonaj(argv, czas_s, **popen)`: jak `subprocess.run` z przechwyconym wyjściem; po czasie zamyka całą grupę;
- `zakoncz(proc_albo_pid, twardo=True)`: zamyka całą grupę; brak procesu nie jest błędem;
- `zakoncz_bez_okien(pid)`: zamyka program i jego dzieci, ale nie okna, które otworzył człowiekowi (przeglądarka);
- `zakoncz_swoje()`: Kamil sam się zamyka, więc jego programy też, a okna człowieka zostają (Windows);
- `zwolnij(proc)`: program skończył sam, a to, co otworzył człowiekowi (np. Word), ma zostać;
- `opcje()`: te same ustawienia dla `subprocess`, gdy grupa nie jest potrzebna;
- `pidy(pid)` i `pamiec(pid)`: co działa w grupie i ile zajmuje (tylko Windows, bo Mac i Linux liczy pamiec_procesow).

macOS i Linux: osobna sesja i sygnał do grupy procesów. Windows nie ma ani sygnałów, ani grup, które da się zamknąć
z zewnątrz. Zamiast nich jest obiekt zadania (Job Object): program wchodzi do niego, zanim ruszy, więc nie ucieknie
z niego żadne dziecko, a gdy zniknie Kamil, system sam zamknie wszystko, co było w środku. Gdy zadania nie da się
utworzyć, zostaje `taskkill /T`, które idzie po drzewie procesów.
"""

from __future__ import annotations

import atexit
import ctypes
import ntpath
import os
import signal
import subprocess  # noqa: S404 - argv podaje wywołujący, bez powłoki
import sys
import threading
from typing import Any

NA_WINDOWS = sys.platform == "win32"

# Stałe Windowsa zapisane wprost: moduł subprocess ma je tylko na Windowsie, a testy udają go na innych systemach.
_NOWA_GRUPA = 0x00000200
_BEZ_KONSOLI = 0x08000000
_WSTRZYMANY = 0x00000004


def opcje() -> dict[str, Any]:
    """Argumenty `Popen` i `run`: własna grupa procesów, a na Windowsie także bez migającego okna konsoli."""
    if NA_WINDOWS:
        return {"creationflags": _NOWA_GRUPA | _BEZ_KONSOLI}
    return {"start_new_session": True}


class _Podstawowe(ctypes.Structure):
    """JOBOBJECT_BASIC_LIMIT_INFORMATION."""

    _fields_ = [
        ("czas_procesu", ctypes.c_int64),
        ("czas_zadania", ctypes.c_int64),
        ("co", ctypes.c_uint32),
        ("min_pamieci", ctypes.c_size_t),
        ("max_pamieci", ctypes.c_size_t),
        ("ile_procesow", ctypes.c_uint32),
        ("procesory", ctypes.c_size_t),
        ("priorytet", ctypes.c_uint32),
        ("kolejnosc", ctypes.c_uint32),
    ]


class _Rozszerzone(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION."""

    _fields_ = [
        ("podstawowe", _Podstawowe),
        ("operacje", ctypes.c_uint64 * 6),
        ("pamiec_procesu", ctypes.c_size_t),
        ("pamiec_zadania", ctypes.c_size_t),
        ("szczyt_procesu", ctypes.c_size_t),
        ("szczyt_zadania", ctypes.c_size_t),
    ]


class _Pamiec(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS_EX."""

    _fields_ = [
        ("rozmiar", ctypes.c_uint32),
        ("bledy_stron", ctypes.c_uint32),
        *((n, ctypes.c_size_t) for n in ("szczyt", "teraz", "a", "b", "c", "d", "plik", "szczyt_pliku", "wlasna")),
    ]


class _Proces(ctypes.Structure):
    """PROCESSENTRY32W."""

    _fields_ = [
        ("rozmiar", ctypes.c_uint32),
        ("uzyc", ctypes.c_uint32),
        ("pid", ctypes.c_uint32),
        ("sterta", ctypes.c_size_t),
        ("modul", ctypes.c_uint32),
        ("watki", ctypes.c_uint32),
        ("rodzic", ctypes.c_uint32),
        ("priorytet", ctypes.c_int32),
        ("flagi", ctypes.c_uint32),
        ("nazwa", ctypes.c_uint16 * 260),
    ]


_ZAMKNIJ_Z_KAMILEM = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
_LIMIT_PAMIECI = 0x0200  # JOB_OBJECT_LIMIT_JOB_MEMORY
_LISTA_PROCESOW, _LIMITY = 3, 9  # JobObjectBasicProcessIdList, JobObjectExtendedLimitInformation


class _System:
    """Wywołania Windowsa. Jedno miejsce, więc testy na innym systemie podstawiają cały obiekt."""

    def __init__(self) -> None:
        u, d, c = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int
        k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        nt = ctypes.WinDLL("ntdll")  # type: ignore[attr-defined]
        for f, wynik, argumenty in (
            (k.CreateJobObjectW, u, (u, u)),
            (k.SetInformationJobObject, c, (u, c, u, d)),
            (k.QueryInformationJobObject, c, (u, c, u, d, u)),
            (k.AssignProcessToJobObject, c, (u, u)),
            (k.TerminateJobObject, c, (u, d)),
            (k.CloseHandle, c, (u,)),
            (k.OpenProcess, u, (d, c, d)),
            (k.K32GetProcessMemoryInfo, c, (u, u, d)),
            (k.CreateToolhelp32Snapshot, u, (d, d)),
            (k.Process32FirstW, c, (u, u)),
            (k.Process32NextW, c, (u, u)),
            (k.QueryFullProcessImageNameW, c, (u, d, ctypes.c_wchar_p, u)),
            (k.GetProcessTimes, c, (u, u, u, u, u)),
            (nt.NtResumeProcess, ctypes.c_long, (u,)),
            (nt.NtQueryInformationProcess, ctypes.c_long, (u, c, u, d, u)),
        ):
            f.restype, f.argtypes = wynik, argumenty
        self.k, self.nt = k, nt

    def _blad(self) -> OSError:
        return ctypes.WinError(ctypes.get_last_error())  # type: ignore[attr-defined]

    def zadanie(self, pamiec: int | None) -> int:
        z = self.k.CreateJobObjectW(None, None)
        if not z:
            raise self._blad()
        if not self._limity(z, _ZAMKNIJ_Z_KAMILEM | (_LIMIT_PAMIECI if pamiec else 0), pamiec or 0):
            blad = self._blad()
            self.zamknij(z)
            raise blad
        return z

    def _limity(self, zadanie: int, co: int, pamiec: int = 0) -> bool:
        limity = _Rozszerzone()
        limity.podstawowe.co, limity.pamiec_zadania = co, pamiec
        return bool(self.k.SetInformationJobObject(zadanie, _LIMITY, ctypes.byref(limity), ctypes.sizeof(limity)))

    def przypisz(self, zadanie: int, proces: int) -> None:
        if not self.k.AssignProcessToJobObject(zadanie, proces):
            raise self._blad()

    def wznow(self, proces: int) -> bool:
        return self.nt.NtResumeProcess(proces) >= 0

    def zakoncz(self, zadanie: int) -> bool:
        return bool(self.k.TerminateJobObject(zadanie, 1))

    def zamknij(self, uchwyt: int) -> None:
        self.k.CloseHandle(uchwyt)

    def zwolnij(self, zadanie: int) -> None:
        """Oddaje zadanie tak, żeby programy, które w nim zostały, działały dalej."""
        if self._limity(zadanie, 0):
            self.zamknij(zadanie)

    def pidy(self, zadanie: int) -> list[int] | None:
        """None: Windows nie odpowiedział, więc nie wiadomo, czy coś jeszcze działa."""
        for miejsc in (64, 1024, 16384):

            class Lista(ctypes.Structure):
                _fields_ = [
                    ("wszystkich", ctypes.c_uint32),
                    ("na_liscie", ctypes.c_uint32),
                    ("pid", ctypes.c_size_t * miejsc),
                ]

            lista = Lista()
            wyszlo = self.k.QueryInformationJobObject(
                zadanie, _LISTA_PROCESOW, ctypes.byref(lista), ctypes.sizeof(lista), None
            )
            if wyszlo and lista.na_liscie >= lista.wszystkich:
                return list(lista.pid[: lista.na_liscie])
        return None

    def szczyt(self, zadanie: int) -> int:
        limity = _Rozszerzone()
        self.k.QueryInformationJobObject(zadanie, _LIMITY, ctypes.byref(limity), ctypes.sizeof(limity), None)
        return int(limity.szczyt_zadania)

    def pamiec(self, pid: int) -> int:
        """Pamięć tylko tego procesu, także ta odłożona do pliku wymiany."""
        p = self.k.OpenProcess(0x1000, 0, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not p:
            return 0
        try:
            m = _Pamiec(rozmiar=ctypes.sizeof(_Pamiec))
            return int(m.wlasna) if self.k.K32GetProcessMemoryInfo(p, ctypes.byref(m), m.rozmiar) else 0
        finally:
            self.zamknij(p)

    def rodzice(self) -> dict[int, int]:
        """pid -> pid programu, który go uruchomił, dla wszystkich działających programów."""
        migawka = self.k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
        if migawka in (None, ctypes.c_void_p(-1).value):
            return {}
        wynik: dict[int, int] = {}
        try:
            wpis = _Proces(rozmiar=ctypes.sizeof(_Proces))
            jest = self.k.Process32FirstW(migawka, ctypes.byref(wpis))
            while jest:
                wynik[wpis.pid] = wpis.rodzic
                jest = self.k.Process32NextW(migawka, ctypes.byref(wpis))
        finally:
            self.zamknij(migawka)
        return wynik

    def plik(self, pid: int) -> str | None:
        """Plik, z którego działa program. None: już nie działa albo należy do innego konta."""
        p = self.k.OpenProcess(0x1000, 0, pid)
        if not p:
            return None
        try:
            bufor, ile = ctypes.create_unicode_buffer(32768), ctypes.c_uint32(32768)
            return bufor.value if self.k.QueryFullProcessImageNameW(p, 0, bufor, ctypes.byref(ile)) else None
        finally:
            self.zamknij(p)

    def start(self, pid: int) -> int:
        """Kiedy ruszył (jednostki Windowsa). 0: nie wiadomo."""
        p = self.k.OpenProcess(0x1000, 0, pid)
        if not p:
            return 0
        try:
            czasy = (ctypes.c_uint64 * 4)()
            adresy = [ctypes.addressof(czasy) + 8 * i for i in range(4)]
            return int(czasy[0]) if self.k.GetProcessTimes(p, *adresy) else 0
        finally:
            self.zamknij(p)

    def polecenie(self, pid: int) -> str:
        """Wiersz polecenia programu. Pusty: nie wiadomo."""
        p = self.k.OpenProcess(0x1000, 0, pid)
        if not p:
            return ""
        try:
            bufor = ctypes.create_string_buffer(65536 + 64)  # UNICODE_STRING, a za nim sam tekst
            if self.nt.NtQueryInformationProcess(p, 60, bufor, len(bufor), None) != 0:  # ProcessCommandLineInformation
                return ""
            adres = ctypes.c_void_p.from_buffer(bufor, 8).value
            return ctypes.wstring_at(adres, int.from_bytes(bufor[:2], "little") // 2) if adres else ""
        finally:
            self.zamknij(p)


_system: Any = None
_zadania: dict[int, tuple[int, Any]] = {}  # pid programu -> (jego zadanie, Popen)
inne_zadania: set[int] = set()  # zadania, które zakłada i zamyka ktoś inny (komputer_windows)
_blokada = threading.Lock()


def _windows() -> Any:
    global _system
    if _system is None:
        _system = _System()
    return _system


def _posprzataj(zostaje: int) -> None:
    """Zamyka zadania, w których nic już nie działa (pod blokadą)."""
    s = _windows()
    for pid, (z, _) in list(_zadania.items()):
        if pid == zostaje:  # tamten program już nie działa, a jego numer dostał nowy
            s.zwolnij(_zadania.pop(pid)[0])
        elif s.pidy(z) == []:
            s.zamknij(_zadania.pop(pid)[0])


@atexit.register
def _przy_wyjsciu() -> None:
    """Kamil się zamyka: co jeszcze pracuje, zamknie system, ale programy otwarte człowiekowi zostają."""
    for _, proc in list(_zadania.values()):
        if proc.poll() is not None:
            zwolnij(proc)


def uruchom(argv: list[str], *, pamiec: int | None = None, **popen: Any) -> subprocess.Popen:
    """`Popen` programu, który da się potem zamknąć razem z jego dziećmi. `pamiec` (bajty) to limit całej grupy;
    działa tylko na Windowsie, bo na Macu i Linuksie pilnuje go pamiec_procesow. Własne `creationflags` dokładamy do
    naszych, a własne `preexec_fn` zastępuje `start_new_session` (ma samo założyć sesję)."""
    if not NA_WINDOWS:
        if "preexec_fn" not in popen:
            popen = {**opcje(), **popen}
        return subprocess.Popen(argv, **popen)  # noqa: S603
    flagi = opcje()["creationflags"] | popen.pop("creationflags", 0)
    s = _windows()
    try:
        zadanie = s.zadanie(pamiec)
    except OSError:
        return subprocess.Popen(argv, creationflags=flagi, **popen)  # noqa: S603 - zamknie go taskkill
    try:
        proc = subprocess.Popen(argv, creationflags=flagi | _WSTRZYMANY, **popen)  # noqa: S603
    except BaseException:
        s.zamknij(zadanie)
        raise
    uchwyt = int(proc._handle)  # type: ignore[attr-defined]  # noqa: SLF001 - Popen nie daje go inaczej
    try:
        s.przypisz(zadanie, uchwyt)
    except OSError:
        s.zamknij(zadanie)
    else:
        with _blokada:
            _posprzataj(proc.pid)
            _zadania[proc.pid] = (zadanie, proc)
    if not s.wznow(uchwyt):
        zakoncz(proc)
        raise OSError(f"Windows nie uruchomił programu {argv[0]}")
    return proc


def _taskkill(pid: int, twardo: bool) -> None:
    program = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
    subprocess.run(  # noqa: S603  (taskkill z systemu, pid z naszego Popen)
        [program, "/T", *(["/F"] if twardo else []), "/PID", str(pid)],
        capture_output=True,
        creationflags=_BEZ_KONSOLI,
        check=False,
    )


def zakoncz(proc: subprocess.Popen | int, twardo: bool = True) -> None:
    """Zamyka program i wszystko, co uruchomił. `twardo=False` to prośba: program może jeszcze dokończyć zapis."""
    pid = proc if isinstance(proc, int) else proc.pid
    if not NA_WINDOWS:
        try:
            os.killpg(pid, signal.SIGKILL if twardo else signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        return
    if twardo:
        with _blokada:
            wpis = _zadania.pop(pid, None)
            if wpis is not None:
                zadanie = wpis[0]
                try:
                    if _windows().zakoncz(zadanie):
                        return
                finally:
                    _windows().zamknij(zadanie)  # to także zamyka wszystko, co w nim jeszcze działa
    _taskkill(pid, twardo)


def podsystem(plik: str | None) -> int | None:
    """Rodzaj programu dla Windowsa z nagłówka pliku .exe: 2 ma okna, 3 działa w konsoli. None: nie da się odczytać."""
    try:
        with open(plik or "", "rb") as f:
            f.seek(0x3C)
            naglowek = int.from_bytes(f.read(4), "little")
            f.seek(naglowek)
            if f.read(4) != b"PE\0\0":
                return None
            f.seek(naglowek + 24 + 68)
            return int.from_bytes(f.read(2), "little")
    except PermissionError:
        return 2  # programy ze Sklepu bywają zamknięte do odczytu, a swoje Kamil zawsze może przeczytać
    except OSError:
        return None


def _okienkowy(plik: str | None) -> bool:
    """Czy program ma okna (przeglądarka), a nie działa w konsoli."""
    return podsystem(plik) == 2


def _nasze_foldery() -> list[str]:
    """Foldery aplikacji i programów AI: wszystko, co z nich działa, jest Kamila, także gdy ma okna."""
    aplikacja = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else ""
    return [ntpath.normcase(f).rstrip("\\") + "\\" for f in (aplikacja, os.environ.get("OPENKAMIL_KATALOG_CLI")) if f]


def _podziel(s: Any, korzen: int, w_zadaniach: set[int]) -> tuple[list[int], set[int]]:
    """Działające programy, które uruchomił `korzen` (on sam jest pierwszy) albo które są w naszych zadaniach:
    (własne Kamila, człowieka). Człowieka jest program z oknami i wszystko, co ten program uruchomił, chyba że działa
    z naszego folderu albo jest przeglądarką uruchomioną do sterowania (własny profil, bez okna)."""
    rodzice = s.rodzice()
    starty: dict[int, int] = {}

    def start(pid: int) -> int:
        if pid not in starty:
            starty[pid] = s.start(pid)
        return starty[pid]

    def rodzic(pid: int) -> int | None:
        """Numer po skończonym programie dostaje kiedyś inny: ktoś młodszy od dziecka nie jest jego rodzicem."""
        r = rodzice.get(pid)
        return r if r and r != pid and r in rodzice and start(r) <= start(pid) else None

    dzieci: dict[int, list[int]] = {}
    for p, r in rodzice.items():
        dzieci.setdefault(r, []).append(p)
    wszystkie: list[int] = []
    kolejka = [korzen, *sorted(w_zadaniach)]
    widziane = {0}
    while kolejka:
        p = kolejka.pop(0)
        if p not in widziane:
            widziane.add(p)
            wszystkie.append(p)
            kolejka += [d for d in dzieci.get(p, []) if d not in widziane and rodzic(d) == p]

    foldery = _nasze_foldery()
    wlasne: dict[int, bool] = {korzen: True}

    def wlasny(pid: int) -> bool:
        if pid in wlasne:
            return wlasne[pid]
        wlasne[pid] = True  # gdyby numery zrobiły pętlę
        r = rodzic(pid)
        r = r if r in widziane else None
        if r is not None and not wlasny(r):
            wynik = False
        else:
            plik = s.plik(pid)
            nazwa = ntpath.normcase(plik or "")
            wynik = (
                not _okienkowy(plik)
                or ntpath.basename(nazwa) == "conhost.exe"  # sama konsola: Windows dodaje ją do programu
                or any(nazwa.startswith(f) for f in foldery)
                or (r not in (None, korzen) and ntpath.normcase(s.plik(r) or "") == nazwa)  # np. karta przeglądarki
                or any(x in s.polecenie(pid) for x in ("--user-data-dir=", "--headless"))
            )
        wlasne[pid] = wynik
        return wynik

    return [p for p in wszystkie if wlasny(p)], {p for p in wszystkie if not wlasny(p)}


def _zabij(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGTERM)  # na Windowsie to TerminateProcess: kończy od razu i tylko ten program
    except OSError:
        pass  # już się skończył


def zakoncz_bez_okien(pid: int) -> None:
    """Zamyka program i jego dzieci, ale zostawia programy okienkowe, które otworzył człowiekowi. Program logowania sam
    uruchamia przeglądarkę: gdy nie działała, jest jego dzieckiem i `taskkill /T` zamknąłby ją ze wszystkimi kartami.
    Na Macu i Linuksie przeglądarki uruchamia system, więc wystarcza `zakoncz`."""
    if not NA_WINDOWS:
        return zakoncz(pid)
    for p in _podziel(_windows(), pid, set())[0]:
        _zabij(p)


def zakoncz_swoje() -> None:
    """Ostatnia rzecz przed końcem Kamila na Windowsie. Zadania bez programów człowieka zamknie system razem z Kamilem.
    Z zadania, w którym człowiek ma otwarty np. Excel, znika tylko reszta, a samo zadanie puszcza go wolno."""
    if not NA_WINDOWS:
        return
    s = _windows()
    mam = _blokada.acquire(timeout=1)  # gdyby ktoś utknął z blokadą, zamykanie i tak idzie dalej
    try:
        zadania = {z: set(s.pidy(z) or []) for z in [*(z for z, _ in _zadania.values()), *inne_zadania]}
        wlasne, czlowieka = _podziel(s, os.getpid(), set().union(*zadania.values()))
        zamknie_system = set().union(*(p for p in zadania.values() if not p & czlowieka))
        for p in wlasne:
            if p != os.getpid() and p not in zamknie_system:
                _zabij(p)
        for z, p in zadania.items():
            if p & czlowieka:
                s.zwolnij(z)
    finally:
        if mam:
            _blokada.release()


def zwolnij(proc: subprocess.Popen) -> None:
    """Program skończył sam. Zostaje po nim to, co otworzył człowiekowi, tak jak na Macu: bez tego Windows zamknąłby
    te okna razem z Kamilem. Gdy program jeszcze działa, nic nie robi."""
    if not NA_WINDOWS or proc.poll() is None:
        return
    with _blokada:
        wpis = _zadania.pop(proc.pid, None)
        if wpis is not None:
            _windows().zwolnij(wpis[0])


def wykonaj(
    argv: list[str], czas_s: float, *, wejscie: str | bytes | None = None, pamiec: int | None = None, **popen: Any
) -> subprocess.CompletedProcess:
    """`subprocess.run` z przechwyconym stdout i stderr, który po `czas_s` zamyka także dzieci programu i podnosi
    `subprocess.TimeoutExpired`. Zwykłe `run` zamyka tylko sam program, a potem czeka na dzieci trzymające jego wyjście.
    Bez `text`/`encoding` wyjście to bajty: programy Windowsa piszą w różnych kodowaniach."""
    popen = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, **popen}
    popen.setdefault("stdin", subprocess.DEVNULL if wejscie is None else subprocess.PIPE)
    with uruchom(argv, pamiec=pamiec, **popen) as proc:
        try:
            wyjscie, bledy = proc.communicate(wejscie, timeout=czas_s)
        except BaseException:
            zakoncz(proc)
            proc.wait()
            raise
        zwolnij(proc)
    return subprocess.CompletedProcess(argv, proc.returncode, wyjscie, bledy)


def pidy(pid: int) -> list[int]:
    """Procesy działające w grupie programu z `uruchom`. Pusta lista: nic nie działa albo program jest spoza grup."""
    if not NA_WINDOWS:
        return []
    with _blokada:
        wpis = _zadania.get(pid)
        return (_windows().pidy(wpis[0]) or []) if wpis else []


def pamiec(pid: int) -> int:
    """Ile bajtów zajmuje teraz cała grupa (Windows). Dla programu spoza grup: tylko on sam."""
    if not NA_WINDOWS:
        return 0
    return sum(_windows().pamiec(p) for p in pidy(pid) or [pid])


def szczyt_pamieci(pid: int) -> int:
    """Najwięcej, ile naraz zajęła cała grupa (Windows): po tym widać, że program dobił do limitu `pamiec`."""
    if not NA_WINDOWS:
        return 0
    with _blokada:
        wpis = _zadania.get(pid)
        return _windows().szczyt(wpis[0]) if wpis else 0
