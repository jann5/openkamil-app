"""Umiejętności: procedura (instrukcja) razem z plikami i skryptami, do przenoszenia między Kamilami.

- Trzyma je pamięć procedur (`pamiec.zapisz_procedure`): zakres osoby albo zespołu, wersje i przywracanie z plikami.
- Paczka to zwykły .zip w otwartym układzie „Agent Skills”: SKILL.md z nagłówkiem (name, description), a obok pliki.
  Wchodzą więc też paczki zrobione poza OpenKamil.
- Gotowe umiejętności dla biura leżą w `umiejetnosci_gotowe/` i działają od razu. Zmiana gotowej tworzy własną wersję
  o tej samej nazwie, która ją zastępuje; wyłączoną Kamil pomija.
- Przy użyciu pliki trafiają do folderu komputera Kamila, więc skrypt uruchamia kod_uruchom albo powloka_uruchom
  (w piaskownicy, jak każdy inny program). Pliki umiejętności prywatnej znikają stamtąd po zleceniu, bo folder jest
  wspólny dla zespołu.
"""

from __future__ import annotations

import io
import json
import lzma
import re
import secrets
import shutil
import stat
import time
import unicodedata
import zipfile
import zlib
from collections.abc import Iterable
from dataclasses import dataclass, replace
from functools import cache, lru_cache
from pathlib import Path, PurePosixPath

from sqlalchemy.exc import DBAPIError

from openkamil import komputer, pamiec, pamiec_szukanie, pamiec_tekst, sciezki, znaczniki
from openkamil.pamiec import BladPamieci, Gdzie, WidokProcedury
from openkamil.zdania_serwera import tu

KATALOG = Path(__file__).parent / "umiejetnosci_gotowe"
FOLDER = "umiejetnosci"  # w folderze komputera Kamila
PRYWATNE = "umiejetnosci_prywatne"  # to samo dla umiejętności jednej osoby: znika po zleceniu
INSTRUKCJA = "SKILL.md"
MAX_PLIKOW = 50
MAX_PACZKA = 10 * 1024 * 1024  # razem, po rozpakowaniu
SKRYPTY = (".py", ".sh", ".js", ".mjs", ".ts", ".sql")
TEKSTOWE = (*SKRYPTY, ".md", ".txt", ".csv", ".json", ".html", ".css", ".xml", ".yml", ".yaml")
MAX_W_TEKSCIE = 12_000  # znaków plików wklejonych do odpowiedzi, gdy komputer Kamila jest wyłączony
W_KONTEKSCIE = 40  # do tylu procedur zlecenie dostaje cały spis
NAJTRAFNIEJSZE = 20  # przy większej liczbie: tyle pasujących do zlecenia i liczba pozostałych
WYLACZONE = "gotowe_wylaczone"  # klucz w tabeli meta
USZKODZONE = (zlib.error, lzma.LZMAError)  # uszkodzona treść w środku .zip
_SMIECI = ("__MACOSX", ".DS_Store", "__pycache__", "Thumbs.db")
_KLUCZ_W_PLIKU = re.compile(
    r"\bsk-[A-Za-z0-9_-]{16,}|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bAKIA[0-9A-Z]{16}\b"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
)


# --- paczka -----------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Paczka:
    nazwa: str
    opis: str
    tresc: str
    pliki: dict[str, bytes]
    nazwa_en: str = ""  # gotowe: tak nazywa się i opisuje w angielskim oknie
    opis_en: str = ""

    def pokaz(self, en: bool) -> tuple[str, str]:
        """(nazwa, opis) w języku okna."""
        return (en and self.nazwa_en) or self.nazwa, (en and self.opis_en) or self.opis


def sciezka_w_paczce(s: str) -> str:
    """Ścieżka pliku w umiejętności: względna, bez wychodzenia z folderu i bez ukrytych części."""
    s = unicodedata.normalize("NFC", str(s or "").replace("\\", "/")).strip().removeprefix("./")
    czesci = PurePosixPath(s).parts
    if (
        not czesci
        or len(s) > 200
        or s.startswith("/")
        or any(c.startswith(".") or any(ord(z) < 32 or z in '<>:"|?*' for z in c) for c in czesci)
    ):
        raise BladPamieci(
            f"nie mogę przyjąć ścieżki „{s[:80]}”. Podaj zwykłą nazwę albo ścieżkę względną, np. skrypty/raport.py"
        )
    if len(czesci) == 1 and czesci[0].upper() == INSTRUKCJA.upper():
        raise BladPamieci(f"{INSTRUKCJA} to sama instrukcja: wpisz ją w treści umiejętności, nie w plikach")
    return "/".join(czesci)


