import type { Nakladka } from '../pl/naSerwerze.ts';

export const naInnym = (n: string): Nakladka => {
  const there = `in the OpenKamil app on ${n}`;
  const wake = `Turn on or wake ${n} and check that it has internet.`;
  return {
    telefon: {
      offline: `${n} is off, asleep or has no internet. Turn it on or wake it. Your message will wait and go by itself.`,
      brakSieci: 'This computer has no internet right now. Your message will wait and go by itself when the connection is back.',
      laczyZlecenie: `Connecting to ${n}. I’ll send your message as soon as I’m connected.`,
      pilot: {
        brakSieci: { krotko: 'No internet', dlugo: 'This computer has no internet. I’ll send your messages when the connection is back.' },
        nieznany: { krotko: 'Not responding', dlugo: `${n} hasn’t answered yet. ${wake} This window will connect by itself.` },
        laczy: { dlugo: `Connecting to ${n}.` },
        online: { krotko: 'Connected', dlugo: `Kamil works on ${n}. This computer only shows him.` },
        offline: { krotko: 'Not responding', dlugo: `${n} is off, asleep or has no internet. Turn it on or wake it. Your messages will wait and go by themselves.` },
        bezKonta: `There’s no AI account signed in on ${n}. Connect one ${there}.`,
      },
      pytanie: {
        bezOdpowiedzi: `${n} didn’t answer. Try again in a moment.`,
        niedostepny: `${n} isn’t available right now. ${wake}`,
        lacze: `Connecting to ${n}. Try again in a moment.`,
        wstrzymany: `Access from this computer is paused. You can restore it on ${n} or on another trusted device.`,
        brakInternetu: 'This computer has no internet.',
        staraAplikacja: `Update the OpenKamil app on ${n} to do this from here.`,
        zaDuze: `This is too big to send from here. Do it on ${n}.`,
      },
      plik: {
        nieWyslany: (nazwa) => `I didn’t send ${nazwa}: ${n} isn’t available right now.`,
        niePotwierdzony: (nazwa) => `${n} didn’t confirm ${nazwa}. Attach it again.`,
        wysylam: (nazwa, procent) => `Sending ${nazwa} to ${n}: ${procent}%`,
        naKomputerze: (rozmiar) => `${rozmiar}, on ${n}`,
        pobieram: (procent) => `Downloading from ${n}: ${procent}%`,
        naTelefonie: (rozmiar) => `${rozmiar}, downloaded`,
        otworz: 'Save',
      },
    },
    aplikacja: {
      naTwoimKomputerze: `On ${n}`,
      zalogujNaKomputerze: `Sign in on ${n}`,
      dokonczNaKomputerze: `Finish this ${there}.`,
      pracujeNaKomputerze: `Kamil is working on ${n}`,
      klopotKonta: { programWylaczony: (program) => `${program} is turned off, and Kamil works on its model. Turn it on on ${n} or choose another account.` },
      panel: { starszeNaKomputerze: `You can see older tasks ${there}.` },
      pole: { zaDlugieStale: (ile) => `A recurring task holds ${ile} thousand characters, and this is longer. Save the text as a file on ${n} and tell Kamil where it is.` },
    },
    panele: { tylkoWAplikacji: `You can see dashboards ${there}.` },
    zaplanowane: { wAplikacjiOpisBezSlacka: `An entry in tasks and a notification on ${n}. Works without Slack.`, wAplikacjiOpis: `An entry in tasks and a notification on ${n}.` },
    przypomnieniaZListy: { naKomputerze: `You’ll see the people and their tasks ${there}.` },
    pytanieDoOsob: { naKomputerze: `You’ll see the answers ${there}, or in Kamil’s summary.` },
    wysylkaOPorze: { poraOpis: `Time on ${n}.` },
    formularz: {
      haslo: { tylkoTam: `It goes to Kamil’s passwords on ${n} and works only on this site. Kamil won’t see it.`, wAplikacji: `Save this password ${there}. Don’t type it here.` },
      klucz: { wAplikacji: `Enter this key ${there}. Don’t type it here.` },
    },
    listy: { tylkoWAplikacji: `You can see lists ${there}.`, naKomputerze: `Lists open ${there}. From here you can ask Kamil about them, for example “How many complaints are open?”.` },
    projekty: { podpis: `A page made by Kamil. It runs on ${n}.`, naKomputerze: `This page runs on ${n}. Open this conversation there to use it.` },
    aplikacjePodlaczone: { kluczDokad: (host) => `A key is like a password: it stays encrypted on ${n} and goes only to ${host}. Kamil never sees it.` },
    udostepnione: { tylkoWAplikacji: `You can set up sharing ${there}.` },
    oknaKamila: { hasla: { tylkoWAplikacji: `You set up Kamil’s passwords ${there}. That’s where his browser window runs.`, szyfrPlik: `Encrypted with a key in the app’s files, only on ${n}.`, szyfrSystem: `Encrypted by the system, only on ${n}.` } },
    zgody: { tylkoWAplikacji: `You can see Kamil’s approvals ${there}.`, swoboda: { zmianaNaKomputerze: `You can change this ${there}.` } },
    poczta: { tylkoWAplikacji: `You can connect mailboxes ${there}.` },
    email: { tylkoWAplikacji: `You set up email as a way to reach Kamil ${there}.` },
    przejmij: { zdalnie: { tylkoTam: `Kamil shows his browser on ${n}. Open the OpenKamil app there and finish this in its window.` } },
    pliki: { juzNieMa: (nazwa) => `The file ${nazwa} is no longer on ${n}.` },
    konta: { lokalny: { wylaczony: `the program is off, start it on ${n}` } },
    ustawienia: {
      zespol: { wAplikacji: `You can invite your team ${there}.` },
      automatyzacje: { gdzieKomputer: `On ${n}, while it’s on. Kamil catches up on a missed run when it’s back on.` },
      dane: { komputer: { nazwa: `On ${n}`, opis: 'Free. Kamil works while that computer is on.' } },
    },
    komunikatory: { naKomputerze: (nazwa) => `You connect ${nazwa} ${there}.`, naKomputerzeOpis: (nazwa, dopelniacz) => `Open OpenKamil on ${n} and choose ${nazwa} in the sidebar. Kamil works on that computer, so that’s where he connects to ${dopelniacz}.` },
    wiedzaIDane: {
      tylkoWAplikacji: `You connect notes, Notion, Confluence and databases ${there}.`,
      obsidian: { naSerwerze: `Kamil on ${n} can’t see a notes folder on this computer. Attach the note files for him in a conversation.` },
      bazy: { haslo: `The password stays on ${n}, encrypted.` },
    },
    wiedzaKamila: { pamiec: { tylkoWAplikacji: `You review and fix Kamil’s memory ${there}.` }, md: { kopia: `Copy on ${n}` }, firma: { tylkoWAplikacji: `You set up company details and the price list ${there}.` } },
    umiejetnosci: { tylkoWAplikacji: `You set up skills ${there}.` },
  };
};

export const zrobToTam = (n: string) => `Do this on ${n}, in the OpenKamil app.`;
