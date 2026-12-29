"""Przeciąganie na stronie: karta na tablicy, kolejność na liście, suwak, plik upuszczony na stronę.

Mysz jest prawdziwa (CDP), a przeciąganie z przeglądarki przejmuje `ruch_strony`, więc kursor i ekran człowieka zostają
w spokoju, także w oknie aplikacji w tle i na serwerze. Zgoda jak przy kliknięciu: ruch, który coś kończy („Przesuń, aby
zapłacić”, „Upuść, aby usunąć”), idzie tylko przez przegladarka_zatwierdz_klik."""

from __future__ import annotations

import re
import time
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from openkamil.jezyk_okna import Dwujezyczny, dwa
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import dolaczone, po_kliknieciu
from openkamil.przegladarka import narzedzia_przegladarki as npz
from openkamil.przegladarka.cdp import BladCDP, OkienkoStrony
from openkamil.przegladarka.strona import placi_albo_usuwa, wymaga_zgody, wyrazenie

if TYPE_CHECKING:
    from pathlib import Path

    from openkamil.narzedzia import Narzedzie, Praca
    from openkamil.przegladarka.okno import Przegladarka

KONIEC = "koniec"
CHWYT_S = 0.3  # część stron zaczyna przeciągać dopiero po przytrzymaniu
NAD_CELEM_S = 0.35  # nad celem lista rozsuwa się i zapamiętuje miejsce
PO_S = 0.6  # po upuszczeniu rzecz dojeżdża na miejsce
KROKOW = 12
PROB_SUWAKA = 4
KLAWISZY = 60
MIN_RUCH = 8  # mniejszy ruch strona bierze za kliknięcie
# Ruch, który coś kończy: napis na torze suwaka i miejsce, w którym rzecz znika.
_PRZESUN_ABY = re.compile(
    r"(przesuń|przeciągnij|przesun|przeciagnij|swipe|slide|drag)\W+(\w+\W+){0,3}(aby|żeby|by|to|i)\W+(?!(see|view|zobaczyć|"
    r"obejrzeć|compare|porównać|zoom|scroll|przewinąć|reorder|zmienić kolejność|unlock|verify|odblokować)\b)\w+",
    re.I,
)
_ZNIKA = re.compile(
    r"(?<!\w)(kosz(a|u)?|trash(can)?|(recycle )?bin|usuń|usun|usuwa\w*|usunąć|skasuj|skasować|delete|remove|discard|"
    r"wyrzuć|papierkorb|löschen)(?!\w)",
    re.I,
)
_ZNIKA_KLASA = re.compile(r"(^|[\s_-])(trash|delete|remove|bin|kosz)([\s_-]|$)", re.I)


# --- co i dokąd -------------------------------------------------------------------------------------------------------
def _wskazanie(w: object) -> dict:
    """Numer z odczytu albo tekst widoczny na stronie."""
    t = str(w).strip()
    if m := re.fullmatch(r"\[?(\d{1,3})\]?", t):
        return {"nr": int(m[1])}
    return {"tekst": t}


def _brak(czego: str, r: dict, w: object, o: Any = None) -> BladPamieci:
    if r.get("bez_toru"):
        return BladPamieci("ta rzecz nie ma toru, po którym da się ją przesunąć do końca; podaj na, w_prawo albo w_dol")
    if not r.get("ile"):
        return BladPamieci(
            f"na stronie nie widać {czego} „{w}”. Zrób przegladarka_odczyt (z szukaj) i podaj nr albo tekst dokładnie "
            "taki jak na stronie"
        )
    for x in r.get("takie") or [] if o is not None else []:
        if x.get("nr"):
            o.elementy.setdefault(x["nr"], x)  # tym numerem można od razu wskazać właściwy
    takie = "; ".join(
        (f"[{x['nr']}] " if x.get("nr") else "")
        + f"„{x['nazwa']}”"
        + (f" pod „{x['pod']}”" if x.get("pod") else "")
        + (f", {x['ktory']}. z {x['z']}" if x.get("z", 0) > 1 else "")
        for x in r.get("takie") or []
    )
    return BladPamieci(
        f"„{w}” pasuje do kilku miejsc ({r['ile']}): {takie}. Podaj nr albo dłuższy tekst, który jest raz"
    )


