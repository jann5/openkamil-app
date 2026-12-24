"""Czy osoba mówi wprost, że zespół ma to widzieć.

„Dla zespołu” pada też w zwykłej pracy: „policz premię dla zespołu: Ania 2000”. Tam mówi, czego dotyczy robota, a nie kto
ma przeczytać jej treść. Zgodą jest dopiero odpowiedź („Tak, dla zespołu”), część prośby o zapisanie albo zmianę
(„zapamiętaj to dla zespołu”, „od teraz dla całego zespołu…”) i zdanie o tym, dla kogo to jest („to dla zespołu:
faktury w piątki”). Rozstrzyga budowa zdania, nie temat. Z tego samego korzysta pamięć, wspólne listy i specjaliści."""

from __future__ import annotations

import re

from openkamil import pamiec_tekst, wspolna_lista

# Teksty bez ogonków, małymi literami.
_KOMU = (
    r"(?:dla (?:(?:calego|naszego) )?zespolu|dla (?:calej|naszej) firmy"
    r"|dla nas wszystkich|dla (?:calego|naszego) biura"
    r"|dla wszystkich(?: w \w+)?(?=\s*(?:$|[^\w\s]|ze\b))"  # nie „dla wszystkich klientów”
    r"|for (?:the |our )?(?:(?:whole|entire) )?team|for everyone)\b"
)
_TO = r"(?:to|tego|te|ten|ta|this|it|that|these|those)"
# Ci sami ludzie w innych zdaniach: „udostępnij to zespołowi”, „żeby wszyscy wiedzieli”, „share this with the team”.
_ZESPOLOWI = r"(?:(?:(?:calemu|naszemu) )?zespolowi|(?:calej|naszej) firmie|wszystkim(?=\s*(?:$|[^\w\s]|ze\b)))"
_KTO = r"(?:(?:caly |nasz )?zespol|wszyscy|cala firma|kazdy w firmie)"
_TEAM = r"(?:(?:the |our )?(?:(?:whole|entire) )?team|everyone|everybody)"
_TRESC = r"(?:(?:now|wazn)\w+ |new |important )?(?:zasad|regul|fakt|ustaleni|wiedz|rule|fact)\w*"
_PRZY = r"(?:prosze|please|tez|also|sobie|na stale|down|jako)"
_ZAPISZ = (
    r"(?:zapamieta[jc]|pamietaj|zapisz|zapisac|zanotuj|dopisz|dodaj|wpisz|udostepnij|udostepnic"
    r"|remember|save|store|note|add|write|share)"
)
_ZMIEN = r"(?:popraw|zmien|zaktualizuj|przenies|correct|change|update|fix|move)"
_ODTAD = r"(?:od (?:teraz|dzis|dzisiaj|jutra)|na (?:stale|przyszlosc)|from now on|going forward)"
# „Nie zapisuj”, „czy zapisać…?” i „a note” to nie prośba o zapis.
_NIE = r"(?<!\bnie )(?<!\bnot )(?<!\bdon.t )(?<!\bdont )(?<!\bczy )(?<!\bshould i )(?<!\ba )(?<!\bthe )"
# „Zapisz to dla zespołu w pliku premie.xlsx”: to ma trafić do pliku, a nie do pamięci.
_GDZIE_INDZIEJ = (
    r"(?! (?:w|we|do|na|in|into|to|on) (?!(?:\w+ )?(?:pamie|wiedz|memory|knowledge|stale|przyszlosc)|(?:poniedzial|wtor|srod"
    r"|czwart|piat|sobo|niedziel)|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\w)"
)
_ZGODA = r"(?:tak|jasne|ok|okej|dobra|dobrze|zgoda|pewnie|yes|yep|sure)"
_PROSBA = re.compile(
    # odpowiedź albo nagłówek: „Tak, dla zespołu”, „dla zespołu: faktury w piątki”
    rf"\A\W*{_ZGODA}\b\W+(?:to )?(?:{_KOMU}|(?:caly zespol|cala firma|wszyscy|everyone)\b)(?!\s*\?)"
    rf"|\A\W*(?:to )?(?:{_KOMU}|(?:caly zespol|cala firma|wszyscy|everyone)\b)\s*(?:$|[.:;!\n])"
    # odpowiedź na „dla Ciebie czy dla zespołu?”
    r"|\A\W*(?:(?:calego|naszego) )?(?:zespolu|zespolowi|zespol)\W*\Z"
    rf"|\b(?:nie|not) (?:tylko|just|only) (?:dla (?:mnie|siebie)|for me),? (?:(?:ale|lecz|but) )?(?:(?:tez|takze|also) )?{_KOMU}"
    # część prośby o zapisanie albo zmianę
    rf"|{_NIE}\b{_ZAPISZ}(?:,? (?:{_TO}|{_PRZY}|{_TRESC})){{0,4}},? (?:{_KOMU}|{_ZESPOLOWI}\b){_GDZIE_INDZIEJ}"
    rf"|{_NIE}\b(?:zapamieta[jc]|remember)\b(?:,? (?:{_TO}|{_PRZY}|{_TRESC})){{0,4}},? (?:{_KOMU}|{_ZESPOLOWI}\b)"
    rf"|{_NIE}\b(?:udostepni[jc]|pokaz|pokazac) (?:{_TO} )?{_ZESPOLOWI}\b{_GDZIE_INDZIEJ}"
    rf"|{_NIE}\bpodziel(?:ic)? sie (?:tym )?z (?:calym |naszym )?zespolem\b"
    rf"|{_NIE}\bshare {_TO} with {_TEAM}\b|{_NIE}\b(?:make|keep) {_TO} visible (?:to|for) {_TEAM}\b"
    # po co to zapisać: „zapamiętaj, żeby cały zespół wiedział”, „chcę, żeby wszyscy to widzieli”
    rf"|{_NIE}\b(?:{_ZAPISZ}|chce|chcialbym|chcialabym)\b(?: (?:{_TO}|{_PRZY}|{_TRESC})){{0,3}},? (?:tak,? )?zeby "
    rf"(?:to )?{_KTO} (?:to |o tym )?(?:wiedzi[ae]|widzi[ae]|zna|pamieta)l\w*\b"
    rf"|{_NIE}\b(?:{_ZAPISZ}|want)\b(?: {_TO})?(?:,? so(?: that)?)? {_TEAM} (?:can |to )(?:see|know|find|remember) {_TO}\b"
    rf"|\bniech (?:(?:to )?{_KTO} (?:to )?widz\w+(?: to)?|(?:to )?widzi (?:to )?{_KTO})\s*(?:$|[.,;!\n])"
    rf"|{_NIE}\b{_ZAPISZ}\b(?: (?:{_TO}|{_PRZY}))* (?:do|w|we) (?:wspolnej|zespolowej) (?:pamieci|wiedzy)\b"
    rf"|{_NIE}\b{_ZMIEN}(?: (?:{_TO}|{_PRZY})){{1,3}},? {_KOMU}"
    rf"|\b{_ODTAD},? {_KOMU}"
    rf"|{_NIE}\b{_ZAPISZ}\b[^.!?\n]{{0,60}}? (?:(?:do|w) (?:wiedzy|pamieci) (?:calego |calej )?(?:zespolu|firmy)"
    r"|(?:to|in) (?:the |our )?(?:team|company)(?:.s)? (?:knowledge|memory))\b"
    # zdanie o adresacie: „…, to dla zespołu”, „to ma być procedura dla całego zespołu”
    r"|(?:\A\s*|[.,;:!()\n–-]\s*|\b(?:i|a|ale|and|but) )(?:it.s|its|to|ta|te|ten|this|it|that|these)"
    rf"(?: {_TRESC})?(?: (?:jest|sa|ma byc|maja byc|bedzie|is|are|should be|is meant))?"
    rf"(?: (?:a )?(?:{_TRESC}|procedur\w*|umiejetnosc|instrukcja|skill))? (?:{_KOMU}|(?<=wiedza )(?:zespolu|firmy)\b)"
    r"(?!\s*\?)"
    r"|\bto wiedza (?:calego |calej )?(?:zespolu|firmy)\b"
    r"|\bniech (?:to )?(?:wszyscy|(?:caly )?zespol|cala firma) (?:o tym |to )?wie"
    r"|\b(?:wszyscy|zespol|cala firma|kazdy w firmie|everyone|team) (?:to |o tym )?"
    r"(?:ma|maja|musi|musza|powin\w+|should|must|needs? to) (?:to |o tym )?(?:wiedziec|znac|pamietac|know|remember)\b"
)
# Osobny dopisek „…, dla całego zespołu” liczy się tylko przy prośbie o zapamiętanie.
_DOPISEK = re.compile(rf"[.,;(\n–-]\s*{_KOMU}\s*(?:$|[.:;!)\n])")
_PAMIETAJ = re.compile(
    rf"{_NIE}\b(?:zapamieta[jc]\b|pamietaj\b|(?:zapisz|zanotuj)(?: (?:mi|to|sobie))*,? ze\b|remember\b|note that\b"
    rf"|{_ODTAD}\b)"
)
# Nowa lista. „Lista premii dla zespołu” może być o zespole albo dla jego oczu, więc przy liście samo to nie
# wystarcza (`niejasne`): zgodą jest „wspólna lista”, „lista, którą widzą wszyscy”, „udostępnij ją zespołowi”.
NOWA = r"(?:list|tabel|spis|rejestr|table|register)\w*"
PROCEDURA = r"(?:procedur|umiejetnosc|instrukcj|skill)\w*"
SPECJALISTA = r"(?:specjalist|specialist)\w*"
# „Specjalista Kadry dla zespołu” pracuje dla zespołu, a „specjalista od premii dla zespołu” zna się na premiach.
_OD_CZEGO = r"(?!(?:od|do|ds|o|for|of|about|on|in)\b)"


