"""Gotowa strona albo aplikacja u człowieka: obraz, przycisk otwarcia w komunikatorze i działający podgląd w oknie.

Link w rozmowie prowadzi zawsze do `/projekt/<id>` na serwerze OpenKamil, a nie wprost do bramki: port bramki może się
zmienić, a wiadomość zostaje na lata. Okno OpenKamil poznaje ten link i zamiast niego pokazuje stronę w ramce
(RamkaPodgladu.tsx), bez dostępu do danych i kont aplikacji.
"""

from __future__ import annotations

import html
import re
import socket
from collections.abc import Iterable
from typing import TYPE_CHECKING
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from openkamil import komputer
from openkamil.ai.api import tylko_lokalnie
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.projekty import bramka, dla_innych, rejestr, serwer, wersje
from openkamil.projekty.rejestr import Projekt, Ustawienia

if TYPE_CHECKING:
    from pathlib import Path

    from openkamil.narzedzia import Praca
    from openkamil.rozmowa.model import Przycisk

SCIEZKA = "/projekt"
# Adres prosto do bramki, np. wzięty przez Kamila z wyniku narzędzia. Znaki końca zdania nie należą do adresu.
_WPROST = re.compile(r"""https?://([a-z0-9-]{1,80})\.localhost(?::\d{1,5})?(/[^\s<>()\[\]|"'`„”*]*)?""", re.I)
# Własna kopia na innym komputerze.
DO_SIEBIE = (
    "Aplikację z własnym programem pakuje i sprawdza projekt_spakuj, a zwykłą stronę spakuj do ZIP (powloka_uruchom, "
    "potem plik_wyslij): index.html otworzy się u niego."
)
MAX_TYTUL = 45  # razem z „Otwórz na komputerze: ” mieści się w przycisku Slacka (75 znaków)

router = APIRouter(include_in_schema=False)


# --- narzędzie --------------------------------------------------------------------------------------------------------
def pokaz(p: Praca, x: Projekt) -> str | tuple[str, bytes, str]:
    from openkamil.obrazy import zrzut_dla_modelu
    from openkamil.projekty.narzedzia_projektow import _wolno_zmieniac, opis_bledow, sprawdz_strone
    from openkamil.przegladarka.narzedzia_przegladarki import zrzut_adresu

    if p.przeglad:
        raise BladPamieci("po zakończonej pracy nic już nie idzie do człowieka")
    # Projekt zespołu z rozmowy prywatnej innej osoby: pokazujemy to, co zespół już ma, bez wydawania cudzych zmian.
    if _wolno_zmieniac(p, x) or wersje.wydanie(x) is None:
        co_nowego = _wydaj(x, rejestr.ustawienia_projektu(x))
    else:
        co_nowego = []
    roboczy, x = x, wersje.ludzi(x)
    u = rejestr.ustawienia_projektu(x)
    stan, opis = sprawdz_strone(x)
    if stan >= 400:
        raise BladPamieci(
            f"„{u.tytul}” teraz nie działa, więc nie ma czego pokazać. {opis}\n\nPopraw to i spróbuj znowu"
        )
    bramka.zapomnij_bledy(x.id)
    obraz = zrzut_adresu(p, bramka.adres(x))
    plik = _zapisz_obraz(p, x, obraz) if obraz else None
    linie = [_co_dostanie(p, x, u.tytul, plik), *co_nowego]
    if uwaga := link_czlowieka(p, roboczy):
        linie.append(uwaga)
    if bledy := opis_bledow(bramka.bledy(x.id)):
        linie.append(f"{bledy}\nPopraw to, zanim odpiszesz, i pokaż jeszcze raz.")
    if not obraz:
        return "\n\n".join(linie)
    linie.append("Obok obraz, który dostanie człowiek. Gdy coś na nim nie gra, popraw i pokaż jeszcze raz.")
    return "\n\n".join(linie), *zrzut_dla_modelu(obraz)


