"""Treść prezentacji PowerPoint: slajdy razem z komentarzami, ukrytymi slajdami, schematami SmartArt i notatkami."""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil import obrazy_w_tresci
from openkamil.zmiany_wspolne import skrot

log = logging.getLogger(__name__)
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_ALT = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"


def _n(x: Any) -> str:
    return x.tag.rpartition("}")[2] if isinstance(x.tag, str) else ""


def _tekst(x: Any) -> str:
    """Tekst z akapitów DrawingML, każdy akapit osobno."""
    akapity = ["".join(t.text or "" for t in a.iter() if _n(t) == "t") for a in x.iter() if _n(a) == "p"]
    return " ".join(" ".join(akapity).split())


def _czesci(czesc: Any, rodzaj: str) -> Iterator[Any]:
    """Drzewa XML części powiązanych ze slajdem albo całą prezentacją."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    for r in czesc.rels.values():
        if not r.is_external and r.reltype.rpartition("/")[2] == rodzaj:
            yield etree.parse(io.BytesIO(r.target_part.blob), parser).getroot()


def _autorzy(prezentacja: Any) -> dict[str, str]:
    return {
        a.get("id") or "": a.get("name") or ""
        for rodzaj in ("commentAuthors", "authors")
        for drzewo in _czesci(prezentacja.part, rodzaj)
        for a in drzewo
        if _n(a) in ("cmAuthor", "author")
    }


def _komentarze(slajd: Any, autorzy: dict[str, str]) -> list[str]:
    ksztalty = {
        x.get("id"): _tekst(k) for k in slajd._element.iter() if _n(k) == "sp" for x in k.iter() if _n(x) == "cNvPr"
    }
    wynik = []
    for drzewo in _czesci(slajd.part, "comments"):
        for k in drzewo.iter():
            if _n(k) not in ("cm", "reply"):
                continue
            tresc = next((x for x in k if _n(x) in ("text", "txBody")), None)
            tekst = "" if tresc is None else " ".join((tresc.text or "").split()) or _tekst(tresc)
            if not tekst:
                continue
            przy = ""
            if _n(k) == "cm":
                for x in (y for y in k if _n(y).endswith("MkLst")):
                    ksztalt = next((ksztalty.get(m.get("id"), "") for m in x.iter() if _n(m) == "spMk"), "")
                    przy = ksztalt or przy
            opis = [
                "odpowiedź" if _n(k) == "reply" else "",
                autorzy.get(k.get("authorId") or "", ""),
                "załatwione" if k.get("status") in ("resolved", "closed") else "",
            ]
            podpis = ", ".join(filter(None, opis))
            wynik.append(
                f"Komentarz{f' ({podpis})' if podpis else ''}{f' przy „{skrot(przy)}”' if przy else ''}: "
                f"{skrot(tekst, 600)}"
            )
    return wynik


def _schemat(slajd: Any, ramka: Any) -> list[str]:
    """SmartArt: tekst pól z wcięciem według poziomu."""
    rel = next((x.get(f"{_R}dm") for x in ramka.iter() if _n(x) == "relIds"), None)
    if not rel:
        return []
    drzewo = etree.fromstring(slajd.part.related_part(rel).blob, etree.XMLParser(resolve_entities=False))
    pola = {p.get("modelId"): p for p in drzewo.iter() if _n(p) == "pt"}
    dzieci: dict[str, list[tuple[int, str]]] = {}
    for x in drzewo.iter():
        if _n(x) == "cxn" and x.get("type", "parOf") == "parOf":
            dzieci.setdefault(x.get("srcId"), []).append((int(x.get("srcOrd") or 0), x.get("destId")))
    linie: list[str] = []
    byly: set[str] = set()

    def zejdz(nr: str, poziom: int) -> None:
        if nr in byly or nr not in pola:
            return
        byly.add(nr)
        if tekst := _tekst(pola[nr]):
            linie.append("  " * poziom + f"- {tekst}")
            poziom += 1
        for _, d in sorted(dzieci.get(nr, [])):
            zejdz(d, poziom)

    for nr, p in pola.items():
        if p.get("type") == "doc":
            zejdz(nr, 0)
    for nr, p in pola.items():  # pole poza drzewem
        if p.get("type", "node") in ("node", "asst"):
            zejdz(nr, 0)
    return ["Schemat:", *linie] if linie else []


def _ksztalty(grupa: Any) -> Iterator[Any]:
    for k in grupa:
        if hasattr(k, "shapes"):  # grupa kształtów
            yield from _ksztalty(k.shapes)
        else:
            yield k


def _znaki(slajd: Any, el: Any, zbior: obrazy_w_tresci.Zbior | None) -> list[str]:
    """Znaki obrazów z tego elementu slajdu, do zamiany na ich treść."""
    wynik: dict[str, None] = {}
    for x in el.iter() if zbior is not None else ():
        o = obrazy_w_tresci.z_xml(x)
        rel = slajd.part.rels.get(o[0]) if o else None
        if zbior is not None and o and rel is not None and not rel.is_external:
            wynik[zbior.znak(str(rel.target_part.partname).lstrip("/"), o[1])] = None
    return [x for x in wynik if x]


def _slajd(
    slajd: Any, wiersze: Callable[[list[list[Any]]], str], zbior: obrazy_w_tresci.Zbior | None = None
) -> list[str]:
    linie, obrazy = [], []
    for k in _ksztalty(slajd.shapes):
        if k.has_text_frame and k.text_frame.text.strip():
            linie.append(k.text_frame.text.strip())
        elif getattr(k, "has_table", False):
            linie.append(wiersze([[c.text for c in w.cells] for w in k.table.rows]))
        elif getattr(k, "has_chart", False):
            kategorie = [str(c) for w in k.chart.plots for c in w.categories]
            serie = [[s.name, *s.values] for w in k.chart.plots for s in w.series]
            linie.append("Wykres:\n" + wiersze([["", *kategorie], *serie]))
        elif _n(k._element) == "graphicFrame":
            linie += _schemat(slajd, k._element)
        elif _n(k._element) == "pic":
            opis = next((x.get("descr") or "" for x in k._element.iter() if _n(x) == "cNvPr"), "")
            znak = "".join(f" {x}" for x in _znaki(slajd, k._element, zbior))
            obrazy.append((f"„{skrot(opis, 200)}”" if opis.strip() else "bez opisu") + znak)
    # Nowsze kształty PowerPoint zapisuje w dwóch wersjach; biblioteka je pomija, więc bierzemy pierwszą.
    for x in slajd._element.iter(f"{_ALT}Choice"):
        if x.getparent().getparent() is not None and (t := _tekst(x)):
            linie.append(t)
    if obrazy:
        linie.append(f"Obrazy na slajdzie: {len(obrazy)} ({', '.join(obrazy)})")
    if inne := [x for x in _znaki(slajd, slajd._element, zbior) if not any(x in o for o in obrazy)]:
        linie.append(f"Obraz w tle albo w kształcie: {', '.join(inne)}")
    return linie


def czytaj(
    p: Path,
    wiersze: Callable[[list[list[Any]]], str],
    *,
    uwagi: bool = True,
    obrazy: obrazy_w_tresci.Zbior | None = None,
) -> str:
    """`wiersze` zamienia tabelę na tekst. Bez `uwagi`: sama treść slajdów, np. do porównania dwóch wersji. `obrazy`
    zbiera obrazy, a w ich miejscu zostawia znaki dla obrazy_w_tresci.rozwin."""
    from pptx import Presentation

    prezentacja = Presentation(str(p))
    slajdy, ukryte, komentarzy = [], [], 0
    try:
        autorzy = _autorzy(prezentacja) if uwagi else {}
    except Exception:  # dziwny zapis komentarzy nie zabiera treści slajdów
        log.exception("autorzy komentarzy prezentacji")
        autorzy = {}
    for nr, slajd in enumerate(prezentacja.slides, 1):
        ukryty = slajd._element.get("show") in ("0", "false")
        if ukryty:
            ukryte.append(str(nr))
        linie = [f"[slajd {nr}{', ukryty: nie pojawia się w pokazie' if ukryty and uwagi else ''}]"]
        linie += _slajd(slajd, wiersze, obrazy)
        if slajd.has_notes_slide and slajd.notes_slide.notes_text_frame is not None:
            notatki = slajd.notes_slide.notes_text_frame.text.strip()
            if notatki:
                linie.append(f"Notatki: {notatki}")
        if uwagi:
            try:
                k = _komentarze(slajd, autorzy)
            except Exception:
                log.exception("komentarze prezentacji")
                k = []
            komentarzy += len(k)
            linie += k
        slajdy.append("\n".join(linie))
    wstep = f"Prezentacja, slajdów: {len(slajdy)}."
    if uwagi:
        wstep += f" Ukryte slajdy: {', '.join(ukryte)}." if ukryte else ""
        wstep += f" Komentarzy: {komentarzy} (stoją pod swoimi slajdami)." if komentarzy else ""
    return f"{wstep} Wygląd pokaże plik_podglad.\n\n" + "\n\n".join(slajdy)
