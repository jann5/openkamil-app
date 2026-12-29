// „Co nowego” po aktualizacji: okienko w głównym ekranie aplikacji z tym, co nowe, ulepszone i naprawione od wersji,
// którą człowiek miał wcześniej.
// Opisy są w nowosci.json (najnowszy wpis na górze, każde wydanie dopisuje swój). Aplikacja pamięta w katalogu danych
// id ostatniego pokazanego wpisu. Świeża instalacja nie pokazuje nic: to nie aktualizacja.
'use strict';

const fs = require('node:fs');
const path = require('node:path');

const PLIK = path.join(__dirname, 'nowosci.json');
const NAJWIECEJ = 5; // po długiej przerwie w aktualizacjach: najwyżej tyle ostatnich wydań
const CZESCI = ['nowe', 'ulepszone', 'naprawione'];

/** Czy to opis do pokazania: części są listami tekstów i choć jedna nie jest pusta. */
const opis = (o) =>
  !!o &&
  typeof o === 'object' &&
  CZESCI.every((c) => o[c] === undefined || (Array.isArray(o[c]) && o[c].every((t) => typeof t === 'string'))) &&
  CZESCI.some((c) => o[c]?.length);

/**
 * Wpisy z pliku, tylko poprawne (zły wpis nie może zepsuć startu aplikacji). `en`: ten sam opis po angielsku, nie musi
 * go być. Zły albo pusty `en` odpada sam, a wpis zostaje i okno pokazuje go po polsku.
 */
function wpisy(plik = PLIK) {
  try {
    const d = JSON.parse(fs.readFileSync(plik, 'utf8'));
    return (Array.isArray(d) ? d : [])
      .filter((w) => opis(w) && typeof w.id === 'string' && w.id)
      .map(({ en, ...w }) => (opis(en) ? { ...w, en } : w));
  } catch {
    return [];
  }
}

/**
 * Co pokazać po starcie. `widziane`: id ostatniego pokazanego wpisu albo null (nic jeszcze nie zapisano).
 * `aktualizacja`: aplikacja była tu uruchamiana już wcześniej (null + aktualizacja = starsza wersja bez tego ekranu).
 */
function doPokazania(lista, widziane, aktualizacja) {
  if (!lista.length) return [];
  if (widziane === null) return aktualizacja ? lista.slice(0, 1) : [];
  const i = lista.findIndex((w) => w.id === widziane);
  if (i === 0) return [];
  return lista.slice(0, i === -1 ? 1 : Math.min(i, NAJWIECEJ));
}

const plikWidzianych = (katalog) => path.join(katalog, 'nowosci-widziane.json');

function widziane(katalog) {
  try {
    const id = JSON.parse(fs.readFileSync(plikWidzianych(katalog), 'utf8')).id;
    return typeof id === 'string' ? id : null;
  } catch {
    return null;
  }
}

function zapamietaj(katalog, id) {
  try {
    fs.mkdirSync(katalog, { recursive: true });
    fs.writeFileSync(plikWidzianych(katalog), `${JSON.stringify({ id })}\n`);
  } catch {
    /* najwyżej pokażemy jeszcze raz */
  }
}

// --- w aplikacji (Electron): ekran aplikacji sam pyta o nowości i rysuje je u siebie ------------------------------------
let zaczete = false;
let oczekujace = null; // po aktualizacji: wpisy do pokazania, aż człowiek zamknie „Co nowego”

/** Raz po starcie aplikacji: ustala, czy to aktualizacja z nowymi wpisami. */
function poStarcie({ katalog, aktualizacja }) {
  if (zaczete) return;
  zaczete = true;
  const lista = wpisy();
  const pokaz = doPokazania(lista, widziane(katalog), aktualizacja);
  if (pokaz.length) oczekujace = { katalog, lista: pokaz, najnowszy: lista[0].id };
  else if (lista.length) zapamietaj(katalog, lista[0].id); // np. świeża instalacja: obecne wpisy już nie są „nowe”
}

/** Ostatnie wydania, także gdy nic nowego (menu „Co nowego…”). */
const ostatnie = () => wpisy().slice(0, NAJWIECEJ);

/**
 * `ekran(e)`: wiadomość z ekranu aplikacji. „nowosci-stan” oddaje wpisy po aktualizacji, dopóki człowiek ich nie zamknie
 * („nowosci-przeczytane”): start w tle bez otwarcia okna nie „zużywa” nowości. `poStarcieEkranu()`: obietnica, że ekran startu
 * już zszedł.
 */
function wlacz({ ekran, poStarcieEkranu = () => {} }) {
  const { ipcMain } = require('electron');
  ipcMain.handle('nowosci-stan', async (e) => {
    if (!ekran(e)) return { wpisy: [] };
    await poStarcieEkranu();
    return oczekujace ? { wpisy: oczekujace.lista, poAktualizacji: true } : { wpisy: [] };
  });
  ipcMain.on('nowosci-przeczytane', (e) => {
    if (!ekran(e) || !oczekujace) return;
    zapamietaj(oczekujace.katalog, oczekujace.najnowszy);
    oczekujace = null;
  });
}

module.exports = { wpisy, doPokazania, widziane, zapamietaj, poStarcie, ostatnie, wlacz, NAJWIECEJ };
