"""O czym jest „od teraz pytaj mnie…”: o wszystkim, o wysyłaniu, o jednej nazwanej rzeczy albo o czymś, na co zgody
stałej nie ma („przed usunięciem pliku”, „before you buy anything”).

Patrzy na budowę zdania, nie na listę rzeczy: czynność inna niż wysyłanie to sprawa obok, sama nazwa („raport”) jest
do porównania z opisami zgód (`pasuje`), a brak dopełnienia znaczy „o wszystkim”. Po polsku i po angielsku."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

WSZYSTKO, WYSYLKA, RZECZ, OBOK = "wszystko", "wysylka", "rzecz", "obok"

ZASIEG = 600  # tyle znaków wokół słów o pytaniu wystarcza na zdanie; dłuższa wklejka nie spowalnia
GRANICA = re.compile(r"[.!?](?=\s|$)|\n")  # kropka w adresie nie kończy zdania
CZESC = re.compile(r"[,;:–—]|\s-\s|\b(?:ale|lecz|but|instead)\b", re.I)

_WYPELNIACZ = set(
    "mnie nas tez tez najpierw zawsze znowu znow teraz odtad prosze jednak ponownie dalej nadal osobno "
    "me us my first please always again too also just now".split()
)
_WARUNEK = {"jesli", "jezeli", "gdy", "gdyby", "kiedy", "czy", "if", "when", "whenever", "whether"} | set(
    "co jak kto gdzie ile ktory ktora ktore what which how where who why".split()
)
_WSTEP = _WARUNEK | set("przed o zanim przy odnosnie ws before about for regarding on every each".split())
# Słowa bez własnej treści: „o wszystko”, „zanim coś zrobisz”, „before you do anything”, „o moją zgodę”.
_OGOLNE = _WYPELNIACZ | set(
    "a i oraz lub albo ani w we z ze na do od po za u to tym tego te ta ten tej tych o co cos cokolwiek nic niczego "
    "wszystko wszystkie wszystkim wszystkich wszystkiego kazdy kazda kazde kazdym kazdej kazdego kazdorazowo raz razem "
    "czegokolwiek czegos kogokolwiek komukolwiek kogos komus jakiegokolwiek jakiejkolwiek jakichkolwiek "
    "anyone anybody anything someone somebody something everyone everybody everything nothing "
    "rzecz rzeczy sprawe zrobisz robisz robic rob zrobic zaczniesz chcesz chcialbys mozesz masz musisz bedziesz sie "
    "zdanie pozwolenie zgode zgody zgoda zgod potwierdzenie zatwierdzenie akceptacje pytanie dzialanie dzialaniem "
    "dzialania dzialaj dzialac sam sama samodzielnie alone yourself act acting nigdy nie krok krokiem kroki "
    "moja moje moich moja swoje wszystkimi stala stale stalej dana innych ludzi "
    "you your youre youll youd i im the an any anything everything all every each of to do does doing done did it its "
    "that this these those thing things something action actions step steps time times single want wants need needs "
    "going gonna about are is be can could would should will may might have has if when before for on in at with and or "
    "nor nothing no more new from start starting begin permission permissions approval approvals consent consents confirmation ok okay "
    "go ahead dont never not really actually ever even own previous earlier standing permanent given them people others else".split()
)
_WYSYLA = re.compile(
    r"^(?:(?:wy|roze|prze|ode|do|po)s[yl]\w*|(?:na|od|do|prze|roz)?pis(?:a|z|y|u)\w*|(?:o|po)?publik\w*|(?:w|za)rzuc\w*|"
    r"odpow\w*|przekaz\w*|udostep\w*|wyjdz\w*|wychodz\w*|wrzut\w*|kontakt\w*|"
    r"send\w*|sent|publish\w*|forward\w*|writ(?:e|es|ing)|contact\w*|shar(?:e|es|ing)|posting|emailing|messaging|"
    r"replying|answer\w*|comment\w*|goes|outgoing|(?:s|za)?koment\w*|postow\w*|(?:za|wy)?mailow\w*|zamieszcz\w*)$"
)
_WYSYLA_LUB_RZECZ = {
    "post",
    "email",
    "mail",
    "message",
    "reply",
    "dm",
    "text",
}  # „you post” to czynność, „the post” rzecz
_PRZED_RZECZA = set("a an the my your our their his her any this that these those each every old no all of".split())
_WYSYLKI = re.compile(
    r"^(?:mail|email|poczt|wiadomosc|wpis|post|messag|channel|kanal|slack|telegram|discord|dm|repl)\w*$"
)
# Czynność na mailu albo wpisie, która niczego nie wysyła: „przed usunięciem maila”. Każda inna przy mailu, wpisie albo
# kanale („dodaniem posta”, „put anything on the channel”) liczy się jak wysyłka: lepiej zapytać raz za dużo.
_NIE_WYSYLA = re.compile(
    r"^(?:(?:po|wy|prze|od|o|s|z|u|za)?(?:usu|kasu|kasow|czyt|otw|archiwiz|nies|nos|suw|sun|mieni|mian|edyt|znacz|sprzat|"
    r"porzadk|szuk|bier|bran|pis(?:z|yw)|laczy|lacza|tworz|sort|filtr)|zaloz|zaklad|"
    r"delet|remov|eras|read|open|archiv|mov|chang|edit|renam|mark|clean|sort|search|download|sav|connect|creat|join|leav|"
    r"label|filter|unsubscrib|mut)\w*$"
)
_CZYNNOSC = re.compile(  # „usunięciem”, „usuwanie”, „usuniesz”, „usunąć”, „deleting”
    r"^\w{2,}(?:niem|ciem|anie|enie|iecie|ania|enia|iecia|sz|[aieuy]c|esc|ing)$"
)


@dataclass(frozen=True)
class Cofniecie:
    co: str  # WSZYSTKO, WYSYLKA, RZECZ albo OBOK
    tresc: tuple[str, ...]
    fraza: str  # „wysłaniem maila”
    zdanie: str  # całe zdanie, gdy sama fraza nie mówi, o jaką wysyłkę chodzi
    raz: bool = False  # jedna rzecz z tej rozmowy („nie wysyłaj jej, dopóki…”): zgody stałe zostają
    czesc: str = ""  # część zdania wokół tych słów: „do Ani nic nie wysyłaj bez pytania”


def slowa(tekst: str) -> list[str]:
    t = unicodedata.normalize("NFKD", str(tekst or "").casefold().replace("ł", "l"))
    t = "".join(z for z in t if not unicodedata.combining(z) and z not in "'’")
    return re.findall(r"\w+", t)


def _wysyla(s: list[str], i: int) -> bool:
    if _WYSYLA.match(s[i]):
        return True
    return s[i] in _WYSYLA_LUB_RZECZ and i > 0 and s[i - 1] not in _PRZED_RZECZA and not _CZYNNOSC.match(s[i - 1])


def ocen(fraza: str, *, czynnosc: bool = False) -> tuple[str, tuple[str, ...]]:
    """Czego dotyczy fraza po „pytaj mnie przed”, „bez pytania nie” albo „cofam zgodę na”. `czynnosc`: pierwsze słowo
    z treścią jest czasownikiem („nie [ruszaj plików] bez pytania”)."""
    s = slowa(fraza)
    czasownik = czynnosc or any(s[i : i + 1] == ["you"] for i in range(len(s)))
    if any(_wysyla(s, i) for i in range(len(s))) or (czynnosc and s and s[0] in _WYSYLA_LUB_RZECZ):
        return WYSYLKA, ()
    tresc = [x for x in s if x not in _OGOLNE and not x.isdigit()]
    if not tresc:
        return WSZYSTKO, ()
    if _CZYNNOSC.match(tresc[0]) or (czasownik and not _WYSYLKI.match(tresc[0])):
        if any(_WYSYLKI.match(x) for x in tresc[1:]) and not _NIE_WYSYLA.match(tresc[0]):
            return WYSYLKA, ()
        return OBOK, tuple(tresc)
    if any(_WYSYLKI.match(x) for x in tresc):
        return (OBOK, tuple(tresc)) if _NIE_WYSYLA.match(tresc[0]) else (WYSYLKA, ())
    return RZECZ, tuple(tresc)


_ADRES = re.compile(r"<[@#!][^>]*>|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?:https?://|#)\S+")
_O_TEMACIE = {
    "o",
    "about",
    "regarding",
    "concerning",
    "dotyczace",
    "dotyczacych",
    "dotyczacego",
    "temat",
    "temacie",
    "sprawie",
}
_KONIEC_TEMATU = set(
    "na do w we dla bez przed zanim po przez od z ze to on in for at by from with without before until unless "
    "chyba dopoki poki".split()
)
_BEZ_TRESCI = _OGOLNE | set(  # „o niczym”, „o północy”: to nie jest temat
    "niczym czyms czymkolwiek wszystkim nim niej nich polnocy poranku swicie poludniu rano wieczorem poniedzialek "
    "wtorek sroda sobota niedziela jutro dzis dzisiaj wiadomosciach tomorrow today morning evening noon midnight "
    "godzinie wpol pierwszej drugiej trzeciej czwartej piatej szostej siodmej osmej dziewiatej dziesiatej jedenastej "
    "dwunastej takich takie takiego automatycznie automatically".split()
)
_ROZSYLA = re.compile(
    r"^(?:(?:wy|roze|prze)s[yl]|publik|opublik|(?:w|za)rzuc|wrzut|zamieszcz|udostep|send|post|publish|shar)"
)
_ROZDZIELA = {"i", "oraz", "ani", "lub", "albo", "a", "and", "or", "nor"}
_DO_KOGO = {"do", "dla", "to", "for", "mu", "jej", "im", "mi", "him", "her", "them"}
_PRZECZENIE = {"nie", "dont", "not", "never", "stop"}
_WSZYSTKO_INNE = set(
    "nic niczego niczym cokolwiek czymkolwiek wszystko wszystkim ogole innym inne innego innych zadnych anything "
    "anyone everything else other others all".split()
)


def temat(fraza: str) -> tuple[tuple[str, ...], bool]:
    """O czym ma nie wysyłać bez pytania: „nie pisz [o parkingu]”, „don't post [about parking]”. Drugie pole: czy
    osoba powiedziała to wprost („o…”). Każdy temat to jedna nazwa, także z kilku słów („imprezie firmowej”). Sama
    nazwa („nie wysyłaj [raportu]”) jest tematem tylko, gdy pasuje do jakiejś zgody, a zdania z adresatem („nie wysyłaj klientom…”) tak nie czytamy wcale."""
    s = slowa(_ADRES.sub(" , ", fraza))
    if _tez_szerzej(s):
        return (), True
    wynik: list[list[str]] = [[]]
    zbiera = wysyla = False
    for i, x in enumerate(s):
        if x in _O_TEMACIE and wysyla:
            zbiera = True
            wynik.append([])
        elif x in _KONIEC_TEMATU:
            zbiera = False
        elif x in _ROZDZIELA:
            wynik.append([])
        elif zbiera and x not in _BEZ_TRESCI and not x.isdigit() and not _WYSYLKI.match(x):
            wynik[-1].append(x)
        wysyla = wysyla or _wysyla(s, i) or bool(_WYSYLKI.match(x)) or x in _WYSYLA_LUB_RZECZ
    if any(wynik) or not any(_ROZSYLA.match(x) for x in s):
        return _nazwy_tematow(wynik), True
    nazwy = [
        x
        for x in s
        if x not in _BEZ_TRESCI | _KONIEC_TEMATU and not x.isdigit() and not _WYSYLKI.match(x) and not _ROZSYLA.match(x)
    ]
    szeroko = set(s) & (_DO_KOGO | {"nic", "niczego", "cokolwiek", "zadnych", "anything", "anyone", "everything"})
    return ((), True) if szeroko or any(x.endswith("om") for x in nazwy) else (_nazwy_tematow([nazwy]), False)


def _tez_szerzej(s: list[str]) -> bool:
    """Czy obok tematu stoi cofnięcie bez tematu: „nie pisz o parkingu i nie wysyłaj maili”, „o parkingu ani o niczym
    innym”. Wtedy zawężenie do parkingu zostawiłoby zgodę, którą osoba właśnie cofnęła."""
    czesci: list[list[int]] = [[]]
    for i, x in enumerate(s):
        if x in _ROZDZIELA | _PRZECZENIE:
            czesci.append([])
        else:
            czesci[-1].append(i)
    czesci = [c for c in czesci if c]
    o_temacie = [any(s[i] in _O_TEMACIE for i in c) for c in czesci]
    if True not in o_temacie:  # „nie wysyłaj raportów i nie pisz na kanałach”
        return len(czesci) > 1 and any(
            any(_o_wysylce(s, i) for i in c) and not any(_ma_tresc(s, i) for i in c) for c in czesci
        )
    pierwszy = o_temacie.index(True)
    if any(_wysyla(s, i) for c in czesci[:pierwszy] for i in c) and any(_wysyla(s, i) for i in czesci[pierwszy]):
        return True  # „nie wysyłaj maili i nie pisz o cenach”
    for c, temat_tu in zip(czesci[pierwszy + 1 :], o_temacie[pierwszy + 1 :], strict=True):
        if any(s[i] in _WSZYSTKO_INNE for i in c):
            return True
        if not temat_tu and any(_o_wysylce(s, i) or s[i] in _DO_KOGO for i in c):
            return True
    return False


def _o_wysylce(s: list[str], i: int) -> bool:
    return _wysyla(s, i) or bool(_WYSYLKI.match(s[i])) or s[i] in _WYSYLA_LUB_RZECZ


def _ma_tresc(s: list[str], i: int) -> bool:
    return s[i] not in _BEZ_TRESCI | _KONIEC_TEMATU and not s[i].isdigit() and not _o_wysylce(s, i)


_TYLKO_POSTAC = re.compile(  # „przed wysłaniem pliku”: tyle nie mówi, o czym on jest
    r"^(?:plik|zalaczni|dokument|tekst|odpowied|tresc|formularz|zgloszeni|zdjec|obraz|notat|file|attachment|document|"
    r"form|picture|photo|image|klien|kontrahen|dostawc|odbiorc|osob|zespol|ludzi|kogo|custom|client|supplier|"
    r"people|someone|now[aey]|kolejn|nastepn|kazd|zadn|wazn|jakikolw|jakiekolw|extern|zewn|obc)\w*$"
)


def sama_postac(slowa_: list[str]) -> bool:
    """„Formularz”, „plik”: mówi, jaką postać to ma, a nie o czym jest."""
    return all(_TYLKO_POSTAC.match(x) for x in slowa_)


def co_wysyla(fraza: str) -> tuple[str, ...]:
    """Co ma być wysłane: „przed wysłaniem [oferty] do klienta”. Puste, gdy osoba powiedziała tylko, jak albo komu."""
    s, zbiera = slowa(_ADRES.sub(" , ", fraza)), False
    wynik: list[list[str]] = [[]]
    for i, x in enumerate(s):
        if _wysyla(s, i) and not any(wynik):
            zbiera = True
        elif x in _KONIEC_TEMATU | _DO_KOGO and x not in _O_TEMACIE:
            zbiera = False
        elif _WYSYLKI.match(x) or x in _WYSYLA_LUB_RZECZ:
            if not x.endswith(("em", "ami")):  # „ważnego maila”: to był opis maila; „oferty mailem”: nie był
                wynik = [[]]
            zbiera = zbiera and x.endswith(("em", "ami"))
        elif x in _ROZDZIELA:
            wynik.append([])
        elif zbiera and x not in _BEZ_TRESCI and not x.isdigit() and not x.endswith("om"):
            wynik[-1] += [] if _TYLKO_POSTAC.match(x) or len(x) < 4 else [x]
    return tuple(dict.fromkeys(" ".join(x) for x in wynik if x))


def _nazwy_tematow(czesci: list[list[str]]) -> tuple[str, ...]:
    """Skrótu („HR”) nie umiemy znaleźć w treści, więc przy nim nie zawężamy: cofnięcie obejmuje wszystko jak bez tematu."""
    czesci = [c for c in czesci if c]
    return tuple(" ".join(c) for c in czesci) if all(any(len(x) > 3 for x in c) for c in czesci) else ()


def po_pytaj(reszta: str, przed: str = "") -> tuple[str, tuple[str, ...]]:
    """„Pytaj mnie” + `reszta`, a gdy tam nic nie ma, to `przed` z tego samego zdania: „zanim coś usuniesz, pytaj mnie”."""
    fraza = CZESC.split(GRANICA.split(reszta)[0].lstrip(" ,"))
    s = slowa(fraza[0])
    while s and s[0] in _WYPELNIACZ:
        s = s[1:]
    co: tuple[str, tuple[str, ...]] = (WSZYSTKO, ())
    if s and s[0] in _WSTEP:
        co = ocen(" ".join(s[1:]))
        if s[0] in _WARUNEK and co[0] == RZECZ:
            return OBOK, co[1]  # „pytaj mnie, jeśli czegoś brakuje”: pytanie o samą pracę
    elif s and len(fraza) == 1 and _WYSYLKI.match(s[0]):
        co = WYSYLKA, ()
    if co[0] == WSZYSTKO and len(fraza) > 1 and not s:  # „pytaj mnie, zanim coś usuniesz”
        return po_pytaj(fraza[1], przed)
    if co[0] == WSZYSTKO:
        zdanie = GRANICA.split(przed)[-1]
        for czesc in reversed(CZESC.split(zdanie)):
            p = slowa(czesc)
            while p and p[0] in _WYPELNIACZ | {"a", "i", "and", "od"}:
                p = p[1:]
            if p and p[0] in _WSTEP:
                z_przodu = ocen(" ".join(p[1:]))
                if z_przodu[0] in (OBOK, WYSYLKA):
                    return z_przodu
    return co


def zdanie(tekst: str, od: int, do: int) -> str:
    return GRANICA.split(tekst[max(0, od - ZASIEG) : od])[-1] + tekst[od:do] + GRANICA.split(tekst[do : do + ZASIEG])[0]


def czesc(tekst: str, od: int, do: int) -> str:
    przed = CZESC.split(GRANICA.split(tekst[max(0, od - ZASIEG) : od])[-1])[-1]
    return przed + tekst[od:do] + CZESC.split(GRANICA.split(tekst[do : do + ZASIEG])[0])[0]


def po_zgodzie(reszta: str) -> tuple[str, tuple[str, ...]]:
    """„Cofam zgodę” + `reszta`: „na maile”, „for posting”, „na usuwanie plików”."""
    s = slowa(CZESC.split(GRANICA.split(reszta)[0])[0])
    return ocen(" ".join(s[1:])) if s and s[0] in {"na", "do", "w", "for", "to", "on", "about"} else (WSZYSTKO, ())


def pasuje(tresc: tuple[str, ...], opis: str) -> bool:
    """Czy nazwana rzecz jest w opisie zgody, w dowolnej odmianie: „raportem” i „#raporty”."""
    znane = [x for x in slowa(opis) if len(x) > 3]
    return any(_wspolny(a, b) >= max(4, min(len(a), len(b)) - 3) for a in tresc if len(a) > 3 for b in znane)


def _wspolny(a: str, b: str) -> int:
    return next((i for i, (x, y) in enumerate(zip(a, b, strict=False)) if x != y), min(len(a), len(b)))
