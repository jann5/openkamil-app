"""Zgoda raz na całe zadanie.

„Codziennie wysyłaj do 100 maili do osób z tego arkusza” to zgoda na całe zadanie, nie na pierwszą wiadomość. Zakres
opisuje więc, co Kamil robi sam: jakie działania, do kogo (konkretne osoby, lista z pliku albo opis grupy), ile dziennie
i do kiedy. Nowa osoba dopisana do listy mieści się w nim od razu.

- Zakres powstaje z polecenia, które osoba sama napisała (`narzedzia.zgoda_w_slowach`), a człowiek od razu
  dostaje jedno zdanie, co Kamil zrobi sam i jak to zatrzymać. To informacja, nie pytanie. Stałe zadanie bez zgody
  pyta o nią na karcie (zakres_karta.py): wtedy zakres to dokładnie to, co na niej było.
- Kod sprawdza zakres przy każdym działaniu. Adres z listy musi naprawdę pochodzić z odczytanego źródła, nie z treści
  maila ani strony i nie z głowy modelu (`Widziane`).
- Co jest poza zakresem, trafia na wspólną kartę (karta_zbiorcza.py), a reszta zadania idzie dalej.
- Ślad powstaje PRZED wykonaniem, więc po przerwaniu i ponownym uruchomieniu nikt nie dostanie tego samego drugi raz.
- Płatności, usuwania nie do cofnięcia, sekretów i cudzych rzeczy zakres nie obejmuje: o nich decyduje `zgody.ocen`.

Zakres to wiersz w tabeli `zgody` (rodzaj „zadanie”), więc widać go i cofa się go tam, gdzie każdą inną zgodę.
Ustawienia, których tabela nie ma, leżą w `meta` pod `zakres_zgody:{id}`.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import (
    dane_osob,
    decyzje,
    karta_zbiorcza,
    podyktowany_tekst,
    szkice,
    wlasne_slowa,
    zakres_ciag,
    zakres_gdzie,
    zakres_raport,
    zakres_strona,
    zasada_pytania,
    zgoda_start,
    zgoda_zasieg,
    zgody,
)
from openkamil.db import sesja
from openkamil.db.modele import DzialanieBezPytania, Meta, Rutyna, Szkic, ZgodaStala
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz, tytul_po_angielsku, wersja, z_przekladem
from openkamil.karta_zbiorcza import TYLKO_KARTA
from openkamil.pamiec import WLASCICIEL, BladPamieci

if TYPE_CHECKING:
    from openkamil import zgoda_czas
    from openkamil.narzedzia import Narzedzie, Praca

RODZAJ = "zadanie"
META = "zakres_zgody:"
RAZ, CODZIENNIE, BEZ_LIMITU = "raz", "codziennie", "bez_limitu"
INNE = "inne"  # rodzaj w dzienniku dla działań bez własnego opisu (plik na Macu, notatka, wpis w aplikacji)
MAX_META = 512
MAX_POPRZEDNICH = 20
_GRUPA, _ZRODLO = "grupa:", "zrodlo:"
_blokada = threading.Lock()

# Działania, które „od teraz pytaj mnie o maile” cofa razem ze zgodą na zadanie.
_RODZAJE = {
    "poczta_wyslij": {zgody.MAIL},
    "slack_napisz": {zgody.SLACK_DM, zgody.SLACK_WPIS},
    "slack_zareaguj": {zgody.SLACK_WPIS},
    "teams_napisz": {zgody.TEAMS_DM, zgody.TEAMS_WPIS},
}


# --- co Kamil naprawdę odczytał w tym zleceniu ------------------------------------------------------------------------
_ADRES = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NUMER = re.compile(r"\b(?:19|28|29):[^\s\"'<>,;]+|\b(?=[\w-]*\d)[A-Za-z0-9][\w-]{7,}\b")
# Treść od obcych, także przepisana przez pomocnika, drugą opinię albo zestawienie, które zagląda do poczty (klient, co
# mnie ominęło, spotkanie): adres stąd nie staje się odbiorcą sam z siebie.
_OBCE = (
    "poczta_",
    "przegladarka_",
    "ekran_",
    "pomocnicy_",
    "druga_opinia",
    "zrodla_",
    "klient_",
    "nieobecnosc_",
    "spotkanie_",
)
_TYLKO_CZYTA = ("_czytaj", "_szukaj", "_lista", "_otworz")
MAX_WIDZIANYCH = 50_000


def _norm(t: Any) -> str:
    return " ".join(re.findall(r"\w+", str(t or "").casefold().replace("_", " ")))


@dataclass
class Widziane:
    """Adresy i identyfikatory z wyników narzędzi, razem z tym, skąd są."""

    skad: dict[str, set[int]] = field(default_factory=dict)
    zrodla: list[tuple[str, bool]] = field(default_factory=list)  # (argumenty i początek wyniku, z aplikacji?)
    podane: set[str] = field(default_factory=set)  # wpisane przez model, zanim pojawiły się w odczytanym źródle

    def dodaj(self, nazwa: str, a: dict, wynik: Any, *, aplikacja: bool, slowa: tuple[str, ...] = ()) -> None:
        tekst = wynik[0] if isinstance(wynik, tuple) else wynik
        if nazwa.startswith("narzedzia_") or not isinstance(tekst, str):
            return
        argumenty = json.dumps(a, ensure_ascii=False, default=str)
        if not nazwa.endswith(_TYLKO_CZYTA):  # program albo nowy plik może „wypisać” adres, który model sam wpisał
            nowe = {t for t in _znaki(argumenty) if t not in self.skad}
            self.podane |= {t for t in nowe if not _podany_wprost(slowa, t)}
        if nazwa.startswith(_OBCE):
            return
        nr = len(self.zrodla)
        self.zrodla.append((f"{_norm(argumenty[:4000])} {_norm(tekst[:500])}", aplikacja))
        for t in _znaki(tekst):
            if t not in self.podane and (t in self.skad or len(self.skad) < MAX_WIDZIANYCH):
                self.skad.setdefault(t, set()).add(nr)

    def z_pliku(self, nazwa: str, tekst: str) -> None:
        """Lista, którą program sam czyta z pliku (np. do serii maili): to samo, co odczytanie jej przez Kamila."""
        nr = len(self.zrodla)
        self.zrodla.append((_norm(nazwa), False))
        for t in _znaki(tekst) - self.podane:
            self.skad.setdefault(t, set()).add(nr)

    def jest(self, co: str, zrodlo: str) -> bool:
        """Czy `co` stoi w odczytanym źródle. Bez nazwy źródła nie liczą się wyniki aplikacji (np. cudze zgłoszenia)."""
        z = _norm(re.sub(r"\.\w{2,5}$", "", zrodlo.strip()))
        for nr in self.skad.get(co.casefold(), ()):
            opis, aplikacja = self.zrodla[nr]
            if f" {z} " in f" {opis} " if z else not aplikacja:
                return True
        return False


def _znaki(tekst: str) -> set[str]:
    znaki = {m.casefold().rstrip(".") for r in (_ADRES, _NUMER) for m in r.findall(tekst)}
    return znaki | zakres_strona.z_tekstu(tekst)


def _podany_wprost(slowa: tuple[str, ...], t: str) -> bool:
    if t.startswith(zakres_strona.STRONA):
        return zakres_strona.w_slowach(slowa, t)
    return "@" in t and wlasne_slowa.jest_adres(slowa, t)


def z_pliku(p: Praca, nazwa: str, tekst: str) -> None:
    if p.widziane is None:
        p.widziane = Widziane()
    p.widziane.z_pliku(nazwa, tekst)


def zapamietaj(p: Praca, n: Narzedzie, a: dict, wynik: Any) -> None:
    if p.widziane is None:
        p.widziane = Widziane()
    p.widziane.dodaj(n.nazwa, a, wynik, aplikacja=n.schemat_wejscia is not None, slowa=p.slowa)


# --- zakres -----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Zakres:
    zgoda: zgody.Zgoda
    narzedzia: frozenset[str]
    dziennie: int | None = None
    kazdemu: str = BEZ_LIMITU
    watek: str | None = None
    na_stale: bool = False
    konto: str = ""
    en: str = ""  # opis po angielsku, gdy tak pisze osoba, która zleciła
    poprzednie: tuple[int, ...] = ()  # zgody, które ta zastąpiła: kto dostał z nich, ten już dostał
    miejsca: frozenset[str] = frozenset()  # zgoda z karty: miejsca i rodzaje działań, które na niej były
    teksty: tuple[str, ...] = ()  # treść, którą osoba podała do wysyłania (podyktowany_tekst.py); pusto: każda

    @property
    def z_karty(self) -> bool:
        return self.zgoda.zrodlo == "przycisk"

    @property
    def id(self) -> int:
        return self.zgoda.id

    @property
    def odbiorcy(self) -> frozenset[str]:
        return frozenset(o for o in self.zgoda.odbiorcy if not o.startswith((_GRUPA, _ZRODLO, zakres_gdzie.GDZIE)))

    def _pole(self, przedrostek: str) -> str:
        return next((o[len(przedrostek) :] for o in self.zgoda.odbiorcy if o.startswith(przedrostek)), "")

    @property
    def dane(self) -> frozenset[str]:
        """Rodzaje danych osób, które mogą iść w tym zadaniu bez pytania (`dane_osob`)."""
        return dane_osob.zgodzone(self.zgoda.klasy)

    @property
    def grupa(self) -> str:
        return self._pole(_GRUPA)

    @property
    def zrodlo(self) -> str:
        return self._pole(_ZRODLO)

    @property
    def gdzie(self) -> tuple[str, ...]:
        """Foldery, kalendarze i strony, w których działa (zakres_gdzie.py); puste: tej zgody miejsce nie dotyczy."""
        g = zakres_gdzie.GDZIE
        return tuple(o[len(g) :] for o in self.zgoda.odbiorcy if o.startswith(g))


def _wczytaj(s: Any, z: ZgodaStala) -> Zakres | None:
    m = s.get(Meta, f"{META}{z.id}")
    if m is None:
        return None
    from openkamil import zakres_karta

    d = json.loads(m.wartosc)
    return Zakres(
        zgody._widok(z),
        frozenset(d["n"]),
        d.get("d"),
        d.get("k") or BEZ_LIMITU,
        d.get("w"),
        bool(d.get("x")),
        d.get("s") or "",
        zgody.bez_kodow(z.kto, d.get("e") or "", en=True),
        tuple(d.get("p") or ()),
        zakres_karta.miejsca(s, z.id),
        podyktowany_tekst.zapisane(s, z.id),
    )


def _dalej(p: Praca, z: Zakres) -> list[Zakres]:
    return [x for x in zakresy(p) if x.id != z.id and x.narzedzia & z.narzedzia]


def obok_dla_osoby(p: Praca, z: Zakres) -> Dwujezyczny | None:
    """Zgoda na inne miejsce, która działa dalej: osoba widzi ją w tym samym zdaniu, więc od razu może ją zatrzymać."""
    if not (dalej := _dalej(p, z)):
        return None
    opisy = [z_przekladem(x.zgoda.opis, x.en) for x in dalej[:3]]
    co = polacz(opisy[0], *(polacz("; ", x) for x in opisy[1:]), *(["…"] if len(dalej) > 3 else []))
    return dwa("Bez pytania dalej też: {}.", co)


def obok(p: Praca, z: Zakres) -> str:
    """Dla modelu, gdy zapisał nową zgodę: co działa obok niej, a co właśnie zastąpiła. Bez tego obieca co innego."""
    dalej = _dalej(p, z)
    t = ""
    if dalej:
        co = "; ".join(f"nr {x.id}: {x.zgoda.opis}" for x in dalej[:10])
        t += f" Obok niej działają dalej: {co}."
    with sesja() as s:
        stare = [w for nr in z.poprzednie if (w := s.get(ZgodaStala, nr)) and zgody._utc(w.cofnieto) >= p.start]
        if co := "; ".join(w.opis for w in stare if w.opis != z.zgoda.opis):
            t += f" Zastąpiła poprzednią: {co}. Jeśli tamta miała też działać, zapisz jedną zgodę na oba zakresy."
    return t


def bez_limitow(z: Zakres) -> bool:
    """Zgoda na wskazanych odbiorców, bez listy, dziennej liczby i limitu na osobę."""
    return not (z.grupa or z.zrodlo or z.dziennie is not None or z.kazdemu != BEZ_LIMITU)


def osoba(p: Praca) -> str:
    """Czyja zgoda. Okno aplikacji i stałe zadania z aplikacji zapisują tę samą osobę dwojako: to jeden właściciel."""
    from openkamil.rutyny import aplikacja

    kto = p.zlecajacy
    return WLASCICIEL if kto.split(":")[0] == aplikacja.KANAL else kto


def watek(p: Praca) -> str | None:
    """Rozmowa, w której padło polecenie: jeden wątek komunikatora albo jedno zlecenie w aplikacji."""
    m = p.miejsce
    if m is not None and m.watek:
        return f"{m.kanal}:{m.zespol}:{m.rozmowa}:{m.watek}"
    return f"aplikacja:{p.aplikacja}" if p.aplikacja else None


def zakresy(p: Praca, *, cofniete_od: datetime | None = None) -> list[Zakres]:
    """Zakresy, które obejmują to zlecenie (to stałe zadanie, ta rozmowa albo każda), najnowsze pierwsze.
    `cofniete_od`: zamiast ważnych te, które człowiek zatrzymał od tej chwili."""
    q = select(ZgodaStala).where(ZgodaStala.kto == osoba(p), ZgodaStala.rodzaj == RODZAJ)
    if cofniete_od is None:
        q = q.where(ZgodaStala.cofnieto.is_(None))
    else:
        q = q.where(ZgodaStala.cofnieto >= cofniete_od)
    from openkamil.rutyny import zrodla_wysylki

    nr = zrodla_wysylki.zadanie(p)  # dalszy ciąg uruchomienia po kliknięciu na karcie to dalej to samo zadanie
    tu, rutyna = watek(p), str(nr) if nr is not None else None
    with sesja() as s:
        wynik = []
        for w in s.scalars(q.order_by(ZgodaStala.id.desc())):
            z = _wczytaj(s, w)
            if z is None or (cofniete_od is None and not z.zgoda.aktywna):
                continue
            if z.na_stale or (rutyna and z.zgoda.rutyna == rutyna) or (tu and z.watek == tu):
                wynik.append(z)
        if cofniete_od is not None:  # zastąpiona nową nie jest zatrzymana
            wynik = [z for z in wynik if s.get(ZgodaStala, z.id).cofnal not in (ZASTAPIONA, "kopia danych")]
        return wynik


ZASTAPIONA = "nowy zakres"
PODPOWIEDZ = (
    " Jeśli ta rzecz należy do większego zadania, które osoba sama zleciła (wiele osób, seria, coś codziennie), zapisz "
    "zgodę na całe zadanie narzędziem zadanie_zgoda (dzialania: {nazwa}): ta karta zniknie, a wszystko w zakresie zrobisz bez pytania."
)


def rodzaje_wiersza(s: Any, w: ZgodaStala) -> set[str]:
    """Rodzaje działań, które obejmuje zgoda, dla „od teraz pytaj mnie o maile”."""
    if w.rodzaj != RODZAJ:
        return {w.rodzaj}
    z = _wczytaj(s, w)
    return set().union(*(_RODZAJE.get(n, set()) for n in z.narzedzia)) if z else set()


def lista(p: Praca) -> list[Zakres]:
    """Wszystkie ważne zgody tej osoby na całe zadania, także z innych rozmów."""
    with sesja() as s:
        return [z for w in zgody._aktywne(s, osoba(p), RODZAJ) if (z := _wczytaj(s, w)) is not None]


# --- sprawdzenie jednego działania ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Ocena:
    zakres: Zakres | None = None  # działanie mieści się w zakresie: wykonaj bez karty
    poza: str = ""  # jest zakres, ale to działanie jest poza nim: na wspólną kartę, reszta dalej
    odklada: Zakres | None = None  # przy `poza`: która zgoda tej rzeczy nie obejmuje
    stop: str = ""  # nic nie rób i nie twórz karty (człowiek zatrzymał, zła skrzynka, ta osoba już dostała)
    tylko_ta: bool = False  # przy `stop`: chodzi o tę jedną rzecz, następne z listy można robić
    tekst: bool = False  # przy `poza`: po „Zatwierdź” ta sama treść pójdzie w zadaniu do nowych osób bez pytania


_POLA_ODBIORCY = re.compile(
    r"^(to|cc|bcc|do|dw|udw|komu|chat|user|number|numer)$|recipient|attendee|guest|invit|e-?mail|channel|kanal|odbiorc|"
    r"zapros|uczestni|phone|telefon|whatsapp|contact|kontakt|member|subscriber|(chat|user)_?ids?$",
    re.I,
)


# Pola z „_” dopisuje program (podgląd, stan sprzed zmiany) i zgoda na całe zadanie ich nie czyta. Te dwa mówią, co się
# naprawdę stanie: kto dostanie wiadomość i na kiedy to jest. Bez nich dwie wizyty o tym samym tytule to „powtórka”.
Z_PROGRAMU = ("_odbiorcy", "_czas")


# „do: 2027-01-10 11:00” to koniec wydarzenia, a nie odbiorca. Bez tego zgoda na kalendarz nigdy by nie zadziałała.
_KIEDY = re.compile(
    r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./]\d{1,2}[./]\d{4})(?:[T ,]+\d{1,2}[:.]\d{2}\S*)?|\d{1,2}:\d{2}(?::\d{2})?"
)


def _odbiorcy_z_argumentow(a: Any, w_polu: bool = False) -> Iterable[str]:
    """Do kogo idzie działanie narzędzia bez własnego opisu (np. z podłączonej aplikacji): pola o takich nazwach."""
    if isinstance(a, dict):
        for k, v in a.items():
            if k == "_odbiorcy" or not str(k).startswith("_"):
                yield from _odbiorcy_z_argumentow(v, w_polu or bool(_POLA_ODBIORCY.search(str(k))))
    elif isinstance(a, list | tuple):
        for v in a:
            yield from _odbiorcy_z_argumentow(v, w_polu)
    elif w_polu and isinstance(a, str) and a.strip() and not _KIEDY.fullmatch(a.strip()):
        yield from (f"mail:{x.casefold()}" for x in _ADRES.findall(a)) if "@" in a else [a.strip()]


def wlasny_opis(d: zgody.Dzialanie | None) -> zgody.Dzialanie | None:
    """Narzędzie, które podało sam skutek, nie mówi, do kogo i co wysyła: to widać dopiero w argumentach."""
    return None if d is not None and d.rodzaj == zgody.ZMIANA else d


def obcy(p: Praca, a: dict, d: zgody.Dzialanie | None) -> tuple[str, ...]:
    """Odbiorcy poza samą osobą, która zleca."""
    moje = zgody.wlasne(p.zlecajacy)
    d = wlasny_opis(d)
    wszyscy = d.odbiorcy if d is not None else dict.fromkeys(_odbiorcy_z_argumentow(a))
    return tuple(o for o in wszyscy if o not in moje)


def _nazwa_celu(a: dict) -> str:
    """„#marketing” z <#C123|marketing>: człowiek podał kanał nazwą, a działanie ma numer."""
    m = re.search(r"\|([^>|]+)>", str(a.get("kanal") or ""))
    return f"#{m.group(1).lstrip('#').casefold()}" if m else ""


