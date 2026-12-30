"""Karta z gotowym wpisem stałego zadania, którego Kamil sam na kanał nie wysłał.

Osoba, która założyła zadanie, dostaje w rozmowie prywatnej cały wpis i przyciski: „Wyślij na kanał” publikuje go od
razu, a „Wyślij i dalej bez pytania” zapisuje też zgodę na następne wpisy tego zadania. Idzie dokładnie to, co było na
karcie, bez ponownej pracy Kamila. Kiedy wpis nie potrzebuje karty, rozstrzyga `zgody_rutyn.cel_wysylki`."""

from __future__ import annotations

import logging
import secrets
import shutil
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import dane_osob, niewypelnione, odmowa_w_rozmowach, szkice, zgody
from openkamil.config import ustawienia
from openkamil.db import sesja
from openkamil.jezyk_obcy import obcy
from openkamil.jezyk_okna import po_angielsku, polacz, wersja, z_przekladem
from openkamil.pamiec import WLASCICIEL, BladPamieci, Gdzie
from openkamil.rozmowa.model import Miejsce, Rodzaj, Zdarzenie
from openkamil.rutyny.pochodzenie import ZEWNATRZ, po_ludzku
from openkamil.szkice import WYBOR, Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)

NAZWA = "rutyna_wpis"
ZAWSZE, TERAZ = "zawsze", "teraz"
OSOBOWE = "dane_osobowe"
_KATALOG = "rutyny-wpisy"  # kopie plików czekające na kliknięcie (przechowywanie.CZEKAJACE_NA_ZGODE)

# Wszystkie napisy: (po polsku, po angielsku).
CZEKA = (
    "„{nazwa}” jest gotowe. Nie wysłałem tego sam na {kanal}, bo {powod}.",
    "“{nazwa}” is ready. I did not post it to {kanal} myself because {powod}.",
)
BEZ_KARTY = (
    "„{nazwa}” jest gotowe. Nie wysłałem tego sam na {kanal}, bo {powod}. Cały wpis masz tutaj:",
    "“{nazwa}” is ready. I did not post it to {kanal} myself because {powod}. Here is the whole post:",
)
_TYTUL = ("Wysłać ten wpis na {kanal}?", "Post this to {kanal}?")
_PLIKI = ("Pliki: {pliki}", "Files: {pliki}")
_ZAKRES = (
    "„Wyślij i dalej bez pytania”: następne wpisy tego zadania na {kanal}{takze}.",
    "“Post and stop asking”: the next posts from this task to {kanal}{takze}.",
)
_TAKZE = (", także {co}", ", including {co}")
_Z_NIEZNANYM = ("z treścią, której źródła nie znam", "content when I cannot tell where it comes from")
_TEZ_INNY_JEZYK = ("w języku, którego nie umiem sprawdzić", "posts in a language I cannot check")
_WYBORY = (
    ((ZAWSZE, "Wyślij i dalej bez pytania"), (TERAZ, "Wyślij na kanał")),
    ((ZAWSZE, "Post and stop asking"), (TERAZ, "Post to channel")),
)
_ODMOWA = ("Nie wysyłaj", "Don’t post")
_WYSLANE = ("Wysłane na {kanal}.", "Posted to {kanal}.")
_NASTEPNE = ("Następne wpisy tego zadania pójdą tam bez pytania.", "The next posts from this task will go there too.")
_BEZ_ZGODY = (
    "Nie udało się zapisać zgody na następne wpisy, więc przy następnym znowu zapytam.",
    "I could not save your consent for the next posts, so I will ask again next time.",
)
_BEZ_PLIKOW = ("Pliki tam nie doszły: {powod}.", "The files did not get there: {powod}.")

