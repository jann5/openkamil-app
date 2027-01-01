"""Własny program projektu (polecenie „start” z projekt.json), który działa w piaskownicy i odpowiada przeglądarce.

Program słucha tylko na tym komputerze i tylko na portach, które mu przydzielimy. Reguła piaskownicy na Macu nie odróżnia
adresu 127.0.0.1 od 0.0.0.0, więc:
- Node i Python dostają na starcie małą wstawkę, która każde słuchanie kieruje na 127.0.0.1 i na przydzielony port.
  Dzięki temu gotowe przykłady z portem 3000 albo 8000 wpisanym na stałe działają bez poprawek;
- sprawdzamy, na czym program naprawdę słucha, i zatrzymujemy go, gdy byłby widoczny w sieci lokalnej.
Na Linuksie piaskownica ma własną sieć, więc z zewnątrz program i tak jest niewidoczny (komputer_linux).

Program zasypia po pół godzinie bez odwiedzin i budzi się przy następnym wejściu na stronę (bramka.py). Po restarcie
OpenKamil też wstaje dopiero wtedy.
"""

from __future__ import annotations

import atexit
import logging
import re
import shlex
import socket
import subprocess  # noqa: S404 - stałe argv: lsof
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from openkamil import komputer, komputer_linux, pamiec_procesow
from openkamil.pamiec import BladPamieci
from openkamil.projekty import rejestr
from openkamil.projekty.rejestr import PROBA, Projekt, Ustawienia, ustawienia_projektu

log = logging.getLogger(__name__)

START_S = 60  # tyle czekamy, aż program zacznie odpowiadać
BUDOWANIE_S = 300
ZYCIE_S = 12 * 3600
BEZCZYNNY_S = 30 * 60
RAZEM = 3  # tyle programów projektów naraz; ponad to zasypia najdawniej odwiedzany
KONIEC_S = 2.0
PORTOW = 3
DZIENNIK = 6000
PONOWNIE_S = 10  # tyle po nieudanym starcie strona pokazuje błąd zamiast próbować od nowa
LSOF = "/usr/sbin/lsof"
_KOLORY = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")  # kolory terminala w dzienniku: Kamil i człowiek czytają zwykły tekst

