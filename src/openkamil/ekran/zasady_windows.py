"""Zgody na Windowsie: które skróty, przyciski i pliki to ostateczny krok. Same zasady co na Macu, inne klawisze.

Tu są tylko reguły, bez wywołań systemu; pyta o nie `narzedzia_ekranu.py`.
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any

from openkamil.ekran.wezel import ADRES

# --- skróty ------------------------------------------------------------------------------------------------------------
_MODY = {"control": "ctrl", "cmd": "ctrl", "command": "ctrl", "option": "alt", "windows": "win"}
_KOLEJNOSC = ("ctrl", "alt", "shift", "win")
_KLAWISZE = {"return": "enter", "space": "spacja", "del": "delete", "escape": "esc"}

ZAPIS = "ctrl+s"
NA_STALE = frozenset({"shift+delete"})  # Eksplorator: z pominięciem Kosza
OSTATECZNE_SKROTY = NA_STALE | {
    ZAPIS,
    "ctrl+shift+s",
    "shift+f12",
    "alt+shift+f2",
    "ctrl+p",
    "ctrl+shift+f12",
    "alt+f4",
    "ctrl+f4",
    "ctrl+w",
    "ctrl+shift+w",
    "ctrl+q",
}
_WYSYLA = frozenset({"ctrl+enter", "alt+s"})  # Outlook, Teams i czaty na stronach
WYSYLKI = _WYSYLA | {"enter"}


def skrot(tekst: str) -> str:
    """Jeden zapis skrótu: ctrl, alt, shift, win i klawisz. „cmd” z Maca to tu Ctrl."""
    *mody, klawisz = [x.strip().lower() for x in tekst.split("+") if x.strip()] or [""]
    mody = [_MODY.get(m, m) for m in mody]
    znane = [m for m in _KOLEJNOSC if m in mody]
    return "+".join([*znane, *(m for m in mody if m not in _KOLEJNOSC), _KLAWISZE.get(klawisz, klawisz)])


def symbole(tekst: str) -> str:
    """Tak, jak pokazuje je menu programu: Ctrl+Shift+P."""
    return "+".join(x.capitalize() for x in skrot(tekst).split("+"))


def niemozliwy(s: str) -> str:
    """Skrót, którego nie da się nacisnąć za człowieka albo odebrałby Kamilowi ekran."""
    if s == "ctrl+alt+delete":
        return (
            "Ctrl+Alt+Delete Windows przyjmuje tylko z prawdziwej klawiatury. Zawieszony program zamkniesz przez "
            "windows_polecenie, a listę programów pokaże ekran_klawisz ctrl+shift+esc."
        )
    if s == "win+l":
        return (
            "Win+L blokuje ekran, a odblokować go może tylko człowiek hasłem albo PIN-em, więc praca na ekranie by się "
            "urwała. Gdy właściciel naprawdę chce zablokować komputer, zrób to na końcu przez windows_polecenie."
        )
    return ""


def wysyla(s: str, prog: dict) -> bool:
    """Ctrl+Enter i Alt+S wysyłają w poczcie i czatach; w Excelu, Wordzie i edytorach kodu to zwykła praca."""
    return s in _WYSYLA and prog["kategoria"] not in ("utilities", "developer-tools")


# Tu litera bez pola tekstowego działa jak skrót: „Z” w okienku z przyciskiem „Zapisz” naciska go bez pytania.
_LITERA_NACISKA = ("Button", "MenuItem", "Menu", "MenuBar", "Tab", "CheckBox", "RadioButton")


def litera_naciska(f: dict) -> str:
    if f.get("rola") not in _LITERA_NACISKA:
        return ""
    return (
        f"klawiatura stoi na „{f.get('nazwa') or 'przycisku bez nazwy'}”, a nie w polu tekstowym; litera zadziałałaby "
        "tu jak skrót i mogłaby coś nacisnąć. Kliknij najpierw pole, w którym chcesz pisać (ekran_drzewo, potem "
        "ekran_kliknij), a przycisk albo pozycję menu naciśnij przez ekran_kliknij."
    )


# „%temp%”, „%appdata%\\Firma”: folder wpisany zmienną Windowsa, a nie polecenie.
_FOLDER_ZE_ZMIENNEJ = re.compile(r"\s*\"?%[\w()]+%(?:\\[^\"&|<>%]*)?\"?\s*")


def uruchomi(teksty: list[str]) -> str:
    """Czemu nie nacisnąć Entera tam, gdzie wpisany tekst idzie do wykonania: ta sama ocena co w windows_polecenie.
    Pusto, gdy to folder, strona, program albo polecenie, o które i tam nikt nie pyta."""
    from openkamil.ekran import skutek_windows, windows_apki
    from openkamil.ekran.zlozone_windows import CMD, PS, dla_okna_uruchamiania

    # Kiedy zaczęło się zadanie, stąd nie wiadomo. Bez daty pyta o każdy plik poza folderem tymczasowym, a z datą
    # „teraz” także o to, co w tymczasowym już leży.
    daty = (None, datetime.now(UTC))
    for t in dict.fromkeys(x.strip() for x in teksty):
        if not t or _FOLDER_ZE_ZMIENNEJ.fullmatch(t):
            continue
        # tu `|` i `;` nie dzielą wiersza: po nazwie PowerShella całość dostaje on
        oceny = [(t, CMD), *((x, PS) for x in [dla_okna_uruchamiania(t)] if x)]
        if not windows_apki.tajne(t) and not any(
            skutek_windows.przejrzyj(x, od, jezyk=jezyk).ryzyko for x, jezyk in oceny for od in daty
        ):
            continue
        return (
            "To, co stoi w tym polu, uruchomiłoby się jak polecenie, którego skutku człowiek stąd nie zobaczy. Wyczyść "
            "pole i wywołaj windows_polecenie z tym samym poleceniem: zlecone pójdzie od razu, a inne pokaże człowiekowi "
            "na karcie, co zmieni. Sam folder, program i adres strony możesz tu wpisywać dalej."
        )
    return ""


_POZYCJE = ("ListItem", "List", "TreeItem", "Outline", "Image")


def usuwa_pozycje(s: str, f: dict) -> str:
    """Delete na liście usuwa plik, wiadomość albo wpis, a w polu tekstowym i w komórce arkusza tylko znaki."""
    if s not in ("delete", "ctrl+d"):
        return ""
    rola, nazwa = f.get("rola") or "", f.get("nazwa") or ""
    if rola not in _POZYCJE and not (rola == "Cell" and not ADRES.match(nazwa)):
        return ""
    co = f"„{nazwa}”" if nazwa else "to, co zaznaczone"
    return (
        f"{s} usunie tu {co}. Wywołaj ekran_zatwierdz_krok z skrot={s}, aplikacja i co (co dokładnie zniknie): człowiek "
        "zatwierdzi to jednym kliknięciem, a Kamil sam naciśnie ten klawisz."
    )


def pod_litera(s: str, wezly: list[Any]) -> list[Any]:
    """Elementy, które naciska Alt i litera (podkreślona w nazwie przycisku)."""
    m = re.fullmatch(r"alt\+(?:shift\+)?(\w)", s)
    if not m:
        return []
    return [w for w in wezly if _litera(getattr(w.el, "skrot", "")) == m.group(1)]


def _litera(dostep: str) -> str:
    """„Alt+Z” → „z”. Wstążka Office'a podaje kilka klawiszy po kolei („Alt, H, S”); to nie jest jeden skrót."""
    czesci = [c.strip().casefold() for c in re.split(r"[+,]", dostep) if c.strip()]
    return czesci[-1] if "," not in dostep and czesci and len(czesci[-1]) == 1 else ""


