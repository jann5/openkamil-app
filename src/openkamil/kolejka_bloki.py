"""Żadna wiadomość „Kamil pracuje…” nie zostaje po skończonej pracy.

Zwykle zamyka ją sama praca. Zostaje, gdy program zniknął w jej trakcie (zlecenie przerwane, którego nie wznawiamy) albo
gdy ostatnia zmiana nie wyszła (brak łącza, limit komunikatora). Kolejka zna jej numer, więc ją domyka: kasuje pustą,
a w pozostałych zostawia zrobione kroki, bez licznika i „Zatrzymaj”.
"""

import json
import logging
import time
from datetime import timedelta
from typing import TYPE_CHECKING

from sqlalchemy import or_, select

from openkamil.db import sesja
from openkamil.db.modele import ZlecenieWKolejce as Z
from openkamil.rozmowa.postep import Postep, Stan

if TYPE_CHECKING:
    from openkamil.kolejka import KolejkaZlecen

log = logging.getLogger(__name__)

NAJDLUZEJ = timedelta(days=3)  # potem już nie próbujemy (komunikator odłączony, wątek usunięty)
NA_RAZ = 5  # zmiany idą przez sieć w wątku dyspozytora: po trochu
PIERWSZY_ODSTEP = 30.0
NAJWIEKSZY_ODSTEP = 3600.0


def pilnuj(k: "KolejkaZlecen", proby: dict[int, tuple[float, float]]) -> None:
    """`proby`: numer zlecenia -> (kiedy następna, odstęp) po nieudanej próbie."""
    from openkamil import kolejka

    skonczone = (kolejka.GOTOWE, kolejka.BLAD, kolejka.ZATRZYMANE, kolejka.PRZERWANE)
    od = kolejka._teraz() - NAJDLUZEJ
    with sesja() as s:
        wiersze = s.scalars(
            select(Z).where(
                Z.stan.in_(skonczone),
                Z.dane.contains('"zywa": true'),
                or_(Z.zakonczono.is_(None), Z.zakonczono > od),
            )
        ).all()
        do_zamkniecia = [
            (w.id, w.stan, w.kanal, kolejka.odczytaj(w)[0], json.loads(w.dane).get(kolejka.POSTEP) or {})
            for w in wiersze
        ]
    zrobione = 0
    for id_, stan, kanal, zl, zapis in do_zamkniecia:
        kiedy, odstep = proby.get(id_, (0.0, PIERWSZY_ODSTEP))
        rozmowa = k._kanaly.get(kanal)
        with k._lock:
            zajete = id_ in k._w_toku
        if not zapis.get("zywa") or zajete or rozmowa is None or time.monotonic() < kiedy:
            continue
        if _zamknij(rozmowa.kanal, id_, stan == kolejka.GOTOWE, zl, zapis):
            proby.pop(id_, None)
        else:
            proby[id_] = (time.monotonic() + odstep, min(odstep * 2, NAJWIEKSZY_ODSTEP))
        zrobione += 1
        if zrobione == NA_RAZ:
            return


def _zamknij(kanal, id_: int, gotowe: bool, zl, zapis: dict) -> bool:
    from openkamil import kolejka

    zapisane: list[dict] = []

    def utrwal(nowy: dict) -> None:
        zapisane.append(nowy)
        kolejka.zapisz_postep(id_, nowy)

    p = Postep(kanal, zl.miejsce, utrwal=utrwal)
    if not p.zywa:
        return True
    p.nr, p.linie = zapis["nr"], list(zapis.get("linie") or [])
    p.przedtem = zapis.get("s") or 0
    p.en = kolejka.zleca_po_angielsku(zl)
    koniec = zapis.get("koniec")  # praca zdążyła powiedzieć, jak się skończyła, tylko zmiana nie wyszła
    p.stan = Stan(koniec) if koniec else Stan.ODPOWIEDZ if gotowe else Stan.PRZERWANE
    p.dogon()
    return bool(zapisane) and not zapisane[-1].get("zywa")