_KLASY = {
    "oferta": ("ofertę lub cenę", "an offer or a price"),
    "umowa": ("umowę lub zamówienie", "a contract or an order"),
    "obietnica": ("obietnicę lub termin", "a promise or a deadline"),
    zgody.ZOBOWIAZANIE: ("zobowiązanie pieniężne lub gwarancję", "a payment commitment or a guarantee"),
    zgody.NOWE_ZOBOWIAZANIE: ("nowe zobowiązanie pieniężne", "a new payment commitment"),
    zgody.HASLO: ("hasło, PIN lub klucz", "a password, PIN or key"),
    OSOBOWE: ("dane osobowe", "personal data"),
    zgody.INNY_JEZYK: ("tekst w języku, którego sam nie umiem sprawdzić", "text in a language I cannot check myself"),
}
_INNY_JEZYK = (
    "jest w języku, którego sam nie umiem sprawdzić, więc pytam o to raz",
    "it is in a language I cannot check myself, so I am asking once",
)
_ZAWIERA = ("wpis zawiera {co}, a {czemu}", "the post contains {co}, and {czemu}")
_Z_INNYCH = ("część treści pochodzi {skad}, a nie z tego kanału", "part of it comes {skad}, not from this channel")
_NIENAZWANE = (
    "część treści pochodzi {skad}, a przy zakładaniu tego zadania nie było o tym mowy",
    "part of it comes {skad}, which you did not mention when you set this task up",
)
_SPOZA = ("część treści nie pochodzi z tego kanału", "part of it does not come from this channel")
_OBCY = ("na tym kanale są osoby spoza zespołu", "this channel has people from outside the team")
_NIE_WIEM = ("nie wiem, skąd pochodzi cała treść", "I cannot tell where all of it comes from")
_BRAK_ZGODY = ("nie mam jeszcze Twojej zgody na wpisy tam", "I do not have your consent to post there yet")
_BLAD_OCENY = ("nie udało się sprawdzić zgody", "I could not check your consent")

_KANALY = {
    "slack": ("kanał na Slacku", "a Slack channel"),
    "teams": ("kanał w Teams", "the Teams channel"),
    "telegram": ("grupę na Telegramie", "the Telegram group"),
    "discord": ("kanał na Discordzie", "the Discord channel"),
}


@dataclass(frozen=True)
class Karta:
    id: int
    kopie: Path | None  # katalog z kopiami plików

    def cofnij(self) -> None:
        """Karty nie udało się pokazać: następna próba zrobi nową."""
        if szkice.usun_czekajacy(self.id):
            _usun(self.kopie)


def nazwa_kanalu(m: Miejsce, kto: str, en: bool) -> str:
    """Kanał słowami: „#social”, a gdy nazwy nie znamy, „kanał w Teams”."""
    ogolnie = _KANALY.get(m.kanal, ("ten kanał", "this channel"))[en]
    if m.kanal != "slack":
        return ogolnie
    from openkamil.kanaly import slack_wpis

    try:
        nazwa = slack_wpis.czytelny(kto, f"<#{m.rozmowa}>")
    except Exception:  # noqa: BLE001  (bez nazwy karta dalej mówi, co się stanie)
        log.warning("nazwa kanału %s", m.rozmowa, exc_info=True)
        return ogolnie
    return nazwa if nazwa.startswith("#") else ogolnie


