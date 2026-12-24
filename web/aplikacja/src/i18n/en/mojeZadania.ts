import type { Slownik } from '../pl/index.ts';

export const mojeZadania: Slownik['mojeZadania'] = {
  tytul: 'Save as a ready-made task',
  opis: 'Next time it takes one click on the home screen.',
  nazwa: 'Name',
  tresc: 'What Kamil should do',
  trescOpis: 'Remove anything that was only for today, like a date or a name. You can add it when you send the task.',
  kto: 'Who can use it',
  nieZapisano: 'Couldn’t save it. Try again.',
  nazwaKamila: 'Kamil already has a skill with this name. Enter a different one.',
  zajeta: (nazwa) => `You already have “${nazwa}”. Replace it? You can restore the previous version in Knowledge.`,
  zastap: 'Replace',
  naglowek: 'Your ready-made tasks',
  wszystkie: (ile) => `All (${ile})`,
  zmien: 'Change or delete',
  powitanie: /^((hey|hi|hello|good morning|good afternoon)(?!\p{L}))?[\s,!]*(kamil(?!\p{L}))?[\s,!.:]*((please|could you|can you)(?!\p{L}))?[\s,:]*/iu,
};
