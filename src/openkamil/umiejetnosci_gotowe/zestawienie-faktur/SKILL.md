---
name: zestawienie-faktur
description: "Gdy trzeba przepisać faktury (PDF, zdjęcia, skany) do jednej tabeli dla księgowości albo do kontroli kosztów."
metadata:
  nazwa: "Zestawienie faktur"
  nazwa_en: "Invoice summary"
  opis_en: "When invoices (PDFs, photos, scans) need to go into one table for accounting or to keep track of costs."
---

Cel: arkusz, który księgowość może wziąć bez poprawiania.

1. Przeczytaj każdy plik. Z faktury weź: numer, datę wystawienia, sprzedawcę, NIP sprzedawcy, netto, VAT, brutto, walutę, termin płatności. Przepisuj dokładnie; nieczytelne pole zostaw puste i zapisz to w „uwagi”.
2. Zapisz dane w pliku faktury.json: lista obiektów z polami numer, data, sprzedawca, nip, netto, vat, brutto, waluta, termin, plik, uwagi. Daty RRRR-MM-DD, kwoty jako tekst z kropką, np. "1230.00".
3. Uruchom skrypt: `python <folder umiejętności>/skrypty/zestaw.py faktury.json do_watku/zestawienie-faktur.xlsx`. Skrypt sprawdza netto + VAT = brutto, cyfrę kontrolną NIP, powtórzone faktury i brakujące pola, liczy sumy według waluty i wypisuje problemy.
4. Każdy problem sprawdź jeszcze raz w pliku źródłowym. Błąd przepisania popraw i uruchom skrypt ponownie. Błąd na samej fakturze zostaw i opisz.

W odpowiedzi: ile faktur, sumy według waluty i lista rzeczy do sprawdzenia przez człowieka. Nie zmieniaj kwot, żeby się zgadzały.