def _udostepnia(t: str, rzecz: str, nazwa: str) -> bool:
    """„Udostępnij listę Targi zespołowi”, „niech zespół widzi Targi”, „share the Targi list with the team”."""
    if not (co := "|".join(x for x in (rf"{rzecz}(?: (?!nie\b|not\b)\w+){{0,6}}?" if rzecz else "", nazwa) if x)):
        return False
    # Przed słowem „list” po angielsku stoi nazwa: „the Targi list”.
    co = rf"(?:(?:{_TO}|{_PRZY}|the|my|our|moja|moje|nasza|nasze) )*(?:{nazwa + ' ' if nazwa else ''})?(?:{co})"
    return bool(
        re.search(
            rf"{_NIE}\b(?:udostepni[jc]|pokaz|pokazac|share|show) {co} (?:{_ZESPOLOWI}\b|{_KOMU}|(?:with|to) {_TEAM}\b)"
            rf"{_GDZIE_INDZIEJ}"
            rf"|\bniech {_KTO} (?:tez )?widz\w+ {co}\b(?!\s*\?)"
            rf"|{_NIE}\b(?:daj|dac|give) (?:{_ZESPOLOWI}|{_TEAM}) (?:dostep do|access to) {co}\b(?!\s*\?)",
            t,
        )
    )


