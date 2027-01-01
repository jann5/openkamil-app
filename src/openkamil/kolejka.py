"""Trwała kolejka zleceń: kilka zleceń naraz, po równo między osobami, wznowienie po restarcie.

Każde zlecenie z rozmowy (Slack, Teams) trafia najpierw do tabeli `zlecenia`, a dyspozytor (jeden wątek w tle)
rusza je, gdy jest wolne miejsce:
- naraz pracuje najwyżej `naraz` zleceń na całym komputerze (zależnie od pamięci RAM); na jednym koncie AI
  pilnuje tego dodatkowo kolejka konta w wykonawcy;
- przy wolnym miejscu pierwsze idzie zlecenie osoby, która ma teraz najmniej zleceń w toku (po równo), a przy
  remisie najstarsze;
- po restarcie aplikacji zlecenie przerwane w trakcie rusza jeszcze raz samo, skądkolwiek przyszło (komunikator,
  okno, telefon, rutyna), chyba że program zniknął w chwili, gdy działanie wychodziło na zewnątrz (wtedy nie wiemy,
  czy doszło, i Kamil mówi to wprost) albo człowiek je zatrzymał. Po trzech próbach też się poddaje.

Bez `start()` (testy, narzędzia) kolejki nie ma, a rdzeń rozmowy uruchamia zlecenia jak dawniej, od razu w wątku."""

from __future__ import annotations

import itertools
import json
import logging
import os
import shutil
import threading
import time
from collections import Counter
from collections.abc import Callable, Collection
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import delete, or_, select, update

from openkamil import (
    czekajace_karty,
    dostep_na_starcie,
    jezyk_wybrany,
    karty_po_restarcie,
    kolejka_bloki,
    kolejka_zgody,
    komputer,
    konto_czeka,
    naprawy,
    nowosci,
    oddawanie,
    pamiec_procesow,
    po_tle,
    po_zgodzie,
    powtorki,
    pytania,
    szkice,
    uwaga,
    zlecenia_okna,
)
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic, ZlecenieWKolejce
from openkamil.jezyk import pisze_po_angielsku
from openkamil.jezyk_okna import po_angielsku
from openkamil.przerwanie import BRAK_KONTA, KONTO, LIMIT, PLATNOSC, Przerwanie, godzina
from openkamil.rozmowa import przytoczone
from openkamil.rozmowa.model import AKCJA_DOKONCZ, Miejsce, Nagranie, Odpowiedz, Przycisk, Wpis, Zlecenie
from openkamil.rozmowa.spoznienie import po_przerwie
from openkamil.sterowanie import Sterowanie, Zmiana, slowa_z_reszty, zadanie_z_reszty

if TYPE_CHECKING:
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

CZEKA, PRACUJE, GOTOWE, BLAD, PRZERWANE = "czeka", "pracuje", "gotowe", "blad", "przerwane"
ZATRZYMANE = "zatrzymane"
STOP = "zatrzymal_czlowiek"  # w `dane`: „Zatrzymaj” w trakcie pracy, której koniec może nie zdążyć się zapisać
POSTEP = "postep"  # wiadomość o postępie i przepracowany czas
PROGRAMY_ODDANE = "programy_oddane"  # w `dane`: opisy programów w tle, których wynik ma już osobne zlecenie
NOTA_PROGRAMY_ODDANE = (
    "Te programy w tle, które uruchomiłeś w tym zleceniu, już się skończyły, a ich wynik obsługuje osobne zlecenie w "
    "tym wątku: {opisy}. Nie uruchamiaj ich drugi raz, nie czekaj na nie i nie pisz o ich wyniku. Dokończ tylko resztę."
)
W_OKNIE = "w_oknie"  # kopia zlecenia, które okno albo telefon robi teraz same (zlecenia_okna.py)
ODDAJE = "oddaje"  # praca skończona, a komunikator nie przyjął odpowiedzi: czeka na łącze (oddawanie.py)
CZEKA_NA_OSOBE = "czeka_na_osobe"  # wynik zadania innej osoby: czeka, aż będzie można do niej pisać prywatnie
CO_SPRAWDZAC_OSOBE_S = 3600  # tak często sprawdzamy to sami; jej prywatna wiadomość budzi wynik od razu
MAX_PROB = 3
ZAPAS_LIMIT_S = 60  # minuta zapasu po godzinie odnowienia podanej przez dostawcę
DLUGIE_CZEKANIE_S = 24 * 3600  # od tylu mówimy też o szybszej drodze (konto zapasowe)
MAX_CZEKANIA_S = 8 * 24 * 3600  # najdłuższe okno limitu to tydzień; dalsza godzina to błędny odczyt
MAX_CZEKAN = 12  # ile razy zlecenie może stanąć, zanim poprosimy osobę o „Dokończ”
PRZERWANE_DNI = 3  # tak długo aplikacja proponuje „Dokończ” przy przerwanym zleceniu z komunikatora
KONTO_PONOWNIE_S = 300  # konto wygląda na połączone, a i tak odrzuca pracę: tyle co najmniej do kolejnej próby
KONTO_CO = 15.0  # co ile sekund sprawdzamy, czy konto AI czekających zleceń jest już połączone
MAX_NA_KONTO_S = 7 * 24 * 3600  # tyle zlecenie samo czeka na połączenie konta AI
TIK = 1.0  # co ile sekund dyspozytor sprawdza kolejkę bez budzenia
SYGNAL_CO = 30.0  # co ile sekund odświeżamy sygnał życia zleceń w toku

W_KOLEJCE = "Mam to. Pracuję teraz nad innymi zleceniami; to jest w kolejce jako nr {nr} i zacznę, gdy tylko zwolni się miejsce."
PRZEPUSZCZAM = "Na chwilę oddaję miejsce innej prośbie, która czeka. Wracam do tego zadania, gdy tylko się zwolni."
PRZERWA_MAX_S = 30 * 60  # tyle najdłużej długa praca ustępuje nowym zleceniom, zanim dostanie miejsce przed nimi
NOTA_PO_RESTARCIE = (
    "Poprzednia próba tego zlecenia została przerwana przez ponowne uruchomienie aplikacji. Dokończ je. "
    "Zanim coś zapiszesz, utworzysz albo przygotujesz do wysłania, sprawdź, czy nie zostało to już zrobione "
    "w poprzedniej próbie, i nie rób tego drugi raz. O samym uruchomieniu nie pisz: po prostu dokończ."
)
PRZERWANE_SZKIC = (
    "Ponowne uruchomienie przerwało mnie w trakcie działania i nie wiem, czy doszło do skutku, więc sam go nie "
    "powtórzę. Sprawdź to i napisz tutaj „dokończ”, a zrobię resztę."
)
PRZERWANE_KARTA = (  # karta, po której nowa próba nie poznałaby, że to jej własna (`_karty_bez_numeru`)
    "Coś do zatwierdzenia jest już przygotowane, więc po ponownym uruchomieniu nie powtarzam pracy sam. "
    "Napisz tutaj „dokończ”, a zrobię resztę."
)
NIEPOTWIERDZONE = "powiadomienie_niepotwierdzone"  # w `dane`: nie wiemy, czy słowo o przerwaniu doszło
PRZERWANE_PROBY = (
    "Nie dokończyłem tego: aplikacja kilka razy uruchomiła się ponownie w trakcie pracy. "
    "Napisz tutaj, jeśli mam spróbować jeszcze raz."
)
NOTA_DOKONCZ = (
    "Poprzednia próba tego zlecenia została przerwana (restart aplikacji albo problem z kontem AI), a osoba "
    "kliknęła „Dokończ”. Zacznij od sprawdzenia, co już zrobiono: pliki, wpisy, wiadomości i szkice czekające na "
    "zatwierdzenie z tej próby. Nie powtarzaj tego. Zrób tylko resztę i na końcu powiedz, co było już gotowe, a co "
    "dopiero teraz zrobiłeś."
)
USTERKA = (
    "Nie skończyłem jeszcze tego zlecenia. Coś zepsuło się po mojej stronie. Kliknij „Dokończ”, a sprawdzę, co jest "
    "już zrobione, i zrobię resztę."
)
USTERKA_RUTYNY = (
    "Nie skończyłem tego stałego zadania. Coś zepsuło się po mojej stronie. Uruchom je jeszcze raz z listy."
)
NOTA_WZNOW = (
    "Osoba zatrzymała albo wstrzymała to zlecenie w trakcie, a teraz prosi, żeby iść dalej. Zacznij od sprawdzenia, co już zrobiono: pliki, "
    "wpisy, wiadomości i szkice czekające na zatwierdzenie z tej próby. Nie powtarzaj tego. Zrób tylko resztę i na końcu "
    "powiedz, co było już gotowe, a co dopiero teraz zrobiłeś."
)
NOTA_JESZCZE_RAZ = (
    "Aplikacja wróciła do wcześniejszej kopii danych, a osoba kliknęła „Zleć jeszcze raz”. Kamil mógł już to zlecenie "
    "zacząć albo skończyć, a zapisu z tego czasu nie ma. Zacznij od sprawdzenia odczytem, co już jest: wysłane "
    "wiadomości, wpisy, wydarzenia i pliki. Tego, co jest zrobione, nie rób drugi raz. Na końcu powiedz, co było już "
    "gotowe, a co zrobiłeś teraz."
)
PO_KOPII = "Wróciłem do wcześniejszej kopii danych, więc zamknąłem to zlecenie:\n„{tekst}”\n\n"
PO_KOPII_MOGLO = (
    "Coś mogło już wyjść, a ja nie mam o tym zapisu. Jeśli czegoś brakuje, kliknij „Zleć jeszcze raz” albo napisz to "
    "tutaj. Każdą wysyłkę najpierw pokażę Ci do zatwierdzenia."
)
PO_KOPII_NIC = (
    "Nie zacząłem go, więc nic nie wyszło. Kliknij „Zleć jeszcze raz” albo napisz to tutaj, a zrobię je od początku."
)
MOGLO, NIC = "moglo", "nic"  # `po_kopii` w danych zlecenia zamkniętego po powrocie do kopii danych
ETYKIETA_JESZCZE_RAZ = "Zleć jeszcze raz"
JESZCZE_RAZ_OK = "Zlecone jeszcze raz. Wynik przyjdzie w tym samym wątku."
DOKONCZ_OK = "Dokańczam. Za chwilę dam znać w wątku."
DOKONCZ_TYLKO_ZLECAJACY = "Dokończyć to zlecenie może tylko osoba, która je zleciła."
DOKONCZ_TRWA = "To zlecenie już trwa albo czeka w kolejce."
DOKONCZ_NIE_TEN_STAN = "To zlecenie nie jest przerwane, więc nie ma czego dokańczać. Napisz tutaj, czego potrzebujesz."
DOKONCZ_RUTYNA = "To uruchomienie stałego zadania. Ruszy ponownie o następnej porze albo uruchom je z listy zadań."
ETYKIETA_DOKONCZ = "Dokończ"
ETYKIETA_WZNOW = "Wznów"
WZNOWIONE = "Wracam do tego zlecenia. Wynik przyjdzie w tym samym wątku."
NAJPIERW = "Wezmę to jako następne z Twoich zleceń."
NAJPIERW_TRWA = "Już nad tym pracuję."
SKONCZONE = "To zlecenie już się zakończyło."
NIE_TERAZ = "Nie udało mi się tego teraz zmienić. Kliknij jeszcze raz."
NAJPIERW_TYLKO_ZLECAJACY = "Kolejność może zmienić tylko osoba, która to zleciła."
ZATRZYMANE_PRZED = "Zatrzymane na Twoją prośbę: nie zacząłem tego zlecenia i już nie zacznę."
ZATRZYMANE_CZEKAJACE = "Zatrzymane na Twoją prośbę: nie wrócę już do tego zlecenia. To, co było gotowe, zostaje."
ZATRZYMUJE = "Zatrzymuję to zlecenie. Za kilka sekund przestanę nad nim pracować."
WSTRZYMUJE = "Wstrzymuję to zlecenie. Za kilka sekund stanę, a „dalej” je wznowi."
WSTRZYMANE_PRZED = "Wstrzymałem to zlecenie, zanim zacząłem. Napisz „dalej”, a ruszę."
# Klucz w `dane`: praca stoi po „czekaj” i wraca na „dalej”, także po pytaniach obok.
KLUCZ_WSTRZYMANE = "wstrzymane"
# Klucz w `dane`: opisy programów w tle, które „czekaj” zgasiło w połowie. „dalej” mówi o nich modelowi.
PRZY_PAUZIE = "przy_pauzie"
# Klucz w `dane` wiersza programu zgaszonego razem z jego zleceniem: „dalej” wraca do zlecenia, nie do niego.
ZGASZONY = "zgaszony"
# Klucz w `dane`: wiadomości z przyciskiem powrotu („Wznów”, „Dokończ”), który znika, gdy praca ruszy inną drogą.
PRZYCISKI = "przyciski"
NOTA_PO_PAUZIE = (
    "Przy wstrzymaniu stanęły w połowie programy w tle: {opisy}. Uruchom od nowa te, które są jeszcze potrzebne; "
    "gotowych kroków, wysyłek ani zapisów nie powtarzaj."
)
WZNOWIENIE_SLOWEM = timedelta(hours=24)  # starszej pracy samo „dalej” nie budzi
ZATRZYMANE_W_TLE = "Zatrzymane na Twoją prośbę: program działający w tle jest wyłączony. Nie wrócę do tego zadania."
JUZ_ZATRZYMANE = "To zlecenie jest już zatrzymane."
NIE_MA = "Nie znalazłem tego zlecenia."
JUZ_SKONCZONE = "To zlecenie już się zakończyło, więc nie ma czego zatrzymywać."
TYLKO_ZLECAJACY = "Zatrzymać to zlecenie może tylko osoba, która je zleciła."
NIE_TUTAJ = (
    "To zlecenie prowadzi inne uruchomienie aplikacji Kamila, więc stąd nie mogę go zatrzymać. "
    "Spróbuj za chwilę jeszcze raz."
)
# Klucz w `dane` zlecenia: wiadomości dopisane w trakcie, które mają ten sam znak pracy (⏳) co zlecenie. Przyjęcia
# dopisku nie potwierdzamy słowami: znak mówi, że doszedł, a resztę Kamil pisze sam, gdy jest o czym.
ZNAKI = "znaki"
PO_PRACACH = "po_pracach"  # w `dane`: numery prac, po których to czekające zlecenie dopiero rusza
PO_PRACACH_MAX_S = 15 * 60  # dłużej na nie nie czeka (np. tamta praca stoi na limicie konta AI)


def przycisk_dokoncz(id_: int) -> Przycisk:
    """Przycisk „Dokończ” pod komunikatem o przerwanym zleceniu (komunikator bez przycisków akcji pokazuje sam tekst)."""
    return Przycisk(ETYKIETA_DOKONCZ, akcja=AKCJA_DOKONCZ, wartosc=str(id_))


def przycisk_wznow(id_: int) -> Przycisk:
    """Pod zatrzymanym zleceniem. Ta sama akcja co „Dokończ”: `dokoncz_zlecenie` poznaje po stanie, skąd ma wrócić."""
    return Przycisk(ETYKIETA_WZNOW, akcja=AKCJA_DOKONCZ, wartosc=str(id_))


def przycisk_jeszcze_raz(id_: int) -> Przycisk:
    """Ta sama akcja co „Dokończ”: `dokoncz_zlecenie` samo rozpoznaje zlecenie zamknięte po powrocie do kopii."""
    return Przycisk(ETYKIETA_JESZCZE_RAZ, akcja=AKCJA_DOKONCZ, wartosc=str(id_))


def zamknij_po_kopii(w: ZlecenieWKolejce, co: str) -> dict:
    """Zlecenie sprzed kopii danych nie rusza samo. `zakonczono` zostaje puste, więc autor dostaje wiadomość tam, gdzie
    zlecał (prywatne tylko prywatnie), gdy komunikator się podłączy. Numer z dopiskiem pilnuje kart (powtorki.py)."""
    from openkamil import powtorki

    d = json.loads(w.dane)
    ciag = (d.get("ciag") or _nowy_ciag(w) or "").removeprefix(powtorki.PO_KOPII)
    d.update(po_kopii=co, ciag=powtorki.PO_KOPII + ciag if co == MOGLO else ciag or None)
    tresc = _skrot(d.get("slowa") or d.get("tekst"), 300)
    w.stan, w.zakonczono, w.dane = PRZERWANE, None, json.dumps(d, ensure_ascii=False)
    w.blad = PO_KOPII.format(tekst=tresc) + (PO_KOPII_MOGLO if co == MOGLO else PO_KOPII_NIC)
    return d


# Pory stałego zadania, które przepadły: powód (w `dane` zlecenia) i zdanie przy najbliższym wyniku.
BEZ_KAMILA, W_TRAKCIE, NA_KONTO = "bez_kamila", "w_trakcie", "na_konto"
POMINIETE = {
    BEZ_KAMILA: "(Pominięte kolejne pory tego zadania: {ile}, bo nie mogłem wtedy pracować.)",
    W_TRAKCIE: "(Pominięte pory tego zadania: {ile}, bo poprzednie uruchomienie jeszcze trwało.)",
    NA_KONTO: "(Pominięte pory tego zadania: {ile}, bo poprzednie uruchomienie czekało na konto AI.)",
}


def po_ludzku(tekst: str, zl: Zlecenie, *, podpis: bool = False, teraz: str = "") -> str:
    """Wiadomość programu w języku osoby, która zlecała. Krótkie „ok” nie zdradza języka: wtedy jej wcześniejsze słowa."""
    return po_angielsku(tekst, podpis) if zleca_po_angielsku(zl, teraz) else tekst


def zleca_po_angielsku(zl: Zlecenie, teraz: str = "") -> bool:
    """Język zlecenia: ten sam na karcie, w liczniku pracy i w wiadomościach programu. `teraz`: to, co osoba właśnie
    napisała (dopisek, także z innego wątku): odpowiadamy w języku tej wiadomości, o ile osoba nie wybrała swojego."""
    if (wybrany := jezyk_wybrany.wybrany(f"{zl.miejsce.kanal}:{zl.miejsce.zespol}:{zl.zlecajacy}")) is not None:
        return wybrany
    wczesniejsze = (x.tekst for x in zl.historia if x.autor == zl.zlecajacy and not x.od_kamila)
    # Cudza treść w zleceniu (przekazana, oddana Kamilowi) nie zmienia języka osoby, która je daje.
    nowsze = przytoczone.bez(getattr(teraz, "slowa", teraz))
    return pisze_po_angielsku([nowsze, zl.slowa or przytoczone.bez(zl.tekst) or zl.tekst, *wczesniejsze])


def _znak(rozmowa: Rozmowa, miejsce: Miejsce, nr: str, wlacz: bool) -> None:
    """Znak pracy jest pomocniczy: jego usterka niczego nie zatrzymuje."""
    try:
        rozmowa.kanal.znak_pracy(miejsce, nr, wlacz)
    except Exception as e:  # noqa: BLE001
        log.warning("znak pracy: %s", e)


class ZPrzyciskiem(str):
    """Odpowiedź z pełną drogą słowami. Kto umie pokazać przycisk, bierze `krotko` i `przycisk`."""

    krotko: str
    przycisk: Przycisk

    def __new__(cls, slowami: str, krotko: str, przycisk: Przycisk) -> ZPrzyciskiem:
        x = super().__new__(cls, slowami)
        x.krotko, x.przycisk = krotko, przycisk
        return x


def _dalej_bez_konta(d: dict, zl: Zlecenie, dopisek: str, guzik: Przycisk | None = None) -> str:
    """Odpowiedź na każdą wiadomość w wątku zlecenia, które czeka na konto AI, gdy konta dalej nie ma."""
    nazwa = (d.get("na_konto") or {}).get("konto") or ""
    p = Przerwanie(d["powod_przerwania"] if nazwa else BRAK_KONTA, nazwa)
    slowami, krotko = (po_ludzku(p.nadal_czeka(x), zl, teraz=dopisek) for x in (False, True))
    return slowami if guzik is None else ZPrzyciskiem(slowami, krotko, guzik)


def _skrot(tekst: str | None, ile: int) -> str:
    t = " ".join((tekst or "").split())
    return (t if len(t) <= ile else t[: ile - 1].rstrip() + "…") or "bez treści"


def cudze_prywatne(w: ZlecenieWKolejce, d: dict) -> bool:
    """Zlecenie z rozmowy, której właściciel Kamila może nie widzieć: w aplikacji nie pokazujemy jego treści."""
    from openkamil import zgody

    zamkniete = bool(d.get("prywatna") or d.get("zamknieta"))
    return zamkniete and not zgody._jest_wlascicielem(f"{w.kanal}:{w.zespol}:{w.zlecajacy}")


