// Okienko obok Ustawień systemowych (zgody-maca.html): ikona OpenKamil do przeciągnięcia na listę zgód.
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('zgodyMaca', {
  ciagnij: () => ipcRenderer.send('zgody-okno-ciagnij'),
  ustawienia: () => ipcRenderer.send('zgody-okno-ustawienia'),
  zamknij: () => ipcRenderer.send('zgody-okno-zamknij'),
  gotowe: () => ipcRenderer.send('zgody-okno-gotowe'),
  naStan: (f) => ipcRenderer.on('zgody-okno-stan', (_e, s) => f(s)),
});
