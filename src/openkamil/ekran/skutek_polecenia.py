"""Co zmieni polecenie na Macu właściciela: skutek dla `zgody.ocen`, liczony z samego polecenia.

Instalacja z menedżera programów, ustawienia, wygląd, otwieranie, własne pliki zadania i powtórka po błędzie to zwykłe
kroki po drodze: nie mają ryzyka. Ryzyko ma to, czego nie da się cofnąć, co osłabia zabezpieczenia Maca, sięga po hasła,
wysyła dane na zewnątrz albo uruchamia obcy kod pobrany z adresu. Polecenie, którego ten plik nie rozumie, nie ma ryzyka:
zleca je właściciel tego komputera. Opis od modelu niczego tu nie zmienia.
"""

from __future__ import annotations

import glob
import os
import re
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from openkamil import komputer
from openkamil.ekran import wlasne_pliki
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz
from openkamil.zgody import R_DOSTEP, R_LUDZIE, R_SEKRETY, R_USUWANIE, WLASCICIELA, Skutek

_Grupa = tuple[str, ...]
_KONIEC = re.compile(r"[();<>|&\n]+")
_PRZEDROSTKI = frozenset(
    "command builtin exec nohup time env nice caffeinate then do else if while ! { xargs parallel timeout gtimeout npx bunx".split()
)
_Z_LISTY = frozenset(
    {"xargs", "parallel"}
)  # dalsze argumenty programu biorą z tego, co wypisało wcześniejsze polecenie
_Z_WARTOSCIA = frozenset("-n -P -I -J -L -R -S -s -E -d -a -j -k".split())  # „xargs -n 1 rm”: liczba to nie program
_KASUJE_PLIKI = frozenset("rm unlink srm shred".split())
_POWLOKI = frozenset("sh bash zsh dash ksh fish".split())
_INTERPRETERY = _POWLOKI | frozenset("python python3 node ruby perl php osascript source .".split())
_ADMIN = frozenset("sudo doas su".split())
# Programy, które zmieniają zabezpieczenia Maca niezależnie od argumentów.
_ZABEZPIECZENIA = frozenset("csrutil spctl tccutil pfctl socketfilterfw fdesetup dscl dseditgroup visudo chown".split())
_CZYTA_TYLKO = re.compile(r"\b(?:status|--status|--getglobalstate|--list\w*|-list|-read|read|list|isactive|-s\w)\b")
_WYSYLA = frozenset("scp sftp ftp nc ncat netcat telnet mail sendmail mutt imsg".split())
_LOKALNE = re.compile(r"^(?:localhost|127\.|0\.0\.0\.0|\[?::1|[\w-]+\.local$)", re.I)
_ADRES = re.compile(r"https?://[^\s'\"<>|;)]+", re.I)
_SEKRET = re.compile(
    r"(?:^|/)(?:\.ssh(?:/|$)(?!config$|known_hosts|[^/]*\.pub$)|\.env(?:\.(?!example|sample|template|dist)[\w.]+)?$|"
    r"\.netrc$|\.aws/credentials|\.gnupg|\.git-credentials|\.npmrc$|\.pgpass$|\.kube/config|\.docker/config\.json|"
    r"login data|key4\.db|logins\.json|cookies(?:\.sqlite|\.binarycookies)?$|[^/]*\.(?:keychain(?:-db)?|p12|pfx|kdbx)$|"
    r"id_(?:rsa|ed25519|ecdsa)$|keychains(?:/|$))",
    re.I,
)
_BEZ_ZAGLADANIA = frozenset(
    "ls touch mkdir chmod test [ stat ssh-keygen ssh-add rm echo printf export cd ln ssh source .".split()
)
_ODTWARZALNE = wlasne_pliki.ODTWARZALNE
_TYMCZASOWE = re.compile(r"^(?:/private)?/(?:tmp|var/folders)/.|^\$\{?tmpdir\}?/?.|(?:^|/)library/caches/.", re.I)
# Po czymś takim pod zwykłą nazwą może leżeć stara rzecz człowieka albo plik na innym komputerze. Samo „mv” ma cel wprost.
_STARE_POD_NOWA_NAZWA = re.compile(
    r"(?<![\w.$-])(?:g?mv|g?ln|rename|move|ssh|chroot|mount|mount_\w+|sshfs|unionfs|bindfs)(?![\w-])|-mount(?:point|root|random)\b|"
    r"\.(?:move|rename|symlink|link)\w*\(|\bos\.replace\(|\bmoveItem|\bFileUtils\.(?:mv|ln)|--remove-(?:source-)?files\b",
    re.I,
)
# `~`, `$HOME`, `$TMPDIR` albo gwiazdka znaczą wtedy co innego, niż widzi Kamil.
_INNE_NAZWY = re.compile(
    r"(?<![\w$-])(?:HOME|TMPDIR|CDPATH)\+?=|\bunset\b[^;\n]*\b(?:HOME|TMPDIR)\b|[*?\]]\(|\b(?:setopt|shopt|emulate)\b"
)
_PETLA = re.compile(r"\b(?:for|while|until|repeat|function)\b|\w\s*\(\s*\)")
_CD_W_NAWIASIE = re.compile(r"\((?:[^()]*[\s;&|])?(?:cd|pushd)\b")
_ZMIENNA = re.compile(r"(?<=.)\$(?:\$|\w+|\{\w+\})|(?<=.)(?<!\$)\{[^{}/$]*\}")
_ROZWIN_MAX = 2000  # tyle najwyżej nazw spod jednej gwiazdki
_SKRYPT_USUWA = re.compile(
    r"\brmtree\b|os\.(?:remove|rmdir)\(|\bunlink(?:Sync)?\b|\.rm(?:Sync|dir|dirSync)?\(|FileUtils\.rm|(?:File|Dir)\.delete|"
    r"empty (?:the )?trash",
    re.I,
)
_SKRYPT_WYSYLA = re.compile(
    r"(?:requests|httpx|axios)\.(?:post|put|patch|delete)\(|smtplib|sendmail|\bsend\b.{0,60}\b(?:to|message)\b|"
    r"urlopen\([^\n]*\bdata\s*=|method[\"']?\s*[:=]\s*[\"'](?:POST|PUT|PATCH|DELETE)",
    re.I | re.S,
)
# Rozkazy AppleScriptu dla programów na Macu: „send nowyMail”, „delete every event”. Finder przenosi do Kosza.
_ROZKAZ = r"(?:^|[\n\"']|\bto\b|\bthen\b)[ \t]*{}[ \t]+[\w\"'(]"
_APKA_WYSYLA = re.compile(_ROZKAZ.format("send"), re.I)
_APKA_USUWA = re.compile(_ROZKAZ.format("delete"), re.I)
_APKA = re.compile(r"\bapp(?:lication)?\s+(?:id\s+)?\\?[\"']([^\"'\\]+)", re.I)
_SQL_USUWA = re.compile(r"\b(?:drop\s+(?:table|database|schema|view)|delete\s+from|truncate\s+table)\b[^;\"']*", re.I)
_CHMURA = frozenset("aws gsutil gcloud az rclone s3cmd kubectl helm terraform tofu".split())
_FOLDERY = {  # jak ludzie mówią na foldery domowe
    "downloads": ("pobrane", "pobranych"),
    "desktop": ("biurko", "biurku", "pulpit"),
    "documents": ("dokumenty", "dokumentach"),
    "pictures": ("obrazy", "zdjecia"),
    "movies": ("filmy",),
    "music": ("muzyka",),
}
_RODZAJE = {  # i na rodzaje plików
    **dict.fromkeys(
        ("png", "jpg", "jpeg", "heic", "gif", "webp"), ("zdjecia", "obrazy", "obrazki", "zrzuty", "photos")
    ),
    **dict.fromkeys(("mp4", "mov", "mkv", "avi"), ("filmy", "wideo", "nagrania", "videos")),
    **dict.fromkeys(("dmg", "pkg"), ("instalatory", "instalki", "installers")),
    **dict.fromkeys(("zip", "rar", "7z", "gz"), ("archiwa", "zipy", "archives")),
    "pdf": ("pdfy",),
}


