import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { najgorszy, opisSkrzynki, uslugaSkrzynki } from '../src/app/opisStanu.ts';
import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';

test('każdy zepsuty stan mówi, co zrobić, i ma przycisk, a działający nie zawraca głowy', () => {
  assert.deepEqual(
    [opisSkrzynki({ czyta: true, wysyla: true, krok: null }), opisSkrzynki('sprawdzam')].map((x) => [x.znak, x.naprawa]),
    [['dziala', null], ['sprawdzam', null]],
  );
  for (const czyta of [true, false])
    for (const krok of ['zaloguj', 'wlacz', 'poczekaj', null] as const) {
      const o = opisSkrzynki({ czyta, wysyla: false, krok });
      assert.equal(o.znak, czyta ? 'czesciowo' : 'nie');
      assert.equal(o.naprawa, krok === 'zaloguj' ? 'zaloguj' : 'sprawdz');
      assert.ok(o.zdanie);
    }
});

test('wyłączony dostęp nie każe się logować, a nieznany kłopot mówi swoimi słowami', () => {
  const wlacz = opisSkrzynki({ czyta: true, wysyla: false, krok: 'wlacz', blad: 'długi powód z serwera' });
  assert.equal(wlacz.naprawa, 'sprawdz');
  assert.notEqual(wlacz.zdanie, opisSkrzynki({ czyta: true, wysyla: false, krok: 'poczekaj' }).zdanie);
  assert.equal(opisSkrzynki({ czyta: false, wysyla: false, krok: null, blad: 'Skrzynka została usunięta.' }).zdanie, 'Skrzynka została usunięta.');
});

test('nieudane sprawdzenie to nie „działa” ani „nie działa”', () => {
  assert.equal(opisSkrzynki(null).znak, 'podlaczone');
  assert.equal(opisSkrzynki(null).naprawa, 'sprawdz');
});

test('przy kilku kontach widać to, które potrzebuje człowieka', () => {
  assert.equal(najgorszy(['dziala', 'nie', 'sprawdzam']), 'nie');
  assert.equal(najgorszy(['dziala', 'dziala']), 'dziala');
  assert.equal(najgorszy([]), null);
  assert.equal(uslugaSkrzynki({ auth: 'haslo', imap_host: 'imap.firma.pl' }), null);
});

test('stany i ekran poczty mówią bez skrótów technicznych', () => {
  const proste = (o: unknown): string[] => (typeof o === 'string' ? [o] : o && typeof o === 'object' ? Object.values(o).flatMap(proste) : []);
  for (const s of [pl, en]) {
    const { przykladImap, przykladSmtp, ...poczta } = s.poczta; // przykłady adresów w polach, nie zdania
    assert.ok(przykladImap && przykladSmtp);
    for (const t of proste([poczta, s.email])) assert.doesNotMatch(t, /\b(IMAP|SMTP|OAuth|token)\b/, t);
  }
  // Człowiek nie wybiera serwera z listy: Kamil znajduje go sam z adresu.
  for (const p of ['Poczta', 'Email']) assert.doesNotMatch(readFileSync(new URL(`../src/app/${p}.tsx`, import.meta.url), 'utf8'), /imap\.\$\{|imap\.wp\.pl/);
});
