"""Okna i ekrany macOS: spis, obraz jednego okna, układanie, menu, przeciąganie i praca w tle. Własny kod na pyobjc.

Narzędzia (narzedzia_okien.py, tlo.py, nagranie_filmu.py) znają tylko te funkcje, więc drugi system dostaje moduł z tym
samym zestawem, a narzędzia zostają bez zmian (typy: dane_okien.py):

  ekrany() okna(pid) uruchomione() pid_elementu(el)
  obraz_okna(o) obraz_ekranu(e) pola_hasel(o)
  ustaw_ramke(o, ramka) stan_okna(o, stan)
  menu(pid) wybierz_z_menu(pid, pozycja)
  przeciagnij(z, do) kliknij_prawym(x, y) kursor() ustaw_kursor(x, y)
  umie_nacisnac(el) nacisnij(el) wpisz_w(el, tekst) zastap_w(el, tekst) fokus_na(el) fokus(pid) klawisz_do(pid, skrot)
  element_w(x, y, pid) podnies(el) zaznaczenie(pid) zaznacz_wszystko(pid)
  zablokowany() bez_ruchu_s() z_przodu() na_przod(pid)
  pula(): kontekst na czas pracy w osobnym wątku, gdy system tego wymaga

„W tle” znaczy tutaj: przez drzewo dostępności albo zdarzeniem wysłanym do jednego programu, bez ruszania kursora i bez
zmiany programu, w którym pracuje człowiek.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from dataclasses import replace

import ApplicationServices as AS  # pyobjc-framework-ApplicationServices
import objc
import Quartz  # pyobjc-framework-Quartz
from AppKit import NSScreen  # pyobjc-framework-Cocoa
from PIL import Image

from openkamil.ekran import mac
from openkamil.ekran.dane_okien import Ekran, Okno, Pozycja, Ramka

pula = objc.autorelease_pool  # bez niej obrazy z osobnego wątku zostają w pamięci

CZEKAJ_NA_PROGRAM_S = 1.5  # zawieszony program nie może zatrzymać spisu wszystkich okien
MIN_OKNO = 40  # mniejsze „okna” to cienie i paski programów, nie okna człowieka
MAX_POZYCJI_MENU = 600
_POLA = ("AXTextField", "AXTextArea", "AXComboBox")
_NAZWA_HASLA = re.compile(r"\b(has[łl]\w*|password|passcode|passphrase|pin|cvv|cvc)\b", re.I)


# --- spis --------------------------------------------------------------------------------------------------------------
def ekrany() -> list[Ekran]:
    """Pierwszy jest ekran główny. Punkty liczą się od jego lewego górnego rogu, tak jak przy klikaniu."""
    _, idy, _ = Quartz.CGGetActiveDisplayList(16, None, None)
    opisy = {int(s.deviceDescription().get("NSScreenNumber") or 0): s for s in NSScreen.screens() or []}
    wysokosc = Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size.height
    lista = []
    for i in idy or []:
        r = Quartz.CGDisplayBounds(i)
        ramka = (r.origin.x, r.origin.y, r.size.width, r.size.height)
        lista.append((not Quartz.CGDisplayIsMain(i), ramka[0], int(i), ramka))
    wynik = []
    for n, (inny, _x, i, ramka) in enumerate(sorted(lista), start=1):
        s, wolne = opisy.get(i), None
        if s is not None:
            v = s.visibleFrame()  # tu system liczy od dołu ekranu głównego
            wolne = (v.origin.x, wysokosc - v.origin.y - v.size.height, v.size.width, v.size.height)
        wynik.append(Ekran(n, ramka, not inny, str(s.localizedName()) if s is not None else "", i, wolne))
    return wynik


def _na_ekranie(ramka: Ramka, lista: list[Ekran]) -> int:
    x, y = ramka[0] + ramka[2] / 2, ramka[1] + ramka[3] / 2
    for e in lista:
        ex, ey, sz, wy = e.ramka
        if ex <= x < ex + sz and ey <= y < ey + wy:
            return e.nr
    return lista[0].nr if lista else 1


def _program(pid: int):  # noqa: ANN202
    el = AS.AXUIElementCreateApplication(int(pid))
    AS.AXUIElementSetMessagingTimeout(el, CZEKAJ_NA_PROGRAM_S)
    return el


def uruchomione() -> list[tuple[int, str, bool, bool]]:
    """Programy z własnymi oknami: (pid, nazwa, ukryty, z przodu)."""
    return [
        (int(a.processIdentifier()), str(a.localizedName() or ""), bool(a.isHidden()), bool(a.isActive()))
        for a in mac.programy()
        if a.activationPolicy() == 0 and int(a.processIdentifier()) > 0
    ]


def _z_systemu(wszystkie: bool = False) -> list[dict]:
    """Zwykłe okna według systemu, od wierzchu. Tytuł jest tylko ze zgodą na nagrywanie ekranu."""
    opcje = Quartz.kCGWindowListExcludeDesktopElements
    opcje |= Quartz.kCGWindowListOptionAll if wszystkie else Quartz.kCGWindowListOptionOnScreenOnly
    wynik = []
    for w in Quartz.CGWindowListCopyWindowInfo(opcje, Quartz.kCGNullWindowID) or []:
        r = w.get("kCGWindowBounds") or {}
        ramka = tuple(float(r.get(k) or 0) for k in ("X", "Y", "Width", "Height"))
        if w.get("kCGWindowLayer") != 0 or not w.get("kCGWindowAlpha") or min(ramka[2:]) < MIN_OKNO:
            continue
        wynik.append(
            {
                "id": int(w["kCGWindowNumber"]),
                "pid": int(w["kCGWindowOwnerPID"]),
                "program": str(w.get("kCGWindowOwnerName") or ""),
                "tytul": str(w.get("kCGWindowName") or ""),
                "ramka": ramka,
            }
        )
    return wynik


def _blisko(a: Ramka, b: Ramka) -> bool:
    return all(abs(x - y) <= 2 for x, y in zip(a, b, strict=True))


def _dopasuj(ramka: Ramka, tytul: str, z_systemu: list[dict]) -> dict | None:
    """To samo okno w spisie systemu. Dwa okna w jednym miejscu rozróżnia tytuł."""
    te = [w for w in z_systemu if _blisko(w["ramka"], ramka)]
    return next((w for w in te if w["tytul"] and w["tytul"] == tytul), te[0] if te else None)


def okna(pid: int | None = None) -> list[Okno]:
    """Okna wszystkich programów albo jednego, od wierzchu; na końcu te, których teraz nie widać."""
    ekr = ekrany()
    widoczne = _z_systemu()
    reszta: list[dict] | None = None
    przod = z_przodu()[0]
    wynik: list[tuple[int, Okno]] = []
    programy = uruchomione()
    if pid is not None and all(x[0] != pid for x in programy):
        programy.append((pid, mac._nazwa_app(pid), False, pid == przod))
    for ten, nazwa, ukryty, _ in programy:
        if pid is not None and ten != pid:
            continue
        app = _program(ten)
        glowne = mac._attr(app, "AXFocusedWindow") or mac._attr(app, "AXMainWindow")
        moje = [w for w in widoczne if w["pid"] == ten]
        for el in mac._attr(app, "AXWindows") or []:
            ramka = mac._punkt(el)
            if ramka is None or min(ramka[2:]) < MIN_OKNO:
                continue
            tytul = mac._tekst(mac._attr(el, "AXTitle"))
            zwiniete = bool(mac._attr(el, "AXMinimized"))
            w = None if zwiniete or ukryty else _dopasuj(ramka, tytul, moje)
            miejsce = 10_000 + len(wynik)
            if w is not None:
                moje.remove(w)
                miejsce = widoczne.index(w)
            else:
                reszta = _z_systemu(wszystkie=True) if reszta is None else reszta
                w = _dopasuj(ramka, tytul, [x for x in reszta if x["pid"] == ten])
            o = Okno(
                ten,
                nazwa,
                tytul,
                ramka,
                _na_ekranie(ramka, ekr),
                z_przodu=ten == przod and glowne is not None and el == glowne,
                zwiniete=zwiniete,
                ukryte=ukryty,
                widoczne=miejsce < 10_000,
                id=w["id"] if w else 0,
                el=el,
            )
            wynik.append((miejsce, o))
    return [o for _, o in sorted(wynik, key=lambda x: x[0])]


def odswiez(o: Okno) -> Okno:
    """To samo okno z aktualnym położeniem i tytułem."""
    ramka = mac._punkt(o.el) if o.el is not None else None
    if ramka is None:
        raise mac.BladEkranu(f"okno „{o.tytul or o.program}” jest już zamknięte")
    return replace(
        o,
        ramka=ramka,
        tytul=mac._tekst(mac._attr(o.el, "AXTitle")),
        zwiniete=bool(mac._attr(o.el, "AXMinimized")),
        ekran=_na_ekranie(ramka, ekrany()),
    )


def pid_elementu(el) -> int | None:  # noqa: ANN001
    err, pid = AS.AXUIElementGetPid(el, None)
    return int(pid) if err == 0 else None


# --- obraz -------------------------------------------------------------------------------------------------------------
def _na_obraz(cg) -> Image.Image | None:  # noqa: ANN001
    if cg is None:
        return None
    sz, wy = Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)
    if sz < 2 or wy < 2:
        return None
    dane = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(cg))
    return Image.frombuffer("RGB", (sz, wy), bytes(dane), "raw", "BGRX", Quartz.CGImageGetBytesPerRow(cg), 1)


def obraz_okna(o: Okno) -> Image.Image:
    """Samo okno, także gdy zasłania je inne. Zwiniętego system nie rysuje."""
    ob = None
    if o.id:
        ob = _na_obraz(
            Quartz.CGWindowListCreateImage(
                Quartz.CGRectNull,
                Quartz.kCGWindowListOptionIncludingWindow,
                o.id,
                Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution,
            )
        )
    if ob is None:
        raise mac.BladEkranu(
            f"system nie dał obrazu okna „{o.tytul or o.program}”"
            + (": jest zwinięte, najpierw je przywróć" if o.zwiniete else "")
        )
    return ob


def obraz_ekranu(e: Ekran) -> Image.Image:
    ob = _na_obraz(Quartz.CGDisplayCreateImage(e.id))
    if ob is None:
        raise mac.BladEkranu(f"system nie dał obrazu ekranu {e.nr}")
    return ob


def _pola(el, do_kiedy: float) -> Iterator[Ramka]:  # noqa: ANN001
    kolejka = [el]
    ile = 0
    while kolejka and ile < 4000 and time.monotonic() < do_kiedy:
        el = kolejka.pop(0)
        ile += 1
        rola = str(mac._attr(el, "AXRole") or "")
        haslo = mac.czy_haslo(el)
        if not haslo and rola in _POLA:  # „Pokaż hasło” zamienia pole hasła w zwykłe
            nazwa = " ".join(
                str(mac._attr(el, a) or "")
                for a in ("AXTitle", "AXDescription", "AXPlaceholderValue", "AXDOMIdentifier")
            )
            haslo = bool(_NAZWA_HASLA.search(nazwa.replace("_", " ").replace("-", " ")))
        if haslo:
            if (r := mac._punkt(el)) is not None:
                yield r
        elif rola not in ("AXTable", "AXOutline"):
            kolejka += list(mac._attr(el, "AXChildren") or [])[:200]


def pola_hasel(o: Okno | None = None, sekundy: float = 1.5) -> list[Ramka]:
    """Pola haseł do zasłonięcia: w jednym oknie albo we wszystkich, które teraz widać."""
    do_kiedy = time.monotonic() + sekundy
    if o is not None:
        return list(_pola(o.el, do_kiedy)) if o.el is not None else []
    return [r for x in okna() if x.widoczne for r in _pola(x.el, do_kiedy)]


# --- układanie ---------------------------------------------------------------------------------------------------------
def _ustaw(el, nazwa: str, typ: int, wartosc) -> int:  # noqa: ANN001
    return AS.AXUIElementSetAttributeValue(el, nazwa, AS.AXValueCreate(typ, wartosc))


def ustaw_ramke(o: Okno, ramka: Ramka) -> Okno:
    """Przesuwa i zmienia rozmiar. Program może mieć własny najmniejszy rozmiar: liczy się to, co oddaje ta funkcja."""
    x, y, sz, wy = ramka
    # Rozmiar dwa razy: przed przesunięciem okno bywa za duże, żeby zmieścić się na nowym miejscu.
    for nazwa, typ, w in (
        ("AXSize", AS.kAXValueCGSizeType, Quartz.CGSizeMake(sz, wy)),
        ("AXPosition", AS.kAXValueCGPointType, Quartz.CGPointMake(x, y)),
        ("AXSize", AS.kAXValueCGSizeType, Quartz.CGSizeMake(sz, wy)),
    ):
        err = _ustaw(o.el, nazwa, typ, w)
        if err != 0 and nazwa == "AXPosition":
            raise mac.BladEkranu(f"program {o.program} nie pozwala przesunąć tego okna")
    time.sleep(0.2)
    return odswiez(o)


def stan_okna(o: Okno, stan: str) -> None:
    """„zwin”, „przywroc”, „na_przod” albo „glowne”: to okno programu, którego dotyczy jego menu, bez wychodzenia przed
    inne programy."""
    if stan == "glowne":
        AS.AXUIElementSetAttributeValue(o.el, "AXMain", True)
        return
    if stan == "zwin":
        if AS.AXUIElementSetAttributeValue(o.el, "AXMinimized", True) != 0:
            raise mac.BladEkranu(f"program {o.program} nie pozwala zwinąć tego okna")
        return
    if o.ukryte:
        AS.AXUIElementSetAttributeValue(_program(o.pid), "AXHidden", False)
    if o.zwiniete:
        AS.AXUIElementSetAttributeValue(o.el, "AXMinimized", False)
    if stan == "na_przod":
        AS.AXUIElementPerformAction(o.el, "AXRaise")
        AS.AXUIElementSetAttributeValue(o.el, "AXMain", True)
        na_przod(o.pid)


# --- menu --------------------------------------------------------------------------------------------------------------
_MODY_MENU = ((4, "ctrl", True), (2, "alt", True), (1, "shift", True), (8, "cmd", False))  # bit 8 znaczy: bez Cmd
_ZNAKI_MENU = {"\x08": "backspace", "\x7f": "backspace", "\r": "enter", "\x03": "enter", "\x1b": "esc", "\t": "tab"}
_WIRTUALNE = {51: "backspace", 36: "enter", 76: "enter", 53: "esc", 48: "tab"}


def _skrot_menu(el) -> str:  # noqa: ANN001
    znak = str(mac._attr(el, "AXMenuItemCmdChar") or "")
    kod = mac._attr(el, "AXMenuItemCmdVirtualKey")
    klawisz = _ZNAKI_MENU.get(znak) or znak.lower().strip() or _WIRTUALNE.get(int(kod) if kod is not None else -1, "")
    if not klawisz:
        return ""
    bity = int(mac._attr(el, "AXMenuItemCmdModifiers") or 0)
    mody = [n for bit, n, jest in _MODY_MENU if bool(bity & bit) is jest]
    return "+".join([*(m for m in ("cmd", "ctrl", "alt", "shift") if m in mody), klawisz])


def _pozycje(el, nad: tuple[str, ...], ile: list[int]) -> Iterator[Pozycja]:  # noqa: ANN001
    for d in mac._attr(el, "AXChildren") or []:
        if mac._attr(d, "AXRole") == "AXMenu":
            yield from _pozycje(d, nad, ile)
            continue
        nazwa = mac._tekst(mac._attr(d, "AXTitle"))
        if not nazwa or ile[0] >= MAX_POZYCJI_MENU:
            continue
        ile[0] += 1
        sciezka = (*nad, nazwa)
        pod = [x for x in mac._attr(d, "AXChildren") or [] if mac._attr(x, "AXRole") == "AXMenu"]
        if not pod:
            yield Pozycja(
                sciezka,
                bool(mac._attr(d, "AXEnabled")),
                bool(mac._attr(d, "AXMenuItemMarkChar")),
                _skrot_menu(d),
                d,
            )
        for m in pod:
            yield from _pozycje(m, sciezka, ile)


def menu(pid: int, od: str = "") -> list[Pozycja]:
    """Pozycje menu programu, bez rozwijania go na ekranie. `od`: tylko to jedno menu z paska (np. „Plik”)."""
    pasek = mac._attr(_program(pid), "AXMenuBar")
    if pasek is None:
        return []
    ile = [0]
    wynik: list[Pozycja] = []
    for i, m in enumerate(mac._attr(pasek, "AXChildren") or []):
        nazwa = mac._tekst(mac._attr(m, "AXTitle"))
        # Pierwsze menu (jabłko) należy do systemu: wyłączenie komputera i wylogowanie nie są sprawą tego programu.
        if i == 0 or not nazwa or (od and nazwa.casefold() != od.casefold()):
            continue
        wynik += _pozycje(m, (nazwa,), ile)
    return wynik


def wybierz_z_menu(pid: int, pozycja: Pozycja) -> None:
    mac.nie_wlasne(pid)
    if AS.AXUIElementPerformAction(pozycja.el, "AXPress") != 0:
        raise mac.BladEkranu(f"program nie przyjął pozycji menu „{pozycja.sciezka[-1]}”")


# --- mysz --------------------------------------------------------------------------------------------------------------
def kursor() -> tuple[float, float]:
    p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return (p.x, p.y)


def ustaw_kursor(x: float, y: float) -> None:
    Quartz.CGWarpMouseCursorPosition((x, y))
    Quartz.CGAssociateMouseAndMouseCursorPosition(True)


def kliknij_prawym(x: float, y: float) -> None:
    mac._w_punkt(x, y)
    mac._mysz(Quartz.kCGEventMouseMoved, x, y)
    time.sleep(0.05)
    for typ in (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp):
        e = Quartz.CGEventCreateMouseEvent(None, typ, (x, y), Quartz.kCGMouseButtonRight)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, e)
        time.sleep(0.05)


def przeciagnij(z: tuple[float, float], do: tuple[float, float], sekundy: float = 0.6) -> None:
    """Naciśnięcie, ruch i puszczenie. Krótki postój na początku i na końcu, bo programy czekają na zamiar człowieka."""
    x1, y1 = z
    x2, y2 = do
    mac._w_punkt(x1, y1)
    mac._w_punkt(x2, y2)
    mac._mysz(Quartz.kCGEventMouseMoved, x1, y1)
    time.sleep(0.08)
    mac._mysz(Quartz.kCGEventLeftMouseDown, x1, y1)
    try:
        time.sleep(0.2)
        krokow = max(12, int(sekundy * 60))
        for i in range(1, krokow + 1):
            t = i / krokow
            mac._mysz(Quartz.kCGEventLeftMouseDragged, x1 + (x2 - x1) * t, y1 + (y2 - y1) * t)
            time.sleep(sekundy / krokow)
        time.sleep(0.25)
    finally:
        mac._mysz(Quartz.kCGEventLeftMouseUp, x2, y2)


# --- praca w tle -------------------------------------------------------------------------------------------------------
def umie_nacisnac(el) -> bool:  # noqa: ANN001
    err, akcje = AS.AXUIElementCopyActionNames(el, None)
    return err == 0 and "AXPress" in (akcje or [])


def nacisnij(el) -> bool:  # noqa: ANN001
    mac.nie_wlasne(pid_elementu(el))
    err = AS.AXUIElementPerformAction(el, "AXPress")
    return err in (0, AS.kAXErrorCannotComplete)  # -25204: przycisk otworzył okno i program odpowie dopiero po nim


def _ustawialny(el, nazwa: str) -> bool:  # noqa: ANN001
    err, tak = AS.AXUIElementIsAttributeSettable(el, nazwa, None)
    return err == 0 and bool(tak)


def wpisz_w(el, tekst: str) -> bool:  # noqa: ANN001
    """Tekst w miejsce kursora (albo zaznaczenia) tego pola. False: program tego nie przyjął i nic się nie zmieniło."""
    mac.nie_wlasne(pid_elementu(el))
    przed = mac._attr(el, "AXValue")
    if _ustawialny(el, "AXSelectedText"):
        AS.AXUIElementSetAttributeValue(el, "AXSelectedText", tekst)
        time.sleep(0.15)
        if (po := mac._attr(el, "AXValue")) != przed and tekst.strip() in str(po or ""):
            return True
        if po != przed:
            raise mac.BladEkranu(f"w polu jest teraz „{mac._tekst(po)}” zamiast wpisywanego tekstu")
    if not str(przed or "") and _ustawialny(el, "AXValue"):  # tylko puste pole: cudzej treści nie nadpisujemy
        AS.AXUIElementSetAttributeValue(el, "AXValue", tekst)
        time.sleep(0.15)
        return str(mac._attr(el, "AXValue") or "") == tekst
    return False


def zastap_w(el, tekst: str) -> bool:  # noqa: ANN001
    """Cała zawartość pola na nową. False: program tego nie przyjął."""
    mac.nie_wlasne(pid_elementu(el))
    if not _ustawialny(el, "AXValue"):
        return False
    przed = mac._attr(el, "AXValue")
    AS.AXUIElementSetAttributeValue(el, "AXValue", tekst)
    time.sleep(0.15)
    po = str(mac._attr(el, "AXValue") or "")
    if po != tekst and po != str(przed or ""):
        raise mac.BladEkranu(f"w polu jest teraz „{mac._tekst(po)}” zamiast wpisywanego tekstu")
    return po == tekst


def element_w(x: float, y: float, pid: int | None = None) -> dict:
    """Co jest w tym punkcie: na ekranie, jak widać, albo w samym programie `pid`, także gdy zasłania go inny."""
    skad = AS.AXUIElementCreateSystemWide() if pid is None else _program(pid)
    err, el = AS.AXUIElementCopyElementAtPosition(skad, float(x), float(y), None)
    if err != 0 or el is None:
        return {}
    opis = mac.opis_fokusu(el)
    return {
        **opis,
        "wartosc": "" if opis["haslo"] else mac._tekst(mac._attr(el, "AXValue")),
        "pid": pid or pid_elementu(el),
        "el": el,
    }


def podnies(el) -> None:  # noqa: ANN001
    """Okno tego elementu nad inne okna tego samego programu."""
    if (okno := mac._attr(el, "AXWindow")) is not None:
        AS.AXUIElementPerformAction(okno, "AXRaise")


def fokus_na(el) -> bool:  # noqa: ANN001
    mac.nie_wlasne(pid_elementu(el))
    return AS.AXUIElementSetAttributeValue(el, "AXFocused", True) == 0


def fokus(pid: int) -> dict:
    """To samo co mac.fokus(), ale w jednym programie, także gdy nie jest z przodu. Pod „el” sam element."""
    el = mac._attr(_program(pid), "AXFocusedUIElement")
    if el is None:
        return {"domyslny": mac._domyslny(mac._okno(pid)[1])}
    return {**mac.opis_fokusu(el), "el": el}


def zaznaczenie(pid: int) -> tuple[int, int] | None:
    """Miejsce kursora i długość zaznaczenia w polu, w którym program ma klawiaturę."""
    el = mac._attr(_program(pid), "AXFocusedUIElement")
    z = mac._attr(el, "AXSelectedTextRange") if el is not None else None
    if z is None:
        return None
    ok, r = AS.AXValueGetValue(z, AS.kAXValueCFRangeType, None)
    return (int(r[0]), int(r[1])) if ok else None


def zaznacz_wszystko(pid: int) -> bool:
    """Cała treść pola, w którym program ma klawiaturę. False: to nie jest pole albo program na to nie pozwala."""
    el = mac._attr(_program(pid), "AXFocusedUIElement")
    if el is None or not _ustawialny(el, "AXSelectedTextRange"):
        return False
    ile = int(mac._attr(el, "AXNumberOfCharacters") or 0)
    AS.AXUIElementSetAttributeValue(el, "AXSelectedTextRange", AS.AXValueCreate(AS.kAXValueCFRangeType, (0, ile)))
    time.sleep(0.1)
    return ile > 0 and zaznaczenie(pid) == (0, ile)


def _do_programu(pid: int, e) -> None:  # noqa: ANN001
    Quartz.CGEventPostToPid(pid, e)


def klawisz_do(pid: int, skrot: str) -> None:
    mac.nie_wlasne(pid)
    kod, flagi = mac.rozbierz_skrot(skrot)
    for wcisniety in (True, False):
        e = Quartz.CGEventCreateKeyboardEvent(None, kod, wcisniety)
        Quartz.CGEventSetFlags(e, flagi)
        _do_programu(pid, e)
        time.sleep(0.03)


# --- człowiek przy komputerze ------------------------------------------------------------------------------------------
def zablokowany() -> bool:
    s = Quartz.CGSessionCopyCurrentDictionary()
    return s is None or bool(s.get("CGSSessionScreenIsLocked"))


def bez_ruchu_s() -> float:
    """Ile sekund nikt nie dotknął myszy ani klawiatury. Ruchy Kamila też się liczą: odróżnia je tlo.py."""
    stan = Quartz.kCGEventSourceStateHIDSystemState
    return float(Quartz.CGEventSourceSecondsSinceLastEventType(stan, Quartz.kCGAnyInputEventType))


def z_przodu() -> tuple[int, str]:
    return mac.aplikacja_z_przodu()


def na_przod(pid: int) -> bool:
    for a in mac.programy():
        if int(a.processIdentifier()) == int(pid):
            a.unhide()
            AS.AXUIElementSetAttributeValue(_program(pid), "AXFrontmost", True)
            a.activateWithOptions_(0)
            for _ in range(20):
                if z_przodu()[0] == pid:
                    return True
                time.sleep(0.05)
    return False