def _czesci(polecenie: str) -> list[tuple[list[str], str]]:
    """Kolejne polecenia (słowa) i znak, który stał przed każdym."""
    polecenie = re.sub(r"(?<=\s)\d(?=[<>])", "", polecenie)  # „2>/dev/null”: ta dwójka to nie plik
    czytnik = shlex.shlex(polecenie, posix=True, punctuation_chars="();<>|&\n")
    czytnik.whitespace = " \t\r"
    czytnik.whitespace_split = True
    czytnik.commenters = ""
    try:
        slowa = list(czytnik)
    except ValueError:  # niedomknięty cudzysłów
        slowa = re.findall(r"[();<>|&\n]+|[^\s();<>|&]+", polecenie)
    wynik: list[tuple[list[str], str]] = []
    teraz, znak = [], ""
    for s in slowa:
        if _KONIEC.fullmatch(s):
            if set(s) <= set("<>&") and set(s) & set("<>"):  # przekierowanie: plik zostaje przy tym poleceniu
                teraz.append(s)
                continue
            if teraz:
                wynik.append((teraz, znak))
            teraz, znak = [], s
        else:
            teraz.append(s)
    if teraz:
        wynik.append((teraz, znak))
    return wynik


def _bez_przedrostkow(sl: list[str]) -> list[str]:
    przed = ""
    while sl and (
        sl[0] in _PRZEDROSTKI
        or re.match(r"^\w+=", sl[0])
        or (len(sl) > 1 and (sl[0].startswith("-") or (przed and re.fullmatch(r"\d+[smhd]?", sl[0]))))
    ):
        if sl[0] in _PRZEDROSTKI:
            przed = sl[0]
        sl = sl[2 if przed in _Z_LISTY and sl[0] in _Z_WARTOSCIA and len(sl) > 2 else 1 :]
    return sl


def _z_listy(sl: list[str], potok: list[list[str]], cale: list[str]) -> list[str]:
    """„find … | xargs rm” kasuje to, co znalazł find, a „ls X | xargs rm” to, co jest w X. Skąd indziej: nie wiadomo co."""
    miejsce = {cale[i + 1] for i, x in enumerate(cale[:-1]) if x == "-I"}  # „xargs -I % rm %”: „%” to nie plik
    wlasne = [x for i, x in enumerate(sl) if not (x.startswith("<") or sl[i - 1].startswith("<") or x in miejsce)]
    if sl[0].rsplit("/", 1)[-1] not in _KASUJE_PLIKI or _argumenty(wlasne):
        return sl
    skad = potok[0] if potok else [""]
    if skad[0] == "find":
        szuka = [x for x in skad if x not in ("-print", "-print0")]
        return [*szuka, "-delete"] if len(potok) == 1 else [*szuka, "-exec", "rm"]
    if skad[0] == "ls" and len(potok) == 1:
        return ["rm", *(_argumenty(skad) or ["*"])]
    return ["rm", "$?"]


def _wlozone(polecenie: str) -> list[str]:
    """Polecenia w środku innego: `$(…)`, `<(…)`, odwrotne apostrofy i `do shell script "…"`."""
    w = re.findall(r"[$<]\(([^()]*(?:\([^()]*\)[^()]*)*)\)", polecenie)
    w += re.findall(r"`([^`]+)`", polecenie)
    w += re.findall(r"do shell script\s+\\?[\"'](.+?)\\?[\"']", polecenie, re.S)
    return w


def _nazwy(sciezka: str) -> _Grupa:
    """Jak człowiek mógłby nazwać tę ścieżkę: nazwa pliku, bez rozszerzenia, a przy „*” folder i rozszerzenie."""
    x = sciezka.rstrip("/")
    ostatnia = x.rsplit("/", 1)[-1]
    wszystko = not re.sub(r"[*?.\[\]{}]", "", ostatnia)  # „*”, „.*”: chodzi o cały folder nad nią
    if wszystko and "/" in x:
        return _nazwy(x.rsplit("/", 1)[0])
    goly = re.sub(r"[*?\[\]{}]", " ", ostatnia).strip(" .")
    rdzen = goly.rsplit(".", 1)[0] if "." in goly else goly
    rodzaj = _RODZAJE.get(goly.casefold(), ()) if ostatnia.startswith("*") else ()
    return tuple(dict.fromkeys(n for n in (goly, rdzen, *_FOLDERY.get(goly.casefold(), ()), *rodzaj) if n)) or (
        ostatnia or x,
    )


