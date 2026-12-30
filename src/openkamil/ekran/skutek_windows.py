"""Co zmieni polecenie PowerShella na komputerze właściciela: skutek dla `zgody.ocen`, liczony z samego polecenia.

Ta sama zasada co na Macu (skutek_polecenia.py): zwykła praca idzie od razu, a kartę dostaje to, czego nie da się cofnąć,
co osłabia zabezpieczenia, sięga po hasła, wysyła dane na zewnątrz albo uruchamia obcy program z internetu. Jedna rzecz
jest ostrzejsza: polecenie, które składa się dopiero w trakcie (iex, `& $zmienna`), też czeka na człowieka, bo z jego
treści nie widać, co zrobi. Opis od modelu niczego tu nie zmienia.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path

from openkamil import komputer
from openkamil.dokad_powershell import _ZMIENNA, KASUJE, z_powershella
from openkamil.dokad_wychodzi import NIEZNANY
from openkamil.ekran import (
    argumenty_windows,
    bloki_windows,
    opcje_sieci,
    skrypt_windows,
    skutek_kodu,
    wlasne_windows,
    zlozone_windows,
    zmienne,
)
from openkamil.ekran import skutek_polecenia as sp
from openkamil.jezyk_okna import dwa, polacz
from openkamil.zgody import R_DOSTEP, R_LUDZIE, R_SEKRETY, R_USUWANIE, WLASCICIELA, Skutek

# Programy, które na Windowsie wywołuje się tak samo jak na Macu.
_WSPOLNE = frozenset(
    "git gh npm pnpm yarn cargo poetry twine docker podman aws gsutil gcloud az rclone s3cmd kubectl helm terraform tofu "
    "scp sftp ftp nc ncat netcat telnet op gpg psql mysql sqlite3 duckdb dropdb vercel netlify wrangler firebase flyctl "
    "fly heroku surge rsync".split()
)
_NAPIS = re.compile(r"\"[^\"\n]*\"|'[^'\n]*'")
_PRZED = r"(?<![\w.$-])"
_NA_POCZATKU = r"(?:^|[|&(=]|/[ck]\s|\breturn\s)\s*[\"']?"
_USUWA = re.compile(
    rf"{_PRZED}(?P<a>remove-item)(?![\w-])|{_NA_POCZATKU}(?P<b>ri|rm|rmdir|rd|del|erase)(?:\.exe)?(?![\w.:=-])", re.I
)
_CZYSCI = re.compile(rf"{_PRZED}(?:clear-content|clc)(?![\w-])", re.I)
_LISTA = re.compile(rf"{_PRZED}(?:get-childitem|get-item|gci|gi|dir|ls)(?![\w.-])", re.I)
_METODA_USUWA = re.compile(r"(?:::|\.)\s*[\"']?(delete\w*)[\"']?\s*\(([^()]*(?:\([^()]*\)[^()]*)*)\)?", re.I)
_CZLONEK = r"(?:(?:%|foreach-object|foreach)\s+(?:-m\w*\s+)?|\.foreach\(\s*|\.invokemember\(\s*)[\"']?{}\w*\b"
_CZLONEK_USUWA = re.compile(_CZLONEK.format("delete"), re.I)
_CZLONEK_WYSYLA = re.compile(_CZLONEK.format("send"), re.I)
_WYSYLA = re.compile(r"\.\s*[\"']?send(?!keys|wait)\w*[\"']?\s*\(|" + _PRZED + r"send-mailmessage(?![\w-])", re.I)
_ADRES_MAILA = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]*\w")
_PLIKI_Z_NAPISOW = re.compile(r"(?:io\.(?:file|directory)|filesystem)\]?::|\.delete(?:file|folder)", re.I)
# Inne polecenia, które coś kasują: Remove-Mailbox, Remove-Printer, Clear-Disk. Te z listy ruszają tylko sam skrypt.
_USUWA_INNE = re.compile(
    rf"{_PRZED}(?:remove|clear)-(?!item\b|itemproperty\b|content\b|variable\b|module\b|psdrive\b|job\b|event\b|pssession\b|"
    r"cimsession\b|typedata\b|psbreakpoint\b|psreadline\w*|host\b|history\b|recyclebin\b|disk\b|partition\b|"
    r"netfirewall\w*|mppreference\b|localgroupmember\b|dnsclientcache\b)[a-z]+",
    re.I,
)
_DYSK = re.compile(
    rf"{_PRZED}(?:format-volume|clear-disk|initialize-disk|remove-partition|diskpart|format(?:\.com)?\s+[a-z]:|cipher\s+/w)",
    re.I,
)
_KOPIE = re.compile(rf"{_PRZED}(?:vssadmin|wbadmin)(?:\.exe)?\s+(?:delete|resize)|shadowcopy\s+delete", re.I)
_ODINSTALUJ = re.compile(
    rf"{_PRZED}(?:(?:winget|choco|scoop)(?:\.exe)?\s+(?:uninstall|remove|rm)|uninstall-[a-z]+|remove-appx\w*|"
    r"msiexec(?:\.exe)?[^\n;]*\s/(?:x|uninstall))(?P<co>[^\n;|]*)|\.uninstall\(",
    re.I,
)
_LUSTRO = re.compile(rf"{_PRZED}robocopy(?:\.exe)?\b[^\n;|]*\s/(?:mir|purge)\b", re.I)
_REJESTR_USUWA = re.compile(rf"{_PRZED}reg(?:\.exe)?\s+delete\s+(?P<co>\"[^\"]+\"|'[^']+'|\S+)", re.I)
_USTAWIENIE_USUWA = re.compile(rf"{_PRZED}(?:(?:remove|clear)-itemproperty|{_NA_POCZATKU}(?:rp|clp))(?![\w-])", re.I)
_REJESTR = re.compile(r"^(?:[\w.]+/)?(?:registry::|hk(?:cu|lm|cr|u|cc):|hkey_)", re.I)
# Miejsca, których z samego tekstu nie da się znaleźć na dysku: zmienna cmd, certyfikaty i inne „dyski” PowerShella,
# litera dysku bez „/”. Tego, że „nie ma tam pliku”, nie wolno wtedy brać za „nie ma czego stracić”.
_NIEPEWNE = re.compile(r"%[^%/]+%|![^!/]+!|::|^[^/:]{2,}:|^[a-z]:(?!/)", re.I)
# Skrypt sam zmienia, dokąd prowadzi `~`, `$HOME`, `$env:USERPROFILE` albo folder tymczasowy.
_ZMIENIA_DOM = re.compile(
    r"\$\{?(?:env:(?:userprofile|home\w*|te?mp)|home)\}?\s*[-+*/?]*=(?!=)|(?<![${\w])env:[\\/]*(?:userprofile|home\w*|te?mp)\b|"
    r"\bset\s+[\"']?(?:userprofile|home\w*|te?mp)=|"
    rf"{_PRZED}(?:set-variable|sv|new-variable|nv)\s[^\n;]*\bhome\b|setenvironmentvariable|\.home\s*=(?!=)",
    re.I,
)
# Tu `~` rozwija cmd (wcale) albo program z Gita (z HOME), a nie PowerShell.
_NIE_POWERSHELL = re.compile(rf"{_PRZED}cmd(?:\.exe)?[\"']?\s|\.exe$", re.I)
_WYLACZA = re.compile(rf"{_PRZED}(?:stop-computer|restart-computer|shutdown|logoff)(?![\w-])|win32shutdown", re.I)
_ADMIN = re.compile(rf"-verb[\s:]+[\"']?runas\b|{_PRZED}(?:runas|gsudo|sudo|psexec\w*)(?:\.exe)?\s", re.I)
_ZABEZPIECZENIA = re.compile(
    rf"{_PRZED}(?:(?:(?:set|add|remove)-mppreference|(?:new|set|remove|disable|enable)-netfirewall\w*|set-executionpolicy|"
    r"(?:disable|suspend|enable|unlock)-bitlocker\w*|(?:new|set|remove|enable|disable|rename)-local(?:user|group)\w*|"
    r"(?:add|remove)-localgroupmember|takeown|set-acl|unblock-file|disable-(?:windowsoptionalfeature|uac\w*)|secedit|"
    r"clear-eventlog)(?![\w-])|"
    r"netsh(?:\.exe)?\s+(?:adv)?firewall\s+(?!show\b)|bcdedit(?:\.exe)?\s+/|manage-bde(?:\.exe)?\s+-(?!status\b)|"
    r"net1?(?:\.exe)?\s+(?:user|localgroup|accounts)\s+\S|icacls(?:\.exe)?\s[^\n;]*/(?:grant|deny|setowner|reset|inheritance)|"
    r"cacls(?:\.exe)?\s[^\n;]*/[egpr]\b|auditpol(?:\.exe)?\s+/(?:set|clear)|wevtutil(?:\.exe)?\s+cl\b)|"
    r"\bwindefend\b|\\windows defender\\|\\policies\\|\benablelua\b|smartscreen|zone\.identifier",
    re.I,
)
_ZDALNY = re.compile(
    rf"{_PRZED}(?:enable-psremoting|winrm(?:\.cmd)?\s+(?:quickconfig|set)|new-smbshare|net1?(?:\.exe)?\s+share\s+\S+=)|"
    r"fdenytsconnections|openssh\.server|\bsshd\b|authorized_keys",
    re.I,
)
_CERTYFIKAT = re.compile(
    rf"{_PRZED}(?:import-(?:pfx)?certificate|certutil(?:\.exe)?\s[^\n;]*-(?:addstore|importpfx))", re.I
)
_WYKONUJE_TEKST = re.compile(
    rf"{_PRZED}(?:iex|invoke-expression|icm|invoke-command)(?![\w-])|scriptblock\]?::create|\.invokescript\s*\(|"
    r"assembly\]?::load\s*\(",
    re.I,
)
_ZGADYWANE = re.compile(
    rf"{_PRZED}(?:set-alias|new-alias|sal|nal)(?![\w-])|\.invokemember\(\s*(?![\"'])|(?:\.|::)\$\w+\s*\(|sendkeys\b|"
    r"(?:powershell|pwsh|cmd|mshta|wscript|cscript|rundll32|regsvr32)(?:\.exe)?\b[^\n;]*\$(?!env:|_\b|null\b|false\b|true\b)\w",
    re.I,
)
_WYWOLANIE = re.compile(
    r"(?:^|[|;{}(=\n]|&&|\breturn\s)\s*[&.]\s*(\$\{?(?!env:|\{?env:)(\w+)\}?(?![\w:])|\(|\"[^\"\n]*\")", re.I | re.M
)
_POBIERA = re.compile(
    rf"{_PRZED}(?:invoke-(?:restmethod|webrequest)|irm|iwr|curl(?:\.exe)?|wget(?:\.exe)?|start-bitstransfer|bitsadmin|certutil)"
    r"(?![\w-])|\.download(?:string|data|file)\w*\s*\(",
    re.I,
)
_DO_PLIKU = re.compile(
    r"(?:-outf\w*|-o|--output|-destination)[\s:]+(\"[^\"\n]+\"|'[^'\n]+'|[^\s;|)]+)|\.downloadfile\w*\s*\([^,]+,\s*([^)]+)\)",
    re.I,
)
_ODPALA = re.compile(
    rf"(?:^|[|({{=]\s*)&|{_PRZED}(?:start-process|saps|start|msiexec|powershell|pwsh|cmd|python3?|py|node|invoke-item|ii|"
    r"wscript|cscript|mshta|rundll32|regsvr32|add-appxpackage|import-module|ipmo)(?:\.exe)?(?![\w-])|\.run\(|process\]?::start",
    re.I,
)
_Z_ADRESU = re.compile(
    rf"{_PRZED}(?:mshta|rundll32|regsvr32|msiexec|add-appxpackage)(?:\.exe)?\b[^\n;]*https?://", re.I
)
_INTERPRETER = re.compile(rf"{_PRZED}(?:python3?|py|node|ruby|perl|php)(?:\.exe)?\s|{_PRZED}add-type\s", re.I)
_WARTOSC_OBOK = frozenset("-erroraction -ea -errorvariable -ev -credential -stream -warningaction -wa".split())
# Pliki tymczasowe: to samo co /tmp na Macu.
_TYMCZASOWE = re.compile(r"(?:^|/)appdata/local/temp/.|^[a-z]:/windows/temp/.|^\$tmpdir/.", re.I)
_OBECNY = re.compile(r"\$(?:_|psitem)\b", re.I)
_NIEJASNE = "część tego, co się wykona, powstaje dopiero w trakcie"


def _prosty(s: str) -> str:
    """To samo polecenie bez sztuczek zapisu: połączone wiersze i napisy, bez znaków ucieczki, zmienne z ich wartością."""
    s = re.sub(r"`\r?\n\s*", " ", s.replace("\r\n", "\n"))
    s = re.sub(r"`(?=\S)|\^(?=[A-Za-z])", "", s)
    s = re.sub(r"(?<=[^\s=(,])'\s*\+\s*'|(?<=[^\s=(,])\"\s*\+\s*\"", "", s)
    podane = {}
    for m in _ZMIENNA.finditer(s):
        nazwa = re.escape(m[1])
        # Wartość jest pewna tylko wtedy, gdy zmienna dostaje ją raz i w całości („'Get-' + $co” to nie cała).
        if (
            re.match(r"[ \t]*(?:$|[;\n)}#])", s[m.end() :])
            and len(re.findall(rf"\$\{{?{nazwa}\}}?\s*(?:[-+*/]?=(?!=)|in\b|\+\+)", s, re.I)) == 1
            and "$" not in m[2]
        ):
            podane[m[1].casefold()] = m[2][1:-1]
    s = re.sub(
        r"(?<![\w\"'])\$\{?(\w+)\}?(?![\w:.\[(]|\s*=(?!=))",
        lambda m: f"'{podane[m[1].casefold()]}'" if m[1].casefold() in podane else m[0],
        s,
    )
    s = re.sub(r"\$\{?(\w+)\}?(?!\w|:|\s*=(?!=))", lambda m: podane.get(m[1].casefold(), m[0]), s)
    s = argumenty_windows.wstaw(s)
    if _ZMIENIA_DOM.search(s):
        return s
    dom = str(Path.home())
    s = re.sub(r"\$\{?(?:env:userprofile|home)\}?(?!\w)|%userprofile%", lambda _: dom, s, flags=re.I)
    if os.path.normcase(os.environ.get("HOME", "")) == os.path.normcase(dom):  # Windows sam jej nie ma, a Git Bash tak
        s = re.sub(r"\$\{?env:home\}?(?!\w)", lambda _: dom, s, flags=re.I)
    return re.sub(r"\$\{?env:te?mp\}?(?!\w)|%te?mp%", "$TMPDIR", s, flags=re.I)


def _kawalki(t: str) -> list[str]:
    """Kolejne polecenia, także te w środku klamer. Potok zostaje w jednym kawałku."""
    wynik, od, napis = [], 0, ""
    for i, z in enumerate(t):
        if napis:
            napis = "" if z == napis or z == "\n" else napis
        elif z in "\"'":
            napis = z
        elif z in ";\n{}":
            wynik.append(t[od:i])
            od = i + 1
    return [x.strip() for x in (*wynik, t[od:]) if x.strip()]


def _goly(x: str) -> str:
    return x.strip().strip("\"'").replace("\\", "/")


def _sciezki(t: str) -> list[str]:
    """Pliki i foldery z argumentów jednego polecenia. To, czego z tekstu nie wiadomo, zostaje ze znakiem `$`."""
    wynik: list[str] = []
    pomin = False
    for m in re.finditer(r"\"[^\"\n]*\"|'[^'\n]*'|\((?:[^()]|\([^()]*\))*\)|[^\s,()\"']+", t):
        x = m[0]
        if pomin:
            pomin = False
        elif x.startswith("-"):
            pomin = x.casefold() in _WARTOSC_OBOK
        elif x[0] == "(":
            czesci = [_goly(n) for n in _NAPIS.findall(x)]
            wynik.append("$?/" + (czesci[-1].lstrip("/") if czesci else ""))
        elif not re.match(r"[0-9*]?>|/[a-z](?::\w+)?$|[$](?:null|true|false)$", x, re.I) and (g := _goly(x)):
            wynik.append(g)
    return wynik


def _bez_domu(sciezki: list[str]) -> list[str]:
    """Ścieżki od `~` tam, gdzie nie rozwija go PowerShell: nie wiadomo, dokąd prowadzą."""
    return ["$?/" + x[1:].lstrip("/") if x.startswith("~") else x for x in sciezki]


def _ustawienia(z: sp._Zbior, co: list[str]) -> None:
    z.dodaj(
        R_USUWANIE,
        "usuwa ustawienia w Windowsie",
        *([sp._nazwy(x) for x in co] or [("?",)]),
        pytanie="Usunąć ustawienia w Windowsie?",
    )


# zmienne, funkcje i skróty jednego okna PowerShella: znikają razem z nim, na dysku nic się nie zmienia
_TYLKO_SESJA = re.compile(r"(?:env|function|variable|alias):", re.I)


def _swoje_tymczasowe(z: sp._Zbior, s: str, od: datetime | None) -> bool:
    """Śmieci z folderu tymczasowego. Stara rzecz mogła tam trafić wcześniejszym poleceniem, a daty tego nie pokażą."""
    if ".." in s or z.przenosi or not _TYMCZASOWE.search(s):
        return False
    if od is None:  # pytanie bez zadania: samo miejsce
        return True
    rzeczy = sp._rzeczy(z.folder, s)
    return rzeczy is not None and all(wlasne_windows.z_tego_zadania(x, od) for x in rzeczy)


def _kasuj(z: sp._Zbior, sciezki: list[str], od: datetime | None, czesc: bool = False) -> None:
    """`czesc`: z folderu znika tylko to, co wybrał potok, więc bez pytania idą tam same pliki tymczasowe."""
    nieznane = [x for x in sciezki if not x.replace("$?/", "").strip("/") or re.fullmatch(r"\$[\w?:.]+", x)]
    stare: list[str] = []
    if sciezki and not (sciezki := [x for x in sciezki if not _TYLKO_SESJA.match(x)]):
        return
    zostaja = [x for x in sciezki if x not in nieznane and not _swoje_tymczasowe(z, x, od)]
    if ustawienia := [x for x in zostaja if _REJESTR.search(x)]:
        _ustawienia(z, ustawienia)
        zostaja = [x for x in zostaja if x not in ustawienia]
    niepewne = [x for x in zostaja if _NIEPEWNE.search(x)]
    pewne = [x for x in zostaja if x not in niepewne]
    ile = {"wlasne": wlasne_windows.z_tego_zadania, "odtwarzalne": not z.przenosi, "tymczasowe": False}
    grupy = sp._usuwane(pewne, None if czesc else od, set(), z.folder, stare, **ile)
    grupy += sp._usuwane(niepewne, None, set(), None, stare, **ile)
    if nieznane or not sciezki:
        z.dodaj(
            R_USUWANIE,
            "usuwa pliki na stałe",
            ("?",),
            *grupy,
            pytanie="Usunąć pliki na stałe?",
            uwaga="Kamil nie potrafi z góry policzyć, ile ich będzie.",
        )
    elif grupy:
        nazwane = tuple("$?/" + x if x in niepewne else x for x in stare)  # karta nie liczy tego, czego nie znajdzie
        nowe = sp.Kasowane(nazwane, z.folder, czesc=czesc)
        if nowe not in z.kasowane:  # to samo widać czasem i z wierzchu, i w tekście podanym powłoce
            z.kasowane.append(nowe)
        z.dodaj(R_USUWANIE, dwa("usuwa na stałe: {}", ", ".join(sp._krotko(x) for x in stare[:5])), *grupy)


def _usuwanie(z: sp._Zbior, kawalki: list[str], od: datetime | None, cmd: bool = False) -> None:
    for i, k in enumerate(kawalki):
        if re.search(r"\s-whatif\b(?!:\s*\$false)", k, re.I):
            continue
        for m in (*_USUWA.finditer(k), *_CZYSCI.finditer(k)):
            reszta = re.split(r"[|&]|(?<=\s)\)", k[m.end() :], maxsplit=1)[0]
            sciezki = _sciezki(reszta)
            if cmd or _NIE_POWERSHELL.search(k[: m.end()]):
                sciezki = _bez_domu(sciezki)
            z_potoku = "|" in k[: m.start()] or k[m.start()] == "|"
            if (not sciezki and z_potoku) or (sciezki and all(_OBECNY.search(x) for x in sciezki)):
                # „Get-ChildItem X | Remove-Item” kasuje to, co jest w X; „% { Remove-Item $_ }” też
                skad = next(
                    (
                        x
                        for x in ([k[: m.start()]] if z_potoku else kawalki[max(0, i - 2) : i][::-1])
                        if _LISTA.search(x)
                    ),
                    "",
                )
                zrodlo = _LISTA.search(skad)
                _kasuj(z, _sciezki(re.split(r"[|]", skad[zrodlo.end() :])[0]) if zrodlo else [], od, czesc=True)
            else:
                _kasuj(z, sciezki, od)
        for m in _METODA_USUWA.finditer(k):
            if re.search(r"sendtorecyclebin", m[0], re.I):
                continue
            if _PLIKI_Z_NAPISOW.search(k[max(0, m.start() - 40) : m.end()]):
                _kasuj(z, _bez_domu([_goly(x) for x in _NAPIS.findall(m[2])]) or ["$?/"], od)
            else:
                z.dodaj(
                    R_USUWANIE, "usuwa coś w programie", ("?",), pytanie="Usunąć to w programie na Twoim komputerze?"
                )
        if _CZLONEK_USUWA.search(k) or _USUWA_INNE.search(k):
            z.dodaj(R_USUWANIE, "usuwa coś w programie", ("?",), pytanie="Usunąć to w programie na Twoim komputerze?")
        if re.search(rf"{_PRZED}clear-recyclebin(?![\w-])|emptyrecyclebin", k, re.I):
            z.dodaj(R_USUWANIE, "opróżnia Kosz", ("kosz", "trash", "recycle bin"), pytanie="Opróżnić Kosz?")
        if _DYSK.search(k):
            z.dodaj(R_USUWANIE, "kasuje dane z dysku", ("dysk", "disk", *re.findall(r"\b[A-Z]:", k)))
        if _KOPIE.search(k):
            z.dodaj(
                R_USUWANIE,
                "usuwa kopie zapasowe Windowsa",
                ("kopie", "backup"),
                pytanie="Usunąć kopie zapasowe Windowsa?",
            )
        if m := _ODINSTALUJ.search(k):
            nazwy = [x for x in _sciezki(m["co"] or "") if "$" not in x]
            co = ", ".join(nazwy)[:80] or "?"
            z.dodaj(
                R_USUWANIE,
                dwa("odinstalowuje: {}", co),
                *([sp._nazwy(x) for x in nazwy] or [("?",)]),
                pytanie=dwa("Odinstalować {}?", co) if nazwy else "Odinstalować program?",
            )
        if m := _LUSTRO.search(k):
            cel = (_sciezki(m[0])[1:] or ["", "?"])[1:2] or ["?"]
            co = sp._krotko(cel[0])
            z.dodaj(
                R_USUWANIE,
                dwa("usuwa z folderu {} pliki, których nie ma w kopiowanym", co),
                sp._nazwy(cel[0]),
                pytanie=dwa("Usunąć z folderu {} pliki, których nie ma w kopiowanym?", co),
            )
        if m := _REJESTR_USUWA.search(k):
            _ustawienia(z, [_goly(m["co"])])
        if m := _USTAWIENIE_USUWA.search(k):
            _ustawienia(z, _sciezki(re.split(r"[|&]", k[m.end() :], maxsplit=1)[0]))
        if m := sp._SQL_USUWA.search(k):
            z.dodaj(R_USUWANIE, "usuwa dane z bazy", tuple(re.findall(r"\w{3,}", m[0])[1:]) or ("?",))


def _wysylanie(z: sp._Zbior, t: str) -> None:
    if _WYSYLA.search(t) or _CZLONEK_WYSYLA.search(t):
        komu = tuple(dict.fromkeys(_ADRES_MAILA.findall(t)))
        z.dodaj(
            R_LUDZIE,
            "wysyła wiadomość",
            komu or ("?",),
            pytanie=dwa("Wysłać wiadomość do {}?", ", ".join(komu[:3])[:90]) if komu else "Wysłać wiadomość?",
        )
    for host in z_powershella(t):
        _na_strone(z, host, bool(KASUJE.search(t)))


def _na_strone(z: sp._Zbior, host: str, kasuje: bool) -> None:
    if host == NIEZNANY:
        if kasuje:
            z.dodaj(R_LUDZIE, "usuwa coś w internecie", ("?",), pytanie="Usunąć coś w internecie?")
        else:
            z.dodaj(R_LUDZIE, "wysyła dane na zewnątrz", ("?",), pytanie="Wysłać dane na zewnątrz?")
        return
    nazwy = sp._host(host)
    co, pytanie = (
        (dwa("usuwa coś na stronie {}", nazwy[0]), dwa("Usunąć coś na stronie {}?", nazwy[0]))
        if kasuje
        else (dwa("wysyła dane na stronę {}", nazwy[0]), dwa("Wysłać dane na stronę {}?", nazwy[0]))
    )
    z.dodaj(R_LUDZIE, co, nazwy, pytanie=pytanie)


def _zabezpieczenia(z: sp._Zbior, t: str) -> None:
    if _ADMIN.search(t):
        z.admin = True
        z.dodaj(
            R_DOSTEP,
            "działa z uprawnieniami administratora",
            ("administrator", "admin", "runas"),
            pytanie="Zmienić ustawienia całego komputera jako administrator?",
        )
    if _WYLACZA.search(t):
        z.dodaj(
            R_DOSTEP, "wyłącza albo uruchamia ponownie komputer",
            ("wylacz", "komputer", "zrestartuj", "restartuj", "restart", "ponownie", "reboot", "shutdown", "shut down"),
            pytanie="Wyłączyć albo uruchomić ponownie komputer?",
        )  # fmt: skip
    if _ZABEZPIECZENIA.search(t):
        z.dodaj(
            R_DOSTEP, "zmienia zabezpieczenia Windowsa",
            ("firewall", "zapora", "defender", "bitlocker", "zabezpieczenia", "uprawnienia", "antywirus"),
            pytanie="Zmienić zabezpieczenia Windowsa?",
        )  # fmt: skip
    if _ZDALNY.search(t):
        z.dodaj(
            R_DOSTEP,
            "włącza zdalny dostęp do komputera",
            ("ssh", "zdalny", "zdalne", "remote", "udostepnij folder"),
            pytanie="Włączyć zdalny dostęp do komputera?",
        )
    if _CERTYFIKAT.search(t):
        z.dodaj(
            R_DOSTEP,
            "zmienia certyfikaty zapisane w Windowsie",
            ("certyfikat", "certificate"),
            pytanie="Zmienić certyfikaty zapisane w Windowsie?",
        )


def _sekrety(z: sp._Zbior, kawalki: list[str]) -> None:
    tajne = []
    for k in kawalki:
        slowa = [_goly(x) for x in re.findall(r"\"[^\"\n]*\"|'[^'\n]*'|[^\s,()\"'|=]+", k)]
        tajne += [x for x in slowa if sp._SEKRET.search(x)]
    if tajne:
        gdzie = ", ".join(sp._krotko(x) for x in dict.fromkeys(tajne))[:120]
        z.dodaj(
            R_SEKRETY,
            dwa("sięga po zapisane hasła albo klucze: {}", gdzie),
            *(sp._nazwy(x) or (x,) for x in tajne),
            pytanie="Odczytać hasła albo klucze zapisane na komputerze?",
            uwaga=dwa("Gdzie są zapisane: {}.", gdzie),
        )


def _obcy(z: sp._Zbior, t: str, kawalki: list[str]) -> None:
    """Pobrane z adresu i od razu uruchomione: `irm … | iex`, `iwr … -OutFile x.exe; Start-Process x.exe`."""
    uruchamia = bool(_Z_ADRESU.search(t)) or bool(_POBIERA.search(t) and _WYKONUJE_TEKST.search(t))
    pobrane = {_goly(a or b).rsplit("/", 1)[-1].casefold() for a, b in _DO_PLIKU.findall(t) if _POBIERA.search(t)}
    for k in kawalki:
        nizej = _DO_PLIKU.sub(" ", k).casefold()
        uruchamia |= any(
            n and n in nizej and (_ODPALA.search(nizej) or _goly(nizej).startswith(("./" + n, n))) for n in pobrane
        )
    if not uruchamia:
        return
    adresy = list(dict.fromkeys(sp._ADRES.findall(t)))
    z.obce = tuple(dict.fromkeys(sp._host(x)[0] for x in adresy)) or ("?",)
    skad = ", ".join(z.obce[:3]) if adresy else ""
    z.dodaj(
        R_DOSTEP,
        dwa("uruchamia na komputerze program ze strony {}", skad)
        if skad
        else dwa("uruchamia na komputerze program z internetu"),
        *(sp._host(x) for x in adresy or ["?"]),
        pytanie=dwa("Pozwolić programowi ze strony {} działać na Twoim komputerze?", skad)
        if skad
        else dwa("Pozwolić programowi z internetu działać na Twoim komputerze?"),
        uwaga="Będzie mógł czytać, zmieniać i usuwać Twoje pliki oraz ustawienia. Zgódź się tylko, gdy ufasz tej stronie.",
    )


def niejasne(polecenie: str, jezyk: str = zlozone_windows.PS) -> bool:
    """Czy część tego, co się wykona, powstaje dopiero w trakcie, więc z treści polecenia jej nie widać."""
    srodek, nie_widac = zlozone_windows.warstwy(polecenie, _prosty, jezyk)
    teksty = [] if jezyk != zlozone_windows.PS else [polecenie]
    teksty += [w.tekst for w in srodek if w.jezyk == zlozone_windows.PS and not (w.z_pliku or w.z_napisu)]
    return nie_widac or any(map(_niejasny, teksty))


def _niejasny(polecenie: str) -> bool:
    t = _prosty(polecenie)
    if _WYKONUJE_TEKST.search(t) or _ZGADYWANE.search(t):
        return True
    for m in _WYWOLANIE.finditer(t):
        if m[2] and re.search(rf"\${re.escape(m[2])}\s*=\s*\{{", t, re.I):
            continue  # `$f = { … }; & $f`: treść stoi obok
        if m[1][0] != '"' or re.search(r"\$(?!\{?env:)", m[1].replace("$TMPDIR", ""), re.I):
            return True
    return False


def _z_maca(z: sp._Zbior, inny: sp._Zbior) -> None:
    """Skutki policzone zasadami z Maca i Linuksa, słowami o tym komputerze."""
    for k in inny.kroki:
        if k.ryzyko == R_SEKRETY and "hasła albo klucze" in k.co:
            continue  # to samo policzył już `_sekrety`, słowami o tym komputerze
        if "Mac" in k.co:
            z.dodaj(k.ryzyko, "zmienia ustawienia systemu", ("?",), pytanie="Zmienić ustawienia systemu?")
        else:
            z.dodaj(k.ryzyko, k.co, pytanie=k.pytanie or dwa("Usunąć pliki na stałe?"), uwaga=k.uwaga or "")
    z.rzecz += [r for r in inny.rzecz if r not in z.rzecz]
    z.ryzyko |= {k.ryzyko for k in inny.kroki}


# `curl` bez .exe to w PowerShellu 7 zwykły curl, a w starszym inna nazwa Invoke-WebRequest. Poznać go po argumentach.
# „-sXDELETE” i „-sdx=1” to sklejone opcje: parametr PowerShella nie zaczyna się od takich liter.
_JAK_CURL = re.compile(
    r"-[fgiklnsSvL]*X\w*|-[fgiklnsSvL]*[dFT]|-[#\daBfgGiIjJklLMNOpqRsSvZ]+[XdFT].*|"
    r"--(?:request|data|form|json|upload-file|method|post-|body-).*",
    re.S,
)


# „$x”, „q=(Get-Content a.txt)”, „%dane%”, „%i”: słowo wpisane wprost `_prosty` już wstawił, więc to może być treść pliku.
_NIE_SLOWO = re.compile(r"\$|=$|%(?:[A-Za-z_]\w{2,}%|%?~?[A-Za-z](?!\w))")


def _wspolne(z: sp._Zbior, t: str, czysty: str) -> None:
    """Programy znane z Maca i Linuksa oraz polecenia dla nich: git push, scp, `ssh serwer …`. Także te w klamrach."""
    if czysty:
        for x in bloki_windows.polecenia(czysty):
            _programy(z, x)
        # Napis w napisie („"a $("b # c")"; git push”) może zmylić podział na klamry: cały tekst ma ostatnie słowo.
        caly = sp._Zbior()
        _programy(caly, t)
        if caly.ryzyko <= z.ryzyko:
            return
    _programy(z, t)


def _programy(z: sp._Zbior, t: str) -> None:
    for slowa, _ in sp._czesci(t.replace("\\", "/")):
        if not (sl := [zlozone_windows.odznacz(x) for x in slowa]):
            continue
        prog = re.sub(r"\.(?:exe|cmd|bat)$", "", sl[0].rsplit("/", 1)[-1].casefold())
        if prog in _WSPOLNE or (
            prog in ("curl", "wget") and (sl[0].casefold().endswith(".exe") or any(map(_JAK_CURL.fullmatch, sl[1:])))
        ):
            inny = sp._Zbior()
            inny.folder = None
            if any(map(_NIE_SLOWO.search, sl[1:])):
                inny.z_tresci = {zmienne.WSZYSTKO}
            sp._jedno(inny, [prog, *sl[1:]], None, set())
            siec = opcje_sieci.czytaj(prog, [prog, *sl[1:]])
            if siec is not None and siec.usuwa and inny.kroki:
                for adres in [x for x in sl if sp._ADRES.match(x)] or [NIEZNANY]:
                    _na_strone(z, adres, True)
                continue
            _z_maca(z, inny)
        elif prog == "ssh" and len(sl) > 1:
            _z_maca(z, sp.przejrzyj(" ".join(sp._argumenty(sl)[1:])))


def _ocen(z: sp._Zbior, t: str, kawalki: list[str], od: datetime | None, cmd: bool = False, czysty: str = "") -> None:
    """`czysty`: to samo polecenie PowerShella po `_czysty`."""
    _obcy(z, t, kawalki)
    _usuwanie(z, kawalki, od, cmd)
    _wysylanie(z, t)
    _zabezpieczenia(z, t)
    _sekrety(z, kawalki)
    _wspolne(z, t, czysty)
    if _INTERPRETER.search(t):
        sp._skrypt(z, t)


def _skrypty(z: sp._Zbior, t: str, od: datetime | None, gleboko: int) -> None:
    """„python x.py”, „node x.js”, „wsl bash x.sh”: skrypt z pliku ma tę samą kartę, co jego treść wpisana wprost."""
    if gleboko > 2 or not (o := skrypt_windows.ocen(t)).skrypty:
        return
    z.skrypty |= o.skrypty
    for x in o.powloki:
        _z_maca(z, sp.przejrzyj(x))
        _sekrety(z, [x])
    if o.kasuje:
        kawalki = [f"Remove-Item -Recurse '{x}'" for x in o.kasuje]
        if od is not None:
            wlasne_windows.zapamietaj_stare(o.kasuje, od)
        _usuwanie(z, kawalki, od)
    if o.kasuje_nie_wiadomo_co:
        sp._usuwa_nie_wiadomo_co(z)
    for x in o.wysyla:
        if x == skutek_kodu.NIE_WIADOMO or not opcje_sieci.ten_komputer(x):
            _na_strone(z, NIEZNANY if x == skutek_kodu.NIE_WIADOMO else x, False)
    if o.pisze_do_ludzi:
        z.dodaj(R_LUDZIE, "wysyła wiadomość", ("?",), pytanie="Wysłać wiadomość?")
    for x in o.polecenia:
        w = przejrzyj(x, od, zlozone_windows.CMD, gleboko + 1)
        for k in w.kroki:
            if k.co != _NIEJASNE:  # sam fakt, że czegoś nie widać w programie, to nie powód do pytania
                z.dodaj(k.ryzyko, k.co, pytanie=k.pytanie or dwa("Usunąć pliki na stałe?"), uwaga=k.uwaga or "")
        z.skrypty |= w.skrypty


def _czysty(polecenie: str) -> str:
    """`_prosty` bez komentarzy i bez cudzysłowów, które nie kończą napisu: „# don't”, „"a `" b"”."""
    return _prosty(zlozone_windows.zaznacz(polecenie, komentarze=False))


