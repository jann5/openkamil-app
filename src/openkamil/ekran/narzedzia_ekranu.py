"""Narzędzia ekranu w bramce „kamil”: Kamil obsługuje program na komputerze pracownika jak człowiek.

Odczyt (drzewo, zrzut) i zwykłe ruchy (klik, wpisanie, klawisz) działają od razu. Ostateczne działanie, czyli zapis
wysłanie, druk, zamknięcie albo usunięcie, idzie przez szkic i kliknięcie „Zatwierdź” (ekran_zatwierdz_i_zapisz dla
Cmd+S, ekran_zatwierdz_krok dla każdego innego przycisku albo skrótu). Te przyciski i skróty są zablokowane w
ekran_kliknij i ekran_klawisz, a błąd od razu mówi, którym narzędziem poprosić o zgodę.

Działa od razu na Macu i Windowsie właściciela (aplikacja OpenKamil, `openkamil serwer` u siebie); OPENKAMIL_EKRAN=0
wyłącza. System wybiera ekran/system.py. Windows nie ma zgód na czytanie okien, a jego skróty, przyciski i pliki, które
czekają na „Zatwierdź”, są w ekran/zasady_windows.py.
Kamil sam otwiera programy (ekran_otworz_program), a brak zgody macOS (Dostępność, Nagrywanie ekranu) nie kończy
zadania: Kamil robi to, co się da bez niej, a o zgodę prosi właściciela raz (ekran_popros_o_zgode, dostepy.py).
Pliki: z katalogu domowego właściciela albo z katalogów z OPENKAMIL_EKRAN_KATALOGI.

Tylko zlecenia właściciela. Kolega z kanału nie steruje komputerem właściciela: w aplikacji jego zlecenia idą na jego
własne konto AI, a o resztę prosi właściciela (on decyduje i sam zleca Kamilowi).
"""

from __future__ import annotations

import contextlib
import functools
import hmac
import os
import re
import secrets
import shlex
import signal
import subprocess  # noqa: S404 - tylko typy błędów z mac.py i zgody_mac.py
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from openkamil import czekanie_na_system, dostepy, wlasna_karta, zgody
from openkamil.config import ustawienia
from openkamil.dwa_teksty import BladDzialania
from openkamil.ekran import cel, dostepy_mac, karta_polecenia, skrypt_z_pliku, skutek_polecenia, system, tlo
from openkamil.ekran import zasady_windows as zw
from openkamil.ekran import zgody_mac as zm
from openkamil.ekran.odczyt_maca import tylko_odczyt
from openkamil.ekran.wezel import CzlowiekMusi
from openkamil.jezyk_okna import Dwujezyczny, dwa, polacz, wersja, z_przekladem
from openkamil.pamiec import WLASCICIEL, BladPamieci
from openkamil.przegladarka import strona as strona_www
from openkamil.przegladarka import zakup
from openkamil.siec_firmowa import dla_polecen, ukryj
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from collections.abc import Callable

    from openkamil.narzedzia import Narzedzie, Praca

# Skróty z „ostatecznym” skutkiem: tylko przez szkic do zgody.
MAX_WEZLOW_SZUKAJ = 2000  # ekran_drzewo z szukaj: czytamy szerzej, do wyniku idą tylko pasujące
ZAKAZANE_SKROTY = {
    "cmd+s",
    "cmd+shift+s",
    "cmd+alt+s",
    "cmd+p",
    "cmd+q",
    "cmd+w",
    "cmd+enter",
    "cmd+return",
    "cmd+shift+d",
    "cmd+e",
    "cmd+shift+e",
    "cmd+backspace",
    "cmd+delete",
    *(NA_STALE := {f"cmd+{m}+{k}" for m in ("alt", "shift", "alt+shift") for k in ("backspace", "delete")}),
}
# Przyciski i pozycje menu z „ostatecznym” skutkiem: kliknąć je może tylko człowiek albo zapis po zgodzie.
OSTATECZNE = re.compile(
    r"^\W*(save|save as|zapisz|zapisz jako|send|wyślij|wyslij|print|drukuj|export|eksportuj|"
    r"export directly as pdf|delete|usuń|usun|quit|zakończ|"
    r"(?:move|przenieś|przenies|empty|opróżnij|oproznij)\b.{0,60}\b(?:trash|bin|kosza?))\b",  # to samo co ⌘⌫
    re.I,
)
# Zakup, wysłanie albo umowę w dowolnym programie, także w przeglądarce człowieka, poznaje ta sama lista, co na stronach
# (strona.py). Patrzymy tylko na to, co się naciska: plik „zamów catering.docx” w Finderze to nie przycisk.
_NACISKANE = ("Button", "Link", "MenuItem", "StaticText")
MAX_NAPIS = 40  # dłuższy tekst to zdanie albo temat maila, a nie napis na przycisku
# Enter, który wysyła wiadomość człowiekowi, poznajemy po rodzaju programu i pola, nie po nazwie programu.
_PISZACE = ("", "TextArea", "TextField", "ComboBox", "WebArea", "Group", "Window")  # pole tekstowe albo nie wiadomo
_WYSLIJ = re.compile(r"^\W*(send|wyślij|wyslij)\b", re.I)
_POLE_WIADOMOSCI = re.compile(r"\b(message|wiadomoś\w*|wiadomosc\w*|reply|chat|czacie)\b", re.I)
_POLE_SZUKANIA = re.compile(
    r"^\W*(search|szukaj|wyszuk|find|znajdź|filtr|address and search|adres i wyszuk)|\b(address bar|pasek adresu)\b",
    re.I,
)
_blokada = threading.Lock()


def wlaczone() -> bool:
    """Mac człowieka (nie nasz hosting ani kontener) i ekran nie wyłączony ustawieniem."""
    if sys.platform != "darwin" or not bool(getattr(ustawienia(), "ekran", True)):
        return False
    from openkamil.rozmowa.spoznienie import na_komputerze

    return na_komputerze()


def na_komputerze_czlowieka() -> bool:
    """Komputer człowieka, Mac albo Windows: wspólne narzędzia ekranu. `wlaczone` to tylko Mac."""
    return wlaczone() or system.na_windowsie()


def _tu(mac: str, windows: str) -> str:
    """Ten sam tekst w słowach systemu, na którym pracuje Kamil."""
    return windows if system.windows() else mac


def wlasciciela(p: Praca) -> bool:
    """Komputer słucha właściciela: zlecenie jego (aplikacja, jego wiadomość w Slacku albo Teams), nie przegląd."""
    return p.gdzie.osoba == WLASCICIEL and not p.przeglad


def _katalogi() -> list[Path]:
    """Katalogi z plikami dla Kamila: z OPENKAMIL_EKRAN_KATALOGI; bez nich to, co właściciel wybrał w menu „Pliki na
    Macu” (domyślnie jego katalog domowy), a poza aplikacją katalog domowy. Na Windowsie także Dokumenty, Pulpit i
    Pobrane, gdy leżą poza nim (OneDrive, drugi dysk)."""
    u = ustawienia()
    k = [Path(x).expanduser().resolve() for x in (u.ekran_katalogi or "").split(_tu(":", ";")) if x.strip()]
    if k:
        return k
    if u.dysk_foldery:
        from openkamil import dysk

        return [f.resolve() for f in dysk.foldery()]
    dom = Path.home().resolve()
    return [dom, *(f for f in _foldery_czlowieka() if not f.is_relative_to(dom))]


def _foldery_czlowieka() -> list[Path]:
    if not system.windows():
        return []
    with contextlib.suppress(BladPamieci, RuntimeError, OSError):
        return [f.resolve() for f in _mac().foldery_czlowieka()]
    return []


BEZ_ZGADYWANIA = (
    "Gdy i to zawiedzie, napisz człowiekowi dokładnie ten błąd, bez zgadywania przyczyny i bez rad o aktualizacji czy "
    "ponownym uruchomieniu."
)


def _dostepy() -> dict[str, dostepy.Dostep]:
    """Zgody systemu, o które prosi ekran_popros_o_zgode."""
    return {k: d for k, d in (dostepy.systemowe() or dostepy_mac.wszystkie()).items() if d.na_stale}


def _brakuje(zgoda: str) -> bool:
    """Zgody na pewno nie ma. Gdy macOS nie odpowiedział, próbujemy: działanie samo pokaże, czy się da."""
    if system.windows():
        return False  # Windows nie ma takich zgód
    jest = zm.stan(zgoda)
    if jest and not dostepy.odmawia(zgoda):
        dostepy.dziala(zgoda, ze_sprawdzenia=True)
    return jest is False


def _zadzialala(zgoda: str) -> None:
    """Coś, co wymaga tej zgody, właśnie się udało: to pewniejsze niż odpowiedź systemu."""
    if not system.windows():
        dostepy.dziala(zgoda)


def brak_zgody(zgoda: str) -> Dwujezyczny:
    """Zdania z nazwą narzędzia są dla modelu, na kartę nie trafiają (dwa_teksty.bez_wskazowek)."""
    d = dostepy_mac.dostep(zgoda)
    dalej = dostepy.co_dalej(d)
    if d.najpierw is not None:
        return z_przekladem(
            f"brak zgody macOS „{d.nazwa}” dla OpenKamil, potrzebnej, żeby {d.po_co}. {d.najpierw} {dalej}",
            f"OpenKamil doesn’t have the macOS permission “{d.nazwa.en}”, which it needs to {d.po_co.en}. {d.najpierw.en} "
            f"{dalej.en}",
        )
    return z_przekladem(
        f"brak zgody macOS „{d.nazwa}” dla OpenKamil, potrzebnej, żeby {d.po_co}. {dalej}",
        f"OpenKamil doesn’t have the macOS permission “{d.nazwa.en}”, which it needs to {d.po_co.en}. On the Mac where "
        f"Kamil runs, open {d.gdzie.en}. {dalej.en}",
    )


def _wymagaj(zgoda: str) -> None:
    if _brakuje(zgoda):
        raise BladPamieci(brak_zgody(zgoda))


_CO = {
    "_drzewo": "Odczyt okna",
    "_zrzut": "Zrzut",
    "_kliknij": "Kliknięcie",
    "_wpisz": "Wpisanie",
    "_wybierz_plik": "Wybór pliku",
    "_klawisz": "Klawisz",
    "_otworz": "Otwarcie pliku",
    "_otworz_program": "Otwarcie programu",
    "_popros_o_zgode": "Prośba o zgodę",
    "_zapisz": "Zapis",
    "_krok": "Ostatni krok",
    # narzedzia_okien.py
    "_okna": "Spis okien",
    "_okno": "Układanie okna",
    "_menu": "Menu programu",
    "_przeciagnij": "Przeciąganie",
    "_kroki": "Kilka kroków naraz",
    "_nagraj": "Nagranie",
}


def _co_dalej(f: Callable[[Praca, dict], Any]) -> Callable[[Praca, dict], Any]:
    """Błąd programu na ekranie (macOS, screencapture, open) jako zwykły tekst z następnym krokiem, nie „błąd po stronie
    OpenKamil”, po którym model zgaduje przyczynę."""

    @functools.wraps(f)
    def opakowane(p: Praca, a: dict) -> Any:  # noqa: ANN401
        try:
            return f(p, a)
        except BladPamieci:
            raise
        except CzlowiekMusi as e:
            raise BladPamieci(f"{_CO.get(f.__name__, 'Działanie')} na ekranie nie wyszło: {e}.") from e
        except (RuntimeError, OSError, subprocess.SubprocessError) as e:  # BladEkranu to RuntimeError
            powod = str(e) or type(e).__name__
            if isinstance(e, subprocess.TimeoutExpired):
                powod = "program nie odpowiedział na czas"
            raise BladPamieci(
                f"{_CO.get(f.__name__, 'Działanie')} na ekranie nie wyszło ({powod}). Zrób ekran_drzewo i "
                "spróbuj raz jeszcze inną drogą: element z drzewa zamiast punktu, klawiatura (ekran_klawisz) albo "
                f"inny przycisk, który robi to samo. {BEZ_ZGADYWANIA}"
            ) from e

    return opakowane


