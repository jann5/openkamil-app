'use strict';

/* Kliknięte powiadomienie otwiera rozmowę, o której mówiło. Obsługa jest w main.js (Electron), więc test bierze ją stamtąd. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
const od = kod.indexOf('const powiadomienia = new Set();');
const kawalek = kod.slice(od, kod.indexOf('\n});\n', od) + 5);

function uruchom(zOkna = true) {
  const s = { pokazane: [], doEkranu: [], okno: 0 };
  let obsluga;
  class Notification {
    static isSupported() { return true; }
    constructor(o) { this.o = o; this.f = {}; }
    on(co, f) { this.f[co] = f; }
    show() { s.pokazane.push(this); }
  }
  const zbior = new Function('ipcMain', 'zOkna', 'Notification', 'doEkranu', 'pokazOkno', `${kawalek}; return powiadomienia;`)(
    { on: (_k, f) => (obsluga = f) }, () => zOkna, Notification, (k, d) => s.doEkranu.push([k, d]), () => s.okno++,
  );
  return { s, zbior, powiadom: (d) => obsluga({}, d) };
}

test('kliknięcie wraca do ekranu z rozmową, o której mówiło powiadomienie', () => {
  const { s, zbior, powiadom } = uruchom();
  powiadom({ tytul: 'Gotowe: Oferta', tekst: 'Oferta jest w plikach.', zlecenie: 'z7' });
  assert.deepEqual(s.pokazane[0].o, { title: 'Gotowe: Oferta', body: 'Oferta jest w plikach.' });
  assert.equal(zbior.size, 1); // trzymane, żeby kliknięcie zadziałało także po długim czasie
  s.pokazane[0].f.click();
  assert.deepEqual(s.doEkranu, [['zlecenie-otworz', { zlecenie: 'z7' }]]);
  assert.equal(zbior.size, 0);
});

test('bez rozmowy kliknięcie pokazuje samo okno', () => {
  const { s, powiadom } = uruchom();
  powiadom({ tytul: 'Kamil', tekst: 'x', zlecenie: { a: 1 } });
  s.pokazane[0].f.click();
  assert.equal(s.okno, 1);
  assert.deepEqual(s.doEkranu, []);
});

test('obca strona nie pokaże powiadomienia, a nieklikane się nie zbierają', () => {
  const obca = uruchom(false);
  obca.powiadom({ tytul: 'x' });
  assert.equal(obca.s.pokazane.length, 0);
  const { s, zbior, powiadom } = uruchom();
  for (let i = 0; i < 70; i++) powiadom({ tytul: 't', zlecenie: `z${i}` });
  assert.equal(zbior.size, 50);
  s.pokazane.at(-1).f.close();
  assert.equal(zbior.size, 49);
});
