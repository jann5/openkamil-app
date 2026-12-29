"""Klikanie, pisanie i klawisze w wybranym programie, także gdy człowiek pracuje w innym.

Wołają to cienkie zaczepy w narzedzia_ekranu.py, gdy system ma okna i pracę w tle (cel.system). Sprawdzenia przed
ostatecznym krokiem (wysłanie, zakup, usunięcie, zapis) są te same co przy zwykłej myszy i klawiaturze: droga w tle
niczego nie omija.
"""

from __future__ import annotations

import io
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from copy import copy
from typing import TYPE_CHECKING, Any

from openkamil.ekran import cel, tlo
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.pamiec import BladPamieci
from openkamil.przegladarka import strona as strona_www

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

MAX_BOK = 1280  # dłuższy bok obrazu dla modelu
SPRAWDZ = "Sprawdź efekt przez ekran_drzewo"
GDZIE = {
    "aplikacja": ("string", False, "program, gdy inny niż ten, w którym ostatnio pracowałeś"),
    "okno": ("string", False, "tytuł albo numer okna z ekran_okna, gdy program ma ich kilka"),
}


# --- wskazanie ---------------------------------------------------------------------------------------------------------
def do_odczytu(p: Praca, mac: Any, w: Any, a: dict) -> tuple[int, Any]:
    """(program, okno): okno None to to, którego program sam ostatnio używał."""
    s = cel.stan(p)
    okno = cel.wybrane_okno(p, mac, w, a) if a.get("okno") not in (None, "") else None
    if okno is None:
        pid, nazwa = cel.program(p, mac, w, a)
        if a.get("aplikacja"):
            s.okno = None  # cały program: jego bieżące okno, nie to, które Kamil wskazał wcześniej
        elif s.okno is not None:
            okno = cel.wybrane_okno(p, mac, w, {})
    else:
        pid, nazwa = okno.pid, okno.program
    s.odczyt = (pid, nazwa, okno)
    s.punkty_z = pid
    return pid, okno.el if okno is not None else None


def element(p: Praca, mac: Any, w: Any, a: dict, pola: bool = False) -> tuple[Any, int, str, Any]:
    """Element po nazwie ze świeżego odczytu: (element, pid, program, okno). Numery z ekran_drzewo zostają ważne."""
    okno = cel.wybrane_okno(p, mac, w, a) if a.get("okno") not in (None, "") or cel.stan(p).okno is not None else None
    pid, program = (okno.pid, okno.program) if okno is not None else cel.program(p, mac, w, a)
    if a.get("aplikacja") and okno is not None and not a.get("okno"):  # program wskazany na nowo, okno sprzed zmiany
        pid, program = cel.program(p, mac, w, a)
        okno = okno if okno.pid == pid else None
    _, wezly = mac.drzewo(pid, maks=ne.MAX_WEZLOW_SZUKAJ, okno=okno.el if okno is not None else None)
    if pola:  # przy pisaniu pole „Szukaj” jest ważniejsze niż przycisk „Szukaj”
        wezly = [x for x in wezly if x.rola not in cel.NACISKANE or x.rola in cel.POLA]
    e = cel.znajdz_element(wezly, str(a["element"]), a.get("ktory"))
    e = copy(e)
    e.nr = 0
    return e, pid, program, okno


def _w_punkcie(p: Praca, mac: Any, w: Any, a: dict) -> tuple[Any, int | None, str, Any]:
    s, x, y = cel.stan(p), float(a["x"]), float(a["y"])
    if a.get("aplikacja") or a.get("okno"):
        do_odczytu(p, mac, w, a)
    pid = s.punkty_z
    okno = s.okno if s.okno is not None and s.okno.pid == pid else None
    d = w.element_w(x, y, pid)
    pid = pid or d.get("pid")
    program = next((n[1] for n in w.uruchomione() if n[0] == pid), s.program)
    return _z_opisu(d, (x, y, 0.0, 0.0)), pid, program, okno