def powod(decyzja: zgody.Decyzja | None, skad: Collection[str] | None, en: bool) -> str:
    """Dlaczego wpis nie poszedł sam, zwykłymi słowami."""
    if decyzja is None:
        return _BLAD_OCENY[en]
    if isinstance(decyzja, (niewypelnione.PusteMiejsca, odmowa_w_rozmowach.PoOdmowie)):
        return str(wersja(decyzja.powod, en))
    if not decyzja.klasy and decyzja.zrodla:
        nazwane = po_ludzku(decyzja.zrodla, en)
        return _NIENAZWANE[en].format(skad=nazwane) if nazwane else _NIE_WIEM[en]
    if not decyzja.klasy:
        return _BRAK_ZGODY[en]
    if decyzja.klasy == {zgody.INNY_JEZYK}:
        return _INNY_JEZYK[en]
    if skad is None:
        czemu = _NIE_WIEM[en]
    elif ZEWNATRZ in skad:
        czemu = _OBCY[en]
    elif zrodla := po_ludzku(skad, en):
        czemu = _Z_INNYCH[en].format(skad=zrodla)
    else:
        czemu = _SPOZA[en]
    nazwy = {k: v[en] for k, v in _KLASY.items() if k in decyzja.klasy}
    if OSOBOWE in nazwy and (dane := _dane(decyzja.klasy, en)):
        nazwy[OSOBOWE] = f"{nazwy[OSOBOWE]} ({dane})"
    co = ", ".join(nazwy.values())
    return _ZAWIERA[en].format(co=co, czemu=czemu)


def _dane(klasy: Collection[str], en: bool) -> str:
    """Rodzaje danych osób zwykłymi słowami, np. „zarobki i premie”."""
    rodzaje = dane_osob.zgodzone([k for k in klasy if k != OSOBOWE]) - {dane_osob.INNE}
    return str(wersja(dane_osob.nazwy(rodzaje), en)) if rodzaje else ""


def _na_stale(
    decyzja: zgody.Decyzja | None, skad: Collection[str] | None, inny_jezyk: bool = False
) -> tuple[str, ...] | None:
    """Klasy treści i prywatne źródła, które obejmie „dalej bez pytania”. None: bez tego przycisku, bo i tak
    zapytalibyśmy następnym razem (nowe zobowiązanie pieniężne, a na kanale z osobami z zewnątrz także umowy i dane osób).
    Z danych osób obejmuje tylko te rodzaje, które są na tej karcie. Puste miejsca to sprawa tej jednej treści: zgoda na
    następne wpisy już jest."""
    if decyzja is None or isinstance(decyzja, (niewypelnione.PusteMiejsca, odmowa_w_rozmowach.PoOdmowie)):
        return None
    szeroko = skad is not None and ZEWNATRZ not in skad
    zostaja = decyzja.klasy - {zgody.INNY_JEZYK, zgody.NOWE_ZOBOWIAZANIE}
    if zostaja and not szeroko:
        return None
    if zgody.NOWE_ZOBOWIAZANIE in decyzja.klasy and not zostaja and not decyzja.zrodla and decyzja.zgoda:
        return None  # na zwykłe wpisy zgoda już jest, a o zobowiązanie zapytamy i tak
    klasy = zgody.W_ZESPOLE if szeroko else frozenset()
    klasy |= {k for k in decyzja.klasy if k == OSOBOWE or k.startswith(dane_osob.ZNACZNIK)}
    if inny_jezyk or zgody.INNY_JEZYK in decyzja.klasy:
        klasy |= {zgody.INNY_JEZYK}
    return tuple(sorted(klasy | {f"{zgody.ZRODLO}{x}" for x in decyzja.zrodla}))


def _dalej(klasy: tuple[str, ...], zrodla: Collection[str], kanal: str, en: bool) -> str:
    """Co obejmie „dalej bez pytania”: miejsce, a obok zwykłych wpisów tylko to, na co osoba zgadza się dodatkowo."""
    takze = []
    if OSOBOWE in klasy:
        takze.append(_dane(klasy, en) or _KLASY[OSOBOWE][en])
    if zrodla:
        takze.append(po_ludzku(zrodla, en) or _Z_NIEZNANYM[en])
    if zgody.INNY_JEZYK in klasy:
        takze.append(_TEZ_INNY_JEZYK[en])
    return _ZAKRES[en].format(kanal=kanal, takze=_TAKZE[en].format(co=", ".join(takze)) if takze else "")


