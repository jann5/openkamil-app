"""Wpis Kamila na kanale albo czacie Teams albo wiadomość prywatna do osoby (narzędzie teams_napisz), po zgodzie.

Dokąd wolno pisać: do rozmowy tego zlecenia, do innych rozmów tej organizacji, w których osoba zlecająca pisała
(bez Microsoft Graph nie znamy list członków, więc to dowód, że tam jest), albo prywatnie do osoby z tej organizacji,
która ma już rozmowę z Kamilem (bot nie zaczyna rozmowy z kimś, kto nigdy do niego nie napisał). Adres rozmowy
w Bot Connectorze Kamil zna z wiadomości, które stamtąd dostał.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from openkamil.kanaly import teams_historia as historia
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.siec import moglo_dojsc
from openkamil.wspolne import normalizuj

MAX_WPIS = 20_000
NIE_ZNAM_ADRESU = (
    "Kamil nie zna jeszcze adresu tej rozmowy w Teams (nie dostał stamtąd wiadomości). Niech ktoś napisze tam "
    "cokolwiek, potem spróbuj jeszcze raz."
)


@dataclass(frozen=True)
class Cel:
    rozmowa: str  # dokąd idzie wpis (kanał bez ;messageid: nowy post)
    osoba: str | None  # wiadomość prywatna: do kogo (29:…)
    nazwa: str  # po ludzku, na kartę i do wyniku


def _kanal():  # noqa: ANN202
    from openkamil.kanaly import teams

    k = teams._aktywny
    if k is None:
        raise BladPamieci(
            "Teams nie jest teraz połączony z tym komputerem, więc nic nie wyślę. Człowiek może połączyć go w "
            "aplikacji OpenKamil; do tego czasu napisz gotową treść w odpowiedzi"
        )
    return k


def tekst_wpisu(tekst: str) -> str:
    t = (tekst or "").strip()
    if not t:
        raise BladPamieci("podaj treść wpisu (tekst)")
    if len(t) > MAX_WPIS:
        raise BladPamieci(f"wpis ma {len(t)} znaków, a Teams przyjmie najwyżej ok. {MAX_WPIS}; skróć go")
    return t


def _do_osoby(zespol: str, zlecajacy: str, kto: str) -> Cel:
    k = _kanal()
    kto = kto.strip().lstrip("@").strip()
    ludzie = historia.ludzie(zespol)
    if kto.startswith(("29:", "8:")):
        pasujace = [(o, i) for o, i in ludzie if o == kto] or [(kto, kto)]
    else:
        n = normalizuj(kto)
        pasujace = [(o, i) for o, i in ludzie if normalizuj(i) == n] or [
            (o, i) for o, i in ludzie if n and n in normalizuj(i)
        ]
    if len(pasujace) > 1:
        raise BladPamieci(
            f"„{kto}” pasuje do kilku osób: {', '.join(i for _, i in pasujace[:6])}; podaj pełne imię i nazwisko"
        )
    if not pasujace:
        znane = ", ".join(i for o, i in ludzie[:10] if o != zlecajacy)
        raise BladPamieci(
            f"nie znam w Teams osoby „{kto}”. Kamil zna osoby, które pisały do niego albo przy nim"
            + (f" (np. {znane})" if znane else "")
            + ". Podaj imię i nazwisko tak, jak w Teams"
        )
    osoba, imie = pasujace[0]
    prywatna = k._prywatna_z(osoba)
    if prywatna is None:
        raise BladPamieci(
            f"{imie} nie ma jeszcze rozmowy prywatnej z Kamilem, a Kamil nie zaczyna jej sam. Niech {imie} napisze "
            "do Kamila w Teams cokolwiek (np. „cześć”); wtedy wiadomość pójdzie. Możesz też napisać na kanale, na "
            "którym ta osoba jest"
        )
    return Cel(prywatna, osoba, imie)


def _do_rozmowy(zespol: str, biezaca: str | None, zlecajacy: str, gdzie: str) -> Cel:
    miejsca = historia.miejsca_osoby(zespol, zlecajacy)
    g = gdzie.strip()
    if biezaca and g in (biezaca, historia.kod(biezaca), "tutaj", "ta rozmowa"):
        m = historia.miejsce(biezaca) or historia.Miejsce(biezaca, historia.CZAT, None, historia._teraz())
        pasujace = [m]
    else:
        pasujace = historia.znajdz(miejsca, g)
    tutaj = historia.miejsce(biezaca) if biezaca else None
    if biezaca and (tutaj is None or tutaj.rodzaj != historia.PRYWATNA):
        miejsca = [m for m in miejsca if m.rodzaj == historia.KANAL]  # podpowiedź przeczytają inni: bez nazw czatów
    if len(pasujace) > 1:
        opcje = "; ".join(f"[{m.kod}] {m.opis()}" for m in pasujace[:8] if m in miejsca)
        raise BladPamieci(
            f"„{g}” pasuje do kilku rozmów"
            + (f": {opcje}. Podaj znak w kanal" if opcje else ". Poproś o pełną nazwę rozmowy")
        )
    if not pasujace:
        opcje = "; ".join(f"[{m.kod}] {m.opis(historia.osoby(m.rozmowa))}" for m in miejsca[:10])
        raise BladPamieci(
            f"nie znam w Teams rozmowy „{g}”, w której pisała osoba, która zleca. Kamil pisze tylko tam, gdzie jest "
            "dodany i gdzie ta osoba już pisała"
            + (f". Znane: {opcje}" if opcje else "")
            + ". Gdy to nowy kanał: dodaj Kamila do zespołu i napisz tam coś, potem spróbuj jeszcze raz"
        )
    m = pasujace[0]
    if m.rodzaj == historia.PRYWATNA:
        return Cel(m.rozmowa, zlecajacy, "osoba, która zleca (rozmowa prywatna)")
    return Cel(m.rozmowa, None, m.opis(historia.osoby(m.rozmowa) if not m.nazwa else ()))


def cel(zespol: str, biezaca: str | None, zlecajacy: str, a: dict) -> Cel:
    """Dokąd pisać według argumentów (kanal albo osoba). Błąd mówi, co zrobić."""
    if a.get("_rozmowa"):  # zapisane przez podgląd: po zgodzie wpis idzie dokładnie tam, gdzie pokazała karta
        return Cel(str(a["_rozmowa"]), a.get("_osoba") or None, str(a.get("_nazwa") or "rozmowa w Teams"))
    kanal, osoba = str(a.get("kanal") or "").strip(), str(a.get("osoba") or "").strip()
    if bool(kanal) == bool(osoba):
        raise BladPamieci("podaj jedno: kanal (znak albo nazwa rozmowy) albo osoba (imię i nazwisko)")
    c = _do_osoby(zespol, zlecajacy, osoba) if osoba else _do_rozmowy(zespol, biezaca, zlecajacy, kanal)
    from openkamil.kanaly.teams import BladTeams

    try:
        _kanal().adres(c.rozmowa)  # błąd od razu na karcie, nie dopiero po „Zatwierdź”
    except BladTeams:
        raise BladPamieci(NIE_ZNAM_ADRESU) from None
    return c


def opublikuj(c: Cel, tekst: str, po: Callable[[str, str, bool], None] | None = None) -> str:
    """Wykonanie po zgodzie. Błąd wraca jako BladPamieci z prostym opisem (karta pokaże go po kliknięciu)."""
    from openkamil.kanaly.teams import BladTeams, BrakLacza

    k = _kanal()
    try:
        nr = k.napisz(c.rozmowa, tekst_wpisu(tekst))
    except BrakLacza:
        raise BladPamieci(
            "Kamil nie ma teraz połączenia z Teams. Nic nie zostało wysłane. Spróbuj za chwilę."
        ) from None
    except BladTeams as e:
        if moglo_dojsc(e):
            raise NieWiadomo(f"Teams nie potwierdził wpisu ({c.nazwa}). Nie wiadomo, czy poszedł.") from None
        if e.kod == 0:
            raise BladPamieci(NIE_ZNAM_ADRESU + " Nic nie zostało wysłane.") from None
        if e.kod in (401, 403):
            raise BladPamieci(
                "Teams nie pozwolił Kamilowi tu pisać (brak dostępu albo Kamila usunięto z tej rozmowy). Dodaj go "
                "ponownie do zespołu albo czatu. Nic nie zostało wysłane."
            ) from None
        if e.kod == 404:
            raise BladPamieci(
                "Tej rozmowy w Teams już nie ma albo Kamila w niej nie ma. Nic nie zostało wysłane."
            ) from None
        raise BladPamieci("Teams nie przyjął wpisu. Spróbuj za chwilę. Nic nie zostało wysłane.") from None
    if po is not None and nr:
        po(c.rozmowa, str(nr), True)
    return "Wiadomość wysłana." if c.osoba else f"Wpis jest: {c.nazwa}."


def _zmiana(zrob: Callable[[], None]) -> None:
    from openkamil.kanaly.teams import BladTeams, BrakLacza

    try:
        zrob()
    except BrakLacza:
        raise BladPamieci("Kamil nie ma teraz połączenia z Teams. Nic nie zmieniłem. Spróbuj za chwilę.") from None
    except BladTeams as e:
        if moglo_dojsc(e) and e.kod != 501:
            raise NieWiadomo("Teams nie potwierdził zmiany. Nie wiadomo, czy weszła.") from None
        if e.kod == 501:
            raise BladPamieci(
                "W tym połączeniu z Teams Kamil nie umie usuwać swoich wpisów. Może go poprawić, na przykład na "
                "„wiadomość wycofana”, albo usuniesz go ręcznie. Nic nie zmieniłem."
            ) from None
        if e.kod == 404:
            raise BladPamieci("Tego wpisu już nie ma w Teams. Nic nie zmieniłem.") from None
        raise BladPamieci("Teams nie przyjął zmiany. Nic nie zmieniłem.") from None


def popraw(rozmowa: str, wiadomosc: str, tekst: str) -> None:
    k = _kanal()
    t = tekst_wpisu(tekst)
    _zmiana(lambda: k.zmien_tekst(rozmowa, wiadomosc, t))


def usun(rozmowa: str, wiadomosc: str) -> None:
    k = _kanal()
    _zmiana(lambda: k.usun_wiadomosc(rozmowa, wiadomosc))