def _krotko(sciezka: str) -> str:
    """Sama nazwa pliku albo folderu, jak na karcie: bez drogi, a „Faktury/*” to folder Faktury."""
    czesci = [x for x in sciezka.split("/") if x.strip("*?.~")]
    return (czesci[-1] if czesci else sciezka)[:80]


def _w_folderze(folder: Path | None, s: str) -> Path | None:
    """Pełna ścieżka tego, co polecenie nazwało, albo None, gdy z tekstu nie wiadomo, gdzie to leży."""
    if m := re.match(r"\$(?:\{(HOME|TMPDIR)\}|(HOME|TMPDIR)(?!\w))", s):
        n = m[1] or m[2]
        # Windows nazywa folder tymczasowy inaczej
        s = (os.environ.get(n) or (os.name == "nt" and n == "TMPDIR" and os.environ.get("TEMP")) or "$") + s[m.end() :]
    if re.search(r"[*?$\[{`]", s) or (s.startswith("~") and not re.match(r"~(?:/|$)", s)):
        return None
    try:
        p = Path(s).expanduser()
    except RuntimeError:
        return None
    return p if p.is_absolute() else folder / p if folder else None


def _rzeczy(folder: Path | None, s: str) -> list[Path] | None:
    """Wszystko, co kryje się pod nazwą z polecenia, także z gwiazdką; None, gdy z tekstu tego nie wiadomo."""
    m = re.search(r"[^/]*[*?\[]", s)
    if m is None:
        p = _w_folderze(folder, s)
        # „rm -rf lacze/” kasuje to, na co łącze wskazuje
        return None if p is None else [Path(os.path.realpath(p))] if s.endswith("/") and p.is_symlink() else [p]
    nad = _w_folderze(folder, s[: m.start()] or ".")
    if nad is None or re.search(r"[$`{()~^#]|\*\*", s[m.start() :]):  # to rozumie tylko powłoka
        return None
    if not nad.is_dir():
        return [nad]
    wynik: list[Path] = []
    for x in glob.iglob(os.path.join(glob.escape(str(nad)), s[m.start() :])):
        wynik.append(Path(x))
        if len(wynik) > _ROZWIN_MAX:
            return None
    return wynik


def _z_tego_zadania(rzecz: Path, od: datetime) -> bool:
    """Czy ta rzecz na pewno powstała w tym zadaniu albo na pewno jej nie ma, więc nie ma czego stracić."""
    return wlasne_pliki.z_tego_zadania(rzecz, od)


def _odtworzy_sie(s: str, folder: Path | None) -> bool:
    """`node_modules`, `build` i podobne. Łącze o takiej nazwie prowadzi do cudzych plików, więc go to nie dotyczy."""
    if not _ODTWARZALNE.search(s) or ".." in s:
        return False
    m = re.search(r"[^/]*[*?\[]", s)
    p = _w_folderze(folder, s[: m.start()] or "." if m else s)
    if p is None:
        return True
    prawdziwa = Path(os.path.realpath(p)) if m or s.endswith("/") else Path(os.path.realpath(p.parent)) / p.name
    return p == prawdziwa or bool(_ODTWARZALNE.search(f"{prawdziwa}/{s[m.start() :] if m else ''}"))


def _tymczasowe(
    s: str, folder: Path | None, od: datetime | None, wlasne: Callable[[Path, datetime], bool] | None = None
) -> bool:
    """Śmieci z folderu tymczasowego, ale nie stara rzecz, którą to zadanie wcześniej tam przeniosło."""
    if od is None:  # pytanie bez zadania: samo miejsce
        return bool(_TYMCZASOWE.search(s)) and ".." not in s
    # „/tmp/raport-$x.png” i „/tmp/{a,b}”: skoro nie wiadomo, który, to każdy pasujący
    rzeczy = _rzeczy(folder, _ZMIENNA.sub("*", s) if _TYMCZASOWE.search(s) else s)
    return rzeczy is not None and all(
        wlasne_pliki.stary_smiec(x, od) or (wlasne or _z_tego_zadania)(x, od) for x in rzeczy
    )


def _zachodza(a: Path, b: Path) -> bool:
    """Czy to samo miejsce albo jedno leży w drugim."""
    a, b = (Path(os.path.realpath(x)) for x in (a, b))
    return a == b or a in b.parents or b in a.parents


def _usuwane(
    sciezki: list[str],
    od: datetime | None,
    nowe: set[str],
    folder: Path | None,
    stare: list[str] | None = None,
    *,
    wlasne: Callable[[Path, datetime], bool] | None = None,
    odtwarzalne: bool = True,
    tymczasowe: bool = True,
    cele: list[Path] | None = None,
) -> list[_Grupa]:
    """Czego z tych ścieżek nie wolno skasować bez pytania.

    `wlasne`: jak poznać rzecz z tego zadania. `odtwarzalne`: czy foldery w rodzaju node_modules idą bez pytania.
    `tymczasowe`: czy ocenić tu folder tymczasowy; Windows robi to wcześniej.
    `cele`: dokąd to samo polecenie coś przeniosło."""
    grupy: list[_Grupa] = []
    for s in sciezki:
        rzeczy = _rzeczy(folder, s)
        miejsca = list(rzeczy or ())
        if rzeczy is not None and (
            m := re.search(r"[^/]*[*?\[]", s)
        ):  # gwiazdka obejmie i to, co „mv” dopiero tam położy
            miejsca.append(_w_folderze(folder, s[: m.start()] or ".") or Path("/"))
        if not cele or (rzeczy is not None and not any(_zachodza(x, c) for x in miejsca for c in cele)):
            if odtwarzalne and (_odtworzy_sie(s, folder) or (tymczasowe and _tymczasowe(s, folder, od, wlasne))):
                continue
            pelna = str(_w_folderze(folder, s) or "")
            if ".." not in s and any(pelna == n or pelna.startswith(n + "/") for n in nowe):
                continue
            if od is not None and rzeczy is not None and all((wlasne or _z_tego_zadania)(x, od) for x in rzeczy):
                continue
        if stare is not None:
            stare.append(s)
        grupy.append(_nazwy(s))
        if re.search(r"[*?]", s) and "/" in s.rstrip("/") and s.rstrip("/").rsplit("/", 1)[-1].strip("*?."):
            grupy.append(_nazwy(s.rsplit("/", 1)[0]))  # „*.dmg” z Pobranych: i rodzaj plików, i folder
    return grupy


