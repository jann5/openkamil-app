import type { Nakladka } from '../pl/naSerwerze.ts';

const CONNECT = 'If this is your server, connect this browser by running sudo openkamil connect on it.';

export const naWlasnym: Nakladka = {
  telefon: {
    pilot: {
      nieznany: { dlugo: 'The server hasn’t answered yet. I’ll keep trying on my own. If this goes on, check that it’s switched on and online.' },
      offline: { dlugo: 'Tasks will wait, and Kamil will do them when the server is back. Check that it’s switched on and online.' },
      odlaczPytanie: 'Disconnect this device? To connect it again, run sudo openkamil connect on the server.',
    },
    pytanie: { niedostepny: 'The server isn’t available right now. Check that it’s switched on and online, then try again.' },
  },
  email: { tylkoWAplikacji: `The server’s owner sets up email as a way to reach Kamil here. ${CONNECT}` },
  poczta: { tylkoWAplikacji: `The server’s owner connects mailboxes here. ${CONNECT}` },
  wiedzaIDane: { tylkoWAplikacji: `The server’s owner connects Notion, Confluence and databases here. ${CONNECT}` },
  komunikatory: { problem: { aktualizacja: { opis: 'The server has an older version of Kamil. Run sudo openkamil update on it, and Kamil will reconnect on his own.' } } },
  ustawienia: { dane: { serwer: { nazwa: 'On your own server', opis: 'Kamil and his data are on your hardware. Backups are up to you.' } } },
};
