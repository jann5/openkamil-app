"""Połączenia z bazami: odczyt tylko do odczytu, próbne policzenie zmiany i jej wykonanie.

- Każde wywołanie to nowe połączenie i jedna transakcja; na końcu zawsze ROLLBACK, chyba że to zatwierdzona zmiana.
- Odczyt: transakcja READ ONLY, limit czasu (LIMIT_S) i wierszy; wiersze czytamy porcjami z kursora po stronie serwera.
- Próba zmiany: wykonanie w transakcji, policzenie wierszy i ROLLBACK. Tam, gdzie baza nie umie cofnąć zmiany
  (DDL w MySQL, tabele bez transakcji), próby nie robimy, a karta mówi, że liczby nie da się podać.
- Komunikaty błędów nie zawierają adresu, użytkownika ani hasła.
"""

from __future__ import annotations

import contextlib
import logging
import math
import sqlite3
import ssl as ssl_
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as czas
from decimal import Decimal
from pathlib import Path
from typing import Any

from openkamil import czego_brakuje
from openkamil.bazy.polaczenia import BladBazy, Polaczenie, sprawdz_adres
from openkamil.bazy.sql import Polecenie
from openkamil.jezyk_okna import dwa
from openkamil.zdania_serwera import tu

log = logging.getLogger(__name__)

LIMIT_S = 30  # najdłuższe zapytanie
LIMIT_BLOKADY_S = 10  # najdłuższe czekanie na blokadę wiersza albo tabeli
POLACZENIE_S = 10
MAX_WIERSZY = 1000  # odczyt do rozmowy
MAX_W_PLIKU = 100_000  # odczyt do pliku XLSX/CSV
MAX_TEKST = 2000  # dłuższe teksty w komórkach skracamy (w rozmowie)


@dataclass
class Wynik:
    kolumny: list[str]
    wiersze: list[list[Any]]
    ucieto: bool  # było więcej wierszy niż limit


# --- wartości ---------------------------------------------------------------------------------------------------------
def wartosc(v: Any, *, skracaj: bool = True) -> Any:
    """Wartość z bazy w postaci, którą da się pokazać w JSON i zapisać w arkuszu."""
    if v is None or isinstance(v, bool | int | str):
        if isinstance(v, str) and skracaj and len(v) > MAX_TEKST:
            return v[:MAX_TEKST] + f"… (+{len(v) - MAX_TEKST} znaków)"
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else str(v)
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, datetime | date | czas):
        return v.isoformat()
    if isinstance(v, timedelta):
        return str(v)
    if isinstance(v, bytes | bytearray | memoryview):
        return f"<{len(bytes(v))} bajtów>"
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, list | tuple):
        return [wartosc(x, skracaj=skracaj) for x in v]
    if isinstance(v, dict):
        return {str(k): wartosc(x, skracaj=skracaj) for k, x in v.items()}
    return wartosc(str(v), skracaj=skracaj)


# --- błędy ------------------------------------------------------------------------------------------------------------
def _wymaz(tekst: str, pol: Polaczenie) -> str:
    t = " ".join(str(tekst or "").split())[:400]
    for s in sorted(pol.dane.tajne(), key=len, reverse=True):
        t = t.replace(s, "…")
    return t


