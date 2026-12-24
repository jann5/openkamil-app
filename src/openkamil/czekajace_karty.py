"""Wszystkie karty tej osoby, które czekają na zgodę: spis dla Kamila i zdejmowanie ich na jej prośbę.

Karty powstają w różnych rozmowach i w stałych zadaniach, a osoba mówi o nich naraz („usuń wszystko, co czeka na
zatwierdzenie”). Kamil dostaje je więc jednym spisem i zdejmuje wybrane albo wszystkie.

- Spis służy Kamilowi: nic nie wysyła do rozmowy. Są w nim tylko karty tej osoby. O cudzych nie mówi, także ile ich
  jest. Na kanale widać tylko karty z tego kanału, bo resztę przeczytaliby inni.
- Zdjęcie karty to ta sama jedna zmiana w bazie, którą rusza kliknięcie (`szkice._rozstrzygnij`). Gdy człowiek
  klika w tej samej chwili, wygrywa dokładnie jedno, a wynik mówi które.
- Zdjęcie niczego nie wysyła i nie wykonuje. Karta traci przyciski i mówi, że jest wycofana.
- Usunięte stałe zadanie zabiera swoje czekające karty (`zdejmij_zadania`)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import karta_zbiorcza, po_zgodzie, powtorki, szkice, zastapione, zgoda, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic, ZlecenieWKolejce
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import zrodla_wysylki, zrodla_zalozenia
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.szkice import WidokSzkicu

log = logging.getLogger(__name__)

MAX_POZYCJI = 60
KROTKO_OD = 20  # przy dłuższym spisie z każdej karty idzie mniej treści
OD_RAZU = 5  # tyle kart odświeżamy, zanim Kamil dostanie wynik; więcej idzie w tle
BEZ_ZADANIA = "stałe zadanie usunięte"
_USUNIETE = "z usuniętego stałego zadania"


def _krotko(t: object, ile: int) -> str:
    s = " ".join(str(t or "").split())
    return s if len(s) <= ile else s[: ile - 1].rstrip() + "…"


def _dzialan(n: int) -> str:
    return karta_zbiorcza.ile(n, "działanie", "działania", "działań")


# --- czyje i które ----------------------------------------------------------------------------------------------------
def _klucze(p: Praca) -> list[str]:
    """Ta osoba pod każdym swoim adresem: właściciel konta zleca w aplikacji i w swoich komunikatorach."""
    from openkamil.kanaly import tozsamosc

    kto = p.zlecajacy
    wlasne = {zgody.SWOBODA_KTO, *tozsamosc.klucze()} if zgody._jest_wlascicielem(kto) else set()
    return [kto, *sorted(wlasne - {kto})]


def _moje(p: Praca) -> list[WidokSzkicu]:
    return sorted(
        (sz for k in _klucze(p) for sz in szkice.czekajace(k) if sz.kto == k), key=lambda sz: (sz.utworzono, sz.id)
    )


def _tylko_tutaj(p: Praca) -> bool:
    return p.miejsce is not None and not p.gdzie.prywatna


def _tutaj(p: Praca, sz: WidokSzkicu) -> bool:
    m = p.miejsce
    return m is not None and (sz.kanal, sz.rozmowa) == (m.kanal, m.rozmowa)


def _widoczne(p: Praca) -> tuple[list[WidokSzkicu], int]:
    """Karty do pokazania w tej rozmowie i ile innych tej samej osoby czeka gdzie indziej."""
    moje = _moje(p)
    widac = [sz for sz in moje if _tutaj(p, sz)] if _tylko_tutaj(p) else moje
    return widac, len(moje) - len(widac)


def _z_tej_pracy(p: Praca, sz: WidokSzkicu) -> bool:
    return sz.utworzono >= p.start and (sz.id in p.szkice or powtorki.to_zlecenie(sz, p.zlecenie))


def _czeka_inna_osoba(sz: WidokSzkicu) -> bool:
    """Karta jest odpowiedzią dla kogoś: „Odrzuć” wysyła mu odmowę, a samo zdjęcie zostawiłoby go bez słowa."""
    from openkamil import zespol_prosby
    from openkamil.przegladarka import zgoda_skrzynki

    return sz.narzedzie in ("zespol_oddaj", zespol_prosby.NARZEDZIE, zgoda_skrzynki.NARZEDZIE)


# --- z którego zadania ------------------------------------------------------------------------------------------------
def _nr_zadania(s: Any, sz: WidokSzkicu) -> int | None:
    """Stałe zadanie, z którego jest karta: zapisane przy niej albo w kolejce, z której ruszyła praca."""
    for x in karta_zbiorcza.pozycje(sz):
        a = x["argumenty"]
        znacznik = a.get(powtorki.KLUCZ) if isinstance(a.get(powtorki.KLUCZ), dict) else {}
        nr = a.get("_rutyna") or (a.get(zrodla_zalozenia._NUMER) if sz.narzedzie == zrodla_zalozenia.NAZWA else None)
        nr = nr or znacznik.get("rutyna")
        if nr is None and (w := zrodla_wysylki._wiersz(s, znacznik.get("id"))) is not None:
            nr = w.rutyna_id
        if isinstance(nr, int):
            return nr
    return None


def _skad(s: Any, sz: WidokSzkicu) -> str:
    if (nr := _nr_zadania(s, sz)) is not None:
        r = s.get(Rutyna, nr)
        # Numer mógł przejść na nowsze zadanie: karta sprzed jego założenia nie jest z niego.
        if r is None or szkice._utc(r.utworzono) > sz.utworzono:
            return _USUNIETE
        return f"ze stałego zadania nr {nr} „{_krotko(r.nazwa, 80)}”"
    droga = sz.argumenty.get(po_zgodzie.KLUCZ) or {}
    slowa = _krotko(droga.get("slowa") or droga.get("zadanie"), 90)
    return f"z prośby „{slowa}”" if slowa else "z prośby osoby"


# --- spis -------------------------------------------------------------------------------------------------------------
def _od(chwila: datetime) -> str:
    t, dzis = chwila.astimezone(), datetime.now().astimezone().date()
    return f"dziś {t.hour}:{t.minute:02d}" if t.date() == dzis else f"{t.day}.{t.month:02d} {t.hour}:{t.minute:02d}"


_NAZWY = {"slack": "w Slacku", "teams": "w Teams", "telegram": "w Telegramie", "discord": "w Discordzie"}


def _wiersz(s: Any, p: Praca, sz: WidokSzkicu, x: dict, ile: int, inne: list[int]) -> str:
    cele = [x.get("dokad"), x.get("komu") or zgoda._odbiorca(sz.narzedzie, x["argumenty"])]
    dokad = ", ".join(dict.fromkeys(_krotko(c, 160) for c in cele if c))
    if _z_tej_pracy(p, sz):
        gdzie = "karta z tej pracy, osoba jeszcze jej nie widzi"
    elif _tutaj(p, sz):
        gdzie = "karta w tej rozmowie"
    else:
        gdzie = (
            f"karta w innej rozmowie {_NAZWY[sz.kanal]}" if sz.kanal in _NAZWY else tu("karta w aplikacji OpenKamil")
        )
    czesci = [
        f"- nr {x['nr']}: „{_krotko(x['tytul'], 160)}”",
        f"dokąd: {dokad}" if dokad else "",
        _skad(s, sz),
        f"czeka od: {_od(sz.utworzono)}",
        gdzie,
        f"na jednej karcie z nr {', '.join(map(str, inne))}" if inne else "",
        f"treść: {_krotko(x['podglad'], ile)}",
    ]
    return "; ".join(c for c in czesci if c)


def _numery(sz: WidokSzkicu) -> list[int]:
    return list(dict.fromkeys(x["nr"] for x in karta_zbiorcza.pozycje(sz)))


def _gdzie_indziej(n: int) -> str:
    return (
        f"Poza tą rozmową na zgodę tej osoby czeka jeszcze: {_dzialan(n)}. Tu ich nie wymieniam, bo przeczytaliby to inni: "
        "niech osoba napisze o nich w rozmowie prywatnej z Tobą."
    )


def _cudza_praca(p: Praca) -> bool:
    """Bez słów osoby i poza jej stałym zadaniem: poprosił ktoś inny i to on przeczyta odpowiedź."""
    return not p.slowa and zrodla_wysylki.zadanie(p) is None


def lista(p: Praca) -> str:
    """Spis dla modelu; nic nie idzie do rozmowy."""
    if p.przeglad or _cudza_praca(p):
        raise BladPamieci("Tej pracy nie zleciła osoba, do której należą karty, więc ich nie pokazuję")
    widac, poza = _widoczne(p)
    poza = sum(len(karta_zbiorcza.pozycje(sz)) for sz in _moje(p)) - _pozycji(widac) if poza else 0
    if not widac:
        pusto = (
            "W tej rozmowie na zgodę tej osoby nic nie czeka." if poza else "Na zgodę tej osoby nic teraz nie czeka."
        )
        return f"{pusto} {_gdzie_indziej(poza)}" if poza else pusto
    ile = 160 if _pozycji(widac) <= KROTKO_OD else 60
    wiersze = []
    with sesja() as s:
        for sz in widac:
            for x in karta_zbiorcza.pozycje(sz):
                wiersze.append(_wiersz(s, p, sz, x, ile, [n for n in _numery(sz) if n != x["nr"]]))
    reszta = len(wiersze) - MAX_POZYCJI
    return "\n".join(
        [
            f"Na zgodę tej osoby czeka: {_dzialan(len(wiersze))}, od najstarszego. Ten spis widzisz tylko Ty.",
            *wiersze[:MAX_POZYCJI],
            *([f"(i jeszcze {_dzialan(reszta)}, nowsze)"] if reszta > 0 else []),
            *([_gdzie_indziej(poza)] if poza else []),
            "Gdy osoba nie chce części z nich, wywołaj to narzędzie z numery=[…], a gdy nie chce żadnej, z wszystkie=true; w "
            "polu slowa przepisz jej słowa. Zdjęcie karty niczego nie wysyła.",
        ]
    )


def _pozycji(karty: Iterable[WidokSzkicu]) -> int:
    return sum(len(karta_zbiorcza.pozycje(sz)) for sz in karty)


# --- zdejmowanie ------------------------------------------------------------------------------------------------------
def _w_tle(f: Callable[[], None]) -> None:
    threading.Thread(target=f, name="wycofane-karty", daemon=True).start()


def _odswiez(numery: list[int], kto: str, *, w_tle: bool) -> None:
    """Karty w komunikatorach tracą przyciski. Decyzja jest już zapisana: klik w nieodświeżoną niczego nie zrobi."""
    from openkamil import narzedzia

    def zrob() -> None:
        for id_ in numery:
            narzedzia.pokaz_wynik_na_karcie(id_, kto)

    if numery:
        _w_tle(zrob) if w_tle else zrob()


MAX_POD_ODPOWIEDZ = 5


def pod_odpowiedz(p: Praca, numery: list) -> str:
    """Kliknięta propozycja „Wyślij to”: przycisk ułożył Kamil, więc sam niczego nie zatwierdza. Zamiast odmowy osoba
    dostaje pod odpowiedzią kartę, na której decyduje jednym kliknięciem."""
    chce = {int(x) for x in numery if str(x).isdigit()}
    widac = [sz for sz in _widoczne(p)[0] if not _z_tej_pracy(p, sz)]
    if chce:
        wybrane = [sz for sz in widac if chce & {sz.id, *_numery(sz)}]
    else:
        m = p.miejsce
        wybrane = [sz for sz in widac if m is None or (sz.rozmowa, sz.watek) == (m.rozmowa, m.watek)]
    wybrane = [sz for sz in wybrane if sz.kto == p.zlecajacy]
    if not wybrane:
        return "Żadna z tych kart nie czeka na zgodę tej osoby. Nic nie zostało zrobione."
    pokaz = wybrane[-MAX_POD_ODPOWIEDZ:]
    p.szkice += [sz.id for sz in pokaz if sz.id not in p.szkice]
    reszta = len(wybrane) - len(pokaz)
    return (
        f"Nic jeszcze nie wyszło. Pod Twoją odpowiedzią osoba dostanie karty do decyzji: "
        f"{'; '.join(f'nr {sz.id} „{sz.tytul}”' for sz in pokaz)}. Napisz jednym zdaniem, że wystarczy kliknąć na karcie. "
        "Nie proś, żeby pisała to jeszcze raz."
        + (f" Pozostałe karty ({reszta}) czekają tam, gdzie były." if reszta else "")
    )


def _brak_slow(p: Praca, cytat: object, jedna: bool) -> str | None:
    """Karta czekała, zanim zaczęła się ta praca: osoba mogła ją właśnie czytać, więc zdejmują ją tylko jej słowa."""
    if zastapione.slowa_osoby(p, cytat):
        return None
    co = "Ta karta jest już u człowieka" if jedna else "Te karty są już u człowieka"
    czego, sa, odrzucic = ("jej", "nie jest potrzebna", "ją") if jedna else ("ich", "nie są potrzebne", "je")
    return (
        f"{co} od wcześniej, więc {czego} nie zabieram bez jego słów. Gdy to on napisał teraz, że {czego} nie chce, wywołaj to "
        f"jeszcze raz i przepisz jego słowa do pola slowa. Inaczej napisz jednym zdaniem, że {sa} i że może {odrzucic} "
        "odrzucić, albo zapytaj, czy to wycofać"
    )


def _nie_ma(p: Praca, nr: int, moje: list[WidokSzkicu]) -> str:
    if zastapione.z_numerem(moje, nr) is not None:
        return f"nr {nr} czeka w innej rozmowie; niech osoba napisze o tym w rozmowie prywatnej z Tobą"
    sz = szkice.szkic(nr)
    wolno = sz is not None and sz.kto in _klucze(p) and (not _tylko_tutaj(p) or _tutaj(p, sz))
    if wolno and (sz.id in p.szkice or not _cudza_praca(p)):
        return f"nr {nr} „{sz.tytul}” już nie czeka: {zastapione._stan(sz)}"
    return f"nr {nr}: wśród czekających kart tej osoby nie ma takiego numeru"


def _podziel(p: Praca, sz: WidokSzkicu) -> bool:
    """Czy część karty można zdjąć, a resztę pokazać na nowej karcie w tej rozmowie."""
    return sz.kto == p.zlecajacy and (p.gdzie.prywatna or _tutaj(p, sz) or zastapione._w_tej_rozmowie(p, sz))


def wycofaj(p: Praca, numery: list[int], wszystkie: bool, slowa: object) -> str:
    if p.przeglad or zrodla_wysylki.zadanie(p) is not None and not p.slowa:
        raise BladPamieci(
            "Nic nie wycofałem: w tej pracy nie ma wiadomości od osoby, a te karty zdejmujesz tylko na jej słowa. Napisz "
            "jej jednym zdaniem, co czeka: może kliknąć „Odrzuć” albo odpisać, żebyś to wycofał"
        )
    widac, poza = _widoczne(p)
    if _cudza_praca(p):
        widac, poza = [sz for sz in widac if sz.id in p.szkice], 0
    zdjete: list[str] = []
    nie: list[str] = []
    odswiez: list[int] = []
    if not wszystkie:
        moje = _moje(p) if poza else widac
        nie += [_nie_ma(p, nr, moje) for nr in numery if zastapione.z_numerem(widac, nr) is None]
        if len(nie) == len(numery):
            raise BladPamieci(f"Nic nie wycofałem. {'. '.join(nie)}. {_czeka(p, widac)}")
    if powod := _brak_slow(p, slowa, len(numery) == 1):
        return powod + "."
    for sz in widac:
        poz = karta_zbiorcza.pozycje(sz)
        chce = {nr for nr in _numery(sz) if wszystkie or nr in numery}
        nazwy = [f"nr {x['nr']} „{x['tytul']}”" for x in poz if x["nr"] in chce]
        if not chce or (wszystkie and _z_tej_pracy(p, sz)):  # kartę z tej pracy widać w „dalej czeka”
            continue
        if sz.utworzono >= p.start:
            nie.append(f"{'; '.join(nazwy)}: karta powstała już po tej wiadomości, więc osoba nie mogła o niej pisać")
        elif wszystkie and _czeka_inna_osoba(sz):
            nie.append(
                f"{'; '.join(nazwy)}: czeka na to inna osoba i dostanie odmowę. Gdy osoba chce odmówić, podaj ten numer"
            )
        elif chce != set(_numery(sz)) and not _podziel(p, sz):
            razem = ", ".join(map(str, _numery(sz)))
            nie.append(
                f"{'; '.join(nazwy)}: jest na jednej karcie z nr {razem} w innej rozmowie. Podaj wszystkie te numery albo "
                "powiedz osobie, że na tej karcie może kliknąć „Popraw”"
            )
        elif not szkice.odmow_slowem(sz.id, sz.kto):
            jest = szkice.szkic(sz.id)
            stan = zastapione._stan(jest) if jest is not None else "już jej nie ma"
            wynik = f". Wynik: {_krotko(jest.wynik, 300)}" if jest is not None and jest.wynik else ""
            nie.append(f"{'; '.join(nazwy)}: {stan}{wynik}")
        else:
            odswiez.append(sz.id)
            zdjete += nazwy
            reszta, przeszla = zastapione.przenies_reszte(p, sz, chce)
            if not przeszla:
                nie.append(
                    f"{'; '.join(f'„{t}”' for t in reszta)}: było na tej samej karcie i nie udało się tego przenieść na nową, "
                    "więc też już nie czeka. Przygotuj to jeszcze raz"
                )
    _odswiez(odswiez, p.zlecajacy, w_tle=len(odswiez) > OD_RAZU)
    if not zdjete and not wszystkie:
        raise BladPamieci("Nic nie wycofałem. " + ". ".join(nie))
    return _wynik(p, zdjete, nie)


def _czeka(p: Praca, karty: list[WidokSzkicu]) -> str:
    czeka = [
        f"nr {x['nr']} „{x['tytul']}”" + (" (karta z tej pracy)" if _z_tej_pracy(p, sz) else "")
        for sz in karty
        for x in karta_zbiorcza.pozycje(sz)
    ]
    if not czeka:
        return "Na zgodę tej osoby nic już nie czeka."
    wiecej = f" i jeszcze {len(czeka) - MAX_POZYCJI}" if len(czeka) > MAX_POZYCJI else ""
    return f"Dalej czeka na zgodę: {_dzialan(len(czeka))}: {'; '.join(czeka[:MAX_POZYCJI])}{wiecej}."


def _wynik(p: Praca, zdjete: list[str], nie: list[str]) -> str:
    zostalo, poza = _widoczne(p)
    linie = [
        f"Wycofane: {_dzialan(len(zdjete))}: {'; '.join(zdjete)}. Te karty straciły przyciski i pokazują, co postanowiono. Nic z "
        "nich nie zostało zrobione ani wysłane."
        if zdjete
        else "Nic nie wycofałem."
    ]
    if nie:
        linie += ["Nie wycofane:", *(f"- {t}." for t in nie)]
    if zostalo or not poza:
        linie.append(_czeka(p, zostalo))
    if poza:
        linie.append(_gdzie_indziej(_pozycji(_moje(p)) - _pozycji(zostalo)))
    linie.append("Powiedz osobie, ile zniknęło i co zostało.")
    return "\n".join(linie)


# --- usunięte stałe zadanie -------------------------------------------------------------------------------------------
def _zdejmij(ktore: Callable[[Any, WidokSzkicu], bool]) -> list[WidokSzkicu]:
    """Bez słów człowieka przy samej karcie, więc karta nie mówi, kto zdecydował."""
    od = datetime.now(UTC) - szkice.WAZNOSC
    with sesja() as s:
        q = select(Szkic).where(Szkic.stan == szkice.CZEKA, Szkic.utworzono > od).order_by(Szkic.id)
        karty = [sz for w in s.scalars(q).all() if ktore(s, sz := szkice._widok(w))]
    zdjete = [sz for sz in karty if not _czeka_inna_osoba(sz) and szkice.wycofaj(sz.id, sz.kto, BEZ_ZADANIA)]
    _odswiez([sz.id for sz in zdjete], "", w_tle=True)
    return zdjete


def zdejmij_zadania(nr: int, zalozone: datetime) -> list[WidokSzkicu]:
    """Karty stałego zadania, którego już nie ma. `zalozone`: starsze karty są z innego zadania o tym samym numerze."""
    try:
        return _zdejmij(lambda s, sz: sz.utworzono >= szkice._utc(zalozone) and _nr_zadania(s, sz) == nr)
    except Exception:  # samo zadanie jest już usunięte, a kartę dalej można odrzucić kliknięciem
        log.exception("karty usuniętego stałego zadania %s", nr)
        return []


def zdejmij_przebiegu(id_: int) -> list[WidokSzkicu]:
    """Karty uruchomienia, którego stałe zadanie osoba usunęła w trakcie pracy."""
    try:
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.rutyna_id is None:
                return []
            r, nr, od = s.get(Rutyna, w.rutyna_id), w.rutyna_id, szkice._utc(w.utworzono)
            if r is not None and szkice._utc(r.utworzono) <= od:
                return []
        return zdejmij_zadania(nr, od)
    except Exception:
        log.exception("karty zlecenia %s po usuniętym stałym zadaniu", id_)
        return []


def zdanie(ile: int) -> str:
    """Dopisek przy usuwaniu zadania, dla modelu. Osoba z przycisku dostaje `ZDJETE`."""
    if not ile:
        return ""
    return (
        f" Razem z nim zniknęły jego karty czekające na zgodę: {ile}. Straciły przyciski, mówią, że są wycofane, i nic z nich "
        "nie poszło."
    )


ZDJETE = "Karty z tego zadania, które czekały na zgodę, wycofane: {}."


def inne_czekaja(p: Praca) -> str:
    """Po usunięciu zadania: osoba często myśli też o kartach, które nie są z niego."""
    n = _pozycji(sz for sz in _widoczne(p)[0] if not _z_tej_pracy(p, sz))
    if not n:
        return ""
    return (
        f" Na zgodę tej osoby czeka jeszcze: {_dzialan(n)}. Gdy pisała też o nich, karta_wycofaj bez pól pokaże spis, a z "
        "numerami je zdejmie."
    )
