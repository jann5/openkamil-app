"""Udostępnione zespołowi: co Kamil tego komputera oddaje Kamilom innych osób z firmy (Kamil–Kamil, etap K1).

Pula to lista źródeł. Każde ma tryb:
- „bez_pytania”: Kamil innej osoby dostaje to od razu (wpis w dzienniku zostaje),
- „za_zgoda”: właściciel dostaje kartę Zatwierdź / Odrzuć (domyślne),
- „nigdy”: tego źródła nie ma w puli i nikt o nie nie zapyta.

Źródła: folder z dysku (z wybranymi rodzajami plików), pliki zrobione przez Kamila w zleceniach i wiedza zespołu
z pamięci Kamila (fakty i procedury zespołu, nigdy prywatne fakty osoby). Pliki zostają tam, gdzie są: pula to reguła
„skąd wolno brać”, nie kopia. Pojedynczy plik albo fakt można wykluczyć bez zmiany całego źródła.

Inne Kamile widzą tylko jednozdaniowy opis puli i to, co pasuje do ich pytania (nazwa, rodzaj, rozmiar). Ścieżek na
dysku nie widzi nikt poza tym komputerem.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import tempfile
import threading
import unicodedata
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger(__name__)

PLIK = "wspolne.json"
DZIENNIK = "wspolne_dziennik.jsonl"
BEZ_PYTANIA, ZA_ZGODA, NIGDY = "bez_pytania", "za_zgoda", "nigdy"
TRYBY = (BEZ_PYTANIA, ZA_ZGODA, NIGDY)
FOLDER, PLIKI_KAMILA, PAMIEC = "folder", "pliki_kamila", "pamiec"
RODZAJE_ZRODEL = (FOLDER, PLIKI_KAMILA, PAMIEC)
# Rodzaje plików do wyboru przy źródle (nazwy jak w aplikacji). „inne” to wszystko spoza listy.
TYPY: dict[str, tuple[str, ...]] = {
    "pdf": (".pdf",),
    "word": (".doc", ".docx", ".odt", ".rtf"),
    "excel": (".xls", ".xlsx", ".ods", ".csv"),
    "prezentacje": (".ppt", ".pptx", ".odp", ".key"),
    "tekst": (".txt", ".md"),
    "obrazy": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".tif", ".tiff", ".bmp"),
    "inne": (),
}
NAZWY_TYPOW = {
    "pdf": "PDF",
    "word": "Word",
    "excel": "Excel i CSV",
    "prezentacje": "Prezentacje",
    "tekst": "Tekst",
    "obrazy": "Obrazy",
    "inne": "Inne pliki",
}
MAX_GLEBOKOSC = 4  # podfoldery źródła
MAX_PLIKOW = 2000  # na źródło
MAX_ROZMIAR = 25 * 1024 * 1024  # większych plików pula nie oddaje
MAX_OPIS = 200
MAX_DZIENNIK = 2000  # wpisów; starsze odpadają
_blokada = threading.RLock()


class BladPuli(ValueError):
    """Zła konfiguracja puli: do pokazania wprost w aplikacji."""


@dataclass
class Zrodlo:
    id: str
    rodzaj: str
    tryb: str = ZA_ZGODA
    sciezka: str | None = None  # tylko folder
    typy: list[str] = field(default_factory=lambda: list(TYPY))  # rodzaje plików; pamięć ich nie ma

    @property
    def nazwa(self) -> str:
        if self.rodzaj == FOLDER:
            return f"Folder {Path(self.sciezka or '').name or self.sciezka}"
        return {PLIKI_KAMILA: "Pliki od Kamila", PAMIEC: "Wiedza zespołu z pamięci Kamila"}[self.rodzaj]


@dataclass(frozen=True)
class Element:
    """Jedna rzecz w puli: plik albo fakt. `id` jest stały (z rodzaju i ścieżki), więc prośba może go wskazać."""

    id: str
    zrodlo: str
    rodzaj: str  # "plik" | "fakt" | "procedura"
    nazwa: str
    tryb: str
    rozmiar: int = 0
    sciezka: str | None = None  # tylko na tym komputerze, nigdy do innych Kamili
    tekst: str | None = None  # fakt albo procedura

    def teksty(self) -> list[str]:
        """Po czym rzecz się znajduje: nazwa, folder pliku, treść faktu."""
        folder = [Path(self.sciezka).parent.name] if self.sciezka else []
        return [self.nazwa, *folder, *([self.tekst] if self.tekst else [])]

    def dla_innych(self) -> dict:
        """To, co widzi Kamil innej osoby: bez ścieżki i bez treści (treść przychodzi dopiero z danymi)."""
        # Nazwą faktu na komputerze właściciela jest pierwszych 80 znaków jego treści.
        nazwa = "Ustalenie zespołu" if self.rodzaj == "fakt" and self.tryb == ZA_ZGODA else self.nazwa
        return {"id": self.id, "rodzaj": self.rodzaj, "nazwa": nazwa, "rozmiar": self.rozmiar, "tryb": self.tryb}


def _id(*czesci: str) -> str:
    return hashlib.sha256("|".join(czesci).encode()).hexdigest()[:16]


def _domyslne() -> dict:
    return {
        "opis": "",
        "zrodla": [
            asdict(Zrodlo(PLIKI_KAMILA, PLIKI_KAMILA)),
            asdict(Zrodlo(PAMIEC, PAMIEC, typy=[])),
        ],
        "wykluczone": [],
    }


def _typ_pliku(p: Path) -> str:
    roz = p.suffix.lower()
    for typ, rozszerzenia in TYPY.items():
        if roz in rozszerzenia:
            return typ
    return "inne"


def normalizuj(tekst: str) -> str:
    """Małe litery bez polskich znaków i znaków diakrytycznych: „Ofertę” i „oferte” to to samo."""
    t = unicodedata.normalize("NFKD", tekst.casefold().replace("ł", "l"))
    return "".join(z for z in t if not unicodedata.combining(z))


def slowa(tekst: str) -> list[str]:
    return [w for w in re.findall(r"[0-9a-z]+", normalizuj(tekst)) if len(w) > 1]


def pasuje(zapytanie: str, *teksty: str) -> int:
    """Ile słów zapytania jest w tekstach. Porównujemy początki słów, bo polskie słowa się odmieniają
    („fakturę”, „faktury” → „faktur”); liczby muszą się zgadzać w całości."""
    szukane = slowa(zapytanie)
    if not szukane:
        return 0
    w_tekscie = [w for t in teksty for w in slowa(t)]
    ile = 0
    for s in szukane:
        if s.isdigit():
            ile += any(s in w for w in w_tekscie)
        else:
            rdzen = s[: max(4, len(s) - 2)] if len(s) > 4 else s
            ile += any(w.startswith(rdzen) or (len(w) > 4 and s.startswith(w[: max(4, len(w) - 2)])) for w in w_tekscie)
    return ile


def ile_z(ile: int, limit: int) -> str:
    """Dopisek do nagłówka listy, gdy wynik jej nie mieści."""
    return f"; pokazuję {limit} z {ile}, zawęź słowami albo dni" if ile > limit else ""


def tylko_czesc(zapytanie: str, elementy: list[Element]) -> bool:
    """Czy żadna ze znalezionych rzeczy nie ma wszystkich szukanych słów."""
    ile = len(slowa(zapytanie))
    return bool(elementy) and all(pasuje(zapytanie, *e.teksty()) < ile for e in elementy)


class Pula:
    """Pula jednego komputera. Konfiguracja w pliku JSON w katalogu danych, dziennik jako JSON Lines obok."""

    def __init__(self, katalog_danych: Path):
        self.katalog = Path(katalog_danych)
        self.plik = self.katalog / PLIK
        self.dziennik_plik = self.katalog / DZIENNIK

    # --- konfiguracja -----------------------------------------------------------------------------------------------
    def ustawienia(self) -> dict:
        with _blokada:
            try:
                d = json.loads(self.plik.read_text("utf-8"))
            except (OSError, ValueError):
                return _domyslne()
        return d if isinstance(d, dict) and isinstance(d.get("zrodla"), list) else _domyslne()

    def zrodla(self) -> list[Zrodlo]:
        wynik = []
        for z in self.ustawienia()["zrodla"]:
            try:
                wynik.append(Zrodlo(**{k: z[k] for k in ("id", "rodzaj", "tryb", "sciezka", "typy") if k in z}))
            except TypeError:
                continue
        return wynik

    def opis(self) -> str:
        return str(self.ustawienia().get("opis") or "")

    def zapisz(self, ustawienia: dict) -> dict:
        """Nowa konfiguracja z aplikacji (sprawdzona). Działa od razu, także dla próśb, które już czekają."""
        d = self.sprawdz(ustawienia)
        with _blokada:
            self.katalog.mkdir(parents=True, exist_ok=True)
            fd, tymczasowy = tempfile.mkstemp(dir=self.katalog, prefix=".wspolne-")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
            os.replace(tymczasowy, self.plik)
        return d

    @staticmethod
    def sprawdz(u: dict) -> dict:
        if not isinstance(u, dict):
            raise BladPuli("Nie udało się zapisać wspólnych rzeczy. Odśwież okno i spróbuj jeszcze raz.")
        opis = " ".join(str(u.get("opis") or "").split())[:MAX_OPIS]
        zrodla, widziane = [], set()
        for z in u.get("zrodla") or []:
            if not isinstance(z, dict):
                raise BladPuli("Nie udało się zapisać tego folderu. Usuń go z listy i dodaj jeszcze raz.")
            rodzaj, tryb = z.get("rodzaj"), z.get("tryb", ZA_ZGODA)
            if rodzaj not in RODZAJE_ZRODEL:
                raise BladPuli(f"nieznane źródło: {rodzaj}")
            if tryb not in TRYBY:
                raise BladPuli(f"nieznany tryb: {tryb}")
            # Bez wyboru rodzajów: wszystkie rodzaje plików (pamięć rodzajów nie ma).
            typy = [t for t in z.get("typy", list(TYPY)) if t in TYPY] if rodzaj != PAMIEC else []
            sciezka = None
            if rodzaj == FOLDER:
                sciezka = str(z.get("sciezka") or "")
                p = Path(sciezka).expanduser()
                if not p.is_absolute() or not p.is_dir():
                    raise BladPuli(f"nie ma takiego folderu: {sciezka}")
                sciezka = str(p.resolve())
                if Path(sciezka) in (Path.home().resolve(), Path(Path(sciezka).anchor)):
                    raise BladPuli("wybierz konkretny folder, nie cały dysk ani cały folder domowy")
                zid = _id(FOLDER, sciezka)
            else:
                zid = rodzaj
            if zid in widziane:
                continue
            widziane.add(zid)
            zrodla.append(asdict(Zrodlo(zid, rodzaj, tryb, sciezka, typy)))
        wykluczone = [str(x) for x in (u.get("wykluczone") or []) if re.fullmatch(r"[0-9a-f]{16}", str(x))]
        return {"opis": opis, "zrodla": zrodla, "wykluczone": sorted(set(wykluczone))}

    def wyklucz(self, id_: str, wyklucz: bool = True) -> dict:
        u = self.ustawienia()
        w = set(u.get("wykluczone") or [])
        (w.add if wyklucz else w.discard)(id_)
        return self.zapisz({**u, "wykluczone": sorted(w)})

    # --- zawartość --------------------------------------------------------------------------------------------------
    def elementy(self, *, z_wykluczonymi: bool = False) -> list[Element]:
        """Wszystko, co jest w puli (bez źródeł „nigdy”), w kolejności źródeł."""
        wykluczone = set(self.ustawienia().get("wykluczone") or [])
        wynik = []
        for z in self.zrodla():
            if z.tryb == NIGDY:
                continue
            for e in self._ze_zrodla(z):
                if z_wykluczonymi or e.id not in wykluczone:
                    wynik.append(e)
        return wynik

    def _ze_zrodla(self, z: Zrodlo) -> Iterator[Element]:
        if z.rodzaj == FOLDER and z.sciezka:
            yield from self._pliki(z, Path(z.sciezka), MAX_GLEBOKOSC)
        elif z.rodzaj == PLIKI_KAMILA:
            yield from self._pliki(z, self.katalog / "pliki", 1)
        elif z.rodzaj == PAMIEC:
            yield from self._pamiec(z)

    def _pliki(self, z: Zrodlo, korzen: Path, glebokosc: int) -> Iterator[Element]:
        if not korzen.is_dir() or korzen.is_symlink() or korzen.resolve() != korzen.absolute():
            return
        ile = 0
        for katalog, podkatalogi, nazwy in os.walk(korzen):
            poziom = len(Path(katalog).relative_to(korzen).parts)
            podkatalogi[:] = [d for d in sorted(podkatalogi) if not d.startswith(".") and poziom < glebokosc]
            for n in sorted(nazwy):
                p = Path(katalog) / n
                if n.startswith(".") or p.is_symlink() or not p.is_file() or _typ_pliku(p) not in z.typy:
                    continue
                try:
                    rozmiar = p.stat().st_size
                except OSError:
                    continue
                if rozmiar > MAX_ROZMIAR:
                    continue
                yield Element(_id("plik", str(p.resolve())), z.id, "plik", n, z.tryb, rozmiar, str(p.resolve()))
                ile += 1
                if ile >= MAX_PLIKOW:
                    return

    def _pamiec(self, z: Zrodlo) -> Iterator[Element]:
        from openkamil import pamiec

        g = pamiec.Gdzie(pamiec.WLASCICIEL)
        for f in pamiec.fakty(g):
            if f.zakres == "zespol":  # prywatne fakty osoby nigdy nie wychodzą
                yield Element(_id("fakt", str(f.id)), z.id, "fakt", f.tekst[:80], z.tryb, len(f.tekst), tekst=f.tekst)
        for p in pamiec.procedury(g):
            if p.zakres == "zespol":
                tekst = f"Procedura „{p.nazwa}” ({p.opis}):\n{p.tresc}"
                yield Element(_id("procedura", p.nazwa), z.id, "procedura", p.nazwa, z.tryb, len(tekst), tekst=tekst)

    def element(self, id_: str) -> Element | None:
        return next((e for e in self.elementy() if e.id == id_), None)

    def szukaj(self, czego: str, limit: int = 10) -> list[Element]:
        """Elementy puli pasujące do zapytania, najlepsze pierwsze (nazwa pliku, folder albo treść faktu)."""
        wyniki = []
        for e in self.elementy():
            if trafienia := pasuje(czego, *e.teksty()):
                wyniki.append((trafienia, e))
        najlepsze = max((t for t, _ in wyniki), default=0)
        # Gdy coś pasuje do wszystkich słów, słabsze trafienia tylko zaśmiecają odpowiedź.
        wyniki = [(t, e) for t, e in wyniki if t == najlepsze or t >= 2]
        wyniki.sort(key=lambda te: -te[0])
        return [e for _, e in wyniki[:limit]]

    # --- dziennik ---------------------------------------------------------------------------------------------------
    def zapisz_w_dzienniku(self, *, kto: str, nazwa: str, elementy: list[Element], po_co: str, jak: str) -> None:
        """Co i komu oddał Kamil tego komputera. `jak`: "bez_pytania" albo "po_zgodzie"."""
        wpis = {
            "czas": datetime.now(UTC).isoformat(timespec="seconds"),
            "kto": kto,
            "nazwa": nazwa,
            "elementy": [{"id": e.id, "nazwa": e.nazwa, "rodzaj": e.rodzaj} for e in elementy],
            "po_co": po_co[:300],
            "jak": jak,
        }
        with _blokada:
            self.katalog.mkdir(parents=True, exist_ok=True)
            linie = self._linie()[-(MAX_DZIENNIK - 1) :]
            linie.append(json.dumps(wpis, ensure_ascii=False))
            fd, tymczasowy = tempfile.mkstemp(dir=self.katalog, prefix=".wspolne-dziennik-")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("\n".join(linie) + "\n")
            os.replace(tymczasowy, self.dziennik_plik)

    def _linie(self) -> list[str]:
        try:
            return [x for x in self.dziennik_plik.read_text("utf-8").splitlines() if x.strip()]
        except OSError:
            return []

    def dziennik(self, ile: int = 100) -> list[dict]:
        """Najnowsze wpisy pierwsze."""
        wynik = []
        for linia in reversed(self._linie()):
            try:
                wynik.append(json.loads(linia))
            except ValueError:
                continue
            if len(wynik) >= ile:
                break
        return wynik


def pula() -> Pula:
    from openkamil.config import ustawienia

    return Pula(Path(ustawienia().katalog_danych))
