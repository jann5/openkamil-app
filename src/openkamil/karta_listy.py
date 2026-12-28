"""Karta „kto widzi tę listę”: droga dalej, gdy program nie rozpoznał w słowach osoby zgody na pokazanie listy zespołowi.

O tym, że prywatną listę zobaczy zespół, decyduje osoba, nie model. Jej słów nie da się rozpoznać w każdym języku i
sformułowaniu, więc zamiast kazać jej napisać właściwe zdanie, program sam pokazuje jej pytanie z dwoma przyciskami.
Kliknięcie jest zgodą i zmienia listę od razu. Do tego czasu lista zostaje taka, jaka jest.

Bez osoby, która może kliknąć (stałe zadanie, pomocnik, zlecenie kogoś innego), karty nie ma i nic się nie zmienia."""

from __future__ import annotations

from typing import TYPE_CHECKING

from openkamil import dla_zespolu, dwa_teksty, listy, pamiec, powtorki, seria, szkice, zgody
from openkamil.db import sesja
from openkamil.db.modele import Lista
from openkamil.jezyk_okna import z_przekladem
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad
from openkamil.zgoda_dostawcy import jest_czlowiek

if TYPE_CHECKING:
    from openkamil import specjalisci
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "lista_kto_widzi"
ZESPOL = "zespol"
STAD = "_stad"  # w argumentach karty: kto widział listę, gdy karta powstała (zakres, klucz)

_TYTUL = ("Czy listę „{n}” ma widzieć cały zespół?", "Should the whole team see the “{n}” list?")
_TERAZ = {
    "osoba": ("Teraz widzisz ją tylko Ty.", "Right now only you can see it."),
    "rozmowa": (
        "Teraz widzą ją tylko osoby z tej zamkniętej rozmowy.",
        "Right now only the people in this private conversation can see it.",
    ),
}
_PO = (
    "Jeśli się zgodzisz, każdy w zespole zobaczy całą listę, także wcześniejsze wpisy, i będzie mógł do niej dopisywać. "
    "Potem możesz to cofnąć.",
    "If you agree, everyone on the team will see the whole list, including earlier entries, and can add to it. You can "
    "undo this later.",
)
_CALY = ("Dla całego zespołu", "For the whole team")
_ODMOWA = {"osoba": ("Tylko dla mnie", "Only for me"), "rozmowa": ("Tylko dla osób stąd", "Only for people here")}
_BEZ_ZMIAN = {
    "osoba": ("Listę „{n}” dalej widzisz tylko Ty.", "Only you can still see the “{n}” list."),
    "rozmowa": (
        "Listę „{n}” dalej widzą tylko osoby z tej rozmowy.",
        "Only the people in this conversation can still see the “{n}” list.",
    ),
}
_ZROBIONE = ("Listę „{n}” widzi teraz cały zespół.", "The whole team can see the “{n}” list now.")
_NIE_MA = (
    "tej listy już nie ma. Napisz, jaką listę zespołu mam założyć",
    "that list no longer exists. Tell me which team list to create",
)
_ZAJETA = (
    "zespół ma już inną listę „{n}”. Napisz, czy przenieść do niej wpisy, czy nazwać tę inaczej",
    "the team already has another “{n}” list. Tell me whether to move the entries there or rename this one",
)


def _blad(tekst: tuple[str, str], n: str) -> BladPamieci:
    return BladPamieci(z_przekladem(*(t.format(n=n) for t in tekst)))


def _podglad(w: listy.Widok) -> Podglad:
    return szkice.w_obu(lambda en: _w_jednym(w, en))


def _w_jednym(w: listy.Widok, en: bool) -> Podglad:
    return Podglad(
        _TYTUL[en].format(n=w.nazwa),
        f"{_TERAZ[w.zakres][en]} {_PO[en]}",
        wybory=((ZESPOL, _CALY[en]),),
        odmowa=_ODMOWA[w.zakres][en],
    )


def _zajeta(g: pamiec.Gdzie, w: listy.Widok) -> bool:
    return any(x.zakres == ZESPOL and seria.klucz(x.nazwa) == seria.klucz(w.nazwa) for x in listy.moje(g))


def zapytaj(p: Praca, w: listy.Widok) -> str:
    """Karta pod odpowiedzią, gdy jest kogo zapytać. Zwraca, co ma teraz zrobić Kamil."""
    kto = listy.KTO_WIDZI[w.zakres]
    if not jest_czlowiek(p):
        return (
            f"Lista „{w.nazwa}” nie jest wspólna: {kto}. O pokazaniu jej zespołowi decyduje osoba, a w tym zleceniu nie "
            "ma kogo zapytać. Napisz w wyniku, kto ją widzi i że może o to poprosić w rozmowie z Tobą."
        )
    if zastrzegla(p, w.nazwa, dla_zespolu.NOWA):
        return (
            f"Lista „{w.nazwa}” nie jest wspólna: {kto}. Osoba zastrzegła, że inni mają jej nie widzieć, więc tak "
            "zostaje. Powiedz jednym zdaniem, kto ją widzi, i nie pytaj o udostępnienie."
        )
    if _zajeta(p.gdzie, w):
        return (
            f"Lista „{w.nazwa}” nie jest wspólna ({kto}), bo zespół ma już inną listę o tej nazwie. Zapytaj osobę, czy "
            "wpisy mają trafić na tamtą (lista_zapisz), czy ta ma mieć inną nazwę (lista_zmien)."
        )
    wystaw(p, NAZWA, "lista", w, _podglad(w), _BEZ_ZMIAN[w.zakres][p.en].format(n=w.nazwa))
    return _co_dalej(w)


