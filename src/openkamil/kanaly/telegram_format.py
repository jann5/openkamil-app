"""Odpowiedź modelu (Markdown) w formacie Telegrama (HTML z kilkoma znacznikami).

Telegram pokazuje Markdown dosłownie, z gwiazdkami. Tryb HTML jest najbezpieczniejszy: wystarczy zabezpieczyć &, < i >,
a pogrubienie, kod i linki to <b>, <code>, <pre> i <a>. Tabele idą jako blok kodu z równymi kolumnami, nagłówki jako
pogrubiona linia, listy z punktami „•”. Kod zostaje bez zmian.
"""

from __future__ import annotations

import html
import re

from openkamil.kanaly.podkreslenia import LINIA, bez_pogrubien, pogrub
from openkamil.kanaly.slack_format import _tabela

_ZNACZNIK = "\x00{}\x00"
_ZNACZNIK_RE = re.compile(r"\x00(\d+)\x00")
_BLOK_KODU = re.compile(r"```([^\n`]*)\n?(.*?)```", re.S)
_KOD = re.compile(r"`([^`\n]+)`")
_LINK_MD = re.compile(r"\[([^\]\n]+)\]\(\s*<?((?:https?://|mailto:|tg://)[^\s)>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_KURSYWA = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])")
_PRZEKRESL = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_NAGLOWEK = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.+?)[ \t#]*$")
_PUNKT = re.compile(r"^([ \t]*)[-*+][ \t]+(.*)$")
_LINIA_TABELI = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_PODZIAL_TABELI = re.compile(r"^[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(\|[ \t]*:?-{2,}:?[ \t]*)*\|?[ \t]*$")


def _e(t: str) -> str:
    return html.escape(t, quote=False)


def tabele(tekst: str) -> str:
    """Tabele Markdown jako blok kodu z równymi kolumnami. Osobno, bo długą odpowiedź dzielimy po tej zamianie:
    druga połowa tabeli bez nagłówka nie byłaby już tabelą."""
    linie, wynik, i, w_kodzie = tekst.split("\n"), [], 0, False
    while i < len(linie):
        if linie[i].lstrip().startswith("```") and linie[i].count("```") == 1:
            w_kodzie = not w_kodzie
        tabela = _LINIA_TABELI.match(linie[i]) and i + 1 < len(linie) and _PODZIAL_TABELI.match(linie[i + 1])
        if w_kodzie or not tabela:
            wynik.append(linie[i])
            i += 1
            continue
        j = i
        while j < len(linie) and _LINIA_TABELI.match(linie[j]):
            j += 1
        wynik.append("```\n" + _tabela(linie[i:j]).replace("`", "") + "\n```")
        i = j
    return "\n".join(wynik)


def na_telegram(tekst: str | None) -> str:
    """Markdown od modelu → HTML Telegrama (parse_mode=HTML)."""
    if not tekst:
        return ""
    schowek: list[str] = []

    def schowaj(s: str) -> str:
        schowek.append(s)
        return _ZNACZNIK.format(len(schowek) - 1)

    t = tabele(tekst.replace("\r\n", "\n").replace("\x00", ""))
    t = _BLOK_KODU.sub(lambda m: schowaj("<pre>" + _e(m.group(2).strip("\n")) + "</pre>"), t)
    t = _KOD.sub(lambda m: schowaj("<code>" + _e(m.group(1)) + "</code>"), t)

    def link(m: re.Match) -> str:
        etykieta = bez_pogrubien(m.group(1)).replace("`", "").strip()
        return schowaj(f'<a href="{html.escape(m.group(2), quote=True)}">{_e(etykieta)}</a>')

    t = _LINK_MD.sub(link, t)
    t = _e(t)
    linie = []
    for linia in t.split("\n"):
        if LINIA.match(linia):
            continue
        if m := _NAGLOWEK.match(linia):
            tresc = bez_pogrubien(m.group(1)).strip()
            linia = f"<b>{tresc}</b>" if tresc else ""
        elif m := _PUNKT.match(linia):
            linia = f"{m.group(1)}• {m.group(2)}"
        linie.append(linia)
    t = "\n".join(linie)
    t = pogrub(t, lambda s: f"<b>{s}</b>")
    t = _KURSYWA.sub(lambda m: f"<i>{m.group(1)}</i>", t)
    t = _PRZEKRESL.sub(lambda m: f"<s>{m.group(1)}</s>", t)
    for _ in range(5):
        nowy = _ZNACZNIK_RE.sub(lambda m: schowek[int(m.group(1))], t)
        if nowy == t:
            break
        t = nowy
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def bez_znacznikow(tekst_html: str) -> str:
    """Zapasowo, gdy Telegram nie przyjmie HTML: sam tekst."""
    return html.unescape(re.sub(r"<[^>]+>", "", tekst_html or ""))
