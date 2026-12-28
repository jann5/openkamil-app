"""Dziennik wątku i składanie historii dla modelu.

Dziennik tylko dopisuje. Obecny stan wątku (po edycjach, usunięciach, reakcjach) powstaje przy odczycie.
"""

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from openkamil.db.modele import ProwadzonyWatek, ZdarzenieRozmowy
from openkamil.rozmowa.model import Miejsce, Rodzaj, Wpis, Zdarzenie

MAX_LINKOW = 60  # przy tylu ostatnich wiadomościach stoi adres; w dłuższym wątku adresy zajęłyby więcej niż treść


def dopisz(s: Session, z: Zdarzenie, watek: str) -> bool:
    """Dopisuje zdarzenie. Zwraca False, gdy ta sama nowa wiadomość już jest (ponowione zdarzenie)."""
    wiersz = ZdarzenieRozmowy(
        kanal=z.kanal,
        zespol=z.zespol,
        rozmowa=z.rozmowa,
        watek=watek,
        wiadomosc=z.wiadomosc,
        rodzaj=z.rodzaj.value,
        autor=z.autor,
        tekst=z.tekst,
        reakcja=z.reakcja,
        od_kamila=z.od_kamila,
    )
    try:
        with s.begin_nested():
            s.add(wiersz)
            s.flush()
    except IntegrityError:
        return False
    return True


def watek_wiadomosci(s: Session, kanal: str, zespol: str, rozmowa: str, wiadomosc: str) -> str | None:
    """Wątek znanej wiadomości (dla reakcji i usunięć, które go nie podają)."""
    return s.scalar(
        select(ZdarzenieRozmowy.watek)
        .where(
            ZdarzenieRozmowy.kanal == kanal,
            ZdarzenieRozmowy.zespol == zespol,
            ZdarzenieRozmowy.rozmowa == rozmowa,
            ZdarzenieRozmowy.wiadomosc == wiadomosc,
        )
        .limit(1)
    )


def autor_wiadomosci(s: Session, kanal: str, zespol: str, rozmowa: str, wiadomosc: str) -> str | None:
    """Kto napisał znaną wiadomość (dla usunięć, które podają tylko jej numer)."""
    return s.scalar(
        select(ZdarzenieRozmowy.autor)
        .where(
            ZdarzenieRozmowy.kanal == kanal,
            ZdarzenieRozmowy.zespol == zespol,
            ZdarzenieRozmowy.rozmowa == rozmowa,
            ZdarzenieRozmowy.wiadomosc == wiadomosc,
            ZdarzenieRozmowy.rodzaj == Rodzaj.WIADOMOSC.value,
        )
        .limit(1)
    )


def zlecajacy(s: Session, m: Miejsce) -> str | None:
    w = s.get(ProwadzonyWatek, (m.kanal, m.zespol, m.rozmowa, m.watek))
    return w.zlecajacy if w else None


def prowadz(s: Session, m: Miejsce, osoba: str, *, zamkniety: bool = False) -> None:
    """Kamil prowadzi wątek dla tej osoby. Pierwsza osoba zostaje zlecającą. `zamkniety`: kanał prywatny albo
    rozmowa kilku osób (zostaje zapamiętane także dla późniejszych zadań w tym wątku)."""
    w = s.get(ProwadzonyWatek, (m.kanal, m.zespol, m.rozmowa, m.watek))
    if w is None:
        s.add(
            ProwadzonyWatek(
                kanal=m.kanal, zespol=m.zespol, rozmowa=m.rozmowa, watek=m.watek, zlecajacy=osoba, zamkniety=zamkniety
            )
        )
        s.flush()
    elif zamkniety and not w.zamkniety:
        w.zamkniety = True


def zamkniety(s: Session, m: Miejsce) -> bool:
    w = s.get(ProwadzonyWatek, (m.kanal, m.zespol, m.rozmowa, m.watek))
    return bool(w and w.zamkniety)


def zamknieta_rozmowa(s: Session, m: Miejsce) -> bool | None:
    """Czy cała rozmowa (nie jeden wątek) jest zamknięta, według najnowszego wątku. None: Kamil jej nie zna."""
    return s.scalar(
        select(ProwadzonyWatek.zamkniety)
        .where(
            ProwadzonyWatek.kanal == m.kanal, ProwadzonyWatek.zespol == m.zespol, ProwadzonyWatek.rozmowa == m.rozmowa
        )
        .order_by(ProwadzonyWatek.utworzono.desc())
        .limit(1)
    )


