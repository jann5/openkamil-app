"""Program poza piaskownicą, za zgodą właściciela na karcie. Tylko Windows.

Piaskownica na danym komputerze może nie wstać (polityka firmy, inny antywirus) albo program potrzebuje czegoś, czego
w niej nie ma (Excel, plik poza folderem Kamila). Zamiast „nie mogę” Kamil pokazuje na karcie cały program i po
„Zatwierdź” uruchamia go raz, z uprawnieniami człowieka. Limity czasu, pamięci i miejsca zostają.

Do folderu zespołu pisze każdy program z piaskownicy, więc program z karty tam nie rusza: dostałby podłożony moduł albo
plik podmieniony po kliknięciu. Rusza w czystym folderze, a wszystko, co ma w nim zastać (pliki i pakiety z folderu
zespołu, załączniki, wcześniejsze wyniki), kopiujemy, zanim powstanie karta. Karta tę kopię opisuje i ta kopia rusza."""

from __future__ import annotations

import hashlib
import os
import secrets
import shutil
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from openkamil import komputer, komputer_windows, zgody
from openkamil.config import ustawienia
from openkamil.jezyk_okna import dwa, polacz, wersja
from openkamil.pamiec import BladPamieci
from openkamil.szkice import Podglad

if TYPE_CHECKING:
    from openkamil.narzedzia import Narzedzie, Praca

PYTHON, POWLOKA = "python", "powershell"
# Pliki programu leżą tu, żeby po powrocie zadania Kamil wysłał je przez plik_wyslij (zgoda przychodzi po zleceniu).
PO_ZGODZIE = "po_zgodzie"
_NA_ZGODE = ".na-zgode"  # obok gotowych plików zlecenia; w środku osobny katalog na każdą kartę
_PLIKI, _ZALACZNIKI, _GOTOWE = "pliki", "zalaczniki", "gotowe"
MAX_NA_KARCIE = 2500
MAX_PLIKOW = 5000
MAX_ROZMIAR = 300 * 1024 * 1024
MAX_NAZW = 30  # tyle nazw wypisujemy na karcie w jednym wierszu
CALY_PROGRAM, CALE_PLIKI = dwa("Program do zgody"), dwa("Pliki do zgody")


def wlaczone() -> bool:
    return komputer_windows.WINDOWS and bool(getattr(ustawienia(), "komputer", True)) and komputer.siec_lokalna()


def _program(a: dict) -> tuple[str, str]:
    rodzaj, tresc = str(a.get("rodzaj") or "").strip().lower(), str(a.get("program") or "")
    if rodzaj not in (PYTHON, POWLOKA):
        raise BladPamieci(f"rodzaj: {PYTHON} albo {POWLOKA}")
    limit = komputer.MAX_KOD if rodzaj == PYTHON else komputer.MAX_POLECENIE
    if not tresc.strip() or len(tresc) > limit:
        raise BladPamieci(f"program: od 1 do {limit} znaków")
    return rodzaj, tresc


def _zrodlo(praca: Path, nazwa: str) -> tuple[Path, str]:
    """Plik albo folder z folderu zespołu i jego ścieżka w nim. Dowiązania nie puszczamy: prowadzi, dokąd zechce."""
    czysta = nazwa.strip().replace("\\", "/")
    czesci = PurePosixPath(czysta).parts
    if not czesci or ".." in czesci or PurePosixPath(czysta).is_absolute() or ":" in czysta:  # dysk albo strumień pliku
        raise BladPamieci(
            f"pliki: „{nazwa}” to nie jest ścieżka w folderze zespołu. Plik spoza niego program otworzy sam, po pełnej "
            "ścieżce."
        )
    if czesci[0] in komputer.CUDZE:
        raise BladPamieci(f"pliki: {czesci[0]}/ program dostanie i tak, podaj tylko pozostałe pliki")
    for folder in (praca, komputer.folder_zespolu(praca)):
        if folder is None or not folder.is_dir():
            continue
        zrodlo = folder.resolve().joinpath(*czesci)
        if zrodlo.exists() and zrodlo.resolve() == zrodlo:
            return zrodlo, "/".join(czesci)
    raise BladPamieci(f"pliki: w folderze zespołu nie ma „{nazwa}”")


