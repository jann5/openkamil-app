import type { Slownik } from '../pl/index.ts';

export const bledy: Slownik['bledy'] = {
  inaczej: 'That didn’t work. Try again, and if it still fails, close and reopen the OpenKamil app.',
  niezrozumiane: 'Kamil couldn’t read that. Check what you entered and try again.',
  bezDostepu: 'This window can’t reach Kamil. Open the OpenKamil app and try there.',
  nieUmie: 'Your version of Kamil can’t do this yet. Update the OpenKamil app.',
  zaDlugo: 'Kamil didn’t answer in time. Please try again.',
  konflikt: 'Something changed in the meantime. Refresh the window and try again.',
  zaDuzo: 'That’s too much at once. Send a smaller file or split it into parts.',
  zaCzesto: 'Too many tries at once. Wait a moment and try again.',
  poStronieKamila: 'Kamil has a problem on his side. Try again in a moment.',
  kod: (kod: number) => `That didn’t work. Try again, and if it still fails, close and reopen the OpenKamil app (code ${kod}).`,
  nieWidze: 'I can’t find Kamil on this computer.',
  uruchomSerwer: 'I can’t connect to Kamil’s server. Start it with: uv run openkamil serwer',
  serwerMilczy: 'Kamil isn’t answering. Wait a moment, and if it still fails, close and reopen the OpenKamil app.',
  urwane: 'The connection to Kamil dropped. Please try again.',
  nieKamil: 'Something other than Kamil is answering at this address. Restart the OpenKamil app.',
};
