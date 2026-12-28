import assert from 'node:assert/strict';
import { test } from 'node:test';

import { slownik } from '../src/i18n/index.ts';
import { wiersze, type StanCalaDoba } from '../src/onboarding/calaDoba.ts';

const C = slownik('pl').wlasnySerwer.calaDoba;
const mini: StanCalaDoba = { wlaczone: true, nieZasypia: true, startPrzyLogowaniu: 'tak', laptop: false, naBaterii: false, wstajePoAwarii: true, filevault: false, logujeSam: true };
const stany = (s: Partial<StanCalaDoba>) => Object.fromEntries(wiersze({ ...mini, ...s }, C).map((w) => [w.id, w]));

test('wszystko ustawione: same „Gotowe”, bez wiersza o klapie', () => {
  assert.deepEqual(wiersze(mini, C).map((w) => [w.id, w.stan]), [['sen', 'dobrze'], ['start', 'dobrze'], ['prad', 'dobrze'], ['logowanie', 'dobrze']]);
});

test('MacBook: zawsze mówimy o klapie, a o baterii tylko, gdy na niej działa', () => {
  assert.equal(stany({ laptop: true, wstajePoAwarii: false }).klapa.tekst, C.klapa.prad);
  const w = stany({ laptop: true, naBaterii: true, wstajePoAwarii: false });
  assert.equal(w.klapa.tekst, C.klapa.bateria);
  assert.equal(w.prad.tekst, C.prad.laptop);
  assert.equal(w.prad.ustawienia, undefined);
});

test('nic nie jest „Gotowe”, dopóki system tego nie potwierdzi', () => {
  const w = stany({ nieZasypia: false, startPrzyLogowaniu: 'zgoda', wstajePoAwarii: null, filevault: null, logujeSam: null });
  assert.deepEqual([w.sen.stan, w.start.stan, w.prad.stan, w.logowanie.stan], ['uwaga', 'uwaga', 'nieznane', 'nieznane']);
  assert.equal(w.start.tekst, C.start.zgoda);
});

test('z szyfrowaniem dysku nie wysyłamy po automatyczne logowanie: macOS i tak na nie nie pozwoli', () => {
  const w = stany({ filevault: true, logujeSam: false });
  assert.equal(w.logowanie.tekst, C.logowanie.filevault);
  assert.equal(w.logowanie.ustawienia, undefined);
});