def _wydaj(x: Projekt, u: Ustawienia) -> list[str]:
    """Nowa wersja u ludzi, sprawdzona wcześniej na kopii ich danych. Błąd: mają dalej poprzednią."""
    from openkamil.projekty.narzedzia_projektow import _wymagaj_strony, _zbuduj, na_probe, opis_straty, sprawdz_strone
    from openkamil.projekty.narzedzia_wersji import opis_zbiorow

    if not wersje.niewydane(x):
        return []
    mieli = wersje.wydanie(x) is not None
    dalej = "Ludzie mają dalej poprzednią wersję ze wszystkimi wpisami." if mieli else ""
    if u.rodzaj == "aplikacja" or u.budowanie:
        t = wersje.proba(x)
        if t is None or not wersje.proba_aktualna(x):
            if u.budowanie:
                _zbuduj(x, u.budowanie)
            pr = na_probe(x, u)
            stan, opis = pr.stan, pr.opis
        else:
            stan, opis = sprawdz_strone(t)
        if stan >= 400:
            raise BladPamieci(
                f"nowa wersja „{u.tytul}” nie działa w kopii do prób. {opis}\n\n{dalej} Popraw to".strip()
            )
    if u.rodzaj != "aplikacja":
        _wymagaj_strony(x, u)
    try:
        w = wersje.wydaj(x)
    except wersje.BladStraty as e:
        raise BladPamieci(
            f"tej wersji ludzie nie dostali, bo straciliby wpisy:\n{opis_straty(e.strata)}\n{dalej}"
        ) from e
    except serwer.BladStartu as e:
        raise BladPamieci(f"nowa wersja nie wstała na danych ludzi, więc wróciła poprzednia. {e}\n\n{dalej}") from e
    if not w.nowe:
        return []
    zapisane = opis_zbiorow(x)
    linie = []
    if mieli:
        linie.append(
            "Ludzie mają już nową wersję, a ich wpisy zostały"
            + (f" ({zapisane})." if zapisane else " (nie było jeszcze żadnych).")
            + f" Poprzednia wersja: {w.kopia}; gdy człowiek zechce do niej wrócić, użyj projekt_cofnij."
        )
    linie += w.uwagi
    linie.append(
        "Pod adresem, który dostaje człowiek, wpisy są prawdziwe. Do dalszego sprawdzania zrób kopię przez projekt_uruchom."
    )
    return linie


def _co_dostanie(p: Praca, x: Projekt, tytul: str, plik: Path | None) -> str:
    obraz = f"obraz podglądu ({plik.name})" if plik is not None else ""
    if otworzy_sie(p):
        if x.id not in p.projekty:
            p.projekty.append(x.id)
        rejestr.oznacz_pokazany(x.id)
        gdzie = "działającą stronę do klikania" if p.miejsce is None else "przycisk, który ją otwiera"
        kto = (
            ""
            if p.gdzie.prywatna
            else " Inne osoby z tej rozmowy zobaczą obraz, a po kliknięciu wyjaśnienie, że to nie u nich. Linku do tej "
            "strony im nie podawaj."
        )
        return (
            f"Razem z Twoją odpowiedzią człowiek dostanie {' i '.join(t for t in (obraz, gdzie) if t)}: „{tytul}”. "
            f"Otworzy to tylko on, na komputerze, na którym jest OpenKamil; telefon i inne komputery nie.{kto} "
            f"{dla_innych.droga_dla_kilku()} Kopię do uruchomienia na innym komputerze, z osobnymi wpisami, robi "
            "projekt_spakuj.\n\nNapisz w dwóch zdaniach, co ta strona robi i co warto kliknąć."
        )
    czemu = (
        "działa tylko na komputerze właściciela OpenKamila"
        if komputer.siec_lokalna()
        else "działa na serwerze, bez publicznego adresu"
    )
    if plik is None:
        return (
            f"„{tytul}” {czemu}, a obrazu nie udało się zrobić, więc ta osoba nic nie zobaczy. Opisz jej, co powstało, "
            f"i oddaj ją jako plik. {DO_SIEBIE} {dla_innych.droga_dla_kilku()}"
        )
    return (
        f"Razem z Twoją odpowiedzią człowiek dostanie {obraz}. Samej strony stąd nie otworzy, bo „{tytul}” {czemu}. Gdy "
        f"chce ją klikać u siebie, oddaj ją jako plik. {DO_SIEBIE} {dla_innych.droga_dla_kilku()}"
    )


def otworzy_sie(p: Praca) -> bool:
    """Czy ta osoba otworzy stronę u siebie: Kamil działa na jej komputerze, a nie na serwerze ani u kogoś innego."""
    return komputer.siec_lokalna() and p.gdzie.osoba == WLASCICIEL


