"""Sieć firmowa: pośrednik (proxy) i certyfikat firmy, takie same dla Kamila, programów AI i poleceń Kamila.

Administrator podaje je Kamilowi w zmiennych środowiska (HTTPS_PROXY, HTTP_PROXY, ALL_PROXY, NO_PROXY oraz plik
certyfikatu). Tu są trzy rzeczy, które z nich robimy:
- `dla_programu_ai`: komplet dla Claude i Codexa. Każdy czyta trochę inne nazwy, więc dostają małe i wielkie litery,
  a ten komputer jest zawsze poza pośrednikiem, bo pod 127.0.0.1 czekają narzędzia Kamila;
- `wyjscie`: którędy ma wyjść brama poleceń (`komputer_siec`), żeby polecenia miały internet bez znajomości hasła;
- `ukryj` i `dla_polecen`: hasło z adresu pośrednika nie trafia do dzienników, komunikatów ani środowiska poleceń.
"""

from __future__ import annotations

import base64
import ipaddress
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import SplitResult, unquote, urlsplit
from urllib.request import proxy_bypass_environment

TEN_KOMPUTER = ("localhost", "127.0.0.1", "::1")
CERTYFIKATY = (
    "NODE_EXTRA_CA_CERTS",
    "CODEX_CA_CERTIFICATE",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
)
_PEM = re.compile(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.S)
# Nazwy, które z zasady istnieją tylko w sieci lokalnej albo w chmurze: pośrednika firmy o nie nie pytamy.
_WEWNETRZNE = frozenset("local localhost localdomain internal intranet lan home corp private arpa".split())
_NAZWA = re.compile(r"[a-z0-9_.-]+\.[a-z][a-z0-9-]*")  # końcówka od litery: adres IP w żadnym zapisie nie pasuje
_KROTKIE = 4  # krótszego hasła nie szukamy luzem w tekście, bo zasłaniałoby zwykłe słowa


def _wartosc(nazwa: str, env: Mapping[str, str]) -> str:
    return (env.get(nazwa.lower()) or env.get(nazwa) or "").strip()


def _pelny(adres: str) -> str:
    """„proxy.firma.pl:8080” to dla części programów niepoprawny adres; brak początku oznacza zwykłe http."""
    return adres if not adres or "://" in adres else f"http://{adres}"


def _rozbierz(adres: str) -> SplitResult | None:
    try:
        u = urlsplit(_pelny(adres))
        _ = u.port
    except ValueError:
        return None
    return u if u.hostname else None


