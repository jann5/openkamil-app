import type { Slownik } from '../pl/index.ts';

export const polaczenia: Slownik['polaczenia'] = {
  znak: {
    sprawdzam: 'Checking…',
    dokoncz: 'One step left',
    dziala: 'Working',
    czesciowo: 'Partly working',
    nie: 'Not working',
    podlaczone: 'Connected',
    wylaczone: 'Off',
  },
  poczta: {
    dziala: 'Kamil reads and sends email from this mailbox.',
    bezCzytania: {
      zaloguj: 'Your email no longer lets Kamil in. Sign in again.',
      wlacz: 'This mailbox has access for other apps turned off, so Kamil can’t read it. Turn it on in the settings on your email’s website, or ask whoever manages your company’s email.',
      poczekaj: 'Your email isn’t responding right now. It usually passes, check again in a few minutes.',
    },
    bezWysylki: {
      zaloguj: 'Kamil can read your email but can’t send it. Sign in again.',
      wlacz: 'Kamil can read your email, but this mailbox has sending from other apps turned off. Whoever manages your company’s email can turn it on (in Microsoft 365: “Authenticated SMTP”).',
      poczekaj: 'Kamil can read your email, but sending isn’t working right now. Check again in a few minutes.',
    },
    wysylajZPrzegladarki: 'Send from Kamil’s browser',
    nieznany: 'Couldn’t check this mailbox just now.',
  },
  zalogujPonownie: 'Sign in again',
  sprawdzPonownie: 'Check again',
  formularz: {
    zaloguj: 'Your email didn’t accept this address and password. Enter them again. If you’re sure they’re right, go to your email’s website and allow access for other apps in its settings (often labelled “IMAP”).',
    wlacz: 'This mailbox has access for other apps turned off. Turn it on in the settings on your email’s website, or ask whoever manages your company’s email, then connect again.',
    zalogujGmail: 'Gmail didn’t accept this password. Create a new one using the steps above and paste it here.',
    poczekaj: 'Your email isn’t responding right now. Try again in a few minutes.',
    serwery: 'Kamil couldn’t find the settings for this mailbox. Check that the address is right. If it is, fill in the two addresses below: whoever set up your email can give them to you.',
  },
};