def _mac():  # noqa: ANN202 - ekran tego systemu; import dopiero tutaj (pyobjc na Macu, comtypes na Windowsie)
    try:
        return system.modul()
    except ImportError as e:
        raise BladPamieci(
            f"w tej instalacji OpenKamil brakuje modułu ekranu ({e.name or e}). Programy otworzysz dalej przez "
            "ekran_otworz_program, a pliki przez ekran_otworz. Napisz właścicielowi jednym zdaniem, że czytanie okien i "
            "klikanie wróci po aktualizacji aplikacji OpenKamil (menu ikony OpenKamil › Sprawdź aktualizacje; "
            "z wiersza poleceń: uv sync)."
        ) from e


def _programy() -> Any:  # noqa: ANN401
    return system.programy_komputera()


def _drzewo(p: Praca, a: dict) -> str:
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    okno = {}
    if (w := cel.system(mac)) is not None:
        from openkamil.ekran import reka

        pid, el = reka.do_odczytu(p, mac, w, a)
        okno = {"okno": el} if el is not None else {}
    else:
        pid = mac.pid_aplikacji(a["aplikacja"]) if a.get("aplikacja") else None
        if system.windows() and a.get("aplikacja") and pid is None:
            raise BladPamieci(
                f"program „{a['aplikacja']}” nie ma teraz otwartego okna. Otwarte okna: "
                f"{', '.join(mac.otwarte_okna()[:20]) or 'żadne'}. Otwórz go przez ekran_otworz_program albo podaj nazwę z "
                "tej listy."
            )
    szukaj = (a.get("szukaj") or "").casefold().strip()
    # Z szukaj czytamy więcej elementów: szukane bywa daleko w dużym oknie, a do wyniku idą tylko pasujące.
    tekst, wezly = mac.drzewo(pid, **({"maks": MAX_WEZLOW_SZUKAJ} if szukaj else {}), **okno)
    _zadzialala(zm.DOSTEPNOSC)
    with _blokada:
        p.wezly_ekranu = wezly
    linie = tekst.splitlines()
    if szukaj:
        tekst = "\n".join([linie[0]] + [x for x in linie[1:] if szukaj in x.casefold()]) or tekst
    if w is not None and (przod := w.z_przodu())[0] != pid:
        tekst += f"\nTen program pracuje w tle; człowiek ma teraz z przodu: {przod[1]}."
    if "(ucięte" in linie[0]:
        tekst += (
            "\nOkno ma więcej elementów niż pokazano. Dalej: ekran_drzewo z szukaj (nazwa przycisku, pola albo tekstu), "
            "przewiń okno (ekran_klawisz pagedown) i odczytaj jeszcze raz, albo zobacz całość na ekran_zrzut."
        )
    return tekst


def _zrzut(p: Praca, a: dict) -> tuple[str, bytes]:
    if _brakuje(zm.NAGRYWANIE):
        raise BladPamieci(
            "zrzut ekranu wymaga zgody, której nie ma. Zwykle wystarczy ekran_drzewo: czyta okno programu (elementy, nazwy, wartości, "
            f"położenie). Gdy potrzebny jest sam obraz (wykres, obrazek): {brak_zgody(zm.NAGRYWANIE)}"
        )
    mac = _mac()
    if (w := cel.system(mac)) is not None:
        from openkamil.ekran import reka

        return reka.zrzut(p, mac, w, a)
    sc = Path(ustawienia().katalog_danych) / "ekran" / f"zrzut-{int(time.time() * 1000)}.png"
    try:
        opis = _opis_zrzutu(mac.ekran_zrzutu()) if system.windows() else "Zrzut całego ekranu (1280 px szerokości)."
        mac.zrzut(sc, SZEROKOSC_ZRZUTU)
        dane = sc.read_bytes()
        _zadzialala(zm.NAGRYWANIE)
    except (OSError, subprocess.SubprocessError) as e:
        raise BladPamieci(
            f"zrzut ekranu się nie udał ({e}). Pracuj dalej bez niego: ekran_drzewo czyta okno programu (elementy, "
            f"nazwy, wartości, położenie). {_tu('Gdy macOS pyta o zgodę: ekran_popros_o_zgode z zgoda=nagrywanie. ', '')}"
            f"{BEZ_ZGADYWANIA}"
        ) from e
    finally:
        sc.unlink(missing_ok=True)
    return opis, dane


SZEROKOSC_ZRZUTU = 1280


def _opis_zrzutu(ekran: tuple[int, int, int, int]) -> str:
    """Zrzut jest zmniejszony i pokazuje jeden z ekranów, a klik idzie we współrzędne całego pulpitu."""
    x, y, szer, wys = ekran
    skala = max(1.0, szer / SZEROKOSC_ZRZUTU)
    opis = f"Zrzut ekranu, na którym jest okno z przodu ({szer}×{wys} px, tu {round(szer / skala)} px szerokości). "
    if (x, y, skala) == (0, 0, 1.0):
        return opis + "Punkt ze zrzutu podaj w ekran_kliknij bez przeliczania."
    return opis + (
        f"Punkt ze zrzutu przelicz do ekran_kliknij: x = {x} + {skala:.4g}·x ze zrzutu, y = {y} + {skala:.4g}·y ze zrzutu. "
        "Pewniejszy jest numer elementu z ekran_drzewo."
    )


def _wezel(p: Praca, nr: int):  # noqa: ANN202
    with _blokada:
        wezly = p.wezly_ekranu
    w = next((x for x in wezly if x.nr == nr), None)
    if w is None:
        raise BladPamieci(f"nie ma elementu [{nr}] w ostatnim odczycie; najpierw ekran_drzewo")
    return w


def _napis(rola: str, nazwa: str, wartosc: str) -> str:
    """Napis na przycisku. W oknie przeglądarki kliknięcie trafia często w sam tekst przycisku, a ten nie ma nazwy."""
    return nazwa or (wartosc if rola == "StaticText" and len(wartosc) <= MAX_NAPIS else "")


def _rozmawia(prog: dict) -> bool:
    """Komunikator: kategoria społecznościowa albo program do pracy, który dzwoni (mikrofon i kamera)."""
    return prog["kategoria"] == "social-networking" or (
        prog["kategoria"] in ("business", "productivity") and prog["rozmowy"]
    )


def _enter_wysyla(mac: Any, f: dict) -> bool:
    """Czy Enter w miejscu kursora wysłałby wiadomość człowiekowi."""
    rola, nazwa = f.get("rola") or "", f.get("nazwa") or ""
    if rola not in _PISZACE or f.get("podrola") == "SearchField" or _POLE_SZUKANIA.search(nazwa):
        return False  # wyszukiwarka, komórka arkusza, lista albo przycisk
    pid = f.get("pid")  # program, w którym Kamil pracuje w tle; bez niego ten z przodu
    prog = mac.program_z_przodu(pid) if pid else mac.program_z_przodu()
    if _rozmawia(prog):
        return True
    # W poczcie Enter to nowa linia albo wybór adresu, w edytorze kodu i terminalu to zwykła praca.
    if "mailto" in prog["schematy"] or prog["kategoria"] == "developer-tools":
        return False
    if rola in ("TextArea", "TextField") and _POLE_WIADOMOSCI.search(nazwa):  # czat w przeglądarce
        return True
    if prog["kategoria"] == "utilities":
        return False
    _, wezly = mac.drzewo(pid)
    return any(w.rola in ("Button", "Link") and _WYSLIJ.match(w.nazwa or "") for w in wezly)


def _jak_poprosic(co_robi: str | None) -> str:
    """Dalszy ciąg błędu przy ostatecznym kroku. Zakup zawsze potwierdza przycisk na karcie z kwotą."""
    if co_robi == zgody.PLATNOSC:
        return "aplikacja i co (co kupujesz i za ile łącznie, z dostawą): człowiek dostanie kartę z „Zatwierdź”"
    if co_robi == zgody.USUN:
        return "aplikacja i co (co dokładnie zniknie, z nazwą): zlecone usunięcie idzie od razu, inne czeka na kartę"
    return "aplikacja i co: zlecony krok idzie od razu"


def _po_co_karta(skrot: str) -> str:
    return (
        f"Wywołaj ekran_zatwierdz_krok z skrot={skrot}, aplikacja, komu i co (do kogo i treść słowo w słowo). Gdy "
        "człowiek sam kazał to wysłać, podaj jego słowa w zgoda_czlowieka, wtedy pójdzie od razu."
    )


def _przed_enterem(mac: Any, f: dict) -> str:
    """Czemu Enter teraz potrzebuje zgody i jak o nią poprosić; pusty tekst: zwykły Enter."""
    if _enter_wysyla(mac, f):
        return (
            "Enter tutaj wysłałby wiadomość. " + _po_co_karta("enter") + " Nową linię bez wysyłania wstaw jako \\n w "
            "środku tekstu w ekran_wpisz; pozycję z listy wybierz kliknięciem."
        )
    domyslny = f.get("domyslny") or ""
    if f.get("rola") != "TextArea" and _ostateczny(domyslny):
        return (
            f"Enter w tym okienku naciska „{domyslny}”, czyli ostateczny krok. Wywołaj ekran_zatwierdz_krok z "
            f"przycisk=„{domyslny}”, {_jak_poprosic(strona_www.skutek(domyslny))}."
        )
    if guziki := zw.nieznany_enter(f):
        return (
            f"Enter może w tym oknie nacisnąć jeden z przycisków ({', '.join(f'„{n}”' for n in guziki[:12])}), a program "
            "nie mówi który. Do następnego pola przejdź przez tab, a przycisk naciśnij wprost przez ekran_kliknij "
            "(ostateczny przez ekran_zatwierdz_krok z przycisk). Gdy musi być Enter: ekran_zatwierdz_krok z skrot=enter, "
            "aplikacja i co, człowiek zatwierdzi go jednym kliknięciem."
        )
    return ""


def _uruchomi(mac: Any, wpisane: str = "", rola: str = "", okno: int = 0) -> str:
    """Windows: czemu Enter, przycisk albo pozycja w tym miejscu uruchomiłyby polecenie bez karty. Pusto: można."""
    if not system.windows() or (teksty := mac.do_uruchomienia(rola, okno)) is None:
        return ""
    return zw.uruchomi([wpisane, *teksty])


_URUCHAMIANE = ("Button", "ListItem", "Link", "MenuItem")


def _nie_uruchamia(mac: Any, napis: str, rola: str, okno: int = 0) -> None:
    if rola in _URUCHAMIANE and (powod := _uruchomi(mac, napis if rola == "ListItem" else "", rola, okno)):
        raise BladPamieci(powod)


def _ostateczny(nazwa: str) -> bool:
    return bool(
        OSTATECZNE.match(nazwa or "") or strona_www.ostateczny(nazwa) or (system.windows() and zw.ostateczny(nazwa))
    )


def _nie_wlasna_karta(mac: Any, napis: str, ramka: Any, pid: int | None = None) -> None:
    """Błąd, gdy w tym miejscu okna leży karta zgody samego Kamila. Okno czyta tylko wtedy, gdy jakaś karta czeka."""
    if karty := wlasna_karta.czekajace():
        wlasna_karta.w_programie(mac.drzewo(pid)[1], napis, ramka, karty=karty)


def _klawisz_nie_na_karcie(mac: Any, skrot: str, fokus: Callable[[], dict]) -> None:
    """Zatwierdzony Enter albo spacja też nie naciska przycisku na karcie zgody samego Kamila."""
    if skrot.split("+")[-1] in (*_ENTER, "spacja", "space"):
        f = fokus()
        if f.get("rola") not in ("TextArea", "TextField", "ComboBox"):
            _nie_wlasna_karta(mac, f.get("nazwa") or "", f.get("ramka"), f.get("pid"))


def _sprawdz_przycisk(mac: Any, f: dict) -> None:
    """Spacja i Enter na przycisku, do którego doszło się tabulatorem, to to samo co kliknięcie."""
    if f.get("rola") not in ("TextArea", "TextField", "ComboBox"):
        _nie_wlasna_karta(mac, f.get("nazwa") or "", f.get("ramka"), f.get("pid"))
        _sprawdz_cel(False, f.get("nazwa") or "", f.get("rola") or "")