def _w_slowach(p: Praca, o: str) -> bool:
    if o.startswith(zakres_strona.STRONA):
        return zakres_strona.w_slowach(p.slowa, o)
    if o.startswith("mail:"):
        return wlasne_slowa.jest_adres(p.slowa, o[5:])
    cel = o.rsplit(":", 1)[-1].casefold().lstrip("#")
    return any(re.search(rf"(?<![\w-]){re.escape(cel)}(?![\w-])", wlasne_slowa.wlasne(t).casefold()) for t in p.slowa)


def _nie_widac_do_kogo(n: Narzedzie, a: dict, d: zgody.Dzialanie | None) -> bool:
    """Podłączona aplikacja wysyła coś do ludzi, a żadne pole nie mówi do kogo (np. numer wątku zamiast adresu)."""
    from openkamil.aplikacje import skutki

    if wlasny_opis(d) is not None or n.schemat_wejscia is None or any(_odbiorcy_z_argumentow(a)):
        return False
    return skutki.do_ludzi(n.nazwa.split("__", 1)[-1], str(a.get("sciezka") or ""))


_POLE_CELU = re.compile(r"(?:id|key|ts|thread|channel|room|chat|conversation|url|link|kanal|watek|rozmowa)$", re.I)


def _nazwany_cel(z: Zakres, a: dict) -> bool:
    """Osoba sama podała w zgodzie numer wątku albo adres, który stoi w wywołaniu: wiadomo, do kogo to pójdzie."""
    slowa = set(re.findall(r"[\w:.@/#?=&%+-]*\w", (z.zgoda.cytat or "").casefold()))
    slowa |= {x for s in slowa for x in re.split(r"[/#?=&]", s)}
    cele = {str(v).strip().casefold() for k, v in _pola(a) if _POLE_CELU.search(k)}
    return any(len(c) > 3 and re.search(r"\d", c) and c in slowa for c in cele)


def _pola(a: Any, klucz: str = "") -> Iterable[tuple[str, Any]]:
    if isinstance(a, dict):
        return [t for k, v in a.items() if not str(k).startswith("_") for t in _pola(v, str(k))]
    if isinstance(a, list | tuple):
        return [t for x in a for t in _pola(x, klucz)]
    return [(klucz, a)] if isinstance(a, str | int) and not isinstance(a, bool) else []


def _na_liscie(p: Praca, o: str, zrodlo: str) -> bool:
    """Czy odbiorca stoi w liście, którą Kamil odczytał w tym zleceniu."""
    if p.widziane is None:
        return False
    if o.startswith(zakres_strona.STRONA):
        return any(p.widziane.jest(x, zrodlo) for x in zakres_strona.szersze(o))
    return p.widziane.jest(o.split(":", 1)[-1] if "@" in o else _cel(o), zrodlo)


def _kanal(d: zgody.Dzialanie | None) -> bool:
    return d is not None and d.rodzaj in (zgody.SLACK_WPIS, zgody.TEAMS_WPIS)


def _to_kanal(o: str) -> bool:
    """Zgoda nazywa kanał, więc opis ludzi obok niego nie otwiera innych kanałów."""
    return o.startswith("#") or bool(re.match(r"slack:[^:]*:[CG]|teams:", o))


def _nie_ten_cel(p: Praca, n: Narzedzie, z: Zakres, a: dict, d: zgody.Dzialanie | None, komu: tuple[str, ...]) -> str:
    """Czemu ta zgoda nie dotyczy tego odbiorcy albo miejsca; pusty tekst: dotyczy."""
    if _nie_widac_do_kogo(n, a, d) and not _nazwany_cel(z, a):
        return "z tego wywołania nie widać, do kogo to pójdzie"
    if n.cel_zadania is not None and (c := n.cel_zadania(a)).niejasne and not zakres_strona.wyjasnia(c, z):
        return c.niejasne
    if z.z_karty:
        from openkamil import zakres_karta

        if powod := zakres_karta.poza(n, z, a, d, komu):
            return powod
    if powod := zakres_gdzie.poza(n, z, a):
        return powod
    lista = bool(z.grupa or z.zrodlo) and not (_kanal(d) and not z.zrodlo and any(map(_to_kanal, z.odbiorcy)))
    nazwa = _nazwa_celu(a)
    znani = {zgody.odbiorca(o) for o in d.znani} if d is not None else set()
    for o in komu:
        if o in z.odbiorcy or (nazwa and nazwa in z.odbiorcy) or zakres_strona.objeta(o, z.odbiorcy):
            continue
        krotko = zgody._krotko(o)
        if not lista:
            return f"{krotko} nie jest odbiorcą z tego zadania"
        if z.zrodlo:
            if not _na_liscie(p, o, z.zrodlo):
                return (
                    f"nie widzę {krotko} w źródle „{z.zrodlo}”. Jeśli tam jest, odczytaj to źródło w tym zleceniu "
                    "(podaj jego nazwę w wywołaniu) i powtórz"
                )
        elif not (o in znani or _w_slowach(p, o) or _na_liscie(p, o, "")):
            return f"nie wiem, skąd jest {krotko}: nie ma go w słowach osoby ani w odczytanej liście"
    if not komu and not z.odbiorcy and not lista and zgoda_zasieg.poza_zgoda(_slowa(z), a):
        return dwa(INNE_MIEJSCE)
    return ""


