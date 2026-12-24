// Okienko „Hasła Kamila” pod polem logowania (podpowiedz.html). Hasło idzie stąd tylko do aplikacji (sejf i pole na
// stronie), nigdy do Kamila. Strona w karcie nie ma dostępu do tego okienka.
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('kamilHasla', {
  wysokosc: (h) => ipcRenderer.send('podp-wysokosc', Number(h) || 0),
  wpisz: (id) => ipcRenderer.invoke('podp-wpisz', String(id)),
  zapisz: (d) => ipcRenderer.invoke('podp-zapisz', { login: String(d?.login || ''), haslo: String(d?.haslo || '') }),
  zamknij: () => ipcRenderer.send('podp-zamknij'),
  chwyc: () => ipcRenderer.send('podp-chwyc'),
  przesun: (dx, dy) => ipcRenderer.send('podp-przesun', Number(dx) || 0, Number(dy) || 0),
  naStan: (f) => ipcRenderer.on('podp-stan', (_e, s) => f(s)),
  naGotowe: (f) => ipcRenderer.on('podp-gotowe', (_e, t) => f(String(t || ''))),
});
