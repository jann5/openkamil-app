"""Gotowa strona projektu jako lista plików do wystawienia pod linkiem. Sam link robi osobny kod: tu nic nie wychodzi.

Do paczki idzie tylko to, co ma zobaczyć odwiedzający. Plik ukryty, ustawienia, pakiety, dzienniki i folder z danymi
nigdy do niej nie trafią, a gdy projektu nie da się wystawić, `powod_odmowy` mówi, co z tym zrobić.

Co działa pod linkiem: strona z plików, zapis przez „zbiory” (/api/dane) i pobieranie z adresów „laczy_z”. Aplikacja
z własnym programem albo bazą działa tylko na komputerze człowieka.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openkamil.pamiec import BladPamieci
from openkamil.projekty import kod, pliki, rejestr
from openkamil.projekty.rejestr import USTAWIENIA, Projekt, Ustawienia

ROZSZERZENIA = frozenset(
    "html css js mjs json webmanifest txt csv md xml pdf svg png jpg jpeg gif webp avif ico woff woff2 ttf wasm mp3 mp4 "
    "webm".split()
)
ZAREZERWOWANE = ("api", "_kamil")  # pod tymi adresami odpowiada serwer strony
MAX_CZYTANY = 2 * 1024 * 1024
# Pliki warsztatu, gdy strona leży wprost w folderze projektu. Zbudowany folder (dist) już ich nie ma.
_WARSZTAT = frozenset(
    {USTAWIENIA, "package.json", "package-lock.json", "tsconfig.json", "jsconfig.json", "requirements.txt"}
    | {"readme.md", "claude.md", "agents.md"}
)
_BEZ_SLOWA = frozenset({"map", "log"})
_DANE = re.compile(r"/api/dane/([a-z][a-z0-9_]*)")
_API = re.compile(r"""["'`](/api/(?!dane\b)[\w./-]+)""")
# Klucze, które nigdy nie powinny być w stronie: każdy odwiedzający przeczyta je w źródle.
_KLUCZ = re.compile(
    r"\b(?:sk-(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[\w-]{24,}|[rs]k_live_\w{16,}|xox[abeprs]-[\w-]{16,}|gh[opsu]_\w{30,}|github_pat_\w{30,}"
    r"|AKIA[0-9A-Z]{16}\b)|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)
_TEN_KOMPUTER = re.compile(r"https?://(?:localhost|127\.0\.0\.1)(?::\d+)?")


@dataclass(frozen=True)
class Limity:
    plikow: int = 100
    razem: int = 25 * 1024 * 1024
    plik: int = 10 * 1024 * 1024
    sciezka: int = 200
    rozszerzenia: frozenset[str] = ROZSZERZENIA


@dataclass(frozen=True)
class Paczka:
    tytul: str
    korzen: Path
    pliki: dict[str, Path] = field(default_factory=dict)  # adres na stronie -> plik
    razem: int = 0
    spa: bool = False
    zbiory: dict[str, dict[str, Any]] = field(default_factory=dict)
    laczy_z: tuple[str, ...] = ()
    uwagi: tuple[str, ...] = ()
    powod_odmowy: str = ""

    def czytaj(self, sciezka: str, limit: int = Limity.plik) -> bytes:
        """Treść pliku. Tędy, a nie przez Path: program projektu mógł w tej chwili podstawić dowiązanie."""
        return pliki.czytaj(self.korzen, self.pliki[sciezka].relative_to(self.korzen).as_posix(), limit)


def paczka(p: Projekt, limity: Limity | None = None) -> Paczka:
    limity = limity or Limity()
    try:
        u = rejestr.ustawienia_projektu(p)
    except BladPamieci as e:
        return Paczka(p.nazwa, p.praca, powod_odmowy=str(e))
    if u.rodzaj == "aplikacja":
        return Paczka(u.tytul, p.praca, powod_odmowy=_aplikacja(u))
    gdzie = p.folder if u.wynik == "." else f"{p.folder}/{u.wynik}"
    wybrane: dict[str, int] = {}
    inne: list[str] = []
    for nazwa, st in pliki.przejdz(p.praca, gdzie, pomijaj=frozenset({"node_modules", "__pycache__"})):
        if _pomijany(nazwa, u):
            continue
        (wybrane.__setitem__(nazwa, st.st_size) if _koncowka(nazwa) in limity.rozszerzenia else inne.append(nazwa))
    powod = _powod(wybrane, limity, gdzie, u)
    uwagi: list[str] = []
    if not powod:
        uwagi, powod = _uwagi(p, u, gdzie, wybrane, inne)
    return Paczka(
        u.tytul,
        p.praca,
        {n: p.praca / gdzie / n for n in wybrane},
        sum(wybrane.values()),
        u.spa,
        u.zbiory,
        u.laczy_z,
        tuple(uwagi),
        powod,
    )


def _koncowka(nazwa: str) -> str:
    ostatnia = nazwa.rsplit("/", 1)[-1]
    return ostatnia.rpartition(".")[2].lower() if "." in ostatnia else ""


def _pomijany(nazwa: str, u: Ustawienia) -> bool:
    if _koncowka(nazwa) in _BEZ_SLOWA:
        return True
    if u.wynik != ".":
        return nazwa == USTAWIENIA
    dane = u.dane and (nazwa == u.dane or nazwa.startswith(f"{u.dane}/"))
    return bool(dane) or nazwa.lower() in _WARSZTAT


def _aplikacja(u: Ustawienia) -> str:
    return (
        f"„{u.tytul}” ma własny program („{u.start}”), a pod linkiem działają tylko gotowe strony. Na komputerze "
        "człowieka działa dalej bez zmian. Trzy drogi: 1) program tylko zapisuje i pokazuje wpisy: przerób go na stronę "
        "ze „zbiory” (projekt_uruchom ze start=„” i zbiory), wtedy zapis zadziała też pod linkiem; 2) program służy "
        "tylko do podglądu w trakcie pracy (np. npm run dev): podaj start=„”, budowanie i wynik; 3) aplikacja potrzebuje "
        "kont, haseł albo własnej bazy: powiedz człowiekowi, że na razie otworzy ją tylko na swoim komputerze"
    )


def _mb(n: int) -> str:
    return f"{n / 2**20:.1f} MB".replace(".", ",")


def _powod(wybrane: dict[str, int], limity: Limity, gdzie: str, u: Ustawienia) -> str:
    if "index.html" not in wybrane:
        rada = (
            "Zbuduj stronę: projekt_uruchom" if u.budowanie else "Dodaj go albo podaj „wynik” (folder z gotową stroną)"
        )
        return f"w {gdzie} nie ma index.html, od którego zaczyna się strona. {rada}"
    if zle := next((n for n in wybrane if n.split("/", 1)[0].lower() in ZAREZERWOWANE), None):
        return f"plik {zle}: adresy /api/ i /_kamil/ są zajęte przez serwer strony. Przenieś go do innego folderu"
    if len(wybrane) > limity.plikow:
        return (
            f"strona ma {len(wybrane)} plików, a pod linkiem może mieć {limity.plikow}. Połącz małe pliki (np. ikony w "
            "jeden plik) albo usuń nieużywane"
        )
    if dlugi := next((n for n in wybrane if len(n) > limity.sciezka), None):
        return f"ścieżka {dlugi[:80]}… jest dłuższa niż {limity.sciezka} znaków. Skróć ją"
    ciezkie = sorted(wybrane.items(), key=lambda x: -x[1])
    if ciezkie[0][1] > limity.plik:
        return f"{ciezkie[0][0]} ma {_mb(ciezkie[0][1])}, a jeden plik może mieć {_mb(limity.plik)}. Zmniejsz go"
    if (razem := sum(wybrane.values())) > limity.razem:
        najwieksze = ", ".join(f"{n} ({_mb(r)})" for n, r in ciezkie[:3])
        return f"strona waży {_mb(razem)}, a może {_mb(limity.razem)}. Najwięcej zajmują: {najwieksze}. Zmniejsz je"
    return ""


def _uwagi(p: Projekt, u: Ustawienia, gdzie: str, wybrane: dict[str, int], inne: list[str]) -> tuple[list[str], str]:
    """Rzeczy, przez które strona pod linkiem mogłaby działać inaczej niż tutaj, i powód odmowy, gdy jest w niej klucz."""
    uwagi = []
    if inne:
        uwagi.append(
            f"Tych plików nie będzie pod linkiem: {', '.join(inne[:10])}{' i inne' if len(inne) > 10 else ''}."
        )
    if u.budowanie and (nowszy := _zmieniony_po_budowaniu(p, gdzie)):
        uwagi.append(f"{nowszy} zmienił się po ostatnim budowaniu: uruchom projekt jeszcze raz, żeby zmiana weszła.")
    zbiory, api, tutejsze = set(), set(), set()
    for n, rozmiar in wybrane.items():
        if _koncowka(n) not in ("html", "js", "mjs", "json", "txt", "csv", "md", "xml") or rozmiar > MAX_CZYTANY:
            continue
        try:
            t = pliki.czytaj(p.praca, f"{gdzie}/{n}", MAX_CZYTANY).decode("utf-8", "replace")
        except (OSError, ValueError):
            continue
        if _KLUCZ.search(t):
            return [], (
                f"w pliku {n} jest tajny klucz, a stronę pod linkiem przeczyta każdy. Usuń go z plików strony"
                f"{' i zbuduj ją jeszcze raz' if u.budowanie else ''}. To, co wymaga klucza, zrób sam i zapisz wynik w "
                "pliku strony"
            )
        if _koncowka(n) not in ("html", "js", "mjs"):
            continue
        zbiory |= set(_DANE.findall(t))
        api |= set(_API.findall(t))
        tutejsze |= set(_TEN_KOMPUTER.findall(t))
    if brak := sorted(zbiory - set(u.zbiory)):
        uwagi.append(
            f"Strona używa zbiorów, których nie ma w „zbiory”: {', '.join(brak[:10])}. Bez tego zapis nie zadziała."
        )
    if api:
        uwagi.append(f"Strona woła {', '.join(sorted(api)[:5])}, a pod linkiem działa tylko /api/dane/<zbior>.")
    if tutejsze:
        uwagi.append(
            f"Strona woła {', '.join(sorted(tutejsze)[:3])}: ten adres działa tylko tam, gdzie program, więc pod linkiem nic nie odpowie."
        )
    return uwagi, ""


def _zmieniony_po_budowaniu(p: Projekt, gdzie: str) -> str:
    zbudowane = f"{gdzie.removeprefix(p.folder).strip('/')}/"
    kiedy, najnowszy = 0.0, ("", 0.0)
    for n, st in pliki.przejdz(p.praca, p.folder, pomijaj=kod.POMIJANE - {zbudowane.split("/")[0]}):
        if zbudowane != "/" and n.startswith(zbudowane):
            kiedy = max(kiedy, st.st_mtime)
        elif n != USTAWIENIA and st.st_mtime > najnowszy[1]:
            najnowszy = (n, st.st_mtime)
    return najnowszy[0] if kiedy and najnowszy[1] > kiedy + 2 else ""
