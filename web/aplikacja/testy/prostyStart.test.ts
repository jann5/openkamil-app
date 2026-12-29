import assert from 'node:assert/strict';
import { test } from 'node:test';

import { pokazacProstyStart } from '../src/onboarding/prostyStart.ts';

const strona = (szukaj = '', hasz = '', inne: Partial<Parameters<typeof pokazacProstyStart>[0]> = {}) =>
  pokazacProstyStart({ host: 'openkamil.com', szukaj, hasz, wAplikacji: false, sparowany: false, ...inne });

test('na stronie /start/ to prosty ekran, także pod dawnym adresem „Zaloguj się” z makietą', () => {
  assert.equal(strona(), true);
  assert.equal(strona('?lang=en'), true);
  assert.equal(strona('?sciezka=komputer&krok=aplikacja'), true);
  assert.equal(strona('?krok=aplikacja&zadanie=faktury'), true);
});

test('prawdziwe drogi przez /start/ zostają: telefon, zaproszenie, serwer w UE', () => {
  assert.equal(strona('', '#para=0123456789abcdef0123456789abcdef.0123456789abcdef.' + 'a'.repeat(43)), false);
  assert.equal(strona('', '', { sparowany: true }), false);
  assert.equal(strona('?dolacz=T0123ABCD&zespol=Firma'), false);
  assert.equal(strona('?sciezka=serwer'), false);
  assert.equal(strona('?sciezka=wlasny'), true, 'własny serwer jest wyłączony');
  // Serwer w UE to strona z zapisem na listę oczekujących, bez udawanych kroków (także pod dawnymi adresami z krok=).
  assert.equal(strona('?sciezka=serwer&krok=ai'), false);
  assert.equal(strona('?sciezka=serwer&krok=gotowe'), false);
});

test('w aplikacji OpenKamil na komputerze nigdy, na localhost tylko na życzenie', () => {
  assert.equal(strona('', '', { wAplikacji: true }), false);
  assert.equal(pokazacProstyStart({ host: '127.0.0.1', szukaj: '', hasz: '', wAplikacji: false, sparowany: false }), false);
  assert.equal(pokazacProstyStart({ host: 'localhost', szukaj: '?krok=start', hasz: '', wAplikacji: false, sparowany: false }), true);
});