INNE_MIEJSCE = "to inne miejsce niż to, o którym osoba napisała, dając zgodę"


def _slowa(z: Zakres) -> str:
    return zgoda_zasieg.slowa_zgody(z.zgoda.cytat) if z.zgoda.zrodlo == "slowa" else ""


def obejmujacy(p: Praca, n: Narzedzie, a: dict, d: zgody.Dzialanie | None) -> Zakres | None:
    """Najnowsza zgoda na całe zadanie, która naprawdę dotyczy tego działania: tego narzędzia, tego odbiorcy, tej
    skrzynki i tej treści. Samo narzędzie nie wystarcza: zgoda na wpisy na #proba nie mówi nic o #social."""
    komu = obcy(p, a, d)
    for z in _pasujace(p, n, a):
        if _nie_ta_skrzynka(z, n, a) is None and not _nie_ten_cel(p, n, z, a, d, komu):
            if not _inna_tresc(n, z, a, komu):
                return z
    return None


def _poza(p: Praca, n: Narzedzie, z: Zakres, a: dict, d: zgody.Dzialanie | None, komu: tuple[str, ...]) -> str:
    """Czemu działanie nie mieści się w zakresie; pusty tekst: mieści się."""
    if zgoda_start.pytac(p):
        return PYTAJ_TERAZ
    if powod := _nie_ten_cel(p, n, z, a, d, komu):
        return powod
    if _inna_tresc(n, z, a, komu):
        return INNA_TRESC
    if (w := _zastrzezone(p, z, d, a)) is not None:
        return zgody.powod_wyjatku(w)
    if zasada_pytania.przed_karta(p, n, a, d, z.zgoda) is not None:
        return dwa(zasada_pytania.POWOD)
    if dane := nowe_dane(n, z, a, d):
        return dwa(NOWE_DANE, dane_osob.nazwy(dane))
    return ""


NOWE_DANE = "w treści są dane osób, na które w tym zadaniu nie ma jeszcze zgody: {}"


def nowe_dane(n: Narzedzie, z: Zakres, a: dict, d: zgody.Dzialanie | None) -> frozenset[str]:
    """Rodzaje danych osób spoza zgody (`dane_osob`). Kod liczy tu tylko to, co widać na pewno: telefon ani numer konta
    firmy w przypomnieniu o fakturze nie jest powodem do pytania. Treść podana słowo w słowo jest już uzgodniona."""
    if d is None or (z.teksty and n.cel_zadania is None):
        return frozenset()
    return dane_osob.w_tresci(d.opisane, f"{d.tytul}\n{d.tresc}") - z.dane - {dane_osob.NAZWISKA}


def tylko_dane(p: Praca, n: Narzedzie, z: Zakres, a: dict, d: zgody.Dzialanie | None, komu: tuple[str, ...]) -> bool:
    """Czy nowe dane to jedyny powód karty: wtedy jedno kliknięcie dopisuje je do tej zgody."""
    dane = nowe_dane(n, z, a, d)
    return bool(dane) and _poza(p, n, z, a, d, komu) == dwa(NOWE_DANE, dane_osob.nazwy(dane))


PYTAJ_TERAZ = "osoba napisała, żeby ją pytać, a nie wiadomo jeszcze, o którą z jej zgód chodzi"
INNA_TRESC = "treść jest inna niż ta, którą osoba podała do wysyłania w tym zadaniu"


def _inna_tresc(n: Narzedzie, z: Zakres, a: dict, komu: tuple[str, ...]) -> bool:
    """Osoba podała dokładny tekst, a do ludzi poszedłby inny. Treść, którą zatwierdziła na karcie tego zadania, jest
    odtąd tak samo jej. Na stronie treści nie widać w argumentach, więc tam o niej nie rozstrzygamy."""
    if not z.teksty or not komu or n.cel_zadania is not None:
        return False
    tekst = podyktowany_tekst.tresc(a)
    if any(podyktowany_tekst.ten_sam(t, tekst) for t in z.teksty):
        return False
    with sesja() as s:
        for x in zakres_raport.z_kart(s, z):
            if x.stan == szkice.WYKONANY and podyktowany_tekst.ten_sam(podyktowany_tekst.tresc(x.argumenty), tekst):
                return False
    return True


def _tekst_na_dalej(
    p: Praca, n: Narzedzie, z: Zakres, a: dict, d: zgody.Dzialanie | None, komu: tuple[str, ...]
) -> bool:
    """Czy po „Zatwierdź” ta treść pójdzie w następnych uruchomieniach do nowych osób bez pytania. Nie przy zadaniu na
    jeden raz, nie do stałych odbiorców i nie wtedy, gdy osoba chce takie rzeczy najpierw widzieć."""
    return (
        bool(z.grupa or z.zrodlo)
        and bool(z.zgoda.rutyna)
        and _inna_tresc(n, z, a, komu)
        and _zastrzezone(p, z, d, a) is None
        and not zakres_ciag.jednorazowa(z.zgoda.rutyna)
    )


def napisy(a: Any) -> Iterable[str]:
    if isinstance(a, dict):
        a = [v for k, v in a.items() if not str(k).startswith("_")]
    if isinstance(a, list | tuple):
        return [t for x in a for t in napisy(x)]
    return [a] if isinstance(a, str) else []


def _zastrzezone(p: Praca, z: Zakres, d: zgody.Dzialanie | None, a: dict) -> zgody.Zamiar | None:
    """„Wyślij wszystkim z listy bez pytania, ale oferty najpierw mi pokaż”: oferta z tej listy czeka na karcie."""
    from openkamil import narzedzia

    w = zgody.wyjatek_zgody(z.zgoda)
    if (
        wlasny_opis(d) is None
    ):  # notatka, plik, wydarzenie: nic nie idzie do ludzi, ale „oprócz umów” dotyczy ich tak samo
        if w is None:
            return None
        d = zgody.Dzialanie(z.zgoda.kto, "", tresc="\n".join(napisy(a)))
        return w if zgody.wyklucza(w, d) else None
    if w is not None and zgody.wyklucza(w, d):
        return w
    return narzedzia.zastrzezone(p, d, z.zgoda.cytat, wlasna=True, moja=z.zgoda)


KAZANO_PYTAC = "cofnięto zgodę na takie rzeczy, więc pytam przed każdą"


def zastrzezony_krok(p: Praca, n: Narzedzie, a: dict, d: zgody.Dzialanie) -> zgody.Zamiar | str | None:
    """Zwykły krok, o który nikt by nie pytał, ale osoba chciała: wyjątek od jej zgody („notatki bez pytania, oprócz
    umów”) albo zgoda, którą cofnęła („od teraz pytaj mnie o notatki”). Rozstrzyga najnowsza zgoda w tym miejscu."""
    if pasuja := _pasujace(p, n, a):
        return _zastrzezone(p, pasuja[0], d, a)
    if (w := zgody.wyjatek_nie_pytaj(d)) is not None:
        return w
    cofniete = (z for z in zakresy(p, cofniete_od=datetime.min.replace(tzinfo=UTC)) if nazwa(n, a) in z.narzedzia)
    if any(not zgoda_zasieg.poza_miejscem(_slowa(z), a) for z in cofniete):  # o innym folderze nic nie mówiła
        return KAZANO_PYTAC
    return None


def nazwa(n: Narzedzie, a: dict | None = None) -> str:
    """Pod jaką nazwą działanie stoi w zgodzie: seria maili, pojedynczy mail i mail wysłany ze strony poczty (to widać
    dopiero po argumentach) to jedno „wysyłać maile”."""
    jak = n.cel_zadania(a).jak if a is not None and n.cel_zadania is not None else ""
    return jak or n.jak or n.nazwa


def _pasujace(p: Praca, n: Narzedzie, a: dict | None = None) -> list[Zakres]:
    return [z for z in zakresy(p) if nazwa(n, a) in z.narzedzia]


def _zatrzymane(p: Praca, n: Narzedzie, a: dict | None = None) -> bool:
    zatrzymane = [z.id for z in zakresy(p, cofniete_od=p.start) if nazwa(n, a) in z.narzedzia]
    if not zatrzymane:
        return False
    with sesja() as s:  # po prośbie „od teraz pytaj” praca idzie dalej ze zwykłą kartą; zatrzymanie zadania ją kończy
        return any(not (s.get(ZgodaStala, x).cofnal or "").startswith(decyzje.ZASTAPIL) for x in zatrzymane)


def _nie_ta_skrzynka(z: Zakres, n: Narzedzie, a: dict) -> Ocena | None:
    """Zadanie idzie z jednej, wskazanej skrzynki, a to działanie poszłoby z innej."""
    if not z.konto:
        return None
    cel = n.cel_zadania(a) if n.cel_zadania is not None else None
    if cel is not None and cel.jak:
        if not cel.konto:
            return Ocena(
                poza=f"na tej stronie nie widać, z której skrzynki to pójdzie, a ma iść z {z.konto}", odklada=z
            )
        if cel.konto.casefold() != z.konto.casefold():
            return Ocena(stop=f"Na tej stronie jest skrzynka {cel.konto}, a zadanie idzie z {z.konto}: otwórz tamtą.")
    elif "skrzynka" in n.parametry and (a.get("skrzynka") or "").casefold() != z.konto.casefold():
        return Ocena(stop=f"To zadanie idzie ze skrzynki {z.konto}: powtórz z polem skrzynka={z.konto}.")
    return None


def pasujacy(p: Praca, n: Narzedzie) -> Zakres | None:
    """Najnowsza zgoda na całe zadanie z tym narzędziem, bez patrzenia, do kogo. O konkretnym działaniu: `obejmujacy`."""
    return next(iter(_pasujace(p, n)), None)


def dotyczy(p: Praca, n: Narzedzie) -> bool:
    """Czy to narzędzie działa tu na zgodzie na całe zadanie (także zatrzymanej w trakcie tego zlecenia)."""
    return pasujacy(p, n) is not None or _zatrzymane(p, n)


def _z_listy(z: Zakres, komu: Iterable[str]) -> list[str]:
    """Kogo pilnuje limit na osobę i dzienna liczba. Stały odbiorca podany wprost (np. szef w kopii każdego maila) się
    nie liczy, chyba że działanie idzie tylko do niego."""
    komu = list(komu)
    return [o for o in komu if o not in z.odbiorcy and not zakres_strona.objeta(o, z.odbiorcy)] or komu


def zalatwieni(p: Praca, n: Narzedzie) -> set[str] | None:
    """Kto w ramach tego zadania już dostał, czeka na karcie albo został odrzucony, więc teraz go pomijamy. None: nie ma
    zgody na całe zadanie. Dzięki temu długa lista idzie dalej od miejsca, w którym stanęła."""
    if (z := pasujacy(p, n)) is None:
        return None
    if z.kazdemu == BEZ_LIMITU:
        return set()
    with sesja() as s:
        wpisy = _wpisy(s, z)
    wpisy = _dzisiejsze(wpisy) if z.kazdemu == CODZIENNIE else wpisy
    od = _dzis() if z.kazdemu == CODZIENNIE else None
    komu = [json.loads(w.odbiorcy) for w in wpisy] + zakres_raport.z_kart_komu(z, od, odrzucone=p.rutyna is not None)
    return {o for k in komu for o in _z_listy(z, k)}


def _z_kart(p: Praca, z: Zakres, komu: Iterable[str], zdejmij: Callable | None = None) -> str:
    """Czemu tych osób teraz nie ruszać: czekają na karcie z wcześniejszego uruchomienia, dostały to po kliknięciu albo
    człowiek je odrzucił. Pusty tekst: nic takiego nie było."""
    if z.kazdemu == BEZ_LIMITU:
        return ""
    od = _dzis() if z.kazdemu == CODZIENNIE else None
    bez_osoby = p.rutyna is not None
    return zakres_raport.rozstrzygniete(
        z, _z_listy(z, komu), od, pomin=p.szkice, start=p.start, odrzucone=bez_osoby, zdejmij=zdejmij
    )


