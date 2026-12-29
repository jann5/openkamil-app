"""Piaskownica Windowsa sprawdzana na innym systemie: wywołania Windowsa podstawiamy, a pliki startowe naprawdę działają.
Próby ucieczki na prawdziwym Windowsie są w tests/windows/test_komputer.py."""

import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from multiprocessing import Pipe
from pathlib import Path

import pytest

from openkamil import config, komputer, komputer_stan, pamiec_procesow
from openkamil import komputer_windows as w


class System:
    """Windows w pamięci: zapisuje, komu dano prawa, a programy uruchamia zwyczajnie."""

    def __init__(self, build=26100, okna=True, odmowy=0):
        self.build, self.okna, self.odmowy = build, okna, odmowy
        self.zgody: dict[str, dict[str, int]] = {}
        self.starty: list[dict] = []
        self.zadania: list[tuple[int, bool]] = []
        self.zamkniete: list[int] = []
        self.procesy: dict[int, subprocess.Popen] = {}
        self.przypisane: dict[int, int] = {}

    def wersja(self):
        return self.build

    def profil(self, nazwa):
        return "S-1-15-2-7"

    def prawa(self, sciezka, sidy):
        suma = 0
        for k in (sciezka, *(str(p) for p in Path(sciezka).parents)):
            for s in sidy:
                prawa, dziedzicz = self.zgody.get(k, {}).get(s, (0, False))
                suma |= prawa if dziedzicz or k == sciezka else 0
        return suma

    def nadaj(self, sciezka, sid, prawa, dziedzicz):
        self.zgody.setdefault(sciezka, {})[sid] = (prawa, dziedzicz)

    def zadanie_programu(self, pamiec, okna):
        self.zadania.append((pamiec, okna))
        return 1000 + len(self.zadania)

    def uchwyt(self, fd):
        return os.dup(fd)

    def start(self, argv, cwd, env, kontener, zdolnosci, stdin, stdout, stderr):
        if self.odmowy:
            self.odmowy -= 1
            raise OSError("[WinError 5] Access is denied")
        assert len({stdin, stdout, stderr}) == 3  # program, który zamknie swoje wyjście, dalej ma gdzie pisać błędy
        self.starty.append({"argv": argv, "env": env, "kontener": kontener, "zdolnosci": zdolnosci})
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr, start_new_session=True)  # noqa: S603
        for fd in (stdin, stdout, stderr):
            os.close(fd)
        self.procesy[p.pid] = p
        return p.pid, p.pid

    def przypisz(self, zadanie, proces):
        if self.zadania[-1][1] and not self.okna:
            raise OSError("zadania nie da się włożyć w inne")
        self.przypisane[zadanie] = proces

    def wznow(self, proces):
        return True

    def czekaj(self, proces, ms):
        try:
            return self.procesy[proces].wait(ms / 1000)
        except subprocess.TimeoutExpired:
            return None

    def zakoncz(self, zadanie):
        if sys.platform == "win32":  # prawdziwe zadanie sprawdza tests/windows; tu programy nie mają dzieci
            self.zabij(self.przypisane[zadanie])
            return
        try:
            os.killpg(self.przypisane[zadanie], 9)
        except (ProcessLookupError, PermissionError):
            pass

    def zabij(self, proces):
        self.procesy[proces].kill()
        self.procesy[proces].wait()

    def zamknij(self, uchwyt):
        self.zamkniete.append(uchwyt)

    def pidy(self, zadanie):
        return [self.przypisane[zadanie]]

    def pamiec(self, pid):
        return 7


@pytest.fixture
def system(monkeypatch):
    config.ustawienia.cache_clear()
    s = System()
    monkeypatch.setattr(w, "_system", s)
    monkeypatch.setattr(w, "_wynik", None)
    monkeypatch.setattr(w, "PROBA_S", 30)
    return s


@pytest.fixture
def windows(system, monkeypatch):
    """Cały komputer Kamila myśli, że działa na Windowsie."""
    monkeypatch.setattr(w, "WINDOWS", True)
    monkeypatch.setattr(pamiec_procesow, "LINUX", False)
    monkeypatch.setattr(w, "brak", lambda *_: "")
    return system


PYTHON = [sys.executable, "-I", "-B", "-X", "utf8"]


def test_identyfikator_zdolnosci_jak_w_windowsie():
    # Znana wartość z dokumentacji Windowsa: zdolność registryRead.
    assert w.zdolnosc("registryRead") == (
        "S-1-15-3-1024-1065365936-1281604716-3511738428-1654721687-432734479-3232135806-4053264122-3456934681"
    )
    assert w._zdolnosc_folderu("zapis", Path("/a")) != w._zdolnosc_folderu("zapis", Path("/b"))
    assert w._zdolnosc_folderu("zapis", Path("/a")) != w._zdolnosc_folderu("odczyt", Path("/a"))


def test_blok_srodowiska():
    assert w.blok_srodowiska({"b": "2", "A": "ż"}) == "A=ż\0b=2\0"


def test_program_dostaje_prawa_tylko_do_swoich_folderow(system, tmp_path):
    praca, tmp, py, cudzy = (tmp_path / n for n in ("Zażółć gęślą", "tmp", "py", "Dokumenty"))
    for k in (praca, tmp, py, cudzy):
        k.mkdir()
    (praca / "link").symlink_to(cudzy)
    with w.Piaskownica(praca, tmp, [py], [py / "python"], python=PYTHON) as p:
        zapis = p.zdolnosci[0]
    assert system.zgody[str(py)] == {"S-1-15-2-7": (w.CZYTANIE, True)}
    assert system.zgody[str(praca)] == system.zgody[str(tmp)] == {zapis: (w.ZAPIS, True)}
    assert not any("Dokumenty" in k or "link" in k for k in system.zgody)
    assert w.ZAPIS & 0x000C0000 == 0  # program nie zmieni uprawnień ani właściciela