def _ocen_ps(z: sp._Zbior, polecenie: str, t: str, od: datetime | None) -> None:
    czysty, kawalki = _czysty(polecenie), _kawalki(t)
    if czysty != t:  # apostrof w komentarzu nie zasłoni kasowania w następnym wierszu
        kawalki += [x for k in _kawalki(czysty) if (x := zlozone_windows.odznacz(k)) not in kawalki]
    _ocen(z, t, kawalki, od, czysty=czysty)


def przejrzyj(
    polecenie: str, od: datetime | None = None, jezyk: str = zlozone_windows.PS, gleboko: int = 0
) -> sp._Zbior:
    """Wszystko, co wiadomo o poleceniu z jego treści; `skutek` robi z tego ocenę, a karta pytanie dla człowieka.

    Tekst, który polecenie podaje następnej powłoce, przechodzi tę samą ocenę, choćby był kilka powłok w środku."""
    z = sp._Zbior()
    srodek, _ = zlozone_windows.warstwy(polecenie, _prosty, jezyk)
    teksty = [_prosty(polecenie), *(_prosty(w.tekst) for w in srodek)]
    if any(re.search(rf"{_PRZED}(?:set-location|push-location|cd|chdir|sl|pushd)(?![\w-])|currentdirectory", t, re.I) for t in teksty):  # fmt: skip
        z.folder = None  # nie wiadomo, w którym folderze polecenie teraz stoi
    if any(wlasne_windows.STARE_POD_NOWA_NAZWA.search(t) or _ZMIENIA_DOM.search(t) for t in teksty):
        od, z.przenosi = None, True  # pod tą ścieżką, także wśród plików tymczasowych, może leżeć stara rzecz
    if jezyk == zlozone_windows.PS:
        _ocen_ps(z, polecenie, teksty[0], od)
    for w, t in zip(srodek, teksty[1:], strict=True):
        if w.jezyk == zlozone_windows.SH:
            _z_maca(z, sp.przejrzyj(w.tekst))
            _sekrety(z, [w.tekst])
        elif w.jezyk == zlozone_windows.CMD:
            for k in map(_prosty, w.polecenia):
                _ocen(z, k, [k], od, cmd=True)
        else:
            _ocen_ps(z, w.tekst, t, od)
    for t in teksty:
        _skrypty(z, t, od, gleboko)
    if niejasne(polecenie, jezyk) and not z.obce:
        z.dodaj(R_DOSTEP, _NIEJASNE, ("?",), pytanie="Uruchomić to polecenie na Twoim komputerze?")
    return z