def _jeszcze_raz(s, w: ZlecenieWKolejce, d: dict) -> bool:
    """Nowe zlecenie tej samej osoby, w tym samym miejscu i z tą samą treścią. Stare się zamyka, więc drugi klik nic
    nie zleca. False: ktoś kliknął w tej samej chwili."""
    r = s.execute(
        update(ZlecenieWKolejce)
        .where(ZlecenieWKolejce.id == w.id, ZlecenieWKolejce.stan == PRZERWANE)
        .values(stan=ZATRZYMANE, zakonczono=_teraz())
    )
    if r.rowcount != 1:
        return False
    # Zostaje to, co przyszło od osoby i z rozmowy; ślady dawnych prób (sesja AI, noty, liczniki) nie.
    nowe = {k: v for k, v in d.items() if k in _OD_OSOBY}
    wlasna = _z_nota(d["nota_zlecenia"] if "nota_zlecenia" in d else d.get("nota"), "")  # np. wynik karty
    nowe["nota"] = "\n".join(x for x in (wlasna, NOTA_JESZCZE_RAZ if d["po_kopii"] == MOGLO else "") if x) or None
    s.add(
        ZlecenieWKolejce(
            stan=CZEKA,
            zrodlo="rozmowa",
            kanal=w.kanal,
            zespol=w.zespol,
            rozmowa=w.rozmowa,
            watek=w.watek,
            wiadomosc=w.wiadomosc,
            zlecajacy=w.zlecajacy,
            dane=json.dumps(nowe, ensure_ascii=False),
            proby=0,
        )
    )
    return True


_OD_OSOBY = frozenset(
    ("wiadomosc", "tekst", "prywatna", "zamknieta", "historia", "tlo", "uwagi", "zalaczniki")
    + ("od_innej", "tekst_programu", "slowa", "ciag", "nagrania")
)


@dataclass(frozen=True)
class Odp:
    ok: bool
    tekst: str
    w_watku: bool = field(default=False, compare=False)  # osoba ma to już w wątku: drugi raz nie trzeba
    koniec: bool = field(default=False, compare=False)  # zlecenia już nie ma, więc jego przyciski są nieaktualne


def limit_maszyny() -> int:
    """Ile zleceń naraz na tym komputerze: każde to osobny program AI, który zajmuje pamięć.

    Do 8 GB RAM dwa, do 16 GB trzy, powyżej cztery (w kontenerze liczy się jego limit, nie cała maszyna).
    OPENKAMIL_ZLECENIA_NARAZ nadpisuje (1–8)."""
    wlasny = os.environ.get("OPENKAMIL_ZLECENIA_NARAZ", "").strip()
    if wlasny.isdigit():
        return min(8, max(1, int(wlasny)))
    if (ma := pamiec_procesow.pamiec_dostepna()) is None:
        return 2
    gb = ma / 2**30
    return 2 if gb <= 8.5 else 3 if gb <= 16.5 else 4


# --- zapis zlecenia --------------------------------------------------------------------------------------------------


def _wpis(w: Wpis) -> dict:
    d = asdict(w)
    d["reakcje"] = {k: sorted(v) for k, v in w.reakcje.items()}
    return d


def _z_wpisu(d: dict) -> Wpis:
    return Wpis(**{**d, "reakcje": {k: set(v) for k, v in (d.get("reakcje") or {}).items()}})


def _z_nota(dotad: str | None, nowa: str) -> str:
    """Dopisek o ponownej próbie nie kasuje tego, co zlecenie miało już w nocie (np. zadania po czekaniu)."""
    stara = (dotad or "").replace(NOTA_PO_RESTARCIE, "").replace(NOTA_DOKONCZ, "").replace(NOTA_WZNOW, "").strip()
    return f"{stara} {nowa}".strip()


def _sesja_ai(w: object) -> dict | None:
    """Sesja programu AI (pytania.Wznowienie) do JSON-a: po restarcie Kamil wraca do tej samej."""
    if not isinstance(w, pytania.Wznowienie):
        return None
    return {
        "dostawca": w.dostawca,
        "sesja": w.sesja,
        "katalog": str(w.katalog),
        "konto_ai": w.konto_ai,
        "zewnetrzna": w.zewnetrzna,
        "specjalista": w.specjalista,
    }


def sesja_z_zapisu(d: dict | None) -> pytania.Wznowienie | None:
    if not d:
        return None
    return pytania.Wznowienie(
        d["dostawca"],
        d["sesja"],
        Path(d["katalog"]),
        d.get("konto_ai"),
        bool(d.get("zewnetrzna")),
        int(d.get("specjalista") or 0),
    )


def zapisz(zl: Zlecenie, wiadomosc: str) -> str:
    """Zlecenie do JSON-a (bez funkcji: te dokłada rdzeń rozmowy przy starcie pracy)."""
    return json.dumps(
        {
            "wiadomosc": wiadomosc,
            "tekst": zl.tekst,
            "prywatna": zl.prywatna,
            "zamknieta": zl.zamknieta,
            "historia": [_wpis(x) for x in zl.historia],
            "tlo": [_wpis(x) for x in zl.tlo],
            "uwagi": list(zl.uwagi),
            "zalaczniki": str(zl.zalaczniki) if zl.zalaczniki is not None else None,
            "gotowe": [str(p) for p in zl.gotowe],
            "wznowienie": _sesja_ai(zl.wznowienie),
            "nota": zl.nota,
            "spoznienie": zl.spoznienie,
            "od_innej": zl.od_innej,
            "tekst_programu": zl.tekst_programu,
            "slowa": zl.wlasne,
            "ciag": zl.ciag,
            "nagrania": [asdict(n) for n in zl.nagrania],
            "przyjeto": zl.przyjeto,
            "sam": zl.sam,
        },
        ensure_ascii=False,
    )


def _dolacz(d: dict, *dopiski: str) -> None:
    """Wiadomości osoby dołączone do zapisanego zlecenia: do jego treści i do tego, co napisał sam człowiek."""
    d["tekst"] = przytoczone.dopisz(d.get("tekst") or "", *dopiski)
    d["slowa"] = "\n\n".join(przytoczone.slowa((d.get("slowa"), *dopiski)))


def zapisz_zatrzymanie(id_: int) -> None:
    """„Zatrzymaj” zapisane od razu: program, który zniknie, zanim praca się skończy, nie wznowi jej po starcie. Stan
    zlecenia zostaje do końca pracy, bo ona jeszcze odpowiada w wątku."""
    k = _KOLEJKA
    with k._lock if k is not None else nullcontext(), sesja() as s:  # ta sama blokada co inne zapisy `dane`
        w = s.get(ZlecenieWKolejce, id_)
        if w is not None and w.stan in (PRACUJE, W_OKNIE):
            w.dane = json.dumps({**json.loads(w.dane), STOP: True}, ensure_ascii=False)


def postep_zapisany(id_: int) -> dict:
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        return json.loads(w.dane).get(POSTEP) or {} if w is not None else {}


def zapisz_postep(id_: int, zapis: dict) -> None:
    """Wiadomość „Kamil pracuje…” tego zlecenia: po restarcie wiemy, którą zamknąć i ile pracy już było."""
    k = _KOLEJKA
    try:
        with k._lock if k is not None else nullcontext(), sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is not None:
                w.dane = json.dumps({**json.loads(w.dane), POSTEP: zapis}, ensure_ascii=False)
    except Exception:  # postęp jest pomocniczy: zajęta baza nie może zatrzymać pracy
        log.warning("zapis postępu zlecenia %s", id_, exc_info=True)


def zapisz_program_oddany(wiersz_w_tle: int) -> None:
    """Program w tle się skończył i jego wynik ma już własne zlecenie. Zapisujemy to przy zleceniu, które go
    uruchomiło: gdy ruszy jeszcze raz (restart, limit, „Dokończ”), nie może puścić programu drugi raz."""
    k = _KOLEJKA
    with k._lock if k is not None else nullcontext(), sesja() as s:
        program = s.get(ZlecenieWKolejce, wiersz_w_tle)
        d = json.loads(program.dane) if program is not None else {}
        rodzic = s.get(ZlecenieWKolejce, d["rodzic"]) if d.get("rodzic") is not None else None
        if rodzic is not None:
            dane = json.loads(rodzic.dane)
            dane.setdefault(PROGRAMY_ODDANE, []).append(d.get("opis") or "program w tle")
            rodzic.dane = json.dumps(dane, ensure_ascii=False)


def ten_sam_ciag(w: ZlecenieWKolejce, klucz: tuple) -> bool:
    """Czy to zlecenie należy do zadania `klucz`: (kanał, zespół, rozmowa, zlecający, ciąg)."""
    return (w.kanal, w.zespol, w.rozmowa, w.zlecajacy) == klucz[:4] and (
        json.loads(w.dane).get("ciag") or _nowy_ciag(w)
    ) == klucz[4]


def zbierz_wyjscia(wyniki: list[dict]) -> str:
    """Załączniki zlecenia po kilku programach: katalog ostatniego, a wyjścia wcześniejszych obok, pod numerami."""
    gdzie = Path(wyniki[-1]["wyjscie"])
    for i, x in enumerate(wyniki[:-1], 1):
        plik = Path(x["wyjscie"]) / komputer.WYJSCIE_W_TLE
        try:
            if plik.is_file() and not plik.is_symlink():
                shutil.copyfile(plik, gdzie / f"wyjscie-{i}.txt", follow_symlinks=False)
        except OSError:
            log.warning("wyjście programu w tle", exc_info=True)
    return str(gdzie)


def dolacz_programy(w: ZlecenieWKolejce, wyniki: list[dict], przerwane: list[str]) -> None:
    """Zlecenie, które dopiero ruszy, dostaje to, co skończyło się albo zgasło od jego zapisu."""
    d = json.loads(w.dane)
    noty = [x["polecenie"] for x in wyniki]
    if przerwane:
        noty.append(
            f"Programy w tle przerwane ponownym uruchomieniem aplikacji: „{'”, „'.join(przerwane)}”. "
            + po_tle.SPRAWDZ_PRZERWANE
        )
    d["nota"] = "\n".join(x for x in (d.get("nota"), *noty) if x)
    if wyniki:
        d["gotowe"] = [*(d.get("gotowe") or []), *(p for x in wyniki for p in x["pliki"])]
        if not d.get("zalaczniki"):
            d["zalaczniki"] = zbierz_wyjscia(wyniki)
    w.dane = json.dumps(d, ensure_ascii=False)


def _oddane_w_ciagu(id_: int) -> bool:
    """Czy osoba ma już jakiś wynik tego zadania (z tego zlecenia albo wcześniejszego z tego samego ciągu)."""
    with sesja() as s:
        w = s.get(ZlecenieWKolejce, id_)
        if w is None:
            return False
        klucz = (w.kanal, w.zespol, w.rozmowa, w.zlecajacy, json.loads(w.dane).get("ciag") or _nowy_ciag(w))
        return any(
            json.loads(x.dane).get("odpowiedziane") or (x.stan == GOTOWE and x.id != id_)
            for x in s.scalars(select(ZlecenieWKolejce).where(ZlecenieWKolejce.watek == w.watek))
            if ten_sam_ciag(x, klucz)
        )


def _w_trakcie_dzialania(s, w: ZlecenieWKolejce, d: dict) -> bool:
    """Program zniknął w chwili, gdy działanie z tego zlecenia wychodziło na zewnątrz: nie wiemy, czy doszło. Tylko
    wtedy nie wznawiamy sami. Karty czekające i działania z wynikiem pilnuje powtorki.py: drugi raz się nie zrobią."""
    if w.zaczeto is None:
        return False
    ciag = d.get("ciag") or _nowy_ciag(w)
    for x in s.scalars(select(Szkic).where(Szkic.stan == szkice.ZATWIERDZONY)):
        tu_powstal = (x.kanal, x.rozmowa, x.watek) == (w.kanal, w.rozmowa, w.watek) and x.utworzono >= w.zaczeto
        if tu_powstal or powtorki.to_zlecenie(szkice._widok(x), ciag):
            return True
    return False


def _karty_bez_numeru(s, w: ZlecenieWKolejce) -> list[Szkic]:
    """Karty z tego wątku od początku zlecenia bez numeru zlecenia: sprzed aktualizacji albo spoza narzędzi modelu.
    powtorki.py ich nie widzi, więc nowa próba mogłaby przygotować albo wykonać to samo drugi raz."""
    if w.zaczeto is None:
        return []
    karty = s.scalars(
        select(Szkic).where(
            Szkic.kanal == w.kanal,
            Szkic.rozmowa == w.rozmowa,
            Szkic.watek == w.watek,
            Szkic.utworzono >= w.zaczeto,
            Szkic.stan.in_((szkice.CZEKA, szkice.WYKONANY)),
        )
    )
    return [x for x in karty if powtorki.numer(szkice._widok(x)) is None]


def _oznacz_dawne_karty(s, w: ZlecenieWKolejce, d: dict) -> None:
    """Człowiek prosi o dalszy ciąg: karty bez numeru z przerwanej próby stają się dla nowej jak własne. Dopiero teraz,
    bo sam start aplikacji nie zmienia starych danych."""
    for x in _karty_bez_numeru(s, w):
        powtorki.oznacz(x, d.get("ciag") or _nowy_ciag(w))


def _nowy_ciag(w: ZlecenieWKolejce) -> str | None:
    """Numer zlecenia wspólny dla wszystkich jego prób. Z czasem, bo sam numer może wrócić po porządkach w bazie."""
    return f"z{w.id}-{w.utworzono:%m%d%H%M%S}" if w.id and w.utworzono else None


def _ciag_przerwanego(s, m: Miejsce, zlecajacy: str) -> str | None:
    """Osoba pisze w wątku, w którym jej ostatnie zlecenie stanęło („dokończ”, „spróbuj jeszcze raz”): to dalszy ciąg
    tej samej pracy, więc nowe zlecenie dziedziczy jej numer i nie powtarza tego, co już poszło."""
    if not m.watek:
        return None
    w = s.scalar(
        select(ZlecenieWKolejce)
        .where(
            ZlecenieWKolejce.kanal == m.kanal,
            ZlecenieWKolejce.zespol == m.zespol,
            ZlecenieWKolejce.rozmowa == m.rozmowa,
            ZlecenieWKolejce.watek == m.watek,
            ZlecenieWKolejce.zlecajacy == zlecajacy,
            # trwający program i czekanie na zgodę systemu to nie jest ostatnie zlecenie osoby
            ZlecenieWKolejce.stan.notin_((po_tle.W_TLE, kolejka_zgody.NA_ZGODE)),
        )
        .order_by(ZlecenieWKolejce.id.desc())
        .limit(1)
    )
    if w is None or w.stan != PRZERWANE:
        return None
    d = json.loads(w.dane)
    _oznacz_dawne_karty(s, w, d)
    return d.get("ciag") or _nowy_ciag(w)


def _programy_w_tle(s, w: ZlecenieWKolejce) -> list[int]:
    """Wiersze programów w tle, które „Zatrzymaj” przy tym zleceniu ma zgasić: jego własne i z tego samego wątku."""
    wiersze = s.scalars(
        select(ZlecenieWKolejce).where(
            ZlecenieWKolejce.stan == po_tle.W_TLE,
            ZlecenieWKolejce.kanal == w.kanal,
            ZlecenieWKolejce.zespol == w.zespol,
            ZlecenieWKolejce.rozmowa == w.rozmowa,
            ZlecenieWKolejce.zlecajacy == w.zlecajacy,
        )
    ).all()
    return [
        x.id
        for x in wiersze
        if x.id == w.id or (w.watek and x.watek == w.watek) or json.loads(x.dane).get("rodzic") == w.id
    ]


def _w_polowie(s, programy: list[int]) -> list[str]:  # noqa: ANN001 (sesja)
    """Opisy programów z tych wierszy, które jeszcze liczyły: zgaszone teraz, ruszą dopiero od nowa."""
    q = select(ZlecenieWKolejce).where(ZlecenieWKolejce.id.in_(programy), ZlecenieWKolejce.stan == po_tle.W_TLE)
    dane = [json.loads(w.dane) for w in s.scalars(q.order_by(ZlecenieWKolejce.id))]
    return [str(d.get("opis") or "program")[:80] for d in dane if not d.get("wynik_programu")]


def _z_czekaniem(d: dict, zrodlo: str | None) -> str | None:
    """Nota zlecenia, a gdy ruszyło samo po połączeniu konta AI, także od kiedy czekało: po długim czasie Kamil najpierw
    pyta, czy nadal to zrobić. Stałe zadanie ma własne reguły spóźnienia (harmonogram)."""
    dawno = ""
    if zrodlo != "rutyna" and isinstance(k := d.get("po_koncie"), dict) and k.get("od"):
        dawno = po_przerwie(datetime.fromisoformat(k["od"]).timestamp())
    return "\n".join(x for x in (d.get("nota"), dawno) if x) or None


def odczytaj(w: ZlecenieWKolejce) -> tuple[Zlecenie, str]:
    d = json.loads(w.dane)
    zl = Zlecenie(
        miejsce=Miejsce(w.kanal, w.zespol, w.rozmowa, w.watek),
        zlecajacy=w.zlecajacy,
        tekst=d.get("tekst") or "",
        historia=[_z_wpisu(x) for x in d.get("historia") or []],
        prywatna=bool(d.get("prywatna")),
        zamknieta=bool(d.get("zamknieta")),
        zalaczniki=Path(d["zalaczniki"]) if d.get("zalaczniki") else None,
        gotowe=tuple(p for x in d.get("gotowe") or () if (p := Path(x)).is_file()),
        tlo=tuple(_z_wpisu(x) for x in d.get("tlo") or []),
        uwagi=tuple(d.get("uwagi") or ()),
        wznowienie=sesja_z_zapisu(d.get("wznowienie")),
        nota=_z_czekaniem(d, w.zrodlo),
        spoznienie=d.get("spoznienie"),
        od_innej=d.get("od_innej"),
        tekst_programu=bool(d.get("tekst_programu")),
        slowa=d.get("slowa") or "",  # wpis sprzed tej wersji: nie wiemy, co jest od człowieka, więc nic nie jest zgodą
        ciag=d.get("ciag") or _nowy_ciag(w),
        nagrania=tuple(Nagranie(**n) for n in d.get("nagrania") or ()),
        przyjeto=d.get("przyjeto"),
        sam=bool(d.get("sam")),
    )
    return zl, d.get("wiadomosc") or w.watek


def _teraz() -> datetime:
    return datetime.now(UTC)


def _naiwna_utc(d: datetime | None) -> datetime | None:
    """SQLite oddaje daty bez strefy (zapisane w UTC)."""
    return None if d is None else d if d.tzinfo else d.replace(tzinfo=UTC)


def _do_minuty(d: datetime) -> datetime:
    """W górę do pełnej minuty: Kamil nie może się spóźnić na godzinę, którą sam podał."""
    pelna = d.replace(second=0, microsecond=0)
    return pelna if pelna == d else pelna + timedelta(minutes=1)


# --- powrót po karcie zgody (po_zgodzie.py) ----------------------------------------------------------------------------
KARTA = "karta"  # `zrodlo` zlecenia, które wraca po kliknięciu na karcie


def powrot_w_kolejce(s, m: Miejsce, zlecajacy: str, grupa: str | None = None) -> ZlecenieWKolejce | None:
    """Powrót po kartach, który jeszcze nie ruszył. `grupa`: zlecenie, z którego są karty (None: dowolne w wątku)."""
    wiersze = s.scalars(
        select(ZlecenieWKolejce)
        .where(
            ZlecenieWKolejce.stan == CZEKA,
            ZlecenieWKolejce.zrodlo == KARTA,
            ZlecenieWKolejce.kanal == m.kanal,
            ZlecenieWKolejce.zespol == m.zespol,
            ZlecenieWKolejce.rozmowa == m.rozmowa,
            ZlecenieWKolejce.watek == m.watek,
            ZlecenieWKolejce.zlecajacy == zlecajacy,
        )
        .order_by(ZlecenieWKolejce.id.desc())
    ).all()
    # Powrót, który już zaczął i stanął (limit konta), ma własną notę i sesję: nowe karty idą wtedy osobno.
    return next(
        (
            w
            for w in wiersze
            if not (d := json.loads(w.dane)).get("powod_przerwania") and (grupa is None or d.get("grupa_kart") == grupa)
        ),
        None,
    )


