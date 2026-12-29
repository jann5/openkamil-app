"""Polecenia, które pisze OpenKamil, a nie człowiek: „Popraw” z poprzednim szkicem, wznowienie po „Gotowe”.

Okno aplikacji i telefon dostają taki tekst i odsyłają go jak zwykłe zlecenie. Kamil ma go przeczytać w całości, ale
zgodą może być tylko to, co człowiek w nim sam wpisał: szkic bywa ułożony z cudzego maila. Ten moduł pamięta, które
słowa w poleceniu są jego. Po restarcie pamięć jest pusta: polecenie poznajemy wtedy po stałym zdaniu i nie liczymy
z niego nic (człowiek dostaje zwykłą kartę)."""

import re
import threading
from collections import OrderedDict

MAX_POLECEN = 300
_polecenia: OrderedDict[str, str] = OrderedDict()
_propozycje: OrderedDict[str, None] = OrderedDict()
_blokada = threading.Lock()
_STALE_ZDANIA = re.compile(
    r"Popraw szkic „.*?” według mojej uwagi i przygotuj nowy szkic|Człowiek kliknął „Gotowe”: |"
    r"Człowiek odpowiedział na Twoje pytania z karty:|Dane z Twojego formularza:|"
    r"Dane z formularza „[^\n]*”:\n|Details from the form “[^\n]*”:\n|\[OpenKamil: Kamil osoby |"
    r"Człowiek pokazał Ci w przeglądarce, jak robi zadanie",
    re.S,
)


def zapamietaj(polecenie: str, slowa: str) -> str:
    """Polecenie dla okna albo telefonu; `slowa` to jedyna jego część, którą napisał człowiek."""
    with _blokada:
        _polecenia[polecenie] = slowa
        _polecenia.move_to_end(polecenie)
        while len(_polecenia) > MAX_POLECEN:
            _polecenia.popitem(last=False)
    return polecenie


def zaproponuj(tekst: str) -> str:
    """Podpowiedź ułożona przez model: człowiek może ją wysłać jednym kliknięciem, ale to nie są jego słowa."""
    with _blokada:
        _propozycje[tekst] = None
        _propozycje.move_to_end(tekst)
        while len(_propozycje) > MAX_POLECEN:
            _propozycje.popitem(last=False)
    return tekst


def propozycja(tekst: str) -> str:
    """Podpowiedź, od której zaczyna się to zlecenie z okna albo telefonu (okno dopisuje czasem wybrane narzędzia pod
    spodem). "" gdy to zwykła wiadomość; ta sama podpowiedź w środku wklejonego tekstu się nie liczy."""
    with _blokada:
        return next((t for t in _propozycje if tekst == t or tekst.startswith(f"{t}\n")), "")


def slowa_czlowieka(tekst: str | None) -> str:
    """Co w zleceniu z okna albo telefonu napisał człowiek: całość, a z polecenia OpenKamila tylko jego słowa.
    Podpowiedź, którą kliknął, odpada, a to, co do niej dopisał, zostaje."""
    from openkamil.rozmowa import przytoczone  # tu, bo pakiet rozmowa sam korzysta z poleceń

    t = tekst or ""
    with _blokada:
        for polecenie, slowa in reversed(_polecenia.items()):
            if polecenie in t:  # okno dopisuje czasem wybrane narzędzia pod spodem
                return slowa
        for propozycja in _propozycje:
            if propozycja in t:
                t = t.replace(propozycja, "").strip()
    return "" if _STALE_ZDANIA.search(t) else przytoczone.bez(t)
