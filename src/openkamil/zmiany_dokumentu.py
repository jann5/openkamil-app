"""Zmiany w gotowym Wordzie i PowerPoincie: podmiana tekstu, dopisane i usunięte akapity oraz wiersze tabel.

Tekst na stronie bywa w pliku pocięty na wiele kawałków z osobnym wyglądem. Zmieniamy tylko te słowa, które są inne, a
nowe biorą wygląd starych, więc wzór umowy zostaje wzorem: czcionki, numeracja, tabele i nagłówki się nie ruszają.
"""

import difflib
import re
import zipfile
from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lxml import etree

from openkamil.pamiec import BladPamieci
from openkamil.tresc_word import NumeryWorda
from openkamil.zmiany_wspolne import Paczka, Wzorzec, podobne, puste_miejsca, skrot

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
XML = "http://www.w3.org/XML/1998/namespace"
AUTOR = "Kamil"
CZESCI_WORDA = (
    "document.main+xml",
    "template.main+xml",
    "document.macroEnabled.main+xml",
    "header+xml",
    "footer+xml",
    "footnotes+xml",
    "endnotes+xml",
)
_SLOWA = re.compile(r"\w+|\s+|([^\w\s])\1*")
NUMERY_NADAJE_WORD = "Numery punktów nadaje w tym pliku Word: nie wpisałem ich do tekstu, przeliczą się same"
_WYGLAD = ("rPr", "pPr", "tcPr", "trPr", "tblPrEx", "sdtPr")


def _nazwa(el: Any) -> str:
    return etree.QName(el).localname if isinstance(el.tag, str) else ""


def _ns(el: Any) -> str:
    return etree.QName(el).namespace or ""


# --- tekst akapitu -----------------------------------------------------------------------------------------------------


def _znak(el: Any) -> str | None:
    """Tekst, który daje element w kawałku tekstu; None: element nie jest tekstem (rysunek, pole, wygląd)."""
    match _nazwa(el):
        case "t":
            return el.text or ""
        case "tab" | "ptab":
            return "\t"
        case "br" | "cr":
            return "\n"
        case "noBreakHyphen":
            return "-"
    return None


def _tekst_kawalka(r: Any) -> str:
    if _nazwa(r) == "br":  # PowerPoint: nowa linia stoi obok kawałków, nie w środku
        return "\n"
    return "".join(_znak(x) or "" for x in r)


def _kawalki(p: Any) -> Iterator[Any]:
    """Kawałki tekstu tego akapitu po kolei. Bez skreślonych w recenzji i bez akapitów z ramki w środku."""
    for el in p:
        n = _nazwa(el)
        if n in ("r", "fld") or (n == "br" and _ns(el) == A):
            yield el
        elif n and n not in ("p", "del", "moveFrom", *_WYGLAD):
            yield from _kawalki(el)


def _tekst(p: Any) -> str:
    return "".join(_tekst_kawalka(r) for r in _kawalki(p))


def _wpisz_tekst(r: Any, tekst: str) -> None:
    """Dopisz tekst do kawałka. Nowa linia i tabulator jako znaki Worda."""
    tekst = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", tekst)
    if _ns(r) == A:
        etree.SubElement(r, f"{{{A}}}t").text = tekst
        return
    for kawalek in re.split(r"(\n|\t)", tekst):
        if kawalek in ("\n", "\t"):
            etree.SubElement(r, f"{{{W}}}{'br' if kawalek == chr(10) else 'tab'}")
        elif kawalek:
            t = etree.SubElement(r, f"{{{W}}}t")
            t.text = kawalek
            t.set(f"{{{XML}}}space", "preserve")


def _podziel(r: Any, ile: int) -> None:
    """Rozetnij kawałek po `ile` znakach na dwa o tym samym wyglądzie."""
    drugi = etree.Element(r.tag, dict(r.attrib))
    if (wyglad := r.find(f"{{{_ns(r)}}}rPr")) is not None:
        drugi.append(deepcopy(wyglad))
    bylo = 0
    for x in list(r):
        if _nazwa(x) == "rPr":
            continue
        z = _znak(x) or ""
        if bylo >= ile:
            drugi.append(x)
        elif bylo + len(z) > ile:
            reszta = deepcopy(x)
            reszta.text, x.text = z[ile - bylo :], z[: ile - bylo]
            for t in (x, reszta):
                if _ns(t) == W:
                    t.set(f"{{{XML}}}space", "preserve")
            drugi.append(reszta)
        bylo += len(z)
    r.addnext(drugi)


