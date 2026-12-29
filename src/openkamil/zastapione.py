"""Karta zastąpiona nowszą.

Człowiek czyta kartę i w następnej wiadomości poprawia jej treść. To już nowe zlecenie, więc nowa karta nie wie sama z
siebie o starej, a obie z przyciskami to dwa wpisy albo jeden z błędem. Dlatego:

- Kamil widzi czekające karty tej osoby z tej rozmowy, zanim zapisze coś nowego (`zapytaj`), i mówi, którą zastępuje
  (`zamiast=numer`) albo że to osobna sprawa (`zamiast=0`). Program niczego nie zgaduje po podobieństwie.
- Zastąpić można tylko kartę z tej samej rozmowy i tej samej osoby. O karcie innej osoby Kamil się dowiaduje, ale jej
  nie rusza.
- Kolejność: stara karta traci ważność jedną zmianą w bazie (tą samą, którą rusza kliknięcie), potem powstaje nowa.
  Gdy człowiek kliknął w tej chwili starą, wygrywa kliknięcie i nowej nie ma. Gdy nowa nie powstała, stara wraca.
- Spóźnione kliknięcie w starą niczego nie robi i prowadzi do nowej.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import re
from collections.abc import Callable, Collection
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select, update

from openkamil import dwa_teksty, karta_zbiorcza, nastepny_krok, po_zgodzie, powtorki, szkice
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.jezyk_okna import tytul_po_angielsku
from openkamil.pamiec import BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.szkice import WidokSzkicu

log = logging.getLogger(__name__)

# W argumentach zastąpionej karty. {"przed": n, "nr_starej": x, "narzedzie": …, "zlecenie": z}: nowa właśnie powstaje w zleceniu z i będzie
# miała numer większy niż n. {"nr": n}: numer pozycji, która ją zastąpiła.
KLUCZ = "_zastapiona"
MAX_NA_LISCIE = 10
MAX_TRESC = 700
SZUKAJ = 300  # tyle ostatnich kart osoby przeglądamy, szukając nowszej wersji


# --- co czeka w tej rozmowie ------------------------------------------------------------------------------------------
def _w_tej_rozmowie(p: Praca, sz: WidokSzkicu) -> bool:
    if p.miejsce is None:
        z = next(
            (z for x in karta_zbiorcza.pozycje(sz) if isinstance(z := x["argumenty"].get(powtorki.KLUCZ), dict)), {}
        )
        return bool(p.aplikacja) and z.get("rozmowa") == p.aplikacja
    m = p.miejsce
    if (sz.kanal, sz.rozmowa) != (m.kanal, m.rozmowa):
        return False
    # W rozmowie prywatnej poprawka często przychodzi nową wiadomością, nie odpowiedzią w wątku.
    return p.gdzie.prywatna or (sz.watek or "") == (m.watek or "")


def _dawniejsza(p: Praca, sz: WidokSzkicu) -> bool:
    return sz.id not in p.szkice and sz.utworzono < p.start and _w_tej_rozmowie(p, sz)


def wczesniejsze(p: Praca) -> list[WidokSzkicu]:
    """Karty, które ta osoba może poprawić tą wiadomością: jej własne, z tej rozmowy, sprzed tego zlecenia. Praca bez
    słów człowieka (stałe zadanie, zlecenie innej osoby) niczego nie poprawia."""
    if not p.zlecenie or p.rutyna is not None or p.przeglad:
        return []
    if not any(s.strip() for s in p.slowa) and not nastepny_krok.wybor(p):
        return []
    return [sz for sz in szkice.czekajace(p.zlecajacy) if sz.kto == p.zlecajacy and _dawniejsza(p, sz)]


def _innych_osob(p: Praca) -> list[WidokSzkicu]:
    m = p.miejsce
    if m is None or not p.zlecenie or not p.slowa or p.rutyna is not None or p.przeglad:
        return []
    with sesja() as s:
        kto = s.scalars(
            select(Szkic.kto)
            .where(Szkic.kanal == m.kanal, Szkic.rozmowa == m.rozmowa, Szkic.stan == szkice.CZEKA)
            .where(Szkic.kto != p.zlecajacy)
            .distinct()
        ).all()
    return [sz for k in kto for sz in szkice.czekajace(k) if sz.kto == k and _dawniejsza(p, sz)]


def _opis(sz: WidokSzkicu) -> str:
    linie = []
    for x in karta_zbiorcza.pozycje(sz):
        tresc = " ".join(str(x["podglad"]).split())
        tresc = tresc if len(tresc) <= MAX_TRESC else tresc[:MAX_TRESC].rstrip() + "…"
        linie.append(f"- nr {x['nr']}, {sz.narzedzie}: „{x['tytul']}”. Treść: {tresc}")
    return "\n".join(linie[:MAX_NA_LISCIE])


def zapytaj(p: Praca, zamiast: object) -> str | None:
    """Karty, o których Kamil jeszcze nie zdecydował, zamiast działania. None: nie ma o co pytać. Pyta raz na zlecenie:
    po odpowiedzi kolejne działania idą bez pytania."""
    moje = [sz for sz in wczesniejsze(p) if not powtorki.to_zlecenie(sz, p.zlecenie)]
    cudze = _innych_osob(p)
    nowe = {sz.id for sz in (*moje, *cudze)} - p.karty_rozwazone
    if not nowe:
        return None
    nr = _numer(zamiast)
    if nr or (nr == 0 and nowe <= p.karty_pokazane):  # numer sprawdziła już `wskazana`
        p.karty_rozwazone |= nowe
        return None
    p.karty_pokazane |= nowe
    czesci = ["Nic jeszcze nie zrobiłem, bo w tej rozmowie czekają już na kliknięcie wcześniejsze karty."]
    if moje:
        czesci.append(
            "Karty tej osoby:\n"
            + "\n".join(_opis(sz) for sz in moje[-MAX_NA_LISCIE:])
            + f"\nWywołaj to jeszcze raz z tymi samymi argumentami i z polem {karta_zbiorcza.ZAMIAST}. Numer karty, gdy "
            "człowiek zmienia to, co na niej stoi: nowa wersja ją zastąpi, a stara straci przyciski. 0, gdy to osobna "
            "sprawa: tamta karta zostaje."
        )
    if cudze:
        czesci.append(
            "Karty innych osób, których nie możesz zastąpić (każda decyduje o swojej):\n"
            + "\n".join(f"- „{sz.tytul}”" for sz in cudze[-MAX_NA_LISCIE:])
            + "\nGdy ta wiadomość poprawia jedną z nich, powiedz to człowiekowi: starą odrzuci tylko osoba, która ją "
            f"zleciła, inaczej mogą pójść obie wersje. {karta_zbiorcza.ZAMIAST}=0, gdy mimo to masz działać."
        )
    return "\n".join(czesci)


def _numer(surowe: object) -> int | None:
    try:
        return int(str(surowe).strip())
    except ValueError:
        return None


def wskazana(p: Praca, narzedzie: str, zamiast: object) -> tuple[int | None, WidokSzkicu | None]:
    """Co zastępuje to działanie: (numer, None) to pozycja karty z tego zlecenia, (numer, karta) to karta z wcześniejszej
    wiadomości. Zły numer to błąd, zanim cokolwiek powstanie."""
    if zamiast in (None, "") or _numer(zamiast) == 0:
        return None, None
    nr, dawne = _numer(zamiast), wczesniejsze(p)
    if (sz := z_numerem(dawne, nr)) is not None:
        return nr, sz
    try:
        return karta_zbiorcza.sprawdz_zamiast(p.szkice, narzedzie, zamiast), None
    except BladPamieci as e:
        stara = szkice.szkic(nr) if nr is not None else None
        if stara is not None and stara.kto == p.zlecajacy and _w_tej_rozmowie(p, stara):
            raise BladPamieci(co_z_nia(stara)) from None
        if dawne:
            p.karty_pokazane |= {k.id for k in dawne}
            raise BladPamieci(f"{e}. Z wcześniejszych wiadomości czekają:\n" + "\n".join(map(_opis, dawne))) from None
        raise


def z_numerem(karty: list[WidokSzkicu], nr: int | None) -> WidokSzkicu | None:
    return next((k for k in karty if any(x.get("nr") == nr for x in karta_zbiorcza.pozycje(k))), None)


def co_z_nia(sz: WidokSzkicu) -> str:
    """Dla modelu: czemu tej karty nie da się już poprawić."""
    if sz.stan == szkice.ZASTAPIONY:
        nowa = nowsza(sz)
        jest = f": nr {nowa.id} „{nowa.tytul}”, {_stan(nowa)}" if nowa is not None else ""
        return f"Karta nr {sz.id} jest już zastąpiona nowszą{jest}. Nic nowego nie zrobiłem"
    if sz.stan in (szkice.CZEKA, szkice.WYGASL):
        return (
            f"Karta nr {sz.id} „{sz.tytul}” powstała już po tej wiadomości albo wygasła, więc nie o niej pisał człowiek. "
            "Nic nowego nie zrobiłem. Zrób to bez jej numeru"
        )
    return (
        f"Karta nr {sz.id} „{sz.tytul}” już nie czeka: {_stan(sz)}. Wynik: {(sz.wynik or 'brak')[:300]}. Nic nowego nie "
        "zrobiłem. Powiedz człowiekowi, co się z nią stało, i popraw to, co da się jeszcze poprawić, zamiast robić to "
        "drugi raz"
    )


def _stan(sz: WidokSzkicu) -> str:
    if sz.wycofana:
        return f"wycofana ({sz.wycofana})"
    return {
        szkice.CZEKA: "czeka na kliknięcie",
        szkice.ZATWIERDZONY: "człowiek ją zatwierdził i właśnie się wykonuje",
        szkice.WYKONANY: "człowiek ją zatwierdził i jest wykonana",
        szkice.ODRZUCONY: "odrzucona",
        szkice.WYGASL: "wygasła bez kliknięcia, nic nie zrobione",
        szkice.BLAD: "zatwierdzona, ale wykonanie się nie udało",
    }.get(sz.stan, sz.stan)


# --- wymiana ----------------------------------------------------------------------------------------------------------
def zamien(p: Praca, n: Narzedzie, stara: WidokSzkicu, nr: int, slad: str, zrob: Callable[[], Any]) -> Any:
    """`zrob` tworzy nową wersję, gdy stara karta nie przyjmuje już kliknięć."""
    przed = _ostatni()
    wygral, _ = szkice._rozstrzygnij(stara.id, p.zlecajacy, szkice.ZASTAPIONY)
    if not wygral:
        jest = szkice.szkic(stara.id)
        raise BladPamieci(co_z_nia(jest) if jest is not None else f"karta nr {nr} już nie czeka")
    szkice.uzupelnij(stara.id, {KLUCZ: {"przed": przed, "nr_starej": nr, "narzedzie": n.nazwa, "zlecenie": p.zlecenie}})
    p.jezyk_karty = stara.en
    try:
        wynik = zrob()
    except BaseException:
        if (nowy := _nowy_numer(p, n.nazwa, przed, slad)) is not None:
            _dokoncz(p, stara, nr, nowy)
        else:
            _oddaj(stara.id)
        raise
    finally:
        p.jezyk_karty = None
    nowy = _nowy_numer(p, n.nazwa, przed, slad)
    if nowy is None:
        _oddaj(stara.id)
        return _dopisz(wynik, f"\nNowa wersja nie powstała, więc karta nr {nr} z wcześniejszej wiadomości czeka dalej.")
    reszta, przeszla = _dokoncz(p, stara, nr, nowy)
    zdanie = (
        f"\nZastąpiła kartę nr {nr} z wcześniejszej wiadomości: tamta straciła przyciski i mówi, że jest nowsza. Nie proś "
        "człowieka, żeby ją odrzucił."
    )
    if reszta:
        nazwy = "; ".join(f"„{t}”" for t in reszta)
        zdanie += (
            f" Pozostałe z tamtej karty czekają dalej, na nowej: {nazwy}."
            if przeszla
            else f" Pozostałych z tamtej karty nie udało się przenieść i już nie czekają: {nazwy}. Przygotuj je jeszcze raz."
        )
    return _dopisz(wynik, zdanie)


def _dopisz(wynik: Any, zdanie: str) -> Any:
    if isinstance(wynik, tuple):
        return (f"{wynik[0]}{zdanie}", *wynik[1:])
    return f"{wynik or ''}{zdanie}"


def _ostatni() -> int:
    with sesja() as s:
        return s.scalar(select(func.max(Szkic.id))) or 0


def _nowy_numer(p: Praca, narzedzie: str, przed: int, slad: str) -> int | None:
    """Numer pozycji, która zastępuje starą: czeka, jest zrobiona albo mogła się zrobić. Nieudana na pewno nie."""
    dawne = powtorki.z_tego_zlecenia(p.zlecajacy, p.zlecenie, narzedzie)
    if (byl := powtorki.taki_sam(dawne, slad)) is not None:  # to samo zrobione już wcześniej w tym zleceniu
        return karta_zbiorcza.numer(byl)
    return _po(p.zlecajacy, narzedzie, przed, lambda sz: powtorki.to_zlecenie(sz, p.zlecenie))


def _nowsze_od(kto: str, id_: int) -> list[WidokSzkicu]:
    with sesja() as s:
        q = select(Szkic).where(Szkic.kto == kto, Szkic.id > id_).order_by(Szkic.id.desc()).limit(SZUKAJ)
        return [szkice._widok(w) for w in s.scalars(q)]


def _po(kto: str, narzedzie: str, przed: int, pasuje: Callable[[WidokSzkicu], bool]) -> int | None:
    karty = [k for k in _nowsze_od(kto, przed) if k.narzedzie == narzedzie]
    zywe = (szkice.CZEKA, szkice.ZATWIERDZONY, szkice.WYKONANY)
    numery = [karta_zbiorcza.numer(x) for k in karty if pasuje(k) for x in karta_zbiorcza.osobno(k) if x.stan in zywe]
    return max((x for x in numery if x > przed), default=None)


def _oddaj(id_: int) -> None:
    """Nowa wersja nie powstała: stara karta znów przyjmuje kliknięcia."""
    with sesja() as s:
        sz = s.get(Szkic, id_)
        if sz is None or sz.stan != szkice.ZASTAPIONY:
            return
        a = json.loads(sz.argumenty)
        a.pop(KLUCZ, None)
        s.execute(
            update(Szkic)
            .where(Szkic.id == id_, Szkic.stan == szkice.ZASTAPIONY)
            .values(
                stan=szkice.CZEKA,
                argumenty=json.dumps(a, ensure_ascii=False),
                rozstrzygnal=None,
                rozstrzygnieto=None,
            )
            .execution_options(synchronize_session=False)
        )


def _dokoncz(p: Praca, stara: WidokSzkicu, nr: int, nowy: int) -> tuple[list[str], bool]:
    """Stara wskazuje nową i traci przyciski. Zwraca tytuły jej pozostałych pozycji i to, czy przeszły na nową kartę."""
    from openkamil import narzedzia

    reszta = przenies_reszte(p, stara, {nr})
    szkice.uzupelnij(stara.id, {KLUCZ: {"nr": nowy}})
    szkice.po_rozstrzygnieciu(stara.id)
    narzedzia.pokaz_wynik_na_karcie(stara.id, "")
    return reszta


def przenies_reszte(p: Praca, stara: WidokSzkicu, numery: Collection[int]) -> tuple[list[str], bool]:
    """Działania ze zdjętej karty poza `numery` idą na nową. Oddaje ich tytuły i to, czy się udało."""
    from openkamil import narzedzia

    n = narzedzia._po_nazwie(stara.narzedzie, p=p)
    poz = karta_zbiorcza.pozycje(stara)
    reszta = [x for x in poz if x.get("nr") not in numery]
    przeszla = True
    try:
        for karta in _karty_z(p.gdzie, p.miejsce, stara, reszta, n.razem if n is not None else None):
            _na_karty_zlecenia(p, n, karta)
    except BladPamieci:  # np. za dużo czekających kart: nowa wersja już jest, więc Kamil dostaje listę do powtórzenia
        log.warning("reszta karty %s", stara.id, exc_info=True)
        przeszla = False
    if n is not None and n.porzuc is not None:
        zostaje = [x["argumenty"] for x in reszta] if przeszla else []
        n.porzuc([x["argumenty"] for x in poz], [*zostaje, *narzedzia._z_kart(p, n)])
    return [x["tytul"] for x in reszta], przeszla


def _karty_z(
    gdzie: Gdzie, miejsce: Miejsce | None, stara: WidokSzkicu, poz: list[dict], razem: karta_zbiorcza.Razem | None
) -> list[WidokSzkicu]:
    if not poz:
        return []
    droga = po_zgodzie.polacz(stara.argumenty, {})
    podglad = razem([dict(x) for x in poz]) if len(poz) > 1 and razem is not None else None
    if podglad is not None:
        grupy = [(poz, podglad)]
    else:
        grupy = [([x], szkice.Podglad(x["tytul"], x["podglad"], komu=x.get("komu"), dokad=x.get("dokad"))) for x in poz]
    grupy = [(g, dataclasses.replace(wyglad, jeden_jezyk=True)) for g, wyglad in grupy]  # z zapisanej karty
    return [
        szkice.zapisz(
            gdzie, stara.kto, stara.narzedzie, karta_zbiorcza._argumenty(g, droga), wyglad, miejsce, en=stara.en
        )
        for g, wyglad in grupy
    ]


def _na_karty_zlecenia(p: Praca, n: Narzedzie | None, karta: WidokSzkicu) -> None:
    from openkamil import narzedzia

    if n is None or n.razem is None:
        p.szkice.append(karta.id)
        return
    try:
        _, wspolny = karta_zbiorcza.dolacz(karta, p.szkice, n.razem)
        if wspolny is not None:
            narzedzia._zapisz_cala_liste(p, wspolny.calosc)
    except BladPamieci:  # nie mieszczą się razem: zostają osobno
        if karta.id not in p.szkice:
            p.szkice.append(karta.id)


# --- wycofanie na słowo człowieka -------------------------------------------------------------------------------------
def slowa_osoby(p: Praca, cytat: object) -> bool:
    """Czy Kamil naprawdę przepisał słowa tej osoby z wiadomości tego zlecenia albo z dopisku w trakcie pracy. Propozycja,
    którą kliknęła, znaczy to samo co wpisana: tu chodzi tylko o wycofanie."""

    def proste(t: str) -> str:
        return " ".join(re.findall(r"\w+", t.casefold()))

    szukane = proste(str(cytat or ""))
    na_start = p.slowa_na_start or p.slowa
    teraz = [*p.slowa[:1], *(t for t in p.slowa[1:] if t not in na_start), *nastepny_krok.wybor(p)]
    return bool(szukane) and any(f" {szukane} " in f" {proste(t)} " for t in teraz)


# --- kliknięcie w starą kartę -----------------------------------------------------------------------------------------
def powstaje(sz: WidokSzkicu) -> bool:
    """Nowa wersja właśnie powstaje: nie wiadomo jeszcze, czy stara zniknie."""
    return sz.stan == szkice.ZASTAPIONY and "przed" in (sz.argumenty.get(KLUCZ) or {"przed": 0})


def nowsza(sz: WidokSzkicu) -> WidokSzkicu | None:
    """Karta z najnowszą wersją, także gdy tę, która zastąpiła starą, poprawiono jeszcze raz."""
    karty, byly = _nowsze_od(sz.kto, sz.id), {sz.id}
    while (nr := (sz.argumenty.get(KLUCZ) or {}).get("nr")) is not None:
        nast = z_numerem(karty, nr) or next((k for k in karty if k.id == nr), None)
        if nast is None or nast.id in byly:
            return None
        sz = nast
        byly.add(sz.id)
        if sz.stan != szkice.ZASTAPIONY:
            return next((x for x in karta_zbiorcza.osobno(sz) if karta_zbiorcza.numer(x) == nr), sz)
    return None


_NIC = {False: "Nic nie zrobiłem: ", True: "I didn’t do anything: "}
_POWSTAJE = {
    False: "właśnie poprawiam tę kartę. Nowa wersja zaraz pojawi się w tej rozmowie.",
    True: "I’m updating this card right now. The new version will appear in this conversation in a moment.",
}
_ZASTAPIONA = {False: "tę kartę zastąpiła nowsza.", True: "a newer card replaced this one."}
_NOWA = {
    szkice.CZEKA: {
        False: "Aktualna wersja czeka na Twoją zgodę w tej rozmowie: „{}” (szkic nr {}).",
        True: "The current version is waiting for your approval in this conversation: “{}” (draft no. {}).",
    },
    szkice.ZATWIERDZONY: {
        False: "Nowa wersja jest już zatwierdzona: „{}” (szkic nr {}).",
        True: "The new version is already approved: “{}” (draft no. {}).",
    },
    szkice.WYKONANY: {
        False: "Nowa wersja jest już zrobiona: „{}” (szkic nr {}).",
        True: "The new version is already done: “{}” (draft no. {}).",
    },
    szkice.ODRZUCONY: {
        False: "Nowsza też nie czeka już na zgodę: „{}” (szkic nr {}). Napisz, co mam zrobić, a przygotuję nową.",
        True: "The newer one is no longer waiting either: “{}” (draft no. {}). Tell me what to do and I’ll prepare a new one.",
    },
    szkice.WYGASL: {
        False: "Nowsza czekała na zgodę ponad 7 dni i wygasła: „{}” (szkic nr {}). Napisz „przygotuj jeszcze raz”.",
        True: "The newer one waited over 7 days and expired: “{}” (draft no. {}). Write “prepare it again”.",
    },
    szkice.BLAD: {
        False: "Nowszej wersji nie udało się wykonać: „{}” (szkic nr {}). Napisz „spróbuj jeszcze raz”.",
        True: "The newer version didn’t work: “{}” (draft no. {}). Write “try again”.",
    },
}
_GDZIES = {False: "Nowsza wersja jest w tej rozmowie.", True: "The newer version is in this conversation."}
GLOWA = {False: "Zastąpiona nowszą.", True: "Replaced by a newer card."}


def dokad(sz: WidokSzkicu) -> str:
    """Zdanie na starej karcie i po kliknięciu w nią: gdzie jest aktualna wersja i co się z nią dzieje."""
    en, nowa = dwa_teksty.po_angielsku(sz), nowsza(sz)
    if nowa is None or nowa.stan not in _NOWA:
        return _GDZIES[en]
    tytul = tytul_po_angielsku(nowa.tytul) if en else nowa.tytul  # taki, jaki człowiek widzi na nowej karcie
    return _NOWA[nowa.stan][en].format(tytul.rstrip("?"), nowa.id)


def po_kliknieciu(sz: WidokSzkicu) -> szkice.Rozstrzygniecie:
    en = dwa_teksty.po_angielsku(sz)
    if powstaje(sz):  # karta w komunikatorze zostaje, jak jest: może jeszcze wrócić do gry
        czeka = dataclasses.replace(sz, stan=szkice.CZEKA)
        return szkice.Rozstrzygniecie(False, szkice.CZEKA, _NIC[en] + _POWSTAJE[en], czeka)
    return szkice.Rozstrzygniecie(False, sz.stan, f"{_NIC[en]}{_ZASTAPIONA[en]} {dokad(sz)}", sz)


# --- po restarcie -----------------------------------------------------------------------------------------------------
def po_restarcie() -> None:
    """Program zniknął w trakcie wymiany: gdy nowa karta zdążyła powstać, stara na nią wskazuje, inaczej wraca."""
    with sesja() as s:
        wiersze = s.scalars(select(Szkic).where(Szkic.stan == szkice.ZASTAPIONY))
        karty = [sz for w in wiersze if powstaje(sz := szkice._widok(w))]
    for sz in karty:
        z = sz.argumenty.get(KLUCZ)
        if z is None:  # koniec programu między odebraniem przycisków a zapisem, co powstaje: nowej na pewno nie ma
            _oddaj(sz.id)
            continue
        nowy = _po(sz.kto, z.get("narzedzie"), z["przed"], lambda k, z=z: powtorki.to_zlecenie(k, z.get("zlecenie")))
        if nowy is None:
            _oddaj(sz.id)
        else:
            juz = {x.get("nr") for k in _nowsze_od(sz.kto, z["przed"]) for x in karta_zbiorcza.pozycje(k)}
            reszta = [x for x in karta_zbiorcza.pozycje(sz) if x.get("nr") not in {z.get("nr_starej"), *juz}]
            m = Miejsce(sz.kanal, sz.zespol, sz.rozmowa, sz.watek) if sz.kanal else None
            _karty_z(sz.gdzie, m, sz, reszta, None)
            szkice.uzupelnij(sz.id, {KLUCZ: {"nr": nowy}})
        log.info("szkic %s: wymiana przerwana restartem, nowa wersja %s", sz.id, nowy)