def sprawdz_pliki(pliki: dict[str, bytes], obecne: Iterable[tuple[str, int]] = ()) -> dict[str, bytes]:
    """Pliki gotowe do zapisu albo błąd z drogą wyjścia. `obecne`: (ścieżka, rozmiar) tego, co już jest i zostaje."""
    wynik = {sciezka_w_paczce(k): v for k, v in pliki.items()}
    rozmiary = {k: r for k, r in obecne if k not in wynik} | {k: len(v) for k, v in wynik.items()}
    if len(rozmiary) > MAX_PLIKOW:
        raise BladPamieci(f"umiejętność ma do {MAX_PLIKOW} plików, a tu jest {len(rozmiary)}. Spakuj część do .zip")
    if sum(rozmiary.values()) > MAX_PACZKA:
        raise BladPamieci(
            f"pliki umiejętności mają razem do {MAX_PACZKA // 1024**2} MB. Zostaw skrypty i szablony, a duże dane "
            "trzymaj na dysku i wpisz w instrukcji, skąd je wziąć"
        )
    for k, v in wynik.items():
        if k.lower().endswith(TEKSTOWE) and _KLUCZ_W_PLIKU.search(v.decode("utf-8", "ignore")):
            raise BladPamieci(
                f"w pliku „{k}” jest klucz dostępu, a paczkę można przekazać dalej. Usuń go z pliku i napisz w "
                "instrukcji, jakiego podłączonego konta użyć"
            )
    return wynik


def _wartosc(w: str) -> str:
    """Wartość pola YAML bez cudzysłowów albo apostrofów, które ją otaczają."""
    if len(w) > 1 and w[0] == w[-1] == '"':
        try:
            return str(json.loads(w))
        except ValueError:
            return w[1:-1]
    return w[1:-1].replace("''", "'") if len(w) > 1 and w[0] == w[-1] == "'" else w


def _naglowek(tekst: str) -> tuple[dict[str, str], str]:
    """Pola nagłówka (między liniami ---) i treść pod nim. Czyta proste pola YAML i tekst składany (> i |)."""
    t = tekst.lstrip("\ufeff").replace("\r\n", "\n")
    m = re.match(r"---[ \t]*\n(.*?)\n---[ \t]*(?:\n|$)", t, re.S)
    if m is None:
        return {}, t.strip()
    pola: dict[str, str] = {}
    klucz = None
    for linia in m.group(1).split("\n"):
        if (p := re.match(r"([A-Za-z_-]+):[ \t]*(.*)$", linia)) is not None:
            klucz, w = p.group(1).lower(), p.group(2).strip()
            if w[:1] in (">", "|"):
                w = ""
            else:
                w = _wartosc(w)
            pola[klucz] = w
        elif (p := re.match(r"[ \t]+(nazwa|nazwa_en|opis_en):[ \t]*(.+)$", linia)) and klucz == "metadata":
            pola[p.group(1)] = _wartosc(p.group(2).strip())  # pełna nazwa z naszego eksportu
        elif klucz and klucz != "metadata" and linia[:1] in (" ", "\t"):
            pola[klucz] = f"{pola[klucz]} {linia.strip()}".strip()
    return pola, t[m.end() :].strip()


def _z_instrukcji(tekst: str, domyslna: str, pliki: dict[str, bytes]) -> Paczka:
    pola, tresc = _naglowek(tekst)
    nazwa = pola.get("nazwa") or pola.get("name") or domyslna
    nazwa = pamiec.czysta_nazwa(nazwa.replace("_", " "))[: pamiec.MAX_NAZWA].strip()
    opis = pola.get("description") or next(
        (x.strip("# ").strip() for x in tresc.splitlines() if x.strip("# ").strip()), nazwa
    )
    return Paczka(
        nazwa, opis[:300], tresc, sprawdz_pliki(pliki), pola.get("nazwa_en", "")[:80], pola.get("opis_en", "")[:300]
    )


