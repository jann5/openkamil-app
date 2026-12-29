/* Skrzynka na kod: ten sam wektor sprawdza instalator i przekaźnik. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { afterEach, test } from 'node:test';

import { BladSkrzynki, czytajWpis, idSkrzynki, nowyKod, odczytaj, otworzSkrzynke, poprawnyKod, zajrzyj, zamknijSkrzynke } from '../src/onboarding/skrzynka.ts';

const w = JSON.parse(readFileSync(new URL('./skrzynka.wektor.json', import.meta.url), 'utf8')) as { kod: string; id: string; jawne: string; dane: string };
const prawdziwy = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = prawdziwy;
});
const odpowiada = (r: () => Response | Promise<Response>) => {
  const pytania: { adres: string; init: RequestInit }[] = [];
  globalThis.fetch = (async (adres: string, init: RequestInit) => {
    pytania.push({ adres, init });
    return r();
  }) as typeof fetch;
  return pytania;
};

test('kod ma 32 bajty i za każdym razem jest inny', () => {
  const [a, b] = [nowyKod(), nowyKod()];
  assert.ok(poprawnyKod(a) && poprawnyKod(b));
  assert.notEqual(a, b);
  assert.equal(poprawnyKod('$(rm -rf ~)'), false);
});

test('numer skrzynki i treść zgadzają się ze wspólnym wektorem', async () => {
  assert.equal(await idSkrzynki(w.kod), w.id);
  assert.deepEqual(await odczytaj(w.kod, w.dane), { nr: 3, kiedy: 1766563200, stan: 'uruchamia' });
});

test('wpis z innym kodem, zmieniony albo ucięty nie jest czytany', async () => {
  assert.equal(await odczytaj(nowyKod(), w.dane), null);
  const i = 60;
  assert.equal(await odczytaj(w.kod, w.dane.slice(0, i) + (w.dane[i] === 'A' ? 'B' : 'A') + w.dane.slice(i + 1)), null);
  assert.equal(await odczytaj(w.kod, w.dane.slice(0, 100)), null);
  assert.equal(await odczytaj(w.kod, '%%%'), null);
});

test('treść wpisu: znane pola, granice i nieznany powód', () => {
  const p = { v: 1, nr: 2, kiedy: 5 };
  assert.deepEqual(czytajWpis({ ...p, stan: 'instaluje', krok: 'pobieram', procent: 140.7, nowe: 'pole' }), { nr: 2, kiedy: 5, stan: 'instaluje', krok: 'pobieram', procent: 100 });
  assert.deepEqual(czytajWpis({ ...p, stan: 'instaluje', krok: 'docker', procent: 5 }), { nr: 2, kiedy: 5, stan: 'instaluje', krok: 'docker', procent: null });
  assert.deepEqual(czytajWpis({ ...p, stan: 'blad', powod: 'cos_nowego' }), { nr: 2, kiedy: 5, stan: 'blad', powod: 'inny' });
  assert.equal(czytajWpis({ ...p, stan: 'instaluje', krok: 'nieznany' }), null);
  assert.equal(czytajWpis({ ...p, v: 2, stan: 'uruchamia' }), null);
  assert.equal(czytajWpis(null), null);
});

test('do przekaźnika idzie numer skrzynki, bez kodu, treści i nagłówków', async () => {
  const pytania = odpowiada(() => Response.json({ teraz: 1000, kod_do: 901000 }, { status: 201 }));
  assert.deepEqual(await otworzSkrzynke(w.id), { teraz: 1000, kodDo: 901000 });
  assert.equal(pytania[0].adres, `https://openkamil.com/przekaznik/skrzynka/${w.id}`);
  assert.equal(pytania[0].init.body, undefined);
  assert.equal(pytania[0].init.headers, undefined);
  assert.equal(pytania[0].init.credentials, 'omit');
  assert.ok(!JSON.stringify(pytania).includes(w.kod));
});

test('odpowiedź skrzynki i jej błędy', async () => {
  odpowiada(() => Response.json({ teraz: 7, kod_do: 9, zajeta: true, nr: 3, dane: w.dane }));
  assert.deepEqual(await zajrzyj(w.id), { teraz: 7, kodDo: 9, zajeta: true, nr: 3, dane: w.dane });
  odpowiada(() => new Response('{}', { status: 429, headers: { 'Retry-After': '40' } }));
  await assert.rejects(otworzSkrzynke(w.id), (e: BladSkrzynki) => e.kod === 429 && e.zaIle === 40);
  odpowiada(() => Promise.reject(new TypeError('brak sieci')));
  await assert.rejects(zajrzyj(w.id), (e: BladSkrzynki) => e.kod === 0);
  // Sama strona zamiast skrzynki (droga jeszcze niewdrożona).
  odpowiada(() => new Response('<!doctype html>'));
  await assert.rejects(otworzSkrzynke(w.id), (e: BladSkrzynki) => e.kod === -1);
  // Sprzątanie nigdy nie rzuca.
  odpowiada(() => new Response(null, { status: 500 }));
  await zamknijSkrzynke(w.id);
});
