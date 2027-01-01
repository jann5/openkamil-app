"""Kontener Kamila na maszynie: jedyne miejsce, które woła Dockera. Same stałe polecenia, nic z sieci nie trafia do nich
jako tekst polecenia."""

from __future__ import annotations

import contextlib
import json
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from . import klucz_danych
from .powody import POWODY

UZYTKOWNIK = "10001:10001"


class BladDockera(Exception):
    """`powod` to jedno słowo: z POWODY albo nazwa kroku."""

    def __init__(self, powod: str):
        super().__init__(powod)
        self.powod = powod


@dataclass(frozen=True)
class Kontener:
    nazwa: str = "openkamil"
    wolumen: str = "openkamil-dane"
    siec: str = "openkamil"
    pamiec_mb: int = 3072
    strefa: str = "Europe/Warsaw"
    dns: tuple[str, ...] = ()
    seccomp: Path | None = None
    apparmor: str | None = None
    jednorazowy: bool = False  # tylko w próbach: `docker run --rm` zamiast wznawiania po restarcie
    program: str = "docker"
    klucz: Path | None = None  # klucz do haseł na maszynie; ustawia go program na maszynie
    srodowisko: dict[str, str] = field(default_factory=dict)
    wnetrze: str = "openkamil.serwer_wspolny.wewnatrz"  # moduł w obrazie, który robi czynności na danych

    # --- docker ---------------------------------------------------------------------------------------------------------
    def docker(self, *a: str, wejscie: bytes | None = None, czas: float = 120) -> bytes:
        try:
            r = subprocess.run([self.program, *a], input=wejscie, capture_output=True, timeout=czas)
        except (OSError, subprocess.TimeoutExpired):
            raise BladDockera("docker_nie_odpowiada") from None
        if r.returncode:
            slowo = r.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
            raise BladDockera(slowo[0] if slowo[0] in POWODY else f"docker_{a[0]}")
        return r.stdout

    def _wspolne(self) -> list[str]:
        """To samo dla Kamila i dla czynności na jego danych: bez roota, bez praw, tylko /dane i /tmp do zapisu."""
        a = ["--user", UZYTKOWNIK, "--read-only"]
        a += ["--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=512m"]  # noqa: S108
        a += ["--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
        if self.seccomp:
            # Kamil zamyka swoje programy i strony we własnych piaskownicach (powody: deploy/wlasny/README.md).
            a += ["--security-opt", f"seccomp={self.seccomp}", "--security-opt", "systempaths=unconfined"]
        if self.apparmor:
            a += ["--security-opt", f"apparmor={self.apparmor}"]
        a += ["--memory", f"{self.pamiec_mb}m", "--memory-swap", f"{self.pamiec_mb}m", "--pids-limit", "2048"]
        a += ["--volume", f"{self.wolumen}:/dane"]
        # Człowiek liczy godziny u siebie, a nie w UTC („codziennie o 9”).
        a += ["--env", f"TZ={self.strefa}", "--env", "OPENKAMIL_KATALOG_DANYCH=/dane"]
        return a

    def polecenie_startu(self, obraz: str) -> list[str]:
        a = ["run", "--detach", "--name", self.nazwa, *self._wspolne(), "--shm-size", "512m", "--network", self.siec]
        a += ["--init"]  # sprząta procesy po zamkniętych oknach przeglądarki
        a += ["--rm"] if self.jednorazowy else ["--restart", "unless-stopped"]
        a += ["--log-driver", "json-file", "--log-opt", "max-size=10m", "--log-opt", "max-file=3"]
        if self.klucz:
            # Nie `--volume`: przy braku pliku założyłby po cichu pusty folder o tej nazwie.
            a += ["--mount", f"type=bind,src={self.klucz},dst={klucz_danych.W_KONTENERZE},readonly"]
            a += ["--env", f"{klucz_danych.ZMIENNA}={klucz_danych.W_KONTENERZE}"]
        for d in self.dns:
            a += ["--dns", d]
        srodowisko = {
            "OPENKAMIL_TRYB_DOSTAWCOW": "kamil_hosted",
            "OPENKAMIL_KONTENER_DEDYKOWANY": "true",
            "OPENKAMIL_KATALOG_CLI": "/dane/programy",
            "OPENKAMIL_INSTALUJ_PROGRAMY": "true",
            **self.srodowisko,
        }
        for k, v in srodowisko.items():
            a += ["--env", f"{k}={v}"]
        return [*a, obraz]  # żadnych portów: Kamil łączy się sam do przekaźnika

    # --- Kamil ----------------------------------------------------------------------------------------------------------
    def przygotuj(self) -> None:
        """Wolumen, sieć i klucz do haseł. Klucz powstaje tylko dla nowego wolumenu i zawsze przed nim."""
        if self.wolumen not in self._lista("volume", "ls"):
            if self.klucz:
                klucz_danych.zaloz(self.klucz)
            self.docker("volume", "create", self.wolumen)
        if self.siec not in ("bridge", "none") and self.siec not in self._lista("network", "ls"):
            self.docker("network", "create", "--opt", "com.docker.network.bridge.name=openkamil0", self.siec)

    def sprawdz_klucz(self) -> None:
        """Dane bez swojego klucza: lepiej nie ruszać Kamila, niż postawić go bez haseł."""
        if self.klucz and klucz_danych.odczytaj(self.klucz) is None and self.wolumen in self._lista("volume", "ls"):
            raise BladDockera("brak_klucza_danych")

    def uruchom(self, obraz: str) -> None:
        self.sprawdz_klucz()
        self.usun()
        self.przygotuj()
        self.docker(*self.polecenie_startu(obraz))

    def _lista(self, *a: str) -> list[str]:
        return self.docker(*a, "--format", "{{.Name}}").decode(errors="replace").split()

    def stan(self, nazwa: str | None = None) -> str:
        """`dziala`, `wstaje`, `nie_odpowiada`, `pada` (Docker próbuje w kółko), `zly_klucz`, `stoi` albo `brak`."""
        try:
            d = json.loads(
                self.docker("inspect", "--type", "container", "--format", "{{json .State}}", nazwa or self.nazwa)
            )
        except BladDockera as e:
            if e.powod == "docker_nie_odpowiada":
                raise
            return "brak"
        # Między próbami Docker podaje naraz Running i Restarting, więc samo Running wyglądałoby na „wstaje” bez końca.
        if d.get("Restarting") or not d.get("Running"):
            if d.get("ExitCode") == klucz_danych.KOD_ZLEGO_KLUCZA:
                return "zly_klucz"
            return "pada" if d.get("Restarting") else "stoi"
        z = (d.get("Health") or {}).get("Status")
        return {"starting": "wstaje", "unhealthy": "nie_odpowiada"}.get(z, "dziala")

    def zatrzymaj(self) -> None:
        if self.stan() not in ("brak", "stoi"):
            self.docker("stop", "--time", "40", self.nazwa, czas=90)

    def usun(self) -> None:
        """Znika Kamil i krótki kontener na jego danych, jeśli coś go tu zostawiło (np. zabity w połowie program)."""
        self._usun_kontener(self.nazwa_obok)
        self.zatrzymaj()
        self._usun_kontener(self.nazwa)

    def _usun_kontener(self, nazwa: str) -> None:
        if self.stan(nazwa) == "brak":
            return
        try:
            self.docker("rm", "--force", nazwa)
        except BladDockera:  # Docker sam go już usuwa: liczy się to, że zniknie
            for _ in range(20):
                if self.stan(nazwa) == "brak":
                    return
                time.sleep(0.5)
            raise

    def usun_dane(self) -> None:
        self.usun()
        if self.wolumen in self._lista("volume", "ls"):
            self.docker("volume", "rm", self.wolumen)
        if self.klucz:
            self.klucz.unlink(missing_ok=True)

    # --- czynności na danych --------------------------------------------------------------------------------------------
    @property
    def nazwa_obok(self) -> str:
        """Stała nazwa wystarcza: na maszynie dzieje się jedna rzecz naraz, a porzucony kontener da się po niej znaleźć."""
        return f"{self.nazwa}-obok"

    @contextlib.contextmanager
    def czynnosc(self, co: str, obraz: str | None = None) -> Iterator[list[str]]:
        """Długa czynność: w działającym Kamilu albo (z `obraz`) w krótkim kontenerze obok.

        Zabicie programu `docker` kończy tylko jego, a praca w kontenerze trwa dalej i trzyma dane. Po błędzie kończymy
        więc samą pracę."""
        if obraz:
            self._usun_kontener(self.nazwa_obok)
        try:
            yield self.argumenty_obok(co, obraz) if obraz else self.argumenty_w_srodku(co)
        except BaseException:
            with contextlib.suppress(BladDockera, ValueError):  # liczy się powód pierwszego błędu
                if obraz:
                    self._usun_kontener(self.nazwa_obok)
                else:
                    self.w_srodku("przerwij")
            raise

    def argumenty_w_srodku(self, co: str) -> list[str]:
        return [self.program, "exec", "--interactive", self.nazwa, "python", "-m", self.wnetrze, co]

    def argumenty_obok(self, co: str, obraz: str) -> list[str]:
        """Osobny, krótki kontener na tych samych danych, gdy Kamil stoi. Bez sieci."""
        a = ["run", "--rm", "--interactive", "--name", self.nazwa_obok, "--network", "none", *self._wspolne()]
        return [self.program, *a, "--entrypoint", "python", obraz, "-m", self.wnetrze, co]

    def w_srodku(self, co: str, dane: object = None, czas: float = 60) -> dict:
        wejscie = b"" if dane is None else json.dumps(dane).encode()
        return json.loads(self.docker(*self.argumenty_w_srodku(co)[1:], wejscie=wejscie, czas=czas))

    def obok(self, co: str, obraz: str, czas: float = 600) -> dict:
        with self.czynnosc(co, obraz) as polecenie:
            return json.loads(self.docker(*polecenie[1:], wejscie=b"", czas=czas))

    # --- obrazy ---------------------------------------------------------------------------------------------------------
    def wczytaj_obraz(self, plik: Path) -> None:
        self.docker("load", "--quiet", "--input", str(plik), czas=900)

    def ma_obraz(self, obraz: str) -> bool:
        try:
            self.docker("image", "inspect", "--format", "{{.Id}}", obraz)
        except BladDockera as e:
            if e.powod == "docker_nie_odpowiada":
                raise
            return False
        return True

    def usun_obraz(self, obraz: str) -> None:
        self.docker("image", "rm", obraz)
