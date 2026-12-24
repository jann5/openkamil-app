"""Dwie wersje jednego dokumentu: wszystkie różnice w treści, także drobne, z miejscem w dokumencie.

Porównujemy słowa, a nie linie, więc umowa w Wordzie i ta sama umowa jako PDF różnią się tylko tym, co ktoś w niej zmienił.
Numery punktów stoją osobno: jeden nowy paragraf przesuwa wszystkie następne, a to jedna wiadomość, nie dwadzieścia różnic.
"""

import re
import statistics
import unicodedata
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from openkamil import obrazy, pliki, porownanie_skanu, rodzaje_plikow, tekst_skanu, tresc_pdf, tresc_word
from openkamil.pamiec import BladPamieci

TABELE = (".xlsx", ".xlsm", ".xls", ".ods", ".csv")
MAX_SLOW = 200_000  # na dokument
MAX_LUKA = 4_000_000  # słowa razy słowa: większy kawałek bez wspólnych miejsc uznajemy za napisany od nowa
OBOK = 8  # tyle słów wokół zmiany pokazujemy
RAZEM = 4  # zmiany bliżej niż tyle słów w jednym akapicie to jedna pozycja
INNE_DOKUMENTY = 0.3
MIN_PRZENIESIONE = 8  # krótszy tekst może się powtarzać przypadkiem

_SLOWO = re.compile(
    r"\d{1,3}(?:[ \xa0\u202f]\d{3})+(?!\d)(?:[.,]\d+)?|\d+(?:[.,:/-]\d+)*|[^\W\d]+(?:['’-]\w+)*|\w+|[^\w\s|•]"
)
_NUMER = re.compile(
    r"\s*((?:(?:§|art\.|ust\.|pkt|rozdział|artykuł|article|section|załącznik nr)\s*)[\dIVXLC]+[a-z]?(?:\.\d+)*[.):]?"
    r"|\d{1,3}(?:\.\d{1,3})*[.)]|\d{1,3}(?:\.\d{1,3})+|[a-z]{1,2}\)|[ivxIVX]{1,6}[.)]|[-–•])(?=\s|$)",
    re.IGNORECASE,
)
_GLOWNY = re.compile(r"(§|art\.|rozdział|artykuł|article|section|załącznik)", re.IGNORECASE)
_NR_STRONY = re.compile(
    r"\s*[-–]?\s*(?:(?:strona|str\.|page)\s*)?\d+\s*(?:(?:z|/|of)\s*\d+)?\s*[-–]?\s*", re.IGNORECASE
)
_ZNAKI = str.maketrans(
    {"„": '"', "”": '"', "“": '"', "«": '"', "»": '"', "’": "'", "‘": "'", "–": "-", "—": "-", "\u2212": "-"}
)


# --- dokument jako słowa -----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Linia:
    numer: str
    tekst: str
    strona: int | None = None


@dataclass(frozen=True)
class Slowo:
    klucz: str
    linia: int
    od: int
    do: int


@dataclass
class Dokument:
    nazwa: str
    linie: list[Linia]
    marginesy: list[str] = field(default_factory=list)  # nagłówki i stopki stron
    uwagi: list[str] = field(default_factory=list)
    slowa: list[Slowo] = field(default_factory=list)
    skany: dict[int, porownanie_skanu.Strona] = field(default_factory=dict)  # strony odczytane z obrazu

    def __post_init__(self) -> None:
        self.slowa = [
            Slowo(_klucz(m.group()), i, m.start(), m.end())
            for i, x in enumerate(self.linie)
            for m in _SLOWO.finditer(x.tekst)
        ]

    def skan(self, od: int, do: int) -> list[porownanie_skanu.Strona]:
        """Strony skanu, na których stoją te słowa (przy pustym zakresie: słowa obok)."""
        numery = {self.linie[s.linia].strona for s in self.slowa[max(od - 1, 0) : do + 1]}
        return [self.skany[n] for n in numery if n in self.skany]

    def tekst(self, od: int, do: int) -> str:
        """Słowa od `od` do `do` tak, jak stoją w pliku, razem z numerami punktów zaczynających się w środku."""
        if od >= do:
            return ""
        a, b = self.slowa[od], self.slowa[do - 1]
        if a.linia == b.linia:
            return self.linie[a.linia].tekst[a.od : b.do]
        czesci = [self.linie[a.linia].tekst[a.od :]]
        czesci += [f"{x.numer} {x.tekst}".strip() for x in self.linie[a.linia + 1 : b.linia]]
        ostatnia = self.linie[b.linia]
        czesci.append(f"{ostatnia.numer} {ostatnia.tekst[: b.do]}".strip())
        return "\n".join(czesci)

    def z_odstepem(self, od: int, do: int) -> str:
        """To samo, ze spacją z przodu, gdy słowo nie jest przyklejone do poprzedniego."""
        if od >= do:
            return ""
        a = self.slowa[od]
        przed = self.linie[a.linia].tekst[: a.od]
        return (" " if not przed or przed[-1].isspace() else "") + self.tekst(od, do)

    def miejsce(self, nr: int) -> str:
        """Gdzie to jest dla człowieka: „§ 3 Kary, 2., strona 4”."""
        if not self.linie:
            return "początek"
        linia = self.linie[nr]
        punkt = glowny = ""
        for i in range(nr, -1, -1):
            x = self.linie[i]
            if x.numer and _GLOWNY.match(x.numer):
                tytul = x.tekst or (self.linie[i + 1].tekst if i < nr and not self.linie[i + 1].numer else "")
                glowny = x.numer.rstrip(".:") + (f" {tytul}" if tytul and len(tytul) <= 60 else "")
                break
            if x.numer.strip("-–•") and not punkt:
                punkt = x.numer
        czesci = [x for x in (glowny, punkt and f"punkt {punkt.rstrip('.')}") if x]
        if not czesci:
            tytul = next((x.tekst for x in reversed(self.linie[: nr + 1]) if _naglowek(x.tekst)), "")
            czesci = [f"pod „{tytul}”" if tytul and tytul != linia.tekst else f"akapit {nr + 1}"]
        if linia.strona:
            czesci.append(f"strona {linia.strona}")
        return ", ".join(czesci)


