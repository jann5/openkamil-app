"""To samo działanie drugi raz w jednym zleceniu.

Zlecenie może stanąć w połowie (limit planu, restart, pad programu) i ruszyć od nowa, także na innym koncie AI. Model
może wtedy nie pamiętać, że coś już wysłał. Rozstrzyga zapis, nie pamięć modelu: każde działanie narzędzia zapisującego
ma wiersz w `szkice` ze stanem, czasem i wynikiem, a w argumentach numer zlecenia i odcisk tego, co podał model.

- Już wykonane: narzędzie nic nie robi, oddaje godzinę i wynik. Gdy osoba naprawdę chce drugi raz, `najpierw_pokaz`
  daje kartę, którą sama kliknie.
- Zaczęte, ale bez wyniku (program zniknął w trakcie): najpierw sprawdzenie odczytem.
- Dalej czeka na kliknięcie: ta sama karta, bez drugiej.
- Po powrocie do przerwanej pracy model zwykle pisze treść od nowa, więc wiadomość do tych samych odbiorców porównujemy
  też z tym, co już poszło, po podobieństwie, a nie tylko słowo w słowo."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher

from sqlalchemy import and_, or_, select

from openkamil import karta_zbiorcza, szkice, zgody
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.jezyk_okna import przyciski

KLUCZ = "_zlecenie"  # w argumentach szkicu; nie trafia do narzędzia
PODOBNE = 0.75
PROBKA = 1500  # tyle znaków porównujemy, żeby długi mail nie zajmował procesora
MAX_OPIS = 140
WSTECZ = timedelta(days=14)  # zlecenie czeka na konto AI najwyżej kilka dni
WIADOMOSCI = frozenset({zgody.MAIL}) | zgody.DM | zgody.WPISY

PO_KOPII = "kopia:"  # przed numerem zlecenia zamkniętego po powrocie do kopii danych (kopia_danych.py)
MOGLO_WYJSC = "Uwaga: wróciłem do kopii danych i nie wiem, czy to już nie wyszło. Sprawdź, zanim zatwierdzisz."

JESZCZE_RAZ = (
    "Jeśli osoba wyraźnie chce {co}, wywołaj to narzędzie jeszcze raz z najpierw_pokaz=true: dostanie kartę i sama "
    "kliknie „Zatwierdź”."
)


def odcisk(argumenty: dict) -> str:
    """Co model podał, bez różnic w odstępach i pustych pól."""
    dane = {
        k: " ".join(v.split()) if isinstance(v, str) else v
        for k, v in argumenty.items()
        if not k.startswith("_") and v not in (None, "", [], {}, False)
    }
    tekst = json.dumps(dane, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(tekst.encode()).hexdigest()[:16]


def po_kopii(zlecenie: str | None) -> bool:
    """Kamil mógł w tym zleceniu coś wysłać, a kopia danych o tym nie wie: każdą wysyłkę zatwierdza człowiek."""
    return (zlecenie or "").startswith(PO_KOPII)


def _ten_sam(a: str | None, b: str | None) -> bool:
    return (a or "").removeprefix(PO_KOPII) == (b or "").removeprefix(PO_KOPII)


def znacznik(zlecenie: str | None, slad: str, rozmowa: str | None = None, rutyna: int | None = None) -> dict:
    """`rozmowa`: numer rozmowy w aplikacji; w komunikatorze rozmowę zna sam szkic. `rutyna`: stałe zadanie, z którego
    jest karta (czekajace_karty.py)."""
    if not zlecenie:
        return {}
    reszta = {k: v for k, v in (("rozmowa", rozmowa), ("rutyna", rutyna)) if v}
    return {KLUCZ: {"id": zlecenie, "odcisk": slad, **reszta}}


def to_zlecenie(sz: szkice.WidokSzkicu, zlecenie: str | None) -> bool:
    nr = numer(sz)
    return nr is not None and _ten_sam(nr, zlecenie)


def numer(sz: szkice.WidokSzkicu) -> str | None:
    """Zlecenie, w którym powstał szkic (dalszy ciąg pracy po karcie należy do tego samego)."""
    znaki = (x["argumenty"].get(KLUCZ) for x in karta_zbiorcza.pozycje(sz))  # wspólna karta ma je przy pozycjach
    return next((z["id"] for z in znaki if isinstance(z, dict) and z.get("id")), None)


def rozmowa(sz: szkice.WidokSzkicu) -> str | None:
    """Rozmowa w aplikacji, w której powstała karta; None: karta z komunikatora albo sprzed tego zapisu."""
    znaki = (x["argumenty"].get(KLUCZ) for x in karta_zbiorcza.pozycje(sz))
    return next((z["rozmowa"] for z in znaki if isinstance(z, dict) and z.get("rozmowa")), None)


def zrobione(kto: str, zlecenie: str | None) -> tuple[str, ...]:
    """Co to zlecenie już wysłało, zapisało albo zmieniło, od najstarszego: pierwsze zdanie wyniku każdego działania."""
    if not zlecenie:
        return ()
    with sesja() as s:
        wiersze = s.scalars(
            select(Szkic)
            .where(Szkic.kto == kto, Szkic.stan == szkice.WYKONANY, Szkic.utworzono > datetime.now(UTC) - WSTECZ)
            .order_by(Szkic.id.desc())
            .limit(500)
        ).all()
        widoki = [szkice._widok(w) for w in wiersze]
    opisy = [krotko(w.wynik or w.tytul) for w in reversed(widoki) if _ten_sam(numer(w), zlecenie)]
    return tuple(dict.fromkeys(o for o in opisy if o))


def krotko(wynik: str) -> str:
    """Pierwsze zdanie wyniku, bez katalogów w ścieżkach plików."""
    linia = next((x.strip() for x in wynik.splitlines() if x.strip()), "")
    zdanie = re.split(r"(?<=[.!?])\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])", linia)[0]
    zdanie = re.sub(r"(?<![\w:/])(?:~|/)(?:[^/\n]*/)+", "", zdanie).rstrip(" .:;")
    return zdanie if len(zdanie) <= MAX_OPIS else zdanie[: MAX_OPIS - 1].rstrip() + "…"


def z_tego_zlecenia(kto: str, zlecenie: str | None, narzedzie: str) -> list[szkice.WidokSzkicu]:
    """Działania tego narzędzia w tym zleceniu, od najnowszego: zrobione, zaczęte i czekające na kliknięcie. Wspólna karta
    to tyle działań, ile ma pozycji, a karta przerwana zamknięciem aplikacji liczy się jako zaczęta."""
    if not zlecenie:
        return []
    teraz = datetime.now(UTC)
    with sesja() as s:
        wiersze = s.scalars(
            select(Szkic)
            .where(
                Szkic.kto == kto,
                Szkic.narzedzie == narzedzie,
                or_(
                    Szkic.stan.in_((szkice.CZEKA, szkice.ZATWIERDZONY, szkice.WYKONANY)),
                    and_(Szkic.stan == szkice.BLAD, Szkic.wynik.startswith(karta_zbiorcza.PRZERWANE)),
                ),
                Szkic.utworzono > teraz - WSTECZ,
            )
            .order_by(Szkic.id.desc())
            .limit(500)
        ).all()
        widoki = [x for w in wiersze for x in karta_zbiorcza.osobno(szkice._widok(w))]
    return [
        w
        for w in widoki
        if _ten_sam(numer(w), zlecenie)
        and w.stan != szkice.BLAD
        and (w.stan != szkice.CZEKA or w.utworzono > teraz - szkice.WAZNOSC)
    ]


def taki_sam(dawne: Iterable[szkice.WidokSzkicu], slad: str) -> szkice.WidokSzkicu | None:
    return next((w for w in dawne if w.argumenty[KLUCZ].get("odcisk") == slad), None)


def podobna_wiadomosc(d: zgody.Dzialanie | None, dawne: Iterable[tuple[szkice.WidokSzkicu, zgody.Dzialanie | None]]):
    """Wiadomość do tych samych odbiorców o prawie tej samej treści. `dawne`: tylko sprzed bieżącej próby, bo w jednym
    ciągu model wie, co już wysłał, a podobne wiadomości bywają potrzebne."""
    if d is None or d.rodzaj not in WIADOMOSCI:
        return None
    tresc = " ".join(d.tresc.split())
    for sz, x in dawne:
        if x is None or x.rodzaj != d.rodzaj or x.odbiorcy != d.odbiorcy:
            continue
        dawna = " ".join(x.tresc.split())
        a, b = set(re.findall(r"\d+", dawna)), set(re.findall(r"\d+", tresc))
        if not (a <= b or b <= a):
            continue  # ten sam wzór o innej sprawie, np. przypomnienia o fakturze 12 i 13
        if SequenceMatcher(None, dawna[:PROBKA], tresc[:PROBKA], autojunk=False).ratio() >= PODOBNE:
            return sz
    return None


def ta_sama_sprawa(stary: tuple, nowy: tuple) -> bool:
    """Dwie karty tego samego narzędzia, (działanie, argumenty): ci sami odbiorcy i prawie ta sama treść. Sam odbiorca
    nie wystarcza: wpis o sali i wpis o kinie na ten sam kanał to dwie sprawy."""
    (x, a), (y, b) = stary, nowy
    if (x is None) != (y is None) or (x is not None and (x.rodzaj, x.odbiorcy) != (y.rodzaj, y.odbiorcy)):
        return False
    if x is not None and x.tresc and y.tresc:
        a, b = " ".join(x.tresc.split()), " ".join(y.tresc.split())
    else:
        a, b = (
            json.dumps({k: v for k, v in d.items() if not k.startswith("_")}, ensure_ascii=False, sort_keys=True)
            for d in (a, b)
        )
    return SequenceMatcher(None, a[:PROBKA], b[:PROBKA], autojunk=False).ratio() >= PODOBNE


def _godzina(sz: szkice.WidokSzkicu) -> str:
    chwila = (sz.rozstrzygnieto or sz.utworzono).astimezone()
    dzien = "" if chwila.date() == datetime.now().astimezone().date() else f"{chwila.day}.{chwila.month:02d} "
    return f"{dzien}{chwila.hour}:{chwila.minute:02d}"


def ostrzezenie(sz: szkice.WidokSzkicu) -> str:
    """Pierwsze zdanie na karcie, gdy człowiek ma zdecydować o powtórce."""
    if sz.stan == szkice.WYKONANY:
        return f"Uwaga: to samo już zrobiłem w tym zleceniu o {_godzina(sz)}. „Zatwierdź” zrobi to drugi raz."
    return f"Uwaga: zacząłem to już w tym zleceniu o {_godzina(sz)} i nie wiem, czy się udało."


def _jeszcze_raz(sz: szkice.WidokSzkicu, co: str) -> str:
    return przyciski(JESZCZE_RAZ, sz.en).format(co=co)


def odpowiedz(sz: szkice.WidokSzkicu, *, podobna: bool = False) -> str:
    """Co dostaje model zamiast drugiego wykonania."""
    if sz.stan == szkice.CZEKA:
        return (
            f"W tym zleceniu już czeka na zgodę prawie taka sama wiadomość: szkic {sz.id}, „{sz.tytul}”. Drugiej nie "
            "robię. Człowiek zobaczy kartę pod Twoją odpowiedzią; napisz krótko, że czeka na zatwierdzenie. Gdy nowa treść "
            f"ma zastąpić tamtą, wywołaj to jeszcze raz z {karta_zbiorcza.ZAMIAST}={karta_zbiorcza.numer(sz)}."
        )
    if sz.stan == szkice.ZATWIERDZONY:
        return (
            f"To działanie zaczęło się w tym zleceniu o {_godzina(sz)} („{sz.tytul}”), ale nie znam wyniku: praca "
            "stanęła w trakcie. Nie zrobiłem go drugi raz. Najpierw sprawdź odczytem, czy się udało (np. wysłane, "
            "historia rozmowy, lista). " + _jeszcze_raz(sz, "je powtórzyć albo na pewno się nie udało")
        )
    if podobna:
        return (
            f"To już wysłane w tym zleceniu o {_godzina(sz)}: „{sz.tytul}”, do tych samych odbiorców i z prawie tą samą "
            f"treścią:\n{sz.podglad[:600]}\nDrugiej nie wysłałem. Pracuj dalej, jakby ten krok był gotowy. "
            + _jeszcze_raz(sz, "drugą wiadomość albo ta ma mówić coś innego")
        )
    return (
        f"To już zrobione w tym zleceniu o {_godzina(sz)}: „{sz.tytul}”. Wynik: {(sz.wynik or 'gotowe')[:600]}\n"
        "Drugi raz tego nie zrobiłem. Pracuj dalej, ten krok jest gotowy. " + _jeszcze_raz(sz, "to samo drugi raz")
    )