def _skopiuj(zrodlo: Path, cel: Path, licznik: list[int]) -> None:
    """Kopia bez dowiązań i bez skompilowanych modułów: .pyc ruszyłby zamiast pliku .py, który człowiek widzi."""
    if os.path.islink(zrodlo) or os.path.isjunction(zrodlo):
        return
    if zrodlo.is_dir():
        if zrodlo.name != "__pycache__":
            cel.mkdir(parents=True, exist_ok=True)
            for f in sorted(zrodlo.iterdir()):
                _skopiuj(f, cel / f.name, licznik)
    elif zrodlo.is_file() and zrodlo.suffix.lower() not in (".pyc", ".pyo"):
        licznik[0] += 1
        licznik[1] += zrodlo.stat().st_size
        if licznik[0] > MAX_PLIKOW or licznik[1] > MAX_ROZMIAR:
            raise BladPamieci(
                f"pliki: za dużo na jedną kartę (limit {MAX_PLIKOW} plików i {MAX_ROZMIAR // 1024**2} MB). Podaj tylko "
                "to, czego program potrzebuje, a pakiet może zainstalować sam: python -m pip install nazwa"
            )
        cel.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(zrodlo, cel)


def _odloz(p: Praca, praca: Path, nazwy: list[str]) -> tuple[Path, list[str]]:
    """Kopia wszystkiego, co program zastanie, w katalogu tylko tej karty: zlecenie do kliknięcia dawno się skończy,
    a inne karty i programy nie mogą w nim nic zmienić. Zwraca też ścieżki z folderu zespołu."""
    wyniki = p.katalog_wynikow()
    czeka = wyniki / _NA_ZGODE / secrets.token_hex(6)
    czeka.mkdir(parents=True)
    licznik, podane = [0, 0], []
    try:
        for nazwa in nazwy:
            zrodlo, sciezka = _zrodlo(praca, nazwa)
            if sciezka not in podane:
                _skopiuj(zrodlo, czeka / _PLIKI / sciezka, licznik)
                if not (czeka / _PLIKI / sciezka).exists():
                    raise BladPamieci(f"pliki: „{sciezka}” to skompilowany moduł. Podaj jego plik .py")
                podane.append(sciezka)
        for k in reversed(p.do_programu()):  # przy tej samej nazwie liczy się plik z wcześniejszego folderu
            _skopiuj_pliki(k, czeka / _ZALACZNIKI)
        _skopiuj_pliki(wyniki, czeka / _GOTOWE)
        _skopiuj_pliki(wyniki / komputer.ROBOCZE, czeka / _GOTOWE / komputer.ROBOCZE)
    except BaseException:
        shutil.rmtree(czeka, ignore_errors=True)
        raise
    return czeka, podane


def _skopiuj_pliki(skad: Path, dokad: Path) -> None:
    dokad.mkdir(parents=True, exist_ok=True)
    for f in skad.iterdir() if skad.is_dir() else ():
        if f.is_file() and not f.is_symlink():
            shutil.copy2(f, dokad / f.name)


def _pliki(k: Path) -> list[str]:
    return sorted(f.relative_to(k).as_posix() for f in k.rglob("*") if f.is_file()) if k.is_dir() else []


def _suma(k: Path) -> str:
    """Skrót nazw i treści całego katalogu karty."""
    h = hashlib.sha256()
    for nazwa in _pliki(k):
        with (k / nazwa).open("rb") as f:
            h.update(f"{nazwa}\0{hashlib.file_digest(f, 'sha256').hexdigest()}\n".encode())
    return h.hexdigest()


def _tresc(f: Path) -> str | None:
    """Tekst pliku albo None, gdy to nie tekst."""
    try:
        t = f.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    return None if "\0" in t else t.replace("\r\n", "\n")


def _rozmiar(n: int) -> str:
    return f"{n} B" if n < 1024 else f"{n / 1024:.0f} KB" if n < 1024**2 else f"{n / 1024**2:.1f} MB"


def _opis_plikow(czeka: Path, podane: list[str]) -> tuple[list[str], str]:
    """Dla karty: wiersz na każdy podany plik albo folder i razem treść tekstów. Z dużego folderu (pakiet) same nazwy."""
    wiersze, tresci = [], []
    for sciezka in podane:
        p = czeka / _PLIKI / sciezka
        if p.is_dir():
            nazwy = _pliki(p)
            rozmiar = _rozmiar(sum((p / x).stat().st_size for x in nazwy))
            duzy = len(nazwy) > MAX_NAZW
            wzor = "• folder {} (plików: {}, {}), bez podglądu treści" if duzy else "• folder {} (plików: {}, {})"
            wiersze.append(dwa(wzor, sciezka, len(nazwy), rozmiar))
            tresci.append(f"=== {sciezka}/ ===\n" + "\n".join(nazwy))
            pliki = [] if duzy else [f"{sciezka}/{x}" for x in nazwy]
        else:
            wzor = "• {} ({})" if _tresc(p) is not None else "• {} ({}), bez podglądu treści"
            wiersze.append(dwa(wzor, sciezka, _rozmiar(p.stat().st_size)))
            pliki = [sciezka]
        for x in pliki:
            if (tekst := _tresc(czeka / _PLIKI / x)) is not None:
                tresci.append(f"=== {x} ===\n{tekst.strip()}")
    return wiersze, "\n\n".join(tresci)