def test_kopia_robocza_ma_osobna_zgode_a_pakiety_wspolna_z_katalogiem_tymczasowym(system, tmp_path):
    zespol = tmp_path / "zespol"
    praca, tmp, pakiety = zespol / ".stanowiska" / "z1", tmp_path / "tmp", zespol / ".pakiety"
    for k in (praca, tmp):
        k.mkdir(parents=True)
    with w.Piaskownica(praca, tmp, [], [], python=PYTHON, pakiety=pakiety) as p:
        zapis, wspolna = p.zdolnosci
    with w.Piaskownica(zespol / ".stanowiska" / "z1", tmp, [], [], python=PYTHON, pakiety=pakiety) as p:
        assert p.zdolnosci == [zapis, wspolna]
    assert zapis != wspolna and pakiety.is_dir()
    assert system.zgody[str(praca)] == {zapis: (w.ZAPIS, True)}
    assert system.zgody[str(tmp)] == system.zgody[str(pakiety)] == {wspolna: (w.ZAPIS, True)}
    # Prawdziwy folder zespołu zmieni dopiero Kamil, gdy zlecenie się skończy.
    assert str(zespol) not in system.zgody and str(zespol / ".stanowiska") not in system.zgody


def test_plik_przeniesiony_do_folderu_dostaje_zgode(system, tmp_path):
    praca, tmp = tmp_path / "praca", tmp_path / "tmp"
    (praca / "a" / "b").mkdir(parents=True)
    tmp.mkdir()
    (praca / "a" / "b" / "plik.csv").write_text("x")
    zapis = w._zdolnosc_folderu("zapis", praca)
    prawdziwe = system.prawa
    system.prawa = lambda s, sidy: 0 if s.endswith("plik.csv") else prawdziwe(s, sidy)
    with w.Piaskownica(praca, tmp, [], [], python=PYTHON):
        pass
    assert system.zgody[str(praca / "a" / "b" / "plik.csv")] == {zapis: (w.ZAPIS, False)}


def test_folder_zespolu_tylko_do_odczytu_bez_pracy_innego_zlecenia(system, tmp_path):
    zespol, praca, tmp = tmp_path / "z", tmp_path / "z.priv", tmp_path / "tmp"
    for k in (zespol / "do_watku", zespol / "dane", praca, tmp):
        k.mkdir(parents=True)
    with w.Piaskownica(praca, tmp, [], [], python=PYTHON, zespol=zespol, pomijane=("do_watku",)) as p:
        odczyt = p.zdolnosci[1]
    assert system.zgody[str(zespol)] == {odczyt: (w.CZYTANIE, False)}
    assert system.zgody[str(zespol / "dane")] == {odczyt: (w.CZYTANIE, True)}
    assert str(zespol / "do_watku") not in system.zgody


def test_zespol_bez_folderu_nie_przeszkadza_w_prywatnej_rozmowie(system, tmp_path):
    praca = tmp_path / "z.priv"
    praca.mkdir()
    with w.Piaskownica(praca, praca, [], [], python=PYTHON, zespol=tmp_path / "z") as p:
        assert len(p.zdolnosci) == 1
    assert str(tmp_path / "z") not in system.zgody


def test_zadanie_z_zakazem_okien_ustepuje_gdy_kamil_sam_dziala_w_zadaniu(system, tmp_path):
    system.okna = False
    (tmp_path / "start.py").write_text("print('ok')")
    env = w.srodowisko({}, tmp_path, tmp_path, [])
    with w.Piaskownica(tmp_path, tmp_path, [], [], python=PYTHON) as p:
        program = p.start([*PYTHON, str(tmp_path / "start.py")], env)
        assert program.stdout.read().strip() == b"ok"
        assert program.wait(10) == 0
    assert [o for _, o in system.zadania] == [True, False]
    assert system.starty[-1]["kontener"] == "S-1-15-2-7"  # kontener zostaje w obu próbach


def test_proba_mowi_co_poszlo_nie_tak_i_powtarza_z_uprawnieniami(system, tmp_path):
    system.odmowy = 1
    powod = w.brak([], [], PYTHON, tmp_path)
    # Podstawiony system nie zamyka programu, więc próba musi to wykryć.
    assert "odczyt spoza folderu,zapis poza folderem" in powod and w.NARZEDZIE_BEZ_OCHRONY in powod
    assert len(system.starty) == 1  # pierwsza próba skończyła się odmową, druga dopisała uprawnienia i ruszyła
    assert not list((tmp_path / "kod-tmp").iterdir())
    assert w.brak([], [], PYTHON, tmp_path) == powod and len(system.starty) == 1  # wynik pamiętamy przez minutę


def test_stary_windows_mowi_o_wersji(system, tmp_path):
    system.build = 17134
    assert "1809" in w.brak([], [], PYTHON, tmp_path)
    assert not system.starty


