"""Wyciąg z banku jako lista przelewów: Excel i CSV z dowolnego banku, MT940 i CAMT.053 (pliki dla księgowości).

Każdy bank inaczej nazywa kolumny, a nad tabelą bywa kilkadziesiąt linii o rachunku, więc kolumny są rozpoznawane po
nazwach i treści. Człowiek może je też podać.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from openkamil import pliki as pl
from openkamil import porownanie, rodzaje_plikow, seria, tabele_pliku
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

MAX_WSTEP = 80  # tyle linii o rachunku bywa nad tabelą


@dataclass
class Ruch:
    nr: int  # wiersz w pliku albo kolejny przelew
    data: date
    kwota: Decimal  # wpływ na plus, wydatek na minus
    waluta: str
    tekst: str  # wszystko, co bank napisał o przelewie: strony, tytuł, rachunek


@dataclass
class Wyciag:
    ruchy: list[Ruch]
    skad: str
    uwagi: list[str] = field(default_factory=list)


# --- tabela -------------------------------------------------------------------------------------------------------------

# Nazwy od najlepszej. Data księgowania mówi, kiedy pieniądze są na koncie; zlecenia i waluty tylko, gdy innej nie ma.
_DATA = (r"ksieg", r"operacj|transakc", r"^data$", r"^data\b", r"\bdate\b", r"\bdata\b")
_KWOTA = (r"^kwota( operacji| transakcji)?$", r"^kwota\b(?!.*(blok|walucie orygin|vat))", r"^amount", r"^wartosc$")
_WPLYW = r"^(kwota )?(uznani|wplyw|wplat|przychod|credit|ma$)"
_WYDATEK = r"^(kwota )?(obciazeni|wydat|wyplat|rozchod|debit|wn$|winien)"
_WALUTA = r"^(waluta|currency)\b(?!.*orygin)"
_POMIN = r"\bsaldo\b|balance|^lp$"
_ZNAK_PLUS = re.compile(r"\b(uznan|wplyw|przychodz|wplat|credit|crdt)")
_ZNAK_MINUS = re.compile(r"\b(obciaz|wydat|wychodz|wyplat|debit|dbit)")


def _nazwa(t: str) -> str:
    return re.sub(r"[^\w ]+", " ", seria.klucz(t)).strip()


def _z_csv(plik: Path) -> list[list[str]]:
    """Wiersze CSV z takim znakiem między polami, przy którym najwięcej wierszy ma tyle samo pól."""
    t = rodzaje_plikow.dekoduj(plik.read_bytes()).removeprefix("\ufeff")
    najlepsze: tuple[int, list[list[str]]] = (0, [])
    for znak in ";\t,|":
        wiersze = list(csv.reader(io.StringIO(t), delimiter=znak))
        pola = Counter(len(w) for w in wiersze if len(w) > 2)
        ocena = max((ile * min(n, 6) for n, ile in pola.items()), default=0)
        if ocena > najlepsze[0]:
            najlepsze = ocena, wiersze
    return najlepsze[1]


def kwota(v: Any, t: str) -> Decimal | None:
    if isinstance(v, str):
        v = t = re.sub(r"[A-Z]{3}$|zł$", "", v.replace("\u2212", "-").strip().lstrip("+'")).strip(" \u00a0")
        if t.endswith("-"):  # „120,00-” w wydrukach
            v = t = "-" + t[:-1]
    return porownanie._liczba(v, t)


@dataclass
class _Kolumny:
    data: int
    kwota: int | None
    wplyw: int | None
    wydatek: int | None
    waluta: int | None
    bez: set[int]  # saldo i liczba porządkowa: w opisie przelewu tylko by myliły


def _kolumny(nazwy: list[str], podane: dict[str, str]) -> _Kolumny | None:
    czyste = [_nazwa(n) for n in nazwy]

    def po_nazwie(co: str) -> int | None:
        if not podane.get(co):
            return None
        return next((i for i, n in enumerate(czyste) if n == _nazwa(podane[co])), None)

    def pierwsza(wzory: tuple[str, ...] | str) -> int | None:
        for w in (wzory,) if isinstance(wzory, str) else wzory:
            for i, n in enumerate(czyste):
                if n and re.search(w, n) and not re.search(_POMIN, n):
                    return i
        return None

    if any(podane.get(c) and po_nazwie(c) is None for c in ("data", "kwota", "wplywy", "wydatki")):
        return None
    data = po_nazwie("data") if podane.get("data") else pierwsza(_DATA)
    kw = po_nazwie("kwota")
    wplyw, wydatek = po_nazwie("wplywy"), po_nazwie("wydatki")
    if kw is None and wplyw is None and wydatek is None:
        wplyw, wydatek = pierwsza(_WPLYW), pierwsza(_WYDATEK)
        if wplyw is None or wydatek is None:
            wplyw = wydatek = None
            kw = pierwsza(_KWOTA)
    if data is None or (kw is None and wplyw is None and wydatek is None):
        return None
    bez = {i for i, n in enumerate(czyste) if re.search(_POMIN, n)}
    return _Kolumny(data, kw, wplyw, wydatek, pierwsza(_WALUTA), bez)


def _z_tabeli(wiersze: list[tuple[int, list[tuple[Any, str]]]], podane: dict[str, str], skad: str) -> Wyciag:
    znalezione = None
    for i, (_, w) in enumerate(wiersze[:MAX_WSTEP]):
        nazwy = [seria.tekst(v) for v, _ in w]
        if sum(bool(n) for n in nazwy) > 1 and (k := _kolumny(nazwy, podane)):
            ruchy = _ruchy(wiersze[i + 1 :], k, nazwy)
            if ruchy and (znalezione is None or len(ruchy) > len(znalezione)):
                znalezione = ruchy
            if znalezione and len(znalezione) * 2 > len(wiersze) - i - 1:
                break
    if not znalezione:
        naj = max(wiersze[:MAX_WSTEP], key=lambda w: sum(bool(seria.tekst(v)) for v, _ in w[1]), default=(0, []))
        nazwy = ", ".join(t for v, _ in naj[1] if (t := seria.tekst(v)))
        raise BladPamieci(
            f"w wyciągu ({skad}) nie rozpoznaję kolumny z datą i kwotą. Najwięcej pól ma wiersz {naj[0]}: "
            f"{skrot(nazwy, 400) if nazwy else 'brak'}. Podaj w wyciag_kolumny nazwy: {{data: …, kwota: …}} albo "
            "{data: …, wplywy: …, wydatki: …}"
        )
    return Wyciag(znalezione, skad)


def _ruchy(wiersze: list[tuple[int, list[tuple[Any, str]]]], k: _Kolumny, nazwy: list[str]) -> list[Ruch]:
    wynik: list[tuple[Ruch, str]] = []
    waluta_z_nazwy = next((m[1] for n in nazwy if (m := re.search(r"\b(PLN|EUR|USD|GBP|CHF|CZK)\b", n))), "")
    for nr, w in wiersze:
        teksty = [seria.tekst(v, f) for v, f in w]

        def pole(i: int | None, w: Any = w, teksty: Any = teksty) -> tuple[Any, str]:
            return (w[i][0], teksty[i]) if i is not None and i < len(w) else (None, "")

        v, t = pole(k.data)
        d = porownanie._data(v, t[:10])
        if d is None:
            continue
        if k.kwota is not None:
            ile, tekst_kwoty = kwota(*pole(k.kwota)), pole(k.kwota)[1]
        else:
            plus, minus = kwota(*pole(k.wplyw)), kwota(*pole(k.wydatek))
            tekst_kwoty = pole(k.wplyw)[1] or pole(k.wydatek)[1]
            ile = abs(plus) if plus else -abs(minus) if minus else None
        if not ile:
            continue
        waluta = pole(k.waluta)[1].strip().upper()
        if not waluta:
            m = re.search(r"([A-Z]{3})\s*$", tekst_kwoty)
            waluta = m[1] if m else waluta_z_nazwy
        bez = k.bez | {k.data, k.kwota, k.wplyw, k.wydatek, k.waluta}
        opis = [re.sub(r"\s+", " ", x).strip(" '") for i, x in enumerate(teksty) if i not in bez]
        opis = [x for x in opis if x and porownanie._data(x, x) is None]
        wynik.append((Ruch(nr, d, ile, waluta, " | ".join(dict.fromkeys(opis))), _nazwa(" ".join(opis))))
    if k.kwota is not None and all(r.kwota > 0 for r, _ in wynik):  # znak bywa słowem w innej kolumnie
        for r, t in wynik:
            if _ZNAK_MINUS.search(t) and not _ZNAK_PLUS.search(t):
                r.kwota = -r.kwota
    return [r for r, _ in wynik]


# --- MT940 --------------------------------------------------------------------------------------------------------------

_LINIA_61 = re.compile(r"(\d{6})(\d{4})?(R?[CD])([A-Z])?(\d+,\d*)")


def _z_mt940(t: str) -> list[Ruch]:
    ruchy: list[Ruch] = []
    waluta = ""
    pola = re.split(r"(?m)^:(\d{2}[A-Z]?):", t)
    for znacznik, tresc in zip(pola[1::2], pola[2::2], strict=False):
        if znacznik in ("60F", "60M") and (m := re.match(r"[CD]\d{6}([A-Z]{3})", tresc.strip())):
            waluta = m[1]
        elif znacznik == "61" and (m := _LINIA_61.match(tresc.strip())):
            r, mm, dd = int(m[1][:2]), int(m[1][2:4]), int(m[1][4:])
            try:
                d = date(2000 + r, mm, dd)
            except ValueError:
                continue
            ile = Decimal(m[5].replace(",", ".").rstrip(".") or "0")
            ruchy.append(Ruch(len(ruchy) + 1, d, ile if m[3] in ("C", "RD") else -ile, waluta, ""))
        elif znacznik == "86" and ruchy and not ruchy[-1].tekst:
            ruchy[-1].tekst = _opis_86(tresc)
    return [r for r in ruchy if r.kwota]


_TYTUL = {*(f"2{i}" for i in range(6)), *(f"6{i}" for i in range(4))}


def _opis_86(t: str) -> str:
    """Bank tnie tytuł na kawałki po 27 albo 35 znaków z numerami pól; kawałki tytułu wracają do jednego ciągu."""
    t = re.sub(r"\r?\n-?\s*$", "", t.strip("\r\n "))
    jeden = re.sub(r"\r?\n", "", t)
    m = re.match(r"\d{3}(\D)\d\d", jeden) or re.match(r"()([<~^?+])\d\d", jeden)
    if not m:
        return re.sub(r"\s+", " ", t)
    znak = re.escape(m[m.lastindex or 1])
    czesci = re.split(rf"{znak}(\d\d)", jeden)
    tytul, strona, reszta = "", "", []
    for nr, x in zip(czesci[1::2], czesci[2::2], strict=False):
        if nr in _TYTUL:
            tytul += x
        elif nr in ("32", "33"):
            strona += x
        elif nr not in ("00", "10", "34"):
            reszta.append(x)
    return " | ".join(re.sub(r"\s+", " ", x).strip() for x in (strona, tytul, *reszta) if x.strip())


# --- CAMT.053 -----------------------------------------------------------------------------------------------------------


def _z_camt(korzen: ElementTree.Element) -> list[Ruch]:
    for e in korzen.iter():
        e.tag = e.tag.rpartition("}")[2]
    ruchy: list[Ruch] = []
    for wpis in korzen.iter("Ntry"):
        d = wpis.findtext("BookgDt/Dt") or (wpis.findtext("BookgDt/DtTm") or wpis.findtext("ValDt/Dt") or "")[:10]
        dzien = porownanie._data(d, d)
        calosc = wpis.find("Amt")
        if dzien is None or calosc is None:
            continue
        szczegoly = wpis.findall("NtryDtls/TxDtls")
        osobne = [(x, x.find("AmtDtls/TxAmt/Amt") if x.find("Amt") is None else x.find("Amt")) for x in szczegoly]
        if len(osobne) < 2 or any(a is None for _, a in osobne):  # zbiorczy wpis dzielimy tylko, gdy ma kwoty
            osobne = [(wpis, calosc)]
        for e, a in osobne:
            znak = -1 if (e.findtext("CdtDbtInd") or wpis.findtext("CdtDbtInd")) == "DBIT" else 1
            strona = "Cdtr" if znak < 0 else "Dbtr"
            pola = [x.text for t in (f"{strona}/Nm", f"{strona}/Pty/Nm") for x in e.iterfind(f".//RltdPties/{t}")]
            pola += ["".join(x.text or "" for x in e.iterfind(".//RmtInf/Ustrd"))]
            pola += [x.text for x in e.iterfind(".//RmtInf/Strd//Nb")] + [x.text for x in e.iterfind(".//EndToEndId")]
            pola += [x.text for x in e.iterfind(f".//{strona}Acct/Id//*")] + [e.findtext("AddtlNtryInf")]
            opis = dict.fromkeys(
                re.sub(r"\s+", " ", x).strip() for x in pola if x and x.strip() not in ("", "NOTPROVIDED")
            )
            ile = kwota(a.text or "", a.text or "")
            if ile:
                ruchy.append(Ruch(len(ruchy) + 1, dzien, znak * abs(ile), a.get("Ccy") or "", " | ".join(opis)))
    return ruchy


# --- całość -------------------------------------------------------------------------------------------------------------


def wczytaj(plik: Path, arkusz: str = "", kolumny: dict[str, str] | None = None) -> Wyciag:
    roz, skad = rodzaje_plikow.rodzaj(plik), f"„{plik.name}”"
    if plik.stat().st_size > pl.MAX_ROZMIAR_WEJSCIA:
        raise BladPamieci(
            f"wyciąg {skad} ma ponad 20 MB; poproś o krótszy okres albo podziel go programem (kod_uruchom)"
        )
    przepisz = (
        "Przeczytaj go (plik_czytaj) i podaj przelewy w wyciag_dane, z datą, kwotą, nazwą i tytułem. Przy długim wyciągu "
        "szybciej i pewniej: bank pozwala pobrać tę samą historię jako CSV albo Excel; możesz o nią poprosić"
    )
    dokument = roz in tabele_pliku.CZYTANE
    if dokument or roz in (".xlsx", ".xlsm", ".xls"):
        dopiski: dict[str, list[str]] = {}
        try:
            arkusze = seria._surowe(plik, True, dopiski)
        except BladPamieci as e:
            if not dokument:
                raise
            raise BladPamieci(f"z wyciągu {skad} nie da się wprost wziąć tabeli przelewów. {przepisz}") from e
        arkusze = [a for a in arkusze if not arkusz or a[0].casefold() == arkusz.strip().casefold()]
        if not arkusze:
            raise BladPamieci(f"w wyciągu {skad} nie ma arkusza „{arkusz}”")
        blad = None
        # w dokumencie obok przelewów bywa mała tabela z saldami, więc najpierw najdłuższa
        for nazwa, wiersze, _ in sorted(arkusze, key=lambda a: -len(a[1])) if dokument else arkusze:
            try:
                w = _z_tabeli(wiersze, kolumny or {}, skad)
            except BladPamieci as e:
                blad = blad or e
            else:
                w.uwagi += dopiski.get(nazwa, [])
                return w
        raise blad or BladPamieci(f"wyciąg {skad} jest pusty")
    if roz in (".doc", ".html", ".zip"):
        raise BladPamieci(f"wyciąg {skad} nie jest tabelą. {przepisz}")
    t = rodzaje_plikow.dekoduj(plik.read_bytes())
    if "<Ntry>" in t or ":Ntry>" in t:
        try:
            ruchy = _z_camt(ElementTree.fromstring(plik.read_bytes()))  # noqa: S314 - jak w rodzaje_plikow.xml
        except ElementTree.ParseError as e:
            raise BladPamieci(
                f"wyciąg {skad} jest uszkodzony (to niepełny XML); poproś o pobranie go jeszcze raz"
            ) from e
    elif re.search(r"(?m)^:61:", t):
        ruchy = _z_mt940(t)
    else:
        wiersze = [(i, [(x, "") for x in w]) for i, w in enumerate(_z_csv(plik), 1) if any(x.strip() for x in w)]
        return _z_tabeli(wiersze, kolumny or {}, skad)
    if not ruchy:
        raise BladPamieci(f"w wyciągu {skad} nie ma żadnego przelewu")
    return Wyciag(ruchy, skad)


def z_danych(dane: dict, kolumny: dict[str, str] | None = None) -> Wyciag:
    lista = seria.z_danych(dane)  # sprawdza kształt
    wiersze = [(0, [(k, "") for k in lista.kolumny])]
    wiersze += [(w.nr, [(w.surowe.get(seria.klucz(k)), "") for k in lista.kolumny]) for w in lista.wiersze]
    return _z_tabeli(wiersze, kolumny or {}, "przepisany wyciąg")
