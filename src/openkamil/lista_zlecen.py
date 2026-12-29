"""Narzędzie lista_zlecen: porządek na liście zleceń, po kilka naraz i z cofnięciem.

Lista ma dwa źródła:
- rozmowy z aplikacji: nazwa, przypięcie, archiwum i zatrzymanie. Widzi je tylko właściciel i tylko wtedy, gdy odpowiedź
  czyta on sam;
- zlecenia z komunikatorów, które trwają, czekają albo stanęły: można je zatrzymać. Każdy widzi tylko swoje, a gdy
  odpowiedź czytają też inni, tylko te z tej rozmowy.

Każda zmiana zostaje z wcześniejszą wartością w zaszyfrowanym zapisie historii (historia_pracy.py). Cofnięcie przywraca
tylko to, czego nikt potem nie zmienił ręcznie, a zatrzymaną pracę wznawia tak samo jak przycisk „Wznów”."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from openkamil import historia_narzedzie as hn
from openkamil import historia_pracy as hp
from openkamil import kolejka as kol
from openkamil import po_tle
from openkamil.dawne_rozmowy import _data, _skrot, _strefa, _utc, _wlasciciel, _znak
from openkamil.db import sesja
from openkamil.db.modele import RozmowaAplikacji, ZlecenieWKolejce
from openkamil.pamiec import BladPamieci
from openkamil.wspolne import pasuje

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

POKAZ, NAZWIJ, ZATRZYMAJ, COFNIJ = "pokaz", "nazwij", "zatrzymaj", "cofnij"
# co → (pole rozmowy, nowa wartość, zdanie o tym, co już zrobione)
POLA = {
    "przypnij": ("przypiete", True, "Przypięte"),
    "odepnij": ("przypiete", False, "Odpięte"),
    "archiwizuj": ("archiwum", True, "Przeniesione do archiwum"),
    "przywroc": ("archiwum", False, "Przywrócone z archiwum"),
}
CO = (POKAZ, NAZWIJ, *POLA, ZATRZYMAJ, COFNIJ)
KTORE = ("aktywne", "trwa", "przypiete", "archiwum", "wszystkie")
W_TOKU = (kol.CZEKA, hp.TRWA, po_tle.W_TLE)
MAX_LINII, MAX_NARAZ, MAX_NAZWA = 60, 100, 80

PRZY_INNYCH = (
    "Tutaj odpowiedź czytają też inni, więc widać tylko zlecenia tej osoby z tej rozmowy. Resztę jej listy uporządkuję "
    "w rozmowie prywatnej."
)
TYLKO_ZATRZYMANIE = (
    "to zlecenie z komunikatora: stoi w swoim wątku, a nie na liście w aplikacji, więc da się je tylko zatrzymać"
)
JESZCZE_KONCZY = "ta praca jeszcze się kończy; spróbuj za chwilę"


@dataclass
class Pozycja:
    znak: str  # „r1a2b3c4”: rozmowa z aplikacji, „k45”: zlecenie z komunikatora
    tytul: str
    kiedy: float
    trwa: bool = False
    zid: str | None = None
    dane: dict[str, Any] = field(default_factory=dict)  # pola rozmowy z aplikacji
    sprawa: hn.Sprawa | None = None

    @property
    def nazwa(self) -> str:
        return f"„{_skrot(self.tytul, 60)}”" if self.tytul else f"bez nazwy ({self.znak})"


# --- co jest na liście ------------------------------------------------------------------------------------------------
def _z_aplikacji() -> list[Pozycja]:
    from openkamil.ai.api import rozmowy_w_toku

    trwa, wynik = set(rozmowy_w_toku()), []
    with sesja() as s:
        q = select(RozmowaAplikacji.id, RozmowaAplikacji.dane, RozmowaAplikacji.zmieniono)
        for id_, surowe, kiedy in s.execute(q.order_by(RozmowaAplikacji.zmieniono.desc())):
            try:
                dane = json.loads(surowe)
            except ValueError:
                continue
            if not isinstance(dane, dict):
                continue
            pola = {k: dane.get(k) for k in ("tytul", "przypiete", "archiwum", "status")}
            wynik.append(
                Pozycja(
                    _znak("aplikacja", id_),
                    str(dane.get("tytul") or ""),
                    _utc(kiedy).timestamp(),
                    id_ in trwa,
                    id_,
                    pola,
                )
            )
    return wynik


def _pozycje(p: Praca) -> list[Pozycja]:
    z = hn.zakres(p)
    lista = _z_aplikacji() if z.prywatnie and _wlasciciel(p) else []
    for sp in hn._sprawy(p, z):
        if sp.nr is None or sp.kto not in z.osoby or sp.rozmowa.startswith("aplikacja:"):
            continue
        if sp.stan in (*W_TOKU, "przerwane"):
            lista.append(Pozycja(f"k{sp.nr}", sp.tytul, sp.start, sp.stan in W_TOKU, sprawa=sp))
    return lista


def _linia(p: Praca, x: Pozycja, z: hn.Zakres) -> str:
    czesci = [x.znak, x.nazwa]
    if x.sprawa is not None:
        czesci += [hn._kiedy(x.kiedy), hn._gdzie(x.sprawa), hn._stan(x.sprawa, z)]
    else:
        czesci.append(f"ostatnio {hn._kiedy(x.kiedy)}")
        czesci += [n for n, k in (("przypięte", "przypiete"), ("w archiwum", "archiwum")) if x.dane.get(k)]
        if x.zid == p.aplikacja:
            czesci.append("to ta rozmowa")
        elif x.trwa:
            czesci.append("Kamil teraz nad tym pracuje")
        elif x.dane.get("status") == "czeka":
            czesci.append("czeka na odpowiedź osoby")
    return "- " + " · ".join(czesci)


def _opis_zmiany(zmiany: list[hp.Zmiana]) -> str:
    nazwy = [f"„{_skrot(x.dane.get('tytul') or 'bez nazwy', 60)}”" for x in zmiany]
    reszta = f" i {len(nazwy) - 5} innych" if len(nazwy) > 5 else ""
    return f"{zmiany[0].co}: {', '.join(nazwy[:5])}{reszta}"


def _pokaz(p: Praca, a: dict) -> str:
    ktore = (a.get("ktore") or "aktywne").strip().lower()
    if ktore not in KTORE:
        raise BladPamieci(f"nieznane ktore={ktore}. Do wyboru: {', '.join(KTORE)}")
    czego, do, z = (a.get("czego") or "").strip(), _data(a, "do"), hn.zakres(p)
    koniec = None
    if do is not None:
        koniec = datetime(do.year, do.month, do.day, tzinfo=_strefa()) + timedelta(days=1)

    def pasuje_tu(x: Pozycja) -> bool:
        if koniec is not None and x.kiedy >= koniec.timestamp():
            return False
        if czego and not pasuje(czego, x.tytul):
            return False
        archiwum = bool(x.dane.get("archiwum"))
        return {
            "aktywne": not archiwum,
            "trwa": x.trwa,
            "przypiete": bool(x.dane.get("przypiete")) and not archiwum,
            "archiwum": archiwum,
            "wszystkie": True,
        }[ktore]

    znalezione = [x for x in _pozycje(p) if pasuje_tu(x)]
    znalezione.sort(key=lambda x: (not x.dane.get("przypiete"), -x.kiedy))
    linie = [f"Na liście ({ktore}): {len(znalezione)}."] if znalezione else ["Nic takiego nie ma na liście."]
    linie += [_linia(p, x, z) for x in znalezione[:MAX_LINII]]
    if len(znalezione) > MAX_LINII:
        linie.append(f"… i jeszcze {len(znalezione) - MAX_LINII}. Zawęź przez `czego`, `ktore` albo `do`.")
    if cofnij := hp.do_cofniecia(z.osoby, skad=None if z.prywatnie else z.rozmowa):
        linie.append(
            f"Ostatnie zmiany, które da się cofnąć (co={COFNIJ}, zmiana=numer; zatrzymana praca rusza wtedy dalej):"
        )
        linie += [f"- zmiana {nr} · {hn._kiedy(kiedy)} · {_opis_zmiany(x)}" for nr, kiedy, x in cofnij]
    if not z.prywatnie:
        linie.append(PRZY_INNYCH)
    elif not _wlasciciel(p):
        linie.append(
            "To zlecenia, które trwają, czekają albo stanęły. Skończone zostają w swoich wątkach; pokaże je historia_pracy."
        )
    return "\n".join(linie)


# --- zmiany -----------------------------------------------------------------------------------------------------------
def _wskazane(p: Praca, znaki: list) -> tuple[list[tuple[int, Pozycja]], list[str]]:
    if not znaki:
        raise BladPamieci("podaj `zlecenia`: znaki z listy (co=pokaz), np. r1a2b3c4 albo k45")
    if len(znaki) > MAX_NARAZ:
        raise BladPamieci(f"naraz zmienię najwyżej {MAX_NARAZ} pozycji; podziel to na części")
    znane = {x.znak: x for x in _pozycje(p)}
    trafione: dict[str, tuple[int, Pozycja]] = {}
    nieznane = []
    for i, znak in enumerate(str(z).strip() for z in znaki):
        if (x := znane.get(znak)) is None:
            nieznane.append(f"{znak}: nie ma tego na liście tej osoby albo już się skończyło")
        else:
            trafione.setdefault(znak, (i, x))
    return list(trafione.values()), nieznane


def _zapisz_pola(zid: str, pola: dict[str, Any]) -> str | None:
    """Powód, gdy się nie udało. Zmienia same pola: wiadomości i reszta rozmowy zostają."""
    from openkamil import rozmowy_aplikacji as ra

    w = ra.zapisz([ra.RozmowaZapis(id=zid, dane=pola)])
    if w.zapisane:
        return None
    return w.komunikat or "tej rozmowy już nie ma"


def _zmien(p: Praca, co: str, a: dict) -> str:
    wybrane, nie = _wskazane(p, list(a.get("zlecenia") or []))
    nazwy = [" ".join(str(n).split())[:MAX_NAZWA] for n in a.get("nazwy") or []]
    if co == NAZWIJ and (len(nazwy) != len(a["zlecenia"]) or not all(nazwy)):
        raise BladPamieci("podaj `nazwy`: po jednej nowej nazwie na każdą pozycję z `zlecenia`, w tej samej kolejności")
    zrobione, bylo, zmiany, trwa = [], [], [], []
    for i, x in wybrane:
        if x.zid is None:
            nie.append(f"{x.nazwa}: {TYLKO_ZATRZYMANIE}")
            continue
        pole, nowe = ("tytul", nazwy[i]) if co == NAZWIJ else POLA[co][:2]
        stare = x.dane.get(pole)
        if stare == nowe or (not nowe and not stare):
            bylo.append(x.nazwa)
            continue
        if powod := _zapisz_pola(x.zid, {pole: nowe}):
            nie.append(f"{x.nazwa}: {powod}")
            continue
        zmiany.append(
            hp.Zmiana(hp.z_okna(x.zid), {"zid": x.zid, "pole": pole, "przed": stare, "po": nowe, "tytul": x.tytul})
        )
        zrobione.append(f"{x.nazwa} → „{nowe}”" if co == NAZWIJ else x.nazwa)
        if co == "archiwizuj" and x.trwa:
            trwa.append(x.nazwa)
    linie = []
    if zrobione:
        linie.append(f"{'Nowe nazwy' if co == NAZWIJ else POLA[co][2]} ({len(zrobione)}): {', '.join(zrobione)}.")
    if trwa:
        linie.append(f"Praca nad tym trwa dalej, bo archiwum jej nie zatrzymuje: {', '.join(trwa)}.")
    return _podsumuj(p, co, linie, bylo, nie, zmiany)


def _podsumuj(p: Praca, co: str, linie: list[str], bylo: list[str], nie: list[str], zmiany: list[hp.Zmiana]) -> str:
    if bylo:
        linie.append(f"Bez zmian, bo już tak było: {', '.join(bylo)}.")
    if nie:
        linie.append("Nie wyszło: " + "; ".join(nie) + ".")
    if zmiany:
        nr = hp.zapisz_zmiany(hp.kto(p), hp.rozmowa(p), co, zmiany)
        linie.append(
            f"Da się to cofnąć: co={COFNIJ}, zmiana={nr}. Powiedz osobie krótko, co się zmieniło."
            if nr
            else "Tej zmiany nie udało się zapisać do cofnięcia; w razie potrzeby odwróć ją drugą zmianą."
        )
    elif nie and not bylo:
        raise BladPamieci("nic nie zmieniłem. " + " ".join(linie))
    return "\n".join(linie)


# --- zatrzymanie ------------------------------------------------------------------------------------------------------
def _kopia_okna(zid: str) -> dict | None:
    """Zlecenie z rozmowy w aplikacji, zanim zniknie razem z zatrzymaniem: z niego wraca przy cofnięciu."""
    z = ZlecenieWKolejce
    with sesja() as s:
        w = s.scalars(
            select(z)
            .where(z.zrodlo == "okno", z.rozmowa == zid, z.stan.in_((kol.CZEKA, kol.PRACUJE, kol.W_OKNIE)))
            .order_by(z.id.desc())
        ).first()
        if w is None:
            return None
        d = json.loads(w.dane)
        d["ruszylo"] = w.stan != kol.CZEKA or bool(w.proby)
        return d


def _zatrzymaj(p: Praca, a: dict) -> str:
    from openkamil.ai.api import zatrzymaj_zlecenie_okna

    wybrane, nie = _wskazane(p, list(a.get("zlecenia") or []))
    zrobione, zmiany = [], []
    for _, x in wybrane:
        if x.zid is not None:
            if x.zid == p.aplikacja:
                nie.append(
                    f"{x.nazwa}: to praca, w której teraz jestem. Zatrzymuje ją przycisk „Zatrzymaj” w tej rozmowie"
                )
                continue
            if not x.trwa:
                nie.append(f"{x.nazwa}: nic się tam teraz nie dzieje")
                continue
            kopia = _kopia_okna(x.zid)
            w = zatrzymaj_zlecenie_okna(x.zid)
            dane = {"zid": x.zid, "praca": kopia, "tytul": x.tytul}
        else:
            if (k := kol.aktywna()) is None:
                nie.append(f"{x.nazwa}: kolejka zleceń nie działa, więc użyj „Zatrzymaj” w wątku tego zlecenia")
                continue
            w = k.zatrzymaj_zlecenie(x.sprawa.nr, x.sprawa.kto)
            dane = {"nr": x.sprawa.nr, "kto": x.sprawa.kto, "tytul": x.tytul}
        if not w.ok:
            nie.append(f"{x.nazwa}: {w.tekst.rstrip('.')}")
            continue
        zrobione.append(x.nazwa)
        zmiany.append(hp.Zmiana(hp.z_okna(x.zid) if x.zid else x.sprawa.rozmowa, dane))
    linie = []
    if zrobione:
        linie.append(
            f"Zatrzymane ({len(zrobione)}): {', '.join(zrobione)}. Praca w toku kończy się w kilka sekund, a to, co było "
            "gotowe, zostaje."
        )
    return _podsumuj(p, ZATRZYMAJ, linie, [], nie, zmiany)


def _wznow_okno(d: dict) -> str | None:
    from openkamil import osobne_zlecenie, rozmowy_aplikacji
    from openkamil.ai.api import rozmowy_w_toku

    zid, praca = d["zid"], d.get("praca")
    if zid in rozmowy_w_toku():
        return JESZCZE_KONCZY
    if not praca:
        return "nie mam treści tego zlecenia; osoba może poprosić o nie jeszcze raz w tamtej rozmowie"
    if kol.aktywna() is None:
        return "kolejka zleceń nie działa"
    with sesja() as s:
        if s.get(RozmowaAplikacji, zid) is None:
            return "tej rozmowy już nie ma"
    if praca.pop("ruszylo", False):
        praca["nota"] = kol._z_nota(praca.get("nota"), kol.NOTA_WZNOW)
    for k in ("wznowienie", kol.STOP, "ciag"):
        praca.pop(k, None)
    nr = int(time.time() * 1000)
    praca["okno"] = {**praca["okno"], "odpowiedz": nr}
    praca["okno"].pop("oddane", None)
    rozmowy_aplikacji.dopisz_zlecenie(zid, {"msgs": [{"id": nr, "kto": "pracuje"}]})
    osobne_zlecenie.do_kolejki(zid, praca)
    return None


def _cofnij_pole(d: dict) -> str | None:
    with sesja() as s:
        w = s.get(RozmowaAplikacji, d["zid"])
        teraz = json.loads(w.dane) if w is not None else None
    if teraz is None:
        return "tej rozmowy już nie ma"
    if (teraz.get(d["pole"]) or None) != (d["po"] or None):
        return "ktoś zmienił to później, więc zostawiam nowsze"
    return _zapisz_pola(d["zid"], {d["pole"]: d["przed"]})


RUSZAJA = (
    "Prace już ruszyły same, z całą treścią pierwotnej prośby, a wynik każda odda tam, gdzie ją zlecono. Powiedz to "
    "osobie i na tym skończ: nie rób ich tutaj drugi raz, nie szukaj do nich danych i nie dopytuj o szczegóły"
)


def _cofnij(p: Praca, a: dict) -> str:
    z = hn.zakres(p)
    # Przy innych tylko zmiany zrobione w tej rozmowie: tamte mogą nosić nazwy prywatnych spraw.
    grupa = hp.zmiany(z.osoby, skad=None if z.prywatnie else z.rozmowa, nr=a.get("zmiana"))
    if not grupa:
        return (
            "Nie mam takiej zmiany do cofnięcia: już ją cofnięto, była dawno albo zrobiono ją gdzie indziej. Zobacz "
            f"listę (co={POKAZ}) i popraw to zwykłą zmianą."
        )
    zrobione, nie = [], []
    for x in grupa:
        d, nazwa = x.dane, f"„{_skrot(x.dane.get('tytul') or 'bez nazwy', 60)}”"
        if "pole" in d:
            powod = _cofnij_pole(d)
        elif "zid" in d:
            powod = _wznow_okno(d)
        elif (k := kol.aktywna()) is None:
            powod = "kolejka zleceń nie działa"
        else:
            w = k.dokoncz_zlecenie(d["nr"], d["kto"])
            powod = None if w.ok else JESZCZE_KONCZY if w.tekst == kol.DOKONCZ_TRWA else w.tekst.rstrip(".")
        if powod == JESZCZE_KONCZY:
            nie.append(f"{nazwa}: {powod}")
            continue
        hp.usun_zmiane(x.id)
        if powod:
            nie.append(f"{nazwa}: {powod}")
        else:
            zrobione.append(nazwa)
    co = grupa[0].co
    linie = []
    if zrobione:
        jak = RUSZAJA if co == ZATRZYMAJ else "Jest tak jak przed zmianą"
        linie.append(f"Cofnięte ({len(zrobione)}): {', '.join(zrobione)}. {jak}.")
    if nie:
        linie.append("Nie cofnąłem: " + "; ".join(nie) + ".")
    return "\n".join(linie)


# --- narzędzie --------------------------------------------------------------------------------------------------------
def lista(p: Praca, a: dict) -> str:
    co = (a.get("co") or POKAZ).strip().lower()
    if co not in CO:
        raise BladPamieci(f"nieznane co={co}. Do wyboru: {', '.join(CO)}")
    if co == POKAZ:
        return _pokaz(p, a)
    if co == COFNIJ:
        return _cofnij(p, a)
    return _zatrzymaj(p, a) if co == ZATRZYMAJ else _zmien(p, co, a)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import LISTA_TEKSTOW, Narzedzie

    return [
        Narzedzie(
            "lista_zlecen",
            "Porządek na liście zleceń tej osoby: pokaż ją, zmień nazwy, przypnij, przenieś do archiwum albo przywróć i "
            "zatrzymaj prace, które trwają lub czekają. Po kilka naraz, a każdą zmianę da się cofnąć. Nazwy, przypięcie i "
            "archiwum dotyczą rozmów w aplikacji właściciela; zlecenia z komunikatorów da się zatrzymać.",
            {
                "co": ("string", False, f"{', '.join(CO)} (domyślnie {POKAZ})"),
                "zlecenia": (LISTA_TEKSTOW, False, "znaki pozycji z listy, np. r1a2b3c4 albo k45; do 100 naraz"),
                "nazwy": (LISTA_TEKSTOW, False, "przy nazwij: nowe nazwy w kolejności `zlecenia`"),
                "ktore": ("string", False, f"przy pokaz: {', '.join(KTORE)} (domyślnie aktywne)"),
                "czego": ("string", False, "przy pokaz: słowa z nazwy"),
                "do": ("string", False, "przy pokaz: tylko nieruszane od tego dnia, RRRR-MM-DD (stare sprawy)"),
                "zmiana": ("integer", False, "przy cofnij: numer zmiany z wyniku; puste: ostatnia"),
            },
            lista,
            "Osoba chce posprzątać na liście, coś przemianować, przypiąć, schować do archiwum, przerwać inną pracę albo "
            "cofnąć taki porządek. Najpierw co=pokaz, bo stamtąd są znaki. Archiwum niczego nie kasuje.",
            dla=hn.dla,
            powtarzalne=True,
            **hn.bez_ryzyka(),
        )
    ]
