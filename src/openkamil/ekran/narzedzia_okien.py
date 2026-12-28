"""Okna, menu, przeciąganie, kilka kroków naraz i nagranie ekranu (rejestr: narzedzia.py).

Są w katalogu, więc zwykła rozmowa ich nie widzi. Zgody, człowiek przy komputerze i praca w tle działają tak samo jak w
narzedzia_ekranu.py: kroki idą przez te same narzędzia, a ostateczny krok (zapis, wysłanie, zakup, usunięcie) zostaje
przy ekran_zatwierdz_*.
"""

from __future__ import annotations

import re
import time
import weakref
from collections import Counter
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from openkamil.ekran import cel, reka, tlo
from openkamil.ekran import nagranie_filmu as nf
from openkamil.ekran import narzedzia_ekranu as ne
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

MAX_OKIEN = 80


def _system() -> tuple[Any, Any]:
    """(moduł ekranu, moduł okien)."""
    ne._wymagaj(ne.zm.DOSTEPNOSC)  # noqa: SLF001
    mac = ne._mac()  # noqa: SLF001
    if (w := cel.system(mac)) is None:
        raise BladPamieci(
            "na tym systemie Kamil nie układa jeszcze okien i nie nagrywa ekranu. Dalej działają: ekran_drzewo, "
            "ekran_kliknij, ekran_wpisz, ekran_klawisz i ekran_zrzut na oknie z przodu, a program na przód wyciągnie "
            "ekran_otworz_program"
        )
    return mac, w


def _calkowite(ramka: Any) -> str:
    x, y, sz, wy = (round(v) for v in ramka)
    return f"{sz}×{wy} w ({x},{y})"


# --- spis --------------------------------------------------------------------------------------------------------------
def _stan(o: Any) -> str:
    if o.zwiniete:
        return "zwinięte"
    if o.ukryte:
        return "program ukryty"
    if not o.widoczne:
        return "na innym pulpicie"
    return "z przodu, tu pisze człowiek" if o.z_przodu else ""


def _linia(o: Any, kilka: bool) -> str:
    czesci = [_calkowite(o.ramka), f"ekran {o.ekran}" if kilka else "", _stan(o)]
    nr = f"[{o.id}] " if o.id else ""
    return f"- {nr}{o.program}: „{o.tytul or 'bez tytułu'}”, " + ", ".join(c for c in czesci if c)


def _okna(p: Praca, a: dict) -> str:
    mac, w = _system()
    ekrany = w.ekrany()
    pid = cel.znajdz_program(mac, w, nazwa)[0] if (nazwa := cel.nazwa_programu(a.get("aplikacja"))) else None
    wszystkie = w.okna(pid)
    szukaj = str(a.get("szukaj") or "").strip().casefold()
    lista = [o for o in wszystkie if szukaj in f"{o.program} {o.tytul}".casefold()]
    linie = [
        "Ekrany: "
        + "; ".join(
            f"{e.nr}{' (główny)' if e.glowny else ''}{f' „{e.nazwa}”' if e.nazwa else ''} {_calkowite(e.ramka)}"
            for e in ekrany
        )
    ]
    if lista:
        linie += [f"Okna od wierzchu ({len(lista)}):", *(_linia(o, len(ekrany) > 1) for o in lista[:MAX_OKIEN])]
        if len(lista) > MAX_OKIEN:
            linie.append(f"…i {len(lista) - MAX_OKIEN} dalszych; zawęź przez szukaj albo aplikacja.")
    elif szukaj and wszystkie:
        linie.append(f"Żadne okno nie pasuje do „{a['szukaj']}”. Bez szukaj zobaczysz wszystkie ({len(wszystkie)}).")
    else:
        linie.append("Nie ma otwartych okien.")
    bez_okien = sorted({x[1] for x in w.uruchomione()} - {o.program for o in wszystkie}) if pid is None else []
    if bez_okien and not szukaj:
        linie.append(f"Uruchomione bez okna: {', '.join(bez_okien)}.")
    return "\n".join(linie)


