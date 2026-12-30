"""Skrypty PowerShella, które tylko czytają: Kamil uruchamia je bez karty, bo nie ma o co pytać.

Nie szukamy w skrypcie złych słów, bo tę listę zawsze da się obejść (alias, zmienna, `-EncodedCommand`, `iex`, zagnieżdżony
powershell albo cmd). Jest odwrotnie: czytamy cały skrypt znak po znaku według małej, ścisłej gramatyki, a każde polecenie,
parametr, metoda i typ musi być na liście odczytów. Czego tu nie ma albo czego nie rozumiemy, to zmiana i idzie na kartę.

Zasady, które trzymają to w całości:
- polecenie to zawsze nazwa wpisana wprost (bez `&`, `.`, zmiennej ani napisu w tym miejscu), pełna albo znany alias;
- parametr pełną nazwą z listy tego polecenia, bez skrótów i bez `-Nazwa:wartość`;
- metoda tylko z listy takich, które na żadnym obiekcie nic nie zmieniają; przypisać można tylko do zwykłej zmiennej, nigdy
  do właściwości (`$arkusz.Range("A1").Value2 = 5` to zmiana);
- ścieżka musi dać się odczytać ze skryptu i przejść `wolno_sciezke` (udostępnione foldery, bez haseł i danych Kamila);
- treść pliku czyta tylko `Otworz-DoOdczytu` (sam pilnuje folderów w chwili otwarcia) albo osobne narzędzia do plików.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

MAKS_ZNAKOW = 20_000
MAKS_GLEBOKO = 40
# PowerShell czyta te znaki jak zwykły cudzysłów i kończy nimi napis, więc napis „po polsku” znaczyłby co innego niż widać.
CUDZYSLOWY = "“”„‟‘’‚‛"
_ZLE_ZNAKI = re.compile(f"[{CUDZYSLOWY}\\x00-\\x08\\x0b\\x0c\\x0e-\\x1f\\x7f]")

DOWOLNY, BLOK, PRZELACZNIK, SCIEZKA = "dowolny", "blok", "przelacznik", "sciezka"
W_LOCIE = "w-locie"  # ścieżka, którą i tak sprawdza `Otworz-DoOdczytu`: znaną oceniamy od razu, żeby zapytać kartą
STALE = "stale"  # wśród wymaganych: argument opisany wyrażeniem regularnym
_BLEDY = re.compile(r"(?:SilentlyContinue|Continue|Stop|Ignore)", re.I)
WZOR = re.compile(
    r"[^\\/:]+"
)  # bez folderu: -Filter „..\\inny\\*” sięgnąłby dalej, a „\\\\serwer\\drukarka” do obcego komputera
# Lista zainstalowanych programów; reszta rejestru bywa miejscem na hasła.
REJESTR = re.compile(
    r"(?:HKLM|HKCU):\\Software\\(?:WOW6432Node\\)?Microsoft\\Windows\\CurrentVersion\\Uninstall\\\*", re.I
)
_USTAWIENIA = re.compile(r"ms-settings:[a-z-]*", re.I)
_OKNA_EKSPLORATORA = re.compile(r"Shell\.Application", re.I)
_KLASY = re.compile(
    r"(?:CIM_|Win32_)(?:OperatingSystem|ComputerSystem|Processor|LogicalDisk|DiskDrive|DiskPartition|PhysicalMemory|BIOS|"
    r"BaseBoard|Printer|PrintJob|Battery|VideoController|DesktopMonitor|NetworkAdapter|NetworkAdapterConfiguration|"
    r"QuickFixEngineering|Service|TimeZone|SoundDevice|PnPEntity|USBControllerDevice|SystemEnclosure|PageFileUsage)",
    re.I,
)


@dataclass(frozen=True)
class _Polecenie:
    parametry: dict[str, str | re.Pattern[str]] = field(default_factory=dict)
    kolejne: tuple[str | re.Pattern[str], ...] = ()  # argumenty bez nazwy; ostatni rodzaj powtarza się, gdy `wiele`
    wiele: bool = False
    wymaga: frozenset[str] = frozenset()  # jeden z tych rodzajów musi się pojawić (np. ścieżka)


def _p(
    parametry: str = "",
    przelaczniki: str = "",
    kolejne: tuple = (),
    wiele: bool = False,
    wymaga: str = "",
    **inne: object,
) -> _Polecenie:
    spis: dict = {n.casefold(): DOWOLNY for n in parametry.split()}
    spis |= {n.casefold(): PRZELACZNIK for n in przelaczniki.split()}
    spis |= {n.casefold(): r for n, r in inne.items()}
    return _Polecenie(spis, kolejne, wiele, frozenset(wymaga.split()))


_D = (DOWOLNY,)
# Na początku potoku: skąd biorą się dane.
_ZRODLA: dict[str, _Polecenie] = {
    "get-process": _p("Name Id", "Module FileVersionInfo", _D),
    "get-service": _p("Name DisplayName", "", _D),
    "get-date": _p("Date Format UFormat Year Month Day Hour Minute Second", "", _D),
    "get-ciminstance": _p("Filter Property", "", (_KLASY,), ClassName=_KLASY),
    "get-computerinfo": _p("Property", "", _D),
    "get-hotfix": _p(),
    "get-culture": _p(),
    "get-uiculture": _p(),
    "get-winuserlanguagelist": _p(),
    "get-timezone": _p("", "ListAvailable"),
    "get-psdrive": _p("", "", (), PSProvider=re.compile("FileSystem", re.I)),
    "get-volume": _p("DriveLetter", "", _D),
    "get-disk": _p("Number", "", _D),
    "get-physicaldisk": _p(),
    "get-printer": _p("", "", (WZOR,), Name=WZOR),
    "get-printjob": _p("", "", (WZOR,), PrinterName=WZOR),
    "get-printerport": _p(),
    "get-pnpdevice": _p("Class Status FriendlyName", "PresentOnly"),
    "get-netadapter": _p("Name", "", _D),
    "get-netipaddress": _p("AddressFamily InterfaceAlias"),
    "get-netipconfiguration": _p("InterfaceAlias", "Detailed All"),
    "get-netconnectionprofile": _p(),
    "get-dnsclientserveraddress": _p("AddressFamily InterfaceAlias"),
    "get-startapps": _p("Name", "", _D),
    "get-appxpackage": _p("Name", "", _D),
    "get-mpcomputerstatus": _p(),
    "get-childitem": _p(
        "Depth Include Exclude", "Recurse File Directory Name", (SCIEZKA, WZOR), wymaga=SCIEZKA,
        Path=SCIEZKA, LiteralPath=SCIEZKA, Filter=WZOR,
    ),  # fmt: skip
    "get-item": _p("", "", (SCIEZKA,), wymaga=SCIEZKA, Path=SCIEZKA, LiteralPath=SCIEZKA),
    "test-path": _p("PathType", "", (SCIEZKA,), wymaga=SCIEZKA, Path=SCIEZKA, LiteralPath=SCIEZKA),
    "get-itemproperty": _p("", "", (REJESTR,), wymaga=STALE, Path=REJESTR),
    "write-output": _p("InputObject", "", _D, wiele=True),
    "write-host": _p("Object Separator ForegroundColor", "NoNewline", _D, wiele=True),
    "write-warning": _p("Message", "", _D),
    "new-timespan": _p("Start End Days Hours Minutes Seconds", "", _D),
    "start-sleep": _p("Seconds Milliseconds", "", _D),
    # Otwiera stronę Ustawień systemu, niczego w nich nie zmienia.
    "start-process": _p("", "", (_USTAWIENIA,), wymaga=STALE, FilePath=_USTAWIENIA),
    # Tylko podgląd otwartych okien Eksploratora: metody tego obiektu i tak muszą być na liście.
    "new-object": _p("", "", (), wymaga=STALE, ComObject=_OKNA_EKSPLORATORA),
    # nasze (windows_skrypty.py)
    "polacz-program": _p("Program", "", _D),
    "otworz-doodczytu": _p("", "", (W_LOCIE,), wymaga=W_LOCIE, Sciezka=W_LOCIE),
    "pokaz-tabele": _p("Zakres Wiersze", "", _D),
}  # fmt: skip
_POROWNANIA = (
    "eq ne gt ge lt le like notlike match notmatch contains notcontains in notin ceq cne cgt cge clt cle clike cnotlike "
    "cmatch cnotmatch ccontains cnotcontains cin cnotin"
)
# Po `|`: przerabiają to, co dostaną. Nie ma tu Select-String, Get-Content ani Get-Item: z potoku otwierają pliki.
_SITA: dict[str, _Polecenie] = {
    "where-object": _p(f"Property Value {_POROWNANIA}", "", (DOWOLNY, DOWOLNY), FilterScript=BLOK),
    # Tylko blok: `ForEach-Object Kill` woła metodę po nazwie.
    "foreach-object": _p("", "", (BLOK,), wiele=True, wymaga=BLOK, Process=BLOK, Begin=BLOK, End=BLOK),
    "sort-object": _p("Property", "Descending Unique CaseSensitive", _D),
    "select-object": _p("Property ExcludeProperty ExpandProperty First Last Skip Index", "Unique", _D),
    "group-object": _p("Property", "NoElement AsHashTable AsString", _D),
    "measure-object": _p("Property", "Sum Average Maximum Minimum Line Word Character", _D),
    "format-table": _p("Property GroupBy", "AutoSize Wrap HideTableHeaders", _D),
    "format-list": _p("Property GroupBy", "", _D),
    "format-wide": _p("Property Column", "AutoSize", _D),
    "out-string": _p("Width", "Stream"),
    "out-null": _p(),
    "convertto-json": _p("Depth", "Compress"),
    "convertto-csv": _p("Delimiter", "NoTypeInformation"),
    "get-unique": _p("", "AsString"),
    "get-member": _p("Name MemberType", "", _D),
}
_ALIASY = {
    "gps": "get-process", "ps": "get-process", "gsv": "get-service", "gcim": "get-ciminstance",
    "gci": "get-childitem", "dir": "get-childitem", "ls": "get-childitem", "gi": "get-item", "gp": "get-itemproperty",
    "echo": "write-output", "write": "write-output", "sleep": "start-sleep", "saps": "start-process",
    "start": "start-process", "where": "where-object", "?": "where-object", "foreach": "foreach-object",
    "%": "foreach-object", "sort": "sort-object", "select": "select-object", "group": "group-object",
    "measure": "measure-object", "ft": "format-table", "fl": "format-list", "fw": "format-wide", "gu": "get-unique",
    "gm": "get-member",
}  # fmt: skip
# Programy systemu (z System32, windows_apki.py pilnuje kolejności folderów) z dokładnymi argumentami.
_PROGRAMY: dict[str, re.Pattern[str]] = {
    n: re.compile(w, re.I)
    for n, w in {
        "ipconfig": r"(/all|/displaydns)?",
        "systeminfo": "",
        "whoami": "(/user|/groups|/priv)?",
        "hostname": "",
        "tasklist": "(/v|/svc)?",
        "netstat": "(-[anorse]+)?",
        "getmac": "(/v)?",
        "arp": "-a",
        "driverquery": "",
        "quser": "",
        "powercfg": "/(list|l|getactivescheme|a|requests)",
    }.items()
}

# Metody, które na żadnym obiekcie, do którego da się tu dojść, nic nie zmieniają. Uwaga na te same nazwy w różnych
# programach: Replace i Insert (Excel, Word), Split (tabela Worda), Resize i Sort (Excel) zmieniają plik, więc ich tu nie ma.
_METODY = frozenset(
    """range cells item sheets worksheets workbooks rows columns offset end address value names charts listobjects
    pivottables paragraphs tables cell words sentences characters bookmarks documents slides shapes presentations folders
    comments fields sections headers footers hyperlinks information computestatistics getdefaultfolder getnamespace
    getitemfromid restrict find findnext getfirst getnext getlast getprevious recipients attachments windows selecteditems
    tostring trim trimstart trimend substring contains startswith endswith toupper tolower padleft padright indexof
    adddays addhours addminutes addmonths addyears toshortdatestring tolocaltime touniversaltime containskey""".split()
)
_TYPY = frozenset(
    "int int32 int64 long double decimal single string char bool boolean datetime timespan array object pscustomobject "
    "psobject ordered math".split()
)
_STATYCZNE: dict[str, frozenset[str]] = {
    "math": frozenset("round floor ceiling abs max min sqrt pow truncate pi e".split()),
    "datetime": frozenset("now today utcnow parse parseexact daysinmonth isleapyear".split()),
    "string": frozenset("join format isnullorempty isnullorwhitespace empty".split()),
    "timespan": frozenset("fromdays fromhours fromminutes fromseconds".split()),
    **dict.fromkeys(
        ("int", "int32", "int64", "long", "double", "decimal"), frozenset(("maxvalue", "minvalue", "parse"))
    ),
    "runtime.interopservices.marshal": frozenset(("getactiveobject",)),
}
_ZMIENNE_SYSTEMU = frozenset(
    "_ args input this null true false home host pid pwd profile ofs error matches stacktrace lastexitcode sender event "
    "eventargs eventsubscriber executioncontext foreach switch myinvocation shellid".split()
)
# Zmienne wstępu (windows_skrypty.py): od nich zależy, co wolno otworzyć `Otworz-DoOdczytu`.
_NASZE = frozenset(
    "okdane okczytanie okprogramy okprocesy okmoje okuwagi okbrak okmiejsce okwy okod okprzed okwindows okstan okbufor okblok "
    "okblad okplik".split()
)
_SRODOWISKO = frozenset(
    "userprofile username computername userdomain os onedrive onedrivecommercial public temp appdata localappdata "
    "programfiles systemroot windir processor_architecture number_of_processors".split()
)

_SLOWO = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z]+)?")
_NAZWA = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Po kropce nie może być nic więcej: `1.program` to dla PowerShella nazwa programu.
_LICZBA = re.compile(r"(?:0x[0-9a-f]+|\d+(?:\.\d+)?)(?:kb|mb|gb|tb)?(?![A-Za-z0-9_]|\.[^.])", re.I)
_OPERATOR = re.compile(
    r"-(?:[ci]?(?:eq|ne|gt|ge|lt|le|like|notlike|match|notmatch|contains|notcontains|in|notin|replace|split|join)|"
    r"and|or|xor|band|bor|bxor|is|isnot|as|f)(?![A-Za-z0-9_-])",
    re.I,
)
_NIE_OPERATOR = re.compile(r"-(?:not|bnot|join|split)(?![A-Za-z0-9_-])", re.I)
_TYP = re.compile(r"\[(?:System\.)?([A-Za-z][A-Za-z0-9.]*)(\[\])?\]", re.I)
_GOLE = re.compile(r"[A-Za-z0-9_*?][A-Za-z0-9_*?.-]*")
_GOLA_SCIEZKA = re.compile(r"(?:[A-Za-z]:|HKLM:|HKCU:)\\[A-Za-z0-9_\\.*-]*", re.I)
_GOLE_USTAWIENIA = re.compile(r"ms-settings:[A-Za-z-]*", re.I)
_BLEDY_DONIKAD = re.compile(r"[2-6*]>[ \t]*\$null(?=[ \t\r\n|;)}]|\Z)", re.I)
_KONIEC_ARGUMENTU = " \t\r\n,)}|;"


class _Zmiana(Exception):  # noqa: N818 - to nie błąd, tylko wynik: tego skryptu nie uznajemy za odczyt
    pass


@dataclass(frozen=True)
class _Zmienna:
    nazwa: str


# Co wiemy o wartości argumentu, zanim skrypt ruszy: części napisu (stałe i zmienne) albo nic (None).
_Wartosc = tuple["str | _Zmienna", ...] | None


class _Czytnik:
    def __init__(self, tekst: str) -> None:
        self.t, self.i, self.gleboko = tekst, 0, 0
        # Zmienna -> (wartość, gdzie w skrypcie ją dostaje).
        self.przypisania: dict[str, list[tuple[_Wartosc, int]]] = {}
        # Argumenty do sprawdzenia na końcu, gdy znamy wszystkie przypisania: rodzaj, wartość, miejsce.
        self.stale: list[tuple[str | re.Pattern[str], _Wartosc, int]] = []

    # --- znaki ---
    def z(self, ile: int = 1) -> str:
        return self.t[self.i : self.i + ile]

    def pasuje(self, wzor: re.Pattern[str]) -> re.Match[str] | None:
        if m := wzor.match(self.t, self.i):
            self.i = m.end()
        return m

    def wez(self, znak: str) -> None:
        if self.z(len(znak)) != znak:
            raise _Zmiana
        self.i += len(znak)

    def odstep(self, nowe_linie: bool = False) -> None:
        while self.i < len(self.t):
            c = self.t[self.i]
            if c in " \t" or (nowe_linie and c in "\r\n"):
                self.i += 1
            elif c == "`" and (m := re.compile(r"`(?:\r\n|\n)").match(self.t, self.i)):  # ciąg dalszy w następnej linii
                self.i = m.end()
            elif c == "#":
                if self.i and self.t[self.i - 1] not in " \t\r\n;{}()":
                    raise _Zmiana
                m = re.compile(r"[^\r\n]*").match(self.t, self.i)
                if re.match(r"#\s*requires", m.group(), re.I):
                    raise _Zmiana
                self.i = m.end()
            else:
                return

    # --- instrukcje ---
    def lista(self, koniec: str) -> None:
        """Instrukcje aż do znaku `koniec` (pusty: do końca skryptu)."""
        self.gleboko += 1
        if self.gleboko > MAKS_GLEBOKO:
            raise _Zmiana
        while True:
            self.odstep(nowe_linie=True)
            if self.z() == ";":
                self.i += 1
                continue
            if self.i >= len(self.t):
                if koniec:
                    raise _Zmiana
                break
            if koniec and self.z() == koniec:
                self.i += 1
                break
            blokowa = self.instrukcja()
            self.odstep()
            if self.i < len(self.t) and self.z() not in (";", "\r", "\n", koniec or ";") and not blokowa:
                raise _Zmiana
        self.gleboko -= 1

    def blok(self) -> None:
        self.odstep(nowe_linie=True)
        self.wez("{")
        self.lista("}")

    def slowo_kluczowe(self, *slowa: str) -> str | None:
        m = _SLOWO.match(self.t, self.i)
        if m and m.group().casefold() in slowa and (m.end() >= len(self.t) or self.t[m.end()] in " \t\r\n({;}"):
            self.i = m.end()
            return m.group().casefold()
        return None

    def instrukcja(self) -> bool:
        """True: skończyła się blokiem, więc następna może stać zaraz za nią."""
        co = self.slowo_kluczowe("if", "foreach", "for", "while", "try", "break", "continue", "return")
        if co in ("break", "continue"):
            return False
        if co == "return":
            self.odstep()
            if self.i < len(self.t) and self.z() not in ";}\r\n":
                self.potok()
            return False
        if co == "while":
            self.warunek()
            self.blok()
            return True
        if co == "if":
            self.warunek()
            self.blok()
            while True:
                tu = self.i
                self.odstep(nowe_linie=True)
                if dalej := self.slowo_kluczowe("elseif", "else"):
                    if dalej == "elseif":
                        self.warunek()
                    self.blok()
                    continue
                self.i = tu
                return True
        if co == "foreach":
            self.odstep()
            self.wez("(")
            self.odstep()
            self.przypisz(self.do_zapisu(), None)
            self.odstep()
            if self.slowo_kluczowe("in") is None:
                raise _Zmiana
            self.odstep()
            self.potok()
            self.odstep(nowe_linie=True)
            self.wez(")")
            self.blok()
            return True
        if co == "for":
            self.odstep()
            self.wez("(")
            self.gleboko += 1  # przypisanie stąd nie jest pewne: krok pętli może się nie wykonać
            for koniec in (";", ";", ")"):
                self.odstep()
                if self.z() != koniec:
                    if self.z() != "$" or not self.przypisanie():
                        self.potok()
                    self.odstep()
                self.wez(koniec)
            self.gleboko -= 1
            self.blok()
            return True
        if co == "try":
            self.blok()
            bylo = False
            while True:
                tu = self.i
                self.odstep(nowe_linie=True)
                if self.slowo_kluczowe("catch", "finally"):
                    self.blok()
                    bylo = True
                    continue
                self.i = tu
                if not bylo:
                    raise _Zmiana
                return True
        if self.z() == "$" and self.przypisanie():
            return False
        self.potok()
        return False

    def warunek(self) -> None:
        self.odstep()
        self.wez("(")
        self.odstep(nowe_linie=True)
        self.potok()
        self.odstep(nowe_linie=True)
        self.wez(")")

    def do_zapisu(self) -> str:
        self.wez("$")
        m = self.pasuje(_NAZWA)
        if m is None or self.z() == ":":
            raise _Zmiana
        n = m.group().casefold()
        # Zmienne PowerShella zmieniają działanie poleceń (np. PSDefaultParameterValues dopisuje parametry).
        if n in _NASZE or n in _ZMIENNE_SYSTEMU or n.startswith(("ps", "__", "maximum")) or n.endswith("preference"):
            raise _Zmiana
        return n

    def przypisz(self, nazwa: str, wartosc: _Wartosc) -> None:
        # Pewna jest tylko wartość nadana na głównym poziomie, a nie w bloku, który mógł się nie wykonać.
        self.przypisania.setdefault(nazwa, []).append((wartosc if self.gleboko == 1 else None, self.i))

    def przypisanie(self) -> bool:
        tu = self.i
        self.i += 1
        if self.pasuje(_NAZWA) is None:
            self.i = tu
            return False
        self.odstep()
        znak = next((z for z in ("++", "--", "+=", "-=", "*=", "/=", "=") if self.z(len(z)) == z), None)
        if znak is None:
            self.i = tu
            return False
        po = self.i + len(znak)
        self.i = tu
        nazwa = self.do_zapisu()
        self.i = po
        if znak in ("++", "--"):
            self.przypisz(nazwa, None)
            return True
        self.odstep(nowe_linie=True)
        if re.compile(r"(?:if|foreach|for|while|try)[ \t\r\n({]", re.I).match(
            self.t, self.i
        ):  # $x = if (…) {…} else {…}
            self.instrukcja()
            w = None
        else:
            w = self.potok()
        self.przypisz(nazwa, w if znak == "=" else None)
        return True

    # --- potok i polecenia ---
    def potok(self) -> _Wartosc:
        m = _SLOWO.match(self.t, self.i)
        w = None
        if m:
            self.polecenie(_ZRODLA)
        else:
            w = self.wyrazenie()
        while True:
            self.odstep()
            if self.z() != "|":
                return w
            if self.z(2) == "||":
                raise _Zmiana
            self.i += 1
            w = None
            self.odstep(nowe_linie=True)
            self.polecenie(_SITA)

    def polecenie(self, spis: dict[str, _Polecenie]) -> None:
        if spis is _SITA and self.z() in ("?", "%"):
            nazwa = self.z()
            self.i += 1
        elif m := self.pasuje(_SLOWO):
            nazwa = m.group().casefold()
        else:
            raise _Zmiana
        if self.i < len(self.t) and self.z() not in " \t\r\n|;)}" and not (nazwa in "?%" and self.z() == "{"):
            raise _Zmiana
        if spis is _ZRODLA and nazwa in _PROGRAMY:
            m = re.compile(r"[^\r\n|;)}]*").match(self.t, self.i)
            if not _PROGRAMY[nazwa].fullmatch(m.group().strip(" \t")):
                raise _Zmiana
            self.i = m.end()
            return
        p = spis.get(_ALIASY.get(nazwa, nazwa))
        if p is None:
            raise _Zmiana
        self.argumenty(p)

    def argumenty(self, p: _Polecenie) -> None:
        ile, byly = 0, set()
        while True:
            self.odstep()
            if self.i >= len(self.t) or self.z() in "\r\n|;)}":
                break
            if self.pasuje(_BLEDY_DONIKAD):
                continue
            if self.z() == "-" and re.match(r"-[A-Za-z]", self.z(2)):
                self.i += 1
                nazwa = self.pasuje(_NAZWA).group().casefold()
                if self.i < len(self.t) and self.z() not in " \t\r\n|;)}":
                    raise _Zmiana
                rodzaj = _BLEDY if nazwa == "erroraction" else p.parametry.get(nazwa)
                if rodzaj is None:
                    raise _Zmiana
                if rodzaj == PRZELACZNIK:
                    continue
                self.odstep()
            else:
                if ile >= len(p.kolejne) and not (p.wiele and p.kolejne):
                    raise _Zmiana
                rodzaj = p.kolejne[min(ile, len(p.kolejne) - 1)]
                ile += 1
            self.argument(rodzaj)
            if rodzaj is not _BLEDY:
                byly.add(STALE if isinstance(rodzaj, re.Pattern) else rodzaj)
        if p.wymaga and not p.wymaga & byly:
            raise _Zmiana

    def argument(self, rodzaj: str | re.Pattern[str]) -> None:
        if rodzaj == BLOK:
            self.blok()
            self.koniec_argumentu()
            return
        tu, ile = self.i, 1
        w = self.wartosc_argumentu()
        while self.i < len(self.t):
            po = self.i
            self.odstep()
            if self.z() != ",":
                self.i = po
                break
            self.i += 1
            self.odstep(nowe_linie=True)
            self.wartosc_argumentu()
            ile += 1
        if rodzaj == DOWOLNY:
            return
        if ile != 1:
            raise _Zmiana
        self.stale.append((rodzaj, w, tu))

    def koniec_argumentu(self) -> None:
        if self.i < len(self.t) and self.z() not in _KONIEC_ARGUMENTU:
            raise _Zmiana

    def wartosc_argumentu(self) -> _Wartosc:
        c = self.z()
        w: _Wartosc = None
        if c in ("'", '"'):
            w = self.napis()
        elif c == "$" or c == "(" or self.z(2) == "@(":
            w = self.z_czlonami(self.podstawa())
        elif self.z(2) == "@{":
            self.slownik()
        elif c == "{":
            self.blok()
        elif c == "-" and re.match(r"-\d", self.z(2)):
            self.i += 1
            if self.pasuje(_LICZBA) is None:
                raise _Zmiana
        elif m := (self.pasuje(_GOLA_SCIEZKA) or self.pasuje(_GOLE_USTAWIENIA) or self.pasuje(_GOLE)):
            w = (m.group(),)
        else:
            raise _Zmiana
        self.koniec_argumentu()
        return w

    # --- wyrażenia ---
    def wyrazenie(self) -> _Wartosc:
        """Bez kolejności działań: do oceny wystarczy, że każda część jest dozwolona."""
        w = self.czlon()
        while True:
            self.odstep()
            if self.pasuje(_OPERATOR):
                pass
            elif self.z(2) == "..":
                self.i += 2
            elif self.z() in ("+", "-", "*", "/", "%", ",") and self.z(2) not in (
                "+=",
                "-=",
                "*=",
                "/=",
                "%=",
                "--",
                "++",
            ):
                if re.match(r"-[A-Za-z]", self.z(2)):
                    raise _Zmiana
                self.i += 1
            else:
                return w
            w = None
            self.odstep(nowe_linie=True)
            self.czlon()

    def czlon(self) -> _Wartosc:
        zwykly = True
        while True:
            self.odstep()
            if self.pasuje(_NIE_OPERATOR):
                pass
            elif self.i < len(self.t) and self.z() in "!-+," and self.z(2) not in ("--", "++"):
                self.i += 1
            else:
                break
            zwykly = False
        if m := self.pasuje(_TYP):
            return self.typ(m)
        w = self.z_czlonami(self.podstawa())
        return w if zwykly else None

    def typ(self, m: re.Match[str]) -> _Wartosc:
        nazwa = m.group(1).casefold()
        if self.z(2) == "::":
            self.i += 2
            n = self.pasuje(_NAZWA)
            if m.group(2) or n is None or n.group().casefold() not in _STATYCZNE.get(nazwa, ()):
                raise _Zmiana
            if self.z() == "(":
                self.w_nawiasie()
            self.z_czlonami(None)
            return None
        if nazwa not in _TYPY:
            raise _Zmiana
        self.odstep()
        if self.i >= len(self.t) or self.z() in "\r\n|;)},":  # goły typ, np. po -is
            return None
        self.czlon()
        return None

    def podstawa(self) -> _Wartosc:
        c = self.z()
        if c in ("'", '"'):
            return self.napis()
        if c == "$":
            if self.z(2) == "$(":
                self.i += 2
                self.lista(")")
                return None
            return self.zmienna()
        if c == "(":
            self.i += 1
            self.gleboko += 1
            if self.gleboko > MAKS_GLEBOKO:
                raise _Zmiana
            self.odstep(nowe_linie=True)
            w = self.potok()
            self.odstep(nowe_linie=True)
            self.wez(")")
            self.gleboko -= 1
            return w
        if self.z(2) == "@(":
            self.i += 2
            self.lista(")")
            return None
        if self.z(2) == "@{":
            self.slownik()
            return None
        if self.pasuje(_LICZBA):
            return None
        raise _Zmiana

    def zmienna(self) -> _Wartosc:
        self.wez("$")
        m = self.pasuje(_NAZWA)
        if m is None:
            raise _Zmiana
        n = m.group().casefold()
        if self.z() == "?" or self.z().isalnum():  # PowerShell czytałby tu dłuższą nazwę, np. $x? albo $xą
            raise _Zmiana
        if self.z() == ":" and self.z(2) != "::":
            if n != "env":
                raise _Zmiana
            self.i += 1
            m = self.pasuje(_NAZWA)
            if m is None or m.group().casefold() not in _SRODOWISKO or self.z() in (":", "?") or self.z().isalnum():
                raise _Zmiana
            return (_Zmienna("env:" + m.group().casefold()),)
        if n.startswith("__") or n == "executioncontext":
            raise _Zmiana
        return (_Zmienna(n),)

    def z_czlonami(self, w: _Wartosc) -> _Wartosc:
        """`.Wlasciwosc`, `.Metoda(...)` i `[indeks]` zaraz za wartością."""
        while True:
            if self.z() == "." and self.z(2) != "..":
                self.i += 1
                m = self.pasuje(_NAZWA)
                if m is None:
                    raise _Zmiana
                if self.z() == "(":
                    if m.group().casefold() not in _METODY:
                        raise _Zmiana
                    self.w_nawiasie()
                elif self.z() == "{":  # .Where{…}, .ForEach{…}
                    raise _Zmiana
            elif self.z() == "[":
                self.i += 1
                self.odstep(nowe_linie=True)
                self.wyrazenie()
                self.odstep(nowe_linie=True)
                self.wez("]")
            else:
                if self.z(2) == "::":
                    raise _Zmiana
                return w
            w = None

    def w_nawiasie(self) -> None:
        self.wez("(")
        self.odstep(nowe_linie=True)
        if self.z() != ")":
            self.wyrazenie()
            self.odstep(nowe_linie=True)
        self.wez(")")

    def slownik(self) -> None:
        self.wez("@{")
        self.gleboko += 1
        if self.gleboko > MAKS_GLEBOKO:
            raise _Zmiana
        while True:
            self.odstep(nowe_linie=True)
            if self.z() == ";":
                self.i += 1
                continue
            if self.z() == "}":
                self.i += 1
                break
            if self.z() in ("'", '"'):
                self.napis()
            elif self.pasuje(_NAZWA) is None:
                raise _Zmiana
            self.odstep()
            self.wez("=")
            self.odstep(nowe_linie=True)
            if self.z() == "{":
                self.blok()
            else:
                self.potok()
            self.odstep()
            if self.z() not in (";", "}", "\r", "\n"):
                raise _Zmiana
        self.gleboko -= 1

    def napis(self) -> _Wartosc:
        if self.z() == "'":
            self.i += 1
            czesc = []
            while True:
                j = self.t.find("'", self.i)
                if j < 0:
                    raise _Zmiana
                czesc.append(self.t[self.i : j])
                self.i = j + 1
                if self.z() != "'":
                    return ("".join(czesc),)
                czesc.append("'")
                self.i += 1
        self.wez('"')
        czesci: list[str | _Zmienna] = []
        znane = True
        while True:
            c = self.z()
            if not c:
                raise _Zmiana
            if c == '"':
                if self.z(2) != '""':
                    self.i += 1
                    return tuple(czesci) if znane else None
                czesci.append('"')
                self.i += 2
            elif c == "`":
                if self.z(2)[1:] not in ("n", "r", "t", '"', "$", "`"):
                    raise _Zmiana
                czesci.append({"n": "\n", "r": "\r", "t": "\t"}.get(self.z(2)[1], self.z(2)[1]))
                self.i += 2
            elif c == "$":
                if self.z(2) == "$(":
                    self.i += 2
                    self.lista(")")
                    znane = False
                elif _NAZWA.match(self.t, self.i + 1):
                    czesci.extend(self.zmienna() or ())
                elif self.z(2)[1:] in (" ", '"', ",", ".", ")", "/", "\\"):  # sam znak dolara
                    czesci.append("$")
                    self.i += 1
                else:
                    raise _Zmiana
            else:
                czesci.append(c)
                self.i += 1

    # --- wartości znane przed uruchomieniem ---
    def tekst(self, w: _Wartosc, miejsce: int, dom: str, gleboko: int = 0) -> str | None:
        """Napis, którym argument w tym miejscu na pewno będzie. Zmienna liczy się tylko, gdy skrypt przypisuje ją raz,
        wcześniej i na głównym poziomie."""
        if w is None or gleboko > 5:  # noqa: PLR2004
            return None
        wynik = []
        for c in w:
            if isinstance(c, str):
                wynik.append(c)
                continue
            if c.nazwa in ("env:userprofile", "home"):
                wynik.append(dom)
                continue
            ile = self.przypisania.get(c.nazwa, [])
            t = self.tekst(ile[0][0], ile[0][1], dom, gleboko + 1) if len(ile) == 1 and ile[0][1] < miejsce else None
            if t is None:
                return None
            wynik.append(t)
        return "".join(wynik)


def tylko_odczyt(skrypt: str, wolno_sciezke: Callable[[str], bool] = lambda _: False, dom: str = "") -> bool:
    """Czy cały skrypt to same odczyty. `wolno_sciezke`: czy Kamil może zaglądać w to miejsce; `dom`: katalog domowy, na
    który rozwijają się `$HOME` i `$env:USERPROFILE`."""
    if not skrypt.strip() or len(skrypt) > MAKS_ZNAKOW or _ZLE_ZNAKI.search(skrypt):
        return False
    c = _Czytnik(skrypt)
    try:
        c.lista("")
    except (_Zmiana, RecursionError):
        return False
    for rodzaj, w, miejsce in c.stale:
        t = c.tekst(w, miejsce, dom)
        if t is None:
            if rodzaj != W_LOCIE:
                return False
        elif isinstance(rodzaj, re.Pattern):
            if not rodzaj.fullmatch(t):
                return False
        elif not wolno_sciezke(t):
            return False
    return True