def niejasne(prosba: str) -> bool:
    """„Zrób listę premii dla zespołu”: nie wiadomo, czy zespół ma ją widzieć, więc pyta o to karta. Tak samo
    „specjalista od premii dla zespołu”."""
    t = " ".join(pamiec_tekst.bez_ogonkow(prosba).split())
    return (
        re.search(rf"\b(?:{NOWA}|{SPECJALISTA})(?:,? (?!(?:nie|not)\b)\w+){{0,6}}?,? {_KOMU}(?!\s*\?)", t) is not None
    )


def wprost(prosba: str, rzecz: str = "", nazwa: str = "") -> bool:
    """`rzecz`: wzór słowa na to, co powstaje albo zmienia widzów (NOWA, PROCEDURA, SPECJALISTA), `nazwa`: jak się nazywa."""
    if rzecz == NOWA and wspolna_lista.prosi(prosba, nazwa):  # „wspólna lista zespołu”, „lista, którą widzą wszyscy”
        return True
    # Koniec wiersza kończy zdanie, więc zostaje.
    t = "\n".join(" ".join(w.split()) for w in pamiec_tekst.bez_ogonkow(prosba).splitlines() if w.strip())
    if _PROSBA.search(t) or (_DOPISEK.search(t) and _PAMIETAJ.search(t)):
        return True
    od = _OD_CZEGO if rzecz == SPECJALISTA else ""
    if (
        rzecz
        and rzecz != NOWA
        and re.search(rf"\b{rzecz}(?:,? {od}(?!(?:nie|not)\b)\w+){{0,6}}?,? {_KOMU}(?!\s*\?)", t)
    ):
        return True
    n = re.escape(" ".join(pamiec_tekst.bez_ogonkow(nazwa).split()))
    if _udostepnia(re.sub(r"[„”“\"«»]", "", t), rzecz, n):
        return True
    ma = r"(?:jest|sa|ma byc|maja byc|powin\w+ byc|is|are|should be)"
    return bool(n) and re.search(rf"\b{n}[”\"]? {ma} {_KOMU}(?!\s*\?)", t) is not None
