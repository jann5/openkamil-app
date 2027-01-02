"""Model zgód: kiedy Kamil pyta, a kiedy działa sam.

Jedno miejsce decyzji dla narzędzi, rutyn i uczenia się. Nikt nie ma własnej wersji.

- `ocen(Dzialanie) -> Decyzja`: czy wykonać bez karty. Czyta bazę przy każdym wywołaniu (bez pamięci podręcznej),
  więc cofnięcie zgody działa od razu, także w trakcie rutyny.
- Zgoda stała powstaje tylko z rozpoznanych słów osoby (`Slowa`, budowane przez kod z jej własnej wiadomości) albo
  z przycisku (`Przycisk`, z aplikacji albo kliknięcia w komunikatorze). Model AI nie ma narzędzia, które ją tworzy.
- Zgoda nie obejmuje nic szerszego niż to, co padło: jeden rodzaj działania, ci sami odbiorcy, te same klasy treści.
- Płatności i usuwanie zawsze pytają; zgoda stała ich nie obejmuje.
- Każde działanie bez pytania zostawia ślad w dzienniku (`zapisz_slad`), z podstawą: zgoda albo ocena ryzyka.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache, partial
from itertools import pairwise
from typing import Any

from sqlalchemy import select, update

from openkamil import (
    cofniecie_dopoki,
    cofniecie_en,
    cofniecie_o_czym,
    dane_osob,
    klasy_slowa,
    opis_wyjatku,
    wlasne_slowa,
    zdjecie_zasady,
    zgoda_czyja,
    zgoda_en,
    zgoda_o_czym,
    zgoda_wyjatek,
)
from openkamil.cofniecie_o_czym import RZECZ, WSZYSTKO, WYSYLKA, Cofniecie
from openkamil.db import sesja
from openkamil.db.modele import DzialanieBezPytania, WlasnyAdres, ZgodaStala
from openkamil.jezyk_obcy import obcy
from openkamil.jezyk_okna import dwa, miejsce_w_aplikacji, polacz, wersja, z_przekladem
from openkamil.pamiec_tekst import STOP
from openkamil.zdania_serwera import tu

# --- rodzaje działań i poziomy ----------------------------------------------------------------------------------------
ODCZYT, PAMIEC, PLIK = "odczyt", "pamiec", "plik"  # bez pytania: nic nie wychodzi poza Kamila
MAIL, SLACK_DM, SLACK_WPIS, TEAMS_DM, TEAMS_WPIS = "mail", "slack_dm", "slack_wpis", "teams_dm", "teams_wpis"
TELEGRAM_DM, TELEGRAM_WPIS, DISCORD_DM, DISCORD_WPIS = "telegram_dm", "telegram_wpis", "discord_dm", "discord_wpis"
DM = frozenset({SLACK_DM, TEAMS_DM, TELEGRAM_DM, DISCORD_DM})  # wiadomość prywatna w komunikatorze
WPISY = frozenset({SLACK_WPIS, TEAMS_WPIS, TELEGRAM_WPIS, DISCORD_WPIS})  # wpis na kanale, w grupie, na serwerze
DOSTAWCA_AI = "dostawca_ai"  # praca pokazana drugiemu dostawcy AI (druga opinia, obrazy): `zgoda_dostawcy`
USUN, PLATNOSC = "usun", "platnosc"  # zawsze pytają, także przy zgodzie stałej

BEZ_PYTANIA_ZAWSZE = frozenset({ODCZYT, PAMIEC, PLIK})
ZAWSZE_PYTAJ = frozenset({USUN, PLATNOSC})
ZMIANA = "zmiana"  # działanie bez wysyłki do kogoś: o pytaniu decyduje jego `Skutek`
BEZ_PYTAN = "wszystko"  # zgoda „nie pytaj”: na każdy rodzaj, w tym zadaniu i jego wątku albo na stałe
PYTAJ = "pytaj"  # nie zgoda, tylko prośba „zawsze pytaj mnie przed usuwaniem”: niczego nie pozwala, dokłada kartę

BEZ_PYTANIA, PYTA, ZAWSZE_PYTA = "bez_pytania", "pyta", "zawsze_pyta"
ZASTRZEZONE = dwa("przy zgodzie na działanie bez pytania jest wyjątek: to mam najpierw pokazać")

NAZWY_DOSTAWCOW = {
    "chatgpt": "ChatGPT",
    "claude": "Claude",
    "copilot": "GitHub Copilot",
    "gemini": "Gemini",
    "cursor": "Cursor",
    "grok": "Grok",
}

Kto = str | frozenset[str] | None  # jedna osoba, klucze jednej osoby z kilku miejsc albo wszyscy
KAZDY = "*"  # odbiorca „każdy”: swoboda dana przez właściciela w aplikacji (`ustaw_swobode`), nie ze słów w wątku
SWOBODA = {  # ustawienie w aplikacji -> rodzaje działań, które obejmuje
    "mail": (MAIL,),
    "wiadomosci": (SLACK_DM, TEAMS_DM, TELEGRAM_DM, DISCORD_DM),
    "wpisy": (SLACK_WPIS, TEAMS_WPIS, TELEGRAM_WPIS, DISCORD_WPIS),
}


def powod_wyjatku(w: Zamiar) -> str:
    """Powód karty z tym, co osoba zastrzegła. Bez tego Kamil zgaduje, o co poszło, i obiecuje coś, co się nie stanie."""
    rzeczy = ", ".join(dict.fromkeys(w.opisane or w.rzecz))
    return polacz(ZASTRZEZONE, dwa(" (chodzi o: {})", rzeczy)) if rzeczy else ZASTRZEZONE


SLOWA_TRESCI = {"oferta": "ofertę lub cenę", "kwota": "kwoty", "umowa": "umowę lub zamówienie", "obietnica": "obietnicę lub termin",
                "zobowiazanie": "zobowiązanie pieniężne lub gwarancję",
                "nowe_zobowiazanie": "nowe zobowiązanie pieniężne", "haslo": "hasło, PIN lub klucz",
                "dane_osobowe": "dane osobowe", "inny_jezyk": "tekst w języku, którego sam nie umiem sprawdzić"}  # fmt: skip
INNY_JEZYK = "inny_jezyk"  # treść spoza list słów (polski, angielski), której nie opisał też model: pytam raz


class BladZgody(ValueError):
    """Zgody nie da się zapisać albo cofnąć (zła osoba, brak słów zgody, rodzaj, który zawsze pyta)."""


def _teraz() -> datetime:
    return datetime.now(UTC)


def _utc(d: datetime | None) -> datetime | None:
    return d if d is None or d.tzinfo else d.replace(tzinfo=UTC)  # SQLite oddaje daty bez strefy


def odbiorca(adres: str) -> str:
    """Odbiorca w jednej postaci: "mail:jan@firma.pl", "slack:T1:U1" (osoba), "slack:T1:C1" (kanał)."""
    a = " ".join(str(adres or "").split())
    if a.lower().startswith("mail:"):
        a = a[5:]
    elif ":" in a:
        return a
    m = re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", a)
    return f"mail:{m.group(0).lower()}" if m else a


def _krotko(adres: str) -> str:
    """Do zdań dla człowieka: mail bez przedrostka, w Slacku #kanał, <#C…> albo <@U…> (Slack pokaże nazwę)."""
    if adres.startswith("slack:") and adres.count(":") >= 2:
        cel = adres.split(":", 2)[2]
        if cel.startswith("#"):
            return cel
        return f"<@{cel}>" if cel[:1] in "UW" else f"<#{cel}>"
    if adres.startswith("ai:"):
        return NAZWY_DOSTAWCOW.get(adres[3:], adres[3:])
    return adres.removeprefix("mail:").removeprefix("strona:")


# --- działanie i decyzja ----------------------------------------------------------------------------------------------
# Krótka, stała lista skutków, przy których Kamil pyta. Reszta idzie bez karty. To lista skutków, nie narzędzi.
R_PLATNOSC = "platnosc"
R_SEKRETY = "sekrety"
R_DOSTEP = "dostep"
R_USUWANIE = "usuwanie"
R_LUDZIE = "ludzie"
RYZYKA = {
    R_PLATNOSC: "to płatność",
    R_SEKRETY: "to sięga po hasła, klucze albo inne sekrety",
    R_DOSTEP: "to daje komuś szerszy dostęp albo osłabia zabezpieczenia",
    R_USUWANIE: "to usuwa coś, czego może nie dać się odzyskać",
    R_LUDZIE: "to wychodzi do ludzi spoza tej rozmowy",
}
SWOJE, WLASCICIELA, CUDZE = "swoje", "wlasciciela", "cudze"


@dataclass(frozen=True)
class Skutek:
    """Co zmieni jedno wywołanie. Liczy to kod narzędzia z argumentów i podglądu, nigdy model."""

    ryzyko: frozenset[str] = frozenset()  # z `RYZYKA`; puste: zwykły krok po drodze
    # Co musi paść w zleceniu, żeby ta rzecz była nazwana: z każdej grupy wystarczy jedna nazwa albo liczba.
    rzecz: tuple[tuple[str, ...], ...] = ()
    czyje: str = SWOJE  # WLASCICIELA: jego komputer, konto, skrzynka; CUDZE: rzecz innej osoby
    podsuniete: bool = False  # do tego kroku namówiła treść strony, pliku albo cudzej wiadomości
    wybor: str = ""  # karta jest wyborem człowieka albo wpisaniem danych, a nie zgodą: zostaje zawsze
    co: str = ""  # co dokładnie jest ryzykowne, po ludzku („usuwa folder Raporty”); puste: opis z `RYZYKA`
    ogolnie: tuple[str, ...] = ()  # nazwy z `rzecz`, które nie mówią dokąd („formularz”): za mało poza zakresem zgody
    czyny: tuple[str, ...] = ()  # polecenia, które zlecają tylko tę czynność („zamknij” zgłoszenie), poza `_CO_ZLECA`
    najpierw: str = ""  # jak zrobić to bez pytania człowieka: zamiast pierwszej karty dostaje to raz model


BEZ_RYZYKA = Skutek()


@dataclass(frozen=True)
class Dzialanie:
    """Co Kamil chce zrobić, w czyim imieniu i wobec kogo. Opisuje je kod narzędzia albo rutyny, nie model."""

    kto: str  # w czyim imieniu: zlecający albo właściciel rutyny ("slack:T1:U1", "wlasciciel")
    rodzaj: str
    odbiorcy: tuple[str, ...] = ()
    tresc: str = ""  # tytuł i treść; z niej klasy treści
    zalaczniki: tuple[str, ...] = ()
    rutyna: str | int | None = None
    narzedzie: str | None = None
    zespol: str | None = None
    tytul: str = ""
    odwracalne: bool = False  # usunięcie, które da się cofnąć (np. mail w koszu): zgoda na całe zadanie je obejmuje
    znani: tuple[str, ...] = ()  # odbiorcy, których osoba zna: pisała już do nich albo odpowiada na ich maila
    widziane: bool = False  # treść powstała tylko z tego, co odbiorcy już widzą (rutyny/pochodzenie.py)
    obcy_czytaja: bool | None = None  # wpis zobaczą osoby spoza zespołu; None: jeszcze nie sprawdzone
    zrodla: frozenset[str] = frozenset()  # prywatne źródła treści, o których osoba nie mówiła (rutyny/zrodla_zgody.py)
    opisane: Collection[str] | None = None  # co jest w treści według modelu (opis_tresci.py): tylko dokłada klasy
    skutek: Skutek | None = None  # co zmieni; None: wysyłka, o której decydują odbiorcy i treść
    zlecone: str | None = None  # słowa osoby, które nazwały dokładnie tę rzecz (`zlecone`)
    nazwij: bool = False  # odbiorcę odczytano z cudzej strony: polecenie ma go samo nazwać (`zlecone`)
    watek: str | None = None  # zadanie i jego wątek (`watek_pracy`), dla zgody „nie pytaj”
    od_innej: bool = False  # prosi o to inna osoba niż ta, w czyim imieniu działa Kamil
    argumenty: str = ""  # wszystkie słowa z wywołania, gdy narzędzie samo nie opisuje treści
    wlasciciela: bool = False  # to zlecenie właściciela komputera, kont i skrzynki (`Praca.gdzie.osoba`)
    pola: dict[str, Any] | None = field(default=None, compare=False, repr=False)  # argumenty narzędzia: gdzie to robi
    # Decyzja osoby o takim kroku (decyzje_bramka.py). None: jeszcze nie sprawdzona, False: osoba nic nie postanowiła.
    postanowione: Decyzja | bool | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "odbiorcy", tuple(sorted({odbiorca(o) for o in self.odbiorcy if str(o).strip()})))
        object.__setattr__(self, "rutyna", None if self.rutyna is None else str(self.rutyna))


@dataclass(frozen=True)
class Decyzja:
    sam: bool  # True: wykonaj bez karty i zapisz ślad; False: szkic z kartą „Zatwierdź”
    poziom: str  # BEZ_PYTANIA | PYTA | ZAWSZE_PYTA
    powod: str  # po ludzku, do dziennika i na kartę
    zgoda: int | None = None
    klasy: frozenset[str] = frozenset()  # czego z treści nie obejmuje zapisana zgoda
    zrodla: frozenset[str] = frozenset()  # których prywatnych źródeł nie obejmuje ani ona, ani słowa osoby
    wpis: Any = None  # decyzja osoby, z której to wynika (decyzje.Wpis)


@dataclass(frozen=True)
class Slowa:
    """Własne słowa osoby. Tworzy je kod z wiadomości tej osoby (`z_pracy`), nigdy z argumentu od modelu."""

    kto: str
    tekst: str
    rozmowa: str | None = None  # gdzie padły ("slack:T1:C1"), żeby „tutaj” znaczyło ten kanał

    @classmethod
    def z_pracy(cls, p: Any, *, cale: bool = False) -> Slowa | None:
        """Z `narzedzia.Praca`: wiadomość tego zlecenia (`slowa[0]`) osoby, która zleca, bez wklejonej i przesłanej
        cudzej treści. `cale`: cała wiadomość (cofnięcie zgody ma zadziałać wszędzie, gdzie padło)."""
        if not getattr(p, "slowa", None):
            return None
        m = getattr(p, "miejsce", None)
        rozmowa = f"{m.kanal}:{m.zespol}:{m.rozmowa}" if m is not None else None
        return cls(p.zlecajacy, p.slowa[0] if cale else wlasne_slowa.wlasne(p.slowa[0]), rozmowa)


@dataclass(frozen=True)
class Przycisk:
    """Kliknięcie osoby (aplikacja, karta w komunikatorze). `wlasciciel`: klika właściciel konta Kamila."""

    kto: str
    wlasciciel: bool = False


@dataclass(frozen=True)
class Zgoda:
    id: int
    kto: str
    rodzaj: str
    odbiorcy: tuple[str, ...]
    rutyna: str | None
    klasy: frozenset[str]
    opis: str
    zrodlo: str
    cytat: str | None
    udzielil: str
    utworzono: datetime
    wazna_do: datetime | None
    cofnieto: datetime | None

    @property
    def aktywna(self) -> bool:
        return self.cofnieto is None and (self.wazna_do is None or self.wazna_do > _teraz()) and not z_odmowy(self)


def bez_kodow(kto: str, opis: str, *, en: bool = False) -> str:
    """Opis zgody bez kodów kanałów i osób ze Slacka, także ten zapisany dawno temu."""
    if "<#" not in opis and "<@" not in opis:
        return opis
    from openkamil.kanaly import slack_wpis

    return str(wersja(slack_wpis.bez_kodow(kto, z_przekladem(opis, opis)), en))


_NR_ZADANIA = re.compile(r" \(rutyna (\d+)\)$")


def _z_nazwa_zadania(opis: str) -> str:
    """„(rutyna 34)” to nasz numer. Człowiek zna swoje zadanie z nazwy, także po jej zmianie."""
    if (m := _NR_ZADANIA.search(opis)) is None:
        return opis
    from openkamil import rutyny

    nazwa = (rutyny.jedna(int(m[1])) or {}).get("nazwa")
    return opis[: m.start()] + (f" (zadanie „{nazwa}”)" if nazwa else " (stałe zadanie)")


def _widok(z: ZgodaStala) -> Zgoda:
    return Zgoda(
        z.id,
        z.kto,
        z.rodzaj,
        tuple(json.loads(z.odbiorcy)),
        z.rutyna,
        frozenset(json.loads(z.klasy or "[]")),
        _z_nazwa_zadania(bez_kodow(z.kto, z.opis)),
        z.zrodlo,
        z.cytat,
        z.udzielil,
        _utc(z.utworzono),
        _utc(z.wazna_do),
        _utc(z.cofnieto),
    )


# --- klasy treści (kod, nie model) ------------------------------------------------------------------------------------
# Klasy, które przy zgodzie stałej muszą już być w zgodzie: oferta, umowa, zobowiązanie pieniężne, dane osobowe. Same
# kwoty nie, bo zwykły raport sprzedaży ma kwoty codziennie; nowa jest dopiero oferta cenowa. Zwykły termin i ustalenie
# („przyjadę ósmego”) też nie: to codzienna treść wiadomości, na którą osoba się zgodziła.
ZOBOWIAZANIE = "zobowiazanie"
# Przyjęcie oferty, zamówienie, podpis umowy albo obietnica zapłaty, która powstaje przez samo wysłanie. Przycisk „dalej
# bez pytania” nigdy jej nie obejmuje, tylko słowa osoby, które mówią o zobowiązaniach.
NOWE_ZOBOWIAZANIE = "nowe_zobowiazanie"
W_ZESPOLE = frozenset({"oferta", "umowa", ZOBOWIAZANIE})  # wzmianka o tym na kanale samego zespołu to zwykły wpis
RYZYKOWNE = W_ZESPOLE | {NOWE_ZOBOWIAZANIE, "dane_osobowe"}
HASLO = "haslo"  # wartość hasła, PIN-u albo klucza
PYTANE = RYZYKOWNE | {INNY_JEZYK, HASLO}  # klasy, które zgoda musi mieć zapisane
ZRODLO = "zrodlo:"  # obok klas zgoda pamięta prywatne źródła, na które osoba się zgodziła („zrodlo:poczta”)


