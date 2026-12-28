"""Żywa tablica: jedna wiadomość na kanale, która pokazuje listę (listy.py) i zmienia się razem z nią.

Status projektu, zadania, wyniki tygodnia: to zawsze widok listy, więc nie ma drugiego miejsca z tymi samymi danymi.
Zgoda jest jedna, na tę listę, te kolumny i ten kanał. Nowe i zmienione wiersze pokazują się same, bo na tym polega
tablica; inne kolumny, tytuł albo kanał to nowa karta. Przy każdym odświeżeniu kod od nowa sprawdza, czy cały kanał
nadal może to widzieć. Wiadomość, którą ktoś usunął, nie wraca, dopóki człowiek o nią nie poprosi.

Tu nie ma nic o wyglądzie: rysuje, wysyła i przyjmuje kliknięcia moduł komunikatora (kanaly/slack_tablica.py)."""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.orm import Session

from openkamil import listy, nowosci
from openkamil.db.modele import Lista, Tablica, WierszListy
from openkamil.db.polaczenie import sesja
from openkamil.pamiec import WSPOLNE, BladPamieci
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny.pora import strefa_tz
from openkamil.zbieranie import NieWiadomo

log = logging.getLogger(__name__)

WYSYLA, ZYWA, ZAMKNIETA = "wysyla", "zywa", "zamknieta"
ZEGNA = "zegna"  # osoba usunęła swoje dane: została do zrobienia tylko ostatnia zmiana wiadomości
OTWARTYCH = 50  # więcej zadań w jednej wiadomości nikt nie przeczyta; reszta jest pod przyciskiem
OSTATNICH = 5  # zrobione ostatnio: widać postęp i można cofnąć pomyłkę
MAX_WSTEP = 1000
PO_KLIKU_S = 1.5  # seria kliknięć to jedno odświeżenie
NIEPEWNA_PO = timedelta(minutes=2)
WYSYLKA_WAZNA = timedelta(days=1)
PO_BLEDZIE = (timedelta(minutes=2), timedelta(minutes=10), timedelta(hours=1))
TRZYMAJ = timedelta(days=30)

# Dlaczego tablica stoi. Zdanie widzi osoba, która ją zamówiła, i Kamil w tablica_stan.
POWODY = {
    "osoba": "zakończona na prośbę",
    "usunieta": "ktoś usunął jej wiadomość",
    "kanal": "Kamila nie ma już na tym kanale albo kanał jest zarchiwizowany",
    "zmiany": "ustawienia tego Slacka nie pozwalają już zmieniać tak starej wiadomości",
    "lista": "lista, z której była, została usunięta",
    "zakres": "tej listy nie może już oglądać cały kanał",
    "obcy": "na kanale są osoby spoza firmy, a lista jest tylko dla zespołu",
    "niepewna": "nie wiadomo, czy jej wiadomość doszła",
    "kopia": "dane Kamila wróciły do starszej kopii",
}
SCHOWAJ = {"lista", "zakres", "obcy"}  # przy tych powodach stara treść znika z kanału
NIEAKTUALNA = "Ta tablica nie jest już odświeżana, więc nic nie zmieniłem. Napisz do Kamila, a zmieni to na liście."
NIE_MA_WIERSZA = "Tego zadania nie ma już na liście, więc nic przy nim nie zmieniłem. Tablica zaraz się odświeży."
NIE_ZAPISANE = "Nie udało się tego zapisać. Kliknij jeszcze raz za chwilę."


class Koniec(Exception):
    """Komunikator mówi, że tej wiadomości nie da się już zmienić albo wysłać. `tekst`: co powiedzieć człowiekowi."""

    def __init__(self, powod: str, tekst: str = "") -> None:
        super().__init__(powod)
        self.powod, self.tekst = powod, tekst


def _teraz() -> datetime:
    return datetime.now(UTC)