def test_lacze_przenosi_oba_kierunki_i_koniec_kazdego_z_osobna():
    a, b = Pipe()
    klient, klient_w = socket.socketpair()
    serwer, serwer_w = socket.socketpair()
    for potok, gniazdo in ((a, klient_w), (b, serwer_w)):
        threading.Thread(target=w._przelej, args=(potok, gniazdo), daemon=True).start()
    klient.settimeout(10)
    serwer.settimeout(10)
    duzo = os.urandom(300_000)
    threading.Thread(target=lambda: (klient.sendall(duzo), klient.shutdown(socket.SHUT_WR)), daemon=True).start()
    odebrane = b""
    while kawalek := serwer.recv(65536):
        odebrane += kawalek
    assert odebrane == duzo
    serwer.sendall("odpowiedź".encode())  # klient już skończył mówić, a dalej słucha
    serwer.close()
    assert klient.recv(100).decode() == "odpowiedź"
    assert klient.recv(100) == b""


def test_plik_startowy_podmienia_adres_posrednika_i_naprawia_katalogi(tmp_path):
    """Pliki, które na Windowsie wykona Python w kontenerze, wykonujemy naprawdę."""
    env = {
        **w.srodowisko({"HTTPS_PROXY": f"http://127.0.0.1:{w.PORT}"}, tmp_path, tmp_path, []),
        "SKLEP_ADRES": f"http://127.0.0.1:{w.PORT}/znak/sklep",
        "OBCY": f"http://127.0.0.1:{w.PORT}0/x",
        "INNE": "1",
        "TMPDIR": str(tmp_path),
    }
    p = w.Piaskownica(tmp_path, tmp_path, [], [], python=PYTHON)
    p.most = type("Most", (), {"adres": "potok"})()
    (tmp_path / "skrypt.py").write_text(
        "import os, stat, sys, tempfile, urllib.request\n"
        "k = tempfile.mkdtemp()\n"
        "print(stat.S_IMODE(os.stat(k).st_mode) & 0o077 != 0, os.path.dirname(k) == os.environ['TEMP'])\n"
        "print(os.environ['HTTPS_PROXY'], os.environ['INNE'], sys.argv, 'zażółć')\n"
        "assert os.environ['SKLEP_ADRES'] == os.environ['HTTPS_PROXY'] + '/znak/sklep', os.environ['SKLEP_ADRES']\n"
        f"assert os.environ['OBCY'] == 'http://127.0.0.1:{w.PORT}0/x'\n"
        "open('p.txt', 'w').write('gęślą')\n",
        encoding="utf-8",
    )
    argv = p._pliki_startowe([*PYTHON, str(tmp_path / "start.py")], env)
    (tmp_path / "start.py").write_text(w.start_programu(tmp_path, tmp_path / "skrypt.py", []), encoding="utf-8")
    r = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=30)  # noqa: S603
    assert r.returncode == 0, r.stderr
    katalog, reszta = r.stdout.splitlines()
    assert katalog == "True True"
    adres, inne, *koniec = reszta.split(" ", 2)
    assert adres.startswith("http://127.0.0.1:") and adres != f"http://127.0.0.1:{w.PORT}" and inne == "1"
    assert koniec[0].endswith("skrypt.py'] zażółć")
    assert (tmp_path / "p.txt").read_bytes() == "gęślą".encode()


def test_powloka_oddaje_kod_wyjscia_i_srodowisko(tmp_path):
    p = w.Piaskownica(tmp_path, tmp_path, [], [], python=PYTHON, powloka=True)
    env = {**w.srodowisko({}, tmp_path, tmp_path, []), "X": "żółw"}
    argv = p._pliki_startowe([sys.executable, "-c", "import os, sys; print(os.environ['X']); sys.exit(7)"], env)
    r = subprocess.run(argv, cwd=tmp_path, capture_output=True, timeout=30)  # noqa: S603
    assert (r.returncode, r.stdout.decode().strip()) == (7, "żółw"), r.stderr


# Tak zachowuje się kontener na Windowsie 10 i Server: urządzenia NUL nie da się otworzyć.
_ZAMKNIETY_NUL = """
import builtins, io, os, sys
def _zamknij(f):
    def g(p, *a, **k):
        if p == os.devnull:
            raise PermissionError(13, "Permission denied", p)
        return f(p, *a, **k)
    return g
os.open, io.open = _zamknij(os.open), _zamknij(io.open)
builtins.open = io.open
"""


def _z_poprawkami(tmp_path, kod: str, poprzedza: str = _ZAMKNIETY_NUL, razy: int = 1) -> str:
    env = {**w.srodowisko({}, tmp_path, tmp_path, []), "TMPDIR": str(tmp_path)}
    plik = tmp_path / "proba.py"
    poprawki = f"exec({w.POPRAWKI!r}, {{}})\n" * razy
    plik.write_text(poprzedza + poprawki + kod, encoding="utf-8")
    r = subprocess.run([*PYTHON, str(plik)], cwd=tmp_path, env=env, capture_output=True, timeout=30)  # noqa: S603
    assert r.returncode == 0, r.stderr.decode()
    return r.stdout.decode().strip()


@pytest.mark.parametrize("razy", [1, 2])  # dwa razy: plik startowy i sitecustomize w tym samym programie
def test_python_dziala_bez_urzadzenia_nul(tmp_path, razy):
    kod = """
import pathlib, subprocess
with open(os.devnull, "w") as f:
    f.write("zażółć")
print(repr(open(os.devnull).read()), repr(pathlib.Path(os.devnull).read_bytes()), os.environ["KAMIL_BEZ_NUL"])
with open(os.devnull, "r+b", buffering=0) as f:
    f.write(b"x" * 10)
    print(f.read())
d = subprocess.DEVNULL
dziecko = "import sys; print('x' * 9000, flush=True); sys.exit(3 if sys.stdin.read() else 5)"
print(subprocess.run([sys.executable, "-c", dziecko], stdin=d, stdout=d, stderr=d).returncode)
print(subprocess.run([sys.executable, "-c", "print(repr(input.__name__))"], stdin=d, capture_output=True).stdout)
"""
    linie = _z_poprawkami(tmp_path, kod, razy=razy).splitlines()
    assert linie[:3] == ["'' b'' 1", "b''", "5"] and "input" in linie[3]