# --- jedno okno --------------------------------------------------------------------------------------------------------
UKLADY = {
    "caly": (0, 0, 1, 1),
    "lewa": (0, 0, 0.5, 1),
    "prawa": (0.5, 0, 0.5, 1),
    "gora": (0, 0, 1, 0.5),
    "dol": (0, 0.5, 1, 0.5),
    "srodek": (0.15, 0.1, 0.7, 0.8),
}
STANY = {"zwin": "zwinięte", "przywroc": "przywrócone", "na_przod": "z przodu"}


def _nowa_ramka(w: Any, o: Any, a: dict) -> tuple[float, float, float, float]:
    ekrany = w.ekrany()
    nr = int(a.get("ekran") or o.ekran)
    if (e := next((x for x in ekrany if x.nr == nr), None)) is None:
        raise BladPamieci(f"nie ma ekranu {nr}; są: {', '.join(str(x.nr) for x in ekrany)}")
    ex, ey, esz, ewy = e.wolne or e.ramka
    if uklad := a.get("uklad"):
        dx, dy, ds, dw = UKLADY[uklad]
        return ex + dx * esz, ey + dy * ewy, ds * esz, dw * ewy
    x, y, sz, wy = o.ramka
    sz, wy = float(a.get("szer") or sz), float(a.get("wys") or wy)
    if a.get("ekran") is not None and nr != o.ekran and a.get("x") is None and a.get("y") is None:
        x, y = ex + max((esz - sz) / 2, 0), ey + max((ewy - wy) / 2, 0)
    x, y = float(a["x"]) if a.get("x") is not None else x, float(a["y"]) if a.get("y") is not None else y
    if sz < 80 or wy < 60:
        raise BladPamieci("okno musi mieć co najmniej 80×60 punktów")
    # Pasek tytułu zostaje w zasięgu człowieka: okna poza ekranem nie da się potem złapać myszą.
    if not any(
        ex - sz + 80 <= x <= ex + esz - 80 and ey <= y <= ey + ewy - 30
        for ex, ey, esz, ewy in (k.wolne or k.ramka for k in ekrany)
    ):
        raise BladPamieci(
            "w tym miejscu okna nie byłoby widać. Wolne miejsce: "
            + "; ".join(f"ekran {k.nr}: {_calkowite(k.wolne or k.ramka)}" for k in ekrany)
        )
    return x, y, sz, wy


def _okno(p: Praca, a: dict) -> str:
    mac, w = _system()
    o = cel.wybrane_okno(p, mac, w, a)
    if o is None:
        raise BladPamieci(
            f"program {cel.stan(p).program} nie ma teraz okna. Otwórz je przez ekran_menu albo ekran_otworz_program."
        )
    akcja, opis = a.get("akcja") or "", cel.opis_okna(o)
    if not akcja and not any(a.get(k) is not None for k in ("uklad", "ekran", "x", "y", "szer", "wys")):
        raise BladPamieci("podaj uklad, ekran, x i y, szer i wys albo akcja")
    czynnosci = []
    if akcja == "zwin":
        w.stan_okna(o, "zwin")
        return f"Okno {opis} zwinięte. Wróci przez akcja=przywroc."
    dawny = w.z_przodu()
    if akcja:
        w.stan_okna(o, akcja)
        time.sleep(0.3)
        czynnosci.append(STANY[akcja])
        if akcja == "na_przod" and (s := cel.stan(p)).trzymane:
            s.zostaw = True
        o = w.odswiez(o)
    if any(a.get(k) is not None for k in ("uklad", "ekran", "x", "y", "szer", "wys")):
        if o.zwiniete or o.ukryte:
            raise BladPamieci(f"okno {opis} jest {_stan(o)}; dodaj akcja=przywroc, żeby je ułożyć")
        chce = _nowa_ramka(w, o, a)
        cel.slad(p, "układanie okna")
        o = w.ustaw_ramke(o, chce)
        czynnosci.append(_calkowite(o.ramka))
        if any(abs(x - y) > 3 for x, y in zip(o.ramka, chce, strict=True)):
            czynnosci.append(f"program nie pozwolił na dokładnie {_calkowite(chce)}")
    s = cel.stan(p)
    if s.okno is not None and s.okno.el == o.el:
        s.okno = o
    zaslonilo = tlo.po_wysunieciu(w, dawny) if akcja == "na_przod" else ""
    return f"Okno {opis}: {', '.join(czynnosci)}.{zaslonilo}"


