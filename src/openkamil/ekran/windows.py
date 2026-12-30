"""Ekran Windowsa: te same funkcje co `ekran/mac.py`, na UI Automation (interfejs dostępności systemu) i zwykłych
zdarzeniach myszy i klawiatury.

Windows nie wymaga na to zgody w ustawieniach. Nie przepuszcza jednak zwykłego programu do okna uruchomionego jako
administrator ani na zablokowany ekran; błąd mówi wtedy, co ma zrobić człowiek.
Pola haseł nigdy nie są odczytywane: w drzewie mają tylko oznaczenie „pole hasła”.
"""

from __future__ import annotations

import contextlib
import functools
import re
import shutil
import subprocess  # noqa: S404 - tylko typ błędu, ten sam co w zgody_mac.py
import time
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Any

from openkamil.ekran import windows_system as ws
from openkamil.ekran import wlasne
from openkamil.ekran import zasady_windows as zw
from openkamil.ekran.wezel import ADRES, MAX_GLEBOKOSC, MAX_WEZLOW, BladEkranu, CzlowiekMusi, Wezel, potrzebne_komorki
from openkamil.ekran.wezel import tekst as _tekst

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

CZAS_DRZEWA_S = 12.0
OKNO_PROGRAMU_S = 12.0
DLUGIE_S = 75.0
_DLUGIE = {"otworz_program", "otworz_plik", "wybierz_plik", "zapisz_jako"}  # czekają na okna programu


def _w_ekranie(f: Callable[..., Any]) -> Callable[..., Any]:
    """Wywołania Windowsa idą jednym wątkiem ekranu; odmowa systemu wraca jako BladEkranu z powodem."""

    @functools.wraps(f)
    def opakowane(*a: Any, **k: Any) -> Any:  # noqa: ANN401
        try:
            return ws.na_watku(lambda: f(*a, **k), DLUGIE_S if f.__name__ in _DLUGIE else ws.CZAS_S)
        except ws.BladSystemu as e:
            raise BladEkranu(str(e)) from e

    return opakowane


def zgody() -> dict[str, bool]:
    return {"dostepnosc": True, "ekran": True}


# --- programy i ich okna -----------------------------------------------------------------------------------------------
# Jak człowiek mówi na program i jak nazywa się jego plik. Reszta idzie po nazwie, którą program sam podaje Windowsowi.
_INACZEJ: dict[str, tuple[str, ...]] = {
    "notatnik": ("notepad",),
    "notepad": ("notepad",),
    "eksplorator": ("explorer",),
    "eksplorator plików": ("explorer",),
    "eksplorator windows": ("explorer",),
    "file explorer": ("explorer",),
    "windows explorer": ("explorer",),
    "kalkulator": ("calculatorapp", "calc", "win32calc"),
    "calculator": ("calculatorapp", "calc", "win32calc"),
    "excel": ("excel",),
    "word": ("winword",),
    "powerpoint": ("powerpnt",),
    "outlook": ("outlook", "olk"),
    "nowy outlook": ("olk",),
    "new outlook": ("olk",),
    "outlook (classic)": ("outlook",),
    "outlook klasyczny": ("outlook",),
    "klasyczny outlook": ("outlook",),
    "teams": ("ms-teams", "teams"),
    "microsoft teams": ("ms-teams", "teams"),
    "onenote": ("onenote",),
    "edge": ("msedge",),
    "chrome": ("chrome",),
    "ustawienia": ("systemsettings",),
    "settings": ("systemsettings",),
    "paint": ("mspaint",),
    "terminal": ("windowsterminal",),
    "wiersz polecenia": ("cmd",),
    "command prompt": ("cmd",),
    "panel sterowania": ("control",),
    "libreoffice": ("soffice", "soffice.bin"),
}
# Tytuł okna to tu nazwa strony, pliku albo folderu, a nie programu: „Signal” na karcie przeglądarki to nie Signal.
_TYTUL_TO_TRESC = frozenset(
    "chrome msedge firefox brave opera vivaldi iexplore explorer winword excel powerpnt outlook olk onenote notepad "
    "soffice soffice.bin acrobat acrord32 sumatrapdf code wordpad ms-teams teams slack".split()
)
_PRZEGLADARKI = frozenset("chrome msedge firefox brave opera vivaldi iexplore".split())
_SYSTEMOWE = {"notepad": "notepad.exe", "explorer": "explorer.exe", "calc": "calc.exe", "cmd": "cmd.exe"}


def _rdzen(exe: str) -> str:
    return PureWindowsPath(exe).name.casefold().removesuffix(".exe")


def _czysta(nazwa: str) -> str:
    return re.sub(r"\s+", " ", nazwa).strip().casefold().removesuffix(".exe").strip()


def _slowa(tekst: str) -> list[str]:
    return re.findall(r"\w+", tekst.casefold())


def _ma_slowa(szukane: str, gdzie: str) -> bool:
    """Wszystkie słowa po kolei: „excel” w „Microsoft Excel”, ale nie „word” w „WordPad”."""
    s, g = _slowa(szukane), _slowa(gdzie)
    return bool(s) and any(g[i : i + len(s)] == s for i in range(len(g) - len(s) + 1))


def _trafnosc(o: ws.Okno, nazwa: str) -> int:
    szukana, rdzen, opis = _czysta(nazwa), _rdzen(o.exe), o.opis.casefold()
    if not szukana:
        return 0
    if szukana == rdzen or szukana == opis:
        return 4
    if rdzen in _INACZEJ.get(szukana, ()):
        return 3
    if _ma_slowa(szukana, opis):
        return 2
    czesci = [c.strip().casefold() for c in re.split(r"\s[-–—|]\s", o.tytul)]
    if rdzen in _TYTUL_TO_TRESC:
        return 0
    return int(any(c == szukana or _slowa(c)[: len(_slowa(szukana))] == _slowa(szukana) for c in czesci if c))


_BEZ_TRESCI = {"tooltips_class32", "MSO_BORDEREFFECT_WINDOW_CLASS", "SysShadow", "IME", "MSCTFIME UI"}


def _okna() -> list[ws.Okno]:
    return [o for o in ws.okna() if o.klasa not in _BEZ_TRESCI]


def _okno_programu(nazwa: str) -> ws.Okno | None:
    trafienia = [(_trafnosc(o, nazwa), -i, o) for i, o in enumerate(_okna())]
    najlepsze = max(trafienia, key=lambda t: t[:2], default=None)
    return najlepsze[2] if najlepsze and najlepsze[0] else None


def _z_przodu() -> ws.Okno | None:
    h = ws.okno_z_przodu()
    if h and ws.klasa_okna(h) not in ws.POWLOKA:
        return ws.okno(h)
    return next((o for o in _okna() if not o.zminimalizowane and o.tytul), None)


@_w_ekranie
def aplikacja_z_przodu() -> tuple[int, str]:
    o = _z_przodu()
    return (o.pid, o.opis) if o else (0, "")


@_w_ekranie
def pid_aplikacji(nazwa: str) -> int | None:
    o = _okno_programu(nazwa)
    return o.pid if o else None


@_w_ekranie
def otwarte_okna() -> list[str]:
    """Otwarte okna dla człowieka i modelu: „Notatnik („faktura.txt - Notatnik”)”."""
    return list(dict.fromkeys(f"{o.opis} („{_tekst(o.tytul, 60)}”)" for o in _okna() if o.tytul))


def _okna_do_odczytu(pid: int | None) -> tuple[ws.Okno | None, list[ws.Okno], list[ws.Okno]]:
    """Okno programu na wierzchu, rozwinięte nad nim listy i menu, i pozostałe okna tego programu."""
    wszystkie = _okna()
    if pid is None:
        przod = _z_przodu()
        if przod is None:
            return None, [], []
        pid = przod.pid
        wszystkie = [przod, *(o for o in wszystkie if o.hwnd != przod.hwnd)]
    swoje = [o for o in wszystkie if o.pid == pid]
    glowne = next((o for o in swoje if o.tytul and not _rozwijane(o)), swoje[0] if swoje else None)
    if glowne is None:
        return None, [], []
    nad = swoje[: swoje.index(glowne)] if pid else []
    rozwiniete = [o for o in nad if _rozwijane(o)] or [o for o in swoje if o.klasa == "#32768"]
    return glowne, rozwiniete[:4], [o for o in swoje if o.tytul and o.hwnd != glowne.hwnd and not _rozwijane(o)]