def czytaj_paczke(nazwa_pliku: str, dane: bytes) -> Paczka:
    """Paczka z pliku .zip albo z samego .md. Niczego nie rozpakowuje na dysk."""
    rdzen = Path(nazwa_pliku or "umiejętność").stem
    if not dane.startswith(b"PK"):
        if not (nazwa_pliku or "").lower().endswith((".md", ".txt")):
            raise BladPamieci("umiejętność wczytasz z pliku .zip (z SKILL.md w środku) albo z samego pliku .md")
        return _z_instrukcji(dane.decode("utf-8", "replace"), rdzen, {})
    try:
        with zipfile.ZipFile(io.BytesIO(dane)) as z:
            wpisy = [
                i
                for i in z.infolist()
                if not i.is_dir()
                and not stat.S_ISLNK(i.external_attr >> 16)
                and not any(c in _SMIECI or c.startswith(".") for c in PurePosixPath(i.filename).parts)
            ]
            instrukcje = [i for i in wpisy if PurePosixPath(i.filename).name.upper() == INSTRUKCJA.upper()]
            if not instrukcje:
                raise BladPamieci(f"w tej paczce nie ma pliku {INSTRUKCJA} z instrukcją. Dodaj go i spakuj jeszcze raz")
            glowna = min(instrukcje, key=lambda i: len(PurePosixPath(i.filename).parts))
            folder = PurePosixPath(glowna.filename).parent
            obok = [i for i in instrukcje if len(PurePosixPath(i.filename).parts) == len(folder.parts) + 1]
            if len(obok) > 1:
                nazwy = ", ".join(PurePosixPath(i.filename).parent.name for i in obok[:10])
                raise BladPamieci(f"w tym pliku jest kilka umiejętności ({nazwy}). Wczytaj każdą osobno")
            moje = [i for i in wpisy if i is not glowna and PurePosixPath(i.filename).is_relative_to(folder)]
            if len(moje) > MAX_PLIKOW:
                raise BladPamieci(f"umiejętność ma do {MAX_PLIKOW} plików, a tu jest {len(moje)}")
            zostalo = MAX_PACZKA
            tresci: dict[str, bytes] = {}
            for i in (glowna, *moje):
                with z.open(i) as f:
                    b = f.read(zostalo + 1)  # licznik prawdziwych bajtów: rozmiar z nagłówka .zip bywa fałszywy
                zostalo -= len(b)
                if zostalo < 0:
                    raise BladPamieci(f"paczka ma po rozpakowaniu więcej niż {MAX_PACZKA // 1024**2} MB. Zmniejsz ją")
                tresci[i.filename] = b
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, ValueError, *USZKODZONE) as e:
        if isinstance(e, BladPamieci):
            raise
        raise BladPamieci("nie mogę otworzyć tego pliku .zip (uszkodzony albo z hasłem). Spakuj go ponownie") from e
    pliki = {str(PurePosixPath(i.filename).relative_to(folder)): tresci[i.filename] for i in moje}
    domyslna = folder.name or rdzen
    return _z_instrukcji(tresci[glowna.filename].decode("utf-8", "replace"), domyslna, pliki)


def krotka_nazwa(nazwa: str) -> str:
    """Nazwa folderu i pola `name`: małe litery bez polskich znaków i myślniki."""
    t = unicodedata.normalize("NFKD", nazwa.lower().replace("ł", "l")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:64].strip("-") or "umiejetnosc"


def pakuj(p: Paczka) -> bytes:
    folder = krotka_nazwa(p.nazwa)
    opis = json.dumps(p.opis, ensure_ascii=False)
    nazwa = json.dumps(p.nazwa, ensure_ascii=False)
    en = "".join(
        f"  {k}: {json.dumps(v, ensure_ascii=False)}\n"
        for k, v in (("nazwa_en", p.nazwa_en), ("opis_en", p.opis_en))
        if v
    )
    md = f"---\nname: {folder}\ndescription: {opis}\nmetadata:\n  nazwa: {nazwa}\n{en}---\n\n{p.tresc}\n"
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{folder}/{INSTRUKCJA}", md)
        for sciezka, dane in sorted(p.pliki.items()):
            z.writestr(f"{folder}/{sciezka}", dane)
    return b.getvalue()