def _okno_i_odczyt(p: Praca):  # noqa: ANN202 - (okno, odczyt)
    o = p.odczyt_strony
    if o is None:
        b = npz._moje(p)
        if not b.dziala():
            raise BladPamieci("okno internetowe Kamila jest zamknięte; najpierw przegladarka_otworz z adresem strony")
        npz._ponumeruj(p, b, npz._moja_karta(p, b))
        o = p.odczyt_strony
    if o.okienko:
        raise BladPamieci("strona pyta w okienku. Najpierw na nie odpowiedz (przegladarka_kliknij z numerem z odczytu)")
    b = npz.okno(o.przegladarka)
    if not b.dziala():
        raise BladPamieci("okno internetowe Kamila zostało zamknięte. Otwórz stronę jeszcze raz (przegladarka_otworz)")
    npz._pilnuj_karty(p, b, o.karta)
    npz._nie_cudza(p, b, o.karta)
    return b, o


def _rzecz(b: Przegladarka, o: Any, co: object, **dodatki: Any) -> dict:
    wolny = max(o.elementy, default=0) + 1
    r = b.js(o.karta, "ruch_od", znacznik=o.znacznik, wolny=wolny, **_wskazanie(co), **dodatki) or {}
    if r.get("ile") != 1:
        raise _brak("rzeczy", r, co, o)
    npz._sprawdz_klik(r)
    if r.get("nr"):
        o.elementy.setdefault(r["nr"], r)
    return r


def _miejsce(
    b: Przegladarka, karta: str, znacznik: str, na: object, gdzie: str = "", o: Any = None, **dodatki: Any
) -> dict:
    dokad = {"koniec": True} if str(na).strip().casefold() == KONIEC else _wskazanie(na)
    if o is not None:
        dodatki["wolny"] = max(o.elementy, default=0) + 1
    r = b.js(karta, "ruch_cel", znacznik=znacznik, gdzie=gdzie, **dokad, **dodatki) or {}
    if r.get("ile") != 1:
        raise _brak("miejsca", r, na, o)
    if r.get("to_samo"):
        raise BladPamieci(f"„{na}” to ta sama rzecz, którą przeciągasz; podaj inne miejsce")
    if r.get("wylaczony"):
        raise BladPamieci(f"„{na}” jest teraz nieaktywne; strona nie przyjmie tu niczego")
    if not r.get("punkty"):
        raise BladPamieci(
            f"miejsca „{na}” nie da się pokazać w oknie; przewiń do niego (przegladarka_przewin) i powtórz"
        )
    return r


# --- zgoda ------------------------------------------------------------------------------------------------------------
def znika(cel: dict) -> bool:
    nazwa = str(cel.get("nazwa") or "")
    return bool(_ZNIKA.search(nazwa)) or (len(nazwa) < 3 and bool(_ZNIKA_KLASA.search(str(cel.get("klasy") or ""))))


def _konczy(rzecz: dict, cel: dict | None) -> str:
    """Co ten ruch kończy; pusto, gdy zwykłe przestawienie. Karta „Zapłać fakturę” przełożona do innej kolumny to dalej
    zwykłe przestawienie: liczy się miejsce, nie treść karty."""
    if cel is not None and not cel.get("tor"):
        nazwa = str(cel.get("nazwa") or "")
        przycisk = cel.get("rola") in ("button", "link")
        if znika(cel) or placi_albo_usuwa(nazwa) or (przycisk and wymaga_zgody(cel)):
            return f"upuszczenie na „{nazwa or 'kosz'}” może być ostateczne"
        return ""
    napis = f"{rzecz.get('nazwa') or ''} {rzecz.get('tor') or ''}"
    if _PRZESUN_ABY.search(napis) or (rzecz.get("rola") not in ("slider", "range") and wymaga_zgody(rzecz)):
        return f"przesunięcie „{(rzecz.get('tor') or rzecz.get('nazwa') or '')[:80]}” to ostateczne działanie"
    return ""


def _do_zatwierdzenia(powod: str, rzecz: dict, na: object) -> BladPamieci:
    gdzie = f"„{na}”" if na is not None else f"„{KONIEC}”"
    return BladPamieci(
        f"{powod}, więc nie robię tego od razu. Użyj przegladarka_zatwierdz_klik z nr {rzecz.get('nr')} i "
        f"przeciagnij_na {gdzie}. Gdy człowiek w swojej wiadomości kazał to zrobić, dodaj jego słowa w zgoda_czlowieka; "
        "inaczej zatwierdzi to przyciskiem"
    )


