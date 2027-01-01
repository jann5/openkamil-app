"""Jedna droga dla każdego dostępu, którego Kamil potrzebuje: zgody systemu i podłączonej usługi.

Dostęp działa, jest wyłączony, jest nadany, ale odmawia, albo nie wiadomo (`Stan`). Od tego zależy droga dalej:
  - działa: praca idzie dalej,
  - wyłączony: jedna prośba o wszystkie brakujące zgody naraz, bez powtórek po czasie ani po aktualizacji,
  - nadany, ale odmawia: najpierw przełącznik i ponowne uruchomienie OpenKamil, dopiero potem stary wpis na liście,
  - wyłączony przez człowieka albo odmówiony: jedno zdanie, czego przez to nie będzie, i ani jednej prośby więcej,
  - nie wiadomo: bez prośby, najpierw próba.
Za każdym razem Kamil robi to, co da się bez tego dostępu. Resztę zadania kolejka odkłada (`zaczekaj`) i wznawia, gdy
zgoda jest (`czekanie`): po minucie, po dniu i po ponownym uruchomieniu, bez wiadomości od człowieka.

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
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from openkamil.config import ustawienia
from openkamil.czego_brakuje import APLIKACJA_WYLACZONA
from openkamil.jezyk_okna import Dwujezyczny, wersja, z_przekladem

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
# może dalej wyglądać na włączony. Zgody, które na pewno wtedy przepadły, zapisuje aplikacja (desktop/slady-zgod.js).
BYLA = "byla"
_START = time.time()  # ten proces; „zamknij i otwórz ponownie” zrobiono, gdy wskazówka jest starsza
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


def po_aktualizacji(id_: str) -> bool:
    return (_aktualizacja() or {}).get("zgody", {}).get(id_) == BYLA


def zdanie_aktualizacji(id_: str) -> Dwujezyczny:
    """Prawda o zgodzie, którą zabrała aktualizacja. Puste, gdy to nie ona albo gdy tego nie wiadomo."""
    if not po_aktualizacji(id_):
        return z_przekladem("", "")
    staly = bool((_aktualizacja() or {}).get("staly"))
    dalej, dalej_en = (", przy następnych już nie", ", but not after later ones") if staly else ("", "")
    return z_przekladem(
        f"Po tej aktualizacji OpenKamil Mac potrzebuje tej zgody jeszcze raz, choć była już dana{dalej}. ",
        f"After this OpenKamil update the Mac needs this permission once more, even though you had given it{dalej_en}. ",
    )


def _po_sprawie(id_: str) -> None:
    """Zgoda działa w tej wersji, więc następny jej brak nie ma już związku z aktualizacją."""
    if not po_aktualizacji(id_):
        return
    with _blokada:
        d = _aktualizacja() or {"zgody": {}}
        _zapisz({**d, "zgody": {k: v for k, v in d["zgody"].items() if k != id_}}, _plik_aktualizacji())


# -- pamięć próśb: plik w katalogu danych, więc liczy się po ponownym starcie i w innych rozmowach
PROSBA = "prosba"  # wiadomość z instrukcją
RESTART = "restart"  # wskazówka: przełącznik i ponowne uruchomienie OpenKamil
NAPRAWA = "naprawa"  # droga na „włączone, a odmawia” także po ponownym uruchomieniu
PROBA = "proba"  # człowiek mówi, że włączył, a systemu nie da się o to zapytać: najpierw próba
ODMOWA = "odmowa"  # właściciel jej nie chce
WIE = "wie"  # dostał raz zdanie, czego bez niej nie będzie i gdzie ją włączyć
DZIALALA = "dzialala"  # już raz działała, więc jej brak to wyłączenie, a nie pierwsza prośba
Z_OBRAZU = "z-obrazu-dysku"  # klucz, nie rodzaj: ten krok jest wspólny dla wszystkich zgód, więc pada raz
WAZNE_S = 7 * 86400  # usługi podłącza wiele osób, więc po tygodniu instrukcja może paść jeszcze raz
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
    # Klucz z „|” to usługa i osoba. Prośba o zgodę systemu nie wygasa: pada raz, aż zgoda zadziała.
    wazne = {
        k: {c: float(t) for c, t in v.items() if isinstance(t, int | float) and ("|" not in k or t > od)}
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


def _zapomnij(klucz: str, *co: str) -> None:
    with _blokada:
        d = _czytaj()
        if any(c in d.get(klucz, {}) for c in co):
            _zapisz({**d, klucz: {c: t for c, t in d[klucz].items() if c not in co}})


def dziala(id_: str, nazwa: str = "", *, ze_sprawdzenia: bool = False) -> None:
    """Dostęp działa: u każdego, kogo o niego prosiliśmy, następny brak to nowa sprawa. `nazwa` usługi (np. „Notion”)
    czyści też braki zapamiętane zdaniem, w którym ona stoi. `ze_sprawdzenia`: mówi tak sam system, a on potrafi mówić
    „jest” i odmawiać, więc podanych już wskazówek nie zapominamy: szłyby w kółko."""
    d = _czytaj()
    if ze_sprawdzenia and {RESTART, NAPRAWA} & d.get(id_, {}).keys():
        return
    _odmowy.pop(id_, None)
    _po_sprawie(id_)
    m = _system()
    # O zgodę systemu prosimy raz na zawsze: kto ją potem wyłączy, zrobił to świadomie.
    zostaje: dict[str, float] = {}
    if m is not None and id_ in m.RODZAJE:
        teraz = {DZIALALA: time.time()} if id_ not in m.OSOBNE else {}
        zostaje = teraz | {c: t for c, t in d.get(id_, {}).items() if c in (PROSBA, DZIALALA)}

    def moje(k: str) -> bool:
        return k == id_ or k.endswith("|" + id_) or (bool(nazwa) and "|brak:" in k and nazwa in k)

    nowe = {id_: zostaje} if zostaje else {}
    if {k: v for k, v in d.items() if moje(k)} == nowe:
        return
    with _blokada:
        _zapisz({k: v for k, v in _czytaj().items() if not moje(k)} | nowe)


# -- zgody systemu
@dataclass(frozen=True)
class Dostep:
    """Jedna zgoda systemu. Teksty są dla właściciela, w obu językach, i mówią wszystko, co ma zrobić."""

    id: str
    nazwa: Dwujezyczny
    po_co: Dwujezyczny  # „robić zrzuty ekranu”
    sprawdz: Callable[[], bool | None]  # po cichu, bez okna systemu; None: system tego nie mówi
    otworz: Callable[
        [tuple[str, ...], bool, bool], str
    ]  # (zgody, naprawa, ktos jest przy komputerze) → OKNO, CZEKA, ""
    gdzie: Dwujezyczny  # „Ustawienia › …: włącz tam OpenKamil”
    odnow: Callable[[str], Dwujezyczny]  # zdania na „włączone, a odmawia”; dostaje to, co zwróciło `otworz`
    wlacz: Callable[[tuple[str, ...], str], Dwujezyczny] | None = None  # własne zdanie, jak włączyć te zgody naraz
    odmowiono: Callable[[], bool] = lambda: False  # człowiek odpowiedział systemowi „nie”
    czeka: Callable[[], tuple[str, ...]] | None = None  # na co dokładnie czeka zadanie; brak: na samą zgodę
    sprawa: str = ""  # pod czym pamiętać prośbę, gdy zgoda jest osobna dla każdego programu
    w_zestawie: bool = True  # da się o nią poprosić razem z innymi
    na_stale: bool = True  # False: to jeden krok człowieka, którego nie ma jak zapamiętać
    zastepuje: tuple[str, ...] = ()  # zgody, które ta daje przy okazji
    system: str = "macOS"
    komputer: Dwujezyczny = field(default_factory=lambda: z_przekladem("na Twoim Macu", "on your Mac"))
    najpierw: Dwujezyczny | None = None  # bez tego kroku zgoda i tak przepadnie, więc zastępuje całą resztę wskazówek


OKNO, CZEKA = "okno", "czeka"  # gdzie jest prośba: stoi na ekranie albo czeka tam, aż człowiek wróci


SYSTEM = {"macOS": "macOS", "Windowsa": "Windows"}  # mianownik do dopełniacza z `Dostep.system`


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


def _klucz(d: Dostep) -> str:
    return d.sprawa or d.id


def _odmowiona(d: Dostep) -> bool:
    """Właściciel jej nie chce: powiedział to Kamilowi albo systemowi."""
    return bylo(_klucz(d), ODMOWA) or d.odmowiono()


def _brakujace() -> list[Dostep]:
    """Zgody, których na pewno nie ma, a człowiek jeszcze o nich nie zdecydował."""
    return [
        d
        for d in systemowe().values()
        if d.w_zestawie and d.sprawdz() is False and not bylo(d.id, DZIALALA) and not _odmowiona(d)
    ]


_zestaw_naraz = threading.Lock()


def _zajmij_zestaw(d: Dostep) -> tuple[str, ...]:
    """Wszystko, o co ta jedna prośba ma poprosić. Puste: prośba o tę zgodę już poszła, także z innego zadania."""
    with _zestaw_naraz:
        if bylo(_klucz(d), PROSBA):
            return ()
        naraz = {d.id: d} | ({x.id: x for x in _brakujace()} if d.w_zestawie else {})
        przy_okazji = {x for z in naraz.values() for x in z.zastepuje}
        for x in naraz.values():
            pierwszy_raz(_klucz(x), PROSBA)
        return tuple(x for x in naraz if x not in przy_okazji)


def _koniec(sam: bool) -> Dwujezyczny:
    if sam:
        return z_przekladem(" Potem sam dokończę to zadanie.", " Then I’ll finish this task on my own.")
    return z_przekladem(" Napisz do mnie, gdy to zrobisz.", " Message me when that’s done.")


def prosba(d: Dostep, zgody: tuple[str, ...] = (), okno: str = "", *, sam: bool = False) -> Dwujezyczny:
    """Jedna wiadomość do właściciela: po co, co włączyć i co potem. `okno`: gdzie prośba już jest (`Dostep.otworz`)."""
    if d.najpierw is not None:
        return z_przekladem(
            f"Żeby {d.po_co} {d.komputer}, potrzebuję zgody {d.system} „{d.nazwa}”. {d.najpierw}",
            f"To {d.po_co.en} {d.komputer.en}, I need the {d.system} permission “{d.nazwa.en}”. {d.najpierw.en}",
        )
    if d.wlacz is not None:
        jak = d.wlacz(zgody or (d.id,), okno)
    elif okno:
        jak = z_przekladem(f"Otworzyłem {d.gdzie}.", f"I opened {d.gdzie.en}.")
    else:
        jak = z_przekladem(f"Włącza się ją tutaj: {d.gdzie}.", f"Turn it on here: {d.gdzie.en}.")
    a, k = zdanie_aktualizacji(d.id), _koniec(sam)
    return z_przekladem(
        f"{a}Żeby {d.po_co} {d.komputer}, potrzebuję zgody „{d.nazwa}”. {jak}{k}",
        f"{a.en}To {d.po_co.en} {d.komputer.en}, I need the “{d.nazwa.en}” permission. {jak.en}{k.en}",
    )


def restart(d: Dostep, *, sam: bool = False) -> Dwujezyczny:
    k = _koniec(sam)
    return z_przekladem(
        f"Zgoda „{d.nazwa}” jeszcze nie działa. Sprawdź, czy przełącznik przy OpenKamil jest włączony, a potem zamknij "
        f"OpenKamil i otwórz ponownie.{k}",
        f"The “{d.nazwa.en}” permission isn’t working yet. Check that the switch next to OpenKamil is on, then quit "
        f"OpenKamil and open it again.{k.en}",
    )


def naprawa(d: Dostep, okno: str = "", *, sam: bool = False) -> Dwujezyczny:
    if d.najpierw is not None:
        return prosba(d)
    o, k = d.odnow(okno), _koniec(sam)
    return z_przekladem(
        f"Zgoda „{d.nazwa}” wygląda na włączoną, ale system i tak mi odmawia. {o}{k}",
        f"The “{d.nazwa.en}” permission looks on, but the system still refuses me. {o.en}{k.en}",
    )


def bez_niej(d: Dostep, *, sam: bool = False) -> Dwujezyczny:
    """Zgoda wyłączona albo odmówiona: raz i bez namawiania."""
    a = zdanie_aktualizacji(d.id)
    dalej = z_przekladem(" Wtedy sam dokończę to zadanie.", " Then I’ll finish this task on my own.") if sam else ""
    return z_przekladem(
        f"{a}Bez zgody „{d.nazwa}” nie mogę {d.po_co} {d.komputer}. Nie będę o nią więcej pytać. Gdy zechcesz, włączysz ją "
        f"tutaj: {d.gdzie}.{dalej}",
        f"{a.en}Without the “{d.nazwa.en}” permission I can’t {d.po_co.en} {d.komputer.en}. I won’t ask again. You can turn "
        f"it on here any time: {d.gdzie.en}.{wersja(dalej, True)}",
    )


# -- zadanie wraca samo. Stan „czeka na zgodę” trzyma kolejka, a tu jest odpowiedź, czy ma już po co wracać.
JEST, CZEKAJ, KONIEC = "jest", "czekaj", "koniec"
PRZEJSCIE_S = 180  # aplikacja odświeża zapis co minutę, więc starszy został po zamkniętej


def przejscie() -> dict[str, Any]:
    """Co aplikacja pokazuje teraz na ekranie (desktop/zgody-maca.js): `stan` okno, czeka albo koniec, `zgody`, `czas`."""
    try:
        d = json.loads((Path(ustawienia().katalog_danych) / "zgody-przejscie.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) and isinstance(d.get("czas"), int | float) else {}


def _czeka_jeszcze(rodzaj: str) -> str:
    m = _system()
    d = m.wszystkie().get(rodzaj.partition(":")[0]) if m is not None else None
    if d is None:
        return KONIEC
    if (szczegol := m.czekanie(rodzaj)) is not None:
        jest, odmowiono = szczegol
    else:
        jest, odmowiono = d.sprawdz(), d.odmowiono()
    if jest:
        # System mówi „jest” także wtedy, gdy odmawia: po wskazówce liczy się dopiero to, co człowiek zrobił po niej.
        wskazowki = _czytaj().get(d.id, {})
        ruch = max(_START, przejscie().get("czas", 0.0))
        if ruch <= max(wskazowki.get(RESTART, 0.0), wskazowki.get(NAPRAWA, 0.0)):
            return CZEKAJ
        _odmowy.pop(d.id, None)  # odmowa była sprzed włączenia
        return JEST
    return KONIEC if odmowiono or bylo(d.id, ODMOWA) or bylo(rodzaj, ODMOWA) else CZEKAJ


def czekanie(rodzaje: list[str]) -> str:
    """Czy zadanie, które czeka na te zgody, ma wrócić: JEST, CZEKAJ albo KONIEC (właściciel ich nie chce). Bez okien i
    bez wyjątków; trwa do kilkunastu sekund."""
    try:
        teraz = przejscie()
        if teraz.get("stan") == OKNO and time.time() - teraz["czas"] < PRZEJSCIE_S:
            return CZEKAJ  # człowiek jest w trakcie włączania, a macOS może zaraz uruchomić OpenKamil od nowa
        stany = {_czeka_jeszcze(r) for r in rodzaje}
    except Exception:  # noqa: BLE001  (strażnik kolejki zapyta za chwilę jeszcze raz)
        log.warning("nie wiadomo, czy zgody już są: %s", ", ".join(rodzaje), exc_info=True)
        return CZEKAJ
    return JEST if JEST in stany else CZEKAJ if CZEKAJ in stany else KONIEC


def _kolejka(funkcja: str, *a: object) -> object:
    from openkamil import kolejka

    try:
        return f(*a) if (f := getattr(kolejka, funkcja, None)) else None
    except Exception:  # noqa: BLE001  (bez odłożenia zadanie i tak robi resztę)
        log.warning("kolejka nie zapisała czekania na zgodę", exc_info=True)
        return None


def zaczekaj(p: Praca, rodzaje: tuple[str, ...]) -> bool:
    """Odkłada resztę zadania do chwili, gdy te zgody będą. False: nie ma na co czekać albo nie ma czego odłożyć."""
    if not komputer_wlasciciela(p) or czekanie(list(rodzaje)) != CZEKAJ:
        return False
    return bool(_kolejka("czeka_na_zgode", p, list(rodzaje)))


def juz_jest(p: Praca, rodzaje: tuple[str, ...]) -> None:
    """Zgoda przyszła, zanim zadanie się skończyło, więc nie ma do czego wracać."""
    for r in rodzaje:
        _kolejka("zgoda_juz_jest", p, r)


def _na_co(d: Dostep) -> tuple[str, ...]:
    return (d.czeka() if d.czeka is not None else ()) or (d.id,)


NARZEDZIE = "ekran_popros_o_zgode"
BEZ_NIEJ = "programy i pliki otworzysz, a strony, poczta i praca na plikach działają jak zwykle"
DALEJ = (
    "Zrób teraz wszystko, co się da bez tej zgody, a w odpowiedzi napisz jednym zdaniem, czego przez nią nie ma. Gdy "
    "właściciel napisze, że zgoda jest włączona, wywołaj to narzędzie z wlaczona=true i dokończ zadanie."
)
SAMO_WROCI = (
    "Zrób teraz wszystko, co się da bez tej zgody albo inną drogą, a w odpowiedzi napisz jednym zdaniem, co dokończysz po "
    "jej włączeniu. To zadanie wróci wtedy samo, także po ponownym uruchomieniu OpenKamil: nie czekaj i nie proś o "
    "wiadomość."
)
BEZ_PYTANIA = (
    "Zrób resztę zadania bez niej albo inną drogą, a w odpowiedzi napisz jednym zdaniem, czego przez to nie ma. Nie proś o "
    "nią i nie namawiaj. Gdy właściciel sam zechce ją włączyć: to narzędzie z pokaz=true."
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
    a, k = zdanie_aktualizacji(d.id), _klucz(d)
    if _odmowiona(d) and bylo(k, WIE):
        return z_przekladem(
            f"Właściciel jej nie chce i wie, czego przez to nie ma, więc nie wywołuj {NARZEDZIE}: zrób resztę zadania bez "
            f"niej ({BEZ_NIEJ}) i napisz to jednym zdaniem.",
            f"The owner doesn’t want it and knows what that means, so don’t call {NARZEDZIE}: do the rest without it and "
            "say so in one sentence.",
        )
    if any(bylo(k, co) for co in (PROSBA, WIE, DZIALALA)):
        return z_przekladem(
            f"{a}Najpierw zrób to, co się da bez niej ({BEZ_NIEJ}), a gdy reszta naprawdę jej wymaga, wywołaj {NARZEDZIE} z "
            f"zgoda={d.id}: nie prosi drugi raz, tylko zapamiętuje, że to zadanie ma wrócić, gdy zgoda będzie. Gdy "
            "właściciel pisze, że jest włączona, dodaj wlaczona=true.",
            f"{a.en}First do what you can without it, and if the rest really needs it, call {NARZEDZIE} with zgoda={d.id}: "
            "it won’t ask twice, it only makes this task come back once the permission is on. If the owner says it’s on, add "
            "wlaczona=true.",
        )
    return z_przekladem(
        f"{a}Najpierw zrób to, co się da bez niej ({BEZ_NIEJ}), a gdy reszta naprawdę jej wymaga, wywołaj "
        f"{NARZEDZIE} z zgoda={d.id}: poprosi właściciela raz, o wszystko naraz, i pokaże, co włączyć.",
        f"{a.en}First do what you can without it, and if the rest really needs it, call {NARZEDZIE} with "
        f"zgoda={d.id} to ask the owner once, for everything at the same time.",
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
        return "Ta wiadomość jest już w wątku, nie powtarzaj jej."
    return f"Napisz właścicielowi w odpowiedzi dokładnie to: „{tekst}”"


def _otworz(d: Dostep, zgody: tuple[str, ...], naprawa: bool, ktos: bool) -> str:
    try:
        return d.otworz(zgody, naprawa, ktos) or ""
    except Exception:  # noqa: BLE001  (wiadomość i tak idzie, z miejscem, w którym się to włącza)
        log.warning("prośba o zgodę %s nie stanęła na ekranie", d.id, exc_info=True)
        return ""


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
        _otworz(d, (d.id,), False, ktos)
    tekst = str(wersja(prosba(d), p.en))
    return f"Zgody „{d.nazwa}” jeszcze nie ma i teraz nie da się jej włączyć. {_w_watku(p, _powiedz(p, tekst), tekst)} {dalej}"


def _co_powiedziec(d: Dostep, jest: Stan) -> tuple[str, tuple[str, ...]]:
    """Która wiadomość jeszcze nie padła i jakich zgód dotyczy. Puste: właściciel wie już wszystko."""
    k, nic = _klucz(d), ("", ())
    if jest is Stan.ODMAWIA:
        # Stary wpis na liście to domysł, dopóki nie wykluczy się prostszych powodów. Pewny jest tylko po aktualizacji,
        # która na pewno zabrała tę zgodę.
        co = NAPRAWA if po_aktualizacji(d.id) or bylo(k, RESTART, przed=_START) else RESTART
        return (co, (d.id,)) if pierwszy_raz(k, co) else nic
    if _odmowiona(d) or bylo(k, DZIALALA) or po_aktualizacji(d.id):
        return (WIE, ()) if pierwszy_raz(k, WIE) else nic
    return (PROSBA, zgody) if (zgody := _zajmij_zestaw(d)) else nic


def _nie_chce(p: Praca, d: Dostep) -> str:
    pierwszy_raz(_klucz(d), ODMOWA)
    if not pierwszy_raz(_klucz(d), WIE):
        return f"Zapamiętane: właściciel nie chce zgody „{d.nazwa}”. {BEZ_PYTANIA}"
    tekst = str(wersja(bez_niej(d), p.en))
    return f"Zapamiętane: bez zgody „{d.nazwa}”. {_w_watku(p, _powiedz(p, tekst), tekst)} {BEZ_PYTANIA}"


def popros(
    p: Praca,
    d: Dostep,
    *,
    wlaczona: bool = False,
    odmowa: bool = False,
    pokaz: bool = False,
    ktos: bool = True,
    sekundy: int = 60,
    link: str | None = None,
) -> str:
    """Jedna prośba o wszystko, czego brakuje; potem tylko ciche sprawdzenie i odłożenie zadania. Czekamy na miejscu
    najwyżej chwilę i tylko wtedy, gdy `ktos` jest przy komputerze i sam zlecił pracę. `odmowa`: właściciel tej zgody nie
    chce. `pokaz`: sam pyta, jak ją włączyć."""
    if odmowa:
        return _nie_chce(p, d)
    jest, na_co = stan(d, mowi_ze_jest=wlaczona), _na_co(d)
    if jest is Stan.DZIALA:
        dziala(d.id, ze_sprawdzenia=True)
        juz_jest(p, na_co)
        return f"Zgoda „{d.nazwa}” już jest. Kontynuuj to samo zadanie od miejsca, w którym przerwałeś."
    if d.najpierw is not None and jest is not Stan.NIEZNANY:
        return _popros_najpierw(p, d, ktos)
    if jest is Stan.ODMAWIA and d.sprawdz() is None and pierwszy_raz(_klucz(d), PROBA):
        _po_sprawie(d.id)  # po aktualizacji włączył ją od nowa, więc kolejna odmowa ma inny powód
        _odmowy.pop(d.id, None)  # tej zgody nie da się sprawdzić po cichu, więc mówi o niej dopiero próba
        return (
            f"{SYSTEM[d.system]} nie mówi, czy zgoda „{d.nazwa}” działa, więc sprawdź ją w praktyce: spróbuj od razu tego, "
            "do czego była potrzebna. Gdy odmówi drugi raz, wywołaj to narzędzie jeszcze raz z wlaczona=true."
        )
    if jest is Stan.NIEZNANY:
        return (
            f"{SYSTEM[d.system]} nie odpowiedział, czy zgoda „{d.nazwa}” jest, więc o nią nie proszę. Spróbuj od razu tego, "
            "do czego była potrzebna. Gdy się nie uda, zrób resztę zadania i napisz właścicielowi dokładnie ten błąd."
        )
    _zapomnij(Z_OBRAZU, PROSBA)
    if pokaz:
        _zapomnij(_klucz(d), PROSBA, ODMOWA, WIE, RESTART, NAPRAWA, PROBA)
        co, zgody = (NAPRAWA if jest is Stan.ODMAWIA else PROSBA), (d.id,)
        pierwszy_raz(_klucz(d), co)
    else:
        co, zgody = _co_powiedziec(d, jest)
    sam = zaczekaj(p, na_co)
    dalej = SAMO_WROCI if sam else BEZ_PYTANIA if _odmowiona(d) else DALEJ
    if not co:
        return (
            f"Zgody „{d.nazwa}” dalej nie ma. Właściciel już o tym wie: nie powtarzaj prośby i nie czekaj. {dalej} Gdy sam "
            "zapyta, jak ją włączyć, wywołaj to narzędzie z pokaz=true, a gdy odmówi, z odmowa=true."
        )
    na_ekranie = _otworz(d, zgody, co == NAPRAWA, ktos) if co in (PROSBA, NAPRAWA) else ""
    if co == PROSBA:
        wiadomosc = prosba(d, zgody, na_ekranie, sam=sam)
        if link and ktos and not na_ekranie:
            wiadomosc = z_przekladem(f"{wiadomosc} [Otwórz to miejsce]({link})", f"{wiadomosc.en} [Open it]({link})")
    elif co == NAPRAWA:
        wiadomosc = naprawa(d, na_ekranie, sam=sam)
    else:
        wiadomosc = restart(d, sam=sam) if co == RESTART else bez_niej(d, sam=sam)
    tekst = str(wersja(wiadomosc, p.en))
    w_watku = _powiedz(p, tekst)
    # Zgody, której system nie potwierdzi, nie ma po co wypatrywać, a przy naprawie jego „jest” nic nie znaczy.
    widac = (teraz := d.sprawdz()) is False or (teraz is True and co == PROSBA)
    czekaj = max(0, min(sekundy, 120)) if na_ekranie == OKNO and ktos and widac else 0
    koniec = time.monotonic() + czekaj
    while time.monotonic() < koniec:
        time.sleep(2)
        if d.sprawdz():
            dziala(d.id)
            juz_jest(p, na_co)
            return f"Zgoda „{d.nazwa}” włączona. Kontynuuj to samo zadanie od miejsca, w którym przerwałeś."
    return f"Zgody „{d.nazwa}” jeszcze nie ma. {_w_watku(p, w_watku, tekst)} {dalej}"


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


def przerwane(polecenie: str) -> Dostep | None:
    """Zgoda, na którą czekało polecenie przerwane po czasie: okno systemu stoi, a nikt nie kliknął."""
    m = _system()
    if m is None or (id_ := m.z_przerwanego(polecenie)) is None:
        return None
    d = m.wszystkie()[id_]
    zapisz_odmowe(d)
    return d


def po_odmowie(p: Praca, d: Dostep) -> str:
    """Dopisek dla modelu pod wynikiem programu albo błędem, w którym odmówił system."""
    if p.pomocnik:
        dalej = (
            f"{f'{d.najpierw} ' if d.najpierw is not None else zdanie_aktualizacji(d.id)}Zrób resztę, a w wyniku napisz, czego przez to nie ma i "
            f"że brakuje zgody „{d.nazwa}” (zgoda={d.id})."
        )
    elif not d.na_stale:  # tego kroku system nie zapamięta, więc należy do zadania, a nie do prośby o zgodę
        dalej = (
            "Najpierw poszukaj drogi bez tego. Gdy innej nie ma, zrób resztę zadania, a w odpowiedzi napisz właścicielowi "
            f"raz, co ma zrobić: „{wersja(d.gdzie, p.en)}”"
        )
    else:
        dalej = f"{d.najpierw} {co_dalej(d)}" if d.najpierw is not None else co_dalej(d)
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


def komputer_wlasciciela(p: Praca) -> bool:
    """Zgody systemu włącza właściciel na swoim komputerze: nikt inny i nie na serwerze."""
    from openkamil.ekran.narzedzia_ekranu import wlasciciela
    from openkamil.rozmowa.spoznienie import na_komputerze

    return wlasciciela(p) and na_komputerze()


def dopisek(p: Praca, zgloszone: dict[str, Stan], blad: BaseException | None = None, tresc: str = "") -> str:
    """Jedno zdanie więcej do wyniku narzędzia, w którym zabrakło dostępu: raz instrukcja, potem już tylko skutek."""
    if NARZEDZIE in tresc or p.przeglad:
        return ""  # to narzędzie samo powiedziało, co dalej z tą zgodą
    if blad is not None and komputer_wlasciciela(p) and (d := odmowa_systemu(blad=blad)) is not None:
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
