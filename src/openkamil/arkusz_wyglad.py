"""Wykończenie arkusza, który zrobił program: krój pisma, wyrównanie nagłówków i wydruk.

Program pisze zwykle `Font(bold=True)` bez nazwy kroju. Excel, Numbers i podgląd biorą wtedy każdy swój, najczęściej
szeryfowy, i nagłówki wyglądają jak z innego dokumentu. Nikt też nie ustawia wydruku: ostatnia kolumna ląduje sama na
drugiej kartce, a na dalszych stronach nie ma nagłówków. Nagłówek „Kwota” stoi z lewej, a kwoty z prawej, więc wygląda
jak nagłówek sąsiedniej kolumny, a data dotyka tekstu obok. Bardzo szeroki arkusz drukuje się drobno, choć wystarczy
zawinąć kolumnę z uwagami. Uzupełniamy tylko to, czego w pliku nie ma. Arkusz zrobiony
przez człowieka ma swój wygląd i wydruk, więc zostaje taki, jaki był."""

from __future__ import annotations

import re
import textwrap
import zipfile
from collections import Counter
from collections.abc import Callable
from html import unescape
from pathlib import Path

from openkamil.uklad_kolumn import SZER_CZYTELNA, najdluzsze_slowo, zmiesc

PROGRAMY = re.compile(rb"<dc:creator[^>]*>\s*openpyxl\s*</dc:creator>")
KARTKA, KARTKA_W_POZIOMIE = 88, 130  # tyle znaków szerokości mieści się na A4 bez zmniejszania
MAX_ARKUSZ = 4 * 1024 * 1024  # w większym nagłówki zostają, jakie są
NAJWIECEJ = 260  # szerszy arkusz na jednej kartce byłby nie do przeczytania
WYSOKOSC_LINII = 15
WIERSZY_NA_STRONIE = 28  # tyle wchodzi na A4 w poziomie
_KRESKI = re.compile(r"<(?:\w+:)?(?:rowBreaks|colBreaks)\b")
_PO_WYDRUKU = (
    "headerFooter rowBreaks colBreaks customProperties cellWatches ignoredErrors smartTags drawing legacyDrawing "
    "legacyDrawingHF drawingHF picture oleObjects controls webPublishItems tableParts extLst"
).split()


def zmiany(plik: Path) -> Callable[[str, bytes], bytes] | None:
    """Funkcja, która uzupełnia części paczki xlsx, albo None, gdy nie ma czego uzupełniać."""
    with zipfile.ZipFile(plik) as z:
        nazwy = set(z.namelist())
        if "docProps/core.xml" not in nazwy or not PROGRAMY.search(z.read("docProps/core.xml")):
            return None
        nowe: dict[str, bytes] = {}
        if "xl/styles.xml" in nazwy and (t := _kroje(stare := z.read("xl/styles.xml").decode("utf-8"))) != stare:
            nowe["xl/styles.xml"] = t.encode("utf-8")
        style = _Style(nowe.get("xl/styles.xml", _stare_style(z, nazwy)).decode("utf-8"))
        teksty = _teksty(z, nazwy)
        naglowki: dict[int, int] = {}
        for nr, sciezka in enumerate(_arkusze(z)):
            if sciezka not in nazwy or z.getinfo(sciezka).file_size > 20 * 1024 * 1024:
                continue
            xml = z.read(sciezka).decode("utf-8")
            if (t := _wydruk(style.szerokosci(style.naglowki(xml), teksty))) != xml:
                nowe[sciezka] = t.encode("utf-8")
            if ile := _naglowek(xml):
                naglowki[nr] = ile
        if style.zmienione:
            nowe["xl/styles.xml"] = style.zapisz().encode("utf-8")
        if naglowki:
            stare = z.read("xl/workbook.xml").decode("utf-8")
            if (t := _tytuly(stare, naglowki)) != stare:
                nowe["xl/workbook.xml"] = t.encode("utf-8")
    return (lambda nazwa, dane: nowe.get(nazwa, dane)) if nowe else None


def _stare_style(z: zipfile.ZipFile, nazwy: set[str]) -> bytes:
    return z.read("xl/styles.xml") if "xl/styles.xml" in nazwy else b""