def _naglowek(t: str) -> bool:
    return 2 < len(t) <= 60 and t[-1] not in ".,;:!?…" and " | " not in t and not t.startswith("[")


def _klucz(t: str) -> str:
    if t[0].isdigit():
        return re.sub(r"[ \xa0\u202f]", "", t)
    return t.translate(_ZNAKI)


def _linia(tekst: str, strona: int | None = None) -> Linia:
    m = _NUMER.match(tekst)
    return Linia(m[1].strip(), tekst[m.end() :].strip(), strona) if m else Linia("", tekst.strip(), strona)


def czytaj(p: Path) -> Dokument:
    roz = rodzaje_plikow.rodzaj(p)
    if roz in TABELE:
        raise BladPamieci(f"„{p.name}” to tabela, a nie dokument: dwie listy porównuje listy_porownaj")
    if roz in obrazy.OBRAZY and tekst_skanu.mozna():
        return _zdjecie(p)
    if roz in obrazy.OBRAZY:
        raise BladPamieci(_przepisz(p))
    if p.stat().st_size > pliki.MAX_ROZMIAR_WEJSCIA:
        raise BladPamieci(
            f"„{p.name}” ma ponad 20 MB; wypisz jego tekst programem (kod_uruchom) do pliku TXT i porównaj"
        )
    if roz == ".docx":
        d = _word(p)
    elif roz == ".pdf":
        d = _pdf(p)
    else:
        tekst = pliki.slajdy_tekstem(p, uwagi=False) if roz == ".pptx" else rodzaje_plikow.tekst(p, roz, None)
        if tekst and tekst.startswith("Komentarze w pliku:\n"):  # porównujemy treść, nie uwagi do niej
            tekst = tekst.partition("\n\n")[2]
        if tekst is None:
            raise BladPamieci(f"„{p.name}”: tego rodzaju pliku nie umiem przeczytać; poproś o Worda albo PDF")
        d = Dokument(p.name, [_linia(x) for x in tekst.splitlines() if x.strip() and not x.startswith("UWAGA: ")])
    if not d.slowa:
        raise BladPamieci(f"w „{p.name}” nie ma żadnego tekstu")
    if len(d.slowa) > MAX_SLOW:
        raise BladPamieci(f"„{p.name}” ma ponad {MAX_SLOW} słów; podziel go na części i porównaj po kolei")
    return d


def _przepisz(p: Path) -> str:
    return (
        f"„{p.name}” to obraz, więc nie ma w nim tekstu do porównania. Przepisz go z podglądu (plik_czytaj) do pliku "
        "TXT i porównaj ten plik"
    )


def _word(p: Path) -> Dokument:
    t = tresc_word.czytaj(p, po_zmianach=True)
    linie = []
    for b in t.bloki:
        if isinstance(b, tresc_word.Tabela):
            linie += [
                Linia("", tekst) for w in b.wiersze if (tekst := " | ".join(" ".join(x.split()) for x in w)).strip(" |")
            ]
        elif b.numer:
            linie.append(Linia(b.numer, b.tekst.strip()))
        else:
            linie += [_linia(x) for x in b.tekst.splitlines() if x.strip()]
    linie += [Linia(znak, tekst) for znak, tekst in t.przypisy]
    uwagi = []
    if t.zmiany:
        uwagi.append(
            f"„{p.name}” ma nieprzyjęte zmiany z recenzji ({', '.join(f'{k} {n}' for k, n in t.zmiany.items())}): "
            "porównałem tekst taki, jaki będzie po ich przyjęciu"
        )
    if t.komentarze:
        uwagi.append(f"„{p.name}” ma komentarze ({len(t.komentarze)}), są poza porównaniem: pokaże je plik_czytaj")
    marginesy = [x for y in (*t.naglowki, *t.stopki) for x in y.splitlines() if not _NR_STRONY.fullmatch(x)]
    return Dokument(p.name, linie, marginesy, uwagi)


def _pdf(p: Path) -> Dokument:
    from pypdf import PdfReader

    r = PdfReader(p)
    if r.is_encrypted and not r.decrypt(""):
        raise BladPamieci(rodzaje_plikow.HASLO_PDF.format(nazwa=p.name))
    teksty = [(s.extract_text() or "").strip() for s in r.pages]
    strony = [[x.strip() for x in t.splitlines() if x.strip()] for t in teksty]
    skany, uwagi = _skany(p, strony, teksty)
    puste = [i for i, s in enumerate(strony, 1) if not s and i not in skany]
    if len(puste) == len(strony):
        raise BladPamieci(
            f"„{p.name}” to skan bez tekstu. Obejrzyj strony (plik_podglad), przepisz je do pliku TXT i porównaj ten plik"
        )
    if puste:
        uwagi.append(
            f"„{p.name}”: strony {', '.join(map(str, puste))} nie mają tekstu (skan albo obraz), więc ich nie porównałem. "
            f"Obejrzyj je: plik_podglad ze strony={puste[:6]}"
        )
    marginesy = _marginesy(strony)
    linie = [(x, i) for i, s in enumerate(strony, 1) for x in s]
    return Dokument(p.name, list(_akapity(linie)), marginesy, uwagi, skany=skany)