# --- gotowe dla biura -------------------------------------------------------------------------------------------------
@cache
def gotowe() -> dict[str, Paczka]:
    wynik = {}
    for k in sorted(KATALOG.iterdir()) if KATALOG.is_dir() else []:
        if (k / INSTRUKCJA).is_file():
            pliki = {
                f.relative_to(k).as_posix(): f.read_bytes()
                for f in sorted(k.rglob("*"))
                if f.is_file() and f.name != INSTRUKCJA and not any(c in _SMIECI for c in f.parts)
            }
            wynik[k.name] = _z_instrukcji((k / INSTRUKCJA).read_text(encoding="utf-8"), k.name, pliki)
    return wynik


def wylaczone() -> set[str]:
    from openkamil.db import sesja
    from openkamil.db.modele import Meta

    try:
        with sesja() as s:
            m = s.get(Meta, WYLACZONE)
            return set(m.wartosc.split()) if m else set()
    except DBAPIError:
        return set()


def przelacz(klucz: str, wlaczona: bool) -> str:
    from openkamil.db import sesja
    from openkamil.db.modele import Meta

    if klucz not in gotowe():
        raise BladPamieci("nie ma takiej gotowej umiejętności")
    nowe = (wylaczone() - {klucz} if wlaczona else wylaczone() | {klucz}) & set(gotowe())
    with sesja() as s:
        s.merge(Meta(klucz=WYLACZONE, wartosc=" ".join(sorted(nowe))))
    return f"{'włączona' if wlaczona else 'wyłączona'}: {gotowe()[klucz].nazwa}"


def przelacz_wlasna(p: WidokProcedury, wlaczona: bool) -> str:
    """Wyłączona umiejętność zostaje z całą treścią, plikami i wersjami; Kamil z niej nie korzysta, dopóki ktoś jej nie
    włączy. Nowa wersja pod tą samą nazwą też zostaje wyłączona."""
    from openkamil.db import sesja

    with sesja() as s:
        if wlaczona:
            znaczniki.zdejmij(s, znaczniki.WYLACZONA, p.id)
        else:
            znaczniki.ustaw(s, znaczniki.WYLACZONA, p.id, pamiec.slad_procedury(p))
    return f"{'włączona' if wlaczona else 'wyłączona'}: {p.nazwa}"


def _widok_gotowej(klucz: str, p: Paczka) -> WidokProcedury:
    pliki = {k: ("", len(v)) for k, v in p.pliki.items()}
    return WidokProcedury(p.nazwa, p.opis, p.tresc, 1, "zespol", pliki=pliki, gotowa=klucz)


# --- co Kamil ma do użycia --------------------------------------------------------------------------------------------
def wszystkie(g: Gdzie, *, osobiste: bool = True) -> list[WidokProcedury]:
    """Włączone procedury osoby i zespołu, a po nich gotowe: włączone i niezastąpione własną o tej samej nazwie (także
    wyłączoną: człowiek wyłączył tę umiejętność, a nie tylko swoją wersję)."""
    return [p for p in _z_wylaczonymi(g, osobiste) if p.wlaczona]


def _z_wylaczonymi(g: Gdzie, osobiste: bool) -> list[WidokProcedury]:
    wlasne = [p for p in pamiec.procedury(g) if osobiste or p.zakres != "osoba"]
    zajete, bez = {p.nazwa.casefold() for p in wlasne}, wylaczone()
    return wlasne + [
        replace(_widok_gotowej(k, p), wlaczona=k not in bez)
        for k, p in gotowe().items()
        if p.nazwa.casefold() not in zajete
    ]


def nieuzywane(g: Gdzie) -> list[WidokProcedury]:
    """Wyłączone, które wolno tu pokazać."""
    return [p for p in _z_wylaczonymi(g, g.tylko_osoba()) if not p.wlaczona]


def przelacz_nazwana(g: Gdzie, nazwa: str, wlaczona: bool) -> str:
    """Włącza albo wyłącza umiejętność o tej nazwie, własną albo gotową."""
    p = znajdz(g, nazwa, takze_wylaczone=True)
    if p.wlaczona == wlaczona:
        return f"„{p.nazwa}” już jest {'włączona' if wlaczona else 'wyłączona'}"
    wynik = przelacz(p.gotowa, wlaczona) if p.gotowa else przelacz_wlasna(p, wlaczona)
    dla_kogo = "" if p.zakres == "osoba" else ". Dotyczy wszystkich, którzy z niej korzystają"
    return wynik + dla_kogo + ("" if wlaczona else ". Treść i pliki zostają, a włączyć ją można w każdej chwili")


