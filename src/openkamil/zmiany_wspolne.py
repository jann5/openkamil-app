"""Wspólne dla zmian w gotowych plikach Office: paczka, z której ruszamy tylko zmienione części, i szukanie tekstu."""

import difflib
import itertools
import os
import posixpath
import re
import shutil
import tempfile
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil.pamiec import BladPamieci

_TYPY = "http://schemas.openxmlformats.org/package/2006/content-types"
_POWIAZANIA = "http://schemas.openxmlformats.org/package/2006/relationships"
MAX_CZESC = 40 * 1024 * 1024  # rozpakowany XML; w pamięci zajmuje kilka razy tyle


class Paczka:
    """Plik Office (ZIP). Część, której nie zmieniamy, przechodzi do nowego pliku bajt w bajt."""

    def __init__(self, plik: Path):
        self.plik = plik
        self.z = zipfile.ZipFile(plik)
        self.nazwy = set(self.z.namelist())
        self.zmienione: set[str] = set()
        self._drzewa: dict[str, Any] = {}
        self._bajty: dict[str, bytes] = {}

    def __enter__(self) -> "Paczka":
        return self

    def __exit__(self, *_: object) -> None:
        self.z.close()

    def dane(self, nazwa: str) -> bytes:
        if nazwa in self._bajty:
            return self._bajty[nazwa]
        if self.z.getinfo(nazwa).file_size > MAX_CZESC:
            raise BladPamieci(
                f"{self.plik.name} jest za duży do zmiany tym narzędziem. Zmień go programem w kod_uruchom albo poproś o "
                "mniejszy plik (tylko potrzebny arkusz lub rozdział)"
            )
        return self.z.read(nazwa)

    def xml(self, nazwa: str, *, zmiana: bool = True) -> Any:
        """Drzewo części. `zmiana`: wywołujący ją zmieni, więc zapisz ją od nowa."""
        if nazwa not in self._drzewa:
            try:
                parser = etree.XMLParser(resolve_entities=False, no_network=True)
                self._drzewa[nazwa] = etree.fromstring(self.dane(nazwa), parser)
            except (KeyError, etree.XMLSyntaxError) as e:
                raise BladPamieci(f"{self.plik.name}: plik jest uszkodzony (część {nazwa})") from e
        if zmiana:
            self.zmienione.add(nazwa)
        return self._drzewa[nazwa]

    def zmien(self, nazwa: str) -> None:
        self.zmienione.add(nazwa)

    def podmien(self, nazwa: str, dane: bytes) -> None:
        self._bajty[nazwa] = dane
        self.zmienione.add(nazwa)

    def powiazane(self, nazwa: str) -> Iterator[tuple[str, str]]:
        """(rodzaj, część) z powiązań tej części, np. ("table", "xl/tables/table1.xml")."""
        folder, plik = posixpath.split(nazwa)
        rels = f"{folder}/_rels/{plik}.rels"
        if rels not in self.nazwy:
            return
        for r in self.xml(rels, zmiana=False):
            if r.get("TargetMode") != "External" and (cel := r.get("Target")):
                pelna = cel.lstrip("/") if cel.startswith("/") else posixpath.normpath(posixpath.join(folder, cel))
                yield (r.get("Type") or "").rpartition("/")[2], pelna

    def rodzaje(self) -> dict[str, str]:
        """Część -> jej rodzaj z [Content_Types].xml."""
        return {
            el.get("PartName").lstrip("/"): el.get("ContentType") or ""
            for el in self.xml("[Content_Types].xml", zmiana=False)
            if el.get("PartName")
        }

    def wolna_nazwa(self, wzor: str) -> str:
        """Pierwsza wolna nazwa części, np. „xl/comments{}.xml” -> „xl/comments3.xml”."""
        zajete = {n.lower() for n in self.nazwy}
        return next(n for i in itertools.count(1) if (n := wzor.format(i)).lower() not in zajete)

    def dodaj(self, nazwa: str, tresc: Any, rodzaj: str, do: str, powiazanie: str) -> str:
        """Nowa część (drzewo XML albo bajty) podpięta do części `do`. Zwraca id powiązania."""
        self.nazwy.add(nazwa)
        if isinstance(tresc, bytes):
            self._bajty[nazwa] = tresc
        else:
            self._drzewa[nazwa] = tresc
        self.zmienione.add(nazwa)
        typy = self.xml("[Content_Types].xml")
        if nazwa.endswith(".vml"):  # rysunki Excel zapisuje przez końcówkę, nie po nazwie
            if not any((x.get("Extension") or "").lower() == "vml" for x in typy):
                typy.insert(0, etree.Element(f"{{{_TYPY}}}Default", Extension="vml", ContentType=rodzaj))
        else:
            etree.SubElement(typy, f"{{{_TYPY}}}Override", PartName=f"/{nazwa}", ContentType=rodzaj)
        folder, plik = posixpath.split(do)
        rels = f"{folder}/_rels/{plik}.rels"
        if rels not in self.nazwy:
            self.nazwy.add(rels)
            self._drzewa[rels] = etree.Element(f"{{{_POWIAZANIA}}}Relationships", nsmap={None: _POWIAZANIA})
        powiazania = self.xml(rels)
        zajete = {r.get("Id") for r in powiazania}
        nr = next(f"rId{i}" for i in itertools.count(1) if f"rId{i}" not in zajete)
        etree.SubElement(
            powiazania,
            f"{{{_POWIAZANIA}}}Relationship",
            Id=nr,
            Type=powiazanie,
            Target=posixpath.relpath(nazwa, folder),
        )
        return nr

    def usun_czesc(self, nazwa: str) -> None:
        if nazwa not in self.nazwy:
            return
        folder, _, plik = nazwa.rpartition("/")
        self.nazwy -= {nazwa, f"{folder}/_rels/{plik}.rels"}
        for n in [x for x in self.nazwy if x == "[Content_Types].xml" or x.endswith(".rels")]:
            for el in list(self.xml(n, zmiana=False)):
                cel = el.get("PartName") or (el.get("Target") if el.get("TargetMode") != "External" else None)
                if cel and cel.rpartition("/")[2] == nazwa.rpartition("/")[2]:
                    el.getparent().remove(el)
                    self.zmienione.add(n)

    def zapisz(self, cel: Path) -> None:
        uchwyt, tymczasowy = tempfile.mkstemp(dir=cel.parent, prefix=".zmieniany-", suffix=cel.suffix)
        os.close(uchwyt)
        try:
            with zipfile.ZipFile(tymczasowy, "w", zipfile.ZIP_DEFLATED) as nowy:
                for info in self.z.infolist():
                    if info.filename not in self.nazwy:
                        continue
                    if info.filename not in self.zmienione:
                        nowy.writestr(info, self.z.read(info), compress_type=info.compress_type)
                        continue
                    tresc = self._bajty.get(info.filename)
                    if tresc is None:
                        tresc = etree.tostring(
                            self._drzewa[info.filename], xml_declaration=True, encoding="UTF-8", standalone=True
                        )
                    nowy.writestr(info, tresc, compress_type=info.compress_type)
                for nazwa in sorted(self.nazwy - set(self.z.namelist())):
                    tresc = self._bajty.get(nazwa)
                    if tresc is None:
                        tresc = etree.tostring(
                            self._drzewa[nazwa], xml_declaration=True, encoding="UTF-8", standalone=True
                        )
                    nowy.writestr(nazwa, tresc)
            shutil.copymode(self.plik, tymczasowy)
            self.z.close()  # Windows nie podmieni pliku, który jest otwarty
            os.replace(tymczasowy, cel)
        finally:
            Path(tymczasowy).unlink(missing_ok=True)


