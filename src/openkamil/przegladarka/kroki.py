"""Kilka kroków na stronie w jednym wywołaniu: cały formularz naraz, a nie pole po polu.

Każdy krok idzie tą samą drogą co pojedyncze narzędzie (`_klik`, `_wpisz`, `_nacisnij`), więc zasady zgody, haseł i
cudzych skrzynek są jedne: paczka niczego nie obchodzi, tylko staje tam, gdzie pojedyncze kliknięcie by odmówiło.
Okno jest zajęte na jeden krok, a nie na całą paczkę."""

from __future__ import annotations

import time
from contextlib import suppress
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import czekanie, po_kliknieciu
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony
from openkamil.przegladarka.okno import nazwa_klawisza
from openkamil.przegladarka.strona import do_wybieraka, opis_elementu

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.przegladarka.okno import Przegladarka

NAJWIECEJ = 60
NAJDLUZEJ_S = 120.0  # z odczytem na koniec mieści się w limicie narzędzi u dostawców AI
NA_ELEMENT_S = 5.0  # po wcześniejszym kroku strona dorysowuje pola, włącza przyciski i wczytuje listy
NA_TEKST_S = 60.0
CZYNNOSCI = ("wpisz", "zaznacz", "kliknij", "klawisz", "czekaj")
DO_ZAZNACZANIA = ("checkbox", "radio", "switch")


@dataclass
class _Paczka:
    p: Praca
    b: Przegladarka
    odczyt: Any  # numery w krokach są z tego odczytu
    koniec: float = field(default_factory=lambda: time.monotonic() + NAJDLUZEJ_S)
    zrobione: list[str] = field(default_factory=list)
    uwagi: list[str] = field(default_factory=list)
    zaczete: bool = False  # w bieżącym kroku coś już poszło na stronę
    element: tuple[str, str] | None = None  # rola i nazwa elementu z bieżącego kroku
    klik: tuple[str, str, po_kliknieciu.Chwila] | None = (
        None  # ostatni krok, który mógł coś wysłać: opis, karta, chwila
    )

    @property
    def zostalo(self) -> float:
        return self.koniec - time.monotonic()


def _krok(k: object, i: int) -> dict:
    """Krok z argumentów po sprawdzeniu, zanim cokolwiek ruszy się na stronie."""
    if not isinstance(k, dict):
        raise BladPamieci(f'krok {i}: podaj obiekt, np. {{"nr": 3, "wpisz": "Jan"}}')
    k = {n: w for n, w in k.items() if w is not None}
    co = [c for c in CZYNNOSCI if c in k and not (c == "kliknij" and k[c] is False)]
    if obce := set(k) - {"nr", "nazwa", *CZYNNOSCI}:
        raise BladPamieci(
            f"krok {i}: nie znam „{sorted(obce)[0]}”. Krok to nr albo nazwa i jedno z: {', '.join(CZYNNOSCI)}"
        )
    if len(co) != 1:
        raise BladPamieci(f"krok {i}: podaj dokładnie jedną czynność z: {', '.join(CZYNNOSCI)}")
    czynnosc, w = co[0], k[co[0]]
    if czynnosc in ("wpisz", "klawisz", "czekaj"):
        if isinstance(w, bool) or not isinstance(w, str | int | float):
            raise BladPamieci(f"krok {i}: „{czynnosc}” to tekst")
        w = str(w)
    elif not isinstance(w, bool):
        raise BladPamieci(f"krok {i}: „{czynnosc}” to true" + (" albo false" if czynnosc == "zaznacz" else ""))
    if czynnosc == "klawisz":
        try:
            nazwa_klawisza(w)
        except Exception as e:
            raise BladPamieci(f"krok {i}: {e}") from e
    wynik = {"co": czynnosc, "wartosc": w, "nr": None, "nazwa": str(k.get("nazwa") or "").strip()}
    if (n := k.get("nr")) is not None:
        if isinstance(n, bool) or not str(n).strip("[] ").isdigit():
            raise BladPamieci(f"krok {i}: nr to numer elementu z odczytu")
        wynik["nr"] = int(str(n).strip("[] "))
    if czynnosc in ("wpisz", "zaznacz", "kliknij") and wynik["nr"] is None and not wynik["nazwa"]:
        raise BladPamieci(f"krok {i}: podaj nr elementu z odczytu albo jego nazwę widoczną na stronie")
    return wynik