# Porty dla programu: jeden wybrany w kodzie na stałe zamieniamy na przydzielony. Wybór leży w katalogu tymczasowym, bo
# projekt może mieć kilka procesów (strona i API), a każdy ma dostać inny port. Nazwę localhost tłumaczą wstawki, bo
# piaskownica na Macu nie rozmawia z systemowym DNS, a pyta o nią niemal każde narzędzie do stron (np. Vite).
_NODE = r"""'use strict';
const net = require('net'), fs = require('fs'), path = require('path');
const porty = (process.env.KAMIL_PORTY || '').split(',').filter(Boolean).map(Number);
const spis = process.env.KAMIL_SPIS_PORTOW;
const zmienna = (p) => 'PORT' + (porty.indexOf(p) ? '_' + (porty.indexOf(p) + 1) : '');
function przydziel(chce) {
  if (porty.includes(chce)) return chce;
  const zapis = path.join(spis, 'chce-' + chce);
  try { return Number(fs.readFileSync(zapis, 'utf8')); } catch {}
  for (const p of porty) {
    try { fs.mkdirSync(path.join(spis, 'port-' + p)); } catch { continue; }
    try { fs.writeFileSync(zapis, String(p)); } catch {}
    console.error(`[OpenKamil] Port ${chce || 'dowolny'} zamieniony na ${p} ($${zmienna(p)}).`);
    return p;
  }
  return chce;
}
const listen = net.Server.prototype.listen;
net.Server.prototype.listen = function (...a) {
  const [o, cb] = net._normalizeArgs(a);
  if (!porty.length || o.path != null || o.fd != null || o._handle || o.handle) return listen.apply(this, a);
  const n = { ...o, port: przydziel(Number(o.port) || 0), host: '127.0.0.1' };
  delete n.ipv6Only;
  return cb ? listen.call(this, n, cb) : listen.call(this, n);
};
const dns = require('dns'), { lookup } = dns, obiecane = dns.promises.lookup;
const tutejsza = (n) => typeof n === 'string' && /^(.+\.)?localhost\.?$/i.test(n);
const wynik = (o) => { const a = { address: '127.0.0.1', family: 4 }; return o && o.all ? [a] : a; };
dns.lookup = function (nazwa, o, cb) {
  if (!tutejsza(nazwa)) return lookup.apply(this, arguments);
  const gotowe = typeof o === 'function' ? o : cb, w = wynik(o);
  process.nextTick(() => (Array.isArray(w) ? gotowe(null, w) : gotowe(null, w.address, w.family)));
  return {};
};
dns.promises.lookup = async function (nazwa, o) {
  return tutejsza(nazwa) ? wynik(o) : obiecane.apply(this, arguments);
};
require('module').syncBuiltinESMExports();
"""
_PYTHON = r"""import os as _os
import socket as _socket
import sys as _sys


def _start():
    porty = [int(p) for p in _os.environ.get("KAMIL_PORTY", "").split(",") if p]
    spis = _os.environ.get("KAMIL_SPIS_PORTOW", "")
    bind = _socket.socket.bind
    if not porty or getattr(bind, "openkamil", False):
        return

    def przydziel(chce):
        if chce in porty:
            return chce
        zapis = _os.path.join(spis, "chce-%s" % chce)
        try:
            with open(zapis) as f:
                return int(f.read())
        except (OSError, ValueError):
            pass
        for i, p in enumerate(porty):
            try:
                _os.mkdir(_os.path.join(spis, "port-%d" % p))
            except OSError:
                continue
            try:
                with open(zapis, "w") as f:
                    f.write(str(p))
            except OSError:
                pass
            print(
                "[OpenKamil] Port %s zamieniony na %d ($PORT%s)." % (chce or "dowolny", p, "_%d" % (i + 1) if i else ""),
                file=_sys.stderr,
                flush=True,
            )
            return p
        return chce

    def nowy(self, adres):
        if self.type == _socket.SOCK_STREAM and isinstance(adres, tuple) and len(adres) >= 2:
            if self.family == _socket.AF_INET:
                adres = ("127.0.0.1", przydziel(adres[1]))
            elif self.family == _socket.AF_INET6:
                adres = ("::1", przydziel(adres[1]))
        return bind(self, adres)

    nowy.openkamil = True
    _socket.socket.bind = nowy
    pytaj = _socket.getaddrinfo

    def adresy(host, *a, **k):
        nazwa = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        if isinstance(nazwa, str) and nazwa.rstrip(".").lower() == "localhost":
            host = "127.0.0.1"
        return pytaj(host, *a, **k)

    _socket.getaddrinfo = adresy


_start()
"""


class BladStartu(BladPamieci):
    """Program projektu nie działa. Tekst mówi dlaczego i co poprawić, `dziennik` to koniec tego, co wypisał."""

    def __init__(self, tekst: str, dziennik: str = "") -> None:
        super().__init__(f"{tekst}\n\nOstatnie linie programu:\n{dziennik}" if dziennik else tekst)
        self.powod, self.dziennik = tekst, dziennik


@dataclass
class Serwer:
    projekt: Projekt
    przebieg: komputer._Przebieg
    porty: tuple[int, ...]
    od: float = field(default_factory=time.monotonic)
    odwiedzony: float = field(default_factory=time.monotonic)
    otwarte: int = 0  # połączenia przeglądarki, które jeszcze trwają (np. WebSocket)
    tmp: Path | None = None
    port: int | None = None  # ten, na którym program odpowiada
    powod: str = ""  # czemu go zatrzymaliśmy
    wynik: komputer.Wynik | None = None
    skonczony: threading.Event = field(default_factory=threading.Event)

    def dziala(self) -> bool:
        return self.port is not None and not self.skonczony.is_set() and not self.przebieg.zatrzymaj.is_set()

    def dziennik(self, znakow: int = DZIENNIK) -> str:
        t = self.przebieg.wyjscie.ostatnie(znakow)
        return _KOLORY.sub("", t).replace(str(self.projekt.praca) + "/", "").strip()

    def polacz(self, czas_s: float = 10.0) -> socket.socket:
        if self.port is None:
            raise ConnectionRefusedError("program jeszcze nie odpowiada")
        return _polacz(self, self.port, czas_s)


_blokada = threading.Lock()
_serwery: dict[str, Serwer] = {}  # ostatni przebieg projektu, także skończony (jego dziennik się przyda)
_starty: dict[str, threading.Lock] = {}
_bledy: dict[str, tuple[float, BladStartu]] = {}
_wstaja: dict[str, threading.Event] = {}  # starty zaczęte wejściem człowieka na stronę
_sprzatanie = False