def _nazwy(k: Path) -> str:
    n = _pliki(k)
    return ", ".join(n[:MAX_NAZW]) + (f" … (+{len(n) - MAX_NAZW})" if len(n) > MAX_NAZW else "")


def _podglad(p: Praca, a: dict) -> Podglad:
    from openkamil.narzedzia import _folder, _oddaj

    rodzaj, tresc = _program(a)
    po_co = " ".join(str(a.get("po_co") or "").split())[:300]
    if not po_co:
        raise BladPamieci("po_co: jedno zdanie dla właściciela, po co ten program i co zmieni")
    nazwy = [str(n) for n in a.get("pliki") or []]
    if len(nazwy) > MAX_NAZW:
        raise BladPamieci(f"pliki: najwyżej {MAX_NAZW} pozycji; pliki z jednego folderu podaj jako ten folder")
    praca = _folder(p)
    czeka, podane = _odloz(p, praca, nazwy)
    a["_folder"], a["_czeka"], a["_suma"] = str(praca), str(czeka), _suma(czeka)
    na_karcie, reszta = tresc.strip(), ""
    if (nadmiar := len(na_karcie) - MAX_NA_KARCIE) > 0:
        na_karcie = na_karcie[:MAX_NA_KARCIE]
        plik = p.katalog_wynikow() / f"{wersja(CALY_PROGRAM, p.en)}.{'py' if rodzaj == PYTHON else 'ps1'}.txt"
        plik.write_text(tresc, encoding="utf-8")
        _oddaj(p, plik)
        reszta = dwa("\n… (dalej jeszcze {} znaków, całość w pliku „{}” obok karty)", nadmiar, plik.name)
    tekst = dwa(
        "Po co: {}\n\nZwykle Kamil liczy w zamkniętym miejscu, z którego nie widać Twoich plików. Ten jeden program "
        "ruszy poza nim, z Twoimi uprawnieniami: może czytać, zmieniać i usuwać Twoje pliki oraz łączyć się z "
        "siecią. Ruszy raz, najwyżej na {} s. Zatwierdź tylko, gdy wiesz, co robi.\n\nProgram ({}):\n{}",
        po_co,
        komputer.LIMIT_S,
        "Python" if rodzaj == PYTHON else "PowerShell",
        na_karcie,
    )
    czesci = [tekst, reszta] if reszta else [tekst]
    if podane:
        wiersze, tresci = _opis_plikow(czeka, podane)
        lista = polacz(*wiersze, sep="\n")
        czesci.append(dwa("\n\nDostanie też te pliki z folderu Kamila, dokładnie w tej wersji:\n{}", lista))
        if len(tresci) > MAX_NA_KARCIE:
            plik = p.katalog_wynikow() / f"{wersja(CALE_PLIKI, p.en)}.txt"
            plik.write_text(tresci, encoding="utf-8")
            _oddaj(p, plik)
            tresci = tresci[:MAX_NA_KARCIE]
            czesci.append(dwa("\n\nIch treść (początek, całość w pliku „{}” obok karty):\n{}", plik.name, tresci))
        elif tresci:
            czesci.append(dwa("\n\nIch treść:\n{}", tresci))
    if dane := ", ".join(x for x in (_nazwy(czeka / _ZALACZNIKI), _nazwy(czeka / _GOTOWE)) if x):
        czesci.append(dwa("\n\nPliki z tego zlecenia, które też dostanie: {}", dane))
    return Podglad(dwa("Program bez ochrony"), polacz(*czesci) if len(czesci) > 1 else tekst)


def _porzuc(bylo: list[dict], zostalo: list[dict]) -> None:
    """Karty już nie ma: jej kopia plików też nie jest potrzebna."""
    potrzebne = {a.get("_czeka") for a in zostalo}
    for a in bylo:
        if a.get("_czeka") and a["_czeka"] not in potrzebne:
            komputer_windows.usun(Path(a["_czeka"]))


