// Pasek osobnego okna logowania (logowanie.html): tylko „Gotowe” (albo „Udostępnij Kamilowi”) i „Anuluj”.
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('kamilLogowanie', {
  naPasek: (f) => ipcRenderer.on('logowanie-pasek', (_e, s) => f(s)),
  stan: () => ipcRenderer.invoke('logowanie-stan'),
  gotowe: () => ipcRenderer.send('logowanie-gotowe'),
  anuluj: () => ipcRenderer.send('logowanie-anuluj'),
});