def _sprawdz_cel(haslo: bool, nazwa: str, rola: str = "") -> None:
    if haslo:
        raise BladPamieci("pól haseł Kamil nie obsługuje; poproś człowieka")
    if OSTATECZNE.match(nazwa or "") or (rola in _NACISKANE and _ostateczny(nazwa)):
        raise BladPamieci(
            f"„{nazwa}” to ostateczny krok (zapis, wysłanie, zakup, druk, usunięcie). Wywołaj ekran_zatwierdz_krok z "
            f"przycisk=„{nazwa}”, {_jak_poprosic(strona_www.skutek(nazwa))}, a Kamil sam go kliknie."
        )


def _kliknij(p: Praca, a: dict) -> str:
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    if (okna := cel.system(mac)) is not None:
        from openkamil.ekran import reka

        return reka.kliknij(p, mac, okna, a)
    if a.get("nr") is not None:
        w = _wezel(p, a["nr"])
        napis = _napis(w.rola, w.nazwa, w.wartosc)
        with _blokada:
            wezly = p.wezly_ekranu
        wlasna_karta.w_programie(wezly, napis, getattr(w, "ramka", None))
        _sprawdz_cel(w.haslo, napis, w.rola)
        _nie_uruchamia(mac, napis, w.rola, getattr(getattr(w, "el", None), "okno", 0))
        wynik = mac.kliknij_wezel(w)
    elif a.get("x") is not None and a.get("y") is not None:
        el = mac.element_w_punkcie(float(a["x"]), float(a["y"])) or {}
        rola = el.get("rola") or ""
        napis = _napis(rola, el.get("nazwa") or "", el.get("wartosc") or "")
        _nie_wlasna_karta(mac, napis, (float(a["x"]), float(a["y"]), 0.0, 0.0), el.get("pid"))
        _sprawdz_cel(bool(el.get("haslo")), napis, rola)
        _nie_uruchamia(mac, napis, rola, el.get("hwnd") or 0)
        mac.kliknij(float(a["x"]), float(a["y"]))
        wynik = f"kliknięto w punkt ({a['x']},{a['y']})"
    else:
        raise BladPamieci("podaj nr elementu z ekran_drzewo albo x i y")
    time.sleep(0.4)
    return wynik + ". Sprawdź efekt przez ekran_drzewo."


def _wpisz(p: Praca, a: dict) -> str:
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    if (w := cel.system(mac)) is not None:
        from openkamil.ekran import reka

        return reka.wpisz(p, mac, w, a, lambda b: _z_klawiatury(mac, b))
    return _z_klawiatury(mac, a)


def _z_klawiatury(mac: Any, a: dict) -> str:
    f = mac.fokus()
    if f.get("haslo"):
        raise BladPamieci("kursor stoi w polu hasła; Kamil nie wpisuje haseł, poproś człowieka")
    # "\r" i Enter z klawiatury numerycznej wpisane jako znak też działają jak Enter.
    tekst = a["tekst"].replace("\r\n", "\n").replace("\r", "\n").replace("\x03", "\n")
    if any(c in tekst for c in " \t\n"):
        _sprawdz_przycisk(mac, f)
    if system.windows() and tekst[:1] not in ("\t", "\n") and (powod := zw.litera_naciska(f)):
        raise BladPamieci(powod)
    if "\n" in tekst and _enter_wysyla(mac, f):
        # W rozmowie nie naciskamy Entera: tekst wklejony zachowuje nowe linie i niczego nie wysyła.
        tresc = tekst.rstrip("\n")
        if "\n" in tresc:
            mac.wklej(tresc)
        elif tresc:
            mac.wpisz(tresc)
        time.sleep(0.3)
        if tresc == tekst:
            return f"wpisano {len(tresc)} znaków"
        return f"Wpisane {len(tresc)} znaków, ale NIE wysłane. " + _po_co_karta("enter")
    wpisane, sprawdzone = 0, None
    czesci = [x for x in re.split(r"([\n\t])", tekst) if x]
    for i, czesc in enumerate(czesci):
        if czesc == "\n" or ((" " in czesc or (system.windows() and czesc != "\t")) and "\t" in czesci[:i]):
            f = mac.fokus()  # po wpisaniu albo Tabie kursor może stać gdzie indziej
            _sprawdz_przycisk(mac, f)
            if system.windows() and czesc != "\n" and (powod := zw.litera_naciska(f)):
                return f"Wpisane {wpisane} znaków, reszty nie wpisałem: {powod}"
            gdzie = (f.get("rola"), f.get("nazwa"), f.get("domyslny"), tuple(f.get("nieznany") or ()))
            if czesc == "\n" and (powod := _uruchomi(mac, czesci[i - 1] if i else "")):
                return f"Wpisane {wpisane} znaków, Entera nie nacisnąłem. {powod}"
            if czesc == "\n" and gdzie != sprawdzone:
                if powod := _przed_enterem(mac, f):
                    return f"Wpisane {wpisane} znaków, Entera nie nacisnąłem. {powod}"
                sprawdzone = gdzie
        mac.wpisz(czesc)
        wpisane += len(czesc)
    time.sleep(0.3)
    return f"wpisano {len(a['tekst'])} znaków"


_ENTER = ("enter", "return")


def _sprawdz_klawisz(mac: Any, skrot: str, fokus: Callable[[], dict]) -> None:
    """Enter i spacja w miejscu kursora mogą wysłać wiadomość albo nacisnąć ostateczny przycisk."""
    enter = skrot.split("+")[-1] in _ENTER or skrot.replace("control", "ctrl") in ("ctrl+m", "ctrl+j")
    if enter or skrot in ("spacja", "space"):
        f = fokus()
        if enter and (powod := _przed_enterem(mac, f)):
            raise BladPamieci(powod)
        _sprawdz_przycisk(mac, f)
        if powod := _uruchomi(mac) if enter else _uruchomi(mac, rola="Button") if f.get("rola") == "Button" else "":
            raise BladPamieci(powod)


def _sprawdz_skrot_windows(skrot: str) -> None:
    """Skróty Windowsa z ostatecznym skutkiem. Czyta okno tylko wtedy, gdy skutek zależy od tego, co w nim jest."""
    if powod := zw.niemozliwy(skrot):
        raise BladPamieci(powod)
    if skrot in zw.OSTATECZNE_SKROTY:
        dalej = "ekran_zatwierdz_i_zapisz" if skrot == zw.ZAPIS else "ekran_zatwierdz_krok"
        raise BladPamieci(
            f"{skrot} to ostateczny krok (zapis, druk, usunięcie, zamknięcie). Wywołaj {dalej} (skrot={skrot}, "
            "aplikacja, co): człowiek zatwierdzi go jednym kliknięciem, a Kamil sam go naciśnie."
        )
    ekran, *mody, klawisz = _mac(), *skrot.split("+")
    if skrot in zw.WYSYLKI and zw.wysyla(skrot, ekran.program_z_przodu()):
        raise BladPamieci(f"{skrot} tutaj wysłałby wiadomość. " + _po_co_karta(skrot))
    if klawisz in ("delete", "d") or (len(klawisz) == 1 and mody in ([], ["shift"])):
        f = ekran.fokus()
        if powod := zw.usuwa_pozycje(skrot, f) or ("" if mody not in ([], ["shift"]) else zw.litera_naciska(f)):
            raise BladPamieci(powod)
    if len(klawisz) == 1 and "alt" in mody and "ctrl" not in mody:
        for w in zw.pod_litera(skrot, ekran.drzewo(None)[1]):
            _sprawdz_cel(False, w.nazwa, w.rola)


def _klawisz(p: Praca, a: dict) -> str:
    if system.windows():
        a = a | {"skrot": zw.skrot(a["skrot"])}
        _sprawdz_skrot_windows(a["skrot"])
    skrot = "+".join(x.strip().lower() for x in a["skrot"].split("+"))
    if skrot.replace("command", "cmd") in ZAKAZANE_SKROTY:
        dalej = "ekran_zatwierdz_i_zapisz" if skrot.replace("command", "cmd") == "cmd+s" else "ekran_zatwierdz_krok"
        raise BladPamieci(
            f"{skrot} to ostateczny krok (zapis, druk, wysłanie, zamknięcie). Wywołaj {dalej} (skrot={skrot}, "
            "aplikacja, co): Kamil naciśnie go sam, a karta przyjdzie tylko wtedy, gdy trzeba o to zapytać."
        )
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()

    def z_klawiatury() -> str:
        _sprawdz_klawisz(mac, skrot, mac.fokus)
        mac.klawisz(skrot)
        time.sleep(0.3)
        return f"naciśnięto {skrot}"

    if (w := cel.system(mac)) is not None:
        from openkamil.ekran import reka

        return reka.klawisz(p, mac, w, a, skrot, z_klawiatury)
    return z_klawiatury()


# Okno „Otwórz / Wybierz plik” w programie na Macu (NSOpenPanel) ma przycisk w rodzaju „Otwórz” albo „Wybierz”.
_OKNO_PLIKU = re.compile(
    r"\b(otwórz|otworz|open|wybierz|choose|dołącz|dolacz|attach|załącz|zalacz|insert|wstaw)\b", re.I
)


_ANULUJ = re.compile(r"^\W*(cancel|anuluj)\b", re.I)


def _plik_do_okna(p: Praca, nazwa: str) -> Path:
    """Plik, który Kamil może wskazać w oknie wyboru pliku: z tego zlecenia (wątek, zrobione przez Kamila, Pobrane/Kamil)
    albo z katalogów, które człowiek udostępnił Kamilowi na ekranie. Nic innego z dysku."""
    from openkamil.przegladarka.narzedzia_przegladarki import _pliki_z, pobrane_kamila

    szukana = Path(str(nazwa).strip())
    if szukana.is_absolute():
        try:
            return _sciezka({"sciezka": str(szukana)})
        except BladPamieci:
            pass
    pliki = _pliki_z(list(p.katalogi()))
    for f in pliki:
        if f.name.casefold() == szukana.name.casefold():
            return f
    # Plik otworzy okno programu, więc wystarczy wiedzieć, że jest: do folderu, o który pyta macOS, nie zaglądamy.
    with contextlib.suppress(OSError):
        if (f := pobrane_kamila() / szukana.name).is_file() and not f.is_symlink():
            return f
    try:
        return _sciezka({"sciezka": szukana.name})
    except BladPamieci:
        if czekanie_na_system.wpuszcza(pobrane_kamila()):
            pliki += _pliki_z([pobrane_kamila()])
        dostepne = ", ".join(f"„{f.name}”" for f in pliki[:20]) or "żadnych"
        raise BladPamieci(
            f"nie ma pliku „{nazwa}” w tym zleceniu ani w katalogach udostępnionych Kamilowi. Pliki zlecenia: {dostepne}. "
            f"Podaj pełną ścieżkę pliku (np. z {_tu('Findera', 'Eksploratora')} albo z tytułu okna programu)."
        ) from None


_BRAK_OKNA_PLIKU = (
    "nie widzę okna wyboru pliku. Najpierw kliknij w programie „Dołącz”, „Załącz”, „Otwórz” albo spinacz "
    "(ekran_kliknij), a gdy okno się otworzy, wywołaj to jeszcze raz"
)


