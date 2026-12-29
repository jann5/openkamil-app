'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { doUspienia, limitStron, CZASY } = require('./usypianie');

const MIN = 60 * 1000;
const TERAZ = 100 * MIN;
const karta = (id, minutTemu, wiecej = {}) => ({ id, uzyta: TERAZ - minutTemu * MIN, zajeta: false, spi: false, ...wiecej });

test('po kwadransie bez użycia karta zasypia, świeża zostaje', () => {
  assert.deepStrictEqual(doUspienia([karta('a', 15), karta('b', 14)], TERAZ), ['a']);
});

test('gdy wczytanych jest dużo, najdawniej używane zasypiają szybciej', () => {
  const karty = [karta('a', 1), karta('b', 9), karta('c', 6), karta('d', 7), karta('e', 8)];
  assert.deepStrictEqual(doUspienia(karty, TERAZ), ['b', 'e']);
  assert.strictEqual(CZASY.naraz, 3);
});

test('krótko nieużywane zostają, choćby było ich dużo', () => {
  assert.deepStrictEqual(doUspienia([1, 2, 3, 4, 4, 4].map((m, i) => karta(`k${i}`, m)), TERAZ), []);
});

test('zajęta karta nie zasypia, a śpiąca się nie liczy', () => {
  const karty = [karta('a', 90, { zajeta: true }), karta('b', 90, { spi: true }), karta('c', 6), karta('d', 6), karta('e', 6)];
  assert.deepStrictEqual(doUspienia(karty, TERAZ), []);
});

// Czytane przez Kamila przy porównaniu: każda po 200 MB, podane od najstarszej, czas w sekundach.
const kamila = (id, sekundTemu, wiecej = {}) => ({ ...karta(id, sekundTemu / 60), kamila: true, ruszana: false, mb: 200, ...wiecej });
const szesc = () => [60, 50, 40, 30, 20, 5].map((s, i) => kamila(`k${i}`, s));

test('ponad limitem pamięci zasypia tyle przeczytanych kart Kamila, ile trzeba, od najstarszej', () => {
  assert.deepStrictEqual(doUspienia(szesc(), TERAZ, CZASY, { zajete: 1200, limit: 1200 }), []);
  assert.deepStrictEqual(doUspienia(szesc(), TERAZ, CZASY, { zajete: 1200, limit: 900 }), ['k0', 'k1']);
  assert.deepStrictEqual(doUspienia(szesc(), TERAZ, CZASY, { zajete: 1200, limit: 1 }), ['k0', 'k1', 'k2']); // trzy ostatnie zostają
  assert.deepStrictEqual(doUspienia(szesc().map((k) => ({ ...k, uzyta: TERAZ - 5000 })), TERAZ, CZASY, { zajete: 1200, limit: 1 }), []);
});

test('karta człowieka i karta, na której Kamil klikał, nie płacą za ciasnotę', () => {
  const karty = szesc();
  karty[0].kamila = false;
  karty[1].ruszana = true;
  karty[2].zajeta = true;
  assert.deepStrictEqual(doUspienia(karty, TERAZ, CZASY, { zajete: 1200, limit: 1 }), []);
  karty[1].uzyta = TERAZ - 3 * MIN; // klikana dopiero po dwóch minutach
  assert.deepStrictEqual(doUspienia(karty, TERAZ, CZASY, { zajete: 1200, limit: 1 }), ['k1']);
});

test('po pracy zasypiają wszystkie przeczytane karty Kamila, także gdy pamięci jest dość', () => {
  const karty = szesc();
  karty[1].kamila = false;
  karty[2].ruszana = true;
  const po = (s) => doUspienia(karty, TERAZ + s * 1000, CZASY, { zajete: 1200, limit: 3000, poPracy: true });
  assert.deepStrictEqual(po(0), ['k0']);
  assert.deepStrictEqual(po(60), ['k0', 'k3', 'k4', 'k5']);
});

test('limit stron rośnie z pamięcią komputera', () => {
  assert.deepStrictEqual([4096, 8192, 16384, 65536].map(limitStron), [700, 819, 1638, 3200]);
});
