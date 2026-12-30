"""Dokąd polecenie PowerShella oddaje treść. To samo pytanie co w `dokad_wychodzi`, tylko dla powłoki z Windowsa.

Programy wspólne (curl.exe, git, npx) czyta `dokad_wychodzi`; tu są polecenia, które zna sam PowerShell i .NET. Gdy nie
widać, dokąd idzie to, co wychodzi, wynikiem jest `NIEZNANY`, a Kamil ma wpisać adres wprost."""

from __future__ import annotations

import re

from openkamil.dokad_wychodzi import _CZYTA_ZAPYTANIEM, NIEZNANY, host_z, swoj

_ZADANIE = re.compile(r"(?<![\w.$-])(?:invoke-(?:restmethod|webrequest)|irm|iwr|curl|wget)(?![\w.-])", re.I)
# Każda metoda poza czytaniem coś na stronie zmienia: POST, PUT, PATCH, DELETE, także podana przez zmienną.
_CZYTA = r"(?!(?:get|head|options|trace|default)\b)"
_ODDAJE = re.compile(
    rf"(?<![\w-])-(?:me(?:t(?:h(?:od?)?)?)?|cu[a-z]*)[\s:]+[\"']?{_CZYTA}[$(\w]|\b(?:custom)?method[\"']?\s*=\s*[\"']{_CZYTA}\w|"
    r"(?<![\w-])-(?:bo|inf|form\b)[a-z]*|\b(?:body|infile|form)\s*=",
    re.I,
)
KASUJE = re.compile(r"(?:-(?:me|cu)[a-z]*[\s:]+|method[\"']?\s*=\s*)[\"']?delete\b|\.deleteasync\s*\(", re.I)
_INNE = re.compile(
    r"\.upload(?:string|file|data|values)(?:async|taskasync)?\s*\(|\.(?:post|put|patch|send|delete)async\s*\(|\bsend-mailmessage\b|"
    r"\bstart-bitstransfer\b[^\n;]*-transfertype[\s:]+[\"']?upload|\.getrequeststream\s*\(|"
    rf"\bbitsadmin(?:\.exe)?\b[^\n;]*\s/upload|\.method\s*=\s*[\"']{_CZYTA}\w",
    re.I,
)
_PLIK = re.compile(r"(?<![\w-])-inf[a-z]*|\binfile\s*=|get-content|\bgc\b|readall(?:text|bytes|lines)|-form\b", re.I)
_ADRES = re.compile(r"https?://[^\s\"'`,;)}]+", re.I)
_ZMIENNA = re.compile(r"\$(\w+)\s*=\s*(\"[^\"\n]*\"|'[^'\n]*')")
_LACZNIK = re.compile(r"`\r?\n\s*")


def _zdania(t: str) -> list[str]:
    """Polecenia po kolei. Średnik i nowa linia w nawiasie albo w napisie nie kończą polecenia."""
    wynik, od, gleboko, napis = [], 0, 0, ""
    for i, z in enumerate(t):
        if napis:
            napis = "" if z == napis else napis
        elif z in "\"'":
            napis = z
        elif z in "({[":
            gleboko += 1
        elif z in ")}]":
            gleboko = max(0, gleboko - 1)
        elif z in ";\n" and not gleboko:
            wynik.append(t[od:i])
            od = i + 1
    return [*wynik, t[od:]]


def z_powershella(polecenie: str) -> list[str]:
    """Adresy serwisów, do których to polecenie coś oddaje."""
    t = _LACZNIK.sub(" ", polecenie)
    zmienne = {m[1].casefold(): m[2][1:-1] for m in _ZMIENNA.finditer(t)}
    t = re.sub(r"\$\{?(\w+)\}?(?!\s*=)", lambda m: zmienne.get(m[1].casefold(), m[0]), t)
    wynik: list[str] = []
    for zdanie in _zdania(t):
        zadanie = _ZADANIE.search(zdanie)
        z_tabeli = bool(zadanie and re.search(r"\s@\w+", zdanie))  # argumenty w tabeli zapisanej wcześniej: irm @dane
        calosc = t if z_tabeli else zdanie
        if not (_INNE.search(zdanie) or (zadanie and _ODDAJE.search(calosc))):
            continue
        adresy = _ADRES.findall(calosc) or (_ADRES.findall(t) if _INNE.search(zdanie) else [])
        if adresy and not _PLIK.search(calosc) and not KASUJE.search(calosc):
            adresy = [x for x in adresy if not _CZYTA_ZAPYTANIEM.search(x) or "mutation" in calosc]
            if not adresy:
                continue  # wyszukiwanie albo zapytanie: pyta, a nie oddaje
        wynik += [host_z(x) for x in adresy] or [NIEZNANY]
    return list(dict.fromkeys(h for h in wynik if h == NIEZNANY or not swoj(h)))
