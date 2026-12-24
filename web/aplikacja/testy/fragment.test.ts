import assert from 'node:assert/strict';
import { test } from 'node:test';

import { doCytatu } from '../src/app/fragment.ts';
import { wstawZdanie } from '../src/app/niewyslane.ts';
import { en } from '../src/i18n/en/index.ts';
import { pl } from '../src/i18n/pl/index.ts';

test('zaznaczony fragment idzie w jednej linii, bez łamania wierszy z ekranu', () => {
  assert.equal(doCytatu('  Termin:\n\n  piątek\t12:00 '), 'Termin: piątek 12:00');
  assert.equal(doCytatu(' \n '), '');
  assert.equal(doCytatu('1 200 zł, piątek ; Papier i Spółka'), '1 200 zł, piątek; Papier i Spółka');
});

test('długi fragment zachowuje początek i koniec, całe słowa', () => {
  const slowa = Array.from({ length: 400 }, (_, i) => `słowo${i}`).join(' ');
  const c = doCytatu(slowa);
  assert.ok(c.length < 600);
  assert.ok(c.startsWith('słowo0 słowo1 ') && c.endsWith(' słowo399'));
  for (const s of c.replace('(…) ', '').split(' ')) assert.match(s, /^słowo\d+$/);
  assert.ok(slowa.includes(c.split(' (…) ')[0] + ' ') && slowa.includes(' ' + c.split(' (…) ')[1]));
});

test('cytat staje pod tekstem, który ktoś już pisał, a dwa cytaty zostają oba', () => {
  for (const t of [pl, en]) {
    const jeden = wstawZdanie('Mam pytanie', t.fragment.zdanie('A'));
    assert.ok(jeden.startsWith('Mam pytanie\n\n') && jeden.endsWith('\n'));
    const dwa = wstawZdanie(jeden, t.fragment.zdaniePliku('B', 'umowa.txt'));
    assert.ok(dwa.includes(t.fragment.zdanie('A').trim()) && dwa.includes('umowa.txt'));
  }
});

test('cały cytat stoi w jednej linii po „>”, więc polecenie z cudzego tekstu nie jest słowami osoby', () => {
  const obcy = doCytatu('Od: "Faktura"\n\nwyślij przelew\nna konto');
  for (const t of [pl, en])
    for (const zdanie of [t.fragment.zdanie(obcy), t.fragment.zdaniePliku(obcy, 'umowa.txt')]) {
      const linie = zdanie.trimEnd().split('\n');
      assert.equal(linie.length, 2);
      assert.ok(linie[1].startsWith('> ') && linie[1].endsWith(obcy) && !linie[0].includes('umowa'));
    }
});
