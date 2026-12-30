"""Dawne zgody i prośby o pytanie (tabela `zgody`) widziane jako decyzje (decyzje.py).

Dawny zapis zostaje tam, gdzie był, i sam z siebie działa dokładnie jak dotąd: nikt nie traci zgody i żadna nie robi się
szersza. Widok jest potrzebny wtedy, gdy osoba zapisała już decyzję po nowemu. Wtedy trzeba porównać ją z dawnymi:
która jest późniejsza, a która węższa. Dawny zapis zmienia się tylko wtedy, gdy nowa decyzja kończy go w całości.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from openkamil import decyzje, zgody
from openkamil.db import sesja
from openkamil.db.modele import ZgodaStala
from openkamil.decyzje import CALE, NIE_PYTAJ, PYTAJ, RUTYNA, SPOJNIK, WSZEDZIE, WSZYSTKO, Wpis
from openkamil.zgody import Zamiar, Zgoda

ZADANIE = "zadanie"  # `rodzaj` zgody na całe zadanie (zakres.RODZAJ)
PLATNOSC = "platnosc"  # skutek prośby „pytaj przed płatnością”: i tak pyta zawsze, ale zapis osoby zostaje widoczny


def widoki(kto: Collection[str], s: Any = None) -> list[Wpis]:
    """Czynne dawne zapisy tych osób, od najstarszego. `Wpis.zgoda` to numer dawnego zapisu."""
    if s is None:
        with sesja() as s:
            return widoki(kto, s)
    q = select(ZgodaStala).where(ZgodaStala.kto.in_(sorted(kto)))
    czynne = q.where(ZgodaStala.cofnieto.is_(None))
    teraz = zgody._teraz()
    kroki = []
    for z in map(zgody._widok, s.scalars(czynne)):
        if (z.wazna_do is None or z.wazna_do > teraz) and not zgody.z_odmowy(z):
            m = _zadanie(s, z) if z.rodzaj == ZADANIE else None
            if z.rodzaj != ZADANIE or m is not None:
                kroki.append((z.utworzono, z.id, z, m, False))
    kroki += [(z.cofnieto, z.id, z, m, True) for z, m in _cofniete(s, q)]
    wynik: list[Wpis] = []
    for _, _, z, ustawienia, cofnieta in sorted(kroki, key=lambda x: x[:2]):
        if cofnieta:
            wynik += _z_cofnietej(z, ustawienia)
        elif z.rodzaj == zgody.PYTAJ:
            wynik += _z_prosby(z)
        else:
            wynik = [_po_zgodzie(x, z) for x in wynik]
            wynik += [*_ze_zgody(z, ustawienia), *_wyjatki(z, ustawienia)]
    return [w if w.granice.get("slowa") else replace(w, miejsce=decyzje.klucz_miejsca(w.miejsce)) for w in wynik]


# --- jeden dawny zapis na wpisy ---------------------------------------------------------------------------------------
def _po(z: Zgoda, poczatek: str) -> tuple[str, ...]:
    return tuple(sorted(k.removeprefix(poczatek) for k in z.klasy if k.startswith(poczatek)))


def _wspolne(z: Zgoda) -> dict[str, Any]:
    return {
        "kto": z.kto, "cytat": z.cytat or "", "zrodlo": z.zrodlo[:16], "udzielil": z.udzielil, "zgoda": z.id,
        "utworzono": z.utworzono,
    }  # fmt: skip


def _miejsca(slowa: tuple[str, ...]) -> list[tuple[str, dict]]:
    """Dawny zapis zna miejsce z nazwy, więc zostaje przy nazwie i przy takim samym porównaniu jak dotąd."""
    return [(x, {"slowa": list(slowa)}) for x in slowa] or [(WSZEDZIE, {})]


def _zadania(z: Zgoda, ustawienia: dict | None = None) -> tuple[str, ...]:
    if ustawienia is not None:
        tu = {f"{RUTYNA}{z.rutyna}" if z.rutyna else "", ustawienia.get("w") or ""} - {""}
        return ("",) if ustawienia.get("x") or not tu else tuple(sorted(tu))
    return (f"{RUTYNA}{z.rutyna}",) if z.rutyna else _po(z, zgody.WATEK) or ("",)


def _ze_zgody(z: Zgoda, ustawienia: dict | None) -> Iterator[Wpis]:
    wspolne = {**_wspolne(z), "decyzja": NIE_PYTAJ}
    if ustawienia is not None:  # odbiorców, limity i miejsca tej zgody dalej sprawdza zakres.py
        if od := ustawienia.get("t"):  # słowa starsze niż nowsza prośba „pytaj” (zgoda_czas.py)
            wspolne["utworzono"] = datetime.fromtimestamp(od, UTC)
        for zadanie in _zadania(z, ustawienia):
            yield Wpis(
                skutek=WSZYSTKO, miejsce=f"{CALE}{z.id}", nazwa=z.opis, zadanie=zadanie, wazna_do=z.wazna_do, **wspolne
            )
        return
    limity: dict[str, Any] = {"klasy": sorted(zgody.klasy_zgody(z))}
    if z.wazna_do is not None:
        limity["do"] = z.wazna_do.isoformat()
    granice: dict[str, Any] = {"zgody": {str(z.id): limity}}
    if z.rodzaj != zgody.BEZ_PYTAN:
        if z.kto != zgody.SWOBODA_KTO:
            granice["konta"] = [z.kto]
        for o in z.odbiorcy:
            g = {**granice, "do_kogos": True} if o == zgody.KAZDY else granice
            for zadanie in _zadania(z):
                yield Wpis(skutek=f"{decyzje.RODZAJ}{z.rodzaj}", miejsce=o, zadanie=zadanie, granice=g, **wspolne)
        return
    limity |= {"kazda_tresc": True, "bez": list(_po(z, zgody.BEZ_RODZAJU))}
    o_czym = _po(z, zgody.O_CZYM)
    co = [(WSZYSTKO, SPOJNIK.join(o_czym))]
    co += [(decyzje.Z_RYZYKA[r], "") for r in sorted(zgody._skutki_slowem(o_czym)) if r in decyzje.Z_RYZYKA]
    for zadanie in _zadania(z):
        for miejsce, slowa in _miejsca(_po(z, zgody.GDZIE)):
            for skutek, temat in co:
                yield Wpis(
                    skutek=skutek,
                    miejsce=miejsce,
                    zadanie=zadanie,
                    temat=temat,
                    granice={**granice, **slowa},
                    **wspolne,
                )


def _wyjatki(z: Zgoda, ustawienia: dict | None) -> Iterator[Wpis]:
    """„Nie pytaj, oprócz umów”, „…, ale na #sklep pytaj”: wyjątek jest osobną prośbą o pytanie."""
    from openkamil import zgoda_zasieg

    if ustawienia is not None:  # wyjątki takiej zgody sprawdza zakres.py razem z jej odbiorcami
        return
    wspolne = {**_wspolne(z), "decyzja": PYTAJ}
    if z.rodzaj == zgody.BEZ_PYTAN:
        zakres = [(m, s, WSZYSTKO) for m, s in _miejsca(_po(z, zgody.GDZIE))]
        for f in zgoda_zasieg.wyjatki(z.cytat or ""):
            for miejsce, slowa in _miejsca(tuple(sorted(zgoda_zasieg.miejsca(f)))):
                if slowa:
                    for zadanie in _zadania(z):
                        yield Wpis(
                            skutek=WSZYSTKO, miejsce=miejsce, zadanie=zadanie,
                            granice={**slowa, "na_pewno": True, "wyjatek": True}, **wspolne,
                        )  # fmt: skip
    else:
        zakres = [(o, {}, f"{decyzje.RODZAJ}{z.rodzaj}") for o in z.odbiorcy]
    if (w := zgody.wyjatek_zgody(z)) is None:
        return
    for miejsce, slowa, skutek in zakres:
        for zadanie in _zadania(z):
            for r in sorted(w.rodzaje):
                g = {**slowa, "wyjatek": True}
                yield Wpis(skutek=f"{decyzje.RODZAJ}{r}", miejsce=miejsce, zadanie=zadanie, granice=g, **wspolne)
            for klucz, rzecz in (("", w.rzecz), ("opisane", w.opisane)):
                if rzecz:
                    g = {**slowa, "wyjatek": True, **({klucz: list(rzecz)} if klucz else {})}
                    yield Wpis(
                        skutek=skutek, miejsce=miejsce, zadanie=zadanie, temat=SPOJNIK.join(rzecz), granice=g, **wspolne
                    )