def _rozwijane(o: ws.Okno) -> bool:
    """Menu i rozwinięta lista to osobne okna bez paska tytułu."""
    return o.klasa == "#32768" or (not o.tytul and ws.styl(o.hwnd) & 0x00C00000 != 0x00C00000)


# --- odczyt ------------------------------------------------------------------------------------------------------------
_ROLE = {
    50000: "Button",
    50001: "Calendar",
    50002: "CheckBox",
    50003: "ComboBox",
    50004: "TextField",
    50005: "Link",
    50006: "Image",
    50007: "ListItem",
    50008: "List",
    50009: "Menu",
    50010: "MenuBar",
    50011: "MenuItem",
    50012: "ProgressIndicator",
    50013: "RadioButton",
    50014: "ScrollBar",
    50015: "Slider",
    50016: "Spinner",
    50017: "StatusBar",
    50018: "TabGroup",
    50019: "Tab",
    50020: "StaticText",
    50021: "Toolbar",
    50022: "ToolTip",
    50023: "Outline",
    50024: "TreeItem",
    50025: "Group",
    50026: "Group",
    50027: "Thumb",
    50028: "Table",
    50029: "Cell",
    50030: "TextArea",
    50031: "Button",
    50032: "Window",
    50033: "Group",
    50034: "Header",
    50035: "HeaderItem",
    50036: "Table",
    50037: "TitleBar",
    50038: "Separator",
}
_POMIN = {"ScrollBar", "Thumb", "Separator", "ToolTip"}  # z tym, co w środku
_BEZ_NAZWY = {"Button", "TextField", "ComboBox", "Window", "Cell", "TextArea", "CheckBox", "RadioButton"}
_STRONY = {"Chrome", "Gecko", "InternetExplorer", "MicrosoftEdge"}


def _rola(el: ws.El) -> str:
    if el.typ == 50030 and el.framework in _STRONY:
        return "WebArea"
    if el.typ == 50004 and el.hwnd and el.klasa.casefold() == "edit" and ws.styl(el.hwnd) & 0x0004:  # ES_MULTILINE
        return "TextArea"
    return _ROLE.get(el.typ, "Group")


def _haslo(el: ws.El) -> bool:
    if el.haslo:
        return True
    return bool(el.typ == 50004 and el.hwnd and el.klasa.casefold() == "edit" and ws.styl(el.hwnd) & 0x0020)


def czy_haslo(el: ws.El) -> bool:
    return ws.na_watku(lambda: _haslo(el))


def _nazwa(el: ws.El) -> str:
    if adres := _adres_komorki(el):
        return adres
    return _tekst((el.nazwa or el.opis).split("\t")[0])  # menu dopisuje do nazwy skrót: „Zapisz<Tab>Ctrl+S”


def _wartosc(el: ws.El, rola: str) -> str:
    if _haslo(el):
        return ""
    if rola in ("TextArea", "TextField") and not el.wartosc:
        with contextlib.suppress(ws.BladSystemu):
            return _tekst(ws.tekst_dokumentu(el, 400))
    w = _tekst(el.wartosc)
    return "" if w == _tekst(el.nazwa) and rola not in ("TextField", "TextArea", "Cell") else w


_KOMORKA = re.compile(r'^"?([A-Z]{1,3})"?\s*(\d{1,7})$')


def _adres_komorki(el: ws.El) -> str:
    """Excel nazywa komórkę `"A" 6` albo A6 zależnie od wersji; u nas zawsze A6."""
    if el.typ == 50029:
        for t in (el.autoid, el.nazwa):
            if m := _KOMORKA.match(t.strip()):
                return m.group(1) + m.group(2)
    return ""


def _dzieci(el: ws.El) -> list[ws.El]:
    try:
        dzieci = ws.dzieci(el, MAX_WEZLOW * 10 if el.typ in (50028, 50036) else MAX_WEZLOW)
    except ws.BladSystemu:  # element zniknął w trakcie odczytu
        return []
    adresy = [(d, _adres_komorki(d)) for d in dzieci]
    if sum(1 for _d, a in adresy if ADRES.match(a)) < 2:
        return dzieci[:MAX_WEZLOW]
    komorki = potrzebne_komorki([(d, a, bool(d.wartosc.strip())) for d, a in adresy])
    return [d for d, a in adresy if not ADRES.match(a)] + komorki


def _przyciete(r: tuple[int, int, int, int] | None, okno: tuple[int, int, int, int]) -> tuple | None:
    """Widoczna część elementu: środek długiego dokumentu bywa daleko pod oknem."""
    if r is None:
        return None
    x1, y1 = max(r[0], okno[0]), max(r[1], okno[1])
    x2, y2 = min(r[0] + r[2], okno[2]), min(r[1] + r[3], okno[3])
    return (x1, y1, x2 - x1, y2 - y1) if x2 > x1 and y2 > y1 else None


def _zbierz(okna: Iterable[ws.Okno], maks: int) -> tuple[list[Wezel], bool]:
    wezly: list[Wezel] = []
    kolejka: list[tuple[ws.El, int]] = []
    ramki = {o.hwnd: ws.ramka_okna(o.hwnd) for o in okna}
    for h in ramki:
        with contextlib.suppress(ws.BladSystemu):
            if (el := ws.element_okna(h)) is not None:
                el.okno = h
                kolejka.append((el, 0))
    byly: set[tuple[int, ...]] = set()
    koniec = time.monotonic() + CZAS_DRZEWA_S
    while kolejka and len(wezly) < maks and time.monotonic() < koniec:
        el, g = kolejka.pop(0)
        if el.id and el.id in byly:
            continue
        byly.add(el.id)
        rola, haslo = _rola(el), _haslo(el)
        if rola in _POMIN:
            continue
        nazwa, wartosc = _nazwa(el), _wartosc(el, rola)
        if nazwa or wartosc or rola in _BEZ_NAZWY:
            ramka = None if el.poza_ekranem else _przyciete(el.ramka, ramki[el.okno])
            wezly.append(Wezel(len(wezly) + 1, rola, nazwa, wartosc, ramka, el, g, haslo))
        if g < MAX_GLEBOKOSC and not haslo:
            for d in _dzieci(el):
                d.okno = el.okno
                kolejka.append((d, g + 1))
    return wezly, bool(kolejka)


@_w_ekranie
def drzewo(pid: int | None = None, maks: int = MAX_WEZLOW, _okno: object = None) -> tuple[str, list[Wezel]]:
    """Zwięzłe drzewo okna programu z przodu (albo wskazanego) razem z rozwiniętym menu: numerowane elementy z rolą,
    nazwą, wartością i środkiem na ekranie. `_okno` jest dla zgodności z Makiem: pracy w tle tu jeszcze nie ma."""
    glowne, rozwiniete, inne = _okna_do_odczytu(pid)
    if glowne is None:
        return "Aplikacja: brak okna", []
    if ws.zawieszone(glowne.hwnd):
        raise BladEkranu(f"program {glowne.opis} nie odpowiada (Windows oznaczył jego okno jako zawieszone)")
    if glowne.zminimalizowane:
        ws.rozwin(glowne.hwnd)
    wezly, uciete = _zbierz([*rozwiniete, glowne], maks)
    if len(wezly) < 25 and any(str(getattr(w.el, "klasa", "")).startswith("Chrome_") for w in wezly):
        time.sleep(1.2)  # przeglądarki i programy na nich zbudowane (Teams) wystawiają treść dopiero, gdy ktoś zapyta
        wezly, uciete = _zbierz([*rozwiniete, glowne], maks)
    naglowek = f"Aplikacja: {glowne.opis}; okno: „{_tekst(glowne.tytul)}”; elementów: {len(wezly)}"
    if uciete:
        naglowek += f" (ucięte po {len(wezly)}; okno ma więcej)"
    if inne:
        naglowek += "; inne okna tego programu: " + ", ".join(f"„{_tekst(o.tytul, 60)}”" for o in inne[:5])
    if ws.wyzsze_uprawnienia(glowne.pid):
        naglowek += "; UWAGA: " + _administrator(glowne.opis)
    return naglowek + "\n" + "\n".join(w.linia() for w in wezly), wezly


