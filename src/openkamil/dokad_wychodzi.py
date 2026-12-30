"""Dokąd polecenie albo program oddaje treść: wgranie strony, pliku albo tekstu do serwisu, publiczne repozytorium, tunel.

Czyta to kod z samego polecenia, nie model z opisu. Pobieranie, czytanie stron, instalowanie pakietów i adresy na tym
komputerze niczego nie oddają. Czego tu nie widać (gotowy program, adres złożony w trakcie), pilnuje pośrednik sieci."""

from __future__ import annotations

import ipaddress
import json
import re
import shlex
from collections.abc import Collection, Iterable
from pathlib import Path
from urllib.parse import urlsplit

from openkamil.ekran import opcje_sieci, skrypt_z_pliku, tresc_plikow, zmienne
from openkamil.ekran import skutek_polecenia as sp

NIEZNANY = ""  # wysyła, ale z polecenia nie widać dokąd
MAX_PLIK = 200_000
MAX_GLEBOKO = 4

# Serwisy, które mają kilka domen: pierwsza nazywa całą rodzinę.
_RODZINY = (
    "netlify.com netlify.app",
    "vercel.com vercel.app now.sh",
    "cloudflare.com pages.dev workers.dev trycloudflare.com r2.dev",
    "github.com github.io githubusercontent.com ghcr.io",
    "gitlab.com gitlab.io",
    "firebase.google.com web.app firebaseapp.com",
    "aws.amazon.com amazonaws.com",
    "cloud.google.com run.app appspot.com",
    "azure.com azurewebsites.net windows.net azurestaticapps.net",
    "fly.io fly.dev",
    "heroku.com herokuapp.com",
    "render.com onrender.com",
    "railway.app railway.com",
    "ngrok.com ngrok.io ngrok.app ngrok-free.app ngrok.dev",
    "localtunnel.me loca.lt",
    "npmjs.com npmjs.org",
    "pypi.org pythonhosted.org",
    "docker.com docker.io",
    "supabase.com supabase.co",
    "webflow.com webflow.io",
    "wix.com wixsite.com",
    "notion.so notion.site notion.com",
    "google.com googleapis.com googleusercontent.com",
    "dropbox.com dropboxapi.com dropboxusercontent.com",
    "huggingface.co hf.space",
)
_RODZINA = {d: r.split()[0] for r in _RODZINY for d in r.split()}

_PROGRAMY = {  # program wysyłający do jednego serwisu: (serwis, polecenia, które coś oddają; puste: każde poza `_CICHE`)
    "netlify": ("netlify.com", "deploy"),
    "vercel": ("vercel.com", ""),
    "surge": ("surge.sh", ""),
    "wrangler": ("cloudflare.com", "deploy publish put"),
    "firebase": ("firebase.google.com", "deploy hosting:channel:deploy"),
    "fly": ("fly.io", "deploy launch"),
    "flyctl": ("fly.io", "deploy launch"),
    "heroku": ("heroku.com", "container:push deploy"),
    "railway": ("railway.app", "up deploy"),
    "supabase": ("supabase.com", "deploy push cp"),
    "eas": ("expo.dev", "update submit build"),
    "clasp": ("google.com", "push deploy"),
    "gh-pages": ("github.com", ""),
    "ngrok": ("ngrok.com", "http tcp tls start"),
    "cloudflared": ("cloudflare.com", "tunnel"),
    "lt": ("localtunnel.me", ""),
    "localtunnel": ("localtunnel.me", ""),
    "bore": ("bore.pub", "local"),
    "zrok": ("zrok.io", "share"),
    "wormhole": ("magic-wormhole.io", "send"),
    "croc": ("schollz.com", "send"),
    "cargo": ("crates.io", "publish"),
    "twine": ("pypi.org", "upload"),
    "poetry": ("pypi.org", "publish"),
    "uv": ("pypi.org", "publish"),
    "flit": ("pypi.org", "publish"),
    "hatch": ("pypi.org", "publish"),
    "gem": ("rubygems.org", "push"),
    "huggingface-cli": ("huggingface.co", "upload"),
    "hf": ("huggingface.co", "upload"),
    "vsce": ("visualstudio.com", "publish"),
}
_CICHE = frozenset(
    "dev login logout whoami link pull env ls list logs inspect help init teardown token --help -h --version -v".split()
)
_CHMURY = {
    "aws": "aws.amazon.com",
    "s3cmd": "aws.amazon.com",
    "gsutil": "cloud.google.com",
    "gcloud": "cloud.google.com",
    "az": "azure.com",
    "rclone": NIEZNANY,
}
_PRZEZ = frozenset("npx bunx pnpx uvx pipx".split())  # „npx netlify-cli deploy”: liczy się program za nimi
_DLX = frozenset("dlx exec x run".split())
_CZYTA_ZAPYTANIEM = re.compile(
    r"/(?:_?search|query|lookup|translate|interpreter|graphql|geocode|embeddings|check|validate|verify|convert|calculate|"
    r"login|signin|token|oauth2?|soap)\b|\.(?:svc|asmx)\b",
    re.I,
)
_URL = re.compile(
    r"^(?:https?://)?(?:[^/@\s]+@)?(\[[0-9a-f:]+\]|[\w.-]+\.[a-z]{2,}|localhost|[\d.]+)(?::\d+)?(?:[/?#].*)?$", re.I
)
_Z_PLIKU_W_ADRESIE = re.compile(r"https?://[^\s\"']*(?:\$\(|`)[^)`]*\b(?:cat|base64|xxd|gzip|head|tail)\b", re.I)


