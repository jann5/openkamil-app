"""Wpis Kamila na Discordzie poza bieżącą rozmową: na kanale serwera zespołu albo prywatnie do osoby z zespołu.

Cel wybiera kod, nie model: kanał tekstowy z serwerów Kamila (po nazwie, „serwer › kanał”, gdy nazwa się powtarza),
osoba z zespołu (po imieniu) albo ta rozmowa. Błąd mówi, jakie kanały są i co ma zrobić człowiek, gdy celu nie ma.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from openkamil.kanaly.discord import DM
from openkamil.kanaly.discord_api import BladDiscorda
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.siec import bez_sieci, moglo_dojsc

MAX_WPIS = 3500
TUTAJ = {"", "tutaj", "tu", "ta rozmowa", "ten kanał", "ten kanal", "na tym kanale", "w tym kanale"}
TEKSTOWE = {0, 5}  # kanał tekstowy i ogłoszeń


@dataclass(frozen=True)
class Cel:
    rozmowa: str  # kanał serwera, rozmowa prywatna (dm:) albo numer osoby
    nazwa: str
    osoba: bool


def _menedzer():  # noqa: ANN202
    from openkamil.kanaly import discord_lokalny

    m = discord_lokalny.menedzer()
    if m.kanal() is None:
        raise BladPamieci("Discord nie jest połączony na tym komputerze: właściciel łączy go w aplikacji (Discord)")
    return m


def _bez(s: str) -> str:
    return " ".join(s.casefold().lstrip("@#").split())


def kanaly() -> dict[str, str]:
    """Kanały tekstowe serwerów zespołu: numer → „serwer › kanał”."""
    m = _menedzer()
    k = m.kanal()
    wynik: dict[str, str] = {}
    for serwer, nazwa in m.serwery().items():
        try:
            lista = k.api.wywolaj("GET", f"/guilds/{serwer}/channels") or []
        except BladDiscorda as e:
            raise BladPamieci(f"nie mogę pobrać kanałów z Discorda ({e})") from None
        for c in lista:
            if c.get("type") in TEKSTOWE and c.get("id"):
                k.zapamietaj_kanal(c, serwer)
                wynik[str(c["id"])] = f"{nazwa} › {c.get('name') or 'kanał'}"
    return wynik


def _to_ta_osoba(nazwa: str, szukana: str) -> bool:
    """Cała nazwa albo samo imię; nazwa bywa z samych znaków „@#” i wtedy nie ma imienia."""
    n = _bez(nazwa)
    return bool(szukana) and (n == szukana or n.split()[:1] == [szukana])


def _lista(nazwy: dict[str, str]) -> str:
    return ", ".join(f"„{n}”" for n in sorted(nazwy.values())[:30]) or "brak"


def cel(kanal: str, osoba: str, tu: str | None, zlecajacy: str) -> Cel:
    """`kanal`: nazwa kanału albo „tutaj”; `osoba`: imię osoby z zespołu albo „mnie” (prywatnie do zlecającego)."""
    m = _menedzer()
    k = m.kanal()
    if osoba.strip():
        o = _bez(osoba)
        if o in {"mnie", "ja", "do mnie", "mi"}:
            return Cel(zlecajacy, k.nazwa_osoby(zlecajacy) or "Ty", True)
        znane = list(dict.fromkeys([zlecajacy, *m.osoby()]))
        trafione = [x for x in znane if (n := k.nazwa_osoby(x)) and _to_ta_osoba(n, o)]
        if len(trafione) == 1:
            return Cel(trafione[0], k.nazwa_osoby(trafione[0]) or osoba, True)
        if len(trafione) > 1:
            raise BladPamieci(f"w zespole jest kilka osób „{osoba}”: podaj pełną nazwę z Discorda")
        raise BladPamieci(
            f"nie znam na Discordzie osoby „{osoba}” z zespołu. Prywatnie piszę tylko do osób, które pisały na "
            "serwerze zespołu; poproś tę osobę o jedną wiadomość do Kamila na serwerze"
        )
    nazwa = _bez(kanal)
    if not kanal.strip() or nazwa in TUTAJ - {""}:  # samo „#” to nie „tutaj”, tylko niepełna nazwa
        if tu is None:
            raise BladPamieci(f"podaj kanał. Kanały z Kamilem: {_lista(kanaly())}")
        if tu.startswith(DM):
            return Cel(tu, "ta rozmowa", True)
        return Cel(tu, kanaly().get(tu, "ten kanał"), False)
    wszystkie = kanaly()
    if kanal in wszystkie:
        return Cel(kanal, wszystkie[kanal], False)
    dokladne = [c for c, n in wszystkie.items() if _bez(n) == nazwa or _bez(n.split(" › ", 1)[-1]) == nazwa]
    czesc = dokladne or [c for c, n in wszystkie.items() if nazwa and nazwa in _bez(n)]
    if len(czesc) == 1:
        return Cel(czesc[0], wszystkie[czesc[0]], False)
    if len(czesc) > 1:
        lista = _lista({c: wszystkie[c] for c in czesc})
        raise BladPamieci(f"kilka kanałów pasuje do „{kanal}”: {lista}. Podaj „serwer › kanał”")
    raise BladPamieci(
        f"nie widzę kanału „{kanal}”. Kanały z Kamilem: {_lista(wszystkie)}. Na nowy serwer dodaje mnie właściciel "
        "przyciskiem „Dodaj na serwer” w aplikacji (Discord)"
    )


