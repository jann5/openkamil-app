"""Porównanie dwóch list po wspólnym numerze: nowy i stary cennik, stan magazynu, lista osób sprzed miesiąca i dzisiejsza.

Wynikiem jest Excel z tym, co się zmieniło, doszło i znikło. Na życzenie nowe wartości trafiają też do starego pliku, a
jego formuły i wygląd zostają. Czego nie da się dopasować na pewno, to nie jest zgadywane, tylko wraca do sprawdzenia.
"""

from __future__ import annotations

import re
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from openkamil import pliki as pl
from openkamil import seria, uklad_kolumn, zmiany_arkusza
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

MAX_OPISOW = 3  # tyle kolumn z nazwą, opisem itp. stoi przy zmianie, żeby było widać, czego dotyczy
_SUMY = {"razem", "suma", "ogolem", "lacznie", "podsumowanie", "total", "sum"}


@dataclass(frozen=True)
class Para:
    """Ta sama rzecz na obu listach; kolumny mogą nazywać się inaczej."""

    stara: str
    nowa: str

    @property
    def nazwa(self) -> str:
        return self.nowa


@dataclass
class Zmiana:
    stary: seria.Wiersz
    nowy: seria.Wiersz
    pary: list[Para]


@dataclass
class Wynik:
    klucz: list[Para]
    pary: list[Para]
    wspolnych: int = 0
    zmiany: list[Zmiana] = field(default_factory=list)
    doszly: list[seria.Wiersz] = field(default_factory=list)
    zniknely: list[seria.Wiersz] = field(default_factory=list)
    sprawdz: list[tuple[str, str]] = field(default_factory=list)  # pozycja, powód
    dopasowane: list[tuple[seria.Wiersz, seria.Wiersz]] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)


def pary(v: object, pole: str) -> list[Para]:
    """„Cena”, ["Cena", {"stara": "Symbol", "nowa": "Kod"}] -> pary kolumn."""
    wynik = []
    for x in v if isinstance(v, list) else [v]:
        if isinstance(x, str) and x.strip():
            wynik.append(Para(x.strip(), x.strip()))
        elif isinstance(x, dict) and str(x.get("stara") or "").strip() and str(x.get("nowa") or "").strip():
            wynik.append(Para(str(x["stara"]).strip(), str(x["nowa"]).strip()))
        else:
            raise BladPamieci(
                f'{pole}: nazwa kolumny, a gdy na listach nazywa się inaczej: {{"stara": "Symbol", "nowa": "Kod"}}'
            )
    return wynik


def _wartosc(w: seria.Wiersz, nazwa: str) -> tuple[Any, str]:
    k = seria.klucz(nazwa)
    return w.surowe.get(k), w.teksty.get(k, "")


# --- dopasowanie --------------------------------------------------------------------------------------------------------


def _czesc(v: Any, t: str) -> str:
    if isinstance(v, int | float | Decimal) and not isinstance(v, bool) and v == int(v):
        return str(int(v))  # numer z Excela bez odstępów, które dodaje format
    return " ".join(t.casefold().split())


def _numer(w: seria.Wiersz, nazwy: list[str]) -> tuple[str, ...]:
    return tuple(_czesc(*_wartosc(w, n)) for n in nazwy)


def _luzny(numer: tuple[str, ...]) -> tuple[str, ...]:
    """Ten sam numer w innym zapisie: „AB-12” i „AB 12”, „00123” i „123”. „1-5” to dalej nie „15”."""
    wynik = []
    for t in numer:
        if re.fullmatch(r"[\d\s-]+", t):
            wynik.append(re.sub(r"\D", "", t).lstrip("0"))
        else:
            wynik.append(re.sub(r"[\s_/-]+", "", re.sub(r"(?<=\d)[\s_/-]+(?=\d)", "|", t)))
    return tuple(wynik)


