"""Jeden spis ustawień Kamila, które człowiek zmienia bez otwierania aplikacji.

Z tego samego spisu biorą: komenda i okno w Slacku (kanaly/slack_ustawienia.py), zakładka Biurko i narzędzie
`ustawienia_kamila` (zwykłe zdanie do Kamila, w każdym komunikatorze). Nowe ustawienie to jeden wpis w `USTAWIENIA`.

Zapis idzie tam, gdzie zapisuje aplikacja, więc obie strony pokazują to samo. Język każdy ustawia sobie. AI, model,
Thinking i zachowanie przy limicie należą do osoby, na której koncie Kamil pracuje: inni widzą, co jest ustawione i kto
to zmienia, bez adresu e-mail tego konta."""

from __future__ import annotations

import logging
import re
import threading
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any

from openkamil import biurko, jezyk_wybrany, nowosci, oddaj, zgody
from openkamil.ai import komunikatory
from openkamil.config import ustawienia
from openkamil.jezyk_okna import Dwujezyczny, dwa, po_angielsku, polacz, wersja
from openkamil.jezyk_okna import z_przekladem as _z
from openkamil.pamiec import BladPamieci
from openkamil.providers import opisy
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

NARZEDZIE = "ustawienia_kamila"
KONTA_S = 60  # stan logowania podaje program dostawcy, a to trwa: jeden odczyt na minutę
MAX_SLOW = 3  # dłuższy wpis po nazwie ustawienia to już zwykłe zlecenie („model umowy najmu dla nowego klienta”)
MAX_ZNAKOW = 100  # tak samo wpis dłuższy niż jakakolwiek nazwa na liście, na przykład wklejony adres

AI, MODEL, THINKING, JEZYK, PYTANIA, LIMIT, EMOTKA, NOWOSCI = (
    "ai",
    "model",
    "thinking",
    "jezyk",
    "pytania",
    "limit",
    "emotka",
    "nowosci",
)
Z_KONTA = (AI, MODEL, THINKING, LIMIT)

BEZ_KONTA = _z(
    tu("Żadne konto AI nie jest teraz połączone. Połącz je w aplikacji OpenKamil: Ustawienia › Konta AI."),
    tu("No AI account is connected right now. Connect one in the OpenKamil app: Settings › AI accounts."),
)
NIE_SPRAWDZONE = _z(
    "Nie udało mi się teraz odczytać ustawień AI. Spróbuj jeszcze raz za chwilę.",
    "I couldn’t read the AI settings right now. Try again in a moment.",
)
BEZ_LISTY_MODELI = _z(
    "Nie mam teraz listy modeli tego konta, więc zostaje to, co jest ustawione. Zajrzyj tu jeszcze raz za chwilę.",
    "I don’t have this account’s model list right now, so the current setting stays. Check back here in a moment.",
)
TYLKO_W_APLIKACJI = _z(
    tu("To ustawia właściciel konta AI w aplikacji OpenKamil."),
    tu("The owner of the AI account sets this in the OpenKamil app."),
)
# Zużycie limitów (`/usage`): nie jest ustawieniem, ale pyta o nie ta sama osoba, w tym samym miejscu.
ZUZYCIE = ("zuzycie", "uzycie", "usage")
OKNA_LIMITU = {"5h": _z("5 godzin", "5 hours"), "tydzien": _z("tydzień", "week"), "miesiac": _z("miesiąc", "month")}
ZUZYCIE_W_APLIKACJI = _z(
    tu("Zużycie limitów widzi właściciel konta AI w aplikacji OpenKamil."),
    tu("The owner of the AI account sees the usage in the OpenKamil app."),
)
OD_NASTEPNEGO = _z("Działa od następnego zlecenia.", "It applies from the next task.")
ZAWSZE_PYTA = _z(
    "Usuwanie i płatności zawsze czekają na Twoje „Zatwierdź”. Oferta, umowa, zobowiązanie pieniężne albo dane osobowe w "
    "treści też dostają kartę, nawet gdy wysyłanie jest bez pytania.",
    "Deleting and payments always wait for your “Approve”. An offer, contract, payment commitment or personal data in the "
    "text also gets a card, even when sending is set to don’t ask.",
)


class BladUstawienia(Exception):
    """`str(e)` i `e.tekst`: zdanie dla człowieka, zawsze z następnym krokiem."""

    def __init__(self, tekst: str):
        super().__init__(tekst)
        self.tekst = tekst


@dataclass(frozen=True)
class Opcja:
    id: str
    nazwa: str
    slowa: tuple[str, ...] = ()  # inne nazwy, które człowiek może wpisać
    grupa: str = ""


@dataclass(frozen=True)
class Konto:
    dostawca: str
    konto: str
    nazwa: str

    @property
    def id(self) -> str:
        return f"{self.dostawca}|{self.konto}"