def _skany(p: Path, strony: list[list[str]], teksty: list[str]) -> tuple[dict[int, porownanie_skanu.Strona], list[str]]:
    """Na miejsce stron, które są obrazem, wstawia to, co na nim widać."""
    do_odczytu, warstwa = tresc_pdf.strony_obrazu(p, dict(enumerate(teksty, 1)))
    skany: dict[int, porownanie_skanu.Strona] = {}
    uwagi = []
    if do_odczytu and tekst_skanu.mozna():
        try:
            skany = porownanie_skanu.przeczytaj(p, do_odczytu)
            uwagi.append(porownanie_skanu.uwaga(p.name, skany, len(strony)))
        except tekst_skanu.BladOdczytu as e:
            uwagi.append(f"„{p.name}”: {e}.")
    for nr, s in skany.items():
        strony[nr - 1][:] = s.linie
    # tekst z programu skanera też się myli, więc różnice oceniam tak samo
    if zostaje := {nr: porownanie_skanu.Strona(strony[nr - 1], []) for nr in warstwa if nr not in skany}:
        uwagi.append(porownanie_skanu.uwaga(p.name, zostaje, len(strony), "wzięty z programu skanera"))
        skany |= zostaje
    return skany, uwagi


def _zdjecie(p: Path) -> Dokument:
    try:
        skany = porownanie_skanu.przeczytaj(p, None)
    except tekst_skanu.BladOdczytu as e:
        raise BladPamieci(f"{e}. {_przepisz(p)}") from e
    strony = [list(s.linie) for s in skany.values()]
    marginesy = _marginesy(strony)  # sam numer strony na dole kartki to nie dopisek
    linie = [(x, nr) for nr, s in zip(skany, strony, strict=True) for x in s]
    if not linie:
        raise BladPamieci(f"na „{p.name}” nie widzę druku do porównania. Obejrzyj zdjęcie (plik_czytaj)")
    uwagi = [porownanie_skanu.uwaga(p.name, skany, 1)]
    return Dokument(p.name, list(_akapity(linie)), marginesy, uwagi, skany=skany)


def _marginesy(strony: list[list[str]]) -> list[str]:
    """Zdejmij ze stron powtarzające się nagłówki, stopki i numery stron. Zwraca nagłówki i stopki, każdy raz."""

    def wzor(t: str) -> str:
        return re.sub(r"\d+", "#", t)

    pelne = [s for s in strony if s]
    ile = Counter(w for s in pelne for w in {wzor(x) for x in (*s[:3], *s[-3:])})
    wspolne = {w for w, n in ile.items() if len(pelne) > 1 and n >= max(2, len(pelne) * 0.6)}
    zdjete: dict[str, None] = {}
    for s in strony:
        for koniec in (0, -1):
            while s and (_NR_STRONY.fullmatch(s[koniec]) or wzor(s[koniec]) in wspolne):
                x = s.pop(koniec)
                if not _NR_STRONY.fullmatch(x):
                    zdjete[re.sub(r"(?i)\s*\b(?:strona|str\.|page)\s*\d+(?:\s*(?:z|/|of)\s*\d+)?", "", x).strip()] = (
                        None
                    )
    # „Projekt z 5 grudnia, 3”: to, co się zmienia ze strony na stronę, jest numerem strony.
    wynik: dict[str, str] = {}
    for x in zdjete:
        wynik[wzor(x)] = x if wzor(x) not in wynik else re.sub(r"\s*\d+\s*$", "", x)
    return [x for x in wynik.values() if x]


def _akapity(linie: list[tuple[str, int]]) -> Iterator[Linia]:
    """Sklej linie strony w akapity: numer na początku linii jest numerem punktu tylko tam, gdzie zaczyna się akapit."""
    if not linie:
        return
    pelna = statistics.quantiles([len(x) for x, _ in linie], n=10)[-1] if len(linie) > 1 else 0
    pelna = max(pelna, 50)  # strona z samych krótkich linii (tabela, lista) nie ma ani jednej pełnej
    tekst, strona, ostatnia, numer = "", 0, 0, ""
    for x, nr in linie:
        m = _NUMER.match(x)
        nastepny = m is not None and _nastepny(numer, m[1])
        dalej = bool(tekst) and not nastepny and not _zaczyna(tekst, ostatnia, x, pelna)
        ostatnia = len(x)
        if m and not dalej and m[1] not in "-–•":
            numer = m[1]
        if dalej:
            if re.search(r"[^\W\d]-$", tekst) and x[0].islower():  # słowo przeniesione do następnej linii
                tekst = tekst[:-1] + x
            else:
                tekst += f" {x}"
            continue
        if tekst:
            yield _linia(tekst, strona)
        tekst, strona = x, nr
    yield _linia(tekst, strona)


