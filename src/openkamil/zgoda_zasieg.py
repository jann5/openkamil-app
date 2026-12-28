"""Czego naprawdę dotyczą słowa zgody: tego kanału, osoby, adresu, strony, folderu, kalendarza albo programu.

„Nie pytaj mnie o wpisy na #proba” to zgoda na jeden kanał. Nie mówi nic o #social, choć oba wpisy robi to samo
narzędzie. Zgoda, która nikogo ani niczego nie wymienia („nie pytaj o nic”), dotyczy wszystkiego, przy czym stoi."""

from __future__ import annotations

import os
import re
from collections.abc import Collection, Iterable
from typing import Any

from openkamil import wlasne_slowa, zakres_strona, zgody
from openkamil.cofniecie_o_czym import slowa as _slowa_bez_ogonkow
from openkamil.jezyk_okna import dwa, z_przekladem

# --- do kogo ----------------------------------------------------------------------------------------------------------
_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_WZMIANKA = re.compile(r"<[#@!]([^>|\s]+)(?:\|([^>]*))?>|(?<![\w&/#])#([^\W\d_][\w-]*)")


_KANAL_SLOWEM = re.compile(r"\b(?:kana[łl]\w*|channel)\s+([„”\"'«]?)([^\W_][\w-]*)", re.I)
_KANAL_SLOWEM_EN = re.compile(r"\b(?:in|on|to)\s+(?:the\s+)?([„”\"'«]?)([^\W_][\w-]*)[”\"'»]?\s+channel\b", re.I)


def _nazwa_kanalu(m: re.Match[str], znane: Collection[str]) -> bool:
    nazwa = m.group(2)
    pewna = nazwa.casefold() in znane or m.group(1) or re.search(r"[^\W\d_][\w]*-\w|\w-?\d", nazwa)
    return bool(pewna) and nazwa[:1].isalpha()


def _z_kanalami(tekst: str) -> str:
    """„na kanale oferty” to „na #oferty”, gdy taki kanał jest albo słowo wygląda na nazwę („proba-b8”, w cudzysłowie).
    Inaczej („na kanale firmowym”) zostaje, jak było: prośba, która trafia w nieistniejący kanał, pilnowałaby niczego."""
    from openkamil.kanaly import slack_wpis

    znane = {x.casefold() for x in slack_wpis._nazwy.values()}

    def zamien(m: re.Match[str]) -> str:
        return f" #{m.group(2)} " if _nazwa_kanalu(m, znane) else m.group()

    return _KANAL_SLOWEM_EN.sub(zamien, _KANAL_SLOWEM.sub(zamien, tekst))


def _nazwani(tekst: str) -> tuple[set[str], set[str]]:
    """(kanały, osoby i adresy; strony) wpisane w tekście."""
    tekst = _z_kanalami(tekst)
    ludzie = {m.casefold() for m in _MAIL.findall(tekst)}
    for numer, nazwa, sama in _WZMIANKA.findall(_MAIL.sub(" ", tekst)):
        ludzie |= {x.lstrip("#@").casefold() for x in (numer, nazwa, sama) if x}
    bez_wzmianek = _WZMIANKA.sub(" ", re.sub(r"<(https?://[^>|\s]+)(?:\|[^>]*)?>", r" \1 ", tekst))
    return ludzie, zakres_strona.z_tekstu(bez_wzmianek)


def nazwy(tytul: str) -> set[str]:
    """Jak karta nazywa to miejsce: „Wpis na #social” przy kanale, który działanie zna z numeru."""
    return _nazwani(tytul)[0]


def o_kim_innym(tekst: str, komu: Iterable[str], nazwy: Collection[str] = ()) -> bool:
    """Czy tekst wymienia odbiorców, a któregoś z `komu` wśród nich nie ma. `nazwy`: jak jeszcze nazywa się to miejsce
    („social” przy kanale znanym z numeru)."""
    ludzie, strony = _nazwani(tekst)
    inne = {x.lstrip("#").casefold() for x in nazwy if x}
    for o in komu:
        if o.startswith(zakres_strona.STRONA):
            if (strony or ludzie) and not zakres_strona.objeta(o, strony):
                return True
        elif ludzie and not ({o.rsplit(":", 1)[-1].lstrip("#").casefold()} | inne) & ludzie:
            return True
    return False


