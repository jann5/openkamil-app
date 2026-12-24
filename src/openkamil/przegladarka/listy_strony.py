"""Rozwijane listy (<select>) na karcie, na której pomaga człowiek z daleka.

Przeglądarka rysuje rozwiniętą listę poza stroną, więc na obrazie karty jej nie widać. Zamiast klikać w taką listę,
czytamy z niej pozycje i pokazujemy je człowiekowi jako zwykłą listę do wyboru (okienko typu `lista`). Lista bywa w
ramce innej firmy (np. płatność), więc szukamy też tam. Kamil tego nie dostaje: to tylko dla człowieka.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field

from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony, Polaczenie

MAKS_POZYCJI = 2000
MAKS_ZNAKOW = 60_000
MAKS_WIADOMOSC = 100_000  # tyle znaków listy mieści jedna wiadomość na telefon (telefon.MAX_TRESC)
MAKS_TEKST = 160
RAMEK = 4  # tyle ramek obcych stron jedna w drugiej

Wyslij = Callable[[str, dict], dict]

# Element pod palcem: przez shadow DOM i ramki tej samej strony. Do ramki obcej strony wchodzi `_do_ramki`.
_ZNAJDZ = """((x, y) => {
  let d = document, e = null;
  for (let i = 0; i < 20; i++) {
    e = d.elementFromPoint(x, y);
    while (e && e.shadowRoot) { const g = e.shadowRoot.elementFromPoint(x, y); if (!g || g === e) break; e = g; }
    if (!e || e.tagName !== "IFRAME") break;
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    x -= r.left + e.clientLeft + parseFloat(s.paddingLeft); y -= r.top + e.clientTop + parseFloat(s.paddingTop);
    let w = null;
    try { w = e.contentDocument; } catch { /* inna strona */ }
    if (!w) return { ramka: e, x, y };
    d = w;
  }
  const l = e && e.closest("select");
  if (!l || l.matches(":disabled") || l.multiple || l.size > 1 || getComputedStyle(l).appearance === "base-select") return null;
  return { lista: l };
})(%s, %s)"""
_CZYTAJ = """function (od, pozycji, znakow, tekst) {
  if (!this.isConnected) return null;
  const czysc = (t) => (t || "").replace(/\\s+/g, " ").trim().slice(0, tekst);
  const podpis = this.labels && this.labels[0], opcje = [];
  let ile = 0, dalej = null;
  for (let i = od; i < this.options.length; i++) {
    const o = this.options[i], g = o.parentElement && o.parentElement.tagName === "OPTGROUP" ? o.parentElement : null;
    if (o.hidden || (g && g.hidden) || getComputedStyle(o).display === "none") continue;
    const t = czysc(o.label || o.text);
    ile += t.length;
    if (opcje.length >= pozycji || ile > znakow) { dalej = i; break; }
    const w = { nr: i, tekst: t };
    if (g) w.grupa = czysc(g.label);
    if (o.disabled || (g && g.disabled)) w.nie = true;
    if (o.selected) w.jest = true;
    opcje.push(w);
  }
  return { tekst: czysc(this.getAttribute("aria-label") || (podpis && podpis.innerText) || this.title), opcje, dalej };
}"""
# `napis`: pozycja, którą człowiek widział. Gdy strona podmieniła listę, numer mógłby wskazać coś innego.
_WYBIERZ = """function (nr, napis, tekst) {
  const o = this.isConnected && this.options[nr];
  if (!o || o.disabled || (o.label || o.text || "").replace(/\\s+/g, " ").trim().slice(0, tekst) !== napis) return false;
  this.focus();
  if (this.selectedIndex !== nr) {
    this.selectedIndex = nr;
    for (const z of ["input", "change"]) this.dispatchEvent(new Event(z, { bubbles: true, composed: true }));
  }
  return true;
}"""


@dataclass
class _Otwarta:
    id: str
    wyslij: Wyslij
    obiekt: str
    ramki: list[Polaczenie]
    napisy: dict[int, str] = field(default_factory=dict)
    od: int = 0  # bardzo długą listę człowiek ogląda po kawałku


class Listy:
    """Otwarte listy, najwyżej jedna na prośbę do człowieka. `ramka(id)`: połączenie z ramką obcej strony."""

    def __init__(self, ramka: Callable[[str], Polaczenie]) -> None:
        self._ramka = ramka
        self._otwarte: dict[str, _Otwarta] = {}
        self._zamek = threading.RLock()  # obraz i ruchy człowieka idą z różnych wątków

    def otworz(self, prosba: str, wyslij: Wyslij, x: float, y: float) -> bool:
        """Czy pod tym miejscem jest rozwijana lista. Od teraz pokazuje ją `otwarta`."""
        with self._zamek:
            self.zamknij(prosba)
            ramki: list[Polaczenie] = []
            swiat: dict = {}
            try:
                for _ in range(RAMEK + 1):
                    par = {"expression": _ZNAJDZ % (float(x), float(y)), **swiat}
                    if not (id_ := (wyslij("Runtime.evaluate", par).get("result") or {}).get("objectId")):
                        break
                    if lista := _pole(wyslij, id_, "lista"):
                        _wywolaj(wyslij, lista, "function () { this.focus(); }")
                        self._otwarte[prosba] = _Otwarta(secrets.token_hex(4), wyslij, lista, ramki)
                        return True
                    m = _wywolaj(wyslij, id_, "function () { return { x: this.x, y: this.y }; }")
                    x, y = m["x"], m["y"]
                    wyslij, swiat = self._do_ramki(wyslij, _pole(wyslij, id_, "ramka"), ramki)
            except OkienkoStrony:
                _pozamykaj(ramki)
                raise
            except (BladCDP, KeyError, TypeError):  # ramka zniknęła w międzyczasie: zostaje zwykły klik
                pass
            _pozamykaj(ramki)
            return False

    def _do_ramki(self, wyslij: Wyslij, ramka: str | None, ramki: list[Polaczenie]) -> tuple[Wyslij, dict]:
        """Ramka w tym samym procesie co strona ma tu swój świat; ramka w osobnym procesie ma osobne połączenie."""
        wezel = wyslij("DOM.describeNode", {"objectId": ramka}).get("node") or {}
        id_ = str(wezel["frameId"])
        try:
            return wyslij, {"contextId": wyslij("Page.createIsolatedWorld", {"frameId": id_})["executionContextId"]}
        except OkienkoStrony:
            raise
        except (BladCDP, KeyError):
            ramki.append(self._ramka(id_))
            return ramki[-1].wyslij, {}

    def otwarta(self, prosba: str) -> dict | None:
        """Lista do pokazania człowiekowi. Czytana za każdym razem: strona nieraz wczytuje pozycje dopiero po otwarciu."""
        with self._zamek:
            if (o := self._otwarte.get(prosba)) is None:
                return None
            w = None
            with suppress(BladCDP):
                w = _wywolaj(o.wyslij, o.obiekt, _CZYTAJ, o.od, MAKS_POZYCJI, MAKS_ZNAKOW, MAKS_TEKST)
            if not isinstance(w, dict):  # strona się zmieniła: listy już nie ma
                self.zamknij(prosba)
                return None
            opcje = w["opcje"]
            while len(json.dumps(opcje)) > MAKS_WIADOMOSC:
                ile = len(opcje) * 3 // 4
                opcje, w["dalej"] = opcje[:ile], opcje[ile]["nr"]
            o.napisy = {p["nr"]: p["tekst"] for p in opcje if not p.get("nie")}
            return {"id": o.id, "typ": "lista", "tekst": w["tekst"], "opcje": opcje, "od": o.od, "dalej": w["dalej"]}

    def ma(self, prosba: str, id_: str) -> bool:
        with self._zamek:
            return (o := self._otwarte.get(prosba)) is not None and o.id == id_

    def pokaz_od(self, prosba: str, nr: int) -> None:
        with self._zamek:
            if (o := self._otwarte.get(prosba)) is not None:
                o.od = nr

    def wybierz(self, prosba: str, id_: str, nr: int) -> bool:
        with self._zamek:
            o = self._otwarte.get(prosba)
            if o is None or o.id != id_ or nr not in o.napisy:
                return False
            try:
                return _wywolaj(o.wyslij, o.obiekt, _WYBIERZ, nr, o.napisy[nr], MAKS_TEKST) is True
            finally:
                self.zamknij(prosba)

    def zamknij(self, prosba: str) -> None:
        with self._zamek:
            if (o := self._otwarte.pop(prosba, None)) is not None:
                _pozamykaj(o.ramki)


def _pozamykaj(ramki: list[Polaczenie]) -> None:
    for r in ramki:
        r.zamknij()


def _pole(wyslij: Wyslij, obiekt: str, nazwa: str) -> str | None:
    par = {"objectId": obiekt, "functionDeclaration": f"function () {{ return this.{nazwa} || null; }}"}
    return (wyslij("Runtime.callFunctionOn", par).get("result") or {}).get("objectId")


def _wywolaj(wyslij: Wyslij, obiekt: str, funkcja: str, *argumenty: object):  # noqa: ANN202 - JSON ze strony
    par = {
        "objectId": obiekt,
        "functionDeclaration": funkcja,
        "arguments": [{"value": a} for a in argumenty],
        "returnByValue": True,
    }
    return (wyslij("Runtime.callFunctionOn", par).get("result") or {}).get("value")