def _opis(k: dict) -> str:
    gdzie = f"[{k['nr']}]" if k["nr"] is not None else f"„{k['nazwa']}”"
    if k["co"] == "wpisz":
        return f"wpisz w {gdzie}"
    if k["co"] == "zaznacz":
        return f"{'zaznacz' if k['wartosc'] else 'odznacz'} {gdzie}"
    return f"kliknij {gdzie}" if k["co"] == "kliknij" else f"{k['co']} „{k['wartosc']}”"


# --- element, którego dotyczy krok -------------------------------------------------------------------------------------
def _odszukaj(s: _Paczka, **czego: Any) -> dict:
    o = s.p.odczyt_strony
    r = s.b.js(o.karta, "odszukaj", znacznik=o.znacznik, wolny=max(o.elementy, default=0) + 1, **czego) or {"ile": 0}
    if r["ile"] == 1:
        o.elementy.setdefault(r["nr"], r)
    return r


def _spojrz(s: _Paczka, k: dict) -> tuple[int | None, dict, str]:
    """(numer, element, czego brakuje). Element bez numeru: strona go nie ma albo pasuje kilka."""
    o, nr = s.p.odczyt_strony, k["nr"]
    if nr is None:
        r = _odszukaj(s, nazwa=k["nazwa"], rodzaj=k["co"])
        if r["ile"] > 1:
            s.element = (r["takie"][0]["rola"], r["takie"][0]["nazwa"])
            swieze = not s.zrobione and not s.zaczete  # inaczej na koniec będzie nowy odczyt i nowe numery
            takie = "; ".join(
                (f"[{e['nr']}] " if swieze and e.get("nr") else "")
                + opis_elementu(e)
                + (f" przy „{e['obok'][:80]}”" if e.get("obok") not in ("", e["nazwa"]) else "")
                for e in r["takie"]
            )
            return None, {}, f"„{k['nazwa']}” pasuje do kilku elementów: {takie}. Wybierz jeden i podaj jego nr"
        if not r["ile"]:
            po_co = {"wpisz": "pola", "zaznacz": "pola zaznaczenia"}.get(k["co"], "elementu")
            return None, {}, f"na stronie nie widać {po_co} „{k['nazwa']}”"
        nr = r["nr"]
    elif o is not s.odczyt:
        return None, {}, f"strona jest już inna, więc numer [{nr}] jej nie dotyczy. Dalsze pola wskaż przez nazwę"
    dawny = o.elementy.get(nr) or {}
    el = s.b.js(o.karta, "cel", znacznik=o.znacznik, nr=nr)
    if not el and dawny.get("nazwa"):  # ta sama strona narysowana od nowa
        r = _odszukaj(s, rola=dawny["rola"], nazwa=dawny["nazwa"], nr=nr)
        el = s.b.js(o.karta, "cel", znacznik=o.znacznik, nr=nr) if r["ile"] == 1 else None
    if not el:
        return None, {}, f"elementu [{nr}] nie ma już na stronie"
    bylo, jest = dawny.get("nazwa") or "", el.get("nazwa") or ""
    if k["co"] == "kliknij" and bylo and jest and bylo != jest:
        return None, el, f"[{nr}] to teraz „{jest}”, a w odczycie był to „{bylo}”"
    return nr, el, ""


def _gotowy(k: dict, el: dict) -> bool:
    if el.get("wylaczony"):
        return False
    return not el.get("tylko_odczyt") if k["co"] == "wpisz" else not el.get("zaslonieto")


def _element(s: _Paczka, k: dict) -> tuple[int, dict]:
    """Element gotowy do użycia. Blokadę okna oddajemy między spojrzeniami."""
    do = time.monotonic() + min(NA_ELEMENT_S, max(0.0, s.zostalo))
    while True:
        with npz._blokada:
            nr, el, brak = _spojrz(s, k)
        koniec = time.monotonic() >= do or (k["nr"] is not None and s.p.odczyt_strony is not s.odczyt)
        if el:
            s.element = (str(el.get("rola") or ""), str(el.get("nazwa") or ""))
        if nr is not None and (koniec or _gotowy(k, el)):
            return nr, el
        if koniec:
            raise BladPamieci(brak)
        time.sleep(0.2)


