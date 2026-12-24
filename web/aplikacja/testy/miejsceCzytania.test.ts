import assert from 'node:assert/strict';
import { test } from 'node:test';

import { doOstatniego, poObrazie, przyDole, wpisNaGorze } from '../src/app/miejsceCzytania.ts';

test('krótka odpowiedź: rozmowa stoi na końcu', () => {
  assert.equal(doOstatniego({ gora: 0, okno: 600, calosc: 2000 }, 1850), 1400);
});

test('odpowiedź dłuższa niż okno: zaczyna się od początku, z odrobiną miejsca nad nią', () => {
  assert.equal(doOstatniego({ gora: 0, okno: 600, calosc: 4000 }, 1000), 984);
});

test('rozmowa krótsza niż okno nie ma czego przewijać', () => {
  assert.equal(doOstatniego({ gora: 0, okno: 600, calosc: 400 }, 200), 0);
  assert.equal(przyDole({ gora: 0, okno: 600, calosc: 400 }), true);
});

test('zapamiętane miejsce to wpis i kawałek, nie piksele od góry', () => {
  assert.deepEqual(wpisNaGorze([20, 100, 900, 1500], 950), { wpis: 2, ile: 50 });
  assert.deepEqual(wpisNaGorze([20, 100], 0), { wpis: 0, ile: 0 });
  assert.deepEqual(wpisNaGorze([], 40), { wpis: 0, ile: 40 });
});

test('wczytany obraz: widać go w całości, a czytany koniec i początek długiej odpowiedzi nie uciekają', () => {
  assert.equal(poObrazie({ gora: 1400, okno: 600, calosc: 2360 }, 1850), 1760);
  assert.equal(poObrazie({ gora: 984, okno: 600, calosc: 4000 }, 1000), 984);
  assert.equal(poObrazie({ gora: 3000, okno: 600, calosc: 3960 }, 1000), 3360);
});