def _blad_polaczenia(e: Exception, pol: Polaczenie) -> BladBazy:
    t = str(e).casefold()
    if any(x in t for x in ("password", "access denied", "authentication", "28p01", "28000", "no pg_hba", "1045")):
        powod = tu("serwer odrzucił użytkownika albo hasło (albo ten użytkownik nie ma dostępu z tego komputera)")
    elif any(x in t for x in ("timeout", "timed out", "time out")):
        powod = "serwer nie odpowiada (sprawdź adres, port i zaporę)"
    elif any(x in t for x in ("ssl", "tls", "certificate")):
        powod = "problem z szyfrowaniem połączenia (SSL); sprawdź ustawienie szyfrowania"
    elif "does not exist" in t or "unknown database" in t or "1049" in t:
        powod = "na serwerze nie ma bazy o tej nazwie"
    elif any(x in t for x in ("refused", "could not connect", "can't connect", "no route", "unreachable")):
        powod = "serwer nie przyjmuje połączeń pod tym adresem i portem"
    elif any(x in t for x in ("name or service", "nodename", "could not translate", "getaddrinfo")):
        powod = "nie znaleziono serwera pod tym adresem"
    else:
        powod = "nieznany błąd połączenia"
    log.info("baza %s: nie połączono (%s)", pol.id, type(e).__name__)
    zdanie = dwa("Nie można połączyć się z bazą „{}”: {}.", pol.nazwa, dwa(powod))
    return BladBazy(zdanie, brak=czego_brakuje.bazy(zdanie))


def _blad_zapytania(e: Exception, pol: Polaczenie) -> BladBazy:
    t = str(e)
    if any(
        x in t.casefold()
        for x in (
            "statement timeout",
            "max_statement_time",
            "maximum statement execution time",
            "interrupted",
            "3024",
            "1969",
            "canceling statement",
        )
    ):
        return BladBazy(
            f"Zapytanie trwało dłużej niż {LIMIT_S} s i zostało przerwane. Zawęź je (WHERE, LIMIT, mniej kolumn)."
        )
    if "lock" in t.casefold() and "timeout" in t.casefold():
        return BladBazy("Tabela jest zajęta przez inną operację (blokada). Spróbuj za chwilę.")
    if "read-only" in t.casefold() or "read only" in t.casefold() or "readonly" in t.casefold():
        return BladBazy("To zapytanie zmienia dane, a odczyt jest tylko do odczytu. Zmiany przygotuj przez baza_zmien.")
    # pymysql: (kod, "tekst"); psycopg i sqlite: tekst. Bez adresu, użytkownika i hasła.
    if getattr(e, "args", None) and len(e.args) == 2 and isinstance(e.args[0], int):
        t = str(e.args[1])
    return BladBazy(
        f"Baza „{pol.nazwa}” odrzuciła zapytanie: {_wymaz(t.splitlines()[0] if t else type(e).__name__, pol)}"
    )


# --- sesje ------------------------------------------------------------------------------------------------------------
class Sesja:
    """Jedna transakcja na jednym połączeniu."""

    typ = ""
    mariadb = False

    def wykonaj(self, sql: str, parametry: tuple = ()) -> int:
        raise NotImplementedError

    def pobierz(self, sql: str, parametry: tuple = (), *, limit: int, strumien: bool = False) -> Wynik:
        raise NotImplementedError

    def zatwierdz(self) -> None:
        raise NotImplementedError


class _SesjaPg(Sesja):
    typ = "postgres"

    def __init__(self, conn: Any):
        self.conn = conn

    def wykonaj(self, sql: str, parametry: tuple = ()) -> int:
        with self.conn.cursor() as cur:
            cur.execute(sql, parametry or None)
            return cur.rowcount

    def pobierz(self, sql: str, parametry: tuple = (), *, limit: int, strumien: bool = False) -> Wynik:
        cur = self.conn.cursor(name=f"ok_{uuid.uuid4().hex[:8]}") if strumien else self.conn.cursor()
        with cur:
            cur.execute(sql, parametry or None)
            if cur.description is None:
                return Wynik([], [], False)
            wiersze = cur.fetchmany(limit + 1)
            kolumny = [d.name for d in cur.description]
        return Wynik(kolumny, [list(w) for w in wiersze[:limit]], len(wiersze) > limit)

    def zatwierdz(self) -> None:
        self.conn.commit()