def _pozycje(lista: seria.Lista, nazwy: list[str], ktora: str, w: Wynik) -> dict[tuple[str, ...], list[seria.Wiersz]]:
    grupy: dict[tuple[str, ...], list[seria.Wiersz]] = defaultdict(list)
    klucze, bez = {seria.klucz(n) for n in nazwy}, []
    for x in lista.wiersze:
        numer = _numer(x, nazwy)
        reszta = [t for k, t in x.teksty.items() if k not in klucze and t]
        if not any(numer):
            slowa = {seria.klucz(t).rstrip(" .") for t in x.teksty.values() if t}
            if len(reszta) > 1 and not slowa & _SUMY:
                bez.append(x.nr)
        elif len(x.teksty) > len(klucze) and not reszta:
            continue  # nagłówek działu, np. „ŚRUBY”
        elif seria.klucz(numer[0]).rstrip(" .") not in _SUMY:
            grupy[numer].append(x)
    if bez:
        w.uwagi.append(
            f"Na {ktora} liście wiersze {seria._numery(bez)} nie mają numeru ({', '.join(nazwy)}), pomijam je."
        )
    if not grupy:
        raise BladPamieci(f"na {ktora} liście ({lista.skad}) nie ma żadnych danych w kolumnie {', '.join(nazwy)}")
    if sum(len(g) > 1 for g in grupy.values()) * 2 > len(grupy):
        raise BladPamieci(
            f"na {ktora} liście „{', '.join(nazwy)}” powtarza się w większości wierszy, więc nie wiadomo, co z czym "
            f"porównać; dodaj do klucza drugą kolumnę. Kolumny: {', '.join(lista.kolumny)}"
        )
    return grupy


# --- wartości -----------------------------------------------------------------------------------------------------------


def _liczba(v: Any, t: str) -> Decimal | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int | float | Decimal):
        return Decimal(str(v))
    s = re.sub(r"(?i)\s*(zł|pln|eur|usd|€|\$)$", "", t.strip())
    procent = s.endswith("%")
    s = s.removesuffix("%").strip()
    if not re.fullmatch(r"-?\d{1,3}(?:[\s\u00a0.,]?\d{3})*(?:[.,]\d+)?|-?\d+(?:[.,]\d+)?", s) or re.match(r"0\d", s):
        return None
    try:
        x = pl.kwota(re.sub(r"\s", "", s))
    except BladPamieci:
        return None
    return x / 100 if procent else x


def _jako_liczba(v: Any, t: str) -> tuple[Any, str]:
    x = _liczba(v, t)
    return (v if x is None else x), t


