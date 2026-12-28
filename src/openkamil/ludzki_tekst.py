"""Zapisany tekst tak, jak czyta go człowiek w oknie i na telefonie: „#social” zamiast `<#C0123ABCD>`, bez nazw naszych
narzędzi w nawiasie.

Fakty w pamięci, tytuły rozmów i zlecenia układa model albo przychodzą prosto ze Slacka, więc bywa w nich kod kanału
i „(slack_napisz)”. Kamilowi są potrzebne, więc zapis zostaje, jaki był. Zamieniamy dopiero przy pokazywaniu, dlatego
stare wpisy też są czytelne. To, co okno odsyła bez zmian, `z_powrotem` zapisuje w dawnej postaci, z kodem.

Kanał, którego nazwy nie znamy (Slack odłączony, kanał usunięty), to zwykłe „kanał”: nigdy kod.
"""

from __future__ import annotations

import logging
import re
import time
from difflib import SequenceMatcher
from functools import cache

from openkamil.jezyk import pisze_po_angielsku
from openkamil.kanaly import slack_wpis

log = logging.getLogger(__name__)

NIEZNANE_WAZNE_S = 300  # tyle nie pytamy Slacka drugi raz o tę samą nieznaną nazwę: lista odświeża się co chwilę
_nieznane: dict[str, float] = {}
PODOBNA = 0.5  # od tylu wspólnych słów linia z okna to poprawiona dawna linia, a nie nowa

_SLOWO = r"(?:\b(?P<slowo>(?i:kana[łl]\w*|channel|osob\w+|person))[ \t]+)?"
# Kod w znaczniku Slacka, ucięty na końcu skróconego tytułu („<#C0123…”) albo goły po słowie („kanał C0123ABCD”).
_KOD = re.compile(
    _SLOWO + r"(?:<(?P<znak>[#@])(?P<id>[CGUW][A-Z0-9]{6,})(?:\|(?P<nazwa>[^>\n]*))?>|"
    r"<(?P<uciety>[#@])(?:(?:[CGUW][A-Z0-9]*(?:\|[^>\n]*)?)?(?P<kropki>…|\.\.\.)|[CGUW][A-Z0-9]*(?:\|[^>\n]*)?)\Z)"
    r"(?P<po>[ \t]+channel\b)?"
)
_GOLY = re.compile(r"\b(?P<slowo>kana[łl]\w*|[Cc]hannel|osob\w+|person)[ \t]+(?P<id>[CGUW]0[A-Z0-9]{7,})\b")
_POWTORZONE = re.compile(
    r"((?:#[\w-]+)|\bkana[łl]\w*|\bchannel)[ \t]*\((?:to kanał |the channel |to )?(?:\1|kanał|channel)\)"
)
_NAWIAS = re.compile(r"[ \t]*(?P<o>[(\[])(?P<w>[^()\[\]\n]*)[)\]]")
_NAZWA = re.compile(r"`?\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b`?")
_UCIETA_NAZWA = re.compile(r"[ \t]*[(\[]`?(?P<n>[a-z][a-z0-9_]*)(?P<kropki>…|\.\.\.)?$")
_SPOJNIK = r"(?:albo|lub|oraz|i|or|and|narzędzi\w*|tool)"
_PRZEZ = r"(?:[ \t]*\b(?:przez|za pomocą|używając|narzędzi(?:em|a)|via|using|with)[ \t]+)"

# Do nanoszenia poprawek człowieka: słowa, znaki i odstępy osobno, a kod Slacka w całości.
_CZASTKI = re.compile(r"<[^<>\n]*>|\w+|\s+|[^\w\s]")
_MIEJSCE = re.compile(r"(?i:kana[łl]\w*|channels?|osob\w*|person|someone)")  # przy tym słowie stał kod
_WSKAZUJE = tuple('#@<„“”"')  # tak zaczyna się nazwa kanału wpisana przez człowieka


@cache
def _narzedzia() -> frozenset[str]:
    from openkamil import czynnosci, narzedzia

    return frozenset(n for n in (*narzedzia.nazwy(), *czynnosci.NARZEDZIA) if "_" in n)


def ludzki(kto: str | None, tekst: str, *, narzedzia: bool = True) -> str:
    """Tekst do pokazania człowiekowi. `kto`: czyj to wpis (z niego wiadomo, który Slack pytać o nazwy).
    `narzedzia=False`: same kody, bez ruszania nazw narzędzi (treść odpowiedzi, gdzie bywa kod programu)."""
    if not tekst or not _do_zmiany(tekst, narzedzia):
        return tekst
    _poznaj(kto, tekst)
    return _pokaz(tekst, _en(tekst), narzedzia=narzedzia)