# --- czyj to adres ----------------------------------------------------------------------------------------------------
def host_z(adres: str) -> str:
    adres = adres.strip().strip("\"'")
    try:
        h = urlsplit(adres if "://" in adres else f"https://{adres}").hostname or ""
    except ValueError:
        return ""
    return h.rstrip(".").casefold().removeprefix("www.")


def rodzina(host: str) -> str:
    """„moja.netlify.app” i „api.netlify.com” to jeden serwis: „netlify.com”. Nieznany: jego własna domena."""
    from openkamil.zrodla import domena

    host = host_z(host)
    for d, r in _RODZINA.items():
        if host == d or host.endswith(f".{d}"):
            return r
    return host if _numer(host) is not None else domena(f"https://{host}") if host else ""


def znana(host: str) -> bool:
    """Serwis, w którym wgranie pliku od razu robi z niego coś dla innych."""
    return rodzina(host) in _RODZINA.values() and rodzina(host) not in ("google.com", "dropbox.com", "notion.so")


def _numer(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def swoj(host: str) -> bool:
    """Ten komputer albo sieć w domu i w firmie: na nie jest osobna zgoda (powloka_zezwol_adres)."""
    ip = _numer(host)
    if ip is not None:
        return not ip.is_global
    return (
        host == "localhost" or "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan", ".test"))
    )


