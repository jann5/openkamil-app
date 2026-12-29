/* Wyszukiwarka na cały ekran (app/Szukaj.tsx). */
export const szukaj = {
  szukaj: 'Szukaj',
  pole: 'Szukaj zleceń, stałych zadań, plików i ustawień',
  wyniki: 'Wyniki',
  szybkieAkcje: 'Szybkie akcje',
  noweZlecenie: 'Nowe zlecenie',
  /** Słowa, po których wyszukiwarka znajdzie sekcję, choć nie ma ich w nazwie. */
  slowaStron: {
    zlecenia: 'rozmowy zadania wątki czaty historia',
    zaplanowane: 'stałe zadania stałych zadań rutyny rutyna przypomnienia przypomnienie harmonogram automatyzacje automatyczne codziennie co tydzień',
    panele: 'panel pulpit liczby wykresy wykres sprzedaż raport statystyki dane dashboard',
    pliki: 'dokumenty załączniki wyniki biblioteka arkusze pdf',
    wiedza: 'pamięć ustalenia umiejętności firma źródła',
  },
  grupy: {
    strony: 'Przejdź do',
    zlecenia: 'Zlecenia',
    najnowsze: 'Najnowsze zlecenia',
    rutyny: 'Stałe zadania',
    pliki: 'Pliki',
    ustawienia: 'Ustawienia',
    wiedza: 'Wiedza',
  },
  nicNieZnalazlem: (q: string) => `Nic nie znalazłem dla „${q}”.`,
};
