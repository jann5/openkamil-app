import assert from 'node:assert/strict';
import { test } from 'node:test';

import { coObserwuje, gotoweDoObserwowania } from '../src/app/obserwuj.ts';
import { slownik } from '../src/i18n/index.ts';

test('co Kamil obserwuje, w słowach dla człowieka', () => {
  assert.equal(coObserwuje({ rodzaj: 'strona', adres: 'https://www.sklep.example/cennik/' }), 'sklep.example/cennik');
  assert.equal(coObserwuje({ rodzaj: 'plik', sciezka: '/Users/anna/Dokumenty/raport.xlsx' }), 'raport.xlsx');
  assert.equal(coObserwuje({ rodzaj: 'plik', sciezka: '/Users/anna/Faktury/' }), 'Faktury');
  assert.equal(coObserwuje({ rodzaj: 'poczta', od: 'anna@firma.pl', temat: 'faktura' }), 'Mail od anna@firma.pl, temat: faktura');
  assert.equal(coObserwuje({ rodzaj: 'poczta', od: null, temat: 'faktura' }), 'Mail, temat: faktura');
  assert.equal(coObserwuje({ rodzaj: 'poczta' }), 'Każdy nowy mail');
});

test('bez adresu albo ścieżki przycisk „Obserwuj” czeka, mail może być każdy', () => {
  assert.equal(gotoweDoObserwowania({ rodzaj: 'strona', adres: ' ' }), false);
  assert.equal(gotoweDoObserwowania({ rodzaj: 'plik', sciezka: '' }), false);
  assert.equal(gotoweDoObserwowania({ rodzaj: 'poczta' }), true);
});

test('pory w obu językach stoją w tej samej kolejności, bo serwer dostaje polską o tym samym numerze', () => {
  assert.equal(slownik('en').zaplanowane.obserwuje.jakCzesto.length, slownik('pl').zaplanowane.obserwuje.jakCzesto.length);
});
