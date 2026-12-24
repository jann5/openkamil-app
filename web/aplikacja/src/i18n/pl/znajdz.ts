/** „Znajdź” w otwartej rozmowie i w podglądzie pliku (app/Znajdz.tsx). */
export const znajdz = {
  etykieta: 'Znajdź w tej rozmowie',
  lupa: (skrot: string) => `Znajdź w tej rozmowie (${skrot})`,
  /** „3 z 12”, a gdy miejsc jest za dużo, żeby je przejść: „3 z ponad 1000”. */
  ktory: (nr: number, ile: number, wiecej = false) => `${nr} z ${wiecej ? 'ponad ' : ''}${ile}`,
  wPliku: 'Znajdź w tym pliku',
  lupaPliku: (skrot: string) => `Znajdź w tym pliku (${skrot})`,
  /** Pod paskiem, gdy w pliku są strony bez tekstu. */
  skan: 'To zdjęcie albo skan, więc nie ma tu tekstu do przeszukania. Kamil umie go przeczytać.',
  czescSkan: (ile: number) => `Stron bez tekstu, czyli zdjęć albo skanów: ${ile}. Tych nie przeszukano, ale Kamil umie je przeczytać.`,
  poczatek: 'To tylko początek pliku. Kamil przeszuka całość.',
  nieUdalo: 'Nie udało się przeszukać tego pliku. Kamil spróbuje inaczej.',
  zapytaj: 'Zapytaj Kamila',
  zdanie: (co: string, plik: string) => `Znajdź w pliku ${plik}: „${co}”`,
  brak: 'Nie ma',
  poprzednie: 'Poprzednie miejsce',
  nastepne: 'Następne miejsce',
};
