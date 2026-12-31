"""Skąd stałe zadanie weźmie treść, ustalone przy zakładaniu, a nie rano, gdy nikt nie patrzy.

Kamil podaje w polu `zrodla`, dokąd zajrzy. Samo pole nie jest zgodą: gdy zadanie coś wysyła, a osoba o tym źródle nie
mówiła, dostaje jedno zdanie na karcie. Dopiero jej kliknięcie albo słowa po tym zdaniu zapisują źródło w zgodzie tego
zadania (`zrodlo:<nazwa>`, jak „dalej bez pytania”). Zadanie, które niczego prywatnego nie wysyła, żadnej karty nie ma.
Gdy osoba odmówi albo nie odpowie, zostaje pytanie przy pierwszej wysyłce (`zrodla_wysylki`).

Zgoda obejmuje to, co było w zdaniu: ten plik albo ten folder, a cały komputer tylko wtedy, gdy zdanie mówiło o nim."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import powtorki, sciezki, szkice, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta, Rutyna, Szkic
from openkamil.jezyk_okna import dwa, z_przekladem
from openkamil.pamiec import BladPamieci
from openkamil.rutyny import aplikacja, obca_tresc, pliki_zadania, pochodzenie
from openkamil.rutyny.pochodzenie import APLIKACJA, INNE, KOMPUTER, NAZWY, ROZMOWA, rodzaj
from openkamil.rutyny.zrodla_zgody import PRYWATNE, Nazwane, _nazwa_w_tekscie, _wyrazy, nienazwane, zaweza
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "zadanie_zrodla"
META = "rutyna_zrodla:"
MAX_META = 512  # tyle mieści kolumna
CUDZA = "cudza"  # przy zakładaniu Kamil czytał cudzą treść (obca_tresc.py)
ZAPAS = 20  # miejsce na ten jeden wpis
_NUMER, _ZRODLA, _KIEDY, _ZASTAPIONA = "numer", "zrodla", "_zalozone", "_zastapiona"
_JAWNE = ("strona", "dane")  # publiczny internet i to, co dała sama osoba: nigdy o nie nie pytamy
_RODZAJE = (*sorted(PRYWATNE - {INNE, APLIKACJA}), *_JAWNE)
_KANAL = re.compile(r"^<#[^|>]*\|([^>]+)>$")

POLE = (
    {"type": "array", "items": {"type": "string"}},
    False,
    "skąd przy uruchomieniach weźmiesz treść i listę odbiorców. Osobiste miejsca: poczta, kalendarz, kontakty, wiedza, "
    "prywatne (notatki i pamięć osoby), rozmowa:<kanał>, odpowiedzi (prywatne odpowiedzi ludzi). Reszta: strona, dane "
    "(to, co osoba dała w tej rozmowie), komputer:<pełna ścieżka pliku albo folderu>, baza, aplikacja:<nazwa>, np. "
    "aplikacja:google_drive; skrypt i program na komputerze to komputer. Podaj wszystko, co będzie potrzebne, i nic "
    "więcej. To nie jest zgoda: o osobiste miejsce, którego osoba nie nazwała, OpenKamil sam zapyta ją teraz, raz",
)
PODAJ = (
    " Gdy treść albo odbiorców weźmiesz z osobistego miejsca (poczta, kalendarz, kontakty, notatki, inna rozmowa), "
    "podaj to teraz: rutyna_zmien z akcja=zmien, numer={nr} i samym polem zrodla. Bez tego osoba dostanie "
    "pytanie dopiero przy pierwszym uruchomieniu."
)


@dataclass(frozen=True)
class Dopisek:
    dla_modelu: str = ""
    dla_osoby: str = ""  # do zdania, które Kamil przepisuje osobie: bez niego obiecywałoby wysyłkę bez pytania


# --- co podał Kamil ---------------------------------------------------------------------------------------------------
def _sciezka(s: str) -> str:
    return unicodedata.normalize("NFC", sciezki.prawdziwa(s))


def _jedno(tekst: str) -> str:
    glowa, _, reszta = " ".join(tekst.split()).partition(":")
    r, reszta = glowa.strip().casefold(), reszta.strip()
    if r == APLIKACJA and (nazwa := re.sub(r"[\W_]+", "_", reszta.casefold()).strip("_")):
        return f"{APLIKACJA}:{nazwa}"
    if r not in _RODZAJE:
        raise BladPamieci(
            f"zrodla: nie znam „{tekst[:60]}”. Wpisz: {', '.join(_RODZAJE)} albo aplikacja:<nazwa>. Plik: "
            "komputer:<pełna ścieżka>; plik z tej rozmowy: dane"
        )
    if r == KOMPUTER and reszta:
        if not (reszta.startswith("~") or sciezki.pelna(reszta)):
            wzor = "C:\\Users\\…\\" if sciezki.windows() else "/Users/…/"
            raise BladPamieci(f"zrodla: podaj pełną ścieżkę, np. komputer:{wzor}{reszta[:60]}")
        pelna = _sciezka(reszta)
        if sciezki.caly_dysk(pelna) or pelna == _sciezka("~"):
            return KOMPUTER
        return f"{KOMPUTER}:{pelna}{'/' if Path(pelna).is_dir() or sciezki.ukosniki(reszta).endswith('/') else ''}"
    if r == ROZMOWA and reszta:
        m = _KANAL.match(reszta)
        return f"{ROZMOWA}:{(m.group(1) if m else reszta).lstrip('#').casefold()}"
    return r


def podane(a: dict) -> tuple[str, ...] | None:
    """Źródła z pola `zrodla` w jednej postaci. None: pola nie podano."""
    if (lista := a.get("zrodla")) is None:
        return None
    lista = lista if isinstance(lista, list) else [lista]
    return _najszersze(_jedno(str(x)) for x in lista if str(x).strip())


def _najszersze(zrodla: Any) -> tuple[str, ...]:
    """Bez powtórzeń i bez szczegółów, które obejmuje już szersze źródło."""
    x = set(zrodla)
    return tuple(sorted(z for z in x if ":" not in z or rodzaj(z) not in x))


def _zapisane(nr: int) -> dict:
    with sesja() as s:
        m = s.get(Meta, f"{META}{nr}")
        return json.loads(m.wartosc) if m is not None else {}


def zapamietaj(nr: int, zrodla: tuple[str, ...] | None, droga: str | None = None) -> None:
    """Zapis tego, co podał Kamil: nie zgoda, tylko lista do pytania. `droga`: narzędzie wysyłki sprawdzone na sucho."""
    if zrodla is None and droga is None:
        return
    d = _zapisane(nr)
    if zrodla is not None:
        d["zrodla"] = list(zrodla)
    if droga is not None:
        d["droga"] = droga
    tekst = json.dumps(d, ensure_ascii=False)
    if len(tekst) > MAX_META - ZAPAS:  # długie ścieżki: zdanie powie wtedy o plikach na komputerze ogólnie
        d["zrodla"] = list(_najszersze(KOMPUTER if rodzaj(x) == KOMPUTER else x for x in d.get("zrodla") or ()))
        tekst = json.dumps(d, ensure_ascii=False)
    if len(tekst) > MAX_META - ZAPAS:
        raise BladPamieci("zrodla: za dużo naraz. Podaj same rodzaje, np. poczta, komputer, rozmowa")
    with sesja() as s:
        s.merge(Meta(klucz=f"{META}{nr}", wartosc=tekst))


def _zapisz_cudza(p: Praca, nr: int) -> None:
    """„Nie było nic cudzego” zapisuje tylko praca, która założyła zadanie: o starszym już się tego nie dowiemy."""
    d = _zapisane(nr)
    cudza = obca_tresc.przy_zakladaniu(p, pliki_zadania.zrodla(nr))
    if (d[CUDZA] or not cudza) if CUDZA in d else nr not in p.zalozone:
        return
    _wpisz_cudza(nr, d, cudza)


def _wpisz_cudza(nr: int, d: dict, cudza: bool) -> None:
    with sesja() as s:
        s.merge(Meta(klucz=f"{META}{nr}", wartosc=json.dumps({**d, CUDZA: cudza}, ensure_ascii=False)))


def napisane_przez_osobe(nr: int) -> None:
    """Nowe zadanie, które osoba sama wpisała w aplikacji: nic go nie podsunęło."""
    _wpisz_cudza(nr, _zapisane(nr), False)


def po_cudzej_tresci(nr: int) -> bool:
    """Czy w rozmowie, w której osoba zakładała albo zmieniała to zadanie, Kamil czytał cudzą treść. Raz tak: zostaje.
    Bez zapisu, czyli w zadaniu sprzed tej wersji, i gdy zapisu nie da się odczytać: tak."""
    try:
        return _zapisane(nr).get(CUDZA) is not False
    except (ValueError, AttributeError):
        return True


def slowa_osoby(nr: int) -> list[str]:
    """Wszystko, co osoba sama powiedziała o tym zadaniu: przy zakładaniu, przy ostatniej zmianie i w zgodzie na całość.
    „Przestaw na 9” zmienia porę, a nie to, skąd zadanie bierze treść; „już bez maili” zmienia właśnie to."""
    from openkamil import rutyny, zakres

    with sesja() as s:
        slowa = [rutyny.slowa(s, nr)]
        if not zaweza(slowa[0]):
            slowa += [z.cytat or "" for z in zgody._aktywne(s, None) if z.rutyna == str(nr) and z.zrodlo == "rutyna"]
    if (z := zakres.dla_rutyny(nr)) is not None:
        slowa.append(z.zgoda.cytat or "")
    return list(dict.fromkeys(x for x in slowa if x))


# --- co osoba potwierdziła --------------------------------------------------------------------------------------------
def _odbiorca(nr: int) -> str:
    return f"zadanie:{nr}"


def potwierdzone(nr: int) -> frozenset[str]:
    """Źródła z karty tego zadania, na które zgodziła się osoba, do której ono należy."""
    from openkamil import zakres

    with sesja() as s:
        moje = [zgody._widok(z) for z in zgody._aktywne(s, None, zakres.INNE) if z.rutyna == str(nr)]
    klasy = {k for z in moje if z.odbiorcy == (_odbiorca(nr),) for k in z.klasy}
    return frozenset(k.removeprefix(zgody.ZRODLO) for k in klasy if k.startswith(zgody.ZRODLO))


def _obejmuje(zgoda: str, zrodlo: str) -> bool:
    if zgoda == zrodlo or zgoda == rodzaj(zrodlo) or (zgoda == KOMPUTER and rodzaj(zrodlo) == NAZWY):
        return True
    if rodzaj(zgoda) != rodzaj(zrodlo) or ":" not in zgoda or ":" not in zrodlo:
        return False
    a, b = zgoda.split(":", 1)[1], zrodlo.split(":", 1)[1]
    if rodzaj(zgoda) == APLIKACJA:
        return a == re.sub(r"[\W_]+", "_", b.casefold()).strip("_")
    if rodzaj(zgoda) != KOMPUTER or not (b.startswith("~") or sciezki.pelna(b)):
        return False
    x, y = _sciezka(a).casefold(), _sciezka(b).casefold()
    return x == y or (a.endswith("/") and sciezki.w_folderze(y, x))


def _bez(zrodla: Collection[str], zgody_: Collection[str], tresc: str = "") -> frozenset[str]:
    """Źródła, których nie obejmuje żadna z tych zgód."""
    zostaje = {x for x in zrodla if not any(_obejmuje(z, x) for z in zgody_)}
    objete = {sciezki.nazwa(x.split(":", 1)[1]) for x in set(zrodla) - zostaje if x.startswith(f"{KOMPUTER}:")}
    # Dysk zapisuje pełną ścieżkę obok tej, którą wpisał Kamil: sama nazwa potwierdzonego pliku to dalej ten plik.
    zostaje -= {f"{KOMPUTER}:{n}" for n in objete}
    if any(rodzaj(z) == KOMPUTER for z in zgody_):  # nazwy zobaczone po drodze liczą się, gdy wychodzą w treści
        tresc = _wyrazy(tresc)
        zostaje -= {
            x
            for x in zostaje
            if rodzaj(x) == NAZWY and ((n := x.partition(":")[2]) in objete or not _nazwa_w_tekscie(n, tresc))
        }
    return frozenset(zostaje)


def bez_potwierdzonych(nr: int, skad: Collection[str] | None, tresc: str = "") -> Collection[str] | None:
    """`skad` bez źródeł, które osoba potwierdziła dla tego zadania, i bez plików, które sama do niego dała. None (nie
    wiadomo skąd) zostaje."""
    if skad is None or not skad:
        return skad
    skad = frozenset(x for x in pochodzenie.bez_miejsca(skad) if not pliki_zadania.od_osoby(nr, x))
    if not skad or not (zgoda := potwierdzone(nr)):
        return skad
    return _bez(skad, zgoda, tresc)


# --- pytanie ----------------------------------------------------------------------------------------------------------
def _drogi(r: Rutyna, kto: str, narzedzie: str) -> set[str]:
    """Rodzaje działań, którymi treść tego zadania wyjdzie do ludzi bez karty. Puste: nic nie wychodzi albo i tak
    zapyta sama wysyłka."""
    from openkamil import rutyny, zakres

    drogi = set()
    if r.kanal != aplikacja.KANAL and not r.prywatna and r.zgoda_id is not None:
        drogi.add("")
    if mail := rutyny.adresy_mail(r):
        moje = {zgody.odbiorca(x) for x in zgody.wlasne(kto)}
        if any(zgody.odbiorca(x) not in moje for x in mail):
            drogi.add(zgody.MAIL)
    nazwy = {narzedzie} if narzedzie else set()
    if (z := zakres.dla_rutyny(r.id)) is not None:
        nazwy |= set(z.narzedzia)
    return drogi | {zgody.MAIL if n.startswith("poczta_") else "" for n in nazwy}


def _nienazwane(p: Praca, r: Rutyna, zrodla: Collection[str], drogi: set[str]) -> frozenset[str]:
    """Źródła, o które zapytałoby pierwsze uruchomienie. Liczą się tylko słowa, które będą liczyć się wtedy."""
    slowa, praca = slowa_osoby(r.id), {*zrodla, *({pochodzenie.OBCA} if po_cudzej_tresci(r.id) else ())}
    if KOMPUTER in zrodla and any(Nazwane(t, p.zlecajacy).szuka_pliku() for t in slowa):
        zrodla = set(zrodla) - {KOMPUTER}  # osoba wskazała plik: o inny zapytamy, gdy Kamil naprawdę go weźmie
    if p.miejsce is not None and p.miejsce.rozmowa == r.rozmowa:
        zrodla = {
            x for x in zrodla if not (x.startswith(f"{ROZMOWA}:") and pochodzenie._ta_rozmowa(p, {"kanal": x[8:]}))
        }
    return frozenset(
        x for x in zrodla if any(nienazwane({x}, slowa, p.zlecajacy, dzialanie=d, praca=praca) for d in drogi)
    )


def _karty(kto: str, r: Rutyna) -> list[szkice.WidokSzkicu]:
    """Karty z tym pytaniem o to zadanie. Baza może dać numer usuniętego zadania nowemu, stąd chwila założenia."""
    with sesja() as s:
        q = select(Szkic).where(Szkic.kto == kto, Szkic.narzedzie == NAZWA).order_by(Szkic.id.desc()).limit(100)
        karty = [szkice._widok(w) for w in s.scalars(q)]
    return [k for k in karty if (k.argumenty.get(_NUMER), k.argumenty.get(_KIEDY)) == (r.id, _chwila(r))]


def _chwila(r: Rutyna) -> str:
    return f"{r.utworzono:%Y%m%d%H%M%S%f}"


def _moje(p: Praca, nr: int) -> Rutyna | None:
    """Stałe zadanie tej osoby; właściciel w oknie aplikacji widzi wszystkie, jak na liście."""
    from openkamil import rutyny, zakres

    kto = None if zakres.osoba(p) == zakres.WLASCICIEL else p.zlecajacy
    with sesja() as s:
        if (r := rutyny._moja(s, nr, kto)) is not None:
            s.expunge(r)
        return r


def po_zapisie(
    p: Praca, nr: int, zrodla: tuple[str, ...] | None = None, wysylka: Any = None, *, podpowiedz: bool = True
) -> Dopisek:
    """Po założeniu albo zmianie zadania i po zapisie zgody na całość: pamięta, co podał Kamil, i w razie potrzeby pyta
    osobę. Wołać, gdy zgoda na całość jest już przypisana do zadania."""
    from openkamil import narzedzia
    from openkamil.zgoda_dostawcy import jest_czlowiek

    droga = str(wysylka.get("narzedzie") or "") if isinstance(wysylka, dict) else None
    zapamietaj(nr, zrodla, droga or None)
    _zapisz_cudza(p, nr)
    if not jest_czlowiek(p) or (r := _moje(p, nr)) is None:
        return Dopisek()
    zapis = _zapisane(nr)
    if not (drogi := _drogi(r, p.zlecajacy, zapis.get("droga") or "")):
        return Dopisek()
    brak = PODAJ.format(nr=nr) if podpowiedz and zapis.get("zrodla") is None else ""
    wszystkie = {*(zapis.get("zrodla") or ()), *pliki_zadania.zrodla(nr)}
    karty = _karty(p.zlecajacy, r)
    odrzucone = {
        x
        for k in karty
        if k.stan == szkice.ODRZUCONY and not k.argumenty.get(_ZASTAPIONA) and not k.zdjal_program
        for x in k.argumenty.get(_ZRODLA) or ()
    }
    nowe = _bez(_nienazwane(p, r, wszystkie, drogi), {*potwierdzone(nr), *odrzucone})
    if not nowe:
        return Dopisek(brak)
    od = datetime.now(UTC) - szkice.WAZNOSC
    czeka = next((k for k in karty if k.stan == szkice.CZEKA and k.utworzono > od), None)
    if czeka is not None and not _bez(nowe, czeka.argumenty.get(_ZRODLA) or ()):
        return Dopisek(" Karta z pytaniem, skąd to zadanie bierze treść, już czeka na osobę. Nie pytaj drugi raz.")
    en = p.en
    if czeka is not None:  # jedno pytanie o wszystko zamiast dwóch kart
        nowe, en = frozenset(_najszersze({*nowe, *(czeka.argumenty.get(_ZRODLA) or ())})), czeka.en
        if czeka.id in p.szkice and szkice.usun_czekajacy(czeka.id):
            p.szkice.remove(czeka.id)
        else:
            szkice.uzupelnij(czeka.id, {_ZASTAPIONA: True})
            szkice.wycofaj(czeka.id, p.zlecajacy, "jest nowsza karta z tym pytaniem")
    lista = sorted(nowe)
    argumenty = {
        _NUMER: nr,
        _ZRODLA: lista,
        _KIEDY: _chwila(r),
        **powtorki.znacznik(p.zlecenie, ":".join((NAZWA, str(nr), *lista)), p.aplikacja),
    }
    podglad = _podglad(r.nazwa, lista)
    sz = szkice.zapisz(p.gdzie, p.zlecajacy, NAZWA, argumenty, podglad, p.miejsce, en=en)
    narzedzia._na_karte(p, narzedzia._po_nazwie(NAZWA), sz, "", podglad)
    skad = po_ludzku(lista)
    return Dopisek(
        f"{brak} Pod Twoją odpowiedzią stoi karta: osoba potwierdza na niej, że to zadanie bierze treść {skad}. Sam o to "
        "nie pytaj i na nią nie czekaj; zadanie jest już założone. Bez potwierdzenia zapytam przy pierwszej wysyłce.",
        f" Potwierdź jeszcze na karcie pod spodem, że mogę brać do tego treść {skad}.",
    )


def _nazwane(zrodlo: str, en: bool) -> str:
    if zrodlo.startswith(f"{KOMPUTER}:"):
        s = zrodlo.split(":", 1)[1]
        wzor = _FOLDER if s.endswith("/") else _PLIK
        return wzor[en].format(sciezki.nazwa(s))
    if zrodlo.startswith(f"{ROZMOWA}:"):
        return _ROZMOWA_Z[en].format(zrodlo.split(":", 1)[1])
    return pochodzenie.po_ludzku({zrodlo}, en)


_PLIK = ("z pliku „{}” na komputerze", "from the file “{}” on the computer")
_FOLDER = ("z folderu „{}” na komputerze", "from the folder “{}” on the computer")
_ROZMOWA_Z = ("z rozmowy „{}”", "from the conversation “{}”")
_I = (" i ", " and ")


def po_ludzku(zrodla: Collection[str]) -> str:
    """„z poczty i z pliku „klienci.xlsx” na komputerze”, w obu językach."""
    pl, en = (list(dict.fromkeys(_nazwane(x, e) for x in zrodla)) for e in (False, True))
    return z_przekladem(*(_I[e].join([", ".join(x[:-1]), x[-1]]) if x[1:] else x[0] for e, x in enumerate((pl, en))))


def _podglad(nazwa: str, zrodla: Collection[str]) -> Podglad:
    return Podglad(
        dwa("Skąd „{}” weźmie treść?", nazwa),
        dwa("To zadanie weźmie treść {} i użyje jej w tym, co wysyła.", po_ludzku(zrodla)),
    )


def _wykonaj(p: Praca, a: dict) -> str:
    """Osoba się zgodziła: kliknięciem albo słowami po tym zdaniu. Zapisujemy dokładnie to, co było na karcie."""
    from openkamil import zakres

    nr, zrodla = int(a[_NUMER]), [str(x) for x in a[_ZRODLA]]
    r = _moje(p, nr)
    if r is None or _chwila(r) != a.get(_KIEDY):
        raise BladPamieci(dwa("Tego zadania już nie ma, więc nic nie zapisuję."))
    skad = po_ludzku(zrodla)
    zespol = f"{p.miejsce.kanal}:{p.miejsce.zespol}" if p.miejsce is not None else None
    d = zgody.Dzialanie(p.zlecajacy, zakres.INNE, (_odbiorca(nr),), rutyna=nr, narzedzie=NAZWA, zespol=zespol)
    klasy = [f"{zgody.ZRODLO}{x}" for x in zrodla]
    zgody.udziel(d, zgody.Przycisk(p.zlecajacy), klasy=klasy, opis=f"treść {skad} w tym, co wysyła to zadanie"[:300])
    return dwa("Zapisane. To zadanie będzie brać treść {} bez pytania.", skad)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            NAZWA,
            "Zgoda osoby na źródła treści jednego stałego zadania. Kartę tworzy tylko OpenKamil.",
            {
                _NUMER: ("integer", True, "numer stałego zadania"),
                _ZRODLA: ({"type": "array", "items": {"type": "string"}}, True, "źródła z karty"),
            },
            _wykonaj,
            w_katalogu=True,
            podglad=lambda p, a: _podglad(str(a[_NUMER]), a[_ZRODLA]),
            skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
            wraca=False,
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]