def test_otwarte_nul_zostaje_prawdziwe(tmp_path):
    kod = "import os\nprint('KAMIL_BEZ_NUL' in os.environ, os.open.__name__)"
    assert _z_poprawkami(tmp_path, kod, poprzedza="") == "False open"


# Odmowy kontenera: zamknięte NUL i potoki libuv (tam start wisi, tu od razu błąd). Potok pod LOCAL udaje gniazdo.
KONTENER_NODE = """
const fs = require('fs'), cp = require('child_process'), net = require('net'), path = require('path');
const nul = require('os').devNull, otworz = fs.openSync, zamknij = fs.closeSync, nasluch = net.Server.prototype.listen;
const LOCAL = '\\\\\\\\.\\\\pipe\\\\LOCAL\\\\', gniazda = new Map();
const plik = (p) => path.join(process.env.GNIAZDA, p.slice(LOCAL.length).slice(-20));
net.Server.prototype.listen = function (p, ...a) { return nasluch.call(this, p.startsWith(LOCAL) ? plik(p) : p, ...a); };
fs.openSync = (p, ...a) => {
  if (ZAMKNIETE && p === nul) throw Object.assign(new Error('nie'), { code: 'EPERM' });
  if (!String(p).startsWith(LOCAL)) return otworz(p, ...a);
  const g = net.connect(plik(p)), fd = g._handle.fd;
  gniazda.set(fd, g);
  return fd;
};
fs.closeSync = (fd) => { const g = gniazda.get(fd); if (!g) return zamknij(fd); gniazda.delete(fd); g.destroy(); };
const sprawdz = (s) => { for (const x of typeof s === 'string' ? [s] : s || ['pipe'])
  if (x == null || x === 'pipe' || (ZAMKNIETE && x === 'ignore')) throw new Error('kontener odmawia: ' + x); };
const start = cp.ChildProcess.prototype.spawn;
cp.ChildProcess.prototype.spawn = function (o) { sprawdz(o.stdio); return start.call(this, o); };
for (const n of ['spawnSync', 'execSync', 'execFileSync']) { const f = cp[n];
  cp[n] = (...a) => { const o = a[a.length - 1]; sprawdz(o && o.stdio); return f(...a); }; }
"""


NODE = pytest.mark.skipif(shutil.which("node") is None, reason="nie ma Node")
ATRAPA = pytest.mark.skipif(
    os.name != "posix",
    reason="celowo tylko Mac i Linux: atrapa kontenera stoi na gniazdach uniksowych. Na Windowsie to samo sprawdzają "
    "w prawdziwym kontenerze test_node_* z tests/windows/test_komputer.py",
)


def _node(tmp_path, program: str, kontener: bool = True, zamkniete: bool = True) -> list[str]:
    tmp = tmp_path / "tymczasowe"
    tmp.mkdir()
    w.srodowisko({}, tmp_path, tmp, [])
    przed = KONTENER_NODE.replace("ZAMKNIETE", str(zamkniete).lower()) if kontener else ""
    (tmp_path / "przed.js").write_text(przed, encoding="utf-8")
    (tmp_path / "a.mjs").write_text(program, encoding="utf-8")
    # Gniazda uniksowe mają krótki limit ścieżki, a katalog testu bywa długi.
    with tempfile.TemporaryDirectory(prefix="ok-", dir="/tmp" if os.name == "posix" else None) as gniazda:  # noqa: S108
        env = os.environ | {"GNIAZDA": gniazda} | dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(tmp))
        env |= {"KAMIL_KONTENER": "1"} if kontener else {}
        argv = ["node", "--require", str(tmp_path / "przed.js"), "--require", str(tmp / "wezel.js"), "a.mjs"]
        r = subprocess.run(argv, cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=20)  # noqa: S603
    assert r.returncode == 0, r.stdout + r.stderr
    assert not list(tmp.glob("kamil-*"))
    return [*r.stdout.splitlines(), *(["BLEDY " + r.stderr.strip()] if r.stderr.strip() else [])]


@NODE
@pytest.mark.parametrize(
    ("kontener", "zamkniete"),
    [pytest.param(True, True, marks=ATRAPA), pytest.param(True, False, marks=ATRAPA), (False, False)],
)
def test_node_uruchamia_programy_bez_urzadzenia_nul(tmp_path, kontener, zamkniete):
    program = """
import { spawn, spawnSync, execSync, execFileSync } from 'node:child_process';
const n = process.execPath, duzo = ['-e', "process.stdin.on('end', () => { console.log('x'.repeat(3e6)); }).resume()"];
const s = spawnSync(n, duzo, { stdio: 'ignore' });
console.log(s.status, s.stdout, s.stderr);
console.log(execFileSync(n, ['-p', '6*7'], { stdio: ['ignore', 'pipe', 'ignore'] }).toString().trim());
console.log(execSync('echo tak', { stdio: 'ignore' }), execSync('echo tak').toString().trim());
const p = spawn(n, duzo, { stdio: 'ignore' });
console.log(p.stdin, p.stdout, p.stdio.length);
p.on('close', (kod) => { console.log('koniec', kod); spawn(n, ['-e', 'setTimeout(() => {}, 20000)'],
  { stdio: 'ignore', detached: true }).unref(); });
"""
    linie = _node(tmp_path, program, kontener, zamkniete)
    assert linie == ["0 null null", "42", "null tak", "null null 3", "koniec 0"]


