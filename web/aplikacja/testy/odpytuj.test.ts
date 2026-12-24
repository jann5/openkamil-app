import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { test } from 'node:test';

import { odpytuj } from '../src/app/odpytuj.ts';

const czekaj = (ms: number) => new Promise((r) => setTimeout(r, ms));

test('wolna odpowiedź: jedno pytanie naraz i jeden wynik', async () => {
  let pytan = 0;
  let naraz = 0;
  let najwiecej = 0;
  const komunikaty: string[] = [];
  const stop = odpytuj({
    coMs: 5,
    pobierz: async () => {
      pytan += 1;
      najwiecej = Math.max(najwiecej, ++naraz);
      await czekaj(40);
      naraz -= 1;
      return 'połączono';
    },
    wynik: (w) => {
      komunikaty.push(w);
      stop();
    },
  });
  for (let i = 0; i < 100 && !komunikaty.length; i++) await czekaj(20); // zajęta maszyna odpowiada później
  await czekaj(20);
  assert.deepEqual([pytan, najwiecej, komunikaty], [1, 1, ['połączono']]);
});

test('po zatrzymaniu spóźniona odpowiedź nic nie robi', async () => {
  let wynikow = 0;
  const stop = odpytuj({ coMs: 1, pobierz: () => czekaj(30), wynik: () => (wynikow += 1), blad: () => (wynikow += 1) });
  await czekaj(15);
  stop();
  await czekaj(50);
  assert.equal(wynikow, 0);
});

test('błąd nie kończy pytania, a po czasie pytania ustają', async () => {
  let bledow = 0;
  let poCzasie = 0;
  odpytuj({
    coMs: 5,
    pobierz: () => Promise.reject(new Error('serwer zajęty')),
    wynik: () => assert.fail('nie ma wyniku'),
    blad: () => (bledow += 1),
    najdluzejMs: 60,
    poCzasie: () => (poCzasie += 1),
  });
  await czekaj(90);
  const poLimicie = bledow;
  await czekaj(30);
  assert.ok(poLimicie > 1);
  assert.deepEqual([bledow, poCzasie], [poLimicie, 1]);
});

test('ekran, który czeka na człowieka przez odpytuj, nie ma obok drugiego, nakładającego się zegara', () => {
  const src = new URL('../src/', import.meta.url);
  let ekranow = 0;
  for (const k of ['app/', 'onboarding/'])
    for (const p of readdirSync(new URL(k, src)).filter((n) => n.endsWith('.tsx'))) {
      const kod = readFileSync(new URL(k + p, src), 'utf8');
      if (!/import \{ odpytuj \}/.test(kod)) continue;
      ekranow += 1;
      assert.doesNotMatch(kod, /setInterval\(/, `${k}${p}: użyj odpytuj() z app/odpytuj.ts`);
    }
  assert.ok(ekranow >= 8);
});
