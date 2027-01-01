"""Odmowa, z której nie widać, o którą zgodę chodzi („Cofam zgodę”, „Nie, zawsze pytaj”), i powrót po odpowiedzi.

Dopóki osoba nie wskaże zgody, nie działa żadna, którą mogła mieć na myśli: także w następnych pracach czeka karta. Te
zgody są cofnięte ze znakiem, że to nie był jej wybór, więc po jej odpowiedzi wracają takie same: ten sam numer, zakres,
limity i licznik. Zgody cofnięte wprost, zastąpione albo po terminie tędy nie wracają."""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import zgoda_z_podpowiedzi, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.jezyk_okna import dwa
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.ktora_zgoda import Sprawa
    from openkamil.narzedzia import Praca

ZNAK = "niejasne:"  # w `cofnal`, a za nim rozmowa, w której padły te słowa
# Tyle Kamil sam pamięta w tej rozmowie, że czeka na odpowiedź. Przywrócić można i później.
PRZYPOMINA = timedelta(days=1)

JAK = (
    "Gdy osoba odpowie, przywróć to: zgoda_cofnij z jej odpowiedzią w cytat i numerami zgód w wroca (stałe zadania: "
    "wroca_zadania). Wrócą takie same, więc nie zapisuj ich od nowa"
)


@dataclass(frozen=True)
class Wstrzymane:
    zgody: tuple[zgody.Zgoda, ...] = ()
    zadania: tuple[int, ...] = ()  # stałe zadania, które wysyłały na same słowa z ich zakładania

    def __bool__(self) -> bool:
        return bool(self.zgody or self.zadania)


def cofnij(slowa: zgody.Slowa, sprawy: Iterable[Sprawa]) -> Wstrzymane:
    """Cofa wszystkie te sprawy tak, żeby po odpowiedzi osoby dało się przywrócić każdą osobno. Wstrzymane stałe zadanie
    też będzie pytać: po wznowieniu nie może wysłać czegoś samo."""
    from openkamil import rutyny, zakres_wpis

    sprawy = list(sprawy)
    numery = {n for x in sprawy for n in x.zgody}
    wstrzymane = {r["id"] for r in rutyny.lista(slowa.kto) if not r["aktywna"] and zakres_wpis.wynik_zadania(r["id"])}
    zadania = {x.zadanie for x in sprawy if x.zadanie is not None} | wstrzymane
    ze_slow = [nr for nr in sorted(zadania) if rutyny.KAZDE_MIEJSCE not in rutyny.bez_slow(nr)]
    zdjete = zgody.cofnij_opisane(slowa, numery, zadania)
    with sesja() as s:
        for z in zdjete:
            s.get(ZgodaStala, z.id).cofnal = f"{ZNAK}{slowa.rozmowa or ''}"[:160]
    for nr in ze_slow:
        rutyny.slowa_do_przywrocenia(nr)
    maja = {z.rutyna for z in zdjete}
    return Wstrzymane(tuple(zdjete), tuple(nr for nr in ze_slow if str(nr) not in maja))


def czekaja(kto: str, rozmowa: str | None = None) -> Wstrzymane:
    """Co może wrócić. `rozmowa`: tylko to, o co Kamil niedawno w niej zapytał."""
    from openkamil import rutyny

    zadania = {r["id"] for r in rutyny.lista(kto)}
    teraz = zgody._teraz()
    with sesja() as s:
        q = select(ZgodaStala).where(zgody._czyje(ZgodaStala.kto, kto), ZgodaStala.cofnal.startswith(ZNAK))
        nowe = {(z.rodzaj, z.odbiorcy, z.rutyna) for z in zgody._aktywne(s, kto)}  # osoba dała już taką samą od nowa
        wiersze = [
            z
            for z in s.scalars(q.order_by(ZgodaStala.id))
            if z.cofnieto is not None
            and (z.rodzaj, z.odbiorcy, z.rutyna) not in nowe
            and (z.wazna_do is None or zgody._utc(z.wazna_do) > teraz)
            and (not (z.rutyna or "").isdigit() or int(z.rutyna) in zadania)
            and (
                rozmowa is None
                or (z.cofnal == f"{ZNAK}{rozmowa}"[:160] and zgody._utc(z.cofnieto) > teraz - PRZYPOMINA)
            )
        ]
        widoki = tuple(zgody._widok(z) for z in wiersze)
    if rozmowa is not None and not widoki:
        return Wstrzymane()
    maja = {z.rutyna for z in widoki}
    return Wstrzymane(widoki, tuple(n for n in sorted(zadania) if str(n) not in maja and rutyny.slowa_czekaja(n)))


def lista(w: Wstrzymane) -> str:
    from openkamil import ktora_zgoda, rutyny

    wiersze = [f"zgoda nr {z.id}: {ktora_zgoda.opis(z)}" for z in w.zgody]
    wiersze += [f"stałe zadanie nr {n} „{(rutyny.jedna(n) or {}).get('nazwa', '')}”" for n in w.zadania]
    return "; ".join(wiersze[:15]) + (f"; i {len(wiersze) - 15} innych" if len(wiersze) > 15 else "")


def nazwy(w: Wstrzymane) -> list[str]:
    from openkamil import ktora_zgoda, rutyny

    return [ktora_zgoda.opis(z) for z in w.zgody] + [
        dwa("wyniki stałego zadania (zadanie „{}”)", (rutyny.jedna(n) or {}).get("nazwa", "")) for n in w.zadania
    ]