def do_slacka(tekst: str) -> str:
    """Do zakładki Kamila w Slacku: wzmianka kanału i osoby zostaje klikalna (Slack sam pokaże nazwę), znikają nazwy
    naszych narzędzi. Goły kod po słowie („kanał C0123ABCD”) też staje się wzmianką."""
    return _pokaz(tekst, _en(tekst), wzmianki=True) if tekst and _do_zmiany(tekst, True) else tekst


def z_powrotem(dawny: str | None, nowy: str) -> str:
    """Do zapisu: słowa człowieka z okna, a to, czego nie ruszył, w dawnej postaci (z kodem i nazwą narzędzia).
    W poprawionej linii kod wraca tam, gdzie stał: także wtedy, gdy okno znało kanał tylko jako „kanał”."""
    if not dawny or nowy == dawny or not _do_zmiany(dawny, True):
        return nowy
    en = _en(dawny)
    # Slack mógł się w międzyczasie połączyć albo rozłączyć, więc okno mogło pokazać nazwę albo samo „kanał”.
    # Treść odpowiedzi pokazujemy bez ruszania nazw narzędzi, więc i tak zapisany wariant liczy się jako „bez zmian”.
    warianty = [{"nazwy": n, "narzedzia": t} for n in (True, False) for t in (True, False)]
    if nowy.strip() in {_pokaz(dawny, en, **w).strip() for w in warianty}:
        return dawny
    stare = [x for x in dawny.split("\n") if x.strip()]
    widac = [[_pokaz(x, en, **w).strip() for x in stare] for w in warianty]
    linie = nowy.split("\n")
    skad = _te_same(widac, [x.strip() for x in linie])
    wynik = [stare[skad[n]] if n in skad else x for n, x in enumerate(linie)]
    for n, k, pokazane in _podobne(stare, widac, linie, skad):
        wynik[n] = _scal(stare[k], pokazane, linie[n])
    kody = [(n, k) for k in dict.fromkeys(slack_wpis.KOD.findall(dawny)) if (n := _pokaz(k, en))[:1] in "#@"]
    for n in range(len(linie)):
        if n not in skad:
            for nazwa, kod in kody:
                wynik[n] = re.sub(rf"{re.escape(nazwa)}(?![\w-])", lambda _, k=kod: k, wynik[n])
    return "\n".join(wynik)


def _te_same(widac: list[list[str]], linie: list[str]) -> dict[int, int]:
    """Linie nieruszone: numer nowej → numer dawnej. Najpierw po kolei, bo dwie linie z różnymi nieznanymi kanałami
    wyglądają w oknie tak samo; potem przestawione."""
    skad: dict[int, int] = {}
    for w in sorted(widac, key=lambda w: -len(set(w) & set(linie))):
        for a, b, ile in SequenceMatcher(None, w, linie, autojunk=False).get_matching_blocks():
            for i in range(ile):
                if b + i not in skad and a + i not in skad.values():
                    skad[b + i] = a + i
    zajete = set(skad.values())
    for n, x in enumerate(linie):
        if x and n not in skad:
            k = next((k for w in widac for k, y in enumerate(w) if y == x and k not in zajete), None)
            if k is not None:
                skad[n] = k
                zajete.add(k)
    return skad


def _podobne(
    stare: list[str], widac: list[list[str]], linie: list[str], skad: dict[int, int]
) -> list[tuple[int, int, str]]:
    """Linie poprawione: (nowa, dawna z kodem, jak dawną było widać). Najbardziej podobne pary, każda linia raz."""
    zajete = set(skad.values())
    dawne = [(k, w[k]) for w in widac for k in range(len(stare)) if k not in zajete and w[k] != stare[k].strip()]
    pary = []
    for n, x in enumerate(linie):
        if n in skad or not x.strip() or slack_wpis.KOD.search(x):  # kod w środku: to nie jest tekst z okna
            continue
        slowa = SequenceMatcher(None, autojunk=False)
        slowa.set_seq2(re.findall(r"\w+", x.casefold()))
        for k, y in dawne:
            slowa.set_seq1(re.findall(r"\w+", y.casefold()))
            if (r := slowa.quick_ratio()) >= PODOBNA:  # wspólne słowa, w dowolnej kolejności
                pary.append((-r, n, k, y))
    wynik, nowe = [], set()
    for _, n, k, y in sorted(pary):
        if n not in nowe and k not in zajete:
            nowe.add(n)
            zajete.add(k)
            wynik.append((n, k, y))
    return wynik


