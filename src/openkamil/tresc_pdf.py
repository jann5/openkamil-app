"""Treść PDF-a dla modelu, strona po stronie, także ze stron, które są tylko obrazem (skan, zdjęcie kartki).

Droga wybiera się sama i wynik mówi, która to była:
- tekst zapisany w pliku,
- na Macu tekst odczytany z obrazu na miejscu (tekst_skanu), z listą liczb do sprawdzenia przez człowieka,
- tekst, który pod obraz włożył program skanera albo kserokopiarki: bywa z błędami, więc na Macu czytamy obraz sami, a
  gdzie się nie da, zostaje z ostrzeżeniem,
- tam, gdzie tego nie ma (serwer zespołu na Linuksie), obejrzenie strony przez model.
Obrazy na stronie, która ma też zwykły tekst (wklejony skan, zrzut tabeli), dostają treść pod tekstem swojej strony.
"""

from __future__ import annotations

import logging
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from openkamil import obrazy_na_stronach, obrazy_w_tresci, tekst_skanu
from openkamil.pamiec import BladPamieci

log = logging.getLogger(__name__)

CZAS_S = 40  # czytania skanu na jedno wywołanie; reszta w następnym, od tego samego miejsca
MALO_TEKSTU = 150  # znaków; tyle zostawia na skanie program skanera („Zeskanowano aplikacją…”) albo numer strony
_LITERY = frozenset("abcdefghijklmnopqrstuvwxyząćęłńóśźż")  # języków, które zna nasz odczyt
MAX_MIEJSC = 25  # niepewnych miejsc wypisanych w jednym wyniku


@dataclass
class Tresc:
    tekst: str
    calosc: bool = True  # False: dalszych stron skanu jeszcze nie przeczytałem
    skany: list[int] = field(default_factory=list)  # wszystkie strony, które są obrazem
    odczytane: dict[int, tuple[int, tekst_skanu.Strona]] = field(default_factory=dict)  # strona -> (od znaku, odczyt)
    bez_tekstu: list[int] = field(default_factory=list)  # strony, które trzeba obejrzeć
    z_programu: list[int] = field(default_factory=list)  # strony, na których został tekst z programu skanera
    obrazy: obrazy_w_tresci.Odczytane = field(default_factory=obrazy_w_tresci.Odczytane)  # na stronach z tekstem
    z_obrazem: list[int] = field(default_factory=list)  # strony z tekstem i z obrazem, którego nikt nie odczytał


def zakresy(n: list[int]) -> str:
    """[1, 2, 3, 7] -> "1-3, 7"."""
    grupy: list[list[int]] = []
    for i in n:
        if grupy and i == grupy[-1][-1] + 1:
            grupy[-1].append(i)
        else:
            grupy.append([i])
    return ", ".join(str(g[0]) if len(g) == 1 else f"{g[0]}-{g[-1]}" for g in grupy)


def strony_obrazu(p: Path, teksty: Mapping[int, str]) -> tuple[list[int], list[int]]:
    """Strony, których treść jest obrazem. `teksty`: numer strony (od 1) -> tekst zapisany w pliku.

    Pierwsza lista: do odczytania z obrazu. Druga: skany z niewidocznym tekstem, który dołożył program skanera; są też na
    pierwszej, chyba że to język, którego nasz odczyt nie zna, bo tam tekst z programu jest lepszy."""
    return _podzial(teksty, obrazy_na_stronach.przejrzyj(p, _z_tekstem(teksty)))


def _z_tekstem(teksty: Mapping[int, str]) -> list[int]:
    return [n for n, t in teksty.items() if len(t) >= 5]


def _podzial(teksty: Mapping[int, str], strony: Mapping[int, obrazy_na_stronach.Strona]) -> tuple[list[int], list[int]]:
    obrazy = {n: not s.widac for n, s in strony.items() if s.obraz}  # True: nie widać na nim zapisanego tekstu
    puste = set(teksty) - set(_z_tekstem(teksty)) | {n for n in obrazy if len(teksty[n]) < MALO_TEKSTU}
    warstwa = sorted(n for n, sam in obrazy.items() if sam and n not in puste)
    return sorted(puste | {n for n in warstwa if not _obcy(teksty[n])}), warstwa


def _obcy(t: str) -> bool:
    litery = [z for z in t.casefold() if z.isalpha()]
    return sum(z not in _LITERY for z in litery) > 0.01 * len(litery)


