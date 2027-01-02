import type { dostepMaca as pl } from '../pl/dostepMaca.ts';

export const dostepMaca: typeof pl = {
  wiersze: {
    sterowanie: { nazwa: 'Control of this Mac', opis: 'Clicks and types in your apps' },
    dysk: { nazwa: 'All files', opis: 'No question for each folder' },
    ekran: { nazwa: 'Screen view', opis: 'Sees the window he works in' },
    kalendarz: { nazwa: 'Calendar', opis: 'Checks dates and adds meetings' },
    kontakty: { nazwa: 'Contacts', opis: 'Finds people’s addresses and numbers' },
    mikrofon: { nazwa: 'Microphone', opis: 'You can talk instead of typing' },
  },
  trwa: 'Confirm on your Mac',
  wlacz: 'Turn on',
  wUstawieniach: 'Turn on in Settings',
  wlaczone: 'On',
  nieDziala: 'Not working?',
  wszystkie: 'Turn on all',
  nieznane: 'Could not check',
  przenies: 'Drag OpenKamil to the Applications folder, quit it (⌘Q) and open it from there. Otherwise your Mac will forget the permissions.',
  blad: 'That did not work. Try again.',
  strona: 'Mac access',
  stronaOpis: 'Without control and screen view Kamil cannot work in your apps.',
};