# --- pojedyncze kroki --------------------------------------------------------------------------------------------------
def _wpisz(s: _Paczka, k: dict) -> str:
    nr, el = _element(s, k)
    tekst, do = k["wartosc"], time.monotonic() + NA_ELEMENT_S
    while True:
        try:
            with npz._blokada:
                npz._wpisz(s.p, {"nr": nr, "tekst": tekst})
            break
        except BladPamieci:  # lista, która zależy od poprzedniego pola, wczytuje się chwilę
            if el.get("rola") != "select" or time.monotonic() >= do:
                raise
        time.sleep(0.3)
    s.zaczete = True
    o = s.p.odczyt_strony
    with npz._blokada:
        po = s.b.js(o.karta, "cel", znacznik=o.znacznik, nr=nr) or {}
    jest, chce = str(po.get("wartosc") or ""), do_wybieraka(el.get("ustawiane") or "", tekst)
    if po and tekst.strip() and not jest:
        raise BladPamieci(f"strona nie przyjęła „{tekst}”: pole „{el.get('nazwa') or ''}” jest dalej puste")
    if po and not po.get("haslo") and _scisk(jest)[:250] != _scisk(chce)[:250]:
        s.uwagi.append(f"W polu „{el.get('nazwa') or ''}” jest „{jest}” (miało być „{tekst}”).")
    return f"„{el.get('nazwa') or ''}”"


def _scisk(t: str) -> str:
    return "".join(t.split()).casefold()


def _zaznacz(s: _Paczka, k: dict) -> str:
    nr, el = _element(s, k)
    nazwa, chce = f"„{el.get('nazwa') or ''}”", k["wartosc"]
    if el.get("rola") not in DO_ZAZNACZANIA:
        raise BladPamieci(f"{opis_elementu(el)} to nie pole zaznaczenia. Do niego jest kliknij albo wpisz")
    if (el.get("wartosc") == "zaznaczone") == chce:
        return f"{nazwa} (już było {'zaznaczone' if chce else 'odznaczone'})"
    if not chce and el["rola"] == "radio":
        raise BladPamieci(f"opcji {nazwa} nie da się odznaczyć; zaznacz inną z tej grupy")
    with npz._blokada:
        b, karta, _, chwila = npz._klik(s.p, nr)
    s.zaczete, s.klik = True, (_opis(k), karta, chwila)
    do = time.monotonic() + 2.5
    while True:
        with npz._blokada:
            _, po, _ = _spojrz(s, {**k, "nr": nr})
        if po and (po.get("wartosc") == "zaznaczone") == chce:
            return f"{'zaznaczono' if chce else 'odznaczono'} {nazwa}"
        if time.monotonic() >= do:
            break
        time.sleep(0.15)
    if po:
        raise BladPamieci(f"kliknięto {nazwa}, ale strona nie zmieniła zaznaczenia")
    with npz._blokada:
        b.czekaj(karta, 10)  # zaznaczenie przeniosło na inną stronę
    return f"kliknięto {nazwa}"


def _kliknij(s: _Paczka, k: dict) -> str:
    nr, el = _element(s, k)
    with npz._blokada:
        b, karta, el, chwila = npz._klik(s.p, nr)
        s.zaczete, s.klik = True, (_opis(k), karta, chwila)
        with suppress(OkienkoStrony):  # powie o nim `_po_kroku`
            b.czekaj(karta, 10)
        nowa, dopisek = npz._karta_po_kliknieciu(b, karta, chwila.karty)
        if nowa != karta:
            s.uwagi.append(dopisek.strip())
            npz._ponumeruj(s.p, b, nowa)
    return f"kliknięto „{el.get('nazwa') or ''}”"


def _klawisz(s: _Paczka, k: dict) -> str:
    nazwa, _ = nazwa_klawisza(k["wartosc"])
    o = s.p.odczyt_strony
    with npz._blokada:
        _, chwila = npz._nacisnij(s.p, s.b, o.karta, k["wartosc"], nazwa)
    s.zaczete = True
    if nazwa == "enter":
        s.klik = (_opis(k), o.karta, chwila)
    return f"klawisz {nazwa}"


def _czekaj(s: _Paczka, k: dict) -> str:
    teksty = [x.strip() for x in k["wartosc"].split("|") if x.strip()]
    if not teksty:
        raise BladPamieci("podaj tekst, który ma się pojawić")
    c, do = czekanie._Czekanie(teksty=teksty), min(NA_TEKST_S, s.zostalo)
    while c.minelo < do:
        with npz._blokada:
            if czekanie._spojrz(s.b, s.p.odczyt_strony.karta, c):
                return f"jest „{k['wartosc']}”"
        if przerwa := czekanie._przerwij(s.p):
            raise BladPamieci(przerwa)
        time.sleep(0.4)
    raise BladPamieci(
        f"po {round(do)} s na stronie nie ma „{k['wartosc']}”. Dłużej czeka przegladarka_czekaj. {czekanie.NIE_KLIKAJ}"
    )


