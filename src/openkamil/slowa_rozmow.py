"""Trwały znak przy wiadomości z okna i telefonu: co w niej napisał człowiek.

Zgodą mogą być tylko słowa osoby. Część wiadomości układa jednak Kamil (kliknięta podpowiedź) albo program („Popraw”
z poprzednim szkicem, „Dokończ”), a pamięć o tym (`polecenia`) znika z końcem programu i gubi najstarsze wpisy. Dlatego
znak powstaje raz, gdy wiadomość przychodzi, leży w bazie i tylko stąd wszyscy biorą słowa osoby z historii rozmowy.

Wiadomość bez znaku (sprzed tej wersji, z innego programu, po błędzie zapisu) zostaje w rozmowie i Kamil ją czyta, ale
nie jest zgodą na nic: najwyżej raz więcej pojawi się karta. Zakaz z niej („jednak nie wysyłaj”) działa dalej, bo niczego
nie pozwala. Bieżąca wiadomość liczy się zawsze. Gdy całą napisał człowiek, znak trzyma sam odcisk, bez drugiej kopii
treści."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from openkamil import polecenia
from openkamil.db.modele import Rutyna, SlowaRozmowy
from openkamil.db.polaczenie import sesja
from openkamil.sterowanie import Zmiana

log = logging.getLogger(__name__)

CALA, CZESC, PODPOWIEDZ = "cala", "czesc", "podpowiedz"
Z_HISTORII = 20  # tyle wcześniejszych wiadomości osoby liczy się do zgody


def _odcisk(tekst: str) -> str:
    return hashlib.sha256(" ".join(tekst.split()).encode()).hexdigest()


def _bez_dopisku(tekst: str) -> str:
    from openkamil.rozmowa import przytoczone  # tu, bo pakiet rozmowa sam korzysta z poleceń

    return przytoczone.bez(tekst)


# --- podpowiedzi --------------------------------------------------------------------------------------------------------
def zapisz_podpowiedzi(rozmowa: str | None, lista: list[str]) -> list[str]:
    """Podpowiedzi pod odpowiedzią w tej rozmowie. Gdy nie da się ich zapamiętać na stałe, lepiej ich nie pokazać."""
    if not rozmowa or not lista:
        return lista
    try:
        znane = set(_podpowiedzi(rozmowa))
        with sesja() as s:
            s.add_all(
                SlowaRozmowy(rozmowa=rozmowa, rodzaj=PODPOWIEDZ, odcisk=_odcisk(t), tekst=t)
                for t in dict.fromkeys(lista)
                if t not in znane
            )
    except SQLAlchemyError:
        log.warning("podpowiedzi się nie zapisały, więc ich nie pokazuję", exc_info=True)
        return []
    return lista


def _podpowiedzi(rozmowa: str | None) -> list[str]:
    if not rozmowa:
        return []
    z = SlowaRozmowy
    with sesja() as s:
        return list(s.scalars(select(z.tekst).where(z.rozmowa == rozmowa, z.rodzaj == PODPOWIEDZ).order_by(z.id)))


def podpowiedz(rozmowa: str | None, tekst: str) -> str:
    """Podpowiedź, od której zaczyna się ta wiadomość. "": osoba napisała ją sama."""
    try:
        return polecenia.propozycja(tekst, _podpowiedzi(rozmowa))
    except SQLAlchemyError:
        log.warning("nie odczytano podpowiedzi z tej rozmowy", exc_info=True)
        return polecenia.propozycja(tekst)


# --- bieżąca wiadomość --------------------------------------------------------------------------------------------------
def slowa(rozmowa: str | None, tekst: str | None, wlasne: str | None = None) -> str:
    """Co w tej wiadomości napisał człowiek. `wlasne`: część, którą okno zna jako wpisaną przez osobę. Może tylko
    zawęzić: liczy się wtedy, gdy naprawdę jest w wiadomości. Zakaz zostaje także z podpowiedzi, bo osoba ją wybrała."""
    t = tekst or ""
    if wlasne is not None:
        if not wlasne.strip():
            return polecenia.same_zakazy(t)
        if polecenia.ulozone_przez_program(t):  # „Popraw”, formularz: jego słowa znamy dokładniej niż okno
            return polecenia.slowa_czlowieka(t) or _uwaga(t, wlasne.strip())
        if wlasne.strip() not in t:
            return polecenia.same_zakazy(t)
    try:
        podpowiedzi = _podpowiedzi(rozmowa)
        if wlasne is not None:
            krok = polecenia.propozycja(t, podpowiedzi)
            t = "\n".join(x for x in (krok, wlasne) if x) if krok and krok not in wlasne else wlasne
        if (z_zadania := _ze_stalego_zadania(rozmowa, t)) is not None:
            return z_zadania
    except SQLAlchemyError:  # nie wiadomo, czyje to słowa, więc nie są zgodą
        log.warning("nie odczytano, co w wiadomości napisał człowiek", exc_info=True)
        return polecenia.same_zakazy(t)
    return polecenia.slowa_czlowieka(t, podpowiedzi)


def _uwaga(tekst: str, uwaga: str) -> str:
    """„Popraw” z telefonu po ponownym uruchomieniu: uwaga osoby stoi w poleceniu w znanym miejscu, nad szkicem Kamila."""
    from openkamil.zgoda import jest_uwaga

    return uwaga if jest_uwaga(tekst, uwaga) else ""


def z_rozmowy(rozmowa: str | None, tekst: str) -> str:
    """Słowa osoby z wiadomości, która już jest w tej rozmowie, gdy znamy samą treść (karta pod odpowiedzią, nowe stałe
    zadanie). Jej znak wie więcej niż sama treść: także to, że resztę ułożyło okno."""
    try:
        znaki = _znaki(rozmowa) if rozmowa else []
    except SQLAlchemyError:
        log.warning("nie odczytano znaku wiadomości", exc_info=True)
        return polecenia.same_zakazy(tekst)
    odcisk = _odcisk(tekst)
    takie = [_z_wiersza(w, tekst) for w in znaki if w.odcisk == odcisk]
    return _teraz(rozmowa, tekst, min(takie, key=len) if takie else slowa(rozmowa, tekst))


def _teraz(rozmowa: str | None, tekst: str, jego: str) -> str:
    """Słowa dla pracy, która rusza od tej wiadomości. Czyste kliknięcie nie ma słów: po tym poznaje je reszta programu,
    a zakaz z niego czyta z samej podpowiedzi (`nastepny_krok.wybor`). W historii zakaz stoi już jako tekst."""
    klik = jego and podpowiedz(rozmowa, tekst) == tekst and jego == polecenia.same_zakazy(tekst)
    return "" if klik else jego


def _ze_stalego_zadania(rozmowa: str | None, tekst: str) -> str | None:
    """„Uruchom teraz” wysyła treść stałego zadania, a tę układa często Kamil. Liczą się słowa, którymi osoba o to
    zadanie poprosiła, o ile dalej obowiązują. None: to nie jest treść zadania."""
    from openkamil import rutyny
    from openkamil.ludzki_tekst import ludzki
    from openkamil.rutyny import aplikacja
    from openkamil.zgody import _jest_wlascicielem

    if not rozmowa or rozmowa.startswith("telefon-"):  # telefon na serwerze zespołu zadań właściciela nie widzi
        return None
    odcisk, wynik = _odcisk(tekst), None
    with sesja() as s:
        zadania = list(s.execute(select(Rutyna.id, Rutyna.tresc, Rutyna.kanal, Rutyna.zespol, Rutyna.wlasciciel)))
    for id_, tresc, kanal, zespol, osoba in zadania:
        kto = f"{kanal}:{zespol}:{osoba}"
        if odcisk not in (_odcisk(tresc), _odcisk(ludzki(kto, tresc))):
            continue
        jego = ""
        if (kanal == aplikacja.KANAL or _jest_wlascicielem(kto)) and not rutyny.bez_slow(id_):
            with sesja() as s:
                jego = rutyny.slowa(s, id_)
        if jego:
            return jego
        wynik = ""
    return wynik


def przyjmij(rozmowa: str | None, wiadomosc: int | None, tekst: str, wlasne: str | None = None) -> str:
    """Nowa wiadomość w rozmowie: jej znak w bazie i słowa osoby dla tej pracy. Ta sama wiadomość wysłana drugi raz
    (po zerwanym połączeniu, po ponownym uruchomieniu) zachowuje pierwszy znak."""
    if not rozmowa:
        return slowa(None, tekst, wlasne)
    odcisk = _odcisk(tekst)
    try:
        if wiadomosc is not None:
            stary = next((w for w in reversed(_znaki(rozmowa)) if w.wiadomosc == wiadomosc), None)
            if stary is not None and stary.odcisk == odcisk:
                return _teraz(rozmowa, tekst, _z_wiersza(stary, tekst))
    except SQLAlchemyError:
        log.warning("nie odczytano znaku wiadomości", exc_info=True)
        return polecenia.same_zakazy(tekst)
    jego = slowa(rozmowa, tekst, wlasne)
    if wlasne is not None and not wlasne.strip():  # jedno kliknięcie w zdanie, które ułożył Kamil
        zapisz_podpowiedzi(rozmowa, [tekst])
        polecenia.zaproponuj(tekst)
    oznacz(rozmowa, wiadomosc, tekst, jego)
    return _teraz(rozmowa, tekst, jego)


def oznacz(rozmowa: str, wiadomosc: int | None, tekst: str, jego: str) -> None:
    cala = bool(jego) and jego == _bez_dopisku(tekst)
    w = SlowaRozmowy(
        rozmowa=rozmowa,
        rodzaj=CALA if cala else CZESC,
        wiadomosc=wiadomosc,
        odcisk=_odcisk(tekst),
        tekst="" if cala else jego,
    )
    try:
        with sesja() as s:
            s.add(w)
    except SQLAlchemyError:  # bez znaku ta wiadomość nie będzie później zgodą
        log.warning("znak wiadomości się nie zapisał", exc_info=True)


def zmiana(rozmowa: str | None, wiadomosc: int | None, tekst: str, wlasne: str | None = None) -> Zmiana:
    """Dopisek do pracy w toku razem z tym, co jest w nim od człowieka."""
    t = tekst.strip()
    return Zmiana(t, slowa=przyjmij(rozmowa, wiadomosc, t, wlasne))


# --- historia -----------------------------------------------------------------------------------------------------------
def _znaki(rozmowa: str, s: Session | None = None) -> list[SlowaRozmowy]:
    z = SlowaRozmowy
    pytanie = select(z).where(z.rozmowa == rozmowa, z.rodzaj != PODPOWIEDZ).order_by(z.id)
    if s is not None:
        return list(s.scalars(pytanie))
    with sesja() as nowa:
        wiersze = list(nowa.scalars(pytanie))
        nowa.expunge_all()
    return wiersze


def _z_wiersza(w: SlowaRozmowy, tekst: str) -> str:
    if w.rodzaj == CZESC:
        return w.tekst
    return _bez_dopisku(tekst) if w.odcisk == _odcisk(tekst) else polecenia.same_zakazy(tekst)


def z_historii(rozmowa: str | None, wiadomosci: Iterable[tuple[object, str]], s: Session | None = None) -> list[str]:
    """Słowa osoby z wcześniejszych wiadomości (numer, treść), w tej samej kolejności. Bez znaku: najwyżej zakaz."""
    lista = list(wiadomosci)
    if not rozmowa or not lista:
        return [polecenia.same_zakazy(t) for _, t in lista]
    try:
        znaki = _znaki(rozmowa, s)
    except SQLAlchemyError:
        log.warning("nie odczytano, co w rozmowie napisał człowiek", exc_info=True)
        return [polecenia.same_zakazy(t) for _, t in lista]
    return [_ze_znakow(znaki, nr, t) for nr, t in lista]


def _ze_znakow(znaki: Sequence[SlowaRozmowy], nr: object, tekst: str) -> str:
    numer = type(nr) is int
    if numer and (swoj := next((w for w in reversed(znaki) if w.wiadomosc == nr), None)) is not None:
        return _z_wiersza(swoj, tekst)
    # Starsza aplikacja nie podaje numeru: zostaje sama treść, a przy dwóch takich samych ta, w której mniej jest osoby.
    odcisk = _odcisk(tekst)
    takie = [w for w in znaki if w.odcisk == odcisk and not (numer and w.wiadomosc is not None)]
    return min((_z_wiersza(w, tekst) for w in takie), key=len) if takie else polecenia.same_zakazy(tekst)


# --- porządki -----------------------------------------------------------------------------------------------------------
def usun(s: Session, rozmowa: str) -> None:
    """Razem z rozmową, w tej samej sesji."""
    s.execute(delete(SlowaRozmowy).where(SlowaRozmowy.rozmowa == rozmowa))


def usun_wszystkie(s: Session) -> None:
    s.execute(delete(SlowaRozmowy))


def po_skasowaniu(rozmowa: str, numery: set[int]) -> None:
    """„Usuń” przy wiadomości: znika każda kopia jej treści. Sam odcisk zostaje, żeby „Cofnij” oddało też znak."""
    z = SlowaRozmowy
    _po_cichu(delete(z).where(z.rozmowa == rozmowa, z.rodzaj == CZESC, z.wiadomosc.in_(numery)))


def _po_cichu(polecenie: Any) -> None:
    try:
        with sesja() as s:
            s.execute(polecenie.execution_options(synchronize_session=False))
    except SQLAlchemyError:
        log.warning("znaki skasowanych wiadomości zostały", exc_info=True)


def po_rozgalezieniu(nowa: str, stara: str, nowe: list[dict[str, Any]], stare: list[dict[str, Any]]) -> None:
    """„Rozgałęź stąd”: te same wiadomości mają w nowej rozmowie nowe numery. Znak idzie za wiadomością, a podpowiedzi
    za rozmową. `stare` przychodzi z bazy, więc okno nie przypisze znaku do innej treści."""
    numery = {
        a["id"]: b["id"]
        for a, b in zip(_osoby(stare), _osoby(nowe), strict=False)
        if a.get("tekst") == b.get("tekst") and type(a.get("id")) is int and type(b.get("id")) is int
    }
    try:
        znaki, podpowiedzi = _znaki(stara), _podpowiedzi(stara)
        with sesja() as s:
            s.add_all(
                SlowaRozmowy(
                    rozmowa=nowa, rodzaj=w.rodzaj, wiadomosc=numery[w.wiadomosc], odcisk=w.odcisk, tekst=w.tekst
                )
                for w in znaki
                if w.wiadomosc in numery
            )
    except SQLAlchemyError:
        log.warning("znaki nie przeszły do nowej rozmowy", exc_info=True)
        return
    zapisz_podpowiedzi(nowa, podpowiedzi)


def _osoby(msgs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [m for m in msgs if m.get("kto") == "ty"]
