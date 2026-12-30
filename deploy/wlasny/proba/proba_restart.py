"""Prawdziwy restart komputera, na którym stoi Kamil: Ubuntu 24.04 w maszynie wirtualnej.

    sudo env PATH="$PATH" MASZYNA_NA_PROBE=1 .venv/bin/python deploy/wlasny/proba/proba_restart.py OBRAZ.tar UBUNTU.img

UBUNTU.img to oficjalny dysk Ubuntu do chmury, sprawdzony wcześniej podpisem Ubuntu. Potrzebne są qemu, cloud-localds
i /dev/kvm. W maszynie wirtualnej jest tylko to, co u człowieka: system, Docker z naszego polecenia i Kamil. Przekaźnik,
rejestr obrazów, telefon i podstawione AI działają poza nią, więc przeżywają jej restart i widzą, czy Kamil wróci sam.

Całą drogę człowieka bez restartu robi proba_ubuntu.py. Tu jest instalacja, praca, `reboot` i to samo drugi raz."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from proba import BEZ_OKNA, PORT, PORT_REJESTRU, ZAPISZ, dobrze, docker, pisz, w_kamilu
from proba_ubuntu import PROFIL, ProbaUbuntu, main

PORT_SSH = 5022
Z_MASZYNY = "10.0.2.2"  # pod tym adresem qemu pokazuje maszynie komputer, na którym ona działa
CZAS_STARTU_S = 300
CZYSTE = ["24.04", "1", "bez Dockera"]
# Każdy argument osobno w cudzysłowie: ssh skleja polecenie w jeden tekst, a powłoka po drugiej stronie dzieli go od nowa.
PRZEZ_SSH = """#!/bin/bash
exec ssh -F {ustawienia} {kto}@maszyna -- "$(printf '%q ' {program}"$@")"
"""
USTAWIENIA_SSH = """Host maszyna
  HostName 127.0.0.1
  Port {port}
  IdentityFile {klucz}
  IdentitiesOnly yes
  BatchMode yes
  ConnectTimeout 5
  ServerAliveInterval 5
  ServerAliveCountMax 3
  StrictHostKeyChecking accept-new
  UserKnownHostsFile {klucz}.maszyny
  LogLevel ERROR
