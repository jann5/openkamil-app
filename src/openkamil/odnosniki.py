"""Odnośnik w odpowiedzi mówi prawdę o tym, co się otworzy. Programy biorą dane spod adresów, które oddają surowe dane
(JSON, XML): taki link zostaje, bo pozwala sprawdzić liczby, ale z podpisem „surowe dane”. Liczy się to, co adres
naprawdę oddaje, więc nie ma tu listy stron. Adres z kluczem dostępu nie trafia do odpowiedzi: zostaje nazwa źródła."""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from urllib.parse import unquote_plus, urljoin, urlsplit

from openkamil import jezyk, logi, umiejetnosci, zrodla
from openkamil.aplikacje import rest

log = logging.getLogger(__name__)

SPRAWDZANIE_S = 3.0  # odpowiedź jest gotowa: czego nie wiadomo po tym czasie, zostaje bez zmian
MAX_ADRESOW = 12
# Dopisek do wyniku programu, który sięga do internetu.
RADA = (
    "Źródło dla człowieka (w odpowiedzi i w plikach): adres, z którego program bierze dane, zwykle pokazuje surowy zapis. "
    "Podaj zwykłą stronę tego źródła, jeśli ją znasz. Gdy jej nie znasz albo osoba chce dokładny adres, podaj adres "
    "danych, byle bez klucza i tokenu."
)
_INTERNET = re.compile(r"\bhttps?://", re.I)
_SUROWE = re.compile(r"[/+.-](?:x-)?(?:nd)?(?:json|xml|yaml)\b", re.I)
_DLA_OCZU = re.compile(r"xhtml|svg", re.I)
# Podpisy po polsku i po angielsku.
SUROWE_DANE = ("surowe dane", "raw data")
BEZ_LINKU = ("bez linku: w adresie jest klucz dostępu", "no link: the address contains an access key")
_URL = r"https?://[^\s<>()\[\]|\"„”`]+(?:\([^\s<>()]*\)[^\s<>()\[\]|\"„”`]*)*"
_OBRAZEK = rf"!\[[^\[\]\n]*\]\(<?{_URL}>?(?:\s+\"[^\"\n]*\")?\)"
_LINK = re.compile(
    # Kod i obrazki (także obrazek, który sam jest linkiem) zostają w całości.
    rf"(?P<bez_zmian>```.*?```|`[^`\n]*`|\[{_OBRAZEK}\]\([^()\s]*\)|{_OBRAZEK}|<img\b[^>]*>)"
    rf"|(?<!!)\[(?P<opis>[^\[\]\n]*)\]\(<?(?P<a>{_URL})>?(?:\s+\"[^\"\n]*\")?\)"
    rf"|<(?P<b>{_URL})(?:\|(?P<opis_b>[^<>\n]*))?>"
    rf"|(?P<c>{_URL})",
    re.S | re.I,
)
_BEZ_OGONKOW = str.maketrans("ąćęłńóśźż", "acelnoszz")
_KONIEC = ".,;:!?*_~'…"
# Adres zapisany w programie: napisy sklejone obok siebie albo plusem, stały początek w zmiennej, wstawki w środku.
_SKLEJENIE = re.compile(r"([\"'])\s*(?:\+\s*)?[rfbuRFBU]{0,2}\1")
_ZMIENNA = re.compile(r"\b([A-Za-z_]\w*)\s*=\s*\(?\s*[rfRF]{0,2}([\"'])(https?://[^\"'\s]+)\2(?!\s*[+%.])")
_W_PROGRAMIE = re.compile(r"https?://([^\s/?#\"'`<>\\{}$%]+)([^\s?#\"'`<>\\]*)([\"']\s*(?:[+%]|\.\s*format\b))?", re.I)
_WSTAWKA = re.compile(r"\$?\{[^{}]*\}|\$\w+|%\(\w+\)[sd]|%[sd]")
_LICZBA = re.compile(r"[\d.:TZ-]*")
_WIERSZ_TABELI = r"[ \t]*\|.*\|[ \t]*"
_TABELA = re.compile(rf"^{_WIERSZ_TABELI}\n[ \t]*\|[ \t:|-]*-[ \t:|-]*\|[ \t]*(?:\n{_WIERSZ_TABELI})*$", re.M)
# Klucz w adresie: hasło i token pod każdą wartością, a „key”, „auth” albo „code” dopiero przy długim losowym ciągu, bo
# tak samo nazywają się zwykłe rzeczy (`keyword`, `author`, `code=EUR`). Wzór do wypełnienia („TWOJ_KLUCZ”) to nie klucz.
_ZAWSZE_TAJNE = re.compile(r"passw|has[lł]o|secret|sekret|token|signature", re.I)
_LOSOWY = re.compile(r"(?=\D*\d)(?=[^a-z]*[a-z])[\w.~+/=-]{16,}", re.I)
_WZOR = re.compile(r"[^\w]*|[{<$*%].*|[A-ZĄĆĘŁŃÓŚŹŻ]+(?:[_-][A-ZĄĆĘŁŃÓŚŹŻ]+)+")
_BOT = re.compile(r"(?<=/bot)\d+:[\w-]{20,}")
_NADANIE = re.compile(r"\b([A-Za-z_]\w*)[\"']?\s*[=:]\s*[\"']?([^\"'\s&;,()]{8,})")