def zapisz_powrot(
    s, stary: ZlecenieWKolejce | None, zl: Zlecenie, grupa: str | None, nie_przed: datetime | None
) -> int:
    """Nowy powrót po kartach albo świeża nota w tym, który jeszcze czeka. Zwraca numer zlecenia w kolejce."""
    if stary is not None:
        d = {**json.loads(stary.dane), "nota": zl.nota}
        r = s.execute(
            update(ZlecenieWKolejce)
            .where(ZlecenieWKolejce.id == stary.id, ZlecenieWKolejce.stan == CZEKA)
            .values(dane=json.dumps(d, ensure_ascii=False), nie_przed=nie_przed)
        )
        if r.rowcount == 1:
            return stary.id
    m = zl.miejsce
    dane = {**json.loads(zapisz(zl, m.watek)), "grupa_kart": grupa}
    w = ZlecenieWKolejce(
        stan=CZEKA,
        zrodlo=KARTA,
        kanal=m.kanal,
        zespol=m.zespol,
        rozmowa=m.rozmowa,
        watek=m.watek,
        wiadomosc=m.watek,
        zlecajacy=zl.zlecajacy,
        dane=json.dumps(dane, ensure_ascii=False),
        proby=0,
        nie_przed=nie_przed,
    )
    s.add(w)
    s.flush()
    return w.id


def _rutyna_bez_wyniku(s, rutyna_id: int | None, wynik: str) -> None:
    """Uruchomienie stałego zadania skończyło się bez wyniku: lista nie pokazuje przy nim poprzedniego."""
    if rutyna_id is not None:
        from openkamil import rutyny

        rutyny.zapisz_wynik(s, rutyna_id, wynik)


def odwolaj_powrot(s, w: ZlecenieWKolejce) -> bool:
    """Zdejmuje z kolejki powrót po kartach: robi to inna praca w tym samym wątku. False: właśnie ruszył."""
    r = s.execute(
        update(ZlecenieWKolejce)
        .where(ZlecenieWKolejce.id == w.id, ZlecenieWKolejce.stan == CZEKA)
        .values(stan=ZATRZYMANE, zakonczono=_teraz())
    )
    return r.rowcount == 1


# --- kolejka ---------------------------------------------------------------------------------------------------------