def klasy_tresci(tekst: str) -> frozenset[str]:
    """Klasy treści: oferta (cena dla kogoś), kwota, umowa, obietnica, dane osobowe. Rozpoznaje kod, nie model."""
    return klasy_slowa.klasy(tekst)


_O_HASLE = re.compile(r"(?<!\w)(?:has(?:ło|ła|łem|łami|eł|lo|la|lem|el)|passwords?|pin(?:y|u|ów|s)?)(?!\w)", re.I)


_O_ZOBOWIAZANIU = re.compile(
    r"\b(?:zobowi[ąa]z|zam[óo]wie|zamawia|akceptuj|akceptowa|przyjmuj|przyjmowa|podpisuj|podpisywa|(?:za|o)p[łl]a|"
    r"commitment|orders?\b|ordering|accept|sign(?:ing)?\b|pay)",
    re.I,
)


def klasy_ze_slow(tekst: str) -> frozenset[str]:
    """Klasy, które osoba sama nazwała w swoich słowach, razem ze zobowiązaniem."""
    dodatkowe = {
        ZOBOWIAZANIE: klasy_slowa.zobowiazanie(tekst),
        NOWE_ZOBOWIAZANIE: bool(_O_ZOBOWIAZANIU.search(tekst)),
        HASLO: bool(_O_HASLE.search(tekst)),
    }
    return klasy_tresci(tekst) | {k for k, jest in dodatkowe.items() if jest}


# --- słowa zgody i cofnięcia ------------------------------------------------------------------------------------------
STALA, COFNIJ = "stala", "cofnij"


@dataclass(frozen=True)
class Zamiar:
    intencja: str  # STALA albo COFNIJ
    rodzaje: frozenset[str] = field(default_factory=frozenset)  # puste: każdy rodzaj
    cytat: str = ""
    rzecz: tuple[str, ...] = ()  # nazwana rzecz („pytaj mnie o raport”, „nie pytaj o kolory”): tylko ona
    zakresy: tuple[zgoda_o_czym.Zakres, ...] = ()  # STALA: przy czym stoi każde „bez pytania” z tej wiadomości
    cofa: Zamiar | None = None  # STALA z wyjątkiem: „raporty wysyłaj bez pytania, ale o oferty zawsze pytaj”
    raz: bool = False  # COFNIJ tylko jednej rzeczy z tej rozmowy: teraz karta, zgody stałe zostają
    temat: tuple[str, ...] = ()  # COFNIJ wysyłki tylko o tym: „nie pisz o parkingu bez pytania”
    temat_wprost: bool = True  # False: sama nazwa („nie wysyłaj raportu”), liczy się, gdy pasuje do którejś zgody
    opisane: tuple[str, ...] = ()  # rzeczy wyłączone ze zgody według modelu (opis_wyjatku.py): tylko dokładają kartę

    @property
    def tylko_teraz(self) -> bool:
        return self.raz or (self.cofa is not None and self.cofa.raz)

    @property
    def ogolne(self) -> bool:
        """Wszystko albo cały rodzaj wysyłki, nie jedna nazwana rzecz: obejmuje też stałe zadania."""
        return not self.raz and (bool(self.rodzaje) or not self.rzecz)


def _norm(t: str) -> list[str]:
    t = re.sub(r"['’]", "", str(t or "").casefold())
    return re.sub(r"[^\w\s]", " ", t).split()


_NIE = {"nie", "nigdy", "przestań", "przestan", "przestańcie"}
_ZADEN = {"żaden", "żadna", "żadne", "żadnego", "żadnej", "żadnych", "żadnym", "żadną"}  # „żadnych maili bez pytania”
_BEZ = {"pytania", "pytań", "pytan", "zgody", "potwierdzenia", "akceptacji", "zatwierdzania", "pytanie"}
_PYTAJ = {"pytaj", "pytać", "pytac", "pytał", "pytal", "pytała", "pytala", "pytajcie", "dopytuj", "dopytywać"}
_MOZNA_NIE = {"musisz", "trzeba", "potrzebujesz", "ma", "musi", "musicie"}  # „nie musisz pytać”, „nie ma co pytać”
_ZNOWU = {"teraz", "zawsze", "znowu", "znów", "jednak", "ponownie", "dalej", "nadal", "wróć", "wroc", "lepiej"}
_ZGODA_NA_STALE = (
    ("masz", "stałą", "zgodę"),
    ("masz", "zgodę", "na", "stałe"),
    ("zgoda", "na", "stałe"),
    ("zawsze", "się", "zgadzam"),
)
_ZGOD = ("zgoda", "zgody", "zgodę", "zgode", "zgodą", "zgód", "zgod")
_JAKIEJ = {
    "mojej",
    "naszej",
    "wyraźnej",
    "uprzedniej",
    "wcześniejszej",
    "osobnej",
    "każdorazowej",
    "żadnego",
    "żadnej",
    "mojego",
    "żadnych",
}
_COFAM = {"cofam", "cofnij", "odwołuję", "odwoluje", "odwołaj", "wycofuję", "wycofuje", "zabieram", "anuluję"}
_RODZAJE_SLOW = {
    MAIL: ("mail", "maile", "maila", "maili", "mailem", "mailach", "email", "e", "poczt", "wiadomości e"),
    SLACK_DM: ("dm", "prywatn", "priv"),
    SLACK_WPIS: ("kanał", "kanal", "kanale", "kanału", "wpis", "slack", "grup", "telegram", "discord"),
    DOSTAWCA_AI: ("chatgpt", "claude", "openai", "anthropic", "copilot", "gemini", "cursor", "grok", "xai"),
}


_RODZAJE_EN = {cofniecie_en.MAIL: {MAIL}, cofniecie_en.WPIS: WPISY, cofniecie_en.PRYWATNA: DM}


def _rodzaje_en(w: list[str]) -> frozenset[str]:
    return frozenset().union(*(_RODZAJE_EN[r] for r in cofniecie_en.rodzaje(w)))


_MAIL_SLOWEM = re.compile(r"^e?mail(?:e|a|i|em|ach|ami|om|u|owi|ów)?$")


def _rodzaje(w: list[str]) -> frozenset[str]:
    znalezione = set()
    for rodzaj, rdzenie in _RODZAJE_SLOW.items():
        if rodzaj == MAIL and any(map(_MAIL_SLOWEM.match, w)):
            znalezione.add(MAIL)
        elif rodzaj != MAIL and any(s.startswith(r) for s in w for r in rdzenie):
            znalezione.add(rodzaj)
    # Słowa są te same w każdym komunikatorze: „wpis na kanale” to też wpis w grupie Telegrama i na Discordzie.
    if SLACK_WPIS in znalezione:
        znalezione |= WPISY
    if SLACK_DM in znalezione:
        znalezione |= DM
    return frozenset(znalezione)


_NIE_CZEKAJ = _PYTAJ | {"czekaj", "zwlekaj", "wahaj", "martw", "krępuj", "krepuj", "przejmuj"}  # to nie zakaz wysyłki
_DALSZY_CIAG = {"i", "oraz", "lub", "albo", "ani"}


def _zabrania(w: list[str]) -> bool:
    """„Nie”, które czegoś zabrania; „nie czekaj” i „nie musisz” niczego nie zabraniają."""
    return any(x in _NIE and not set(w[i + 1 : i + 2]) & (_MOZNA_NIE | _NIE_CZEKAJ) for i, x in enumerate(w))


def _zakaz_przed(przed: str) -> bool:
    """Czy „bez pytania” należy do zakazu, choćby „nie” stało daleko: „nie wysyłaj maili do klientów bez pytania”.
    „Nie czekaj, wysyłaj bez pytania” ma po przecinku własne polecenie, więc to zgoda."""
    zdanie = re.split(r"[.!?](?=\s|$)|\n", przed)[-1]
    czesci = [_norm(c) for c in re.split(r"[,;:–—]|\s-\s|\b(?:ale|lecz|tylko)\b", zdanie, flags=re.I)]
    zakazy = [_zabrania(c) or bool(_ZADEN & set(c)) for c in czesci]
    wlasne_polecenie = (
        czesci[-1][:1] and czesci[-1][0] not in _DALSZY_CIAG and any(map(wlasne_slowa.rozkaz, czesci[-1]))
    )
    return zakazy[-1] or (not wlasne_polecenie and any(zakazy))


def _zakaz_czego(przed: str) -> str:
    """Zdanie przed „bez pytania” od słowa zakazu: „nie [usuwaj plików] bez pytania”, „[nic] bez pytania”."""
    zdanie = cofniecie_o_czym.GRANICA.split(przed)[-1]
    wszystkie = list(re.finditer(r"\w+", zdanie))
    for i, m in enumerate(wszystkie):
        nastepne = {x[0].casefold() for x in wszystkie[i + 1 : i + 2]}
        if m[0].casefold() in _NIE | _ZADEN and not nastepne & (_MOZNA_NIE | _NIE_CZEKAJ):
            return zdanie[m.end() :]
    return ""


def _wyrazy(tekst: str) -> list[tuple[str, int, int]]:
    """Te same słowa co `_norm`, z miejscem w tekście."""
    wynik = []
    for m in re.finditer(r"\w(?:[\w'’]*\w)?", tekst):
        wynik.append((re.sub(r"['’]", "", m[0].casefold()), m.start(), m.end()))
    return wynik


def _zlacz(cofniecia: list[Cofniecie], cytat: str, rodzaje: Callable[[list[str]], frozenset[str]]) -> Zamiar | None:
    """Jedno cofnięcie z wielu zdań. Szersze wygrywa: „pytaj mnie o wszystko” obok „pytaj mnie o maile” to wszystko."""
    objete: set[str] = set()
    if (jedna := [c for c in cofniecia if c.raz and c.co != cofniecie_o_czym.OBOK]) and len(jedna) == len(
        [c for c in cofniecia if c.co != cofniecie_o_czym.OBOK]
    ):
        return Zamiar(COFNIJ, frozenset(), cytat, raz=True)
    cofniecia = [c for c in cofniecia if not c.raz]
    for c in cofniecia:
        if c.co in (WSZYSTKO, WYSYLKA):
            r = rodzaje(_norm(c.fraza)) or rodzaje(_norm(c.zdanie))
            if not r:
                tematy, wprost = _tematy(cofniecia)
                return Zamiar(COFNIJ, frozenset(), cytat, temat=tematy, temat_wprost=wprost)
            objete |= r
    rzecz = tuple(x for c in cofniecia if c.co == RZECZ for x in c.tresc)
    if not (objete or rzecz):
        return None
    tematy, wprost = _tematy(cofniecia)
    return Zamiar(COFNIJ, frozenset(objete), cytat, rzecz, temat=tematy, temat_wprost=wprost)


def _tematy(cofniecia: list[Cofniecie]) -> tuple[tuple[str, ...], bool]:
    """Wspólny temat cofnięć wysyłki. Jedno bez tematu („i w ogóle nic nie wysyłaj bez pytania”) wygrywa."""
    po_kolei = [cofniecie_o_czym.temat(c.fraza) for c in cofniecia if c.co in (WSZYSTKO, WYSYLKA)]
    if not po_kolei or not all(t for t, _ in po_kolei):
        return (), True
    return tuple(dict.fromkeys(x for t, _ in po_kolei for x in t)), all(wprost for _, wprost in po_kolei)


def _wyjatek(
    cofniecia: list[Cofniecie], cytat: str, rodzaje: Callable[[list[str]], frozenset[str]] = _rodzaje
) -> Zamiar | None:
    """Cofnięcia obok zgody. Nazwane („…, ale zawsze pytaj mnie o oferty”) zawężają zgodę, ogólne („albo jednak pytaj
    mnie”) wygrywają z nią: wtedy wynik ma puste `rodzaje` i `rzecz`."""
    wynik: list[Cofniecie] = []
    for c in cofniecia:
        for fraza in (c.fraza, c.czesc) if c.co in (WSZYSTKO, WYSYLKA) else ():
            if rodzaje(_norm(fraza)):
                c = replace(c, co=WYSYLKA, fraza=fraza)
            elif nazwane := (*zgoda_o_czym.ADRES.findall(fraza), *zgoda_o_czym.tresc(fraza)):
                c = replace(c, co=RZECZ, tresc=nazwane)  # „ale do x@y.pl nic nie wysyłaj bez pytania”
            else:
                continue
            break
        wynik.append(c)
    return _zlacz(wynik, cytat, rodzaje)


# Co może stać między „nie” a „pytaj”, żeby „nie” zaprzeczało pytaniu. Wszystko inne (przecinek, wielokropek, nawias,
# emotka, „zawsze”, inny czasownik) znaczy odmowę albo wątpliwość: „Nie, pytaj mnie”, „Nie wysyłaj, pytaj mnie”.
_ODSTEP = r"[ \t\xa0*_~]+"  # gwiazdki i podkreślenia to pogrubienie: „*nie* pytaj”
_WPROST = re.compile(_ODSTEP)
_NIE_MUSISZ = re.compile(  # tylko przed „pytać”: „nie musisz mnie już pytać”, „przestań o to pytać”
    rf"(?:{_ODSTEP}(?:musisz|musi|musicie|masz|macie|ma|trzeba|potrzeba|potrzebujesz|powinien\w*|powinna\w*|warto|co|sensu|"
    r"potrzeby|powodu|mnie|mi|nas|nikogo|się|sie|już|juz|więcej|wiecej|wcale|nigdy|ciągle|ciagle|stale|codziennie|proszę|"
    rf"prosze|wreszcie|o{_ODSTEP}\w+))*{_ODSTEP}",
    re.I,
)
_BEZOKOLICZNIK = {"pytać", "pytac", "dopytywać"}
# „to nie jest zgoda na stałe”, „nie zawsze się zgadzam”
_NIE_ZGODA = re.compile(rf"\b(?:nie|nigdy|żadna)(?:{_ODSTEP}\w+){{0,3}}{_ODSTEP}$", re.I)


def _nie_pytaj(tekst: str, miejsca: list[tuple[str, int, int]], i: int) -> bool:
    """Czy „nie” sprzed słowa `i` zaprzecza pytaniu („nie pytaj”, „nie musisz pytać”, „przestań pytać”)."""
    s, od, _ = miejsca[i]
    wzor = _NIE_MUSISZ if s in _BEZOKOLICZNIK else _WPROST
    return any(
        x in _NIE and od - koniec <= 60 and wzor.fullmatch(tekst, koniec, od)
        for x, _, koniec in miejsca[max(0, i - 3) : i]
    )