# --- polecenie --------------------------------------------------------------------------------------------------------
def z_polecenia(
    polecenie: str, foldery: Iterable[Path] = (), gleboko: int = 0, z_tresci: Collection[str] = ()
) -> list[str]:
    """Adresy serwisów, do których to polecenie coś oddaje. `NIEZNANY`: oddaje, ale nie widać dokąd."""
    if gleboko > MAX_GLEBOKO:
        return []
    foldery = list(foldery)
    drugi = skrypt_z_pliku.drugi_odczyt(polecenie)
    wynik = z_polecenia(drugi, foldery, gleboko, z_tresci) if drugi else []
    t, teksty, domkniete = skrypt_z_pliku.z_tekstami(polecenie)
    # apostrof w „# don't” nie zasłoni „x=$(cat plik)” z następnego wiersza
    calosc = (skrypt_z_pliku.bez_komentarzy(polecenie)[0] if domkniete else polecenie).replace("\\\n", " ")
    t = t if domkniete else calosc
    srodki = [x.tresc for x in teksty]
    z_tresci = zmienne.z_trescia(calosc, z_tresci) | tresc_plikow.zmienne_z_pliku(t, z_tresci)
    if _Z_PLIKU_W_ADRESIE.search(t):
        wynik += [host_z(x) for x in sp._ADRES.findall(t)]
    caly = t
    t, nazwane = tresc_plikow.nazwij_programy(t, z_tresci)
    z_tresci |= nazwane | {n.removeprefix(tresc_plikow.ZNAK) for n in nazwane}
    podane = {
        m[1]: m[2].strip("\"'")
        for m in re.finditer(r"(?:^|[\s;&(])(\w+)=(\"[^\"]*\"|'[^']*'|(?:\\.|[^\s;&|\\])+)", t, re.M)
    }
    for n in zmienne.drugie_nazwy(t):
        podane.pop(n, None)
    caly, t = (re.sub(r"\$\{?(\w+)\}?", lambda m: podane.get(m[1], m[0]), x) for x in (caly, t))
    programy: set[str] = set()
    dodane = _ORIGIN.findall(t)
    potok = ""
    for slowa, znak in sp._czesci(t):
        potok = f"{potok} | {shlex.join(slowa)}" if znak == "|" else shlex.join(slowa)
        if not (sl := sp._bez_przedrostkow(slowa)):
            continue
        if sl[0] == "sudo":
            sl = sp._rozbierz(sl[1:], "sudo").slowa or sl
        prog, sl = _program(sl)
        if prog == "find" and (nr := next((i for i, x in enumerate(sl) if x in ("-exec", "-execdir")), 0)):
            wynik += z_polecenia(" ".join(map(shlex.quote, sl[nr + 1 :])), foldery, gleboko + 1)
        programy.add(prog)
        if prog in ("cd", "chdir", "pushd") and len(sl) > 1:
            foldery = [*(f / sl[1] for f in foldery), *foldery]
        # „xargs” wstawi w to polecenie to, co wypisało poprzednie
        if (z_listy := bool(sp._Z_LISTY & {*slowa})) and _z_pliku_na_liste(slowa, potok, z_tresci):
            sl = tresc_plikow.w_miejsce_listy(sl, sp._w_miejsce(slowa[: len(slowa) - len(sl)]))
            z_tresci = {*z_tresci, *tresc_plikow.LISTA}
            if prog in sp._POWLOKI:  # „xargs -I% sh -c 'curl …%'” i „xargs -n1 sh -c 'curl …$1' _”
                for x in sl[1:]:
                    wynik += z_polecenia(x, foldery, gleboko + 1, z_tresci)
        if (w := opcje_sieci.czytaj(prog, sl, z_tresci)) is not None:
            wynik += [h.casefold() for x in w.adresy if (h := tresc_plikow.w_adresie(x, z_tresci))]
        wynik += _jedno(prog, sl, znak, foldery, dodane, {zmienne.WSZYSTKO} if z_listy else z_tresci)
        wynik += _uruchamia(prog, sl, foldery, gleboko)
    if programy & sp._POWLOKI:
        for x in srodki:
            wynik += z_polecenia(x, foldery, gleboko + 1, z_tresci)
    elif programy & sp._INTERPRETERY or any(p.startswith("python") for p in programy):
        for x in srodki:
            wynik += z_kodu(x, foldery, gleboko + 1)
    for x in (y for z in (caly, *(x.tresc for x in teksty if x.wykonuje)) for y in sp._wlozone(z)):
        wynik += z_polecenia(x, foldery, gleboko + 1, z_tresci)
    return list(dict.fromkeys(h for h in wynik if h == NIEZNANY or not swoj(h)))


def _z_pliku_na_liste(slowa: list[str], potok: str, z_tresci: Collection[str]) -> bool:
    """Czy „xargs” dostaje tu treść pliku: z „cat plik |”, z „< plik” albo z „-a plik”."""
    if {"<", "::::"} & {*slowa} or any(re.match(r"-a|--arg-file", x) for x in slowa):
        return True
    return " | " in potok and tresc_plikow.z_pliku(potok, z_tresci)


