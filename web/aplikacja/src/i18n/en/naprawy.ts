import type { Slownik } from '../pl/index.ts';

export const naprawy: Slownik['naprawy'] = {
  napraw: 'Fix',
  naprawCo: (nazwa) => `Fix: ${nazwa}`,
  sprawdz: 'Check again',
  sprawdzam: 'Checking…',
  dziala: 'It works again.',
  nieSprawdzono: 'I couldn’t check this. Click “Fix” again.',
  przegladarka: 'Kamil’s browser didn’t start, so I can’t open any pages. Tasks in progress will resume after a restart.',
  uruchomPonownie: 'Restart',
};