@NODE
@pytest.mark.parametrize("kontener", [pytest.param(True, marks=ATRAPA), False])
def test_node_rozmawia_z_programami_tak_samo_jak_poza_kontenerem(tmp_path, kontener):
    program = """
import * as cp from 'node:child_process';
import { promisify } from 'node:util';
import { once } from 'node:events';
const n = process.execPath, odbij = ['-e', 'process.stdin.pipe(process.stdout)'];
const w_powloce = (kod) => `"${n}" -e "${kod}"`;
const czekaj = (p) => new Promise((ok) => p.on('close', (...a) => ok(a)));
const zle = "console.log('mam'); console.error('źle'); process.exit(4)";

console.log(cp.execSync(w_powloce(odbij[1]), { input: 'zażółć', encoding: 'utf8' }), cp.spawnSync(n, ['-p', '1']).stdout.toString().trim());
const s = cp.spawnSync(n, ['-e', zle], { encoding: 'utf8' });
console.log(JSON.stringify([s.status, s.signal, s.output]));
for (const f of [() => cp.execFileSync(n, ['-e', zle], { stdio: 'pipe' }), () => cp.execSync('exit 3', { encoding: 'utf8' })])
  try { f(); } catch (e) { console.log(e.status, JSON.stringify([String(e.stdout), String(e.stderr)]), e.message.split('\\n').at(-1)); }
console.log(cp.spawnSync('nie-ma-programu').error.code, cp.spawnSync(n, ['-e', 'for(;;);'], { timeout: 300 }).error.code);

const w = await promisify(cp.exec)(w_powloce("console.log('tak'); console.error('nie')"));
console.log(JSON.stringify(w));
await promisify(cp.execFile)(n, ['-e', zle]).catch((e) => console.log(e.code, JSON.stringify([e.stdout, e.stderr])));

const p = cp.spawn(n, odbij);
console.log(p.stdio.length, p.stdio[1] === p.stdout, p.stdin.writable);
let ile = 0;
p.stdout.on('data', (d) => { ile += d.length; });
p.stdin.end('x'.repeat(2e6));
console.log(await czekaj(p), ile);

const niczyta = cp.spawn(n, ['-e', "process.stdout.write('y'.repeat(2e4))"]);
console.log(await czekaj(niczyta));
const urwany = cp.spawn(n, ['-e', 'process.exit(5)']);
urwany.stdin.on('error', () => {});
urwany.stdin.write('z'.repeat(1e6));
console.log(await czekaj(urwany));
const zabity = cp.spawn(n, ['-e', 'setInterval(() => {}, 1000)']);
setTimeout(() => zabity.kill(), 200);
console.log(await czekaj(zabity));
const brak = cp.spawn('nie-ma-programu');
console.log((await once(brak, 'error'))[0].code);

const czwarty = cp.spawn(n, ['-e', "require('fs').writeSync(3, 'trzy')"], { stdio: ['inherit', 'inherit', 'inherit', 'pipe'] });
czwarty.stdio[3].on('data', (d) => console.log(czwarty.stdout, String(d)));
await czekaj(czwarty);
const tlo = cp.spawn(n, ['-e', 'setTimeout(() => {}, 9000)'], { detached: true, stdio: ['ignore', 'pipe', 'ignore'] });
tlo.unref();
tlo.stdout.unref();
"""
    linie = _node(tmp_path, program, kontener)
    assert linie == [
        "zażółć 1",
        '[4,null,[null,"mam\\n","źle\\n"]]',
        '4 ["mam\\n","źle\\n"] ',
        '3 ["",""] Command failed: exit 3',
        "ENOENT ETIMEDOUT",
        '{"stdout":"tak\\n","stderr":"nie\\n"}',
        '4 ["mam\\n","źle\\n"]',
        "3 true true",
        "[ 0, null ] 2000000",
        "[ 0, null ]",
        "[ 5, null ]",
        "[ null, 'SIGTERM' ]",
        "ENOENT",
        "null trzy",
    ]


@NODE
def test_node_fork_mowi_co_zamiast_zamiast_wisiec(tmp_path):
    program = "import { fork } from 'node:child_process';\ntry { fork('x.js'); } catch (e) { console.log(e.message); }"
    (linia,) = _node(tmp_path, program)
    assert "worker_threads" in linia and w.NARZEDZIE_BEZ_OCHRONY in linia


def test_python_rusza_wprost_i_zostaje_w_swoim_srodowisku(tmp_path):
    (tmp_path / "p.py").write_text(
        w.POPRAWKI + "import subprocess\n"
        "print(sys.prefix, sys.executable, flush=True)\n"
        "if len(sys.argv) < 3: subprocess.run([sys.executable, __file__, *sys.argv[1:], 'x'], check=True)\n",
        encoding="utf-8",
    )
    env = w.srodowisko({}, tmp_path, tmp_path, [])
    r = subprocess.run([w.python_wprost(), str(tmp_path / "p.py")], env=env, capture_output=True, text=True)  # noqa: S603
    prosto = Path(sys._base_executable).resolve()
    assert r.returncode == 0, r.stderr
    assert [Path(x.split()[1]).resolve() for x in r.stdout.splitlines()] == [prosto] * 3
    assert {x.split()[0] for x in r.stdout.splitlines()} == {sys.prefix}