def _rozetnij(p: Any, od: int, do: int) -> list[Any]:
    """Kawałki, w których stoi dokładnie ten fragment akapitu (od znaku do znaku)."""
    for miejsce in (do, od):
        bylo = 0
        for r in list(_kawalki(p)):
            ile = len(_tekst_kawalka(r))
            if bylo < miejsce < bylo + ile:
                _podziel(r, miejsce - bylo)
                break
            bylo += ile
    srodek, bylo = [], 0
    for r in _kawalki(p):
        ile = len(_tekst_kawalka(r))
        if ile and bylo >= od and bylo + ile <= do:
            srodek.append(r)
        bylo += ile
    return srodek


@dataclass
class Trafienie:
    akapit: Any
    od: int
    do: int
    zapas: bool  # kopia ramki dla starszych programów: zmieniamy ją razem z główną, ale nie liczymy


@dataclass
class Dokument:
    paczka: Paczka
    czesci: list[str]
    slad: bool = False
    uwagi: list[str] = field(default_factory=list)
    _numer: int = 900_000
    _numery: NumeryWorda | None = None

    # --- co jest w pliku

    def akapity(self) -> Iterator[tuple[str, Any, bool]]:
        for n in self.czesci:
            for p in self.paczka.xml(n, zmiana=False).iter(f"{{{W}}}p", f"{{{A}}}p"):
                yield n, p, any(_nazwa(x) == "Fallback" for x in p.iterancestors())

    def teksty(self) -> list[str]:
        return [t for _, p, zapas in self.akapity() if not zapas and (t := _tekst(p)).strip()]

    def _znajdz(self, szukane: str) -> list[tuple[str, Trafienie]]:
        wzor = Wzorzec(szukane)
        wynik = [
            (n, Trafienie(p, od, do, zapas)) for n, p, zapas in self.akapity() for od, do in wzor.znajdz(_tekst(p))
        ]
        if wynik:
            return wynik
        for n, p, zapas in self.akapity():  # „2. Kary umowne” przepisane razem z numerem, który stawia Word
            if (reszta := self._bez_numeru(p, szukane)) != szukane:
                wynik += [(n, Trafienie(p, od, do, zapas)) for od, do in Wzorzec(reszta).znajdz(_tekst(p)) if od == 0]
        return wynik

    def _bez_numeru(self, p: Any, tekst: str) -> str:
        """Tekst od modelu bez numeru, który przed tym akapitem i tak stawia Word: inaczej byłoby „3. 3. Kary”."""
        if _ns(p) != W:
            return tekst
        self._numery = self._numery or NumeryWorda(self.paczka)
        return self._numery.bez_numeru(p, tekst)

    def _nowy_tekst(self, p: Any, tekst: str) -> str:
        reszta = self._bez_numeru(p, tekst)
        if reszta != tekst and NUMERY_NADAJE_WORD not in self.uwagi:
            self.uwagi.append(NUMERY_NADAJE_WORD)
        return reszta

    def _jedno(self, szukane: str, ktore: int | None, co: str) -> tuple[str, Any]:
        """Akapit z tym tekstem, gdy jest jeden (albo wskazany)."""
        rozne: list[tuple[str, Any]] = []
        for n, t in self._znajdz(szukane):
            if not t.zapas and not any(p is t.akapit for _, p in rozne):
                rozne.append((n, t.akapit))
        if not rozne:
            self._nie_ma(szukane)
        if ktore is None and len(rozne) > 1:
            raise BladPamieci(
                f"{co}: „{skrot(szukane)}” jest w {len(rozne)} miejscach ("
                + "; ".join(f"„{skrot(_tekst(p), 70)}”" for _, p in rozne[:3])
                + "). Podaj dłuższy kawałek tego miejsca albo ktore (1, 2…)"
            )
        if ktore is not None and not 1 <= ktore <= len(rozne):
            raise BladPamieci(f"{co}: „{skrot(szukane)}” jest w {len(rozne)} miejscach; ktore={ktore} nie ma")
        return rozne[(ktore or 1) - 1]

    def _nie_ma(self, szukane: str) -> None:
        if "\n" in szukane.strip():
            raise BladPamieci("szukany tekst ma być z jednego akapitu; każdy akapit podaj jako osobną zmianę")
        raise BladPamieci(f"nie ma w pliku tekstu „{skrot(szukane)}”.{podobne(szukane, self.teksty())}")

    def trafienia(self, szukane: str, ktore: int | None) -> tuple[list[tuple[str, Trafienie]], int]:
        """Wszystkie miejsca z tym tekstem (z kopiami dla starszych programów) albo jedno wskazane, i ile ich jest."""
        trafienia = self._znajdz(szukane)
        glowne = [t for _, t in trafienia if not t.zapas]
        if not glowne:
            self._nie_ma(szukane)
        if ktore is None:
            return trafienia, len(glowne)
        if not 1 <= ktore <= len(glowne):
            raise BladPamieci(f"„{skrot(szukane)}” jest w {len(glowne)} miejscach; ktore={ktore} nie ma")
        return [(n, t) for n, t in trafienia if t is glowne[ktore - 1]], 1

    # --- podmiana

    def podmien(self, szukane: str, nowe: str, ktore: int | None) -> str:
        trafienia, ile = self.trafienia(szukane, ktore)
        for n, t in reversed(trafienia):  # od końca: wcześniejsze miejsca w akapicie się nie przesuwają
            byl = self._bez_numeru(t.akapit, _tekst(t.akapit)) != _tekst(t.akapit)  # numer wpisany też ręcznie
            self._zamien(t.akapit, t.od, t.do, nowe if t.od or byl else self._nowy_tekst(t.akapit, nowe))
            self.paczka.zmien(n)
        return f"„{skrot(szukane, 60)}” → „{skrot(nowe, 60) or 'nic'}”" + (f" (miejsc: {ile})" if ile > 1 else "")

    def _zamien(self, p: Any, od: int, do: int, nowe: str) -> None:
        """Podmień tylko te słowa, które się różnią: „Termin: 7 dni” → „Termin: 14 dni” nie rusza wyglądu „Termin:”."""
        stare = _tekst(p)[od:do]
        s, n = ([m.group() for m in _SLOWA.finditer(x)] for x in (stare, nowe))
        kroki: list[list[int]] = []
        for rodzaj, a1, a2, b1, b2 in difflib.SequenceMatcher(None, s, n, autojunk=False).get_opcodes():
            if rodzaj == "equal":
                continue
            # Sam odstęp między zmianami to za mało, żeby ciąć zdanie na kawałki.
            if kroki and not "".join(s[kroki[-1][1] : a1]).strip():
                kroki[-1][1], kroki[-1][3] = a2, b2
            else:
                kroki.append([a1, a2, b1, b2])
        for a1, a2, b1, b2 in reversed(kroki):
            poczatek = od + len("".join(s[:a1]))
            self._podmien_znaki(p, poczatek, poczatek + len("".join(s[a1:a2])), "".join(n[b1:b2]))

    def _podmien_znaki(self, p: Any, od: int, do: int, nowe: str) -> None:
        stare, przed, bylo = _rozetnij(p, od, do), None, 0
        for r in _kawalki(p):
            ile = len(_tekst_kawalka(r))
            if ile and bylo + ile <= od:
                przed = r
            bylo += ile
        wzor = stare[0] if stare else przed
        if wzor is None:  # dopisek na samym początku akapitu
            wzor = next(_kawalki(p), None)
        if nowe:
            nowe_kawalki = self._nowe(p, wzor, nowe)
            if wzor is None:
                p.extend(nowe_kawalki)
            elif stare or przed is None:
                for x in nowe_kawalki:
                    wzor.addprevious(x)
            else:
                for x in reversed(nowe_kawalki):
                    wzor.addnext(x)
        for r in stare:
            self._usun_kawalek(r)

    def _nowe(self, p: Any, wzor: Any, tekst: str) -> list[Any]:
        ns = _ns(p)
        kawalki = []
        for i, linia in enumerate(tekst.split("\n") if ns == A else [tekst]):
            r = etree.Element(f"{{{ns}}}r")
            wyglad = None if wzor is None else wzor.find(f"{{{ns}}}rPr")
            if wyglad is not None:
                r.append(self._bez_podpowiedzi(wzor, deepcopy(wyglad)))
            if i:
                br = etree.Element(f"{{{A}}}br")
                if wyglad is not None:
                    br.append(deepcopy(wyglad))
                kawalki.append(br)
            _wpisz_tekst(r, linia)
            kawalki.append(r)
        if self.slad and ns == W and (wzor is None or _nazwa(wzor.getparent()) != "ins"):
            kawalki = [self._znacznik("ins", kawalki)]
        return kawalki

    @staticmethod
    def _bez_podpowiedzi(wzor: Any, wyglad: Any) -> Any:
        """Pole formularza Worda z szarą podpowiedzią („Kliknij, aby wpisać”): po wpisaniu to już zwykły tekst."""
        for pole in wzor.iterancestors(f"{{{W}}}sdt"):
            if (podpowiedz := pole.find(f"{{{W}}}sdtPr/{{{W}}}showingPlcHdr")) is not None:
                podpowiedz.getparent().remove(podpowiedz)
                if (styl := wyglad.find(f"{{{W}}}rStyle")) is not None:
                    wyglad.remove(styl)
        return wyglad

    def _znacznik(self, rodzaj: str, dzieci: list[Any]) -> Any:
        self._numer += 1
        el = etree.Element(f"{{{W}}}{rodzaj}")
        el.set(f"{{{W}}}id", str(self._numer))
        el.set(f"{{{W}}}author", AUTOR)
        el.set(f"{{{W}}}date", datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))
        el.extend(dzieci)
        return el

    def _usun_kawalek(self, r: Any) -> None:
        if self.slad and _ns(r) == W:
            znacznik = self._znacznik("del", [])
            r.addprevious(znacznik)
            znacznik.append(r)
            for t in r.iter(f"{{{W}}}t"):
                t.tag = f"{{{W}}}delText"
            return
        if any(_znak(x) is None and _nazwa(x) not in ("rPr", "lastRenderedPageBreak") for x in r):
            for x in [x for x in r if _znak(x) is not None]:  # rysunek albo przypis w tym samym kawałku zostaje
                r.remove(x)
            return
        r.getparent().remove(r)

    # --- akapity i wiersze

    def dopisz_akapity(self, po: str, wstaw: str, ktore: int | None) -> str:
        n, p = self._jedno(po, ktore, "po")
        linie = [x.strip() for x in wstaw.split("\n") if x.strip()]
        if not linie:
            raise BladPamieci("wstaw: treść nowych akapitów, każdy w nowej linii")
        wzor = p
        styl = p.find(f"{{{W}}}pPr/{{{W}}}pStyle")
        naglowek = p.find(f"{{{W}}}pPr/{{{W}}}outlineLvl") is not None or (
            styl is not None and self._styl_naglowka(styl.get(f"{{{W}}}val") or "")
        )
        if naglowek and (dalej := next((x for x in p.itersiblings(p.tag) if _tekst(x).strip()), None)) is not None:
            wzor = dalej  # pod nagłówkiem ma stanąć zwykły tekst, nie drugi nagłówek
        for linia in reversed(linie):
            p.addnext(self._akapit(wzor, self._nowy_tekst(wzor, linia)))
        self.paczka.zmien(n)
        return f"pod „{skrot(_tekst(p), 60)}” nowe akapity: {len(linie)}"

    def _styl_naglowka(self, id_: str) -> bool:
        if "word/styles.xml" not in self.paczka.nazwy:
            return False
        style = {
            s.get(f"{{{W}}}styleId"): s for s in self.paczka.xml("word/styles.xml", zmiana=False).iter(f"{{{W}}}style")
        }
        while (s := style.pop(id_, None)) is not None:  # pop: pętla w basedOn też się kończy
            if (poziom := s.find(f"{{{W}}}pPr/{{{W}}}outlineLvl")) is not None:
                return poziom.get(f"{{{W}}}val") != "9"  # 9 to zwykły tekst
            wyzej = s.find(f"{{{W}}}basedOn")  # własny styl nagłówka dziedziczy poziom po „Nagłówek 1”
            id_ = (wyzej.get(f"{{{W}}}val") or "") if wyzej is not None else ""
        return False

    def _akapit(self, wzor: Any, tekst: str) -> Any:
        """Nowy akapit o wyglądzie `wzor`: ten sam odstęp, wcięcie i numeracja."""
        ns = _ns(wzor)
        nowy = etree.Element(f"{{{ns}}}p")
        if (wyglad := wzor.find(f"{{{ns}}}pPr")) is not None:
            wyglad = deepcopy(wyglad)
            for x in wyglad.findall(f"{{{W}}}sectPr"):  # koniec sekcji należy do jednego akapitu
                wyglad.remove(x)
            nowy.append(wyglad)
        kawalki = list(_kawalki(wzor))
        kawalek = next((r for r in kawalki if _tekst_kawalka(r).strip()), kawalki[0] if kawalki else None)
        if tekst:
            nowy.extend(self._nowe(nowy, kawalek, tekst))
        if self.slad and ns == W:
            self._oznacz_akapit(nowy, "ins")
        return nowy

    def _oznacz_akapit(self, p: Any, rodzaj: str) -> None:
        wyglad = p.find(f"{{{W}}}pPr")
        if wyglad is None:
            wyglad = etree.Element(f"{{{W}}}pPr")
            p.insert(0, wyglad)
        znaku = wyglad.find(f"{{{W}}}rPr")
        if znaku is None:
            znaku = etree.Element(f"{{{W}}}rPr")
            nastepny = next((x for x in wyglad if _nazwa(x) in ("sectPr", "pPrChange")), None)
            if nastepny is None:
                wyglad.append(znaku)
            else:
                nastepny.addprevious(znaku)
        znaku.insert(0, self._znacznik(rodzaj, []))

    @staticmethod
    def _wiersz_z(p: Any) -> Any:
        return next(p.iterancestors(f"{{{W}}}tr", f"{{{A}}}tr"), None)

    @staticmethod
    def _komorki(tr: Any) -> list[Any]:
        return [x for x in tr.iter(f"{{{_ns(tr)}}}tc") if next(x.iterancestors(tr.tag)) is tr]

    def _tekst_wiersza(self, tr: Any) -> str:
        return " | ".join(" ".join(_tekst(p) for p in tc.iter(f"{{{_ns(tr)}}}p")) for tc in self._komorki(tr))

    def _wyglad_wiersza(self, tr: Any) -> Any:
        """trPr wiersza Worda (po tblPrEx, przed komórkami), żeby oznaczyć w nim recenzję."""
        if (wyglad := tr.find(f"{{{W}}}trPr")) is None:
            wyglad = etree.Element(f"{{{W}}}trPr")
            next(x for x in tr if _nazwa(x) != "tblPrEx").addprevious(wyglad)
        return wyglad

    def dopisz_wiersze(self, po: str, wiersze: list[list[Any]], ktore: int | None) -> str:
        n, p = self._jedno(po, ktore, "po")
        if (tr := self._wiersz_z(p)) is None:
            raise BladPamieci(
                f"„{skrot(_tekst(p), 60)}” nie stoi w tabeli. Podaj tekst z wiersza tabeli, pod którym dopisać"
            )
        if not wiersze or not all(isinstance(w, list) for w in wiersze):
            raise BladPamieci("wiersze: lista wierszy, każdy to lista wartości")
        wzor = tr
        if next(tr.itersiblings(tr.tag, preceding=True), None) is None:  # pod nagłówkiem: wygląd wiersza z danymi
            wzor = next(tr.itersiblings(tr.tag), tr)
        komorek = len(self._komorki(wzor))
        for w in wiersze:
            if len(w) > komorek:
                raise BladPamieci(
                    f"ta tabela ma {komorek} komórek w wierszu, a podajesz {len(w)}: {skrot(' | '.join(map(str, w)))}"
                )
        for w in reversed(wiersze):
            tr.addnext(self._wiersz(wzor, [str(x if x is not None else "") for x in w]))
        self.paczka.zmien(n)
        return f"w tabeli pod wierszem „{skrot(self._tekst_wiersza(tr), 60)}” nowe wiersze: {len(wiersze)}"

    def _wiersz(self, wzor: Any, wartosci: list[str]) -> Any:
        ns = _ns(wzor)
        nowy = deepcopy(wzor)
        zbedne = (
            "bookmarkStart",
            "bookmarkEnd",
            "commentRangeStart",
            "commentRangeEnd",
            "extLst",
            "tblHeader",
            "vMerge",
        )
        for el in list(nowy.iter()):  # numery, które w pliku nie mogą się powtórzyć
            for a in [a for a in el.attrib if a.endswith(("}paraId", "}textId"))]:
                del el.attrib[a]
            if _nazwa(el) in zbedne and el.getparent() is not None:
                el.getparent().remove(el)
        for i, tc in enumerate(self._komorki(nowy)):
            akapity = [p for p in tc.iter(f"{{{ns}}}p") if next(p.iterancestors(tc.tag)) is tc]
            gotowy = self._akapit(akapity[0], wartosci[i] if i < len(wartosci) else "")
            if ns == A and (koniec := akapity[0].find(f"{{{A}}}endParaRPr")) is not None:
                gotowy.append(deepcopy(koniec))
            akapity[0].addprevious(gotowy)
            for p in akapity:
                p.getparent().remove(p)
        if self.slad and ns == W:
            self._wyglad_wiersza(nowy).append(self._znacznik("ins", []))
        return nowy

    def usun(self, szukane: str, ktore: int | None) -> str:
        n, p = self._jedno(szukane, ktore, "usun")
        self.paczka.zmien(n)
        if (tr := self._wiersz_z(p)) is not None:
            opis = f"usunięty wiersz tabeli „{skrot(self._tekst_wiersza(tr), 80)}”"
            if self.slad and _ns(tr) == W:
                for r in [r for a in tr.iter(f"{{{W}}}p") for r in _kawalki(a)]:
                    self._usun_kawalek(r)
                self._wyglad_wiersza(tr).append(self._znacznik("del", []))
            elif len(tr.getparent().findall(tr.tag)) == 1:
                for a in tr.iter(f"{{{_ns(tr)}}}p"):  # tabela musi mieć choć jeden wiersz
                    self._wyczysc(a)
            else:
                tr.getparent().remove(tr)
            return opis
        opis = f"usunięty akapit „{skrot(_tekst(p), 80)}”"
        if self.slad and _ns(p) == W:
            for r in list(_kawalki(p)):
                self._usun_kawalek(r)
            self._oznacz_akapit(p, "del")
        elif len(p.getparent().findall(p.tag)) == 1 or p.find(f"{{{W}}}pPr/{{{W}}}sectPr") is not None:
            self._wyczysc(p)  # ramka i komórka muszą mieć choć jeden akapit
        else:
            p.getparent().remove(p)
        return opis

    @staticmethod
    def _wyczysc(p: Any) -> None:
        for r in list(_kawalki(p)):
            r.getparent().remove(r)


