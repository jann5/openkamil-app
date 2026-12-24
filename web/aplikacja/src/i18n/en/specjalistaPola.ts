import type { Slownik } from '../pl/index.ts';

export const specjalistaPola: Slownik['specjalistaPola'] = {
  pozycja: 'Specialist',
  pozycjaOpis: 'Have someone from one field do it, e.g. Accounting.',
  wczytuje: 'Loading specialists…',
  blad: 'Couldn’t load the specialists. Open the screen',
  brak: 'No specialist is turned on yet',
  wlacz: 'Turn on a specialist',
  wszyscy: 'All specialists',
  kamil: 'Kamil',
  kamilOpis: 'No specialist, just Kamil.',
  tytul: 'Who should do it',
  prowadzi: (nazwa: string) => `${nazwa} is leading this conversation. Click to change.`,
};