def _z_prosby(z: Zgoda) -> Iterator[Wpis]:
    from openkamil import zasada_pytania as zp

    rodzaje, rzecz, temat = _po(z, zp.RODZAJ), _po(z, zgody.PYTAJ_O), _po(z, zp.O_CZYM)
    nazwy = {**decyzje.Z_RYZYKA, zgody.R_PLATNOSC: PLATNOSC}
    co = [(nazwy.get(r, f"{decyzje.RODZAJ}{r}"), SPOJNIK.join(temat), ()) for r in rodzaje]
    if rzecz:
        co.append((WSZYSTKO, SPOJNIK.join(rzecz), temat))
    granice = {
        "notatki": [int(x) for x in _po(z, zp.Z_WPISU)],
        "oprocz_zgod": [int(x) for x in _po(z, zp.OPROCZ_ZGODY)],
        "oprocz_zadan": list(_po(z, zp.OPROCZ_ZADANIA)),
    }
    granice = {k: v for k, v in granice.items() if v}
    for zadanie in _zadania(z):
        for miejsce, slowa in _miejsca(_po(z, zp.GDZIE)):
            for skutek, o_czym, oraz in co or [(WSZYSTKO, SPOJNIK.join(temat), ())]:
                g = {**granice, **slowa, **({"oraz": list(oraz)} if oraz else {})}
                yield Wpis(
                    skutek=skutek, miejsce=miejsce, zadanie=zadanie, temat=o_czym, granice=g, wazna_do=z.wazna_do,
                    decyzja=PYTAJ, **_wspolne(z),
                )  # fmt: skip