# --- tekst -------------------------------------------------------------------------------------------------------------

# Znaki, które człowiek i model piszą zamiennie, a w pliku bywają inne. Po jednym znaku, więc miejsca się nie przesuwają.
_ROWNE = str.maketrans(
    {"\xa0": " ", "\u202f": " ", "„": '"', "”": '"', "“": '"', "’": "'", "‘": "'", "–": "-", "—": "-"}
)
_KROPKI = re.compile(r"[.…]{3,}|_{3,}")


class Wzorzec:
    """Szukany tekst. Odstępy, rodzaj cudzysłowu i myślnika oraz długość wykropkowanego miejsca („......”) mogą być inne niż
    w pliku; wielkość liter musi się zgadzać."""

    def __init__(self, szukane: str):
        t = szukane.translate(_ROWNE).strip()
        if not t:
            raise BladPamieci("znajdz: podaj tekst z pliku")
        czesci, od = [], 0
        for m in _KROPKI.finditer(t):
            czesci += [self._zwykly(t[od : m.start()]), r"_{3,}" if m.group()[0] == "_" else r"[.…]+"]
            od = m.end()
        self._wzor = re.compile("".join([*czesci, self._zwykly(t[od:])]))

    @staticmethod
    def _zwykly(t: str) -> str:
        return r"\s+".join(re.escape(x) for x in re.split(r"\s+", t))

    def znajdz(self, tekst: str) -> list[tuple[int, int]]:
        return [m.span() for m in self._wzor.finditer(tekst.translate(_ROWNE)) if m.end() > m.start()]


def skrot(t: str, ile: int = 80) -> str:
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= ile else t[: ile - 1] + "…"


def podobne(szukane: str, teksty: list[str]) -> str:
    """Podpowiedź do „nie ma takiego tekstu”: najbliższe miejsca z pliku."""
    male = {skrot(t, 300).casefold(): t for t in teksty if t.strip()}
    cel = skrot(szukane, 300).casefold()
    slowa = re.findall(r"\w{4,}", cel)
    blisko = [m for m in male if cel in m][:3] or difflib.get_close_matches(cel, list(male)[:3000], 3, 0.5)
    if not blisko and slowa:
        blisko = sorted(male, key=lambda m: -sum(x in m for x in slowa))[:2]
        blisko = [m for m in blisko if any(x in m for x in slowa)]
    if not blisko:
        return " Przeczytaj plik (plik_czytaj) i przepisz tekst dokładnie tak, jak tam stoi"
    return " Najbliżej: " + "; ".join(f"„{skrot(male[m], 160)}”" for m in blisko)


PUSTE = re.compile(r"[.…]{4,}|…{2,}|_{4,}|\{\{[^{}\n]+\}\}|<<[^<>\n]+>>|\[[^\W\d_][^\]\n]{2,60}\]")


def puste_miejsca(teksty: list[str]) -> str:
    """Miejsca do wypełnienia, które zostały w pliku: żeby wzór nie poszedł do człowieka z kropkami zamiast danych."""
    miejsca = [
        skrot(t[max(0, m.start() - 40) : m.start()] + skrot(m.group(), 30), 80)
        for t in teksty
        for m in PUSTE.finditer(t)
    ]
    if not miejsca:
        return ""
    reszta = f" i {len(miejsca) - 8} dalszych" if len(miejsca) > 8 else ""
    return (
        f"Zostały miejsca, które wyglądają na niewypełnione: {'; '.join(f'„{m}”' for m in miejsca[:8])}{reszta}. Wypełnij te, "
        "do których masz dane, a o resztę zapytaj człowieka"
    )