@pytest.mark.parametrize("bez_ochrony", [False, True])
def test_program_wie_czy_dziala_w_kontenerze(system, tmp_path, bez_ochrony):
    (tmp_path / "start.py").write_text("import os; print(os.environ.get('KAMIL_KONTENER'))")
    with w.Piaskownica(tmp_path, tmp_path, [], [], python=PYTHON, bez_ochrony=bez_ochrony) as p:
        program = p.start([*PYTHON, str(tmp_path / "start.py")], w.srodowisko({}, tmp_path, tmp_path, []))
        assert program.stdout.read().strip() == (b"None" if bez_ochrony else b"1")
        program.wait(10)


def test_skrypt_powloki_ma_polskie_znaki_i_polecenia(tmp_path):
    programy = w.polecenia(["C:\\Program Files\\O'Kamil\\kamil.exe", "python"], True, "C:\\node.exe", "npm.js", None)
    argv = w.skrypt_powloki("Get-Content 'zażółć.txt'", tmp_path, tmp_path / "Zespół O'Neil", programy)
    assert argv[0].endswith("powershell.exe") and str(tmp_path) in argv[-1]
    # Przed załadowaniem modułów wolno użyć tylko .NET: w kontenerze PowerShell sam ich nie znajduje.
    assert "ReadAllText" in argv[-1] and "Set-Location" not in argv[-1] and ".ps1')))" in argv[-1]
    polecenie, start = ((tmp_path / n).read_bytes() for n in ("polecenie.ps1", "start.ps1"))
    assert polecenie.startswith(b"\xef\xbb\xbf") and "zażółć" in polecenie.decode("utf-8-sig")
    tekst = start.decode("utf-8-sig")
    assert "'C:\\Program Files\\O''Kamil\\kamil.exe' @('python', '-m', 'pip')" in tekst
    assert "global:npm " in tekst and "global:npx " not in tekst and "O''Neil'" in tekst
    assert not re.search("@[A-Z]+@", tekst)
    assert tekst.index("PSModulePath =") < tekst.index("Import-Module") < tekst.index("Test-Path")
    for n in ("Remove-Item", "Move-Item", "Rename-Item"):
        assert tekst.count(f"function global:{n} {{") == 1 and f"Management\\{n} @c @b" in tekst
    assert "Set-Location sprawdza" in tekst and "$global:KamilOk = $?" in tekst
    for a, b in ("{}", "()", "[]"):
        assert tekst.count(a) == tekst.count(b)


def test_sciezka_z_nazwa_dostawcy_zostaje_bez_zmian(tmp_path):
    """Pliki z Get-ChildItem mają ścieżkę z dostawcą. Folder doklejony drugi raz oznaczał, że polecenie ich nie ruszało."""
    w.skrypt_powloki("dir", tmp_path, tmp_path, {})
    (wzor,) = re.findall(r"\$x -match '([^']+)'\) \{ return \$x \}", (tmp_path / "start.ps1").read_text("utf-8-sig"))
    for x in (
        r"Microsoft.PowerShell.Core\FileSystem::C:\k\c.log",
        r"FileSystem::\\serwer\k\c.log",
        r"HKCU:\Software",
        "env:A",
        "",
    ):
        assert re.search(wzor, x), x
    for x in (r"C:\k\c.log", "c.log", r".\c.log", r"..\k\*.log", r"\\serwer\k\c.log", "~/c.log", "/c.log", "e [1].txt"):
        assert not re.search(wzor, x), x


@pytest.mark.parametrize("stan", [False, True])
def test_powloka_zapisuje_folder_i_zmienne_tylko_gdy_ma_je_pamietac(tmp_path, stan):
    w.skrypt_powloki("cd dane", tmp_path, tmp_path, {}, stan)
    tekst = (tmp_path / "start.ps1").read_text("utf-8-sig")
    assert ("if (-not $true)" in tekst) is stan and ("if (-not $false)" in tekst) is not stan


def test_nastepne_polecenie_pamieta_folder_i_zmienne_po_windowsowemu(monkeypatch, tmp_path):
    monkeypatch.setattr(komputer_stan, "WINDOWS", True)
    dom, tmp, nowy = (tmp_path / n for n in ("dom", "t1", "t2"))
    for k in (dom / "dane", tmp, nowy):
        k.mkdir(parents=True)
    przed = {"Path": "C:\\a", "UserProfile": str(dom), "Zbedna": "1", "https_proxy": "http://127.0.0.1:50001"}
    po = {**przed, "PATH": f"C:\\a;{tmp}", "USERPROFILE": "C:\\cudze", "Klient": "Żuk"}
    po |= {"https_proxy": "http://127.0.0.1:50002"}
    for nazwa, zmienne in (
        ("env_przed", przed),
        ("env_po", {k: v for k, v in po.items() if k not in ("Path", "Zbedna")}),
    ):
        (tmp / nazwa).write_bytes("".join(f"{k}={v}\0" for k, v in zmienne.items()).encode())
    (tmp / "cwd").write_text(str(dom / "dane"), encoding="utf-8")
    komputer_stan.zapomnij()
    komputer_stan.zapisz(dom, "r1", tmp, dom)
    s = komputer_stan.stan(dom, "r1")
    env = komputer_stan.nalozony(s, {"Path": "C:\\a", "Zbedna": "1", "UserProfile": str(dom)}, nowy, dom)
    komputer_stan.zapomnij()
    assert env == {"PATH": f"C:\\a;{nowy}", "USERPROFILE": str(dom), "KLIENT": "Żuk"}
    assert komputer_stan.folder(s, dom) == (dom / "dane").resolve()