def _wybierz_plik(p: Praca, a: dict) -> str:
    """W otwartym oknie wyboru pliku dowolnego programu. Na Macu „Idź do folderu” (Cmd+Shift+G), pełna ścieżka,
    Enter (zaznacza plik), Enter (przycisk okna, np. „Otwórz”); na Windowsie pole „Nazwa pliku” i „Otwórz”."""
    plik = _plik_do_okna(p, a["plik"])
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    if system.windows():
        try:
            mac.wybierz_plik(plik)
        except mac.BrakOknaPliku:
            raise BladPamieci(_BRAK_OKNA_PLIKU) from None
        time.sleep(1.0)
        return f"Wybrano plik „{plik.name}”. Sprawdź przez ekran_drzewo, czy program go dołączył."
    from openkamil.ekran import reka

    w = cel.system(mac)
    _, wezly = mac.drzewo(cel.program(p, mac, w, a)[0] if w is not None else None)
    przyciski = [x.nazwa or "" for x in wezly if x.rola == "Button"]
    if not any(_OKNO_PLIKU.search(n) for n in przyciski) or not any(_ANULUJ.match(n) for n in przyciski):
        raise BladPamieci(_BRAK_OKNA_PLIKU)
    with reka.wierzch(p, mac, w, a):
        mac.klawisz("cmd+shift+g")
        time.sleep(0.6)
        if _POLE_WIADOMOSCI.search(mac.fokus().get("nazwa") or ""):
            raise BladPamieci("kursor stoi w polu wiadomości, nie w oknie wyboru pliku; nic nie wpisałem")
        mac.klawisz("cmd+a")
        mac.wpisz(str(plik))
        time.sleep(0.4)
        mac.klawisz("enter")
        time.sleep(0.8)
        mac.klawisz("enter")
        time.sleep(1.0)
    return f"Wybrano plik „{plik.name}”. Sprawdź przez ekran_drzewo, czy program go dołączył."


def _udostepniony(s: Path) -> None:
    """Plik w folderze, który człowiek dał Kamilowi, i nie ukryty."""
    katalogi = _katalogi()
    if not katalogi:
        from openkamil.dysk import JAK_UDOSTEPNIC

        raise BladPamieci(
            f"właściciel cofnął Kamilowi dostęp do plików na {_tu('Macu', 'tym komputerze')}. Gdy plik jest potrzebny, "
            f"napisz mu jednym zdaniem, jak go udostępnić: {_tu(JAK_UDOSTEPNIC, _JAK_UDOSTEPNIC_WINDOWS)} Albo niech doda "
            "plik w wątku."
        )
    katalog = next((k for k in katalogi if s == k or k in s.parents), None)
    if katalog is None:
        gdzie = ", ".join(str(k) for k in katalogi)
        raise BladPamieci(
            f"ten plik jest poza katalogami, które człowiek udostępnił Kamilowi ({gdzie}). Poproś właściciela, żeby "
            "przeniósł go tam albo dodał go w wątku; plik z wątku wskażesz przez ekran_wybierz_plik."
        )
    czesci = s.relative_to(katalog).parts
    if system.windows() and (powod := zw.zla_nazwa(czesci)):
        raise BladPamieci(f"{powod}. Podaj zwykłą nazwę pliku.")
    kropka = any(c.startswith(".") for c in czesci)
    if system.windows() and not kropka and zw.ukryte(katalog, czesci):
        raise BladPamieci(
            f"„{s.name}” leży w folderze ukrytym (np. AppData z ustawieniami, pocztą i hasłami programów); takich plików "
            "Kamil nie otwiera. Gdy to zwykły dokument, zapisz go w programie w Dokumentach (Plik → Zapisz jako) i weź "
            "stamtąd, a ustawienia programu zmień w jego oknie. Gdy potrzebny jest właśnie ten plik, poproś właściciela, "
            "żeby skopiował go do zwykłego folderu."
        )
    if kropka:
        raise BladPamieci(
            "to plik albo folder ukryty (np. .ssh z kluczami, ustawienia programów); takich Kamil nie otwiera. Gdy "
            "właściciel naprawdę chce, niech wskaże go sam albo skopiuje do zwykłego folderu."
        )


_JAK_UDOSTEPNIC_WINDOWS = (
    "Kliknij ikonę OpenKamil w zasobniku obok zegara (gdy jej nie widać, najpierw strzałkę ^), wejdź w „Pliki na "
    "komputerze” i dodaj folder."
)


def _sciezka(a: dict) -> Path:
    s = Path(a["sciezka"]).expanduser()
    if not s.is_absolute():  # sama nazwa z tytułu okna („zamowienia.ods”): szukamy w udostępnionych katalogach
        s = next((k / s for k in (*_katalogi(), *_foldery_czlowieka()) if (k / s).exists()), s)
    s = s.resolve()
    _udostepniony(s)
    if not s.exists():
        poczatek = s.stem[:4].casefold()
        podobne = (
            sorted(x.name for x in s.parent.iterdir() if poczatek in x.name.casefold())[:10]
            if s.parent.is_dir() and czekanie_na_system.wpuszcza(s.parent)
            else []
        )
        dalej = f" W tym folderze są podobne: {', '.join(podobne)}." if podobne else ""
        raise BladPamieci(f"nie ma pliku {s.name} ({s.parent}).{dalej}")
    return s


def _to_by_uruchomilo(s: Path, aplikacja: str | None) -> str:
    if aplikacja:
        co = f"{aplikacja} wykonałby „{s.name}” jako program, zamiast go pokazać."
    else:
        co = f"Otwarcie „{s.name}” uruchomiłoby go, zamiast pokazać (program, skrypt, dodatek albo skrót)."
    return (
        f"{co} Żeby zobaczyć albo zmienić jego treść, otwórz go w edytorze: aplikacja=Notatnik. Żeby go uruchomić, użyj "
        f"windows_polecenie: {_programy().polecenie_uruchomienia(s, aplikacja)} (właściciel zatwierdza na karcie)."
    )


def _otworz(p: Praca, a: dict) -> str:
    s, w, dawny = _sciezka(a), *_kto_z_przodu()
    wierzch = na_wierzch(a)
    aplikacja = str(a.get("aplikacja") or "").strip() or None
    if system.windows():
        if _programy().wykona_plik(s, aplikacja):
            raise BladPamieci(_to_by_uruchomilo(s, aplikacja))
        _programy().otworz_plik(s, aplikacja)
    else:
        zm.otworz_plik(s, aplikacja, w_tle=not wierzch)
    time.sleep(3)
    _cel_na(p, a.get("aplikacja") or "", tytul=s.stem)
    if wierzch:
        return f"otwarto {s.name}, okno jest z przodu.{tlo.po_wysunieciu(w, dawny)} Sprawdź je przez ekran_drzewo."
    return f"otwarto {s.name} w tle. Okno znajdziesz po tytule: ekran_drzewo z okno={s.stem}."


def na_wierzch(a: dict) -> bool:
    """Programy i pliki otwierają się za oknem człowieka. Na wierzch tylko, gdy Kamil o to wyraźnie poprosi."""
    return system.windows() or a.get("na_wierzch") is True  # na Windowsie pracy w tle jeszcze nie ma


def _kto_z_przodu() -> tuple[Any, tuple[int, str] | None]:
    with contextlib.suppress(BladPamieci):  # bez modułu ekranu program i tak się otworzy
        if (w := cel.system(_mac())) is not None:
            return w, w.z_przodu()
    return None, None


def _cel_na(p: Praca, nazwa: str, tytul: str = "") -> None:
    """Po otwarciu następny odczyt czyta ten program, a nie okno, które człowiek ma przed sobą."""
    if p is None:
        return
    s = cel.stan(p)
    s.pid, s.program, s.okno, s.punkty_z = None, "", None, None
    with contextlib.suppress(BladPamieci):  # program jeszcze się uruchamia albo nie ma modułu ekranu
        if (w := cel.system(mac := _mac())) is None:
            return
        if nazwa:
            s.ustaw(*cel.znajdz_program(mac, w, cel.nazwa_programu(nazwa)))
        elif tytul:
            o = cel.okno(w.okna(None), tytul)
            s.ustaw(o.pid, o.program, o)


def _tylko_dokument(s: Path) -> None:
    """Klucze, Biblioteka (poczta i hasła programów) i dane samego Kamila zostają zamknięte, tak jak w dysk_lista."""
    from openkamil import dysk

    katalog = next(k for k in _katalogi() if k in s.parents)
    if not all(dysk.widoczny(c) for c in s.relative_to(katalog).parts) or s.is_relative_to(
        ustawienia().katalog_danych.resolve()
    ):
        raise BladPamieci(
            f"„{s.name}” leży w ustawieniach programów albo jest kluczem; takich plików Kamil nie czyta. Gdy to "
            "zwykły dokument, zapisz go w programie w Dokumentach (Plik → Zapisz jako) i przeczytaj stamtąd."
        )


def _arkusz(_p: Praca, a: dict) -> str:
    from openkamil import pliki, rodzaje_plikow
    from openkamil.ekran.arkusz import wiersze

    s = _sciezka(a)
    if s.is_dir():
        raise BladPamieci(f"„{s.name}” to folder, nie plik; co w nim jest, pokaże dysk_lista")
    czekanie_na_system.wejdz(s)
    if rodzaje_plikow.rodzaj(s) != ".ods":  # Excel, Numbers i edytory zapisują też inne pliki niż LibreOffice
        _tylko_dokument(s)
        return f"Plik {s.name} zapisany na dysku:\n{pliki.czytaj(s)}"
    w = wiersze(s)
    return f"Plik {s.name} zapisany na dysku, {len(w)} wierszy:\n" + "\n".join(
        f"{i}: " + " | ".join("" if v is None else (f"{v:g}" if isinstance(v, float) else str(v)) for v in r)
        for i, r in enumerate(w, start=1)
    )


def _w_programie(a: dict) -> str:
    if a.get("plik"):
        return dwa("program {}, plik {}", a["aplikacja"], a["plik"])
    return dwa("program {}", a["aplikacja"])


CEL, ZASTAP = "_cel", "_zastap"  # miejsce nowego pliku i czy coś tam już było, gdy człowiek patrzył na kartę


def _cel_zapisu(tekst: str) -> Path:
    """Gdzie zapisać nowy plik: pełna ścieżka albo sama nazwa (wtedy Dokumenty), w udostępnionych folderach."""
    s = Path(tekst.strip()).expanduser()
    if not s.is_absolute():
        katalogi = _katalogi()
        dokumenty = next(iter(_foldery_czlowieka()), None)
        dostepne = dokumenty and any(dokumenty.is_relative_to(k) for k in katalogi)
        s = (dokumenty if dostepne else katalogi[0] if katalogi else Path.home()) / s
    s = s.resolve()
    _udostepniony(s)
    if s.is_dir() or not s.suffix:
        raise BladPamieci(f"podaj w sciezka nazwę pliku z rozszerzeniem, np. {s.name or 'Oferta'}.docx")
    if not s.parent.is_dir():
        raise BladPamieci(
            f"nie ma folderu {s.parent}; podaj istniejący folder albo samą nazwę pliku (trafi do Dokumentów)"
        )
    return s


def _podglad_zapisz(_p: Praca, a: dict) -> Podglad:
    co = a["co"]
    if system.windows():
        a.pop(CEL, None)
        a.pop(ZASTAP, None)
        if str(a.get("sciezka") or "").strip():
            cel = _cel_zapisu(str(a["sciezka"]))
            a[CEL], a[ZASTAP] = str(cel), cel.exists()
            zdania = [co, dwa("Plik: {}", str(cel))]
            if a[ZASTAP]:
                zdania.append(dwa("Plik o tej nazwie już tam jest i zostanie zastąpiony."))
            co = polacz(*zdania, sep="\n\n")
    return Podglad(
        f"Zapisać zmiany w programie {a['aplikacja']}",
        co,
        a.get("plik") or None,
        dokad=_w_programie(a),
    )


def _po_zgodzie(p: Praca, mac: Any, w: Any, pid: int, a: dict, skrot: str) -> None:
    """Skrót zatwierdzony na karcie: z menu programu, a gdy go tam nie ma, z klawiatury, z programem na wierzchu."""
    from openkamil.ekran import reka

    if not tlo.zwykla_droga(w, pid) and reka.z_menu(w, pid, skrot):
        return
    with tlo.na_wierzchu(p, w, pid, a["aplikacja"], po_zgodzie=True):
        mac.klawisz(skrot)
        time.sleep(0.5)


def _zapisz(p: Praca, a: dict) -> str:
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    pid = mac.pid_aplikacji(a["aplikacja"])
    if pid is None:
        raise BladPamieci(f"program {a['aplikacja']} nie jest uruchomiony")
    if system.windows():
        return _zapisz_na_windowsie(mac, a)
    if (w := cel.system(mac)) is not None:
        _po_zgodzie(p, mac, w, pid, a, "cmd+s")
    else:
        mac.otworz_aplikacje(a["aplikacja"])
        time.sleep(1.0)
        mac.klawisz("cmd+s")
    time.sleep(2.0)
    return f"Zapisano w programie {a['aplikacja']}."