def rada(program: str) -> str:
    return RADA if _INTERNET.search(program) else ""


def _adres(m: re.Match) -> str:
    return m["a"] or m["b"] or (m["c"] or "").rstrip(_KONIEC)


def _host(adres: str) -> str:
    try:
        return (urlsplit(adres).hostname or "").casefold()
    except ValueError:
        return ""


def _calym_slowem(kawalek: str, tekst: str) -> bool:
    return re.search(rf"(?<![\w.-]){re.escape(kawalek)}(?![\w-]|\.\w)", tekst) is not None


def _tajna_nazwa(nazwa: str) -> bool:
    return rest._KLUCZ_W_ADRESIE.search(nazwa) is not None or nazwa.casefold() in logi.SEKRETNE


def _tajne(nazwa: str, wartosc: str) -> bool:
    return bool(_ZAWSZE_TAJNE.search(nazwa) or (_tajna_nazwa(nazwa) and _LOSOWY.fullmatch(wartosc)))


@dataclass(frozen=True)
class _Uzyty:
    host: str
    sciezka: re.Pattern  # grupy: miejsca, w które program wstawia klucz
    pewny: bool  # przed pierwszą wstawką jest coś więcej niż sama strona


@dataclass(frozen=True)
class _Program:
    tekst: str
    uzyte: list[_Uzyty]
    klucze: set[str]  # wpisane w programie pod nazwą taką jak API_KEY


def _program(program: str) -> _Program:
    """Strona i ścieżka każdego adresu z programu. To, co program wstawia sam, pasuje do jednego członu ścieżki."""
    tekst = unquote_plus(program)
    klucze = {w for n, w in _NADANIE.findall(program) if _tajne(n, w)}
    program = _SKLEJENIE.sub("", program)
    for nazwa, adres in {n: a for n, _, a in _ZMIENNA.findall(program)}.items():
        n = re.escape(nazwa)
        program = re.sub(rf"\$?\{{{n}\}}|\${n}\b", lambda _, a=adres: a, program)
        program = re.sub(rf"(?<![\w.]){n}\s*\+", lambda _, a=adres: f'"{a}" +', program)
    uzyte = []
    for host, sciezka, doklejone in _W_PROGRAMIE.findall(_SKLEJENIE.sub("", program)):
        czesci, wstawki = _WSTAWKA.split(sciezka), _WSTAWKA.findall(sciezka)
        if doklejone:
            czesci.append("")
            wstawki.append("")
        if len(czesci) == 1:
            czesci[0] = czesci[0].rstrip("/")
        wzor = re.escape(czesci[0])
        for wstawka, dalej in zip(wstawki, czesci[1:], strict=True):
            wzor += ("([^/]*)" if _tajna_nazwa(wstawka) else "[^/]*") + re.escape(dalej)
        pewny = len(czesci) == 1 or bool(czesci[0].strip("/"))
        uzyte.append(_Uzyty(host.casefold(), re.compile(wzor + "/?"), pewny))
    return _Program(tekst, uzyte, klucze)