def _nastepny(numer: str, x: str) -> bool:
    """Czy `x` to kolejny punkt po `numer`: „1.” i „2.”, „a)” i „b)”."""
    a, b = re.search(r"(\d+|[a-z])\W*$", numer), re.search(r"(\d+|[a-z])\W*$", x)
    if a is None or b is None or numer[: a.start()] != x[: b.start()]:
        return False
    if a[1].isdigit() and b[1].isdigit():
        return int(b[1]) == int(a[1]) + 1
    return a[1].isalpha() and b[1].isalpha() and ord(b[1]) == ord(a[1]) + 1


def _zaczyna(przed: str, ostatnia: int, x: str, pelna: float) -> bool:
    """Czy linia `x` zaczyna akapit. `ostatnia`: długość poprzedniej linii; krótka znaczy, że akapit się skończył."""
    if x[0] == "•":
        return True
    m = _NUMER.match(x)
    if m and (przed[-1] in ".;:,!?)" or ostatnia < 0.6 * pelna or _NUMER.fullmatch(przed)):
        return True
    if m and _GLOWNY.match(m[1]) and m.end() == len(x):
        return True
    return ostatnia < 0.6 * pelna and not x[0].islower() and not _NUMER.fullmatch(przed)


# --- dopasowanie -------------------------------------------------------------------------------------------------------
def _pary(a: list[str], b: list[str]) -> list[tuple[int, int, int]]:
    """Wspólne kawałki: (gdzie w a, gdzie w b, ile słów), po kolei."""
    wynik: list[tuple[int, int, int]] = []
    stos = [(0, len(a), 0, len(b), 0)]
    while stos:  # od początku do końca: na stosie zawsze najbliższy kawałek
        a0, a1, b0, b1, proba = stos.pop()
        while a0 < a1 and b0 < b1 and a[a0] == b[b0]:
            wynik.append((a0, b0, 1))
            a0, b0 = a0 + 1, b0 + 1
        if a0 == a1 or b0 == b1:
            continue
        koniec = 0
        while a1 - koniec > a0 and b1 - koniec > b0 and a[a1 - koniec - 1] == b[b1 - koniec - 1]:
            koniec += 1
        if koniec:
            stos.append((a1 - koniec, a1, b1 - koniec, b1, proba))
            a1, b1 = a1 - koniec, b1 - koniec
            if a0 == a1 or b0 == b1:
                continue
        if (a1 - a0) * (b1 - b0) <= 10_000 or proba == len(_DLUGOSCI):
            if (a1 - a0) * (b1 - b0) <= MAX_LUKA:
                m = SequenceMatcher(None, a[a0:a1], b[b0:b1], autojunk=False)
                wynik += [(a0 + x.a, b0 + x.b, x.size) for x in m.get_matching_blocks() if x.size]
            continue
        k = _DLUGOSCI[proba]
        kotwice = _kotwice(a, b, a0, a1, b0, b1, k)
        if not kotwice:
            stos.append((a0, a1, b0, b1, proba + 1))
            continue
        kawalki = []
        for i, j in kotwice:
            if i >= a0 and j >= b0:
                kawalki += [(a0, i, b0, j, proba + 1), (i, i + k, j, j + k, proba)]
                a0, b0 = i + k, j + k
        kawalki.append((a0, a1, b0, b1, proba + 1))
        stos += reversed(kawalki)
    return sorted(wynik)


_DLUGOSCI = (6, 3, 1)


def _kotwice(a: list[str], b: list[str], a0: int, a1: int, b0: int, b1: int, k: int) -> list[tuple[int, int]]:
    """Ciągi `k` słów, które w obu kawałkach są dokładnie raz, w najdłuższej wspólnej kolejności."""

    def raz(t: list[str], od: int, do: int) -> dict[tuple[str, ...], int]:
        gdzie: dict[tuple[str, ...], int] = {}
        for i in range(od, do - k + 1):
            s = tuple(t[i : i + k])
            gdzie[s] = -1 if s in gdzie else i
        return {s: i for s, i in gdzie.items() if i >= 0}

    w_b = raz(b, b0, b1)
    pary = sorted((i, w_b[s]) for s, i in raz(a, a0, a1).items() if s in w_b)
    konce: list[int] = []
    nr: list[int] = []
    skad: list[int] = []
    for n, (_, j) in enumerate(pary):
        x = bisect_left(konce, j)
        konce[x:], nr[x : x + 1] = [j, *konce[x + 1 :]], [n]
        skad.append(nr[x - 1] if x else -1)
    ciag, n = [], nr[-1] if nr else -1
    while n >= 0:
        ciag.append(pary[n])
        n = skad[n]
    return ciag[::-1]


# --- różnice -----------------------------------------------------------------------------------------------------------
@dataclass
class Roznica:
    rodzaj: str  # zmienione, dodane, usunięte, przeniesione
    miejsce: str
    kawalki: list[tuple[str, str]]  # „=” wspólne, „-” było, „+” jest
    drobna: bool = False  # inna tylko wielkość liter albo znaki przestankowe
    liczby: bool = False
    skad: str = ""  # przy przeniesionym: gdzie było
    odczyt: str = porownanie_skanu.ZMIANA  # na skanie: zmiana albo tylko pomyłka odczytu

    def strona(self, znak: str, zaznacz: str = "") -> str:
        t = ""
        for z, x in self.kawalki:
            if z == znak and zaznacz:
                t += f"{' ' if x[0] == ' ' else ''}{zaznacz}{' '.join(x.split())}{zaznacz}"
            elif z in ("=", znak):
                t += x
        return t.strip()


