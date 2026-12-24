import type { Slownik } from '../pl/index.ts';

export const fragment: Slownik['fragment'] = {
  zapytaj: 'Ask about this',
  zdanie: (cytat) => `About this part:\n> ${cytat}\n`,
  zdaniePliku: (cytat, plik) => `About this part of the file:\n> ${plik}: ${cytat}\n`,
};
