"""Biurko w Teams: jedna karta w rozmowie prywatnej z Kamilem. Rysuje dane z biurko.py i odświeża je w tej samej
wiadomości. Otwiera ją polecenie „biurko” z menu poleceń bota (albo wpisane ręcznie, po angielsku „desk”).

Przyciski to te same akcje co na kartach w rozmowie, z dopiskiem `NA_BIURKU` w danych: o zgodzie i o pracy decyduje ten
sam kod, a Biurko pokazuje jego odpowiedź jako zdanie na górze i nowy stan pod spodem.

Prywatność: karta powstaje i zmienia się tylko w rozmowie prywatnej osoby, której dotyczy. Na kanale i w czacie grupowym
Kamil odpisuje samym zdaniem, a kliknięcie stamtąd niczego nie robi.

Pól do pisania na Biurku nie ma: odświeżenie w tle skasowałoby wpisywany tekst. Poprawkę i własną odpowiedź pisze się po
otwarciu jednej sprawy, a otwartej sprawy nic w tle nie podmienia, dopóki czeka na osobę.

Wyłączone (nowosci.py, ten sam przełącznik co w Slacku): nowych kart nie ma i nic nie dzieje się w tle, a na karcie,
która już stoi w rozmowie, dalej można zdecydować o swoich sprawach.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import select

from openkamil import biurko, biurko_start, kolejka, nowosci, specjalisci_gotowi, zadania_start
from openkamil.biurko import Biurko, Gdzie
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.kanaly import slowa_kart, teams
from openkamil.ludzki_tekst import ludzki
from openkamil.rozmowa import Miejsce
from openkamil.rutyny.pora import strefa_tz
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.kanaly.teams import TeamsKanal
    from openkamil.rozmowa.obsluga import Rozmowa
    from openkamil.szkice import WidokSzkicu

log = logging.getLogger(__name__)

KANAL = teams.KANAL
BIURKO = teams.CZASOWNIK + "biurko"  # przyciski, które ma tylko Biurko; `akcja` w danych
ODSWIEZ, WROC, SZKIC, PYTANIE, ZATRZYMAJ, ZLEC = "odswiez", "wroc", "szkic", "pytanie", "zatrzymaj", "zlec"
WLACZ = "wlacz"
NA_BIURKU = "b"  # dopisek w danych każdego przycisku na Biurku
SLOWA = {"biurko": False, "desk": True}  # całe polecenie → czy po angielsku

MAX_SZKICOW, MAX_SPRAW, MAX_PRACY, MAX_STALYCH, MAX_GOTOWYCH, MAX_PROSB = 5, 5, 6, 6, 8, 5
MAX_PODGLAD = 700  # dłuższy szkic otwiera się osobno i dopiero tam można go zatwierdzić
MAX_PLIKOW = 4
MAX_KARTA = 28_000  # bajtów; Teams dostarcza bota do ok. 80 KB, zostaje zapas

CO_ILE_S = 5.0
CISZA_S = 60.0  # bez żadnej zmiany w bazie widok liczymy ponownie dopiero po tym czasie
ODSTEP_S = 10.0  # najczęściej tyle razy zmieniamy jedną kartę bez kliknięcia
OTWARTE_S = 12 * 3600.0  # Biurko nieoglądane dłużej odświeży się przy otwarciu
NOTA_S = 600.0
CZYTANIE_S = 1800.0  # potem otwarta i porzucona sprawa ustępuje miejsca całemu Biurku
JEZYK_S = 300.0
PRZERWA_S = 60.0
DRUGI_KLIK_S = 10.0
STREFA = "Europe/Warsaw"

TYLKO_PRYWATNIE = (
    "Biurko pokazuję tylko w rozmowie prywatnej, bo są na nim Twoje sprawy. Napisz do mnie prywatnie „biurko”."
)
WYLACZONE = tu(
    "Biurko jest teraz wyłączone. Włącza je właściciel Kamila w aplikacji OpenKamil: Ustawienia › Komunikatory › "
    "Nowości do wypróbowania. Zadania pisz mi jak zwykle."
)
NOWSZE = "Nowsze Biurko jest niżej w tej rozmowie."
NIE_POKAZALEM = "Nie udało się teraz pokazać Biurka. Napisz „biurko” jeszcze raz za chwilę."
NIEAKTUALNE = "Tego zadania już nie ma na liście. Wybierz inne z listy poniżej."
JUZ = "To zadanie jest już zlecone. Wynik przyjdzie w tej rozmowie."
ZLECONE = "Zlecone: „{}”. Wynik przyjdzie w tej rozmowie."
NOTA_ZADANIA = "Twoje zlecenie: {}"
NIE_WYSZLO = "Nie udało się tego zlecić, bo Teams teraz nie odpowiada. Kliknij jeszcze raz za chwilę."


@dataclass
class _Osoba:
    """Pamięć procesu o jednym Biurku. Po restarcie zostaje to, co w Meta."""

    zespol: str
    osoba: str
    blokada: threading.Lock = field(default_factory=threading.Lock)
    nr: str = ""  # wiadomość z najnowszą kartą
    prosba: str = ""  # wiadomość osoby, na którą ta karta odpowiada (Teams bywa, że ponawia zdarzenie)
    otwarto: float = 0.0  # zegar ścienny
    skrot: str = ""
    strefa: str = STREFA
    en_zapas: bool = False  # język, gdy wiadomości osoby go nie zdradzają
    zmieniono: float = -1e9  # poniżej: zegar monotoniczny
    policzono: float = -1e9
    puls: tuple | None = None
    przerwa_do: float = -1e9
    nota: str = ""
    nota_do: float = -1e9
    en: bool = False
    en_do: float = -1e9
    patrzy: biurko.Kto | None = None
    patrzy_do: float = -1e9
    czytany: tuple[str, str] | None = None  # otwarta jedna sprawa: (SZKIC albo PYTANIE, id)
    czytany_do: float = -1e9
    kliki: dict[str, float] = field(default_factory=dict)
    trwa: dict[str, int] = field(default_factory=dict)  # te same kliknięcia w toku
    wykonuje: set[int] = field(default_factory=set)  # szkice zatwierdzone stąd, bez wyniku na Biurku

    @property
    def kto(self) -> str:
        return f"{KANAL}:{self.zespol}:{self.osoba}"

    @property
    def klucz(self) -> str:
        # Identyfikatory Teams są dłuższe niż klucz w Meta, dlatego skrót, a one same są w wartości.
        return f"{_PRZEDROSTEK}{hashlib.sha256(f'{self.zespol}:{self.osoba}'.encode()).hexdigest()[:40]}"


_PRZEDROSTEK = f"biurko:{KANAL}:"
_blokada = threading.Lock()
_osoby: dict[tuple[str, str], _Osoba] = {}
_podpowiedziane: dict[str, float] = {}  # prośby o Biurko, na które Kamil już odpisał samym zdaniem
_pilnuje: threading.Thread | None = None


def zapomnij() -> None:
    """Jak po restarcie programu (testy)."""
    with _blokada:
        _osoby.clear()
        _podpowiedziane.clear()
    biurko_start.zapomnij()


# --- pamięć o Biurkach ------------------------------------------------------------------------------------------------
def _osoba(zespol: str, osoba: str) -> _Osoba:
    with _blokada:
        o = _osoby.get((zespol, osoba))
        if o is None:
            o = _osoby[(zespol, osoba)] = _Osoba(zespol, osoba)
            with sesja() as s:
                m = s.get(Meta, o.klucz)
                _wczytaj(o, m.wartosc if m else "")
        return o


def _wczytaj(o: _Osoba, zapis: str) -> None:
    try:
        d = json.loads(zapis or "{}")
        o.nr, o.prosba, o.skrot = (str(d.get(k) or "") for k in ("nr", "prosba", "skrot"))
        o.otwarto, o.strefa, o.en_zapas = (
            float(d.get("otwarto") or 0),
            str(d.get("strefa") or STREFA),
            bool(d.get("en")),
        )
    except (ValueError, TypeError, AttributeError):
        log.warning("biurko: nieczytelny zapis %s", o.klucz)


def _zapisz(o: _Osoba) -> None:
    d = {"zespol": o.zespol, "osoba": o.osoba, "nr": o.nr, "prosba": o.prosba, "otwarto": round(o.otwarto)}
    d |= {"skrot": o.skrot, "strefa": o.strefa, "en": o.en_zapas}
    with sesja() as s:
        s.merge(Meta(klucz=o.klucz, wartosc=json.dumps(d, ensure_ascii=False, separators=(",", ":"))))


def _niedawne() -> list[_Osoba]:
    """Biurka oglądane w ostatnich godzinach, także sprzed restartu."""
    with sesja() as s:
        zapisy = list(s.scalars(select(Meta.wartosc).where(Meta.klucz.startswith(_PRZEDROSTEK))))
    wynik = []
    for zapis in zapisy:
        try:
            d = json.loads(zapis)
            o = _osoba(str(d["zespol"]), str(d["osoba"]))
        except (ValueError, KeyError, TypeError):
            continue
        if o.nr and time.time() - o.otwarto < OTWARTE_S:
            wynik.append(o)
    return wynik


# --- wejście: polecenie „biurko” --------------------------------------------------------------------------------------
def polecenie(a: dict) -> bool | None:
    """Czy wiadomość to samo polecenie Biurka (True: po angielsku). None: zwykła wiadomość, idzie do Kamila."""
    if a.get("type") != "message" or teams.zalaczniki_z(a):
        return None
    tekst = teams.tekst_z_aktywnosci(a)[0].replace("@Kamil", " ")
    return SLOWA.get(tekst.strip(" \n\t\xa0.!?„”\"'").lower())


def wiadomosc(a: dict, kanal: TeamsKanal) -> str | None:
    """Nowa wiadomość z Teams. None: to nie prośba o Biurko."""
    en = polecenie(a)
    zespol, osoba, nr = teams.zespol_z(a), str((a.get("from") or {}).get("id") or ""), str(a.get("id") or "")
    if en is None or not (zespol and osoba and nr) or osoba == (a.get("recipient") or {}).get("id"):
        return None
    prywatna, dziala = _prywatna(a), nowosci.wlaczona("biurko")
    if prywatna and dziala:
        _otworz(a, kanal, zespol, osoba, nr, en)
        return "biurko"
    if not prywatna and not teams.tekst_z_aktywnosci(a)[1]:
        return None  # rozmowa ludzi na kanale, nie do Kamila
    with _blokada:
        teraz = time.monotonic()
        for stara in [x for x, kiedy in _podpowiedziane.items() if teraz - kiedy > NOTA_S]:
            del _podpowiedziane[stara]
        klucz = f"{teams._miejsce_z(a)[0]}:{nr}"
        if klucz in _podpowiedziane:
            return "biurko"
        _podpowiedziane[klucz] = teraz
    rozmowa, watek, _ = teams._miejsce_z(a)
    if prywatna:
        _poznaj(o := _osoba(zespol, osoba), a, en)
        j = _slowa(o)
    else:
        j = slowa_kart.w_jezyku(slowa_kart.Lista(en or _z_wiadomosci(zespol, osoba)))
    tekst = j(TYLKO_PRYWATNIE if dziala else WYLACZONE)
    kanal.odpisz(Miejsce(KANAL, zespol, rozmowa, watek), tekst, None if prywatna else osoba)
    return "biurko"


def _prywatna(a: dict) -> bool:
    r = a.get("conversation") or {}
    return teams._rodzaj_rozmowy(a) == "personal" and not r.get("isGroup") and "@thread" not in str(r.get("id") or "")


def _otworz(a: dict, kanal: TeamsKanal, zespol: str, osoba: str, nr: str, en: bool) -> None:
    """Nowa karta na dole rozmowy, a poprzednia traci przyciski i mówi, gdzie jest nowa."""
    o, rozmowa = _osoba(zespol, osoba), str(a["conversation"]["id"])
    try:
        from openkamil.zespol import zespol as zespol_

        zespol_().zapamietaj(KANAL, zespol, osoba)  # napisała do Kamila, tak samo jak każdą inną wiadomością
    except Exception:  # noqa: BLE001  (bez tego Biurko pokaże zadania jak dla nowej osoby)
        log.warning("biurko: nie zapamiętałem osoby", exc_info=True)
    with o.blokada:
        if o.prosba == nr:
            return
        _poznaj(o, a, en)
        o.czytany, o.nota, o.przerwa_do, o.patrzy_do = None, "", -1e9, -1e9
        stara, o.prosba = o.nr, nr
        try:
            karta, skrot = _karta(kanal, o)
            nowa = kanal._wyslij_karte(Miejsce(KANAL, zespol, rozmowa, nr), karta, _streszczenie(o))
        except Exception as e:  # noqa: BLE001  (osoba dostaje zdanie, co zrobić, a nie ciszę)
            log.warning("biurko: nie wysłałem karty (%s)", type(e).__name__, exc_info=True)
            nowa = None
        if not nowa:
            o.prosba = ""
            kanal._napisz_cicho(rozmowa, _slowa(o)(NIE_POKAZALEM))
            return
        o.nr, o.skrot, o.otwarto, o.zmieniono = nowa, skrot, time.time(), time.monotonic()
        _zapisz(o)
    if stara:
        _zamknij_stara(kanal, o, rozmowa, stara)


def _poznaj(o: _Osoba, a: dict, en: bool | None = None) -> None:
    """Strefa i język z samego zdarzenia: Teams dokłada je do każdej wiadomości i kliknięcia."""
    info = next((e for e in a.get("entities") or [] if e.get("type") == "clientInfo"), {})
    strefa = str(a.get("localTimezone") or info.get("timezone") or "")
    if strefa and (strefa == "UTC" or strefa_tz(strefa) is not UTC):
        o.strefa = strefa
    jezyk = str(a.get("locale") or info.get("locale") or "").lower()
    if en:
        o.en_zapas = True
    elif jezyk:  # angielski Teams w Polsce nic nie mówi o języku osoby
        o.en_zapas = not jezyk.startswith("pl") and o.strefa not in (STREFA, "Poland")
    if en is not None:
        o.en_do = -1e9


# --- kliknięcia -------------------------------------------------------------------------------------------------------
def klik(a: dict, rozmowa: Rozmowa, kanal: TeamsKanal, zwykly: Callable[[dict], dict]) -> dict | None:
    """Kliknięcie na Biurku. None: to przycisk innej karty. `zwykly`: obsługa tego samego przycisku na zwykłej karcie."""
    akcja = (a.get("value") or {}).get("action")
    if a.get("name") != "adaptiveCard/action" or not isinstance(akcja, dict):
        return None  # np. zgoda na plik ma w tym polu samo słowo
    dane, czasownik = akcja.get("data") or {}, str(akcja.get("verb") or "")
    if not isinstance(dane, dict) or not (
        czasownik == BIURKO or (NA_BIURKU in dane and czasownik.startswith(teams.CZASOWNIK))
    ):  # fmt: skip
        return None
    zespol, osoba = teams.zespol_z(a), str((a.get("from") or {}).get("id") or "")
    if not zespol or not osoba:
        return teams.odpowiedz_tekstem("Nie wiem, kto kliknął.")
    o = _osoba(zespol, osoba)
    if not _prywatna(a):
        return teams.odpowiedz_tekstem(_slowa(o)(TYLKO_PRYWATNIE))
    _poznaj(o, a)
    kliknieta = str(a.get("replyToId") or "")
    dane = {k: v for k, v in dane.items() if k != NA_BIURKU}
    sam = czasownik == BIURKO and bool(dane.get("sam"))
    if sam:
        _obejrzane(o)
    elif czasownik == BIURKO:
        _wlasny(dane, o, rozmowa, kanal)
    else:
        nowe = {**a, "value": {**a["value"], "action": {**akcja, "data": dane}}}
        _cudzy(czasownik, dane, o, lambda: zwykly(nowe))
    try:
        with o.blokada:
            if not o.nr and kliknieta and not sam:  # zapis zginął, a karta jest: od teraz odświeżamy tę
                o.nr, o.otwarto = kliknieta, time.time()
                _zapisz(o)
            stara = bool(kliknieta and o.nr and kliknieta != o.nr)
            karta = _nieaktualna(o) if stara else _karta(kanal, o)[0]
    except Exception:  # noqa: BLE001  (działanie już się stało albo nie; o tym mówi nota, karta zostaje)
        log.warning("biurko: nie narysowałem karty po kliknięciu", exc_info=True)
        return teams.odpowiedz_tekstem(o.nota or _slowa(o)(NIE_POKAZALEM))
    if not sam:
        # Odpowiedź na kliknięcie widać tylko do ponownego otwarcia rozmowy, więc zmieniamy też samą wiadomość.
        kanal.w_tle(lambda: _utrwal(kanal, o, kliknieta if stara else ""))
    return teams.odpowiedz_karta(karta)


def _obejrzane(o: _Osoba) -> None:
    """Teams sam prosi o świeży widok, gdy osoba patrzy na kartę: liczy się jak otwarcie."""
    if time.time() - o.otwarto > NOTA_S:
        o.otwarto = time.time()
        _zapisz(o)


def _nota(o: _Osoba, tekst: str) -> None:
    o.nota, o.nota_do = tekst, time.monotonic() + NOTA_S


def _wlasny(dane: dict, o: _Osoba, rozmowa: Rozmowa, kanal: TeamsKanal) -> None:
    akcja, id_ = str(dane.get("akcja") or ""), str(dane.get("id") or "")
    if akcja in (ODSWIEZ, WROC):
        o.czytany, o.nota, o.patrzy_do = None, "", -1e9
    elif akcja in (SZKIC, PYTANIE):
        o.czytany, o.czytany_do, o.nota = (
            (akcja, id_),
            time.monotonic() + CZYTANIE_S,
            "",
        )  # czy ta sprawa jest tej osoby, sprawdza rysowanie
    elif akcja == ZATRZYMAJ and id_.isdigit():
        _zacznij(o, klucz := f"{akcja}:{id_}")
        zrobione, tekst = False, ""
        try:
            r = kolejka.kolejka().zatrzymaj_zlecenie(int(id_), o.kto)
            zrobione, tekst = r.ok, r.tekst
        finally:
            pokaz = _skoncz(o, klucz, zrobione)
        if pokaz:
            _nota(o, tekst)
    elif akcja == ZLEC:
        _nota(o, _zlec(o, id_, rozmowa, kanal))
    elif akcja == WLACZ:
        k = biurko.kto(KANAL, o.zespol, o.osoba)
        _nota(o, specjalisci_gotowi.z_biurka(k, id_, _slowa(o), _po_angielsku(o)))


def _zacznij(o: _Osoba, klucz: str) -> bool:
    """False: ten sam przycisk kliknięto przed chwilą albo tamto kliknięcie jeszcze trwa."""
    teraz = time.monotonic()
    with _blokada:
        for stary in [x for x, kiedy in o.kliki.items() if teraz - kiedy > DRUGI_KLIK_S]:
            del o.kliki[stary]
        pierwszy = klucz not in o.kliki and not o.trwa.get(klucz)
        o.trwa[klucz] = o.trwa.get(klucz, 0) + 1
        return pierwszy


def _skoncz(o: _Osoba, klucz: str, zrobione: bool) -> bool:
    """Czy pokazać odpowiedź na to kliknięcie. Z dwóch naraz działa jedno, niekoniecznie to, które zaczęło, więc odmowa
    („to już zrobione”) ustępuje kliknięciu, które jeszcze trwa albo właśnie dało wynik."""
    with _blokada:
        o.trwa[klucz] -= 1
        if not o.trwa[klucz]:
            del o.trwa[klucz]
        pokaz = zrobione or (klucz not in o.trwa and klucz not in o.kliki)
        if pokaz:
            o.kliki[klucz] = time.monotonic()
        return pokaz


def _cudzy(czasownik: str, dane: dict, o: _Osoba, zwykly: Callable[[], dict]) -> None:
    """Przycisk ze zwykłej karty: działa ta sama funkcja, a jej odpowiedź staje na górze Biurka."""
    tresc = str(dane.get(teams.POLE_UWAGI) or dane.get(teams.POLE_ODPOWIEDZI) or "")
    tresc += "|".join(f"{k}={w}" for k, w in sorted(dane.items()) if k.startswith("pole_") or k == "sam")
    klucz = "|".join((czasownik, *(str(dane.get(k) or "") for k in ("id", "a", "n", "o", "akcja", teams.WYBOR)), tresc))
    szkic = int(dane["id"]) if czasownik == teams.ZATWIERDZ and str(dane.get("id")).isdigit() else None
    if _zacznij(o, klucz) and szkic is not None:
        o.wykonuje.add(szkic)
    r: dict = {}
    try:
        r = zwykly()
    finally:
        zrobione = bool(r) and r.get("type") != teams.ODPOWIEDZ_TEKST
        pokaz = _skoncz(o, klucz, zrobione)
    if not zrobione:
        if pokaz:
            o.wykonuje.discard(szkic)
            _nota(o, str(r.get("value") or ""))
        return
    if szkic is not None and szkic not in o.wykonuje:
        return  # działanie skończyło się w międzyczasie, a wynik wstawił już `po_decyzji`
    if tekst := _z_karty(r.get("value") or {}, czasownik):
        _nota(o, tekst)
    else:
        o.nota = ""


def _z_karty(karta: dict, czasownik: str) -> str:
    """Wynik kliknięcia to pierwszy wiersz karty, którą zwykła obsługa dałaby w rozmowie."""
    pierwszy = (karta.get("body") or [{}])[0]
    if czasownik == teams.PYTANIE and any(b.get("type") == "ActionSet" for b in karta.get("body") or []):
        return ""  # następne pytanie: widać je na Biurku
    tekst = pierwszy.get("text") or "".join(str(r.get("text") or "") for r in pierwszy.get("inlines") or [])
    return biurko.skrot(tekst.replace("**", ""), 700)


def po_decyzji(kanal: TeamsKanal, sz: WidokSzkicu, kto: str) -> None:
    """Zatwierdzenie z Biurka trwało dłużej, niż Teams czeka na odpowiedź: wynik dochodzi zmianą karty."""
    if kto.count(":") < 2:
        return
    _, zespol, osoba = kto.split(":", 2)
    o = _osoba(zespol, osoba)
    if sz.id not in o.wykonuje:
        return
    o.wykonuje.discard(sz.id)
    d = slowa_kart.po_decyzji(sz)
    _nota(o, biurko.skrot(f"{d.emoji} {d.glowa} {d.reszta}", 700))
    _odswiez(kanal, o, zawsze=True)


def _zlec(o: _Osoba, id_: str, rozmowa: Rozmowa, kanal: TeamsKanal) -> str:
    """„Zleć”: nowa wiadomość z zadaniem w tej rozmowie. Podwójne kliknięcie to jedno zadanie."""
    j = _slowa(o)
    k, en = biurko.kto(KANAL, o.zespol, o.osoba), _po_angielsku(o)
    z = specjalisci_gotowi.zadanie(k, id_, en) or next((x for x in biurko_start.zadania(k, en) if x.id == id_), None)
    if z is None:
        return j(NIEAKTUALNE)
    if not biurko_start.pierwszy_raz(o.kto, id_):
        return j(JUZ)
    try:
        dm = kanal._prywatna_z(o.osoba)
        if not dm:
            raise RuntimeError("nie znam rozmowy prywatnej")
        rozmowa.zlec_gotowe(o.zespol, o.osoba, dm, j(NOTA_ZADANIA, z.polecenie), z.polecenie)
    except Exception:  # noqa: BLE001  (nic nie ruszyło: osoba dowiaduje się o tym i może kliknąć jeszcze raz)
        log.warning("biurko: nie zleciłem gotowego zadania", exc_info=True)
        biurko_start.cofnij(o.kto, id_)
        return j(NIE_WYSZLO)
    return j(ZLECONE, z.nazwa)


# --- zmiana karty w miejscu -------------------------------------------------------------------------------------------
def _utrwal(kanal: TeamsKanal, o: _Osoba, stara: str) -> None:
    if stara and (rozmowa := kanal._prywatna_z(o.osoba)):
        _zamknij_stara(kanal, o, rozmowa, stara)
    _odswiez(kanal, o, zawsze=True)


def _zamknij_stara(kanal: TeamsKanal, o: _Osoba, rozmowa: str, nr: str) -> None:
    try:
        kanal.zmien_karte(rozmowa, nr, _nieaktualna(o, z_nota=False), _slowa(o)(NOWSZE))
    except Exception as e:  # noqa: BLE001  (kliknięcie w starą kartę i tak pokaże to zdanie)
        log.info("biurko: poprzednia karta została bez zmian (%s)", type(e).__name__)


def _odswiez(kanal: TeamsKanal, o: _Osoba, zawsze: bool = False) -> bool:
    """True: w rozmowie jest aktualna karta. `zawsze`: po kliknięciu, także gdy widok się nie zmienił."""
    with o.blokada:  # dwa kliknięcia naraz: drugi widok liczy się po pierwszym, więc starszy nie nadpisze nowszego
        rozmowa = kanal._prywatna_z(o.osoba)
        if not o.nr or not rozmowa:
            return False
        try:
            o.puls = biurko.puls() if nowosci.wlaczona("biurko") else None  # po włączeniu karta zmieni się od razu
            o.policzono = time.monotonic()
            karta, skrot = _karta(kanal, o)
            if not zawsze and (skrot == o.skrot or o.czytany is not None):
                return True  # nic nowego albo osoba właśnie pisze w otwartej sprawie
            kanal.zmien_karte(rozmowa, o.nr, karta, _streszczenie(o))
        except teams.BladTeams as e:
            if e.kod in (403, 404):  # osoba usunęła kartę albo zablokowała Kamila: wróci po „biurko”
                log.info("biurko: karty już nie ma (%s)", e.kod)
                o.nr = o.skrot = ""
                _zapisz(o)
            else:
                log.warning("biurko: Teams nie przyjął karty (%s)", e.kod)
                _przerwij(o)
            return False
        except Exception as e:  # noqa: BLE001  (brak sieci: spróbujemy za chwilę, praca Kamila idzie dalej)
            log.warning("biurko: nie odświeżyłem (%s)", type(e).__name__, exc_info=log.isEnabledFor(logging.DEBUG))
            _przerwij(o)
            return False
        o.zmieniono = time.monotonic()
        if skrot != o.skrot:
            o.skrot = skrot
            _zapisz(o)
        return True


def _przerwij(o: _Osoba) -> None:
    o.przerwa_do, o.skrot = time.monotonic() + PRZERWA_S, ""  # Teams nie ma tego widoku, więc następny idzie na pewno


def tik() -> int:
    """Jedno przejście po oglądanych Biurkach. Zwraca, ile widoków liczyliśmy od nowa."""
    kanal = teams.aktywny_kanal()
    if kanal is None or not nowosci.wlaczona("biurko") or not (otwarte := _niedawne()):
        return 0
    puls, ile = biurko.puls(), 0
    for o in otwarte:
        teraz = time.monotonic()
        if teraz < o.przerwa_do or teraz - o.zmieniono < ODSTEP_S:
            continue
        if o.puls == puls and teraz - o.policzono < CISZA_S:
            continue
        ile += 1
        _odswiez(kanal, o)
    return ile


def pilnuj() -> None:
    """Wątek w tle, jeden na program."""
    global _pilnuje

    def petla() -> None:
        while True:
            time.sleep(CO_ILE_S)
            try:
                tik()
            except Exception:  # noqa: BLE001  (np. baza zajęta: następne przejście za chwilę)
                log.warning("biurko: odświeżanie", exc_info=True)

    with _blokada:
        if _pilnuje is None or not _pilnuje.is_alive():
            _pilnuje = threading.Thread(target=petla, name="biurko-teams", daemon=True)
            _pilnuje.start()


# --- język, imiona, miejsca -------------------------------------------------------------------------------------------
def _z_wiadomosci(zespol: str, osoba: str) -> bool:
    return bool(biurko_start.po_angielsku(KANAL, zespol, osoba))


def _po_angielsku(o: _Osoba) -> bool:
    """Język osoby z jej ostatnich wiadomości do Kamila, a u nowej z polecenia albo ustawień Teams."""
    if time.monotonic() >= o.en_do:
        en = biurko_start.po_angielsku(KANAL, o.zespol, o.osoba)
        o.en, o.en_do = o.en_zapas if en is None else en, time.monotonic() + JEZYK_S
    return o.en


def _slowa(o: _Osoba) -> slowa_kart.Slowa:
    return slowa_kart.w_jezyku(slowa_kart.Lista(_po_angielsku(o)))


def _patrzy(o: _Osoba) -> biurko.Kto:
    if o.patrzy is None or o.patrzy.wlasciciel or time.monotonic() > o.patrzy_do:
        o.patrzy, o.patrzy_do = biurko.kto(KANAL, o.zespol, o.osoba), time.monotonic() + JEZYK_S
    return o.patrzy


def _imie(kanal: TeamsKanal, zespol: str, osoba: str | None) -> str | None:
    from openkamil.zespol import zespol as zespol_

    return (kanal.nazwa_osoby(osoba) or zespol_().nazwa(KANAL, zespol, osoba)) if osoba else None


def _miejsce(g: Gdzie | None) -> str:
    """Nazwa kanału albo czatu, z którego jest sprawa. Rozmowa prywatna: nic, bo Biurko jest właśnie w niej."""
    from openkamil.kanaly import teams_historia

    if g is None or "@thread" not in g.rozmowa:
        return ""
    m = teams_historia.miejsce(teams.baza_rozmowy(g.rozmowa))
    return (m.nazwa or "") if m else ""


# --- rysowanie --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class _Rysik:
    """Czym rysujemy: słowa w języku osoby, strefa, imiona i ile wierszy w części (`dziel`: mniej, gdy za duża)."""

    j: slowa_kart.Slowa
    en: bool
    strefa: str
    imie: Callable[[str | None], str | None]
    dziel: int = 1

    def ile(self, najwiecej: int) -> int:
        return max(1, najwiecej // self.dziel)

    def o(self, kiedy: datetime) -> str:
        tam = kiedy.astimezone(strefa_tz(self.strefa))
        return f"{tam:%H:%M}" if tam.date() == datetime.now(tam.tzinfo).date() else f"{tam:%d.%m, %H:%M}"


def _streszczenie(o: _Osoba) -> str:
    return _slowa(o)("Twoje Biurko")


def _nieaktualna(o: _Osoba, z_nota: bool = True) -> dict:
    nota = [teams._surowy((o.nota, True))] if z_nota and o.nota and time.monotonic() < o.nota_do else []
    return teams._karta([*nota, teams._drobny(_slowa(o)(NOWSZE))])


def _karta(kanal: TeamsKanal, o: _Osoba) -> tuple[dict, str]:
    """Karta do wysłania i skrót jej treści (bez godziny w stopce, która zmienia się zawsze)."""
    k, en, dziala = _patrzy(o), _po_angielsku(o), nowosci.wlaczona("biurko")
    r = _Rysik(slowa_kart.w_jezyku(slowa_kart.Lista(en)), en, o.strefa, lambda x: _imie(kanal, o.zespol, x))
    b = biurko.zbierz(k, o.strefa)
    nota = o.nota if time.monotonic() < o.nota_do else ""
    body = _otwarta_sprawa(b, o, r)
    if body is None:
        o.czytany = None
        lista, zaproszenie = biurko_start.zadania(k, en), biurko_start.zaproszenie(k)
        gotowi = specjalisci_gotowi.na_biurku(k, en)
        for dziel in (1, 2, 3, 5, 8):  # limity części mieszczą się na karcie; to tylko bezpiecznik
            body = tresc(b, lista, replace(r, dziel=dziel), zaproszenie, gotowi)
            if _rozmiar(body) < MAX_KARTA:
                break
        if not dziala:
            body = [teams._drobny(r.j(WYLACZONE)), *body]
    if nota:
        body = [_ramka([teams._surowy((nota, True))], styl="emphasis"), *body]
    skrot = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    odswiez = _przycisk(r.j("Odśwież"), ODSWIEZ)
    stopka = _wiersz([teams._drobny(r.j("Stan z {}", r.o(datetime.now(UTC))))], odswiez)
    stopka["separator"] = True
    karta = teams._karta([*body, stopka] if o.czytany is None else body)
    if dziala:  # Teams sam prosi o świeży widok, gdy osoba otwiera rozmowę
        sam = teams._wykonaj(r.j("Odśwież"), BIURKO, {"akcja": ODSWIEZ, "sam": True, NA_BIURKU: 1})
        karta["content"]["refresh"] = {"action": sam, "userIds": [o.osoba]}
    return karta, skrot


def _rozmiar(body: list[dict]) -> int:
    return len(json.dumps(body, ensure_ascii=False).encode())


def tresc(
    b: Biurko,
    zadania_: list[zadania_start.Zadanie],
    r: _Rysik,
    zaproszenie: str | None = None,
    gotowi: specjalisci_gotowi.NaBiurku | None = None,
) -> list[dict]:
    """Od tego, co czeka na osobę, po gotowe zadania. Części bez treści nie ma; nowa osoba widzi tylko, od czego
    zacząć."""
    if b.puste:
        gora = [
            _naglowek(r.j("Od czego zaczniemy?"), duzy=True),
            teams._naglowek(r.j("Kliknij gotowe zadanie albo napisz tutaj własnymi słowami, co mam zrobić.")),
        ]
    else:
        gora = [_naglowek(r.j("Twoje Biurko"), duzy=True)]
    return [*gora, *_czeka(b, r), *_prosby(b, r), *_praca(b, r), *_stale(b, r), *_gotowe(b, r),
            *_start(b, zadania_, r, gotowi), *_dzialaja(gotowi, r), *_gotowi(gotowi, r), *_zaproszenie(zaproszenie, r)]  # fmt: skip


def _naglowek(tekst: str, duzy: bool = False) -> dict:
    return {
        "type": "TextBlock",
        "text": tekst,
        "wrap": True,
        "weight": "Bolder",
        "size": "Large" if duzy else "Medium",
        **({} if duzy else {"separator": True, "spacing": "Large"}),
    }


def _ramka(elementy: list[dict], styl: str | None = None) -> dict:
    r: dict = {"type": "Container", "items": elementy}
    return {**r, "style": styl} if styl else {**r, "separator": True}


def _przycisk(tytul: str, akcja: str, id_: object = None, styl: str | None = None) -> dict:
    dane = {"akcja": akcja, NA_BIURKU: 1} | ({} if id_ is None else {"id": str(id_)})
    return teams._wykonaj(tytul, BIURKO, dane, styl)


def _na_biurko(akcje: list[dict]) -> list[dict]:
    """Przyciski ze zwykłej karty z dopiskiem, że kliknięto je na Biurku."""
    akcje = copy.deepcopy(akcje)
    for x in akcje:
        if x.get("type") == "Action.Execute":
            x["data"] = {**x["data"], NA_BIURKU: 1}
        elif x.get("type") == "Action.ShowCard":
            x["card"]["actions"] = _na_biurko(x["card"].get("actions") or [])
    return akcje


def _wiersz(tekst: list[dict], przycisk: dict | None = None) -> dict:
    if przycisk is None:
        return {"type": "Container", "items": tekst}
    return {
        "type": "ColumnSet",
        "columns": [
            {"type": "Column", "width": "stretch", "items": tekst, "verticalContentAlignment": "Center"},
            {
                "type": "Column",
                "width": "auto",
                "items": [{"type": "ActionSet", "actions": [przycisk]}],
                "verticalContentAlignment": "Center",
            },
        ],
    }


def _drobne(*kawalki: str) -> list[dict]:
    """Drobny druk z cudzymi słowami (imiona, nazwy), więc bez Markdownu."""
    tekst = " · ".join(x for x in kawalki if x)
    return [teams._surowy(tekst, maly=True)] if tekst else []


def _jeszcze(r: _Rysik, ile: int, wzor: str = "I jeszcze {}.") -> list[dict]:
    return _drobne(r.j(wzor, ile)) if ile > 0 else []


def _tytul(tytul: str, r: _Rysik) -> str:
    return r.j(tytul) if tytul == "bez treści" else ludzki(None, tytul)


def _czeka(b: Biurko, r: _Rysik) -> list[dict]:
    if not b.zgody and not b.sprawy:
        return [] if b.puste else _drobne(r.j("Nic nie czeka na Twoją decyzję."))
    zgody, sprawy = b.zgody[: r.ile(MAX_SZKICOW)], b.sprawy[: r.ile(MAX_SPRAW)]
    return [
        _naglowek(r.j("Czeka na Ciebie")),
        *(_ramka(_szkic(z)) for z in zgody),
        *_jeszcze(
            r,
            len(b.zgody) - len(zgody),
            "I jeszcze {} do zatwierdzenia. Pokażą się tutaj, gdy zdecydujesz o tych.",
        ),
        *(_ramka(_sprawa(s, r)) for s in sprawy),
        *_jeszcze(r, len(b.sprawy) - len(sprawy)),
    ]


def _szkic(z: biurko.Zgoda) -> list[dict]:
    """Szkic do zgody, z przyciskami swojej karty. Długiego nie zatwierdza się w ciemno: najpierw otwiera się całość."""
    sz, karta = z.szkic, teams.karta_zgody(z.szkic)["content"]
    j, podglad, body = slowa_kart.w_jezyku(sz), slowa_kart.podglad(sz), karta["body"][1:]  # bez „Czeka na zgodę”
    if len(podglad) > MAX_PODGLAD:
        poczatek = {
            "type": "Container",
            "style": "emphasis",
            "items": [teams._surowy(*slowa_kart.z_pogrubieniem(sz, podglad[:MAX_PODGLAD].rsplit(None, 1)[0] + "…"))],
        }
        body = [poczatek if x["type"] == "Container" else x for x in body]
        akcje = [_przycisk(j("Przeczytaj całość i zdecyduj"), SZKIC, sz.id, "positive")]
    else:
        # „Popraw” z polem do pisania otwiera szkic osobno.
        akcje = [
            _przycisk(x["title"], SZKIC, sz.id) if x["type"] == "Action.ShowCard" else x
            for x in _na_biurko(karta["actions"])
        ]
    return [*body[:-1], *_drobne(_miejsce(z.gdzie)), {"type": "ActionSet", "actions": akcje}]


def _sprawa(s: biurko.Sprawa, r: _Rysik) -> list[dict]:
    if s.rodzaj == "przerwane":
        tekst = [
            teams._surowy((r.j("Przerwane, zanim skończyłem"), True)),
            teams._surowy(_tytul(s.tytul, r)),
            *_drobne(_miejsce(s.gdzie)),
        ]
        dokoncz = teams._wykonaj(r.j("Dokończ"), teams.DOKONCZ, {"id": str(s.zlecenie)})
        return [_wiersz(tekst, _na_biurko([dokoncz])[0])]
    if s.rodzaj == "pomoc":
        karta = teams.karta_prosby(s.karta)["content"]
        return [
            *karta["body"],
            *_drobne(_miejsce(s.gdzie)),
            {"type": "ActionSet", "actions": _na_biurko(karta["actions"])},
        ]
    if s.karta.formularz and s.karta.biezace is not None:  # pola są w otwartej sprawie, na liście samo „Wypełnij”
        j = slowa_kart.w_jezyku(s.karta)
        tekst = [teams._surowy((s.karta.tytul, True)), *_drobne(slowa_kart.licznik_pytan(s.karta), _miejsce(s.gdzie))]
        return [_wiersz(tekst, _przycisk(j("Wypełnij"), PYTANIE, s.karta.id))]
    j, body = slowa_kart.w_jezyku(s.karta), []
    for x in teams.karta_pytan(s.karta)["content"]["body"]:
        if x["type"] == "ActionSet":
            if gotowe := [y for y in x["actions"] if "o" in y["data"]]:
                wlasne = _przycisk(j("Odpowiedz własnymi słowami"), PYTANIE, s.karta.id)
                body.append({"type": "ActionSet", "actions": [*_na_biurko(gotowe), wlasne]})
        elif not x["type"].startswith("Input."):
            body.append(x)
    return [*body, *_drobne(_miejsce(s.gdzie))]


def _otwarta_sprawa(b: Biurko, o: _Osoba, r: _Rysik) -> list[dict] | None:
    """Jedna sprawa w całości, z polem do pisania. None: nic nie otwarto albo ta sprawa już nie czeka na tę osobę."""
    if o.czytany is None or time.monotonic() > o.czytany_do:
        return None
    rodzaj, id_ = o.czytany
    karta = None
    if rodzaj == SZKIC:
        sz = next((z.szkic for z in b.zgody if str(z.szkic.id) == id_), None)
        karta = teams.karta_zgody(sz) if sz else None
    elif rodzaj == PYTANIE:
        a = next((s.karta for s in b.sprawy if s.rodzaj == "pytanie" and s.karta.id == id_), None)
        karta = teams.karta_pytan(a) if a else None
    if karta is None:
        return None
    body = copy.deepcopy(karta["content"]["body"])
    for x in body:
        if x["type"] == "ActionSet":
            x["actions"] = _na_biurko(x["actions"])
    akcje = karta["content"]["actions"]
    if rodzaj == SZKIC and len(slowa_kart.podglad(sz)) <= MAX_PODGLAD:
        # Cały szkic było widać już na Biurku, a osoba kliknęła „Popraw”: od razu pole i jeden przycisk.
        for popraw in [x["card"] for x in akcje if x["type"] == "Action.ShowCard"]:
            body, akcje = [*body[:-1], *copy.deepcopy(popraw["body"])], popraw["actions"]
    if akcje:
        body.append({"type": "ActionSet", "actions": _na_biurko(akcje)})
    return [*body, {"type": "ActionSet", "separator": True, "actions": [_przycisk(r.j("Wróć do Biurka"), WROC)]}]


def _prosby(b: Biurko, r: _Rysik) -> list[dict]:
    if not b.prosby:
        return []
    imie, prosby = r.imie(b.kto.wlasciciel), b.prosby[: r.ile(MAX_PROSB)]
    return [
        _naglowek(r.j("Czeka na zgodę")),
        *_drobne(
            r.j("O tych prośbach decyduje {}, bo pracuję na koncie AI tej osoby.", imie)
            if imie
            else r.j("O tych prośbach decyduje osoba, która mnie podłączyła.")
        ),
        *(_wiersz([teams._surowy(_tytul(p.tytul, r)), *_drobne(_miejsce(p.gdzie))]) for p in prosby),
        *_jeszcze(r, len(b.prosby) - len(prosby)),
    ]


def _dla(r: _Rysik, osoba: str | None) -> str:
    imie = r.imie(osoba)
    return r.j("dla {}", imie) if imie else ""


def _praca(b: Biurko, r: _Rysik) -> list[dict]:
    if not b.praca:
        return []
    j, prace = r.j, b.praca[: r.ile(MAX_PRACY)]
    wynik = [_naglowek(j("Teraz robię" if any(p.stan != "czeka" for p in b.praca) else "W kolejce"))]
    for p in prace:
        if p.na_konto:
            stan = j("czeka na połączenie konta AI")
        elif p.nie_przed:
            stan = j("ruszy po {}", r.o(p.nie_przed))
        elif p.stan == "czeka":
            stan = j("czeka w kolejce")
        elif p.stan == "oddaje":
            stan = j("gotowe, wysyłam wynik")
        else:
            stan = j("pracuję od {}", r.o(p.od)) if p.od else j("pracuję")
        tekst = [teams._surowy(_tytul(p.tytul, r)), *_drobne(stan, _dla(r, p.dla), _miejsce(p.gdzie))]
        wynik.append(_wiersz(tekst, _przycisk(j("Zatrzymaj"), ZATRZYMAJ, p.id) if p.zatrzymam else None))
    return wynik + _jeszcze(r, len(b.praca) - len(prace), "I jeszcze {} w kolejce.")


def _stale(b: Biurko, r: _Rysik) -> list[dict]:
    if not b.stale:
        return []
    from openkamil.rutyny import teams_rutyn
    from openkamil.rutyny.slack_rutyn import opis

    wynik, stale = [_naglowek(r.j("Stałe zadania"))], b.stale[: r.ile(MAX_STALYCH)]
    for w in stale:
        przelacz = teams_rutyn._przyciski(w, r.en)["actions"][0]  # Wstrzymaj albo Wznów, bez Usuń
        tekst = [
            teams._surowy((ludzki(None, str(w["nazwa"]))[:300], True)),
            *_drobne(ludzki(None, opis(w, r.en))[:600]),
        ]
        wynik.append(_wiersz(tekst, _na_biurko([przelacz])[0]))
    reszta = len(b.stale) - len(stale)
    return wynik + _jeszcze(r, reszta, "I jeszcze {}. Napisz „pokaż moje stałe zadania”, żeby zobaczyć wszystkie.")


def _gotowe(b: Biurko, r: _Rysik) -> list[dict]:
    if not b.gotowe:
        return []
    wynik, gotowe = [_naglowek(r.j("Dzisiaj gotowe"))], b.gotowe[: r.ile(MAX_GOTOWYCH)]
    for g in gotowe:
        pliki = ""
        if g.pliki:
            wiecej = f" +{len(g.pliki) - MAX_PLIKOW}" if len(g.pliki) > MAX_PLIKOW else ""
            pliki = r.j("pliki: {}", ", ".join(n[:120] for n in g.pliki[:MAX_PLIKOW]) + wiecej)
        szczegoly = (r.o(g.kiedy), _dla(r, g.dla), r.j("wysłane mailem") if g.mailem else "", pliki, _miejsce(g.gdzie))
        wynik.append(_wiersz([teams._surowy(_tytul(g.tytul, r)), *_drobne(*szczegoly)]))
    return wynik + _jeszcze(r, len(b.gotowe) - len(gotowe))


def _do_zlecenia(z: zadania_start.Zadanie, r: _Rysik) -> dict:
    return _wiersz(
        [teams._surowy((z.nazwa, True)), *_drobne(ludzki(None, z.wynik))], _przycisk(r.j("Zleć"), ZLEC, z.id)
    )


def _start(
    b: Biurko, zadania_: list[zadania_start.Zadanie], r: _Rysik, gotowi: specjalisci_gotowi.NaBiurku | None
) -> list[dict]:
    wynik = [] if b.puste else [_naglowek(r.j("Zacznij jednym kliknięciem"))]
    if not b.kto.jest_wlascicielem and b.kto.wlasciciel:
        imie = r.imie(b.kto.wlasciciel)
        wynik += _drobne(
            r.j("Pracuję tu na koncie AI {}, więc najpierw zapytam o zgodę tę osobę.", imie)
            if imie
            else r.j("Pracuję tu na koncie AI innej osoby, więc najpierw zapytam ją o zgodę.")
        )
    for nazwa, proby in gotowi.nowi if gotowi else ():
        wynik += [*_drobne(r.j(specjalisci_gotowi.NA_PROBE, nazwa)), *(_do_zlecenia(z, r) for z in proby)]
    if gotowi and gotowi.nowi:
        wynik += _drobne(r.j(specjalisci_gotowi.INNE_ZADANIA))
    return [*wynik, *(_do_zlecenia(z, r) for z in zadania_[: zadania_start.ILE])]


def _dzialaja(gotowi: specjalisci_gotowi.NaBiurku | None, r: _Rysik) -> list[dict]:
    """Kto już pracuje, jak go zawołać, zmienić i wyłączyć. Zostaje także po dniach próby."""
    if not gotowi or not (gotowi.dzialaja or gotowi.wylaczeni):
        return []
    sg, ludzie = specjalisci_gotowi, gotowi.dzialaja[: r.ile(specjalisci_gotowi.NA_LISCIE)]
    return [
        _naglowek(r.j(sg.TWOI)),
        *(
            _wiersz([teams._surowy((x.nazwa if x.wspolny else r.j(sg.TYLKO_TY, x.nazwa), True)), *_drobne(x.rola)])
            for x in ludzie
        ),
        *_jeszcze(r, len(gotowi.dzialaja) - len(ludzie), sg.WIECEJ_LUDZI),
        *(_drobne(sg.jak_z_nimi(gotowi.dzialaja, r.j)) if gotowi.dzialaja else []),
        *(_drobne(sg.jak_wroca(gotowi.wylaczeni, r.j)) if gotowi.wylaczeni else []),
    ]


def _gotowi(gotowi: specjalisci_gotowi.NaBiurku | None, r: _Rysik) -> list[dict]:
    """Role do włączenia. Kto ma już specjalistę, wie, co to jest: dostaje same przyciski."""
    if not gotowi or not gotowi.do_wlaczenia:
        return []
    glowa = [_naglowek(r.j(specjalisci_gotowi.TYTUL)), *_drobne(r.j(specjalisci_gotowi.CO_TO))]
    role = [(w.klucz, w.tresc(r.en)) for w in gotowi.do_wlaczenia]
    if gotowi.pierwsi:
        return glowa + [
            _wiersz([teams._surowy((t.nazwa, True)), *_drobne(t.opis)], _przycisk(r.j("Włącz"), WLACZ, klucz))
            for klucz, t in role
        ]
    guziki = [_przycisk(r.j("Włącz: {}", t.nazwa), WLACZ, klucz) for klucz, t in role]
    return [*glowa, {"type": "ActionSet", "actions": guziki}]


def _zaproszenie(adres: str | None, r: _Rysik) -> list[dict]:
    if not adres:
        return []
    polacz = {"type": "Action.OpenUrl", "title": r.j("Połącz swoje AI"), "url": adres}
    pytanie = r.j("Chcesz, żebym pracował od razu, na Twoim koncie Claude albo ChatGPT?")
    return [{**_wiersz([teams._naglowek(pytanie)], polacz), "separator": True}]