def _zapisz_na_windowsie(ekran: Any, a: dict) -> str:
    if a.get(CEL):
        ekran.zapisz_jako(a["aplikacja"], a[CEL], nadpisz=bool(a.get(ZASTAP)))
        return f"Zapisano w programie {a['aplikacja']}. Plik: {a[CEL]}"
    try:
        ekran.zapisz(a["aplikacja"])
    except ekran.BrakNazwy:
        raise BladPamieci(
            f"to nowy plik i program {a['aplikacja']} pyta, gdzie go zapisać; nic nie zapisałem. Wywołaj "
            "ekran_zatwierdz_i_zapisz jeszcze raz i podaj w sciezka nazwę pliku z rozszerzeniem (trafi do Dokumentów) "
            "albo pełną ścieżkę."
        ) from None
    return f"Zapisano w programie {a['aplikacja']}."


def _skrot(tekst: str) -> str:
    if system.windows():
        return zw.skrot(tekst)
    return "+".join(x.strip().lower() for x in tekst.split("+")).replace("command", "cmd")


TYTUL_KROKU = 120
_SYMBOLE = {"ctrl": "⌃", "alt": "⌥", "shift": "⇧", "cmd": "⌘"}  # w kolejności, w jakiej pokazuje je menu Maca


def _symbole(tekst: str) -> str:
    """„cmd+shift+p” tak, jak człowiek widzi to w menu programu: ⇧⌘P, a na Windowsie Ctrl+Shift+P."""
    if system.windows():
        return zw.symbole(tekst)
    *mody, klawisz = _skrot(tekst).split("+")
    return "".join(s for m, s in _SYMBOLE.items() if m in mody) + (
        "↩" if klawisz in ("enter", "return") else klawisz.upper() if len(klawisz) == 1 else klawisz.capitalize()
    )


def _sprawdz_krok(a: dict) -> None:
    przycisk, skrot = (a.get("przycisk") or "").strip(), (a.get("skrot") or "").strip()
    if bool(przycisk) == bool(skrot):
        raise BladPamieci(
            "podaj albo przycisk (nazwa przycisku lub pozycji menu z ekran_drzewo, np. „Wyślij”), albo skrot "
            f"(np. {_tu('cmd+enter, cmd+p', 'ctrl+enter, ctrl+p')}), jedno z dwóch"
        )


def _tekst_okna(aplikacja: str) -> str:
    """Napisy z okna programu, bez przycisków. Pusto, gdy nie da się go teraz odczytać."""
    with contextlib.suppress(Exception):  # to tylko pomoc w ocenie i kwota na karcie; krok i tak czeka na zgodę
        mac = _mac()
        if (pid := mac.pid_aplikacji(aplikacja)) is not None:
            _, wezly = mac.drzewo(pid)
            napisy = (w.nazwa or w.wartosc for w in wezly if w.rola not in ("Button", "MenuItem", "Window"))
            return "\n".join(n for n in napisy if n)
    return ""


OKIENKO = 600  # tyle znaków ma najwyżej okienko z pytaniem („Na pewno usunąć?”); więcej to zwykłe okno programu


def _skutek_kroku(a: dict) -> tuple[str | None, str, str]:
    """Czy krok kupuje, płaci albo trwale usuwa: ta sama ocena, co na stronach. Oddaje też okienko i tekst okna."""
    nazwa, skrot, co = (str(a.get(k) or "").strip() for k in ("przycisk", "skrot", "co"))
    nazwa = cel.ostatnia_z_menu(nazwa)
    if skrot and _skrot(skrot) in (zw.NA_STALE if system.windows() else NA_STALE):
        return zgody.USUN, "", ""
    if skrot and _skrot(skrot).split("+")[-1] in ("enter", "return", "spacja", "space"):
        with contextlib.suppress(Exception):  # Enter naciska przycisk domyślny okienka
            mac = _mac()
            w = cel.system(mac)
            pid = mac.pid_aplikacji(a.get("aplikacja") or "") if w is not None else None
            f = w.fokus(pid) if pid is not None else mac.fokus()
            nazwa = f.get("domyslny") or (f.get("nazwa") if f.get("rola") in _NACISKANE else "") or ""
            if guziki := [] if nazwa else zw.nieznany_enter(f):  # nie wiadomo który: liczy się najpoważniejszy
                nazwa = next((n for n in guziki if strona_www.skutek(n, co=co)), "")
    if str(a.get("komu") or "").strip() and (not nazwa or _WYSLIJ.match(nazwa)) and not strona_www.skutek(nazwa, co=co):
        return None, "", ""  # wiadomość: rozmowa w oknie może być o zakupach
    tekst = _tekst_okna(a.get("aplikacja") or "")
    okienko, okno = (tekst, "") if len(tekst) <= OKIENKO else ("", tekst)
    return strona_www.skutek(nazwa, okienko, okno, co=co), okienko, okno


def _dzialanie_krok(p: Praca, a: dict) -> zgody.Dzialanie | None:
    """Zakup, płatność i trwałe usunięcie: rodzaj, o który Kamil pyta zawsze (zgody.ZAWSZE_PYTAJ)."""
    rodzaj = a[SKUTEK] if SKUTEK in a else _skutek_kroku(a)[0]
    if not rodzaj:
        return None
    co = str(a.get("co") or "")
    return zgody.Dzialanie(p.zlecajacy, rodzaj, (), co, narzedzie="ekran_zatwierdz_krok", tytul=co[:80])


# Tak nazywa się każda rzecz, więc „usuń ten plik” nie mówi jeszcze, który zniknie na stałe.
_OGOLNE = frozenset(
    "plik pliku pliki plików folder folderu foldery stałe zawsze kosz kosza koszu file files permanently forever the "
    "this ten tego jeden wybrany wybrane zaznaczony zaznaczone okno oknie program programie finder element elementy".split()
)


def _skutek_dla_zgody(_p: Praca, a: dict) -> zgody.Skutek:
    """Wiadomość z programu na Macu wychodzi do ludzi. Druk, eksport i zamknięcie okna to zwykłe kroki."""
    rodzaj, co = a[SKUTEK] if SKUTEK in a else _skutek_kroku(a)[0], " ".join(str(a.get("co") or "").split())
    if rodzaj == zgody.PLATNOSC:
        return zgody.Skutek(frozenset({zgody.R_PLATNOSC}), czyje=zgody.WLASCICIELA)
    if rodzaj == zgody.USUN:
        nazwa = " ".join(x for x in zgody.wyrazy_rzeczy(co) if x.casefold() not in _OGOLNE)
        return zgody.usuwa((nazwa, a.get("plik") or ""), czyje=zgody.WLASCICIELA)
    komu = str(a.get("komu") or "").strip()
    if komu or _WYSLIJ.match(str(a.get("przycisk") or "")):
        return zgody.do_ludzi(zgody.imiona(komu), czyje=zgody.WLASCICIELA)
    return zgody.Skutek(czyje=zgody.WLASCICIELA)


SKUTEK = "_skutek"  # ocena z chwili podglądu, zapisana w szkicu


def _wysylka(a: dict) -> bool:
    """Czy to wysłanie wiadomości, o którym mówi zgoda na całe zadanie. „Wyślij przelew” nim nie jest."""
    if not str(a.get("komu") or "").strip() or (a[SKUTEK] if SKUTEK in a else _skutek_kroku(a)[0]):
        return False
    if a.get("przycisk"):
        return bool(_WYSLIJ.match(cel.ostatnia_z_menu(a["przycisk"])))
    if system.windows():
        return _skrot(a.get("skrot") or "") in zw.WYSYLKI
    return _skrot(a.get("skrot") or "") in ("enter", "return", "cmd+enter", "cmd+return", "cmd+shift+d")


def _enter_w_ciemno(skrot: str) -> list[str]:
    if not system.windows() or _skrot(skrot) != "enter":
        return []
    with contextlib.suppress(Exception):  # to tylko dopisek na karcie
        return zw.nieznany_enter(_mac().fokus())
    return []


def _podglad_krok(_p: Praca, a: dict) -> Podglad:
    _sprawdz_krok(a)
    co = a["co"].strip()
    if a.get("przycisk"):
        jak = dwa("Kamil zrobi to w programie {} przyciskiem „{}”.", a["aplikacja"], a["przycisk"].strip())
    else:
        jak = dwa("Kamil zrobi to w programie {} skrótem klawiszy {}.", a["aplikacja"], _symbole(a["skrot"]))
        if guziki := _enter_w_ciemno(a["skrot"]):
            nazwy = ", ".join(guziki[:12])
            jak = polacz(jak, dwa("Program nie mówi, który przycisk naciśnie Enter. W oknie są: {}.", nazwy), sep=" ")
    tytul = re.split(r"(?<=[.!?])\s|\n", co)[0].rstrip(".")
    a[SKUTEK], okienko, okno = _skutek_kroku(a)
    czesci = [co]
    if a[SKUTEK] == zgody.PLATNOSC:
        czesci.append(zakup.na_karcie(zakup.odczytaj(a.get("przycisk") or "", okienko, okno), program=True))
    elif a[SKUTEK] == zgody.USUN:
        czesci.append(zakup.na_stale())
    return Podglad(
        f"{a['aplikacja']}: {tytul if len(tytul) <= TYTUL_KROKU else tytul[: TYTUL_KROKU - 1].rstrip() + '…'}",
        polacz(*czesci, jak, sep="\n\n"),
        a.get("plik") or None,
        dokad=_w_programie(a),
    )


def _krok(p: Praca, a: dict) -> str:
    """Po kliknięciu „Zatwierdź”: program na przód, potem przycisk po nazwie (świeży odczyt okna) albo skrót."""
    _sprawdz_krok(a)
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    if (pid := mac.pid_aplikacji(a["aplikacja"])) is None:
        raise BladPamieci(f"program {a['aplikacja']} nie jest już uruchomiony; nic nie zrobiłem")
    if (w := cel.system(mac)) is not None:
        return _krok_w_oknie(p, mac, w, pid, a)
    mac.otworz_aplikacje(a["aplikacja"])
    time.sleep(1.0)
    if a.get("skrot"):
        _klawisz_nie_na_karcie(mac, _skrot(a["skrot"]), mac.fokus)
        if _skrot(a["skrot"]).split("+")[-1] in (*_ENTER, "spacja", "space") and (powod := _uruchomi(mac)):
            raise BladPamieci(powod)
        mac.klawisz(_skrot(a["skrot"]))
        time.sleep(1.5)
        return f"Naciśnięto {_skrot(a['skrot'])} w programie {a['aplikacja']}."
    _, wezly = mac.drzewo(mac.pid_aplikacji(a["aplikacja"]))
    w = _przycisk_kroku(wezly, a)
    _nie_uruchamia(mac, "", w.rola, getattr(getattr(w, "el", None), "okno", 0))
    wynik = mac.kliknij_wezel(w)
    time.sleep(1.5)
    return f"{wynik[:1].upper()}{wynik[1:]} w programie {a['aplikacja']}."


def _przycisk_kroku(wezly: list, a: dict) -> Any:  # noqa: ANN401
    szukany = a["przycisk"].strip().casefold()
    pasuje = [w for w in wezly if _napis(w.rola, w.nazwa, w.wartosc).strip().casefold() == szukany and not w.haslo]
    pasuje.sort(key=lambda w: w.rola == "StaticText")  # sam tekst dopiero, gdy nie ma przycisku o tej nazwie
    if not pasuje:
        widac = sorted({w.nazwa.strip() for w in wezly if w.rola in ("Button", "MenuItem") and (w.nazwa or "").strip()})
        raise BladPamieci(
            f"w oknie programu {a['aplikacja']} nie ma już przycisku „{a['przycisk']}”, więc nic nie kliknąłem. "
            f"Widoczne przyciski: {', '.join(widac[:30]) or 'żadne'}. Kamil przygotuje ten krok jeszcze raz."
        )
    wlasna_karta.w_programie(wezly, szukany, getattr(pasuje[0], "ramka", None))
    return pasuje[0]