# --- gdzie ------------------------------------------------------------------------------------------------------------
_KONCOWKA = r"[„”\"'«]?([^\W_][\w.&-]*)"
_NAZWANY_FOLDER = re.compile(rf"\b(?:folder|katalog|podfolder)\w*\s+{_KONCOWKA}", re.I)
_NAZWANY_FOLDER_EN = re.compile(r"\b([\w&-]+)\s+(?:folder|directory)\b", re.I)
_SCIEZKA = re.compile(r"(?<![\w:/.])(~?/[^\s,;„”\"']+)")
_KALENDARZ = re.compile(r"\b(?:[Kk]alendarz\w*|[Cc]alendar)\s+[„”\"'«]?([A-ZĄĆĘŁŃÓŚŹŻ][\w-]*)")
_KALENDARZ_EN = re.compile(r"\b([A-Z][\w-]*)\s+calendar\b")
_NIE_NAZWA = frozenset(
    "na w we i oraz a ale z ze do bez od po o u to ten ta te tego tej tych moj moje moich mój nie tylko jest są "
    "in on at and or but without the a an this that my any every each new to of from "
    "niż poza oprócz prócz także też również nawet zwłaszcza szczególnie np inny innym innych inne każdym każdego "
    "jakimkolwiek żadnym than except outside besides also even especially other another whole entire".split()
)
# Foldery, które mają nazwę w każdym języku: „na pulpicie” i …/Desktop to to samo miejsce.
_ZNANE = (
    (re.compile(r"\b(?:pulpi\w+|biurku|desktop)\b", re.I), ("desktop", "pulpit", "biurko")),
    (re.compile(r"\b(?:w pobranych|folder\w* pobran\w+|downloads)\b", re.I), ("downloads", "pobrane")),
    (re.compile(r"\b(?:[Ww] Dokumentach|[Ff]older\w* [Dd]okument\w+|Documents)\b"), ("documents", "dokumenty")),
    (re.compile(r"\b(?:[Ww] Obrazach|[Ff]older\w* [Oo]braz\w+|Pictures)\b"), ("pictures", "obrazy")),
)
_POLA_SCIEZEK = frozenset({"plik", "cel", "sciezka", "zrodlo", "notatka", "folder"})
_PROGRAMY = (
    *("whatsapp", "signal", "messenger", "telegram", "discord", "slack", "teams", "imessage", "viber"),
    *("notion", "confluence"),
)


def _rzeczy(a: dict) -> list[dict]:
    """Pojedyncze zmiany z jednego wywołania: lista plików albo wydarzeń, a gdy jej nie ma, samo wywołanie."""
    listy = [x for k, v in a.items() if not k.startswith("_") and isinstance(v, list) for x in v if isinstance(x, dict)]
    return listy or [a]


def _jak(nazwa: str, slowo: str) -> bool:
    """„Faktury” i „w folderze Faktur”: ta sama nazwa z inną końcówką."""
    n, s = nazwa.casefold(), slowo.casefold()
    return n == s or (len(s) > 3 and n.startswith(s[: max(3, len(s) - 2)]))


def _w_folderze(sciezki: list[str], slowa: Collection[str], pelne: Collection[str]) -> bool:
    for x in sciezki:
        cale = os.path.normpath(os.path.expanduser(x)).casefold()
        if any(cale == f or cale.startswith(f.rstrip("/") + "/") for f in pelne):
            return True
        if any(_jak(c, s) for c in re.split(r"[/\\]", cale) for s in slowa):
            return True
    return False


def _foldery(tekst: str) -> tuple[set[str], set[str]]:
    slowa = {x for wzor, nazwy in _ZNANE if wzor.search(tekst) for x in nazwy}
    for wzor in (_NAZWANY_FOLDER, _NAZWANY_FOLDER_EN):
        slowa |= {x for x in wzor.findall(tekst) if x.casefold() not in _NIE_NAZWA}
    return slowa, {os.path.normpath(os.path.expanduser(x)).casefold() for x in _SCIEZKA.findall(tekst)}