def dla_czytajacych(g: Gdzie) -> tuple[list[WidokProcedury], int]:
    """(procedury do użycia w tej rozmowie, ile osobistych zostaje osobno). Osobiste tylko tam, gdzie odpowiedź czyta
    sama osoba."""
    if g.tylko_osoba():
        return wszystkie(g), 0
    return wszystkie(g, osobiste=False), sum(p.zakres == "osoba" for p in pamiec.procedury(g))


@lru_cache(maxsize=1000)
def _rdzenie(t: str) -> list[str]:
    return pamiec_tekst.rdzenie(t)


def szukaj(procedury: list[WidokProcedury], zapytanie: str) -> list[WidokProcedury]:
    """Pasujące do zapytania, od najtrafniejszej. Nazwa i opis ważą więcej niż treść, bo mówią, do czego procedura
    służy; treść znajduje to, czego opis nie wymienia."""
    naglowki = pamiec_szukanie.oceny_tekstow([_rdzenie(f"{p.nazwa} {p.opis}") for p in procedury], zapytanie)
    tresci = pamiec_szukanie.oceny_tekstow([_rdzenie(p.tresc) for p in procedury], zapytanie)
    oceny = [2 * n + t for n, t in zip(naglowki, tresci, strict=True)]
    kolejne = sorted(range(len(procedury)), key=lambda i: -oceny[i])
    return [procedury[i] for i in kolejne if oceny[i] > 0]


def do_kontekstu(procedury: list[WidokProcedury], tekst: str) -> list[tuple[str, str]]:
    """Spis (nazwa, opis) do zlecenia. Gdy procedur jest dużo: najtrafniejsze, a na końcu ile ich jeszcze jest i czym
    je przeszukać."""
    if len(procedury) <= W_KONTEKSCIE:
        return [(p.nazwa, p.opis) for p in procedury]
    wybrane = szukaj(procedury, tekst)[:NAJTRAFNIEJSZE]
    if len(wybrane) < NAJTRAFNIEJSZE:  # zlecenie mało mówi: reszta miejsca dla ostatnio zmienianych
        ostatnie = sorted(procedury, key=lambda p: -(p.zmieniono.timestamp() if p.zmieniono else 0))
        wybrane += [p for p in ostatnie if p not in wybrane][: NAJTRAFNIEJSZE - len(wybrane)]
    return [(p.nazwa, p.opis) for p in wybrane] + [
        (
            f"…i jeszcze {len(procedury) - len(wybrane)}, których tu nie widać",
            "powyżej są najbliższe słowom zlecenia. Wszystkie przeszukuje (nazwy, opisy i treść) i wypisuje "
            f"{JAK_SZUKAC}",
        )
    ]


JAK_SZUKAC = (
    'procedury_lista: narzedzia_wywolaj z nazwa "procedury_lista" i argumenty {"szukaj": "czego dotyczy praca"}'
)


# Zawsze to samo zdanie, także gdy osoba nie ma osobistych procedur: jak `pamiec.co_tu_widac`.
TU_WSPOLNE = (
    "Tu widać tylko procedury wspólne. Osobiste czytasz, zmieniasz i wysyłasz w rozmowie prywatnej: gdy zlecenie może "
    "ich dotyczyć, zaproponuj ją"
)


def _o_nazwie(procedury: list[WidokProcedury], nazwa: str) -> list[WidokProcedury]:
    szukana = pamiec.czysta_nazwa(nazwa).casefold()
    if trafione := [p for p in procedury if szukana in (p.nazwa.casefold(), p.gotowa)]:
        return trafione
    # Osoba z angielskim oknem widzi gotowe pod angielską nazwą.
    po_en = {k for k, w in gotowe().items() if w.nazwa_en.casefold() == szukana} if szukana else set()
    return [p for p in procedury if p.gotowa in po_en]


