"""Bramka hostingu: każdy gość dostaje własny kontener z Kamilem (`openkamil brama`).

Po co: łączenie konta AI na naszym serwerze. Warunki OpenAI i Google (providers/policy.py) pozwalają nam uruchamiać ich
programy tylko w kontenerze dedykowanym jednej osobie, na jej koncie. Bramka:
- przyjmuje żądania `/ai/*` tylko od naszego Workera (sekret w nagłówku) i tylko z naszej strony (Origin),
- rozpoznaje gościa po losowym ciasteczku sesji (HttpOnly, Secure); identyfikator kontenera to skrót SHA-256 ciasteczka,
  więc nie da się dostać do cudzego kontenera bez jego ciasteczka,
- zakłada gościowi kontener `ok-gosc-<id>` z własnym woluminem (logowanie zostaje po restarcie), z limitem pamięci, CPU
  i procesów, bez uprawnień, z systemem plików tylko do odczytu; kontener nie ma portu na zewnątrz,
- przekazuje żądanie do API w kontenerze z sekretem kontenera (HMAC z sekretu bramki), który zna tylko bramka,
- zatrzymuje kontenery bezczynne od 30 minut, a kontener z woluminem (czyli logowanie) usuwa po 7 dniach bez użycia,
- przekaźnik logowania „serwer z aplikacją”: `/ai/przekaznik/<bilet>` przychodzi z aplikacji OpenKamil na komputerze
  osoby, bez ciasteczek. Bramka zna tylko skrót biletu, który kontener osoby wydał przy starcie logowania, i po nim kieruje
  żądanie do właściwego kontenera. Sam bilet jest uprawnieniem (losowy, jednorazowy, krótko ważny, sprawdza go kontener).

Bramka nie widzi tokenów ani kodów logowania inaczej niż jako przekazywane bajty; niczego nie zapisuje ani nie loguje
z treści żądań.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import logging
import re
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from openkamil.jezyk_okna import JezykOkna

log = logging.getLogger("openkamil.brama")

CIASTKO = "ok_gosc"
CIASTKO_DOSTEPU = "ok_dostep"
NAGLOWEK_WORKERA = "x-openkamil-brama"
NAGLOWEK_IP = "x-gosc-ip"
ETYKIETA = "openkamil.gosc"
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{40,64}$")
# Nagłówki, które przechodzą do kontenera osoby. Nic poza tym (ciasteczka i sekret Workera zostają w bramce).
PRZEPUSZCZANE = ("content-type", "x-openkamil")
MAX_CIALO = 16384
_BILET = re.compile(r"^[A-Za-z0-9_-]{40,64}$")
_START_PRZEKAZNIKA = re.compile(r"^(chatgpt|gemini)/logowanie$")
BILET_S = 900  # bramka pamięta skrót biletu najwyżej tyle (kontener i tak kończy logowanie po 10 minutach)
MAX_BILETOW = 1000


class UstawieniaBramy(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OPENKAMIL_BRAMA_", env_file=".env", extra="ignore")

    sekret_workera: SecretStr  # Worker podglądu dokleja go do każdego żądania /ai
    sekret: SecretStr  # z niego (HMAC) powstaje sekret każdego kontenera osoby
    # Kody dostępu rozdzielone przecinkami (serwer testowy tylko dla zespołu). Pusty: dostęp dla każdego gościa.
    # Wejście: jednorazowo otwórz <strona>/ai/wejdz?kod=<kod>, bramka zapisze ciasteczko na 30 dni.
    kody_dostepu: SecretStr | None = None
    origin: str  # adres strony, z której goście otwierają podgląd (ustawia wdrożenie, bez wartości domyślnej)
    obraz: str = "openkamil-osoba:latest"
    siec: str = "okpodglad"
    gniazdo_dockera: str = "/var/run/docker.sock"
    max_uruchomionych: int = 20  # kontenerów działających naraz (pamięć serwera)
    max_gosci: int = 200  # wszystkich kontenerów z logowaniem, także zatrzymanych (dysk)
    nowych_na_ip_na_godzine: int = 3
    pamiec_mb: int = 768
    procesory: float = 1.0
    bezczynny_stop_s: int = 1800
    bezczynny_usun_s: int = 7 * 24 * 3600


class BladDockera(Exception):
    pass


class _GniazdoUnix(http.client.HTTPConnection):
    def __init__(self, sciezka: str, timeout: float = 30):
        super().__init__("localhost", timeout=timeout)
        self._sciezka = sciezka

    def connect(self) -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(self.timeout)
        s.connect(self._sciezka)
        self.sock = s


class Docker:
    """Minimalny klient Docker Engine API przez gniazdo uniksowe (bez dodatkowych bibliotek)."""

    def __init__(self, gniazdo: str):
        self.gniazdo = gniazdo

    def _zapytaj(self, metoda: str, sciezka: str, cialo: dict | None = None, timeout: float = 30) -> tuple[int, object]:
        c = _GniazdoUnix(self.gniazdo, timeout)
        try:
            dane = json.dumps(cialo).encode() if cialo is not None else None
            c.request(metoda, sciezka, body=dane, headers={"Content-Type": "application/json"} if dane else {})
            r = c.getresponse()
            surowe = r.read()
        except OSError as e:
            raise BladDockera(f"docker: {type(e).__name__}") from None
        finally:
            c.close()
        try:
            return r.status, json.loads(surowe) if surowe else None
        except ValueError:
            return r.status, None

    def stan(self, nazwa: str) -> dict | None:
        kod, dane = self._zapytaj("GET", f"/containers/{quote(nazwa)}/json")
        if kod == 404:
            return None
        if kod != 200:
            raise BladDockera(f"inspect {kod}")
        return dane if isinstance(dane, dict) else None

    def utworz(self, nazwa: str, konfiguracja: dict) -> None:
        kod, dane = self._zapytaj("POST", f"/containers/create?name={quote(nazwa)}", konfiguracja)
        if kod not in (201, 409):  # 409: ktoś właśnie utworzył ten sam kontener (równoległe żądanie)
            raise BladDockera(f"create {kod}: {dane}")

    def uruchom(self, nazwa: str) -> None:
        kod, dane = self._zapytaj("POST", f"/containers/{quote(nazwa)}/start")
        if kod not in (204, 304):
            raise BladDockera(f"start {kod}: {dane}")

    def zatrzymaj(self, nazwa: str) -> None:
        self._zapytaj("POST", f"/containers/{quote(nazwa)}/stop?t=5", timeout=20)

    def usun(self, nazwa: str) -> None:
        self._zapytaj("DELETE", f"/containers/{quote(nazwa)}?force=true&v=true")
        self._zapytaj("DELETE", f"/volumes/{quote(nazwa)}?force=true")

    def lista(self) -> list[dict]:
        filtr = quote(json.dumps({"label": [ETYKIETA]}))
        kod, dane = self._zapytaj("GET", f"/containers/json?all=true&filters={filtr}")
        if kod != 200 or not isinstance(dane, list):
            raise BladDockera(f"list {kod}")
        return dane


@dataclass
class Brama:
    u: UstawieniaBramy
    docker: Docker
    ostatnio: dict[str, float] = field(default_factory=dict)  # id gościa -> ostatnie żądanie
    nowe_ip: dict[str, list[float]] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _zakladane: dict[str, threading.Lock] = field(default_factory=dict)
    bilety: dict[str, tuple[str, float]] = field(default_factory=dict)  # skrót biletu -> (id gościa, ważny do)

    # --- tożsamość gościa -------------------------------------------------------------------------
    @staticmethod
    def id_goscia(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()[:24]

    @staticmethod
    def nazwa(gid: str) -> str:
        return f"ok-gosc-{gid}"

    def sekret_kontenera(self, gid: str) -> str:
        return hmac.new(self.u.sekret.get_secret_value().encode(), gid.encode(), hashlib.sha256).hexdigest()

    # --- kontener gościa --------------------------------------------------------------------------
    def konfiguracja(self, gid: str) -> dict:
        n = self.nazwa(gid)
        return {
            "Image": self.u.obraz,
            "Env": [
                "OPENKAMIL_TRYB_DOSTAWCOW=kamil_hosted",
                "OPENKAMIL_KONTENER_DEDYKOWANY=true",
                "OPENKAMIL_WLASCICIEL_LOKALNY=gosc",
                f"OPENKAMIL_BRAMA_SEKRET={self.sekret_kontenera(gid)}",
            ],
            "Cmd": ["/app/.venv/bin/openkamil", "serwer", "--host", "0.0.0.0", "--port", "8000"],  # noqa: S104 (sieć wewnętrzna)
            "Labels": {ETYKIETA: "1"},
            "HostConfig": {
                "Mounts": [{"Type": "volume", "Source": n, "Target": "/dane"}],
                "Memory": self.u.pamiec_mb * 1024 * 1024,
                "MemorySwap": self.u.pamiec_mb * 1024 * 1024,
                "NanoCpus": int(self.u.procesory * 1e9),
                "PidsLimit": 256,
                "ReadonlyRootfs": True,
                "Tmpfs": {"/tmp": "rw,nosuid,nodev,size=128m"},  # noqa: S108
                "CapDrop": ["ALL"],
                "SecurityOpt": ["no-new-privileges:true"],
                "NetworkMode": self.u.siec,
                "RestartPolicy": {"Name": "no"},
            },
        }

    def _limit_ip(self, ip: str) -> None:
        teraz = time.time()
        with self._lock:
            lista = [t for t in self.nowe_ip.get(ip, []) if teraz - t < 3600]
            if len(lista) >= self.u.nowych_na_ip_na_godzine:
                raise HTTPException(429, "Za dużo nowych sesji z tego adresu. Spróbuj za godzinę.")
            lista.append(teraz)
            self.nowe_ip[ip] = lista

    def zapewnij(self, gid: str, ip: str) -> None:
        """Kontener gościa istnieje i działa (zakłada go przy pierwszym żądaniu)."""
        with self._lock:
            blokada = self._zakladane.setdefault(gid, threading.Lock())
        with blokada:
            n = self.nazwa(gid)
            st = self.docker.stan(n)
            if (st or {}).get("State", {}).get("Running"):
                return
            wszystkie = self.docker.lista()
            if sum(1 for k in wszystkie if k.get("State") == "running") >= self.u.max_uruchomionych:
                raise HTTPException(503, "Podgląd ma teraz komplet gości. Spróbuj za kilka minut.")
            if st is None:
                if len(wszystkie) >= self.u.max_gosci:
                    raise HTTPException(503, "Podgląd ma teraz komplet gości. Spróbuj za jakiś czas.")
                self._limit_ip(ip)
                self.docker.utworz(n, self.konfiguracja(gid))
                log.info("gość %s: nowy kontener", gid[:8])
            self.docker.uruchom(n)
            self._czekaj_na_zdrowie(n)

    def _czekaj_na_zdrowie(self, n: str, limit_s: float = 30) -> None:
        koniec = time.time() + limit_s
        while time.time() < koniec:
            try:
                c = http.client.HTTPConnection(n, 8000, timeout=2)
                c.request("GET", "/zdrowie")
                if c.getresponse().status == 200:
                    return
            except OSError:
                pass
            time.sleep(0.5)
        raise HTTPException(503, "Kamil dla Ciebie jeszcze się uruchamia. Spróbuj za chwilę.")

    def przekaz(
        self, gid: str, metoda: str, sciezka: str, naglowki: dict[str, str], cialo: bytes
    ) -> tuple[int, bytes, str]:
        h = {k: v for k, v in naglowki.items() if k in PRZEPUSZCZANE}
        h["X-OpenKamil-Brama"] = self.sekret_kontenera(gid)
        c = http.client.HTTPConnection(self.nazwa(gid), 8000, timeout=60)
        try:
            c.request(metoda, sciezka, body=cialo or None, headers=h)
            r = c.getresponse()
            return r.status, r.read(), r.getheader("content-type", "application/json")
        except OSError:
            raise HTTPException(502, "Kamil dla Ciebie nie odpowiada. Odśwież stronę za chwilę.") from None
        finally:
            c.close()

    # --- przekaźnik logowania ---------------------------------------------------------------------
    @staticmethod
    def _skrot(bilet: str) -> str:
        return hashlib.sha256(bilet.encode()).hexdigest()

    def zapamietaj_bilet(self, gid: str, tresc: bytes) -> None:
        """Odpowiedź kontenera na start logowania z metodą „aplikacja”: zapamiętujemy tylko skrót biletu i gościa."""
        try:
            bilet = json.loads(tresc).get("bilet")
        except (ValueError, AttributeError):
            return
        if not isinstance(bilet, str) or not _BILET.match(bilet):
            return
        teraz = time.time()
        with self._lock:
            for k in [k for k, (_, do) in self.bilety.items() if do < teraz]:
                del self.bilety[k]
            if len(self.bilety) >= MAX_BILETOW:
                self.bilety.pop(next(iter(self.bilety)))
            self.bilety[self._skrot(bilet)] = (gid, teraz + BILET_S)

    def gosc_biletu(self, bilet: str, zuzyj: bool = False) -> str:
        if not _BILET.match(bilet):
            raise HTTPException(404, "Ten link logowania jest nieważny.")
        with self._lock:
            wpis = self.bilety.pop(self._skrot(bilet), None) if zuzyj else self.bilety.get(self._skrot(bilet))
        if wpis is None or wpis[1] < time.time():
            raise HTTPException(404, "Ten link logowania jest nieważny albo wygasł. Kliknij „Połącz” jeszcze raz.")
        return wpis[0]

    # --- sprzątanie -------------------------------------------------------------------------------
    def sprzataj(self) -> None:
        teraz = time.time()
        for k in self.docker.lista():
            n = (k.get("Names") or ["/"])[0].lstrip("/")
            if not n.startswith("ok-gosc-"):
                continue
            gid = n.removeprefix("ok-gosc-")
            ostatnio = self.ostatnio.get(gid)
            if ostatnio is None:  # po restarcie bramki: liczymy od utworzenia albo zatrzymania kontenera
                ostatnio = self._czas_konca(n) or float(k.get("Created", teraz))
            if k.get("State") == "running" and teraz - ostatnio > self.u.bezczynny_stop_s:
                self.docker.zatrzymaj(n)
                log.info("gość %s: zatrzymany (bezczynny)", gid[:8])
            elif k.get("State") != "running" and teraz - ostatnio > self.u.bezczynny_usun_s:
                self.docker.usun(n)
                self.ostatnio.pop(gid, None)
                log.info("gość %s: usunięty razem z logowaniem (7 dni bez użycia)", gid[:8])

    def _czas_konca(self, n: str) -> float | None:
        st = self.docker.stan(n) or {}
        koniec = st.get("State", {}).get("FinishedAt", "")
        if not koniec or koniec.startswith("0001"):
            return None
        try:
            return datetime.fromisoformat(koniec[:26].rstrip("Z") + "+00:00").astimezone(UTC).timestamp()
        except ValueError:
            return None


def utworz_brame(brama: Brama | None = None) -> FastAPI:
    b = brama or Brama(UstawieniaBramy(), Docker(UstawieniaBramy().gniazdo_dockera))
    app = FastAPI(title="OpenKamil brama", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(JezykOkna)

    @app.get("/zdrowie")
    def zdrowie() -> dict:
        return {"status": "ok"}

    kody = [
        k.strip() for k in (b.u.kody_dostepu.get_secret_value() if b.u.kody_dostepu else "").split(",") if k.strip()
    ]

    def _znany_kod(kod: str) -> bool:
        return any(hmac.compare_digest(kod.encode(), k.encode()) for k in kody)

    def _od_workera(request: Request) -> None:
        if not hmac.compare_digest(
            request.headers.get(NAGLOWEK_WORKERA, "").encode(), b.u.sekret_workera.get_secret_value().encode()
        ):
            raise HTTPException(403, "Żądanie spoza strony Kamila odrzucone.")

    @app.get("/ai/wejdz")
    def wejdz(request: Request, kod: str = "") -> Response:
        """Link dostępu dla zespołu: zapisuje kod w ciasteczku i wraca na stronę konfiguracji."""
        _od_workera(request)
        if not kody or not _znany_kod(kod):
            raise HTTPException(403, "Ten link dostępu jest nieważny.")
        odp = Response(status_code=303, headers={"Location": b.u.origin + "/start/", "Cache-Control": "no-store"})
        odp.set_cookie(
            CIASTKO_DOSTEPU, kod, max_age=30 * 24 * 3600, httponly=True, secure=True, samesite="lax", path="/ai"
        )
        return odp

    @app.api_route("/ai/przekaznik/{bilet}", methods=["GET", "POST"])
    async def przekaznik(request: Request, bilet: str) -> Response:
        """Aplikacja OpenKamil na komputerze osoby: odbiór biletu (GET) i powrót z logowania (POST, jeden raz). Bez
        ciasteczek i bez kodu dostępu: uprawnieniem jest bilet. Treść przechodzi do kontenera bez zapisu i bez logu."""
        _od_workera(request)
        origin = request.headers.get("origin")
        if origin is not None and origin != b.u.origin:
            raise HTTPException(403, "Żądanie z obcej strony odrzucone.")
        cialo = await request.body()
        if len(cialo) > MAX_CIALO:
            raise HTTPException(413, "Za duże żądanie.")
        gid = b.gosc_biletu(bilet, zuzyj=request.method == "POST")
        st = await run_in_threadpool(b.docker.stan, b.nazwa(gid))
        if not (st or {}).get("State", {}).get("Running"):
            raise HTTPException(410, "Logowanie już się skończyło. Kliknij „Połącz” na stronie Kamila jeszcze raz.")
        b.ostatnio[gid] = time.time()
        naglowki = {k.lower(): v for k, v in request.headers.items()}
        kod, tresc, typ = await run_in_threadpool(
            b.przekaz, gid, request.method, f"/ai/przekaznik/{bilet}", naglowki, cialo
        )
        del cialo
        return Response(content=tresc, status_code=kod, media_type=typ, headers={"Cache-Control": "no-store"})

    @app.api_route("/ai", methods=["GET", "POST", "DELETE"])
    @app.api_route("/ai/{reszta:path}", methods=["GET", "POST", "DELETE"])
    async def ai(request: Request, reszta: str = "") -> Response:
        _od_workera(request)
        if kody and not _znany_kod(request.cookies.get(CIASTKO_DOSTEPU, "")):
            raise HTTPException(403, "Łączenie konta AI na podglądzie jest na razie tylko dla zespołu OpenKamil.")
        origin = request.headers.get("origin")
        if origin is not None and origin != b.u.origin:
            raise HTTPException(403, "Żądanie z obcej strony odrzucone.")
        token = request.cookies.get(CIASTKO, "")
        nowy = not _TOKEN.match(token)
        if nowy:
            if request.method != "GET":
                raise HTTPException(409, "Sesja wygasła. Odśwież stronę i zacznij jeszcze raz.")
            token = secrets.token_urlsafe(32)
        gid = b.id_goscia(token)
        cialo = await request.body()
        if len(cialo) > MAX_CIALO:
            raise HTTPException(413, "Za duże żądanie.")
        await run_in_threadpool(b.zapewnij, gid, request.headers.get(NAGLOWEK_IP, "") or "?")
        b.ostatnio[gid] = time.time()
        sciezka = "/ai" + (f"/{reszta}" if reszta else "") + (f"?{request.url.query}" if request.url.query else "")
        naglowki = {k.lower(): v for k, v in request.headers.items()}
        kod, tresc, typ = await run_in_threadpool(b.przekaz, gid, request.method, sciezka, naglowki, cialo)
        if request.method == "POST" and kod == 200 and _START_PRZEKAZNIKA.match(reszta):
            b.zapamietaj_bilet(gid, tresc)
        odp = Response(content=tresc, status_code=kod, media_type=typ, headers={"Cache-Control": "no-store"})
        # Przy każdym żądaniu od nowa: ciasteczko żyje tyle, ile logowanie (7 dni od ostatniego użycia).
        odp.set_cookie(CIASTKO, token, max_age=7 * 24 * 3600, httponly=True, secure=True, samesite="lax", path="/ai")
        return odp

    def sprzatacz() -> None:
        while True:
            time.sleep(300)
            try:
                b.sprzataj()
            except Exception:  # noqa: BLE001  (sprzątanie nie może zatrzymać bramki)
                log.exception("sprzątanie kontenerów nie powiodło się")

    if brama is None:
        threading.Thread(target=sprzatacz, daemon=True, name="sprzatacz").start()
    return app