# --- ruch -------------------------------------------------------------------------------------------------------------
class _Mysz:
    """Prawdziwa mysz na karcie: wciśnięcie, ruch małymi krokami, puszczenie. Puszcza zawsze, także po błędzie."""

    def __init__(self, b: Przegladarka, karta: str, x: float, y: float) -> None:
        self.b, self.karta, self.x, self.y, self.wcisnieta = b, karta, x, y, False

    def _wyslij(self, typ: str, **k: Any) -> None:
        with self.b._strona(self.karta) as c:
            c.wyslij("Input.dispatchMouseEvent", {"type": typ, "x": self.x, "y": self.y, **k})

    def wcisnij(self) -> None:
        self._wyslij("mouseMoved")
        self._wyslij("mousePressed", button="left", buttons=1, clickCount=1)
        self.wcisnieta = True
        time.sleep(CHWYT_S)

    def przesun(self, x: float, y: float, krokow: int = KROKOW, przerwa: float = 0.016) -> None:
        x0, y0 = self.x, self.y
        for i in range(1, krokow + 1):
            self.x, self.y = x0 + (x - x0) * i / krokow, y0 + (y - y0) * i / krokow
            self._wyslij("mouseMoved", button="left", buttons=1)
            time.sleep(przerwa)

    def pusc(self) -> None:
        if self.wcisnieta:
            self.wcisnieta = False
            self._wyslij("mouseReleased", button="left", buttons=0, clickCount=1)


def _ruszaj(b: Przegladarka, karta: str, m: _Mysz, x: float, y: float, daleko: bool = False) -> bool:
    """Pierwsze piksele. True: strona przeciąga przez przeglądarkę i ruch jest już przejęty."""
    dx, dy = x - m.x, y - m.y
    dl = max(1.0, (dx * dx + dy * dy) ** 0.5)
    x0, y0 = m.x, m.y
    for ile in (4, 9, 15, *((30, 46) if daleko else ())):
        ile = min(ile, dl) if dl >= MIN_RUCH else ile  # noqa: PLW2901
        m.przesun(x0 + dx / dl * ile, y0 + dy / dl * ile, 2)
        st = b.js(karta, "ruch_stan") or {}
        if st.get("przejete"):
            return True
        if st.get("zakaz"):
            return False
    return False


def _nad(b: Przegladarka, karta: str, x: float, y: float, z: tuple[float, float]) -> dict:
    """Przejęte przeciąganie: dojazd do punktu i chwila nad nim. Zwraca, czy strona przyjmie tu upuszczenie."""
    for i in range(1, 6):
        b.js(karta, "ruch_nad", x=z[0] + (x - z[0]) * i / 5, y=z[1] + (y - z[1]) * i / 5)
        time.sleep(0.03)
    r, do = {}, time.monotonic() + NAD_CELEM_S
    while time.monotonic() < do:
        r = b.js(karta, "ruch_nad", x=x, y=y) or {}
        time.sleep(0.06)
    return r


def przeciagnij(  # noqa: PLR0913
    b: Przegladarka, karta: str, znacznik: str, rzecz: dict, na: object, gdzie: str = "", nazwa_celu: str = ""
) -> None:
    """Rzecz ze strony na wskazane miejsce. BladPamieci: strona nie przyjęła upuszczenia i rzecz została, gdzie była."""
    cel = _miejsce(b, karta, znacznik, na, gdzie)
    start = cel.get("od") or rzecz
    b.js(karta, "ruch_lap")
    m = _Mysz(b, karta, start["x"], start["y"])
    try:
        m.wcisnij()
        x, y = cel["punkty"][0]["x"], cel["punkty"][0]["y"]
        przejete = _ruszaj(b, karta, m, x, y, bool(rzecz.get("link")))
        # Podniesiona rzecz często zmienia układ strony, a cel mógł być poza ekranem.
        if str(na).strip().casefold() != KONIEC:
            with suppress(BladPamieci):
                cel = _miejsce(b, karta, znacznik, na, gdzie, dalej=True)
        if przejete:
            m.pusc()  # strona tego nie widzi: od przejęcia dostaje tylko zdarzenia przeciągania
            _upusc_przejete(b, karta, znacznik, cel, na, gdzie, (m.x, m.y), nazwa_celu)
        else:
            for q in _poprawki(b, karta, znacznik, cel, na, gdzie):
                m.przesun(q["x"], q["y"])
                time.sleep(NAD_CELEM_S)
                m.przesun(q["x"] + 1, q["y"] + 1, 2)
            m.pusc()
    except OkienkoStrony:
        pass  # strona pyta po upuszczeniu: pokaże to odczyt
    finally:
        with suppress(BladCDP):
            m.pusc()