def inne_miejsce(tekst: str, a: dict) -> str:
    """Rodzaj miejsca („folder”, „kalendarz”, „program”), które słowa zgody nazywają, a to działanie jest w innym.
    Pusty tekst: to samo miejsce, słowa żadnego nie nazywają albo z wywołania go nie widać."""
    slowa, pelne = _foldery(tekst)
    kalendarze = {x for w in (_KALENDARZ, _KALENDARZ_EN) for x in w.findall(tekst) if x.casefold() not in _NIE_NAZWA}
    programy = {x for x in _PROGRAMY if re.search(rf"\b{x}", tekst, re.I)}
    for x in _rzeczy(a):
        x = {**{k: v for k, v in a.items() if not isinstance(v, list | dict)}, **x}
        sciezki = [str(v) for k, v in x.items() if k in _POLA_SCIEZEK and isinstance(v, str) and v.strip()]
        if (slowa or pelne) and sciezki and not _w_folderze(sciezki, slowa, pelne):
            return "folder"
        if kalendarze and (k := str(x.get("kalendarz") or x.get("_domyslny") or "").strip()):
            if not any(_jak(k.split()[0], s) for s in kalendarze):
                return "kalendarz"
        if programy and (k := str(x.get("aplikacja") or x.get("usluga") or "").casefold()):
            if not any(s in k for s in programy):
                return "program"
    return ""


# --- „zawsze pytaj mnie przed wpisem na #social”: tylko tam ---------------------------------------------------------
KANAL, ADRES, OSOBA, FOLDER, KALENDARZ, PROGRAM = "#", "@", "osoba:", "folder:", "kalendarz:", "program:"
_DO_KOGO = re.compile(
    r"\b(?:do|dla|to|for)\s+(?:pan[ai]?\s+)?([A-ZĄĆĘŁŃÓŚŹŻ][\w-]*(?:\s+[A-ZĄĆĘŁŃÓŚŹŻ][\w-]*)?)", re.UNICODE
)
_NIE_OSOBA = frozenset(
    "slack slacka teams telegram telegrama discord discorda whatsapp whatsappa google gmail i".split()
)


def miejsca(tekst: str) -> tuple[str, ...]:
    """Kanały, adresy, strony, osoby, foldery, kalendarze i programy, które osoba nazwała, w zapisie do `w_miejscu`."""
    tekst = _z_kanalami(tekst)
    wynik = {ADRES + m.casefold() for m in _MAIL.findall(tekst)}
    for znak, numer, nazwa, sama in re.findall(
        r"<([#@!])([^>|\s]+)(?:\|([^>]*))?>|(?<![\w&/#])#([^\W\d_][\w-]*)", _MAIL.sub(" ", tekst)
    ):
        poczatek = OSOBA if znak in ("@", "!") else KANAL
        wynik |= {poczatek + x.lstrip("#@").casefold() for x in (numer, nazwa, sama) if x}
    wynik |= _nazwani(tekst)[1]
    osoby = [x for x in _DO_KOGO.findall(tekst) if x.split()[0].casefold() not in _NIE_OSOBA]
    wynik |= {OSOBA + x.casefold() for x in osoby}
    slowa, pelne = _foldery(re.sub(r"https?://\S+", " ", tekst))
    wynik |= {FOLDER + x.casefold() for x in (*slowa, *pelne)}
    wynik |= {KALENDARZ + x.casefold() for w in (_KALENDARZ, _KALENDARZ_EN) for x in w.findall(tekst)
              if x.casefold() not in _NIE_NAZWA}  # fmt: skip
    wynik |= {PROGRAM + x for x in _PROGRAMY if re.search(rf"\b{x}", tekst, re.I)}
    return tuple(sorted(wynik))


_RZECZOWE = (FOLDER, KALENDARZ, PROGRAM)


def miejsca_zgody(cytat: str) -> tuple[str, ...]:
    """Folder, kalendarz albo program, do którego osoba zawęziła zgodę. Kanały i adresy zgoda trzyma w odbiorcach."""
    return tuple(x for x in miejsca(_bez_wyjatkow(slowa_zgody(cytat))[0]) if x.startswith(_RZECZOWE))


def _bez_wyjatkow(tekst: str) -> tuple[str, list[str]]:
    """Słowa zgody bez „poza folderem Faktury” i osobno te wyjątki: wyłączone miejsce nie jest tym, na co osoba się
    zgodziła, a wyraz tuż przy nim („w plikach”) nic nie zawęża."""
    from openkamil import zgoda_wyjatek

    wyjatki = [f for c in zgoda_wyjatek.wyjatki(tekst, zgoda_jest=True) if (f := (c.zdanie or c.fraza).strip())]
    for f in wyjatki:
        tekst = tekst.replace(f, " ")
    return tekst, wyjatki


