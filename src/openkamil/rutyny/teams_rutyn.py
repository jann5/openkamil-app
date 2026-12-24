"""Karta „Twoje stałe zadania” w Teams: każda rutyna z przyciskami Wstrzymaj albo Wznów i Usuń.

Ta sama zasada co w Slacku (`slack_rutyn`): przycisk to decyzja człowieka, działa bez modelu AI, a rutynę zmienia
tylko jej właściciel. Inni klikający dostają komunikat widoczny tylko dla nich, karta zostaje bez zmian.
Usuń najpierw rozwija pytanie „Usunąć na dobre?” (Action.ShowCard), dopiero drugi przycisk usuwa.
"""

from __future__ import annotations

from openkamil import rutyny
from openkamil.kanaly import teams
from openkamil.kanaly.slowa_kart import Lista, w_jezyku
from openkamil.rutyny.slack_rutyn import NIE_TWOJA, opis, po_zmianie, stopka, tekst_listy

CZASOWNIK = teams.RUTYNA
WSTRZYMAJ, WZNOW, USUN = "wstrzymaj", "wznow", "usun"
NA_KARCIE = 20  # Teams przyjmuje ok. 28 KB na kartę; 20 rutyn mieści się z zapasem
_ZMIANY = {
    WSTRZYMAJ: (rutyny.wstrzymaj, "Wstrzymałem „{}”."),
    WZNOW: (rutyny.wznow, "Wznowiłem „{}”."),
    USUN: (rutyny.usun, "Usunąłem „{}”."),
}


def _przyciski(w: dict, en: bool = False) -> dict:
    j, dane = w_jezyku(Lista(en)), {"id": w["id"], **teams.jezyk_przycisku(en)}
    przelacz = (
        teams._wykonaj(j("Wstrzymaj"), CZASOWNIK, {**dane, "akcja": WSTRZYMAJ})
        if w["aktywna"]
        else teams._wykonaj(j("Wznów"), CZASOWNIK, {**dane, "akcja": WZNOW}, "positive")
    )
    pytanie = teams._karta(
        [teams._surowy(j("„{}” zniknie na dobre, razem ze zgodą na wysyłkę.", w["nazwa"])[:300])],
        [teams._wykonaj(j("Usuń na dobre"), CZASOWNIK, {**dane, "akcja": USUN}, "destructive")],
    )["content"]
    usun = {"type": "Action.ShowCard", "title": j("Usuń"), "card": pytanie}
    return {"type": "ActionSet", "actions": [przelacz, usun]}


def karta(moje: list[dict], uwaga: str | None = None, en: bool = False) -> dict:
    """Adaptive Card z listą. Nazwy i warunki pisał człowiek albo model, więc idą jako zwykły tekst (bez Markdownu)."""
    j = w_jezyku(Lista(en))
    body: list[dict] = []
    if uwaga:
        body.append(teams._surowy((uwaga, True)))
    body.append(
        teams._naglowek(f"**{j('Twoje stałe zadania')}**" if moje else j("Nie masz już żadnych stałych zadań."))
    )
    for w in moje[:NA_KARCIE]:
        body.append(
            {
                "type": "Container",
                "separator": True,
                "items": [
                    teams._surowy((str(w["nazwa"])[:300], True)),
                    teams._surowy(opis(w, en)[:600], maly=True),
                    _przyciski(w, en),
                ],
            }
        )
    body.append(teams._drobny(" ".join(stopka(moje, NA_KARCIE, en))))
    return teams._karta(body)


def klik(dane: dict, kto: str) -> dict:
    """Kliknięcie w karcie (invoke). Zwraca odpowiedź dla Teams: nowa karta albo komunikat tylko dla klikającego."""
    try:
        id_ = int(dane.get("id"))
    except (TypeError, ValueError):
        return teams.odpowiedz_tekstem(NIE_TWOJA)
    akcja = str(dane.get("akcja") or "")
    if akcja not in _ZMIANY:
        return teams.odpowiedz_tekstem("Tego przycisku już nie obsługuję.")
    przed = rutyny.jedna(id_)
    zmien, zdanie = _ZMIANY[akcja]
    zdjete: list = []
    try:
        if przed is None or not zmien(id_, kto, *([zdjete] if akcja == USUN else [])):
            return teams.odpowiedz_tekstem(NIE_TWOJA)
    except ValueError as e:  # np. „Wznów” przy zadaniu, którego termin już minął
        return teams.odpowiedz_tekstem(f"Nie udało się: {e}.")
    jezyk = Lista(bool(dane.get("en")))  # karta zostaje w swoim języku
    uwaga = w_jezyku(jezyk)(*po_zmianie(zdanie, przed["nazwa"], zdjete))
    return teams.odpowiedz_karta(karta(rutyny.lista(kto), uwaga, jezyk.en))


def streszczenie(moje: list[dict], en: bool = False) -> str:
    return tekst_listy(moje, en)