def _poprawki(b: Przegladarka, karta: str, znacznik: str, cel: dict, na: object, gdzie: str):  # noqa: ANN202 - generator
    """Punkt nad celem, a gdy lista rozsunęła się w drugą stronę, jeszcze jeden po właściwej stronie celu."""
    yield cel["punkty"][0]
    if gdzie in ("przed", "za"):
        for _ in range(2):
            r = _miejsce(b, karta, znacznik, na, gdzie, dalej=True)
            if not r.get("relacja") or r["relacja"] == cel.get("relacja") or r["relacja"] == gdzie:
                return
            yield r["punkty"][0]


def _upusc_przejete(  # noqa: PLR0913
    b: Przegladarka, karta: str, znacznik: str, cel: dict, na: object, gdzie: str, z: tuple[float, float], nazwa: str
) -> None:
    przyjete, r = None, {}
    for q in cel["punkty"]:
        r = _nad(b, karta, q["x"], q["y"], z)
        z = (q["x"], q["y"])
        if r.get("przyjmuje"):
            przyjete = z
            break
    if przyjete and gdzie in ("przed", "za"):
        for _ in range(2):
            if not r.get("relacja") or r["relacja"] in (gdzie, cel.get("relacja")):
                break
            q = _miejsce(b, karta, znacznik, na, gdzie, dalej=True)["punkty"][0]
            r = _nad(b, karta, q["x"], q["y"], z)
            z = (q["x"], q["y"])
            przyjete = z if r.get("przyjmuje") else przyjete
    b.js(karta, "ruch_upusc", x=z[0], y=z[1], tak=bool(przyjete))
    if not przyjete:
        raise BladPamieci(
            f"strona nie przyjmuje upuszczenia na „{nazwa or na}”, więc rzecz została tam, gdzie była. Wskaż inne miejsce "
            "(np. rzecz w docelowej liście z gdzie przed albo za) albo zrób to bez przeciągania: przycisk lub menu przy "
            "tej rzeczy, np. „Przenieś”"
        )


def przesun_o(b: Przegladarka, karta: str, rzecz: dict, dx: float, dy: float) -> None:
    b.js(karta, "ruch_lap")
    m = _Mysz(b, karta, rzecz["x"], rzecz["y"])
    x, y = max(1.0, rzecz["x"] + dx), max(1.0, rzecz["y"] + dy)
    try:
        m.wcisnij()
        if _ruszaj(b, karta, m, x, y):
            m.pusc()
            r = _nad(b, karta, x, y, (m.x, m.y))
            b.js(karta, "ruch_upusc", x=x, y=y, tak=bool(r.get("przyjmuje")))
        else:
            m.przesun(x, y)
            time.sleep(0.1)
            m.pusc()
    except OkienkoStrony:
        pass
    finally:
        with suppress(BladCDP):
            m.pusc()


# --- suwak ------------------------------------------------------------------------------------------------------------
def _liczba(t: object) -> float:
    m = re.search(r"-?\d+(?:[.,]\d+)?", re.sub(r"(?<=\d)[\s\u00a0\u202f](?=\d{3})", "", str(t)))
    if m is None:
        raise BladPamieci("wartosc suwaka to liczba, np. 40")
    return float(m[0].replace(",", "."))


def _tyle(w: float) -> str:
    return f"{w:g}"


