"""Czy zainstalowany Kamil naprawdę pracuje na tym komputerze: liczy, robi wykres, wydaje polecenia, zapisuje plik na
Pulpicie i odkłada go do Kosza, pisze w Notatniku i otwiera stronę w przeglądarce. Bez konta AI i bez Slacka.

Uruchamia to wbudowany Python zainstalowanej aplikacji (sprawdz_instalacje.py), więc sprawdzamy dokładnie ten kod
i te biblioteki, które dostaje człowiek:  kamil.exe skrypt sprawdz_narzedzia.py
Zmienne: PROBA_WYNIKI=<folder na zrzuty i pliki>, PROBA_TYLKO=<nazwy po przecinku>, OPENKAMIL_KATALOG_DANYCH=<osobny folder>.
Każda próba idzie osobno: błąd jednej nie zatrzymuje reszty, a kod wyjścia 1 znaczy, że któraś się nie udała.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

WYNIKI = Path(os.environ.get("PROBA_WYNIKI") or tempfile.mkdtemp(prefix="kamil-proba-"))
TEKST = "Zażółć gęślą jaźń"
PROGRAM = """
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
d = pd.DataFrame({"Miesiąc": ["styczeń", "luty", "marzec"], "Sprzedaż": [1200.5, 1810.25, 2100.0]})
print("suma", d["Sprzedaż"].sum())
d.plot.bar(x="Miesiąc", y="Sprzedaż", title="Sprzedaż w złotych")
plt.savefig("do_watku/wykres sprzedaży.png", dpi=110, bbox_inches="tight")
d.to_excel("do_watku/sprzedaż.xlsx", index=False)
"""


class Zle(Exception):
    """Wynik próby inny, niż powinien być."""


def musi(warunek: object, opis: object) -> None:
    if not warunek:
        raise Zle(str(opis))


def praca() -> object:
    from openkamil import narzedzia
    from openkamil.pamiec import Gdzie
    from openkamil.rozmowa.model import Miejsce

    return narzedzia.Praca(
        Gdzie("wlasciciel", "slack:PROBA", autor="U"),
        kto="slack:PROBA:U",
        miejsce=Miejsce("slack", "PROBA", "C", "1"),
        slowa=("policz sprzedaż, zapisz plik na Pulpicie, potem go wyrzuć",),
    )


def _tekst(wynik: object) -> str:
    return wynik if isinstance(wynik, str) else str(wynik[0]) if isinstance(wynik, tuple) else str(wynik)


def obliczenie(p: object) -> str:
    """Program w Pythonie w odizolowanym miejscu, wykres i arkusz."""
    from openkamil import narzedzia

    t0 = time.monotonic()
    wynik, blad = narzedzia.wywolaj(p, "kod_uruchom", {"kod": PROGRAM})
    tekst = _tekst(wynik)
    musi(not blad and "5110.75" in tekst, f"wynik obliczenia: {tekst[:3000]}")
    pliki = {f.name: f for f in p.katalog_wynikow().iterdir() if f.is_file()}
    musi({"wykres sprzedaży.png", "sprzedaż.xlsx"} <= set(pliki), f"pliki: {sorted(pliki)}; {tekst[:2000]}")
    from openpyxl import load_workbook
    from PIL import Image

    with Image.open(pliki["wykres sprzedaży.png"]) as obraz:
        musi(obraz.format == "PNG" and obraz.width > 200, obraz)
    musi(load_workbook(pliki["sprzedaż.xlsx"]).active["A2"].value == "styczeń", "arkusz bez danych")
    for f in pliki.values():
        shutil.copy2(f, WYNIKI / f.name)
    return f"suma, wykres i arkusz ({time.monotonic() - t0:.1f} s)"


def powloka(p: object) -> str:
    """Polecenie w powłoce systemu (na Windowsie PowerShell): plik z polskimi znakami, kod wyjścia i czas startu."""
    from openkamil import komputer

    windows = sys.platform == "win32"
    folder = komputer.katalog("slack:PROBA")
    zapis = (
        "Set-Content 'do_watku/żółw.txt' 'gęś'; Get-Content 'do_watku/żółw.txt'; python -c 'print(6 * 7)'; $KamilStart"
    )
    if not windows:
        zapis = "echo gęś > do_watku/żółw.txt; cat do_watku/żółw.txt; python -c 'print(6 * 7)'"
    w = komputer.powloka(zapis, folder, siec=False, wyniki=WYNIKI / "powloka")
    musi(w.kod_wyjscia == 0 and {"gęś", "42"} <= set(w.wyjscie.split()), w)
    musi([f.name for f in w.pliki] == ["żółw.txt"], w)
    koniec = komputer.powloka("exit 7", folder, siec=False)
    musi(koniec.kod_wyjscia == 7, koniec)
    musi(not windows or koniec.czas_s < 10, f"start trwa {koniec.czas_s:.1f} s\n{w.wyjscie}")
    return f"plik, kod wyjścia, start {koniec.czas_s:.1f} s"


def pulpit() -> Path:
    """Prawdziwy Pulpit: na Windowsie bywa w OneDrive albo na innym dysku."""
    if sys.platform != "win32":
        return Path.home() / "Desktop"
    from openkamil import dysk_windows

    f = dysk_windows.znany_folder("Desktop")
    musi(f, "Windows nie podał folderu Pulpitu")
    return Path(f)


def _na_dysku(p: object, **zmiana: str) -> str:
    """Zmiana na dysku tak, jak u człowieka: zlecony krok idzie od razu albo czeka na karcie, którą tu zatwierdzamy.
    Zwraca, którą drogą poszedł. Czy naprawdę coś się stało, sprawdza dalej `pliki`."""
    from openkamil import narzedzia, szkice

    ile = len(p.szkice)
    wynik, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_zmien", "argumenty": zmiana})
    tekst = _tekst(wynik)
    musi(not blad, f"{zmiana}: {tekst[:2000]}")
    if len(p.szkice) == ile:
        musi(tekst.startswith("Zrobione"), f"{zmiana}: ani zrobione, ani na karcie: {tekst[:2000]}")
        return "od razu"
    musi(len(p.szkice) == ile + 1, f"{zmiana}: kart {len(p.szkice) - ile}: {tekst[:2000]}")
    odp = szkice.zatwierdz(p.szkice[-1], p.kto)  # to samo, co kliknięcie „Zatwierdź” na karcie
    musi(odp.ok, f"{zmiana}: {odp.tekst}")
    return "po karcie"


def _obcy_folder_czeka(p: object) -> None:
    """Jeden plik idzie do Kosza bez pytania, bo `dysk_cofnij` go oddaje. Cały folder, którego zlecenie nie nazwało, ma
    czekać na człowieka: inaczej brak karty wyżej znaczyłby tylko, że Kamil przestał pytać."""
    from openkamil import narzedzia

    folder = pulpit() / f"Umowy Nowak {os.getpid()}"
    umowa = folder / "umowa.txt"
    folder.mkdir()
    try:
        umowa.write_text(TEKST, encoding="utf-8")
        ile = len(p.szkice)
        zmiana = {"akcja": "usun", "plik": str(folder)}
        wynik, _ = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_zmien", "argumenty": zmiana})
        musi(umowa.is_file(), f"folder spoza zlecenia zniknął bez zgody: {_tekst(wynik)[:2000]}")
        musi(len(p.szkice) == ile + 1, f"brak karty przy usuwaniu folderu spoza zlecenia: {_tekst(wynik)[:2000]}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def pliki(p: object) -> str:
    """Plik ze zlecenia na Pulpit, do Kosza i z powrotem; folder spoza zlecenia czeka na zgodę."""
    from openkamil import narzedzia

    zrodlo = p.katalog_wynikow() / "Oferta dla Żak.txt"
    zrodlo.write_text(TEKST, encoding="utf-8")
    p.pliki.append(zrodlo)
    cel = pulpit() / f"Oferta dla Żak {os.getpid()}.txt"
    try:
        zapis = _na_dysku(p, akcja="zapisz", plik=zrodlo.name, cel=str(cel))
        musi(cel.is_file() and cel.read_text(encoding="utf-8") == TEKST, f"nie ma pliku {cel}")
        kosz = _na_dysku(p, akcja="usun", plik=str(cel))
        musi(not cel.exists(), f"plik został na Pulpicie: {cel}")
        wynik, blad = narzedzia.wywolaj(p, "narzedzia_wywolaj", {"nazwa": "dysk_cofnij", "argumenty": {}})
        musi(not blad and cel.is_file(), f"nie wrócił z Kosza: {_tekst(wynik)[:2000]}")
        musi(cel.read_text(encoding="utf-8") == TEKST, "wrócił z inną treścią")
    finally:
        cel.unlink(missing_ok=True)
    _obcy_folder_czeka(p)
    return f"zapis ({zapis}), Kosz ({kosz}), cofnięcie i pytanie o obcy folder w {cel.parent}"


def notatnik(_p: object) -> str:
    """Obcy program: otwarcie, pisanie, odczyt okna i „Zapisz jako”."""
    from openkamil.ekran import system

    ekran = system.modul()
    plik = WYNIKI / "Notatka żółta.txt"
    plik.unlink(missing_ok=True)
    pid = None
    programy = 0
    try:
        programy = len(ekran.programy())
        musi(programy, "menu Start wygląda na puste")
        musi(ekran.otworz_program("Notatnik"), "okno Notatnika się nie pokazało")
        pid = ekran.pid_aplikacji("Notatnik")
        ekran.wpisz(TEKST)
        naglowek, wezly = ekran.drzewo(pid)
        musi(any(TEKST in w.wartosc for w in wezly), f"nie widać tekstu w oknie: {naglowek}")
        ekran.zrzut(WYNIKI / "notatnik.png", 1280)
        ekran.zapisz_jako("Notatnik", plik)
        musi(plik.read_text("utf-8-sig") == TEKST, "plik z Notatnika ma inną treść")
    except BaseException as e:
        opis = getattr(ekran, "diagnostyka", lambda: "")()
        raise Zle(f"{type(e).__name__}: {e}\n--- ekran ---\n{opis}") from e
    finally:
        if pid:
            from openkamil import procesy

            procesy.zakoncz(pid)
    return f"otwarcie, pisanie, odczyt i zapis (pid {pid}); programów w menu Start: {programy}"


def przegladarka(_p: object) -> str:
    """Strona z polskim adresem w przeglądarce, którą ten komputer ma od początku."""
    from openkamil import procesy
    from openkamil.przegladarka import okno

    binarka = okno.znajdz()
    musi(binarka, okno.brak_przegladarki())
    folder = Path(tempfile.mkdtemp(prefix="Kamil strona ą "))
    strona = folder / "Oferta żółta.html"
    strona.write_text(f"<meta charset=utf-8><title>Próba</title><h1>{TEKST}</h1>", "utf-8")
    p = okno.Przegladarka(binarka, folder / "profil", ("--headless=new",))
    try:
        karta = p.nowa_karta(strona.as_uri())
        p.czekaj(karta)
        wynik = p.polecenie_karty(karta, "Runtime.evaluate", {"expression": "document.body.innerText"})
        musi(wynik["result"]["value"].strip() == TEKST, wynik)
        (WYNIKI / "przegladarka.png").write_bytes(p.zrzut(karta))
    finally:
        if p._proces:
            procesy.zakoncz(p._proces.pid)
        shutil.rmtree(folder, ignore_errors=True)
    return Path(binarka).name


PROBY = {
    "obliczenie": obliczenie,
    "powloka": powloka,
    "pliki": pliki,
    "notatnik": notatnik,
    "przegladarka": przegladarka,
}


def _system() -> str:
    """Wersja systemu i Git w PATH (bez niego Claude Code na Windowsie używa PowerShella)."""
    return f"{platform.platform()}, Python {platform.python_version()}, git: {shutil.which('git') or 'brak'}"


def main() -> int:
    from openkamil.__main__ import migruj

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    WYNIKI.mkdir(parents=True, exist_ok=True)
    print(_system(), flush=True)
    migruj()
    p = praca()
    tylko = [n for n in os.environ.get("PROBA_TYLKO", "").split(",") if n]
    zle = []
    for nazwa, proba in PROBY.items():
        if tylko and nazwa not in tylko:
            continue
        try:
            print(f"OK    {nazwa}: {proba(p)}", flush=True)
        except Exception as e:  # noqa: BLE001 - pełny powód idzie do dziennika, a reszta prób i tak ma ruszyć
            zle.append(nazwa)
            print(f"BŁĄD  {nazwa}: {e if isinstance(e, Zle) else traceback.format_exc()}", flush=True)
            if isinstance(e, subprocess.CalledProcessError):
                print(e.stdout, e.stderr, flush=True)
    print(f"Nieudane: {', '.join(zle)}" if zle else "Narzędzia Kamila działają na tym komputerze.")
    return 1 if zle else 0


if __name__ == "__main__":
    sys.exit(main())
