import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { BARWY, OBECNE, WSZYSTKIE, doZapisu, podpisy, pokazWybor, wybrana } from '../src/app/hasloWPrzegladarce.ts';

const A = { id: 'glowna', nazwa: 'Główna', kolor: 'niebieski' };
const B = { id: 'b'.repeat(32), nazwa: 'Firma B', kolor: 'zielony' };

test('kolory są te same co w oknie przeglądarki', () => {
  const js = readFileSync(new URL('../../../desktop/przegladarki.js', import.meta.url), 'utf8');
  const blok = /const BARWY = \{([^}]+)\}/.exec(js)![1];
  assert.deepEqual(BARWY, Object.fromEntries([...blok.matchAll(/(\w+): '(#\w+)'/g)].map((m) => [m[1], m[2]])));
});

test('wybór widać dopiero przy kilku przeglądarkach albo przy haśle z usuniętej', () => {
  assert.equal(pokazWybor([], [{ przegladarki: ['x'] }]), false); // starsza aplikacja nie podaje listy
  assert.equal(pokazWybor([A], [{ przegladarki: [] }, {}]), false);
  assert.equal(pokazWybor([A], [{ przegladarki: ['usunieta'] }]), true);
  assert.equal(pokazWybor([A, B], []), true);
});

test('podpis: nazwa i kolor, usunięta raz, wszystkie bez podpisu', () => {
  assert.deepEqual(podpisy([], [A, B], 'usunięta'), []);
  assert.deepEqual(podpisy([B.id], [A, B], 'usunięta'), [{ id: B.id, nazwa: 'Firma B', barwa: '#2f9e5b' }]);
  assert.deepEqual(podpisy(['x', 'y'], [A, B], 'usunięta'), [{ id: OBECNE, nazwa: 'usunięta', usunieta: true }]);
});

test('zmiana innych pól nie rusza przypisania, którego nie ma na liście wyboru', () => {
  assert.equal(wybrana([], [A, B]), WSZYSTKIE);
  assert.equal(wybrana([B.id], [A, B]), B.id);
  for (const idy of [['x'], [A.id, B.id]]) assert.equal(doZapisu(wybrana(idy, [A, B])), undefined);
  assert.deepEqual(doZapisu(WSZYSTKIE), []);
  assert.deepEqual(doZapisu(B.id), [B.id]);
});