@dataclass
class Wynik:
    stary: Dokument
    nowy: Dokument
    roznice: list[Roznica]
    numeracja: list[tuple[str, str, str]]  # (było, jest, początek tekstu)
    wspolne: float  # 0–1
    odczyty: list[Roznica] = field(default_factory=list)  # na skanie: pewnie pomyłki odczytu, do sprawdzenia
    pominiete: int = 0  # na skanie: ten sam tekst innymi znakami

    @property
    def skan(self) -> bool:
        return bool(self.stary.skany or self.nowy.skany)

    def ile(self, rodzaj: str) -> int:
        return sum(r.rodzaj == rodzaj and not r.drobna for r in self.roznice)


def porownaj(stary: Dokument, nowy: Dokument) -> Wynik:
    a, b = [x.klucz for x in stary.slowa], [x.klucz for x in nowy.slowa]
    pary = _pary(a, b)
    grupy = _grupy(stary, nowy, pary)
    roznice = []
    for kroki in grupy:
        if not _sam_numer(stary, nowy, kroki) and (r := _roznica(stary, nowy, kroki)) is not None:
            roznice.append((kroki, r))
    wynik = _przeniesione(stary, nowy, roznice)
    wynik += _z_marginesow(stary.marginesy, nowy.marginesy, skan=bool(stary.skany or nowy.skany))
    wspolnych = sum(n for *_, n in pary)
    return Wynik(
        stary,
        nowy,
        [r for r in wynik if r.odczyt == porownanie_skanu.ZMIANA],
        _numeracja(stary, nowy, pary),
        2 * wspolnych / (len(a) + len(b)),
        [r for r in wynik if r.odczyt == porownanie_skanu.MOZE],
        sum(r.odczyt == porownanie_skanu.TO_SAMO for r in wynik),
    )


Krok = tuple[int, int, int, int]  # słowa a0:a1 w starym zastąpione słowami b0:b1 w nowym


def _grupy(stary: Dokument, nowy: Dokument, pary: list[tuple[int, int, int]]) -> list[list[Krok]]:
    kroki: list[Krok] = []
    x = y = 0
    for i, j, n in [*pary, (len(stary.slowa), len(nowy.slowa), 0)]:
        if i > x or j > y:
            kroki.append((x, i, y, j))
        x, y = i + n, j + n
    grupy: list[list[Krok]] = []
    for nr, krok in enumerate(kroki):
        przed = krok[0] - (kroki[nr - 1][1] if nr else 0)
        po = (kroki[nr + 1][0] if nr + 1 < len(kroki) else len(stary.slowa)) - krok[1]
        krok = _od_poczatku_linii(stary, nowy, krok, przed, po)
        if grupy and _blisko(stary, nowy, grupy[-1][-1], krok):
            grupy[-1].append(krok)
        else:
            grupy.append([krok])
    return grupy


def _od_poczatku_linii(stary: Dokument, nowy: Dokument, krok: Krok, przed: int, po: int) -> Krok:
    """Nowe zdanie „. Ala ma kota” między dwiema kropkami to to samo co „Ala ma kota.”: wybierz to od początku akapitu."""
    x, i, y, j = krok
    if x < i and y < j:
        return krok
    d, od, do = (nowy, y, j) if y < j else (stary, x, i)
    s = d.slowa

    def poczatek(k: int) -> bool:
        return k == 0 or s[k - 1].linia != s[k].linia

    for kierunek, ile in ((-1, przed), (1, po)):
        o = 0
        while abs(o) <= min(ile, 60):
            if poczatek(od + o):
                return (x + o, i + o, y + o, j + o)
            z, w = (od + o - 1, do + o - 1) if kierunek < 0 else (od + o, do + o)
            if z < 0 or w >= len(s) or s[z].klucz != s[w].klucz:
                break
            o += kierunek
    return krok


def _blisko(stary: Dokument, nowy: Dokument, a: Krok, b: Krok) -> bool:
    """Dwie zmiany w tym samym zdaniu pokazujemy razem; całe nowe akapity zostają osobno."""
    if b[0] - a[1] > RAZEM:
        return False
    for d, x, y in ((stary, a[1], b[0]), (nowy, a[3], b[2])):
        linie = {s.linia for s in d.slowa[max(x - 1, 0) : y + 1]}
        if len(linie) > 1:
            return False
    return True


def _znaczy(d: Dokument, od: int, do: int) -> str:
    """Słowa bez wielkości liter i interpunkcji. Zostaje waluta, procent, pole wyboru, działanie i minus przed liczbą."""
    wynik = ""
    for nr in range(od, do):
        s = d.slowa[nr]
        obok = d.slowa[nr + 1] if nr + 1 < len(d.slowa) else None
        przed = d.linie[s.linia].tekst[: s.od]
        minus = (
            s.klucz == "-" and obok is not None and (obok.linia, obok.od) == (s.linia, s.do) and obok.klucz[0].isdigit()
        )
        if minus and (not przed or not przed[-1].isalnum()):
            wynik += "-"
        elif s.klucz in "%‰" or not unicodedata.category(s.klucz[0]).startswith("P"):
            wynik += s.klucz.casefold()
    return wynik


