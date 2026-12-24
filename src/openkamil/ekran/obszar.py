"""Gdzie na ekranie stawiać okienka Kamila (znacznik nagrywania, prośba o zgodę, status pracy).

Domyślnie cały główny ekran. OPENKAMIL_EKRAN_OBSZAR="x,y,szer,wys" (punkty, od lewego górnego rogu) zawęża je do
części ekranu, np. gdy nagrywamy film tylko z tego fragmentu.
"""

from __future__ import annotations

import os


def obszar(szer_ekranu: float, wys_ekranu: float) -> tuple[float, float, float, float]:
    v = os.environ.get("OPENKAMIL_EKRAN_OBSZAR", "")
    try:
        x, y, s, w = (float(c) for c in v.split(","))
        if s > 0 and w > 0:
            return x, y, s, w
    except ValueError:
        pass
    return 0.0, 0.0, szer_ekranu, wys_ekranu


def ramka_cocoa(ekran, sz: float, wy: float, *, gdzie: str, odstep: float = 40) -> tuple[float, float]:  # noqa: ANN001
    """Lewy dolny róg okna (układ Cocoa) dla położenia „gora” (środek u góry) albo „prawo” (prawy górny róg)."""
    x0, y0, s, w = obszar(ekran.size.width, ekran.size.height)
    x = x0 + (s - sz) / 2 if gdzie == "gora" else x0 + s - sz - 20
    y_gora = y0 + odstep  # od góry ekranu
    return x, ekran.size.height - y_gora - wy