# --- przyciski ---------------------------------------------------------------------------------------------------------
_PRZYCISKI = re.compile(
    r"^\W*(?:nie zapisuj|don.t save|discard|odrzuć zmiany|zastąp|replace the file|wystaw|zaksięguj|issue invoice|"
    r"opróżnij kosz|empty recycle bin|odinstaluj|uninstall|formatuj|format disk|wyloguj|sign out|log off|"
    r"zamknij system|shut down|uruchom ponownie|restart now)\b",
    re.I,
)
_NIEGROZNE = re.compile(
    r"^\W*(?:anuluj|cancel|pomoc|help|szukaj|search|znajdź|find|filtruj|filter|odśwież|refresh|przeglądaj|browse|wstecz|"
    r"back|wyczyść filtr|clear filter)\b",
    re.I,
)


def ostateczny(nazwa: str) -> bool:
    """Przyciski Windowsa i programów firmowych, których nie ma na wspólnej liście."""
    return bool(_PRZYCISKI.match(nazwa or ""))


def nieznany_enter(f: dict) -> list[str]:
    """Przyciski okna, z których Enter naciśnie jeden, a program nie mówi który. Pusto, gdy Enter niczego nie naciska
    albo żaden przycisk niczego nie zatwierdza."""
    if f.get("rola") in ("TextArea", "WebArea", "Cell") or f.get("podrola") == "SearchField":
        return []
    nazwy = list(f.get("nieznany") or [])
    return nazwy if any(not _NIEGROZNE.match(n) for n in nazwy) else []


