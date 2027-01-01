"""Zakaz zawsze liczy się z całej wiadomości, także z części, którą ułożył Kamil albo o której nie wiadomo, czyja jest.

Zgodą mogą być tylko słowa osoby, więc podpowiedź z jej wiadomości wypada (`polecenia`). Razem z nią nie może wypaść
odmowa: „nie wrzucaj listy na #marketing” zostaje w całości, choć powtarza podpowiedź „Wrzuć listę na #marketing”, a
kliknięte „Nie, poczekaj z tym” dalej zatrzymuje. Części, które czegoś zabraniają, zostają tak, jak stoją, o ile nie da
się z nich wyczytać choć kawałka zgody. Wtedy zostaje z nich sam zakaz."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from functools import lru_cache

MAX_WYRAZOW = 30  # dłuższą część czytamy tylko wokół słów zakazu
_WOKOL = (4, 14)
_MAX_OKIEN = 20
# „Nie pytaj mnie” brzmi jak zakaz, a tylko poszerza zgodę, więc samo zakazem nie jest. Między „nie” a „pytaj” stoją
# wyłącznie wyrazy bez treści: „nie wysyłaj i nie pytaj” traci drugą połowę, a „nie wysyłaj” zostaje.
_NIE_PYTAJ = re.compile(
    r"\b(?:"
    r"(?:(?:nigdy|już|juz|proszę|prosze|więcej|wiecej|mnie|mi|o|to|nic)\s+)*nie\s+"
    r"(?:(?:mnie|mi|się|sie|już|juz|więcej|wiecej|o|nic|to|tego|ciągle|ciagle|zawsze|nigdy|chcę|chce|żeby|zeby|żebyś|zebys"
    r"|musisz|trzeba)\s+){0,5}(?:pyt|zapyt|dopyt)\w*"
    r"|(?:przesta\w*|skończ\w*|skoncz\w*|stop|quit)\s+(?:(?:mnie|już|juz|ciągle|ciagle|z)\s+){0,2}(?:pyt|zapyt|dopyt|ask)\w*"
    r"|(?:please\s+)?(?:don['’]?t|do\s+not|never|no\s+need\s+to|you\s+don['’]?t\s+(?:need|have)\s+to)\s+"
    r"(?:(?:ever|even|keep|always|to|again)\s+){0,2}ask\w*"
    r"|frag\w*\s+(?:(?:mich|bitte|mehr|nie|nicht)\s+){0,2}(?:nicht|nie)"
    r")(?:\s+(?:mnie|mi|me|mich|już|juz|więcej|wiecej|nigdy|again|anymore|nic|o\s+nic))*\b",
    re.I,
)
KLIK = "[klik]"  # w miejscu podpowiedzi: „Nie, zrób PDF” to nie jest samo „nie”


@lru_cache(maxsize=2048)
def z(tekst: str) -> str:
    """Zakazy z tekstu, który poza tym nie liczy się wcale. "" gdy niczego nie zabrania."""
    return bez_podpowiedzi(tekst, [re.compile(r".+", re.S)]) if tekst.strip() else ""


def bez_podpowiedzi(tekst: str, wzory: Iterable[re.Pattern[str]]) -> str:
    """Wiadomość bez fragmentów pasujących do `wzory` (od najdłuższego), ale z każdym zakazem, który w nich stał."""
    wyciete = _wyciete(tekst, wzory)
    if not wyciete:
        return tekst
    czesci = list(_czesci(tekst))
    sama_odmowa = _sama_odmowa([w for a, b, _ in czesci for w in _wyrazy(tekst[a:b])])
    wynik: list[str] = []
    byl_zakaz = samo_nie = False
    for poczatek, koniec, dalej in czesci:
        kawalek = tekst[poczatek:koniec]
        if not any(a < koniec and poczatek < b for a, b in wyciete):
            wynik.append(tekst[poczatek:dalej])
            byl_zakaz = False
            continue
        gole = not sama_odmowa and _sama_odmowa(_wyrazy(kawalek))
        if zakaz := kawalek if gole else _zakaz(kawalek):
            samo_nie |= gole
            byl_zakaz = True
            wynik.append(zakaz + tekst[koniec:dalej])
            continue
        zostaje = "".join(x for x in _reszty(tekst, poczatek, koniec, wyciete) if not _zgoda_bez_ramy(tekst, x))
        if samo_nie:
            zostaje, samo_nie = f"{KLIK} {zostaje}", False
        # Znak za zakazem oddziela go od tego, co dalej; w środku samej podpowiedzi znaki są jej.
        wynik.append(zostaje + (_bez(tekst, koniec, dalej, wyciete) if not byl_zakaz or zostaje.strip() else ""))
        byl_zakaz = byl_zakaz and not zostaje.strip()
    calosc = "".join(wynik).strip()
    return calosc.lstrip(".,;:!?… \n") if not calosc.startswith(KLIK) else calosc


def _wyciete(tekst: str, wzory: Iterable[re.Pattern[str]]) -> list[tuple[int, int]]:
    wynik: list[tuple[int, int]] = []
    for w in wzory:
        for m in w.finditer(tekst):
            if not any(a < m.end() and m.start() < b for a, b in wynik):
                wynik.append(m.span())
    return sorted(wynik)


def _bez(tekst: str, od: int, do: int, wyciete: list[tuple[int, int]]) -> str:
    return "".join(_reszty(tekst, od, do, wyciete))


def _zgoda_bez_ramy(tekst: str, reszta: str) -> bool:
    """„Zastanów się, czy warto wysłać”: reszta jest poleceniem dopiero po wycięciu podpowiedzi sprzed niej. W całej
    wiadomości nim nie jest, więc wycięcie nie może zrobić z niej zgody."""
    from openkamil.wlasne_slowa import zgoda

    r = reszta.strip()
    return bool(r) and zgoda(r, r) and not zgoda(tekst, r)


def _reszty(tekst: str, od: int, do: int, wyciete: list[tuple[int, int]]) -> list[str]:
    zostaje, i = [], od
    for a, b in wyciete:
        if a < do and od < b:
            zostaje.append(tekst[i : max(i, a)])
            i = max(i, min(b, do))
    return [*zostaje, tekst[i:do]]


def _czesci(tekst: str) -> Iterator[tuple[int, int, int]]:
    """Części zdań: (początek, koniec, koniec razem ze znakami za nią)."""
    from openkamil.pozniejsza_odmowa import _GRANICA

    i = 0
    for m in re.finditer(rf"\n|{_GRANICA.pattern}", tekst, re.I):
        yield i, m.start(), m.end()
        i = m.end()
    yield i, len(tekst), len(tekst)


def _wyrazy(tekst: str) -> list[str]:
    from openkamil.wlasne_slowa import _norm

    return [_norm(x) for x in re.findall(r"[\w'’]+", tekst)]


def _sama_odmowa(w: list[str]) -> bool:
    """„Nie”, „stop, poczekaj z tym”, „zostaw to”: odmowa bez nazwania, czego dotyczy."""
    from openkamil.pozniejsza_odmowa import _STOP, _ZOSTAW, _cala
    from openkamil.wlasne_slowa import _NIE

    return _cala(w, _STOP) or _cala(w, _NIE | _ZOSTAW)


def _zabrania(czesc: str) -> bool:
    from openkamil import pozniejsza_odmowa as po
    from openkamil import wlasne_slowa

    w = _wyrazy(czesc)
    return bool(w) and (
        _sama_odmowa(w) or wlasne_slowa.zakazuje(czesc) or po._zabrania(czesc, w, None, po._skutek(None))
    )


def _ma_zgode(czesc: str) -> bool:
    """Czy z tej części da się przepisać choć kawałek, który program uznałby za zgodę."""
    from openkamil.wlasne_slowa import zgoda

    w = czesc.split()
    n = len(w)
    return any(zgoda(czesc, " ".join(w[i:j])) for i in range(n) for j in range(i + 1, n + 1))


@lru_cache(maxsize=4096)
def _zakaz(kawalek: str) -> str:
    """Ten kawałek zdania jako zakaz: cały albo okrojony tak, żeby nie było w nim zgody. "" gdy niczego nie zabrania."""
    if (bez := _NIE_PYTAJ.sub(" ", kawalek)) != kawalek:
        return _zakaz(bez) if bez.strip() else ""
    wyrazy = kawalek.split()
    if len(wyrazy) > MAX_WYRAZOW:
        return ", ".join(x for o in _okna(wyrazy) if (x := _zakaz(" ".join(o))))
    if not _zabrania(kawalek):
        return ""
    if not _ma_zgode(kawalek):
        return kawalek
    # „Anuluj wysyłkę”, „nie ruszaj starego i potem wyślij nowy”: zakaz, ale obok zgody albo czytany jak polecenie.
    od = next((i for i, x in enumerate(wyrazy) if set(_wyrazy(x)) & _slowa_zakazu()), 0)
    for przed in ("", "stop "):
        for do in range(len(wyrazy), od, -1):
            proba = przed + " ".join(wyrazy[od:do])
            if _zabrania(proba) and not _ma_zgode(proba):
                return f" {proba}"
    return ""


def _slowa_zakazu() -> set[str]:
    from openkamil.pozniejsza_odmowa import _STOP
    from openkamil.wlasne_slowa import _BEZ, _ZAPRZECZENIA

    return _ZAPRZECZENIA | _BEZ | _STOP | {"no"}


def _okna(wyrazy: list[str]) -> Iterator[list[str]]:
    koniec = ile = 0
    for i, x in enumerate(wyrazy):
        if i >= koniec and set(_wyrazy(x)) & _slowa_zakazu():
            yield wyrazy[max(koniec, i - _WOKOL[0]) : i + _WOKOL[1]]
            koniec, ile = i + _WOKOL[1], ile + 1
            if ile == _MAX_OKIEN:
                return