def link_czlowieka(p: Praca, x: Projekt) -> str:
    """Ten sam link, co pod przyciskiem, dla Kamila. "": ta osoba strony nie otworzy albo jeszcze jej nie dostała."""
    x = rejestr.po_id(x.id) or x
    if not x.pokazany or not otworzy_sie(p) or (a := adres(x)) is None:
        return ""
    zmiana = bramka.zmiana_adresu(wersje.ludzi(x))
    return f"Link dla człowieka, zawsze ten sam: {a}" + (f"\n{zmiana}" if zmiana else "")


def _zapisz_obraz(p: Praca, x: Projekt, obraz: bytes) -> Path:
    """Jeden obraz na projekt: pokazany drugi raz zastępuje poprzedni, a nie dokłada się obok."""
    from openkamil.narzedzia import _wskaz

    plik = p.katalog_wynikow() / f"podglad-{x.nazwa}.png"
    plik.write_bytes(obraz)
    _wskaz(p, plik, "podgląd projektu", samo=True)
    return plik


# --- razem z odpowiedzią ----------------------------------------------------------------------------------------------
def _projekty(idy: Iterable[str]) -> list[tuple[Projekt, str]]:
    wynik = []
    for i in dict.fromkeys(idy):
        if (x := rejestr.po_id(i)) is None:
            continue
        try:
            wynik.append((x, rejestr.ustawienia_projektu(wersje.ludzi(x)).tytul))
        except BladPamieci:
            wynik.append((x, x.nazwa))
    return wynik


def adres(x: Projekt) -> str | None:
    from openkamil.narzedzia import adres_serwera

    return f"{baza}{SCIEZKA}/{quote(x.id)}" if (baza := adres_serwera()) else None


def przycisk(idy: Iterable[str], en: bool = False, prywatna: bool = True) -> Przycisk | None:
    """Przycisk pod odpowiedzią w komunikatorze: ostatnio pokazany projekt. Gdy widzą go też inni, kliknięcie wraca do
    Kamila (`dla_innych.klik`), bo sam link u nich skończyłby się błędem przeglądarki."""
    from openkamil.rozmowa.model import AKCJA_PROJEKT, Przycisk

    lista = _projekty(idy)
    if not lista or (a := adres(lista[-1][0])) is None:
        return None
    t = lista[-1][1]
    t = t if len(t) <= MAX_TYTUL else t[: MAX_TYTUL - 1].rstrip() + "…"
    akcja = {} if prywatna else {"akcja": AKCJA_PROJEKT, "wartosc": lista[-1][0].id}
    return Przycisk(f"{'Open on your computer' if en else 'Otwórz na komputerze'}: {t}", a, **akcja)


def popraw_adresy(tekst: str) -> str:
    """Adres wprost do bramki zamieniony na link spod przycisku: tamten zależy od portu, ten działa zawsze. Kopia do prób
    jest dla Kamila, więc człowiek dostaje swoją wersję."""

    def zamien(m: re.Match[str]) -> str:
        x = rejestr.po_id(wersje.id_projektu(m[1].lower()))
        if x is None or not x.pokazany or (a := adres(x)) is None:
            return m[0]
        droga = (m[2] or "").rstrip(".,;:!?…")
        koniec = (m[2] or "")[len(droga) :]
        return a + (droga if len(droga) > 1 else "") + koniec

    return _WPROST.sub(zamien, tekst or "")


def z_linkami(tekst: str, idy: Iterable[str], *, en: bool | None = None, pomin: Przycisk | None = None) -> str:
    """Odpowiedź z linkami do pokazanych projektów. W oknie OpenKamil link zamienia się w działający podgląd, a część po
    „#” mówi, który obraz go zastępuje (na telefonie, gdzie strona z komputera się nie otworzy)."""
    from openkamil.jezyk import pisze_po_angielsku

    tekst = popraw_adresy(tekst)
    if not (lista := _projekty(idy)):
        return tekst
    linie, en = [], pisze_po_angielsku([tekst]) if en is None else en
    for x, tytul in lista:
        a = adres(x)
        # Okno OpenKamil robi podgląd z linku w nawiasach, więc sam adres w zdaniu go nie zastępuje.
        if a is None or (a if pomin else f"]({a}") in tekst or (pomin is not None and pomin.adres == a):
            continue
        linie.append(f"[{'Open' if en else 'Otwórz'}: {_do_linku(tytul)}]({a}#podglad-{x.nazwa}.png)")
    return "\n\n".join([t for t in (tekst, "\n".join(linie)) if t])


