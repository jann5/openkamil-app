// Pasek „Kamil robi zadanie z drugiego komputera” (drugi-komputer.html).
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('drugiKomputer', {
  gotowe: () => ipcRenderer.send('drugi-komputer-gotowe'),
  wysokosc: (px) => ipcRenderer.send('drugi-komputer-wysokosc', px),
  zatrzymaj: (numer) => ipcRenderer.send('drugi-komputer-zatrzymaj', numer),
  zacznij: (numer) => ipcRenderer.send('drugi-komputer-zacznij', numer),
  tresc: (numer) => ipcRenderer.send('drugi-komputer-tresc', numer),
  naStan: (f) => ipcRenderer.on('drugi-komputer-stan', (_e, s) => f(s)),
});