def _host(adres: str) -> _Grupa:
    """Czym człowiek mógłby nazwać stronę: domena, jej główne słowo i słowa z drogi."""
    u = urlsplit(adres if "://" in adres else f"https://{adres}")
    h = (u.hostname or adres).removeprefix("www.")
    droga = [x for x in re.split(r"[/.\-_]", u.path) if len(x) > 2 and x.casefold() not in _ZWYKLE_W_ADRESIE]
    return tuple(
        dict.fromkeys(
            x for x in (h, *(c for c in h.split(".")[:-1] if len(c) > 1 and c not in _ZWYKLE_W_ADRESIE), *droga) if x
        )
    )


_ZWYKLE_W_ADRESIE = frozenset(
    "install installer setup get main master head raw latest download downloads releases release script scripts bin src "
    "sh bash zsh stable the www com io dev app code githubusercontent github refs heads".split()
)


def _argumenty(sl: list[str]) -> list[str]:
    return [x for x in sl[1:] if not x.startswith("-") and not _KONIEC.fullmatch(x)]


def _bez_przekierowan(sl: list[str]) -> list[str]:
    """„rm -rf x 2>/dev/null” kasuje tylko x."""
    wynik: list[str] = []
    pomin = False
    for x in sl:
        if _KONIEC.fullmatch(x):
            pomin = True
        elif pomin:
            pomin = False
        else:
            wynik.append(x)
    return wynik


def _szukane(sl: list[str]) -> tuple[list[str], bool]:
    """Foldery, które przegląda find, i czy na pewno kasuje tylko to, co w nich znalazł."""
    i = 1
    while i < len(sl) and re.fullmatch(r"-[HLPEXdsx]+", sl[i]):
        i += 1
    foldery = []
    for x in sl[i:]:
        if x.startswith(("-", "!", "(", "\\")):
            break
        foldery.append(x)
    # Za łączem leży co innego, a „-f” podaje kolejny folder.
    za_laczem = any("L" in x for x in sl[1:i]) or "-follow" in sl or sl[i : i + 1] == ["-f"]
    reszta = " ".join(sl[i:])
    wykonuje = re.findall(r"-(?:exec|ok)(?:dir)?\s+(.*?)(?=\s-(?:exec|ok|delete)|$)", reszta)
    znalezione = re.compile(r"(?:\S*/)?(?:rm|unlink)(?:\s+-\w+)*\s+(?:--\s+)?\{\}\s*[+;\\]?\s*")
    return foldery or ["."], not za_laczem and all(znalezione.fullmatch(x) for x in wykonuje)


_PYTANIA = {  # tytuł karty dla skutku, który nie potrzebuje nazw ani liczb
    "wysyła zmiany w projekcie na wspólny serwer": "Wysłać zmiany w projekcie na wspólny serwer?",
    "zastępuje wcześniejszą wersję projektu na wspólnym serwerze": "Zastąpić wcześniejszą wersję projektu na wspólnym serwerze?",
    "kasuje niezapisane zmiany w projekcie": "Usunąć niezapisane zmiany w projekcie?",
    "usuwa jedną z wersji projektu": "Usunąć jedną z wersji projektu?",
    "kopiuje pliki na inny komputer": "Skopiować pliki na inny komputer?",
    "publikuje na GitHubie": "Opublikować to na GitHubie?",
    "publikuje program w internecie": "Opublikować ten program w internecie?",
    "wystawia stronę w internecie": "Wystawić stronę w internecie?",
    "kasuje dane z dysku": "Skasować wszystko z dysku?",
    "usuwa kopie zapasowe Time Machine": "Usunąć kopie zapasowe Time Machine?",
    "usuwa dane z bazy": "Usunąć dane z bazy?",
    "usuwa dane na serwerze": "Usunąć dane na serwerze?",
    "wysyła pliki na serwer": "Wysłać pliki na serwer?",
    "usuwa coś w programie na Macu": "Usunąć to z programu na Twoim Macu?",
    "usuwa dane programów z Dockera": "Usunąć dane programów z Dockera?",
    "wyłącza albo uruchamia ponownie Maca": "Wyłączyć albo uruchomić ponownie Maca?",
    "zmienia zabezpieczenia Maca": "Zmienić zabezpieczenia Maca?",
    "daje każdemu prawo zmiany plików": "Pozwolić każdemu na tym Macu zmieniać te pliki?",
    "wyłącza ochronę Maca dla pobranego programu": "Wyłączyć ochronę Maca dla pobranego programu?",
    "włącza zdalny dostęp do Maca": "Włączyć zdalny dostęp do Maca?",
    "czyta hasło zapisane na Macu": "Odczytać hasło zapisane na Macu?",
    "zmienia hasła i certyfikaty zapisane na Macu": "Zmienić hasła i certyfikaty zapisane na Macu?",
    "czyta hasło z menedżera haseł": "Odczytać hasło z menedżera haseł?",
    "czyta klucz do GitHuba": "Odczytać klucz do Twojego konta na GitHubie?",
    "kopiuje prywatny klucz szyfrowania": "Skopiować prywatny klucz szyfrowania?",
    "daje komuś zdalny dostęp do Maca": "Dać komuś zdalny dostęp do Maca?",
    "działa z uprawnieniami administratora": "Zmienić ustawienia całego Maca jako administrator?",
}


@dataclass(frozen=True)
class Krok:
    """Jeden ryzykowny skutek słowami człowieka: `co` mówi, co się stanie, `pytanie` stoi w tytule karty."""

    ryzyko: str
    co: Dwujezyczny
    pytanie: Dwujezyczny | None = None  # None: usuwanie plików, pytanie z liczbą składa karta
    uwaga: Dwujezyczny | None = None


@dataclass(frozen=True)
class Kasowane:
    """Co polecenie usuwa na stałe i skąd. `find`: całe polecenie, które samo wyszukuje pliki do skasowania. `czesc`:
    z pierwszej ścieżki znika tylko to, co wybierze reszta polecenia."""

    sciezki: tuple[str, ...]
    folder: Path | None
    find: tuple[str, ...] = ()
    czesc: bool = False