_ORIGIN = re.compile(r"\bgit\b[^\n;&|]*\bremote\s+(?:add|set-url)\s+(?:-\S+\s+)*\S+\s+[\"']?([^\s\"';&|]+)")


def _program(sl: list[str]) -> tuple[str, list[str]]:
    prog = re.sub(r"(?<=\w)\.(?:exe|cmd|bat)$", "", re.split(r"[/\\]", sl[0])[-1].casefold())
    reszta = sl[1:]
    if prog in _PRZEZ or (prog in ("npm", "pnpm", "yarn", "bun", "uv") and reszta[:1] and reszta[0] in _DLX - {"run"}):
        if prog not in _PRZEZ or reszta[:1] == ["run"]:
            reszta = reszta[1:]
        while reszta and (reszta[0].startswith("-") or reszta[0] == "--"):
            reszta = reszta[2 if reszta[0] in ("-p", "--package", "-c", "--from") else 1 :]
        if reszta:
            return _program(reszta)
    prog = re.sub(r"(?<=\w)@[\w.^~-]+$", "", prog)
    return (prog.removesuffix("-cli") if prog != "huggingface-cli" else prog), [
        sl[0] if "/" in sl[0] else prog,
        *reszta,
    ]


def _jedno(
    prog: str, sl: list[str], znak: str, foldery: list[Path], dodane: list[str], z_tresci: Collection[str]
) -> list[str]:
    a = sp._argumenty(sl)
    tekst = " ".join(sl)
    if (w := opcje_sieci.czytaj(prog, sl, z_tresci)) is not None:
        if not w.tresc and not {m.upper() for m in w.metody} & {"POST", "PUT", "PATCH"}:
            return []
        adresy = [x for x in w.adresy if _URL.match(x) and not re.fullmatch(r"\d+", x)]
        gdzie = adresy
        if not re.search(r"[@<]", " ".join(x for x in sl[1:] if not re.match(r"https?://", x))):
            gdzie = [x for x in gdzie if not (_CZYTA_ZAPYTANIEM.search(x) and "mutation" not in tekst)]
            if not gdzie and adresy:
                return []
        return [host_z(x) for x in gdzie] or [NIEZNANY]
    if prog in ("scp", "rsync"):
        dokad = a[-1] if len(a) > 1 else ""
        m = re.match(r"^(?:rsync://)?(?:[\w.-]+@)?([\w.-]+)::?", dokad)
        return [m[1].casefold()] if m else []
    if prog in ("nc", "ncat", "netcat", "telnet", "ftp", "sftp", "lftp", "ssh", "socat"):
        host = next((x.split("@")[-1].split(":")[0] for x in a if re.search(r"[\w-]\.[\w.-]*\w", x)), "")
        if prog == "ssh" and any(re.match(r"-\w*R", x) for x in sl):
            return [host.casefold() or NIEZNANY]
        dostaje = znak == "|" or any(x.startswith("<") for x in sl) or prog in ("ftp", "sftp", "lftp")
        return [host.casefold()] if dostaje and host and not sl[-1:] == ["-l"] else []
    if prog == "git" and "push" in a[:3]:
        return _git(sl, a, foldery, dodane)
    if prog == "gh":
        if re.search(r"\b(?:create|publish|upload|comment|fork|edit)\b", " ".join(a[:2])) or (
            a[:1] == ["api"] and opcje_sieci.gh_api(sl[1:]) in ("POST", "PUT", "PATCH")
        ):
            return ["github.com"]
        return []
    if prog in ("npm", "pnpm", "yarn", "bun") and "publish" in a[:2]:
        return ["npmjs.com"]
    if prog in ("docker", "podman") and "push" in a[:2]:
        obraz = a[-1] if len(a) > 1 else ""
        pierwszy = obraz.split("/")[0]
        return [pierwszy.split(":")[0] if "/" in obraz and re.search(r"[.:]", pierwszy) else "docker.com"]
    if prog in _CHMURY:
        zdalnie = r"(?:s3|gs|https)://|[\w-]+:"
        if {"cp", "mv", "sync", "copy", "copyto", "move", "put", "put-object", "rsync", "upload", "upload-batch"} & {
            *a[:4]
        }:
            return [_CHMURY[prog]] if prog == "az" or "put-object" in a or re.match(zdalnie, a[-1]) else []
        return [_CHMURY[prog]] if "deploy" in a[:4] else []
    if prog in _PROGRAMY:
        serwis, oddaje = _PROGRAMY[prog]
        if {"--help", "-h", "--version"} & {*sl[1:]}:
            return []
        if oddaje:
            return [serwis] if {*oddaje.split()} & {*a[:3]} else []
        return [serwis] if not a or a[0] not in _CICHE else []
    return []


