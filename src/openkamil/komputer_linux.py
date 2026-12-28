"""Piaskownica komputera Kamila na Linuksie (serwer): to samo, co sandbox-exec na Macu, zrobione z bubblewrap.

Program dostaje własne przestrzenie nazw: nie widzi procesów Kamila, ma puste urządzenia i tylko te katalogi, które mu
damy. Na jego dysku jest system do odczytu (/usr i kilka plików z /etc), Python, folder zespołu i katalog tymczasowy;
reszty (konta AI, tokeny, profile przeglądarek, baza) po prostu tam nie ma. Sieci też nie ma: jedyne wyjście to gniazdo
pośrednika (`komputer_siec`), do którego prowadzi mały łącznik na 127.0.0.1 w środku.
Drugą warstwą jest filtr wywołań systemowych: program nie założy własnych przestrzeni nazw, niczego nie zamontuje i nie
podłączy się do innych procesów.

Gdy bubblewrap nie działa, kodu nie uruchamiamy wcale: `brak()` mówi, czego brakuje i co z tym zrobić.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import socket
import stat
import struct
import subprocess  # noqa: S404 - stałe argv: bwrap i próba /usr/bin/true
import sys
import tempfile
import threading
import time
from pathlib import Path

from openkamil.config import ustawienia

log = logging.getLogger(__name__)

PORT = 3128  # łącznik do pośrednika w środku piaskownicy (własna sieć, więc port zawsze wolny)
GNIAZDO = "/run/kamil/siec.sock"
CERTYFIKATY = "/etc/ssl/certs/ca-certificates.crt"
WSPOLNA = 256 * 1024 * 1024  # /dev/shm: pamięć, której nie widać przy procesach
PROBA_CO_S = 60.0  # nieudaną próbę powtarzamy, bo właściciel mógł właśnie doinstalować brakujący program

# Tylko to z /etc: bez haseł systemu, kluczy i nazw maszyn z sieci.
_ETC = (
    "alternatives",
    "ca-certificates",
    "fonts",
    "ld.so.cache",
    "ld.so.conf",
    "ld.so.conf.d",
    "libreoffice",
    "localtime",
    "mime.types",
    "ssl/certs",
    "ssl/openssl.cnf",
    "timezone",
)
# Te same programy, których nie wolno na Macu (inne konta, inne komputery), i te od przestrzeni nazw.
ZAKAZANE = (
    "bwrap",
    "chfn",
    "chsh",
    "gpasswd",
    "mount",
    "newgrp",
    "nsenter",
    "passwd",
    "scp",
    "sftp",
    "ssh",
    "su",
    "sudo",
    "umount",
    "unshare",
)
_BRAK_PROGRAMU = (
    "Kamil nie może tu uruchomić programu, bo na serwerze brakuje bubblewrap, który zamyka programy w osobnym miejscu. "
    "Bez niego niczego nie uruchamia. Co dalej: opiekun serwera instaluje pakiet `bubblewrap` (Debian i Ubuntu: apt "
    "install bubblewrap) i Kamil zacznie działać sam, bez ponownego uruchamiania."
)
_BRAK_ZGODY = (
    "Kamil nie może tu uruchomić programu, bo serwer nie pozwala bubblewrap zamknąć go w osobnym miejscu ({}). Bez tego "
    "niczego nie uruchamia. Co dalej: opiekun serwera uruchamia kontener Kamila z profilem seccomp, "
    "który pozwala na przestrzenie nazw użytkownika, i z opcją systempaths=unconfined."
)

# Własny serwer człowieka: „opiekunem” jest on sam, a naszych plików z repozytorium nie ma.
_BRAK_ZGODY_U_SIEBIE = (
    "Kamil nie może tu uruchomić programu, bo system tego serwera nie pozwala zamknąć go w osobnym miejscu ({}). Bez tego "
    "niczego nie uruchamia. Co dalej: właściciel wpisuje na serwerze `sudo openkamil status` i widzi, co zrobić (przy "
    "Docker Compose jest to w pliku compose.yml)."
)

PROCESOW = 512  # program, który mnoży się bez końca, zatrzyma się u siebie, a nie zajmie miejsca Kamilowi

# Pierwszy program w piaskownicy: sprawdza, co naprawdę zamontowano, stawia łącznik z internetem (127.0.0.1:PORT ->
# gniazdo pośrednika) i zamienia się w program Kamila.
# Sprawdzenie: folder zespołu montujemy po jednym wpisie, a inny program zespołu mógł w tej chwili podmienić wpis na
# dowiązanie do cudzego katalogu. System podaje, skąd naprawdę jest każdy montaż, więc obcego nie przepuszczamy.
_START = """import os, resource, socket, sys, threading
port, gniazdo, praca, zespol = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
nasluch, polecenie = [int(x) for x in sys.argv[5].split(",") if x], sys.argv[6:]
if zespol:
    kod = lambda t: "".join("\\\\%03o" % ord(c) if c in " \\t\\n\\\\" else c for c in t)
    skad = {}
    for linia in open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape"):
        pola = linia.split()
        skad[pola[4]] = pola[3]
    baza = os.path.dirname(skad[kod(praca)])
    for gdzie, zrodlo in skad.items():
        if gdzie.startswith(kod(zespol) + "/") and zrodlo != baza + gdzie[len(os.path.dirname(kod(zespol))):]:
            sys.exit("Folder zespołu zmienił się w chwili startu. Uruchom program jeszcze raz.")