# --- menu i przeciąganie ----------------------------------------------------------------------------------------------
def _menu(p: Praca, a: dict) -> str:
    mac, w = _system()
    return reka.menu(p, mac, w, a)


def _przeciagnij(p: Praca, a: dict) -> str:
    mac, w = _system()
    return reka.przeciagnij(p, mac, w, a)


# --- kilka kroków ------------------------------------------------------------------------------------------------------
KROKI = {
    "kliknij": "ekran_kliknij",
    "wpisz": "ekran_wpisz",
    "klawisz": "ekran_klawisz",
    "menu": "ekran_menu",
    "przeciagnij": "ekran_przeciagnij",
    "okno": "ekran_okno",
    "otworz_program": "ekran_otworz_program",
    "otworz": "ekran_otworz",
    "wybierz_plik": "ekran_wybierz_plik",
}
CZEKAJ = "czekaj"
MAX_KROKOW = 25
MAX_CALOSC_S = 120.0
NA_SKUTEK_S, MAX_CZEKAJ_S = 8.0, 40.0
MAX_ZMIAN = 40
_NUMER = re.compile(r"^\s*\[\d+\]\s*")


def _opis_kroku(k: dict) -> str:
    co = k.get("element") or k.get("sciezka") or k.get("skrot") or k.get("nazwa") or k.get("plik") or k.get("okno")
    return f"{k.get('co')}{f' „{co}”' if co else ''}"


def _drzewo(p: Praca, mac: Any, w: Any) -> list[str]:
    """Okno, w którym Kamil teraz pracuje, i to, które program sam otworzył (pytanie, arkusz). Numerów z ekran_drzewo nie
    ruszamy."""
    s = cel.stan(p)
    pid = s.pid if s.pid is not None else w.z_przodu()[0]
    linie = tlo.odcisk(mac, pid)
    if s.okno is not None and s.okno.pid == pid:
        linie = list(dict.fromkeys(linie + tlo.odcisk(mac, pid, s.okno)))
    return [_NUMER.sub("", x).strip() for x in linie]


def _jest(p: Praca, mac: Any, w: Any, tekst: str) -> bool:
    s, szukane = cel.stan(p), tekst.casefold()
    pid = s.pid if s.pid is not None else w.z_przodu()[0]
    okna: list = [None] + ([s.okno] if s.okno is not None and s.okno.pid == pid else [])
    for o in okna:
        t, _ = mac.drzewo(pid, maks=ne.MAX_WEZLOW_SZUKAJ, okno=o.el if o is not None else None)
        if szukane in t.casefold():
            return True
    return any(szukane in o.tytul.casefold() for o in w.okna(pid))


def _doczekaj(p: Praca, mac: Any, w: Any, k: dict, sekundy: float) -> str | None:
    """None: skutek jest. Inaczej: czego zabrakło."""
    koniec = time.monotonic() + sekundy
    while True:
        brak = None
        try:
            if (t := k.get("oczekuj")) and not _jest(p, mac, w, t):
                brak = f"w oknie nie pojawiło się „{t}”"
            elif (t := k.get("zniknie")) and _jest(p, mac, w, t):
                brak = f"z okna nie zniknęło „{t}”"
        except RuntimeError as e:  # program właśnie przebudowuje okno
            brak = str(e)
        if brak is None or time.monotonic() >= koniec:
            return brak
        time.sleep(0.4)


def _zmiany(przed: list[str], po: list[str]) -> str:
    a, b = Counter(przed), Counter(po)
    ubylo, przybylo = list((a - b).elements()), list((b - a).elements())
    if not ubylo and not przybylo:
        return "Okno wygląda tak samo jak przed pierwszym krokiem."
    linie = [f"+ {x}" for x in przybylo] + [f"- {x}" for x in ubylo]
    reszta = f"\n…i {len(linie) - MAX_ZMIAN} dalszych zmian" if len(linie) > MAX_ZMIAN else ""
    return "Zmiany w oknie (+ przybyło, - ubyło):\n" + "\n".join(linie[:MAX_ZMIAN]) + reszta


