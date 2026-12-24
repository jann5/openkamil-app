"""Podsumowanie zbierania odpowiedzi słowami (`**pogrubienie**`), wspólne dla komunikatorów i dla narzędzia Kamila.

Składa je kod: liczby i cytaty są dokładnie takie, jak odpowiedzi. Od modelu jest najwyżej część „Do decyzji”."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from openkamil import zbieranie
from openkamil.db.modele import OdpowiedzZbierania, RundaZbierania, Zbieranie
from openkamil.kanaly.slowa_kart import Lista, w_jezyku

MAX_CYTAT = 600
SKROCONE = "Dłuższe odpowiedzi są tu skrócone. Poproś mnie, a pokażę całe."
DOPISZE = "Kto odpisze później, tego odpowiedź dopiszę tutaj."
JEDNA_OSOBA = "Nie udało się zapytać: {} ({})"


def _imiona(osoby: Sequence[OdpowiedzZbierania]) -> str:
    return ", ".join(o.imie for o in osoby)


def skrot(tekst: str, ile: int) -> str:
    return tekst if len(tekst) <= ile else tekst[: ile - 1].rstrip() + "…"


def naglowek(z: Zbieranie, osoby: Sequence[OdpowiedzZbierania]) -> str:
    j = w_jezyku(Lista(z.en))
    sa = [o for o in osoby if o.stan == zbieranie.ODPOWIEDZ]
    ile = j("Odpowiedzi: {} z {}", len(sa), len(osoby)) if sa else j("Nikt jeszcze nie odpowiedział.")
    return f"**{skrot(z.pytanie, 600)}**\n{ile}"


def czesci(
    z: Zbieranie,
    r: RundaZbierania,
    osoby: Sequence[OdpowiedzZbierania],
    czysty: Callable[[str], str] = str,
    ile: int = MAX_CYTAT,
) -> list[str]:
    """Od tego, co wymaga człowieka, do szczegółów. `czysty`: jak pokazać cudze słowa w tym komunikatorze."""
    j = w_jezyku(Lista(z.en))
    wynik = [czysty(naglowek(z, osoby))]
    odp = [o for o in osoby if o.stan == zbieranie.ODPOWIEDZ]
    if r.decyzje:
        punkty = "\n".join(f"- {czysty(w)}" for w in r.decyzje.splitlines())
        wynik.append(f"**{j('Do decyzji')}**\n{punkty}")
    if opcje := zbieranie.opcje(z):
        linie = []
        for opcja in opcje:
            za = [o for o in odp if o.wybor == opcja]
            linie.append(f"**{czysty(opcja)}**: {len(za)}" + (f" ({_imiona(za)})" if za else ""))
        wynik.append("\n".join(linie))
    skrocone = False
    for o in odp:
        if tekst := zbieranie.slowa(o):
            skrocone |= len(tekst) > ile
            wybor = f" ({czysty(o.wybor)})" if o.wybor else ""
            wynik.append(f"**{o.imie}**{wybor}: {czysty(skrot(tekst, ile))}")
    reszta = []
    if czekamy := [o for o in osoby if o.stan in (zbieranie.CZEKA, zbieranie.PYTAM)]:
        reszta.append(j("Bez odpowiedzi: {}", _imiona(czekamy)))
    if odmowy := [o for o in osoby if o.stan == zbieranie.ODMOWA]:
        reszta.append(j("Nie chcą odpowiadać: {}", _imiona(odmowy)))
    for o in osoby:
        if o.stan in (zbieranie.NIE_DOSZLO, zbieranie.NOWA):
            reszta.append(j(JEDNA_OSOBA, o.imie, j(o.powod or "nie mogłem się połączyć")))
    if reszta:
        wynik.append("\n".join(reszta))
    dopiski = ([j(SKROCONE)] if skrocone else []) + ([j(DOPISZE)] if czekamy and r.zamknieta else [])
    if dopiski:
        wynik.append(" ".join(dopiski))
    return wynik