def _scal(surowa: str, pokazana: str, nowa: str) -> str:
    """Poprawka człowieka naniesiona na linię z kodami. Kod wraca, gdy słowo, przy którym stał, dalej tam jest.
    Gdy człowiek sam wpisał w tym miejscu inny kanał, zostaje jego słowo."""
    s, w, n = (_CZASTKI.findall(x) for x in (surowa, pokazana, nowa))
    para: dict[int, int] = {}  # słowo z okna → to samo słowo po poprawce
    odmiana: dict[int, int] = {}  # „kanał” → „kanale”
    for co, a, b, c, d in SequenceMatcher(None, w, n, autojunk=False).get_opcodes():
        if co == "equal":
            para.update(zip(range(a, b), range(c, d), strict=True))
        elif co == "replace":
            stare, nowe = ([i for i in range(*z) if _MIEJSCE.fullmatch(x[i])] for x, z in ((w, (a, b)), (n, (c, d))))
            odmiana.update(zip(stare, nowe, strict=False))
    przed, po = [""] * len(n), [""] * len(n)

    def dalej(x: list[str], i: int) -> str:
        return next((y for y in x[i + 1 :] if not y.isspace()), "")[:1]

    def inny_kanal(i: int, j: int) -> bool:
        return dalej(n, j) in _WSKAZUJE and dalej(n, j) != dalej(w, i)

    for co, a, b, c, d in SequenceMatcher(None, s, w, autojunk=False).get_opcodes():
        ubylo = "".join(s[a:b])
        if co == "equal" or not ubylo.strip():
            continue
        while c < d and w[c].isspace():
            c += 1
        kod = m[0] if (m := slack_wpis.KOD.search(ubylo)) else None
        if c < d:  # w oknie stało coś innego: „kanał”, „#social”, „Przygotowuję wiadomość”
            j = [para.get(i) for i in range(c, d)]
            if None not in j and j == list(range(j[0], j[0] + len(j))):
                if not (kod and _MIEJSCE.fullmatch(w[c]) and inny_kanal(d - 1, j[-1])):
                    n[j[0]] = ubylo.strip()
                    for x in j[1:]:
                        n[x] = ""
            elif kod and (j0 := para.get(c, odmiana.get(c))) is not None and _MIEJSCE.fullmatch(w[c]):
                if not inny_kanal(c, j0):
                    po[j0] += f" {kod}"
            continue
        # W oknie nic po tym nie zostało („na kanale <#C…>” to „na kanale”): wraca za słowo, które stało przed nim.
        lewe = next((i for i in range(c - 1, -1, -1) if not w[i].isspace()), None)
        prawe = next((i for i in range(c, len(w)) if not w[i].isspace()), None)
        j = None if lewe is None else para.get(lewe, odmiana.get(lewe))
        if j is not None:
            if not (kod and inny_kanal(lewe, j)):
                odstep = " " if s[a].isspace() or a and s[a - 1].isspace() else ""
                po[j] += odstep + ubylo.strip()
        elif prawe in para and (lewe is None or not kod):
            przed[para[prawe]] += ubylo.strip() + " "
    wynik = "".join(x + y + z for x, y, z in zip(przed, n, po, strict=True))
    # Zdanie przestawione: jeden zgubiony kod i jedno miejsce, do którego pasuje, więc nie ma czego zgadywać.
    zgubione = [k for k in dict.fromkeys(slack_wpis.KOD.findall(surowa)) if k not in wynik]
    if len(zgubione) == 1 and nowa.count("#") <= pokazana.count("#"):
        kanal = zgubione[0][1] == "#"
        x = _CZASTKI.findall(wynik)
        miejsca = [i for i, y in enumerate(x) if _MIEJSCE.fullmatch(y) and (y[:1] in "kKcC") == kanal]
        if len(miejsca) == 1 and dalej(x, miejsca[0]) not in _WSKAZUJE:
            x[miejsca[0]] += f" {zgubione[0]}"
            return "".join(x)
    return wynik


def _en(tekst: str) -> bool:
    return pisze_po_angielsku((_KOD.sub(" ", tekst),))


def _do_zmiany(tekst: str, narzedzia: bool) -> bool:
    return bool(
        "<#" in tekst
        or "<@" in tekst
        or _GOLY.search(tekst)
        or narzedzia
        and "_" in tekst
        and (any(n.strip("`") in _narzedzia() for n in _NAZWA.findall(tekst)) or _UCIETA_NAZWA.search(tekst))
    )


def _znana(id_: str) -> str | None:
    return (slack_wpis._nazwy if id_[0] in "CG" else slack_wpis._osoby).get(id_)


