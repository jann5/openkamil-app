import assert from 'node:assert/strict';
import { test } from 'node:test';

import { czynnosc, krokiPracy, liniePracy, tekstCzynnosci } from '../src/app/czynnosci.ts';

const SIEC = { pl: 'Szukam w sieci', en: 'Searching the web', szczegol: 'ceny paneli' };
const OGOLNE = ['Czytam zlecenie', 'Kamil pracuje na Twoim komputerze'];

test('czynność w języku okna, z tym, czego dotyczy', () => {
  assert.equal(tekstCzynnosci(SIEC, 'pl'), 'Szukam w sieci: ceny paneli');
  assert.equal(tekstCzynnosci({ ...SIEC, szczegol: '' }, 'en'), 'Searching the web');
  assert.equal(czynnosc(null), null);
  assert.equal(czynnosc({ pl: 'Czytam' }), null);
  assert.deepEqual(czynnosc({ pl: 'Czytam', en: 'Reading' }), { pl: 'Czytam', en: 'Reading', szczegol: '' });
});

test('bez zdania Kamila widać czynność, a zdanie Kamila zostaje na górze', () => {
  assert.deepEqual(liniePracy('Czytam zlecenie', '', OGOLNE), { glowna: 'Czytam zlecenie', drobna: '' });
  assert.deepEqual(liniePracy('', '', OGOLNE), { glowna: 'Czytam zlecenie', drobna: '' });
  assert.deepEqual(liniePracy('Czytam zlecenie', 'Czytam plik: a.pdf', OGOLNE), { glowna: 'Czytam plik: a.pdf', drobna: '' });
  assert.deepEqual(liniePracy('Robię arkusz.', 'Liczę', OGOLNE), { glowna: 'Robię arkusz.', drobna: 'Liczę' });
  // Z planem zostaje sama jego linia: opis czynności mógłby jej przeczyć.
  assert.deepEqual(liniePracy('📋 Zrobione 3 z 5. Teraz: Łódź', 'Składam wyniki w całość', OGOLNE), { glowna: '📋 Zrobione 3 z 5. Teraz: Łódź', drobna: '' });
});

test('po pracy: zdania Kamila albo to, co robił, bez powtórek', () => {
  assert.deepEqual(krokiPracy({ kroki: ['Gotowe.'], czynnosci: [SIEC] }, 'pl'), ['Gotowe.']);
  assert.deepEqual(krokiPracy({ kroki: [], czynnosci: [SIEC, SIEC] }, 'pl'), ['Szukam w sieci: ceny paneli']);
  assert.deepEqual(krokiPracy({ kroki: [] }, 'pl'), []);
});

test('praca w częściach: ile już gotowych, a po pracy bez licznika', () => {
  const c = czynnosc({ ...SIEC, czesci: [2, 5] });
  assert.ok(c);
  assert.equal(tekstCzynnosci(c, 'pl'), 'Szukam w sieci (gotowe 2 z 5 części): ceny paneli');
  assert.equal(tekstCzynnosci({ ...c, szczegol: '' }, 'en'), 'Searching the web (2 of 5 parts done)');
  assert.equal(czynnosc({ ...SIEC, czesci: ['2', null] })?.czesci, undefined);
  assert.deepEqual(krokiPracy({ kroki: [], czynnosci: [SIEC, c] }, 'pl'), ['Szukam w sieci: ceny paneli']);
});
