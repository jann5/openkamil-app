'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const b = require('./blokada-startu');
const { SLOWNIKI } = require('./teksty-aplikacji');

const katalog = (t) => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-blokada-'));
  t.after(() => fs.rmSync(k, { recursive: true, force: true }));
  return k;
};
const zBledem = (kod, gdzie = 'writeSync') => ({ ...fs, [gdzie]: () => { throw Object.assign(new Error(kod), { code: kod }); } });
const MAC = { windows: false };

test('działa druga aplikacja: żadnego okienka, nawet gdy dysk jest pełny', (t) => {
  const k = katalog(t);
  fs.symlinkSync(`Moj-Mac.local-${process.pid}`, path.join(k, 'SingletonLock'));
  assert.equal(b.powod(k, MAC), null);
  assert.equal(b.powod(k, { ...MAC, pliki: zBledem('ENOSPC') }), null);
});

test('pełny dysk: powód brak_miejsca, a po próbie nie zostaje żaden plik', (t) => {
  const k = katalog(t);
  for (const gdzie of ['openSync', 'writeSync', 'fsyncSync']) assert.equal(b.powod(k, { ...MAC, pliki: zBledem('ENOSPC', gdzie) }).klucz, 'brak_miejsca', gdzie);
  assert.equal(b.powod(k, { ...MAC, pliki: zBledem('EDQUOT') }).klucz, 'brak_miejsca');
  assert.deepEqual(fs.readdirSync(k), []);
});

test('blokada po aplikacji, która już nie działa, nie udaje drugiej aplikacji', (t) => {
  const k = katalog(t);
  const { pid } = spawnSync(process.execPath, ['-e', '']);
  fs.symlinkSync(`mac-${pid}`, path.join(k, 'SingletonLock'));
  assert.equal(b.dzialaDruga(k, MAC), false);
  assert.equal(b.powod(k, { ...MAC, pliki: zBledem('ENOSPC') }).klucz, 'brak_miejsca');
});

test('brak prawa zapisu: prawdziwy powód, a nie pełny dysk', { skip: process.platform === 'win32' || process.getuid() === 0 }, (t) => {
  const k = katalog(t);
  fs.chmodSync(k, 0o500);
  try {
    assert.deepEqual(b.powod(k, MAC), { klucz: 'brak_zapisu', kod: 'EACCES', katalog: k });
  } finally {
    fs.chmodSync(k, 0o700);
  }
});

test('zapis działa: nie ma czego zgłaszać', (t) => {
  const k = path.join(katalog(t), 'nowy');
  assert.equal(b.powod(k, MAC), null);
  assert.deepEqual(fs.readdirSync(k), []);
});

test('Windows: otwarty plik lockfile to druga aplikacja', (t) => {
  const k = katalog(t);
  assert.equal(b.dzialaDruga(k, { windows: true }), false);
  fs.writeFileSync(path.join(k, 'lockfile'), '');
  assert.equal(b.dzialaDruga(k, { windows: true }), true);
});

test('okienko mówi powód i co zrobić, po polsku i angielsku', () => {
  for (const [jezyk, { start }] of Object.entries(SLOWNIKI)) {
    const pelny = b.okienko({ klucz: 'brak_miejsca', kod: 'ENOSPC', katalog: '/x' }, start);
    assert.deepEqual([pelny.message, pelny.detail], start.przyczyny.brak_miejsca);
    const detale = ['EACCES', 'EPERM', 'EROFS', 'EIO'].map((kod) => b.okienko({ klucz: 'brak_zapisu', kod, katalog: '/x' }, start).detail);
    assert.equal(new Set(detale).size, 4);
    assert.match(detale[3], /EIO/);
    for (const d of detale) assert.ok(d.endsWith('\n/x') && d.includes(start.przyczyny.brak_zapisu[1]));
    assert.deepEqual(pelny.buttons, [start.sprobuj, start.zamknij]);
    if (jezyk === 'en') assert.doesNotMatch(detale.join(), /[ąćęłńóśźż]/i);
  }
});

test('main.js: bez blokady aplikacja albo znika, albo pokazuje powód, ale nigdy nie uruchamia Kamila', async () => {
  const main = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  const kod = main.match(/if \(!app\.requestSingleInstanceLock\(\)\) \{[\s\S]*?\n}\n/)[0];
  const start = async ({ blokada, powod, klik }) => {
    const slad = [];
    const app = {
      requestSingleInstanceLock: () => blokada, getPath: () => '/x', focus: () => {}, whenReady: async () => {},
      quit: () => slad.push('quit'), relaunch: () => slad.push('relaunch'), exit: () => slad.push('exit'),
    };
    const proces = { exit: () => { slad.push('koniec'); throw new Error('koniec'); } };
    const dialog = { showMessageBox: async () => { slad.push('okienko'); return { response: klik }; } };
    try {
      new Function('app', 'process', 'dialog', 'blokadaStartu', 'console', 'dalej', `${kod}; dalej();`)(
        app, proces, dialog, { powod: () => powod, okienko: () => ({}) }, { error: () => {} }, () => slad.push('kamil'));
    } catch (e) {
      if (e.message !== 'koniec') throw e;
    }
    await new Promise((r) => setTimeout(r, 5));
    return slad;
  };
  const powod = { klucz: 'brak_miejsca', kod: 'ENOSPC' };
  assert.deepEqual(await start({ blokada: true }), ['kamil']);
  assert.deepEqual(await start({ blokada: false, powod: null }), ['quit', 'koniec']);
  assert.deepEqual(await start({ blokada: false, powod, klik: 0 }), ['okienko', 'relaunch', 'exit']);
  assert.deepEqual(await start({ blokada: false, powod, klik: 1 }), ['okienko', 'exit']);
});
