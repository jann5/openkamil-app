"""Czynności na danych człowieka, które dzieją się w kontenerze Kamila: tylko tu je widać.

`python -m openkamil.serwer_wspolny.wewnatrz <czynność>`; dane wejściem, wynik wyjściem, powód błędu (jedno słowo z listy
POWODY) na wyjściu błędów. Program na maszynie dostaje wyłącznie wynik: parę kluczy zaszyfrowaną dla przeglądarki, kopię jako
strumień, „działa” albo „nie działa”.

W kopii nie ma logowania do AI, sesji przeglądarki, połączonych urządzeń, pobranych programów ani ich ustawień: po odtworzeniu człowiek
loguje się i łączy telefon od nowa, a urządzenie odłączone po zrobieniu kopii nie wraca ani na chwilę. Reszta wraca gotowa
do pracy: z prawem do uruchamiania, pustymi folderami i dowiązaniami, które nie wychodzą poza katalog danych."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import signal
import sqlite3
import sys
import tarfile
import time
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import closing, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, BinaryIO

SERWER = "http://127.0.0.1:8000"
# Numer układu kopii: nowszej nie rozpakuje starszy Kamil. 1: same pliki; 2: także foldery, dowiązania i prawo do uruchamiania.
UKLAD = 2
OPIS, KONIEC, DANE = "kopia.json", "koniec.json", "dane/"
MIGAWKA = "przed-aktualizacja.db"
ROBOCZY, PROBA = ".kopia-robocza", ".proba-kopii"
# Poza kopią: logowania do AI i stron, połączone urządzenia, rzeczy do pobrania od nowa i kopie robocze. Także wiadomości
# odebrane ze Slacka: w kopii przeżyłyby swoje 30 dni i odłączenie Slacka.
POMIJANE = re.compile(
    r"konta|konta-pokaz|telefon\.json|programy|kopie-danych|mowa|niedokonczone|ekran|przegladarka-profil.*|"
    r"przegladarki.*\.json|slack_odebrane|\.kopia-robocza|\.proba-kopii|\.paczka-robocza|lost\+found"
)
# Folder domowy programów (HOME z obrazu serwera). Do kopii idą pliki człowieka, np. pobrane w przeglądarce. Ukryte rzeczy
# to pamięć podręczna i raporty awarii, a w raporcie awarii Chromium bywa treść otwartej strony.
DOM = "dom"
W_CALOSCI = 16 * 1024 * 1024  # mniejszy plik czytamy naraz, więc nie zmieni się w połowie
ZAPAS = 500 * 1024 * 1024
# Długie czynności i ich foldery robocze. Idą po jednej; ta, której nikt już nie słucha, ma zniknąć razem z folderem.
DLUGIE = {"kopia": ROBOCZY, "sprawdz": PROBA}
MODULY = {"openkamil.serwer_wspolny.wewnatrz"}  # po nich poznajemy własne procesy
NAJDLUZEJ_S = 4 * 3600  # dłużej niż jakikolwiek limit po stronie maszyny


class Blad(Exception):
    """Powód z POWODY: jedyne, co reszta świata dowiaduje się o błędzie."""


def _katalog() -> Path:
    return Path(os.environ.get("OPENKAMIL_KATALOG_DANYCH", "/dane"))


def _teraz() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- parowanie ----------------------------------------------------------------------------------------------------------
def zaszyfruj(klucz_publiczny: str, tekst: str) -> str:
    """RSA-OAEP (SHA-256) kluczem z przeglądarki (SPKI w base64url). Odczyta tylko ta karta przeglądarki."""
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.hazmat.primitives.serialization import load_der_public_key

    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]{300,1200}", klucz_publiczny):
            raise ValueError
        klucz = load_der_public_key(base64.urlsafe_b64decode(klucz_publiczny + "=" * (-len(klucz_publiczny) % 4)))
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise Blad("zly_klucz") from None
    if not isinstance(klucz, rsa.RSAPublicKey) or not 2048 <= klucz.key_size <= 4096:
        raise Blad("zly_klucz")
    sha = hashes.SHA256()
    dane = klucz.encrypt(tekst.encode(), padding.OAEP(padding.MGF1(sha), sha, None))
    return base64.urlsafe_b64encode(dane).rstrip(b"=").decode()


def _zapytaj(metoda: str, sciezka: str, cialo: object = None) -> Any:
    z = urllib.request.Request(
        SERWER + sciezka,
        method=metoda,
        data=None if cialo is None else json.dumps(cialo).encode(),
        headers={"X-OpenKamil": "1", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(z, timeout=20) as r:
            return json.loads(r.read() or b"null")
    except urllib.request.HTTPError as e:
        raise Blad("za_duzo_urzadzen" if e.code == 409 else "nie_odpowiada") from None
    except (OSError, ValueError):
        raise Blad("nie_odpowiada") from None


def parowanie(klucz_publiczny: str, nazwa: str = "") -> dict:
    zaszyfruj(klucz_publiczny, "")  # zły klucz: bez urządzenia, którego nikt nie odbierze
    p = _zapytaj("POST", "/ai/telefon", {"nazwa": (nazwa or "Przeglądarka")[:40], "wlasciciel": True})
    return {"zaszyfrowane": zaszyfruj(klucz_publiczny, p["adres"].partition("#para=")[2])}


def _chwila(iso: object) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def odlacz_urzadzenia(przed: object) -> dict:
    """Zostają tylko urządzenia połączone po tej chwili. Kamil zapisuje datę co do sekundy, więc ta sama sekunda też
    odpada, tak samo jak wpis bez czytelnej daty. „Zrobione” dopiero, gdy na liście nie ma już żadnego starego."""
    granica = _chwila(przed)
    if granica is None:
        raise Blad("zla_data")

    def stare() -> list[str]:
        lista = _zapytaj("GET", "/ai/telefon")["urzadzenia"]
        return [u["id"] for u in lista if (dodano := _chwila(u["dodano"])) is None or dodano <= granica]

    for u in stare():
        with suppress(Blad):  # ktoś właśnie sam je odłączył albo Kamil się zaciął: rozstrzyga druga lista
            _zapytaj("DELETE", f"/ai/telefon/{u}")
    if stare():
        raise Blad("nie_odpowiada")
    return {}


def polaczone() -> dict:
    """Czy człowiek podłączył AI i komunikator. Samo tak albo nie. Konto, którego logowanie wygasło, też się liczy:
    o ponownym połączeniu mówi człowiekowi sam Kamil."""
    ai = any(k["dostepny"] and (k["zalogowany"] or k["wygaslo"]) for k in _zapytaj("GET", "/ai/konta"))
    # Link do rozmowy jest od zapisania połączenia, także wtedy, gdy Slack akurat nie odpowiada. Sam bot Telegrama albo
    # Discorda to jeszcze nie rozmowa: liczy się dopiero „Start” właściciela i serwer, na który bota dodano.
    gotowe = {
        "slack": ("polaczony", "link_rozmowy"),
        "teams": ("polaczony", "link_rozmowy"),
        "telegram": ("wlasciciel",),
        "discord": ("serwery",),
    }
    return {"ai": ai, "komunikator": any(any(map(_zapytaj("GET", f"/ai/{k}").get, p)) for k, p in gotowe.items())}


def zdrowie() -> dict:
    d = _zapytaj("GET", "/zdrowie")
    return {"dziala": d.get("status") == "ok", "wersja": d.get("wersja"), "pracuje": bool(d.get("pracuje"))}


def lacznosc() -> dict:
    """Czy Kamil widzi przekaźnik. Bez połączonych urządzeń nie ma po co się łączyć, więc wtedy też „nie”."""
    d = _zapytaj("GET", "/ai/telefon")
    return {"polaczony": d["polaczony"], "urzadzen": len(d["urzadzenia"])}


def programy() -> dict:
    """Czy system serwera pozwala Kamilowi uruchamiać programy. To wynik próby samego Kamila, nie zgadywanie."""
    return {"dziala": all(r["cel"] != "programy" for r in _zapytaj("GET", "/ai/naprawy"))}


# --- kopia --------------------------------------------------------------------------------------------------------------
def _sqlite(p: Path) -> bool:
    with open(p, "rb") as f:
        return f.read(16) == b"SQLite format 3\0"


def _wpisy(katalog: Path) -> Iterator[Path]:
    """Wszystko, co należy do danych; folder przed swoją zawartością. Do dowiązanych folderów nie wchodzi."""
    for gora, foldery, pliki in os.walk(katalog):
        if Path(gora) == katalog:
            foldery[:] = [f for f in foldery if not POMIJANE.fullmatch(f)]
            pliki = [f for f in pliki if not POMIJANE.fullmatch(f)]
        elif Path(gora) == katalog / DOM:
            foldery[:] = [f for f in foldery if not f.startswith(".")]
            pliki = [f for f in pliki if not f.startswith(".")]
        foldery.sort()
        yield from (Path(gora) / n for n in foldery)
        yield from (Path(gora) / n for n in sorted(pliki) if not n.endswith(("-wal", "-shm", "-journal")))


def _pliki(katalog: Path) -> Iterator[Path]:
    """Zwykłe pliki z danymi, bez dowiązań i gniazd."""
    return (p for p in _wpisy(katalog) if p.is_file() and not p.is_symlink())


def _dokad(katalog: Path, p: Path) -> str | None:
    """Cel dowiązania względem katalogu danych. None: wychodzi poza ten katalog (też przez inne dowiązanie) albo się zapętla."""
    try:
        p.stat()
    except FileNotFoundError:
        pass  # celu już nie ma: liczy się, gdzie leżał
    except OSError:
        return None
    korzen, cel = os.path.realpath(katalog), os.path.realpath(p)
    return os.path.relpath(cel, korzen) if cel.startswith(korzen + os.sep) else None


def _skopiuj_baze(skad: Path, dokad: Path) -> None:
    with closing(sqlite3.connect(skad, timeout=60)) as a, closing(sqlite3.connect(dokad)) as b:
        a.backup(b)
        if [w for (w,) in b.execute("PRAGMA quick_check")] != ["ok"]:
            raise Blad("zla_kopia")


def _prawa(mode: int) -> int:
    """Tylko dla właściciela. Z praw pliku zostaje jedno: czy da się go uruchomić."""
    return 0o700 if mode & 0o100 else 0o600


def _dodaj(tar: tarfile.TarFile, nazwa: str, dane: bytes, czas: float = 0, prawa: int = 0o600) -> int:
    i = tarfile.TarInfo(nazwa)
    i.size, i.mtime, i.mode = len(dane), int(czas), prawa
    tar.addfile(i, io.BytesIO(dane))
    return len(dane)


def _dodaj_plik(tar: tarfile.TarFile, nazwa: str, p: Path) -> int:
    with open(p, "rb") as f:
        s = os.fstat(f.fileno())
        if s.st_size <= W_CALOSCI:
            return _dodaj(tar, nazwa, f.read(), s.st_mtime, _prawa(s.st_mode))
        i = tarfile.TarInfo(nazwa)
        i.size, i.mtime, i.mode = s.st_size, int(s.st_mtime), _prawa(s.st_mode)
        tar.addfile(i, f)  # plik skrócony w trakcie czytania przerywa kopię, następna próba zrobi ją od nowa
        return s.st_size


def _dodaj_folder(tar: tarfile.TarFile, nazwa: str) -> None:
    i = tarfile.TarInfo(nazwa)
    i.type, i.mode = tarfile.DIRTYPE, 0o700
    tar.addfile(i)


def _dodaj_dowiazanie(tar: tarfile.TarFile, nazwa: str, katalog: Path, p: Path) -> bool:
    """Zapisane względnie, więc działa pod każdą ścieżką. False: prowadzi poza kopię, więc nie wchodzi."""
    try:
        cel, dokad = os.readlink(p), _dokad(katalog, p)
    except FileNotFoundError:
        return False
    if dokad is None or POMIJANE.fullmatch(dokad.split(os.sep)[0]):
        return False
    # Zostaje droga, którą wybrał program (np. przez „current”), o ile po zapisaniu względnym prowadzi w to samo miejsce.
    gora = os.path.realpath(p.parent)
    wprost = os.path.relpath(os.path.realpath(p), gora)
    droga = os.path.relpath(os.path.join(gora, cel), gora)
    w_srodku = os.path.normpath(os.path.join(gora, droga)).startswith(os.path.realpath(katalog) + os.sep)
    i = tarfile.TarInfo(nazwa)
    i.type, i.mode = tarfile.SYMTYPE, 0o700
    i.linkname = droga if w_srodku and os.path.realpath(os.path.join(gora, droga)) == os.path.realpath(p) else wprost
    tar.addfile(i)
    return True


def kopia(wyjscie: BinaryIO, katalog: Path | None = None) -> dict:
    """Cały katalog danych jako tar.gz. Bazy przez kopię SQLite, więc Kamil w tym czasie normalnie pracuje."""
    katalog = katalog or _katalog()
    robocze = katalog / ROBOCZY
    shutil.rmtree(robocze, ignore_errors=True)
    robocze.mkdir(mode=0o700)
    ile = bajtow = folderow = 0
    dowiazania = []
    try:
        with tarfile.open(fileobj=wyjscie, mode="w|gz", format=tarfile.PAX_FORMAT) as tar:
            _dodaj(tar, OPIS, json.dumps({"uklad": UKLAD, "czas": _teraz()}).encode())
            for p in _wpisy(katalog):
                nazwa = DANE + p.relative_to(katalog).as_posix()
                if p.is_symlink():
                    dowiazania.append((nazwa, p))
                    continue
                if p.is_dir():
                    _dodaj_folder(tar, nazwa)
                    folderow += 1
                    continue
                if not p.is_file():
                    continue  # gniazdo albo kolejka: żyje tylko razem z programem
                try:
                    baza = _sqlite(p)
                    if baza:
                        tymczasowa = robocze / "baza.db"
                        tymczasowa.unlink(missing_ok=True)
                        _skopiuj_baze(p, tymczasowa)
                        p = tymczasowa
                    bajtow += _dodaj_plik(tar, nazwa, p)
                    ile += 1
                except FileNotFoundError:
                    if baza_glowna(nazwa):
                        raise
                    continue  # Kamil właśnie skasował ten plik
            # Dowiązania na końcu: przy rozpakowywaniu żaden plik nie może wtedy trafić „przez” dowiązanie.
            ile_dowiazan = sum(_dodaj_dowiazanie(tar, n, katalog, p) for n, p in dowiazania)
            koniec = {"plikow": ile, "bajtow": bajtow, "folderow": folderow, "dowiazan": ile_dowiazan}
            _dodaj(tar, KONIEC, json.dumps(koniec).encode())
        return koniec
    finally:
        shutil.rmtree(robocze, ignore_errors=True)


def baza_glowna(nazwa: str) -> bool:
    return nazwa == DANE + "openkamil.db"


def _rozpakuj(wejscie: BinaryIO, cel: Path) -> dict:
    """Rozpakowuje do pustego katalogu i sprawdza: układ, komplet (koniec.json), dowiązania i każdą bazę."""
    opis = koniec = None
    uklad = ile = bajtow = folderow = 0
    dowiazania: list[Path] = []
    try:
        with tarfile.open(fileobj=wejscie, mode="r|gz") as tar:
            for i in tar:
                if koniec is not None:
                    raise Blad("zla_kopia")
                if opis is None:
                    opis = json.loads(tar.extractfile(i).read(10_000)) if i.name == OPIS and i.isreg() else {}
                    uklad = opis.get("uklad")
                    if type(uklad) is not int or uklad < 1:
                        raise Blad("zla_kopia")
                    if uklad > UKLAD:
                        raise Blad("nowsza_kopia")
                elif i.name == KONIEC:
                    koniec = json.loads(tar.extractfile(i).read(10_000))
                elif not i.name.startswith(DANE) or not (i.isreg() or (uklad > 1 and (i.isdir() or i.issym()))):
                    raise Blad("zla_kopia")
                else:
                    i.name = i.name.removeprefix(DANE)
                    if i.issym():
                        if os.path.lexists(cel / i.name):
                            raise Blad("zla_kopia")
                        dowiazania.append(cel / i.name)
                    elif dowiazania:  # po dowiązaniach nic już nie zapisujemy
                        raise Blad("zla_kopia")
                    elif i.isdir():
                        folderow += 1
                    else:
                        if shutil.disk_usage(cel).free < i.size + ZAPAS:
                            raise Blad("malo_dysku")
                        i.mode = _prawa(i.mode)
                        ile, bajtow = ile + 1, bajtow + i.size
                    tar.extract(i, cel, filter="data")
    except (tarfile.TarError, EOFError, ValueError, AttributeError, OSError) as e:
        if isinstance(e, OSError) and e.errno == 28:
            raise Blad("malo_dysku") from None
        raise Blad("zla_kopia") from None
    komplet = {"plikow": ile, "bajtow": bajtow}
    if uklad > 1:
        komplet |= {"folderow": folderow, "dowiazan": len(dowiazania)}
    if koniec != komplet or not (cel / "openkamil.db").is_file() or (cel / "openkamil.db").is_symlink():
        raise Blad("zla_kopia")
    # filter="data" ocenia każde dowiązanie z osobna; dopiero komplet mówi, dokąd prowadzą jedno przez drugie.
    if any(_dokad(cel, p) is None for p in dowiazania):
        raise Blad("zla_kopia")
    for p in _pliki(cel):
        if _sqlite(p):
            try:
                with closing(sqlite3.connect(p)) as b:
                    dobra = [w for (w,) in b.execute("PRAGMA quick_check")] == ["ok"]
            except sqlite3.DatabaseError:
                dobra = False
            if not dobra:
                raise Blad("zla_kopia")
    return {"czas": opis["czas"], **koniec}


def sprawdz(wejscie: BinaryIO, katalog: Path | None = None) -> dict:
    """Próba odtworzenia: ta sama droga co prawdziwe odtworzenie, tylko do katalogu, który zaraz znika."""
    cel = (katalog or _katalog()) / PROBA
    shutil.rmtree(cel, ignore_errors=True)
    cel.mkdir(mode=0o700)
    try:
        return _rozpakuj(wejscie, cel)
    finally:
        shutil.rmtree(cel, ignore_errors=True)


def _znacznik(katalog: Path, kopia_z: str, powod: str) -> None:
    """Znacznik dla kopia_danych.po_przywroceniu: stare zlecenia się zamykają, nic nie wychodzi drugi raz."""
    f = katalog / "kopie-danych"
    f.mkdir(mode=0o700, exist_ok=True)
    (f / "przywrocono.json").write_text(json.dumps({"kopia": kopia_z, "powod": powod}), encoding="utf-8")


def odtworz(wejscie: BinaryIO, katalog: Path | None = None) -> dict:
    """Kopia na czystej maszynie. Gdy są tu już jakieś dane, nic nie robi."""
    katalog = katalog or _katalog()
    if (katalog / "openkamil.db").exists():
        raise Blad("sa_dane")
    cel = katalog / PROBA
    shutil.rmtree(cel, ignore_errors=True)
    cel.mkdir(mode=0o700)
    try:
        wynik = _rozpakuj(wejscie, cel)
        _znacznik(katalog, wynik["czas"], "serwer")
        # Baza na końcu: dopóki jej nie ma, przerwane odtworzenie można zacząć od nowa.
        for p in sorted(cel.iterdir(), key=lambda p: p.name == "openkamil.db"):
            if POMIJANE.fullmatch(p.name):  # kopia sprzed zmiany tej listy
                continue
            dokad = katalog / p.name
            if dokad.is_dir() and not dokad.is_symlink():
                shutil.rmtree(dokad)
            else:
                dokad.unlink(missing_ok=True)
            os.replace(p, dokad)
        return wynik
    finally:
        shutil.rmtree(cel, ignore_errors=True)


# --- aktualizacja -------------------------------------------------------------------------------------------------------
def _uklad_bazy(p: Path) -> list[str]:
    if not p.is_file():
        return []
    with closing(sqlite3.connect(p, timeout=30)) as b:
        try:
            return sorted(w for (w,) in b.execute("SELECT version_num FROM alembic_version"))
        except sqlite3.OperationalError:
            return []


def migawka(katalog: Path | None = None) -> dict:
    """Baza sprzed aktualizacji. Kamil wtedy stoi."""
    katalog = katalog or _katalog()
    baza, f = katalog / "openkamil.db", katalog / "kopie-danych"
    if not baza.is_file():
        return {"uklad": []}
    if shutil.disk_usage(katalog).free < baza.stat().st_size + ZAPAS:
        raise Blad("malo_dysku")
    f.mkdir(mode=0o700, exist_ok=True)
    nowa = f / (MIGAWKA + ".tmp")
    nowa.unlink(missing_ok=True)
    _skopiuj_baze(baza, nowa)
    os.replace(nowa, f / MIGAWKA)
    return {"uklad": _uklad_bazy(baza)}


def przywroc_migawke(katalog: Path | None = None) -> dict:
    """Po nieudanej aktualizacji. Baza, której nowa wersja nie przebudowała, zostaje: nic z niej nie ginie."""
    katalog = katalog or _katalog()
    baza, m = katalog / "openkamil.db", katalog / "kopie-danych" / MIGAWKA
    if not m.is_file():
        raise Blad("brak_migawki")
    try:
        ta_sama = baza.is_file() and _uklad_bazy(baza) == _uklad_bazy(m)
    except sqlite3.DatabaseError:
        ta_sama = False
    if ta_sama:
        return {"przywrocona": False}
    czas = datetime.fromtimestamp(m.stat().st_mtime, UTC).isoformat(timespec="seconds")
    _znacznik(katalog, czas, "aktualizacja")
    for reszta in ("-wal", "-shm", "-journal"):
        baza.with_name(baza.name + reszta).unlink(missing_ok=True)
    os.replace(m, baza)
    return {"przywrocona": True}


def usun_migawke(katalog: Path | None = None) -> dict:
    ((katalog or _katalog()) / "kopie-danych" / MIGAWKA).unlink(missing_ok=True)
    return {}


# --- porzucone czynności ------------------------------------------------------------------------------------------------
def _porzucone() -> list[int]:
    """Inne długie czynności na tych samych danych: program, czynność i katalog muszą się zgadzać."""
    dane = f"OPENKAMIL_KATALOG_DANYCH={os.environ.get('OPENKAMIL_KATALOG_DANYCH', '')}".encode()
    znalezione = []
    for p in Path("/proc").glob("[0-9]*"):
        with suppress(OSError):  # skończył się w trakcie albo należy do kogoś innego
            a = (p / "cmdline").read_bytes().split(b"\0")[:-1]
            nasza = MODULY & {x.decode("utf-8", "replace") for x in a} and a[-1].decode("utf-8", "replace") in DLUGIE
            if nasza and int(p.name) != os.getpid() and dane in (p / "environ").read_bytes().split(b"\0"):
                znalezione.append(int(p.name))
    return znalezione


def przerwij(katalog: Path | None = None) -> dict:
    """Program na maszynie przestał słuchać (za długo, zerwana sieć, restart): czynność kończy się, a po niej znika kopia robocza."""
    ile = 0
    for _ in range(50):
        if not (p := _porzucone()):
            break
        for pid in p:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)
                ile += 1
        time.sleep(0.1)
    for n in DLUGIE.values():
        shutil.rmtree((katalog or _katalog()) / n, ignore_errors=True)
    return {"przerwane": ile}


CZYNNOSCI = {
    "zdrowie": zdrowie,
    "polaczone": polaczone,
    "lacznosc": lacznosc,
    "programy": programy,
    "przerwij": przerwij,
    "migawka": migawka,
    "przywroc-migawke": przywroc_migawke,
    "usun-migawke": usun_migawke,
}


# Te same oddają wynik prosto na wyjście, bez składania go w pamięci.
STRUMIENIE: dict[str, Callable[[BinaryIO, BinaryIO], object]] = {"kopia": lambda _wej, wyj: kopia(wyj)}


def main(argv: list[str]) -> int:
    co = argv[0] if len(argv) == 1 else ""
    wej, wyj = sys.stdin.buffer, sys.stdout.buffer
    os.umask(0o077)
    if co in DLUGIE:
        signal.alarm(NAJDLUZEJ_S)  # nawet gdy nikt nie przyjdzie posprzątać, kopia bazy nie zostaje na zawsze
        przerwij()
    try:
        if co in STRUMIENIE:
            STRUMIENIE[co](wej, wyj)
            return 0
        if co == "parowanie":
            d = json.loads(wej.read(10_000))
            wynik = parowanie(str(d.get("klucz_publiczny")), str(d.get("nazwa") or ""))
        elif co == "odlacz-urzadzenia":
            wynik = odlacz_urzadzenia(json.loads(wej.read(10_000)).get("przed"))
        elif co in ("sprawdz", "odtworz"):
            wynik = {"sprawdz": sprawdz, "odtworz": odtworz}[co](wej)
        elif co in CZYNNOSCI:
            wynik = CZYNNOSCI[co]()
        else:
            print("nieznana_czynnosc", file=sys.stderr)
            return 2
    except Blad as e:
        print(e, file=sys.stderr)
        return 3
    wyj.write(json.dumps(wynik).encode())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