def _program_elementu(el: ws.El) -> ws.Okno | None:
    h = ws.okno_glowne(el.hwnd) if el.hwnd else 0
    if h:
        return ws.okno(h)
    return next((o for o in _okna() if o.pid == el.pid), None)


@_w_ekranie
def element_w_punkcie(x: float, y: float) -> dict:
    el = ws.element_w_punkcie(int(x), int(y))
    if el is None:
        return {}
    h = ws.okno_w_punkcie(int(x), int(y))
    o = ws.okno(h) if h else _program_elementu(el)
    rola = _rola(el)
    return {
        "rola": rola,
        "nazwa": _nazwa(el),
        "wartosc": _wartosc(el, rola),
        "haslo": _haslo(el),
        "aplikacja": o.opis if o else "",
        "okno": _tekst(o.tytul) if o else "",
        "pid": o.pid if o else el.pid or None,
        "hwnd": o.hwnd if o else 0,
    }


# Tu Enter albo przycisk uruchamia to, co stoi w polu: okno „Uruchamianie”, pasek adresu Eksploratora, „Uruchom nowe
# zadanie” w Menedżerze zadań i szukanie w menu Start.
_START = frozenset("searchhost searchapp searchui startmenuexperiencehost".split())
_URUCHAMIA = _START | {"explorer", "taskmgr"}


@_w_ekranie
def do_uruchomienia(rola: str = "", okno: int = 0) -> list[str] | None:
    """Teksty z pól, które program w tym miejscu uruchomiłby jak polecenie. None: tu nic takiego się nie dzieje.

    Bez `rola`: Enter w miejscu kursora. Z nią: naciśnięcie przycisku albo pozycji listy, w oknie `okno` albo z przodu."""
    el = None if rola else ws.element_z_klawiatura()
    okna = [
        ws.okno(h)
        for h in dict.fromkeys((okno or ws.okno_z_przodu(), el.hwnd and ws.okno_glowne(el.hwnd) if el else 0))
        if h
    ]
    okna = [o for o in okna if _rdzen(o.exe) in _URUCHAMIA or o.klasa == "#32770"]
    if not okna:
        return None
    if el is not None and _rola(el) in ("TextField", "TextArea", "ComboBox"):
        return [_cale_pole(el)]
    if rola == "ListItem" and not any(_rdzen(o.exe) in _START for o in okna):
        return []  # wystarczy nazwa pozycji: podpowiedź pod paskiem adresu to samo polecenie
    return [_cale_pole(w.el) for w in _zbierz(okna, MAX_WEZLOW)[0] if w.rola in ("TextField", "ComboBox")]


def _cale_pole(el: ws.El) -> str:
    if _haslo(el):
        return ""
    if el.wartosc:
        return el.wartosc
    try:
        return ws.tekst_dokumentu(el, 4000)
    except ws.BladSystemu:
        return ""


_SZUKANIE = re.compile(r"search|wyszuk|szukaj", re.I)


@_w_ekranie
def fokus() -> dict:
    """Element, który teraz przyjmuje klawiaturę, i przycisk domyślny jego okienka, który Enter naciska. Gdy okno ma
    przyciski, a program nie mówi, który jest domyślny: `nieznany` z ich nazwami."""
    przod = ws.okno_z_przodu()
    el = ws.element_z_klawiatura()
    rola = _rola(el) if el else ""
    domyslny, inne = _domyslny(el, przod)
    enter = {"domyslny": domyslny} | ({"nieznany": inne} if inne and not domyslny and rola != "Button" else {})
    if el is None:
        return enter
    szukanie = rola in ("TextField", "ComboBox") and _SZUKANIE.search(f"{el.autoid} {el.klasa} {el.rodzaj}")
    return {
        "rola": rola,
        "podrola": "SearchField" if szukanie else "",
        "nazwa": _nazwa(el),
        "haslo": _haslo(el),
        **enter,
    }


# Programy na silniku przeglądarki i ze Sklepu nie znają przycisku domyślnego okna, tylko formularze i okienka w środku.
_BEZ_DOMYSLNEGO = ("Chrome_", "Mozilla", "ApplicationFrameWindow", "WinUIDesktop", "Windows.UI.Core")
_PASEK_TYTULU = {"Minimize-Restore", "Maximize-Restore", "Close"}


def _domyslny(el: ws.El | None, hwnd: int) -> tuple[str, list[str]]:
    """Nazwa przycisku domyślnego (Enter go naciska) i nazwy przycisków okna. Główne okna znanych programów (Office,
    przeglądarki, Notatnik) go nie mają, więc ich przycisków nie czytamy. Wiele programów rysuje przyciski samo i nie
    zdradza, który jest domyślny."""
    r: ws.El | None = el if el is not None and el.framework == "XAML" else None
    for _ in range(MAX_GLEBOKOSC):  # okienko wewnątrz okna, np. „Zapisać zmiany?” w Notatniku
        if r is None or r.klasa == "ContentDialog":
            break
        try:
            r = ws.rodzic(r)
        except ws.BladSystemu:
            r = None
    if r is not None and r.klasa == "ContentDialog":
        guziki = [b for b, _d in ws.przyciski_domyslne(r) if b.aktywny]
        glowny = next((b for b in guziki if b.autoid == "PrimaryButton"), None)
        return (_tekst(glowny.nazwa) if glowny else ""), _nazwy(guziki)
    if not hwnd:
        return "", []
    o = ws.okno(hwnd)
    rdzen = _rdzen(o.exe)
    formularz = o.wlasciciel or o.klasa.startswith(("#32770", "WindowsForms10", "HwndWrapper"))
    if not formularz and (rdzen in _KATEGORIA or rdzen in _POCZTA or o.klasa.startswith(_BEZ_DOMYSLNEGO)):
        return "", []
    korzen = ws.element_okna(hwnd)
    przyciski = [
        (b, d)
        for b, d in (ws.przyciski_domyslne(korzen) if korzen else [])
        if b.aktywny and not (b.autoid in _PASEK_TYTULU and not b.klasa)
    ]
    domyslny = next((b for b, d in przyciski if d), None)
    if domyslny is None and o.klasa == "#32770":
        domyslny = next((b for b, _d in przyciski if b.autoid == "1"), None)  # IDOK
    return (_tekst(domyslny.nazwa) if domyslny else ""), _nazwy([b for b, _d in przyciski])


def _nazwy(przyciski: list[ws.El]) -> list[str]:
    return list(dict.fromkeys(_tekst(b.nazwa, 40) or "bez nazwy" for b in przyciski))


# Rodzaj programu po jego pliku: Windows nie ma spisu kategorii jak Mac.
_KATEGORIE = {
    "social-networking": "signal whatsapp whatsapp.root telegram slack discord ms-teams teams msteams skype viber "
    "messenger element wechat line zoom lync beeper ferdium rambox",
    "developer-tools": "code cursor devenv windowsterminal cmd powershell pwsh powershell_ise conhost wt putty kitty "
    "mintty alacritty wezterm-gui idea64 pycharm64 webstorm64 rider64 notepad++ sublime_text ssms",
    "utilities": "explorer notepad calc calculatorapp mspaint systemsettings excel winword powerpnt onenote soffice "
    "soffice.bin acrobat acrord32 sumatrapdf wordpad snippingtool taskmgr control mmc",
    "productivity": " ".join(_PRZEGLADARKI),
}
_KATEGORIA = {exe: k for k, lista in _KATEGORIE.items() for exe in lista.split()}
_POCZTA = frozenset("outlook olk thunderbird hxoutlook hxmail mailspring emclient betterbird thebat".split())