class _SesjaMy(Sesja):
    typ = "mysql"

    def __init__(self, conn: Any, mariadb: bool):
        self.conn = conn
        self.mariadb = mariadb

    def wykonaj(self, sql: str, parametry: tuple = ()) -> int:
        with self.conn.cursor() as cur:
            cur.execute(sql, parametry or None)
            return cur.rowcount

    def pobierz(self, sql: str, parametry: tuple = (), *, limit: int, strumien: bool = False) -> Wynik:
        import pymysql.cursors

        cur = self.conn.cursor(pymysql.cursors.SSCursor if strumien else None)
        cur.execute(sql, parametry or None)
        if cur.description is None:
            return Wynik([], [], False)
        kolumny = [d[0] for d in cur.description]
        wiersze = cur.fetchmany(limit + 1)
        # Kursora strumieniowego nie domykamy (to doczytałoby resztę wyniku); połączenie i tak zamykamy zaraz potem.
        return Wynik(kolumny, [list(w) for w in wiersze[:limit]], len(wiersze) > limit)

    def zatwierdz(self) -> None:
        self.conn.commit()


class _SesjaLite(Sesja):
    typ = "sqlite"

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def wykonaj(self, sql: str, parametry: tuple = ()) -> int:
        przed = self.conn.total_changes
        cur = self.conn.execute(sql, parametry)
        cur.close()
        return self.conn.total_changes - przed if cur.rowcount < 0 else cur.rowcount

    def pobierz(self, sql: str, parametry: tuple = (), *, limit: int, strumien: bool = False) -> Wynik:
        cur = self.conn.execute(sql, parametry)
        if cur.description is None:
            return Wynik([], [], False)
        wiersze = cur.fetchmany(limit + 1)
        kolumny = [d[0] for d in cur.description]
        cur.close()
        return Wynik(kolumny, [list(w) for w in wiersze[:limit]], len(wiersze) > limit)

    def zatwierdz(self) -> None:
        self.conn.execute("COMMIT")


def _kontekst_ssl(tryb: str) -> ssl_.SSLContext | None:
    if tryb == "disable":
        return None
    ctx = ssl_.create_default_context()
    if tryb in ("", "prefer", "require"):
        ctx.check_hostname = False
        ctx.verify_mode = ssl_.CERT_NONE
    elif tryb == "verify-ca":
        ctx.check_hostname = False
    return ctx


