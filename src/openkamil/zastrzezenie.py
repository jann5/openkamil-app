"""Czy osoba zastrzega, że ktoś ma czegoś nie widzieć („tylko do mojego wglądu”, „nikomu nie pokazuj”, “keep it private”).

Zastrzeżenie zawsze wygrywa z „dla zespołu” z tej samej prośby: „lista premii dla zespołu, ale tylko do mojego wglądu”
mówi, czego lista dotyczy, a nie kto ma ją czytać. Korzystają z tego pamięć, procedury, listy i dopisywanie do wspólnej
listy. Rozstrzyga budowa zdania (kto widzi, komu nie pokazywać), nie temat. W razie wątpliwości odpowiedź to „tak”:
prywatną rzecz osoba udostępni jednym zdaniem albo kliknięciem, a pokazanej już nikt nie cofnie. Gdy ta sama wiadomość
prosi też wprost o zespół, rzecz jest na razie prywatna, a osoba dostaje pytanie (`pamiec.sprzeczne`)."""

from __future__ import annotations

import re

from openkamil import pamiec_tekst

MAX_CALA = 1500  # znaków; w dłuższej wiadomości (wklejony materiał) liczą się jej pierwsze i ostatnie wiersze
_BRZEG = 3

# Teksty bez ogonków, małymi literami, bez cytatów. Zdanie po zdaniu.
_S = r"(?:[\w'-]+ )"
_OD = r"(?:(?:^|[,.;:!?()–-]\s*|\b(?:i|a|ale|oraz|and|but|so|just|please|prosze) )(?:to |ja )?)"  # początek zdania albo jego części
_CEL = r"\b(?:zeby|aby|by|niech|zebym|zebysmy)\b"
_KONIEC = r"(?=\s*(?:$|[,.;:!?()–-]))"
_NIE_TYLKO = r"(?<!\bnie )(?<!\bnot )(?<!n't )"  # „nie tylko dla mnie” to nie zastrzeżenie
_WIDZI = r"(?:widz\w+|zobacz\w+|obejrz\w+|przeczyta\w*|wie|wiedz\w+|dowie\w*|dowiedz\w+|(?:miec|mial\w*|ma|maja) (?:do \w+ )?(?:dostep|wglad))"
_SEE = r"(?:see|view|access|read|know|open|find out|hear)"
_POKAZ = r"(?:pokaz\w*|udostepni\w*|mow|mowic|powiedz\w*|zdradz\w*|ujawni\w*|przekaz\w*|wysyla\w*|rozsyla\w*|dziel sie|chwal sie)"
_SHOW = r"(?:show|share|tell|reveal|disclose|mention|send|expose)"
_NAS = r"(?:(?:caly |calego |calemu |nasz |naszego |naszemu )?zesp\w+|(?:cala |calej |nasza |naszej )?firm\w+|wszys\w+|kazd\w+)"
_TEAM = (
    r"(?:(?:the |our )?(?:(?:whole|entire|rest of the) )?(?:team|company|office|staff)|everyone|everybody|all of us)"
)
_INNI = rf"(?:{_NAS}|nikt|ktos|ktokolwiek|inni|innym|innych|reszt\w+|pozosta\w+|ludzi\w*|pracowni\w+|kole\w+)"
_ANY = rf"(?:{_TEAM}|anyone|anybody|someone|others?|other people|people|them|the others|colleagues|coworkers)"
# Osoby spoza firmy: „udostępnij zespołowi, ale nie pokazuj klientom” nie zamyka tego przed zespołem.
_OBCY = r"(?:klient|kontrahent|gosci|dostawc|konkurenc|na zewnatrz|poza|spoza|osobom z zewnatrz|customer|client|guest|supplier|vendor|competitor|outside)"
_TO = r"(?:jej|go|tego|tej|ich|je|ja|to|o tym|o niej|o nim|tej listy|ta liste|liste|listy)"
_IT = r"(?:it|this|that|them|these|those|(?:the|this|that|my) (?:\w+ )?(?:list|table|note|procedure|entry|register))"
# To, czego ktoś ma nie robić. „Ludzie nie wiedzą, gdzie jest parking” to wiadomość, a nie prośba.
_MA_WIDZIEC = r"(?:widziec|zobacz\w+|obejrzec|obejrz[ay]|przeczyta(?:c|ja)?|wiedziec|dowiedziec|dowie|dowiedza|miec (?:do \w+ )?(?:dostep\w*|wgladu?))"
_SKRYTE = r"(?:prywatn(?:a|e|y|ie|ej|ego)|poufn(?:a|e|y|ie)|tajn(?:a|e|y)|sekret\w*|private|privately|confidential|secret|hidden)"
_MAIL = r"(?! (?:e-?mail|mail|message|wiadomosc|korespondencja|communication))"  # stopka wklejonego maila

