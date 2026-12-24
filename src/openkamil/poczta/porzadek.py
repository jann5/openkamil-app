"""Porządek w skrzynce: kto czeka na odpowiedź, kto nie odpisał, co jest automatem, i jak pisze właściciel skrzynki.

Kod zbiera fakty z nagłówków (wątki z odebranych, wysłanych i szkiców), a co jest ważne, ocenia Kamil z tych faktów
i z początku treści. Nic nie wysyła, nie przenosi i nie oznacza jako przeczytane. Bez modelu AI.
"""

from __future__ import annotations

import imaplib
import json
import logging
import re
import statistics
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from email.utils import getaddresses

from openkamil.config import ustawienia
from openkamil.pamiec import BladPamieci
from openkamil.poczta import konta
from openkamil.poczta import podpis as podpisy
from openkamil.poczta.imap import Folder, Mail, Skrzynka

log = logging.getLogger(__name__)

MAX_ODEBRANE = 400
MAX_ODPOWIEDZI = 2000
MAX_WYSLANE = 600
MAX_SZKICE = 100
ZNAJOMI_DNI = 120  # z wysłanych z tylu dni wiadomo, z kim właściciel naprawdę pisze
MAX_SPRAWDZEN = 30  # wysłane bez odpowiedzi sprawdzamy też w archiwum, każdy osobnym wyszukiwaniem
MAX_POCZATEK = 420


def _teraz() -> datetime:
    return datetime.now(UTC)


def _kiedy(m: Mail) -> datetime:
    """Data z nagłówka; bez daty najstarsza możliwa, z przyszłości (zły zegar nadawcy) teraz."""
    if m.data is None:
        return datetime(1970, 1, 1, tzinfo=UTC)
    d = m.data if m.data.tzinfo else m.data.replace(tzinfo=UTC)
    return min(d, _teraz())


def _same_adresy(lista: tuple[str, ...]) -> list[str]:
    return [a.lower() for _, a in getaddresses(list(lista)) if a]


# --- sama nowa treść maila, bez cytatu i stopki -----------------------------------------------------------------------
_CYTAT = (
    re.compile(
        r"^[ \t]*(?:W dniu|Dnia|On|Am|Le|El|pon|wt|śr|czw|pt|sob|niedz|nd|\d{1,2})\b[^\n]*(?:\n(?!\n)[^\n]*){0,2}?"
        r"(?:napisał\w*(?:\(a\))?|pisze|wrote|schrieb|a écrit|escribió)[^\n]{0,80}:[ \t]*$",
        re.M | re.I,
    ),
    re.compile(
        r"^[ \t]*-{2,}[ \t]*(?:Original Message|Wiadomość oryginalna|Oryginalna wiadomość|Ursprüngliche Nachricht|"
        r"Forwarded message|Wiadomość przekazana dalej|Przekazana wiadomość)[ \t]*-{2,}",
        re.M | re.I,
    ),
    re.compile(
        r"^[ \t]*(?:\*?)(?:Od|From|Von):\*?[ \t][^\n]+\n(?:[^\n]*\n){0,2}?[ \t]*\*?(?:Wysłano|Data|Sent|Date|Gesendet):",
        re.M | re.I,
    ),
    re.compile(r"^[ \t]*_{20,}[ \t]*$", re.M),
    re.compile(r"^>", re.M),
)
_STOPKA = re.compile(r"^(?:-- ?|Wysłane? z .{0,40}|Sent from my .{0,40}|Pobierz (?:aplikację )?Outlook.*)$", re.M)


def bez_cytatu(tekst: str, *takze: re.Pattern[str]) -> str:
    """Mail bez cytowanej rozmowy; podpis zostaje."""
    t = tekst.replace("\r\n", "\n").replace("\xa0", " ")
    koniec = min((z.start() for w in (*_CYTAT, *takze) if (z := w.search(t))), default=len(t))
    return re.sub(r"\n{3,}", "\n\n", t[:koniec]).strip()