@_w_ekranie
def program_z_przodu(pid: int | None = None) -> dict:
    """Rodzaj programu z przodu albo `pid`."""
    o = next((x for x in _okna() if x.pid == pid), None) if pid else None
    o = o or _z_przodu()
    rdzen = _rdzen(o.exe) if o else ""
    if rdzen in _POCZTA:
        return {"kategoria": "productivity", "schematy": ["mailto"], "rozmowy": False}
    kategoria = _KATEGORIA.get(rdzen)
    if kategoria is not None:
        return {"kategoria": kategoria, "schematy": [], "rozmowy": kategoria == "social-networking"}
    return {"kategoria": "business", "schematy": [], "rozmowy": bool(o and ws.uzywa_mikrofonu_i_kamery(o.exe))}


def _ekran_okna(hwnd: int) -> tuple[int, int, int, int]:
    """Ekran, na którym leży największa część okna; bez okna: główny."""
    ekrany = ws.ekrany()
    if not ekrany:
        raise BladEkranu("Windows nie pokazuje żadnego ekranu (np. zamknięta sesja zdalnego pulpitu)")
    if not hwnd:
        return ekrany[0]
    x1, y1, x2, y2 = ws.ramka_okna(hwnd)

    def wspolne(e: tuple[int, int, int, int]) -> int:
        return max(0, min(x2, e[2]) - max(x1, e[0])) * max(0, min(y2, e[3]) - max(y1, e[1]))

    return max(ekrany, key=wspolne)


@_w_ekranie
def ekran_zrzutu() -> tuple[int, int, int, int]:
    """Lewy górny róg, szerokość i wysokość ekranu, który pokaże `zrzut`."""
    x1, y1, x2, y2 = _ekran_okna(ws.okno_z_przodu())
    return x1, y1, x2 - x1, y2 - y1


@_w_ekranie
def zrzut(sciezka: str | Path, szerokosc: int = 1280) -> Path:
    """Zrzut ekranu, na którym jest okno z przodu, zmniejszony do podanej szerokości."""
    sciezka = Path(sciezka)
    sciezka.parent.mkdir(parents=True, exist_ok=True)
    _pulpit()
    try:
        obraz = ws.obraz(_ekran_okna(ws.okno_z_przodu()))
    except OSError as e:
        raise BladEkranu(f"Windows nie oddał obrazu ekranu ({e})") from e
    if obraz.width > szerokosc:
        obraz = obraz.resize((szerokosc, max(1, round(obraz.height * szerokosc / obraz.width))))
    obraz.convert("RGB").save(sciezka, "PNG")
    return sciezka


# --- działanie ---------------------------------------------------------------------------------------------------------
def _administrator(program: str) -> str:
    return (
        f"program {program} działa jako administrator, a Windows nie przepuszcza do takiego okna kliknięć ani klawiszy "
        "zwykłych programów. Poproś człowieka, żeby zamknął ten program i otworzył go zwyczajnie, bez „Uruchom jako "
        "administrator”; wtedy zrobisz resztę. Gdy musi działać jako administrator, człowiek klika w nim sam, a Ty "
        "mówisz, co"
    )


def _pulpit() -> None:
    if not ws.pulpit_dostepny():
        raise CzlowiekMusi(
            "ekran jest zablokowany albo Windows pyta o zgodę administratora (przyciemniony ekran); odblokować albo "
            "odpowiedzieć może tylko człowiek"
        )


def nie_wlasne(pid: int | None) -> None:
    """W okna samego OpenKamil klika i pisze tylko człowiek (wlasne.py)."""
    if not pid:
        return
    if wlasne.moje(pid) or wlasne.nasz_program(ws.exe_procesu(pid)):
        wlasne.odmow()


def _wolno(hwnd: int) -> None:
    """Czyje jest okno, które dostanie ruch. Windows połyka zdarzenia do okna administratora bez błędu, więc i to
    sprawdzamy przed ruchem."""
    _pulpit()
    if hwnd:
        nie_wlasne(ws.pid_okna(hwnd))
    if hwnd and ws.wyzsze_uprawnienia(ws.pid_okna(hwnd)):
        raise CzlowiekMusi(_administrator(ws.okno(hwnd).opis))


@_w_ekranie
def kliknij(x: float, y: float, razy: int = 1) -> None:
    _wolno(ws.okno_w_punkcie(int(x), int(y)))
    ws.kliknij(int(x), int(y), razy)


@_w_ekranie
def kliknij_wezel(w: Wezel) -> str:
    kliknieto, nacisnieto = (f"{co} [{w.nr}] {w.rola} „{w.nazwa}”" for co in ("kliknięto", "naciśnięto"))
    dawny: ws.El = w.el
    try:
        el = ws.odswiez(dawny)
    except ws.BladSystemu:
        el = None
    if el is None:
        raise BladEkranu("tego elementu już nie ma w oknie (okno się zmieniło); zrób ekran_drzewo i weź nowy numer")
    el.okno = dawny.okno
    if not el.aktywny:
        raise BladEkranu(
            f"„{w.nazwa}” jest teraz nieaktywne (wyszarzone); najpierw uzupełnij to, na co czeka to okno, i odczytaj "
            "je jeszcze raz"
        )
    _wolno(el.okno)
    rozwiniete = ws.klasa_okna(el.okno) == "#32768" or not ws.istnieje(el.okno)
    if not rozwiniete and ws.okno_z_przodu() != el.okno and not _nad_oknem(el.okno):
        ws.pokaz(el.okno)
        with contextlib.suppress(ws.BladSystemu):
            el = _z_oknem(ws.odswiez(el), el.okno) or el
    ramka = _widoczna(el)
    if ramka is None:
        with contextlib.suppress(ws.BladSystemu):
            if ws.przewin_do(el):
                time.sleep(0.3)
                el = _z_oknem(ws.odswiez(el), el.okno) or el
                ramka = _widoczna(el)
    if ramka is not None:
        x, y = int(ramka[0] + ramka[2] / 2), int(ramka[1] + ramka[3] / 2)
        if ws.okno_w_punkcie(x, y) in (el.okno, ws.okno_glowne(el.hwnd) if el.hwnd else el.okno):
            ws.kliknij(x, y)
            return kliknieto
    # Element zasłania inne okno albo nie ma go na ekranie: naciśnięcie wprost, bez myszy.
    try:
        if ws.nacisnij(el):
            return nacisnieto
    except ws.BladSystemu as e:
        if "nie odpowiedział" in str(e):  # przycisk otworzył okienko, a program czeka na odpowiedź w nim
            return nacisnieto
        raise
    raise BladEkranu(
        "elementu nie widać na ekranie (jest przewinięty albo zasłonięty innym oknem) i nie da się go nacisnąć wprost; "
        "przewiń okno (ekran_klawisz pagedown) albo dojdź do niego klawiaturą (tab, potem enter)"
    )


def _z_oknem(el: ws.El | None, okno: int) -> ws.El | None:
    if el is not None:
        el.okno = okno
    return el


def _widoczna(el: ws.El) -> tuple | None:
    return None if el.poza_ekranem else _przyciete(el.ramka, ws.ramka_okna(el.okno))


def _nad_oknem(hwnd: int) -> bool:
    """Czy z przodu stoi rozwinięta lista tego okna: wyciągnięcie okna na przód by ją zamknęło."""
    przod = ws.okno_z_przodu()
    return bool(przod) and _rozwijane(ws.okno(przod)) and ws.pid_okna(przod) == ws.pid_okna(hwnd)