_POLE = re.compile(r'<c r="([A-Z]+)(\d+)"([^>]*?)(?:/>|>(.*?)</c>)', re.DOTALL)
_LICZY = re.compile(r"<f\b[^>]*>\s*(?:SUM|COUNT|AVERAGE|ROUND|SUBTOTAL|MEDIAN)\w*\(")
_DATY = {14, 15, 16, 17, 22}
_TEKSTOWE = ("s", "inlineStr")
SPRAWDZ_W_DOL = 3  # nagłówek i wiersz jednostek pod nim to najwyżej tyle


class _Style:
    """Wyrównanie tam, gdzie program go nie podał: daty na środku, nagłówek nad liczbami po ich stronie."""

    def __init__(self, xml: str) -> None:
        self.xml = xml
        self.zmienione = False
        self.zbior = re.search(r"<cellXfs\b[^>]*>(.*?)</cellXfs>", xml, re.DOTALL)
        srodek = self.zbior[1] if self.zbior else ""
        self.xf = [m[0] for m in re.finditer(r"<xf\b[^>]*/>|<xf\b.*?</xf>", srodek, re.DOTALL)]
        kroje = re.findall(r"<font>.*?</font>|<font\s*/>", xml, re.DOTALL)
        self.grube = {i for i, f in enumerate(kroje) if re.search(r'<b(?:\s+val="(?:1|true)")?\s*/>', f)}
        wlasne = dict(re.findall(r'<numFmt\b[^>]*numFmtId="(\d+)"[^>]*formatCode="([^"]*)"', xml))
        self.daty = _DATY | {
            int(n) for n, k in wlasne.items() if re.search(r"[yd]", re.sub(r"\[[^\]]*\]", "", k), re.I)
        }
        self.kopie: dict[tuple, int] = {}
        for i, x in enumerate(self.xf):
            if self._liczba(i, "numFmtId") in self.daty and not self._wyrownany(i):
                self.xf[i] = self._wyrownaj(x, "center")
                self.zmienione = True

    def _liczba(self, i: int, cecha: str) -> int:
        m = re.search(rf'\b{cecha}="(\d+)"', self.xf[i]) if i < len(self.xf) else None
        return int(m[1]) if m else 0

    def _wyrownany(self, i: int) -> bool:
        return bool(re.search(r'<alignment\b[^>]*horizontal="(?!general)', self.xf[i]))

    @staticmethod
    def _wyrownaj(xf: str, strona: str = "", **cechy: str) -> str:
        cechy |= {"horizontal": strona} if strona else {}
        nowe = " ".join(f'{k}="{v}"' for k, v in cechy.items())
        if "<alignment" in xf:
            for k in cechy:
                xf = re.sub(rf'(<alignment\b[^>]*?)\s+{k}="[^"]*"', r"\1", xf)
            xf = xf.replace("<alignment", f"<alignment {nowe}", 1)
        elif xf.endswith("/>"):
            xf = f"{xf[:-2].rstrip()}><alignment {nowe}/></xf>"
        else:
            xf = re.sub(r"^(<xf\b[^>]*>)", rf"\1<alignment {nowe}/>", xf)
        xf = re.sub(r'\s+applyAlignment="[^"]*"', "", xf)
        return re.sub(r"^<xf\b", '<xf applyAlignment="1"', xf)

    def naglowki(self, xml: str) -> str:
        if len(xml) > MAX_ARKUSZ:
            return xml
        pola = self._pola(xml)
        zmiany = {}
        wciete = set()
        for (kol, w), (styl, rodzaj, _, _) in pola.items():
            if rodzaj in _TEKSTOWE and not self._wyrownany(styl) and self._przy_liczbie(pola, kol, w):
                zmiany[kol, w] = self._kopia(styl, "left", indent="1")
                wciete.add(kol)
        for (kol, w), (styl, rodzaj, _, _) in pola.items():
            if rodzaj not in _TEKSTOWE or self._liczba(styl, "fontId") not in self.grube or (kol, w) in zmiany:
                continue
            if self._wyrownany(styl):
                continue
            if strona := self._strona_pod(pola, kol, w):
                zmiany[kol, w] = self._kopia(styl, strona)
            elif kol in wciete and (kol, w + 1) in zmiany:
                zmiany[kol, w] = self._kopia(styl, "left", indent="1")
        # nagłówek dopisany przez człowieka, bez pogrubienia, też nie styka się z nagłówkiem liczb po lewej
        for (kol, w), (styl, rodzaj, _, _) in pola.items():
            if kol in wciete and rodzaj in _TEKSTOWE and (kol, w) not in zmiany and not self._wyrownany(styl):
                lewy = (_litera(_numer(kol) - 1), w) if _numer(kol) > 1 else None
                if lewy in pola and self._cecha(zmiany.get(lewy, pola[lewy][0]), "horizontal") == "right":
                    zmiany[kol, w] = self._kopia(styl, "left", indent="1")
        return self._podmien(xml, pola, zmiany)

    def _pola(self, xml: str) -> dict:
        pola = {}
        for m in _POLE.finditer(xml):
            s = re.search(r'\bs="(\d+)"', m[3])
            t = re.search(r'\bt="(\w+)"', m[3])
            styl = int(s[1]) if s else 0
            if styl < len(self.xf):
                pola[m[1], int(m[2])] = (styl, t[1] if t else "n", m[4] or "", m)
        return pola

    @staticmethod
    def _podmien(xml: str, pola: dict, zmiany: dict) -> str:
        czesci, stad = [], 0
        for m, nowy in sorted(((pola[k][3], nowy) for k, nowy in zmiany.items()), key=lambda x: x[0].start()):
            cechy = re.sub(r'\s*\bs="\d+"', "", m[3]) + f' s="{nowy}"'
            czesci += [xml[stad : m.start(3)], cechy]
            stad = m.end(3)
        return "".join(czesci) + xml[stad:]

    def _przy_liczbie(self, pola: dict, kol: str, w: int) -> bool:
        """Czy tuż po lewej kończy się liczba: tekst dostaje wtedy odstęp, bo inaczej się stykają."""
        obok = pola.get((_litera(_numer(kol) - 1), w))
        if not obok or obok[1] != "n" or not obok[2]:
            return False
        strona = self._cecha(obok[0], "horizontal")
        return strona == "right" or (strona in ("", "general") and self._liczba(obok[0], "numFmtId") not in self.daty)

    def szerokosci(self, xml: str, teksty: list[str]) -> str:
        """Arkusz szerszy niż kartka: kolumny ze zdaniami są węższe i zawijają tekst, żeby druk nie był drobny."""
        szer = _kolumny(xml)
        if len(xml) > MAX_ARKUSZ or not SZER_CZYTELNA < sum(szer) <= 3 * SZER_CZYTELNA:
            return xml
        pola = self._pola(xml)
        scalone = _scalone(xml)
        tresci: dict[int, dict[int, str]] = {}
        for (kol, w), (_, rodzaj, tresc, _) in pola.items():
            if rodzaj in _TEKSTOWE and (kol, w) not in scalone and (t := _tekst(rodzaj, tresc, teksty)):
                tresci.setdefault(_numer(kol) - 1, {})[w] = t
        # sam długi napis w wierszu to tytuł albo uwaga pod tabelą: czyta się w poprzek pustych pól i zostaje
        wypelnione = Counter(w for (_, w), (_, _, tresc, _) in pola.items() if tresc)
        slowa = {}
        for j, t in tresci.items():
            w_kolumnie = {w: x for w, x in t.items() if len(x) <= szer[j] or wypelnione[w] > 1}
            if j < len(szer) and szer[j] and w_kolumnie:
                slowa[j] = float(najdluzsze_slowo(list(w_kolumnie.values())))
            tresci[j] = w_kolumnie
        nowe = zmiesc(szer, slowa)
        if nowe == szer:
            return xml
        zmiany, wysokie = {}, {}
        for j, t in tresci.items():
            if j not in slowa or nowe[j] >= szer[j]:
                continue
            for w, x in t.items():
                if len(x) > nowe[j] - 1:
                    styl = pola[_litera(j + 1), w][0]
                    zmiany[_litera(j + 1), w] = self._kopia(styl, wrapText="1", **self._pion(styl))
                    wysokie[w] = max(wysokie.get(w, 1), len(textwrap.wrap(x, max(int(nowe[j] - 2), 5))))
        for (kol, w), (styl, *_) in pola.items():
            if w in wysokie and (kol, w) not in zmiany and (pion := self._pion(styl)):
                zmiany[kol, w] = self._kopia(styl, **pion)
        return _wysokosci(_nowe_kolumny(self._podmien(xml, pola, zmiany), szer, nowe), wysokie)

    def _pion(self, styl: int) -> dict[str, str]:
        return {} if self._cecha(styl, "vertical") else {"vertical": "center"}

    def _strona_pod(self, pola: dict, kol: str, w: int) -> str:
        """Po której stronie stoi to, co jest zaraz pod nagłówkiem. Pusto: tekst albo nic."""
        for nizej in range(w + 1, w + 1 + SPRAWDZ_W_DOL):
            if (kol, nizej) not in pola:
                return ""
            styl, rodzaj, tresc, _ = pola[kol, nizej]
            if rodzaj in (*_TEKSTOWE, "str", "b", "e"):
                return ""
            if tresc:
                wzor = "<f" in tresc
                wyr = re.search(r'<alignment\b[^>]*horizontal="(\w+)"', self.xf[styl])
                if wyr and wyr[1] != "general":
                    return wyr[1] if wyr[1] in ("right", "center") else ""
                # wzór bez wyniku i formatu liczby może dawać tekst („opłacone”): zostaje, chyba że to sama suma
                liczy = "<v>" in tresc or self._liczba(styl, "numFmtId") or _LICZY.search(tresc)
                return "" if wzor and not liczy else "right"
        return ""

    def _kopia(self, styl: int, strona: str = "", **cechy: str) -> int:
        klucz = styl, strona, *sorted(cechy.items())
        if klucz not in self.kopie:
            self.xf.append(self._wyrownaj(self.xf[styl], strona, **cechy))
            self.kopie[klucz] = len(self.xf) - 1
            self.zmienione = True
        return self.kopie[klucz]

    def _cecha(self, styl: int, nazwa: str) -> str:
        m = re.search(rf'<alignment\b[^>]*\b{nazwa}="([^"]*)"', self.xf[styl])
        return m[1] if m else ""

    def zapisz(self) -> str:
        if self.zbior is None:
            return self.xml
        nowy = f'<cellXfs count="{len(self.xf)}">' + "".join(self.xf) + "</cellXfs>"
        return self.xml[: self.zbior.start()] + nowy + self.xml[self.zbior.end() :]