class _Punkt:
    """Element pod punktem: tyle, ile trzeba do sprawdzenia i naciśnięcia."""

    def __init__(self, d: dict, ramka: tuple):
        self.nr, self.rola, self.nazwa = 0, d.get("rola") or "", d.get("nazwa") or ""
        self.wartosc, self.haslo, self.el, self.ramka = d.get("wartosc") or "", bool(d.get("haslo")), d.get("el"), ramka


_z_opisu = _Punkt


def _sprawdz(e: Any) -> None:
    ne._sprawdz_cel(e.haslo, ne._napis(e.rola, e.nazwa, e.wartosc), e.rola)  # noqa: SLF001


def _nie_zasloniety(w: Any, pid: int | None, program: str, x: float, y: float) -> None:
    """Prawdziwe kliknięcie trafia w to, co widać. Okno innego programu w tym miejscu dostałoby je zamiast naszego."""
    d = w.element_w(x, y)
    obcy = d.get("pid")
    if pid is not None and obcy not in (None, pid) and any(x[0] == obcy for x in w.uruchomione()):
        inny = next(x[1] for x in w.uruchomione() if x[0] == obcy)
        raise BladPamieci(
            f"w tym miejscu okno programu {inny} zasłania {program}, więc nic nie kliknąłem. Przesuń okno {program} "
            "przez ekran_okno albo kliknij element po nazwie."
        )
    if d:
        _sprawdz(_z_opisu(d, None))


# --- na wierzchu -------------------------------------------------------------------------------------------------------
@contextmanager
def wierzch(p: Praca | None, mac: Any, w: Any, a: dict, po_zgodzie: bool = False) -> Iterator[None]:
    """Program z wywołania na wierzchu, gdy krok wymaga prawdziwej klawiatury. Bez okien w systemie: jak dotąd."""
    if w is None:
        yield
        return
    pid, program = cel.program(p, mac, w, a) if p is not None else w.z_przodu()
    s = cel.stan(p)
    okno = s.okno if s.okno is not None and s.okno.pid == pid else None
    with tlo.na_wierzchu(p, w, pid, program, a.get("na_wierzchu") or "", okno=okno, po_zgodzie=po_zgodzie):
        yield


# --- kliknięcie --------------------------------------------------------------------------------------------------------
JAK = {"podwojnie": "kliknięto dwa razy", "prawym": "kliknięto prawym przyciskiem"}