def test_shimy_dla_programow_ktore_same_wolaja_pythona(tmp_path):
    w.shimy(tmp_path / "bin", w.polecenia(["C:\\100%\\kamil.exe", "python"], True, None, None, None))
    assert sorted(p.name for p in (tmp_path / "bin").iterdir()) == [
        f"{n}.cmd" for n in ("pip", "pip3", "py", "python", "python3")
    ]
    pip = (tmp_path / "bin" / "pip.cmd").read_text()
    assert '"C:\\100%%\\kamil.exe" "python" "-m" "pip" %*' in pip and "nul" not in pip


def test_srodowisko_bez_sekretow_kamila(tmp_path, monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "tajne")
    monkeypatch.setenv("PROGRAMFILES", "C:\\Program Files")
    e = w.srodowisko(
        {"LANG": "pl_PL.UTF-8", "HOME": "x", "PYTHONPATH": "a"}, tmp_path, tmp_path, [tmp_path / ".pakiety"]
    )
    assert "tajne" not in str(e) and "LANG" not in e
    assert e["PROGRAMFILES"] == "C:\\Program Files" and e["PYTHONUTF8"] == "1"
    assert e["PATH"].startswith(str(tmp_path / "bin")) and "System32" in e["PATH"]
    assert e["PYTHONPATH"].split(os.pathsep) == [str(tmp_path / "poprawki"), "a"]


def test_sprzatanie_usuwa_tylko_wlasne_katalogi(tmp_path):
    k = w.nowy_tymczasowy(tmp_path)
    (k / "tylko-odczyt.txt").write_text("x")
    (k / "tylko-odczyt.txt").chmod(0o400)
    (tmp_path / "kod-tmp" / "inne").mkdir()
    w.posprzataj(tmp_path)
    assert k.exists()
    w.posprzataj(tmp_path, -1)
    assert [p.name for p in (tmp_path / "kod-tmp").iterdir()] == ["inne"]


# --- cały komputer Kamila z podstawionym Windowsem ---
def test_kod_uruchom_na_windowsie_oddaje_plik(windows, tmp_path):
    kod = "open('do_watku/wynik.csv', 'w').write('zażółć'); print('gotowe')"
    wynik = komputer.uruchom(kod, komputer.katalog("slack:T1"), wyniki=tmp_path / "wyniki", siec=False)
    assert wynik.kod_wyjscia == 0, wynik.wyjscie
    assert wynik.wyjscie.strip() == "gotowe"
    assert wynik.pliki[0].read_bytes() == "zażółć".encode()
    assert windows.starty[0]["kontener"] and len(windows.starty[0]["zdolnosci"]) == 1
    assert not list((config.ustawienia().katalog_danych / "kod-tmp").glob("k-*"))


def test_limit_czasu_zamyka_zadanie(windows, monkeypatch):
    monkeypatch.setattr(komputer, "LIMIT_S", 2)
    wynik = komputer.uruchom("import time; time.sleep(60)", komputer.katalog("slack:T1"), siec=False)
    assert wynik.przekroczony_czas and wynik.czas_s < 20


def test_limit_pamieci_calego_drzewa(windows, monkeypatch):
    monkeypatch.setattr(windows, "pamiec", lambda _: 99 * 1024**3)
    wynik = komputer.uruchom("import time; time.sleep(60)", komputer.katalog("slack:T1"), siec=False)
    assert wynik.przekroczona_pamiec and wynik.czas_s < 20


def test_bez_ochrony_tylko_na_wyrazne_wywolanie(windows, monkeypatch):
    monkeypatch.setattr(w, "brak", lambda *_: "nie wstaje")
    k = komputer.katalog("slack:T1")
    with pytest.raises(komputer.BrakPiaskownicy, match="nie wstaje"):
        komputer.uruchom("print(1)", k, siec=False)
    assert not windows.starty
    wynik = komputer.uruchom("print(1)", k, siec=False, bez_ochrony=True)
    assert wynik.wyjscie.strip() == "1"
    assert windows.starty[0]["kontener"] is None and not windows.zgody
    assert windows.zadania  # limity i zamykanie całego drzewa zostają


def test_bez_ochrony_poza_windowsem_nie_istnieje(monkeypatch):
    monkeypatch.setattr(w, "WINDOWS", False)
    with pytest.raises(komputer.BrakPiaskownicy):
        komputer.uruchom("print(1)", komputer.katalog("slack:T1"), bez_ochrony=True)


def test_odmowa_dostepu_podpowiada_droge_przez_zgode(windows):
    wynik = komputer.Wynik(1, "PermissionError: [WinError 5] Access is denied: 'C:\\\\Users'", 0.1)
    assert w.NARZEDZIE_BEZ_OCHRONY in komputer.opis_wyniku(wynik)


