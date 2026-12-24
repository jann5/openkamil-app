import type { Slownik } from '../pl/index.ts';

export const ui: Slownik['ui'] = {
  aktualizacja: {
    dostepna: 'A new version of OpenKamil is ready.',
    pobieram: (postep: number) => `Downloading the new version… ${postep}%`,
    czeka: 'The new version is downloaded. It will install when Kamil finishes his work.',
    teraz: 'Install Now',
    instaluje: 'Installing. The app will restart in a moment.',
    nieUdalo: 'The update didn’t work. You’re still on the current version.',
    aktualizuj: 'Update',
  },
  pomin: 'Skip',
  nieSkopiowano: 'Couldn’t copy. Select the text and copy it yourself.',
  zapiszJako: { przycisk: 'Save as', word: 'Word document', excel: 'Excel, tables only', gotowe: 'Saved. The file is below.' },
  tabela: 'Table',
  marki: {
    googlecalendar: 'Google Calendar',
    googlesheets: 'Google Sheets',
    googledrive: 'Google Drive',
  },
};
