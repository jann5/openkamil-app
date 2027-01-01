"""Kliknięcie zamiast pisania: osoba wybiera pod pytaniem albo pod odpowiedzią „nie pytaj mnie o te wpisy”, a stałe
zadanie dostaje zgodę bez przepisywania tych słów.

Kliknięty tekst ułożył Kamil, więc liczy się tylko to, co osoba w nim widziała. Odpowiedź na pytanie, z której widać
zadanie, miejsce i „bez pytania”, zapisuje zgodę od razu. Gdy czegoś z tego nie widać, pokazujemy kartę z pełnym
zakresem i dopiero jej kliknięcie coś zapisuje."""

from __future__ import annotations

import copy
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import kanal_zadania, powtorki, pytania, szkice, wlasne_slowa, zakres, zakres_gdzie, zakres_wpis, zgody
from openkamil.db import sesja
from openkamil.db.modele import Rutyna, Szkic
from openkamil.jezyk_okna import dwa, polacz
from openkamil.pamiec import BladPamieci
from openkamil.rozmowa.model import Miejsce
from openkamil.rutyny import zrodla_zalozenia
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

NAZWA = "zadanie_zgoda_karta"
_NUMER, _DZIALANIA = "numer", "dzialania"
_KIEDY, _SLOWA, _CYTAT, _KOMU, _ZAKRES, _GDZIE, _ODBIORCY = (
    *("_zalozone", "_slowa", "_cytat", "_komu", "_zakres", "_gdzie", "_odbiorcy"),
)
_SAM = "rób to bez pytania"  # pytanie karty: czy to zadanie ma pisać samo tam, gdzie i tak pisze
_WARUNEK = re.compile(
    r"\b(?:ale|tylko|je[śs]li|je[żz]eli|gdy|najpierw|dopiero|chyba|opr[óo]cz|poza|but|only|if|when|unless|first|once|"
    r"after|except)\b",
    re.I,
)
_PORA = re.compile(r"(?<![\d:.])(\d{1,2})[:.](\d{2})(?![\d:.]\d|\d)")
NIE_WPROST = (
    "cytat: to tekst, który osoba kliknęła, ale nie ma w nim zgody na działanie bez pytania. Nie proś jej o przepisanie "
    "tych słów: zrób to zwykłym narzędziem, stanie na karcie"
)
BEZ_ZADANIA = (
    "cytat: to tekst, który osoba kliknęła. Kliknięcie daje zgodę na jedno stałe zadanie: podaj stale_zadanie (numer z "
    "rutyny_lista) i powtórz. Gdy to nie jest stałe zadanie, zrób działania od razu: staną na wspólnej karcie. Nie proś "
    "osoby o przepisanie tych słów"
)
CZEKA = (
    "Pod Twoją odpowiedzią stoi karta: osoba jednym kliknięciem zgadza się, żeby stałe zadanie nr {nr} robiło to bez "
    "pytania ({opis}). Zgody jeszcze nie ma. Powiedz jednym zdaniem, że wystarczy kliknąć tę kartę. Nie proś o "
    "przepisanie słów i nie mów, że zadanie już idzie samo."
)


@dataclass(frozen=True)
class Klik:
    tekst: str  # co osoba wybrała
    pytanie: str = ""  # nad odpowiedzią, gdy to karta z pytaniem
    pozniej: tuple[str, ...] = ()  # co ta osoba napisała albo wybrała po tym kliknięciu, od najnowszego

    @property
    def widoczne(self) -> str:
        return f"{self.pytanie}\n{self.tekst}".strip()


@dataclass(frozen=True)
class Zgoda:
    """Zgoda wprost: `praca` widzi jako słowa osoby tylko to, co było w pytaniu i w odpowiedzi."""

    praca: Praca
    cytat: str


def _wyrazy(t: str) -> str:
    return f" {' '.join(re.findall(r'\w+', t.casefold()))} "


def _klik(p: Praca, cytat: str) -> Klik | None:
    """Kliknięcie tej osoby, które cytuje model. Kartę z pytaniem i propozycję może kliknąć tylko osoba, dla której są."""
    from openkamil import nastepny_krok, zgoda_z_podpowiedzi

    if (
        p.rutyna is not None
        or p.przeglad
        or p.pomocnik
        or p.od_innej
        or not p.slowa
        or not (c := _wyrazy(cytat)).strip()
    ):
        return None
    na_start = p.slowa_na_start or p.slowa
    dopiski = tuple(reversed([t for t in p.slowa[1:] if t not in na_start]))
    krok = nastepny_krok.klikniety(p)
    wybory = [Klik(t) for t in reversed(p.klikniete)]
    wybory += [Klik(o, q) for q, o in reversed(pytania.wszystkie_pary(p.zadanie))]
    wybory += [Klik(krok)] if krok else []
    for i, k in enumerate(wybory):
        if c in _wyrazy(k.widoczne):
            return Klik(k.tekst, k.pytanie, (*dopiski, *(x.tekst for x in wybory[:i])))
    z_dopiskiem = next((x for x in zgoda_z_podpowiedzi.kroki(p) if c in _wyrazy(x)), None)
    return Klik(z_dopiskiem, pozniej=(*dopiski, p.slowa[0])) if z_dopiskiem else None


