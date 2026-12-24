"""Gotowa odpowiedź, której komunikator nie przyjął: brak sieci, uśpiony laptop, awaria po jego stronie.

Praca jest już zrobiona, więc nie robimy jej drugi raz. Odpowiedź (tekst, pliki, karty) zostaje przy zleceniu w bazie, a
kolejka oddaje ją, gdy łącze wróci, także po restarcie aplikacji."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil.config import ustawienia
from openkamil.siec import bez_sieci, moglo_dojsc, za_ile

if TYPE_CHECKING:  # rozmowa sama korzysta z tego pliku, więc jej typy bierzemy dopiero przy użyciu
    from openkamil.rozmowa.model import Odpowiedz

ODSTEPY_S = (5, 10, 20, 40, 60)  # bez łącza próba kosztuje tyle co nic; ostatni odstęp powtarza się do skutku
NAJDLUZEJ_S = 3 * 24 * 3600  # przez tyle próbujemy
ODMOWY = 3  # tyle razy komunikator może odmówić, zanim uznamy to za ostateczne
NIEPEWNE = 2  # po ciszy wysyłamy jeszcze raz: brak wyniku jest gorszy niż ten sam wynik dwa razy
POZNO_S = 120  # od tylu mówimy, od kiedy odpowiedź była gotowa

CZEKALA = "(Odpowiedź czekała od {kiedy}, bo nie mogłem jej wtedy wysłać.)"
CZEKALY = "(Wyniki czekały, bo nie mogłem ich wtedy wysłać: {ile}. Najnowszy jest pierwszy.)"
W_PLIKU = "Starsze wyniki, {ile}, są w pliku „{plik}”."
PLIK = "Wcześniejsze wyniki.txt"
W_TRESCI, ZNAKOW = 5, 6000  # tyle zaległych wyników (i znaków) mieści jedna wiadomość, reszta idzie w pliku
MOZE_DRUGI_RAZ = "(Możliwe, że widzisz tę odpowiedź drugi raz: za pierwszym nie dostałem potwierdzenia, że doszła.)"
# Droga, którą wynik idzie do osoby, gdy w miejscu prośby ostatecznie nie wyszedł.
PRYWATNIE, W_APLIKACJI = "prywatnie", "aplikacja"
INNA_DROGA = "(Piszę tutaj, bo nie udało mi się wysłać tej odpowiedzi tam, gdzie padła prośba.)"
INNA_DROGA_CO = "(To odpowiedź na „{co}”. Jest tutaj, bo nie udało mi się jej wysłać tam, gdzie padła prośba.)"
INNA_DROGA_ZADANIA = (
    "(To wynik stałego zadania „{co}”. Jest tutaj, bo nie udało mi się go wysłać tam, gdzie zwykle. Sprawdź, czy to "
    "miejsce nadal istnieje i czy mogę tam pisać, albo napisz mi, dokąd mam wysyłać.)"
)
CO_ZNAKOW = 80
NIE_PRZYJAL = "komunikator nie przyjął gotowej odpowiedzi"


class NieOddane(Exception):
    """Wiadomość nie wyszła. `reszta`: co jeszcze trzeba oddać (bez plików, które już są albo mogą być w wątku)."""

    def __init__(self, reszta: Odpowiedz, przyczyna: Exception):
        super().__init__(str(przyczyna) or type(przyczyna).__name__)
        self.reszta, self.przyczyna = reszta, przyczyna


class NaOsobe(Exception):
    """Wynik jest tylko dla osoby, a na razie nie da się do niej pisać prywatnie: czeka w kolejce, nie ponawiamy."""


@dataclass
class Paczka:
    """To, co czeka na oddanie, i co już o tym wiadomo."""

    odpowiedz: Odpowiedz
    potem: str  # stan zlecenia po oddaniu
    blad: str | None = None
    gotowa: float = 0.0
    proby: int = 0
    odmowy: int = 0
    niepewne: int = 0
    cisza: str | None = None  # stałe zadanie: idą same uwagi, bo nie było o czym pisać
    przed: dict | None = None  # co zadanie wiedziało przed tym wynikiem i po nim (rutyny/przebieg.py)
    po: dict | None = None
    droga: str = ""  # pusta: tam, gdzie padła prośba
    dopiski: Sequence[str] = ()  # dlaczego wynik przychodzi inną drogą
    pochodzenie: list[str] | None = None  # stałe zadanie: źródła treści spoza kanału; None: nie wiadomo
    opisane: list[str] | None = None  # stałe zadanie: co jest w wyniku według modelu (opis_tresci.py)
    dla_osoby: bool = False  # wynik zadania innej osoby: idzie tylko do niej prywatnie i na to czeka (kolejka.py)

    def po_bledzie(self, e: Exception) -> float | None:
        """Za ile sekund spróbować znowu. None: nie ma już po co."""
        self.proby += 1
        pozniej = za_ile(e)
        if moglo_dojsc(e):
            self.niepewne += 1
        elif pozniej is None and not bez_sieci(e):
            self.odmowy += 1
        if self.niepewne >= NIEPEWNE or self.odmowy >= ODMOWY or time.time() - self.gotowa > NAJDLUZEJ_S:
            return None
        return max(ODSTEPY_S[min(self.proby, len(ODSTEPY_S)) - 1], pozniej or 0)

    def inna_droga(self, co: str, prywatnie: bool, *, stale: bool = False) -> bool:
        """Tą drogą wynik już nie dojdzie: następna to rozmowa prywatna, a po niej aplikacja. False: dalszej nie ma.
        `stale`: `co` to nazwa stałego zadania, które będzie jeszcze ruszać, więc człowiek ma też co poprawić."""
        if self.droga == W_APLIKACJI:
            return False
        self.droga = PRYWATNIE if prywatnie and not self.droga else W_APLIKACJI
        co = " ".join(co.split())
        co = co if len(co) <= CO_ZNAKOW else co[:CO_ZNAKOW].rstrip() + "…"
        drugi_raz = self.niepewne or MOZE_DRUGI_RAZ in self.dopiski
        dlaczego = (INNA_DROGA_ZADANIA if stale else INNA_DROGA_CO).format(co=co) if co else INNA_DROGA
        self.dopiski = (dlaczego, *([MOZE_DRUGI_RAZ] if drugi_raz else []))
        self.proby = self.odmowy = self.niepewne = 0
        return True

    def do_wyslania(self, po_ludzku: Callable[[str], str] = str) -> Odpowiedz:
        """Odpowiedź z dopiskiem, dlaczego przychodzi teraz albo być może drugi raz."""
        o, dopiski = self.odpowiedz, list(self.dopiski)
        if self.niepewne and MOZE_DRUGI_RAZ not in dopiski:
            dopiski.append(MOZE_DRUGI_RAZ)
        elif not dopiski and time.time() - self.gotowa > POZNO_S:
            dopiski.append(CZEKALA.format(kiedy=_kiedy(self.gotowa)))
        return replace(o, tekst="\n\n".join((*map(po_ludzku, dopiski), o.tekst))) if dopiski else o

    def zapis(self) -> dict:
        o = self.odpowiedz
        return {
            **{k: v for k, v in vars(self).items() if k != "odpowiedz"},
            "odpowiedz": {
                "tekst": o.tekst,
                "przycisk": asdict(o.przycisk) if o.przycisk is not None else None,
                "szkice": list(o.szkice),
                "pliki": [str(p) for p in o.pliki],
                "prosby": list(o.prosby),
                "pytania": list(o.pytania),
                **({"nadawca": asdict(o.nadawca)} if o.nadawca is not None else {}),
            },
        }

    @classmethod
    def z_zapisu(cls, d: dict) -> Paczka:
        from openkamil.rozmowa.model import Nadawca, Odpowiedz, Przycisk

        o = d["odpowiedz"]
        return cls(
            **{
                **d,
                "odpowiedz": Odpowiedz(
                    o["tekst"],
                    Przycisk(**o["przycisk"]) if o["przycisk"] else None,
                    tuple(o["szkice"]),
                    tuple(Path(p) for p in o["pliki"]),
                    tuple(o["prosby"]),
                    tuple(o["pytania"]),
                    Nadawca(**o["nadawca"]) if o.get("nadawca") else None,
                ),
            }
        )


def _kiedy(chwila: float) -> str:
    k = datetime.fromtimestamp(chwila)
    dzien = "" if k.date() == datetime.now().date() else f"{k.day}.{k.month:02d} "
    return f"{dzien}{k.hour}:{k.minute:02d}"


def razem(nr: int, paczki: Sequence[Paczka], po_ludzku: Callable[[str], str] = str) -> Odpowiedz:
    """Zaległe wyniki jednego stałego zadania (od najstarszego) w jednej wiadomości, żeby po awarii nie przyszła lawina.
    Niczego nie gubi: czego nie zmieści wiadomość, jest w pliku. `nr` odróżnia pliki różnych zaległości."""
    if len(paczki) == 1:
        return paczki[0].do_wyslania(po_ludzku)
    czesci: list[list] = []  # [od, do, tekst]; ten sam tekst kilka razy z rzędu to jedna część
    for p in paczki:
        tekst = p.odpowiedz.tekst.strip()
        if czesci and czesci[-1][2] == tekst:
            czesci[-1][1] = p.gotowa
        else:
            czesci.append([p.gotowa, p.gotowa, tekst])
    bloki = []
    for od, do, tekst in reversed(czesci):
        godziny = _kiedy(od) if od == do else f"{_kiedy(od)} – {_kiedy(do)}"
        bloki.append(f"{godziny}\n{tekst}")
    ile, znakow = 1, len(bloki[0])
    while ile < min(len(bloki), W_TRESCI) and znakow + len(bloki[ile]) <= ZNAKOW:
        znakow += len(bloki[ile])
        ile += 1
    # Najpierw, dlaczego przychodzą inną drogą.
    inaczej = dict.fromkeys(d for p in paczki for d in p.dopiski if d != MOZE_DRUGI_RAZ)
    drugi_raz = any(p.niepewne or MOZE_DRUGI_RAZ in p.dopiski for p in paczki)
    dopiski = [*inaczej, CZEKALY.format(ile=len(paczki)), *([MOZE_DRUGI_RAZ] if drugi_raz else [])]
    tresc, pliki = [*map(po_ludzku, dopiski), *bloki[:ile]], [x for p in paczki for x in p.odpowiedz.pliki]
    if starsze := bloki[ile:]:
        plik = ustawienia().katalog_danych / "pliki" / f"zalegle-{nr}" / po_ludzku(PLIK)
        plik.parent.mkdir(parents=True, exist_ok=True)
        plik.write_text("\n\n\n".join(starsze) + "\n", encoding="utf-8")
        tresc.append(po_ludzku(W_PLIKU.format(ile=len(starsze), plik=plik.name)))
        pliki.append(plik)

    from openkamil.rozmowa.model import Odpowiedz

    def zebrane(pole: str) -> tuple:
        return tuple(dict.fromkeys(x for p in paczki for x in getattr(p.odpowiedz, pole)))

    return Odpowiedz(
        "\n\n".join(tresc),
        next((p.odpowiedz.przycisk for p in reversed(paczki) if p.odpowiedz.przycisk is not None), None),
        zebrane("szkice"),
        tuple(dict.fromkeys(pliki)),
        zebrane("prosby"),
        zebrane("pytania"),
    )


def paczka(odpowiedz: Odpowiedz, potem: str, blad: str | None = None, **pola: Any) -> Paczka:
    return Paczka(odpowiedz, potem, blad, gotowa=time.time(), **pola)
