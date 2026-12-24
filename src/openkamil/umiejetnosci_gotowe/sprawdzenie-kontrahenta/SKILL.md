---
name: sprawdzenie-kontrahenta
description: "Gdy trzeba sprawdzić firmę przed umową albo przelewem: NIP, status VAT, numer konta na białej liście."
metadata:
  nazwa: "Sprawdzenie kontrahenta"
  nazwa_en: "Check a company"
  opis_en: "When you need to check a company in Poland before a contract or a transfer: tax ID (NIP), VAT status, bank account on the official list."
---

Cel: przed przelewem albo umową wiadomo, czy firma istnieje, jest czynnym podatnikiem VAT i czy konto jest jej.

1. Weź NIP i numer konta z faktury albo umowy. Nie masz NIP-u: poszukaj go na stronie firmy.
2. Uruchom: `python <folder umiejętności>/skrypty/sprawdz.py --nip 1234567890 --konto "PL..."` (konto można pominąć). Skrypt sprawdza cyfry kontrolne i pyta wykaz podatników VAT Ministerstwa Finansów (biała lista).
3. Porównaj nazwę i adres z wykazu z tym, co jest na dokumencie.
4. Gdy strona wykazu nie odpowiada, powiedz to i podaj adres do ręcznego sprawdzenia: https://wykazpodatnikowvat.mf.gov.pl/. Nie pisz, że firma jest sprawdzona.

Odpowiedź zacznij od wniosku: „w porządku”, „uwaga” albo „nie płać, najpierw wyjaśnij”. Potem: nazwa, NIP, status VAT, czy konto jest na liście, data sprawdzenia i identyfikator zapytania (to dowód dla księgowości).

Co znaczy wynik:
- konta nie ma na liście: nie zawsze oszustwo, ale przed przelewem zadzwoń do firmy pod numer znany wcześniej, nie ten z maila
- konto inne niż na poprzednich fakturach albo zmiana konta przysłana mailem: zatrzymaj i potwierdź telefonicznie
- status „Zwolniony” albo brak w wykazie: firma nie powinna doliczać VAT na zwykłej fakturze
- przelewy między firmami od 15 000 zł brutto: konto spoza wykazu ma skutki podatkowe, więc zapytaj księgowość
