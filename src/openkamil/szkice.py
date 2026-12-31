"""Szkice działań i zgoda człowieka (PELNA_PRACA_PLAN.md, E1).

Narzędzie zapisujące (plik, mail, wpis w kalendarzu) nie robi nic w trakcie zlecenia. Zapisuje szkic: co, z jakimi
argumentami i jak to wygląda. Model dostaje odpowiedź „szkic N czeka na zgodę”. Warstwa rozmowy (Slack, aplikacja)
pokazuje kartę Zatwierdź / Odrzuć / Popraw i woła `zatwierdz` albo `odrzuc`.

Zasady:
- Bez kliknięcia nic się nie dzieje. Kliknąć może tylko osoba, która zleciła (albo właściciel konta, czyli ta sama
  osoba w aplikacji); klik kogoś innego nic nie zmienia.
- Wykonanie dokładnie raz: zmiana stanu z "czeka" na "zatwierdzony" to jeden UPDATE z warunkiem na stan, więc z dwóch
  kliknięć (także naraz, z dwóch miejsc) wygrywa jedno. Gdy proces padnie w trakcie wykonania, szkic zostaje
  "zatwierdzony" i nie wykona się drugi raz (lepiej nie wysłać niż wysłać dwa razy).
- Szkic ważny 7 dni; starszego nie da się zatwierdzić.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from threading import Lock

from sqlalchemy import delete, or_, select, update

from openkamil import siec
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.jezyk_okna import (
    Dwujezyczny,
    dwa,
    polacz,
    tytul_po_angielsku,
    w_wersji,
    wersja,
    wynik_po_angielsku,
    wzor_po_angielsku,
    z_bledu,
    z_przekladem,
)
from openkamil.pamiec import BladPamieci, Gdzie, NieWiadomo
from openkamil.rozmowa.model import Miejsce

log = logging.getLogger(__name__)

CZEKA, ZATWIERDZONY, ODRZUCONY, WYKONANY, BLAD = "czeka", "zatwierdzony", "odrzucony", "wykonany", "blad"
ZASTAPIONY = "zastapiony"  # człowiek poprawił treść i jest nowsza karta (zastapione.py)
WYGASL = "wygasl"  # nikt nie kliknął w ciągu WAZNOSC: nic się nie wykonało i już się nie wykona
BEZ_PRZYCISKOW = (WYKONANY, BLAD, ODRZUCONY, ZASTAPIONY, WYGASL)  # karta w komunikatorze pokazuje już tylko wynik
WAZNOSC = timedelta(days=7)
MAX_CZEKAJACYCH = 50  # na osobę; więcej to znak, że model produkuje szkice w pętli
MAX_PODGLAD = 12000  # człowiek zatwierdza to, co widzi; każdy kanał sam dzieli albo skraca długi podgląd do siebie
MAX_WYNIK = 2000
WYBOR = "_wybor"  # w argumentach: klucz przycisku klikniętego na karcie z wyborem (`Podglad.wybory`)
WYCOFANE = "wycofane: "  # w `uwaga` odrzuconego: kartę zdjęło narzędzie, nie klik człowieka; po tym powód
NA_SLOWA = "człowiek wycofał to w wiadomości"  # powód, za którym stoi decyzja człowieka
_DRUGA = "druga"  # w `_NA_KARCIE`: pola karty w drugim języku, tylko te, które się różnią; brak: nie znamy ich
_NA_KARCIE = "_na_karcie"  # „Komu” i „Gdzie” z podglądu, zapisane przy argumentach; do narzędzia nie wracają
_KRAG = "_krag"  # w argumentach: kto czyta rozmowę, w której karta powstała (`krag`); do narzędzia nie wraca


@dataclass(frozen=True)
class Podglad:
    """Jak szkic wygląda dla człowieka: tytuł karty, tekst i opcjonalnie plik do obejrzenia.

    `komu` i `dokad` to pola „Komu” i „Gdzie” na karcie. Podaje je narzędzie, bo tylko ono wie, kogo znalazło pod
    „mnie” albo „tutaj” i dokąd naprawdę pójdzie działanie. Puste: karta nic o tym nie mówi, zamiast zgadywać."""

    tytul: str
    tekst: str
    plik: str | None = None
    komu: str | None = None
    dokad: str | None = None
    calosc: str = ""  # pełna lista, gdy `tekst` jest skrótem: idzie do rozmowy jako plik obok karty
    dla_modelu: str = ""  # co Kamil ma wiedzieć o tym szkicu, np. kogo z listy na karcie nie ma i dlaczego
    # Przyciski zamiast jednego „Zatwierdź”: (klucz, napis). Ostatni jest najwęższy: obowiązuje, gdy człowiek zgodził
    # się tam, gdzie wyboru nie ma (mail, starsza aplikacja w telefonie). `odmowa`: napis zamiast „Odrzuć”.
    wybory: tuple[tuple[str, str], ...] = ()
    odmowa: str = ""
    # Tekst wzięty z zapisanej karty: jest tylko w jej języku, więc cała nowa karta też zostaje w tym jednym.
    jeden_jezyk: bool = False
    dopisek: str = ""  # zdanie programu pod treścią, przy przyciskach


def dopisz(podglad: Podglad, zdanie: str) -> Podglad:
    """Kolejne zdanie programu pod treścią karty."""
    return replace(podglad, dopisek=polacz(podglad.dopisek, zdanie, sep="\n") if podglad.dopisek else zdanie)


def w_obu(zbuduj: Callable[[bool], Podglad]) -> Podglad:
    """Jeden podgląd z dwóch: po polsku (`zbuduj(False)`) i po angielsku (`zbuduj(True)`)."""
    pl, en = zbuduj(False), zbuduj(True)

    def razem(a, b):  # noqa: ANN001, ANN202 (napis, None albo przyciski)
        if isinstance(a, tuple):
            return tuple((k, z_przekladem(n, m)) for (k, n), (_, m) in zip(a, b, strict=True))
        return z_przekladem(a, b) if a and isinstance(a, str) else a

    pola = ("tytul", "tekst", "komu", "dokad", "calosc", "wybory", "odmowa", "dopisek")
    return replace(pl, **{k: razem(getattr(pl, k), getattr(en, k)) for k in pola})


@dataclass(frozen=True)
class WidokSzkicu:
    id: int
    kto: str
    osoba: str
    narzedzie: str
    argumenty: dict
    tytul: str
    podglad: str
    plik: str | None
    stan: str
    kanal: str | None
    zespol: str | None
    rozmowa: str | None
    watek: str | None
    utworzono: datetime
    wynik: str | None
    rozstrzygnieto: datetime | None = None
    komu: str | None = None
    dokad: str | None = None
    wybory: tuple[tuple[str, str], ...] = ()  # przyciski karty z wyborem (`Podglad.wybory`)
    odmowa: str = ""
    uwaga: str | None = None  # przy odrzuconym: co człowiek chciał poprawić
    en: bool = False  # karta po angielsku: język osoby, która zlecała, ustalony przy tworzeniu szkicu
    dopisek: str = ""  # co program dopisał pod treścią czekającej karty; jest już w `podglad`
    wycofana: str = ""  # przy odrzuconym: dlaczego karta zniknęła bez kliknięcia (`wycofaj`)
    druga: dict | None = None  # ta sama karta w drugim języku (`w_jezyku`); None: zapisana tylko w jednym
    krag: dict | None = None  # kto czyta rozmowę, w której karta powstała (`krag`); None: stara karta, nie wiadomo

    @property
    def zdjal_program(self) -> bool:
        """Karta zniknęła, ale człowiek niczego nie odmówił: to samo wolno mu pokazać jeszcze raz."""
        return self.wycofana not in ("", NA_SLOWA)

    @property
    def odmowa_slowem(self) -> bool:
        """Karta z wyborem, na którą człowiek odpowiedział słowem: pokazuje to samo, co po kliknięciu jej odmowy."""
        return self.stan == ODRZUCONY and self.wycofana == NA_SLOWA and bool(self.wybory and self.odmowa)

    @property
    def gdzie(self) -> Gdzie:
        """Ta sama rozmowa, w której karta powstała, także po restarcie i długo po końcu zlecenia."""
        return z_kregu(self.osoba, self.zespol, self.krag)

    @property
    def miejsce(self) -> Miejsce | None:
        if not (self.kanal and self.rozmowa):
            return None  # okno aplikacji
        return Miejsce(self.kanal, (self.zespol or "").removeprefix(f"{self.kanal}:"), self.rozmowa, self.watek or "")

    @property
    def samo_dzialanie(self) -> str:
        """Podgląd bez dopisku programu: tyle przechodzi na wspólną kartę."""
        return self.podglad.removesuffix(self.dopisek).rstrip("\n") if self.dopisek else self.podglad


@dataclass(frozen=True)
class Rozstrzygniecie:
    """Wynik kliknięcia. `tekst` to gotowa wiadomość do wątku albo aplikacji."""

    ok: bool
    stan: str
    tekst: str
    szkic: WidokSzkicu | None = None
    dla_modelu: str = ""  # to samo ze wskazówkami dla modelu; puste, gdy nie różni się od `tekst`
    niepewne: bool = False  # nie udało się, ale mogło dojść do skutku: nie wolno powtórzyć bez sprawdzenia
    koniec: bool = False  # nie udało się z powodu, który zatrzyma też każde następne takie działanie
    chwilowe: bool = False  # na pewno nie doszło, ale za chwilę może się udać (np. brak internetu)
    brak: bool = False  # nic nie ruszyło, bo coś nie jest podłączone: karta dalej czeka i `tekst` mówi, co zrobić

    @property
    def tekst_dla_modelu(self) -> str:
        return self.dla_modelu or self.tekst


# Znaki, które odwracają kolejność liter na ekranie: karta z nimi pokazałaby co innego, niż wyjdzie.
_KIERUNEK = re.compile("[\u202a-\u202e\u2066-\u2069]")


def _bez_kierunku(tekst: str | None, en: bool) -> str:
    """Podgląd w języku karty, bez znaków odwracających kolejność liter."""
    return _KIERUNEK.sub(wersja(dwa("[ukryty znak]"), en), wersja(tekst, en) or "").strip()


def _teraz() -> datetime:
    return datetime.now(UTC)


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)  # SQLite oddaje daty bez strefy


def krag(gdzie: Gdzie) -> dict | None:
    """Kto czyta tę rozmowę, do zapisania przy karcie. Pusty: kanał otwarty dla zespołu. None: nie wiadomo."""
    if gdzie.nieznane:
        return None
    k: dict = {"prywatna": True} if gdzie.prywatna else {}
    if gdzie.widzowie is not None:
        k["widzowie"] = list(gdzie.widzowie)
    return k | ({"zewnetrzna": True} if gdzie.zewnetrzna else {})


def z_kregu(osoba: str, zespol: str | None, k: dict | None) -> Gdzie:
    """Rozmowa z zapisu. Bez zapisu nikt nie zgaduje, że była otwarta; w oknie aplikacji zawsze czyta jedna osoba."""
    if k is None:
        return Gdzie(osoba, zespol, nieznane=zespol is not None)
    widzowie = k.get("widzowie")
    return Gdzie(
        osoba,
        zespol,
        prywatna=bool(k.get("prywatna")),
        widzowie=tuple(widzowie) if widzowie is not None else None,
        zewnetrzna=bool(k.get("zewnetrzna")),
    )


_PASEK = "_pasek"


def _z_dopiskiem(tekst: str, dopisek: str) -> str:
    """Najpierw to, na co człowiek się zgadza, a pod spodem słowo programu."""
    return f"{tekst}\n\n{dopisek}".lstrip("\n") if dopisek else tekst


def _widok(s: Szkic) -> WidokSzkicu:
    argumenty = json.loads(s.argumenty)
    na_karcie = argumenty.pop(_NA_KARCIE, None) or {}
    argumenty.pop(_PASEK, None)  # zapis paska z wątku: to nie argument działania
    czytaja = argumenty.pop(_KRAG, None)
    dopisek = (na_karcie.get("dopisek") or "") if s.stan == CZEKA else ""
    wycofana = (s.uwaga or "").removeprefix(WYCOFANE) if (s.uwaga or "").startswith(WYCOFANE) else ""
    return WidokSzkicu(
        s.id,
        s.kto,
        s.osoba,
        s.narzedzie,
        argumenty,
        s.tytul,
        _z_dopiskiem(s.podglad, dopisek),
        s.plik,
        s.stan,
        s.kanal,
        s.zespol,
        s.rozmowa,
        s.watek,
        _utc(s.utworzono),
        s.wynik,
        _utc(s.rozstrzygnieto) if s.rozstrzygnieto else None,
        na_karcie.get("komu"),
        na_karcie.get("dokad"),
        tuple((k, n) for k, n in na_karcie.get("wybory") or ()),
        na_karcie.get("odmowa") or "",
        None if wycofana else s.uwaga,
        bool(na_karcie.get("en")),
        dopisek,
        wycofana,
        na_karcie.get(_DRUGA),
        czytaja,
    )


def _tytul(podglad: Podglad, en: bool) -> str:
    t = podglad.tytul
    return wersja(t, en) if isinstance(t, Dwujezyczny) or not en else tytul_po_angielsku(t)


def _tekst(podglad: Podglad, en: bool) -> str:
    """Podgląd w jednym języku, nie dłuższy niż karta."""
    tekst = _bez_kierunku(podglad.tekst, en)
    if len(tekst) <= MAX_PODGLAD:
        return tekst
    skrot = wersja(dwa("(…podgląd skrócony: {} z {} znaków)", MAX_PODGLAD, len(tekst)), en)
    return f"{tekst[:MAX_PODGLAD].rstrip()}\n{skrot}"


def _przycisk(nazwa: str, en: bool) -> str:
    """Napis przycisku: cały po angielsku albo bez zmian, nigdy pół na pół."""
    return wersja(nazwa, en) if isinstance(nazwa, Dwujezyczny) or not en else wzor_po_angielsku(nazwa)


def _w_drugim(podglad: Podglad, argumenty: dict, en: bool) -> dict:
    """Pola karty w języku `en`, które różnią się od zapisanych na niej."""
    komu, dokad = podglad.komu, podglad.dokad
    if isinstance(poz := argumenty.get("_pozycje"), list):  # seria: komu i gdzie mówi każda pozycja (zgoda.opis)
        komu, dokad = (
            polacz(*dict.fromkeys(v_ for x in poz if (v_ := x.get(k))), sep=", ") or v
            for k, v in (("komu", komu), ("dokad", dokad))
        )
    pola = {
        "tytul": (_tytul(podglad, not en), _tytul(podglad, en)),
        "podglad": (_tekst(podglad, not en), _tekst(podglad, en)),
        "komu": (wersja(komu, not en), wersja(komu, en)),
        "dokad": (wersja(dokad, not en), wersja(dokad, en)),
        "wybory": tuple([[k, _przycisk(n, e)] for k, n in podglad.wybory] for e in (not en, en)),
        "odmowa": (_przycisk(podglad.odmowa, not en), _przycisk(podglad.odmowa, en)),
        "dopisek": (wersja(podglad.dopisek, not en), wersja(podglad.dopisek, en)),
    }
    # Zwykłe napisy: zapis karty wybiera wersję każdego tekstu, który zna dwie, a ta ma zostać tą drugą.
    return json.loads(json.dumps({k: nowe for k, (stare, nowe) in pola.items() if nowe != stare}))


def _wynik_w(wynik: str, en: bool) -> str | None:
    """Zapisany wynik narzędzia, które mówi tylko po polsku, w języku `en`. None: w tym języku go nie znamy."""
    po_en = wynik_po_angielsku(wynik)
    return None if po_en == wynik else po_en if en else wynik


def w_jezyku(sz: WidokSzkicu, en: bool | None) -> WidokSzkicu:
    """Cała karta w języku okna (`en`), a gdy nie znamy jej w tym języku, cała w swoim. Nigdy pół na pół."""
    if en is None or en == sz.en or sz.druga is None:
        return sz
    wynik = sz.druga.get("wynik")
    if wynik is None and sz.wynik:
        wynik = _wynik_w(sz.wynik, en) if sz.stan == WYKONANY else None
        if wynik is None:
            return sz
    d = sz.druga
    tekst, dopisek = d.get("podglad", sz.samo_dzialanie), d.get("dopisek", sz.dopisek) if sz.dopisek else ""
    return replace(
        sz,
        en=en,
        tytul=d.get("tytul", sz.tytul),
        podglad=_z_dopiskiem(tekst, dopisek),
        dopisek=dopisek,
        komu=d.get("komu", sz.komu),
        dokad=d.get("dokad", sz.dokad),
        wybory=tuple((k, n) for k, n in d.get("wybory", sz.wybory)),
        odmowa=d.get("odmowa", sz.odmowa),
        wynik=wynik,
        druga=None,
    )


def zapisz(
    gdzie: Gdzie,
    kto: str,
    narzedzie: str,
    argumenty: dict,
    podglad: Podglad,
    miejsce: Miejsce | None = None,
    *,
    en: bool = False,
) -> WidokSzkicu:
    """Nowy szkic w stanie "czeka". Woła go serwer narzędzi, nie warstwa rozmowy. `en`: zlecający pisze po angielsku."""
    pola = ("komu", "dokad", "wybory", "odmowa", "dopisek")
    na_karcie = {k: v for k in pola if (v := getattr(podglad, k))} | ({"en": True} if en else {})
    if not podglad.jeden_jezyk:
        na_karcie[_DRUGA] = _w_drugim(podglad, argumenty, not en)
    if na_karcie:
        argumenty = {**argumenty, _NA_KARCIE: na_karcie}
    argumenty = w_wersji(argumenty, en)
    if gdzie.zespol is not None and (k := krag(gdzie)) is not None:
        argumenty[_KRAG] = k
    with sesja() as s:
        ile = len(s.scalars(select(Szkic.id).where(Szkic.kto == kto, Szkic.stan == CZEKA)).all())
        if ile >= MAX_CZEKAJACYCH:
            raise BladPamieci(
                f"na zgodę czeka już {ile} szkiców tej osoby; poproś o rozstrzygnięcie zamiast tworzyć kolejne. Ich spis daje "
                "karta_wycofaj bez pól"
            )
        sz = Szkic(
            kto=kto,
            osoba=gdzie.osoba,
            zespol=gdzie.zespol,
            autor=gdzie.autor,
            narzedzie=narzedzie,
            argumenty=json.dumps(argumenty, ensure_ascii=False),
            tytul=(wersja(podglad.tytul, en) or narzedzie).strip()[:200],
            podglad=_tekst(podglad, en),
            plik=podglad.plik,
            stan=CZEKA,
            kanal=miejsce.kanal if miejsce else None,
            rozmowa=miejsce.rozmowa if miejsce else None,
            watek=miejsce.watek if miejsce else None,
            utworzono=_teraz(),
        )
        s.add(sz)
        s.flush()
        return _widok(sz)


def przenies(id_: int, rozmowa: str) -> None:
    """Ta sama rozmowa pod innym numerem: karta stoi w rozmowie, którą zadanie znało tylko po numerze osoby."""
    with sesja() as s:
        s.execute(update(Szkic).where(Szkic.id == id_).values(rozmowa=rozmowa))


def szkic(id_: int) -> WidokSzkicu | None:
    with sesja() as s:
        sz = s.get(Szkic, id_)
        return _widok(sz) if sz else None


POPRZEDNIE = "_poprzednie_karty"  # w argumentach szkicu: numery kart, które ta zastąpiła
MAX_POPRZEDNICH = 200


def zastap(stare: list[int], argumenty: dict, podglad: Podglad) -> WidokSzkicu | None:
    """Jedna karta zamiast kilku czekających: nowy szkic powstaje, a `stare` znikają w tej samej transakcji. None, gdy
    którykolwiek jest już rozstrzygnięty (wtedy nic się nie zmienia). Jej treść pochodzi z zapisanych kart, więc jest
    tylko w ich języku."""
    with sesja() as s:
        wzor = s.get(Szkic, stare[-1])
        ile = len(s.scalars(select(Szkic.id).where(Szkic.id.in_(stare), Szkic.stan == CZEKA)).all())
        if wzor is None or ile != len(stare):
            return None
        en = bool((json.loads(wzor.argumenty).get(_NA_KARCIE) or {}).get("en"))  # język karty zostaje ten sam
        na_karcie = {k: v for k in ("wybory", "odmowa", "dopisek") if (v := getattr(podglad, k))} | (
            {"en": True} if en else {}
        )
        if na_karcie:
            argumenty = w_wersji({**argumenty, _NA_KARCIE: na_karcie}, en)
        karty = [(i, w) for i in stare if (w := s.get(Szkic, i)) is not None]
        dawne = sorted({j for i, w in karty for j in (i, *json.loads(w.argumenty).get(POPRZEDNIE, ()))})
        argumenty = {**argumenty, POPRZEDNIE: dawne[-MAX_POPRZEDNICH:]}
        if (k := json.loads(wzor.argumenty).get(_KRAG)) is not None:
            argumenty[_KRAG] = k
        nowy = Szkic(
            **{
                k: getattr(wzor, k)
                for k in ("kto", "osoba", "zespol", "autor", "narzedzie", "kanal", "rozmowa", "watek")
            },
            argumenty=json.dumps(argumenty, ensure_ascii=False),
            tytul=wersja(podglad.tytul, en).strip()[:200],
            podglad=_bez_kierunku(podglad.tekst, en)[:MAX_PODGLAD],
            plik=podglad.plik,
            stan=CZEKA,
            utworzono=_teraz(),
        )
        s.add(nowy)
        s.flush()  # najpierw nowy numer: SQLite nie użyje ponownie numeru usuniętej karty
        r = s.execute(
            delete(Szkic).where(Szkic.id.in_(stare), Szkic.stan == CZEKA).execution_options(synchronize_session=False)
        )
        if r.rowcount != len(stare):  # ktoś kliknął w tej chwili: jego karta wygrywa
            s.rollback()
            return None
        return _widok(nowy)


def usun_czekajacy(id_: int) -> bool:
    """Szkic, którego człowiek jeszcze nie widział, a który nie może powstać (np. dwa pliki pod jedną nazwą) albo ma
    już nowszą wersję. False: był już rozstrzygnięty."""
    with sesja() as s:
        return bool(s.execute(delete(Szkic).where(Szkic.id == id_, Szkic.stan == CZEKA)).rowcount)


def zapomnij_nieudany(id_: int) -> bool:
    """Szkic programu, z którego na pewno nic nie wyszło, a program zaraz spróbuje jeszcze raz z nowym."""
    with sesja() as s:
        return bool(s.execute(delete(Szkic).where(Szkic.id == id_, Szkic.stan == BLAD)).rowcount)


def klikniety(sz: WidokSzkicu) -> str:
    """Napis na przycisku, którym człowiek rozstrzygnął kartę."""
    if sz.stan == ODRZUCONY:
        return sz.odmowa or "Odrzuć"
    return dict(sz.wybory or ()).get(str(sz.argumenty.get(WYBOR)), "Zatwierdź")


_uzupelnianie = Lock()  # dziennik wykonania i zapis paska mogą trafić w tę samą chwilę: żaden nie nadpisze drugiego


def uzupelnij(id_: int, pola: dict) -> None:
    """Dopisuje pola programu do argumentów szkicu (droga powrotu, dziennik wykonanych kroków)."""
    with _uzupelnianie, sesja() as s:
        sz = s.get(Szkic, id_)
        if sz is not None:
            sz.argumenty = json.dumps({**json.loads(sz.argumenty), **pola}, ensure_ascii=False)


def na_karcie(id_: int, pola: dict) -> None:
    """Dopisuje to, co program pokazuje na czekającej karcie (przyciski, dopisek), w jej języku."""
    with sesja() as s:
        sz = s.get(Szkic, id_)
        if sz is not None and sz.stan == CZEKA:
            a = json.loads(sz.argumenty)
            stare = a.get(_NA_KARCIE) or {}
            en = bool(stare.get("en"))
            a[_NA_KARCIE] = {**stare, **w_wersji(pola, en)}
            if (druga := stare.get(_DRUGA)) is not None:
                a[_NA_KARCIE][_DRUGA] = {**druga, **w_wersji(pola, not en)}
            sz.argumenty = json.dumps(a, ensure_ascii=False)


def _drugi_wynik(id_: int, wynik: str) -> None:
    with _uzupelnianie, sesja() as s:
        sz = s.get(Szkic, id_)
        if sz is not None:
            a = json.loads(sz.argumenty)
            a[_NA_KARCIE][_DRUGA]["wynik"] = wynik
            sz.argumenty = json.dumps(a, ensure_ascii=False)


def zrobione(osoba: str, narzedzie: str, ile: int = 30, od: datetime | None = None) -> list[WidokSzkicu]:
    """Ostatnie zatwierdzone działania tego narzędzia u tej osoby, także przerwane w połowie, najnowsze pierwsze."""
    with sesja() as s:
        q = (
            select(Szkic)
            .where(Szkic.osoba == osoba, Szkic.narzedzie == narzedzie, Szkic.stan.in_((WYKONANY, ZATWIERDZONY, BLAD)))
            .order_by(Szkic.id.desc())
            .limit(ile)
        )
        if od is not None:
            q = q.where(Szkic.utworzono > od)
        return [_widok(x) for x in s.scalars(q)]


def czekajace(kto: str) -> list[WidokSzkicu]:
    """Szkice czekające na zgodę tej osoby (zleciła je albo jest właścicielem konta), najstarsze pierwsze."""
    granica = _teraz() - WAZNOSC
    with sesja() as s:
        q = (
            select(Szkic)
            .where(or_(Szkic.kto == kto, Szkic.osoba == kto), Szkic.stan == CZEKA, Szkic.utworzono > granica)
            .order_by(Szkic.id)
        )
        return [_widok(x) for x in s.scalars(q)]


def ostatni_w_watku(kto: str, miejsce: Miejsce, od: datetime) -> WidokSzkicu | None:
    """Najnowsza karta tej osoby w tym wątku, także już rozstrzygnięta: na nią odpowiada, gdy pisze „nie, zawsze pytaj”."""
    with sesja() as s:
        q = (
            select(Szkic)
            .where(
                Szkic.kto == kto,
                Szkic.kanal == miejsce.kanal,
                Szkic.rozmowa == miejsce.rozmowa,
                Szkic.watek == miejsce.watek,
                Szkic.utworzono > od,
            )
            .order_by(Szkic.id.desc())
            .limit(1)
        )
        x = s.scalars(q).first()
        return _widok(x) if x is not None else None


def czekajace_argumenty(narzedzie: str) -> list[dict]:
    """Argumenty wszystkich działań tego narzędzia, które czekają na zgodę, czyjekolwiek są."""
    with sesja() as s:
        q = select(Szkic.argumenty).where(
            Szkic.narzedzie == narzedzie, Szkic.stan == CZEKA, Szkic.utworzono > _teraz() - WAZNOSC
        )
        return _pojedyncze([json.loads(x) for x in s.scalars(q)])


def _pojedyncze(lista: list[dict]) -> list[dict]:
    return [y for a in lista for y in ([x["argumenty"] for x in a["_pozycje"]] if "_pozycje" in a else [a])]


def wykonane(kto: str, narzedzie: str, ile: int = 500) -> list[dict]:
    """Argumenty ostatnich działań tego narzędzia, które ta osoba zleciła i które się wykonały."""
    with sesja() as s:
        q = (
            select(Szkic.argumenty)
            .where(Szkic.kto == kto, Szkic.narzedzie == narzedzie, Szkic.stan == WYKONANY)
            .order_by(Szkic.id.desc())
            .limit(ile)
        )
        return _pojedyncze([json.loads(x) for x in s.scalars(q)])


def _rozstrzygnij(id_: int, kto: str, nowy: str, uwaga: str | None = None) -> tuple[bool, WidokSzkicu | None]:
    """Jedna atomowa zmiana "czeka" -> `nowy`, tylko dla uprawnionej osoby i ważnego szkicu."""
    with sesja() as s:
        r = s.execute(
            update(Szkic)
            .where(
                Szkic.id == id_,
                Szkic.stan == CZEKA,
                or_(Szkic.kto == kto, Szkic.osoba == kto),
                Szkic.utworzono > _teraz() - WAZNOSC,
            )
            .values(stan=nowy, rozstrzygnal=kto, rozstrzygnieto=_teraz(), uwaga=uwaga)
            .execution_options(synchronize_session=False)
        )
        wygral = r.rowcount == 1
    return wygral, szkic(id_)


def _wlasciciel(sz: WidokSzkicu) -> bool:
    from openkamil import zgody

    return zgody._jest_wlascicielem(sz.kto)  # noqa: SLF001


def _oddaj(id_: int) -> bool:
    """„zatwierdzony” -> „czeka”: działanie na pewno się nie zaczęło, więc tę samą kartę można kliknąć jeszcze raz."""
    with sesja() as s:
        r = s.execute(
            update(Szkic)
            .where(Szkic.id == id_, Szkic.stan == ZATWIERDZONY)
            .values(stan=CZEKA, rozstrzygnal=None, rozstrzygnieto=None, uwaga=None)
            .execution_options(synchronize_session=False)
        )
        return r.rowcount == 1


NIE_MA = (
    "Nie mam już tego szkicu, więc teraz nic nie zrobiłem. Napisz w rozmowie, co ma być zrobione, a przygotuję nowy."
)


def nie_ma(id_: int | None, kto: str) -> str:
    """Odpowiedź na klik w karcie, której już nie ma. Gdy jej rzeczy przeszły na nowszą, wspólną kartę, mówi na którą."""
    if id_ is None:
        return NIE_MA
    with sesja() as s:
        q = (
            select(Szkic)
            .where(Szkic.id > id_, or_(Szkic.kto == kto, Szkic.osoba == kto))
            .where(Szkic.argumenty.contains(f'"{POPRZEDNIE}"'))
            .order_by(Szkic.id.desc())
            .limit(MAX_POPRZEDNICH)
        )
        nowsza = next((_widok(w) for w in s.scalars(q) if id_ in json.loads(w.argumenty).get(POPRZEDNIE, ())), None)
    if nowsza is None:
        return NIE_MA
    if nowsza.stan == ZASTAPIONY:
        from openkamil import zastapione

        return zastapione.po_kliknieciu(nowsza).tekst
    tytul = z_przekladem(nowsza.tytul, tytul_po_angielsku(nowsza.tytul))
    if nowsza.stan == CZEKA:
        return dwa(
            "To jest teraz na nowszej karcie „{}”, dalej w rozmowach z Kamilem. Kliknij tam: ta starsza już nic nie robi.",
            tytul,
        )
    return dwa("To było na nowszej karcie „{}” i jest już rozstrzygnięte. Teraz nic nie zrobiłem.", tytul)


def _dlaczego_nie(sz: WidokSzkicu | None, kto: str, id_: int | None = None) -> Rozstrzygniecie:
    from openkamil import dwa_teksty, zastapione

    if sz is None or not sz.kto:  # bez osoby: pusty wiersz po „Usuń moje dane” (dane_osoby)
        return Rozstrzygniecie(False, "brak", nie_ma(id_, kto))
    if kto not in (sz.kto, sz.osoba):
        return Rozstrzygniecie(False, sz.stan, "Ten szkic może zatwierdzić tylko osoba, która go zleciła.", sz)
    if sz.stan == CZEKA:  # uprawniony, czeka, a mimo to bez zmiany: minęła ważność
        wygas(sz.id)
        sz = szkic(sz.id) or sz
    if sz.stan in (CZEKA, WYGASL):
        return Rozstrzygniecie(False, sz.stan, dwa_teksty.wygasl(sz), sz)
    if sz.stan == ZASTAPIONY:
        return zastapione.po_kliknieciu(sz)
    if sz.stan == BLAD:
        return Rozstrzygniecie(False, sz.stan, dwa_teksty.juz_nieudany(sz), sz)
    opis = {
        ZATWIERDZONY: "jest już zatwierdzony i właśnie się wykonuje",
        WYKONANY: "jest już wykonany",
        ODRZUCONY: "został wycofany" if sz.wycofana else "został odrzucony",
    }.get(sz.stan, sz.stan)
    return Rozstrzygniecie(False, sz.stan, f"Nic nie zrobiłem: ten szkic {opis}.", sz)


# Kto czeka na rozstrzygnięcie karty (pasek postępu w wątku). W pamięci, a po restarcie z zapisu przy szkicu.
_czekaja: dict[int, list[Callable[[], None]]] = {}


def przy_rozstrzygnieciu(id_: int, f: Callable[[], None]) -> None:
    _czekaja.setdefault(id_, []).append(f)


def zapamietaj_pasek(id_: int, dane: dict) -> None:
    """Co trzeba, żeby po restarcie poprawić pasek nad kartą. Leży przy szkicu, więc znika razem z nim."""
    uzupelnij(id_, {_PASEK: dane})


def pasek(id_: int) -> dict | None:
    with sesja() as s:
        sz = s.get(Szkic, id_)
        return json.loads(sz.argumenty).get(_PASEK) if sz else None


def _pliki_ze_strony(id_: int) -> None:
    """Kopie plików, które czekały na stronie razem z kartą (przegladarka/dolaczone.py)."""
    from openkamil.przegladarka import dolaczone

    try:
        sz = szkic(id_)
        if sz is not None and sz.narzedzie == dolaczone.NARZEDZIE:
            dolaczone.po_karcie(
                _pojedyncze([sz.argumenty]), wykonana=sz.stan == WYKONANY, zamknieta=sz.stan in (ODRZUCONY, WYGASL)
            )
    except Exception:
        log.exception("pliki ze strony po karcie %s", id_)


def po_rozstrzygnieciu(id_: int) -> None:
    """Pasek nad rozstrzygniętą kartą mówi, co się stało."""
    _pliki_ze_strony(id_)
    sluchacze = _czekaja.pop(id_, [])
    if not sluchacze:  # po restarcie aplikacji
        from openkamil.rozmowa.obsluga import odtworz_pasek  # tu: obsluga importuje ten moduł

        sluchacze = [lambda: odtworz_pasek(id_)]
    for f in sluchacze:
        try:
            f()
        except Exception:
            log.exception("po karcie szkicu %s", id_)


def wygas(id_: int | None = None, *, pokaz: bool = True) -> list[WidokSzkicu]:
    """Karty (albo ta jedna), które czekały dłużej niż WAZNOSC, przechodzą w stan WYGASL, a pasek i karta w
    komunikatorze od razu o tym mówią. Zwraca te, które przeszły teraz. `pokaz=False`: karty i paski poprawi kolejka,
    po kolei i dopiero gdy komunikator działa, bo po długiej przerwie może ich być naraz bardzo dużo."""
    from openkamil import narzedzia  # tu, nie na górze: narzędzia importują ten moduł

    q = select(Szkic.id).where(Szkic.stan == CZEKA, Szkic.utworzono <= _teraz() - WAZNOSC)
    if id_ is not None:
        q = q.where(Szkic.id == id_)
    with sesja() as s:
        stare = list(s.scalars(q.order_by(Szkic.id)))
    wygasle = []
    for i in stare:
        with sesja() as s:
            r = s.execute(
                update(Szkic)
                .where(Szkic.id == i, Szkic.stan == CZEKA)
                .values(stan=WYGASL, rozstrzygnieto=_teraz())
                .execution_options(synchronize_session=False)
            )
            moja = r.rowcount == 1
        if moja and pokaz:
            po_rozstrzygnieciu(i)
            narzedzia.pokaz_wynik_na_karcie(i, "")
        if moja:
            wygasle.append(szkic(i))
    return [x for x in wygasle if x is not None]


def _wroc_do_zadania(sz: WidokSzkicu | None) -> None:
    """Karta była krokiem do wyniku: Kamil dostaje zadanie z powrotem (po_zgodzie.py)."""
    from openkamil import po_zgodzie, uczenie_sposob

    try:
        if sz is not None and not po_zgodzie.wroc(sz):
            uczenie_sposob.po_karcie(sz)
    except Exception:
        log.exception("dalszy ciąg zadania po karcie %s", sz.id if sz else None)


def zatwierdz(
    id_: int,
    kto: str,
    uwaga: str | None = None,
    *,
    wroc: bool = True,
    stoi: Callable[[], bool] | None = None,
    wybor: str | None = None,
) -> Rozstrzygniecie:
    """Klik „Zatwierdź” (albo zgoda wprost w wiadomości tej osoby; `uwaga` mówi wtedy, jakimi słowami). Wykonuje
    działanie dokładnie raz; drugi klik, klik innej osoby i wygasły szkic nic nie robią. `wroc=False`: zatwierdza samo
    zlecenie w toku i od razu dostaje wynik, więc zadania nie trzeba wznawiać. `stoi`: pytane przed każdą następną
    pozycją karty, czy człowiek w trakcie coś dopisał; wtedy reszta nie rusza. `wybor`: klucz klikniętego przycisku
    z `wybory`; nieznany albo pusty znaczy najwęższy."""
    wygral, sz = _rozstrzygnij(id_, kto, ZATWIERDZONY, (uwaga or "").strip()[:2000] or None)
    if not wygral or sz is None:
        return _dlaczego_nie(sz, kto, id_)
    if sz.wybory:
        klucze = [k for k, _ in sz.wybory]
        uzupelnij(id_, {WYBOR: wybor if wybor in klucze else klucze[-1]})
        sz = szkic(id_) or sz
    # tu: one importują szkice
    from openkamil import (
        czego_brakuje,
        dwa_teksty,
        karta_prosby,
        karta_zbiorcza,
        narzedzia,
        wysylka_pozniej,
        zakres_karta,
    )

    drugi = None  # wynik w drugim języku karty, gdy go znamy
    inna = w_jezyku(sz, not sz.en)

    def w_drugim(powod: Callable[[WidokSzkicu], str]) -> str | None:
        return dwa_teksty.porazka(inna, powod(inna)) if inna is not sz else None

    pelny = None  # tekst dla modelu, gdy na karcie ma stać co innego
    niepewne = koniec = chwilowe = False
    try:
        wynik, stan = narzedzia.wykonaj_zatwierdzone(sz, wroc, stoi), WYKONANY
        if isinstance(wynik, Dwujezyczny):
            drugi = wersja(wynik, not sz.en)
        wynik = wersja(wynik, sz.en)
        pelny = (szkic(id_) or sz).argumenty.get(dwa_teksty.DLA_MODELU)  # część pozycji karty się nie udała
    except NieWiadomo as e:
        powod = lambda k, e=e: f"{dwa_teksty.niepewny(k, e)} {dwa_teksty.co_dalej(k, wroc)}"  # noqa: E731
        wynik, drugi = dwa_teksty.porazka(sz, powod(sz)), w_drugim(powod)
        stan, niepewne = BLAD, True
        pelny = e.dla_modelu or f"{e} {dwa_teksty.SPRAWDZ}"
    except BladPamieci as e:
        # Czegoś nie podłączono i nic nie ruszyło: po podłączeniu wystarczy kliknąć tę samą kartę. Bez `wroc` zatwierdza
        # samo zlecenie w toku, więc powód czyta model.
        if wroc and (czeka := czego_brakuje.karta_czeka(e, _wlasciciel(sz))) is not None and _oddaj(id_):
            return Rozstrzygniecie(False, CZEKA, wersja(czeka, sz.en), szkic(id_), brak=True)
        zdanie = z_bledu(e)
        wynik, stan = dwa_teksty.porazka(sz, wersja(zdanie, sz.en)), BLAD
        if zdanie.en != str(zdanie):
            drugi = w_drugim(lambda k: wersja(zdanie, k.en))
        pelny = f"Nie udało się: {e.dla_modelu}" if e.dla_modelu else None
        koniec, chwilowe = isinstance(e, karta_zbiorcza.WszystkieTakSamo), siec.chwilowe(e)
    except Exception as e:
        log.exception("szkic %s (%s)", sz.id, sz.narzedzie)
        if siec.bez_sieci(e):
            wynik, stan, chwilowe = dwa_teksty.porazka(sz, dwa_teksty.bez_sieci(sz)), BLAD, True
            drugi = w_drugim(dwa_teksty.bez_sieci)
        else:
            powod = lambda k: f"{dwa_teksty.nieznany_blad(k)} {dwa_teksty.co_dalej(k, wroc)}"  # noqa: E731
            wynik, drugi = dwa_teksty.porazka(sz, powod(sz)), w_drugim(powod)
            stan, pelny, niepewne = BLAD, narzedzia.blad_programu(e), True
    pelny = (pelny or wynik or "gotowe")[:MAX_WYNIK]
    wynik = dwa_teksty.bez_wskazowek(wynik or "gotowe", narzedzia.nazwy())[:MAX_WYNIK]
    wynik = wynik or ("gotowe" if stan == WYKONANY else "Nie udało się.")
    if na_stale := polacz(zakres_karta.po_kliknieciu(sz), karta_prosby.po_kliknieciu(sz)):
        if inna is not sz:
            pierwsza = "" if wynik == "gotowe" else drugi or _wynik_w(wynik, inna.en)
            na_stale_w = wersja(na_stale, inna.en)
            drugi = None if pierwsza is None else f"{pierwsza[: MAX_WYNIK - len(na_stale_w) - 1]}\n{na_stale_w}".strip()
        na_stale = wersja(na_stale, sz.en)
        miejsce = MAX_WYNIK - len(na_stale) - 1
        zrobione_ = "" if wynik == "gotowe" else (wynik_po_angielsku(wynik) if sz.en else wynik)[:miejsce]
        wynik = f"{zrobione_}\n{na_stale}".strip()
        pelny = f"{pelny[:miejsce]}\n{na_stale}"
    dopisek = {dwa_teksty.DLA_MODELU: pelny} if pelny != wynik else {}
    if niepewne:
        dopisek[karta_zbiorcza.NIEPEWNY] = True
    if dopisek:
        uzupelnij(id_, dopisek)
    if drugi and sz.druga is not None:
        drugi = dwa_teksty.bez_wskazowek(drugi, narzedzia.nazwy())[:MAX_WYNIK]
        _drugi_wynik(id_, drugi)
    with sesja() as s:
        s.execute(
            update(Szkic)
            .where(Szkic.id == id_, Szkic.stan == ZATWIERDZONY)
            .values(stan=stan, wynik=wynik)
            .execution_options(synchronize_session=False)
        )
    po_rozstrzygnieciu(id_)
    sz = szkic(id_)
    tytul = z_przekladem(sz.tytul, tytul_po_angielsku(sz.tytul))
    glowa = polacz(dwa("Zrobione:"), " ", tytul, ". ") if stan == WYKONANY else polacz(tytul, ": ")
    if sz.tytul.endswith("?"):  # tytuł jest pytaniem, na które człowiek właśnie odpowiedział
        glowa = polacz(dwa("Zrobione."), " ") if stan == WYKONANY else polacz(tytul, " ")
    if wysylka_pozniej.ODLOZONE in sz.argumenty:  # zgoda jest, ale wyjdzie dopiero o porze
        glowa = polacz(karta_zbiorcza.tytul({"tytul": sz.tytul}, True), ". ")
    if sz.wybory and sz.odmowa and stan == WYKONANY:
        glowa = f"{klikniety(sz)}. "
    if wroc:
        _wroc_do_zadania(sz)
    dla_modelu = glowa + pelny if pelny != wynik else ""
    tekst = wersja(glowa, sz.en) + (wynik_po_angielsku(wynik) if sz.en else wynik)
    return Rozstrzygniecie(stan == WYKONANY, stan, tekst, sz, dla_modelu, niepewne, koniec, chwilowe)


def po_restarcie() -> list[WidokSzkicu]:
    """Karty, których wykonanie przerwało zamknięcie aplikacji: dostają uczciwy wynik (co poszło, co nie, czego nie
    wiadomo) zamiast wiecznego „wykonuję”. Karty, które wygasły przy zamkniętej aplikacji, przestają mówić, że czekają.
    Wołane raz, przy starcie, zanim ktokolwiek może kliknąć."""
    from openkamil import dwa_teksty, karta_zbiorcza, zastapione

    zastapione.po_restarcie()
    with sesja() as s:
        karty = [_widok(x) for x in s.scalars(select(Szkic).where(Szkic.stan == ZATWIERDZONY).order_by(Szkic.id))]
    for sz in karty:
        wynik, pelny = karta_zbiorcza.po_awarii(sz)
        uzupelnij(sz.id, {dwa_teksty.DLA_MODELU: pelny[:MAX_WYNIK]})
        with sesja() as s:
            s.execute(
                update(Szkic)
                .where(Szkic.id == sz.id, Szkic.stan == ZATWIERDZONY)
                .values(stan=BLAD, wynik=wynik[:MAX_WYNIK])
                .execution_options(synchronize_session=False)
            )
        log.info("szkic %s przerwany w trakcie wykonania", sz.id)
    return [x for sz in karty if (x := szkic(sz.id)) is not None] + wygas(pokaz=False)


def wycofaj(id_: int, kto: str, powod: str) -> bool:
    """Karta, której człowiek jeszcze nie kliknął, znika bez kliknięcia: treść zdążyła się zmienić, zadanie jest usunięte
    albo człowiek napisał, że jej nie chce (`NA_SLOWA`). Zadania to nie wznawia i nikomu nie odmawia
    (`narzedzia.po_odrzuceniu`)."""
    wygral, sz = _rozstrzygnij(id_, kto, ODRZUCONY, WYCOFANE + powod)
    if not wygral or sz is None:
        return False
    po_rozstrzygnieciu(id_)
    return True


def odmow_slowem(id_: int, kto: str) -> bool:
    """„Nie” napisane zamiast kliknięcia: karta znika jak przy `wycofaj`, a kto czeka na odpowiedź, dostaje odmowę.
    Zadania nie wznawia, bo wiadomość z odmową sama jest już nowym zleceniem."""
    from openkamil import narzedzia  # tu, nie na górze: narzedzia importują ten moduł

    if not wycofaj(id_, kto, NA_SLOWA):
        return False
    if (sz := szkic(id_)) is not None:
        narzedzia.po_odrzuceniu(sz)
    return True


def odrzuc(id_: int, kto: str, uwaga: str = "") -> Rozstrzygniecie:
    """Klik „Odrzuć” (albo „Popraw” z uwagą). Nic się nie wykonuje; szkicu nie da się już zatwierdzić."""
    uwaga = (uwaga or "").strip()[:2000] or None
    wygral, sz = _rozstrzygnij(id_, kto, ODRZUCONY, uwaga)
    if not wygral or sz is None:
        return _dlaczego_nie(sz, kto, id_)
    from openkamil import narzedzia  # tu, nie na górze: narzedzia importują ten moduł

    po_rozstrzygnieciu(id_)
    narzedzia.po_odrzuceniu(sz)
    if not uwaga:  # „Popraw” wznawia zadanie samo, z uwagą człowieka
        _wroc_do_zadania(sz)
    if sz.wybory and sz.odmowa:
        from openkamil import dwa_teksty

        return Rozstrzygniecie(True, ODRZUCONY, f"{klikniety(sz)}. {dwa_teksty.po_odmowie(sz)}", sz)
    co = "Odrzucone" if sz.tytul.endswith("?") else f"Odrzucone: {sz.tytul}"
    return Rozstrzygniecie(True, ODRZUCONY, f"{co}. Nic nie zostało zrobione.", sz)