def zastrzegla(p: Praca, nazwa: str, rzecz: str) -> bool:
    """Osoba nie chce, żeby inni to widzieli, więc nie ma o co pytać. Gdy w tej samej wiadomości prosi też wprost o
    zespół, nie wiadomo, co jest treścią, a co zastrzeżeniem: wtedy rozstrzyga karta."""

    def zgoda(t: str) -> bool:
        return dla_zespolu.wprost(t, rzecz, nazwa) or dla_zespolu.wprost(t, rzecz)  # nowa rzecz: bez nazwy

    return pamiec.zastrzega(p.slowa, zgoda) and not pamiec.sprzeczne(p.slowa, zgoda)


def wystaw(p: Praca, narzedzie: str, pole: str, w: listy.Widok | specjalisci.Widok, podglad: Podglad, nie: str) -> None:
    """Karta „kto to widzi” pod odpowiedzią. `pole`: gdzie w jej argumentach stoi numer rzeczy, `nie`: tekst po odmowie."""
    from openkamil import narzedzia

    for sz in szkice.czekajace(p.zlecajacy):  # to samo pytanie wcześniej: ma być jedno, pod najnowszą odpowiedzią
        if sz.narzedzie != narzedzie or sz.argumenty.get(pole) != w.id:
            continue
        if sz.id in p.szkice:
            return
        szkice.wycofaj(sz.id, p.zlecajacy, "to samo pytanie stoi niżej")
    argumenty = {
        pole: w.id,
        STAD: [w.zakres, w.klucz],
        dwa_teksty.PO_ODMOWIE: nie,
        **powtorki.znacznik(p.zlecenie, f"{narzedzie}:{w.id}", p.aplikacja),
    }
    sz = szkice.zapisz(p.gdzie, p.zlecajacy, narzedzie, argumenty, podglad, p.miejsce, en=p.en)
    narzedzia._na_karte(p, narzedzia._po_nazwie(narzedzie), sz, "", podglad)


def _co_dalej(w: listy.Widok) -> str:
    return (
        f"Lista „{w.nazwa}” jest zapisana, ale jeszcze nie wspólna: {listy.KTO_WIDZI[w.zakres]}. Pod Twoją odpowiedzią "
        "stoi karta z pytaniem, czy ma ją widzieć cały zespół, i dwoma przyciskami. Kliknięcie zmieni to od razu. Powiedz "
        "jednym zdaniem, że wystarczy kliknąć. Nie pytaj o to sam i nie proś o napisanie żadnego zdania."
    )


def _wykonaj(p: Praca, a: dict) -> str:
    """Kliknięte „Dla całego zespołu”. Lista musi być ta sama i widziana przez te same osoby, co na karcie."""
    from openkamil import listy_narzedzia

    with sesja() as s:
        x = s.get(Lista, a["lista"])
        w = listy._widok(x) if x is not None and x.usunieta is None else None
    if w is None:
        raise _blad(_NIE_MA, "")
    if w.zakres != ZESPOL:
        if [w.zakres, w.klucz] != a.get(STAD):
            raise _blad(_NIE_MA, "")
        if _zajeta(p.gdzie, w):
            raise _blad(_ZAJETA, w.nazwa)
        listy.zmien(p.gdzie, w, dla_zespolu=True, slowa=())
        listy_narzedzia._tablica(w.id)
    return z_przekladem(*(t.format(n=w.nazwa) for t in _ZROBIONE))


def _podglad_z_bazy(p: Praca, a: dict) -> Podglad:
    with sesja() as s:
        x = s.get(Lista, a["lista"])
        if x is None or x.zakres not in _TERAZ:
            raise _blad(_NIE_MA, "")
        return _podglad(listy._widok(x))


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Zgoda człowieka na pokazanie listy całemu zespołowi. Kartę tworzy tylko OpenKamil.",
            {"lista": ("integer", True, "numer listy")},
            _wykonaj,
            w_katalogu=True,
            podglad=_podglad_z_bazy,
            tylko_karta=True,
            skutek=zgody.Skutek(wybor="kto to zobaczy, wybierasz na karcie"),
            wraca=False,  # kliknięcie jest już wynikiem
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]
