// Pasek przeglądarki Kamila (pasek.html): karty, adres, wstecz/dalej, hasła, prośby do człowieka i Nowa karta z przypiętymi stronami.
// Tylko te polecenia, nic więcej.
'use strict';

const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('kamilPasek', {
  idz: (tekst) => ipcRenderer.send('pasek-idz', String(tekst)),
  wstecz: () => ipcRenderer.send('pasek-wstecz'),
  dalej: () => ipcRenderer.send('pasek-dalej'),
  odswiez: () => ipcRenderer.send('pasek-odswiez'),
  karta: (id) => ipcRenderer.send('pasek-karta', String(id)),
  nowa: () => ipcRenderer.send('pasek-nowa'),
  zamknijKarte: (id) => ipcRenderer.send('pasek-zamknij-karte', String(id)),
  sejf: () => ipcRenderer.send('pasek-sejf'),
  osobno: () => ipcRenderer.send('pasek-osobno'),
  prosba: (id, przycisk, tekst) => ipcRenderer.send('pasek-prosba', String(id), String(przycisk), tekst),
  pokazProsbe: (id) => ipcRenderer.send('pasek-prosba-pokaz', String(id)),
  przypiete: () => ipcRenderer.invoke('pasek-przypiete'),
  przypnij: (d) =>
    ipcRenderer.invoke('pasek-przypnij', { adres: String(d?.adres || ''), nazwa: String(d?.nazwa || ''), ikona: typeof d?.ikona === 'string' ? d.ikona : null }),
  odepnij: (id) => ipcRenderer.invoke('pasek-odepnij', String(id)),
  kolejnosc: (ids) => ipcRenderer.invoke('pasek-kolejnosc', Array.from(ids || [], String)),
  przypnijTe: () => ipcRenderer.send('pasek-przypnij-te'),
  otworz: (adres, wNowej) => ipcRenderer.send('pasek-otworz', String(adres), Boolean(wNowej)),
  naPrzypiete: (f) => ipcRenderer.on('przypiete', (_e, lista) => f(lista)),
  przegladarkiMenu: (x, y) => ipcRenderer.send('pasek-przegladarki-menu', Number(x), Number(y)),
  dodajPrzegladarke: () => ipcRenderer.send('pasek-przegladarka-dodaj'),
  zapiszPrzegladarke: (d) =>
    ipcRenderer.invoke('pasek-przegladarka-zapisz', {
      id: d?.id ? String(d.id) : null,
      nazwa: String(d?.nazwa || ''),
      kolor: String(d?.kolor || ''),
      prywatna: Boolean(d?.prywatna),
    }),
  formularz: (otwarty) => ipcRenderer.send('pasek-formularz', Boolean(otwarty)),
  naFormularz: (f) => ipcRenderer.on('formularz-przegladarki', (_e, wpis) => f(wpis)),
  naStan: (f) => ipcRenderer.on('stan', (_e, stan) => f(stan)),
  naFokus: (f) => ipcRenderer.on('fokus-adres', () => f()),
  platforma: process.platform,
  wariantLapki: new URLSearchParams(location.search).get('lapka') || '',
});