def autorzy(s: Session, m: Miejsce) -> set[str]:
    """Kto pisał w tej rozmowie (w dowolnym wątku), bez Kamila."""
    return set(
        s.scalars(
            select(ZdarzenieRozmowy.autor)
            .where(
                ZdarzenieRozmowy.kanal == m.kanal,
                ZdarzenieRozmowy.zespol == m.zespol,
                ZdarzenieRozmowy.rozmowa == m.rozmowa,
                ZdarzenieRozmowy.od_kamila.is_(False),
                ZdarzenieRozmowy.autor.is_not(None),
            )
            .distinct()
        )
    )


def historia(s: Session, m: Miejsce) -> list[Wpis]:
    """Obecny stan wątku w kolejności wiadomości."""
    wiersze = s.scalars(
        select(ZdarzenieRozmowy)
        .where(
            ZdarzenieRozmowy.kanal == m.kanal,
            ZdarzenieRozmowy.zespol == m.zespol,
            ZdarzenieRozmowy.rozmowa == m.rozmowa,
            ZdarzenieRozmowy.watek == m.watek,
        )
        .order_by(ZdarzenieRozmowy.id)
    )
    return _zloz(wiersze)


def kiedy_pisali(s: Session, m: Miejsce) -> tuple[datetime | None, datetime | None]:
    """Pierwsza i ostatnia wiadomość albo poprawka od ludzi w tym wątku."""
    pierwsza, ostatnia = s.execute(
        select(func.min(ZdarzenieRozmowy.zapisano), func.max(ZdarzenieRozmowy.zapisano)).where(
            ZdarzenieRozmowy.kanal == m.kanal,
            ZdarzenieRozmowy.zespol == m.zespol,
            ZdarzenieRozmowy.rozmowa == m.rozmowa,
            ZdarzenieRozmowy.watek == m.watek,
            ZdarzenieRozmowy.od_kamila.is_(False),
            ZdarzenieRozmowy.rodzaj.in_((Rodzaj.WIADOMOSC.value, Rodzaj.EDYCJA.value)),
        )
    ).one()
    return pierwsza, ostatnia


def wczesniej(s: Session, m: Miejsce, *, ile: int = 30, okno: timedelta = timedelta(hours=24)) -> list[Wpis]:
    """Wiadomości z innych wątków tej samej rozmowy z ostatnich `okno` godzin, najwyżej `ile` najnowszych, od
    najstarszej. W rozmowie prywatnej każda wiadomość do Kamila zaczyna osobny wątek, więc bez tego Kamil nie widzi,
    o czym rozmawialiście chwilę wcześniej."""
    od = datetime.now(UTC) - okno
    wiersze = s.scalars(
        select(ZdarzenieRozmowy)
        .where(
            ZdarzenieRozmowy.kanal == m.kanal,
            ZdarzenieRozmowy.zespol == m.zespol,
            ZdarzenieRozmowy.rozmowa == m.rozmowa,
            ZdarzenieRozmowy.watek != m.watek,
            ZdarzenieRozmowy.zapisano >= od,
        )
        .order_by(ZdarzenieRozmowy.id)
    )
    return [w for w in _zloz(wiersze) if not w.usunieta][-ile:]


def slowa_osoby(
    s: Session, m: Miejsce, osoba: str, ile: int = 10, *, prywatna: bool = False, wszedzie: bool = False
) -> list[str]:
    """Ostatnie wiadomości tej osoby w tym wątku, od najnowszej: po nich poznajemy jej język (jezyk.py). Na kanale inne
    wątki to inne rozmowy, często w innym języku. W prywatnej każda wiadomość zaczyna wątek, więc liczy się cała. `wszedzie`:
    we wszystkich rozmowach tego komunikatora, gdy Kamil pisze do niej tam, gdzie ona jeszcze nic nie napisała."""
    watek = () if prywatna or wszedzie or not m.watek else (ZdarzenieRozmowy.watek == m.watek,)
    wiersze = s.scalars(
        select(ZdarzenieRozmowy.tekst)
        .where(
            ZdarzenieRozmowy.kanal == m.kanal,
            ZdarzenieRozmowy.zespol == m.zespol,
            *(() if wszedzie else (ZdarzenieRozmowy.rozmowa == m.rozmowa,)),
            ZdarzenieRozmowy.autor == osoba,
            ZdarzenieRozmowy.od_kamila.is_(False),
            ZdarzenieRozmowy.tekst.is_not(None),
            *watek,
        )
        .order_by(ZdarzenieRozmowy.id.desc())
        .limit(ile)
    )
    return [t for t in wiersze if t]


def _ts(wiadomosc: str) -> float | None:
    try:
        return float(wiadomosc)
    except ValueError:
        return None