def _arkusze(z: zipfile.ZipFile) -> list[str]:
    from openkamil.arkusz_wyniki import _pliki_arkuszy

    return list(_pliki_arkuszy(z).values())


def _kroje(xml: str) -> str:
    """Czcionka bez nazwy albo rozmiaru dostaje je z pierwszej czcionki skoroszytu (tej, którą mają zwykłe komórki)."""
    if not (zbior := re.search(r"<fonts\b[^>]*>(.*?)</fonts>", xml, re.DOTALL)):
        return xml
    kroje = re.findall(r"<font>.*?</font>|<font\s*/>", zbior[1], re.DOTALL)
    wzor = {n: m[0] for n in ("name", "family", "sz") if kroje and (m := re.search(rf"<{n}\b[^>]*/>", kroje[0]))}
    if "name" not in wzor:
        return xml

    def uzupelnij(m: re.Match[str]) -> str:
        f = m[0] if m[0].startswith("<font>") else "<font></font>"
        ma = set(re.findall(r"<(\w+)\b", f))
        if "name" in ma and "sz" in ma:
            return m[0]
        brak = "" if "name" in ma else wzor["name"] + ("" if "family" in ma else wzor.get("family", ""))
        brak += "" if "sz" in ma else wzor.get("sz", "")
        return f.replace("</font>", brak + "</font>")

    srodek = re.sub(r"<font>.*?</font>|<font\s*/>", uzupelnij, zbior[1], flags=re.DOTALL)
    return xml[: zbior.start(1)] + srodek + xml[zbior.end(1) :]