def _poznaj(kto: str | None, tekst: str) -> None:
    """Pyta Slacka o nazwy, których jeszcze nie znamy. Bez odpowiedzi zostaje „kanał” i chwila przerwy."""
    teraz = time.monotonic()
    ids = {m["id"] for m in _KOD.finditer(tekst) if m["id"] and not m["nazwa"]} | {
        m["id"] for m in _GOLY.finditer(tekst)
    }
    pytaj = sorted(i for i in ids if not _znana(i) and teraz - _nieznane.get(i, -NIEZNANE_WAZNE_S) >= NIEZNANE_WAZNE_S)
    if not pytaj:
        return
    try:
        slack_wpis.czytelny(kto, " ".join(f"<{'#' if i[0] in 'CG' else '@'}{i}>" for i in pytaj))
    except Exception:
        log.exception("nazwy ze Slacka")
    if len(_nieznane) > 1000:
        _nieznane.clear()
    _nieznane.update({i: teraz for i in pytaj if not _znana(i)})


def _pokaz(tekst: str, en: bool, *, nazwy: bool = True, narzedzia: bool = True, wzmianki: bool = False) -> str:
    def kod(m: re.Match) -> str:
        pola = m.groupdict()
        id_, slowo, po = pola.get("id"), pola.get("slowo"), pola.get("po") or ""
        if wzmianki and id_:
            return f"{slowo + ' ' if slowo else ''}<{'#' if id_[0] in 'CG' else '@'}{id_}>{po}"
        nazwa = (pola.get("nazwa") or "").strip() or (_znana(id_) if nazwy and id_ else None)
        kanal = (pola.get("znak") or pola.get("uciety") or ("#" if id_ and id_[0] in "CG" else "@")) == "#"
        if nazwa:
            return f"{slowo + ' ' if slowo else ''}{'#' if kanal else '@'}{nazwa.lstrip('#@')}{po}"
        if po:
            return po.strip() if not slowo else f"{slowo}{po}"
        pasuje = slowo and slowo.lower().startswith(("kan", "chan")) == kanal
        zwykle = ("channel" if en else "kanał") if kanal else ("someone on Slack" if en else "osoba ze Slacka")
        return (slowo if pasuje else f"{slowo + ' ' if slowo else ''}{zwykle}") + (pola.get("kropki") or "")

    tekst = _POWTORZONE.sub(r"\1", _GOLY.sub(kod, _KOD.sub(kod, tekst)))
    return (
        _bez_narzedzi(tekst, en) if narzedzia and "_" in tekst or narzedzia and _UCIETA_NAZWA.search(tekst) else tekst
    )


def _bez_narzedzi(tekst: str, en: bool) -> str:
    znane = _narzedzia()
    poczatek = not tekst.startswith(" ")

    def w_nawiasie(m: re.Match) -> str:
        if not any(n.strip("`") in znane for n in _NAZWA.findall(m["w"])):
            return m[0]
        zostaje = _NAZWA.sub(lambda n: "\0" if n[0].strip("`") in znane else n[0], m["w"])
        zostaje = re.sub(rf"{_PRZEZ}?\0(?:[ \t]*(?:,|/|{_SPOJNIK}\b)?[ \t]*\0)*", "\0", zostaje)
        zostaje = re.sub(rf"^[ \t]*{_SPOJNIK}?[ \t]*\0[ \t,;:]*|[ \t,;:]*\0", "", zostaje).strip(" \t,;:")
        if not zostaje:
            return ""
        return f"{m[0][: m.start('o') - m.start()]}{m['o']}{zostaje}{m[0][-1]}"

    def luzem(m: re.Match) -> str:
        nazwa = m["n"].strip("`")
        if nazwa not in znane:
            return m[0]
        if m["przez"]:
            return ""
        from openkamil.czynnosci import NARZEDZIA

        zdanie = NARZEDZIA.get(nazwa)
        if zdanie is None:
            return "Kamil’s tool" if en else "narzędzie Kamila"
        return f"“{zdanie[1]}”" if en else f"„{zdanie[0]}”"

    def ucieta(m: re.Match) -> str:
        # Bez kropek tekst mógł się tak po prostu skończyć: wtedy tylko początek, który pasuje do narzędzia z „_”.
        pasuje = any(n.startswith(m["n"]) for n in znane) and ("_" in m["n"] or m["kropki"])
        return (m["kropki"] or "") if pasuje else m[0]

    tekst = _NAWIAS.sub(w_nawiasie, tekst)
    tekst = tekst.lstrip(" ") if poczatek else tekst
    tekst = re.sub(rf"(?P<przez>{_PRZEZ})?(?P<n>{_NAZWA.pattern})", luzem, tekst)
    return _UCIETA_NAZWA.sub(ucieta, tekst)
