import assert from 'node:assert/strict';
import { statSync } from 'node:fs';
import { test } from 'node:test';
import { wolnoSieRuszac } from '../src/maskotka/ruch.ts';

const plik = (n: string) => statSync(new URL(`../src/assets/kamil/${n}`, import.meta.url)).size;

test('Kamil rusza się tylko tam, gdzie nie przeszkodzi', () => {
  const k = { bezRuchu: false, ukryte: false };
  assert.equal(wolnoSieRuszac({ ...k, pamiecGb: 8, rdzenie: 8 }), true);
  assert.equal(wolnoSieRuszac(k), true);
  assert.equal(wolnoSieRuszac({ ...k, bezRuchu: true }), false);
  assert.equal(wolnoSieRuszac({ ...k, ukryte: true }), false);
  assert.equal(wolnoSieRuszac({ ...k, pamiecGb: 4, rdzenie: 8 }), false);
  assert.equal(wolnoSieRuszac({ ...k, pamiecGb: 8, rdzenie: 2 }), false);
});

test('obrazki Kamila mieszczą się w limicie wagi', () => {
  assert.ok(plik('spokoj.webp') <= 15 * 1024);
  assert.ok(plik('macha.webp') <= 600 * 1024);
});
