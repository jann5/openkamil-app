"""Jedna droga dla każdego dostępu, którego Kamil potrzebuje: zgody systemu i podłączonej usługi.

Dostęp działa, jest wyłączony, jest nadany, ale odmawia, albo nie wiadomo (`Stan`). Od tego zależy droga dalej:
  - działa: praca idzie dalej, a pamięć próśb się czyści, więc następny brak to nowa sprawa,
  - wyłączony: jedna prośba z miejscem, w którym się go włącza,
  - nadany, ale odmawia: jedna wskazówka, jak go odnowić (nowy wpis na liście, ponowne połączenie),
  - nie wiadomo: bez prośby, najpierw próba.
Za każdym razem Kamil robi to, co da się bez tego dostępu, a następne zlecenia nie powtarzają instrukcji.

Nowa zgoda systemu to jeden wpis `Dostep` (na Macu ekran/dostepy_mac.py, na Windowsie ekran/dostepy_windows.py) i
zdanie, po którym poznajemy jej odmowę. Usługi zgłaszają brak same: błędem z `Brak` albo przez naprawy.zepsute.
"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil.config import ustawienia
from openkamil.czego_brakuje import APLIKACJA_WYLACZONA
from openkamil.jezyk_okna import Dwujezyczny, wersja, z_przekladem
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.czego_brakuje import Brak
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)


class Stan(StrEnum):
    DZIALA = "dziala"
    WYLACZONY = "wylaczony"
    ODMAWIA = "odmawia"  # człowiek go nadał, a system albo dostawca i tak nie wpuszcza
    NIEZNANY = "nieznany"


# -- po aktualizacji: system wiąże zgodę z podpisem aplikacji, więc przy jego zmianie pyta od nowa, choć przełącznik
# może dalej wyglądać na włączony. Które zgody to objęło, zapisuje aplikacja (desktop/slady-zgod.js).
BYLA = "byla"  # działała przed aktualizacją
MOZE = "moze"  # nie wiadomo, czy była używana
_blokada = threading.Lock()


def _plik_aktualizacji() -> Path:
    return Path(ustawienia().katalog_danych) / "zgody-po-aktualizacji.json"


def _aktualizacja() -> dict[str, Any] | None:
    """None: aplikacja niczego nie zapisała (np. Kamil uruchomiony z kodu)."""
    try:
        d = json.loads(_plik_aktualizacji().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and isinstance(d.get("zgody"), dict) else None


def po_aktualizacji(id_: str) -> str | None:
    s = (_aktualizacja() or {}).get("zgody", {}).get(id_)
    return s if s in (BYLA, MOZE) else None


def zdanie_aktualizacji(id_: str) -> Dwujezyczny:
    """Prawda o zgodzie, której zabrakło po aktualizacji. Puste, gdy aktualizacja nie ma z tym nic wspólnego."""
    if (s := po_aktualizacji(id_)) is None:
        return z_przekladem("", "")
    staly = bool((_aktualizacja() or {}).get("staly"))
    dalej, dalej_en = (", przy następnych już nie", ", but not after later ones") if staly else ("", "")
    if s == BYLA:
        return z_przekladem(
            f"Po tej aktualizacji OpenKamil Mac potrzebuje tej zgody jeszcze raz, choć była już dana{dalej}. ",
            f"After this OpenKamil update the Mac needs this permission once more, even though you had given it{dalej_en}. ",
        )
    return z_przekladem(
        f"Jeśli OpenKamil miał już tę zgodę, to po aktualizacji Mac potrzebuje jej jeszcze raz{dalej}. ",
        f"If OpenKamil already had this permission, the Mac needs it once more after the update{dalej_en}. ",
    )


def _po_sprawie(id_: str) -> None:
    """Zgoda działa w tej wersji, więc następny jej brak nie ma już związku z aktualizacją."""
    if po_aktualizacji(id_) is None:
        return
    with _blokada:
        d = _aktualizacja() or {"zgody": {}}
        _zapisz({**d, "zgody": {k: v for k, v in d["zgody"].items() if k != id_}}, _plik_aktualizacji())


# -- pamięć próśb: plik w katalogu danych, więc liczy się po ponownym starcie i w innych rozmowach
PROSBA = "prosba"  # wiadomość z instrukcją
OKNO = "okno"  # Ustawienia otwarte na ekranie komputera
NAPRAWA = "naprawa"  # droga na „włączone, a odmawia”
Z_OBRAZU = "z-obrazu-dysku"  # klucz, nie rodzaj: ten krok jest wspólny dla wszystkich zgód, więc pada raz
PROBA = "proba"  # człowiek mówi, że włączył, a systemu nie da się o to zapytać: najpierw próba
WAZNE_S = 7 * 86400  # po tygodniu człowiek mógł zapomnieć: wtedy prośba może paść jeszcze raz
ODMOWA_S = 600  # tyle po odmowie systemu wierzymy jej bardziej niż przełącznikowi
_odmowy: dict[str, tuple[float, bool | None]] = {}  # kiedy system odmówił i czy sprawdzenie mówiło wtedy, że jest


def _plik() -> Path:
    return Path(ustawienia().katalog_danych) / "prosby-o-dostep.json"


def _czytaj() -> dict[str, dict[str, float]]:
    try:
        d = json.loads(_plik().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    od = time.time() - WAZNE_S
    a = _aktualizacja() or {}
    # Prośba sprzed aktualizacji, która mogła zabrać tę zgodę, dotyczyła innej sprawy.
    nowsze = {id_: t for id_ in a.get("zgody", {}) if isinstance(t := a.get("od"), int | float)}
    wazne = {
        k: {c: float(t) for c, t in v.items() if isinstance(t, int | float) and t > max(od, nowsze.get(k, od))}
        for k, v in d.items()
        if isinstance(v, dict)
    }
    return {k: v for k, v in wazne.items() if v}


def _zapisz(d: dict[str, Any], p: Path | None = None) -> None:
    """Pełny dysk albo plik tylko do odczytu nie zabiera wyniku pracy: najwyżej prośba padnie jeszcze raz."""
    p = p or _plik()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    except OSError:
        log.warning("pamięć próśb o dostęp nie zapisała się (%s)", p.name, exc_info=True)


def bylo(klucz: str, co: str = PROSBA, *, przed: float | None = None) -> bool:
    kiedy = _czytaj().get(klucz, {}).get(co)
    return kiedy is not None and (przed is None or kiedy < przed)


def pierwszy_raz(klucz: str, *co: str) -> bool:
    """Zajmuje prośbę: True dostaje tylko jedno z równoległych zleceń, a kolejne już nie proszą."""
    with _blokada:
        d = _czytaj()
        nowe = {c: time.time() for c in co if c not in d.get(klucz, {})}
        if nowe:
            _zapisz({**d, klucz: {**d.get(klucz, {}), **nowe}})
        return bool(nowe)


def dziala(id_: str, nazwa: str = "") -> None:
    """Dostęp działa: u każdego, kogo o niego prosiliśmy, następny brak to nowa sprawa. `nazwa` usługi (np. „Notion”)
    czyści też braki zapamiętane zdaniem, w którym ona stoi."""
    _odmowy.pop(id_, None)
    _po_sprawie(id_)

    def moje(k: str) -> bool:
        return k == id_ or k.endswith("|" + id_) or (bool(nazwa) and "|brak:" in k and nazwa in k)

    if not any(moje(k) for k in _czytaj()):
        return
    with _blokada:
        d = _czytaj()
        _zapisz({k: v for k, v in d.items() if not moje(k)})


# -- zgody systemu
@dataclass(frozen=True)
class Dostep:
    """Jedna zgoda systemu. Teksty są dla właściciela, w obu językach, i mówią wszystko, co ma zrobić."""

    id: str
    nazwa: Dwujezyczny
    po_co: Dwujezyczny  # „robić zrzuty ekranu”
    sprawdz: Callable[[], bool | None]  # po cichu, bez okna systemu; None: system tego nie mówi
    otworz: Callable[[bool], None]  # właściwe miejsce w ustawieniach; True: to naprawa, bez okienka z prośbą
    gdzie: Callable[[bool], Dwujezyczny]  # „Ustawienia › …: włącz tam OpenKamil”; True: są już na ekranie
    odnow: Callable[[bool], Dwujezyczny]  # zdania na „włączone, a odmawia”
    system: str = "macOS"
    komputer: Dwujezyczny = z_przekladem("na Twoim Macu", "on your Mac")
    dopisek: Dwujezyczny | str = ""  # gdy nie wiemy nic o aktualizacjach tej instalacji
    stary_wpis: Dwujezyczny | str = ""  # gdy zgodę zabrała aktualizacja: co z wpisem, który wygląda na włączony
    po_wlaczeniu: str = ""  # dla modelu, np. że system każe uruchomić program ponownie
    najpierw: Dwujezyczny | None = None  # bez tego kroku zgoda i tak przepadnie, więc zastępuje całą resztę wskazówek


def _system() -> Any:  # noqa: ANN401 - moduł ze zgodami tego systemu: wszystkie(), z_tekstu(), z_pliku()
    if sys.platform == "darwin":
        from openkamil.ekran import dostepy_mac as m
    elif sys.platform == "win32":
        from openkamil.ekran import dostepy_windows as m
    else:
        return None
    return m


def systemowe() -> dict[str, Dostep]:
    """Zgody systemu, na którym Kamil teraz działa."""
    m = _system()
    return m.wszystkie() if m is not None else {}


def zapisz_odmowe(d: Dostep) -> None:
    _odmowy[d.id] = (time.time(), d.sprawdz())


def odmawia(id_: str) -> bool:
    """System niedawno odmówił, choć sprawdzenie nie mówiło, że zgody brakuje. Po wskazówce, jak ją odnowić, liczy się
    dopiero następna odmowa."""
    kiedy, wtedy = _odmowy.get(id_, (0.0, None))
    po = max(time.time() - ODMOWA_S, _czytaj().get(id_, {}).get(NAPRAWA, 0.0))
    return kiedy > po and wtedy is not False


def stan(d: Dostep, *, mowi_ze_jest: bool = False) -> Stan:
    """`mowi_ze_jest`: człowiek pisze, że już to włączył. Odmowa systemu, którą Kamil właśnie widział, waży więcej niż
    przełącznik, chyba że przełącznik włączono dopiero po niej."""
    jest = d.sprawdz()
    if jest:
        return Stan.ODMAWIA if odmawia(d.id) else Stan.DZIALA
    if jest is None and not odmawia(d.id):
        return Stan.NIEZNANY
    return Stan.ODMAWIA if mowi_ze_jest else Stan.WYLACZONY


def prosba(d: Dostep, *, otwarte: bool = True) -> Dwujezyczny:
    """Jedna wiadomość do właściciela: po co, gdzie i co włączyć. `otwarte`: ustawienia stoją już na ekranie."""
    if d.najpierw is not None:
        return z_przekladem(
            f"Żeby {d.po_co} {d.komputer}, potrzebuję zgody {d.system} „{d.nazwa}”. {d.najpierw}",
            f"To {d.po_co.en} {d.komputer.en}, I need the {d.system} permission “{d.nazwa.en}”. {d.najpierw.en}",
        )
    g = d.gdzie(otwarte)
    a = zdanie_aktualizacji(d.id)
    dopisek = d.stary_wpis if a else "" if _aktualizacja() is not None else d.dopisek
    return z_przekladem(
        f"{a}Żeby {d.po_co} {d.komputer}, potrzebuję zgody {d.system} „{d.nazwa}”. "
        f"{'Otworzyłem' if otwarte else 'Włącza się ją tutaj:'} {g}.{dopisek}",
        f"{a.en}To {d.po_co.en} {d.komputer.en}, I need the {d.system} permission “{d.nazwa.en}”. "
        f"{'I opened' if otwarte else 'Turn it on here:'} {g.en}.{wersja(dopisek, True)}",
    )


def naprawa(d: Dostep, *, otwarte: bool = True) -> Dwujezyczny:
    if d.najpierw is not None:
        return prosba(d)
    o = d.odnow(otwarte)
    return z_przekladem(
        f"Zgoda „{d.nazwa}” może być włączona, ale {d.system} i tak mi odmawia. {o}",
        f"The “{d.nazwa.en}” permission may be on, but {d.system} still refuses me. {o.en}",
    )


def _klucz(d: Dostep) -> str:
    """Pod czym pamiętamy prośbę. Po przeniesieniu aplikacji prośba o samą zgodę ma paść od nowa."""
    return d.id if d.najpierw is None else Z_OBRAZU


NARZEDZIE = "ekran_popros_o_zgode"
BEZ_NIEJ = "programy i pliki otworzysz, a strony, poczta i praca na plikach działają jak zwykle"
DALEJ = (
    "Zrób teraz wszystko, co się da bez tej zgody, a w odpowiedzi napisz jednym zdaniem, czego przez nią nie ma. Gdy "
    "właściciel napisze, że zgoda jest włączona, wywołaj to narzędzie z wlaczona=true i dokończ zadanie."
)


def co_dalej(d: Dostep) -> Dwujezyczny:
    """Dla modelu, gdy zgody nie ma. Każde zdanie z nazwą narzędzia znika z karty (dwa_teksty.bez_wskazowek)."""
    if d.najpierw is not None:
        if bylo(Z_OBRAZU):
            return z_przekladem(
                f"Właściciel już o tym wie, więc nie powtarzaj tego, nie wywołuj {NARZEDZIE} i zrób resztę zadania bez "
                f"tej zgody ({BEZ_NIEJ}).",
                f"The owner already knows, so don’t repeat it, don’t call {NARZEDZIE} and do the rest without it.",
            )
        return z_przekladem(
            f"Zrób to, co się da bez niej ({BEZ_NIEJ}), a gdy reszta naprawdę jej wymaga, wywołaj {NARZEDZIE} z "
            f"zgoda={d.id}: poda właścicielowi ten krok raz.",
            f"Do what you can without it, and if the rest really needs it, call {NARZEDZIE} with zgoda={d.id} to give "
            "the owner this step once.",
        )
    a = zdanie_aktualizacji(d.id)
    if bylo(d.id):
        return z_przekladem(
            f"{a}Właściciel dostał już prośbę o nią, więc nie powtarzaj jej i zrób resztę zadania bez tej zgody ({BEZ_NIEJ}), "
            f"a gdy napisze, że jest włączona: {NARZEDZIE} z zgoda={d.id} i wlaczona=true.",
            f"{a.en}The owner has already been asked, so don’t repeat it and do the rest of the task without it; when they say "
            f"it’s on, call {NARZEDZIE} with zgoda={d.id} and wlaczona=true.",
        )
    return z_przekladem(
        f"{a}Najpierw zrób to, co się da bez niej ({BEZ_NIEJ}), a gdy reszta naprawdę jej wymaga, wywołaj "
        f"{NARZEDZIE} z zgoda={d.id}: poprosi właściciela raz, pokaże, co włączyć, i poczeka.",
        f"{a.en}First do what you can without it, and if the rest really needs it, call {NARZEDZIE} with "
        f"zgoda={d.id} to ask the owner once and wait.",
    )


def _powiedz(p: Praca, tekst: str) -> bool:
    """Wiadomość w wątku jeszcze w trakcie pracy. False: nie ma gdzie, więc powie to dopiero odpowiedź."""
    if p.postep is None or tekst in p.postepy:
        return False
    p.postep(tekst)
    p.postepy.append(tekst)
    return True


def _w_watku(p: Praca, w_watku: bool, tekst: str) -> str:
    # W oknie aplikacji wiadomości z czasu pracy zwijają się po niej, więc krok musi być też w samej odpowiedzi.
    if w_watku and p.aplikacja is None:
        return "Prośba z instrukcją jest już w wątku, nie powtarzaj jej."
    return f"Napisz właścicielowi w odpowiedzi dokładnie to: „{tekst}”"


def _popros_najpierw(p: Praca, d: Dostep, ktos: bool) -> str:
    """Na zgodę nie ma co czekać: ten krok kończy to uruchomienie OpenKamil."""
    dalej = (
        "Zrób teraz wszystko, co się da bez tej zgody, a w odpowiedzi napisz jednym zdaniem, czego przez nią nie ma. Po "
        "tym kroku OpenKamil rusza od nowa, więc do reszty wróć, gdy właściciel napisze jeszcze raz."
    )
    if not pierwszy_raz(Z_OBRAZU, PROSBA):
        return (
            f"Zgody „{d.nazwa}” dalej nie ma. Właściciel wie już, co zrobić najpierw. Nie powtarzaj tego. Tylko gdy sam "
            f"zapyta: „{wersja(d.najpierw, p.en)}” {dalej}"
        )
    if ktos:
        try:
            d.otworz(False)
        except Exception:  # noqa: BLE001  (wiadomość i tak idzie)
            log.warning("okno z krokiem przed zgodą %s się nie otworzyło", d.id, exc_info=True)
    tekst = str(wersja(prosba(d), p.en))
    return f"Zgody „{d.nazwa}” jeszcze nie ma i teraz nie da się jej włączyć. {_w_watku(p, _powiedz(p, tekst), tekst)} {dalej}"


def popros(
    p: Praca,
    d: Dostep,
    *,
    wlaczona: bool = False,
    ktos: bool = True,
    sekundy: int = 60,
    z_linkiem: Callable[[Dwujezyczny, bool], Dwujezyczny] | None = None,
    link: str | None = None,
) -> str:
    """Prośba idzie raz, aż dostęp zadziała; potem tylko ciche sprawdzenie. Raz idzie też wskazówka, jak go odnowić, gdy
    właściciel mówi, że jest włączony, a system odmawia. Okno otwieramy i czekamy tylko wtedy, gdy `ktos` jest przy
    komputerze i sam zlecił pracę."""
    jest = stan(d, mowi_ze_jest=wlaczona)
    if jest is Stan.DZIALA:
        if not bylo(d.id, NAPRAWA):  # po naprawie mówi o niej dopiero praca: bez tego ta sama wskazówka szłaby w kółko
            dziala(d.id)
        return f"Zgoda „{d.nazwa}” już jest. Kontynuuj to samo zadanie od miejsca, w którym przerwałeś."
    if d.najpierw is not None and jest is not Stan.NIEZNANY:
        return _popros_najpierw(p, d, ktos)
    if jest is Stan.ODMAWIA and d.sprawdz() is None and pierwszy_raz(d.id, PROBA):
        _po_sprawie(d.id)  # po aktualizacji włączył ją od nowa, więc kolejna odmowa ma inny powód
        _odmowy.pop(d.id, None)  # tej zgody nie da się sprawdzić po cichu, więc mówi o niej dopiero próba
        return (
            f"{d.system} nie mówi, czy zgoda „{d.nazwa}” działa, więc sprawdź ją w praktyce: spróbuj od razu tego, do "
            "czego była potrzebna. Gdy odmówi drugi raz, wywołaj to narzędzie jeszcze raz z wlaczona=true."
        )
    if jest is Stan.NIEZNANY:
        return (
            f"{d.system} nie odpowiedział, czy zgoda „{d.nazwa}” jest, więc o nią nie proszę. Spróbuj od razu tego, do "
            "czego była potrzebna. Gdy się nie uda, zrób resztę zadania i napisz właścicielowi dokładnie ten błąd."
        )
    odnowic = jest is Stan.ODMAWIA
    if odnowic:
        nowa = pierwszy_raz(d.id, NAPRAWA)
        pierwszy_raz(d.id, PROSBA, OKNO)  # zwykła prośba już nic nie doda
    elif ktos:
        nowa = pierwszy_raz(d.id, OKNO)
        pierwszy_raz(d.id, PROSBA)
    else:
        nowa = pierwszy_raz(d.id, PROSBA)
    if not nowa:
        if bylo(d.id, NAPRAWA):
            znana = "wie też, jak ją odnowić"
        else:
            znana = "a jeśli właśnie pisze, że jest włączona, wywołaj to narzędzie z wlaczona=true"
        return (
            f"Zgody „{d.nazwa}” dalej nie ma. Właściciel dostał już prośbę o nią, {znana}. Nie powtarzaj jej i nie "
            f"czekaj. {DALEJ}{d.po_wlaczeniu}"
            + (tu(f" Tylko gdy sam o nią zapyta, daj mu ten link (działa na tym komputerze): {link}") if link else "")
        )
    otwarte = ktos
    if ktos:
        try:
            d.otworz(odnowic)
        except Exception:  # noqa: BLE001  (wiadomość i tak idzie, z miejscem i linkiem)
            log.warning("ustawienia %s się nie otworzyły", d.id, exc_info=True)
            otwarte = False
    wiadomosc = (naprawa if odnowic else prosba)(d, otwarte=otwarte)
    tekst = str(wersja(z_linkiem(wiadomosc, otwarte) if z_linkiem else wiadomosc, p.en))
    w_watku = _powiedz(p, tekst)
    # Zgody, której system nie potwierdzi, nie ma po co wypatrywać.
    czekaj = max(0, min(sekundy, 120)) if ktos and d.sprawdz() is False else 0
    koniec = time.monotonic() + czekaj
    while time.monotonic() < koniec:
        time.sleep(2)
        if d.sprawdz():
            dziala(d.id)
            return f"Zgoda „{d.nazwa}” włączona. Kontynuuj to samo zadanie od miejsca, w którym przerwałeś."
    return (
        f"Zgody „{d.nazwa}” jeszcze nie ma (czekałem {czekaj} s). {_w_watku(p, w_watku, tekst)} {DALEJ}{d.po_wlaczeniu}"
    )


# -- odmowa w trakcie pracy
def odmowa_systemu(tekst: str = "", blad: BaseException | None = None) -> Dostep | None:
    """Zgoda, której brak widać w błędzie programu (`tekst`) albo w wyjątku i jego przyczynach. None: to coś innego."""
    m = _system()
    if m is None:
        return None
    byly: set[int] = set()
    id_ = m.z_tekstu(tekst) if tekst else None
    while id_ is None and blad is not None and id(blad) not in byly:
        byly.add(id(blad))
        id_ = m.z_pliku(blad) if isinstance(blad, OSError) else m.z_tekstu(str(blad))
        blad = blad.__cause__ or blad.__context__
    d = m.wszystkie().get(id_) if id_ else None
    if d is not None:
        zapisz_odmowe(d)
    return d


def po_odmowie(p: Praca, d: Dostep) -> str:
    """Dopisek dla modelu pod wynikiem programu albo błędem, w którym odmówił system."""
    from openkamil.ekran.narzedzia_ekranu import wlaczone

    if p.pomocnik:
        dalej = (
            f"{f'{d.najpierw} ' if d.najpierw is not None else zdanie_aktualizacji(d.id)}Zrób resztę, a w wyniku napisz, "
            "czego przez to nie ma i dlaczego."
        )
    elif wlaczone():
        dalej = f"{d.najpierw} {co_dalej(d)}" if d.najpierw is not None else co_dalej(d)
    elif pierwszy_raz(_klucz(d), PROSBA):
        dalej = (
            f"Zrób resztę zadania, a w odpowiedzi napisz właścicielowi raz: „{wersja(prosba(d, otwarte=False), p.en)}”"
        )
    elif d.najpierw is None and pierwszy_raz(d.id, NAPRAWA):  # był o to poproszony, a system dalej odmawia
        dalej = (
            f"Zrób resztę zadania, a w odpowiedzi napisz właścicielowi raz: „{wersja(naprawa(d, otwarte=False), p.en)}”"
        )
    else:
        dalej = "Właściciel wie już, co z tym zrobić: nie powtarzaj instrukcji, zrób resztę i napisz, czego przez to nie ma."
    return f"To odmowa {d.system}: brak zgody „{d.nazwa}”, potrzebnej, żeby {d.po_co}. {dalej}"


# -- usługi i wszystko, co zgłasza brak w trakcie narzędzia
_zgloszone: ContextVar[dict[str, Stan] | None] = ContextVar("kamil_brak_dostepu", default=None)


@contextmanager
def zbieraj() -> Iterator[dict[str, Stan]]:
    """W tym bloku braki dostępu zgłoszone przez usługi i zgody systemu trafiają do zwróconego słownika."""
    d: dict[str, Stan] = {}
    znak = _zgloszone.set(d)
    try:
        yield d
    finally:
        _zgloszone.reset(znak)


def zglos(id_: str, jaki: Stan = Stan.WYLACZONY) -> None:
    if (d := _zgloszone.get()) is not None:
        d[id_] = jaki


def zglos_brak(brak: Brak | None) -> None:
    """Rozłączona usługa zgłosiła się już sama (naprawy.zepsute): jej zdanie to ta sama sprawa, nie druga."""
    if brak is APLIKACJA_WYLACZONA:  # człowiek wyłączył ją sam: nic się nie zepsuło i nie ma czego odnawiać
        return
    if brak is not None and not _zgloszone.get():
        zglos(_brak(brak))


def _brak(brak: Brak) -> str:
    return "brak:" + str(brak.tu().fakt)


def poproszony(p: Praca, brak: Brak | None) -> None:
    """Ta osoba dostała właśnie kartę z tą prośbą: następne zlecenie nie powtarza instrukcji."""
    if brak is not None:
        pierwszy_raz(f"{p.zlecajacy}|{_brak(brak)}", PROSBA)


def juz_wie(p: Praca, brak: Brak | None) -> bool:
    """Tylko pytanie, bez zapamiętywania: lista narzędzi pokazuje też braki, o których nikt nic nie napisał."""
    return brak is not None and bylo(f"{p.zlecajacy}|{_brak(brak)}", przed=p.start.timestamp())


def dziala_brak(brak: Brak | None) -> None:
    if brak is not None:
        dziala(_brak(brak))


def _wie(p: Praca, id_: str) -> bool:
    """Czy ta osoba dostała o tym instrukcję w poprzednim zleceniu. W tym samym zleceniu pełny powód jeszcze się przyda."""
    klucz = f"{p.zlecajacy}|{id_}"
    wie = bylo(klucz, przed=p.start.timestamp())
    pierwszy_raz(klucz, PROSBA)
    return wie


ODNOW = (
    " Gdy człowiek pisze, że to już jest podłączone, a ten błąd wraca: niech w tym samym miejscu to odłączy i połączy "
    "jeszcze raz, a gdy i to nie pomoże, zamknie OpenKamil i otworzy ponownie. Napisz to raz."
)


def _komputer_wlasciciela(p: Praca) -> bool:
    """Zgody systemu włącza właściciel na swoim komputerze: nikt inny i nie na serwerze."""
    from openkamil.ekran.narzedzia_ekranu import wlasciciela
    from openkamil.rozmowa.spoznienie import na_komputerze

    return wlasciciela(p) and na_komputerze()


def dopisek(p: Praca, zgloszone: dict[str, Stan], blad: BaseException | None = None, tresc: str = "") -> str:
    """Jedno zdanie więcej do wyniku narzędzia, w którym zabrakło dostępu: raz instrukcja, potem już tylko skutek."""
    if NARZEDZIE in tresc or p.przeglad:
        return ""  # to narzędzie samo powiedziało, co dalej z tą zgodą
    if blad is not None and _komputer_wlasciciela(p) and (d := odmowa_systemu(blad=blad)) is not None:
        return " " + po_odmowie(p, d)
    if not zgloszone:
        return ""
    # Lista, nie generator: każdy brak ma zostać zapamiętany, a nie tylko pierwszy nieznany.
    wie = all([_wie(p, id_) for id_ in zgloszone])
    if wie:
        return (
            " Ta osoba dostała już instrukcję, jak to włączyć: nie powtarzaj jej, napisz jednym zdaniem, czego przez to "
            f"nie ma, i zrób resztę zadania.{ODNOW}"
        )
    return f" Napisz o tym raz, a resztę zadania, która tego nie wymaga, zrób teraz.{ODNOW}"


def _z_dopiskiem(tekst: str, dopisane: str) -> str:
    """Wynik w JSON-ie zostaje JSON-em (ktoś może go czytać programem), dopisek jest w nim osobnym polem."""
    if (caly := tekst.rstrip()).startswith("{"):
        try:
            dane = json.loads(caly)
        except ValueError:
            dane = None
        if isinstance(dane, dict) and dane and "dostep" not in dane:
            return f'{caly[:-1].rstrip()}, "dostep": {json.dumps(dopisane, ensure_ascii=False)}}}'
    return f"{tekst}\n{dopisane}"


def do_wyniku(wynik: Any, dopisane: str) -> Any:  # noqa: ANN401 - wynik narzędzia: tekst albo (tekst, obraz)
    if not (dopisane := dopisane.strip()):
        return wynik
    if isinstance(wynik, tuple):
        return (_z_dopiskiem(wynik[0], dopisane), *wynik[1:])
    return _z_dopiskiem(wynik, dopisane) if isinstance(wynik, str) else wynik
