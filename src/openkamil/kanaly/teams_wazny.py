"""Karta „Ważny mail” w Teams (wazny_mail.py)."""

from __future__ import annotations

from dataclasses import asdict

from openkamil import wazny_mail as wm
from openkamil.kanaly import slowa_kart, teams
from openkamil.rozmowa.model import Miejsce
from openkamil.rozmowa.obsluga import Rozmowa


def karta(m: wm.Mail, wynik: str = "") -> dict:
    """`wynik`: co stoi na karcie po kliknięciu, zamiast przycisków. Tekst z maila idzie bez Markdownu."""
    j = slowa_kart.w_jezyku(slowa_kart.Lista(m.en))
    body = [
        teams._naglowek(f"✉️ **{j(wm.TYTUL)}**"),
        teams._surowy((m.od, True), f": {m.temat}"),
        teams._surowy(m.zdanie),
        teams._drobny(j(wynik or wm.STOPKA)),
    ]
    if wynik:
        return teams._karta(body)
    dane = asdict(m)
    return teams._karta(
        body,
        [
            teams._wykonaj(j(wm.PRZYGOTUJ), teams.WAZNY, {**dane, "co": wm.ODPOWIEDZ}, "positive"),
            teams._wykonaj(j(wm.POMIN_NAPIS), teams.WAZNY, {**dane, "co": wm.POMIN}),
        ],
    )


def klik(dane: dict, zespol: str, osoba: str, gdzie: str, nr: str, rozmowa: Rozmowa) -> dict:
    """Kliknięcie w karcie `nr` w rozmowie `gdzie`: nowa karta albo komunikat tylko dla klikającego."""
    m = wm.z_przycisku(dane)
    if m is None or not gdzie or not nr:
        return teams.odpowiedz_tekstem("Tego przycisku już nie obsługuję.")
    r = wm.kliknij(rozmowa, Miejsce(teams.KANAL, zespol, gdzie, nr), osoba, m, str(dane.get("co") or ""))
    return teams.odpowiedz_karta(karta(m, r.tekst)) if r.ok or r.zniknij else teams.odpowiedz_tekstem(r.tekst)