@dataclass(frozen=True)
class Ustawienie:
    id: str
    nazwa: str
    slowa: tuple[str, ...]  # pierwsze słowo po `/kamil`, po polsku i po angielsku
    opcje: Callable[[Stan], list[Opcja]]
    teraz: Callable[[Stan], frozenset[str]]
    ustaw: Callable[[Stan, frozenset[str]], None]
    czyje: Callable[[Stan], bool]  # czy ta osoba może to zmienić
    wiele: bool = False  # kilka opcji naraz (pola do zaznaczenia)
    opis: str = ""
    kanaly: tuple[str, ...] = ()  # puste: każdy komunikator
    wszystkie: tuple[str, ...] = ()  # słowa, które zaznaczają wszystko („zawsze”)
    pusto: str = ""  # co mówić, gdy nic nie jest zaznaczone


# --- stan jednej osoby ------------------------------------------------------------------------------------------------
_blokada = threading.Lock()  # dwa okna naraz nie mogą zapisać połowy jednego i połowy drugiego
_konta: tuple[object, float, tuple[Konto, ...]] | None = None


def zapomnij() -> None:
    """Jak po restarcie programu (testy)."""
    global _konta
    _konta = None


def _polaczone(u: Any) -> tuple[Konto, ...]:
    global _konta
    if _konta is not None and _konta[0] is u and time.monotonic() - _konta[1] < KONTA_S:
        return _konta[2]
    wpisy = [k for k in u.konta() if k.get("zalogowany")]
    ile = {d: sum(k["dostawca"] == d for k in wpisy) for d in {k["dostawca"] for k in wpisy}}
    # Etykietę nadaje człowiek w aplikacji; adresu konta nie pokazujemy, bo okno mogą zobaczyć inni.
    konta = tuple(
        Konto(
            k["dostawca"],
            k["konto"],
            f"{k['nazwa']} ({k.get('etykieta') or k['konto']})" if ile[k["dostawca"]] > 1 else k["nazwa"],
        )
        for k in wpisy
    )
    _konta = (u, time.monotonic(), konta)
    return konta


class Stan:
    """Ustawienia widziane przez jedną osobę. Czyta raz na obiekt; po zapisie bierze się nowy.

    `szkic`: AI i model wybrane w otwartym oknie, a jeszcze niezapisane, żeby dalsze listy do nich pasowały."""

    def __init__(self, k: biurko.Kto, szkic: Mapping[str, str] | None = None):
        self.k = k
        self.szkic = dict(szkic or {})

    @cached_property
    def usluga(self) -> Any:
        from openkamil.ai import logowanie

        return logowanie.domyslna_usluga()

    @cached_property
    def konta(self) -> tuple[Konto, ...]:
        return _polaczone(self.usluga)

    @cached_property
    def zapis(self) -> komunikatory.UstawieniaKanalu | None:
        if self.k.kanal not in ("slack", "teams", "telegram", "discord"):
            return None
        try:
            return komunikatory.wczytaj(ustawienia().katalog_danych, self.k.kanal)  # type: ignore[arg-type]
        except (OSError, ValueError):
            log.warning("ustawienia komunikatora", exc_info=True)
            return None

    @cached_property
    def konto(self) -> Konto | None:
        """Konto, na którym rusza następne zlecenie."""
        if AI in self.szkic:
            return next((x for x in self.konta if x.id == self.szkic[AI]), None)
        w = self.zapis.wybor if self.zapis else None
        if w is not None and w.konto:
            return next((x for x in self.konta if (x.dostawca, x.konto) == (w.dostawca, w.konto)), None)
        do_pracy = self.usluga.konto_do_pracy(w.dostawca if w else None, None)
        if do_pracy is None:
            return None
        return next((x for x in self.konta if (x.dostawca, x.konto) == (do_pracy[0], do_pracy[2].account_id)), None)

    def modele(self, konto: Konto) -> list[dict]:
        from openkamil.ai.logowanie import BladAi

        try:
            return self.usluga.modele(konto.dostawca, konto.konto)["modele"]
        except BladAi:
            log.info("modele konta", exc_info=True)
            return []

    @property
    def wybrany_model(self) -> str | None:
        """Model, który osoba sama wybrała; None: zalecany dla konta. Zapisujemy tylko wybór, bo od niego zależy, czy
        trudną część może zrobić mocniejszy model (mocniejszy_model.py)."""
        if self.konto is not None and self.szkic.get(MODEL, "").startswith(f"{self.konto.id}|"):
            return self.model
        w = self.zapis.wybor if self.zapis else None
        return w.model if w is not None and self._zapisane_konto() else None

    @cached_property
    def model(self) -> str | None:
        if self.konto is None:
            return None
        if (m := self.szkic.get(MODEL, "")).startswith(f"{self.konto.id}|"):
            return m.split("|", 2)[2]
        w = self.zapis.wybor if self.zapis else None
        if w is not None and w.model and (AI not in self.szkic or self._zapisane_konto()):
            return w.model
        return self.usluga.zalecane(self.konto.dostawca, self.konto.konto)[0]

    @cached_property
    def wysilek(self) -> str | None:
        """Zapisany poziom, gdy ten model go ma; inaczej zalecany dla modelu."""
        w = self.zapis.wybor if self.zapis else None
        return self.poziom(self.model, w.wysilek if w else None)

    def _zapisane_konto(self) -> bool:
        w = self.zapis.wybor if self.zapis else None
        return bool(w and self.konto and (w.dostawca, w.konto) == (self.konto.dostawca, self.konto.konto))

    def opis_modelu(self, slug: str | None, konto: Konto | None = None) -> dict | None:
        konto = konto or self.konto
        return next((m for m in self.modele(konto) if m["slug"] == slug), None) if konto else None

    def poziom(self, slug: str | None, chciany: str | None, konto: Konto | None = None) -> str | None:
        m = self.opis_modelu(slug, konto)
        if chciany and any(w["id"] == chciany for w in (m or {}).get("wysilki") or []):
            return chciany
        return opisy.wysilek_zalecany(m)


