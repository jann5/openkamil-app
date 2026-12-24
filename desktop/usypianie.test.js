'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { doUspienia, CZASY } = require('./usypianie');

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