def karta(
    rutyna_id: int,
    m: Miejsce,
    dm: Miejsce,
    wlasciciel: str,
    tekst: str,
    pliki: tuple[Path, ...],
    *,
    watek: str,
    wzmianka: str | None,
    decyzja: zgody.Decyzja | None,
    skad: Collection[str] | None,
    en: bool,
) -> Karta:
    """Szkic z całym wpisem dla osoby, która założyła zadanie. `dm`: gdzie stanie karta."""
    kto = f"{m.kanal}:{m.zespol}:{wlasciciel}"
    kanaly = tuple(nazwa_kanalu(m, kto, e) for e in (False, True))
    klasy = _na_stale(decyzja, skad, obcy(tekst))

    def podglad(en: bool) -> Podglad:
        dol = [_PLIKI[en].format(pliki=", ".join(f.name for f in pliki))] if pliki else []
        if klasy is not None:
            dol.append(_dalej(klasy, decyzja.zrodla if decyzja is not None else (), kanaly[en], en))
        return Podglad(
            _TYTUL[en].format(kanal=kanaly[en]),
            tekst,
            dokad=kanaly[en],
            wybory=_WYBORY[en] if klasy is not None else _WYBORY[en][1:],
            odmowa=_ODMOWA[en],
            dopisek="\n".join(dol),
        )

    osoba = WLASCICIEL if zgody._jest_wlascicielem(kto) else kto
    kopie, sciezki = _skopiuj(pliki)
    argumenty: dict[str, Any] = {
        "_kanal": m.kanal,
        "_zespol": m.zespol,
        "_rozmowa": m.rozmowa,
        "_watek": watek,
        "_wzmianka": wzmianka,
        "_tekst": tekst,
        "_pliki": sciezki,
        "_rutyna": rutyna_id,
        "_na_stale": list(klasy or ()),
    }
    try:
        gdzie = Gdzie(osoba, f"{m.kanal}:{m.zespol}", autor=wlasciciel)
        sz = szkice.zapisz(gdzie, kto, NAZWA, argumenty, szkice.w_obu(podglad), dm, en=en)
    except Exception:
        _usun(kopie)
        raise
    return Karta(sz.id, kopie)


# --- pliki ------------------------------------------------------------------------------------------------------------
def _baza() -> Path:
    return ustawienia().katalog_danych / _KATALOG


def _skopiuj(pliki: tuple[Path, ...]) -> tuple[Path | None, list[str]]:
    """Kopie, bo pliki pracy znikają, a człowiek może kliknąć jutro."""
    if not pliki:
        return None, []
    cel = _baza() / secrets.token_hex(8)
    sciezki = []
    for i, f in enumerate(pliki):
        kopia = cel / f.name
        if kopia.exists():
            kopia = cel / f"{f.stem} ({i + 1}){f.suffix}"
        cel.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, kopia)
        sciezki.append(str(kopia))
    return cel, sciezki


def _usun(kopie: Path | None) -> None:
    if kopie is not None:
        shutil.rmtree(kopie, ignore_errors=True)


def _pliki(a: dict) -> tuple[Path, ...]:
    baza = _baza().resolve()
    wynik = []
    for s in a.get("_pliki") or []:
        f = Path(str(s)).resolve()
        if f.parent.parent != baza or not f.is_file():
            raise BladPamieci(f"pliku „{Path(str(s)).name}” z tego wpisu już nie ma, więc nic nie wysłałem")
        wynik.append(f)
    return tuple(wynik)


