'use strict';

/* Link openkamil://… z karty Kamila na czacie. Obsługa jest w main.js (Electron), więc test bierze ją stamtąd. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
const od = kod.indexOf('const EKRANY_Z_LINKU');
const kawalek = kod.slice(od, kod.indexOf('\n}\n', od) + 3);

function otworz(adres) {
  const co = [];
  const nic = () => {};
  new Function('pokazOkno', 'doEkranu', 'most', 'przegladarka', 'sejf', 'przekaznik', 'uiPrzekaznika', 'dane', 'zaproszenie', 'zgodyMaca', `${kawalek}; return obsluzAdres;`)(
    () => co.push('okno'), (k, d) => co.push([k, d]), true, { pokaz: nic }, { pokaz: () => co.push('hasla') }, { polacz: nic }, null, nic, { przyjmij: () => false },
    { zLinku: (z) => ['dostepnosc', 'nagrywanie'].includes(z) && Boolean(co.push(['zgoda', z])) },
  )(adres);
  return co;
}

test('„Połącz…” na karcie otwiera ekran, na którym podłącza się usługę', () => {
  for (const strona of ['poczta', 'wiedza', 'aplikacje']) assert.deepEqual(otworz(`openkamil://ekran?strona=${strona}`), [['ekran-pokaz', { strona }]]);
});

test('obcy ekran w linku pokazuje samo okno', () => {
  for (const s of ['?strona=uprawnienia', '?strona=', '', '?strona=constructor']) assert.deepEqual(otworz(`openkamil://ekran${s}`), ['okno']);
});

test('pozostałe linki działają jak dotąd', () => {
  assert.deepEqual(otworz('openkamil://hasla'), ['hasla']);
  assert.deepEqual(otworz('openkamil://otworz'), ['okno']);
  assert.deepEqual(otworz('to nie adres'), []);
});

test('brak zgody macOS w trakcie pracy otwiera okienko z ikoną, a nieznana zgoda samo okno', () => {
  assert.deepEqual(otworz('openkamil://zgoda?co=dostepnosc'), [['zgoda', 'dostepnosc']]);
  for (const z of ['', '?co=', '?co=kamera']) assert.deepEqual(otworz(`openkamil://zgoda${z}`), ['okno']);
});
