"""Czy osoba prosi o listę, którą widzi cały zespół („załóż wspólną listę zespołu”, „the whole team should see this list”).

Dopełnia `dla_zespolu.wprost` o zdania bez słów „dla zespołu”. Liczy się tylko prośba osoby skierowana do Kamila, od
początku zdania. Pytanie („is the team list visible to everyone?”), opowieść o kimś („Ania chce…”), zaprzeczenie i samo
„wspólna lista” bez zespołu („wspólna lista z Anią”) nią nie są. Rozpoznanie nie musi być pełne: gdy go brak, osoba
dostaje kartę z przyciskiem (`karta_listy`), więc w razie wątpliwości odpowiedź brzmi „nie”."""

from __future__ import annotations

import re

from openkamil import pamiec_tekst

# Teksty bez ogonków, małymi literami, bez cudzysłowów.
LISTA = r"(?:list(?:a|e|y|ie)?|tabel\w*|spis\w*|rejestr\w*|table|register)"
_ZESPOL = (
    r"(?:(?:(?:caly|calego|calemu|naszego|naszemu|nasz) )?zespol\w*|(?:(?:cala|calej|naszej|nasza) )?firm(?:a|y|ie))"
)
_WSZYSCY = rf"(?:{_ZESPOL}|wszyscy|wszystkim|wszystkich|kazdy w (?:firmie|zespole))"
_KOMU = r"(?:(?:(?:calemu|naszemu) )?zespolowi|(?:(?:calej|naszej) )?firmie|wszystkim)"
_TEAM = r"(?:(?:the |our )?(?:(?:whole|entire) )?(?:team|company|office)|everyone(?: (?:in|on) the (?:team|company))?|everybody)"
# Słowo między częściami zwrotu; po tych zaczyna się coś innego („wspólna lista z Anią z zespołu”).
_SLOWO = r"(?:(?!(?:z|ze|dla|od|o|bez|i|a|for|from|with|of|about|and)\b)[\w'’-]+ )"
_DALEJ = _SLOWO.replace("+ ", "+,? ")  # to samo, także przed przecinkiem: „listę usterek, którą…”
# Między „załóż” a „wspólną listę”; „from the shared list” mówi, skąd wziąć dane, a nie co założyć.
_PRZED = (
    rf"(?:(?!(?:z|ze|od|do|na|w|we|o|jak|wedlug|from|of|with|to|in|on|by|based|using|like|about|{LISTA})\b)[\w'-]+ )"
)
_WSPOLNA = (
    rf"(?:wspoln\w+ (?:zespolow\w+ |firmow\w+ ){_SLOWO}{{0,3}}{LISTA}\b"
    rf"|wspoln\w+ {_SLOWO}{{0,3}}{LISTA} {_SLOWO}{{0,3}}(?:dla )?{_ZESPOL}\b"
    rf"|{LISTA} {_SLOWO}{{0,3}}wspoln\w+ (?:dla )?{_ZESPOL}\b"
    rf"|shared {_SLOWO}{{0,3}}(?:team|company|office) {_SLOWO}{{0,4}}{LISTA}\b"
    rf"|(?:team|company|office) shared {_SLOWO}{{0,3}}{LISTA}\b"
    rf"|(?:team|company)[- ]?wide {_SLOWO}{{0,3}}{LISTA}\b"
    rf"|shared {_SLOWO}{{0,4}}{LISTA} (?:for|with|across) {_TEAM}\b)"
)
_WIDZI = r"(?:widz\w+|zobacz\w+)"
_WIDOCZNA = (  # „…listę awarii, którą widzą wszyscy”, „a list everyone can see”
    rf"(?:{LISTA},? {_DALEJ}{{0,6}}(?:ktora|zeby|aby|by) (?:ja |to )?(?:(?:beda|bedzie|moga|moze|ma|maja) )?"
    rf"(?:{_WIDZI} (?:ja )?{_WSZYSCY}|{_WSZYSCY} (?:ja )?(?:(?:beda|bedzie|moga|moze|ma|maja) )?(?:ja )?{_WIDZI})\b"
    rf"|{LISTA} {_DALEJ}{{0,6}}(?:widoczn\w+|dostepn\w+) dla {_WSZYSCY}\b"
    rf"|{LISTA},? {_DALEJ}{{0,6}}(?:for {_TEAM} to|(?:(?:so )?that |which |so )?{_TEAM} (?:can|could|should|will|is able to))"
    rf" (?:see|view|access|use)\b"
    rf"|{LISTA} {_DALEJ}{{0,6}}visible (?:to|for) {_TEAM}\b)"
)
_GRZECZNIE = (
    r"(?:hej|hey|hi|hello|czesc|kamil\w*|prosze|please|tak|yes|ok|okej|okay|jasne|sure|teraz|now|also|tez|i|and|then|wiec|so"
    r"|(?:czy )?(?:mozesz|moglbys|moglabys|mozna)|(?:can|could|would|will) you|let.?s|just|chce,? zebys|to)"
)
_POCZATEK = rf"\W*(?:{_GRZECZNIE}\b\W*){{0,5}}"
_ZALOZ = (
    r"(?:zalo[zs]\w*|zrob\w*|stworz\w*|utworz\w*|przygot\w+|zaczni\w+|poprowadz\w*|prowadz\w*|potrzeb\w+|chc(?:e|emy)"
    r"|chcial\w+|poprosze|przydal\w+|start|create|make|set up|build|open|begin|keep|prepare|give (?:us|me)"
    r"|(?:i|we) (?:need|want|would like)|i.d like|we.d like|need|want)"
)
# Prośba o nową listę; samo jej nazwanie na początku wiadomości („wspólna lista zespołu: awarie”) to też prośba.
_NOWA = re.compile(
    rf"{_POCZATEK}(?:{_ZALOZ},? (?:prosze,? )?{_PRZED}{{0,7}}?(?:{_WSPOLNA}|{_WIDOCZNA})"
    # sama nazwa rzeczy to prośba tylko wtedy, gdy nic więcej o niej nie mówi („…: awarie”, a nie „…jest nieaktualna”)
    rf"|(?:(?:nowa|a|new|one) )?(?:{_WSPOLNA}|{_WIDOCZNA})\s*(?:$|[.!:;,–-]))"
)
_TA = r"(?:to|ta|te|tej|ja|this|it|that|the|our|my|nasza|moja|moje)"
_GDZIE = r"(?! (?:na|w|we|do|on|in|via|through) )"  # „udostępnij ją zespołowi na Dysku”: chodzi o plik, nie o listę
_MA = r"(?:ma|maja|musi|musza|powin\w+|niech)"
_MUSI = r"(?:should|must|needs? to|has to|have to|ought to)"