def powiedz(p: Praca, slowa: zgody.Slowa, sprawy: Iterable[Sprawa]) -> str:
    """Cofa i oddaje gotowe fakty dla modelu: co przestało działać i jak to przywrócić."""
    from openkamil import zgoda_a_czekajace

    w = cofnij(slowa, sprawy)
    p.pytaj_teraz = True
    p.niejasne_slowa.add(_slowa(slowa.tekst))
    p.cofniete_zgody += nazwy(w)
    return (
        "osoba chce, żeby ją pytać, ale nie widać, o którą z jej zgód chodzi. Dopóki nie powie, nie działa żadna z nich "
        f"i o każdą taką rzecz pytasz, także w następnych rozmowach: {lista(w)}. Powiedz jej jednym zdaniem, co przestało "
        f"działać (wymień wszystkie z nazwy, bez numerów), i zapytaj, co przywrócić. {JAK}."
        + zgoda_a_czekajace.nota(p, zgoda_a_czekajace.czekajace(w.zgody))
    )


def nota(p: Praca) -> str:
    """Dopisek na start następnej wiadomości w tej rozmowie: Kamil zapytał, co przywrócić, i czeka na odpowiedź."""
    from openkamil import karta_slowem

    if karta_slowem._nr(p.zlecenie) is None:  # to nie jest wiadomość od człowieka
        return ""
    s = zgody.Slowa.z_pracy(p, cale=True)
    if s is None or p.pytaj_teraz or not (w := czekaja(s.kto, s.rozmowa or "")):
        return ""
    return (
        f"\n\n[OpenKamil: po niejasnej odmowie tej osoby nie działa: {lista(w)}. Tylko gdy w tej wiadomości mówi, co ma "
        f"znowu działać albo o którą zgodę jej chodziło: {JAK}. W każdym innym razie o tym nie pisz.]"
    )


def _slowa(tekst: str) -> str:
    from openkamil.zgoda_cofnij import _slowa as zwykle

    return zwykle(tekst)


def _sama_odmowa(kto: str, cytat: str) -> bool:
    """„Nie, zawsze pytaj” nie mówi, co ma wrócić, a „cofnij tylko tę na #social” mówi."""
    z = zgody.rozpoznaj(zgody.Slowa(kto, cytat))
    return (
        z is not None
        and z.intencja == zgody.COFNIJ
        and not (z.rodzaje or z.rzecz or z.temat or zgody.numery_zgod(cytat) or zgody._ADRES.search(cytat))
    )


def _wracaja(w: Wstrzymane, numery: Collection[int], zadania: Collection[int]) -> Wstrzymane:
    zgody_ = tuple(z for z in w.zgody if z.id in set(numery) or (z.rutyna or "") in {str(n) for n in zadania})
    return Wstrzymane(zgody_, tuple(n for n in w.zadania if n in set(zadania)))


def ktore(kto: str, numery: Collection[int], zadania: Collection[int]) -> list[str]:
    """Co wróci po tych numerach: to samo, co zrobi `przywroc`."""
    return nazwy(_wracaja(czekaja(kto), numery, zadania))


def przywroc(
    p: Praca,
    kto: str,
    zrodlo: str,
    cytat: str,
    numery: Collection[int],
    zadania: Collection[int],
    *,
    z_karty: bool = False,
) -> str:
    """Wracają wskazane zgody. `zrodlo`: wiadomość osoby, w której wywołujący znalazł `cytat`. Prośba z podpowiedzi
    Kamila najpierw staje na karcie (`z_karty`: osoba ją kliknęła)."""
    from openkamil import rutyny

    w = czekaja(kto)
    moze = {z.id: z for z in w.zgody}
    ze_slow = {n for n in (*w.zadania, *(int(z.rutyna) for z in w.zgody if (z.rutyna or "").isdigit()))}
    if _slowa(zrodlo) in p.niejasne_slowa or _sama_odmowa(kto, cytat):
        raise BladPamieci("wroca: tymi słowami osoba odmówiła. Zapytaj ją, co przywrócić, i podaj jej odpowiedź")
    if obce := sorted((set(numery) - set(moze)) | (set(zadania) - ze_slow)):
        co = f" Wrócić może: {lista(w)}." if w else " Nic nie czeka na przywrócenie."
        raise BladPamieci(
            f"wroca: nr {', '.join(map(str, obce))} nie wraca tą drogą: osoba cofnęła to wprost, minął termin albo "
            f"coś to zastąpiło.{co} Nową zgodę zapisuje zadanie_zgoda"
        )
    if not z_karty and zgoda_z_podpowiedzi.ulozone(p, zrodlo, cytat, nazwy(w)):
        return zgoda_z_podpowiedzi.na_karte(
            p, "wroca", tekst=zrodlo, cytat=cytat, numery=sorted(set(numery)), zadania=sorted(set(zadania))
        )
    jest = _wracaja(w, numery, zadania)
    wracaja = list(jest.zgody)
    with sesja() as s:
        for z in w.zgody:
            wiersz: Any = s.get(ZgodaStala, z.id)
            if z in wracaja:
                wiersz.cofnieto = wiersz.cofnal = None
            else:
                wiersz.cofnal = ZNAK  # odpowiedź już padła: nie przypominaj, ale na prośbę dalej może wrócić
    for nr in {int(z.rutyna) for z in wracaja if (z.rutyna or "").isdigit()} | set(zadania):
        rutyny.wznow_slowa(nr)
    p.pytaj_teraz = False
    zostaly = czekaja(kto)
    przywrocone = nazwy(jest)
    p.cofniete_zgody = [x for x in p.cofniete_zgody if x not in przywrocone]
    return (
        f"Znowu działa bez pytania, tak jak przedtem: {'; '.join(przywrocone)}. "
        + (f"Dalej pytasz o: {'; '.join(nazwy(zostaly))}. " if zostaly else "")
        + "Powiedz to osobie jednym zdaniem."
    )
