"""Prawda o zgodzie na stałe zadanie w wynikach narzędzi.

Osoba cofa zgodę, a potem znów pisze „nie pytaj mnie o te wpisy”. Wtedy:
- zgoda powstaje, choć nowe słowa nie powtarzają kanału: miejsca, które osoba już temu zadaniu podała, zostają (`miejsca`),
- treść zadania, która po cofnięciu każe pytać, nie wygrywa z nowszą zgodą (`o_tresci`, `w_uruchomieniu`),
- gdy zgody nie ma, narzędzie mówi to wprost i podaje dalszą drogę: lista zgód, zatwierdzenie karty i notatka w pamięci
  nie wyglądają jak zgoda (`lista`, `po_kartach`, `po_notatce`)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import karta_zbiorcza, szkice, wlasne_slowa, zakres, zakres_wpis, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta, Rutyna, ZgodaStala

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

MIEJSCA = "rutyna_miejsca:{}"  # kanały, które osoba podała temu zadaniu, zanim zmieniła jego treść
TRESC = "rutyna_zgoda:{}"  # skrót treści zadania z chwili zgody: czy zdanie „najpierw pokaż” jest starsze od niej
MAX_ZADAN = 15

ZAPISZ = (
    "zapisz zgodę narzędziem zadanie_zgoda (cytat: słowa osoby, dzialania, {}). Dopóki wynik nie powie „Zapisane, zgoda "
    "nr…”, nie mów osobie, że coś pójdzie samo"
)


def klucze(id_: int) -> tuple[str, str]:
    """Zapisy, które znikają razem z zadaniem."""
    return MIEJSCA.format(id_), TRESC.format(id_)


# --- miejsca zadania ---------------------------------------------------------------------------------------------------
def zachowaj_miejsca(s: Any, id_: int, miejsca: Iterable[str]) -> None:
    """Nowa treść zastępuje słowa osoby o zadaniu („pytaj mnie o te wpisy” nie powtarza kanału), a miejsce zostaje."""
    if lista := list(dict.fromkeys(miejsca)):
        s.merge(Meta(klucz=MIEJSCA.format(id_), wartosc=json.dumps(lista)))


def miejsca(s: Any, r: Rutyna, kto: str) -> list[str]:
    """Kanały, które osoba wcześniej podała temu zadaniu: w słowach sprzed zmiany treści albo w dawnej zgodzie na nie.
    Numer usuniętego zadania dostaje czasem nowe, więc zgody sprzed założenia tego zadania się nie liczą."""
    m = s.get(Meta, MIEJSCA.format(r.id))
    wynik = list(json.loads(m.wartosc)) if m is not None else []
    q = select(ZgodaStala.odbiorcy).where(
        ZgodaStala.kto == kto,
        ZgodaStala.rutyna == str(r.id),
        ZgodaStala.rodzaj == zakres.RODZAJ,
        ZgodaStala.utworzono >= r.utworzono,
    )
    for odbiorcy in s.scalars(q.order_by(ZgodaStala.id.desc())):
        wynik += [o for o in json.loads(odbiorcy) if o.startswith(("slack:", "#"))]
    return list(dict.fromkeys(wynik))


# --- treść zadania a zgoda -----------------------------------------------------------------------------------------------
_CZYJA = r"(?:(?!bez\b|without\b)[\w-]+ ){0,3}?"
_KAZE_PYTAC = re.compile(
    r"\bnajpierw_pokaz\s*[=:]\s*(?:true|prawda|tak)\b|"
    rf"\bbez {_CZYJA}(?:zatwierdz|zgod|akcept|potwierdz|pytani)\w*|"
    rf"\b(?:czeka\w*|poczeka\w*|dopiero po|wymaga\w*) (?:na )?{_CZYJA}(?:zatwierdz|zgod|zgode|akcept|potwierdz)\w*|"
    rf"\bnajpierw {_CZYJA}(?:poka|zapyta|spyta|pytaj|przedstaw)\w*(?: {_CZYJA}(?:osob|zlecaj|wlascic|do akcept|o zgod)\w*)?|"
    r"\b(?:pytaj|zapytaj|spytaj|pokaz|pokazuj) (?:\w+ ){0,3}(?:o zgode|przed|zanim|najpierw)\b|"
    rf"\bwithout {_CZYJA}(?:approval|permission|consent|confirmation|asking|checking|ok)\b|"
    rf"\b(?:wait for|only after|needs?|requires?) {_CZYJA}(?:approval|permission|consent|confirmation)\b|"
    r"\b(?:ask|show|check with) (?:\w+ ){0,4}(?:first|before)\b|\bfirst (?:ask|show|check with)\b",
    re.I,
)
_WYJATEK = re.compile(r"\b(?:ale|oprocz|poza|minus|z wyjatkiem|chyba ze|tylko|but|except|unless|only)\b", re.I)
_CUDZE = re.compile(r"„[^”]*”|“[^”]*”|\"[^\"]*\"|«[^»]*»")  # treść wpisu to nie polecenie
_ZDANIA = re.compile(r"(?<=[.!?])\s+|\n+")


def _kaze_pytac(tresc: str) -> list[str]:
    """Zdania zadania, które każą pokazać wpis albo zapytać przed wysłaniem, bez wyjątków dla wybranych rzeczy."""
    wynik = []
    for zdanie in _ZDANIA.split(tresc):
        t = wlasne_slowa._norm(_CUDZE.sub("", zdanie))
        if _KAZE_PYTAC.search(t) and not _WYJATEK.search(t) and not zakres_wpis.samodzielnie(t):
            wynik.append(" ".join(zdanie.split()))
    return wynik


def _skrot(tresc: str) -> str:
    return hashlib.sha256(tresc.encode()).hexdigest()[:16]


def zapamietaj_tresc(s: Any, id_: int) -> None:
    """Przy każdej zgodzie na zadanie: jaką treść wtedy miało."""
    if (r := s.get(Rutyna, id_)) is not None:
        s.merge(Meta(klucz=TRESC.format(id_), wartosc=_skrot(r.tresc)))


def _tresc(id_: int) -> tuple[str, bool]:
    """(treść zadania, czy jest ta sama co w chwili zgody)."""
    with sesja() as s:
        r, m = s.get(Rutyna, id_), s.get(Meta, TRESC.format(id_))
        return ("", False) if r is None else (r.tresc, m is not None and m.wartosc == _skrot(r.tresc))


def o_tresci(id_: int) -> str:
    """Po zapisaniu zgody: treść zadania dalej każe pytać, więc w następnym uruchomieniu wpis znów stanąłby na karcie."""
    if not (zdania := _kaze_pytac(_tresc(id_)[0])):
        return ""
    return (
        f" Treść stałego zadania nr {id_} dalej każe pytać: „{' '.join(zdania)}” To jest sprzed tej zgody. Popraw treść "
        f"teraz: rutyna_zmien (akcja: zmien, numer: {id_}, prosba: te same słowa osoby, tresc: całe zadanie bez tego). "
        "Zostaw w niej tylko wyjątki, które osoba postawiła dla wybranych rzeczy i których teraz nie zniosła."
    )


def kaze_pytac(id_: int) -> bool:
    """Czy obecna treść stałego zadania każe pytać, a osoba nie dała potem na nie zgody."""
    tresc, ta_sama = _tresc(id_)
    return not ta_sama and bool(_kaze_pytac(tresc))


def w_uruchomieniu(id_: int) -> str:
    """Do polecenia uruchomienia, gdy treść każąca pytać jest starsza od zgody. Treść zmieniona po zgodzie obowiązuje."""
    tresc, ta_sama = _tresc(id_)
    if not ta_sama or not (zdania := _kaze_pytac(tresc)):
        return ""
    return (
        f" W treści zadania jest: „{' '.join(zdania)}” To zdanie jest sprzed tej zgody i już nie obowiązuje: nie ustawiaj "
        "przez nie najpierw_pokaz i nie pytaj. Zostają wyjątki dla wybranych rzeczy (np. „oferty najpierw mi pokaż”)."
    )


def o_tematach(z: zgody.Zgoda) -> str:
    """Po zapisaniu zgody: tematy, o które osoba kazała pytać i których teraz nie nazwała."""
    if not (tematy := _tematy(z)):
        return ""
    return (
        f" O jedno dalej pytasz, bo osoba tak wcześniej chciała: {tematy}. Powiedz jej to; zniesie to jej zdanie, które "
        "samo nazywa ten temat."
    )


def _tematy(z: zgody.Zgoda) -> str:
    return ", ".join(sorted(k.removeprefix(zgody.PYTAJ_O) for k in z.klasy if k.startswith(zgody.PYTAJ_O)))


# --- gdy zgody nie ma ----------------------------------------------------------------------------------------------------
def _bez_pytania(p: Praca) -> bool:
    """Osoba w tej wiadomości mówi, żeby nie pytać."""
    return (
        bool(p.slowa)
        and not p.przeglad
        and p.rutyna is None
        and zakres_wpis.samodzielnie(wlasne_slowa.wlasne(p.slowa[0]))
    )


def _zapisana_teraz(p: Praca) -> bool:
    with sesja() as s:
        q = select(ZgodaStala.id).where(
            ZgodaStala.kto.in_({p.zlecajacy, zakres.osoba(p)}),
            ZgodaStala.cofnieto.is_(None),
            ZgodaStala.utworzono >= p.start,
        )
        return s.scalars(q.limit(1)).first() is not None


def gdzie(z: zgody.Zgoda, zakresy: dict[int, zakres.Zakres]) -> str:
    return _obejmuje(z, zakresy) + (f"; dalej pyta o: {tematy}" if (tematy := _tematy(z)) else "")


def _obejmuje(z: zgody.Zgoda, zakresy: dict[int, zakres.Zakres]) -> str:
    """„; działa tylko w stałym zadaniu nr 3 „kawa””: zgoda jednego zadania wygląda na liście jak zgoda na cały kanał."""
    if z.rutyna is not None:
        with sesja() as s:
            r = s.get(Rutyna, int(z.rutyna)) if z.rutyna.isdigit() else None
            nazwa = f" „{r.nazwa}”" if r is not None else ""
        return f"; obejmuje tylko stałe zadanie nr {z.rutyna}{nazwa}"
    if (x := zakresy.get(z.id)) is not None and not x.na_stale:
        return "; obejmuje tylko rozmowę, w której powstała"
    return ""


def _pyta(id_: int) -> bool:
    """Czy to zadanie zapyta przed zwykłym wpisem albo mailem do innych."""
    w = zakres_wpis.wynik_zadania(id_)
    if w is not None and not zgody.ocen(w[0]).sam:
        return True
    kto, kanaly = zakres_wpis._miejsca_ze_slow(id_)
    with sesja() as s:
        wiersze = [x for x in zgody._aktywne(s, kto, zakres.RODZAJ) if x.rutyna in (None, str(id_))] if kanaly else []
        moje = [z for x in wiersze if (z := zakres._wczytaj(s, x)) is not None and (z.zgoda.rutyna or z.na_stale)]
    wpisowe = [z for z in moje if zakres_wpis.rodzaje(z) & set(zgody.WPISY)]
    if any(not any(zakres_wpis._objeci(z, [o], kto) for z in wpisowe) for o in kanaly):
        return True
    tresc, ta_sama = _tresc(id_)
    return bool((w is not None or kanaly) and not ta_sama and _kaze_pytac(tresc))


def lista(p: Praca) -> str:
    """Stałe zadania tej osoby, które dalej pytają, z drogą do zgody."""
    from openkamil import rutyny
    from openkamil.rutyny.narzedzia_rutyn import _kto

    if not p.zlecajacy:
        return ""
    zadania = [r for r in rutyny.lista(_kto(p)) if r["aktywna"]][-MAX_ZADAN:]
    pytaja = [f"nr {r['id']} „{r['nazwa']}”" for r in zadania if _pyta(r["id"])]
    if not pytaja:
        return ""
    return (
        f"Stałe zadania bez takiej zgody, każde dalej pyta przed wysłaniem: {', '.join(pytaja)}. Zgoda innego zadania ich "
        f"nie obejmuje. Gdy osoba pisze, żeby o któreś nie pytać, {ZAPISZ.format('stale_zadanie: numer zadania')}."
    )


def po_kartach(p: Praca, karty: Iterable[szkice.WidokSzkicu]) -> str:
    """Osoba napisała „nie pytaj mnie o to”, a zatwierdzona została tylko czekająca karta: następna znów zapyta."""
    from openkamil import czekajace_karty
    from openkamil.narzedzia import _po_nazwie

    if not _bez_pytania(p):
        return ""
    bez, luzem = [], False
    for sz in karty:
        with sesja() as s:
            nr = czekajace_karty._nr_zadania(s, sz)
        if nr is None:
            luzem = True
            continue
        n = _po_nazwie(sz.narzedzie, p=p)
        nazwy = {zakres.nazwa(n, x["argumenty"]) for x in karta_zbiorcza.pozycje(sz)} if n is not None else set()
        if not any(nazwy <= z.narzedzia for z in zakres._wszystkie_dla(nr)):
            bez.append(nr)
    if bez:
        numery = ", ".join(map(str, dict.fromkeys(bez)))
        return (
            f"Zatwierdzone jest tylko to, co czekało. Zgoda na następne nie zapisała się: stałe zadanie nr {numery} znów "
            f"zapyta. Osoba napisała, żeby nie pytać, więc {ZAPISZ.format(f'stale_zadanie={bez[0]}')}."
        )
    if luzem and not _zapisana_teraz(p):
        return (
            "Zatwierdzone jest tylko to, co czekało. Zgoda na następne nie zapisała się. Jeśli osoba chce, żeby kolejne "
            f"takie rzeczy szły bez pytania, {ZAPISZ.format('przy stałym zadaniu stale_zadanie: jego numer')}."
        )
    return ""


_O_ZGODZIE = re.compile(r"\b(?:zgod|zgad|zatwierdz|akcept|pyta|ask|approv|permission|consent)\w*", re.I)


def po_notatce(p: Praca, tekst: str, *, zapisana: bool = True) -> str:
    """Notatka „te wpisy idą bez pytania” niczego nie zmienia w tym, czy Kamil zapyta. `zapisana=False`: pamięć jej nie
    przyjęła, ale droga do zgody jest ta sama."""
    t = wlasne_slowa._norm(tekst)
    if not _bez_pytania(p) or not (_O_ZGODZIE.search(t) or zakres_wpis.samodzielnie(tekst)) or _zapisana_teraz(p):
        return ""
    notatka = "To jest notatka, nie zgoda: od niej żadna wysyłka nie pójdzie bez pytania. " if zapisana else ""
    return f"\n{notatka}Nowa zgoda w tej rozmowie nie powstała. Jeśli osoba chce, żebyś robił to bez pytania, {ZAPISZ.format('przy stałym zadaniu stale_zadanie: jego numer')}."
