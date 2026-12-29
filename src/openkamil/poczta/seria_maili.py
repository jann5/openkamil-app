"""Seria maili: jedna lista, jedna treść i do każdej osoby jej własny mail (jej dane, jej załącznik).

Dane idą z listy prosto do maila, więc model niczego nie przepisuje i nie pomyli kwot ani adresów. Człowiek dostaje jedną
kartę: kto co dostanie, pierwszy mail w całości, a wszystkie w pliku obok. Po kliknięciu maile idą po kolei jako pozycje
tej karty (karta_zbiorcza.py), więc jeden zły adres nie zatrzymuje reszty, a po awarii wiadomo, co już wyszło.

Czego pilnuje program, a nie model:
- plik, który pasuje do dwóch osób, nie idzie do żadnej (cudze rozliczenie u klienta to najgorsza pomyłka),
- kto nie ma adresu, danych albo pliku, nie dostaje maila z dziurą; karta i wynik mówią, kto i dlaczego,
- ten sam mail nie idzie do tej samej osoby drugi raz, także po awarii i z innego zlecenia.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import shutil
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil import (
    karta_zbiorcza,
    kursy,
    porownanie,
    powtorki,
    seria,
    szkice,
    wysylka_pozniej,
    zakres,
    zakres_ciag,
    zgody,
)
from openkamil import pliki as pl
from openkamil.jezyk_okna import dwa, polacz, tytul_po_angielsku, wersja, z_bledu, z_przekladem
from openkamil.karta_zbiorcza import ile as _ile
from openkamil.pamiec import BladPamieci, NieWiadomo
from openkamil.poczta import konta, ktora, narzedzia_poczty, smtp
from openkamil.rutyny import zrodla_wysylki
from openkamil.szkice import Podglad
from openkamil.zakres_ciag import limit_dostawcy

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

NAZWA = "poczta_seria"
JAK = "poczta_wyslij"  # zgoda na całe zadanie dla pojedynczych maili obejmuje też serię
MAX_MAILI = 100
MAX_PLIKOW = 10
NIEDAWNO = timedelta(hours=20)  # taki sam mail w tym czasie to powtórka; codzienny z jutra ma już wyjść
WCZESNIEJ = timedelta(days=14)
PRZERWA = 3.0  # sekund przed drugą próbą, gdy serwer rozłączył albo prosi, żeby poczekać
_SUMA = re.compile(r"^\s*suma\s*:?\s+(.+)$|^\s*suma\s*:\s*(.+)$", re.IGNORECASE)
_DWA_RAZY = re.compile(r"(zł|€|\b(?:PLN|EUR|USD|GBP|CHF|CZK))[ \u00a0]+\1(?!\w)")
_NIEUZUPELNIONE = re.compile(r"\[[^\]\n\d][^\]\n]{1,40}\]|«[^»\n]*»|<<[^>\n]*>>|\bX{3,}\b|_{4,}|\.{6,}|…{3,}")


class _Pominac(Exception):
    """Ta osoba nie dostanie maila; tekst mówi dlaczego."""


@dataclass
class _Mail:
    wiersze: list[seria.Wiersz]
    do: tuple[str, ...]
    dw: tuple[str, ...] = ()
    udw: tuple[str, ...] = ()
    temat: str = ""
    tresc: str = ""
    pliki: list[Path] = field(default_factory=list)
    wlasne: str = ""  # dane tej osoby na liście karty

    @property
    def gdzie(self) -> str:
        n = [w.nr for w in self.wiersze]
        return dwa("wiersz {}", n[0]) if len(n) == 1 else dwa("wiersze {}", seria._numery(n))


# --- pola w tekście -------------------------------------------------------------------------------------------------------


def _wzor(a: dict, pole: str) -> str:
    return re.sub(r"\{\{\s*([^{}\n]+?)\s*\}\}", r"{\1}", str(a.get(pole) or ""))


class _Pola:
    """Wypełnianie {Nazwa kolumny} danymi jednej osoby. Gdy osoba ma kilka wierszy (pole pozycja), w treści działają też
    {lista}, {ile} i {suma: Kwota}."""

    def __init__(self, dane: seria._Dane, pozycja: str):
        self.dane, self.pozycja = dane, pozycja

    def _wlasne(self, n: str) -> str | None:
        """Pole, które liczy program: lista, ile albo suma."""
        k = seria.klucz(n)
        if k in self.dane.kolumny and not (k == "lista" and self.pozycja):
            return None
        return k if k in ("lista", "ile") else "suma" if _SUMA.match(n) else None

    def kolumny(self, wzor: str) -> list[str]:
        """Kolumny użyte wprost; nieznana nazwa to błąd od razu, nie przy setnym mailu."""
        wynik = []
        for n in seria.POLE.findall(wzor):
            rodzaj = self._wlasne(n)
            if rodzaj == "suma":
                m = _SUMA.match(n)
                self.dane.nazwa((m[1] or m[2]) if m else n)
            elif rodzaj is None:
                wynik.append(self.dane.nazwa(n))
            elif not self.pozycja:
                raise BladPamieci(
                    f"{{{n}}} działa razem z polem pozycja (jeden mail z listą wierszy tej osoby), np. "
                    f"pozycja: „- {{{next(iter(self.dane.kolumny.values()), 'Numer')}}}”"
                )
        return wynik

    def wypelnij(self, wzor: str, wiersze: list[seria.Wiersz], i: int) -> str:
        def pole(m: re.Match) -> str:
            n = m[1]
            match self._wlasne(n):
                case "lista":
                    return "\n".join(self._w_wierszu(self.pozycja, w, nr) for nr, w in enumerate(wiersze))
                case "ile":
                    return str(len(wiersze))
                case "suma":
                    s = _SUMA.match(n)
                    return _suma(wiersze, (s[1] or s[2]) if s else n)
            return self.dane.wartosc(n, wiersze[0], i)

        # „{Kwota} zł”, gdy w kolumnie jest już „120,00 zł”: waluta raz, nie dwa.
        return _DWA_RAZY.sub(r"\1", seria.POLE.sub(pole, wzor))

    def _w_wierszu(self, wzor: str, w: seria.Wiersz, i: int) -> str:
        return _DWA_RAZY.sub(r"\1", seria.POLE.sub(lambda m: self.dane.wartosc(m[1], w, i), wzor))


def _suma(wiersze: list[seria.Wiersz], kolumna: str) -> str:
    sumy: dict[str, Decimal] = {}
    for w in wiersze:
        v, t = porownanie._wartosc(w, kolumna)
        x = kursy._kwota(v, t)
        if x is None:
            raise _Pominac(dwa("w kolumnie „{}” jest „{}”, więc nie policzę sumy", kolumna, t))
        kod = kursy._waluta_przy(t) or kursy._waluta_przy(kolumna) or ""
        sumy[kod] = sumy.get(kod, Decimal(0)) + x
    teksty = [kursy.pieniadze(x, kod or "PLN").removesuffix("" if kod else " zł") for kod, x in sumy.items()]
    return " + ".join(t.replace(" ", "\u00a0") for t in teksty)


# --- załączniki -----------------------------------------------------------------------------------------------------------


@lru_cache(maxsize=20_000)
def _norm(t: str) -> str:
    """Nazwa pliku do porównań: „FV/1/2026”, „FV-1-2026” i „fv_1_2026” to ta sama."""
    return re.sub(r"[\W_]+", "-", seria.klucz(t)).strip("-")


class _Pliki:
    def __init__(self, katalogi: list[Path]):
        self.pliki: dict[str, Path] = {}
        for k in katalogi:
            for f in sorted(k.iterdir()) if k.is_dir() else []:
                if f.is_file() and not f.name.startswith("."):
                    self.pliki.setdefault(f.name, f)  # gotowe są pierwsze: ta sama nazwa to nowsza wersja

    def osoby(self, nazwa: str) -> Path:
        """Plik jednej osoby. Dwa podobne („Jan Kowalski” i „Jan Kowalski (2)”): nie wiadomo, który jest jej."""
        szukany = _norm(nazwa)
        if not szukany:
            raise _Pominac(dwa("nazwa jej pliku wyszła pusta"))
        # dokumenty_seria skraca bardzo długie nazwy, więc pasuje też nazwa skrócona tak samo.
        koniec = Path(nazwa).suffix if re.fullmatch(r"\.\w{2,5}", Path(nazwa).suffix) else ""
        szukane = {szukany, _norm(seria._nazwa_pliku(nazwa.removesuffix(koniec)) + koniec)}
        trafione = [f for n, f in self.pliki.items() if szukane & {_norm(n), _norm(Path(n).stem)}]
        if not trafione:
            raise _Pominac(dwa("nie ma pliku „{}”", nazwa))
        rdzen = _norm(trafione[0].stem)
        kopie = [f for n, f in self.pliki.items() if _norm(re.sub(r" \(\d+\)$", "", Path(n).stem)) == rdzen]
        kopie = [f for f in kopie if f.suffix.lower() == trafione[0].suffix.lower()]
        if len({*trafione, *kopie}) > 1:
            nazwy = ", ".join(sorted(f"„{f.name}”" for f in {*trafione, *kopie}))
            raise _Pominac(dwa("pasuje kilka plików ({}) i nie wiem, który jest jej", nazwy))
        return trafione[0]

    def niczyje(self, wzory: list[str], uzyte: set[Path]) -> list[str]:
        """Pliki nazwane jak załączniki z tej serii, które do nikogo nie poszły: zwykle literówka w nazwisku."""
        wynik = []
        for wzor in wzory:
            stale = _norm(seria.POLE.sub(" ", Path(wzor).stem))
            if len(re.sub(r"[^a-z]", "", stale)) < 3:
                continue  # sama {Nazwa}.pdf pasowałaby do każdego pliku
            czesci = [re.escape(_norm(c)) for c in re.split(seria.POLE.pattern.replace("(", "(?:", 1), wzor)]
            r = re.compile(".+".join(czesci))
            wynik += [n for n, f in self.pliki.items() if f not in uzyte and r.fullmatch(_norm(n))]
        return list(dict.fromkeys(wynik))


def _kopia(zrodlo: Path, gotowe: dict[Path, Path]) -> Path:
    """Kopia, która wyjdzie po kliknięciu. Folder bierze nazwę od treści pliku, więc wspólny załącznik jest jeden, a
    powtórzone wywołanie daje te same ścieżki."""
    if zrodlo not in gotowe:
        dane = zrodlo.read_bytes()
        cel = narzedzia_poczty._wychodzace() / hashlib.sha256(dane).hexdigest()[:16]
        cel.mkdir(parents=True, exist_ok=True)
        if not (cel / zrodlo.name).is_file():
            shutil.copyfile(zrodlo, cel / zrodlo.name)
        os.utime(cel)  # znów potrzebna: porządki (przechowywanie.py) liczą jej wiek od teraz
        gotowe[zrodlo] = cel / zrodlo.name
    return gotowe[zrodlo]


# --- kto co dostanie ------------------------------------------------------------------------------------------------------


def _kolumna_adresu(podane: str, lista: seria.Lista) -> str:
    """„{E-mail}”, „E-mail” albo nic: wtedy jedyna kolumna, w której są adresy."""
    if podane.strip():
        if seria.POLE.search(podane):
            return podane
        if "@" in podane:
            raise BladPamieci(
                "do: tu idzie kolumna z adresami, np. {E-mail}. Ten sam mail na jeden adres wyśle poczta_wyslij"
            )
        return f"{{{podane.strip()}}}"
    z_malpa = [
        k
        for k in lista.kolumny
        if (t := [w.teksty.get(seria.klucz(k), "") for w in lista.wiersze if w.teksty.get(seria.klucz(k))])
        and sum("@" in x for x in t) * 2 > len(t)
    ]
    if len(z_malpa) == 1:
        return f"{{{z_malpa[0]}}}"
    raise BladPamieci(
        f"podaj w do kolumnę z adresami, np. {{E-mail}}; na liście są: {', '.join(lista.kolumny)}"
        + (f" (adresy widzę w: {', '.join(z_malpa)})" if z_malpa else ", w żadnej nie ma adresów e-mail")
    )


def _wczytaj(p: Praca, a: dict, wzory: list[str]) -> seria.Lista:
    lista, dane = str(a.get("lista") or "").strip(), a.get("dane")
    if bool(lista) == bool(dane):
        raise BladPamieci("podaj lista (plik Excel albo CSV) albo dane (gdy lista jest w wiadomości lub innym pliku)")
    if not lista:
        return seria.z_danych(dane or {})
    potrzebne = {seria.klucz(n) for w in wzory for n in seria.POLE.findall(w)}
    l_ = seria.wczytaj(pl.znajdz(lista, p.katalogi()), str(a.get("arkusz") or ""), potrzebne)
    zakres.z_pliku(p, f"{lista} {l_.arkusz}", " ".join(t for w in l_.wiersze for t in w.teksty.values()))
    return l_


def _maile(p: Praca, a: dict) -> tuple[list[_Mail], list[str], list[str]]:
    """Maile gotowe do wysłania, kogo pominąłem (z powodem) i uwagi."""
    temat, tresc, pozycja = _wzor(a, "temat"), _wzor(a, "tresc"), _wzor(a, "pozycja").strip("\n")
    dw, udw = _wzor(a, "dw"), _wzor(a, "udw")
    zalaczniki = [re.sub(r"\{\{\s*([^{}\n]+?)\s*\}\}", r"{\1}", str(x)) for x in a.get("zalaczniki") or []]
    lista = _wczytaj(p, a, [_wzor(a, "do"), dw, udw, temat, tresc, pozycja, *zalaczniki])
    do = _kolumna_adresu(_wzor(a, "do"), lista)
    dane = seria._Dane(lista, "1")
    pola = _Pola(dane, pozycja)
    if pozycja and "{lista}" not in tresc.replace(" ", "").casefold():
        raise BladPamieci("jest pozycja, więc w treści wstaw {lista} w miejscu, gdzie mają stanąć wiersze tej osoby")
    for n in seria.POLE.findall(pozycja):
        dane.nazwa(n)
    grupa = [k for w in (temat, tresc, dw, udw) for k in pola.kolumny(w)]
    do_kolumny = pola.kolumny(do)
    for w in zalaczniki:
        pola.kolumny(w)

    w = seria.Wynik()
    moga = {seria.klucz(str(x)) for x in a.get("moze_byc_puste") or []}
    wybrane = seria._wybrane(str(a.get("wiersze") or ""), lista)
    pelne = seria._pelne(wybrane, dane, moga, w, "Bez maila")
    pominieci = [z_przekladem(*(x.partition(". Powiedz to")[0] for x in (u, wersja(u, True)))) for u in w.uwagi]
    uwagi = [*lista.uwagi, *seria._zgubione_cyfry(seria.Lista(lista.kolumny, pelne, ""), dane.uzyte)]

    grupy: dict[tuple, _Mail] = {}
    zle = []
    for x in pelne:
        try:
            adresy = smtp.adresy(pola.wypelnij(do, [x], 0))
        except BladPamieci as e:
            zle.append(polacz(dwa("wiersz {}", x.nr), ": ", z_bledu(e)))
            continue
        if not adresy:
            zle.append(polacz(dwa("wiersz {}", x.nr), ": ", dwa("brak adresu")))
            continue
        # Jeden mail na osobę tylko wtedy, gdy wszystko poza listą jest wspólne: biuro rachunkowe z jednym adresem dla
        # dwóch firm dostanie dwa maile, każdy o swojej firmie.
        k = (tuple(sorted(y.lower() for y in adresy)), *(seria.klucz(x.teksty.get(g, "")) for g in grupa))
        k = k if pozycja else (*k, x.nr)
        grupy.setdefault(k, _Mail([], adresy)).wiersze.append(x)

    # Lista bez jednej faktury i zaniżona suma są gorsze niż brak maila: osoba z niepełnym wierszem czeka na poprawkę.
    dziury: dict[str, list[int]] = {}
    for x in wybrane if pozycja else []:
        if x not in pelne:
            for adres in re.findall(r"[^\s,;<>]+@[^\s,;<>]+", pola.wypelnij(do, [x], 0)):
                dziury.setdefault(adres.lower(), []).append(x.nr)

    pliki = _Pliki(p.katalogi())
    gotowe = []
    pokazane = [k for k in dict.fromkeys(grupa) if k in dane.kolumny and k not in do_kolumny]
    for i, m in enumerate(grupy.values()):
        if niepelne := sorted({n for y in m.do for n in dziury.get(y.lower(), [])}):
            czego = dwa("lista byłaby niepełna, bo brakuje danych w: {}", seria._numery(niepelne))
            zle.append(polacz(m.gdzie, f" ({', '.join(m.do)}): ", czego))
            continue
        try:
            m.temat, m.tresc = pola.wypelnij(temat, m.wiersze, i), pola.wypelnij(tresc, m.wiersze, i)
            m.dw, m.udw = (smtp.adresy(pola.wypelnij(x, m.wiersze, i)) for x in (dw, udw))
            for wzor in zalaczniki:
                if seria.POLE.search(wzor):
                    m.pliki += [pliki.osoby(pola.wypelnij(wzor, [x], i)) for x in m.wiersze]
                else:
                    m.pliki.append(pl.znajdz(wzor, p.katalogi()))
            m.pliki = list(dict.fromkeys(m.pliki))
        except _Pominac as e:
            zle.append(polacz(m.gdzie, f" ({', '.join(m.do)}): ", z_bledu(e)))
            continue
        sumy = [n for n in seria.POLE.findall(tresc) if pola._wlasne(n) == "suma"]
        opis = [m.wiersze[0].teksty.get(k, "") for k in pokazane]
        opis += [_ile(len(m.wiersze), "pozycja", "pozycje", "pozycji", ("item", "items"))] if pozycja else []
        opis += [dwa("razem {}", pola.wypelnij(f"{{{n}}}", m.wiersze, i)) for n in dict.fromkeys(sumy)]
        m.wlasne = polacz(*(o for o in dict.fromkeys(opis) if o), sep=", ")
        gotowe.append(m)

    osobiste = [w for w in zalaczniki if seria.POLE.search(w)]
    if osobiste and not gotowe:
        uwagi.append(dwa("Pliki w zleceniu: {}.", ", ".join(list(pliki.pliki)[:15]) or dwa("żadne")))
    if osobiste and not a.get("wspolne_pliki"):
        # Imiennik bez adresu, bez danych albo spoza wybranych wierszy też ma prawo do pliku ze swoim nazwiskiem.
        ida = {x.nr for m in gotowe for x in m.wiersze}
        inni: dict[Path, list[seria.Wiersz]] = {}
        for x in lista.wiersze:
            for wzor in osobiste if x.nr not in ida else []:
                with contextlib.suppress(_Pominac):
                    inni.setdefault(pliki.osoby(pola.wypelnij(wzor, [x], 0)), []).append(x)
        wspolne = {pl.znajdz(w, p.katalogi()) for w in zalaczniki if w not in osobiste}
        gotowe = _bez_cudzych(gotowe, wspolne, inni, lambda x: pola.wypelnij(do, [x], 0), zle)
    if osobiste and (niczyje := pliki.niczyje(osobiste, {f for m in gotowe for f in m.pliki})):
        uwagi.append(dwa("Pliki, które do nikogo nie idą: {}.", seria.z_reszta(niczyje, ile=8)))
    if zle:
        pominieci.append(dwa("Bez maila: {}", seria.z_reszta(zle, "; ")))
    if zostalo := list(dict.fromkeys(_NIEUZUPELNIONE.findall(f"{temat}\n{tresc}\n{pozycja}"))):
        uwagi.append(dwa("W treści zostało nieuzupełnione miejsce: {}.", ", ".join(zostalo[:5])))
    return gotowe, pominieci, uwagi


def _bez_cudzych(
    maile: list[_Mail],
    wspolne: set[Path],
    inni: dict[Path, list[seria.Wiersz]],
    adres: Callable[[seria.Wiersz], str],
    zle: list[str],
) -> list[_Mail]:
    czyj: dict[Path, set[tuple[str, ...]]] = {}
    for m in maile:
        for f in m.pliki:
            czyj.setdefault(f, set()).add(tuple(x.lower() for x in m.do))
    zostaja = []
    for m in maile:
        moje = {x.lower() for x in m.do}
        for f in m.pliki:
            obce = [x.nr for x in inni.get(f, []) if not any(y in adres(x).lower() for y in moje)]
            if f not in wspolne and (obce or len(czyj[f]) > 1):
                ktory = polacz(" (", dwa("wiersz {}", obce[0]), ")") if obce else ""
                czemu = dwa("plik „{}” pasuje też do innej osoby z listy", f.name)
                zle.append(polacz(m.gdzie, f" ({', '.join(m.do)}): ", czemu, ktory))
                break
        else:
            zostaja.append(m)
    return zostaja


# --- karta ----------------------------------------------------------------------------------------------------------------


def _calosc(m: Any, zal: list[Path]) -> str:
    """Mail tak, jak wyjdzie: odbiorcy, temat, załączniki, treść z podpisem."""
    linie = [dwa("Do: {}", m["To"])]
    linie += [dwa("DW: {}", m["Cc"])] if m["Cc"] else []
    linie += [dwa("UDW: {}", m["Bcc"])] if m["Bcc"] else []
    linie.append(dwa("Temat: {}", m["Subject"]))
    if zal:
        rozmiar = narzedzia_poczty._rozmiar
        linie.append(dwa("Załączniki: {}", ", ".join(f"{z.name} ({rozmiar(z.stat().st_size)})" for z in zal)))
    cialo = m.get_body(preferencelist=("plain",))
    return polacz(*linie, "", cialo.get_content().strip() if cialo else "", sep="\n")


def _po_kilka(poz: list[dict]) -> list[str]:
    ile_na = Counter(x.lower() for y in poz for x in y["argumenty"]["_mail"]["do"])
    kilka = [f"{x} ({n})" for x, n in ile_na.items() if n > 1]
    return [dwa("Więcej niż jeden mail dostaną: {}.", _osoby(kilka))] if kilka else []


def razem(poz: list[dict]) -> Podglad:
    """Karta serii. Mail, który nowsze wywołanie powtarza słowo w słowo, zostaje na niej raz."""
    ostatnie = {x["argumenty"]["_odcisk"]: i for i, x in enumerate(poz)}
    poz[:] = [x for i, x in enumerate(poz) if ostatnie[x["argumenty"]["_odcisk"]] == i]
    ile = len(poz)
    tematy = list(dict.fromkeys(x["argumenty"]["temat"] for x in poz))
    if poz[0]["argumenty"]["_mail"].get("szkic_w_skrzynce"):
        tytul = f"Zapisać {_ile(ile, 'szkic maila', 'szkice maili', 'szkiców maili')} w skrzynce"
    else:
        tytul = f"Wysłać {_ile(ile, 'mail', 'maile', 'maili')}"
    if ile == 1 or len(tematy) == 1:
        tytul += f": {tematy[0]}"
    else:
        tytul += f", każdy z danymi tej osoby, np. „{tematy[0]}”"
    tytul = tytul[:200]
    skad = {x.get("dokad") for x in poz}
    uwagi = [*dict.fromkeys(u for x in poz for u in x.get("uwagi") or []), *_po_kilka(poz)]
    pl, en = (_na_karcie(poz, tytul, uwagi, len(tematy) > 1, en) for en in (False, True))
    return Podglad(
        tytul,
        z_przekladem(pl[0], en[0]),
        dokad=skad.pop() if len(skad) == 1 else None,
        calosc=z_przekladem(pl[1], en[1]),
    )


def _na_karcie(poz: list[dict], tytul: str, uwagi: list[str], rozne: bool, en: bool) -> tuple[str, str]:
    """(tekst karty, cała lista do pliku albo nic, gdy wszystko jest na karcie), w jednym języku."""

    def w(t: str) -> str:
        return str(wersja(t, en))

    ile = len(poz)
    wstep = "\n".join(map(w, uwagi)) + "\n\n" if uwagi else ""
    wszystkie = f"\n\n{'-' * 40}\n\n".join(f"{i}. {w(x['podglad'])}" for i, x in enumerate(poz, 1))
    if len(wstep) + len(wszystkie) <= karta_zbiorcza.MAX_KARTA:
        return wstep + wszystkie, ""

    def linia(i: int, x: dict) -> str:
        a = x["argumenty"]
        t = f"{i}. {', '.join(a['_mail']['do'])}"
        t += w(dwa(": „{}”", a["temat"])) if rozne else ""
        t += f" | {_skrot(w(x['wlasne']), 90)}" if x.get("wlasne") else ""
        zal = [Path(z).name for z in a["_mail"].get("zalaczniki") or []]
        return t + (f" | {_skrot(', '.join(zal), 90)}" if zal else "")

    lista = [linia(i, x) for i, x in enumerate(poz, 1)]
    wzor = _skrot(w(poz[0]["podglad"]), 900, linie=True)
    plik = w(dwa("Wszystkie w całości są w pliku „{}”.", karta_zbiorcza.CALA_LISTA))
    koniec = f"\n\n{w(dwa('Pierwszy mail:'))}\n{wzor}\n\n{plik}"
    pelna = wstep + "\n".join(lista) + f"\n\n{'=' * 40}\n\n" + wszystkie
    wstep = _skrot(wstep.strip(), 600, linie=True) + "\n\n" if wstep else ""
    miejsce = karta_zbiorcza.MAX_KARTA - len(wstep) - len(koniec) - 40
    widac = len(lista)
    while widac > 1 and len("\n".join(lista[:widac])) > miejsce:
        widac -= 1
    reszta = dwa("…i jeszcze {}", _ile(ile - widac, "mail", "maile", "maili", ("email", "emails")))
    dalej = f"\n{w(reszta)}" if widac < ile else ""
    naglowek = tytul_po_angielsku(tytul) if en else tytul
    return wstep + "\n".join(lista[:widac]) + dalej + koniec, f"{naglowek}\n\n{pelna.strip()}"


def _skrot(t: str, ile: int, *, linie: bool = False) -> str:
    t = t if linie else " ".join(t.split())
    return t if len(t) <= ile else t[: ile - 1].rstrip() + "…"


def _odcisk(m: _Mail, kopie: list[Path], szkic: bool) -> str:
    return powtorki.odcisk(
        {
            "do": sorted(x.lower() for x in m.do),
            "kopie": sorted(x.lower() for x in (*m.dw, *m.udw)),
            "temat": m.temat,
            "tresc": m.tresc,
            "zalaczniki": sorted(f"{x.parent.name}/{x.name}" for x in kopie),
            "szkic": szkic,
        }
    )


def _dane_osoby(m: _Mail, kopie: list[Path]) -> str:
    """Ta sama osoba, temat, dane i pliki. W jednym zleceniu to powtórka, nawet gdy model ułożył treść inaczej."""
    return powtorki.odcisk(
        {
            "do": sorted(x.lower() for x in m.do),
            "temat": m.temat,
            "wiersze": [sorted(w.teksty.items()) for w in m.wiersze],
            "zalaczniki": sorted(f"{x.parent.name}/{x.name}" for x in kopie),
        }
    )


def _dawne(osoba: str, jak_dawno: timedelta = WCZESNIEJ) -> list[szkice.WidokSzkicu]:
    """Pojedyncze maile z wcześniejszych serii, najnowsze pierwsze, każdy z własnym stanem. Zgoda na wysyłkę o porze to
    jeszcze nie mail: liczy się dopiero szkic, który wtedy powstał."""
    karty = szkice.zrobione(osoba, NAZWA, ile=2000, od=datetime.now(UTC) - jak_dawno)
    return [x for k in karty for x in karta_zbiorcza.osobno(k) if wysylka_pozniej.KLUCZ not in x.argumenty]


def _dzialanie(p: Praca, a: dict) -> zgody.Dzialanie | None:
    """Jeden mail z serii dla zgody na całe zadanie: te same reguły co przy poczta_wyslij. Lista, z której nie powstały
    jeszcze pojedyncze maile, nie ma tu opisu (None)."""
    if not isinstance(m := a.get("_mail"), dict):
        return None
    return narzedzia_poczty._dzialanie_maila(p, {**m, "temat": a["temat"], "tresc": a["tresc"]}, znani=())


_Z_LISTY = "lista listy arkusz arkusza excel tabela plik pliku klienci klientom kontrahenci kontrahentom pracownicy list file".split()


def _skutek_serii(p: Praca, a: dict) -> zgody.Skutek:
    """Seria wychodzi do ludzi: zlecenie nazywa listę albo każdą osobę. Same szkice w skrzynce nie wychodzą nigdzie."""
    if a.get("szkic_w_skrzynce"):
        return zgody.Skutek(czyje=zgody.WLASCICIELA)
    poz = a.get(karta_zbiorcza.KLUCZ) or []
    adresy = dict.fromkeys(str(o) for x in poz for o in (x["argumenty"].get("_mail") or {}).get("do") or ())
    if not adresy:  # listy jeszcze nie rozpisano na maile, więc nie wiadomo, do kogo pójdą
        raise BladPamieci("nie ma jeszcze gotowych maili")
    plik = re.sub(r"[\W_]+", " ", Path(str(a.get("lista") or "")).stem).strip()
    takze = (*_Z_LISTY, *((plik,) if plik else ()), str(len(adresy)), *zgody.ZBIOROWO)
    osoby = [(x, *zgody.imiona(re.sub(r"[._+-]+", " ", x.split("@")[0]))) for x in adresy]
    return zgody.do_ludzi(*osoby, takze=takze, czyje=zgody.WLASCICIELA, co=dwa("wysyła maile do {} osób", len(adresy)))


def podglad(p: Praca, a: dict) -> Podglad:
    k = ktora.dla(p, a, NAZWA)
    szkic = bool(a.get("szkic_w_skrzynce"))
    maile, pominieci, uwagi = _maile(p, a)
    zalatwieni = zakres.zalatwieni(p, narzedzie())  # None: bez zgody na całe zadanie, zdecyduje karta
    if na_zgodzie := zalatwieni is not None:
        bylo = len(maile)
        maile = [m for m in maile if not {f"mail:{x.casefold()}" for x in (*m.do, *m.dw, *m.udw)} & zalatwieni]
        if bylo := bylo - len(maile):
            pominieci.append(dwa("Już załatwieni w tym zadaniu (dostali albo czekają na karcie): {}", bylo))
        zostalo, maile = max(0, len(maile) - MAX_MAILI), maile[:MAX_MAILI]
    if len(maile) > MAX_MAILI:
        n = maile[MAX_MAILI - 1].wiersze[-1].nr
        raise BladPamieci(
            f"to {len(maile)} maili, a na jednej karcie mieści się {MAX_MAILI}, bo skrzynki blokują masową wysyłkę. Zrób "
            f"to częściami: najpierw wiersze {maile[0].wiersze[0].nr}:{n}, potem od {n + 1}"
        )
    dawne: dict[str, szkice.WidokSzkicu] = {}
    for x in _dawne(p.gdzie.osoba):
        if x.stan != szkice.BLAD:
            dawne.setdefault(x.argumenty.get("_odcisk") or "", x)
            if p.zlecenie and powtorki.numer(x) == p.zlecenie and not x.argumenty["_mail"].get("szkic_w_skrzynce"):
                dawne.setdefault(x.argumenty.get("_dane") or "", x)
    poz, juz, niepewne, podobne = [], [], [], []
    kopie: dict[Path, Path] = {}
    wzor = {zakres_ciag.WZOR: {k: v for k, v in a.items() if v and k != "dane"}} if na_zgodzie else {}
    znacznik = powtorki.znacznik(p.zlecenie, powtorki.odcisk(a), p.aplikacja, zrodla_wysylki.zadanie(p))
    for m in maile:
        zal = [_kopia(f, kopie) for f in m.pliki]
        slad, jego = _odcisk(m, zal, szkic), _dane_osoby(m, zal)
        if any(x["argumenty"]["_odcisk"] == slad for x in poz):
            kto = ", ".join(m.do)
            uwagi.append(dwa("{} jest na liście dwa razy z tymi samymi danymi; mail pójdzie raz.", kto))
            continue
        if (byl := dawne.get(slad) or dawne.get(jego)) is not None and not a.get("jeszcze_raz"):
            if byl.utworzono > datetime.now(UTC) - NIEDAWNO or powtorki.numer(byl) == (p.zlecenie or ""):
                (juz if byl.stan == szkice.WYKONANY else niepewne).append(", ".join(m.do))
                continue
            podobne.append(", ".join(m.do))
        try:
            if len(zal) > MAX_PLIKOW:
                raise BladPamieci(dwa("{} załączników, a mail ma najwyżej {}; spakuj je do ZIP", len(zal), MAX_PLIKOW))
            gotowy = smtp.zbuduj(
                k, do=m.do, dw=m.dw, udw=m.udw, temat=m.temat, tresc=m.tresc, zalaczniki=tuple(zal)
            )  # fmt: skip
        except BladPamieci as e:
            pominieci.append(dwa("Bez maila: {}", polacz(m.gdzie, f" ({', '.join(m.do)}): ", z_bledu(e))))
            continue
        mail = {
            "do": list(m.do),
            "dw": list(m.dw),
            "udw": list(m.udw),
            "zalaczniki": [str(x) for x in zal],
            "skrzynka": k.adres,
            "szkic_w_skrzynce": szkic,
            "jeszcze_raz": bool(a.get("jeszcze_raz")),
            **narzedzia_poczty.z_karty(k),
        }
        x = karta_zbiorcza.pozycja(
            {
                "temat": m.temat,
                "tresc": m.tresc,
                "skrzynka": k.adres,
                "_mail": mail,
                "_odcisk": slad,
                "_dane": jego,
                **znacznik,
                **wzor,
            },
            f"{'Szkic maila' if szkic else 'Mail'} do {', '.join(m.do)}: {m.temat}"[:200],
            _calosc(gotowy, zal),
            komu=", ".join([*m.do, *m.dw, *m.udw]),
            dokad=f"skrzynka {ktora.podpis(k.adres)}" + (", jako szkic (nic nie wyjdzie)" if szkic else ""),
        )
        poz.append({**x, "wlasne": m.wlasne})
    if juz:
        pominieci.append(dwa("Ten sam mail już dostali, więc drugi raz nie idzie: {}", _osoby(juz)))
    if niepewne:
        t = dwa("Wysyłanie przerwało się w trakcie i nie wiadomo, czy mail wyszedł: {}", _osoby(niepewne))
        pominieci.append(t)
    if podobne and not na_zgodzie:  # przy zgodzie na całe zadanie to ona mówi, jak często ktoś dostaje maila
        uwagi.append(dwa("Taki sam mail dostali już w ostatnich 14 dniach: {}.", _osoby(podobne)))
    pominieci = [z_przekladem(*(f"{y.rstrip('.')}." for y in (x, wersja(x, True)))) for x in pominieci]
    kilka = _po_kilka(poz)
    droga = _co_dalej(pominieci, bool(kilka), bool(juz), bool(niepewne))
    if not poz and na_zgodzie:  # zwykły dzień bez nowych osób, nie błąd
        a.clear()
        a[karta_zbiorcza.KLUCZ] = []
        return Podglad("Nic nowego do wysłania", "", dla_modelu=" ".join([*pominieci, *uwagi, droga]).strip())
    if not poz:
        raise BladPamieci(f"nikt z listy nie ma gotowego maila. {' '.join([*pominieci, *uwagi])} {droga}".strip())
    poz[0]["uwagi"] = [*pominieci, *uwagi]
    karta = razem(poz)
    a.clear()
    a[karta_zbiorcza.KLUCZ] = poz
    opis = f"Na karcie: {_ile(len(poz), 'mail', 'maile', 'maili')}."
    if na_zgodzie:  # ile wyszło, a ile stoi na karcie, powie zakres_seria
        opis, poz[0]["zostalo"] = "", zostalo
    return Podglad(
        karta.tytul,
        karta.tekst,
        dokad=karta.dokad,
        calosc=karta.calosc,
        dla_modelu=" ".join(x for x in (opis, *pominieci, *uwagi, *kilka, droga) if x),
    )


def _osoby(kto: list[str]) -> str:
    return seria.z_reszta(kto)


def _co_dalej(pominieci: list[str], kilka: bool, juz: bool, niepewne: bool) -> str:
    t = []
    if niepewne:
        t.append("Sprawdź niepewne w wysłanych (poczta_szukaj, folder wysłane), zanim je powtórzysz.")
    if juz or niepewne:
        t.append("Drugi raz wyśle jeszcze_raz=true, tylko gdy osoba wyraźnie tego chce.")
    if any("brak:" in x for x in pominieci):
        t.append("Gdy to pole może być puste, podaj je w moze_byc_puste.")
    if any("pasuje też do innej" in x for x in pominieci):
        t.append("Gdy ten sam plik naprawdę ma dostać kilka osób (np. z jednej firmy), podaj wspolne_pliki=true.")
    if kilka:
        t.append("Gdy ma to być jeden mail z listą, podaj pozycja i {lista} w treści.")
    if pominieci:
        t.append("Powiedz człowiekowi, kto nie dostanie maila i dlaczego.")
    return " ".join(t)


# --- po kliknięciu --------------------------------------------------------------------------------------------------------


def wyslij(p: Praca, a: dict) -> str:
    """Jeden mail z karty (woła to karta_zbiorcza.wykonaj, pozycja po pozycji)."""
    m = a.get("_mail")
    if not isinstance(m, dict):
        raise BladPamieci("seria maili wychodzi tylko z karty; wywołaj narzędzie z listą")
    if not m.get("jeszcze_raz"):
        for x in _dawne(p.gdzie.osoba, NIEDAWNO):
            if x.argumenty.get("_odcisk") == a.get("_odcisk") and x.stan == szkice.WYKONANY:
                raise BladPamieci("ten sam mail wyszedł już z innej karty, więc nie wysyłam go drugi raz")
    try:
        narzedzia_poczty._konto(m)
    except BladPamieci as e:  # skrzynki już nie ma: ten sam powód dla każdego następnego
        raise karta_zbiorcza.WszystkieTakSamo(e) from None
    argumenty = {**m, "temat": a["temat"], "tresc": a["tresc"]}
    for proba in (1, 2):
        try:
            return narzedzia_poczty.wyslij(p, argumenty)
        except konta.BladSkrzynki as e:
            if e.krok != "poczekaj" or proba == 2:
                raise karta_zbiorcza.WszystkieTakSamo(e) from None
            time.sleep(PRZERWA)
        except NieWiadomo:
            raise
        except BladPamieci as e:  # skrzynka wysłała już, ile wolno: następne też odpadną
            if limit_dostawcy(str(e)) is None:
                raise
            raise karta_zbiorcza.WszystkieTakSamo(e) from None
    raise AssertionError  # pętla zawsze kończy się wynikiem albo błędem


# --- narzędzie ------------------------------------------------------------------------------------------------------------

_LISTA_TEKSTOW = {"type": "array", "items": {"type": "string"}}
_DANE = {
    "type": "object",
    "properties": {
        "kolumny": _LISTA_TEKSTOW,
        "wiersze": {"type": "array", "items": {"type": "array", "items": {"type": ["string", "number", "null"]}}},
    },
    "required": ["kolumny", "wiersze"],
}


def narzedzie(**opcje: Any):
    from openkamil.narzedzia import Narzedzie

    return Narzedzie(
        NAZWA,
        "Wyślij wielu osobom maile, każdej z jej danymi i jej załącznikiem, z listy w Excelu, CSV albo w rozmowie "
        "(rozliczenia, przypomnienia o płatności, zaproszenia, umowy do podpisu). W temacie, treści i nazwach "
        "załączników {Nazwa kolumny} to dane z wiersza tej osoby, więc niczego nie przepisujesz. Zlecona "
        "wysyłka idzie od razu; gdy zlecenie nie kazało wysłać albo nie mówiło do kogo, człowiek dostaje jedną kartę na "
        "całą serię. Kto już dostał, tego pominę sam: podawaj zawsze całą listę.",
        {
            "temat": ("string", True, "temat, może mieć pola, np. Rozliczenie {Miesiąc}"),
            "tresc": (
                "string",
                True,
                "treść z polami {Nazwa kolumny}; podpis skrzynki dopisze się sam. Z polem pozycja także {lista} (wiersze "
                "tej osoby), {ile} i {suma: Kwota}",
            ),
            "lista": ("string", False, "plik z listą (Excel albo CSV), nazwa z plików zlecenia"),
            "arkusz": ("string", False, "nazwa arkusza, gdy jest ich kilka"),
            "dane": (_DANE, False, "lista z rozmowy zamiast pliku"),
            "wiersze": ("string", False, "tylko te wiersze listy (numery z plik_czytaj), np. 2:15 albo 3, 7"),
            "do": ("string", False, "kolumna z adresami, np. {E-mail}; bez tego znajdę ją sam"),
            "dw": ("string", False, "do wiadomości: adres albo {kolumna}"),
            "udw": ("string", False, "ukryta kopia: adres albo {kolumna}"),
            "zalaczniki": (
                _LISTA_TEKSTOW,
                False,
                "pliki zlecenia: własny plik osoby po nazwie z polem, np. Rozliczenie {Firma}.pdf (takie serie robi "
                "dokumenty_seria), albo zwykła nazwa, gdy plik jest dla wszystkich",
            ),
            "pozycja": (
                "string",
                False,
                "gdy jedna osoba ma na liście kilka wierszy, a ma dostać jeden mail: jak wygląda jeden wiersz, np. "
                "- {Nr faktury}, {Kwota}, termin {Termin}",
            ),
            "moze_byc_puste": (
                _LISTA_TEKSTOW,
                False,
                "kolumny, które mogą być puste; inaczej taka osoba jest pominięta",
            ),
            "wspolne_pliki": (
                "boolean",
                False,
                "true: ten sam plik z polem może dostać kilka osób, np. z jednej firmy",
            ),
            "jeszcze_raz": ("boolean", False, "true: osoba wyraźnie chce wysłać drugi raz to, co już wyszło"),
            "szkic_w_skrzynce": ("boolean", False, "true: tylko zapisz szkice w skrzynce, nic nie wysyłaj"),
            "skrzynka": ("string", False, ktora.OPIS_POLA),
        },
        wyslij,
        "Jeden mail do jednej osoby albo ta sama treść do kilku naraz to poczta_wyslij. Nie rób serii wieloma "
        "wywołaniami poczta_wyslij. Napisz, że maile wyszły, dopiero gdy mówi to wynik; „czeka na zgodę” znaczy, że nic jeszcze nie wyszło.",
        podglad=podglad,
        razem=razem,
        wraca=False,
        skutek=_skutek_serii,
        w_zakresie="wysyłać maile",
        jak=JAK,
        dzialanie=_dzialanie,
        pozniej=True,
        powtarzalne=True,  # powtórki rozstrzyga podgląd, osoba po osobie: po awarii idą tylko brakujące maile
        **opcje,
    )