def _utc(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _w_tle(praca: Callable[[], None]) -> None:
    threading.Thread(target=praca, name="tablica", daemon=True).start()


def _komunikator(kanal: str) -> Any:
    from openkamil.kanaly import slack_tablica

    return {"slack": slack_tablica}[kanal]


_zamki: defaultdict[int, threading.Lock] = defaultdict(threading.Lock)


# --- co widać -----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Uklad:
    """To, na co jest zgoda: kolumny listy i ich rola na tablicy. `dostep`: czyja była lista w chwili zgody."""

    kolumny: tuple[str, ...]
    zrobione: str = ""
    zrobione_gdy: str = ""  # przy kolumnie do wyboru: wartość, która znaczy „zrobione”
    osoba: str = ""
    termin: str = ""
    dostep: tuple[str, str] = ("", "")

    def json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def z_json(cls, t: str) -> Uklad:
        d = json.loads(t)
        return cls(**d | {"kolumny": tuple(d["kolumny"]), "dostep": tuple(d["dostep"])})

    def z_nazwami(self, nazwy: dict[str, str]) -> Uklad:
        """Ten sam układ po zmianie nazw kolumn ({stara: nowa})."""
        return Uklad(
            tuple(nazwy.get(k, k) for k in self.kolumny),
            nazwy.get(self.zrobione, self.zrobione),
            self.zrobione_gdy,
            nazwy.get(self.osoba, self.osoba),
            nazwy.get(self.termin, self.termin),
            self.dostep,
        )


@dataclass(frozen=True)
class Pozycja:
    nr: int
    tekst: str
    zrobione: bool
    osoba: str
    termin: date | None
    wartosci: tuple[Any, ...]  # tak jak na liście, w kolejności Obraz.kolumny
    zmieniono: datetime = field(repr=False)


@dataclass(frozen=True)
class Obraz:
    """Treść tablicy na dany dzień, gotowa do narysowania w dowolnym komunikatorze."""

    lista: str
    glowna: str
    osoba: str  # nazwy kolumn; puste: tablica jej nie pokazuje
    termin: str
    kolumny: tuple[listy.Kolumna, ...]  # te ze zgody, które nadal są na liście, w kolejności ze zgody
    gotowe: str  # kolumna „zrobione”; puste: zwykła tabela bez odhaczania
    dzis: date
    pozycje: tuple[Pozycja, ...]

    def reszta(self, p: Pozycja) -> list[tuple[listy.Kolumna, Any]]:
        """Wypełnione kolumny, które nie mają na tablicy własnego miejsca."""
        role = {self.glowna, self.osoba, self.termin, self.gotowe}
        return [(k, v) for k, v in zip(self.kolumny, p.wartosci, strict=True) if k.nazwa not in role and v is not None]

    @property
    def odhaczanie(self) -> bool:
        return bool(self.gotowe)

    @property
    def otwarte(self) -> list[Pozycja]:
        """Najpilniejsze pierwsze; bez terminu na końcu."""
        return sorted((p for p in self.pozycje if not p.zrobione), key=lambda p: (p.termin or date.max, p.nr))

    @property
    def zrobione(self) -> list[Pozycja]:
        return sorted((p for p in self.pozycje if p.zrobione), key=lambda p: (_utc(p.zmieniono), p.nr), reverse=True)

    @property
    def po_terminie(self) -> int:
        return sum(1 for p in self.pozycje if not p.zrobione and p.termin and p.termin < self.dzis)

    def grupa(self, p: Pozycja) -> str:
        if not self.termin:
            return "Do zrobienia"
        if p.termin is None:
            return "Bez terminu"
        if p.termin < self.dzis:
            return "Po terminie"
        if p.termin == self.dzis:
            return "Na dziś"
        return "Do końca tygodnia" if p.termin <= self.dzis + timedelta(days=6 - self.dzis.weekday()) else "Później"

    def grupy(self, ile: int = OTWARTYCH) -> list[tuple[str, int, list[Pozycja]]]:
        """(nazwa, ile ich jest naprawdę, te do pokazania)"""
        wszystkie: dict[str, list[Pozycja]] = {}
        for p in self.otwarte:
            wszystkie.setdefault(self.grupa(p), []).append(p)
        wynik = []
        for nazwa, pozycje in wszystkie.items():
            if ile > 0:
                wynik.append((nazwa, len(pozycje), pozycje[:ile]))
            ile -= len(pozycje)
        return wynik

    def odcisk(self) -> str:
        t = repr((self.lista, self.kolumny, self.osoba, self.termin, self.gotowe, self.dzis, self.pozycje))
        return hashlib.sha256(t.encode()).hexdigest()


def _kolumna(ks: Iterable[listy.Kolumna], nazwa: str) -> listy.Kolumna | None:
    return next((k for k in ks if k.nazwa == nazwa), None) if nazwa else None


def _gotowe(u: Uklad, ks: Iterable[listy.Kolumna]) -> tuple[str, str | bool] | None:
    """(kolumna, wartość „zrobione”); None: tej tablicy nie da się odhaczać."""
    k = _kolumna(ks, u.zrobione)
    if k is None:
        return None
    if k.typ == "tak_nie":
        return k.nazwa, True
    return (k.nazwa, u.zrobione_gdy) if k.typ == "wybor" and u.zrobione_gdy in k.opcje else None


def _dzien(v: object) -> date | None:
    try:
        return date.fromisoformat(str(v)) if v else None
    except ValueError:
        return None


def obraz(widok: listy.Widok, u: Uklad, wiersze: Iterable[WierszListy], dzis: date, en: bool = False) -> Obraz:
    ks = tuple(k for n in u.kolumny if (k := _kolumna(widok.kolumny, n)) is not None)
    if not ks:  # wszystkie pokazywane kolumny zniknęły z listy
        raise Koniec("zakres")
    gotowe = _gotowe(u, widok.kolumny)
    osoba = u.osoba if _kolumna(ks, u.osoba) else ""
    termin = u.termin if (k := _kolumna(ks, u.termin)) and k.typ == "data" else ""
    role = {osoba, termin, gotowe[0] if gotowe else ""}
    glowna = next((k.nazwa for k in ks if k.nazwa not in role), ks[0].nazwa)
    kg = _kolumna(ks, glowna)
    pozycje = []
    for w in wiersze:
        d = json.loads(w.dane)
        pozycje.append(
            Pozycja(
                w.nr,
                wartosc(kg, d.get(glowna), en),
                gotowe is not None and d.get(gotowe[0]) == gotowe[1],
                str(d.get(osoba) or "") if osoba else "",
                _dzien(d.get(termin)) if termin else None,
                tuple(d.get(k.nazwa) for k in ks),
                w.zmieniono,
            )
        )
    return Obraz(widok.nazwa, glowna, osoba, termin, ks, gotowe[0] if gotowe else "", dzis, tuple(pozycje))


def wartosc(k: listy.Kolumna, v: object, en: bool = False) -> str:
    """Wartość z listy tak, jak pisze ją człowiek: „1 234,50”, „18.12.2026”, „tak”."""
    if v is None:
        return ""
    if k.typ == "tak_nie":
        return ("yes" if v else "no") if en else ("tak" if v else "nie")
    if k.typ == "data" and (d := _dzien(v)):
        return f"{d.day} {d:%b} {d.year}" if en else f"{d:%d.%m.%Y}"
    if k.typ in ("liczba", "kwota"):
        calosc, _, ulamek = str(v).partition(".")
        minus, calosc = ("-", calosc[1:]) if calosc.startswith("-") else ("", calosc)
        if k.typ == "kwota":
            ulamek = ulamek.ljust(2, "0")
        if calosc.isdigit():
            calosc = f"{int(calosc):,}"
        calosc = calosc if en else calosc.replace(",", "\u00a0")
        return f"{minus}{calosc}{('.' if en else ',') + ulamek if ulamek else ''}"
    return str(v)


# --- kto może to widzieć ------------------------------------------------------------------------------------------------
def dla_kanalu(zakres: str, klucz: str, m: Miejsce) -> bool:
    """Czy listę o tym zakresie może oglądać każdy, kto widzi rozmowę `m`. Lista osoby: tylko jej rozmowa prywatna,
    co przy zakładaniu sprawdza narzędzie, a potem pilnuje tego pole `dostep`."""
    if zakres == "zespol":
        return klucz in (WSPOLNE, f"{m.kanal}:{m.zespol}")
    return zakres == "rozmowa" and klucz == listy.klucz_rozmowy(m)


def _miejsce(t: Tablica) -> Miejsce:
    return Miejsce(t.kanal, t.zespol, t.rozmowa, "")


def _wolno(t: Tablica, x: Lista) -> bool:
    return dla_kanalu(x.zakres, x.klucz, _miejsce(t)) or (x.zakres, x.klucz) == Uklad.z_json(t.widok).dostep


def _dzis(t: Tablica) -> date:
    return _teraz().astimezone(strefa_tz(t.strefa)).date()


def jedna(id_: int) -> Tablica | None:
    with sesja() as s:
        return s.get(Tablica, id_)


def _tresc(t: Tablica) -> tuple[Obraz, datetime]:
    """(co narysować, z jakiego stanu listy). Koniec: tej listy nie wolno już albo nie da się pokazać."""
    with sesja() as s:
        x = s.get(Lista, t.lista)
        if x is None or x.usunieta is not None:
            raise Koniec("lista")
        if not _wolno(t, x):
            raise Koniec("zakres")
        q = select(WierszListy).where(WierszListy.lista == x.id).order_by(WierszListy.nr)
        return obraz(listy._widok(x), Uklad.z_json(t.widok), list(s.scalars(q)), _dzis(t), t.en), x.zmieniono


def podejrzyj(lista: int, u: Uklad, strefa: str, en: bool) -> Obraz:
    """Co stałoby na tablicy teraz, do karty zgody."""
    t = Tablica(lista=lista, widok=u.json(), strefa=strefa, en=en, kanal="", zespol="", rozmowa="")
    return _tresc(t)[0]


def pokaz(id_: int) -> tuple[Tablica, Obraz]:
    """Cała treść na prośbę osoby z kanału (przycisk „Cała lista”)."""
    t = jedna(id_)
    if t is None or t.stan != ZYWA:
        raise BladPamieci(NIEAKTUALNA)
    try:
        return t, _tresc(t)[0]
    except Koniec:
        raise BladPamieci(NIEAKTUALNA) from None


# --- zakładanie i koniec ------------------------------------------------------------------------------------------------
def _zapisz(id_: int, *warunek: Any, **pola: Any) -> bool:
    with sesja() as s:
        return bool(s.execute(update(Tablica).where(Tablica.id == id_, *warunek).values(**pola)).rowcount)


def wystaw(
    *,
    miejsce: Miejsce,
    kto: str,
    lista: int,
    tytul: str,
    wstep: str,
    uklad: Uklad,
    en: bool,
    strefa: str,
) -> Tablica:
    """Po zgodzie. Tablica w stanie „wysyla” znaczy, że komunikator nie potwierdził: zegar sprawdzi i dokończy."""
    with sesja() as s:
        t = Tablica(
            kanal=miejsce.kanal,
            zespol=miejsce.zespol,
            rozmowa=miejsce.rozmowa,
            kto=kto,
            lista=lista,
            tytul=tytul,
            wstep=wstep,
            widok=uklad.json(),
            en=en,
            strefa=strefa,
            stan=WYSYLA,
            utworzono=_teraz(),
        )
        s.add(t)
        s.flush()
        id_ = t.id
    try:
        with _zamki[id_]:
            _wyslij(id_)
    except Koniec as e:
        with sesja() as s:
            s.execute(delete(Tablica).where(Tablica.id == id_))
        raise BladPamieci(e.tekst or f"tablicy nie wystawiłem: {POWODY.get(e.powod, e.powod)}") from None
    except Exception:  # noqa: BLE001  (odpowiedź mogła zginąć po drodze, więc nie wysyłamy drugi raz w ciemno)
        log.warning("tablica %s: nie wiem, czy doszła", id_, exc_info=True)
    return jedna(id_)


def _wyslij(id_: int) -> None:
    t = jedna(id_)
    if t is None or t.stan != WYSYLA:
        return
    k = _komunikator(t.kanal)
    if k.obcy(t):
        raise Koniec("obcy")
    o, lista_z = _tresc(t)
    teraz = _teraz()
    ts = k.wyslij(t, o, teraz)
    if not _zapisz(
        id_, Tablica.stan == WYSYLA, stan=ZYWA, wiadomosc=ts, lista_z=lista_z, dzien=o.dzis.isoformat(),
        odcisk=o.odcisk(), odswiezono=teraz, bledy=0, nastepna=None,
    ):  # fmt: skip
        _zapisz(id_, wiadomosc=ts)  # w trakcie wysyłania osoba usunęła swoje dane: pożegnanie wie, co zmienić


def zmien(id_: int, *, tytul: str, wstep: str, uklad: Uklad, kto: str) -> bool:
    """Nowy wygląd tej samej wiadomości, po zgodzie. False: komunikator jeszcze nie potwierdził, zegar ponowi."""
    if not _zapisz(id_, Tablica.stan == ZYWA, tytul=tytul, wstep=wstep, widok=uklad.json(), kto=kto, lista_z=None):
        raise BladPamieci("ta tablica nie jest już odświeżana. Wystaw nową, bez pola numer")
    odswiez(id_)
    t = jedna(id_)
    if t.stan == ZAMKNIETA:
        raise BladPamieci(f"tablicy nie da się zmienić: {POWODY[t.powod]}. Wystaw nową, bez pola numer")
    return t.lista_z is not None


def zamknij(id_: int, powod: str = "osoba") -> bool:
    """Koniec odświeżania. Wiadomość zostaje z dopiskiem albo, gdy kanał nie powinien jej widzieć, bez treści."""
    with _zamki[id_]:
        return _zamknij(id_, powod)


def _ponow(t: Tablica) -> None:
    """Bez `lista_z` zegar wie, że ma do czego wrócić, także gdy zawiodło samo wymuszone odświeżenie."""
    po = PO_BLEDZIE[min(t.bledy, len(PO_BLEDZIE) - 1)]
    _zapisz(t.id, bledy=t.bledy + 1, nastepna=_teraz() + po, lista_z=None)


def _zamknij(id_: int, powod: str) -> bool:
    t = jedna(id_)
    if t is None or t.stan not in (WYSYLA, ZYWA):
        return False
    k = _komunikator(t.kanal)
    schowana = False
    if t.wiadomosc and powod in SCHOWAJ:
        # Najpierw treść znika z kanału, potem tablica jest skończona. Bez sieci zostaje żywa i zegar próbuje dalej.
        try:
            k.pozegnaj(t, None, _teraz())
        except Koniec:  # tej wiadomości już nie ma albo nie da się jej zmienić
            log.warning("tablica %s: treść została na kanale", id_)
        except Exception:  # noqa: BLE001
            log.warning("tablica %s: treść jeszcze nie znikła, ponowię", id_, exc_info=True)
            _ponow(t)
            return False
        schowana = True
    # Zakończona z porą następnej próby: wiadomość na kanale wygląda jeszcze na aktualną i czeka na dopisek.
    dopisek = not schowana and powod not in ("usunieta", "kanal", "zmiany", "niepewna")
    if not _zapisz(
        id_, Tablica.stan.in_((WYSYLA, ZYWA)), stan=ZAMKNIETA, powod=powod, bledy=0, odswiezono=_teraz(),
        nastepna=_teraz() if dopisek else None,
    ):  # fmt: skip
        return False  # już zamknięta: osoba dostała tę wiadomość raz
    if dopisek:
        _dopisz_koniec(id_)
    if powod != "osoba":
        try:
            k.powiedz(t, POWODY[powod])
        except Exception:  # noqa: BLE001
            log.warning("tablica %s: nie powiedziałem, że stoi", id_, exc_info=True)
    return True


def _pozegnaj(t: Tablica) -> bool:
    """Ostatnia zmiana wiadomości, pod zamkiem tablicy. False: jeszcze się nie udało, zegar wróci do niej sam."""
    try:
        k = _komunikator(t.kanal)
        if not t.wiadomosc:
            t.wiadomosc = k.znajdz(t)
            if t.wiadomosc is None and _teraz() - _utc(t.utworzono) <= NIEPEWNA_PO:
                raise RuntimeError("wiadomość mogła dopiero dojść")
        if t.wiadomosc:
            try:
                o = None if k.obcy(t) else _tresc(t)[0]
            except Koniec:
                o = None
            k.pozegnaj(t, o, _teraz())
    except NieWiadomo:
        log.warning("tablica %s: nie wiadomo, czy jest na kanale", t.id)
    except Exception as e:  # noqa: BLE001
        # Zwykłej zakończonej tablicy Slack może nie dać już zmienić i to jest koniec. Po „Usuń moje dane” próbujemy dalej.
        if not isinstance(e, Koniec) or (t.stan == ZEGNA and e.powod != "usunieta"):
            log.warning("tablica %s: bez dopisku o końcu, ponowię", t.id, exc_info=True)
            _ponow(t)
            return False
    return True


def _dopisz_koniec(id_: int) -> None:
    t = jedna(id_)
    if t is not None and t.stan == ZAMKNIETA and t.nastepna is not None and _pozegnaj(t):
        _zapisz(id_, Tablica.stan == ZAMKNIETA, nastepna=None, wiadomosc=t.wiadomosc)


def _dokoncz_koniec(id_: int) -> None:
    with _zamki[id_]:
        _dopisz_koniec(id_)


def czeka_na_dopisek(t: Tablica) -> bool:
    """Zakończona, ale wiadomość na kanale jeszcze tego nie mówi. Program ponawia sam."""
    return t.stan == ZAMKNIETA and t.nastepna is not None


# --- odświeżanie --------------------------------------------------------------------------------------------------------
def odswiez(id_: int, *, koniecznie: bool = False) -> None:
    """Rysuje tablicę od nowa, gdy zmieniła się lista albo dzień. Kilka wezwań naraz to jedna zmiana wiadomości."""
    with _zamki[id_]:
        t = jedna(id_)
        if t is None or t.stan != ZYWA:
            return
        k = _komunikator(t.kanal)
        try:
            o, lista_z = _tresc(t)
            if not koniecznie and not nowosci.wlaczona("tablica"):
                return  # sama się nie zmienia; kończy się i odpowiada na kliknięcie jak zwykle
            dzien = o.dzis.isoformat()
            if not koniecznie and t.lista_z == lista_z and t.dzien == dzien:
                return
            if k.obcy(t):
                raise Koniec("obcy")
            if not koniecznie and t.lista_z is not None and t.odcisk == o.odcisk():
                _zapisz(id_, lista_z=lista_z, bledy=0, nastepna=None)
                return
            # Najpierw numer wersji: po przerwie w połowie ta sama wersja nie opisze dwóch różnych tablic.
            t.wersja, teraz = t.wersja + 1, _teraz()
            _zapisz(id_, wersja=t.wersja)
            k.popraw(t, o, teraz)
            _zapisz(
                id_, Tablica.stan == ZYWA, lista_z=lista_z, dzien=dzien, odcisk=o.odcisk(), odswiezono=teraz, bledy=0,
                nastepna=None,
            )  # fmt: skip
        except Koniec as e:
            _zamknij(id_, e.powod)
        except Exception:  # noqa: BLE001  (brak sieci, limit Slacka: spróbujemy później)
            log.warning("tablica %s: nieodświeżona", id_, exc_info=True)
            _ponow(t)


def _dokoncz_wysylke(id_: int) -> None:
    """Przerwa między wysłaniem a zapisaniem numeru wiadomości: najpierw szukamy jej na kanale."""
    with _zamki[id_]:
        t = jedna(id_)
        if t is None or t.stan != WYSYLA:
            return
        k = _komunikator(t.kanal)
        try:
            if (ts := k.znajdz(t)) is not None:
                if not _zapisz(id_, Tablica.stan == WYSYLA, stan=ZYWA, wiadomosc=ts, bledy=0, nastepna=None):
                    _zapisz(id_, wiadomosc=ts)
            elif _teraz() - _utc(t.utworzono) > WYSYLKA_WAZNA:
                _zamknij(id_, "niepewna")
            else:
                _wyslij(id_)
        except Koniec as e:
            _zamknij(id_, e.powod)
        except NieWiadomo:
            _zamknij(id_, "niepewna")
        except Exception:  # noqa: BLE001
            log.warning("tablica %s: nadal niepewna", id_, exc_info=True)
            po = PO_BLEDZIE[min(t.bledy, len(PO_BLEDZIE) - 1)]
            _zapisz(id_, bledy=t.bledy + 1, nastepna=_teraz() + po)


def _pozegnaj_usunieta(id_: int) -> bool:
    """Ostatnia zmiana wiadomości po „Usuń moje dane”. False: jeszcze się nie udało, zegar wróci do niej sam."""
    with _zamki[id_]:
        t = jedna(id_)
        if t is None or t.stan != ZEGNA:
            return True
        if not _pozegnaj(t):
            return False
        with sesja() as s:
            s.execute(delete(Tablica).where(Tablica.id == id_))
        return True


def pozegnaj_usuniete() -> int:
    """Zaraz po „Usuń moje dane”, żeby osoba od razu widziała wynik. Zwraca, ile wiadomości jeszcze czeka."""
    with sesja() as s:
        ids = list(s.scalars(select(Tablica.id).where(Tablica.stan == ZEGNA).order_by(Tablica.id)))
    return sum(not _pozegnaj_usunieta(id_) for id_ in ids)


_przebieg = threading.Lock()


def krok(teraz: datetime) -> int:
    """Z zegara stałych zadań: które tablice pokazują coś innego niż lista. Zwraca, ile ich jest."""
    with sesja() as s:
        q = (
            select(Tablica, Lista.zmieniono, Lista.usunieta)
            .outerjoin(Lista, Lista.id == Tablica.lista)
            .where(or_(Tablica.stan != ZAMKNIETA, Tablica.nastepna.is_not(None)))
        )
        do_zrobienia: list[tuple[int, Callable[[int], object]]] = []
        sama = nowosci.wlaczona("tablica")
        for t, zmieniono, usunieta in s.execute(q):
            if t.nastepna is not None and _utc(t.nastepna) > teraz:
                continue
            if t.stan == ZEGNA:
                do_zrobienia.append((t.id, _pozegnaj_usunieta))
            elif t.stan == ZAMKNIETA:
                do_zrobienia.append((t.id, _dokoncz_koniec))
            elif t.stan == WYSYLA:
                if teraz - _utc(t.utworzono) > NIEPEWNA_PO:
                    do_zrobienia.append((t.id, _dokoncz_wysylke))
            elif (
                zmieniono is None or usunieta or (sama and (t.lista_z != zmieniono or t.dzien != _dzis(t).isoformat()))
            ):
                do_zrobienia.append((t.id, odswiez))

    def praca() -> None:
        if not _przebieg.acquire(blocking=False):
            return  # poprzedni przebieg jeszcze trwa, a zegar wróci tu za chwilę
        try:
            for id_, co in do_zrobienia:
                try:
                    co(id_)
                except Exception:
                    log.exception("tablica %s", id_)
        finally:
            _przebieg.release()

    if do_zrobienia:
        _w_tle(praca)
    return len(do_zrobienia)


# --- odhaczanie ---------------------------------------------------------------------------------------------------------
_klikanie = threading.Lock()
_ostatnie: OrderedDict[tuple[str, str], tuple[float, frozenset[int]]] = OrderedDict()


def klik(
    id_: int, osoba: str, znacznik: str, pokazane: dict[int, bool], zaznaczone: frozenset[int], kiedy: float
) -> str | None:
    """Kliknięcie w pola wyboru. Zwraca zdanie dla klikającego albo None, gdy wszystko widać na tablicy.

    Komunikator przysyła wszystkie zaznaczone pola, a nie to jedno kliknięte. Zapisujemy więc tylko różnicę wobec tego,
    co ta osoba miała przed sobą (`pokazane`, a przy kolejnym kliknięciu jej poprzedni wybór). Dzięki temu nie kasuje
    tego, co ktoś inny odhaczył przed sekundą. `kiedy`: spóźnione starsze kliknięcie nie cofa nowszego."""
    t = jedna(id_)
    if t is None or t.stan != ZYWA:
        return NIEAKTUALNA
    if (wynik := zapisz_klik(t, osoba, znacznik, pokazane, zaznaczone, kiedy)) is None:
        return None
    odpowiedz, zmienione = wynik

    def potem() -> None:
        time.sleep(PO_KLIKU_S)
        # Bez zapisanej zmiany to, co osoba widzi na ekranie, różni się od listy: rysujemy prawdę.
        odswiez(id_, koniecznie=odpowiedz is not None or not zmienione or not nowosci.wlaczona("tablica"))

    _w_tle(potem)
    return odpowiedz


def zapisz_klik(
    t: Tablica, osoba: str, znacznik: str, pokazane: dict[int, bool], zaznaczone: frozenset[int], kiedy: float
) -> tuple[str | None, list[int]] | None:
    """Sam zapis na liście, wspólny dla tablicy i przypomnień: (zdanie dla klikającego, zmienione wiersze). None:
    spóźnione starsze kliknięcie."""
    klucz = (znacznik, osoba)
    with _klikanie:
        poprzednie = _ostatnie.get(klucz)
        if poprzednie is not None and kiedy <= poprzednie[0]:
            return None
        bylo = poprzednie[1] if poprzednie else frozenset(nr for nr, z in pokazane.items() if z)
        ustaw, zmienione = {nr: nr in zaznaczone for nr in zaznaczone ^ bylo if nr in pokazane}, []
        try:
            with sesja() as s:
                x = s.get(Lista, t.lista)
                gotowe = _gotowe(Uklad.z_json(t.widok), listy._widok(x).kolumny) if x and _wolno(t, x) else None
            if gotowe is None:
                raise BladPamieci("lista zmieniła się tak, że nie da się odhaczać")
            zmienione, brak = listy.odhacz(t.lista, osoba, *gotowe, ustaw) if ustaw else ([], [])
            odpowiedz = NIE_MA_WIERSZA if brak else None
        except BladPamieci:
            odpowiedz = NIEAKTUALNA
        except Exception:
            log.exception("lista %s: kliknięcie niezapisane", t.lista)
            odpowiedz = NIE_ZAPISANE
        _ostatnie[klucz] = (kiedy, zaznaczone if odpowiedz is None else bylo)
        while len(_ostatnie) > 500:  # noqa: PLR2004
            _ostatnie.popitem(last=False)
    if zmienione:
        _zadania_za_lista(t.lista)
    return odpowiedz, zmienione


def _zadania_za_lista(lista: int) -> None:
    """Wiadomości z przydzielonymi zadaniami (zadania_osob.py) pokazują to samo co lista."""
    from openkamil import zadania_osob

    zadania_osob.po_zmianie_listy(lista, _w_tle)


def przerysuj(id_: int) -> None:
    _w_tle(lambda: odswiez(id_, koniecznie=True))


# --- dla reszty programu ------------------------------------------------------------------------------------------------
def wszystkie(*warunki: Any) -> list[Tablica]:
    """Bez tych, które zostały po „Usuń moje dane” tylko do pożegnania: nikt już nimi nie rządzi."""
    with sesja() as s:
        return list(s.scalars(select(Tablica).where(Tablica.stan != ZEGNA, *warunki).order_by(Tablica.id)))


def zywe(*warunki: Any) -> list[Tablica]:
    return wszystkie(Tablica.stan != ZAMKNIETA, *warunki)


def po_zmianie_listy(lista: int) -> bool:
    """Kamil właśnie zmienił listę: jej tablice odświeżą się teraz, a nie przy następnym ruchu zegara. False: żadna."""
    _zadania_za_lista(lista)
    ids = [t.id for t in zywe(Tablica.lista == lista, Tablica.stan == ZYWA)]
    if ids:
        _w_tle(lambda: [odswiez(id_) for id_ in ids])
    return bool(ids) and nowosci.wlaczona("tablica")


def nazwy_kolumn(s: Session, lista: int, nazwy: dict[str, str]) -> None:
    """Kolumna zmieniła nazwę: zgoda dotyczy tej samej treści, więc tablica idzie za nią."""
    if not nazwy:
        return
    from openkamil import przypomnienia_listy

    for t in s.scalars(select(Tablica).where(Tablica.lista == lista)):
        t.widok = Uklad.z_json(t.widok).z_nazwami(nazwy).json()
    przypomnienia_listy.nazwy_kolumn(s, lista, nazwy)


def po_powrocie_do_kopii(s: Session) -> list[str]:
    """Baza jest starsza niż kanał: ktoś mógł potem tablicę zakończyć albo zwęzić, więc żadna nie rusza sama."""
    zywe_ = list(s.scalars(select(Tablica).where(Tablica.stan.in_((WYSYLA, ZYWA))).order_by(Tablica.id)))
    for t in zywe_:
        t.stan, t.powod, t.nastepna = ZAMKNIETA, "kopia", None
    return [t.tytul for t in zywe_ if not t.rozmowa.startswith("D")]  # prywatne widzi tylko ich osoba


def sprzatnij(teraz: datetime) -> None:
    with sesja() as s:
        # Ta, której wiadomość czeka jeszcze na ostatnią zmianę, zostaje 30 dni od końca, a nie od wystawienia.
        czeka = or_(Tablica.stan == ZEGNA, and_(Tablica.stan == ZAMKNIETA, Tablica.nastepna.is_not(None)))
        s.execute(delete(Tablica).where(czeka, Tablica.odswiezono < teraz - TRZYMAJ))
        s.execute(
            delete(Tablica).where(
                Tablica.stan == ZAMKNIETA, Tablica.nastepna.is_(None), Tablica.utworzono < teraz - TRZYMAJ
            )
        )


def usun_osoby(s: Session, kanal: str, zespol: str, osoba: str) -> int:
    """„Usuń moje dane”: tablice, które zamówiła, przestają się odświeżać. Same listy zespołu zostają.

    Wiadomości stoją jeszcze na kanale, więc wiersz czeka (bez tej osoby), aż `_pozegnaj_usunieta` je zmieni: z listy
    zespołu zostaje ostatni stan z dopiskiem, a z listy, której już nie ma albo nie wolno pokazać, nie zostaje nic.
    Wołane po usunięciu jej list."""
    tablice = list(s.scalars(select(Tablica).where(Tablica.kto == f"{kanal}:{zespol}:{osoba}")))
    for t in tablice:
        x = s.get(Lista, t.lista)
        schowaj = x is None or x.usunieta is not None or not _wolno(t, x)
        # Zakończona ma już swój dopisek, chyba że zabrakło łącza albo dane wróciły ze starszej kopii.
        bez_dopisku = t.powod == "kopia" or czeka_na_dopisek(t)
        if t.stan == ZAMKNIETA and (t.powod in ("usunieta", "kanal") or not (schowaj or bez_dopisku)):
            s.delete(t)
            continue
        if schowaj:  # numer usuniętej listy może dostać nowa, a tytuł bywa równie prywatny jak treść
            t.lista, t.tytul, t.wstep = 0, "Board" if t.en else "Tablica", ""
        t.stan, t.powod, t.kto = ZEGNA, "", f"{kanal}:{zespol}:"
        t.bledy, t.nastepna, t.odswiezono = 0, None, _teraz()
    s.flush()
    return len(tablice)
