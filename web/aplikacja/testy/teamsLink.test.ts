import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { bezTutejszych } from '../src/onboarding/gdzie.ts';
import { czytajLink, naLink, odbierzLink, WAZNY_MS, wynikLaczenia, zapomnijLink } from '../src/onboarding/teamsLink.ts';

const desktop = createRequire(import.meta.url)('../../../desktop/teams-link.js');
const g = globalThis as unknown as Record<string, unknown>;
const Z = 'a1'.repeat(32);
const NOWY = 'b2'.repeat(32);

const dane = new Map<string, string>();
Object.defineProperty(globalThis, 'localStorage', {
  configurable: true,
  value: { getItem: (k: string) => dane.get(k) ?? null, setItem: (k: string, v: string) => dane.set(k, v), removeItem: (k: string) => dane.delete(k) },
});
g.openkamil = { teamsLink: { odbierz: async () => desktop.odbierz(), na: () => () => {} } };

test('link z aplikacji czeka na człowieka także po ponownym otwarciu okna', async () => {
  desktop.przyjmij(`openkamil://teams?z=${Z}`);
  assert.equal(await odbierzLink(1000), Z);
  assert.equal(await odbierzLink(2000), Z); // aplikacja oddała go raz, resztę pamięta okno
  assert.equal(czytajLink(1000 + WAZNY_MS - 1), Z);
  assert.equal(czytajLink(1000 + WAZNY_MS), null);
});

test('drugie kliknięcie tego samego przycisku nie przedłuża ważności, nowy przycisk zastępuje stary', async () => {
  desktop.przyjmij(`openkamil://teams?z=${Z}`);
  await odbierzLink(5000);
  assert.equal(czytajLink(1000 + WAZNY_MS), null);
  desktop.przyjmij(`openkamil://teams?z=${NOWY}`);
  assert.equal(await odbierzLink(6000), NOWY);
  assert.equal(czytajLink(6001), NOWY);
});

test('po odpowiedzi linku już nie ma, a zepsuty zapis nie przeszkadza', async () => {
  zapomnijLink();
  assert.equal(await odbierzLink(7000), null);
  for (const zly of ['{', '{}', JSON.stringify({ z: 'x', od: 7000 }), JSON.stringify({ z: Z, od: 'x' }), JSON.stringify({ z: Z, od: 9999 })]) {
    dane.set('ok-teams-link', zly);
    assert.equal(czytajLink(7001), null, zly);
  }
});

test('stare połączenie nie udaje, że nowe się udało', () => {
  const stare = { polaczony: true } as const;
  assert.equal(wynikLaczenia({ ...stare, laczenie: 'trwa' }), null);
  assert.equal(wynikLaczenia({ ...stare, laczenie: 'wygaslo' }), 'wygaslo');
  assert.equal(wynikLaczenia({ ...stare, laczenie: 'odmowa' }), 'zostaje');
  assert.equal(wynikLaczenia({ ...stare, laczenie: null }), 'wygaslo'); // przerwane albo centrala nie przyjęła
  assert.equal(wynikLaczenia({ ...stare, laczenie: 'gotowe' }), 'polaczono');
  assert.equal(wynikLaczenia({ polaczony: false, laczenie: 'gotowe' }), 'wygaslo'); // od razu odłączone w Teams
});

test('okno innego komputera nie dostaje linku, a starsza aplikacja go nie ma', () => {
  assert.deepEqual(Object.keys(bezTutejszych({ teamsLink: 1, inne: 2 }, { id: 'a', nazwa: 'B' })!), ['inne']);
  delete g.openkamil;
  assert.equal(typeof naLink(() => {}), 'function');
});
