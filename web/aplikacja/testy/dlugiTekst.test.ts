import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { doZwiniecia, MAX_WIADOMOSC, MAX_ZADANIE, plikZTekstu } from '../src/app/dlugiTekst.ts';

const stala = (plik: string, nazwa: string) =>
  Number(new RegExp(`^${nazwa} = ([\\d_]+)`, 'm').exec(readFileSync(new URL(`../../../src/openkamil/${plik}`, import.meta.url), 'utf8'))?.[1].replaceAll('_', ''));

test('okno nie wysyła więcej, niż serwer przyjmie', () => {
  assert.ok(MAX_WIADOMOSC + 5000 <= stala('dlugie.py', 'MAX_WIADOMOSC'));
  assert.equal(MAX_ZADANIE, stala('rutyny_api.py', 'MAX_ZADANIE'));
});

test('zwija się dopiero naprawdę długa wiadomość', () => {
  assert.equal(doZwiniecia('Zrób raport'), false);
  assert.equal(doZwiniecia(Array(20).fill('punkt').join('\n')), false);
  assert.equal(doZwiniecia(Array(21).fill('punkt').join('\n')), true);
  assert.equal(doZwiniecia('a'.repeat(1501)), true);
});

test('długi tekst w pliku jest cały i ma nazwę z datą', async () => {
  const tekst = 'Zażółć gęślą jaźń\n'.repeat(9000);
  const f = plikZTekstu(tekst, 'Długi tekst', new Date(2026, 11, 22, 9, 5, 7));
  assert.equal(f.name, 'Długi tekst 2026-12-22 09.05.07.txt');
  assert.equal(await f.text(), tekst);
});
