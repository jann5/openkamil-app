"""Sprawdzenie i czyszczenie arkusza XLSX albo CSV. Bez --zapisz tylko raport; oryginał zostaje bez zmian.

Użycie: python porzadek.py plik.xlsx [--zapisz czysty.xlsx] [--bez-powtorek]
"""

import argparse
import csv
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook

LICZBA = re.compile(r"-?\d{1,3}(?:[ \u00a0]\d{3})+(?:,\d+)?|-?\d+(?:[.,]\d+)?")
# Nagłówki kolumn, w których cyfry to oznaczenie, nie liczba.
KOD = re.compile(r"nip|regon|pesel|krs|tel|kod|konto|iban|numer|\bnr\b|indeks|ean|sku|symbol|\bid\b", re.I)


def liczba(t):
    if not LICZBA.fullmatch(t):
        return None
    c = re.sub(r"[ \u00a0]", "", t)
    if re.match(r"-?0\d", c) or len(re.sub(r"\D", "", c)) > 15 or re.fullmatch(r"-?\d{1,3}\.\d{3}", c):
        return None  # kod z zerem na początku, za długi numer albo „1.234” (nie wiadomo, czy to tysiące)
    c = c.replace(",", ".")
    return float(c) if "." in c else int(c)


def data(t):
    if m := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", t):
        r, mies, d = map(int, m.groups())
    elif m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", t):  # polski zapis: dzień.miesiąc.rok
        d, mies, r = map(int, m.groups())
    else:
        return None
    try:
        return date(r, mies, d)
    except ValueError:
        return None


def wczytaj(sciezka):
    if sciezka.suffix.lower() != ".csv":
        return load_workbook(sciezka)
    surowe = sciezka.read_bytes()
    try:
        tekst = surowe.decode("utf-8-sig")
    except UnicodeDecodeError:
        tekst = surowe.decode("cp1250", "replace")
    pierwsza = tekst.split("\n", 1)[0]
    wb = Workbook()
    for w in csv.reader(tekst.splitlines(), delimiter=max(";,\t", key=pierwsza.count)):
        wb.active.append(w)
    return wb


def przejrzyj(ws, bez_powtorek):
    """Poprawia arkusz w pamięci i zwraca, co zmieniono."""
    ile, daty_niepewne = Counter(), 0
    naglowki = {c.column: str(c.value or "") for c in ws[1]} if ws.max_row else {}
    for wiersz in ws.iter_rows():
        for c in wiersz:
            if not isinstance(c.value, str) or c.data_type == "f":
                continue
            t = re.sub(r"[ \u00a0]{2,}", " ", c.value.replace("\u200b", "")).strip()
            if t != c.value:
                ile["zbędne spacje"] += 1
                c.value = t or None
            if not t or c.row == 1 or KOD.search(naglowki.get(c.column, "")):
                continue
            if (n := liczba(t)) is not None:
                ile["liczby zapisane jako tekst"] += 1
                c.value = n
                if c.number_format == "@":
                    c.number_format = "General"
            elif (d := data(t)) is not None:
                ile["daty zapisane jako tekst"] += 1
                c.value, c.number_format = d, "yyyy-mm-dd"
            elif re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", t):
                daty_niepewne += 1
    formuly = any(c.data_type == "f" for w in ws.iter_rows() for c in w)
    puste, powtorki, widziane = [], [], {}
    for nr, w in enumerate(ws.iter_rows(values_only=True), 1):
        if all(x is None or x == "" for x in w):
            puste.append(nr)
        elif w in widziane:
            powtorki.append((nr, widziane[w]))
        else:
            widziane[w] = nr
    usun = puste + ([nr for nr, _ in powtorki] if bez_powtorek else [])
    if usun and (formuly or ws.merged_cells.ranges):
        print(
            "  UWAGA: są formuły albo scalone komórki, więc wierszy nie usuwam (adresy w formułach by się rozjechały)"
        )
        usun = []
    for nr in sorted(usun, reverse=True):
        ws.delete_rows(nr)
    ile["usunięte wiersze"] = len(usun)
    return ile, puste, powtorki, daty_niepewne


def sumy(ws):
    wynik = {}
    for kol in ws.iter_cols(min_row=2):
        liczby = [c.value for c in kol if isinstance(c.value, (int, float)) and not isinstance(c.value, bool)]
        if liczby:
            wynik[str(ws.cell(1, kol[0].column).value or kol[0].column_letter)] = round(sum(liczby), 2)
    return wynik


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("plik", type=Path)
    a.add_argument("--zapisz", type=Path)
    a.add_argument("--bez-powtorek", action="store_true")
    o = a.parse_args()
    if o.zapisz and o.zapisz.resolve() == o.plik.resolve():
        a.error("zapisz do innego pliku, żeby oryginał został")
    start = datetime.now()
    wb = wczytaj(o.plik)
    for ws in wb.worksheets:
        print(f"Arkusz „{ws.title}”: {ws.max_row} wierszy, {ws.max_column} kolumn")
        przed = sumy(ws)
        ile, puste, powtorki, niepewne = przejrzyj(ws, o.bez_powtorek)
        print(f"  puste wiersze: {len(puste)}")
        print(f"  powtórzone wiersze: {len(powtorki)}", *(f"[{a} = {b}]" for a, b in powtorki[:15]))
        for co, n in ile.items():
            if n:
                print(f"  {co}: {n}")
        if niepewne:
            print(f"  daty niejednoznaczne (np. 03/04/2026), bez zmian: {niepewne}")
        print(f"  sumy przed: {przed}\n  sumy po:    {sumy(ws)}")
    if o.zapisz:
        o.zapisz.parent.mkdir(parents=True, exist_ok=True)
        wb.save(o.zapisz.with_suffix(".xlsx"))
        print(f"Zapisane: {o.zapisz.with_suffix('.xlsx')} ({(datetime.now() - start).total_seconds():.1f} s)")
    else:
        print("To tylko raport. Czystą kopię zapisze --zapisz nazwa.xlsx")


if __name__ == "__main__":
    main()