def _cel(o: str) -> str:
    """Numer kanału, rozmowy albo osoby bez przedrostka: „slack:T1:C123” -> „C123”, „teams:T1:19:abc” -> „19:abc”."""
    return o.split(":", 2)[2] if o.startswith(("slack:", "teams:")) and o.count(":") >= 2 else o


def podlega(n: Narzedzie, a: dict, d: zgody.Dzialanie | None) -> bool:
    """Czy takie działanie w ogóle może objąć zgoda na całe zadanie."""
    if not n.w_zakresie or n.tylko_karta or a.get(TYLKO_KARTA) or (n.w_zakresie_gdy and not n.w_zakresie_gdy(a)):
        return False
    if d is not None and d.rodzaj in zgody.BEZ_PYTANIA_ZAWSZE:
        return False
    if d is not None and d.rodzaj in zgody.ZAWSZE_PYTAJ and not d.odwracalne:
        return False
    if d is not None and (k := d.skutek) is not None:
        if not k.ryzyko or k.podsuniete or k.czyje == zgody.CUDZE:
            return False  # bez ryzyka idzie i tak od razu, a reszta czeka na słowa o tej jednej rzeczy
        if k.ryzyko - {zgody.R_LUDZIE, *([zgody.R_USUWANIE] if d.odwracalne else [])}:
            return False
    return n.cel_zadania is None or not n.cel_zadania(a).zawsze_pyta


def ocen(p: Praca, n: Narzedzie, a: dict, d: zgody.Dzialanie | None) -> Ocena | None:
    """None: zakres nie ma tu nic do powiedzenia (nie ma go, działanie do siebie albo takie, które zawsze pyta)."""
    if not podlega(n, a, d):
        return None
    komu = obcy(p, a, d)
    if d is not None and d.odbiorcy and not komu:
        return None
    pasuja = _pasujace(p, n, a)
    if not pasuja:
        if _zatrzymane(p, n, a):
            return Ocena(
                stop="Człowiek właśnie zatrzymał to zadanie. Nic nie zrobiłem i nie rób kolejnych takich działań: "
                "napisz krótko, co zdążyło się zrobić."
            )
        return None
    powody = []
    for z in pasuja:
        if (inna := _nie_ta_skrzynka(z, n, a)) is not None:
            powody.append(inna)
            continue
        powod = _poza(p, n, z, a, d, komu)
        if not powod:
            return Ocena(zakres=z)
        if powod.startswith(zgody.ZASTRZEZONE):  # wyjątek z nowszych słów: starsza zgoda go nie obchodzi
            return powody[0] if powody else Ocena(poza=powod, odklada=z)
        if p.rutyna is not None and (juz := _z_kart(p, z, komu)):
            powody.append(Ocena(stop=juz, tylko_ta=True))
            continue
        powody.append(Ocena(poza=powod, odklada=z, tekst=_tekst_na_dalej(p, n, z, a, d, komu)))
    return powody[0]


# --- wykonanie: najpierw ślad, potem działanie ------------------------------------------------------------------------
def _dzis() -> datetime:
    return datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def _wpisy(s: Any, z: Zakres) -> list[DzialanieBezPytania]:
    q = select(DzialanieBezPytania).where(DzialanieBezPytania.zgoda.in_((z.id, *z.poprzednie)))
    return list(s.scalars(q.order_by(DzialanieBezPytania.id)))


def _dzisiejsze(wpisy: list[DzialanieBezPytania]) -> list[DzialanieBezPytania]:
    od = _dzis()
    return [w for w in wpisy if zgody._utc(w.kiedy) >= od]


def _ile(z: Zakres, wpisy: list[DzialanieBezPytania]) -> int:
    if z.grupa or z.zrodlo:  # raport na kanał nie zjada miejsca z „do 100 maili dziennie”
        wpisy = [w for w in wpisy if w.narzedzie != "rutyna"]
    return sum(max(1, len(_z_listy(z, json.loads(w.odbiorcy)))) for w in wpisy)


def _do_kogo(p: Praca, a: dict, d: zgody.Dzialanie | None) -> tuple[str, ...]:
    """Odbiorcy do dziennika; rzecz tylko do samej osoby (jest na swojej liście) też ma odbiorcę."""
    return obcy(p, a, d) or (d.odbiorcy if d is not None else ())


def _bez_pol_programu(a: dict) -> dict:
    return {k: v for k, v in a.items() if k in Z_PROGRAMU or not k.startswith("_")}


def _slad(n: Narzedzie, a: dict) -> Any:
    """Po czym poznać dokładnie to samo działanie."""
    return n.cel_zadania(a).slad if n.cel_zadania is not None else _bez_pol_programu(a)


def zarezerwuj(p: Praca, n: Narzedzie, z: Zakres, a: dict, d: zgody.Dzialanie | None, sz: szkice.WidokSzkicu):  # noqa: ANN201
    """Wpis w dzienniku przed wykonaniem. Zwraca (numer wpisu, ile dziś z tym) albo (None, czemu nie)."""
    komu = _do_kogo(p, a, d)
    with _blokada, sesja() as s:
        wszystkie = _wpisy(s, z)
        dzis = _dzisiejsze(wszystkie)
        wczesniej = {BEZ_LIMITU: [], CODZIENNIE: dzis, RAZ: wszystkie}[z.kazdemu]
        # Strona może oddać formularz do poprawki albo mieć kilka kroków: w tym samym zleceniu to dalej ta jedna rzecz.
        kiedys = [w for w in wczesniej if zgody._utc(w.kiedy) < p.start]
        juz = [
            o
            for o in _z_listy(z, komu)
            if any(o in json.loads(w.odbiorcy) for w in (kiedys if o.startswith(zakres_strona.STRONA) else wczesniej))
        ]
        if juz:
            kiedy = "dziś już to dostał" if z.kazdemu == CODZIENNIE else "już to dostał"
            return None, (
                f"Pominięte: {', '.join(zgody._krotko(o) for o in juz[:5])} {kiedy} w ramach tego zadania. Nic nie "
                "wysłałem drugi raz. Przejdź do następnej osoby."
            )
        for w in dzis:  # to samo do tych samych: powtórka po przerwaniu, nie nowe działanie
            if set(json.loads(w.odbiorcy)) != set(komu) or w.szkic is None or w.narzedzie != n.nazwa:
                continue
            stary = szkice.szkic(w.szkic)
            if stary is not None and _slad(n, stary.argumenty) == _slad(n, a):
                return None, "Pominięte: dokładnie to samo zrobiłem już dziś w ramach tego zadania. Idź dalej."
        ile = _ile(z, dzis) + max(1, len(_z_listy(z, komu)))
        if z.dziennie is not None and ile > z.dziennie:
            return None, zakres_ciag.PELNY_DZIEN
        w = DzialanieBezPytania(
            kto=osoba(p),
            rodzaj=d.rodzaj if wlasny_opis(d) is not None else INNE,
            odbiorcy=json.dumps(list(komu), ensure_ascii=False),
            tytul=((d.tytul if d is not None else "") or sz.tytul).split("\n")[0][:200],
            powod=f"zgoda na całe zadanie nr {z.id}",
            zgoda=z.id,
            szkic=sz.id,
            narzedzie=n.nazwa,
            rutyna=str(p.rutyna) if p.rutyna is not None else None,
            wynik=None,
            kiedy=datetime.now(UTC),
        )
        s.add(w)
        s.flush()
        return w.id, ile


def rozlicz(wpis: int, wynik: str, *, zrobione: bool, na_pewno_nie: bool) -> None:
    """Po wykonaniu. Działanie, które na pewno nie doszło do skutku, znika z dziennika, więc wolno je powtórzyć."""
    with sesja() as s:
        w = s.get(DzialanieBezPytania, wpis)
        if w is None:
            return
        if na_pewno_nie:
            s.delete(w)
        else:
            w.wynik = (wynik if zrobione else f"{zakres_raport.NIEPEWNE}: {wynik}")[:2000]


ZROBIONE, POMINIETE, NIEPEWNE, NIE_WYSZLO, KONIEC = "zrobione", "pominiete", "niepewne", "nie wyszło", "koniec"


def wykonaj(
    p: Praca,
    n: Narzedzie,
    z: Zakres,
    a: dict,
    d: zgody.Dzialanie | None,
    podglad: szkice.Podglad,
    znacznik: dict | None = None,
    stoi: Callable[[], bool] | None = None,
) -> tuple[str, str]:
    """Działanie w zakresie: od razu, bez karty. Szkic zostaje jako ślad tego, co dokładnie poszło, ze znacznikiem
    zlecenia (`powtorki`), żeby po przerwie nie poszło drugi raz. Zwraca (tekst dla modelu, jak się skończyło); `KONIEC`:
    następne teraz też by nie poszły."""
    if z.id in p.przerwy:
        return p.przerwy[z.id], KONIEC

    def zdejmij(karta: szkice.WidokSzkicu) -> bool:
        if (nr := karta.argumenty.get(karta_zbiorcza.NR)) is not None:  # na karcie są też inne rzeczy: te czekają dalej
            lista = p.szkice if karta.id in p.szkice else [karta.id]
            jedna = {k: v for k, v in karta.argumenty.items() if k != karta_zbiorcza.NR}
            if n.razem is None or not karta_zbiorcza.zdejmij(lista, nr, n.razem, jedna):
                return False
            if lista is not p.szkice:
                p.szkice.extend(lista)  # karta bez tej rzeczy ma nowy numer, więc człowiek dostaje ją jeszcze raz
        elif not szkice.usun_czekajacy(karta.id):
            return False
        if n.porzuc is not None:
            n.porzuc([karta.argumenty], [])
        return True

    if z_karty := _z_kart(p, z, obcy(p, a, d), zdejmij):
        return z_karty, POMINIETE
    sz = szkice.zapisz(p.gdzie, p.zlecajacy, n.nazwa, {**a, **(znacznik or {})}, podglad, p.miejsce)
    wpis, ile = zarezerwuj(p, n, z, a, d, sz)
    if wpis is None:
        szkice.usun_czekajacy(sz.id)
        if ile == zakres_ciag.PELNY_DZIEN:
            return zakres_ciag.limit_dzienny(p, z, ile_dzis(z)), KONIEC
        return str(ile), POMINIETE
    r = szkice.zatwierdz(sz.id, p.zlecajacy, f"zgoda na całe zadanie nr {z.id}: {z.zgoda.opis}", wroc=False, stoi=stoi)
    wynik = (r.szkic.wynik if r.szkic is not None else "") or r.tekst
    rozlicz(wpis, r.tekst, zrobione=r.ok, na_pewno_nie=not r.ok and not r.niepewne)
    if r.niepewne:
        return (
            f"{r.tekst_dla_modelu}\nTego jednego nie rób drugi raz bez sprawdzenia; resztę zadania rób dalej i wymień "
            "je w podsumowaniu.",
            NIEPEWNE,
        )
    if not r.ok and (za := zakres_ciag.limit_dostawcy(wynik)) is not None:
        return zakres_ciag.po_odmowie(p, z, r.tekst, za), KONIEC
    if r.koniec:
        return f"{r.tekst}\nNastępne z tego samego powodu też by nie poszły, więc ich nie zaczynaj.", KONIEC
    if not r.ok:
        return f"{r.tekst}\nTo jedno nie wyszło; resztę zadania rób dalej i wymień je w podsumowaniu.", NIE_WYSZLO
    dzis = f", dziś {ile} z {z.dziennie}" if z.dziennie is not None else ""
    return f"{r.tekst} (bez karty: zgoda na całe zadanie nr {z.id}{dzis}).", ZROBIONE


# --- zapis zakresu ze słów człowieka ----------------------------------------------------------------------------------
KAZDEMU_SLOWNIE = {RAZ: "każdemu raz", CODZIENNIE: "każdemu najwyżej raz dziennie", BEZ_LIMITU: ""}