def kliknij(p: Praca, mac: Any, w: Any, a: dict) -> str:
    s = cel.stan(p)
    if a.get("nr") is not None:
        e = ne._wezel(p, a["nr"])  # noqa: SLF001
        pid, program, okno = s.odczyt or (*w.z_przodu(), None)
    elif a.get("element"):
        e, pid, program, okno = element(p, mac, w, a)
    elif a.get("x") is not None and a.get("y") is not None:
        e, pid, program, okno = _w_punkcie(p, mac, w, a)
    else:
        raise BladPamieci("podaj element (nazwa z okna), nr z ekran_drzewo albo x i y")
    _sprawdz(e)
    if pid is not None and pid != s.pid:
        s.ustaw(pid, program, okno)
    jak, tryb = a.get("jak") or "", a.get("na_wierzchu") or ""
    w_punkt = isinstance(e, _Punkt)
    nazwa = ne._napis(e.rola, e.nazwa, e.wartosc) or e.rola  # noqa: SLF001
    cel.slad(p, f"kliknięcie „{nazwa}”" if nazwa else "kliknięcie", e.ramka)
    pid = pid if pid is not None else w.z_przodu()[0]
    ne._nie_wlasna_karta(mac, nazwa if e.nazwa or e.wartosc else "", e.ramka, pid)  # noqa: SLF001
    if not tryb and not jak and not tlo.zwykla_droga(w, pid) and (wynik := tlo.kliknij(w, pid, e)):
        time.sleep(0.4)
        return f"{wynik}{tlo.W_TLE}. {SPRAWDZ}."
    with tlo.na_wierzchu(p, w, pid, program, tryb, okno=okno):
        if e.el is not None:
            w.podnies(e.el)
        if e.ramka is None and not jak:
            wynik = mac.kliknij_wezel(e)
        elif e.ramka is None:
            raise BladPamieci("ten element nie ma położenia na ekranie; podaj x i y z ekran_zrzut")
        else:
            x, y = e.ramka[0] + e.ramka[2] / 2, e.ramka[1] + e.ramka[3] / 2
            _nie_zasloniety(w, pid, program, x, y)
            podpis = e.nazwa or a.get("element") or ""
            co = f"w punkt ({a['x']},{a['y']})" if w_punkt else f"{e.rola} „{podpis}”"
            if jak == "prawym":
                w.kliknij_prawym(x, y)
            elif w_punkt or jak:
                mac.kliknij(x, y, 2 if jak else 1)
            else:
                mac.kliknij_wezel(e)
                co = f"[{e.nr}] {co}" if e.nr else co
            wynik = f"{JAK.get(jak, 'kliknięto')} {co}"
        time.sleep(0.4)
        if jak == "prawym":  # menu zniknie, gdy ekran wróci do człowieka, więc czytamy je od razu
            wynik += _menu_podreczne(mac, pid, okno)
    return wynik.replace("[0] ", "") + f". {SPRAWDZ}."


def _menu_podreczne(mac: Any, pid: int, okno: Any) -> str:
    try:
        _, wezly = mac.drzewo(pid, maks=ne.MAX_WEZLOW_SZUKAJ, okno=okno.el if okno is not None else None)
    except RuntimeError:
        return ""
    pozycje = list(dict.fromkeys(x.nazwa for x in wezly if x.rola == "MenuItem" and x.nazwa))
    return f"; w menu: {', '.join(pozycje[:25])}" if pozycje else ""


# --- pisanie -----------------------------------------------------------------------------------------------------------
def _tresc(tekst: str) -> str:
    return tekst.replace("\r\n", "\n").replace("\r", "\n").replace("\x03", "\n")


def wpisz(p: Praca, mac: Any, w: Any, a: dict, z_klawiatury: Callable[[dict], str]) -> str:
    """W tle tylko to, co da się wstawić w pole i sprawdzić odczytem; reszta idzie z klawiatury, z programem na wierzchu."""
    e = None
    if a.get("element"):
        e, pid, program, okno = element(p, mac, w, a, pola=True)
        f = {"rola": e.rola, "nazwa": e.nazwa, "haslo": e.haslo, "el": e.el, "pid": pid}
    else:
        if a.get("okno"):
            cel.wybrane_okno(p, mac, w, a)
        pid, program = cel.program(p, mac, w, a if not a.get("okno") else {})
        s = cel.stan(p)
        okno = s.okno if s.okno is not None and s.okno.pid == pid else None
        f = {**w.fokus(pid), "pid": pid}
    if f.get("haslo"):
        raise BladPamieci("to pole hasła; Kamil nie wpisuje haseł, poproś człowieka")
    zastap, tryb, tekst = a.get("zastap") is True, a.get("na_wierzchu") or "", _tresc(a["tekst"])
    if zastap and f.get("rola") not in cel.POLA:
        raise BladPamieci("zastap działa tylko w polu tekstowym; podaj element z nazwą pola")
    el, rola = f.get("el"), f.get("rola")
    pole = f.get("nazwa") or (str(a["element"]).strip() if e else "")  # pole bez własnej nazwy: podpis obok niego
    cel.slad(p, f"wpisanie w pole „{pole}”" if pole else "wpisywanie", e.ramka if e else None)
    wysyla = "\n" in tekst and ne._enter_wysyla(mac, f)  # noqa: SLF001
    w_tle = el is not None and rola in cel.POLA and "\t" not in tekst
    if w_tle and not tryb and not tlo.zwykla_droga(w, pid):
        tresc = tekst.rstrip("\n") if wysyla else tekst
        if "\n" not in tresc or rola == "TextArea":
            if (w.zastap_w if zastap else w.wpisz_w)(el, tresc) if tresc or zastap else True:
                if tresc != tekst:
                    return f"Wpisane {len(tresc)} znaków, ale NIE wysłane. " + ne._po_co_karta("enter")  # noqa: SLF001
                return f"wpisano {len(tresc)} znaków w pole „{pole or rola}”{tlo.W_TLE}"
    with tlo.na_wierzchu(p, w, pid, program, tryb, okno=okno):
        if e is not None:
            w.podnies(e.el)
            if not w.fokus_na(e.el) or w.fokus(pid).get("el") != e.el:
                if e.ramka is not None:
                    _nie_zasloniety(w, pid, program, e.ramka[0] + e.ramka[2] / 2, e.ramka[1] + e.ramka[3] / 2)
                mac.kliknij_wezel(e)
            time.sleep(0.2)
        if zastap:
            if w.fokus(pid).get("rola") not in cel.POLA:
                raise BladPamieci(
                    "kursor nie stanął w tym polu, więc nic nie zmieniłem; kliknij je i spróbuj jeszcze raz"
                )
            mac.klawisz("cmd+a")
            mac.klawisz("backspace")
        return z_klawiatury(a) if tekst else "pole wyczyszczone"