def _sprawdz_kroki(a: dict) -> list[dict]:
    kroki = a["kroki"]
    if not kroki or len(kroki) > MAX_KROKOW:
        raise BladPamieci(f"podaj od 1 do {MAX_KROKOW} kroków")
    for i, k in enumerate(kroki, start=1):
        if not isinstance(k, dict) or k.get("co") not in (*KROKI, CZEKAJ):
            raise BladPamieci(
                f"krok {i}: co to jedno z: {', '.join((*KROKI, CZEKAJ))}. Zapis, wysłanie, zakup i usunięcie idą osobno "
                "przez ekran_zatwierdz_i_zapisz albo ekran_zatwierdz_krok, po tych krokach."
            )
    return kroki


def _wykonaj(p: Praca, k: dict) -> tuple[str, bool]:
    """(wynik, wykonano). Krok idzie tą samą drogą, co osobne wywołanie: argumenty, zgody i dopiski człowieka."""
    from openkamil import narzedzia as nn

    nazwa = KROKI[k["co"]]
    n = nn._po_nazwie(nazwa, p=p)  # noqa: SLF001
    if n is None:
        raise BladPamieci(f"narzędzie {nazwa} nie działa w tym zleceniu")
    arg = {x: v for x, v in k.items() if x not in ("co", "oczekuj", "zniknie", "sekundy")}
    if k["co"] in ("otworz_program", "otworz") and ne.na_wierzch(arg):
        cel.stan(p).zostaw = True
    ile = len(p.uzyte)
    p.uzyte.append(nazwa)
    try:
        wynik = nn._uruchom(p, n, arg)  # noqa: SLF001
    except BladPamieci:
        del p.uzyte[ile:]
        raise
    return str(wynik), len(p.uzyte) > ile


def _kroki(p: Praca, a: dict) -> str:
    mac, w = _system()
    kroki = _sprawdz_kroki(a)
    koniec = time.monotonic() + MAX_CALOSC_S
    if a.get("okno") or a.get("aplikacja"):
        cel.wybrane_okno(p, mac, w, a)
        if not a.get("okno"):
            cel.stan(p).okno = None
    zrobione: list[str] = []
    stop = ""
    with tlo.razem(p, w):
        poczatek = teraz = _drzewo(p, mac, w)
        for i, k in enumerate(kroki, start=1):
            if time.monotonic() >= koniec:
                stop = f"minęły {MAX_CALOSC_S / 60:.0f} minuty; dokończ następnym wywołaniem"
                break
            try:
                if k["co"] == CZEKAJ:
                    ile = min(max(float(k.get("sekundy") or (MAX_CZEKAJ_S if _warunek(k) else 1)), 0.2), MAX_CZEKAJ_S)
                    if not _warunek(k):
                        time.sleep(ile)
                    wynik, wykonano = "gotowe", True
                else:
                    ile = NA_SKUTEK_S
                    wynik, wykonano = _wykonaj(p, k)
            except BladPamieci as e:
                stop = e.dla_modelu or str(e)
                break
            if not wykonano:
                stop = wynik
                break
            if brak := _doczekaj(p, mac, w, k, ile) if _warunek(k) else None:
                zrobione.append(f"{i}. {_opis_kroku(k)}: wykonane, ale {brak}")
                stop = f"po kroku {i} {brak}. Sprawdź okno, zanim powtórzysz ten krok"
                break
            przed, teraz = teraz, _drzewo(p, mac, w)
            # klawisz sam mówi, czy coś się stało (np. przesunął kursor, czego nie widać w odczycie okna)
            bez_zmian = teraz == przed and k["co"] not in (CZEKAJ, "klawisz") and not _warunek(k)
            zrobione.append(f"{i}. {_opis_kroku(k)}: {_krotko(wynik)}{' (bez widocznej zmiany)' if bez_zmian else ''}")
        teraz = _drzewo(p, mac, w)
    if stop and not zrobione:
        raise BladPamieci(f"krok 1 ({_opis_kroku(kroki[0])}): {stop}")
    if not stop:
        return f"Wykonane wszystkie kroki ({len(kroki)}):\n" + "\n".join(zrobione) + "\n" + _zmiany(poczatek, teraz)
    dalej = [f"{i}. {_opis_kroku(k)}" for i, k in enumerate(kroki, start=1) if i > len(zrobione)]
    return (
        f"ZATRZYMANE. Wykonane {len(zrobione)} z {len(kroki)}:\n"
        + "\n".join(zrobione)
        + f"\nPowód: {stop}\n"
        + (f"Niewykonane: {'; '.join(dalej)}\n" if dalej else "")
        + _zmiany(poczatek, teraz)
        + "\nZacznij od miejsca, w którym stanęło; zrobionych kroków nie powtarzaj."
    )


