import assert from 'node:assert/strict';
import test from 'node:test';
import { czySpecjalista, doSpecjalisty, idSpecjalisty, wybranySpecjalista } from '../src/app/specjalistaWybor.ts';

test('wiadomość zaczyna się od nazwy wybranego specjalisty', () => {
  assert.equal(doSpecjalisty('sprawdź fakturę', 'Księgowość'), 'Księgowość: sprawdź fakturę');
  assert.equal(doSpecjalisty('sprawdź fakturę', null), 'sprawdź fakturę');
});

test('nazwa wpisana ręcznie nie powtarza się, a sam plik też trafia do specjalisty', () => {
  assert.equal(doSpecjalisty('księgowość: sprawdź', 'Księgowość'), 'księgowość: sprawdź');
  assert.equal(doSpecjalisty('', 'Księgowość'), 'Księgowość:');
});

test('wybór z menu odróżnia się od narzędzi', () => {
  const wybor = [{ id: 'siec' }, { id: idSpecjalisty('Kadry i płace') }];
  assert.equal(wybranySpecjalista(wybor), 'Kadry i płace');
  assert.equal(wybranySpecjalista([{ id: 'siec' }]), null);
  assert.deepEqual(wybor.map(czySpecjalista), [false, true]);
});
