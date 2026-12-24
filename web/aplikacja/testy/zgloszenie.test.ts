import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { ZAPISY_WYLACZONE, adresZgloszen, czytajStan, komunikatZapisu, poprawnyEmail, trescZgloszenia } from '../src/onboarding/zgloszenie.ts';

const zrodlo = (sciezka: string) => readFileSync(new URL(sciezka, import.meta.url), 'utf8');

test('aplikacja i localhost zapisują w openkamil.com, strona w swojej centrali', () => {
  assert.equal(adresZgloszen(true, 'http://127.0.0.1:47615'), 'https://openkamil.com/zgloszenia');
  assert.equal(adresZgloszen(false, 'http://localhost:4330'), 'https://openkamil.com/zgloszenia');
  assert.equal(adresZgloszen(false, 'https://openkamil.com'), 'https://openkamil.com/zgloszenia');
  assert.equal(adresZgloszen(false, 'https://podglad.example.workers.dev'), 'https://podglad.example.workers.dev/zgloszenia');
});

test('bez polityki prywatności zapisy są wyłączone, nawet z włączonym przełącznikiem', () => {
  assert.deepEqual(czytajStan(null), ZAPISY_WYLACZONE);
  assert.deepEqual(czytajStan('x'), ZAPISY_WYLACZONE);
  assert.equal(czytajStan({ wlaczone: true, polityka: null, turnstile: null }).wlaczone, false);
  assert.equal(czytajStan({ wlaczone: true, polityka: 'http://niebezpieczna.example/p' }).wlaczone, false);
  assert.equal(czytajStan({ wlaczone: 'true', polityka: 'https://openkamil.com/prywatnosc' }).wlaczone, false);
  assert.deepEqual(czytajStan({ wlaczone: true, polityka: 'https://openkamil.com/prywatnosc', turnstile: ' 0xKLUCZ ' }), {
    wlaczone: true,
    polityka: 'https://openkamil.com/prywatnosc',
    turnstile: '0xKLUCZ',
  });
});

test('treść zgłoszenia zgodna z centralą: zgoda, źródło, pułapka, token tylko gdy jest', () => {
  assert.deepEqual(trescZgloszenia('  ola@firma.pl ', ''), { email: 'ola@firma.pl', zgoda: true, zrodlo: 'serwer-ue', jezyk: 'pl', www: '' });
  assert.equal(trescZgloszenia('a@b.pl', '', 'tok').turnstile, 'tok');
  assert.equal('turnstile' in trescZgloszenia('a@b.pl', '', null), false);
  assert.equal(poprawnyEmail('ola@firma.pl'), true);
  assert.equal(poprawnyEmail('ola@firma'), false);
  assert.equal(poprawnyEmail(`${'a'.repeat(250)}@b.pl`), false);
});

test('komunikat po zapisie: najpierw „detail” z centrali, inaczej prosty tekst', () => {
  assert.equal(komunikatZapisu(201).ok, true);
  assert.deepEqual(komunikatZapisu(400, 'Brak zgody.'), { ok: false, tekst: 'Brak zgody.' });
  assert.equal(komunikatZapisu(429).tekst, 'Za dużo prób. Spróbuj za godzinę.');
  assert.equal(komunikatZapisu(503).tekst, 'Zapisy ruszą wkrótce.');
  assert.equal(komunikatZapisu(500, { blad: 'x' }).tekst, 'Nie udało się zapisać. Spróbuj za chwilę.');
});

test('kreator nie udaje serwera ani połączeń: bez stawiania serwera, przykładowej firmy i okna zgody', () => {
  const k = zrodlo('../src/onboarding/Konfiguracja.tsx');
  assert.doesNotMatch(k, /Stawiam serwer|Lipa Studio|FROM_CHAT|<Consent/);
  assert.match(k, /<SerwerWkrotce /);
  const dane = zrodlo('../src/onboarding/data.ts');
  assert.doesNotMatch(dane, /googlecalendar|googlesheets|googledrive|hubspot|stripe|shopify/i);
  // Katalog w danych przykładowych: tylko poczta.
  assert.doesNotMatch(zrodlo('../src/app/dane.ts'), /Kalendarz Google|Arkusze Google|HubSpot|Shopify|Stripe/);
  assert.doesNotMatch(zrodlo('../src/app/Ustawienia.tsx'), /Przeglądaj katalog/);
});

test('Teams bez „Wkrótce” na listach: pokazuje się dopiero, gdy działa albo jest podłączony', () => {
  assert.doesNotMatch(zrodlo('../src/app/Ustawienia.tsx'), /'Wkrótce' : 'Nie połączono'/);
  assert.doesNotMatch(zrodlo('../src/app/Aplikacja.tsx'), /'Wkrótce' : 'Nie połączono'/);
  assert.doesNotMatch(zrodlo('../src/onboarding/Konfiguracja.tsx'), /Microsoft Teams wkrótce/);
});
