"""Jedna decyzja o pytaniu: co osoba postanowiła o tym skutku w tym miejscu.

Wszyscy pytają `obowiazuje`: sama czynność, odpowiedź po zapisie, ekran zgód i cofanie. Zdanie osoby rozumie model i
wypełnia pola; tu są tylko zasady, które z tych pól wynikają:

- o tej samej osobie, skutku, miejscu, zadaniu i temacie czynna jest jedna decyzja, najnowsza (pilnuje tego baza),
- węższa wygrywa z szerszą: miejsce, skutek, to zadanie przed „na stałe”, nazwany temat przed każdym,
- gdy dwóch nie da się tak porównać, wygrywa „pytaj”,
- „wszędzie” i „o nic” powiedziane wprost kończą także węższe prośby „pytaj”, a zwykłe „nie pytaj” ich nie rusza,
- zakaz w zadaniu wygrywa ze wszystkim, póki osoba go nie odwoła,
- liczy się czas słów osoby, nie czas zapisu: zgoda ze słów starszych niż jej odwołanie nie powstaje,
- płatności, cudzych rzeczy i kroku podsuniętego przez obcą treść nie obejmuje żadna decyzja (`twarde`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import dysk, zakres_strona, zgody
from openkamil.db import sesja
from openkamil.db.modele import DecyzjaZgody, Fakt
from openkamil.jezyk_okna import dwa
from openkamil.zgody import Decyzja, Dzialanie, Zamiar

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

PYTAJ, NIE_PYTAJ, ZAKAZ = "pytaj", "nie_pytaj", "zakaz"
WYSYLKA, ZMIANA, USUWANIE, DOSTEP, SEKRETY = "wysylka", "zmiana", "usuwanie", "dostep", "sekrety"
WSZYSTKO, WSZEDZIE = "wszystko", "*"
POLECENIA = "polecenia"  # „pytaj mnie przed każdym poleceniem”: sam sposób pracy, a nie jego skutek
SKUTKI = (WYSYLKA, ZMIANA, USUWANIE, DOSTEP, SEKRETY, POLECENIA, WSZYSTKO)
PUBLIKACJA = "publikacja"  # oddawanie treści jednemu obcemu serwisowi (obce_miejsce.py); żaden inny krok jej nie używa
NARZEDZIA_POLECEN = frozenset(
    {"mac_polecenie", "windows_polecenie", "powloka_uruchom", "powloka_napisz", "kod_uruchom"}
)
Z_RYZYKA = {
    zgody.R_LUDZIE: WYSYLKA,
    zgody.R_USUWANIE: USUWANIE,
    zgody.R_DOSTEP: DOSTEP,
    zgody.R_SEKRETY: SEKRETY,
}
RODZAJ = "rodzaj:"  # skutek z dawnych zapisów: jeden rodzaj wysyłki („rodzaj:mail”)
NARZEDZIE = "narzedzie:"  # skutek z dawnych zapisów: jedno narzędzie
RUTYNA = "rutyna:"  # w `zadanie`: stałe zadanie o tym numerze, a nie rozmowa
CALE = "zgoda:"  # miejsce: zgoda na całe zadanie z odbiorcami i limitami, które sprawdza zakres.py
BEZ_MIEJSCA = "?"  # miejsce, którego nie udało się ustalić: nigdy nie pasuje, ekran pyta „gdzie?”
PLIK, NOTATKA, STRONA, KALENDARZ, APLIKACJA = "plik:", "notatka:", zakres_strona.STRONA, "kalendarz:", "aplikacja:"
SPOJNIK = "; "  # między słowami jednego tematu
POMYLKA, ODWOLANIE = "pomylka", "odwolanie"
ZASTAPIL = "nr:"  # w `zakonczyl`: numer decyzji, która tę zastąpiła
WPROST = "wszedzie"  # w `granice`: słowa z cytatu, którymi osoba powiedziała „wszędzie” albo „o nic”
_NAJSZERZEJ = 99


class Nieaktualna(ValueError):
    """Te słowa są starsze niż decyzja `nowsza`, więc niczego już nie zmieniają."""

    def __init__(self, nowsza: Wpis) -> None:
        super().__init__("osoba postanowiła w międzyczasie inaczej")
        self.nowsza = nowsza


# --- miejsca ----------------------------------------------------------------------------------------------------------
def klucz_miejsca(m: str) -> str:
    """Jeden zapis tego samego miejsca, niezależnie od wielkości liter tam, gdzie nie ma ona znaczenia."""
    m = " ".join(m.split())
    if m.startswith((PLIK, NOTATKA)):
        rodzaj, _, reszta = m.partition(":")
        reszta = dysk._klucz(reszta.removesuffix(".md") if m.startswith(NOTATKA) else reszta).rstrip("/")
        return f"{rodzaj}:{reszta}"
    return m if m.startswith(("slack:", "teams:", "telegram:", "discord:", CALE)) else m.casefold()


def nadrzedne(m: str) -> list[str]:
    """To miejsce i wszystkie, które je obejmują, od najwęższego do „wszędzie”."""
    m = klucz_miejsca(m)
    rodzaj, _, reszta = m.partition(":")
    if m == WSZEDZIE or not reszta:
        return list(dict.fromkeys((m, WSZEDZIE)))
    if m.startswith(STRONA):
        wynik = [m, *zakres_strona.szersze(m)]
    elif m.startswith((PLIK, NOTATKA, APLIKACJA)):
        czesci = reszta.split("/")
        wynik = [f"{rodzaj}:{'/'.join(czesci[:i])}" for i in range(len(czesci), 0, -1) if any(czesci[:i])]
    elif m.startswith("mail:"):
        wynik = [m, f"mail:@{reszta.rpartition('@')[2]}"]
    elif reszta.count(":") >= 1:  # komunikator: rozmowa, wszystkie kanały albo wszystkie osoby, cały zespół
        zespol, _, rozmowa = reszta.partition(":")
        grupa = "#" if rozmowa[:1] in "CG#" else "@"
        wynik = [m, f"{rodzaj}:{zespol}:{grupa}", f"{rodzaj}:{zespol}:"]
    else:
        wynik = [m]
    return list(dict.fromkeys((*wynik, f"{rodzaj}:", WSZEDZIE)))


def _glebokosci(nazwy: Iterable[str]) -> dict[str, int]:
    """Miejsce, w które idzie krok, i jak daleko od niego stoi każde szersze. Kilka nazw tego samego: liczy się bliższa."""
    wynik: dict[str, int] = {WSZEDZIE: _NAJSZERZEJ}
    for n in nazwy:
        for i, x in enumerate(nadrzedne(n)):
            wynik[x] = min(wynik.get(x, _NAJSZERZEJ), _NAJSZERZEJ if x == WSZEDZIE else i)
    return wynik


# --- wpis i krok ------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Wpis:
    kto: str
    skutek: str
    miejsce: str
    decyzja: str
    nazwa: str = ""
    zadanie: str = ""
    temat: str = ""
    granice: dict[str, Any] = field(default_factory=dict)
    cytat: str = ""
    zrodlo: str = "slowa"
    udzielil: str = ""
    zespol: str | None = None
    razem: int | None = None
    zgoda: int | None = None
    utworzono: datetime | None = None
    wazna_do: datetime | None = None
    koniec: datetime | None = None
    zakonczyl: str | None = None
    poprzednia: int | None = None
    id: int = 0

    @property
    def cale(self) -> bool:
        return self.miejsce.startswith(CALE)

    @property
    def wprost(self) -> bool:
        """„Wszędzie”, „o nic”: osoba powiedziała to sama, więc zgoda kończy też jej węższe prośby o pytanie."""
        return self.decyzja == NIE_PYTAJ and self.miejsce == WSZEDZIE and not self.temat and WPROST in self.granice

    @property
    def dawny(self) -> bool:
        return self.zgoda is not None

    @property
    def slowa_tematu(self) -> tuple[str, ...]:
        return tuple(x for x in self.temat.split(SPOJNIK) if x)

    @property
    def zgody(self) -> frozenset[int]:
        """Dawne zgody, z których powstał ten wpis."""
        return frozenset(int(x) for x in self.granice.get("zgody", {})) or frozenset(
            () if self.zgoda is None else (self.zgoda,)
        )


def _widok(w: DecyzjaZgody) -> Wpis:
    pola = {k: getattr(w, k) for k in Wpis.__dataclass_fields__ if k not in ("granice", "utworzono", "cytat")}
    pola |= {k: zgody._utc(pola[k]) for k in ("wazna_do", "koniec")}
    return Wpis(**pola, granice=json.loads(w.granice), cytat=w.cytat or "", utworzono=zgody._utc(w.utworzono))


@dataclass(frozen=True)
class Krok:
    """Jedno wywołanie narzędzia: jakie ma skutki, w których miejscach i do którego zadania należy."""

    d: Dzialanie
    moje: frozenset[str]  # klucze osoby, która zleca
    wspolne: frozenset[str]  # jej klucze i zespołu: prośba z wiedzy zespołu dotyczy każdego
    pary: tuple[tuple[dict[str, int], dict[str, int], str], ...]  # (skutki, miejsca, odbiorca)
    zadania: frozenset[str] = frozenset()
    objete: frozenset[int] = frozenset()  # zgody na całe zadanie, w których zakresie ten krok się mieści
    w_zakresie: bool = (
        True  # False: tego (np. trwałego usunięcia) zgoda na całe zadanie nie obejmuje, znosi tylko prośbę
    )
    tez: frozenset[str] = frozenset()  # skutki z samej nazwy: mogą tylko dołożyć pytanie
    zlecono: datetime | None = None  # kiedy osoba zleciła stałe zadanie, którego to jest częścią
    argumenty: dict[str, Any] = field(default_factory=dict)
    strona: dict[str, int] = field(default_factory=dict)  # strona, na której stoi przycisk
    przycisk: zakres_strona.CelZadania | None = None  # co z tej strony widać o przycisku
    bez_adresata: bool = False  # aplikacja wysyła do ludzi, a z wywołania nie widać, do kogo


@dataclass(frozen=True)
class Stan:
    """Co obowiązuje. `decyzja` None: osoba nic o tym nie postanowiła, więc liczą się zwykłe zasady."""

    decyzja: str | None = None
    wpis: Wpis | None = None
    obok: tuple[Wpis, ...] = ()  # inne decyzje, które też dotyczą tego kroku


def krok(p: Praca, n: Narzedzie, a: dict, d: Dzialanie | None) -> Krok:
    from openkamil import zakres, zasada_pytania

    d = zasada_pytania._dzialanie(p, n, a, d)
    z = zakres.obejmujacy(p, n, a, d)
    if z is not None and zakres.nowe_dane(n, z, a, d):
        z = None
    return z_dzialania(
        d,
        a,
        n,
        zadania={zgody.watek_pracy(p), d.watek, None if d.rutyna is None else f"{RUTYNA}{d.rutyna}"} - {None},
        objete=frozenset(() if z is None else (z.id,)),
        w_zakresie=zakres.podlega(n, a, d),
    )


def z_dzialania(
    d: Dzialanie,
    a: dict | None = None,
    n: Narzedzie | None = None,
    *,
    zadania: Collection[str] = (),
    objete: Collection[int] = (),
    w_zakresie: bool = True,
) -> Krok:
    from openkamil import zakres, zasada_pytania

    a = a or {}
    cel = a.get("cel") if isinstance(a.get("cel"), dict) else {}
    # Formularz na stronie idzie także do osób wpisanych w jego polach, więc zgoda na stronę nie wystarczy.
    obcy = sorted(set(d.odbiorcy or cel.get("odbiorcy") or ()) - zgody.wlasne(d.kto))
    ryzyko = set(d.skutek.ryzyko) if d.skutek is not None else ({zgody.R_LUDZIE} if obcy else set())
    if d.skutek is None and d.rodzaj == zgody.USUN:
        ryzyko.add(zgody.R_USUWANIE)
    skutki = [Z_RYZYKA[r] for r in sorted(ryzyko) if r in Z_RYZYKA] or [ZMIANA]
    gdzie = [(_glebokosci(x), "") for x in miejsca_wywolania(n, a)] or [({WSZEDZIE: _NAJSZERZEJ}, "")]
    pary = []
    for s in skutki:
        nazwy = {s: 1, WSZYSTKO: 2, f"{NARZEDZIE}{d.narzedzie}": 1}
        if n is not None:
            nazwy[f"{NARZEDZIE}{zakres.nazwa(n, a)}"] = 1
        if s == WYSYLKA:
            nazwy[f"{RODZAJ}{d.rodzaj}"] = 0
        cele = [(_glebokosci([o]), o) for o in obcy] if s == WYSYLKA and obcy else gdzie
        pary += [(nazwy, *c) for c in cele]
    slowa = zgody._slowa_gole(f"{(d.narzedzie or '').replace('_', ' ')} {d.tytul}")
    tez = {Z_RYZYKA[r] for r in zgody._skutki_slowem(slowa) if r in Z_RYZYKA} | {f"{RODZAJ}{d.rodzaj}"}
    if _usuwa(a):  # do Kosza da się cofnąć, więc zwykle bez karty, ale „pytaj przed usuwaniem” mówi także o tym
        tez.add(USUWANIE)
    if d.narzedzie in NARZEDZIA_POLECEN:
        tez.add(POLECENIA)
    return Krok(
        d,
        zasada_pytania.klucze(d.kto),
        zasada_pytania._z_zespolem(d.kto),
        tuple(pary),
        frozenset(zadania),
        frozenset(objete),
        w_zakresie,
        frozenset(tez),
        zasada_pytania._zalozone(d, obcy, a),
        a,
        _glebokosci(_strona_przycisku(a)),
        n.cel_zadania(a) if n is not None and n.cel_zadania is not None else None,
        n is not None and zakres._nie_widac_do_kogo(n, a, d),
    )


def _strona_przycisku(a: dict) -> tuple[str, ...]:
    """Adres strony z przyciskiem, odczytany przez program z karty przeglądarki."""
    cel = a.get("cel")
    return tuple(zakres_strona.z_tekstu(str(cel.get("adres") or ""))) if isinstance(cel, dict) else ()


def _usuwa(a: Any) -> bool:
    """Czy wywołanie samo nazywa swoją czynność usuwaniem: pole `akcja` narzędzia albo jednej ze zmian na liście."""
    if isinstance(a, dict):
        return a.get("akcja") == "usun" or any(_usuwa(x) for x in a.values() if isinstance(x, list))
    return isinstance(a, list) and any(_usuwa(x) for x in a if isinstance(x, dict))


def miejsca_wywolania(n: Narzedzie | None, a: dict) -> list[tuple[str, ...]]:
    """Miejsca, w których to wywołanie coś zmienia: każde z nich osobno, jako nazwy, z których wystarczy jedna."""
    from openkamil import zakres_gdzie

    czytaj = zakres_gdzie._z_wywolania(n) if n is not None else None
    if czytaj is None:
        for pole, rodzaj in (("aplikacja", "program:"), ("adres", ""), ("url", "")):
            if v := str(a.get(pole) or ""):
                return [(rodzaj + v,)] if rodzaj else [tuple(zakres_strona.z_tekstu(v))]
        return [x] if (x := _strona_przycisku(a)) else []
    wynik = []
    klasa = {zakres_gdzie.DYSK: PLIK, "mac_kalendarz_zmien": KALENDARZ}.get(n.nazwa)
    klasa = klasa or (NOTATKA if n.nazwa.startswith("obsidian_") else "")
    for nazwy in czytaj(a):
        if klasa:  # wywołanie nie mówi, który to kalendarz albo folder: zostaje sama klasa („kalendarz:”)
            wynik.append(tuple(klasa + x for x in nazwy if x) or (klasa,))
        else:
            apka = str(a.get("usluga") or n.nazwa.split("__")[0])
            wynik.append((APLIKACJA + apka, *(f"{APLIKACJA}{apka}/{x}" for x in nazwy if x and x != apka)))
    return wynik


# --- które decyzje dotyczą kroku --------------------------------------------------------------------------------------
Ranga = tuple[int, int, int, int]  # miejsce, skutek, zadanie, temat: mniej znaczy wężej


def _ranga(w: Wpis, k: Krok, skutki: dict[str, int], miejsca: dict[str, int], odbiorca: str) -> Ranga | None:
    """Jak wąska jest ta decyzja dla kroku. None: nie dotyczy go."""
    pytanie = w.decyzja != NIE_PYTAJ
    if w.kto not in (k.wspolne if w.decyzja == PYTAJ else k.moje) or (w.zadanie and w.zadanie not in k.zadania):
        return None
    if (skutek := skutki.get(w.skutek)) is None:
        tam = pytanie and w.miejsce != WSZEDZIE and w.miejsce in k.strona  # „pytaj na tej stronie”: o każdy przycisk
        if not tam and (w.skutek not in k.tez or not (pytanie or w.skutek == POLECENIA)):
            return None
        skutek = 0
    if w.cale:
        miejsce = -1 if w.zgody & k.objete else None
    elif w.granice.get("slowa"):
        miejsce = _w_miejscu_slowem(w, k, odbiorca)
    else:
        miejsce = miejsca.get(w.miejsce)
        if (
            miejsce is None
            and pytanie
            and any(not i and x[-1:] == ":" and w.miejsce.startswith(x) for x, i in miejsca.items())
        ):
            miejsce = 0  # nie widać, który to kalendarz, a o jeden z nich osoba kazała pytać
        if miejsce is None and pytanie:  # mail wysyłany ze strony, o którą osoba kazała pytać
            miejsce = k.strona.get(w.miejsce)
    if miejsce is None or not _w_granicach(w, k, odbiorca) or (w.temat and not _o_tym(w, k.d)):
        return None
    return miejsce, skutek, int(not w.zadanie), int(not w.temat)


def _w_miejscu_slowem(w: Wpis, k: Krok, odbiorca: str) -> int | None:
    """Dawny zapis zna miejsce tylko z nazwy („folder Oferty”, „Ania”), więc porównuje je jak dotąd, po słowach."""
    from openkamil import zgoda_zasieg

    komu = [odbiorca] if odbiorca else []
    gdzie, pola = set(w.granice["slowa"]), k.d.pola or k.argumenty
    tam = zgoda_zasieg.w_miejscu(gdzie, komu, k.d.tytul, k.d.tresc or k.d.argumenty or "", pola)
    program = all(x.startswith(zgoda_zasieg.PROGRAM) for x in gdzie)
    nie_widac = program if w.decyzja == NIE_PYTAJ else w.skutek == f"{RODZAJ}{k.d.rodzaj}"
    if tam or (tam is None and nie_widac and not w.granice.get("na_pewno")):
        return int(w.miejsce.startswith((zgoda_zasieg.FOLDER, zgoda_zasieg.PROGRAM)))
    return None


def _w_granicach(w: Wpis, k: Krok, odbiorca: str) -> bool:
    """Czego dawny zapis nie obejmował: innego konta, nowej treści, zadania zleconego później, usuniętej notatki."""
    g, d = w.granice, k.d
    if g.get("do_kogos") and not odbiorca:
        return False
    if g.get("bez_skutku") and (d.skutek is None or d.skutek.ryzyko):
        return False
    if (konta := g.get("konta")) and d.kto not in konta:
        return False
    if w.decyzja == NIE_PYTAJ and not w.dawny and not _widac_co_robi(w, k):
        return False
    if w.decyzja == NIE_PYTAJ:
        return bool(_dzialajace(w, d)) if "zgody" in g else w.dawny or _tresc_w_zgodzie(g, d)
    if k.zlecono is not None and (
        str(d.rutyna) in g.get("oprocz_zadan", ())
        or (not w.temat and not w.zadanie.startswith(RUTYNA) and w.utworzono < k.zlecono)
    ):
        return False  # „codziennie o 9 wysyłaj raport” zlecone po prośbie działa w każdym przebiegu
    if notatki := g.get("notatki"):  # prośba zapisana w notatce znika razem z nią
        with sesja() as s:
            return any((f := s.get(Fakt, int(nr))) is not None and f.stan == "aktualny" for nr in notatki)
    return True


def _widac_co_robi(w: Wpis, k: Krok) -> bool:
    """Zgoda na jedno miejsce nie obejmuje kroku, przy którym nie widać, co albo do kogo pójdzie, chyba że mówią to jej
    słowa. Zgoda „o nic nie pytaj” obejmuje też takie."""
    from openkamil import zakres

    if w.miejsce == WSZEDZIE:
        return True
    z = SimpleNamespace(odbiorcy=(w.miejsce,), narzedzia=(), grupa="", zrodlo="", z_karty=False, zgoda=w)
    if k.bez_adresata and not zakres._nazwany_cel(z, k.argumenty):
        return False
    c = k.przycisk
    if c is None or not (c.niejasne or c.zawsze_pyta):
        return True
    return not c.zawsze_pyta and zakres_strona.wyjasnia(c, z)


def _tresc_w_zgodzie(g: dict[str, Any], d: Dzialanie) -> bool:
    """„Maile do Ali bez pytania” nie mówi o ofertach ani o treści z prywatnego miejsca: o to Kamil raz pyta."""
    if d.zrodla or ((x := g.get("oprocz")) and _wyjatek(x, d)):
        return False
    return "klasy" not in g or d.widziane or not zgody.brakuje(d, zgody.klasy_dzialania(d), g["klasy"])


def _wyjatek(slowa: str, d: Dzialanie) -> bool:
    x = zgody.zastrzezenie(slowa, zgoda_jest=True)
    return x is not None and zgody.wyklucza(x, d)


def _dzialajace(w: Wpis, d: Dzialanie) -> frozenset[int]:
    """Dawne zgody z tego wpisu, które obejmują taką treść, taki skutek i takie źródła i którym nie minął termin."""
    if "zgody" not in w.granice:
        return w.zgody
    wynik, tresc = set(), None
    ryzyko = {d.rodzaj, *(d.skutek.ryzyko if d.skutek is not None else {zgody.R_LUDZIE})}
    for nr, z in w.granice["zgody"].items():
        if (do := z.get("do")) and datetime.fromisoformat(do) <= zgody._teraz():
            continue
        if ryzyko & set(z.get("bez", ())):
            continue
        if d.skutek is None and d.zrodla - {x.removeprefix(zgody.ZRODLO) for x in z.get("klasy") or ()}:
            continue
        if z.get("klasy") is not None and not z.get("kazda_tresc") and not d.widziane:
            tresc = zgody.klasy_dzialania(d) if tresc is None else tresc
            if zgody.brakuje(d, tresc, z["klasy"]):
                continue
        wynik.add(int(nr))
    return frozenset(wynik)


def _o_tym(w: Wpis, d: Dzialanie) -> bool:
    from openkamil import cofniecie_o_czym, zasada_pytania

    opis = "\n".join([d.tytul, *(x for g in (d.skutek.rzecz if d.skutek else ()) for x in g)])
    if w.decyzja == NIE_PYTAJ:
        return all(zgody._pada(x, opis) for x in w.slowa_tematu)
    tytul = re.sub(zasada_pytania._ADRES, " ", d.tytul)  # kanał „#oferty” to miejsce, a nie oferta w treści
    tresc = f"{(d.narzedzie or '').replace('_', ' ')} {tytul}\n{d.tresc or d.argumenty}"
    cale = replace(d, tytul=tytul, tresc=tresc)

    def pasuje(slowa: Collection[str], opisane: Collection[str] = ()) -> bool:
        return zgody.wyklucza(Zamiar(zgody.COFNIJ, rzecz=tuple(slowa), opisane=tuple(opisane)), cale)

    if (oraz := w.granice.get("oraz")) and not pasuje(oraz):
        return False
    if w.granice.get("opisane"):
        return pasuje((), w.granice["opisane"])
    czynnosc = zasada_pytania._co_robi(d.narzedzie)
    return pasuje(w.slowa_tematu) or cofniecie_o_czym.pasuje(w.slowa_tematu, czynnosc)


# --- która decyzja wygrywa --------------------------------------------------------------------------------------------
def _nazywa_temat(x: Wpis, y: Wpis) -> bool:
    """„Pytaj o parkingu” znosi dopiero zgoda, która sama mówi o parkingu, albo klik pod taką treścią."""
    if x.zrodlo == "przycisk":
        return True
    slowa = (*y.slowa_tematu, *y.granice.get("oraz", ()))
    return zgody.nazwane(Zamiar(zgody.COFNIJ, rzecz=slowa, opisane=tuple(y.granice.get("opisane", ()))), x.cytat)


def _bije(x: tuple[Wpis, Ranga], y: tuple[Wpis, Ranga], k: Krok) -> bool:
    (w, rx), (v, ry) = x, y
    if w.decyzja == v.decyzja:
        return False
    if w.dawny == v.dawny:
        pozniej = (w.utworzono, w.id) > (v.utworzono, v.id)
    else:  # numery z dwóch tabel nic nie mówią o kolejności: przy tej samej chwili za późniejszą uchodzi ostrożniejsza
        pozniej = (w.utworzono, w.decyzja != NIE_PYTAJ) > (v.utworzono, v.decyzja != NIE_PYTAJ)
    zgoda_z_prosba = w.decyzja == NIE_PYTAJ and v.decyzja == PYTAJ
    if w.skutek == POLECENIA and zgoda_z_prosba:  # zdejmuje pytanie o same polecenia, nie o to, co polecenie zrobi
        return pozniej and (o_poleceniach(v) or (v.skutek == WSZYSTKO and not v.temat))
    if w.dawny and v.dawny:  # dwa dawne zapisy: rozstrzyga to, co przy przeniesieniu już między nimi obowiązywało
        prosba, zgoda = (v, w) if zgoda_z_prosba else (w, v)
        zniesiona = bool(_dzialajace(zgoda, k.d) & set(prosba.granice.get("oprocz_zgod", ())))
        return zniesiona == zgoda_z_prosba
    if zgoda_z_prosba and w.wprost and pozniej:
        return True
    if zgoda_z_prosba and v.temat:
        if not (pozniej and _nazywa_temat(w, v)):
            return False
        ry = (*ry[:3], 1)
    if w.cale or v.cale:  # zgoda na całe zadanie to osobne zlecenie: liczy się, co osoba powiedziała później
        return pozniej
    if zgoda_z_prosba:
        if v.kto not in k.moje and not pozniej:  # prośba zespołu ustępuje tylko późniejszym słowom tej osoby
            return False
        if rx == ry:
            return pozniej
    return rx != ry and all(i <= j for i, j in zip(rx, ry, strict=True))


def obowiazuje(k: Krok, wpisy: Iterable[Wpis] | None = None) -> Stan:
    """Jedyne miejsce, które mówi, co osoba postanowiła o takim kroku. Krok z kilkoma skutkami albo miejscami idzie bez
    pytania tylko wtedy, gdy wolno każdą jego część."""
    wpisy = czynne(k.moje | k.wspolne) if wpisy is None else list(wpisy)
    stany: list[Stan] = []
    dawne: list[frozenset[int]] = []
    for skutki, miejsca, odbiorca in k.pary:
        tu = [(w, r) for w in wpisy if (r := _ranga(w, k, skutki, miejsca, odbiorca)) is not None]
        if zakaz := [w for w, _ in tu if w.decyzja == ZAKAZ]:
            return Stan(ZAKAZ, zakaz[-1])
        wygrane = [x for x in tu if not any(_bije(y, x, k) for y in tu if y is not x)] or tu
        pytania = [w for w, _ in wygrane if w.decyzja == PYTAJ]
        zgoda = [w for w, _ in wygrane if w.decyzja == NIE_PYTAJ and w.skutek != POLECENIA]
        if zgoda and not k.w_zakresie:
            zgoda = [w for w in zgoda if not w.cale]
        jedna = (pytania or zgoda or [None])[-1]
        stany.append(Stan(jedna.decyzja if jedna else None, jedna, tuple(w for w, _ in tu if w is not jedna)))
        if not pytania and zgoda and all(w.dawny for w in zgoda):
            dawne.append(frozenset().union(*(_dzialajace(w, k.d) for w in zgoda)))
    if (x := next((s for s in stany if s.decyzja == PYTAJ), None)) is not None:
        return x
    if not stany or any(s.decyzja is None for s in stany):
        return Stan(obok=tuple(w for s in stany for w in (s.wpis, *s.obok) if w is not None))
    if len(dawne) > 1 and not frozenset.intersection(*dawne):  # dawna zgoda obejmowała wszystkich odbiorców naraz
        return Stan(obok=tuple(s.wpis for s in stany if s.wpis is not None))
    return next((s for s in stany if s.wpis is not None and not s.wpis.dawny), stany[0])


def o_poleceniach(w: Wpis) -> bool:
    """„Pytaj przed poleceniami”, także zapisane dawniej samym słowem („skrypty”, „terminal”)."""
    from openkamil import cofniecie_o_czym, zasada_pytania

    if w.skutek == POLECENIA:
        return True
    czynnosc = zasada_pytania._POLECENIA  # nie z narzędzia: na Windowsie nie ma mac_polecenie
    return w.skutek == WSZYSTKO and bool(w.temat) and cofniecie_o_czym.pasuje(w.slowa_tematu, czynnosc)


def twarde(d: Dzialanie) -> Decyzja | None:
    """O co Kamil pyta zawsze, cokolwiek osoba zapisała: płatność z kwotą, rzecz właściciela zlecona przez kogoś innego,
    krok podsunięty przez cudzą treść."""
    if d.skutek is None:
        return zgody.ocen(replace(d, postanowione=False)) if d.rodzaj == zgody.PLATNOSC else None
    k = d.skutek
    zawsze = zgody.R_PLATNOSC in k.ryzyko or k.wybor or k.podsuniete
    cudze = k.czyje == zgody.WLASCICIELA and (d.od_innej or not (d.wlasciciela or zgody._jest_wlascicielem(d.kto)))
    return zgody._ocen_skutek(d) if zawsze or cudze else None


def ocen(d: Dzialanie, k: Krok, wpisy: Iterable[Wpis] | None = None) -> Decyzja | None:
    """Karta czy samo. None: żadna decyzja osoby tego nie dotyczy, więc liczą się zwykłe zasady."""
    if d.rodzaj in zgody.BEZ_PYTANIA_ZAWSZE or (d.odbiorcy and not set(d.odbiorcy) - zgody.wlasne(d.kto)):
        return None
    return ze_stanu(d, obowiazuje(k, wpisy))


def ze_stanu(d: Dzialanie, stan: Stan) -> Decyzja | None:
    if stan.decyzja == ZAKAZ:
        return Decyzja(False, ZAKAZ, dwa("piszesz, żeby w tym zadaniu jeszcze tego nie robić"), wpis=stan.wpis)
    if (x := twarde(d)) is not None:
        return x
    if stan.decyzja == PYTAJ:
        return Decyzja(False, zgody.ZAWSZE_PYTA, powod_pytania(stan.wpis, d.kto), wpis=stan.wpis)
    if stan.decyzja == NIE_PYTAJ and not (d.skutek is not None and d.skutek.czyje == zgody.CUDZE):
        powod = dwa("Twoja decyzja: „{}”", " ".join(stan.wpis.cytat.split())[:120])
        return Decyzja(True, zgody.BEZ_PYTANIA, powod, wpis=stan.wpis)
    return None


def czego_brak(k: Krok, wpisy: Iterable[Wpis]) -> str:
    """Czego nie obejmuje zgoda, która dotyczy tego miejsca: treści, wyjątku albo jednego z odbiorców."""
    wpisy, d, brak, jest = list(wpisy), k.d, [], None
    for skutki, miejsca, odbiorca in k.pary:
        if any(_ranga(w, k, skutki, miejsca, odbiorca) is not None for w in wpisy):
            jest = jest or next(w for w in wpisy if _ranga(w, k, skutki, miejsca, odbiorca) is not None)
            continue
        luzne = {
            id(w): replace(w, granice={x: y for x, y in w.granice.items() if x not in ("klasy", "oprocz")})
            for w in wpisy
        }
        bez_zrodel = replace(k, d=replace(d, zrodla=frozenset()))
        w = next((w for w in wpisy if _ranga(luzne[id(w)], bez_zrodel, skutki, miejsca, odbiorca) is not None), None)
        if w is None:
            brak.append(odbiorca)
            continue
        gdzie = _po_ludzku(w)
        if (x := w.granice.get("oprocz")) and _wyjatek(x, d):
            return dwa("{} tego nie obejmuje: to wyjątek z Twoich słów „{}”", gdzie, " ".join(x.split())[:120])
        if "klasy" in w.granice and (nowe := zgody.brakuje(d, zgody.klasy_dzialania(d), w.granice["klasy"])):
            return dwa("{} tego nie obejmuje: treść zawiera {}", gdzie, zgody._lista_klas(nowe))
        return dwa("{} nie obejmuje treści z prywatnego miejsca, o którym nie było mowy", gdzie)
    if jest is None or not any(brak):
        return ""
    return dwa("{} nie obejmuje: {}", _po_ludzku(jest), ", ".join(zgody._krotko(o) for o in brak if o)[:200])


def _po_ludzku(w: Wpis) -> str:
    """„zgoda na wysyłanie do ola@firma.pl”."""
    if w.miejsce.endswith((":", "#", "@")) or w.miejsce == WSZEDZIE or w.granice.get("slowa"):
        return dwa("zapisana zgoda")
    return dwa("zgoda na wysyłanie do {}", zgody._krotko(w.miejsce))


def powod_pytania(w: Wpis, kto: str) -> str:
    """Z czyjej i której prośby Kamil pyta. Osoba ma ją poznać po swoich słowach."""
    from openkamil import zasada_pytania

    slowa = " ".join(w.cytat.split())
    slowa = slowa[:120].rstrip() + "…" if len(slowa) > 120 else slowa
    if w.granice.get("cofnieta") or w.granice.get("odwolana"):
        return (
            dwa("zgoda dla tego miejsca jest odwołana (Twoje słowa: „{}”)", slowa)
            if slowa
            else dwa("zgoda dla tego miejsca jest odwołana")
        )
    if not slowa:
        return dwa("prosisz, żeby pytać przed takimi rzeczami")
    if {w.kto, w.udzielil} & zasada_pytania.klucze(kto):
        return dwa("prosisz, żeby o to pytać: „{}”", slowa)
    return dwa("zespół prosi, żeby o to pytać: „{}”", slowa)


# --- zapis i cofanie --------------------------------------------------------------------------------------------------
def czynne(kto: Collection[str] | None = None) -> list[Wpis]:
    """Ważne decyzje, od najstarszej."""
    with sesja() as s:
        return [_widok(w) for w in _czynne(s, kto)]


def jedna(nr: int) -> Wpis | None:
    """Ta decyzja, także zakończona."""
    with sesja() as s:
        w = s.get(DecyzjaZgody, nr)
        return _widok(w) if w is not None else None


def _czynne(s: Any, kto: Collection[str] | None) -> list[DecyzjaZgody]:
    q = select(DecyzjaZgody).where(DecyzjaZgody.koniec.is_(None))
    if kto is not None:
        q = q.where(DecyzjaZgody.kto.in_(sorted(kto)))
    teraz = zgody._teraz()
    q = q.order_by(DecyzjaZgody.utworzono, DecyzjaZgody.id)
    return [w for w in s.scalars(q) if w.wazna_do is None or zgody._utc(w.wazna_do) > teraz]


def _skutek_w(szerszy: str, wezszy: str) -> bool:
    if szerszy in (wezszy, WSZYSTKO):
        return True
    return (szerszy == WYSYLKA and (wezszy == PUBLIKACJA or wezszy.startswith(RODZAJ))) or (
        szerszy == ZMIANA and wezszy.startswith(NARZEDZIE)
    )


def _miejsce_w(szersze: Wpis, wezsze: Wpis) -> bool:
    if szersze.miejsce in nadrzedne(wezsze.miejsce):
        return True
    return bool(szersze.nazwa) and szersze.nazwa.casefold() in (wezsze.miejsce, wezsze.nazwa.casefold())


def _konczy(nowa: Wpis, stara: Wpis) -> bool:
    """Czy nowa decyzja kończy starą. „Pytaj” kończy każdą zgodę w swoim zasięgu. „Nie pytaj” nie rusza węższej prośby
    („na #sklep zawsze pytaj”, „o parkingu pytaj”), chyba że osoba powiedziała wprost „wszędzie” albo „o nic”."""
    if stara.cale or nowa.cale or stara.decyzja == nowa.decyzja or ZAKAZ in (stara.decyzja, nowa.decyzja):
        return False
    if nowa.decyzja == NIE_PYTAJ and nowa.skutek == POLECENIA:
        return o_poleceniach(stara) and nowa.zadanie in ("", stara.zadanie)
    if nowa.temat and nowa.temat != stara.temat:
        return False
    if (nowa.zadanie and nowa.zadanie != stara.zadanie) or not _skutek_w(nowa.skutek, stara.skutek):
        return False
    if nowa.decyzja == PYTAJ:
        return _miejsce_w(nowa, stara)
    if nowa.wprost:
        return True
    return stara.temat == nowa.temat and _miejsce_w(nowa, stara) and _miejsce_w(stara, nowa)


def _styka(x: Wpis, w: Wpis) -> bool:
    """Czy decyzja `x` mówi choć częściowo o tym samym skutku i miejscu co `w`."""
    if w.cale:  # zgoda na całe zadanie: czego dotyczy, mówi jej zasięg, a bez niego może to być wszystko
        z = w.granice.get("zasieg") or {}
        pary = [(s, m) for s in z.get("skutki") or (WSZYSTKO,) for m in z.get("miejsca") or (WSZEDZIE,)]
        return any(_styka(x, replace(w, skutek=s, miejsce=m, nazwa="")) for s, m in pary)
    if x.cale:
        return bool(w.zgody & x.zgody)
    skutek = _skutek_w(x.skutek, w.skutek) or _skutek_w(w.skutek, x.skutek)
    return skutek and (_miejsce_w(x, w) or _miejsce_w(w, x))


def nowsza(s: Any, w: Wpis) -> Wpis | None:
    """Decyzja tej osoby późniejsza niż słowa z `w`, która im przeczy. Dla zgody: zakaz, „pytaj” albo odwołanie w tym
    samym miejscu. Dla prośby „pytaj”: zgoda, która by ją zakończyła. Zakaz zapisuje się zawsze."""
    if w.utworzono is None or w.decyzja == ZAKAZ:
        return None
    from openkamil import zasada_pytania

    kto = zasada_pytania.klucze(w.kto) if ":" in w.kto or w.kto == zgody.SWOBODA_KTO else {w.kto}
    q = select(DecyzjaZgody).where(DecyzjaZgody.kto.in_(sorted(kto))).order_by(DecyzjaZgody.id.desc())
    for x in map(_widok, s.scalars(q)):
        if w.decyzja == PYTAJ:
            if x.koniec is None and x.utworzono > w.utworzono and x.decyzja == NIE_PYTAJ and _konczy(x, w):
                return x
            continue
        if (x.zadanie and w.zadanie and x.zadanie != w.zadanie) or (x.temat and x.temat != w.temat) or not _styka(x, w):
            continue
        if x.decyzja != NIE_PYTAJ:
            wazna = x.koniec is None or (x.decyzja == PYTAJ and x.zakonczyl != POMYLKA)
            if x.utworzono > w.utworzono and wazna and not x.granice.get("wyjatek"):
                return x
        elif x.koniec is not None and x.koniec > w.utworzono and _przez_osobe(x):
            return x
    from openkamil import decyzje_dawne

    return decyzje_dawne.nowsza(s, w, kto)


def _przez_osobe(x: Wpis) -> bool:
    """Zgodę odwołała osoba, a nie termin, nowsza zgoda ani usunięcie pomyłki."""
    return bool(x.zakonczyl) and x.zakonczyl != "termin" and not x.zakonczyl.startswith((ZASTAPIL, POMYLKA))


def _klucz(w: Wpis | DecyzjaZgody) -> tuple[str, ...]:
    return w.kto, w.skutek, w.miejsce, w.zadanie, w.temat


def zapisz(w: Wpis, s: Any = None, *, konczy: bool = True) -> Wpis:
    """Zapisuje decyzję i w tej samej chwili kończy te, które zastępuje. Ponowiona decyzja jest nowa: liczy się od słów,
    które osoba napisała teraz. `konczy=False`: przeniesienie dawnych zapisów, zastępuje tylko ten sam."""
    if s is None:
        with sesja() as s:
            return zapisz(w, s, konczy=konczy)
    from openkamil import zasada_pytania

    if konczy and (x := nowsza(s, w)) is not None:
        raise Nieaktualna(x)
    teraz = w.utworzono or zgody._teraz()
    w = replace(
        w,
        miejsce=(w.miejsce if w.granice.get("slowa") else klucz_miejsca(w.miejsce))[:500],
        nazwa=w.nazwa[:200],
        temat=w.temat[:200],
        utworzono=teraz,
    )
    konczone, poprzednia = [], None
    kto = zasada_pytania.klucze(w.kto) if ":" in w.kto or w.kto == zgody.SWOBODA_KTO else {w.kto}
    for x in _czynne(s, kto):
        if _klucz(x) == _klucz(w):
            poprzednia, konczone = x.id, [*konczone, x]
        elif konczy and zgody._utc(x.utworzono) <= teraz and _konczy(w, _widok(x)):
            konczone.append(x)
    q = select(DecyzjaZgody).where(DecyzjaZgody.koniec.is_(None), DecyzjaZgody.kto == w.kto)
    for x in s.scalars(q):  # po terminie: nie działa, ale zajmuje miejsce w bazie
        if x not in konczone and _klucz(x) == _klucz(w):
            x.koniec, x.zakonczyl = zgody._utc(x.wazna_do) or teraz, "termin"
    for x in konczone:
        x.koniec, x.zakonczyl = teraz, ZASTAPIL
    s.flush()
    nowa = DecyzjaZgody(
        **{k: getattr(w, k) for k in Wpis.__dataclass_fields__ if k not in ("id", "granice", "poprzednia", "udzielil")},
        granice=json.dumps(w.granice, ensure_ascii=False, sort_keys=True),
        udzielil=w.udzielil or w.kto,
        poprzednia=poprzednia,
    )
    s.add(nowa)
    s.flush()
    for x in konczone:
        x.zakonczyl = f"{ZASTAPIL}{nowa.id}"
        for y in s.scalars(q.where(DecyzjaZgody.razem == x.id)):  # wyjątki odchodzą razem ze swoją zgodą
            if y.id != nowa.id:
                y.koniec, y.zakonczyl = teraz, f"{ZASTAPIL}{nowa.id}"
    if konczy:
        from openkamil import decyzje_dawne

        decyzje_dawne.zakoncz(s, _widok(nowa), kto)
    s.flush()
    return _widok(nowa)


def zastapione(nr: int) -> list[Wpis]:
    """Decyzje i dawne zapisy, które zakończyła decyzja o tym numerze."""
    from openkamil import decyzje_dawne

    with sesja() as s:
        q = select(DecyzjaZgody).where(DecyzjaZgody.zakonczyl == f"{ZASTAPIL}{nr}").order_by(DecyzjaZgody.id)
        return [*map(_widok, s.scalars(q)), *decyzje_dawne.zakonczone(s, nr)]


def do_przywrocenia(w: Wpis, kto: str) -> bool:
    """Czy to zakończona zgoda tej osoby, która może jeszcze wrócić."""
    from openkamil import zasada_pytania

    if w.decyzja != NIE_PYTAJ or w.koniec is None or w.miejsce.startswith(CALE):
        return False
    po_terminie = w.wazna_do is not None and zgody._utc(w.wazna_do) <= zgody._teraz()
    return not po_terminie and bool({w.kto, w.udzielil} & zasada_pytania.klucze(kto))


def przywroc(nr: int, kto: str, kiedy: datetime) -> Wpis | None:
    """Zgoda, którą zakończyło „pytaj” albo odwołanie, działa znowu na prośbę osoby: z tym samym zakresem i terminem,
    liczona od nowych słów. None: to nie jest taka zgoda tej osoby."""
    with sesja() as s:
        x = s.get(DecyzjaZgody, nr)
        if x is None or not do_przywrocenia(_widok(x), kto):
            return None
        return zapisz(replace(_widok(x), id=0, koniec=None, zakonczyl=None, poprzednia=None, utworzono=kiedy), s)


@dataclass(frozen=True)
class Cofniete:
    zakonczone: tuple[Wpis, ...]
    wrocily: tuple[Wpis, ...] = ()
    teraz: Wpis | None = None  # przy odwołaniu: zapisana prośba „pytaj”


def _inna_zgoda(s: Any, moje: Collection[str], w: Wpis) -> bool:
    """Czy po zdjęciu `w` coś z tego dalej szłoby bez pytania."""
    from openkamil import decyzje_dawne

    wszystkie = (*map(_widok, _czynne(s, moje)), *decyzje_dawne.widoki(moje, s))
    return any(x.decyzja == NIE_PYTAJ and (x.zgoda or w.id not in (x.id, x.razem)) and _styka(w, x) for x in wszystkie)


def cofnij(
    nr: int,
    kto: str,
    powod: str,
    cytat: str = "",
    *,
    kiedy: datetime | None = None,
    wyczerpana: Callable[[Wpis], bool] = lambda w: False,
    sama: bool = False,
) -> Cofniete | None:
    """`pomylka`: kończy ten zapis i wznawia to, co zastąpił, jeśli nadal jest ważne. `odwolanie`: kończy go i odtąd
    Kamil pyta w tym miejscu; żadna starsza ani szersza zgoda się nie włącza. None: to nie jest czynna decyzja osoby.
    `kiedy`: chwila słów, którymi osoba o to prosi. `sama`: osoba każe tylko zapomnieć tę zasadę, więc nowa prośba
    „pytaj” powstaje jedynie wtedy, gdy bez niej działałaby dalej inna jej zgoda na to samo."""
    if powod not in (POMYLKA, ODWOLANIE):
        raise ValueError(f"nieznany powód: {powod}")
    from openkamil import zasada_pytania

    teraz, moje = kiedy or zgody._teraz(), zasada_pytania.klucze(kto)
    with sesja() as s:
        w = s.get(DecyzjaZgody, nr)
        if w is None or w.koniec is not None or not {w.kto, w.udzielil} & moje:
            return None
        widok = _widok(w)
        nowa = None
        if (
            powod == ODWOLANIE
            and widok.decyzja == NIE_PYTAJ
            and not widok.cale
            and not (sama and not _inna_zgoda(s, moje, widok))
        ):
            pytaj = Wpis(
                widok.kto, widok.skutek, widok.miejsce, PYTAJ, widok.nazwa, widok.zadanie, widok.temat,
                {"odwolana": True}, cytat, udzielil=kto, zespol=widok.zespol, utworzono=teraz,
            )  # fmt: skip
            nowa = zapisz(pytaj, s)
        razem = [w, *s.scalars(select(DecyzjaZgody).where(DecyzjaZgody.razem == nr, DecyzjaZgody.koniec.is_(None)))]
        for x in razem:
            x.koniec, x.zakonczyl = teraz, f"{ZASTAPIL}{nowa.id}" if nowa else (kto if powod == ODWOLANIE else POMYLKA)
        s.flush()
        wrocily = []
        if powod == POMYLKA:
            q = select(DecyzjaZgody).where(DecyzjaZgody.zakonczyl == f"{ZASTAPIL}{nr}").order_by(DecyzjaZgody.id)
            zajete = {_klucz(x) for x in _czynne(s, moje)}
            for x in s.scalars(q):
                po_terminie = x.wazna_do is not None and zgody._utc(x.wazna_do) <= teraz
                if po_terminie or _klucz(x) in zajete or wyczerpana(_widok(x)):
                    continue
                x.koniec = x.zakonczyl = None
                wrocily.append(x)
            s.flush()
        from openkamil import decyzje_dawne

        dawne = decyzje_dawne.wznow(s, nr) if powod == POMYLKA else []
        return Cofniete(tuple(map(_widok, razem)), (*map(_widok, wrocily), *dawne), nowa)