def _otworz(paczka: Paczka) -> Dokument:
    rodzaje = paczka.rodzaje()
    word = [n for n, t in rodzaje.items() if t.endswith(CZESCI_WORDA)]
    if word:
        return Dokument(paczka, sorted(word, key=lambda n: ("main+xml" not in rodzaje[n], n)))
    slajdy = [n for n, t in rodzaje.items() if t.endswith("presentationml.slide+xml")]
    if slajdy:
        return Dokument(paczka, sorted(slajdy, key=lambda n: int((re.findall(r"\d+", n) or ["0"])[-1])))
    raise BladPamieci(f"{paczka.plik.name}: to nie jest dokument Worda ani prezentacja PowerPointa")


def _slad_w_pliku(paczka: Paczka) -> bool:
    """Czy w Wordzie jest włączone śledzenie zmian: wtedy autor chce widzieć każdą poprawkę."""
    if "word/settings.xml" not in paczka.nazwy:
        return False
    el = paczka.xml("word/settings.xml", zmiana=False).find(f"{{{W}}}trackRevisions")
    return el is not None and el.get(f"{{{W}}}val") not in ("0", "false")


def zmien(plik: Path, cel: Path, zmiany: list[dict], slad: bool | None = None) -> tuple[list[str], list[str]]:
    """Zrób zmiany po kolei i zapisz do `cel`. Zwraca opisy zmian i uwagi. Gdy któraś się nie uda, pliku nie ma."""
    try:
        paczka = Paczka(plik)
    except zipfile.BadZipFile as e:
        raise BladPamieci(f"{plik.name}: tego pliku nie da się otworzyć (uszkodzony albo z hasłem)") from e
    with paczka:
        d = _otworz(paczka)
        prezentacja = "presentationml" in paczka.rodzaje()[d.czesci[0]]
        if prezentacja and slad:
            d.uwagi.append("PowerPoint nie ma recenzji zmian: wypisz człowiekowi, co się zmieniło")
        d.slad = not prezentacja and (_slad_w_pliku(paczka) if slad is None else slad)
        opisy = []
        for i, z in enumerate(zmiany, 1):
            try:
                opisy.append(_jedna(d, z))
            except BladPamieci as e:
                raise BladPamieci(
                    f"zmiana {i}: {e}. Pliku nie zapisałem: popraw ją i podaj wszystkie jeszcze raz"
                ) from e
        w_tresci = [z for z in zmiany if not z.get("kolor") and not z.get("komentarz") and not z.get("recenzje")]
        if d.slad and w_tresci:
            d.uwagi.append(
                "Zmiany są w pliku jako recenzja: w Wordzie widać je na kolorowo i można je przyjąć albo odrzucić"
            )
        if w_tresci and (puste := puste_miejsca(d.teksty())):
            d.uwagi.append(puste)
        paczka.zapisz(cel)
        return opisy, d.uwagi