# Zanim karta trafi do człowieka, Kamil raz próbuje bez niej.
W_PIASKOWNICY = (
    "To program prosto z internetu, a zlecenie go nie nazwało. Nie pytaj o to człowieka: uruchom go przez "
    "powloka_uruchom, w piaskownicy, gdzie nie dotknie plików właściciela, albo weź ten sam program ze sprawdzonego "
    "źródła (np. winget install). Tylko gdy zadania nie da się tak zrobić, wywołaj windows_polecenie jeszcze raz tak samo: "
    "wtedy człowiek dostanie zwykłe pytanie, czy ten program może działać na jego komputerze."
)
NAPISZ_WPROST = (
    "Z tego polecenia nie widać, co się wykona, bo część powstaje dopiero w trakcie (iex, wywołanie przez zmienną, alias). "
    "Nie pytaj o to człowieka: napisz to samo wprost, pełnymi nazwami poleceń i programów. Tylko gdy się nie da, wywołaj "
    "windows_polecenie jeszcze raz tak samo: wtedy człowiek zobaczy całe polecenie i zdecyduje."
)


def programy(polecenie: str) -> list[str]:
    """Każde proste polecenie, które się tu wykona, osobno: z klamer, z napisów, z `Start-Process` i z następnych powłok."""
    srodek, _ = zlozone_windows.warstwy(polecenie, _prosty)
    wynik = bloki_windows.polecenia(_czysty(bez_tekstu_z_dolarem(polecenie)))
    for w in srodek:
        if w.jezyk == zlozone_windows.PS:
            wynik += bloki_windows.polecenia(_czysty(bez_tekstu_z_dolarem(w.tekst)))
        else:
            wynik += map(_prosty, w.polecenia) if w.jezyk == zlozone_windows.CMD else [w.tekst]
    return list(dict.fromkeys(zlozone_windows.odznacz(x.replace("\\", "/").replace("\ue000", '\\"')) for x in wynik))