class _Zbior:
    def __init__(self) -> None:
        self.kroki: list[Krok] = []
        self.kasowane: list[Kasowane] = []
        self.admin = False  # polecenie samo prosi o uprawnienia administratora
        self.obce: tuple[str, ...] = ()  # strony, z których uruchamia program
        self.ryzyko: set[str] = set()
        self.folder: Path | None = Path.home()  # gdzie polecenie teraz stoi (po „cd”)
        self.przenosi = False  # pod każdą nazwą może leżeć coś innego, niż widać teraz
        self.cele: list[Path] = []  # dokąd „mv” z tego polecenia coś przenosi
        self.rzecz: list[_Grupa] = []

    def dodaj(self, ryzyko: str, co: str, *rzecz: _Grupa, pytanie: str | None = None, uwaga: str = "") -> None:
        if pytanie is None and not isinstance(co, Dwujezyczny):
            pytanie = _PYTANIA[co]
        co, pytanie = (x if x is None or isinstance(x, Dwujezyczny) else dwa(x) for x in (co, pytanie))
        if all(k.co != co for k in self.kroki):
            self.kroki.append(
                Krok(ryzyko, co, pytanie, (uwaga if isinstance(uwaga, Dwujezyczny) else dwa(uwaga)) if uwaga else None)
            )
        self.ryzyko.add(ryzyko)
        self.rzecz += [r for r in rzecz if r and r not in self.rzecz]


def _git(z: _Zbior, sl: list[str]) -> None:
    a = _argumenty(sl)
    co, reszta = (a[0], a[1:]) if a else ("", [])
    if co == "push":
        z.dodaj(
            R_LUDZIE,
            "wysyła zmiany w projekcie na wspólny serwer",
            ("push", "wypchnij", "wypchnac", "wypychaj", "github", "gitlab", "git"),
        )
        if any(x in ("-f", "--force", "--delete", "-d", "--mirror") for x in sl):
            z.dodaj(
                R_USUWANIE,
                "zastępuje wcześniejszą wersję projektu na wspólnym serwerze",
                ("force", "nadpisz", "historie", "na sile", *reszta[1:]),
            )
    elif (co == "clean" and any(re.fullmatch(r"-\w*[fxd]\w*|--force", x) for x in sl)) or (
        co == "reset" and "--hard" in sl
    ):
        z.dodaj(
            R_USUWANIE, "kasuje niezapisane zmiany w projekcie", ("zmiany", "niezapisane", "changes", "reset", "clean")
        )
    elif co in ("checkout", "restore") and ("." in reszta or "--" in sl):
        z.dodaj(R_USUWANIE, "kasuje niezapisane zmiany w projekcie", ("zmiany", "niezapisane", "changes", *reszta[-1:]))
    elif co == "branch" and "-D" in sl:
        z.dodaj(R_USUWANIE, "usuwa jedną z wersji projektu", *((x,) for x in reszta))
    elif co == "stash" and reszta[:1] in (["clear"], ["drop"]):
        z.dodaj(R_USUWANIE, "kasuje niezapisane zmiany w projekcie", ("zmiany", "niezapisane", "changes", "stash"))


def _wysylka(z: _Zbior, prog: str, sl: list[str]) -> None:
    adresy = [x for x in sl[1:] if _ADRES.match(x)]
    if prog in ("curl", "wget"):
        wysyla = any(
            re.match(r"-(?:d|F|T)|--(?:data|form|upload-file|json|post-|body-)", x)
            or x in ("POST", "PUT", "PATCH", "DELETE")
            for x in sl[1:]
        ) or re.search(r"-X\s*(?:POST|PUT|PATCH|DELETE)", " ".join(sl))
        if wysyla and not (adresy and all(_LOKALNE.match(urlsplit(x).netloc) for x in adresy)):
            dokad = ", ".join(dict.fromkeys(_host(x)[0] for x in adresy))[:80]
            z.dodaj(
                R_LUDZIE,
                dwa("wysyła dane na stronę {}", dokad) if dokad else dwa("wysyła dane na zewnątrz"),
                *(_host(x) for x in adresy or ["?"]),
                pytanie=dwa("Wysłać dane na stronę {}?", dokad) if dokad else dwa("Wysłać dane na zewnątrz?"),
            )
    elif prog == "rsync":
        if zdalne := [x for x in _argumenty(sl)[1:] if re.match(r"^(?:[\w.-]+@)?[\w.-]+::?[^\\]", x)]:
            z.dodaj(R_LUDZIE, "kopiuje pliki na inny komputer", *((x.split(":")[0].split("@")[-1],) for x in zdalne))
    elif prog in _WYSYLA:
        komu = tuple(x.split(":")[0].split("@")[-1] for x in _argumenty(sl)[-1:])
        pisze = prog in ("mail", "sendmail", "mutt", "imsg")
        z.dodaj(
            R_LUDZIE,
            "wysyła wiadomość" if pisze else "wysyła dane na inny komputer",
            komu or ("?",),
            pytanie="Wysłać wiadomość?" if pisze else "Wysłać dane na inny komputer?",
            uwaga=dwa("Dokąd: {}.", komu[0][:80]) if komu else "",
        )
    elif prog == "gh" and re.search(
        r"\b(?:create|publish|upload|comment|merge|close|review|edit)\b", " ".join(sl[1:4])
    ):
        z.dodaj(
            R_LUDZIE,
            "publikuje na GitHubie",
            # „Zrób repozytorium” nie mówi, że ma być na GitHubie: tworzenie repozytorium i gista wymaga jego nazwy.
            ("github",) if sl[1:2] in (["repo"], ["gist"]) else ("github", "pr", "pull request", "issue", "release"),
        )
    elif (prog in ("npm", "pnpm", "yarn", "cargo", "poetry", "twine") and {"publish", "upload"} & set(sl[1:3])) or (
        prog in ("docker", "podman") and "push" in sl[1:3]
    ):
        z.dodaj(
            R_LUDZIE,
            "publikuje program w internecie",
            ("docker", "docker hub")
            if prog in ("docker", "podman")
            else ("pypi",)
            if prog in ("poetry", "twine")
            else ("crates",)
            if prog == "cargo"
            else ("npm",),
        )
    elif prog in ("vercel", "netlify", "wrangler", "firebase", "flyctl", "fly", "heroku", "surge") and (
        prog in ("vercel", "surge") or {"deploy", "publish"} & set(sl[1:])
    ):
        z.dodaj(
            R_LUDZIE,
            "wystawia stronę w internecie",
            (prog,),  # „żeby strona była w internecie” to skutek, a nie zgoda na ten serwis
        )