class KolejkaZlecen:
    def __init__(self, naraz: int | None = None):
        self.naraz = naraz or limit_maszyny()
        self._lock = threading.Condition()
        self._kanaly: dict[str, Rozmowa] = {}  # nazwa komunikatora -> rdzeń rozmowy (dla zleceń sprzed restartu)
        self._programy_lock = threading.RLock()  # końce programów w tle po kolei (zawsze przed _lock)
        self._karty: list[szkice.WidokSzkicu] = []  # przerwane w trakcie wykonania, czekają na swój komunikator
        self._zywe: dict[int, Rozmowa] = {}  # zlecenie -> rdzeń, który je przyjął (w tym procesie)
        self._w_toku: dict[int, str] = {}  # zlecenie -> zlecający
        self._na_przerwie: dict[int, float] = {}  # w toku, ale oddało miejsce między przebiegami -> od kiedy
        self._przepuscil: set[int] = set()  # o oddaniu miejsca mówimy raz na zlecenie
        self._ustapili: set[int] = set()  # oddały miejsce w trakcie przebiegu, bo czekała na nie świeża prośba
        self._zapowiedziane: set[int] = set()  # zlecenia, o których czekaniu osoba już dostała wiadomość
        self._z_przyciskami: dict[int, tuple[Rozmowa, Miejsce, str, str]] = {}  # wiadomość „jest w kolejce” i jej treść
        self._sterowania: dict[int, Sterowanie] = {}  # zlecenie w toku -> „Zatrzymaj” i dopiski
        self._watek: threading.Thread | None = None
        self._koniec = False
        self._konta: threading.Thread | None = None  # sprawdzanie kont AI zleceń, które na nie czekają
        self._konta_kiedy = -KONTO_CO
        self._watek_zgod: threading.Thread | None = None  # pytanie o zgody systemu czekających zleceń (kolejka_zgody)
        self._zgody_kiedy = -kolejka_zgody.CO_SPRAWDZAC_S
        self._bloki_kiedy = 0.0  # następne domykanie zaległych „Kamil pracuje…” (kolejka_bloki)
        self._bloki_proby: dict[int, tuple[float, float]] = {}
        self._oddaje = False  # wątek oddaje właśnie zaległe odpowiedzi
        self._po_oddaniu: dict[int, Callable[[], None]] = {}  # zlecenie -> poprawka wiadomości „Kamil pracuje…”
        self._start = _teraz()  # znaczniki wysyłki sprzed tej chwili zostawił poprzedni proces

    @property
    def dziala(self) -> bool:
        return self._watek is not None and self._watek.is_alive()

    def zarejestruj(self, rozmowa: Rozmowa) -> None:
        """Rdzeń rozmowy komunikatora, który podejmie zlecenia z bazy (np. po restarcie)."""
        with self._lock:
            self._kanaly[rozmowa.kanal.nazwa] = rozmowa
            self._lock.notify_all()

    def dodaj(
        self,
        rozmowa: Rozmowa,
        zl: Zlecenie,
        wiadomosc: str,
        zrodlo: str = "rozmowa",
        *,
        wstrzymane_na: float = 0,
        przy_dodaniu: Callable[[int], None] | None = None,
        po: Collection[int] = (),
    ) -> int:
        """`wstrzymane_na`: zlecenie jest już zapisane, ale rusza dopiero po `pusc_wstrzymane` (albo po tylu sekundach,
        gdy program padł po drodze). Tyle czasu ma ocena, czy to nie poprawka do pracy w toku (poprawka.py).
        `przy_dodaniu`: dostaje numer zlecenia, zanim ktokolwiek zacznie je robić.
        `po`: rusza, gdy te prace skończą i oddadzą wynik (`_pusc_po_pracach`), także po restarcie programu."""
        m = zl.miejsce
        with sesja() as s:
            po_przerwanym = zl.ciag is None and (ciag := _ciag_przerwanego(s, m, zl.zlecajacy)) is not None
            if po_przerwanym:
                zl = replace(zl, ciag=ciag)
            dane = zapisz(zl, wiadomosc)
            if po_przerwanym:
                dane = json.dumps(json.loads(dane) | {"po_przerwanym": True}, ensure_ascii=False)
            if po:
                dane = json.dumps(json.loads(dane) | {PO_PRACACH: list(po)}, ensure_ascii=False)
                wstrzymane_na = PO_PRACACH_MAX_S
            w = ZlecenieWKolejce(
                stan=CZEKA,
                zrodlo=zrodlo,
                kanal=m.kanal,
                zespol=m.zespol,
                rozmowa=m.rozmowa,
                watek=m.watek,
                wiadomosc=wiadomosc,
                zlecajacy=zl.zlecajacy,
                dane=dane,
                proby=0,
                nie_przed=_teraz() + timedelta(seconds=wstrzymane_na) if wstrzymane_na else None,
            )
            s.add(w)
            s.flush()
            id_ = w.id
        if przy_dodaniu is not None:
            try:
                przy_dodaniu(id_)
            except Exception:
                log.exception("przy dodaniu zlecenia %s", id_)
        with self._lock:
            self._zywe[id_] = rozmowa
            self._lock.notify_all()
        if not wstrzymane_na:
            self._zapowiedz_kolejke(id_, rozmowa, zl)
        return id_

    def pusc_wstrzymane(self, id_: int, rozmowa: Rozmowa, zl: Zlecenie, informacja: str = "") -> None:
        """To jednak osobne zlecenie: rusza. `informacja`: co program ma o nim do powiedzenia Kamilowi."""
        with self._lock, sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.stan != CZEKA:
                return  # minął czas na ocenę i już ruszyło
            d = json.loads(w.dane)
            if informacja:
                d["nota"] = "\n".join(x for x in (d.get("nota"), informacja) if x)
            w.dane, w.nie_przed = json.dumps(d, ensure_ascii=False), None
            self._lock.notify_all()
        self._zapowiedz_kolejke(id_, rozmowa, zl)

    def zabierz_wstrzymane(self, id_: int, znaki: list[str] | None = None) -> str | None:
        """Wstrzymane zlecenie okazało się poprawką: znika z kolejki, zanim ruszy. Zwraca jego treść (z tym, co osoba
        zdążyła do niego dopisać), None: już ruszyło. Do `znaki` trafiają wiadomości, które mają jego znak pracy:
        nie zdejmie go już jego koniec."""
        with sesja() as s:
            dane = s.scalar(
                delete(ZlecenieWKolejce)
                .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == CZEKA, ZlecenieWKolejce.proby == 0)
                .returning(ZlecenieWKolejce.dane)
            )
        if dane is None:
            return None
        with self._lock:
            self._zywe.pop(id_, None)
        d = json.loads(dane)
        if znaki is not None:
            znaki.extend(d.get(ZNAKI) or ())
        return "\n\n".join(t for t in (d.get("tekst"), *(z.get("tekst") for z in d.get("zmiany") or [])) if t)

    def _zapowiedz_kolejke(self, id_: int, rozmowa: Rozmowa, zl: Zlecenie) -> None:
        m = zl.miejsce
        if zl.sam:
            return
        # Jeden odczyt bazy: liczone osobno czekające i trwające dałyby dwa razy zlecenie, które właśnie ruszyło, i osoba
        # czytałaby o kolejce, w której nic nie czeka. Odłożone na później (limit konta AI) nie zajmuje miejsca.
        # Pod tą samą blokadą liczą się prace, które już tylko oddają wynik: zaraz zwolnią miejsce, więc „jest w kolejce”
        # byłoby nieprawdą. Policzone chwilę po odczycie bazy, mogłyby zdążyć zniknąć i zająć miejsce na niby.
        # Koniec pracy najpierw zapisuje stan, a potem pod blokadą ją usuwa, więc „trwa” w bazie zawsze ma obok siebie
        # odpowiedź, czy właśnie się kończy.
        teraz = _teraz()
        with self._lock, sesja() as s:
            stany = dict(
                s.execute(
                    select(ZlecenieWKolejce.id, ZlecenieWKolejce.stan).where(
                        or_(
                            ZlecenieWKolejce.stan == PRACUJE,
                            (ZlecenieWKolejce.stan == CZEKA)
                            & or_(ZlecenieWKolejce.nie_przed.is_(None), ZlecenieWKolejce.nie_przed <= teraz),
                        )
                    )
                ).all()
            )
            konczy = sum(st.skonczone for i, st in self._sterowania.items() if stany.get(i) == PRACUJE)
            przerwa = sum(stany.get(i) == PRACUJE for i in self._na_przerwie)  # oddały miejsce, więc go nie zajmują
        if stany.get(id_) != CZEKA:
            return  # już ruszyło
        czeka = sum(stan == CZEKA for stan in stany.values())
        if len(stany) - konczy - przerwa > self.naraz and self.dziala:
            tekst = po_ludzku(W_KOLEJCE.format(nr=czeka), zl)
            try:
                if hasattr(rozmowa.kanal, "odpisz_w_kolejce") and nowosci.wlaczona("krok"):
                    wczesniejsze = self._moje_wczesniejsze(id_)
                    nr = rozmowa.kanal.odpisz_w_kolejce(m, tekst, id_, wczesniejsze, zleca_po_angielsku(zl))
                else:
                    nr = None
                    rozmowa.kanal.odpisz(m, tekst, None)
                with self._lock:
                    self._zapowiedziane.add(id_)
                    if nr:
                        self._z_przyciskami[id_] = (rozmowa, m, nr, tekst)
            except Exception:
                log.exception("wiadomość o kolejce")
                return
            with sesja() as s:
                ruszylo = s.scalar(select(ZlecenieWKolejce.stan).where(ZlecenieWKolejce.id == id_)) != CZEKA
            if ruszylo:  # w czasie wysyłania
                self._bez_przyciskow(id_)

    @staticmethod
    def _moje_wczesniejsze(id_: int) -> bool:
        """Czy przed tym zleceniem czeka inne tej samej osoby. Tylko wtedy zmiana kolejności coś da."""
        z = ZlecenieWKolejce
        with sesja() as s:
            w = s.get(z, id_)
            ta_osoba = (z.kanal == w.kanal, z.zespol == w.zespol, z.zlecajacy == w.zlecajacy)
            return s.scalar(select(z.id).where(*ta_osoba, z.stan == CZEKA, z.id < id_).limit(1)) is not None

    def _bez_przyciskow(self, id_: int) -> None:
        """Zlecenie już nie czeka, więc wiadomość o kolejce traci przyciski. Obok: łącze nie wstrzymuje pracy."""
        with self._lock:
            co = self._z_przyciskami.pop(id_, None)
        if co is None:
            return
        rozmowa, m, nr, tekst = co

        def zdejmij() -> None:
            try:
                rozmowa.kanal.ruszylo_z_kolejki(m, nr, tekst)
            except Exception as e:  # noqa: BLE001 (stary przycisk i tak odpowie, że zlecenie już trwa)
                log.warning("przyciski kolejki zostały w wątku: %s", type(e).__name__)

        threading.Thread(target=zdejmij, name=f"kolejka-przyciski-{id_}", daemon=True).start()

    def najpierw(self, id_: int, kto: str) -> Odp:
        """„Zrób to najpierw”: czekające zlecenie wyprzedza inne zlecenia tej samej osoby. Kolegów nie wyprzedza."""
        return self._odp(id_, kto, self._najpierw(id_, kto))

    def _najpierw(self, id_: int, kto: str) -> Odp:
        for _ in range(5):  # w tej samej chwili ktoś mógł coś dopisać do zlecenia: jego słowa nie mogą zginąć
            with sesja() as s:
                w = s.get(ZlecenieWKolejce, id_)
                if w is None:
                    return Odp(False, NIE_MA, koniec=True)
                if kto != f"{w.kanal}:{w.zespol}:{w.zlecajacy}":
                    return Odp(False, NAJPIERW_TYLKO_ZLECAJACY)
                if w.stan != CZEKA:
                    trwa = w.stan == PRACUJE
                    return Odp(False, NAJPIERW_TRWA if trwa else SKONCZONE, koniec=True)
                stare = w.dane
            nowe = json.dumps({**json.loads(stare), "najpierw_od": time.time()}, ensure_ascii=False)
            # Osobna sesja: SQLite nie pozwala pisać po odczycie, gdy w tej chwili zapisał ktoś inny.
            with sesja() as s:
                r = s.execute(
                    update(ZlecenieWKolejce)
                    .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == CZEKA, ZlecenieWKolejce.dane == stare)
                    .values(dane=nowe)
                )
            if r.rowcount == 1:
                return Odp(True, NAJPIERW)
        return Odp(False, NIE_TERAZ)

    def zapowiedziane(self, id_: int) -> bool:
        """Czy osoba dostała już wiadomość, że to zlecenie czeka w kolejce."""
        with self._lock:
            return id_ in self._zapowiedziane

    def obudz(self) -> None:
        """W bazie jest nowe zlecenie: dyspozytor nie czeka do następnego taktu."""
        with self._lock:
            self._lock.notify_all()

    def rozmowa_kanalu(self, kanal: str) -> Rozmowa | None:
        """Rdzeń rozmowy podłączonego komunikatora (np. dla rutyn), albo None."""
        with self._lock:
            return self._kanaly.get(kanal)

    def pominiete_pory(self, id_: int, ile: int) -> None:
        """Stałe zadanie nie ruszyło o swojej porze, bo to jego uruchomienie nie jest skończone. Powie o tym wynik."""
        with self._lock, sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None:
                return
            d = json.loads(w.dane)
            czeka = w.stan == CZEKA and d.get("powod_przerwania") in (*KONTO, LIMIT, PLATNOSC)
            powod, razem = NA_KONTO if czeka else W_TRAKCIE, d.get("pominiete") or {}
            d["pominiete"] = {**razem, powod: razem.get(powod, 0) + ile}
            w.dane = json.dumps(d, ensure_ascii=False)

    @staticmethod
    def _pominiete(ids: Collection[int]) -> dict[str, int]:
        razem: dict[str, int] = {}
        with sesja() as s:
            for dane in s.scalars(select(ZlecenieWKolejce.dane).where(ZlecenieWKolejce.id.in_(ids))):
                for powod, ile in (json.loads(dane).get("pominiete") or {}).items():
                    razem[powod] = razem.get(powod, 0) + ile
        return razem

    def dodaj_rutyne(self, zl: Zlecenie, rutyna_id: int, dodatki: dict | None = None) -> int | None:
        """Uruchomienie rutyny jako zlecenie w kolejce (bez wiadomości osoby i bez wątku: wynik idzie nową
        wiadomością). None: komunikator rutyny nie jest teraz podłączony, więc nie ma jej jak wykonać."""
        m = zl.miejsce
        with self._lock:
            if m.kanal not in self._kanaly:
                return None
        dane = {**json.loads(zapisz(zl, "")), **(dodatki or {})}
        with sesja() as s:
            w = ZlecenieWKolejce(
                stan=CZEKA,
                zrodlo="rutyna",
                kanal=m.kanal,
                zespol=m.zespol,
                rozmowa=m.rozmowa,
                watek="",
                wiadomosc="",
                zlecajacy=zl.zlecajacy,
                dane=json.dumps(dane, ensure_ascii=False),
                proby=0,
                rutyna_id=rutyna_id,
            )
            s.add(w)
            s.flush()
            id_ = w.id
        with self._lock:
            self._lock.notify_all()
        return id_

    def w_toku(self) -> dict[int, str]:
        with self._lock:
            return dict(self._w_toku)

    # --- „Zatrzymaj” i dopisek w trakcie ------------------------------------------------------------------------------

    def w_watku(self, miejsce: Miejsce, zlecajacy: str, *, w_tle: bool = False, na_zgode: bool = False) -> int | None:
        """Zlecenie tej osoby w tym wątku, które czeka albo trwa (najnowsze), albo None. Bez wątku (pusty `watek`):
        w całej rozmowie. `w_tle`: gdy takiego nie ma, także program w tle i czekanie na zgodę (dla „Zatrzymaj”);
        `na_zgode`: także czekanie na zgodę (dla „czekaj”)."""
        warunki = [
            ZlecenieWKolejce.kanal == miejsce.kanal,
            ZlecenieWKolejce.zespol == miejsce.zespol,
            ZlecenieWKolejce.rozmowa == miejsce.rozmowa,
            ZlecenieWKolejce.zlecajacy == zlecajacy,
        ]
        if miejsce.watek:
            warunki.append(ZlecenieWKolejce.watek == miejsce.watek)
        dalsze = [(po_tle.W_TLE, kolejka_zgody.NA_ZGODE)] if w_tle else [(kolejka_zgody.NA_ZGODE,)] if na_zgode else []
        with sesja() as s:
            for stany in ((CZEKA, PRACUJE), *dalsze):
                q = select(ZlecenieWKolejce.id).where(*warunki, ZlecenieWKolejce.stan.in_(stany))
                if (id_ := s.scalar(q.order_by(ZlecenieWKolejce.id.desc()).limit(1))) is not None:
                    return id_
        return None

    def w_rozmowie(self, miejsce: Miejsce, zlecajacy: str) -> list[tuple[int, str]]:
        """Zlecenia tej osoby z tej rozmowy (z każdego wątku), które czekają albo trwają, od najstarszego: numer i treść
        z dopiskami. Uruchomienia rutyn to nie jej bieżące prośby, więc ich tu nie ma."""
        from openkamil import pytania

        with sesja() as s:
            wiersze = s.execute(
                select(ZlecenieWKolejce.id, ZlecenieWKolejce.dane)
                .where(
                    ZlecenieWKolejce.kanal == miejsce.kanal,
                    ZlecenieWKolejce.zespol == miejsce.zespol,
                    ZlecenieWKolejce.rozmowa == miejsce.rozmowa,
                    ZlecenieWKolejce.zlecajacy == zlecajacy,
                    ZlecenieWKolejce.stan.in_((CZEKA, PRACUJE)),
                    ZlecenieWKolejce.rutyna_id.is_(None),
                )
                .order_by(ZlecenieWKolejce.id.desc())
                .limit(5)
            ).all()
        wynik = []
        for id_, dane in reversed(wiersze):
            d = json.loads(dane)
            zadanie = pytania.o_co_prosi(d.get("tekst") or "") or "(głosówka)"  # po karcie: bez poleceń programu
            tresc = [zadanie, *(z.get("tekst") or "" for z in d.get("zmiany") or [])]
            wynik.append((id_, _skrot(" / ".join(tresc), 1500)))
        return wynik

    def wstrzymaj_na_ocene(self, id_: int) -> Callable[[], None]:
        """Na czas rozstrzygania, czy nowa wiadomość to poprawka: praca w toku nic nie wysyła i się nie kończy."""
        with self._lock:
            st = self._sterowania.get(id_)
        return st.wstrzymaj_na_ocene() if st is not None else lambda: None

    def sterowanie(self, id_: int) -> Sterowanie | None:
        """Praca, która teraz trwa (formularze_w_toku.py). None: czeka na swoją kolej albo już się skończyła."""
        with self._lock:
            return self._sterowania.get(id_)

    def wiadomosc_zlecenia(self, id_: int) -> str:
        """Wiadomość, od której zlecenie się zaczęło."""
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            return (w.wiadomosc or "") if w is not None else ""

    def dociagnij_pliki(self, id_: int) -> list[str]:
        """Dosłane pliki trafiają do załączników pracy w toku. Zwraca uwagi o tych, których nie udało się pobrać.
        Czekające zlecenie pobierze je samo na starcie."""
        with self._lock:
            st = self._sterowania.get(id_)
        if st is None or st.dociagnij is None:
            return []
        try:
            return st.dociagnij()
        except Exception:
            log.exception("dosłane pliki zlecenia %s", id_)
            return ["Nie udało mi się pobrać dosłanego pliku (usterka po mojej stronie). Wyślij go jeszcze raz."]

    def zmien_dane(self, id_: int, zmiana: Callable[[dict], None]) -> None:
        """Zmiana zapisu zlecenia w miejscu, pod tą samą blokadą co dopiski."""
        with self._lock, sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is not None:
                d = json.loads(w.dane)
                zmiana(d)
                w.dane = json.dumps(d, ensure_ascii=False)

    def _zapisz_zmiany(self, id_: int, zmiany: list[dict]) -> None:
        with self._lock, sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is not None:
                w.dane = json.dumps({**json.loads(w.dane), "zmiany": zmiany}, ensure_ascii=False)

    def _zapisz_sesje(self, id_: int, w: object) -> None:
        """Sesja programu AI trafia do bazy od razu: po restarcie w środku długiej pracy Kamil wraca do niej, a nie
        zaczyna od zera."""
        if (zapis := _sesja_ai(w)) is None:
            return
        with self._lock, sesja() as s:
            wiersz = s.get(ZlecenieWKolejce, id_)
            if wiersz is not None and wiersz.stan in (PRACUJE, W_OKNIE):
                wiersz.dane = json.dumps({**json.loads(wiersz.dane), "wznowienie": zapis}, ensure_ascii=False)

    def _zapisz_postep(self, id_: int, odcisk: str) -> None:
        """Praca poszła naprzód: limity prób po restarcie i kolejnych czekań liczą się od nowa. Kończą tylko pracę,
        która stoi w miejscu, a nie długą."""
        with self._lock, sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.stan not in (PRACUJE, W_OKNIE):
                return
            d = json.loads(w.dane)
            if d.get("odcisk_postepu") == odcisk:
                return
            d.update(odcisk_postepu=odcisk, czekania=0)
            d.pop("limit_od", None)
            w.dane, w.proby = json.dumps(d, ensure_ascii=False), min(w.proby, 1)

    def dopisz(self, id_: int, tekst: str) -> str | None:
        """Słowa osoby do zlecenia w toku albo w kolejce. None: nie da się. Zwykle "": przyjęte i nie ma nic do
        powiedzenia (wystarczy `oznacz`). Tekst tylko wtedy, gdy bez niego osoba by utknęła: praca czeka na limit albo
        na konto AI."""
        if not isinstance(tekst, Zmiana):
            tekst = (tekst or "").strip()
        if not tekst:
            return None
        with self._lock:
            st = self._sterowania.get(id_)
        if st is not None and st.dopisz(tekst):
            return ""
        bez_konta = self._bez_konta(id_)
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.stan != CZEKA:
                return None
            d = json.loads(w.dane)
            if isinstance(tekst, Zmiana):  # poprawka, usunięcie, plik: obok treści zlecenia, z pierwszeństwem
                d["zmiany"] = [*(d.get("zmiany") or []), tekst.zapis()]
            else:
                _dolacz(d, tekst)
            # Zlecenie stanęło i czeka na kolejną próbę w ciemno, a osoba coś pisze („już opłacone”, „spróbuj teraz”):
            # próbujemy od razu. Przy znanej godzinie odnowienia limitu i bez konta AI próba nic by nie dała: mówimy
            # wtedy, na co zlecenie czeka, zamiast obiecywać pracę, która nie ruszy.
            stoi = bool(d.get("powod_przerwania")) and w.nie_przed is not None
            bez_konta = bez_konta and stoi and isinstance(d.get("na_konto"), dict)
            teraz = stoi and not bez_konta and not d.get("powiedziana_godzina")
            if teraz:
                d.update(czekania=0, na_slowo=True)
                if "na_konto" in d:
                    d["po_koncie"] = d.pop("na_konto")
            zaraz = teraz or (w.zrodlo == KARTA and not d.get("powod_przerwania"))  # nie czeka już na resztę kart
            r = s.execute(
                update(ZlecenieWKolejce)
                .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == CZEKA)
                .values(dane=json.dumps(d, ensure_ascii=False), nie_przed=None if zaraz else ZlecenieWKolejce.nie_przed)
            )
            if r.rowcount == 1:
                zl = odczytaj(w)[0]
                if bez_konta:
                    return _dalej_bez_konta(d, zl, tekst, self._przycisk_naprawy(zl, tekst))
                if stoi and not teraz:
                    ruszy = godzina(_do_minuty(_naiwna_utc(w.nie_przed)), _teraz())
                    return po_ludzku(f"Wrócę do tego sam {ruszy} („stop” anuluje).", zl, teraz=tekst)
                return ""
        # W tej chwili ruszyło: dopisek idzie już do pracy w toku.
        with self._lock:
            st = self._sterowania.get(id_)
        if st is not None and st.dopisz(tekst):
            return ""
        return None

    def oznacz(self, id_: int, rozmowa: Rozmowa, miejsce: Miejsce, nr: str, *, przenies: bool = True) -> None:
        """Przyjęta w trakcie pracy wiadomość `nr` dostaje ten sam znak pracy co zlecenie i zdejmie go jego koniec.
        `przenies`: wiadomość stoi w wątku pracy, więc „Kamil pracuje…” schodzi pod nią."""
        if not nr:
            return
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None:
                return
            zl, wiadomosc = odczytaj(w)
        nowy = nr != wiadomosc and nr not in (json.loads(w.dane).get(ZNAKI) or ())  # zlecająca ma już swój znak
        if nowy:  # sieć poza blokadą
            _znak(rozmowa, zl.miejsce, nr, True)
        with self._lock:
            st = self._sterowania.get(id_)
            with sesja() as s:
                w = s.get(ZlecenieWKolejce, id_)
                trwa = w is not None and (st is not None or w.stan == CZEKA)
                if trwa and nowy:
                    d = json.loads(w.dane)
                    d[ZNAKI] = list(dict.fromkeys([*(d.get(ZNAKI) or ()), nr]))
                    w.dane = json.dumps(d, ensure_ascii=False)
        if not trwa:  # praca skończyła się w międzyczasie
            if nowy:
                _znak(rozmowa, zl.miejsce, nr, False)
        elif przenies and st is not None and st.przenies_postep is not None:
            if (miejsce.rozmowa, miejsce.watek) == (zl.miejsce.rozmowa, zl.miejsce.watek):
                st.przenies_postep()

    @staticmethod
    def _znaki(id_: int) -> list[str]:
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            return [] if w is None else list(json.loads(w.dane).get(ZNAKI) or ())

    @staticmethod
    def _bez_konta(id_: int) -> bool:
        """Zlecenie czeka na konto AI, a konta dalej nie ma. Pytanie programu AI trwa, więc poza blokadą i zapisem."""
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.stan != CZEKA or not isinstance(json.loads(w.dane).get("na_konto"), dict):
                return False
            kanal = w.kanal
        return not konto_czeka.mozna_sprobowac(kanal)

    @staticmethod
    def jak_zlecajacy(id_: int, tekst: str, teraz: str = "") -> str:
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            return tekst if w is None else po_ludzku(tekst, odczytaj(w)[0], teraz=teraz)

    def _odp(self, id_: int, kto: str | None, odp: Odp) -> Odp:
        """Odpowiedź na kliknięcie w komunikatorze. Okno aplikacji (`kto` None) tłumaczy samo (jezyk_okna.py)."""
        return odp if kto is None else replace(odp, tekst=self.jak_zlecajacy(id_, odp.tekst))

    def zatrzymaj_zlecenie(self, id_: int, kto: str | None, *, wycofane: bool = False) -> Odp:
        """`wycofane`: osoba usunęła swoją prośbę, więc nie proponujemy „Wznów”."""
        return self._odp(id_, kto, self._zatrzymaj(id_, kto, wycofane))

    def wstrzymaj_zlecenie(self, id_: int, kto: str | None) -> Odp:
        """„czekaj”: jak „Zatrzymaj”, ale „dalej” wraca do tej samej pracy, także po pytaniach obok."""
        return self._odp(id_, kto, self._zatrzymaj(id_, kto, wstrzymanie=True))

    def wznow_po(self, id_: int, zmiana: str) -> bool:
        """„dalej” napisane, gdy zatrzymywana praca jeszcze staje: ruszy, gdy stanie."""
        with self._lock:
            st = self._sterowania.get(id_)
            if st is None or not (st.wstrzymane or st.na_slowo) or st.wycofane:
                return False
            st.wznow_po = "\n".join(x for x in (st.wznow_po, zmiana) if x)  # drugie „dalej” nie gubi zmiany
            return True

    def do_wznowienia(self, miejsce: Miejsce, zlecajacy: str, *, cala_rozmowa: bool = False) -> tuple[int, str] | None:
        """Praca tej osoby, do której wraca „dalej”: wstrzymana (także gdy po niej były pytania obok) albo ostatnia,
        jeśli stanęła. Oddaje numer i wątek; None: „dalej” nie znaczy tu powrotu do żadnej pracy."""
        warunki = [
            ZlecenieWKolejce.kanal == miejsce.kanal,
            ZlecenieWKolejce.zespol == miejsce.zespol,
            ZlecenieWKolejce.rozmowa == miejsce.rozmowa,
            ZlecenieWKolejce.zlecajacy == zlecajacy,
            ZlecenieWKolejce.rutyna_id.is_(None),
            ZlecenieWKolejce.zrodlo != "okno",
        ]
        zapytania = [[*warunki, ZlecenieWKolejce.watek == miejsce.watek]] if miejsce.watek else []
        if cala_rozmowa or not miejsce.watek:
            zapytania.append(warunki)
        with sesja() as s:
            for w_tym in zapytania:
                q = select(ZlecenieWKolejce).where(*w_tym).order_by(ZlecenieWKolejce.id.desc()).limit(200)
                wiersze = ((w, d) for w in s.scalars(q) if not (d := json.loads(w.dane)).get(ZGASZONY))
                for i, (w, d) in enumerate(itertools.islice(wiersze, 10)):  # zgaszone programy się nie liczą
                    wstrzymane = w.stan == ZATRZYMANE and d.get(KLUCZ_WSTRZYMANE)
                    if not (wstrzymane or (i == 0 and w.stan in (ZATRZYMANE, PRZERWANE))):
                        continue
                    koniec = w.zakonczono
                    if d.get("po_kopii") or d.get("wycofane") or koniec is None:
                        continue
                    if wstrzymane or _teraz() - _naiwna_utc(koniec) <= WZNOWIENIE_SLOWEM:  # pauza nie wygasa
                        return w.id, w.watek
        return None

    def dokoncz_slowem(self, id_: int, kto: str | None, zmiana: str) -> Odp:
        """„dalej” zamiast przycisku, ze zmianą, jeśli osoba ją od razu dodała."""
        if zmiana:
            self.zmien_dane(id_, lambda d: _dolacz(d, zmiana))
        return self.dokoncz_zlecenie(id_, kto)

    def _zatrzymaj(self, id_: int, kto: str | None, wycofane: bool = False, wstrzymanie: bool = False) -> Odp:
        """„Zatrzymaj”: zlecenie w kolejce nie ruszy, a praca w toku kończy się w kilka sekund.

        `kto`: osoba w zapisie kanał:zespół:osoba (może tylko zlecający); None: właściciel z aplikacji na tym komputerze."""
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None:
                return Odp(False, NIE_MA, koniec=True)
            if kto is not None and kto != f"{w.kanal}:{w.zespol}:{w.zlecajacy}":
                return Odp(False, TYLKO_ZLECAJACY)
            stan, kanal = w.stan, w.kanal
            programy = _programy_w_tle(s, w)
            w_polowie = _w_polowie(s, programy) if wstrzymanie else []
            if programy:
                s.execute(
                    update(ZlecenieWKolejce)
                    .where(ZlecenieWKolejce.id.in_(programy), ZlecenieWKolejce.stan == po_tle.W_TLE)
                    .values(stan=ZATRZYMANE, zakonczono=_teraz())
                )
            tylko_w_tle = programy and stan not in (CZEKA, PRACUJE)
            zl_w_tle = odczytaj(w)[0] if tylko_w_tle else None
            wznow = None if wycofane or wstrzymanie or w.zrodlo == "rutyna" else przycisk_wznow(id_)
            zl = odczytaj(w)[0] if stan in (CZEKA, kolejka_zgody.NA_ZGODE) else None
            # Powrót po karcie to dalszy ciąg, więc nie mówimy „nie zacząłem”.
            przerwane = w.zrodlo == KARTA or bool(json.loads(w.dane).get("nota_przerwania"))
            if stan == CZEKA:
                r = s.execute(
                    update(ZlecenieWKolejce)
                    .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == CZEKA)
                    .values(stan=ZATRZYMANE, zakonczono=_teraz())
                )
                if r.rowcount != 1:
                    stan = PRACUJE  # właśnie ruszyło
                else:
                    _rutyna_bez_wyniku(s, w.rutyna_id, ZATRZYMANE)
            elif stan == kolejka_zgody.NA_ZGODE:  # czekało tylko na zgodę systemu: samo już nie wróci
                w.stan, w.zakonczono = ZATRZYMANE, _teraz()
                przerwane, wznow, stan = True, None, CZEKA
        if wstrzymanie or wycofane:
            self.zmien_dane(id_, lambda d: d.update({KLUCZ_WSTRZYMANE: True} if wstrzymanie else {"wycofane": True}))
        if w_polowie:
            self.zmien_dane(id_, lambda d: d.update({PRZY_PAUZIE: w_polowie}))
        for program in () if tylko_w_tle else programy:
            if program != id_:
                self.zmien_dane(program, lambda d: d.update({ZGASZONY: True}))
        if stan == CZEKA and (znaki := self._znaki(id_)):  # praca w toku zdejmie je sama
            with self._lock:
                rozmowa_znakow = self._kanaly.get(kanal)
            for nr in znaki if rozmowa_znakow is not None else ():
                _znak(rozmowa_znakow, zl.miejsce, nr, False)
        po_tle.zatrzymaj(programy)
        kolejka_zgody.zamknij(self, id_)  # dalszy ciąg czekający na zgodę systemu też nie wraca
        if stan != PRACUJE:  # praca w toku zgasi swoje karty, gdy stanie (`_prowadz`)
            pytania.koniec_pracy(id_, zatrzymana=True)
        if zl_w_tle is not None:
            with self._lock:
                rozmowa = self._kanaly.get(kanal)
            w_watku = False
            if rozmowa is not None:
                try:
                    self._napisz(rozmowa, zl_w_tle, ZATRZYMANE_W_TLE, None)
                    w_watku = True
                except Exception:
                    log.exception("informacja o zatrzymaniu programu w tle, zlecenie %s", id_)
            return Odp(True, ZATRZYMANE_W_TLE, w_watku=w_watku)
        if stan == CZEKA and zl is not None:
            with self._lock:
                rozmowa = self._zywe.pop(id_, None) or self._kanaly.get(kanal)
                self._zapowiedziane.discard(id_)
            self._bez_przyciskow(id_)
            if wstrzymanie:
                from openkamil import wykonawca

                if w_polowie:
                    tekst = wykonawca.wstrzymane_z_programami(w_polowie)
                else:
                    tekst = wykonawca.WSTRZYMANE if przerwane else WSTRZYMANE_PRZED
            else:
                tekst = ZATRZYMANE_CZEKAJACE if przerwane else ZATRZYMANE_PRZED
            w_watku = False
            if rozmowa is not None:
                try:
                    self._napisz(rozmowa, zl, tekst, wznow)
                    w_watku = True
                except Exception:
                    log.exception("informacja o zatrzymaniu zlecenia %s", id_)
            if zl.wznowienie is not None:  # katalog sesji, do której Kamil miał wrócić
                shutil.rmtree(zl.wznowienie.katalog, ignore_errors=True)
            return Odp(True, tekst, w_watku=w_watku)
        if stan != PRACUJE:  # drugi klik „Zatrzymaj” to nie „skończone”: człowiek sam je zatrzymał
            return Odp(False, JUZ_ZATRZYMANE if stan == ZATRZYMANE else JUZ_SKONCZONE, koniec=True)
        with self._lock:
            st = self._sterowania.get(id_)
            if st is None:
                return Odp(False, NIE_TUTAJ)
            zmiana, st.wznow_po = st.wznow_po, None  # ostatnie słowo wygrywa: wcześniejsze „dalej” nie wznawia
        st.wycofane, st.wstrzymane, st.przy_pauzie = wycofane, wstrzymanie, w_polowie
        st.na_slowo = True
        if zmiana or not wstrzymanie:

            def po_nowym_zatrzymaniu(d: dict) -> None:
                if zmiana:
                    _dolacz(d, zmiana)  # zostaje na następne „dalej”
                if not wstrzymanie:
                    d.pop(KLUCZ_WSTRZYMANE, None)

            self.zmien_dane(id_, po_nowym_zatrzymaniu)
        # Kończenie programu AI trwa do 2 s na proces: w tle, żeby przycisk odpowiedział od razu.
        threading.Thread(target=st.zatrzymaj, name=f"zatrzymaj-{id_}", daemon=True).start()
        return Odp(True, WSTRZYMUJE if wstrzymanie else ZATRZYMUJE)

    def koniec_programu(
        self, wiersz: int, rozmowa: Rozmowa, program: object, polecenie: str, pliki: tuple[Path, ...], wyjscie: Path
    ) -> None:
        """Program w tle skończył. Jedno zadanie człowieka to jedno zlecenie: pracujące dostaje tylko wiadomość,
        czekające dostaje wynik do siebie, a gdy żadnego nie ma, rusza jedno, po ostatnim programie tego zadania."""
        with self._programy_lock:
            with self._lock, sesja() as s:
                w = s.get(ZlecenieWKolejce, wiersz)
                if w is None or w.stan != po_tle.W_TLE:
                    return
                d = json.loads(w.dane)
                d["wynik_programu"] = {
                    "polecenie": polecenie,
                    "pliki": [str(p) for p in pliki],
                    "wyjscie": str(wyjscie),
                }
                w.dane = json.dumps(d, ensure_ascii=False)
                klucz = (w.kanal, w.zespol, w.rozmowa, w.zlecajacy, d.get("ciag") or _nowy_ciag(w))
                zywe = [
                    (x.id, x.stan)
                    for x in s.scalars(
                        select(ZlecenieWKolejce)
                        .where(ZlecenieWKolejce.stan.in_((CZEKA, PRACUJE)))
                        .order_by(ZlecenieWKolejce.id.desc())
                    )
                    if ten_sam_ciag(x, klucz)
                ]
                sterowania = [self._sterowania[i] for i, stan in zywe if stan == PRACUJE and i in self._sterowania]

            def doszlo() -> None:
                zapisz_program_oddany(wiersz)
                with sesja() as s:
                    s.execute(delete(ZlecenieWKolejce).where(ZlecenieWKolejce.id == wiersz))

            def nie_doszlo() -> None:
                self.koniec_programu(wiersz, rozmowa, program, polecenie, pliki, wyjscie)

            nazwy = ", ".join(p.name for p in pliki)
            tekst = (
                f"[OpenKamil: skończył się program w tle „{d.get('opis')}” uruchomiony w tym zadaniu"
                + (f" (id {program.id})" if program is not None else "")
                + ". Wyjście: powloka_podglad z tym id."
                + (f" Jego gotowe pliki są już u Ciebie: {nazwy}." if nazwy else "")
                + " To nie jest wiadomość od osoby i nie trzeba jej o tym pisać: sprawdź wynik i pracuj dalej.]"
            )
            for st in sterowania:
                if st.skonczone or st.czy_zatrzymane:
                    continue
                if pliki and st.przyjmij_pliki is not None:
                    st.przyjmij_pliki(pliki)
                if st.zawiadom(tekst, doszlo, nie_doszlo):
                    return
            with self._lock, sesja() as s:
                for i, stan in zywe:
                    if stan != CZEKA or (x := s.get(ZlecenieWKolejce, i)) is None or x.stan != CZEKA:
                        continue
                    dolacz_programy(x, [d["wynik_programu"]], [])
                    s.commit()
                    doszlo()
                    return
            self._oddaj_programy(klucz, rozmowa)

    def _oddaj_programy(self, klucz: tuple, rozmowa: Rozmowa | None = None) -> None:
        """Gdy żaden program zadania `klucz` już nie działa, wszystkie ich wyniki idą do jednego nowego zlecenia."""
        with self._programy_lock:
            with sesja() as s:
                wiersze = [
                    w
                    for w in s.scalars(
                        select(ZlecenieWKolejce)
                        .where(ZlecenieWKolejce.stan == po_tle.W_TLE)
                        .order_by(ZlecenieWKolejce.id)
                    )
                    if ten_sam_ciag(w, klucz)
                ]
                dane = [json.loads(w.dane) for w in wiersze]
                if not wiersze or any("wynik_programu" not in d for d in dane):
                    return
                ids = [w.id for w in wiersze]
                zl = odczytaj(wiersze[-1])[0]
                oddane = _oddane_w_ciagu(ids[-1])
            rozmowa = rozmowa or self._kanaly.get(klucz[0])
            if rozmowa is None:
                return
            wyniki = [d["wynik_programu"] for d in dane]
            czesci = [x["polecenie"] for x in wyniki]
            if len(wyniki) > 1:
                czesci.append(
                    f"Programów było {len(wyniki)}: wyjścia wcześniejszych to wyjscie-1.txt i dalsze w załącznikach."
                )
            if oddane:
                czesci.append(
                    "Osoba dostała już od Ciebie odpowiedź w tym zadaniu: tego, co już ma, nie rób i nie wysyłaj "
                    "drugi raz. Napisz tylko to, co nowe."
                )
            rozmowa.wznow(
                zl.miejsce,
                zl.zlecajacy,
                None,
                po_tle.dalszy_ciag("\n\n".join(czesci), replace(zl, tekst=dane[-1].get("zadanie") or zl.tekst)),
                zl.prywatna,
                zalaczniki=Path(zbierz_wyjscia(wyniki)),
                gotowe=tuple(Path(p) for x in wyniki for p in x["pliki"]),
                od_innej=zl.od_innej,
                tekst_programu=zl.tekst_programu,
                slowa=zl.wlasne,
                ciag=zl.ciag,
            )
            for i in ids:  # dopiero teraz: gdy wznowienie się nie uda, powrót zostaje na następne uruchomienie
                zapisz_program_oddany(i)
            with sesja() as s:
                s.execute(delete(ZlecenieWKolejce).where(ZlecenieWKolejce.id.in_(ids)))

    def zatrzymaj_w_watku(self, miejsce: Miejsce, zlecajacy: str, *, bez: int | None = None) -> list[str]:
        """To, co „Zatrzymaj”, dla wszystkiego tej osoby w tym wątku (poza zleceniem `bez`, które o to prosi): inne
        zlecenia i programy w tle. Cudzych nie rusza. Oddaje, co zatrzymał."""
        warunki = [
            ZlecenieWKolejce.kanal == miejsce.kanal,
            ZlecenieWKolejce.zespol == miejsce.zespol,
            ZlecenieWKolejce.rozmowa == miejsce.rozmowa,
            ZlecenieWKolejce.zlecajacy == zlecajacy,
            ZlecenieWKolejce.rutyna_id.is_(None),
        ]
        if miejsce.watek:
            warunki.append(ZlecenieWKolejce.watek == miejsce.watek)

        def co(d: dict) -> str:
            return _skrot(d.get("opis") or d.get("zadanie") or d.get("tekst") or "bez opisu", 100)

        stany = (CZEKA, PRACUJE, po_tle.W_TLE, kolejka_zgody.NA_ZGODE)
        with sesja() as s:
            q = select(ZlecenieWKolejce).where(*warunki, ZlecenieWKolejce.stan.in_(stany)).order_by(ZlecenieWKolejce.id)
            wszystko = [(w.id, w.stan, json.loads(w.dane)) for w in s.scalars(q)]
        zatrzymane = []
        programy = [i for i, stan, _ in wszystko if stan == po_tle.W_TLE]
        if programy:  # najpierw programy, żeby żaden nie wrócił, gdy stają zlecenia
            with self._lock, sesja() as s:
                s.execute(
                    update(ZlecenieWKolejce)
                    .where(ZlecenieWKolejce.id.in_(programy), ZlecenieWKolejce.stan == po_tle.W_TLE)
                    .values(stan=ZATRZYMANE, zakonczono=_teraz())
                )
            po_tle.zatrzymaj(programy)
            zatrzymane += [f"program w tle „{co(d)}”" for _, stan, d in wszystko if stan == po_tle.W_TLE]
        for i, stan, d in wszystko:
            if i != bez and stan != po_tle.W_TLE and self._zatrzymaj(i, None).ok:
                zatrzymane.append(f"zlecenie „{co(d)}”")
        return zatrzymane

    def inne_watki(self, miejsce: Miejsce, zlecajacy: str) -> list[tuple[str, str]]:
        """To, co ta osoba ma w toku w innych wątkach tej samej rozmowy, od najstarszego: (wątek, jej prośba). W rozmowie
        prywatnej każda wiadomość zaczyna nowy wątek, więc „stop, już nie trzeba” zwykle dotyczy czegoś stąd."""
        with sesja() as s:
            q = (
                select(ZlecenieWKolejce.watek, ZlecenieWKolejce.dane)
                .where(
                    ZlecenieWKolejce.kanal == miejsce.kanal,
                    ZlecenieWKolejce.zespol == miejsce.zespol,
                    ZlecenieWKolejce.rozmowa == miejsce.rozmowa,
                    ZlecenieWKolejce.zlecajacy == zlecajacy,
                    ZlecenieWKolejce.rutyna_id.is_(None),
                    ZlecenieWKolejce.watek.not_in(("", miejsce.watek or "")),
                    ZlecenieWKolejce.stan.in_((CZEKA, PRACUJE, po_tle.W_TLE)),
                )
                .order_by(ZlecenieWKolejce.id)
            )
            watki: dict[str, str] = {}
            for watek, dane in s.execute(q):
                d = json.loads(dane)
                watki.setdefault(watek, _skrot(d.get("opis") or d.get("zadanie") or d.get("tekst"), 200))
        return list(watki.items())

    def zatrzymaj_program(self, program: str) -> None:
        """„Zatrzymaj” przy jednym programie na liście w oknie: inne programy tego wątku działają dalej. Gdy zlecenie,
        które go uruchomiło, już się skończyło, mówimy w wątku, że Kamil po wynik nie wróci."""

        id_ = po_tle.wiersz(program)
        zl, kanal = None, ""
        if id_ is not None:
            with sesja() as s:
                w = s.get(ZlecenieWKolejce, id_)
                if w is not None and w.stan == po_tle.W_TLE:
                    w.stan, w.zakonczono = ZATRZYMANE, _teraz()
                    rodzic = json.loads(w.dane).get("rodzic")
                    r = s.get(ZlecenieWKolejce, rodzic) if rodzic is not None else None
                    if r is None or r.stan not in (CZEKA, PRACUJE):
                        zl, kanal = odczytaj(w)[0], w.kanal
            po_tle.zatrzymaj([id_])
            if w is not None:  # wyniki pozostałych programów tego zadania nie czekają już na ten
                d = json.loads(w.dane)
                self._oddaj_programy((w.kanal, w.zespol, w.rozmowa, w.zlecajacy, d.get("ciag") or _nowy_ciag(w)))
        komputer.zatrzymaj_w_tle(program)
        if zl is not None:
            with self._lock:
                rozmowa = self._kanaly.get(kanal)
            if rozmowa is not None:
                try:
                    self._napisz(rozmowa, zl, ZATRZYMANE_W_TLE, None)
                except Exception:
                    log.exception("informacja o zatrzymaniu programu %s", program)

    def dokoncz_zlecenie(self, id_: int, kto: str | None) -> Odp:
        return self._odp(id_, kto, self._dokoncz(id_, kto))

    def _dokoncz(self, id_: int, kto: str | None) -> Odp:
        """„Dokończ”: przerwane zlecenie (restart aplikacji, problem z kontem AI) wraca do kolejki jako to samo
        zlecenie, z tym samym wątkiem i historią. Kamil dostaje notę, żeby najpierw sprawdził, co już zrobiono.
        Zlecenie, które stanęło i czeka na kolejną próbę, rusza od razu. „Wznów” to samo dla zatrzymanego przez osobę.

        `kto`: osoba w zapisie kanał:zespół:osoba (może tylko zlecający); None: właściciel z aplikacji na tym komputerze."""
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None:
                return Odp(False, NIE_MA)
            if kto is not None and kto != f"{w.kanal}:{w.zespol}:{w.zlecajacy}":
                return Odp(False, DOKONCZ_TYLKO_ZLECAJACY)
            d = json.loads(w.dane)
            stan = w.stan
            czeka_po_przerwaniu = stan == CZEKA and w.nie_przed is not None and bool(d.get("powod_przerwania"))
            if stan == PRACUJE or (stan == CZEKA and not czeka_po_przerwaniu):
                return Odp(False, DOKONCZ_TRWA)
            # Zamknięte po „Zleć jeszcze raz” też jest zatrzymane, ale jego praca idzie już jako nowe zlecenie.
            if stan not in (PRZERWANE, CZEKA, ZATRZYMANE) or (stan == ZATRZYMANE and d.get("po_kopii")):
                return Odp(False, DOKONCZ_NIE_TEN_STAN)
            if w.zrodlo == "rutyna":
                return Odp(False, DOKONCZ_RUTYNA)
            _oznacz_dawne_karty(s, w, d)
            if d.get("po_kopii"):
                if kto is None and cudze_prywatne(w, d):
                    return Odp(False, DOKONCZ_TYLKO_ZLECAJACY)
                # Kolejka zajrzy sama w następnym takcie (TIK), już po zapisaniu tej transakcji.
                przyciski, kanal = d.pop(PRZYCISKI, []), w.kanal
                if not _jeszcze_raz(s, w, d):
                    return Odp(False, DOKONCZ_TRWA)
                self._zdejmij_powrot(kanal, w.zespol, przyciski)
                return Odp(True, JESZCZE_RAZ_OK)
            wlasna = d["nota_zlecenia"] if "nota_zlecenia" in d else d.get("nota")  # bez opisu poprzedniej przerwy
            wznawiam = stan == ZATRZYMANE
            if wznawiam:
                d["wznowienie"] = None  # zatrzymanie sprząta tamtą sesję AI
            slady = ("dokoncz", "nota_przerwania", "powod_przerwania", "po_restarcie")
            po_pauzie = None
            if opisy := d.get(PRZY_PAUZIE):
                po_pauzie = NOTA_PO_PAUZIE.format(opisy="; ".join(f"„{o}”" for o in opisy))
            if wznawiam and not w.proby and w.zrodlo != KARTA and not any(d.get(x) for x in slady):
                if po_pauzie:  # zlecenie jeszcze nie ruszyło, ale pauza zgasiła programy
                    d.setdefault("nota_zlecenia", d.get("nota"))
                    d["nota"] = "\n".join(x for x in (d.get("nota"), po_pauzie) if x)
            else:
                nota = _z_nota(wlasna, NOTA_WZNOW if wznawiam else NOTA_DOKONCZ)
                nota = "\n".join(x for x in (nota, d.get("nota_przerwania"), po_pauzie) if x)
                d.update(nota=nota, dokoncz=True, po_restarcie=False, czekania=0, powod_przerwania=None)
                d.pop("limit_od", None)
            d.pop("odpowiedziane", None)
            d.pop(STOP, None)
            d.pop(KLUCZ_WSTRZYMANE, None)
            d.pop(PRZY_PAUZIE, None)
            d.pop("na_konto", None)
            d.pop("po_koncie", None)
            przyciski, kanal, zespol = d.pop(PRZYCISKI, []), w.kanal, w.zespol
            r = s.execute(
                update(ZlecenieWKolejce)
                .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == stan)
                .values(
                    stan=CZEKA,
                    proby=0,
                    blad=None,
                    zakonczono=None,
                    nie_przed=None,
                    dane=json.dumps(d, ensure_ascii=False),
                )
            )
            if r.rowcount != 1:  # ktoś kliknął w tej samej chwili
                return Odp(False, DOKONCZ_TRWA)
        with self._lock:
            self._lock.notify_all()
        self._zdejmij_powrot(kanal, zespol, przyciski)
        return Odp(True, WZNOWIONE if wznawiam else DOKONCZ_OK)

    def zapamietaj_przycisk(
        self, przycisk: Przycisk, miejsce: Miejsce, nr: str, tekst: str, wzmianka: str | None
    ) -> None:
        """Wysłana wiadomość z przyciskiem powrotu do pracy: `_dokoncz` zdejmie go, którąkolwiek drogą praca ruszy."""
        if przycisk.akcja != AKCJA_DOKONCZ or not przycisk.wartosc.isdigit():
            return
        wpis = [miejsce.rozmowa, miejsce.watek, nr, tekst, wzmianka]
        self.zmien_dane(int(przycisk.wartosc), lambda d: d.setdefault(PRZYCISKI, []).append(wpis))

    def _zdejmij_powrot(self, kanal: str, zespol: str, przyciski: list) -> None:
        """Obok: łącze nie wstrzymuje wznowienia, a przycisk, który został, i tak odpowie, że praca już trwa."""
        rozmowa = self._kanaly.get(kanal)  # bez blokady: `_dokoncz` woła to także w otwartym zapisie
        zdejmij = getattr(getattr(rozmowa, "kanal", None), "zdejmij_przycisk", None)
        if zdejmij is None or not przyciski:
            return

        def po_kolei() -> None:
            for czat, watek, nr, tekst, wzmianka in przyciski:
                try:
                    zdejmij(Miejsce(kanal, zespol, czat, watek), nr, tekst, wzmianka)
                except Exception as e:  # noqa: BLE001
                    log.warning("przycisk powrotu został w wątku: %s", type(e).__name__)

        threading.Thread(target=po_kolei, name="kolejka-powrot", daemon=True).start()

    def lista(self) -> list[dict]:
        """Zlecenia, które czekają albo trwają (dla aplikacji: lista „W toku” z przyciskiem Zatrzymaj)."""
        with sesja() as s:
            wiersze = s.scalars(
                select(ZlecenieWKolejce)
                .where(
                    ZlecenieWKolejce.stan.in_((CZEKA, PRACUJE, kolejka_zgody.NA_ZGODE)),
                    ZlecenieWKolejce.zrodlo != "okno",
                )
                .order_by(ZlecenieWKolejce.id)
            ).all()
            out = []
            for w in wiersze:
                d = json.loads(w.dane)
                out.append(
                    {
                        "id": w.id,
                        "stan": CZEKA if w.stan == kolejka_zgody.NA_ZGODE else w.stan,
                        "na_zgode": d.get("rodzaje") if w.stan == kolejka_zgody.NA_ZGODE else None,
                        "kanal": w.kanal,
                        "zespol": w.zespol,
                        "zlecajacy": w.zlecajacy,
                        "tekst": (d.get("tekst") or "")[:300],
                        "utworzono": w.utworzono.isoformat() if w.utworzono else None,
                        "zaczeto": w.zaczeto.isoformat() if w.zaczeto else None,
                        # Czekanie na konto AI i na inne prace nie ma godziny: `nie_przed` jest wtedy tylko zapasem.
                        "nie_przed": n.isoformat()
                        if (n := _naiwna_utc(w.nie_przed)) and not d.get("na_konto") and not d.get(PO_PRACACH)
                        else None,
                    }
                )
        return out

    def przerwane(self, dni: int = PRZERWANE_DNI, ile: int = 20) -> list[dict]:
        """Przerwane zlecenia z komunikatorów z ostatnich dni, od najnowszych (dla aplikacji: „Dokończ”).

        Bez uruchomień stałych zadań: te ruszają same o następnej porze."""
        with sesja() as s:
            wiersze = s.scalars(
                select(ZlecenieWKolejce)
                .where(
                    ZlecenieWKolejce.stan == PRZERWANE,
                    # „okno”: przerwanie dostaje sama rozmowa w oknie, razem z „Dokończ”.
                    ZlecenieWKolejce.zrodlo.not_in(("rutyna", "okno")),
                    # Puste: autor nie dostał jeszcze wiadomości (np. komunikator się nie podłączył).
                    ZlecenieWKolejce.zakonczono.is_(None)
                    | (ZlecenieWKolejce.zakonczono >= _teraz() - timedelta(days=dni)),
                )
                .order_by(ZlecenieWKolejce.zakonczono.desc(), ZlecenieWKolejce.id.desc())
                .limit(ile)
            ).all()
            pary = [(w, json.loads(w.dane)) for w in wiersze]
            return [
                {
                    "id": w.id,
                    "kanal": w.kanal,
                    "zespol": w.zespol,
                    "zlecajacy": w.zlecajacy,
                    "tekst": (d.get("tekst") or "")[:300],
                    "przerwano": k.isoformat() if (k := _naiwna_utc(w.zakonczono)) else None,
                    "po_kopii": d.get("po_kopii"),
                }
                for w, d in pary
                if not (d.get("po_kopii") and cudze_prywatne(w, d))
            ]

    # --- start i restart ---------------------------------------------------------------------------------------------

    def start(self) -> None:
        if self.dziala:
            return
        self._koniec = False
        self.podnies_po_restarcie()
        self._karty = szkice.po_restarcie()
        karty_po_restarcie.przywroc()
        self._watek = threading.Thread(target=self._petla, name="kolejka-zlecen", daemon=True)
        self._watek.start()

    def zatrzymaj(self, czekaj: float = 5.0) -> None:
        """Koniec dyspozytora (testy, zamykanie). Zlecenia w toku kończą się same."""
        with self._lock:
            self._koniec = True
            self._lock.notify_all()
        if self._watek is not None:
            self._watek.join(czekaj)
        self._watek = None

    def podnies_po_restarcie(self) -> None:
        """Zlecenia, które w chwili wyłączenia były w toku: jeszcze raz albo uczciwa informacja w wątku."""
        oddane: list[tuple[int, str | None]] = []  # rutyny, których wynik dotarł tuż przed wyłączeniem
        niedokonczone: set[int] = set()
        w_rozmowach: list[tuple[dict, Zlecenie, str, bool]] = []  # z okna albo telefonu, których nie wznawiamy
        with sesja() as s:
            stojace = ZlecenieWKolejce.stan.in_((PRACUJE, W_OKNIE)) | (
                # „Zatrzymaj” w oknie tuż przed zniknięciem programu: rozmowa ma jeszcze „Kamil pracuje…”.
                (ZlecenieWKolejce.zrodlo == "okno") & (ZlecenieWKolejce.stan == ZATRZYMANE)
            )
            for w in s.scalars(select(ZlecenieWKolejce).where(stojace)).all():
                if w.id in self._w_toku or zlecenia_okna.zywe(w.id):
                    continue
                d = json.loads(w.dane)
                if (okno := d.get("okno")) and zlecenia_okna.wynik_juz_jest(s, okno):
                    s.delete(w)
                    continue
                zatrzymane = w.stan == ZATRZYMANE or d.get(STOP)
                if zatrzymane:
                    if okno:
                        w_rozmowach.append((okno, odczytaj(w)[0], zlecenia_okna.ZATRZYMANE, True))
                        s.delete(w)
                    else:
                        w.stan, w.zakonczono = ZATRZYMANE, _teraz()
                    continue
                w_trakcie = _w_trakcie_dzialania(s, w, d)
                karty = [] if w_trakcie or d.get("odpowiedziane") else _karty_bez_numeru(s, w)
                if w_trakcie:
                    w.stan, w.blad = PRZERWANE, PRZERWANE_SZKIC
                elif d.get("odpowiedziane"):
                    w.stan, w.zakonczono = GOTOWE, _teraz()  # wynik już u osoby: nie robimy tego drugi raz
                elif karty:
                    w.stan, w.blad = PRZERWANE, PRZERWANE_KARTA
                elif w.proby >= MAX_PROB:
                    w.stan, w.blad = PRZERWANE, PRZERWANE_PROBY
                    _rutyna_bez_wyniku(s, w.rutyna_id, "blad")
                else:
                    d["nota"], d["po_restarcie"] = _z_nota(d.get("nota"), NOTA_PO_RESTARCIE), True
                    w.stan, w.dane = CZEKA, json.dumps(d, ensure_ascii=False)
                if w.rutyna_id is not None and (w_trakcie or karty or w.stan == GOTOWE):
                    oddane.append((w.rutyna_id, d.get("odcisk")))
                if w.stan != GOTOWE:
                    niedokonczone.add(w.id)
                log.info("zlecenie %s po restarcie: %s", w.id, w.stan)
                if okno and w.stan != CZEKA:  # rozmowa w aplikacji dostaje to w miejscu „Kamil pracuje…”
                    if w.stan == PRZERWANE:
                        w_rozmowach.append((okno, odczytaj(w)[0], w.blad, False))
                    s.delete(w)
            po_tle.po_restarcie(s, niedokonczone)
        for okno, zl, tekst, zatrzymane in w_rozmowach:
            zlecenia_okna.zamknij(okno, zl, tekst, zatrzymane=zatrzymane)
        # Bez tego zapisu zadanie „gdy coś się zmieni” uznałoby zmianę za nową i oddało wynik drugi raz.
        for rutyna_id, odcisk in oddane:
            self._po_rutynie(rutyna_id, True, None, odcisk, None)

    # --- dyspozytor --------------------------------------------------------------------------------------------------

    def _petla(self) -> None:
        sygnal = 0.0
        while True:
            with self._lock:
                if self._koniec:
                    return
            try:
                self._powiadom_przerwane()
                self._wroc_do_kart()
                self._pilnuj_kont()
                kolejka_zgody.pilnuj(self)
                if time.monotonic() >= self._bloki_kiedy:
                    self._bloki_kiedy = time.monotonic() + SYGNAL_CO
                    kolejka_bloki.pilnuj(self, self._bloki_proby)
                self._oddaj_zalegle()
                self._rozdziel()
                sygnal += TIK
                if sygnal >= SYGNAL_CO:
                    sygnal = 0.0
                    self._sygnal_zycia()
                    self._karty += szkice.wygas(pokaz=False)  # aplikacja stoi otwarta dłużej niż ważność karty
            except Exception:
                log.exception("dyspozytor zleceń")
            with self._lock:
                if not self._koniec:
                    self._lock.wait(TIK)

    def _wroc_do_kart(self) -> None:
        """Karty przerwane w trakcie wykonania i wygasłe: karta i pasek mówią prawdę, a po przerwanej Kamil wraca do
        zadania, gdy jego komunikator już działa."""
        from openkamil import narzedzia  # tu, nie na górze: narzędzia importują ten moduł

        for sz in list(self._karty):
            if self._kanaly.get(sz.kanal or "") is not None:
                self._karty.remove(sz)
                narzedzia.pokaz_wynik_na_karcie(sz.id, "")  # bez tego karta miałaby dalej „Zatwierdź”
                szkice.po_rozstrzygnieciu(sz.id)
                if sz.stan == szkice.WYGASL:  # nikt niczego nie rozstrzygnął, więc nie ma do czego wracać
                    return  # jedna na obieg: po długiej przerwie bywa ich dużo, a zlecenia nie mogą na nie czekać
                po_zgodzie.wroc(sz)

    def _rozmowa_dla(self, id_: int, kanal: str) -> Rozmowa | None:
        return self._zywe.get(id_) or self._kanaly.get(kanal)

    def _zajete_miejsca(self) -> int:
        """Wywołuj z blokadą."""
        return len(self._w_toku) - len(self._na_przerwie)

    def _wroc_z_przerwy(self, przed: float | None = None) -> None:
        """Wolne miejsca dostają prace po przerwie, najpierw te, które czekają najdłużej (`przed`: tylko takie, które
        czekają od tej chwili albo dłużej)."""
        with self._lock:
            wolne = self.naraz - self._zajete_miejsca()
            for id_, od in sorted(self._na_przerwie.items(), key=lambda x: x[1]):
                if wolne <= 0 or (przed is not None and od > przed):
                    break
                del self._na_przerwie[id_]
                wolne -= 1
                self._lock.notify_all()

    def _gotowe(self) -> tuple[list, set[tuple]]:
        """Czekające zlecenia, które mogą ruszyć teraz, i wątki, w których ktoś już pracuje (na nie czeka powrót po
        karcie)."""
        with sesja() as s:
            kandydaci = s.execute(
                select(
                    ZlecenieWKolejce.id,
                    ZlecenieWKolejce.zlecajacy,
                    ZlecenieWKolejce.kanal,
                    ZlecenieWKolejce.zrodlo,
                    ZlecenieWKolejce.zespol,
                    ZlecenieWKolejce.rozmowa,
                    ZlecenieWKolejce.watek,
                    ZlecenieWKolejce.proby,
                    ZlecenieWKolejce.rutyna_id,
                )
                .where(
                    ZlecenieWKolejce.stan == CZEKA,
                    or_(ZlecenieWKolejce.nie_przed.is_(None), ZlecenieWKolejce.nie_przed <= _teraz()),
                )
                .order_by(ZlecenieWKolejce.id)
                .limit(500)
            ).all()
        with self._lock:
            w_toku = list(self._w_toku)
            # Zlecenie odłożone przed chwilą może jeszcze pisać osobie, kiedy wróci: drugi raz rusza dopiero po tym,
            # bo inaczej dwie prace robiłyby to samo.
            kandydaci = [
                k for k in kandydaci if k.id not in self._w_toku and self._rozmowa_dla(k.id, k.kanal) is not None
            ]
        zajete: set[tuple] = set()
        if w_toku and any(k.zrodlo == KARTA for k in kandydaci):
            with sesja() as s:
                zajete = {
                    tuple(w)
                    for w in s.execute(
                        select(
                            ZlecenieWKolejce.kanal,
                            ZlecenieWKolejce.zespol,
                            ZlecenieWKolejce.rozmowa,
                            ZlecenieWKolejce.watek,
                        ).where(ZlecenieWKolejce.id.in_(w_toku))
                    )
                }
        return kandydaci, zajete

    @staticmethod
    def _swieze(k, zajete: set[tuple]) -> bool:
        """Prośba człowieka, która jeszcze nie ruszała (więc może być krótka) i nie czeka na zajęty wątek."""
        watek = (k.kanal, k.zespol, k.rozmowa, k.watek)
        return k.proby == 0 and k.rutyna_id is None and not (k.zrodlo == KARTA and watek in zajete)

    def _popros_o_miejsce(self) -> None:
        """Miejsc brak, a czeka świeża prośba człowieka: tyle długich prac przerywa przebieg i oddaje miejsce, ile
        takich próśb, najpierw te, które trwają najdłużej. Żadna nie czeka: prośby odwołane."""
        with self._lock:
            pelno = self._zajete_miejsca() >= self.naraz
            pracuja = [st for i, st in self._sterowania.items() if i in self._w_toku and i not in self._na_przerwie]
        pilne = 0
        if pelno:
            kandydaci, zajete = self._gotowe()
            pilne = sum(self._swieze(k, zajete) for k in kandydaci)
        poproszone = [st for st in pracuja if "kolejka" in st.prosby]
        if not pilne:
            for st in poproszone:
                st.odwolaj_prosbe("kolejka")
            return
        pozostale = sorted((st for st in pracuja if "kolejka" not in st.prosby), key=lambda st: st.trwa_od)
        for st in pozostale[: max(0, pilne - len(poproszone))]:
            st.popros_o_miejsce("kolejka")

    def _przerwa(self, id_: int, st: Sterowanie, zl: Zlecenie, powiedz: Callable[[str], None] | None = None) -> None:
        """Długa praca między przebiegami: gdy miejsc brak, a inne zlecenie czeka, oddaje swoje i wraca, gdy któreś
        się zwolni. Programu AI w tym czasie nie ma, więc liczba procesów nie rośnie."""
        with self._lock:
            if self._koniec or not self.dziala or self._zajete_miejsca() < self.naraz:
                return
        kandydaci, zajete = self._gotowe()
        if all(k.zrodlo == KARTA and (k.kanal, k.zespol, k.rozmowa, k.watek) in zajete for k in kandydaci):
            return  # nikt nie czeka na to miejsce
        with self._lock:
            self._na_przerwie[id_] = time.monotonic()
            pierwszy_raz = id_ not in self._przepuscil
            self._przepuscil.add(id_)
            if "kolejka" in st.prosby:
                self._ustapili.add(id_)  # zwolnione miejsce bierze najpierw prośba, o którą chodziło
            self._lock.notify_all()
        log.info("zlecenie %s oddaje miejsce czekającym", id_)
        if powiedz is not None and pierwszy_raz:
            try:
                powiedz(po_ludzku(PRZEPUSZCZAM, zl))
            except Exception:
                log.exception("wiadomość o oddaniu miejsca")
        with self._lock:
            while id_ in self._na_przerwie and not self._koniec and not st.czy_zatrzymane:
                self._lock.wait(1.0)
            self._na_przerwie.pop(id_, None)
            self._ustapili.discard(id_)

    def _pusc_po_pracach(self) -> None:
        """Zlecenia czekające na koniec innych prac ruszają, gdy żadna z nich już nie czeka, nie trwa ani nie oddaje
        wyniku."""
        z = ZlecenieWKolejce
        with self._lock:
            gotowe = []
            with sesja() as s:
                czekaja = select(z).where(z.stan == CZEKA, z.nie_przed > _teraz(), z.dane.contains(f'"{PO_PRACACH}": '))
                for w in s.scalars(czekaja).all():
                    po = json.loads(w.dane).get(PO_PRACACH)
                    if not po or self._w_toku.keys() & set(po):
                        continue
                    zywe = select(z.id).where(z.id.in_(po), z.stan.in_((CZEKA, PRACUJE, ODDAJE))).limit(1)
                    if s.scalar(zywe) is None:
                        gotowe.append(w.id)
            for id_ in gotowe:  # klucz znika: późniejsze `nie_przed` (np. limit konta AI) zostaje
                self._zmien_czekajace(id_, lambda d: d.pop(PO_PRACACH, None), nie_przed=None)

    def _rozdziel(self) -> None:
        self._pusc_po_pracach()
        self._wroc_z_przerwy(time.monotonic() - PRZERWA_MAX_S)
        self._popros_o_miejsce()
        with self._lock:
            wolne = self.naraz - self._zajete_miejsca()
            if wolne <= 0:
                return
            licz = Counter(v for i, v in self._w_toku.items() if i not in self._na_przerwie)
        kandydaci, zajete = self._gotowe()
        najpierw = self._wskazane() if len(kandydaci) > 1 else {}
        while wolne > 0 and kandydaci:
            with self._lock:
                dla_swiezej = bool(self._ustapili)
            k = min(kandydaci, key=lambda k: (dla_swiezej and not self._swieze(k, zajete), licz[k.zlecajacy], k.id))
            if najpierw:  # osoba wskazała, od czego zacząć: zmienia kolejność tylko między swoimi zleceniami
                kogo = (k.kanal, k.zespol, k.zlecajacy)
                jej = [x for x in kandydaci if (x.kanal, x.zespol, x.zlecajacy) == kogo]
                k = min(jej, key=lambda x: (-najpierw.get(x.id, 0), x.id))
            kandydaci.remove(k)
            watek = (k.kanal, k.zespol, k.rozmowa, k.watek)
            if k.zrodlo == KARTA and watek in zajete:
                continue
            # Sterowanie przed zmianą stanu w bazie: „Zatrzymaj” i dopisek trafią w zlecenie także w chwili startu.
            st = Sterowanie(k.id)
            with self._lock:
                self._sterowania[k.id] = st
            if not self._zajmij(k.id):
                with self._lock:
                    self._sterowania.pop(k.id, None)
                continue
            with self._lock:
                rozmowa = self._rozmowa_dla(k.id, k.kanal)
                self._zywe.pop(k.id, None)
                self._w_toku[k.id] = k.zlecajacy
            licz[k.zlecajacy] += 1
            zajete.add(watek)
            wolne -= 1
            threading.Thread(
                target=self._prowadz, args=(k.id, rozmowa, st), name=f"zlecenie-{k.id}", daemon=True
            ).start()
        self._wroc_z_przerwy()  # zostało wolne miejsce

    @staticmethod
    def _wskazane() -> dict[int, float]:
        """Czekające zlecenia, przy których osoba kliknęła „Zrób to najpierw”, i kiedy. Wygrywa ostatnie kliknięcie."""
        z = ZlecenieWKolejce
        with sesja() as s:
            pary = s.execute(select(z.id, z.dane).where(z.stan == CZEKA, z.dane.contains('"najpierw_od": '))).all()
        # Te same znaki mogą być w treści zlecenia, więc rozstrzyga dopiero odczytany zapis.
        return {id_: float(kiedy) for id_, dane in pary if (kiedy := json.loads(dane).get("najpierw_od"))}

    def _zajmij(self, id_: int) -> bool:
        teraz = _teraz()
        with sesja() as s:
            r = s.execute(
                update(ZlecenieWKolejce)
                .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == CZEKA)
                .values(stan=PRACUJE, zaczeto=teraz, sygnal_zycia=teraz, proby=ZlecenieWKolejce.proby + 1)
            )
            return r.rowcount == 1

    def _prowadz(self, id_: int, rozmowa: Rozmowa, st: Sterowanie | None = None) -> None:
        stan, blad = GOTOWE, None
        rutyna_id, odcisk, okno, zl = None, None, None, None
        oddane_znaki: list[str] = []  # wiadomości ze znakiem pracy, które przejęło dalsze zlecenie
        czemu_stanelo = None  # słowa dla rozmowy w aplikacji, gdy sami już nie wrócimy
        self._bez_przyciskow(id_)
        if st is None:
            st = Sterowanie(id_)
            with self._lock:
                self._sterowania[id_] = st
        try:
            with sesja() as s:
                w = s.get(ZlecenieWKolejce, id_)
                zl, wiadomosc = odczytaj(w)
                d = json.loads(w.dane)
                rutyna_id, odcisk = w.rutyna_id, d.get("odcisk")
                okno = d.get("okno")
            if d.pop(PO_PRACACH, None) is not None:  # ruszyło po czasie: na tamte prace już nie czeka
                self.zmien_dane(id_, lambda d: d.pop(PO_PRACACH, None))
            if not st.czy_zatrzymane and not okno and dostep_na_starcie.przenies(id_, rozmowa, zl, rutyna_id):
                with sesja() as s:
                    zl, wiadomosc = odczytaj(s.get(ZlecenieWKolejce, id_))
            st.rutyna = rutyna_id
            # Model nie musi pamiętać, co zrobiła poprzednia próba: narzędzia z kartą nie robią tego drugi raz same.
            st.ponownie = any(d.get(k) for k in ("po_restarcie", "dokoncz", "po_przerwanym", "bylo_ponownie"))
            st.po_czekaniu = bool(d.get("czekania") or d.get("powod_przerwania"))
            st.przy_odpowiedzi, st.przechowa = lambda: self._zaznacz_odpowiedz(id_), True
            st.pominiete = lambda: self._pominiete([id_])
            st.serwer = bool(d.get("serwer"))
            st.przy_zmianie = lambda zmiany: self._zapisz_zmiany(id_, zmiany)
            st.przy_sesji = lambda w: self._zapisz_sesje(id_, w)
            st.przy_postepie = lambda odcisk: self._zapisz_postep(id_, odcisk)
            st.przy_przerwie = lambda powiedz=None: self._przerwa(id_, st, zl, powiedz)
            st.przy_zatrzymaniu = lambda: zapisz_zatrzymanie(id_)
            st.odpisz_pod = lambda tekst, pliki=(): self._pod_pytaniem(rozmowa, zl, tekst, pliki)
            st.juz_oddane = lambda: _oddane_w_ciagu(id_)
            st.zatrzymaj_w_watku = lambda watek=None: self.zatrzymaj_w_watku(
                zl.miejsce if watek is None else replace(zl.miejsce, watek=watek), zl.zlecajacy, bez=id_
            )
            st.inne_watki = lambda: self.inne_watki(zl.miejsce, zl.zlecajacy)
            st.wczytaj(d.get("zmiany") or [])
            for nr in d.get(ZNAKI) or ():  # po restarcie i po czekaniu na limit
                _znak(rozmowa, zl.miejsce, nr, True)
            if rutyna_id is None and (brak := self._niepowiedziane(zl)):
                zl = replace(zl, nota="\n".join(x for x in (zl.nota, brak) if x))
            if oddane := d.get(PROGRAMY_ODDANE):
                nota = NOTA_PROGRAMY_ODDANE.format(opisy="; ".join(f"„{o}”" for o in oddane))
                zl = replace(zl, nota="\n".join(x for x in (zl.nota, nota) if x))
            if not okno:
                rozmowa._wykonaj(replace(zl, sterowanie=st), wiadomosc)  # sam łapie błędy i odpisuje w wątku
            elif not st.czy_zatrzymane:
                zlecenia_okna.wykonaj(okno, zl, st)
            reszta = st.zamknij()
            if st.czy_zatrzymane:
                stan = ZATRZYMANE
            elif st.odlozone:
                p = st.przerwanie or Przerwanie(LIMIT, "konta AI", st.odloz_do)
                stan, blad = self._odloz(id_, rozmowa, zl, p)  # zmiany są już zapisane
                czemu_stanelo = blad
            elif st.ok is False:
                stan, blad = BLAD, st.blad  # np. brak konta AI: osoba ma to w odpowiedzi, a zlecenie nie jest gotowe
            elif reszta and (dalsze := zadanie_z_reszty(reszta)):
                # Zwykle wykonawca bierze spóźniony dopisek dalszym ciągiem tej samej sesji. Tu zostaje tylko to, czego
                # nie mógł (brak sesji, wyczerpane tury dopisków): wtedy osobne zadanie w tym samym wątku.
                slowa = slowa_z_reszty(reszta)  # wiadomości samej osoby, więc jej „wyślij” działa bez karty
                # odpowiedzi z karty albo formularza same nie mówią, o co chodziło
                if any(str(z).startswith(pytania._NAGLOWKI) for z in reszta):
                    if any(getattr(z, "ankieta", "") for z in reszta):  # poprzednią wiadomość człowiek już ma
                        dalsze = f"{dalsze}\n{pytania.TYLKO_ZMIANY}"
                    dalsze = f"{dalsze}{pytania.ZLECENIE}{pytania.zadanie_z(zl.tekst)[:3000]}"
                # słowa z karty stoją razem ze zleceniem, jak po wznowieniu: samo „tak” nie jest nową wiadomością
                if any(getattr(z, "ankieta", "") and getattr(z, "slowa", "") for z in reszta):
                    slowa = "\n\n".join(x for x in (slowa, zl.wlasne) if x)

                def przy_dodaniu(nr: int) -> None:
                    karty_po_restarcie.przenies(zl, id_, nr)
                    if znaki := self._znaki(id_):  # praca trwa dalej w nowym zleceniu: znaki zostają i idą z nią
                        self.zmien_dane(nr, lambda d: d.update({ZNAKI: znaki}))
                        oddane_znaki.extend(znaki)

                rozmowa.wznow(
                    zl.miejsce,
                    zl.zlecajacy,
                    None,
                    dalsze,
                    zl.prywatna,
                    slowa=slowa,
                    od_innej=zl.od_innej,
                    przy_dodaniu=przy_dodaniu,
                )
            if st.nieoddane is not None and stan != CZEKA:
                skad = None if st.pochodzenie is None else sorted(st.pochodzenie)
                co = None if st.opisane is None else sorted(st.opisane)
                p = oddawanie.paczka(st.nieoddane.reszta, stan, blad, cisza=st.cisza, pochodzenie=skad, opisane=co)
                if rutyna_id is not None and stan == GOTOWE:
                    self._rutyna_w_drodze(rutyna_id, odcisk, rozmowa, st, p)
                if self._przechowaj(id_, rozmowa, p, st.nieoddane.przyczyna, st.po_oddaniu):
                    stan = ODDAJE
                elif stan == GOTOWE:
                    stan, blad = BLAD, oddawanie.NIE_PRZYJAL
                    if rutyna_id is not None:
                        self._cofnij_rutyne(rutyna_id, p)
        except dostep_na_starcie.Odloz as e:  # jeszcze nie ruszyło, więc to nie jest próba
            stan = CZEKA
            with sesja() as s:
                w = s.get(ZlecenieWKolejce, id_)
                w.nie_przed, w.proby = _teraz() + timedelta(seconds=e.za), max(0, w.proby - 1)
        except Exception as e:
            log.exception("zlecenie %s", id_)
            stan, blad = (PRZERWANE, str(e)[:2000]) if okno else self._usterka(id_, rozmowa, e)
        finally:
            with sesja() as s:
                s.execute(
                    update(ZlecenieWKolejce)
                    .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == PRACUJE)
                    .values(stan=stan, blad=blad, zakonczono=_teraz())
                )
                if stan == ZATRZYMANE:
                    _rutyna_bez_wyniku(s, rutyna_id, ZATRZYMANE)
            wznow_po = st.wznow_po if stan == ZATRZYMANE else None
            if stan != CZEKA:  # od końca pracy liczy się cisza na kartach, które pokazała w trakcie
                try:
                    pytania.koniec_pracy(id_, zatrzymana=stan == ZATRZYMANE)
                except Exception:
                    log.exception("karty po zleceniu %s", id_)
            if okno and stan != CZEKA:
                self._zamknij_okno(id_, okno, zl, stan, czemu_stanelo)
            if rutyna_id is not None and stan not in (CZEKA, ZATRZYMANE, ODDAJE):
                # Przed zwolnieniem miejsca: zegar rutyn widzi już wynik, gdy zlecenie znika z „w toku”.
                ok = stan == GOTOWE and st.ok is not False
                self._po_rutynie(rutyna_id, ok, blad or st.blad, odcisk, rozmowa, st)
            if rutyna_id is not None:
                czekajace_karty.zdejmij_przebiegu(id_)  # osoba usunęła to zadanie, gdy Kamil przygotowywał kartę
            znaki: list[str] = []
            with self._lock:
                self._w_toku.pop(id_, None)
                self._na_przerwie.pop(id_, None)
                self._przepuscil.discard(id_)
                self._sterowania.pop(id_, None)
                try:  # pod tą blokadą: `oznacz` albo zdążyło przed nami, albo widzi, że pracy już nie ma
                    znaki = [nr for nr in self._znaki(id_) if nr not in oddane_znaki]
                except Exception:
                    log.exception("znaki pracy zlecenia %s", id_)
                if stan != CZEKA:  # odłożone wróci: druga wiadomość o tym samym czekaniu jest zbędna
                    self._zapowiedziane.discard(id_)
                self._lock.notify_all()
            for nr in znaki:  # odłożone zlecenie zachowuje ich listę i założy je znowu, gdy ruszy
                _znak(rozmowa, zl.miejsce, nr, False)
            if wznow_po is not None:
                self.dokoncz_slowem(id_, None, wznow_po)
            st.zwroc_zawiadomienia()  # koniec programu w tle, o którym model już nie usłyszał

    @staticmethod
    def _zamknij_okno(id_: int, okno: dict, zl: Zlecenie, stan: str, powod: str | None) -> None:
        """Praca z okna albo telefonu skończona: wynik jest w rozmowie, więc wpis w kolejce nie jest już potrzebny.
        Gdy go tam nie ma (zatrzymanie, koniec prób), rozmowa dostaje to słowami."""
        try:
            with sesja() as s:
                jest = okno.get("oddane") or zlecenia_okna.wynik_juz_jest(s, okno)
                s.execute(delete(ZlecenieWKolejce).where(ZlecenieWKolejce.id == id_))
            if not jest:
                zatrzymane = stan == ZATRZYMANE
                tekst = zlecenia_okna.ZATRZYMANE if zatrzymane else powod or zlecenia_okna.NIE_DOKONCZYLEM
                zlecenia_okna.zamknij(okno, zl, tekst, zatrzymane=zatrzymane)
        except Exception:
            log.exception("zamknięcie zlecenia z okna %s", id_)

    def _usterka(self, id_: int, rozmowa: Rozmowa, e: Exception) -> tuple[str, str]:
        """Zepsuło się coś w samej kolejce. Osoba, która nie dostała jeszcze odpowiedzi, ma to przeczytać i móc
        dokończyć jednym kliknięciem, a nie czekać na ciszę."""
        blad = str(e)[:2000]
        try:
            with sesja() as s:
                w = s.get(ZlecenieWKolejce, id_)
                if w is None or w.stan != PRACUJE or json.loads(w.dane).get("odpowiedziane"):
                    return BLAD, blad
                zl, rutyna = odczytaj(w)[0], w.zrodlo == "rutyna"
            tekst, przycisk = USTERKA_RUTYNY if rutyna else USTERKA, None if rutyna else przycisk_dokoncz(id_)
            try:
                self._napisz(rozmowa, zl, tekst, przycisk)
            except Exception as e2:
                log.exception("informacja o usterce w zleceniu %s", id_)
                p = oddawanie.paczka(self._wiadomosc(zl, tekst, przycisk), PRZERWANE, blad)
                return (ODDAJE if not rutyna and self._przechowaj(id_, rozmowa, p, e2) else BLAD), blad
        except Exception:
            log.exception("informacja o usterce w zleceniu %s", id_)
            return BLAD, blad
        return PRZERWANE, blad

    # --- odpowiedź, której komunikator nie przyjął --------------------------------------------------------------------

    @staticmethod
    def _wiadomosc(zl: Zlecenie, tekst: str, przycisk: Przycisk | None) -> Odpowiedz:
        if przycisk is not None:
            przycisk = replace(przycisk, etykieta=po_ludzku(przycisk.etykieta, zl, podpis=True))
        return Odpowiedz(po_ludzku(tekst, zl), przycisk)

    def _przechowaj(
        self,
        id_: int,
        rozmowa: Rozmowa,
        p: oddawanie.Paczka,
        e: Exception,
        po_oddaniu: Callable[[], None] | None = None,
    ) -> bool:
        """Odpowiedź zostaje w bazie i wychodzi, gdy łącze wróci. False: nie ma już po co próbować."""
        na_osobe = isinstance(e, oddawanie.NaOsobe)
        za = None if na_osobe else p.po_bledzie(e)
        if za is None:
            if na_osobe or self._moze_czekac_na_osobe(id_, p):
                return self._czekaj_na_osobe(id_, rozmowa, p, po_oddaniu)
            if not self._zmien_droge(id_, p):
                return False
            za = 0
        return self._zapisz_paczke(id_, rozmowa, p, ODDAJE, za, po_oddaniu)

    def _zapisz_paczke(
        self,
        id_: int,
        rozmowa: Rozmowa,
        p: oddawanie.Paczka,
        stan: str,
        za: float,
        po_oddaniu: Callable[[], None] | None,
    ) -> bool:
        with self._lock, sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None:  # osoba usunęła swoje dane
                return False
            w.dane = json.dumps({**json.loads(w.dane), "oddaj": p.zapis()}, ensure_ascii=False)
            w.stan, w.nie_przed = stan, _teraz() + timedelta(seconds=za)
            self._zywe[id_] = rozmowa
            if po_oddaniu is not None:
                self._po_oddaniu[id_] = po_oddaniu
            zl = replace(odczytaj(w)[0], sterowanie=Sterowanie(id_))
        for k in (*pytania.czekajace(p.odpowiedz.pytania), *uwaga.czekajace(p.odpowiedz.prosby)):
            karty_po_restarcie.zapamietaj(zl, k)  # karta wyjdzie razem z odpowiedzią, także po restarcie
        log.info("zlecenie %s: odpowiedź czeka na oddanie, próba za %s s", id_, za)
        return True

    # --- wynik, który czeka na osobę ---------------------------------------------------------------------------------

    @staticmethod
    def _moze_czekac_na_osobe(id_: int, p: oddawanie.Paczka) -> bool:
        """Wynik stałego zadania innej osoby, którego komunikator nie chce jej przyjąć (np. nigdy do Kamila nie
        pisała), nie przepada: czeka na nią. Po ciszy bez potwierdzenia przestajemy, bo mógł już dwa razy dojść."""
        if p.niepewne >= oddawanie.NIEPEWNE or p.potem == ZATRZYMANE:
            return False
        if p.dla_osoby:
            return True
        if p.odmowy < oddawanie.ODMOWY:  # to nie odmowa komunikatora, tylko np. trzy dni bez sieci
            return False
        from openkamil import zgody

        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.rutyna_id is None or w.kanal == "aplikacja":
                return False
            kto = f"{w.kanal}:{w.zespol}:{w.zlecajacy}"
        return not zgody._jest_wlascicielem(kto)

    def _czekaj_na_osobe(
        self, id_: int, rozmowa: Rozmowa, p: oddawanie.Paczka, po_oddaniu: Callable[[], None] | None
    ) -> bool:
        pierwszy_raz = not p.dla_osoby
        drugi_raz = p.niepewne or oddawanie.MOZE_DRUGI_RAZ in p.dopiski
        p.dla_osoby, p.droga = True, oddawanie.PRYWATNIE
        p.dopiski = (oddawanie.MOZE_DRUGI_RAZ,) if drugi_raz else ()
        p.proby = p.odmowy = p.niepewne = 0
        if not self._zapisz_paczke(id_, rozmowa, p, CZEKA_NA_OSOBE, CO_SPRAWDZAC_OSOBE_S, po_oddaniu):
            return False
        if pierwszy_raz:
            self._znak_czekania(id_, rozmowa)
        return True

    @staticmethod
    def _znak_czekania(id_: int, rozmowa: Rozmowa) -> None:
        """Jeden znak na całe czekanie zadania: kolejne wyniki dochodzą po cichu."""
        from openkamil.rutyny import zgody_rutyn

        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None:
                return
            rutyna_id, zl = w.rutyna_id, odczytaj(w)[0]
            q = select(ZlecenieWKolejce.id).where(
                ZlecenieWKolejce.rutyna_id == rutyna_id,
                ZlecenieWKolejce.id != id_,
                ZlecenieWKolejce.stan == CZEKA_NA_OSOBE,
            )
            if s.scalar(q.limit(1)) is not None:
                return
        try:
            zgody_rutyn.znak_czekania(rutyna_id, rozmowa.kanal, zl.miejsce, zl.zlecajacy, lambda t: po_ludzku(t, zl))
        except Exception:  # noqa: BLE001  (wynik i tak czeka w bazie)
            log.warning("zlecenie %s: nie ma jak dać znaku, że wynik czeka", id_, exc_info=True)

    def osoba_napisala(self, kanal: str, zespol: str, osoba: str) -> None:
        """Osoba napisała do Kamila prywatnie: czekające na nią wyniki wychodzą teraz."""
        q = update(ZlecenieWKolejce).where(
            ZlecenieWKolejce.stan == CZEKA_NA_OSOBE,
            ZlecenieWKolejce.kanal == kanal,
            ZlecenieWKolejce.zespol == zespol,
            ZlecenieWKolejce.zlecajacy == osoba,
        )
        with sesja() as s:
            ile = s.execute(q.values(nie_przed=_teraz())).rowcount
        if ile:
            with self._lock:
                self._lock.notify_all()

    def _obudz_dla_osoby(self, id_: int, rozmowa: Rozmowa) -> None:
        """Gdy da się już pisać do osoby, czekające wyniki tego zadania idą do oddania; inaczej czekają dalej."""
        from openkamil.rutyny import zgody_rutyn

        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.stan != CZEKA_NA_OSOBE:
                return
            rutyna_id, kanal, osoba = w.rutyna_id, w.kanal, w.zlecajacy
        dm = zgody_rutyn.rozmowa_prywatna(rozmowa.kanal, kanal, osoba)
        q = update(ZlecenieWKolejce).where(
            ZlecenieWKolejce.stan == CZEKA_NA_OSOBE, ZlecenieWKolejce.rutyna_id == rutyna_id
        )
        nowe = {"stan": ODDAJE} if dm else {"nie_przed": _teraz() + timedelta(seconds=CO_SPRAWDZAC_OSOBE_S)}
        with self._lock, sesja() as s:
            s.execute(q.values(**nowe))

    @staticmethod
    def _zmien_droge(id_: int, p: oddawanie.Paczka) -> bool:
        """W miejscu prośby wynik już nie wyjdzie (np. kanał usunięty): dalej idzie prosto do osoby, która zleciła. Od
        razu, także ze stałego zadania: osoba ma gotowy wynik i wie, co poprawić, zanim ruszy następna pora."""
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.kanal == "aplikacja" or p.potem == ZATRZYMANE:
                return False
            r = s.get(Rutyna, w.rutyna_id) if w.rutyna_id is not None else None
            if w.rutyna_id is not None and r is None:  # zadanie usunięte w trakcie pracy
                return False
            zl = odczytaj(w)[0]
            stale = r is not None and r.aktywna
            co = r.nazwa if stale else zl.wlasne
        if not p.inna_droga(co, prywatnie=not zl.prywatna, stale=stale):
            return False
        log.info("zlecenie %s: wynik nie wyszedł w miejscu prośby, następna droga: %s", id_, p.droga)
        return True

    def _oddaj_zalegle(self) -> None:
        """Osobny wątek, bo komunikator bez łącza potrafi kazać czekać na każdą próbę."""
        with self._lock:
            if self._oddaje:
                return
        with sesja() as s:
            wiersze = s.execute(
                select(ZlecenieWKolejce.id, ZlecenieWKolejce.kanal)
                .where(ZlecenieWKolejce.stan.in_((ODDAJE, CZEKA_NA_OSOBE)), ZlecenieWKolejce.nie_przed <= _teraz())
                .order_by(ZlecenieWKolejce.id)
            ).all()
        gotowe = [(w.id, r) for w in wiersze if (r := self._rozmowa_dla(w.id, w.kanal)) is not None]
        if not gotowe:
            return
        with self._lock:
            self._oddaje = True

        def praca() -> None:
            try:
                probowane: set[int] = set()  # wyniki jednego stałego zadania idą razem, jedną próbą
                for id_, rozmowa in gotowe:
                    if id_ in probowane:
                        continue
                    try:
                        self._oddaj(id_, rozmowa, probowane)
                    except Exception:
                        log.exception("oddanie odpowiedzi zlecenia %s", id_)
            finally:
                with self._lock:
                    self._oddaje = False

        threading.Thread(target=praca, name="oddawanie", daemon=True).start()

    def _oddaj(self, id_: int, rozmowa: Rozmowa, probowane: set[int]) -> None:
        self._obudz_dla_osoby(id_, rozmowa)
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.stan != ODDAJE:
                return
            rutyna_id, razem = w.rutyna_id, [w]
            if rutyna_id is not None and not json.loads(w.dane).get("odpowiedziane"):
                q = select(ZlecenieWKolejce).where(
                    ZlecenieWKolejce.rutyna_id == rutyna_id, ZlecenieWKolejce.stan == ODDAJE
                )
                wszystkie = s.scalars(q.order_by(ZlecenieWKolejce.id)).all()
                razem = [x for x in wszystkie if not json.loads(x.dane).get("odpowiedziane")]
            paczki = {x.id: oddawanie.Paczka.z_zapisu(json.loads(x.dane)["oddaj"]) for x in razem}
            droga = paczki[id_].droga
            if paczki[id_].dla_osoby:  # wszystko, co czekało na tę osobę, idzie jedną wiadomością
                paczki = {x: p for x, p in paczki.items() if p.dla_osoby}
            else:  # razem idzie to, co w to samo miejsce
                paczki = {x: p for x, p in paczki.items() if p.droga == droga and not p.dla_osoby}
            razem = [x for x in razem if x.id in paczki]
            probowane |= set(paczki)
            serwer = any(json.loads(x.dane).get("serwer") for x in razem)
            zl = replace(odczytaj(razem[-1])[0], uwagi=(), gotowe=())  # uwagi i gotowe pliki są już w paczce
            if len(razem) > 1:
                zl = replace(zl, spoznienie=None)  # przy każdym wyniku jest jego godzina
            wyszlo = bool(json.loads(w.dane).get("odpowiedziane"))  # tuż przed wyłączeniem aplikacji
        st = Sterowanie(id_)
        st.rutyna = None if droga else rutyna_id
        st.pominiete = lambda: self._pominiete(paczki)
        st.serwer = serwer
        # Gdy choć jeden wynik ma treść, wiadomość nie jest cichą uwagą.
        st.cisza = None if any(p.cisza is None for p in paczki.values()) else paczki[max(paczki)].cisza
        znane = all(p.pochodzenie is not None for p in paczki.values())
        st.pochodzenie = {x for p in paczki.values() for x in p.pochodzenie or ()} if znane else None
        opisy = [p.opisane for p in paczki.values() if p.opisane is not None]
        # Brak opisu choć jednego wyniku nie kasuje ostrzeżeń z pozostałych.
        st.opisane = frozenset(x for o in opisy for x in o) if any(opisy) or len(opisy) == len(paczki) else None
        st.przy_odpowiedzi = lambda: [self._zaznacz_odpowiedz(x) for x in paczki]
        nie_doszly: set[int] = set()
        if not wyszlo:
            try:
                calosc = oddawanie.razem(min(paczki), list(paczki.values()), lambda t: po_ludzku(t, zl))
                if not droga:
                    rozmowa._odpisz(replace(zl, sterowanie=st), calosc)
                elif not rozmowa.oddaj_inaczej(replace(zl, sterowanie=st), calosc, droga == oddawanie.PRYWATNIE):
                    log.warning("zlecenia %s: wynik nie ma jak dojść do osoby, która zleciła", sorted(paczki))
                    nie_doszly |= set(paczki)
                elif rutyna_id is not None and st.cisza is None:
                    st.oddane, st.wpis = calosc.tekst, False  # osoba go zna, a kanał nie
            except oddawanie.NieOddane as e:
                for x, p in paczki.items():  # pliki, które już poszły, drugi raz nie idą
                    zostaly = tuple(f for f in p.odpowiedz.pliki if f in e.reszta.pliki)
                    p.odpowiedz = replace(p.odpowiedz, pliki=zostaly)
                    if not self._przechowaj(x, rozmowa, p, e.przyczyna):
                        nie_doszly.add(x)
                if not nie_doszly:
                    return
                log.warning("zlecenia %s: odpowiedź nie doszła: %s", sorted(nie_doszly), e)
                paczki = {x: p for x, p in paczki.items() if x in nie_doszly}
            except Exception:
                log.exception("oddanie odpowiedzi zlecenia %s", id_)
                nie_doszly = set(paczki)
        for x, p in paczki.items():
            self._po_oddaniu_paczki(x, rozmowa, rutyna_id, p, st, x not in nie_doszly)

    def _po_oddaniu_paczki(
        self, id_: int, rozmowa: Rozmowa, rutyna_id: int | None, p: oddawanie.Paczka, st: Sterowanie, doszla: bool
    ) -> None:
        stan, blad = (p.potem, p.blad) if doszla else (BLAD, oddawanie.NIE_PRZYJAL)
        with self._lock, sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is not None and w.stan == ODDAJE:
                d = json.loads(w.dane)
                d.pop("oddaj", None)
                w.dane, w.stan, w.blad, w.zakonczono, w.nie_przed = (
                    json.dumps(d, ensure_ascii=False),
                    stan,
                    blad,
                    _teraz(),
                    None,
                )
                if stan == ZATRZYMANE:
                    _rutyna_bez_wyniku(s, rutyna_id, ZATRZYMANE)
            self._zywe.pop(id_, None)
            po_oddaniu = self._po_oddaniu.pop(id_, None)
        if rutyna_id is not None and stan != ZATRZYMANE:
            ok = stan == GOTOWE and st.ok is not False
            if not ok:
                self._cofnij_rutyne(rutyna_id, p)
            self._po_rutynie(rutyna_id, ok, blad or st.blad, None, rozmowa, st, zapisane=True)
        if po_oddaniu is not None and doszla:
            po_oddaniu()

    def _rutyna_w_drodze(
        self, rutyna_id: int, odcisk: str | None, rozmowa: Rozmowa, st: Sterowanie, p: oddawanie.Paczka
    ) -> None:
        """Praca stałego zadania jest zrobiona, tylko wynik czeka na łącze. Następna pora rusza normalnie, więc już teraz
        wie o tym wyniku: nie robi tego samego drugi raz i porównuje z nim, a nie z jeszcze starszym."""
        from openkamil.rutyny import przebieg

        p.przed = przebieg.migawka(rutyna_id)
        self._po_rutynie(rutyna_id, True, None, odcisk, rozmowa, st, w_drodze=True)
        p.po = przebieg.migawka(rutyna_id)

    @staticmethod
    def _cofnij_rutyne(rutyna_id: int, p: oddawanie.Paczka) -> None:
        from openkamil.rutyny import przebieg

        if p.przed is not None and p.po is not None:
            przebieg.cofnij(rutyna_id, p.przed, p.po)

    def _zaznacz_odpowiedz(self, id_: int) -> None:
        with self._lock, sesja() as s:  # ta sama blokada co przy dopiskach: oba zapisy zmieniają `dane`
            w = s.get(ZlecenieWKolejce, id_)
            if w is not None and w.stan in (PRACUJE, ODDAJE):
                w.dane = json.dumps({**json.loads(w.dane), "odpowiedziane": True}, ensure_ascii=False)

    @staticmethod
    def _po_rutynie(
        rutyna_id: int,
        ok: bool,
        blad: str | None,
        odcisk: str | None,
        rozmowa: Rozmowa | None,
        st: Sterowanie | None = None,
        *,
        w_drodze: bool = False,
        zapisane: bool = False,
    ) -> None:
        """`w_drodze`: wynik dopiero dojdzie. `zapisane`: wynik doszedł później, a zadanie wie o nim od tamtej chwili."""
        from openkamil.rutyny import harmonogram, przebieg

        try:
            cicho = st is not None and st.cisza is not None and st.oddane is None
            if ok and st is not None and not zapisane:
                przebieg.zapisz(
                    rutyna_id,
                    wynik=st.oddane,
                    notatka=st.notatka,
                    cisza=st.cisza if cicho else None,
                    wpis=st.wpis,
                    pochodzenie=st.pochodzenie,
                    pliki=(*st.gotowe_pliki, *st.zostaja),
                )
            elif ok and st is not None and st.oddane is not None:
                przebieg.doszlo(rutyna_id, st.wpis)
            harmonogram.po_uruchomieniu(
                rutyna_id, ok=ok, blad=blad, odcisk=odcisk, rozmowa=rozmowa, cicho=cicho, w_drodze=w_drodze
            )
        except Exception:
            log.exception("wynik rutyny %s", rutyna_id)

    def _odloz(self, id_: int, rozmowa: Rozmowa, zl: Zlecenie, p: Przerwanie) -> tuple[str, str | None]:
        """Praca stanęła albo nie ruszyła (limit, płatność, przeciążenie, logowanie, czas, awaria programu): zlecenie
        wraca do kolejki i rusza samo, w tej samej sesji programu AI, także po restarcie aplikacji. Kamil mówi, co
        jest zrobione i kiedy wróci. Gdy sam nie może, zostaje przerwane z przyciskiem „Dokończ”."""
        teraz = _teraz()
        odnowa = datetime.fromtimestamp(p.kiedy, UTC) if p.kiedy else None
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            d, rutyna = json.loads(w.dane), w.zrodlo == "rutyna"
        m = zl.miejsce
        kto = f"{m.kanal}:{m.zespol}:{zl.zlecajacy}"
        dzialania = (*powtorki.zrobione(kto, d.get("ciag") or zl.ciag), *p.dzialania)
        p = replace(p, dzialania=tuple(dict.fromkeys(dzialania)))
        inny_powod = d.get("powod_przerwania") != p.powod
        na_slowo = bool(d.pop("na_slowo", False))  # ta próba ruszyła na słowo osoby, więc ona czeka na odpowiedź
        na_konto = p.powod in KONTO  # rusza zaraz po połączeniu konta (_sprawdz_konta), więc prób nie liczymy
        czekania = int(d.get("czekania") or 0) + (0 if na_konto else 1)
        z_rzedu = 1 if inny_powod else int(d.get("z_rzedu") or 0) + 1
        if d.get("po_restarcie") or d.get("dokoncz"):
            d["bylo_ponownie"] = True  # przerwa po przerwie: dalej nie wiadomo na pewno, co model pamięta
        d.update(powod_przerwania=p.powod, czekania=czekania, z_rzedu=z_rzedu, dokoncz=False, po_restarcie=False)
        # Wcześniejsza próba mogła już coś zrobić: wtedy nie mówimy „nie zacząłem”, choć ta nie ruszyła.
        opis = replace(p, ruszyla=p.ruszyla or bool(d.get("nota_przerwania")))
        d.pop("odpowiedziane", None)  # to nie koniec pracy: po restarcie ma się dokończyć, a nie uchodzić za gotową
        if p.wznowienie is not None:
            d["wznowienie"] = _sesja_ai(p.wznowienie)
        if p.ruszyla:
            d.setdefault("nota_zlecenia", d.get("nota"))
            d["nota_przerwania"] = p.nota()
            d["nota"] = "\n".join(x for x in (d["nota_zlecenia"], d["nota_przerwania"]) if x)

        sama = p.sama and czekania <= MAX_CZEKAN
        if p.powod == LIMIT:  # próba przy limicie nic nie kosztuje: czekamy, aż wróci, a nie ileś razy
            od_limitu = datetime.fromisoformat(d.setdefault("limit_od", teraz.isoformat()))
            sama = p.sama and teraz - od_limitu <= timedelta(seconds=MAX_CZEKANIA_S)
        else:
            d.pop("limit_od", None)
        if na_konto:
            # Ruszyło po połączeniu konta i znowu stoi: to dalej to samo czekanie (tydzień liczy się od początku).
            d["na_konto"] = d.pop("na_konto", None) or d.pop("po_koncie", None) or {"od": teraz.isoformat()}
            d["na_konto"]["konto"] = p.konto
            od = datetime.fromisoformat(d["na_konto"]["od"])
            sama = teraz - od <= timedelta(seconds=MAX_NA_KONTO_S)
        else:
            d.pop("na_konto", None)
            d.pop("po_koncie", None)
        nie_przed = None
        if sama:
            if odnowa is not None and odnowa - teraz <= timedelta(seconds=MAX_CZEKANIA_S):
                nie_przed = odnowa + timedelta(seconds=ZAPAS_LIMIT_S)
            elif (odstep := p.odstep_s(z_rzedu)) is not None:
                odnowa, nie_przed = None, teraz + timedelta(seconds=odstep)
        if nie_przed is None:
            with sesja() as s:
                s.execute(
                    update(ZlecenieWKolejce)
                    .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == PRACUJE)
                    .values(dane=json.dumps(d, ensure_ascii=False))
                )
            tekst = opis.tekst(None, przycisk=not rutyna)
            if not d.get("okno"):  # z okna: _zamknij_okno
                self._napisz_bez_bledu(rozmowa, zl, tekst, None if rutyna else przycisk_dokoncz(id_))
            log.info("zlecenie %s przerwane (%s), czeka na osobę", id_, p.powod)
            return PRZERWANE, tekst

        # Mówimy, gdy osoba dowiaduje się czegoś nowego: pierwsze czekanie, inny powód, praca zrobiła kolejny kawałek
        # albo zmieniła się godzina odnowienia. Kolejne próby w ciemno idą po cichu.
        mowiona = d.get("powiedziana_godzina")
        nowa_godzina = odnowa is not None and (mowiona is None or abs(odnowa.timestamp() - mowiona) > 600)
        mow = czekania == 1 or inny_powod or p.ruszyla or nowa_godzina or na_slowo
        d["powiedziana_godzina"] = odnowa.timestamp() if odnowa is not None else None
        with self._lock:
            self._zywe[id_] = rozmowa
        with sesja() as s:
            r = s.execute(
                update(ZlecenieWKolejce)
                .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == PRACUJE)
                .values(
                    stan=CZEKA,
                    nie_przed=nie_przed,
                    zaczeto=None,
                    proby=ZlecenieWKolejce.proby - 1,  # nie liczy się jako próba po restarcie
                    dane=json.dumps(d, ensure_ascii=False),
                )
            )
        if r.rowcount != 1:
            return PRZERWANE, None
        log.info("zlecenie %s przerwane (%s), kolejna próba %s", id_, p.powod, nie_przed.isoformat())
        if mow:
            prywatnie = na_konto and not na_slowo and self._powiedz_wlascicielowi(id_, zl, p)
            if prywatnie and rutyna:  # stałe zadanie nie ma wątku: właściciel już wie, więc nie piszemy do kanału
                return CZEKA, None
            klik = p.powod == PLATNOSC and not rutyna  # po naprawie na koncie osoba nie musi czekać
            dlugo = odnowa is not None and odnowa - teraz > timedelta(seconds=DLUGIE_CZEKANIE_S)
            # W kanale z wątkiem (rutyna go nie ma) naprawa jest jednym kliknięciem, chyba że właściciel ma ją prywatnie.
            guzik = self._przycisk_naprawy(zl) if na_konto and not prywatnie and zl.miejsce.watek else None
            tekst = opis.tekst(
                godzina(_do_minuty(nie_przed), teraz),
                przycisk=klik,
                pewna=odnowa is not None,
                dlugo=dlugo,
                prywatnie=prywatnie,
                naprawa=guzik is not None,
            )
            self._napisz_bez_bledu(rozmowa, zl, tekst, przycisk_dokoncz(id_) if klik else guzik)
        return CZEKA, None

    # --- konto AI niepołączone ----------------------------------------------------------------------------------------

    @staticmethod
    def _przycisk_naprawy(zl: Zlecenie, slowa: str = "") -> Przycisk | None:
        """„Napraw” dla konta AI, na którym pracuje ta rozmowa."""
        if not naprawy.mozna():
            return None
        guzik = naprawy.przycisk(naprawy.cel_ai(*konto_czeka.wybrane(zl.miejsce.kanal)))
        return replace(guzik, etykieta=po_ludzku(guzik.etykieta, zl, podpis=True, teraz=slowa))

    def _powiedz_wlascicielowi(self, id_: int, zl: Zlecenie, p: Przerwanie) -> bool:
        """Zlecenie w kanale: co zrobić z kontem, właściciel czyta prywatnie, a nie na oczach wszystkich. Jedna
        wiadomość na wszystkie czekające zlecenia. False: rozmowa i tak jest prywatna albo wiadomość nie doszła."""
        m = zl.miejsce
        if zl.prywatna:
            return False
        juz = any(
            d["na_konto"].get("dm") and (w.kanal, w.zespol, w.zlecajacy) == (m.kanal, m.zespol, zl.zlecajacy)
            for w, d in self._czekajace_na_konto()
        )
        if not juz:
            guzik = self._przycisk_naprawy(zl)
            tekst = po_ludzku(p.do_wlasciciela(naprawa=guzik is not None), zl)
            if not konto_czeka.napisz_wlascicielowi(m.kanal, m.zespol, zl.zlecajacy, tekst, guzik):
                return False
        self._zmien_czekajace(id_, lambda d: d.get("na_konto", {}).update(dm=True))
        return True

    @staticmethod
    def _czekajace_na_konto() -> list[tuple[ZlecenieWKolejce, dict]]:
        with sesja() as s:
            wiersze = s.scalars(
                select(ZlecenieWKolejce).where(
                    ZlecenieWKolejce.stan == CZEKA, ZlecenieWKolejce.dane.contains('"na_konto"')
                )
            ).all()
            s.expunge_all()
        pary = [(w, json.loads(w.dane)) for w in wiersze]
        return [(w, d) for w, d in pary if isinstance(d.get("na_konto"), dict)]

    @staticmethod
    def _zmien_czekajace(id_: int, zmien: Callable[[dict], object], **pola) -> bool:  # noqa: ANN003
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is None or w.stan != CZEKA:
                return False
            d = json.loads(w.dane)
            zmien(d)
            r = s.execute(  # w tej chwili mógł dojść dopisek osoby: wtedy nic nie nadpisujemy, następny obrót spróbuje znowu
                update(ZlecenieWKolejce)
                .where(ZlecenieWKolejce.id == id_, ZlecenieWKolejce.stan == CZEKA, ZlecenieWKolejce.dane == w.dane)
                .values(dane=json.dumps(d, ensure_ascii=False), **pola)
            )
            return r.rowcount == 1

    def _pilnuj_kont(self) -> None:
        """Co KONTO_CO sekund, w osobnym wątku: pytanie programu AI o stan konta trwa i nie może wstrzymać kolejki."""
        teraz = time.monotonic()
        if teraz - self._konta_kiedy < KONTO_CO or (self._konta is not None and self._konta.is_alive()):
            return
        self._konta_kiedy = teraz
        self._konta = threading.Thread(target=self._sprawdz_konta, name="konta-czekajacych", daemon=True)
        self._konta.start()

    def sprawdz_konta_teraz(self) -> None:
        """Człowiek właśnie naprawił konto: sprawdzamy od razu, bez czekania na kolejny obieg."""
        self._konta_kiedy = -float(KONTO_CO)
        with self._lock:
            self._lock.notify_all()

    def _sprawdz_konta(self) -> None:
        try:
            wyniki: dict[str, bool] = {}
            teraz = _teraz()

            def rusz(d: dict) -> None:
                d["po_koncie"] = {**d.pop("na_konto"), "ruszone": teraz.isoformat()}

            for w, d in self._czekajace_na_konto():
                if (kiedy := d["na_konto"].get("ruszone")) is not None:
                    odstep = timedelta(seconds=KONTO_PONOWNIE_S * max(1, int(d.get("z_rzedu") or 1) - 1))
                    if teraz - datetime.fromisoformat(kiedy) < min(odstep, timedelta(hours=1)):
                        continue  # przed chwilą próbowaliśmy na tym koncie i odmówiło: bez pracy w kółko
                if w.kanal not in wyniki:
                    wyniki[w.kanal] = konto_czeka.gotowe(w.kanal)
                if wyniki[w.kanal]:
                    self._zmien_czekajace(w.id, rusz, nie_przed=None)
            if any(wyniki.values()):
                with self._lock:
                    self._lock.notify_all()
        except Exception:
            log.exception("konta AI czekających zleceń")

    def _napisz_bez_bledu(self, rozmowa: Rozmowa, zl: Zlecenie, tekst: str, przycisk: Przycisk | None = None) -> None:
        try:
            self._napisz(rozmowa, zl, tekst, przycisk)
        except Exception:
            log.exception("informacja o przerwanym zleceniu")

    def _pod_pytaniem(self, rozmowa: Rozmowa, zl: Zlecenie, tekst: str, pliki: tuple[Path, ...]) -> str | None:
        """Odpowiedź w trakcie pracy, z tym, co już jest („pokaż”). Tekst: dlaczego pliki nie doszły."""
        self._napisz(rozmowa, zl, tekst, None)
        return rozmowa._wyslij_pliki(zl.miejsce, pliki, zl.zlecajacy) if pliki else None

    def _napisz(self, rozmowa: Rozmowa, zl: Zlecenie, tekst: str, przycisk: Przycisk | None = None) -> None:
        tekst = po_ludzku(tekst, zl)
        if przycisk is not None:
            przycisk = replace(przycisk, etykieta=po_ludzku(przycisk.etykieta, zl, podpis=True))
        if not zl.miejsce.watek:  # rutyna: bez wątku, nowa wiadomość w rozmowie
            nr = rozmowa.kanal.napisz(zl.miejsce.rozmowa, tekst)
            if nr:
                rozmowa._zapisz_kamila(replace(zl.miejsce, watek=nr), nr, tekst)
            return
        wzmianka = None if zl.prywatna else zl.zlecajacy
        if przycisk is not None:
            nr = rozmowa.kanal.odpisz(zl.miejsce, tekst, wzmianka, przycisk)
        else:
            nr = rozmowa.kanal.odpisz(zl.miejsce, tekst, wzmianka)
        if nr:
            rozmowa._zapisz_kamila(zl.miejsce, nr, tekst)
            if przycisk is not None:
                self.zapamietaj_przycisk(przycisk, zl.miejsce, nr, tekst, wzmianka)

    def _powiadom_przerwane(self) -> None:
        """Zlecenia przerwane po restarcie: informacja w wątku, gdy tylko komunikator jest podłączony."""
        with sesja() as s:
            wiersze = s.scalars(
                select(ZlecenieWKolejce).where(
                    ZlecenieWKolejce.stan == PRZERWANE, ZlecenieWKolejce.zakonczono.is_(None)
                )
            ).all()
            do_wyslania = [
                (
                    w.id,
                    w.kanal,
                    odczytaj(w)[0],
                    w.blad or PRZERWANE_PROBY,
                    None
                    if w.zrodlo == "rutyna"
                    else (przycisk_jeszcze_raz if json.loads(w.dane).get("po_kopii") else przycisk_dokoncz)(w.id),
                )
                for w in wiersze
            ]
        for id_, kanal, zl, tekst, przycisk in do_wyslania:
            with self._lock:
                rozmowa = self._kanaly.get(kanal)
            if rozmowa is None:
                continue
            with sesja() as s:  # najpierw znacznik: lepiej nie napisać niż napisać dwa razy
                w = s.get(ZlecenieWKolejce, id_)
                if w is None or w.zakonczono is not None:
                    continue
                # Znak, że wysyłka nie jest potwierdzona: gdy program padnie teraz, powiemy to przy następnej okazji.
                w.zakonczono = _teraz()
                w.dane = json.dumps({**json.loads(w.dane), NIEPOTWIERDZONE: True}, ensure_ascii=False)
            try:
                self._napisz(rozmowa, zl, tekst, przycisk)
            except Exception as e:  # także bez wątku (stałe zadanie): wiadomość czeka w bazie i wyjdzie później
                log.exception("informacja o przerwanym zleceniu %s", id_)
                p = oddawanie.paczka(self._wiadomosc(zl, tekst, przycisk), PRZERWANE, tekst)
                self._przechowaj(id_, rozmowa, p, e)
            self._zdejmij_znak(id_)
            self._bloki_kiedy = 0.0  # zamyka też „Kamil pracuje…” tamtej próby

    @staticmethod
    def _zdejmij_znak(id_: int) -> None:
        with sesja() as s:
            w = s.get(ZlecenieWKolejce, id_)
            if w is not None and (d := json.loads(w.dane)).pop(NIEPOTWIERDZONE, None):
                w.dane = json.dumps(d, ensure_ascii=False)

    def _niepowiedziane(self, zl: Zlecenie) -> str:
        """Osoba wraca, a o wcześniejszym przerwanym zleceniu mogła nie dostać słowa (program padł w chwili wysyłki):
        Kamil mówi o tym raz, przy tej okazji."""
        m = zl.miejsce
        z = ZlecenieWKolejce
        with sesja() as s:
            wiersze = s.scalars(
                select(z).where(
                    z.stan == PRZERWANE,
                    z.kanal == m.kanal,
                    z.zespol == m.zespol,
                    z.rozmowa == m.rozmowa,
                    z.zlecajacy == zl.zlecajacy,
                    z.zakonczono < self._start,
                    z.zakonczono > self._start - timedelta(days=PRZERWANE_DNI),
                    z.dane.contains(f'"{NIEPOTWIERDZONE}": true'),
                )
            ).all()
            tytuly = []
            for w in wiersze:
                d = json.loads(w.dane)
                if d.pop(NIEPOTWIERDZONE, None):
                    w.dane = json.dumps(d, ensure_ascii=False)
                    tytuly.append(f"„{' '.join((d.get('slowa') or d.get('tekst') or '').split())[:120]}”")
        if not tytuly:
            return ""
        return (
            f"Wcześniejsze zlecenie tej osoby ({', '.join(tytuly)}) przerwało ponowne uruchomienie aplikacji i mogła nie "
            "dostać o tym wiadomości. Powiedz jej to jednym zdaniem. Nie wracaj do tamtej pracy, jeśli o to nie prosi."
        )

    def _sygnal_zycia(self) -> None:
        with self._lock:
            ids = list(self._w_toku)
        if ids:
            with sesja() as s:
                s.execute(update(ZlecenieWKolejce).where(ZlecenieWKolejce.id.in_(ids)).values(sygnal_zycia=_teraz()))


