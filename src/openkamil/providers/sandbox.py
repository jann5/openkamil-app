"""Izolacja procesów i sieci na poziomie kontenera: budowanie i audyt polecenia `docker run` dla „mózgu” (CLI dostawcy).

Zasady: system plików tylko do odczytu, bez uprawnień, bez eskalacji, użytkownik bez roota, limity pamięci/CPU/procesów,
sieć wyłączona albo wewnętrzna z jedynym wyjściem przez proxy z listą domen, zamontowane tylko konto tego użytkownika i
katalog roboczy zadania, sekrety tylko jako nazwy zmiennych (wartości nie trafiają do `ps`). gVisor włączany przez `runtime`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class SandboxViolation(Exception):
    pass


@dataclass
class SandboxSpec:
    image: str
    inner_argv: list[str]
    account_dir: Path  # katalog stanu jednego konta (rw)
    workspace: Path  # katalog roboczy zadania (rw)
    base_allowed: Path  # wszystko, co montujemy, musi leżeć pod tym katalogiem
    network: str = "none"  # "none" albo nazwa sieci wewnętrznej z proxy
    proxy_url: str | None = None  # np. http://egress:3128 (tylko gdy network != none)
    runtime: str | None = None  # "runsc" dla gVisor
    memory: str = "1g"
    cpus: str = "1.0"
    pids: int = 256
    user: str = "10001:10001"
    entrypoint: str | None = None
    env_names: list[str] = field(default_factory=list)  # tylko NAZWY; wartości z procesu klienta dockera


FORBIDDEN_MOUNT_SUBSTR = ("docker.sock", "/etc", "/proc", "/sys", "/dev", "/root", "/var/run")


def docker_argv(spec: SandboxSpec) -> list[str]:
    for p in (spec.account_dir, spec.workspace):
        rp = Path(p).resolve()
        if spec.base_allowed.resolve() not in rp.parents and rp != spec.base_allowed.resolve():
            raise SandboxViolation(f"montowanie poza katalogiem bazowym: {rp}")
    a = [
        "docker",
        "run",
        "--rm",
        "--init",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        str(spec.pids),
        "--memory",
        spec.memory,
        "--cpus",
        spec.cpus,
        "--user",
        spec.user,
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",  # noqa: S108  (tmpfs wewnątrz kontenera)
        "--network",
        spec.network,
    ]
    if spec.runtime:
        a += ["--runtime", spec.runtime]
    a += [
        "-v",
        f"{Path(spec.account_dir).resolve()}:/konto:rw",
        "-v",
        f"{Path(spec.workspace).resolve()}:/praca:rw",
        "-w",
        "/praca",
        "-e",
        "HOME=/konto/home",
    ]
    if spec.proxy_url:
        if spec.network == "none":
            raise SandboxViolation("proxy bez sieci")
        a += ["-e", f"HTTPS_PROXY={spec.proxy_url}", "-e", f"HTTP_PROXY={spec.proxy_url}"]
    for n in spec.env_names:
        a += ["-e", n]  # bez „=wartość”
    if spec.entrypoint:
        a += ["--entrypoint", spec.entrypoint]
    return a + [spec.image] + spec.inner_argv


def audit_argv(argv: list[str]) -> list[str]:
    """Lista naruszeń w dowolnym poleceniu `docker run` (użyteczne w CI dla poleceń napisanych przez ludzi)."""
    bad: list[str] = []
    s = " ".join(argv)
    for flag in (
        "--privileged",
        "--pid=host",
        "--ipc=host",
        "--userns=host",
        "--net=host",
        "--network=host",
        "--network host",
        "--cap-add",
        "--device",
        "seccomp=unconfined",
        "apparmor=unconfined",
        "--security-opt=no-new-privileges=false",
    ):
        if flag in s:
            bad.append(f"zabroniona opcja {flag}")
    for need in ("--read-only", "--cap-drop", "no-new-privileges", "--pids-limit", "--memory", "--user"):
        if need not in s:
            bad.append(f"brak wymaganej opcji {need}")
    if "--cap-drop ALL" not in s:
        bad.append("brak --cap-drop ALL")
    for i, x in enumerate(argv):
        if x == "-v" and i + 1 < len(argv):
            src = argv[i + 1].split(":")[0]
            if any(t in src for t in FORBIDDEN_MOUNT_SUBSTR) or src == "/":
                bad.append(f"zabroniony montaż {src}")
        if x == "-e" and i + 1 < len(argv) and "=" in argv[i + 1]:
            k, v = argv[i + 1].split("=", 1)
            if any(t in k.upper() for t in ("KEY", "TOKEN", "SECRET", "PASSWORD")) and not v.startswith("$"):
                bad.append(f"sekret podany wprost w poleceniu: {k}")
    if "--user" in argv:
        u = argv[argv.index("--user") + 1]
        if u in ("0", "root", "0:0") or u.startswith("0:"):
            bad.append("kontener jako root")
    return bad
