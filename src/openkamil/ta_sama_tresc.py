"""Czy to, co ma wyjść do ludzi, to dalej wiadomość podana przez osobę (`ten_sam`).

Bez karty wolno tylko to, co nie zmienia treści:

- zwrot na początku i imię przy nim, pożegnanie i podpis na końcu: dodane, zmienione albo pominięte,
- to, co wypełnia miejsce na dane ({imię}, [firma], „jest N osób”), i końcówka słowa tuż przy nim („242 osoby”),
- wygląd: wielkość liter, znaki przestankowe, polskie znaki, nowe linie, HTML.

Każde inne słowo dodane, usunięte albo zamienione to inna treść. Dlatego nie ma tu spisu słów, które zmieniają sens: są
tylko zwroty grzecznościowe. Zwrot, którego tu nie ma, kończy się jedną kartą, a zatwierdzona treść jest odtąd wzorem."""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

# {imię}, [firma], „jest N osób”: miejsce na dane
POLE = re.compile(
    r"\{[^{}]*\}|\[[^\[\]]*\]|<(?!https?:|mailto:|[@#!/])[^<>@]*>|%\w+%|_{3,}|(?<!\w)(?:…|\.{3})|\b[NX]+\b"
)
SLOWO = re.compile(r"https?://[^\s<>|]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|www\.[^\s<>|]+|\w+(?:[.,:]\d+)*|[%€$£]", re.I)
_POLE_W_WYSYLANYM = re.compile(r"\{[^{}]*\}|%\w+%")  # seria maili: {Imię} wypełni się przy każdej osobie
_POMIJANE = re.compile(r"<(style|script|head|title)\b.*?</\1\s*>|<!--.*?-->", re.I | re.S)
_ZNACZNIK = re.compile(
    r"</?(p|br|div|tr|li|h[1-6]|table|ul|ol|hr|blockquote|html|body|tbody|thead|section|header|footer"
    r"|span|b|i|u|s|strong|em|a|td|th|img|font|center|small|sup|sub|meta|link|!doctype)\b[^<>]*>",
    re.I,
)
_W_LINII = {"span", "b", "i", "u", "s", "strong", "em", "a", "font", "small", "sup", "sub"}
_ADRES_W_ZNACZNIKU = re.compile(r"\b(?:href|src|action)\s*=\s*[\"']?\s*(?:mailto:)?((?:https?:|www\.|[^\s\"'>]+@)[^\s\"'>]*)", re.I)  # fmt: skip
_LINK_SLACKA = re.compile(r"<(https?://[^|>\s]+)(?:\|[^>]*)?>")

MAX_ZWROT, MAX_PODPIS, MAX_POLE = 6, 12, 8  # tyle słów mieści imię przy zwrocie, pożegnanie z podpisem i jedno pole


def _bez_ogonkow(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.casefold()).replace("ł", "l")
    return "".join(z for z in t if not unicodedata.combining(z))


def _zbior(t: str) -> frozenset[str]:
    return frozenset(_bez_ogonkow(t).split())


_POWITANIA = tuple(
    tuple(_bez_ogonkow(x).split())
    for x in (
        "dzień dobry|dobry dzień|dobry wieczór|witam serdecznie|witam|witamy|witaj|witajcie|cześć|hej|hejka|serwus|hello"
        "|hi there|hi|hey|good morning|good afternoon|good evening|guten tag|hallo|bonjour|hola|добрий день|вітаю"
        "|здравствуйте|привіт|привет"
    ).split("|")
)
_POWITANIA_Z_KIMS = _zbior("szanowny szanowna szanowni szanowne drogi droga drodzy drogie kochany kochana kochani dear")
_OSOBA = _zbior("pan pani panie panowie państwo mr mrs ms dr")
_POZEGNANIA = _zbior(
    "pozdrawiam pozdrawiamy pozdrowienia poważaniem szacunkiem szacunku dziękuję dziękujemy dnia weekendu tygodnia"
    " wieczoru regards sincerely faithfully truly thanks thank cheers wishes grüßen"
)
_PRZY_POZEGNANIU = _POZEGNANIA | _zbior(
    "z i serdecznie serdeczne ciepło gorąco wyrazami łączę łączymy życzę życzymy miłego dobrego udanego góry best kind"
    " warm yours you and mit freundlichen"
)
_LACZNIKI = _zbior("i z o and of")  # „Jan i Anna”, „Firma Sp. z o.o.”