def _suwak(b: Przegladarka, o: Any, rzecz: dict, wartosc: object) -> str:
    chce, s = _liczba(wartosc), rzecz.get("suwak") or {}
    if s.get("jest") is None or s.get("od") is None or s.get("do") is None or not s.get("tor") or s["od"] >= s["do"]:
        raise BladPamieci(
            "ten suwak nie podaje swojej wartości, więc nie ustawię go na liczbę. Przesuń go o kawałek (w_prawo w pikselach) "
            "i sprawdź w odczycie, co pokazuje, albo wpisz liczbę w pole obok, jeśli jest"
        )
    if not s["od"] <= chce <= s["do"]:
        raise BladPamieci(f"ten suwak ma zakres od {_tyle(s['od'])} do {_tyle(s['do'])}, a miało być {_tyle(chce)}")
    zakres, krok, drgnal = s["do"] - s["od"], None, False
    for _ in range(PROB_SUWAKA):
        if s["jest"] == chce:
            break
        dlugosc = s["tor"]["height"] if s["pion"] else s["tor"]["width"]
        krok = krok or dlugosc / zakres
        o_ile = (chce - s["jest"]) * krok
        if abs(o_ile) < 1:
            break
        m = _Mysz(b, o.karta, s["x"], s["y"])
        try:
            m.wcisnij()
            m.przesun(s["x"] + (0 if s["pion"] else o_ile), s["y"] - (o_ile if s["pion"] else 0))
        finally:
            m.pusc()
        time.sleep(0.15)
        po = (b.js(o.karta, "ruch_po") or {}).get("suwak") or {}
        if po.get("jest") is None:
            break
        ruszyl = (po["y"] - s["y"]) if s["pion"] else (po["x"] - s["x"])
        if po["jest"] != s["jest"] and abs(ruszyl) > 2:  # ile pikseli to naprawdę jedna jednostka
            krok = abs(ruszyl / (po["jest"] - s["jest"]))
        elif po["jest"] == s["jest"]:
            break
        s, drgnal = po, True
    if s["jest"] != chce:
        s, klawisze = _klawiszami(b, o, s, chce)
        drgnal = drgnal or klawisze
    if s["jest"] != chce and not drgnal:
        raise BladPamieci(
            f"suwak stoi dalej na {_tyle(s['jest'])}: nie rusza go ani mysz, ani strzałki. Wpisz liczbę w pole obok, jeśli "
            "jest, albo użyj przycisków − i +"
        )
    jest = _tyle(s["jest"]) + (f" ({s['tekst']})" if s.get("tekst") and s["tekst"] != _tyle(s["jest"]) else "")
    return f"Suwak stoi teraz na {jest}." + (
        "" if s["jest"] == chce else f" Dokładnie {_tyle(chce)} nie przyjmuje, to najbliższa wartość."
    )


def _klawiszami(b: Przegladarka, o: Any, s: dict, chce: float) -> tuple[dict, bool]:
    """Ostatnie kroki strzałkami: na krótkim torze jeden piksel to kilka jednostek."""
    b.js(o.karta, "ruch_fokus")
    drgnal = False
    for _ in range(KLAWISZY):
        b.klawisz(o.karta, "prawo" if s["jest"] < chce else "lewo")
        po = (b.js(o.karta, "ruch_po") or {}).get("suwak") or {}
        if po.get("jest") is None or po["jest"] == s["jest"]:
            break
        if (s["jest"] < chce) != (po["jest"] < chce) and po["jest"] != chce:  # przeskoczył: bliższa z dwóch
            if abs(po["jest"] - chce) > abs(s["jest"] - chce):
                b.klawisz(o.karta, "lewo" if s["jest"] < chce else "prawo")
                po = (b.js(o.karta, "ruch_po") or {}).get("suwak") or po
            return po, True
        s, drgnal = po, True
        if s["jest"] == chce:
            break
    return s, drgnal


# --- plik -------------------------------------------------------------------------------------------------------------
def _upusc_plik(p: Praca, b: Przegladarka, o: Any, nazwy: str, na: object) -> str:
    pliki = [npz._plik_zlecenia(p, n) for n in str(nazwy).split("|") if n.strip()]
    if not pliki:
        raise BladPamieci("podaj nazwę pliku z tego zlecenia")
    b.js(o.karta, "ruch_po")  # porzuca resztki poprzedniego ruchu
    cel = _miejsce(b, o.karta, o.znacznik, na, o=o, srodkiem=True)
    if cel.get("rola") in ("button", "link") and wymaga_zgody(cel):
        raise npz._blad_ostateczny(cel)
    # Strona czyta plik dopiero przy wysyłaniu, więc dostaje kopię, która czeka razem z kartą zgody.
    dokument, kopie = po_kliknieciu.siec(b, o.karta).get("dokument"), []
    try:
        for f in pliki:
            kopie.append(dolaczone.przygotuj(f, o.karta, dokument))
        nazwa = _upusc_kopie(b, o, cel, na, kopie)
    except BaseException:
        for k in kopie:
            dolaczone.niepotrzebny(k)
        raise
    ktore = ", ".join(f"„{f.name}”" for f in pliki)
    return f"Upuszczono {ktore} na „{nazwa}”. Zanim wyślesz, sprawdź w odczycie niżej, że nazwa pliku jest na stronie."