_KOLEJKA: KolejkaZlecen | None = None
_KOLEJKA_LOCK = threading.Lock()


def kolejka() -> KolejkaZlecen:
    """Jedna kolejka na proces serwera."""
    global _KOLEJKA
    with _KOLEJKA_LOCK:
        if _KOLEJKA is None:
            _KOLEJKA = KolejkaZlecen()
        return _KOLEJKA


def czeka_na_zgode(praca: object, rodzaje: Collection[str]) -> bool:
    """Kawałek pracy stoi na zgodzie systemu. True: zapisane, dalszy ciąg ruszy sam, gdy zgoda będzie (kolejka_zgody).
    False: nie ma czego wznowić (np. praca spoza kolejki). Kolejne wołania w tej samej pracy sumują rodzaje."""
    k = aktywna()
    return k is not None and kolejka_zgody.zapisz(k, praca, rodzaje)


def zgoda_juz_jest(praca: object, rodzaj: str) -> None:
    """Zgoda przyszła jeszcze w trakcie tej pracy i Kamil już z niej korzysta: bez pustego wznowienia."""
    if (k := aktywna()) is not None:
        kolejka_zgody.zdejmij(k, praca, rodzaj)


def aktywna() -> KolejkaZlecen | None:
    """Kolejka, gdy serwer ją uruchomił; inaczej None (rdzeń rozmowy pracuje wtedy bez niej)."""
    k = _KOLEJKA
    return k if k is not None and k.dziala else None


def _ustaw(k: KolejkaZlecen | None) -> None:
    """Dla testów: podmiana kolejki procesu."""
    global _KOLEJKA
    with _KOLEJKA_LOCK:
        _KOLEJKA = k


__all__ = ["KolejkaZlecen", "aktywna", "kolejka", "limit_maszyny", "odczytaj", "zapisz"]
