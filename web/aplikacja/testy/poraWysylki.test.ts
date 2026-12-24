import assert from 'node:assert/strict';
import { test } from 'node:test';
import { minela, naPole, zPola } from '../src/app/poraWysylki.ts';

test('pora wysyłki: z kalendarza na serwer i z powrotem', () => {
  assert.equal(naPole(new Date(2026, 11, 3, 8, 5)), '2026-12-03T08:05');
  assert.equal(zPola('2026-12-03T08:05'), '3.12.2026 o 8:05');
  assert.equal(zPola(naPole(new Date(2027, 0, 9, 16, 0))), '9.1.2027 o 16:00');
});

test('pora wysyłki: miniona i brak pory', () => {
  const teraz = new Date(2026, 11, 3, 8, 5);
  assert.equal(minela('2026-12-03T08:05', teraz), true);
  assert.equal(minela('2026-12-03T08:06', teraz), false);
  assert.equal(minela(null, teraz), false);
});
