import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { adresAplikacji, czytajDolaczenie, odbierzZaproszenie, poprawne, zapomnijDolaczenie } from '../src/onboarding/dolaczenie.ts';

const { zAdresu } = createRequire(import.meta.url)('../../../desktop/zaproszenie.js');
const g = globalThis as unknown as Record<string, unknown>;

function przegladarka(search: string) {
  const dane = new Map<string, string>();
  g.location = { search };
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: (k: string) => dane.get(k) ?? null, setItem: (k: string, v: string) => dane.set(k, v), removeItem: (k: string) => dane.delete(k) },
  });
}

test('strona pamięta zaproszenie także po przejściu bez parametrów', () => {
  przegladarka('?dolacz=T123ABC&zespol=Firma');
  assert.deepEqual(czytajDolaczenie(), { zespol: 'T123ABC', nazwa: 'Firma' });
  g.location = { search: '' };
  assert.deepEqual(czytajDolaczenie(), { zespol: 'T123ABC', nazwa: 'Firma' });
  zapomnijDolaczenie();
  assert.equal(czytajDolaczenie(), null);
});

test('adres ze strony i czytnik w aplikacji rozumieją się nawzajem', () => {
  for (const d of [{ zespol: 'T123ABC', nazwa: 'Żółw & Syn + 1' }, { zespol: 'E99', nazwa: '' }]) assert.deepEqual(zAdresu(adresAplikacji(d)), d);
  assert.equal(adresAplikacji(null), 'openkamil://otworz');
});

test('niepoprawne zaproszenie odpada', () => {
  for (const d of [null, 'T123', {}, { zespol: 't1' }, { zespol: 'T1"><' }, { zespol: 5 }]) assert.equal(poprawne(d), null);
});

test('aplikacja oddaje zaproszenie ekranowi, który je pamięta', async () => {
  przegladarka('');
  assert.equal(await odbierzZaproszenie(), null); // zwykła przeglądarka albo starsza aplikacja
  g.openkamil = { zaproszenie: { odbierz: async () => ({ zespol: 'T123ABC', nazwa: 'Firma' }), na: () => () => {} } };
  await odbierzZaproszenie();
  delete g.openkamil;
  assert.deepEqual(czytajDolaczenie(), { zespol: 'T123ABC', nazwa: 'Firma' });
});
