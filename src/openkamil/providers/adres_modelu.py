"""Adres programu z modelem (Ollama, LM Studio) na innym komputerze w sieci właściciela.

Kamil na własnym serwerze człowieka pracuje w kontenerze, więc 127.0.0.1 to dla niego sam kontener. Właściciel podaje
wprost adres komputera, na którym działa model. Niczego nie szukamy w sieci, nie otwieramy portów i nie zmieniamy ustawień
tamtego komputera. Rozmowa ma zostać w jego sieci, dlatego adres publiczny odrzucamy.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from openkamil.komputer_siec import za_zgoda

PLIK = "adresy_modeli.json"  # obok katalogów kont: program -> adres
# Sieć domowa i firmowa oraz sieć prywatna w rodzaju Tailscale (100.64/10).
SIECI = tuple(
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")
)
_NAZWA = re.compile(r"(?!-)[a-z0-9_-]{1,63}(?:\.[a-z0-9_-]{1,63})*\.?")


class ZlyAdres(ValueError):
    """Adresu nie da się użyć; treść to całe zdanie dla człowieka."""


@dataclass(frozen=True)
class Adres:
    host: str
    port: int | None = None  # None: człowiek podał sam komputer, port wynika z programu
    https: bool = False

    @property
    def url(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"http{'s' if self.https else ''}://{host}" + (f":{self.port}" if self.port else "")


def rozbierz(tekst: str) -> Adres:
    """„192.168.1.20”, „nas.lan:11434”, „http://192.168.1.20:1234/v1” -> Adres."""
    t = tekst.strip()
    zly = ZlyAdres("To nie wygląda na adres. Wpisz go na przykład tak: 192.168.1.20:11434.")
    try:
        u = urlsplit(t if "://" in t else f"http://{t}")
        host, port = (u.hostname or "").lower(), u.port
    except ValueError:
        raise zly from None
    if u.scheme not in ("http", "https") or u.path.rstrip("/") not in ("", "/v1", "/api") or u.query or u.fragment:
        raise zly
    if u.username is not None or u.password is not None:
        raise ZlyAdres("Podaj adres bez nazwy użytkownika i hasła.")
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        # Same cyfry i kropki to literówka w adresie IP; system czyta takie zapisy na różne sposoby.
        if len(host) > 253 or not _NAZWA.fullmatch(host) or re.fullmatch(r"[0-9.]+|0x.*", host):
            raise zly from None
    if port == 0:
        raise zly
    return Adres(host, port or (443 if u.scheme == "https" else None), u.scheme == "https")


def _w_sieci(ip: str) -> bool:
    a = ipaddress.ip_address(ip.split("%", 1)[0])
    a = getattr(a, "ipv4_mapped", None) or a
    return za_zgoda(str(a)) and any(a in n for n in SIECI if n.version == a.version)


def sprawdz(a: Adres) -> None:
    """Adres musi prowadzić do innego komputera w sieci właściciela. Nazwa: każdy adres, na który się zamienia."""
    try:
        adresy = {i[4][0] for i in socket.getaddrinfo(a.host, a.port or 80, type=socket.SOCK_STREAM)}
    except (OSError, UnicodeError):
        raise ZlyAdres("Nie znam takiego komputera w sieci. Podaj jego adres IP, na przykład 192.168.1.20.") from None
    if adresy and all(_w_sieci(ip) for ip in adresy):
        return
    if any(ipaddress.ip_address(ip.split("%", 1)[0]).is_loopback for ip in adresy):
        raise ZlyAdres(
            "Ten adres oznacza wnętrze Kamila, a nie Twój serwer. Podaj adres komputera w Twojej sieci, na przykład "
            "192.168.1.20."
        )
    raise ZlyAdres(
        "Ten adres nie jest w Twojej sieci. Model może działać tylko na komputerze w sieci domowej albo firmowej."
    )


class Adresy:
    """Zapisane adresy: program (klucz z SERWERY) -> Adres."""

    def __init__(self, katalog: Path):
        self.plik = Path(katalog) / PLIK

    def _wszystkie(self) -> dict[str, str]:
        try:
            d = json.loads(self.plik.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}

    def get(self, serwer: str) -> Adres | None:
        t = self._wszystkie().get(serwer)
        try:
            return rozbierz(t) if t else None
        except ZlyAdres:
            return None

    def zapisz(self, serwer: str, adres: Adres | None) -> None:
        d = self._wszystkie()
        d.pop(serwer, None)
        if adres is not None:
            d[serwer] = adres.url
        self.plik.parent.mkdir(parents=True, exist_ok=True)
        tymczasowy = self.plik.with_suffix(".nowy")
        fd = os.open(tymczasowy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tymczasowy, self.plik)