def _byl_uzyty(adres: str, programy: list[_Program]) -> bool:
    """Czy Kamil naprawdę brał dane spod tego adresu. Sama strona nie wystarcza: na tej samej stronie bywa link, który
    coś zatwierdza. Część po „?” program może składać sam, więc jej słowa muszą być w programie, a liczby i daty nie."""
    try:
        u = urlsplit(adres)
    except ValueError:
        return False
    slowa = [x for x in re.split(r"[&;=,\s]", unquote_plus(u.query)) if not _LICZBA.fullmatch(x)]
    return any(
        any(x.pewny and x.host == u.netloc.casefold() and x.sciezka.fullmatch(u.path) for x in p.uzyte)
        and all(_calym_slowem(x, p.tekst) for x in slowa)
        for p in programy
    )


def _klucze(adres: str, programy: list[_Program]) -> set[str]:
    """Klucze i hasła w adresie, spod którego Kamil brał dane. Nikt tu nie zagląda pod adres, więc wystarczy strona,
    ścieżka i nazwa parametru: sam klucz program zwykle dokłada z boku. Link z tokenem, którego program nie używał
    (np. „potwierdź adres” z maila), zostaje."""
    try:
        u = urlsplit(adres)
    except ValueError:
        return set()
    haslo, _, host = u.netloc.rpartition("@")
    trafione = [
        (p.tekst, m)
        for p in programy
        for x in p.uzyte
        if x.host.rpartition("@")[2] == host.casefold() and (m := x.sciezka.fullmatch(u.path))
    ]
    if not trafione:
        return set()
    wynik = {haslo} | {g for _, m in trafione for g in m.groups()} | set(_BOT.findall(u.path))
    wynik |= {m[0] for m in umiejetnosci._KLUCZ_W_PLIKU.finditer(adres)}
    wynik |= {k for p in programy for k in p.klucze if k in adres}
    for para in re.split(r"[&;]", f"{u.query}&{u.fragment}"):
        nazwa, _, wartosc = para.partition("=")
        if _tajne(nazwa, unquote_plus(wartosc)) and any(_calym_slowem(nazwa, tekst) for tekst, _ in trafione):
            wynik.add(wartosc)
    return {k for k in wynik if k and not _WZOR.fullmatch(unquote_plus(k))}


def _zwarte(t: str) -> str:
    """„Open-Meteo” → „openmeteo”, „Łódź” → „lodz”: tak nazwy wyglądają w adresach."""
    return re.sub(r"[\W_]", "", t.casefold().translate(_BEZ_OGONKOW))


def _nazwa(opis: str, adres: str) -> str:
    """Nazwa źródła. „tutaj” i „link” nie mówią, dokąd prowadzą, więc dostają nazwę strony."""
    strona, opis = zrodla.domena(adres), opis.strip()
    if not opis or "://" in opis:
        return strona
    return opis if _zwarte(strona.split(".")[0]) in _zwarte(opis) else f"{opis} ({strona})"


def _surowy(adres: str, koniec: float) -> bool:
    """Czy pod adresem jest zapis dla programów, a nie strona, dokument albo tabela."""
    for _ in range(zrodla.MAX_PRZEKIEROWAN + 1):
        kod, nagl, dane = zrodla._jedno(adres, koniec)
        if kod in (301, 302, 303, 307, 308) and nagl.get("location"):
            adres = urljoin(adres, nagl["location"])
            continue
        typ = (nagl.get("content-type") or "").split(";")[0].strip()
        if typ and typ.lower() != "text/plain":
            return bool(_SUROWE.search(typ)) and not _DLA_OCZU.search(typ)
        try:
            return isinstance(json.loads(zrodla._rozpakuj(dane, nagl.get("content-encoding") or "")), dict | list)
        except ValueError:
            return False
    return False


def _surowe(adresy: list[str]) -> set[str]:
    koniec = time.monotonic() + SPRAWDZANIE_S
    pula = ThreadPoolExecutor(zrodla.NARAZ, thread_name_prefix="odnosniki")
    try:
        prace = {a: pula.submit(_surowy, a, koniec) for a in adresy}
        wait(prace.values(), timeout=SPRAWDZANIE_S)
        # Nie da się sprawdzić (wolna, zablokowana, padła): nie wiadomo, więc link zostaje.
        return {a for a, f in prace.items() if f.done() and f.exception() is None and f.result()}
    finally:
        pula.shutdown(wait=False, cancel_futures=True)


