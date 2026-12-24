"""Język osoby w Teams z samej aktywności, zanim Kamil pozna ją lepiej (pierwsza wiadomość po połączeniu, powitanie).

Kolejność: „Connect KOD” albo „Połącz KOD” ze strony łączenia, potem własne słowa osoby, na końcu język i strefa jej
Teams. Te same zasady ma centrala (deploy/przekaznik/odpowiedzi.js), która odpisuje, gdy ten komputer jest wyłączony.
"""

from __future__ import annotations

import re

from openkamil import jezyk

_KOD = re.compile(r"\b(connect|połącz|polacz)\s*:?\s*[a-z0-9]{4}-?[a-z0-9]{4}\b", re.I)
_ZNACZNIKI = re.compile(r"<at[^>]*>.*?</at>|<[^>]+>|https?://\S+", re.I | re.S)
_STREFY_POLSKI = ("Europe/Warsaw", "Poland")


def z_aktywnosci(a: dict) -> bool | None:
    """True: angielski, False: polski, None: nic go nie zdradza (np. angielskie Teams u osoby w Polsce)."""
    tekst = _ZNACZNIKI.sub(" ", str(a.get("text") or ""))
    if kod := _KOD.search(tekst):
        return kod[1].lower() == "connect"
    if (en := jezyk.zdradza(tekst)) is not None:
        return en
    info = next((e for e in a.get("entities") or [] if isinstance(e, dict) and e.get("type") == "clientInfo"), {})
    locale = str(a.get("locale") or info.get("locale") or "").lower()
    if locale.startswith("pl"):
        return False
    strefa = str(a.get("localTimezone") or info.get("timezone") or "")
    return True if locale and strefa not in _STREFY_POLSKI else None
