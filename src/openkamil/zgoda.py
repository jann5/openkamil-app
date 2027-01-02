"""Karta zgody (PELNA_PRACA_PLAN.md, A1): to, co człowiek widzi i klika, niezależnie od miejsca (Slack, aplikacja).

Szkic i jego stany są w `szkice.py` (E1). Tu jest wspólna część warstwy rozmowy:
- `opis`: co Kamil chce zrobić, komu i gdzie, prostym językiem, do karty w Slacku i w aplikacji;
- `zapamietaj_karte` / `karta`: gdzie w Slacku wisi karta szkicu, żeby po kliknięciu w aplikacji zdjąć z niej przyciski;
- `polecenie_poprawki`: „Popraw” to odrzucenie z uwagą i nowe zadanie w tym samym wątku; to jest treść tego zadania.
"""

from __future__ import annotations

import contextlib
import json
import threading
from dataclasses import dataclass

from openkamil import karta_zbiorcza
from openkamil.db import sesja
from openkamil.db.modele import Meta
from openkamil.szkice import BLAD, CZEKA, ODRZUCONY, WYGASL, WYKONANY, ZASTAPIONY, ZATWIERDZONY, WidokSzkicu
from openkamil.zdania_serwera import tu

# Argumenty, z których da się powiedzieć „komu”. Kolejność: pierwszy znaleziony wygrywa.
_KOMU = ("do", "komu", "odbiorca", "odbiorcy", "adresat", "adresaci", "email", "mail", "uczestnicy", "kanal")
_STAN = {
    CZEKA: "Czeka na Twoją zgodę",
    ZATWIERDZONY: "Zatwierdzone, wykonuję",
    WYKONANY: "Zrobione",
    ODRZUCONY: "Odrzucone",
    BLAD: "Nie udało się",
    ZASTAPIONY: "Zastąpiona nowszą",
    WYGASL: "Wygasło",
}


@dataclass(frozen=True)
class Opis:
    co: str
    komu: str | None
    gdzie: str | None  # None: szkic tego nie mówi


def _krotko(v: object, ile: int = 200) -> str:
    if isinstance(v, (list, tuple)):
        v = ", ".join(str(x) for x in v)
    t = " ".join(str(v).split())
    return t if len(t) <= ile else t[: ile - 1].rstrip() + "…"


def _odbiorcy(kto: list[str], ile: int = 1000) -> str | None:
    """Każdy odbiorca raz. Gdy lista się nie mieści, karta mówi, ilu brakuje, zamiast uciąć po cichu."""
    osoby: list[str] = []
    for x in kto:
        czesci = [c.strip() for c in x.replace(";", ",").split(",") if c.strip()]
        osoby += czesci if all("@" in c for c in czesci) else [x]  # „Kowalski, Jan” to jedna osoba
    osoby = list(dict.fromkeys(osoby))
    widac = len(osoby)
    while widac > 1 and len(", ".join(osoby[:widac])) > ile:
        widac -= 1
    tekst = _krotko(osoby[:widac], ile)
    return (tekst + (f" i jeszcze {len(osoby) - widac}" if widac < len(osoby) else "")) or None


def _odbiorca(narzedzie: str, a: dict) -> str | None:
    if narzedzie == "slack_napisz":
        from openkamil.kanaly.slack_wpis import cel
        from openkamil.pamiec import BladPamieci

        with contextlib.suppress(BladPamieci):  # zły argument: zostaje surowy
            return cel(a.get("kanal") or "").etykieta
    return next((_krotko(a[k], 100_000) for k in _KOMU if a.get(k)), None)


def opis(sz: WidokSzkicu) -> Opis:
    """Co, komu, gdzie. Bez zgadywania: gdy szkic nie mówi, komu albo gdzie, pole zostaje puste. Rozmowa, w której padła
    prośba, to nie miejsce działania: mail nie wychodzi „w tym wątku”. Karta z wieloma zmianami wymienia wszystkich
    odbiorców, każdego raz."""
    poz = karta_zbiorcza.pozycje(sz)
    odbiorcy = [x.get("komu") or _odbiorca(sz.narzedzie, x["argumenty"]) for x in poz]
    komu = _odbiorcy([x for x in odbiorcy if x])
    dokad = ", ".join(dict.fromkeys(x["dokad"] for x in poz if x.get("dokad")))
    if dokad or any(x.get("komu") for x in poz):  # narzędzie samo powiedziało, komu i gdzie
        return Opis(sz.tytul, komu, dokad or None)
    if sz.narzedzie == "slack_napisz":
        return Opis(sz.tytul, komu, "Slack, jako wpis Kamila")
    if sz.narzedzie == "przegladarka_zatwierdz_klik":
        cel_klikniecia = sz.argumenty.get("cel")
        w_ktorej = cel_klikniecia.get("nazwa_przegladarki") if isinstance(cel_klikniecia, dict) else None
        gdzie = tu("okno internetowe Kamila na tym komputerze")
        return Opis(sz.tytul, None, gdzie + (f", przeglądarka „{w_ktorej}”" if w_ktorej else ""))
    return Opis(sz.tytul, komu, f"plik {sz.plik}" if sz.plik else None)