def _posrednicy(env: Mapping[str, str]) -> dict[str, str]:
    zm = {k: _pelny(_wartosc(k, env)) for k in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY")}
    if not zm["HTTPS_PROXY"] and not zm["ALL_PROXY"]:
        zm["HTTPS_PROXY"] = zm["HTTP_PROXY"]  # tak samo robi połączenie Kamila ze Slackiem
    return {k: v for k, v in zm.items() if v}


def _wyjatki(env: Mapping[str, str]) -> list[str]:
    razem = [x for k in ("no_proxy", "NO_PROXY") for x in re.split(r"[,\s]+", env.get(k) or "") if x]
    return list(dict.fromkeys(razem))


def dla_programu_ai(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Zmienne sieci dla programu AI. Bez pośrednika i certyfikatu firmy: pusto, nic się nie zmienia."""
    env = os.environ if env is None else env
    wynik = _posrednicy(env)
    if wynik:
        wyjatki = _wyjatki(env)
        wynik["NO_PROXY"] = "*" if "*" in wyjatki else ",".join(dict.fromkeys([*wyjatki, *TEN_KOMPUTER]))
        if sys.platform != "win32":  # Windows nie rozróżnia wielkości liter w nazwach zmiennych
            wynik.update({k.lower(): v for k, v in list(wynik.items())})
    certyfikaty = {k: env[k] for k in CERTYFIKATY if env.get(k)}
    if pliki := pliki_certyfikatow(env):
        # Kamil (Python), Claude (Node) i Codex czytają certyfikat z innych zmiennych: wystarczy podać go raz.
        certyfikaty.setdefault("NODE_EXTRA_CA_CERTS", str(pliki[0]))
        if "SSL_CERT_FILE" not in certyfikaty:
            certyfikaty.setdefault("CODEX_CA_CERTIFICATE", str(pliki[0]))
    return wynik | certyfikaty


# --- certyfikat firmy -------------------------------------------------------------------------------------------------
def pliki_certyfikatow(env: Mapping[str, str] | None = None) -> list[Path]:
    env = os.environ if env is None else env
    pliki = [Path(env[k]) for k in CERTYFIKATY if k != "SSL_CERT_DIR" and env.get(k)]
    return [p for p in dict.fromkeys(pliki) if p.is_file()]


def certyfikaty_firmy() -> str:
    """Same certyfikaty z plików firmy (jawne). Klucza prywatnego, który ktoś trzyma w tym samym pliku, nie bierzemy."""
    czesci: list[str] = []
    for p in pliki_certyfikatow():
        try:
            czesci += _PEM.findall(p.read_text("latin-1"))
        except OSError:
            continue
    return "".join(f"{c}\n" for c in dict.fromkeys(czesci))


# --- droga na zewnątrz dla bramy poleceń ------------------------------------------------------------------------------
@dataclass(frozen=True)
class Wyjscie:
    host: str
    port: int
    logowanie: str = field(default="", repr=False)  # wartość nagłówka Proxy-Authorization


def _pominiety(host: str, env: Mapping[str, str]) -> bool:
    wyjatki = [*_wyjatki(env), *TEN_KOMPUTER]
    if proxy_bypass_environment(host, {"no": ",".join(wyjatki)}):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    for w in wyjatki:
        try:
            if ip in ipaddress.ip_network(w, strict=False):
                return True
        except ValueError:
            continue
    return False


def wyjscie(schemat: str, host: str, env: Mapping[str, str] | None = None) -> Wyjscie | None:
    """Pośrednik firmy dla tego adresu albo None (łączymy się wprost). Pośrednik SOCKS i pośrednik po https: też None."""
    env = os.environ if env is None else env
    zm = _posrednicy(env)
    u = _rozbierz(zm.get(f"{schemat.upper()}_PROXY") or zm.get("ALL_PROXY") or "")
    if u is None or u.scheme.lower() != "http" or _pominiety(host, env):
        return None
    kto = _kto(u)
    return Wyjscie(u.hostname or "", u.port or 80, "Basic " + base64.b64encode(kto.encode()).decode() if kto else "")


def nazwa_publiczna(host: str) -> bool:
    """Czy nazwę, której ten komputer nie zna, wolno podać pośrednikowi firmy. W części firm zewnętrzne nazwy zna tylko
    on. Adres IP i nazwa z sieci wewnętrznej odpadają: tych pośrednik nie ma otwierać poleceniom Kamila."""
    poczatek, _, koncowka = host.lower().rpartition(".")
    return bool(poczatek and _NAZWA.fullmatch(host.lower())) and koncowka not in _WEWNETRZNE


# --- hasło ------------------------------------------------------------------------------------------------------------
def _kto(u: SplitResult) -> str:
    return "" if u.username is None else f"{unquote(u.username)}:{unquote(u.password or '')}"


def bez_hasla(adres: str) -> str:
    """Adres pośrednika bez nazwy i hasła. Nieczytelny adres z „@” znika w całości."""
    if "@" not in adres:
        return adres
    u = _rozbierz(adres)
    return "" if u is None else u._replace(netloc=u.netloc.rpartition("@")[2]).geturl()


def dla_polecen(env: Mapping[str, str]) -> dict[str, str]:
    """Środowisko polecenia Kamila: każda zmienna z adresem pośrednika (także npm i pip) traci nazwę i hasło."""
    return {k: bez_hasla(v) if "proxy" in k.lower() else v for k, v in env.items()}


def ukryj(tekst: str) -> str:
    """Tekst do dziennika albo dla człowieka bez hasła do pośrednika, w każdej postaci, w jakiej program je wypisze."""
    if not tekst:
        return tekst
    for adres in {v for k, v in os.environ.items() if "proxy" in k.lower() and "@" in v}:
        surowe = _pelny(adres).partition("://")[2].partition("/")[0].rpartition("@")[0]
        if not surowe:
            continue
        kto = unquote(surowe)
        haslo = surowe.partition(":")[2]
        tekst = tekst.replace(f"{surowe}@", "***@").replace(f"{kto}@", "***@")
        tekst = tekst.replace(base64.b64encode(kto.encode()).decode(), "***")
        for h in sorted({haslo, unquote(haslo)}, key=len, reverse=True):
            if len(h) >= _KROTKIE:
                tekst = tekst.replace(h, "***")
    return tekst