@dataclass(frozen=True)
class _Slowo:
    t: str | None  # None: miejsce na dane
    nazwa: bool  # wielką literą i bez cyfr: imię, nazwisko, firma
    krzyczy: bool = False
    przecinek: bool = False  # co stoi za słowem
    zdanie: bool = False
    linia: bool = False
    kropka: bool = False


def _czysty(t: str) -> tuple[str, set[str]]:
    """Tekst bez HTML-a i adresy, które były w znacznikach: link ukryty pod słowem też jest treścią."""
    t = _LINK_SLACKA.sub(r" \1 ", _POMIJANE.sub("\n", unicodedata.normalize("NFC", str(t or ""))))
    adresy = {_adres(html.unescape(a)) for m in _ZNACZNIK.finditer(t) for a in _ADRES_W_ZNACZNIKU.findall(m.group())}
    # Pogrubienie w środku słowa go nie dzieli, a akapit kończy linię.
    t = _ZNACZNIK.sub(lambda m: "" if m[1].casefold() in _W_LINII else "\n", t) if _ZNACZNIK.search(t) else t
    return html.unescape(t), adresy


def _adres(t: str) -> str:
    return _bez_ogonkow(t).rstrip(".,;:!?)”\"'/")


def _slowa(t: str, pole: re.Pattern[str], *, wzor: bool) -> list[_Slowo]:
    wynik: list[_Slowo] = []
    znaki = re.compile(f"(?P<pole>{pole.pattern})|(?P<slowo>{SLOWO.pattern})", re.I if not wzor else 0)
    trafienia = list(znaki.finditer(t))
    for i, m in enumerate(trafienia):
        goly = m.group().rstrip(".,;:!?)”\"'")
        dalej = m.group()[len(goly) :] if m["slowo"] else ""
        dalej += t[m.end() : trafienia[i + 1].start() if i + 1 < len(trafienia) else len(t)]
        linia = "\n" in dalej
        # „ul. Długa”, „Sp. z o.o.”: kropka po skrócie nie kończy zdania.
        kropka = "." in dalej and (len(goly) > 3 or goly[-1:].isdigit())
        kropka = kropka or any(z in dalej for z in "!?;")
        ma = {
            "przecinek": "," in dalej or ":" in dalej,
            "zdanie": linia or kropka,
            "linia": linia,
            "kropka": kropka,
        }
        if m["pole"]:
            wynik.append(_Slowo(None, True, **ma))
            continue
        nazwa = goly[:1].isupper() and not any(z.isdigit() or z == "@" for z in goly)
        wynik.append(_Slowo(_adres(goly) or goly, nazwa, len(goly) > 1 and goly.isupper(), **ma))
    return wynik


def _granica(x: _Slowo) -> bool:
    return x.przecinek or x.zdanie


def _poczatki(t: list[_Slowo]) -> set[int]:
    """Gdzie może zaczynać się treść: od pierwszego słowa albo za zwrotem („Dzień dobry Pani Anno,”)."""
    wynik = {0}
    slowa = [x.t for x in t]
    za = max((len(z) for z in _POWITANIA if tuple(slowa[: len(z)]) == z), default=0)
    if za:
        wynik.add(za)
    elif t and slowa[0] in _POWITANIA_Z_KIMS:
        za = 1
    elif not t or slowa[0] not in _OSOBA:
        return wynik
    if za and t[za - 1].zdanie:
        return wynik
    for i in range(za, min(len(t), za + MAX_ZWROT)):
        po_osobie = i > 0 and slowa[i - 1] in _OSOBA and _granica(t[i])  # „dzień dobry pani anno,”
        if not (t[i].nazwa or slowa[i] in _OSOBA or slowa[i] in _LACZNIKI or po_osobie):
            break
        if _granica(t[i]):
            wynik.add(i + 1)
        if t[i].zdanie:
            break
    return wynik


def _podpis(t: list[_Slowo], linia: bool) -> bool:
    """Same słowa pożegnania i nazwy: „Z poważaniem, Jan Kowalski”. Bez pożegnania tylko podpis w osobnej linii."""
    i = 0
    while i < len(t) and t[i].t in _PRZY_POZEGNANIU:
        i += 1
    pozegnanie = any(x.t in _POZEGNANIA for x in t[:i])
    if pozegnanie:
        t = t[i:]
        # „Pozdrawiamy, Biuro. Odwołane.”: to, co po podpisie wygląda jak zdanie, jest już treścią.
        zdania = [k for k, x in enumerate(t) if x.kropka and (k + 1 < len(t) and not x.linia)]
        ostatnie = len(t) > 1 and t[-1].kropka and t[-2].zdanie
        return all(x.nazwa or x.t in _LACZNIKI for x in t) and not zdania and not ostatnie
    nazwy = [x for x in t if x.nazwa]
    return (
        linia
        and all(x.nazwa or x.t in _LACZNIKI for x in t)
        and len(nazwy) > 1
        and not all(x.krzyczy for x in nazwy)
        and not any(x.zdanie and not x.linia for x in t)
    )


def _konce(t: list[_Slowo]) -> set[int]:
    od = range(max(0, len(t) - MAX_PODPIS), len(t))
    return {len(t), *(i for i in od if _podpis(t[i:], i > 0 and t[i - 1].linia))}


def _odmiana(a: str, b: str) -> bool:
    """„osób” i „osoby”: to samo słowo z inną końcówką."""
    if not (a.isalpha() and b.isalpha()) or abs(len(a) - len(b)) > 3:
        return False
    wspolne = next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
    return wspolne >= max(3, min(len(a), len(b)) - 3)


def _wypelnia(t: list[_Slowo]) -> bool:
    """Imię, kwota, adres, krótka lista. Osobne zdanie nie jest wypełnieniem pola."""
    if any(x.zdanie for x in t[:-1]):
        return False
    ile = 0
    for i, x in enumerate(t):
        ile += 1
        if i and t[i - 1].przecinek:
            ile = 1
            zdanie_po_przecinku = not (x.nazwa or (x.t or "")[:1].isdigit())
        elif not i:
            zdanie_po_przecinku = False
        if zdanie_po_przecinku and ile > 3:
            return False
    return True


def _pasuje(w: list[_Slowo], t: list[_Slowo]) -> bool:
    """Słowo w słowo; w miejscu na dane do `MAX_POLE` dowolnych słów."""
    gdzie = {0}
    for k, x in enumerate(w):
        if x.t is None:
            gdzie = {j for i in gdzie for j in range(i, min(i + MAX_POLE, len(t)) + 1) if _wypelnia(t[i:j])}
        else:
            przy_polu = any(y.t is None for y in w[max(0, k - 2) : k + 2])
            gdzie = {
                i + 1
                for i in gdzie
                if i < len(t) and (t[i].t == x.t or (przy_polu and t[i].t is not None and _odmiana(x.t, t[i].t)))
            }
        if not gdzie:
            return False
    return len(t) in gdzie


def _tresci(t: list[_Slowo]) -> Iterable[list[_Slowo]]:
    konce = _konce(t)
    return [t[a:b] for a in sorted(_poczatki(t)) for b in sorted(konce) if a <= b]


def ten_sam(wzor: str, tekst: str) -> bool:
    (wzor, adresy_w), (tekst, adresy_t) = _czysty(wzor), _czysty(tekst)
    w, t = _slowa(wzor, POLE, wzor=True), _slowa(tekst, _POLE_W_WYSYLANYM, wzor=False)
    if not w:
        return True
    if not t or adresy_t - adresy_w - {x.t for x in w}:
        return False
    tresci = [x for x in _tresci(t)]
    return any(_pasuje(a, b) for a in _tresci(w) for b in tresci)