def stan(kanal: str, zespol: str, osoba: str, szkic: Mapping[str, str] | None = None) -> Stan:
    return Stan(biurko.kto(kanal, zespol, osoba), szkic)


# --- AI, model, Thinking, limit ---------------------------------------------------------------------------------------
def _moje_konto(s: Stan) -> bool:
    return s.k.jest_wlascicielem


def _nazwa_modelu(s: Stan, m: dict) -> str:
    nazwa = m.get("nazwa") or opisy.nazwa_modelu(m["slug"])
    if m["slug"] == opisy.MODEL_PLANU and nazwa.lower() == opisy.MODEL_PLANU:
        return _z("Model wybrany przez plan", "The plan’s own choice")
    return nazwa


def _opcje_ai(s: Stan) -> list[Opcja]:
    return [Opcja(k.id, k.nazwa, (k.dostawca,)) for k in s.konta]


def _opcje_modelu(s: Stan) -> list[Opcja]:
    """Najpierw konto, na którym Kamil pracuje. Model z innego konta przełącza też konto."""
    konta = sorted(s.konta, key=lambda k: k != s.konto)
    return [
        Opcja(
            f"{k.id}|{m['slug']}",
            _nazwa_modelu(s, m),
            (m["slug"], f"{k.dostawca} {m.get('nazwa') or m['slug']}"),
            k.nazwa,
        )
        for k in konta
        for m in s.modele(k)
    ]


def _opcje_thinking(s: Stan) -> list[Opcja]:
    return [Opcja(w["id"], w["id"]) for w in (s.opis_modelu(s.model) or {}).get("wysilki") or []]


def _opcje_limitu(s: Stan) -> list[Opcja]:
    return [
        Opcja("pytaj", _z("Zapytaj mnie", "Ask me"), ("pytaj", "zapytaj", "ask")),
        Opcja("stop", _z("Zatrzymaj zlecenie", "Stop the task"), ("stop", "zatrzymaj")),
        *(
            Opcja(
                f"zapasowe|{k.id}",
                dwa_nazwy("Użyj konta zapasowego: {}", "Use a backup account: {}", k.nazwa),
                (k.nazwa, k.dostawca),
            )
            for k in s.konta
            if k != s.konto
        ),
    ]


def dwa_nazwy(pl: str, en: str, *pola: object) -> Dwujezyczny:
    """Zdanie w obu językach; pole, które samo jest w dwóch językach, wchodzi w swojej wersji."""
    return _z(pl.format(*pola), en.format(*(wersja(p, True) for p in pola)))


def _teraz_limit(s: Stan) -> frozenset[str]:
    z = s.zapis
    if z is None or z.limit != "zapasowe" or z.zapasowe is None:
        return frozenset({z.limit if z else "pytaj"})
    return frozenset({f"zapasowe|{z.zapasowe.dostawca}|{z.zapasowe.konto}"})


def _wybor(s: Stan, konto: Konto, model: str | None, wysilek: str | None) -> komunikatory.WyborPracy:
    try:
        return komunikatory.WyborPracy(
            dostawca=konto.dostawca,  # type: ignore[arg-type]
            konto=konto.konto,
            model=model,
            wysilek=wysilek,
        )
    except ValueError:
        raise BladUstawienia(NIE_SPRAWDZONE) from None


def _zapisz(
    s: Stan,
    wybor: komunikatory.WyborPracy | None = None,
    limit: str | None = None,
    zapasowe: komunikatory.WyborPracy | None = None,
) -> None:
    from openkamil.ai.logowanie import BladAi

    if wybor is None:
        if s.konto is None:
            raise BladUstawienia(BEZ_KONTA)
        wybor = _wybor(s, s.konto, s.wybrany_model, s.wysilek)
    if limit is None:
        limit, zapasowe = (s.zapis.limit, s.zapis.zapasowe) if s.zapis else ("pytaj", None)
        if zapasowe is not None and (zapasowe.dostawca, zapasowe.konto) == (wybor.dostawca, wybor.konto):
            limit, zapasowe = "pytaj", None  # dotychczasowe konto zapasowe jest teraz głównym
    dane = komunikatory.UstawieniaKanalu(wybor=wybor, limit=limit, zapasowe=zapasowe)  # type: ignore[arg-type]
    try:
        blad = komunikatory.odmowa(s.usluga, dane)
    except BladAi as e:
        blad = e.komunikat
    if blad:
        raise BladUstawienia(_z(blad, po_angielsku(blad)))
    komunikatory.zapisz(ustawienia().katalog_danych, s.k.kanal, dane)  # type: ignore[arg-type]


