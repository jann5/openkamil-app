"""„Gdy zmieni się plik, wyślij mi go” od osoby, która nie jest właścicielem: jedna stała zgoda właściciela.

Prośbę właściciel najpierw zatwierdza jak każdą (zespol_prosby). Potem Kamil pokazuje drugą kartę z dokładną ścieżką
pliku i tym, dla kogo jest; dopiero „Zatwierdź” zakłada stałe zadanie. Po zmianie pliku nie pracuje żaden model: kod
wysyła dokładnie ten plik do wątku z prośbą, więc nic innego z komputera właściciela nie wyjdzie tą drogą. Przed każdą
wysyłką sprawdza też, czy ta osoba nadal może go tam dostać (odbiorca_pliku.py)."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from openkamil import czekanie_na_system, dysk, po_zgodzie, rutyny, wysylka_plikow, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna
from openkamil.jezyk_okna import dwa, polacz, wersja, wynik_po_angielsku, z_bledu, z_przekladem
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import odbiorca_pliku, zgody_rutyn
from openkamil.rutyny.pora import CO_MINUT, Pora
from openkamil.szkice import Podglad
from openkamil.wysylka_plikow import NieDoszly

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.rozmowa.obsluga import Rozmowa

log = logging.getLogger(__name__)

NARZEDZIE = "rutyna_plik_dla_osoby"
CO_ILE = 15  # minut; sprawdzanie to sam rozmiar i czas zmiany pliku, bez modelu
TYLKO_NA_PROSBE = (
    "to narzędzie jest tylko dla zatwierdzonej prośby innej osoby o plik z komputera właściciela. Właściciel zakłada "
    "stałe zadanie zwykłym rutyna_zaloz"
)
NIEUDOSTEPNIONY = "Nie wyślę pliku „{}”: nie ma go już w folderach udostępnionych Kamilowi."
ZMIENIL_SIE = "Plik „{}” się zmienił. Wyżej jest aktualna wersja."
ZMIENIL_SIE_NIEPEWNY = (
    "Plik „{}” się zmienił i wysłałem go tutaj, ale {} nie potwierdził, że doszedł. Jeśli nie widzisz go wyżej, "
    "poproś mnie o niego. Drugi raz sam go nie wysyłam, żeby nie było podwójnie."
)
ZMIENIL_SIE_PRYWATNIE = "Plik „{}” się zmienił."
NIE_WIEM_KTO = "Nie wiem, kto o to poprosił. Niech ta osoba napisze do Kamila jeszcze raz."
NIE_SPRAWDZE = "Nie mogę teraz sprawdzić, czy ta osoba nadal może dostawać pliki w tej rozmowie."
WSTRZYMALEM = "Wstrzymałem wysyłanie pliku „{}” dla: {}. Powód: {}, a potem wznów to zadanie w Zaplanowanych."
# Wznowienie w tej samej rozmowie znowu by stanęło: nowa prośba zakłada nowe zadanie tam, gdzie da się wysyłać.
WSTRZYMALEM_NA_DOBRE = "Wstrzymałem wysyłanie pliku „{}” dla: {}. Powód: {}. To zadanie możesz usunąć w Zaplanowanych."


def osoba(p: Praca) -> str | None:
    """Kto poprosił. Po powrocie z karty bez identyfikatora jest tylko „inna osoba”: wtedy nie ma komu wysyłać."""
    return p.od_innej if p.od_innej != po_zgodzie.INNA_OSOBA else None


def _imie(kanal: str, zespol: str, kto: str) -> str:
    """Imię na kartę. Slack sam zamienia wzmiankę na imię, w poczcie imieniem jest adres."""
    if kanal == "slack":
        return f"<@{kto}>"
    if kanal == "email":
        return kto
    from openkamil.kanaly.teams import aktywny_kanal
    from openkamil.zespol import zespol as zespol_kamila

    nazwa = zespol_kamila().nazwa(kanal, zespol, kto)
    if not nazwa and kanal == "teams" and (k := aktywny_kanal()) is not None:
        nazwa = k.nazwa_osoby(kto)
    return nazwa or f"osoba, której imienia nie znam (identyfikator {kto})"


def _odmowa(m: Miejsce, kto: str) -> str | None:
    """Pewny powód, żeby nie wysyłać. Wyjątek: teraz nie da się sprawdzić."""
    try:
        return odbiorca_pliku.odmowa(m, kto)
    except Exception:
        log.warning("plik dla osoby: nie sprawdziłem odbiorcy", exc_info=True)
        raise


def _plik(sciezka: str) -> Path:
    """Zwykły plik z udostępnionych folderów, sprawdzany od nowa przy karcie, po zgodzie i przed każdą wysyłką."""
    if not dysk.wlaczone():
        raise BladPamieci("Właściciel nie udostępnia teraz Kamilowi folderów na komputerze.")
    f = dysk.sciezka(str(Path(sciezka).expanduser()))
    if not f.is_file():
        raise BladPamieci("Tak da się udostępnić tylko jeden plik, nie cały folder.")
    return f


def podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.rutyny import narzedzia_rutyn

    m = p.miejsce
    if not p.od_innej or not dysk.dostep(p) or m is None or not m.watek:
        raise BladPamieci(TYLKO_NA_PROSBE)
    if (kto := osoba(p)) is None:
        raise BladPamieci(NIE_WIEM_KTO)
    f = _plik(str(a.get("sciezka") or "").strip())
    try:
        powod = _odmowa(m, kto)
    except Exception as e:
        raise BladPamieci(f"{NIE_SPRAWDZE} Spróbuj za chwilę.") from e
    if powod:
        raise BladPamieci(f"Nie założę tego wysyłania: {powod}.")
    prywatna = narzedzia_rutyn._prywatna(m.kanal, m.rozmowa)
    a.clear()  # po kliknięciu liczy się tylko to, co ustalił kod i co widać na karcie
    a.update(
        sciezka=str(f),
        _dla=kto,
        _kanal=m.kanal,
        _zespol=m.zespol,
        _rozmowa=m.rozmowa,
        _watek=m.watek,
        _prywatna=prywatna,
    )
    komu = _imie(m.kanal, m.zespol, kto)
    tekst = dwa(
        "Plik: {}\nDla: {}\n\nPo każdej zmianie wyślę ten jeden plik do wątku z prośbą, za każdym razem bez "
        "pytania. Sprawdzam co {} minut. Przestanę, gdy usuniesz to zadanie w zakładce Zaplanowane albo "
        "napiszesz do mnie, żebym przestał. Wstrzymam też sam, gdy ta osoba straci dostęp do tej rozmowy.",
        dysk.po_ludzku(f),
        komu,
        CO_ILE,
    )
    if odbiorca_pliku.obcy_widza(m, kto):
        obcy = "Są tu osoby spoza Twojej firmy (masz tu włączoną wiedzę zespołu), więc plik zobaczą też one."
        tekst = polacz(tekst, dwa(obcy), sep=" ")
    if not prywatna:
        inni = "Ten wątek widzą też inne osoby, więc plik zobaczą wszyscy, którzy go widzą."
        tekst = polacz(tekst, dwa(inni), sep=" ")
    return Podglad("Wysyłać ten plik po każdej zmianie?", tekst, komu=komu, dokad="wątek z prośbą")


def wykonaj(p: Praca, a: dict) -> str:
    from openkamil.rutyny import narzedzia_rutyn

    wlasciciel = (p.kto or "").split(":", 2)[-1]
    f = _plik(a["sciezka"])
    m = Miejsce(a["_kanal"], a["_zespol"], a["_rozmowa"], a["_watek"])
    try:
        powod = _odmowa(m, a["_dla"])
    except Exception:  # noqa: BLE001  (przed każdą wysyłką sprawdzimy jeszcze raz, więc zgoda nie przepada)
        powod = None
    if powod:
        raise BladPamieci(f"Nie założyłem tego wysyłania: {powod}.")
    gdzie = rutyny.Gdzie(a["_kanal"], a["_zespol"], a["_rozmowa"], bool(a["_prywatna"]))
    warunek = {"rodzaj": "plik", "sciezka": str(f), "dla": a["_dla"]}
    pora = Pora(CO_MINUT, co=CO_ILE)
    tresc = f"Wysyłaj plik {f.name} po każdej zmianie"
    r = narzedzia_rutyn.juz_jest(gdzie.kanal, gdzie.zespol, wlasciciel, gdzie.rozmowa, pora, tresc, (), warunek)
    if r is not None:
        return f"Takie stałe zadanie już jest: nr {r['id']}. Nic nowego nie założono."
    id_ = rutyny.zaloz(
        wlasciciel=wlasciciel,
        gdzie=gdzie,
        tresc=tresc,
        pora=pora,
        nazwa=f"plik {f.name}",
        warunek=warunek,
        watek=a["_watek"],
    )
    return (
        f"Zgoda zapisana (stałe zadanie nr {id_}). Gdy plik „{f.name}” się zmieni, wyślę go w tym wątku. "
        "Właściciel może to wyłączyć w zakładce Zaplanowane."
    )


def wyslij(rozmowa: Rozmowa, id_: int, warunek: dict, odcisk: str, teraz: datetime) -> int:
    """Uruchomienie po zmianie: plik i jedno zdanie do wątku. Nieudane zostawia stan, więc ponowi za kwadrans."""
    from openkamil.rutyny.harmonogram import po_uruchomieniu

    with sesja() as s:
        r = s.get(Rutyna, id_)
        if r is None or not r.aktywna:
            return 0
        m = Miejsce(r.kanal, r.zespol, r.rozmowa, r.watek or "")
        wlasciciel, prywatna = r.wlasciciel, r.prywatna
    nazwa = Path(warunek["sciezka"]).name
    try:
        f = _plik(warunek["sciezka"])
    except czekanie_na_system.CzekaNaZgode as e:  # plik jest, a następna próba za kwadrans
        po_uruchomieniu(id_, ok=False, blad=z_bledu(e), rozmowa=rozmowa, teraz=teraz, warunek=True)
        return 0
    except BladPamieci:
        po_uruchomieniu(id_, ok=False, blad=dwa(NIEUDOSTEPNIONY, nazwa), rozmowa=rozmowa, teraz=teraz, warunek=True)
        return 0
    try:
        powod = _odmowa(m, warunek["dla"])
    except Exception:  # noqa: BLE001  (chwilowy błąd: stan zostaje, więc ponowimy za kwadrans)
        blad = polacz(dwa(NIE_SPRAWDZE), dwa("Spróbuję za kwadrans."), sep=" ")
        po_uruchomieniu(id_, ok=False, blad=blad, rozmowa=rozmowa, teraz=teraz, warunek=True)
        return 0
    if powod:
        komu = _imie(m.kanal, m.zespol, warunek["dla"])
        wzor = WSTRZYMALEM_NA_DOBRE if powod == odbiorca_pliku.BEZ_UPRAWNIENIA else WSTRZYMALEM
        tekst = dwa(wzor, nazwa, komu, dwa(powod))
        _wstrzymaj(rozmowa, id_, m, wlasciciel, tekst, teraz)
        return 0
    with sesja() as s:  # „Wstrzymaj” albo „Usuń” kliknięte, gdy sprawdzaliśmy
        r = s.get(Rutyna, id_)
        if r is None or not r.aktywna:
            return 0
    # Najpierw plik: gdy się nie wyśle, w wątku nie zostaje zapowiedź bez załącznika powtarzana co kwadrans.
    powod = rozmowa._wyslij_pliki(m, (f,))
    los = powod if isinstance(powod, NieDoszly) and (powod.niepewne or powod.poszly) else None  # poszedł albo mógł
    if powod and los is None:
        blad = dwa("Nie wysłałem pliku „{}”: {}", nazwa, z_przekladem(powod, wynik_po_angielsku(powod)))
        po_uruchomieniu(id_, ok=False, blad=blad, rozmowa=rozmowa, teraz=teraz, warunek=True)
        return 0
    po_uruchomieniu(id_, ok=True, odcisk=odcisk, rozmowa=rozmowa, teraz=teraz)
    _slad(id_, m, wlasciciel, warunek["dla"], prywatna, nazwa)
    tekst = dwa(ZMIENIL_SIE, nazwa)
    if los is not None and los.prywatnie:  # kanał Teams: plik idzie do rozmowy prywatnej, a w wątku zostaje zdanie
        tekst = polacz(dwa(ZMIENIL_SIE_PRYWATNIE, nazwa), wysylka_plikow.dla_czlowieka(los, (f,)), sep=" ")
    elif los is not None:
        tekst = dwa(ZMIENIL_SIE_NIEPEWNY, nazwa, los.komunikator)
    tekst = _jak_osoba(m, warunek["dla"], tekst)
    try:
        nr = rozmowa.kanal.odpisz(m, tekst, None)
        if nr:
            if (przypisz := getattr(rozmowa.kanal, "przypisz_rutyne", None)) is not None:
                przypisz(nr, id_)
            rozmowa._zapisz_kamila(replace(m, watek=m.watek or nr), nr, tekst)
    except Exception:  # noqa: BLE001  (plik już jest w wątku)
        log.warning("rutyna %s: plik wysłany, zdanie pod nim nie", id_, exc_info=True)
    return 1


def _jak_osoba(m: Miejsce, kto: str, tekst: str) -> str:
    """Zdanie w języku, w którym ta osoba pisze w tej rozmowie."""
    from openkamil.kanaly.slowa_kart import po_angielsku_tu

    return str(wersja(tekst, po_angielsku_tu(m, kto, wszedzie=True)))


def _wstrzymaj(rozmowa: Rozmowa, id_: int, m: Miejsce, wlasciciel: str, tekst: str, teraz: datetime) -> None:
    """Zadanie staje, a właściciel raz dostaje prywatnie powód: w komunikatorze, a gdy się nie da, w aplikacji."""
    from openkamil.rutyny import aplikacja

    rutyny.wstrzymaj(id_)
    with sesja() as s:
        if (r := s.get(Rutyna, id_)) is not None:
            r.ostatnio, r.wynik = teraz, "blad"
    try:
        if dm := zgody_rutyn.rozmowa_prywatna(rozmowa.kanal, m.kanal, wlasciciel):
            tekst = _jak_osoba(Miejsce(m.kanal, m.zespol, dm, ""), wlasciciel, tekst)
            if nr := rozmowa.kanal.napisz(dm, tekst):
                rozmowa._zapisz_kamila(Miejsce(m.kanal, m.zespol, dm, nr), nr, tekst)
                return
    except Exception:  # noqa: BLE001  (zostaje aplikacja)
        log.warning("rutyna %s: powód wstrzymania nie wyszedł prywatnie", id_, exc_info=True)
    okno = aplikacja.KanalAplikacji()
    okno.przypisz_rutyne(okno.napisz(aplikacja.miejsce(None).rozmowa, str(tekst)), id_)


def _slad(id_: int, m: Miejsce, wlasciciel: str, dla: str, prywatna: bool, nazwa: str) -> None:
    """Wpis w „co zrobiłem bez pytania”: komu poszedł który plik i na jakiej podstawie."""
    d = zgody.Dzialanie(
        f"{m.kanal}:{m.zespol}:{wlasciciel}",
        zgody_rutyn.rodzaj(m.kanal, prywatna),
        (zgody_rutyn.odbiorca(m.kanal, m.zespol, m.rozmowa, dla, prywatna),),
        f"Plik {nazwa} po zmianie",
        zalaczniki=(nazwa,),
        rutyna=id_,
        narzedzie="rutyna",
        zespol=f"{m.kanal}:{m.zespol}",
    )
    powod = "stała zgoda właściciela z karty na wysyłanie tego pliku"
    try:
        zgody.zapisz_slad(d, zgody.Decyzja(True, zgody.BEZ_PYTANIA, powod), wynik="wysłane")
    except Exception:  # noqa: BLE001  (ślad to dziennik; plik już poszedł)
        log.exception("ślad wysłanego pliku, rutyna %s", id_)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NARZEDZIE,
            "Gdy zatwierdzona prośba innej osoby brzmi „wyślij mi ten plik za każdym razem, gdy się zmieni”: karta dla "
            "właściciela na stałe wysyłanie tego jednego pliku do tego wątku. Nic nie rusza, dopóki właściciel nie "
            "kliknie.",
            {"sciezka": ("string", True, "pełna ścieżka pliku z dysk_lista")},
            wykonaj,
            podglad=podglad,
            tylko_karta=True,
            skutek=zgody.Skutek(wybor="stałe dawanie Twojego pliku innej osobie potwierdzasz na karcie"),
            wraca=False,  # klik zakłada wysyłanie i na tym prośba się kończy
            dla=lambda p: bool(osoba(p)) and dysk.dostep(p),
        )
    ]
