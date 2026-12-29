/* Karta klienta: terminy słowami, stan wpłaty i szukanie bez ogonków. */
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { pasujacy, stanWplaty, terminSlowem, zaleglosci } from '../src/app/klientDane.ts';
import type { WplataKlienta } from '../src/onboarding/apiAi.ts';

const DZIS = new Date(2026, 11, 25, 23, 30);
const wplata = (z: Partial<WplataKlienta>): WplataKlienta => ({ nazwa: 'FV 1/12', kwota: 1200, zostalo: 1200, termin: '2026-12-01', waluta: 'PLN', skad: { rodzaj: 'lista', id: 5, nazwa: 'Faktury', wiersz: 1, prywatne: false }, spozniona: false, ...z });
const zwykle = (s: string) => s.replace(/\s/g, ' ');

test('termin liczy się dniami kalendarza, także późnym wieczorem i przez zmianę roku', () => {
  assert.equal(terminSlowem('2026-12-25', DZIS), 'dziś');
  assert.equal(terminSlowem('2026-12-26', DZIS), 'jutro');
  assert.match(terminSlowem('2026-12-24', DZIS), /^1 dzień/);
  assert.match(terminSlowem('2026-12-22', DZIS), /^3 dni/);
  assert.match(terminSlowem('2027-01-08', DZIS), /2027/);
});

test('stan wpłaty: nieznany nie udaje zapłaconej ani zaległej', () => {
  const stany = [{ zostalo: null }, { zostalo: 0 }, { spozniona: true }, {}, { zostalo: 200, spozniona: true }].map((z) => stanWplaty(wplata(z)));
  assert.equal(new Set(stany).size, 5);
  assert.match(zwykle(stany[4]), /200,00 zł/);
});

test('przypomnienie wymienia tylko zaległe, z kwotą, która została', () => {
  const s = zwykle(zaleglosci([wplata({ zostalo: 700, spozniona: true }), wplata({ nazwa: 'FV 2/12' })]));
  assert.match(s, /^FV 1\/12 \(700,00 zł, termin 1 gru/);
  assert.doesNotMatch(s, /FV 2/);
});

test('klienta znajduje się bez polskich liter', () => {
  const k = ['Piekarnia Żytnia', 'Łoś i Syn', 'Nowak'].map((nazwa) => ({ nazwa, po_terminie: false }));
  assert.deepEqual(pasujacy(k, ' los ').map((x) => x.nazwa), ['Łoś i Syn']);
  assert.deepEqual(pasujacy(k, 'zyt').map((x) => x.nazwa), ['Piekarnia Żytnia']);
  assert.equal(pasujacy(k, '').length, 3);
});
