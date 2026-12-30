import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { poprawnyEmail } from '../src/onboarding/zgloszenie.ts';

const zrodlo = (sciezka: string) => readFileSync(new URL(sciezka, import.meta.url), 'utf8');

test('adres e-mail: bez literówek i nie za długi', () => {
  assert.equal(poprawnyEmail(' ola@firma.pl '), true);
  assert.equal(poprawnyEmail('ola@firma'), false);
  assert.equal(poprawnyEmail(`${'a'.repeat(250)}@b.pl`), false);
});

test('kreator nie udaje serwera ani połączeń: bez stawiania serwera, przykładowej firmy i okna zgody', () => {
  const k = zrodlo('../src/onboarding/Konfiguracja.tsx');
  assert.doesNotMatch(k, /Stawiam serwer|Lipa Studio|FROM_CHAT|<Consent/);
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