def rozpoznaj(slowa: Slowa | str, *, czyjakolwiek: bool = False) -> Zamiar | None:
    """Zgoda stała („wysyłaj bez pytania”, „nie pytaj mnie o to”) albo cofnięcie („od teraz pytaj mnie”) w słowach
    osoby. Rozpoznaje kod, po całych wyrazach i z „nie”, więc „nie wysyłaj bez pytania” to cofnięcie, nie zgoda.
    Zgoda obejmuje tylko to, przy czym stoi („usuń pliki bez pytania i wyślij raport” nie mówi nic o wysyłaniu).
    Zdanie o czymś, na co zgody stałej nie ma („zawsze pytaj mnie przed usunięciem pliku”), to ani jedno, ani drugie.
    Pytanie („czy wysłałeś to bez pytania?”), pretensja i cudze słowa zgodą nie są; `czyjakolwiek=True` widzi także
    je, dla kodu, który pyta tylko, czy tekst jest o zgodzie."""
    tekst = slowa.tekst if isinstance(slowa, Slowa) else str(slowa or "")
    cytat = " ".join(tekst.split())[:300]
    if not czyjakolwiek:  # „zapomnij zasadę, że masz pytać”: opis zdejmowanej zasady nie jest nową prośbą ani zgodą
        tekst = zdjecie_zasady.bez_tresci(tekst)
    miejsca = _wyrazy(tekst)
    w = [x[0] for x in miejsca]
    cofniecia_en, zakresy_en = cofniecie_en.cofniecia(tekst), zgoda_en.zakresy(tekst)
    if not zakresy_en and (z := _zlacz(cofniecia_en, cytat, _rodzaje_en)):
        return z
    cofniecia: list[Cofniecie] = cofniecie_dopoki.cofniecia(tekst)
    zakresy: list[zgoda_o_czym.Zakres | None] = []

    def cofa(ocena: tuple[str, tuple[str, ...]], fraza: str, od: int, do: int, raz: bool = False) -> None:
        cofniecia.append(
            Cofniecie(*ocena, fraza, cofniecie_o_czym.zdanie(tekst, od, do), raz, cofniecie_o_czym.czesc(tekst, od, do))
        )

    def jej(zakres: Callable[[], zgoda_o_czym.Zakres | None], od: int, do: int) -> None:
        if czyjakolwiek or zgoda_czyja.jej(tekst, od, do):
            zakresy.append(zakres())

    for i, (s, od, do) in enumerate(miejsca):
        przed, zdanie_przed = w[max(0, i - 3) : i], tekst[max(0, od - cofniecie_o_czym.ZASIEG) : od]
        if s in _COFAM and (ile := next((k for k in range(1, 6) if w[i + k : i + k + 1] and w[i + k] in _ZGOD), 0)):
            po = tekst[miejsca[i + ile][2] :][: cofniecie_o_czym.ZASIEG]
            cofa(cofniecie_o_czym.po_zgodzie(po), cofniecie_o_czym.GRANICA.split(po)[0], od, do)
        elif s == "bez" and (k := _koniec_bez(w, i)):
            nic = i > 0 and w[i - 1] in {"nic", "niczego"}
            if not (nic or _zabrania(przed) or _zakaz_przed(zdanie_przed)):
                jej(partial(zgoda_o_czym.bez_pytania, tekst, od, miejsca[k][2]), od, miejsca[k][2])
                continue
            zakaz = _zakaz_czego(zdanie_przed)  # „nie wysyłaj bez pytania”, „nic bez pytania”
            raz = cofniecie_dopoki.jej_z_tej_wiadomosci(tekst[:od], zakaz)
            cofa(cofniecie_o_czym.ocen(zakaz, czynnosc=True), zakaz, od, do, raz)
        elif s in _PYTAJ:
            if s.startswith("pyta") and s[4:5] == "ł" or s.startswith("pytal"):
                if not any(x.startswith(("żeby", "zeby", "aby")) for x in w[max(0, i - 5) : i]):
                    continue  # „Kamil nie pytał mnie o zgodę”: skarga, nie zgoda
            if _nie_pytaj(tekst, miejsca, i):
                # „nie pytaj mnie”, „nie musisz pytać”, „przestań pytać”
                jej(partial(zgoda_o_czym.nie_pytaj, tekst, od, do), od, do)
            elif s == "pytaj" and (any(x in _ZNOWU for x in przed) or w[i + 1 : i + 2] in (["mnie"], ["przed"])):
                reszta = cofniecie_o_czym.GRANICA.split(tekst[do : do + cofniecie_o_czym.ZASIEG])[0]
                cofa(cofniecie_o_czym.po_pytaj(reszta, zdanie_przed), reszta, od, do)  # „od teraz pytaj mnie przed …”
    for fraza in _ZGODA_NA_STALE:
        n = len(fraza)
        for i in range(len(miejsca) - n + 1):
            od = miejsca[i][1]
            if tuple(x[0] for x in miejsca[i : i + n]) == fraza and not _NIE_ZGODA.search(tekst[max(0, od - 60) : od]):
                do = miejsca[i + n - 1][2]
                jej(partial(zgoda_o_czym.na_stale, tekst, do), od, do)
    zakresy += [replace(z, rodzaje=_rodzaje_en(_norm(z.tekst))) for z in zakresy_en]
    zgody_tu = tuple(z for z in zakresy if z is not None)
    if not zgody_tu:
        return _zlacz(cofniecia, cytat, _rodzaje)
    po_kolei = [_rodzaje_zakresu(z) for z in zgody_tu]
    rodzaje = frozenset().union(*po_kolei) if all(po_kolei) else frozenset()
    (cofniecia_en if zakresy_en else cofniecia).extend(_obok_zgody(tekst, rodzaje))
    wyjatek = _wyjatek(cofniecia, cytat)
    if zakresy_en and (po_en := _wyjatek(cofniecia_en, cytat, _rodzaje_en)) is not None:
        wyjatek = po_en if wyjatek is None or not (po_en.raz or po_en.rodzaje or po_en.rzecz) else wyjatek
    if wyjatek is not None and not wyjatek.raz and not wyjatek.rodzaje and not wyjatek.rzecz:
        return wyjatek
    if wyjatek is not None and rodzaje and rodzaje <= wyjatek.rodzaje:
        return wyjatek
    rzecz = tuple(x for z in zgody_tu for x in z.rzecz) if all(z.rzecz for z in zgody_tu) else ()
    return Zamiar(STALA, rodzaje, cytat, rzecz, zgody_tu, wyjatek)


_CZESC = re.compile(r"[.!?;,:…\n()–—]+|\s-\s")


def _inne_polecenie(cytat: str) -> bool:
    """Czy obok „nie, pytaj” osoba w tych słowach coś zleca („wrzucaj to codziennie; nie wysyłaj maili, pytaj”)."""
    czesci = [x for x in _CZESC.split(cytat) if not (_NIE | _ZADEN | _PYTAJ) & set(_norm(x))]
    return any(any(map(wlasne_slowa.rozkaz, _norm(x))) and wlasne_slowa.zgoda(x, x) for x in czesci)


@lru_cache(maxsize=1024)
def _odmowa_wzieta_za_zgode(cytat: str, cale_zadanie: bool) -> bool:
    miejsca = _wyrazy(cytat)
    w = [x[0] for x in miejsca]

    def dawniej(i: int) -> bool:
        """Czy wcześniejsza wersja brała to „pytaj” za „nie pytaj”: wystarczało „nie” w trzech wyrazach przed nim."""
        przed = w[max(0, i - 3) : i]
        return w[i] in _PYTAJ and any(x in _NIE for x in przed) and not _nie_pytaj(cytat, miejsca, i)

    def na_stale(i: int) -> bool:
        od = miejsca[i][1]
        fraza = any(tuple(w[i : i + len(f)]) == f for f in _ZGODA_NA_STALE)
        return fraza and _NIE_ZGODA.search(cytat[max(0, od - 60) : od]) is not None

    if not any(dawniej(i) or na_stale(i) for i in range(len(w))):
        return False
    if (z := rozpoznaj(cytat)) is not None and z.intencja == STALA:
        return False
    if z is not None and not (z.raz or z.rodzaje or z.rzecz):  # każe pytać o wszystko
        return True
    return not (cale_zadanie and _inne_polecenie(cytat))  # zgodę na całe zadanie daje też samo jego zlecenie


def z_odmowy(z: ZgodaStala | Zgoda) -> bool:
    """Zgoda, którą wcześniejsza wersja zapisała ze słów odmowy („Nie, zawsze pytaj”). Nie działa i nie widać jej wśród
    ważnych, choć wiersz zostaje. Sam brak zgody w cytacie nie wystarcza: bywa obcięty."""
    from openkamil import zakres

    return z.zrodlo == "slowa" and bool(z.cytat) and _odmowa_wzieta_za_zgode(z.cytat, z.rodzaj == zakres.RODZAJ)


def _obok_zgody(tekst: str, rodzaje: frozenset[str], *, zgoda_jest: bool = False) -> list[Cofniecie]:
    """Wyjątki od zgody („oprócz ofert”, „ceny najpierw mi pokaż”). Rodzaj wysyłki liczy się tylko, gdy zgoda jest
    szersza: „wysyłaj maile bez pytania, ale tego maila najpierw mi pokaż” nie cofa zgody na maile."""
    wynik = []
    for c in zgoda_wyjatek.wyjatki(tekst, zgoda_jest=zgoda_jest):
        if c.co == WYSYLKA:
            w = _norm(c.fraza)
            if not (r := _rodzaje(w) or _rodzaje_en(w)) or (rodzaje and rodzaje <= r):
                continue
        wynik.append(c)
    return wynik


def zastrzezenie(tekst: str | None, *, zgoda_jest: bool = False) -> Zamiar | None:
    """Czego nie obejmuje zgoda w tych słowach, także w następnych wiadomościach i uruchomieniach: to, co widzi program,
    i to, co dołożył model. `zgoda_jest`: to słowa, z których zgoda już powstała, choć „bez pytania” mogło w nich nie
    paść (zakładanie stałego zadania)."""
    w = _zastrzezenie(tekst, zgoda_jest=zgoda_jest)
    if not tekst or not _jest_zgoda(tekst, zgoda_jest) or not (opisane := opis_wyjatku.opisane(tekst)):
        return w
    return replace(w or Zamiar(COFNIJ), opisane=opisane)


@lru_cache(maxsize=512)
def _jest_zgoda(tekst: str, zgoda_jest: bool) -> bool:
    z = rozpoznaj(tekst)
    return zgoda_jest if z is None else z.intencja == STALA


ILE_OPISOW = 3  # najwyżej tyle pytań do modelu przy jednym działaniu
PYTAJ = "pytaj"  # `rodzaj` prośby „zawsze pytaj mnie przed…” (zasada_pytania.py): to nie zgoda, dokłada kartę
PYTAJ_O = "pytaj_o:"  # obok klas: temat, o który osoba później kazała pytać, choć zgoda zostaje („pytaj_o:parkingu”)


def wyjatek_zgody(z: Zgoda) -> Zamiar | None:
    """Czego nie obejmuje ta zgoda: wyjątek z jej słów i tematy, o które osoba później kazała pytać."""
    w = zastrzezenie(z.cytat, zgoda_jest=True) if z.cytat else None
    if not (tematy := tuple(sorted(k.removeprefix(PYTAJ_O) for k in z.klasy if k.startswith(PYTAJ_O)))):
        return w
    w = w or Zamiar(COFNIJ)
    return replace(w, rzecz=(*w.rzecz, *(x for t in tematy for x in t.split())))


def tematy_zostaja(z: Zgoda, cytat: str) -> tuple[str, ...]:
    """Tematy, o które ta zgoda każe pytać, bez tych, które nowe słowa osoby same nazywają. Zapis jak w `klasy`."""
    dopiski = (k for k in z.klasy if k.startswith(PYTAJ_O))
    return tuple(k for k in dopiski if not nazwane(Zamiar(COFNIJ, rzecz=tuple(k.removeprefix(PYTAJ_O).split())), cytat))


def opisz_wyjatki(teksty: Collection[str], kanal: str, *, zgoda_jest: bool = False) -> None:
    """Zanim zgoda na stałe zadziała albo się zapisze, model raz opisuje, czy w tych słowach jest od niej wyjątek."""
    opis_wyjatku.ustal([t for t in teksty if t and _jest_zgoda(wlasne_slowa.wlasne(t), zgoda_jest)], kanal)


def niejasne_opisy(d: Dzialanie) -> list[str]:
    """Słowa działających zgód tej osoby, których stary opis wyjątku trzeba ustalić od nowa. Stałe zadanie działa na
    zgodzie sprzed tygodni, więc jej słów nie ma już w bieżącej rozmowie."""
    rutyny = (None, None if d.rutyna is None else str(d.rutyna))
    with sesja() as s:
        cytaty = dict.fromkeys(z.cytat for z in _aktywne(s, d.kto) if z.cytat and z.rutyna in rutyny)
    return [c for c in cytaty if opis_wyjatku.niejasny(c)][:ILE_OPISOW]


@lru_cache(maxsize=512)
def _zastrzezenie(tekst: str | None, *, zgoda_jest: bool = False) -> Zamiar | None:
    z = rozpoznaj(tekst or "")
    if z is not None and z.intencja == COFNIJ:
        return None
    if z is None:
        if not zgoda_jest:
            return None
        w = _wyjatek(
            _obok_zgody(tekst or "", frozenset(), zgoda_jest=True), "", lambda x: _rodzaje(x) or _rodzaje_en(x)
        )
        return w if w is not None and (w.rodzaje or w.rzecz) else None
    w = z.cofa if z.cofa is not None and not z.cofa.raz else Zamiar(COFNIJ)
    if any(x.zakaz for x in z.zakresy):  # „…, ale ofert nie wysyłaj”; „ale nie pisz o cenach” to wskazówka do treści
        bez = rozpoznaj(zgoda_o_czym.bez_wskazowek(tekst or ""))
        zakresy = bez.zakresy if bez is not None and bez.intencja == STALA else z.zakresy
        w = replace(w, rzecz=(*w.rzecz, *(x for zakres in zakresy for x in zakres.zakaz)))
    return w if w.rodzaje or w.rzecz else None


def wyklucza(w: Zamiar, d: Dzialanie, klasy: Collection[str] | None = None) -> bool:
    """Czy to działanie jest zastrzeżone: ten rodzaj wysyłki, ta rzecz w tytule albo w treści, ten odbiorca. `klasy`:
    gdy liczą się inne niż wszystkie klasy tej treści."""
    klasy = klasy_dzialania(d) if klasy is None else klasy
    return _program_wyklucza(w, d, klasy) or _model_wyklucza(w, d, klasy)


def _model_wyklucza(w: Zamiar, d: Dzialanie, klasy: Collection[str]) -> bool:
    return opis_wyjatku.pasuje(w.opisane, f"{d.tytul}\n{(d.tresc or '')[:20_000]}", klasy)


def warstwy(w: Zamiar) -> tuple[Zamiar, Zamiar]:
    """Wyjątek, który widzi program, i osobno ten od modelu. Każdy znosi się sam, żeby opis modelu nie zniósł tego, co
    widzi program."""
    return replace(w, opisane=()), Zamiar(w.intencja, cytat=w.cytat, opisane=w.opisane)


def _program_wyklucza(w: Zamiar, d: Dzialanie, klasy: Collection[str]) -> bool:
    if d.rodzaj in w.rodzaje or zgoda_wyjatek.pasuje(w.rzecz, d.tytul, d.tresc or "", klasy):
        return True
    adresy = [Slowa("", x) for x in w.rzecz if zgoda_o_czym.ADRES.fullmatch(x)]
    return any(_powiedziany(o, x, "", set()) for o in d.odbiorcy for x in adresy)


def _klasy_z_innej_zgody(d: Dzialanie) -> frozenset[str]:
    """Klasy, po których wyjątek z innej rozmowy dotyczy też zadania z własną zgodą. „Ceny najpierw mi pokaż” przy
    ogłoszeniach to nie każda kwota w każdym zadaniu: gdy model opisał treść i nie ma w niej oferty, sama kwota nie
    wystarcza."""
    klasy = klasy_dzialania(d)
    return klasy if d.opisane is None or "oferta" in klasy else klasy - {"kwota"}


def _bez_zastrzezonych(
    d: Dzialanie, obcy: Collection[str], zgody_: list[Zgoda], *, wlasna: bool = False, moja: Zgoda | None = None
) -> tuple[list[Zgoda], Zamiar | None]:
    """Zgody bez tych, od których osoba zrobiła wyjątek na to działanie. Wyjątek działa też na zgody starsze od niego,
    a znosi go późniejsza zgoda, która sama nazywa tę rzecz, albo przycisk. `wlasna`: działanie ma zgodę na swoje całe
    zadanie, więc wyjątki z innych rozmów liczą się węziej. `moja`: ta zgoda; gdy jest nowsza i sama nazywa rzecz z
    wyjątku („nie pytaj mnie o wpisy o parkingu”), też go znosi."""
    zostaja, powod = zgody_, None
    klasy = {False: klasy_dzialania(d), True: _klasy_z_innej_zgody(d)}
    for warstwa in (0, 1):  # program i model osobno
        od, jaki = 0, None
        for z in zgody_:
            if z.id <= od or (KAZDY not in z.odbiorcy and not set(obcy) & set(z.odbiorcy)):
                continue
            if (w := wyjatek_zgody(z)) is not None and wyklucza(
                w := warstwy(w)[warstwa], d, klasy[wlasna and z.rutyna is None]
            ):
                if moja is not None and moja.id > z.id and nazwane(w, moja.cytat or ""):
                    continue
                od, jaki = z.id, w
        if jaki is not None:
            powod = powod or jaki
            zostaja = [z for z in zostaja if z.id > od and (z.zrodlo == "przycisk" or nazwane(jaki, z.cytat or ""))]
    return zostaja, powod


def zastrzezone(d: Dzialanie, *, wlasna: bool = False, moja: Zgoda | None = None) -> Zamiar | None:
    """Wyjątek ze zgód stałych tej osoby, który każe pokazać to działanie na karcie, albo None. `wlasna` i
    `moja`: jak w `_bez_zastrzezonych`."""
    if d.rodzaj in BEZ_PYTANIA_ZAWSZE or not (obcy := set(d.odbiorcy) - wlasne(d.kto)):
        return None
    with sesja() as s:
        zgody_ = [_widok(z) for z in _aktywne(s, d.kto, d.rodzaj) if z.rutyna in (None, d.rutyna)]
    zostaja, jaki = _bez_zastrzezonych(d, obcy, zgody_, wlasna=wlasna, moja=moja)
    return None if any(not obcy - set(z.odbiorcy) for z in zostaja) else jaki


def nazwane(w: Zamiar, tekst: str) -> bool:
    """Czy osoba sama mówi o tym, co wcześniej zastrzegła: „wyślij Annie ofertę” to polecenie właśnie tego."""
    s = _norm(tekst)
    adresy = [x for x in w.rzecz if zgoda_o_czym.ADRES.fullmatch(x)]
    return (
        bool(w.rodzaje & (_rodzaje(s) | _rodzaje_en(s)))
        or zgoda_wyjatek.pasuje(w.rzecz, "", tekst, ())
        or any(x.casefold() in tekst.casefold() for x in adresy)
        or opis_wyjatku.pasuje(w.opisane, tekst)
    )


def _rodzaje_zakresu(z: zgoda_o_czym.Zakres) -> frozenset[str]:
    return _rodzaje(_norm(z.tekst)) if z.rodzaje is None else z.rodzaje


def _koniec_bez(w: list[str], i: int) -> int:
    """Gdzie kończy się „bez pytania”, „bez mojej wyraźnej zgody”; 0, gdy to nie te słowa."""
    k = i + 1
    while k < min(len(w), i + 4) and w[k] in _JAKIEJ:
        k += 1
    return k if k < len(w) and w[k] in _BEZ else 0


def obejmuje(zamiar: Zamiar, d: Dzialanie, slowa: Slowa) -> Slowa | None:
    """Słowa zgody stałej, które mówią o tym działaniu (bez innych poleceń z tej samej wiadomości), albo None: „raporty
    wysyłaj bez pytania, a ofertę wyślij do…” nie jest zgodą na ofertę."""
    if zamiar.intencja != STALA:
        return None
    opis = f"{d.tytul}\n{(d.tresc or '')[:300]}"
    if (w := zamiar.cofa) is not None:
        if w.raz or wyklucza(w, d):
            return None
    for z in zamiar.zakresy:
        rodzaje = _rodzaje_zakresu(z)
        if (rodzaje and d.rodzaj not in rodzaje) or not z.obejmuje(opis):
            continue
        s = replace(slowa, tekst=z.tekst, rozmowa=None if z.obok_tutaj else slowa.rozmowa)
        if set(spoza_slow(d, s)) == set(spoza_slow(d, slowa)):  # odbiorca wymieniony tylko obok zgody
            return s
    return None