def _numer(kol: str) -> int:
    n = 0
    for znak in kol:
        n = n * 26 + ord(znak) - 64
    return n


def _litera(n: int) -> str:
    t = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        t = chr(65 + r) + t
    return t


def _teksty(z: zipfile.ZipFile, nazwy: set[str]) -> list[str]:
    if "xl/sharedStrings.xml" not in nazwy or z.getinfo("xl/sharedStrings.xml").file_size > MAX_ARKUSZ:
        return []
    xml = z.read("xl/sharedStrings.xml").decode("utf-8")
    return [_napis(si) for si in re.findall(r"<si>(.*?)</si>|<si\s*/>", xml, re.DOTALL)]


def _napis(xml: str) -> str:
    return unescape("".join(re.findall(r"<t\b[^>]*>([^<]*)</t>", xml)))


def _tekst(rodzaj: str, tresc: str, teksty: list[str]) -> str:
    if rodzaj == "inlineStr":
        return _napis(tresc)
    m = re.search(r"<v>(\d+)</v>", tresc)
    return teksty[int(m[1])] if m and int(m[1]) < len(teksty) else ""


def _scalone(xml: str) -> set[tuple[str, int]]:
    pola = set()
    for a, w1, b, w2 in re.findall(r'<mergeCell ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"', xml):
        if (int(w2) - int(w1) + 1) * (_numer(b) - _numer(a) + 1) <= 10_000:
            pola |= {(_litera(k), w) for k in range(_numer(a), _numer(b) + 1) for w in range(int(w1), int(w2) + 1)}
    return pola


