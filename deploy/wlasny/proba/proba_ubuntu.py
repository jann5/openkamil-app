"""Próba własnego serwera na prawdziwym Ubuntu 24.04, na maszynie, którą po próbie się wyrzuca.

    sudo env PATH="$PATH" MASZYNA_NA_PROBE=1 .venv/bin/python deploy/wlasny/proba/proba_ubuntu.py OBRAZ.tar

OBRAZ.tar to obraz z `docker buildx bake` w układzie OCI, dokładnie ten, który poszedłby do ludzi. Scenariusz jest z
proba.py, ale tu nic nie jest udawane w systemie: polecenie człowieka idzie na zwykłym koncie, `serwer.sh` sam doinstaluje
Dockera, a system przyjmuje profil AppArmor. Udawane zostają openkamil.com, rejestr obrazów i okno aplikacji.

Zmienia tę maszynę (Docker, pliki w /etc i /var), więc bez MASZYNA_NA_PROBE=1 nie rusza. Prawdziwego restartu komputera
nie pokaże: maszyna GitHuba by go nie przeżyła. Zamiast niego gasi Dockera, wyrzuca profil i wstaje w kolejności startu."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import proba
from proba import BEZ_OKNA, CZYTAJ, HASLO, PORT, Proba, Telefon, dobrze, docker, pisz, w_kamilu

CZLOWIEK = os.environ.get("SUDO_USER") or "root"
# Czyste środowisko jak po zalogowaniu: bez Pythona, Node i ustawień samej próby.
SRODOWISKO = ("env", "-i", "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG=C.UTF-8")
PROFIL = "openkamil-kontener"
SLADY = ("/var/lib/openkamil", "/usr/local/bin/openkamil", f"/etc/apparmor.d/{PROFIL}")

# To, po co są seccomp.json i profil AppArmor: prawdziwy program, dokument, strona i plik pobrany ze strony, każde w swojej
# piaskownicy. Każda część osobno mówi, na czym padła, żeby jedna próba pokazała wszystkie kłopoty.
PIASKOWNICE = r"""
import shutil, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import docx
from pypdf import PdfReader
from openkamil import komputer, na_pdf
from openkamil.przegladarka import serwer
from openkamil.przegladarka.okno import znajdz

ZDANIE = "Zażółć gęślą jaźń, ŁÓDŹ"
k = Path(tempfile.mkdtemp(dir="/dane"))
karta = None


class Strona(BaseHTTPRequestHandler):
    def do_GET(self):
        plik = self.path == "/faktura"
        self.send_response(200)
        self.send_header("content-type", "application/pdf" if plik else "text/html; charset=utf-8")
        if plik:
            self.send_header("content-disposition", 'attachment; filename="faktura.pdf"')
        self.end_headers()
        self.wfile.write(
            b"tresc faktury" if plik else
            b"<p id=p></p><a id=a href=/faktura></a><script>p.innerText = 'strona ' + 6 * 7</script>"
        )

    def log_message(self, *a):
        pass


s = HTTPServer(("127.0.0.1", 0), Strona)
threading.Thread(target=s.serve_forever, daemon=True).start()
o = serwer.OknoSerwera(znajdz(), k / "profil")


def js(co):
    r = o.polecenie_karty(karta, "Runtime.evaluate", {"expression": co, "returnByValue": True, "userGesture": True})
    return r["result"].get("value")


def program():
    w = komputer.uruchom("import os; print(6 * 7, os.path.exists('/dane/openkamil.db'))", k)
    return f"{w.kod_wyjscia} {w.wyjscie.strip()}"


def dokument():
    d = docx.Document()
    d.add_paragraph(ZDANIE)
    d.save(k / "umowa.docx")
    (k / "tmp").mkdir()
    pdf = na_pdf.zamien([k / "umowa.docx"], k / "tmp").pliki[k / "umowa.docx"]
    return ZDANIE in " ".join(PdfReader(pdf).pages[0].extract_text().split())


def przegladarka():
    global karta
    karta = o.karta()
    o.nawiguj(karta, f"http://127.0.0.1:{s.server_address[1]}/")
    return f"{js('p.innerText')}, w piaskownicy: {'--no-sandbox' not in o.argv()}"