def wyjatki(cytat: str) -> list[str]:
    """Kawałki słów zgody, które coś z niej wyłączają: „poza folderem Faktury”, „ale w Confluence pytaj”."""
    return _bez_wyjatkow(cytat)[1]


def poza_miejscem(slowa: str, a: dict) -> bool:
    """Działanie jest w innym folderze, kalendarzu albo programie niż ten, do którego osoba zawęziła zgodę."""
    return bool(inne_miejsce(_bez_wyjatkow(slowa)[0], a))


def poza_zgoda(slowa: str, a: dict) -> bool:
    """Działanie jest w innym folderze, kalendarzu albo programie niż ten ze zgody, albo w tym, który osoba wyłączyła
    („poza folderem Faktury”). Gdy nie widać, czy to wyłączone miejsce, liczy się tak, jakby nim było."""
    zgoda, wyjatki = _bez_wyjatkow(slowa)
    wylaczone = (f for f in wyjatki if any(x.startswith(_RZECZOWE) for x in miejsca(f)))
    return bool(inne_miejsce(zgoda, a)) or any(not inne_miejsce(f, a) for f in wylaczone)


def _to_samo(szersze: str, wezsze: str) -> bool:
    if szersze == wezsze:
        return True
    a, b = (next((r, x.removeprefix(r)) for r in _RZECZOWE if x.startswith(r)) for x in (szersze, wezsze))
    if a[0] != b[0] or a[0] == PROGRAM:
        return False
    if "/" in b[1] and "/" in a[1]:
        return b[1].startswith(a[1].rstrip("/") + "/")
    return "/" not in a[1] + b[1] and (_jak(a[1], b[1]) or _jak(b[1], a[1]))


def zawiera(szersze: Collection[str], wezsze: Collection[str]) -> bool:
    """Czy pierwsze miejsca (puste: wszędzie) obejmują każde z drugich."""
    return not szersze or (bool(wezsze) and all(any(_to_samo(a, b) for a in szersze) for b in wezsze))


def nazwy_miejsc(cytat: str) -> list[dwa]:
    """Te same miejsca do opisu zgody, napisane tak, jak napisała je osoba: „folder Faktury”."""
    slowa, wynik = _bez_wyjatkow(slowa_zgody(cytat))[0], []
    for wzor, nazwy in _ZNANE:
        if wzor.search(slowa):
            wynik.append(dwa("folder {}", z_przekladem(nazwy[1].capitalize(), nazwy[0].capitalize())))
    for wzory, jak in (
        ((_NAZWANY_FOLDER, _NAZWANY_FOLDER_EN), "folder {}"),
        ((_KALENDARZ, _KALENDARZ_EN), "kalendarz {}"),
    ):
        wynik += [dwa(jak, x) for w in wzory for x in w.findall(slowa) if x.casefold() not in _NIE_NAZWA]
    wynik += [dwa("folder {}", x) for x in _SCIEZKA.findall(re.sub(r"https?://\S+", " ", slowa))]
    wynik += [dwa("{}", x.capitalize()) for x in _PROGRAMY if re.search(rf"\b{x}", slowa, re.I)]
    return list({str(x): x for x in wynik}.values())


def polozenie(tekst: str) -> list[tuple[int, int]]:
    """Gdzie w tekście stoją miejsca, które zna `miejsca`: (od, do) po kolei, bez powtórzeń."""
    from openkamil.kanaly import slack_wpis

    znane = {x.casefold() for x in slack_wpis._nazwy.values()}
    wynik = [m.span() for w in (_WZMIANKA, _MAIL, _SCIEZKA) for m in w.finditer(tekst)]
    wynik += [m.span() for m in re.finditer(r"<?(?:https?://|www\.)[^\s>]+>?", tekst)]
    wynik += [m.span() for m in zakres_strona._ADRES.finditer(tekst)]
    wynik += [m.span(2) for w in (_KANAL_SLOWEM, _KANAL_SLOWEM_EN) for m in w.finditer(tekst)
              if _nazwa_kanalu(m, znane)]  # fmt: skip
    wynik += [m.span(1) for m in _DO_KOGO.finditer(tekst) if m[1].split()[0].casefold() not in _NIE_OSOBA]
    for w in (_NAZWANY_FOLDER, _NAZWANY_FOLDER_EN, _KALENDARZ, _KALENDARZ_EN):
        wynik += [m.span(1) for m in w.finditer(tekst) if m[1].casefold() not in _NIE_NAZWA]
    wynik += [(m.start() + len(m[0]) - len(m[0].split()[-1]), m.end()) for w, _ in _ZNANE for m in w.finditer(tekst)]
    wynik += [m.span() for x in _PROGRAMY for m in re.finditer(rf"\b{x}\w*", tekst, re.I)]
    razem: list[tuple[int, int]] = []
    for od, do in sorted(wynik):
        if razem and od < razem[-1][1]:
            razem[-1] = (razem[-1][0], max(do, razem[-1][1]))
        else:
            razem.append((od, do))
    return razem


