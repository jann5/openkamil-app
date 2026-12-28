"""Dalszy ciąg zadania po zgodzie na karcie.

Szkic (szkice.py) wykonuje się po kliknięciu „Zatwierdź”, już po końcu zlecenia. Gdy to działanie było tylko krokiem
do wyniku (zgoda na adres w sieci, polecenie na Macu, zmiana, po której jest coś jeszcze do zrobienia), Kamil dostaje
zadanie z powrotem w tym samym wątku: z oryginalną wiadomością człowieka i z tym, co dało działanie. Człowiek nie musi
pisać „dokończ”.

- Czy karta jest krokiem, mówi narzędzie, nie model: Kamil wraca po każdej, żeby sprawdzić wynik i dokończyć. Wyjątek
  to narzędzia z `wraca=False` (wysłana wiadomość jest już wynikiem); po nich wraca, gdy podał plan w `po_zgodzie` albo
  gdy wykonanie nie udało się w całości.
- Kilka kart z jednego zlecenia: po ostatniej Kamil wraca od razu. Gdy człowiek kliknął część, a reszta czeka, wraca po
  chwili (CZEKAJ_NA_RESZTE_S) z tym, co już wiadomo, żeby jedna pominięta karta nie zatrzymała całego zadania. Po
  pozostałych dostaje zadanie jeszcze raz.
- Powrót jest wpisem w trwałej kolejce (`zrodlo` „karta”): przetrwa restart, a karta kliknięta w aplikacji przy
  odłączonym Slacku ruszy, gdy tylko Slack wróci. W jednym wątku nie idą dwie prace naraz.
- Wszystko odrzucone: nie ma do czego wracać. „Popraw” ma własną drogę (nowe zadanie z uwagą).
- Wynik działania i plan Kamila idą jako informacja od programu (`Zlecenie.nota`), nie jako słowa człowieka: nie da się
  z nich zrobić zgody na kolejne działanie.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.rozmowa.model import Miejsce

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.szkice import WidokSzkicu

log = logging.getLogger(__name__)

POLE = "po_zgodzie"  # argument narzędzi zapisujących
OPIS = (
    "Gdy po tym działaniu zostaje coś do zrobienia w zadaniu: co, jednym zdaniem (np. „odczytam wynik i odpowiem”). Po "
    "„Zatwierdź” dostaniesz zadanie z powrotem z wynikiem działania. Puste, gdy to ostatni krok."
)
KLUCZ = "_po_zgodzie"  # w argumentach szkicu: czego trzeba, żeby wrócić (nie trafia do narzędzia)
MAX_WYNIK_W_NOCIE = 1500
CZEKAJ_NA_RESZTE_S = 120  # po kliknięciu jednej z kilku kart: tyle czekamy na następne kliknięcie
KOMUNIKATORY = ("slack", "teams", "telegram", "discord", "email")  # ich praca czeka w kolejce na połączenie
_blokada = threading.Lock()
INNA_OSOBA = "inna osoba"  # praca bez własnych słów właściciela, a nie wiemy czyja


def zapis(
    zlecenie: str,
    zadanie: str,
    prywatna: bool,
    plan: str,
    od_innej: bool = False,
    slowa: str = "",
    krok: bool = True,
    od: str | None = None,
) -> dict:
    """Pole szkicu z drogą powrotu. `zlecenie` łączy karty z jednego zlecenia; `krok`: po karcie jest coś jeszcze.
    `od_innej`: zlecenie zgłosiła inna osoba (`Zlecenie.od_innej`), więc w pracy nie ma własnych słów właściciela.
    `slowa`: co z zadania napisał sam człowiek; po powrocie tylko to może być zgodą. `od`: identyfikator tej innej
    osoby, gdy go znamy."""
    return {
        KLUCZ: {
            "zlecenie": zlecenie,
            "zadanie": zadanie[:6000],
            "prywatna": prywatna,
            "plan": " ".join(plan.split())[:500],
            "od_innej": od_innej,
            "krok": krok,
            "od": od,
            "slowa": slowa[:6000],
        }
    }


def czyta_inna(p: Praca) -> str | None:
    """Kto poza osobą, która zleca, czyta odpowiedź w tej rozmowie prywatnej: prośbę innej osoby wykonuje właściciel
    konta, ale rozmowa jest jej. None: rozmowa jest zlecającego. Na kanale liczą się wszyscy, którzy na nim są."""
    return None if p.gdzie.prywatna else p.od_innej or INNA_OSOBA


def do_poprawki(sz: WidokSzkicu, prywatna: bool) -> dict:
    """Czyja jest rozmowa, do której wraca „Popraw”. `prywatna`: czy to rozmowa z Kamilem jednej osoby; karta z prośby
    innej osoby leży wtedy w jej rozmowie, choć klika właściciel konta."""
    d = sz.argumenty.get(KLUCZ) or {}
    if not prywatna:
        return {"prywatna": False}
    return {"prywatna": bool(d.get("prywatna", True)), "od_innej": d.get("od") or None}


def ma_wrocic(sz: WidokSzkicu) -> bool:
    """Czy po „Zatwierdź” na tej karcie Kamil dostanie zadanie z powrotem."""
    droga = sz.argumenty.get(KLUCZ) or {}
    return bool(droga and (droga.get("krok", True) or droga.get("plan")))


def polacz(stary: dict, nowy: dict) -> dict:
    """Droga powrotu karty złożonej z dwóch: plany obu, reszta z nowszej."""
    a, b = stary.get(KLUCZ) or {}, nowy.get(KLUCZ) or {}
    if not a and not b:
        return {}
    plany = list(dict.fromkeys(x for x in (a.get("plan"), b.get("plan")) if x))
    return {KLUCZ: {**a, **b, "plan": " ".join(plany)[:500], "krok": bool(a.get("krok") or b.get("krok"))}}


def _karty(s, m: Miejsce, kto: str, zlecenie: str | None) -> list[tuple[Szkic, dict, dict]]:
    """Karty z tego samego zlecenia, od najstarszej: wiersz, jego argumenty i droga powrotu."""
    wiersze = s.scalars(
        select(Szkic)
        .where(Szkic.kanal == m.kanal, Szkic.rozmowa == m.rozmowa, Szkic.watek == m.watek, Szkic.kto == kto)
        .order_by(Szkic.id.desc())
        .limit(100)
    ).all()
    razem = []
    for w in reversed(wiersze):
        a = json.loads(w.argumenty)
        d = a.get(KLUCZ) or {}
        if d and d.get("zlecenie") == zlecenie:
            razem.append((w, a, d))
    return razem


def _czekaja(razem: list[tuple[Szkic, dict, dict]]) -> list[str]:
    """Tytuły kart, na które człowiek może jeszcze kliknąć (wygasłej już nie) albo które właśnie się wykonują."""
    from openkamil.kolejka import _naiwna_utc
    from openkamil.szkice import CZEKA, WAZNOSC, ZATWIERDZONY

    od = datetime.now(UTC) - WAZNOSC
    return [
        w.tytul
        for w, _, _ in razem
        if w.stan == ZATWIERDZONY
        or (w.stan == CZEKA and (kiedy := _naiwna_utc(w.utworzono)) is not None and kiedy > od)
    ]


def _grupa(karty: list[tuple[Szkic, dict, dict]]) -> list[tuple[WidokSzkicu, dict]]:
    from openkamil.szkice import _widok

    return [(_widok(w), {**d, "uwaga": sz.uwaga}) for w, _, d in karty for sz in (_widok(w),)]


def informacja(grupa: list[tuple[WidokSzkicu, dict]], czekaja: list[str] | tuple[str, ...] = ()) -> str:
    """Co Kamil dostaje razem z zadaniem: decyzje człowieka na kartach, wyniki działań i karty, które jeszcze czekają."""
    from openkamil.dwa_teksty import wynik_dla_modelu
    from openkamil.karta_zbiorcza import CZESC
    from openkamil.szkice import NA_SLOWA, ODRZUCONY, WYGASL, WYKONANY, ZASTAPIONY, klikniety

    linie = []
    for sz, d in grupa:
        wynik = wynik_dla_modelu(sz).strip()[:MAX_WYNIK_W_NOCIE]
        if sz.stan == ODRZUCONY and d.get("uwaga"):
            linie.append(f"- „{sz.tytul}”: człowiek kliknął „Popraw” z uwagą „{d['uwaga'][:300]}”; to osobne zadanie")
        elif sz.wycofana == NA_SLOWA:
            linie.append(f"- „{sz.tytul}”: człowiek wycofał to w wiadomości; nie zrobione, nie proś o to drugi raz")
        elif sz.wycofana:
            linie.append(f"- „{sz.tytul}”: karta wycofana bez kliknięcia ({sz.wycofana}); z niej nic nie zrobione")
        elif sz.stan == ODRZUCONY:
            linie.append(f"- „{sz.tytul}”: człowiek kliknął „{klikniety(sz)}”; nie zrobione, nie proś o to drugi raz")
        elif sz.stan == ZASTAPIONY:
            linie.append(
                f"- „{sz.tytul}”: człowiek poprawił to później i zastąpiła to nowsza karta; nie rób tej wersji"
            )
        elif sz.stan == WYGASL:
            linie.append(f"- „{sz.tytul}”: zgoda wygasła bez kliknięcia; nie zrobione")
        elif sz.stan == WYKONANY:
            jak = "wykonane częściowo" if sz.argumenty.get(CZESC) else "wykonane"
            linie.append(f"- „{sz.tytul}”: człowiek kliknął „{klikniety(sz)}”; {jak}. Wynik: {wynik or 'bez treści'}")
        else:
            linie.append(f"- „{sz.tytul}”: człowiek kliknął „{klikniety(sz)}”, ale wykonanie się nie udało: {wynik}")
        if d.get("plan") and sz.stan not in (ODRZUCONY, WYGASL, ZASTAPIONY):
            linie.append(f"  Twój plan po zgodzie: {d['plan']}")
    poczatek = "To dalszy ciąg tego zadania: człowiek rozstrzygnął karty z poprzedniej odpowiedzi.\n" + "\n".join(linie)
    if czekaja:
        return (
            f"{poczatek}\nNa kliknięcie człowieka nadal czekają: {', '.join(f'„{t}”' for t in czekaja)}. Te karty są w "
            "wątku, więc nie przygotowuj ich drugi raz. Zrób teraz wszystko, co od nich nie zależy, i oddaj to, co już "
            "masz. Gdy człowiek je rozstrzygnie, dostaniesz to zadanie jeszcze raz. Zatwierdzonych działań nie "
            "powtarzaj; to, co się nie udało, sprawdź i popraw."
        )
    return (
        f"{poczatek}\nZrób teraz to, co zostało, i odpowiedz na zadanie. Zatwierdzonych działań nie powtarzaj; to, co się "
        "nie udało, sprawdź i popraw. Gdy zostało tylko potwierdzenie, zajrzyj, czy wynik jest taki, jak trzeba, i "
        "napisz krótko, co jest gotowe. Karty z wynikami człowiek widzi w wątku."
    )


def _jest_po_co(w: Szkic | WidokSzkicu, a: dict, d: dict) -> bool:
    """Czy po tej rozstrzygniętej karcie Kamil ma jeszcze coś do zrobienia: krok zadania, plan albo naprawa."""
    from openkamil.karta_zbiorcza import CZESC
    from openkamil.szkice import BLAD, WYKONANY

    # Pole „krok” mają karty od tej wersji; starsze zapisywały drogę tylko wtedy, gdy trzeba było wrócić.
    return w.stan == BLAD or (w.stan == WYKONANY and bool(d.get("krok", True) or d.get("plan") or a.get(CZESC)))


def jest_ciag(sz: WidokSzkicu) -> bool:
    """Czy po tej rozstrzygniętej karcie Kamil wraca do zadania. Drogę powrotu ma każda karta z wątku, więc sama jej
    obecność tego nie mówi: wysłany mail bez dalszego planu jest już wynikiem."""
    droga = sz.argumenty.get(KLUCZ)
    return isinstance(droga, dict) and _jest_po_co(sz, sz.argumenty, droga)


def _ma_dokad(sz: WidokSzkicu) -> bool:
    """Czy zadanie może wrócić po karcie: jest wątek i kolejka, która dowiezie je także po połączeniu komunikatora."""
    if not isinstance(sz.argumenty.get(KLUCZ), dict) or not (sz.kanal and sz.rozmowa and sz.watek):
        return False
    from openkamil import kolejka

    k = kolejka.aktywna()
    return k is not None and (sz.kanal in KOMUNIKATORY or k.rozmowa_kanalu(sz.kanal) is not None)


def wroci(sz: WidokSzkicu) -> bool:
    """Czy po nieudanej karcie `sz` zadanie samo wróci do Kamila zaraz, bez czekania na inne karty tego zlecenia."""
    from openkamil.szkice import czekajace

    if not _ma_dokad(sz):
        return False
    zlecenie = sz.argumenty[KLUCZ].get("zlecenie")
    return not any((x.argumenty.get(KLUCZ) or {}).get("zlecenie") == zlecenie for x in czekajace(sz.kto))


def wroc(sz: WidokSzkicu) -> bool:
    """Po rozstrzygnięciu karty: gdy trzeba, zadanie wraca do Kamila w tym samym wątku. True: czeka już w kolejce.

    Zapis w trwałej kolejce, więc powrót przetrwa restart i komunikator, który akurat nie jest połączony."""
    if not _ma_dokad(sz):
        return False
    from openkamil import kolejka, powtorki
    from openkamil.rozmowa.obsluga import zlecenie_w_watku
    from openkamil.szkice import CZEKA, ZATWIERDZONY

    k = kolejka.aktywna()
    droga = sz.argumenty[KLUCZ]
    miejsce = Miejsce(sz.kanal, (sz.zespol or "").removeprefix(f"{sz.kanal}:"), sz.rozmowa, sz.watek)
    zlecajacy = sz.kto.split(":", 2)[-1]
    with _blokada, sesja() as s:
        razem = _karty(s, miejsce, sz.kto, droga.get("zlecenie"))
        czekaja = _czekaja(razem)
        stary = kolejka.powrot_w_kolejce(s, miejsce, zlecajacy, droga.get("zlecenie"))
        nowe = [
            (w, a, d)
            for w, a, d in razem
            if w.stan not in (CZEKA, ZATWIERDZONY)
            and (not d.get("wrocono") or (stary is not None and d["wrocono"] == f"z{stary.id}"))
        ]
        if not any(_jest_po_co(w, a, d) for w, a, d in nowe):
            return False
        grupa = _grupa(nowe)
        d0 = grupa[-1][1]
        zl = zlecenie_w_watku(
            s,
            miejsce,
            zlecajacy,
            None,
            d0.get("zadanie") or "Dokończ zadanie z tego wątku.",
            bool(d0.get("prywatna")),
            # Zlecenie innej osoby zostaje nim po powrocie: ani jej słowa, ani nasze „Dokończ…” nie są zgodą właściciela.
            od_innej=(d0.get("od") or INNA_OSOBA) if d0.get("od_innej") else None,
            tekst_programu=not d0.get("zadanie"),
            slowa=str(d0.get("slowa") or ""),
            nota=informacja(grupa, czekaja),
            ciag=powtorki.numer(sz),
        )
        # Człowiek zwykle klika karty po kolei: chwila przerwy i Kamil wraca raz, a nie po każdym kliknięciu.
        nie_przed = datetime.now(UTC) + timedelta(seconds=CZEKAJ_NA_RESZTE_S) if czekaja else None
        id_ = kolejka.zapisz_powrot(s, stary, zl, droga.get("zlecenie"), nie_przed)
        for w, a, d in nowe:
            d["wrocono"] = f"z{id_}"
            w.argumenty = json.dumps(a, ensure_ascii=False)
    k.obudz()
    return True


def przejmij(miejsce: Miejsce, zlecajacy: str) -> str | None:
    """„Popraw” na jednej z kart, gdy powrót po innych jeszcze czeka: poprawka bierze ich wyniki ze sobą i robi resztę,
    zamiast dwóch prac naraz w jednym wątku."""
    from openkamil import kolejka

    with _blokada, sesja() as s:
        w = kolejka.powrot_w_kolejce(s, miejsce, zlecajacy)
        if w is None or not kolejka.odwolaj_powrot(s, w):
            return None
        razem = _karty(
            s, miejsce, f"{miejsce.kanal}:{miejsce.zespol}:{zlecajacy}", json.loads(w.dane).get("grupa_kart")
        )
        nowe = [x for x in razem if x[2].get("wrocono") == f"z{w.id}"]
        return informacja(_grupa(nowe), _czekaja(razem)) if nowe else None
