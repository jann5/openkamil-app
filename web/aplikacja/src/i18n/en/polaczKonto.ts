import type { Slownik } from '../pl/index.ts';

export const polaczKonto: Slownik['polaczKonto'] = {
  bedzieMogl: 'Kamil will be able to:',
  zezwol: 'Allow',
  niedostepne: 'This account can’t be connected on this computer right now. Try again in a moment, pick the other account, or check Settings › AI accounts.',
  poprzednieTrwa: 'A previous sign-in is still in progress. Cancel it and start again.',
  zaDlugo: 'The sign-in took too long and expired. Start again.',
  przerwane: 'The sign-in wasn’t finished. Try again.',
  nieDokonczone: 'The account isn’t connected yet. Closed the sign-in page?',
  serwerMilczy: 'Kamil isn’t responding. Close the OpenKamil app, open it again and try once more.',
  sprawdzam: 'Connecting to Kamil',
  tylkoZespol:
    'Connecting an AI account on this preview is only for the OpenKamil team for now. Open the team link we sent you once in this browser, then come back here.',
  jestKonto: (konto: string) =>
    `A ${konto} account is already signed in on this computer. Kamil can work on it, no new sign-in needed. He doesn’t copy or read your passwords.`,
  /** Copilot: jedno zdanie o uczeniu AI na danych i odnośnik, gdzie to wyłączyć (nazwa pola jak na stronie GitHuba). */
  uczenieCopilot: { przed: 'On a personal plan, GitHub may train AI on what Kamil sends there; you can turn that off in', link: 'Copilot settings', po: 'under' },
  /** Grok: jedno zdanie o uczeniu AI na danych. Bez odnośnika: miejsca, w którym to się wyłącza na stronie, nie potwierdziliśmy. */
  uczenieGrok: 'On a personal plan, Grok may learn from what Kamil sends there; it depends on your Grok account settings.',
  zalogujeszSie: (ai: string) =>
    `You’ll sign in to your ${ai} account in the browser. Kamil never sees your password, and his work counts toward your plan’s limit.`,
  pobieram: (ai: string) => `Downloading the ${ai} program, just a moment (first time only)`,
  przygotowuje: 'Getting the sign-in ready',
  anulujPoprzednie: 'Cancel previous',
  aplikacjaOtworzyla: (ai: string) =>
    `The OpenKamil app opened the ${ai} sign-in page in your browser. Sign in if needed and click “Allow”. Kamil will notice when it’s done.`,
  biletWygasl: 'The OpenKamil app didn’t open in time, and this link only works for a moment. Try again.',
  otwieramAplikacje:
    'Opening the OpenKamil app on your computer. If your browser asks whether to open it, click “Open”, then “Connect” in the app.',
  nieMaszAplikacji: 'Don’t have the app? Download it for',
  maca: 'Mac',
  albo: 'or',
  zainstalujIKliknij: ', install it and click “Open the OpenKamil app”.',
  nieDziala: 'Not working?',
  bezAplikacjiOpis: (ai: string) =>
    `You can sign in without the app. You’ll copy one thing from the ${ai} sign-in page and paste it here.`,
  bezAplikacji: 'Sign in without the app',
  otworzylemKod: (ai: string) => `I opened the ${ai} sign-in page in a new tab. Can’t see it?`,
  kliknijTutaj: 'Click here',
  wpiszKod: 'Enter this one-time code there, it’s already copied:',
  otworzylem: (ai: string) =>
    `I opened the ${ai} sign-in page in your browser. Sign in if needed and click “Allow”. Kamil will notice when it’s done.`,
  otworzPonownie: 'Open the sign-in page again',
  kodZamiast: (ai: string) => `Did the ${ai} page show a code instead of a confirmation? Paste it here.`,
  wylogowuje: 'Signing out…',
  wyloguj: (ai: string) => `Sign out of ${ai}`,
  kroki: {
    obrazekKod: 'The sign-in page shows a code with a Copy button',
    obrazekAdres: 'The address bar at the top of the browser, which you need to copy',
    nieMoznaPolaczyc: 'This site can’t be reached',
    toNormalne: 'That’s normal. Copy the address from the bar at the top.',
    bezSchowka: 'Your browser didn’t allow clipboard access. Paste the code into the field below.',
    schowekBezAdresu: 'The clipboard doesn’t have the address from this sign-in tab. Copy it again.',
    schowekBezKodu: 'The clipboard doesn’t have the code from this sign-in tab. Click “Copy” on the sign-in page.',
    zalogujW: (ai: string) => `Sign in to ${ai}`,
    otworzylaSie: 'The sign-in page opened in a new tab (we closed the earlier ones). Can’t see it?',
    otworzTutaj: 'Open it here',
    skopiujKod: 'Copy the code',
    kodWSchowku: 'The code is already copied. If it’s gone, use the “Copy” button.',
    wklejNaStronie: (ai: string) => `Paste it on the ${ai} page`,
    wklejKodOpis: 'Paste the code on the open page (Ctrl+V or ⌘V) and confirm. Kamil will notice when it’s done.',
    skopiujAdres: 'Copy the page address',
    skopiujAdresOpis:
      'After you approve access, you’ll see a page saying it can’t be opened. That’s normal, it’s meant to happen. Click the address bar at the top of your browser and copy the whole address. Use the address from the tab you just opened, not an older one.',
    skopiujKodOpis:
      'After you approve access, the page shows a code. Click “Copy” next to it, or select it and copy. Use the code from the tab you just opened, not an older one.',
    wrocDoKarty: 'Come back to this tab',
    samWezmieAdres:
      'Kamil takes the address from your clipboard and connects the account. Your browser may ask once for clipboard access: allow it. Kamil only sends the address from this sign-in tab, nothing else.',
    samWezmieKod:
      'Kamil takes the code from your clipboard and connects the account. Your browser may ask once for clipboard access: allow it. Kamil only sends the code from this sign-in tab, nothing else.',
    wklejAdresZeSchowka: 'Paste address from clipboard',
    wklejKodZeSchowka: 'Paste code from clipboard',
    alboRecznie: 'Or paste it yourself:',
    skopiowanyAdres: 'Copied page address',
    kodZeStrony: 'Code from the sign-in page',
    wklejAdresPole: 'Paste the address (Ctrl+V or ⌘V)',
    wklejKodPole: 'Paste the code (Ctrl+V or ⌘V)',
    poWklejeniu: 'Once you paste it, Kamil connects the account by himself.',
    kodWylaczony: 'Does the page say code sign-in is turned off?',
    kodWylaczonyOpis:
      'This method needs code sign-in turned on in ChatGPT settings: on a personal account in the security settings, on a work account (Team, Enterprise) your admin does it in the workspace settings. Easier:',
    zAdresem: 'sign in with the page address',
    nicWlaczac: ', nothing to turn on.',
    woliszKod: 'Prefer a one-time code?',
    zalogujKodem: 'Sign in with a code',
    trzebaWlaczyc: '(you need to turn it on in ChatGPT settings first).',
  },
};
