'use strict';

/* Kopia uruchomiona z obrazu dysku: link i przyciski kończą się jednym okienkiem z krokiem, bez Ustawień i pytań macOS.
   Moduł potrzebuje Electrona, więc test podstawia mu udawany. */
const assert = require('node:assert/strict');
require('./miejsce-testow');
const fs = require('node:fs');
const Module = require('node:module');
const os = require('node:os');
const path = require('node:path');
const { test } = require('node:test');

function wczytaj(program, { spakowana = true, electron: inne = {} } = {}) {
  const okna = [];
  const electron = {
    app: { isPackaged: spakowana, focus: () => {}, getPath: () => '/nie/ma', getLocale: () => 'pl', getPreferredSystemLanguages: () => ['pl-PL'] },
    dialog: { showMessageBox: (o) => new Promise((ok) => okna.push({ ...o, zamknij: () => ok({ response: 0 }) })) },
    shell: { openExternal: () => assert.fail('Ustawienia') },
    ...inne,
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

/** Uruchomiona aplikacja z danymi w osobnym folderze; przy komputerze nikogo nie ma, więc żadne okienko nie wyskoczy. */
function uruchomiona(t, { zapis = {}, otwiera = async () => {} } = {}) {
  const dane = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-zgody-'));
  t.after(() => fs.rmSync(dane, { recursive: true, force: true }));
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval'] });
  fs.writeFileSync(path.join(dane, 'zgody-maca.json'), JSON.stringify({ wydanie: 7, ...zapis }));
  const ipc = {};
  const { m } = wczytaj('/Applications/OpenKamil.app', {
    electron: {
      app: { isPackaged: true, focus: () => {}, getPath: () => dane, getLocale: () => 'pl', getPreferredSystemLanguages: () => ['pl-PL'], once: () => {} },
      ipcMain: { handle: (k, f) => (ipc[k] = f) },
      powerMonitor: { getSystemIdleState: () => 'locked' },
      shell: { openExternal: otwiera },
    },
  });
  m.wlacz({ ekran: () => true, wyslij: () => {}, pokazOkno: () => {}, foldery: () => [], wydanie: 7, aktualizacja: true });
  const json = (...p) => JSON.parse(fs.readFileSync(path.join(dane, ...p), 'utf8'));
  return { m, prosba: () => json('zgody-maca.json').prosba, przejscie: () => json('dane', 'zgody-przejscie.json') };
}

test('link Kamila: każda zgoda pod swoją nazwą, kilka naraz, a Kamil dostaje „czeka” z tymi samymi nazwami', (t) => {
  const { m, prosba, przejscie } = uruchomiona(t);
  assert.equal(m.zLinku('dostepnosc,dysk,nagrywanie'), true);
  assert.equal(m.zLinku('kalendarz,kontakty,zaproszenia,pliki,nieznana'), true);
  assert.equal(m.zLinku('dysk', true), true);
  assert.deepEqual(prosba(), { zgody: ['sterowanie', 'dysk', 'ekran', 'kalendarz', 'kontakty', 'zaproszenia', 'pliki'], naprawa: ['dysk'] });
  assert.equal(przejscie().stan, 'czeka');
  assert.deepEqual(przejscie().zgody, ['dostepnosc', 'nagrywanie', 'dysk']);
  assert.ok(Math.abs(przejscie().czas - Date.now() / 1000) < 5);
  for (const zly of ['', 'nieznana', 'constructor']) assert.equal(m.zLinku(zly), false, zly);
});

test('ponowne otwarcie w środku włączania: Kamil od startu wie, że ma poczekać, a po dawnym nie czeka', (t) => {
  const zgody = ['dysk', 'ekran'];
  const { przejscie } = uruchomiona(t, { zapis: { wToku: { zgody, kiedy: Date.now() - 60_000 } } });
  assert.deepEqual([przejscie().stan, przejscie().zgody], ['okno', ['nagrywanie', 'dysk']]);
});

test('po dawno przerwanym włączaniu Kamil nie czeka', (t) => {
  const { przejscie } = uruchomiona(t, { zapis: { wToku: { zgody: ['dysk'], kiedy: Date.now() - 60 * 60_000 } } });
  assert.throws(przejscie, { code: 'ENOENT' });
});

test('Ustawienia: wiadomo, czy się otworzyły, a błąd nie przepada', async (t) => {
  const bledy = t.mock.method(console, 'error', () => {});
  assert.equal(await uruchomiona(t).m.otworzUstawienia('x:'), true);
  assert.equal(bledy.mock.callCount(), 0);
  t.mock.timers.reset();
  assert.equal(await uruchomiona(t, { otwiera: () => Promise.reject(new Error('brak programu')) }).m.otworzUstawienia('x:'), false);
  assert.deepEqual(bledy.mock.calls[0].arguments, ['Ustawienia systemowe:', 'brak programu']);
});
