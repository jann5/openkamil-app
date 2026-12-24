import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { detalDlaCzlowieka, komunikatBledu, tekstKodu, trescBledu } from '../src/onboarding/bledyApi.ts';
import { bledy } from '../src/i18n/pl/bledy.ts';
import { NARZEDZIA_PLUSA, nazwaUmiejetnosci, tekstZUmiejetnosci, zNarzedziami } from '../src/app/drobiazgi.ts';

const zrodlo = (p: string) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');

test('404 nie mówi już, że serwer nie umie łączyć konta AI', () => {
  assert.doesNotMatch(zrodlo('onboarding/apiAi.ts'), /nie ma jeszcze obsługi łączenia konta AI/);
  assert.match(komunikatBledu(404, 'Not Found'), /Zaktualizuj aplikację/);
  assert.match(komunikatBledu(404, undefined), /Zaktualizuj aplikację/);
});

test('polski „detail” z serwera zostaje, techniczne teksty i wyjątki nie', () => {
  assert.equal(komunikatBledu(404, 'Nie ma takiego zlecenia.'), 'Nie ma takiego zlecenia.');
  assert.equal(detalDlaCzlowieka('Internal Server Error'), null);
  assert.equal(detalDlaCzlowieka('Traceback (most recent call last): ...'), null);
  assert.equal(detalDlaCzlowieka('KeyError: konto'), null);
  assert.equal(detalDlaCzlowieka([{ loc: ['body'], msg: 'field required' }]), null);
  assert.equal(detalDlaCzlowieka('x'.repeat(401)), null);
  assert.equal(komunikatBledu(422, [{ msg: 'field required' }]), bledy.niezrozumiane);
  assert.match(komunikatBledu(500, 'RuntimeError: boom'), /po swojej stronie/);
  assert.match(tekstKodu(429), /Odczekaj/);
  assert.match(tekstKodu(418), /kod 418/);
});

test('w oknie nie widać surowych wyjątków przeglądarki', () => {
  assert.equal(trescBledu(new TypeError('Failed to fetch')), bledy.inaczej);
  assert.equal(trescBledu(new TypeError("Cannot read properties of undefined (reading 'x')"), 'Nie zapisano.'), 'Nie zapisano.');
  const api = Object.assign(new Error('Kamil nie odpowiedział na czas.'), { name: 'BladApi' });
  assert.equal(trescBledu(api), 'Kamil nie odpowiedział na czas.');
  assert.equal(trescBledu(new Error('Zgoda wygasła, poproś jeszcze raz.')), 'Zgoda wygasła, poproś jeszcze raz.');
  assert.equal(trescBledu('cokolwiek'), bledy.inaczej);
  for (const p of ['app/Aplikacja.tsx', 'app/Ustawienia.tsx', 'app/Komunikatory.tsx', 'onboarding/PolaczKonto.tsx', 'onboarding/Konfiguracja.tsx']) {
    assert.doesNotMatch(zrodlo(p), /\$\{(e|er)\.message\}|\((e|er)\.message\)|\? (e|err)\.message :/, p);
  }
});

test('„Wyszukiwanie w sieci” i „Głębokie badanie” trafiają do Kamila', () => {
  assert.equal(zNarzedziami('Znajdź ceny', undefined), 'Znajdź ceny');
  assert.equal(zNarzedziami('Znajdź ceny', ['Plik.pdf']), 'Znajdź ceny');
  const zSiecia = zNarzedziami('Znajdź ceny', [NARZEDZIA_PLUSA.siec.nazwa]);
  assert.match(zSiecia, /^Znajdź ceny\n\n.*internecie.*źródła/s);
  const oba = zNarzedziami('Raport', [NARZEDZIA_PLUSA.siec.nazwa, NARZEDZIA_PLUSA.badanie.nazwa]);
  assert.match(oba, /internecie[\s\S]*głębokie badanie/);
  const app = zrodlo('app/Aplikacja.tsx');
  assert.match(app, /const polecenie = zNarzedziami\(dlaKamila \?\? tekst, narzedzia\)/);
  assert.match(app, /apiAi\.zlecenie\(polecenie,/);
  assert.match(app, /\.zlecenie\(mid, polecenie,/);
});

test('nazwy modeli tylko z programu dostawcy, bez listy na sztywno', () => {
  for (const p of ['app/Aplikacja.tsx', 'app/Ustawienia.tsx']) assert.doesNotMatch(zrodlo(p), /Opus|Sonnet|Haiku|MODELE\b/, p);
});

test('umiejętność z „+”: Kamil dostaje polecenie użycia, w wątku widać samą nazwę', () => {
  const chip = nazwaUmiejetnosci('raport tygodniowy');
  const doKamila = zNarzedziami('Za ostatni tydzień', [chip]);
  assert.match(doKamila, /^Za ostatni tydzień\n\n/);
  assert.match(doKamila, /raport tygodniowy/);
  assert.equal(zNarzedziami('Za ostatni tydzień', ['raport tygodniowy']), 'Za ostatni tydzień', 'zwykła nazwa to nie umiejętność');
});

test('sama umiejętność bez tekstu też jest zleceniem, samo narzędzie nie', () => {
  assert.match(tekstZUmiejetnosci([nazwaUmiejetnosci('raport tygodniowy')]), /raport tygodniowy/);
  assert.equal(tekstZUmiejetnosci([NARZEDZIA_PLUSA.siec.nazwa]), '');
  assert.equal(tekstZUmiejetnosci([]), '');
});
