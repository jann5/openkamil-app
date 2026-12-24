"""Bazy danych firmy (PostgreSQL z Supabase, MySQL i MariaDB, SQLite) dla Kamila.

- `polaczenia`: bazy podłączone przez człowieka w aplikacji; dane logowania zaszyfrowane, model ich nie widzi.
- `silniki`: odczyt w transakcji tylko do odczytu z limitem czasu i wierszy, próbne policzenie zmian i zapis.
- `narzedzia_baz`: narzędzia baza_lista, baza_schemat, baza_zapytanie i baza_zmien (zapis tylko przez kartę zgody).
"""
