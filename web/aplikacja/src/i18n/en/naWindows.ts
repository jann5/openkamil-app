import type { Nakladka } from '../pl/naSerwerze.ts';

export const naWindows: Nakladka = {
  menuElementow: { plik: { pokaz: 'Show in File Explorer' } },
  zaplanowane: { obserwuje: { sciezkaPrzyklad: 'E.g. C:\\Users\\Anna\\Documents\\report.xlsx' } },
  wiedzaIDane: {
    obsidian: { sciezkaPrzyklad: 'C:\\Users\\…\\Notes' },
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