def o_danych(dane: Collection[str]) -> str:
    return dwa("także dane osób: {}", dane_osob.nazwy(dane)) if dane else dwa("")


def _opis(
    frazy: list[str],
    komu: tuple[str, ...],
    grupa: str,
    zrodlo: str,
    dziennie,
    kazdemu,
    do_kiedy,
    konto,
    na_stale,
    dane=frozenset(),
    gdzie=(),
) -> str:  # noqa: ANN001
    cele = ", ".join(zgody._krotko(o) for o in komu[:5])
    cele = polacz(cele, dwa(" i jeszcze {}", len(komu) - 5)) if len(komu) > 5 else cele
    if grupa and zrodlo:
        cele = polacz(*(x for x in (cele, polacz(grupa, dwa(" (lista: {})", zrodlo))) if x), sep=", ")
    elif grupa or zrodlo:
        cele = polacz(*(x for x in (cele, grupa or dwa("osoby z listy {}", zrodlo)) if x), sep=", ")
    co = ""
    for f in dict.fromkeys(frazy):  # nazwa aplikacji w zdaniu jest dosłowna
        f = z_przekladem(f, tytul_po_angielsku(f))
        co = polacz(co, " ", dwa("i"), " ", f) if co else f
    czesci = [
        polacz(co, dwa("; odbiorcy: {}", cele)) if cele else co,
        zakres_gdzie.opis(gdzie) if gdzie else "",
        o_danych(dane),
        dwa("do {} dziennie", dziennie) if dziennie else "",
        dwa(KAZDEMU_SLOWNIE[kazdemu]) if (grupa or zrodlo) and KAZDEMU_SLOWNIE[kazdemu] else "",
        dwa("ze skrzynki {}", konto) if konto else "",
        polacz(dwa("do"), f" {do_kiedy.astimezone():%d.%m.%Y}") if do_kiedy else "",
        dwa("także w innych rozmowach") if na_stale else "",
    ]
    t = polacz(*(c for c in czesci if c), sep=", ")
    return z_przekladem(t[:300], t.en[:300])


def _odbiorca_ze_slow(p: Praca, k: str, rutyna: int | None = None, cytat: str = "") -> str:
    """Odbiorca podany wprost: adres, kanał albo osoba z wiadomości człowieka, „tutaj”. Inny: błąd z drogą dalej."""
    from openkamil import zakres_wpis

    k = " ".join(str(k).split())
    m = p.miejsce
    if rutyna is not None and (o := zakres_wpis.wlasne_miejsce(rutyna, k, cytat)) is not None:
        return o  # „wrzucaj to sam”: zadanie pisze tam i tak, więc osoba nie musi powtarzać nazwy kanału
    if k.casefold() in ("tutaj", "tu", "ten kanał", "ta rozmowa", "here") and m is not None:
        return f"{m.kanal}:{m.zespol}:{m.rozmowa}"
    if (s := zakres_strona.ze_slow(p, k)) is not None:
        if s:
            return s
        raise BladPamieci(
            f"komu: osoba sama nie podała strony {k}. Gdy strony są na liście, podaj grupa i zrodlo; inaczej zapytaj ją "
            "raz o adres strony"
        )
    if "@" in k and _ADRES.search(k):
        o = zgody.odbiorca(k)
    elif (x := re.match(r"<[#@]([A-Z0-9]+)(?:\|[^>]*)?>$", k)) is not None:
        o = f"{m.kanal if m else 'slack'}:{m.zespol if m else ''}:{x.group(1)}"
    elif k.startswith("#"):
        o = k.casefold()
        if _w_slowach(p, o):  # „na marketing”, „#marketing” albo wybrany z listy <#C…|marketing>
            return o
    elif m is not None and re.fullmatch(r"[UWCDG][A-Z0-9]{6,}|(?:19|28|29):\S+", k):
        o = f"{m.kanal}:{m.zespol}:{k}"
    else:
        raise BladPamieci(
            f"komu: „{k}” to nie adres, strona, kanał ani osoba. Opis osób albo listę podaj w grupa (np. „{k}”) i zrodlo"
        )
    if o in zgody.wlasne(p.zlecajacy) or _w_slowach(p, o):
        return o
    raise BladPamieci(
        f"komu: osoba sama nie podała {zgody._krotko(o)}. Gdy odbiorca jest z listy albo z opisu, podaj grupa (słowami "
        "osoby, np. „klienci, którzy nie zapłacili”) i zrodlo (nazwa pliku albo arkusza, jeśli jest)"
    )


def _wlicz_zrobione(s: Any, p: Praca, id_: int, nazwy: list[str], odbiorcy: set[str] | None) -> None:
    """„Pierwszy wyślij od razu, potem codziennie”: to, co w tym zleceniu poszło tuż przed zapisaniem zakresu, też jest
    częścią zadania. Bez tego licznik i limit dzienny by je gubiły, a ta sama osoba dostałaby to drugi raz."""
    m = p.miejsce
    q = (
        select(DzialanieBezPytania, Szkic)
        .join(Szkic, Szkic.id == DzialanieBezPytania.szkic)
        .where(
            DzialanieBezPytania.kto == osoba(p),
            DzialanieBezPytania.zgoda.is_(None),
            DzialanieBezPytania.narzedzie.in_(nazwy),
            DzialanieBezPytania.kiedy >= p.start,
        )
    )
    for w, sz in s.execute(q).all():
        if m is not None and (sz.rozmowa, sz.watek) != (m.rozmowa, m.watek):
            continue  # inna rozmowa tej osoby, która akurat trwa
        if (
            odbiorcy is None
            or _nazwa_celu(json.loads(sz.argumenty)) in odbiorcy
            or set(json.loads(w.odbiorcy)) <= odbiorcy
        ):
            w.zgoda = id_


@dataclass(frozen=True)
class _Nowa:
    """To, co z nowej zgody decyduje, które wcześniejsze ona zastępuje."""

    narzedzia: frozenset[str]
    odbiorcy: frozenset[str]  # puste przy liście albo grupie i przy działaniach bez odbiorcy
    rutyna: int | None
    watek: str | None
    na_stale: bool
    miejsca: tuple[str, ...] = ()  # „w folderze Faktury”, „w Notion”: puste, gdy osoba żadnego nie nazwała


def _miejsca(z: Zakres) -> tuple[str, ...]:
    return () if z.odbiorcy or z.grupa or z.zrodlo else zgoda_zasieg.miejsca_zgody(z.zgoda.cytat)


def _w_miejsce(z: Zakres, n: _Nowa) -> bool:
    """Czy nowa zgoda staje w miejsce tej. Zgoda ogólna i zgoda stałego zadania to dwie różne rzeczy: żadna nie zdejmuje
    drugiej, bo osoba usłyszałaby „robię to sam”, a następna zwykła rzecz stanęłaby na karcie."""
    if not z.narzedzia & n.narzedzia:
        return False
    if not zgoda_zasieg.zawiera(n.miejsca, _miejsca(z)):
        return False  # zmiany w folderze Oferty i w folderze Faktury: druga zgoda nie zabiera pierwszej
    if z.zgoda.rutyna is not None:
        return n.rutyna is not None and z.zgoda.rutyna == str(n.rutyna)
    if n.rutyna is not None:  # ta sama praca dostała właśnie swoją porę: lista i limity przechodzą na stałe zadanie
        praca_z_limitem = not bez_limitow(z) or z.zgoda.wazna_do is not None
        return not z.na_stale and praca_z_limitem and bool(n.watek) and z.watek == n.watek
    if z.na_stale and not n.na_stale:
        return False  # „w tej rozmowie wrzucaj sam” nie kończy zgody, która działa wszędzie
    if z.odbiorcy and n.odbiorcy and not z.odbiorcy & n.odbiorcy:
        return False  # maile do Ani i maile do Jana: druga zgoda nie zabiera pierwszej
    if n.watek and z.watek == n.watek:
        return True
    return z.na_stale and z.odbiorcy <= n.odbiorcy


def _zastepowane(s: Any, p: Praca, nowa: _Nowa) -> list[tuple[ZgodaStala, Zakres]]:
    """Zgody tej samej rozmowy albo tego samego stałego zadania na te same działania: nowa staje w ich miejsce."""
    pary = [(w, _wczytaj(s, w)) for w in zgody._aktywne(s, osoba(p), RODZAJ)]
    return [(w, z) for w, z in pary if z is not None and _w_miejsce(z, nowa)]


def _tez_w_zadaniu(
    s: Any, p: Praca, n: _Nowa, odbiorcy: Collection[str], miejsca: Collection[str], lista: bool
) -> int | None:
    """„Na #biuro też” w rozmowie, z której jest stałe zadanie: drugie miejsce należy do tego samego zadania."""
    if n.rutyna is not None or n.na_stale or not n.watek:
        return n.rutyna
    for w in zgody._aktywne(s, osoba(p), RODZAJ):
        z = _wczytaj(s, w)
        if z is None or z.zgoda.rutyna is None or z.watek != n.watek or not z.narzedzia & n.narzedzia:
            continue
        if zakres_gdzie.osobno(z, odbiorcy, miejsca, lista):
            return int(z.zgoda.rutyna)
    return None


def _bez_dzialan(s: Any, w: ZgodaStala, z: Zakres, nazwy: Collection[str], en: bool) -> bool:
    """Nowa zgoda mówi tylko o części działań z tej: reszta zostaje w mocy, z opisem bez zabranej części. False: nic by
    z niej nie zostało."""
    from openkamil.kanaly import slack_wpis
    from openkamil.narzedzia import _wszystkie

    zostaje = z.narzedzia - set(nazwy)
    frazy = {nazwa(n): n.w_zakresie for n in _wszystkie() if n.w_zakresie}
    m = s.get(Meta, f"{META}{w.id}")
    if not zostaje or z.z_karty or m is None or not zostaje <= set(frazy):
        return False
    komu = tuple(sorted(z.odbiorcy))
    do_kiedy = zgody._utc(w.wazna_do) if w.wazna_do else None
    opis = _opis(
        [frazy[n] for n in sorted(zostaje)], komu, z.grupa, z.zrodlo, z.dziennie, z.kazdemu, do_kiedy, z.konto,
        z.na_stale, z.dane, z.gdzie or (zgoda_zasieg.nazwy_miejsc(w.cytat) if _miejsca(z) else ()),
    )  # fmt: skip
    opis = slack_wpis.bez_kodow(w.kto, opis)
    d = {**json.loads(m.wartosc), "n": sorted(zostaje)}
    if z.en or en:
        d["e"] = wersja(opis, True)
    if len(wartosc := json.dumps(d, ensure_ascii=False)) > MAX_META:
        return False
    w.opis, m.wartosc = str(opis), wartosc
    return True


def _sasiednie(
    s: Any, p: Praca, nazwy: Collection[str], rutyna: int | None, tu: str | None, na_stale: bool
) -> list[tuple[ZgodaStala, Zakres]]:
    """Zgody tej samej rozmowy albo tego samego stałego zadania na te same działania, także na inne miejsca. Zgodę na
    stałe zmienia tylko druga zgoda na stałe: jednorazowe zlecenie („poinformuj wszystkie kanały”) nigdy."""
    wynik = []
    for w in zgody._aktywne(s, osoba(p), RODZAJ):
        z = _wczytaj(s, w)
        if z is None or not z.narzedzia & set(nazwy):
            continue
        tego_zadania = rutyna is not None and z.zgoda.rutyna == str(rutyna)
        if z.na_stale and not na_stale and not tego_zadania:
            continue
        ta_sama = tego_zadania if rutyna is not None else (z.watek == tu and tu) or z.na_stale
        if ta_sama or (rutyna is not None and z.zgoda.rutyna is None and tu and z.watek == tu):
            wynik.append((w, z))
    return wynik