def _wprost(k: Klik) -> bool:
    """Wybrany tekst mówi „bez pytania” albo jest zwykłym „tak” na takie pytanie."""
    if zakres_wpis.samodzielnie(k.tekst):
        return True
    slowa = re.findall(r"\w+", k.tekst.casefold())
    zgadza = bool(slowa) and slowa[0] in wlasne_slowa._TAK and not wlasne_slowa._NIE & set(slowa)
    return zgadza and not zakres_wpis._cofa(k.tekst, set(zgody.WPISY)) and _pyta_o_sam(k.pytanie)


def _pyta_o_sam(pytanie: str) -> bool:
    return any(x.search(pytanie) for x in (zakres_wpis._BEZ_PYTANIA, zakres_wpis._SAM))


def _jako(p: Praca, *slowa: str) -> Praca:
    """Ta sama praca, w której słowami osoby są tylko te teksty: wszystkie sprawdzenia zakresu działają bez zmian."""
    q = copy.copy(p)
    q.slowa, q.slowa_na_start, q.wczesniejsze = slowa, (), ()
    return q


def _widac_zadanie(p: Praca, r: Rutyna, tekst: str) -> bool:
    """Z pytania i odpowiedzi widać, o które zadanie chodzi: nazwa albo pora pasuje tylko do niego, albo osoba ma
    jedno zadanie."""
    from openkamil import rutyny

    moje = [x for x in rutyny.lista(p.zlecajacy) if x["aktywna"]]
    pory = {int(g) * 60 + int(m) for g, m in _PORA.findall(tekst)}
    po_nazwie = [x["id"] for x in moje if _wyrazy(x["nazwa"]) in _wyrazy(tekst)]
    po_porze = [x["id"] for x in moje if pory & {int(g) * 60 + int(m) for g, m in _PORA.findall(x["kiedy"])}]
    return [r.id] in ([x["id"] for x in moje], po_nazwie, po_porze)


def _odbiorcy(p: Praca, r: Rutyna, cytat: str, komu: Iterable[str]) -> tuple[str, ...]:
    podane = {zakres._odbiorca_ze_slow(p, k, r.id, cytat) for k in komu if str(k).strip()}
    return tuple(sorted(podane or zakres_wpis.miejsca(r.id, cytat)))


def _od_razu(p: Praca, k: Klik, r: Rutyna, a: dict, dzialania: list[Narzedzie]) -> Zgoda | None:
    from openkamil import zgoda_z_podpowiedzi
    from openkamil.tak_na_pytanie import _to_miejsce

    if (
        not zgoda_z_podpowiedzi.o_zgode(k.pytanie)
        or not zakres_wpis.samodzielnie(k.tekst)
        or len(dzialania) != 1
        or _WARUNEK.search(k.tekst)
    ):
        return None
    if any(
        a.get(x)
        for x in (
            "grupa",
            "zrodlo",
            "dziennie",
            "kazdemu",
            "do_kiedy",
            "skrzynka",
            "na_stale",
            "tekst",
            "dane",
            "gdzie",
        )
    ):
        return None
    if zgody.zastrzezenie(k.tekst, zgoda_jest=True) is not None or not _widac_zadanie(p, r, k.widoczne):
        return None
    q = _jako(p, *k.pozniej, k.widoczne)
    try:
        odbiorcy = _odbiorcy(q, r, k.tekst, a.get("komu") or [])
    except BladPamieci:
        return None  # tego miejsca w pytaniu nie było: pokaże je karta
    if not odbiorcy or not _to_miejsce(zgody.Dzialanie(p.zlecajacy, zakres.INNE, odbiorcy), k.widoczne):
        return None
    return Zgoda(q, k.tekst)


