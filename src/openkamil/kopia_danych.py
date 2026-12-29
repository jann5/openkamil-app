"""Kopia bazy Kamila na tym komputerze i powrót do niej, gdy plik z danymi się uszkodzi (np. po zaniku prądu).

Tylko SQLite, czyli aplikacja na komputer. Na serwerze zespołu z PostgreSQL kopie robi administrator.

- Raz na dobę, po porządkach (przechowywanie.py), powstaje kopia w `<katalog danych>/kopie-danych/`. Zostają dwie
  ostatnie, więc to, co człowiek usunął, znika także z kopii po dwóch dniach pracy Kamila. „Usuń moje dane” kasuje
  kopie od razu.
- Gdy nowa wersja aplikacji ma zmienić układ bazy, najpierw powstaje kopia sprzed zmiany. Starsza wersja nie otworzy
  zmienionej bazy, a z tej kopii wstaje. Bez kopii baza się nie zmienia. Ta kopia zostaje dodatkowo, dopóki Kamil po
  aktualizacji nie skończy pierwszego zlecenia, najdłużej 30 dni.
- Przy starcie, przed migracją, sprawdzamy bazę. Uszkodzoną odkładamy obok (30 dni) i wraca najnowsza dobra kopia.
- Kopia nie wie, co Kamil zrobił po jej zapisaniu. Dlatego `po_przywroceniu` przed startem kolejki zamyka stare
  zlecenia, karty i zgody stałe i wstrzymuje wysyłanie plików osobom z zespołu: nic nie wychodzi drugi raz i nie wraca
  zgoda, którą ktoś zdążył cofnąć. Pamięć uzupełnia z plików .md (pamiec_md.py), które Kamil zapisuje po każdej zmianie.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import re
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select, update
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from openkamil.config import ustawienia
from openkamil.przyczyna_startu import MALO_MIEJSCA, BrakKopii, NieudanaMigracja

log = logging.getLogger(__name__)

FOLDER = "kopie-danych"
TRWA = "migracja-trwa"  # tę samą nazwę zna desktop/przyczyna-startu.js
ILE = 2
CO_ILE = timedelta(hours=20)  # przebieg jest raz na dobę; zapas na wcześniejsze włączenie komputera
ODLOZONA_DNI = 30
ZAPAS_MIEJSCA = 200 * 1024 * 1024
_CZAS = "%Y%m%dT%H%M%SZ"
_KOPIA = re.compile(r"openkamil-(\d{8}T\d{6}Z)\.db")
_ODLOZONA = re.compile(r"uszkodzona-(\d{8}T\d{6}Z)")
_WPIS = re.compile(r"[ \t]*\^f(\d+)\b")
_USZKODZENIE = ("*** in database", "Tree ", "database disk image is malformed")
ODSTEP_NUMEROW = 1000

POWOD = "Zamknięte po powrocie do kopii danych."
WROCILEM = (
    "Mój plik z danymi się uszkodził, więc wróciłem do kopii: {kiedy}. Pamięć uzupełniłem z osobnych plików, ale "
    "późniejszych rozmów i ustawień mogę nie mieć."
)
COFNIETA = (
    "Nowa wersja nie wystartowała, więc wróciłem do poprzedniej i do danych sprzed aktualizacji: {kiedy}. Pamięć "
    "uzupełniłem z osobnych plików, ale późniejszych rozmów i ustawień mogę nie mieć."
)
NA_NOWYM_SERWERZE = (
    "Mój serwer został postawiony od nowa z kopii danych: {kiedy}. Późniejszych rozmów i ustawień mogę nie mieć. "
    "Zaloguj mnie jeszcze raz do konta AI, bo logowania nie trzymam w kopii."
)
NIE_RUSZAM = "Zleceń i kart, które czekały w kopii, nie wznawiam sam, żeby nic nie wyszło drugi raz."
ZAMKNIETE = "Zamknięte zlecenia:"
MOGLO_WYJSC = "coś mogło już wyjść, sprawdź"
NIC_NIE_WYSZLO = "nie zacząłem, nic nie wyszło"
JESZCZE_RAZ = (
    "Każde wróci po kliknięciu „Zleć jeszcze raz”: na ekranie głównym w „Przerwanych zleceniach” albo w rozmowie, z "
    "której przyszło."
)
PRYWATNE = "Zamknięte zlecenia z prywatnych rozmów innych osób: {ile}. Piszę o nich tylko w tych rozmowach."
NA_LISCIE = 20
ZGODY = "O rzeczy, na które miałem stałą zgodę, zapytam od nowa."
MINELY = "Minęła pora tych jednorazowych zadań i nie wiem, czy je zrobiłem: {nazwy}. Sprawdź je, proszę."
PLIKI = (
    "Wstrzymałem wysyłanie plików osobom z zespołu: {nazwy}. Jeśli dalej mają je dostawać, wznów to w Zaplanowanych."
)
PYTANIA = (
    "Wstrzymałem pytania i przypomnienia do osób: {nazwy}. Część osób mogła już je dostać. Jeśli mam pisać dalej, wznów "
    "to w Zaplanowanych."
)
TABLICE = (
    "Te tablice w Slacku nie są już odświeżane: {nazwy}. Jeśli mają działać dalej, poproś o wystawienie ich od nowa."
)
DALEJ = "Na to dalej czekam: {nazwy}. Jeśli to już załatwione, usuń to z listy zadań."


def _teraz() -> datetime:
    return datetime.now(UTC)


def _baza() -> Path | None:
    u = make_url(ustawienia().url_bazy)
    if u.get_backend_name() != "sqlite" or not u.database or u.database == ":memory:":
        return None
    return Path(u.database)


def _folder() -> Path:
    return ustawienia().katalog_danych / FOLDER


def _znacznik() -> Path:
    return _folder() / "przywrocono.json"


def _czas(p: Path, wzor: re.Pattern[str]) -> datetime | None:
    m = wzor.fullmatch(p.name)
    return datetime.strptime(m.group(1), _CZAS).replace(tzinfo=UTC) if m else None


def kopie() -> list[Path]:
    """Od najnowszej."""
    f = _folder()
    return sorted((p for p in f.iterdir() if _czas(p, _KOPIA)), reverse=True) if f.is_dir() else []


def _uszkodzona(p: Path) -> bool:
    """Tylko pewne uszkodzenie pliku. Blokada, brak miejsca albo praw to nie powód, żeby cofać dane."""
    if p.stat().st_size == 0:
        return True
    try:
        with closing(sqlite3.connect(p, timeout=30)) as b:
            return any(str(w).startswith(_USZKODZENIE) for (w,) in b.execute("PRAGMA quick_check"))
    except sqlite3.DatabaseError as e:
        kod = (getattr(e, "sqlite_errorcode", None) or 0) & 0xFF
        return kod in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def _na_dysk(p: Path) -> None:
    with open(p, "rb+") as f:
        os.fsync(f.fileno())


# --- kopia raz na dobę i przed aktualizacją -----------------------------------------------------------------------------
def _rozmiar(baza: Path) -> int:
    return sum(p.stat().st_size for p in (baza, baza.with_name(baza.name + "-wal")) if p.is_file())


def _zapisz(baza: Path, teraz: datetime) -> Path:
    """Sprawdzona kopia pod ostateczną nazwą albo wyjątek; niepełna nigdy nie zostaje."""
    folder = _folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    tymczasowa = folder / ".nowa.db"
    try:
        tymczasowa.unlink(missing_ok=True)
        tymczasowa.touch(mode=0o600)
        with closing(sqlite3.connect(baza, timeout=30)) as b:
            # Spójny obraz bez zatrzymywania pracy; nie przenosi resztek usuniętych wpisów.
            b.execute("VACUUM INTO ?", (str(tymczasowa),))
        if _uszkodzona(tymczasowa):
            raise sqlite3.DatabaseError("kopia nie przeszła sprawdzenia")
        _na_dysk(tymczasowa)
        nowa = folder / f"openkamil-{teraz.astimezone(UTC).strftime(_CZAS)}.db"
        os.replace(tymczasowa, nowa)
    finally:
        tymczasowa.unlink(missing_ok=True)
    zostaja = {*kopie()[:ILE], *_sprzed_aktualizacji(baza, teraz)}
    for p in kopie():
        if p not in zostaja:
            p.unlink(missing_ok=True)
    return nowa


def zrob(teraz: datetime | None = None, *, wymus: bool = False) -> Path | None:
    """Nowa kopia, gdy ostatnia ma ponad `CO_ILE`. Uszkodzona baza nie wypiera dobrych kopii."""
    baza, teraz = _baza(), teraz or _teraz()
    if baza is None or not baza.is_file():
        return None
    _sprzatnij_odlozone(teraz)
    stare = kopie()
    if stare and not wymus and teraz - _czas(stare[0], _KOPIA) < CO_ILE:
        return None
    if shutil.disk_usage(baza.parent).free < 2 * _rozmiar(baza) + ZAPAS_MIEJSCA:
        log.warning("kopia danych: za mało miejsca na dysku, zostaje poprzednia")
        return None
    return _zapisz(baza, teraz)


def _uklad(p: Path) -> set[str] | None:
    """Numer układu bazy. None: w pliku nie ma jeszcze żadnych tabel."""
    with closing(sqlite3.connect(p, timeout=30)) as b:
        tabele = {t for (t,) in b.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "alembic_version" not in tabele:
            return set() if tabele else None
        return {w for (w,) in b.execute("SELECT version_num FROM alembic_version")}


def _sprzed_aktualizacji(baza: Path, teraz: datetime) -> list[Path]:
    """Kopie, których zwykła kopia dobowa nie wypiera: ostatnia z każdego starszego układu bazy, dopóki po niej Kamil
    nie zaczął i nie skończył żadnego zlecenia. Samo to, że nowa wersja się włączyła, niczego jeszcze nie dowodzi."""
    zostaja: list[Path] = []
    try:
        widziane = [_uklad(baza)]
        for p in kopie():
            czas = _czas(p, _KOPIA)
            if teraz - czas > timedelta(days=ODLOZONA_DNI):
                break
            if (uklad := _uklad(p)) in widziane:
                continue
            widziane.append(uklad)
            with closing(sqlite3.connect(baza, timeout=30)) as b:
                zapytanie = "SELECT 1 FROM zlecenia WHERE stan='gotowe' AND datetime(zaczeto) > datetime(?) LIMIT 1"
                dziala = b.execute(zapytanie, (czas.strftime("%Y-%m-%d %H:%M:%S"),)).fetchone()
            if not dziala:
                zostaja.append(p)
    except sqlite3.Error:  # nie wiemy, więc niczego nie usuwamy
        log.warning("kopia danych: nie sprawdzono, które kopie są sprzed aktualizacji", exc_info=True)
        return kopie()
    return zostaja


def przed_migracja(migracje: Path) -> Path | None:
    """Sprawdzona kopia tuż przed zmianą układu bazy; None, gdy nie ma czego zmieniać albo kopia tej bazy już jest.

    Bez kopii migracja nie rusza: wyjątek kończy start zrozumiałym powodem (przyczyna_startu.py), a baza zostaje, jaka
    była. Migrację przerwaną w połowie SQLite cofa w całości (migrations/env.py), więc następny start robi ją od nowa."""
    from alembic.script import ScriptDirectory

    baza = _baza()
    if baza is None or not baza.is_file():
        return None
    skrypty = ScriptDirectory(str(migracje))
    try:
        uklad = _uklad(baza)
        # Baza z nowszej wersji też ma inny numer, ale nic z nią nie zrobimy, więc kopia niepotrzebna.
        if uklad is None or uklad == set(skrypty.get_heads()):
            return None
        if not uklad <= {r.revision for r in skrypty.walk_revisions()}:
            return None
        zmieniona = max(p.stat().st_mtime for p in (baza, baza.with_name(baza.name + "-wal")) if p.is_file())
        if (stare := kopie()) and stare[0].stat().st_mtime >= zmieniona and not _uszkodzona(stare[0]):
            return None  # ponowny start: ta sama baza ma już dobrą kopię
        # Miejsce na kopię i na samą migrację, która może przepisać całą bazę (dziennik SQLite i plik).
        if shutil.disk_usage(baza.parent).free < 3 * _rozmiar(baza) + MALO_MIEJSCA:
            raise OSError(errno.ENOSPC, "za mało miejsca na kopię przed aktualizacją")
        return _zapisz(baza, _teraz())
    except Exception as e:
        raise BrakKopii("nie powstała kopia danych przed aktualizacją") from e


def _zmieni_uklad(przed: set[str] | None, migracje: Path) -> bool:
    from alembic.script import ScriptDirectory

    return przed is not None and przed != set(ScriptDirectory(str(migracje)).get_heads())


@contextmanager
def zmiana_ukladu(migracje: Path) -> Iterator[None]:
    """Wokół migracji: gdy się nie uda, a baza została w starym układzie, start kończy się powodem `migracja`.

    Aplikacja przestaje wtedy ponawiać i może wrócić do poprzedniej wersji bez ruszania bazy (desktop/main.js).
    Gdy nie ma pewności, w jakim układzie jest baza, błąd idzie dalej bez zmian. Plik TRWA zostaje tylko wtedy, gdy
    proces zginął w trakcie: aplikacja liczy taki koniec tak samo, bo SQLite cofa przerwaną zmianę w całości."""
    baza = _baza()
    przed = _uklad(baza) if baza is not None and baza.is_file() else None
    trwa = ustawienia().katalog_danych / TRWA
    with suppress(OSError):  # bez tego pliku start dalej działa, tylko nie liczymy zabitego procesu
        trwa.unlink(missing_ok=True)  # po zaniku prądu
        if _zmieni_uklad(przed, migracje):
            trwa.touch()
    try:
        yield
    except Exception as e:
        try:
            zostala = przed is not None and _uklad(baza) == przed
        except sqlite3.Error:
            zostala = False
        if zostala:
            raise NieudanaMigracja("układ bazy się nie zmienił") from e
        raise
    finally:
        with suppress(OSError):
            trwa.unlink(missing_ok=True)


def _sprzatnij_odlozone(teraz: datetime) -> None:
    f = _folder()
    for p in list(f.iterdir()) if f.is_dir() else []:
        if (t := _czas(p, _ODLOZONA)) and teraz - t > timedelta(days=ODLOZONA_DNI):
            shutil.rmtree(p, ignore_errors=True)


def zapomnij() -> None:
    """„Usuń moje dane”: stare kopie i odłożone pliki znikają od razu, a nowa kopia jest już bez tych danych."""
    # Baza odłożona po nieudanej aktualizacji (desktop/ratunek-aktualizacji.js). Ze `stan` pilnowanie jeszcze trwa.
    aktualizacja = ustawienia().katalog_danych.parent / "aktualizacja"
    if (aktualizacja / "po-nieudanej").is_dir() and not (aktualizacja / "stan").exists():
        shutil.rmtree(aktualizacja)
    if _folder().is_dir():
        shutil.rmtree(_folder())
        zrob(wymus=True)


# --- powrót do kopii ----------------------------------------------------------------------------------------------------
def napraw() -> bool:
    """Przed migracją: uszkodzona baza ustępuje najnowszej dobrej kopii. True, gdy dane wróciły z kopii.

    Bez dobrej kopii nic nie zmienia: start skończy się wtedy zrozumiałym powodem (przyczyna_startu.py)."""
    baza = _baza()
    if baza is None:
        return False
    # Znacznik bez bazy: poprzedni powrót przerwano w połowie.
    if not (_uszkodzona(baza) if baza.is_file() else _znacznik().is_file()):
        return False
    kopia = next((k for k in kopie() if not _uszkodzona(k)), None)
    if kopia is None:
        return False
    teraz = _teraz().strftime(_CZAS)
    wracajaca = baza.with_name(".wracajaca.db")
    try:
        shutil.copy2(kopia, wracajaca)  # z datą kopii: przed migracją nie powstanie druga taka sama
        wracajaca.chmod(0o600)
        _na_dysk(wracajaca)
        _znacznik().write_text(json.dumps({"kopia": _czas(kopia, _KOPIA).isoformat()}), encoding="utf-8")
        _na_dysk(_znacznik())
        odlozona = _folder() / f"uszkodzona-{teraz}"
        odlozona.mkdir(mode=0o700, exist_ok=True)
        for koncowka in ("-wal", "-shm", ""):  # baza na końcu: przerwane w połowie zacznie się od nowa
            p = baza.with_name(baza.name + koncowka)
            if p.exists():
                os.replace(p, odlozona / p.name)
        os.replace(wracajaca, baza)
    finally:
        wracajaca.unlink(missing_ok=True)
    log.error("dane: plik był uszkodzony (odłożony: %s), wróciła kopia %s", odlozona.name, kopia.name)
    return True


def po_przywroceniu() -> None:
    """Po migracji, przed kolejką i zegarem. Znacznik znika na końcu, więc przerwane porządki zaczną się od nowa."""
    z = _znacznik()
    if not z.is_file():
        return
    teraz = _teraz()
    try:
        znacznik = json.loads(z.read_text(encoding="utf-8"))
        kopia = datetime.fromisoformat(znacznik["kopia"])
        wrocilem = {"aktualizacja": COFNIETA, "serwer": NA_NOWYM_SERWERZE}.get(znacznik.get("powod"), WROCILEM)
    except (ValueError, KeyError, TypeError):  # znacznik urwany przy zaniku prądu nie może blokować startu
        kopia, wrocilem = next((_czas(k, _KOPIA) for k in kopie()), None) or teraz, WROCILEM
    nowsze = _z_nowszej_bazy(kopia) if wrocilem is COFNIETA else {}
    zgody, minely, dalej, pliki, pytania, tablice, zlecenia = _zamknij_stare(teraz, nowsze)
    try:
        _pamiec_z_plikow()
    except Exception:  # noqa: BLE001  (pamięć z kopii działa; pliki .md to uzupełnienie)
        log.warning("dane: pamięć nie została uzupełniona z plików .md", exc_info=True)
    _powiedz(wrocilem, kopia, teraz, zgody, minely, dalej, pliki, pytania, tablice, zlecenia)
    z.unlink()


def _z_nowszej_bazy(kopia: datetime) -> dict[int, sqlite3.Row]:
    """Co nowa wersja zdążyła zrobić ze zleceniami, zanim człowiek wrócił do poprzedniej. Jej baza jest cała i leży obok
    (desktop/ratunek-aktualizacji.js). Bez niej o każdym zleceniu mówimy, że coś mogło wyjść."""
    p = ustawienia().katalog_danych.parent / "aktualizacja" / "po-nieudanej" / "openkamil.db"
    try:
        if p.stat().st_mtime < kopia.timestamp():
            return {}  # z wcześniejszego powrotu
        with closing(sqlite3.connect(p, timeout=5)) as b:
            b.row_factory = sqlite3.Row
            b.execute("PRAGMA query_only = 1")
            return {w["id"]: w for w in b.execute("SELECT id, stan, proby, zaczeto, wiadomosc, watek FROM zlecenia")}
    except (OSError, sqlite3.Error):
        return {}


def _zamknij_zlecenia(s: Session, teraz: datetime, nowsze: dict[int, sqlite3.Row]) -> list[tuple[str, str, bool]]:
    """Zamyka zlecenia z kopii i oddaje listę dla człowieka: treść, co z nim i czy to cudza prywatna rozmowa."""
    from openkamil import kolejka, po_tle
    from openkamil.db.modele import ZlecenieWKolejce as Zl

    otwarte = Zl.stan.in_((kolejka.CZEKA, kolejka.PRACUJE, kolejka.ODDAJE, po_tle.W_TLE)) | (
        (Zl.stan == kolejka.PRZERWANE) & Zl.zakonczono.is_(None)
    )
    lista = []
    for w in s.scalars(select(Zl).where(otwarte).order_by(Zl.id)).all():
        n = nowsze.get(w.id)
        if n is not None and (n["wiadomosc"], n["watek"]) != (w.wiadomosc, w.watek):
            n = None
        if w.zrodlo == "rutyna":  # ruszy sama o następnej porze
            w.stan, w.blad, w.zakonczono = kolejka.PRZERWANE, POWOD, teraz
            continue
        if n is not None and n["stan"] in (kolejka.GOTOWE, kolejka.ZATRZYMANE):
            w.stan, w.zakonczono = n["stan"], teraz  # nowa wersja je skończyła, a wynik jest w rozmowie
            continue
        # Powrót po karcie i dalszy ciąg przerwanej pracy (`ciag`) mają za sobą wcześniejsze kroki.
        nietkniete = n is not None and n["stan"] == kolejka.CZEKA and not n["proby"] and n["zaczeto"] is None
        pierwsze = w.zrodlo == "rozmowa" and not json.loads(w.dane).get("ciag")
        co = kolejka.NIC if nietkniete and pierwsze else kolejka.MOGLO
        d = kolejka.zamknij_po_kopii(w, co)
        opis = NIC_NIE_WYSZLO if co == kolejka.NIC else MOGLO_WYJSC
        lista.append((kolejka._skrot(d.get("slowa") or d.get("tekst"), 120), opis, kolejka.cudze_prywatne(w, d)))
    return lista


def _zamknij_stare(
    teraz: datetime, nowsze: dict[int, sqlite3.Row]
) -> tuple[int, list[str], list[str], list[str], list[str], list[str], list[tuple[str, str, bool]]]:
    from openkamil import decyzje, przypomnienia_listy, szkice, tablica, wysylka_pozniej, zbieranie
    from openkamil.db.modele import DecyzjaZgody, Rutyna, Szkic, ZgodaStala
    from openkamil.db.polaczenie import sesja
    from openkamil.rutyny import czytelna_pora, warunki
    from openkamil.zgody import PYTAJ

    minely, dalej, pliki, pytania = [], [], [], []
    with sesja() as s:
        zlecenia = _zamknij_zlecenia(s, teraz, nowsze)
        s.execute(
            update(Szkic)
            .where(Szkic.stan.in_((szkice.CZEKA, szkice.ZATWIERDZONY)))
            .values(stan=szkice.ODRZUCONY, uwaga=POWOD, rozstrzygnieto=teraz)
        )
        # Karty wysłane po zapisaniu kopii nadal wiszą w Slacku z numerem, którego baza już nie zna. Pusty wpis z dalszym
        # numerem pilnuje, żeby kliknięcie starej karty nie zatwierdziło innej, nowej.
        s.add(
            Szkic(
                id=(s.scalar(select(func.max(Szkic.id))) or 0) + ODSTEP_NUMEROW,
                kto="",
                osoba="",
                narzedzie="",
                argumenty="{}",
                tytul="",
                podglad="",
                stan=szkice.ODRZUCONY,
                uwaga=POWOD,
            )
        )
        zgody = s.execute(
            update(ZgodaStala)
            .where(ZgodaStala.cofnieto.is_(None), ZgodaStala.rodzaj != PYTAJ)  # „zawsze pytaj” zostaje
            .values(cofnieto=teraz, cofnal="kopia danych")
        ).rowcount
        s.execute(
            update(DecyzjaZgody)
            .where(DecyzjaZgody.koniec.is_(None), DecyzjaZgody.decyzja == decyzje.NIE_PYTAJ)  # „pytaj” i zakaz zostają
            .values(koniec=teraz, zakonczyl="kopia danych")
        )
        # Zgoda na wysyłanie pliku osobie siedzi w samym zadaniu, a ktoś mógł je usunąć po zapisaniu kopii.
        for r in s.scalars(select(Rutyna).where(Rutyna.aktywna.is_(True))).all():
            if (warunki.z_tekstu(r.warunek) or {}).get("dla"):
                r.aktywna = False
                pliki.append(r.nazwa)
            # baza nie wie, kto coś dostał po kopii
            elif zbieranie.z_rutyny(r) or przypomnienia_listy.z_rutyny(r) or wysylka_pozniej.z_rutyny(r):
                r.aktywna = False
                pytania.append(r.nazwa)
        # SQLite oddaje daty bez strefy, więc porównujemy tak samo.
        naiwna = teraz.replace(tzinfo=None)
        for r in s.scalars(select(Rutyna).where(Rutyna.aktywna.is_(True), Rutyna.nastepna <= naiwna)).all():
            if (pora := czytelna_pora(r)) is None:
                continue  # zostaje jak było: zegar go nie ruszy, a lista mówi o nim człowiekowi
            try:
                nastepna = pora.nastepna(teraz, r.strefa)
            except ValueError:
                r.aktywna, r.nastepna = False, None
                minely.append(r.nazwa)
                continue
            if pora.jednorazowa:
                # Termin dopiero będzie, a minęła tylko chwila zajrzenia (np. czekanie na maila): zegar zajrzy od razu.
                r.nastepna = teraz
                dalej.append(r.nazwa)
            else:
                r.nastepna = nastepna
        tablice = tablica.po_powrocie_do_kopii(s)
    return int(zgody or 0), minely, dalej, pliki, pytania, tablice, zlecenia


def _pamiec_z_plikow() -> None:
    """Pliki .md są nowsze niż kopia bazy: wracają fakty i poprawki z tego czasu, a zapomniane zostają zapomniane."""
    from openkamil import pamiec, pamiec_md
    from openkamil.db.modele import Fakt
    from openkamil.db.polaczenie import sesja

    pliki = pamiec_md.z_folderu(pamiec_md.folder_kopii())
    stan = pamiec_md.stan_kopii()
    if not pliki or not stan.zapisano:
        return
    with sesja() as s:
        ostatnia = s.scalar(select(func.max(Fakt.zmieniono)))
    zapisano = datetime.fromisoformat(stan.zapisano).astimezone(UTC).replace(tzinfo=None)
    if ostatnia is not None and ostatnia.replace(tzinfo=None) > zapisano + timedelta(minutes=5):
        log.warning("dane: pliki .md są starsze niż pamięć w kopii bazy, zostaje pamięć z kopii")
        return
    gs = pamiec_md.wlasciciel()
    w_plikach = {int(n) for t in pliki.values() for n in _WPIS.findall(t)}
    w_bazie = {int(n) for t in pamiec_md.eksport(gs).values() for n in _WPIS.findall(t)}
    # Linia usunięta ręcznie w innym programie nie kasuje pamięci (zasada pamiec_md), więc wtedy nic nie zapominamy.
    if not stan.zmienione:
        for id_ in w_bazie - w_plikach:
            if (g := next((g for g in gs if pamiec.widoczny(g, id_)), None)) is not None:
                pamiec.zmien_fakt(g, id_, "", powod="zapomniane przed powrotem do kopii danych")
    with sesja() as s:
        znane = set(s.scalars(select(Fakt.id).where(Fakt.id.in_(w_plikach))).all())
    # Fakt zapisany po kopii ma w pliku numer, którego baza nie zna: bez numeru wczyta się jako nowy.
    pliki = {k: _WPIS.sub(lambda m: m.group(0) if int(m.group(1)) in znane else "", t) for k, t in pliki.items()}
    wynik = pamiec_md.wczytaj(pliki, gs)
    log.info("dane: pamięć z plików .md: nowe %d, poprawione %d", wynik.dodane, wynik.zmienione)
    pamiec_md.odswiez_kopie(gs, wymus=True)


def _powiedz(
    wrocilem: str,
    kopia: datetime,
    teraz: datetime,
    zgody: int,
    minely: list[str],
    dalej: list[str],
    pliki: list[str],
    pytania: list[str],
    tablice: list[str],
    zlecenia: list[tuple[str, str, bool]],
) -> None:
    from openkamil.rutyny import aplikacja
    from openkamil.rutyny.pora import strefa_komputera, strefa_tz

    kiedy = kopia.astimezone(strefa_tz(strefa_komputera())).strftime("%d.%m.%Y, %H:%M")
    zdania = [wrocilem.format(kiedy=kiedy), NIE_RUSZAM]
    if moje := [f"- „{tekst}”: {co}" for tekst, co, cudze in zlecenia if not cudze]:
        reszta = [f"- i jeszcze {len(moje) - NA_LISCIE}"] if len(moje) > NA_LISCIE else []
        zdania += ["\n".join([ZAMKNIETE, *moje[:NA_LISCIE], *reszta]), JESZCZE_RAZ]
    if len(zlecenia) > len(moje):
        zdania.append(PRYWATNE.format(ile=len(zlecenia) - len(moje)))
    if zgody:
        zdania.append(ZGODY)
    if pliki:
        zdania.append(PLIKI.format(nazwy=", ".join(f"„{n}”" for n in pliki)))
    if pytania:
        zdania.append(PYTANIA.format(nazwy=", ".join(f"„{n}”" for n in pytania)))
    if tablice:
        zdania.append(TABLICE.format(nazwy=", ".join(f"„{n}”" for n in tablice)))
    if minely:
        zdania.append(MINELY.format(nazwy=", ".join(f"„{n}”" for n in minely)))
    if dalej:
        zdania.append(DALEJ.format(nazwy=", ".join(f"„{n}”" for n in dalej)))
    aplikacja._zapisz(None, "\n\n".join(zdania))