def _po_angielsku(odpowiedz: str, slowa: str) -> bool:
    en = jezyk.zdradza(re.sub(_URL, " ", odpowiedz))
    return jezyk.pisze_po_angielsku(slowa.split("\n")) if en is None else en


def dla_czlowieka(odpowiedz: str, skad_dane: Iterable[str], slowa: str = "") -> str:
    """`skad_dane`: programy i adresy, z których Kamil brał dane w tej pracy. Tylko pod te adresy tu zaglądamy: link,
    którego Kamil nie otwierał, może być jednorazowy albo coś robić. `slowa`: wiadomości osoby, od bieżącej."""
    programy = [_program(p) for p in dict.fromkeys(skad_dane)]
    if not programy or not _INTERNET.search(odpowiedz):
        return odpowiedz
    linki = list(_LINK.finditer(odpowiedz))
    adresy = dict.fromkeys(_adres(m) for m in linki if not m["bez_zmian"])
    z_kluczem = {a for a in adresy if _klucze(a, programy)}
    do_sprawdzenia = [a for a in adresy if a not in z_kluczem and _host(a) and _byl_uzyty(a, programy)]
    surowe = _surowe(do_sprawdzenia[:MAX_ADRESOW]) if do_sprawdzenia and zrodla.wlaczone() else set()
    en = _po_angielsku(odpowiedz, slowa)
    kod = [m.span() for m in linki if m["bez_zmian"]]
    # Komunikatory pokazują tabelę jako blok tekstu, w którym nie da się kliknąć: w komórce nazwa, link pod tabelą.
    tabele = {
        m.span(): dict[str, None]()
        for m in _TABELA.finditer(odpowiedz)
        if not any(p <= m.start() and m.end() <= k for p, k in kod)
    }
    zmiany: list[tuple[int, int, str]] = []
    powiedziane = False
    for m in linki:
        if m["bez_zmian"]:
            czysty = re.sub(_URL, lambda u: _zakryj(u[0], _klucze(u[0].rstrip(_KONIEC), programy)), m[0])
            if czysty != m[0]:
                zmiany.append((*m.span(), czysty))
            continue
        if (a := _adres(m)) not in surowe and a not in z_kluczem:
            continue
        nazwa = _nazwa(m["opis"] or m["opis_b"] or "", a)
        if a in surowe:
            podpis = nazwa if any(s in nazwa.casefold() for s in SUROWE_DANE) else f"{nazwa}, {SUROWE_DANE[en]}"
            nowe = f"[{re.sub(r'[][]', '', podpis)}]({a.replace('(', '%28').replace(')', '%29')})"
        elif powiedziane:
            nowe = nazwa
        else:
            powiedziane = True
            nowe = f"{nazwa[:-1]}; {BEZ_LINKU[en]})" if nazwa.endswith(")") else f"{nazwa} ({BEZ_LINKU[en]})"
        for (p, k), pod in tabele.items():
            if p <= m.start() < k:
                if nowe != nazwa:
                    pod[nowe] = None
                nowe = nazwa
        zmiany.append((*m.span(), nowe + (m["c"][len(a) :] if m["c"] else "")))
    if surowe or z_kluczem:
        log.info("źródła w odpowiedzi: %d z surowymi danymi, %d z kluczem", len(surowe), len(z_kluczem))
    for (_, k), pod in tabele.items():
        if pod:
            odstep = "\n" if re.match(r"\n[ \t]*\S", odpowiedz[k:]) else ""  # inaczej dalszy tekst wszedłby do listy
            zmiany.append((k, k, "\n\n" + "\n".join(f"- {x}" for x in pod) + odstep))
    for p, k, nowe in sorted(zmiany, reverse=True):
        odpowiedz = odpowiedz[:p] + nowe + odpowiedz[k:]
    return odpowiedz


def _zakryj(adres: str, klucze: set[str]) -> str:
    for k in sorted(klucze, key=len, reverse=True):
        adres = adres.replace(k, "***")
    return adres
