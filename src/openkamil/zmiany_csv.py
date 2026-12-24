"""Zmiany w pliku CSV: te same co w Excelu (komórki, wiersze, podmiana tekstu, przeliczenie), a zapis zostaje człowieka.

Na chwilę robimy z CSV skoroszyt, w którym liczby i daty dają się liczyć, zmieniamy go tym samym kodem co Excela i
zapisujemy z powrotem: ten sam znak między polami, cudzysłowy, kodowanie i zapis dat oraz liczb."""

from __future__ import annotations

import re
import tempfile
from dataclasses import replace
from datetime import date, time
from decimal import Decimal
from itertools import groupby
from pathlib import Path
from typing import Any

from openkamil import arkusz_wyniki, zapis_danych, zmiany_arkusza
from openkamil.pamiec import BladPamieci
from openkamil.zapis_danych import Kolumna, Pole, Tekstowa

MAX_ROZMIAR = 2 * 1024 * 1024
ARKUSZ = "Dane"
_NIECZYTELNE = re.compile(r"[\ufffd\x00-\x08\x0b\x0c\x0e-\x1f]")
BEZ_WYGLADU = (
    "CSV trzyma sam tekst, więc nie ma w nim kolorów ani notatek. Dopisz uwagę w nowej kolumnie (komorki i wartosc) albo "
    "zrób z niego arkusz Excela (xlsx_utworz) i zaznacz w nim"
)
_PROGRAMEM = (
    "zmień go programem (kod_uruchom), z tym samym zapisem dat, liczb i kodowaniem, i oddaj wynik (plik_wyslij)"
)


def _liczona(k: Kolumna) -> bool:
    """Czy wartości kolumny można na chwilę zamienić na liczby albo daty i wrócić do tego samego tekstu."""
    if k.rodzaj not in ("n", "d") or not k.pewna:
        return False
    for klucz, zapisy in k.zapisy.items():
        if klucz[0] != k.rodzaj or klucz[-1]:  # procent i strefa czasu zostają tekstem
            return False
        if klucz[0] == "n" and any(zapis_danych.odczytaj(t, k.z).szerokosci for t in zapisy):  # kod z zerem z przodu
            return False
    return True


def _liczy(z: dict) -> bool:
    """Zmiana, która liczy albo porównuje wartości; podmiana tekstu szuka w tym, co człowiek widzi w pliku."""
    return any(z.get(k) not in (None, "", []) for k in ("przelicz", "wiersze_gdzie")) or any(
        isinstance(x, str) and x.startswith("=")
        for x in (z.get("wartosc"), *(x for w in z.get("wiersze") or [] if isinstance(w, list) for x in w))
    )


def zmien(plik: Path, cel: Path, zmiany: list[dict]) -> tuple[list[str], list[str]]:
    """Zrób zmiany po kolei i zapisz do `cel`. Zwraca opisy zmian i uwagi. Gdy któraś się nie uda, pliku nie ma."""
    if any(z.get("kolor") or z.get("komentarz") for z in zmiany):
        raise BladPamieci(BEZ_WYGLADU)
    if plik.stat().st_size > MAX_ROZMIAR:
        raise BladPamieci(f"„{plik.name}” jest za duży na zmiany po komórkach; {_PROGRAMEM}")
    t = zapis_danych.czytaj_csv(plik)
    if any(_NIECZYTELNE.search(x) for w in t.wiersze for x in w):
        raise BladPamieci(f"„{plik.name}” ma znaki, których nie da się odczytać bez zgadywania; {_PROGRAMEM}")
    kolumny = [
        zapis_danych.kolumna([w[k] for w in t.wiersze[t.dane_od :] if k < len(w)], "." if t.znak == "," else ",")
        for k in range(t.szerokosc)
    ]
    opisy: list[str] = []
    uwagi: list[str] = []
    for liczy, grupa in groupby(zmiany, _liczy):
        t = _krok(t, kolumny, list(grupa), liczy, opisy, uwagi)
    return opisy, uwagi + zapis_danych.zapisz_csv(t, cel)


