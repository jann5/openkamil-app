"""„Nie wysyłaj nic, dopóki nie zatwierdzę” i „wysyłaj maile tylko po mojej zgodzie”: cofnięcie bez słów „pytaj” i
„bez pytania”. Po angielsku to samo ma `cofniecie_en`.

„Nie wysyłaj jej, dopóki nie zatwierdzę” mówi o jednej rzeczy z tej rozmowy (`jedna_rzecz`): ta czeka na kartę, a zgody
stałe na inne zadania zostają."""

from __future__ import annotations

import re
import unicodedata

from openkamil import cofniecie_o_czym as o_czym
from openkamil import wlasne_slowa
from openkamil.cofniecie_o_czym import Cofniecie

_ZGODA = r"(?:zgod|zatwierdz|akceptac|potwierdz|pozwolen)\w*"
_JA = (
    r"(?:zatwierdze|potwierdze|zaakceptuje|zgodze|pozwole|powiem|sprawdze|zobacze|przeczytam|przejrze|obejrze|napisze"
    r"|klikne|dam\s+(?:ci\s+)?(?:znac|zgod\w+|zielone)|(?:dostaniesz|bedziesz\s+mia[cl]\w*|masz)\s+(?:ode?\s+mnie\s+|"
    rf"moj\w+\s+)(?:\w+\s+)?{_ZGODA}|bedzie\s+mojej\s+{_ZGODA})"
)
_AZ = re.compile(rf"\b(?:dopoki|poki|zanim|az|dopok\w*)\b[^.!?\n;]{{0,40}}?\b{_JA}\b")
_TYLKO = re.compile(
    r"\b(?:tylko|dopiero|wylacznie)\b,?\s+(?:wtedy,?\s+)?(?:po|za|z|gdy|jak|kiedy|jesli|jezeli)\s+[^.!?\n;]{0,30}?"
    rf"(?:\bmo(?:ja|jej|im)\s+(?:\w+\s+)?{_ZGODA}|\b{_JA}\b|{_ZGODA}\s+przeze\s+mnie)"
)
_ZAKAZ = re.compile(r"\b(?:nie|nigdy)\s+(?=(\w+))")
_WOLNO = {"wolno", "moze", "mozesz", "maja", "chce", "powinno", "powinienes"}
_TO = set(
    "to tego te ta tej ten tych tym go jej je ja ich jego tamtego tamtej tamten it this that them these those".split()
)
_NIC = re.compile(r"^(?:nic|niczego|zadn\w*|anything|nothing|any|anyone|nobody)$")
_ZROB = set("draft prepare compose design generate build put make".split())
_RAZ_WYSLIJ = re.compile(r"^(?:wyslij|opublikuj|wrzuc|napisz|odpisz|przekaz|odpowiedz|zamiesc|udostepnij|przeslij)$")


def _bez_ogonkow(t: str) -> str:
    """Ten sam tekst, znak w znak, bez polskich ogonków."""
    return "".join(unicodedata.normalize("NFKD", z.replace("ł", "l"))[:1] or z for z in t.casefold())


def jedna_rzecz(fraza: str) -> bool:
    """„Nie wysyłaj [jej]”, „[wyślij tę ofertę] dopiero…”: jedna rzecz, a nie każda wysyłka."""
    s = o_czym.slowa(fraza)
    return not any(map(_NIC.match, s)) and (bool(_TO & set(s)) or any(map(_RAZ_WYSLIJ.match, s)))


def jej_z_tej_wiadomosci(przed: str, fraza: str) -> bool:
    """„Przygotuj ofertę, ale nie wysyłaj [jej] bez mojej zgody”: „jej” ma w tej wiadomości swoją rzecz. Samo „nie wysyłaj
    tego bez pytania” mówi o tym, co Kamil wysyła na stałe."""
    bez_frazy = przed.rstrip().removesuffix(fraza.rstrip())
    return jedna_rzecz(fraza) and any(wlasne_slowa.rozkaz(x) or x in _ZROB for x in o_czym.slowa(bez_frazy))


def _zabronione(czesc: str) -> str | None:
    """Czego zabrania ta część zdania: „nie [wysyłaj maili]”. None: niczego („nie wiem”)."""
    for m in _ZAKAZ.finditer(czesc):
        x = m[1]
        if wlasne_slowa.rozkaz(x) or re.search(r"(?:j|[ae]jcie|sz|[aeiuy]c)$", x) or x in _WOLNO:
            return czesc[m.end() :]
    return None


def cofniecia(tekst: str) -> list[Cofniecie]:
    t = _bez_ogonkow(str(tekst or ""))
    wynik = []

    def dodaj(ocena: tuple[str, tuple[str, ...]], fraza: str, od: int, do: int) -> None:
        wynik.append(Cofniecie(*ocena, fraza, o_czym.zdanie(t, od, do), jedna_rzecz(fraza), o_czym.czesc(t, od, do)))

    for m in _AZ.finditer(t):
        przed = o_czym.GRANICA.split(t[max(0, m.start() - o_czym.ZASIEG) : m.start()])[-1].rstrip(" ,")
        po = o_czym.CZESC.split(o_czym.GRANICA.split(t[m.end() : m.end() + o_czym.ZASIEG])[0].lstrip(" ,"))[0]
        zakaz = _zabronione(o_czym.CZESC.split(przed)[-1])
        if zakaz is None:
            zakaz = _zabronione(po)  # „dopóki nie zatwierdzę, nic nie wysyłaj”
        if zakaz is not None:
            dodaj(o_czym.ocen(zakaz, czynnosc=True), zakaz, m.start(), m.end())
    for m in _TYLKO.finditer(t):
        przed = o_czym.GRANICA.split(t[max(0, m.start() - o_czym.ZASIEG) : m.start()])[-1].rstrip(" ,")
        fraza = o_czym.CZESC.split(przed)[-1]
        if not fraza.strip():
            fraza = o_czym.CZESC.split(o_czym.GRANICA.split(t[m.end() : m.end() + o_czym.ZASIEG])[0])[0]
        if any(wlasne_slowa.rozkaz(x) or re.search(r"(?:j|sz|[aeiuy]c)$", x) for x in o_czym.slowa(fraza)):
            dodaj(o_czym.ocen(fraza, czynnosc=True), fraza, m.start(), m.end())
        elif (ocena := o_czym.ocen(fraza))[0] in (o_czym.RZECZ, o_czym.WYSYLKA):  # „oferty tylko po mojej zgodzie”
            dodaj(ocena, fraza, m.start(), m.end())
    return wynik
