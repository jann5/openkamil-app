"""„Nie wysyłaj już na ten kanał”: osoba kończy zgodę na jedno miejsce, dopóki sama nie pozwoli od nowa.

Jednorazowe „nie wysyłaj” zatrzymuje tylko trwającą pracę (`pozniejsza_odmowa`). Tu chodzi o słowa na stałe: przeczenie
z „już”, „więcej” albo „nigdy”, albo „przestań wysyłać”, i miejsce, które program zna na pewno: nazwany kanał lub adres,
a „tu” i „ten kanał” to kanał, na którym osoba to pisze. Zapis to zwykła decyzja „pytaj”, więc słucha jej każda wysyłka,
także wpisy stałych zadań. Gdy miejsca nie widać albo w zdaniu jest coś jeszcze („raportów”, „po 18”), zapisuje model
narzędziem `zgoda_zapisz`, a program robi to sam dopiero wtedy, gdy model tego nie zrobi.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openkamil import decyzje, decyzje_opis, wlasne_slowa, zdjecie_zasady, zgody
from openkamil import pozniejsza_odmowa as po

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

_LUDZIE = re.compile(po._SKUTKI[zgody.R_LUDZIE])
_WYSYLKA = re.compile(_LUDZIE.pattern + "|" + po._PISZ)
_NIE = set("nie nigdy not never dont don't don’t no".split())
_NA_STALE = set("juz wiecej nigdy anymore never again".split())
_PRZESTAN = set("przestan przestancie skoncz stop quit".split())
# Ten jeden raz, ta jedna rzecz albo tylko do jakiejś pory: to nie jest koniec zgody na miejsce.
_TERAZ = set(
    "dzis dzisiaj jutro teraz razie jeszcze poki dopoki az do yet today tonight tomorrow now until till unless "
    "niz than jesli jezeli gdy gdyby kiedy if when tego to te ta tej ten je jej go it this that these those them".split()
)
_DO = r"(?:\b(?:na|w|do|on|in|into|to)\s+(?:the\s+)?)?"
_TUTAJ = re.compile(
    _DO + r"(?:\b(?:tu|tutaj|here)\b|\b(?:ten|tego|tym)\s+(?:kana[łl]\w*|miejscu)|\b(?:this|that)\s+channel\b)", re.I
)
_KANAL = re.compile(_DO + r"\b(?:kana[łl]\w*|channel)\b", re.I)
_GDZIE = re.compile(_DO + f"(?:{po._ADRES.pattern})", re.I)
_PUSTE = set("na w do z od the to on in at into nic niczego nikomu anything zadnych any".split())
_RZECZ = re.compile(r"(?:wpis|wiadomos|post|messag|mail|mejl)")
_O_PYTANIU = re.compile(r"\b(?:bez|without|pyta|ask|zgod|approv|confirm)", re.I)


@dataclass(frozen=True)
class Zdanie:
    czesc: str
    adresy: tuple[str, ...]
    tutaj: bool
    samo: bool  # w zdaniu nie ma nic poza odmową i miejscem


def zdania(tekst: str) -> list[Zdanie]:
    """Części wiadomości, które na stałe zabraniają wysyłać."""
    return [z for czesc, _ in po._czesci(zdjecie_zasady.bez_tresci(tekst)) if (z := _zdanie(czesc)) is not None]


def jest(tekst: str) -> bool:
    return bool(zdania(tekst))


def _zdanie(czesc: str) -> Zdanie | None:
    adresy = tuple(po._ADRES.findall(czesc))
    reszta = _GDZIE.sub(" ", czesc)
    tutaj = _TUTAJ.search(reszta) is not None
    if not adresy and not tutaj:
        return None  # samo „nie wysyłaj już” dotyczy trwającej pracy
    w = [po._norm(x) for x in re.findall(r"[\w'’]+", _KANAL.sub(" ", _TUTAJ.sub(" ", reszta)))]
    k = next((n for n, x in enumerate(w) if _WYSYLKA.match(x) and not po._OPIS.search(x)), None)
    if k is None or _O_PYTANIU.search(reszta) or set(w) & (_TERAZ | po._INNE) or set(w[:k]) & po._KTOS:
        return None
    przed = w[max(0, k - 4) : k]
    zakaz = bool(set(przed) & _NIE and set(w) & _NA_STALE) or bool(set(przed) & _PRZESTAN)
    if not zakaz:
        return None
    obce = [
        x
        for n, x in enumerate(w)
        if n != k and x not in _NIE | _NA_STALE | _PRZESTAN | _PUSTE | po._OBOK | po._ZLACZKI and not _RZECZ.match(x)
    ]
    if obce and not _LUDZIE.match(w[k]):
        return None  # „nie pisz już na #social po angielsku” mówi, jak pisać
    return Zdanie(czesc, adresy, tutaj, not obce)


def _miejsca(p: Praca, z: Zdanie) -> list[tuple[str, str]] | None:
    """(klucz, nazwa) każdego miejsca ze zdania. None: któregoś program nie zna na pewno."""
    from openkamil import zgoda_miejsca as zm

    if not z.adresy:
        if not z.tutaj or p.miejsce is None or p.miejsce.kanal == "aplikacja" or _prywatnie(p):
            return None
        m = zm._tutaj(p)
        return [(m.klucz, m.nazwa)]
    wynik = []
    for a in z.adresy:
        if wzmianka := zm._WZMIANKA.match(a):
            if wzmianka[1] != "#":
                return None
            nazwa, id_ = wzmianka[3] or "", wzmianka[2]
            nazwa = nazwa or zm._nazwa_kanalu(p, id_).lstrip("#")
        else:
            nazwa, id_ = a, ""
        if not nazwa:
            return None
        try:
            m = zm._mail(nazwa, "", z.czesc) if "@" in nazwa else zm._kanal(p, nazwa, id_)
        except ValueError:
            return None
        if m.klucz in zgody.wlasne(p.zlecajacy):
            return None  # do samej siebie: tu zgoda nie jest potrzebna
        wynik.append((m.klucz, m.nazwa))
    return wynik


def _prywatnie(p: Praca) -> bool:
    return bool(p.gdzie.prywatna)


def zapisz(p: Praca, tekst: str, *, wszystko: bool = False) -> tuple[str, str]:
    """Zapisuje odmowy z tych słów. Oddaje dopisek dla modelu i to, co z wiadomości zostało do przeczytania.
    `wszystko`: model nic nie zapisał, więc odmowa z dopowiedzeniem obejmuje całe miejsce."""
    zostaje, opisy = wlasne_slowa.wlasne(tekst), []
    for z in zdania(tekst):
        if not (z.samo or wszystko) or not (miejsca := _miejsca(p, z)):
            continue
        for klucz, nazwa in miejsca:
            if opis := _jedna(p, tekst, z.czesc, klucz, nazwa):
                opisy.append(opis)
        zostaje = zostaje.replace(z.czesc, " ")
    if not opisy:
        return "", zostaje
    return (
        f"\n\n[OpenKamil: zapisane, to już działa: {'; '.join(opisy)}. Stałe zadania i inne wysyłki w to miejsce "
        "pokażą tej osobie kartę, dopóki sama nie pozwoli od nowa. Powiedz jej to jednym zdaniem.]",
        zostaje,
    )


def _jedna(p: Praca, tekst: str, cytat: str, klucz: str, nazwa: str) -> str:
    from openkamil import zgoda_powrot, zgoda_zapisz

    w = decyzje.Wpis(
        p.zlecajacy,
        decyzje.WYSYLKA,
        klucz,
        decyzje.PYTAJ,
        nazwa,
        cytat=" ".join(cytat.split())[:300],
        udzielil=p.zlecajacy,
        zespol=p.miejsce.zespol if p.miejsce is not None else None,
        utworzono=zgoda_zapisz.kiedy(p, tekst),
    )
    with zgoda_powrot.zapamietaj(p, p.zlecajacy, tekst):
        try:
            zapisana = decyzje.zapisz(w)
        except decyzje.Nieaktualna:  # wznowiona praca niesie starsze słowa, a osoba zdążyła pozwolić od nowa
            return ""
        zgoda_powrot.dolacz_decyzje(p, p.zlecajacy, tekst, [zapisana.id])
    opis = str(decyzje_opis.opis(zapisana))
    p.cofniete_zgody += [
        str(decyzje_opis.opis(x)) for x in decyzje.zastapione(zapisana.id) if x.decyzja != zapisana.decyzja
    ] or [opis]
    return opis
