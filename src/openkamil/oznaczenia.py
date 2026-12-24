"""Kolory, którymi Kamil zaznacza miejsca w pliku: słowo od człowieka na kolor, wspólnie dla Worda, Excela, PDF i slajdów."""

import colorsys
import re

from openkamil.pamiec import BladPamieci

AUTOR = "Kamil"
# Jasne odcienie: czarny tekst zostaje na nich czytelny.
KOLORY = {
    "żółty": "FFFF00",
    "zielony": "92D050",
    "czerwony": "FF7C80",
    "pomarańczowy": "FFC000",
    "niebieski": "9DC3E6",
    "różowy": "FF99CC",
    "fioletowy": "B1A0C7",
    "turkusowy": "92CDDC",
    "szary": "D9D9D9",
}
BEZ = {"brak", "bez", "bez koloru", "usuń", "zdejmij", "biały"}


def kolor(tekst: object) -> str | None:
    """RRGGBB; None: zdejmij kolor."""
    t = str(tekst or "").strip().casefold()
    if t in BEZ:
        return None
    if re.fullmatch(r"#?[0-9a-f]{6}", t):
        return t.lstrip("#").upper()
    rdzen = re.sub(r"^(jasno|ciemno|na )", "", t)[:4]
    if rdzen and (nazwa := next((n for n in KOLORY if n.startswith(rdzen)), None)):
        return KOLORY[nazwa]
    raise BladPamieci(f"kolor: {', '.join(KOLORY)}, zapis RRGGBB albo „brak”, żeby zdjąć kolor; nie „{tekst}”")


def nazwa(rgb: str | None) -> str:
    return "bez koloru" if rgb is None else next((n for n, k in KOLORY.items() if k == rgb), f"#{rgb}")


def nazwa_koloru(rgb: str) -> str:
    """Kolor słowem, jakiego użyje człowiek; pusty: biały albo nieczytelny zapis."""
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", rgb):
        return ""
    h, jasnosc, nasycenie = colorsys.rgb_to_hls(*(int(rgb[i : i + 2], 16) / 255 for i in (0, 2, 4)))
    if jasnosc > 0.98:
        return ""
    if nasycenie < 0.12 or jasnosc < 0.06:
        return "czarny" if jasnosc < 0.15 else "jasnoszary" if jasnosc > 0.8 else "szary"
    h *= 360
    if h < 40 and h >= 15 and jasnosc < 0.4:
        return "brązowy"
    if h < 15 or h >= 345:
        nazwa = "czerwony"
    elif h < 40 or (h < 47 and jasnosc < 0.6):
        nazwa = "pomarańczowy"
    else:
        progi = ((68, "żółty"), (165, "zielony"), (195, "turkusowy"), (255, "niebieski"), (290, "fioletowy"))
        nazwa = next((n for do, n in progi if h < do), "różowy")
    return ("jasno" if jasnosc > 0.75 else "ciemno" if jasnosc < 0.25 else "") + nazwa
