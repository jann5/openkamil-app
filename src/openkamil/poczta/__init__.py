"""Poczta Kamila przez API, nie przez klikanie w przeglądarce.

- `konta`: skrzynki właściciela (IMAP/SMTP z hasłem do aplikacji). Hasło leży zaszyfrowane w katalogu danych;
  model go nie widzi, nie ma go w żadnym wyniku narzędzia ani w API.
- `imap`: szukanie, czytanie wiadomości i wątków, załączniki.
- `narzedzia_poczty`: narzędzia dla modelu. Treść maili wraca oznaczona jako dane, nie polecenia.
"""