@contextlib.contextmanager
def sesja(pol: Polaczenie, *, zapis: bool) -> Iterator[Sesja]:
    """Połączenie w jednej transakcji z limitami. Bez `zapis`: transakcja tylko do odczytu. Wyjście bez
    `zatwierdz()` zawsze cofa zmiany. Błędy wychodzą jako BladBazy bez danych logowania."""
    d = pol.dane
    if pol.typ == "postgres":
        import psycopg

        try:
            ip = sprawdz_adres(d.host, d.port or 5432)
            conn = psycopg.connect(
                host=d.host,
                hostaddr=ip,
                port=d.port or 5432,
                dbname=d.baza or None,
                user=d.uzytkownik,
                password=d.haslo or None,
                sslmode=d.ssl or "prefer",
                connect_timeout=POLACZENIE_S,
                application_name="OpenKamil",
                prepare_threshold=None,  # pooler Supabase (PgBouncer) nie zna przygotowanych zapytań
                autocommit=False,
            )
        except BladBazy:
            raise
        except Exception as e:
            raise _blad_polaczenia(e, pol) from None
        try:
            conn.read_only = not zapis  # psycopg zacznie transakcję od BEGIN READ ONLY
            with conn.cursor() as cur:
                cur.execute(f"SET LOCAL statement_timeout = {LIMIT_S * 1000}")
                cur.execute(f"SET LOCAL lock_timeout = {LIMIT_BLOKADY_S * 1000}")
                cur.execute("SET LOCAL idle_in_transaction_session_timeout = 120000")
            yield _SesjaPg(conn)
        except BladBazy:
            raise
        except psycopg.Error as e:
            raise _blad_zapytania(e, pol) from None
        finally:
            with contextlib.suppress(Exception):
                conn.rollback()
            with contextlib.suppress(Exception):
                conn.close()
        return

    if pol.typ == "mysql":
        import pymysql

        try:
            ip = sprawdz_adres(d.host, d.port or 3306)
            conn = pymysql.connect(
                # Przy pełnej weryfikacji certyfikatu łączymy się po nazwie (sprawdzanej w certyfikacie), inaczej po IP.
                host=d.host if d.ssl == "verify-full" else ip,
                port=d.port or 3306,
                user=d.uzytkownik,
                password=d.haslo,
                database=d.baza or None,
                connect_timeout=POLACZENIE_S,
                read_timeout=LIMIT_S + 5,
                write_timeout=LIMIT_S + 5,
                charset="utf8mb4",
                autocommit=False,
                local_infile=False,
                ssl=_kontekst_ssl(d.ssl),
                program_name="OpenKamil",
            )
        except BladBazy:
            raise
        except Exception as e:
            raise _blad_polaczenia(e, pol) from None
        try:
            mariadb = "mariadb" in (conn.get_server_info() or "").casefold()
            with conn.cursor() as cur:
                if mariadb:
                    cur.execute(f"SET SESSION max_statement_time = {LIMIT_S}")
                else:
                    cur.execute(f"SET SESSION MAX_EXECUTION_TIME = {LIMIT_S * 1000}")
                cur.execute(f"SET SESSION innodb_lock_wait_timeout = {LIMIT_BLOKADY_S}")
                cur.execute(f"SET SESSION lock_wait_timeout = {LIMIT_BLOKADY_S}")
                cur.execute("START TRANSACTION" if zapis else "START TRANSACTION READ ONLY")
            yield _SesjaMy(conn, mariadb)
        except BladBazy:
            raise
        except pymysql.Error as e:
            raise _blad_zapytania(e, pol) from None
        finally:
            with contextlib.suppress(Exception):
                conn.rollback()
            with contextlib.suppress(Exception):
                conn.close()
        return

    if pol.typ == "sqlite":
        p = Path(d.plik)
        if not p.is_file():
            raise BladBazy(
                f"Nie ma już pliku bazy „{pol.nazwa}”. Wskaż go ponownie w aplikacji.",
                brak=czego_brakuje.bazy(dwa("Nie ma już pliku bazy „{}”.", pol.nazwa)),
            )
        try:
            conn = sqlite3.connect(
                f"{p.as_uri()}?mode={'rw' if zapis else 'ro'}",
                uri=True,
                timeout=LIMIT_BLOKADY_S,
                isolation_level=None,
                check_same_thread=False,
            )
        except sqlite3.Error as e:
            raise _blad_polaczenia(e, pol) from None
        koniec = time.monotonic() + LIMIT_S
        conn.set_progress_handler(lambda: int(time.monotonic() > koniec), 10_000)
        try:
            conn.execute("PRAGMA trusted_schema = OFF")
            if not zapis:
                conn.execute("PRAGMA query_only = ON")
            conn.execute("BEGIN IMMEDIATE" if zapis else "BEGIN")
            yield _SesjaLite(conn)
        except BladBazy:
            raise
        except sqlite3.OperationalError as e:
            if "interrupted" in str(e):
                raise BladBazy(f"Zapytanie trwało dłużej niż {LIMIT_S} s i zostało przerwane. Zawęź je.") from None
            raise _blad_zapytania(e, pol) from None
        except sqlite3.Error as e:
            raise _blad_zapytania(e, pol) from None
        finally:
            with contextlib.suppress(Exception):
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
            conn.close()
        return

    raise BladBazy("Nieznany rodzaj bazy.")


# --- odczyt -----------------------------------------------------------------------------------------------------------
STRUMIEN = {"select", "with", "values", "table"}


