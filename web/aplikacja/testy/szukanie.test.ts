import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';

import { bezZnakow, miejsce, pasujeDo } from '../src/ui/szukanie.ts';
import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';

test('szukanie bez ogonków, bez wielkości liter i w dowolnej kolejności', () => {
  assert.ok(pasujeDo('Zażółć gęślą jaźń', 'ZAZOLC jazn'));
  assert.ok(pasujeDo('Gdynia, faktura 12', 'faktura gdynia'));
  assert.ok(pasujeDo('cokolwiek', '  '));
  assert.ok(!pasujeDo('Gdynia, faktura 12', 'faktura sopot'));
});

test('miejsce trafienia zgadza się z oryginałem', () => {
  const t = '😀 Łódź i Żory: oferta';
  assert.equal(bezZnakow(t).length, t.length);
  assert.equal(t.slice(miejsce(t, 'zory')).startsWith('Żory'), true);
  assert.equal(miejsce(t, 'oferta lodz'), t.indexOf('Łódź'));
  assert.equal(miejsce(t, 'sopot'), -1);
});

/** Druga nazwa stałego zadania: zostaje tylko w słowach dla wyszukiwarki. */
const DRUGA = { pl: /rutyn(?!y: |a: )|automatyzacj(?!e: )/i, en: /routine|automation/i };

for (const [jez, wzor] of Object.entries(DRUGA)) {
  test(`stałe zadanie ma jedną nazwę w oknie (${jez})`, () => {
    const katalog = new URL(`../src/i18n/${jez}/`, import.meta.url);
    for (const plik of readdirSync(katalog)) {
      const kod = readFileSync(new URL(plik, katalog), 'utf8').replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, '');
      for (const linia of kod.split('\n')) {
        const tekst = linia.replace(/slowa: '[^']*'/g, '').replace(/^\s*zaplanowane: '[^']*'/, '');
        const napisy = tekst.match(/'(?:[^'\\]|\\.)*'|`[^`]*`/g) ?? [];
        for (const n of napisy) assert.ok(!wzor.test(n), `${jez}/${plik}: ${n}`);
      }
    }
  });
}

test('obie nazwy prowadzą do Zaplanowanych i do ustawień', () => {
  for (const [slownik, slowa] of [[pl, ['rutyny', 'stale zadania', 'automatyzacje']], [en, ['routines', 'scheduled tasks', 'automations']]] as const) {
    for (const s of slowa) {
      assert.ok(pasujeDo(`${slownik.aplikacja.sekcje.zaplanowane} ${slownik.szukaj.slowaStron.zaplanowane}`, s), s);
      const u = slownik.ustawienia.nav.pozycje.automatyzacje;
      assert.ok(pasujeDo(`${u.nazwa} ${u.slowa}`, s), s);
    }
  }
});