def nowa_tresc(tekst: str) -> str:
    """Tylko to, co nadawca napisał w tym mailu: bez cytowanej rozmowy i bez stopki po „-- ”."""
    return bez_cytatu(tekst, _STOPKA)


def _poczatek(tekst: str) -> str:
    t = " ".join(nowa_tresc(tekst).split())
    return t if len(t) <= MAX_POCZATEK else t[: MAX_POCZATEK - 1].rsplit(" ", 1)[0] + "…"


# --- wątki ------------------------------------------------------------------------------------------------------------
@dataclass
class Rozmowa:
    """Wątek i to, na kim stoi. `ostatni`: ostatnia wiadomość człowieka (automaty się nie liczą)."""

    maile: list[Mail]
    ostatni: Mail
    moj: bool
    dni: int
    wprost: bool = True  # do właściciela, a nie tylko w kopii
    znajomy: int = 0  # ile maili właściciel wysłał do tej osoby
    szkic: bool = False
    poczatek: str = ""
    uwagi: list[str] = field(default_factory=list)

    @property
    def wazna(self) -> bool:
        return any(m.pilna or m.gwiazdka for m in self.maile)


@dataclass
class Przeglad:
    adres: str
    od_dnia: date
    do_odpisania: list[Rozmowa]
    bez_odpowiedzi: list[Rozmowa]
    do_wiadomosci: list[Rozmowa]
    automaty: list[Mail]
    odebranych: int
    uciete: bool


def _watki(maile: list[Mail]) -> list[list[Mail]]:
    """Łączy wiadomości po Message-ID, In-Reply-To i References (zbiory rozłączne)."""
    rodzic: dict[str, str] = {}

    def szef(x: str) -> str:
        rodzic.setdefault(x, x)
        while rodzic[x] != x:
            rodzic[x] = rodzic[rodzic[x]]
            x = rodzic[x]
        return x

    klucze = [m.message_id or f"{m.folder}:{m.uid}" for m in maile]
    for m, klucz in zip(maile, klucze, strict=True):
        for inny in (*m.references, m.in_reply_to):
            if inny:
                rodzic[szef(inny)] = szef(klucz)
    grupy: dict[str, dict[str, Mail]] = {}
    for m, klucz in zip(maile, klucze, strict=True):
        grupy.setdefault(szef(klucz), {}).setdefault(klucz, m)
    return [sorted(g.values(), key=_kiedy) for g in grupy.values()]


def _masowy(m: Mail, domeny: set[str]) -> bool:
    """Automat, ale nie mail od człowieka przysłany przez wspólny adres firmy (grupa biuro@ też dodaje List-Id)."""
    if not m.automat:
        return False
    wlasna_grupa = bool(m.lista) and any(m.lista.rstrip(">").endswith(d) for d in domeny)
    return not wlasna_grupa


def _folder_roli(s: Skrzynka, *role: str) -> Folder | None:
    return next((f for r in role for f in s.foldery() if f.rola == r), None)


def odpowiedzi_na(s: Skrzynka, message_id: str, moje: set[str]) -> list[Mail]:
    """Odpowiedzi ludzi na wysłanego maila: w odebranych i w archiwum, bez autoodpowiedzi, od najstarszej."""
    if not message_id:
        return []
    foldery = [f for f in (_folder_roli(s, "inbox"), _folder_roli(s, "all", "archive")) if f is not None]
    znalezione: dict[str, Mail] = {}
    for f in foldery:
        for m in s.z_naglowkiem(f, message_id):
            if m.adres_od not in moje and not m.automat:
                znalezione.setdefault(m.message_id or f"{f.nazwa}:{m.uid}", m)
    return sorted(znalezione.values(), key=_kiedy)


