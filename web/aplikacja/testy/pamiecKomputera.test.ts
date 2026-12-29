import assert from 'node:assert/strict';
import { test } from 'node:test';

import { pl } from '../src/i18n/pl/index.ts';
import { trescBledu } from '../src/onboarding/bledyApi.ts';
import { corazMniej, niewyslane, schowaj, sprawdzMiejsce, wyjmij, wymienZapisy, zMiejscem, zmienKomputer } from '../src/onboarding/pamiecKomputera.ts';

const K = 'ok-telefon-zlecenia';
class Pamiec {
  dane = new Map<string, string>();
  getItem = (k: string) => this.dane.get(k) ?? null;
  setItem = (k: string, v: string) => void this.dane.set(k, v);
  removeItem = (k: string) => void this.dane.delete(k);
  zapisz = (k: string, v: unknown) => this.setItem(k, JSON.stringify(v));
  czytaj = (k: string) => JSON.parse(this.getItem(k) ?? 'null');
}

test('gdy w pamięci telefonu brakuje miejsca, znikają tylko rozmowy, które komputer już ma', () => {
  const watki = Array.from({ length: 100 }, (_, i) => i);
  const listy = [...corazMniej(watki, 60, (n) => n === 3 || n === 90)];
  assert.deepEqual(listy.map((l) => l.length), [61, 31, 16, 8, 5, 3, 2]);
  assert.ok(listy.every((l) => l.includes(3) && l.includes(90)));
  assert.deepEqual(listy.at(-1), [3, 90]);
});

test('po przejściu na inny komputer i z powrotem niewysłane rozmowy wracają, a jeden komputer nie widzi rozmów drugiego', () => {
  const p = new Pamiec();
  const pamiec = { wersje: { a: ['5', null], b: ['6', { id: 'b', msgs: [] }] }, usuwane: { d: 7 }, epoka: 'e1' };
  p.zapisz(K, { watki: [{ id: 'a' }, { id: 'b' }, { id: 'c' }], pamiec });
  zmienKomputer(p, K, 'dom', 'praca');
  assert.equal(p.czytaj(K), null);
  p.zapisz(K, { watki: [{ id: 'x' }], pamiec: { wersje: { x: ['1', null] }, usuwane: {} } });
  zmienKomputer(p, K, 'praca', 'dom'); // na komputerze w pracy wszystko było wysłane: nic nie odkładamy
  assert.deepEqual([...p.dane.keys()], [K]);
  assert.deepEqual(p.czytaj(K), { watki: [{ id: 'b' }, { id: 'c' }], pamiec: { wersje: { b: ['6', { id: 'b', msgs: [] }] }, usuwane: { d: 7 }, epoka: 'e1' } });
});

test('zapis sprzed wspólnych rozmów i uszkodzony zapis', () => {
  assert.deepEqual(niewyslane({ watki: [{ id: 'a' }], pamiec: null })?.watki, [{ id: 'a' }]);
  const p = new Pamiec();
  p.zapisz(K, [{ id: 'a' }]);
  zmienKomputer(p, K, 'dom', 'praca');
  assert.equal(p.czytaj(`${K}:dom`).watki.length, 1);
  p.setItem(K, '{zepsuty');
  zmienKomputer(p, K, 'praca', 'dom');
  assert.equal(p.czytaj(K).watki.length, 1);
});

/** Jak pamięć przeglądarki: liczy klucze i treść, a zapis ponad limit nic nie zmienia i rzuca błąd. */
class Pelna extends Pamiec {
  limit = Infinity;
  zajete = () => [...this.dane].reduce((n, [k, v]) => n + k.length + v.length, 0);
  setItem = (k: string, v: string) => {
    const bylo = this.dane.has(k) ? k.length + this.dane.get(k)!.length : 0;
    if (this.zajete() - bylo + k.length + v.length > this.limit) throw new Error('QuotaExceededError');
    this.dane.set(k, v);
  };
  zapelnij = (zostaje = 0) => void (this.limit = this.zajete() + zostaje);
  stan = () => Object.fromEntries(this.dane);
}
const KLUCZE = ['ok-kolejka', 'ok-niewyslane', 'ok-ostatnie'];

