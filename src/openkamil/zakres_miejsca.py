"""Gdzie i jakiego rodzaju jest działanie, żeby zgoda kliknięta na karcie obejmowała dokładnie to, co na niej było.

Odbiorców pilnuje zakres.py. Tutaj z argumentów działania powstaje krótki odcisk: narzędzie, rodzaj zmiany („kopiuj”,
„przenies”, status) i miejsce (folder, arkusz, kalendarz, projekt, adres). Treść, tytuł i liczby do niego nie wchodzą,
więc jutrzejszy raport o innej treści to nadal to samo zadanie, a wpis do innego arkusza już nie.

Nazwy pól czytamy po słowach, bo podłączone aplikacje nazywają je po swojemu (`parentPageId`, `sheet_name`)."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from openkamil.aplikacje import skutki

DLUGOSC = 8  # znaków odcisku; wystarczy, bo porównujemy je tylko w ramach jednej zgody
MAX_WZOROW = 60  # tyle odcisków mieści się w jednym wierszu `meta`

_RODZAJ = frozenset(
    "akcja action act rodzaj typ type method metoda status stan state operacja operation op usluga service narzedzie "
    "tool mode tryb command cmd".split()
)
_PLIK = frozenset("plik sciezka path file filename folder katalog directory dir cel notatka note".split())
_MIEJSCE = _PLIK | frozenset(
    "target dest destination kalendarz calendar skrzynka mailbox inbox aplikacja app project projekt board tablica list "
    "lista sheet arkusz spreadsheet workbook table tabela database baza repo repository owner organization workspace team "
    "zespol space page strona parent section sekcja naglowkiem heading column kolumna url adres link host server branch "
    "base pipeline stage account konto cloud site drive bucket collection group grupa portal "
    "projects projekty boards tablice lists listy pages strony folders foldery calendars kalendarze sheets arkusze "
    "tables tabele databases bazy sections sekcje".split()
)
# Mówią tylko, w której aplikacji albo na czyim koncie, a nie w którym miejscu w niej.
_KONTO = frozenset("aplikacja app account konto cloud host server".split())
_KOPERTA = frozenset("argumenty arguments args params parameters".split())  # same pola działania, nie jego treść
_ELEMENT = frozenset(
    "id ids issue event task ticket record row comment block item card deal document doc entry key numer".split()
)
_TRESC = frozenset(
    "tresc tekst text content opis description body markdown html blocks children rows wiersze values wartosci cells "
    "komorki title tytul temat subject summary podsumowanie notatki linia data dane payload argumenty arguments params "
    "properties fields pola kolumny columns".split()
)
# W polach wpisu („Projekt: X”) o miejscu mówią tylko te; reszta to jego treść.
_SILNE = frozenset("project projekt parent database baza repo repository workspace folder board path sciezka".split())
_NIGDY = frozenset({"uid"})  # numer maila w skrzynce: każdy następny jest inny
_DO_FOLDERU = frozenset({"kopiuj", "przenies", "zapisz", "folder"})  # nazwa pliku wolno się zmieniać, folder nie
_PYTA_ZAWSZE = re.compile(
    r"\b(usu[nńw]|(s?kasuj|skasow)|wyrzu[cć]|kosz\b|spam\b|zap[lł]a[cć]|p[lł]atno|przelew|op[lł]a[cć])"
)
_SLOWA = re.compile(r"(?<=[a-ząćęłńóśźż0-9])(?=[A-ZĄĆĘŁŃÓŚŹŻ])|[\W_]+")
_DATA = re.compile(
    r"(?<!\d)(?:(?:19|20)\d\d([-_. ]?)(?:0[1-9]|1[0-2])(?:\1(?:0[1-9]|[12]\d|3[01]))?"
    r"|(?:0?[1-9]|[12]\d|3[01])[-_.](?:0?[1-9]|1[0-2])[-_.](?:19|20)\d\d)(?!\d)"
)


def _slowa(pole: str) -> set[str]:
    return {w.casefold() for w in _SLOWA.split(str(pole)) if w}


def _z_tekstu(v: Any) -> Any:
    """Treść żądania podana jako napis JSON mówi to samo, co ta sama treść w polach."""
    if isinstance(v, str) and v.lstrip()[:1] in ("{", "["):
        try:
            return json.loads(v)
        except ValueError:
            return v
    return v


def _wartosc(v: Any, plik: bool) -> str:
    t = " ".join(str(v).split()).casefold()
    return _DATA.sub("<data>", t) if plik else t  # „raport 2026-12-22.xlsx” jutro ma w nazwie jutrzejszą datę


def _do_ludzi(pole: str) -> bool:
    from openkamil.zakres import _POLA_ODBIORCY

    return bool(_POLA_ODBIORCY.search(pole))


def _rekordy(a: dict, sciezka: str = "", w_tresci: bool = False) -> list[dict[str, tuple[str, str]]]:
    """Pola, które mówią o miejscu i rodzaju: ścieżka -> (rola, wartość). Lista rzeczy daje osobny rekord na każdą."""
    moje: dict[str, tuple[str, str]] = {}
    grupy: list[list[dict]] = []
    for k, v in a.items():
        k, v = str(k), _z_tekstu(v)
        s, gdzie = _slowa(k), f"{sciezka}.{k.casefold()}"
        if k.startswith("_") or s & _NIGDY or v in (None, "", [], {}):
            continue
        if isinstance(v, dict):
            pod = _rekordy(v, gdzie, w_tresci or bool(s & _TRESC and not s & _KOPERTA))
            if len(pod) == 1:
                moje |= pod[0]
            else:
                grupy.append(pod)
            continue
        if isinstance(v, list | tuple) and any(isinstance(x, dict) for x in v):
            if not (s & _TRESC):
                grupy.append([r for x in v if isinstance(x, dict) for r in _rekordy(x, gdzie, w_tresci)])
            continue
        if _do_ludzi(k) and not (isinstance(v, int) and not isinstance(v, bool)):
            continue  # odbiorcę sprawdza zakres.obcy; numer rozmowy podany liczbą zostaje tutaj jako miejsce
        rola = _rola(s, w_tresci) or ("miejsce" if _do_ludzi(k) else "")
        if rola:
            lista = sorted(_wartosc(x, bool(s & _PLIK)) for x in (v if isinstance(v, list | tuple) else [v]))
            moje[gdzie] = (rola, "|".join(lista))
    return [moje | r for g in grupy for r in g] if any(grupy) else [moje]


def _rola(s: set[str], w_tresci: bool) -> str:
    if w_tresci:
        return "miejsce" if s & _SILNE else ""
    if m := s & (_MIEJSCE - _TRESC):
        return "miejsce" if m - _KONTO else "konto"
    if s & _RODZAJ:
        return "rodzaj"
    return "element" if s & _ELEMENT and not s & _TRESC else ""


def widac(a: dict, komu: bool) -> bool:
    """Czy z argumentów widać, w którym miejscu dzieje się każda z rzeczy. Gdy nie widać, zgoda obejmuje każde."""
    role = {"miejsce"} if komu else {"miejsce", "element"}
    return all(any(rola in role for rola, _ in r.values()) for r in _rekordy(a))


def _folder(sciezka: str) -> str:
    return sciezka.rstrip("/").rpartition("/")[0]


def wzory(nazwa: str, rodzaj: str, a: dict, komu: bool, skrzynka: str = "") -> frozenset[str]:
    """Odciski miejsca i rodzaju dla jednego działania. `komu`: działanie ma odbiorcę, więc numer samej rzeczy (inny
    każdego dnia) nie jest miejscem. `skrzynka`: rozwiązana, żeby domyślna i wpisana wprost znaczyły to samo."""
    wynik = set()
    for r in _rekordy(a):
        if komu or any(rola == "miejsce" for rola, _ in r.values()):
            r = {k: x for k, x in r.items() if x[0] != "element"}
        pary = {k: v for k, (_, v) in r.items()}
        if skrzynka:
            pary[".skrzynka"] = skrzynka.casefold()
        if nazwa.startswith("dysk_") or rodzaj.startswith("dysk"):
            if next((v for k, v in pary.items() if k.endswith(".akcja")), "") in _DO_FOLDERU:
                pary = {k: _folder(v) if k.endswith((".plik", ".cel")) else v for k, v in pary.items()}
        t = json.dumps([nazwa, rodzaj, sorted(pary.items())], ensure_ascii=False)
        wynik.add(hashlib.sha256(t.encode()).hexdigest()[:DLUGOSC])
    return frozenset(wynik)


def zawsze_pyta(nazwa: str, a: dict) -> bool:
    """Usuwanie albo płatność ukryta w argumentach ogólnego narzędzia: na to nie ma zgody na całe zadanie."""
    if skutki.nieodwracalne(str(a.get("sciezka") or a.get("url") or ""), {k: v for k, v in a.items() if k[:1] != "_"}):
        return True
    czyny = [nazwa.split("__", 1)[-1]]

    def zbierz(x: Any) -> None:
        x = _z_tekstu(x)
        if isinstance(x, dict):
            for k, v in x.items():
                if not str(k).startswith("_"):
                    if isinstance(v, str) and _slowa(k) & _RODZAJ:
                        czyny.append(v)
                    zbierz(v)
        elif isinstance(x, list | tuple):
            for v in x:
                zbierz(v)

    zbierz(a)
    mocne = skutki.NISZCZY | skutki.PIENIADZE
    return any(
        set(skutki.kolejne_slowa(c)) & mocne or _PYTA_ZAWSZE.search(c.casefold().replace("_", " ")) for c in czyny
    )
