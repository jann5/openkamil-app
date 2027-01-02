"""Cała droga człowieka na Windowsie: instalacja, start, praca, aktualizacja i odinstalowanie bez resztek.

Uruchamia to .github/workflows/aplikacja-windows.yml na czystej maszynie, na zwykłym koncie z polskimi znakami
(sprawdz_konto_windows.py). Bez kont AI, bez Slacka i bez sekretów. Można też ręcznie, na próbnym komputerze:
  python sprawdz_instalacje.py --instalator OpenKamil-windows.exe --opis OpenKamil-windows.json --wyniki <folder>
Uwaga: na końcu odinstalowuje Kamila. Każdy krok ma w dzienniku OK albo BŁĄD z powodem; błąd kroku nie zatrzymuje
następnych, jeśli mają na czym pracować. Kod wyjścia 1: coś się nie udało.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

TU = Path(__file__).resolve().parent
PORT = 9222
IDENTYFIKATOR = "com.openkamil.komputer"  # appId z package.json
ODINSTALUJ = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
AUTOSTART = r"Software\Microsoft\Windows\CurrentVersion\Run"
MENU = (r"Software\Classes\*\shell\OpenKamil", r"Software\Classes\Directory\shell\OpenKamil")
PROTOKOL = r"Software\Classes\openkamil"


class Zle(Exception):
    """Wynik kroku inny, niż powinien być."""


def musi(warunek: object, opis: object) -> None:
    if not warunek:
        raise Zle(str(opis))


def czekaj(warunek, limit_s: float, opis: str):
    koniec = time.monotonic() + limit_s
    while time.monotonic() < koniec:
        if wynik := warunek():
            return wynik
        time.sleep(0.5)
    raise Zle(f"{opis} (czekałem {limit_s:.0f} s)")


def rejestr(klucz: str, nazwa: str = "") -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, klucz) as k:
            return str(winreg.QueryValueEx(k, nazwa)[0])
    except OSError:
        return None


def wartosci(klucz: str) -> list[str]:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, klucz) as k:
        return [f"{n} = {w}" for n, w, _ in (winreg.EnumValue(k, i) for i in range(winreg.QueryInfoKey(k)[1]))]


def wpis_instalatora() -> dict[str, str]:
    """Wpis Kamila z „Zainstalowane aplikacje”. Pusty: nie ma go tam."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ODINSTALUJ) as k:
            nazwy = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
    except OSError:
        return {}
    for n in nazwy:
        klucz = rf"{ODINSTALUJ}\{n}"
        if (rejestr(klucz, "DisplayName") or "").startswith("OpenKamil"):
            pola = ("DisplayName", "DisplayVersion", "UninstallString", "QuietUninstallString", "EstimatedSize")
            return {p: rejestr(klucz, p) or "" for p in pola}
    return {}