def _rdzen(imie: str) -> str:
    """„Ani”, „Kowalskiego”: początek, który zostaje w „ania@…” i „Kowalski”."""
    return imie[: 2 if len(imie) < 6 else max(3, len(imie) - 4)]


def _to_ta_osoba(imiona: str, gdzie: str, tresc: str) -> bool:
    """Kamil zna adres albo numer, a osoba podała imię. W razie wątpliwości lepiej uznać, że to ona, i zapytać."""
    rdzenie = [_rdzen(x) for x in _slowa_bez_ogonkow(imiona)]
    if any(x.startswith(r) for x in _slowa_bez_ogonkow(re.sub(r"\.\w{2,}\b(?!\.)", " ", gdzie)) for r in rdzenie):
        return True
    imiona_w_tresci = _slowa_bez_ogonkow(" ".join(re.findall(r"\b[A-ZĄĆĘŁŃÓŚŹŻ]\w+", tresc[:300])))
    return any(x.startswith(r) for x in imiona_w_tresci for r in rdzenie if len(r) > 2 or len(x) < 7)


def _odbiorca_nazwany(o: str, gdzie: set[str], tytul: str, tresc: str) -> bool | None:
    """None: osoba nie nazwała żadnego miejsca tego rodzaju (kanału przy wpisie, adresu albo osoby przy mailu)."""
    o, strony = o.removeprefix("mail:"), {x for x in gdzie if x.startswith(zakres_strona.STRONA)}
    if o.startswith(zakres_strona.STRONA):
        return zakres_strona.objeta(o, strony) if strony else None
    osoby = [x.removeprefix(OSOBA) for x in gdzie if x.startswith(OSOBA)]
    if "@" in o:
        if zakres_strona.STRONA + o.rsplit("@", 1)[-1].casefold() in strony:
            return True
        if not osoby and not any(x.startswith(ADRES) for x in gdzie):
            return None
        return ADRES + o.casefold() in gdzie or any(_to_ta_osoba(x, o, tresc) for x in osoby)
    nr = o.rsplit(":", 1)[-1].lstrip("#").casefold()
    if (na_kanal := {KANAL + x for x in (nr, *nazwy(tytul))} & gdzie) or nr in osoby:
        return True
    dm = re.search(r"wiadomość|odbiorca|message", tytul, re.I) and not nazwy(tytul)
    if dm and osoby:
        return any(_to_ta_osoba(x, tytul, tresc) for x in osoby)
    return bool(na_kanal) if any(x.startswith(KANAL) for x in gdzie) and not dm else None


def w_miejscu(gdzie: Collection[str], komu: Iterable[str], tytul: str, tresc: str, a: dict[str, Any]) -> bool | None:
    """Czy działanie idzie w jedno z miejsc, które osoba nazwała. None: nazwała tylko miejsca innego rodzaju."""
    gdzie, wyniki, komu = set(gdzie), [], list(komu)
    if not komu and any(x.startswith(zakres_strona.STRONA) for x in gdzie):
        cel = a.get("cel")
        komu = (cel.get("odbiorcy") if isinstance(cel, dict) else None) or [
            *zakres_strona.z_tekstu(f"{tytul}\n{tresc}")
        ]
    wyniki += [_odbiorca_nazwany(o, gdzie, tytul, tresc) for o in komu]

    def po(poczatek: str) -> set[str]:
        return {x.removeprefix(poczatek) for x in gdzie if x.startswith(poczatek)}

    zmiany = [{**{k: v for k, v in a.items() if not isinstance(v, list | dict)}, **x} for x in _rzeczy(a)]
    if foldery := po(FOLDER):
        sciezki = [str(v) for x in zmiany for k, v in x.items() if k in _POLA_SCIEZEK and isinstance(v, str) and v]
        sciezki = sciezki or _SCIEZKA.findall(f"{tytul}\n{tresc}")
        pelne = {x for x in foldery if "/" in x}
        if sciezki:
            wyniki.append(any(_w_folderze([x], foldery - pelne, pelne) for x in sciezki))
    if (kalendarze := po(KALENDARZ)) and (
        k := [str(n) for x in zmiany if (n := x.get("kalendarz") or x.get("_domyslny"))]
    ):
        wyniki.append(any(_jak(x.split()[0], s) for x in k for s in kalendarze))
    if programy := po(PROGRAM):
        opis = " ".join((tytul, *(str(x.get(k) or "") for x in zmiany for k in ("aplikacja", "usluga")))).casefold()
        if any(x in opis for x in _PROGRAMY) or any(x.get("aplikacja") or x.get("usluga") for x in zmiany):
            wyniki.append(any(x in opis for x in programy))
    znane = [x for x in wyniki if x is not None]
    return any(znane) if znane else None