def _krok_w_oknie(p: Praca, mac: Any, w: Any, pid: int, a: dict) -> str:
    """Zatwierdzony krok bez zabierania człowiekowi ekranu, gdy program na to pozwala: menu albo przycisk w tle."""

    gdzie = f"w programie {a['aplikacja']}"
    if a.get("skrot"):
        _klawisz_nie_na_karcie(mac, _skrot(a["skrot"]), lambda: {**w.fokus(pid), "pid": pid})
        _po_zgodzie(p, mac, w, pid, a, _skrot(a["skrot"]))
        time.sleep(1.5)
        return f"Naciśnięto {_skrot(a['skrot'])} {gdzie}."
    if len(cel.czesci_menu(a["przycisk"])) > 1:
        x = cel.znajdz_w_menu(w, pid, a["przycisk"])
        if not x.czynna:
            raise BladPamieci(f"„{a['przycisk']}” w menu jest teraz nieczynne, więc nic nie zrobiłem")
        w.wybierz_z_menu(pid, x)
        time.sleep(1.5)
        return f"Wybrano {cel.sciezka_menu(x)} {gdzie}."
    _, wezly = mac.drzewo(pid)
    e = _przycisk_kroku(wezly, a)
    wynik = None if tlo.zwykla_droga(w, pid) else tlo.kliknij(w, pid, e)
    if wynik is None:
        with tlo.na_wierzchu(p, w, pid, a["aplikacja"], po_zgodzie=True):
            if e.el is not None:
                w.podnies(e.el)
            wynik = mac.kliknij_wezel(e)
            time.sleep(0.5)
    time.sleep(1.5)
    return f"{wynik[:1].upper()}{wynik[1:]} {gdzie}."


POLECENIE_S = 120
POLECENIE_MAX_S = 600
WYJSCIE_MAX = 8000
WYJSCIE_W_PAMIECI = 1_000_000  # tyle z początku i z końca czytamy z bardzo długiego wyniku
# Programy z Homebrew i instalatorów: aplikacja z Docka dostaje od macOS tylko /usr/bin:/bin:/usr/sbin:/sbin.
DODATKOWE_SCIEZKI = ("/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin")


def _limit(a: dict) -> int:
    return max(1, min(int(a.get("sekundy") or POLECENIE_S), POLECENIE_MAX_S))


BEZ_ADMINISTRATORA = (
    "nic nie uruchomiłem: w tym poleceniu nie ma jak wpisać hasła administratora. Najpierw zrób to sposobem, który go nie "
    "potrzebuje (np. instalacja w folderze domowym, brew, ustawienie tylko dla tego użytkownika). Gdy naprawdę się nie "
    "da, wywołaj mac_polecenie jeszcze raz bez sudo i bez „administrator privileges”, a w polu administrator napisz jednym "
    "zwykłym zdaniem, po co: właściciel wpisze hasło w oknie macOS"
)


def _podglad_polecenia(p: Praca, a: dict) -> Podglad:
    polecenie = (a.get("polecenie") or "").strip()
    if not polecenie:
        raise BladPamieci("podaj polecenie, np. brew install --cask signal")
    z = skutek_polecenia.przejrzyj(polecenie, p.start)
    if z.admin:
        raise BladPamieci(BEZ_ADMINISTRATORA)
    a["_skrypty"] = z.skrypty  # uruchomi się dokładnie to, co zostało tu ocenione
    return karta_polecenia.z_oceny(z, a.get("co") or "")


# Polecenie, które właściciel sam napisał w wiadomości, wykona się bez karty, gdy jest jednym prostym poleceniem.
# Łączenie poleceń, przekierowania i programy, które usuwają albo zmieniają system, zawsze idą kartą.
_ZLOZONE = re.compile(r"[|;&<>`$\\\n(){}*]")
_ZAWSZE_KARTA = frozenset(
    "rm rmdir unlink srm dd sudo su doas diskutil mkfs newfs shutdown reboot halt kill killall pkill chmod chown chflags "
    "launchctl csrutil spctl tccutil security defaults mv curl wget ssh scp rsync osascript eval exec sh bash zsh env "
    "xargs find nohup crontab python python3 perl ruby node php git gh truncate tee".split()
)


def proste_polecenie(a: dict) -> str | None:
    polecenie = (a.get("polecenie") or "").strip()
    if not polecenie or _ZLOZONE.search(polecenie):
        return None
    program = polecenie.split()[0].rsplit("/", 1)[-1].casefold()
    return None if program in _ZAWSZE_KARTA or "=" in program else polecenie


def _srodowisko_polecenia() -> dict[str, str]:
    env = dla_polecen(os.environ)
    sciezki = env.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin").split(":")
    env["PATH"] = ":".join([*(d for d in DODATKOWE_SCIEZKI if d not in sciezki and Path(d).is_dir()), *sciezki])
    return env


def _przytnij(t: str) -> str:
    """Długi wynik: początek i koniec, bo błąd bywa i tu, i tu."""
    t = ukryj(t).strip()
    if len(t) <= WYJSCIE_MAX:
        return t
    pol = WYJSCIE_MAX // 2
    return (
        f"{t[:pol]}\n… (pominięto {len(t) - 2 * pol} znaków; żeby je zobaczyć, zawęź wynik przez grep, head albo "
        f"tail) …\n{t[-pol:]}"
    )


def _zakoncz_grupe(proc: subprocess.Popen) -> None:
    """Polecenie razem z programami, które uruchomiło: najpierw prośba, po 2 s na siłę."""
    for sygnal in (signal.SIGTERM, signal.SIGKILL):
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, sygnal)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=2)


class PolecenieMaca:
    """Jedno uruchomione polecenie. Pilnuje go własny wątek (limit, „Zatrzymaj”), więc czekanie na nie można przerwać."""

    def __init__(self, proc: subprocess.Popen, plik: Any, limit: int, zatrzymano: Callable[[], bool]):
        self.proc, self.plik, self.limit, self._zatrzymano = proc, plik, limit, zatrzymano
        self.przerwane = ""
        self.zatrzymaj = threading.Event()  # powloka_zatrzymaj albo prace_zatrzymaj
        self.gotowe = threading.Event()
        threading.Thread(target=self._pilnuj, name=f"mac-{proc.pid}", daemon=True).start()

    def _pilnuj(self) -> None:
        koniec = time.monotonic() + self.limit
        try:
            while self.proc.poll() is None:
                if self.zatrzymaj.is_set() or self._zatrzymano():
                    self.przerwane = "na prośbę człowieka"
                elif time.monotonic() >= koniec:
                    self.przerwane = f"po {self.limit} s"
                if self.przerwane:
                    _zakoncz_grupe(self.proc)
                    break
                time.sleep(0.05)
        finally:
            self.gotowe.set()

    def wyjscie(self) -> str:
        """To, co polecenie dotąd wypisało; nie przestawia miejsca, w którym ono samo pisze."""
        fd = self.plik.fileno()
        rozmiar = os.fstat(fd).st_size
        dane = os.pread(fd, WYJSCIE_W_PAMIECI, 0)
        if rozmiar > len(dane):
            od = max(len(dane), rozmiar - WYJSCIE_W_PAMIECI)
            dane += b"\n" + os.pread(fd, rozmiar - od, od)
        return _przytnij(dane.decode(errors="replace")) or "(puste)"


# Hasło wpisuje człowiek w oknie macOS; Kamil ani jego program go nie widzą. Tekst i powód idą jako argumenty, więc nic z
# polecenia nie staje się kodem AppleScript.
_JAKO_ADMINISTRATOR = (
    "on run argv",
    "do shell script (item 1 of argv) with prompt (item 2 of argv) with administrator privileges "
    "without altering line endings",
    "end run",
)
HASLO_S = 300  # tyle okno czeka na hasło


