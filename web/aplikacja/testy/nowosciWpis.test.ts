import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { opisWpisu, type Wpis } from '../src/app/nowosciWpis.ts';

const en = { nowe: ['new'], ulepszone: ['better'] };
const wpis: Wpis = { id: 'a', data: '2026-12-22', nowe: ['nowe'], ulepszone: ['lepsze'], en };

test('polskie okno: polski opis, także gdy jest angielski', () => {
  assert.deepEqual(opisWpisu(wpis, 'pl').nowe, ['nowe']);
});

test('angielskie okno: angielski opis', () => {
  assert.deepEqual(opisWpisu(wpis, 'en'), en);
});

test('angielskie okno bez en: polski opis', () => {
  assert.deepEqual(opisWpisu({ id: 'b', nowe: ['nowe'] }, 'en').nowe, ['nowe']);
});

test('angielskie okno z zepsutym albo pustym en: polski opis', () => {
  for (const zle of [null, 'tekst', 7, [], {}, { nowe: [] }, { nowe: 'new' }, { nowe: ['new', 1] }, { nowe: ['new'], ulepszone: {} }]) {
    assert.deepEqual(opisWpisu({ ...wpis, en: zle } as unknown as Wpis, 'en').nowe, ['nowe'], JSON.stringify(zle));
  }
});

test('najnowszy wpis w pliku ma opis w obu językach', () => {
  const [w] = JSON.parse(readFileSync(new URL('../../../desktop/nowosci.json', import.meta.url), 'utf8')) as Wpis[];
  assert.notDeepEqual(opisWpisu(w, 'en').nowe, opisWpisu(w, 'pl').nowe);
});
