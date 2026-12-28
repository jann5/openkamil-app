"""Kanał Slacka, na który Kamil ma pisać sam: sprawdzony, zanim zapisze zgodę albo zadanie na później.

Bez tego Kamil ogłasza „od teraz sam będę pisać na #ekipa”, a w dniu wpisu okazuje się, że takiego kanału nie ma. Czego
nie da się sprawdzić, tego nie blokujemy: zapis powstaje, a osoba czyta, że kanał jest niesprawdzony. W Teams kanału nie
wybiera się nazwą (Kamil pisze tam, gdzie go dodano), więc tego sprawdzenia nie ma."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openkamil.jezyk_okna import dwa
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.kanaly import slack_kanal
    from openkamil.narzedzia import Praca

PISZE = "slack_napisz"
_LINK = re.compile(r"<#[CG][A-Z0-9]{6,}(?:\|[^>]*)?>")
_NAZWA = re.compile(r"(?<![\w&/#=])#([^\W_](?:[\w.-]*\w)?)")
_KOLOR = re.compile(r"(?=.*\d)(?:[0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})", re.IGNORECASE)


@dataclass(frozen=True)
class Uwaga:
    """Co dopisać, gdy Slacka nie dało się zapytać. Puste: wszystko sprawdzone albo nie ma czego sprawdzać."""

    dla_modelu: str = ""
    dla_osoby: str = ""

    @property
    def calosc(self) -> str:
        """Do wyniku, po którym model sam pisze osobie."""
        return f"{self.dla_modelu} Dopisz osobie jednym zdaniem: {self.dla_osoby}" if self.dla_osoby else ""


def _stan(p: Praca, kanal: str) -> slack_kanal.Stan | None:
    """None: to nie kanał Slacka albo to rozmowa, w której ta osoba właśnie pisze."""
    from openkamil.kanaly import slack_kanal, slack_wpis
    from openkamil.narzedzia import _klucz_w_slacku

    try:
        c = slack_wpis.cel(kanal)
    except BladPamieci:
        return None
    if c.osoba or c.adres.startswith("D") or (p.miejsce is not None and p.miejsce.rozmowa == c.adres):
        return None
    kto = _klucz_w_slacku(p)
    klient = slack_wpis.klient(slack_wpis._zespol_z(kto))
    return slack_kanal.stan(klient, (kto or "").rpartition(":")[2], c)


def _pisze_w_slacku(p: Praca) -> bool:
    from openkamil.narzedzia import _po_nazwie

    return (p.miejsce is None or p.miejsce.kanal != "teams") and _po_nazwie(PISZE, p=p) is not None


def _sprawdz(p: Praca, kanaly: Iterable[str], zapytaj: str) -> Uwaga:
    from openkamil.kanaly import slack_dostep, slack_kanal, slack_wpis
    from openkamil.narzedzia import _klucz_w_slacku

    niesprawdzone = []
    for kanal in dict.fromkeys(kanaly):
        s = _stan(p, kanal)
        if s is None or s.co == slack_kanal.JEST:
            continue
        if s.co == slack_kanal.BRAK:
            raise BladPamieci(
                f"Kanału {s.cel.nazwa} nie ma w tym Slacku (albo jest prywatny i nie ma na nim Kamila albo tej osoby), "
                f"więc nic nie zapisałem. {slack_kanal.podpowiedz(s.cel.nazwa, s.kanaly)} {zapytaj}"
            )
        if s.co == slack_kanal.BEZ_KAMILA:
            if slack_dostep.wejdzie(slack_wpis.klient(slack_wpis._zespol_z(_klucz_w_slacku(p))), s.cel.adres):
                raise BladPamieci(
                    f"Kamila nie ma na kanale {s.cel.mrkdwn}, więc nic nie zapisałem. "
                    f"{slack_dostep.jak_wejsc(s.cel.mrkdwn)} {zapytaj}"
                )
            raise BladPamieci(
                f"Kamila nie ma na kanale {s.cel.mrkdwn}, więc nic nie zapisałem: wpis i tak by tam nie przeszedł. "
                f"Napisz osobie wprost, co zrobić: „Dodaj mnie na {s.cel.mrkdwn}: napisz na kanale /invite @Kamil, "
                f"potem napisz mi, że gotowe.” Gdy da znać, zapisz to od nowa. {zapytaj}"
            )
        niesprawdzone.append(s.cel.nazwa)
    if not niesprawdzone:
        return Uwaga()
    nazwy = ", ".join(niesprawdzone)
    return Uwaga(
        f" Kanał niesprawdzony: {nazwy}. Slack nie odpowiedział, czy taki kanał jest i czy Kamil na nim jest, więc nie "
        "obiecuj, że wpis tam dojdzie.",
        dwa("Nie mogę teraz sprawdzić w Slacku: {}. Nie wiem jeszcze, czy mogę tam pisać.", nazwy),
    )


def w_zgodzie(p: Praca, narzedzia: Iterable[str], komu: list[str]) -> tuple[list[str], Uwaga]:
    """Odbiorcy zgody, w tym kanał podany bez „#”, jeśli taki jest. Kanału nie ma: BladPamieci, zgoda nie powstaje."""
    from openkamil.kanaly import slack_kanal

    narzedzia = set(narzedzia)
    if PISZE not in narzedzia or not _pisze_w_slacku(p):
        return komu, Uwaga()
    wynik = []
    for k in (" ".join(str(x).split()) for x in komu):
        if narzedzia == {PISZE} and re.fullmatch(r"[^\W_][\w-]*", k) and not re.fullmatch(r"[UWCDG][A-Z0-9]{6,}", k):
            s = _stan(p, f"#{k}")
            if s is not None and s.co in (slack_kanal.JEST, slack_kanal.BEZ_KAMILA):
                k = f"#{k}"
        wynik.append(k)
    return wynik, _sprawdz(
        p,
        [k for k in wynik if k.startswith("#") or _LINK.fullmatch(k) or re.fullmatch(r"[CG][A-Z0-9]{6,}", k)],
        "Kanał wybiera osoba: zapytaj ją jednym zdaniem, na który pisać, i podaj z tej listy to, co pasuje.",
    )


def kanaly_w(tekst: str) -> list[str]:
    """Kanały nazwane w opisie zadania: <#C…|nazwa> i #nazwa, bez numerów (#12) i kolorów (#ff8800)."""
    bez = _LINK.sub(" ", tekst)
    nazwy = [n for n in _NAZWA.findall(bez) if not n.isdigit() and not _KOLOR.fullmatch(n)]
    return [*_LINK.findall(tekst), *(f"#{n}" for n in nazwy)]


def w_tresci(p: Praca, tekst: str) -> Uwaga:
    """To samo dla zadania na później: kanały z jego opisu. Kanału nie ma: BladPamieci, zadanie nie powstaje."""
    if not (kanaly := kanaly_w(tekst or "")) or not _pisze_w_slacku(p):
        return Uwaga()
    return _sprawdz(
        p,
        kanaly,
        "Gdy nie wiadomo, o który kanał chodzi, zapytaj osobę jednym zdaniem i podaj z tej listy to, co pasuje. Gdy to "
        "tag, a nie kanał, albo zadanie nic na nim nie robi, napisz to słowo bez „#”.",
    )