def pobranie():
    if karta is None:
        return "nie ma strony, z której można pobrać"
    js("a.click()")
    do = time.monotonic() + 20
    while time.monotonic() < do:
        for n in o.uwagi(karta).get("pobrania", []):
            if n["stan"] != "zapisano":
                return f"{n['stan']}: {n.get('powod')}"
            plik = Path(n["plik"])
            tresc = plik.read_text()
            plik.unlink()
            return f"{tresc} w {plik.parent}"
        time.sleep(0.3)
    return "nie ma notatki o pliku"


try:
    for czesc in (program, dokument, przegladarka, pobranie):
        try:
            print(f"{czesc.__name__}:", czesc(), flush=True)
        except Exception as e:
            print(f"{czesc.__name__}: {type(e).__name__}:", " ".join(str(e).split())[-600:], flush=True)
finally:
    o.zamknij()
    shutil.rmtree(k, ignore_errors=True)
"""
RUSZA = {
    "program: 0 42 False",
    "dokument: True",
    "przegladarka: strona 42, w piaskownicy: True",
    "pobranie: tresc faktury w /dane/dom/Downloads/Kamil",
}

# Root w kontenerze (Kamil nim nie jest) i to, co Docker zasłaniał, zanim daliśmy systempaths=unconfined. Tylko otwiera.
ZAMKNIETE = """
import os
for p, jak in (("/proc/sysrq-trigger", os.O_WRONLY), ("/proc/sys/kernel/core_pattern", os.O_WRONLY), ("/proc/kcore", os.O_RDONLY)):
    try:
        os.close(os.open(p, jak))
        print("OTWARTE", p)
    except OSError as e:
        print("zamkniete", p, e.errno)
"""


def _adres_maszyny() -> str:
    """Adres tej maszyny w sieci. Przez niego kontener dochodzi do przekaźnika; niczego nie wysyła."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]


def wczytaj_oci(plik: Path, rejestr: Path) -> str:
    """Obraz z archiwum OCI prosto do folderu rejestru, bez Dockera i bez zmiany bajtu. Oddaje skrót manifestu."""
    with tarfile.open(plik) as t:
        spis = json.load(t.extractfile("index.json"))
        for i in t:
            czesci = i.name.split("/")
            if i.isfile() and czesci[:2] == ["blobs", "sha256"] and re.fullmatch(r"[0-9a-f]{64}", czesci[-1]):
                with t.extractfile(i) as skad, open(rejestr / f"sha256_{czesci[-1]}", "wb") as dokad:
                    shutil.copyfileobj(skad, dokad, 1 << 20)
    while True:
        if len(spis["manifests"]) != 1:
            raise SystemExit("w archiwum ma być jeden obraz na jeden procesor")
        skrot = spis["manifests"][0]["digest"]
        spis = json.loads((rejestr / skrot.replace(":", "_")).read_text())
        if "manifests" not in spis:
            return skrot