def zgoda_w(gdzie: Collection[str], z: zgody.Zgoda) -> bool | None:
    """Czy zgoda dotyczy tylko tych miejsc. None: sama nie mówi, jakich dotyczy."""
    from openkamil.kanaly import slack_wpis

    def nazwa(o: str) -> str:
        nr = o.rsplit(":", 1)[-1]
        return slack_wpis.czytelny(z.kto, f"<#{nr}>") if o.count(":") >= 2 and nr[:1] in "CG" else f"wiadomość do {nr}"

    if zgody.KAZDY in z.odbiorcy:
        return False
    if komu := [o for o in z.odbiorcy if o.count(":") >= 2 or o.startswith(("mail:", zakres_strona.STRONA))]:
        return all(_odbiorca_nazwany(o, set(gdzie), nazwa(o), "") for o in komu)
    opis = miejsca(z.opis) or miejsca(slowa_zgody(z.cytat))
    return set(opis) <= set(gdzie) if opis else None


def po_ludzku(gdzie: Collection[str]) -> list[str]:
    """Do pokazania osobie: „#social”, „ania@firma.pl”, „Faktury”; numer kanału tylko wtedy, gdy nazwy nie ma."""
    wynik = []
    for x in gdzie:
        t = x.removeprefix(zakres_strona.STRONA).removeprefix(ADRES).split(":", 1)
        nazwa = t[-1] if x.startswith((OSOBA, FOLDER, KALENDARZ, PROGRAM)) else ":".join(t)
        if x.startswith((OSOBA, KALENDARZ, PROGRAM)):
            nazwa = nazwa.title()
        wynik.append(nazwa)
    bez_numerow = [x for x in wynik if not re.fullmatch(r"#?[cug][0-9a-z_]*\d[0-9a-z_]*", x, re.I)]
    return bez_numerow or wynik


# --- zdanie, w którym stoi „bez pytania” ------------------------------------------------------------------------------
_CZESCI = re.compile(r"(?<=[.!?;])\s+|\n+|,\s*(?=(?:a|ale|but)\s)", re.I)


def slowa_zgody(tekst: str | None) -> str:
    """Ta część wiadomości, której dotyczy „bez pytania”: „nie pytaj o wpisy na #a. Wrzuć na #b…” mówi tylko o #a. Gdy
    sama niczego nie nazywa („…na #a. Nie pytaj mnie o to”), liczy się cała wiadomość."""
    t = wlasne_slowa.wlasne(tekst)
    czesci = [x for x in _CZESCI.split(t) if (w := zgody.rozpoznaj(x)) is not None and w.intencja == zgody.STALA]
    przy = "\n".join(czesci)
    return przy if any((*_nazwani(przy), *_foldery(przy))) or _KALENDARZ.search(przy) else t


def dotyczy(tekst: str, komu: Iterable[str], a: dict[str, Any], nazwy: Collection[str] = ()) -> bool:
    """Czy słowa osoby o zgodzie mówią o tym działaniu, a nie o innym odbiorcy albo miejscu."""
    przy = slowa_zgody(tekst)
    return not o_kim_innym(przy, komu, nazwy) and not poza_zgoda(przy, a)


__all__ = [
    "dotyczy",
    "inne_miejsce",
    "miejsca",
    "nazwy",
    "o_kim_innym",
    "po_ludzku",
    "poza_miejscem",
    "wyjatki",
    "poza_zgoda",
    "slowa_zgody",
    "w_miejscu",
    "zgoda_w",
]
