import type { Nakladka } from '../pl/naSerwerze.ts';

const NOT_YET = 'This isn’t on the server yet.';

export const naSerwerze: Nakladka = {
  telefon: {
    offline: 'The server isn’t responding right now. Kamil will do this when it’s back, and the result will show up here.',
    brakSieci: 'There’s no internet connection right now. I’ll send the task when it’s back.',
    laczyZlecenie: 'Connecting to the server. I’ll send the task as soon as I’m connected.',
    pilot: {
      brakSieci: { krotko: 'No internet', dlugo: 'This device has no internet. I’ll send tasks when the connection is back.' },
      nieznany: { krotko: 'Server not responding', dlugo: 'The server hasn’t answered yet. I’ll keep trying on my own. You can see how it’s doing in “Your server”.' },
      laczy: { dlugo: 'Connecting to your server.' },
      online: { krotko: 'Connected', dlugo: 'Kamil on your server is taking tasks, around the clock.' },
      offline: { krotko: 'Server not responding', dlugo: 'Tasks will wait, and Kamil will do them when the server is back. You can see how it’s doing in “Your server”.' },
      bezKonta: 'Kamil on the server has no AI account connected right now, so he can’t do tasks.',
      odlaczPytanie: 'Disconnect this device? You can connect it again in “Your server”.',
      odlaczTen: 'Disconnect this device',
    },
    pytanie: {
      bezOdpowiedzi: 'The server didn’t answer. Try again in a moment.',
      niedostepny: 'The server isn’t available right now. Try again in a moment, or see how it’s doing in “Your server”.',
      lacze: 'Connecting to the server. Try again in a moment.',
      brakInternetu: 'This device has no internet.',
      staraAplikacja: 'The server still has an older version of Kamil that can’t do this.',
      zaDuze: 'This is too big to send to the server. Split it into smaller parts.',
    },
    plik: {
      nieWyslany: (nazwa) => `I didn’t send ${nazwa}: the server isn’t available right now.`,
      niePotwierdzony: (nazwa) => `The server didn’t confirm ${nazwa}. Attach it again.`,
      wysylam: (nazwa, procent) => `Sending ${nazwa} to the server: ${procent}%`,
      naKomputerze: (rozmiar) => `${rozmiar}, on the server`,
      pobieram: (procent) => `Downloading from the server: ${procent}%`,
      naTelefonie: (rozmiar) => `${rozmiar}, on this device`,
    },
    powiadomienia: {
      uspionyKomputer: 'Your server sends the notifications, so they arrive even when your computer is off.',
      zablokowane: 'Notifications are blocked for this site. Unblock them in your browser or phone settings, then come back and turn them on.',
      bladBezKlucza: 'The server didn’t provide a key for notifications. Try again in a moment.',
    },
  },
  aplikacja: {
    naTwoimKomputerze: 'On the server',
    zalogujNaKomputerze: 'Connect again',
    dokonczNaKomputerze: 'This can’t be finished on the server yet. Ask Kamil to do the rest without it.',
    pracujeNaKomputerze: 'Kamil is working on your server',
    panel: { starszeNaKomputerze: 'These are the latest tasks. Ask Kamil about older ones.' },
  },
  email: { tylkoWAplikacji: 'The server’s owner sets up email as a way to reach Kamil here. If this is your server, connect this browser in “Your server”.' },
  listy: {
    tylkoWAplikacji: 'The server’s owner opens lists here. You can ask Kamil about lists in a conversation.',
    naKomputerze: 'The server’s owner opens lists here. You can ask Kamil about them instead, for example “How many complaints are open?”.',
  },
  oknaKamila: { hasla: { tylkoWAplikacji: `${NOT_YET} When a site needs a login, Kamil asks you in the conversation and you sign in in his browser.` } },
  poczta: { tylkoWAplikacji: 'The server’s owner connects mailboxes here. If this is your server, connect this browser in “Your server”.' },
  przypomnieniaZListy: { naKomputerze: 'The server’s owner sees people and their tasks here. You can ask Kamil about them in a conversation.' },
  pytanieDoOsob: { naKomputerze: 'You’ll see the answers in Kamil’s summary.' },
  udostepnione: { tylkoWAplikacji: NOT_YET },
  umiejetnosci: { tylkoWAplikacji: 'Connecting to the server. You’ll see skills once it answers.' },
  aplikacjePodlaczone: { kluczDokad: (host) => `A key is like a password: it stays encrypted on your server and goes only to ${host}. Kamil never sees it.` },
  wiedzaIDane: {
    tylkoWAplikacji: 'The server’s owner connects Notion, Confluence and databases here. If this is your server, connect this browser in “Your server”.',
    bazy: {
      haslo: 'The password stays on your server, encrypted.',
      dodajOpis: 'PostgreSQL, Supabase, MySQL or MariaDB.',
    },
    formularz: { serwerPrzyklad: 'e.g. db.company.com (must be reachable from the internet)' },
  },
  zgody: { swoboda: { zmianaNaKomputerze: 'The server’s owner changes this.' } },
  konta: {
    lokalny: {
      nazwa: 'Model in your network',
      dziala: 'runs in your network',
      wylaczony: 'not responding, check that it is running',
      odlaczyc: (nazwa) => `Disconnect “${nazwa}”? The model stays where it is, Kamil stops working on it.`,
      uzycie: (program) => `${program} runs in your network and has no limit. How fast it works depends on the hardware it runs on.`,
    },
  },
  zaplanowane: {
    wAplikacjiOpisBezSlacka: 'An entry in tasks. Works without Slack.',
    wAplikacjiOpis: 'An entry in tasks.',
  },
  komunikatory: {
    problem: {
      nieOdbiera: (w) => `Kamil on the server isn’t receiving messages ${w} right now.`,
      siec: {
        opis: 'Your server can’t connect right now. You don’t need to do anything, Kamil keeps trying on his own.',
        wFormie: 'Your server can’t connect right now. Try again in a few minutes.',
      },
      zapis: {
        tytul: 'The server’s disk is full',
        opis: 'Messages still arrive as usual. Ask Kamil to delete files you don’t need, because after a restart he may forget this connection and any new groups.',
      },
      przekaznik: { tytul: 'Your server is offline right now', opis: 'Kamil will reconnect on his own and pick up the waiting messages.' },
      aktualizacja: { opis: 'We install the newer version on the server for you. Kamil will reconnect on his own after the update.' },
      slack: { inny_komputer: { tytul: 'Your messages to Kamil go somewhere else right now', opis: 'Slack sends them to the place where Kamil was added last. Click and allow in Slack, and they will come to your server.' } },
    },
    telegram: {
      tokenPomoc: 'The code stays on your server, encrypted. Don’t show it to anyone: whoever has it controls the bot.',
      odlaczOpis: 'Kamil on your server will stop replying in Telegram. Tasks and memory stay. You delete the bot itself in @BotFather.',
    },
    discord: {
      krok3: 'Add Kamil to your team on Discord',
      krok3Opis: 'The button opens Discord, where you pick your team’s server. That’s how Kamil knows you are the one connecting him.',
      tokenPomoc: 'The code stays on your OpenKamil server, encrypted. Don’t show it to anyone: whoever has it controls the bot.',
      serwerTytul: 'Last step: add Kamil to a Discord server',
      dodajNaSerwer: 'Add to a Discord server',
      czekamNaSerwer: 'Waiting for Kamil to join the Discord server…',
      odlaczOpis: 'Kamil on your OpenKamil server will stop replying on Discord. Tasks and memory stay. You delete the bot itself on Discord’s website.',
    },
    teams: { odlaczono: 'Teams disconnected. Kamil stopped replying in Teams.' },
  },
  ustawienia: {
    aplikacje: { prawieKazdaOpis: 'Your shop admin, CRM, invoicing system: Kamil opens them in his own browser, and you sign in there once.' },
    kontaAi: { brakOpis: 'Click “Connect an AI account”. Without one, Kamil can’t do any tasks.', wygaslo: 'The connection expired. Click “Connect an AI account” so Kamil can work on it.' },
    zespol: { wAplikacji: 'You can’t invite your team from the server yet. Anyone who writes to Kamil in Slack will show up here.' },
  },
};
