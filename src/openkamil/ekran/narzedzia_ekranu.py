"""Narzędzia ekranu w bramce „kamil”: Kamil obsługuje program na komputerze pracownika jak człowiek.

Odczyt (drzewo, zrzut) i zwykłe ruchy (klik, wpisanie, klawisz) działają od razu. Ostateczne działanie, czyli zapis
wysłanie, druk, zamknięcie albo usunięcie, idzie przez szkic i kliknięcie „Zatwierdź” (ekran_zatwierdz_i_zapisz dla
Cmd+S, ekran_zatwierdz_krok dla każdego innego przycisku albo skrótu). Te przyciski i skróty są zablokowane w
ekran_kliknij i ekran_klawisz, a błąd od razu mówi, którym narzędziem poprosić o zgodę.

Działa od razu na Macu i Windowsie właściciela (aplikacja OpenKamil, `openkamil serwer` u siebie); OPENKAMIL_EKRAN=0
wyłącza. System wybiera ekran/system.py. Windows nie ma zgód na czytanie okien, a jego skróty, przyciski i pliki, które
czekają na „Zatwierdź”, są w ekran/zasady_windows.py.
Kamil sam otwiera programy (ekran_otworz_program), a brak zgody macOS (Dostępność, Nagrywanie ekranu) nie kończy
zadania: błąd mówi, żeby poprosić właściciela (ekran_popros_o_zgode), które otwiera właściwe Ustawienia i czeka na
włączenie. Pliki: z katalogu domowego właściciela albo z katalogów z OPENKAMIL_EKRAN_KATALOGI.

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
import subprocess  # noqa: S404 - tylko typy błędów z mac.py i zgody_mac.py
import sys
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlencode

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from openkamil import zgody
from openkamil.config import ustawienia
from openkamil.ekran import system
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
    r"export directly as pdf|delete|usuń|usun|quit|zakończ)\b",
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


def _zgoda(zgoda: str) -> bool:
    return system.windows() or zm.jest(zgoda)  # Windows nie ma takich zgód


def _gdzie_en(z: zm.Zgoda) -> str:
    return f"System Settings › Privacy & Security › {z.en[0]}: {z.en[2]}."


def brak_zgody(zgoda: str) -> Dwujezyczny:
    """Zdania z nazwą narzędzia są dla modelu, na kartę nie trafiają (dwa_teksty.bez_wskazowek)."""
    z = zm.ZGODY[zgoda]
    return z_przekladem(
        f"brak zgody macOS „{z.nazwa}” dla OpenKamil, potrzebnej, żeby {z.po_co}. Wywołaj ekran_popros_o_zgode z "
        f"zgoda={zgoda}: otworzy właściwe miejsce w Ustawieniach systemowych na Macu, napisze właścicielowi, co "
        "włączyć, i poczeka. Gdy zgoda będzie, zrób to samo jeszcze raz i kontynuuj zadanie.",
        f"OpenKamil doesn’t have the macOS permission “{z.en[0]}”, which it needs to {z.en[1]}. On the Mac where Kamil "
        f"runs, open {_gdzie_en(z)} Call ekran_popros_o_zgode with zgoda={zgoda} to open it and wait. Once it’s on, "
        "ask me to do this again.",
    )


def _wymagaj(zgoda: str) -> None:
    if not _zgoda(zgoda):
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
    pid = mac.pid_aplikacji(a["aplikacja"]) if a.get("aplikacja") else None
    if system.windows() and a.get("aplikacja") and pid is None:
        raise BladPamieci(
            f"program „{a['aplikacja']}” nie ma teraz otwartego okna. Otwarte okna: "
            f"{', '.join(mac.otwarte_okna()[:20]) or 'żadne'}. Otwórz go przez ekran_otworz_program albo podaj nazwę z "
            "tej listy."
        )
    szukaj = (a.get("szukaj") or "").casefold().strip()
    # Z szukaj czytamy więcej elementów: szukane bywa daleko w dużym oknie, a do wyniku idą tylko pasujące.
    tekst, wezly = mac.drzewo(pid, maks=MAX_WEZLOW_SZUKAJ) if szukaj else mac.drzewo(pid)
    with _blokada:
        p.wezly_ekranu = wezly
    linie = tekst.splitlines()
    if szukaj:
        tekst = "\n".join([linie[0]] + [x for x in linie[1:] if szukaj in x.casefold()]) or tekst
    if "(ucięte" in linie[0]:
        tekst += (
            "\nOkno ma więcej elementów niż pokazano. Dalej: ekran_drzewo z szukaj (nazwa przycisku, pola albo tekstu), "
            "przewiń okno (ekran_klawisz pagedown) i odczytaj jeszcze raz, albo zobacz całość na ekran_zrzut."
        )
    return tekst


def _zrzut(_p: Praca, _a: dict) -> tuple[str, bytes]:
    if not _zgoda(zm.NAGRYWANIE):
        raise BladPamieci(
            "zrzut ekranu wymaga zgody macOS „Nagrywanie ekranu” dla OpenKamil, a tej zgody nie ma. Zwykle wystarczy "
            "ekran_drzewo: czyta okno programu (elementy, nazwy, wartości, położenie). Gdy obraz jest naprawdę "
            "potrzebny (wykres, obrazek), wywołaj ekran_popros_o_zgode z zgoda=nagrywanie i pracuj dalej."
        )
    mac = _mac()
    sc = Path(ustawienia().katalog_danych) / "ekran" / f"zrzut-{int(time.time() * 1000)}.png"
    try:
        opis = _opis_zrzutu(mac.ekran_zrzutu()) if system.windows() else "Zrzut całego ekranu (1280 px szerokości)."
        mac.zrzut(sc, SZEROKOSC_ZRZUTU)
        dane = sc.read_bytes()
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
    prog = mac.program_z_przodu()
    if _rozmawia(prog):
        return True
    # W poczcie Enter to nowa linia albo wybór adresu, w edytorze kodu i terminalu to zwykła praca.
    if "mailto" in prog["schematy"] or prog["kategoria"] == "developer-tools":
        return False
    if rola in ("TextArea", "TextField") and _POLE_WIADOMOSCI.search(nazwa):  # czat w przeglądarce
        return True
    if prog["kategoria"] == "utilities":
        return False
    _, wezly = mac.drzewo(None)
    return any(w.rola in ("Button", "Link") and _WYSLIJ.match(w.nazwa or "") for w in wezly)


def _jak_poprosic(co_robi: str | None) -> str:
    """Dalszy ciąg błędu przy ostatecznym kroku. Zakup i usunięcie potwierdza tylko przycisk na karcie."""
    if co_robi == zgody.PLATNOSC:
        return "aplikacja i co (co kupujesz i za ile łącznie, z dostawą): człowiek dostanie kartę z „Zatwierdź”"
    if co_robi == zgody.USUN:
        return "aplikacja i co (co dokładnie zniknie): człowiek dostanie kartę z „Zatwierdź”"
    return "aplikacja i co: człowiek zatwierdzi go jednym kliknięciem"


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


def _ostateczny(nazwa: str) -> bool:
    return bool(
        OSTATECZNE.match(nazwa or "") or strona_www.ostateczny(nazwa) or (system.windows() and zw.ostateczny(nazwa))
    )


def _sprawdz_przycisk(f: dict) -> None:
    """Spacja i Enter na przycisku, do którego doszło się tabulatorem, to to samo co kliknięcie."""
    if f.get("rola") not in ("TextArea", "TextField", "ComboBox"):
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
    if a.get("nr") is not None:
        w = _wezel(p, a["nr"])
        _sprawdz_cel(w.haslo, _napis(w.rola, w.nazwa, w.wartosc), w.rola)
        wynik = mac.kliknij_wezel(w)
    elif a.get("x") is not None and a.get("y") is not None:
        el = mac.element_w_punkcie(float(a["x"]), float(a["y"])) or {}
        rola = el.get("rola") or ""
        _sprawdz_cel(bool(el.get("haslo")), _napis(rola, el.get("nazwa") or "", el.get("wartosc") or ""), rola)
        mac.kliknij(float(a["x"]), float(a["y"]))
        wynik = f"kliknięto w punkt ({a['x']},{a['y']})"
    else:
        raise BladPamieci("podaj nr elementu z ekran_drzewo albo x i y")
    time.sleep(0.4)
    return wynik + ". Sprawdź efekt przez ekran_drzewo."


def _wpisz(_p: Praca, a: dict) -> str:
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    f = mac.fokus()
    if f.get("haslo"):
        raise BladPamieci("kursor stoi w polu hasła; Kamil nie wpisuje haseł, poproś człowieka")
    # "\r" i Enter z klawiatury numerycznej wpisane jako znak też działają jak Enter.
    tekst = a["tekst"].replace("\r\n", "\n").replace("\r", "\n").replace("\x03", "\n")
    if any(c in tekst for c in " \t\n"):
        _sprawdz_przycisk(f)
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
            _sprawdz_przycisk(f)
            if system.windows() and czesc != "\n" and (powod := zw.litera_naciska(f)):
                return f"Wpisane {wpisane} znaków, reszty nie wpisałem: {powod}"
            gdzie = (f.get("rola"), f.get("nazwa"), f.get("domyslny"), tuple(f.get("nieznany") or ()))
            if czesc == "\n" and gdzie != sprawdzone:
                if powod := _przed_enterem(mac, f):
                    return f"Wpisane {wpisane} znaków, Entera nie nacisnąłem. {powod}"
                sprawdzone = gdzie
        mac.wpisz(czesc)
        wpisane += len(czesc)
    time.sleep(0.3)
    return f"wpisano {len(a['tekst'])} znaków"


_ENTER = ("enter", "return")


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


def _klawisz(_p: Praca, a: dict) -> str:
    if system.windows():
        a = a | {"skrot": zw.skrot(a["skrot"])}
        _sprawdz_skrot_windows(a["skrot"])
    skrot = "+".join(x.strip().lower() for x in a["skrot"].split("+"))
    if skrot.replace("command", "cmd") in ZAKAZANE_SKROTY:
        dalej = "ekran_zatwierdz_i_zapisz" if skrot.replace("command", "cmd") == "cmd+s" else "ekran_zatwierdz_krok"
        raise BladPamieci(
            f"{skrot} to ostateczny krok (zapis, druk, wysłanie, zamknięcie). Wywołaj {dalej} (skrot={skrot}, "
            "aplikacja, co): człowiek zatwierdzi go jednym kliknięciem, a Kamil sam go naciśnie."
        )
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    enter = skrot.split("+")[-1] in _ENTER or skrot.replace("control", "ctrl") in ("ctrl+m", "ctrl+j")
    if enter or skrot in ("spacja", "space"):
        f = mac.fokus()
        if enter and (powod := _przed_enterem(mac, f)):
            raise BladPamieci(powod)
        _sprawdz_przycisk(f)
    mac.klawisz(skrot)
    time.sleep(0.3)
    return f"naciśnięto {skrot}"


# Okno „Otwórz / Wybierz plik” w programie na Macu (NSOpenPanel) ma przycisk w rodzaju „Otwórz” albo „Wybierz”.
_OKNO_PLIKU = re.compile(
    r"\b(otwórz|otworz|open|wybierz|choose|dołącz|dolacz|attach|załącz|zalacz|insert|wstaw)\b", re.I
)


_ANULUJ = re.compile(r"^\W*(cancel|anuluj)\b", re.I)


def _plik_do_okna(p: Praca, nazwa: str) -> Path:
    """Plik, który Kamil może wskazać w oknie wyboru pliku: z tego zlecenia (wątek, zrobione przez Kamila, Pobrane/Kamil)
    albo z katalogów, które człowiek udostępnił Kamilowi na ekranie. Nic innego z dysku."""
    from openkamil.przegladarka.narzedzia_przegladarki import _pliki_zlecenia

    szukana = Path(str(nazwa).strip())
    if szukana.is_absolute():
        try:
            return _sciezka({"sciezka": str(szukana)})
        except BladPamieci:
            pass
    for f in _pliki_zlecenia(p):
        if f.name.casefold() == szukana.name.casefold():
            return f
    try:
        return _sciezka({"sciezka": szukana.name})
    except BladPamieci:
        dostepne = ", ".join(f"„{f.name}”" for f in _pliki_zlecenia(p)[:20]) or "żadnych"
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
    _, wezly = mac.drzewo(None)
    przyciski = [w.nazwa or "" for w in wezly if w.rola == "Button"]
    if not any(_OKNO_PLIKU.search(n) for n in przyciski) or not any(_ANULUJ.match(n) for n in przyciski):
        raise BladPamieci(_BRAK_OKNA_PLIKU)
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
            if s.parent.is_dir()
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


def _otworz(_p: Praca, a: dict) -> str:
    s = _sciezka(a)
    aplikacja = str(a.get("aplikacja") or "").strip() or None
    if system.windows() and _programy().wykona_plik(s, aplikacja):
        raise BladPamieci(_to_by_uruchomilo(s, aplikacja))
    _programy().otworz_plik(s, aplikacja)
    time.sleep(3)
    return f"otwarto {s.name}. Sprawdź okno przez ekran_drzewo."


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


def _zapisz(_p: Praca, a: dict) -> str:
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    pid = mac.pid_aplikacji(a["aplikacja"])
    if pid is None:
        raise BladPamieci(f"program {a['aplikacja']} nie jest uruchomiony")
    if system.windows():
        return _zapisz_na_windowsie(mac, a)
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
    if skrot and _skrot(skrot) in (zw.NA_STALE if system.windows() else NA_STALE):
        return zgody.USUN, "", ""
    if skrot and _skrot(skrot).split("+")[-1] in ("enter", "return", "spacja", "space"):
        with contextlib.suppress(Exception):  # Enter naciska przycisk domyślny okienka
            f = _mac().fokus()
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


SKUTEK = "_skutek"  # ocena z chwili podglądu, zapisana w szkicu


def _wysylka(a: dict) -> bool:
    """Czy to wysłanie wiadomości, o którym mówi zgoda na całe zadanie. „Wyślij przelew” nim nie jest."""
    if not str(a.get("komu") or "").strip() or (a[SKUTEK] if SKUTEK in a else _skutek_kroku(a)[0]):
        return False
    if a.get("przycisk"):
        return bool(_WYSLIJ.match(a["przycisk"]))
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


def _krok(_p: Praca, a: dict) -> str:
    """Po kliknięciu „Zatwierdź”: program na przód, potem przycisk po nazwie (świeży odczyt okna) albo skrót."""
    _sprawdz_krok(a)
    _wymagaj(zm.DOSTEPNOSC)
    mac = _mac()
    if mac.pid_aplikacji(a["aplikacja"]) is None:
        raise BladPamieci(f"program {a['aplikacja']} nie jest już uruchomiony; nic nie zrobiłem")
    mac.otworz_aplikacje(a["aplikacja"])
    time.sleep(1.0)
    if a.get("skrot"):
        mac.klawisz(_skrot(a["skrot"]))
        time.sleep(1.5)
        return f"Naciśnięto {_skrot(a['skrot'])} w programie {a['aplikacja']}."
    szukany = a["przycisk"].strip().casefold()
    _, wezly = mac.drzewo(mac.pid_aplikacji(a["aplikacja"]))
    pasuje = [w for w in wezly if _napis(w.rola, w.nazwa, w.wartosc).strip().casefold() == szukany and not w.haslo]
    pasuje.sort(key=lambda w: w.rola == "StaticText")  # sam tekst dopiero, gdy nie ma przycisku o tej nazwie
    if not pasuje:
        widac = sorted({w.nazwa.strip() for w in wezly if w.rola in ("Button", "MenuItem") and (w.nazwa or "").strip()})
        raise BladPamieci(
            f"w oknie programu {a['aplikacja']} nie ma już przycisku „{a['przycisk']}”, więc nic nie kliknąłem. "
            f"Widoczne przyciski: {', '.join(widac[:30]) or 'żadne'}. Kamil przygotuje ten krok jeszcze raz."
        )
    wynik = mac.kliknij_wezel(pasuje[0])
    time.sleep(1.5)
    return f"{wynik[:1].upper()}{wynik[1:]} w programie {a['aplikacja']}."


POLECENIE_S = 120
POLECENIE_MAX_S = 600
WYJSCIE_MAX = 8000
# Programy z Homebrew i instalatorów: aplikacja z Docka dostaje od macOS tylko /usr/bin:/bin:/usr/sbin:/sbin.
DODATKOWE_SCIEZKI = ("/opt/homebrew/bin", "/opt/homebrew/sbin", "/usr/local/bin")


def _limit(a: dict) -> int:
    return max(1, min(int(a.get("sekundy") or POLECENIE_S), POLECENIE_MAX_S))


def _podglad_polecenia(_p: Praca, a: dict) -> Podglad:
    polecenie = (a.get("polecenie") or "").strip()
    if not polecenie:
        raise BladPamieci("podaj polecenie, np. brew install --cask signal")
    return Podglad(
        "Polecenie w Terminalu na Twoim Macu",
        dwa("{}\n\nPolecenie (zsh, w katalogu domowym, najwyżej {} s):\n{}", a["co"], _limit(a), polecenie),
    )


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
    t = ukryj(t).strip()
    return t if len(t) <= WYJSCIE_MAX else f"(początek ucięty)\n{t[-WYJSCIE_MAX:]}"


def _polecenie(_p: Praca, a: dict) -> str:
    """Po kliknięciu „Zatwierdź”: polecenie w zsh na Macu właściciela, poza piaskownicą, z jego uprawnieniami."""
    polecenie, limit = (a.get("polecenie") or "").strip(), _limit(a)
    if not polecenie:
        raise BladPamieci("puste polecenie; nic nie uruchomiłem")
    try:
        w = subprocess.run(  # noqa: S603 - polecenie zatwierdził właściciel na karcie, słowo w słowo
            ["/bin/zsh", "-lc", polecenie],
            cwd=Path.home(),
            env=_srodowisko_polecenia(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=limit,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        czesc = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return f"Polecenie przerwane po {limit} s. Wyjście do tej chwili:\n{_przytnij(czesc) or '(puste)'}"
    wyjscie = _przytnij("\n".join(x for x in (w.stdout, w.stderr) if x and x.strip())) or "(puste)"
    stan = "wykonane" if w.returncode == 0 else f"zakończone błędem (kod {w.returncode})"
    return f"Polecenie {stan}. Wyjście:\n{wyjscie}"


def _otworz_program(_p: Praca, a: dict) -> str:
    nazwa = str(a.get("nazwa") or "").strip().removesuffix(".app").strip()
    if system.windows():
        nazwa = re.sub(r"\.exe$", "", nazwa, flags=re.I)
    if not nazwa or nazwa.startswith("-") or "/" in nazwa or (system.windows() and re.search(r"[\\:]", nazwa)):
        raise BladPamieci(
            f"podaj samą nazwę programu, np. {_tu('Signal, Kalkulator, Safari, LibreOffice', 'Excel, Outlook, Notatnik')}"
        )
    programy, tu = _programy(), _tu("na tym Macu", "na tym komputerze")
    try:
        otwarty = programy.otworz_program(nazwa)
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
    wynik = f"Otwarto program „{nazwa}” (jest z przodu)."
    if _zgoda(zm.DOSTEPNOSC):
        return wynik + f" Dalej: ekran_drzewo z aplikacja={nazwa}, żeby zobaczyć jego okno."
    return wynik + " Żeby czytać jego okno i klikać: " + brak_zgody(zm.DOSTEPNOSC)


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


def prosba_o_zgode(zgoda: str) -> Dwujezyczny:
    z = zm.ZGODY[zgoda]
    tekst = z_przekladem(
        f"Żeby {z.po_co} na Twoim Macu, potrzebuję zgody macOS „{z.nazwa}”. Otworzyłem Ustawienia systemowe › "
        f"Prywatność i ochrona › {z.nazwa}: {z.jak}. Sprawdzam to sam i od razu działam dalej.",
        f"To {z.en[1]} on your Mac, I need the macOS permission “{z.en[0]}”. I opened {_gdzie_en(z)} I check it myself "
        "and carry on right away.",
    )
    if adres := link_zgody(zgoda):
        link = dwa("Gdy okno Ustawień się zamknęło, otworzy je ten link (działa na tym Macu): {}", adres)
        tekst = polacz(tekst, link, sep=" ")
    return tekst


def _popros_o_zgode(p: Praca, a: dict) -> str:
    zgoda = str(a.get("zgoda") or "").strip()
    if zgoda not in zm.ZGODY:
        raise BladPamieci("zgoda: " + ", ".join(f"{k} ({v.po_co})" for k, v in zm.ZGODY.items()))
    z = zm.ZGODY[zgoda]
    if _zgoda(zgoda):
        return f"Zgoda „{z.nazwa}” już jest. Kontynuuj to samo zadanie (np. ekran_drzewo)."
    zm.popros_systemowo(zgoda)
    zm.otworz_ustawienia(zgoda)
    tekst = str(wersja(prosba_o_zgode(zgoda), p.en))
    w_watku = False
    if p.postep is not None and tekst not in p.postepy:
        p.postep(tekst)
        p.postepy.append(tekst)
        w_watku = True
    # Nikt nie patrzy (człowiek od 5 minut nie dotyka Maca): nie czekamy, prośba zostaje w wątku.
    nikt = (zm.bezczynnosc_s() or 0) >= NIEOBECNY_S
    sekundy = 0 if nikt else max(0, min(int(a.get("sekundy") or CZEKAJ_NA_ZGODE_S), 120))
    koniec = time.monotonic() + sekundy
    while time.monotonic() < koniec:
        time.sleep(2)
        if _zgoda(zgoda):
            return f"Zgoda „{z.nazwa}” włączona. Kontynuuj to samo zadanie od miejsca, w którym przerwałeś."
    dalej = (
        "Prośba z instrukcją i linkiem jest już w wątku."
        if w_watku
        else f"Napisz właścicielowi w odpowiedzi dokładnie to: „{tekst}”"
    )
    restart = (
        " macOS może po włączeniu poprosić o ponowne uruchomienie OpenKamil („Zakończ i otwórz ponownie”); wtedy "
        "zadanie wróci, gdy właściciel napisze do Kamila jeszcze raz."
        if zgoda == zm.NAGRYWANIE
        else ""
    )
    return (
        f"Zgody „{z.nazwa}” jeszcze nie ma (czekałem {sekundy} s). Ustawienia są otwarte na Macu. {dalej} Zakończ "
        "odpowiedź jednym zdaniem, że czekasz na włączenie. Gdy właściciel napisze, że włączył, wywołaj to narzędzie "
        f"jeszcze raz i kontynuuj zadanie.{restart}"
    )


@router.get(SCIEZKA_ZGODY)
def otworz_ustawienia_z_linku(request: Request, co: str = "", bilet: str = "") -> HTMLResponse:
    from openkamil.narzedzia import _lokalny
    from openkamil.przegladarka.narzedzia_przegladarki import _strona

    if not _lokalny(request) or not hmac.compare_digest(bilet.encode(), _BILET.encode()) or co not in zm.ZGODY:
        return _strona(
            "Ten link nie działa",
            "Link jest nieważny albo otwarto go na innym komputerze. Otwórz go na "
            f"{_tu('Macu, na którym', 'komputerze, na którym')} pracuje Kamil, albo poproś Kamila o nowy.",
            ok=False,
            kod=403,
        )
    z = zm.ZGODY[co]
    try:
        zm.popros_systemowo(co)
        zm.otworz_ustawienia(co)
    except (OSError, subprocess.SubprocessError):
        return _strona(
            "Nie udało się otworzyć Ustawień",
            f"Otwórz sam: Ustawienia systemowe › Prywatność i ochrona › {z.nazwa} i włącz tam OpenKamil.",
            ok=False,
            kod=503,
        )
    return _strona(
        f"Otworzyłem: {z.nazwa}",
        f"W Ustawieniach systemowych, na liście „{z.nazwa}”: {z.jak}. Kamil sam sprawdzi zgodę i będzie działał dalej.",
        ok=True,
    )


def narzedzia() -> list[Narzedzie]:
    from openkamil.ekran import windows_apki
    from openkamil.narzedzia import Narzedzie

    na_ekranie = f"Działa na ekranie komputera właściciela ({_tu('macOS', 'Windows')})."
    return [
        *windows_apki.narzedzia(),
        Narzedzie(
            "ekran_otworz_program",
            _tu(
                "Uruchom program na Macu właściciela albo wyciągnij go na przód, jak kliknięcie w Docku (np. Signal, "
                "Kalkulator, Safari, LibreOffice). ",
                "Uruchom program na komputerze właściciela albo wyciągnij go na przód, jak kliknięcie na pasku zadań (np. "
                "Excel, Word, Outlook, Teams, Notatnik, Eksplorator, program do faktur). ",
            )
            + "Gdy programu nie ma, zwraca podobne zainstalowane programy. Otwarcie "
            "niczego nie wysyła; potem ekran_drzewo pokaże jego okno. " + na_ekranie,
            {"nazwa": ("string", True, "nazwa programu, np. Signal")},
            _co_dalej(_otworz_program),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_popros_o_zgode",
            "Poproś właściciela o zgodę macOS, gdy narzędzie mówi, że jej brakuje: dostepnosc (czytanie okien, "
            "klikanie, pisanie), nagrywanie (zrzuty ekranu), kalendarz, kontakty albo zaproszenia (Kalendarz dodaje "
            "zaproszonych). Otwiera na Macu właściwe miejsce w Ustawieniach "
            "systemowych, pisze w wątku, co włączyć (z linkiem, który otworzy je ponownie), i czeka, aż zgoda będzie. "
            "Gdy zgoda już jest, wraca od razu. " + na_ekranie,
            {
                "zgoda": ({"type": "string", "enum": list(zm.ZGODY)}, True, "nazwa zgody z błędu narzędzia"),
                "sekundy": (
                    "integer",
                    False,
                    f"ile najwyżej czekać na włączenie, do 120 (domyślnie {CZEKAJ_NA_ZGODE_S})",
                ),
            },
            _co_dalej(_popros_o_zgode),
            "Po „włączona” wróć do przerwanego kroku tego samego zadania.",
            wlaczone=wlaczone,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_drzewo",
            "Odczytaj, co jest w oknie programu z przodu (albo wskazanego): ponumerowane elementy z rolą, nazwą, "
            "wartością i środkiem na ekranie. W arkuszu komórki mają nazwy jak A6. " + na_ekranie,
            {
                "aplikacja": ("string", False, "nazwa programu, np. LibreOffice; brak: program z przodu"),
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
            "Zrzut ekranu jako obraz, gdy drzewo nie wystarcza (np. wykres, obrazek). " + na_ekranie,
            {},
            _co_dalej(_zrzut),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
            czyta=True,
        ),
        Narzedzie(
            "ekran_kliknij",
            "Kliknij element z ostatniego ekran_drzewo (nr) albo punkt (x, y). " + na_ekranie,
            {
                "nr": ("integer", False, "numer elementu z ekran_drzewo"),
                "x": ("integer", False, "współrzędna x punktu"),
                "y": ("integer", False, "współrzędna y punktu"),
            },
            _co_dalej(_kliknij),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_wpisz",
            "Wpisz tekst z klawiatury tam, gdzie jest kursor. \\t to Tab (następna komórka), \\n to Enter. "
            + na_ekranie,
            {"tekst": ("string", True, "tekst do wpisania")},
            _co_dalej(_wpisz),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_wybierz_plik",
            f"Wskaż plik w otwartym oknie „Otwórz / Wybierz plik” dowolnego programu na {_tu('Macu', 'komputerze')} (np. załącznik w programie "
            "pocztowym, plik w formularzu programu): plik z tego zlecenia albo z katalogów udostępnionych Kamilowi. "
            "Najpierw kliknij w programie „Dołącz” albo „Otwórz”, żeby okno się pokazało. " + na_ekranie,
            {"plik": ("string", True, "nazwa pliku z tego zlecenia, np. raport.pdf")},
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
                )
            },
            _co_dalej(_klawisz),
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_otworz",
            f"Otwórz plik z {_tu('Maca', 'komputera')} właściciela (jego katalog domowy, bez plików ukrytych) w domyślnym "
            "albo wskazanym programie. Sam program bez pliku: ekran_otworz_program. " + na_ekranie,
            {
                "sciezka": ("string", True, "ścieżka pliku albo sama nazwa pliku z udostępnionego katalogu"),
                "aplikacja": ("string", False, "np. LibreOffice"),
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
            f"Ostatni krok: zapis zmian w programie ({_tu('Cmd', 'Ctrl')}+S). Nie zapisuje od razu: człowiek dostaje przycisk "
            "„Zatwierdź” z opisem zmian, a zapis wykona się dokładnie raz po kliknięciu. Inny ostatni krok (wyślij, "
            "drukuj, zamknij, usuń, eksportuj): ekran_zatwierdz_krok.",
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
            "Po wywołaniu nic więcej nie rób na ekranie; napisz krótko, co czeka na zatwierdzenie.",
            powtarzalne=True,
            podglad=_podglad_zapisz,
            wlaczone=na_komputerze_czlowieka,
            dla=wlasciciela,
        ),
        Narzedzie(
            "ekran_zatwierdz_krok",
            f"Ostatni krok w programie na {_tu('Macu', 'komputerze')}, którego nie da się cofnąć: przycisk albo skrót (także Enter), który wysyła, kupuje, drukuje, "
            f"eksportuje, zamyka albo usuwa (np. „Wyślij” w Signalu albo {_tu('Poczcie, cmd+p, cmd+q', 'Outlooku, ctrl+p, alt+f4')}). "
            "Nie robi go od razu: "
            "człowiek dostaje kartę z opisem, a po „Zatwierdź” Kamil wyciąga program na przód i sam klika ten przycisk "
            "albo naciska skrót, dokładnie raz. " + na_ekranie,
            {
                "aplikacja": ("string", True, "program, np. Signal"),
                "co": ("string", True, "co się stanie, prostym językiem, np. „wyślę Ani w Signalu: Będę o 10”"),
                "przycisk": ("string", False, "dokładna nazwa przycisku lub pozycji menu z ekran_drzewo, np. Wyślij"),
                "skrot": (
                    "string",
                    False,
                    f"albo skrót zamiast przycisku, np. {_tu('cmd+enter, cmd+p', 'ctrl+enter, ctrl+p')}",
                ),
                "plik": ("string", False, "nazwa pliku, gdy krok dotyczy pliku"),
                "komu": ("string", False, "gdy krok wysyła wiadomość: do kogo (imię, nazwa rozmowy albo adres)"),
            },
            _co_dalej(_krok),
            "Wszystko przed tym krokiem (wpisanie, załącznik) zrób sam; po wywołaniu nic więcej nie rób na ekranie.",
            powtarzalne=True,
            podglad=_podglad_krok,
            dzialanie=_dzialanie_krok,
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
            "brew install, open -a z opcjami, osascript, git w jego projekcie, ustawienia przez defaults). Od "
            "razu wykona się samo sprawdzenie stanu Maca (uptime, sw_vers, df, vm_stat, ps, top -l 1, system_profiler, "
            "pmset -g, sysctl nazwa, diskutil list, drukarki: lpstat, ippfind; sieć: networksetup -get…, ifconfig), także "
            "kilka naraz przez ; i przesianych przez | grep, head, sort, oraz proste polecenie, które właściciel sam napisał w wiadomości. Każde inne widzi "
            "najpierw na karcie, a po „Zatwierdź” wykona się raz w zsh w jego katalogu domowym i dostaniesz zadanie z powrotem z "
            "wynikiem. Do zwykłej pracy na plikach i obliczeń wystarczy piaskownica "
            "(kod_uruchom, powloka_uruchom), a program otworzysz bez pytania przez ekran_otworz_program. " + na_ekranie,
            {
                "polecenie": ("string", True, "polecenie zsh, dokładnie to, co się wykona"),
                "co": ("string", True, "po co i co zmieni, prostym językiem, np. „zainstaluję Signal z Homebrew”"),
                "sekundy": ("integer", False, f"limit czasu, do {POLECENIE_MAX_S} (domyślnie {POLECENIE_S})"),
            },
            _polecenie,
            "Bez sudo i bez haseł: gdy polecenie ich wymaga, poproś właściciela, żeby uruchomił je sam.",
            powtarzalne=True,
            podglad=_podglad_polecenia,
            tylko_karta=True,
            doslownie=proste_polecenie,
            bez_karty=lambda a: tylko_odczyt(a.get("polecenie") or ""),
            wlaczone=wlaczone,
            dla=wlasciciela,
        ),
    ]
