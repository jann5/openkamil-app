'use strict';

/* Kopia uruchomiona z obrazu dysku: link i przyciski kończą się jednym okienkiem z krokiem, bez Ustawień i pytań macOS.
   Moduł potrzebuje Electrona, więc test podstawia mu udawany. */
const assert = require('node:assert/strict');
const Module = require('node:module');
const { test } = require('node:test');

function wczytaj(program, { spakowana = true } = {}) {
  const okna = [];
  const electron = {
    app: { isPackaged: spakowana, focus: () => {}, getPath: () => '/nie/ma', getLocale: () => 'pl', getPreferredSystemLanguages: () => ['pl-PL'] },
    dialog: { showMessageBox: (o) => new Promise((ok) => okna.push({ ...o, zamknij: () => ok({ response: 0 }) })) },
    shell: { openExternal: () => assert.fail('Ustawienia') },
  };
  const { _load } = Module;
  const [platforma, sciezka] = ['platform', 'execPath'].map((n) => Object.getOwnPropertyDescriptor(process, n));
  Module._load = (nazwa, ...reszta) => (nazwa === 'electron' ? electron : _load(nazwa, ...reszta));
  Object.defineProperty(process, 'platform', { ...platforma, value: 'darwin' });
  Object.defineProperty(process, 'execPath', { ...sciezka, value: `${program}/Contents/MacOS/OpenKamil` });
  try {
    delete require.cache[require.resolve('./zgody-maca-okno')];
    return { m: require('./zgody-maca-okno'), okna };
  } finally {
    Module._load = _load;
    Object.defineProperty(process, 'platform', platforma);
    Object.defineProperty(process, 'execPath', sciezka);
  }
}

// Ścieżkę pakietu Maca składa `path` systemu: na Windowsie „/Volumes” dostałoby literę dysku, a obrazu dysku tam nie ma.
test('z obrazu dysku: jedno okienko naraz, a po zamknięciu może wrócić', { skip: process.platform === 'win32' }, async () => {
  const { m, okna } = wczytaj('/Volumes/OpenKamil/OpenKamil.app');
  assert.equal(m.zObrazu, true);
  assert.equal(m.przeniesNajpierw(), true);
  assert.equal(m.przeniesNajpierw(), true);
  assert.equal(okna.length, 1);
  assert.match(okna[0].detail, /Aplikacje.*⌘Q|Applications.*⌘Q/);
  okna[0].zamknij();
  await new Promise(setImmediate);
  m.przeniesNajpierw();
  assert.equal(okna.length, 2);
});

test('z folderu Aplikacje i z kodu: zwykła droga', () => {
  for (const [p, o] of [['/Applications/OpenKamil.app', {}], ['/Volumes/Praca/Electron.app', { spakowana: false }]]) {
    const { m, okna } = wczytaj(p, o);
    assert.equal(m.zObrazu, false);
    assert.equal(m.przeniesNajpierw(), false);
    assert.equal(okna.length, 0);
  }
});