def znajdz(g: Gdzie, nazwa: str, *, takze_wylaczone: bool = False) -> WidokProcedury:
    widoczne, _ = dla_czytajacych(g)
    kandydaci = _o_nazwie(widoczne, nazwa)
    if not kandydaci and (wylaczone_ := _o_nazwie(nieuzywane(g), nazwa)):
        if not takze_wylaczone:
            raise BladPamieci(
                f"umiejętność „{wylaczone_[0].nazwa}” jest wyłączona, więc z niej nie korzystasz. Zrób to po swojemu. "
                "Gdy osoba chce jej użyć, włącz ją: procedura_przelacz"
            )
        kandydaci = wylaczone_
    if not kandydaci:
        nazwy = ", ".join(x.nazwa for x in widoczne) or "brak"
        if len(widoczne) > W_KONTEKSCIE:
            bliskie = szukaj(widoczne, nazwa or "") or sorted(
                widoczne, key=lambda p: -pamiec_tekst.podobienstwo_nazw(nazwa or "", p.nazwa)
            )
            nazwy = ", ".join(f"„{x.nazwa}”" for x in bliskie[:8])
            nazwy = f"{len(widoczne)}, najbliższe: {nazwy}. Inne znajdzie {JAK_SZUKAC}"
        if not g.tylko_osoba():
            nazwy += f". {TU_WSPOLNE}"
        raise BladPamieci(f"nie ma procedury „{nazwa}”. Są: {nazwy}")
    return min(kandydaci, key=lambda p: p.zakres != "osoba")  # własna osoby przed zespołową


def pliki(g: Gdzie, p: WidokProcedury) -> dict[str, bytes]:
    if p.gotowa:
        return gotowe()[p.gotowa].pliki
    return pamiec.pliki_procedury(g, p.id) if p.pliki else {}


def paczka(g: Gdzie, p: WidokProcedury) -> Paczka:
    return Paczka(p.nazwa, p.opis, p.tresc, pliki(g, p))


def zapisz(
    g: Gdzie,
    nazwa: str,
    tresc: str,
    *,
    opis: str = "",
    powod: str = "",
    zakres: str = "zespol",
    przeglad: bool = False,
    nowe: dict[str, bytes] | None = None,
    usun: Iterable[str] = (),
    wlasna: bool = False,
) -> str:
    """Zapis procedury z plikami. Poprawka gotowej umiejętności przejmuje jej opis i pliki, więc nic nie ginie."""
    nazwa = pamiec.czysta_nazwa(nazwa)
    usun = {sciezka_w_paczce(u) for u in usun}
    wlasna = next(
        (p for p in pamiec.procedury(g) if p.nazwa == nazwa and p.zakres == zakres and p.klucz == g.klucz(zakres)),
        None,
    )
    wzor = next((p for p in gotowe().values() if p.nazwa.casefold() == nazwa.casefold()), None)
    dodaj = dict(nowe or {})
    obecne: list[tuple[str, int]] = []
    if wlasna is not None:
        obecne = [(k, r) for k, (_, r) in wlasna.pliki.items() if k not in usun]
    elif wzor is not None:
        dodaj = {k: v for k, v in wzor.pliki.items() if k not in usun} | dodaj
        opis = opis or wzor.opis
        if przeglad and pamiec.udzial_usunietego(wzor.tresc, tresc) > pamiec.LIMIT_USUNIECIA:
            raise BladPamieci("ta zmiana usuwa ponad 25% gotowej umiejętności. Zmień tylko fragment z poprawki")
    return pamiec.zapisz_procedure(
        g,
        nazwa,
        tresc,
        opis=opis,
        powod=powod,
        zakres=zakres,
        przeglad=przeglad,
        pliki=sprawdz_pliki(dodaj, obecne),
        usun_pliki=usun,
        wlasna=wlasna,
    )


# --- pliki na komputerze Kamila ---------------------------------------------------------------------------------------
def _czysc_prywatne(k: Path) -> None:
    """Resztki po zleceniach przerwanych w połowie (starsze niż najdłuższe zadanie w tle)."""
    granica = time.time() - komputer.LIMIT_W_TLE_S - 3600
    for d in k.iterdir() if k.is_dir() and not k.is_symlink() else []:
        if d.is_dir() and not d.is_symlink() and d.stat().st_mtime < granica:
            shutil.rmtree(d, ignore_errors=True)