def odczytaj(pol: Polaczenie, polecenie: Polecenie, *, limit: int | None = None) -> Wynik:
    if not polecenie.odczyt:
        raise BladBazy("To zapytanie zmienia dane. Zmianę przygotuj przez baza_zmien (karta do zatwierdzenia).")
    with sesja(pol, zapis=False) as s:
        strumien = polecenie.czasownik in STRUMIEN and pol.typ != "sqlite"
        return s.pobierz(polecenie.sql, limit=limit or MAX_WIERSZY, strumien=strumien)


# --- zmiana -----------------------------------------------------------------------------------------------------------
DDL = {"create", "alter", "drop", "truncate", "rename", "comment"}


def _bez_transakcji_mysql(s: Sesja) -> str | None:
    """Powód, dla którego w MySQL nie da się bezpiecznie zrobić próby (tabele bez transakcji), albo None."""
    w = s.pobierz(
        "SELECT COUNT(*) FROM information_schema.tables WHERE table_type = 'BASE TABLE' AND "
        "COALESCE(engine, '') NOT IN ('InnoDB') AND table_schema NOT IN "
        "('mysql', 'information_schema', 'performance_schema', 'sys')",
        limit=1,
    )
    if w.wiersze and int(w.wiersze[0][0] or 0) > 0:
        return "w bazie są tabele bez transakcji (np. MyISAM), których zmian nie da się cofnąć"
    return None


@dataclass
class Proba:
    wiersze: int | None  # None: liczby nie da się podać
    uwaga: str = ""


def sprobuj(pol: Polaczenie, polecenie: Polecenie) -> Proba:
    """Próbne wykonanie zmiany i ROLLBACK: ile wierszy zmieni (i czy baza w ogóle ją przyjmie)."""
    if pol.typ == "mysql" and polecenie.czasownik in DDL:
        return Proba(None, "W MySQL zmiana budowy tabeli zapisuje się od razu, więc nie da się jej sprawdzić próbnie.")
    with sesja(pol, zapis=True) as s:
        if pol.typ == "mysql" and (powod := _bez_transakcji_mysql(s)):
            return Proba(None, f"Nie policzono próbnie: {powod}.")
        n = s.wykonaj(polecenie.sql)
        # bez zatwierdz(): wyjście z sesji cofa zmianę
    if polecenie.czasownik in DDL:
        return Proba(None, "Baza przyjęła zmianę budowy w próbie (cofniętej).")
    return Proba(max(n, 0))


def wykonaj(pol: Polaczenie, polecenie: Polecenie, oczekiwane: int | None) -> int:
    """Wykonanie po zgodzie. Gdy liczba wierszy różni się od podglądu, nic nie zostaje zapisane."""
    with sesja(pol, zapis=True) as s:
        n = s.wykonaj(polecenie.sql)
        if oczekiwane is not None and polecenie.czasownik not in DDL and n != oczekiwane:
            raise BladBazy(
                f"Dane zmieniły się od podglądu: teraz zmiana objęłaby {n} wierszy zamiast {oczekiwane}. "
                "Nic nie zostało zapisane; przygotuj zmianę od nowa."
            )
        s.zatwierdz()
    return max(n, 0)


# --- budowa bazy ------------------------------------------------------------------------------------------------------
def _cytuj(typ: str, nazwa: str) -> str:
    if typ == "mysql":
        return "`" + nazwa.replace("`", "``") + "`"
    return '"' + nazwa.replace('"', '""') + '"'


