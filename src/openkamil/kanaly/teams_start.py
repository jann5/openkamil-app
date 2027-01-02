"""Trzy zadania na jedno kliknięcie w Teams: na powitanie i po opisie pracy (pierwsze_zadanie.py).

Jedna karta, a w niej wiersz z przyciskiem „Zrób to” na każde zadanie. Kliknięte traci przycisk, reszta zostaje. Teams
przy kliknięciu nie oddaje treści karty, więc każdy przycisk niesie wszystkie trzy zadania: z nich rysujemy ją od nowa."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from openkamil import pierwsze_zadanie as pz
from openkamil.kanaly import slowa_kart, teams
from openkamil.kanaly.teams_biurko import _wiersz

if TYPE_CHECKING:
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)


def karta(
    osoba: str,
    kogo: str,
    zadania: tuple[pz.Zadanie, ...],
    en: bool,
    powitanie: bool,
    zlecone: tuple[int, ...] | None = (),
) -> dict:
    """`kogo`: imię do powitania. `zlecone` None: propozycje są nieaktualne i żadna nie ma już przycisku."""
    j = slowa_kart.w_jezyku(slowa_kart.Lista(en))
    dane = {"o": osoba, "en": en, "w": powitanie, "z": [[z.nazwa, z.wynik, z.polecenie] for z in zadania]}
    body = [teams._surowy(pz.wstep(kogo, en) if powitanie else j(pz.WSTEP))]
    for i, z in enumerate(zadania):
        # Słowa modelu, więc bez Markdownu.
        tekst = [teams._surowy((z.nazwa, True)), {**teams._surowy(z.wynik), "spacing": "None"}]
        przycisk = None
        if zlecone is not None and i in zlecone:
            tekst.append({**teams._drobny(f"✅ {j(pz.ZLECONE)}"), "spacing": "Small"})
        elif zlecone is not None:
            # Trzy przyciski nazywają się tak samo: czytnik ekranu i dymek mówią, które to zadanie.
            przycisk = teams._wykonaj(j(pz.ZROB), teams.START, {**dane, "n": i})
            przycisk["tooltip"] = f"{j(pz.ZROB)}: {z.nazwa}"
        body.append({**_wiersz(tekst, przycisk), "spacing": "Medium"})
    stopka = teams._drobny(j(pz.STOPKA_POWITANIA if powitanie else pz.STOPKA))
    return teams._karta([*body, {**stopka, "spacing": "Medium"}])


def streszczenie(kogo: str, en: bool, powitanie: bool) -> str:
    """To widać w powiadomieniu i na liście rozmów."""
    return pz.wstep(kogo, en) if powitanie else slowa_kart.w_jezyku(slowa_kart.Lista(en))(pz.WSTEP)


def klik(dane: dict, zespol: str, osoba: str, gdzie: str, nr: str, rozmowa: Rozmowa, kanal: teams.TeamsKanal) -> dict:
    """Kliknięcie w karcie `nr` w rozmowie `gdzie`: karta bez tego przycisku albo komunikat tylko dla klikającego."""
    try:
        czyje, en, powitanie = str(dane["o"]), bool(dane.get("en")), bool(dane.get("w"))
        zadania = tuple(pz.Zadanie(*map(str, z)) for z in dane["z"])
        ktore = int(dane["n"])
        zadanie = zadania[ktore]
    except (KeyError, TypeError, ValueError, IndexError):
        return teams.odpowiedz_tekstem("Tego przycisku już nie obsługuję.")
    if not gdzie:
        return teams.odpowiedz_tekstem("Tego przycisku już nie obsługuję.")
    r = pz.kliknij(rozmowa, zespol, gdzie, osoba, czyje, ktore, zadanie, en)
    if not (r.zlecone or r.zniknij):
        return teams.odpowiedz_tekstem(r.tekst)
    kogo = kanal.zawolaj(czyje)
    nowa = karta(czyje, kogo, zadania, en, powitanie, None if r.zniknij else r.zlecone)

    def zapisz() -> None:
        try:
            kanal.zmien_karte(gdzie, nr, nowa, streszczenie(kogo, en, powitanie))
        except Exception as e:  # noqa: BLE001 (zlecenie już ruszyło; drugi klik i tak niczego nie zdubluje)
            log.warning("przycisk zadania w Teams został: %s", type(e).__name__)

    if nr:  # odpowiedź widzi tylko ten ekran: po powrocie do rozmowy karta ma wyglądać tak samo
        kanal.w_tle(zapisz)
    return teams.odpowiedz_tekstem(r.tekst) if r.tekst else teams.odpowiedz_karta(nowa)