# --- klawisze ----------------------------------------------------------------------------------------------------------
def z_menu(w: Any, pid: int, skrot: str) -> str | None:
    """Skrót wybrany w menu programu, bez klawiatury i bez wychodzenia na wierzch. None: tak się nie da."""
    if (x := tlo.pozycja_ze_skrotem(w, pid, skrot)) is None or not x.czynna:
        return None
    w.wybierz_z_menu(pid, x)
    return cel.sciezka_menu(x)


def sprawdz_menu(x: Any) -> None:
    """Pozycja menu z ostatecznym skutkiem: po nazwie albo po skrócie, który ma w menu (np. „Archiwizuj” z ⌘S)."""
    nazwa, sciezka = x.sciezka[-1], cel.sciezka_menu(x)
    if x.skrot in ne.ZAKAZANE_SKROTY or ne.OSTATECZNE.match(nazwa) or strona_www.ostateczny(nazwa):
        raise BladPamieci(
            f"„{sciezka}” to ostateczny krok (zapis, wysłanie, druk, zamknięcie, usunięcie). Wywołaj ekran_zatwierdz_krok "
            f"z przycisk=„{sciezka}”, {ne._jak_poprosic(strona_www.skutek(nazwa))}."  # noqa: SLF001
        )


def menu(p: Praca, mac: Any, w: Any, a: dict) -> str:
    """Spis menu programu albo wybór jednej pozycji, bez rozwijania menu na ekranie."""
    okno = cel.wybrane_okno(p, mac, w, a) if a.get("okno") not in (None, "") else None
    pid, program = (okno.pid, okno.program) if okno is not None else cel.program(p, mac, w, a)
    if okno is None and (s := cel.stan(p)).okno is not None and s.okno.pid == pid:
        okno = s.okno
    if not (sciezka := str(a.get("sciezka") or "").strip()):
        return _spis_menu(w, pid, program, str(a.get("szukaj") or "").strip())
    if okno is not None:
        w.stan_okna(okno, "glowne")
    x = cel.znajdz_w_menu(w, pid, sciezka)
    sprawdz_menu(x)
    tryb = a.get("na_wierzchu") or ""
    cel.slad(p, f"menu {cel.sciezka_menu(x)}")
    if tryb:
        with tlo.na_wierzchu(p, w, pid, program, tryb, okno=okno):
            _wybierz(w, pid, cel.znajdz_w_menu(w, pid, sciezka), program)  # program na wierzchu włącza swoje pozycje
            time.sleep(0.5)
        return f"wybrano {cel.sciezka_menu(x)} w programie {program}. {SPRAWDZ}."
    _wybierz(w, pid, x, program)
    time.sleep(0.5)
    return (
        f"wybrano {cel.sciezka_menu(x)} w programie {program}{'' if w.z_przodu()[0] == pid else tlo.W_TLE}. {SPRAWDZ}."
    )


