"""Język, który osoba sama wybrała w ustawieniach. Bez wyboru Kamil poznaje go po jej słowach, tak jak dotąd.

Wybór jest osobny dla każdej osoby w każdym komunikatorze i ma pierwszeństwo w kartach, potwierdzeniach i odpowiedziach."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterable

from sqlalchemy import delete
from sqlalchemy.orm import Session

from openkamil.db import sesja
from openkamil.db.modele import Meta

log = logging.getLogger(__name__)

POLSKI, ANGIELSKI = "pl", "en"


def _klucz(kto: str) -> str:
    return f"jezyk:{hashlib.sha256(kto.encode()).hexdigest()[:40]}"  # klucz w Meta ma najwyżej 64 znaki


def wybrany(kto: str | None) -> bool | None:
    """Czy osoba wybrała angielski. `kto`: „kanał:zespół:osoba”. None: nic nie wybrała."""
    if not kto or kto.count(":") < 2:
        return None
    try:
        with sesja() as s:
            w = s.get(Meta, _klucz(kto))
            return None if w is None else w.wartosc == ANGIELSKI
    except Exception:  # noqa: BLE001  (język nie może zatrzymać pracy: zostaje ten ze słów osoby)
        log.debug("wybrany język", exc_info=True)
        return None


def albo(kto: str | None, ze_slow: Callable[[], bool]) -> bool:
    """Wybrany język, a bez wyboru to, co wynika ze słów osoby."""
    w = wybrany(kto)
    return ze_slow() if w is None else w


def ustaw(kto: str, jezyk: str | None) -> None:
    """None: znowu taki, w jakim osoba pisze."""
    with sesja() as s:
        if jezyk is None:
            s.execute(delete(Meta).where(Meta.klucz == _klucz(kto)))
        else:
            s.merge(Meta(klucz=_klucz(kto), wartosc=jezyk))


def usun_osob(s: Session, osoby: Iterable[str]) -> None:
    s.execute(delete(Meta).where(Meta.klucz.in_([_klucz(kto) for kto in osoby])))


def nota(kto: str | None) -> str:
    """Informacja dla Kamila przy zleceniu tej osoby. Pusta: nic nie wybrała."""
    w = wybrany(kto)
    if w is None:
        return ""
    return (
        f"Osoba, która to zleca, wybrała w ustawieniach język {'angielski' if w else 'polski'}. Odpowiadaj jej w nim, "
        "chyba że w tej wiadomości prosi o inny. Języka treści, które dla niej przygotowujesz, to nie zmienia."
    )
