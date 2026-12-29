"""Pliki, które dokładamy do programu oddawanego na inny komputer: `uruchom.py` albo `uruchom.mjs`.

Człowiek podaje jedno polecenie, a one robią resztę: wybierają wolny adres (8000 i 3000 bywają zajęte, także przez
OpenKamil), instalują brakujące pakiety obok programu, czekają, aż odpowie, i otwierają przeglądarkę. Działają bez
OpenKamila, więc nie mogą z niego nic importować, a `uruchom.py` ma ruszyć także na starszym Pythonie.
"""

from __future__ import annotations

NAZWA_PY = "uruchom.py"
NAZWA_JS = "uruchom.mjs"
FOLDER = "uruchamianie"  # wstawka pilnująca portu i opis programu; obok nich leżą instalowane pakiety

PYTHON = r'''"""Uruchamia program i otwiera go w przeglądarce. / Starts the app and opens it in the browser."""

import hashlib
import json
import os
import re
import runpy
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser

TU = os.path.dirname(os.path.abspath(__file__))
OBOK = os.path.join(TU, "uruchamianie")
PAKIETY = os.path.join(OBOK, "pakiety-%d.%d" % sys.version_info[:2])


def powiedz(pl, en):
    print("\n%s\n%s\n" % (pl, en), flush=True)


def koniec(pl, en):
    powiedz(pl, en)
    if os.name == "nt" and sys.stdin and sys.stdin.isatty():
        input("Enter...")
    raise SystemExit(1)


def python():
    if getattr(sys, "frozen", False):
        import shutil

        return shutil.which("python3") or sys.executable
    return sys.executable


def zainstaluj():
    spis = os.path.join(TU, "requirements.txt")
    if not os.path.isfile(spis):
        return
    with open(spis, "rb") as f:
        skrot = hashlib.sha256(f.read()).hexdigest()
    znak = os.path.join(PAKIETY, ".gotowe")
    try:
        with open(znak) as f:
            if f.read() == skrot:
                return
    except OSError:
        pass
    powiedz("Pierwsze uruchomienie: pobieram potrzebne dodatki.", "First start: downloading what the app needs.")
    polecenie = [python(), "-m", "pip", "install", "--quiet", "--upgrade", "--target", PAKIETY, "-r", spis]
    if subprocess.call(polecenie):
        koniec(
            "Nie udało się pobrać dodatków. Sprawdź internet i uruchom jeszcze raz.",
            "The download failed. Check the internet connection and start again.",
        )
    with open(znak, "w") as f:
        f.write(skrot)


def wolne_porty(ile=3):
    gniazda = [socket.socket() for _ in range(ile)]
    try:
        for g in gniazda:
            g.bind(("127.0.0.1", 0))
        return [g.getsockname()[1] for g in gniazda]
    finally:
        for g in gniazda:
            g.close()


def klucz():
    plik = os.path.join(OBOK, "klucz.txt")
    try:
        with open(plik) as f:
            return f.read().strip()
    except OSError:
        k = secrets.token_hex(32)
        with open(os.open(plik, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            f.write(k)
        return k


def srodowisko():
    if not os.environ.get("KAMIL_PORTY"):
        os.environ["KAMIL_PORTY"] = ",".join(map(str, wolne_porty()))
    porty = [int(p) for p in os.environ["KAMIL_PORTY"].split(",")]
    os.environ["KAMIL_SPIS_PORTOW"] = tempfile.mkdtemp(prefix="porty-")
    os.environ["PORT"] = str(porty[0])
    for i, p in enumerate(porty[1:], 2):
        os.environ["PORT_%d" % i] = str(p)
    os.environ["HOST"] = "127.0.0.1"
    for n in ("SECRET_KEY", "SESSION_SECRET"):
        os.environ.setdefault(n, klucz())
    for n in ("PYTHONPATH", "KAMIL_PYTHONPATH"):  # procesy, które program sam uruchomi
        stare = os.environ.get(n)
        if stare or n == "PYTHONPATH":
            os.environ[n] = os.pathsep.join(x for x in (PAKIETY, OBOK, stare) if x)
    return porty


def otworz(porty):
    koniec_o = time.time() + 120
    while time.time() < koniec_o:
        for p in porty:
            adres = "http://127.0.0.1:%d/" % p
            try:
                urllib.request.build_opener(urllib.request.ProxyHandler({})).open(adres, timeout=5).close()
            except urllib.error.HTTPError:
                pass  # odpowiada, choćby prośbą o zalogowanie
            except (OSError, ValueError):
                continue
            adres = "http://localhost:%d" % p
            powiedz(
                "Gotowe: %s\nTo okno zostaw otwarte. Żeby zamknąć program, naciśnij Ctrl+C." % adres,
                "Ready: %s\nKeep this window open. To stop the app, press Ctrl+C." % adres,
            )
            webbrowser.open(adres)
            return
        time.sleep(0.2)


def podstaw(tekst):
    return re.sub(
        r"\$(?:\{(\w+)(?::-[^}]*)?\}|(\w+))", lambda m: os.environ.get(m.group(1) or m.group(2), ""), tekst
    )


def krok(argumenty, zmienne, ostatni):
    os.environ.update((n, podstaw(w)) for n, w in zmienne.items())
    argumenty = [podstaw(a) for a in argumenty]
    if not ostatni:
        if subprocess.call([python()] + argumenty):
            raise SystemExit(1)
        return
    if argumenty[0] == "-m":
        sys.argv = argumenty[1:]
        sys.path.insert(0, TU)
        runpy.run_module(argumenty[1], run_name="__main__", alter_sys=True)
    else:
        plik = os.path.join(TU, argumenty[0])
        sys.argv = [plik] + argumenty[1:]
        sys.path.insert(0, os.path.dirname(plik))
        runpy.run_path(plik, run_name="__main__")


def main():
    if sys.version_info < (3, 9):
        koniec("Potrzebny jest nowszy Python: python.org/downloads", "A newer Python is needed: python.org/downloads")
    # Program w trybie podglądu zmian (np. Flask) uruchamia sam siebie jeszcze raz, już z innego folderu.
    ja = os.path.abspath(__file__)
    if hasattr(sys, "orig_argv"):
        sys.orig_argv = [ja if a and os.path.abspath(a) == ja else a for a in sys.orig_argv]
    os.chdir(TU)
    with open(os.path.join(OBOK, "program.json"), encoding="utf-8") as f:
        opis = json.load(f)
    for folder in opis["foldery"]:
        os.makedirs(folder, exist_ok=True)
    zainstaluj()
    porty = srodowisko()
    sys.path[:] = [x for x in sys.path if os.path.abspath(x or ".") != TU]
    sys.path.insert(0, PAKIETY)
    runpy.run_path(os.path.join(OBOK, "sitecustomize.py"))
    if not os.environ.get("KAMIL_OTWARTE"):
        os.environ["KAMIL_OTWARTE"] = "1"
        threading.Thread(target=otworz, args=(porty,), daemon=True).start()
    for i, k in enumerate(opis["kroki"], 1):
        try:
            krok(k["argumenty"], k["zmienne"], i == len(opis["kroki"]))
        except KeyboardInterrupt:
            return
        except (SyntaxError, ImportError, TypeError, AttributeError):
            if list(sys.version_info[:2]) < opis["python"]:
                import traceback

                traceback.print_exc()
                wersja = "%d.%d" % tuple(opis["python"])
                koniec(
                    "Program sprawdzono na Pythonie %s, a tu jest starszy. Pobierz nowy: python.org/downloads" % wersja,
                    "The app was tested on Python %s and this one is older. Get it: python.org/downloads" % wersja,
                )
            raise


if __name__ == "__main__":
    main()
'''