def _wybierz(w: Any, pid: int, x: Any, program: str) -> None:
    if not x.czynna:
        raise BladPamieci(
            f"„{cel.sciezka_menu(x)}” jest teraz nieczynne. Zwykle brakuje zaznaczenia albo otwartego dokumentu: zrób to "
            f"najpierw. Gdy okno {program} jest w tle, a pozycja powinna działać, dodaj na_wierzchu=gdy_wolny."
        )
    w.wybierz_z_menu(pid, x)


def _spis_menu(w: Any, pid: int, program: str, szukaj: str) -> str:
    wszystkie = w.menu(pid)
    te = [x for x in wszystkie if szukaj.casefold() in cel.sciezka_menu(x).casefold()] if szukaj else wszystkie
    if not te:
        return (
            f"W menu programu {program} nie ma „{szukaj}”. Główne menu: {', '.join(dict.fromkeys(x.sciezka[0] for x in wszystkie))}."
            if wszystkie
            else f"Program {program} nie pokazuje menu. Zostają przyciski w oknie: ekran_drzewo."
        )
    linie = [
        cel.sciezka_menu(x)
        + (f" [{x.skrot}]" if x.skrot else "")
        + (" (włączone)" if x.zaznaczona else "")
        + ("" if x.czynna else " (nieczynne)")
        for x in te
    ]
    return f"Menu programu {program}, {len(linie)} pozycji:\n" + "\n".join(linie)


# --- przeciąganie ------------------------------------------------------------------------------------------------------
_KOSZ = re.compile(r"^\W*(kosz|trash|bin)\b", re.I)


def _koniec(p: Praca, mac: Any, w: Any, a: dict) -> tuple[Any, str]:
    """Element albo punkt, na którym puszczamy: (co tam jest, program)."""
    if a.get("do_nr") is not None:
        return ne._wezel(p, a["do_nr"]), ""  # noqa: SLF001
    if a.get("do_element"):
        e, _, program, _ = element(p, mac, w, {"element": a["do_element"], "ktory": a.get("do_ktory")})
        return e, program
    if a.get("do_x") is None or a.get("do_y") is None:
        raise BladPamieci("podaj, gdzie puścić: do_element, do_nr albo do_x i do_y")
    x, y = float(a["do_x"]), float(a["do_y"])
    d = w.element_w(x, y)
    return _Punkt(d, (x, y, 0.0, 0.0)), next((n[1] for n in w.uruchomione() if n[0] == d.get("pid")), "")


def _srodek(e: Any) -> tuple[float, float]:
    if e.ramka is None:
        raise BladPamieci(f"„{e.nazwa}” nie ma położenia na ekranie; podaj punkt x i y z ekran_zrzut")
    return e.ramka[0] + e.ramka[2] / 2, e.ramka[1] + e.ramka[3] / 2


