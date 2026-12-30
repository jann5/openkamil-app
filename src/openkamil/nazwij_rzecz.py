"""Płatność i nieodwracalne usunięcie zatwierdza kliknięcie, a samo „tak” nie. W kanale bez przycisków (mail) zatwierdza je
odpowiedź, która wprost nazywa rzecz: „zapłać 120 zł, sklep.pl”, „usuń raport.xlsx”.

Kwotę, odbiorcę i nazwę usuwanej rzeczy zapisuje przy karcie program i to on porównuje z nimi odpowiedź. Model nie ma w tym
udziału. Karta mówi, co odpisać, a dokładnie to zdanie zawsze wystarcza.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import TYPE_CHECKING, Any

from openkamil import wlasne_slowa, zgody
from openkamil.wlasne_slowa import _BEZ, _NIE, _ZAPRZECZENIA, _norm

if TYPE_CHECKING:
    from openkamil.szkice import WidokSzkicu

KLUCZ = "_nazwij"  # w argumentach szkicu; nie trafia do narzędzia
MAX_ODPOWIEDZ = 200  # dłuższa wiadomość to zlecenie albo rozmowa, a nie odpowiedź na kartę
_PLACI = re.compile(
    r"(?:(?:za|o)?plac(?:ic|e)?|kup(?:ic|uje)?|zamow|zarezerwuj|przelej|zatwierdzam|zatwierdz|potwierdzam|tak|pay|buy|order|book|purchase|"
    r"transfer|approve|confirm|yes)(?:cie)?$"
)
_WARUNEK = re.compile(
    r"\b(?:ale|tylko|jeśli|jeżeli|jak|gdy|kiedy|najpierw|dopiero|zanim|może|chyba|but|only|if|unless|when|first|once|after|"
    r"before|except|maybe|stop|cancel|anuluj|czekaj|poczekaj|wait)\b",
    re.I,
)
_OGOLNY = re.compile(  # tak nazywa się każda płatność, więc nie mówi, komu
    r"(?:(?:za|o)?plac|(?:wy)?kup|zakup|zamaw|zamow|(?:za)?rezerw|przele|kwot|laczn|razem|sum|przycisk|stron|sklep|koszyk|"
    r"faktur|rachun|abonament|subskryp|kart|firm|klikn|zloty|pay|buy|purchas|order|book|amount|total|button|page|shop|store|"
    r"cart|invoice|bill|subscri|card|company|checkout)|(?:dla|przez|com|www|https?|the|for|to|na|do)$"
)
_WALUTY = {
    "pln": ("zł", "zl", "pln"),
    "eur": ("€", "eur"),
    "usd": ("$", "usd", "dol"),
    "gbp": ("£", "gbp", "pound"),
    "chf": ("chf",),
    "czk": ("kč", "kc", "czk"),
}


def _waluta(kwota: str) -> str:
    k = kwota.casefold()
    return next((w for w, znaki in _WALUTY.items() if any(z in k for z in znaki)), "")


def _nazwy_platnosci(d: zgody.Dzialanie, a: dict[str, Any]) -> list[str]:
    cel = a.get("cel") if isinstance(a.get("cel"), dict) else {}
    nazwy = []
    if adres := str(cel.get("adres") or ""):
        from urllib.parse import urlsplit

        from openkamil.zrodla import domena

        host = (urlsplit(adres).hostname or "").removeprefix("www.")
        nazwy += [host, domena(adres).split(".")[0]]
    nazwy += [x.removeprefix("mail:") for x in d.odbiorcy]
    opis = re.sub(r"https?://\S+", " ", d.tresc or d.tytul)
    nazwy += [x for x in zgody.wyrazy_rzeczy(opis) if not _OGOLNY.match(_norm(x)) and not any(c.isdigit() for c in x)]
    return list(dict.fromkeys(x for x in nazwy if len(x) > 2))[:12]


def znacznik(d: zgody.Dzialanie | None, a: dict[str, Any], podglad: str) -> dict[str, Any]:
    """Co zapisać przy karcie, żeby odpowiedź słowami dało się porównać z tym, co na niej stoi."""
    if d is None or not zgody.tylko_klikniecie(d):
        return {}
    k = d.skutek
    if d.rodzaj == zgody.PLATNOSC or (k is not None and zgody.R_PLATNOSC in k.ryzyko):
        from openkamil.przegladarka import zakup

        cel = a.get("cel") if isinstance(a.get("cel"), dict) else {}
        kwoty = [str(cel["razem"])] if cel.get("razem") else zakup.kwoty(podglad)[:6]
        return {KLUCZ: {"placi": True, "kwoty": kwoty, "nazwy": _nazwy_platnosci(d, a)}}
    rzecz = [[x for x in g if x] for g in k.rzecz] if k is not None else []
    rzecz = [g for g in rzecz if g] or [[(d.tytul or d.tresc)[:120]]]
    return {KLUCZ: {"usuwa": True, "rzecz": rzecz, "czyny": list(k.czyny) if k is not None else []}}


def _znak(sz: WidokSzkicu) -> dict[str, Any] | None:
    x = sz.argumenty.get(KLUCZ)
    if isinstance(x, dict):
        return x
    # Karta sprzed tej wersji: przycisk na stronie ma zapisane, że płaci albo usuwa na stałe.
    cel = sz.argumenty.get("cel")
    rodzaj = cel.get("skutek") if isinstance(cel, dict) else None
    if rodzaj not in zgody.ZAWSZE_PYTAJ:
        return None
    co = str(sz.argumenty.get("co") or "")
    d = zgody.Dzialanie(sz.kto, rodzaj, (), co, tytul=sz.tytul)
    return znacznik(d, sz.argumenty, sz.podglad).get(KLUCZ)


def _wzor(x: dict[str, Any], en: bool) -> str:
    if x.get("placi"):
        nazwa, kwoty = next(iter(x.get("nazwy") or []), ""), x.get("kwoty") or []
        czyn = "pay" if en else "zapłać"
        return ", ".join(t for t in (f"{czyn} {kwoty[0]}", nazwa) if t) if kwoty else f"{czyn} {nazwa}".strip()
    return f"{'delete' if en else 'usuń'} {', '.join(str(g[0]) for g in x.get('rzecz') or [] if g)}"[:150].strip()


def wzor(sz: WidokSzkicu, en: bool) -> str:
    """Zdanie, którym da się zatwierdzić tę kartę w kanale bez przycisków. Pusto: zwykła karta, wystarczy jedno słowo."""
    x = _znak(sz)
    return _wzor(x, en) if x is not None else ""


def _gole(tekst: str) -> str:
    return " ".join(re.sub(r"[\"'„”“.!]+(?=\s|$)|(?:^|(?<=\s))[\"'„”“]+", " ", tekst).casefold().split())


def _ta_kwota(slowa: str, kwoty: Collection[str]) -> bool:
    """W odpowiedzi stoi kwota z karty i żadna inna. Bez waluty też wystarcza, inna waluta już nie."""
    from openkamil.przegladarka import zakup

    if not kwoty:
        return not re.search(r"\d", slowa)  # karta nie zna kwoty, więc nie ma z czym jej porównać
    pierwsza = zakup.wartosc(kwoty[0])  # przy kilku kwotach ta, którą podpowiada karta
    znane = {(zakup.wartosc(k), _waluta(k)) for k in kwoty}
    napisane = {(zakup.wartosc(k), _waluta(k)) for k in zakup.kwoty(slowa)}
    napisane |= {(zakup.wartosc(m), "") for m in re.findall(r"(?<![\w.,])\d[\d\s.,]*", zakup.bez_kwot(slowa))}
    return pierwsza in {ile for ile, _ in napisane} and all(
        any(ile == w and (not waluta or not wal or waluta == wal) for w, wal in znane) for ile, waluta in napisane
    )


def nazwana(sz: WidokSzkicu, tekst: str) -> bool:
    """Czy ta odpowiedź sama nazywa to, co jest na karcie: przy płatności kwotę i komu, przy usuwaniu co."""
    x = _znak(sz)
    # Zdanie przepisane z karty razem z cudzysłowem to dalej słowa tej osoby.
    calosc = re.fullmatch(r"\s*[„“\"']([^„“”\"\n]+)[”“\"']\s*[.!]?\s*", tekst)
    slowa = wlasne_slowa.wlasne(calosc[1] if calosc else tekst).strip()
    if x is None or not slowa or len(slowa) > MAX_ODPOWIEDZ or "?" in slowa:
        return False
    if _gole(slowa) in {_gole(_wzor(x, en)) for en in (False, True)}:
        return True
    w = [_norm(y) for y in re.findall(r"[\w'’]+", slowa)]
    if set(w) & (_ZAPRZECZENIA | _NIE | _BEZ) or _WARUNEK.search(slowa):
        return False
    if not x.get("placi"):
        rzecz = tuple(tuple(str(n) for n in g) for g in x.get("rzecz") or [])
        k = zgody.Skutek(frozenset({zgody.R_USUWANIE}), rzecz, czyny=tuple(x.get("czyny") or ()))
        return zgody.zlecone(k, (slowa,)) is not None
    nazwy = [n for n in x.get("nazwy") or [] if zgody.nazwane_w([(n,)], slowa)]
    return any(_PLACI.match(y) for y in w) and _ta_kwota(slowa, x.get("kwoty") or []) and bool(nazwy)


__all__ = ["KLUCZ", "nazwana", "wzor", "znacznik"]
