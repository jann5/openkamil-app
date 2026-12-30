"""Podłączanie w trakcie pracy: której usługi brakuje w zadaniu, czy już jest i dokąd prowadzi przycisk „Połącz…”.

Gdy zadanie wymaga poczty, Notion, bazy albo innej aplikacji, Kamil prosi o nią narzędziem popros_o_mozliwosc. Prośba
pamięta wtedy usługę i to, co było podłączone w chwili prośby (`stan`). Karta ma przycisk „Połącz…” (polacz_strona.py),
a uwaga.py co chwilę sprawdza, czy pojawiło się coś nowego (`podlaczona`). Jeśli tak, Kamil sam wraca do zadania, bez
klikania „Gotowe”. Nieważne, którędy człowiek podłączył usługę: przyciskiem, w ustawieniach czy na innym czacie.

Usługa to krótki napis: „poczta”, „notion”, „confluence”, „wiedza” (Notion albo Confluence), „obsidian”, „baza”,
„foldery” albo „aplikacja:<id>” (aplikacja z listy podłączonych).
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING

from openkamil.jezyk_okna import Dwujezyczny, dwa
from openkamil.zdania_serwera import tu

if TYPE_CHECKING:
    from openkamil.czego_brakuje import Brak
    from openkamil.narzedzia import Praca

log = logging.getLogger(__name__)

POCZTA, WIEDZA, OBSIDIAN, BAZA, FOLDERY = "poczta", "wiedza", "obsidian", "baza", "foldery"
APLIKACJA = "aplikacja:"
_MODULY = {  # moduł warunku `wlaczone` narzędzia (jak w czego_brakuje.BRAKI) -> usługa
    "openkamil.poczta.narzedzia_poczty": POCZTA,
    "openkamil.wiedza.uslugi": WIEDZA,
    "openkamil.wiedza.obsidian": OBSIDIAN,
    "openkamil.bazy.narzedzia_baz": BAZA,
    "openkamil.dysk": FOLDERY,
}
_NAZWY = {  # jak model może nazwać usługę w polu `usluga`
    POCZTA: ("poczta", "skrzynka", "mail", "email", "e-mail", "gmail", "outlook", "mailbox", "inbox"),
    OBSIDIAN: ("obsidian",),
    BAZA: ("baza", "baza danych"),
    FOLDERY: ("foldery", "dysk", "pliki"),
    WIEDZA: ("wiedza",),
}
_EKRANY = {POCZTA: "poczta", WIEDZA: "wiedza", OBSIDIAN: "wiedza", BAZA: "wiedza"}  # StronaUst w oknie aplikacji


def _zrodla() -> dict:
    from openkamil.wiedza import uslugi

    return uslugi.USLUGI


def _przegladarka() -> bool:
    from openkamil.przegladarka.narzedzia_przegladarki import wlaczone

    return wlaczone()


def _aplikacja(usluga: str) -> dict | None:
    from openkamil.aplikacje import rdzen

    return rdzen.rekord(usluga.removeprefix(APLIKACJA)) if usluga.startswith(APLIKACJA) else None


# --- rozpoznanie --------------------------------------------------------------------------------------------------------
def z_narzedzia(nazwa: str, modul: str = "") -> str:
    """Usługa, bez której to narzędzie nie działa; pusty napis, gdy to nie kwestia podłączenia."""
    from openkamil.aplikacje.narzedzia_aplikacji import SEP

    id_, jest, _ = nazwa.partition(SEP)
    if jest and _aplikacja(APLIKACJA + id_) is not None:
        return APLIKACJA + id_
    return _MODULY.get(modul, "")


def rozpoznaj(tekst: str) -> str:
    """Usługa z pola `usluga`: jej skrót, nazwa albo id aplikacji z listy. Pusty napis: nie ma takiej."""
    from openkamil.aplikacje import rdzen

    t = " ".join(tekst.casefold().split()).removeprefix(APLIKACJA)
    if not t:
        return ""
    for usluga, nazwy in _NAZWY.items():
        if t in nazwy:
            return usluga
    # Aplikacja, którą człowiek ma na liście, jest ważniejsza niż wbudowane źródło wiedzy o tej samej nazwie.
    for id_, r in rdzen.rekordy().items():
        if t in (id_.casefold(), str(r.get("nazwa") or "").casefold()):
            return APLIKACJA + id_
    return t if t in _zrodla() else ""


def nazwy() -> list[tuple[str, str]]:
    """(usługa, jedna z jej nazw): wszystko, co umie rozpoznać `rozpoznaj`."""
    from openkamil.aplikacje import rdzen

    wynik = [(u, n) for u, ns in _NAZWY.items() for n in ns]
    wynik += [(APLIKACJA + i, str(n)) for i, r in rdzen.rekordy().items() for n in (r.get("nazwa"), i) if n]
    return wynik + [(i, u.nazwa) for i, u in _zrodla().items()]


# --- co jest podłączone ---------------------------------------------------------------------------------------------------
def stan(usluga: str) -> list[str]:
    """Ślady tego, co jest teraz podłączone. Nowy ślad = człowiek właśnie coś podłączył (także to samo konto drugi raz)."""
    if usluga == POCZTA:
        from openkamil import naprawy
        from openkamil.poczta import konta, w_przegladarce

        # Skrzynka, do której logowanie wygasło, wraca na listę dopiero po naprawie: wtedy praca może ruszyć dalej.
        dzialaja = [k for k in konta.lista() if not naprawy.rozlaczona(f"poczta:{k.id}")]
        return [f"konto:{k.id}" for k in dzialaja] + [
            f"{z['usluga']}@{z['kiedy']}" for z in w_przegladarce.zalogowane()
        ]
    if usluga == WIEDZA or usluga in _zrodla():
        from openkamil.wiedza import uslugi

        return [
            f"{s['id']}:{s['polaczono'] or ''}" for s in uslugi.stan() if s["polaczona"] and usluga in (WIEDZA, s["id"])
        ]
    if usluga == OBSIDIAN:
        from openkamil.wiedza import obsidian

        s = obsidian.sejf()
        return [str(s.folder)] if s is not None else []
    if usluga == BAZA:
        from openkamil.bazy.polaczenia import bazy

        return [str(b.id) for b in bazy().lista()]
    if usluga == FOLDERY:
        from openkamil import dysk

        return [str(f) for f in dysk.foldery()] if dysk.wlaczone() else []
    if (r := _aplikacja(usluga)) is not None:
        from openkamil.aplikacje import rdzen

        return [f"{r.get('polaczono') or 'gotowa'}"] if rdzen.gotowa(r) else []
    return []


def podlaczona(usluga: str, bylo: list[str] | tuple[str, ...]) -> bool:
    """Czy od chwili prośby doszło coś nowego. Błąd odczytu to jeszcze nie „tak”: sprawdzimy za chwilę."""
    try:
        return bool(set(stan(usluga)) - set(bylo))
    except Exception:  # noqa: BLE001
        log.warning("stan podłączenia %s", usluga, exc_info=True)
        return False


def sprawdz_logowania() -> None:
    """Logowanie do poczty w przeglądarce Kamila skończone („Gotowe” w oknie albo na stronie): zapisuje skrzynkę.

    Gdy skrzynki nadal nie widać, zdanie dla człowieka zostaje w w_przegladarce i pokaże je kafelek albo strona „Połącz”.
    """
    from openkamil.pamiec import BladPamieci
    from openkamil.poczta import w_przegladarce
    from openkamil.przegladarka import na_zywo

    for id_ in w_przegladarce.czekajace():
        try:
            w_przegladarce.po_prosbie(id_, na_zywo.stan(id_))
        except BladPamieci:
            continue


# --- słowa i droga dla człowieka --------------------------------------------------------------------------------------
def nazwa(usluga: str) -> str:
    """Nazwa własna usługi („Notion”, „HubSpot”); pusty napis dla poczty, bazy i folderów."""
    if usluga in _zrodla():
        return _zrodla()[usluga].nazwa
    if usluga == OBSIDIAN:
        return "Obsidian"
    r = _aplikacja(usluga)
    return str(r.get("nazwa") or r["id"]) if r is not None else ""


def czego(usluga: str) -> Dwujezyczny | str:
    """Tytuł karty, gdy Kamil nie podał własnego: „Notion”, „skrzynka pocztowa”."""
    czym = {
        POCZTA: "skrzynka pocztowa",
        BAZA: "baza danych",
        FOLDERY: "foldery na komputerze" if sys.platform == "win32" else "foldery na Macu",
        WIEDZA: "Notion lub Confluence",
    }
    return nazwa(usluga) or dwa(czym[usluga])


def etykieta(usluga: str) -> Dwujezyczny:
    """Napis przycisku na karcie."""
    if n := nazwa(usluga):
        return dwa("Połącz {}", n)
    if usluga == POCZTA and _przegladarka():  # poczta działa na jej stronie: wystarczy się zalogować
        return dwa("Zaloguj się do poczty")
    return dwa(
        {POCZTA: "Połącz pocztę", BAZA: "Połącz bazę", WIEDZA: "Połącz Notion lub Confluence"}.get(usluga, "Połącz")
    )


def ma_przycisk(usluga: str) -> bool:
    """Foldery wskazuje się w menu ikony na pasku Maca: tam przycisk nie zaprowadzi, ale wybór i tak zauważymy."""
    return bool(usluga) and usluga != FOLDERY


def do_logowania(usluga: str) -> list[tuple[str, str]]:
    """(usługa, nazwa) tych, do których wystarczy zalogować się w przeglądarce, bez wpisywania czegokolwiek w OpenKamil."""
    from openkamil.aplikacje import rdzen

    if usluga == WIEDZA:
        return [(u.id, u.nazwa) for u in _zrodla().values()]
    r = _aplikacja(usluga)
    if usluga in _zrodla() or (r is not None and r.get("logowanie") in (rdzen.OAUTH, rdzen.OAUTH_KLIENT)):
        return [(usluga, nazwa(usluga))]
    return []


def zacznij_logowanie(usluga: str, port: int) -> str:
    """Adres strony logowania dostawcy. BladWiedzy ze zdaniem dla człowieka, gdy się nie da."""
    from openkamil import powrot_logowania
    from openkamil.aplikacje import rdzen
    from openkamil.wiedza import uslugi

    if usluga in _zrodla():
        return uslugi.zacznij(usluga, powrot_logowania.adres(port, uslugi.SCIEZKA_POWROTU))
    return rdzen.zacznij_logowanie(usluga.removeprefix(APLIKACJA), powrot_logowania.adres(port, rdzen.SCIEZKA_POWROTU))


def ekran(usluga: str) -> str:
    """Ekran aplikacji OpenKamil, na którym podłącza się tę usługę (nazwa strony ustawień w oknie)."""
    return "aplikacje" if usluga.startswith(APLIKACJA) else _EKRANY.get(usluga, "wiedza")


def brak(usluga: str) -> Brak | None:
    """Co jest nie tak i co kliknąć, gdy tej usługi nie ma."""
    from openkamil import czego_brakuje

    if usluga.startswith(APLIKACJA):
        from openkamil.aplikacje import rdzen

        r = _aplikacja(usluga) or {}
        return czego_brakuje.logowania(nazwa(usluga), klucz=r.get("logowanie") == rdzen.KLUCZ)
    if usluga in _zrodla():
        return czego_brakuje.uslugi(nazwa(usluga))
    return czego_brakuje.modulu(next((m for m, u in _MODULY.items() if u == usluga), ""))


def krok(usluga: str) -> Dwujezyczny:
    """Ta sama droga słowami, gdy przycisk nie może otworzyć aplikacji."""
    b = brak(usluga)
    return b.tu().krok if b is not None else dwa(tu("Otwórz aplikację OpenKamil."))


def nadal_brakuje(czego: str) -> Brak | None:
    """Po „Gotowe”: czego dalej nie widać (`czego`: usługa albo nazwa narzędzia). None: jest, nie da się sprawdzić albo
    usługa była podłączona już wcześniej, a człowiek zrobił w niej coś innego (np. udostępnił stronę)."""
    if not czego:
        return None
    try:
        if czego in _NAZWY or czego in _zrodla() or _aplikacja(czego) is not None:
            if czego == POCZTA:
                if _przegladarka():  # poczta działa też na swojej stronie, bez podłączonej skrzynki
                    return None
                sprawdz_logowania()
            jest = bool(stan(czego))
            return None if jest else brak(czego)
        from openkamil import narzedzia

        b = narzedzia.nadal_brakuje(czego)
        return b if b is not None and b.tu().do_podlaczenia else None
    except Exception:  # noqa: BLE001  (błąd odczytu nie zatrzyma pracy: Kamil i tak sprawdzi to sam)
        log.warning("sprawdzenie po „Gotowe”: %s", czego, exc_info=True)
        return None


def jak_uzyc(usluga: str, p: Praca | None = None) -> str:
    """Dla Kamila, gdy wraca do zadania: czego teraz użyć. Pusty napis: wystarczy narzedzia_szukaj."""
    if usluga != POCZTA:
        return ""
    from openkamil.poczta import konta, narzedzia_poczty

    return "" if konta.lista() else narzedzia_poczty.bez_skrzynki(p)
