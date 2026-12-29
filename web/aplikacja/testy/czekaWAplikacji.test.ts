import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mowiWiecej, pozycje, tylkoWAplikacji } from '../src/app/czekaWAplikacji.ts';
import { zgody as en } from '../src/i18n/en/zgody.ts';
import { zgody as pl } from '../src/i18n/pl/zgody.ts';

const rozmowa = (id: string, ...szkice: number[]) => ({ id, msgs: [{ kto: 'ty' }, { kto: 'kamil', szkice }] });

test('karta, która dotarła do komunikatora, nie pokazuje się w aplikacji', () => {
  const karty = [{ id: 1, w_komunikatorze: true }, { id: 2, w_komunikatorze: false }, { id: 3 }];
  assert.deepEqual(tylkoWAplikacji(karty).map((k) => k.id), [2, 3]);
});

test('karty z jednej rozmowy otwierają tę rozmowę, a karta bez rozmowy nie ginie', () => {
  assert.deepEqual(pozycje([1, 2, 3, 4], [rozmowa('a', 1, 3), rozmowa('b', 4)]), [
    { rozmowa: 'a', karty: [1, 3] },
    { rozmowa: undefined, karty: [2] },
    { rozmowa: 'b', karty: [4] },
  ]);
  assert.deepEqual(pozycje([5, 6], []), [{ rozmowa: undefined, karty: [5] }, { rozmowa: undefined, karty: [6] }]);
  assert.deepEqual(pozycje([], [rozmowa('a', 1)]), []);
});

test('zdanie odmienia się przez liczby', () => {
  const zdania = { 1: '1 rzecz czeka', 2: '2 rzeczy czekają', 4: '4 rzeczy czekają', 5: '5 rzeczy czeka', 12: '12 rzeczy czeka', 21: '21 rzeczy czeka', 22: '22 rzeczy czekają', 112: '112 rzeczy czeka' };
  for (const [n, z] of Object.entries(zdania)) assert.equal(pl.czekaNaDecyzje(Number(n)), `${z} na Twoją decyzję`);
  assert.equal(en.czekaNaDecyzje(1), '1 thing is waiting for your decision');
  assert.equal(en.czekaNaDecyzje(3), '3 things are waiting for your decision');
});

test('karta nie powtarza tytułu, ale kwota i odbiorca zostają', () => {
  assert.equal(mowiWiecej('Wpis na #zespol-przyklad', 'Wysłać ten wpis na #zespol-przyklad?'), false);
  assert.equal(mowiWiecej('Zapłacić 120 zł firmie Lipa', 'Zapłacić 120 zł firmie Lipa'), false);
  assert.equal(mowiWiecej('Płatność 120 zł dla Lipa', 'Zapłacić fakturę?'), true);
  assert.equal(mowiWiecej('Zapłacić 1200 zł', 'Zapłacić 120 zł?'), true);
});
