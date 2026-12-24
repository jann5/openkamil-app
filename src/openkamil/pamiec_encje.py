"""Encje w pamięci firmy: osoby, klienci, kontrahenci, projekty, dokumenty i powiązania między nimi.

Encja łączy fakty z różnych wątków: pytanie „co z klientem X?” zbiera fakty encji X i encji z nią powiązanych
(projekty klienta, osoby, które go prowadzą). Nazwa rozpoznaje się w odmianie i w innych zapisach („z Hurtowni Demo”,
„Hurt. Demo”, alias „HD”).

Prywatność jak przy faktach: encja zapisana z faktu prywatnego jest prywatna tej osoby, a fakty przy encji zawsze
filtruje zakres osoby, która pyta. Wspólna encja nie odsłania cudzych prywatnych faktów.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.exc import DBAPIError

from openkamil import pamiec_tekst
from openkamil.db import sesja
from openkamil.db.modele import Encja, Fakt, FaktEncja, Powiazanie
from openkamil.pamiec import (
    AKTUALNY,
    ENCJE_FIRMY,
    BladPamieci,
    Gdzie,
    WidokFaktu,
    _sprawdz_tekst,
    _widoczne,
    _widoczne_fakty,
    _widok,
    zakres_zapisu,
)

log = logging.getLogger(__name__)

RODZAJE_ENCJI = ("osoba", "klient", "kontrahent", "projekt", "dokument", "firma", "inne")
PODOBNA = 0.8  # od tej wartości dwie nazwy to ta sama encja
MAX_ALIASOW = 12
MAX_ENCJI = 2000
_NAZWA_ENCJI = re.compile(r"^\w[\w .,&'’()/+-]{1,159}$")


@dataclass(frozen=True)
class WidokEncji:
    id: int
    rodzaj: str
    nazwa: str
    aliasy: tuple[str, ...]
    opis: str
    zakres: str

    def linia(self) -> str:
        inne = f" (też: {', '.join(self.aliasy)})" if self.aliasy else ""
        opis = f": {self.opis}" if self.opis else ""
        return f"{self.nazwa} [{self.rodzaj}]{inne}{opis}"


def _we(e: Encja) -> WidokEncji:
    return WidokEncji(e.id, e.rodzaj, e.nazwa, tuple(_aliasy(e)), e.opis or "", e.zakres)


def _aliasy(e: Encja) -> list[str]:
    try:
        a = json.loads(e.aliasy or "[]")
    except ValueError:
        return []
    return [str(x) for x in a if isinstance(x, str)]


def _teraz() -> datetime:
    return datetime.now(UTC)


def _widoczne_encje(s, g: Gdzie) -> list[Encja]:  # noqa: ANN001
    return list(s.scalars(select(Encja).where(_widoczne(Encja, g), Encja.stan == "aktualna").order_by(Encja.id)))


def _podobienstwo(e: Encja, nazwa: str) -> float:
    return max(pamiec_tekst.podobienstwo_nazw(nazwa, n) for n in [e.nazwa, *_aliasy(e)])


def _najlepsza(kandydaci: Iterable[Encja], nazwa: str, prog: float = PODOBNA) -> Encja | None:
    wynik = max(((_podobienstwo(e, nazwa), e) for e in kandydaci), key=lambda p: p[0], default=(0.0, None))
    return wynik[1] if wynik[0] >= prog else None


def _rozbierz(opis: str) -> tuple[str, str]:
    """„klient: Hurtownia Demo” → ("klient", "Hurtownia Demo"); samo „Hurtownia Demo” → ("inne", …)."""
    rodzaj, _, nazwa = opis.partition(":")
    if nazwa and pamiec_tekst.bez_ogonkow(rodzaj.strip()) in RODZAJE_ENCJI:
        return pamiec_tekst.bez_ogonkow(rodzaj.strip()), nazwa.strip()
    return "inne", opis.strip()


def _sprawdz_nazwe(nazwa: str) -> str:
    n = " ".join((nazwa or "").split())
    if not _NAZWA_ENCJI.match(n):
        raise BladPamieci(f"„{nazwa}” nie wygląda na nazwę (2–160 znaków, litery, cyfry, spacje)")
    return _sprawdz_tekst(n, 160, "nazwa")


def _utworz_lub_znajdz(s, g: Gdzie, rodzaj: str, nazwa: str, zakres: str) -> Encja:  # noqa: ANN001
    nazwa = _sprawdz_nazwe(nazwa)
    widoczne = _widoczne_encje(s, g)
    e = _najlepsza(widoczne, nazwa)
    if e is not None:
        if e.rodzaj == "inne" and rodzaj != "inne":
            e.rodzaj, e.zmieniono = rodzaj, _teraz()
        return e
    if len(widoczne) >= MAX_ENCJI:
        raise BladPamieci(f"pamięć ma już {MAX_ENCJI} encji; połącz podobne")
    e = Encja(
        zakres="osoba" if zakres in ("osoba", "ograniczony") else "zespol",
        klucz=g.klucz("osoba" if zakres in ("osoba", "ograniczony") else "zespol"),
        rodzaj=rodzaj,
        nazwa=nazwa,
        aliasy="[]",
        opis="",
        stan="aktualna",
        autor=g.autor,
        utworzono=_teraz(),
        zmieniono=_teraz(),
    )
    s.add(e)
    s.flush()
    return e


def polacz_fakt(s, g: Gdzie, f: Fakt, encje: Iterable[str]) -> tuple[str, ...]:  # noqa: ANN001
    """Łączy fakt z encjami podanymi wprost i ze znanymi encjami, które padają w jego treści. Zwraca nazwy encji."""
    try:
        polaczone: dict[int, Encja] = {}
        for opis in encje or ():
            if opis and opis.strip():
                rodzaj, nazwa = _rozbierz(opis)
                e = _utworz_lub_znajdz(s, g, rodzaj, nazwa, f.zakres)
                polaczone[e.id] = e
        rdz = pamiec_tekst.rdzenie(f.tekst, ze_stop=True)
        for e in _widoczne_encje(s, g):
            if e.id not in polaczone and any(pamiec_tekst.zawiera_nazwe(rdz, n) for n in [e.nazwa, *_aliasy(e)]):
                polaczone[e.id] = e
        jest = set(s.scalars(select(FaktEncja.encja).where(FaktEncja.fakt == f.id)))
        for eid in polaczone:
            if eid not in jest:
                s.add(FaktEncja(fakt=f.id, encja=eid))
        return tuple(e.nazwa for e in polaczone.values())
    except DBAPIError:
        log.warning("encje niedostępne (brak migracji?)")
        return ()


# --- zapis i odczyt encji -------------------------------------------------------------------------------------------
def zapisz_encje(
    g: Gdzie,
    rodzaj: str,
    nazwa: str,
    *,
    aliasy: Iterable[str] = (),
    opis: str = "",
    zakres: str = "zespol",
    slowa: Iterable[str] = (),
) -> WidokEncji:
    """Nowa encja albo uzupełnienie istniejącej (ta sama nazwa w innej odmianie albo zapisie): dopisuje aliasy i opis."""
    rodzaj = pamiec_tekst.bez_ogonkow(rodzaj or "inne")
    if rodzaj not in RODZAJE_ENCJI:
        raise BladPamieci(f"rodzaj encji to jeden z: {', '.join(RODZAJE_ENCJI)}")
    zakres, _ = zakres_zapisu(g, zakres if zakres in ("osoba", "zespol") else "zespol", slowa)
    opis = _sprawdz_tekst(opis, 500, "opis") if (opis or "").strip() else ""
    nowe = [_sprawdz_nazwe(a) for a in aliasy if a and a.strip()]
    with sesja() as s:
        e = _utworz_lub_znajdz(s, g, rodzaj, nazwa, zakres)
        stare = _aliasy(e)
        for a in nowe:
            if pamiec_tekst.normalny(a) not in {pamiec_tekst.normalny(x) for x in [e.nazwa, *stare]}:
                stare.append(a)
        e.aliasy = json.dumps(stare[:MAX_ALIASOW], ensure_ascii=False)
        if opis and not (
            e.zakres == "zespol" and zakres != "zespol"
        ):  # opis z rozmowy prywatnej i zamkniętej zostaje w niej
            e.opis = opis
        e.zmieniono = _teraz()
        s.flush()
        return _we(e)


def encje(g: Gdzie, rodzaj: str | None = None) -> list[WidokEncji]:
    try:
        with sesja() as s:
            return [_we(e) for e in _widoczne_encje(s, g) if rodzaj is None or e.rodzaj == rodzaj]
    except DBAPIError:
        log.warning("encje niedostępne (brak migracji?)")
        return []


def znajdz_encje(g: Gdzie, nazwa: str, prog: float = 0.5) -> WidokEncji | None:
    """Najlepiej pasująca encja („hurtowni demo”, „Hurt. Demo”); None, gdy nic nie jest dość podobne."""
    with sesja() as s:
        e = _najlepsza(_widoczne_encje(s, g), nazwa, prog)
        return _we(e) if e else None


def _znajdz_wymagana(s, g: Gdzie, nazwa: str) -> Encja:  # noqa: ANN001
    e = _najlepsza(_widoczne_encje(s, g), nazwa, 0.5)
    if e is None:
        raise BladPamieci(f"nie znam „{nazwa}”. Zapisz najpierw tę osobę, klienta albo projekt (pamiec_encja)")
    return e


def powiaz(g: Gdzie, a: str, b: str, rodzaj: str = "dotyczy", *, slowa: Iterable[str] = ()) -> str:
    """Powiązanie dwóch encji („Ola prowadzi Hurtownię Demo”, „Wdrożenie CRM dotyczy Hurtowni Demo”). Między encjami
    zespołu widzi je zespół, więc obowiązuje ten sam warunek co przy fakcie (`zakres_zapisu`)."""
    rodzaj = " ".join((rodzaj or "dotyczy").split())[:40] or "dotyczy"
    with sesja() as s:
        ea, eb = _znajdz_wymagana(s, g, a), _znajdz_wymagana(s, g, b)
        if ea.id == eb.id:
            raise BladPamieci("encja nie może być powiązana sama ze sobą")
        jest = s.scalars(
            select(Powiazanie).where(
                or_(
                    (Powiazanie.encja_a == ea.id) & (Powiazanie.encja_b == eb.id),
                    (Powiazanie.encja_a == eb.id) & (Powiazanie.encja_b == ea.id),
                ),
                Powiazanie.rodzaj == rodzaj,
            )
        ).first()
        wspolne = ea.zakres == "zespol" and eb.zakres == "zespol"
        o_firmie = ea.rodzaj in ENCJE_FIRMY or eb.rodzaj in ENCJE_FIRMY
        if jest is None and wspolne and zakres_zapisu(g, "zespol", slowa, o_firmie=o_firmie)[0] != "zespol":
            return (
                f"„{ea.nazwa} — {rodzaj} — {eb.nazwa}” nie zapisane, bo widziałby to cały zespół, a rozmowa jest prywatna "
                "albo zamknięta. Gdy ma to zostać dla tych, którzy ją czytają, zapisz zdanie przez pamiec_zapisz"
            )
        if jest is None:
            s.add(Powiazanie(encja_a=ea.id, encja_b=eb.id, rodzaj=rodzaj, autor=g.autor, utworzono=_teraz()))
        return f"{ea.nazwa} — {rodzaj} — {eb.nazwa}"


def zapomnij_encje(g: Gdzie, nazwa: str) -> str:
    """Encja znika z list i podpowiedzi; fakty zostają (każdy da się osobno zapomnieć)."""
    with sesja() as s:
        e = _znajdz_wymagana(s, g, nazwa)
        e.stan, e.zmieniono = "zapomniana", _teraz()
        return f"zapomniano „{e.nazwa}”"


def _sasiedzi(s, g: Gdzie, e: Encja) -> list[tuple[str, Encja]]:  # noqa: ANN001
    widoczne = {x.id: x for x in _widoczne_encje(s, g)}
    wynik = []
    for p in s.scalars(select(Powiazanie).where(or_(Powiazanie.encja_a == e.id, Powiazanie.encja_b == e.id))):
        inna = p.encja_b if p.encja_a == e.id else p.encja_a
        if inna in widoczne:
            wynik.append((p.rodzaj, widoczne[inna]))
    return wynik


def _fakty_encji(s, g: Gdzie, ids: Iterable[int]) -> list[tuple[int, WidokFaktu]]:  # noqa: ANN001
    ids = list(ids)
    if not ids:
        return []
    q = (
        select(FaktEncja.encja, Fakt)
        .join(Fakt, Fakt.id == FaktEncja.fakt)
        .where(FaktEncja.encja.in_(ids), _widoczne_fakty(g), Fakt.stan == AKTUALNY)
        .order_by(Fakt.zmieniono.desc(), Fakt.id.desc())
    )
    return [(eid, _widok(f)) for eid, f in s.execute(q)]


def fakty_encji_z_tekstu(g: Gdzie, tekst: str) -> set[int]:
    """Numery faktów encji, które padają w tekście (np. w zapytaniu albo w treści zlecenia)."""
    try:
        with sesja() as s:
            rdz = pamiec_tekst.rdzenie(tekst, ze_stop=True)
            ids = [
                e.id
                for e in _widoczne_encje(s, g)
                if any(pamiec_tekst.zawiera_nazwe(rdz, n) for n in [e.nazwa, *_aliasy(e)])
            ]
            return {f.id for _, f in _fakty_encji(s, g, ids)}
    except DBAPIError:
        return set()


@dataclass(frozen=True)
class OEncji:
    """Wszystko, co wiadomo o encji: jej fakty, ustalenia i fakty encji powiązanych (z różnych wątków)."""

    encja: WidokEncji
    powiazane: tuple[tuple[str, WidokEncji], ...]
    fakty: tuple[WidokFaktu, ...]
    przez_powiazane: tuple[tuple[str, WidokFaktu], ...]  # (nazwa powiązanej encji, fakt)

    def tekst(self) -> str:
        linie = [self.encja.linia()]
        if self.powiazane:
            linie.append("Powiązane: " + "; ".join(f"{r}: {e.nazwa} [{e.rodzaj}]" for r, e in self.powiazane))
        ustalenia = [f for f in self.fakty if f.rodzaj == "ustalenie"]
        inne = [f for f in self.fakty if f.rodzaj != "ustalenie"]
        if inne:
            linie += ["Fakty:", *(f"- {f.linia()}" for f in inne)]
        if ustalenia:
            linie += ["Ustalenia:", *(f"- {f.linia()}" for f in ustalenia)]
        if self.przez_powiazane:
            linie += ["Przez powiązania:", *(f"- {n}: {f.linia()}" for n, f in self.przez_powiazane)]
        if len(linie) == 1:
            linie.append("Brak zapisanych faktów.")
        return "\n".join(linie)


def o_encji(g: Gdzie, nazwa: str) -> OEncji:
    with sesja() as s:
        e = _znajdz_wymagana(s, g, nazwa)
        sasiedzi = _sasiedzi(s, g, e)
        wlasne = [f for _, f in _fakty_encji(s, g, [e.id])]
        widziane = {f.id for f in wlasne}
        nazwy = {x.id: x.nazwa for _, x in sasiedzi}
        przez = []
        for eid, f in _fakty_encji(s, g, nazwy):
            if f.id not in widziane:
                widziane.add(f.id)
                przez.append((nazwy[eid], f))
        return OEncji(_we(e), tuple((r, _we(x)) for r, x in sasiedzi), tuple(wlasne), tuple(przez))
