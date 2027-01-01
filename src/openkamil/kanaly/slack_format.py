"""Odpowiedź modelu (Markdown) w formacie Slacka (mrkdwn).

Modele piszą `**pogrubienie**`, `[tekst](https://…)`, nagłówki `#` i listy `-`. Slack pokazuje to dosłownie, z gwiazdkami
i nawiasami. Tu zamieniamy to na *pogrubienie*, <https://…|tekst>, pogrubiony nagłówek i punkty „•”. Kod (``` i `…`)
zostaje bez zmian. Znaki &, <, > w zwykłym tekście są zabezpieczone, żeby model nie wywołał @channel ani linku-pułapki;
zostają tylko wzmianki osób i kanałów (<@U…>, <#C…>) oraz linki http(s) i mailto.
"""

from __future__ import annotations

import re

from openkamil.kanaly.podkreslenia import LINIA, bez_pogrubien, pogrub

DLUGI_ADRES = 60  # dłuższy robi z krótkiej listy ścianę znaków
SZEROKA_TABELA = 60  # więcej znaków w wierszu i blok kodu łamie się w wątku: kolumny spadają pod spód
_ZNACZNIK = "\x00{}\x00"
_ZNACZNIK_RE = re.compile(r"\x00(\d+)\x00")

_BLOK_KODU = re.compile(r"```([^\n`]*)\n?(.*?)```", re.S)  # język (często pusty) i treść
_KOMORKA = re.compile(r"\S+(?: \S+)*")  # w tabeli wyrównanej spacjami: kolumny dzielą co najmniej dwie
_KRESKI = re.compile(r"^[\s|+=─-]+$")
_KOD = re.compile(r"`([^`\n]+)`")
_LINK_MD = re.compile(r"\[([^\]\n]+)\]\(\s*<?((?:https?://|mailto:)[^\s)>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_LINK_SLACK = re.compile(r"<((?:https?://|mailto:)[^\s<>|]+)(?:\|([^<>\n]+))?>")
_WZMIANKA = re.compile(r"<(?:@[UW][A-Z0-9]+|#C[A-Z0-9]+(?:\|[^<>\n]*)?)>")
_GOLY_LINK = re.compile(r"(?<![<|\w])(https?://[^\s<>()\[\]]+[^\s<>()\[\].,;:!?\"'])")
_PRZEKRESL = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
_NAGLOWEK = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.+?)[ \t#]*$")
_PUNKT = re.compile(r"^([ \t]*)[-*+][ \t]+(.*)$")
_LINIA_TABELI = re.compile(r"^[ \t]*\|.*\|[ \t]*$")
_PODZIAL_TABELI = re.compile(r"^[ \t]*\|?[ \t]*:?-{2,}:?[ \t]*(\|[ \t]*:?-{2,}:?[ \t]*)*\|?[ \t]*$")


# „#social (#social)” i „<#C1|social> (#social)”: model przepisuje numer kanału i jego nazwę, a człowiek widzi to dwa razy.
_KANAL_DWA_RAZY = re.compile(
    r"(?<![\w#])(<#[A-Z0-9]+(?:\|[^<>\n]*)?>|#[\w-]+)[ \t]*\((#[\w-]+|<#[A-Z0-9]+(?:\|[^<>\n]*)?>)\)"
)


def kanal_raz(tekst: str) -> str:
    """Ten sam kanał podany dwa razy obok siebie zostaje raz: jako wzmianka, w którą da się kliknąć, gdy jest."""

    def jeden(m: re.Match) -> str:
        a, b = m[1], m[2]
        nr_a, nr_b = (x[2:-1].partition("|")[0] if x[0] == "<" else "" for x in (a, b))
        nazwa_a, nazwa_b = (x[1:] if x[0] == "#" else x[2:-1].partition("|")[2] for x in (a, b))
        if (nr_a and nr_b and nr_a != nr_b) or (nazwa_a and nazwa_b and nazwa_a.casefold() != nazwa_b.casefold()):
            return m[0]
        return a if a[0] == "<" else b

    return _KANAL_DWA_RAZY.sub(jeden, tekst)


def _ucieknij(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _tekst_linku(t: str) -> str:
    # W <url|tekst> znak | i > kończą link, a * i _ w środku psułyby formatowanie.
    t = bez_pogrubien(t).replace("`", "").replace("|", "¦")
    return _ucieknij(t).strip()


def _url(u: str) -> str:
    return u.replace("&", "&amp;").replace("<", "%3C").replace(">", "%3E").replace("|", "%7C")


def _link(u: str, tekst: str = "") -> str:
    """Link w zapisie Slacka. Długi adres bez własnego tekstu widać jako „serwis/…”, a klika się w cały."""
    napis = _tekst_linku(tekst)
    if (not napis or tekst.strip() == u) and len(u) > DLUGI_ADRES and (m := re.match(r"https?://([^/?#\s]+)", u)):
        napis = _ucieknij(m[1].rpartition("@")[2].removeprefix("www.")) + "/…"
    return f"<{_url(u)}|{napis}>" if napis else f"<{_url(u)}>"


def _komorki(linia: str) -> list[str]:
    """„|” w linku Slacka, we wzmiance i po „\\” to treść komórki, nie jej koniec."""
    for wzor in (_LINK_SLACK, _WZMIANKA):
        linia = wzor.sub(lambda m: m[0].replace("|", "\x01"), linia)
    linia = linia.strip().replace("\\|", "\x02").strip("|")
    return [k.strip().replace("\x01", "|").replace("\x02", "|") for k in linia.split("|")]


def _wiersze(linie: list[str]) -> list[list[str]]:
    return [_komorki(x) for x in linie if not _PODZIAL_TABELI.match(x)]


def _szerokosci(wiersze: list[list[str]]) -> list[int]:
    return [max(len(w[i]) if i < len(w) else 0 for w in wiersze) for i in range(max(map(len, wiersze), default=0))]


def _tabela_w_bloku(tresc: str) -> list[list[str]] | None:
    """Szeroka tabela, którą model sam wyrównał spacjami w bloku kodu (prosimy go, żeby w Slacku nie pisał tabel
    Markdown). Tylko pewna: co najmniej 3 kolumny, w każdym wierszu tyle samo, a każda zaczyna się albo kończy tam,
    gdzie jej nagłówek. Program, wynik polecenia i wąska tabela zostają blokiem kodu.

    Za długa komórka potrafi wyjechać na następną kolumnę i skleić się z jej treścią. Taki wiersz (byle były w
    mniejszości) nie psuje tabeli: od tego miejsca jego wartości idą bez nazw kolumn, niczego nie zgadujemy."""
    linie = [x.rstrip() for x in tresc.split("\n") if x.strip() and not _KRESKI.match(x)]
    if len(linie) < 2 or linie[0][0].isspace() or max(map(len, linie)) <= SZEROKA_TABELA:
        return None
    naglowek, *reszta = [list(_KOMORKA.finditer(x)) for x in linie]
    n, wiersze, sklejone = len(naglowek), [[h.group() for h in naglowek]], 0
    if n < 3:
        return None
    for w in reszta:
        pod = 0  # ile komórek od początku wiersza stoi pod swoim nagłówkiem
        for k, h in zip(w, naglowek, strict=False):
            if k.start() != h.start() and k.end() != h.end():
                break
            pod += 1
        komorki = [k.group() for k in w]
        if pod == len(w) == n:
            wiersze.append(komorki)
        elif len(w) < n and pod >= 2 and w[pod - 1].end() >= naglowek[pod].start():
            sklejone += 1  # komórki ponad nagłówki _lista wypisuje bez nazw
            wiersze.append(komorki[: pod - 1] + [""] * (n - pod + 1) + [" · ".join(komorki[pod - 1 :])])
        else:
            return None
    return wiersze if sklejone * 2 < len(reszta) else None


def _lista(wiersze: list[list[str]]) -> list[str]:
    """Szeroka tabela jako lista: wiersz to punkt, a przy każdej wartości nazwa jej kolumny. Czyta się w każdej
    szerokości, a linki i pogrubienia w komórkach działają."""
    naglowki = [bez_pogrubien(h) for h in wiersze[0]]
    out = []
    for w in wiersze[1:]:
        nazwy = naglowki[1:] + [""] * (len(w) - len(naglowki))  # komórka ponad nagłówki zostaje, bez nazwy
        pola = [f"{h}: {k}" if h else k for h, k in zip(nazwy, w[1:], strict=False) if k]
        nazwa = f"**{bez_pogrubien(w[0])}**" if w[0] else ""
        out.append("- " + " · ".join(x for x in (nazwa, *pola) if x))
    return out


def _tabela(linie: list[str]) -> str:
    """Linie tabeli Markdown jako równe kolumny (także Telegram i Discord)."""
    return _rowno(_wiersze(linie))


def _rowno(wiersze: list[list[str]]) -> str:
    szer = _szerokosci(wiersze)
    out = []
    for w in wiersze:
        out.append("  ".join((w[i] if i < len(w) else "").ljust(szer[i]) for i in range(len(szer))).rstrip())
    return "\n".join(out)


def na_slacka(tekst: str | None) -> str:
    """Markdown od modelu → mrkdwn Slacka. Tekst już w formacie Slacka przechodzi bez szkody."""
    if not tekst:
        return ""
    schowek: list[str] = []

    def schowaj(s: str) -> str:
        schowek.append(s)
        return _ZNACZNIK.format(len(schowek) - 1)

    t = tekst.replace("\r\n", "\n").replace("\x00", "")

    # 1. Kod: bez żadnych zmian w środku (poza zabezpieczeniem < > &).
    def blok(m: re.Match[str]) -> str:
        tresc = m.group(2).strip("\n")
        if not m.group(1).strip() and (wiersze := _tabela_w_bloku(tresc)):
            return "\n".join(_lista(wiersze))  # dalej jak zwykły tekst: linki klikalne
        return schowaj("```\n" + _ucieknij(tresc) + "\n```")

    t = _BLOK_KODU.sub(blok, t)
    t = _KOD.sub(lambda m: schowaj("`" + _ucieknij(m.group(1)) + "`"), t)

    # 2. Tabele Markdown: Slack ich nie ma, więc blok kodu z równymi kolumnami, a szeroka jako lista.
    linie = t.split("\n")
    wynik: list[str] = []
    i = 0
    while i < len(linie):
        if _LINIA_TABELI.match(linie[i]) and i + 1 < len(linie) and _PODZIAL_TABELI.match(linie[i + 1]):
            j = i
            while j < len(linie) and _LINIA_TABELI.match(linie[j]):
                j += 1
            wiersze = _wiersze(linie[i:j])
            szer = _szerokosci(wiersze)
            if len(wiersze) > 1 and sum(szer) + 2 * (len(szer) - 1) > SZEROKA_TABELA:
                wynik += _lista(wiersze)
            else:
                wynik.append(schowaj("```\n" + _ucieknij(_rowno(wiersze)) + "\n```"))
            i = j
            continue
        wynik.append(linie[i])
        i += 1
    t = "\n".join(wynik)

    # 3. Linki i wzmianki, zanim zabezpieczymy < i >.
    t = kanal_raz(t)
    t = _LINK_MD.sub(lambda m: schowaj(_link(m.group(2), m.group(1))), t)
    t = _LINK_SLACK.sub(lambda m: schowaj(_link(m.group(1), m.group(2) or "")), t)
    t = _WZMIANKA.sub(lambda m: schowaj(m.group(0)), t)
    t = _GOLY_LINK.sub(lambda m: schowaj(_link(m.group(1))), t)

    # 4. Reszta to zwykły tekst: zabezpieczenie, potem linia po linii nagłówki, listy, kreski.
    t = _ucieknij(t)
    linie = []
    for linia in t.split("\n"):
        if LINIA.match(linia):
            continue
        if m := _NAGLOWEK.match(linia):
            tresc = bez_pogrubien(m.group(1)).strip()
            linia = schowaj(f"*{tresc}*") if tresc else ""
        elif m := _PUNKT.match(linia):
            linia = f"{m.group(1)}• {m.group(2)}"
        linie.append(linia)
    t = "\n".join(linie)

    # 5. Wyróżnienia. Pojedyncze *…* zostaje: w Slacku to pogrubienie, a tak piszą też nasze własne komunikaty.
    t = pogrub(t, lambda s: schowaj("\x01" + s + "\x01"))
    t = _PRZEKRESL.sub(lambda m: f"~{m.group(1)}~", t)

    def odkryj(s: str) -> str:
        for _ in range(5):
            nowy = _ZNACZNIK_RE.sub(lambda m: schowek[int(m.group(1))], s)
            if nowy == s:
                break
            s = nowy
        return s

    t = odkryj(t)
    # Pogrubienie: *tekst*; w środku mogą być kursywa i linki, ale nie kolejne gwiazdki.
    t = re.sub("\x01(.*?)\x01", lambda m: "*" + m.group(1).replace("*", "") + "*", t, flags=re.S)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()