def odpowiedz_na(message_id: str, skrzynka: str | None = None) -> Mail | None:
    """Pierwsza odpowiedź człowieka na wysłanego maila. Jedno połączenie, same nagłówki, bez modelu AI. None znaczy
    tylko „jeszcze nie odpisał”; gdy poczty nie dało się sprawdzić, leci BladPamieci."""
    if not message_id.strip():
        raise BladPamieci("brak numeru wiadomości (Message-ID), na którą ma przyjść odpowiedź")
    k = konta.konto(skrzynka)
    try:
        with Skrzynka(k) as s:
            znalezione = odpowiedzi_na(s, message_id.strip(), konta.adresy())
    except (OSError, imaplib.IMAP4.error) as e:  # zerwane połączenie w trakcie szukania
        raise BladPamieci(f"Nie udało się sprawdzić poczty {k.adres}: połączenie przerwane.") from e
    return znalezione[0] if znalezione else None


def kto_odpisal(wyslane: dict[str, str], od: datetime, skrzynka: str | None = None) -> tuple[list[str], bool]:
    """Na które z wysłanych maili (Message-ID -> do kogo) odpisał człowiek. Jedno połączenie i same nagłówki, więc sto
    maili kosztuje tyle co jeden. Drugi element: skrzynka miała więcej wiadomości, niż przejrzeliśmy."""
    k = konta.konto(skrzynka)
    moje = konta.adresy() | {k.adres.lower()}
    znalezione, uciete = {}, False
    try:
        with Skrzynka(k) as s:
            foldery = {f.nazwa: f for f in (_folder_roli(s, "inbox"), _folder_roli(s, "all", "archive")) if f}
            for f in foldery.values():
                maile, wiecej = s.od_dnia(f, od.date() - timedelta(days=1), MAX_ODPOWIEDZI)
                uciete |= wiecej
                for m in maile:
                    if m.adres_od not in moje and not m.automat:
                        znalezione |= {i: wyslane[i] for i in (m.in_reply_to, *m.references) if i in wyslane}
    except (OSError, imaplib.IMAP4.error) as e:
        raise BladPamieci(f"Nie udało się sprawdzić poczty {k.adres}: połączenie przerwane.") from e
    return [do for i, do in wyslane.items() if i in znalezione], uciete