def _uruchom(p: Praca, a: dict) -> str:
    """Po „Zatwierdź”: dokładnie ta treść i te pliki, które były na karcie."""
    rodzaj, tresc = _program(a)
    praca, czeka = Path(a["_folder"]), Path(a["_czeka"])
    if not czeka.is_dir() or _suma(czeka) != a["_suma"]:
        raise BladPamieci("pliki z karty zmieniły się albo zniknęły, więc nic nie ruszyło. Poproś o zgodę nową kartą")
    praca.mkdir(parents=True, exist_ok=True)
    zrob = komputer.uruchom if rodzaj == PYTHON else komputer.powloka
    try:
        w = zrob(
            tresc,
            praca,
            zalaczniki=czeka / _ZALACZNIKI,
            wyniki=czeka / _GOTOWE,
            bez_ochrony=True,
            **({"pliki": czeka / _PLIKI} if a.get("pliki") else {}),
        )
        nazwy = komputer.odloz(praca, PO_ZGODZIE, w.pliki)
    finally:
        komputer_windows.usun(czeka)
    opis = komputer.opis_wyniku(replace(w, pliki=[], wycofane=[], robocze=[], bez_ochrony=True))
    opis = opis.removeprefix(f"Wyjście ({w.czas_s} s):\n")
    if nazwy:
        opis += "\n\nGotowe pliki (same nie pójdą, wyślij je przez plik_wyslij): " + ", ".join(nazwy)
    if w.kod_wyjscia:
        opis += (
            "\n\nPoza piaskownicą program nie widzi folderu zespołu, tylko pliki z karty. Gdy brakło pliku albo "
            "modułu, podaj go w polu pliki, a pakiet zainstaluj w programie (python -m pip install nazwa)."
        )
    return f"Polecenie {'wykonane' if w.kod_wyjscia == 0 else 'nieudane'}. Wyjście:\n{opis}"


def narzedzie() -> Narzedzie:
    from openkamil.narzedzia import Narzedzie, _komputer_wlasciciela

    return Narzedzie(
        komputer_windows.NARZEDZIE_BEZ_OCHRONY,
        "Poproś właściciela o zgodę na uruchomienie jednego programu poza piaskownicą, z jego uprawnieniami w "
        "Windowsie. Dwa przypadki: piaskownica nie działa (mówi to błąd z kod_uruchom albo "
        "powloka_uruchom) albo program naprawdę potrzebuje czegoś spoza niej (pliki poza folderem zespołu, "
        "zainstalowany program). Właściciel widzi na karcie cały program, jego pliki i to, po co jest; po „Zatwierdź” "
        "rusza raz, w czystym folderze: ma w nim załączniki, do_watku/ i to, co podasz w polu pliki, a Ty dostajesz "
        f"zadanie z powrotem z wynikiem. Pliki z {komputer.DO_WATKU}/ znajdziesz potem w {PO_ZGODZIE}/ i wyślesz przez plik_wyslij.",
        {
            "rodzaj": (
                {"type": "string", "enum": [PYTHON, POWLOKA]},
                True,
                "python: program w Pythonie jak w kod_uruchom; powershell: polecenie jak w powloka_uruchom",
            ),
            "program": ("string", True, "cały program, dokładnie to, co się wykona"),
            "pliki": (
                {"type": "array", "items": {"type": "string"}},
                False,
                "pliki i foldery z folderu zespołu, których program potrzebuje: dane, własne moduły, pakiety; leżą potem "
                "pod tymi samymi ścieżkami, np. dane/ceny.csv, liczenie.py, .pakiety/python/requests, node_modules. "
                "Właściciel zobaczy je na karcie, a ruszy dokładnie ta wersja",
            ),
            "po_co": ("string", True, "jednym zdaniem dla właściciela: po co i co się zmieni"),
        },
        _uruchom,
        "Najpierw spróbuj w piaskownicy. Wszystko, czego potrzebujesz, zbierz w jednym programie: każdy to osobna "
        "karta. Program krótki i czytelny, bo człowiek go czyta, zanim się zgodzi.",
        w_katalogu=True,
        powtarzalne=True,
        podglad=_podglad,
        porzuc=_porzuc,
        wlaczone=wlaczone,
        dla=_komputer_wlasciciela,
        tylko_karta=True,
        skutek=zgody.Skutek(
            wybor="ten program ruszy bez ochrony, z dostępem do Twoich plików, więc zgadzasz się na niego na karcie"
        ),
    )
