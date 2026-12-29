import type { Slownik } from '../pl/index.ts';

export const start: Slownik['start'] = {
  tytulStrony: 'OpenKamil: download or open the app',
  tytul: 'Kamil in an app on your Mac',
  telefon: 'The app runs on a Mac. Open this page on your computer to download it.',
  pobierz: 'Download the app',
  wymagania: 'Mac with Apple Silicon (M1 or later), macOS 13 or later.',
  przyciskPobierz: 'Download for Mac',
  samo: 'Not downloading? Click this button.',
  pierwszeOtwarcie: 'Opening it for the first time',
  bezPodpisu: 'This test version isn’t signed by Apple, so your Mac blocks it at first.',
  kroki: [
    'Open the downloaded file and drag OpenKamil into the Applications folder.',
    'Open OpenKamil from Applications. Your Mac warns that it can’t check the app. Close the warning, but don’t move the app to the Trash.',
    'Open System Settings › Privacy & Security, scroll down and click “Open Anyway” next to OpenKamil.',
    'macOS asks for this computer’s administrator password. If you don’t have it, ask your IT person.',
  ],
  otworz: 'Open the app',
  przyciskOtworz: 'Open OpenKamil',
  windows: 'A Windows version comes later.',
  naWindows: {
    tytul: 'Kamil in an app on your computer',
    telefon: 'The app runs on Mac and Windows. Open this page on your computer to download it.',
    bezPodpisu: 'The test version doesn’t have a signature Windows knows yet, so the first time you need to let it through:',
    kroki: [
      'Open the downloaded file, OpenKamil-windows.exe. If your browser asks what to do with it, choose “Keep”.',
      'Windows shows “Windows protected your PC”. Click “More info”, then “Run anyway”.',
      'OpenKamil installs on its own, with no administrator password, and opens right away.',
    ],
    nieMaTytul: 'Can’t see “Run anyway”?',
    nieMa: [
      'Windows 11 may have Smart App Control turned on. It stops apps without a signature, and it can’t allow just one of them. Leave it on: wait for the signed version on this computer, and use another one for now.',
      'On a work computer, the IT team usually decides which apps can run. Show them this page and ask them to allow OpenKamil.',
    ],
  },
  poLogowaniu: {
    trwa: { tytul: 'Connecting…', wstep: 'Handing the permission to Kamil on your server. Don’t close this tab yet.' },
    polaczono: (nazwa: string) => `Connected: ${nazwa}`,
    wroc: 'You can close this tab and go back to Kamil.',
    nieUdalo: 'Couldn’t connect',
    sprobuj: 'Close this tab and start connecting again.',
    innaPrzegladarka: { tytul: 'This browser isn’t connected to Kamil', wstep: 'Start connecting in the browser where you have Kamil’s panel, and sign in there.' },
  },
};

export const pasekStrony: Slownik['pasekStrony'] = {
  aria: 'OpenKamil website',
  logo: 'OpenKamil, home page',
  pobierz: 'Download',
  github: 'OpenKamil code on GitHub',
};