def _data(v: Any, t: str) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for wzor in ("%d.%m.%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(t.strip(), wzor).date()
        except ValueError:
            continue
    return None


def _rozne(stary: seria.Wiersz, nowy: seria.Wiersz, p: Para) -> bool:
    (v1, t1), (v2, t2) = _wartosc(stary, p.stara), _wartosc(nowy, p.nowa)
    if " ".join(t1.casefold().split()) == " ".join(t2.casefold().split()):
        return False
    a, b = _liczba(v1, t1), _liczba(v2, t2)
    if a is not None and b is not None:
        return abs(a - b) > Decimal("0.000001")
    d1, d2 = _data(v1, t1), _data(v2, t2)
    return d1 != d2 or d1 is None


def _liczbowa(z: list[Zmiana], p: Para) -> bool:
    """Czy różnica w tej kolumnie ma sens: kwoty i ilości tak, telefony i numery nie."""
    pary_ = [(_liczba(*_wartosc(x.stary, p.stara)), _liczba(*_wartosc(x.nowy, p.nowa))) for x in z if p in x.pary]
    dobre = [(a, b) for a, b in pary_ if a is not None and b is not None]
    numery = sum(abs(x) >= 10**8 and x == int(x) for para in dobre for x in para)
    return bool(dobre) and len(dobre) * 2 >= len(pary_) and numery <= len(dobre)


# --- całość -------------------------------------------------------------------------------------------------------------


def porownaj(
    stara: seria.Lista, nowa: seria.Lista, klucz: list[Para], porownywane: list[Para], wpisywane: list[Para]
) -> Wynik:
    """Puste `porownywane` to wszystkie kolumny o tej samej nazwie. `wpisywane` są porównane zawsze."""
    for lista, ktora in ((stara, "stara"), (nowa, "nowa")):
        sa = {seria.klucz(k) for k in lista.kolumny}
        if brak := [n for p in (*klucz, *porownywane, *wpisywane) if seria.klucz(n := getattr(p, ktora)) not in sa]:
            raise BladPamieci(
                f"{ktora} lista ({lista.skad}) nie ma kolumny {', '.join(f'„{b}”' for b in brak)}; są: "
                f"{', '.join(lista.kolumny)}. Gdy kolumna nazywa się inaczej na każdej liście, podaj obie nazwy: "
                '{"stara": …, "nowa": …}'
            )
    if not porownywane:
        z_klucza = {seria.klucz(p.stara) for p in klucz} | {seria.klucz(p.nowa) for p in klucz}
        stare = {seria.klucz(k): k for k in stara.kolumny}
        porownywane = [
            Para(stare[k], n)
            for n in dict.fromkeys(nowa.kolumny)
            if (k := seria.klucz(n)) in stare and k not in z_klucza
        ]
    porownywane = list({(seria.klucz(p.stara), seria.klucz(p.nowa)): p for p in (*wpisywane, *porownywane)}.values())
    if not porownywane:
        raise BladPamieci(
            f"listy nie mają wspólnych kolumn poza kluczem; podaj w porownaj, co z czym zestawić. Stara: "
            f"{', '.join(stara.kolumny)}; nowa: {', '.join(nowa.kolumny)}"
        )
    w = Wynik(klucz, porownywane)
    st = _pozycje(stara, [p.stara for p in klucz], "starej", w)
    no = _pozycje(nowa, [p.nowa for p in klucz], "nowej", w)
    wspolne = [(k, k) for k in st if k in no]
    wspolne += _w_innym_zapisie([k for k in st if k not in no], [k for k in no if k not in st], st, no, w)
    ze_starej, z_nowej = {a for a, _ in wspolne}, {b for _, b in wspolne}
    for a, b in wspolne:
        nowe = no[b]
        if any(_rozne(nowe[0], x, Para(p.nowa, p.nowa)) for x in nowe[1:] for p in porownywane):
            w.sprawdz.append(
                (" ".join(b), f"na nowej liście jest {len(nowe)} razy z różnymi danymi (wiersze "
                 f"{seria._numery([x.nr for x in nowe])})")
            )  # fmt: skip
            continue
        w.wspolnych += 1
        for x in st[a]:
            if zmienione := [p for p in porownywane if _rozne(x, nowe[0], p)]:
                w.zmiany.append(Zmiana(x, nowe[0], zmienione))
    w.doszly = [x for k, g in no.items() if k not in z_nowej for x in g]
    w.zniknely = [x for k, g in st.items() if k not in ze_starej for x in g]
    if not wspolne:
        przyklad = f"stara: „{' '.join(next(iter(st)))}”, nowa: „{' '.join(next(iter(no)))}”"
        raise BladPamieci(
            f"żadna pozycja nie jest na obu listach. Numery wyglądają tak: {przyklad}. Sprawdź, czy klucz to ta sama "
            f"rzecz; kolumny starej: {', '.join(stara.kolumny)}; nowej: {', '.join(nowa.kolumny)}"
        )
    w.uwagi += [u for u in dict.fromkeys(stara.uwagi + nowa.uwagi) if "ukrytych wierszy" not in u]
    return w


def _w_innym_zapisie(stare: list, nowe: list, st: dict, no: dict, w: Wynik) -> list[tuple]:
    """Pary, które różnią się tylko odstępem, kreską albo zerami na początku. Tylko gdy pasuje dokładnie jedna."""
    a, b = defaultdict(list), defaultdict(list)
    for k in st:
        a[_luzny(k)].append(k)
    for k in no:
        b[_luzny(k)].append(k)
    wynik, wolne = [], set(nowe)
    for k in stare:
        x = _luzny(k)
        if all(x) and len(a[x]) == 1 and len(b.get(x, ())) == 1 and b[x][0] in wolne:
            wynik.append((k, b[x][0]))
            w.dopasowane.append((st[k][0], no[b[x][0]][0]))
    return wynik


# --- Excel z wynikiem ---------------------------------------------------------------------------------------------------


MAX_SZEROKOSC = 48  # szersza kolumna zawija tekst, żeby całość zmieściła się na kartce


class _Pisarz:
    def __init__(self, cel: Path):
        from xlsxwriter import Workbook

        self.wb = Workbook(str(cel))
        self._formaty: dict[tuple, Any] = {}

    def _f(self, **o: Any) -> Any:
        k = tuple(sorted(o.items()))
        if k not in self._formaty:
            self._formaty[k] = self.wb.add_format(dict(o))
        return self._formaty[k]

    def komorka(self, ws: Any, r: int, k: int, v: Any, t: str, ulamki: bool, **styl: Any) -> None:
        """Liczba jako liczba, data jako data, reszta jako tekst (tekst z listy nie staje się formułą ani linkiem)."""
        x = None if isinstance(v, str) and not t.endswith("%") else _liczba(v, t)
        if x is not None:
            cale = x == x.to_integral_value()
            if t.endswith("%"):
                wzor = "0%" if x * 100 == (x * 100).to_integral_value() else "0.00%"
            elif cale and abs(x) >= 10**8:
                wzor = "0"
            else:
                wzor = "#,##0" if cale and not ulamki else "#,##0.00##"
            ws.write_number(r, k, float(x), self._f(**{"num_format": wzor, **styl}))
        elif isinstance(v, date):
            ws.write_datetime(r, k, v, self._f(num_format="dd.mm.yyyy", **styl))
        else:
            ws.write_string(r, k, t, self._f(**styl))

    @staticmethod
    def _ulamek(v: Any, t: str) -> bool:
        return isinstance(v, float | Decimal) and not t.endswith("%") and (v != int(v) or "," in t)

    @staticmethod
    def _z_prawej(komorki: list[tuple[Any, str]]) -> bool:
        """Kolumna samych liczb albo dat (puste pola nie przeszkadzają)."""
        pelne = [(v, t) for v, t in komorki if t or v not in (None, "")]
        return bool(pelne) and all(
            isinstance(v, date) or (not (isinstance(v, str) and not t.endswith("%")) and _liczba(v, t) is not None)
            for v, t in pelne
        )

    def arkusz(self, nazwa: str, kolumny: list[str], wiersze: list[list[tuple[Any, str, dict]]]) -> None:
        ws = self.wb.add_worksheet(nazwa)
        szer: list[float] = [max((len(s) + 1 for s in k.split()), default=1) if ": " in k else len(k) for k in kolumny]
        ulamki = [any(self._ulamek(*w[j][:2]) for w in wiersze) for j in range(len(kolumny))]
        # nagłówek stoi nad liczbami tak jak one, a tekst obok liczb ma odstęp, żeby się z nimi nie stykał
        prawe = [self._z_prawej([w[j][:2] for w in wiersze]) for j in range(len(kolumny))]
        uklad = uklad_kolumn.odstepy(["right" if p else "" for p in prawe])
        for j, u in enumerate(uklad):
            dlugosci = [10 if isinstance(w[j][0], date) else len(w[j][1]) for w in wiersze]  # data bywa bez tekstu
            szer[j] = min(
                max(szer[j] + 2, *(d + 2 for d in dlugosci), 9 - u.get("indent", 0)) + u.get("indent", 0), MAX_SZEROKOSC
            )
        slowa = {
            j: uklad_kolumn.najdluzsze_slowo([k, *(w[j][1] for w in wiersze)])
            for j, k in enumerate(kolumny)
            if not prawe[j]
        }
        szer = uklad_kolumn.zmiesc(szer, slowa)
        for j, k in enumerate(kolumny):
            ws.write_string(0, j, k, self._f(bold=True, text_wrap=True, valign="top", bottom=1, **uklad[j]))
        for i, w in enumerate(wiersze, 1):
            for j, (v, t, styl) in enumerate(w):
                zawijaj = {"text_wrap": True} if len(t) > szer[j] - 2 else {}
                pelny = {"valign": "top", **uklad[j], **zawijaj, **styl}
                self.komorka(ws, i, j, v, t, ulamki[j], **pelny)
        for j, s in enumerate(szer):
            ws.set_column(j, j, s)
        ws.freeze_panes(1, 0)
        if wiersze:
            ws.autofilter(0, 0, len(wiersze), len(kolumny) - 1)
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(0)


def procent(z: Zmiana, p: Para) -> Decimal | None:
    a, b = _liczba(*_wartosc(z.stary, p.stara)), _liczba(*_wartosc(z.nowy, p.nowa))
    return (b - a) / abs(a) if a and b is not None else None


def opis(w: Wynik, lista: seria.Lista) -> list[str]:
    """Kolumny z nazwą towaru, osoby itp., po których człowiek pozna pozycję."""
    zajete = {seria.klucz(p.nowa) for p in w.klucz} | {seria.klucz(p.nowa) for z in w.zmiany for p in z.pary}
    wynik = []
    for k in dict.fromkeys(lista.kolumny):
        wartosci = [t for x in lista.wiersze[:200] if (t := x.teksty.get(seria.klucz(k), ""))]
        slowa = sum(bool(re.search(r"[^\W\d]{3}", t)) for t in wartosci)
        if seria.klucz(k) not in zajete and slowa * 2 > len(wartosci):
            wynik.append(k)
    return wynik[:MAX_OPISOW]


def zapisz(cel: Path, w: Wynik, stara: seria.Lista, nowa: seria.Lista) -> list[Para]:
    """Skoroszyt z wynikiem. Zwraca kolumny liczbowe, w których coś się zmieniło."""
    zmienione = [p for p in w.pary if any(p in z.pary for z in w.zmiany)]
    liczbowe = [p for p in zmienione if _liczbowa(w.zmiany, p)]
    opisy = opis(w, nowa)
    kolumny = [p.nowa for p in w.klucz] + opisy
    for p in zmienione:
        kolumny += [f"{p.nazwa}: było", f"{p.nazwa}: jest"]
        kolumny += [f"{p.nazwa}: różnica", f"{p.nazwa}: zmiana %"] if p in liczbowe else []
    if liczbowe:
        w.zmiany.sort(key=lambda z: procent(z, liczbowe[0]) or 0, reverse=True)
    wiersze = []
    for z in w.zmiany:
        r = [(*_wartosc(z.nowy, k), {}) for k in [p.nowa for p in w.klucz] + opisy]
        for p in zmienione:
            bylo, jest = _wartosc(z.stary, p.stara), _wartosc(z.nowy, p.nowa)
            if p in liczbowe:  # w CSV kwoty są tekstem, a w wyniku mają się dać liczyć
                bylo, jest = _jako_liczba(*bylo), _jako_liczba(*jest)
            r += [(*bylo, {}), (*jest, {"bg_color": "#FFF2CC"} if p in z.pary else {})]
            if p in liczbowe:
                a, b, ile = _liczba(*bylo), _liczba(*jest), procent(z, p)
                roznica = b - a if p in z.pary and a is not None and b is not None else None
                znak = lambda x, f: {"num_format": f"+{f};-{f}"}  # noqa: E731
                r.append((roznica, "" if roznica is None else f"{roznica:+.2f}", znak(roznica, "#,##0.00##")))
                r.append((ile, "", znak(ile, "0.0%")) if roznica is not None else (None, "", {}))
        wiersze.append(r)
    pis = _Pisarz(cel)
    pis.arkusz("Zmiany", kolumny, wiersze)
    for nazwa, lista, ktore in (("Doszły", nowa, w.doszly), ("Zniknęły", stara, w.zniknely)):
        if ktore:
            kwoty = {seria.klucz(n) for p in liczbowe for n in (p.stara, p.nowa)}
            dane = [[_wartosc(x, k) for k in lista.kolumny] for x in ktore]
            pis.arkusz(
                nazwa,
                lista.kolumny,
                [
                    [
                        (*(_jako_liczba(*x) if seria.klucz(k) in kwoty else x), {})
                        for k, x in zip(lista.kolumny, w_, strict=True)
                    ]
                    for w_ in dane
                ],
            )
    sprawdz = [(p, powod) for p, powod in w.sprawdz] + [
        (" ".join(t for p in w.klucz if (t := _wartosc(b, p.nowa)[1])), "na starej liście zapisane inaczej: "
         + " ".join(t for p in w.klucz if (t := _wartosc(a, p.stara)[1])))
        for a, b in w.dopasowane
    ]  # fmt: skip
    if sprawdz:
        pis.arkusz("Do sprawdzenia", ["Pozycja", "Dlaczego"], [[(None, a, {}), (None, b, {})] for a, b in sprawdz])
    pis.wb.close()
    return liczbowe


def podsumuj(w: Wynik, p: Para, lista: seria.Lista) -> str:
    """Najważniejsze o jednej kolumnie: ile w górę, ile w dół, średnio i największe skoki."""
    zmiany = [(x, z) for z in w.zmiany if p in z.pary and (x := procent(z, p)) is not None]
    if not zmiany:
        return ""
    zmiany.sort(key=lambda x: x[0])
    w_gore = [x for x, _ in zmiany if x > 0]
    nazwa = next(iter(opis(w, lista)), w.klucz[0].nowa)

    def proc(x: Decimal) -> str:
        return f"{x * 100:+.1f}%".replace(".", ",")

    def pokaz(x: Decimal, z: Zmiana) -> str:
        kto = _wartosc(z.nowy, nazwa)[1] or _wartosc(z.nowy, w.klucz[0].nowa)[1]
        return f"{skrot(kto, 50)} {_wartosc(z.stary, p.stara)[1]} → {_wartosc(z.nowy, p.nowa)[1]} ({proc(x)})"

    t = f"{p.nazwa}: w górę {len(w_gore)}, w dół {len(zmiany) - len(w_gore)}, średnia zmiana "
    t += proc(sum(x for x, _ in zmiany) / len(zmiany))
    if w_gore:
        t += "; najbardziej w górę: " + "; ".join(pokaz(*x) for x in zmiany[::-1][:3] if x[0] > 0)
    if len(w_gore) < len(zmiany):
        t += "; najbardziej w dół: " + "; ".join(pokaz(*x) for x in zmiany[:3] if x[0] < 0)
    if skoki := [z for x, z in zmiany if x >= 1 or x <= Decimal("-0.5")]:
        w.uwagi.append(
            f"„{p.nazwa}” w {len(skoki)} pozycjach zmieniła się co najmniej dwukrotnie; sprawdź, czy to ta sama jednostka, "
            "waluta i netto albo brutto."
        )
    return t + "."


# --- nowe wartości w starym pliku ----------------------------------------------------------------------------------------


def wpisz(plik: Path, cel: Path, w: Wynik, lista: seria.Lista, ktore: list[Para]) -> tuple[int, list[str]]:
    """Kopia starego pliku z nowymi wartościami w tych samych komórkach. Formuł nie nadpisuje. Zwraca liczbę i uwagi."""
    try:
        s = zmiany_arkusza.Skoroszyt(plik)
    except zipfile.BadZipFile as e:
        raise BladPamieci(f"{plik.name}: tego pliku nie da się otworzyć jako Excel (uszkodzony albo z hasłem)") from e
    with s.paczka:
        ark = s.arkusz(lista.arkusz)
        ile, formuly, puste = 0, [], []
        chciane = {seria.klucz(p.nowa) for p in ktore}
        for z in w.zmiany:
            for p in (p for p in z.pary if seria.klucz(p.nowa) in chciane):
                m = ark.pierwsza_ze_scalonej(z.stary.nr, lista.miejsca[seria.klucz(p.stara)])
                adres = zmiany_arkusza._adres(*m)
                v, t = _wartosc(z.nowy, p.nowa)
                if m in ark.komorki and str(s.wartosc(ark.komorki[m]) or "").startswith("="):
                    formuly.append(adres)
                elif not t:
                    puste.append(adres)
                else:
                    x = _liczba(v, t)
                    data = _data(v, t) if x is None else None
                    s.ustaw(ark, *m, x if x is not None else data or ("'" + t if t.startswith("=") else t))
                    ile += 1
        s.zapisz(cel)
    uwagi = list(s.uwagi)
    if formuly:
        uwagi.append(
            f"W komórkach {skrot(', '.join(formuly), 200)} są formuły, więc ich nie ruszałem; policzą się z nowych "
            "danych albo wskaż inną kolumnę."
        )
    if puste:
        uwagi.append(f"Na nowej liście brakuje wartości dla {skrot(', '.join(puste), 200)}, zostały stare.")
    return ile, uwagi