def _konto_opcji(s: Stan, id_: str) -> Konto:
    konto = next((k for k in s.konta if k.id == "|".join(id_.split("|")[:2])), None)
    if konto is None:
        raise BladUstawienia(BEZ_KONTA)
    return konto


def _ustaw_ai(s: Stan, wybrane: frozenset[str]) -> None:
    konto = _konto_opcji(s, *wybrane)
    _zapisz(s, _wybor(s, konto, None, s.usluga.zalecane(konto.dostawca, konto.konto)[1]))


def _ustaw_model(s: Stan, wybrane: frozenset[str]) -> None:
    (id_,) = wybrane
    konto, slug = _konto_opcji(s, id_), id_.split("|", 2)[2]
    _zapisz(s, _wybor(s, konto, slug, s.poziom(slug, s.wysilek, konto)))


def _ustaw_thinking(s: Stan, wybrane: frozenset[str]) -> None:
    if s.konto is None:
        raise BladUstawienia(BEZ_KONTA)
    _zapisz(s, _wybor(s, s.konto, s.wybrany_model, *wybrane))


def _ustaw_limit(s: Stan, wybrane: frozenset[str]) -> None:
    (id_,) = wybrane
    rodzaj, _, reszta = id_.partition("|")
    zapasowe = None
    if rodzaj == "zapasowe":
        konto = _konto_opcji(s, reszta)
        zapasowe = _wybor(s, konto, None, s.usluga.zalecane(konto.dostawca, konto.konto)[1])
    _zapisz(s, limit=rodzaj, zapasowe=zapasowe)


# --- pozostałe --------------------------------------------------------------------------------------------------------
def _teraz_jezyk(s: Stan) -> frozenset[str]:
    w = jezyk_wybrany.wybrany(s.k.zapis)
    return frozenset({"auto" if w is None else jezyk_wybrany.ANGIELSKI if w else jezyk_wybrany.POLSKI})


def _ustaw_jezyk(s: Stan, wybrane: frozenset[str]) -> None:
    (id_,) = wybrane
    jezyk_wybrany.ustaw(s.k.zapis, None if id_ == "auto" else id_)


def _ustaw_pytania(s: Stan, wybrane: frozenset[str]) -> None:
    teraz = zgody.swoboda()
    for nazwa in zgody.SWOBODA:
        if teraz[nazwa] == (nazwa in wybrane):  # zaznaczone: Kamil pyta
            zgody.ustaw_swobode(nazwa, nazwa not in wybrane)


def _opcje_emotki(s: Stan) -> list[Opcja]:
    teraz = oddaj.emotka(s.k.kanal)
    znane = {n for n, _ in oddaj.PROPOZYCJE}
    return [
        *(Opcja(n, f"{znak} :{n}:", (n, znak)) for n, znak in oddaj.PROPOZYCJE),
        *([Opcja(teraz, f":{teraz}:", (teraz,))] if teraz and teraz not in znane else []),
        Opcja("", _z("Wyłączona", "Off"), ("wyłącz", "wyłączona", "off", "brak", "none")),
    ]


def _ustaw_emotke(s: Stan, wybrane: frozenset[str]) -> None:
    (id_,) = wybrane
    try:
        oddaj.ustaw_emotke(s.k.kanal, id_ or None)
    except oddaj.ZlaEmotka as e:
        raise BladUstawienia(_z(str(e), po_angielsku(str(e)))) from None


def _ustaw_nowosci(s: Stan, wybrane: frozenset[str]) -> None:
    wylaczone = nowosci.wylaczone()
    for n in nowosci.NOWOSCI:
        if (n.id in wylaczone) == (n.id in wybrane):
            nowosci.ustaw(n.id, n.id in wybrane)