def _warunek(k: dict) -> bool:
    return bool(k.get("oczekuj") or k.get("zniknie"))


def _krotko(t: str) -> str:
    """Pierwsze zdanie wyniku: rady o sprawdzaniu są zbędne, bo skutek sprawdza to narzędzie."""
    t = t.splitlines()[0] if t else ""
    return t.split(tlo.W_TLE)[0].removesuffix(f". {reka.SPRAWDZ}.")[:200] + (" (w tle)" if tlo.W_TLE in t else "")


# --- nagranie ----------------------------------------------------------------------------------------------------------
START, STOP, PORZUC = "start", "stop", "porzuc"


def _nagraj(p: Praca, a: dict) -> Any:  # noqa: ANN401
    s = cel.stan(p)
    if a["akcja"] == START:
        return _zacznij(p, s, a)
    if (n := s.nagranie) is None:
        raise BladPamieci("teraz nic się nie nagrywa. Zacznij od akcja=start.")
    s.nagranie = None
    if a["akcja"] == PORZUC:
        n.posprzataj()
        return "Nagranie skasowane, filmu nie ma."
    from openkamil import narzedzia as nn

    film, opis = nf.zapisz(n, p.katalog_wynikow(), _nazwa(a.get("nazwa")))
    nn._oddaj(p, film)  # noqa: SLF001
    obraz, dlugosc = nf.podglad(film)
    return (
        f"Film gotowy: {film.name}, {dlugosc:.0f} s, {opis['szer']}×{opis['wys']}, "
        f"{film.stat().st_size / 1_000_000:.1f} MB, bez dźwięku. Na obrazie kilka klatek z pliku: sprawdź, czy widać to, "
        f"o co chodziło. {n.uwaga + ' ' if n.uwaga else ''}Spis kroków z czasem i miejscem leży obok w "
        f"{film.with_suffix('.kroki.json').name}, na potrzeby montażu. Film jest u Ciebie i sam nie wyjdzie: człowiekowi podasz go przez "
        "plik_wyslij.",
        obraz,
    )


def _nazwa(t: Any) -> str:
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f\s]+', " ", str(t or ""))
    return t.strip(" .").removesuffix(".mp4")[:80].strip(" .") or "Nagranie"


def _zacznij(p: Praca, s: cel.Stan, a: dict) -> str:
    if s.nagranie is not None:
        raise BladPamieci("jedno nagranie już trwa. Zakończ je przez akcja=stop albo skasuj przez akcja=porzuc.")
    if ne._brakuje(ne.zm.NAGRYWANIE):  # noqa: SLF001
        raise BladPamieci(ne.brak_zgody(ne.zm.NAGRYWANIE))
    mac, w = _system()
    if a.get("okno") or a.get("aplikacja"):
        if (o := cel.wybrane_okno(p, mac, w, a)) is None:
            raise BladPamieci(f"program {s.program} nie ma teraz okna do nagrania")
        zrodlo = nf.okna(w, w.odswiez(o))
    else:
        ekrany, nr = w.ekrany(), int(a.get("ekran") or 1)
        if (e := next((x for x in ekrany if x.nr == nr), None)) is None:
            raise BladPamieci(f"nie ma ekranu {nr}; są: {', '.join(str(x.nr) for x in ekrany)}")
        zrodlo = nf.ekranu(w, e)
    minuty = min(max(float(a.get("minuty") or 5), 0.1), nf.MAX_FILM_S / 60)
    n = nf.Nagranie(zrodlo, przerwy=a.get("przerwy") is True, max_s=minuty * 60)
    s.nagranie = n
    weakref.finalize(p, n.posprzataj)  # zlecenie skończyło się bez stop: nagranie nie zostaje na dysku
    return (
        f"Nagrywam {zrodlo.opis} ({n.szer}×{n.wys}). Rób teraz to, co ma być w filmie, najlepiej przez ekran_kroki, i "
        f"skończ przez akcja=stop. {'' if n.przerwy else 'Dłuższe przerwy bez zmian skracają się same. '}Limit "
        f"{minuty:g} min."
    )