def _nowe_kolumny(xml: str, stare: list[float], nowe: list[float]) -> str:
    """Zmienia szerokość tylko tych kolumn, które mają być węższe; reszta opisu kolumn zostaje."""
    opisy = []
    for w in re.findall(r"<col\s([^>]*?)/?>", xml):
        a = dict(re.findall(r'(\w+)="([^"]*)"', w))
        opisy += [(k, a) for k in range(int(a["min"]), min(int(a["max"]), len(nowe)) + 1)]
        if int(a["max"]) > len(nowe):
            od = max(int(a["min"]), len(nowe) + 1)
            opisy.append((od, a | {"min": str(od)}))
    kolumny = dict(opisy)
    for j, (s, n) in enumerate(zip(stare, nowe, strict=True), 1):
        if n < s:
            kolumny[j] = kolumny.get(j, {}) | {"width": f"{n:g}", "customWidth": "1"}
    czesci = []
    for k, a in sorted(kolumny.items()):
        cechy = a | {"min": str(k), "max": a["max"] if k > len(nowe) else str(k)}
        czesci.append("<col " + " ".join(f'{n}="{v}"' for n, v in cechy.items()) + "/>")
    calosc = f"<cols>{''.join(czesci)}</cols>"
    if re.search(r"<cols\b", xml):
        return re.sub(r"<cols\b.*?</cols>|<cols\s*/>", lambda _: calosc, xml, count=1, flags=re.DOTALL)
    return xml.replace("<sheetData", calosc + "<sheetData", 1)


def _wysokosci(xml: str, linie: dict[int, int]) -> str:
    """Wiersz ze stałą wysokością ucinałby zawinięty tekst. Wiersz bez niej program sam rozciąga."""

    def wiersz(m: re.Match[str]) -> str:
        ile = linie.get(int(m[1]), 1)
        ht = re.search(r'\bht="([\d.]+)"', m[0])
        if ile < 2 or not ht or "customHeight" not in m[0] or float(ht[1]) >= ile * WYSOKOSC_LINII:
            return m[0]
        return m[0].replace(ht[0], f'ht="{ile * WYSOKOSC_LINII:g}"')

    return re.sub(r'<row r="(\d+)"[^>]*>', wiersz, xml)


def _kolumny(xml: str) -> list[float]:
    wymiar = re.search(r'<dimension ref="[A-Z]+\d+(?::([A-Z]+)\d+)?"', xml)
    ile = 1
    if wymiar and wymiar[1]:
        ile = 0
        for znak in wymiar[1]:
            ile = ile * 26 + ord(znak) - 64
    domyslna = re.search(r'<sheetFormatPr[^>]*defaultColWidth="([\d.]+)"', xml)
    szer = dict.fromkeys(range(1, min(ile, 500) + 1), float(domyslna[1]) if domyslna else 8.43)
    for w in re.findall(r"<col\s([^>]*?)/?>", xml):
        a = dict(re.findall(r'(\w+)="([^"]*)"', w))
        for k in range(int(a["min"]), min(int(a["max"]), ile) + 1):
            szer[k] = 0 if a.get("hidden") in ("1", "true") else float(a.get("width") or szer.get(k, 8.43))
    return list(szer.values())