KLAWISZE = {
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "spacja": 0x20,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "esc": 0x1B,
    "escape": 0x1B,
    "lewo": 0x25,
    "left": 0x25,
    "gora": 0x26,
    "up": 0x26,
    "prawo": 0x27,
    "right": 0x27,
    "dol": 0x28,
    "down": 0x28,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "menu": 0x5D,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
    **{c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"},
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    ";": 0xBA,
    "/": 0xBF,
}
MODYFIKATORY = {
    "ctrl": 0x11,
    "control": 0x11,
    "cmd": 0x11,
    "command": 0x11,
    "shift": 0x10,
    "alt": 0x12,
    "option": 0x12,
    "win": 0x5B,
    "windows": 0x5B,
}


@_w_ekranie
def klawisz(skrot: str) -> None:
    """Np. "enter", "tab", "ctrl+z", "alt+f". „cmd” z Maca to tu Ctrl."""
    czesci = [c.strip().lower() for c in skrot.split("+") if c.strip()]
    if not czesci or czesci[-1] not in KLAWISZE:
        raise BladEkranu(
            f"nieznany klawisz: {skrot}; dostępne: {', '.join(k for k in KLAWISZE if len(k) > 1)}, litery i cyfry"
        )
    for m in czesci[:-1]:
        if m not in MODYFIKATORY:
            raise BladEkranu(f"nieznany modyfikator: {m}; dostępne: ctrl, shift, alt, win, np. ctrl+shift+z")
    _wolno(ws.okno_z_przodu())
    ws.pusc_modyfikatory()
    ws.skrot(list(dict.fromkeys(MODYFIKATORY[m] for m in czesci[:-1])), KLAWISZE[czesci[-1]])


@_w_ekranie
def puszczone() -> None:
    ws.pusc_modyfikatory()


def wpisz(tekst: str) -> None:
    """Wpisuje tekst jak klawiatura (także polskie znaki), znak po znaku."""
    for i in range(0, len(tekst), 200):  # po kawałku: długi tekst nie wyczerpie czasu jednego wywołania
        _wpisz_kawalek(tekst[i : i + 200])


@_w_ekranie
def _wpisz_kawalek(tekst: str) -> None:
    _wolno(ws.okno_z_przodu())
    ws.pusc_modyfikatory()
    for znak in tekst:
        if znak in "\n\t":
            ws.skrot([], KLAWISZE["enter" if znak == "\n" else "tab"])
        else:
            ws.znak(znak)


@_w_ekranie
def wklej(tekst: str) -> None:
    """Wkleja tekst (Ctrl+V) i przywraca schowek. Wklejone nowe linie nie wysyłają wiadomości, w przeciwieństwie do
    Entera."""
    _wolno(ws.okno_z_przodu())
    dawne = ws.schowek_zapamietaj()
    ws.schowek_na_chwile(tekst)
    try:
        ws.pusc_modyfikatory()
        ws.skrot([MODYFIKATORY["ctrl"]], KLAWISZE["v"])
        time.sleep(0.6)
    finally:
        ws.schowek_ustaw(dawne)


# --- otwieranie --------------------------------------------------------------------------------------------------------
_NIE_PROGRAM = re.compile(
    r"\b(uninstall|odinstaluj|usuń|deinstal\w*|readme|help|pomoc|manual|podręcznik|release notes|licen[cs]\w*|website)\b",
    re.I,
)
_ADRES_STRONY = re.compile(r"\\https?://|\.(url|html?|txt|pdf|chm)$", re.I)


def _menu() -> list[tuple[str, str]]:
    with contextlib.suppress(Exception):  # bez spisu zostają okna, App Paths i programy systemu
        return [(n, a) for n, a in ws.programy_menu() if not _NIE_PROGRAM.search(n) and not _ADRES_STRONY.search(a)]
    return []


@_w_ekranie
def programy() -> list[str]:
    """Programy z menu Start (także ze Sklepu), nazwy w języku systemu."""
    return sorted({n for n, _a in _menu()}, key=str.casefold)


def _exe(nazwa: str) -> str | None:
    szukana = _czysta(nazwa)
    if (o := _okno_programu(nazwa)) and o.exe and _rdzen(o.exe) != "applicationframehost":
        return o.exe
    for rdzen in dict.fromkeys((*_INACZEJ.get(szukana, ()), szukana)):
        if not rdzen or not re.fullmatch(r"[\w .+-]+", rdzen):
            continue
        if sciezka := ws.sciezka_z_rejestru(f"{rdzen}.exe") or shutil.which(_SYSTEMOWE.get(rdzen, f"{rdzen}.exe")):
            return sciezka
    return None


@_w_ekranie
def exe_programu(nazwa: str) -> str | None:
    """Pełna ścieżka programu, np. „Excel” → …\\EXCEL.EXE; None, gdy go nie ma albo jest tylko ze Sklepu."""
    return _exe(nazwa)


def _adres_programu(nazwa: str) -> str | None:
    """Program z menu Start po nazwie, a gdy go tam nie ma, po pliku."""
    szukana = _czysta(nazwa)
    menu = _menu()
    dokladne = next((a for n, a in menu if _czysta(n) == szukana), None)
    if dokladne:
        return dokladne
    if szukana in _INACZEJ and (exe := _exe(nazwa)):
        return exe
    pasuje = sorted((n for n, _a in menu if len(szukana) > 2 and _ma_slowa(szukana, n)), key=len)
    if pasuje:
        return next(a for n, a in menu if n == pasuje[0])
    return _exe(nazwa)


def _uruchom(adres: str, *argumenty: str) -> None:
    try:
        ws.uruchom(adres, *argumenty)
    except OSError as e:
        kod = getattr(e, "winerror", None)
        if kod == 1223:
            powod = "Windows zapytał o zgodę administratora i nikt się nie zgodził"
        elif kod == 1155:
            powod = (
                "plik się nie otworzył: Windows nie wie, którym programem otworzyć taki plik; podaj program w polu "
                "aplikacja (dla zwykłego tekstu np. Notatnik) albo zapytaj człowieka, czym otwiera takie pliki"
            )
        else:
            powod = f"Windows odmówił otwarcia: {e.strerror or e}"
        raise BladEkranu(powod) from e


def _czekaj_na_okno(przed: set[int], pasuje: Callable[[ws.Okno], bool], sekundy: float = OKNO_PROGRAMU_S) -> bool:
    """Nowe okno na przód. Windows otwiera okna programu uruchomionego w tle często za innymi."""
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        time.sleep(0.4)
        okna = _okna()
        nowe = next((o for o in okna if pasuje(o)), None) or next(
            (o for o in okna if o.hwnd not in przed and o.tytul), None
        )
        if nowe is not None:
            time.sleep(0.5)
            return ws.pokaz(nowe.hwnd)
    return False


@_w_ekranie
def otworz_program(nazwa: str) -> bool:
    """Program na przód, a gdy nie działa, uruchamia go. Fałsz: uruchomiony, ale okna jeszcze nie widać. Brak programu:
    CalledProcessError, jak na Macu."""
    if o := _okno_programu(nazwa):
        return ws.pokaz(o.hwnd)
    if (adres := _adres_programu(nazwa)) is None:
        raise subprocess.CalledProcessError(1, nazwa)
    przed = {o.hwnd for o in _okna()}
    _uruchom(adres)
    return _czekaj_na_okno(przed, lambda o: _trafnosc(o, nazwa) > 0)


def _program_do_pliku(aplikacja: str) -> str | None:
    return _exe(aplikacja) or _adres_programu(aplikacja)


@_w_ekranie
def polecenie_uruchomienia(sciezka: str | Path, aplikacja: str | None = None) -> str:
    """Gotowe polecenie dla windows_polecenie, które uruchomi to, czego nie otwiera `otworz_plik`."""

    def ps(x: str) -> str:
        return "'" + re.sub("(['‘’‚‛])", r"\1\1", x) + "'"  # PowerShell kończy tekst także na ’ z Worda

    if not aplikacja:
        return f"Start-Process -FilePath {ps(str(sciezka))}"
    program = _program_do_pliku(aplikacja) or aplikacja
    return f"Start-Process -FilePath {ps(program)} -ArgumentList {ps(f'"{sciezka}"')}"


@_w_ekranie
def wykona_plik(sciezka: str | Path, aplikacja: str | None = None) -> bool:
    """Czy otwarcie uruchomi plik jako program, zamiast go pokazać.

    Jedna zasada: decyduje to, co z plikiem zrobi program, który go dostanie (wskazany albo domyślny). Edytor tekstu
    zawsze tylko pokazuje. Interpreter, powłoka i program z konsoli wykonują każdy plik, także zwykły tekst. Poza tym
    rozstrzyga rodzaj pliku: to, co za uruchamialne uważa Windows, i nasza lista.
    """
    plik = Path(sciezka)
    if plik.is_dir():
        return False
    if aplikacja:
        nazwa, adres = aplikacja, _program_do_pliku(aplikacja) or ""
    else:
        nazwa, adres = "", ws.program_typu(plik.suffix) if plik.suffix else ""
    if zw.edytor(nazwa or _rdzen(adres)):
        return False
    if adres.startswith("%1") or zw.uruchamia(plik):  # „%1”: plik jest sam swoim programem
        return True
    if plik.suffix and not zw.tylko_dokument(plik) and ws.grozny_typ(plik.suffix):
        return True
    if not nazwa and _rdzen(adres) == "rundll32":  # domyślna przeglądarka zdjęć i certyfikatów Windowsa
        return False
    return zw.wykonuje(nazwa, adres, ws.podsystem(adres) if adres.casefold().endswith(".exe") else None)


@_w_ekranie
def otworz_plik(sciezka: str | Path, aplikacja: str | None = None) -> None:
    """Jak dwuklik w plik albo „Otwórz za pomocą”."""
    plik = str(sciezka)
    przed = {o.hwnd for o in _okna()}
    if not aplikacja:
        typ = PureWindowsPath(plik).suffix
        domyslny = ws.program_typu(typ) if typ and (zw.uruchamia(Path(plik)) or ws.grozny_typ(typ)) else ""
        if zw.edytor(_rdzen(domyslny)):  # skrypt, który tu otwiera edytor: wprost w nim, więc na pewno nie ruszy
            _uruchom(domyslny, plik)
        else:
            _uruchom(plik)
    elif program := _program_do_pliku(aplikacja):
        _uruchom(program, plik)
    else:
        from openkamil.ekran.zgody_mac import podobne

        lista = ", ".join(podobne(aplikacja, sorted({n for n, _a in _menu()}))) or "żadnego podobnego"
        raise BladEkranu(f"na tym komputerze nie ma programu „{aplikacja}”; jest: {lista}")
    rdzen = PureWindowsPath(plik).stem.casefold()

    def pytanie(o: ws.Okno) -> bool:
        return o.hwnd not in przed and PureWindowsPath(o.exe).name.casefold() == ws.PYTANIE_CZYM

    _czekaj_na_okno(przed, lambda o: rdzen in o.tytul.casefold() or pytanie(o), 8.0)
    if any(map(pytanie, _okna())):
        raise BladEkranu(
            "plik się jeszcze nie otworzył: Windows pokazał okienko z pytaniem, którym programem go otworzyć. Zamknij to "
            "okienko i podaj program w polu aplikacja (dla zwykłego tekstu np. Notatnik) albo poproś człowieka, żeby sam "
            "wybrał w nim program"
        )


@_w_ekranie
def foldery_czlowieka() -> list[Path]:
    """Dokumenty, Pulpit i Pobrane tam, gdzie naprawdę leżą (także w OneDrive albo na innym dysku)."""
    return [f for n in ("dokumenty", "pulpit", "pobrane") if (f := ws.znany_folder(n)) is not None]


def otworz(sciezka: str | Path, aplikacja: str | None = None) -> None:
    otworz_plik(sciezka, aplikacja)


def otworz_aplikacje(nazwa: str) -> None:
    otworz_program(nazwa)


@_w_ekranie
def na_przod(nazwa: str) -> bool:
    o = _okno_programu(nazwa)
    return bool(o and ws.pokaz(o.hwnd))


def bezczynnosc_s() -> float | None:
    """Od ilu sekund nikt nie dotyka klawiatury ani myszy tego komputera (None: nie wiadomo)."""
    try:
        return ws.bezczynnosc_s()
    except (OSError, AttributeError):
        return None


# --- okna „Otwórz” i „Zapisz jako” --------------------------------------------------------------------------------------
# Numery pól są takie same w każdym języku Windowsa: 1148 i 1152 nazwa pliku w „Otwórz”, 1001 w „Zapisz jako”,
# przycisk 1 to „Otwórz” albo „Zapisz”, a 2 to „Anuluj”.
_POLA_NAZWY = ("1148", "1152", "1001")


class OknoPliku:
    def __init__(self, okno: ws.Okno, wezly: list[ws.El]) -> None:
        self.okno, self.elementy = okno, wezly
        pola = [e for nr in _POLA_NAZWY for e in wezly if e.typ == 50004 and e.autoid == nr]
        self.pole = pola[0] if pola else None
        self.zapis = any(e.autoid == "FileNameControlHost" for e in wezly) or bool(pola and pola[0].autoid == "1001")

    def przycisk(self, nr: str) -> ws.El | None:
        return next((e for e in self.elementy if e.autoid == nr and e.typ in (50000, 50031)), None)


def _okno_pliku() -> OknoPliku | None:
    przod = ws.okno_z_przodu()
    pid = ws.pid_okna(przod) if przod else 0
    for o in _okna():
        if o.klasa == "#32770" and (o.hwnd == przod or o.pid == pid):
            wezly, _ = _zbierz([o], 300)
            okno = OknoPliku(o, [w.el for w in wezly])
            if okno.pole is not None and okno.przycisk("1") and okno.przycisk("2"):
                return okno
    return None


def _czekaj_na_okno_pliku(sekundy: float) -> OknoPliku | None:
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        time.sleep(0.4)
        with contextlib.suppress(ws.BladSystemu):
            if okno := _okno_pliku():
                return okno
    return None


_slad: list[str] = []  # co po kolei działo się przy ostatnim zapisie; tylko w pamięci, do raportu z błędu


def _notuj(co: str) -> None:
    _slad.append(f"{time.monotonic():.1f} {co}")


def _w_polu(okno: OknoPliku) -> str | None:
    with contextlib.suppress(ws.BladSystemu):
        return e.wartosc if (e := ws.odswiez(okno.pole)) is not None else None
    return None


def _fokus_w_polu(okno: OknoPliku) -> bool:
    ws.ustaw_fokus(okno.pole)
    for _ in range(5):
        e = ws.element_z_klawiatura()
        if e is not None and (e.id == okno.pole.id or (e.typ, e.autoid) == (okno.pole.typ, okno.pole.autoid)):
            return True
        time.sleep(0.1)
    return False


def _wstaw_sciezke(okno: OknoPliku, sciezka: str) -> None:
    """Pełna ścieżka w polu „Nazwa pliku”, wpisana klawiszami.

    Nie przez SetValue z UI Automation, choć jest szybsze. Sprawdzone na Windows Server 2025 z ukrytymi rozszerzeniami
    (tak Windows ma na starcie), gdy pole miało już nazwę otwartego pliku: pole pokazywało całą nową ścieżkę, a Notatnik
    zapisał pod dawną nazwą w Dokumentach, bez pytania i bez błędu. Odczyt pola tego nie wykryje. Po klawiszach zapis
    trafia pod ścieżkę z pola.
    """
    _wolno(okno.okno.hwnd)
    zaznacz = (
        [([MODYFIKATORY["ctrl"]], KLAWISZE["a"])],
        [([], KLAWISZE["end"]), ([MODYFIKATORY["shift"]], KLAWISZE["home"])],
    )
    for skroty in zaznacz:  # drugi raz, gdy okno samo podmieniło nazwę, bo jeszcze się wczytywało
        ws.pokaz(okno.okno.hwnd)
        if not _fokus_w_polu(okno):
            _notuj(f"klawiatura poza polem nazwy: {ws.element_z_klawiatura()}")
            continue
        for mody, k in skroty:
            ws.skrot(mody, k)
        for i, znak in enumerate(sciezka):
            if i % 20 == 0 and ws.okno_z_przodu() != okno.okno.hwnd:  # reszta poszłaby do innego okna
                _notuj(f"w trakcie wpisywania na przód wyszło inne okno: {ws.okno_z_przodu()}")
                break
            ws.znak(znak)
        for _ in range(5):  # pole bywa o kilka liter za klawiszami
            time.sleep(0.2)
            if _w_polu(okno) == sciezka:
                break
        else:
            _notuj(f"po wpisaniu pole ma: {_w_polu(okno)!r}")
            if ws.okno_z_przodu() == okno.okno.hwnd:
                ws.skrot([], KLAWISZE["delete"])  # podpowiedź dopisana przez Windows za kursorem
            time.sleep(0.2)
        time.sleep(0.2)
        if _w_polu(okno) == sciezka:
            return
    raise _nie_ta_sciezka(okno)


def _nie_ta_sciezka(okno: OknoPliku) -> BladEkranu:
    """W polu nie ma ścieżki, o którą chodziło: okno się zamyka, zanim cokolwiek trafi w inne miejsce."""
    widac = _w_polu(okno)
    _notuj(f"anuluję okno, w polu jest {widac!r}")
    _nacisnij(okno.przycisk("2"))
    return BladEkranu(
        f"nie udało się wpisać ścieżki w pole „Nazwa pliku” (pole pokazuje „{widac or ''}”), więc zamknąłem to okno; nic nie "
        "wybrałem ani nie zapisałem. Spróbuj jeszcze raz, gdy nikt nie dotyka klawiatury i myszy"
    )


def _nacisnij(el: ws.El | None) -> None:
    if el is None:
        return
    try:
        if ws.nacisnij(el):
            return
    except ws.BladSystemu as e:
        if "nie odpowiedział" in str(e) or "już nie ma" in str(e):
            return
        raise
    ws.ustaw_fokus(el)
    ws.skrot([], KLAWISZE["spacja"])


def _pytanie(okno: OknoPliku) -> tuple[ws.Okno, str, list[ws.El]] | None:
    """Okienko nad oknem pliku: „plik już istnieje”, „nie ma takiego pliku”, ostrzeżenie o formacie."""
    for o in _okna():
        if o.pid == okno.okno.pid and o.hwnd != okno.okno.hwnd and o.klasa == "#32770" and o.wlasciciel:
            wezly, _ = _zbierz([o], 60)
            elementy = [w.el for w in wezly]
            if not any(e.autoid in _POLA_NAZWY and e.typ == 50004 for e in elementy):
                return o, " ".join(w.nazwa for w in wezly if w.rola == "StaticText")[:300], elementy
    return None


@_w_ekranie
def wybierz_plik(sciezka: str | Path) -> None:
    """W otwartym oknie „Otwórz” wpisuje pełną ścieżkę i naciska „Otwórz”."""
    okno = _okno_pliku()
    if okno is None:
        raise BrakOknaPliku
    if okno.zapis:
        raise BladEkranu("to okno „Zapisz jako”, a nie wyboru pliku; do zapisu służy ekran_zatwierdz_i_zapisz")
    _wstaw_sciezke(okno, str(sciezka))
    _nacisnij(okno.przycisk("1"))
    koniec = time.monotonic() + 8
    while time.monotonic() < koniec:
        time.sleep(0.4)
        if not ws.istnieje(okno.okno.hwnd):
            return
        if p := _pytanie(okno):
            raise BladEkranu(f"program odpowiedział na wybór pliku: „{p[1]}”")
    raise BladEkranu("okno wyboru pliku nie zamknęło się po „Otwórz”; sprawdź je przez ekran_drzewo")


class BrakOknaPliku(BladEkranu):
    pass


_OFFICE = {"excel", "winword", "powerpnt"}


def zapisz(aplikacja: str) -> None:
    """Zwykły zapis (Ctrl+S) otwartego już pliku. Nowy plik bez nazwy: BrakNazwy, a okno zapisu się zamyka."""
    if not na_przod(aplikacja):
        raise BladEkranu(f"nie udało się wyciągnąć programu {aplikacja} na przód; nic nie zapisałem")
    klawisz("ctrl+s")
    _po_zapisie(aplikacja)


class BrakNazwy(BladEkranu):
    pass


@_w_ekranie
def _po_zapisie(aplikacja: str) -> None:
    okno = _czekaj_na_okno_pliku(2.5)
    if okno is not None and okno.zapis:
        _nacisnij(okno.przycisk("2"))
        raise BrakNazwy("program pyta, gdzie zapisać nowy plik")
    for _ in range(12):  # gwiazdka przy nazwie w tytule okna (Notatnik, edytory) znika, gdy plik jest już zapisany
        o = _okno_programu(aplikacja)
        if o is None or not _NIEZAPISANE.search(o.tytul):
            return
        time.sleep(0.4)
    raise BladEkranu(
        f"program {aplikacja} po Ctrl+S nadal pokazuje w tytule okna niezapisane zmiany; zrób ekran_drzewo i zobacz, "
        "o co pyta"
    )


_NIEZAPISANE = re.compile(r"^\*|\*(\s[-–—]\s|$)")


def _inna_tresc(plik: Path, dawna: str | None) -> bool:
    teraz = ws.odcisk_pliku(plik)
    return None not in (teraz, dawna) and teraz != dawna


@_w_ekranie
def zapisz_jako(aplikacja: str, sciezka: str | Path, nadpisz: bool = False) -> Path:
    """Zapis pod wskazaną ścieżką przez okno „Zapisz jako” programu. Istniejący plik zastępuje tylko z `nadpisz`."""
    cel = Path(sciezka)
    _slad.clear()
    o = _okno_programu(aplikacja)
    if o is None:
        raise BladEkranu(f"program {aplikacja} nie jest uruchomiony")
    if cel.exists() and not nadpisz:
        raise BladEkranu(f"plik {cel.name} już istnieje, a zgoda nie mówiła o zastąpieniu go; nic nie zapisałem")
    _wolno(o.hwnd)
    if not ws.pokaz(o.hwnd):
        raise BladEkranu(f"nie udało się wyciągnąć programu {aplikacja} na przód; nic nie zapisałem")
    ws.pusc_modyfikatory()
    okno = _okno_pliku()
    skroty = [([], "f12")] if _rdzen(o.exe) in _OFFICE else [([0x11, 0x10], "s"), ([], "f12")]
    for mody, k in skroty:
        if okno is None:
            ws.skrot(mody, KLAWISZE[k])
            okno = _czekaj_na_okno_pliku(4)
    if okno is None or not okno.zapis:
        raise BladEkranu(
            f"program {aplikacja} nie otworzył okna „Zapisz jako”; nic nie zapisałem. Otwórz je z menu programu (Plik › "
            "Zapisz jako) i poproś o zapis jeszcze raz"
        )
    nazwa_okna, foldery = _w_polu(okno) or "", _foldery_okna(okno)
    _notuj(f"okno „{okno.okno.tytul}” nad „{o.tytul}”: pole {nazwa_okna!r}, folder {foldery}")
    _wstaw_sciezke(okno, str(cel))
    # program pisze plik dopiero po zamknięciu okna, więc sam plik na dysku nic nie mówi
    przed, tresc, od = ws.stan_pliku(cel), ws.odcisk_pliku(cel), time.time()
    w_polu = _w_polu(okno)
    _notuj(f"przed „Zapisz” pole {w_polu!r}, plik {przed}")
    if w_polu != str(cel):
        raise _nie_ta_sciezka(okno)
    _nacisnij(okno.przycisk("1"))
    _notuj("naciśnięte „Zapisz”")
    koniec, poprzedni, widok = time.monotonic() + 20, None, None
    while time.monotonic() < koniec:
        time.sleep(0.4)
        if (teraz := _okna_programu(o.pid)) != widok:
            _notuj(f"okna programu: {teraz}")
            widok = teraz
        if not ws.istnieje(okno.okno.hwnd):
            stan = ws.stan_pliku(cel)
            if stan and stan != przed and stan == poprzedni:  # zmieniony i od poprzedniego spojrzenia już ten sam
                _notuj(f"plik zapisany: {stan}")
                return cel
            poprzedni = stan
        if p := _pytanie(okno):
            _odpowiedz(okno, p, cel, nadpisz)
    if _inna_tresc(cel, tresc):  # data i rozmiar bywają nieświeże (dysk sieciowy), treść nie
        return cel
    raise BladEkranu(_czemu_nie_zapisany(aplikacja, okno, cel, tresc, _zapisane_obok(cel, nazwa_okna, foldery, od)))


def _wspomina(tekst: str, plik: Path) -> bool:
    """Czy tekst mówi o tym pliku. Windows z ukrytymi rozszerzeniami pokazuje samą nazwę, bez „.txt”."""
    nazwa = f"(?:{re.escape(plik.name)}|{re.escape(plik.stem)})"
    return re.search(rf"(?<!\w){nazwa}(?!\w)(?!\.\w)", tekst, re.IGNORECASE) is not None


def _okna_programu(pid: int) -> list[str]:
    return [f"„{o.tytul}” ({o.klasa} {o.hwnd})" for o in _okna() if o.pid == pid]


def _odpowiedz(okno: OknoPliku, pytanie: tuple[ws.Okno, str, list[ws.El]], cel: Path, nadpisz: bool) -> None:
    """„Tak” tylko na pytanie o ten plik i tylko ze zgodą na zastąpienie; inaczej zapis się nie odbywa."""
    okienko, tekst, elementy = pytanie
    tak = next((e for e in elementy if e.autoid in ("CommandButton_6", "6")), None)
    nie = next((e for e in elementy if e.autoid in ("CommandButton_7", "7", "CommandButton_2", "2")), None)
    o_ten_plik = _wspomina(" ".join(e.nazwa for e in elementy), cel)
    _notuj(f"pytanie „{okienko.tytul}”: {[(e.typ, e.autoid, e.nazwa) for e in elementy]}")
    zgoda = tak is not None and nadpisz and cel.exists() and o_ten_plik
    _notuj(f"naciskam {(tak if zgoda else nie)!r}")
    if zgoda:
        _nacisnij(tak)
        time.sleep(0.5)
        return
    _nacisnij(nie)
    time.sleep(0.5)
    _nacisnij(okno.przycisk("2"))
    raise BladEkranu(f"program zapytał: „{tekst}”; nic nie zapisałem")


_SCIEZKA = re.compile(r"[A-Za-z]:\\.*|\\\\[^\\]+\\.*")


def _foldery_okna(okno: OknoPliku) -> list[str]:
    """Folder pokazany w pasku adresu okna („Adres: C:\\Faktury”)."""
    napisy = [t for e in okno.elementy if e.typ != 50004 for t in (e.nazwa, e.wartosc)]
    return list(dict.fromkeys(m.group() for t in napisy if (m := _SCIEZKA.search(t))))[:5]


def _zapisane_obok(cel: Path, nazwa_okna: str, foldery: list[str], od: float) -> list[Path]:
    """Pliki o tej nazwie (albo o nazwie, którą okno miało na początku) zapisane w tej chwili w innym miejscu."""
    miejsca = [cel.parent, *map(Path, foldery), *foldery_czlowieka(), Path.home()]
    nazwy = {
        w.casefold()
        for n in (cel.name, PureWindowsPath(nazwa_okna).name)
        if n and "*" not in n
        for w in (n, n + cel.suffix, PureWindowsPath(n).stem)
    }
    znalezione = []
    for folder in dict.fromkeys(miejsca):
        with contextlib.suppress(OSError):
            for p in folder.iterdir():
                if p != cel and p.name.casefold() in nazwy and p.is_file() and p.stat().st_mtime >= od - 2:
                    znalezione.append(p)
    return znalezione[:3]


def _czemu_nie_zapisany(aplikacja: str, okno: OknoPliku, cel: Path, tresc: str | None, obok: list[Path]) -> str:
    _notuj(f"plik docelowy bez zmian: {ws.stan_pliku(cel)}; zapisane obok: {obok}")
    if obok:
        return (
            f"program {aplikacja} zapisał nie tam, gdzie trzeba: {', '.join(map(str, obok))}. W {cel} nie ma tych zmian. Powiedz "
            "człowiekowi o tym pliku, sam go nie usuwaj, i zapisz jeszcze raz pod właściwą ścieżkę"
        )
    o, nazwa = _okno_programu(aplikacja), cel.name
    zapisany_w_tytule = (
        o is not None
        and not ws.istnieje(okno.okno.hwnd)
        and _wspomina(o.tytul, cel)
        and not _NIEZAPISANE.search(o.tytul)
    )
    if not zapisany_w_tytule:
        czego = f"plik {nazwa} się nie zmienił" if ws.stan_pliku(cel) else f"nie widać pliku {nazwa} na dysku"
        return f"po „Zapisz” {czego}; zrób ekran_drzewo i zobacz, o co pyta program"
    if ws.stan_pliku(cel) and (tresc is None or ws.odcisk_pliku(cel) is None):
        return (
            f"program {aplikacja} pokazuje {nazwa} jako zapisany, ale nie mogę tego potwierdzić, bo plik jest zajęty albo bardzo "
            "duży. Przeczytaj go i porównaj z tym, co pokazuje ekran_drzewo; gdy ma starą treść, zapisz jeszcze raz"
        )
    czego = "jest nadal stara treść" if ws.stan_pliku(cel) else "nie ma tego pliku"
    return (
        f"program {aplikacja} pokazuje {nazwa} jako zapisany, ale pod {cel} {czego}: zmiany są tylko w oknie programu. Nie "
        "zamykaj go i zapisz jeszcze raz pod inną nazwą, a gdy to nie pomoże, poproś człowieka o zapis z menu programu"
    )


# --- pomoc przy błędzie ------------------------------------------------------------------------------------------------
@_w_ekranie
def diagnostyka(maks: int = 150) -> str:
    """Stan ekranu jednym tekstem: wersja, ekrany, okna i drzewo okna z przodu. Do raportu z testu na Windowsie."""
    linie = [ws.wersja()]

    def dopisz(co: str, f: Callable[[], Any]) -> None:
        try:
            linie.append(f"{co}: {f()}")
        except Exception as e:  # noqa: BLE001 - raport ma powstać mimo błędów
            linie.append(f"{co}: BŁĄD {type(e).__name__}: {e}")

    dopisz("ekrany", ws.ekrany)
    dopisz("pulpit dostępny", ws.pulpit_dostepny)
    dopisz("okno z przodu", lambda: ws.okno(ws.okno_z_przodu()))
    dopisz("okna", lambda: "\n  " + "\n  ".join(map(str, _okna())))
    dopisz("klawiatura", ws.element_z_klawiatura)
    dopisz("ostatni zapis", lambda: "\n  " + "\n  ".join(_slad))
    dopisz("drzewo", lambda: "\n" + "\n".join(_z_numerami(drzewo(None, maks)[1])))
    return "\n".join(linie)


def _z_numerami(wezly: list[Wezel]) -> list[str]:
    return [f"{w.linia()} typ={w.el.typ} id={w.el.autoid!r} klasa={w.el.klasa!r}" for w in wezly]