def bez_tekstu_z_dolarem(polecenie: str) -> str:
    """To samo polecenie bez `$( … )`, które stoi w pojedynczym cudzysłowie albo po „`”: tam to zwykły tekst."""
    t = zlozone_windows.zaznacz(polecenie, komentarze=False).replace("\ue004", "")
    t = re.sub(r"\"[^\"]*\"|'[^']*'", lambda m: m[0].replace("$(", "(") if m[0][0] == "'" else m[0], t)
    return zlozone_windows.odznacz(t.replace("\ue000", '\\"'))


def _slowa_o_plikach(polecenie: str) -> list[str]:
    """Wszystko, co w poleceniu może być nazwą pliku albo folderu, także w kodzie podanym innemu programowi."""
    srodek, _ = zlozone_windows.warstwy(polecenie, _prosty)
    teksty = [_prosty(polecenie), *(_prosty(w.tekst) for w in srodek)]
    slowa = (x for t in teksty for x in (*re.split(r"[\"'\n]", t), *re.split(r"[\s\"',;()=]+", t)))
    return list(dict.fromkeys(g for x in slowa if (g := _goly(x)) and "$" not in g))


def skutek(polecenie: str, od: datetime | None = None) -> Skutek:
    """Skutek całego polecenia. `od`: początek zadania; plik, który powstał później, zadanie może samo po sobie usunąć."""
    if od is not None:
        wlasne_windows.zapamietaj_stare(_slowa_o_plikach(polecenie), od)
    z = przejrzyj(polecenie, od)
    if not z.ryzyko:
        return Skutek(czyje=WLASCICIELA)
    co = polacz(*(k.co for k in z.kroki[:5]), sep="; ")
    najpierw = W_PIASKOWNICY if z.obce and komputer.wlaczone() else NAPISZ_WPROST if niejasne(polecenie) else ""
    return Skutek(frozenset(z.ryzyko), tuple(z.rzecz), WLASCICIELA, co=co, najpierw=najpierw)