def _jako_dziecko(rodzic: int, polecenie: list[str], srodowisko: dict[str, str]) -> int:
    """Uruchamia program jako dziecko innego programu (`rodzic`), w jego obiekcie zadania. Tak samo stoją w systemie
    programy, które otwiera serwer Kamila, a bez konta AI nie da się go o to poprosić. Zwraca pid."""
    import ctypes
    from ctypes import wintypes as wt

    class Start(ctypes.Structure):  # STARTUPINFOEXW
        _fields_ = [
            ("cb", wt.DWORD),
            ("napisy", wt.LPWSTR * 3),
            ("liczby", wt.DWORD * 8),
            ("pokaz", wt.WORD),
            ("zapas", wt.WORD),
            ("zapas2", ctypes.c_void_p),
            ("uchwyty", wt.HANDLE * 3),
            ("cechy", ctypes.c_void_p),
        ]

    class Nowy(ctypes.Structure):  # PROCESS_INFORMATION
        _fields_ = [("proces", wt.HANDLE), ("watek", wt.HANDLE), ("pid", wt.DWORD), ("tid", wt.DWORD)]

    k, p = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.c_void_p
    k.OpenProcess.restype = wt.HANDLE
    k.OpenProcess.argtypes = (wt.DWORD, wt.BOOL, wt.DWORD)
    k.CloseHandle.argtypes = (wt.HANDLE,)
    k.InitializeProcThreadAttributeList.argtypes = (p, wt.DWORD, wt.DWORD, p)
    k.UpdateProcThreadAttribute.argtypes = (p, wt.DWORD, ctypes.c_size_t, p, ctypes.c_size_t, p, p)
    k.CreateProcessW.argtypes = (wt.LPCWSTR, wt.LPWSTR, p, p, wt.BOOL, wt.DWORD, p, wt.LPCWSTR, p, p)

    def udane(wynik: object) -> object:
        if not wynik:
            raise ctypes.WinError(ctypes.get_last_error())
        return wynik

    uchwyt = wt.HANDLE(udane(k.OpenProcess(0x0080, False, rodzic)))  # PROCESS_CREATE_PROCESS
    try:
        ile = ctypes.c_size_t()
        k.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(ile))
        cechy = ctypes.create_string_buffer(ile.value)
        udane(k.InitializeProcThreadAttributeList(cechy, 1, 0, ctypes.byref(ile)))
        udane(  # PROC_THREAD_ATTRIBUTE_PARENT_PROCESS
            k.UpdateProcThreadAttribute(cechy, 0, 0x20000, ctypes.byref(uchwyt), ctypes.sizeof(uchwyt), None, None)
        )
        start, nowy = Start(cb=ctypes.sizeof(Start), cechy=ctypes.addressof(cechy)), Nowy()
        zmienne = ctypes.create_unicode_buffer(
            "".join(f"{n}={w}\0" for n, w in sorted(srodowisko.items(), key=lambda z: z[0].upper()))
        )
        wiersz = ctypes.create_unicode_buffer(subprocess.list2cmdline(polecenie))
        flagi = (
            0x00080000 | 0x08000000 | 0x00000400
        )  # EXTENDED_STARTUPINFO, CREATE_NO_WINDOW, CREATE_UNICODE_ENVIRONMENT
        udane(
            k.CreateProcessW(
                None, wiersz, None, None, False, flagi, zmienne, None, ctypes.byref(start), ctypes.byref(nowy)
            )
        )
        k.CloseHandle(nowy.watek)
        k.CloseHandle(nowy.proces)
        return nowy.pid
    finally:
        k.CloseHandle(uchwyt)