resource.setrlimit(resource.RLIMIT_NPROC, (%PROCESOW%, %PROCESOW%))
if not port and not nasluch:
    os.execvp(polecenie[0], polecenie)
bramy = []
if port:
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    bramy.append((s, lambda: przez(gniazdo)))
for n in nasluch:
    s = socket.socket(socket.AF_UNIX)
    s.bind("/tmp/.serwer-%d" % n)
    bramy.append((s, lambda n=n: socket.create_connection(("localhost", n), 10)))
for s, _ in bramy:
    s.listen(64)
if os.fork():
    for s, _ in bramy:
        s.close()
    os.execvp(polecenie[0], polecenie)
cisza = os.open("/dev/null", os.O_RDWR)
for fd in (0, 1, 2):
    os.dup2(cisza, fd)
def przelej(a, b):
    try:
        while d := a.recv(65536):
            b.sendall(d)
    except OSError:
        pass
    for g, jak in ((b, socket.SHUT_WR), (a, socket.SHUT_RD)):
        try:
            g.shutdown(jak)
        except OSError:
            pass
def przez(sciezka):
    p = socket.socket(socket.AF_UNIX)
    p.connect(sciezka)
    return p
def polacz(k, dokad):
    p = None
    try:
        p = dokad()
        p.settimeout(None)
        t = threading.Thread(target=przelej, args=(k, p), daemon=True)
        t.start()
        przelej(p, k)
        t.join()
    except OSError:
        pass
    finally:
        k.close()
        if p is not None:
            p.close()
def przyjmuj(s, dokad):
    while True:
        k, _ = s.accept()
        threading.Thread(target=polacz, args=(k, dokad), daemon=True).start()
for s, dokad in bramy[1:]:
    threading.Thread(target=przyjmuj, args=(s, dokad), daemon=True).start()