def _roznica(stary: Dokument, nowy: Dokument, kroki: list[Krok]) -> Roznica | None:
    def slowa(d: Dokument, od: int, do: int) -> list[str]:
        return [s.klucz for s in d.slowa[od:do]]

    bylo = [k for x, i, _, _ in kroki for k in slowa(stary, x, i)]
    jest = [k for _, _, y, j in kroki for k in slowa(nowy, y, j)]
    znaczy = [
        "".join(_znaczy(d, od, do) for od, do in gdzie)
        for d, gdzie in ((stary, [k[:2] for k in kroki]), (nowy, [k[2:] for k in kroki]))
    ]
    if "".join(bylo) == "".join(jest):  # PDF bywa pocięty w środku słowa: „K ara” to dalej „Kara”
        return None

    x, _, y, _ = kroki[0]
    _, i, _, j = kroki[-1]
    kawalki: list[tuple[str, str]] = []
    poprzedni = None
    przed, po = _obok(nowy, y, j) if y < j else _obok(stary, x, i)
    if przed:
        kawalki.append(("=", przed))
    for k in kroki:
        if poprzedni is not None and (srodek := nowy.z_odstepem(poprzedni[3], k[2])):
            kawalki.append(("=", srodek))
        kawalki += [(z, t) for z, t in (("-", stary.z_odstepem(k[0], k[1])), ("+", nowy.z_odstepem(k[2], k[3]))) if t]
        poprzedni = k
    if po:
        kawalki.append(("=", po))
    rodzaj = "zmienione" if bylo and jest else "dodane" if jest else "usunięte"
    miejsce = nowy.miejsce(nowy.slowa[y].linia) if y < j else stary.miejsce(stary.slowa[x].linia)
    cyfry = [[k for k in t if k[0].isdigit()] for t in (bylo, jest)]
    r = Roznica(rodzaj, miejsce, kawalki, znaczy[0] == znaczy[1], cyfry[0] != cyfry[1])
    if skany := [s for k in kroki for s in (*stary.skan(k[0], k[1]), *nowy.skan(k[2], k[3]))]:
        r.odczyt = porownanie_skanu.ocen(bylo, jest, [p for s in skany for p in s.watpliwe])
    return r


def _sam_numer(stary: Dokument, nowy: Dokument, kroki: list[Krok]) -> bool:
    """„2.” w środku tekstu z PDF-a, a w Wordzie ten sam numer nadany punktowi, który się tu zaczyna."""
    x, i, y, j = kroki[0]
    if len(kroki) > 1 or (x < i and y < j):
        return False
    d, od, do, inny, gdzie = (nowy, y, j, stary, x) if y < j else (stary, x, i, nowy, y)
    if not _NUMER.fullmatch(t := d.tekst(od, do)) or gdzie >= len(inny.slowa):
        return False
    linia = inny.slowa[gdzie].linia
    if not _prosty(t):  # sam myślnik: punktor tylko tam, gdzie druga wersja też ma punktor, inaczej to minus albo pauza
        poczatek = not gdzie or inny.slowa[gdzie - 1].linia != linia
        return poczatek and bool(re.fullmatch(r"[-–•]", inny.linie[linia].numer))
    return _prosty(t) == _prosty(_numer_linii(inny, linia))


def _obok(d: Dokument, od: int, do: int) -> tuple[str, str]:
    """Kilka słów przed zmianą i po niej z tego samego akapitu."""
    a = od
    while a > 0 and od - a < OBOK and d.slowa[a - 1].linia == d.slowa[od].linia:
        a -= 1
    b = do
    while b < len(d.slowa) and b - do < OBOK and d.slowa[b].linia == d.slowa[do - 1].linia:
        b += 1
    przed, po = d.z_odstepem(a, od), d.z_odstepem(do, b)
    if przed and a > 0 and d.slowa[a - 1].linia == d.slowa[od].linia:
        przed = f"… {przed.strip()}"
    if po and b < len(d.slowa) and d.slowa[b].linia == d.slowa[do - 1].linia:
        po += " …"
    return przed, po


def _przeniesione(stary: Dokument, nowy: Dokument, roznice: list[tuple[list[Krok], Roznica]]) -> list[Roznica]:
    """Ten sam tekst usunięty w jednym miejscu i dodany w drugim to jedno przeniesienie, a nie dwie różnice."""
    skan = bool(stary.skany or nowy.skany)

    def klucz(slowa: list[Slowo]) -> str:
        return porownanie_skanu.znaki(s.klucz for s in slowa) if skan else " ".join(s.klucz for s in slowa)

    usuniete: dict[str, Roznica] = {}
    for kroki, r in roznice:
        if r.rodzaj == "usunięte" and len(kroki) == 1:
            x, i, *_ = kroki[0]
            if i - x >= MIN_PRZENIESIONE:
                usuniete[klucz(stary.slowa[x:i])] = r
    zbedne = []
    for kroki, r in roznice:
        if r.rodzaj == "dodane" and len(kroki) == 1:
            _, _, y, j = kroki[0]
            if (dawne := usuniete.pop(klucz(nowy.slowa[y:j]), None)) is not None:
                r.rodzaj, r.skad, r.liczby = "przeniesione", dawne.miejsce, False
                r.kawalki = [k for k in r.kawalki if k[0] == "+"]
                zbedne.append(dawne)
    return [r for _, r in roznice if not any(r is z for z in zbedne)]


