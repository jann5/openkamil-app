import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { doDopytania, innaCzeka, obserwujStany, poDecyzji, prosbaCzeka, wersjaStanow, zglosStan, type Czeka } from '../src/app/poDecyzji.ts';

const ja = { kto: 'ty' };
const skad = (karty: Record<number, Czeka> = {}, inne: Record<string, Czeka> = {}) => ({ karta: (id: number) => karty[id], inna: (id: string) => inne[id] });
const rozmowa = (status: 'czeka' | 'gotowe' | 'w-toku', ...msgs: object[]) => ({ status, msgs });
const status = (z: ReturnType<typeof rozmowa>, s = skad()) => poDecyzji(z, s).status;

test('po decyzji w karcie rozmowa przestaje czekać', () => {
  const z = rozmowa('czeka', ja, { kto: 'kamil', szkice: [1] });
  assert.equal(status(z, skad({ 1: true })), 'czeka');
  assert.equal(status(z, skad({ 1: false })), 'gotowe');
  // Serwer jeszcze nic nie powiedział: znak zostaje.
  assert.equal(poDecyzji(z, skad()), z);
});

test('znak zostaje, gdy w tej samej rozmowie czeka inna karta', () => {
  const dwie = rozmowa('czeka', ja, { kto: 'kamil', szkice: [1, 2] });
  assert.equal(status(dwie, skad({ 1: false, 2: true })), 'czeka');
  assert.equal(status(dwie, skad({ 1: false })), 'czeka');
  assert.equal(status(dwie, skad({ 1: false, 2: false })), 'gotowe');
  // Karta ze starszej odpowiedzi, a Kamil odpisał już na coś innego.
  const dalej = rozmowa('gotowe', ja, { kto: 'kamil', szkice: [1] }, ja, { kto: 'kamil' });
  assert.equal(status(dalej, skad({ 1: true })), 'czeka');
  assert.equal(status(dalej, skad({ 1: false })), 'gotowe');
  assert.equal(status(rozmowa('czeka', { kto: 'kamil', formularze: ['f'] }, ja, { kto: 'kamil', szkice: [1] }), skad({ 1: false }, { f: true })), 'czeka');
  // Praca w toku ma swój znak.
  assert.equal(status(rozmowa('w-toku', { kto: 'kamil', szkice: [1] }, ja, { kto: 'pracuje' }), skad({ 1: true })), 'w-toku');
});

test('formularz i prośba o pomoc zdejmują znak tak samo jak karta', () => {
  const f = rozmowa('czeka', { kto: 'kamil', formularze: ['f'] });
  assert.equal(status(f), 'czeka');
  assert.equal(status(f, skad({}, { f: true })), 'czeka');
  assert.equal(status(f, skad({}, { f: false })), 'gotowe');
  const p = (reszta: object) => rozmowa('czeka', { kto: 'kamil', prosby: [{ id: 'p', stan: 'czeka', ...reszta }] });
  assert.equal(status(p({})), 'czeka');
  assert.equal(status(p({}), skad({}, { p: false })), 'gotowe');
  assert.equal(status(p({ stan: 'zrobione' })), 'gotowe');
  assert.equal(status(p({ stan: 'anulowane' })), 'gotowe');
  assert.equal(status(p({ stan: 'zrobione', blad: 'nie wyszło' })), 'czeka');
});

test('„Dokończ”, konto AI, poczta i odpowiedź bez kart czekają dalej', () => {
  for (const co of [{ dokoncz: true }, { polacz: {} }, { poczta: {} }])
    assert.equal(status(rozmowa('czeka', { kto: 'kamil', szkice: [1], ...co }), skad({ 1: false })), 'czeka');
  assert.equal(status(rozmowa('czeka', { kto: 'kamil' })), 'czeka');
  assert.equal(status(rozmowa('czeka', { kto: 'kamil', szkice: [1] }, ja), skad({ 1: false })), 'czeka');
  assert.equal(status(rozmowa('czeka')), 'czeka');
});

test('pytamy tylko o to, co trzyma znak, a czego nikt jeszcze nie powiedział', () => {
  const prosby = [{ id: 'p1', stan: 'czeka' }, { id: 'p2', stan: 'czeka', usluga: 'notion' }, { id: 'p3', stan: 'zrobione' }];
  const z = rozmowa('czeka', { kto: 'kamil', szkice: [1, 2, 3], formularze: ['f1', 'f2', 'f3'], prosby });
  const s = skad({ 1: true, 2: false }, { f1: true, f2: false });
  assert.deepEqual(doDopytania([z], s), { karty: [3], formularze: ['f1', 'f3'], prosby: ['p1'] });
  const nic = { karty: [], formularze: [], prosby: [] };
  assert.deepEqual(doDopytania([{ ...z, archiwum: true }, { ...z, status: 'gotowe' as const }, rozmowa('czeka')], s), nic);
});

test('kafelek mówi reszcie okna, że formularz już nie czeka', () => {
  let ile = 0;
  const koniec = obserwujStany(() => ile++);
  const przed = wersjaStanow();
  assert.equal(innaCzeka('x'), undefined);
  zglosStan('x', true);
  zglosStan('x', true);
  zglosStan('x', false);
  koniec();
  zglosStan('x', true);
  assert.deepEqual([ile, wersjaStanow() - przed, innaCzeka('x')], [2, 3, true]);
});

test('ekrany dostają status po decyzji, a do wspólnych rozmów idzie zapisany', () => {
  const apka = readFileSync(new URL('../src/app/Aplikacja.tsx', import.meta.url), 'utf8');
  assert.match(apka, /const zlecenia = usePoDecyzji\(zapisane\);/);
  assert.match(apka, /watki: zapisane,/);
  assert.match(apka, /zapamietajNaTelefonie\(zapisane, /);
});

test('prośba o pomoc czeka, póki ktoś nie skończył i nie wrócił do zadania', () => {
  assert.equal(prosbaCzeka({ stan: 'czeka' }), true);
  assert.equal(prosbaCzeka({ stan: 'wygaslo' }), true);
  assert.equal(prosbaCzeka({ stan: 'zrobione', polecenie: 'dokończ' }), true);
  assert.equal(prosbaCzeka({ stan: 'zrobione', blad: 'Gmail nadal prosi o logowanie.' }), true);
  assert.equal(prosbaCzeka({ stan: 'zrobione', polecenie: null }), false);
  assert.equal(prosbaCzeka({ stan: 'anulowane' }), false);
});
