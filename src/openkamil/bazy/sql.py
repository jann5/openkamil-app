"""Rozbiór zapytania SQL na tyle, żeby wiedzieć, co ono robi: odczyt czy zmiana, jaka tabela, czy jest WHERE.

To nie jest parser SQL. Skaner pomija teksty w cudzysłowach, komentarze i bloki $$…$$, więc słowa w treści danych
nie mylą sprawdzania, a średnik w środku (drugie polecenie) zawsze odrzucamy. Ostatnią zaporą jest sama baza:
odczyt idzie w transakcji tylko do odczytu, a zmiana wykonuje się dopiero po kliknięciu „Zatwierdź”.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from openkamil.bazy.polaczenia import BladBazy
from openkamil.jezyk_okna import Dwujezyczny, dwa

MAX_DLUGOSC = 100_000

ODCZYT = {"select", "with", "show", "explain", "describe", "desc", "values", "table", "pragma"}
ZMIANA = {
    "insert",
    "update",
    "delete",
    "merge",
    "replace",
    "with",
    "create",
    "alter",
    "comment",
    "rename",
    "drop",
    "truncate",
}
DML = {"insert", "update", "delete", "merge", "replace"}
OBIEKTY = {"table", "index", "view", "sequence"}  # co wolno tworzyć i zmieniać (bez użytkowników, ról, funkcji, …)
# Tylko te PRAGMA w SQLite (same odczyty budowy tabel).
PRAGMA = {"table_info", "table_xinfo", "index_list", "index_info", "index_xinfo", "foreign_key_list", "table_list"}
# Funkcje i słowa, których nie przepuszczamy nigdzie: pliki serwera, inne połączenia, zarządzanie serwerem.
ZAKAZANE = {
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
    "pg_stat_file",
    "pg_logdir_ls",
    "lo_import",
    "lo_export",
    "lo_get",
    "lo_put",
    "lo_from_bytea",
    "lo_unlink",
    "dblink",
    "dblink_exec",
    "dblink_connect",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_reload_conf",
    "pg_rotate_logfile",
    "pg_switch_wal",
    "pg_promote",
    "set_config",
    "pg_advisory_lock",
    "pg_advisory_xact_lock",
    "pg_execute_server_program",
    "load_file",
    "outfile",
    "dumpfile",
    "sys_exec",
    "sys_eval",
    "get_lock",
    "load_extension",
    "fts3_tokenizer",
}
SCHEMATY_SYSTEMU = {
    "mysql",
    "information_schema",
    "performance_schema",
    "sys",
    "pg_catalog",
    "sqlite_master",
    "sqlite_schema",
}


@dataclass(frozen=True)
class Tok:
    rodzaj: str  # "w" słowo, "q" nazwa w cudzysłowie, "s" tekst, "n" liczba, "p" znak
    tekst: str  # słowo małymi literami, nazwa bez cudzysłowów, znak; dla tekstu pusto


@dataclass(frozen=True)
class Polecenie:
    sql: str  # bez końcowego średnika
    tokeny: tuple[Tok, ...]
    czasownik: str
    odczyt: bool
    rodzaj: str = ""  # dla zmiany: dopisanie | zmiana | usuniecie | budowa | usuniecie_tabeli | wyczyszczenie
    tabela: str = ""
    bez_where: bool = False

    def slowa(self) -> set[str]:
        return {t.tekst for t in self.tokeny if t.rodzaj == "w"}


def _cudzyslow(sql: str, i: int, znak: str, *, ukosnik: bool) -> int:
    """Indeks za zamykającym cudzysłowem (podwojony znak to znak w środku)."""
    n = len(sql)
    j = i + 1
    while j < n:
        c = sql[j]
        if ukosnik and c == "\\":
            j += 2
            continue
        if c == znak:
            if j + 1 < n and sql[j + 1] == znak:
                j += 2
                continue
            return j + 1
        j += 1
    raise BladBazy("Niezamknięty cudzysłów w zapytaniu.")


def skanuj(sql: str, dialekt: str) -> tuple[str, tuple[Tok, ...]]:
    """(zapytanie bez końcowego średnika, tokeny). Odrzuca kilka poleceń naraz i wykonywalne komentarze MySQL."""
    if not isinstance(sql, str) or not sql.strip():
        raise BladBazy("Zapytanie jest puste.")
    if len(sql) > MAX_DLUGOSC:
        raise BladBazy(f"Zapytanie jest za długie (najwyżej {MAX_DLUGOSC} znaków).")
    if "\x00" in sql:
        raise BladBazy("Zapytanie zawiera niedozwolony znak.")
    my, pg = dialekt == "mysql", dialekt == "postgres"
    tokeny: list[Tok] = []
    i, n, koniec = 0, len(sql), None
    while i < n:
        c = sql[i]
        if c.isspace():
            i += 1
            continue
        if koniec is not None:
            # Po średniku wolno już tylko spacje i komentarze.
            if not (sql.startswith("--", i) or sql.startswith("/*", i) or (my and c == "#")):
                raise BladBazy("Jedno polecenie naraz: zapytanie ma kilka poleceń oddzielonych średnikiem.")
        if sql.startswith("--", i) and (not my or i + 2 >= n or sql[i + 2].isspace()):
            j = sql.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if my and c == "#":
            j = sql.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if sql.startswith("/*", i):
            if my and (sql.startswith("/*!", i) or sql.startswith("/*M!", i)):
                raise BladBazy("Komentarze wykonywalne /*! … */ są niedozwolone.")
            glebokosc, j = 1, i + 2
            while j < n and glebokosc:
                if pg and sql.startswith("/*", j):
                    glebokosc, j = glebokosc + 1, j + 2
                elif sql.startswith("*/", j):
                    glebokosc, j = glebokosc - 1, j + 2
                else:
                    j += 1
            if glebokosc:
                raise BladBazy("Niezamknięty komentarz w zapytaniu.")
            i = j
            continue
        if c == ";":
            koniec = i
            i += 1
            continue
        if c == "'":
            e_tekst = pg and tokeny and tokeny[-1].rodzaj == "w" and tokeny[-1].tekst == "e" and sql[i - 1] in "eE"
            if e_tekst:
                tokeny.pop()
            i = _cudzyslow(sql, i, "'", ukosnik=my or bool(e_tekst))
            tokeny.append(Tok("s", ""))
            continue
        if c == '"':
            j = _cudzyslow(sql, i, '"', ukosnik=my)
            tokeny.append(Tok("s", "") if my else Tok("q", sql[i + 1 : j - 1].replace('""', '"')))
            i = j
            continue
        if c == "`" and dialekt != "postgres":
            j = _cudzyslow(sql, i, "`", ukosnik=False)
            tokeny.append(Tok("q", sql[i + 1 : j - 1].replace("``", "`")))
            i = j
            continue
        if c == "[" and dialekt == "sqlite":
            j = sql.find("]", i)
            if j < 0:
                raise BladBazy("Niezamknięty nawias [ w zapytaniu.")
            tokeny.append(Tok("q", sql[i + 1 : j]))
            i = j + 1
            continue
        if c == "$" and pg:
            m = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$", sql[i:])
            if m:
                j = sql.find(m.group(0), i + len(m.group(0)))
                if j < 0:
                    raise BladBazy("Niezamknięty blok $$ w zapytaniu.")
                tokeny.append(Tok("s", ""))
                i = j + len(m.group(0))
                continue
        m = re.match(r"[A-Za-z_À-￿][\w$]*", sql[i:])
        if m:
            tokeny.append(Tok("w", m.group(0).casefold()))
            i += len(m.group(0))
            continue
        m = re.match(r"\d[\w.]*", sql[i:])
        if m:
            tokeny.append(Tok("n", m.group(0)))
            i += len(m.group(0))
            continue
        tokeny.append(Tok("p", c))
        i += 1
    if not tokeny:
        raise BladBazy("Zapytanie jest puste.")
    return (sql[:koniec] if koniec is not None else sql).strip(), tuple(tokeny)


def _nazwa(tokeny: tuple[Tok, ...], i: int) -> str:
    """Nazwa tabeli od pozycji i, z nazwą schematu („public.faktury”)."""
    czesci = []
    while i < len(tokeny) and tokeny[i].rodzaj in ("w", "q"):
        czesci.append(tokeny[i].tekst)
        if i + 2 < len(tokeny) and tokeny[i + 1] == Tok("p", "."):
            i += 2
            continue
        break
    return ".".join(czesci)


def _za(tokeny: tuple[Tok, ...], *slowa: str) -> int | None:
    """Pozycja za pierwszym wystąpieniem ciągu słów (pomija IF [NOT] EXISTS, ONLY, IGNORE, LOW_PRIORITY, …)."""
    dl = len(slowa)
    for i in range(len(tokeny) - dl + 1):
        if all(tokeny[i + k] == Tok("w", s) for k, s in enumerate(slowa)):
            j = i + dl
            while (
                j < len(tokeny)
                and tokeny[j].rodzaj == "w"
                and tokeny[j].tekst
                in {
                    "if",
                    "not",
                    "exists",
                    "only",
                    "ignore",
                    "low_priority",
                    "quick",
                    "delayed",
                    "high_priority",
                    "into",
                    "from",
                    "table",
                    "or",
                    "replace",
                    "temporary",
                    "temp",
                    "unique",
                    "concurrently",
                    "materialized",
                }
            ):
                j += 1
            return j
    return None


def rozbierz(sql: str, dialekt: str) -> Polecenie:
    tekst, tokeny = skanuj(sql, dialekt)
    if tokeny[0].rodzaj != "w":
        raise BladBazy("Zapytanie musi zaczynać się od polecenia SQL, np. SELECT.")
    slowa = {t.tekst for t in tokeny if t.rodzaj == "w"}
    if zakazane := sorted(slowa & ZAKAZANE):
        raise BladBazy(f"Tego Kamil nie wykona w bazie: {', '.join(zakazane)} (pliki serwera albo zarządzanie nim).")
    czasownik = tokeny[0].tekst
    if czasownik == "with":
        dml = slowa & DML
        if not dml:
            return Polecenie(tekst, tokeny, czasownik, True)
        czasownik = next(t.tekst for t in tokeny if t.rodzaj == "w" and t.tekst in DML)
    if czasownik == "explain":
        if slowa & (DML | {"create", "alter", "drop", "truncate"}):
            raise BladBazy("EXPLAIN tylko dla odczytu (SELECT); EXPLAIN zmiany mógłby ją wykonać.")
        return Polecenie(tekst, tokeny, czasownik, True)
    if czasownik == "pragma":
        if dialekt != "sqlite":
            raise BladBazy("PRAGMA działa tylko w SQLite.")
        nazwa = tokeny[1].tekst if len(tokeny) > 1 else ""
        if nazwa not in PRAGMA or any(t == Tok("p", "=") for t in tokeny):
            raise BladBazy(f"Z PRAGMA tylko odczyt budowy tabel: {', '.join(sorted(PRAGMA))}.")
        return Polecenie(tekst, tokeny, czasownik, True)
    if czasownik in ODCZYT:
        return Polecenie(tekst, tokeny, czasownik, True)
    if czasownik not in ZMIANA:
        raise BladBazy(
            f"Polecenia {czasownik.upper()} Kamil nie wykonuje. Odczyt: SELECT, WITH, SHOW, EXPLAIN. "
            "Zmiany: INSERT, UPDATE, DELETE, CREATE/ALTER TABLE, INDEX, VIEW."
        )
    # Zmiana: nie w tabelach systemowych (użytkownicy, uprawnienia serwera).
    for k in range(len(tokeny) - 1):
        if (
            tokeny[k].rodzaj in ("w", "q")
            and tokeny[k].tekst.casefold() in SCHEMATY_SYSTEMU
            and (tokeny[k + 1] == Tok("p", ".") or tokeny[k].tekst.casefold().startswith("sqlite_"))
        ):
            raise BladBazy("Zmian w tabelach systemowych bazy Kamil nie robi.")
    if czasownik in ("create", "alter", "drop"):
        j = 1
        while (
            j < len(tokeny)
            and tokeny[j].rodzaj == "w"
            and tokeny[j].tekst
            in {
                "or",
                "replace",
                "temporary",
                "temp",
                "unique",
                "materialized",
                "global",
                "local",
                "unlogged",
                "if",
                "exists",
                "not",
            }
        ):
            j += 1
        obiekt = tokeny[j].tekst if j < len(tokeny) and tokeny[j].rodzaj == "w" else ""
        if obiekt not in OBIEKTY:
            raise BladBazy(
                f"{czasownik.upper()} tylko dla tabel, indeksów, widoków i sekwencji; użytkowników, uprawnień, "
                "funkcji i całych baz Kamil nie zmienia."
            )
        rodzaj = {"create": "budowa", "alter": "budowa", "drop": "usuniecie_tabeli"}[czasownik]
        if czasownik == "alter" and "drop" in slowa:
            rodzaj = "usuniecie_kolumny"
        if czasownik == "drop" and obiekt != "table":
            rodzaj = "budowa_usun"
        return Polecenie(tekst, tokeny, czasownik, False, rodzaj, _nazwa(tokeny, (_za(tokeny, obiekt) or j + 1)))
    if czasownik == "comment":
        return Polecenie(tekst, tokeny, czasownik, False, "budowa", _nazwa(tokeny, _za(tokeny, "on", "table") or 3))
    if czasownik == "rename":
        return Polecenie(tekst, tokeny, czasownik, False, "budowa", _nazwa(tokeny, _za(tokeny, "rename") or 2))
    if czasownik == "truncate":
        return Polecenie(tekst, tokeny, czasownik, False, "wyczyszczenie", _nazwa(tokeny, _za(tokeny, "truncate") or 1))
    if czasownik in ("insert", "replace"):
        return Polecenie(tekst, tokeny, czasownik, False, "dopisanie", _nazwa(tokeny, _za(tokeny, czasownik) or 2))
    if czasownik == "merge":
        return Polecenie(tekst, tokeny, czasownik, False, "zmiana", _nazwa(tokeny, _za(tokeny, "merge") or 2))
    # WHERE liczy się tylko za samym UPDATE/DELETE (nie w części WITH przed nim).
    poz = _za(tokeny, czasownik) or 1
    bez_where = Tok("w", "where") not in tokeny[poz:]
    rodzaj = "zmiana" if czasownik == "update" else "usuniecie"
    return Polecenie(tekst, tokeny, czasownik, False, rodzaj, _nazwa(tokeny, poz), bez_where)


def niszczy_tabele(pol: Polecenie) -> bool:
    """DROP TABLE, TRUNCATE, usunięcie kolumny i DELETE bez WHERE: domyślnie zablokowane."""
    return pol.rodzaj in ("usuniecie_tabeli", "wyczyszczenie", "usuniecie_kolumny") or (
        pol.rodzaj == "usuniecie" and pol.bez_where
    )


def opis(pol: Polecenie) -> str:
    """Co zrobi zmiana, prostymi słowami."""
    return _opis(pol, f"„{pol.tabela}”" if pol.tabela else "")


def opis_na_karte(pol: Polecenie) -> Dwujezyczny:
    """To samo zdanie w obu językach, a nazwa tabeli dosłownie."""
    if pol.rodzaj == "budowa":
        co = Dwujezyczny(f"{pol.czasownik.upper()} „{pol.tabela}”" if pol.tabela else f"{pol.czasownik.upper()} ")
        co.en = co.replace("„", "“")
        return dwa("Zmieni budowę bazy ({})", co)
    return dwa(_opis(pol, "„{}”"), pol.tabela) if pol.tabela else dwa(_opis(pol, ""))


def _opis(pol: Polecenie, t: str) -> str:
    return (
        {
            "dopisanie": f"Dopisze wiersze do tabeli {t}",
            "zmiana": f"Zmieni wiersze w tabeli {t}" + (" (wszystkie, bez warunku WHERE)" if pol.bez_where else ""),
            "usuniecie": f"Usunie wiersze z tabeli {t}" + (" (wszystkie, bez warunku WHERE)" if pol.bez_where else ""),
            "budowa": f"Zmieni budowę bazy ({pol.czasownik.upper()} {t})",
            "budowa_usun": f"Usunie element budowy bazy ({t})",
            "usuniecie_kolumny": f"Usunie kolumnę albo ograniczenie w tabeli {t} razem z danymi",
            "usuniecie_tabeli": f"Usunie całą tabelę {t} razem ze wszystkimi danymi",
            "wyczyszczenie": f"Usunie wszystkie wiersze z tabeli {t}",
        }.get(pol.rodzaj, "Zmieni dane w bazie")
        .replace("  ", " ")
        .strip()
    )