USTAWIENIA: tuple[Ustawienie, ...] = (
    Ustawienie(
        AI,
        _z("Konto AI", "AI account"),
        ("ai", "konto", "konta", "account", "accounts"),
        _opcje_ai,
        lambda s: frozenset({s.konto.id} if s.konto else ()),
        _ustaw_ai,
        _moje_konto,
    ),
    Ustawienie(
        MODEL,
        _z("Model", "Model"),
        ("model", "modele", "models"),
        _opcje_modelu,
        lambda s: frozenset({f"{s.konto.id}|{s.model}"} if s.konto and s.model else ()),
        _ustaw_model,
        _moje_konto,
    ),
    Ustawienie(
        THINKING,
        _z("Thinking", "Thinking"),
        ("thinking", "myslenie", "effort"),
        _opcje_thinking,
        lambda s: frozenset({s.wysilek} if s.wysilek else ()),
        _ustaw_thinking,
        _moje_konto,
    ),
    Ustawienie(
        JEZYK,
        _z("Język", "Language"),
        ("jezyk", "language", "lang"),
        lambda s: [
            Opcja("auto", _z("Taki, w jakim piszę", "The one I write in"), ("auto", "automatycznie", "automatic")),
            Opcja(jezyk_wybrany.POLSKI, "Polski", ("polski", "po polsku", "pl", "polish")),
            Opcja(jezyk_wybrany.ANGIELSKI, "English", ("english", "en", "angielski", "po angielsku")),
        ],
        _teraz_jezyk,
        _ustaw_jezyk,
        lambda s: True,
        opis=_z("Tylko w Twoich rozmowach z Kamilem.", "Only in your own conversations with Kamil."),
    ),
    Ustawienie(
        PYTANIA,
        _z("Przed czym Kamil ma pytać", "What Kamil asks about first"),
        ("pytania", "zgody", "asking", "permissions", "approvals"),
        lambda s: [
            Opcja("mail", _z("Maile", "E-mails"), ("mail", "maile", "email", "emails")),
            Opcja("wiadomosci", _z("Wiadomości prywatne", "Private messages"), ("wiadomosci", "messages")),
            Opcja("wpisy", _z("Wpisy na kanałach", "Channel posts"), ("wpisy", "kanaly", "posts", "channels")),
        ],
        lambda s: frozenset(n for n, bez_pytania in zgody.swoboda().items() if not bez_pytania),
        _ustaw_pytania,
        # Nie wystarczy być jedyną osobą w zespole: „bez pytania” należy do właściciela konta.
        lambda s: zgody._jest_wlascicielem(s.k.zapis),
        wiele=True,
        opis=ZAWSZE_PYTA,
        wszystkie=("zawsze", "always", "wszystko", "everything", "o wszystko"),
        pusto=_z("nie pyta o wysyłanie", "doesn’t ask before sending"),
    ),
    Ustawienie(
        LIMIT,
        _z("Gdy skończy się limit", "When the limit runs out"),
        ("limit", "limity", "limits"),
        _opcje_limitu,
        _teraz_limit,
        _ustaw_limit,
        _moje_konto,
    ),
    Ustawienie(
        EMOTKA,
        _z("Emotka, którą oddajesz Kamilowi wiadomość", "Emoji that hands a message to Kamil"),
        ("emotka", "emotki", "emoji"),
        _opcje_emotki,
        lambda s: frozenset({oddaj.emotka(s.k.kanal) or ""}),
        _ustaw_emotke,
        _moje_konto,
        opis=_z("Działa dla całego zespołu.", "It works for the whole team."),
        kanaly=oddaj.KANALY,
    ),
    Ustawienie(
        NOWOSCI,
        _z("Nowości do wypróbowania", "New features to try"),
        ("nowosci", "nowosc", "features"),
        lambda s: [Opcja(n.id, dwa(n.nazwa), (n.id,)) for n in nowosci.NOWOSCI],
        lambda s: frozenset(n.id for n in nowosci.NOWOSCI) - nowosci.wylaczone(),
        _ustaw_nowosci,
        _moje_konto,
        wiele=True,
        opis=_z("Działają dla całego zespołu.", "They work for the whole team."),
        pusto=_z("wszystkie wyłączone", "all off"),
    ),
)
PO_ID = {u.id: u for u in USTAWIENIA}
SLOWA_WSZYSTKIEGO = ("ustawienia", "ustawienie", "opcje", "settings", "setting", "options", "preferences")


def dostepne(s: Stan) -> list[Ustawienie]:
    """Ustawienia, które w tym komunikatorze coś znaczą. Na serwerze zespołu AI ustala administrator, nie rozmowa."""
    bez = Z_KONTA if ustawienia().polecenie_ai else ()
    return [u for u in USTAWIENIA if u.id not in bez and (not u.kanaly or s.k.kanal in u.kanaly)]


def czemu_nie(s: Stan, u: Ustawienie) -> str | None:
    """Zdanie, gdy osoba nie zmieni tego tutaj. None: może zmieniać."""
    if u not in dostepne(s):
        return TYLKO_W_APLIKACJI
    if not u.czyje(s):
        if s.k.wlasciciel and s.k.wlasciciel != s.k.osoba and s.k.kanal in ("slack", "discord"):
            return dwa_nazwy(
                "To ustawia {}, bo Kamil pracuje tu na koncie AI tej osoby.",
                "{} sets this, because Kamil works on that person’s AI account here.",
                f"<@{s.k.wlasciciel}>",
            )
        return TYLKO_W_APLIKACJI
    if u.id in Z_KONTA and not s.konta:
        return BEZ_KONTA
    if (u.id == MODEL and not u.opcje(s)) or (u.id == THINKING and s.konto is not None and not s.modele(s.konto)):
        return BEZ_LISTY_MODELI
    if u.id == THINKING and not u.opcje(s):
        return _z("Ten model nie ma poziomów Thinking do wyboru.", "This model has no Thinking levels to choose from.")
    return None


