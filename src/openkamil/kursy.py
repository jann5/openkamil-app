"""Kwoty w walutach po średnim kursie NBP: kurs z właściwego dnia dla każdej pozycji, wpisany do listy człowieka.

Na zewnątrz (api.nbp.pl, bez konta) idą tylko kod waluty i zakres dat. Kwoty i nazwy zostają na komputerze.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
import zipfile
from bisect import bisect_right
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from openkamil import porownanie, seria, zmiany_arkusza
from openkamil.pamiec import BladPamieci
from openkamil.zmiany_wspolne import skrot

ADRES = "https://api.nbp.pl/api/exchangerates/rates"
OKNO = 360  # NBP oddaje w jednym pytaniu najwyżej 367 dni
WSTECZ = 14  # tyle dni przed datą na pewno jest tabela: A wychodzi co dzień roboczy, B co tydzień
PIERWSZY = date(2002, 1, 2)  # od tego dnia NBP udostępnia kursy
PLN = "PLN"
POPRZEDNI, Z_DNIA = "poprzedni_roboczy", "z_dnia"
_GR = Decimal("0.01")
_NAZWY = {
    "€": "EUR", "euro": "EUR", "$": "USD", "us$": "USD", "dolar": "USD", "dolary": "USD", "dolarów": "USD",
    "£": "GBP", "funt": "GBP", "funty": "GBP", "funtów": "GBP", "zł": PLN, "zl": PLN, "złoty": PLN, "złote": PLN,
    "złotych": PLN, "pln": PLN, "kč": "CZK", "₴": "UAH", "₺": "TRY", "fr.": "CHF", "chf": "CHF",
}  # fmt: skip
_ZNAK = re.compile(r"[€$£₴₺]|(?i:kč|zł|euro)|(?<![A-Za-z])[A-Z]{3}(?![A-Za-z])")


# --- kursy z NBP --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Kurs:
    waluta: str
    dzien: date
    wartosc: Decimal
    tabela: str


def dzis() -> date:
    return datetime.now(ZoneInfo("Europe/Warsaw")).date()


def _pobierz(url: str) -> dict | None:
    """Odpowiedź NBP albo None, gdy w tym czasie nie było kursu (404)."""
    for proba in range(3):
        try:
            with urllib.request.urlopen(url, timeout=15) as r:  # noqa: S310  (stały adres https)
                return json.loads(r.read(), parse_float=Decimal)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code < 500 or proba == 2:
                raise BladPamieci(f"NBP nie podał kursu (błąd {e.code}); spróbuj jeszcze raz za kilka minut") from None
        except (OSError, ValueError) as e:
            if proba == 2:
                raise BladPamieci(
                    f"nie łączę się z NBP ({type(e).__name__}); sprawdź internet i spróbuj jeszcze raz za chwilę. Kursu "
                    "nie zgaduj"
                ) from None
        time.sleep(1 + proba)
    return None


def _okna(dni: Iterable[date]) -> list[tuple[date, date]]:
    """Zakresy pytań: daty blisko siebie w jednym, a pojedyncza stara faktura nie ciągnie wszystkich lat pomiędzy."""
    okna: list[tuple[date, date]] = []
    for d in sorted(set(dni)):
        if okna and (d - okna[-1][0]).days <= OKNO:
            okna[-1] = (okna[-1][0], d)
        else:
            okna.append((max(d - timedelta(WSTECZ), PIERWSZY), d))
    return okna


def pobierz(waluta: str, dni: Iterable[date]) -> list[Kurs]:
    """Kursy średnie, które obejmują podane dni, od najstarszego. Tabela A, a dla rzadszych walut B."""
    wynik = {}
    for od, do in _okna(dni):
        for tabela in "ab":
            if dane := _pobierz(f"{ADRES}/{tabela}/{waluta.lower()}/{od}/{do}/?format=json"):
                for r in dane["rates"]:
                    d = date.fromisoformat(r["effectiveDate"])
                    wynik[d] = Kurs(waluta, d, Decimal(str(r["mid"])), r["no"])
                break
    return [wynik[d] for d in sorted(wynik)]


# --- pozycje ------------------------------------------------------------------------------------------------------------


def waluta(t: str) -> str | None:
    """Kod waluty z tekstu: EUR, €, euro, zł. None: nie wiadomo (np. „kr” to trzy różne waluty)."""
    s = t.strip()
    if s.casefold() in _NAZWY:
        return _NAZWY[s.casefold()]
    return s.upper() if re.fullmatch(r"[A-Za-z]{3}", s) else None


def _waluta_przy(t: str) -> str | None:
    """Waluta dopisana do kwoty albo nagłówka: „1 200,00 €”, „Netto (EUR)”. Dwie różne: nie wiadomo."""
    znalezione = {w for m in _ZNAK.findall(t) if (w := _NAZWY.get(m.casefold()) or (m if m in _ZNANE else None))}
    return znalezione.pop() if len(znalezione) == 1 else None


# Kody z tabel A i B, które ludzie dopisują do kwot. Inne trzyliterowe słowa (VAT, NIP) to nie waluty.
_ZNANE = set(
    "PLN EUR USD GBP CHF CZK SEK NOK DKK HUF RON BGN HRK UAH JPY CNY TRY CAD AUD NZD ISK ILS ZAR BRL MXN INR KRW THB SGD "
    "HKD MYR IDR PHP CLP XDR AED SAR GEL MDL RSD KZT EGP MAD VND TWD QAR KWD ALL MKD BAM AMD AZN BYN RUB".split()
)


def _kwota(v: Any, t: str) -> Decimal | None:
    if isinstance(v, str):
        v = t = _ZNAK.sub("", v).replace("\u2212", "-").strip(" \u00a0")
    return porownanie._liczba(v, t)


@dataclass
class Pozycja:
    wiersz: seria.Wiersz
    kwoty: list[Decimal | None]  # w kolejności kolumn z kwotami
    waluta: str = ""
    kurs: Kurs | None = None
    mnoznik: Decimal = Decimal(1)  # ile docelowej waluty za jednostkę
    dzielnik: Decimal = Decimal(1)  # kurs waluty docelowej, gdy liczymy ze złotych
    wyniki: list[Decimal | None] = field(default_factory=list)
    problem: str = ""
    suma: bool = False  # wiersz „Razem”: bez kursu, najwyżej z sumą kolumny


def _ostatni_dzien(d: date, ktory: str) -> date:
    return d if ktory == Z_DNIA else d - timedelta(1)


def _bez_kursu(granica: date, kod: str, teraz: date) -> str:
    if granica >= teraz:
        return "kursu jeszcze nie ma, NBP ogłasza go w dni robocze około południa"
    if granica < PIERWSZY:
        return "NBP podaje kursy od 2.01.2002; sprawdź datę"
    return f"NBP nie ogłaszał wtedy kursu {kod}"


def policz(
    lista: seria.Lista,
    wiersze: list[seria.Wiersz],
    kwoty: list[str],
    data: str,
    kod: str,
    *,
    na: str = PLN,
    ktory: str = POPRZEDNI,
    zrodlo: Callable[[str, Iterable[date]], list[Kurs]] | None = None,
) -> list[Pozycja]:
    """Każda pozycja z kursem swojego dnia. `data` i `kod`: nazwa kolumny albo jedna wartość dla całej listy."""
    kolumny = {seria.klucz(k) for k in lista.kolumny}
    stala_data = None if seria.klucz(data) in kolumny else porownanie._data(data, data)
    if seria.klucz(data) not in kolumny and stala_data is None:
        raise BladPamieci(
            f"data: na liście nie ma kolumny „{data}”; są: {', '.join(lista.kolumny)}. Jeden dzień dla wszystkich podaj "
            "jako RRRR-MM-DD"
        )
    if brak := [k for k in kwoty if seria.klucz(k) not in kolumny]:
        raise BladPamieci(f"kwoty: na liście nie ma kolumny {', '.join(brak)}; są: {', '.join(lista.kolumny)}")
    z_kolumny = bool(kod) and seria.klucz(kod) in kolumny
    stala = waluta(kod) if kod and not z_kolumny else None
    if kod and not z_kolumny and not stala:
        raise BladPamieci(f"waluta: „{kod}” to ani kolumna z listy ({', '.join(lista.kolumny)}), ani kod, np. EUR")
    z_naglowka = {w for k in kwoty if (w := _waluta_przy(k))}

    pozycje: list[Pozycja] = []
    daty: dict[int, date] = {}
    for w in wiersze:
        surowe = [porownanie._wartosc(w, k) for k in kwoty]
        p = Pozycja(w, [_kwota(*x) for x in surowe])
        d = stala_data or porownanie._data(*porownanie._wartosc(w, data))
        tekst_daty = "" if stala_data else porownanie._wartosc(w, data)[1]
        p.suma = any(seria.klucz(t).split(" ")[0] in porownanie._SUMY for t in w.teksty.values() if t)
        if not any(t for _, t in surowe) or (p.suma and not (d and not stala_data)):
            if p.suma:
                pozycje.append(p)
            continue  # sam nagłówek działu albo podsumowanie
        p.suma = False
        pozycje.append(p)
        przy_kwocie = {x for _, t in surowe if (x := _waluta_przy(t))}
        t_waluty = porownanie._wartosc(w, kod)[1] if z_kolumny else ""
        podana = stala or (waluta(t_waluty) if z_kolumny else None)
        znane = przy_kwocie | ({podana} if podana else set()) or (set() if z_kolumny else z_naglowka)
        if zle := next((t for x, (_, t) in zip(p.kwoty, surowe, strict=True) if x is None and t), None):
            p.problem = f"„{skrot(zle, 30)}” to nie kwota"
        elif t_waluty and not podana:
            p.problem = f"nie wiem, jaka waluta to „{skrot(t_waluty, 20)}”; wpisz kod, np. EUR"
        elif len(znane) > 1:
            p.problem = f"dwie różne waluty ({', '.join(sorted(znane))})"
        elif not znane:
            p.problem = "nie wiadomo, w jakiej walucie"
        elif d is None:
            p.problem = f"„{skrot(tekst_daty, 20)}” to nie data" if tekst_daty else "brak daty"
        if len(znane) == 1:
            p.waluta = next(iter(znane))
        if d:
            daty[id(p)] = d

    liczone = [p for p in pozycje if not p.suma and not p.problem]
    if not liczone and pozycje and all(p.problem == "nie wiadomo, w jakiej walucie" for p in pozycje if not p.suma):
        raise BladPamieci(
            "nie wiadomo, w jakiej walucie są kwoty; podaj w polu waluta kolumnę z kodem albo jeden kod, np. EUR. Gdy tego "
            "nie widać w pliku, zapytaj człowieka"
        )
    teraz = dzis()
    potrzebne: dict[str, set[date]] = {}
    for p in liczone:
        granica = _ostatni_dzien(daty[id(p)], ktory)
        for k in {p.waluta, na} - {PLN} if p.waluta != na else ():
            potrzebne.setdefault(k, set())
            if PIERWSZY <= granica <= teraz + timedelta(3):
                potrzebne[k].add(min(granica, teraz))
    kursy = {k: (zrodlo or pobierz)(k, dni) if dni else [] for k, dni in potrzebne.items()}
    if nieznane := [k for k, x in kursy.items() if not x and potrzebne[k]]:
        if set(nieznane) == set(kursy):
            raise BladPamieci(
                f"NBP nie ogłasza kursu {', '.join(nieznane)} z tych dni; sprawdź kod waluty (np. EUR, USD, CZK) i daty"
            )

    def znajdz(k: str, granica: date) -> Kurs | None:
        dni = [x.dzien for x in kursy[k]]
        i = bisect_right(dni, granica)
        x = kursy[k][i - 1] if i else None
        if x is None or (granica - x.dzien).days > WSTECZ:
            return None
        # Dzisiejszej tabeli jeszcze nie ma, a dzień jest roboczy: wczorajszy kurs byłby niewłaściwy.
        if x.dzien < granica and granica >= teraz and any(
            _roboczy(x.dzien + timedelta(i)) for i in range(1, (granica - x.dzien).days + 1)
        ):  # fmt: skip
            return None
        return x

    for p in liczone:
        granica = _ostatni_dzien(daty[id(p)], ktory)
        if p.waluta != na:
            zrodlowy = znajdz(p.waluta, granica) if p.waluta != PLN else None
            docelowy = znajdz(na, granica) if na != PLN else None
            brak_dla = p.waluta if p.waluta != PLN and not zrodlowy else na if na != PLN and not docelowy else ""
            if brak_dla:
                p.problem = _bez_kursu(granica, brak_dla, teraz)
                continue
            p.kurs = zrodlowy or docelowy
            if zrodlowy and docelowy:
                p.mnoznik = (zrodlowy.wartosc / docelowy.wartosc).quantize(Decimal("0.000001"), ROUND_HALF_UP)
            elif zrodlowy:
                p.mnoznik = zrodlowy.wartosc
            elif docelowy:
                p.dzielnik = docelowy.wartosc
        p.wyniki = [None if x is None else (x * p.mnoznik / p.dzielnik).quantize(_GR, ROUND_HALF_UP) for x in p.kwoty]
    return pozycje


def _wielkanoc(rok: int) -> date:
    a, b, c = rok % 19, rok // 100, rok % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    x = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * x) // 451
    miesiac, dzien = divmod(h + x - 7 * m + 114, 31)
    return date(rok, miesiac, dzien + 1)


def _roboczy(d: date) -> bool:
    stale = {(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 24), (12, 25), (12, 26)}
    ruchome = {_wielkanoc(d.year) + timedelta(1), _wielkanoc(d.year) + timedelta(60)}
    return d.weekday() < 5 and (d.month, d.day) not in stale and d not in ruchome


# --- wynik w pliku ------------------------------------------------------------------------------------------------------


def _wspolczynnik(p: Pozycja) -> Decimal:
    return p.dzielnik if p.dzielnik != 1 else p.mnoznik


def _opis_kursu(p: Pozycja, co: str) -> Any:
    if p.problem:
        return f"do sprawdzenia: {p.problem}" if co == "tabela" else None
    if co == "kurs":
        return _wspolczynnik(p)
    if p.kurs is None:
        return None
    return p.kurs.dzien if co == "data_kursu" else p.kurs.tabela


_FORMATY = {"kurs": "0.0000##", "data_kursu": "dd\\.mm\\.yyyy", "tabela": "General"}


def wpisz(
    plik: Path,
    cel: Path,
    lista: seria.Lista,
    pozycje: list[Pozycja],
    kwoty: list[tuple[str, str]],
    opisy: dict[str, str],
) -> list[str]:
    """Kopia pliku człowieka z kursem i kwotami w kolumnach o podanych nazwach; których nie ma, dochodzą z prawej."""
    try:
        s = zmiany_arkusza.Skoroszyt(plik)
    except zipfile.BadZipFile as e:
        raise BladPamieci(f"{plik.name}: tego pliku nie da się otworzyć jako Excel (uszkodzony albo z hasłem)") from e
    with s.paczka:
        ark = s.arkusz(lista.arkusz)
        nazwy = [*opisy.values(), *(do for _, do in kwoty)]
        nowe = [n for n in nazwy if seria.klucz(n) not in lista.miejsca]
        miejsca = dict(lista.miejsca)
        wzor = lista.miejsca[seria.klucz(kwoty[0][0])]
        for i, n in enumerate(nowe, s.wolna_kolumna(ark, lista.naglowek, max(lista.miejsca.values()), len(nowe))):
            miejsca[seria.klucz(n)] = i
            s.naglowek(ark, lista.naglowek, i, n, max(lista.miejsca.values()))
        dodane = {miejsca[seria.klucz(n)] for n in nowe}
        formuly, zmienione = [], []

        def daj(w: int, k: int, v: Any, format_: str) -> None:
            w, k = ark.pierwsza_ze_scalonej(w, k)
            stara = s.wartosc(ark.komorki[w, k]) if (w, k) in ark.komorki else None
            if k in dodane:
                s.wyglad(ark, w, k, wzor, format_)
            elif isinstance(stara, str) and stara.startswith("="):
                formuly.append(zmiany_arkusza._adres(w, k))
                return
            elif stara not in (None, "") and isinstance(v, Decimal) and _kwota(stara, str(stara)) != v:
                zmienione.append(zmiany_arkusza._adres(w, k))
            elif stara in (None, "") and format_ != "General":
                s.wyglad(ark, w, k, k, format_, tylko_ogolny=True)
            if v is not None or k not in dodane:
                s.ustaw(ark, w, k, v)

        for p in pozycje:
            nr = p.wiersz.nr
            if not p.suma:
                for co, n in opisy.items():
                    if (v := _opis_kursu(p, co)) is not None or miejsca[seria.klucz(n)] in dodane:
                        daj(nr, miejsca[seria.klucz(n)], v, _FORMATY[co])
            else:  # w wierszu z sumą ramka i tło ciągną się też przez kolumny z kursem
                for k in (k for n in opisy.values() if (k := miejsca[seria.klucz(n)]) in dodane):
                    s.wyglad(ark, nr, k, wzor, "General")
            for i, (z, do) in enumerate(kwoty):
                k_z, k_do = lista.miejsca[seria.klucz(z)], miejsca[seria.klucz(do)]
                kom = ark.komorki.get((nr, k_z))
                stara = s.wartosc(kom) if kom is not None else None
                if p.suma:
                    v: Any = _suma_obok(stara, k_z, k_do)
                    if v is None and k_do not in dodane:
                        continue
                elif p.problem or p.wyniki[i] is None:
                    v = None
                elif isinstance(stara, str) and not stara.startswith("=") or "kurs" not in opisy:
                    v = p.wyniki[i]
                else:
                    znak = "/" if p.dzielnik != 1 else "*"
                    adres = zmiany_arkusza._adres
                    v = f"=ROUND({adres(nr, k_z)}{znak}{adres(nr, miejsca[seria.klucz(opisy['kurs'])])},2)"
                if k_do not in dodane and p.problem:
                    continue
                daj(nr, k_do, v, "#,##0.00")
        for co, n in opisy.items():
            if seria.klucz(n) in map(seria.klucz, nowe):
                s.szerokosc(ark, miejsca[seria.klucz(n)], {"kurs": 11, "data_kursu": 12, "tabela": 18}[co])
        for _, do in kwoty:
            if miejsca[seria.klucz(do)] in dodane:
                s.szerokosc(ark, miejsca[seria.klucz(do)], max(14, min(len(do) + 2, 30)))
        s.zapisz(cel)
    uwagi = list(s.uwagi)
    if formuly:
        uwagi.append(f"W {skrot(', '.join(formuly), 150)} były formuły człowieka, zostały i policzą się same.")
    if zmienione:
        uwagi.append(f"Zastąpiłem wcześniejsze wartości, inne niż z NBP: {skrot(', '.join(zmienione), 150)}.")
    return uwagi


def _suma_obok(stara: Any, z: int, do: int) -> str | None:
    """Suma pod kolumną z kwotami, przepisana na nową kolumnę. Inne formuły zostawiamy człowiekowi."""
    if not isinstance(stara, str) or not re.fullmatch(r"(?i)=\s*(SUM|SUBTOTAL)\([^()!]+\)", stara):
        return None
    litery = {x.upper() for x in re.findall(r"\$?([A-Za-z]{1,3})\$?\d+", stara)}
    a, b = zmiany_arkusza._litery(z), zmiany_arkusza._litery(do)
    return re.sub(r"(?<![A-Za-z])(\$?)[A-Za-z]{1,3}(\$?\d+)", rf"\g<1>{b}\g<2>", stara) if litery == {a} else None


def zapisz(
    cel: Path,
    lista: seria.Lista,
    pozycje: list[Pozycja],
    kwoty: list[tuple[str, str]],
    opisy: dict[str, str],
    data: str,
) -> None:
    """Nowy skoroszyt: cała lista (z CSV, starego Excela albo z rozmowy) i obok kurs z kwotami."""
    zrodla = {seria.klucz(z) for z, _ in kwoty}
    nowe = {seria.klucz(n) for n in (*opisy.values(), *(do for _, do in kwoty))}
    kolumny = [k for k in lista.kolumny if seria.klucz(k) not in nowe]
    wiersze = []
    for p in pozycje:
        if p.suma:
            continue
        r: list[tuple[Any, str, dict]] = []
        for k in kolumny:
            v, t = porownanie._wartosc(p.wiersz, k)
            if seria.klucz(k) in zrodla:
                x = _kwota(v, t)
                r.append((v if x is None else x, t, {} if x is None else {"num_format": "#,##0.00"}))
            else:
                r.append((porownanie._data(v, t) or v if seria.klucz(k) == seria.klucz(data) else v, t, {}))
        for co in opisy:
            v = _opis_kursu(p, co)
            styl = {"num_format": _FORMATY[co]} if co == "kurs" and v is not None else {}
            r.append((v, seria.tekst(v), styl))
        for i in range(len(kwoty)):
            v = None if p.problem else p.wyniki[i]
            r.append((v, seria.tekst(v, "#,##0.00"), {} if v is None else {"num_format": "#,##0.00"}))
        wiersze.append(r)
    pis = porownanie._Pisarz(cel)
    pis.arkusz("Kursy NBP", [*kolumny, *opisy.values(), *(do for _, do in kwoty)], wiersze)
    pis.wb.close()


# --- odpowiedź ----------------------------------------------------------------------------------------------------------


def pieniadze(x: Decimal, kod: str) -> str:
    return f"{x:,.2f}".replace(",", " ").replace(".", ",") + f" {'zł' if kod == PLN else kod}"


def podsumuj(pozycje: list[Pozycja], kwoty: list[tuple[str, str]], na: str, ile_wierszy: int = 12) -> str:
    dobre = [p for p in pozycje if not p.suma and not p.problem]
    zdania = []
    for i, (z, _) in enumerate(kwoty):
        waluty = dict.fromkeys(p.waluta for p in dobre if p.wyniki[i]) or dict.fromkeys(
            p.waluta for p in dobre if p.wyniki[i] is not None
        )
        czesci = []
        for k in waluty:
            te = [p for p in dobre if p.waluta == k and p.wyniki[i] is not None]
            razem = pieniadze(sum((p.kwoty[i] for p in te), Decimal(0)), k)
            wynik = pieniadze(sum((p.wyniki[i] for p in te), Decimal(0)), na)
            czesci.append(f"{razem} (pozycji: {len(te)})" + (f" = {wynik}" if k != na else ""))
        calosc = sum((p.wyniki[i] for p in dobre if p.wyniki[i] is not None), Decimal(0))
        zdania.append(f"{z}: {'; '.join(czesci)}" + (f"; razem {pieniadze(calosc, na)}." if len(waluty) > 1 else "."))
    if len(dobre) <= ile_wierszy:
        for p in dobre:
            if p.kurs:
                kwota = next((k, w) for k, w in zip(p.kwoty, p.wyniki, strict=True) if k is not None)
                kurs = f"{_wspolczynnik(p):f}".replace(".", ",")
                zdania.append(
                    f"Wiersz {p.wiersz.nr}: {pieniadze(kwota[0], p.waluta)} po {kurs} ({p.kurs.tabela} z "
                    f"{p.kurs.dzien:%d.%m.%Y}) = {pieniadze(kwota[1], na)}."
                )
    if zle := [p for p in pozycje if p.problem]:
        powody: dict[str, list[int]] = {}
        for p in zle:
            powody.setdefault(p.problem, []).append(p.wiersz.nr)
        zdania.append(
            f"NIEPRZELICZONE, nie ma ich w sumach ({len(zle)}): "
            + "; ".join(f"wiersz {seria._numery(n)}: {powod}" for powod, n in powody.items())
            + "."
        )
    return " ".join(zdania)
