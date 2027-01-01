"""Biurko: co u Kamila słychać dla jednej osoby w jednym komunikatorze. Same dane, bez rysowania.

Zbiera to, co już jest: karty zgody (szkice.py), pytania, prośby o pomoc, kolejkę zleceń, stałe zadania i pliki oddane
do wątków. Niczego nie zapisuje i o niczym nie decyduje: przyciski Biurka wołają te same funkcje co karty w rozmowie.
Slack rysuje to w zakładce głównej (kanaly/slack_biurko.py), a Teams na karcie w rozmowie prywatnej
(kanaly/teams_biurko.py).

Każdy widzi tylko swoje. Osoba, która nie jest właścicielem konta AI, widzi swoje prośby do właściciela, zadania z tych
prośb i swoje stałe zadania; nigdy zlecenia właściciela ani innych osób.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import func, or_, select

from openkamil import kolejka as kol
from openkamil import pytania, rutyny, szkice, uwaga, zbieranie, zespol_prosby
from openkamil.db import sesja
from openkamil.db.modele import (
    OdpowiedzZbierania,
    RundaZbierania,
    Rutyna,
    Szkic,
    Zbieranie,
    ZdarzenieRozmowy,
    ZlecenieWKolejce,
)
from openkamil.rutyny import aplikacja
from openkamil.rutyny.pora import strefa_tz

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

MAX_TYTUL = 120
W_TOKU = (kol.PRACUJE, "w_tle", kol.ODDAJE)
_PLIKI: dict[frozenset[int], dict] = {}  # przegląd folderów robimy tylko wtedy, gdy doszło coś gotowego


@dataclass(frozen=True)
class Kto:
    kanal: str
    zespol: str
    osoba: str
    wlasciciel: str | None = None  # czyje konto AI pracuje w tym zespole
    jest_wlascicielem: bool = False

    @property
    def zapis(self) -> str:
        return f"{self.kanal}:{self.zespol}:{self.osoba}"


@dataclass(frozen=True)
class Gdzie:
    """Wiadomość, do której prowadzi link. `watek` pusty: sama rozmowa."""

    rozmowa: str
    wiadomosc: str = ""
    watek: str = ""


@dataclass(frozen=True)
class Zgoda:
    szkic: szkice.WidokSzkicu
    gdzie: Gdzie | None


@dataclass(frozen=True)
class Sprawa:
    """Kamil czeka na odpowiedź albo pomoc. Rozstrzyga się na karcie w rozmowie."""

    rodzaj: str  # "pytanie", "pomoc", "przerwane", "zespol" (pytanie od innej osoby, zbieranie.py)
    tytul: str
    gdzie: Gdzie | None
    zlecenie: int | None = None  # „Dokończ”
    en: bool = False  # język karty, z której jest `tytul`
    karta: pytania.Ankieta | uwaga.Prosba | None = None  # Teams rysuje ją na Biurku razem z przyciskami
    zbierane: tuple[Zbieranie, RundaZbierania, OdpowiedzZbierania] | None = None


@dataclass(frozen=True)
class Praca:
    id: int
    tytul: str
    stan: str  # "pracuje", "czeka", "oddaje"
    od: datetime | None = None  # od kiedy pracuje
    nie_przed: datetime | None = None
    na_konto: bool = False
    gdzie: Gdzie | None = None
    dla: str | None = None  # osoba, której prośbę zatwierdził właściciel
    zatrzymam: bool = True


@dataclass(frozen=True)
class Gotowe:
    tytul: str
    kiedy: datetime
    gdzie: Gdzie | None = None
    pliki: tuple[str, ...] = ()
    mailem: bool = False
    dla: str | None = None


@dataclass(frozen=True)
class Prosba:
    """Prośba tej osoby, która czeka na zgodę właściciela konta AI."""

    tytul: str
    gdzie: Gdzie | None


@dataclass
class Biurko:
    kto: Kto
    zgody: list[Zgoda] = field(default_factory=list)
    sprawy: list[Sprawa] = field(default_factory=list)
    prosby: list[Prosba] = field(default_factory=list)
    praca: list[Praca] = field(default_factory=list)
    stale: list[dict] = field(default_factory=list)
    gotowe: list[Gotowe] = field(default_factory=list)
    zebrano: dict[int, tuple[int, int]] = field(default_factory=dict)  # numer stałego zadania → odpowiedzi, osoby

    @property
    def puste(self) -> bool:
        return not (self.zgody or self.sprawy or self.prosby or self.praca or self.stale or self.gotowe)


# --- kto patrzy -------------------------------------------------------------------------------------------------------
def kto(kanal: str, zespol_: str, osoba: str) -> Kto:
    from openkamil.zespol import zespol

    z = zespol()
    wl = z.wlasciciel(kanal, zespol_)
    return Kto(kanal, zespol_, osoba, wl, z.pracuje_dla(kanal, zespol_, osoba))


# --- zbieranie --------------------------------------------------------------------------------------------------------
def zbierz(k: Kto, strefa: str, teraz: datetime | None = None) -> Biurko:
    teraz = teraz or datetime.now(UTC)
    b = Biurko(k)
    for sz in szkice.czekajace(k.zapis):
        b.zgody.append(Zgoda(sz, _karta_szkicu(sz)))
    b.sprawy = [*_od_zespolu(k), *_pytania(k), *_pomoc(k)]
    b.stale = [w for w in rutyny.lista(k.zapis) if not w.get("zrobione")]
    b.stale.sort(key=lambda w: (not w["aktywna"], w["nastepna"] or "", w["id"]))
    b.zebrano = _zebrano(k)
    dzis = teraz.astimezone(strefa_tz(strefa)).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
    with sesja() as s:
        nazwy = {r.id: (r.nazwa, r.mail) for r in s.scalars(select(Rutyna))}
        wiersze = [(w, json.loads(w.dane)) for w in s.scalars(_zapytanie(k, dzis, teraz))]
        moje = [(w, d) for w, d in wiersze if _widzi(k, w, d)]
        b.sprawy += [
            Sprawa("przerwane", _tytul(s, w, d, nazwy), _gdzie(w, w.wiadomosc), w.id)
            for w, d in moje
            if w.stan == kol.PRZERWANE and w.zrodlo != "rutyna" and k.osoba == w.zlecajacy
        ]
        b.praca = [_praca(s, k, w, d, nazwy, teraz) for w, d in moje if w.stan == kol.CZEKA or w.stan in W_TOKU]
        b.praca.sort(key=lambda p: (p.stan == "czeka", p.id))
        b.gotowe = _gotowe(s, k, [(w, d) for w, d in moje if w.stan == kol.GOTOWE], nazwy)
    if k.wlasciciel and not k.jest_wlascicielem:
        for sz in zespol_prosby.od_innych(f"{k.kanal}:{k.zespol}:{k.wlasciciel}"):
            if sz.argumenty.get("_od") == k.osoba and sz.argumenty.get("_zespol") == k.zespol:
                watek = str(sz.argumenty.get("_watek") or "")
                rozmowa = str(sz.argumenty.get("_rozmowa") or "")
                gdzie = Gdzie(rozmowa, watek, watek) if rozmowa and watek else None
                b.prosby.append(Prosba(skrot(sz.argumenty.get("_tresc")), gdzie))
    return b


def _zapytanie(k: Kto, dzis: datetime, teraz: datetime):  # noqa: ANN202
    """Zlecenia z tego komunikatora: trwające, przerwane z ostatnich dni i skończone dzisiaj. Osoba spoza konta AI może
    mieć zadania zapisane na właściciela (zatwierdził jej prośbę), więc bierzemy oba, a `_widzi` zostawia tylko jej."""
    kogo = {k.osoba, *([k.wlasciciel] if k.wlasciciel else [])}
    Z = ZlecenieWKolejce
    return (
        select(Z)
        .where(
            Z.kanal == k.kanal,
            Z.zespol == k.zespol,
            Z.zlecajacy.in_(kogo),
            or_(
                Z.stan.in_((kol.CZEKA, *W_TOKU)),
                (Z.stan == kol.PRZERWANE)
                & (Z.zakonczono.is_(None) | (Z.zakonczono >= teraz - timedelta(days=kol.PRZERWANE_DNI))),
                (Z.stan == kol.GOTOWE) & (Z.zakonczono >= dzis),
            ),
        )
        .order_by(Z.id)
    )


def _widzi(k: Kto, w: ZlecenieWKolejce, d: dict) -> bool:
    return w.zlecajacy == k.osoba or d.get("od_innej") == k.osoba


def _pytania(k: Kto) -> list[Sprawa]:
    return [
        Sprawa("pytanie", a.tytul or a.biezace.tekst, _z_karty(k, a), en=a.en, karta=a)
        for a in pytania.czekajace_na(k.zapis)
        if a.biezace is not None and _tutaj(k, a)
    ]


def _od_zespolu(k: Kto) -> list[Sprawa]:
    """Pytania, które inna osoba zadała przez Kamila: mają termin, więc stoją przed pytaniami samego Kamila."""
    return [
        Sprawa(
            "zespol", z.pytanie, Gdzie(o.rozmowa, o.wiadomosc or "") if o.rozmowa else None, en=o.en, zbierane=(z, r, o)
        )
        for z, r, o in zbieranie.czekajace_na(k.zespol, k.osoba, (k.kanal,))
    ]


def _zebrano(k: Kto) -> dict[int, tuple[int, int]]:
    """Stałe zadanie, które właśnie zbiera odpowiedzi: ile osób już odpowiedziało i ile zapytano."""
    return {
        z.rutyna: (sum(o.stan == zbieranie.ODPOWIEDZ for o in osoby), len(osoby))
        for z, r, osoby in zbieranie.moje(k.zapis)
        if r is not None and r.zamknieta is None and osoby
    }


def _pomoc(k: Kto) -> list[Sprawa]:
    from openkamil.kanaly import slowa_kart

    return [
        Sprawa("pomoc", slowa_kart.tytul(p), _z_karty(k, p), en=p.en, karta=p)
        for p in uwaga.czekajace_na(k.zapis)
        if _tutaj(k, p)
    ]


def _tutaj(k: Kto, karta: pytania.Ankieta | uwaga.Prosba) -> bool:
    """Karta jest już w rozmowie w tym komunikatorze (bez karty nie ma czego kliknąć)."""
    m = karta.miejsce
    return bool(m and karta.wiadomosc and m.kanal == k.kanal and m.zespol == k.zespol)


def _z_karty(k: Kto, karta: pytania.Ankieta | uwaga.Prosba) -> Gdzie:
    m = karta.miejsce
    return Gdzie(m.rozmowa, str(karta.wiadomosc), m.watek or "")


def _karta_szkicu(sz: szkice.WidokSzkicu) -> Gdzie | None:
    from openkamil import zgoda

    gdzie = zgoda.karta(sz.id)
    return Gdzie(gdzie[0], gdzie[1], sz.watek or "") if gdzie and all(gdzie) else None


def _gdzie(w: ZlecenieWKolejce, wiadomosc: str = "") -> Gdzie | None:
    if not w.watek or w.rozmowa.startswith(aplikacja.KANAL):
        return None
    return Gdzie(w.rozmowa, wiadomosc or w.watek, w.watek)


def _cudza_rozmowa(k: Kto, w: ZlecenieWKolejce, d: dict) -> bool:
    """Zadanie dla kogoś innego w jego rozmowie prywatnej: właściciel wie o nim, ale rozmowy nie otworzy."""
    return bool(d.get("od_innej")) and d["od_innej"] != k.osoba and bool(d.get("prywatna") or d.get("zamknieta"))


def _dla(k: Kto, d: dict) -> str | None:
    od = d.get("od_innej")
    return od if od and od != k.osoba else None


def _praca(s: Session, k: Kto, w: ZlecenieWKolejce, d: dict, nazwy: dict, teraz: datetime) -> Praca:
    nie_przed = kol._naiwna_utc(w.nie_przed)
    czeka = w.stan == kol.CZEKA
    return Praca(
        id=w.id,
        tytul=_tytul(s, w, d, nazwy),
        stan="czeka" if czeka else "oddaje" if w.stan == kol.ODDAJE else "pracuje",
        od=None if czeka else kol._naiwna_utc(w.zaczeto),
        nie_przed=nie_przed if czeka and nie_przed and nie_przed > teraz and not d.get(kol.PO_PRACACH) else None,
        na_konto=czeka and bool(d.get("na_konto")),
        gdzie=None if _cudza_rozmowa(k, w, d) else _gdzie(w),
        dla=_dla(k, d),
        zatrzymam=w.zlecajacy == k.osoba and w.stan in (kol.CZEKA, kol.PRACUJE),
    )


def _gotowe(s: Session, k: Kto, wiersze: list[tuple[ZlecenieWKolejce, dict]], nazwy: dict) -> list[Gotowe]:
    """Dzisiejsze wyniki, od najnowszych. Dopiski i dalsze ciągi w tym samym wątku to jedna sprawa."""
    pliki = _oddane_pliki(frozenset(w.id for w, _ in wiersze)) if wiersze else {}
    watki: dict[tuple, Gotowe] = {}
    for w, d in wiersze:
        kiedy = kol._naiwna_utc(w.zakonczono)
        gdzie, mailem = _gdzie(w), False
        if gdzie is None:  # stałe zadanie: wynik to nowa wiadomość, znajdziemy ją w dzienniku
            nazwa_mail = nazwy.get(w.rutyna_id)
            mailem = bool(nazwa_mail and nazwa_mail[1])
            gdzie = _wynik_rutyny(s, w)
            if gdzie is None and not mailem:
                continue  # sprawdziło i nie miało nic do powiedzenia
        klucz = (w.rozmowa, gdzie.watek) if gdzie else (w.id,)
        widac = not _cudza_rozmowa(k, w, d)  # nazwa pliku to też treść rozmowy
        poprzednie = watki.pop(klucz, None)  # zdjęte i dodane na końcu: kolejność według ostatniego wyniku
        watki[klucz] = Gotowe(
            tytul=poprzednie.tytul if poprzednie else _tytul(s, w, d, nazwy),
            kiedy=kiedy,
            gdzie=gdzie if widac else None,
            pliki=tuple(pliki.get((w.kanal, w.zespol, w.rozmowa, gdzie.watek), ())) if gdzie and widac else (),
            mailem=mailem,
            dla=_dla(k, d),
        )
    return sorted(watki.values(), key=lambda g: g.kiedy, reverse=True)


def _wynik_rutyny(s: Session, w: ZlecenieWKolejce) -> Gdzie | None:
    """Wiadomość, którą Kamil napisał w tej rozmowie w czasie tego uruchomienia."""
    od, do = kol._naiwna_utc(w.zaczeto), kol._naiwna_utc(w.zakonczono)
    if od is None or do is None:
        return None
    x = s.execute(
        select(ZdarzenieRozmowy.wiadomosc, ZdarzenieRozmowy.watek)
        .where(
            ZdarzenieRozmowy.kanal == w.kanal,
            ZdarzenieRozmowy.zespol == w.zespol,
            ZdarzenieRozmowy.rozmowa == w.rozmowa,
            ZdarzenieRozmowy.od_kamila.is_(True),
            ZdarzenieRozmowy.wiadomosc == ZdarzenieRozmowy.watek,
            ZdarzenieRozmowy.zapisano >= od - timedelta(seconds=1),
            ZdarzenieRozmowy.zapisano <= do + timedelta(seconds=1),
        )
        .order_by(ZdarzenieRozmowy.id.desc())
        .limit(1)
    ).first()
    return Gdzie(w.rozmowa, x[0], x[1]) if x else None


def _oddane_pliki(gotowe: frozenset[int]) -> dict[tuple, list[str]]:
    if gotowe not in _PLIKI:
        try:
            from openkamil import pliki_oddane  # tu, bo ten moduł sam potrzebuje kanaly.slack

            spis = {w: [Path(p.sciezka).name for p in ps] for w, ps in pliki_oddane.z_komunikatorow().items()}
        except OSError:
            log.warning("biurko: nie odczytałem listy plików", exc_info=True)
            return {}
        if len(_PLIKI) > 50:
            _PLIKI.clear()
        _PLIKI[gotowe] = spis
    return _PLIKI[gotowe]


# --- tytuł zlecenia ---------------------------------------------------------------------------------------------------
def skrot(tekst: str | None, ile: int = MAX_TYTUL) -> str:
    return kol._skrot(tekst, ile)


def _tytul(s: Session, w: ZlecenieWKolejce, d: dict, nazwy: dict) -> str:
    """Słowa osoby. Zadanie po kliknięciu na karcie układa program, wtedy mówi za nie pierwsza prośba z tego wątku."""
    if w.rutyna_id is not None:
        return skrot((nazwy.get(w.rutyna_id) or ("",))[0] or d.get("tekst"))
    if w.watek and (w.zrodlo == kol.KARTA or d.get("slowa") is not None):
        Z = ZlecenieWKolejce
        pierwsze = s.scalar(
            select(Z.dane)
            .where(Z.kanal == w.kanal, Z.zespol == w.zespol, Z.rozmowa == w.rozmowa, Z.watek == w.watek, Z.id < w.id)
            .order_by(Z.id)
            .limit(1)
        )
        if pierwsze:
            p = json.loads(pierwsze)
            return skrot(p.get("slowa") or p.get("tekst"))
    return skrot(d.get("slowa") or d.get("tekst"))


# --- czy coś się zmieniło ---------------------------------------------------------------------------------------------
def puls() -> tuple:
    """Tani odcisk wszystkiego, z czego składa się Biurko. Taki sam jak przed chwilą: nie ma czego odświeżać."""
    Z = ZlecenieWKolejce
    with sesja() as s:
        return (
            tuple(sorted(tuple(x) for x in s.execute(select(Z.stan, func.count(), func.max(Z.id)).group_by(Z.stan)))),
            tuple(s.scalars(select(Szkic.id).where(Szkic.stan == szkice.CZEKA).order_by(Szkic.id))),
            tuple(
                (r.id, r.nazwa, r.aktywna, str(r.nastepna), r.pora)
                for r in s.scalars(select(Rutyna).order_by(Rutyna.id))
            ),
            pytania.odcisk(),
            uwaga.odcisk(),
            zbieranie.odcisk(),
        )