def _polacz(s: Serwer, port: int, czas_s: float) -> socket.socket:
    if pamiec_procesow.LINUX:
        if s.tmp is None:
            raise ConnectionRefusedError("program jeszcze nie ruszył")
        return komputer_linux.polacz_z_serwerem(s.tmp, port, czas_s)
    try:
        return socket.create_connection(("127.0.0.1", port), czas_s)
    except ConnectionRefusedError:
        return socket.create_connection(("::1", port), czas_s)


def _odpowiada(s: Serwer, port: int) -> bool:
    try:
        with _polacz(s, port, 1.0) as c:
            if not pamiec_procesow.LINUX:
                return True
            # Na Linuksie odbiera przelotka: gdy za nią nikt jeszcze nie słucha, od razu zamyka połączenie.
            c.settimeout(0.2)
            try:
                return c.recv(1) != b""
            except TimeoutError:
                return True
    except OSError:
        return False


def _na_czym_slucha(s: Serwer) -> list[tuple[str, int]] | None:
    """(adres, port) programu i jego potomków na Macu; None: nie da się sprawdzić."""
    proc = s.przebieg.proc
    if proc is None:
        return []
    try:
        out = subprocess.run(  # noqa: S603
            [LSOF, "-nP", "-a", "-g", str(proc.pid), "-iTCP", "-sTCP:LISTEN", "-Fn"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    wynik = []
    for linia in out.splitlines():
        if linia.startswith("n") and ":" in linia:
            adres, _, port = linia[1:].rpartition(":")
            if port.isdigit():
                wynik.append((adres, int(port)))
    return wynik


def _widoczny_w_sieci(s: Serwer) -> str:
    """Powód zatrzymania, gdy program słucha szerzej niż na tym komputerze; "" gdy wszystko dobrze."""
    if pamiec_procesow.LINUX:
        return ""
    slucha = _na_czym_slucha(s)
    if slucha is None:
        return "nie udało się sprawdzić, czy programu nie widać z sieci"
    for adres, port in slucha:
        if adres not in ("127.0.0.1", "[::1]"):
            return (
                f"program słuchał na „{adres}:{port}”, czyli byłby widoczny dla innych w sieci. Ustaw mu adres "
                "127.0.0.1 (zmienna HOST) i port z $PORT, a potem uruchom jeszcze raz"
            )
    return ""


def _wolne_porty() -> tuple[int, ...]:
    gniazda = []
    try:
        for _ in range(PORTOW):
            g = socket.socket()
            g.bind(("127.0.0.1", 0))
            gniazda.append(g)
        return tuple(g.getsockname()[1] for g in gniazda)
    finally:
        for g in gniazda:
            g.close()


def _skrypt(p: Projekt, polecenie: str, tmp: Path, limit_s: int) -> list[str]:
    return komputer._skrypt_powloki(
        f"cd {shlex.quote('./' + p.folder)} || exit 1\n{polecenie}", tmp, limit_s, praca=p.praca
    )


def _zmienne(s: Serwer, tmp: Path, env: dict[str, str]) -> dict[str, str]:
    """Port, adres i wstawki, które pilnują, na czym program słucha."""
    k = tmp / "serwer"
    (k / "porty").mkdir(parents=True)
    (k / "start.cjs").write_text(_NODE, encoding="utf-8")
    (k / "sitecustomize.py").write_text(_PYTHON, encoding="utf-8")
    s.tmp = tmp
    dodatkowe = {f"PORT_{i}": str(p) for i, p in enumerate(s.porty[1:], 2)}
    return {
        "PORT": str(s.porty[0]),
        "HOST": "127.0.0.1",
        **dodatkowe,
        "KAMIL_PORTY": ",".join(map(str, s.porty)),
        "KAMIL_SPIS_PORTOW": str(k / "porty"),
        "NODE_OPTIONS": f'--require "{k / "start.cjs"}"',
        "PYTHONPATH": f"{k}:{env.get('PYTHONPATH', '')}".rstrip(":"),
        "PYTHONUNBUFFERED": "1",
        "KAMIL_START_SERWERA": str(k / "sitecustomize.py"),
        "BROWSER": "none",  # narzędzia do stron próbują same otworzyć przeglądarkę
        **dict.fromkeys(("SECRET_KEY", "SESSION_SECRET"), rejestr.sekret(s.projekt.id)),
        **({"KAMIL_PROBA": "1"} if s.projekt.id.endswith(PROBA) else {}),
    }


def dzialajacy(id_: str) -> Serwer | None:
    s = _serwery.get(id_)
    return s if s is not None and s.dziala() else None


def ostatni(id_: str) -> Serwer | None:
    return _serwery.get(id_)


def zatrzymaj(id_: str, powod: str = "", czekaj_s: float = KONIEC_S + 8) -> bool:
    """True: program działał i już nie działa."""
    s = _serwery.get(id_)
    if s is None or s.skonczony.is_set():
        return False
    s.powod = s.powod or powod
    s.przebieg.zatrzymaj.set()
    s.skonczony.wait(czekaj_s)
    return True


def zatrzymaj_wszystkie() -> None:
    zywe = [i for i, s in list(_serwery.items()) if not s.skonczony.is_set()]
    for i in zywe:
        zatrzymaj(i, czekaj_s=0)
    for i in zywe:
        _serwery[i].skonczony.wait(KONIEC_S + 3)


def uruchom(p: Projekt, u: Ustawienia, *, od_nowa: bool = True) -> Serwer:
    """Startuje program i czeka, aż zacznie odpowiadać. BladStartu mówi, czemu się nie udało."""
    if not u.start:
        raise BladStartu("ten projekt nie ma polecenia „start”")
    komputer._wymagaj_piaskownicy()
    global _sprzatanie
    with _blokada:
        blokada = _starty.setdefault(p.id, threading.Lock())
        if not _sprzatanie:
            # Przy zwykłym zamknięciu programy dostają chwilę na dopisanie danych; po nagłym zabija je strażnik.
            _sprzatanie = True
            atexit.register(zatrzymaj_wszystkie)
    with blokada:
        if not od_nowa and (jest := dzialajacy(p.id)) is not None:
            return jest
        zatrzymaj(p.id)
        _zrob_miejsce(p.id)
        try:
            s = _wystartuj(p, u.start)
        except BladStartu as e:
            _bledy[p.id] = (time.monotonic(), e)
            raise
        _bledy.pop(p.id, None)
        return s


def obudz(p: Projekt) -> Serwer:
    """Dla bramki: działający program albo start z ustawień. Zaraz po nieudanym starcie oddaje ten sam błąd."""
    if (s := dzialajacy(p.id)) is not None:
        return s
    if (b := _bledy.get(p.id)) is not None and time.monotonic() - b[0] < PONOWNIE_S:
        raise b[1]
    return uruchom(p, ustawienia_projektu(p), od_nowa=False)


def obudz_w_tle(p: Projekt, czekaj_s: float) -> Serwer | None:
    """Jak `obudz`, ale czeka najwyżej `czekaj_s`. None: program dalej wstaje, więc człowiek widzi „uruchamiam”."""
    if (s := dzialajacy(p.id)) is not None:
        return s
    if (b := _bledy.get(p.id)) is not None and time.monotonic() - b[0] < PONOWNIE_S:
        raise b[1]
    with _blokada:
        if (koniec := _wstaja.get(p.id)) is None:
            koniec = _wstaja[p.id] = threading.Event()
            threading.Thread(target=_budz, args=(p, koniec), name=f"projekt-start-{p.id}", daemon=True).start()
    if not koniec.wait(czekaj_s):
        return None
    if (s := dzialajacy(p.id)) is None and (b := _bledy.get(p.id)) is not None:
        raise b[1]
    return s


def _budz(p: Projekt, koniec: threading.Event) -> None:
    try:
        obudz(p)
    except BladStartu:
        pass  # czeka w _bledy
    except BladPamieci as e:
        _bledy[p.id] = (time.monotonic(), BladStartu(str(e)))
    except Exception as e:
        log.exception("start projektu %s", p.id)
        _bledy[p.id] = (time.monotonic(), BladStartu(f"Programu nie udało się uruchomić ({type(e).__name__})."))
    finally:
        _wstaja.pop(p.id, None)
        koniec.set()


def wstaje(id_: str) -> bool:
    return id_ in _wstaja


def _zrob_miejsce(oprocz: str) -> None:
    dzialaja = sorted(
        (s for i, s in list(_serwery.items()) if i != oprocz and s.dziala()),
        key=lambda s: (not s.projekt.id.endswith(PROBA), s.odwiedzony),  # najpierw kopie do prób, potem strony ludzi
    )
    for s in dzialaja[: max(0, len(dzialaja) - RAZEM + 1)]:
        zatrzymaj(s.projekt.id, "ustąpił miejsca innemu projektowi")


def _wystartuj(p: Projekt, polecenie: str) -> Serwer:
    porty = _wolne_porty()
    przebieg = komputer._Przebieg(
        p.praca,
        p.praca / komputer.DO_WATKU,
        ZYCIE_S,
        powloka=True,
        siec=komputer.internet(),
        nasluch=porty,
        na_koniec_s=KONIEC_S,
    )
    s = Serwer(p, przebieg, porty)
    przebieg.zmienne = lambda tmp, env: _zmienne(s, tmp, env)
    _serwery[p.id] = s

    def praca() -> None:
        try:
            s.wynik = przebieg.wykonaj(lambda tmp: _skrypt(p, polecenie, tmp, ZYCIE_S))
        except Exception as e:
            log.exception("program projektu %s", p.id)
            s.powod = s.powod or f"nie udało się go uruchomić ({type(e).__name__})"
        finally:
            s.skonczony.set()

    threading.Thread(target=praca, name=f"projekt-{p.id}", daemon=True).start()
    koniec = time.monotonic() + START_S
    while time.monotonic() < koniec + przebieg.czekal_na_node_s and not s.skonczony.is_set():
        # Port, o który program prosi zmienną PORT, ma pierwszeństwo przed pozostałymi.
        if (port := next((x for x in porty if _odpowiada(s, x)), None)) is not None:
            if powod := _widoczny_w_sieci(s):
                zatrzymaj(p.id, powod)
                raise BladStartu(f"Zatrzymałem program: {powod}.", s.dziennik())
            s.port = port
            s.odwiedzony = time.monotonic()
            threading.Thread(target=_pilnuj, args=(s,), name=f"projekt-czuwanie-{p.id}", daemon=True).start()
            return s
        time.sleep(0.1)
    if not s.skonczony.is_set():
        zatrzymaj(p.id)
        raise BladStartu(
            f"Program działa, ale przez {START_S} s nie zaczął odpowiadać na porcie {porty[0]}. Ma słuchać na adresie "
            "127.0.0.1 i porcie ze zmiennej PORT, a samo „start” nie może się kończyć ani czekać na odpowiedź człowieka.",
            s.dziennik(),
        )
    raise BladStartu(_czemu_padl(s), s.dziennik())


def _czemu_padl(s: Serwer) -> str:
    w, t = s.wynik, s.dziennik()
    if s.powod:
        return f"Program się nie uruchomił: {s.powod}."
    if w is not None and (w.przekroczona_pamiec or w.zamkniety_przez_system):
        return "Program został zamknięty, bo brał za dużo pamięci komputera."
    if w is not None and w.przekroczone_miejsce:
        return "Program został zamknięty, bo folder zespołu przekroczył limit miejsca. Usuń niepotrzebne pliki."
    if "EPERM" in t and "listen" in t or "Operation not permitted" in t or "PermissionError" in t:
        return (
            "Program chciał słuchać na porcie, którego nie dostał, albo zapisać plik poza folderem zespołu. Port "
            "podaje zmienna PORT, adres to 127.0.0.1, a pliki ma zapisywać w folderze projektu."
        )
    if "command not found" in t or "Cannot find module" in t or "ModuleNotFoundError" in t:
        return "Programowi czegoś brakuje. Zainstaluj to w folderze projektu (np. npm install albo pip install)."
    kod = "" if w is None or w.kod_wyjscia is None else f" (kod {w.kod_wyjscia})"
    return f"Program skończył się od razu{kod}, a „start” ma działać, dopóki go nie zatrzymasz."


def _pilnuj(s: Serwer) -> None:
    """Dopóki program działa: usypia nieodwiedzany i zatrzymuje taki, który zacząłby słuchać szerzej."""
    while not s.skonczony.wait(15):
        if not s.otwarte and time.monotonic() - s.odwiedzony > BEZCZYNNY_S:
            zatrzymaj(s.projekt.id, "nikt go nie odwiedzał, więc zasnął; wstanie przy następnym wejściu na stronę")
            return
        if powod := _widoczny_w_sieci(s):
            zatrzymaj(s.projekt.id, powod)
            return


def zbuduj(p: Projekt, polecenie: str) -> komputer.Wynik:
    """Polecenie „budowanie” w folderze projektu (np. npm install && npm run build)."""
    komputer._wymagaj_piaskownicy()
    przebieg = komputer._Przebieg(
        p.praca, p.praca / komputer.DO_WATKU, BUDOWANIE_S, powloka=True, siec=komputer.internet()
    )
    return przebieg.wykonaj(lambda tmp: _skrypt(p, polecenie, tmp, BUDOWANIE_S))
