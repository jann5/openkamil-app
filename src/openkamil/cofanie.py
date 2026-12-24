"""„Cofnij” po usunięciu stałego zadania albo umiejętności.

Usunięcie jest prawdziwe od razu: zadanie nie rusza, umiejętności Kamil już nie zna. Na godzinę zostaje migawka, z której
„Cofnij” odtwarza to samo, pod tym samym numerem, gdy jest wolny. Migawki leżą w „wyzwalacze”, więc usuwa je też „Usuń
moje dane”. Zgód na wysyłanie migawka nie przywraca: po powrocie Kamil pyta o nie od nowa.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from time import time
from typing import Any

from openkamil.config import ustawienia

log = logging.getLogger(__name__)
WAZNE_S = 3600
_ZNAK = re.compile(r"[0-9a-f]{32}")


def _korzen() -> Path:
    return ustawienia().katalog_danych / "wyzwalacze" / "cofnij"


def _zapisz(x: Any) -> Any:
    if isinstance(x, datetime):
        return {"$czas": x.isoformat()}
    if isinstance(x, bytes):
        return {"$bajty": base64.b64encode(x).decode()}
    raise TypeError(type(x))


def _odczytaj(d: dict) -> Any:
    if "$czas" in d:
        return datetime.fromisoformat(d["$czas"])
    return base64.b64decode(d["$bajty"]) if "$bajty" in d else d


def wiersz(w: Any) -> dict[str, Any]:
    """Wszystkie kolumny wiersza bazy, żeby nowa kolumna nie wymagała zmiany tutaj."""
    return {k.key: getattr(w, k.key) for k in w.__mapper__.column_attrs}


def _dowiaz(skad: str, dokad: str) -> str:
    """Bez drugiej kopii na dysku: pliki zadań są podmieniane, a nie zmieniane w miejscu."""
    try:
        os.link(skad, dokad)
    except OSError:
        shutil.copyfile(skad, dokad)
    return dokad


def odloz(rodzaj: str, dane: dict[str, Any], pliki: dict[str, Path] | None = None) -> str | None:
    """Migawka przed usunięciem; `pliki`: nazwa w migawce -> plik albo folder. Zwraca znak dla „Cofnij”. None, gdy nie
    ma jej gdzie zapisać: usunięcie i tak się uda, tylko bez „Cofnij”."""
    sprzatnij()
    znak = secrets.token_hex(16)
    cel = _korzen() / znak
    try:
        cel.mkdir(parents=True)
        for nazwa, p in (pliki or {}).items():
            if p.is_dir():
                shutil.copytree(p, cel / nazwa, copy_function=_dowiaz)
            elif p.is_file():
                _dowiaz(str(p), str(cel / nazwa))
        tresc = json.dumps({"rodzaj": rodzaj, **dane}, ensure_ascii=False, default=_zapisz)
        (cel / "dane.json").write_text(tresc, "utf-8")
    except (OSError, shutil.Error):
        log.warning("migawka do cofnięcia (%s)", rodzaj, exc_info=True)
        shutil.rmtree(cel, ignore_errors=True)
        return None
    return znak


def wez(rodzaj: str, znak: str) -> tuple[dict[str, Any], Path] | None:
    """Dane migawki i jej folder. None: minęła godzina, już użyta albo nie ta."""
    sprzatnij()
    if not _ZNAK.fullmatch(znak):
        return None
    try:
        dane = json.loads((_korzen() / znak / "dane.json").read_text("utf-8"), object_hook=_odczytaj)
    except (OSError, ValueError):
        return None
    return (dane, _korzen() / znak) if dane.get("rodzaj") == rodzaj else None


def zapomnij(znak: str | None) -> None:
    if znak and _ZNAK.fullmatch(znak):
        shutil.rmtree(_korzen() / znak, ignore_errors=True)


def sprzatnij() -> None:
    """Po godzinie po usuniętym nie zostaje nic."""
    if not _korzen().is_dir():
        return
    for p in _korzen().iterdir():
        try:
            if time() - p.stat().st_mtime > WAZNE_S:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            continue