def przeciagnij(p: Praca, mac: Any, w: Any, a: dict) -> str:
    """Zawsze prawdziwa mysz: przeciągania nie da się zrobić w tle."""
    s = cel.stan(p)
    if a.get("nr") is not None:
        e = ne._wezel(p, a["nr"])  # noqa: SLF001
        pid, program, okno = s.odczyt or (*w.z_przodu(), None)
    elif a.get("element"):
        e, pid, program, okno = element(p, mac, w, a)
    elif a.get("x") is not None and a.get("y") is not None:
        e, pid, program, okno = _w_punkcie(p, mac, w, a)
    else:
        raise BladPamieci("podaj, co przeciągnąć: element, nr albo x i y")
    _sprawdz(e)
    _koniec(p, mac, w, a)  # brak celu zgłaszamy, zanim cokolwiek wyjdzie na wierzch
    pid = pid if pid is not None else w.z_przodu()[0]
    with tlo.na_wierzchu(p, w, pid, program, a.get("na_wierzchu") or "", okno=okno):
        if e.el is not None:
            w.podnies(e.el)
        do, w_czym = _koniec(p, mac, w, a)  # teraz widać, co naprawdę leży w miejscu docelowym
        if _KOSZ.match(do.nazwa or ""):
            raise BladPamieci(
                "przeciągnięcie do Kosza to usunięcie. Zaznacz ten element i wywołaj ekran_zatwierdz_krok z "
                f"skrot=cmd+backspace, {ne._jak_poprosic('usun')}."  # noqa: SLF001
            )
        _sprawdz(do)
        ne._nie_wlasna_karta(mac, do.nazwa, do.ramka)  # noqa: SLF001
        (x1, y1), (x2, y2) = _srodek(e), _srodek(do)
        if abs(x1 - x2) + abs(y1 - y2) < 4:
            raise BladPamieci("początek i koniec to to samo miejsce, więc nic nie przeciągnąłem")
        _nie_zasloniety(w, pid, program, x1, y1)
        cel.slad(p, f"przeciągnięcie „{e.nazwa}”" if e.nazwa else "przeciągnięcie", e.ramka)
        w.przeciagnij((x1, y1), (x2, y2))
        time.sleep(0.4)
    co = f"„{e.nazwa}”" if e.nazwa else f"z punktu ({x1:.0f},{y1:.0f})"
    gdzie = f"„{do.nazwa}”" if do.nazwa else f"punkt ({x2:.0f},{y2:.0f})"
    return f"przeciągnięto {co} na {gdzie}" + (f" w programie {w_czym}" if w_czym else "") + f". {SPRAWDZ}."


def klawisz(p: Praca, mac: Any, w: Any, a: dict, skrot: str, z_klawiatury: Callable[[], str]) -> str:
    """Skrót już sprawdzony: nie jest ostatecznym krokiem. Enter i spację sprawdza ta funkcja, w docelowym programie."""
    if a.get("okno"):
        cel.wybrane_okno(p, mac, w, a)
    pid, program = cel.program(p, mac, w, a if not a.get("okno") else {})
    s = cel.stan(p)
    okno = s.okno if s.okno is not None and s.okno.pid == pid else None
    tryb = a.get("na_wierzchu") or ""
    ne._sprawdz_klawisz(mac, skrot, lambda: {**w.fokus(pid), "pid": pid})  # noqa: SLF001
    cel.slad(p, f"klawisz {skrot}")
    if not tryb and not tlo.zwykla_droga(w, pid):
        if (x := tlo.pozycja_ze_skrotem(w, pid, skrot)) is not None:
            sprawdz_menu(x)
        if x is not None and x.czynna:
            w.wybierz_z_menu(pid, x)
            time.sleep(0.3)
            return f"wybrano {cel.sciezka_menu(x)} ({skrot}){tlo.W_TLE}"
        if skrot == "cmd+a" and w.zaznacz_wszystko(pid):
            return f"zaznaczono całe pole w programie {program} (w tle, bez zabierania ekranu)"
        if x is None:  # skrótu z menu nieczynnego w tle program i tak by nie przyjął: od razu na wierzch
            return _klawisz_w_tle(mac, w, pid, program, okno, skrot)
    with tlo.na_wierzchu(p, w, pid, program, tryb, okno=okno):
        return z_klawiatury()


