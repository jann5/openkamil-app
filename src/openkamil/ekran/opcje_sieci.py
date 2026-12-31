"""Co naprawdę robi `curl`, `wget`, `http` i `gh api`: opcje czytane tak, jak czytają je same te programy.

„-sd x=1” to dla curla „-s -d x=1”, a „-fsSLo plik” to „… -o plik”. Dla wget „-d” i „-T 10” niczego nie wysyłają. Czego
nie da się przeczytać z samego polecenia (opcje z pliku, metoda ze zmiennej), to liczy się jako oddawanie danych.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from openkamil.ekran import zmienne

POBIERAJA = frozenset(("", "GET", "HEAD", "OPTIONS", "TRACE", "PROPFIND", "REPORT", "SEARCH"))
_INNA_METODA = re.compile(r"^\s*x-(?:http-)?method(?:-override)?\s*:\s*(\S+)", re.I)

# Krótkie opcje curla, które biorą wartość: resztę słowa albo następne słowo. Pozostałe litery są bez wartości.
_CURL_LITERY = {
    "d": "data", "F": "form", "T": "upload-file", "X": "request", "K": "config", "Q": "quote", "H": "header", "o": "output",
    "x": "proxy", "b": "cookie", **dict.fromkeys("ACDEPUYcehmrtuwyz", "inna"),
}  # fmt: skip
_CURL_BEZ_WARTOSCI = {"G": "get", "O": "remote-name", "J": "remote-header-name", ":": "next"}
_CURL_Z_WARTOSCIA = frozenset(
    "abstract-unix-socket alt-svc aws-sigv4 cacert capath cert cert-type ciphers config connect-timeout connect-to "
    "continue-at cookie cookie-jar create-file-mode crlfile curves data data-ascii data-binary data-raw data-urlencode "
    "delegation dns-interface dns-ipv4-addr dns-ipv6-addr dns-servers doh-url dump-header ech egd-file engine "
    "etag-compare etag-save expect100-timeout form form-string ftp-account ftp-alternative-to-user ftp-method ftp-port "
    "ftp-ssl-ccc-mode happy-eyeballs-timeout-ms haproxy-clientip header hostpubmd5 hostpubsha256 hsts interface "
    "ip-tos ipfs-gateway json keepalive-cnt keepalive-time key key-type krb libcurl limit-rate local-port login-options "
    "mail-auth mail-from mail-rcpt max-filesize max-redirs max-time netrc-file noproxy oauth2-bearer output output-dir "
    "parallel-max pass pinnedpubkey postquote preproxy prequote proto proto-default proto-redir proxy proxy-cacert "
    "proxy-capath proxy-cert proxy-cert-type proxy-ciphers proxy-crlfile proxy-header proxy-key proxy-key-type proxy-pass "
    "proxy-pinnedpubkey proxy-service-name proxy-tls13-ciphers proxy-tlsauthtype proxy-tlspassword proxy-tlsuser "
    "proxy-user proxy1.0 pubkey quote random-file range rate referer request request-target resolve retry retry-delay "
    "retry-max-time sasl-authzid service-name socks4 socks4a socks5 socks5-gssapi-service socks5-hostname speed-limit "
    "speed-time stderr telnet-option tftp-blksize time-cond tls-max tls13-ciphers tlsauthtype tlspassword tlsuser trace "
    "trace-ascii trace-config unix-socket upload-file url url-query user user-agent variable vlan-priority write-out".split()
)
_CURL_ODDAJE = re.compile(r"form(?:-string)?|upload-file|json|mail-(?:from|rcpt)|(?:pre|post)?quote|config")
_CURL_GDZIE_INDZIEJ = re.compile(r"proxy(?:1\.0)?|preproxy|socks\w+(?:-hostname)?|connect-to|resolve")

_WGET_Z_WARTOSCIA = frozenset("aeiBtOTwQPUlARDIXo")
_WGET_DLUGIE = (  # wget przyjmuje też początek długiej nazwy: „--post-d=x”
    "post-data post-file body-data body-file method execute header output-document output-file append-output input-file "
    "user-agent referer user password http-user http-password timeout tries wait limit-rate directory-prefix level accept "
    "reject domains base quota load-cookies save-cookies certificate private-key ca-certificate"
).split()
_WGET_ODDAJE = re.compile(r"(?:post|body)[-_]?(?:data|file)", re.I)


@dataclass
class Zadanie:
    """Jedno polecenie: czy oddaje treść, jaką metodą, dokąd i do jakich plików zapisuje odpowiedź."""

    tresc: bool = False  # wysyła dane, plik albo rozkaz dla serwera
    metody: list[str] = field(default_factory=list)  # nazwane w poleceniu; pusto: zwykła
    adresy: list[str] = field(default_factory=list)
    pliki: list[str] = field(default_factory=list)
    pod_nazwa_ze_strony: bool = False
    posrednik: bool = False  # adres z polecenia nie mówi, dokąd to naprawdę pójdzie

    @property
    def zmienia(self) -> bool:
        return self.tresc or any(m.upper() not in POBIERAJA for m in self.metody)

    @property
    def usuwa(self) -> bool:
        return any(m.upper() == "DELETE" for m in self.metody)

    @property
    def tutaj(self) -> bool:
        """Wszystko idzie do programu na tym komputerze."""
        return bool(self.adresy) and not self.posrednik and all(map(ten_komputer, self.adresy))


def ten_komputer(adres: str) -> bool:
    try:
        host = (urlsplit(adres if "://" in adres else f"http://{adres}").hostname or "").casefold()
    except ValueError:
        return False
    if host in ("localhost", "0.0.0.0") or re.fullmatch(r"[\w-]+\.(?:local|localhost)", host):  # noqa: S104
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def czytaj(prog: str, sl: list[str], z_tresci: Collection[str] = ()) -> Zadanie | None:
    """`sl`: słowa polecenia razem z nazwą programu, `z_tresci`: `zmienne.z_trescia` całego polecenia. None: to nie jest
    program, który ten plik zna."""
    if prog in ("curl", "curlie"):
        z = _curl(sl, z_tresci)
        if prog == "curlie":  # opcje curla, a dane i metoda jak w httpie
            z.adresy, inne = [], z.adresy
            _pola(z, inne, z_tresci)
        return z
    if prog == "wget":
        return _wget(sl)
    if prog in ("http", "https", "xh", "xhs"):
        return _httpie(sl, z_tresci)
    return None


def _bez_plikow(sl: list[str], z: Zadanie) -> list[str]:
    """Słowa bez „> plik” i „< plik”. Plik po „>” to też miejsce, w którym ląduje odpowiedź."""
    wynik, i = [], 1
    while i < len(sl):
        if re.fullmatch(r"[<>&]+", sl[i]):
            if ">" in sl[i]:
                z.pliki += sl[i + 1 : i + 2]
            i += 2
        else:
            wynik.append(sl[i])
            i += 1
    return wynik


def _curl(sl: list[str], z_tresci: Collection[str]) -> Zadanie:
    z = Zadanie()
    slowa = _bez_plikow(sl, z)
    w_adresie, dane, i = False, [], 0  # `-G`: dane z „-d” idą do adresu, a zapytanie zostaje zwykłym pobraniem
    while i < len(slowa):
        x, i = slowa[i], i + 1
        opcje: list[tuple[str, str]] = []
        if x.startswith("--") and len(x) > 2:
            nazwa = x[2:].removeprefix("expand-")
            z.tresc = z.tresc or x.startswith("--expand-")  # wstawia zmienną, a ta może być treścią pliku
            nazwa, jest, wartosc = nazwa.partition("=")
            if nazwa in _CURL_Z_WARTOSCIA and not jest:
                wartosc, i = "".join(slowa[i : i + 1]), i + 1
            opcje.append((nazwa, wartosc))
        elif x.startswith("-") and len(x) > 1:
            for nr, litera in enumerate(x[1:], 2):
                if litera in _CURL_LITERY:
                    wartosc = x[nr:]
                    if not wartosc:
                        wartosc, i = "".join(slowa[i : i + 1]), i + 1
                    opcje.append((_CURL_LITERY[litera], wartosc))
                    break
                opcje.append((_CURL_BEZ_WARTOSCI.get(litera, ""), ""))
        elif x != "-":
            z.adresy.append(x)
        for nazwa, wartosc in opcje:
            if nazwa == "next":
                z.tresc, w_adresie, dane = z.tresc or _dane_oddaja(dane, w_adresie, z_tresci), False, []
            elif nazwa == "get":
                w_adresie = True
            elif nazwa.startswith("data"):
                dane.append((nazwa, wartosc))
            elif _CURL_ODDAJE.fullmatch(nazwa) or (nazwa == "header" and wartosc.startswith("@")):
                z.tresc = True
            elif nazwa == "url-query":
                z.tresc = z.tresc or _z_pliku("data-urlencode", wartosc, z_tresci)
            elif nazwa == "request":
                z.metody.append(wartosc.strip())
            elif nazwa == "header" and (m := _INNA_METODA.match(wartosc)):
                z.metody.append(m[1])
            elif nazwa == "url":
                z.adresy.append(wartosc)
            elif nazwa == "output":
                z.pliki.append(wartosc)
            elif nazwa.startswith("remote-name"):
                z.pod_nazwa_ze_strony = True
            elif _CURL_GDZIE_INDZIEJ.fullmatch(nazwa):
                z.posrednik = True
    z.tresc = z.tresc or _dane_oddaja(dane, w_adresie, z_tresci)
    return z


def _dane_oddaja(dane: list[tuple[str, str]], w_adresie: bool, z_tresci: Collection[str]) -> bool:
    return any(not w_adresie or _z_pliku(nazwa, x, z_tresci) for nazwa, x in dane)


def _z_pliku(nazwa: str, x: str, z_tresci: Collection[str]) -> bool:
    """Czy do adresu trafi treść pliku albo wynik innego polecenia, a nie samo słowo wpisane w poleceniu."""
    if zmienne.niesie_tresc(x, z_tresci):
        return True
    if nazwa == "data-raw":
        return False
    przed = x.split("=", 1)[0] if nazwa == "data-urlencode" else x[:1]  # „nazwa@plik”; po „=” to już zwykły tekst
    m = re.match(r"\$\{?(\w+)", x)  # „x=@plik; curl -G -d $x”
    return "@" in przed or bool(m and f"@{m[1]}" in z_tresci)


def _wget(sl: list[str]) -> Zadanie:
    z = Zadanie(pod_nazwa_ze_strony=True)
    slowa, i = _bez_plikow(sl, z), 0
    while i < len(slowa):
        x, i = slowa[i], i + 1
        nazwa, wartosc = "", ""
        if x.startswith("--") and len(x) > 2:
            nazwa, jest, wartosc = x[2:].partition("=")
            pelne = [n for n in _WGET_DLUGIE if n.startswith(nazwa)] if len(nazwa) > 2 else []
            nazwa = nazwa if nazwa in pelne or not pelne else pelne[0]
            if pelne and not jest:
                wartosc, i = "".join(slowa[i : i + 1]), i + 1
        elif x.startswith("-") and len(x) > 1:
            nr = 1
            while nr < len(x):
                litera, nr = x[nr], nr + 1
                if litera == "n":  # „-nc”, „-nv”: druga litera należy do pierwszej
                    nr += 1
                elif litera in _WGET_Z_WARTOSCIA:
                    wartosc = x[nr:]
                    if not wartosc:
                        wartosc, i = "".join(slowa[i : i + 1]), i + 1
                    nazwa = {"O": "output-document", "e": "execute"}.get(litera, "")
                    break
        else:
            z.adresy.append(x)
        if nazwa == "execute":  # „-e post_data=x” to ta sama opcja w innym zapisie
            nazwa, _, wartosc = (y.strip() for y in wartosc.partition("="))
        if _WGET_ODDAJE.fullmatch(nazwa):
            z.tresc = True
        elif nazwa == "method":
            z.metody.append(wartosc)
        elif nazwa == "header" and (m := _INNA_METODA.match(wartosc)):
            z.metody.append(m[1])
        elif nazwa == "output-document":
            z.pliki.append(wartosc)
        elif re.fullmatch(r"https?_proxy", nazwa):
            z.posrednik = True
    return z


_HTTPIE_Z_WARTOSCIA = frozenset(
    "-s -o -a -A -p -P --style --output --auth --auth-type --print --session --session-read-only --timeout --verify --cert "
    "--cert-key --proxy --max-redirects --response-charset --response-mime --format-options --ssl --ciphers --bearer".split()
)


def _httpie(sl: list[str], z_tresci: Collection[str]) -> Zadanie:
    z = Zadanie(tresc="<" in sl or "<<<" in sl)
    slowa, zwykle, i = _bez_plikow(sl, z), [], 0
    while i < len(slowa):
        x, i = slowa[i], i + 1
        if x.startswith("-"):
            z.tresc = z.tresc or x.startswith("--raw")
            z.posrednik = z.posrednik or x.startswith("--proxy")
            i += x in _HTTPIE_Z_WARTOSCIA
        else:
            zwykle.append(x)
    _pola(z, zwykle, z_tresci)
    return z


def _pola(z: Zadanie, slowa: list[str], z_tresci: Collection[str]) -> None:
    """„[METODA] ADRES [pole=wartość …]”. „a==b” trafia do adresu, a „Nagłówek:x” do nagłówka."""
    pole = re.compile(r"[^=:@/\s]+(?::?=@?(?!=)|@)")
    if re.fullmatch(r"[A-Za-z]+", "".join(slowa[:1])) and len(slowa) > 1 and not pole.match(slowa[1]):
        z.metody.append(slowa[0])
        slowa = slowa[1:]
    z.adresy += [f"localhost{x}" if x.startswith(":") else x for x in slowa[:1]]  # „:3000/a” to ten komputer
    do_adresu = [x.partition("==")[2] for x in slowa[1:] if "==" in x and not pole.match(x)]
    z.tresc = (
        z.tresc
        or any(map(pole.match, slowa[1:]))
        or any(x.startswith("@") or zmienne.niesie_tresc(x, z_tresci) for x in do_adresu)
    )


def gh_api(sl: list[str]) -> str:
    """Metoda, którą pójdzie `gh api …`. Pola zmieniają zwykłe pobranie w POST, chyba że metoda jest podana."""
    metoda, pola, i = "", [], 1
    while i < len(sl):
        x, i = sl[i], i + 1
        nazwa, jest, wartosc = x.partition("=") if x.startswith("--") else (x[:2], len(x) > 2, x[2:].removeprefix("="))
        if x == "-i" or nazwa not in _GH_Z_WARTOSCIA:
            continue
        if not jest:
            wartosc, i = "".join(sl[i : i + 1]), i + 1
        if nazwa in ("-X", "--method"):
            metoda = wartosc.upper()
        elif nazwa in ("-f", "-F", "--field", "--raw-field", "--input"):
            pola.append(wartosc)
    if "graphql" in sl and pola:  # samo pytanie też idzie przez POST
        czyta = all(not re.search(r"\bmutation\b", x) and not re.match(r"query=[@$]", x) for x in pola)
        return "GET" if czyta and "--input" not in sl else "POST"
    return metoda or ("POST" if pola else "GET")


_GH_Z_WARTOSCIA = frozenset(
    "-X --method -f -F --field --raw-field --input -H --header -q --jq -t --template -p --preview --hostname --cache".split()
)
