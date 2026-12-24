// Pasek osobnego okna logowania (logowanie.html): tylko „Gotowe” i „Anuluj”.
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('kamilLogowanie', {
  stan: () => ipcRenderer.invoke('logowanie-stan'),
  gotowe: () => ipcRenderer.send('logowanie-gotowe'),
  anuluj: () => ipcRenderer.send('logowanie-anuluj'),
});
