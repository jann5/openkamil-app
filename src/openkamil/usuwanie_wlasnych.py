"""„Usuń to, co zrobiłeś”: aplikacje, strony, pliki, zadania i listy Kamila jednym narzędziem, także kilka naraz.

Każda z tych rzeczy ma swoje miejsce i swój kosz (projekty/wersje.py, pliki_usuniete.py, rutyny/kopie.py, listy.py). Tu są
razem, bo człowiek mówi o nich jednym zdaniem. Wszystko wraca przez `DNI` dni. Czy zapytać, mówi `zgody.ocen`: rzecz
nazwana w zleceniu znika od razu, a karta to zwykła lista bez kodu. Wykonanie idzie tylko po znakach zapisanych przez
podgląd, więc usuwa dokładnie to, co człowiek widział, i niczego nie szuka drugi raz.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import cofanie, listy, pliki_oddane, pliki_usuniete, pliki_zlecen, rutyny, seria, szablony, zgody
from openkamil.config import ustawienia
from openkamil.dwa_teksty import BladDzialania
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz, wersja, wynik_po_angielsku, z_bledu, z_przekladem
from openkamil.karta_zbiorcza import Czesciowo
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.projekty import nazwane_wpisy
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

log = logging.getLogger(__name__)
DNI, NA_LISCIE, NA_KARCIE, NARAZ = cofanie.DNI, 40, 30, 50
APLIKACJA, PLIK, ZADANIE, LISTA = "aplikacja", "plik", "zadanie", "lista"
_PO_ANGIELSKU = {APLIKACJA: "app", PLIK: "file", ZADANIE: "task", LISTA: "list"}
_DZIAL = {APLIKACJA: "Aplikacje i strony", PLIK: "Pliki", ZADANIE: "Zadania i przypomnienia", LISTA: "Listy"}
_RODZAJ = (
    (
        APLIKACJA,
        re.compile(r"aplikacj\w*|apk\w*|stron\w*|projekt\w*|program\w*|apps?|sites?|pages?|websites?|projects?"),
    ),
    (PLIK, re.compile(r"plik\w*|dokument\w*|arkusz\w*|files?|documents?|sheets?")),
    (ZADANIE, re.compile(r"(?:stale )?(?:zadani\w*|przypomnieni\w*|rutyn\w*)|tasks?|reminders?|routines?")),
    (LISTA, re.compile(r"list(?:a|e|y)?|lists?")),
)
_NUMER = re.compile(r"(?:nr|numer|no|number|#)?\s*(\d{1,9})")
_SEKUNDY_JEDNEGO_USUNIECIA = 120  # wersje tego samego pliku usunięte razem wracają razem


@dataclass(frozen=True)
class Rzecz:
    rodzaj: str
    nazwa: str
    znaki: tuple[str, ...]  # po czym poznaje ją jej miejsce: id aplikacji, klucze plików, numer zadania, numer listy
    kiedy: float  # zrobiona, a wśród usuniętych: usunięta
    inne: tuple[str, ...] = ()  # jak jeszcze można ją nazwać
    szczegol: Dwujezyczny | str = ""
    cudza: bool = False
    nie_wolno: str = ""
    tutaj: bool = True  # z tej rozmowy; ta sama nazwa w innej rozmowie to inna rzecz

    @property
    def nazwy(self) -> tuple[str, ...]:
        return tuple(k for x in (self.nazwa, *self.inne) if (k := seria.klucz(x)))

    @property
    def z_data(self) -> str:
        return f"{self.rodzaj} {self.nazwa} ({_kiedy(self.kiedy)})"

    def opis(self, en: bool = False) -> str:
        """„aplikacja „Kawa””: tak, jak o niej mówi człowiek."""
        nr = f" {self.znaki[0]}" if self.rodzaj == ZADANIE else ""
        co = f"{_PO_ANGIELSKU[self.rodzaj]}{nr} “{self.nazwa}”" if en else f"{self.rodzaj}{nr} „{self.nazwa}”"
        dalej = str(wersja(self.szczegol, en))
        return f"{co} ({dalej})" if dalej else co

    def w_obu(self) -> Dwujezyczny:
        return z_przekladem(self.opis(), self.opis(True))

    def do_zapisu(self, kto: str | None) -> dict[str, Any]:
        return {
            "rodzaj": self.rodzaj,
            "nazwa": self.nazwa,
            "znaki": list(self.znaki),
            "opis": self.opis(),
            "opis_en": self.opis(True),
            "kto": kto,
        }


def _kiedy(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else ""


def _wlasciciel(p: Praca) -> bool:
    return not p.od_innej and (p.gdzie.osoba == WLASCICIEL or zgody._jest_wlascicielem(p.zlecajacy or ""))


# --- co Kamil zrobił --------------------------------------------------------------------------------------------------
def _aplikacje(p: Praca, usuniete: bool) -> list[Rzecz]:
    from openkamil.projekty import narzedzia_projektow as np
    from openkamil.projekty import narzedzia_wersji as nw
    from openkamil.projekty import wersje

    znalezione = []
    for x in np._dostepne(p, usuniete=usuniete):
        if usuniete:
            if wersje.istnieje(x) or not (kopie := wersje.lista_kopii(x)):
                continue
            kiedy = float(kopie[0].get("czas") or 0)
            tytul = nw.tytul_z_kopii(x) or x.nazwa
        else:
            kiedy, tytul = x.od or (x.sciezka.stat().st_mtime if x.sciezka.exists() else 0), nw._tytul(x)
        wpisy = {} if usuniete else {z.nazwa: n for z, n in nw.zbiory(x).items() if n}
        ile = ", ".join(f"{k}: {n}" for k, n in wpisy.items())
        znalezione.append(
            Rzecz(
                APLIKACJA,
                tytul,
                (x.id,),
                float(kiedy),
                (x.nazwa,),
                z_przekladem(f"wpisy ludzi: {ile}", f"entries from people: {ile}") if ile else "",
                not np.wlasny(p, x),
                ""
                if np._wolno_zmieniac(p, x)
                else dwa("to aplikacja całego zespołu, więc usuwa się ją na jego kanale"),
            )
        )
    return znalezione


@dataclass
class _Wersja:
    """Jeden plik na dysku albo w usuniętych, zanim wersje o tej samej nazwie z jednej rozmowy staną się jedną rzeczą."""

    nazwa: str
    znak: str
    rozmowa: tuple[str, ...]
    kiedy: float
    tutaj: bool
    cudza: bool


def _pliki(p: Praca) -> list[Rzecz]:
    ja, wersje = pliki_oddane._kto(p) if p.zlecajacy else "", []
    if _w_moim_oknie(p):
        rozmowy = {f.sciezka: r for r, pliki in pliki_oddane.z_komunikatorow(niewyslane=True).items() for f in pliki}
        tutejsze = {f.sciezka for f in pliki_oddane._tej_rozmowy(p)}
        for o in pliki_zlecen.wszystkie():
            if o["od"] != "kamil":
                continue
            s = ustawienia().katalog_danych / o["klucz"]
            wersje.append(
                _Wersja(
                    o["nazwa"],
                    o["klucz"],
                    ("tutaj",) if s in tutejsze else rozmowy.get(s, (s.parent.name,)),
                    o["zmieniono"],
                    s in tutejsze,
                    False,
                )
            )
    else:
        tutejsze = {f.sciezka: f for f in pliki_oddane._tej_rozmowy(p) if f.od_kamila}
        widoczne = [(f, ("tutaj",)) for f in tutejsze.values()]
        if p.gdzie.prywatna and p.miejsce is not None:  # to, co dostała w innych rozmowach, widzi tylko sama
            widoczne += [
                (f, r)
                for r, pliki in pliki_oddane.z_komunikatorow(niewyslane=True).items()
                if r[:2] == (p.miejsce.kanal, p.miejsce.zespol)
                for f in pliki
                if f.dla == ja and f.sciezka not in tutejsze
            ]
        for f, r in widoczne:
            if klucz := pliki_zlecen.klucz(f.sciezka):
                obca = bool(p.od_innej) or bool(f.dla and f.dla != ja and not _wlasciciel(p))
                wersje.append(_Wersja(f.sciezka.name, klucz, r, f.kiedy.timestamp(), r == ("tutaj",), obca))
    return _razem(wersje, lambda w: (w.nazwa.casefold(), w.rozmowa))


def _w_moim_oknie(p: Praca) -> bool:
    """Właściciel w rozmowie sam na sam z Kamilem: to jego komputer, więc widzi pliki ze wszystkich rozmów."""
    return p.gdzie.osoba == WLASCICIEL and p.gdzie.prywatna


def _usuniete_pliki(p: Praca) -> list[Rzecz]:
    ja, wersje, m = pliki_oddane._kto(p) if p.zlecajacy else "", [], p.miejsce
    for u in pliki_usuniete._wszystkie():
        if not u.klucz.startswith(f"{pliki_zlecen.KORZEN_WYNIKOW}/"):
            continue  # plik dołączony przez człowieka przywraca się na ekranie Pliki
        folder = (ustawienia().katalog_danych / u.klucz).parent
        d = pliki_oddane._wczytaj(folder / pliki_oddane.FOLDER / pliki_oddane.ZAPIS)
        rozmowa = tuple(str(d.get(k) or "") for k in ("kanal", "zespol", "rozmowa", "watek")) if d else (folder.name,)
        if not _w_moim_oknie(p):
            if m is None or rozmowa[:2] != (m.kanal, m.zespol):
                continue
            moj, tu = d.get("kto") == ja, rozmowa == (m.kanal, m.zespol, m.rozmowa, m.watek)
            if not (tu and (moj or u.plik.name in d.get("pliki", ())) or (moj and p.gdzie.prywatna)):
                continue
        wersje.append(_Wersja(u.plik.name, u.id, rozmowa, u.kiedy, True, False))

    def razem(w: _Wersja) -> tuple:
        pierwsza = max(x.kiedy for x in wersje if (x.nazwa, x.rozmowa) == (w.nazwa, w.rozmowa))
        return w.nazwa.casefold(), w.rozmowa, w.kiedy < pierwsza - _SEKUNDY_JEDNEGO_USUNIECIA and w.znak

    return _razem(wersje, razem)


def _razem(wersje: Sequence[_Wersja], po_czym: Callable[[_Wersja], tuple]) -> list[Rzecz]:
    grupy: dict[tuple, list[_Wersja]] = {}
    for w in sorted(wersje, key=lambda w: w.kiedy, reverse=True):
        grupy.setdefault(po_czym(w), []).append(w)
    return [
        Rzecz(
            PLIK,
            g[0].nazwa,
            tuple(w.znak for w in g),
            g[0].kiedy,
            (Path(g[0].nazwa).stem,),
            z_przekladem(f"wersji: {len(g)}", f"versions: {len(g)}") if len(g) > 1 else "",
            any(w.cudza for w in g),
            tutaj=g[0].tutaj,
        )
        for g in grupy.values()
    ]


def _czyje_zadania(p: Praca) -> str | None:
    """Tak samo jak w `rutyna_zmien`: osoby z komunikatora albo wszystkie, gdy właściciel pisze w oknie aplikacji."""
    from openkamil.rutyny import narzedzia_rutyn

    return narzedzia_rutyn._kto(p)


def _zadania(p: Praca) -> list[Rzecz]:
    from sqlalchemy import select

    from openkamil.db import sesja
    from openkamil.db.modele import Rutyna

    if p.miejsce is None and p.aplikacja is None:
        return []
    with sesja() as s:
        zalozone = dict(s.execute(select(Rutyna.id, Rutyna.utworzono)).all())
    return [
        Rzecz(
            ZADANIE,
            w["nazwa"],
            (str(w["id"]),),
            zgody._utc(zalozone[w["id"]]).timestamp(),
            (f"nr {w['id']}", str(w["id"])),
            z_przekladem(w["kiedy"] or "", wynik_po_angielsku(w["kiedy"] or "")),
            bool(p.od_innej),
        )
        for w in rutyny.lista(_czyje_zadania(p))
        if w["id"] in zalozone and not w["zrobione"]
    ]


def _usuniete_zadania(p: Praca) -> list[Rzecz]:
    from openkamil.rutyny import kopie

    if p.miejsce is None and p.aplikacja is None:
        return []
    return [
        Rzecz(ZADANIE, w["nazwa"], (str(w["id"]), znak), kiedy, (f"nr {w['id']}", str(w["id"])))
        for znak, w, kiedy in kopie.usuniete(_czyje_zadania(p))
    ]


def _listy(p: Praca, usuniete: bool) -> list[Rzecz]:
    from sqlalchemy import select

    from openkamil.db import sesja
    from openkamil.db.modele import Lista

    widoki = listy.moje(p.gdzie, p.miejsce, usuniete=usuniete)
    with sesja() as s:
        q = select(Lista.id, Lista.utworzono, Lista.usunieta, Lista.autor).where(Lista.id.in_([w.id for w in widoki]))
        dane = {i: (utw, usun, autor) for i, utw, usun, autor in s.execute(q)}
    return [
        Rzecz(
            LISTA,
            w.nazwa,
            (str(w.id),),
            zgody._utc(dane[w.id][1] if usuniete else dane[w.id][0]).timestamp(),
            szczegol=z_przekladem(f"wierszy: {w.wierszy}", f"rows: {w.wierszy}"),
            cudza=bool(p.od_innej) or bool(dane[w.id][2] and dane[w.id][2] != p.gdzie.osoba and not _wlasciciel(p)),
        )
        for w in widoki
        if w.id in dane
    ]


def zrobione(p: Praca, *, usuniete: bool = False) -> list[Rzecz]:
    """Wszystko, co Kamil zrobił dla tej osoby i co widać w tej rozmowie, od najnowszego."""
    zrodla: tuple[Callable[[], list[Rzecz]], ...] = (
        lambda: _aplikacje(p, usuniete),
        lambda: _usuniete_pliki(p) if usuniete else _pliki(p),
        lambda: _usuniete_zadania(p) if usuniete else _zadania(p),
        lambda: _listy(p, usuniete),
    )
    return sorted((x for z in zrodla for x in z()), key=lambda x: x.kiedy, reverse=True)


# --- o którą rzecz chodzi ---------------------------------------------------------------------------------------------
def _bez_rodzaju(t: str) -> tuple[str, str]:
    """„plik raport.xlsx” → („plik”, „raport.xlsx”)."""
    for rodzaj, wzor in _RODZAJ:
        if (m := wzor.match(t)) and (reszta := t[m.end() :]) and reszta[0] in " :":
            return rodzaj, reszta.strip(" :")
    return "", t


def _pasuja(co: str, rzeczy: Sequence[Rzecz]) -> list[Rzecz]:
    t = seria.klucz(co.strip().strip("„”“\"'"))
    if dokladnie := [x for x in rzeczy if t == seria.klucz(x.z_data)]:
        return dokladnie
    rodzaj, reszta = _bez_rodzaju(t)
    reszta = reszta.strip("„”“\"' ")
    for tekst, w in ((t, rzeczy), (reszta, [x for x in rzeczy if x.rodzaj == rodzaj] if rodzaj else rzeczy)):
        if ma := [x for x in w if tekst in x.nazwy]:
            return ma
    w = [x for x in rzeczy if not rodzaj or x.rodzaj == rodzaj]
    if m := _NUMER.fullmatch(reszta):
        return [x for x in w if x.rodzaj == ZADANIE and x.znaki[0] == m[1]]
    return [x for x in w if len(reszta) > 2 and any(reszta in n for n in x.nazwy)]


def _wybierz(co: str, rzeczy: Sequence[Rzecz], *, najnowsza: bool = False) -> tuple[Rzecz | None, Dwujezyczny]:
    """(rzecz, "") albo (None, dlaczego nie)."""
    ma = _pasuja(co, rzeczy)
    if len(ma) > 1 and len(tu := [x for x in ma if x.tutaj]) == 1:
        ma = tu
    if len(ma) == 1 or (ma and najnowsza and len({(x.rodzaj, x.nazwy[:1]) for x in ma}) == 1):
        return ma[0], polacz()
    if ma:
        return None, polacz(dwa("pasuje kilka:"), " ", "; ".join(x.z_data for x in ma[:8]))
    return None, dwa("nie ma takiej rzeczy")


def _lista_nazw(a: dict) -> list[str]:
    co = list(dict.fromkeys(str(x).strip() for x in a.get("co") or [] if str(x).strip()))
    if len(co) > NARAZ:
        raise BladPamieci(f"co: najwyżej {NARAZ} rzeczy naraz")
    return co


def _wybrane(a: dict, rzeczy: Sequence[Rzecz], *, najnowsza: bool = False) -> tuple[list[Rzecz], list[list[str]]]:
    """(rzeczy, [nazwa, dlaczego nie]). Jedna nietrafiona nazwa nie zatrzymuje reszty."""
    ma, bez = {}, []
    for co in _lista_nazw(a):
        x, czemu = _wybierz(co, rzeczy, najnowsza=najnowsza)
        if x is None:
            bez.append([f"„{co}”", str(czemu), f"“{co}”", czemu.en])
        elif x.nie_wolno:
            bez.append([x.opis(), str(x.nie_wolno), x.opis(True), wersja(x.nie_wolno, True)])
        else:
            ma[x.rodzaj, x.znaki] = x
    return list(ma.values()), bez


def _nie_ma_czego(bez: list[list[str]], rzeczy: Sequence[Rzecz], co_nie: str) -> BladPamieci:
    dlaczego = "; ".join(f"{b[0]}: {b[1]}" for b in bez)
    sa = "; ".join(x.z_data for x in rzeczy[:NA_LISCIE])
    return BladPamieci(f"{co_nie}. {dlaczego}." + (f" Do wyboru (podaj dokładnie tak): {sa}" if sa else ""))


# --- karta i zgoda ----------------------------------------------------------------------------------------------------
def _przygotuj(p: Praca, a: dict) -> tuple[list[Rzecz], list[Rzecz]]:
    """(wybrane, wszystkie); zapisuje w `a` znaki, po których pójdzie wykonanie."""
    wszystkie = zrobione(p)
    ma, bez = _wybrane(a, wszystkie)
    if not ma:
        raise _nie_ma_czego(bez, wszystkie, "nic nie usunięto")
    kto = _czyje_zadania(p)
    a["_rzeczy"], a["_bez"] = [x.do_zapisu(kto) for x in ma], bez
    return ma, wszystkie


def _podglad(p: Praca, a: dict) -> Podglad:
    ma, _ = _przygotuj(p, a)
    if len(ma) == 1:
        tytul = polacz(z_przekladem("Usunąć: ", "Delete: "), ma[0].w_obu())
    else:
        tytul = z_przekladem(f"Usunąć to, co zrobił Kamil: {len(ma)}", f"Delete what Kamil made: {len(ma)}")
    wiersze = [polacz("- ", x.w_obu()) for x in ma[:NA_KARCIE]]
    if len(ma) > NA_KARCIE:
        wiersze.append(z_przekladem(f"- i jeszcze {len(ma) - NA_KARCIE}", f"- and {len(ma) - NA_KARCIE} more"))
    wroci = z_przekladem(f"Przez {DNI} dni da się to przywrócić.", f"You can restore this for {DNI} days.")
    return Podglad(tytul, polacz(*wiersze, "", wroci, sep="\n"), dla_modelu=_o_nietrafionych(a["_bez"]))


def _o_nietrafionych(bez: list[list[str]]) -> str:
    return "Tego nie ma na karcie: " + "; ".join(f"{b[0]}: {b[1]}" for b in bez) + "." if bez else ""


def _skutek(p: Praca, a: dict) -> zgody.Skutek:
    if _bez_karty(a):
        return zgody.BEZ_RYZYKA
    ma, wszystkie = _przygotuj(p, a)
    if any(x.cudza for x in ma):
        return zgody.usuwa(czyje=zgody.CUDZE)
    rodzaje = {x.rodzaj for x in ma}
    obok = [x for x in wszystkie if x.rodzaj in rodzaje]
    wybrane = {(x.rodzaj, x.znaki) for x in ma}
    nazwy = nazwane_wpisy.nazwy(
        nazwane_wpisy.slowa_osoby(p),
        [
            (f"r{i}", {"nazwa": " ".join(dict.fromkeys((x.nazwa, *x.inne[:1]))), "czas": _kiedy(x.kiedy)})
            for i, x in enumerate(obok)
        ],
        {f"r{i}" for i, x in enumerate(obok) if (x.rodzaj, x.znaki) in wybrane},
        czas_osobno=True,
        rzeczy=True,
    )
    return zgody.usuwa(nazwy) if nazwy else zgody.usuwa()


def _bez_karty(a: dict) -> bool:
    return bool(a.get("przywroc")) or not _lista_nazw(a)


# --- usunięcie --------------------------------------------------------------------------------------------------------
def _usun_aplikacje(p: Praca, r: dict) -> str:
    from openkamil.projekty import bramka, rejestr, wersje

    x = rejestr.po_id(r["znaki"][0])
    if x is None or not wersje.istnieje(x):
        raise BladPamieci(dwa("już jej nie ma"))
    wersje.usun_wszystko(x)
    bramka.zapomnij_bledy(x.id)
    return ""


def _usun_plik(p: Praca, r: dict) -> str:
    zniknely, bledy = 0, []
    for klucz in r["znaki"]:
        try:
            pliki_usuniete.usun(klucz)
            zniknely += 1
        except pliki_zlecen.BladPliku as e:
            bledy.append(e.komunikat)
    if bledy and not zniknely:
        raise BladPamieci(bledy[0].rstrip("."))
    return f" Nie wszystkie wersje pliku „{r['nazwa']}” zniknęły: {bledy[0]}" if bledy else ""


def _usun_zadanie(p: Praca, r: dict) -> str:
    from openkamil.rutyny import narzedzia_rutyn

    id_ = int(r["znaki"][0])
    if (w := rutyny.jedna(id_)) is None:
        raise BladPamieci(dwa("już go nie ma"))
    wroci, dopisek = narzedzia_rutyn.usun_z_kopia(p, w, r.get("kto"))
    r["bez_powrotu"] = not wroci
    return dopisek


def _usun_liste(p: Praca, r: dict) -> str:
    from openkamil.listy_narzedzia import _tablica

    w = next((w for w in listy.moje(p.gdzie, p.miejsce) if str(w.id) == r["znaki"][0]), None)
    if w is None:
        raise BladPamieci(dwa("już jej nie ma"))
    szablony.chron(p, w)
    listy.usun(p.gdzie, w)
    return _tablica(w.id)


_USUN = {APLIKACJA: _usun_aplikacje, PLIK: _usun_plik, ZADANIE: _usun_zadanie, LISTA: _usun_liste}


def _opis(r: dict) -> Dwujezyczny:
    return z_przekladem(r["opis"], r["opis_en"])


def _po_kolei(p: Praca, rzeczy: list[dict], jak: dict[str, Callable]) -> tuple[list[dict], list, list[str]]:
    """(zrobione, [co, dlaczego nie], dopiski dla modelu): kłopot z jedną rzeczą nie zatrzymuje reszty."""
    ok, nie, dopiski = [], [], []
    for r in rzeczy:
        try:
            dopiski.append(jak[r["rodzaj"]](p, r))
            ok.append(r)
        except BladPamieci as e:
            zdanie = z_bledu(e)
            nie.append((_opis(r), z_przekladem(str(zdanie).rstrip("."), str(wersja(zdanie, True)).rstrip("."))))
        except (OSError, pliki_zlecen.BladPliku):
            log.warning("usuwanie albo powrót: %s", r["rodzaj"], exc_info=True)
            nie.append((_opis(r), dwa("plik jest teraz zajęty; spróbuj za chwilę")))
    return ok, nie, [d for d in dopiski if d]


def _nieudane(nie: list) -> Dwujezyczny:
    return polacz(*(polacz(co, ": ", czemu) for co, czemu in nie), sep="; ")


def _z_zapisu(bez: list[list[str]]) -> list:
    return [(z_przekladem(b[0], b[2]), z_przekladem(b[1], b[3])) for b in bez]


def _usun(p: Praca, a: dict) -> str:
    if "_rzeczy" not in a:
        _przygotuj(p, a)
    rzeczy = a["_rzeczy"]
    ok, nie, dopiski = _po_kolei(p, rzeczy, _USUN)
    if not ok:
        raise BladDzialania(
            polacz(dwa("Nic nie usunięto."), " ", _nieudane(nie), "."),
            f"nic nie usunięto: {_nieudane(nie)}. Co jest teraz, pokaże zrobione_usun bez pól",
        )
    bez_powrotu = [r for r in ok if r.pop("bez_powrotu", False)]
    wracaja = [r for r in ok if r not in bez_powrotu]
    czesci = [polacz(dwa("Usunięte:"), " ", polacz(*map(_opis, ok), sep=", "), ".")]
    if nie or a["_bez"]:
        czesci.append(polacz(dwa("Nie usunięte:"), " ", _nieudane([*nie, *_z_zapisu(a["_bez"])]), "."))
    if bez_powrotu:
        czesci.append(polacz(dwa("Nie da się przywrócić:"), " ", polacz(*map(_opis, bez_powrotu), sep=", "), "."))
    if wracaja:
        czesci.append(dwa("Przez {} dni można to przywrócić.", DNI))
    if any(r["rodzaj"] == PLIK for r in ok) and p.miejsce is not None:
        czesci.append(dwa("Plik wysłany wcześniej w wiadomości zostaje w tej wiadomości."))
    # Zdania z nazwą narzędzia czyta tylko Kamil: na karcie ich nie ma (`dwa_teksty.bez_wskazowek`).
    czesci.append(
        "Powiedz osobie jednym zdaniem, co zniknęło, a czego nie usunięto, i że w razie pomyłki napisze „przywróć”"
    )
    czesci[-1] += " (zrobione_usun z przywroc=true i tymi samymi nazwami)."
    if a["_bez"]:
        czesci.append("Gdy pasowało kilka rzeczy, podaj w zrobione_usun jedną z nich dokładnie tak, jak wyżej.")
    wynik = polacz(*czesci, *(d.strip() for d in dopiski), sep=" ")
    return Czesciowo.z(wynik) if nie or a["_bez"] else wynik


# --- powrót -----------------------------------------------------------------------------------------------------------
def _przywroc_aplikacje(p: Praca, r: dict) -> str:
    from openkamil.projekty import rejestr, wersje

    x = rejestr.po_id(r["znaki"][0])
    kopie = wersje.lista_kopii(x) if x is not None else []
    if x is None or not kopie:
        raise BladPamieci("jej kopii już nie ma")
    ludzi = next((k for k in kopie if not k.get("robocza")), None)
    robocza = kopie[0] if kopie[0].get("robocza") else kopie[1] if len(kopie) > 1 and kopie[1].get("robocza") else None
    w = wersje.cofnij_kod(x, (ludzi or kopie[0])["nazwa"], z_danymi=ludzi is not None)
    dopisek = (
        f" Aplikacja „{x.nazwa}” działa znowu pod tym samym adresem, z wpisami ludzi: pokaż ją przez projekt_pokaz."
    )
    if ludzi and robocza and abs(float(robocza["czas"]) - float(ludzi["czas"])) < _SEKUNDY_JEDNEGO_USUNIECIA:
        dopisek += (
            f" Miała też niepokazane zmiany w kodzie: wrócą przez projekt_cofnij z kopia={robocza['nazwa']}, gdy osoba "
            "ich chce."
        )
    return dopisek + "".join(f" {u}" for u in w.uwagi)


def _przywroc_plik(p: Praca, r: dict) -> str:
    nowe = []
    for id_ in reversed(r["znaki"]):
        try:
            o = pliki_usuniete.przywroc(id_)
        except pliki_zlecen.BladPliku as e:
            raise BladPamieci(e.komunikat.rstrip(".")) from e
        if o["nazwa"] != r["nazwa"]:
            nowe.append(o["nazwa"])
    return f" Plik wrócił pod nazwą „{nowe[0]}”, bo stara jest zajęta." if nowe else ""


def _przywroc_zadanie(p: Praca, r: dict) -> str:
    from openkamil.rutyny import kopie

    if (w := kopie.przywroc(r["znaki"][1])) is None:
        raise BladPamieci("jego kopii już nie ma")
    id_, miala_zgode = w
    z = rutyny.jedna(id_) or {}
    zdania = [f" Zadanie „{r['nazwa']}” ma numer {id_} i działa jak przedtem ({z.get('kiedy', '')})."]
    if not z.get("aktywna", True):
        zdania = [f" Zadanie „{r['nazwa']}” ma numer {id_} i jest wstrzymane, tak jak przed usunięciem."]
    if miala_zgode:
        zdania.append(" Zgoda na wysyłanie bez pytania nie wróciła: przed pierwszą wysyłką zapytasz o nią od nowa.")
    return "".join(zdania)


def _przywroc_liste(p: Praca, r: dict) -> str:
    from openkamil.listy_narzedzia import _tablica

    w = next((w for w in listy.moje(p.gdzie, p.miejsce, usuniete=True) if str(w.id) == r["znaki"][0]), None)
    if w is None:
        raise BladPamieci("nie ma jej już wśród usuniętych")
    szablony.chron(p, w)
    listy.cofnij(p.gdzie, w)
    return _tablica(w.id)


_PRZYWROC = {
    APLIKACJA: _przywroc_aplikacje,
    PLIK: _przywroc_plik,
    ZADANIE: _przywroc_zadanie,
    LISTA: _przywroc_liste,
}


def _przywroc(p: Praca, a: dict) -> str:
    usuniete = [x for x in zrobione(p, usuniete=True) if not x.nie_wolno]
    if not _lista_nazw(a):
        return (
            _spis("Do przywrócenia", usuniete, usuniete=True) or f"Nic nie czeka na przywrócenie (zostaje {DNI} dni)."
        )
    ma, bez = _wybrane(a, usuniete, najnowsza=True)
    if not ma:
        raise _nie_ma_czego(bez, usuniete, "nic nie przywrócono")
    ok, nie, dopiski = _po_kolei(p, [x.do_zapisu(None) for x in ma], _PRZYWROC)
    if not ok:
        raise BladPamieci(f"nic nie przywrócono: {_nieudane(nie)}")
    nie += _z_zapisu(bez)
    return (
        f"Przywrócone: {', '.join(r['opis'] for r in ok)}."
        + (f" Nie przywrócone: {_nieudane(nie)}." if nie else "")
        + "".join(dopiski)
    )


# --- spis -------------------------------------------------------------------------------------------------------------
def _spis(naglowek: str, rzeczy: Sequence[Rzecz], *, usuniete: bool = False) -> str:
    linie = []
    for rodzaj, dzial in _DZIAL.items():
        swoje = [x for x in rzeczy if x.rodzaj == rodzaj]
        if not swoje:
            continue
        linie.append(f"{dzial}:")
        for x in swoje[:NA_LISCIE]:
            kiedy = f", {'usunięte' if usuniete else 'zrobione'} {_kiedy(x.kiedy)}" if x.kiedy else ""
            osobno = f" [{x.inne[0]}]" if x.rodzaj == APLIKACJA and x.inne[0] != x.nazwa else ""
            linie.append(
                f"- {x.opis()}{osobno}{kiedy}"
                + (", z innej rozmowy" if not x.tutaj else "")
                + (", zrobione dla innej osoby" if x.cudza else "")
            )
        if len(swoje) > NA_LISCIE:
            linie.append(f"- i jeszcze {len(swoje) - NA_LISCIE}")
    return f"{naglowek}:\n" + "\n".join(linie) if linie else ""


def _wykonaj(p: Praca, a: dict) -> str:
    if a.get("przywroc"):
        return _przywroc(p, a)
    if _lista_nazw(a):
        return _usun(p, a)
    sa = _spis("To, co tu zrobiłeś", zrobione(p)) or "Nie ma tu nic, co byś zrobił i co dałoby się usunąć."
    kosz = _spis(f"Usunięte, do przywrócenia przez {DNI} dni", zrobione(p, usuniete=True), usuniete=True)
    return f"{sa}\n\n{kosz}".strip() + "\n\nUsuwanie: to samo narzędzie z „co” (nazwy z tej listy, kilka naraz)."


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import LISTA_TEKSTOW, Narzedzie
    from openkamil.projekty.narzedzia_projektow import _z_dysku

    return [
        Narzedzie(
            "zrobione_usun",
            "Usuń to, co sam zrobiłeś: aplikację, stronę, plik, zadanie albo listę, także kilka naraz („usuń aplikacje, które "
            f"dziś zrobiłeś”). Przez {DNI} dni to samo narzędzie wszystko przywróci, więc rzeczy nazwane przez człowieka "
            "znikają od razu. Bez pól: spis tego, co zrobiłeś, z datami, i tego, co da się przywrócić.",
            {
                "co": (
                    LISTA_TEKSTOW,
                    False,
                    "nazwy rzeczy, wszystkie w jednym wywołaniu; gdy nazwa się powtarza, z rodzajem: „aplikacja kawa”, "
                    "„plik raport.xlsx”, „zadanie 12”, „lista Zakupy”",
                ),
                "przywroc": ("boolean", False, "true: przywróć to, co było usunięte"),
            },
            _z_dysku(_wykonaj),
            "Pojedyncze wpisy w aplikacji usuwa projekt_wpisy, wiersze listy lista_zmien, a pliki w folderach człowieka na "
            "jego komputerze dysk_zmien.",
            podglad=_z_dysku(_podglad),
            bez_karty=_bez_karty,
            skutek=_skutek,
            w_katalogu=True,
            pliki=True,
            skrot="Usuń albo przywróć aplikację, stronę, plik, zadanie lub listę, które sam zrobiłeś",
        )
    ]


__all__ = ["narzedzia", "zrobione"]
