"""Pamięć i procedury Kamila.

- Fakt: jedno trwałe zdanie o osobie albo zespole („faktury wysyłamy do Oli”, „Janek woli krótkie maile”).
  Rodzaje: fakt, preferencja, ustalenie (kto, co i do kiedy obiecał) i profil (dane firmy).
- Każdy fakt ma źródła (wątek, data, kto powiedział) i historię: poprawka, zastąpienie i „Zapomnij” zostawiają
  poprzedni stan, więc każdą zmianę da się cofnąć. Pamięć nie wygasa sama.
- Sprzeczność: nowy fakt z tym samym `temat` (np. „hurtownia-demo/adres-faktur”) zastępuje stary; stary zostaje
  w historii ze stanem „zastąpiony”. Ten sam fakt innymi słowami nie tworzy duplikatu, tylko dopisuje źródło.
- Encje (moduł `pamiec_encje`): klient, projekt, osoba, dokument. Fakt łączy się z encjami, które w nim padają.
- Procedura: jak zespół robi powtarzalną rzecz. Każda zmiana zostawia poprzednią wersję; automatyczny przegląd po
  zleceniu nie może naraz usunąć więcej niż ćwierć treści (poprawka zamiast przepisania od zera). Tak samo przegląd
  nie zastąpi ani nie zapomni naraz więcej niż ćwierć faktów (`LimitPrzegladu`).

Kto co widzi opisuje `Gdzie`: osoba widzi swoje fakty, fakty swojego zespołu, fakty wspólne instalacji ("*") i fakty
„ograniczone”, do których ma dostęp. W aplikacji na komputer (bez zespołu) widać fakty wszystkich zespołów tej
instalacji: to jeden Kamil jednej osoby. Z rozmowy prywatnej fakt trafia tylko do pamięci tej osoby, chyba że ona sama
napisała, że to dla zespołu (`zakres_zapisu`); tego pilnuje kod, nie model.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import delete, false, func, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import object_session

from openkamil import dla_zespolu, pamiec_o_pytaniu, pamiec_tekst, pamiec_wlasne, przypiete, zastrzezenie, znaczniki
from openkamil.db import sesja
from openkamil.db.modele import (
    DostepFaktu,
    Encja,
    Fakt,
    FaktEncja,
    PlikProcedury,
    Procedura,
    WersjaFaktu,
    WersjaProcedury,
    ZrodloFaktu,
)
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.czego_brakuje import Brak

log = logging.getLogger(__name__)

WSPOLNE = "*"
WLASCICIEL = "wlasciciel"
MAX_FAKT = 500
MAX_FAKTOW = 300  # aktualnych na jeden zakres; więcej to sygnał, że trzeba łączyć i porządkować
MAX_PROCEDURA = 20000  # tyle mieści typowy SKILL.md z cudzej paczki
MAX_PROCEDUR = 100
LIMIT_USUNIECIA = 0.25
ZAKRESY = ("osoba", "zespol", "ograniczony")
RODZAJE = ("fakt", "preferencja", "ustalenie", "profil", "lekcja")
AKTUALNY, ZASTAPIONY, ZAPOMNIANY = "aktualny", "zastąpiony", "zapomniany"
MAX_NAZWA = 80
_CUDZYSLOW = re.compile(r"[\"„”“‟«»]")
# Sekrety nie trafiają do pamięci (hasło, kod, numer karty, klucz API).
SEKRET = re.compile(
    r"(has[łl]o|password|token|api[ _-]?key|klucz api|pin)\s*[:=]\s*\S+|\bsk-[A-Za-z0-9_-]{16,}",
    re.I,
)
_CIAG_CYFR = re.compile(r"\d+(?:[ -]\d+)*")
# Numer konta firmy (IBAN albo polski 26-cyfrowy) to nie sekret: jest na każdej fakturze.
_NUMER_KONTA = re.compile(r"\b(?:[A-Z]{2})?\d{2}(?: ?\d{4}){6}\b")
# Własne słowa osoby w rozmowie prywatnej, które pozwalają zapisać fakt dla całego zespołu.
# Tylko do rozpoznania, że osoba mówi od siebie. O tym, czy zespół ma to widzieć, decyduje dla_zespolu.wprost.
_DLA_ZESPOLU = re.compile(
    r"dla (?:ca[lł]ego )?zespo[lł]u|dla wszystkich|ca[lł]a firma|ca[lł]ej firm|ca[lł]y zesp[oó][lł]"
    r"|ka[zż]dy w firmie|niech (?:wszyscy|zesp[oó][lł]) wie|wiedza (?:zespo[lł]u|firmy)|for the (?:whole )?team",
    re.I,
)
# Osoba prosi, żeby coś zostało w pamięci. Bez tego fakt z jej rozmowy prywatnej (np. z wklejonych notatek) zostaje u niej.
_ZAPAMIETAJ = re.compile(
    r"zapami[eę]ta(?:j|[cć]\b)|\bpami[eę]taj|(?:do|w) pami[eę]ci|\bzanotuj|\bremember\b"
    # Te słowa stoją też w zwykłych notatkach, więc liczą się tylko na początku krótkiej, własnej wiadomości.
    r"|\A(?:zawsze|od (?:teraz|dzi[sś])|na (?:przysz[lł]o[sś][cć]|sta[lł]e))\b",
    re.I,
)
# Prośba dopisana pod materiałem. „Pamiętaj o…” w ostatniej linii notatek to dalej notatki.
_PROSBA_POD_SPODEM = re.compile(
    r"(?:prosz[eę],? |i )?(?:zapami[eę]taj|zapisz|dopisz|dodaj|niech (?:wszyscy|zesp)|to (?:jest )?(?:dla|wiedza) )",
    re.I,
)
_POWITANIE = re.compile(r"(?:cze[sś][cć]|hej|dzie[nń] dobry|witaj|hello|hi)\b[^\n:]{0,20}\n+", re.I)
_CYTAT = re.compile(r"„[^”]*”|\"[^\"]*\"|^[ \t]*>.*$|```.*?(?:```|\Z)", re.M | re.S)
MAX_WLASNYCH = 300  # znaków; dłuższa wiadomość w jednej linii to zwykle wklejony tekst
MAX_ODPOWIEDZI = 160  # znaków; krótka odpowiedź osoby, np. „180 zł” po pytaniu Kamila
ZASTRZEZONE = (
    "zapisane tylko dla tej osoby, bo zastrzegła, że inni mają tego nie widzieć. Powiedz jednym zdaniem, że widzi to "
    "tylko ona, i nie proponuj udostępnienia"
)
SPRZECZNE = (
    "zapisane na razie tylko dla tej osoby: w jej słowach jest i to, że to dla zespołu, i to, że ktoś ma czegoś nie "
    "widzieć. Powiedz jednym zdaniem, że widzi to tylko ona, i zaproponuj udostępnienie: wystarczy odpowiedź „tak, dla "
    "zespołu”"
)
# Fakt o kimś z tych rodzajów z rozmowy prywatnej może trafić do zespołu (np. jak płaci klient). Uwagi o stylu,
# preferencje i lekcje z rozmowy prywatnej zostają osobiste, chyba że osoba sama powie, że to dla zespołu.
ENCJE_FIRMY = ("klient", "kontrahent", "firma", "projekt")
ZESPOL_JAWNIE = (
    "zapisane dla całego zespołu, bo dotyczy klienta albo firmy. Powiedz to osobie wprost, np. „Zapamiętałem dla "
    "całego zespołu: …”, i dodaj, że jeśli to ma zostać tylko u niej, wystarczy napisać „tylko dla mnie” albo "
    "„cofnij”"
)
TYLKO_OSOBA = (
    "zapisane tylko dla tej osoby, bo to rozmowa prywatna. Powiedz wprost „Zapamiętałem tylko dla Ciebie”. Do wiedzy "
    "zespołu trafi, gdy osoba napisze, że to dla zespołu, albo przeniesie to w aplikacji"
)


class BladPamieci(ValueError):
    """Błąd do pokazania Kamilowi wprost (zła nazwa, za długo, za duża zmiana, brak dostępu).

    Gdy ten sam błąd czyta też człowiek na karcie: `tekst` dla człowieka, `dla_modelu` pełny, ze wskazówkami.

    `nie_ruszylo`: działanie na pewno się nie zaczęło, bo coś nie jest podłączone (skrzynka, baza, konto). Karta zgody
    wraca wtedy do czekających (czego_brakuje.py). Wolno to ustawić tylko tam, gdzie nic nie mogło jeszcze wyjść.
    `brak`: to samo, a do tego wiadomo, czego brakuje i co człowiek ma kliknąć."""

    def __init__(
        self, *tekst: object, dla_modelu: str = "", nie_ruszylo: bool = False, brak: Brak | None = None
    ) -> None:
        super().__init__(*(tu(t) for t in tekst))
        self.dla_modelu = tu(dla_modelu)
        self.nie_ruszylo, self.brak = nie_ruszylo or brak is not None, brak


class BladDoPoprawki(BladPamieci):
    """Złe wywołanie, które model poprawia sam: człowiek nie ma po co słyszeć o tej próbie."""


class NieWiadomo(BladPamieci):
    """Działanie się zaczęło i nie wiadomo, czy doszło do skutku (np. serwer rozłączył się w trakcie wysyłania). Nikt nie
    powtarza go w ciemno: najpierw sprawdzenie, potem ewentualnie drugi raz."""


@dataclass(frozen=True)
class Gdzie:
    """Czyja to praca: osoba ("wlasciciel" albo "slack:T1:U1") i zespół ("slack:T1"; None w aplikacji).

    `prywatna`: zlecenie z rozmowy prywatnej (jeden na jeden z Kamilem); wtedy zapis idzie do pamięci osoby.
    `widzowie`: zamknięta rozmowa (kanał prywatny, rozmowa kilku osób): kto ją widzi. Wiedza „dla zespołu” z takiej
    rozmowy trafia tylko do tych osób (zakres „ograniczony”). None: kanał otwarty dla zespołu albo aplikacja.
    `zewnetrzna`: rozmowę czytają osoby spoza zespołu; wiedzy zespołu tu nie widać (kanaly/zewnetrzne.py).
    `nieznane`: karta sprzed zapisywania tych pól, więc nie wiadomo, czy rozmowa była prywatna.
    """

    osoba: str = WLASCICIEL
    zespol: str | None = None
    autor: str | None = None  # jak podpisać zmianę (np. nazwa albo identyfikator osoby ze zlecenia)
    prywatna: bool = False
    widzowie: tuple[str, ...] | None = None
    zewnetrzna: bool = False
    nieznane: bool = False

    def odbiorcy(self) -> frozenset[str] | None:
        """Kto przeczyta odpowiedź Kamila. None: cały kanał zespołu (nieznany krąg osób)."""
        if self.prywatna or self.zespol is None:
            return frozenset({self.osoba})
        if self.widzowie is not None:
            return frozenset({self.osoba, *self.widzowie})
        return None

    def tylko_osoba(self) -> bool:
        """Odpowiedź czyta tylko zlecający. W zamkniętym kanale nigdy: są tam też osoby, które nic nie napisały."""
        return self.prywatna or self.zespol is None

    def klucz(self, zakres: str) -> str:
        if zakres == "osoba":
            return self.osoba
        if zakres in ("zespol", "ograniczony"):
            return self.zespol or WSPOLNE
        raise BladPamieci('zakres to "osoba", "zespol" albo "ograniczony"')


@dataclass(frozen=True)
class Zrodlo:
    """Skąd fakt: kanał (slack, teams, aplikacja, import), rozmowa/wątek, kto powiedział i krótki opis."""

    kanal: str | None = None
    miejsce: str | None = None
    autor: str | None = None
    opis: str | None = None
    kiedy: datetime | None = None  # kiedy padły te słowa; None: teraz
    wlasne: bool = False  # na pewno ze słów tej osoby, a nie z cudzej treści (pamiec_wlasne.py)


@dataclass
class LimitPrzegladu:
    """Ile faktów jeden automatyczny przegląd może zastąpić albo zapomnieć: ćwierć widocznych, najmniej 3."""

    dozwolone: int
    uzyte: int = 0

    @classmethod
    def dla(cls, g: Gdzie) -> LimitPrzegladu:
        return cls(max(3, int(len(fakty(g)) * LIMIT_USUNIECIA)))

    def zuzyj(self, ile: int = 1) -> None:
        if self.uzyte + ile > self.dozwolone:
            raise BladPamieci(
                f"przegląd może zmienić najwyżej {self.dozwolone} istniejących faktów naraz (limit 25%); "
                "zostaw resztę bez zmian"
            )
        self.uzyte += ile


def dotyczy_firmy(rodzaj: str, encje: Iterable[str]) -> bool:
    """Fakt albo ustalenie o kliencie, kontrahencie, firmie lub projekcie (encje jak „klient: Hurtownia Demo”)."""
    if rodzaj not in ("fakt", "ustalenie"):
        return False
    return any(
        pamiec_tekst.bez_ogonkow(str(e).partition(":")[0].strip()) in ENCJE_FIRMY for e in encje if ":" in str(e)
    )


def _prosby(tekst: str | None) -> tuple[str, ...]:
    """Miejsca wiadomości, w których osoba mówi do Kamila, a nie pokazuje mu materiał (wklejone notatki, mail, cytat):
    krótka wiadomość w jednej linii, a przy dłuższej jej początek do dwukropka i prośba dopisana pod materiałem.
    W razie wątpliwości słowa liczą się jako materiał: fakt zostaje wtedy u osoby, a ona może go udostępnić."""
    t = _POWITANIE.sub("", _CYTAT.sub(" ", tekst or "").strip(), count=1).strip()
    if not t:
        return ()
    if "\n" not in t:
        glowa = t.partition(":")[0]
        if len(t) <= MAX_WLASNYCH:
            return (t,) if _ZAPAMIETAJ.search(glowa) or _DLA_ZESPOLU.search(glowa) else (glowa,)
        return (re.split(r"[.!?:]\s", t, maxsplit=1)[0],)
    # Początek zdania o stałej zasadzie nad listą to zwykle już notatki, więc liczy się tylko prośba wprost.
    prosby = [" " + t.partition("\n")[0].partition(":")[0]]
    koniec = t.rpartition("\n\n")[2].strip()
    if "\n" not in koniec and len(koniec) <= MAX_WLASNYCH and _PROSBA_POD_SPODEM.match(koniec):
        prosby.append(koniec)
    return tuple(prosby)


def _sama_odpowiedz(tekst: str | None) -> bool:
    """Krótka własna wiadomość bez materiału („180 zł”): prośba sprzed niej dalej obowiązuje."""
    t = (tekst or "").strip()
    return bool(t) and len(t) <= MAX_ODPOWIEDZI and not re.search(r"\n|:\s", t) and not _CYTAT.search(t)


def _obowiazujace(slowa: Iterable[str]) -> list[str]:
    """Prośby od najnowszej wiadomości wstecz, do pierwszej z materiałem: „zapamiętaj” sprzed wklejonych notatek ich
    nie dotyczy, ale odpowiedź na dopytanie Kamila należy do prośby, od której się zaczęło."""
    prosby: list[str] = []
    for t in slowa:
        prosby += _prosby(t)
        if not _sama_odpowiedz(t):
            break
    return prosby


def _zastrzezona(slowa: Iterable[str], zgoda: Callable[[str], bool]) -> str | None:
    """Wiadomość, w której osoba zastrzegła, że inni mają tego nie widzieć, o ile nie zniosła tego nowsza zgoda."""
    for t in slowa:
        if zastrzezenie.jest(t):
            return t
        if not _sama_odpowiedz(t) or any(map(zgoda, _prosby(t))):
            return None
    return None


def zastrzega(slowa: Iterable[str], zgoda: Callable[[str], bool] = lambda _: False) -> bool:
    """Osoba zastrzegła w tej prośbie, że inni mają tego nie widzieć. W jednej wiadomości zastrzeżenie wygrywa ze
    zgodą, ale nowsza zgoda („tak, dla zespołu”) znosi wcześniejsze zastrzeżenie. `slowa`: od najnowszej wiadomości."""
    return _zastrzezona(slowa, zgoda) is not None


def sprzeczne(slowa: Iterable[str], zgoda: Callable[[str], bool]) -> bool:
    """W jednej wiadomości stoją zastrzeżenie i wyraźna prośba o zespół: „zapamiętaj dla zespołu, że tylko kierownicy
    widzą faktury”. Może to treść, a nie zastrzeżenie, więc rzecz zostaje prywatna, ale trzeba o to zapytać osobę."""
    t = _zastrzezona(slowa, zgoda)
    return t is not None and any(map(zgoda, _prosby(t)))


def zakres_zapisu(
    g: Gdzie, chciany: str, slowa: Iterable[str] = (), *, o_firmie: bool = False, rzecz: str = ""
) -> tuple[str, str | None]:
    """Zakres, w którym naprawdę zapisać: w rozmowie prywatnej tylko pamięć osoby, chyba że jej własne słowa mówią,
    że to dla zespołu. Wyjątek: `o_firmie` (fakt o kliencie), gdy osoba prosi, żeby coś zapamiętać: może iść do
    zespołu, ale uwaga każe Kamilowi powiedzieć to wprost. `slowa`: od najnowszej wiadomości. `rzecz`: co powstaje
    (dla_zespolu.NOWA, PROCEDURA, SPECJALISTA). Zastrzeżenie osoby („nikomu nie pokazuj”) wygrywa ze wszystkim, także na kanale.
    Zwraca (zakres, uwaga dla Kamila albo None)."""
    if chciany not in ZAKRESY:
        raise BladPamieci('zakres to "osoba", "zespol" albo "ograniczony"')
    slowa = tuple(slowa)

    def zgoda(t: str) -> bool:
        return dla_zespolu.wprost(t, rzecz)

    # W zamkniętej rozmowie „nie mów nikomu” zostawia to osobom, które ją czytają: reszta zespołu i tak tego nie widzi.
    if chciany != "osoba" and (g.prywatna or g.widzowie is None) and zastrzega(slowa, zgoda):
        return "osoba", SPRZECZNE if sprzeczne(slowa, zgoda) else ZASTRZEZONE
    prosby = _obowiazujace(slowa) if g.prywatna and chciany != "osoba" else []
    if g.prywatna and chciany != "osoba" and not any(map(zgoda, prosby)):
        if o_firmie and chciany == "zespol" and any(_ZAPAMIETAJ.search(t) for t in prosby):
            return "zespol", ZESPOL_JAWNIE
        return "osoba", TYLKO_OSOBA
    if not g.prywatna and g.widzowie is not None and chciany == "zespol":
        return "ograniczony", (
            "zapisane tylko dla osób z tej zamkniętej rozmowy. Całemu zespołowi udostępni to człowiek w aplikacji"
        )
    return chciany, None


def _widoczne(model, g: Gdzie):  # noqa: ANN001, ANN202
    if g.zewnetrzna:
        return false()
    zespol = model.zakres == "zespol"
    if g.zespol is not None:
        zespol = zespol & model.klucz.in_([g.zespol, WSPOLNE])
    return or_((model.zakres == "osoba") & (model.klucz == g.osoba), zespol)


def _widoczne_fakty(g: Gdzie):  # noqa: ANN202
    """Wiedza ograniczona tylko tam, gdzie każdy czytający ma do niej dostęp: na otwartym kanale nigdy."""
    if g.zewnetrzna:
        return false()
    odbiorcy = g.odbiorcy()
    if odbiorcy is None:
        ograniczony = false()
    else:
        ograniczony = Fakt.zakres == "ograniczony"
        for osoba in sorted(odbiorcy):
            ograniczony = ograniczony & Fakt.id.in_(select(DostepFaktu.fakt).where(DostepFaktu.osoba == osoba))
    if g.zespol is not None:
        ograniczony = ograniczony & Fakt.klucz.in_([g.zespol, WSPOLNE])
    return or_(_widoczne(Fakt, g), ograniczony)


def _teraz() -> datetime:
    return datetime.now(UTC)


def _numer_karty(t: str) -> bool:
    """Numer karty płatniczej: grupy cyfr, które razem mają jej długość, początek i cyfrę kontrolną (Luhn). Kod
    kreskowy, numer przesyłki i zamówienia też są długie, a firma ma prawo je zapamiętać."""
    for ciag in _CIAG_CYFR.findall(t):
        grupy = re.split(r"[ -]", ciag)
        for i in range(len(grupy)):
            numer = ""
            for grupa in grupy[i:]:
                numer += grupa
                if len(numer) > 19:
                    break
                if re.fullmatch(r"4\d{12}|[2-6]\d{13,18}", numer):
                    cyfry = [int(c) for c in reversed(numer)]
                    if (sum(cyfry[::2]) + sum(sum(divmod(2 * c, 10)) for c in cyfry[1::2])) % 10 == 0:
                        return True
    return False


def _sprawdz_tekst(tekst: str, limit: int, co: str) -> str:
    t = (tekst or "").strip()
    if not t:
        raise BladPamieci(f"{co} jest pusty")
    if len(t) > limit:
        raise BladPamieci(f"{co} ma {len(t)} znaków; limit to {limit}. Skróć go albo podziel.")
    if SEKRET.search(t) or _numer_karty(_NUMER_KONTA.sub("", t)):
        raise BladPamieci("to wygląda na hasło, kod albo numer karty; takich rzeczy nie zapisuję w pamięci")
    return t


def temat_klucz(temat: str | None) -> str | None:
    """„Hurtownia Demo / adres faktur” → „hurtownia-demo/adres-faktur” (bez ogonków, małe litery)."""
    if not temat or not temat.strip():
        return None
    czesci = [re.sub(r"[^\w]+", "-", pamiec_tekst.bez_ogonkow(c)).strip("-_") for c in temat.split("/")]
    t = "/".join(c for c in czesci if c)
    return t[:160] or None


# --- fakty ------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class WidokFaktu:
    id: int
    zakres: str
    tekst: str
    zmieniono: datetime
    rodzaj: str = "fakt"
    temat: str | None = None
    kto_obiecal: str | None = None
    termin: datetime | None = None
    zrobione: bool = False
    stan: str = AKTUALNY
    zastapil: tuple[int, ...] = ()  # numery faktów, które ten fakt właśnie zastąpił
    duplikat: bool = False  # zapis trafił na ten sam fakt: dopisano tylko źródło
    uwaga: str | None = None
    przypiety: bool = False  # idzie do każdego zlecenia (przypiete.py)
    encje: tuple[str, ...] = field(default=())
    czyj: str | None = None  # czyja to prośba, gdy ta praca jest dla tej samej osoby; inaczej None
    powiedziano: datetime | None = None  # kiedy osoba ostatnio to powiedziała (ponowna prośba dopisuje źródło)

    def linia(self) -> str:
        """Wpis dla modelu: numer, czyj jest i treść."""
        zakres = {"osoba": "osoba", "zespol": "zespół", "ograniczony": "zespół, ograniczony"}.get(self.zakres, "")
        rodzaj = ("" if self.rodzaj == "fakt" else f", {self.rodzaj}") + (", przypięty" if self.przypiety else "")
        return f"[{self.id}] ({zakres}{rodzaj}) {self.tresc()}{self.dopisek()}"

    def pozniejsze_zgody(self) -> list:
        return pamiec_o_pytaniu.pozniejsze_zgody(self.tekst, self.czyj, self.powiedziano)

    def dopisek(self) -> str:
        """Co o tym wpisie wiadomo teraz ze zgód osoby (pamiec_o_pytaniu.py)."""
        return pamiec_o_pytaniu.dopisek(self.tekst, self.pozniejsze_zgody())

    def tresc(self) -> str:
        if self.rodzaj != "ustalenie":
            return self.tekst
        czesci = [f"kto: {self.kto_obiecal}" if self.kto_obiecal else "", self._termin()]
        czesci.append("zrobione" if self.zrobione else "otwarte")
        return f"{self.tekst} ({'; '.join(c for c in czesci if c)})"

    def _termin(self) -> str:
        return f"do {self.termin:%d.%m.%Y}" if self.termin else ""


POPRAWKA = "poprawka"  # początek opisu źródła, które zostawia zmiana treści wpisu o pytaniu


def _powiedziano(f: Fakt) -> datetime:
    """Kiedy ostatnio padło to, co mówi wpis. Osobne zapytanie tylko dla wpisów o pytaniu przed działaniem."""
    od, s = _utc(f.zmieniono), object_session(f)
    if s is None or not pamiec_o_pytaniu.o_pytaniu(f.tekst):
        return od
    zrodla = s.execute(select(ZrodloFaktu.zapisano, ZrodloFaktu.opis).where(ZrodloFaktu.fakt == f.id)).all()
    slowa = max((_utc(k) for k, _ in zrodla), default=None)
    znana = any((opis or "").startswith(POPRAWKA) for _, opis in zrodla)  # poprawka sama mówi, kiedy padły jej słowa
    if slowa is None or (not znana and od - _utc(f.utworzono) > timedelta(seconds=1)):  # wpis poprawiono później
        return max(od, slowa or od)
    return slowa  # przegląd po rozmowie zapisuje wpis później, niż padły słowa


def _widok(f: Fakt, g: Gdzie | None = None, **dodatki) -> WidokFaktu:  # noqa: ANN003
    """`g`: dla kogo jest ta praca. Prośba z wiedzy zespołu ustępuje tylko zgodzie tego, kto sam ją wypowiedział."""
    czyj = f.klucz if f.zakres == "osoba" else g.osoba if g is not None and f.autor and f.autor == g.autor else None
    return WidokFaktu(
        f.id,
        f.zakres,
        f.tekst,
        f.zmieniono,
        f.rodzaj or "fakt",
        f.temat,
        f.kto_obiecal,
        f.termin,
        bool(f.zrobione),
        f.stan or AKTUALNY,
        czyj=czyj,
        powiedziano=_powiedziano(f),
        **dodatki,
    )


def _wersja(s, f: Fakt, powod: str, autor: str | None) -> None:  # noqa: ANN001
    s.add(
        WersjaFaktu(
            fakt=f.id,
            tekst=f.tekst,
            stan=f.stan or AKTUALNY,
            zakres=f.zakres,
            klucz=f.klucz,
            temat=f.temat,
            powod=(powod or "")[:300] or None,
            autor=autor,
            zapisano=_teraz(),
        )
    )


def _dodaj_zrodlo(s, fakt: int, z: Zrodlo | None, g: Gdzie, kiedy: datetime | None = None) -> None:  # noqa: ANN001
    """`kiedy`: kiedy padły te słowa, gdy zapis powstaje później."""
    z = z or Zrodlo()
    s.add(
        ZrodloFaktu(
            fakt=fakt,
            kanal=(z.kanal or None) and z.kanal[:16],
            miejsce=(z.miejsce or None) and z.miejsce[:200],
            autor=(z.autor or g.autor or None) and (z.autor or g.autor)[:160],
            opis=(z.opis or None) and z.opis[:300],
            zapisano=kiedy or z.kiedy or _teraz(),
        )
    )


def zapisz_fakt(
    g: Gdzie,
    tekst: str,
    zakres: str = "zespol",
    *,
    rodzaj: str = "fakt",
    temat: str | None = None,
    encje: Iterable[str] = (),
    zrodlo: Zrodlo | None = None,
    kto_obiecal: str | None = None,
    termin: datetime | None = None,
    dostep: Iterable[str] = (),
    limit: LimitPrzegladu | None = None,
    stan_na: datetime | None = None,
) -> WidokFaktu:
    """Nowy fakt. Ten sam fakt drugi raz: bez duplikatu (dopisuje źródło). Ten sam `temat`: zastępuje stary fakt.

    `encje`: nazwy klientów, projektów, osób, których fakt dotyczy („klient: Hurtownia Demo” albo samo „Hurtownia
    Demo”); dodatkowo fakt łączy się ze znanymi encjami, które w nim padają. `limit`: automatyczny przegląd.
    `stan_na`: z kiedy jest ta wiedza, gdy zapis powstaje później niż słowa, z których pochodzi. Nie zastąpi wpisu
    zapisanego albo zmienionego po tej chwili, bo tamten wie więcej (np. że praca jest już zrobiona).
    """
    from openkamil import pamiec_encje

    t = _sprawdz_tekst(tekst, MAX_FAKT, "fakt")
    if rodzaj not in RODZAJE:
        raise BladPamieci(f"rodzaj faktu to jeden z: {', '.join(RODZAJE)}")
    if zakres not in ZAKRESY:
        raise BladPamieci('zakres to "osoba", "zespol" albo "ograniczony"')
    if kto_obiecal:
        kto_obiecal = _sprawdz_tekst(kto_obiecal, 160, "kto obiecał")
    temat = temat_klucz(temat)
    klucz = g.klucz(zakres)
    with sesja() as s:
        jest = s.scalars(select(Fakt).where(Fakt.zakres == zakres, Fakt.klucz == klucz, Fakt.stan == AKTUALNY)).all()
        for f in jest:
            if pamiec_tekst.duplikat(f.tekst, t) and (not temat or f.temat in (None, temat)):
                _dodaj_zrodlo(s, f.id, zrodlo, g, stan_na)
                if temat and not f.temat:
                    f.temat = temat
                nazwy = pamiec_encje.polacz_fakt(s, g, f, encje)
                return _widok(f, g, duplikat=True, encje=nazwy)  # ten sam fakt drugi raz: bez duplikatu
        if zakres == "osoba" and rodzaj in ("fakt", "ustalenie") and (f := _wie_zespol(s, g, t, temat)) is not None:
            return _widok(f, duplikat=True)  # bez dopisania źródła: cytat z rozmowy prywatnej zostaje u osoby
        stare = [f for f in jest if temat and f.temat == temat]
        if stan_na is not None and (nowsze := [f.id for f in stare if _utc(f.zmieniono) > _utc(stan_na)]):
            raise BladPamieci(f"pamięć ma już nowszy wpis na ten temat: [{nowsze[0]}]")
        if limit is not None and stare:
            limit.zuzyj(len(stare))
        if len(jest) - len(stare) >= MAX_FAKTOW:
            raise BladPamieci(
                f"pamięć tego zakresu ma już {MAX_FAKTOW} faktów; połącz podobne albo usuń nieaktualne (pamiec_zmien)"
            )
        f = Fakt(
            zakres=zakres,
            klucz=klucz,
            tekst=t,
            autor=g.autor,
            utworzono=_teraz(),
            zmieniono=_teraz(),
            rodzaj=rodzaj,
            stan=AKTUALNY,
            temat=temat,
            kto_obiecal=kto_obiecal or None,
            termin=termin,
            zrobione=False,
        )
        s.add(f)
        s.flush()
        for st in stare:
            _wersja(s, st, f"zastąpiony nowszym faktem [{f.id}]", g.autor)
            st.stan, st.zastapiony_przez, st.zmieniono = ZASTAPIONY, f.id, _teraz()
        if zakres == "ograniczony":
            for osoba in {g.osoba, *(g.widzowie or ()), *(d.strip() for d in dostep if d and d.strip())}:
                s.add(DostepFaktu(fakt=f.id, osoba=osoba[:160]))
        _dodaj_zrodlo(s, f.id, zrodlo, g, stan_na)
        if zrodlo is not None and zrodlo.wlasne:
            pamiec_wlasne.zapisz(s, pamiec_wlasne.FAKT, f.id, g, t)
        nazwy = pamiec_encje.polacz_fakt(s, g, f, encje)
        return _widok(f, g, zastapil=tuple(st.id for st in stare), encje=nazwy)


def _wie_zespol(s, g: Gdzie, tekst: str, temat: str | None) -> Fakt | None:  # noqa: ANN001
    """Ten sam fakt we wspólnej wiedzy, którą ta osoba widzi: druga, osobista kopia zostałaby po poprawce albo
    zapomnieniu tamtego. Inna liczba albo data to już inny fakt."""
    q = select(Fakt).where(Fakt.zakres != "osoba", Fakt.stan == AKTUALNY, _widoczne_fakty(g)).order_by(Fakt.id)
    return next(
        (f for f in s.scalars(q) if pamiec_tekst.ten_sam(f.tekst, tekst, bool(temat) and f.temat == temat)), None
    )


def _moj_fakt(s, g: Gdzie, id_: int, *, stany: tuple[str, ...] | None = (AKTUALNY,)) -> Fakt:  # noqa: ANN001
    q = select(Fakt).where(Fakt.id == id_, _widoczne_fakty(g))
    if stany is not None:
        q = q.where(Fakt.stan.in_(stany))
    f = s.scalars(q).first()
    if f is None:
        raise BladPamieci(f"nie ma faktu [{id_}] w pamięci tej osoby ani zespołu")
    return f


_KTO_WIDZIAL = {
    "osoba": "widziała go tylko ta osoba",
    "zespol": "widział go cały zespół i znika dla wszystkich",
    "ograniczony": "widziały go tylko wybrane osoby, nie cały zespół",
}


def _zrodlo_poprawki(s, f: Fakt, g: Gdzie, z: Zrodlo | None = None) -> None:  # noqa: ANN001
    """Prośba „pytaj przed…” po zmianie treści liczy się od słów, z których jest zmiana (`Zrodlo.kiedy`), a nie od jej
    zapisu: Kamil dopisuje wyjątek chwilę po zgodzie, o której ta sama wiadomość mówiła."""
    if pamiec_o_pytaniu.o_pytaniu(f.tekst):
        z = z or Zrodlo()
        _dodaj_zrodlo(s, f.id, replace(z, opis=f"{POPRAWKA}: {z.opis}" if z.opis else POPRAWKA), g)


def zmien_fakt(
    g: Gdzie,
    id_: int,
    tekst: str,
    *,
    powod: str = "",
    limit: LimitPrzegladu | None = None,
    zrodlo: Zrodlo | None = None,
) -> str:
    """Nowa treść faktu; pusta treść zapomina fakt (do cofnięcia przez `cofnij_fakt`). Tylko fakt widoczny w tej pracy.
    `zrodlo`: zlecenie, z którego jest poprawka; bez niego to zmiana ręczna, z tej chwili."""
    from openkamil import pamiec_encje

    with sesja() as s:
        f = _moj_fakt(s, g, id_)
        if not (tekst or "").strip():
            if limit is not None:
                limit.zuzyj()
            _wersja(s, f, powod or "zapomniany", g.autor)
            f.stan, f.zmieniono = ZAPOMNIANY, _teraz()
            return (
                f"usunięto fakt [{id_}] z pamięci ({_KTO_WIDZIAL[f.zakres]}): nie użyjesz go już w żadnym zleceniu, "
                "więc prośba, żeby tego nie pamiętać, jest spełniona (gdy to pomyłka, da się cofnąć)"
            )
        nowy = _sprawdz_tekst(tekst, MAX_FAKT, "fakt")
        if nowy == f.tekst:
            return f"fakt [{id_}] bez zmian"
        if limit is not None and not pamiec_tekst.duplikat(f.tekst, nowy):
            limit.zuzyj()
        _wersja(s, f, powod or "poprawka", g.autor)
        if zrodlo is not None and zrodlo.wlasne and pamiec_wlasne.jest(s, pamiec_wlasne.FAKT, f.id, g, f.tekst):
            pamiec_wlasne.zapisz(s, pamiec_wlasne.FAKT, f.id, g, nowy)
        f.tekst = nowy
        f.zmieniono = _teraz()
        f.autor = g.autor or f.autor
        _zrodlo_poprawki(s, f, g, zrodlo)
        pamiec_encje.polacz_fakt(s, g, f, ())
        return f"poprawiono fakt [{id_}]"


def popraw_fakt(
    g: Gdzie,
    id_: int,
    tekst: str,
    *,
    slowa: Iterable[str] = (),
    powod: str = "",
    zrodlo: Zrodlo | None = None,
    limit: LimitPrzegladu | None = None,
) -> tuple[str, int | None]:
    """Poprawka w zleceniu: ten sam warunek co przy nowym fakcie (`zakres_zapisu`), bo nową treść też przeczytają inni.
    Gdy nie wolno jej pokazać wszystkim, którzy widzą stary fakt, tamten zostaje bez zmian, a nowa treść trafia do
    węższego zakresu. `slowa`: od najnowszej wiadomości. Zwraca (opis dla Kamila, numer nowego faktu albo None)."""
    with sesja() as s:
        f = _moj_fakt(s, g, id_)
        stary = _widok(f)
        q = select(Encja).join(FaktEncja, FaktEncja.encja == Encja.id).where(FaktEncja.fakt == id_)
        encje = [f"{e.rodzaj}: {e.nazwa}" for e in s.scalars(q)]
        widza = set(s.scalars(select(DostepFaktu.osoba).where(DostepFaktu.fakt == id_)))
    if stary.zakres == "osoba":
        return zmien_fakt(g, id_, tekst, powod=powod, limit=limit, zrodlo=zrodlo), None
    zakres, uwaga = zakres_zapisu(g, stary.zakres, slowa, o_firmie=dotyczy_firmy(stary.rodzaj, encje))
    wolno = zakres == stary.zakres
    if zakres == "ograniczony" and not g.prywatna:  # fakt widzą też osoby spoza tej zamkniętej rozmowy
        wolno = wolno and widza <= (g.odbiorcy() or widza)
    if not (tekst or "").strip():
        # Zapomnienie niczego nie zdradza i da się cofnąć, ale powód to zwykle cytat z rozmowy.
        return zmien_fakt(g, id_, "", powod=powod if wolno else "", limit=limit), None
    if wolno:
        wynik = zmien_fakt(g, id_, tekst, powod=powod, limit=limit, zrodlo=zrodlo)
        if g.prywatna:
            _bez_osobistej_kopii(g, tekst)
            wynik += "; zmiana dotyczy wszystkich, którzy widzą ten fakt. Powiedz to osobie wprost"
        return wynik, None
    nowy = zapisz_fakt(
        g,
        tekst,
        zakres,
        rodzaj=stary.rodzaj,
        encje=encje,
        zrodlo=zrodlo,
        kto_obiecal=stary.kto_obiecal,
        termin=stary.termin,
        temat=stary.temat,
        limit=limit,
    )
    if nowy.zakres != zakres:
        return f"to już jest we wspólnej wiedzy: {nowy.linia()}", None
    dla_kogo, dalej = (
        (
            "tylko dla tej osoby, bo to rozmowa prywatna",
            "Powiedz jej to i zapytaj, czy poprawić dla wszystkich. Gdy napisze, że to dla zespołu, popraw fakt "
            f"[{id_}] jeszcze raz",
        )
        if zakres == "osoba"
        else (
            "tylko dla osób z tej zamkniętej rozmowy",
            "Powiedz to osobie. Wspólny fakt poprawi człowiek w aplikacji albo Ty, gdy ktoś poprosi na otwartym kanale",
        )
    )
    return (
        f"fakt [{id_}] zostaje bez zmian, bo widzi go więcej osób. Nowa treść zapisana {dla_kogo}: {nowy.linia()}. {dalej}",
        None if nowy.duplikat else nowy.id,
    )


def _bez_osobistej_kopii(g: Gdzie, tekst: str) -> None:
    """Poprawka trafiła do wspólnej wiedzy: osobisty zapis tego samego, zrobiony przed zgodą osoby, jest już zbędny."""
    with sesja() as s:
        q = select(Fakt).where(Fakt.zakres == "osoba", Fakt.klucz == g.osoba, Fakt.stan == AKTUALNY)
        for f in s.scalars(q):
            if f.rodzaj in ("fakt", "ustalenie") and pamiec_tekst.duplikat(f.tekst, tekst):
                _wersja(s, f, "jest już we wspólnej wiedzy", g.autor)
                f.stan, f.zmieniono = ZAPOMNIANY, _teraz()


def _cofnij_dodanie(s, g: Gdzie, f: Fakt, powod: str) -> list[int]:  # noqa: ANN001
    """Fakt znika, a fakty, które zastąpił, wracają. Zwraca ich numery."""
    _wersja(s, f, powod, g.autor)
    f.stan, f.zmieniono = ZAPOMNIANY, _teraz()
    wrocily = s.scalars(select(Fakt).where(Fakt.zastapiony_przez == f.id, Fakt.stan == ZASTAPIONY)).all()
    for st in wrocily:
        _wersja(s, st, f"cofnięto zastąpienie przez [{f.id}]", g.autor)
        st.stan, st.zastapiony_przez, st.zmieniono = AKTUALNY, None, _teraz()
    return [st.id for st in wrocily]


NA_PROSBE = "osoba prosiła, żeby tego nie zapamiętywać"
_Z_PRACY = ("zlecenie", "przegląd po zleceniu", "z rozmowy ")  # źródła z pracy Kamila, nie wpis zrobiony ręką człowieka


def wycofaj(g: Gdzie, id_: int) -> None:
    """Wpis z rozmowy, którego osoba nie chce w pamięci: znika, a to, co zastąpił, wraca. Zostaje ślad do cofnięcia."""
    with sesja() as s:
        _cofnij_dodanie(s, g, _moj_fakt(s, g, id_), NA_PROSBE)


def z_rozmowy(
    g: Gdzie, z: Zrodlo, *, od: datetime | None = None, stany: tuple[str, ...] = (AKTUALNY,)
) -> list[WidokFaktu]:
    """Fakty, które powstały z tej rozmowy (jej wątek jest ich pierwszym źródłem), od chwili `od`. W rozmowie
    prywatnej każda prośba to osobny wątek, więc liczy się cała rozmowa. Rozmowa w aplikacji nie ma w źródle numeru:
    wracają wtedy fakty ze wszystkich rozmów w aplikacji, a wołający porównuje je ze słowami tej jednej."""
    with sesja() as s:
        pierwsze = select(func.min(ZrodloFaktu.id)).group_by(ZrodloFaktu.fakt)
        q = select(Fakt).join(ZrodloFaktu, ZrodloFaktu.fakt == Fakt.id).where(ZrodloFaktu.id.in_(pierwsze))
        q = q.where(_widoczne_fakty(g), Fakt.stan.in_(stany))
        q = q.where(or_(*(ZrodloFaktu.opis.startswith(o) for o in _Z_PRACY)))
        if z.miejsce is None:
            q = q.where(ZrodloFaktu.miejsce.is_(None), ZrodloFaktu.kanal.contains("aplikacj"))
        elif g.prywatna:
            rozmowa = z.miejsce.rpartition("/")[0]
            q = q.where(ZrodloFaktu.kanal == z.kanal, ZrodloFaktu.miejsce.startswith(f"{rozmowa}/", autoescape=True))
        else:
            q = q.where(ZrodloFaktu.kanal == z.kanal, ZrodloFaktu.miejsce == z.miejsce)
        w = s.scalars(q.order_by(Fakt.id.desc())).all()
        return [_widok(f) for f in w if od is None or _utc(f.utworzono) >= _utc(od)]


def cofnij_fakt(g: Gdzie, id_: int, *, przy_innych: bool = False) -> str:
    """Cofa ostatnią zmianę faktu. Fakt bez historii (świeżo dodany) zostaje zapomniany, a fakty, które zastąpił,
    wracają jako aktualne."""
    with sesja() as s:
        f = _moj_fakt(s, g, id_, stany=None)
        w = s.scalars(select(WersjaFaktu).where(WersjaFaktu.fakt == f.id).order_by(WersjaFaktu.id.desc())).first()
        if w is None or (w.powod or "").startswith("cofnięto dodanie"):
            if f.stan != AKTUALNY:
                raise BladPamieci(f"fakt [{id_}] nie ma zmian do cofnięcia")
            nr = ", ".join(f"[{i}]" for i in _cofnij_dodanie(s, g, f, "cofnięto dodanie"))
            return f"cofnięto dodanie faktu [{id_}]" + (f"; wróciły fakty {nr}" if nr else "")
        _wersja(s, f, f"cofnięto do stanu z {w.zapisano:%d.%m.%Y %H:%M}", g.autor)
        f.tekst, f.stan, f.temat, f.zmieniono = w.tekst, w.stan, w.temat, _teraz()
        f.zakres, f.klucz = w.zakres or f.zakres, w.klucz or f.klucz  # cofnięcie przeniesienia (osoba ↔ zespół)
        if f.stan == AKTUALNY:
            f.zastapiony_przez = None
            _zrodlo_poprawki(s, f, g)
        return f"cofnięto ostatnią zmianę faktu [{id_}]" + (
            "" if przy_innych and not dla_czytajacych(g, [_widok(f)])[0] else f": {f.tekst}"
        )


def historia_faktu(g: Gdzie, id_: int, *, przy_innych: bool = False) -> dict:
    """Obecny stan, poprzednie wersje (najnowsze pierwsze) i źródła faktu. `przy_innych`: wynik trafia do odpowiedzi
    Kamila, którą mogą czytać też inni (na ekran Pamięć patrzy tylko właściciel)."""
    with sesja() as s:
        f = _moj_fakt(s, g, id_, stany=None)
        if przy_innych and not dla_czytajacych(g, [_widok(f)])[0]:
            raise BladPamieci(f"tu nie widać faktu [{id_}]. {TU_CZYTAJA_INNI}")
        q = select(WersjaFaktu).where(WersjaFaktu.fakt == f.id).order_by(WersjaFaktu.id.desc())
        if f.zakres != "osoba":  # treść sprzed udostępnienia zespołowi widzi tylko jej osoba, i to nie przy innych
            swoje = false() if przy_innych and not g.tylko_osoba() else WersjaFaktu.klucz == g.osoba
            q = q.where(or_(WersjaFaktu.zakres != "osoba", swoje))
        wersje = s.scalars(q)
        zrodla = s.scalars(select(ZrodloFaktu).where(ZrodloFaktu.fakt == f.id).order_by(ZrodloFaktu.id))
        return {
            "id": f.id,
            "tekst": f.tekst,
            "stan": f.stan,
            "rodzaj": f.rodzaj,
            "zakres": f.zakres,
            "temat": f.temat,
            "zastapiony_przez": f.zastapiony_przez,
            "zmieniono": f.zmieniono.isoformat(),
            "wersje": [
                {
                    "tekst": w.tekst,
                    "stan": w.stan,
                    "powod_zmiany": w.powod,
                    "kto": w.autor,
                    "zapisano": w.zapisano.isoformat(),
                }
                for w in wersje
            ],
            "zrodla": [
                {
                    "kanal": z.kanal,
                    "miejsce": z.miejsce,
                    "kto": z.autor,
                    "opis": z.opis,
                    "kiedy": z.zapisano.isoformat(),
                }
                for z in zrodla
            ],
        }


def widoczny(g: Gdzie, id_: int) -> bool:
    """Czy fakt (w dowolnym stanie) jest widoczny w tej pracy: ekran Pamięć szuka, czyimi oczami go zmienić."""
    with sesja() as s:
        return s.scalars(select(Fakt.id).where(Fakt.id == id_, _widoczne_fakty(g))).first() is not None


def fakty_o_numerach(g: Gdzie, ids: Iterable[int]) -> list[WidokFaktu]:
    """Aktualne fakty o tych numerach, widoczne w tej pracy, w podanej kolejności (np. zapisane w jednym zleceniu)."""
    ids = list(dict.fromkeys(int(i) for i in ids))
    if not ids:
        return []
    with sesja() as s:
        wiersze = s.scalars(select(Fakt).where(Fakt.id.in_(ids), Fakt.stan == AKTUALNY, _widoczne_fakty(g))).all()
        po_id = {f.id: _widok(f, g) for f in wiersze}
    return [po_id[i] for i in ids if i in po_id]


def przenies_fakt(g: Gdzie, id_: int, zakres: str) -> str:
    """Tylko człowiek w aplikacji: fakt prywatny do wiedzy zespołu albo odwrotnie. Da się cofnąć (`cofnij_fakt`)."""
    if zakres not in ("osoba", "zespol"):
        raise BladPamieci('fakt przenosisz do zakresu "osoba" albo "zespol"')
    with sesja() as s:
        f = _moj_fakt(s, g, id_)
        if f.zakres == zakres:
            return f"fakt [{id_}] już jest w tym zakresie"
        # Fakt ograniczony do kilku osób zostaje w swoim zespole; prywatny idzie do zespołu tej pracy.
        klucz = f.klucz if zakres == "zespol" and f.zakres == "ograniczony" else g.klucz(zakres)
        if (
            len(
                s.scalars(
                    select(Fakt.id).where(Fakt.zakres == zakres, Fakt.klucz == klucz, Fakt.stan == AKTUALNY)
                ).all()
            )
            >= MAX_FAKTOW
        ):
            raise BladPamieci(f"pamięć tego zakresu ma już {MAX_FAKTOW} faktów; najpierw usuń nieaktualne")
        _wersja(s, f, "przeniesiony do " + ("wiedzy zespołu" if zakres == "zespol" else "pamięci prywatnej"), g.autor)
        f.zakres, f.klucz, f.zmieniono = zakres, klucz, _teraz()
        return f"fakt [{id_}] " + ("widzi teraz cały zespół" if zakres == "zespol" else "widzisz teraz tylko Ty")


def tylko_dla_mnie(g: Gdzie, id_: int, slowa: Iterable[str], prosba: str = "") -> str:
    """Na własne słowa osoby („tylko dla mnie”): fakt z wiedzy zespołu wraca do jej pamięci. Zawęża, nigdy nie
    poszerza; da się cofnąć (`cofnij_fakt`). `prosba`: jej słowa wskazane przez model, gdy mówi to inaczej; kod
    sprawdza, że sama je napisała."""
    from openkamil import wlasne_slowa

    ostatnie = tuple(t or "" for t in slowa)[:3]
    if not any(zastrzezenie.jest(t) or wlasne_slowa.napisala(t, prosba) for t in ostatnie):
        raise BladPamieci(
            "nie widzę w słowach tej osoby, że to ma być tylko dla niej; nic nie przeniesiono. Jeśli mówi to inaczej "
            "(np. „nie mów tego innym”), wywołaj jeszcze raz i przepisz jej słowa dokładnie do pola prosba. Jeśli nie "
            "mówi, zapytaj ją"
        )
    return przenies_fakt(g, id_, "osoba")


def usun_na_zawsze(g: Gdzie, id_: int) -> str:
    """Tylko na prośbę człowieka (ekran Pamięć, „Usuń na zawsze”): fakt znika razem z historią i źródłami."""
    with sesja() as s:
        f = _moj_fakt(s, g, id_, stany=None)
        for model in (WersjaFaktu, ZrodloFaktu, FaktEncja, DostepFaktu):
            s.execute(delete(model).where(model.fakt == f.id))
        pamiec_wlasne.usun(s, pamiec_wlasne.FAKT, [f.id])
        s.delete(f)
        return f"fakt [{id_}] usunięty na zawsze"


def oznacz_zrobione(g: Gdzie, id_: int, zrobione: bool = True) -> str:
    with sesja() as s:
        f = _moj_fakt(s, g, id_)
        if f.rodzaj != "ustalenie":
            raise BladPamieci(f"[{id_}] to nie ustalenie")
        _wersja(s, f, "zrobione" if zrobione else "otwarte ponownie", g.autor)
        f.zrobione, f.zmieniono = zrobione, _teraz()
        return f"ustalenie [{id_}] {'zrobione' if zrobione else 'znów otwarte'}"


@przypiete.zaznacz
def fakty(g: Gdzie, *, rodzaj: str | None = None, stany: tuple[str, ...] = (AKTUALNY,)) -> list[WidokFaktu]:
    """Fakty widoczne w tej pracy, najnowsze pierwsze. Brak tabeli (stara baza, test bez migracji) to pusta pamięć."""
    try:
        with sesja() as s:
            q = select(Fakt).where(_widoczne_fakty(g), Fakt.stan.in_(stany))
            if rodzaj:
                q = q.where(Fakt.rodzaj == rodzaj)
            q = q.order_by(Fakt.zmieniono.desc(), Fakt.id.desc())
            return [_widok(f, g) for f in s.scalars(q)]
    except DBAPIError:
        log.warning("pamięć niedostępna (brak migracji?)")
        return []


def ustalenia(g: Gdzie, *, otwarte: bool = True, kto: str | None = None) -> list[WidokFaktu]:
    """Kalendarz ustaleń: kto, co i do kiedy obiecał. Najbliższy termin pierwszy, bez terminu na końcu."""
    w = [f for f in fakty(g, rodzaj="ustalenie") if not (otwarte and f.zrobione)]
    if kto:
        k = pamiec_tekst.normalny(kto)
        w = [f for f in w if f.kto_obiecal and k in pamiec_tekst.normalny(f.kto_obiecal)]
    daleko = datetime.max.replace(tzinfo=UTC)
    return sorted(w, key=lambda f: (_utc(f.termin) or daleko, f.id))


def _utc(t: datetime | None) -> datetime | None:
    if t is None:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)  # SQLite oddaje daty bez strefy


def _slowa(t: str) -> set[str]:
    return {w for w in re.findall(r"\w+", t.casefold()) if len(w) > 2}


def dla_czytajacych(g: Gdzie, w: Iterable[WidokFaktu]) -> tuple[list[WidokFaktu], int]:
    """(co można pokazać, ile zostaje osobno). Gdy odpowiedź przeczytają inni, osobiste fakty i ustalenia osoby nie
    idą do niej same; preferencje i lekcje zostają, bo mówią tylko, jak pracować."""
    w = list(w)
    if g.tylko_osoba():
        return w, 0
    widac = [f for f in w if f.zakres != "osoba" or f.rodzaj in ("preferencja", "lekcja")]
    return widac, len(w) - len(widac)


TU_CZYTAJA_INNI = (
    "Tu odpowiedź przeczytają też inni, więc widać tylko to, co wolno wszystkim w tym miejscu. Gdy czegoś tu brakuje, "
    "nie wiadomo, czy jest gdzie indziej. Prawdziwa odpowiedź to: „Na tym kanale nie mam tej informacji, zapytaj mnie "
    "w rozmowie prywatnej”. Gdy osoba wprost chce tutaj swoich osobistych zapisów, podaj jej słowa w pamiec_szukaj, w "
    "polu takze_prywatne"
)


def co_tu_widac(g: Gdzie) -> str:
    """Zdanie do każdego wyniku z pamięci, który przeczytają inni. Zawsze takie samo, także gdy nic nie zostało ukryte:
    z odpowiedzi nie da się wtedy odgadnąć, że coś jest, a Kamil nie mówi „nie ma”, gdy tylko tu tego nie widać."""
    return "" if g.tylko_osoba() else TU_CZYTAJA_INNI


def szukaj_faktow(g: Gdzie, zapytanie: str, limit: int = 20, *, historia: bool = False) -> list[WidokFaktu]:
    """Fakty pasujące do zapytania, najlepsze pierwsze (ranking w `pamiec_szukanie`)."""
    from openkamil import pamiec_szukanie

    return [t.fakt for t in pamiec_szukanie.szukaj(g, zapytanie, limit=limit, historia=historia)]


# --- procedury --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class WidokProcedury:
    nazwa: str
    opis: str
    tresc: str
    wersja: int
    zakres: str
    klucz: str = ""  # osoba albo zespół, do którego należy procedura
    id: int = 0
    zmieniono: datetime | None = None
    pliki: dict[str, tuple[str, int]] = field(default_factory=dict)  # ścieżka: (sha256, rozmiar)
    gotowa: str = ""  # klucz umiejętności wbudowanej w OpenKamil (umiejetnosci.py); pusty: własna
    wlaczona: bool = True  # wyłączona zostaje zapisana, ale Kamil z niej nie korzysta (umiejetnosci.przelacz_wlasna)


def _wp(p: Procedura) -> WidokProcedury:
    pliki = {k: (v[0], int(v[1])) for k, v in json.loads(p.pliki or "{}").items()}
    return WidokProcedury(p.nazwa, p.opis, p.tresc, p.wersja, p.zakres, p.klucz, p.id, p.zmieniono, pliki)


def _zapisz_pliki(s, id_: int, pliki: dict[str, bytes]) -> dict[str, list]:  # noqa: ANN001
    """Treść plików procedury (ta sama treść raz) i wpis do jej listy plików."""
    lista = {}
    for sciezka, dane in pliki.items():
        sha = hashlib.sha256(dane).hexdigest()
        jest = select(PlikProcedury.id).where(PlikProcedury.procedura == id_, PlikProcedury.sha256 == sha)
        if s.scalars(jest).first() is None:
            s.add(PlikProcedury(procedura=id_, sha256=sha, dane=dane))
            s.flush()
        lista[sciezka] = [sha, len(dane)]
    return lista


def pliki_procedury(g: Gdzie, id_: int) -> dict[str, bytes]:
    """Treść plików obecnej wersji, tylko gdy `g` widzi tę procedurę."""
    with sesja() as s:
        p = s.scalars(select(Procedura).where(_widoczne(Procedura, g), Procedura.id == id_)).first()
        if p is None:
            raise BladPamieci("nie ma takiej umiejętności")
        tresci = {x.sha256: x.dane for x in s.scalars(select(PlikProcedury).where(PlikProcedury.procedura == id_))}
        return {sciezka: tresci[sha] for sciezka, (sha, _) in _wp(p).pliki.items() if sha in tresci}


def slad_procedury(p: WidokProcedury) -> str:
    return znaczniki.odcisk(p.zakres, p.klucz, p.nazwa)


def procedury(g: Gdzie) -> list[WidokProcedury]:
    try:
        with sesja() as s:
            q = select(Procedura).where(_widoczne(Procedura, g)).order_by(Procedura.nazwa)
            bez = znaczniki.zaznaczone(s, znaczniki.WYLACZONA)
            w = [_wp(p) for p in s.scalars(q)]
            return [replace(p, wlaczona=False) if bez.get(p.id) == slad_procedury(p) else p for p in w]
    except DBAPIError:
        log.warning("procedury niedostępne (brak migracji?)")
        return []


def czysta_nazwa(nazwa: str) -> str:
    """Nazwa procedury w jednej linii i bez cudzysłowów, bo sama stoi w „…”. Reszta zostaje tak, jak wpisał człowiek:
    „Oferta: Nowak & Syn”, „This week’s report”."""
    t = _CUDZYSLOW.sub("", unicodedata.normalize("NFC", nazwa or ""))
    return "".join(" " if unicodedata.category(z) in ("Cc", "Cf", "Zl", "Zp") else z for z in t).strip()


def _znajdz(s, g: Gdzie, nazwa: str, osobiste: bool = True, id_: int | None = None) -> Procedura | None:  # noqa: ANN001
    q = select(Procedura).where(_widoczne(Procedura, g), Procedura.nazwa == czysta_nazwa(nazwa))
    if id_ is not None:  # prywatna i zespołowa mogą mieć tę samą nazwę
        q = q.where(Procedura.id == id_)
    if not osobiste:
        q = q.where(Procedura.zakres != "osoba")
    kandydaci = s.scalars(q).all()
    # Własna procedura osoby ma pierwszeństwo przed zespołową o tej samej nazwie.
    return min(kandydaci, key=lambda p: p.zakres != "osoba") if kandydaci else None


def czytaj_procedure(g: Gdzie, nazwa: str) -> WidokProcedury:
    with sesja() as s:
        p = _znajdz(s, g, nazwa)
        if p is None:
            nazwy = ", ".join(x.nazwa for x in procedury(g)) or "brak"
            raise BladPamieci(f"nie ma procedury „{nazwa}”. Są: {nazwy}")
        return _wp(p)


def udzial_usunietego(stara: str, nowa: str) -> float:
    """Jaka część starej treści znika (słowa usunięte albo zastąpione), od 0 do 1."""
    a, b = stara.split(), nowa.split()
    if not a:
        return 0.0
    m = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    usuniete = sum(i2 - i1 for tag, i1, i2, _, _ in m.get_opcodes() if tag in ("delete", "replace"))
    return usuniete / len(a)


def zapisz_procedure(
    g: Gdzie,
    nazwa: str,
    tresc: str,
    *,
    opis: str = "",
    powod: str = "",
    zakres: str = "zespol",
    przeglad: bool = False,
    pliki: dict[str, bytes] | None = None,
    usun_pliki: Iterable[str] = (),
    wlasna: bool = False,
) -> str:
    """Nowa procedura albo nowa wersja istniejącej. `wlasna`: opis jest ze słów tej osoby (pamiec_wlasne.py). `przeglad`: zmiana z automatycznego przeglądu (limit 25%).
    `pliki` dochodzą do tych, które już są (ta sama ścieżka: nowa treść); bez nich pliki zostają jak były."""
    nazwa = czysta_nazwa(nazwa)
    if not 2 <= len(nazwa) <= MAX_NAZWA or not any(z.isalnum() for z in nazwa):
        raise BladPamieci("nazwa ma mieć od 2 do 80 znaków, w tym choć jedną literę albo cyfrę")
    t = _sprawdz_tekst(tresc, MAX_PROCEDURA, "treść procedury")
    opis = (opis or "").strip()[:300]
    klucz = g.klucz(zakres)
    with sesja() as s:
        p = s.scalars(
            select(Procedura).where(Procedura.zakres == zakres, Procedura.klucz == klucz, Procedura.nazwa == nazwa)
        ).first()
        if p is None:
            if not opis:
                raise BladPamieci("nowa procedura potrzebuje krótkiego opisu: kiedy jej używać")
            ile = len(s.scalars(select(Procedura.id).where(Procedura.zakres == zakres, Procedura.klucz == klucz)).all())
            if ile >= MAX_PROCEDUR:
                raise BladPamieci(f"zespół ma już {MAX_PROCEDUR} procedur; połącz podobne")
            p = Procedura(zakres=zakres, klucz=klucz, nazwa=nazwa, opis=opis, tresc=t, wersja=1, zmieniono=_teraz())
            s.add(p)
            s.flush()
            znaczniki.zdejmij(s, znaczniki.WYLACZONA, p.id)  # numer mógł mieć usunięta o tej samej nazwie
            p.pliki = json.dumps(_zapisz_pliki(s, p.id, pliki or {}), ensure_ascii=False)
            if wlasna:
                pamiec_wlasne.zapisz(s, pamiec_wlasne.PROCEDURA, p.id, g, opis)
            return f"zapisano nową procedurę „{nazwa}”"
        bez = set(usun_pliki)
        lista = {k: v for k, v in json.loads(p.pliki or "{}").items() if k not in bez}
        lista |= _zapisz_pliki(s, p.id, pliki or {})
        nowe_pliki = json.dumps(lista, ensure_ascii=False)
        if p.tresc == t and (not opis or opis == p.opis) and lista == json.loads(p.pliki or "{}"):
            return f"procedura „{nazwa}” bez zmian (wersja {p.wersja})"
        if przeglad and (u := udzial_usunietego(p.tresc, t)) > LIMIT_USUNIECIA:
            raise BladPamieci(
                f"ta zmiana usuwa {round(u * 100)}% treści procedury „{nazwa}” (limit przeglądu to 25%). "
                "Zmień tylko fragment, którego dotyczy poprawka."
            )
        s.add(
            WersjaProcedury(
                procedura=p.id,
                wersja=p.wersja,
                opis=p.opis,
                tresc=p.tresc,
                powod=powod[:300] or None,
                autor=g.autor,
                pliki=p.pliki,
            )
        )
        p.tresc, p.opis, p.wersja, p.zmieniono = t, opis or p.opis, p.wersja + 1, _teraz()
        p.pliki = nowe_pliki
        if wlasna and opis:
            pamiec_wlasne.zapisz(s, pamiec_wlasne.PROCEDURA, p.id, g, opis)
        return f"zapisano procedurę „{nazwa}”, wersja {p.wersja} (poprzednia do przywrócenia)"


def historia_procedury(g: Gdzie, nazwa: str, *, osobiste: bool = True, id_: int | None = None) -> list[dict]:
    """`osobiste`: False, gdy wynik przeczytają też inni; wtedy tylko procedury zespołu. `id_`: dokładnie ta."""
    with sesja() as s:
        p = _znajdz(s, g, nazwa, osobiste, id_)
        if p is None:
            raise BladPamieci(f"nie ma procedury „{nazwa}”")
        q = select(WersjaProcedury).where(WersjaProcedury.procedura == p.id).order_by(WersjaProcedury.wersja.desc())
        return [
            {"wersja": p.wersja, "obecna": True, "zmieniono": p.zmieniono.isoformat()},
            *(
                {"wersja": w.wersja, "powod_zmiany_po": w.powod, "zapisano": w.zapisano.isoformat(), "tresc": w.tresc}
                for w in s.scalars(q)
            ),
        ]


def przywroc_procedure(g: Gdzie, nazwa: str, wersja: int, *, osobiste: bool = True, id_: int | None = None) -> str:
    with sesja() as s:
        p = _znajdz(s, g, nazwa, osobiste, id_)
        if p is None:
            raise BladPamieci(f"nie ma procedury „{nazwa}”")
        w = s.scalars(
            select(WersjaProcedury).where(WersjaProcedury.procedura == p.id, WersjaProcedury.wersja == wersja)
        ).first()
        if w is None:
            raise BladPamieci(f"procedura „{nazwa}” nie ma wersji {wersja}")
        s.add(
            WersjaProcedury(
                procedura=p.id,
                wersja=p.wersja,
                opis=p.opis,
                tresc=p.tresc,
                powod=f"przywrócono {wersja}",
                autor=g.autor,
                pliki=p.pliki,
            )
        )
        p.tresc, p.opis, p.wersja, p.zmieniono = w.tresc, w.opis, p.wersja + 1, _teraz()
        p.pliki = w.pliki
        return f"przywrócono treść wersji {wersja}; procedura „{nazwa}” ma teraz wersję {p.wersja}"


def usun_procedure(g: Gdzie, nazwa: str, zakres: str, klucz: str | None = None) -> str:
    """Procedura znika razem ze swoimi wersjami i plikami: cofnięcie importu z plików .md albo „Usuń” człowieka
    w aplikacji. Kamil nie ma do tego narzędzia. `klucz`: czyja jest ta wybrana na ekranie, gdy nie ta spod `g`."""
    klucz = klucz or g.klucz(zakres)
    with sesja() as s:
        p = s.scalars(
            select(Procedura).where(Procedura.zakres == zakres, Procedura.klucz == klucz, Procedura.nazwa == nazwa)
        ).first()
        if p is None:
            raise BladPamieci(f"nie ma procedury „{nazwa}”")
        s.execute(delete(WersjaProcedury).where(WersjaProcedury.procedura == p.id))
        s.execute(delete(PlikProcedury).where(PlikProcedury.procedura == p.id))
        s.delete(p)
        return f"usunięto procedurę „{nazwa}”"


def odloz_procedure(id_: int) -> str | None:
    """Migawka procedury z wersjami i plikami, żeby „Usuń” w aplikacji dało się cofnąć (cofanie.py)."""
    from openkamil import cofanie

    with sesja() as s:
        if (p := s.get(Procedura, id_)) is None:
            return None
        dane = {
            "procedura": cofanie.wiersz(p),
            "wersje": [
                cofanie.wiersz(w) for w in s.scalars(select(WersjaProcedury).where(WersjaProcedury.procedura == id_))
            ],
            "pliki": [
                cofanie.wiersz(x) for x in s.scalars(select(PlikProcedury).where(PlikProcedury.procedura == id_))
            ],
        }
    return cofanie.odloz("procedura", dane)


def przywroc_usunieta_procedure(znak: str) -> str:
    """Nazwa przywróconej. Za późno albo pod tą nazwą jest już nowa: BladPamieci ze zdaniem dla człowieka."""
    from openkamil import cofanie

    if (m := cofanie.wez("procedura", znak)) is None:
        raise BladPamieci("Za późno na cofnięcie. Usuniętą umiejętność można przywrócić przez godzinę.")
    dane, pola = m[0], m[0]["procedura"]
    with sesja() as s:
        ta_sama = select(Procedura.id).where(
            Procedura.zakres == pola["zakres"], Procedura.klucz == pola["klucz"], Procedura.nazwa == pola["nazwa"]
        )
        if s.scalar(ta_sama) is not None:
            raise BladPamieci("Jest już nowa umiejętność o tej nazwie, więc nie przywracam starej.")
        if s.get(Procedura, pola["id"]) is not None:
            pola.pop("id")
        p = Procedura(**pola)
        s.add(p)
        s.flush()
        for klasa, wiersze in ((WersjaProcedury, dane["wersje"]), (PlikProcedury, dane["pliki"])):
            for w in wiersze:
                s.add(klasa(**{k: x for k, x in w.items() if k != "id"} | {"procedura": p.id}))
        nazwa = p.nazwa
    cofanie.zapomnij(znak)
    return nazwa