def polacz(historia: list[Wpis], z_komunikatora: Iterable[Wpis]) -> list[Wpis]:
    """Historia z dziennika uzupełniona o wiadomości wątku, których Kamil nie zapisał (pisane, zanim go oznaczono).

    Ostatni wpis historii to bieżące zlecenie i zostaje ostatni. Wiadomości nowsze od niego pomijamy. Kolejność
    według czasu wiadomości (identyfikatory Slacka to czas); wpisy bez czasu zostają za poprzednikiem. Dziennik nie zna
    linków do wiadomości, więc zapisane wpisy biorą je z komunikatora."""
    if not historia:
        return list(historia)
    z_komunikatora = list(z_komunikatora)
    linki = {w.wiadomosc: w.link for w in z_komunikatora if w.link}
    historia = [replace(w, link=linki[w.wiadomosc]) if w.wiadomosc in linki else w for w in historia]
    *reszta, ostatni = historia
    znane = {w.wiadomosc for w in historia}
    granica = _ts(ostatni.wiadomosc)
    nowe = []
    for w in z_komunikatora:
        t = _ts(w.wiadomosc)
        if w.wiadomosc in znane or t is None or (granica is not None and t >= granica):
            continue
        znane.add(w.wiadomosc)
        nowe.append((t, w))
    if not nowe:
        return historia
    klucze, poprzedni = [], float("-inf")
    for w in reszta:
        t = _ts(w.wiadomosc)
        poprzedni = t if t is not None else poprzedni
        klucze.append((poprzedni, w))
    razem = sorted(klucze + nowe, key=lambda kw: kw[0])  # sort stabilny: przy równym czasie zapisane pierwsze
    return [w for _, w in razem] + [ostatni]


def _zloz(wiersze: Iterable[ZdarzenieRozmowy]) -> list[Wpis]:
    """Obecny stan wiadomości z wierszy dziennika (po edycjach, usunięciach i reakcjach)."""
    wpisy: dict[str, Wpis] = {}
    odpowiedzi, przy = 0, {}  # ile razy Kamil już odpisał, teraz i gdy przyszła dana wiadomość
    for w in wiersze:
        rodzaj = Rodzaj(w.rodzaj)
        if rodzaj is Rodzaj.WIADOMOSC:
            odpowiedzi += bool(w.od_kamila)
            przy.setdefault(w.wiadomosc, odpowiedzi)
            wpisy.setdefault(w.wiadomosc, Wpis(w.wiadomosc, w.autor, w.tekst or "", od_kamila=w.od_kamila))
            continue
        wpis = wpisy.get(w.wiadomosc)
        if wpis is None:
            continue  # zdarzenie do wiadomości sprzed dołączenia Kamila
        if rodzaj in (Rodzaj.EDYCJA, Rodzaj.USUNIECIE) and odpowiedzi > przy[w.wiadomosc]:
            wpis.po_odpowiedzi = True
        if rodzaj is Rodzaj.EDYCJA and not wpis.usunieta:
            wpis.tekst, wpis.edytowana = w.tekst or "", True
        elif rodzaj is Rodzaj.USUNIECIE:
            wpis.tekst, wpis.usunieta = "", True
            wpis.reakcje.clear()
        elif rodzaj is Rodzaj.REAKCJA_DODANA and w.reakcja and not wpis.usunieta:
            wpis.reakcje.setdefault(w.reakcja, set()).add(w.autor or "?")
        elif rodzaj is Rodzaj.REAKCJA_USUNIETA and w.reakcja:
            kto = wpis.reakcje.get(w.reakcja, set())
            kto.discard(w.autor or "?")
            if not kto:
                wpis.reakcje.pop(w.reakcja, None)
    return list(wpisy.values())


def dla_modelu(wpisy: list[Wpis], *, linki: bool = False) -> str:
    """Wątek jako tekst dla modelu. Treść usuniętej wiadomości nie trafia do modelu. `linki`: przy ostatnich
    wiadomościach od ludzi także ich adres, żeby podsumowanie mogło wskazać, skąd jest każdy punkt."""
    linie = []
    z_linkiem = {id(w) for w in [w for w in wpisy if w.link and not w.od_kamila][-MAX_LINKOW:]} if linki else set()
    for w in wpisy:
        kto = "Kamil" if w.od_kamila else (w.autor or "?")
        if w.usunieta:
            linie.append(f"[{kto}] (wiadomość usunięta)")
            continue
        dopiski = []
        if w.edytowana:
            dopiski.append("edytowana")
        if w.reakcje:
            dopiski.append("reakcje: " + ", ".join(f":{r}: ×{len(k)}" for r, k in sorted(w.reakcje.items())))
        if id(w) in z_linkiem:
            dopiski.append(f"link: {w.link}")
        linie.append(f"[{kto}] {w.tekst}" + (f" ({'; '.join(dopiski)})" if dopiski else ""))
    return "\n".join(linie)
