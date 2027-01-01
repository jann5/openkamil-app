"""Następny krok jednym kliknięciem: do trzech krótkich przycisków pod gotową odpowiedzią w komunikatorze.

To samo, co okno aplikacji pokazuje pod odpowiedzią (co_dalej.py), tylko w wątku i bez pisania. Tu jest część wspólna:
kiedy przyciski mają sens, czyje są i co robi kliknięcie. Jak je narysować, wie komunikator (`pokaz_kroki` i
`schowaj_kroki`; kanaly/slack_krok.py). Komunikator bez tych metod działa jak dotąd.

- Odpowiedź wychodzi od razu, a przyciski dochodzą do niej po chwili. Bez sensownego kroku, bez konta AI albo bez łącza
  po prostu ich nie ma.
- Krok ułożył model, czasem z cudzego maila albo strony. Kliknięcie zleca pracę, ale nie jest zgodą: tekst zlecenia nie
  liczy się jako słowa osoby (`tekst_programu`), więc wysyłka, zapis i płatność idą przez zwykłą kartę.
- Klika tylko osoba, której Kamil odpowiedział. Kliknięcie zajmuje przyciski w bazie, więc dwa naraz dają jedno zlecenie,
  także po restarcie.
- Wyjątek to przycisk, którego podpis i skutek ustala program (zgoda_skrzynki.py): jego kliknięcie jest zgodą.
- W bazie jest tylko, pod którą odpowiedzią są przyciski, i odcisk klikniętego. Treść kroku niesie sam przycisk."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Collection
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import delete, or_, select, update

from openkamil import co_dalej, krok_a_wynik, nowosci, poprawka
from openkamil.db import sesja
from openkamil.db.modele import Meta, ZdarzenieRozmowy
from openkamil.jezyk_okna import z_przekladem
from openkamil.rozmowa import przytoczone
from openkamil.rozmowa.model import Miejsce, Odpowiedz, Rodzaj, Zlecenie
from openkamil.sterowanie import Zmiana

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

KANALY = ("slack",)
MAX_KROKOW = 3
MAX_KROKU = 75  # znaków; tyle mieści przycisk w Slacku i w Teams, a urwany krok nie mówi, co zleca
WAZNE_S = 14 * 24 * 3600  # starsze przyciski już nic nie zlecają: rozmowa dawno poszła dalej
_WIERSZ = "krok:"

JUZ_BIORE = "Już się tym zajmuję."
INNY_KROK = "Wziąłem już inną z tych propozycji. Jeśli tę też chcesz, napisz ją w wątku."
NIEAKTUALNE = "Te propozycje są już nieaktualne. Napisz w wątku, co mam zrobić."
NIE_TWOJE = (
    "Te propozycje są dla osoby, której odpowiadałem. Napisz w wątku, czego potrzebujesz, a zrobię to dla Ciebie."
)
NIE_WYSZLO = "Nie udało mi się tego zacząć. Kliknij jeszcze raz albo napisz to w wątku."


# --- włącznik (nowosci.py) -------------------------------------------------------------------------------------------------
def wlaczone(kanal: str) -> bool:
    return kanal in KANALY and nowosci.wlaczona("krok")


# --- pod którą odpowiedzią są przyciski ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Pokazane:
    """Ostatnie przyciski tej osoby w tym wątku. `uzyte`: już kliknęła jeden z nich."""

    osoba: str
    nr: str  # wiadomość z odpowiedzią i przyciskami
    prywatna: bool
    kiedy: int
    uzyte: bool = False
    wybrany: str = ""  # odcisk klikniętej propozycji: drugi klik w inną to nie „już się tym zajmuję”

    def zapis(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, separators=(",", ":"))


def _klucz(m: Miejsce, osoba: str) -> str:
    czesci = "|".join((m.kanal, m.zespol, m.rozmowa, m.watek or "", osoba))
    return _WIERSZ + hashlib.sha256(czesci.encode()).hexdigest()[:40]


def _z_zapisu(tekst: str) -> Pokazane | None:
    try:
        return Pokazane(**json.loads(tekst))
    except (TypeError, ValueError):
        return None


def _odcisk(krok: str) -> str:
    return hashlib.sha256(krok.encode()).hexdigest()[:12]


def pokazane(m: Miejsce, osoba: str) -> Pokazane | None:
    with sesja() as s:
        w = s.get(Meta, _klucz(m, osoba))
        return _z_zapisu(w.wartosc) if w is not None else None


_KLIKNIETY = ":klik"  # dopisek do klucza: ostatnia kliknięta tu propozycja; zostaje, gdy przyciski znikną


def z_przycisku(m: Miejsce, osoba: str, tekst: str) -> bool:
    """`tekst` to propozycja, którą ta osoba kliknęła w tym wątku: ułożył ją model, a ona ją wybrała."""
    with sesja() as s:
        w = s.get(Meta, _klucz(m, osoba) + _KLIKNIETY)
        p = _z_zapisu(w.wartosc) if w is not None else None
    return p is not None and p.wybrany == _odcisk(tekst)


def klikniety(p: Praca) -> str:
    """Propozycja spod gotowej odpowiedzi, od której kliknięcia jest to zlecenie, także po karcie pytań albo prośbie o
    pomoc. "" dla zwykłej wiadomości. To wybór tej osoby, ale nie jej słowa, więc sam niczego nie zatwierdza."""
    if p.od_innej or not p.slowa:
        return ""
    from openkamil import pytania, slowa_rozmow, uwaga

    zadanie = p.zadanie
    while (glebiej := pytania.zadanie_z(uwaga.zadanie_z(zadanie))) != zadanie:
        zadanie = glebiej
    if not zadanie or (p.slowa[0] and zadanie == p.zadanie):  # to zlecenie osoba napisała sama
        return ""
    if p.miejsce is None:  # okno aplikacji i telefon
        return slowa_rozmow.podpowiedz(p.aplikacja, zadanie)
    return zadanie if z_przycisku(p.miejsce, p.zlecajacy.split(":", 2)[-1], zadanie) else ""


def wybor(p: Praca) -> tuple[str, ...]:
    """Propozycje, które ta osoba kliknęła w tym zleceniu, także w trakcie pracy. Wystarczą tam, gdzie „wycofaj”,
    „odrzuć” albo „pytaj mnie” działa od razu: zawęża i niczego nie wysyła. Zgodą na wysyłkę nie są nigdy."""
    if p.rutyna is not None or p.przeglad or p.pomocnik:
        return ()
    krok = klikniety(p)
    return (*((krok,) if krok else ()), *p.klikniete)


def dolaczona(p: Praca, zmiana: str) -> str:
    """Propozycja kliknięta w trakcie pracy: przychodzi jak dopisek, tylko bez słów osoby. "" dla każdego innego."""
    if getattr(zmiana, "slowa", None) != "" or getattr(zmiana, "cofa", "") or p.od_innej or not p.slowa:
        return ""
    tekst = str(zmiana)
    if p.miejsce is None:
        from openkamil import slowa_rozmow

        return slowa_rozmow.podpowiedz(p.aplikacja, tekst)
    return tekst if z_przycisku(p.miejsce, p.zlecajacy.split(":", 2)[-1], tekst) else ""


def _zapamietaj_klik(m: Miejsce, p: Pokazane) -> None:
    klucz = _klucz(m, p.osoba) + _KLIKNIETY
    with sesja() as s:  # jak w _zapisz: sesja zaczęta od zapisu
        s.execute(delete(Meta).where(Meta.klucz == klucz))
        s.add(Meta(klucz=klucz, wartosc=p.zapis()))


def _zapisz(m: Miejsce, p: Pokazane) -> None:
    with sesja() as s:
        wiersze = s.execute(select(Meta.klucz, Meta.wartosc).where(Meta.klucz.startswith(_WIERSZ))).all()
    stare = [k for k, w in wiersze if (x := _z_zapisu(w)) is None or p.kiedy - x.kiedy > WAZNE_S]
    # Osobna sesja zaczęta od zapisu: SQLite nie pozwala pisać po odczycie, gdy w tej chwili zapisał ktoś inny.
    with sesja() as s:
        s.execute(delete(Meta).where(Meta.klucz.in_([*stare, _klucz(m, p.osoba)])))
        s.add(Meta(klucz=_klucz(m, p.osoba), wartosc=p.zapis()))


def _zmien(m: Miejsce, stare: Pokazane, nowe: Pokazane | None) -> bool:
    """Tylko gdy nikt nie zmienił tego w tej samej chwili: z dwóch kliknięć naraz wygrywa jedno."""
    ten = (Meta.klucz == _klucz(m, stare.osoba), Meta.wartosc == stare.zapis())
    with sesja() as s:
        polecenie = delete(Meta).where(*ten) if nowe is None else update(Meta).where(*ten).values(wartosc=nowe.zapis())
        return s.execute(polecenie).rowcount == 1


def usun_osob(s, osoby: Collection[str]) -> None:  # noqa: ANN001 (sesja kasowania)
    """„Usuń moje dane”."""
    for w in s.scalars(select(Meta).where(Meta.klucz.startswith(_WIERSZ))).all():
        if (p := _z_zapisu(w.wartosc)) is None or p.osoba in osoby:
            s.delete(w)


# --- pod odpowiedzią --------------------------------------------------------------------------------------------------------
def _skonczone(zl: Zlecenie, odpowiedz: str | Odpowiedz) -> bool:
    """Praca zrobiona do końca i nic nie czeka na człowieka. Karta, pytanie, błąd i „stop” mają własny następny krok."""
    from openkamil.kanaly import zewnetrzne  # tu, bo szkice.py wczytuje ten moduł w trakcie własnego startu

    st = zl.sterowanie
    if getattr(st, "ok", None) is not True or getattr(st, "czy_zatrzymane", False) or getattr(st, "odlozone", False):
        return False
    if getattr(st, "rutyna", None) is not None or zl.sam or zl.od_innej or zewnetrzne.tekst_od_kamila(zl):
        return False  # nikt teraz na to nie patrzy albo prosił ktoś inny niż ten, kto by klikał
    if isinstance(odpowiedz, Odpowiedz):
        return not (odpowiedz.przycisk or odpowiedz.szkice or odpowiedz.prosby or odpowiedz.pytania)
    return True


def _ma_nowsze(m: Miejsce, osoba: str, nr: str) -> bool:
    """W wątku jest już nowsza wiadomość tej osoby albo Kamila: podpowiedź do tej odpowiedzi byłaby spóźniona."""
    z = ZdarzenieRozmowy
    tu = (z.kanal == m.kanal, z.zespol == m.zespol, z.rozmowa == m.rozmowa, z.watek == m.watek)
    nowa = z.rodzaj == Rodzaj.WIADOMOSC.value
    with sesja() as s:
        ta = s.scalar(select(z.id).where(*tu, nowa, z.wiadomosc == nr).limit(1))
        if ta is None:
            return True  # wątku nie ma już w dzienniku (usunięty)
        jej_albo_kamila = or_(z.autor == osoba, z.od_kamila.is_(True))
        return s.scalar(select(z.id).where(*tu, nowa, z.id > ta, jej_albo_kamila).limit(1)) is not None


def _tekst(m: Miejsce, nr: str) -> str | None:
    z = ZdarzenieRozmowy
    with sesja() as s:
        return s.scalar(
            select(z.tekst).where(
                z.kanal == m.kanal,
                z.zespol == m.zespol,
                z.rozmowa == m.rozmowa,
                z.wiadomosc == nr,
                z.rodzaj == Rodzaj.WIADOMOSC.value,
            )
        )


def _schowaj(rozmowa: Rozmowa, m: Miejsce, osoba: str) -> None:
    """Przyciski spod poprzedniej odpowiedzi znikają, gdy jest nowa: w wątku zostają tylko te aktualne."""
    if (p := pokazane(m, osoba)) is None or not _zmien(m, p, None) or p.uzyte:
        return
    if (tekst := _tekst(m, p.nr)) is not None:
        rozmowa.kanal.schowaj_kroki(m, p.nr, tekst, None if p.prywatna else osoba)


def _pokaz(rozmowa: Rozmowa, zl: Zlecenie, nr: str, tekst: str, pliki: tuple[Path, ...]) -> None:
    from openkamil.kolejka import zleca_po_angielsku  # tu, bo oba moduły sięgają po warstwę rozmowy
    from openkamil.przegladarka import zgoda_skrzynki

    m, osoba = zl.miejsce, zl.zlecajacy
    # Sama osoba napisała te słowa, więc adres z nich może wrócić w podpowiedzi. Zlecenie z kliknięcia nie ma jej słów.
    prosba = zl.wlasne or przytoczone.bez(zl.tekst) or zl.tekst
    # Na kanale nazwa pliku i szukane słowa zostają poza pytaniem: napis na przycisku widzą tam wszyscy.
    czynnosci = zl.sterowanie.zrobione(szczegol=bool(zl.prywatna)) if hasattr(zl.sterowanie, "zrobione") else ()
    oddane = krok_a_wynik.z_pracy(pliki, czynnosci, bool(zl.prywatna))
    kroki = co_dalej.podpowiedz(lambda system, tresc: poprawka.zapytaj(system, tresc, m.kanal), prosba, tekst, oddane)
    kroki = [k for k in kroki if len(k) <= MAX_KROKU]
    if program := zgoda_skrzynki.przycisk(m, osoba, zleca_po_angielsku(zl)):
        kroki = [program, *(k for k in kroki if k != program)][:MAX_KROKOW]
    if not kroki or _ma_nowsze(m, osoba, nr):
        return
    p = Pokazane(osoba, nr, zl.prywatna, int(time.time()))
    _zapisz(m, p)  # przed pokazaniem: szybkie kliknięcie ma już do czego trafić
    try:
        jest = rozmowa.kanal.pokaz_kroki(m, nr, tekst, None if zl.prywatna else osoba, osoba, kroki)
    except Exception:
        _zmien(m, p, None)
        raise
    if not jest:
        _zmien(m, p, None)


def po_odpowiedzi(rozmowa: Rozmowa, zl: Zlecenie, odpowiedz: str | Odpowiedz, nr: str, tekst: str) -> None:
    """Odpowiedź `tekst` jest już w wątku jako `nr`. Reszta dzieje się obok i nigdy nie psuje gotowej odpowiedzi."""
    m = zl.miejsce
    if not zl.zlecajacy or not hasattr(rozmowa.kanal, "pokaz_kroki"):
        return
    pokaz = _skonczone(zl, odpowiedz) and wlaczone(m.kanal)
    pliki = tuple(odpowiedz.pliki) if isinstance(odpowiedz, Odpowiedz) else ()

    def obok() -> None:
        try:
            _schowaj(rozmowa, m, zl.zlecajacy)
        except Exception as e:  # noqa: BLE001 (stare przyciski i tak nic już nie zlecą)
            log.warning("stare propozycje kroków zostały w wątku: %s", type(e).__name__)
        if pokaz:
            try:
                _pokaz(rozmowa, zl, nr, tekst, pliki)
            except Exception as e:  # noqa: BLE001 (dodatek do gotowej odpowiedzi)
                log.warning("propozycje kroków się nie pokazały: %s", type(e).__name__)

    if pokaz or pokazane(m, zl.zlecajacy) is not None:
        rozmowa.uruchom(obok)


# --- kliknięcie -------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Klik:
    ok: bool  # praca ruszyła: przyciski znikają
    tekst: str = ""  # odpowiedź tylko dla osoby, która kliknęła
    zniknij: bool = False  # przyciski są nieaktualne, więc też znikają


def kliknij(rozmowa: Rozmowa, m: Miejsce, kto: str, czyje: str, nr: str, krok: str) -> Klik:
    """`kto` kliknął `krok` pod odpowiedzią `nr` dla osoby `czyje`. To zwykłe zlecenie w tym wątku, bez żadnej zgody."""
    from openkamil import kolejka
    from openkamil.przegladarka import zgoda_skrzynki

    if kto != czyje:
        return Klik(False, NIE_TWOJE)
    p = pokazane(m, kto)
    if p is None or p.nr != nr or not krok.strip() or time.time() - p.kiedy > WAZNE_S:
        return Klik(False, NIEAKTUALNE, zniknij=True)
    uzyte = replace(p, uzyte=True, wybrany=_odcisk(krok))
    if p.uzyte or not _zmien(m, p, uzyte):
        zajete = pokazane(m, kto)  # przy dwóch klikach naraz wygrany zapisał się przed chwilą
        inny = zajete is not None and zajete.wybrany not in ("", uzyte.wybrany)
        return Klik(False, INNY_KROK if inny else JUZ_BIORE)
    try:
        if (zrobione := zgoda_skrzynki.kliknieto(m, kto, krok)) is not None:  # przycisk programu: bez nowej pracy
            rozmowa._odpisz_krotko(m, zrobione)
            return Klik(True)
        _zapamietaj_klik(m, uzyte)  # przed zleceniem: praca może od razu zakładać stałe zadanie
        k = kolejka.aktywna()
        if k is not None and (id_ := k.w_watku(m, kto)) is not None:
            # Osoba zleciła tu już coś nowego: krok dołącza do tej pracy tak samo, jak dopisana wiadomość.
            if (odp := k.dopisz(id_, Zmiana(krok, slowa=""))) is not None:
                k.oznacz(id_, rozmowa, m, nr)
                if odp:  # przeszkoda (limit, konto AI): wtedy trzeba powiedzieć, czego dotyczy
                    cytat = k.jak_zlecajacy(id_, z_przekladem(f"„{krok}”", f"“{krok}”"))
                    rozmowa._odpisz_krotko(m, f"{cytat}: {odp}")
                return Klik(True)
        nota = z_przekladem(f"Biorę się za to: „{krok}”", f"I’m on it: “{krok}”")
        rozmowa.wznow(m, kto, nota, krok, p.prywatna, tekst_programu=True)
    except Exception:
        log.exception("następny krok z przycisku nie ruszył")
        _zmien(m, uzyte, p)
        return Klik(False, NIE_WYSZLO)
    return Klik(True)