def _upusc_kopie(b: Przegladarka, o: Any, cel: dict, na: object, kopie: list[Path]) -> str:
    """Nazwa miejsca, które przyjęło pliki."""
    if not b.ustaw_pliki(o.karta, wyrazenie("ruch_pole"), [str(f) for f in kopie]):
        raise BladPamieci("ta strona nie pozwala podać pliku; spróbuj przegladarka_dolacz_plik z nr przycisku „Załącz”")
    przyjete = None
    for q in cel["punkty"]:
        for _ in range(3):
            r = b.js(o.karta, "ruch_plik", x=q["x"], y=q["y"]) or {}
            time.sleep(0.08)
        if r.get("przyjmuje"):
            przyjete = q
            break
    q = przyjete or cel["punkty"][-1]
    with suppress(OkienkoStrony):
        b.js(o.karta, "ruch_upusc", x=q["x"], y=q["y"], tak=bool(przyjete))
        b.js(o.karta, "ruch_po")
    if not przyjete:
        raise BladPamieci(
            f"„{cel.get('nazwa') or na}” nie przyjmuje upuszczonych plików. Dołącz plik przez przegladarka_dolacz_plik z nr "
            "przycisku „Załącz” albo pola pliku"
        )
    return str(cel.get("nazwa") or na)


# --- wynik ------------------------------------------------------------------------------------------------------------
def _co_wyszlo(b: Przegladarka, karta: str, rzecz: dict, cel: str = "", gdzie: str = "") -> str:
    """Czy rzecz naprawdę zmieniła miejsce: słowami z tego, co jest teraz na stronie."""
    try:
        r = b.js(karta, "ruch_po", tekst=rzecz.get("slowo") or "") or {}
    except OkienkoStrony:
        return ""
    nazwa = f"„{(rzecz.get('slowo') or rzecz.get('nazwa') or '')[:60]}”"
    if not r.get("jest"):
        return f"Po ruchu nie widać już {nazwa} w tym samym miejscu: sprawdź w odczycie niżej, gdzie jest."
    przed, po = r["przed"], r["po"]
    if all(przed[k] == po[k] for k in ("w", "ktory", "z", "wartosc", "szer", "wys")) and (
        abs(przed["x"] - po["x"]) < 3 and abs(przed["y"] - po["y"]) < 3
    ):
        if r.get("zmiana"):  # np. rzecz zostaje na półce, a w koszyku pojawia się kopia
            return (
                f"Ruch wykonany, ale {nazwa} jest w tym samym miejscu co przedtem. Coś innego na stronie się zmieniło (np. w "
                "koszyku jest kopia): sprawdź to niżej, zanim powtórzysz."
            )
        raise BladPamieci(
            f"ruch wykonany, ale na stronie nic się nie zmieniło: {nazwa} jest tam, gdzie było. Nie powtarzaj tak samo. "
            "Spróbuj wskazać rzecz w docelowym miejscu z gdzie przed albo za, a gdy to nie działa: kliknij rzecz i użyj "
            "przycisku albo menu w rodzaju „Przenieś”; na wielu tablicach działa też spacja, strzałki i spacja "
            "(przegladarka_klawisz)"
        )
    czesci = []
    if po["w"]:
        czesci.append(f"pod „{po['w']}”")
    if po["z"] > 1:
        czesci.append(f"{po['ktory']}. z {po['z']}")
    if po["wartosc"] and po["wartosc"] != przed["wartosc"]:
        czesci.append(f"wartość „{po['wartosc']}”")
    if not czesci:
        dx, dy = po["x"] - przed["x"], po["y"] - przed["y"]
        o_ile = [f"{abs(dx)} px w {'prawo' if dx > 0 else 'lewo'}"] if dx else []
        o_ile += [f"{abs(dy)} px w {'dół' if dy > 0 else 'górę'}"] if dy else []
        czesci.append(
            f"o {' i '.join(o_ile)} od poprzedniego miejsca" if o_ile else "zmienione, ale w tym samym miejscu"
        )
    tekst = f"Przeciągnięto. {nazwa} jest teraz: {', '.join(czesci)}."
    if gdzie and r.get("relacja") and r["relacja"] != gdzie:
        tekst += f" Uwaga: miało być {gdzie} „{cel}”, a jest {r['relacja']}. Popraw jednym ruchem."
    return tekst


