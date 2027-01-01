"""Co jest na tej maszynie i co z tego jest nasze. Jedyne miejsce, które zakłada coś poza kontenerem.

Nasze: folder /var/lib/openkamil, polecenie /usr/local/bin/openkamil, profil AppArmor openkamil-kontener oraz kontener,
wolumen i sieć `openkamil`. Doinstalowany bywa tylko Docker, gdy go nie ma. Nic innego się nie zmienia."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import pkgutil
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from openkamil.serwer_wspolny.kontener import BladDockera, Kontener

from .terminal import jezyk, mow, ustaw_jezyk

KATALOG = Path("/var/lib/openkamil")
POLECENIE = Path("/usr/local/bin/openkamil")
PROFIL = Path("/etc/apparmor.d/openkamil-kontener")
ZNAK = "# OpenKamil na własnym serwerze"
MIN_PAMIEC_MB, ZAPAS_PAMIECI_MB, DOMYSLNA_PAMIEC_MB, MAX_PAMIEC_MB = 1800, 512, 3072, 8192
CZAS_NA_ROZMYSLENIE_S = 10
DOCKER = {
    "apt-get": (["apt-get", "update"], ["apt-get", "install", "-y", "docker.io"]),
    "dnf": (["dnf", "install", "-y", "moby-engine"],),
}


class Klopot(Exception):
    """`powod` dla okna (lista w kontrakcie), oba teksty dla człowieka w terminalu."""

    def __init__(self, powod: str, pl: str, en: str):
        super().__init__(powod)
        self.powod, self.pl, self.en = powod, pl, en


def dane(nazwa: str) -> bytes:
    """Plik dołożony do narzędzi przy wydaniu: ustawienia.json, podpisujacy, seccomp.json, apparmor."""
    return pkgutil.get_data(__package__, f"dane/{nazwa}") or b""


def zapisz(p: Path, tresc: bytes, prawa: int) -> None:
    """Plik jest zawsze cały: stary albo nowy."""
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".openkamil-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(tresc)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, prawa)
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _wykonaj(a: list[str], **k: object) -> bool:
    try:
        return subprocess.run(a, stdin=subprocess.DEVNULL, **k).returncode == 0
    except OSError:
        return False


class Maszyna:
    def __init__(self, katalog: Path = KATALOG, polecenie: Path = POLECENIE, profil: Path = PROFIL):
        self.katalog, self.polecenie, self.profil = katalog, polecenie, profil
        self.robocze, self.narzedzia = katalog / "robocze", katalog / "narzedzia.pyz"
        self._plik_stanu = katalog / "stan.json"
        self.ustawienia = json.loads(dane("ustawienia.json"))
        try:
            self.stan = json.loads(self._plik_stanu.read_text())
        except (OSError, ValueError):
            self.stan = {}
        ustaw_jezyk(self.stan.get("jezyk"))
        self._blokada = None

    @property
    def nasza(self) -> bool:
        return self.stan.get("wlasny") is True

    def zapisz_stan(self) -> None:
        zapisz(self._plik_stanu, json.dumps(self.stan).encode(), 0o600)

    def zaloz(self) -> None:
        self.katalog.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.zablokuj()
        shutil.rmtree(self.robocze, ignore_errors=True)
        self.robocze.mkdir(mode=0o700)
        self.stan = {"numer": 0, **self.stan, "wlasny": True, "jezyk": jezyk()}
        self.zapisz_stan()

    def zablokuj(self) -> None:
        """Jedna zmiana naraz. Blokada znika razem z procesem, także zabitym."""
        if self._blokada is None:
            self._blokada = open(self.katalog / ".blokada", "w")  # noqa: SIM115
            try:
                fcntl.flock(self._blokada, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Klopot(
                    "inny",
                    "Inna instalacja albo aktualizacja Kamila jeszcze trwa. Poczekaj, aż się skończy.",
                    "Another Kamil installation or update is still running. Wait for it to finish.",
                ) from None

    def zwolnij(self) -> None:
        self._blokada.close()
        self._blokada = None

    # --- kontener -------------------------------------------------------------------------------------------------------
    def kontener(self, wolumen: str | None = None, klucz: Path | None = None) -> Kontener:
        seccomp = self.katalog / "seccomp.json"
        return Kontener(
            wolumen=wolumen or self.stan.get("wolumen", Kontener.wolumen),
            pamiec_mb=self.stan.get("pamiec_mb", DOMYSLNA_PAMIEC_MB),
            strefa=_strefa(),
            seccomp=seccomp if seccomp.is_file() else None,
            apparmor=self.stan.get("apparmor"),
            klucz=klucz or self.katalog / self.stan.get("klucz", "klucz-danych"),
            srodowisko={
                "OPENKAMIL_TRYB_DOSTAWCOW": "client_runtime",
                "OPENKAMIL_WLASNY_SERWER": "true",
                "OPENKAMIL_JEZYK_TERMINALA": jezyk(),
                **self.ustawienia.get("srodowisko", {}),
            },
        )

    def zamkniecia(self, k: Kontener) -> None:
        """Pliki, z którymi Docker zamyka kontener. Bez naszego profilu AppArmor programy Kamila by nie ruszyły."""
        zapisz(self.katalog / "seccomp.json", dane("seccomp.json"), 0o600)
        opcje = k.docker("info", "--format", "{{json .SecurityOptions}}").decode()
        profil = None
        if "name=apparmor" in opcje:
            profil = "unconfined"
            if shutil.which("apparmor_parser") and self.profil.parent.is_dir():
                zapisz(self.profil, dane("apparmor"), 0o644)
                if _wykonaj(["apparmor_parser", "-r", "-W", str(self.profil)], capture_output=True):
                    profil = self.profil.name
                else:
                    self.profil.unlink(missing_ok=True)
            if profil == "unconfined":
                # Ubuntu bez profilu zabrania piaskownic, w których Kamil uruchamia programy i otwiera strony.
                zabrania = _czytaj("/proc/sys/kernel/apparmor_restrict_unprivileged_userns") == "1"
                mow(
                    "Ten system nie przyjął naszego profilu AppArmor. "
                    + (
                        "Kamil nie uruchomi tu programów ani stron. Co zrobić, powie: sudo openkamil status"
                        if zabrania
                        else "Pozostałe zabezpieczenia działają."
                    ),
                    "This system did not accept our AppArmor profile. "
                    + (
                        "Kamil will not run programs or open pages here. For what to do, run: sudo openkamil status"
                        if zabrania
                        else "All other protections stay on."
                    ),
                )
        self.stan["apparmor"] = profil
        self.zapisz_stan()

    def oznacz_klucz(self, k: Kontener) -> None:
        """Fedora i podobne: bez tej etykiety SELinux nie pozwoliłby kontenerowi przeczytać klucza."""
        if "name=selinux" in k.docker("info", "--format", "{{json .SecurityOptions}}").decode() and k.klucz.is_file():
            _wykonaj(["chcon", "-t", "container_file_t", str(k.klucz)], capture_output=True)

    # --- polecenie na maszynie ------------------------------------------------------------------------------------------
    def zainstaluj_polecenie(self, narzedzia: bytes) -> None:
        zapisz(self.narzedzia, narzedzia, 0o600)
        skrypt = (
            f'#!/bin/sh\n{ZNAK}\n[ "$(id -u)" = 0 ] || exec sudo -- "$0" "$@"\n'
            f'exec {sys.executable} -I "{self.narzedzia}" "$@"\n'
        )
        self.polecenie.parent.mkdir(parents=True, exist_ok=True)
        zapisz(self.polecenie, skrypt.encode(), 0o755)

    def _czyje_polecenie(self) -> bool:
        try:
            return ZNAK in self.polecenie.read_text(errors="replace")
        except OSError:
            return not os.path.lexists(self.polecenie)

    # --- sprawdzenie przed instalacją -----------------------------------------------------------------------------------
    def sprawdz(self) -> None:
        """Tylko patrzy. Wszystko, co da się wiedzieć z góry, mówimy, zanim cokolwiek zmienimy."""
        if platform.system() != "Linux":
            raise Klopot("zly_system", "To działa tylko na Linuksie.", "This only works on Linux.")
        if platform.machine() not in ("x86_64", "amd64", "aarch64", "arm64"):
            raise Klopot(
                "zla_architektura",
                f"Kamil działa na procesorach x86_64 i arm64, a tu jest {platform.machine()}.",
                f"Kamil runs on x86_64 and arm64 processors, this one is {platform.machine()}.",
            )
        razem = _pamiec_mb()
        if razem < MIN_PAMIEC_MB:
            raise Klopot(
                "malo_pamieci",
                f"Kamil potrzebuje co najmniej 2 GB pamięci, a ten komputer ma {razem} MB.",
                f"Kamil needs at least 2 GB of memory, this computer has {razem} MB.",
            )
        if self._plik_stanu.exists() and not self.nasza or not self._czyje_polecenie():
            raise _zajete()

    def sprawdz_dockera(self) -> Kontener:
        """Działa, jest dość nowy i nie ma w nim cudzych rzeczy o naszej nazwie."""
        k = self.kontener()
        if "/snap/" in os.path.realpath(shutil.which("docker") or ""):
            raise Klopot(
                "docker_nie_dziala",
                "Docker z paczki snap nie dopuszcza plików, których potrzebuje Kamil. Zainstaluj zwykłego Dockera: "
                "https://docs.docker.com/engine/install/",
                "Docker from snap cannot use the files Kamil needs. Install regular Docker: "
                "https://docs.docker.com/engine/install/",
            )
        try:
            wersja = k.docker("version", "--format", "{{.Server.Version}}", czas=60).decode().strip()
            if int(wersja.split(".")[0]) < 20:
                raise ValueError
            if not self.nasza and (
                k.stan() != "brak" or k.wolumen in k._lista("volume", "ls") or k.siec in k._lista("network", "ls")
            ):
                raise _zajete()
        except (BladDockera, ValueError):
            raise Klopot(
                "docker_nie_dziala",
                "Docker nie odpowiada albo jest starszy niż 20.10. Sprawdź: docker version",
                "Docker is not responding or is older than 20.10. Check: docker version",
            ) from None
        return k

    def sprawdz_dysk(self, k: Kontener, potrzeba: int) -> None:
        with contextlib.suppress(BladDockera, OSError):
            gdzie = k.docker("info", "--format", "{{.DockerRootDir}}").decode(errors="replace").strip()
            wolne = shutil.disk_usage(gdzie).free
            if wolne < potrzeba:
                raise Klopot(
                    "brak_miejsca",
                    f"Potrzeba {potrzeba >> 30} GB wolnego dysku, a jest {wolne >> 30} GB ({gdzie}).",
                    f"{potrzeba >> 30} GB of free disk space is needed, there is {wolne >> 30} GB ({gdzie}).",
                )

    # --- Docker ---------------------------------------------------------------------------------------------------------
    def doinstaluj_dockera(self) -> None:
        program = next((p for p in DOCKER if shutil.which(p)), None)
        nie_wyszlo = Klopot(
            "brak_dockera",
            "Kamil potrzebuje Dockera, a tu go nie ma i nie udało się go doinstalować. Zainstaluj go i wklej polecenie "
            "jeszcze raz: https://docs.docker.com/engine/install/",
            "Kamil needs Docker. It is not here and installing it did not work. Install it and run the command again: "
            "https://docs.docker.com/engine/install/",
        )
        if program is None:
            raise nie_wyszlo
        paczka = DOCKER[program][-1][-1]
        mow(
            f"Nie ma tu Dockera. Za {CZAS_NA_ROZMYSLENIE_S} sekund doinstaluję paczkę {paczka} z Twojego systemu "
            f"({program}). Nie chcesz: Ctrl+C.",
            f"Docker is missing. In {CZAS_NA_ROZMYSLENIE_S} seconds I will install the {paczka} package from your system "
            f"({program}). To stop: Ctrl+C.",
        )
        time.sleep(CZAS_NA_ROZMYSLENIE_S)
        # needrestart na Ubuntu sam restartuje przy okazji cudze usługi; „l” znaczy: tylko wypisz.
        srodowisko = {**os.environ, "DEBIAN_FRONTEND": "noninteractive", "NEEDRESTART_MODE": "l"}
        for polecenie in DOCKER[program]:
            _wykonaj(polecenie, env=srodowisko)
        if program == "apt-get" and not shutil.which("docker"):
            _wykonaj(["apt-get", "install", "-y", "docker-cli"], env=srodowisko)
        if not shutil.which("docker"):
            raise nie_wyszlo
        if shutil.which("systemctl"):
            _wykonaj(["systemctl", "enable", "--now", "docker"], capture_output=True)

    def dobierz_pamiec(self) -> None:
        razem = _pamiec_mb()
        self.stan["pamiec_mb"] = min(razem - ZAPAS_PAMIECI_MB, max(DOMYSLNA_PAMIEC_MB, razem // 2), MAX_PAMIEC_MB)

    # --- odinstalowanie -------------------------------------------------------------------------------------------------
    def odinstaluj(self, z_danymi: bool) -> None:
        k = self.kontener()
        k.usun()
        if k.siec in k._lista("network", "ls"):
            k.docker("network", "rm", k.siec)
        for obraz in {self.stan.pop("obraz", None), self.stan.pop("poprzedni", None)} - {None}:
            with contextlib.suppress(BladDockera):  # używa go coś jeszcze: zostaje
                k.usun_obraz(obraz)
        if self.profil.exists():
            _wykonaj(["apparmor_parser", "-R", str(self.profil)], capture_output=True)
            self.profil.unlink()
        if self._czyje_polecenie():
            self.polecenie.unlink(missing_ok=True)
        self.narzedzia.unlink(missing_ok=True)
        if z_danymi:
            k.usun_dane()
            for wolumen, _ in self.stan.get("odlozone", []):  # dane sprzed przywrócenia kopii
                if wolumen in k._lista("volume", "ls"):
                    k.docker("volume", "rm", wolumen)
            shutil.rmtree(self.katalog)
        else:
            self.zapisz_stan()


def _zajete() -> Klopot:
    return Klopot(
        "zajete",
        "Na tym komputerze jest już coś innego o nazwie „openkamil” (kontener, dane albo polecenie). Niczego nie ruszam.",
        "Something else named “openkamil” is already on this computer (container, data or command). Nothing was changed.",
    )


def _czytaj(sciezka: str) -> str:
    try:
        return Path(sciezka).read_text().strip()
    except OSError:
        return ""


def _pamiec_mb() -> int:
    wiersz = next(w for w in _czytaj("/proc/meminfo").splitlines() if w.startswith("MemTotal:"))
    return int(wiersz.split()[1]) >> 10


def _strefa() -> str:
    """Strefa z ustawień maszyny: „codziennie o 9” ma znaczyć dziewiątą u człowieka."""
    dokad = os.path.realpath("/etc/localtime")
    return dokad.partition("/zoneinfo/")[2] or "UTC"


def skrot(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()
