"""Pamięć Kamila jako folder plików .md zgodny z Obsidianem.

Eksport: jeden temat = jeden plik. `Pamięć Kamila.md` (spis), `Firma.md`, `Wiedza zespołu.md`, `Ustalenia.md`,
`Czego Kamil się nauczył.md`, `Prywatne/Moje notatki.md`, `Klienci/…`, `Osoby/…`, `Projekty/…`, `Procedury/…`.
Nagłówek YAML bez kotwic: tags, aliases, created, updated (RRRR-MM-DD), source, kamil_id, zakres. Każdy wpis to linia
listy ze znacznikiem bloku `^f12` (numer faktu): po edycji w Obsidianie Kamil wie, który fakt zmieniono. Linki
[[Nazwa]] łączą fakty z klientami, projektami i osobami.

Import (pliki .md albo .zip) tylko poprawia i dopisuje: zmieniona linia to nowa wersja faktu, nowa linia to nowy fakt,
odhaczone ustalenie to „zrobione”. Usunięcie linii niczego nie kasuje (zapomina się na ekranie Pamięć), a konta i NIP
firmy nie zmienia plik, tylko ekran Firma. Cały import da się cofnąć jednym kliknięciem.

Kopia: po każdej zmianie pamięci Kamil zapisuje ten folder w katalogu danych (`pamiec/`), żeby wiedza była też
w zwykłych plikach. Gdy ktoś zmieni pliki kopii innym programem, Kamil ich nie nadpisze, dopóki człowiek nie wczyta
tych zmian albo ich nie odrzuci.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import os
import re
import tempfile
import threading
import unicodedata
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath

import yaml
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from openkamil import pamiec, pamiec_encje, pamiec_firma, uczenie
from openkamil import pliki as pl
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.db.modele import Encja, Fakt, FaktEncja, ImportCennika, Powiazanie, Procedura, WpisProfilu
from openkamil.ludzki_tekst import ludzki, z_powrotem
from openkamil.nazwy_plikow import klucz as klucz_nazwy
from openkamil.pamiec import AKTUALNY, WLASCICIEL, BladPamieci, Gdzie
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

ZRODLO = "OpenKamil"
KOPIA = "pamiec"  # folder kopii w katalogu danych
STAN_KOPII = "pamiec-kopia.json"  # co Kamil zapisał w kopii (skróty plików), obok folderu, nie w nim
OPOZNIENIE = 3.0  # sekund od ostatniej zmiany do zapisu kopii
ZNAKI_ZABRONIONE = set('\\:*?"<>|#^[]/')  # w nazwach plików (Obsidian i systemy plików)
MAX_PLIKOW = 2000
MAX_PLIKU = 1024**2
MAX_ZIP = 20 * 1024**2
MAX_NOWYCH = 100  # nowych wpisów w jednym imporcie (cały sejf Obsidiana to nie pamięć Kamila)
TAG_PRYWATNE = "#tylko-dla-mnie"
TAG_WYBRANI = "#dla-wybranych"
FOLDERY = {
    "klient": "Klienci",
    "kontrahent": "Kontrahenci",
    "osoba": "Osoby",
    "projekt": "Projekty",
    "dokument": "Dokumenty",
    "firma": "Firmy",
    "inne": "Inne",
}
_RODZAJ_FOLDERU = {v.casefold(): k for k, v in FOLDERY.items()}
SPIS = "Pamięć Kamila.md"
FIRMA = "Firma.md"
ZESPOL = "Wiedza zespołu.md"
USTALENIA = "Ustalenia.md"
LEKCJE = "Czego Kamil się nauczył.md"
PRYWATNE = "Prywatne/Moje notatki.md"
# Rodzaj nowych wpisów w pliku (przed pierwszym nagłówkiem sekcji) i zakres.
_PLIKI_OGOLNE = {
    ZESPOL: ("fakt", "zespol"),
    USTALENIA: ("ustalenie", "zespol"),
    LEKCJE: ("lekcja", "zespol"),
    PRYWATNE: ("fakt", "osoba"),
}
_SEKCJE = {
    "fakty": "fakt",
    "preferencje": "preferencja",
    "profil": "profil",
    "ustalenia": "ustalenie",
    "czego kamil się nauczył": "lekcja",
    "lekcje": "lekcja",
    "powiązane": None,
    "dane firmy": None,
    "cennik": None,
}
_NAGLOWKI_RODZAJU = {"fakt": "Fakty", "preferencja": "Preferencje", "profil": "Profil"}
_WPIS = re.compile(r"^\s*[-*+]\s+(?:\[([ xX])\]\s+)?(.*?)\s*(?:\^f(\d+))?\s*$")
_LINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")
_DATA = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


# --- pomocnicze ---------------------------------------------------------------------------------------------------------
def wlasciciel(autor: str | None = None) -> list[Gdzie]:
    """Tożsamości właściciela: aplikacja i jego konta w zespołach (Slack, Teams), w których pisał do Kamila."""
    gs = [Gdzie(WLASCICIEL, None, autor=autor)]
    try:
        from openkamil.zespol import zespol

        for o in zespol().osoby():
            if o["rola"] == "wlasciciel":
                miejsce = f"{o['kanal']}:{o['zespol']}"
                gs.append(Gdzie(f"{miejsce}:{o['id']}", miejsce, autor=autor))
    except Exception:  # noqa: BLE001  (bez Slacka i Teams zostaje pamięć z aplikacji)
        log.debug("pamięć: konta właściciela w zespołach niedostępne", exc_info=True)
    return gs


def nazwa_pliku(nazwa: str) -> str:
    """Nazwa pliku bez znaków, których nie lubi Obsidian ani system plików; bez kropki na początku (ukryty plik)."""
    t = unicodedata.normalize("NFC", nazwa or "")
    t = "".join(" " if c in ZNAKI_ZABRONIONE or ord(c) < 32 else c for c in t)
    t = " ".join(t.split()).strip(" .")
    if t.upper() in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?i)(COM|LPT)\d", t):
        t = f"{t} (plik)"
    return t[:100].rstrip(" .") or "bez nazwy"


def _dzien(t: datetime | None) -> str | None:
    return None if t is None else (t if t.tzinfo else t.replace(tzinfo=UTC)).astimezone().date().isoformat()


def _naglowek(dane: dict) -> str:
    czyste = {k: v for k, v in dane.items() if v not in (None, [], "")}
    tekst = yaml.safe_dump(czyste, allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000)
    return f"---\n{tekst}---\n"


def _jedna(t: str) -> str:
    return " ".join((t or "").split())


def _z_linkami(tekst: str, linki: dict[str, str]) -> str:
    """Pierwsze wystąpienie nazwy encji jako [[link]] (z aliasem, gdy nazwa pliku jest inna niż nazwa)."""
    for nazwa, plik in sorted(linki.items(), key=lambda x: -len(x[0])):
        i = tekst.find(nazwa)
        if i < 0 or "[[" in tekst[max(0, i - 2) : i] or any(c in nazwa for c in "[]|"):
            continue
        link = f"[[{plik}]]" if plik == nazwa else f"[[{plik}|{nazwa}]]"
        tekst = tekst[:i] + link + tekst[i + len(nazwa) :]
    return tekst


def bez_linkow(t: str) -> str:
    return _LINK.sub(lambda m: m.group(2) or m.group(1), t)


# --- eksport ------------------------------------------------------------------------------------------------------------
@dataclass
class _Zbior:
    fakty: dict[int, Fakt] = field(default_factory=dict)
    encje: dict[int, tuple[Encja, Gdzie]] = field(default_factory=dict)
    procedury: dict[int, Procedura] = field(default_factory=dict)
    sasiedzi: dict[int, list[tuple[str, Encja]]] = field(default_factory=dict)
    encje_faktu: dict[int, list[int]] = field(default_factory=dict)


def _zbierz(gs: list[Gdzie]) -> _Zbior:
    z = _Zbior()
    with sesja() as s:
        for g in gs:
            for f in s.scalars(select(Fakt).where(pamiec._widoczne_fakty(g), Fakt.stan == AKTUALNY)):
                z.fakty.setdefault(f.id, f)
            for e in pamiec_encje._widoczne_encje(s, g):
                z.encje.setdefault(e.id, (e, g))
            for p in s.scalars(select(Procedura).where(pamiec._widoczne(Procedura, g))):
                z.procedury.setdefault(p.id, p)
        for eid, (e, g) in z.encje.items():
            z.sasiedzi[eid] = [(r, x) for r, x in pamiec_encje._sasiedzi(s, g, e) if x.id in z.encje]
        if z.fakty:
            q = select(FaktEncja.fakt, FaktEncja.encja).where(FaktEncja.fakt.in_(list(z.fakty)))
            for fid, eid in s.execute(q.order_by(FaktEncja.encja)):
                if eid in z.encje:
                    z.encje_faktu.setdefault(fid, []).append(eid)
    return z


def _linia(f: Fakt, linki: dict[str, str], pokaz: Callable[[str], str], *, prywatny_plik: bool = False) -> str:
    tekst = _z_linkami(pokaz(_jedna(f.tekst)), linki)
    if f.rodzaj == "ustalenie":
        meta = [f"kto: {pokaz(f.kto_obiecal)}" if f.kto_obiecal else "", f"do {_dzien(f.termin)}" if f.termin else ""]
        tekst = ("[x] " if f.zrobione else "[ ] ") + tekst + "".join(f" · {m}" for m in meta if m)
    if f.zakres == "osoba" and not prywatny_plik:
        tekst += f" {TAG_PRYWATNE}"
    elif f.zakres == "ograniczony":
        tekst += f" {TAG_WYBRANI}"
    return f"- {tekst} ^f{f.id}"


def _sekcje(
    fakty: list[Fakt],
    linki: Callable[[Fakt], dict[str, str]],
    pokaz: Callable[[str], str],
    *,
    prywatny_plik: bool = False,
) -> list[str]:
    linie: list[str] = []
    for rodzaj, tytul in (
        *_NAGLOWKI_RODZAJU.items(),
        ("ustalenie", "Ustalenia"),
        ("lekcja", "Czego Kamil się nauczył"),
    ):
        grupa = [f for f in fakty if (f.rodzaj or "fakt") == rodzaj]
        if grupa or rodzaj == "fakt":
            linie += ["", f"## {tytul}", *(_linia(f, linki(f), pokaz, prywatny_plik=prywatny_plik) for f in grupa)]
    return linie


def _daty(fakty: Iterable[Fakt], *inne: datetime | None) -> dict:
    utw = [f.utworzono for f in fakty if f.utworzono] + [t for t in inne if t]
    zm = [f.zmieniono for f in fakty if f.zmieniono] + [t for t in inne if t]
    zm_utc = [t if t.tzinfo else t.replace(tzinfo=UTC) for t in zm]
    utw_utc = [t if t.tzinfo else t.replace(tzinfo=UTC) for t in utw]

    def dzien(t: datetime) -> date:
        return date.fromisoformat(_dzien(t))  # YAML zapisze datę bez cudzysłowu: Obsidian widzi ją jako datę

    return {"created": dzien(min(utw_utc)) if utw_utc else None, "updated": dzien(max(zm_utc)) if zm_utc else None}


def _unikalna(sciezka: str, zajete: set[str]) -> str:
    p = PurePosixPath(sciezka)
    kandydat, n = sciezka, 2
    while klucz_nazwy(kandydat) in zajete:
        kandydat = str(p.with_name(f"{p.stem} ({n}){p.suffix}"))
        n += 1
    zajete.add(klucz_nazwy(kandydat))
    return kandydat


def eksport(gs: list[Gdzie], *, do_pobrania: bool = False) -> dict[str, str]:
    """Pliki .md (ścieżka względna → treść) z całą wiedzą widoczną dla tych tożsamości.

    `do_pobrania`: czyta je człowiek, więc zamiast kodu kanału stoi jego nazwa; `wczytaj` przywraca kody. Kopia
    w katalogu danych zostaje dokładna, bo z niej odtwarzamy pamięć."""

    def pokaz(t: str) -> str:
        return ludzki(gs[0].osoba, t) if do_pobrania else t

    z = _zbierz(gs)
    zajete = {x.casefold() for x in (SPIS, FIRMA, ZESPOL, USTALENIA, LEKCJE, PRYWATNE)}
    pliki: dict[str, str] = {}

    sciezki_encji = {
        eid: _unikalna(f"{FOLDERY.get(e.rodzaj, 'Inne')}/{nazwa_pliku(e.nazwa)}.md", zajete)
        for eid, (e, _) in sorted(z.encje.items())
    }
    linki_encji = {eid: PurePosixPath(p).stem for eid, p in sciezki_encji.items()}

    def linki(f: Fakt) -> dict[str, str]:
        return {z.encje[e][0].nazwa: linki_encji[e] for e in z.encje_faktu.get(f.id, [])}

    wolne: list[Fakt] = []
    w_encji: dict[int, list[Fakt]] = {}
    for f in sorted(z.fakty.values(), key=lambda f: f.id):
        encje_f = z.encje_faktu.get(f.id)
        if encje_f:
            w_encji.setdefault(encje_f[0], []).append(f)  # fakt w pliku pierwszej encji, w pozostałych tylko link
        else:
            wolne.append(f)

    # Klienci, osoby, projekty…
    for eid, sciezka in sciezki_encji.items():
        e, _ = z.encje[eid]
        fakty_e = w_encji.get(eid, [])
        aliasy = pamiec_encje._aliasy(e)
        if e.nazwa != linki_encji[eid]:
            aliasy = [e.nazwa, *aliasy]
        nagl = {
            "tags": [f"kamil/{e.rodzaj}"],
            "aliases": aliasy,
            **_daty(fakty_e, e.utworzono, e.zmieniono),
            "source": ZRODLO,
            "kamil_id": f"encja-{e.id}",
            "zakres": e.zakres,
        }
        linie = [f"# {e.nazwa}"]
        if e.opis:
            linie += ["", pokaz(_jedna(e.opis))]
        if z.sasiedzi.get(eid):
            linie += ["", "## Powiązane"]
            linie += [f"- {r}: [[{linki_encji[x.id]}]]" for r, x in z.sasiedzi[eid]]
        # fakty zapisane w pliku innej encji, które dotyczą też tej
        wspomniane = [f for f in z.fakty.values() if eid in z.encje_faktu.get(f.id, [])[1:]]
        # w pliku encji jej własna nazwa zostaje zwykłym tekstem (bez linku do samej siebie)
        linie += _sekcje(fakty_e, lambda f, _e=e: {n: p for n, p in linki(f).items() if n != _e.nazwa}, pokaz)
        if wspomniane:
            linie += ["", "## Wspomniane też w"]
            linie += sorted({f"- [[{linki_encji[z.encje_faktu[f.id][0]]}]]" for f in wspomniane})
        pliki[sciezka] = _naglowek(nagl) + "\n".join(linie) + "\n"

    # Pliki ogólne
    def ogolny(sciezka: str, tytul: str, opis: str, fakty: list[Fakt], zakres: str, *, prywatny: bool = False) -> None:
        nagl = {
            "tags": ["kamil"],
            **_daty(fakty),
            "source": ZRODLO,
            "kamil_id": PurePosixPath(sciezka).stem.casefold().replace(" ", "-"),
            "zakres": zakres,
        }
        linie = [f"# {tytul}", "", opis]
        if sciezka in (USTALENIA, LEKCJE):
            linie += [""] + [_linia(f, linki(f), pokaz, prywatny_plik=prywatny) for f in fakty]
        else:
            linie += _sekcje(fakty, linki, pokaz, prywatny_plik=prywatny)
        pliki[sciezka] = _naglowek(nagl) + "\n".join(linie) + "\n"

    zespolowe = [f for f in wolne if f.zakres != "osoba"]
    prywatne = [f for f in wolne if f.zakres == "osoba"]
    ogolny(
        ZESPOL,
        "Wiedza zespołu",
        "Co Kamil wie o firmie i zespole. Dopisz linię zaczynającą się od „- ”, żeby Kamil to zapamiętał.",
        [f for f in zespolowe if f.rodzaj not in ("ustalenie", "lekcja")],
        "zespol",
    )
    ogolny(
        USTALENIA,
        "Ustalenia",
        "Kto, co i do kiedy obiecał. Odhacz [x], gdy zrobione.",
        [f for f in wolne if f.rodzaj == "ustalenie"],
        "zespol",
    )
    ogolny(
        LEKCJE,
        "Czego Kamil się nauczył",
        "Poprawki i wnioski z pracy. Kamil stosuje je przy podobnych zleceniach.",
        [f for f in wolne if f.rodzaj == "lekcja"],
        "zespol",
    )
    ogolny(
        PRYWATNE,
        "Moje notatki",
        "To widzisz tylko Ty. Kamil korzysta z tego w Twoich zleceniach.",
        [f for f in prywatne if f.rodzaj not in ("ustalenie", "lekcja")],
        "osoba",
        prywatny=True,
    )

    # Procedury
    sciezki_procedur = {}
    for p in sorted(z.procedury.values(), key=lambda p: (p.nazwa.casefold(), p.zakres != "zespol")):
        sciezka = _unikalna(f"Procedury/{nazwa_pliku(p.nazwa)}.md", zajete)
        sciezki_procedur[p.id] = sciezka
        nagl = {
            "tags": ["kamil/procedura"],
            "aliases": [p.nazwa] if PurePosixPath(sciezka).stem != p.nazwa else [],
            **_daty((), p.zmieniono),
            "source": ZRODLO,
            "kamil_id": f"procedura-{p.id}",
            "zakres": p.zakres,
            "opis": pokaz(p.opis or ""),
            "wersja": p.wersja,
        }
        pliki[sciezka] = _naglowek(nagl) + f"# {p.nazwa}\n\n{pokaz(p.tresc.strip())}\n"

    pliki[FIRMA] = _firma(gs[0])
    pliki[SPIS] = _spis(z, sciezki_encji, sciezki_procedur)
    return dict(sorted(pliki.items()))


def _firma(g: Gdzie) -> str:
    p = pamiec_firma.profil(Gdzie(g.osoba, None))
    c = pamiec_firma.cennik(Gdzie(g.osoba, None))
    nagl = {
        "tags": ["kamil/firma"],
        **_daty((), c.zapisano if c else None),
        "source": ZRODLO,
        "kamil_id": "firma",
        "zakres": "zespol",
    }
    linie = [
        "# Firma",
        "",
        tu(
            "Dane, które Kamil wpisuje do ofert, maili i faktur. Popraw wartość po dwukropku i wczytaj plik w aplikacji "
            "(Wiedza → Firma i cennik). Numer konta i NIP zmienisz tylko tam."
        ),
        "",
        "## Dane firmy",
    ]
    for k, etykieta in pamiec_firma.ETYKIETY.items():
        wartosci = [x.strip() for x in (p.get(k) or "").splitlines() if x.strip()] or [""]
        linie += [f"{etykieta}: {w}".rstrip() for w in wartosci]
    linie += ["", "## Cennik", ""]
    if c is None:
        linie.append(tu("Brak cennika. Wczytaj plik CSV albo Excel w aplikacji (Wiedza → Firma i cennik)."))
    else:
        linie += [
            f"Plik: {c.plik or 'cennik'} ({_dzien(c.zapisano)}). Ceny zmienisz, wczytując nowy plik w aplikacji.",
            "",
            "| Usługa | Cena netto | Jednostka | VAT |",
            "| --- | --: | --- | --- |",
        ]

        def kom(t: str | None) -> str:
            return _jedna(t or "").replace("|", "\\|")

        linie += [f"| {kom(x.nazwa)} | {pl.zl(x.cena)} | {kom(x.jednostka)} | {kom(x.vat)} |" for x in c.pozycje]
    return _naglowek(nagl) + "\n".join(linie) + "\n"


def _spis(z: _Zbior, sciezki_encji: dict[int, str], sciezki_procedur: dict[int, str]) -> str:
    def link(sciezka: str) -> str:
        return f"[[{sciezka.removesuffix('.md')}|{PurePosixPath(sciezka).stem}]]"

    linie = [
        "# Pamięć Kamila",
        "",
        tu(
            "Kopia wiedzy Kamila w zwykłych plikach. Możesz je czytać i poprawiać w Obsidianie albo w dowolnym edytorze, "
            "a potem wczytać zmiany w aplikacji (Wiedza → Pamięć → Pliki .md). Usunięcie linii niczego nie kasuje: "
            "zapominasz na ekranie Pamięć."
        ),
        "",
        "## Ogólne",
        *(f"- {link(x)}" for x in (FIRMA, ZESPOL, USTALENIA, LEKCJE, PRYWATNE)),
    ]
    for rodzaj, folder in FOLDERY.items():
        enc = sorted((sciezki_encji[eid] for eid, (e, _) in z.encje.items() if e.rodzaj == rodzaj), key=str.casefold)
        if enc:
            linie += ["", f"## {folder}", *(f"- {link(x)}" for x in enc)]
    if sciezki_procedur:
        linie += ["", "## Procedury", *(f"- {link(x)}" for x in sorted(sciezki_procedur.values(), key=str.casefold))]
    nagl = {"tags": ["kamil"], "source": ZRODLO, "kamil_id": "spis"}
    return _naglowek(nagl) + "\n".join(linie) + "\n"


def do_zip(pliki: dict[str, str]) -> bytes:
    bufor = io.BytesIO()
    with zipfile.ZipFile(bufor, "w", zipfile.ZIP_DEFLATED) as z:
        for sciezka, tresc in pliki.items():
            z.writestr(f"Pamięć Kamila/{sciezka}", tresc.encode("utf-8"))
    return bufor.getvalue()


# --- wczytanie plików ---------------------------------------------------------------------------------------------------
def _sciezka_ok(sciezka: str) -> str | None:
    """Ścieżka względna pliku .md bez ukrytych folderów i bez wychodzenia poza folder; None: pomiń."""
    czesci = [c for c in sciezka.replace("\\", "/").split("/") if c not in ("", ".")]
    if not czesci or any(c == ".." or c.startswith(".") or c == "__MACOSX" for c in czesci):
        return None
    if not czesci[-1].lower().endswith(".md"):
        return None
    return unicodedata.normalize("NFC", "/".join(czesci))


def _tekst(dane: bytes, sciezka: str) -> str:
    if len(dane) > MAX_PLIKU:
        raise BladPamieci(f"plik {sciezka} ma ponad 1 MB")
    try:
        return dane.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BladPamieci(f"plik {sciezka} nie jest w UTF-8") from None


def _bez_wspolnego_folderu(pliki: dict[str, str]) -> dict[str, str]:
    """Zip z folderem „Pamięć Kamila/…”: ścieżki względem tego folderu."""
    while pliki and all("/" in p for p in pliki):
        pierwsze = {p.split("/", 1)[0] for p in pliki}
        if len(pierwsze) != 1:
            break
        pliki = {p.split("/", 1)[1]: t for p, t in pliki.items()}
    return pliki


def z_przeslanych(przeslane: Iterable[tuple[str, bytes]]) -> dict[str, str]:
    """Pliki .md albo archiwa .zip wybrane w aplikacji → ścieżka względna → treść."""
    pliki: dict[str, str] = {}
    for nazwa, dane in przeslane:
        if nazwa.lower().endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(dane)) as z:
                    wpisy = [i for i in z.infolist() if not i.is_dir()]
                    if len(wpisy) > MAX_PLIKOW or sum(i.file_size for i in wpisy) > MAX_ZIP:
                        raise BladPamieci(f"archiwum {nazwa} jest za duże (do {MAX_PLIKOW} plików i 20 MB)")
                    z_archiwum = {}
                    for i in wpisy:
                        if (s := _sciezka_ok(i.filename)) is not None:
                            z_archiwum[s] = _tekst(z.read(i), s)
            except zipfile.BadZipFile:
                raise BladPamieci(f"{nazwa} nie jest archiwum ZIP") from None
            pliki.update(_bez_wspolnego_folderu(z_archiwum))
        elif (s := _sciezka_ok(nazwa)) is not None:
            pliki[s] = _tekst(dane, s)
        else:
            raise BladPamieci(f"{nazwa}: wczytuję tylko pliki .md albo archiwum .zip")
        if len(pliki) > MAX_PLIKOW:
            raise BladPamieci(f"za dużo plików naraz (do {MAX_PLIKOW})")
    if not pliki:
        raise BladPamieci("nie ma tu plików .md")
    return pliki


def z_folderu(folder: Path) -> dict[str, str]:
    pliki: dict[str, str] = {}
    if not folder.is_dir():
        return pliki
    for sciezka in sorted(folder.rglob("*.md")):
        if sciezka.is_symlink() or not sciezka.is_file():
            continue
        if (s := _sciezka_ok(sciezka.relative_to(folder).as_posix())) is not None:
            pliki[s] = _tekst(sciezka.read_bytes(), s)
        if len(pliki) > MAX_PLIKOW:
            break
    return pliki


def _rozbierz(tekst: str) -> tuple[dict, str]:
    """Nagłówek YAML i treść. Zły nagłówek to brak nagłówka (plik dalej się wczyta)."""
    if not tekst.startswith("---"):
        return {}, tekst
    m = re.match(r"^---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|$)", tekst, re.S)
    if not m or len(m.group(1)) > 20_000:
        return {}, tekst
    try:
        d = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        d = None
    return (d if isinstance(d, dict) else {}), tekst[m.end() :]


# --- import -------------------------------------------------------------------------------------------------------------
@dataclass
class WynikImportu:
    zmienione: int = 0
    dodane: int = 0
    bez_zmian: int = 0
    pominiete: list[str] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)
    kroki: list[dict] = field(default_factory=list)  # do cofnięcia, w kolejności wykonania

    def opis(self) -> str:
        if not self.zmienione and not self.dodane:
            return "W plikach nie ma nic nowego dla Kamila."
        czesci = []
        if self.zmienione:
            czesci.append(f"poprawione: {self.zmienione}")
        if self.dodane:
            czesci.append(f"nowe: {self.dodane}")
        return "Kamil wczytał zmiany z plików (" + ", ".join(czesci) + ")."

    def pomin(self, sciezka: str, powod: str) -> None:
        if len(self.pominiete) < 30:
            self.pominiete.append(f"{sciezka}: {powod}")

    def uwaga(self, tekst: str) -> None:
        if tekst not in self.uwagi and len(self.uwagi) < 30:
            self.uwagi.append(tekst)


@dataclass(frozen=True)
class _Wpis:
    tekst: str
    rodzaj: str | None
    id: int | None
    odhaczony: bool | None
    tagi: frozenset[str]


def _wpisy(tresc: str, domyslny: str | None) -> list[_Wpis]:
    wynik: list[_Wpis] = []
    rodzaj = domyslny
    for linia in tresc.splitlines():
        if m := re.match(r"^(#{2,6})\s+(.+?)\s*$", linia):
            rodzaj = _SEKCJE.get(m.group(2).strip().casefold(), domyslny) if m.group(2) else domyslny
            if m.group(2).strip().casefold() == "wspomniane też w":
                rodzaj = None
            continue
        if linia.startswith("# ") or rodzaj is None:
            continue
        m = _WPIS.match(linia)
        if not m:
            continue
        tekst = m.group(2)
        tagi = set()
        for tag in (TAG_PRYWATNE, TAG_WYBRANI):
            if tekst.endswith(tag) or f" {tag} " in f" {tekst} ":
                tagi.add(tag)
                tekst = f" {tekst} ".replace(f" {tag} ", " ").strip()
        wynik.append(
            _Wpis(
                bez_linkow(tekst).strip(),
                rodzaj,
                int(m.group(3)) if m.group(3) else None,
                None if m.group(1) is None else m.group(1).lower() == "x",
                frozenset(tagi),
            )
        )
    return wynik


def _ustalenie(tekst: str) -> tuple[str, str | None, datetime | None]:
    """„Wysłać ofertę · kto: Ola · do 2027-01-12” → (treść, kto, termin)."""
    czesci = [c.strip() for c in tekst.split(" · ")]
    kto, termin, reszta = None, None, [czesci[0]]
    for c in czesci[1:]:
        if c.lower().startswith("kto:"):
            kto = c[4:].strip() or None
        elif c.lower().startswith("do ") and (m := _DATA.search(c)):
            try:
                d = date.fromisoformat(m.group(1))
                termin = datetime(d.year, d.month, d.day, 12, tzinfo=UTC)
            except ValueError:
                reszta.append(c)
        else:
            reszta.append(c)
    return " · ".join(reszta), kto, termin


class _Import:
    def __init__(self, gs: list[Gdzie], autor: str | None) -> None:
        self.gs = gs
        self.autor = autor
        self.w = WynikImportu()
        self.widziane: set[int] = set()
        self.nowych = 0

    def _kto_widzi(self, id_: int) -> Gdzie | None:
        return next((g for g in self.gs if pamiec.widoczny(g, id_)), None)

    def fakt(self, sciezka: str, x: _Wpis, nowy: tuple[Gdzie, str, list[str]] | None) -> None:
        if not x.tekst:
            return
        if x.id is not None:
            self._istniejacy(sciezka, x)
        elif nowy is not None:
            self._nowy(sciezka, x, *nowy)

    def _istniejacy(self, sciezka: str, x: _Wpis) -> None:
        if x.id in self.widziane:
            self.w.uwaga(f"Wpis ^f{x.id} jest w kilku plikach: wczytałem pierwszy.")
            return
        self.widziane.add(x.id)
        g = self._kto_widzi(x.id)
        if g is None:
            self.w.pomin(sciezka, f"wpisu ^f{x.id} nie ma w tej pamięci")
            return
        g = Gdzie(g.osoba, g.zespol, autor=self.autor)
        with sesja() as s:
            f = s.get(Fakt, x.id)
            stan, obecny, rodzaj, zrobione = f.stan, f.tekst, f.rodzaj, bool(f.zrobione)
        tekst = _ustalenie(x.tekst)[0] if rodzaj == "ustalenie" else x.tekst
        if stan != AKTUALNY:
            self.w.pomin(sciezka, f"wpis ^f{x.id} jest zapomniany; przywróć go na ekranie Pamięć")
            return
        tekst = z_powrotem(_jedna(obecny), _jedna(tekst))  # pobrany plik ma „#social” zamiast kodu kanału
        zmiana = False
        try:
            if _jedna(tekst) != _jedna(obecny):
                pamiec.zmien_fakt(g, x.id, tekst, powod="poprawione w pliku .md")
                self.w.kroki.append({"rodzaj": "fakt", "id": x.id, "tekst": obecny})
                zmiana = True
            if rodzaj == "ustalenie" and x.odhaczony is not None and x.odhaczony != zrobione:
                pamiec.oznacz_zrobione(g, x.id, x.odhaczony)
                self.w.kroki.append({"rodzaj": "zrobione", "id": x.id, "zrobione": zrobione})
                zmiana = True
        except BladPamieci as e:
            self.w.pomin(sciezka, str(e))
            return
        if zmiana:
            self.w.zmienione += 1
        else:
            self.w.bez_zmian += 1

    def _nowy(self, sciezka: str, x: _Wpis, g: Gdzie, zakres: str, encje: list[str]) -> None:
        if TAG_WYBRANI in x.tagi:
            self.w.pomin(sciezka, f"„{x.tekst[:60]}”: wiedzę dla wybranych osób dodasz w rozmowie z nimi")
            return
        if self.nowych >= MAX_NOWYCH:
            self.w.uwaga(f"Wczytałem pierwsze {MAX_NOWYCH} nowych wpisów. Resztę wczytaj osobno.")
            return
        if x.rodzaj == "lekcja" and uczenie.daje_zgode(x.tekst):
            self.w.pomin(
                sciezka, f"„{x.tekst[:60]}”: to zgoda na działanie bez pytania, nie lekcja; daje ją osoba w rozmowie"
            )
            return
        if TAG_PRYWATNE in x.tagi:
            zakres = "osoba"
        tekst, kto, termin = _ustalenie(x.tekst) if x.rodzaj == "ustalenie" else (x.tekst, None, None)
        try:
            f = pamiec.zapisz_fakt(
                Gdzie(g.osoba, g.zespol, autor=self.autor),
                tekst,
                zakres,
                rodzaj=x.rodzaj or "fakt",
                encje=encje,
                zrodlo=pamiec.Zrodlo("import", miejsce=sciezka, opis="dopisane w pliku .md"),
                kto_obiecal=kto,
                termin=termin,
            )
        except BladPamieci as e:
            self.w.pomin(sciezka, f"„{x.tekst[:60]}”: {e}")
            return
        if f.duplikat:
            self.w.bez_zmian += 1
            return
        self.nowych += 1
        self.w.dodane += 1
        self.w.kroki.append({"rodzaj": "nowy", "id": f.id})
        if x.odhaczony and x.rodzaj == "ustalenie":
            pamiec.oznacz_zrobione(Gdzie(g.osoba, g.zespol, autor=self.autor), f.id, True)

    # --- pliki ---
    def plik(self, sciezka: str, tresc: str) -> None:
        nagl, cialo = _rozbierz(tresc)
        kid = str(nagl.get("kamil_id") or "")
        if kid == "spis":
            return
        if kid == "firma" or sciezka == FIRMA:
            self._firma(sciezka, cialo)
            return
        if kid.startswith("procedura-") or sciezka.casefold().startswith("procedury/"):
            self._procedura(sciezka, nagl, cialo)
            return
        if sciezka in _PLIKI_OGOLNE:
            rodzaj, zakres = _PLIKI_OGOLNE[sciezka]
            for x in _wpisy(cialo, rodzaj):
                self.fakt(sciezka, x, (self.gs[0], zakres, []))
            return
        self._encja(sciezka, nagl, cialo, kid)

    def _encja(self, sciezka: str, nagl: dict, cialo: str, kid: str) -> None:
        g, zakres, encje = self.gs[0], "zespol", []
        e = None
        if m := re.fullmatch(r"encja-(\d+)", kid):
            with sesja() as s:
                for gg in self.gs:
                    e = next((x for x in pamiec_encje._widoczne_encje(s, gg) if x.id == int(m.group(1))), None)
                    if e is not None:
                        g, zakres = gg, ("osoba" if e.zakres == "osoba" else "zespol")
                        encje = [f"{e.rodzaj}: {e.nazwa}"]
                        break
        if e is None:
            czesci = PurePosixPath(sciezka).parts
            rodzaj = _RODZAJ_FOLDERU.get(czesci[0].casefold()) if len(czesci) > 1 else None
            tagi = nagl.get("tags") if isinstance(nagl.get("tags"), list) else []
            for t in tagi:
                r = str(t).rsplit("/", 1)[-1].casefold()
                if r in pamiec_encje.RODZAJE_ENCJI:
                    rodzaj = rodzaj or r
            if czesci[0].casefold() == "prywatne":
                zakres = "osoba"
            tytul = next(
                (ln[2:].strip() for ln in cialo.splitlines() if ln.startswith("# ")), PurePosixPath(sciezka).stem
            )
            if rodzaj is not None:
                encje = [f"{rodzaj}: {tytul.strip()}"]
            elif zakres != "osoba":
                encje = [f"inne: {tytul.strip()}"]
        for x in _wpisy(cialo, "fakt"):
            self.fakt(sciezka, x, (g, zakres, encje))

    def _firma(self, sciezka: str, cialo: str) -> None:
        sekcja = re.search(r"^##\s+Dane firmy\s*$(.*?)(?=^##\s|\Z)", cialo, re.M | re.S | re.I)
        linie = (sekcja.group(1) if sekcja else cialo).splitlines()
        # „Etykieta:” bez wartości to puste pole w pliku, nie zmiana (i nie „rabat” z samej etykiety)
        dane, _ = pamiec_firma.z_tekstu("\n".join(x for x in linie if not re.fullmatch(r"\s*[^:]{1,40}:\s*", x)))
        obecne = pamiec_firma.profil(Gdzie(zespol=None))
        zmiany = {}
        for k, v in dane.items():
            if _jedna(v) == _jedna(obecne.get(k, "")):
                continue
            if k in pamiec_firma.CHRONIONE:
                self.w.uwaga(f"{pamiec_firma.ETYKIETY[k]} zmienisz tylko na ekranie Firma, nie z pliku.")
                continue
            zmiany[k] = v
        if not zmiany:
            return
        try:
            pamiec_firma.ustaw_wszedzie(zmiany, autor=self.autor)
        except BladPamieci as e:
            self.w.pomin(sciezka, str(e))
            return
        self.w.zmienione += len(zmiany)
        self.w.kroki += [{"rodzaj": "firma", "klucz": k} for k in zmiany]

    def _procedura(self, sciezka: str, nagl: dict, cialo: str) -> None:
        linie = cialo.strip().splitlines()
        tytul = linie[0][2:].strip() if linie and linie[0].startswith("# ") else None
        tresc = "\n".join(linie[1:] if tytul is not None else linie).strip()
        opis = str(nagl.get("opis") or "").strip()
        p, g = None, self.gs[0]
        if m := re.fullmatch(r"procedura-(\d+)", str(nagl.get("kamil_id") or "")):
            with sesja() as s:
                for gg in self.gs:
                    q = select(Procedura).where(pamiec._widoczne(Procedura, gg), Procedura.id == int(m.group(1)))
                    if (p := s.scalars(q).first()) is not None:
                        g = gg
                        break
        if p is None:
            nazwa = tytul or PurePosixPath(sciezka).stem
            zakres = "osoba" if str(nagl.get("zakres")) == "osoba" else "zespol"
            with sesja() as s:
                q = select(Procedura).where(
                    Procedura.zakres == zakres, Procedura.klucz == g.klucz(zakres), Procedura.nazwa == nazwa.strip()
                )
                p = s.scalars(q).first()
        else:
            nazwa, zakres = p.nazwa, p.zakres
            if tytul and tytul != p.nazwa:
                self.w.uwaga(f"Nazwę procedury „{p.nazwa}” zmienisz w aplikacji; z pliku wczytałem tylko treść.")
        if not tresc:
            return
        if p is not None:
            tresc, opis = z_powrotem(p.tresc.strip(), tresc), z_powrotem(p.opis, opis)
        if p is not None and tresc == p.tresc.strip() and (not opis or opis == p.opis):
            self.w.bez_zmian += 1
            return
        if p is None and self.nowych >= MAX_NOWYCH:
            self.w.uwaga(f"Wczytałem pierwsze {MAX_NOWYCH} nowych wpisów. Resztę wczytaj osobno.")
            return
        try:
            pamiec.zapisz_procedure(
                Gdzie(g.osoba, g.zespol, autor=self.autor),
                nazwa,
                tresc,
                opis=opis or ("" if p is not None else f"z pliku {PurePosixPath(sciezka).name}"),
                powod="zmienione w pliku .md",
                zakres=zakres,
            )
        except BladPamieci as e:
            self.w.pomin(sciezka, str(e))
            return
        if p is None:
            self.nowych += 1
            self.w.dodane += 1
            self.w.kroki.append(
                {"rodzaj": "nowa_procedura", "nazwa": nazwa, "zakres": zakres, "klucz": g.klucz(zakres)}
            )
        else:
            self.w.zmienione += 1
            self.w.kroki.append({"rodzaj": "procedura", "id": p.id, "wersja": p.wersja})


def wczytaj(pliki: dict[str, str], gs: list[Gdzie], *, autor: str | None = None) -> WynikImportu:
    """Zmiany z plików .md: poprawki faktów i procedur, nowe wpisy, odhaczone ustalenia, dane firmy (bez konta i NIP).

    Nic nie znika z pamięci przez usunięcie linii. `WynikImportu.kroki` cofa cały import (`cofnij`)."""
    imp = _Import(gs, autor)
    for sciezka, tresc in sorted(pliki.items(), key=lambda x: (x[0] != FIRMA, x[0].casefold())):
        imp.plik(sciezka, tresc)
    return imp.w


def cofnij(kroki: list[dict], gs: list[Gdzie], *, autor: str | None = None) -> str:
    """Cofa import krok po kroku, od ostatniego. Kroki, których już nie da się cofnąć, pomija."""
    cofniete, bledy = 0, 0
    for k in reversed(kroki):
        try:
            _cofnij_krok(k, gs, autor)
            cofniete += 1
        except (BladPamieci, KeyError, TypeError, ValueError):
            log.info("pamięć .md: krok importu nie do cofnięcia: %s", k.get("rodzaj"), exc_info=True)
            bledy += 1
    if not cofniete and bledy:
        raise BladPamieci("tego importu nie da się już cofnąć (zmieniono te wpisy później)")
    return "Cofnięto wczytanie plików." + (f" Pominięto {bledy} zmian zmienionych później." if bledy else "")


def _cofnij_krok(k: dict, gs: list[Gdzie], autor: str | None) -> None:
    rodzaj = k["rodzaj"]
    if rodzaj in ("fakt", "nowy", "zrobione"):
        id_ = int(k["id"])
        g = next((g for g in gs if pamiec.widoczny(g, id_)), None)
        if g is None:
            raise BladPamieci("nie ma wpisu")
        g = Gdzie(g.osoba, g.zespol, autor=autor)
        if rodzaj == "zrobione":
            pamiec.oznacz_zrobione(g, id_, bool(k["zrobione"]))
        elif rodzaj == "fakt":
            pamiec.zmien_fakt(g, id_, str(k["tekst"]), powod="cofnięto wczytanie z pliku .md")
        else:
            pamiec.zmien_fakt(g, id_, "", powod="cofnięto wczytanie z pliku .md")  # nowy wpis z pliku: zapomniany
    elif rodzaj == "firma":
        pamiec_firma.cofnij_wszedzie(str(k["klucz"]), autor=autor)
    elif rodzaj == "procedura":
        with sesja() as s:
            p = s.get(Procedura, int(k["id"]))
            nazwa, zakres, klucz = (p.nazwa, p.zakres, p.klucz) if p else (None, None, None)
        g = next((g for g in gs if nazwa and g.klucz(zakres) == klucz), None)
        if g is None:
            raise BladPamieci("nie ma procedury")
        pamiec.przywroc_procedure(Gdzie(g.osoba, g.zespol, autor=autor), nazwa, int(k["wersja"]))
    elif rodzaj == "nowa_procedura":
        g = next((g for g in gs if g.klucz(k["zakres"]) == k["klucz"]), None)
        if g is None:
            raise BladPamieci("nie ma procedury")
        pamiec.usun_procedure(g, str(k["nazwa"]), str(k["zakres"]))
    else:
        raise BladPamieci("nieznany krok")


# --- kopia w katalogu danych --------------------------------------------------------------------------------------------
_blokada = threading.Lock()  # jeden zapis kopii naraz
_blokada_zegara = threading.Lock()
_zegar: threading.Timer | None = None
_wlaczona = False
_MODELE = (Fakt, Procedura, Encja, Powiazanie, FaktEncja, WpisProfilu, ImportCennika)


def folder_kopii() -> Path:
    return ustawienia().katalog_danych / KOPIA


def _plik_stanu() -> Path:
    return ustawienia().katalog_danych / STAN_KOPII


def _skrot(dane: bytes) -> str:
    return hashlib.sha256(dane).hexdigest()


def _stan() -> dict:
    try:
        d = json.loads(_plik_stanu().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"pliki": {}, "obce": {}, "zapisano": None}
    return d if isinstance(d, dict) else {"pliki": {}, "obce": {}, "zapisano": None}


def _zapisz_atomowo(p: Path, dane: bytes) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tymczasowy = tempfile.mkstemp(dir=p.parent, prefix=".kamil-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(dane)
        os.replace(tymczasowy, p)
    except BaseException:
        Path(tymczasowy).unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class StanKopii:
    folder: str
    zapisano: str | None
    zmienione: list[str]  # pliki zmienione albo dodane innym programem od ostatniego zapisu Kamila


def stan_kopii() -> StanKopii:
    folder = folder_kopii()
    st = _stan()
    znane = {**st.get("obce", {}), **st.get("pliki", {})}
    zmienione = []
    if folder.is_dir():
        for p in sorted(folder.rglob("*.md")):
            if p.is_symlink() or not p.is_file() or (s := _sciezka_ok(p.relative_to(folder).as_posix())) is None:
                continue
            if znane.get(s) != _skrot(p.read_bytes()):
                zmienione.append(s)
    return StanKopii(str(folder), st.get("zapisano"), zmienione)


def odswiez_kopie(gs: list[Gdzie] | None = None, *, wymus: bool = False) -> bool:
    """Zapisuje kopię pamięci w katalogu danych. Bez `wymus` nie nadpisuje zmian zrobionych innym programem."""
    with _blokada:
        folder = folder_kopii()
        zmienione = stan_kopii().zmienione
        if zmienione and not wymus:
            log.info(
                "pamięć .md: kopia ma zmiany spoza Kamila (%d plików); czekam na decyzję człowieka", len(zmienione)
            )
            return False
        pliki = {s: t.encode("utf-8") for s, t in eksport(gs or wlasciciel()).items()}
        st = _stan()
        # Najpierw stare nazwy, potem nowe: „ACME.md” po zmianie na „Acme.md” to na dysku Maca i Windowsa ten sam plik.
        for s in st.get("pliki", {}):
            if s not in pliki and (folder / s).is_file():
                (folder / s).unlink()  # tylko pliki, które zapisał Kamil (np. zapomniany klient)
        for s, dane in pliki.items():
            p = folder / s
            if not p.is_file() or p.read_bytes() != dane:
                _zapisz_atomowo(p, dane)
        obce = {}
        for p in folder.rglob("*.md"):
            s = _sciezka_ok(p.relative_to(folder).as_posix())
            if s is not None and s not in pliki and p.is_file() and not p.is_symlink():
                obce[s] = _skrot(p.read_bytes())  # cudzy plik zostaje, ale nie jest już „zmianą do wczytania”
        nowy = {
            "pliki": {s: _skrot(d) for s, d in pliki.items()},
            "obce": obce,
            "zapisano": datetime.now(UTC).isoformat(),
        }
        _zapisz_atomowo(_plik_stanu(), json.dumps(nowy, ensure_ascii=False, indent=1).encode("utf-8"))
        return True


def wczytaj_kopie(gs: list[Gdzie], *, autor: str | None = None) -> WynikImportu:
    """Zmiany zrobione w kopii innym programem (np. Obsidianem) → pamięć; potem świeża kopia."""
    folder = folder_kopii()
    zmienione = set(stan_kopii().zmienione)
    wynik = wczytaj({s: t for s, t in z_folderu(folder).items() if s in zmienione}, gs, autor=autor)
    odswiez_kopie(gs, wymus=True)
    return wynik


def _bezpiecznie() -> None:
    try:
        odswiez_kopie()
    except Exception:  # noqa: BLE001  (kopia to dodatek: błąd nie może zatrzymać Kamila)
        log.warning("pamięć .md: nie udało się zapisać kopii", exc_info=True)


def zaplanuj_kopie(opoznienie: float | None = None) -> None:
    global _zegar
    with _blokada_zegara:
        if _zegar is not None:
            _zegar.cancel()
        _zegar = threading.Timer(OPOZNIENIE if opoznienie is None else opoznienie, _bezpiecznie)
        _zegar.daemon = True
        _zegar.start()


def _przed_zapisem(s: Session, _kontekst, _obiekty) -> None:  # noqa: ANN001
    if any(isinstance(o, _MODELE) for o in (*s.new, *s.dirty, *s.deleted)):
        s.info["pamiec_md"] = True


def _po_zatwierdzeniu(s: Session) -> None:
    if s.info.pop("pamiec_md", False):
        zaplanuj_kopie()


def _po_wycofaniu(s: Session) -> None:
    s.info.pop("pamiec_md", None)


def wlacz_kopie() -> None:
    """Serwer: kopia .md po każdej zmianie pamięci (z opóźnieniem, żeby seria zmian dała jeden zapis)."""
    global _wlaczona
    if _wlaczona:
        return
    event.listen(Session, "before_flush", _przed_zapisem)
    event.listen(Session, "after_commit", _po_zatwierdzeniu)
    event.listen(Session, "after_rollback", _po_wycofaniu)
    _wlaczona = True
    zaplanuj_kopie(0.5)


def wylacz_kopie() -> None:
    global _wlaczona, _zegar
    if not _wlaczona:
        return
    event.remove(Session, "before_flush", _przed_zapisem)
    event.remove(Session, "after_commit", _po_zatwierdzeniu)
    event.remove(Session, "after_rollback", _po_wycofaniu)
    _wlaczona = False
    with _blokada_zegara:
        if _zegar is not None:
            _zegar.cancel()
            _zegar = None


def zip_base64(pliki: dict[str, str]) -> str:
    return base64.b64encode(do_zip(pliki)).decode("ascii")