def wyloz(praca: Path, p: WidokProcedury, tresci: dict[str, bytes]) -> Path:
    """Pliki umiejętności w folderze komputera Kamila. Zwraca folder; prywatny usuwa wołający po zleceniu."""
    prywatna = p.zakres == "osoba"
    baza = praca / (PRYWATNE if prywatna else FOLDER)
    if baza.is_symlink() or (baza.exists() and not baza.is_dir()):
        baza.unlink()  # program z piaskownicy mógł podstawić dowiązanie: nie piszemy przez nie poza folder
    if prywatna:
        _czysc_prywatne(baza)
    folder = baza / (krotka_nazwa(p.nazwa) + (f"-{secrets.token_hex(4)}" if prywatna else ""))
    if folder.is_symlink() or folder.is_file():
        folder.unlink()
    if folder.is_dir() and _taki_sam(folder, tresci):
        return folder  # bez kasowania: inne zlecenie może właśnie uruchamiać ten skrypt
    shutil.rmtree(folder, ignore_errors=True)  # czysta kopia: bez zmian z poprzednich zleceń
    for sciezka, dane in tresci.items():
        cel = folder / sciezka
        cel.parent.mkdir(parents=True, exist_ok=True)
        cel.write_bytes(dane)
    return folder


def _taki_sam(folder: Path, tresci: dict[str, bytes]) -> bool:
    sa = [f for f in folder.rglob("*") if "__pycache__" not in f.parts]
    if any(f.is_symlink() for f in sa):
        return False
    na_dysku = {f.relative_to(folder).as_posix(): f for f in sa if f.is_file()}
    return na_dysku.keys() == tresci.keys() and all(na_dysku[s].read_bytes() == b for s, b in tresci.items())


def posprzataj(praca: Path, foldery: Iterable[Path]) -> None:
    """Po zleceniu. Gdy w tle działa jeszcze zadanie, pliki zostają dla niego; zabierze je następne użycie."""
    if not komputer.w_tle(praca):
        for f in foldery:
            shutil.rmtree(f, ignore_errors=True)


def dla_modelu(g: Gdzie, nazwa: str, praca: Path | None) -> tuple[str, Path | None]:
    """Instrukcja z listą plików dla Kamila i folder do usunięcia po zleceniu (tylko prywatna).
    `praca`: folder komputera Kamila; None: komputer wyłączony, wtedy pliki tekstowe idą w treści."""
    p = znajdz(g, nazwa)
    skad = "gotowa z OpenKamil" if p.gotowa else p.zakres
    tekst = f"Procedura „{p.nazwa}” (wersja {p.wersja}, {skad}): {p.opis}\n\n{p.tresc}"
    tresci = pliki(g, p)
    if not tresci:
        return tekst, None
    if praca is not None:
        folder = wyloz(praca, p, tresci)
        lista = "\n".join(f"- {folder.relative_to(praca).as_posix()}/{s}" for s in sorted(tresci))
        return (
            f"{tekst}\n\nPliki tej procedury leżą już na Twoim komputerze (ścieżki od folderu pracy; skrypty uruchamiasz "
            f"przez powloka_uruchom, np. python {folder.relative_to(praca).as_posix()}/…):\n{lista}\n"
            "To kopia na to zlecenie. Poprawiony plik zapisz przez procedura_zapisz (pole pliki).",
            folder if p.zakres == "osoba" else None,
        )
    zostalo, czesci = MAX_W_TEKSCIE, []
    for s, b in sorted(tresci.items()):
        t = b.decode("utf-8", "ignore")
        if s.lower().endswith(TEKSTOWE) and len(t) <= zostalo:
            zostalo -= len(t)
            czesci.append(f"--- {s} ---\n{t}")
        else:
            czesci.append(f"--- {s} ({len(b)} B) --- nie do pokazania tutaj")
    return (
        tu(
            f"{tekst}\n\nPliki tej procedury (uruchamianie programów jest na tym komputerze niedostępne, więc zrób te kroki "
            "innymi narzędziami albo sam, według skryptu):\n"
        )
        + "\n".join(czesci),
        None,
    )


def sciezka_z_folderu(plik: str) -> str:
    """Gdzie w umiejętności zapisać plik podany przez Kamila: bez folderu umiejętności i bez do_watku/."""
    c = PurePosixPath(plik.replace("\\", "/")).parts
    if len(c) > 2 and c[0] in (FOLDER, PRYWATNE):
        return "/".join(c[2:])
    if len(c) > 1 and c[0] in (komputer.DO_WATKU, komputer.ZALACZNIKI):
        return "/".join(c[1:])
    return c[-1] if plik.startswith("~") or sciezki.pelna(plik) else "/".join(c)
