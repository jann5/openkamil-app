"""Praca w tle: Kamil nie zabiera człowiekowi ekranu, klawiatury ani kursora, gdy program na to pozwala.

Kolejność jest zawsze ta sama:
  1. przycisk, pole i pozycja menu działają przez drzewo dostępności, bez zmiany programu z przodu;
  2. gdy się tak nie da, Kamil czeka, aż człowiek na chwilę zostawi mysz i klawiaturę, bierze ekran i go oddaje;
  3. gdy człowiek nie robi przerwy, dowiaduje się o tym raz, a Kamil robi w tym czasie resztę zadania.

Gdy przy komputerze nikogo nie ma, Kamil pracuje na wierzchu zwykłą myszą i klawiaturą: to działa w każdym programie.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from typing import TYPE_CHECKING, Any

from openkamil.ekran import cel
from openkamil.jezyk_okna import dwa, wersja
from openkamil.pamiec import BladPamieci

if TYPE_CHECKING:
    from openkamil.narzedzia import Praca

CHWILA_S = 5.0  # tyle bez myszy i klawiatury to przerwa, w której wolno wziąć ekran
NIEOBECNY_S = 300.0  # po tylu nikogo przy komputerze nie ma i ekranu nie trzeba oddawać
CZEKAJ_S = 40.0
CZEKAJ_PO_ZGODZIE_S = 20.0
GDY_WOLNY, TERAZ = "gdy_wolny", "teraz"
NA_WIERZCHU = {
    "na_wierzchu": (
        {"type": "string", "enum": [GDY_WOLNY, TERAZ]},
        False,
        "tylko gdy praca w tle nie zadziałała (w oknie nic się nie zmieniło): gdy_wolny bierze okno na wierzch, kiedy "
        "człowiek na chwilę zostawi mysz; teraz od razu, gdy człowiek się na to zgodził",
    )
}

_zamek = threading.Lock()
_kamil = 0.0  # koniec ostatniego ruchu Kamila; system liczy go tak samo jak ruch człowieka
_czlowiek = -1e9  # ostatni znany ruch człowieka


# --- kto przy komputerze -----------------------------------------------------------------------------------------------
def czlowiek_temu(w: Any) -> float:
    """Ile sekund temu człowiek dotknął myszy albo klawiatury. Własne ruchy Kamila się nie liczą."""
    global _czlowiek
    teraz = time.monotonic()
    ostatni = teraz - w.bez_ruchu_s()
    with _zamek:
        if ostatni > _kamil + 0.3:
            _czlowiek = max(_czlowiek, ostatni)
        return teraz - _czlowiek


@contextmanager
def wlasny_ruch(w: Any) -> Iterator[None]:
    """Każde użycie prawdziwej myszy i klawiatury przez Kamila."""
    global _kamil
    czlowiek_temu(w)
    try:
        yield
    finally:
        with _zamek:
            _kamil = time.monotonic()


def zwykla_droga(w: Any, pid: int) -> bool:
    """Można od razu użyć prawdziwej myszy i klawiatury: nikogo nie ma albo program i tak jest z przodu, a człowiek
    niczego nie dotyka."""
    if w.zablokowany():
        return False
    temu = czlowiek_temu(w)
    return temu >= NIEOBECNY_S or (temu >= CHWILA_S and w.z_przodu()[0] == pid)


# --- na wierzchu -------------------------------------------------------------------------------------------------------
def _powiedz(p: Praca | None, program: str) -> bool:
    """Jedno zdanie do człowieka, raz na zlecenie. False: tędy się nie da i musi to napisać Kamil."""
    if p is None or p.postep is None:
        return False
    tekst = str(
        wersja(
            dwa(
                "Potrzebuję na chwilę okna programu {}. Wezmę je, gdy na kilka sekund zostawisz mysz i klawiaturę, a potem "
                "oddam Ci ekran. Nie chcesz czekać? Napisz „teraz”.",
                program,
            ),
            p.en,
        )
    )
    if tekst not in p.postepy:
        p.postep(tekst)
        p.postepy.append(tekst)
    return True


def _czekaj_na_przerwe(p: Praca | None, w: Any, program: str, *, po_zgodzie: bool) -> None:
    s = cel.stan(p)
    koniec = time.monotonic() + (CZEKAJ_PO_ZGODZIE_S if po_zgodzie else CZEKAJ_S)
    while czlowiek_temu(w) < CHWILA_S:
        if not po_zgodzie and not s.powiedziane and _powiedz(p, program):
            s.powiedziane = True
        if time.monotonic() >= koniec:
            if po_zgodzie:  # człowiek przed chwilą kliknął „Zatwierdź”, więc na to czeka
                return
            wie, s.powiedziane = s.powiedziane, True
            raise BladPamieci(
                f"człowiek pracuje teraz przy komputerze (z przodu: {w.z_przodu()[1]}), a ten krok wymaga okna programu "
                f"{program} na wierzchu. Nie zabrałem mu ekranu i nic nie zrobiłem. "
                + (
                    "On już o tym wie, nie pisz drugi raz. "
                    if wie
                    else "Napisz mu raz, że potrzebujesz tego okna na chwilę i że może odpisać „teraz”. "
                )
                + "Zrób tymczasem resztę zadania i wróć do tego kroku. Gdy człowiek się zgodzi, powtórz go z "
                "na_wierzchu=teraz."
            )
        time.sleep(0.5)


def po_wysunieciu(w: Any, dawny: tuple[int, str] | None) -> str:
    """Dopisek do wyniku, gdy okno wyszło przed to, co człowiek miał przed sobą: ma się o tym dowiedzieć od Kamila."""
    if w is None or dawny is None or w.z_przodu()[0] == dawny[0] or czlowiek_temu(w) >= NIEOBECNY_S:
        return ""
    return (
        f" To zasłoniło człowiekowi okno programu {dawny[1]}. Napisz mu w odpowiedzi jednym zdaniem, co wysunąłeś na "
        "wierzch i po co."
    )


def wymagaj_ekranu(w: Any, program: str) -> None:
    if w.zablokowany():
        raise BladPamieci(
            f"ekran komputera jest zablokowany, więc okna programu {program} nie da się wziąć na wierzch. Bez tego "
            "działają: ekran_drzewo, ekran_menu oraz przyciski i pola klikane w tle. Resztę zrób, gdy człowiek "
            "odblokuje komputer, i napisz mu o tym raz."
        )


@contextmanager
def na_wierzchu(
    p: Praca | None, w: Any, pid: int, program: str, tryb: str = "", *, okno: Any = None, po_zgodzie: bool = False
) -> Iterator[None]:
    """Program na wierzchu na czas prawdziwej myszy i klawiatury. Potem wraca to, co człowiek miał przed sobą."""
    if w is None:
        yield
        return
    wymagaj_ekranu(w, program)
    if tryb != TERAZ:
        _czekaj_na_przerwe(p, w, program, po_zgodzie=po_zgodzie)
    s = cel.stan(p)
    dawny, dawny_kursor = w.z_przodu()[0], w.kursor()
    obecny = czlowiek_temu(w) < NIEOBECNY_S
    if okno is not None and not any(o.z_przodu and o.el == okno.el for o in w.okna(pid)):
        w.stan_okna(okno, "na_przod")
    if w.z_przodu()[0] != pid and not w.na_przod(pid):
        raise BladPamieci(
            f"program {program} nie wyszedł na wierzch, więc nic nie zrobiłem. Sprawdź w ekran_okna, czy ma okno (może "
            "być zwinięte albo na innym pulpicie), i użyj ekran_okno z akcja=przywroc."
        )
    if dawny != pid:
        time.sleep(0.3)
    start = time.monotonic()
    try:
        with wlasny_ruch(w):
            yield
    finally:
        ruszyl = czlowiek_temu(w) < time.monotonic() - start - 0.3
        if obecny and dawny != pid and not s.trzymane and not ruszyl and w.z_przodu()[0] == pid:
            with suppress(Exception):  # program, który człowiek miał z przodu, mógł się właśnie zamknąć
                w.na_przod(dawny)
        if obecny and not s.trzymane and not ruszyl:
            w.ustaw_kursor(*dawny_kursor)


@contextmanager
def razem(p: Praca, w: Any) -> Iterator[None]:
    """Kilka kroków z rzędu: ekran wraca do człowieka raz, po ostatnim, żeby rozwinięte listy się nie zamykały."""
    s = cel.stan(p)
    if w is None:
        yield
        return
    dawny, kursor, obecny = w.z_przodu()[0], w.kursor(), czlowiek_temu(w) < NIEOBECNY_S
    s.trzymane += 1
    start = time.monotonic()
    try:
        yield
    finally:
        s.trzymane -= 1
        ruszyl = czlowiek_temu(w) < time.monotonic() - start - 0.3
        zostaw = s.zostaw
        if not s.trzymane:
            s.zostaw = False
        if obecny and not s.trzymane and not zostaw and not ruszyl and w.z_przodu()[0] == s.pid != dawny:
            with suppress(Exception):
                w.na_przod(dawny)
                w.ustaw_kursor(*kursor)


# --- w tle -------------------------------------------------------------------------------------------------------------
W_TLE = " (w tle, bez zabierania ekranu; gdy ekran_drzewo nie pokaże zmiany, powtórz z na_wierzchu=gdy_wolny)"


def kliknij(w: Any, pid: int, element: Any) -> str | None:
    """Przycisk albo pole bez myszy. None: program na to nie pozwala i trzeba kliknąć naprawdę."""
    el = element.el
    if el is None:
        return None
    opis = (f"[{element.nr}] " if element.nr else "") + f"{element.rola} „{element.nazwa}”"
    if element.rola in cel.POLA:
        if w.fokus_na(el) and w.fokus(pid).get("el") == el:
            return f"kursor stoi w {opis}"
        return None
    if w.umie_nacisnac(el) and w.nacisnij(el):
        return f"naciśnięto {opis}"
    return None


def odcisk(mac: Any, pid: int, okno: Any = None) -> list[str]:
    with suppress(Exception):  # program zajęty nowym oknem może przez chwilę nie odpowiadać
        return mac.drzewo(pid, okno=okno.el if okno is not None else None)[0].splitlines()
    return []


def pozycja_ze_skrotem(w: Any, pid: int, skrot: str) -> Any:  # noqa: ANN401
    """Skrót, który jest w menu programu, można wybrać stamtąd bez klawiatury. Pozycja może być teraz nieczynna."""
    czesci = skrot.replace("command", "cmd").replace("option", "alt").replace("control", "ctrl").split("+")
    if len(czesci) < 2:
        return None
    klucz = (frozenset(czesci[:-1]), czesci[-1])
    for x in w.menu(pid):
        if x.skrot and (frozenset((k := x.skrot.split("+"))[:-1]), k[-1]) == klucz:
            return x
    return None