KROKI = {"wpisz": _wpisz, "zaznacz": _zaznacz, "kliknij": _kliknij, "klawisz": _klawisz, "czekaj": _czekaj}


def _uwaga(s: _Paczka) -> str:
    """Serwer odmówił albo pokazał się błąd po ostatnim kliknięciu: dalsze kroki i „zrobione” byłyby nieprawdą."""
    if s.klik is None:
        return ""
    co, karta, chwila = s.klik
    with npz._blokada:
        x = po_kliknieciu.uwaga(s.b, karta, chwila).strip()
    return f"Po „{co}”: {x[:1].lower()}{x[1:]}" if x else ""


def _miejsce(adres: str) -> tuple:
    a = urlsplit(adres)
    return a.scheme, a.netloc, a.path, a.fragment if a.fragment.startswith(("/", "!")) else ""


def _po_kroku(s: _Paczka) -> None:
    """Czy strona pyta w okienku i czy to jeszcze ta sama strona. Na nowej obowiązują jej zasady i nowe numery."""
    o = s.p.odczyt_strony
    with npz._blokada:
        try:
            st = s.b.js(o.karta, "stan") or {}
        except OkienkoStrony:
            raise
        except BladCDP:  # właśnie przechodzi dalej
            s.b.czekaj(o.karta, 10)
            st = s.b.js(o.karta, "stan") or {}
        if _miejsce(st.get("adres") or "") != _miejsce(o.adres):
            npz._ponumeruj(s.p, s.b, o.karta)
    if (o := s.p.odczyt_strony).okienko:
        raise OkienkoStrony(o.okienko)


# --- całość ------------------------------------------------------------------------------------------------------------
def _start(p: Praca) -> _Paczka:
    with npz._blokada:
        o = p.odczyt_strony
        b = npz.okno(o.przegladarka) if o is not None else npz._moje(p)
        if not b.dziala():
            raise BladPamieci("okno internetowe Kamila jest zamknięte; najpierw przegladarka_otworz z adresem strony")
        if o is None:
            npz._ponumeruj(p, b, npz._moja_karta(p, b))
            o = p.odczyt_strony
        if o.okienko:
            raise BladPamieci(
                "strona pyta w okienku. Najpierw na nie odpowiedz (przegladarka_kliknij z numerem z odczytu), a potem "
                "zrób resztę kroków"
            )
        npz._pilnuj_karty(p, b, o.karta)
    return _Paczka(p, b, o)


def _braki(s: _Paczka) -> str:
    o = s.p.odczyt_strony
    if o is None or o.okienko:
        return ""
    with suppress(BladCDP):
        pola = s.b.js(o.karta, "braki", znacznik=o.znacznik) or []
        if pola:
            return "Do uzupełnienia albo poprawy przed wysłaniem:\n" + "\n".join(
                f"- {f'[{x["nr"]}] ' if x.get('nr') else ''}„{x['nazwa']}”" + (f": {x['powod']}" if x["powod"] else "")
                for x in pola
            )
    return ""


def _teraz(s: _Paczka) -> str:
    """Pod jakim numerem jest w nowym odczycie element, na którym stanęło."""
    if s.element is None or s.p.odczyt_strony is None or s.p.odczyt_strony.okienko:
        return ""
    nry = [n for n, e in s.p.odczyt_strony.elementy.items() if (e.get("rola"), e.get("nazwa")) == s.element]
    if len(nry) > 1:
        return f" W odczycie niżej to jeden z: {', '.join(f'[{n}]' for n in nry[:8])}."
    return f" W odczycie niżej to [{nry[0]}]." if nry else ""