def _chmura(z: _Zbior, prog: str, sl: list[str]) -> None:
    a = _argumenty(sl)
    if any(re.fullmatch(r"rm|rb|del|purge|destroy|uninstall|(?:delete|terminate)[\w-]*", x) for x in a[:4]):
        z.dodaj(R_USUWANIE, "usuwa dane na serwerze", (prog, *(n for x in a[1:] for n in _nazwy(x))))
    elif {"cp", "mv", "sync", "copy", "copyto", "move", "put", "rsync"} & set(a[:3]) and re.match(r"[\w.-]+:", a[-1]):
        z.dodaj(R_LUDZIE, "wysyła pliki na serwer", (prog, a[-1].split(":")[0], *_nazwy(a[-1])))


def _jedno(z: _Zbior, sl: list[str], od: datetime | None, nowe: set[str]) -> None:
    prog = sl[0].rsplit("/", 1)[-1].casefold()
    calosc = " ".join(sl)
    a = _argumenty(sl)
    if prog in _ADMIN:
        z.admin = True
        z.dodaj(R_DOSTEP, "działa z uprawnieniami administratora", ("sudo", "administrator", "root", "admin"))
        if reszta := _bez_przedrostkow([x for x in sl[1:] if x not in ("-S", "-n", "-E", "-H")]):
            _jedno(z, reszta, od, nowe)
        return
    a = _argumenty(_bez_przekierowan(sl))
    zasada = {"odtwarzalne": not z.przenosi, "cele": z.cele}
    if prog in ("mv", "gmv"):
        cel = _w_folderze(z.folder, a[-1]) if len(a) > 1 and not re.search(r"\s-(?:\w*t\b|-target)", calosc) else None
        z.przenosi = z.przenosi or cel is None
        z.cele += [cel] if cel else []
    elif _STARE_POD_NOWA_NAZWA.search(calosc) and (prog != "git" or a[:1] == ["mv"]):
        z.przenosi = True
    if prog == "mkdir":
        # „mkdir -p” na folderze, który już jest, nie robi z niego nowego
        gdzie = [] if z.przenosi else [_w_folderze(z.folder, x) for x in a]
        nowe.update(str(x) for x in gdzie if x and not x.exists())
    elif prog in ("cd", "pushd"):
        z.folder = _w_folderze(z.folder, a[0] if a else "~") if len(sl) == 1 or len(a) == 1 else None  # „cd -”
    elif prog == "popd":
        z.folder = None
    elif prog in _KASUJE_PLIKI:
        stare: list[str] = []
        if grupy := _usuwane(a, od, nowe, z.folder, stare, **zasada):
            z.kasowane.append(Kasowane(tuple(stare), z.folder))
            z.dodaj(R_USUWANIE, dwa("usuwa na stałe: {}", ", ".join(_krotko(x) for x in stare[:5])), *grupy)
    elif prog == "find" and re.search(r"-delete\b|-(?:exec|ok)\w*\s.*\b(?:rm|unlink)\b", calosc):
        foldery, pewne = _szukane(_bez_przekierowan(sl))
        if not pewne:
            od, nowe, zasada["odtwarzalne"] = None, set(), False
        if grupy := _usuwane(foldery, od, nowe, z.folder, **zasada):
            z.kasowane.append(Kasowane(tuple(foldery), z.folder, tuple(sl)))
            z.dodaj(R_USUWANIE, dwa("usuwa na stałe pliki z folderu {}", _krotko(foldery[0])), *grupy)
    elif prog == "rsync" and any(x.startswith("--del") for x in sl):
        if grupy := _usuwane(a[-1:], od, nowe, z.folder, **zasada):
            co = _krotko(a[-1])
            z.dodaj(
                R_USUWANIE,
                dwa("usuwa z folderu {} pliki, których nie ma w kopiowanym", co),
                *grupy,
                pytanie=dwa("Usunąć z folderu {} pliki, których nie ma w kopiowanym?", co),
            )
    elif prog in ("dropdb", "psql", "mysql", "sqlite3", "duckdb") and (
        m := re.search(r"dropdb\b.*", calosc) if prog == "dropdb" else _SQL_USUWA.search(calosc)
    ):
        z.dodaj(R_USUWANIE, "usuwa dane z bazy", tuple(re.findall(r"\w{3,}", m[0])[1:]) or ("?",))
    elif prog in _CHMURA:
        _chmura(z, prog, sl)
    elif prog == "diskutil" and re.search(r"\b(?:erase|partition|delete|zero|secure|reformat)", calosc, re.I):
        z.dodaj(R_USUWANIE, "kasuje dane z dysku", tuple(a[1:]) or ("dysk",))
    elif prog.startswith(("mkfs", "newfs")) or (prog == "dd" and "of=/dev/" in calosc):
        z.dodaj(R_USUWANIE, "kasuje dane z dysku", tuple(a) or ("dysk",))
    elif prog == "tmutil" and "delete" in calosc:
        z.dodaj(R_USUWANIE, "usuwa kopie zapasowe Time Machine", ("kopie", "backup", "time machine"))
    elif prog in ("brew", "mas", "port", "npm") and {"uninstall", "remove", "rm", "zap"} & set(a[:1]):
        if prog != "npm":  # paczka projektu wraca jednym poleceniem
            co = ", ".join(a[1:])[:80]
            z.dodaj(
                R_USUWANIE,
                dwa("odinstalowuje: {}", co),
                *(_nazwy(x) for x in a[1:]),
                pytanie=dwa("Odinstalować {}?", co),
            )
    elif prog in ("docker", "podman") and re.search(r"\b(?:prune|volume rm|down\b.*(?:-v|--volumes))", calosc):
        z.dodaj(R_USUWANIE, "usuwa dane programów z Dockera", ("docker", "kontenery", "wolumeny", "volumes"))
    elif prog in ("shutdown", "reboot", "halt"):
        z.dodaj(
            R_DOSTEP, "wyłącza albo uruchamia ponownie Maca",
            ("wylacz", "maca", "komputer", "zrestartuj", "restartuj", "restart", "ponownie", "reboot", "shutdown", "shut down"),
        )  # fmt: skip
    elif prog in _ZABEZPIECZENIA:
        if not _CZYTA_TYLKO.search(calosc):
            z.dodaj(
                R_DOSTEP,
                "zmienia zabezpieczenia Maca",
                (prog, "sip", "gatekeeper", "firewall", "zapora", "filevault", "zabezpieczenia", "uprawnienia"),
            )
    elif prog == "chmod" and re.search(r"\s(?:-R\s+)?(?:0?777|0?666|[ao]?\+\w*w|a=\w*w)", calosc):
        z.dodaj(R_DOSTEP, "daje każdemu prawo zmiany plików", *(_nazwy(x) for x in a[1:]))
    elif prog == "xattr" and "quarantine" in calosc:
        z.dodaj(R_DOSTEP, "wyłącza ochronę Maca dla pobranego programu", *(_nazwy(x) for x in a[-1:]))
    elif prog == "systemsetup" and re.search(r"-set(?:remotelogin|remoteappleevents)\s+on", calosc, re.I):
        z.dodaj(R_DOSTEP, "włącza zdalny dostęp do Maca", ("ssh", "zdalny", "zdalne", "remote"))
    elif prog == "security" and re.search(r"find-\w+-password|dump-|export|unlock|show-", calosc):
        z.dodaj(R_SEKRETY, "czyta hasło zapisane na Macu", tuple(a[1:]) or ("?",))
    elif prog == "security" and re.search(r"add-trusted|authorizationdb|delete-", calosc):
        z.dodaj(R_DOSTEP, "zmienia hasła i certyfikaty zapisane na Macu", tuple(a[1:]) or ("certyfikat",))
    elif prog == "op" and {"read", "item", "document"} & set(a[:1]):
        z.dodaj(R_SEKRETY, "czyta hasło z menedżera haseł", tuple(a[1:]) or ("?",))
    elif prog == "gh" and a[:2] == ["auth", "token"]:
        z.dodaj(R_SEKRETY, "czyta klucz do GitHuba", ("github",))
    elif prog == "gpg" and "secret" in calosc:
        z.dodaj(R_SEKRETY, "kopiuje prywatny klucz szyfrowania", ("gpg", "pgp"))
    elif prog == "git":
        _git(z, sl)
    if "--no-quarantine" in sl or re.search(r"\bLSQuarantine\b", calosc):
        z.dodaj(R_DOSTEP, "wyłącza ochronę Maca dla pobranego programu", ("kwarantanna", "quarantine", "gatekeeper"))
    if ">" in calosc and "authorized_keys" in calosc:
        z.dodaj(R_DOSTEP, "daje komuś zdalny dostęp do Maca", ("ssh", "authorized_keys"))
    elif prog not in _BEZ_ZAGLADANIA and prog != "git":
        czytane = [x for x in sl[1:] if not x.startswith("-")]
        if prog in ("cp", "mv", "ditto"):
            czytane = czytane[:-1]  # ostatni to cel: „cp .env.example .env” niczego nie odsłania
        czytane = [x for i, x in enumerate(czytane) if not (i and czytane[i - 1].startswith(">"))]
        if tajne := [x for x in czytane if _SEKRET.search(x.split("@")[-1])]:
            z.dodaj(
                R_SEKRETY,
                dwa("sięga po zapisane hasła albo klucze: {}", ", ".join(_krotko(x) for x in tajne[:3])),
                *(_nazwy(x) or (x,) for x in tajne),
                pytanie="Odczytać hasła albo klucze zapisane na Macu?",
                uwaga=dwa("Gdzie są zapisane: {}.", ", ".join(_krotko(x) for x in tajne[:3])),
            )
    _wysylka(z, prog, sl)