def zgoda(p: Praca, a: dict, dzialania: list[Narzedzie]) -> Zgoda | str | None:
    """Co daje cytat, którego osoba nie napisała, tylko go kliknęła: zgoda od razu, tekst dla modelu o karcie, która
    czeka, albo None, gdy to nie jest kliknięcie."""
    if (k := _klik(p, str(a.get("cytat") or ""))) is None:
        return None
    if not _wprost(k):
        raise BladPamieci(NIE_WPROST)
    if a.get("stale_zadanie") is None:
        raise BladPamieci(BEZ_ZADANIA)
    if (r := zrodla_zalozenia._moje(p, int(a["stale_zadanie"]))) is None:
        raise BladPamieci(
            f"stale_zadanie: nie ma stałego zadania nr {a['stale_zadanie']} tej osoby (numery poda rutyny_lista)"
        )
    nazwy = [zakres.nazwa(n) for n in dzialania]
    # Późniejsze „jednak pytaj” wygrywa z kliknięciem, tak samo jak z napisanym poleceniem.
    zakres_wpis.sprawdz_cytat(_jako(p, *k.pozniej, k.tekst), k.tekst, nazwy, r.id)
    return _od_razu(p, k, r, a, dzialania) or _zapytaj(p, k, r, a, dzialania)


def na_karte(p: Praca, cytat: str, rutyna: int, a: dict, dzialania: list[Narzedzie]) -> str:
    """Jednorazowe zlecenie obok stałego zadania nie jest zgodą na każdy jego przebieg: o to pyta jedna karta."""
    if (r := zrodla_zalozenia._moje(p, rutyna)) is None:
        raise BladPamieci(f"stale_zadanie: nie ma stałego zadania nr {rutyna} tej osoby (numery poda rutyny_lista)")
    return _zapytaj(p, Klik(cytat), r, a, dzialania)


# --- karta ------------------------------------------------------------------------------------------------------------
def _slowo(o: str) -> str:
    """Odbiorca zapisany tak, jak rozumie go `komu`."""
    if o.startswith(("mail:", "strona:")):
        return o.split(":", 1)[1]
    if o.startswith("#"):
        return o
    cel = o.split(":", 2)[-1]
    return f"<#{cel}>" if re.fullmatch(r"[A-Z0-9]+", cel) else cel


def _czekajaca(p: Praca, r: Rutyna, znak: dict) -> szkice.WidokSzkicu | None:
    od = datetime.now(UTC) - szkice.WAZNOSC
    with sesja() as s:
        q = select(Szkic).where(Szkic.kto == p.zlecajacy, Szkic.narzedzie == NAZWA, Szkic.stan == szkice.CZEKA)
        karty = [szkice._widok(w) for w in s.scalars(q.order_by(Szkic.id.desc()).limit(50))]
    return next((x for x in karty if x.utworzono > od and all(x.argumenty.get(y) == v for y, v in znak.items())), None)


def _zapytaj(p: Praca, k: Klik, r: Rutyna, a: dict, dzialania: list[Narzedzie]) -> str:
    from openkamil import narzedzia, rutyny
    from openkamil.kanaly import slack_wpis
    from openkamil.zakres_narzedzie import _do_kiedy, _skrzynka

    nazwy = [zakres.nazwa(n) for n in dzialania]
    podane, _ = kanal_zadania.w_zgodzie(p, nazwy, a.get("komu") or [])
    slowa = [k.widoczne, r.tresc]  # nowe miejsce spoza pytania i spoza zadania nie wejdzie nawet na kartę
    odbiorcy = _odbiorcy(_jako(p, *slowa), r, _SAM, [str(x) for x in podane])
    grupa, zrodlo = (" ".join(str(a.get(x) or "").split()) for x in ("grupa", "zrodlo"))
    if odbiorcy and not podane:
        grupa = zrodlo = ""  # zadanie ma swoje miejsce, więc plik to treść, a nie lista odbiorców
    miejsca, grupa, zrodlo = zakres_gdzie.ustal(_jako(p, *slowa), dzialania, a.get("gdzie") or [], grupa, zrodlo)
    grupa, zrodlo = grupa[:120], zrodlo[:120]
    if not odbiorcy and not grupa and not zrodlo and not miejsca:
        raise BladPamieci(
            "komu: z kliknięcia ani z treści zadania nie widać, dokąd ono pisze. Podaj komu tak, jak stoi w treści zadania"
        )
    konto = " ".join(str(a.get("skrzynka") or "").split())
    konto = _skrzynka(konto) if konto and any("skrzynka" in n.parametry for n in dzialania) else ""
    pola = {
        "grupa": grupa,
        "zrodlo": zrodlo,
        "dziennie": a.get("dziennie"),
        "kazdemu": a.get("kazdemu") or None,
        "do_kiedy": str(a.get("do_kiedy") or ""),
        "konto": konto,
        **({"miejsca": list(miejsca)} if miejsca else {}),
    }
    opis = zakres._opis(
        [n.w_zakresie for n in dzialania],
        odbiorcy,
        grupa,
        zrodlo,
        pola["dziennie"],
        (pola["kazdemu"] or zakres.RAZ) if grupa or zrodlo else zakres.BEZ_LIMITU,
        _do_kiedy(pola["do_kiedy"]),
        konto,
        False,
        gdzie=miejsca,
    )
    opis = slack_wpis.bez_kodow(p.zlecajacy, opis)
    m = p.miejsce
    znak = {
        _NUMER: r.id,
        _DZIALANIA: sorted(set(nazwy)),
        _KIEDY: zrodla_zalozenia._chwila(r),
        _ODBIORCY: list(odbiorcy),
        _ZAKRES: pola,
        _CYTAT: k.tekst,
    }
    if _czekajaca(p, r, znak) is None:
        argumenty = {
            **znak,
            _SLOWA: slowa,
            _KOMU: [_slowo(o) for o in odbiorcy],
            _GDZIE: [m.kanal, m.zespol, m.rozmowa] if m is not None else None,
            "_rutyna": r.id,
            **powtorki.znacznik(p.zlecenie, ":".join((NAZWA, str(r.id), *nazwy, *odbiorcy)), p.aplikacja),
        }
        pora = (rutyny.jedna(r.id) or {}).get("kiedy") or ""
        podglad = _podglad(r.nazwa, pora, opis, slack_wpis.bez_kodow(p.zlecajacy, k.tekst))
        sz = szkice.zapisz(p.gdzie, p.zlecajacy, NAZWA, argumenty, podglad, p.miejsce, en=p.en)
        narzedzia._na_karte(p, narzedzia._po_nazwie(NAZWA), sz, "", podglad)
    return CZEKA.format(nr=r.id, opis=opis)