@npz._bez_blokady
def _wykonaj(p: Praca, a: dict) -> str:
    lista = a["kroki"]
    if not lista:
        raise BladPamieci('podaj kroki, np. [{"nr": 3, "wpisz": "Jan"}, {"nr": 5, "zaznacz": true}]')
    if len(lista) > NAJWIECEJ:
        raise BladPamieci(f"najwyżej {NAJWIECEJ} kroków w jednym wywołaniu; resztę podaj w następnym")
    kroki = [_krok(k, i) for i, k in enumerate(lista, 1)]
    s, stop = _start(p), ""
    for i, k in enumerate(kroki, 1):
        if i > 1 and (przerwa := czekanie._przerwij(p)):
            stop = przerwa
            break
        if s.zostalo <= 0:
            stop = "Minął czas na jedno wywołanie; resztę kroków podaj w następnym."
            break
        s.zaczete, s.element = False, None
        if k["co"] == "wpisz":  # pole może pytać serwer o podpowiedzi i je porzucać: to nie wynik kliknięcia
            s.klik = None
        try:
            zrobiono = KROKI[k["co"]](s, k)
            s.zrobione.append(zrobiono)
            if stop := _uwaga(s):
                break
            if k["co"] != "czekaj":
                _po_kroku(s)
        except OkienkoStrony:
            if len(s.zrobione) < i:
                s.zrobione.append(_opis(k))
            stop = "Strona pyta w okienku i czeka na odpowiedź."
            break
        except (BladPamieci, BladCDP) as e:
            if not s.zrobione and not s.zaczete:
                raise
            blad = e if isinstance(e, BladPamieci) else npz._jako_blad_pamieci(e)
            stop = f"Krok {i} ({_opis(k)}) się nie udał: {blad}"
            if x := _uwaga(s):
                stop = f"{stop.rstrip('.')}. {x}"
            break
    return _wynik(s, kroki, stop)


def _wynik(s: _Paczka, kroki: list[dict], stop: str) -> str:
    ile, n = len(kroki), len(s.zrobione)
    with npz._blokada:
        o = s.p.odczyt_strony
        karta = o.karta if s.b.dziala() and s.b._jest(o.karta) else npz._moja_karta(s.p, s.b)
        with suppress(OkienkoStrony, BladCDP):
            if stop:
                s.b.czekaj(karta, 5)
        odczyt = npz._odczytaj(s.p, s.b, karta)
        stop = stop or _uwaga(s)  # serwer mógł odpowiedzieć dopiero teraz
        braki = "" if stop else _braki(s)
    if not stop:
        linie = [f"Zrobione wszystkie kroki ({ile})."]
    else:
        zakres = {0: "żaden krok", 1: "krok 1"}.get(n, f"kroki 1–{n}")
        linie = [f"Zrobione: {zakres} z {ile}" + (f" ({', '.join(s.zrobione)})." if n else "."), stop + _teraz(s)]
        zostaly = kroki[n:] if "się nie udał" not in stop else kroki[n + 1 :]
        if zostaly:
            od = ile - len(zostaly) + 1
            linie.append(
                f"Nie zrobione: {f'krok {ile}' if od == ile else f'kroki {od}–{ile}'}. Zrobionych nie powtarzaj; "
                "numery są nowe."
            )
    return "\n".join([*linie, *s.uwagi, *([braki] if braki else [])]) + "\n\n" + odczyt


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    return [
        Narzedzie(
            "przegladarka_kroki",
            "Kilka kroków na stronie w jednym wywołaniu, np. cały formularz naraz i przejście dalej. Kroki idą po kolei; "
            "pierwszy nieudany zatrzymuje resztę. Zwraca, co zrobione, czego strona jeszcze wymaga, i nowy odczyt. "
            "Wysłanie, płatność, zapis i hasła jak przy pojedynczym kliknięciu: na nich paczka staje i mówi, co dalej.",
            {
                "kroki": (
                    {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "nr": {"type": "integer", "description": "numer elementu z ostatniego odczytu"},
                                "nazwa": {
                                    "type": "string",
                                    "description": "zamiast nr: nazwa pola albo przycisku, np. gdy pojawi się dopiero po "
                                    "wcześniejszym kroku",
                                },
                                "wpisz": {
                                    "type": "string",
                                    "description": "tekst do pola (zastępuje obecny), pozycja listy, data, godzina albo "
                                    "wartość suwaka",
                                },
                                "zaznacz": {
                                    "type": "boolean",
                                    "description": "pole zaznaczenia albo opcja: true, false",
                                },
                                "kliknij": {"type": "boolean", "description": "true: kliknij"},
                                "klawisz": {"type": "string", "description": "np. esc albo tab (bez nr)"},
                                "czekaj": {"type": "string", "description": "aż pojawi się ten tekst (bez nr)"},
                            },
                            "additionalProperties": False,
                        },
                    },
                    True,
                    'np. [{"nr": 3, "wpisz": "Jan"}, {"nr": 7, "zaznacz": true}, {"nazwa": "Dalej", "kliknij": true}]',
                ),
            },
            _wykonaj,
            "W kroku nr albo nazwa i jedna czynność. Zaznaczonego nie odznacza, jeśli ma być zaznaczone.",
            wlaczone=npz.wlaczone,
        )
    ]