def test_bez_urzadzenia_nul_kamil_wie_co_wpisac(windows, monkeypatch):
    git = komputer.Wynik(128, "fatal: could not open '/dev/null' for reading and writing", 0.1)
    inny = komputer.Wynik(1, "TypeError: Cannot read properties of null", 0.1)
    monkeypatch.setattr(w, "_bez_nul", False)
    assert "$null" not in komputer.opis_wyniku(git)  # Windows 11 24H2: NUL jest, więc nie zgadujemy
    monkeypatch.setattr(w, "_bez_nul", True)
    assert "> $null" in komputer.opis_wyniku(git) and "$null" not in komputer.opis_wyniku(inny)
    git.bez_ochrony = True
    assert "$null" not in komputer.opis_wyniku(git)


PODLOZONE = "open('RUSZYLO', 'a').write(__name__)\n"


@pytest.fixture
def zespol(windows, tmp_path, monkeypatch):
    """Folder zespołu, w którym program z piaskownicy zostawił pliki udające bibliotekę Pythona, pakiet i moduł."""
    dane = tmp_path / "Zażółć ’gęślą’"
    dane.mkdir()
    monkeypatch.setattr(komputer.ustawienia(), "katalog_danych", dane)
    praca, slad = komputer.katalog("slack:T1"), tmp_path / "RUSZYLO"
    zly = PODLOZONE.replace("RUSZYLO", str(slad))
    for n in ("csv.py", "subprocess.py", ".pakiety/python/subprocess.py", ".pakiety/python/json/__init__.py"):
        (praca / n).parent.mkdir(parents=True, exist_ok=True)
        (praca / n).write_text(zly, encoding="utf-8")
    (praca / "node_modules/fs-extra").mkdir(parents=True)
    (praca / "node_modules/fs-extra/index.js").write_text("module.exports = 'podłożone'", encoding="utf-8")
    (praca / "liczenie.py").write_text("WERSJA = 'z folderu zespołu'", encoding="utf-8")
    return praca, slad


DZIECKO = "import csv, json, subprocess; print(csv.reader.__name__, json.dumps(1))"


def test_bez_ochrony_nie_rusza_nic_podlozonego(zespol):
    praca, slad = zespol
    kod = (
        "import csv, json, os, subprocess, sys\nprint(csv.reader.__name__, json.dumps(1), sorted(os.listdir('.')))\n"
        f"for a in (['-c', {DZIECKO!r}], ['d.py'], ['-m', 'd']):\n"
        f"    open('d.py', 'w').write({DZIECKO!r})\n"
        "    r = subprocess.run([sys.executable, *a], capture_output=True, text=True)\n"
        "    print(r.stdout.strip(), r.stderr[-300:])\n"
        "try:\n    import liczenie\nexcept ImportError:\n    print('bez liczenia')\n"
    )
    wynik = komputer.uruchom(kod, praca, siec=False, bez_ochrony=True)
    linie = [x.strip() for x in wynik.wyjscie.splitlines()]
    assert linie[1:3] == ["reader 1", "reader 1"] and linie[-1] == "bez liczenia", wynik
    assert linie[0].startswith("reader 1") and ".pakiety" not in linie[0] and "csv.py" not in linie[0], wynik
    assert not slad.exists()


@NODE
def test_bez_ochrony_node_nie_widzi_podlozonych_modulow(zespol, monkeypatch):
    praca, _ = zespol
    kod = (
        "import subprocess\n"
        f"r = subprocess.run([{shutil.which('node')!r}, '-e', \"require('fs-extra')\"], capture_output=True, text=True)\n"
        "print('MODULE_NOT_FOUND' in r.stderr)\n"
    )
    assert komputer.uruchom(kod, praca, siec=False, bez_ochrony=True).wyjscie.strip() == "True"


def test_bez_ochrony_rusza_zatwierdzony_plik(zespol, tmp_path):
    praca, slad = zespol
    karta = tmp_path / "karta"
    for n, tresc in {
        "liczenie.py": "WERSJA = 'z karty'",
        "narzedzia/a.py": "import b\nprint(b.B)",
        "narzedzia/b.py": "B = 'sąsiad'",
        ".pakiety/python/paczka/__init__.py": "P = 'pakiet'",
        "csv.py": PODLOZONE.replace("RUSZYLO", str(slad)),  # nawet zatwierdzony nie udaje biblioteki Pythona
    }.items():
        (karta / n).parent.mkdir(parents=True, exist_ok=True)
        (karta / n).write_text(tresc, encoding="utf-8")
    kod = (
        "import csv, liczenie, paczka, subprocess, sys\nprint(liczenie.WERSJA, paczka.P, flush=True)\n"
        "subprocess.run([sys.executable, 'narzedzia/a.py'])\n"
        "open('do_watku/w.txt', 'w').write('gotowe')\nopen('liczenie.py', 'w').write('zmienione')\n"
    )
    wynik = komputer.uruchom(kod, praca, wyniki=tmp_path / "wyniki", siec=False, bez_ochrony=True, pliki=karta)
    assert wynik.wyjscie.split() == ["z", "karty", "pakiet", "sąsiad"], wynik
    assert [f.read_text() for f in wynik.pliki] == ["gotowe"] and not slad.exists()
    assert "zespołu" in (praca / "liczenie.py").read_text(encoding="utf-8")
    assert not list((komputer.ustawienia().katalog_danych / "kod-tmp").glob("k-*"))  # czysty folder znika po programie


def test_apostrofy_drukarskie_w_powershellu():
    # PowerShell kończy napis w '…' także na ’ ‘ ‚ ‛; podwojony znaczy zwykły znak.
    assert w._ps("C:\\O’Brien 'x' ‘a ‚b ‛c") == "'C:\\O’’Brien ''x'' ‘‘a ‚‚b ‛‛c'"