def stan_po_ludzku(stan: str) -> str:
    return _STAN.get(stan, stan)


def stan_karty(sz: WidokSzkicu) -> str:
    """To samo o konkretnej karcie: wycofanej nikt nie odrzucił."""
    return "Wycofane" if sz.wycofana and not sz.odmowa_slowem else stan_po_ludzku(sz.stan)


# --- gdzie wisi karta w Slacku ----------------------------------------------------------------------------------------
def _klucz(id_: int) -> str:
    return f"karta:{id_}"


ZAMKNIETA = "|zamknieta"


_kopie = threading.Lock()


def zapamietaj_karte(id_: int, rozmowa: str, wiadomosc: str, kanal: str = "") -> None:
    """`kanal`: komunikator, w którym karta stanęła. Z nim pamiętamy każdą jej kopię, a nie tylko ostatnią."""
    with _kopie, sesja() as s:
        m = s.get(Meta, _klucz(id_))
        if kanal:
            k = s.get(Meta, _klucz_kopii(id_))
            dotad = json.loads(k.wartosc) if k is not None else []
            if not dotad and m is not None and not m.wartosc.endswith(ZAMKNIETA):  # karta sprzed tej listy
                dotad = [[kanal, *m.wartosc.split("|")[:2]]]
            wartosc = json.dumps([x for x in dotad if x[1:] != [rozmowa, wiadomosc]] + [[kanal, rozmowa, wiadomosc]])
            if k is None:
                s.add(Meta(klucz=_klucz_kopii(id_), wartosc=wartosc))
            else:
                k.wartosc = wartosc
        if m is None:
            s.add(Meta(klucz=_klucz(id_), wartosc=f"{rozmowa}|{wiadomosc}"))
        else:
            m.wartosc = f"{rozmowa}|{wiadomosc}"


def _klucz_kopii(id_: int) -> str:
    return f"karta_kopie:{id_}"


def ma_kopie(id_: int) -> bool:
    """Czy jakaś wiadomość z tą kartą może mieć jeszcze przyciski."""
    with sesja() as s:
        return s.get(Meta, _klucz_kopii(id_)) is not None


def wez_kopie(id_: int) -> list[tuple[str, str, str]]:
    """(komunikator, rozmowa, wiadomość) każdej kopii z przyciskami. Oddaje je raz: dwa kliknięcia nie zmieniają tego samego."""
    with _kopie, sesja() as s:
        if (m := s.get(Meta, _klucz_kopii(id_))) is None:
            return []
        s.delete(m)
        return [(str(k), str(r), str(w)) for k, r, w in json.loads(m.wartosc)]


def oddaj_kopie(id_: int, kopie: list[tuple[str, str, str]]) -> None:
    """Kopie, których nie udało się zmienić."""
    if kopie:
        with _kopie, sesja() as s:
            s.add(Meta(klucz=_klucz_kopii(id_), wartosc=json.dumps([list(k) for k in kopie])))


def karta(id_: int) -> tuple[str, str] | None:
    """(rozmowa, identyfikator wiadomości) karty szkicu w komunikatorze albo None."""
    with sesja() as s:
        m = s.get(Meta, _klucz(id_))
        if m is None or "|" not in m.wartosc:
            return None
        rozmowa, wiadomosc = m.wartosc.split("|")[:2]
        return rozmowa, wiadomosc


def zamknij_karte(id_: int) -> None:
    """Karta pokazuje już wynik (bez przycisków): kolejne kliknięcia jej nie nadpisują."""
    with sesja() as s:
        m = s.get(Meta, _klucz(id_))
        if m is not None and not m.wartosc.endswith(ZAMKNIETA):
            m.wartosc += ZAMKNIETA


def karta_zamknieta(id_: int) -> bool:
    with sesja() as s:
        m = s.get(Meta, _klucz(id_))
        return m is not None and m.wartosc.endswith(ZAMKNIETA)


# --- „Popraw” ---------------------------------------------------------------------------------------------------------
def polecenie_poprawki(sz: WidokSzkicu, uwaga: str) -> str:
    """Treść nowego zadania po „Popraw”: uwaga człowieka i poprzedni szkic, żeby Kamil przygotował nowy."""
    return (
        f"Popraw szkic „{sz.tytul}” według mojej uwagi i przygotuj nowy szkic do zatwierdzenia "
        f"(poprzedni odrzuciłem, nic nie zostało zrobione).\n"
        f"Uwaga: {uwaga.strip()}\n"
        f"Poprzedni szkic ({sz.narzedzie}):\n{sz.podglad}"
    )


def jest_uwaga(polecenie: str, uwaga: str) -> bool:
    """Czy to polecenie z `polecenie_poprawki` z taką uwagą. Liczy się pierwsze miejsce: dalej stoi już treść szkicu."""
    _, jest, reszta = polecenie.partition("\nUwaga: ")
    return (
        bool(jest and uwaga)
        and polecenie.startswith("Popraw szkic „")
        and reszta.startswith(f"{uwaga}\nPoprzedni szkic (")
    )