przyjmuj(*bramy[0])
""".replace("%PROCESOW%", str(PROCESOW))


# --- filtr wywołań systemowych ----------------------------------------------------------------------------------------
_CLONE_NEW = 0x7E020080  # wszystkie CLONE_NEW* (czas, mnt, cgroup, uts, ipc, user, pid, net)
_EPERM, _ENOSYS = 1, 38
# nazwa -> (x86_64, aarch64)
_WYWOLANIA = {
    "ptrace": (101, 117),
    "mount": (165, 40),
    "umount2": (166, 39),
    "pivot_root": (155, 41),
    "chroot": (161, 51),
    "unshare": (272, 97),
    "setns": (308, 268),
    "process_vm_readv": (310, 270),
    "process_vm_writev": (311, 271),
    "kexec_load": (246, 104),
    "init_module": (175, 105),
    "finit_module": (313, 273),
    "delete_module": (176, 106),
    "add_key": (248, 217),
    "request_key": (249, 218),
    "keyctl": (250, 219),
    "bpf": (321, 280),
    "perf_event_open": (298, 241),
    "userfaultfd": (323, 282),
    "open_by_handle_at": (304, 265),
    "io_uring_setup": (425, 425),
    "io_uring_enter": (426, 426),
    "io_uring_register": (427, 427),
    "open_tree": (428, 428),
    "move_mount": (429, 429),
    "fsopen": (430, 430),
    "fsconfig": (431, 431),
    "fsmount": (432, 432),
    "fspick": (433, 433),
    "mount_setattr": (442, 442),
}
_CLONE = (56, 220)
_CLONE3 = 435
_ARCH = {"x86_64": (0xC000003E, 0), "aarch64": (0xC00000B7, 1), "arm64": (0xC00000B7, 1)}


def filtr(maszyna: str | None = None) -> bytes | None:
    """Program BPF dla seccomp. None: nieznana architektura (wtedy piaskownicy nie ma)."""
    znana = _ARCH.get(maszyna or platform.machine())
    if znana is None:
        return None
    arch, i = znana
    LD, JEQ, JSET, JGE, RET = 0x20, 0x15, 0x45, 0x35, 0x06
    ODMOWA, WOLNO, ZABIJ = 0x00050000, 0x7FFF0000, 0x80000000
    p: list[tuple[int, int, int, int]] = [
        (LD, 0, 0, 4),
        (JEQ, 1, 0, arch),
        (RET, 0, 0, ZABIJ),
        (LD, 0, 0, 0),
        (JGE, 0, 1, 0x40000000),  # x32: te same wywołania pod innymi numerami
        (RET, 0, 0, ZABIJ),
        # clone3 trzyma flagi w pamięci, więc filtr ich nie widzi. „Nie ma takiego”: biblioteki wracają do clone.
        (JEQ, 0, 1, _CLONE3),
        (RET, 0, 0, ODMOWA | _ENOSYS),
    ]
    for numery in _WYWOLANIA.values():
        p += [(JEQ, 0, 1, numery[i]), (RET, 0, 0, ODMOWA | _EPERM)]
    p += [
        (JEQ, 0, 3, _CLONE[i]),
        (LD, 0, 0, 16),  # flagi: pierwszy argument
        (JSET, 0, 1, _CLONE_NEW),
        (RET, 0, 0, ODMOWA | _EPERM),
        (RET, 0, 0, WOLNO),
    ]
    return b"".join(struct.pack("<HBBI", *w) for w in p)


# --- czy tu działa ----------------------------------------------------------------------------------------------------
_blokada = threading.Lock()
_wynik: tuple[float, str] | None = None  # (kiedy, powód braku albo "")


def _bwrap() -> str | None:
    return shutil.which("bwrap", path="/usr/bin:/usr/local/bin:/bin")


def brak(odczyt: list[Path], programy: list[Path]) -> str:
    """Pusty tekst, gdy piaskownica działa; inaczej zdania dla człowieka: czego brakuje i co z tym zrobić."""
    global _wynik
    with _blokada:
        teraz = time.monotonic()
        if _wynik is None or (_wynik[1] and teraz - _wynik[0] > PROBA_CO_S):
            powod = _sprobuj(odczyt, programy)
            if powod and (_wynik is None or _wynik[1] != powod):
                log.warning("komputer Kamila wyłączony: %s", powod)
            _wynik = (teraz, powod)
        return _wynik[1]


def _bez_zgody(powod: str) -> str:
    return (_BRAK_ZGODY_U_SIEBIE if ustawienia().wlasny_serwer else _BRAK_ZGODY).format(powod)


def _sprobuj(odczyt: list[Path], programy: list[Path]) -> str:
    """Prawdziwa próba z tymi samymi osłonami co program Kamila: sam plik bwrap na dysku niczego nie gwarantuje."""
    if _bwrap() is None:
        return _BRAK_PROGRAMU
    if filtr() is None:
        return _bez_zgody(f"nieznany procesor {platform.machine()}")
    with tempfile.TemporaryDirectory(prefix="kamil-proba-") as d:
        tmp = Path(d).resolve()
        try:
            with Piaskownica(tmp, tmp, odczyt, programy, powloka=True) as p:
                r = subprocess.run(  # noqa: S603
                    p.argv(["/usr/bin/true"]),
                    capture_output=True,
                    text=True,
                    errors="replace",
                    timeout=15,
                    check=False,
                    pass_fds=p.fds,
                )
        except (OSError, subprocess.SubprocessError) as e:
            return _bez_zgody(type(e).__name__)
    if r.returncode == 0:
        return ""
    return _bez_zgody((r.stderr.strip().splitlines() or [f"kod {r.returncode}"])[-1][:200])


# --- polecenie --------------------------------------------------------------------------------------------------------
class Piaskownica:
    """Jedno uruchomienie. `with Piaskownica(...) as p:` → `p.argv(polecenie)` i `p.fds` dla Popen."""

    def __init__(
        self,
        praca: Path,
        tmp: Path,
        odczyt: list[Path],
        programy: list[Path],
        *,
        zespol: Path | None = None,
        pomijane: tuple[str, ...] = (),
        gniazdo: Path | None = None,
        powloka: bool = False,
        widok: Path | None = None,
        zakryte: tuple[str, ...] = (),
        nasluch: tuple[int, ...] = (),
    ) -> None:
        """`odczyt`: Python, biblioteki i Node; `zespol`: folder zespołu tylko do odczytu, bez `pomijane` (pliki
        zlecenia, które akurat tam pracuje); `gniazdo`: gniazdo pośrednika (None: bez internetu);
        `powloka`: są też programy systemowe (bez niej tylko Python, jak na Macu); `widok`: kopia robocza w `praca`,
        jedyne miejsce do zapisu obok pakietów, a katalogów `zakryte` program wtedy nie widzi; `nasluch`: porty serwera
        z projektu, do których prowadzą gniazda w katalogu tymczasowym (`polacz_z_serwerem`)."""
        self.praca, self.tmp, self.odczyt, self.programy = praca, tmp, odczyt, programy
        self.zespol, self.pomijane, self.gniazdo, self.powloka = zespol, pomijane, gniazdo, powloka
        self.widok, self.zakryte = widok, zakryte
        self.nasluch = nasluch
        self.python = [sys.executable, "-I", "-S", "-B"]
        self.fds: tuple[int, ...] = ()

    def __enter__(self) -> Piaskownica:
        self.fds = (_fd(filtr() or b""),)
        return self

    def __exit__(self, *_: object) -> None:
        for fd in self.fds:
            os.close(fd)
        self.fds = ()

    def _zespol(self) -> list[str]:
        """Zawartość folderu zespołu po jednym wpisie. Cały folder z zasłoniętymi katalogami nie wystarczy: Kamil
        zakłada je od nowa przy każdym zleceniu i nowy katalog byłby już widoczny."""
        if self.zespol is None:
            return []
        argv = ["--dir", str(self.zespol)]
        with os.scandir(self.zespol) as it:
            for e in sorted(it, key=lambda e: e.name):
                if e.name in self.pomijane:
                    continue
                if e.is_symlink():
                    argv += ["--symlink", os.readlink(e.path), e.path]
                else:
                    argv += ["--ro-bind-try", e.path, e.path]
        return argv

    def argv(self, polecenie: list[str]) -> list[str]:
        bwrap = _bwrap()
        if bwrap is None:
            raise RuntimeError(_BRAK_PROGRAMU)
        a = [bwrap, "--die-with-parent"]
        a += [f"--unshare-{x}" for x in ("user", "ipc", "pid", "net", "uts", "cgroup-try")]
        a += ["--cap-drop", "ALL", "--seccomp", str(self.fds[0])]
        for k in ("/usr",) if self.powloka else ("/usr/lib", "/usr/lib64", "/usr/lib32", "/usr/libx32", "/usr/share"):
            a += ["--ro-bind-try", k, k]
        for k in ("/bin", "/sbin", "/lib", "/lib64", "/lib32", "/libx32"):
            if os.path.islink(k):
                a += ["--symlink", os.readlink(k), k]
            elif os.path.isdir(k):
                a += ["--ro-bind", k, k]
        for x in _ETC:
            a += ["--ro-bind-try", f"/etc/{x}", f"/etc/{x}"]
        for nazwa, plik in self._pliki_etc().items():
            a += ["--ro-bind", str(plik), f"/etc/{nazwa}"]
        for nazwa in ZAKAZANE if self.powloka else ():
            for k in ("/usr/bin", "/usr/sbin", "/usr/local/bin"):
                p = Path(k) / nazwa
                if p.is_file() and not p.is_symlink():
                    a += ["--ro-bind", "/dev/null", str(p)]
        a += ["--proc", "/proc", "--dev", "/dev", "--size", str(WSPOLNA), "--tmpfs", "/dev/shm"]  # noqa: S108
        # Katalogi nad tymi, które dajemy, powstają puste; bez prawa odczytu nie zdradzą nawet nazw.
        dane = {p for k in (self.praca, self.tmp) for p in k.parents if len(p.parts) > 1 and str(p) != "/tmp"}  # noqa: S108
        for p in sorted(dane - set(self.odczyt)):
            a += ["--perms", "0111", "--dir", str(p)]
        a += self._zespol()
        for k in dict.fromkeys([*self.odczyt, *self._poza_odczytem()]):
            if not (self.powloka and k.is_relative_to("/usr")):
                a += ["--ro-bind", str(k), str(k)]
        a += ["--bind", str(self.tmp), "/tmp"]  # noqa: S108 - w piaskownicy to katalog tylko tego uruchomienia
        a += ["--bind", str(self.tmp), str(self.tmp)]
        if self.widok is not None:
            a += self._osobno()
        elif self.praca != self.tmp:
            a += ["--bind", str(self.praca), str(self.praca)]
        if self.gniazdo is not None:
            a += ["--ro-bind", str(self.gniazdo), GNIAZDO]
        port = str(PORT if self.gniazdo is not None else 0)
        start = [*self.python, "-c", _START, port, GNIAZDO, str(self.praca), str(self.zespol or "")]
        start.append(",".join(map(str, self.nasluch)))
        # Na końcu: nowe miejsca do zamontowania powstają w tych katalogach, więc zamykamy je dopiero teraz.
        dom = str(self.widok or self.praca)
        a += ["--remount-ro", "/dev", "--remount-ro", "/", "--chdir", dom, "--", *start, *polecenie]
        return a

    def _osobno(self) -> list[str]:
        """Folder tylko do odczytu, cudze kopie i pliki zleceń zasłonięte, zapis w swojej kopii i w pakietach."""
        a = ["--ro-bind", str(self.praca), str(self.praca)]
        for nazwa in self.zakryte:
            if (k := self.praca / nazwa).is_dir() and not k.is_symlink():
                a += ["--tmpfs", str(k)]
        pakiety = self.praca / ".pakiety"
        if not pakiety.is_symlink():
            pakiety.mkdir(exist_ok=True)
            a += ["--bind", str(pakiety), str(pakiety)]
        a += ["--bind", str(self.widok), str(self.widok)]
        return a

    def _poza_odczytem(self) -> list[Path]:
        """Programy (Python, Node) leżące poza katalogami, które i tak dajemy."""
        return [p for p in self.programy if p.exists() and not any(p.is_relative_to(k) for k in self.odczyt)]

    def _pliki_etc(self) -> dict[str, Path]:
        """Własne passwd, group i hosts: programy pytają o nazwę konta i localhost, a prawdziwych plików nie dajemy."""
        k = self.tmp / ".etc"
        k.mkdir(exist_ok=True)
        uid, gid = os.getuid(), os.getgid()
        tresci = {
            "passwd": f"kamil:x:{uid}:{gid}:Kamil:{self.widok or self.praca}:/bin/bash\n",
            "group": f"kamil:x:{gid}:\n",
            "hosts": f"127.0.0.1 localhost {os.uname().nodename}\n::1 localhost\n",
            "nsswitch.conf": "passwd: files\ngroup: files\nhosts: files\n",
        }
        for nazwa, tresc in tresci.items():
            (k / nazwa).write_text(tresc, encoding="utf-8")
        return {n: k / n for n in tresci}


def polacz_z_serwerem(tmp: Path, port: int, czas_s: float = 10.0) -> socket.socket:
    """Połączenie z serwerem, który działa w piaskownicy (ma własną sieć, więc zwykły adres do niego nie prowadzi).
    Katalog należy do programu, więc plik gniazda otwieramy bez podążania za dowiązaniem i łączymy się dokładnie z
    nim: podmiana na dowiązanie do cudzego gniazda na serwerze nic nie da."""
    fd = os.open(tmp / f".serwer-{int(port)}", os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)  # type: ignore[attr-defined]
    try:
        if not stat.S_ISSOCK(os.fstat(fd).st_mode):
            raise ConnectionRefusedError("to nie jest gniazdo serwera")
        s = socket.socket(socket.AF_UNIX)
        try:
            s.settimeout(czas_s)
            s.connect(f"/proc/self/fd/{fd}")
        except OSError:
            s.close()
            raise
        return s
    finally:
        os.close(fd)


def _fd(dane: bytes) -> int:
    """Dane pod numerem pliku, który odziedziczy bwrap."""
    r, w = os.pipe()  # filtr ma kilkaset bajtów, więc zmieści się w potoku od razu
    try:
        os.write(w, dane)
    finally:
        os.close(w)
    return r


def katalog_tymczasowy(dane: Path) -> Path:
    """Gdzie program ma swój katalog tymczasowy. Na serwerze /tmp to pamięć RAM i nie wolno z niego uruchamiać
    programów, a pip i npm rozpakowują tam setki megabajtów, więc bierzemy dysk z danymi (poza folderami zespołów)."""
    k = dane.resolve() / "kod-tmp"
    k.mkdir(parents=True, exist_ok=True)
    return k


def posprzataj(dane: Path, starsze_s: float = 24 * 3600) -> None:
    """Katalogi po programach, które przerwał restart serwera."""
    k = dane.resolve() / "kod-tmp"
    granica = time.time() - starsze_s
    for d in k.glob("kamil-kod-*") if k.is_dir() else ():
        try:
            if d.stat().st_mtime < granica:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue
