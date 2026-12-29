"""Puste miejsca w wiadomości, która ma wyjść do ludzi: „Dzień dobry [imię]”, „kwota: ____”, „XX.XX.2026”.

Wzór z miejscami do wpisania jest dobry w pliku i w szkicu, ale nie u odbiorcy. Dlatego przed wysłaniem maila albo wpisu
Kamil raz dostaje listę takich miejsc i sam je wypełnia z tego, co wie. Gdy nie wie, wysyła tę samą treść drugi raz i
decyduje człowiek na karcie, także wtedy, gdy zwykle wychodzi bez pytania. Nic tu nie jest zakazane."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from openkamil import powtorki, zgody
from openkamil.jezyk_okna import dwa

MAX_MIEJSC = 6
NA_KARTE = "Zostały puste miejsca: {}. Dopiszesz je przez „Popraw”. „Zatwierdź” wyśle tak, jak jest."
POWOD = "w treści zostały puste miejsca: {}"

_KOD = re.compile(r"```.*?```|`[^`\n]*`", re.S)
_W_NAWIASIE = re.compile(r"\[([^\[\]\n]{1,60})\](?!\()|<([^<>\n]{2,60})>|(?<![{$])\{([^{}\n]{2,60})\}(?!\})")
# Miejsca, które zawsze są puste, cokolwiek stoi obok.
_ZAWSZE = re.compile(
    r"\{\{[^{}\n]{1,60}\}\}"
    r"|\[\s*(?:\.{2,}|…|_{2,}|\?{1,}|[xX]{2,})\s*\]"
    r"|\b[Xx]{2}[./-][Xx]{2}(?:[./-](?:[Xx]{2,4}|\d{2,4}))?\b"
    r"|\bXX:XX\b"
    r"|\bX{2,}(?=\s?(?:zł|PLN|EUR|USD|GBP|%|€|\$))"
    r"|[€$£]\s?X{2,}\b"
    r"|\blorem ipsum\b",
    re.I,
)
_XY = re.compile(r"\bX{4,}\b")
# „Kwota: ______” i „w dniu ........”: kreska albo kropki po słowie w tej samej linii. Sama kreska to ozdoba.
_KRESKA = re.compile(r"(\b\w[^\n:_.…]{0,30}[: \t]+(?:_{3,}|\.{5,}|…{2,}))")

# Pierwsze słowo w nawiasie mówi, że to miejsce do wpisania. Bez tego „[pilne]” i „[JIRA]” też by nim były.
_SLOWA = re.compile(
    r"(?:imi(?:e|enia|eniem)|nazw(?:a|e|y|isko|iska)|firm[ay]|dat[aey]|dzien|godzin[aey]|kwot[aey]|cen[aey]|numer|nr"
    r"|adres|telefon|e-?mail|miejsc[ea]|link|temat|tytul|stanowisko|termin|produkt|klient|odbiorca|nadawca|podpis"
    r"|twoj(?:a|e)?|wasz[ae]?|wpisz|wstaw|uzupelnij|podaj|dopisz|do (?:uzupelnienia|wpisania)|tu(?:taj)?"
    r"|(?:first |last |full |company |client |customer |project |product )?name|company|your|date|day|time|amount|price"
    r"|number|address|phone|insert|enter|fill|add|title|subject|position|recipient|sender|signature|placeholder"
    r"|client|customer|product|deadline|to be (?:added|filled|confirmed))\b"
)
_W_ZNACZNIKU_NIE = frozenset({"data", "link", "title", "time", "address", "date"})  # <title>, <time>: kod strony


def _prosto(tekst: str) -> str:
    bez = unicodedata.normalize("NFD", tekst.lower().replace("ł", "l"))
    return "".join(z for z in bez if unicodedata.category(z) != "Mn").strip()


def znajdz(tekst: str) -> list[str]:
    """Puste miejsca w kolejności z tekstu, każde raz, tak jak stoją w treści."""
    tekst = _KOD.sub(" ", tekst or "")
    trafienia = [(m.start(), m[0]) for wzor in (_ZAWSZE, _XY) for m in wzor.finditer(tekst)]
    trafienia += [(m.start(1), m[1]) for m in _KRESKA.finditer(tekst)]
    for m in _W_NAWIASIE.finditer(tekst):
        srodek = _prosto(m[1] or m[2] or m[3])
        if not _SLOWA.match(srodek) or re.search(r"\d|:\s*\S", srodek) or len(srodek.split()) > 6:
            continue  # „[nr 12/2026]” i „[termin: piątek]” są już wypełnione
        if m[2] and srodek in _W_ZNACZNIKU_NIE:
            continue
        trafienia.append((m.start(), m[0]))
    return list(dict.fromkeys(" ".join(x.split()) for _, x in sorted(trafienia)))


def _tresc(d: zgody.Dzialanie) -> str:
    """Co wyjdzie. Na stronie poczty nie zawsze widać odbiorców i wtedy to zwykły przycisk, ale treść maila jest obok."""
    if d.rodzaj in powtorki.WIADOMOSCI:
        return d.tresc
    cel = d.pola.get("cel") if isinstance(d.pola, dict) else None
    mail = cel.get("mail") if isinstance(cel, dict) else None
    return "\n".join(str(mail.get(x) or "") for x in ("temat", "tresc")) if isinstance(mail, dict) else ""


def w_wiadomosci(d: zgody.Dzialanie | None) -> list[str]:
    """Tylko to, co dostaną inni ludzie. Szkic w skrzynce, plik i wiadomość do samej osoby mogą mieć miejsca do
    wpisania: wzór pisma wysłany sobie to zwykła rzecz."""
    from openkamil import szablony

    tresc = _tresc(d) if d is not None else ""
    if d is None or not (miejsca := list(dict.fromkeys([*znajdz(tresc), *szablony.puste_pola(_KOD.sub(" ", tresc))]))):
        return []
    return [] if d.odbiorcy and set(d.odbiorcy) <= zgody.wlasne(d.kto) else miejsca


@dataclass(frozen=True)
class PusteMiejsca(zgody.Decyzja):
    """Zgoda na tę wysyłkę jest, ale treść nie jest skończona. Pytanie dotyczy tylko tej jednej wiadomości."""


def pilnuj(d: zgody.Dzialanie, decyzja: zgody.Decyzja) -> zgody.Decyzja:
    """Wynik stałego zadania, który poszedłby sam: z pustym miejscem w treści czeka na karcie."""
    if not decyzja.sam or not (miejsca := w_wiadomosci(d)):
        return decyzja
    return PusteMiejsca(False, zgody.PYTA, dwa(POWOD, _lista(miejsca)))


def _lista(miejsca: list[str]) -> str:
    return ", ".join(miejsca[:MAX_MIEJSC]) + (" …" if len(miejsca) > MAX_MIEJSC else "")


def dla_modelu(miejsca: list[str]) -> str:
    return (
        f"Jeszcze nic nie wysłałem: w treści zostały puste miejsca: {_lista(miejsca)}. Wypełnij je tym, co wiesz z tej "
        "rozmowy, pamięci, plików albo poczty, i wywołaj to narzędzie jeszcze raz. Nie zgaduj. Gdy czegoś nie da się "
        "znaleźć, napisz zdanie tak, żeby go nie potrzebowało, albo wywołaj narzędzie z tą samą treścią: człowiek "
        "zobaczy kartę z listą tych miejsc i sam je dopisze albo wyśle tak, jak jest."
    )


def na_karte(miejsca: list[str]) -> str:
    """Pierwsze zdania na karcie."""
    return NA_KARTE.format(_lista(miejsca))