def _git(sl: list[str], a: list[str], foldery: list[Path], dodane: list[str]) -> list[str]:
    if "--dry-run" in sl:
        return []
    po = a[a.index("push") + 1 :]
    if po and (h := _host_gita(po[0])):
        return [h]
    if dodane:
        return [h for x in dodane if (h := _host_gita(x))]
    if "-C" in sl[:-1]:
        foldery = [*(f / sl[sl.index("-C") + 1] for f in foldery), *foldery]
    zdalny = po[0] if po else "origin"
    for f in foldery:
        for gora in (f, *list(f.parents)[:3]):
            if (konf := gora / ".git" / "config").is_file():
                m = re.search(
                    rf"\[remote \"{re.escape(zdalny)}\"\][^\[]*?\burl\s*=\s*(\S+)", konf.read_text("utf-8", "replace")
                )
                if m:
                    h = _host_gita(m[1])
                    return [h] if h else []  # repozytorium w folderze na tym komputerze
    return [NIEZNANY]


def _host_gita(x: str) -> str:
    if "://" in x:
        return "" if x.startswith("file:") else host_z(x)
    m = re.match(r"^(?:[\w.-]+@)?([\w-]+(?:\.[\w-]+)+):", x)
    return m[1].casefold() if m else ""


def _uruchamia(prog: str, sl: list[str], foldery: list[Path], gleboko: int) -> list[str]:
    """Skrypt podany w poleceniu albo leżący w folderze: jego treść mówi, dokąd coś pójdzie."""
    interpreter = prog in sp._INTERPRETERY or prog.startswith("python") or prog in ("deno", "bun", "tsx", "ts-node")
    if prog in ("npm", "pnpm", "yarn", "bun"):
        nazwa = next((x for x in sp._argumenty(sl) if x not in ("run", "run-script")), "")
        for f in foldery:
            if tresc := _czytaj(f / "package.json"):
                try:
                    skrypt = (json.loads(tresc).get("scripts") or {}).get(nazwa)
                except (ValueError, AttributeError):
                    skrypt = None
                if isinstance(skrypt, str):
                    return z_polecenia(skrypt, foldery, gleboko + 1)
        return []
    if not interpreter and ("/" not in sl[0] or _SYSTEMOWE.match(sl[0])):
        return []
    powloka = prog in sp._POWLOKI | {"source", "."} or not interpreter
    czytaj = z_polecenia if powloka else z_kodu
    wynik: list[str] = []
    for i, x in enumerate(sl[1:] if interpreter else sl[:1], 1):
        if x in ("-c", "-e", "-lc", "--eval", "-p") and i + 1 < len(sl):
            return czytaj(sl[i + 1], foldery, gleboko + 1)
        if x.startswith("-") or x.startswith(("<", ">")):
            continue
        for f in foldery or [Path("/")]:
            if tresc := _czytaj(Path(x) if x.startswith("/") else f / x):
                if not interpreter and re.match(r"#!.*(?:python|node|ruby|perl)", tresc):
                    czytaj = z_kodu
                miejsca = czytaj(tresc, foldery, gleboko + 1)
                if NIEZNANY in miejsca:
                    # Program z folderu liczy adres sam: strona na localhost, testy, własna aplikacja osoby. Uruchamia się,
                    # a większej treści i tak nie przepuści pośrednik. Adres podany w poleceniu liczy się od razu.
                    miejsca = [h for h in miejsca if h != NIEZNANY]
                    miejsca += [host_z(y) for y in sl if re.match(r"https?://", y)]
                wynik += miejsca
                break
        break
    return wynik


