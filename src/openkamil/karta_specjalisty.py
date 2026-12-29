"""Karta „kto może wołać tego specjalistę”: ta sama droga co przy listach (karta_listy.py).

Instrukcja i wiedza prywatnego specjalisty pochodzą z rozmowy osoby, więc o pokazaniu ich zespołowi decyduje ona. Gdy jej
słowa tego nie rozstrzygają, specjalista działa prywatnie, a pod odpowiedzią stoi pytanie z dwoma przyciskami."""

from __future__ import annotations

from typing import TYPE_CHECKING

from openkamil import dla_zespolu, karta_listy, seria, specjalisci, szkice, zgody
from openkamil.db import sesja
from openkamil.db.modele import Specjalista
from openkamil.jezyk_okna import z_przekladem
from openkamil.karta_listy import STAD, ZESPOL
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad
from openkamil.zgoda_dostawcy import jest_czlowiek

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.pamiec import Gdzie

NAZWA = "specjalista_kto_widzi"
MAX_TRESCI = 600  # znaków instrukcji i wiedzy na karcie

_TYTUL = ("Czy specjalista „{n}” ma być dla całego zespołu?", "Should “{n}” be available to the whole team?")
_TERAZ = {
    "osoba": ("Teraz działa tylko u Ciebie.", "Right now only you can use it."),
    "rozmowa": (
        "Teraz działa tylko w tej zamkniętej rozmowie.",
        "Right now it only works in this private conversation.",
    ),
}
_PO = (
    "Jeśli się zgodzisz, każdy w zespole będzie mógł go wołać i zobaczy wszystko, co ma zapisane. Potem możesz to cofnąć.",
    "If you agree, everyone on the team can call it and see everything saved in it. You can undo this later.",
)
_MA = ("Zespół zobaczy:", "The team will see:")
_CALY = ("Dla całego zespołu", "For the whole team")
_ODMOWA = {"osoba": ("Tylko dla mnie", "Only for me"), "rozmowa": ("Tylko tutaj", "Only here")}
_BEZ_ZMIAN = {
    "osoba": ("„{n}” dalej działa tylko u Ciebie.", "“{n}” is still available only to you."),
    "rozmowa": ("„{n}” dalej działa tylko w tej rozmowie.", "“{n}” still works only in this conversation."),
}
_ZROBIONE = ("Specjalista „{n}” jest teraz dla całego zespołu.", "“{n}” is now available to the whole team.")
_NIE_MA = (
    "tego specjalisty już tu nie ma. Napisz, kogo założyć dla zespołu",
    "that specialist is no longer here. Tell me which one to create for the team",
)
_ZAJETA = (
    "zespół ma już innego specjalistę „{n}”. Napisz, jak nazwać tego",
    "the team already has another “{n}” specialist. Tell me what to call this one",
)


def _blad(tekst: tuple[str, str], n: str = "") -> BladPamieci:
    return BladPamieci(z_przekladem(*(t.format(n=n) for t in tekst)))


def _podglad(x: specjalisci.Widok) -> Podglad:
    return szkice.w_obu(lambda en: _w_jednym(x, en))


def _w_jednym(x: specjalisci.Widok, en: bool) -> Podglad:
    tresc = "\n".join(t for t in (x.rola, x.instrukcja, *(f"- {w}" for w in x.wiedza)) if t)
    if len(tresc) > MAX_TRESCI:
        tresc = f"{tresc[:MAX_TRESCI].rstrip()}…"
    return Podglad(
        _TYTUL[en].format(n=x.nazwa),
        f"{_TERAZ[x.zakres][en]} {_PO[en]}" + (f"\n\n{_MA[en]}\n{tresc}" if tresc else ""),
        wybory=((ZESPOL, _CALY[en]),),
        odmowa=_ODMOWA[x.zakres][en],
    )


def _zajeta(g: Gdzie, x: specjalisci.Widok) -> bool:
    return any(y.zakres == ZESPOL and seria.klucz(y.nazwa) == seria.klucz(x.nazwa) for y in specjalisci.widoczni(g))


def zapytaj(p: Praca, x: specjalisci.Widok) -> str:
    """Karta pod odpowiedzią, gdy jest kogo zapytać. Zwraca, co ma teraz zrobić Kamil."""
    stan = f"„{x.nazwa}” nie jest dla zespołu (widzi go {x.kto_widzi()})"
    if not jest_czlowiek(p):
        return (
            f"{stan}. Decyduje o tym osoba, a w tym zleceniu nie ma kogo zapytać. Napisz to w wyniku i dodaj, że może "
            "o to poprosić w rozmowie z Tobą."
        )
    if karta_listy.zastrzegla(p, x.nazwa, dla_zespolu.SPECJALISTA):
        return (
            f"{stan}. Osoba zastrzegła, że inni mają tego nie widzieć, więc tak zostaje. Powiedz jednym zdaniem, kto go "
            "widzi, i nie pytaj o udostępnienie."
        )
    if _zajeta(p.gdzie, x):
        return f"{stan}, bo zespół ma już innego o tej nazwie. Zapytaj osobę, jak nazwać tego (nowa_nazwa)."
    karta_listy.wystaw(p, NAZWA, "specjalista", x, _podglad(x), _BEZ_ZMIAN[x.zakres][p.en].format(n=x.nazwa))
    return (
        f"{stan}. Pod Twoją odpowiedzią stoi karta z pytaniem, czy ma być dla całego zespołu, i dwoma przyciskami. "
        "Kliknięcie zmieni to od razu. Powiedz jednym zdaniem, że wystarczy kliknąć. Nie pytaj o to sam i nie proś o "
        "napisanie żadnego zdania."
    )


def _z_karty(a: dict) -> specjalisci.Widok:
    """Po numerze, bo kliknięcie może przyjść spoza rozmowy, w której działa. Kto może kliknąć, pilnuje karta."""
    with sesja() as s:
        x = s.get(Specjalista, a["specjalista"])
        if x is None or x.usuniety is not None:
            raise _blad(_NIE_MA)
        return specjalisci._widok(x)


def _wykonaj(p: Praca, a: dict) -> str:
    """Kliknięte „Dla całego zespołu”. Specjalista musi być ten sam i widziany przez te same osoby, co na karcie."""
    x = _z_karty(a)
    if x.zakres != ZESPOL:
        if [x.zakres, x.klucz] != a.get(STAD):
            raise _blad(_NIE_MA)
        if _zajeta(p.gdzie, x):
            raise _blad(_ZAJETA, x.nazwa)
        specjalisci.zapisz(p.gdzie, p.miejsce, x, x.nazwa, zakres=ZESPOL)
    return z_przekladem(*(t.format(n=x.nazwa) for t in _ZROBIONE))


def _podglad_z_bazy(p: Praca, a: dict) -> Podglad:
    x = _z_karty(a)
    if x.zakres not in _TERAZ:
        raise _blad(_NIE_MA)
    return _podglad(x)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Zgoda człowieka na udostępnienie specjalisty całemu zespołowi. Kartę tworzy tylko OpenKamil.",
            {"specjalista": ("integer", True, "numer specjalisty")},
            _wykonaj,
            w_katalogu=True,
            podglad=_podglad_z_bazy,
            tylko_karta=True,
            skutek=zgody.Skutek(wybor="kto to zobaczy, wybierasz na karcie"),
            wraca=False,  # kliknięcie jest już wynikiem
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]