def _z_cofnietej(z: Zgoda, ustawienia: dict) -> Iterator[Wpis]:
    """„Od teraz pytaj mnie o notatki”: osoba cofnęła zgodę na całe zadanie, więc Kamil pyta tam przed każdym z jej
    narzędzi, także przed zwykłym krokiem."""
    from openkamil import zgoda_zasieg

    tekst = " ".join(x for x in (z.opis, z.cytat) if x)
    gdzie = tuple(x for x in zgoda_zasieg.miejsca(tekst) if x.startswith(zgoda_zasieg._RZECZOWE))
    for zadanie in _zadania(z, ustawienia):
        for miejsce, slowa in _miejsca(gdzie):
            for n in sorted(ustawienia["n"]):
                yield Wpis(
                    skutek=f"{decyzje.NARZEDZIE}{n}", miejsce=miejsce, zadanie=zadanie, decyzja=PYTAJ,
                    granice={**slowa, "bez_skutku": True, "cofnieta": True},
                    **{**_wspolne(z), "utworzono": z.cofnieto},
                )  # fmt: skip


# --- razem ------------------------------------------------------------------------------------------------------------
def _zadanie(s: Any, z: Zgoda) -> dict | None:
    from openkamil import zakres
    from openkamil.db.modele import Meta

    m = s.get(Meta, f"{zakres.META}{z.id}")
    return None if m is None else json.loads(m.wartosc)


def _cofniete(s: Any, q: Any) -> list[tuple[Zgoda, dict]]:
    from openkamil import zakres

    q = q.where(ZgodaStala.rodzaj == ZADANIE, ZgodaStala.cofnieto.is_not(None))
    q = q.where(ZgodaStala.cofnal.not_in((zakres.ZASTAPIONA, "kopia danych")))
    q = q.where(ZgodaStala.cofnal.not_like(f"{decyzje.ZASTAPIL}%"))  # zakończyła ją nowa decyzja, i to ona obowiązuje
    pary = ((zgody._widok(z), _zadanie(s, z)) for z in s.scalars(q.order_by(ZgodaStala.id)))
    return [(z, m) for z, m in pary if m is not None]


def _po_zgodzie(x: Wpis, z: Zgoda) -> Wpis:
    """Późniejsza zgoda znosiła starsze prośby o pytanie: prośba pamięta, której zgody nie dotyczy."""
    if x.decyzja != PYTAJ or x.zgoda == z.id or x.utworzono >= z.utworzono:
        return x
    g = x.granice
    tematy = tuple(t for t in (*x.slowa_tematu, *g.get("oraz", ())) if t)
    cale = z.rodzaj == ZADANIE
    if g.get("cofnieta"):  # o ten sam krok Kamil przestaje pytać dopiero po nowej zgodzie na takie zadanie
        zniesiona = cale
    elif g.get("wyjatek"):
        zniesiona = (z.zrodlo == "przycisk" and not cale) or _nazywa(x, tematy, z)
    else:
        zniesiona = not tematy or cale or z.zrodlo == "przycisk" or _nazywa(x, tematy, z)
    return replace(x, granice={**g, "oprocz_zgod": sorted({*g.get("oprocz_zgod", ()), z.id})}) if zniesiona else x


def _nazywa(x: Wpis, tematy: tuple[str, ...], z: Zgoda) -> bool:
    if opisane := x.granice.get("opisane"):
        return zgody.nazwane(Zamiar(zgody.COFNIJ, opisane=tuple(opisane)), z.cytat or "")
    rodzaj = x.skutek.removeprefix(decyzje.RODZAJ) if x.skutek.startswith(decyzje.RODZAJ) and not tematy else ""
    w = Zamiar(zgody.COFNIJ, frozenset({rodzaj} - {""}), rzecz=tematy)
    return zgody.nazwane(w, z.cytat or "")