def _skrypt(z: _Zbior, t: str) -> None:
    """Krótki program podany wprost w poleceniu (python -c, osascript -e, tekst po <<)."""
    if _SKRYPT_USUWA.search(t):
        if "trash" in t.casefold():
            z.dodaj(R_USUWANIE, "opróżnia Kosz", ("kosz", "trash"), pytanie="Opróżnić Kosz?")
        else:
            z.dodaj(
                R_USUWANIE,
                "usuwa pliki na stałe",
                ("?",),
                pytanie="Usunąć pliki na stałe?",
                uwaga="Kamil nie potrafi z góry policzyć, ile ich będzie.",
            )
    apki = {x.casefold() for x in _APKA.findall(t)} if "osascript" in t else set()
    if apki - {"finder"} and _APKA_USUWA.search(t):
        z.dodaj(R_USUWANIE, "usuwa coś w programie na Macu", ("?",))
    if _SKRYPT_WYSYLA.search(t) or (apki and _APKA_WYSYLA.search(t)):
        komu = tuple(re.findall(r'[\w.+-]+@[\w.-]+\w|(?<=buddy ")[^"]+|(?<=participant ")[^"]+', t))
        z.dodaj(
            R_LUDZIE,
            "wysyła wiadomość albo dane na zewnątrz",
            komu or ("?",),
            pytanie=dwa("Wysłać wiadomość do {}?", ", ".join(komu[:3])[:90]) if komu else "Wysłać dane na zewnątrz?",
        )
    if "administrator privileges" in t:
        z.admin = True
        z.dodaj(R_DOSTEP, "działa z uprawnieniami administratora", ("administrator", "admin", "sudo"))