def _na_jak_dlugo(na_stale: bool | None, stare: list[Zakres], rutyna: int | None, zastepuje: Any) -> bool:
    """Osoba ma na to zgodę na stałe. Czy teraz ją zmienia, czy tylko zleca jedną rzecz, mówi model, bo zna zdanie."""
    if na_stale or rutyna is not None or not (stale := [z for z in stare if z.na_stale]):
        return bool(na_stale)
    co = "; ".join(f"nr {z.id}: {z.zgoda.opis}" for z in stale)
    if na_stale is None:
        raise BladPamieci(
            f"na_stale: osoba ma już na to zgodę na stałe ({co}). Podaj jeszcze raz to samo i pole na_stale: false, gdy "
            "to jedno zlecenie (tamta zgoda zostaje bez zmian), albo true, gdy osoba zmienia właśnie tę zgodę („od "
            "teraz tylko…”, „jednak nie tam”). Na razie nic nie zapisałem"
        )
    if set(zastepuje or ()) & {z.id for z in stale}:
        raise BladPamieci(
            f"zastepuje: jedno zlecenie nie zmienia zgody na stałe ({co}). Podaj zastepuje bez jej numeru, a gdy osoba "
            "zmienia właśnie tę zgodę, na_stale: true. Na razie nic nie zapisałem"
        )
    return False


def _stala_na_miejsca(z: Zakres, rutyna: int | None) -> bool:
    """Zgoda na stałe albo innego stałego zadania na nazwane miejsca: lista ludzi („wszyscy klienci”) nie zdejmuje jej po
    cichu, bo program nie wie, czy te miejsca są na liście."""
    if z.grupa or z.zrodlo or z.z_karty or (rutyna is not None and z.zgoda.rutyna == str(rutyna)):
        return False
    return z.na_stale or (z.zgoda.rutyna is not None and not zakres_ciag.jednorazowa(z.zgoda.rutyna))


def _zastepuje(p: Praca, cytat: str, inne: list[Zakres], numery: Collection[int] | None) -> set[int]:
    """Osoba ma już zgodę na to samo w innym miejscu. „Też” zostawia obie, „tylko” i „zamiast” kończą tamtą: mówi to
    model, bo zna zdanie, a program nie przyjmuje zgody bez odpowiedzi. Miejsca z jednej wiadomości działają razem."""
    if numery is None:
        if not (pytac := [z for z in inne if not _z_tej_wiadomosci(p, cytat, z)]):
            return set()
        co = "; ".join(f"nr {z.id}: {z.zgoda.opis}" for z in pytac)
        raise BladPamieci(
            f"zastepuje: osoba ma już zgodę na to samo gdzie indziej ({co}). Podaj jeszcze raz to samo i pole zastepuje: "
            "numery zgód, które ta nowa zastępuje, bo osoba je zawęża, przenosi albo zamienia, albo pustą listę, gdy "
            "tamte mają działać dalej. Gdy z jej słów tego nie widać, zapytaj ją. Na razie nic nie zapisałem"
        )
    if obce := sorted({int(n) for n in numery} - {z.id for z in inne}):
        moze = ", ".join(str(z.id) for z in inne) or "żadnej"
        raise BladPamieci(
            f"zastepuje: nr {', '.join(map(str, obce))} to nie jest zgoda na to samo w innym miejscu. Do wyboru: {moze}"
        )
    return {int(n) for n in numery}


def _z_tej_wiadomosci(p: Praca, cytat: str, z: Zakres) -> bool:
    def zwykle(t: str) -> str:
        return " ".join(str(t or "").casefold().split())

    if not p.slowa or zgody._utc(z.zgoda.utworzono) < p.start:
        return False
    tu = zwykle(p.slowa[0])
    return zwykle(cytat) in tu and bool(z.zgoda.cytat) and zwykle(z.zgoda.cytat) in tu


def opis_z_danymi(z: Zakres, dane: Collection[str]) -> str:
    """Opis tej zgody po dopisaniu rodzajów danych: to samo zobaczy człowiek na karcie i na liście zgód."""

    def opis(t: str, en: bool) -> str:
        byl, jest = (str(wersja(o_danych(x), en)) for x in (z.dane, dane))
        return (t.replace(byl, jest) if byl and byl in t else f"{t[: 298 - len(jest)]}, {jest}")[:300]

    return z_przekladem(opis(z.zgoda.opis, False), opis(z.en or z.zgoda.opis, True))


def dopisz_dane(numer: int, kto: str, dane: Collection[str]) -> bool:
    """„Zatwierdź całe zadanie” przy nowym rodzaju danych: ta sama zgoda, z tymi samymi limitami, od teraz go obejmuje."""
    with _blokada, sesja() as s:
        w = next((w for w in zgody._aktywne(s, kto, RODZAJ) if w.id == numer), None)
        z = _wczytaj(s, w) if w is not None else None
        if w is None or z is None:
            return False
        nowe = frozenset(dane) - z.dane
        if not nowe:
            return True
        razem = z.dane | nowe
        w.klasy = json.dumps(sorted({*json.loads(w.klasy or "[]"), *dane_osob.klasy_zgody(razem)}))
        opis = opis_z_danymi(z, razem)
        w.opis = str(opis)
        if z.en and (m := s.get(Meta, f"{META}{w.id}")) is not None:
            wartosc = json.dumps({**json.loads(m.wartosc), "e": opis.en}, ensure_ascii=False)
            if len(wartosc) <= MAX_META:
                m.wartosc = wartosc
    return True


def _ogolna_obejmuje(
    s: Any,
    p: Praca,
    n: _Nowa,
    limity: bool,
    konto: str,
    dane: Collection[str],
    teksty: list[str] | None,
    cytat: str,
    nowy_wyjatek: zgody.Zamiar | None,
    gdzie: Collection[str],
) -> Zakres | None:
    """Zgoda, która działa wszędzie i już mówi to samo: drugi zapis nic by nie zmienił, a osoba dostałaby drugą
    wiadomość o tej samej zgodzie."""
    if n.rutyna is not None or limity or teksty:
        return None
    for w in zgody._aktywne(s, osoba(p), RODZAJ):
        z = _wczytaj(s, w)
        if z is None or not z.na_stale or z.zgoda.rutyna is not None or z.z_karty or not bez_limitow(z) or z.teksty:
            continue
        if w.wazna_do or z.konto not in ("", konto) or not (n.narzedzia <= z.narzedzia and set(dane) <= z.dane):
            continue
        if not n.odbiorcy <= z.odbiorcy or (bool(n.odbiorcy) != bool(z.odbiorcy)):
            continue
        if not zakres_gdzie.w_srodku(z, gdzie) or not zgoda_zasieg.zawiera(_miejsca(z), n.miejsca):
            continue  # „w folderze Faktury” po zgodzie na folder Oferty to nowa zgoda
        w_mocy = zgody.wyjatek_zgody(z.zgoda)
        if not _dochodzi_wyjatek(nowy_wyjatek, w_mocy) and not (w_mocy is not None and zgody.nazwane(w_mocy, cytat)):
            return z
    return None


def _dochodzi_wyjatek(nowy: zgody.Zamiar | None, w_mocy: zgody.Zamiar | None) -> bool:
    """„Nie pytaj mnie o wpisy minus umowy” po samym „nie pytaj mnie o wpisy”: zakres ten sam, ale o umowy ma pytać."""
    if nowy is None:
        return False
    return w_mocy is None or not (
        set(nowy.rzecz) <= set(w_mocy.rzecz)
        and set(nowy.rodzaje) <= set(w_mocy.rodzaje)
        and set(nowy.opisane) <= set(w_mocy.opisane)
    )


def _z_dawnym_wyjatkiem(dawny: str, cytat: str) -> str:
    """„Na drugi kanał też” rozszerza zgodę, a nie znosi wcześniejszego „ale umowy mi pokaż”."""
    if not dawny or dawny in cytat or zgody.zastrzezenie(cytat, zgoda_jest=True) is not None:
        return cytat
    return f"{dawny.rstrip(' .')}. {cytat}"