def ile_teraz(s: Stan, u: Ustawienie) -> str:
    """Obecna wartość tak, jak widzi ją człowiek."""
    wybrane = u.teraz(s)
    if u.wiele and not wybrane:
        return u.pusto
    nazwy = [o.nazwa for o in u.opcje(s) if o.id in wybrane]
    if not nazwy and u.id == MODEL and s.model:
        return opisy.nazwa_modelu(s.model)  # model spoza dzisiejszej listy: Kamil dalej z nim próbuje
    return polacz(*nazwy, sep=", ") if nazwy else _z("nieznane", "unknown")


# --- zużycie limitów --------------------------------------------------------------------------------------------------
def _data(chwila: int) -> str:
    return f"{datetime.fromtimestamp(chwila).astimezone():%d.%m.%Y, %H:%M}"


def _zuzycie_konta(limit: dict | None, lokalne: bool, data: Callable[[int], str]) -> str:
    if lokalne:
        return _z("bez limitu", "no limit")
    czesci = []
    for o in (limit or {}).get("okna") or ():
        nazwa = OKNA_LIMITU.get(o["nazwa"], o["nazwa"])
        if o.get("reset"):
            pl, en = "{}: {}%, odnowi się {}", "{}: {}%, resets {}"
            czesci.append(dwa_nazwy(pl, en, nazwa, o["procent"], data(o["reset"])))
        else:
            czesci.append(dwa_nazwy("{}: {}%", "{}: {}%", nazwa, o["procent"]))
    if not czesci:
        return _z("zużycie nieznane, dostawca go teraz nie podał", "usage unknown, the provider didn’t report it")
    return polacz(*czesci, sep=" · ")


def zuzycie(s: Stan, data: Callable[[int], str] = _data) -> str:
    """Ile limitu zużyły połączone konta AI, z tych samych danych co aplikacja. Widzi to tylko osoba, do której należą.
    `data`: jak pokazać chwilę odnowienia (Slack umie ją podać w strefie czytającego)."""
    if ustawienia().polecenie_ai:
        return ZUZYCIE_W_APLIKACJI
    if not _moje_konto(s):
        if s.k.wlasciciel and s.k.wlasciciel != s.k.osoba and s.k.kanal in ("slack", "discord"):
            return dwa_nazwy(
                "Zużycie limitów widzi {}, bo Kamil pracuje tu na koncie AI tej osoby.",
                "{} sees the usage, because Kamil works on that person’s AI account here.",
                f"<@{s.k.wlasciciel}>",
            )
        return ZUZYCIE_W_APLIKACJI
    if not s.konta:
        return BEZ_KONTA
    limity = {(x["dostawca"], x["konto"]): x["limit"] for x in s.usluga.limity()}
    wiersze = [_z("Zużycie limitów AI:", "AI usage:")]
    for k in s.konta:
        ile = _zuzycie_konta(limity.get((k.dostawca, k.konto)), k.dostawca == "lokalny", data)
        teraz = _z(" (tu pracuje Kamil)", " (Kamil works here)") if k == s.konto and len(s.konta) > 1 else ""
        wiersze.append(polacz("• ", k.nazwa, teraz, ": ", ile))
    return polacz(*wiersze, sep="\n")


# --- wpis człowieka ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Wpis:
    ustawienie: Ustawienie | None  # None: wszystkie
    wartosc: str = ""


def _prosto(tekst: str) -> str:
    """„Myślenie:” i „myslenie” to to samo słowo."""
    bez = unicodedata.normalize("NFKD", str(tekst).casefold().replace("ł", "l"))
    return "".join(z for z in bez if not unicodedata.combining(z))


def _wyrazy(tekst: str) -> list[str]:
    return re.findall(r"[^\W_]+", _prosto(tekst))


_NAZWY = {**{x: None for x in SLOWA_WSZYSTKIEGO}, **{x: u for u in USTAWIENIA for x in u.slowa}}
_WYPELNIACZE = re.compile(r"^(?:[\s:=\-–—>→]+|(?:na|to|do)\s+)+", re.IGNORECASE)


def rozpoznaj(tekst: str) -> Wpis | None:
    """Czy wpis po `/kamil` dotyczy ustawień. None: zwykłe zlecenie. Liczy się tylko pierwsze słowo i długość reszty,
    więc nie trzeba o nic pytać dostawcy AI."""
    u: Ustawienie | None = None
    nazwane, reszta = False, tekst.strip()
    while m := re.match(r"([^\s:=]+)[\s:=]*", reszta):
        slowo = _prosto(m[1])
        if slowo not in _NAZWY or u is not None or (nazwane and _NAZWY[slowo] is None):
            break
        u, nazwane, reszta = _NAZWY[slowo], True, reszta[m.end() :]
    if not nazwane:
        return None
    wartosc = _WYPELNIACZE.sub("", reszta).strip().rstrip(".!")
    return Wpis(u, wartosc) if len(wartosc.split()) <= MAX_SLOW and len(wartosc) <= MAX_ZNAKOW else None