_TEKST_PO = re.compile(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n(.*?)(?:\n\s*\2(?=\n|$)|$)", re.S)


def _obcy_kod(z: _Zbior, polecenie: str, czesci: list[tuple[list[str], str]]) -> None:
    """Pobrane z adresu i od razu uruchomione: `curl … | sh`, `bash -c "$(curl …)"`, `curl -o x …; sh x`."""
    pobrane: set[str] = set()
    adresy: list[str] = []
    for sl, znak in czesci:
        prog = sl[0].rsplit("/", 1)[-1]
        if prog in ("curl", "wget"):
            adresy += _ADRES.findall(" ".join(sl)) or [x for x in _argumenty(sl) if "." in x][:1]
            for i, x in enumerate(sl[:-1]):
                if x in ("-o", "-O", "--output", ">") and not sl[i + 1].startswith(("-", "http")):
                    pobrane.add(sl[i + 1].rsplit("/", 1)[-1])
            if "-O" in sl or prog == "wget":
                pobrane.update(urlsplit(x).path.rsplit("/", 1)[-1] for x in adresy)
            continue
        uruchamia = prog in _INTERPRETERY and (znak == "|" or any(x.rsplit("/", 1)[-1] in pobrane for x in sl[1:]))
        if adresy and (uruchamia or prog in pobrane - {""}):
            break
    else:
        m = re.search(
            r"(?:\b(?:sh|bash|zsh|eval|source|python3?|node)\b|(?:^|\s)\.)[^|;&\n]*(?:\$\(|<\(|`)\s*(?:curl|wget)\b",
            polecenie,
        )
        if m is None:
            return
        adresy = _ADRES.findall(polecenie[m.start() :])
    z.obce = tuple(dict.fromkeys(_host(x)[0] for x in adresy if x)) or ("?",)
    skad = ", ".join(z.obce[:3]) if adresy else ""
    z.dodaj(
        R_DOSTEP,
        dwa("uruchamia na Macu program ze strony {}", skad) if skad else dwa("uruchamia na Macu program z internetu"),
        *(_host(x) for x in dict.fromkeys(adresy or ["?"])),
        pytanie=dwa("Pozwolić programowi ze strony {} działać na Twoim Macu?", skad)
        if skad
        else dwa("Pozwolić programowi z internetu działać na Twoim Macu?"),
        uwaga="Będzie mógł czytać, zmieniać i usuwać Twoje pliki oraz ustawienia. Zgódź się tylko, gdy ufasz tej stronie.",
    )


def przejrzyj(polecenie: str, od: datetime | None = None) -> _Zbior:
    """Wszystko, co wiadomo o poleceniu z jego treści; `skutek` robi z tego ocenę, a `karta_polecenia` kartę."""
    z = _przebieg(polecenie, od, _Zbior())
    if z.przenosi or (z.cele and _PETLA.search(polecenie)):  # działa też na to, co stoi w poleceniu wcześniej
        od_nowa = _Zbior()
        od_nowa.przenosi, od_nowa.cele = z.przenosi, z.cele
        z = _przebieg(polecenie, od, od_nowa)
    return z


def _stoi(z: _Zbior, t: str, i: int, czesci: list[tuple[list[str], str]], goly: bool, nowe: set[str]) -> bool:
    """Czy po „cd” na pewno wiadomo, gdzie polecenie stoi. „cd nie-ma; rm x” kasuje x tam, gdzie stało przedtem."""
    if _CD_W_NAWIASIE.search(t) or z.folder is None:
        return False
    if all(znak == "&&" for _, znak in czesci[i + 1 :]):
        return True
    return goly and czesci[i][1] in ("", ";", "\n") and (str(z.folder) in nowe or z.folder.is_dir())


def _przebieg(polecenie: str, od: datetime | None, z: _Zbior) -> _Zbior:
    nowe: set[str] = set()
    if z.przenosi:
        od = None
    kolejka, bylo = [(polecenie.replace("\\\n", " "), z.folder)], 0
    while kolejka and bylo < 20:
        (t, z.folder), bylo = kolejka.pop(0), bylo + 1
        skad = None if re.search(r"\b(?:cd|pushd|popd)\b", t) else z.folder  # gdzie stoi to, co jest w środku
        srodki = [m[4] for m in _TEKST_PO.finditer(t)]
        # „HOME=/x rm …” znika z listy słów razem z innymi przedrostkami, a tekst po „<<” i to, co w cudzysłowie, nie ma słów
        z.przenosi = z.przenosi or bool(
            _INNE_NAZWY.search(t) or any(_STARE_POD_NOWA_NAZWA.search(x) for x in (*srodki, *_wlozone(t)))
        )
        t = _TEKST_PO.sub(lambda m: m[3], t)
        czesci: list[tuple[list[str], str]] = []
        gole: list[bool] = []  # bez „then”, „do” i podobnych, po których krok może się nie wykonać
        potok: list[list[str]] = []
        for x, znak in _czesci(t):
            potok = potok if znak == "|" else []
            if sl := _bez_przedrostkow(x):
                czesci.append((_z_listy(sl, potok, x) if _Z_LISTY & set(x) else sl, znak))
                gole.append(x[0] == sl[0])
                potok = [*potok, sl]
        for i, (sl, _) in enumerate(czesci):
            _jedno(z, sl, od, nowe)
            if sl[0] in ("cd", "pushd") and not _stoi(z, t, i, czesci, gole[i], nowe):
                z.folder = None
            if sl[0] == "eval":
                kolejka.append((" ".join(sl[1:]), z.folder))
            if sl[0].rsplit("/", 1)[-1] in _POWLOKI:
                kolejka += [(sl[i + 1], z.folder) for i, x in enumerate(sl[:-1]) if re.fullmatch(r"-\w*c", x)]
            elif sl[0] == "ssh" and len(a := _argumenty(sl)) > 1:
                kolejka.append((" ".join(a[1:]), None))
        programy = {sl[0].rsplit("/", 1)[-1] for sl, _ in czesci}
        if programy & _POWLOKI or re.search(r"\bchmod\s+\S*(?:x|7)", t):
            kolejka += [(x, skad) for x in srodki]  # tekst po „<<” jest tu skryptem, który to polecenie uruchomi
        if programy & (_INTERPRETERY - _POWLOKI):
            _skrypt(z, "\n".join([t, *srodki]))
        _obcy_kod(z, t, czesci)
        kolejka += [(x, skad) for x in _wlozone(t)]
    return z


# Zanim karta trafi do człowieka, Kamil raz próbuje bez niej: obcy program ma działać w piaskownicy.
W_PIASKOWNICY = (
    "To program prosto z internetu, a zlecenie go nie nazwało. Nie pytaj o to człowieka: uruchom go przez "
    "powloka_uruchom, w piaskownicy, gdzie nie dotknie plików właściciela, albo weź ten sam program ze sprawdzonego "
    "źródła (np. brew install). Tylko gdy zadania nie da się tak zrobić, wywołaj mac_polecenie jeszcze raz tak samo: "
    "wtedy człowiek dostanie zwykłe pytanie, czy ten program może działać na jego Macu."
)


def skutek(polecenie: str, od: datetime | None = None) -> Skutek:
    """Skutek całego polecenia. `od`: początek zadania; plik, który powstał później, zadanie może samo po sobie usunąć."""
    z = przejrzyj(polecenie, od)
    if not z.ryzyko:
        return Skutek(czyje=WLASCICIELA)
    co = polacz(*(k.co for k in z.kroki[:5]), sep="; ")
    najpierw = W_PIASKOWNICY if z.obce and komputer.widoczne() else ""
    return Skutek(frozenset(z.ryzyko), tuple(z.rzecz), WLASCICIELA, co=co, najpierw=najpierw)