_MY = r"miedzy (?:nami|mna a toba|toba a mna)"

# Prośba do Kamila: „tylko dla mnie”, „nikomu nie pokazuj”.
_ZASTRZEGA = re.compile(
    # tylko ja
    rf"{_NIE_TYLKO}\b(?:tylko|wylacznie|jedynie) (?:i wylacznie )?(?:dla (?:mnie|siebie)|na (?:moj|wlasny) uzytek|u mnie{_KONIEC})\b"
    rf"|{_NIE_TYLKO}\b(?:do|dla) (?:moje(?:go|j)|moich|wlasne(?:go|j)) (?:wlasne(?:go|j) )?(?:wgladu|wiadomosci|uzytku|oczu)\b"
    rf"|{_NIE_TYLKO}\b(?:tylko|wylacznie|jedynie) (?:do|na) (?:moje(?:go|j)|moj)\b"
    rf"|{_NIE_TYLKO}\b(?:tylko|wylacznie|jedynie) ja{_KONIEC}"
    rf"|\bna (?:moj )?wlasny uzytek\b"
    rf"|\b(?:zostaw|zachowaj|zatrzymaj|trzymaj) (?:{_TO} )?(?:tylko )?(?:dla (?:siebie|mnie)|u (?:siebie|mnie)|{_MY}|w (?:tajemnicy|sekrecie))\b"
    rf"|{_OD}(?:tylko )?{_MY}\b|\bzosta\w+ (?:to )?(?:tylko )?{_MY}\b|\bw (?:tajemnicy|sekrecie) przed\b"
    rf"|{_NIE_TYLKO}\b(?:only|just|solely) (?:for )?(?:me|my eyes|my own|myself)(?= (?:and|to|should|can|please)\b|{_KONIEC[3:]}"
    rf"|{_NIE_TYLKO}\bfor (?:me|my eyes|my use|my own use|myself) (?:only|alone)\b"
    rf"|{_NIE_TYLKO}\b(?:only|just|solely) for (?:me|my|myself)\b|\bfor my (?:own )?(?:eyes|use|reference) ?(?:only)?\b"
    rf"|{_NIE_TYLKO}\b(?:only|solely) visible (?:to|for) me\b|\bvisible only (?:to|for) me\b"
    rf"|{_NIE_TYLKO}\bonly i (?:should|can|could|may|must|will|want to|get to|am) {_S}{{0,3}}?{_SEE}\b"
    rf"|{_NIE_TYLKO}\b(?:tylko|wylacznie|jedynie) ja {_S}{{0,3}}?{_WIDZI}\b"
    r"|\bbetween (?:you and me|the two of us|us)\b"
    # nikomu, nikt
    rf"|\bnikomu (?:innemu )?(?:{_TO} )?(?:o tym )?nie {_S}{{0,2}}?{_POKAZ}\b|\bnie {_S}{{0,2}}?{_POKAZ} (?:{_TO} )?nikomu\b"
    rf"|\bani slowa (?:o \w+ )?nikomu\b|\bnikomu ani slowa\b"
    rf"|{_CEL} {_S}{{0,2}}?(?:nikt|{_INNI}) {_S}{{0,4}}?nie {_S}{{0,3}}?{_WIDZI}\b"
    # nie pokazuj, żeby zespół nie widział
    rf"|\bnie {_POKAZ} (?:{_TO} )?(?:{_INNI}|ani)\b|\bnie {_POKAZ}(?: {_TO})?{_KONIEC}"
    rf"|\bnie {_POKAZ} {_TO} (?!{_OBCY})\w"
    rf"|{_OD}nie (?:chce|chcialbym|chcialabym|chcemy|moze byc tak),? (?:zeby|aby|by) (?!{_OBCY}){_S}{{1,5}}?{_WIDZI}\b"
    rf"|\bnie dla (?:{_INNI})\b|\bnie do wiadomosci {_INNI}\b|\bbez (?:wiedzy|udostepniania) (?:{_INNI}|{_KONIEC[3:]}"
    rf"|(?:\b(?:not|never|without)|n't) (?:be )?(?:{_SHOW}|sharing|showing|telling|shared|shown) (?:{_IT} )?(?:(?:with|to) )?{_ANY}\b"
    rf"|(?:\b(?:not|never|without)|n't) (?:be )?(?:{_SHOW}|sharing|showing|telling|shared|shown)(?: {_IT})?{_KONIEC}"
    rf"|(?:\b(?:not|never|without)|n't) (?:{_SHOW}|sharing|showing) {_IT} (?:with|to) (?!(?:the |our |any )?{_OBCY})\w"
    rf"|(?:\b(?:not|never)|n't) (?:let|allow|want) (?!(?:the |our |any )?{_OBCY}){_S}{{1,4}}?(?:to )?{_SEE}\b"
    rf"|\bnot (?:for|visible to|visible for) {_ANY}\b"
    rf"|\b(?:hide|hidden|keep|kept) (?:{_IT} )?(?:hidden |away |secret )?from (?!(?:the |our |any )?{_OBCY})\w"
    rf"|\b(?:ukryj|schowaj) (?:{_TO} )?(?:przed )(?!{_OBCY})\w"
    rf"|\bkeep (?:{_IT} )?(?:just |only |strictly )?(?:to (?:yourself|me|myself|us)|between us)\b"
)
# Kto coś widzi albo wie: „tylko kierownicy mogą ją widzieć”. Może to też być treść: „nikt nie wie, gdzie są klucze”.
_KTO_WIDZI = re.compile(
    rf"{_NIE_TYLKO}\b(?:only|solely) (?:visible|accessible|available|shown|shared) (?:to|for|with) (?!{_TEAM}\b)"
    rf"|\bvisible only (?:to|for) (?!{_TEAM}\b)|\bvisible (?:to|for) (?!{_TEAM}\b){_S}{{1,3}}?only\b"
    rf"|{_NIE_TYLKO}\b(?:tylko|wylacznie|jedynie) (?!{_NAS}\b){_S}{{1,5}}?{_WIDZI}\b"
    rf"|\b(?:widz\w+|widoczn\w+|dostepn\w+) (?:{_TO} )?(?:tylko|wylacznie|jedynie) (?:dla )?(?!(?:dla )?{_NAS}\b)\w"
    rf"|{_NIE_TYLKO}\bonly (?!{_TEAM}\b){_S}{{1,4}}?(?:should|can|could|may|must|will|want to|to|get to|am|are|is) {_S}{{0,3}}?{_SEE}\b"
    rf"|\bnikt (?:inny|oprocz|poza|procz)\b|\bnikt {_S}{{0,3}}?nie {_S}{{0,3}}?{_MA_WIDZIEC}\b"
    rf"|\b{_INNI} {_S}{{0,4}}?nie {_S}{{0,3}}?{_MA_WIDZIEC}\b"
    rf"|\b(?:no one|noone|nobody) (?:else|but|except|besides|other than)\b"
    rf"|\b(?:no one|noone|nobody) (?:should|can|could|may|must|needs? to|has to|is to|is allowed to) {_S}{{0,3}}?{_SEE}\b"
    rf"|\b{_ANY} (?:(?:should|must|can|may|could|do|does|need|ought)(?: not| never)|(?:should|must|ca|could|do|does|need)n't|cannot) {_S}{{0,3}}?{_SEE}\b"
)
_O_TYM = re.compile(rf"\b(?:{_TO}|{_IT}|o tym)\b")
_CZESC = re.compile(r"[,.;:!?()–]")
# „Zespół nie może widzieć”, “visible to managers only”: nie pada, czego to dotyczy, więc mowa o tej liście albo zapisie.
_MA = re.compile(
    r"\b(?:moze|moga|ma|maja|powin\w+|widoczn\w+|dostepn\w+|should|can|could|may|must|cannot|has to|is to|visible|accessible|available|shown|shared)\b|n't\b"
)
_DALEJ = re.compile(r"\s*(?:only|tylko)?\s*")
_O_CO = re.compile(
    r", (?:gdzie|czemu|dlaczego|jak|kto|kogo|komu|co|czego|ile|kiedy|czy|ze|where|why|how|who|what|when|if|that)\b"
)
# Od tego miejsca wiadomość podaje treść: „załóż listę usterek: …”, „zapamiętaj dla zespołu, że …”, wyliczenie.
_TRESC = re.compile(
    r":(?!//)|\n\s*(?:[-*•]|\d+[.)])\s|\s1[.)]\s"
    r"|\b(?:zapami[eę]ta(?:j|[cć])|pami[eę]taj|zapisz|zapisa[cć]|zanotuj|remember|note|save)\b[^.!?\n]{0,60}?\b(?:[zż]e|that)\b(?! (?:for|to|dla)\b)",
    re.I,
)
# „Prywatna lista”, „to poufne”, “keep it private”. Osobno, bo „nie ma być prywatna” znaczy odwrotnie.
_SKRYTA = re.compile(
    rf"\b(?:keep|make|stay|stays|remain|remains|leave|mark) (?:{_IT} )?(?:\w+ )?{_SKRYTE}\b"
    rf"|\b(?:zostaw|zachowaj|trzymaj|ustaw|zrob|oznacz) (?:{_TO} )?(?:jako )?{_SKRYTE}\b"
    rf"|\b(?:ma|maja|musi|musza|powin\w+|niech|should|must|needs? to|has to) (?:\w+ )?(?:byc|bedzie|zosta\w+|be|stay|remain) (?:\w+ )?{_SKRYTE}\b"
    rf"|{_OD}(?:to|ta lista|lista|ona|it's|it is|this is|that's|this list is|the list is) (?:jest |sa )?(?:\w+ )?{_SKRYTE}\b{_MAIL}"
    rf"|{_OD}{_SKRYTE}{_KONIEC}"
    rf"|\b(?:prywatn|poufn|tajn|osobist)\w+ (?:list|tabel|spis|rejestr|notat|procedur)\w*"
    rf"|\b(?:private|confidential|secret|personal) (?:list|table|register|note|procedure)\b"
)
_PRZECZY = re.compile(r"(?:\b(?:nie|not|never|zamiast|instead of)\b|n't\b)[^,.;:!?]*$")
_CYTAT = re.compile(r"„[^”]*”|“[^”]*”|\"[^\"\n]*\"|«[^»]*»|^[ \t]*>.*$|```.*?(?:```|\Z)", re.M | re.S)
_ZDANIA = re.compile(r"\n+|(?<=[.!?;])\s+")
_BEZ_APOSTROFU = re.compile(r"\b(do|does|did|ca|wo|should|must|could|would|is|are)nt\b")  # „dont show it”
_PYTA = re.compile(r"\W*(?:czy (?!moz|mogl)|is|are|does|do|did|who|kto|why|dlaczego)\b.*\?\W*\Z")


