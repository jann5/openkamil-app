"""Próba własnego serwera od polecenia do połączonego Kamila, na prawdziwym Dockerze i prawdziwym kodzie przekaźnika.

`python deploy/wlasny/proba/proba.py` (Mac z colimą). „Maszyną człowieka” jest czyste Ubuntu w kontenerze, które dostaje
gniazdo Dockera i folder /var/lib/openkamil. openkamil.com udaje openkamil_com.mjs, a rejestr obrazów rejestr.mjs. Potrzebny
jest obraz serwera: OBRAZ_PROBY=nazwa:znacznik. ZOSTAW=1 zostawia wszystko po błędzie.
Sprząta po sobie: kontenery, wolumeny, sieć, obrazy, folder w maszynie Dockera i pliki. Nie zaczyna, gdy coś o nazwie
openkamil już tam jest. Profilu AppArmor nie da się tu wgrać, więc piaskownic Kamila ta próba nie sprawdza."""

from __future__ import annotations

import base64
import gzip
import hashlib
import hmac
import io
import json
import os
import pty
import re
import secrets
import select
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

TU = Path(__file__).resolve().parent
REPO = TU.parents[2]
sys.path[:0] = [str(REPO / "src"), str(REPO)]

from deploy.wlasny import wydanie  # noqa: E402
from openkamil.telefon import odszyfruj, szyfruj  # noqa: E402

MASZYNA, PORT, PORT_REJESTRU = "openkamil-proba-maszyna", 5056, 5055
ADRES, OBRAZ = f"http://127.0.0.1:{PORT}", f"127.0.0.1:{PORT_REJESTRU}/openkamil/serwer"
BAZA = os.environ.get("OBRAZ_PROBY", "openkamil-serwer:proba")
SSH = ["ssh", "-F", str(Path.home() / ".colima/ssh_config")]
START = time.monotonic()
SKASUJ = ("openkamil", "odinstaluj", "--razem-z-danymi")
SKRZYNKA, HASLO = "ania@firma.example", "haslo-do-skrzynki-7Q"
ZAPISZ = f"""
from openkamil.poczta import konta
konta.dodaj(konta.Konto("", "{SKRZYNKA}", "Ania", "imap.firma.example", 993, "smtp.firma.example", 465, "ania"), "{HASLO}")
"""
CZYTAJ = "from openkamil.poczta import konta; print(konta.haslo(konta.lista()[0]))"
# Nowa wersja, która zdążyła przebudować bazę i padła: najgorszy przypadek aktualizacji.
PSUJE = (
    "import sqlite3,sys; b=sqlite3.connect('/dane/openkamil.db');"
    "b.execute(\"UPDATE alembic_version SET version_num='z-przyszlosci'\"); b.commit(); sys.exit(1)"
)


def docker(*a: str, **k) -> str:
    r = subprocess.run(["docker", *a], capture_output=True, text=True, **k)
    if r.returncode:
        raise RuntimeError(f"docker {a[0]}: {r.stderr.strip()[-600:]}")
    return r.stdout.strip()


def pisz(tekst: str) -> None:
    print(f"[{time.monotonic() - START:5.0f} s] {tekst}", flush=True)


def dobrze(co: str, warunek: object = True) -> None:
    pisz(f"{'dobrze' if warunek else 'ŹLE   '}  {co}")
    if not warunek:
        raise SystemExit(f"ŹLE: {co}")


def w_kamilu(kod: str) -> str:
    return docker("exec", "openkamil", "python", "-c", kod)


