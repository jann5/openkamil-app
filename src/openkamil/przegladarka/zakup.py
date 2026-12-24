"""Co i za ile: odczyt podsumowania zakupu z tekstu strony i zdania o tym na karcie zgody.

Czytamy tylko to, co widać na stronie. Gdy łącznej kwoty nie widać, karta mówi to wprost i niczego nie liczy sama.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz

_WALUTA = r"(?:zł|zl|pln|eur|euro|usd|gbp|chf|czk|kč|sek|nok|dkk|huf|uah|грн|руб)(?!\w)|[€$£¥₴₽]"
KWOTA = re.compile(rf"\d[\d\s.,]*\s?-?\s?(?:{_WALUTA})|(?<!\w)(?:{_WALUTA})\s?\d", re.I)
_LICZBA = r"\d+(?:[ \u00a0\u202f.,]\d{3})*(?:[.,]\d{1,2})?(?!\d)"
# Cała kwota razem z walutą i okresem („29 zł/mies.”, „$12.00 per month”). Waluta z przodu: „$22.00”, „USD 22.00”.
_CALA = re.compile(
    rf"(?:(?<![\w.,]){_LICZBA}\s?(?:{_WALUTA})|(?:[A-Z]{{0,2}}[€$£¥₴₽]|(?<!\w)(?:PLN|EUR|USD|GBP|CHF|CZK|SEK|NOK|DKK))\s?"
    rf"{_LICZBA})(?:\s?(?:/|per|za|na)\s?(?:mies\w*\.?|month|mo\b|rok\w*|year|yr\b|tydzień|week|dzień|day|user|os\w*\.?))?",
    re.I,
)
_RAZEM_MOCNE = re.compile(
    r"do zapłaty|do zaplaty|kwota całkowita|suma całkowita|łączna kwota|łącznie z dostawą|razem z dostawą|"
    r"(kwota|wartość|suma|koszt) (zamówienia|zakupu|rezerwacji)|grand total|order total|total (to pay|due|amount|price|cost)|"
    r"amount due|you(['’]ll)? pay|(due|pay) (today|now)|zahlbetrag|gesamtbetrag|total a pagar|total à payer|totale ordine",
    re.I,
)
_RAZEM = re.compile(
    r"(?<!\w)(razem|łącznie|lacznie|suma|ogółem|w sumie|total|gesamt(summe)?|insgesamt|totale|totaal|celkem|spolu|totalt|"
    r"i alt|yhteensä|разом|всього|итого)(?!\w)",
    re.I,
)
_CZESCIOWE = re.compile(
    r"sub-?\s?total|zwischensumme|sous-?total|suma częściowa|wartość (produktów|koszyka)|razem produkty|produkty razem|"
    r"items? total|merchandise|(przed|bez) (dostaw|wysyłk)|before (shipping|tax)|netto|oszczędz|zaoszczędz|sav(e|ings)|rabat|"
    r"zniżk|discount|punkt|points",
    re.I,
)
DOSTAWA = re.compile(
    r"dostaw|wysyłk|wysylk|przesyłk|przesylk|kurier|paczkomat|shipping|delivery|postage|versand|lieferung|livraison|envío|"
    r"envio|spedizione|verzending|doprav|доставк",
    re.I,
)
_DARMOWA = re.compile(r"(?<!\w)(gratis|bezpłatn\w*|darmow\w*|za darmo|free|kostenlos|gratuit\w*|zdarma)(?!\w)", re.I)
_PROG = re.compile(r"(?<!\w)(od|powyżej|przy zakupach|over|above|orders? (over|of)|ab|dès)\s+\D{0,12}\d", re.I)
_POCZATEK = re.compile(
    r"podsumowanie|twoje zam[oó]wienie|zawartość|koszyk|(order|purchase|booking) (summary|details|review)|summary|your "
    r"(order|cart|basket|bag)|shopping (cart|basket|bag)|warenkorb|panier|carrito|carrello",
    re.I,
)
MAX_POZYCJI = 8


@dataclass(frozen=True)
class Zakup:
    razem: str = ""  # łączna kwota tak, jak ją pokazuje strona
    dostawa: str = ""  # kwota; „0”: strona mówi, że dostawa nic nie kosztuje; pusto: nie widać
    o_dostawie: bool = False  # strona w ogóle wspomina o dostawie
    pozycje: tuple[str, ...] = ()
    kwoty: tuple[str, ...] = ()  # gdy łącznej nie widać: kwoty przy przycisku


def kwoty(tekst: str) -> list[str]:
    return list(dict.fromkeys(" ".join(m.group().split()) for m in _CALA.finditer(tekst or "")))


def bez_kwot(tekst: str) -> str:
    return _CALA.sub(" ", tekst or "")


def zerowa(kwota: str) -> bool:
    return not re.search(r"[1-9]", kwota or "")


def wartosc(kwota: str) -> str:
    """Sama liczba, do porównania: „76,00 zł”, „76 zł” i „76.00 PLN” to ta sama kwota."""
    m = re.search(_LICZBA, kwota or "")
    if m is None:
        return ""
    calosc, grosze = re.fullmatch(r"(.*?)(?:[.,](\d{1,2}))?", m.group()).groups()
    return f"{re.sub(r'[^0-9]', '', calosc).lstrip('0') or '0'}.{(grosze or '').ljust(2, '0')}"


def podsumowanie(tekst: str) -> Zakup:
    """Pozycje, dostawa i suma z podsumowania zamówienia. Etykieta i kwota bywają w osobnych wierszach."""
    wiersze: list[tuple[str, str]] = []  # (etykieta, kwota)
    for surowy in (tekst or "").splitlines():
        w = " ".join(surowy.split())
        if not w:
            continue
        if _DARMOWA.fullmatch(w) and wiersze and not wiersze[-1][1] and DOSTAWA.search(wiersze[-1][0]):
            wiersze[-1] = (wiersze[-1][0], "0")  # „Dostawa” i „gratis” w osobnych wierszach
            continue
        znalezione = kwoty(w)
        reszta = " ".join(_CALA.sub(" ", w).split()).strip(" :·•|-–")
        if znalezione and not re.search(r"[^\W\d_]", reszta) and wiersze and not wiersze[-1][1]:
            wiersze[-1] = (wiersze[-1][0], znalezione[-1])
        else:
            wiersze.append((w if not znalezione else reszta, znalezione[-1] if znalezione else ""))
    sumy = [i for i, (e, k) in enumerate(wiersze) if k and not zerowa(k) and not _CZESCIOWE.search(e)]
    mocne = [i for i in sumy if _RAZEM_MOCNE.search(wiersze[i][0])]
    slabe = [i for i in sumy if _RAZEM.search(wiersze[i][0])]
    suma = (mocne or slabe or [-1])[-1]
    o_dostawie = [
        i for i, (e, k) in enumerate(wiersze) if DOSTAWA.search(e) and i != suma and not _PROG.search(f"{e} {k}")
    ]
    koszty = [i for i in o_dostawie if len(wiersze[i][0]) <= 80 and (wiersze[i][1] or _DARMOWA.search(wiersze[i][0]))]
    dostawa = ([i for i in koszty if i < suma] or koszty or [-1])[-1]
    koszt = "" if dostawa < 0 else wiersze[dostawa][1] or "0"
    if suma < 0:
        return Zakup(dostawa=koszt, o_dostawie=bool(o_dostawie))
    od = max((i for i in range(suma) if not wiersze[i][1] and _POCZATEK.search(wiersze[i][0])), default=-1)
    rzeczy = [
        f"{e[:90]}: {k}"
        for i, (e, k) in enumerate(wiersze[od + 1 : suma], start=od + 1)
        if k and e and not any(r.search(e) for r in (DOSTAWA, _CZESCIOWE, _RAZEM))
    ]
    return Zakup(
        razem=wiersze[suma][1],
        dostawa="0" if zerowa(koszt) and koszt else koszt,
        o_dostawie=bool(o_dostawie),
        pozycje=tuple(dict.fromkeys(rzeczy)) if od >= 0 else (),
    )


def odczytaj(nazwa: str, okienko: str = "", strona: str = "", okolica: str = "") -> Zakup:
    """Kwota z najbliższego miejsca: przycisk („Zapłać 76 zł”), okienko, podsumowanie na stronie, blok wokół przycisku."""
    w_oknie, na_stronie = podsumowanie(okienko), podsumowanie(strona)
    z = w_oknie if w_oknie.razem else na_stronie
    if z.razem and len(z.pozycje) > MAX_POZYCJI:
        z = Zakup(z.razem, z.dostawa, z.o_dostawie, z.pozycje[:MAX_POZYCJI])
    if na_przycisku := [k for k in kwoty(nazwa) if not zerowa(k)]:
        return Zakup(na_przycisku[-1], z.dostawa, z.o_dostawie, z.pozycje)
    if z.razem:
        return z
    blisko = [k for k in kwoty(okienko) or kwoty(okolica) if not zerowa(k)]
    return Zakup(dostawa=z.dostawa, o_dostawie=z.o_dostawie, kwoty=tuple(blisko[:4]))


def widoczne(z: Zakup) -> list[str]:
    """Wszystkie kwoty, które człowiek zobaczy na karcie."""
    return [k for k in (z.razem, z.dostawa, *z.kwoty, *(x for p in z.pozycje for x in kwoty(p))) if k]


def na_karcie(z: Zakup, *, program: bool = False) -> Dwujezyczny:
    """Zdania na kartę: co jest w zamówieniu, dostawa i ile razem. `program`: kwoty z okna programu, a nie ze strony."""
    czesci: list[str] = []
    if z.pozycje:
        czesci.append(dwa("W zamówieniu:"))
        czesci += [f"• {x}" for x in z.pozycje]
    if z.dostawa == "0":
        czesci.append(dwa("Dostawa: bezpłatna"))
    elif z.dostawa:
        czesci.append(dwa("Dostawa: {}", z.dostawa))
    elif z.o_dostawie and z.razem and not program:
        czesci.append(dwa("Kosztu dostawy strona nie podaje osobno."))
    if z.razem:
        czesci.append(dwa("Razem do zapłaty: {}", z.razem))
    else:
        czesci.append(
            dwa("Łącznej kwoty nie widać w oknie programu.") if program else dwa("Łącznej kwoty nie widać na stronie.")
        )
        if z.kwoty:
            czesci.append(dwa("Kwoty przy przycisku: {}", ", ".join(z.kwoty)))
    return polacz(*czesci, sep="\n")


def na_stale() -> Dwujezyczny:
    """Zdanie na kartę usunięcia, zamknięcia konta i każdej innej rzeczy, której nie da się odwrócić."""
    return dwa("To na stałe: Kamil nie będzie mógł tego cofnąć.")