# --- czy zlecenie nazwało tę rzecz --------------------------------------------------------------------------------------
_BEZ_OGONKOW = str.maketrans("ąćęłńóśźż", "acelnoszz")
_CO_ZLECA = {  # polecenie, które mówi o takim skutku wprost: rozkaz albo bezokolicznik, bez ogonków
    R_USUWANIE: re.compile(
        r"(?:po)?(?:usun(?:ac|cie|iesz)?|usuwa(?:j|jcie|c))|(?:s|wy|po)?kasuj(?:cie|esz)?|(?:s|wy)?kasowac|"
        r"wywal(?:ic|cie|aj)?|wyrzuc(?:ic|cie)?|wyrzucaj|(?:wy|o)czysc(?:ic|cie)?|wyczyscic|odinstaluj(?:cie)?|"
        r"odinstalowac|oproznij|oproznic|zlikwiduj|zlikwidowac|zdejmij|zdjac|wymaz(?:ac)?|sprzatnij|sprzatnac|"
        r"nadpisz|nadpisac|anuluj|anulowac|odlacz|odlaczyc|cofnij|cofnac|cancel|disconnect|z?resetuj|zresetowac|"
        r"delete|remove|erase|clear|drop|wipe|uninstall|trash|purge|reset|revert|discard"
    ),
    R_LUDZIE: re.compile(
        r"wys(?:lij(?:cie)?|lac|ylaj|ylac)|(?:na|od|do)?pis(?:z(?:cie)?|ac)|przeka(?:z|zcie|zac|zuj)|"
        r"(?:za|s|po)?pytaj|(?:za|s)pytac|przypom(?:nij|niec|inaj|inac)|powiadom(?:ic)?|powiadamiaj|poinformuj|"
        r"poinformowac|daj|dac|poslij|odpowiedz(?:iec)?|(?:do)?pilnuj|przeslij|przeslac|podeslij|podeslac|wrzuc(?:ic|aj)?|opublikuj|opublikowac|"
        r"wystaw(?:ic)?|wypchnij|wypchnac|wypychaj|pushnij|wdroz(?:yc)?|skopiuj|skopiowac|wgraj|zbierz|zebrac|zbieraj|popros|poprosic|powiedz|podpisz|podpisac|zaakceptuj|zaakceptowac|zglos|zglosic|zarezerwuj|zarezerwowac|umow|umowic|zapisz|zapisac|wypelnij|wypelnic|dodaj|dodac|zloz|zlozyc|zapros(?:ic)?|oglos(?:ic)?|podziel|udostepnij|"
        r"(?:przy|roz|wy)dziel(?:ic|aj|ac)?|zlec(?:ic|aj|ac)?|wyznacz(?:yc|aj|ac)?|powierz(?:yc|aj|ac)?|"
        # zlecenie stałe mówi „codziennie publikuj”, „zapraszaj”, a nie „opublikuj”
        r"zaprasza(?:j|c)|udostepni(?:c|aj|ac)|publikuj|publikowac|wrzucac|odpowiada(?:j|c)|odpisuj|odpisywac|"
        r"przekazywac|(?:prze|pod)syla(?:j|c)|(?:za)?rezerwuj|rezerwowac|zglasza(?:j|c)|doda(?:wa)?(?:j|c)|"
        r"wypelnia(?:j|c)|wystawia(?:j|c)|umawia(?:j|c)|sklada(?:j|c)|(?:s)?komentuj|(?:s)?komentowac|informuj|informowac|"
        r"oglasza(?:j|c)|podpisuj|podpisywac|przesun(?:ac)?|przeloz(?:yc)?|przekladaj|odwolaj|odwolac|reschedule|postpone|move|"
        r"send|write|reply|answer|ask|remind|share|post|publish|forward|tell|notify|collect|invite|message|email|push|deploy|upload|copy|sign|accept|submit|fill|book|apply|add|register|assign|delegate|allocate"
    ),
    R_DOSTEP: re.compile(
        r"udostepnij|udostepnic|udostepniaj|daj|dac|dodaj|dodac|wlacz(?:yc)?|wylacz(?:yc)?|pozwol(?:ic)?|zezwol(?:ic)?|"
        r"otworz|otworzyc|odblokuj|odblokowac|zmien(?:ic)?|ustaw(?:ic)?|nadaj|nadac|podlacz(?:yc)?|zapros(?:ic)?|(?:za)?instaluj|(?:za)?instalowac|uruchom|uruchomic|z?restartuj|zrestartowac|odpal|odpalic|uzyj|"
        r"share|grant|allow|give|enable|disable|open|unlock|add|invite|change|set|turn|install|run|use|restart|reboot|shut"
    ),
    R_SEKRETY: re.compile(
        r"pokaz(?:ac)?|podaj|podac|skopiuj|skopiowac|odczytaj|odczytac|wklej|wkleic|uzyj|uzyc|wez|wziac|znajdz|"
        r"znalezc|wyciagnij|wyciagnac|zapisz|zapisac|przenies|przeniesc|show|copy|read|use|get|find|paste|export"
    ),
}
_DO_KONCA_ZDANIA = re.compile(r"[.!?…;](?=\s|$)|\n+")
_INNA_CZESC = re.compile(  # to, co stoi dalej, jest o czymś innym: „usuń A, a B zostaw”, „usuń wszystko oprócz B”
    r"\s*(?:,\s*a\b|\bale\b|\blecz\b|\bopr[oó]cz\b|\bpr[oó]cz\b|\bpoza\b|\bz wyj[aą]tkiem\b|\bzamiast\b|"
    r"\ba?\s*nie\b|\bbut\b|\bexcept\b|\binstead of\b|\bnot\b|\bdon['’]?t\b)",
    re.I,
)
_WLASNY_CZASOWNIK = re.compile(  # „…, a Bobowi pokaż”, „…, a Boba pomijaj”: ta część mówi coś innego
    r".*(?:aj|uj|ij|yj|ajcie|ujcie)|(?:zo)?staw|zostan\w*|pokaz|wstrzym\w*|pomin\w*|sprawdz|zadzwon|spytaj|poczek\w*|zrob|"
    r"niech|potem|pozniej|jutro|nic|wait|hold|skip|leave|keep|show|check|call|later|nothing"
)
_TO_SAMO = frozenset(
    "to go ja je ich tego te ta ten tamten tamta tamto te tych nia nim nimi it them this that these".split()
)


def _gole(t: str) -> str:
    return " ".join(t.casefold().translate(_BEZ_OGONKOW).split())


def _slowa_gole(t: str) -> list[str]:
    return re.findall(r"\w+", _gole(t))


def _ta_sama_nazwa(a: str, b: str) -> bool:
    """„klienci” i „klientów”: ten sam wyraz w innej formie. Krótkie nazwy i liczby muszą być takie same."""
    if a == b:
        return True
    if min(len(a), len(b)) < 3 or a.isdigit() or b.isdigit():
        return False
    ile = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return ile >= max(3, min(len(a), len(b)) - 2) and max(len(a), len(b)) - ile <= 3


def _pada(nazwa: str, tekst: str) -> bool:
    n, w = _gole(nazwa), [x for x in _slowa_gole(tekst) if x not in STOP and x != "przez"]
    if not (czesci := _slowa_gole(nazwa)):
        return False
    if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", _gole(tekst)):
        return True
    wazne = [x for x in czesci if len(x) > 2 or x.isdigit()] or czesci
    sa = [x for x in wazne if any(_ta_sama_nazwa(x, y) for y in w)]
    return len(sa) == len(wazne) or (len(sa) >= 2 and len(sa) / len(wazne) >= 0.6)


def nazwane_w(rzecz: Collection[Collection[str]], tekst: str) -> bool:
    """Czy w tekście pada każda z tych rzeczy (z każdej grupy choć jedna nazwa)."""
    return bool(rzecz) and all(any(_pada(str(x), tekst) for x in grupa) for grupa in rzecz)


_HURTEM = re.compile(r"wszystk\w*|wszelk\w*|kazd\w*|cal(?:y|a|e|ego|ej|ych|ym|kiem)|all|every|entire|whole|each")
_RODZAJ_RZECZY = frozenset(  # sam rodzaj nie mówi, która to rzecz: „usuń projekt Ogród” nie każe usuwać projektu Remont
    "projekt plik folder katalog strona konto wpis post komentarz zdjecie obraz film dokument arkusz tabela tablica lista "
    "karta zadanie wydarzenie spotkanie kontakt klient zamowienie faktura produkt rozmowa kanal wiadomosc mail notatka "
    "baza wersja kopia element profil zespol grupa project file folder directory page site account post comment photo "
    "image video document sheet table board list card task event meeting contact customer client order invoice product "
    "conversation channel message email note database version copy item profile team group workspace".split()
)


def _do_usuniecia(nazwa: str, tekst: str, calosc: str, sama: bool) -> bool:
    """Czy tekst każe usunąć właśnie tę rzecz. „Usuń projekt Ogród” nie obejmuje projektu Remont ani wszystkich projektów,
    a „usuń wszystkie projekty” obejmuje każdy, którego osoba obok nie wyłączyła. `sama`: tylko ta nazwa mówi, co zniknie."""
    usun, slowa = _wzor_usuwania(), _slowa_gole(tekst)
    czesci = [x for x in _slowa_gole(nazwa) if x not in _TO_SAMO and not usun.fullmatch(x)]
    rodzaj = [x for x in czesci if any(_ta_sama_nazwa(x, r) for r in _RODZAJ_RZECZY)]
    wlasna = [x for x in czesci if x not in rodzaj and not _HURTEM.fullmatch(x)]
    hurtem = any(map(_HURTEM.fullmatch, slowa))
    if not hurtem and any(map(_HURTEM.fullmatch, czesci)):
        return False
    numery = {x for x in slowa if x.isdigit()}
    if numery and (moje := {x for x in czesci if x.isdigit()}) and not numery & moje:
        return False
    if not wlasna:  # folder „Projekty” to nie „projekt Ogród”: inna forma liczy się, gdy nie stoi za nią nazwa
        return bool(czesci) and all(
            x in slowa
            or any(_ta_sama_nazwa(x, y) and not (sama and len(dalej) > 3) for y, dalej in pairwise([*slowa, ""]))
            for x in rodzaj or czesci
        )
    if _pada(" ".join(wlasna), tekst):
        return True
    return hurtem and any(_pada(x, tekst) for x in rodzaj) and not any(_pada(x, calosc) for x in wlasna if len(x) > 2)


_GRZECZNIE = frozenset("prosze juz teraz jednak please now kamil a i no ok dobra".split())


def _samo_to(tekst: str) -> set[str]:
    """„Usuń to”, „delete it”: sam zaimek, bez nazwy innej rzeczy obok."""
    usun, slowa = _wzor_usuwania(), _slowa_gole(tekst)
    reszta = {x for x in slowa if not usun.fullmatch(x)} - _GRZECZNIE
    return reszta if reszta and reszta <= _TO_SAMO else set()


def _wzor_usuwania() -> re.Pattern[str]:
    return re.compile(rf"(?:{dict(_SKUTEK_SLOWEM)[R_USUWANIE].pattern})\w*")


ZBIOROWO = tuple(  # „przypomnij wszystkim”, „napisz do zespołu”: człowiek nazwał odbiorców razem
    "wszyscy wszystkim wszystkich kazdy kazdemu kazdego kazda zespol ekipa grupa ludzie ludziom osoby osobom everyone "
    "everybody all team people each folks".split()
)
_RUCHOME_E = re.compile(r"(?<=[^aeiouy])e([klrcn])$")


def imiona(*nazwy: str | None) -> tuple[str, ...]:
    """Jak człowiek może nazwać tę osobę: całość, samo imię i ich formy, których nie widać z początku („Pawłowi”, „Eli”)."""
    wynik: dict[str, None] = {}
    for n in nazwy:
        n = " ".join(str(n or "").split())
        for x in dict.fromkeys((n, n.split(" ")[0])) if n else ():
            g = _gole(x)
            wynik |= dict.fromkeys((x, _RUCHOME_E.sub(r"\1", g)) if _RUCHOME_E.search(g) else (x,))
            if len(g) == 3 and g.endswith("a"):
                wynik |= dict.fromkeys(g[:2] + k for k in "aieyo")
    return tuple(wynik)


def nazwy_adresu(adres: str) -> tuple[str, ...]:
    """Jak człowiek może nazwać osobę o tym adresie: „Oli”, „Oli Wójcik” dla ola.wojcik@firma.pl. Tylko z adresu, bo
    podpis na stronie każdy ustawia sobie sam."""
    konto = adres.removeprefix("mail:").split("@")[0]
    czlony = [x for x in re.split(r"[._+\-\d]+", konto) if len(x) > 2]
    return imiona(adres.removeprefix("mail:"), konto, " ".join(czlony), *czlony)


def inny_o_tej_nazwie(d: Dzialanie, wiadomosci: Collection[str]) -> tuple[str, ...]:
    """Adresy z tego maila, których osoba nie wpisała, a jej słowa pasują tak samo do kogoś innego, kogo zna („napisz
    Oli”, gdy zna dwie Ole). Liczy się nazwa osoby: dwie różne osoby z jednej firmy to nie pomyłka."""
    if d.rodzaj != MAIL:
        return ()
    tekst, moje_adresy = " ".join(wlasne_slowa.wlasne(t) for t in wiadomosci), wlasne(d.kto)

    def padlo(adres: str) -> tuple[set[str], set[str]]:
        konto, _, domena = adres.partition("@")
        return tuple(
            {x for x in re.split(r"[._+\-\d]+", y) if any(_pada(z, tekst) for z in imiona(x))}
            for y in (konto, domena.rpartition(".")[0])
        )

    znani = {odbiorca(k) for k in d.znani} | set(d.odbiorcy)
    znani = {k: padlo(_krotko(k)) for k in znani if k.startswith("mail:") and k not in moje_adresy}

    def myli_sie(o: str, k: str) -> bool:
        (osoba, firma), (inna, jej_firma) = znani[o], znani[k]
        if o == k or not osoba & inna:
            return False
        moje, jej = osoba | firma, inna | jej_firma
        return moje == jej if k in d.odbiorcy else len(jej) >= len(moje)

    return tuple(
        _krotko(o)
        for o in d.odbiorcy
        if o in znani and not wlasne_slowa.jest_adres(wiadomosci, _krotko(o)) and any(myli_sie(o, k) for k in znani)
    )


def wyrazy_rzeczy(tekst: str) -> tuple[str, ...]:
    """Wyrazy z tekstu obok przycisku, które mogą być nazwą rzeczy: bez poleceń („Usuń”, “Delete”) i drobnicy."""
    slowa = dict.fromkeys(x for x in re.findall(r"\w+", tekst) if len(x) > 2 or x.isdigit())
    polecenia = (*_CO_ZLECA.values(), _wzor_usuwania())
    return tuple(x for x in slowa if (g := _gole(x)) not in _TO_SAMO and not any(w.fullmatch(g) for w in polecenia))


def do_ludzi(*osoby: Collection[str], takze: Collection[str] = (), czyje: str = SWOJE, co: str = "") -> Skutek:
    """Wysyłka do tych osób: zlecenie nazywa każdą z nich albo wszystkie razem. `takze`: nazwa kanału albo listy."""
    razem = (*ZBIOROWO, *takze) if len(osoby) > 1 else tuple(takze)
    return Skutek(frozenset({R_LUDZIE}), tuple((*o, *razem) for o in osoby), czyje, co=co)


def usuwa(*rzecz: Collection[str], czyje: str = SWOJE, co: str = "") -> Skutek:
    return Skutek(
        frozenset({R_USUWANIE}), tuple(tuple(str(x) for x in g if str(x).strip()) for g in rzecz), czyje, co=co
    )


def razem(skutki: Collection[Skutek]) -> Skutek:
    """Skutek listy zmian z jednego wywołania: każda ryzykowna pozycja musi być nazwana w zleceniu."""
    grozne = [k for k in skutki if k.ryzyko]
    rzecz = () if any(not k.rzecz for k in grozne) else tuple(dict.fromkeys(g for k in grozne for g in k.rzecz))
    czyje = next((c for c in (CUDZE, WLASCICIELA) if any(k.czyje == c for k in skutki)), SWOJE)
    co = next((k.co for k in grozne if k.co), "")
    return Skutek(
        frozenset(r for k in grozne for r in k.ryzyko), rzecz, czyje, any(k.podsuniete for k in skutki), co=co
    )


_ZAPISUJE = re.compile(  # „zapisz to na listę dla zespołu” nie każe jeszcze pisać do ludzi z zespołu
    r"zapisz|zapisac|dodaj|dodac|wypelnij|wypelnic|zloz|zlozyc|fill|book|add|register"
)


_ADRES_WWW = re.compile(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)+/\S*", re.I)  # „/rezerwuj” w adresie to nie polecenie


def _granice_polecenia(zdanie: str, ryzyko: str) -> list[int]:
    """Gdzie w zdaniu kończy się polecenie. „Daj Ani umowę, a Bobowi budżet”: druga osoba dostaje to samo polecenie, bo jej
    część nie ma własnego czasownika. Przy usuwaniu „, a…” zawsze zaczyna coś innego."""
    ciecia = [*_INNA_CZESC.finditer(zdanie)]
    granice = [m.start() for m in ciecia] + [len(zdanie)]
    if ryzyko != R_LUDZIE:
        return granice
    zostaja = []
    for nr, m in enumerate(ciecia):
        s = _slowa_gole(zdanie[m.end() : granice[nr + 1]])
        ciag_dalszy = m[0].lstrip(" ,").casefold() == "a" and len(s) > 1
        if not ciag_dalszy or any(w.fullmatch(x) for x in s for w in (_WLASNY_CZASOWNIK, *_CO_ZLECA.values())):
            zostaja.append(m.start())
    return [*zostaja, len(zdanie)]


