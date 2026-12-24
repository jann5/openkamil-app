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
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock

from sqlalchemy import delete, or_, select, update

from openkamil import siec
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.jezyk_okna import (
    dwa,
    polacz,
    tytul_po_angielsku,
    w_wersji,
    wersja,
    wynik_po_angielsku,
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
_NA_KARCIE = "_na_karcie"  # „Komu” i „Gdzie” z podglądu, zapisane przy argumentach; do narzędzia nie wracają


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
    dopisek: str = ""  # co program dopisał nad podglądem czekającej karty (zakres_karta.py); jest już w `podglad`
    wycofana: str = ""  # przy odrzuconym: dlaczego karta zniknęła bez kliknięcia (`wycofaj`)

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
        return Gdzie(self.osoba, self.zespol)

    @property
    def samo_dzialanie(self) -> str:
        """Podgląd bez dopisku programu: tyle przechodzi na wspólną kartę."""
        return self.podglad.removeprefix(self.dopisek).lstrip("\n") if self.dopisek else self.podglad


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


_PASEK = "_pasek"


def _widok(s: Szkic) -> WidokSzkicu:
    argumenty = json.loads(s.argumenty)
    na_karcie = argumenty.pop(_NA_KARCIE, None) or {}
    argumenty.pop(_PASEK, None)  # zapis paska z wątku: to nie argument działania
    dopisek = (na_karcie.get("dopisek") or "") if s.stan == CZEKA else ""
    wycofana = (s.uwaga or "").removeprefix(WYCOFANE) if (s.uwaga or "").startswith(WYCOFANE) else ""
    return WidokSzkicu(
        s.id,
        s.kto,
        s.osoba,
        s.narzedzie,
        argumenty,
        s.tytul,
        f"{dopisek}\n\n{s.podglad}" if dopisek else s.podglad,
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
    tekst = _bez_kierunku(podglad.tekst, en)
    if len(tekst) > MAX_PODGLAD:
        skrot = wersja(dwa("(…podgląd skrócony: {} z {} znaków)", MAX_PODGLAD, len(tekst)), en)
        tekst = f"{tekst[:MAX_PODGLAD].rstrip()}\n{skrot}"
    pola = ("komu", "dokad", "wybory", "odmowa")
    na_karcie = {k: v for k in pola if (v := getattr(podglad, k))} | ({"en": True} if en else {})
    if na_karcie:
        argumenty = {**argumenty, _NA_KARCIE: na_karcie}
    argumenty = w_wersji(argumenty, en)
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
            tytul=(podglad.tytul or narzedzie).strip()[:200],
            podglad=tekst,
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


def szkic(id_: int) -> WidokSzkicu | None:
    with sesja() as s:
        sz = s.get(Szkic, id_)
        return _widok(sz) if sz else None


POPRZEDNIE = "_poprzednie_karty"  # w argumentach szkicu: numery kart, które ta zastąpiła
MAX_POPRZEDNICH = 200


def zastap(stare: list[int], argumenty: dict, podglad: Podglad) -> WidokSzkicu | None:
    """Jedna karta zamiast kilku czekających: nowy szkic powstaje, a `stare` znikają w tej samej transakcji. None, gdy
    którykolwiek jest już rozstrzygnięty (wtedy nic się nie zmienia)."""
    with sesja() as s:
        wzor = s.get(Szkic, stare[-1])
        ile = len(s.scalars(select(Szkic.id).where(Szkic.id.in_(stare), Szkic.stan == CZEKA)).all())
        if wzor is None or ile != len(stare):
            return None
        en = bool((json.loads(wzor.argumenty).get(_NA_KARCIE) or {}).get("en"))  # język karty zostaje ten sam
        na_karcie = {k: v for k in ("wybory", "odmowa") if (v := getattr(podglad, k))} | ({"en": True} if en else {})
        if na_karcie:
            argumenty = w_wersji({**argumenty, _NA_KARCIE: na_karcie}, en)
        karty = [(i, w) for i in stare if (w := s.get(Szkic, i)) is not None]
        dawne = sorted({j for i, w in karty for j in (i, *json.loads(w.argumenty).get(POPRZEDNIE, ()))})
        argumenty = {**argumenty, POPRZEDNIE: dawne[-MAX_POPRZEDNICH:]}
        nowy = Szkic(
            **{
                k: getattr(wzor, k)
                for k in ("kto", "osoba", "zespol", "autor", "narzedzie", "kanal", "rozmowa", "watek")
            },
            argumenty=json.dumps(argumenty, ensure_ascii=False),
            tytul=podglad.tytul.strip()[:200],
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
            a[_NA_KARCIE] = {**stare, **w_wersji(pola, bool(stare.get("en")))}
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


def po_rozstrzygnieciu(id_: int) -> None:
    """Pasek nad rozstrzygniętą kartą mówi, co się stało."""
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
    from openkamil import czego_brakuje, dwa_teksty, karta_zbiorcza, narzedzia, wysylka_pozniej, zakres_karta

    pelny = None  # tekst dla modelu, gdy na karcie ma stać co innego
    niepewne = koniec = chwilowe = False
    try:
        wynik, stan = narzedzia.wykonaj_zatwierdzone(sz, wroc, stoi), WYKONANY
        wynik = wersja(wynik, sz.en)
        pelny = (szkic(id_) or sz).argumenty.get(dwa_teksty.DLA_MODELU)  # część pozycji karty się nie udała
    except NieWiadomo as e:
        wynik = dwa_teksty.porazka(sz, f"{dwa_teksty.niepewny(sz, e)} {dwa_teksty.co_dalej(sz, wroc)}")
        stan, niepewne = BLAD, True
        pelny = e.dla_modelu or f"{e} {dwa_teksty.SPRAWDZ}"
    except BladPamieci as e:
        # Czegoś nie podłączono i nic nie ruszyło: po podłączeniu wystarczy kliknąć tę samą kartę. Bez `wroc` zatwierdza
        # samo zlecenie w toku, więc powód czyta model.
        if wroc and (czeka := czego_brakuje.karta_czeka(e, _wlasciciel(sz))) is not None and _oddaj(id_):
            return Rozstrzygniecie(False, CZEKA, wersja(czeka, sz.en), szkic(id_), brak=True)
        wynik, stan = dwa_teksty.porazka(sz, wersja(z_bledu(e), sz.en)), BLAD
        pelny = f"Nie udało się: {e.dla_modelu}" if e.dla_modelu else None
        koniec, chwilowe = isinstance(e, karta_zbiorcza.WszystkieTakSamo), siec.chwilowe(e)
    except Exception as e:
        log.exception("szkic %s (%s)", sz.id, sz.narzedzie)
        if siec.bez_sieci(e):
            wynik, stan, chwilowe = dwa_teksty.porazka(sz, dwa_teksty.bez_sieci(sz)), BLAD, True
        else:
            wynik = dwa_teksty.porazka(sz, f"{dwa_teksty.nieznany_blad(sz)} {dwa_teksty.co_dalej(sz, wroc)}")
            stan, pelny, niepewne = BLAD, narzedzia.blad_programu(e), True
    pelny = (pelny or wynik or "gotowe")[:MAX_WYNIK]
    wynik = dwa_teksty.bez_wskazowek(wynik or "gotowe", narzedzia.nazwy())[:MAX_WYNIK]
    wynik = wynik or ("gotowe" if stan == WYKONANY else "Nie udało się.")
    if na_stale := zakres_karta.po_kliknieciu(sz):
        miejsce = MAX_WYNIK - len(na_stale) - 1
        zrobione_ = "" if wynik == "gotowe" else (wynik_po_angielsku(wynik) if sz.en else wynik)[:miejsce]
        wynik = f"{zrobione_}\n{na_stale}".strip()
        pelny = f"{pelny[:miejsce]}\n{na_stale}"
    dopisek = {dwa_teksty.DLA_MODELU: pelny} if pelny != wynik else {}
    if niepewne:
        dopisek[karta_zbiorcza.NIEPEWNY] = True
    if dopisek:
        uzupelnij(id_, dopisek)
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
    return Rozstrzygniecie(True, ODRZUCONY, f"Odrzucone: {sz.tytul}. Nic nie zostało zrobione.", sz)
