'use strict';

/* „Otwórz panel” w komunikatorze: most aplikacji pokazuje okno na tym panelu. Test bierze obsługę z przegladarka.js. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const kod = fs.readFileSync(path.join(__dirname, 'przegladarka.js'), 'utf8');
const od = kod.indexOf("case 'POST /ekran': {");
const kawalek = kod.slice(od, kod.indexOf("case 'POST /powiadom'", od));

function pokaz(d, jestOkno = true) {
  const okna = [];
  const naEkran = jestOkno ? (k, co) => okna.push([k, co]) : null;
  const w = new Function('naEkran', 'd', 'res', 'odpowiedz', `switch ('POST /ekran') { ${kawalek} }`)(naEkran, d, null, (_r, _k, o) => o);
  return [w.ok, okna];
}

test('panel z komunikatora otwiera się w oknie', () => {
  assert.deepEqual(pokaz({ strona: 'panele', panel: 7 }), [true, [['ekran-pokaz', { strona: 'panele', panel: 7 }]]]);
});

test('inny ekran, zły numer albo brak okna nic nie pokazuje', () => {
  for (const d of [{ strona: 'sejf', panel: 7 }, { strona: 'panele', panel: 'x' }, { strona: 'panele' }, { strona: 'panele', panel: 0 }]) assert.deepEqual(pokaz(d), [false, []]);
  assert.deepEqual(pokaz({ strona: 'panele', panel: 7 }, false), [false, []]);
});