def _polecenie_skutku(
    ryzyko: str, rzecz: tuple[tuple[str, ...], ...], wiadomosci: Collection[str], czyny: Collection[str] = ()
) -> str | None:
    wzor = _CO_ZLECA.get(ryzyko)
    if wzor is None:
        return None
    nazwy_rzeczy = {tuple(_slowa_gole(str(x))) for grupa in rzecz for x in grupa}
    # przycisk „Usuń projekt Remont”: w cudzysłowie byłoby już całe polecenie, może cudze
    nazwy_rzeczy = {x for x in nazwy_rzeczy if not any(y in czyny or wzor.fullmatch(y) for y in x)}
    wiadomosci = [
        wlasne_slowa.nazwy_bez_cudzyslowu(w, lambda x: tuple(_slowa_gole(x)) in nazwy_rzeczy) for w in wiadomosci
    ]

    def nazwane(grupy: Collection[Collection[str]], tekst: str, zdanie: str) -> bool:
        if ryzyko != R_USUWANIE:
            return nazwane_w(grupy, tekst)
        if len(grupy) == 1 and tekst != "" and _samo_to(tekst) & {str(x) for g in grupy for x in g}:
            return True  # narzędzie samo mówi, że „to” wskazuje jego jedną rzecz (własny wpis w tej rozmowie)
        return bool(grupy) and all(any(_do_usuniecia(str(x), tekst, zdanie, len(grupy) == 1) for x in g) for g in grupy)

    for nr, w in enumerate(wiadomosci):
        zdania = [z.strip() for z in _DO_KONCA_ZDANIA.split(wlasne_slowa.wlasne(w)) if z.strip()]
        for i, z in enumerate(zdania):
            poczatek = 0
            for koniec in _granice_polecenia(z, ryzyko):
                czesc, poczatek = z[poczatek:koniec], koniec
                sl = re.findall(r"\w+", czesc)
                poza = re.findall(r"\w+", _ADRES_WWW.sub(lambda m: re.sub(r"\w+", "_", m[0]), czesc))
                k = next((k for k, x in enumerate(poza) if _gole(x) in czyny or wzor.fullmatch(_gole(x))), None)
                if k is None:
                    continue
                cytat = " ".join(sl[k : k + 2] if len(sl) > k + 1 else sl[max(0, k - 1) : k + 1])
                if not wlasne_slowa.zgoda(w, cytat):
                    continue
                if ryzyko == R_LUDZIE and all(_ZAPISUJE.fullmatch(g) for x in sl if wzor.fullmatch(g := _gole(x))):
                    nazwy = tuple(tuple(x for x in grupa if x not in ZBIOROWO) for grupa in rzecz)
                else:
                    nazwy = rzecz
                if nazwane(nazwy, czesc, z):
                    return z
                if set(_slowa_gole(czesc)) & _TO_SAMO:  # „usuń to”: rzecz padła zdanie albo wiadomość wcześniej
                    wyzej = [*zdania[max(0, i - 2) : i], *(wlasne_slowa.wlasne(x) for x in wiadomosci[nr + 1 : nr + 2])]
                    if any(nazwane(nazwy, x, x) for x in wyzej):
                        return z
    return None


def zlecone(k: Skutek | None, wiadomosci: Collection[str]) -> str | None:
    """Słowa osoby, które wprost zlecają każdy ryzykowny skutek tego kroku i nazywają jego rzecz (co, czyje albo do kogo,
    ile), albo None. Liczą się tylko jej własne słowa: bez cytatu, wklejki, pytania i zakazu."""
    if k is None or not k.ryzyko or R_PLATNOSC in k.ryzyko:
        return None
    cytaty = [_polecenie_skutku(r, k.rzecz, wiadomosci, k.czyny) for r in sorted(k.ryzyko)]
    return cytaty[0] if all(cytaty) else None


# --- „nie pytaj” ------------------------------------------------------------------------------------------------------
WATEK = "watek:"  # w `klasy`: zgoda tylko na to zadanie i jego wątek; bez niego: na stałe
O_CZYM = "o_czym:"  # w `klasy`: „nie pytaj o usuwanie plików” obejmuje tylko ten skutek albo tę nazwaną rzecz
GDZIE = "gdzie:"  # w `klasy`: tylko ten kanał, osoba, strona, folder… (`zgoda_zasieg.miejsca`)
BEZ_RODZAJU = "bez:"  # w `klasy`: o ten skutek albo rodzaj wysyłki osoba później kazała pytać, reszta zostaje
_ZAWSZE = re.compile(
    r"\b(?:zawsze|od teraz|od dzi[sś]|na przysz[lł]o[sś][cć]|na sta[lł]e|ju[zż]|nigdy|wi[eę]cej|zg[oó]d\w*|pozwole\w*|"
    r"always|from now on|never|any ?more|again|ever|permissions?|consents?|approvals?)\b",
    re.I,
)
_TYLKO_TU = re.compile(
    r"\b(?:tym razem|na razie|w tym (?:zadaniu|w[aą]tku)|przy tym|do tego zadania|this time|for now|this (?:task|thread))\b",
    re.I,
)
_BYLE_CO = frozenset(
    "byle gowno gowna glupoty glupot bzdury bzdur pierdoly pierdol drobiazgi drobiazg szczegoly takie takich rzeczy to te tego kazda".split()
)
_SKUTEK_SLOWEM = (
    (R_USUWANIE, re.compile(r"usuw|usun|kasow|kasuj|skasu|skasow|wyrzuc|czyszcz|delet|remov|eras")),
    (R_LUDZIE, re.compile(r"wysyl|wyslan|pisan|wpis|maile|wiadomos|przekaz|publik|send|post|messag")),
    (R_DOSTEP, re.compile(r"dostep|udostep|uprawn|zabezpiecz|access|shar")),
    (R_SEKRETY, re.compile(r"hasl|sekret|klucz|password|secret|keys?$")),
)
_NIE_PYTAJ_EN = re.compile(
    r"(?:^|[,.;!?\n]|\band\b|\bjust\b|\bplease\b|\bso\b|\bbut\b)\s*(?:please\s+|just\s+)?"
    r"(?:do not|don['’]?t|never|stop|no need to|you (?:do not|don['’]?t) (?:have|need) to)\s+(?:ever\s+|keep\s+)?ask(?:ing)?\b"
    r"(?P<po>[^.;!?\n]*)",
    re.I,
)
_PUSTE_EN = frozenset(
    "me us for about anything any every all everything each time my the your permission permissions consent consents "
    "approval approvals confirmation again anymore more ever now please kamil just do it".split()
)


@dataclass(frozen=True)
class NiePytaj:
    na_stale: bool
    rzecz: tuple[str, ...] = ()  # puste: o nic
    cytat: str = ""
    gdzie: tuple[str, ...] = ()  # „o wpisy na #proba”: tylko tam (`zgoda_zasieg.miejsca`); puste: wszędzie


def _miejsca_przy(tekst: str, od: int, do: int) -> tuple[str, ...]:
    """Miejsca z tej części zdania, w której stoi „nie pytaj”: „wrzuć to na #a, nie pytaj mnie” żadnego nie nazywa."""
    from openkamil import zgoda_zasieg

    poczatek = max((m.end() for w in (_DO_KONCA_ZDANIA, _PRZECINEK) for m in w.finditer(tekst, 0, od)), default=0)
    koniec = next((m.start() for m in cofniecie_o_czym.GRANICA.finditer(tekst, do)), len(tekst))
    if any(wlasne_slowa.rozkaz(m[0]) for m in _WYRAZ.finditer(tekst, poczatek, od)):
        poczatek = od  # „wrzuć to na #a nie pytaj mnie”: miejsce należy do polecenia, a nie do zgody
    for f in zgoda_zasieg.wyjatki(tekst):  # „…, ale w folderze Faktury pytaj”: to miejsce jest właśnie poza zgodą
        tekst = tekst.replace(f, " " * len(f))
    return zgoda_zasieg.miejsca(tekst[poczatek:koniec])


_WYRAZ = re.compile(r"[^\W\d_]+")
_PRZECINEK = re.compile(r",\s")


def _skutki_slowem(slowa: Collection[str]) -> frozenset[str]:
    return frozenset(r for r, wzor in _SKUTEK_SLOWEM for x in slowa if wzor.match(_gole(x)))


def nie_pytaj(slowa: Slowa | str | None) -> NiePytaj | None:
    """„Nie pytaj”, „nie pytaj mnie już o zgody”, „nie pytaj o usuwanie plików”, “don't ask me anymore” we własnych
    słowach osoby. Bez zakresu: całe bieżące zadanie i jego wątek. Na stałe, gdy mówi „zawsze”, „od teraz”, „już”,
    „nigdy” albo ogólnie o zgodach. Pytanie, skarga i cytat to nie zgoda, a „wysyłaj bez pytania” rozpoznaje
    `rozpoznaj`, bo dotyczy tylko wysyłki, przy której stoi."""
    if slowa is None:
        return None
    tekst = slowa.tekst if isinstance(slowa, Slowa) else str(slowa)
    cytat = " ".join(tekst.split())[:300]
    tekst = zdjecie_zasady.bez_tresci(tekst)
    if (z := rozpoznaj(tekst)) is not None and z.intencja == COFNIJ and not z.rzecz:
        return None
    miejsca = _wyrazy(tekst)
    wynik: NiePytaj | None = None
    w = [x[0] for x in miejsca]
    for i, (s, od, do) in enumerate(miejsca):
        if (s == "bez" and _koniec_bez(w, i)) or (s == "without" and w[i + 1 : i + 2] in (["asking"], ["permission"])):
            if (bez := _zrob_bez_pytania(tekst, miejsca, i)) is not None:
                wynik = _szersze(wynik, NiePytaj(_na_stale(tekst, od, do), bez, cytat, _miejsca_przy(tekst, od, do)))
            continue
        if s not in _PYTAJ or s.startswith(("pytał", "pytal")) or not _nie_pytaj(tekst, miejsca, i):
            continue
        if not zgoda_czyja.jej(tekst, od, do):
            continue
        reszta = cofniecie_o_czym.GRANICA.split(tekst[do : do + cofniecie_o_czym.ZASIEG])[0]
        co, rzecz = cofniecie_o_czym.po_pytaj(reszta)
        if co == WYSYLKA:
            rzecz = rzecz or ("wysylanie",)
        elif co == WSZYSTKO:
            if zgoda_o_czym.nie_pytaj(tekst, od, do) is None:
                if (po := _slowa_gole(reszta)[:1]) and po[0] not in _PUSTE_PO_PYTAJ:
                    continue  # „nie pytaj Ani”
            rzecz = ()
        elif rzecz and set(rzecz) <= _BYLE_CO:
            rzecz = ()
        wynik = _szersze(wynik, NiePytaj(_na_stale(tekst, od, do), rzecz, cytat, _miejsca_przy(tekst, od, do)))
    for m in _NIE_PYTAJ_EN.finditer(tekst):
        if not zgoda_czyja.jej(tekst, m.start("po") - 3, m.start("po")) and "?" in tekst[m.end() : m.end() + 1]:
            continue
        po = _slowa_gole(m["po"])
        if po[:1] and po[0] not in _PUSTE_EN:
            continue  # “don't ask Annie”
        rzecz = tuple(x for x in po if x not in _PUSTE_EN)
        gdzie = _miejsca_przy(tekst, m.start("po"), m.start("po"))
        wynik = _szersze(wynik, NiePytaj(_na_stale(tekst, m.start(), m.end()), rzecz, cytat, gdzie))
    return wynik


def _zrob_bez_pytania(tekst: str, miejsca: list[tuple[str, int, int]], i: int) -> tuple[str, ...] | None:
    """„Zrób to bez pytania” → (), „usuń te foldery bez pytania” → ("usuwanie",). None: zakaz albo wysyłka, przy której
    o zgodzie decydują odbiorcy (`rozpoznaj`)."""
    od, do = miejsca[i][1], miejsca[i][2]
    przed = tekst[max((m.end() for m in _DO_KONCA_ZDANIA.finditer(tekst, 0, od)), default=0) : od]
    przed = re.split(r",|\bi\b|\boraz\b|\band\b", przed)[-1]
    slowa = _slowa_gole(przed)
    if {"nie", "nic", "niczego", "nigdy", "not", "dont", "never", "nothing"} & set(slowa) or not slowa:
        return None
    if not zgoda_czyja.jej(tekst, od, do):
        return None
    if any(_CO_ZLECA[R_USUWANIE].fullmatch(x) for x in slowa):
        return ("usuwanie",)
    if any(_CO_ZLECA[R_LUDZIE].fullmatch(x) for x in slowa) or any(x.startswith("wysyl") for x in slowa):
        return None
    return () if any(wlasne_slowa.rozkaz(x) for x in _norm(przed)) or {"do", "make", "run"} & set(slowa) else None


_PUSTE_PO_PYTAJ = frozenset(
    "mnie mi sie juz wiecej o nas teraz tylko i a bo po prostu w ogole wcale prosze zawsze nigdy ciagle kamil".split()
)


def _szersze(a: NiePytaj | None, b: NiePytaj) -> NiePytaj:
    if a is None:
        return b
    rzecz = () if not a.rzecz or not b.rzecz else a.rzecz + b.rzecz
    return NiePytaj(a.na_stale or b.na_stale, rzecz, b.cytat, tuple(dict.fromkeys(a.gdzie + b.gdzie)))


def _obejmuje_klasy(ma: set[str], nowe: set[str]) -> bool:
    """Czy zapisane „nie pytaj” mówi już o wszystkim z nowego: tak samo szerokie albo szersze w każdej sprawie."""

    def po(klasy: set[str], poczatek: str) -> set[str]:
        return {k for k in klasy if k.startswith(poczatek)}

    zakresy = [(po(ma, x), po(nowe, x)) for x in (O_CZYM, WATEK, GDZIE)]
    return all(not stare or (n and n <= stare) for stare, n in zakresy)


def _na_stale(tekst: str, od: int, do: int) -> bool:
    a = max((m.end() for m in _DO_KONCA_ZDANIA.finditer(tekst, 0, od)), default=0)
    b = next((m.start() for m in _DO_KONCA_ZDANIA.finditer(tekst, do)), len(tekst))
    return bool(_ZAWSZE.search(tekst[a:b])) and not _TYLKO_TU.search(tekst[a:b])


def watek_pracy(p: Any) -> str | None:
    """Zadanie i jego wątek. Gdy rozmowa nie ma wątków (czat w aplikacji, komunikator bez nich), samo zlecenie."""
    m = getattr(p, "miejsce", None)
    if m is not None and getattr(m, "watek", None):
        return f"{m.kanal}:{m.zespol}:{m.rozmowa}:{m.watek}"
    if (r := getattr(p, "rutyna", None)) is not None:
        return f"rutyna:{r}"
    z = getattr(p, "zlecenie", None)
    return f"zlecenie:{z}" if z else (f"{m.kanal}:{m.zespol}:{m.rozmowa}:" if m is not None else None)


def zapisz_nie_pytaj(kto: str, n: NiePytaj, watek: str | None, zespol: str | None = None) -> Zgoda | None:
    """Zapisuje „nie pytaj”. None, gdy taka albo szersza zgoda już jest."""
    if not n.na_stale and not watek:
        return None
    from openkamil import zasada_pytania, zgoda_zasieg

    klasy = {O_CZYM + x for x in n.rzecz} | {GDZIE + x for x in n.gdzie}
    klasy |= set() if n.na_stale else {WATEK + str(watek)}
    o_czym = f" o: {', '.join(n.rzecz)}" if n.rzecz else ""
    o_czym += f", tylko: {', '.join(zgoda_zasieg.po_ludzku(n.gdzie))}" if n.gdzie else ""
    opis = f"robić zlecone rzeczy bez pytania{o_czym} " + ("(na stałe)" if n.na_stale else "(to zadanie i jego wątek)")
    with sesja() as s:
        if n.na_stale and not n.rzecz and not n.gdzie:  # „nie pytaj mnie już o nic” znosi dawne „zawsze pytaj”
            zasada_pytania.zamknij(s, kto)
        for z in _aktywne(s, kto, BEZ_PYTAN):
            ma = set(json.loads(z.klasy or "[]"))
            if any(k.startswith((BEZ_RODZAJU, PYTAJ_O)) for k in ma):
                if not n.rzecz and ma - {k for k in ma if k.startswith((BEZ_RODZAJU, PYTAJ_O))} == klasy:
                    z.cofnieto, z.cofnal = _teraz(), kto  # nowe „nie pytaj” znosi dawne wyjątki
                continue
            if wyjatek_zgody(_widok(z)) is None and _obejmuje_klasy(ma, klasy):
                return None
        z = ZgodaStala(
            kto=kto,
            zespol=zespol,
            rodzaj=BEZ_PYTAN,
            odbiorcy=json.dumps([KAZDY]),
            rutyna=None,
            klasy=json.dumps(sorted(klasy)),
            opis=opis[:300],
            zrodlo="slowa",
            cytat=n.cytat[:2000],
            udzielil=kto,
            utworzono=_teraz(),
            wazna_do=None if n.na_stale else _teraz() + timedelta(days=30),
        )
        s.add(z)
        s.flush()
        return _widok(z)


def _bez_pytan(s: Any, d: Dzialanie) -> list[Zgoda]:
    """Zgody „nie pytaj”, które obejmują to działanie: na stałe albo z tego wątku. Rzeczy właściciela (jego komputer,
    konto, skrzynka) obejmuje tylko jego własne „nie pytaj”; to sprawdza `_ocen_skutek`."""
    return [z for z, w in _nie_pytaj_tu(s, d) if w is None]


