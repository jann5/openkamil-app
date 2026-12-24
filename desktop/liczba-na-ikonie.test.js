'use strict';

/* Liczba na ikonie: ile rzeczy czeka na człowieka. Obsługa jest w main.js (Electron), więc test bierze ją stamtąd. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
const od = kod.indexOf('let ileCzeka = 0;');
const kawalek = kod.slice(od, kod.indexOf('\n});\n', od) + 5);

test('liczba z okna aplikacji trafia na ikonę raz, a zła wartość ją zdejmuje', () => {
  const s = { ikona: [], menu: 0, zOkna: true };
  let daj;
  new Function('ipcMain', 'zOkna', 'app', 'odswiezMenu', kawalek)(
    { on: (_k, f) => (daj = (n) => f({}, n)) }, () => s.zOkna, { setBadgeCount: (n) => s.ikona.push(n) }, () => s.menu++,
  );
  for (const n of [2, 2, 3]) daj(n);
  s.zOkna = false;
  daj(9); // inna strona nie zmienia liczby
  s.zOkna = true;
  for (const n of ['5', -1, 0]) daj(n);
  assert.deepEqual([s.ikona, s.menu], [[2, 3, 0], 3]);
});