@npz._pod_blokada
def _wykonaj(p: Praca, a: dict) -> str:
    na, gdzie, wartosc, plik = a.get("na"), a.get("gdzie") or "", a.get("wartosc"), a.get("plik")
    dx, dy = float(a.get("w_prawo") or 0), float(a.get("w_dol") or 0)
    dokad = [
        n for n, w in (("na", na), ("wartosc", wartosc), ("w_prawo albo w_dol", dx or dy or None)) if w is not None
    ]
    if plik:
        if na is None or a.get("co") is not None or len(dokad) != 1:
            raise BladPamieci("przy pliku podaj tylko plik i na (miejsce, na które upuścić)")
        b, o = _okno_i_odczyt(p)
        chwila = po_kliknieciu.przed(b, o.karta)
        tekst = _upusc_plik(p, b, o, plik, na)
        return _odczyt_po(p, b, o.karta, tekst, chwila, 1.5)
    if a.get("co") is None:
        raise BladPamieci("podaj co (nr albo tekst rzeczy do przeciągnięcia) albo plik")
    if len(dokad) != 1:
        raise BladPamieci("podaj dokładnie jedno: na, wartosc albo przesunięcie w_prawo / w_dol")
    b, o = _okno_i_odczyt(p)
    koniec = str(na).strip().casefold() == KONIEC
    rzecz = _rzecz(b, o, a["co"], wartosc=wartosc is not None, koniec=koniec)
    if rzecz.get("haslo"):
        raise BladPamieci(npz.haslo())
    if wartosc is not None and rzecz.get("ustawiane") == "range":
        return npz._ustaw(b, o, rzecz["nr"], "range", _tyle(_liczba(wartosc)))
    if rzecz.get("zaslonieto"):
        raise BladPamieci(npz._zasloniety(rzecz.get("nr") or 0))
    cel = _miejsce(b, o.karta, o.znacznik, na, gdzie, o) if na is not None else None
    do_zgody = None if koniec else cel
    if powod := _konczy(rzecz, do_zgody):
        raise _do_zatwierdzenia(powod, rzecz, na)
    if cel is None and wartosc is None and (dx * dx + dy * dy) ** 0.5 < MIN_RUCH:
        raise BladPamieci(f"przesunięcie musi mieć przynajmniej {MIN_RUCH} px; do suwaka z liczbą jest wartosc")
    npz._zanim_zmieni(o.adres)
    npz._zatwierdzone.pop((o.przegladarka, o.karta), None)
    npz._zapamietaj_strone(o.przegladarka, o.karta, rzecz)
    chwila = po_kliknieciu.przed(b, o.karta)
    if wartosc is not None:
        return _odczyt_po(p, b, o.karta, _suwak(b, o, rzecz, wartosc), chwila)
    if cel is not None and cel.get("stoi"):
        with suppress(BladCDP):
            b.js(o.karta, "ruch_po")
        return _odczyt_po(p, b, o.karta, f"To już stoi {gdzie} „{cel.get('nazwa')}”, więc nic nie ruszam.", chwila)
    try:
        if cel is not None:
            przeciagnij(b, o.karta, o.znacznik, rzecz, na, gdzie, cel.get("nazwa") or "")
        else:
            przesun_o(b, o.karta, rzecz, dx, dy)
    except BladPamieci:
        with suppress(BladCDP):
            b.js(o.karta, "ruch_po")
        raise
    time.sleep(PO_S)
    try:
        tekst = _co_wyszlo(b, o.karta, rzecz, (cel or {}).get("nazwa") or "", gdzie)
    except BladPamieci as e:  # strona mogła odłożyć rzecz z powrotem, bo serwer odmówił
        if uwaga_ := po_kliknieciu.uwaga(b, o.karta, chwila):
            raise BladPamieci(f"{e}. {uwaga_.strip()}") from e
        raise
    return _odczyt_po(p, b, o.karta, tekst, chwila)


def _odczyt_po(  # noqa: PLR0913
    p: Praca, b: Przegladarka, karta: str, tekst: str, chwila: po_kliknieciu.Chwila, czas: float = 0
) -> str:
    with suppress(OkienkoStrony):
        b.czekaj(karta, 10)
    time.sleep(czas)
    uwaga_ = po_kliknieciu.uwaga(b, karta, chwila)
    return f"{tekst}\n{uwaga_}\n" + npz._odczytaj(p, b, karta)