def wyjatek_nie_pytaj(d: Dzialanie) -> Zamiar | None:
    """Co osoba wyłączyła z najnowszego „nie pytaj”, a tego kroku dotyczy: „nie pytaj, oprócz umów”."""
    with sesja() as s:
        tu = _nie_pytaj_tu(s, d)
    return max(tu, key=lambda x: x[0].id)[1] if tu else None


def _nie_pytaj_tu(s: Any, d: Dzialanie) -> list[tuple[Zgoda, Zamiar | None]]:
    """Zgody „nie pytaj”, które działają w tym miejscu, i wyjątek, w który to działanie wpada."""
    kto: set[str] = {d.kto}
    if d.kto != SWOBODA_KTO and _jest_wlascicielem(d.kto):
        kto |= {SWOBODA_KTO, *klucze_wlasciciela()}
    ryzyko = d.skutek.ryzyko if d.skutek is not None else frozenset({R_LUDZIE})
    opis = "\n".join([d.tytul, *(x for g in (d.skutek.rzecz if d.skutek else ()) for x in g)])
    wynik = []
    for z in _aktywne(s, frozenset(kto), BEZ_PYTAN):
        klasy = json.loads(z.klasy or "[]")
        tu = [k.removeprefix(WATEK) for k in klasy if k.startswith(WATEK)]
        if tu and d.watek not in tu:
            continue
        w = _widok(z)
        if (tam := _wylaczone_miejsce(w, d)) is not None:
            wynik.append((w, tam))
            continue
        bez = {k.removeprefix(BEZ_RODZAJU) for k in klasy if k.startswith(BEZ_RODZAJU)}
        if bez & {d.rodzaj, *ryzyko}:
            continue
        if o_czym := [k.removeprefix(O_CZYM) for k in klasy if k.startswith(O_CZYM)]:
            if not (ryzyko and ryzyko <= _skutki_slowem(o_czym)) and not all(_pada(x, opis) for x in o_czym):
                continue
        if not _w_tym_miejscu({k.removeprefix(GDZIE) for k in klasy if k.startswith(GDZIE)}, d):
            continue
        cale = replace(d, tresc=d.tresc or d.argumenty)
        wyjatek = wyjatek_zgody(w) if d.skutek is not None else None
        wynik.append((w, wyjatek if wyjatek is not None and wyklucza(wyjatek, cale) else None))
    return wynik


def _wylaczone_miejsce(z: Zgoda, d: Dzialanie) -> Zamiar | None:
    """„Nie pytaj o zmiany w folderze Oferty, ale w folderze Faktury pytaj”: w Fakturach Kamil pyta, o cokolwiek innego
    chodziło w reszcie zdania."""
    from openkamil import zgoda_zasieg

    for f in zgoda_zasieg.wyjatki(z.cytat or ""):
        if (gdzie := zgoda_zasieg.miejsca(f)) and _w_tym_miejscu(set(gdzie), d, na_pewno=True):
            return Zamiar(COFNIJ, rzecz=tuple(zgoda_zasieg.po_ludzku(gdzie)))
    return None


def _w_tym_miejscu(gdzie: set[str], d: Dzialanie, *, na_pewno: bool = False) -> bool:
    """„Nie pytaj o wpisy na #proba” nie mówi nic o #social ani o mailach. Sama nazwa programu, której z wywołania nie
    widać („maile w Gmailu”), nie zawęża."""
    from openkamil import zgoda_zasieg

    if not gdzie:
        return True
    tam = zgoda_zasieg.w_miejscu(gdzie, set(d.odbiorcy) - wlasne(d.kto), d.tytul, d.tresc or d.argumenty, d.pola or {})
    return tam is True or (tam is None and not na_pewno and all(x.startswith(zgoda_zasieg.PROGRAM) for x in gdzie))


def jest_nie_pytaj(id_: int) -> bool:
    z = zgoda(id_)
    return z is not None and z.rodzaj == BEZ_PYTAN


def skutek_rodzaju(d: Dzialanie) -> Skutek | None:
    """Skutek usunięcia i płatności, których narzędzie nie opisało dokładniej: nazwą rzeczy jest tytuł działania."""
    if d.rodzaj == PLATNOSC:
        return Skutek(frozenset({R_PLATNOSC}))
    if d.rodzaj != USUN:
        return None
    return Skutek(frozenset() if d.odwracalne else frozenset({R_USUWANIE}), ((d.tytul,),) if d.tytul else ())


def wylacz_ryzyko(slowa: Slowa) -> list[str]:
    """„Pytaj mnie przed usuwaniem”: zgody „nie pytaj” zostają, ale bez tego skutku. Oddaje jego nazwy."""
    tekst, znane = zdjecie_zasady.bez_tresci(slowa.tekst), set()
    for i, (s, _od, do) in enumerate(miejsca := _wyrazy(tekst)):
        if s in _PYTAJ and not s.startswith(("pytał", "pytal")) and not _nie_pytaj(tekst, miejsca, i):
            reszta = cofniecie_o_czym.GRANICA.split(tekst[do : do + cofniecie_o_czym.ZASIEG])[0]
            znane |= _skutki_slowem(_slowa_gole(reszta))
    if not znane:
        return []
    with sesja() as s:
        wiersze = _aktywne(s, slowa.kto, BEZ_PYTAN)
        for z in wiersze:
            z.klasy = json.dumps(sorted({*json.loads(z.klasy or "[]"), *(BEZ_RODZAJU + x for x in znane)}))
        return sorted(znane) if wiersze else []


# --- własne adresy osoby ----------------------------------------------------------------------------------------------
def dodaj_wlasny_adres(kto: str, adres: str, zrodlo: str) -> None:
    """Adres należący do samej osoby (jej skrzynka, mail z profilu). Wołają go kod skrzynki i komunikatora."""
    a = odbiorca(adres)
    with sesja() as s:
        if s.get(WlasnyAdres, (kto, a)) is None:
            s.add(WlasnyAdres(kto=kto, adres=a, zrodlo=zrodlo[:40], dodano=_teraz()))


def z_zewnatrz(kto: str, odbiorcy: Iterable[str]) -> bool:
    """Czy wśród odbiorców jest cudzy adres mail."""
    return any(o.startswith("mail:") and o not in wlasne(kto) for o in odbiorcy)


def wlasne(kto: str) -> set[str]:
    with sesja() as s:
        moje = {kto, *s.scalars(select(WlasnyAdres.adres).where(WlasnyAdres.kto == kto))}
    if _jest_wlascicielem(kto):  # z aplikacji „wyślij mi to na Slacka” to też wiadomość do siebie
        from openkamil.kanaly import tozsamosc

        moje |= tozsamosc.klucze()
    return moje


# --- zgody stałe ------------------------------------------------------------------------------------------------------
_CZASOWNIK = {MAIL: "wysyłać maile", **dict.fromkeys(DM, "pisać wiadomości"), **dict.fromkeys(WPISY, "pisać wpisy"),
              DOSTAWCA_AI: "dawać do sprawdzenia i zlecać obrazy"}  # fmt: skip


def _opis(rodzaj: str, odbiorcy: tuple[str, ...], rutyna: str | None) -> str:
    co = _CZASOWNIK.get(rodzaj, rodzaj)
    if KAZDY in odbiorcy:
        return (f"{co} do każdego (ustawione w aplikacji)" + (f" (rutyna {rutyna})" if rutyna else ""))[:300]
    komu = ", ".join(_krotko(o) for o in odbiorcy[:5]) + (" i inni" if len(odbiorcy) > 5 else "")
    t = f"{co} do: {komu}" if komu else co
    return (t + (f" (rutyna {rutyna})" if rutyna else ""))[:300]


def _czyje(kolumna: Any, kto: Kto) -> Any:
    return kolumna.in_(kto) if isinstance(kto, frozenset) else kolumna == kto


def _aktywne(s: Any, kto: Kto, rodzaj: str | None = None) -> list[ZgodaStala]:
    q = select(ZgodaStala).where(ZgodaStala.cofnieto.is_(None))
    if kto is not None:
        q = q.where(_czyje(ZgodaStala.kto, kto))
    q = q.where(ZgodaStala.rodzaj == rodzaj if rodzaj else ZgodaStala.rodzaj != PYTAJ)
    teraz = _teraz()
    wazne = [z for z in s.scalars(q.order_by(ZgodaStala.id)) if z.wazna_do is None or _utc(z.wazna_do) > teraz]
    if rodzaj is None:
        wazne = [z for z in wazne if z.rodzaj != PYTAJ]  # to nie zgoda: nikt nie bierze jej za pozwolenie
    return [z for z in wazne if not z_odmowy(z)]


def _sama_rzecz(w: Zamiar) -> tuple[Any, ...]:
    return w.rodzaje, w.rzecz, w.opisane


def _zapisz(
    d: Dzialanie,
    odbiorcy: tuple[str, ...],
    zrodlo: str,
    udzielil: str,
    cytat: str | None,
    wazna_do: datetime | None,
    opis: str | None,
    klasy: Collection[str] | None = None,
) -> Zgoda:
    klasy = frozenset(klasy_dzialania(d) if klasy is None else klasy)
    klasy = sorted(k for k in klasy if k in PYTANE or k.startswith((ZRODLO, dane_osob.ZNACZNIK)))
    nowe = zastrzezenie(cytat, zgoda_jest=True) if cytat else None
    with sesja() as s:
        for z in _aktywne(s, d.kto, d.rodzaj):  # ta sama albo szersza już jest: nie dublujemy
            if (w := wyjatek_zgody(_widok(z))) is not None and wyklucza(w, d):
                continue  # tamta zgoda ma od tego wyjątek, a ta go znosi
            if nowe is not None and (w is None or _sama_rzecz(w) != _sama_rzecz(nowe)):
                continue  # ta sama zgoda, ale teraz z wyjątkiem: musi zostać zapisany
            if z.rutyna == d.rutyna and set(odbiorcy) <= set(json.loads(z.odbiorcy)):
                if set(klasy) <= set(json.loads(z.klasy or "[]")):
                    return _widok(z)
        z = ZgodaStala(
            kto=d.kto,
            zespol=d.zespol,
            rodzaj=d.rodzaj,
            odbiorcy=json.dumps(list(odbiorcy), ensure_ascii=False),
            rutyna=d.rutyna,
            klasy=json.dumps(klasy),
            opis=(opis or _opis(d.rodzaj, odbiorcy, d.rutyna))[:300],
            zrodlo=zrodlo,
            cytat=(cytat or None) and cytat[:2000],
            udzielil=udzielil,
            utworzono=_teraz(),
            wazna_do=wazna_do,
        )
        s.add(z)
        s.flush()
        return _widok(z)


def udziel(
    d: Dzialanie,
    zrodlo: Slowa | Przycisk,
    *,
    wazna_do: datetime | None = None,
    opis: str | None = None,
    klasy: Collection[str] | None = None,
    cytat: str | None = None,
) -> Zgoda:
    """Zgoda stała na taki rodzaj działania wobec tych samych odbiorców i tych samych klas treści co `d`. `klasy`: inne
    klasy, gdy przycisk wprost je wymienia. `cytat`: słowa osoby z wyjątkiem od zgody, którą zapisuje jej kliknięcie.

    Tylko z wyraźnych słów osoby, której dotyczy działanie (rozpoznanych przez `rozpoznaj`, a odbiorcy muszą w nich
    paść: ona sama, ten kanał, wpisany adres), albo z jej przycisku (także właściciela konta). Płatności i usuwania nie
    obejmuje nigdy."""
    if d.rodzaj in ZAWSZE_PYTAJ:
        raise BladZgody("płatności i usuwanie zawsze wymagają zgody za każdym razem")
    if d.rodzaj in BEZ_PYTANIA_ZAWSZE:
        raise BladZgody("na to zgoda nie jest potrzebna")
    if isinstance(zrodlo, Slowa):
        if zrodlo.kto != d.kto:
            raise BladZgody("zgodę może dać tylko osoba, której dotyczy działanie")
        z = rozpoznaj(zrodlo)
        if z is None or z.intencja != STALA:
            raise BladZgody("w słowach tej osoby nie ma zgody na działanie bez pytania")
        if z.rodzaje and d.rodzaj not in z.rodzaje:
            raise BladZgody("zgoda w słowach dotyczy innego rodzaju działania")
        if obejmuje(z, d, zrodlo) is None:
            raise BladZgody("„bez pytania” stoi w tych słowach przy czymś innym")
        if obcy := spoza_slow(d, zrodlo):
            raise BladZgody(
                "odbiorca spoza słów osoby: " + ", ".join(_krotko(o) for o in obcy[:5]) + "; zgoda po kliknięciu karty"
            )
        jest_wyjatek = z.cofa is not None or zastrzezenie(zrodlo.tekst) is not None
        cytat = " ".join(zrodlo.tekst.split()) if jest_wyjatek else z.cytat  # wyjątek może stać na końcu
        return _zapisz(d, d.odbiorcy, "slowa", zrodlo.kto, cytat, wazna_do, opis)
    if isinstance(zrodlo, Przycisk):
        if zrodlo.kto != d.kto and not zrodlo.wlasciciel:
            raise BladZgody("zgodę może dać tylko osoba, której dotyczy działanie, albo właściciel konta")
        return _zapisz(d, d.odbiorcy, "przycisk", zrodlo.kto, cytat, wazna_do, opis, klasy)
    raise BladZgody("zgoda tylko ze słów osoby albo z przycisku")


def _powiedziany(o: str, slowa: Slowa, kto: str, wlasne_adresy: set[str]) -> bool:
    """Odbiorca jest w słowach osoby: ona sama, ten kanał („tutaj”), adres albo identyfikator wpisany w wiadomość."""
    if o in wlasne_adresy or o == kto or o == slowa.rozmowa:
        return True
    if o.startswith("mail:"):
        return wlasne_slowa.jest_adres([slowa.tekst], _krotko(o))
    tekst = slowa.tekst.casefold()
    return o.rsplit(":", 1)[-1].casefold() in tekst


def spoza_slow(d: Dzialanie, slowa: Slowa) -> tuple[str, ...]:
    """Odbiorcy działania, którzy nie padli w słowach osoby. Zgoda ze słów ich nie obejmuje: pierwszy raz dostają
    kartę, a jej kliknięcie (przycisk tej osoby) może zapisać zgodę."""
    moje = wlasne(slowa.kto)
    return tuple(o for o in d.odbiorcy if not _powiedziany(o, slowa, slowa.kto, moje))