# --- pliki -------------------------------------------------------------------------------------------------------------
# Windows ma własną listę groźnych rodzajów (`windows_system.grozny_typ`), ale nie zna wszystkich. Tu są te, których na niej
# brakuje albo które zależą od wersji Windowsa.
_URUCHAMIA = frozenset(
    ".exe .com .bat .cmd .ps1 .psm1 .ps1xml .psc1 .psd1 .cdxml .vbs .vbe .js .jse .wsf .wsh .wsc .ws .sct .hta .scr .pif "
    ".cpl .msc .msi .msp .mst .msix .msixbundle .appx .appxbundle .appinstaller .application .appref-ms .xbap .gadget "
    ".reg .inf .lnk .url .website .scf .library-ms .search-ms .searchconnector-ms .settingcontent-ms .chm .hlp "
    ".jar .jnlp .py .pyw .pyz .pyzw .pyc .sh .bash .pl .rb .php .lua .ahk .au3 "
    ".xll .wll .xla .xlam .ppa .ppam "
    ".rdp .rdg .diagcab .diagpkg .diagcfg .theme .themepack .deskthemepack .cab .iso .img .vhd .vhdx".split()
)
# Na liście Windowsa, a jednak zwykłe dokumenty albo dane: baza Accessa, poczta Outlooka, certyfikat, rysunek Visio.
_TYLKO_DOKUMENT = frozenset(".mdb .pst .cer .crt .der .vss .vst .vsw .vsx .vtx .prf .tmp .mat".split())
# Pokazują treść każdego pliku i niczego z niej nie wykonują. Worda i Excela tu nie ma: dodatek (.wll, .xll) uruchamiają.
_EDYTORY = re.compile(
    r"^(?:notatnik|notepad(?:\+\+|2|3)?|wordpad|visual studio code|vs ?code|code|vscodium|sublime[ _]text|"
    r"(?:windows )?powershell[ _]ise|g?vim|nvim|nano)$",
    re.I,
)
# Programy z oknem (albo bez żadnego), które plik wykonują. Te z konsoli rozpoznaje nagłówek ich pliku.
_WYKONUJE = re.compile(
    r"\b(?:python\w*|pyw?|ipython|powershell|pwsh|cmd|wscript|cscript|windows script host|mshta|html application host|"
    r"node(?:\.?js)?|deno|bun|javaw?|jre|rundll32|regsvr32|msiexec|regedit|regedt32|mmc|git[ -]bash|bash|wsl\w*|"
    r"w?perl|rubyw?|php|lua\w*|autohotkey\w*|autoit\w*|wt|windowsterminal|windows terminal|wiersz poleceni?a|"
    r"command prompt)\b|^terminal$",
    re.I,
)


def edytor(aplikacja: str) -> bool:
    return bool(_EDYTORY.match(aplikacja.strip().casefold().removesuffix(".exe")))


def uruchamia(plik: Path) -> bool:
    """Rodzaj pliku, którego otwarcie uruchamia program albo zmienia system, zamiast coś pokazać."""
    e = plik.suffix.casefold()
    return bool(e) and (e in _URUCHAMIA or e in os.environ.get("PATHEXT", "").casefold().split(";"))


def tylko_dokument(plik: Path) -> bool:
    return plik.suffix.casefold() in _TYLKO_DOKUMENT


def wykonuje(aplikacja: str, adres: str, podsystem: int | None) -> bool:
    """Program, który wskazany plik wykona albo przyjmie jako polecenie: interpreter, powłoka, każdy program z konsoli."""
    nazwa = PureWindowsPath(adres).stem  # „…\\pythonw.exe”, „shell:AppsFolder\\{…}\\cmd.exe”
    return podsystem == 3 or bool(_WYKONUJE.search(aplikacja) or _WYKONUJE.search(nazwa))


# Ustawienia programów, hasła i poczta: tego Kamil nie otwiera ani nie nadpisuje.
_UKRYTE = frozenset(("appdata", "application data", "programdata", "$recycle.bin", "system volume information"))
_ZLE_ZNAKI = re.compile(r'[<>:"|?*]')
_ZAJETE = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)", re.I)


def ukryte(katalog: Path, czesci: tuple[str, ...]) -> bool:
    """Ukryty plik albo folder Windowsa (atrybut, nie kropka) i dane programów w AppData."""
    if any(c.casefold() in _UKRYTE for c in czesci):
        return True
    p = katalog
    for c in czesci:
        p = p / c
        try:
            atrybuty = getattr(p.stat(), "st_file_attributes", 0)
        except OSError:
            return False  # nowy plik, którego jeszcze nie ma
        if atrybuty & 0x2:  # FILE_ATTRIBUTE_HIDDEN
            return True
    return False


def zla_nazwa(czesci: tuple[str, ...]) -> str:
    """Czemu Windows nie zapisze takiej nazwy (dwukropek otwiera też ukryty strumień pliku); pusto: dobra."""
    for c in czesci:
        if m := _ZLE_ZNAKI.search(c):
            return f"nazwa „{c}” ma znak {m.group()}, którego Windows nie przyjmuje w nazwach plików"
        if _ZAJETE.match(c) or c != c.rstrip(" ."):
            return f"nazwy „{c}” Windows nie przyjmuje"
    return ""
