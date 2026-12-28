"""W którym programie, oknie i elemencie Kamil teraz pracuje.

Kamil czyta okno jednego programu, a człowiek w tym czasie używa innego. Dlatego „program z przodu” wystarcza tylko na
początek: odczyt ustala cel, a następne kliknięcia i klawisze idą do niego, choćby człowiek przełączył się gdzie indziej.
Element wskazuje się numerem z odczytu albo nazwą, którą widać w oknie.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

NACISKANE = ("Button", "Link", "MenuItem", "MenuButton", "PopUpButton", "CheckBox", "RadioButton", "Tab", "TabButton")
POLA = ("TextField", "TextArea", "ComboBox")
_NA_KONCU = " \t:…*"  # „Adres:”, „Zapisz jako…” i „Imię*” to te same nazwy bez ozdobników
MAX_PODPOWIEDZI = 25


@dataclass
class Stan:
    """Praca na ekranie w jednym zleceniu (Praca.ekran)."""

    pid: int | None = None
    program: str = ""
    okno: Any = None  # konkretne okno, gdy Kamil je wskazał; None: to, którego program sam używa
    punkty_z: int | None = None  # program, z którego obrazu Kamil ma współrzędne; None: cały ekran, jak widać
    odczyt: tuple[int, str, Any] | None = None  # skąd są numery elementów z ostatniego odczytu
    powiedziane: bool = False  # człowiek wie już, że Kamil czeka na wolny ekran
    trzymane: int = 0  # kilka kroków z rzędu oddaje ekran raz, na końcu
    zostaw: bool = False  # w tych krokach człowiek miał zobaczyć okno, więc zostaje na wierzchu
    nagranie: Any = None  # trwające nagranie ekranu (nagranie_filmu.py)

    def ustaw(self, pid: int, program: str, okno: Any = None) -> None:
        self.pid, self.program, self.okno = pid, program, okno
        self.punkty_z = pid


def stan(p: Praca | None) -> Stan:
    if p is None:
        return Stan()
    if p.ekran is None:
        p.ekran = Stan()
    return p.ekran


def system(mac: Any) -> Any:  # noqa: ANN401 - moduł z zestawem funkcji z mac_okna.py
    """Okna i praca w tle na tym systemie. None: ten system ich jeszcze nie ma i zostaje praca na wierzchu."""
    f = getattr(mac, "okna", None)
    return f() if callable(f) else None


def slad(p: Praca | None, co: str, ramka: Any = None) -> None:
    """Krok do nagrania, gdy trwa. `co` bez wpisywanego tekstu: z tego powstają napisy w filmie."""
    if p is not None and p.ekran is not None and p.ekran.nagranie is not None:
        p.ekran.nagranie.krok(co, ramka)


def nazwa_programu(tekst: Any) -> str:
    return str(tekst or "").strip().removesuffix(".app").strip()


# --- program i okno ----------------------------------------------------------------------------------------------------
def znajdz_program(mac: Any, w: Any, nazwa: str) -> tuple[int, str]:
    szukana = nazwa.casefold()
    lista = w.uruchomione()
    te = [x for x in lista if x[1].casefold() == szukana] or [x for x in lista if szukana in x[1].casefold()]
    nazwy = list(dict.fromkeys(x[1] for x in te))
    if len(nazwy) > 1:
        raise BladPamieci(f"„{nazwa}” pasuje do kilku programów: {', '.join(nazwy)}. Podaj pełną nazwę jednego z nich.")
    if len(te) > 1:  # kilka uruchomień tego samego programu: to, którego okno leży wyżej
        pidy = {x[0] for x in te}
        pid = next((o.pid for o in w.okna() if o.pid in pidy), te[0][0])
        return pid, nazwy[0]
    if te:
        return te[0][0], te[0][1]
    if (pid := mac.pid_aplikacji(nazwa)) is not None:  # inna nazwa procesu albo program bez ikony w Docku
        return pid, nazwa
    raise BladPamieci(
        f"program „{nazwa}” nie jest uruchomiony. Uruchom go przez ekran_otworz_program (otworzy się w tle). Teraz "
        f"działają: {', '.join(sorted({x[1] for x in lista})) or 'żadne'}."
    )


def program(p: Praca, mac: Any, w: Any, a: dict) -> tuple[int, str]:
    """Program wskazany w wywołaniu, a bez niego ten, w którym Kamil ostatnio pracował, potem ten z przodu."""
    s = stan(p)
    if nazwa := nazwa_programu(a.get("aplikacja")):
        pid, nazwa = znajdz_program(mac, w, nazwa)
        if pid != s.pid:
            s.ustaw(pid, nazwa)
        return pid, nazwa
    if s.pid is not None and any(x[0] == s.pid for x in w.uruchomione()):
        return s.pid, s.program
    pid, nazwa = w.z_przodu()
    s.ustaw(pid, nazwa)
    return pid, nazwa


def opis_okna(o: Any) -> str:
    return f"„{o.tytul or 'bez tytułu'}” ({o.program}" + (f", okno {o.id})" if o.id else ")")


def okno(lista: list, wskazane: Any) -> Any:  # noqa: ANN401
    """Okno po numerze ze spisu albo po tytule."""
    szukane = str(wskazane).strip()
    if szukane.isdigit() and (po_numerze := [o for o in lista if o.id == int(szukane)]):
        return po_numerze[0]
    maly = szukane.casefold()
    te = [o for o in lista if o.tytul.casefold() == maly] or [o for o in lista if maly and maly in o.tytul.casefold()]
    if len(te) == 1:
        return te[0]
    if te:
        raise BladPamieci(
            f"„{szukane}” pasuje do kilku okien: {'; '.join(opis_okna(o) for o in te[:MAX_PODPOWIEDZI])}. Podaj w okno "
            "sam numer okna."
        )
    raise BladPamieci(
        f"nie ma okna „{szukane}”. Otwarte: "
        f"{'; '.join(opis_okna(o) for o in lista[:MAX_PODPOWIEDZI]) or 'żadne'}. Pełny spis: ekran_okna."
    )


def wybrane_okno(p: Praca, mac: Any, w: Any, a: dict) -> Any:  # noqa: ANN401
    """Okno z wywołania (`okno`, `aplikacja`) albo ostatnie, z którym Kamil pracował; None: program nie ma okna."""
    s = stan(p)
    if a.get("okno") not in (None, ""):
        pid = program(p, mac, w, a)[0] if a.get("aplikacja") else None
        o = okno(w.okna(pid), a["okno"])
        s.ustaw(o.pid, o.program, o)
        return o
    pid, _ = program(p, mac, w, a)
    lista = w.okna(pid)
    if s.okno is not None and s.okno.pid == pid:
        for o in lista:
            if o.el == s.okno.el or (o.id and o.id == s.okno.id):
                return o
        s.okno = None  # tamto okno już zamknięto
    return next((o for o in lista if o.z_przodu), next((o for o in lista if o.widoczne), lista[0] if lista else None))


# --- element -----------------------------------------------------------------------------------------------------------
def _gola(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip(_NA_KONCU).casefold()


def _obok(podpis: Any, wezly: list) -> Any:  # noqa: ANN401
    """Pole bez własnej nazwy po prawej od podpisu albo tuż pod nim."""
    if podpis.ramka is None:
        return None
    x, y, sz, wy = podpis.ramka
    najblizsze = None
    for w in wezly:
        if w.rola not in POLA or w.nazwa or w.ramka is None:
            continue
        px, py, _, pwy = w.ramka
        if abs((py + pwy / 2) - (y + wy / 2)) <= max(wy, 12) and 0 <= px - (x + sz) <= 250:
            odl = px - (x + sz)
        elif 0 <= py - (y + wy) <= 40 and abs(px - x) <= 60:
            odl = 300 + py - (y + wy)
        else:
            continue
        if najblizsze is None or odl < najblizsze[0]:
            najblizsze = (odl, w)
    return najblizsze[1] if najblizsze else None


def _kolejnosc(w: Any) -> int:
    return 0 if w.rola in NACISKANE or w.rola in POLA else 2 if w.rola in ("StaticText", "Window", "Group") else 1


def znajdz_element(wezly: list, nazwa: str, ktory: int | None = None) -> Any:  # noqa: ANN401
    """Element o tej nazwie w oknie. Przycisk i pole mają pierwszeństwo przed samym napisem."""
    szukana = _gola(nazwa)
    if not szukana:
        raise BladPamieci("podaj nazwę elementu widoczną w oknie")
    for pasuje in (lambda t: t == szukana, lambda t: szukana in t):
        te = [w for w in wezly if pasuje(_gola(w.nazwa)) or (w.rola == "StaticText" and pasuje(_gola(w.wartosc)))]
        if te:
            break
    else:
        widac = list(dict.fromkeys(w.nazwa for w in wezly if w.nazwa and _kolejnosc(w) == 0))[:MAX_PODPOWIEDZI]
        raise BladPamieci(
            f"w oknie nie ma elementu „{nazwa}”. Widać m.in.: {', '.join(widac) or 'nic z nazwą'}. Całe okno pokaże "
            "ekran_drzewo, a wykres albo obrazek ekran_zrzut."
        )
    naj = min(_kolejnosc(w) for w in te)
    te = [w for w in te if _kolejnosc(w) == naj]
    if naj == 2:  # sam podpis: chodzi o pole obok niego
        pola = [f for w in te if (f := _obok(w, wezly)) is not None]
        te = pola or te
    if ktory is not None:
        if not 1 <= ktory <= len(te):
            raise BladPamieci(f"„{nazwa}” jest w oknie {len(te)} razy, a ktory={ktory}")
        return te[ktory - 1]
    if len(te) > 1:
        opis = "; ".join(f"ktory={i}: {w.linia().strip()}" for i, w in enumerate(te[:MAX_PODPOWIEDZI], start=1))
        raise BladPamieci(f"„{nazwa}” jest w oknie kilka razy. Dodaj ktory: {opis}")
    return te[0]


# --- menu --------------------------------------------------------------------------------------------------------------
_W_SCIEZCE = re.compile(r"\s*(?:>|›|→)\s*")


def czesci_menu(tekst: str) -> list[str]:
    """„Plik > Eksportuj > PDF” na części; zwykła nazwa przycisku to jedna część."""
    return [c.strip() for c in _W_SCIEZCE.split(tekst or "") if c.strip()]


def ostatnia_z_menu(tekst: str) -> str:
    c = czesci_menu(tekst)
    return c[-1] if len(c) > 1 else tekst


def sciezka_menu(pozycja: Any) -> str:
    return " > ".join(pozycja.sciezka)


def znajdz_w_menu(w: Any, pid: int, sciezka: str) -> Any:  # noqa: ANN401
    """Pozycja menu po ścieżce („Plik > Eksportuj jako > PDF”) albo po samej nazwie, gdy jest tylko jedna."""
    czesci = [_gola(c) for c in czesci_menu(sciezka)]
    if not czesci:
        raise BladPamieci("podaj ścieżkę w menu, np. „Plik > Drukuj”")
    wszystkie = w.menu(pid)
    te = [x for x in wszystkie if [_gola(c) for c in x.sciezka][-len(czesci) :] == czesci]
    if len(te) == 1:
        return te[0]
    if te:
        raise BladPamieci(
            f"„{sciezka}” jest w menu kilka razy: {'; '.join(sciezka_menu(x) for x in te[:MAX_PODPOWIEDZI])}. Podaj całą "
            "ścieżkę."
        )
    podobne = [x for x in wszystkie if czesci[-1] in _gola(x.sciezka[-1])] or [
        x for x in wszystkie if _gola(x.sciezka[0]) == czesci[0]
    ]
    raise BladPamieci(
        f"w menu programu nie ma „{sciezka}”. "
        + (f"Podobne: {'; '.join(sciezka_menu(x) for x in podobne[:MAX_PODPOWIEDZI])}. " if podobne else "")
        + "Całe menu pokaże ekran_menu bez sciezka."
    )