def _krok(
    t: Tekstowa, kolumny: list[Kolumna], zmiany: list[dict], liczy: bool, opisy: list[str], uwagi: list[str]
) -> Tekstowa:
    from openpyxl import Workbook, load_workbook

    liczone = {k for k, kol in enumerate(kolumny) if liczy and _liczona(kol)}
    wb = Workbook()
    ws = wb.active
    ws.title = ARKUSZ
    for i, w in enumerate(t.wiersze):
        for k, x in enumerate(w):
            if not x:
                continue
            c = ws.cell(i + 1, k + 1)
            klucz = zapis_danych.odczytaj(x, kolumny[k].z).klucz if k in liczone else ("",)
            if i >= t.dane_od and k in liczone and klucz[0] == kolumny[k].rodzaj:
                c.value = zapis_danych.wartosc(klucz)
            else:
                c.value, c.data_type = x, "s"  # „=…” z pliku to tekst, nie formuła
    with tempfile.TemporaryDirectory(prefix="csv-") as folder:
        arkusz, gotowy = Path(folder) / "dane.xlsx", Path(folder) / "gotowe.xlsx"
        wb.save(arkusz)
        nowe_opisy, s = zmiany_arkusza.zrob(arkusz, gotowy, zmiany, od=len(opisy) + 1, zapis_kolumn=False)
        uwagi += s.uwagi
        ark = s.arkusz(ARKUSZ)
        skad = {n: i for i in range(len(t.wiersze)) if (n := s.teraz(ark, i + 1)) is not None}
        if uwaga := arkusz_wyniki.przelicz(gotowy, od_nowa=True):
            uwagi.append(uwaga.replace(gotowy.name, "formuły"))
        wb = load_workbook(gotowy)
        formuly = [c.coordinate for w in wb[ARKUSZ].iter_rows() for c in w if c.data_type == "f"]
        przed, po = (load_workbook(x, data_only=True)[ARKUSZ] for x in (arkusz, gotowy))
        if zle := [a for a in formuly if po[a].value is None]:
            raise BladPamieci(
                f"CSV trzyma same wartości, a formuły w {zle[0]} nie umiem policzyć. Podaj gotową wartość. Pliku nie "
                "zapisałem, podaj wszystkie zmiany jeszcze raz"
            )
        if formuly:
            uwagi.append("CSV trzyma same wartości, więc formuły są w nim policzonymi wynikami.")
        wiersze = []
        szer = max((c.column for w in po.iter_rows() for c in w if c.value is not None), default=0)
        for n in range(1, max(po.max_row, *skad, 1) + 1):
            stary = t.wiersze[skad[n]] if n in skad else None
            nowy = []
            for k in range(max(szer, t.szerokosc)):
                v = po.cell(n, k + 1).value
                if stary is not None and k < len(stary) and v == przed.cell(skad[n] + 1, k + 1).value:
                    nowy.append(stary[k])  # nietknięta komórka: znak w znak jak była
                else:
                    nowy.append(_tekst(v, kolumny[k] if k < len(kolumny) else None))
            # Krótszy wiersz (tytuł nad tabelą, pusta linia) zostaje krótszy.
            ile = max((k + 1 for k, x in enumerate(nowy) if x), default=0)
            krotszy = stary is not None and len(stary) < t.szerokosc
            wiersze.append(nowy[: max(ile, len(stary or []))] if krotszy else nowy)
    opisy += [x.replace(f"{ARKUSZ}!", "").removeprefix(f"{ARKUSZ}: ") for x in nowe_opisy]
    return replace(t, wiersze=wiersze, dane_od=min(t.dane_od, len(wiersze)))


def _tekst(v: Any, kolumna: Kolumna | None) -> str:
    """Nowa wartość zapisana tak jak reszta jej kolumny."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "PRAWDA" if v else "FAŁSZ"
    if isinstance(v, str):
        return v
    if isinstance(v, date):
        klucz = Pole(v, "").klucz
        zwykly = f"{klucz[1]}" + (f" {klucz[2]}" if klucz[2] != time() else "")
    elif isinstance(v, int | float):
        liczba = round(Decimal(repr(v)), 10).normalize()
        klucz = ("n", liczba, "")
        zwykly = f"{liczba:f}".replace(".", kolumna.ulamek if kolumna else ".")
    else:
        return str(v)
    if kolumna is None:
        return zwykly
    if byly := kolumna.zapisy.get(klucz):
        return str(byly.most_common(1)[0][0])
    return (kolumna.zapisz(klucz) if kolumna.rodzaj == klucz[0] and kolumna.pewna else None) or zwykly
