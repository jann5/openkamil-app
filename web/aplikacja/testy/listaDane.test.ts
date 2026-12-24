import assert from 'node:assert/strict';
import { test } from 'node:test';

import { doPola, poNaglowku, pokazPole, zmienione } from '../src/app/listaDane.ts';
import type { KolumnaListy } from '../src/onboarding/apiAi.ts';

const k = (nazwa: string, typ: KolumnaListy['typ'], opcje: string[] = []): KolumnaListy => ({ nazwa, typ, opcje });
const bezTwardych = (s: string) => s.replace(/[\u00a0\u202f]/g, ' ');

test('wartości w tabeli wyglądają jak w biurze, a puste zostają puste', () => {
  assert.equal(bezTwardych(pokazPole(k('Kwota', 'kwota'), '12305.5')), '12 305,50');
  assert.equal(pokazPole(k('Sztuk', 'liczba'), '3'), '3');
  assert.equal(pokazPole(k('Waga', 'liczba'), '0.125'), '0,125');
  assert.equal(pokazPole(k('Data', 'data'), '2026-12-03'), '3 gru 2026');
  assert.equal(pokazPole(k('Pilne', 'tak_nie'), false), 'Nie');
  assert.equal(pokazPole(k('Klient', 'tekst'), '0012'), '0012');
  for (const v of [null, undefined, '']) assert.equal(pokazPole(k('Kwota', 'kwota'), v), '');
});

test('długiej liczby nie zaokrągla', () => {
  assert.equal(pokazPole(k('Konto', 'liczba'), '61109010140000071219812874'), '61109010140000071219812874');
});

test('do formularza liczba idzie z przecinkiem, bez odstępów', () => {
  assert.equal(doPola(k('Kwota', 'kwota'), '12305.5'), '12305,5');
  assert.equal(doPola(k('Klient', 'tekst'), 'a.b.c'), 'a.b.c');
  assert.equal(doPola(k('Pilne', 'tak_nie'), true), 'tak');
});

test('na serwer idą tylko zmienione pola i to, co w nich było', () => {
  const kolumny = [k('Klient', 'tekst'), k('Kwota', 'kwota'), k('Pilne', 'tak_nie'), k('Uwagi', 'tekst')];
  const przed = { Klient: 'Ala', Kwota: '10.5', Pilne: true, Uwagi: null };
  assert.deepEqual(zmienione(kolumny, przed, { Klient: 'Ala', Kwota: '10,5', Pilne: 'tak', Uwagi: '' }), { pola: {}, bylo: {} });
  assert.deepEqual(zmienione(kolumny, przed, { Klient: ' ', Kwota: '11', Pilne: 'nie', Uwagi: 'x' }), {
    pola: { Klient: null, Kwota: '11', Pilne: 'nie', Uwagi: 'x' },
    bylo: { Klient: 'Ala', Kwota: '10.5', Pilne: true, Uwagi: null },
  });
});

test('nagłówek: rosnąco, malejąco, z powrotem najnowsze', () => {
  const a = poNaglowku(null, 'Data');
  const b = poNaglowku(a, 'Data');
  assert.deepEqual([a, b, poNaglowku(b, 'Data')], [{ kolumna: 'Data', malejaco: false }, { kolumna: 'Data', malejaco: true }, null]);
  assert.deepEqual(poNaglowku(b, 'Klient'), { kolumna: 'Klient', malejaco: false });
});
