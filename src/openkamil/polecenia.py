"""Polecenia, które pisze OpenKamil, a nie człowiek: „Popraw” z poprzednim szkicem, wznowienie po „Gotowe”.

Okno aplikacji i telefon dostają taki tekst i odsyłają go jak zwykłe zlecenie. Kamil ma go przeczytać w całości, ale
zgodą może być tylko to, co człowiek w nim sam wpisał: szkic bywa ułożony z cudzego maila. Ten moduł pamięta, które
słowa w poleceniu są jego, ale tylko do końca programu i tylko w najnowszych poleceniach. Nieznane polecenie poznajemy
po stałym zdaniu i nie liczymy z niego nic (człowiek dostaje zwykłą kartę). Trwały znak przy wiadomości, z którego
korzysta okno i telefon, prowadzi `slowa_rozmow`; wołaj je zamiast tego modułu wszędzie, gdzie znasz rozmowę."""

import re
import threading
from collections import OrderedDict
from collections.abc import Iterable

MAX_POLECEN = 300
_polecenia: OrderedDict[str, str] = OrderedDict()
_propozycje: OrderedDict[str, None] = OrderedDict()
_blokada = threading.Lock()
_STALE_ZDANIA = re.compile(
    r"Popraw szkic „.*?” według mojej uwagi i przygotuj nowy szkic|Człowiek kliknął „Gotowe”: |Człowiek zalogował się z telefonu: |"
    r"Człowiek odpowiedział na Twoje pytania z karty:|Dane z Twojego formularza:|"
    r"Dane z formularza „[^\n]*”:\n|Details from the form “[^\n]*”:\n|"
    r"Człowiek pokazał Ci w przeglądarce, jak robi zadanie|"
    # „Dokończ” i „Wznów” pod przerwaną pracą (web: aplikacja.watek). Poprzednie zlecenie stoi w historii ze swoim znakiem.
    r"\A\s*(?:Dokończ poprzednie zlecenie z tej rozmowy\. Praca została przerwana|"
    r"Wróć do poprzedniego zlecenia z tej rozmowy i zrób je do końca\.|"
    r"Finish the previous task from this conversation\. The work was interrupted|"
    r"Go back to the previous task from this conversation and finish it\.)",
    re.S,
)
_NOTA = re.compile(r"\s*\[OpenKamil: .*\Z", re.S)  # dopisek programu pod słowami osoby, zawsze na końcu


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


def _wzor(propozycja: str) -> re.Pattern[str] | None:
    """Ta sama podpowiedź także po zmianie wielkości liter, odstępów i znaków między słowami."""
    wyrazy = re.findall(r"\w+", propozycja)
    return re.compile(rf"(?<!\w){r'\W+'.join(map(re.escape, wyrazy))}(?!\w)", re.I) if wyrazy else None


def _znane(dodatkowe: Iterable[str]) -> list[str]:
    with _blokada:
        w_pamieci = list(_propozycje)
    # Od najdłuższej: krótsza podpowiedź bywa początkiem dłuższej i zostawiłaby z niej resztkę udającą słowa osoby.
    return sorted({*w_pamieci, *dodatkowe}, key=len, reverse=True)


def propozycja(tekst: str, dodatkowe: Iterable[str] = ()) -> str:
    """Podpowiedź, od której zaczyna się to zlecenie z okna albo telefonu (okno dopisuje czasem wybrane narzędzia pod
    spodem). "" gdy to zwykła wiadomość; ta sama podpowiedź w środku wklejonego tekstu się nie liczy. `dodatkowe`:
    podpowiedzi zapisane w tej rozmowie, których w pamięci może już nie być."""
    return next((t for t in _znane(dodatkowe) if tekst == t or tekst.startswith(f"{t}\n")), "")


def ulozone_przez_program(tekst: str) -> bool:
    """Czy to polecenie, które ułożył OpenKamil, a człowiek wpisał najwyżej jego część."""
    with _blokada:
        znane = any(p in tekst for p in _polecenia)
    return znane or bool(_STALE_ZDANIA.search(tekst) or _NOTA.search(tekst))


def slowa_czlowieka(tekst: str | None, dodatkowe: Iterable[str] = ()) -> str:
    """Co w zleceniu z okna albo telefonu napisał człowiek: całość, a z polecenia OpenKamila tylko jego słowa.
    Podpowiedź, którą kliknął, odpada, a to, co do niej dopisał, zostaje. Zakaz zostaje zawsze, także taki, który
    powtarza słowa podpowiedzi albo sam nią był (`sam_zakaz`). `dodatkowe`: jak w `propozycja`."""
    from openkamil import sam_zakaz

    t = tekst or ""
    if (jego := _z_programu(t)) is not None:
        return jego
    wzory = (w for p in _znane(dodatkowe) if (w := _wzor(p)) is not None)
    return sam_zakaz.bez_podpowiedzi(_bez_dopiskow(t), wzory)


def same_zakazy(tekst: str) -> str:
    """Tekst, który nie jest zgodą na nic (kliknięcie, wiadomość bez znaku): najwyżej to, czego zabrania."""
    from openkamil import sam_zakaz

    jego = _z_programu(tekst)
    return sam_zakaz.z(_bez_dopiskow(tekst) if jego is None else jego)


def _z_programu(t: str) -> str | None:
    """Słowa osoby z polecenia, które ułożył program. None: to nie jest takie polecenie."""
    with _blokada:
        for polecenie, slowa in reversed(_polecenia.items()):
            if polecenie in t:  # okno dopisuje czasem wybrane narzędzia pod spodem
                return slowa
    return "" if _STALE_ZDANIA.search(t) else None


def _bez_dopiskow(t: str) -> str:
    from openkamil.rozmowa import przytoczone  # tu, bo pakiet rozmowa sam korzysta z poleceń

    return przytoczone.bez(_NOTA.sub("", t))