# --- rejestr -----------------------------------------------------------------------------------------------------------
def _schemat_krokow() -> dict:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "co": {"type": "string", "enum": [*KROKI, CZEKAJ]},
                "oczekuj": {"type": "string", "description": "tekst, który ma się po tym kroku pokazać w oknie"},
                "zniknie": {"type": "string", "description": "tekst, który ma po tym kroku zniknąć z okna"},
                "sekundy": {"type": "number", "description": f"tylko czekaj: najwyżej tyle, do {MAX_CZEKAJ_S:.0f}"},
            },
            "required": ["co"],
            "additionalProperties": True,
        },
    }


def _wpisy() -> Iterator[Narzedzie]:
    from openkamil.narzedzia import Narzedzie

    na_ekranie = "Działa na komputerze właściciela."
    wspolne: dict[str, Any] = {"w_katalogu": True, "wlaczone": ne.wlaczone, "dla": ne.wlasciciela}
    yield Narzedzie(
        "ekran_okna",
        "Spis ekranów i otwartych okien wszystkich programów, także zwiniętych: tytuł, numer, położenie, które jest z "
        f"przodu. Numer albo tytuł podasz potem w okno pozostałych narzędzi ekran_*. {na_ekranie}",
        {
            "aplikacja": ("string", False, "tylko okna tego programu"),
            "szukaj": ("string", False, "tylko okna z tym słowem w tytule albo nazwie programu"),
        },
        ne._co_dalej(_okna),  # noqa: SLF001
        czyta=True,
        **wspolne,
    )
    yield Narzedzie(
        "ekran_okno",
        "Ułóż okno: przesuń, zmień rozmiar, daj na połowę ekranu albo na drugi ekran, zwiń, przywróć, wyciągnij na przód. "
        f"Działa w tle: człowiek dalej pisze w swoim oknie. {na_ekranie}",
        {
            **reka.GDZIE,
            "uklad": (
                {"type": "string", "enum": list(UKLADY)},
                False,
                "gotowe miejsce na ekranie, np. dwa okna obok siebie: jedno lewa, drugie prawa",
            ),
            "ekran": ("integer", False, "numer ekranu z ekran_okna; brak: ten, na którym okno jest"),
            "x": ("integer", False, "lewy brzeg okna w punktach ekranu"),
            "y": ("integer", False, "górny brzeg okna"),
            "szer": ("integer", False, "szerokość okna"),
            "wys": ("integer", False, "wysokość okna"),
            "akcja": (
                {"type": "string", "enum": list(STANY)},
                False,
                "na_przod od razu zasłania to, co człowiek robi, więc tylko gdy chce to okno zobaczyć",
            ),
        },
        ne._co_dalej(_okno),  # noqa: SLF001
        "Kilka okien ułożysz jednym ekran_kroki. Okna nie zamyka: to ekran_zatwierdz_krok.",
        powtarzalne=True,
        **wspolne,
    )
    yield Narzedzie(
        "ekran_menu",
        "Menu programu bez rozwijania go na ekranie. Bez sciezka oddaje spis pozycji ze skrótami i tym, co jest teraz "
        f"czynne albo włączone; ze sciezka wybiera pozycję. {na_ekranie}",
        {
            "sciezka": ("string", False, "np. „Widok > Powiększ”; sama nazwa pozycji wystarczy, gdy jest jedna"),
            "szukaj": ("string", False, "spis tylko z tym słowem"),
            **reka.GDZIE,
            **tlo.NA_WIERZCHU,
        },
        ne._co_dalej(_menu),  # noqa: SLF001
        powtarzalne=True,
        **wspolne,
    )
    yield Narzedzie(
        "ekran_przeciagnij",
        "Przeciągnij myszą element albo punkt w inne miejsce, także do innego okna: plik do programu, karta na tablicy, "
        "suwak, zaznaczenie, brzeg obrazka. Potrzebuje prawdziwej myszy, więc bierze ekran, gdy człowiek na chwilę "
        f"przestanie go używać. {na_ekranie}",
        {
            "element": ("string", False, "co przeciągnąć: nazwa widoczna w oknie"),
            "ktory": ("integer", False, "który z kolei, gdy ta nazwa jest w oknie kilka razy"),
            "nr": ("integer", False, "albo numer z ostatniego ekran_drzewo"),
            "x": ("integer", False, "albo punkt"),
            "y": ("integer", False, ""),
            "do_element": ("string", False, "gdzie puścić: nazwa widoczna w tym samym oknie"),
            "do_ktory": ("integer", False, "który z kolei"),
            "do_nr": ("integer", False, "albo numer z ostatniego ekran_drzewo"),
            "do_x": ("integer", False, "albo punkt, także w oknie innego programu"),
            "do_y": ("integer", False, ""),
            **reka.GDZIE,
            **tlo.NA_WIERZCHU,
        },
        ne._co_dalej(_przeciagnij),  # noqa: SLF001
        "Między dwoma programami najpierw ułóż okna obok siebie (ekran_okno). Same pliki przenosi szybciej dysk_zmien.",
        powtarzalne=True,
        **wspolne,
    )
    yield Narzedzie(
        "ekran_kroki",
        "Kilka kroków w programie jednym wywołaniem, np. wypełnienie formularza: szybciej niż pojedynczo i ekran wraca do "
        "człowieka raz. Staje na pierwszym błędzie albo braku oczekiwanego skutku i mówi, co jest zrobione, a co nie. Na "
        f"końcu oddaje zmiany w oknie. {na_ekranie}",
        {
            "kroki": (
                _schemat_krokow(),
                True,
                f"do {MAX_KROKOW} po kolei. co: "
                + ", ".join(f"{k} ({v})" for k, v in KROKI.items())
                + ", czekaj; reszta pól to argumenty tego narzędzia, np. {co: wpisz, element: Adres, tekst: Polna 1, "
                "oczekuj: Polna 1}. oczekuj albo zniknie daj tam, gdzie następny krok zależy od skutku",
            ),
            **reka.GDZIE,
        },
        ne._co_dalej(_kroki),  # noqa: SLF001
        "Zapis, wysłanie, zakup, druk i usunięcie zostają poza krokami: potem ekran_zatwierdz_i_zapisz albo "
        "ekran_zatwierdz_krok.",
        powtarzalne=True,
        **wspolne,
    )
    yield Narzedzie(
        "ekran_nagraj",
        "Nagraj film MP4 z okna programu (także zasłoniętego) albo z całego ekranu, np. instrukcję „jak to zrobić” albo "
        "dowód, co się dzieje. start zaczyna, potem robisz kroki, stop oddaje plik i podgląd klatek. Pola haseł są "
        f"zasłonięte. {na_ekranie}",
        {
            "akcja": ({"type": "string", "enum": [START, STOP, PORZUC]}, True, "porzuc kasuje nagranie"),
            "aplikacja": ("string", False, "start: okno tego programu; brak programu i okna: cały ekran"),
            "okno": ("string", False, "start: tytuł albo numer okna z ekran_okna"),
            "ekran": ("integer", False, "start: numer ekranu, gdy jest ich kilka"),
            "minuty": ("number", False, f"start: limit długości, domyślnie 5, do {nf.MAX_FILM_S / 60:.0f}"),
            "przerwy": ({"type": "boolean"}, False, "start: true zostawia długie chwile bez zmian w pełnej długości"),
            "nazwa": ("string", False, "stop: nazwa pliku, np. Jak dodać klienta"),
        },
        ne._co_dalej(_nagraj),  # noqa: SLF001
        "Wybieraj okno, nie cały ekran: na ekranie bywają prywatne rzeczy człowieka. Cały ekran tylko, gdy o niego prosi "
        "albo gdy w filmie mają być rozwinięte menu i kilka programów.",
        powtarzalne=True,
        **wspolne,
    )


def narzedzia() -> list[Narzedzie]:
    return list(_wpisy())