def zloz(p: Path, teksty: list[str], do_znaku: int, wstep: str = "", *, skany: bool = True) -> Tresc:
    """Treść od początku co najmniej do znaku `do_znaku`. Stronę skanu czytam dopiero, gdy przychodzi na nią kolej, więc
    długi skan idzie po kawałku, a znaki liczą się tak samo w każdym wywołaniu."""
    numerowane = dict(enumerate(teksty, 1))
    przejrzane = obrazy_na_stronach.przejrzyj(p, _z_tekstem(numerowane))
    do_odczytu, warstwa = _podzial(numerowane, przejrzane)
    t = Tresc(wstep, skany=do_odczytu)
    czytac = list(do_odczytu) if skany and tekst_skanu.mozna() else []
    zostaje = [n for n in {*do_odczytu, *warstwa} if n not in czytac]  # te mają tylko to, co jest w pliku
    t.bez_tekstu, t.z_programu = _podziel(zostaje, warstwa)
    koniec = time.monotonic() + CZAS_S
    odczyt = tekst_skanu.strony(p, czytac, koniec)
    czesci, dlugosc = [wstep], len(wstep)
    with tempfile.TemporaryDirectory(prefix="obrazy-") as katalog:
        obok = _Obok(p, przejrzane, {*do_odczytu, *warstwa}, t, obrazy_w_tresci.Czytnik(Path(katalog), koniec))
        for i, zapisany in enumerate(teksty, 1):
            naglowek, tresc = f"[strona {i}]\n", zapisany
            if i in czytac and i not in zostaje:
                if dlugosc > do_znaku:
                    t.calosc = False
                    break
                try:
                    s = next(odczyt, None)
                except tekst_skanu.BladOdczytu as e:
                    log.warning("skan %s, strona %d: %s", p.suffix, i, e)
                    zostaje += [n for n in czytac if n >= i]
                    t.bez_tekstu, t.z_programu = _podziel(zostaje, warstwa)
                else:
                    if s is None:  # skończył się czas
                        t.calosc = False
                        break
                    t.odczytane[i] = (dlugosc, s)
                    # dopisek skanera zostaje, a jego własny odczyt tej samej strony zastępujemy, jeśli coś na niej widzimy
                    tresc = "\n".join(x for x in ("" if i in warstwa and len(s.tekst) >= 5 else zapisany, s.tekst) if x)
            elif skany:
                try:
                    tresc = obok.dopisz(i, tresc, dlugosc + len(naglowek), chce=dlugosc <= do_znaku)
                except obrazy_w_tresci.BrakCzasu:
                    t.calosc = False
                    break
            czesci.append(naglowek + tresc + ("\n\n" if i < len(teksty) else ""))
            dlugosc += len(czesci[-1])
    t.tekst = "".join(czesci)
    return t


class _Obok:
    """Treść obrazów, które leżą na stronie obok zwykłego tekstu."""

    def __init__(
        self,
        p: Path,
        strony: Mapping[int, obrazy_na_stronach.Strona],
        skany: set[int],
        t: Tresc,
        czytnik: obrazy_w_tresci.Czytnik,
    ):
        self.t, self.czytnik, self.wolno = t, czytnik, tekst_skanu.mozna()
        self.kolej: list[tuple[int, obrazy_w_tresci.Obrazek]] = []
        byly = set()
        for nr, s in strony.items():
            for o in (obrazy_na_stronach.obrazek(p, nr, m) for m in s.miejsca if nr not in skany):
                if o.klucz not in byly:  # to samo logo albo tło na każdej stronie
                    byly.add(o.klucz)
                    self.kolej.append((nr, o))

    def dopisz(self, strona: int, tresc: str, od: int, *, chce: bool) -> str:
        """Tekst strony razem z jej obrazami. `chce` False: ta strona jest już za kawałkiem, o który ktoś prosi."""
        czesci, nowe, bez = [tresc], {}, False
        dlugosc = od + len(tresc)
        for k, (nr, o) in enumerate(self.kolej):
            if nr != strona:
                continue
            s = None
            if self.wolno:
                if not chce and not obrazy_w_tresci.znany(o):
                    raise obrazy_w_tresci.BrakCzasu
                try:
                    s = self.czytnik.strona(o, [x for _, x in self.kolej[k + 1 :]])
                except tekst_skanu.BladOdczytu as e:
                    log.warning("obraz na stronie %d: %s", nr, e)
                    self.wolno = False
                except BladPamieci:
                    bez = True
            if not self.wolno:
                bez = True
            if s is not None:
                opis = "\n" + "\n".join(filter(None, obrazy_w_tresci.opisz(k + 1, o, s)))
                czesci.append(opis)
                nowe[k + 1] = (dlugosc, dlugosc + len(opis), s)
                dlugosc += len(opis)
        self.t.obrazy.obrazy |= nowe  # dopiero teraz: gdy zabraknie czasu, tej strony jeszcze w treści nie ma
        if bez:
            self.t.z_obrazem.append(strona)
        return "".join(czesci)