def http(metoda: str, sciezka: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(urllib.request.Request(ADRES + sciezka, method=metoda), timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class Okno:
    """To, co robi okno aplikacji: kod, skrzynka i czytanie stanów. Szyfr z innej biblioteki niż w instalatorze."""

    def __init__(self):
        self.surowy = secrets.token_bytes(32)
        self.kod = base64.urlsafe_b64encode(self.surowy).rstrip(b"=").decode()
        self.id = self._hkdf(b"", b"openkamil/skrzynka/id/1", 32).hex()
        self.stany: list[dict] = []
        dobrze("okno założyło skrzynkę na nowy kod", http("POST", f"/przekaznik/skrzynka/{self.id}")[0] == 201)
        self.koniec = threading.Event()
        threading.Thread(target=self._patrz, daemon=True).start()

    def _hkdf(self, sol: bytes, info: bytes, ile: int) -> bytes:
        return HKDF(hashes.SHA256(), ile, sol, info).derive(self.surowy)

    def _patrz(self) -> None:
        while not self.koniec.wait(1):
            try:
                status, t = http("GET", f"/przekaznik/skrzynka/{self.id}")
            except OSError:  # przekaźnik zgasł, zwykle na końcu próby; o brakującym stanie powie czekaj()
                continue
            if status != 200 or not t["dane"]:
                continue
            b = base64.urlsafe_b64decode(t["dane"] + "=" * (-len(t["dane"]) % 4))
            k = self._hkdf(b[:16], b"openkamil/skrzynka/tresc/1", 1056)
            if not hmac.compare_digest(hmac.new(k[1024:], b[:-32], hashlib.sha256).digest(), b[-32:]):
                raise SystemExit("okno dostało wpis ze złym znacznikiem")
            s = json.loads(bytes(x ^ y for x, y in zip(b[16:-32], k[:1024], strict=True)))
            if not self.stany or s["nr"] > self.stany[-1]["nr"]:
                self.stany.append(s)
                pisz(
                    "  okno: "
                    + " ".join(str(s[p]) for p in ("stan", "krok", "procent", "powod", "nazwa", "wersja") if p in s)
                )

    def czekaj(self, stan: str, krok: str | None = None, czas: float = 30) -> dict:
        do = time.monotonic() + czas
        while time.monotonic() < do:
            for s in self.stany:
                if s["stan"] == stan and krok in (None, s.get("krok")):
                    return s
                if s["stan"] == "blad":  # po błędzie nic już nie przyjdzie
                    raise SystemExit(f"okno czekało na stan {stan}, a przyszedł błąd {s['powod']}")
            time.sleep(0.3)
        raise SystemExit(f"okno nie doczekało się stanu {stan} przez {czas:.0f} s")

    def polecenie(self) -> str:
        return f"{{ echo OPENKAMIL_KOD={self.kod} OPENKAMIL_JEZYK=pl; {POBIERZ} || echo exit 1; }} | bash\n"


INSTALACJA_DOCKERA_S = 15 * 60  # paczki Ubuntu bywają wolne: 74 MB szło raz 5 minut
POBIERZ = f"curl -fsSL {ADRES}/serwer.sh"
BEZ_OKNA = f"{{ echo OPENKAMIL_JEZYK=pl; {POBIERZ}; }} | bash\n"


class Telefon:
    def __init__(self, adres: str):
        self.pokoj, self.urz, k = adres.split("#para=")[1].split(".")
        self.klucz = base64.urlsafe_b64decode(k + "=" * (-len(k) % 4))

    def ping(self, czas: float = 90) -> dict:
        """Prawdziwa wiadomość przez przekaźnik i z powrotem, zaszyfrowana kluczem z linku."""
        do = time.monotonic() + czas
        while True:
            try:
                return self.pytaj("ping", 5)
            except (OSError, WebSocketException):  # zaraz po starcie Kamila przekaźnik potrafi zamknąć pokój
                if time.monotonic() > do:
                    raise SystemExit("Kamil nie odpowiada telefonowi") from None
                time.sleep(2)

    def pytaj(self, typ: str, czas: float = 30, **pola: object) -> dict:
        """Wysyła i czeka na odpowiedź końcową, z pominięciem wiadomości o postępie."""
        adres = f"ws://127.0.0.1:{PORT}/przekaznik/{self.pokoj}?rola=telefon&urzadzenie={self.urz}"
        with connect(adres, open_timeout=5, ping_interval=None) as ws:
            tresc = {"id": secrets.token_hex(8), "typ": typ, "czas": int(time.time() * 1000), **pola}
            dane = szyfruj(self.klucz, self.pokoj, self.urz, "t2k", tresc)
            ws.send(json.dumps({"typ": "wiadomosc", "dane": dane}))
            do = time.monotonic() + czas
            while (zostalo := do - time.monotonic()) > 0:
                m = json.loads(ws.recv(timeout=zostalo))
                if m.get("dane"):
                    t = odszyfruj(self.klucz, self.pokoj, self.urz, "k2t", m["dane"])
                    if t.get("id") == tresc["id"] and t.get("typ") in ("pong", "odpowiedz", "wynik"):
                        return t
        raise TimeoutError(f"Kamil nie odpowiedział na „{typ}” w {czas:.0f} s")

    def odpowiada(self) -> bool:
        try:
            return bool(self.pytaj("ping", 5))
        except (OSError, WebSocketException):
            return False

    def polacz_model(self, adres: str) -> None:
        """To samo, co człowiek robi w ustawieniach: podaje adres modelu na innym komputerze w swojej sieci. Za pierwszym
        razem Kamil pobiera wtedy z internetu swój program do rozmowy z AI, dlatego czekamy długo."""
        pola = {"metoda": "POST", "sciezka": "/lokalne/adres", "cialo": {"adres": adres}, "jezyk": "pl"}
        t = self.pytaj("api", 300, **pola)
        dobrze(f"model spod własnego adresu połączony {t.get('blad') or ''}", t.get("status") == 200)

    def widzi_skrzynke(self) -> bool:
        """Czy człowiek widzi na telefonie pocztę, którą podłączył u Kamila (ZAPISZ)."""
        t = self.pytaj("api", metoda="GET", sciezka="/poczta", jezyk="pl")
        dobrze(f"telefon pokazuje pocztę {t.get('blad') or ''}", t.get("status") == 200)
        return SKRZYNKA in t["tresc"]

    def wyslij_plik(self, zlecenie: str, nazwa: str, tresc: bytes) -> None:
        pola = {"wysylka": secrets.token_hex(8), "nazwa": nazwa, "rozmiar": len(tresc), "od": 0}
        kawalek = base64.urlsafe_b64encode(tresc).rstrip(b"=").decode()
        t = self.pytaj("plik", zlecenie=zlecenie, kawalek=kawalek, **pola)
        dobrze(f"załącznik {nazwa} u Kamila {t.get('blad') or ''}", t.get("plik"))

    def zlec(self, zlecenie: str, tekst: str, czas: float) -> dict:
        wybor = {"dostawca": "lokalny", "konto": "ollama"}
        return self.pytaj("zlecenie", czas, tekst=tekst, zlecenie=zlecenie, historia=[], wybor=wybor, jezyk="pl")

    def pobierz_plik(self, klucz: str) -> bytes:
        t = self.pytaj("pobierz", klucz=klucz, od=0)
        if "kawalek" not in t:
            raise RuntimeError(f"nie da się pobrać pliku: {t.get('blad')}")
        k = t["kawalek"]
        return base64.urlsafe_b64decode(k + "=" * (-len(k) % 4))


class Proba:
    # Gdzie są polecenia człowieka i pod jakim adresem przekaźnik widać z kontenera Kamila. Próba na prawdziwym Ubuntu
    # (proba_ubuntu.py) podmienia oba, scenariusz jest ten sam.
    w_maszynie = ("docker", "exec", "-i", MASZYNA)
    w_terminalu = ("docker", "exec", "-it", MASZYNA)
    przekaznik = f"ws://192.168.5.2:{PORT}/przekaznik"
    slucha, na_sekunde = "127.0.0.1", 12_000_000  # przekaźnik; jak szybko rejestr oddaje obraz

    def __init__(self, katalog: Path):
        self.b, self.www, self.rejestr = katalog, katalog / "www", katalog / "rejestr"
        self.www.mkdir()
        self.procesy: list[subprocess.Popen] = []
        self.skroty: dict[str, str] = {}
        self.numer = int(time.time())

    # --- przygotowanie --------------------------------------------------------------------------------------------------
    def sprawdz_ze_pusto(self) -> None:
        zajete = [n for n in docker("ps", "-a", "--format", "{{.Names}}").split() if n in ("openkamil", MASZYNA)]
        zajete += [n for n in docker("volume", "ls", "-q").split() if n.startswith("openkamil-dane")]
        zajete += [n for n in docker("network", "ls", "--format", "{{.Name}}").split() if n == "openkamil"]
        zajete += subprocess.run(
            [*SSH, "colima", "ls -d /var/lib/openkamil"], capture_output=True, text=True
        ).stdout.split()
        dobrze(f"na maszynie Dockera nie ma nic o nazwie openkamil {zajete or ''}", not zajete)

    def uslugi(self) -> None:
        for skrypt, a in (
            ("openkamil_com.mjs", [PORT, self.www, self.slucha]),
            ("rejestr.mjs", [PORT_REJESTRU, self.rejestr, self.na_sekunde]),
        ):
            with open(self.b / f"{skrypt}.log", "wb") as log:
                p = subprocess.Popen(["node", "--no-warnings", str(TU / skrypt), *map(str, a)], stdout=log, stderr=log)
            self.procesy.append(p)
        time.sleep(2)
        self.tunel()
        dobrze("działa przekaźnik i rejestr, maszyna je widzi", all(p.poll() is None for p in self.procesy))

    def tunel(self) -> None:
        a = [
            *SSH,
            "-N",
            "-o",
            "ControlMaster=no",
            "-o",
            "ControlPath=none",
            "-o",
            "ExitOnForwardFailure=yes",
            "-o",
            "LogLevel=ERROR",
        ]
        for p in (PORT, PORT_REJESTRU):
            a += ["-R", f"127.0.0.1:{p}:127.0.0.1:{p}"]
        self.procesy.append(subprocess.Popen([*a, "colima"], stdin=subprocess.DEVNULL))
        time.sleep(3)

    def baza(self) -> None:
        """Obraz serwera trafia do rejestru raz; wydania powstają z niego bez Dockera, więc nie zostawiają mu niczego."""
        docker("tag", BAZA, f"{OBRAZ}:baza")
        try:
            docker("push", "-q", f"{OBRAZ}:baza")
        finally:
            docker("image", "rm", f"{OBRAZ}:baza")
        m = json.loads(next(self.rejestr.glob("znacznik-*-baza")).read_text())
        if "manifests" in m:
            arch = docker("version", "--format", "{{.Server.Arch}}")
            m = self._z_rejestru(next(x["digest"] for x in m["manifests"] if x["platform"]["architecture"] == arch))
        self.manifest, self.konfiguracja = m, self._z_rejestru(m["config"]["digest"])
        kod = [(p, f"app/{p.relative_to(REPO)}") for n in ("src", "migrations") for p in sorted((REPO / n).rglob("*"))]
        self.kod = self._warstwa({n: p.read_bytes() for p, n in kod if p.is_file() and "__pycache__" not in n})
        pisz(f"obraz {BAZA} z kodem tej gałęzi, {sum(w['size'] for w in m['layers']) >> 20} MB")

    def _z_rejestru(self, skrot: str) -> dict:
        return json.loads((self.rejestr / skrot.replace(":", "_")).read_text())

    def _do_rejestru(self, dane: bytes) -> dict:
        skrot = hashlib.sha256(dane).hexdigest()
        (self.rejestr / f"sha256_{skrot}").write_bytes(dane)
        return {"digest": f"sha256:{skrot}", "size": len(dane)}

    def _warstwa(self, pliki: dict[str, bytes]) -> tuple[dict, str]:
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w") as t:
            for nazwa, tresc in pliki.items():
                i = tarfile.TarInfo(nazwa)
                i.size, i.mode = len(tresc), 0o644
                t.addfile(i, io.BytesIO(tresc))
        typ = self.manifest["layers"][0]["mediaType"]
        opis = {"mediaType": typ, **self._do_rejestru(gzip.compress(b.getvalue(), 1))}
        return opis, "sha256:" + hashlib.sha256(b.getvalue()).hexdigest()

    def obraz(self, wersja: str, mb: int, polecenie: list[str] | None = None) -> None:
        """Ten kod na gotowym obrazie serwera i własna warstwa, której Docker jeszcze nie ma, więc musi ją pobrać."""
        nowe = [self.kod, self._warstwa({f"opt/{wersja}": secrets.token_bytes(mb << 20)})]
        k, m = json.loads(json.dumps([self.konfiguracja, self.manifest]))
        k["rootfs"]["diff_ids"] += [d for _, d in nowe]
        k["history"] += [{"created_by": "proba"} for _ in nowe]
        k["config"]["Cmd"] = polecenie or k["config"]["Cmd"]
        m["layers"] += [o for o, _ in nowe]
        m["config"] |= self._do_rejestru(json.dumps(k).encode())
        self.skroty[wersja] = self._do_rejestru(json.dumps(m).encode())["digest"]

    def klucz(self, nazwa: str) -> Path:
        k = self.b / nazwa
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "", "-f", str(k)], check=True)
        (self.b / f"{nazwa}.podpisujacy").write_text(
            "wydania@openkamil " + k.with_suffix(".pub").read_text().strip() + "\n"
        )
        return k

    def wydaj(self, wersja: str, podpisal: str = "wydania", numer: int | None = None) -> None:
        """Wszystkie pliki wydania pod adresem, z którego bierze je maszyna."""
        if numer is None:
            self.numer += 10
        skrot = self.skroty[wersja]
        rozmiar = sum(w["size"] for w in self._z_rejestru(skrot)["layers"])
        srodowisko = {"OPENKAMIL_PRZEKAZNIK_URL": self.przekaznik}
        cel = Path(tempfile.mkdtemp(dir=self.b))
        klucz = self.b / "wydania.podpisujacy"
        wydanie.spakuj(wersja, f"{OBRAZ}@{skrot}", rozmiar, klucz, cel, ADRES, srodowisko, numer or self.numer)
        wydanie.podpisz(cel, self.b / podpisal)
        for p in cel.iterdir():
            shutil.copy(p, self.www)
        pisz(f"wydanie {wersja} (podpis: {podpisal}, {rozmiar >> 20} MB)")

    def maszyna(self) -> None:
        a = ["run", "--detach", "--rm", "--init", "--name", MASZYNA, "--network", "host", "--memory", "768m"]
        a += [
            "--volume",
            "/var/run/docker.sock:/var/run/docker.sock",
            "--volume",
            "/var/lib/openkamil:/var/lib/openkamil",
        ]
        docker(*a, "ubuntu:24.04", "sleep", "infinity")
        self.na_maszynie(
            "apt-get update -qq && apt-get install -y -qq curl ca-certificates >/dev/null 2>&1", pokaz=False
        )

    # --- maszyna --------------------------------------------------------------------------------------------------------
    def _powloka(self, skrypt: str) -> list[str]:
        return [*self.w_maszynie, "bash"]

    def na_maszynie(self, skrypt: str, kod: int | None = 0, pokaz: bool = True) -> str:
        r = subprocess.run(self._powloka(skrypt), input=skrypt, capture_output=True, text=True)
        tekst = re.sub(r"#para=\S+", "#para=…", r.stdout + r.stderr)
        if pokaz:
            for w in tekst.splitlines():
                if not re.search(r"[█▀▄]", w) and not re.match(
                    r"(Get|Hit|Unpacking|Selecting|Preparing|Setting up|\(Reading)", w
                ):
                    print(f"          | {w}", flush=True)
        if kod is not None and r.returncode != kod:
            dobrze(f"kod wyjścia {kod}, a jest {r.returncode}: {tekst[-800:]}", False)
        return r.stdout + r.stderr

    def nowy_telefon(self) -> Telefon:
        t = self.na_maszynie("openkamil polacz")
        link = re.search(r"https://openkamil\.com/start/#para=\S+", t)
        dobrze("openkamil polacz pokazuje kod QR i link", link and re.search(r"[█▀▄]", t))
        return Telefon(link[0])

    def stan(self) -> dict:
        d = json.loads(docker("inspect", "openkamil"))[0]
        return {
            "obraz": d["Config"]["Image"].partition("@")[2],
            "od": d["State"]["StartedAt"],
            "porty": [p for p in (d["NetworkSettings"]["Ports"] or {}).values() if p],
            "restart": d["HostConfig"]["RestartPolicy"]["Name"],
            "id": d["Id"],
        }

    def dane(self) -> bool:
        """Czy to, co człowiek zostawił u Kamila, dalej jest."""
        return w_kamilu(CZYTAJ) == HASLO

    def gotowy(self, czas: float = 90) -> None:
        """Czeka, aż Docker uzna Kamila za zdrowego. Telefon rozmawia z nim wcześniej, bo Docker pyta co kilkanaście sekund."""
        od = time.monotonic()
        while (s := docker("inspect", "--format", "{{.State.Health.Status}}", "openkamil")) != "healthy":
            if time.monotonic() - od > czas:
                dobrze(f"kontrola zdrowia kontenera przeszła w {czas:.0f} s, a jest „{s}”", False)
            time.sleep(1)
        dobrze(f"kontrola zdrowia kontenera przeszła, czekałem {time.monotonic() - od:.0f} s")

    def szukaj_kodu(self, kod: str, stop: threading.Event, slady: list[str]) -> None:
        """Co chwilę: czy kod widać na liście procesów albo w czyimś środowisku. Wzór idzie wejściem, nie w poleceniu."""
        while not stop.wait(2):
            slady += self._widac(kod)

    def _widac(self, tekst: str) -> list[str]:
        pytanie = "grep -lF -f - /proc/[0-9]*/cmdline /proc/[0-9]*/environ 2>/dev/null"
        return subprocess.run(
            [*self.w_maszynie, "bash", "-c", pytanie], input=tekst, capture_output=True, text=True
        ).stdout.split()

    # --- scenariusz -----------------------------------------------------------------------------------------------------
    def przygotuj(self) -> None:
        self.sprawdz_ze_pusto()
        self.inne = docker("ps", "--format", "{{.Names}}")
        self.uslugi()
        for n in ("wydania", "obcy"):
            self.klucz(n)
        self.baza()
        self.obraz("proba1", 150)
        self.obraz("proba2", 20)
        self.obraz("proba3", 1, ["python", "-c", PSUJE])
        self.obraz("proba4", 1)
        self.wydaj("proba1")
        self.maszyna()

    def przerwana_i_dokonczona(self) -> None:
        okno = Okno()
        w = threading.Thread(target=self.na_maszynie, args=(okno.polecenie(), None))
        od = time.monotonic()
        w.start()
        okno.czekaj("instaluje", "pobieram", INSTALACJA_DOCKERA_S)
        dobrze(f"przygotowanie serwera razem z Dockerem trwało {time.monotonic() - od:.0f} s")
        time.sleep(4)
        self.na_maszynie("pkill -INT -f '^python3 -I .*openkamil.pyz instaluj'")
        w.join()
        dobrze("Ctrl+C w połowie pobierania: okno widzi „przerwano”", okno.czekaj("blad")["powod"] == "przerwano")
        dobrze("Kamil nie powstał", "openkamil" not in docker("ps", "-a", "--format", "{{.Names}}").split())
        t = self.na_maszynie(okno.polecenie(), None)
        dobrze("ten sam kod drugi raz: odmowa i nic nie ruszone", "już użyty" in t)

        subprocess.Popen([*self.w_maszynie, "env", "PROBA=widoczny-tekst", "sleep", "20"], stdin=subprocess.DEVNULL)
        time.sleep(1)
        dobrze("szukanie kodu w procesach naprawdę znajduje", self._widac("widoczny-tekst"))
        okno, stop, slady = Okno(), threading.Event(), []
        t = threading.Thread(target=self.szukaj_kodu, args=(okno.kod, stop, slady))
        t.start()
        self.na_maszynie(okno.polecenie())
        stop.set()
        t.join()
        s = okno.czekaj("polaczony")
        self.telefon = Telefon(s["adres"])
        dobrze("instalacja skończyła się kodem 0, okno ma „polaczony”")
        dobrze(f"kodu nie było na liście procesów ani w środowisku {set(slady) or ''}", not slady)
        dobrze("okno zamyka skrzynkę", http("POST", f"/przekaznik/skrzynka/{okno.id}/koniec")[0] == 204)
        pong = self.telefon.ping()
        dobrze(
            f"telefon z linku rozmawia z Kamilem, umie: {', '.join(pong['umie'])}",
            {"serwer", "wlasny"} <= set(pong["umie"]),
        )
        s = self.stan()
        dobrze("żadnych otwartych portów, wstaje sam po restarcie", not s["porty"] and s["restart"] == "unless-stopped")
        w_kamilu(ZAPISZ)

    def codzienne(self) -> None:
        self.na_maszynie("openkamil status")
        przed = self.stan()
        w_kamilu(
            "import os,signal; [os.kill(int(p), signal.SIGKILL) for p in os.listdir('/proc') if p.isdigit() and int(p) > 1 and int(p) != os.getpid()]"
        )
        time.sleep(3)
        self.telefon.ping()
        dobrze("zabity program Kamila wstał sam i odpowiada temu samemu telefonowi", self.stan()["od"] != przed["od"])
        self.na_maszynie("openkamil stop; openkamil status", 1)
        self.na_maszynie("openkamil start")
        self.telefon.ping()
        dobrze("stop i start: telefon dalej połączony")
        przed = self.stan()
        self.na_maszynie("openkamil restart")
        self.telefon.ping()
        dobrze(
            "openkamil restart: Kamil wstał od nowa, telefon i hasła są",
            self.stan()["od"] != przed["od"] and self.dane(),
        )
        self.na_maszynie("cd /root && openkamil kopia kopia.tar.gz && ls -l kopia.tar.gz")

    def aktualizacje(self) -> None:
        self.wydaj("proba2")
        t = self.na_maszynie("openkamil status")
        dobrze("status mówi o nowszej wersji", "proba2" in t)
        self.na_maszynie("openkamil aktualizuj")
        self.telefon.ping()
        dobrze(
            "aktualizacja: nowy obraz, te same hasła i telefon",
            self.stan()["obraz"] == self.skroty["proba2"] and self.dane(),
        )

        self.wydaj("proba3")
        t = self.na_maszynie("openkamil aktualizuj", 1)
        self.telefon.ping()
        dobrze(
            "zepsuta wersja: wróciła poprzednia z danymi",
            "wróciła poprzednia" in t and self.stan()["obraz"] == self.skroty["proba2"] and self.dane(),
        )

    def ataki(self) -> None:
        przed = self.stan()["id"]
        self.wydaj("proba4", podpisal="obcy")
        t = self.na_maszynie("openkamil aktualizuj", 1)
        dobrze("wydanie podpisane obcym kluczem: odmowa", "nie ma naszego podpisu" in t)
        t = self.na_maszynie(BEZ_OKNA, 1)
        dobrze("to samo przez polecenie z internetu: odmowa", "nie ma podpisu OpenKamil" in t)
        self.wydaj("proba1", numer=self.numer - 1000)
        t = self.na_maszynie("openkamil aktualizuj", 1)
        dobrze("stare wydanie z dobrym podpisem: odmowa", "starszy" in t)
        self.wydaj("proba4")
        (self.rejestr / "podmien").touch()
        try:
            t = self.na_maszynie("openkamil aktualizuj", 1)
        finally:
            (self.rejestr / "podmien").unlink()
        dobrze("obraz podmieniony w rejestrze: odmowa", "nie ma naszego podpisu" in t)
        dobrze("po wszystkich próbach działa ten sam Kamil", self.stan()["id"] == przed and self.telefon.ping())

    def druga_instalacja(self) -> None:
        self.wydaj("proba4")  # także wtedy, gdy poprzedni krok padł i zostawił podrobione wydanie
        self.na_maszynie(BEZ_OKNA)
        self.telefon.ping()
        dobrze(
            "to samo polecenie drugi raz: aktualizacja, dane zostały",
            self.stan()["obraz"] == self.skroty["proba4"] and self.dane(),
        )
        self.na_maszynie("openkamil odinstaluj")
        zostalo = docker("volume", "ls", "-q").split()
        dobrze(
            "odinstalowany, dane zostały",
            "openkamil-dane" in zostalo and "openkamil" not in docker("ps", "-a", "--format", "{{.Names}}").split(),
        )
        dobrze("polecenia openkamil już nie ma", "brak" in self.na_maszynie("command -v openkamil || echo brak"))
        self.na_maszynie(BEZ_OKNA)
        self.telefon.ping()
        dobrze("ponowna instalacja znalazła dane, hasła i telefon", self.dane())
        self.powrot_z_kopii()

    def powrot_z_kopii(self) -> None:
        """W kopii celowo nie ma połączonych urządzeń, więc po przywróceniu człowiek łączy telefon od nowa: stary link ma już
        nie działać, a z nowego ma zobaczyć swoje dane."""
        w_kamilu("from openkamil.poczta import konta; konta.usun(konta.lista()[0].id)")
        dobrze("przed powrotem kopii skrzynki nie ma", not self.telefon.widzi_skrzynke())
        t = self.na_maszynie("openkamil przywroc /root/kopia.tar.gz")
        dobrze("po powrocie kopii Kamil mówi, jak połączyć telefon", "sudo openkamil polacz" in t)
        dobrze("status: żadnych urządzeń", "Urządzenia: żadne" in self.na_maszynie("openkamil status"))
        stary, self.telefon = self.telefon, self.nowy_telefon()
        dobrze("po powrocie kopii telefon łączy się nowym linkiem", self.telefon.ping())
        dobrze("stary link nie wpuszcza do danych z kopii", not stary.odpowiada())
        dobrze("z nowego telefonu widać skrzynkę z kopii", self.telefon.widzi_skrzynke())
        dobrze("kopia przywrócona razem z hasłem", self.dane())

    def usun_wszystko(self) -> None:
        self.na_maszynie(" ".join(SKASUJ), 1)
        dobrze("bez potwierdzenia nic nie znika", self.stan()["id"])
        pid, fd = pty.fork()
        if not pid:
            polecenie = [*self.w_terminalu, *SKASUJ]
            os.execvp(polecenie[0], polecenie)  # noqa: S606
        napisal = False
        while select.select([fd], [], [], 120)[0]:
            try:
                d = os.read(fd, 4096).decode(errors="replace")
            except OSError:
                break
            if not d:
                break
            if "wpisz" in d and not napisal:
                napisal = True
                os.write(fd, b"usuwam\n")
        os.waitpid(pid, 0)
        wolumeny = [w for w in docker("volume", "ls", "-q").split() if w.startswith("openkamil-dane")]
        w_folderze = self.na_maszynie("ls -A /var/lib/openkamil 2>/dev/null", None, pokaz=False).split()
        dobrze(
            f"po potwierdzeniu nie ma Kamila, danych ani klucza {wolumeny} {w_folderze}",
            not wolumeny and not w_folderze,
        )
        dobrze(
            "cudze kontenery bez zmian", set(self.inne.split()) <= set(docker("ps", "--format", "{{.Names}}").split())
        )

    # --- koniec ---------------------------------------------------------------------------------------------------------
    def sprzataj(self) -> None:
        def cicho(*a: str) -> None:
            subprocess.run(["docker", *a], capture_output=True)

        cicho("rm", "--force", "openkamil", "openkamil-obok", MASZYNA)
        for w in docker("volume", "ls", "-q").split():
            if re.fullmatch(r"openkamil-dane(-\d+)?", w):
                cicho("volume", "rm", w)
        cicho("network", "rm", "openkamil")
        for w in docker("image", "ls", "--digests", "--format", "{{.Repository}} {{.Tag}} {{.Digest}}").splitlines():
            nazwa, znacznik, skrot = w.split()
            if nazwa == OBRAZ:
                cicho("image", "rm", f"{nazwa}@{skrot}" if znacznik == "<none>" else f"{nazwa}:{znacznik}")
        subprocess.run([*SSH, "colima", "sudo rm -rf /var/lib/openkamil"], capture_output=True)
        for p in self.procesy:
            p.terminate()


def main() -> int:
    b = Path(tempfile.mkdtemp(prefix="ok-wlasny-proba-"))
    p, dobra = Proba(b), False
    try:
        p.przygotuj()
        p.przerwana_i_dokonczona()
        p.codzienne()
        p.aktualizacje()
        p.ataki()
        p.druga_instalacja()
        p.usun_wszystko()
        dobra = True
    finally:
        if dobra or not os.environ.get("ZOSTAW"):
            p.sprzataj()
            shutil.rmtree(b, ignore_errors=True)
        pisz("wszystko działa" if dobra else f"próba nie przeszła ({b})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
