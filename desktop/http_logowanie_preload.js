// Okienko „login i hasło” dla strony, która pyta o nie w okienku systemowym (http_logowanie.html).
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('kamilHttp', {
  stan: () => ipcRenderer.invoke('http-stan'),
  zaloguj: (dane) => ipcRenderer.invoke('http-zaloguj', dane && typeof dane === 'object' ? dane : {}),
  anuluj: () => ipcRenderer.send('http-anuluj'),
});
