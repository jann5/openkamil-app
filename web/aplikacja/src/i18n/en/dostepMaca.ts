import type { dostepMaca as pl } from '../pl/dostepMaca.ts';

export const dostepMaca: typeof pl = {
  tytul: 'Give Kamil access to your Mac',
  intro: 'You turn on OpenKamil on two lists in your Mac’s Settings.',
  wiersze: {
    sterowanie: { nazwa: 'Control of this Mac', opis: 'Clicks and types in your apps' },
    ekran: { nazwa: 'Screen view', opis: 'Sees the window he works in' },
    pliki: { nazwa: 'Files and folders', opis: 'Desktop, Documents and Downloads' },
    kalendarz: { nazwa: 'Calendar', opis: 'Checks dates and adds meetings' },
    kontakty: { nazwa: 'Contacts', opis: 'Finds people’s addresses and numbers' },
    mikrofon: { nazwa: 'Microphone', opis: 'You can talk instead of typing' },
  },
  daj: 'Give access',
  trwa: 'Confirm on your Mac',
  dokoncz: 'Finish',
  pozniej: 'I’ll do it later',
  wlacz: 'Turn on',
  wUstawieniach: 'Turn on in Settings',
  jest: 'Done',
  wlaczone: 'On',
  nieDziala: 'Not working?',
  wszystkie: 'Turn on all',
  nieznane: 'Could not check',
  przenies: 'Drag OpenKamil to the Applications folder, quit it (⌘Q) and open it from there. Otherwise your Mac will forget the permissions.',
  blad: 'That did not work. Try again.',
  strona: 'Mac access',
  stronaOpis: 'Without control and screen view Kamil cannot work in your apps.',
};
