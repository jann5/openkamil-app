import assert from 'node:assert/strict';
import { test } from 'node:test';
import { pobieranieZ, postepPobierania } from '../src/app/pobieranie.ts';

test('postęp to procent, a bez znanego rozmiaru megabajty', () => {
  assert.deepEqual(postepPobierania({ pobrano: 86_000_000, rozmiar: 200_000_000 }), { procent: 43, napis: '43%' });
  assert.deepEqual(postepPobierania({ pobrano: 199_999_999, rozmiar: 200_000_000 }), { procent: 99, napis: '99%' });
  assert.deepEqual(postepPobierania({ pobrano: 86_400_000, rozmiar: null }), { procent: null, napis: '86 MB' });
  // Zanim przyjdą dane, nie udajemy zera.
  assert.deepEqual(postepPobierania({ pobrano: 0, rozmiar: null }), { procent: null, napis: '' });
});

test('postęp jest tylko wtedy, gdy program naprawdę się pobiera', () => {
  assert.deepEqual(pobieranieZ({ instalacja: 'trwa', pobrano: 5, rozmiar: 10 }), { pobrano: 5, rozmiar: 10 });
  assert.deepEqual(pobieranieZ({ instalacja: 'trwa' }), { pobrano: 0, rozmiar: null });
  for (const instalacja of ['potrzebna', 'blad', null, undefined]) assert.equal(pobieranieZ({ instalacja }), null);
});