def _obecna(nazwa: str) -> re.Pattern[str]:
    """Prośba o pokazanie zespołowi listy, która już jest: `co` to słowa, którymi osoba ją nazwała."""
    n = rf"(?:(?:{_TA} )*{re.escape(nazwa)}(?: {LISTA})?|(?:{_TA} )*{LISTA}(?: {re.escape(nazwa)})?)" if nazwa else ""
    co = rf"(?:{n}|{_TA})" if n else rf"(?:(?:{_TA} )*{_SLOWO}{{0,5}}{LISTA}(?: {_SLOWO}{{0,4}}[\w-]+)?|{_TA})"
    return re.compile(
        rf"{_POCZATEK}(?:"
        rf"(?:make|keep|set) {co} (?:be )?visible (?:to|for) {_TEAM}\b"
        rf"|(?:share|show) {co} (?:with|to) {_TEAM}\b{_GDZIE}"
        rf"|(?:let|allow) {_TEAM} (?:to )?(?:see|view|access) {co}(?!\w)"
        rf"|(?:(?:i|we) (?:want|need|would like)|i.d like) {_TEAM} to (?:see|view|access|have access to) {co}(?!\w)"
        rf"|{_TEAM} {_MUSI} (?:be able to |all )?(?:see|view|access|have access to) {co}(?!\w)"
        rf"|{co} {_MUSI} be (?:visible (?:to|for)|shared with|seen by) {_TEAM}\b"
        rf"|(?:udostepni\w*|pokaz\w*) {co} (?:{_KOMU}|dla {_ZESPOL})\b{_GDZIE}"
        rf"|(?:niech {co} (?:bedzie|jest)|{co} (?:jest|{_MA} byc|is|{_MUSI} be)) (?:{LISTA} )?(?:dla {_WSZYSCY}|for {_TEAM})\b"
        rf"|(?:(?:chce|chcemy|chcial\w+),? zeby )?(?:{_MA} )?{_WSZYSCY} (?:{_MA} )?(?:tez )?{_WIDZI} {co}(?!\w)"
        rf"|(?:(?:chce|chcemy|chcial\w+),? )?(?:zeby|niech) {_WIDZI} {co} {_WSZYSCY}\b"
        rf"|{co} (?:{_MA} {_WIDZI} {_WSZYSCY}|{_MA} byc (?:widoczn\w+|dostepn\w+) dla {_WSZYSCY})\b"
        rf"|(?:zrob\w*|ustaw\w*) {co} (?:jako )?(?:widoczn\w+|dostepn\w+|wspoln\w+) dla {_WSZYSCY}\b"
        rf")"
    )


