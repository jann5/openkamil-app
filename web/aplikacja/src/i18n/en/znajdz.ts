import type { Slownik } from '../pl/index.ts';

export const znajdz: Slownik['znajdz'] = {
  etykieta: 'Find in this chat',
  lupa: (skrot: string) => `Find in this chat (${skrot})`,
  ktory: (nr: number, ile: number, wiecej = false) => `${nr} of ${wiecej ? 'over ' : ''}${ile}`,
  wPliku: 'Find in this file',
  lupaPliku: (skrot: string) => `Find in this file (${skrot})`,
  skan: 'This is a photo or a scan, so there is no text to search. Kamil can read it.',
  czescSkan: (ile: number) => `Pages without text (photos or scans): ${ile}. They were not searched, but Kamil can read them.`,
  poczatek: 'This is only the beginning of the file. Kamil can search all of it.',
  nieUdalo: 'This file could not be searched. Kamil can try another way.',
  zapytaj: 'Ask Kamil',
  zdanie: (co: string, plik: string) => `Find in ${plik}: “${co}”`,
  brak: 'No results',
  poprzednie: 'Previous match',
  nastepne: 'Next match',
};