def tabele(pol: Polaczenie) -> Wynik:
    with sesja(pol, zapis=False) as s:
        if pol.typ == "postgres":
            return s.pobierz(
                "SELECT n.nspname AS schemat, c.relname AS tabela, "
                "CASE c.relkind WHEN 'v' THEN 'widok' WHEN 'm' THEN 'widok' WHEN 'f' THEN 'obca' ELSE 'tabela' END "
                "AS rodzaj, GREATEST(c.reltuples, 0)::bigint AS wierszy_okolo, obj_description(c.oid, 'pg_class') "
                "AS opis FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind IN ('r', 'p', 'v', 'm', 'f') AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
                "AND n.nspname NOT LIKE 'pg_toast%%' AND n.nspname NOT LIKE 'pg_temp%%' "
                "AND has_table_privilege(c.oid, 'SELECT') ORDER BY 1, 2",
                limit=500,
            )
        if pol.typ == "mysql":
            return s.pobierz(
                "SELECT table_name AS tabela, IF(table_type = 'VIEW', 'widok', 'tabela') AS rodzaj, "
                "table_rows AS wierszy_okolo, table_comment AS opis FROM information_schema.tables "
                "WHERE table_schema = DATABASE() ORDER BY 1",
                limit=500,
            )
        return s.pobierz(
            "SELECT name AS tabela, CASE type WHEN 'view' THEN 'widok' ELSE 'tabela' END AS rodzaj FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' ORDER BY 1",
            limit=500,
        )


@dataclass
class Tabela:
    nazwa: str
    kolumny: Wynik
    klucze: Wynik
    przyklad: Wynik


def tabela(pol: Polaczenie, nazwa: str) -> Tabela:
    nazwa = " ".join(str(nazwa or "").split())
    if not nazwa or len(nazwa) > 200:
        raise BladBazy("Podaj nazwę tabeli z baza_schemat.")
    with sesja(pol, zapis=False) as s:
        if pol.typ == "postgres":
            schemat, _, t = nazwa.rpartition(".")
            w = s.pobierz(
                "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relname = %s AND (%s = '' OR n.nspname = %s) AND c.relkind IN ('r', 'p', 'v', 'm', 'f') "
                "AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
                "ORDER BY (n.nspname = ANY(current_schemas(false))) DESC, 1 LIMIT 1",
                (t, schemat, schemat),
                limit=1,
            )
            if not w.wiersze:
                raise BladBazy(f"Nie ma tabeli „{nazwa}”. Listę tabel daje baza_schemat bez nazwy tabeli.")
            schemat, t = w.wiersze[0]
            pelna = f"{_cytuj('postgres', schemat)}.{_cytuj('postgres', t)}"
            kolumny = s.pobierz(
                "SELECT a.attname AS kolumna, format_type(a.atttypid, a.atttypmod) AS typ, NOT a.attnotnull AS "
                "moze_byc_pusta, pg_get_expr(d.adbin, d.adrelid) AS domyslnie, col_description(a.attrelid, a.attnum) "
                "AS opis FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
                "WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum",
                (pelna,),
                limit=500,
            )
            klucze = s.pobierz(
                "SELECT conname AS nazwa, CASE contype WHEN 'p' THEN 'klucz główny' WHEN 'f' THEN 'klucz obcy' "
                "WHEN 'u' THEN 'unikalne' WHEN 'c' THEN 'warunek' ELSE contype::text END AS rodzaj, "
                "pg_get_constraintdef(oid) AS definicja FROM pg_constraint WHERE conrelid = %s::regclass ORDER BY 2, 1",
                (pelna,),
                limit=200,
            )
            nazwa = f"{schemat}.{t}"
        elif pol.typ == "mysql":
            w = s.pobierz(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = %s",
                (nazwa,),
                limit=1,
            )
            if not w.wiersze:
                raise BladBazy(f"Nie ma tabeli „{nazwa}”. Listę tabel daje baza_schemat bez nazwy tabeli.")
            nazwa = w.wiersze[0][0]
            pelna = _cytuj("mysql", nazwa)
            kolumny = s.pobierz(
                "SELECT column_name AS kolumna, column_type AS typ, is_nullable = 'YES' AS moze_byc_pusta, "
                "column_default AS domyslnie, column_key AS klucz, column_comment AS opis "
                "FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = %s "
                "ORDER BY ordinal_position",
                (nazwa,),
                limit=500,
            )
            klucze = s.pobierz(
                "SELECT constraint_name AS nazwa, column_name AS kolumna, referenced_table_name AS tabela_docelowa, "
                "referenced_column_name AS kolumna_docelowa FROM information_schema.key_column_usage "
                "WHERE table_schema = DATABASE() AND table_name = %s ORDER BY 1, ordinal_position",
                (nazwa,),
                limit=200,
            )
        else:
            w = s.pobierz(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?", (nazwa,), limit=1
            )
            if not w.wiersze:
                raise BladBazy(f"Nie ma tabeli „{nazwa}”. Listę tabel daje baza_schemat bez nazwy tabeli.")
            pelna = _cytuj("sqlite", nazwa)
            kolumny = s.pobierz(
                'SELECT name AS kolumna, type AS typ, NOT "notnull" AS moze_byc_pusta, dflt_value AS domyslnie, '
                "pk AS klucz_glowny FROM pragma_table_info(?)",
                (nazwa,),
                limit=500,
            )
            klucze = s.pobierz(
                'SELECT "from" AS kolumna, "table" AS tabela_docelowa, "to" AS kolumna_docelowa '
                "FROM pragma_foreign_key_list(?)",
                (nazwa,),
                limit=200,
            )
        przyklad = s.pobierz(f"SELECT * FROM {pelna} LIMIT 3", limit=3)  # noqa: S608 (nazwa sprawdzona i w cudzysłowie)
    return Tabela(nazwa, kolumny, klucze, przyklad)