_NIE = re.compile(
    r"\b(?:nie|not|never|nigdy|nikt|nikomu|nobody|bez|without|except|oprocz|poza|jesli|jezeli|gdyby|if|unless|kiedy|when"
    r"|prywat\w+|private\w*|tylko dla mnie|tylko ja|(?:only|just) (?:me|for me)|sekret\w*|secret\w*)\b|n.t\b"
)
_ZDANIA = re.compile(r"(?<=[.!?;])\s+|\n+")
_CUDZYSLOW = re.compile(r"[„”\"“«»*_]")
_PYTA = re.compile(
    r"\W*(?:czy (?!moz|mogl)|is\b|are\b|does\b|do\b|did\b|who\b|kto\b|why\b|dlaczego\b|should\b|can (?!you))"
)
_WIDOK = re.compile(r"\b(?:widz|widoczn|zobacz|wspoln|udostepn|see\b|visible|shared?\b)")  # pytanie o to, kto widzi
_ZESPOLOWI = re.compile(rf"\W*(?:(?:tak|yes)\W+)?(?:dla |for )?(?:{_WSZYSCY}|{_TEAM})\W*")
_CZY = re.compile(r"(?:czy (?:mam )?|should i |should |shall i |(?:do you )?want me to |mam |chcesz, zebym )")
TAK = re.compile(r"\W*(?:tak|yes|yep|sure|jasne|zgoda|ok)\W*")


def _czysto(tekst: str) -> str:
    return " ".join(_CUDZYSLOW.sub(" ", pamiec_tekst.bez_ogonkow(tekst or "").replace("’", "'")).split())


def prosi(prosba: str, nazwa: str = "") -> bool:
    """`nazwa`: lista, która już jest; wtedy prośba musi mówić o niej, a nie o innej. Bez niej: nowa lista."""
    n = _czysto(nazwa)
    for zdanie in _ZDANIA.split(_CUDZYSLOW.sub(" ", prosba or "")):
        t = _czysto(zdanie)
        if not t or _NIE.search(t.replace(n, " ") if n else t) or _PYTA.match(t):
            continue
        if _obecna(n).match(t) or (_NOWA.match(t) and n in _czysto(prosba)):
            return True
    return False


def z_karty(pytanie: str, odpowiedz: str, nazwa: str) -> bool:
    """Kliknięta odpowiedź na karcie pytań. Samo „Tak” znaczy to, o co pytano; listę musi nazwać pytanie albo odpowiedź."""
    from openkamil import dla_zespolu

    n, p, o = _czysto(nazwa), _czysto(pytanie), _czysto(odpowiedz)
    if not n or n not in f"{p} | {o}" or _NIE.search(o.replace(n, " ")):
        return False
    if TAK.fullmatch(o):
        pyta = _CZY.sub("", p.rstrip("? "), count=1)
        # „Should the list be visible…”, „Should the whole team see the list?”: twierdzenie ma „should” w środku
        zdania = (pyta, re.sub(r" (be|see) ", r" should \1 ", pyta, count=1)) if p.startswith("should") else (pyta,)
        return any(prosi(z, nazwa) for z in zdania)
    if prosi(odpowiedz, nazwa):
        return True
    return bool(_WIDOK.search(p)) and (bool(_ZESPOLOWI.fullmatch(o)) or dla_zespolu.wprost(odpowiedz))
