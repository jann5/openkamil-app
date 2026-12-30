import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { kreator as kreatorEn } from '../src/i18n/en/kreator.ts';
import { serwer as serwerEn } from '../src/i18n/en/serwer.ts';
import { kreator as kreatorPl } from '../src/i18n/pl/kreator.ts';
import { serwer as serwerPl } from '../src/i18n/pl/serwer.ts';

test('zdanie o koncie AI po polsku i po angielsku', () => {
  assert.equal(serwerPl.wybor.kontoAi, 'Potrzebne własne konto AI.');
  assert.equal(serwerEn.wybor.kontoAi, 'You need your own AI account.');
});

test('kafelki AI nie mają osobnych opisów planów', () => {
  for (const k of [kreatorPl, kreatorEn]) {
    for (const sekcja of [k.ai, k.pierwsze]) assert.deepEqual(Object.keys(sekcja).filter((n) => n.startsWith('sub')), []);
  }
});

test('zdanie stoi raz na każdym ekranie wyboru AI', () => {
  for (const p of ['PierwszeKonto.tsx', 'Konfiguracja.tsx']) {
    const kod = readFileSync(new URL(`../src/onboarding/${p}`, import.meta.url), 'utf8');
    assert.equal(kod.split('<PotrzebneKonto').length - 1, 1, p);
  }
});