"""


class ProbaRestartu(ProbaUbuntu):
    def __init__(self, katalog: Path, obraz: Path, system: Path):
        super().__init__(katalog, obraz)
        self.system, self.adres = system, Z_MASZYNY
        self.przekaznik = f"ws://{self.adres}:{PORT}/przekaznik"

    # --- maszyna wirtualna ----------------------------------------------------------------------------------------------
    def sprawdz_ze_pusto(self) -> None:
        self._polaczenie()
        self._wlacz()
        self._czekaj_na_system("")
        self.na_maszynie("cloud-init status --wait", None, pokaz=False)
        t = self.na_maszynie(
            ". /etc/os-release; echo $VERSION_ID; sysctl -n kernel.apparmor_restrict_unprivileged_userns;"
            " command -v docker || echo bez Dockera"
        )
        dobrze("świeże Ubuntu 24.04 ze swoimi zabezpieczeniami i bez Dockera", t.split("\n")[:3] == CZYSTE)

    def _polaczenie(self) -> None:
        """`docker` i polecenia człowieka idą przez ssh do maszyny wirtualnej. Klucz jest na tę jedną próbę."""
        klucz, ustawienia, programy = self.klucz("ssh"), self.b / "ssh.conf", self.b / "programy"
        ustawienia.write_text(USTAWIENIA_SSH.format(port=PORT_SSH, klucz=klucz))
        self.ssh = ["ssh", "-F", str(ustawienia)]
        programy.mkdir()
        for nazwa, kto, program in (
            ("docker", "root", "docker "),
            ("jako-root", "root", ""),
            ("jako-ubuntu", "ubuntu", ""),
        ):
            (programy / nazwa).write_text(PRZEZ_SSH.format(ustawienia=ustawienia, kto=kto, program=program))
            (programy / nazwa).chmod(0o700)
        os.environ["PATH"] = f"{programy}:{os.environ['PATH']}"
        self.w_maszynie = self.w_terminalu = (str(programy / "jako-root"),)
        self.czlowiek = str(programy / "jako-ubuntu")

    def _powloka(self, skrypt: str) -> list[str]:
        return [self.czlowiek if "| bash" in skrypt else self.w_maszynie[0], "bash"]

    def _wlacz(self) -> None:
        dysk, ziarno, start = self.b / "dysk.qcow2", self.b / "ziarno.img", self.b / "start.yaml"
        klucz = (self.b / "ssh.pub").read_text().strip()
        start.write_text(f"#cloud-config\ndisable_root: false\nssh_pwauth: false\nssh_authorized_keys: ['{klucz}']\n")
        subprocess.run(["cloud-localds", str(ziarno), str(start)], check=True)
        podstawa = ["-F", "qcow2", "-b", str(self.system.resolve())]
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", *podstawa, str(dysk), "30G"], check=True)
        a = ["qemu-system-x86_64", "-enable-kvm", "-cpu", "host", "-smp", "4", "-m", "6144", "-display", "none"]
        a += ["-drive", f"file={dysk},if=virtio", "-drive", f"file={ziarno},if=virtio,format=raw"]
        a += [
            "-netdev",
            f"user,id=siec,hostfwd=tcp:127.0.0.1:{PORT_SSH}-:22",
            "-device",
            "virtio-net-pci,netdev=siec,romfile=",
        ]
        a += ["-device", "virtio-rng-pci", "-serial", f"file:{self.b / 'konsola.log'}"]
        self.procesy.append(subprocess.Popen(a, stdin=subprocess.DEVNULL))

    def _start_systemu(self) -> str:
        """Numer, który jądro losuje przy każdym starcie. Pusty, gdy maszyna jeszcze nie odpowiada."""
        a = [*self.w_maszynie, "cat", "/proc/sys/kernel/random/boot_id"]
        try:
            return subprocess.run(a, capture_output=True, text=True, timeout=20).stdout.strip()
        except subprocess.TimeoutExpired:
            return ""

    def _czekaj_na_system(self, poprzedni: str) -> None:
        od = time.monotonic()
        while (teraz := self._start_systemu()) in ("", poprzedni):
            if time.monotonic() - od > CZAS_STARTU_S:
                dobrze(f"maszyna wirtualna wstała w {CZAS_STARTU_S} s", False)
            time.sleep(2)
        dobrze(f"maszyna wirtualna wstała po {time.monotonic() - od:.0f} s, start systemu {teraz}")

    def tunel(self) -> None:
        """Maszyna ma pod 127.0.0.1 openkamil.com i rejestr z próby. Sam Kamil z tej drogi nie korzysta."""
        a = [*self.ssh, "-N", "-o", "ExitOnForwardFailure=yes"]
        for p in (PORT, PORT_REJESTRU):
            a += ["-R", f"127.0.0.1:{p}:127.0.0.1:{p}"]
        self.procesy.append(subprocess.Popen([*a, "root@maszyna"], stdin=subprocess.DEVNULL))
        time.sleep(3)

    # --- scenariusz -----------------------------------------------------------------------------------------------------
    def zainstaluj(self) -> None:
        self.na_maszynie(BEZ_OKNA)
        self.drugi_telefon_bez_okna()
        w_kamilu(ZAPISZ)
        self.zamkniety()

    def zamkniety(self) -> None:
        d = json.loads(docker("inspect", "openkamil"))[0]
        etykieta = w_kamilu("print(open('/proc/self/attr/current').read().strip())")
        dobrze(f"AppArmor: {etykieta}", d["AppArmorProfile"] == PROFIL and etykieta == f"{PROFIL} (enforce)")

    def restart(self) -> None:
        przed, start = self.stan(), self._start_systemu()
        pisz(f"restart całej maszyny, teraz działa start systemu {start}")
        subprocess.run([*self.w_maszynie, "systemctl", "reboot"], capture_output=True)
        self._czekaj_na_system(start)
        self.telefon.ping(CZAS_STARTU_S)  # nikt po restarcie niczego nie włączał
        self.tunel()
        po = self.stan()
        dobrze("Kamil wstał sam razem z komputerem", po["id"] == przed["id"] and po["od"] != przed["od"])
        dobrze("hasła i pliki są", self.dane())
        self.zamkniety()

    def scenariusz(self) -> None:
        self.awarie: list[str] = []
        kroki = (
            ("maszyna wirtualna", self.przygotuj),
            ("instalacja", self.zainstaluj),
            ("zadanie", lambda: self.zadanie("przed restartem", polacz=True)),
            ("restart całej maszyny", self.restart),
            ("piaskownice po restarcie", lambda: self.piaskownice("po restarcie")),
            ("zadanie po restarcie", lambda: self.zadanie("po restarcie")),
        )
        if not all(self.krok(nazwa, co) for nazwa, co in kroki):
            raise SystemExit(1)

    def dziennik(self) -> None:
        super().dziennik()
        konsola = self.b / "konsola.log"
        if konsola.exists():
            print("$ ekran maszyny", *konsola.read_text(errors="replace").splitlines()[-40:], sep="\n", flush=True)


if __name__ == "__main__":
    sys.exit(main(ProbaRestartu, __doc__, (2,)))