def _jedna(d: Dokument, z: dict) -> str:
    from openkamil import oznaczenia_word

    pola = sorted(k for k, v in z.items() if v is not None and k not in ("ktore", "arkusz"))
    ktore = z.get("ktore")
    match pola:
        case ["zamien", "znajdz"]:
            return d.podmien(str(z["znajdz"]), str(z["zamien"]), ktore)
        case ["po", "wstaw"]:
            return d.dopisz_akapity(str(z["po"]), str(z["wstaw"]), ktore)
        case ["po", "wiersze"]:
            return d.dopisz_wiersze(str(z["po"]), z["wiersze"], ktore)
        case ["usun"]:
            return d.usun(str(z["usun"]), ktore)
        case ["komentarz", "znajdz"] | ["kolor", "znajdz"] | ["kolor", "komentarz", "znajdz"]:
            opisy = []
            if z.get("kolor"):
                opisy.append(oznaczenia_word.pokoloruj(d, str(z["znajdz"]), ktore, z["kolor"]))
            if z.get("komentarz"):
                opisy.append(oznaczenia_word.skomentuj(d, str(z["znajdz"]), ktore, str(z["komentarz"])))
            return "; ".join(opisy)
        case _ if "recenzje" in pola and set(pola) <= {"recenzje", "znajdz", "autor"}:
            return oznaczenia_word.recenzja(d, z["recenzje"], z.get("znajdz"), z.get("autor"))
    raise BladPamieci(
        "w Wordzie i PowerPoincie jedna zmiana to: znajdz i zamien, po i wstaw (nowe akapity), po i wiersze (tabela), "
        "usun, znajdz i kolor, znajdz i komentarz albo recenzje (przyjmij, odrzuc, usun_komentarze; "
        f"można zawęzić przez znajdz i autor); podane pola: {', '.join(pola) or 'żadne'}"
    )