def _do_linku(tytul: str) -> str:
    return " ".join(re.sub(r"[\[\]()<>|*_`]+", " ", tytul).split()) or "strona"


# --- wejście z linku --------------------------------------------------------------------------------------------------
class ProjektOkna(BaseModel):
    id: str
    nazwa: str
    tytul: str
    adres: str


def _pokazany(id_: str) -> Projekt:
    x = rejestr.po_id(id_) if re.fullmatch(r"[a-z0-9-]{1,63}", id_) else None
    if x is None or not x.pokazany or not wersje.istnieje(x):
        raise HTTPException(404, "Tego projektu już nie ma. Napisz do Kamila, co ma zrobić od nowa.")
    return x


@router.get("/ai/projekty/{id_}", dependencies=[Depends(tylko_lokalnie)])
def projekt_okna(id_: str) -> ProjektOkna:
    x = _pokazany(id_)
    (_, tytul), *_ = _projekty([x.id])
    return ProjektOkna(id=x.id, nazwa=x.nazwa, tytul=tytul, adres=bramka.adres(x))


@router.get(SCIEZKA + "/{id_}", dependencies=[Depends(tylko_lokalnie)])
@router.get(SCIEZKA + "/{id_}/{dalej:path}", dependencies=[Depends(tylko_lokalnie)])
def otworz(id_: str, request: Request, dalej: str = "") -> Response:
    """Link z rozmowy, także do podstrony. Bramka sama obudzi program, gdy śpi."""
    try:
        cel = bramka.adres(_pokazany(id_)) + quote(dalej.lstrip("/"), safe="/:@!$&'()*+,;=~")
        cel += f"?{request.url.query}" if request.url.query else ""
    except HTTPException as e:
        return _strona("Nie ma tej strony", "This page is gone", str(e.detail), "Ask Kamil to build it again.", 404)
    if bramka.tylko_safari(request.headers.get("user-agent", "")) and not _zna_adres(urlsplit(cel).hostname or ""):
        return _strona(
            "Otwórz w innej przeglądarce",
            "Open in another browser",
            "Ta wersja Safari nie otwiera stron, które zrobił Kamil. Otwórz ten sam link w Chrome, Edge albo "
            "Firefoksie albo zobacz stronę w oknie OpenKamil.",
            "This version of Safari cannot open pages Kamil made. Open the same link in Chrome, Edge or "
            "Firefox, or view it in the OpenKamil window.",
        )
    return RedirectResponse(cel, 302, headers={"Cache-Control": "no-store"})


def _zna_adres(nazwa: str) -> bool:
    """Chrome, Edge i Firefox same wiedzą, że *.localhost to ten komputer. Safari pyta system, a starszy macOS nie wie."""
    try:
        return bool(socket.getaddrinfo(nazwa, 80, socket.AF_INET))
    except OSError:
        return False


def _strona(tytul: str, tytul_en: str, tekst: str, tekst_en: str, stan: int = 200) -> HTMLResponse:
    def akapit(jezyk: str, t: str, opis: str) -> str:
        return f'<section lang="{jezyk}"><h1>{html.escape(t)}</h1><p>{html.escape(opis)}</p></section>'

    styl = (
        ":root{color-scheme:light dark}body{font:16px/1.5 system-ui,sans-serif;max-width:32rem;margin:18vh auto;"
        "padding:0 1.5rem}h1{font-size:1.3rem;margin:0 0 .4rem}section+section{margin-top:2rem;opacity:.65}"
    )
    return HTMLResponse(
        f'<!doctype html><html lang="pl"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>{html.escape(tytul)}</title><style>{styl}</style>"
        f"{akapit('pl', tytul, tekst)}{akapit('en', tytul_en, tekst_en)}</html>",
        stan,
        {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'", "Cache-Control": "no-store"},
    )


__all__ = ["link_czlowieka", "otworzy_sie", "pokaz", "popraw_adresy", "przycisk", "router", "z_linkami"]