def _klawisz_w_tle(mac: Any, w: Any, pid: int, program: str, okno: Any, skrot: str) -> str:
    przed = (tlo.odcisk(mac, pid, okno), w.zaznaczenie(pid))
    w.klawisz_do(pid, skrot)
    time.sleep(0.4)
    if (tlo.odcisk(mac, pid, okno), w.zaznaczenie(pid)) != przed:
        return f"naciśnięto {skrot} w programie {program} (w tle, bez zabierania ekranu)"
    return (
        f"wysłałem {skrot} do programu {program} w tle, ale w jego oknie nic się nie zmieniło. Niektóre programy "
        "słuchają klawiatury tylko na wierzchu: sprawdź ekran_drzewo i powtórz z na_wierzchu=gdy_wolny, jeśli "
        "klawisz nie zadziałał."
    )


# --- obraz -------------------------------------------------------------------------------------------------------------
def zaslon(ob: Any, ramka: tuple, hasla: list) -> Any:  # noqa: ANN401
    """Czarne prostokąty na polach haseł. `ramka`: którą część ekranu pokazuje obraz, w punktach."""
    from PIL import ImageDraw

    if not hasla:
        return ob
    x0, y0, sz, wy = ramka
    kx, ky = ob.width / max(sz, 1), ob.height / max(wy, 1)
    rys = ImageDraw.Draw(ob)
    for x, y, s, h in hasla:
        a, b = ((x - x0) * kx - 2, (y - y0) * ky - 2), ((x - x0 + s) * kx + 2, (y - y0 + h) * ky + 2)
        if b[0] > 0 and b[1] > 0 and a[0] < ob.width and a[1] < ob.height:
            rys.rectangle((a, b), fill="black")
    return ob


def zrzut(p: Praca, mac: Any, w: Any, a: dict) -> tuple[str, bytes]:
    """Jedno okno (także zasłonięte) albo cały ekran, z zasłoniętymi hasłami."""
    s = cel.stan(p)
    if a.get("aplikacja") or a.get("okno"):
        o = cel.wybrane_okno(p, mac, w, a)
        if o is None:
            raise BladPamieci(
                f"program {s.program} nie ma teraz żadnego okna. Otwórz je przez ekran_menu albo ekran_otworz."
            )
        o = w.odswiez(o)
        ob, ramka, hasla = w.obraz_okna(o), o.ramka, w.pola_hasel(o)
        co, s.punkty_z = f"Okno {cel.opis_okna(o)}", o.pid
    else:
        ekrany = w.ekrany()
        nr = int(a.get("ekran") or 1)
        e = next((x for x in ekrany if x.nr == nr), None)
        if e is None:
            raise BladPamieci(f"nie ma ekranu {nr}; są: {', '.join(str(x.nr) for x in ekrany)}")
        ob, ramka, hasla = w.obraz_ekranu(e), e.ramka, w.pola_hasel()
        co, s.punkty_z = f"Cały ekran {nr}" if len(ekrany) > 1 else "Cały ekran", None
    ob = zaslon(ob.convert("RGB"), ramka, hasla)
    if max(ob.size) > MAX_BOK:
        ob.thumbnail((MAX_BOK, MAX_BOK))
    k = ramka[2] / ob.width
    b = io.BytesIO()
    ob.save(b, "PNG")
    x0, y0 = round(ramka[0]), round(ramka[1])
    skala = f"{k:.3f}".rstrip("0").rstrip(".")
    punkt = (
        "Punkt z obrazu to ten sam punkt dla ekran_kliknij."
        if (x0, y0, skala) == (0, 0, "1")
        else f"Do ekran_kliknij przelicz punkt z obrazu: x = {x0} + {skala}·px, y = {y0} + {skala}·py."
    )
    return f"{co}, obraz {ob.width}×{ob.height}. {punkt}" + (" Pola haseł zasłonięte." if hasla else ""), b.getvalue()
