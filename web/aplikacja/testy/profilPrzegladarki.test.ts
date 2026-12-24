import assert from 'node:assert/strict';
import { test } from 'node:test';

import { podsumowanieProfilu } from '../src/app/profilPrzegladarki.ts';

test('„Usuń moje dane” w aplikacji: podsumowanie mówi, że przeglądarka Kamila jest wyczyszczona', () => {
  const w = podsumowanieProfilu({ wyczyszczone: ['ciasteczka', 'dane_stron', 'pamiec'], nie_udalo_sie: [] }, true);
  assert.match(w.dopisek, /ciasteczka, dane stron i pamięć podręczna/);
  assert.deepEqual(w.braki, []);
});

test('nieudany krok czyszczenia trafia do „Nie udało się”, a nie do sukcesu', () => {
  const w = podsumowanieProfilu({ wyczyszczone: ['ciasteczka', 'dane_stron'], nie_udalo_sie: ['pamiec'] }, true);
  assert.equal(w.dopisek, '');
  assert.deepEqual(w.braki, ['pamięć podręczna przeglądarki Kamila']);
  assert.deepEqual(podsumowanieProfilu(null, true).braki, ['przeglądarka Kamila']); // most nie odpowiedział
});

test('na stronie (bez aplikacji) nie ma czego czyścić i nic nie dopisujemy', () => {
  assert.deepEqual(podsumowanieProfilu(null, false), { dopisek: '', braki: [] });
});
