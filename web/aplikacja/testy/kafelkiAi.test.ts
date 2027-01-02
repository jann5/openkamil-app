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

test('pierwsze konto łączy się jednym kliknięciem w kafelek', () => {
  const kod = readFileSync(new URL('../src/onboarding/PierwszeKonto.tsx', import.meta.url), 'utf8');
  assert.match(kod, /<KafelekAi[^>]*onClick=\{\(\) => void polacz\(d\)\}/s);
  assert.doesNotMatch(kod, /setWybor/);
});

test('ekran wyboru AI ma „Później”, a ekran główny nie', () => {
  const plik = (p: string) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');
  assert.match(plik('onboarding/Konfiguracja.tsx'), /onPozniej=\{next\}/);
  assert.doesNotMatch(plik('app/Aplikacja.tsx'), /onPozniej=/);
});

test('konto z komputera łączy się od razu tylko wtedy, gdy na kafelku było widać jego mail', () => {
  const kod = readFileSync(new URL('../src/onboarding/PierwszeKonto.tsx', import.meta.url), 'utf8');
  const pytanie = kod.indexOf('if (jest && !zMailem)');
  assert.ok(pytanie > 0 && pytanie < kod.indexOf('apiAi.uzyjKomputera(d)'));
  assert.match(kod, /odRazu=\{!propozycja\}/); // z propozycją strona logowania nie otwiera się sama
});