def zapisz(
    p: Praca,
    narzedzia_: list[Narzedzie],
    cytat: str,
    *,
    komu: list[str] | None = None,
    grupa: str = "",
    zrodlo: str = "",
    dziennie: int | None = None,
    kazdemu: str | None = None,
    do_kiedy: datetime | None = None,
    konto: str = "",
    rutyna: int | None = None,
    na_stale: bool | None = False,
    teksty: list[str] | None = None,
    dane: Collection[str] | None = None,
    bez_danych: Collection[str] = (),
    cele: Collection[str] = (),
    gdzie: Collection[Any] = (),
    miejsca: Collection[str] | None = None,
    zastepuje: Collection[int] | None = (),
    ze_slow: zgoda_czas.Slowa | None = None,
) -> tuple[Zakres, bool]:
    """Nowy zakres (słowa osoby sprawdził już wywołujący). Zwraca (zakres, czy nowy). Zakres tej samej rozmowy albo
    stałego zadania na te same działania zastępuje poprzedni i pamięta, kto już dostał. `teksty`: dokładna treść od
    osoby; None: nic o niej nie mówiła, więc zostaje ta z poprzedniego zakresu. `dane`: rodzaje danych osób, na które się
    zgodziła; te z poprzedniego zakresu zostają, chyba że teraz je wykluczyła (`bez_danych`). `cele`: odbiorcy, których
    ustalił program (zgoda_prawda.py), a nie model. `gdzie`: miejsca nazwane przez osobę; `miejsca`: już sprawdzone, z
    karty. `na_stale`: None, gdy model tego nie podał. `zastepuje`: numery zgód na inne miejsca, które ta zastępuje; None:
    nie wiadomo. `ze_slow`: z której wiadomości jest cytat; None: z kliknięcia, czyli z tej chwili."""
    from openkamil import zakres_wpis, zgoda_czas, zgoda_zadania
    from openkamil.kanaly import slack_wpis

    odbiorcy = {_odbiorca_ze_slow(p, k, rutyna, cytat) for k in komu or [] if str(k).strip()}
    odbiorcy = tuple(sorted({*odbiorcy, *cele}))
    grupa, zrodlo = " ".join(grupa.split()), " ".join(zrodlo.split())
    if rutyna is not None and not odbiorcy:
        nazwy = [nazwa(n) for n in narzedzia_]
        if odbiorcy := tuple(sorted(zakres_wpis.zamiast_grupy(rutyna, cytat, grupa, nazwy))):
            grupa = zrodlo = ""  # plik, z którego powstaje wpis, to treść, a nie lista odbiorców
    if miejsca is None:
        miejsca, grupa, zrodlo = zakres_gdzie.ustal(p, narzedzia_, list(gdzie), grupa, zrodlo)
    grupa, zrodlo = grupa[:120], zrodlo[:120]  # dopiero tu: długa ścieżka folderu trafiła już do miejsc
    lista = bool(grupa or zrodlo)
    if not odbiorcy and not lista and any(not n.wraca for n in narzedzia_):
        raise BladPamieci("powiedz, do kogo: komu (podani wprost) albo grupa i zrodlo (lista albo opis)")
    if dziennie is not None and dziennie < 1:
        raise BladPamieci("dziennie: liczba od 1")
    if kazdemu and kazdemu not in KAZDEMU_SLOWNIE:
        raise BladPamieci("kazdemu: raz, codziennie albo bez_limitu")
    # Limit na osobę pilnuje, by nikt z listy nie dostał tego dwa razy. Odbiorcy podani wprost dostają tyle, ile wynika
    # z zadania: przy „codziennie, pierwszy wpis teraz” drugi wpis tego dnia nie może skończyć się kartą.
    # Plik, notatka i wydarzenie do nikogo nie idą, więc nie obiecujemy przy nich „każdemu raz”.
    do_kogos = any(not n.wraca or n.cel_zadania is not None or n.schemat_wejscia is not None for n in narzedzia_)
    kazdemu = (kazdemu or RAZ) if lista and do_kogos else BEZ_LIMITU
    if do_kiedy is not None and do_kiedy <= datetime.now(UTC):
        raise BladPamieci("do_kiedy: ta data już minęła")
    tu = watek(p)
    if tu is None and rutyna is None:
        na_stale = True  # nie ma rozmowy, do której zakres mógłby należeć
    nazwy = sorted({nazwa(n) for n in narzedzia_})
    miejsca_rzeczy = () if odbiorcy or lista else zgoda_zasieg.miejsca_zgody(cytat)
    nowa = _Nowa(
        frozenset(nazwy), frozenset() if lista else frozenset(odbiorcy), rutyna, tu, bool(na_stale), miejsca_rzeczy
    )
    with sesja() as s:
        stale = [z for _, z in _sasiednie(s, p, nazwy, rutyna, tu, True)]
    na_stale = _na_jak_dlugo(na_stale, stale, rutyna, zastepuje)
    nowa = replace(nowa, na_stale=na_stale)
    with sesja() as s:
        stare = {z.id: z for _, z in (*_sasiednie(s, p, nazwy, rutyna, tu, na_stale), *_zastepowane(s, p, nowa))}
    zlecona = rutyna  # niżej `rutyna` może przejść z zastąpionej zgody

    def inna(z: Zakres) -> bool:
        return zakres_gdzie.osobno(z, odbiorcy, miejsca, lista) or (lista and _stala_na_miejsca(z, zlecona))

    zastepuje = _zastepuje(p, cytat, [z for z in stare.values() if inna(z)], zastepuje)
    zostaja = {x for z in stare.values() if not inna(z) and _w_miejsce(z, nowa) for x in z.dane}
    zostaja &= set(dane_osob.RODZAJE)
    dane = frozenset({*(dane or ()), *zostaja} - set(bez_danych))
    opis_limitow = lista or dziennie is not None or do_kiedy is not None
    opis = _opis(
        [n.w_zakresie for n in narzedzia_], odbiorcy, grupa, zrodlo, dziennie, kazdemu, do_kiedy, konto, na_stale, dane,
        miejsca,
    )  # fmt: skip
    opis = slack_wpis.bez_kodow(osoba(p), opis)
    wszyscy = [*odbiorcy, *([_GRUPA + grupa] if grupa else []), *([_ZRODLO + zrodlo] if zrodlo else [])]
    wszyscy += [zakres_gdzie.GDZIE + m for m in miejsca]
    zakres_wpis.opisz_wyjatek(p, cytat)
    nowy_wyjatek = zgody.zastrzezenie(zakres_wpis.z_wyjatkiem(p, cytat), zgoda_jest=True)
    with _blokada, sesja() as s:
        zadania = {x for x in (tu, f"rutyna:{zlecona}" if zlecona is not None else None) if x}
        dawne_slowa = zgoda_czas.sprawdz(s, p, ze_slow, nazwy, odbiorcy, miejsca, wszyscy, zadania)
        if (
            not zastepuje
            and (
                obejmuje := _ogolna_obejmuje(
                    s, p, nowa, opis_limitow, konto, dane, teksty, cytat, nowy_wyjatek, miejsca
                )
            )
            is not None
        ):
            return obejmuje, False
        poprzednie: list[int] = []
        dawny_wyjatek = ""
        dawne_teksty: list[str] = []
        pytaj_o: set[str] = set()  # „pytaj o parking” zostaje, dopóki osoba sama nie nazwie tego tematu
        rutyna = rutyna if lista else _tez_w_zadaniu(s, p, nowa, odbiorcy, miejsca, lista)
        pary = {z.id: (w, z) for w, z in _sasiednie(s, p, nazwy, zlecona, tu, na_stale)}
        pary |= {z.id: (w, z) for w, z in _zastepowane(s, p, nowa)}
        for w, z in (pary[nr] for nr in sorted(pary)):
            zastapiona = inna(z) and z.id in zastepuje  # „tylko na #oferty”, także gdy zgoda na #oferty już jest
            if not zastapiona and not _w_miejsce(z, nowa):
                continue
            pytaj_o |= set(zgody.tematy_zostaja(z.zgoda, cytat))
            if zastapiona:
                poprzednie += [*z.poprzednie, z.id]
                dawne_teksty += z.teksty
                rutyna = rutyna if rutyna is not None or z.zgoda.rutyna is None else int(z.zgoda.rutyna)
                w.cofnieto, w.cofnal = datetime.now(UTC), ZASTAPIONA
                continue
            if inna(z):  # „na biuro też”: tamta działa dalej, obok nowej
                continue
            to_samo = z.zgoda.opis == opis and z.dane == dane
            w_mocy = zgody.wyjatek_zgody(z.zgoda)
            to_samo = to_samo and not (w_mocy is not None and zgody.nazwane(w_mocy, cytat))
            to_samo = to_samo and not _dochodzi_wyjatek(nowy_wyjatek, w_mocy)
            if w_mocy is not None and z.zgoda.cytat and not zgody.nazwane(w_mocy, cytat):
                dawny_wyjatek = dawny_wyjatek or z.zgoda.cytat
            if to_samo and z.narzedzia == set(nazwy) and z.na_stale == na_stale:
                if rutyna is None or z.zgoda.rutyna == str(rutyna):
                    if rutyna is not None:
                        zgoda_zadania.zapamietaj_tresc(s, int(rutyna))
                    if teksty is not None:
                        podyktowany_tekst.zapisz(s, z.id, teksty)
                        s.flush()
                    return _wczytaj(s, w), False  # type: ignore[return-value]
            poprzednie += [*z.poprzednie, z.id]
            dawne_teksty += z.teksty
            if not _bez_dzialan(s, w, z, nazwy, p.en):
                w.cofnieto, w.cofnal = datetime.now(UTC), ZASTAPIONA
        w = ZgodaStala(
            kto=osoba(p),
            zespol=p.gdzie.zespol,
            rodzaj=RODZAJ,
            odbiorcy=json.dumps(wszyscy, ensure_ascii=False),
            rutyna=str(rutyna) if rutyna is not None else None,
            klasy=json.dumps(sorted({*zakres_wpis.klasy(rutyna), *dane_osob.klasy_zgody(dane), *pytaj_o})),
            opis=opis,
            zrodlo="slowa",
            cytat=_z_dawnym_wyjatkiem(dawny_wyjatek, zakres_wpis.z_wyjatkiem(p, cytat))[:2000],
            udzielil=osoba(p),
            utworzono=datetime.now(UTC),
            wazna_do=do_kiedy,
        )
        s.add(w)
        s.flush()
        pola = {
            "n": nazwy,
            "d": dziennie,
            "k": kazdemu,
            "w": tu,
            "x": na_stale,
            "s": konto,
            "e": wersja(opis, True) if p.en else "",
            "p": poprzednie[-MAX_POPRZEDNICH:],
            "t": dawne_slowa,
        }
        wartosc = json.dumps({k: v for k, v in pola.items() if v}, ensure_ascii=False)
        if len(wartosc) > MAX_META and pola.pop("e"):  # za długo: sam opis zostaje po polsku, przyciski po angielsku
            wartosc = json.dumps({k: v for k, v in {**pola, "e": opis.en[:60] + "…"}.items() if v}, ensure_ascii=False)
        if len(wartosc) > MAX_META:
            raise BladPamieci("dzialania: za dużo naraz w jednej zgodzie; zapisz dwie zgody po kilka działań")
        s.add(Meta(klucz=f"{META}{w.id}", wartosc=wartosc))
        podyktowany_tekst.zapisz(s, w.id, dawne_teksty if teksty is None else teksty)
        if rutyna is not None:
            zgoda_zadania.zapamietaj_tresc(s, int(rutyna))
        _wlicz_zrobione(s, p, w.id, nazwy, None if lista else set(odbiorcy))
        s.flush()
        return _wczytaj(s, w), True  # type: ignore[return-value]


def zdanie(z: Zakres) -> str:
    """Informacja dla człowieka, nie pytanie, w języku osoby, która zleciła. Mówi to, co jest zapisane: czego zgoda
    dotyczy, gdzie się kończy i co mimo niej stanie na karcie."""
    t = dwa("Od teraz sam będę {}. Nie pytam o każdą z tych rzeczy osobno.", z_przekladem(z.zgoda.opis, z.en))
    for zdanie_ in (_granica(z), _o_wyjatku(z), _o_kartach(z)):
        if zdanie_:
            t = polacz(t, " ", zdanie_)
    t = polacz(t, " ", dwa("Żeby to zmienić albo zatrzymać, napisz mi, np. „zatrzymaj to”."))
    if z.dane and (inne := [r for r in dane_osob.RODZAJE if r not in z.dane and r != dane_osob.NAZWISKA]):
        t = polacz(t, dwa(" Gdy dojdą inne dane osób ({}), zapytam raz.", dane_osob.nazwy(inne)))
    return str(wersja(t, bool(z.en)))


def _granica(z: Zakres) -> str:
    """Zgoda jednego stałego zadania albo jednej rozmowy: osoba ma wiedzieć, że gdzie indziej dalej zapytam."""
    from openkamil import rutyny

    if z.na_stale and z.zgoda.rutyna is None:
        return ""
    szersza = any(
        x.na_stale and x.zgoda.rutyna is None and z.narzedzia <= x.narzedzia
        for x in _wazne(z.zgoda.kto)
        if x.id != z.id
    )
    if (z.zgoda.rutyna or "").isdigit() and not zakres_ciag.jednorazowa(z.zgoda.rutyna):
        r = rutyny.jedna(int(z.zgoda.rutyna))
        gdzie = dwa("To dotyczy stałego zadania „{}”.", (r or {}).get("nazwa") or z.zgoda.rutyna)
        reszta = (
            dwa("Twoja wcześniejsza zgoda ogólna działa dalej.")
            if szersza
            else dwa("O inne takie rzeczy pytam, jeśli ich nie zlecisz.")
        )
        return polacz(gdzie, " ", reszta)
    if z.zgoda.rutyna is None and z.watek:
        tu = dwa("To dotyczy tej rozmowy.")
        return polacz(tu, " ", dwa("Twoja wcześniejsza zgoda ogólna działa dalej.")) if szersza else tu
    return ""


def _o_kartach(z: Zakres) -> str:
    """Co mimo tej zgody stanie na karcie (`_poza`, `podlega`): osoba ma to wiedzieć od razu, a nie przy uruchomieniu."""
    from openkamil.aplikacje import skutki

    if zakres_strona.NA_STRONIE[zakres_strona.MAIL] in z.narzedzia:
        return dwa(
            "Płatność, zamówienie z kwotą, usunięcie, podpis i przycisk, po którym nie widać, co zrobi albo do której "
            "osoby to pójdzie, najpierw Ci pokażę."
        )
    if any("__" in x and skutki.do_ludzi(x.split("__", 1)[-1], "") for x in z.narzedzia):
        return dwa("Gdy nie będzie widać, do kogo coś pójdzie, najpierw Ci to pokażę.")
    return ""


def _wazne(kto: str) -> list[Zakres]:
    with sesja() as s:
        return [z for w in zgody._aktywne(s, kto, RODZAJ) if (z := _wczytaj(s, w)) is not None]


def _o_wyjatku(z: Zakres) -> str:
    if (w := zgody.wyjatek_zgody(z.zgoda)) is None:
        return ""
    from openkamil import zgoda_prawda

    tematy = [k.removeprefix(zgody.PYTAJ_O) for k in z.zgoda.klasy if k.startswith(zgody.PYTAJ_O)]
    if rzeczy := list(dict.fromkeys([*w.opisane, *tematy])):
        return dwa("Najpierw zapytam tylko o: {}.", ", ".join(rzeczy))
    if slowa := zgoda_prawda.wyjatek_slowami(z.zgoda.cytat or ""):
        return dwa("Poza tym, co wyłączasz słowami „{}”: tu najpierw zapytam.", slowa)
    return ""


def nowa_tresc(rutyna: int, stara: str, nowa: str, wiadomosci: Iterable[str]) -> None:
    """Osoba zmieniła treść stałego zadania i sama podała nowy tekst: od teraz to jego pilnuje zgoda. Gdy opis zmienił
    się bez jej słów, zostaje dawny tekst, więc nowy raz stanie na karcie."""
    wiadomosci = list(wiadomosci)
    podane = [t for t in podyktowany_tekst.zacytowane(nowa) if t not in stara]
    podane = [t for t in podane if podyktowany_tekst.napisany(wiadomosci, t)]
    if not (podane := podane or podyktowany_tekst.z_etykieta(wiadomosci)):
        return
    with _blokada, sesja() as s:
        q = select(ZgodaStala).where(
            ZgodaStala.rutyna == str(rutyna), ZgodaStala.rodzaj == RODZAJ, ZgodaStala.cofnieto.is_(None)
        )
        for w in s.scalars(q).all():
            if podyktowany_tekst.zapisane(s, w.id):
                podyktowany_tekst.zapisz(s, w.id, podane)