def z_nazwy(nazwa: str, tekst: str) -> Wpis:
    """Wpis komendy, która sama jest nazwą ustawienia (`/model opus`): zawsze ustawienie, nigdy zlecenie."""
    return rozpoznaj(f"{nazwa} {tekst}") or Wpis(_NAZWY[nazwa], tekst[:MAX_ZNAKOW].strip())


def pyta_o_zuzycie(tekst: str) -> bool:
    """`/kamil usage`. Tylko samo słowo: „zużycie prądu w listopadzie” to zwykłe zlecenie."""
    return _prosto(tekst).strip(" ?.!") in ZUZYCIE


def pasujace(s: Stan, u: Ustawienie, wartosc: str) -> list[Opcja]:
    """Opcje, o które mogło chodzić; jedna: wiadomo, o którą. Ten sam model na kilku kontach: na obecnym."""
    opcje = u.opcje(s)
    if u.id == EMOTKA and (e := wartosc.strip()) and (re.fullmatch(r":[^\s:]+:", e) or not re.search(r"[\w\s]", e)):
        nazwa = oddaj.nazwa_emotki(e)
        return [next((o for o in opcje if o.id == nazwa), Opcja(nazwa, f":{nazwa}:"))]
    szukane = _wyrazy(wartosc)
    if not szukane:
        return []

    def nazwy(o: Opcja) -> list[list[str]]:
        return [_wyrazy(x) for x in (o.nazwa, str(wersja(o.nazwa, True)), *o.slowa)]

    trafione = [o for o in opcje if any("".join(n) == "".join(szukane) for n in nazwy(o) if n)]
    trafione = trafione or [o for o in opcje if any(set(szukane) <= set(n) for n in nazwy(o))]
    if len(trafione) > 1 and s.konto is not None and u.id in (MODEL, AI):
        moje = [o for o in trafione if o.id == s.konto.id or o.id.startswith(f"{s.konto.id}|")]
        trafione = moje or trafione
    return trafione


# --- zmiana -----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Wynik:
    zmienione: tuple[tuple[str, str], ...] = ()  # nazwa i nowa wartość
    bledy: tuple[tuple[str, str], ...] = ()
    od_nastepnego: bool = False

    @property
    def tekst(self) -> Dwujezyczny:
        """Jedno potwierdzenie dla człowieka. Puste: nic się nie zmieniło."""
        zdania: list[str] = []
        if self.zmienione:
            zdania.append(_z("Ustawione.", "Done."))
            zdania += [polacz(n, ": ", w, ".") for n, w in self.zmienione]
            if self.od_nastepnego:
                zdania.append(OD_NASTEPNEGO)
        zdania += [polacz(_z("Bez zmian: ", "Not changed: "), n, ". ", b) for n, b in self.bledy]
        return polacz(*zdania, sep=" ")


# Zmiana jednego pociąga drugie, więc człowiek widzi, na czym teraz stoi.
_RAZEM = {AI: (AI, MODEL, THINKING), MODEL: (MODEL, THINKING)}


def zmien(k: biurko.Kto, zmiany: Mapping[str, Iterable[str]]) -> Wynik:
    """Zapisuje po kolei, każde osobno: jedno nieudane nie cofa pozostałych. Bez różnicy nic nie zapisuje."""
    z = {id_: frozenset(w) for id_, w in zmiany.items()}
    zrobione: list[str] = []
    bledy: list[tuple[str, str]] = []
    with _blokada:
        limit = _teraz_limit(Stan(k))
        konto = next(iter(z.get(AI, ())), None)
        # Okno przysyła też model poprzedniego AI, gdy człowiek zmienił AI i od razu zapisał.
        if konto and any(not m.startswith(f"{konto}|") for m in z.get(MODEL, ())):
            z.pop(MODEL, None), z.pop(THINKING, None)
        for u in USTAWIENIA:
            if u.id not in z:
                continue
            s = Stan(k)
            try:
                if z[u.id] == u.teraz(s):
                    # Prośba o sam model, na którym Kamil i tak pracuje, to też wybór: od teraz go pilnujemy.
                    if set(z) == {MODEL} and s.wybrany_model is None and czemu_nie(s, u) is None:
                        u.ustaw(s, z[u.id])
                    continue
                if (powod := czemu_nie(s, u)) is not None:
                    raise BladUstawienia(powod)
                if not u.wiele and len(z[u.id]) != 1:
                    continue
                znane = {o.id for o in u.opcje(s)}
                if u.id != EMOTKA and not z[u.id] <= znane:
                    if u.id == THINKING and MODEL in zrobione:
                        continue  # poziom poprzedniego modelu: nowy ma już swój
                    raise BladUstawienia(_z("Tego wyboru już nie ma na liście.", "That choice is no longer listed."))
                u.ustaw(s, z[u.id])
                zrobione.append(u.id)
            except BladUstawienia as e:
                bledy.append((u.nazwa, e.tekst))
            except Exception:
                log.exception("zmiana ustawienia %s", u.id)
                bledy.append((u.nazwa, NIE_SPRAWDZONE))
        s = Stan(k)
        pokaz = {x for id_ in zrobione for x in _RAZEM.get(id_, (id_,))}
        if pokaz & {AI, MODEL} and _teraz_limit(s) != limit:
            pokaz.add(LIMIT)
        nowe = tuple(
            (u.nazwa, ile_teraz(s, u)) for u in USTAWIENIA if u.id in pokaz and (u.id != THINKING or u.teraz(s))
        )
    return Wynik(nowe, tuple(bledy), bool(set(zrobione) & {AI, MODEL, THINKING}))


