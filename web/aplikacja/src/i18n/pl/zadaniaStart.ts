/*
 * Gotowe zadania na ekranie głównym (app/zadaniaStart.ts ustala kolejność).
 * Każde polecenie działa od razu, bez dopisywania: nic w nim nie trzeba uzupełniać. Klik od razu zleca je Kamilowi.
 */
export const zadaniaStart = {
  naglowek: 'Zacznij od gotowego zadania',
  wToku: 'Kamil teraz pracuje',
  zobacz: 'Zobacz',
  wiecej: 'Więcej gotowych zadań',
  mniej: 'Pokaż mniej',
  zadania: {
    przeglad: { nazwa: 'Przejrzyj moją pocztę', wynik: 'Co nowego i na co trzeba dziś odpisać', polecenie: 'Przejrzyj moją pocztę z ostatniej doby i napisz, co nowego i na co trzeba dziś odpisać.' },
    ominelo: { nazwa: 'Co mnie ominęło?', wynik: 'Kto czeka na Twoją odpowiedź i co ustalono', polecenie: 'Sprawdź, co mnie ominęło w rozmowach zespołu od poprzedniego dnia roboczego. Napisz, kto czeka na moją odpowiedź, co ustalono i co zmieniło się w moich sprawach.' },
    spotkanie: { nazwa: 'Przygotuj mnie do spotkania', wynik: 'Z kim, co ustalono i co jest otwarte', polecenie: 'Przygotuj mnie na najbliższe spotkanie z kalendarza: kiedy i gdzie jest, z kim, co ostatnio ustaliliśmy i co jest otwarte. Krótko, z linkami. Czego nie ma, tego nie zgaduj.' },
    odpowiedzi: { nazwa: 'Przygotuj odpowiedzi na maile', wynik: 'Szkice do sprawdzenia, nic nie wyjdzie bez Ciebie', polecenie: 'Przygotuj szkice odpowiedzi na nieprzeczytane maile od klientów. Niczego nie wysyłaj bez mojej zgody.' },
    faktury: { nazwa: 'Zbierz faktury z poczty', wynik: 'Tabela w Excelu: od kogo, ile i do kiedy', polecenie: 'Znajdź w mojej poczcie faktury z ostatniego miesiąca i zrób z nich tabelę w Excelu: od kogo, na jaką kwotę i do kiedy trzeba zapłacić.' },
    zadania: {
      nazwa: (gdzie: string) => `Moje zadania: ${gdzie}`,
      wynik: 'Co pilne, co po terminie i od czego zacząć',
      polecenie: (gdzie: string) => `Sprawdź w aplikacji ${gdzie} moje zadania na ten tydzień. Napisz, co jest pilne, co po terminie i od czego zacząć.`,
    },
    klienci: {
      nazwa: (gdzie: string) => `Klienci bez kontaktu: ${gdzie}`,
      wynik: 'Do kogo się odezwać i w jakiej sprawie',
      polecenie: (gdzie: string) => `Sprawdź w aplikacji ${gdzie}, z którymi klientami od dwóch tygodni nikt się nie kontaktował. Wypisz, do kogo się odezwać i w jakiej sprawie.`,
    },
    wplaty: {
      nazwa: (gdzie: string) => `Wpłaty: ${gdzie}`,
      wynik: 'Podsumowanie tygodnia w Excelu',
      polecenie: (gdzie: string) => `Podsumuj wpłaty w aplikacji ${gdzie} z ostatnich siedmiu dni i zrób z nich tabelę w Excelu.`,
    },
    przypomnienie: { nazwa: 'Napisz przypomnienie o fakturze', wynik: 'Uprzejmy mail do klienta, gotowy do skopiowania', polecenie: 'Napisz uprzejmego maila do klienta z przypomnieniem o niezapłaconej fakturze. Tylko treść, nic nie wysyłaj.' },
    porownanie: { nazwa: 'Porównaj programy do faktur', wynik: 'Tabela w Excelu z cenami i linkami', polecenie: 'Porównaj pięć popularnych w Polsce programów do wystawiania faktur. Zrób tabelę w Excelu: cena, najważniejsze funkcje i link do cennika.' },
    przepisy: { nazwa: 'Sprawdź zmiany w przepisach', wynik: 'Pięć punktów z linkami do źródeł', polecenie: 'Sprawdź w internecie, co w ostatnim miesiącu zmieniło się w przepisach dla małych firm w Polsce. Streść to w pięciu punktach z linkami do źródeł.' },
    wolne: { nazwa: 'Zrób kalendarz dni wolnych', wynik: 'Excel ze świętami i długimi weekendami', polecenie: 'Zrób w Excelu kalendarz dni wolnych od pracy w Polsce na najbliższe 12 miesięcy. Zaznacz długie weekendy i podpowiedz, kiedy najlepiej wziąć urlop.' },
    przekazanie: { nazwa: 'Przekaż sprawy przed urlopem', wynik: 'Spis otwartych spraw i co komu oddać', polecenie: 'Niedługo mam wolne. Zbierz moje otwarte sprawy i zaproponuj, co przekazać osobie na zastępstwo. Pokaż mi listę i niczego jeszcze nie wysyłaj.' },
    nowaOsoba: { nazwa: 'Przygotuj start dla nowej osoby', wynik: 'Jedna strona: kto, co, gdzie i jak', polecenie: 'Przygotuj jedną stronę na start dla nowej osoby w naszym zespole: kto czym się zajmuje, jak pracujemy, co jest w toku i gdzie leżą pliki. Niczego nie wysyłaj.' },
    lista: { nazwa: 'Załóż listę spraw', wynik: 'Tabela, którą Kamil prowadzi dalej', polecenie: 'Załóż listę „Sprawy” z kolumnami: sprawa, kto się tym zajmuje, do kiedy i czy zrobione. Potem napisz, jak dopisywać do niej kolejne rzeczy.' },
    oferta: { nazwa: 'Zrób wzór oferty', wynik: 'Dokument Word z miejscami do wpisania', polecenie: 'Zrób w Wordzie wzór oferty dla klienta na jedną stronę: opis usługi, zakres prac, cena, termin i warunki płatności. Miejsca do uzupełnienia zaznacz kolorem.' },
    budzet: { nazwa: 'Zrób budżet na najbliższe 12 miesięcy', wynik: 'Excel, który sam liczy wynik', polecenie: 'Zrób w Excelu prosty budżet małej firmy na najbliższe 12 miesięcy: przychody i koszty co miesiąc. Wynik i sumy mają liczyć się same.' },
  },
};