# --- sprawdzenie połączenia (okno aplikacji) --------------------------------------------------------------------------
def sprawdz(pol: Polaczenie) -> dict:
    """Połącz się i sprawdź, czy użytkownik może więcej niż czytać (wtedy podpowiadamy osobnego, tylko do odczytu)."""
    with sesja(pol, zapis=False) as s:
        if pol.typ == "postgres":
            w = s.pobierz(
                "SELECT version(), current_user, (SELECT rolsuper FROM pg_roles WHERE rolname = current_user), "
                "EXISTS (SELECT 1 FROM information_schema.table_privileges WHERE grantee = current_user AND "
                "privilege_type IN ('INSERT', 'UPDATE', 'DELETE', 'TRUNCATE')) OR (SELECT rolsuper OR rolcreaterole "
                "FROM pg_roles WHERE rolname = current_user)",
                limit=1,
            ).wiersze[0]
            # „PostgreSQL 16.4 (Debian …) on aarch64…, compiled by …” → „PostgreSQL 16.4”
            wersja = " ".join(str(w[0]).split()[:2])
            admin, zapis = bool(w[2]), bool(w[3])
        elif pol.typ == "mysql":
            wersja = s.pobierz("SELECT VERSION()", limit=1).wiersze[0][0]
            granty = " ".join(str(r[0]) for r in s.pobierz("SHOW GRANTS", limit=200).wiersze).upper()
            admin = "ALL PRIVILEGES ON *.*" in granty or "SUPER" in granty
            zapis = admin or any(x in granty for x in ("INSERT", "UPDATE", "DELETE", "DROP", "ALL PRIVILEGES"))
            wersja = ("MariaDB " if s.mariadb else "MySQL ") + str(wersja).split("-")[0]
        else:
            wersja = "SQLite " + s.pobierz("SELECT sqlite_version()", limit=1).wiersze[0][0]
            admin, zapis = False, True
        liczba = len(tabele_w_sesji(s, pol))
    return {"wersja": str(wersja), "tabel": liczba, "administrator": admin, "moze_zmieniac": zapis}


def tabele_w_sesji(s: Sesja, pol: Polaczenie) -> list:
    if pol.typ == "postgres":
        q = (
            "SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind IN ('r', 'p', 'v', "
            "'m') AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%%'"
        )
    elif pol.typ == "mysql":
        q = "SELECT 1 FROM information_schema.tables WHERE table_schema = DATABASE()"
    else:
        q = "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'"
    return s.pobierz(q, limit=10_000).wiersze