def _z_marginesow(stare: list[str], nowe: list[str], *, skan: bool) -> list[Roznica]:
    def wzor(t: str) -> str:
        if skan:
            return porownanie_skanu.znaki(_SLOWO.findall(t))
        return " ".join(t.translate(_ZNAKI).split()).casefold()

    s, n = {wzor(x): x for x in stare}, {wzor(x): x for x in nowe}
    bylo, jest = [x for k, x in s.items() if k not in n], [x for k, x in n.items() if k not in s]
    if not bylo and not jest:
        return []
    kawalki = [(z, " / ".join(t)) for z, t in (("-", bylo), ("+", jest)) if t]
    rodzaj = "zmienione" if bylo and jest else "dodane" if jest else "usunięte"
    return [Roznica(rodzaj, "nagłówek albo stopka strony", kawalki)]


def _numeracja(stary: Dokument, nowy: Dokument, pary: list[tuple[int, int, int]]) -> list[tuple[str, str, str]]:
    """Punkty o tej samej treści, które mają teraz inny numer."""
    pierwsze: dict[int, int] = {}  # numer słowa w nowym -> linia, którą zaczyna
    for nr, s in enumerate(nowy.slowa):
        if nr == 0 or nowy.slowa[nr - 1].linia != s.linia:
            pierwsze[nr] = s.linia
    wynik = []
    for i, j, n in pary:
        for k in range(n):
            if (linia := pierwsze.get(j + k)) is None:
                continue
            s = stary.slowa[i + k]
            if i + k and stary.slowa[i + k - 1].linia == s.linia:
                continue
            bylo, jest = _numer_linii(stary, s.linia), _numer_linii(nowy, linia)
            if _prosty(bylo) and _prosty(jest) and _prosty(bylo) != _prosty(jest):
                wynik.append((bylo.rstrip("."), jest.rstrip("."), nowy.linie[linia].tekst[:40]))
    return wynik


def _prosty(numer: str) -> str:
    return re.sub(r"[\s.):]", "", numer.strip("-–•")).casefold()


def _numer_linii(d: Dokument, linia: int) -> str:
    """Numer punktu; „§ 5” bywa samo w linii nad tytułem."""
    if (numer := d.linie[linia].numer) or not linia:
        return numer
    return d.linie[linia - 1].numer if not d.linie[linia - 1].tekst else ""


# --- wynik -------------------------------------------------------------------------------------------------------------
MAX_WYNIK = 12_000
MAX_CYTAT = 700


def _cytat(t: str) -> str:
    t = " ".join(t.split())
    if len(t) <= MAX_CYTAT:
        return t
    return f"{t[: MAX_CYTAT - 100]} … {t[-80:]} (razem słów: {len(t.split())})"


def _pozycja(nr: int, r: Roznica) -> str:
    glowa = f"{nr}. [{r.rodzaj}{', liczba albo data' if r.liczby else ''}] {r.miejsce}"
    if r.rodzaj == "przeniesione":
        return f"{glowa} (było: {r.skad}): „{_cytat(r.strona('+'))}”"
    if r.rodzaj == "zmienione":
        return f"{glowa}\n   było: „{_cytat(r.strona('-', '**'))}”\n   jest: „{_cytat(r.strona('+', '**'))}”"
    return f"{glowa}: „{_cytat(r.strona('+' if r.rodzaj == 'dodane' else '-', '**'))}”"


def opis(w: Wynik, od: int = 1) -> str:
    """Wszystkie różnice dla modelu, od pozycji `od`."""
    wazne = [r for r in w.roznice if not r.drobna]
    drobne = [r for r in w.roznice if r.drobna]
    glowa = f"Porównane całe teksty: „{w.stary.nazwa}” (było) i „{w.nowy.nazwa}” (jest)."
    if not w.roznice and not w.numeracja and w.skan:
        czesci = [f"{glowa} Nie widzę zmian w treści."]
    elif not w.roznice and not w.numeracja:
        czesci = [f"{glowa} Treść jest taka sama, słowo w słowo."]
    elif not w.roznice:
        czesci = [f"{glowa} Treść jest taka sama, zmieniły się tylko numery punktów."]
    else:
        ile = ", ".join(f"{k} {n}" for k in ("zmienione", "dodane", "usunięte", "przeniesione") if (n := w.ile(k)))
        liczb = sum(r.liczby for r in wazne)
        czesci = [
            f"{glowa} Różnic: {len(wazne)}{f' ({ile})' if ile else ''}"
            + (f", w tym ze zmienioną liczbą, kwotą albo datą: {liczb}" if liczb else "")
            + (f", do tego drobnych: {len(drobne)}" if drobne else "")
            + ". Poza nimi treść jest taka sama. Zmienione słowa są między **."
        ]
    if w.odczyty:
        czesci.append(
            f"Do tego miejsc, które mogą być tylko pomyłką odczytu ze skanu: {len(w.odczyty)}. Są na końcu listy; sprawdź je na "
            "obrazie (plik_podglad), zanim nazwiesz je zmianą albo powiesz, że zmian nie ma."
        )
    if w.pominiete:
        czesci.append(
            f"Pominięte różnice samych znaków, których skan nie oddaje (przecinki, ogonki, wielkość liter): {w.pominiete}."
        )
    if w.wspolne < INNE_DOKUMENTY:
        czesci.append(
            f"UWAGA: wspólnego tekstu jest tylko {w.wspolne:.0%}. To wygląda na dwa różne dokumenty: sprawdź, czy to na pewno "
            "te pliki."
        )
    if w.numeracja:
        pokaz = "; ".join(f"{a} → {b} („{t}”)" for a, b, t in w.numeracja[:6])
        reszta = f" i {len(w.numeracja) - 6} dalszych" if len(w.numeracja) > 6 else ""
        czesci.append(
            f"Inny numer przy tej samej treści: {pokaz}{reszta}. Sprawdź, czy odesłania w tekście („zgodnie z § …”) trafiają "
            "we właściwe miejsca."
        )
    czesci += w.stary.uwagi + w.nowy.uwagi
    dlugosc, pokazane = sum(map(len, czesci)), od - 1
    wszystkie = [*wazne, *drobne, *w.odczyty]
    naglowki = [
        (len(wazne), len(drobne), "Drobne (inna tylko wielkość liter albo znaki przestankowe):"),
        (len(wazne) + len(drobne), len(w.odczyty), "Może tylko pomyłka odczytu, sprawdź na obrazie:"),
    ]
    if wszystkie and not 1 <= od <= len(wszystkie):
        raise BladPamieci(f"od: jest {len(wszystkie)} różnic, więc od 1 do {len(wszystkie)}")
    for nr, r in enumerate(wszystkie[od - 1 :], od):
        p = _pozycja(nr, r)
        for przed, ile_ich, naglowek in naglowki:
            if przed < nr <= przed + ile_ich and nr in (przed + 1, od):
                p = f"{naglowek}\n{p}"
        if dlugosc + len(p) > MAX_WYNIK and nr > od:
            break
        czesci.append(p)
        dlugosc, pokazane = dlugosc + len(p), nr
    if pokazane < len(wszystkie):
        czesci.append(
            f"To różnice {od}–{pokazane} z {len(wszystkie)}. Następne: wywołaj jeszcze raz z od={pokazane + 1}."
        )
    czesci.append("Porównałem sam tekst, bez wyglądu, obrazów i podpisów.")
    return "\n".join(czesci)


