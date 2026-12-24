"""Nazwy modeli i ich poziom do użytku wewnętrznego.

Człowiek widzi model pod prawdziwą nazwą od dostawcy, z wersją, i poziom myślenia tak, jak nazywa go program (low, high…).
Żadnych ocen ani porad: kto płaci za Claude albo ChatGPT, zna swoje modele. Nowy model pojawia się więc bez zmian tutaj.
"""

import re

_CLAUDE = re.compile(r"claude-([a-z]+)-(\d{1,2})(?:-(\d{1,2}))?(?:-\d{8})?")


def nazwa_modelu(slug: str) -> str:
    """Nazwa modelu, której program nie podaje osobno: „claude-opus-5-6” to „Opus 5.6”, skrót „opus” to „Opus”.
    Reszta zostaje tak, jak podaje ją dostawca."""
    czysty = re.sub(r"\[[^\]]*\]$", "", slug)  # dopisek wariantu, np. „[1m]”
    if m := _CLAUDE.fullmatch(czysty):
        return f"{m[1].capitalize()} {m[2]}" + (f".{m[3]}" if m[3] else "")
    return czysty.capitalize() if re.fullmatch(r"[a-z]+", czysty) else czysty


def rodzina(slug: str | None) -> str | None:
    """Rodzina modelu Claude („opus”) z pełnej nazwy albo ze skrótu."""
    m = _CLAUDE.fullmatch(re.sub(r"\[[^\]]*\]$", "", slug or ""))
    return m[1] if m else slug


# --- poziom modelu i model zalecany -------------------------------------------------------------------------------------
# Najmocniejszy model planu szybko zjada limit subskrypcji, więc bez wyboru Kamil pracuje na modelu zrównoważonym.
# Poziom bierzemy z katalogu (skrót Claude Code, angielski opis Codexa), nie z jednej nazwy, która może zniknąć.
MODEL_PLANU = "plan"  # model wybiera sam program dostawcy (bez --model)

MOCNY, ZROWNOWAZONY, OSZCZEDNY, STARSZY, PLAN = "mocny", "zrownowazony", "oszczedny", "starszy", "plan"

_POZIOM_SKROTU = {"fable": MOCNY, "opus": MOCNY, "sonnet": ZROWNOWAZONY, "haiku": OSZCZEDNY}

_POZIOM_OPISU = {
    "our most capable and intuitive model": MOCNY,
    "fast, go-to model for coding and everyday work": ZROWNOWAZONY,
    "fast and affordable model for easier tasks": OSZCZEDNY,
    "efficient model that excels at visual understanding and computer use": OSZCZEDNY,
    "previous generation model for complex coding and professional work": STARSZY,
    "previous generation model for coding and everyday work": STARSZY,
    "legacy model for coding and everyday work": STARSZY,
    "legacy fast model for simpler tasks": STARSZY,
}


def poziom_skrotu(skrot: str | None) -> str | None:
    return _POZIOM_SKROTU.get((skrot or "").lower())


def poziom_opisu(opis: str | None) -> str | None:
    """Poziom modelu Codexa z angielskiego opisu katalogu; nieznany opis: None."""
    if not opis:
        return None
    return _POZIOM_OPISU.get(opis.strip().rstrip(".").strip().lower())


def zalecany(modele: list[dict]) -> dict | None:
    """Model na co dzień: zrównoważony, nie najmocniejszy z planu. Bez znanego zrównoważonego: pierwszy nieznany poza
    pierwszym w katalogu (pierwszy to najmocniejszy albo „z planu”), potem oszczędny, a na końcu pierwszy z katalogu."""
    if not modele:
        return None
    for m in modele:
        if m.get("poziom") == ZROWNOWAZONY:
            return m
    for m in modele[1:]:
        if m.get("poziom") is None:
            return m
    for m in modele:
        if m.get("poziom") == OSZCZEDNY:
            return m
    return modele[0]


def wysilek_zalecany(model: dict | None) -> str | None:
    """Poziom medium, gdy model go ma; inaczej domyślny modelu."""
    if not model:
        return None
    ids = [w.get("id") for w in model.get("wysilki") or []]
    if "medium" in ids:
        return "medium"
    d = model.get("domyslny_wysilek")
    return d if d in ids else None


def oznacz(modele: list[dict], uzyte: dict[str, str] | None = None) -> list[dict]:
    """Katalog z flagą `zalecany` przy modelu domyślnym (kopie wpisów, katalog w pamięci zostaje bez zmian). `uzyte`: jaki
    model program naprawdę uruchomił pod skrótem; wtedy skrót ma na ekranie jego nazwę."""
    z, uzyte = zalecany(modele), uzyte or {}
    return [
        {
            **m,
            "nazwa": nazwa_modelu(uzyte[m["slug"]]) if m.get("slug") in uzyte else m.get("nazwa"),
            "poziom": m.get("poziom"),
            "zalecany": m is z,
            "zapisany": bool(m.get("zapisany")),
        }
        for m in modele
    ]