def _podglad(nazwa: str, pora: str, opis: str, wybor: str) -> Podglad:
    return Podglad(
        dwa("Czy „{}” ma działać bez pytania?", nazwa),
        polacz(
            dwa("Zadanie: {}", nazwa),
            f" ({pora})" if pora else "",
            "\n",
            dwa("Bez pytania: {}", opis),
            "\n",
            dwa("Twój wybór: „{}”", wybor[:300]),
            "\n",
            dwa("Bez tej zgody dalej zapytam za każdym razem."),
        ),
    )


def _wykonaj(p: Praca, a: dict) -> str:
    """Osoba zgodziła się na karcie: zapisujemy dokładnie ten zakres, który na niej był."""
    from openkamil.zakres_narzedzie import _do_kiedy, _dzialania

    nr, pola = int(a[_NUMER]), dict(a[_ZAKRES])
    r = zrodla_zalozenia._moje(p, nr)
    if r is None or zrodla_zalozenia._chwila(r) != a.get(_KIEDY):
        raise BladPamieci(dwa("Tego zadania już nie ma, więc nic nie zapisuję."))
    q = _jako(p, *(str(x) for x in a[_SLOWA]))
    if a.get(_GDZIE):
        q.miejsce = Miejsce(*a[_GDZIE], "")
    komu = [str(x) for x in a[_KOMU]]
    if komu and list(_odbiorcy(q, r, _SAM, komu)) != a[_ODBIORCY]:
        raise BladPamieci("to zadanie pisze teraz gdzie indziej niż na tej karcie, więc zgody nie zapisuję")
    z, _ = zakres.zapisz(
        q,
        _dzialania(q, a[_DZIALANIA]),
        str(a[_CYTAT]),
        komu=komu,
        **{**pola, "do_kiedy": _do_kiedy(pola["do_kiedy"])},
        rutyna=nr,
    )
    return dwa(
        "Zapisane. „{}” robi to od teraz bez pytania: {}. Żeby to cofnąć, napisz „znowu pytaj”.", r.nazwa, z.zgoda.opis
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    lista: dict[str, Any] = {"type": "array", "items": {"type": "string"}}
    return [
        Narzedzie(
            NAZWA,
            "Zgoda osoby na jedno stałe zadanie, po jej kliknięciu. Kartę tworzy tylko OpenKamil.",
            {
                _NUMER: ("integer", True, "numer stałego zadania"),
                _DZIALANIA: (lista, True, "działania z karty"),
            },
            _wykonaj,
            w_katalogu=True,
            podglad=lambda p, a: _podglad(str(a[_NUMER]), "", ", ".join(a[_DZIALANIA]), ""),
            skutek=zgody.Skutek(wybor="to pytanie o samą zgodę, więc odpowiadasz na nie na karcie"),
            wraca=False,
            dla=lambda p: False,  # cel karty, nie narzędzie modelu
        )
    ]


__all__ = ["NAZWA", "Zgoda", "narzedzia", "zgoda"]