def _podziel(numery: list[int], warstwa: list[int]) -> tuple[list[int], list[int]]:
    """(bez tekstu, z tekstem z programu skanera)"""
    return sorted(n for n in numery if n not in warstwa), sorted(n for n in numery if n in warstwa)


def z_programu(numery: list[int]) -> str:
    return (
        f"Strony {zakresy(numery)} to skan, a ich tekst dołożył program skanera i bywa w nim błąd. Kwoty, numery i daty, "
        f"od których coś zależy, sprawdź na obrazie: plik_podglad ze strony=[{numery[0]}] i tak po jednej."
    )


def uwagi(t: Tresc, od: int, do: int, stron: int) -> str:
    """Skąd jest ten kawałek treści, co w nim jest niepewne i co zrobić ze stronami bez tekstu. Na początek wyniku."""
    linie = []
    tu = {i: s for i, (gdzie, s) in t.odczytane.items() if gdzie < do and gdzie + len(s.tekst) + 20 > od}
    if tu:
        linia = (
            f"UWAGA: strony {zakresy(sorted(tu))} to skan. Tekst jest odczytany z obrazu {tekst_skanu.gdzie()}, każda strona dwa razy, "
            "„|” rozdziela kolumny."
        )
        if any(not s.po_polsku for s in tu.values()):
            linia += " Ten system nie zna polskiego, więc polskie litery mogą być złe."
        if miejsca := tekst_skanu.do_sprawdzenia(tu.values()):
            linia += (
                f" Niepewne miejsca ({len(miejsca)}): {'; '.join(miejsca[:MAX_MIEJSC])}"
                + ("; i dalsze, oznaczone w tekście" if len(miejsca) > MAX_MIEJSC else "")
                + f". Obejrzyj te strony w powiększeniu (plik_podglad ze strony=[{min(_gdzie(tu))}] i tak po jednej), a "
                "czego dalej nie widać na pewno, pokaż człowiekowi z numerem strony. Nie wybieraj cyfry po cichu."
            )
        else:
            linia += " Odczyty liczb się zgadzają."
        puste = [i for i, s in tu.items() if len(s.tekst) < 5]
        if puste:
            linia += f" Na stronach {zakresy(puste)} nie ma czytelnego druku: obejrzyj je (plik_podglad)."
        linie.append(linia + " Podpisy, pieczątki i pismo ręczne pokaże plik_podglad.")
    if t.z_programu:
        linie.append(f"UWAGA: {z_programu(t.z_programu)}")
    if t.bez_tekstu:
        ktore = "cały PDF" if len(t.bez_tekstu) == stron else f"strony {zakresy(t.bez_tekstu)}"
        linie.append(
            f"UWAGA: {ktore} bez warstwy tekstu (skan albo obraz), stron w pliku: {stron}. Obejrzyj je jako obraz: "
            f"plik_podglad ze strony={t.bez_tekstu[:6]} (plik z dysku najpierw zaimportuj: dysk_otworz z importuj). Kwoty, "
            "numery i daty czytaj z jednej strony naraz, wtedy jest duża, a nieczytelne pokaż człowiekowi z numerem "
            "strony, zamiast zgadywać."
        )
    if t.z_obrazem:
        linie.append(
            f"UWAGA: na stronach {zakresy(t.z_obrazem)} obok tekstu są obrazy, których treści tu nie ma. Obejrzyj je: "
            f"plik_podglad ze strony=[{t.z_obrazem[0]}] i tak po jednej (plik z dysku najpierw zaimportuj: dysk_otworz z "
            "importuj). Jeśli to skan, zrzut ekranu albo tabela, należą do treści."
        )
    return "".join(x + "\n" for x in linie) + t.obrazy.uwagi(od, do)


def _gdzie(strony: dict[int, tekst_skanu.Strona]) -> list[int]:
    return [i for i, s in strony.items() if tekst_skanu.watpliwosci(s)] or list(strony)