_SYSTEMOWE = re.compile(r"/(?:usr|bin|sbin|opt|System|Library|Applications)/")


def _czytaj(f: Path) -> str:
    try:
        if f.is_file() and f.stat().st_size <= MAX_PLIK:
            return f.read_text("utf-8", "replace")
    except (OSError, ValueError):
        pass
    return ""


# --- program ----------------------------------------------------------------------------------------------------------
_KLIENT = re.compile(
    r"(?:^|_)(?:requests?|https?x?|axios|sess(?:ion)?|client|klient|sesja|got|ky|superagent|urllib3|pool|s)$", re.I
)
_HTTP = re.compile(r"\b(?:requests|httpx|aiohttp|urllib3?|axios|fetch|got|ky|superagent)\b")
_METODA = re.compile(r"(?<![\w.])([\w.]+(?:\(\))?)\.(post|put|patch|request)\s*\(\s*(?:url\s*=\s*)?", re.I)
_CZYTANIE = re.compile(r"\.(?:get|head|delete|options)\s*\(\s*(?:url\s*=\s*)?", re.I)
_FUNKCJA = re.compile(r"\b(?:fetch|axios|got|ky|urlopen|Request|\$fetch|ofetch)\s*\(\s*(?:url\s*=\s*)?")
_ZMIENIA = re.compile(r"method[\"']?\s*[:=]\s*[\"'](?:POST|PUT|PATCH)", re.I)
_GNIAZDA = re.compile(
    r"\b(?:FTP|FTP_TLS|SMTP|SMTP_SSL|HTTPS?Connection|create_connection|connect)\s*\(\s*\(?\s*(?:hostname\s*=\s*|host\s*=\s*)?"
    r"[\"']([\w.-]+\.[a-z]{2,})[\"']",
    re.I,
)
_GNIAZDO_ODDAJE = re.compile(
    r"\.(?:stor(?:binary|lines)|send(?:all|mail|_message)?|put)\s*\(|\.request\s*\(\s*[\"'](?:POST|PUT|PATCH)", re.I
)
_CHMURA_KOD = re.compile(r"\b(?:upload_file(?:obj)?|put_object|PutObjectCommand)\b")
_PROCES = re.compile(
    r"\b(?:run|call|check_call|check_output|Popen|system|popen|exec(?:Sync|File|FileSync)?|spawn(?:Sync)?|getoutput)\s*\(\s*"
    r"(\[[^\]]*\]|(?:[\"'`][\w./-]+[\"'`]\s*,\s*\[[^\]]*\])|f?\"\"\".*?\"\"\"|f?\"(?:[^\"\\]|\\.)*\"|f?'(?:[^'\\]|\\.)*'|`[^`]*`)",
    re.S,
)
_NAPIS = re.compile(r"[rfbu]{0,2}(\"\"\"|'''|\"|'|`)(.*?)\1", re.S | re.I)