def przejrzyj(k: konta.Konto, *, dni: int, bez_odpowiedzi_dni: int, ile: int) -> Przeglad:
    dzis = _teraz()
    od_dnia = (dzis - timedelta(days=dni)).date()
    moje = konta.adresy() | {k.adres.lower()}
    domeny = {a.rsplit("@", 1)[-1] for a in moje}
    with Skrzynka(k) as s:
        inbox = s.folder(None)
        odebrane, uciete = s.od_dnia(inbox, od_dnia, MAX_ODEBRANE)
        f_wyslane = _folder_roli(s, "sent")
        dalej = min(od_dnia, (dzis - timedelta(days=ZNAJOMI_DNI)).date())
        wyslane = s.od_dnia(f_wyslane, dalej, MAX_WYSLANE)[0] if f_wyslane else []
        f_szkice = _folder_roli(s, "drafts")
        szkice = s.od_dnia(f_szkice, dalej, MAX_SZKICE)[0] if f_szkice else []

        znajomi = Counter(a for m in wyslane for a in _same_adresy(m.do + m.kopia))
        z_szkicem = {i for m in szkice for i in (m.in_reply_to, *m.references[-1:]) if i}
        nazwa_wyslanych = f_wyslane.nazwa if f_wyslane else None
        wynik = Przeglad(k.adres, od_dnia, [], [], [], [], len(odebrane), uciete)
        for maile in _watki(odebrane + wyslane):
            ludzie = [m for m in maile if m.folder == nazwa_wyslanych or not _masowy(m, domeny)]
            wynik.automaty += [m for m in maile if m not in ludzie]
            if not ludzie:
                continue
            ostatni = ludzie[-1]
            if _kiedy(ostatni).date() < od_dnia:
                continue
            moj = ostatni.folder == nazwa_wyslanych or ostatni.adres_od in moje
            r = Rozmowa(maile, ostatni, moj, max(0, (dzis - _kiedy(ostatni)).days))
            r.szkic = any(m.message_id in z_szkicem for m in ludzie)
            if moj:
                adresaci = [a for a in _same_adresy(ostatni.do) if a not in moje]
                if not adresaci or r.dni < bez_odpowiedzi_dni:
                    continue
                r.znajomy = max(znajomi[a] for a in adresaci)
                autoodp = [m for m in maile if _kiedy(m) > _kiedy(ostatni) and m.adres_od in adresaci]
                r.uwagi += [f"przyszła autoodpowiedź: „{m.temat}”" for m in autoodp[-1:]]
                pozniej = [
                    m
                    for m in odebrane
                    if m.adres_od in adresaci and _kiedy(m) > _kiedy(ostatni) and m not in maile and not m.automat
                ]
                r.uwagi += [f"ta osoba napisała potem w innym wątku: „{m.temat}” (uid {m.uid})" for m in pozniej[:1]]
                wynik.bez_odpowiedzi.append(r)
                continue
            if ostatni.odpisana:  # odpowiedź poszła z innego programu, który nie odkłada kopii do wysłanych
                continue
            do, kopia = _same_adresy(ostatni.do), _same_adresy(ostatni.kopia)
            r.wprost = bool(moje & set(do)) or not moje & set(kopia)
            r.znajomy = znajomi[ostatni.adres_od]
            (wynik.do_odpisania if r.wprost else wynik.do_wiadomosci).append(r)

        # Odpowiedź mogła już trafić do archiwum: sprawdzamy, zanim ktoś dostanie niepotrzebne przypomnienie.
        wynik.bez_odpowiedzi.sort(key=lambda r: (not r.wazna, -r.dni))
        sprawdzone = []
        for r in wynik.bez_odpowiedzi[:MAX_SPRAWDZEN]:
            if len(sprawdzone) >= ile:
                break
            if not odpowiedzi_na(s, r.ostatni.message_id, moje):
                sprawdzone.append(r)
        wynik.bez_odpowiedzi = sprawdzone
        wynik.do_odpisania.sort(key=lambda r: (not r.wazna, not r.znajomy, -r.dni))
        wynik.do_wiadomosci.sort(key=lambda r: r.dni)
        wynik.automaty.sort(key=_kiedy, reverse=True)

        pokazane = wynik.do_odpisania[:ile]
        poczatki = s.poczatki(inbox, [r.ostatni.uid for r in pokazane])
        for r in pokazane:
            r.poczatek = _poczatek(poczatki.get(r.ostatni.uid, ""))
        if f_wyslane:
            poczatki = s.poczatki(f_wyslane, [r.ostatni.uid for r in sprawdzone if r.ostatni.folder == f_wyslane.nazwa])
            for r in sprawdzone:
                r.poczatek = _poczatek(poczatki.get(r.ostatni.uid, ""))
    return wynik


# --- maile napisane przez Kamila --------------------------------------------------------------------------------------
_blokada = threading.Lock()
MAX_ZAPAMIETANYCH = 3000


def _plik_napisanych():
    return ustawienia().katalog_danych / "poczta" / "napisane.json"


