"""Czy słowa osoby pozwalają dopisać coś z rozmowy prywatnej albo zamkniętej do listy, którą widzi cały zespół.

To, co osoba pisze Kamilowi prywatnie, zostaje u niej, dopóki sama nie wskaże wspólnego miejsca. Do listy wpisuje się
seriami („dopisz do reklamacji Nowaka”, „i jeszcze Kowalska, 120 zł”), więc wskazanie z chwili przed tą wiadomością
dalej obowiązuje, a nazwa może paść w środku zdania. Wskazaniem jest też odpowiedź kliknięta na karcie pytań."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TYPE_CHECKING

from openkamil import dla_zespolu, jezyk, pamiec, pamiec_tekst, pytania, wlasne_slowa, wspolna_lista
from openkamil.listy import Widok
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.specjalisci_slowa import _NIE_DO_NIEGO, _to_samo

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

SERIA = 5  # tyle ostatnich wiadomości osoby to jeszcze jedna seria wpisów
_NA_LISTE = re.compile(
    r"\b(?:do|na|w|to|on|in) (?:(?:tej|ta|te|naszej|wspolnej|the|our|this|that|my) )?"
    r"(?:list[eay]|liscie|tabel[iek]|tabelce|spisu?|spisie|rejestru?|rejestrze|list|table|register)\b"
)
_ODMOWA = re.compile(
    r"\bnie (?:na|do|w|dopisuj|wpisuj|dodawaj|zapisuj|wrzucaj)\b"
    r"|\bzostaw to (?:tu|tutaj|u mnie)\b|\b(?:leave|keep) (?:it|this) here\b"
    r"|\b(?:don.?t|do not|not) (?:add|save|put|write|on|to|in)\b"
)
_ZNAKI = re.compile(r"\w+|[^\w\s]")
_CUDZYSLOW = re.compile(r"[„”\"“«»*_]")
_ZDANIA = re.compile(r"\n+|(?<=[.!?;])\s+")


def _wlasne(tekst: str) -> tuple[str, ...]:
    """Co osoba mówi od siebie: krótka wiadomość cała, przy wklejonym materiale tylko prośba nad nim i pod nim."""
    t = _CUDZYSLOW.sub(" ", tekst or "").strip()
    return (t,) if t and "\n" not in t and len(t) <= pamiec.MAX_WLASNYCH else pamiec._prosby(t)


def _nazwana(prosba: str, nazwa: str) -> bool:
    """Pada słowo z nazwy listy w dowolnym przypadku. „Ania z magazynu…” to nie lista „Magazyn”."""
    szukane = [s for s in pamiec_tekst.slowa(nazwa) if len(s) >= 4] or pamiec_tekst.slowa(nazwa)
    znaki = _ZNAKI.findall(pamiec_tekst.bez_ogonkow(prosba))
    return any(
        any(_to_samo(z, s) for s in szukane) and not (i and znaki[i - 1] in _NIE_DO_NIEGO) for i, z in enumerate(znaki)
    )


# Co na karcie mówi, że listę widzi zespół, i co sprawia, że „tak” nie jest już zgodą na to jedno.
_ZESPOL = re.compile(rf"\b(?:{wspolna_lista._WSZYSCY}|{wspolna_lista._KOMU}|{wspolna_lista._TEAM})\b")
_WIDZI = re.compile(r"\b(?:widz\w+|zobacz\w+|widoczn\w+|wspoln\w+|udostepn\w+|sees?|seen|visible|shared?|view)\b")
_NIE_WPROST = re.compile(
    r"\b(?:nie|not|no|never|nikt|nobody|bez|without|poza|oprocz|except|tylko|only|just|prywat\w+|private\w*"
    r"|albo|lub|or)\b|n't\b|(?<=[\w,;] )czy\b"
)
_W_CUDZYSLOWIE = re.compile(r"„[^”\"]*[”\"]|“[^”]*”|\"[^\"]*\"|«[^»]*»")
_LISTA = re.compile(rf"(?:{wspolna_lista.LISTA}|liscie|listach|lists?)")
_PRZED_NAZWA = frozenset(
    "wspolna wspolnej wspolny zespolu zespolowa zespolowej firmowa firmowej firmy o nazwie pod nazwa named called".split()
)
_OD_NAZWY = frozenset("the our your this that a an shared team company to on in from into do na w z".split())
_PO_NAZWIE = frozenset(
    "ktora ktorej ktory ktore widoczna widocznej zeby aby widzi zobaczy which that so visible".split()
)


class ZKarty(str):
    """Odpowiedź z karty pytań razem z pytaniem: samo „tak” znaczy to, o co Kamil pytał."""

    pytanie: str
    napisane: str  # co osoba napisała zamiast kliknąć; puste, gdy odpowiedź jest na samej karcie

    def __new__(cls, odpowiedz: str, pytanie: str, napisane: str = "") -> ZKarty:
        x = super().__new__(cls, odpowiedz)
        x.pytanie, x.napisane = pytanie, napisane
        return x


def _nazwa_w(tekst: str, nazwa: str) -> bool:
    """Czy tekst Kamila nazywa tę listę całą nazwą, i to przy słowie „lista”: obok w pytaniu jest treść wpisu
    („Reklamacja Nowaka” to nie lista „Reklamacje”), a „Awarie w hotelach” to nie lista „Awarie”."""
    n = [z for z in _ZNAKI.findall(pamiec_tekst.bez_ogonkow(nazwa)) if z[0].isalnum()]
    znaki = _ZNAKI.findall(pamiec_tekst.bez_ogonkow(tekst))
    w = [i for i, z in enumerate(znaki) if z[0].isalnum()]
    if not n:
        return False
    for k in range(len(w) - len(n) + 1):
        if not all(_to_samo(znaki[i], s) for i, s in zip(w[k:], n, strict=False)):
            continue
        od, do = w[k], w[k + len(n) - 1]
        przed, po = znaki[od - 1] if od else "", znaki[do + 1] if do + 1 < len(znaki) else ""
        w_cudzyslowie = bool(_CUDZYSLOW.fullmatch(przed)) and bool(_CUDZYSLOW.fullmatch(po))
        j = k - 1
        while j >= 0 and znaki[w[j]] in _PRZED_NAZWA:
            j -= 1
        # Między „listą” a nazwą nie może stać nic poza cudzysłowem: po dwukropku zaczyna się treść wpisu.
        ciag = all(_CUDZYSLOW.fullmatch(z) or z in _PRZED_NAZWA for z in znaki[w[j] + 1 : od]) if j >= 0 else False
        lista_przed = ciag and bool(_LISTA.fullmatch(znaki[w[j]]))
        lista_po = k + len(n) < len(w) and bool(_LISTA.fullmatch(znaki[w[k + len(n)]]))
        lista_w_nazwie = any(_LISTA.fullmatch(s) for s in n)
        koniec = not po or not po[0].isalnum() or po in _PO_NAZWIE or lista_po
        poczatek = not przed or not przed[0].isalnum() or przed in _OD_NAZWY | _PRZED_NAZWA or lista_przed
        if (lista_przed or lista_po or lista_w_nazwie) and (w_cudzyslowie or (koniec and poczatek)):
            return True
    return False


def _z_karty(o: ZKarty, nazwa: str) -> bool | None:
    """Czy odpowiedź na karcie pozwala na wpis na tę listę: True albo False, gdy karta pytała o nią, a osoba po prostu
    się zgodziła albo odmówiła; None, gdy z karty to nie wynika i decydują własne słowa osoby."""
    pyta = " ".join(_W_CUDZYSLOWIE.sub(" x ", pamiec_tekst.bez_ogonkow(o.pytanie)).replace("’", "'").split())
    tak = wlasne_slowa.sama_zgoda(o.napisane or o, odpowiedz=o if o.napisane else "", pytanie=pyta)
    nie = wlasne_slowa.sama_odmowa(o.napisane) if o.napisane else wlasne_slowa.zaczyna_sie_od_odmowy(o)
    if not tak and not nie:
        return None
    nazywa = _nazwa_w(o.pytanie, nazwa) or _nazwa_w(o, nazwa)
    zespol = bool(_ZESPOL.search(pyta) and _WIDZI.search(pyta))
    if nie:
        return False if nazywa or zespol else None
    return True if nazywa and zespol and not _NIE_WPROST.search(pyta) else None


def _polecenia(p: Praca, nr: int) -> tuple[str, ...]:
    """O co osoba prosiła w stałym zadaniu, zdanie po zdaniu: to instrukcja, więc długa nie jest wklejonym materiałem."""
    from openkamil.rutyny import zrodla_zalozenia

    teksty = (*zrodla_zalozenia.slowa_osoby(nr), *p.slowa, *pytania.bez_pytan(p.zadanie or ""))
    zdania = (z for t in teksty for z in _ZDANIA.split(t or "") if z.strip())
    return tuple(sorted(zdania, key=lambda z: not pamiec.zastrzega((z,))))  # zastrzeżenie dotyczy całego zadania


def slowa(p: Praca) -> tuple[str, ...]:
    """Słowa, które decydują. Uruchomienie stałego zadania nie ma świeżych: liczy się to, o co osoba w nim prosiła."""
    from openkamil import listy_narzedzia
    from openkamil.rutyny import zrodla_wysylki

    if (nr := zrodla_wysylki.zadanie(p)) is not None:
        return _polecenia(p, nr)
    moje = listy_narzedzia._slowa(p)[:SERIA]
    # Kliknięta odpowiedź to wybór miejsca. Bez słów osoby (zleca ktoś inny) nic nie znaczy, tak jak w pytania.py.
    return (*(ZKarty(o, q, n) for q, o, n in pytania.z_karty(p.zadanie)), *moje) if moje else ()


def widzi_wiecej_osob(g: Gdzie, w: Widok) -> bool:
    """Lista jest zespołu, a rozmowa nie: tego, co się tu pisze, reszta zespołu jeszcze nie widzi."""
    return w.zakres == "zespol" and (g.prywatna or g.widzowie is not None)


def wolno(g: Gdzie, w: Widok, slowa: Iterable[str]) -> bool:
    """Czy treść z tej rozmowy może trafić na listę `w`. `slowa`: własne wiadomości osoby od najnowszej."""
    if not widzi_wiecej_osob(g, w):  # także okno aplikacji: właściciel prosi sam
        return True
    for tekst in slowa:
        if isinstance(tekst, ZKarty):
            if (zgoda := _z_karty(tekst, w.nazwa)) is not None:
                return zgoda
            if tekst.napisane:  # nie kliknięcie: te słowa stoją dalej, przy wiadomościach osoby
                continue
        prosby = _wlasne(tekst)
        if pamiec.zastrzega((tekst,)) or any(_ODMOWA.search(pamiec_tekst.bez_ogonkow(x)) for x in prosby):
            return False
        for x in prosby:
            if dla_zespolu.wprost(x) or _NA_LISTE.search(pamiec_tekst.bez_ogonkow(x)) or _nazwana(x, w.nazwa):
                return True
    return False


def sprawdz(g: Gdzie, w: Widok, slowa: Iterable[str]) -> None:
    """Pilnuje tego każdy zapis nowej treści na liście (listy.zapisz, listy.zmien), kimkolwiek jest wołający."""
    slowa = tuple(slowa)
    if wolno(g, w, slowa):
        return
    en = jezyk.pisze_po_angielsku([t for t in slowa if not isinstance(t, ZKarty)])  # przyciski w języku osoby
    tak = f"Yes, on the {w.nazwa} list" if en else f"Tak, na listę {w.nazwa}"
    if g.prywatna:
        rozmowa, nie = "prywatna", "No, just for me" if en else "Nie, tylko dla mnie"
        inaczej = "Gdy to sprawa tylko tej osoby, zapisz ją na jej prywatnej liście (lista_zaloz, zakres osoba)"
    else:
        rozmowa, nie = "zamknięta", "No, keep it here" if en else "Nie, zostaw to tutaj"
        inaczej = (
            "Gdy to sprawa tylko tej rozmowy, załóż w niej osobną listę (lista_zaloz): zobaczą ją tylko osoby stąd"
        )
    raise BladPamieci(
        f"nic nie zapisałem: listę „{w.nazwa}” widzi cały zespół, a to rozmowa {rozmowa} i osoba nie wskazała tej "
        "listy. Jak dalej: jeśli o nią chodzi, zapytaj osobę przez pytania_zadaj: jedno pytanie z nazwą tej "
        f"listy, z tym, że widzi ją cały zespół, i z dokładną treścią wpisu, z odpowiedziami „{tak}” i „{nie}”, a potem "
        f"zapisz. {inaczej} albo zrób to, o co prosiła, bez listy"
    )