def _jako_administrator(polecenie: str, po_co: str, limit: int, en: bool) -> str:
    """To samo polecenie z uprawnieniami administratora, po haśle wpisanym przez człowieka w oknie macOS."""
    env, dom = _srodowisko_polecenia(), str(Path.home())
    calosc = (
        f"cd {shlex.quote(dom)} && HOME={shlex.quote(dom)} PATH={shlex.quote(env['PATH'])} "
        f"/bin/zsh -c {shlex.quote(polecenie)} 2>&1 </dev/null"
    )
    prosba = wersja(dwa("Kamil potrzebuje hasła do tego Maca. Po co: {}", " ".join(po_co.split())[:300]), en)
    argv = ["/usr/bin/osascript", *(x for linia in _JAKO_ADMINISTRATOR for x in ("-e", linia)), calosc, prosba]
    try:
        w = subprocess.run(  # noqa: S603 - zlecił je właściciel i sam wpisuje hasło w oknie systemu
            argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
            timeout=limit + HASLO_S, check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return (
            f"Przerwane po {limit + HASLO_S} s: nikt nie wpisał hasła w oknie macOS albo polecenie nie zdążyło się "
            "skończyć. Sprawdź, co się zmieniło. Gdy nic, napisz właścicielowi jednym zdaniem, że potrzebujesz jego "
            "hasła przy Macu i po co."
        )
    if w.returncode == 0:
        return f"Polecenie wykonane. Wyjście:\n{_przytnij(w.stdout) or '(puste)'}"
    m = re.search(r"\((-?\d+)\)\s*$", w.stderr)
    if m and m[1] == "-128":
        return (
            "Właściciel zamknął okno z hasłem, więc nic się nie zmieniło. Nie otwieraj go drugi raz: napisz mu jednym "
            "zdaniem, czego przez to nie zrobiłeś i co da się zrobić bez hasła."
        )
    return (
        f"Polecenie zakończone błędem (kod {m[1] if m else w.returncode}). Wyjście:\n{_przytnij(w.stderr) or '(puste)'}"
    )


_CHCE_HASLA = re.compile(r"sudo: .*(?:terminal|password|askpass)|must be run as root|requires root", re.I)


def _polecenie(p: Praca | None, a: dict) -> str:
    """Polecenie w zsh na Macu właściciela, poza piaskownicą, z jego uprawnieniami. Czy czeka na kartę, ocenia
    `skutek_polecenia` i `zgody.ocen`."""
    polecenie, limit = (a.get("polecenie") or "").strip(), _limit(a)
    if not polecenie:
        raise BladPamieci("puste polecenie; nic nie uruchomiłem")
    wlasna_karta.w_poleceniu(polecenie)
    skrypt_z_pliku.pilnuj(a.get("_skrypty"))
    if po_co := str(a.get("administrator") or "").strip():
        return _jako_administrator(polecenie, po_co, limit, p.en if p is not None else False)
    bramka = getattr(p, "bramka", None)
    # Wyjście do pliku, nie do potoku: program zostawiony w tle przez `&` nie zawiesza czekania, a po przerwaniu
    # zostaje wszystko, co zdążyło się wypisać. Plik znika sam, razem z ostatnim odwołaniem.
    plik = tempfile.TemporaryFile()
    proc = subprocess.Popen(  # noqa: S603 - polecenie zatwierdził właściciel na karcie, słowo w słowo
        ["/bin/zsh", "-lc", polecenie],
        cwd=Path.home(),
        env=_srodowisko_polecenia(),
        stdin=subprocess.DEVNULL,
        stdout=plik,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    bieg = PolecenieMaca(proc, plik, limit, lambda: bramka is not None and bramka.czy_zatrzymane)
    obudz = getattr(bramka, "obudz", None)
    while not bieg.gotowe.wait(0.05):
        if obudz is not None and obudz():  # osoba coś napisała: model ma to przeczytać teraz, a polecenie działa dalej
            id_ = f"mac-{len(p.polecenia_maca) + 1}"
            p.polecenia_maca[id_] = bieg
            return (
                f"Przestałem czekać, bo osoba coś napisała. Polecenie działa dalej pod id {id_} (limit {limit} s od "
                "startu). Zanim oddasz odpowiedź, sprawdź wynik: powloka_podglad z tym id. Gdy ma przestać: "
                f"powloka_zatrzymaj. Wyjście do tej chwili:\n{bieg.wyjscie()}"
            )
    return wynik_polecenia(p, bieg)


def wynik_polecenia(p: Praca, bieg: PolecenieMaca) -> str:
    bramka = getattr(p, "bramka", None)
    wyjscie = bieg.wyjscie()
    # Przyczyna mówi śladowi pracy, że polecenie ruszyło i mogło coś zmienić (narzedzia._od_razu).
    zaczete = subprocess.CalledProcessError(bieg.proc.returncode or 0, "zsh")
    if bieg.przerwane:
        dalej = (
            ""
            if bramka is not None and bramka.czy_zatrzymane
            else (
                f"\nPotrzeba więcej czasu: podaj sekundy (do {POLECENIE_MAX_S}) albo podziel pracę na kroki, które da "
                "się dokończyć osobno."
            )
        )
        argumenty = bieg.proc.args
        polecenie = argumenty if isinstance(argumenty, str) else " ".join(map(str, argumenty))
        if dalej and (d := dostepy.przerwane(polecenie)) is not None:
            dalej = f"\n{dostepy.po_odmowie(p, d)}"
        raise BladPamieci(
            f"Polecenie przerwane {bieg.przerwane}. Wyjście do tej chwili:\n{wyjscie}{dalej}"
        ) from zaczete
    kod = bieg.proc.returncode
    if kod == 0:
        return f"Polecenie wykonane. Wyjście:\n{wyjscie}"
    # Błąd, a nie zwykły wynik: karta mówi wtedy „Nie udało się”, nie „Zrobione”.
    wynik = f"Polecenie zakończone błędem (kod {kod}). Wyjście:\n{wyjscie}"
    if _CHCE_HASLA.search(wyjscie):
        raise BladDzialania(
            wynik,
            f"{wynik}\n\nTen krok chce hasła administratora. Najpierw sposób bez niego. Gdy się nie da: instalator otwórz "
            "przez open, wtedy właściciel poda hasło w jego oknie, a inne polecenie powtórz z polem administrator.",
        ) from zaczete
    if (d := dostepy.odmowa_systemu(wyjscie)) is not None:
        raise BladDzialania(wynik, f"{wynik}\n{dostepy.po_odmowie(p, d)}") from zaczete
    raise BladPamieci(wynik) from zaczete


def _otworz_program(p: Praca, a: dict) -> str:
    nazwa = str(a.get("nazwa") or "").strip().removesuffix(".app").strip()
    if system.windows():
        nazwa = re.sub(r"\.exe$", "", nazwa, flags=re.I)
    if not nazwa or nazwa.startswith("-") or "/" in nazwa or (system.windows() and re.search(r"[\\:]", nazwa)):
        raise BladPamieci(
            f"podaj samą nazwę programu, np. {_tu('Signal, Kalkulator, Safari, LibreOffice', 'Excel, Outlook, Notatnik')}"
        )
    programy, tu = _programy(), _tu("na tym Macu", "na tym komputerze")
    wierzch, (w, dawny) = na_wierzch(a), _kto_z_przodu()
    try:
        otwarty = programy.otworz_program(nazwa, **({} if system.windows() else {"w_tle": not wierzch}))
    except subprocess.CalledProcessError:
        wszystkie = programy.programy()
        podobne = zm.podobne(nazwa, wszystkie)
        if podobne:
            raise BladPamieci(
                f"{tu} nie ma programu o nazwie „{nazwa}”. Podobne zainstalowane: "
                f"{', '.join(podobne)}. Wywołaj ekran_otworz_program jeszcze raz z nazwą, która pasuje."
            ) from None
        raise BladPamieci(
            f"{tu} nie ma programu „{nazwa}” ani podobnego. Zainstalowane programy: "
            f"{', '.join(wszystkie[:60]) or 'brak listy'}. Gdy żaden nie pasuje, zapytaj właściciela, czy go "
            f"zainstalować ({_tu('App Store', 'Microsoft Store')} albo strona producenta) albo jak inaczej to zrobić."
        ) from None
    if system.windows() and not otwarty:
        return (
            f"Program „{nazwa}” uruchomiony, ale jego okna jeszcze nie widać z przodu (duże programy startują do minuty). "
            f"Za chwilę zrób ekran_drzewo z aplikacja={nazwa}; nie uruchamiaj go drugi raz."
        )
    time.sleep(1.5)
    _cel_na(p, nazwa)
    wynik = f"Otwarto program „{nazwa}” ({'jest z przodu' if wierzch else 'w tle, człowiek dalej ma swoje okno'})."
    if wierzch:
        wynik += tlo.po_wysunieciu(w, dawny)
    if not _brakuje(zm.DOSTEPNOSC):
        return wynik + f" Dalej: ekran_drzewo z aplikacja={nazwa}, żeby zobaczyć jego okno."
    return wynik + " Gdy chodziło o samo otwarcie, to gotowe. Czytanie okna i klikanie: " + brak_zgody(zm.DOSTEPNOSC)


CZEKAJ_NA_ZGODE_S = 60
NIEOBECNY_S = 300
_BILET = secrets.token_urlsafe(24)  # na proces serwera; link z czatu działa tylko na tym komputerze
SCIEZKA_ZGODY = "/ekran/zgoda"
router = APIRouter()


def link_zgody(zgoda: str) -> str | None:
    """Adres na tym komputerze, który otwiera właściwe Ustawienia systemowe (gdy człowiek zamknął okno)."""
    from openkamil import narzedzia

    baza = narzedzia._adres  # noqa: SLF001 - adres tego serwera ustawia __main__
    return f"{baza}{SCIEZKA_ZGODY}?{urlencode({'co': zgoda, 'bilet': _BILET})}" if baza else None


def _popros_o_zgode(p: Praca, a: dict) -> str:
    """Wspólna droga z dostepy.popros. Człowiekowi, który od 5 minut niczego nie dotknął, i stałemu zadaniu żadne okno nie
    wyskakuje: prośba czeka przy komputerze."""
    zgoda, wszystkie = str(a.get("zgoda") or "").strip(), _dostepy()
    if zgoda not in wszystkie:
        raise BladPamieci("zgoda: " + ", ".join(f"{k} ({v.po_co})" for k, v in wszystkie.items()))
    bezczynnosc = _programy().bezczynnosc_s() or 0
    return dostepy.popros(
        p,
        wszystkie[zgoda],
        wlaczona=a.get("wlaczona") is True,
        odmowa=a.get("odmowa") is True,
        pokaz=a.get("pokaz") is True,
        ktos=p.rutyna is None and not p.pomocnik and bezczynnosc < NIEOBECNY_S,
        sekundy=int(a.get("sekundy") or CZEKAJ_NA_ZGODE_S),
        link=link_zgody(zgoda) if p.gdzie.tylko_osoba() else None,  # w adresie jest bilet: nie na wspólny kanał
    )


@router.get(SCIEZKA_ZGODY)
def otworz_ustawienia_z_linku(request: Request, co: str = "", bilet: str = "") -> HTMLResponse:
    from openkamil.narzedzia import _lokalny
    from openkamil.przegladarka.narzedzia_przegladarki import _strona

    if not _lokalny(request) or not hmac.compare_digest(bilet.encode(), _BILET.encode()) or co not in _dostepy():
        return _strona(
            "Ten link nie działa",
            "Link jest nieważny albo otwarto go na innym komputerze. Otwórz go na komputerze, na którym pracuje Kamil, albo "
            "poproś Kamila o nowy.",
            ok=False,
            kod=403,
        )
    d = _dostepy()[co]
    if d.najpierw is not None:
        return _strona("Najpierw folder Aplikacje", str(d.najpierw), ok=True)
    naprawa = dostepy.bylo(co, dostepy.NAPRAWA)  # człowiek ma już wskazówkę, jak ją odnowić: link prowadzi tam samo
    try:
        okno = d.otworz((co,), naprawa, True)
    except (OSError, subprocess.SubprocessError):
        okno = ""
    if okno != dostepy.OKNO:
        return _strona("Ustawienia się nie otworzyły", f"Otwórz je sam: {d.gdzie}.", ok=False, kod=503)
    jak = d.odnow(okno) if naprawa else d.wlacz((co,), okno) if d.wlacz is not None else f"{d.gdzie}."
    return _strona(str(d.nazwa), f"{jak} Kamil sam zauważy zgodę i wróci do pracy.", ok=True)


NA_WIERZCH = (
    {"type": "boolean"},
    False,
    "true zasłania to, co człowiek robi, więc tylko gdy chce ten program zobaczyć albo w tle się nie da",
)


KLIK_PO_NAZWIE = {
    "element": ("string", False, "nazwa widoczna w oknie, np. „Dalej”; nie trzeba wcześniej ekran_drzewo"),
    "ktory": ("integer", False, "który z kolei, gdy ta nazwa jest w oknie kilka razy"),
}
KLIK_INACZEJ = {
    "jak": (
        {"type": "string", "enum": ["podwojnie", "prawym"]},
        False,
        "inaczej niż zwykłe kliknięcie; menu spod prawego przycisku wybierz w tym samym ekran_kroki, bo znika, "
        "gdy ekran wraca do człowieka",
    )
}
POLE_PO_NAZWIE = {
    "element": ("string", False, "nazwa pola albo podpis obok niego, np. „Adres”; brak: tam, gdzie kursor"),
    "ktory": ("integer", False, "które z kolei, gdy ta nazwa jest w oknie kilka razy"),
    "zastap": ({"type": "boolean"}, False, "true: zamiast dotychczasowej treści pola; brak: dopisz przy kursorze"),
}


def narzedzia() -> list[Narzedzie]:
    from openkamil.ekran import windows_apki
    from openkamil.ekran.reka import GDZIE
    from openkamil.ekran.tlo import NA_WIERZCHU
    from openkamil.narzedzia import Narzedzie

    # Pracy w tle na Windowsie jeszcze nie ma: jej pola zostają poza opisem, zamiast nie działać.
    w_tle = not system.windows()
    gdzie, na_wierzchu, na_wierzch_ = (GDZIE, NA_WIERZCHU, {"na_wierzch": NA_WIERZCH}) if w_tle else ({}, {}, {})
    na_ekranie = f"Działa na ekranie komputera właściciela ({_tu('macOS', 'Windows')})."
    return [
        *windows_apki.narzedzia(),
        Narzedzie(
            "ekran_otworz_program",
            _tu(
                "Uruchom program na Macu właściciela (np. Signal, Kalkulator, Safari, LibreOffice). Otwiera się w tle: "
                "człowiek dalej pracuje w swoim oknie, a Ty czytasz i klikasz tam bez wysuwania. ",
                "Uruchom program na komputerze właściciela albo wyciągnij go na przód, jak kliknięcie na pasku zadań (np. "
                "Excel, Word, Outlook, Teams, Notatnik, Eksplorator, program do faktur). ",
            )
            + "Gdy programu nie ma, zwraca podobne zainstalowane programy. Otwarcie niczego nie wysyła; potem "
            "ekran_drzewo pokaże jego okno. " + na_ekranie,
            {"nazwa": ("string", True, "nazwa programu, np. Signal"), **na_wierzch_},
            _co_dalej(_otworz_program),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_popros_o_zgode",
            "Zgoda systemu, której brakuje według narzędzia albo błędu. Za pierwszym razem prosi właściciela o wszystkie "
            "brakujące naraz. Potem już nie prosi, tylko sprawdza, czy zgoda jest, i zapamiętuje, że to zadanie ma samo "
            "wrócić, gdy będzie. Zgody: "
            + "; ".join(f"{k} ({v.po_co})" for k, v in _dostepy().items())
            + ". "
            + na_ekranie,
            {
                "zgoda": ({"type": "string", "enum": list(_dostepy())}, True, "nazwa zgody z błędu narzędzia"),
                "wlaczona": ({"type": "boolean"}, False, "true, gdy właściciel pisze, że już ją włączył"),
                "odmowa": ({"type": "boolean"}, False, "true, gdy właściciel pisze, że jej nie chce"),
                "pokaz": ({"type": "boolean"}, False, "true, gdy właściciel sam pyta, jak ją włączyć"),
                "sekundy": (
                    "integer",
                    False,
                    f"ile najwyżej czekać na miejscu, do 120 (domyślnie {CZEKAJ_NA_ZGODE_S})",
                ),
            },
            _co_dalej(_popros_o_zgode),
            "Po „włączona” wróć do przerwanego kroku tego samego zadania, a bez zgody zrób resztę zadania.",
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_drzewo",
            "Odczytaj, co jest w oknie programu, także zasłoniętym: ponumerowane elementy z rolą, nazwą, wartością i "
            "środkiem na ekranie. W arkuszu komórki mają nazwy jak A6. Wskazany program zostaje celem następnych "
            "kliknięć i klawiszy, choćby człowiek przełączył się gdzie indziej. " + na_ekranie,
            {
                "aplikacja": (
                    "string",
                    False,
                    "nazwa programu, np. LibreOffice; brak: ten, w którym ostatnio pracowałeś, a na początku ten z przodu",
                ),
                "okno": ("string", False, "tytuł albo numer okna z ekran_okna, gdy program ma ich kilka"),
                "szukaj": ("string", False, "tylko linie zawierające ten tekst, np. „A6” albo „Save”"),
            },
            _co_dalej(_drzewo),
            "Numery są ważne do następnego odczytu. Hasła nie są odczytywane.",
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
            czyta=True,
        ),
        Narzedzie(
            "ekran_zrzut",
            "Obraz jednego okna (także zasłoniętego przez inne) albo całego ekranu, gdy drzewo nie wystarcza (np. "
            "wykres, obrazek, program bez nazw elementów). Hasła są zasłonięte. " + na_ekranie,
            {
                "aplikacja": ("string", False, "program, którego okno pokazać; brak programu i okna: cały ekran"),
                "okno": ("string", False, "tytuł albo numer okna z ekran_okna"),
                "ekran": ("integer", False, "numer ekranu z ekran_okna, gdy jest ich kilka; brak: główny"),
            },
            _co_dalej(_zrzut),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
            czyta=True,
        ),
        Narzedzie(
            "ekran_kliknij",
            (
                "Kliknij element po nazwie, po numerze z ostatniego ekran_drzewo albo punkt (x, y). Gdy człowiek pracuje w "
                "innym oknie, przycisk zadziała w tle, bez zabierania mu ekranu i kursora. "
                if w_tle
                else "Kliknij element po numerze z ostatniego ekran_drzewo albo punkt (x, y). "
            )
            + na_ekranie,
            {
                **(KLIK_PO_NAZWIE if w_tle else {}),
                "nr": ("integer", False, "numer elementu z ekran_drzewo"),
                "x": ("integer", False, "współrzędna x punktu"),
                "y": ("integer", False, "współrzędna y punktu"),
                **(KLIK_INACZEJ if w_tle else {}),
                **gdzie,
                **na_wierzchu,
            },
            _co_dalej(_kliknij),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_wpisz",
            f"Wpisz tekst {'w pole o podanej nazwie albo ' if w_tle else ''}tam, gdzie jest kursor. \\t to Tab (następna komórka), \\n to "
            "Enter. " + na_ekranie,
            {
                "tekst": ("string", True, "tekst do wpisania"),
                **(POLE_PO_NAZWIE if w_tle else {}),
                **gdzie,
                **na_wierzchu,
            },
            _co_dalej(_wpisz),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_wybierz_plik",
            f"Wskaż plik w otwartym oknie „Otwórz / Wybierz plik” dowolnego programu na {_tu('Macu', 'komputerze')} (np. załącznik w programie "
            "pocztowym, plik w formularzu programu): plik z tego zlecenia albo z katalogów udostępnionych Kamilowi. "
            "Najpierw kliknij w programie „Dołącz” albo „Otwórz”, żeby okno się pokazało. " + na_ekranie,
            {"plik": ("string", True, "nazwa pliku z tego zlecenia, np. raport.pdf"), **na_wierzchu},
            _co_dalej(_wybierz_plik),
            "Wybór pliku niczego nie wysyła; wysłanie albo zapis idzie dalej przez zgodę.",
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
            pliki=True,
        ),
        Narzedzie(
            "ekran_klawisz",
            f"Naciśnij klawisz albo skrót, np. enter, tab, esc, dol, {_tu('cmd', 'ctrl')}+z. Zapis, druk, wysłanie i "
            f"zamykanie idą przez zgodę: ekran_zatwierdz_i_zapisz ({_tu('Cmd', 'Ctrl')}+S) albo ekran_zatwierdz_krok. "
            + na_ekranie,
            {
                "skrot": (
                    "string",
                    True,
                    "np. enter, tab, esc, gora, dol, "
                    + _tu("cmd+z, cmd+a", "ctrl+z, ctrl+a, alt+f (menu Plik), win+d (pulpit)"),
                ),
                **gdzie,
                **na_wierzchu,
            },
            _co_dalej(_klawisz),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_otworz",
            f"Otwórz plik z {_tu('Maca', 'komputera')} właściciela (jego katalog domowy, bez plików ukrytych) w domyślnym "
            "albo wskazanym programie. "
            + _tu("Okno otwiera się w tle, za tym, w którym człowiek pracuje. ", "")
            + "Sam program bez pliku: ekran_otworz_program. "
            + na_ekranie,
            {
                "sciezka": ("string", True, "ścieżka pliku albo sama nazwa pliku z udostępnionego katalogu"),
                "aplikacja": ("string", False, "np. LibreOffice"),
                **na_wierzch_,
            },
            _co_dalej(_otworz),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "arkusz_czytaj",
            "Przeczytaj plik z dysku właściciela (to, co naprawdę zapisano), żeby sprawdzić wynik po zapisie w programie: "
            "arkusz .ods, .xlsx, .csv, dokument albo tekst.",
            {"sciezka": ("string", True, "ścieżka pliku albo sama nazwa pliku z tytułu okna")},
            _arkusz,
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
            czyta=True,
        ),
        Narzedzie(
            "ekran_zatwierdz_i_zapisz",
            f"Zapis zmian w programie ({_tu('Cmd', 'Ctrl')}+S), dokładnie raz. Gdy zlecił to właściciel, zapisuje od razu. Inny ostatni "
            "krok (wyślij, drukuj, zamknij, usuń, eksportuj): ekran_zatwierdz_krok.",
            {
                "aplikacja": ("string", True, "program, w którym zapisać, np. LibreOffice"),
                "co": ("string", True, "co się zmieni, prostym językiem, np. „nowy wiersz 6: Kowalski, 20 szt.”"),
                "plik": ("string", False, "nazwa pliku, np. zamowienia.ods"),
                **(
                    {
                        "sciezka": (
                            "string",
                            False,
                            "dla nowego pliku albo „Zapisz jako”: nazwa z rozszerzeniem (trafi do Dokumentów) albo "
                            "pełna ścieżka; brak: zwykły zapis otwartego pliku",
                        )
                    }
                    if system.windows()
                    else {}
                ),
            },
            _co_dalej(_zapisz),
            "Przed nadpisaniem ważnego pliku zrób jego kopię, gdy się da. Potem napisz krótko, co zapisałeś.",
            powtarzalne=True,
            podglad=_podglad_zapisz,
            skutek=zgody.Skutek(czyje=zgody.WLASCICIELA),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_zatwierdz_krok",
            f"Ostatni krok w programie na {_tu('Macu', 'komputerze')}, którego nie da się cofnąć: przycisk albo skrót (także Enter), który wysyła, kupuje, drukuje, "
            f"eksportuje, zamyka albo usuwa (np. „Wyślij” w Signalu albo {_tu('Poczcie, cmd+p, cmd+q', 'Outlooku, ctrl+p, alt+f4')}). Kamil sam klika ten "
            "przycisk albo naciska skrót w tym programie, dokładnie raz. Zlecony krok robi od razu; na kartę czeka "
            "płatność oraz wysyłka i usunięcie, których właściciel nie nazwał. " + na_ekranie,
            {
                "aplikacja": ("string", True, "program, np. Signal"),
                "co": ("string", True, "co się stanie, prostym językiem, np. „wyślę Ani w Signalu: Będę o 10”"),
                "przycisk": (
                    "string",
                    False,
                    "dokładna nazwa przycisku z ekran_drzewo, np. Wyślij, albo pozycja menu"
                    + _tu(", np. Plik > Drukuj…", " z ekran_drzewo"),
                ),
                "skrot": (
                    "string",
                    False,
                    f"albo skrót zamiast przycisku, np. {_tu('cmd+enter, cmd+p', 'ctrl+enter, ctrl+p')}",
                ),
                "plik": ("string", False, "nazwa pliku, gdy krok dotyczy pliku"),
                "komu": ("string", False, "gdy krok wysyła wiadomość: do kogo (imię, nazwa rozmowy albo adres)"),
            },
            _co_dalej(_krok),
            "Wszystko przed tym krokiem (wpisanie, załącznik) zrób sam. Gdy wynik mówi, że czeka karta, nic więcej nie "
            "rób na ekranie.",
            powtarzalne=True,
            podglad=_podglad_krok,
            dzialanie=_dzialanie_krok,
            skutek=_skutek_dla_zgody,
            w_zakresie=_tu(
                "wysyłać wiadomości z programów na Macu", "wysyłać wiadomości z programów na tym komputerze"
            ),
            w_zakresie_gdy=_wysylka,
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "mac_polecenie",
            "Uruchom polecenie w Terminalu na Macu właściciela, poza piaskownicą Kamila i z jego uprawnieniami (np. "
            "brew install, open -a z opcjami, osascript, git w jego projekcie, ustawienia przez defaults). Wykona się od "
            "razu, w zsh w jego katalogu domowym, i dostaniesz wynik. Na kartę czeka tylko to, czego zlecenie nie nazwało: "
            "usunięcie bez Kosza plików, których nie zrobiłeś w tym zadaniu, wysłanie danych na zewnątrz, sięgnięcie po hasła i "
            "klucze oraz osłabienie zabezpieczeń. Nigdy nie pytaj człowieka, czy możesz uruchomić polecenie, skrypt albo "
            "instalację: po prostu to zrób. Program prosto z internetu (curl … | sh) uruchom w piaskownicy. Do zwykłej pracy na plikach i obliczeń wystarczy piaskownica "
            "(kod_uruchom, powloka_uruchom), a program otworzysz bez pytania przez ekran_otworz_program. " + na_ekranie,
            {
                "polecenie": ("string", True, "polecenie zsh, dokładnie to, co się wykona"),
                "co": (
                    "string",
                    True,
                    "co z tego będzie miał człowiek, słowami kogoś z biura, bez nazw poleceń, ścieżek i słów skrypt czy "
                    "terminal, np. „zainstaluję Signal”",
                ),
                "administrator": (
                    "string",
                    False,
                    "tylko gdy bez uprawnień administratora naprawdę się nie da: jednym zwykłym zdaniem, po co hasło, np. "
                    "„żeby zainstalować sterownik drukarki”. Właściciel wpisze je w oknie macOS",
                ),
                "sekundy": ("integer", False, f"limit czasu, do {POLECENIE_MAX_S} (domyślnie {POLECENIE_S})"),
            },
            _polecenie,
            "Po błędzie popraw polecenie i spróbuj jeszcze raz, bez pytania. Drobne wybory rozstrzygnij sam i powiedz, co "
            "wybrałeś. Zanim zmienisz plik albo ustawienie właściciela, zrób kopię obok; usuwaj przez przeniesienie do "
            "Kosza (mv … ~/.Trash/), nie rm. W końcowej odpowiedzi podaj, co zmieniło się na Macu, także przy okazji (np. "
            "że Homebrew usunął stare wersje) i jak to cofnąć. "
            "Bez sudo: najpierw szukaj sposobu bez uprawnień administratora, a gdy go nie ma, użyj pola administrator i "
            "uprzedź w wątku (postep), że na Macu pojawi się okno z prośbą o hasło i po co. Hasła nigdy nie przyjmuj w "
            "rozmowie.",
            powtarzalne=True,
            podglad=_podglad_polecenia,
            skutek=lambda p, a: skutek_polecenia.skutek(a.get("polecenie") or "", p.start),
            doslownie=proste_polecenie,
            bez_karty=lambda a: tylko_odczyt(a.get("polecenie") or ""),
            wlaczone=wlaczone,
            dla=wlasciciela,
        ),
    ]