def napisane_przez_kamila() -> set[str]:
    try:
        return set(json.loads(_plik_napisanych().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def zapamietaj_napisany(message_id: str) -> None:
    """Message-ID maila od Kamila: przy wzorach stylu go pomijamy, żeby Kamil nie uczył się od siebie. W samym mailu
    nie zostaje żaden ślad."""
    with _blokada:
        p = _plik_napisanych()
        try:
            stare = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stare = []
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps([*stare, message_id][-MAX_ZAPAMIETANYCH:]), encoding="utf-8")
            tmp.replace(p)
        except OSError:  # mail już wyszedł: pełny dysk nie może zrobić z tego „nie wysłano” i drugiej wysyłki
            log.exception("spis maili napisanych przez Kamila")


class BrakWyslanych(BladPamieci):
    """Skrzynka bez folderu wysłanych: nie ma z czego poznać, jak pisze właściciel."""


# --- styl właściciela -------------------------------------------------------------------------------------------------
@dataclass
class Styl:
    adres: str
    do_kogo: int  # ile wzorów jest do wskazanej osoby
    wzory: list[tuple[Mail, str]]
    powitania: list[tuple[str, int]]
    zakonczenia: list[tuple[str, int]]
    slow: int
    policzone: int
    podpis: str = ""  # powtarza się pod własnymi mailami; propozycja, nie ustawienie skrzynki


_ZAKONCZENIE = re.compile(
    r"^(?:pozdraw|z poważaniem|z wyrazami|serdeczn|z góry dzięk|dzięk|do usłyszenia|do zobaczenia|miłego|ściskam|"
    r"best|kind|regards|thanks|cheers|viele grüße|mit freundlichen|mfg|lg\b|liebe grüße)",
    re.I,
)


def _powitanie(linie: list[str]) -> str:
    """Pierwsza krótka linia; imię po powitaniu zamienia się na „…”, żeby liczyć samą formę („Cześć …,”)."""
    if (
        not linie
        or len(linie[0]) > 60
        or not re.search(r"[,!.]$|^(?:cześć|hej|witam|dzień dobry|hi|hello)", linie[0], re.I)
    ):
        return ""
    return re.sub(r"(?<=\s)[A-ZĄĆĘŁŃÓŚŹŻ][\wąćęłńóśźż-]+", "…", linie[0]).replace("… …", "…")


def styl(k: konta.Konto, *, do: str = "", ile: int = 6) -> Styl:
    """Wzory z wysłanych: najpierw do wskazanej osoby, potem najnowsze do innych (każdy do kogoś innego)."""
    napisane = napisane_przez_kamila()
    with Skrzynka(k) as s:
        f = _folder_roli(s, "sent")
        if f is None:
            raise BrakWyslanych(
                f"skrzynka {k.adres} nie ma folderu wysłanych, więc nie mam wzorów. Zapytaj o styl w pamięci"
            )
        wyslane = s.od_dnia(f, (_teraz() - timedelta(days=365)).date(), 300)[0]
        wlasne = [m for m in wyslane if m.do and not m.automat and m.message_id not in napisane]
        w = do.strip().lower()
        do_niej = [m for m in wlasne if w and any(w in a.lower() for a in m.do)]
        reszta, widziani = [], set()
        for m in wlasne:
            kto = tuple(sorted(_same_adresy(m.do)))
            if m not in do_niej and kto not in widziani:
                widziani.add(kto)
                reszta.append(m)
        kolejka = (do_niej[:10] + reszta)[:40]
        poczatki = s.poczatki(f, [m.uid for m in kolejka])
    wzory, powitania, zakonczenia, dlugosci = [], Counter(), Counter(), []
    for m in kolejka:
        tresc = nowa_tresc(poczatki.get(m.uid, ""))
        if len(tresc.split()) < 3:
            continue
        linie = [x.strip() for x in tresc.splitlines() if x.strip()]
        if p := _powitanie(linie):
            powitania[p] += 1
        if z := next((x for x in linie[-4:] if _ZAKONCZENIE.match(x) and len(x) <= 60), ""):
            zakonczenia[z.rstrip(",. ")] += 1
        dlugosci.append(len(tresc.split()))
        wzory.append((m, tresc))
    return Styl(
        adres=k.adres,
        do_kogo=sum(1 for m, _ in wzory[:ile] if m in do_niej),
        wzory=wzory[:ile],
        powitania=powitania.most_common(4),
        zakonczenia=zakonczenia.most_common(4),
        slow=round(statistics.median(dlugosci)) if dlugosci else 0,
        policzone=len(wzory),
        podpis=podpisy.z_maili([bez_cytatu(poczatki.get(m.uid, "")) for m in kolejka]),
    )
