"""Gotowi specjaliści: role do włączenia jednym kliknięciem (Biurko, aplikacja) albo zdaniem (specjalista_zapisz).

Włączenie kopiuje treść (specjalisci_gotowi_tresc.py) do zwykłego specjalisty. Od tej chwili należy do firmy: zmienia się go
słowami, a nowsza wersja programu go nie rusza. Wyłączony i włączony znowu wraca z tym, co firma w nim zmieniła. Skąd
pochodzi, mówi wpis w `meta`, dlatego po zmianie nazwy rola nie wraca na listę do włączenia, a Biurko wie, które
pierwsze zlecenia pokazać.

Rola nie dostaje żadnych aplikacji, praw ani zgód: pracuje na tym, co ma osoba, która zleca. Bez podłączonej poczty
dostaje trzy zlecenia, które jej nie potrzebują.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil import seria, specjalisci
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.specjalisci import Widok
from openkamil.specjalisci_gotowi_tresc import WZORY, Wzor
from openkamil.zadania_start import Zadanie

if TYPE_CHECKING:
    from openkamil.biurko import Kto
    from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

DNI_PROB = 14  # tyle dni po włączeniu Biurko pokazuje pierwsze zlecenia
NAJWYZEJ_NOWYCH = 2  # dla tylu ostatnio włączonych naraz
NA_LISCIE = 6  # tylu działających specjalistów wymienia Biurko
MAX_CO_ROBI = 120
PROBA = "specjalista:"  # początek id zlecenia na próbę: „specjalista:12:1”

NOWY, WROCIL = "nowy", "wrocil"
BEZ_ZMIAN = "bez zmian"

_blokada = threading.Lock()  # dwa kliknięcia naraz to jeden specjalista


@dataclass(frozen=True)
class Dziala:
    nazwa: str
    rola: str
    wspolny: bool  # False: zna go tylko ta osoba
    zmieni: bool  # czy ta osoba może go zmienić i wyłączyć


@dataclass(frozen=True)
class NaBiurku:
    """Co pokazać na Biurku tej osoby."""

    nowi: tuple[tuple[str, tuple[Zadanie, ...]], ...] = ()  # (nazwa, pierwsze zlecenia), od ostatnio włączonego
    do_wlaczenia: tuple[Wzor, ...] = ()
    pierwsi: bool = True  # w zespole nie ma jeszcze żadnego specjalisty
    dzialaja: tuple[Dziala, ...] = ()
    wylaczeni: tuple[str, ...] = ()  # wrócą, gdy ta osoba napisze „włącz …”


def wybierz(nazwa: str) -> Wzor:
    """Wzór po kluczu albo nazwie, polskiej lub angielskiej."""
    szukana = seria.klucz(nazwa)
    for w in WZORY.values():
        if szukana in {seria.klucz(x) for x in (w.klucz, w.pl.nazwa, w.en.nazwa)}:
            return w
    raise BladPamieci(
        f"nie ma gotowego specjalisty „{nazwa}”. Są: {', '.join(w.pl.nazwa for w in WZORY.values())}. "
        "Innego załóż bez pola gotowy: podaj rola i instrukcja"
    )


def _przegladarka() -> bool:
    from openkamil.przegladarka.narzedzia_przegladarki import wlaczone

    return wlaczone()


def poczta() -> bool:
    """Czy Kamil ma skrzynkę: podłączoną albo zalogowaną w swojej przeglądarce."""
    try:
        from openkamil.poczta import konta, w_przegladarce

        return bool(konta.lista() or w_przegladarce.zalogowane())
    except Exception:  # noqa: BLE001  (bez tej wiedzy zostają zlecenia, które działają bez poczty)
        log.warning("gotowi specjaliści: nie sprawdziłem poczty", exc_info=True)
        return False


# --- skąd pochodzi ----------------------------------------------------------------------------------------------------
def _pochodzenie(ludzie: Iterable[Widok]) -> dict[int, tuple[Wzor, datetime]]:
    klucze = {f"{specjalisci.META_GOTOWY}{x.id}": x.id for x in ludzie}
    wynik = {}
    with sesja() as s:
        for m in s.scalars(select(Meta).where(Meta.klucz.in_(klucze))) if klucze else ():
            try:
                d = json.loads(m.wartosc)
                wynik[klucze[m.klucz]] = WZORY[d["rola"]], datetime.fromisoformat(d["od"])
            except (KeyError, TypeError, ValueError):  # rola, której ta wersja programu nie zna
                continue
    return wynik


def _oznacz(id_: int, w: Wzor) -> None:
    dane = json.dumps({"rola": w.klucz, "od": datetime.now(UTC).isoformat(timespec="seconds")})
    with sesja() as s:
        s.merge(Meta(klucz=f"{specjalisci.META_GOTOWY}{id_}", wartosc=dane))


def _obecny(ludzie: list[Widok], w: Wzor, skad: dict[int, tuple[Wzor, datetime]]) -> Widok | None:
    """Włączony wcześniej (także pod nową nazwą) albo własny specjalista firmy o tej samej nazwie."""
    if x := next((x for x in ludzie if x.id in skad and skad[x.id][0] is w), None):
        return x
    return specjalisci.znajdz(ludzie, w.pl.nazwa) or specjalisci.znajdz(ludzie, w.en.nazwa)


def obecny(g: Gdzie, miejsce: Miejsce | None, w: Wzor, *, wspolny: bool) -> Widok | None:
    """`wspolny`: liczą się tylko ci, których widzi cały zespół."""
    ludzie = [x for x in specjalisci.widoczni(g, miejsce) if x.zakres == "zespol" or not wspolny]
    return _obecny(ludzie, w, _pochodzenie(ludzie))


def obecni(g: Gdzie) -> dict[str, Widok]:
    """Klucz roli → specjalista, który już się nią zajmuje. W aplikacji liczy się każdy, którego widzi właściciel."""
    ludzie = specjalisci.widoczni(g)
    skad = _pochodzenie(ludzie)
    return {w.klucz: x for w in WZORY.values() if (x := _obecny(ludzie, w, skad)) is not None}


# --- włączenie --------------------------------------------------------------------------------------------------------
def _umiejetnosci(g: Gdzie, w: Wzor, en: bool, zakres: str) -> list[str]:
    """Bez tych, które firma wyłączyła: specjalista nie sięga po coś, czego nie ma."""
    from openkamil import umiejetnosci

    sa = {seria.klucz(p.nazwa) for p in umiejetnosci.wszystkie(g, osobiste=zakres == "osoba")}
    return [n for n in w.tresc(en).umiejetnosci if seria.klucz(n) in sa]


def wlacz(
    g: Gdzie,
    miejsce: Miejsce | None,
    w: Wzor,
    *,
    en: bool = False,
    zakres: str = "zespol",
    nazwa: str | None = None,
    wspolny: bool | None = None,
    wlasciciel: bool = False,
    **wlasne: object,
) -> tuple[Widok, str]:
    """(specjalista, NOWY albo WROCIL; puste: już działał i zostaje bez zmian). `wlasne`: pola podane przez osobę,
    zamiast tych ze wzoru; bez nich wraca ten, którego wyłączono. `wspolny`: jak w `obecny`; bez podania zależy od
    zakresu. `wlasciciel`: osoba jest właścicielem konta, więc może przywrócić także cudzego."""
    t = w.tresc(en)
    pola = {"rola": t.rola, "instrukcja": t.instrukcja, "ikona": w.ikona} | {
        k: v for k, v in wlasne.items() if v not in (None, "", BEZ_ZMIAN)
    }
    po_staremu = nazwa is None and all(v in (None, "", BEZ_ZMIAN) for v in wlasne.values())
    with _blokada:
        if x := obecny(g, miejsce, w, wspolny=zakres == "zespol" if wspolny is None else wspolny):
            return x, ""
        if po_staremu and (x := _przywroc_wylaczonego(g, miejsce, w, zakres, wlasciciel)):
            return x, WROCIL
        pola.setdefault("umiejetnosci", _umiejetnosci(g, w, en, zakres))
        x, _ = specjalisci.zapisz(g, miejsce, None, nazwa or t.nazwa, zakres=zakres, **pola)
        _oznacz(x.id, w)
    return x, NOWY


def _przywroc(g: Gdzie, miejsce: Miejsce | None, x: Widok) -> Widok | None:
    """Cofa wyłączenie. Gdy jego nazwy używa już ktoś inny, wraca z numerem. None: nie ma już czego cofnąć."""
    try:
        specjalisci.cofnij(x, pod_wolna=True)
    except BladPamieci:
        return None
    return next((y for y in specjalisci.widoczni(g, miejsce) if y.id == x.id), None)


def _wylaczeni(g: Gdzie, miejsce: Miejsce | None, wlasciciel: bool) -> list[Widok]:
    """Których ta osoba może przywrócić, ostatnio wyłączeni pierwsi."""
    ludzie = [x for x in specjalisci.widoczni(g, miejsce, usunieci=True) if specjalisci.moze_zmienic(g, x, wlasciciel)]
    return sorted(ludzie, key=lambda x: (x.wroci_do, x.id), reverse=True)


def _przywroc_wylaczonego(g: Gdzie, miejsce: Miejsce | None, w: Wzor, zakres: str, wlasciciel: bool) -> Widok | None:
    ludzie = [x for x in _wylaczeni(g, miejsce, wlasciciel) if x.zakres == zakres]
    skad = _pochodzenie(ludzie)
    if (x := _obecny(ludzie, w, skad)) is None or (wrocil := _przywroc(g, miejsce, x)) is None:
        return None
    if x.id in skad:
        _oznacz(x.id, w)  # zlecenia na próbę pokażą się znowu
    return wrocil


def od_nowa(g: Gdzie, miejsce: Miejsce | None, x: Widok, w: Wzor, *, en: bool) -> tuple[Widok, str]:
    """Rola, instrukcja i umiejętności jak w gotowej roli. Nazwa, wiedza, aplikacje i ikona zostają. Da się cofnąć."""
    t = w.tresc(en)
    umiejetnosci = _umiejetnosci(g, w, en, x.zakres)
    wynik = specjalisci.zapisz(
        g, miejsce, x, x.nazwa, zakres=x.zakres, rola=t.rola, instrukcja=t.instrukcja, umiejetnosci=umiejetnosci
    )
    _oznacz(x.id, w)
    return wynik


# --- aplikacja: także specjaliści założeni przez firmę ----------------------------------------------------------------
WLASNY = "wlasny-"  # początek klucza specjalisty, który nie jest gotową rolą: „wlasny-12”


def wlasni(g: Gdzie) -> list[Widok]:
    zajete = {x.id for x in obecni(g).values()}
    return [x for x in specjalisci.widoczni(g) if x.id not in zajete]


def do_przywrocenia(g: Gdzie, *, wlasciciel: bool) -> tuple[dict[str, Widok], list[Widok]]:
    """Wyłączeni, których ta osoba może przywrócić: ci, z którymi wróci „Włącz” przy gotowej roli (klucz roli →
    specjalista), i pozostali."""
    ludzie = _wylaczeni(g, None, wlasciciel)
    wspolni = [x for x in ludzie if x.zakres == "zespol"]
    skad, dziala = _pochodzenie(wspolni), obecni(g)
    role = {
        w.klucz: x for w in WZORY.values() if w.klucz not in dziala and (x := _obecny(wspolni, w, skad)) is not None
    }
    zajete = {x.id for x in role.values()}
    return role, [x for x in ludzie if x.id not in zajete]


def klucz(g: Gdzie, x: Widok) -> str:
    """Pod którą pozycją widać działającego w aplikacji."""
    return next((k for k, y in obecni(g).items() if y.id == x.id), f"{WLASNY}{x.id}")


def _wlasny(g: Gdzie, klucz: str, *, usunieci: bool) -> Widok | None:
    return next((x for x in specjalisci.widoczni(g, usunieci=usunieci) if f"{WLASNY}{x.id}" == klucz), None)


def wlacz_wlasnego(g: Gdzie, klucz: str) -> Widok | None:
    """Przywraca wyłączonego. None: nie ma takiego."""
    with _blokada:
        if x := _wlasny(g, klucz, usunieci=False):
            return x
        if (x := _wlasny(g, klucz, usunieci=True)) is None:
            return None
        specjalisci.cofnij(x, pod_wolna=True)
        return _wlasny(g, klucz, usunieci=False)


def wylacz(g: Gdzie, klucz: str) -> Widok | None:
    """Wyłącza w aplikacji. None: już nie działał."""
    with _blokada:
        x = obecni(g).get(klucz) if klucz in WZORY else _wlasny(g, klucz, usunieci=False)
        if x is not None:
            specjalisci.usun(g, x)
        return x


# --- pierwsze zlecenia ------------------------------------------------------------------------------------------------
def proby(x: Widok, w: Wzor, *, en: bool, z_poczta: bool) -> tuple[Zadanie, ...]:
    """Trzy zlecenia na próbę, zaadresowane do specjalisty pod jego obecną nazwą."""
    t = w.tresc(en)
    lista = [(str(i), p) for i, p in enumerate(t.proby, 1)]
    if z_poczta:
        lista = [*lista[:2], ("poczta", t.poczta)]
    return tuple(Zadanie(f"{PROBA}{x.id}:{i}", p.nazwa, p.wynik, p.polecenie.format(x.nazwa)) for i, p in lista)


def _gdzie(k: Kto) -> Gdzie:
    return Gdzie(k.zapis, f"{k.kanal}:{k.zespol}", autor=k.osoba, prywatna=True)


def _do_powrotu(k: Kto) -> tuple[str, ...]:
    """Wyłączeni, dla których nie ma przycisku „Włącz”. Bez tych, których nazwę ma już ktoś inny: słowa trafią do niego."""
    g = _gdzie(k)
    role, inni = do_przywrocenia(g, wlasciciel=k.jest_wlascicielem)
    ludzie = [*([] if moze_wlaczyc(k) else role.values()), *inni]
    zajete = {seria.klucz(x.nazwa) for x in specjalisci.widoczni(g)}
    return tuple(dict.fromkeys(x.nazwa for x in ludzie if seria.klucz(x.nazwa) not in zajete))


def _wspolni(k: Kto) -> list[Widok]:
    return [x for x in specjalisci.widoczni(_gdzie(k)) if x.zakres == "zespol"]


def _dzialaja(k: Kto) -> tuple[Dziala, ...]:
    """Biurko widzi tylko ta osoba, więc są tu też jej własni. Wspólni pierwsi."""
    from openkamil import biurko

    g = _gdzie(k)
    ludzie = sorted(specjalisci.widoczni(g), key=lambda x: x.zakres != "zespol")
    return tuple(
        Dziala(
            x.nazwa,
            biurko.skrot(x.rola, MAX_CO_ROBI),
            x.zakres == "zespol",
            specjalisci.moze_zmienic(g, x, k.jest_wlascicielem),
        )
        for x in ludzie
    )


def moze_wlaczyc(k: Kto) -> bool:
    """Na Biurku włącza właściciel konta AI, a na serwerze bez właściciela każdy z zespołu. Pozostali proszą słowami."""
    return k.jest_wlascicielem or k.wlasciciel is None


def na_biurku(k: Kto, en: bool) -> NaBiurku:
    try:
        ludzie = _wspolni(k)
        skad = _pochodzenie(ludzie)
        od = datetime.now(UTC) - timedelta(days=DNI_PROB)
        swiezi = sorted((x for x in ludzie if x.id in skad and skad[x.id][1] > od), key=lambda x: (skad[x.id][1], x.id))
        z_poczta = k.jest_wlascicielem and bool(swiezi) and poczta()
        nowi = tuple(
            (x.nazwa, proby(x, skad[x.id][0], en=en, z_poczta=z_poczta)) for x in swiezi[::-1][:NAJWYZEJ_NOWYCH]
        )
        brak = tuple(w for w in WZORY.values() if _obecny(ludzie, w, skad) is None) if moze_wlaczyc(k) else ()
        return NaBiurku(nowi, brak, not ludzie, _dzialaja(k), _do_powrotu(k))
    except Exception:  # noqa: BLE001  (reszta Biurka działa bez tej części)
        log.warning("biurko: nie sprawdziłem gotowych specjalistów", exc_info=True)
        return NaBiurku()


def zadanie(k: Kto, id_: str, en: bool) -> Zadanie | None:
    """Zlecenie z przycisku „Zleć”. None: takiego specjalisty już nie ma albo ta osoba nie może z niego skorzystać."""
    if not id_.startswith(PROBA):
        return None
    ludzie = _wspolni(k)
    skad = _pochodzenie(ludzie)
    for x in ludzie:
        if x.id in skad and id_.startswith(f"{PROBA}{x.id}:"):
            z_poczta = id_.endswith(":poczta") and k.jest_wlascicielem
            return next((z for z in proby(x, skad[x.id][0], en=en, z_poczta=z_poczta) if z.id == id_), None)
    return None


# --- słowa na Biurku i kliknięcie „Włącz” -----------------------------------------------------------------------------
TYTUL = "Gotowi specjaliści"
CO_TO = "Każdy zna jedną dziedzinę i pracuje dla całego zespołu. Zmienisz go potem zwykłym zdaniem."
NA_PROBE = "Nowy specjalista „{}”, na próbę:"
INNE_ZADANIA = "Inne gotowe zadania:"
DZIALA = "„{}” już działa dla całego zespołu. Na kanale napisz „@Kamil {}: …”, a w rozmowie ze mną „{}: …”."
PROBY_NIZEJ = "Niżej są trzy zlecenia na próbę."
BEZ_POCZTY = "Te zlecenia nie potrzebują poczty. O maile też możesz mnie poprosić: otworzę ją w swojej przeglądarce."
WROCIL_TAKI = "Wrócił taki, jaki był przed wyłączeniem."
NIE_TY = "Gotowych specjalistów włącza tu osoba, na której koncie AI pracuję. Możesz mnie o to poprosić na kanale."
NIE_WYSZLO = "Nie udało się włączyć „{}”. Kliknij jeszcze raz za chwilę."


def z_biurka(k: Kto, klucz: str, j, en: bool) -> str:  # noqa: ANN001
    """Odpowiedź na „Włącz”, w języku osoby. `j`: tłumaczenie zdania z polami (slowa_kart.w_jezyku)."""
    if (w := WZORY.get(klucz)) is None or not moze_wlaczyc(k):
        return j(NIE_TY) if w else j(NIE_WYSZLO, klucz[:40])
    try:
        x, stan = wlacz(_gdzie(k), None, w, en=en, wlasciciel=True)
        nowy = bool(_pochodzenie([x]))
    except Exception:  # noqa: BLE001  (nic nie powstało: osoba dowiaduje się o tym i może kliknąć jeszcze raz)
        log.warning("biurko: nie włączyłem gotowego specjalisty", exc_info=True)
        return j(NIE_WYSZLO, w.tresc(en).nazwa)
    zdania = [j(DZIALA, x.nazwa, x.nazwa, x.nazwa)]
    if stan == WROCIL:
        zdania.append(j(WROCIL_TAKI))
    if nowy:
        zdania.append(j(PROBY_NIZEJ))
        if k.jest_wlascicielem and not poczta() and _przegladarka():
            zdania.append(j(BEZ_POCZTY))
    return " ".join(zdania)


TWOI = "Twoi specjaliści"
TYLKO_TY = "{} (tylko Ty)"
JAK_WOLAC = "Na kanale napisz „@Kamil {}: …”, a w rozmowie ze mną „{}: …”."
JAK_WOLAC_WLASNEGO = "W rozmowie ze mną napisz „{}: …”."
JAK_ZMIENIC = "Zmienisz go, pisząc „{}: zapamiętaj, że …”, a wyłączysz, pisząc „wyłącz {}”."
WIECEJ_LUDZI = "I jeszcze {}. Napisz „pokaż specjalistów”, żeby zobaczyć wszystkich."
WYLACZENI = "Wyłączeni: {}. Napisz „włącz {}”, a wróci taki, jaki był."
NAJWYZEJ_WYLACZONYCH = 3


def jak_wroca(nazwy: Sequence[str], j) -> str:  # noqa: ANN001
    return j(WYLACZENI, ", ".join(nazwy[:NAJWYZEJ_WYLACZONYCH]), nazwy[0])


def jak_z_nimi(dzialaja: Iterable[Dziala], j) -> str:  # noqa: ANN001
    """Jedna podpowiedź pod spisem: jak zawołać, zmienić i wyłączyć. Przykład to ktoś, kogo ta osoba może zmienić."""
    x = next((x for x in dzialaja if x.zmieni), None) or next(iter(dzialaja))
    t = j(JAK_WOLAC, x.nazwa, x.nazwa) if x.wspolny else j(JAK_WOLAC_WLASNEGO, x.nazwa)
    return f"{t} {j(JAK_ZMIENIC, x.nazwa, x.nazwa)}" if x.zmieni else t


# --- słowa dla Kamila (specjalista_zapisz) ----------------------------------------------------------------------------
def opis_wzorow() -> str:
    return "; ".join(f"„{w.pl.nazwa}” ({w.pl.opis[0].lower()}{w.pl.opis[1:]})" for w in WZORY.values())


def dla_kamila(x: Widok, w: Wzor, *, en: bool, wlasciciel: bool) -> str:
    """Co powiedzieć osobie po włączeniu: pierwsze zlecenia i czego brakuje."""
    z_poczta = wlasciciel and poczta()
    lista = "\n".join(
        f"{i}. {z.nazwa} ({z.wynik}): „{z.polecenie}”" for i, z in enumerate(proby(x, w, en=en, z_poczta=z_poczta), 1)
    )
    t = (
        "Trzy zlecenia na próbę. Każde od razu daje gotowy wynik, bez załączników. Podaj je osobie słowo w słowo, żeby "
        f"mogła jedno skopiować:\n{lista}\nJeśli dała już konkretne zadanie z tej dziedziny, zamiast tego oddaj je "
        f"„{x.nazwa}” (specjalista_oddaj)."
    )
    if not z_poczta and _przegladarka():
        t += (
            " Te zlecenia działają bez poczty. Powiedz jednym zdaniem, że gdy osoba zaloguje się do poczty w "
            "przeglądarce Kamila, zrobi też: "
            f"{w.tresc(en).poczta.nazwa} ({w.tresc(en).poczta.wynik})."
        )
    return t
