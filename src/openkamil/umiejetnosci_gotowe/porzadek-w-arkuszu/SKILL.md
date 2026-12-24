---
name: porzadek-w-arkuszu
description: "Gdy arkusz Excel albo CSV ma bałagan: duplikaty, spacje, liczby zapisane jako tekst, różne formaty dat."
metadata:
  nazwa: "Porządek w arkuszu"
  nazwa_en: "Clean up a spreadsheet"
  opis_en: "When an Excel or CSV sheet is messy: duplicates, stray spaces, numbers saved as text, mixed date formats."
---

Cel: czysta kopia arkusza i lista zmian. Oryginału nie ruszasz.

1. Sprawdź plik: `python <folder umiejętności>/skrypty/porzadek.py zalaczniki/plik.xlsx`. Skrypt wypisze dla każdego arkusza: wymiary, puste wiersze, powtórzone wiersze, zbędne spacje, liczby i daty zapisane jako tekst.
2. Powiedz krótko, co znalazłeś. Bezpieczne poprawki (spacje, puste wiersze, liczby i jednoznaczne daty) zrób od razu: `python <folder umiejętności>/skrypty/porzadek.py zalaczniki/plik.xlsx --zapisz do_watku/plik-czysty.xlsx`.
3. Powtórzonych wierszy skrypt nie usuwa, tylko je wskazuje. Dwa takie same wiersze mogą być dwiema sprzedażami: zapytaj, zanim je usuniesz (potem dodaj --bez-powtorek).
4. Kodów z zerem na początku, numerów telefonu, NIP i kont nie zamieniaj na liczby. Skrypt ich nie rusza; pilnuj tego też we własnych poprawkach.
5. Dat takich jak 03/04/2026 nie zgaduj. Sprawdź inne wiersze kolumny albo zapytaj.
6. Porównaj sumy kolumn liczbowych przed i po. Różnica musi mieć wyjaśnienie.

Formuły, kolory i szerokości kolumn zostają, bo skrypt pracuje na kopii pliku. W odpowiedzi podaj, co i w ilu komórkach się zmieniło.
