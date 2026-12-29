import type { Nakladka } from '../pl/naSerwerze.ts';

export const naWindows: Nakladka = {
  menuElementow: { plik: { pokaz: 'Show in File Explorer' } },
  zaplanowane: {
    obserwuje: { sciezkaPrzyklad: 'E.g. C:\\Users\\Anna\\Documents\\report.xlsx' },
    spotkania: {
      kiedyIDokad: (chat: string | null) => `Before each meeting in your calendar, Kamil writes to you ${chat ? `in ${chat}` : 'in the app'}: who it is with, what was agreed and what is open.`,
      ileOpis: 'Kamil checks the calendar every few minutes. If he runs on this computer, it has to be on at that time.',
    },
  },
  wiedzaIDane: {
    obsidian: {
      sciezkaPrzyklad: 'C:\\Users\\…\\Notes',
      bezZgody: 'Windows didn’t let OpenKamil into this folder. Right-click the folder › Properties › Security and give your account read access.',
    },
    formularz: { plikPrzyklad: 'C:\\Users\\You\\Documents\\shop.db' },
  },
  udostepnione: { przykladSciezki: 'C:\\Users\\You\\Documents\\Offers' },
  oknaKamila: {
    hasla: { bezSzyfrowania: 'Windows won’t let us encrypt passwords right now, so we won’t save them. Sign out of your Windows account and sign in again.' },
  },
  aplikacja: {
    dyktowanie: {
      brakZgody: 'OpenKamil can’t use the microphone. In Windows, open Settings, then Privacy & security › Microphone, and turn access on, for desktop apps too.',
      brakMikrofonu: 'I can’t find a microphone. Plug one in or pick it in Windows: Settings, then System › Sound › Input.',
    },
  },
  polaczKonto: {
    kroki: {
      wklejKodOpis: 'Paste the code on the open page (Ctrl+V) and confirm. Kamil will notice when it’s done.',
      wklejAdresPole: 'Paste the address (Ctrl+V)',
      wklejKodPole: 'Paste the code (Ctrl+V)',
    },
  },
};