def znany(rozmowa: str, tu: str | None) -> Cel:
    """Cel zapisany na karcie: znowu sprawdzony (kanał serwera zespołu, osoba z zespołu albo ta rozmowa)."""
    m = _menedzer()
    k = m.kanal()
    if rozmowa == tu and rozmowa.startswith(DM):
        return Cel(rozmowa, "ta rozmowa", True)
    if rozmowa in m.osoby() and m.ma_dostep(rozmowa, rozmowa):
        return Cel(rozmowa, k.nazwa_osoby(rozmowa) or "osoba z zespołu", True)
    wszystkie = kanaly()
    if rozmowa in wszystkie:
        return Cel(rozmowa, wszystkie[rozmowa], False)
    raise BladPamieci("tej rozmowy nie ma już wśród kanałów i osób zespołu na Discordzie: przygotuj wpis od nowa")


def tekst_wpisu(tekst: str) -> str:
    t = (tekst or "").strip()
    if not t:
        raise BladPamieci("pusty wpis: podaj treść")
    if len(t) > MAX_WPIS:
        raise BladPamieci(f"wpis ma {len(t)} znaków, a mieści się {MAX_WPIS}: skróć go albo podziel na dwa")
    return t


def opublikuj(c: Cel, tekst: str, po: Callable[[str, str, bool], None] | None = None) -> str:
    k = _menedzer().kanal()
    gdzie = c.rozmowa
    if c.osoba and not gdzie.startswith(DM):
        try:
            gdzie = k.rozmowa_prywatna(gdzie) or ""
        except BladDiscorda as e:  # samo otwarcie rozmowy: na pewno nic nie poszło
            raise BladPamieci(f"Nic nie wysłałem ({c.nazwa}): {e}") from None
        if not gdzie:
            raise BladPamieci(f"Discord nie otworzył rozmowy prywatnej z: {c.nazwa}")
    try:
        t = tekst_wpisu(tekst)
        nr = k.napisz(gdzie, t)
    except BladDiscorda as e:
        if moglo_dojsc(e):
            raise NieWiadomo(f"Discord nie potwierdził wpisu ({c.nazwa}). Nie wiadomo, czy poszedł.") from None
        if bez_sieci(e):
            raise
        raise BladPamieci(f"Discord nie przyjął wpisu ({c.nazwa}): {e}") from None
    if not nr:
        raise BladPamieci(f"Discord nie przyjął wpisu ({c.nazwa}). Sprawdź, czy Kamil nadal jest na tym serwerze")
    if po is not None:
        po(gdzie, str(nr), k.w_jednej(t))
    return f"Wysłane na Discordzie: {'prywatnie, odbiorca: ' if c.osoba else 'kanał '}{c.nazwa}."


def _zmiana(zrob: Callable[[], None]) -> None:
    try:
        zrob()
    except BladDiscorda as e:
        if moglo_dojsc(e):
            raise NieWiadomo("Discord nie potwierdził zmiany. Nie wiadomo, czy weszła.") from None
        if bez_sieci(e):
            raise
        raise BladPamieci(f"Discord nie przyjął zmiany, więc nic nie zmieniłem: {e}") from None


def popraw(adres: str, wiadomosc: str, tekst: str) -> None:
    k = _menedzer().kanal()
    t = tekst_wpisu(tekst)
    if not k.w_jednej(t):
        raise BladPamieci("nowa treść nie mieści się w jednej wiadomości Discorda: skróć ją")
    _zmiana(lambda: k.zmien_tekst(adres, wiadomosc, t))


def usun(adres: str, wiadomosc: str) -> None:
    k = _menedzer().kanal()
    _zmiana(lambda: k.usun_wiadomosc(adres, wiadomosc))
