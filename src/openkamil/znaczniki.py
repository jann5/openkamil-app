"""Znaczniki przy wpisach pamięci i umiejętnościach: „przypięty” i „wyłączona”. Stoją w tabeli Meta, więc sam wpis, jego
wersje i cofanie zostają bez zmian.

Baza może nadać numer usuniętego wpisu nowemu, dlatego znacznik ma też odcisk wpisu: cudzy numer niczego nie przejmie."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from sqlalchemy import select

PRZYPIETY, WYLACZONA = "przypiety_fakt", "wylaczona_umiejetnosc"


def odcisk(*pola: object) -> str:
    t = "\n".join(
        (p if p.tzinfo else p.replace(tzinfo=UTC)).astimezone(UTC).isoformat() if isinstance(p, datetime) else str(p)
        for p in pola
    )
    return hashlib.sha256(t.encode()).hexdigest()[:32]


def zaznaczone(s, rodzaj: str) -> dict[int, str]:  # noqa: ANN001
    """{numer wpisu: jego odcisk}"""
    from openkamil.db.modele import Meta

    q = select(Meta.klucz, Meta.wartosc).where(Meta.klucz.startswith(f"{rodzaj}:", autoescape=True))
    return {int(k.partition(":")[2]): w for k, w in s.execute(q)}


def ustaw(s, rodzaj: str, id_: int, slad: str) -> None:  # noqa: ANN001
    from openkamil.db.modele import Meta

    s.merge(Meta(klucz=f"{rodzaj}:{id_}", wartosc=slad))


def zdejmij(s, rodzaj: str, id_: int) -> None:  # noqa: ANN001
    from openkamil.db.modele import Meta

    if (m := s.get(Meta, f"{rodzaj}:{id_}")) is not None:
        s.delete(m)