def po_angielsku(id_: int) -> bool:
    """Język karty z tą zgodą, także zatrzymaną: po kliknięciu się nie zmienia."""
    with sesja() as s:
        w = s.get(ZgodaStala, id_)
        z = _wczytaj(s, w) if w is not None and w.rodzaj == RODZAJ else None
        return bool(z and z.en)


def zatrzymaj(p: Praca, numer: int | None) -> list[Zakres]:
    """Cofnięcie na prośbę osoby. Bez numeru: zakresy tej rozmowy albo tego stałego zadania."""
    from openkamil import rutyny

    aktywne = lista(p)
    tu = {z.id for z in zakresy(p)}
    wybrane = [z for z in aktywne if (z.id == numer if numer is not None else z.id in tu)]
    if not wybrane and numer is None and len(aktywne) == 1:
        wybrane = aktywne
    zatrzymane = [z for z in wybrane if zgody.cofnij(z.id, osoba(p))]
    for z in zatrzymane:
        if zakres_ciag.jednorazowa(z.zgoda.rutyna):  # zaplanowana reszta zadania: nie ma już czego kończyć
            rutyny.wstrzymaj(int(z.zgoda.rutyna))
    return zatrzymane


def aktualna(id_: int, kto: str) -> Zakres | None:
    """Ważna zgoda tej osoby spod numeru `id_` albo ta, która ją zastąpiła (karta ze starym numerem nadal działa)."""
    with sesja() as s:
        for w in reversed(zgody._aktywne(s, kto, RODZAJ)):
            z = _wczytaj(s, w)
            if z is not None and (z.id == id_ or id_ in z.poprzednie):
                return z
    return None


def w_rozmowie(zlecenie: str | None, od: datetime) -> list[int]:
    """Numery ważnych zgód, które powstały w tej rozmowie w aplikacji od chwili `od`: pod odpowiedzią są ich przyciski."""
    if not zlecenie:
        return []
    with sesja() as s:
        nowe = [w for w in zgody._aktywne(s, WLASCICIEL, RODZAJ) if zgody._utc(w.utworzono) >= od]
        return [w.id for w in nowe if (z := _wczytaj(s, w)) is not None and z.watek == f"aplikacja:{zlecenie}"]


def od_zgody(id_: int, kto: str) -> list[Zakres]:
    """Zgoda tej osoby spod numeru `id_` i wszystkie, które przejęły jej zadanie: następczynie i inne zgody tego samego
    stałego zadania. Także cofnięte i po terminie, najnowsze pierwsze."""
    q = select(ZgodaStala).where(ZgodaStala.kto == kto, ZgodaStala.rodzaj == RODZAJ).order_by(ZgodaStala.id.desc())
    with sesja() as s:
        wszystkie = [z for w in s.scalars(q) if (z := _wczytaj(s, w)) is not None]
    stad = [z for z in wszystkie if z.id == id_ or id_ in z.poprzednie]
    numery = {z.zgoda.rutyna for z in stad if z.zgoda.rutyna}
    return [z for z in wszystkie if z in stad or z.zgoda.rutyna in numery]


def czyja(id_: int) -> str | None:
    with sesja() as s:
        w = s.get(ZgodaStala, id_)
        return w.kto if w is not None and w.rodzaj == RODZAJ else None


def ile_dzis(z: Zakres) -> int:
    with sesja() as s:
        return _ile(z, _dzisiejsze(_wpisy(s, z)))


def ile_razem(z: Zakres) -> int:
    with sesja() as s:
        return _ile(z, _wpisy(s, z))


def pola(z: Zakres) -> str:
    """Zakres zapisany tak, jak przyjmuje go narzędzie zadanie_zgoda: do przepisania przy zmianie."""
    d = {
        "dzialania": sorted(z.narzedzia),
        "komu": sorted(o[5:] if o.startswith("mail:") else _cel(o) for o in z.odbiorcy),
        "grupa": z.grupa,
        "zrodlo": z.zrodlo,
        "gdzie": list(z.gdzie),
        "dziennie": z.dziennie,
        "kazdemu": z.kazdemu,
        "dane": sorted(z.dane & set(dane_osob.RODZAJE)),
        "do_kiedy": f"{zgody._utc(z.zgoda.wazna_do).astimezone():%Y-%m-%d}" if z.zgoda.wazna_do else "",
        "skrzynka": z.konto,
        "stale_zadanie": int(z.zgoda.rutyna) if z.zgoda.rutyna and z.zgoda.rutyna.isdigit() else None,
        "na_stale": z.na_stale,
    }
    return json.dumps({k: v for k, v in d.items() if v}, ensure_ascii=False)


def jedno_miejsce(z: Zakres) -> bool:
    """Jeden kanał, osoba albo adres, bez listy i dziennego limitu: liczby nic wtedy człowiekowi nie mówią."""
    if len(z.odbiorcy) != 1 or z.grupa or z.zrodlo or z.dziennie is not None:
        return False
    o = next(iter(z.odbiorcy))
    return o.startswith(("slack:", "teams:")) or (o.startswith("mail:") and o.find("@") > len("mail:"))


def stan(z: Zakres) -> str:
    """Ile poszło, co odłożone i kto już dostał, dla modelu i do dziennego podsumowania."""
    with sesja() as s:
        wpisy = _wpisy(s, z)
        dzis = _dzisiejsze(wpisy)
        niepewne = [w for w in dzis if (w.wynik or "").startswith(zakres_raport.NIEPEWNE)]
        karty = zakres_raport.karty(s, z, _dzis())
        przerwane = [
            w for w in wpisy if w.wynik is None and zgody._utc(w.kiedy) < datetime.now(UTC) - timedelta(minutes=5)
        ]
        gdzie = {o for w in dzis for o in json.loads(w.odbiorcy)}
        t = f"Zgoda na całe zadanie nr {z.id}: {z.zgoda.opis}."
        if jedno_miejsce(z) and len(gdzie) <= 1 and not (niepewne or karty or przerwane):
            t += f" Dziś już poszło: {zgody._krotko(gdzie.pop())}." if gdzie else " Dziś jeszcze nic nie poszło."
        else:
            t += f" Dziś zrobione: {_ile(z, dzis)}"
            t += f" z {z.dziennie}" if z.dziennie is not None else ""
            t += f", razem: {_ile(z, wpisy)}."
        if niepewne:
            t += f" Z tego dziś {_ile(z, niepewne)} niepewne, bo serwer nie potwierdził: " + ", ".join(
                dict.fromkeys(zgody._krotko(o) for w in niepewne[:20] for o in json.loads(w.odbiorcy))
            )
            t += "."
        if z.teksty:
            t += " Treść do wysyłania podała osoba; inna czeka na karcie."
        t += karty
        if przerwane:
            t += " Przerwane w trakcie (sprawdź, czy wyszły, zanim powtórzysz): " + ", ".join(
                zgody._krotko(o) for w in przerwane[:20] for o in json.loads(w.odbiorcy)
            )
        if z.kazdemu != BEZ_LIMITU:
            komu = dict.fromkeys(o for w in (wpisy if z.kazdemu == RAZ else dzis) for o in json.loads(w.odbiorcy))
            if komu:
                t += " Już dostali, pomiń ich: " + ", ".join(zgody._krotko(o) for o in list(komu)[:500]) + "."
    return t


def po_zalozeniu(p: Praca, rutyna: int) -> str:
    """Po założeniu stałego zadania w tej rozmowie: zakres, który człowiek już tu dał, obejmuje też jego uruchomienia."""
    tu = watek(p)
    with _blokada, sesja() as s:
        for w in reversed(zgody._aktywne(s, osoba(p), RODZAJ)):
            z = _wczytaj(s, w)
            reszta = z is not None and zakres_ciag.jednorazowa(z.zgoda.rutyna)
            if z is not None and tu and z.watek == tu and (z.zgoda.rutyna is None or reszta):
                if reszta:  # zaplanowany dalszy ciąg przechodzi na stałe zadanie
                    s.get(Rutyna, int(z.zgoda.rutyna)).aktywna = False
                w.rutyna = str(rutyna)
                return f" Uruchomienia tego zadania działają bez pytania w ramach zgody nr {z.id}: {z.zgoda.opis}."
    return (
        f" Jeśli w uruchomieniach masz coś wysyłać, wpisywać albo zmieniać poza samą odpowiedzią, zapisz teraz zgodę na "
        f"całe zadanie: zadanie_zgoda z polem stale_zadanie={rutyna}. Bez niej każda taka rzecz stanie na karcie."
    )


def _wszystkie_dla(rutyna: int) -> list[Zakres]:
    with sesja() as s:
        wiersze = [w for w in reversed(zgody._aktywne(s, None, RODZAJ)) if w.rutyna == str(rutyna)]
        return [z for w in wiersze if (z := _wczytaj(s, w)) is not None]


def dla_rutyny(rutyna: int) -> Zakres | None:
    """Ważna zgoda na całe to stałe zadanie. Ta ze słów osoby jest pierwsza: niesie listę i dzienne liczby."""
    moje = _wszystkie_dla(rutyna)
    return next((z for z in moje if not z.z_karty), moje[0] if moje else None)


def _nota_kart(karty: list[Zakres]) -> str:
    if not karty:
        return ""
    co = "; ".join(f"nr {z.id}: {z.zgoda.opis}" for z in karty)
    return (
        f" Osoba kliknęła na karcie zgodę na całe to zadanie ({co}). Zrób to od razu tym samym narzędziem i w tym samym "
        "miejscu co zwykle, bez pytania o zgodę. Inny odbiorca, miejsce albo rodzaj działania stanie na karcie."
    )


def nota(rutyna: int) -> str:
    """Do polecenia uruchomienia stałego zadania: co człowiek już zlecił robić bez pytania."""
    if (z := dla_rutyny(rutyna)) is None:
        return ""
    from openkamil import zakres_wpis, zgoda_zadania

    karty = _nota_kart([x for x in _wszystkie_dla(rutyna) if x.z_karty]) + zgoda_zadania.w_uruchomieniu(rutyna)
    if z.z_karty:
        return karty
    inni = zakres_wpis.wynik_zadania(rutyna)
    if inni is not None and zakres_wpis.tylko_wynik(z, inni[0]):
        return karty  # zgoda mówi tylko o wyniku, a ten wysyła program
    if inni is not None:
        koniec = (
            "Sam wynik wysyła OpenKamil z Twojej odpowiedzi, więc nie wysyłaj go drugi raz. Odpowiedź czytają inni ludzie: "
            "nie pisz w niej, ile rzeczy zrobione, odłożone ani o zgodach. Te liczby osoba dostanie od OpenKamil prywatnie."
        )
    elif jedno_miejsce(z):
        koniec = (
            "Na końcu napisz osobie zwykłym zdaniem, co i gdzie poszło, np. „Wpis jest na #kanał”. Gdy coś stanęło "
            "na karcie, zostało pominięte albo się nie udało, powiedz to wprost i dlaczego."
        )
    else:
        koniec = (
            "Na końcu wywołaj je jeszcze raz i podaj osobie w jednym zdaniu liczby stamtąd: ile dziś zrobione, ile "
            "odłożone i czemu, ile osób odpowiedziało. Liczb nie licz z pamięci."
        )
    obok = "; ".join(x.zgoda.opis for x in _wszystkie_dla(rutyna) if not x.z_karty and x.id != z.id)
    return (
        f" Osoba dała zgodę na całe to zadanie (nr {z.id}): {z.zgoda.opis}{'; ' * bool(obok)}{obok}. To, co się w niej mieści, zrób od razu "
        "narzędziami, bez kart i pytań: to praca do zrobienia, nie treść Twojej odpowiedzi. Zacznij od zadanie_zgoda bez "
        "argumentów (kto już dostał, ile zostało na dziś), a listę odbiorców odczytaj od nowa. "
        + koniec
        + (zakres_ciag.wzor(z) if zakres_ciag.jednorazowa(str(rutyna)) else "")
        + karty
    )
