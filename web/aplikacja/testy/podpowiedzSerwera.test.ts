import assert from 'node:assert/strict';
import { test } from 'node:test';
import { zdaniePodpowiedzi, type PodpowiedzSerweraApi } from '../src/onboarding/podpowiedzSerwera.ts';

const p = (x: Partial<PodpowiedzSerweraApi>): PodpowiedzSerweraApi => ({ pokaz: true, powod: 'czekaly_prosby', liczba: 1, od: '2026-12-20T07:00:00+01:00', do: '2026-12-22T21:00:00+01:00', ...x });

test('prośby, które czekały: odmiana i „co najmniej”', () => {
  assert.equal(zdaniePodpowiedzi(p({})), 'Gdy Kamil był wyłączony, czekała 1 prośba.');
  assert.equal(zdaniePodpowiedzi(p({ liczba: 3 })), 'Gdy Kamil był wyłączony, czekały 3 prośby.');
  assert.equal(zdaniePodpowiedzi(p({ liczba: 7 })), 'Gdy Kamil był wyłączony, czekało 7 próśb.');
  assert.equal(zdaniePodpowiedzi(p({ liczba: 10 })), 'Gdy Kamil był wyłączony, czekało co najmniej 10 próśb.');
});

test('spóźnione stałe zadania: z datą, a bez niej, gdy jej nie znamy', () => {
  assert.match(zdaniePodpowiedzi(p({ powod: 'spoznione_zadania', liczba: 2 }))!, /^Stałe zadania 2 razy nie ruszyły o czasie \(20.22 grudnia\), bo/);
  assert.equal(zdaniePodpowiedzi(p({ powod: 'spoznione_zadania', do: '2026-12-20T09:00:00+01:00' })), 'Stałe zadanie nie ruszyło o czasie (20 grudnia), bo Kamil był wtedy wyłączony.');
  assert.equal(zdaniePodpowiedzi(p({ powod: 'spoznione_zadania', od: null, do: null })), 'Stałe zadanie nie ruszyło o czasie, bo Kamil był wtedy wyłączony.');
});

test('nic nie pokazujemy, gdy Kamil tego nie chce albo nie ma liczby', () => {
  assert.equal(zdaniePodpowiedzi(p({ pokaz: false })), null);
  assert.equal(zdaniePodpowiedzi(p({ liczba: 0 })), null);
  assert.equal(zdaniePodpowiedzi(p({ powod: null })), null);
  assert.equal(zdaniePodpowiedzi(null), null);
});
