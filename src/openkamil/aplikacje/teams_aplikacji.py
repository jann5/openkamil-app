"""Karta „Aplikacje Kamila” w Teams: każda podłączona aplikacja z przyciskami Sprawdź i Odłącz.

Ta sama zasada co w Slacku (`slack_aplikacji`): przycisk to decyzja człowieka i działa bez modelu AI, a kod sprawdza,
kto kliknął. Odłącz najpierw rozwija pytanie (Action.ShowCard), dopiero drugi przycisk odłącza. Test łączy się z
serwerem aplikacji, więc gdy trwa dłużej, niż Teams czeka na odpowiedź, wynik dochodzi edycją karty.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from openkamil.aplikacje import rdzen
from openkamil.aplikacje.slack_aplikacji import (
    NIE_TWOJA,
    stan_po_ludzku,
    stopka,
    tekst_listy,
    widoczne,
    widzi_zespol,
    zmien,
)
from openkamil.kanaly import teams
from openkamil.kanaly.slowa_kart import Lista, w_jezyku
from openkamil.wiedza.mcp import BladWiedzy

log = logging.getLogger(__name__)

CZASOWNIK = teams.APLIKACJA
TESTUJ, ODLACZ = "testuj", "odlacz"
NA_KARCIE = 20  # Teams przyjmuje ok. 28 KB na kartę


def _przyciski(w: dict, en: bool = False) -> dict:
    j, dane = w_jezyku(Lista(en)), {"id": w["id"], **teams.jezyk_przycisku(en)}
    pytanie = teams._karta(
        [teams._surowy(j("Kamil przestanie korzystać z {}; logowanie i klucz zostaną usunięte.", w["nazwa"])[:300])],
        [teams._wykonaj(j("Odłącz na dobre"), CZASOWNIK, {**dane, "akcja": ODLACZ}, "destructive")],
    )["content"]
    return {
        "type": "ActionSet",
        "actions": [
            teams._wykonaj(j("Sprawdź"), CZASOWNIK, {**dane, "akcja": TESTUJ}),
            {"type": "Action.ShowCard", "title": j("Odłącz"), "card": pytanie},
        ],
    }


def karta(aplikacje: list[dict], uwaga: str | None = None, en: bool = False) -> dict:
    """Nazwy i komunikaty pochodzą od serwerów aplikacji, więc idą jako zwykły tekst (bez Markdownu)."""
    j = w_jezyku(Lista(en))
    body: list[dict] = []
    if uwaga:
        body.append(teams._surowy((uwaga[:600], True)))
    body.append(teams._naglowek(f"**{j('Aplikacje Kamila')}**" if aplikacje else j("Nie ma podłączonych aplikacji.")))
    for w in aplikacje[:NA_KARCIE]:
        body.append(
            {
                "type": "Container",
                "separator": True,
                "items": [
                    teams._surowy((str(w["nazwa"])[:200], True), widzi_zespol(w, en)),
                    teams._surowy(stan_po_ludzku(w, en)[:600], maly=True),
                    _przyciski(w, en),
                ],
            }
        )
    body.append(teams._drobny(" ".join(stopka(aplikacje, NA_KARCIE, en))))
    return teams._karta(body)


def streszczenie(aplikacje: list[dict], en: bool = False) -> str:
    return tekst_listy(aplikacje, en)


def _zrob(akcja: str, r: dict, kto: str, en: bool) -> str | None:
    j = w_jezyku(Lista(en))
    try:
        return zmien(akcja == ODLACZ, r, kto, en)
    except BladWiedzy as e:
        return j("Nie udało się: {}", j(str(e)))
    except Exception:
        log.exception("karta aplikacji w Teams: %s", akcja)
        return j(
            "Nie udało się przez usterkę Kamila. Spróbuj jeszcze raz albo zajrzyj do Ustawienia → Aplikacje i poczta."
        )


def klik(dane: dict, kto: str, dokoncz: Callable[[dict, str], None]) -> dict:
    """Kliknięcie w karcie (invoke). Zwraca odpowiedź dla Teams; `dokoncz(karta, streszczenie)` zmienia kartę, gdy
    wynik jest dopiero po odpowiedzi."""
    akcja, id_, en = str(dane.get("akcja") or ""), str(dane.get("id") or ""), bool(dane.get("en"))
    if akcja not in (TESTUJ, ODLACZ):
        return teams.odpowiedz_tekstem("Tego przycisku już nie obsługuję.")
    r = rdzen.rekord(id_) if id_ else None
    if r is None:
        return teams.odpowiedz_tekstem(NIE_TWOJA)
    wynik: list[str | None] = []
    blokada, spoznione = threading.Lock(), threading.Event()

    def praca() -> None:
        zdanie = _zrob(akcja, r, kto, en)
        with blokada:
            wynik.append(zdanie)
            po_czasie = spoznione.is_set()
        if po_czasie and zdanie is not None:
            lista = widoczne(kto)
            try:
                dokoncz(karta(lista, zdanie, en), tekst_listy(lista, en))
            except Exception:  # noqa: BLE001  (działanie już się wykonało; nieodświeżona karta to drobiazg)
                log.warning("karta aplikacji w Teams: nie odświeżyłem", exc_info=True)

    t = threading.Thread(target=praca, name="teams-aplikacja", daemon=True)
    t.start()
    t.join(teams.CZAS_ODPOWIEDZI_S)
    with blokada:
        if not wynik:
            spoznione.set()
            return teams.odpowiedz_tekstem("Sprawdzam, to chwilę potrwa. Wynik pokażę na tej karcie.")
    if wynik[0] is None:
        return teams.odpowiedz_tekstem(NIE_TWOJA)
    return teams.odpowiedz_karta(karta(widoczne(kto), wynik[0], en))