# --- narzędzie --------------------------------------------------------------------------------------------------------
def _opis_dla_kamila(s: Stan, u: Ustawienie) -> str:
    glowa = f"- {u.id} ({u.nazwa}): teraz {ile_teraz(s, u)}."
    if (powod := czemu_nie(s, u)) is not None:
        return f"{glowa} {powod}"
    opcje = u.opcje(s)
    kilka = len({o.grupa for o in opcje}) > 1
    return f"{glowa} Do wyboru: {'; '.join(f'{o.nazwa} [{o.grupa}]' if kilka else o.nazwa for o in opcje)}."


def _wykonaj(p: Praca, a: dict[str, Any]) -> str:
    kto = p.zlecajacy.split(":", 2)
    s = stan(*kto)
    wybrane = _prosto(a.get("ustawienie") or "").strip()
    if not wybrane:
        return "\n".join(["Ustawienia, które ta osoba widzi:", *(_opis_dla_kamila(s, u) for u in dostepne(s))])
    if wybrane in ZUZYCIE:
        return str(zuzycie(s))
    u = _NAZWY.get(wybrane)
    if u is None:
        raise BladPamieci(f"ustawienie: jedno z {', '.join(x.id for x in dostepne(s))}")
    wartosc = str(a.get("wartosc") or "").strip()
    if (powod := czemu_nie(s, u)) is not None:
        raise BladPamieci(f"{u.nazwa}: {powod} Powiedz to osobie.")
    if not wartosc:
        return _opis_dla_kamila(s, u)
    teraz = u.teraz(s)
    if u.wiele and _prosto(wartosc) in u.wszystkie:
        cel = frozenset(o.id for o in u.opcje(s))
    else:
        opcje = pasujace(s, u, wartosc)
        if len(opcje) != 1:
            co = "pasuje kilka opcji, zapytaj osobę, o którą chodzi" if opcje else "nie ma takiej opcji"
            raise BladPamieci(f"wartosc: {co}. {_opis_dla_kamila(s, u)}")
        cel = frozenset({opcje[0].id})
        if u.wiele:
            cel = teraz - cel if a.get("wlacz") is False else teraz | cel
    if u.id == PYTANIA and not teraz <= cel:
        # „Bez pytania” daje sama osoba kliknięciem: słów, które przeczytał model, do tego nie wystarcza.
        raise BladPamieci(
            "pytania: wysyłanie bez pytania włącza sama osoba: na Slacku wpisuje „/kamil pytania” i odznacza, o co nie "
            "pytać, a wszędzie indziej w aplikacji OpenKamil, w Ustawieniach. Napisz jej to jednym zdaniem."
        )
    w = zmien(s.k, {u.id: cel})
    if w.bledy:
        raise BladPamieci(f"{w.bledy[0][0]}: {w.bledy[0][1]}")
    if not w.zmienione:
        return f"{u.nazwa}: tak już było ustawione ({ile_teraz(s, u)}). Powiedz to osobie."
    return (
        f"{w.tekst} Potwierdź to osobie jednym zdaniem. To zlecenie kończysz jeszcze na dotychczasowych ustawieniach."
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import KOMUNIKATORY, Narzedzie

    return [
        Narzedzie(
            NARZEDZIE,
            "Pokazuje i zmienia ustawienia Kamila, gdy osoba o to prosi: konto AI, model, Thinking, język, przed czym "
            "Kamil pyta, co robi po końcu limitu, emotkę i nowe funkcje. Pokazuje też zużycie limitów AI i kiedy się "
            "odnowią. Bez argumentów daje listę z obecnymi wartościami i opcjami.",
            {
                "ustawienie": (
                    "string",
                    False,
                    "ai, model, thinking, jezyk, pytania, limit, emotka, nowosci albo zuzycie",
                ),
                "wartosc": ("string", False, "nazwa opcji z listy, np. nazwa modelu; puste: pokaż opcje"),
                "wlacz": ("boolean", False, "pytania i nowosci: false wyłącza tę jedną opcję, domyślnie włącza"),
            },
            _wykonaj,
            w_katalogu=True,
            kanal=KOMUNIKATORY,
            dla=lambda p: bool(p.slowa) and p.rutyna is None and p.od_innej is None and p.zlecajacy.count(":") == 2,
            poza_dla="ustawienia zmienia tylko osoba, która sama o to pisze",
        )
    ]
