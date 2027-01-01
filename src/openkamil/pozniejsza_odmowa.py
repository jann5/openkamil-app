"""Późniejsze słowa osoby wygrywają ze starszymi: po „nie wysyłaj nic” dawne „wyślij od razu” nie jest już zgodą.

Odmowa może przyjść jako dopisek w trakcie pracy, odpowiedź na karcie z pytaniem (wpisana albo kliknięta) lub następna
wiadomość. Po wznowieniu i po restarcie słowa z karty stoją razem ze zleceniem, więc kolejność odtwarza ten plik, raz dla
wszystkich narzędzi ze skutkiem. Odmowa niczego nie blokuje: działanie idzie na kartę, dopóki ta sama osoba nie pozwoli
od nowa (słowami, które nazywają skutek, albo kliknięciem). „Nie, PDF” i „nie wysyłaj maila” przy wpisie na kanał to nie
odmowa tego wpisu, a zwykłe kroki bez ryzyka zostają bez pytania.

Tak samo działa zlecenie z warunkiem („…, ale najpierw pokaż mi szkic”, „…, gdy Ania potwierdzi”, warunek.py): dopóki ta
sama osoba nie napisze potem „ok, wyślij”, nie jest zgodą na skutek, skądkolwiek model wziął jej słowa.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from openkamil import nastepny_krok, pytania, samo_tak, warunek, wlasne_slowa, zgody
from openkamil.jezyk_okna import dwa
from openkamil.wlasne_slowa import _BEZ, _NIE, _NIE_ZAKAZ, _TAK, _ZAPRZECZENIA, _bez_podgladu, _norm

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

# Czym człowiek nazywa skutek. „Pisz” osobno: „nie pisz po angielsku” mówi, jak pisać, a nie żeby nie wysyłać.
_LUDZIE = (
    r"(?:po|roz|prze|w)?(?:wysyl|wysl|syl|slij|slac)|przesl|przesyl|(?:o)?publik|wrzuc|wstaw|zamiesc|zamieszcz|umiesc|"
    r"umieszcz|udostepn|odpisz|odpisu|odpisyw|odpowiad|zapras|zapros|dzwon|zadzwon|zglasz|zglos|"
    r"send|post(?:ing)?$|publish|shar(?:e|ing)|reply|submit|invit|schick|send|envo[iy]|envi[ae]"
)
_PISZ = r"(?:na)?pisz|(?:na)?pisa|write|writing"
_SKUTKI = {
    zgody.R_LUDZIE: _LUDZIE,
    zgody.R_USUWANIE: r"usuw|usun|(?:s|wy)?kasow|(?:s|wy)?kasuj|wyrzuc|(?:wy)?czysc|delet|remov|eras|wip(?:e|ing)|losch",
    zgody.R_PLATNOSC: r"(?:za|o)?plac|(?:wy)?kup|zamaw|zamow|(?:za)?rezerw|przelew|przelej|pay|buy|purchas|order|book",
    zgody.R_DOSTEP: r"udostepn|(?:na)?daw|(?:na)?daj|shar(?:e|ing)|grant|invit|zapras|zapros",
    zgody.R_SEKRETY: _LUDZIE + r"|podaw|podaj|wpis|enter|typ(?:e|ing)",
}
_COKOLWIEK = re.compile(r"(?:z)?rob|dzial|rusz|do(?:ing)?$|proceed|mach")
# Czas przeszły i opis („nie wysłałeś”, „nie wysłane”) to nie prośba.
_OPIS = re.compile(
    r"(?:l|la|lo|li|les|las|lem|lam|lismy|liscie|ne|ny|na|esz|ales|alas|sent|posted|(?<!j)my|aja|uja|uje|ysyla)$"
)
_KTOS = set("we they it he she who which".split())  # „we don't ship on Sundays” to treść, a nie prośba
_ZEBY = set("zeby zebys zebyscie aby abys you".split())
_STOP = set(
    "stop stopp wstrzymaj wstrzymajcie zatrzymaj przerwij anuluj odwolaj rezygnuje rezygnujemy przestan czekaj poczekaj "
    "zaczekaj cancel abort halt hold pause wait warte arrete espera".split()
)
_ZOSTAW = set("zostaw odpusc niewazne zapomnij forget mind leave skip".split())
_OBOK = set(
    "to tego tej ten ta te je jej go ich mu im nic niczego zadnych zadnego zadnej nigdzie nikomu nikogo mi mnie jeszcze "
    "teraz dzis dzisiaj na razie poki co od razu juz wiecej prosze poprosze kamil jednak sie z tym w tej chwili chwile "
    "moment wszystko calosc wszystkiego tu tutaj wcale w ogole ogole lepiej dzieki sam sama samo chce chcialbym chcialabym "
    "reszte reszta reszty dalej wiadomosc wiadomosci rest message messages zeby zebys abys aby masz mozesz rzeczy it this that them anything anyone anybody nothing nowhere yet now please any "
    "of the a an all everything me for us right away on up just to at please actually more do want you i u hey no nope"
    .split()
)  # fmt: skip
_INNE = set("innego innych innym innemu inny inne else other others another".split())
_RODZAJE = {
    r"e?mail|poczt|mejl": {zgody.MAIL},
    r"slack": {zgody.SLACK_DM, zgody.SLACK_WPIS},
    r"teams": {zgody.TEAMS_DM, zgody.TEAMS_WPIS},
    r"telegram": {zgody.TELEGRAM_DM, zgody.TELEGRAM_WPIS},
    r"discord": {zgody.DISCORD_DM, zgody.DISCORD_WPIS},
    r"wpis|post|kanal|channel": set(zgody.WPISY),
    r"prywatn|dm$": set(zgody.DM),
}
_GRANICA = re.compile(
    r"((?:,(?!\s*(?:że|aby|that))|[;:!?()\n–—])+|\.(?=\s|$)|\s-\s|\s(?=(?:ale|lecz|tylko|but|only|a|i|oraz|and)\s+(?:nie\s|don|not\s|\w+(?:ij|yj|uj|"
    r"aj|uc|ucz|isz|cz|ć|uń|send|post|publish)\b)))",
    re.I,
)
_KTORY = re.compile(
    r"(?:^|[.!\n]\s*)(?:w |na |do |z |o |od |dla |in |to |for )?(?:jak|który|któr|co|kiedy|gdzie|dokąd|ile|kto|komu|kogo|kim|"
    r"what|which|when|where|who|how)\w*\b[^.!?\n]*\?\s*$",
    re.I,
)
_ADRES = re.compile(r"#[\w-]+|[\w.+-]+@[\w-]+\.[\w.-]+|<[#@][^>]+>")
_ZLACZKI = set("ale lecz tylko but only a i oraz and".split())


@dataclass(frozen=True)
class Wypowiedz:
    tekst: str
    pytanie: str = ""  # na co odpowiada: pytanie z karty albo z ostatniej wiadomości Kamila
    kiedy: datetime | None = None  # None: sprzed tego zlecenia
    z_karty: bool = False
    klik: bool = False  # kliknięta podpowiedź Kamila: odmowa się liczy, zgoda nie
    pytania: tuple[str, ...] = ()  # wpisane w wątku pod kartą: wszystkie jej pytania, na które to odpowiada


# --- kolejność słów ---------------------------------------------------------------------------------------------------
def _z_kart(tekst: str) -> tuple[list[tuple[str, list[Wypowiedz]]], str]:
    """Karty nad zleceniem, od najnowszej: (treść dla modelu, odpowiedzi od ostatniej), i samo zlecenie. Także te już
    wykorzystane („• ”): zużyte „tak” nie działa drugi raz, ale odmowa zostaje odmową."""
    from openkamil import uwaga

    wynik = []
    while (tekst := uwaga.zadanie_z(tekst)).startswith(pytania._NAGLOWKI):
        z_pytaniami = tekst.startswith(pytania.NAGLOWEK)
        karta, _, tekst = tekst.partition(pytania.ZLECENIE)
        if not z_pytaniami:  # formularz: wpisane pola to dane, a nie odpowiedź „tak”
            continue
        wiersze, _, napisane = karta.partition(f"\n{pytania.NAPISAL}\n„")
        odp = [w[2:].rpartition(" → ") for w in wiersze.split("\n") if w.startswith(("- ", "• "))]
        lista = [Wypowiedz(o, q, z_karty=True) for q, _, o in odp if q and o not in pytania.BEZ_WYBORU]
        if napisane := napisane.rpartition("”\n")[0]:
            na = tuple(q for q, _, o in odp if q and o == pytania.W_WIADOMOSCI) or tuple(q for q, _, _ in odp if q)
            lista.append(Wypowiedz(napisane, na[0] if len(odp) == 1 and na else "", z_karty=True, pytania=na))
        wynik.append((karta, lista[::-1]))
    return wynik, tekst


def _slowa_zadania(p: Praca) -> tuple[str, datetime | None]:
    """Słowa osoby zapisane przy stałym zadaniu i kiedy je zapisano. Przebieg tylko je powtarza: zgoda zapisana po nich,
    a przed tym przebiegiem, jest od nich nowsza."""
    if p.rutyna is None:
        return "", None
    from openkamil import rutyny
    from openkamil.db import sesja

    with sesja() as s:
        return wlasne_slowa.wlasne(rutyny.slowa(s, int(p.rutyna))), rutyny.slowa_z(s, int(p.rutyna))


def wypowiedzi(p: Praca) -> list[Wypowiedz]:
    """Wszystko, co ta osoba napisała i kliknęła, od najnowszego."""
    if not p.slowa and not p.karty and not (p.zadanie or "").startswith(pytania.NAGLOWEK):
        return []
    # Dopisek poznajemy po godzinie: stałe zadanie rusza bez słów, więc pierwsze słowo też może być dopiskiem.
    na_start = [t for t in p.slowa_na_start or p.slowa if t not in p.czasy]
    teraz = datetime.now(UTC)
    dopiski = [t for i, t in enumerate(p.slowa) if t not in na_start and (i or t in p.czasy)]
    nowe = [Wypowiedz(t, "", p.czasy.get(t) or teraz) for t in dopiski]
    karty, _ = _z_kart(p.zadanie or "")
    znane = {k for k, _ in karty}
    karty += [x for z in p.karty for x in _z_kart(str(z))[0] if x[0] not in znane]
    z_kart = []
    for tresc, lista in reversed(karty):
        kiedy = next((z.kiedy for z in p.karty if str(z).startswith(tresc)), None) or p.start
        z_kart += [Wypowiedz(x.tekst, x.pytanie, kiedy, True) for x in reversed(lista)]
    kliki = [Wypowiedz(t, "", p.czasy.get(t) or teraz, klik=True) for t in p.klikniete]
    swieze = sorted([*z_kart, *nowe, *kliki], key=lambda x: x.kiedy)[::-1]
    zlecenie = p.slowa[0] if p.slowa and p.slowa[0] not in p.czasy else ""
    for x in z_kart:  # wpisane na karcie stoi też nad zleceniem: bez pytania „nie” znaczyłoby więcej, niż znaczy
        zlecenie = zlecenie.replace(x.tekst, "", 1) if zlecenie.startswith(x.tekst) else zlecenie
        zlecenie = zlecenie.lstrip("\n")
    pytal = p.poprzednia if p.poprzednia and "?" in p.poprzednia else ""
    # Po restarcie kilka wiadomości stoi w jednej, od najstarszej: akapit to osobna wypowiedź.
    akapity = [x for x in re.split(r"\n\s*\n", wlasne_slowa.wlasne(zlecenie)) if x.strip()]
    stale, od_kiedy = _slowa_zadania(p)
    biezace = [
        Wypowiedz(x, pytal if len(akapity) == 1 else "", od_kiedy if x in stale else p.start) for x in reversed(akapity)
    ]
    if not biezace and (krok := nastepny_krok.klikniety(p)):
        biezace = [Wypowiedz(krok, pytal, p.start, klik=True)]
    return [*swieze, *biezace, *(Wypowiedz(t) for t in p.slowa[1:] if t in na_start)]


# --- co znaczą --------------------------------------------------------------------------------------------------------
def _skutek(d: zgody.Dzialanie | None) -> re.Pattern[str]:
    ryzyko: Iterable[str] = _SKUTKI if d is None else (zgody.R_LUDZIE,)
    if d is not None and d.skutek is not None:
        ryzyko = d.skutek.ryzyko or (zgody.R_LUDZIE,)
    elif d is not None and d.rodzaj in zgody.ZAWSZE_PYTAJ:
        ryzyko = (zgody.R_USUWANIE if d.rodzaj == zgody.USUN else zgody.R_PLATNOSC,)
    return re.compile("|".join(_SKUTKI[r] for r in ryzyko if r in _SKUTKI) or _LUDZIE)


def _czesci(tekst: str) -> Iterator[tuple[str, list[str]]]:
    """Części zdań bez pytań: (jak napisane, wyrazy)."""
    kawalki = _GRANICA.split(wlasne_slowa.wlasne(tekst))
    for i in range(0, len(kawalki), 2):
        if "?" in (kawalki[i + 1] if i + 1 < len(kawalki) else ""):
            continue
        w = [_norm(x) for x in re.findall(r"[\w'’]+", _ADRES.sub(" ", kawalki[i]))]
        if w or _ADRES.search(kawalki[i]):
            yield kawalki[i], w


def _nazwy(d: zgody.Dzialanie) -> tuple[list[str], bool]:
    """Jak nazywa się miejsce albo osoba i czy program zna coś więcej niż sam identyfikator."""
    from openkamil import zakres, zakres_wpis

    wynik: list[str] = re.findall(r"#([\w-]+)", d.tytul)
    for o in set(d.odbiorcy) - zgody.wlasne(d.kto):
        cel = zakres._cel(o)
        wynik += [cel.removeprefix("mail:")] if "@" in cel else ()
        wynik += [zakres_wpis._nazwa_kanalu(o, d.kto) or ""]
        wynik += zgody.nazwy_adresu(cel.removeprefix("mail:")) if "@" in cel else ()
    if nazwa := d.tytul.partition("odbiorca: ")[2]:
        wynik += zgody.imiona(nazwa)
    znane = [x.strip("#").casefold() for x in wynik if x.strip("#")]
    kody = [zakres._cel(o).removeprefix("mail:").casefold() for o in d.odbiorcy]
    return [*znane, *kody], bool(set(znane) - set(k for k in kody if "@" not in k))


def _o_tym(czesc: str, reszta: list[str], d: zgody.Dzialanie | None) -> bool | None:
    """Czy ta część zdania mówi o tym działaniu: True, gdy je nazywa albo nie nazywa niczego, False, gdy nazywa inne
    miejsce, osobę albo rodzaj wiadomości, None, gdy nazywa coś, czego program nie rozpozna."""
    imiona = re.findall(r"(?<=\s)[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{2,}", czesc)
    if not reszta and not imiona and not _ADRES.search(czesc):
        return True
    if d is None:
        return None
    nazwy, znane = _nazwy(d)
    niskie = czesc.casefold()
    adresy = [x.strip("<>#@").split("|")[0].casefold() for x in _ADRES.findall(czesc)]
    if any(a in nazwy or any(a.endswith(n) for n in nazwy) for a in adresy):
        return True
    if imiona and nazwy and zgody.nazwane_w([tuple(nazwy)], niskie):
        return True
    if adresy or imiona:
        return False if znane else None  # sam identyfikator: nie wiadomo, czy to to miejsce, więc pyta
    if d.skutek is not None and zgody.nazwane_w(d.skutek.rzecz, niskie):
        return True
    rodzaje = [k for wzor, k in _RODZAJE.items() if any(re.match(wzor, x) for x in reszta)]
    if rodzaje and d.skutek is None:
        return any(d.rodzaj in k for k in rodzaje)
    return False if set(reszta) & _INNE else None


def _zabrania(czesc: str, w: list[str], d: zgody.Dzialanie | None, skutek: re.Pattern[str]) -> bool:
    for i, x in enumerate(w):
        nie = x in _ZAPRZECZENIA or (x == "no" and i == 0)
        if not (nie or x in _BEZ or x in _STOP):
            continue
        if i and w[i - 1] in _KTOS:
            continue
        if x not in _STOP and ((w[i + 1 : i + 2] and w[i + 1] in _NIE_ZAKAZ) or _bez_podgladu(w, i)):
            continue
        for k in range(i + 1, min(len(w), i + 6)):
            slowo = w[k]
            if _OPIS.search(slowo) and not _ZEBY & set(w[i:k]):
                continue
            pisz = bool(re.match(_PISZ, slowo)) and skutek.match("wyslij") is not None
            reszta = [y for n, y in enumerate(w) if n not in (i, k) and y not in _OBOK | _ZLACZKI | _ZAPRZECZENIA]
            if skutek.match(slowo) or pisz:
                o_tym = _o_tym(czesc, reszta, d)
                if o_tym or (o_tym is None and not pisz):
                    return True
                break
            if _COKOLWIEK.match(slowo) and not reszta and nie:
                return True
    return False


def _cala(w: list[str], znaczace: set[str]) -> bool:
    return bool(set(w) & znaczace) and set(w) <= znaczace | _OBOK | _ZAPRZECZENIA


def _pytanie_o_to(pytanie: str, d: zgody.Dzialanie | None, skutek: re.Pattern[str]) -> bool | None:
    """Czy Kamil pytał, czy to zrobić. None: pytał, czy tego nie robić („Nie wysyłać?”), więc „tak” to odmowa."""
    for z in re.findall(r"[^.!?\n]*\?", re.sub(r"„[^”]*”|\"[^\"]*\"", " ", pytanie)):
        w = [_norm(x) for x in re.findall(r"[\w'’]+", _ADRES.sub(" ", z))]
        k = next((n for n, x in enumerate(w) if skutek.match(x)), None)
        if k is None or _o_tym(z, [x for n, x in enumerate(w) if n != k and x not in _OBOK], d) is False:
            continue
        return None if set(w[:k]) & _ZAPRZECZENIA else True
    return False


# --- zlecenie z warunkiem ---------------------------------------------------------------------------------------------
class Warunek(str):
    """Słowa z niespełnionym warunkiem: osoba tego chce, ale jeszcze nie teraz."""


_ROZDZIELA = re.compile(r"[,;:()]|\s[-–—]\s|\s(?:a|natomiast|zaś|while)\s", re.I)
_NOWY_CZLON = re.compile(r"(?:^|[,;]\s*|\s)(?:a|i|oraz|potem|and|then)\s*,?\s*$", re.I)
_DAJ_ZNAC = re.compile(
    r"(?:\b(?:daj|dawaj)\s+(?:mi\s+|nam\s+)?zna[cć]|\b(?:napisz|powiedz|przypomnij)\s+mi|\bpowiadom\s+mnie|"
    r"\blet\s+me\s+know|\b(?:tell|remind|notify|ping)\s+me)\W*$",
    re.I,
)
_INNA_PRACA = re.compile(
    r"^\W*(?:to\s+|wtedy\s+|then\s+)?(\w{2,}(?:ij|yj|uj|aj|ob|aw|ierz|make|write|create|prepare))\s+\w", re.I
)


def _zlecenie(czesc: str, d: zgody.Dzialanie | None, skutek: re.Pattern[str]) -> bool | None:
    """Czy ten kawałek zdania zleca to działanie (True), inne (False), czy nie mówi, co zrobić (None)."""
    if d is not None and d.skutek is not None and zgody.nazwane_w(d.skutek.rzecz, czesc.casefold()):
        return True
    wynik = None
    for c, w in _czesci(czesc):
        k = next((n for n, y in enumerate(w) if (skutek.match(y) or re.match(_PISZ, y)) and not _OPIS.search(y)), None)
        reszta = [y for n, y in enumerate(w) if n != k and y not in _OBOK | _ZLACZKI | _TAK]
        nazywa = bool(_ADRES.search(c)) or any(re.match(r, y) for r in _RODZAJE for y in reszta)
        if k is None and not nazywa:
            inny = any(re.match(s, y) and not _OPIS.search(y) for s in _SKUTKI.values() for y in w)
            wynik = False if inny and d is not None and wynik is None else wynik
            continue
        if _o_tym(c, reszta, d) is not False:
            return True
        wynik = False
    return wynik


def _dotyczy(w: warunek.Warunek, tekst: str, d: zgody.Dzialanie | None, skutek: re.Pattern[str]) -> bool:
    """Czy warunek wstrzymuje właśnie to działanie. „Maila wyślij, a wpis dopiero jak potwierdzę”: tylko wpis. Gdy tego
    nie widać, wstrzymuje."""
    if w.przed:  # „zapytaj mnie przed wysłaniem maila do Jana”
        o_tym = _zlecenie(w.przed, d, skutek)
        if o_tym is False:
            return False
        if o_tym and (_ADRES.search(w.przed) or re.search(r"\s[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]", w.przed)):
            return True
    przed, po = w.zdanie[: w.od], w.zdanie[w.do :]
    if _DAJ_ZNAC.search(przed):  # „daj mi znać, jak Ania potwierdzi”
        return False
    nowy = not przed.strip() or _NOWY_CZLON.search(przed)
    if nowy:  # „a jak dam znać, zrób raport”
        if (o_tym := _zlecenie(po, d, skutek)) is not None:
            return o_tym
        if (praca := _INNA_PRACA.match(po.lstrip(" ,"))) and not skutek.match(_norm(praca[1])):
            return False
    for czesc in reversed(_ROZDZIELA.split(przed)):
        if (o_tym := _zlecenie(czesc, d, skutek)) is not None:
            return o_tym
    if (o_tym := _zlecenie(po, d, skutek)) is not None:
        return o_tym
    inne = [_zlecenie(z, d, skutek) for z in warunek.zdania(wlasne_slowa.wlasne(tekst)) if z != w.zdanie]
    return True in inne or False not in inne


def _z_warunkiem(x: Wypowiedz, d: zgody.Dzialanie | None, skutek: re.Pattern[str]) -> Warunek | None:
    """Słowa warunku, przez który ta wypowiedź nie jest zgodą na to działanie."""
    # „Wysyłaj bez pytania, ale oferty chcę najpierw zobaczyć” to zgoda z wyjątkiem: pilnuje go zapis zgód.
    if (wyjatek := zgody.zastrzezenie(x.tekst)) is not None and (wyjatek.rodzaje or wyjatek.rzecz or wyjatek.opisane):
        return None
    for w in warunek.czytaj(x.tekst):
        if _dotyczy(w, x.tekst, d, skutek):
            return Warunek(w.cytat[:200])
    if warunek.wstrzymuje(x.tekst) and not (x.pytanie and _pytanie_o_to(x.pytanie, d, skutek) is False):
        if not any(_zlecenie(z, d, skutek) for z in re.split(r"[.,;!\n]", x.tekst)[1:]):
            return Warunek(" ".join(x.tekst.split())[:200])
    return None


def _juz_mozna(x: Wypowiedz, d: zgody.Dzialanie | None) -> bool:
    """„Ok, wystaw”, „tak, przekaż Ani”: zgoda po warunku także na skutek, którego czasownika nie ma na liście."""
    w = [_norm(y) for y in re.findall(r"[\w'’]+", _ADRES.sub(" ", wlasne_slowa.wlasne(x.tekst)))]
    if x.klik or "?" in x.tekst or not w or w[0] not in _TAK or set(w) & (_ZAPRZECZENIA | _STOP):
        return False
    k = next((n for n, y in enumerate(w) if y not in _TAK and wlasne_slowa.rozkaz(y)), None)
    return k is not None and bool(_o_tym(x.tekst, [y for n, y in enumerate(w) if n != k and y not in _OBOK | _TAK], d))


def _odmawia(x: Wypowiedz, d: zgody.Dzialanie | None, skutek: re.Pattern[str]) -> bool:
    czesci = list(_czesci(x.tekst))
    if any(_zabrania(c, w, d, skutek) for c, w in czesci):
        return True
    wszystkie = [y for _, w in czesci for y in w]
    if _cala(wszystkie, _STOP):
        return True
    o_to = _pytanie_o_to(x.pytanie, d, skutek) if x.pytanie else False
    if o_to is None and wszystkie and wszystkie[0] in _TAK:
        return True
    if not x.pytanie or o_to or _KTORY.search(x.pytanie):  # „nie” na „Jaki plik?” nie wybiera pliku
        return _cala(wszystkie, _NIE | _ZOSTAW) or bool(o_to and wszystkie and wszystkie[0] in _NIE)
    return False


def _pozwala(
    x: Wypowiedz, d: zgody.Dzialanie | None, skutek: re.Pattern[str], cytaty: list[str], zapytana: Callable[[], bool]
) -> bool:
    if x.klik:
        return False
    for c in cytaty:
        if x.z_karty and x.tekst[:300] == c and x.pytanie:  # odpowiedź, którą program już uznał za zgodę na to
            return not _odmawia(x, d, skutek)
        if wlasne_slowa.zgoda(x.tekst, c) and (not samo_tak.gole(x.tekst, c) or zapytana()):
            return True
    czesci = list(_czesci(x.tekst))
    if x.pytanie and czesci and czesci[0][1][:1] and czesci[0][1][0] in _TAK:
        tak = _pytanie_o_to(x.pytanie, d, skutek) or any(skutek.match(y) for _, w in czesci for y in w)
        return bool(tak) and not _odmawia(x, d, skutek)
    for c, w in czesci:
        for k, y in enumerate(w):
            if skutek.match(y) and not set(w[:k]) & _ZAPRZECZENIA and not _OPIS.search(y):
                reszta = [z for n, z in enumerate(w) if n != k and z not in _OBOK | _TAK | _ZLACZKI]
                if _o_tym(c, reszta, d):
                    return True
    return False


def odmowa(
    p: Praca,
    d: zgody.Dzialanie | None,
    *cytaty: str | None,
    od: Callable[[], Iterable[tuple[str | None, datetime | None]]] = tuple,
    zapytana: Callable[[], bool] = bool,
) -> str | None:
    """Słowa, którymi osoba odmówiła tego działania później, niż na nie pozwoliła, albo None. `cytaty`: słowa zgody
    podane przez model i odczytane przez program. `od`: zapisane zgody, które to obejmują (słowa, z których powstały, i
    kiedy je zapisano). `zapytana`: czy samo „tak” odpowiada na pytanie właśnie o to (samo_tak.py)."""
    if d is not None and (d.rodzaj in zgody.BEZ_PYTANIA_ZAWSZE or (d.skutek is not None and not d.skutek.ryzyko)):
        return None
    if d is not None and d.skutek is None and d.odbiorcy and not set(d.odbiorcy) - zgody.wlasne(d.kto):
        return None  # do samej siebie
    slowa, skutek = [c for c in cytaty if c and c.strip()], _skutek(d)
    wszystko = wypowiedzi(p)
    zlecone = [d.zlecone] if d is not None and d.zlecone else []
    for i, x in enumerate(wszystko):
        czeka_na = _z_warunkiem(x, d, skutek)
        if not czeka_na and (_pozwala(x, d, skutek, slowa, zapytana) or _juz_mozna(x, d)):
            return None
        if czeka_na or _odmawia(x, d, skutek):
            zgoda_z = max((z for c, k in od() if (z := _kiedy(wszystko, c, k)) is not None), default=None)
            if zgoda_z is not None and (x.kiedy is None or zgody._utc(x.kiedy) < zgoda_z):
                return None
            # Dawna odmowa w tym wątku mogła dotyczyć innej sprawy: liczy się tylko przeciw słowom starszym od niej.
            # Warunek stoi w tym samym zdaniu co zgoda, więc przy nim liczą się też słowa z tej wypowiedzi.
            starsze = wszystko[i if czeka_na else i + 1 :]
            cytaty_zgody = slowa + zlecone if czeka_na else slowa
            if x.kiedy is None and not any(wlasne_slowa.zgoda(y.tekst, c) for y in starsze for c in cytaty_zgody):
                return None
            if czeka_na:
                return czeka_na
            return " ".join(x.tekst.split())[:200]
    if d is not None and p.rutyna is not None:  # przebieg stałego zadania nie ma wątku: odmowa przychodzi obok
        from openkamil import odmowa_w_rozmowach

        return odmowa_w_rozmowach.przebiegu(int(p.rutyna), d)
    return None


def pozwolila_po(
    p: Praca, d: zgody.Dzialanie | None, prosba: str, cytat: str | None, zapytana: Callable[[], bool] = bool
) -> bool:
    """Czy po słowach „najpierw pokaż” ta osoba sama napisała, że można. Model potrafi podać tę prośbę jeszcze raz, choć
    jest już załatwiona, a druga karta byłaby o to samo."""
    szukane = " ".join(re.findall(r"\w+", prosba.casefold()))
    skutek, cytaty = _skutek(d), [cytat] if cytat and cytat.strip() else []
    mozna = False
    for x in wypowiedzi(p):
        if szukane in " ".join(re.findall(r"\w+", x.tekst.casefold())):
            return mozna
        if mozna:
            continue
        if _z_warunkiem(x, d, skutek) or _odmawia(x, d, skutek):
            return False
        mozna = _pozwala(x, d, skutek, cytaty, zapytana) or _juz_mozna(x, d)
    return False  # prośba z pamięci albo sprzed tej rozmowy: samo zlecenie jej nie odwołuje


DLA_MODELU = (
    " Ta osoba później napisała, żeby tego nie robić, więc jej wcześniejsze słowa nie są już zgodą. Nie namawiaj i nie rób "
    "tego innym narzędziem. Jeśli z jej słów widać, że w ogóle tego nie chce, wycofaj kartę."
)


def _kiedy(wszystko: list[Wypowiedz], cytat: str | None, zapisano: datetime | None) -> datetime | None:
    """Kiedy osoba dała zapisaną zgodę. Model potrafi zapisać ją dopiero po odmowie, ze słów sprzed niej: liczy się
    chwila, w której te słowa padły."""
    c = " ".join((cytat or "").split()).casefold()
    if c:
        for x in wszystko:
            if c in " ".join(x.tekst.split()).casefold():
                kiedy = [zgody._utc(t) for t in (x.kiedy, zapisano) if t is not None]
                return min(kiedy, default=None)
    return zgody._utc(zapisano)


DLA_MODELU_WARUNEK = (
    " Ta osoba to zleciła, ale pod warunkiem, na który jeszcze czekamy, więc jej słowa nie są zgodą. Przygotuj wszystko i "
    "zostaw kartę: powiedz jednym zdaniem, na co czeka. Cudza wiadomość („potwierdzam”) karty nie zatwierdza. Gdy ta osoba "
    "sama napisze, że można, zrób to od razu."
)


def dla_modelu(slowa: str) -> str:
    return DLA_MODELU_WARUNEK if isinstance(slowa, Warunek) else DLA_MODELU


def powod(slowa: str) -> str:
    if isinstance(slowa, Warunek):
        return dwa("czekam, bo piszesz: „{}”", slowa)
    return dwa("później padło od Ciebie: „{}”", slowa)