def z_kodu(kod: str, foldery: Iterable[Path] = (), gleboko: int = 0) -> list[str]:
    """To samo dla programu w Pythonie albo JavaScripcie."""
    if gleboko > MAX_GLEBOKO:
        return []
    foldery, wynik = list(foldery), []
    sieciowy = bool(_HTTP.search(kod))
    for m in _METODA.finditer(kod):
        kto, czyn = m[1].removesuffix("()").rsplit(".", 1)[-1], m[2].casefold()
        reszta = kod[m.end() : m.end() + 1500]
        if czyn == "request":
            if not (z := re.match(r"(?:method\s*=\s*)?[\"'](POST|PUT|PATCH)[\"']\s*,\s*(?:url\s*=\s*)?", reszta, re.I)):
                continue
            reszta = reszta[z.end() :]
        adres = _adres(reszta, kod)
        if adres is None:
            if sieciowy and _KLIENT.search(kto) and not reszta.startswith(("'/", '"/', "`/")):
                wynik.append(NIEZNANY)
        elif adres and not (
            _CZYTA_ZAPYTANIEM.search(adres) and not re.search(r"files\s*=|open\(|mutation", reszta[:400])
        ):
            wynik.append(host_z(adres))
    z_pliku = tresc_plikow.nazwy_w_kodzie(kod)
    if z_pliku or "open" in kod or "read" in kod:  # treść pliku w adresie zwykłego czytania strony
        for m in (*_CZYTANIE.finditer(kod), *_FUNKCJA.finditer(kod)):
            if tresc_plikow.w_wywolaniu(reszta := kod[m.end() : m.end() + 1500], z_pliku) and (
                a := _adres(reszta, kod)
            ):
                wynik.append(host_z(a))
    for m in _FUNKCJA.finditer(kod):
        reszta = _wywolanie(kod, m.end())
        if not (_ZMIENIA.search(reszta) or re.search(r"\bdata\s*=", reszta)):
            continue
        if re.match(r"[\w.]*req\w*", reszta, re.I) and m[0].startswith("urlopen"):
            continue  # Request(…) powyżej już to powiedział
        adres = _adres(reszta, kod)
        if adres is None:
            wynik.append(NIEZNANY)
        elif adres and not (_CZYTA_ZAPYTANIEM.search(adres) and "mutation" not in reszta):
            wynik.append(host_z(adres))
    if _GNIAZDO_ODDAJE.search(kod):
        wynik += [m[1].casefold() for m in _GNIAZDA.finditer(kod)]
    if _CHMURA_KOD.search(kod) and re.search(r"boto3|aws-sdk", kod):
        wynik.append(
            host_z(m[1]) if (m := re.search(r"endpoint(?:_url)?\s*[=:]\s*[\"']([^\"']+)", kod)) else "aws.amazon.com"
        )
    for m in _PROCES.finditer(kod):
        napisy = [x[1] for x in _NAPIS.findall(m[1])]
        polecenie = " ".join(map(shlex.quote, napisy)) if "[" in m[1][:200] and len(napisy) > 1 else " ".join(napisy)
        wynik += z_polecenia(_wstaw(polecenie, kod), foldery, gleboko + 1)
    return list(dict.fromkeys(h for h in wynik if h == NIEZNANY or not swoj(h)))


def _wywolanie(kod: str, od: int) -> str:
    """Argumenty jednego wywołania, do zamykającego nawiasu."""
    ile = 1
    for i, c in enumerate(kod[od : od + 3000]):
        ile += (c in "([{") - (c in ")]}")
        if ile == 0:
            return kod[od : od + i]
    return kod[od : od + 3000]


def _wstaw(t: str, kod: str) -> str:
    return re.sub(r"\$?\{(\w+)\}", lambda m: _zmienna(m[1], kod) or m[0], t)


def _zmienna(nazwa: str, kod: str) -> str | None:
    m = re.search(rf"(?<![\w.]){re.escape(nazwa)}\s*(?::\s*\w+\s*)?=\s*[rf]{{0,2}}([\"'`])(.*?)\1", kod)
    return m[2] if m else None


def _adres(reszta: str, kod: str) -> str | None:
    """Pierwszy argument jako adres. None: nie da się odczytać; pusto: to nie adres w internecie („/zapisz”)."""
    if m := re.match(r"[rf]{0,2}([\"'`])(.*?)\1", reszta, re.S):
        t = _wstaw(m[2], kod)
        if re.match(r"https?://[^/{$]", t, re.I):
            return t
        return "" if not re.match(r"[{$]|https?://", t, re.I) else None
    if m := re.match(r"(\w+)", reszta):
        t = _zmienna(m[1], kod)
        if t is not None:
            t = _wstaw(t, kod)
            return t if re.match(r"https?://[^/{$]", t, re.I) else None
    return None


__all__ = ["NIEZNANY", "host_z", "rodzina", "swoj", "z_kodu", "z_polecenia", "znana"]
