/** Specjalista wybierany w polu rozmowy: menu „+”, znaczek z imieniem i kto teraz prowadzi rozmowę. */
export const specjalistaPola = {
  pozycja: 'Specjalista',
  pozycjaOpis: 'Zrobi to ktoś od jednej dziedziny, np. Księgowość.',
  wczytuje: 'Wczytuję specjalistów…',
  blad: 'Nie udało się wczytać specjalistów. Otwórz ekran',
  brak: 'Żaden specjalista nie jest jeszcze włączony',
  wlacz: 'Włącz specjalistę',
  wszyscy: 'Wszyscy specjaliści',
  kamil: 'Kamil',
  kamilOpis: 'Bez specjalisty, zwykły Kamil.',
  tytul: 'Kto ma to zrobić',
  prowadzi: (nazwa: string) => `Rozmowę prowadzi ${nazwa}. Kliknij, żeby zmienić.`,
};
