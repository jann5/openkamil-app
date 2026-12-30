"""W którym miejscu działa zgoda na całe zadanie: folder, notatnik, kalendarz, strona albo baza w aplikacji.

Odbiorców (kanał, adres, osoba, strona w internecie) pilnuje zakres.py. Tu są działania, które do nikogo nie idą, tylko
coś gdzieś zmieniają. Miejsce zapisujemy tak, jak nazywa je samo narzędzie (pełna ścieżka, nazwa kalendarza, numer
strony), i przed każdym działaniem porównujemy je z tym, co naprawdę ma się zmienić. Kod sprawdza trzy rzeczy:

- nazwę miejsca napisał człowiek,
- to miejsce istnieje i tak się nazywa (folder „sklep stary” to nie „sklep”),
- gdy z wywołania nie widać miejsca, działanie czeka na karcie.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import dysk, pamiec_tekst, sciezki, wlasne_slowa, zakres_miejsca
from openkamil.jezyk_okna import dwa
from openkamil.karta_zbiorcza import KLUCZ
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.zakres import Zakres

GDZIE, WSZEDZIE = "gdzie:", "*"
DYSK = "dysk_zmien"
MAX_MIEJSC = 20
_SLOWO_WSZEDZIE = {"*", "wszędzie", "wszedzie", "everywhere"}
_TEZ_TAK_NAZYWANE = {"pulpit": "Biurko"}
_CEL = re.compile(r"target|dest|(?<![a-ząćęłńóśźż])cel(?![a-ząćęłńóśźż])|parent", re.I)

# Jedno działanie to kilka warunków (np. przeniesienie: skąd i dokąd), a każdy to nazwy, z których wystarczy jedna.
Warunki = list[tuple[str, ...]]


def _z_dysku(a: dict) -> Warunki:
    pola = {"przenies": ("plik", "cel"), "usun": ("plik",)}
    zmiany = a["zmiany"] if "zmiany" in a else [a]
    return [(str(z.get(k) or ""),) for z in zmiany for k in pola.get(str(z.get("akcja")), ("cel",))]


def _z_notatki(a: dict) -> Warunki:
    return [(str(a.get("_sciezka") or ""),)]


def _z_kalendarza(a: dict) -> Warunki:
    """Kalendarz, w którym wydarzenie jest, i ten, do którego ma trafić."""
    wynik: Warunki = []
    for x in [w["argumenty"] for w in a[KLUCZ]] if KLUCZ in a else [a]:
        nowy = x.get("kalendarz") or x.get("_domyslny")
        nazwy = {str(k) for k in ((x.get("_bylo") or {}).get("kalendarz"), nowy) if k}
        wynik += [(n,) for n in sorted(nazwy)] or [("",)]
    return wynik


def _z_pol(a: dict) -> Warunki:
    """Aplikacje nazywają pola po swojemu, więc miejsca rozpoznaje to samo, co przy zgodzie kliknięte na karcie."""
    wynik: Warunki = []
    for r in zakres_miejsca._rekordy(a):
        konto = [v for k, (rola, v) in r.items() if rola == "konto" or k.endswith(".usluga")]
        reszta = {k: v for k, (rola, v) in r.items() if rola in ("miejsce", "element")}
        dokad = [v for k, v in reszta.items() if _CEL.search(k.rpartition(".")[2])]
        wynik += [(*konto, *(x,)) for v in dokad for x in v.split("|")] or [(*konto, *reszta.values())]
    return wynik


# Narzędzia, które zmieniają coś w miejscu, i jak je odczytać z wywołania. Podłączona aplikacja (`schemat_wejscia`) to
# jedno miejsce sama w sobie, więc tam `gdzie` jest do wyboru.
CZYTA: dict[str, Callable[[dict], Warunki]] = {
    DYSK: _z_dysku,
    "obsidian_zapisz": _z_notatki,
    "obsidian_dopisz": _z_notatki,
    "mac_kalendarz_zmien": _z_kalendarza,
    "wiedza_zmien": _z_pol,
}


def _z_wywolania(n: Narzedzie) -> Callable[[dict], Warunki] | None:
    return CZYTA.get(n.nazwa) or (_z_pol if n.schemat_wejscia is not None else None)


def _na_dysku(g: str) -> bool:
    return sciezki.pelna(g)


def _dla(n: Narzedzie, gdzie: Iterable[str]) -> list[str]:
    return [g for g in gdzie if g == WSZEDZIE or _na_dysku(g) == (n.nazwa == DYSK)]


def _jest_w(n: Narzedzie, co: str, g: str) -> bool:
    co, g = dysk._klucz(" ".join(co.split())), dysk._klucz(g)
    if n.nazwa == DYSK or n.nazwa.startswith("obsidian_"):
        return co.startswith(g.rstrip("/") + "/") or g in (co, co.removesuffix(".md"))
    return co == g


def _sciezka_w(t: str) -> str:
    """Ścieżka folderu wpisana w opis: zgody zapisane, zanim miejsce miało swoje pole."""
    m = re.search(r"(?:^|(?<=[\s:„\"(]))~?/.*", t)
    if m is None and sciezki.windows():
        m = re.search(r"(?:^|(?<=[\s:„\"(]))(?:~\\|[A-Za-z]:[\\/]|\\\\).*", t)
    if m is None:
        return ""
    s = str(Path(m[0].strip(" „”\"')").rstrip("/")).expanduser())
    # Folder udostępniony na serwerze pathlib oddaje z ukośnikiem na końcu, jak dysk. Dysk ma go zachować.
    return s.rstrip("\\") if s.startswith("\\\\") and sciezki.windows() else s


def zapisane(z: Zakres) -> tuple[str, ...]:
    """Miejsca z tej zgody. Dawna zgoda na pliki trzyma folder w opisie: liczy się tak samo."""
    if z.gdzie or z.narzedzia != {DYSK}:
        return z.gdzie
    return tuple(x for t in (z.grupa, z.zrodlo) if (x := _sciezka_w(t)))


def poza(n: Narzedzie, z: Zakres, a: dict) -> str:
    """Czemu działanie nie jest w miejscu z tej zgody. Pusty tekst: jest albo zgoda żadnego miejsca nie nazywa."""
    czytaj, gdzie = _z_wywolania(n), zapisane(z)
    if czytaj is None or not gdzie or WSZEDZIE in gdzie:
        return ""
    tu = _dla(n, gdzie)
    for nazwy in czytaj(a):
        if not any(nazwy):
            return f"z tego wywołania nie widać, gdzie to jest, a zgoda działa tylko w: {opis(gdzie)}"
        if not any(_jest_w(n, x, g) for x in nazwy if x for g in tu):
            co = dysk.po_ludzku(Path(nazwy[0])) if _na_dysku(nazwy[0]) else nazwy[-1]
            return f"„{co}” jest poza miejscem z tej zgody ({opis(gdzie)})"
    return ""


def opis(gdzie: Iterable[str]) -> str:
    gdzie = list(gdzie)
    if WSZEDZIE in gdzie:
        return dwa("wszędzie")
    return dwa("tylko tutaj: {}", ", ".join(dysk.po_ludzku(Path(g)) if _na_dysku(g) else g for g in gdzie))


# --- zapisanie --------------------------------------------------------------------------------------------------------
def _slowa(t: str) -> list[str]:
    return pamiec_tekst.rdzenie(t.replace("_", " ").replace("-", " "), ze_stop=True)


def _tak_sie_nazywa(nazwa: str, *nazwy: str) -> bool:
    n = _slowa(_TEZ_TAK_NAZYWANE.get(nazwa.casefold(), nazwa))
    return any(n == _slowa(x) for x in nazwy)


def _sprawdz(p: Praca, nazwa: str, id_: str, slowa: Iterable[str] | None = None) -> str:
    """Miejsce tak, jak nazywa je narzędzie. Błąd mówi, co poprawić: samo słowo modelu tu nie wystarcza."""
    slowa = p.slowa if slowa is None else slowa
    if nazwa.casefold() in _SLOWO_WSZEDZIE:
        return WSZEDZIE
    if not any(pamiec_tekst.zawiera_nazwe(pamiec_tekst.rdzenie(wlasne_slowa.wlasne(t)), nazwa) for t in slowa):
        raise BladPamieci(
            f"gdzie: osoba nie napisała „{nazwa}”. W polu nazwa podaj samą nazwę miejsca z jej wiadomości. Gdy żadnego "
            "nie nazwała, zapytaj ją raz, którego to dotyczy"
        )
    if sciezki.pelna(id_) or id_.startswith("~"):
        f = dysk.sciezka(str(Path(id_).expanduser()))
        if not _tak_sie_nazywa(nazwa, f.name, str(dysk.po_ludzku(f)).rpartition(" › ")[2]):
            raise BladPamieci(f"gdzie: {f} to folder „{f.name}”, a nie „{nazwa}”. Podaj ścieżkę tego, o którym pisze")
        return str(f)
    if _tak_sie_nazywa(nazwa, id_, id_.removesuffix(".md").rpartition("/")[2]):
        return id_.strip("/")
    if p.widziane is not None and p.widziane.jest(id_, nazwa):
        return id_
    raise BladPamieci(f"gdzie: nie widzę, że {id_} to „{nazwa}”. Odczytaj najpierw to miejsce i podaj numer stamtąd")


def ustal(
    p: Praca, narzedzia_: list[Narzedzie], podane: list[Any], grupa: str, zrodlo: str
) -> tuple[tuple[str, ...], str, str]:
    """(miejsca do zapisania, grupa, źródło). Folder wpisany w opis ludzi trafia na swoje miejsce."""
    maja = [n for n in narzedzia_ if _z_wywolania(n) is not None]
    if not podane and len(maja) == len(narzedzia_) and any(n.nazwa == DYSK for n in maja):
        podane = [x for t in (grupa, zrodlo) if (x := _sciezka_w(t))]
        grupa, zrodlo = ("" if _sciezka_w(t) else t for t in (grupa, zrodlo))
    if podane and not maja:
        raise BladPamieci(
            "gdzie: to pole jest na folder, kalendarz albo stronę w aplikacji. Kanał i adres podaj w komu"
        )
    from openkamil import zakres

    znane = {g for z in zakres.zakresy(p) for g in z.gdzie}  # zmiana tej samej zgody: miejsce już raz sprawdzone
    gdzie: dict[str, None] = {}
    for x in podane:
        d = x if isinstance(x, dict) else {"id": x}
        id_ = " ".join(str(d.get("id") or d.get("nazwa") or "").split())
        nazwa = " ".join(str(d.get("nazwa") or Path(id_).name or id_).split())
        if id_:
            gdzie[id_ if id_ in znane else _sprawdz(p, nazwa, id_)] = None
    if WSZEDZIE in gdzie:
        gdzie = {WSZEDZIE: None}
    if len(gdzie) > MAX_MIEJSC:
        raise BladPamieci(
            f"gdzie: najwyżej {MAX_MIEJSC} miejsc w jednej zgodzie; wskaż folder nadrzędny albo zapisz drugą"
        )
    if bez := [n.nazwa for n in maja if n.nazwa in CZYTA and not _dla(n, gdzie)]:
        raise BladPamieci(
            f"gdzie: napisz, w którym miejscu ma działać {', '.join(bez)}: nazwa z wiadomości osoby i id (pełna ścieżka "
            "folderu, nazwa kalendarza, numer strony albo „notion”). „wszędzie” tylko wtedy, gdy osoba nie ograniczyła "
            "tego do żadnego miejsca"
        )
    return tuple(gdzie), grupa, zrodlo


def w_srodku(z: Zakres, gdzie: Iterable[str]) -> bool:
    """Czy zgoda działa we wszystkich tych miejscach. Bez miejsc po obu stronach: tak."""
    stare, nowe = {dysk._klucz(x) for x in z.gdzie}, {dysk._klucz(x) for x in gdzie}
    return dysk._klucz(WSZEDZIE) in stare or (nowe <= stare if stare else not nowe or WSZEDZIE in set(gdzie))


def osobno(z: Zakres, odbiorcy: Iterable[str], gdzie: Iterable[str], lista: bool) -> bool:
    """Czy nowa zgoda dotyczy innych miejsc niż `z`, więc obie działają obok siebie („na biuro też”). Lista ludzi albo
    „wszędzie” po którejś stronie: nowa zastępuje starą, jak zmiana zakresu."""
    stare, nowe = {*z.odbiorcy, *zapisane(z)}, {*odbiorcy, *gdzie}
    if lista or not stare or not nowe or WSZEDZIE in stare | nowe or z.z_karty:
        return False
    if (z.grupa or z.zrodlo) and not (zapisane(z) and not z.gdzie):
        return False
    return not {dysk._klucz(x) for x in stare} & {dysk._klucz(x) for x in nowe}