_NAGLOWKI = {
    "pl": ("Porównanie dokumentów", "Było", "Jest", "Miejsce", "Zmiany w treści", "Drobne zmiany", "Zmieniona numeracja",
           "Treść obu dokumentów jest taka sama.", "przeniesione z", "brak", "Do sprawdzenia na skanie",
           "Tekst skanu odczytał program. Te miejsca mogą być zmianą albo tylko pomyłką odczytu.",
           "Dopisków ręcznych, podpisów i pieczątek to porównanie nie obejmuje.",
           "Nie znaleziono zmian w wydrukowanej treści."),
    "en": ("Document comparison", "Before", "After", "Place", "Changes in the text", "Minor changes", "Changed numbering",
           "Both documents have the same text.", "moved from", "none", "To check on the scan",
           "The text of the scan was read by a program. These places may be changes or only reading errors.",
           "Handwritten notes, signatures and stamps are not covered by this comparison.",
           "No changes found in the printed text."),
}  # fmt: skip
_MIEJSCA_EN = (
    ("nagłówek albo stopka strony", "page header or footer"),
    ("pod „", "under “"),
    ("akapit ", "paragraph "),
    ("punkt ", "point "),
    ("strona ", "page "),
    ("początek", "beginning"),
)


def raport(w: Wynik, jezyk: str = "pl") -> tuple[str, str]:
    """(tytuł, treść) pliku dla człowieka: tabela „było” i „jest” ze wszystkimi różnicami."""
    tytul, bylo, jest, miejsce, tresc, drobne, numeracja, takie_same, z, brak, *o_skanie = _NAGLOWKI[jezyk]
    sprawdz, czemu, bez_reki, bez_zmian = o_skanie

    def pole(t: str) -> str:
        t = " ".join(t.split()).replace("|", "/")
        return re.sub(r"\*\*\s*\*\*", " ", t) or brak

    def gdzie(t: str) -> str:
        if jezyk == "en":
            for a, b in _MIEJSCA_EN:
                t = re.sub(rf"(^|, ){a}", rf"\g<1>{b}", t)
        return pole(t)

    def tabela(roznice: list[Roznica]) -> list[str]:
        wiersze = [f"| Nr | {miejsce} | {bylo} | {jest} |", "|---|---|---|---|"]
        for nr, r in enumerate(roznice, 1):
            if r.rodzaj == "przeniesione":
                lewo, prawo = f"{z}: {gdzie(r.skad)}", pole(r.strona("+"))
            else:
                lewo, prawo = pole(r.strona("-", "**")), pole(r.strona("+", "**"))
            wiersze.append(f"| {nr} | {gdzie(r.miejsce)} | {lewo} | {prawo} |")
        return wiersze

    linie = [f"{bylo}: {w.stary.nazwa}", "", f"{jest}: {w.nowy.nazwa}", ""]
    wazne, mniejsze = [r for r in w.roznice if not r.drobna], [r for r in w.roznice if r.drobna]
    if not w.roznice and not w.numeracja:
        linie += [bez_zmian if w.skan else takie_same, ""]
    for naglowek, lista in ((tresc, wazne), (drobne, mniejsze)):
        if lista:
            linie += [f"## {naglowek}", "", *tabela(lista), ""]
    if w.odczyty:
        linie += [f"## {sprawdz}", "", czemu, "", *tabela(w.odczyty), ""]
    if w.numeracja:
        linie += [f"## {numeracja}", "", f"| {bylo} | {jest} | {miejsce} |", "|---|---|---|"]
        linie += [f"| {pole(a)} | {pole(b)} | {pole(t)} |" for a, b, t in w.numeracja]
    if w.skan:
        linie += ["", bez_reki]
    return tytul, "\n".join(linie)