class ProbaUbuntu(Proba):
    w_maszynie = w_terminalu = (*SRODOWISKO, "HOME=/root", "TERM=xterm")
    slucha, na_sekunde = "0.0.0.0", 40_000_000  # noqa: S104 - maszyna na jedną próbę, bez otwartych portów na świat

    def __init__(self, katalog: Path, obraz: Path):
        super().__init__(katalog)
        self.plik, self.przekaznik = obraz, f"ws://{_adres_maszyny()}:{PORT}/przekaznik"

    def _powloka(self, skrypt: str) -> list[str]:
        """Polecenie z okna wkleja zwykły człowiek z sudo. Reszta idzie od razu jako root."""
        if "| bash" in skrypt and CZLOWIEK != "root":
            dom = os.path.expanduser(f"~{CZLOWIEK}")
            return ["sudo", "-u", CZLOWIEK, "--", *SRODOWISKO, f"HOME={dom}", f"USER={CZLOWIEK}", "bash"]
        return super()._powloka(skrypt)

    # --- przygotowanie --------------------------------------------------------------------------------------------------
    def sprawdz_ze_pusto(self) -> None:
        dobrze("na maszynie nie ma Dockera: ma go doinstalować polecenie człowieka", not shutil.which("docker"))
        zajete = [p for p in SLADY if os.path.lexists(p)]
        dobrze(f"nie ma niczego o nazwie openkamil {zajete or ''}", not zajete)
        # W zwykłym Ubuntu 24.04 jest 1. Maszyny do budowania bywają poluzowane, a wtedy próba niczego by nie dowiodła.
        dobrze("z poluzowanym systemem piaskownica rusza każdemu", self._piaskownica_bez_profilu(0))
        dobrze("zwykłe Ubuntu zabrania jej programom bez profilu", not self._piaskownica_bez_profilu(1))

    def _piaskownica_bez_profilu(self, zakaz: int) -> bool:
        subprocess.run(["sysctl", "-qw", f"kernel.apparmor_restrict_unprivileged_userns={zakaz}"], check=True)
        a = ["sudo", "-u", "nobody", "unshare", "--user", "--map-root-user", "--mount"]
        return not subprocess.run([*a, "mount", "-t", "tmpfs", "x", "/mnt"], capture_output=True).returncode

    def tunel(self) -> None:
        """Nie trzeba: przekaźnik i rejestr działają na tej samej maszynie."""

    def baza(self) -> None:
        skrot = wczytaj_oci(self.plik, self.rejestr)
        self.manifest = self._z_rejestru(skrot)
        self.konfiguracja = self._z_rejestru(self.manifest["config"]["digest"])
        self.kod = self._warstwa({"opt/proba": b"proba\n"})
        self.skroty["proba1"] = skrot
        pisz(f"obraz {skrot}, {sum(w['size'] for w in self.manifest['layers']) >> 20} MB do pobrania")

    def przygotuj(self) -> None:
        self.sprawdz_ze_pusto()
        self.inne = ""
        self.uslugi()
        for n in ("wydania", "obcy"):
            self.klucz(n)
        self.baza()
        self.obraz("proba2", 20)
        self.obraz("proba3", 1, ["python", "-c", proba.PSUJE])
        self.obraz("proba4", 1)
        self.wydaj("proba1")

    # --- to, czego nie widać na Macu ------------------------------------------------------------------------------------
    def zamkniecie(self) -> None:
        d = json.loads(docker("inspect", "openkamil"))[0]
        h = d["HostConfig"]
        dobrze("działa dokładnie zbudowany obraz", d["Config"]["Image"].endswith("@" + self.skroty["proba1"]))
        etykieta = w_kamilu("print(open('/proc/self/attr/current').read().strip())")
        dobrze(f"AppArmor: {etykieta}", d["AppArmorProfile"] == PROFIL and etykieta == f"{PROFIL} (enforce)")
        dobrze(
            "bez uprawnień administratora, dysk obrazu tylko do odczytu, bez urządzeń i przestrzeni hosta",
            not h["Privileged"]
            and h["ReadonlyRootfs"]
            and h["CapDrop"] == ["ALL"]
            and not h["CapAdd"]
            and not h["Devices"]
            and "host" not in (h["NetworkMode"], h["PidMode"], h["IpcMode"], h["UsernsMode"], h["UTSMode"]),
        )
        dobrze(
            "seccomp jest nasz, nie wyłączony",
            any(o.startswith("seccomp=") and "unconfined" not in o for o in h["SecurityOpt"]),
        )
        stan = w_kamilu("print(open('/proc/1/status').read())")
        pola = dict(w.split(":", 1) for w in stan.splitlines() if ":" in w)
        pola = {k: v.split() for k, v in pola.items()}
        dobrze(
            f"Kamil: uid {pola['Uid'][0]}, CapEff {pola['CapEff'][0]}, seccomp {pola['Seccomp'][0]}",
            set(pola["Uid"]) == {"10001"}
            and not any(int(pola[k][0], 16) for k in ("CapEff", "CapPrm", "CapInh", "CapAmb", "CapBnd"))
            and pola["NoNewPrivs"] == ["1"]
            and pola["Seccomp"] == ["2"],
        )
        montowania = {(m["Type"], m["Destination"], m["RW"]) for m in d["Mounts"]}
        dobrze(
            f"tylko dane i klucz do odczytu, bez gniazda Dockera {sorted(montowania)}",
            montowania == {("volume", "/dane", True), ("bind", "/run/openkamil/klucz-danych", False)},
        )
        prawa = {p.name: oct(p.stat().st_mode & 0o777) for p in (Path(SLADY[0]), *Path(SLADY[0]).iterdir())}
        dobrze(f"folder na maszynie tylko dla roota {prawa}", os.stat(SLADY[0]).st_mode & 0o077 == 0)
        t = docker("exec", "--user", "0", "openkamil", "python", "-c", ZAMKNIETE)
        dobrze(
            "sterowanie jądrem zamknięte nawet dla roota w kontenerze", "OTWARTE" not in t and t.count("zamkniete") == 3
        )

    def piaskownice(self, kiedy: str) -> None:
        self.gotowy()
        t = self.na_maszynie("openkamil status")
        dobrze(f"{kiedy}: status nie zgłasza kłopotu z programami", "Programy i strony" not in t)
        t = w_kamilu(PIASKOWNICE)
        for w in t.splitlines():
            pisz(f"  {w}")
        zle = [w for w in t.splitlines() if w not in RUSZA]
        dobrze(
            f"{kiedy}: program, dokument, strona i pobranie pliku działają {'; '.join(zle)}",
            set(t.splitlines()) >= RUSZA,
        )

    def drugi_telefon(self) -> None:
        t = self.na_maszynie("openkamil polacz")
        link = re.search(r"https://openkamil\.com/start/#para=\S+", t)
        dobrze("openkamil polacz pokazuje kod QR i link", link and re.search(r"[█▀▄]", t))
        Telefon(link[0]).ping()
        self.telefon.ping()
        dobrze("nowy telefon rozmawia, poprzedni też")

    def _wczytane_profile(self) -> str:
        return Path("/sys/kernel/security/apparmor/profiles").read_text()

    def restart_uslug(self) -> None:
        przed = self.stan()
        subprocess.run(["systemctl", "restart", "docker"], check=True)
        self.telefon.ping()
        dobrze("restart Dockera: Kamil wstał sam", self.stan()["od"] != przed["od"])
        # Bez czekania na kontrolę zdrowia: człowiek wpisuje polecenie zaraz po starcie i ma dostać prawdziwą odpowiedź.
        t = self.na_maszynie("openkamil aktualizuj")
        dobrze(
            "aktualizacja zaraz po starcie: jest najnowsza wersja, Kamil nieruszony",
            "najnowszą wersję" in t and self.stan()["id"] == przed["id"],
        )

        przed = self.stan()
        uslugi = ["docker.socket", "docker.service", "containerd.service"]
        subprocess.run(["systemctl", "stop", *uslugi], check=True)
        subprocess.run(["apparmor_parser", "-R", SLADY[2]], check=True)
        dobrze("jak po wyłączeniu: Docker stoi, profilu nie ma w jądrze", PROFIL not in self._wczytane_profile())
        subprocess.run(["systemctl", "restart", "apparmor"], check=True)
        dobrze("profil wczytuje sam system przy starcie", f"{PROFIL} (enforce)" in self._wczytane_profile())
        wlaczone = subprocess.run(["systemctl", "is-enabled", "docker"], capture_output=True, text=True).stdout.strip()
        dobrze("Docker jest włączony przy starcie systemu", wlaczone == "enabled")
        subprocess.run(["systemctl", "start", "docker"], check=True)
        self.telefon.ping()
        dobrze("kolejność startu komputera: Kamil wstał sam, hasła są", w_kamilu(CZYTAJ) == HASLO)
        dobrze(
            "to ten sam kontener po nowym starcie",
            self.stan()["od"] != przed["od"] and self.stan()["id"] == przed["id"],
        )
        t = self.na_maszynie("openkamil status")
        dobrze("status zaraz po starcie: działa i jest połączony", "działa" in t and "jest połączenie" in t)
        self.gotowy()

    def nic_nie_zostalo(self) -> None:
        zostalo = [p for p in SLADY if os.path.lexists(p)]
        zostalo += [n for n in docker("ps", "-a", "--format", "{{.Names}}").split() if "openkamil" in n]
        zostalo += [n for n in docker("network", "ls", "--format", "{{.Name}}").split() if "openkamil" in n]
        zostalo += [PROFIL] if PROFIL in self._wczytane_profile() else []
        dobrze(f"po odinstalowaniu nie ma plików, kontenera, sieci ani profilu {zostalo or ''}", not zostalo)
        obrazy = [
            w for w in docker("image", "ls", "--digests", "--format", "{{.Repository}}").split() if "openkamil" in w
        ]
        pisz(f"obrazy, które zostały w Dockerze: {len(obrazy)}")
        docker("version")
        dobrze("Docker został i działa")

    def scenariusz(self) -> None:
        """Bez instalacji nie ma czego próbować. Każdy następny krok jest osobny: po awarii stawiamy Kamila na nogi i idziemy
        dalej, a na końcu jest lista wszystkich awarii. Jedna wystarczy, żeby próba nie przeszła."""
        self.awarie: list[str] = []
        if self.krok("instalacja", self.przygotuj, self.przerwana_i_dokonczona):
            kroki = [
                ("zamknięcie kontenera", self.zamkniecie),
                ("piaskownice po instalacji", lambda: self.piaskownice("po instalacji")),
                ("drugi telefon", self.drugi_telefon),
                ("codzienne", self.codzienne),
                ("restart", self.restart_uslug),
                ("piaskownice po starcie", lambda: self.piaskownice("po starcie")),
                ("aktualizacje", self.aktualizacje),
                ("piaskownice po aktualizacji", lambda: self.piaskownice("po aktualizacji")),
                ("ataki", self.ataki),
            ]
            while kroki:
                nazwa, co = kroki.pop(0)
                if not self.krok(nazwa, co) and not self.krok(f"powrót po awarii ({nazwa})", self.postaw):
                    break
            if kroki:
                pisz(f"nie sprawdzone, bo Kamil nie wstał: {', '.join(n for n, _ in kroki)}")
            self.krok("druga instalacja i kopia", self.druga_instalacja)
            if self.krok("odinstalowanie", self.usun_wszystko, self.nic_nie_zostalo):
                # Człowiek bez okna aplikacji, na maszynie, na której Docker już jest.
                self.krok("od zera bez okna", lambda: self.na_maszynie(BEZ_OKNA), self.drugi_telefon_bez_okna)
        if self.awarie:
            pisz(f"awarie: {len(self.awarie)}")
            for a in self.awarie:
                pisz(f"  {a}")
            raise SystemExit(1)

    def krok(self, nazwa: str, *co: Callable[[], object]) -> bool:
        try:
            for c in co:
                c()
        except (Exception, SystemExit) as e:
            self.awarie.append(f"{nazwa}: {e}")
            pisz(f"AWARIA  {self.awarie[-1]}")
            self.dziennik()
            return False
        return True

    def postaw(self) -> None:
        """Po awarii: system, rejestr i Kamil w stanie, od którego może zacząć następny krok."""
        (self.rejestr / "podmien").unlink(missing_ok=True)
        if os.path.exists(SLADY[2]):
            subprocess.run(["apparmor_parser", "-r", SLADY[2]], check=True)
        subprocess.run(["systemctl", "start", "docker"], check=True)
        try:
            self.telefon.ping(20)
            return self.gotowy()
        except SystemExit:
            pisz("Kamil nie odpowiada, uruchamiam go od nowa")
        if os.path.exists(SLADY[1]):
            self.na_maszynie("openkamil start", None)
        else:
            self.wydaj("proba4")
            self.na_maszynie(BEZ_OKNA, None)
        self.telefon.ping()
        self.gotowy()

    def drugi_telefon_bez_okna(self) -> None:
        link = re.search(r"https://openkamil\.com/start/#para=\S+", self.na_maszynie("openkamil polacz"))
        dobrze("instalacja od zera bez okna i z gotowym Dockerem też łączy telefon", link and Telefon(link[0]).ping())

    def dziennik(self) -> None:
        """Po błędzie: co mówi Kamil i system. Na tej maszynie nie ma niczyich danych, są tylko sztuczne."""
        for a in (
            ["docker", "ps", "-a"],
            ["docker", "logs", "--tail", "80", "openkamil"],
            ["sh", "-c", "dmesg | grep -i 'apparmor.*DENIED' | tail -40"],
            ["journalctl", "-u", "docker", "-n", "40", "--no-pager"],
        ):
            print("$", *a, flush=True)
            try:
                r = subprocess.run(a, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
            except OSError as e:  # np. Docker jeszcze się nie zainstalował
                print(e, flush=True)
                continue
            print(re.sub(r"#para=\S+", "#para=…", r.stdout), flush=True)


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    if os.environ.get("MASZYNA_NA_PROBE") != "1" or sys.platform != "linux" or os.geteuid():
        raise SystemExit("Ta próba zmienia system. Tylko Linux na wyrzucenie, jako root i z MASZYNA_NA_PROBE=1.")
    b, dobra = Path(tempfile.mkdtemp(prefix="ok-wlasny-proba-")), False
    p = ProbaUbuntu(b, Path(sys.argv[1]))
    p.rejestr.mkdir()
    try:
        p.scenariusz()
        dobra = True
    finally:
        for x in p.procesy:
            x.terminate()
        pisz("wszystko działa" if dobra else "próba nie przeszła")
        time.sleep(0.1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
