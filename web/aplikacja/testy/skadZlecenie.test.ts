import assert from 'node:assert/strict';
import { test } from 'node:test';

import { bezStaregoDzis, opisSkad } from '../src/app/skadZlecenie.ts';

const dzis = new Date(2026, 11, 22, 9, 0);
const wczoraj = new Date(2026, 11, 21, 14, 5).getTime();

test('dzień w podpisie liczy się przy wyświetlaniu, więc „dziś” nie zostaje na zawsze', () => {
  const z = { kanal: 'aplikacja', skad: 'Z aplikacji, dziś', powstalo: wczoraj };
  assert.equal(opisSkad(z, new Date(2026, 11, 21, 18, 0)), 'Z aplikacji, dziś, 14:05');
  assert.equal(opisSkad(z, dzis), 'Z aplikacji, wczoraj');
  assert.equal(opisSkad(z, new Date(2027, 0, 9)), 'Z aplikacji, 21 grudnia 2026');
});

test('to samo dla każdego źródła, także po zmianie języka okna', () => {
  assert.equal(opisSkad({ kanal: 'slack', skad: 'Szkic ze Slacka, dziś', powstalo: wczoraj }, dzis), 'Szkic ze Slacka, wczoraj');
  assert.equal(opisSkad({ kanal: 'rutyna', skad: 'Stałe zadanie, dziś', powstalo: wczoraj }, dzis), 'Stałe zadanie, wczoraj');
  assert.equal(opisSkad({ kanal: 'aplikacja', skad: 'From the app, today', powstalo: wczoraj }, dzis), 'Z aplikacji, wczoraj');
});

test('podpis z porą powtarzania i podpis bez chwili powstania zostają bez zmian', () => {
  assert.equal(opisSkad({ kanal: 'rutyna', skad: 'Stałe zadanie, codziennie' }, dzis), 'Stałe zadanie, codziennie');
  assert.equal(opisSkad({ kanal: 'slack', skad: 'Ola w #sprzedaz, dziś 9:12' }, dzis), 'Ola w #sprzedaz, dziś 9:12');
});

test('stare zapisane zlecenie nie udaje, że jest z dziś', () => {
  assert.equal(bezStaregoDzis({ kanal: 'aplikacja', skad: 'Z aplikacji, dziś' }).skad, 'Z aplikacji');
  const nowe = { kanal: 'aplikacja', skad: 'Z aplikacji, dziś', powstalo: wczoraj };
  assert.equal(bezStaregoDzis(nowe), nowe);
});
