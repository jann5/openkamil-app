"""„Chcę to widzieć na bieżąco” bez godziny: słowa, które wystarczą, żeby pilnować pliku.

Panel liczy się z listy, a lista z arkusza na dysku. Osoba prosi wtedy o świeże dane, nie o wiadomość o stałej porze,
więc pytanie „o której?” nic jej nie daje. Samo sprawdzanie pliku robi kod, a model rusza dopiero po zmianie."""

import re

# Tekst bez ogonków i małymi literami.
_SLOWA = re.compile(
    r"\b(?:na biezaco|na zywo|(?:zawsze|ciagle|stale) (?:aktualn\w+|swiez\w+|widz\w+)|sam\w* sie (?:odswiez|aktualiz)\w*|"
    r"(?:odswiez|aktualizuj)\w* sie sam\w*|"
    r"live|real[- ]?time|up[- ]to[- ]date|always (?:see|current|fresh)|keep (?:it|this|them) (?:current|fresh|updated)|"
    r"(?:refresh|update)s? (?:itself|automatically|on its own)|"
    # Prośba o sam ekran to też prośba o świeże dane: nikt nie chce panelu, który stoi.
    r"chc\w* (?:\w+ )?widziec|podglad\w*|zerka\w*|want to see|ekran\w*|panel\w*|tablic\w*|pulpit\w*|dashboard\w*|screen|"
    # Polskie „gdy” i „daj znać” zna już samo stałe zadanie, tu są angielskie.
    r"let (?:me|us) know|notify|alert (?:me|us)|as soon as|when(?:ever)?|every time|keep an eye|watch|monitor)\b"
)


def prosi(tekst: str) -> bool:
    return bool(_SLOWA.search(tekst))