def _bez_cytatow(tekst: str) -> str:
    t = _CYTAT.sub(" ", (tekst or "").replace("’", "'"))
    wiersze = [w for w in t.splitlines() if w.strip()]
    if len(t) > MAX_CALA and len(wiersze) > 2 * _BRZEG:
        wiersze = wiersze[:_BRZEG] + wiersze[-_BRZEG:]
    return "\n".join(wiersze)


def _zdania(t: str) -> list[str]:
    zdania = (" ".join(_BEZ_APOSTROFU.sub(r"\1n't", pamiec_tekst.bez_ogonkow(z)).split()) for z in _ZDANIA.split(t))
    return [z for z in zdania if z and not _PYTA.match(z)]


def _o_tym(z: str, m: re.Match[str]) -> bool:
    """Ta część zdania mówi o zapisywanej rzeczy („nikt nie może jej zobaczyć”), a nie o świecie („nikt nie widzi kamer”)."""
    od = max((k.end() for k in _CZESC.finditer(z, 0, m.start() + 1)), default=0)
    k = _CZESC.search(z, m.end())
    do = k.start() if k else len(z)
    if _O_TYM.search(z[od:do]):
        return True
    sama = not z[od : m.start()].strip(" -") and _DALEJ.fullmatch(z[m.end() : do])
    return bool(sama and _MA.search(m[0]) and not _O_CO.match(z[do:]))


def jest(tekst: str | None) -> bool:
    """Własne słowa osoby (bez cytatów) mówią, że ktoś ma tego nie widzieć. Pytanie „czy tylko ja to widzę?” nie.

    Zdanie o tym, kto coś widzi albo wie, liczy się w samej prośbie. W treści, którą osoba podaje do zapisania, tylko
    wtedy, gdy mówi o zapisywanej rzeczy. Prośba do Kamila („nikomu nie pokazuj”) liczy się wszędzie."""
    t = _bez_cytatow(tekst or "")
    m = _TRESC.search(t)
    prosba, tresc = (t[: m.start()], t[m.end() :]) if m else (t, "")
    # Prośba do Kamila może przechodzić przez dwukropek, więc szuka się jej w całości.
    for z in _zdania(t):
        if _ZASTRZEGA.search(z) or any(not _PRZECZY.search(z[: k.start()]) for k in _SKRYTA.finditer(z)):
            return True
    if any(_KTO_WIDZI.search(z) for z in _zdania(prosba)):
        return True
    return any(_o_tym(z, k) for z in _zdania(tresc) for k in _KTO_WIDZI.finditer(z))
