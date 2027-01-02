"""Podpowiedź spod odpowiedzi Kamila nigdy sama nie poszerza zgody, kliknięta ani wysłana z dopiskiem.

Jej tekst ułożył model, czasem z cudzego maila, a „Nigdy nie pytaj o wysyłanie” zostaje na stałe. Po takim kliknięciu
osoba dostaje jedną kartę: co, gdzie i na jak długo. Kliknięcie karty zapisuje dokładnie to, co na niej stało: opis i
zapis powstają z tych samych danych, a gdy w międzyczasie zmieniło się to, co karta opisuje, nic się nie zapisuje.

Bez karty zostaje to, co osoba napisała sama, odpowiedź na pytanie wprost o tę zgodę i wszystko, co zgodę zawęża."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import decyzje, decyzje_opis, nastepny_krok, powtorki, pytania, szkice, zasada_pytania, zgody
from openkamil.db import sesja
from openkamil.db.modele import Szkic
from openkamil.decyzje import NIE_PYTAJ, WSZYSTKO, WYSYLKA, Wpis
from openkamil.jezyk_okna import dwa, polacz
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "zgoda_podpowiedz_karta"
_LISTA, _WIDAC, _ROZMOWA = "operacje", "_widac", "_rozmowa"
_W_ZADANIU = timedelta(days=30)
_ODRZUCONA = timedelta(days=1)
_BEZ = ("kto", "utworzono", "wazna_do", "koniec", "zakonczyl", "poprzednia", "id", "zgoda", "razem", "zrodlo")
CZEKA = (
    "Pod Twoją odpowiedzią stoi karta ({co}). Z własnych słów osoby nie wynika to na pewno, więc dopiero kliknięcie "
    "karty to zapisze. Zgody jeszcze nie ma. Powiedz jednym zdaniem, że wystarczy ją kliknąć, i nie proś o "
    "przepisanie słów. "
)
_POZNIEJ = "Kroku, którego ta zgoda dotyczy, teraz nie rób: po kliknięciu dostaniesz to zadanie z powrotem. Resztę zrób normalnie."
_TERAZ = "Resztę zadania zrób teraz normalnie."
ODRZUCONA = (
    "Osoba odrzuciła kartę z tą zgodą, więc nic się nie zmieniło i drugi raz o nią nie pytaj. Rób zadanie dalej: przed "
    "krokiem, który tego wymaga, pokaże się zwykła karta."
)
NIEAKTUALNA = dwa("Od tej karty zmieniły się Twoje zgody, więc nic nie zapisuję. Napisz, o co mam nie pytać.")


def _slowa(t: Any) -> str:
    return " ".join(re.findall(r"\w+", str(t or "").casefold()))


# --- skąd jest tekst --------------------------------------------------------------------------------------------------
def o_zgode(pytanie: str) -> bool:
    """Czy to pytanie wprost o zgodę: odpowiedź na nie jest decyzją osoby i nie potrzebuje karty."""
    from openkamil import zgoda_ze_slow

    return zgoda_ze_slow.pyta_o_zgode(pytanie)


@dataclass(frozen=True)
class Wiadomosc:
    """Wiadomość osoby, w której stoi podpowiedź Kamila. `jego`: co z niej liczy się jako jej słowa, także zakaz z
    podpowiedzi. `reszta`: to, co napisała sama, po wycięciu każdej podpowiedzi."""

    kroki: tuple[str, ...]
    calosc: str
    jego: str
    reszta: tuple[str, ...] = ()


def w_wiadomosci(rozmowa: str | None, tekst: str, jego: str) -> Wiadomosc | None:
    """Podpowiedzi, które stoją w tej wiadomości („Nigdy nie pytaj o wysyłanie, dzięki”), o czymkolwiek mówią."""
    from openkamil import polecenia, slowa_rozmow

    znane = [(k, w) for k in polecenia._znane(slowa_rozmow._podpowiedzi(rozmowa)) if (w := polecenia._wzor(k))]
    # Poprawiona wiadomość stoi w opisie zmiany jako przytoczenie, a całą znamy tylko z jej słów.
    for t in (polecenia._bez_dopiskow(tekst), jego):
        reszta, kroki = [t], []
        for krok, wzor in znane:
            if any(wzor.search(x) for x in reszta):
                kroki.append(krok)
                reszta = [y for x in reszta for y in wzor.split(x)]
        if kroki:
            return Wiadomosc(tuple(kroki), tekst, jego, tuple(x for x in reszta if _slowa(x)))
    return None


def _z_podpowiedzia(p: Praca) -> tuple[Wiadomosc, ...]:
    if p.rutyna is not None or p.przeglad or p.pomocnik or p.od_innej or not p.slowa:
        return ()
    from openkamil import uwaga

    zadanie = p.zadanie or ""
    while (glebiej := pytania.zadanie_z(uwaga.zadanie_z(zadanie))) != zadanie:
        zadanie = glebiej
    if p.miejsce is not None:  # przycisk w komunikatorze wysyła samą podpowiedź
        klik = zadanie and nastepny_krok.z_przycisku(p.miejsce, p.zlecajacy.split(":", 2)[-1], zadanie)
        return (Wiadomosc((zadanie,), zadanie, p.slowa[0]),) if klik else ()
    na_start = w_wiadomosci(p.aplikacja, zadanie, p.slowa[0]) if zadanie else None
    return (*((na_start,) if na_start else ()), *p.podpowiedzi_z_dopiskiem)


def z_dopiskiem(p: Praca) -> tuple[tuple[str, str], ...]:
    """Pary (podpowiedź, cała wiadomość), gdy osoba do podpowiedzi coś dopisała. Samo kliknięcie zna `nastepny_krok`."""
    sam_klik = {_slowa(x) for x in nastepny_krok.wybor(p)}
    pary = dict.fromkeys((k, w.calosc) for w in _z_podpowiedzia(p) for k in w.kroki)
    return tuple(x for x in pary if _slowa(x[0]) not in sam_klik)


def z_dopisku(p: Praca, zmiana: str) -> tuple[Wiadomosc, ...]:
    """To samo w wiadomości napisanej w trakcie pracy."""
    jego = getattr(zmiana, "slowa", None)
    if p.miejsce is not None or jego is None or nastepny_krok.dolaczona(p, zmiana):
        return ()
    w = w_wiadomosci(p.aplikacja, str(zmiana), jego)
    return (w,) if w is not None else ()


def kroki(p: Praca) -> tuple[str, ...]:
    return tuple(dict.fromkeys(k for k, _ in z_dopiskiem(p)))


def wlasne(p: Praca, tekst: str) -> tuple[str, ...]:
    """Kawałki `tekst`, które osoba napisała sama. Pusto: to podpowiedź, wybrana odpowiedź albo nie wiadomo co."""
    if not (t := _slowa(tekst)):
        return ()
    obok = [w for w in _z_podpowiedzia(p) if t in (_slowa(w.jego), _slowa(w.calosc))]
    if obok:
        return tuple(x for w in obok for x in w.reszta)
    wybrane = (*nastepny_krok.wybor(p), *(o for _, o in pytania.wszystkie_pary(p.zadanie or "")))
    na_start = p.slowa_na_start or p.slowa
    napisane = (*p.slowa[:1], *(x for x in p.slowa[1:] if x not in na_start))
    return (tekst,) if t in {_slowa(x) for x in napisane} - {_slowa(x) for x in wybrane} else ()


def bez_podpowiedzi(p: Praca) -> Praca:
    """Ta sama praca, ale z wiadomości z podpowiedzią zostaje tylko to, co osoba dopisała: także miejsce i odbiorca
    nowej zgody mają być z jej słów. Zakazy sprawdza się na `p`, bo liczą się z całej wiadomości."""
    obok = {_slowa(w.jego): "\n".join(w.reszta) for w in _z_podpowiedzia(p)}
    if not any(_slowa(t) in obok for t in p.slowa):
        return p
    q = copy.copy(p)
    q.slowa = tuple(obok.get(_slowa(t), t) for t in p.slowa)
    return q


def ulozone(p: Praca, tekst: str, cytat: str = "", nazwy: Collection[str] = ()) -> bool:
    """Czy o powrót do zgód albo o koniec pytania osoba nie prosi tu własnymi słowami, więc zmianę pokazuje karta.
    `cytat`: które słowa z `tekst` podał model. `nazwy`: co czeka na odpowiedź, o co z tego chodziło."""
    from openkamil import zgoda_powrot, zgoda_ze_slow

    moje = wlasne(p, tekst)
    kawalki = (zgoda_ze_slow.jej_zdanie(p, tekst, cytat),) if cytat else moje
    if any(zgoda_ze_slow.cofa_prosbe(k, nazwy) for k in kawalki):
        return False
    if moje == (tekst,) and len(p.slowa) > 1 and zgoda_powrot.prosi(p.slowa[1]):
        return False  # „kawa i okna” na „które przywrócić?”, a o powrót prosiła sama wiadomość wcześniej
    t = _slowa(tekst)
    return not any(o_zgode(q) for q, o in pytania.wszystkie_pary(p.zadanie or "") if _slowa(o) == t)


def zdjecie_na_karte(p: Praca, tekst: str, cytat: str, wpisy: Collection[Wpis]) -> bool:
    """To samo, gdy osoba wskazuje zasady do zdjęcia (`wpisy`). Jej „zapomnij zasadę, że masz pytać przed mailem”
    wystarcza bez karty, którekolwiek zdanie zacytował model. Inna albo szersza zasada niż opisana idzie na kartę."""
    from openkamil import decyzje_dawne, zdjecie_zasady, zgoda_ze_slow

    moje = wlasne(p, tekst)
    if not any(map(zdjecie_zasady.jest, moje)):
        return ulozone(p, tekst, cytat)
    klucze, watek = zasada_pytania.klucze(p.zlecajacy), zgody.watek_pracy(p) or ""
    te = {(w.zgoda, w.id) for w in wpisy}
    wszystkie = (*decyzje.czynne(klucze), *decyzje_dawne.widoki(klucze))
    inne = [w for w in wszystkie if w.decyzja != NIE_PYTAJ and w.zadanie in ("", watek) and (w.zgoda, w.id) not in te]
    if any(zdjecie_zasady.wprost(k, wpisy, inne) for k in moje):
        return False
    jej = zgoda_ze_slow.jej_zdanie(p, tekst, cytat)
    # „Zapomnij zasadę o mailach. O #social też nie pytaj”: drugie zdanie jest osobną prośbą i liczy się jak dotąd
    osobna = bool(jej) and not zdjecie_zasady.jest(jej) and zgoda_ze_slow.cofa_prosbe(jej)
    return not osobna or ulozone(p, tekst, cytat)


def z_kroku(p: Praca, cytat: str) -> bool:
    """Czy model cytuje podpowiedź: wtedy zgodę może dać tylko karta."""
    c = f" {_slowa(cytat)} "
    znane = {_slowa(k) for k in (*nastepny_krok.wybor(p), *(k for w in _z_podpowiedzia(p) for k in w.kroki))}
    return bool(c.strip()) and any(c in f" {k} " or f" {k} " in c for k in znane if k)


_PRZESTAJE, _ZNOWU = "Przestaje obowiązywać: ", "Znowu obowiązuje: "


# --- co zmieni karta --------------------------------------------------------------------------------------------------
def _przestaje(opis: str) -> dwa:
    return dwa("Przestaje obowiązywać: {}", opis)


def _znowu(opis: str) -> dwa:
    return dwa("Znowu obowiązuje: {}", opis)


def _wpis(p: Praca, d: dict[str, Any], teraz: datetime) -> Wpis:
    d = dict(d)
    w_zadaniu = d.pop("trwa")
    return Wpis(
        kto=p.zlecajacy, utworzono=teraz, wazna_do=teraz + _W_ZADANIU if w_zadaniu else None, zrodlo="karta", **d
    )


def _konczone(kto: str, w: Wpis) -> list[Wpis]:
    """Prośby i zakazy, które zakończy ta zgoda: osoba ma je zobaczyć przed kliknięciem."""
    from openkamil import decyzje_dawne

    klucze = zasada_pytania.klucze(kto)
    wszystkie = (x for x in (*decyzje.czynne(klucze), *decyzje_dawne.widoki(klucze)) if x.decyzja != NIE_PYTAJ)
    return [x for x in wszystkie if decyzje._konczy(w, x) or decyzje._klucz(x) == decyzje._klucz(w)]


def _gdzie(w: Wpis) -> str:
    """Miejsce, którego pilnuje program: dla folderu ścieżka, a nie sama nazwa ze słów podpowiedzi."""
    return decyzje_opis.miejsce(replace(w, nazwa="") if w.miejsce.startswith(decyzje.PLIK) else w)


def _tresci(w: Wpis) -> str:
    """Oferty, umowy i dane osobowe, o które Kamil zwykle pyta osobno, a ta zgoda je obejmuje."""
    klasy = w.granice.get("klasy") or ()
    return zgody._lista_klas(klasy) if klasy else ""


def _widac(p: Praca, x: dict[str, Any]) -> list[str]:
    """Wiersze karty dla jednej zmiany. Pusta lista: nie ma już czego zmienić."""
    from openkamil import zgoda_powrot, zgoda_przywrocenie

    kto, co = p.zlecajacy, x["co"]
    if co == "zapisz":
        w = _wpis(p, x["wpis"], datetime.now(UTC))
        wiersze: list[str] = [dwa("Bez pytania: {}", decyzje_opis.skutek(w)), dwa("Gdzie: {}", _gdzie(w))]
        if tresci := _tresci(w):
            wiersze.append(dwa("Także: {}", tresci))
        if w.temat:
            wiersze.append(dwa("O czym: {}", ", ".join(w.slowa_tematu)))
        if oprocz := w.granice.get("oprocz"):
            wiersze.append(dwa("Oprócz: {}", oprocz))
        wiersze.append(dwa("Na jak długo: {}", decyzje_opis.czas(w)))
        return wiersze + [_przestaje(decyzje_opis.opis(y)) for y in _konczone(kto, w)]
    if co == "koniec":  # zakazy albo pojedyncze prośby „pytaj”
        wpisy = [_czynna(kto, nr) for nr in x["numery"]]
        if not all(wpisy):
            return []
        wynik = [_przestaje(decyzje_opis.opis(w)) for w in wpisy if w is not None]
        if x["powod"] == decyzje.POMYLKA:
            wynik += [_znowu(decyzje_opis.opis(w)) for nr in x["numery"] for w in decyzje.zastapione(nr)]
        return wynik
    if co == "prosby":
        jej = {z.id: z for z in zasada_pytania.jej(kto)}
        return [_przestaje(jej[nr].opis) for nr in x["numery"]] if set(x["numery"]) <= set(jej) else []
    if co == "przywroc":
        w = decyzje.jedna(x["nr"])
        if w is None or not decyzje.do_przywrocenia(w, kto):
            return []
        teraz = replace(w, koniec=None, utworzono=datetime.now(UTC))
        return [_znowu(decyzje_opis.opis(w)), *(_przestaje(decyzje_opis.opis(y)) for y in _konczone(kto, teraz))]
    if co == "wroca":
        return [_znowu(t) for t in zgoda_przywrocenie.ktore(kto, x["numery"], x["zadania"])]
    wraca, przestaje = zgoda_powrot.co_wroci(kto, x["wybor"])
    return [*map(_znowu, wraca), *map(_przestaje, przestaje)]


def _bez_powtorek(grupy: Iterable[Iterable[str]]) -> list[list[str]]:
    """Kilka zapisów z tym samym zakresem przestaje obowiązywać w jednej linii karty."""
    byly: set[str] = set()
    wynik = []
    for wiersze in grupy:
        nowe = []
        for t in wiersze:
            if str(t) not in byly:
                nowe.append(t)
            if str(t).startswith((_PRZESTAJE, _ZNOWU)):
                byly.add(str(t))
        wynik.append(nowe)
    return [x for x in wynik if x]


def _plasko(grupy: Iterable[Iterable[str]]) -> list[str]:
    return [str(t) for w in _bez_powtorek(grupy) for t in w]


def _czynna(kto: str, nr: int) -> Wpis | None:
    w = decyzje.jedna(nr)
    return w if w is not None and w.koniec is None and {w.kto, w.udzielil} & zasada_pytania.klucze(kto) else None


def _zrob(p: Praca, x: dict[str, Any], teraz: datetime) -> None:
    from openkamil import zgoda_powrot, zgoda_przywrocenie

    kto, co = p.zlecajacy, x["co"]
    if co == "zapisz":
        w = _wpis(p, x["wpis"], teraz)
        with zgoda_powrot.zapamietaj(p, kto, w.cytat):
            decyzje.zapisz(w)
    elif co == "koniec":
        for nr in x["numery"]:
            decyzje.cofnij(nr, kto, x["powod"], x["cytat"], kiedy=teraz)
    elif co == "prosby":
        zasada_pytania.cofnij(kto, x["numery"])
    elif co == "przywroc":
        decyzje.przywroc(x["nr"], kto, teraz)
    elif co == "wroca":
        zgoda_przywrocenie.przywroc(p, kto, x["tekst"], x["cytat"], x["numery"], x["zadania"], z_karty=True)
    else:
        zgoda_powrot.przywroc(p, kto, x["tekst"], zgoda_powrot.wybor_z(kto, x["wybor"]), z_karty=True)


# --- jedna karta ------------------------------------------------------------------------------------------------------
@dataclass
class Zbior:
    lista: list[dict[str, Any]] = field(default_factory=list)
    odpowiedz: str = ""


_zbior: ContextVar[Zbior | None] = ContextVar("zgoda_z_podpowiedzi", default=None)


@contextmanager
def jedna(p: Praca) -> Iterator[Zbior]:
    """Kilka zmian z jednej wiadomości to jedna karta: powstaje na końcu, gdy reszta się udała."""
    z = Zbior()
    znak = _zbior.set(z)
    try:
        yield z
    finally:
        _zbior.reset(znak)
    if z.lista:
        z.odpowiedz = _karta(p, z.lista)


def na_karte(p: Praca, co: str, **dane: Any) -> str:
    """Zmiana, która poszerza zgodę, idzie na kartę. Oddaje tekst dla modelu ("" w środku `jedna`)."""
    x = json.loads(json.dumps({"co": co, **dane}))
    if (z := _zbior.get()) is not None:
        z.lista.append(x)
        return ""
    return _karta(p, [x])


def _obejmuje(ma: dict[str, Any], chce: dict[str, Any]) -> bool:
    reszta = [{k: v for k, v in g.items() if k != "klasy"} for g in (ma, chce)]
    return reszta[0] == reszta[1] and ("klasy" not in ma or set(chce.get("klasy") or ()) <= set(ma["klasy"]))


def zapisz(p: Praca, w: Wpis) -> str:
    """Zgoda z podpowiedzi: już obowiązuje albo czeka na kartę. O ofercie, umowie, danych osobowych i haśle w treści
    dalej Kamil pyta, chyba że podpowiedź sama je nazwała: wtedy stoją na karcie."""
    if w.skutek in (WYSYLKA, WSZYSTKO) and "klasy" not in w.granice:
        w = replace(w, granice={**w.granice, "klasy": sorted(zgody.klasy_ze_slow(w.cytat))})
    for x in decyzje.czynne(zasada_pytania.klucze(p.zlecajacy)):
        ta_sama = (x.decyzja, x.skutek, x.miejsce, x.temat) == (NIE_PYTAJ, w.skutek, w.miejsce, w.temat)
        if ta_sama and x.zadanie in ("", w.zadanie) and _obejmuje(x.granice, w.granice):
            return f"Ta zgoda już obowiązuje, d{x.id}: {decyzje_opis.opis(x)}. Rób zadanie dalej."
    dane = {k: getattr(w, k) for k in Wpis.__dataclass_fields__ if k not in _BEZ}
    return na_karte(p, "zapisz", wpis={**dane, "trwa": w.wazna_do is not None})


def _rozmowa(sz: szkice.WidokSzkicu) -> Any:
    return sz.rozmowa, sz.watek, sz.argumenty.get(_ROZMOWA)


def _rzeczy(lista: Any) -> list[dict[str, Any]]:
    """Co karta zmieni, bez cytatu: z innym kawałkiem tej samej wiadomości to dalej ta sama zgoda i jedna karta."""
    return [
        {k: {a: b for a, b in v.items() if a != "cytat"} if isinstance(v, dict) else v for k, v in x.items()}
        for x in lista or ()
    ]


def _bylo(p: Praca, lista: list[dict[str, Any]]) -> szkice.WidokSzkicu | None:
    """Taka sama karta: czeka, gdziekolwiek stoi, albo osoba przed chwilą odrzuciła ją w tej rozmowie."""
    teraz = datetime.now(UTC)
    with sesja() as s:
        q = select(Szkic).where(
            Szkic.kto == p.zlecajacy,
            Szkic.narzedzie == NAZWA,
            Szkic.stan.in_((szkice.CZEKA, szkice.ODRZUCONY)),
            Szkic.utworzono > teraz - szkice.WAZNOSC,
        )
        karty = [szkice._widok(w) for w in s.scalars(q.order_by(Szkic.id.desc()).limit(50))]
    tu = (p.miejsce.rozmowa, p.miejsce.watek, None) if p.miejsce is not None else (None, None, p.aplikacja)
    for k in karty:
        if _rzeczy(k.argumenty.get(_LISTA)) != _rzeczy(lista) or (k.stan == szkice.ODRZUCONY and _rozmowa(k) != tu):
            continue
        if k.stan == szkice.CZEKA:
            if _rozmowa(k) != tu and k.id not in p.szkice:
                p.szkice.append(k.id)  # stoi gdzie indziej, więc osoba dostaje ją i tutaj; decyzja gasi obie
            return k
        kiedy = zgody._utc(k.rozstrzygnieto) or teraz
        # Kliknięcie tej samej podpowiedzi już po odrzuceniu to nowa prośba, a praca wznowiona po karcie nie.
        if teraz - kiedy < _ODRZUCONA and (p.napisano is None or p.napisano <= kiedy):
            return k
    return None


def _karta(p: Praca, lista: list[dict[str, Any]]) -> str:
    from openkamil import narzedzia

    wiersze = [_widac(p, x) for x in lista]
    if not all(wiersze):
        raise BladPamieci("nie ma już tego, co ta podpowiedź miała zmienić. Listę daje zgody_lista")
    jest = _bylo(p, lista)
    if jest is not None and jest.stan == szkice.ODRZUCONY:
        return ODRZUCONA
    podglad = _podglad(lista, wiersze)
    if jest is None:
        argumenty = {
            _LISTA: lista,
            _WIDAC: _plasko(wiersze),
            _ROZMOWA: p.aplikacja,
            **powtorki.znacznik(p.zlecenie, f"{NAZWA}:{json.dumps(lista, sort_keys=True)}", p.aplikacja),
        }
        sz = szkice.zapisz(p.gdzie, p.zlecajacy, NAZWA, argumenty, podglad, p.miejsce, en=p.en)
        narzedzia._na_karte(p, narzedzia._po_nazwie(NAZWA), sz, "", podglad)
    p.pytaj_teraz = False
    co = "; ".join(_plasko(wiersze))
    return CZEKA.format(co=co[:1500]) + (_POZNIEJ if p.miejsce is not None and p.miejsce.watek else _TERAZ)


def _podglad(lista: list[dict[str, Any]], wiersze: list[list[str]]) -> Podglad:
    zgoda = any(x["co"] not in ("koniec", "prosby") for x in lista)
    tytul = dwa("Czy mam to robić bez pytania?") if zgoda else dwa("Czy mam to zmienić?")
    return Podglad(tytul, polacz(*(polacz(*w, sep="\n") for w in _bez_powtorek(wiersze)), sep="\n\n"))


def _wykonaj(p: Praca, a: dict[str, Any]) -> str:
    """Osoba kliknęła kartę: robimy dokładnie to, co na niej stało."""
    lista = list(a[_LISTA])
    if _plasko(_widac(p, x) for x in lista) != _plasko([a.get(_WIDAC) or ()]):
        raise BladPamieci(NIEAKTUALNA)
    teraz = datetime.now(UTC)
    for x in lista:
        _zrob(p, x, teraz)
    return dwa("Zapisane. Żeby to cofnąć, napisz „znowu pytaj”.")


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Zgoda osoby po kliknięciu podpowiedzi. Kartę tworzy tylko OpenKamil.",
            {_LISTA: ({"type": "array", "items": {"type": "object"}}, True, "zmiany z karty")},
            _wykonaj,
            w_katalogu=True,
            podglad=lambda p, a: _podglad(a[_LISTA], [_widac(p, x) for x in a[_LISTA]]),
            skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]


__all__ = ["NAZWA", "jedna", "kroki", "na_karte", "narzedzia", "ulozone", "z_dopisku", "zapisz"]