# --- kliknięcie -------------------------------------------------------------------------------------------------------
def _wykonaj(p: Praca, a: dict) -> str:
    from openkamil import kolejka
    from openkamil.rozmowa import dziennik

    m = Miejsce(str(a["_kanal"]), str(a["_zespol"]), str(a["_rozmowa"]), str(a.get("_watek") or ""))
    nazwa, po_en = (nazwa_kanalu(m, p.zlecajacy, en) for en in (False, True))
    pliki = _pliki(a)
    k = kolejka.aktywna()
    rozmowa = k.rozmowa_kanalu(m.kanal) if k is not None else None
    if rozmowa is None:
        raise BladPamieci(f"nie mam teraz połączenia z komunikatorem, więc wpis nie poszedł na {nazwa}")
    tekst = str(a["_tekst"])
    if m.watek:
        nr = rozmowa.kanal.odpisz(m, tekst, a.get("_wzmianka") or None)
    else:
        nr = rozmowa.kanal.napisz(m.rozmowa, tekst)
    if not nr:
        raise BladPamieci(f"komunikator nie potwierdził wpisu. Sprawdź {nazwa}, zanim wyślesz go jeszcze raz")
    watek = m.watek or nr
    try:
        with sesja() as s:
            z = Zdarzenie(m.kanal, m.zespol, m.rozmowa, watek, Rodzaj.WIADOMOSC, nr, tekst=tekst, od_kamila=True)
            dziennik.dopisz(s, z, watek)
    except Exception:  # noqa: BLE001  (wpis już stoi na kanale)
        log.exception("dziennik wpisu rutyny %s", a.get("_rutyna"))
    wynik = [z_przekladem(_WYSLANE[0].format(kanal=nazwa), _WYSLANE[1].format(kanal=po_en))]
    if pliki:
        w_watku = Miejsce(m.kanal, m.zespol, m.rozmowa, watek)
        if (dlaczego := rozmowa._wyslij_pliki(w_watku, pliki, p.zlecajacy.split(":", 2)[-1])) is not None:
            powod_ = z_przekladem(str(dlaczego), po_angielsku(str(dlaczego)))
            wynik.append(
                z_przekladem(*(t.format(powod=wersja(powod_, i == 1).rstrip(".")) for i, t in enumerate(_BEZ_PLIKOW)))
            )
    if a.get(WYBOR) == ZAWSZE:
        try:
            wynik.append(z_przekladem(*(_NASTEPNE if _udziel(p.zlecajacy, m, a, nazwa) else _BEZ_ZGODY)))
        except Exception:  # noqa: BLE001  (wpis poszedł; o następny zapytamy)
            log.exception("zgoda na wpisy rutyny %s", a.get("_rutyna"))
            wynik.append(z_przekladem(*_BEZ_ZGODY))
    return polacz(*wynik, sep=" ")


def _udziel(kto: str, m: Miejsce, a: dict, nazwa: str) -> bool:
    """Zgoda z przycisku na następne wpisy tego zadania na tym kanale. False: zadania już nie ma."""
    from openkamil.db.modele import Rutyna
    from openkamil.rutyny import zgody_rutyn

    rutyna_id = int(a["_rutyna"])
    with sesja() as s:
        if s.get(Rutyna, rutyna_id) is None:
            return False
    d = zgody_rutyn._wpis(rutyna_id, m, kto.split(":", 2)[-1], False, "")
    klasy = a.get("_na_stale") or ()
    opis = f"wpisy stałego zadania na {nazwa}"
    if skad := po_ludzku([k.removeprefix(zgody.ZRODLO) for k in klasy if k.startswith(zgody.ZRODLO)], False):
        opis += f", także z treścią {skad}"
    zg = zgody.udziel(d, zgody.Przycisk(kto), klasy=klasy, opis=opis)
    with sesja() as s:
        if (r := s.get(Rutyna, rutyna_id)) is not None:
            r.zgoda_id = zg.id
    return True


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Wpis stałego zadania, który czeka na kliknięcie. Kartę tworzy tylko OpenKamil.",
            {},
            _wykonaj,
            w_katalogu=True,
            podglad=lambda p, a: Podglad("", ""),
            tylko_karta=True,
            skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
            wraca=False,
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]


__all__ = ["BEZ_KARTY", "CZEKA", "NAZWA", "Karta", "karta", "narzedzia", "nazwa_kanalu", "powod"]
