"""Wpis Kamila w Telegramie poza bieżącą rozmową: w grupie zespołu albo prywatnie do osoby z zespołu.

Cel wybiera kod, nie model: grupa z listy grup Kamila (po nazwie) albo osoba z zespołu (po imieniu), albo ta rozmowa.
Błąd mówi, jakie grupy są i co ma zrobić człowiek, gdy celu nie ma.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from openkamil.kanaly.telegram_api import BladTelegrama
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.siec import bez_sieci, moglo_dojsc

MAX_WPIS = 3500
TUTAJ = {"", "tutaj", "tu", "ta rozmowa", "ta grupa", "tej grupie", "w tej grupie"}


@dataclass(frozen=True)
class Cel:
    rozmowa: str
    nazwa: str
    osoba: bool


def _menedzer():  # noqa: ANN202
    from openkamil.kanaly import telegram_lokalny

    m = telegram_lokalny.menedzer()
    if m.kanal() is None:
        raise BladPamieci("Telegram nie jest połączony na tym komputerze: właściciel łączy go w aplikacji (Telegram)")
    return m


def _bez(s: str) -> str:
    return " ".join(s.casefold().lstrip("@#").split())


def _to_ta_osoba(nazwa: str, szukana: str) -> bool:
    """Cała nazwa albo samo imię; nazwa bywa z samych znaków „@#” i wtedy nie ma imienia."""
    n = _bez(nazwa)
    return bool(szukana) and (n == szukana or n.split()[:1] == [szukana])


def _lista(grupy: dict[str, str]) -> str:
    return ", ".join(f"„{n}”" for n in sorted(grupy.values())) or "brak"


def cel(kanal: str, osoba: str, tu: str | None, zlecajacy: str) -> Cel:
    """`kanal`: nazwa grupy albo „tutaj”; `osoba`: imię osoby z zespołu albo „mnie” (prywatnie do zlecającego)."""
    m = _menedzer()
    k = m.kanal()
    grupy = m.grupy()
    if osoba.strip():
        o = _bez(osoba)
        if o in {"mnie", "ja", "do mnie", "mi"}:
            return Cel(zlecajacy, k.nazwa_osoby(zlecajacy) or "Ty", True)
        znane = list(dict.fromkeys([zlecajacy, *m.osoby()]))
        trafione = [x for x in znane if (n := k.nazwa_osoby(x)) and _to_ta_osoba(n, o)]
        if len(trafione) == 1:
            return Cel(trafione[0], k.nazwa_osoby(trafione[0]) or osoba, True)
        if len(trafione) > 1:
            raise BladPamieci(f"w zespole jest kilka osób „{osoba}”: podaj imię i nazwisko")
        raise BladPamieci(
            f"nie znam w Telegramie osoby „{osoba}” z zespołu. Prywatnie piszę tylko do osób, które pisały w grupie "
            "zespołu i choć raz napisały do mnie; poproś tę osobę o jedną wiadomość do Kamila"
        )
    nazwa = _bez(kanal)
    if not kanal.strip() or nazwa in TUTAJ - {""}:  # samo „#” to nie „tutaj”, tylko niepełna nazwa
        if tu is None:
            raise BladPamieci(f"podaj grupę. Grupy z Kamilem: {_lista(grupy)}")
        return Cel(tu, grupy.get(tu, "ta rozmowa"), tu not in grupy)
    if kanal in grupy:
        return Cel(kanal, grupy[kanal], False)
    dokladne = [g for g, n in grupy.items() if _bez(n) == nazwa]
    czesc = dokladne or [g for g, n in grupy.items() if nazwa and nazwa in _bez(n)]
    if len(czesc) == 1:
        return Cel(czesc[0], grupy[czesc[0]], False)
    if len(czesc) > 1:
        raise BladPamieci(f"kilka grup pasuje do „{kanal}”: {_lista({g: grupy[g] for g in czesc})}. Podaj pełną nazwę")
    raise BladPamieci(
        f"nie ma mnie w grupie „{kanal}”. Grupy z Kamilem: {_lista(grupy)}. Do nowej grupy dodaje mnie właściciel "
        "przyciskiem „Dodaj do grupy” w aplikacji (Telegram)"
    )


def znany(rozmowa: str, tu: str | None) -> Cel:
    """Cel zapisany na karcie: znowu sprawdzony (grupa zespołu, osoba z zespołu albo ta rozmowa), z aktualną nazwą."""
    m = _menedzer()
    k = m.kanal()
    grupy = m.grupy()
    if rozmowa in grupy:
        return Cel(rozmowa, grupy[rozmowa], False)
    if rozmowa == tu or (rozmowa in m.osoby() and m.ma_dostep(rozmowa, rozmowa)):
        return Cel(rozmowa, k.nazwa_osoby(rozmowa) or "ta rozmowa", True)
    raise BladPamieci("tej rozmowy nie ma już wśród grup i osób zespołu w Telegramie: przygotuj wpis od nowa")


def tekst_wpisu(tekst: str) -> str:
    t = (tekst or "").strip()
    if not t:
        raise BladPamieci("pusty wpis: podaj treść")
    if len(t) > MAX_WPIS:
        raise BladPamieci(f"wpis ma {len(t)} znaków, a mieści się {MAX_WPIS}: skróć go albo podziel na dwa")
    return t


def opublikuj(c: Cel, tekst: str, po: Callable[[str, str, bool], None] | None = None) -> str:
    k = _menedzer().kanal()
    try:
        t = tekst_wpisu(tekst)
        nr = k.napisz(c.rozmowa, t)
    except BladTelegrama as e:
        if moglo_dojsc(e):
            raise NieWiadomo(f"Telegram nie potwierdził wpisu ({c.nazwa}). Nie wiadomo, czy poszedł.") from None
        if bez_sieci(e):
            raise
        raise BladPamieci(f"Telegram nie przyjął wpisu ({c.nazwa}): {e}") from None
    if not nr:
        raise BladPamieci(f"Telegram nie przyjął wpisu ({c.nazwa}). Sprawdź, czy Kamil nadal jest w tej grupie")
    if po is not None:
        po(c.rozmowa, str(nr), k.w_jednej(t))
    return f"Wysłane w Telegramie: {'prywatnie, odbiorca: ' if c.osoba else 'grupa '}{c.nazwa}."


def _zmiana(zrob: Callable[[], None]) -> None:
    try:
        zrob()
    except BladTelegrama as e:
        if moglo_dojsc(e):
            raise NieWiadomo("Telegram nie potwierdził zmiany. Nie wiadomo, czy weszła.") from None
        if bez_sieci(e):
            raise
        raise BladPamieci(f"Telegram nie przyjął zmiany, więc nic nie zmieniłem: {e}") from None


def popraw(adres: str, wiadomosc: str, tekst: str) -> None:
    k = _menedzer().kanal()
    t = tekst_wpisu(tekst)
    if not k.w_jednej(t):
        raise BladPamieci("nowa treść nie mieści się w jednej wiadomości Telegrama: skróć ją")
    _zmiana(lambda: k.zmien_tekst(adres, wiadomosc, t))


def usun(adres: str, wiadomosc: str) -> None:
    k = _menedzer().kanal()
    _zmiana(lambda: k.usun_wiadomosc(adres, wiadomosc))
