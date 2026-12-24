import assert from 'node:assert/strict';
import { test } from 'node:test';

import { kawalkiTrafienia } from '../src/app/szukanieWDokumencie.ts';
import { ktoreNajblizej, tekstDoSzukania, trafienia, znajdz } from '../src/app/szukaneWRozmowie.ts';

const rozmowa = ['Porównaj oferty', 'Żuraw kosztuje 180 zł, a żuraw duży 240 zł.', 'Który żuraw jest tańszy?'];

test('prowadzi do pierwszego wpisu z całym szukanym tekstem i zaznacza wszystkie jego miejsca', () => {
  assert.deepEqual(znajdz(rozmowa, ' zuraw '), { wpis: 1, miejsca: [[0, 5], [25, 30]] });
  assert.deepEqual(znajdz(rozmowa, 'ŻURAW JEST'), { wpis: 2, miejsca: [[6, 16]] });
});

test('słowa rozrzucone po wpisie: ten, który ma wszystkie', () => {
  assert.deepEqual(znajdz(rozmowa, 'tańszy żuraw'), { wpis: 2, miejsca: [[6, 11], [17, 23]] });
});

test('trafienie tylko w tytule albo puste szukanie: nie ma dokąd przewinąć', () => {
  assert.equal(znajdz(rozmowa, 'zestawienie'), null);
  assert.equal(znajdz(rozmowa, '  '), null);
});

test('„Znajdź”: każde miejsce po kolei, bez względu na wielkość liter, ogonki i twardą spację w kwocie', () => {
  const teksty = ['Żuraw za 1\u00a0200 zł', 'nic', 'żuraw i ŻURAW'].map(tekstDoSzukania);
  assert.deepEqual(trafienia(teksty, 'zuraw'), [
    { wpis: 0, miejsce: [0, 5] },
    { wpis: 2, miejsce: [0, 5] },
    { wpis: 2, miejsce: [8, 13] },
  ]);
  assert.deepEqual(trafienia(teksty, '1 200'), [{ wpis: 0, miejsce: [9, 14] }]);
  assert.deepEqual(trafienia(teksty, '  '), []);
});

test('„Znajdź” zaczyna od tego, co widać, a gdy niżej nic nie ma, wraca do ostatniego wyżej', () => {
  assert.equal(ktoreNajblizej([10, 200, 900], 150), 1);
  assert.equal(ktoreNajblizej([10, 200, 900], 1000), 2);
  assert.equal(ktoreNajblizej([], 0), 0);
});

test('trafienie rozcięte na kawałki: każdy kawałek dostaje swoją część', () => {
  // „Umo|wa naj|mu” i szukane „wa najm”
  assert.deepEqual(kawalkiTrafienia([3, 6, 2], [2, 10]), [[0, 2, 3], [1, 0, 6], [2, 0, 1]]);
  assert.deepEqual(kawalkiTrafienia([3, 6, 2], [4, 6]), [[1, 1, 3]]);
  assert.deepEqual(kawalkiTrafienia([3, 0, 2], [3, 5]), [[2, 0, 2]]);
});
