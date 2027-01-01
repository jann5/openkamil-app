"""„Przywróć zgody”: powrót dokładnie do stanu sprzed ostatniego cofnięcia.

„Zawsze pytaj” w nowym wątku cofa wszystko i to jest dobre polecenie. Człowiek musi jednak móc się z niego wycofać jednym
zdaniem, a nie zakładać każdą zgodę od nowa. Dlatego każde cofnięcie słowami zapisuje, co dokładnie zmieniło: które
zgody zamknęło, o jakie tematy dopisało pytanie, którym stałym zadaniom zabrało zgodę z ich założenia i jaką prośbę „zawsze
pytaj” zapisało. Powrót odwraca tylko to: inne prośby i zgody cofnięte wcześniej zostają, jak są, a Kamil mówi, co jeszcze
obowiązuje. Drugie „przywróć zgody” odwraca zmianę sprzed poprzedniej. Nowej zgody powrót nie tworzy."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select

from openkamil import wlasne_slowa, zasada_pytania, zgoda_czesc, zgoda_z_podpowiedzi, zgody
from openkamil.db import sesja
from openkamil.db.modele import Meta, Rutyna, ZgodaStala
from openkamil.jezyk_okna import dwa, po_angielsku, wersja, z_przekladem
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca
    from openkamil.zgoda_czesc import Wybor

log = logging.getLogger(__name__)
_KAWALEK = 500  # tyle znaków mieści jedna wartość w Meta
_NIEDAWNO = timedelta(days=1)
_ILE_ZMIAN = 6  # tyle ostatnich zmian da się odwrócić
JAK = dwa("Żeby wrócić do poprzedniego stanu, napisz „przywróć zgody”.")


# --- jak o to prosi człowiek ------------------------------------------------------------------------------------------
_ZGODY = r"(?:zgod\w*|zgód|pozwole\w*|uprawnie\w*|consents?|permissions?|approvals?)"
_PRZYWROC = (
    r"(?:przywróć|przywroc|przywróćcie|przywracam|przywrócić|przywrocic|oddaj|oddaję|oddaje|"
    r"restore|reinstate|bring\s+back|give\s+back)"
)
_WPROST = re.compile(rf"\b{_PRZYWROC}\b[^.!?\n]{{0,60}}\b{_ZGODY}\b|\bwróć\s+do\s+(?:\w+\s+){{0,2}}{_ZGODY}\b", re.I)
_JAK_BYLO = re.compile(
    rf"\b{_PRZYWROC}\b[^.!?\n]{{0,40}}\b(?:poprzedni\w*|jak\s+był\w*|wcześniejsz\w*|previous|earlier|as\s+it\s+was)\b|"
    r"\bwróć\s+do\s+(?:tego,?\s+)?(?:poprzedni\w*|wcześniejsz\w*|co\s+był\w*|jak\s+był\w*)|"
    r"\b(?:ma|niech|mia[łl]o)\s+być\s+(?:znowu\s+|znów\s+)?(?:tak,?\s+)?jak\s+(?:było|był[ao]|wcześniej|przedtem|dawniej)\b|"
    r"\b(?:rób|działaj)\s+(?:znowu\s+|znów\s+|dalej\s+)?(?:tak,?\s+)?jak\s+(?:było|wcześniej|przedtem|dawniej)\b|"
    r"\b(?:put|set|change|switch)\s+(?:it|them|that|everything)\s+back\b|\bback\s+to\s+(?:how|the\s+way)\s+(?:it|things)\b",
    re.I,
)
_LUZNO = re.compile(
    r"\b(?:przywr|wróć|wroc|wraca|powr|poprzedn|wcześniej|znów|znowu|było|odwoł|restor|reinstat|back|undo|again|previous|before)",
    re.I,
)
_PYTA_JAK = re.compile(r"\W*(?:a\s+)?(?:jak|co|dlaczego|czemu|kiedy|gdzie|how|what|why|when|where)\b", re.I)
_ZAPRZECZA = re.compile(r"\b(?:nie|don.?t|do\s+not|never|nigdy)\s+(?:\w+\s+){0,2}$", re.I)


def _zdania(tekst: str) -> list[str]:
    return [z for z in re.split(r"(?<=[.!?])\s+|\n", wlasne_slowa.wlasne(tekst or "")) if z.strip()]


def _trafia(wzor: re.Pattern[str], tekst: str) -> str:
    """Zdanie z tą prośbą, bez „nie” przed nią i bez „jak przywrócić zgody?”."""
    for z in _zdania(tekst):
        m = wzor.search(z)
        if m is not None and not _PYTA_JAK.match(z) and not _ZAPRZECZA.search(z[: m.start()]):
            return z
    return ""


_COFNIJ_TO = re.compile(
    r"\b(?:cofnij|odwołaj|odwolaj|odkręć|odkrec|anuluj|undo|revert|cancel)\s+(?:to|tamto|that|it|this)\b[,;:.!]?", re.I
)


def odwraca(p: Praca, kto: str, tekst: str) -> bool:
    """„Cofnij to, przywróć zgody” samo wygląda na kolejne cofnięcie, a jest powrotem. Tak samo gołe „cofnij to” zaraz
    po wiadomości, która zgody cofnęła."""
    moje = wlasne_slowa.wlasne(tekst or "")
    if _COFNIJ_TO.search(moje) is None and not _trafia(_WPROST, moje):
        return False
    reszta = _COFNIJ_TO.sub(" ", moje)
    z = zgody.rozpoznaj(zgody.Slowa("", reszta))
    if z is not None and z.intencja == zgody.COFNIJ:
        return False  # „przywróć zgodę na maile, ale o wpisy pytaj”: rozstrzyga model
    return bool(_trafia(_WPROST, reszta) or _trafia(_JAK_BYLO, reszta)) or _samo_cofnij_to(p, kto, reszta)


def _samo_cofnij_to(p: Praca, kto: str, reszta: str) -> bool:
    z = ostatnie(kto)
    return (
        z is not None
        and not re.search(r"\w{4,}", reszta)
        and len(p.slowa) > 1
        and _skrot(p.slowa[1]) == z.tekst
        and z.rozmowa == rozmowa(p)
        and datetime.now(UTC) - z.kiedy < _NIEDAWNO
    )


# --- co zmieniło cofnięcie --------------------------------------------------------------------------------------------
@dataclass
class Zdarzenie:
    kiedy: datetime
    tekst: str  # skrót wiadomości, która cofnęła
    rozmowa: str = ""
    praca: str = ""  # zlecenie, w którym padły te słowa: to samo zdanie napisane drugi raz to osobne cofnięcie
    zgody: set[int] = field(default_factory=set)
    tematy: dict[int, set[str]] = field(default_factory=dict)  # zgoda została, ale od teraz pyta o te tematy
    zadania: dict[int, set[str]] = field(default_factory=dict)  # `rutyny.bez_slow` dopisane tym cofnięciem
    prosby: set[int] | None = field(default_factory=set)  # „zawsze pytaj” z tych słów; None: zapis sprzed tego pola
    dawniejsze: bool = False  # nowsze zmiany osoba już odwróciła
    nowe: set[int] = field(default_factory=set)  # prośby „pytaj” z tych słów, zapisane jako decyzje (decyzje.py)

    def __bool__(self) -> bool:
        return bool(self.zgody or self.tematy or self.zadania or self.prosby or self.nowe)

    def dolacz(self, x: Zdarzenie) -> None:
        self.zgody |= x.zgody
        self.nowe |= x.nowe
        self.prosby = (self.prosby or set()) | (x.prosby or set())
        for moje, tamte in ((self.tematy, x.tematy), (self.zadania, x.zadania)):
            for n, y in tamte.items():
                moje[n] = moje.get(n, set()) | y


def _skrot(t: str) -> str:
    return hashlib.sha1(" ".join(str(t or "").casefold().split()).encode(), usedforsecurity=False).hexdigest()[:16]


def _klucz(kto: str) -> str:
    return f"zgody_cofniete:{_skrot(kto)}"


def _czytaj(s: Any, klucz: str) -> Any:
    wiersze = {m.klucz: m.wartosc for m in s.scalars(select(Meta).where(Meta.klucz.startswith(f"{klucz}:")))}
    tekst = "".join(wiersze.get(f"{klucz}:{i}", "") for i in range(len(wiersze)))
    return json.loads(tekst) if tekst else None


def _pisz(s: Any, klucz: str, dane: Any) -> None:
    s.execute(delete(Meta).where(Meta.klucz.startswith(f"{klucz}:")))
    if dane is None:
        return
    tekst = json.dumps(dane, ensure_ascii=True)
    for i, od in enumerate(range(0, len(tekst), _KAWALEK)):
        s.add(Meta(klucz=f"{klucz}:{i}", wartosc=tekst[od : od + _KAWALEK]))


def historia(kto: str) -> list[Zdarzenie]:
    """Zmiany, które da się odwrócić, od najnowszej."""
    with sesja() as s:
        d = _czytaj(s, _klucz(kto))
    return [_z_danych(x) for x in (d, *d.get("h", ()))] if d else []


def ostatnie(kto: str) -> Zdarzenie | None:
    return next(iter(historia(kto)), None)


def _z_danych(d: dict[str, Any]) -> Zdarzenie:
    return Zdarzenie(
        datetime.fromisoformat(d["t"]), d["z"], d.get("m", ""), d.get("p", ""), set(d["c"]),
        {int(k): set(v) for k, v in d["k"].items()}, {int(k): set(v) for k, v in d["r"].items()},
        set(d["q"]) if "q" in d else None, bool(d.get("d")), set(d.get("n", ())),
    )  # fmt: skip


def _dane(z: Zdarzenie) -> dict[str, Any]:
    dane = {
        "t": z.kiedy.isoformat(), "z": z.tekst, "m": z.rozmowa, "p": z.praca, "c": sorted(z.zgody),
        "k": {str(k): sorted(v) for k, v in z.tematy.items()}, "r": {str(k): sorted(v) for k, v in z.zadania.items()},
        "d": z.dawniejsze, "n": sorted(z.nowe),
    }  # fmt: skip
    return dane if z.prosby is None else {**dane, "q": sorted(z.prosby)}


def _zapisz(kto: str, zmiany: list[Zdarzenie]) -> None:
    pierwsza, *dalsze = [_dane(z) for z in zmiany if z][:_ILE_ZMIAN] or [None]
    with sesja() as s:
        _pisz(s, _klucz(kto), {**pierwsza, "h": dalsze} if pierwsza else None)


def _dopisz(p: Praca, kto: str, z: Zdarzenie) -> None:
    """Nowa zmiana na początek. Te same słowa z tego samego zlecenia to dalej jedna zmiana."""
    zmiany = historia(kto)
    dawne = zmiany[0] if zmiany else None
    ta_sama = p.droga_powrotu or p.zapisane_prosby or (dawne is not None and dawne.praca and dawne.praca == z.praca)
    if dawne is not None and dawne.tekst == z.tekst and ta_sama:
        z.dolacz(zmiany.pop(0))
    _zapisz(kto, [z, *zmiany])


def dolacz(p: Praca, kto: str, tekst: str, prosby: Iterable[int]) -> None:
    """Prośba „zawsze pytaj” należy do tej samej zmiany, co zgody cofnięte tymi słowami. Powtórzona prośba przejmuje
    zmianę, którą zaczęła pierwsza: „przywróć zgody” ma wtedy oddać to, co zabrała tamta."""
    nowe = set(prosby)
    zmiany = historia(kto)
    z = Zdarzenie(datetime.now(UTC), _skrot(tekst), rozmowa(p), p.zlecenie or "", prosby=nowe)
    if powtorzone := zasada_pytania.te_same(nowe, {n for x in zmiany for n in x.prosby or ()}):
        for x in [x for x in zmiany if x.tekst != z.tekst and (x.prosby or set()) & powtorzone]:
            z.dolacz(x)
            zmiany.remove(x)
        _zapisz(kto, zmiany)
    _dopisz(p, kto, z)
    p.zapisane_prosby |= nowe


def dolacz_decyzje(p: Praca, kto: str, tekst: str, numery: Iterable[int]) -> None:
    """„Pytaj” zapisane jako decyzja: „przywróć zgody” zdejmie ją i odda to, co zakończyła."""
    if nowe := set(numery):
        _dopisz(p, kto, Zdarzenie(datetime.now(UTC), _skrot(tekst), rozmowa(p), p.zlecenie or "", nowe=nowe))
        p.droga_powrotu = True


def _stan(kto: str) -> tuple[dict[int, set[str]], dict[int, set[str]]]:
    """(czynne zgody z tematami, o które pytają; stałe zadania z tym, na co ich słowa nie są już zgodą)."""
    from openkamil import rutyny

    with sesja() as s:
        czynne = {
            w.id: {k for k in json.loads(w.klasy or "[]") if k.startswith(zgody.PYTAJ_O)}
            for w in zgody._aktywne(s, kto)
        }
    return czynne, {r["id"]: rutyny.bez_slow(r["id"]) for r in rutyny.lista(kto)}


def rozmowa(p: Praca) -> str:
    m = p.miejsce
    return _skrot(f"{m.kanal}:{m.zespol}:{m.rozmowa}") if m is not None else ""


@contextmanager
def zapamietaj(p: Praca, kto: str, tekst: str) -> Iterator[None]:
    """Obejmuje cofnięcie: porównuje stan przed i po, więc nie musi wiedzieć, którą drogą ono poszło. Jedna wiadomość
    może cofać na raty (program na starcie, potem model narzędziem): to dalej jedno cofnięcie."""
    try:
        przed = _stan(kto)
    except Exception:  # noqa: BLE001  (cofnięcie jest ważniejsze niż droga powrotna)
        log.warning("nie zapamiętano stanu zgód", exc_info=True)
        yield
        return
    yield
    try:
        _porownaj(p, kto, tekst, przed)
    except Exception:  # noqa: BLE001
        log.warning("nie zapisano drogi powrotu do zgód", exc_info=True)


def _porownaj(p: Praca, kto: str, tekst: str, przed: tuple[dict[int, set[str]], dict[int, set[str]]]) -> None:
    czynne, zadania = _stan(kto)
    z = Zdarzenie(datetime.now(UTC), _skrot(tekst), rozmowa(p), p.zlecenie or "")
    z.zgody = set(przed[0]) - set(czynne)
    z.tematy = {n: nowe for n, t in czynne.items() if n in przed[0] and (nowe := t - przed[0][n])}
    z.zadania = {n: nowe for n, t in zadania.items() if (nowe := t - przed[1].get(n, set()))}
    if not z:
        return
    _dopisz(p, kto, z)
    p.droga_powrotu = True
    for opis in _zadania_bez_zgody(z, przed[1]):
        if opis not in p.cofniete_zgody:
            p.cofniete_zgody.append(opis)


def _zadania_bez_zgody(z: Zdarzenie, przed: dict[int, set[str]]) -> list[str]:
    """Stałe zadania, które wysyłały same na słowa z założenia, bez osobnej zgody: one też od teraz pytają, więc osoba
    ma je zobaczyć na liście."""
    from openkamil import rutyny, zakres_wpis

    with sesja() as s:
        ze_zgoda = {w.rutyna for n in z.zgody if (w := s.get(ZgodaStala, n)) is not None}
    wynik = []
    for nr in sorted(z.zadania):
        r = rutyny.jedna(nr)
        if r is None or not r["aktywna"] or str(nr) in ze_zgoda or rutyny.KAZDE_MIEJSCE in przed.get(nr, set()):
            continue
        w = zakres_wpis.wynik_zadania(nr)
        if w is None or not z.zadania[nr] & {rutyny.KAZDE_MIEJSCE, rutyny.RODZAJ_WYSYLKI.format(w[0].rodzaj)}:
            continue
        wynik.append(dwa("wysyłać wynik stałego zadania „{}”", r["nazwa"] or nr))
    return wynik


# --- powrót -----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Powrot:
    wrocily: tuple[str, ...] = ()
    pominiete: tuple[str, ...] = ()
    zdjete: tuple[str, ...] = ()  # prośby „zawsze pytaj”, które przestały obowiązywać
    zostaly: tuple[str, ...] = ()  # te, które obowiązują dalej
    wczesniej: tuple[str, ...] = ()  # zabrane wcześniejszą zmianą: nie wróciły
    karta: str = ""  # nic jeszcze nie wróciło: prośba z podpowiedzi czeka na kliknięcie karty


def _nie_wroci(s: Any, w: ZgodaStala) -> str:
    do = zgody._utc(w.wazna_do)
    if do is not None and do <= datetime.now(UTC):
        return dwa("{} (termin tej zgody minął)", z_przekladem(w.opis, po_angielsku(w.opis)))
    if (w.rutyna or "").isdigit() and s.get(Rutyna, int(w.rutyna)) is None:
        return dwa("{} (tego stałego zadania już nie ma)", z_przekladem(w.opis, po_angielsku(w.opis)))
    return ""


def prosi(tekst: str) -> bool:
    """Czy te słowa są prośbą o powrót do cofniętych zgód."""
    return bool(_trafia(_WPROST, tekst) or _trafia(_JAK_BYLO, tekst) or _COFNIJ_TO.search(tekst))


def _klucze_rzeczy(wybor: Wybor | None) -> list[list[Any]] | None:
    if wybor is None or wybor.wszystko:
        return None
    return [[x.zgoda, x.zadanie, x.temat] for x in wybor.rzeczy]


def wybor_z(kto: str, klucze: list[list[Any]] | None) -> Wybor | None:
    if klucze is None:
        return None
    rzeczy = zgoda_czesc.cofniete(_razem(historia(kto)))
    return zgoda_czesc.Wybor(False, [x for x in rzeczy if [x.zgoda, x.zadanie, x.temat] in klucze])


def co_wroci(kto: str, klucze: list[list[Any]] | None) -> tuple[list[str], list[str]]:
    """To, co zrobi `przywroc`, zanim to zrobi: co znowu zadziała i co przestanie obowiązywać."""
    from openkamil import decyzje, decyzje_opis

    zmiany, wybor = historia(kto), wybor_z(kto, klucze)
    wroci: list[str] = []
    przestanie: list[str] = []
    for z in zmiany if wybor is not None else zmiany[:1]:
        for nr in sorted(z.nowe):
            stare, w = decyzje.zastapione(nr), decyzje.jedna(nr)
            if wybor is not None and not (stare and all(x.dawny and x.zgoda in wybor.zgody for x in stare)):
                continue
            if w is not None and w.koniec is None:
                przestanie.append(decyzje_opis.opis(w))
                wroci += [decyzje_opis.opis(x) for x in stare if x.decyzja == decyzje.NIE_PYTAJ]
        for x in zgoda_czesc.cofniete(z):
            if klucze is None or [x.zgoda, x.zadanie, x.temat] in klucze:
                (przestanie if x.temat else wroci).append(x.opis)
        if wybor is None:
            przestanie += zasada_pytania.z_wiadomosci(kto, z.prosby, z.tekst, z.kiedy)
    return list(dict.fromkeys(wroci)), list(dict.fromkeys(przestanie))


def przywroc(p: Praca, kto: str, tekst: str, wybor: Wybor | None = None, *, z_karty: bool = False) -> Powrot | None:
    """Odwraca ostatnią zmianę w całości albo tylko to, co osoba nazwała (`wybor`), także z wcześniejszych zmian. None:
    nie ma czego odwracać. Prośba z podpowiedzi Kamila najpierw staje na karcie (`z_karty`: osoba ją kliknęła)."""
    if not (zmiany := historia(kto)):
        return None
    if not z_karty and zgoda_z_podpowiedzi.ulozone(p, tekst):
        klucze = _klucze_rzeczy(wybor)
        if not any(co_wroci(kto, klucze)):
            return None
        return Powrot(karta=zgoda_z_podpowiedzi.na_karte(p, "powrot", tekst=tekst, wybor=klucze))
    czesc = wybor is not None and not wybor.wszystko
    wrocily: list[str] = []
    pominiete: list[str] = []
    zdjete: list[str] = []
    if czesc:
        for z in zmiany:
            _zdejmij_decyzje(kto, z, wybor, wrocily)
            _oddaj(kto, z, wybor, wrocily, pominiete)
    else:
        z = zmiany.pop(0)
        zdjete = _zdejmij_decyzje(kto, z, None, wrocily)
        _oddaj(kto, z, None, wrocily, pominiete)
        zdjete += zasada_pytania.zdejmij_z_wiadomosci(kto, z.prosby, z.tekst, z.kiedy)
        for x in zmiany:
            x.dawniejsze = True
    _zapisz(kto, zmiany)
    with sesja() as s:
        slowa = _czytaj(s, _klucz_slow(kto)) or []
        _pisz(s, _klucz_slow(kto), [*(x for x in slowa if x != _skrot(tekst)), _skrot(tekst)][-20:])
    p.pytaj_teraz = False
    wrocily = list(dict.fromkeys(wrocily))
    p.przywrocone_zgody += wrocily
    return Powrot(
        tuple(wrocily),
        tuple(dict.fromkeys(pominiete)),
        tuple(zdjete),
        tuple(str(x.opis) for x in zasada_pytania.lista(kto)),
        () if czesc else tuple(x.opis for x in zgoda_czesc.cofniete(_razem(zmiany)) if not x.temat),
    )


def _zdejmij_decyzje(kto: str, z: Zdarzenie, wybor: Wybor | None, wrocily: list[str]) -> list[str]:
    """Zdejmuje „pytaj” z tej zmiany razem z tym, co ono zakończyło. Przy wyborze tylko to, które zakończyło same wybrane
    zgody: szersze zostaje, a oddana węższa zgoda i tak z nim wygrywa."""
    from openkamil import decyzje, decyzje_opis

    zdjete = []
    for nr in sorted(z.nowe):
        if wybor is not None:
            stare = decyzje.zastapione(nr)
            if not stare or not all(x.dawny and x.zgoda in wybor.zgody for x in stare):
                continue
        if (c := decyzje.cofnij(nr, kto, decyzje.POMYLKA)) is not None:
            zdjete += [decyzje_opis.opis(x) for x in c.zakonczone]
            wrocily += [decyzje_opis.opis(x) for x in c.wrocily if x.decyzja == decyzje.NIE_PYTAJ]
        z.nowe.discard(nr)
    return zdjete


def _razem(zmiany: Iterable[Zdarzenie]) -> Zdarzenie:
    z = Zdarzenie(datetime.now(UTC), "")
    for x in zmiany:
        z.dolacz(x)
    return z


def _oddaj(kto: str, z: Zdarzenie, wybor: Wybor | None, wrocily: list[str], pominiete: list[str]) -> None:
    """Oddaje z tej zmiany wszystko (`wybor` None) albo to, co osoba wybrała, i wykreśla to z niej."""
    from openkamil import ktora_zgoda, rutyny

    chce = set(z.zgody) if wybor is None else wybor.zgody & z.zgody
    tematy = (
        dict(z.tematy)
        if wybor is None
        else {n: x for n, t in z.tematy.items() if (x := {y for y in t if (n, y) in wybor.tematy})}
    )
    zadania = {str(n) for n in wybor.zadania} if wybor is not None else set()
    with sesja() as s:
        widoki = []
        for n in sorted(chce):
            w = s.get(ZgodaStala, n)
            if w is None or w.kto != kto or w.cofnieto is None:
                continue
            if powod := _nie_wroci(s, w):
                pominiete.append(powod)
                continue
            w.cofnieto = w.cofnal = None
            widoki.append(zgody._widok(w))
            zadania.add(w.rutyna)
        for n, x in tematy.items():
            if (w := s.get(ZgodaStala, n)) is not None and w.kto == kto and w.cofnieto is None:
                w.klasy = json.dumps(sorted(set(json.loads(w.klasy or "[]")) - x))
                widoki.append(zgody._widok(w))
    oddane = [ktora_zgoda.opis(x) for x in {x.id: x for x in widoki}.values()]
    moje = {r["id"] for r in rutyny.lista(kto)}
    przed = _stan(kto)[1]
    ruszone = {nr: x for nr, x in z.zadania.items() if wybor is None or str(nr) in zadania}
    for nr, dopisane in ruszone.items():
        if nr not in moje:
            continue
        reszta = przed.get(nr, set()) - dopisane
        rutyny.przywroc_slowa(nr)
        if reszta:
            rutyny.ogranicz_slowa(nr, reszta)
    tamte = {n: x - ruszone[n] for n, x in przed.items() if n in ruszone}
    oddane += _zadania_bez_zgody(Zdarzenie(z.kiedy, z.tekst, zgody=chce, zadania=ruszone), tamte)
    wrocily += oddane
    if wybor is not None and (chce or tematy or ruszone):
        zasada_pytania.omin_przywrocone(kto, z.prosby, z.tekst, z.kiedy, {*chce, *tematy}, ruszone)
    z.zgody -= chce
    z.tematy = {n: y for n, x in z.tematy.items() if (y := x - tematy.get(n, set()))}
    z.zadania = {n: x for n, x in z.zadania.items() if n not in ruszone}


def _klucz_slow(kto: str) -> str:
    return f"zgody_przywrocone:{_skrot(kto)}"


def bez_odwolanych(kto: str, teksty: Iterable[str]) -> list[str]:
    """Słowa osoby od najnowszych, bez „zawsze pytaj”, które ona sama potem odwołała: po powrocie do dawnych zgód stare
    zdanie z tego samego wątku nie może ich blokować."""
    teksty = list(teksty)
    with sesja() as s:
        powroty = set(_czytaj(s, _klucz_slow(kto)) or ())
    if not powroty:
        return teksty
    wynik, odwolane = [], 0
    for t in teksty:
        if _skrot(t) in powroty:
            odwolane += 1
        elif odwolane and (z := zgody.rozpoznaj(wlasne_slowa.wlasne(t))) is not None and z.intencja == zgody.COFNIJ:
            odwolane -= 1
            continue
        wynik.append(t)
    return wynik


# --- wiadomość osoby --------------------------------------------------------------------------------------------------
JAK_WYBRAC = (
    "Zapytaj osobę jednym zdaniem, które mają wrócić, i wymień je z nazwy. Gdy z rozmowy widzisz to na pewno, przywróć "
    "tylko te: zgoda_cofnij z przywroc=true i ich numerami w numery albo zadania. Do tego czasu o nie pytasz"
)


def z_prosby(p: Praca, kto: str, tekst: str, prosba: str) -> str:
    """Oddaje to, co osoba nazwała. Gdy czegoś nie rozpoznaje, nic ponad to nie wraca, a model dostaje listę."""
    if not (zmiany := historia(kto)):
        return opisz(None)
    slowa = zgoda_czesc.zdania_prosby(_zdania(tekst), prosba)
    rzeczy = zgoda_czesc.cofniete(zmiany[0])
    w = zgoda_czesc.wybierz(slowa, rzeczy)
    if w.wszystko:
        if zmiany[0].dawniejsze and datetime.now(UTC) - zmiany[0].kiedy > _NIEDAWNO:
            return f"nic jeszcze nie wróciło. Wcześniej cofnięte: {zgoda_czesc.lista(rzeczy) or 'żadne'}. {JAK_WYBRAC}."
        return opisz(przywroc(p, kto, tekst))
    if (w.nieznane or not w.rzeczy) and len(zmiany) > 1:  # nazwane mogło zniknąć wcześniejszą zmianą
        wszystkie = zgoda_czesc.cofniete(_razem(zmiany))
        if (y := zgoda_czesc.wybierz(slowa, wszystkie)).rzeczy and len(y.nieznane) <= len(w.nieznane):
            rzeczy, w = wszystkie, y
    t = opisz(przywroc(p, kto, tekst, wybor=w)) if w.rzeczy else ""
    zostaly = [x for x in rzeczy if x not in w.rzeczy]
    if w.nieznane or not w.rzeczy:
        co = ", ".join(f"„{x}”" for x in w.nieznane) or "tego, co nazwała osoba"
        t += (
            f"{' ' if t else 'nic jeszcze nie wróciło. '}Wśród cofniętych zgód nie widać na pewno: {co}. Cofnięte, o które "
            f"dalej pytasz: {zgoda_czesc.lista(zostaly) or 'żadne'}. {JAK_WYBRAC}."
        )
    elif zostaly:
        t += f" Dalej cofnięte, więc o nie pytasz: {zgoda_czesc.lista(zostaly)}."
    return t


_NA_KARTE = (
    "\n\n[OpenKamil: osoba wybrała podpowiedź o powrocie do dawnych zgód. Nic jeszcze nie wróciło. Zacznij od "
    "zgoda_cofnij z przywroc=true i tymi słowami w cytat: osoba dostanie kartę z tym, co wróci.]"
)


def z_wiadomosci(p: Praca, kto: str, tekst: str) -> str | None:
    """Dopisek dla modelu, gdy osoba prosi o powrót do cofniętych zgód; None: nie prosi."""
    zdanie = _trafia(_WPROST, tekst)
    z_podpowiedzi = zgoda_z_podpowiedzi.ulozone(p, tekst)
    if not zdanie and _COFNIJ_TO.search(tekst) and odwraca(p, kto, tekst):
        if z_podpowiedzi:
            return _NA_KARTE
        return f"\n\n[OpenKamil: {opisz(przywroc(p, kto, tekst))}]"
    if not zdanie:
        zdanie, z = _trafia(_JAK_BYLO, tekst), ostatnie(kto)
        tu = z is not None and z.rozmowa == rozmowa(p) and datetime.now(UTC) - z.kiedy < _NIEDAWNO
        if not zdanie or not tu:  # „ma być jak było” o czymś innym niż zgody
            return None
    if ostatnie(kto) is None:
        return (
            "\n\n[OpenKamil: osoba chce przywrócić zgody, ale nie ma cofnięcia, które dałoby się odwrócić, więc nic się "
            "nie zmieniło. Powiedz jej to jednym zdaniem i zapytaj, co masz robić bez pytania.]"
        )
    if z_podpowiedzi:
        return _NA_KARTE
    return f"\n\n[OpenKamil: {z_prosby(p, kto, tekst, zdanie)}]"


def dopisek(p: Praca, wszystko: bool) -> str:
    """Zdanie, którym osoba może odwrócić to cofnięcie: model ma je podać razem z listą. Przy cofnięciu jednej nazwanej
    zgody („o maile do Ali pytaj”) byłoby szumem, więc tylko gdy poszło kilka albo osoba kazała pytać o `wszystko`."""
    if not p.droga_powrotu or not (wszystko or len(set(p.cofniete_zgody)) > 1):
        return ""
    return f"\n\n[OpenKamil: na końcu dopisz osobie dosłownie: „{wersja(JAK, p.en)}”]"


def opisz(x: Powrot | None) -> str:
    if x is None:
        return "Nie ma cofnięcia, które dałoby się odwrócić, więc nic się nie zmieniło. Powiedz to osobie."
    if x.karta:
        return x.karta
    t = (
        f"przywrócone na prośbę osoby, od teraz znowu bez pytania: {'; '.join(x.wrocily)}. To już zrobione. Powiedz jej "
        "jednym zdaniem, co wróciło."
        if x.wrocily
        else "przywrócono stan sprzed ostatniego cofnięcia; żadna zgoda przy tym nie wróciła."
    )
    if x.pominiete:
        t += f" Nie wróciło, powiedz też o tym: {'; '.join(x.pominiete)}."
    if x.zdjete:
        t += f" Nie obowiązuje już prośba z tej samej zmiany: {'; '.join(x.zdjete)}."
    if x.zostaly:
        t += (
            f" Inne prośby tej osoby obowiązują dalej, więc o to nadal pytasz: {'; '.join(x.zostaly[:8])}. "
            "Powiedz jej to w tym samym zdaniu."
        )
    if x.wczesniej:
        t += (
            f" Cofnięte wcześniej nie wróciło: {'; '.join(x.wczesniej[:8])}. Powiedz też o tym: wróci, gdy osoba to "
            "nazwie albo jeszcze raz napisze „przywróć zgody”."
        )
    return t


def sprawdz_prosbe(p: Praca, cytat: str) -> bool:
    """Dla modelu: czy w tych słowach osoby naprawdę jest prośba o powrót, a nie zwykłe zdanie. Odpowiedź na pytanie
    „które?” („kawa i okna”) też nią jest, gdy prośba padła w poprzedniej wiadomości."""
    return (
        bool(_trafia(_LUZNO, cytat))
        or odwraca(p, p.zlecajacy, cytat)
        or (len(p.slowa) > 1 and bool(_trafia(_WPROST, p.slowa[1])))
    )


def z_narzedzia(p: Praca, kto: str, zrodlo: str, numery: set[int], zadania: set[int]) -> str:
    """To samo, gdy prośbę zrozumiał model. Numery wskazuje on, ale nie więcej, niż osoba nazwała: gdy program jej słowa
    rozumie, wracają tylko te rzeczy, a gdy ich nie rozumie, nigdy wszystkie naraz."""
    if not (zmiany := historia(kto)):
        return opisz(None)
    prosba = _trafia(_WPROST, zrodlo) or _trafia(_JAK_BYLO, zrodlo) or zrodlo
    if not numery and not zadania:
        return z_prosby(p, kto, zrodlo, prosba)
    rzeczy = zgoda_czesc.cofniete(_razem(zmiany))
    znane = ({x.zgoda for x in rzeczy}, {x.zadanie for x in rzeczy})
    if obce := (numery - znane[0]) | (zadania - znane[1]):
        co = zgoda_czesc.lista(rzeczy) or "żadne"
        raise BladPamieci(f"numery: ostatnio cofnięte to: {co}, a nie {', '.join(map(str, sorted(obce)))}")
    moje = [x for x in rzeczy if x.zgoda in numery or x.zadanie in zadania]
    w = zgoda_czesc.wybierz(zgoda_czesc.zdania_prosby(_zdania(zrodlo), prosba), rzeczy)
    if not w.wszystko:
        ponad = [x for x in moje if x not in w.rzeczy]
        if ponad and w.rzeczy and not w.nieznane:
            raise BladPamieci(f"numery: osoba nie prosiła o: {zgoda_czesc.lista(ponad)}. Podaj tylko te, które nazwała")
        if ponad and len(rzeczy) > 1 and len(moje) == len(rzeczy):
            raise BladPamieci(f"numery: osoba prosi o część, a to wszystkie cofnięte. {JAK_WYBRAC}")
    return opisz(przywroc(p, kto, zrodlo, wybor=zgoda_czesc.Wybor(False, moje)))