def _wydruk(xml: str) -> str:
    """Wszystkie kolumny na szerokość kartki A4, szeroki arkusz poziomo. Ustawienia programu mają pierwszeństwo."""
    ustawiony = re.search(r"<pageSetup\b([^>]*?)/>", xml)
    cechy = dict(re.findall(r'([\w:]+)="([^"]*)"', ustawiony[1])) if ustawiony else {}
    dopasowany = bool(re.search(r'<pageSetUpPr[^>]*fitToPage="(?:1|true)"', xml))
    szer = sum(_kolumny(xml))
    if dopasowany or "scale" in cechy or _KRESKI.search(xml) or not KARTKA < szer <= NAJWIECEJ:
        return xml
    cechy.setdefault("orientation", "landscape")
    cechy.setdefault("paperSize", "9")
    cechy |= {"fitToWidth": cechy.get("fitToWidth", "1"), "fitToHeight": cechy.get("fitToHeight", "0")}
    nowy = "<pageSetup " + " ".join(f'{k}="{v}"' for k, v in cechy.items()) + "/>"
    if ustawiony:
        xml = xml[: ustawiony.start()] + nowy + xml[ustawiony.end() :]
    elif m := re.search(r"<pageMargins\b[^>]*/>", xml):
        xml = xml[: m.end()] + nowy + xml[m.end() :]
    else:
        m = re.search(rf"<(?:{'|'.join(_PO_WYDRUKU)})\b|</worksheet>", xml)
        if m is None:
            return xml
        xml = xml[: m.start()] + nowy + xml[m.start() :]
    if re.search(r"<pageSetUpPr\b", xml):
        return re.sub(r"<pageSetUpPr\b", '<pageSetUpPr fitToPage="1"', xml, count=1)
    if re.search(r"<sheetPr\b[^>]*[^/]>", xml):
        return xml.replace("</sheetPr>", '<pageSetUpPr fitToPage="1"/></sheetPr>', 1)
    if re.search(r"<sheetPr\b[^>]*/>", xml):
        return re.sub(r"<sheetPr\b([^>]*)/>", r'<sheetPr\1><pageSetUpPr fitToPage="1"/></sheetPr>', xml, count=1)
    return re.sub(r"(<worksheet\b[^>]*>)", r'\1<sheetPr><pageSetUpPr fitToPage="1"/></sheetPr>', xml, count=1)


def _naglowek(xml: str) -> int:
    """Ile wierszy na górze jest przyklejonych, gdy arkusz ma więcej niż jedną stronę: te same wracają na wydruku."""
    m = re.search(r"<pane\b[^>]*>", xml)
    ile = re.search(r'ySplit="(\d+)', m[0]) if m and "frozen" in m[0] else None
    wierszy = re.search(r'<dimension ref="[A-Z]+\d+:[A-Z]+(\d+)"', xml)
    if not ile or not wierszy or int(wierszy[1]) <= WIERSZY_NA_STRONIE or not 0 < int(ile[1]) <= 6:
        return 0
    return int(ile[1])


def _tytuly(xml: str, naglowki: dict[int, int]) -> str:
    """Wiersze powtarzane na każdej stronie są w skoroszycie nazwą zastrzeżoną, a nie ustawieniem arkusza."""
    maja = {int(x) for x in re.findall(r'name="_xlnm\.Print_Titles"[^>]*localSheetId="(\d+)"', xml)}
    maja |= {int(x) for x in re.findall(r'localSheetId="(\d+)"[^>]*name="_xlnm\.Print_Titles"', xml)}
    arkusze = re.findall(r'<sheet\b[^>]*?\bname="([^"]*)"', xml)
    nowe = "".join(
        f'<definedName name="_xlnm.Print_Titles" localSheetId="{nr}">'
        + "'" + arkusze[nr].replace("&apos;", "'").replace("'", "''") + f"'!$1:${ile}</definedName>"
        for nr, ile in naglowki.items()
        if nr not in maja and nr < len(arkusze)
    )  # fmt: skip
    if not nowe:
        return xml
    if "</definedNames>" in xml:
        return xml.replace("</definedNames>", nowe + "</definedNames>", 1)
    if re.search(r"<definedNames\s*/>", xml):
        return re.sub(r"<definedNames\s*/>", lambda _: f"<definedNames>{nowe}</definedNames>", xml, count=1)
    po = "</externalReferences>" if "</externalReferences>" in xml else "</sheets>"
    return xml.replace(po, f"{po}<definedNames>{nowe}</definedNames>", 1)