test('pełna pamięć: odkładanie jest w całości albo wcale, a przerwana zmiana niczego nie gubi', () => {
  // Od zera miejsca do tylu, ile trzeba: na każdym progu albo wszystko jest na boku, albo wszystko na miejscu.
  let udane = 0;
  for (let miejsce = 0; miejsce < 120; miejsce++) {
    const p = new Pelna();
    KLUCZE.forEach((k) => p.setItem(k, k.repeat(20)));
    const przed = p.stan();
    p.zapelnij(miejsce);
    try {
      schowaj(p, KLUCZE, 'mini');
      udane++;
      assert.deepEqual(Object.values(p.stan()), Object.values(przed));
      assert.ok(KLUCZE.every((k) => p.getItem(k) === null));
    } catch {
      assert.deepEqual(p.stan(), przed);
    }
    wyjmij(p, KLUCZE, 'mini');
    assert.deepEqual(p.stan(), przed, `miejsce: ${miejsce}`);
  }
  assert.ok(udane > 0 && udane < 120, 'próg wypadł w środku');
});

test('zmiana komputera, której nie da się dokończyć, zostawia okno przy pierwszym', () => {
  const p = new Pelna();
  p.setItem('ok-kolejka', 'laptop');
  p.setItem('ok-na-boku:mini:ok-kolejka', 'mini');
  const przed = p.stan();
  const wymien = (przelacz: () => void) => wymienZapisy(p, { klucze: KLUCZE, czyje: 'tutaj' }, przelacz, { klucze: KLUCZE, czyje: 'mini' });
  assert.throws(() => wymien(() => assert.fail('nie zapisano, które okno')));
  assert.deepEqual(p.stan(), przed);
  p.zapelnij();
  assert.throws(() => sprawdzMiejsce(p, KLUCZE, 'tutaj'), 'wiadomo, zanim program się przełączy');
  assert.throws(() => wymien(() => undefined));
  assert.deepEqual(p.stan(), przed);
  p.zapelnij(500);
  sprawdzMiejsce(p, KLUCZE, 'tutaj');
  assert.deepEqual(p.stan(), przed, 'próba po sobie sprząta');
  wymien(() => undefined);
  assert.deepEqual(p.stan(), { 'ok-na-boku:tutaj:ok-kolejka': 'laptop', 'ok-kolejka': 'mini' });
});

test('pełna pamięć okna: człowiek dostaje zdanie, co zrobić, a nie błąd przeglądarki', () => {
  const p = new Pelna();
  p.setItem('ok-kolejka', 'laptop');
  const przed = p.stan();
  p.zapelnij();
  const zdanie = pl.kontoKamila.okno.pelnaPamiec;
  for (const zmiana of [() => sprawdzMiejsce(p, KLUCZE, 'tutaj'), () => wymienZapisy(p, { klucze: KLUCZE, czyje: 'tutaj' }, () => undefined, { klucze: KLUCZE, czyje: 'mini' })]) {
    assert.throws(() => zMiejscem(zmiana, zdanie), (e) => trescBledu(e, 'ogólny') === zdanie);
    assert.deepEqual(p.stan(), przed);
  }
  assert.equal(zMiejscem(() => 'gotowe', zdanie), 'gotowe');
});

test('stary zapis znika dopiero, gdy nowy leży na miejscu', () => {
  const p = new Pelna();
  p.setItem('ok-kolejka', 'jedyny');
  p.removeItem = (k) => {
    assert.ok([...p.dane].some(([inny, v]) => inny !== k && v === 'jedyny'));
    p.dane.delete(k);
  };
  schowaj(p, KLUCZE, 'mini');
  wyjmij(p, KLUCZE, 'mini');
  assert.deepEqual(p.stan(), { 'ok-kolejka': 'jedyny' });
});

test('telefon z pełną pamięcią nie przechodzi na inny komputer kosztem niewysłanych rozmów', () => {
  const p = new Pelna();
  p.zapisz(K, { watki: [{ id: 'a' }], pamiec: null });
  p.zapisz(`${K}:praca`, { watki: [{ id: 'x' }], pamiec: null });
  const przed = p.stan();
  p.zapelnij();
  assert.throws(() => zmienKomputer(p, K, 'dom', 'praca'));
  assert.deepEqual(p.stan(), przed);
  p.zapelnij(200);
  zmienKomputer(p, K, 'dom', 'praca');
  assert.deepEqual([p.czytaj(K).watki, p.czytaj(`${K}:dom`).watki], [[{ id: 'x' }], [{ id: 'a' }]]);
});