def nieznani(d: Dzialanie, wiadomosci: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """Adresy maila, których osoba sama nie wpisała, nie są jej i których nie zna (`Dzialanie.znani`). Jednorazowe
    „wyślij to” ich nie obejmuje, bo adres mógł przyjść z cudzej treści."""
    if d.rodzaj != MAIL:
        return ()
    pewne = wlasne(d.kto) | {odbiorca(o) for o in d.znani}
    return tuple(
        _krotko(o) for o in d.odbiorcy if o not in pewne and not wlasne_slowa.jest_adres(wiadomosci, _krotko(o))
    )


def dla_rutyny(
    rutyna: str | int,
    slowa: Slowa,
    rodzaj: str,
    odbiorcy: tuple[str, ...] | list[str],
    tresc_wzor: str = "",
    *,
    opis: str | None = None,
    wazna_do: datetime | None = None,
) -> Zgoda | None:
    """Założenie rutyny wyraźnymi słowami to zgoda na jej stałe działanie (punkt 2 modelu).

    Obejmuje tylko odbiorców, którzy padli w słowach osoby (ona sama, ten kanał, wpisany adres). Dla innych
    odbiorców zgody nie ma, więc każde uruchomienie dostanie kartę. None: nie ma żadnego takiego odbiorcy."""
    if rodzaj in ZAWSZE_PYTAJ:
        return None
    d = Dzialanie(slowa.kto, rodzaj, tuple(odbiorcy), tresc_wzor, rutyna=rutyna)
    moje = wlasne(slowa.kto)
    tak = tuple(o for o in d.odbiorcy if _powiedziany(o, slowa, slowa.kto, moje))
    if not tak or rodzaj in BEZ_PYTANIA_ZAWSZE:
        return None
    return _zapisz(d, tak, "rutyna", slowa.kto, " ".join(slowa.tekst.split())[:2000], wazna_do, opis)


def potwierdzenie(z: Zgoda, kiedy: str = "", co: str = "") -> str:
    """Jedno zdanie przy zakładaniu: „Codziennie o 9:00 wyślę Ci raport na jan@firma.pl bez pytania. …”."""
    moje = wlasne(z.kto)
    do_siebie = all(o in moje for o in z.odbiorcy)
    gdzie = {
        MAIL: "na maila" if do_siebie else "na " + ", ".join(_krotko(o) for o in z.odbiorcy),
        SLACK_DM: "w prywatnej wiadomości",
        TEAMS_DM: "na czacie" if do_siebie else "w prywatnej wiadomości",
        TELEGRAM_DM: "w prywatnej rozmowie",
        DISCORD_DM: "w wiadomości prywatnej",
    }.get(z.rodzaj, "na kanał")
    czasownik = "wyślę Ci" if do_siebie else "wyślę"
    poczatek = " ".join(x for x in (kiedy.strip(), czasownik, co.strip(), gdzie) if x)
    return f"{poczatek[:1].upper()}{poczatek[1:]} bez pytania. Żeby to zmienić, napisz „od teraz pytaj mnie”."


def lista(kto: Kto, *, z_cofnietymi: bool = False, ile: int = 500) -> list[Zgoda]:
    """Zgody osoby do ekranu „Na co Kamil ma zgodę”, najnowsze pierwsze. `kto=None`: wszystkich (widok właściciela
    konta w aplikacji); zbiór kluczy: jednej osoby, która pisze z kilku miejsc (`klucze_wlasciciela`)."""
    with sesja() as s:
        if z_cofnietymi:
            q = select(ZgodaStala).where(ZgodaStala.rodzaj != PYTAJ).order_by(ZgodaStala.id.desc()).limit(ile)
            if kto is not None:
                q = q.where(_czyje(ZgodaStala.kto, kto))
            return [_widok(z) for z in s.scalars(q) if z.cofnieto is not None or not z_odmowy(z)]
        return [_widok(z) for z in reversed(_aktywne(s, kto))][:ile]


def zgoda(id_: int) -> Zgoda | None:
    with sesja() as s:
        z = s.get(ZgodaStala, id_)
        return _widok(z) if z else None


def cofnij(id_: int, kto: str, *, wlasciciel: bool = False) -> bool:
    """Przycisk „Cofnij”: od tej chwili działanie wraca do pytania. Cofnąć może osoba albo właściciel konta."""
    warunki = [ZgodaStala.id == id_, ZgodaStala.cofnieto.is_(None)]
    if not wlasciciel:
        warunki.append(ZgodaStala.kto == kto)
    with sesja() as s:
        r = s.execute(
            update(ZgodaStala)
            .where(*warunki)
            .values(cofnieto=_teraz(), cofnal=kto)
            .execution_options(synchronize_session=False)
        )
        if r.rowcount != 1:
            return False
        z = s.get(ZgodaStala, id_)
    _cofnij_razem([z], kto)
    _slowa_rutyn_bez_zgody([z.rutyna])
    return True


def _cofnij_razem(cofniete: list[ZgodaStala], kto: str) -> list[Zgoda]:
    """Zadanie może mieć na to samo miejsce kilka zgód (z zakładania, z karty, ze słów): cofnięcie wygrywa z każdą."""
    from openkamil import zakres_wpis

    numery = {n for z in cofniete if z.rutyna is not None for n in zakres_wpis.razem_z(z)}
    with sesja() as s:
        reszta = [z for n in sorted(numery) if (z := s.get(ZgodaStala, n)) is not None and z.cofnieto is None]
        for z in reszta:
            z.cofnieto, z.cofnal = _teraz(), kto
        s.flush()
        return [_widok(z) for z in reszta]


def _slowa_rutyn_bez_zgody(numery: list[str | None]) -> None:
    """Cofnięta zgoda stałego zadania: słowa, którymi je założono, też przestają nią być."""
    from openkamil import rutyny

    for nr in {n for n in numery if n and n.isdigit()}:
        rutyny.ogranicz_slowa(int(nr), [rutyny.KAZDE_MIEJSCE])


def _slowa_zadan_bez_zgody(slowa: Slowa, z: Zamiar) -> None:
    """„Pytaj mnie przed każdym wpisem na kanale” obejmuje też stałe zadania, które same nie mają zgody na taki wpis:
    wysyłały na podstawie słów, którymi je założono."""
    from openkamil import rutyny

    adresy = {a.casefold() for a in _ADRES.findall(slowa.tekst) if "@" in a}
    if z.rodzaje == {MAIL} and adresy:  # „nie pisz do Kowalski@… bez pytania”: maile do innych idą jak dotąd
        miejsca = sorted(adresy)
    else:
        miejsca = [rutyny.RODZAJ_WYSYLKI.format(x) for x in z.rodzaje] or [rutyny.KAZDE_MIEJSCE]
    for r in rutyny.lista(slowa.kto):
        rutyny.ogranicz_slowa(r["id"], miejsca)


def cofnij_rutyne(rutyna: str | int, kto: str = "rutyna") -> int:
    """Usunięcie rutyny cofa jej zgody. Zwraca, ile cofnięto."""
    with sesja() as s:
        r = s.execute(
            update(ZgodaStala)
            .where(ZgodaStala.rutyna == str(rutyna), ZgodaStala.cofnieto.is_(None))
            .values(cofnieto=_teraz(), cofnal=kto)
            .execution_options(synchronize_session=False)
        )
        return r.rowcount


_NUMER_ZGODY = re.compile(r"zgod\w*\s+(?:nr\.?|numer)?\s*(\d{1,9})\b", re.IGNORECASE)


_ADRES = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|#[\w-]+")


def _nazwany(z: ZgodaStala, adresy: set[str]) -> bool:
    tekst = f"{z.odbiorcy} {z.opis}".casefold()
    return any(re.search(rf"(?<![\w.+-]){re.escape(a)}(?![\w-])", tekst) for a in adresy)


def _nazwy(z: ZgodaStala) -> str:
    """Słowa, którymi osoba może nazwać tę zgodę: opis, kanał i nazwa stałego zadania."""
    from openkamil import rutyny

    r = rutyny.jedna(int(z.rutyna)) if (z.rutyna or "").isdigit() else None
    return f"{z.opis} {(r or {}).get('nazwa') or ''}"


def _o_temacie(temat: tuple[str, ...], tekst: str) -> bool:
    """Cała nazwa: „impreza firmowa” to nie każde zadanie ze słowem „firmowe”."""
    klasy = klasy_tresci(tekst)
    return any(all(zgoda_wyjatek.pasuje((x,), "", tekst, klasy) for x in t.split() if len(x) > 3) for t in temat)


def _zadania_o(temat: tuple[str, ...], kto: str) -> set[str]:
    """Numery stałych zadań tej osoby, które są o tym: z nazwy albo z polecenia."""
    from openkamil import rutyny

    return {str(r["id"]) for r in rutyny.lista(kto) if _o_temacie(temat, f"{r['nazwa']}\n{r['tresc']}")}


def _o_czym_innym(s: Any, x: ZgodaStala) -> bool:
    """Zgoda na jedno stałe zadanie albo na jedną nazwaną rzecz („wpisy o menu”). Szersza obejmuje każdy temat."""
    from openkamil import zakres

    if x.rutyna is not None:
        return True
    z = zakres._wczytaj(s, x) if x.rodzaj == zakres.RODZAJ else None
    return z is not None and bool(z.grupa)


def _zawez_do_tematu(s: Any, z: Zamiar, cel: list[ZgodaStala], kto: str) -> tuple[list[ZgodaStala], list[str], bool]:
    """„Nie pisz o parkingu bez pytania”: cofa zgody o parkingu i te tak szerokie, że go obejmują. Zgoda na inne stałe
    zadanie albo inną nazwaną rzecz zostaje, ale z dopiskiem, że o tym temacie pyta. Oddaje też numery zadań
    o nim i to, czy temat w ogóle zawęża (sama nazwa, której nie ma w żadnej zgodzie ani zadaniu, nie zawęża)."""
    zadania = _zadania_o(z.temat, kto)
    o_tym = [x for x in cel if x.rutyna in zadania or _o_temacie(z.temat, _nazwy(x))]
    if not z.temat_wprost and not o_tym and not zadania:
        return cel, [], False
    wynik = []
    for x in cel:
        if x in o_tym or not _o_czym_innym(s, x):
            wynik.append(x)
        elif z.temat_wprost:
            x.klasy = json.dumps(sorted({*json.loads(x.klasy or "[]"), *(PYTAJ_O + t for t in z.temat)}))
    return wynik, sorted(zadania), True


def numery_zgod(tekst: str) -> set[int]:
    return {int(m) for m in _NUMER_ZGODY.findall(tekst)} | cofniecie_en.numery(tekst)


_KANAL = re.compile(r"#[\w-]+")  # nazwa miejsca, nie temat: na #oferty nie każdy wpis jest ofertą


def _w_calosci(s: Any, x: ZgodaStala, prosba: Any) -> bool:
    """Czy zgoda mieści się cała w tym, o co osoba każe pytać. Szersza zostaje: o tę jedną rzecz zapyta sama prośba."""
    from openkamil import zakres, zasada_pytania, zgoda_zasieg

    if prosba.rodzaje:
        jej = zakres.rodzaje_wiersza(s, x) | {zasada_pytania.R_LUDZIE}
        if not prosba.rodzaje & (
            jej if prosba.rodzaje <= {zasada_pytania.R_LUDZIE} else jej - {zasada_pytania.R_LUDZIE}
        ):
            return False
    if (temat := (*prosba.temat, *prosba.rzecz)) and not _o_temacie(temat, _KANAL.sub(" ", _nazwy(x))):
        return False
    if not prosba.gdzie:
        return True
    tam = zgoda_zasieg.zgoda_w(prosba.gdzie, _widok(x))
    return tam is True or (tam is None and bool(temat))


def cofnij_slowami(slowa: Slowa) -> list[Zgoda]:
    """„Od teraz pytaj mnie przed wysłaniem”: cofa zgody tej osoby (wszystkie, tylko wymienionego rodzaju albo
    tylko wymienione numerem: „cofnij zgodę nr 3”)."""
    from openkamil.zgoda_dopelnienie import bez_dopowiedzen

    slowa = replace(slowa, tekst=bez_dopowiedzen(slowa.tekst))
    z = rozpoznaj(slowa)
    if z is not None and z.intencja == STALA:  # „raporty wysyłaj bez pytania, ale o oferty zawsze pytaj”
        z = z.cofa
    if z is None or z.raz:
        return []
    from openkamil import zakres, zasada_pytania

    numery = numery_zgod(slowa.tekst)
    with sesja() as s:
        cel = [
            x
            for x in _aktywne(s, slowa.kto)
            if (
                x.id in numery
                if numery
                else (not z.rodzaje and not z.rzecz)
                or bool(z.rodzaje & zakres.rodzaje_wiersza(s, x))
                or cofniecie_o_czym.pasuje(z.rzecz, _nazwy(x))
                or _nazwany(x, {a.casefold() for a in z.rzecz if "@" in a})
            )
        ]
        prosby = () if numery else zasada_pytania.zasady(slowa.tekst)
        waska = zasada_pytania.o_jednym(prosby, z)
        if not numery and not waska and (z.rodzaje or z.rzecz):  # „nie pytaj” zostaje, ale z tym wyjątkiem
            for x in _aktywne(s, slowa.kto, BEZ_PYTAN):
                nowe = {BEZ_RODZAJU + k for k in z.rodzaje} | {PYTAJ_O + k for k in z.rzecz if "@" not in k}
                x.klasy = json.dumps(sorted({*json.loads(x.klasy or "[]"), *nowe}))
            cel = [x for x in cel if x.rodzaj != BEZ_PYTAN]
        if waska:  # „przed wpisem na #social”: zgoda na inne kanały zostaje
            cel = [x for x in cel if any(_w_calosci(s, x, w) for w in prosby)]
        elif not numery and (adresy := {a.casefold() for a in _ADRES.findall(slowa.tekst)}):
            if any(_nazwany(x, adresy) for x in cel):  # „nie pisz do Kowalski@… bez pytania”: zgoda dla innych zostaje
                cel = [x for x in cel if _nazwany(x, adresy) or x.rodzaj == zakres.RODZAJ or KAZDY in x.odbiorcy]
        caly_rodzaj, zadania = not numery and not waska and z.ogolne, []
        if caly_rodzaj and z.temat:
            cel, zadania, zawezone = _zawez_do_tematu(s, z, cel, slowa.kto)
            caly_rodzaj = not zawezone
        for x in cel:
            x.cofnieto, x.cofnal = _teraz(), slowa.kto
        s.flush()
        cofniete, numery_rutyn = [_widok(x) for x in cel], [x.rutyna for x in cel]
    cofniete += _cofnij_razem(cel, slowa.kto)
    _slowa_rutyn_bez_zgody([*numery_rutyn, *zadania])
    if caly_rodzaj:
        _slowa_zadan_bez_zgody(slowa, z)
    return cofniete


def tylko_w_miejscu(numery: Collection[int], tekst: str) -> tuple[set[int], list[Zgoda]]:
    """Ze wskazanych zgód te, które mieszczą się całe w miejscu nazwanym w tych słowach, i osobno szersze."""
    from openkamil import zasada_pytania

    prosby = zasada_pytania.zasady(tekst)
    with sesja() as s:
        wiersze = [x for n in sorted(numery) if (x := s.get(ZgodaStala, n)) is not None]
        zostaja = [x for x in wiersze if not any(_w_calosci(s, x, w) for w in prosby)]
        return {x.id for x in wiersze if x not in zostaja}, [_widok(x) for x in zostaja]


def cofnij_opisane(slowa: Slowa, numery: Collection[int] | None = None, zadania: Collection[int] = ()) -> list[Zgoda]:
    """Cofnięcie wskazanych zgód, a przy zadaniach (ich numery) także ich samodzielnych wysyłek. `numery=None` bez zadań:
    wszystkie zgody tej osoby i samodzielne wysyłki wszystkich jej stałych zadań."""
    wszystko = numery is None and not zadania
    rutyny_, numery = {str(n) for n in zadania}, set(numery or ())
    with sesja() as s:
        cel = [x for x in _aktywne(s, slowa.kto) if wszystko or x.id in numery or x.rutyna in rutyny_]
        for x in cel:
            x.cofnieto, x.cofnal = _teraz(), slowa.kto
        s.flush()
        cofniete, rutyn = [_widok(x) for x in cel], [x.rutyna for x in cel]
    cofniete += _cofnij_razem(cel, slowa.kto)
    _slowa_rutyn_bez_zgody([*rutyn, *sorted(rutyny_)])
    if wszystko:
        _slowa_zadan_bez_zgody(replace(slowa, tekst=""), Zamiar(COFNIJ))
    return cofniete


# --- ocena ryzyka -----------------------------------------------------------------------------------------------------
SWOBODA_KTO = "wlasciciel"  # zgody z ustawień w aplikacji należą do właściciela konta (jak `pamiec.WLASCICIEL`)


def _jest_wlascicielem(kto: str) -> bool:
    """Czy to właściciel konta Kamila: „wlasciciel” (aplikacja, rutyny) albo jego klucz „kanal:zespol:osoba”."""
    if kto == SWOBODA_KTO:
        return True
    czesci = kto.split(":", 2)
    if len(czesci) != 3:
        return False
    try:
        from openkamil.zespol import zespol

        return zespol().wlasciciel(czesci[0], czesci[1]) == czesci[2]
    except Exception:  # noqa: BLE001  (bez wiedzy o zespole swoboda nie obowiązuje, Kamil pyta)
        return False


def klucze_wlasciciela() -> frozenset[str]:
    """Właściciel jest jedną osobą w aplikacji i we wszystkich komunikatorach."""
    from openkamil.kanaly import tozsamosc

    return frozenset({SWOBODA_KTO} | tozsamosc.klucze())


def na_dostawce(kto: str, dostawca: str) -> Zgoda | None:
    """Zapisana zgoda tej osoby na pokazywanie pracy temu dostawcy AI."""
    klucze = {kto}
    if _jest_wlascicielem(kto):
        klucze |= klucze_wlasciciela()
    with sesja() as s:
        wiersze = [_widok(z) for k in sorted(klucze) for z in _aktywne(s, k, DOSTAWCA_AI)]
    return next((z for z in wiersze if f"ai:{dostawca}" in z.odbiorcy), None)


def swoboda() -> dict[str, bool]:
    """Co właściciel ustawił w aplikacji jako „bez pytania” (mail, wiadomości, wpisy). Czyta bazę przy każdym wywołaniu.

    Włączone, gdy choć jeden rodzaj idzie bez karty: przełącznik nie może mówić „Pytaj”, gdy coś wychodzi samo. Zgoda
    sprzed Telegrama i Discorda obejmuje dalej tylko Slacka i Teams, póki właściciel nie włączy jej jeszcze raz."""
    with sesja() as s:
        aktywne = {z.rodzaj for z in _aktywne(s, SWOBODA_KTO) if KAZDY in json.loads(z.odbiorcy)}
    return {nazwa: any(r in aktywne for r in rodzaje) for nazwa, rodzaje in SWOBODA.items()}


def ustaw_swobode(nazwa: str, bez_pytania: bool) -> dict[str, bool]:
    """Przełącznik z aplikacji (klika właściciel). Włączenie: zgoda stała na ten rodzaj do każdego odbiorcy; wyłączenie
    cofa ją od razu. Nadal pytają: usuwanie, płatności, nowa treść z ofertą, umową, zobowiązaniem pieniężnym albo danymi
    osobowymi (zgoda bez treści ich nie obejmuje) i wszystko, czego tu nie ma."""
    if nazwa not in SWOBODA:
        raise BladZgody(f"nieznane ustawienie: {nazwa}")
    for rodzaj in SWOBODA[nazwa]:
        if bez_pytania:
            udziel(Dzialanie(SWOBODA_KTO, rodzaj, (KAZDY,)), Przycisk(SWOBODA_KTO, True))
        else:
            with sesja() as s:
                ids = [z.id for z in _aktywne(s, SWOBODA_KTO, rodzaj) if KAZDY in json.loads(z.odbiorcy)]
            for id_ in ids:
                cofnij(id_, SWOBODA_KTO, wlasciciel=True)
    return swoboda()


SWOBODA_NAZWY = {"mail": "Maile", "wiadomosci": "Wiadomości prywatne", "wpisy": "Wpisy na kanałach"}  # jak w aplikacji
SWOBODA_GDZIE = "Ustawienia › Na co Kamil ma zgodę › Ile swobody ma Kamil"


def swoboda_obejmie(d: Dzialanie) -> str | None:
    """Które ustawienie „Ile swobody ma Kamil” puściłoby to działanie bez karty („mail”, „wiadomosci”, „wpisy”), albo
    None: gdy już jest włączone, gdy to nie właściciel, gdy nie ma odbiorcy poza zlecającym, przy usuwaniu, płatności
    i treści z ofertą, umową, zobowiązaniem albo danymi osobowymi (tego swoboda nie obejmuje, jak w `ocen`)."""
    nazwa = next((n for n, rodzaje in SWOBODA.items() if d.rodzaj in rodzaje), None)
    if nazwa is None or not _jest_wlascicielem(d.kto):
        return None
    moje = wlasne(d.kto)
    if not any(o not in moje for o in d.odbiorcy):
        return None
    if klasy_dzialania(d) & RYZYKOWNE:
        return None
    return None if swoboda()[nazwa] else nazwa


def _podpowiedz_swobody(d: Dzialanie) -> str:
    nazwa = swoboda_obejmie(d)
    if nazwa is None:
        return ""
    wzor = tu("bez pytania pójdzie, gdy właściciel włączy „{}” w aplikacji ({})")
    return polacz("; ", dwa(wzor, dwa(SWOBODA_NAZWY[nazwa]), miejsce_w_aplikacji(SWOBODA_GDZIE)))


def klasy_dzialania(d: Dzialanie) -> frozenset[str]:
    """Co jest w treści: to, co widzi kod, i to, co dopisał model. Bez opisu treść w języku spoza list słów ma własną
    klasę, bo wtedy kod nic o niej nie wie."""
    tekst = f"{d.tytul}\n{d.tresc}"
    opisane = frozenset(d.opisane or ())
    klasy = klasy_tresci(tekst) | (opisane - frozenset(dane_osob.W_TRESCI))
    if klasy_slowa.zobowiazanie(tekst, klasy):
        klasy |= {ZOBOWIAZANIE}
    if not d.widziane and (ZOBOWIAZANIE in opisane or klasy_slowa.nowe_zobowiazanie(tekst)):
        klasy |= {NOWE_ZOBOWIAZANIE}
    if klasy_slowa.haslo(tekst):
        klasy |= {HASLO}
    if rodzaje := dane_osob.z_opisu(opisane) | klasy_slowa.dane(tekst):  # „dane_osobowe” zawsze z rodzajem
        klasy |= {dane_osob.KLASA, *dane_osob.do_zapisu(rodzaje)}
    return klasy | {INNY_JEZYK} if d.opisane is None and obcy(d.tresc) else klasy


def czego_nie_obejmuje(klasy: Collection[str], zgodzone: Collection[str]) -> frozenset[str]:
    """Klasy treści, na które nie ma zgody. Dane osób liczą się rodzajami: zgoda na zarobki nie obejmuje PESEL-u."""
    if NOWE_ZOBOWIAZANIE in klasy:
        klasy = {*klasy} - {ZOBOWIAZANIE}
    if "obietnica" in zgodzone:  # zgoda sprzed podziału: obietnica obejmowała też zobowiązania
        zgodzone = {*zgodzone, ZOBOWIAZANIE}
    nowe = (frozenset(klasy) & PYTANE) - frozenset(zgodzone) - {dane_osob.KLASA}
    if dane_osob.KLASA not in klasy:
        return nowe
    rodzaje = dane_osob.zgodzone([k for k in klasy if k != dane_osob.KLASA]) or {dane_osob.INNE}
    dane = rodzaje - dane_osob.zgodzone(zgodzone) - {dane_osob.NAZWISKA}
    return nowe | {dane_osob.KLASA, *dane_osob.do_zapisu(dane)} if dane else nowe


def _czytaja_obcy(d: Dzialanie) -> bool:
    """Czy wysłane przeczyta ktoś spoza zespołu. Gdy nie wiadomo: tak."""
    if d.rodzaj not in WPISY:
        return True
    if d.obcy_czytaja is not None:
        return d.obcy_czytaja
    from openkamil.kanaly import zewnetrzne
    from openkamil.rozmowa.model import Miejsce

    miejsca = [o.split(":") for o in d.odbiorcy]
    if d.rodzaj != SLACK_WPIS or not miejsca or any(len(m) != 3 for m in miejsca):
        return True
    return any(zewnetrzne._sprawdz(Miejsce(*m, ""), "", True) for m in miejsca)


def brakuje(d: Dzialanie, klasy: Collection[str], zgodzone: Collection[str]) -> frozenset[str]:
    """`czego_nie_obejmuje` dla tego działania: cena, oferta albo umowa wspomniana na kanale samego zespołu to zwykły
    wpis. Nowe zobowiązanie zostaje."""
    nowe = czego_nie_obejmuje(klasy, zgodzone)
    return nowe - W_ZESPOLE if nowe & W_ZESPOLE and not _czytaja_obcy(d) else nowe


def klasy_zgody(z: Zgoda) -> frozenset[str]:
    """Klasy z zapisanej zgody. Słowa o zobowiązaniach obejmują też nowe, a przycisk nigdy."""
    if z.zrodlo == "przycisk":
        return z.klasy - {NOWE_ZOBOWIAZANIE}
    return z.klasy | {NOWE_ZOBOWIAZANIE} if ZOBOWIAZANIE in z.klasy else z.klasy


def _lista_klas(k: Collection[str]) -> str:
    """„ofertę lub cenę, dane osobowe: zarobki i premie”."""
    rodzaje = dane_osob.zgodzone([x for x in k if x != dane_osob.KLASA]) - {dane_osob.INNE}
    czesci = [dwa(SLOWA_TRESCI.get(x, x)) for x in sorted(k) if not x.startswith(dane_osob.ZNACZNIK)]
    if rodzaje:
        nazwa = dwa(SLOWA_TRESCI[dane_osob.KLASA])
        czesci = [polacz(x, ": ", dane_osob.nazwy(rodzaje)) if x == nazwa else x for x in czesci]
    return polacz(*czesci, sep=", ")


def powod_zrodel(zrodla: Collection[str]) -> str:
    from openkamil.rutyny.pochodzenie import po_ludzku

    if skad := z_przekladem(po_ludzku(zrodla, False), po_ludzku(zrodla, True)):
        return dwa("część treści pochodzi {}, o czym nie było mowy przy zakładaniu tego zadania", skad)
    return dwa("nie wiem, skąd pochodzi cała treść, a zadanie może zaglądać do prywatnych miejsc")


def tylko_klikniecie(d: Dzialanie) -> bool:
    """Płatność potwierdza przycisk na karcie, na której stoi kwota. Trwałe usunięcie też, chyba że osoba sama nazwała
    usuwaną rzecz. Resztę można potwierdzić też zdaniem. Kanał bez przycisków: nazwij_rzecz.py."""
    if d.skutek is not None:
        trwale = R_USUWANIE in d.skutek.ryzyko and not d.odwracalne and not d.zlecone
        return trwale or R_PLATNOSC in d.skutek.ryzyko
    return d.rodzaj in ZAWSZE_PYTAJ and not d.odwracalne


def _ocen_skutek(d: Dzialanie) -> Decyzja:
    """Domyślnie Kamil robi, co mu zlecono. Karta jest wyjątkiem: płatność, rzecz właściciela zlecona przez kogoś
    innego, krok podsunięty przez cudzą treść i skutek z `RYZYKA`, którego zlecenie dokładnie nie nazwało."""
    k = d.skutek or BEZ_RYZYKA
    if R_PLATNOSC in k.ryzyko:
        return Decyzja(False, ZAWSZE_PYTA, dwa("płatność: pokazuję kwotę i czekam na Twoje „tak”"))
    if k.wybor:
        return Decyzja(False, ZAWSZE_PYTA, dwa(k.wybor))
    if k.czyje == WLASCICIELA and (d.od_innej or not (d.wlasciciela or _jest_wlascicielem(d.kto))):
        return Decyzja(False, ZAWSZE_PYTA, dwa("to komputer albo konto właściciela, więc zgadza się tylko właściciel"))
    if k.podsuniete:
        return Decyzja(
            False, ZAWSZE_PYTA, dwa("ten krok podsunęła treść strony, pliku albo cudzej wiadomości, a nie Ty")
        )
    if not k.ryzyko:
        return Decyzja(True, BEZ_PYTANIA, dwa("to krok tego zadania, bez skutków, o które trzeba pytać"))
    if d.zlecone:
        return Decyzja(True, BEZ_PYTANIA, f"polecenie w wiadomości: „{d.zlecone[:200]}”")
    with sesja() as s:
        zgody_ = _bez_pytan(s, d) if k.czyje != CUDZE else []
    if zgody_:
        return Decyzja(True, BEZ_PYTANIA, dwa("zgoda stała nr {}: {}", zgody_[-1].id, zgody_[-1].opis), zgody_[-1].id)
    from openkamil import decyzje_bramka

    if poza := decyzje_bramka.poza_zgoda(d):
        return Decyzja(False, PYTA, poza)
    powod = polacz(k.co) if k.co else polacz(*(dwa(RYZYKA[r]) for r in sorted(k.ryzyko)), sep="; ")
    return Decyzja(False, PYTA, polacz(powod, dwa(", a w zleceniu nie było o tym mowy wprost")))


def ocen(d: Dzialanie) -> Decyzja:
    """Czy Kamil robi to sam, czy pyta. Działanie z opisanym skutkiem ocenia `_ocen_skutek`. Wysyłka po kolei: zawsze
    pyta → bez skutków na zewnątrz → do siebie → zgoda stała albo „nie pytaj” → reszta pyta. Bez skutków ubocznych; ślad zapisuje dopiero `zapisz_slad` po wykonaniu."""
    from openkamil import decyzje_bramka

    if (postanowione := decyzje_bramka.bez_pracy(d)) is not None:
        return postanowione
    if d.skutek is not None:
        return _ocen_skutek(d)
    if d.rodzaj in ZAWSZE_PYTAJ:
        co = dwa("płatność" if d.rodzaj == PLATNOSC else "usuwanie")
        return Decyzja(False, ZAWSZE_PYTA, dwa("{}: zawsze pytam, także przy zgodzie stałej", co))
    if d.rodzaj in BEZ_PYTANIA_ZAWSZE:
        return Decyzja(True, BEZ_PYTANIA, dwa("nic nie wychodzi poza Kamila (odczyt, notatka, plik zlecenia)"))
    from openkamil import zasada_pytania

    moje = wlasne(d.kto)
    obcy = tuple(o for o in d.odbiorcy if o not in moje)
    if d.odbiorcy and not obcy:
        return Decyzja(True, BEZ_PYTANIA, dwa("wiadomość tylko do osoby, która zleca"))
    wszystkie = klasy_dzialania(d)
    with sesja() as s:
        kandydaci = [_widok(z) for z in _aktywne(s, d.kto, d.rodzaj) if z.rutyna in (None, d.rutyna)]
        if d.kto != SWOBODA_KTO and _jest_wlascicielem(
            d.kto
        ):  # swoboda z aplikacji dotyczy właściciela we wszystkich kanałach
            kandydaci += [_widok(z) for z in _aktywne(s, SWOBODA_KTO, d.rodzaj)]
        kandydaci += _bez_pytan(s, d)
    cale: list[Zgoda] = []
    if d.rutyna is not None:  # „możesz to znowu wrzucać sam”: zgoda na całe zadanie obejmuje też jego wynik
        from openkamil import zakres_wpis

        cale = zakres_wpis.jako_zgody(d)
        kandydaci += cale
    kandydaci, wyjatek = _bez_zastrzezonych(d, obcy, kandydaci, wlasna=bool(cale))
    nowa_tresc: Zgoda | None = None
    obejmuja = [z for z in kandydaci if KAZDY in z.odbiorcy or not set(obcy) - set(z.odbiorcy)]
    if zrodla := d.zrodla - {k.removeprefix(ZRODLO) for z in obejmuja for k in z.klasy}:
        nowe = brakuje(d, wszystkie, [k for z in obejmuja for k in klasy_zgody(z)])
        return Decyzja(False, ZAWSZE_PYTA, powod_zrodel(zrodla), klasy=nowe, zrodla=zrodla)
    for z in kandydaci:
        if KAZDY in z.odbiorcy:
            if not obcy:
                continue  # swoboda dotyczy wysyłania do kogoś; działanie bez odbiorcy nie jest nią objęte
        elif set(obcy) - set(z.odbiorcy):
            continue
        if z.rodzaj != BEZ_PYTAN and not d.widziane and brakuje(d, wszystkie, klasy_zgody(z)):
            nowa_tresc = nowa_tresc or z
            continue
        if zasada_pytania.kazano_pytac(d, z) is not None:
            return Decyzja(False, ZAWSZE_PYTA, dwa(zasada_pytania.POWOD))
        return Decyzja(True, BEZ_PYTANIA, dwa("zgoda stała nr {}: {}", z.id, z.opis), z.id)
    if nowa_tresc is None and (poza := decyzje_bramka.poza_zgoda(d)):
        return Decyzja(False, PYTA, poza, klasy=brakuje(d, wszystkie, ()))
    if nowa_tresc is not None:
        nowe = brakuje(d, wszystkie, klasy_zgody(nowa_tresc))
        powod = dwa("treść zawiera {}, a zapisana zgoda tego nie obejmuje", _lista_klas(nowe))
        return Decyzja(False, ZAWSZE_PYTA, powod, nowa_tresc.id, nowe)
    if wyjatek is not None:
        return Decyzja(False, ZAWSZE_PYTA, powod_wyjatku(wyjatek))
    if kandydaci:
        nowi = sorted({o for o in obcy if not any(o in z.odbiorcy for z in kandydaci)})
        powod = dwa("nowy odbiorca spoza zgody: {}", ", ".join(_krotko(o) for o in nowi[:5]))
        return Decyzja(False, ZAWSZE_PYTA, polacz(powod, _podpowiedz_swobody(d)))
    powody = []
    if not d.odbiorcy:
        powody.append(dwa("na to działanie nie ma zgody stałej"))
    elif len(obcy) > 1:
        powody.append(dwa("wysyłka do {} odbiorców", len(obcy)))
    else:
        kto = _krotko(obcy[0])
        wzor = "zewnętrzny adres {}: brak zgody stałej" if obcy[0].startswith("mail:") else "{}: brak zgody stałej"
        powody.append(dwa(wzor, kto))
    if wszystkie := wszystkie - {INNY_JEZYK}:
        powody.append(dwa("treść zawiera {}", _lista_klas(wszystkie)))
    return Decyzja(False, PYTA, polacz(polacz(*powody, sep="; "), _podpowiedz_swobody(d)))


# --- ślad -------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Wpis:
    id: int
    kto: str
    rodzaj: str
    odbiorcy: tuple[str, ...]
    tytul: str
    powod: str
    zgoda: int | None
    szkic: int | None
    rutyna: str | None
    wynik: str | None
    kiedy: datetime


def zapisz_slad(d: Dzialanie, decyzja: Decyzja, *, wynik: str | None = None, szkic: int | None = None) -> None:
    """Dziennik „co zrobiłem bez pytania”. Działania z kartą mają ślad w szkicach, więc tu tylko te bez karty."""
    if not decyzja.sam or d.rodzaj in (ODCZYT, PAMIEC) or (d.skutek is not None and not d.skutek.ryzyko):
        return
    with sesja() as s:
        s.add(
            DzialanieBezPytania(
                kto=d.kto,
                rodzaj=d.rodzaj,
                odbiorcy=json.dumps(list(d.odbiorcy), ensure_ascii=False),
                tytul=(d.tytul or d.tresc or d.rodzaj).strip().split("\n")[0][:200],
                powod=str(decyzja.powod)[:300],
                zgoda=decyzja.zgoda,
                szkic=szkic,
                narzedzie=d.narzedzie,
                rutyna=d.rutyna,
                wynik=(wynik or None) and wynik[:2000],
                kiedy=_teraz(),
            )
        )


def dziennik(kto: Kto, od: datetime | None = None, ile: int = 200) -> list[Wpis]:
    """Co Kamil zrobił bez pytania, najnowsze pierwsze. `kto=None`: wszystkich (widok właściciela konta)."""
    q = select(DzialanieBezPytania)
    if kto is not None:
        q = q.where(_czyje(DzialanieBezPytania.kto, kto))
    if od is not None:
        q = q.where(DzialanieBezPytania.kiedy >= od)
    with sesja() as s:
        return [
            Wpis(
                w.id,
                w.kto,
                w.rodzaj,
                tuple(json.loads(w.odbiorcy)),
                w.tytul,
                w.powod,
                w.zgoda,
                w.szkic,
                w.rutyna,
                w.wynik,
                _utc(w.kiedy),
            )  # fmt: skip
            for w in s.scalars(q.order_by(DzialanieBezPytania.id.desc()).limit(ile))
        ]


_RZECZ = {MAIL: "mail", **dict.fromkeys(DM, "wiadomość"), **dict.fromkeys(WPISY, "wpis"), PLIK: "plik",
          ZMIANA: "zmiana", USUN: "usunięcie", DOSTAWCA_AI: "druga opinia lub obraz"}  # fmt: skip


def podsumowanie(kto: Kto, dni: int = 7) -> str | None:
    """Krótko: co Kamil zrobił bez pytania w ostatnich dniach. None: nic. `kto=None`: wszystkich (aplikacja
    właściciela). Tę samą treść może raz w tygodniu wysłać rutyna."""
    wpisy = dziennik(kto, _teraz() - timedelta(days=dni), ile=1000)
    if not wpisy:
        return None
    swoje: dict[str, set[str]] = {}
    licz = Counter()
    for w in wpisy:
        moje = swoje.setdefault(w.kto, wlasne(w.kto))
        komu = (
            ("do Ciebie" if kto is not None else "do osoby, która zleciła")
            if w.odbiorcy and all(o in moje for o in w.odbiorcy)
            else ("do " + ", ".join(_krotko(o) for o in w.odbiorcy[:3]) if w.odbiorcy else "")
        )
        licz[(_RZECZ.get(w.rodzaj, w.rodzaj), komu)] += 1
    linie = [f"- {n}× {rzecz} {komu}".rstrip() for (rzecz, komu), n in licz.most_common(10)]
    zgody = sorted({w.zgoda for w in wpisy if w.zgoda})
    stopka = f"Na podstawie zgód nr {', '.join(map(str, zgody))}. " if zgody else ""
    return (
        f"Bez pytania w ostatnich {dni} dniach ({len(wpisy)}):\n"
        + "\n".join(linie)
        + f"\n{stopka}"
        + tu("Cofniesz każdą zgodę w aplikacji („Na co Kamil ma zgodę”) albo słowami „od teraz pytaj mnie”.")
    )
