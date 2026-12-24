"""Zestawienie faktur w Excelu ze sprawdzeniem kwot, NIP-ów i powtórzeń.

Użycie: python zestaw.py faktury.json wynik.xlsx
"""

import json
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties

POLA = ("numer", "data", "sprzedawca", "nip", "netto", "vat", "brutto", "waluta", "termin", "plik", "uwagi")
KWOTY = ("netto", "vat", "brutto")
NAGLOWKI = dict(
    zip(
        POLA,
        "Numer|Data|Sprzedawca|NIP|Netto|VAT|Brutto|Waluta|Termin płatności|Plik|Uwagi".split("|"),
        strict=True,
    )
)
ZAWSZE = ("numer", "data", "sprzedawca", *KWOTY, "waluta")  # resztę kolumn tylko wtedy, gdy coś w nich jest
WYMAGANE = ("numer", "data", "sprzedawca", "brutto")


def kwota(t):
    t = str(t if t is not None else "").replace("\u00a0", "").replace(" ", "").replace("zł", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def nip_ok(nip):
    c = "".join(z for z in str(nip) if z.isdigit())
    if len(c) != 10:
        return False
    return sum(int(a) * b for a, b in zip(c, (6, 5, 7, 2, 3, 4, 5, 6, 7), strict=False)) % 11 == int(c[9])


def dzien(t):
    try:
        return date.fromisoformat(str(t)[:10])
    except ValueError:
        return None


def waluta(f):
    return str(f.get("waluta") or "PLN").strip().upper().replace('"', "")


def sprawdz(faktury):
    problemy = [[] for _ in faktury]
    widziane = {}
    for i, f in enumerate(faktury):
        p = problemy[i]
        p += [f"brak pola: {x}" for x in WYMAGANE if not str(f.get(x) or "").strip()]
        k = {x: kwota(f.get(x)) for x in KWOTY}
        p += [f"nieczytelna kwota {x}: {f[x]}" for x in KWOTY if f.get(x) and k[x] is None]
        if None not in k.values() and abs(k["netto"] + k["vat"] - k["brutto"]) > Decimal("0.02"):
            p.append(f"netto + VAT = {k['netto'] + k['vat']}, a brutto to {k['brutto']}")
        nip = "".join(z for z in str(f.get("nip") or "").upper() if z.isalnum()).removeprefix("PL")
        if nip and nip[:1].isdigit() and not nip_ok(nip):
            p.append("NIP ma złą cyfrę kontrolną")
        p += [
            f"data nie jest w formacie RRRR-MM-DD: {f[x]}" for x in ("data", "termin") if f.get(x) and not dzien(f[x])
        ]
        klucz = (str(f.get("numer") or "").replace(" ", "").upper(), nip or str(f.get("sprzedawca") or "").lower())
        if klucz[0] and klucz in widziane:
            p.append(f"ta sama faktura co w pozycji {widziane[klucz] + 1}")
        widziane.setdefault(klucz, i)
    return problemy


def zapisz(faktury, problemy, cel):
    wb = Workbook()
    ws = wb.active
    ws.title = "Faktury"
    pola = [x for x in POLA if x in ZAWSZE or any(str(f.get(x) or "").strip() for f in faktury)]
    ws.append(["Lp.", *(NAGLOWKI[x] for x in pola), "Do sprawdzenia"])
    for i, f in enumerate(faktury):
        wiersz = [i + 1]
        for x in pola:
            if x in KWOTY:
                k = kwota(f.get(x))
                wiersz.append(k if k is not None else f.get(x))
            elif x in ("data", "termin"):
                wiersz.append(dzien(f.get(x)) or f.get(x))
            elif x == "waluta":
                wiersz.append(waluta(f))
            else:
                wiersz.append(None if f.get(x) is None else str(f[x]))
        ws.append([*wiersz, "; ".join(problemy[i])])
        for c in ws[i + 2]:
            if c.data_type == "f":
                c.data_type = "s"  # tekst z faktury zaczynający się od „=” to nie formuła
        if problemy[i]:
            for c in (ws.cell(i + 2, 1), ws.cell(i + 2, ws.max_column)):
                c.fill = PatternFill("solid", fgColor="FFF2CC")
    sumy = defaultdict(lambda: dict.fromkeys(KWOTY, Decimal(0)))
    for f in faktury:
        for x in KWOTY:
            sumy[waluta(f)][x] += kwota(f.get(x)) or 0
    ostatni = ws.max_row
    ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ostatni}"
    litera = {x: get_column_letter(n) for n, x in enumerate(pola, 2)}
    for w in sorted(sumy):
        nr = ws.max_row + 1
        ws.cell(nr, 2, f"Razem {w}")
        for x in KWOTY:
            waluty = f"${litera['waluta']}$2:${litera['waluta']}${ostatni}"
            ws[f"{litera[x]}{nr}"] = f'=SUMIF({waluty},"{w}",{litera[x]}$2:{litera[x]}${ostatni})'
    wyglad(ws, pola, ostatni)
    wb.save(cel)
    return sumy


def wyglad(ws, pola, ostatni):
    linia = Side(style="thin", color="D0D5DD")
    for wiersz in ws.iter_rows():
        for c, x in zip(wiersz, ("lp", *pola, "sprawdz"), strict=True):
            naglowek, suma = c.row == 1, c.row > ostatni
            c.font = Font(name="Calibri", size=11, bold=naglowek or suma)
            c.border = Border(bottom=linia, top=Side(style="medium", color="667085") if c.row == ostatni + 1 else None)
            gdzie = "right" if x in KWOTY else "center" if x in ("lp", "data", "termin", "waluta") else "left"
            c.alignment = Alignment(horizontal=gdzie, vertical="center" if naglowek else "top", wrap_text=not suma)
            if naglowek or suma:
                c.fill = PatternFill("solid", fgColor="EEF1F5")
            elif x in ("data", "termin"):
                c.number_format = "dd.mm.yyyy"
            if x in KWOTY:
                c.number_format = "#,##0.00"
    waskie = {"lp": 5, "waluta": 10} | dict.fromkeys(("data", *KWOTY), 13) | {"termin": 18}
    najwiecej = {"sprzedawca": 30, "numer": 22, "plik": 24, "uwagi": 32, "sprawdz": 34}
    for kol, x in enumerate(("lp", *pola, "sprawdz"), 1):
        # + 3, bo w nagłówku stoi jeszcze strzałka filtra
        dlugosc = 3 + max(len(str(c.value or "")) for (c,) in ws.iter_rows(max_row=ostatni, min_col=kol, max_col=kol))
        ws.column_dimensions[get_column_letter(kol)].width = waskie.get(x) or min(najwiecej.get(x, 18), dlugosc)
    ws.freeze_panes = "A2"
    ws.print_title_rows = "1:1"
    ws.page_setup.orientation, ws.page_setup.paperSize = "landscape", 9
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as f:
        faktury = json.load(f)
    if not isinstance(faktury, list) or not faktury:
        sys.exit('Plik ma zawierać listę faktur, np. [{"numer": "FV 1/2026", "brutto": "1230.00"}]')
    problemy = sprawdz(faktury)
    sumy = zapisz(faktury, problemy, sys.argv[2])
    print(f"Faktur: {len(faktury)}")
    for w, k in sorted(sumy.items()):
        print(f"Suma {w}: netto {k['netto']}, VAT {k['vat']}, brutto {k['brutto']}")
    for i, p in enumerate(problemy):
        if p:
            print(f"DO SPRAWDZENIA {i + 1}. {faktury[i].get('numer') or '(bez numeru)'}: {'; '.join(p)}")


if __name__ == "__main__":
    main()