class Proba:
    def __init__(self, instalator: Path, opis: Path, wyniki: Path, node: str, biblioteki: str):
        self.instalator, self.opis, self.wyniki, self.node, self.biblioteki = instalator, opis, wyniki, node, biblioteki
        self.dane = Path(os.environ["APPDATA"]) / "OpenKamil"
        self.lokalne = Path(os.environ["LOCALAPPDATA"])
        self.program: Path | None = None
        self.zle: list[str] = []
        self.praca: Path | None = None  # folder próby z programami otwartymi przed aktualizacją
        # Jak u człowieka bez narzędzi programisty: bez Gita, Pythona i Node w PATH.
        windows = os.environ.get("SystemRoot", r"C:\Windows")
        self.srodowisko = {
            **{k: v for k, v in os.environ.items() if not k.upper().startswith(("GITHUB_", "RUNNER_", "PYTHON"))},
            "PATH": ";".join(
                (
                    rf"{windows}\System32",
                    windows,
                    rf"{windows}\System32\Wbem",
                    rf"{windows}\System32\WindowsPowerShell\v1.0",
                )
            ),
        }

    # --- pomocnicze ---
    def krok(self, nazwa: str, f) -> bool:
        print(f"\n== {nazwa}", flush=True)
        t0 = time.monotonic()
        try:
            opis = f()
        except Exception as e:  # noqa: BLE001 - powód idzie do dziennika, a kolejne kroki mają ruszyć
            self.zle.append(nazwa)
            print(f"BŁĄD  {nazwa}: {e if isinstance(e, Zle) else traceback.format_exc()}", flush=True)
            self.ekran(f"blad-{len(self.zle)}")
            return False
        print(f"OK    {nazwa}{f': {opis}' if opis else ''} ({time.monotonic() - t0:.0f} s)", flush=True)
        return True

    def polecenie(self, *argv: object, limit: float, env: dict | None = None) -> None:
        """Program z wyjściem prosto do naszego dziennika."""
        sys.stdout.flush()
        w = subprocess.run([str(a) for a in argv], timeout=limit, env=env, stdout=sys.stdout, stderr=sys.stdout)  # noqa: S603
        kod = w.returncode
        musi(kod == 0, f"{Path(str(argv[0])).name} {Path(str(argv[1])).name if len(argv) > 1 else ''}: kod {kod}")

    @property
    def wbudowany(self) -> Path:
        return self.program.parent / "resources" / "kamil" / "kamil.exe"

    def ekran(self, nazwa: str) -> None:
        """Zdjęcie całego pulpitu (na maszynie próbnej), żeby błąd dało się obejrzeć."""
        kod = "import sys; from PIL import ImageGrab; ImageGrab.grab(all_screens=True).save(sys.argv[1])"
        plik = self.wyniki / "ekran.py"
        try:
            if self.program and self.wbudowany.is_file():
                plik.write_text(kod.replace("sys.argv[1]", repr(str(self.wyniki / f"{nazwa}.png"))), encoding="utf-8")
                subprocess.run([str(self.wbudowany), "skrypt", str(plik)], timeout=60, capture_output=True)  # noqa: S603
        except (OSError, subprocess.SubprocessError) as e:
            print(f"      (bez zdjęcia pulpitu: {e})")
        finally:
            plik.unlink(missing_ok=True)

    def procesy(self) -> list[str]:
        """Działające programy z folderu Kamila (także pobrane przez niego)."""
        kod = (
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-CimInstance Win32_Process | "
            "Where-Object { $p = [string]$_.ExecutablePath; ($env:PROBA_FOLDERY -split '\\|') | "
            "Where-Object { $p.StartsWith($_, 'OrdinalIgnoreCase') } } | "
            'ForEach-Object { "$($_.ProcessId) $($_.ExecutablePath)" }'
        )
        w = subprocess.run(  # noqa: S603
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", kod],  # noqa: S607
            capture_output=True,
            timeout=60,
            env={**os.environ, "PROBA_FOLDERY": f"{self.program.parent}\\|{self.dane}\\"},
        )
        return [w for w in w.stdout.decode("utf-8", "replace").splitlines() if w.strip()]

    def zamknij(self) -> None:
        subprocess.run(["taskkill", "/IM", "OpenKamil.exe", "/F", "/T"], capture_output=True, timeout=60)  # noqa: S607
        koniec = time.monotonic() + 60
        while zostaly := self.procesy():
            musi(time.monotonic() < koniec, f"programy Kamila nie zniknęły: {zostaly}")
            time.sleep(1)
        time.sleep(2)  # aplikacja pilnuje jednej kopii: blokada znika chwilę po procesie

    def uruchom(self, *argumenty: str, **zmienne: str) -> None:
        subprocess.Popen(  # noqa: S603
            [str(self.program), "--bez-autostartu", f"--remote-debugging-port={PORT}", *argumenty],
            env={**self.srodowisko, **zmienne},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    def zdrowie(self) -> None:
        self.polecenie(sys.executable, TU / "sprawdz_aplikacje.py", "--tylko-zdrowie", limit=150)

    # --- kroki ---
    def instalacja(self) -> str:
        t0 = time.monotonic()
        self.polecenie(self.instalator, "/S", limit=600, env=self.srodowisko)
        wpis = czekaj(wpis_instalatora, 60, "brak wpisu w „Zainstalowane aplikacje”")
        program = Path(wpis["UninstallString"].split('"')[1]).parent / "OpenKamil.exe"
        czekaj(program.is_file, 60, f"nie ma programu {program}")
        self.program = program
        musi(self.wbudowany.is_file(), f"nie ma serwera {self.wbudowany}")
        rozmiar = sum(f.stat().st_size for f in program.parent.rglob("*") if f.is_file())
        return (
            f"{program}, {time.monotonic() - t0:.0f} s, instalator {self.instalator.stat().st_size / 1e6:.0f} MB, "
            f"na dysku {rozmiar / 1e6:.0f} MB"
        )

    def skroty(self) -> str:
        for klucz in MENU:
            polecenie = rejestr(rf"{klucz}\command")
            musi(polecenie == f'"{self.program}" "%1"', f"{klucz}: {polecenie}")
        braki = [p for p in self.pliki_skrotow() if not p.is_file()]
        musi(not braki, f"brak skrótów: {braki}")
        musi(not (self.lokalne / "openkamil-komputer-updater").exists(), "została kopia instalatora")
        return rejestr(MENU[0]) or ""

    def pliki_skrotow(self) -> list[Path]:
        menu = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs\OpenKamil.lnk"
        pulpit = os.path.expandvars(
            rejestr(r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders", "Desktop")
            or r"%USERPROFILE%\Desktop"
        )
        return [menu, Path(pulpit) / "OpenKamil.lnk"]

    def start(self) -> str:
        self.uruchom()
        self.zdrowie()
        for _ in range(30):
            if subprocess.run([self.node, TU / "sprawdz_okno.js", str(PORT), self.wyniki / "okno.png"]).returncode == 0:  # noqa: S603, S607
                return "okno pokazuje ekran Kamila"
            time.sleep(2)
        raise Zle("okno nie pokazało ekranu Kamila")

    def konta(self) -> None:
        """Pobranie programów włączonych dostawców AI i początek logowania w przeglądarce człowieka, bez Gita w systemie."""
        self.polecenie(sys.executable, TU / "sprawdz_aplikacje.py", limit=1500)

    def narzedzia(self) -> None:
        dane = self.wyniki.parent / "dane próby"
        shutil.rmtree(dane, ignore_errors=True)
        srodowisko = {
            **self.srodowisko,
            "OPENKAMIL_KATALOG_DANYCH": str(dane),
            "OPENKAMIL_DYSK_FOLDERY": "desktop",
            "PROBA_WYNIKI": str(self.wyniki),
        }
        self.polecenie(self.wbudowany, "skrypt", TU / "sprawdz_narzedzia.py", limit=600, env=srodowisko)

    def media(self) -> None:
        """Zdjęcie HEIC z iPhone'a oraz dźwięk i obraz z filmów, na bibliotekach bez x264 i x265."""
        self.polecenie(self.wbudowany, "skrypt", TU / "media_paczki.py", limit=300)

    def zamkniecie(self) -> str:
        self.zamknij()
        return "po zamknięciu aplikacji nie działa żaden jej program"

    def serwer(self) -> int | None:
        """Pid działającego serwera Kamila (tego z aplikacji)."""
        kod = (
            "(Get-CimInstance Win32_Process -Filter \"Name='kamil.exe'\" | "
            "Where-Object { $_.CommandLine -match ' serwer ' }).ProcessId"
        )
        polecenie = ["powershell", "-NoProfile", "-NonInteractive", "-Command", kod]
        w = subprocess.run(polecenie, capture_output=True, timeout=60)  # noqa: S603
        pidy = w.stdout.split()
        return int(pidy[0]) if len(pidy) == 1 else None

    def otworz_prace(self, nazwa: str) -> Path:
        """Notatnik i plik otwarte przez Kamila z aplikacji, w obu niezapisany tekst."""
        folder = self.wyniki.parent / nazwa
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        serwer, spis = czekaj(self.serwer, 30, "nie widać serwera Kamila"), folder / "otwarte.json"
        zmienne = {"PROBA_CO": "otworz", "PROBA_SERWER": str(serwer), "PROBA_FOLDER": str(folder)}
        zmienne["OPENKAMIL_KATALOG_DANYCH"] = str(folder / "dane")  # nie dane człowieka
        polecenie = [str(self.wbudowany), "skrypt", str(TU / "sprawdz_notatnik.py")]
        _jako_dziecko(serwer, polecenie, {**self.srodowisko, **zmienne})
        czekaj(spis.is_file, 180, "Kamil nie otworzył Notatnika")
        wynik = json.loads(spis.read_text(encoding="utf-8"))
        musi("otwarte" in wynik, wynik.get("blad"))
        print(f"      otwarte przez Kamila: {wynik['otwarte']}", flush=True)
        return folder

    def praca_zostala(self, folder: Path) -> None:
        zmienne = {"PROBA_CO": "sprawdz", "PROBA_FOLDER": str(folder), "PROBA_WYNIKI": str(self.wyniki)}
        skrypt = TU / "sprawdz_notatnik.py"
        self.polecenie(self.wbudowany, "skrypt", skrypt, limit=120, env={**self.srodowisko, **zmienne})

    def zamkniecie_z_praca(self) -> None:
        """Aplikacja zamyka się sama (jak „Zakończ” z menu ikony) i wstaje, a programy człowieka zostają."""
        self.uruchom()
        try:
            self.zdrowie()
            folder, stary = self.otworz_prace("praca przy zamknięciu"), self.serwer()
            self.polecenie(self.node, TU / "sprawdz_okno.js", PORT, "--uruchom-ponownie", limit=30)
            czekaj(lambda: self.serwer() not in (stary, None), 90, "aplikacja się nie zamknęła albo nie wstała")
            self.zdrowie()
            self.praca_zostala(folder)
        finally:
            self.zamknij()

    def adres(self) -> None:
        """Przycisk „Uruchom Kamila” na stronie: openkamil://uruchom budzi zamkniętą aplikację."""
        musi(rejestr(PROTOKOL, "URL Protocol") is not None, "adres openkamil:// nie jest zapisany w systemie")
        os.startfile("openkamil://uruchom")  # noqa: S606, S607
        self.zdrowie()
        self.zamknij()

    def aktualizacja(self) -> str:
        asar = self.program.parent / "resources" / "app.asar"
        wydania = self.wyniki.parent / "wydania"
        self.polecenie(self.node, TU / "sprawdz_podmiana.js", asar, self.instalator, self.opis, wydania, limit=120)
        klucz = (TU / "klucze-aktualizacji.json").read_text("utf-8").split('["')[1].split('"')[0].encode()
        musi(klucz not in asar.read_bytes(), "klucz w aplikacji się nie podmienił")
        slady = self.dane / "dane"
        przed = {p.name for p in slady.iterdir() if not p.name.endswith(("-wal", "-shm", ".lock", ".tmp", ".pid"))}
        serwer = subprocess.Popen(  # noqa: S603
            [sys.executable, "-m", "http.server", "8123", "--bind", "127.0.0.1", "--directory", str(wydania)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            self.uruchom(OPENKAMIL_AKTUALIZACJE="http://127.0.0.1:8123/wersja.json")
            self.zdrowie()
            self.krok("Notatnik otwarty przed aktualizacją", self._praca_przed_aktualizacja)
            z_websockets = {**os.environ, "PYTHONPATH": self.biblioteki}
            self.polecenie(sys.executable, TU / "sprawdz_aktualizacje.py", "--port", PORT, limit=600, env=z_websockets)
        finally:
            serwer.kill()
        musi(klucz in asar.read_bytes(), "aplikacja wstała, ale jej pliki są stare")
        musi(przed <= {p.name for p in slady.iterdir()}, "aktualizacja zgubiła dane Kamila")
        musi(all(p.is_file() for p in self.pliki_skrotow()), "aktualizacja zgubiła skróty")
        return "pliki podmienione, dane i skróty na miejscu, aplikacja wstała sama"

    def _praca_przed_aktualizacja(self) -> None:
        self.praca = self.otworz_prace("praca przy aktualizacji")

    def _podpiety_folder(self) -> Path:
        """Folder człowieka podpięty skrótem (junction) w folderach, które odinstalowanie kasuje bez pytania."""
        import _winapi

        obcy = self.wyniki.resolve() / "folder człowieka"
        (obcy / "w środku").mkdir(parents=True, exist_ok=True)
        for p in (obcy / "ważne.txt", obcy / "w środku" / "ważne.txt"):
            p.write_text("nie kasuj", "utf-8")
        glebiej = self.dane / "programy" / "próba" / "głębiej"
        glebiej.mkdir(parents=True, exist_ok=True)
        for skrot in (glebiej / "skrót", self.dane / "programy" / "skrót"):
            _winapi.CreateJunction(str(obcy), str(skrot))
            musi((skrot / "ważne.txt").is_file(), "skrót do folderu człowieka nie działa")
        return obcy

    def odinstalowanie(self) -> str:
        import winreg

        obcy = self._podpiety_folder()
        # Tak zapisuje się „Uruchamiaj z systemem”: po odinstalowaniu nie może zostać.
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART) as k:
            winreg.SetValueEx(k, IDENTYFIKATOR, 0, winreg.REG_SZ, f'"{self.program}"')
        folder, cicho = self.program.parent, wpis_instalatora()["QuietUninstallString"]
        subprocess.run(cicho, timeout=300, env=self.srodowisko, check=True)  # noqa: S603 - polecenie zapisał nasz instalator
        # Polecenie wraca od razu, a sprząta jego kopia: najpierw folder programu, potem skróty, na końcu wpis w systemie.
        koniec = time.monotonic() + 120
        while zostalo := self.resztki(folder):
            musi(time.monotonic() < koniec, "po 120 s zostało: " + "; ".join(zostalo))
            time.sleep(1)
        zostaly = [p.is_file() for p in (obcy / "ważne.txt", obcy / "w środku" / "ważne.txt")]
        musi(all(zostaly), "odinstalowanie weszło przez skrót i skasowało pliki człowieka w innym folderze")
        musi((self.dane / "dane").is_dir(), "ciche odinstalowanie usunęło rozmowy i pamięć Kamila")
        return "zostały tylko rozmowy i pamięć (o nie instalator pyta człowieka)"

    def resztki(self, folder: Path) -> list[str]:
        """Wszystko, co po odinstalowaniu powinno zniknąć, a jeszcze jest."""
        zostalo = [str(p) for p in (folder, *self.pliki_skrotow(), self.dane / "programy") if p.exists()]
        zostalo += [str(p) for p in self.lokalne.glob("openkamil*")]
        zostalo += [k for k in (*MENU, PROTOKOL) if rejestr(k) is not None]
        zostalo += [f"start z systemem: {w}" for w in wartosci(AUTOSTART) if str(folder).lower() in w.lower()]
        zostalo += ["wpis w „Zainstalowane aplikacje”"] if wpis_instalatora() else []
        return zostalo + self.procesy()

    def dzienniki(self) -> None:
        for p in self.dane.glob("*.log"):
            shutil.copy2(p, self.wyniki / p.name)

    def wszystko(self) -> int:
        print(
            f"Konto: {os.environ.get('USERNAME')}, folder: {os.environ.get('USERPROFILE')}, {sys.getwindowsversion()}"
        )
        if self.krok("instalacja", self.instalacja):
            self.krok("skróty i menu Eksploratora", self.skroty)
            if self.krok("start aplikacji", self.start):
                self.krok("programy AI i logowanie bez Gita", self.konta)
            self.krok("narzędzia Kamila", self.narzedzia)
            self.krok("zdjęcia HEIC, filmy i nagrania", self.media)
            self.dzienniki()
            self.krok("zamknięcie", self.zamkniecie)
            self.krok("openkamil:// ze strony", self.adres)
            self.krok("niezapisana praca zostaje po zamknięciu", self.zamkniecie_z_praca)
            self.krok("aktualizacja", self.aktualizacja)
            if self.praca:
                self.krok("niezapisana praca zostaje po aktualizacji", lambda: self.praca_zostala(self.praca))
            self.dzienniki()
            self.krok("odinstalowanie", self.odinstalowanie)
        print(f"\nNieudane kroki: {', '.join(self.zle)}" if self.zle else "\nCała droga działa.", flush=True)
        return 1 if self.zle else 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--instalator", type=Path, required=True)
    p.add_argument("--opis", type=Path, required=True)
    p.add_argument("--wyniki", type=Path, required=True)
    p.add_argument("--node", default="node", help="Node 22 lub nowszy")
    p.add_argument("--biblioteki", default="", help="folder z biblioteką websockets, gdy Python jej nie ma")
    a = p.parse_args()
    a.wyniki = a.wyniki.resolve()
    a.wyniki.mkdir(parents=True, exist_ok=True)
    # Osobny plik zamiast konsoli: proces na innym koncie nie dziedziczy wyjścia, a dziennik ma być też w wynikach.
    sys.stdout = open(a.wyniki / "przebieg.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
    sys.stderr = sys.stdout
    os.environ["PYTHONUTF8"] = "1"
    proba = Proba(a.instalator.resolve(), a.opis.resolve(), a.wyniki, a.node, a.biblioteki)
    try:
        return proba.wszystko()
    finally:
        proba.dzienniki()


if __name__ == "__main__":
    sys.exit(main())