# --- przez zgodę ------------------------------------------------------------------------------------------------------
def do_zgody(b: Przegladarka, o: Any, nr: int, na: str) -> dict:
    """Dokąd ma iść zatwierdzony ruch: zapis do szkicu. Miejsce znajdujemy potem po tekście, bo numery przepadną."""
    koniec = str(na).strip().casefold() == KONIEC
    _rzecz(b, o, nr, koniec=koniec)
    cel = _miejsce(b, o.karta, o.znacznik, na, o=o)
    nazwa = str(cel.get("nazwa") or "")
    if koniec:
        return {"na": KONIEC, "nazwa": ""}
    if not nazwa or (b.js(o.karta, "ruch_cel", znacznik=o.znacznik, tekst=nazwa) or {}).get("ile") != 1:
        raise BladPamieci(
            "miejsca, na które to upuścić, nie da się potem pewnie odnaleźć (nie ma nazwy albo jest ich kilka). Podaj "
            "przeciagnij_na jako tekst, który jest na stronie raz, albo zrób to samo przyciskiem z menu tej rzeczy"
        )
    return {"na": nazwa, "nazwa": nazwa}


def na_karcie(ruch: dict) -> Dwujezyczny:
    if ruch["na"] == KONIEC:
        return dwa("przesunięcie do końca")
    return dwa("przeciągnięcie na „{}”", ruch["nazwa"])


def po_ruchu(co: str, ruch: dict, host: str) -> Dwujezyczny:
    if ruch["na"] == KONIEC:
        return dwa("Przesunięto „{}” do końca na stronie {}.", co, host)
    return dwa("Przeciągnięto „{}” na „{}” na stronie {}.", co, ruch["nazwa"], host)


def zatwierdzony(b: Przegladarka, karta: str, cel: dict, r: dict) -> None:
    """Dokładnie jeden ruch po zgodzie. `r`: rzecz znaleziona od nowa na stronie."""
    ruch = cel["ruch"]
    skad = {"rola": cel["rola"], "nazwa": cel["nazwa"], "x": r["x"], "y": r["y"]}
    rzecz = b.js(karta, "ruch_od", znacznik="", koniec=ruch["na"] == KONIEC, **skad) or {}
    if rzecz.get("ile") != 1:
        raise BladPamieci(f"„{cel['nazwa']}” zmieniło miejsce od podglądu, więc nic nie przeciągnięto. {npz.PONOW}")
    try:
        przeciagnij(b, karta, "", rzecz, ruch["na"], nazwa_celu=ruch["nazwa"])
    except BladPamieci as e:
        raise BladPamieci(f"{e}. {npz.PONOW}") from e
    finally:
        with suppress(BladCDP):
            b.js(karta, "ruch_po")
    time.sleep(PO_S)


def narzedzia() -> list[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    miejsce = {"type": "string", "enum": ["przed", "za"]}
    return [
        Narzedzie(
            "przegladarka_przeciagnij",
            "Przeciągnij coś na stronie myszą: kartę do innej kolumny, wiersz na inne miejsce listy, suwak na wartość, "
            "uchwyt o kilka pikseli, albo upuść plik z tego zlecenia na pole „Przeciągnij pliki tutaj”. Mówi, gdzie rzecz "
            "jest potem, i daje nowy odczyt.",
            {
                "co": ("string", False, "co przeciągnąć: nr z odczytu albo tekst widoczny na tej rzeczy"),
                "na": (
                    "string",
                    False,
                    "dokąd: nr albo widoczny tekst, np. nazwa kolumny (trafi na jej koniec) albo innej rzeczy na liście; "
                    f"„{KONIEC}” = do końca toru",
                ),
                "gdzie": (miejsce, False, "przy innej rzeczy na liście: przed nią albo za nią"),
                "wartosc": ("string", False, "zamiast na, przy suwaku: liczba, na której ma stanąć"),
                "w_prawo": ("integer", False, "zamiast na: o ile pikseli w prawo (ujemne: w lewo)"),
                "w_dol": ("integer", False, "zamiast na: o ile pikseli w dół (ujemne: w górę)"),
                "plik": ("string", False, "zamiast co: nazwa pliku z tego zlecenia, kilka przez |"),
            },
            _wykonaj,
            "Dwuzakresowy suwak ma dwa uchwyty: każdy ustawiasz osobno, po nr.",
            wlaczone=npz.wlaczone,
        )
    ]
