"""Pliki zleceń z okna aplikacji OpenKamil: to, co człowiek dołączył do zlecenia.

Ta sama droga i te same zasady co pliki z wątku w Slacku: każdy rodzaj pliku (czego plik_czytaj nie przeczyta, otworzy
program w kod_uruchom), bezpieczna nazwa, rozmiar jednego pliku (`pliki.MAX_Z_ROZMOWY`), liczba plików i rozmiar razem
(`slack.MAX_PLIKOW`, `slack.MAX_RAZEM`).
Katalog zostaje na komputerze (`<katalog danych>/zlecenia-aplikacji/<id zlecenia>/wejscie`), więc kolejna wiadomość
w tym samym zleceniu nadal widzi wcześniej dołączone pliki, jak w wątku Slacka.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess  # noqa: S404 - tylko Finder/Eksplorator ze stałym argv
import sys
import time
from pathlib import Path

from openkamil import nazwy_plikow, pliki_rozmowy
from openkamil import pliki as pl
from openkamil.config import ustawienia
from openkamil.kanaly.slack import MAX_PLIKOW, MAX_RAZEM
from openkamil.kanaly.slack import _bezpieczna_nazwa as bezpieczna_nazwa
from openkamil.zdania_serwera import tu

KATALOG = "zlecenia-aplikacji"
SPIS = "spis-plikow.json"  # które pliki dostała już wcześniejsza wiadomość; obok katalogu wejścia
SWIEZE_S = 15 * 60
log = logging.getLogger("openkamil.pliki_zlecen")
ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class BladPliku(Exception):
    def __init__(self, status: int, komunikat: str):
        komunikat = tu(komunikat)
        super().__init__(komunikat)
        self.status = status
        self.komunikat = komunikat


def za_duzy(nazwa: str) -> BladPliku:
    return BladPliku(
        413,
        f"Plik {nazwa} ma ponad {pl.MAX_Z_ROZMOWY // (1024 * 1024)} MB. Zostaw go na komputerze i napisz mi, w jakim leży "
        "folderze: przeczytam go stamtąd po częściach.",
    )


def katalog_zlecenia(zid: str) -> Path:
    if not ID.match(zid or ""):
        raise BladPliku(400, "Nieprawidłowy identyfikator zlecenia.")
    baza = ustawienia().katalog_danych / KATALOG
    if not (baza / zid).exists():
        # Rozmowy zaczęte na telefonie, zanim były wspólne z komputerem, mają pliki w katalogu z numerem telefonu.
        if dawny := next(baza.glob(f"telefon-*-{zid}"), None):
            return dawny
    return baza / zid


def katalog_wejscia(zid: str) -> Path:
    return katalog_zlecenia(zid) / "wejscie"


def wejscie(zid: str | None, tekst: str | None = None, dalszy_ciag: bool = False) -> Path | None:
    """Katalog załączników zlecenia, gdy są w nim pliki (bez plików: None, jak w Slacku). Z `tekst` (wiadomość, która
    właśnie idzie do Kamila) od razu ustala, które pliki przyszły z nią (`rozdziel`)."""
    if not zid:
        return None
    k = katalog_wejscia(zid)
    if not k.is_dir() or not any(p.is_file() for p in k.iterdir()):
        return None
    if tekst is not None:
        rozdziel(k, tekst, dalszy_ciag)
    return k


def rozdziel(k: Path, tekst: str, dalszy_ciag: bool = False) -> None:
    """Pliki dołączone do tej wiadomości i wcześniejsze. Aplikacja wysyła pliki tuż przed wiadomością, więc nowe są te,
    których nie dostała żadna poprzednia; ta sama wiadomość wysłana drugi raz („Spróbuj ponownie”) zachowuje swoje."""
    spis = k.parent / SPIS
    pliki = [p for p in k.iterdir() if p.is_file()]
    odcisk = hashlib.sha256(tekst.encode()).hexdigest()[:16]
    try:
        d = json.loads(spis.read_text("utf-8"))
        dane, ostatnia, jej = set(d["dane"]), d["ostatnia"], set(d["jej"])
    except (OSError, ValueError, KeyError, TypeError):
        # Rozmowa sprzed tej wersji: nowe są tylko pliki wgrane przed chwilą.
        granica = time.time() - SWIEZE_S
        dane = {p.name for p in pliki if p.stat().st_mtime < granica} if dalszy_ciag else set()
        ostatnia, jej = "", set()
    nowe = {p.name for p in pliki} - dane
    if ostatnia == odcisk and not nowe:
        nowe = jej & {p.name for p in pliki}
    pliki_rozmowy.zacznij(k, odcisk)
    for p in pliki:
        wiadomosc = odcisk if p.name in nowe else ""
        pliki_rozmowy.dopisz(p, pliki_rozmowy.Pochodzenie(p.name, p.name, p.stat().st_mtime, wiadomosc=wiadomosc))
    try:
        spis.write_text(
            json.dumps({"dane": sorted(p.name for p in pliki), "ostatnia": odcisk, "jej": sorted(nowe)}),
            "utf-8",
        )
    except OSError:
        log.warning("nie zapisałem spisu plików zlecenia", exc_info=True)


def _miejsce(k: Path, obecne: list[Path], nazwa: str, tresc: bytes) -> tuple[Path, bool]:
    """Gdzie zapisać plik i czy ten sam (nazwa i treść) już tam leży. Inna treść pod tą samą nazwą dostaje „(2)”."""
    zapisane = {nazwy_plikow.klucz(p.name): p for p in obecne}
    zajete: set[str] = set()
    while True:
        cel = k / bezpieczna_nazwa(nazwa, zajete)
        lezy = zapisane.get(nazwy_plikow.klucz(cel.name))
        if lezy is None:
            return cel, False
        if lezy.stat().st_size == len(tresc) and lezy.read_bytes() == tresc:
            return lezy, True


def _znowu_dolaczony(p: Path) -> None:
    """Człowiek dołączył plik, który Kamil już ma w tej rozmowie: należy teraz do wiadomości, która zaraz przyjdzie."""
    os.utime(p)
    spis = p.parent.parent / SPIS
    try:
        d = json.loads(spis.read_text("utf-8"))
        d["dane"] = [n for n in d["dane"] if n != p.name]
        spis.write_text(json.dumps(d), "utf-8")
    except FileNotFoundError:
        pass  # pierwsza wiadomość tej rozmowy jeszcze nie poszła
    except (OSError, ValueError, KeyError, TypeError):
        log.warning("nie poprawiłem spisu plików zlecenia", exc_info=True)


def wczesniejsze(k: Path, nazwy: list[str]) -> None:
    """Pliki, które wróciły do rozmowy albo przyszły z rozgałęzionej: należą do dawnych wiadomości, nie do następnej."""
    spis = k.parent / SPIS
    try:
        d = json.loads(spis.read_text("utf-8"))
        d["dane"] = sorted({*d["dane"], *nazwy})
    except (OSError, ValueError, KeyError, TypeError):
        d = {"dane": sorted(nazwy), "ostatnia": "", "jej": []}
    try:
        spis.write_text(json.dumps(d), "utf-8")
    except OSError:
        log.warning("nie zapisałem spisu plików zlecenia", exc_info=True)


def zapisz(zid: str, nazwa: str, tresc: bytes) -> Path:
    """Zapisuje plik dołączony w aplikacji. Plik, który łamie limit, odrzuca z komunikatem po ludzku (pokazuje go
    aplikacja przy zleceniu). Ten sam plik dołączony jeszcze raz („Popraw”, „Daj Kamilowi”) nie robi kopii i nie zajmuje
    limitu."""
    nazwa = Path((nazwa or "").strip() or "plik").name
    if len(tresc) > pl.MAX_Z_ROZMOWY:
        raise za_duzy(nazwa)
    if not tresc:
        raise BladPliku(400, f"Plik {nazwa} jest pusty.")
    k = katalog_wejscia(zid)
    k.mkdir(parents=True, exist_ok=True)
    obecne = [p for p in k.iterdir() if p.is_file()]
    cel, juz_jest = _miejsce(k, obecne, nazwa, tresc)
    if juz_jest:
        _znowu_dolaczony(cel)
        return cel
    if len(obecne) >= MAX_PLIKOW:
        raise BladPliku(413, f"W jednym zleceniu mieści się do {MAX_PLIKOW} plików; {nazwa} pominąłem.")
    if sum(p.stat().st_size for p in obecne) + len(tresc) > MAX_RAZEM:
        raise BladPliku(
            413,
            f"Pliki w tym zleceniu mają razem ponad {MAX_RAZEM // (1024 * 1024)} MB; {nazwa} pominąłem. Zacznij z nim nowe "
            "zlecenie.",
        )
    cel.write_bytes(tresc)
    return cel


# ---------- Prawdziwe pliki na komputerze: ekran „Pliki” i kafelek pod odpowiedzią Kamila ----------

# Gdzie leżą pliki zleceń: gotowe pliki Kamila (narzedzia.katalog_wynikow) i pliki dołączone w aplikacji.
KORZEN_WYNIKOW = "pliki"
MAX_LISTY = 500


def _korzenie() -> list[Path]:
    d = ustawienia().katalog_danych
    return [d / KORZEN_WYNIKOW, d / KATALOG]


def klucz(p: Path) -> str | None:
    """Klucz pliku dla aplikacji: ścieżka względem katalogu danych (np. „pliki/20261216-…/wynik.xlsx”). Plik spoza
    katalogów zleceń nie ma klucza. Ukryte foldery obok wyników też nie: to notatki Kamila (z jakich danych powstał plik,
    dokąd poszedł) i pliki robocze, więc nie wychodzą ani do okna, ani na telefon, nawet gdy ktoś zgadnie ścieżkę."""
    try:
        r = p.resolve()
    except OSError:
        return None
    for k in _korzenie():
        if r.is_relative_to(k.resolve()) and r != k.resolve():
            if any(c.startswith(".") for c in r.relative_to(k.resolve()).parts[:-1]):
                return None
            return r.relative_to(ustawienia().katalog_danych.resolve()).as_posix()
    return None


def sciezka(kl: str) -> Path:
    """Plik po kluczu, tylko zwykły plik wewnątrz katalogów zleceń (bez `..` i dowiązań na zewnątrz)."""
    if not kl or "\\" in kl or kl.startswith("/") or any(c in ("", ".", "..") for c in kl.split("/")):
        raise BladPliku(404, "Nie ma takiego pliku.")
    p = ustawienia().katalog_danych / kl
    if p.is_symlink() or not p.is_file() or klucz(p) != kl:
        from openkamil import pliki_usuniete

        if pliki_usuniete.jest(kl):
            raise BladPliku(410, "Ten plik jest usunięty. Przywrócisz go na ekranie Pliki, w „Ostatnio usunięte”.")
        dni = ustawienia().przechowuj_pliki_dni
        if dni > 0 and not p.parent.is_dir():  # nie ma całego folderu zlecenia: tak sprzątają porządki
            raise BladPliku(
                404,
                f"Nie ma już tego pliku. Pliki ze zleceń znikają po {dni} dniach, chyba że klikniesz „Zachowaj” na "
                "ekranie Pliki.",
            )
        raise BladPliku(404, "Nie ma takiego pliku. Może został usunięty z dysku.")
    return p


def opis(p: Path) -> dict | None:
    kl = klucz(p)
    if kl is None or not p.is_file():
        return None
    st = p.stat()
    czesci = kl.split("/")
    od_kogo = "ty" if czesci[0] == KATALOG else "kamil"
    return {
        "klucz": kl,
        "nazwa": p.name,
        "rozmiar": st.st_size,
        "zmieniono": st.st_mtime,
        "od": od_kogo,
        "zlecenie": czesci[1] if od_kogo == "ty" else None,
    }


def wszystkie() -> list[dict]:
    """Opisy plików zleceń z dysku, bez kolejności i bez granicy liczby."""
    d = ustawienia().katalog_danych
    kandydaci = [*(d / KORZEN_WYNIKOW).glob("*/*"), *(d / KATALOG).glob("*/wejscie/*")]
    return [o for p in kandydaci if not p.name.startswith(".") and not p.is_symlink() and (o := opis(p))]


def lista() -> list[dict]:
    """Prawdziwe pliki zleceń, od najnowszych: to, co zrobił Kamil (także w Slacku i Teams), i to, co dołączyłeś.
    Zachowane i odłożone do folderów widać zawsze, także gdy nowszych jest już `MAX_LISTY`."""
    from openkamil import pliki_foldery, pliki_zachowane

    pliki, foldery = wszystkie(), pliki_foldery.bez_bledu()
    pliki_zachowane.terminy(pliki)
    for o in pliki:
        o["folder"] = foldery.get(o["klucz"], "")
    pliki.sort(key=lambda o: o["zmieniono"], reverse=True)
    return pliki[:MAX_LISTY] + [o for o in pliki[MAX_LISTY:] if o["zachowany"] or o["folder"]]


def pokaz_w_folderze(p: Path) -> None:
    """Otwiera Findera (Eksplorator, menedżer plików) z zaznaczonym plikiem."""
    argv: list[str] | str
    if sys.platform == "darwin":
        argv = ["/usr/bin/open", "-R", str(p)]
    elif sys.platform == "win32":
        argv = f'explorer /select,"{p}"'  # Eksplorator nie rozumie cudzysłowu wokół całego „/select,…”
    else:
        argv = ["xdg-open", str(p.parent)]
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603 - stałe argv
    except OSError as e:
        raise BladPliku(500, "Nie udało się otworzyć folderu z plikiem. Pobierz plik z karty zlecenia.") from e
