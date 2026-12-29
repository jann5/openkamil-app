import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { TLO_CIEMNE, TLO_JASNE, powiedzOknu, tloAplikacji } from '../src/app/tloOkna.ts';

test('tło pod aplikacją ma kolor jej brzegu w obu motywach', () => {
  const css = readFileSync(new URL('../src/app/app.css', import.meta.url), 'utf8');
  assert.deepEqual([...css.matchAll(/--k-rail:\s*(#[0-9a-f]{6});/g)].map((m) => m[1]), [TLO_JASNE, TLO_CIEMNE]);
  assert.equal(tloAplikacji(true), TLO_CIEMNE);
  assert.equal(tloAplikacji(false), TLO_JASNE);
});

test('kolor idzie do okna aplikacji, a w przeglądarce nic się nie dzieje', () => {
  powiedzOknu(TLO_CIEMNE, true);
  const g = globalThis as unknown as { openkamil?: unknown };
  const przyszlo: unknown[] = [];
  g.openkamil = { tloOkna: (...a: unknown[]) => przyszlo.push(a) };
  powiedzOknu(TLO_CIEMNE, true);
  delete g.openkamil;
  assert.deepEqual(przyszlo, [[TLO_CIEMNE, true]]);
});
