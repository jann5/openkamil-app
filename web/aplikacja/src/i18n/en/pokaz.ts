import type { pl } from '../pl/index.ts';

export const pokaz: typeof pl.pokaz = {
  nazwa: 'Show Kamil',
  opis: 'Do a task once in his browser',
  wstep: 'Do the task once, the way you normally do. Kamil watches, saves the steps, and then does it for you.',
  zapisuje: 'He saves the pages, the names of the buttons you click, and your choices from lists. He doesn’t save what you type, or any passwords, codes, or card details.',
  prawdziwe: 'This is the real site: anything you send or delete there really happens.',
  adres: 'Which page do you start from?',
  adresWzor: 'e.g. my-company.com/panel',
  zacznij: 'Start showing',
  otwieram: 'Opening the page…',
  patrzy: 'Kamil is watching',
  kroki: (n) => `Steps saved: ${n}`,
  jak: 'Click and type as on any page. When you’re done, click “Finish showing”.',
  zakoncz: 'Finish showing',
  innaStrona: 'Go to another page',
  przejdz: 'Go',
  porzucic: 'Stop showing? Kamil won’t learn anything from it.',
  pusty: 'Kamil didn’t see any steps, so nothing was saved or sent.',
  jeszczeRaz: 'Show again',
  wiadomosc: 'Learn the task I just showed you in the browser.',
};