NODE = r"""// Uruchamia program i otwiera go w przeglądarce. / Starts the app and opens it in the browser.
import { spawn, spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const TU = path.dirname(fileURLToPath(import.meta.url));
const OBOK = path.join(TU, 'uruchamianie');
const WINDOWS = process.platform === 'win32';
const env = process.env;
const powiedz = (pl, en) => console.log(`\n${pl}\n${en}\n`);
process.chdir(TU);
const opis = JSON.parse(fs.readFileSync(path.join(OBOK, 'program.json'), 'utf8'));
for (const f of opis.foldery) fs.mkdirSync(f, { recursive: true });

if (opis.pakiety && !fs.existsSync('node_modules')) {
  powiedz('Pierwsze uruchomienie: pobieram potrzebne dodatki.', 'First start: downloading what the app needs.');
  const w = spawnSync('npm', ['install', '--no-audit', '--no-fund', '--loglevel=error'], { stdio: 'inherit', shell: WINDOWS });
  if (w.status !== 0) {
    fs.rmSync('node_modules', { recursive: true, force: true });
    powiedz('Nie udało się pobrać dodatków. Sprawdź internet i uruchom jeszcze raz.',
      'The download failed. Check the internet connection and start again.');
    process.exit(1);
  }
}

const wolny = () => new Promise((ok, zle) => {
  const s = net.createServer().once('error', zle);
  s.listen(0, '127.0.0.1', () => ok({ port: s.address().port, s }));
});
if (!env.KAMIL_PORTY) {
  const gniazda = [await wolny(), await wolny(), await wolny()];
  await Promise.all(gniazda.map((g) => new Promise((ok) => g.s.close(ok))));
  env.KAMIL_PORTY = gniazda.map((g) => g.port).join(',');
}
const porty = env.KAMIL_PORTY.split(',').map(Number);
porty.forEach((p, i) => { env[i ? `PORT_${i + 1}` : 'PORT'] = String(p); });
env.KAMIL_SPIS_PORTOW = fs.mkdtempSync(path.join(os.tmpdir(), 'porty-'));
env.HOST = '127.0.0.1';
const plikKlucza = path.join(OBOK, 'klucz.txt');
if (!fs.existsSync(plikKlucza)) fs.writeFileSync(plikKlucza, randomBytes(32).toString('hex'), { mode: 0o600 });
const klucz = fs.readFileSync(plikKlucza, 'utf8').trim();
env.SECRET_KEY ||= klucz;
env.SESSION_SECRET ||= klucz;
const wstawka = path.join(OBOK, 'start.cjs').replaceAll('\\', '/');
env.NODE_OPTIONS = `${env.NODE_OPTIONS || ''} --require "${wstawka}"`.trim();
const sciezka = Object.keys(env).find((n) => n.toUpperCase() === 'PATH') || 'PATH';
env[sciezka] = [path.join(TU, 'node_modules', '.bin'), env[sciezka]].join(path.delimiter);

const podstaw = (t) => t.replace(/\$(?:\{(\w+)(?::-[^}]*)?\}|(\w+))/g, (_, a, b) => env[a || b] ?? '');
const przygotuj = (k) => {
  for (const [n, w] of Object.entries(k.zmienne)) env[n] = podstaw(w);
  const a = k.argumenty.map(podstaw);
  if (a[0] === 'node') return [process.execPath, a.slice(1), { stdio: 'inherit' }];
  return [a[0], WINDOWS ? a.slice(1).map((x) => `"${x}"`) : a.slice(1), { stdio: 'inherit', shell: WINDOWS }];
};
for (const k of opis.kroki.slice(0, -1)) {
  const w = spawnSync(...przygotuj(k));
  if (w.status !== 0) process.exit(w.status || 1);
}
const program = spawn(...przygotuj(opis.kroki.at(-1)));
let dziala = true;
program.on('error', (e) => { console.error(String(e)); process.exit(1); });
program.on('exit', (kod) => { dziala = false; process.exit(kod ?? 0); });
for (const s of ['SIGINT', 'SIGTERM']) process.on(s, () => program.kill(s));

const odpowiada = async (p) => {
  try { await fetch(`http://127.0.0.1:${p}/`, { redirect: 'manual', signal: AbortSignal.timeout(5000) }); return true; }
  catch { return false; }
};
const otworz = (adres) => {
  const [co, ...a] = env.BROWSER ? [env.BROWSER, adres] : WINDOWS ? ['cmd', '/c', 'start', '', adres]
    : [process.platform === 'darwin' ? 'open' : 'xdg-open', adres];
  const czyste = { ...env };
  delete czyste.NODE_OPTIONS;
  spawn(co, a, { stdio: 'ignore', detached: true, env: czyste }).on('error', () => {}).unref();
};
szukaj: for (const koniec = Date.now() + 120000; dziala && Date.now() < koniec;) {
  for (const p of porty) {
    if (!(await odpowiada(p))) continue;
    const adres = `http://localhost:${p}`;
    powiedz(`Gotowe: ${adres}\nTo okno zostaw otwarte. Żeby zamknąć program, naciśnij Ctrl+C.`,
      `Ready: ${adres}\nKeep this window open. To stop the app, press Ctrl+C.`);
    otworz(adres);
    break szukaj;
  }
  await new Promise((ok) => setTimeout(ok, 200));
}
"""

WINDOWS_PY = """@echo off\r\ncd /d "%~dp0"\r\nwhere py >nul 2>nul\r\nif errorlevel 1 (python uruchom.py) else (py -3 uruchom.py)\r\nif errorlevel 1 pause\r\n"""
WINDOWS_JS = """@echo off\r\ncd /d "%~dp0"\r\nnode uruchom.mjs\r\nif errorlevel 1 pause\r\n"""