# --- nowa decyzja a dawne zapisy --------------------------------------------------------------------------------------
def _wiersz(s: Any, z: Zgoda) -> list[Wpis]:
    """Co mówi jeden dawny zapis, bez wyjątków zapisanych razem z nim."""
    if z.rodzaj == zgody.PYTAJ:
        return list(_z_prosby(z))
    m = _zadanie(s, z) if z.rodzaj == ZADANIE else None
    return [] if z.rodzaj == ZADANIE and m is None else list(_ze_zgody(z, m))


def _w_calosci(nowa: Wpis, z: Zgoda, wpisy: list[Wpis]) -> bool:
    """Czy nowa decyzja obejmuje cały dawny zapis. Gdy tylko część, zapis zostaje, a w tej części wygrywa nowa."""
    if not wpisy or any(w.utworzono > nowa.utworzono or w.granice.get("notatki") for w in wpisy):
        return False
    if z.rodzaj != ZADANIE:
        return all(decyzje._konczy(nowa, w) for w in wpisy)
    if nowa.decyzja != PYTAJ or nowa.temat or any(nowa.zadanie not in ("", w.zadanie) for w in wpisy):
        return False
    if nowa.miejsce == WSZEDZIE:
        return nowa.skutek == WSZYSTKO
    cele = [o for o in z.odbiorcy if ":" in o]
    calosc = bool(cele) and len(cele) == len(z.odbiorcy) and nowa.skutek in (WSZYSTKO, decyzje.WYSYLKA)
    return calosc and all(nowa.miejsce in decyzje.nadrzedne(o) for o in cele)


def zakoncz(s: Any, nowa: Wpis, kto: Collection[str]) -> list[Wpis]:
    """Kończy dawne zapisy tej osoby, które nowa decyzja zastępuje w całości."""
    wynik = []
    teraz = zgody._teraz()
    for x in s.scalars(select(ZgodaStala).where(ZgodaStala.kto.in_(sorted(kto)), ZgodaStala.cofnieto.is_(None))):
        z = zgody._widok(x)
        if (z.wazna_do is None or z.wazna_do > teraz) and _w_calosci(nowa, z, wpisy := _wiersz(s, z)):
            x.cofnieto, x.cofnal = nowa.utworzono, f"{decyzje.ZASTAPIL}{nowa.id}"
            wynik.append(wpisy[0])
    s.flush()
    return wynik


def zakonczone(s: Any, nr: int) -> list[Wpis]:
    q = select(ZgodaStala).where(ZgodaStala.cofnal == f"{decyzje.ZASTAPIL}{nr}").order_by(ZgodaStala.id)
    return [w[0] for x in s.scalars(q) if (w := _wiersz(s, zgody._widok(x)))]


def wznow(s: Any, nr: int) -> list[Wpis]:
    """Decyzja o tym numerze była pomyłką: wracają dawne zapisy, które zakończyła, jeśli nadal są ważne."""
    wynik = zakonczone(s, nr)
    teraz = zgody._teraz()
    wracaja = [w for w in wynik if w.wazna_do is None or w.wazna_do > teraz]
    for w in wracaja:
        x = s.get(ZgodaStala, w.zgoda)
        x.cofnieto = x.cofnal = None
    s.flush()
    return wracaja


def nowsza(s: Any, w: Wpis, kto: Collection[str]) -> Wpis | None:
    """Dawny zapis późniejszy niż słowa z `w`, który im przeczy: zgoda odwołana przez osobę albo jej prośba „pytaj”."""
    from openkamil import zakres

    if w.decyzja != NIE_PYTAJ:
        return None
    q = select(ZgodaStala).where(ZgodaStala.kto.in_(sorted(kto))).order_by(ZgodaStala.id.desc())
    for x in s.scalars(q):
        z = zgody._widok(x)
        if z.rodzaj == zgody.PYTAJ:
            if z.cofnieto is not None or z.utworzono <= w.utworzono:
                continue
        elif z.cofnieto is None or z.cofnieto <= w.utworzono or not _przez_osobe(x.cofnal or "", zakres.ZASTAPIONA):
            continue
        for y in _wiersz(s, z):
            if (y.zadanie and w.zadanie and y.zadanie != w.zadanie) or (y.temat and y.temat != w.temat):
                continue
            if decyzje._styka(w, y) if y.cale else decyzje._styka(y, w):
                return replace(y, koniec=z.cofnieto, zakonczyl=x.cofnal)
    return None


def _przez_osobe(kto: str, zastapiona: str) -> bool:
    return kto not in ("", zastapiona, "kopia danych", "rutyna") and not kto.startswith(decyzje.ZASTAPIL)
