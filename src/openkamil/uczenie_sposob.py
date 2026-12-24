"""Pytanie „czy zapisać ten sposób na następne razy?” przy pracy, o którą osoba prosi co najmniej trzeci raz.

Czy warto pytać i jakimi słowami, wie model: podaje pytanie narzędziem `procedura_zaproponuj`. Kiedy pytać, wie
program: gdy na osobę nic już nie czeka (karta, ankieta, prośba o pomoc, pytanie na końcu odpowiedzi). Do tego czasu
pytanie leży w bazie, więc nie ginie po restarcie. Pada pod odpowiedzią, a po karcie, która kończy pracę, osobno
w tym samym wątku. O jedną pracę pytamy raz.

Stan trzymamy przy wątku i osobie, jeden wiersz Meta na wątek, przez tyle dni, przez ile szukamy podobnych zleceń.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil.db import sesja
from openkamil.db.modele import Meta, ZlecenieWKolejce
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Miejsce

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.szkice import WidokSzkicu

log = logging.getLogger(__name__)

NAZWA = "procedura_zaproponuj"
DNI = 60
MAX_PYTANIA = 250
CZEKA, ZADANE, NIE_WARTO = "czeka", "zadane", "nie"
_META = "sposob:"
_blokada = threading.Lock()


def _klucz(kto: str, m: Miejsce, watek: str | None = None) -> str:
    # Rozmowa nie wchodzi do klucza: podobne zlecenia znamy po wątku, a jego numer jest w komunikatorze jeden.
    return _META + hashlib.sha256(f"{kto}|{m.kanal}|{m.zespol}|{watek or m.watek}".encode()).hexdigest()[:40]


def _stan(m: Meta | None) -> dict:
    try:
        return json.loads(m.wartosc) if m is not None else {}
    except ValueError:
        return {}


def _ustaw(s, klucz: str, kto: str, stan: str, pytanie: str = "") -> None:  # noqa: ANN001
    wartosc = json.dumps({"stan": stan, "kto": kto, "pytanie": pytanie}, ensure_ascii=False)
    if (m := s.get(Meta, klucz)) is None:
        s.add(Meta(klucz=klucz, wartosc=wartosc))
    else:
        m.wartosc, m.zmieniono = wartosc, datetime.now(UTC)


def pytano(kto: str, m: Miejsce, watki: Iterable[str]) -> bool:
    """Czy przy którymś z podobnych zleceń pytanie już padło albo model uznał, że nie ma o co pytać."""
    klucze = [_klucz(kto, m, w) for w in watki]
    with sesja() as s:
        return any(
            _stan(x).get("stan") in (ZADANE, NIE_WARTO) for x in s.scalars(select(Meta).where(Meta.klucz.in_(klucze)))
        )


def _czeka_na_osobe(kto: str, m: Miejsce) -> bool:
    """Czy w tym wątku coś czeka na tę osobę: karta, ankieta albo prośba o pomoc."""
    from openkamil import pytania, szkice, uwaga

    tu = (m.kanal, m.rozmowa, m.watek)
    if any((x.kanal, x.rozmowa, x.watek) == tu for x in szkice.czekajace(kto)):
        return True
    return any(x.miejsce == m for x in (*pytania.czekajace_na(kto), *uwaga.czekajace_na(kto)))


def po_pracy(p: Praca | None, odpowiedz: str, *, czeka: bool) -> str:
    """Pytanie do dołożenia pod odpowiedzią albo pusty tekst. `czeka`: to zlecenie samo zostawiło coś osobie."""
    if p is None or p.miejsce is None or not p.miejsce.watek:
        return ""
    try:
        return _po_pracy(p, p.miejsce, p.zlecajacy, odpowiedz, czeka)
    except Exception:
        log.exception("pytanie o stały sposób")  # to dodatek: odpowiedź idzie bez niego
        return ""


def _po_pracy(p: Praca, m: Miejsce, kto: str, odpowiedz: str, czeka: bool) -> str:
    tu = _klucz(kto, m)
    czeka = czeka or not odpowiedz or odpowiedz.rstrip().endswith("?") or _czeka_na_osobe(kto, m)
    with _blokada, sesja() as s:
        zapisane = _stan(s.get(Meta, tu))
        pytanie = p.pytanie_o_sposob or (zapisane.get("pytanie", "") if zapisane.get("stan") == CZEKA else "")
        if "procedura_zapisz" in p.uzyte:  # sposób jest już zapisany: nie ma o co pytać
            if pytanie:
                _ustaw(s, tu, kto, ZADANE)
            return ""
        if not pytanie:
            if p.podobne_watki and not czeka:
                _ustaw(s, tu, kto, NIE_WARTO)
            return ""
        if czeka:
            _ustaw(s, tu, kto, CZEKA, pytanie)
            return ""
        _zadane(s, tu, kto, [_klucz(kto, m, w) for w in p.podobne_watki])
    return pytanie


def _zadane(s, tu: str, kto: str, podobne: Iterable[str] = ()) -> None:  # noqa: ANN001
    """Pytanie pada teraz: to samo pytanie, które czekało przy wcześniejszym podobnym zleceniu, już nie padnie."""
    _ustaw(s, tu, kto, ZADANE)
    for k in podobne:
        if _stan(s.get(Meta, k)).get("stan") == CZEKA:
            _ustaw(s, k, kto, ZADANE)
    granica = datetime.now(UTC) - timedelta(days=DNI)
    for x in s.scalars(select(Meta).where(Meta.klucz.startswith(_META), Meta.zmieniono < granica)):
        s.delete(x)


def po_karcie(sz: WidokSzkicu) -> bool:
    """Karta się wykonała i na tym praca się kończy (Kamil do niej nie wraca): pytanie, które na nią czekało."""
    from openkamil import kolejka
    from openkamil.szkice import WYKONANY

    if sz.stan != WYKONANY or not (sz.kanal and sz.rozmowa and sz.watek):
        return False
    m = Miejsce(sz.kanal, (sz.zespol or "").removeprefix(f"{sz.kanal}:"), sz.rozmowa, sz.watek)
    tu = _klucz(sz.kto, m)
    k = kolejka.aktywna()
    rozmowa = k.rozmowa_kanalu(sz.kanal) if k is not None else None
    if rozmowa is None:
        return False
    with sesja() as s:
        if _stan(s.get(Meta, tu)).get("stan") != CZEKA:
            return False
        z = ZlecenieWKolejce
        trwa = s.scalar(
            select(z.id)
            .where(z.kanal == m.kanal, z.zespol == m.zespol, z.rozmowa == m.rozmowa, z.watek == m.watek)
            .where(z.stan.in_((kolejka.CZEKA, kolejka.PRACUJE, kolejka.ODDAJE)))
            .limit(1)
        )
    if trwa is not None or _czeka_na_osobe(sz.kto, m):
        return False  # pytanie padnie na końcu tamtej pracy albo po następnej karcie
    with _blokada, sesja() as s:  # dwa kliknięcia naraz: pytanie bierze jedno
        d = _stan(s.get(Meta, tu))
        if d.get("stan") != CZEKA:
            return False
        _zadane(s, tu, sz.kto)
    if rozmowa.napisz_w_watku(m, d["pytanie"]):
        return True
    with _blokada, sesja() as s:  # komunikator nie przyjął: czeka na następną okazję
        _ustaw(s, tu, sz.kto, CZEKA, d["pytanie"])
    return False


def usun_osob(s, osoby: Iterable[str]) -> None:  # noqa: ANN001
    """„Usuń moje dane”: w sesji kasowania."""
    osoby = set(osoby)
    for x in s.scalars(select(Meta).where(Meta.klucz.startswith(_META))):
        if _stan(x).get("kto") in osoby:
            s.delete(x)


def _zaproponuj(p: Praca, a: dict) -> str:
    pytanie = " ".join(str(a.get("pytanie") or "").split())
    if not pytanie or len(pytanie) > MAX_PYTANIA:
        raise BladPamieci(f"podaj w polu pytanie jedno krótkie pytanie, najwyżej {MAX_PYTANIA} znaków")
    p.pytanie_o_sposob = pytanie
    return (
        "Zapisane. To pytanie zada OpenKamil: pod Twoją odpowiedzią, a gdy osoba ma najpierw coś zatwierdzić albo na coś "
        "odpowiedzieć, dopiero potem. W odpowiedzi go nie pisz. Gdy osoba się zgodzi, zapiszesz sposób przez "
        "procedura_zapisz."
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Zapytaj osobę, czy zapisać sposób zrobienia tej powtarzalnej pracy na następne razy. Pytanie zadaje "
            "OpenKamil, gdy na nic innego od tej osoby nie czeka: pod odpowiedzią albo po zatwierdzeniu karty.",
            {
                "pytanie": (
                    "string",
                    True,
                    "jedno krótkie pytanie w języku tej osoby, z którego widać, co zapiszesz, np. „Zapisać, że tygodniowy "
                    "raport sprzedaży robię zawsze z podziałem na klientów?”",
                )
            },
            _zaproponuj,
            czyta=True,
            dla=lambda p: bool(p.podobne_watki),
            poza_dla="tylko przy pracy, o którą osoba prosi co najmniej trzeci raz i o której sposób jeszcze nie pytaliśmy. "
            "Gdy sama chce zapisać sposób, użyj procedura_zapisz.",
        )
    ]
