import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { limitZnany, modelDoZlecenia, napisWysilku, ustalWybor } from '../src/app/drobiazgi.ts';

test('tytuł karty to „OpenKamil”, bez „makiety”', () => {
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  assert.match(html, /<title>OpenKamil<\/title>/);
  assert.doesNotMatch(html, /makieta/i);
});

test('pole modelu nie mówi dwa razy „Domyślny”', () => {
  const model = { wysilki: [{ id: 'low' }, { id: 'high' }] };
  assert.equal(napisWysilku({ wysilek: null, model }), null);
  // Ta sama nazwa co w menu i u dostawcy (słowniczek: Thinking).
  assert.equal(napisWysilku({ wysilek: 'high', model }), 'High');
  assert.equal(napisWysilku({ wysilek: 'high', model: { wysilki: [] } }), null);
  assert.equal(napisWysilku(null), null);
});

test('bez liczby limitu nie ma kółka, które wygląda jak niekończące się ładowanie', () => {
  assert.equal(limitZnany(-1), false);
  assert.equal(limitZnany(0), true);
  assert.equal(limitZnany(56), true);
});

test('bez wyboru model domyślny z poziomem Medium, a wybranego modelu nikt nie podmienia', () => {
  const w = (...ids: string[]) => ids.map((id) => ({ id }));
  const katalog = [
    { slug: 'plan', domyslny_wysilek: null, wysilki: w('low', 'medium', 'high', 'max') },
    { slug: 'opus', domyslny_wysilek: null, wysilki: w('low', 'medium', 'high', 'max') },
    { slug: 'sonnet', zalecany: true, domyslny_wysilek: null, wysilki: w('low', 'medium', 'high', 'max') },
  ];
  const bez = ustalWybor(katalog);
  assert.equal(bez?.model.slug, 'sonnet');
  assert.equal(bez?.wysilek, 'medium');
  assert.equal(bez?.zalecane, true);
  // Najmocniejszy tylko wybrany wprost; powrót do domyślnego: pusty wybór.
  const plan = ustalWybor(katalog, { model: 'plan', wysilek: 'max' });
  assert.equal(plan?.model.slug, 'plan');
  assert.equal(plan?.wysilek, 'max');
  assert.equal(plan?.zalecane, false);
  assert.equal(ustalWybor(katalog, { model: null, wysilek: null })?.zalecane, true);
  // Model, którego konto już nie podaje: zostaje wybrany pod swoją nazwą, nie zmienia się po cichu na domyślny.
  const zniknal = ustalWybor(katalog, { model: 'zniknal', wysilek: 'max' });
  assert.equal(zniknal?.model.slug, 'zniknal');
  assert.equal(zniknal?.model.nazwa, 'zniknal');
  assert.equal(zniknal?.wysilek, 'max');
  assert.equal(zniknal?.zalecane, false);
  // Poziom spoza modelu: domyślny.
  assert.equal(ustalWybor(katalog, { model: 'opus', wysilek: 'ultra' })?.wysilek, 'medium');
  // Katalog bez oznaczenia (starszy serwer): pierwszy model; bez „medium”: domyślny modelu.
  assert.equal(ustalWybor([{ slug: 'a', domyslny_wysilek: 'low', wysilki: w('low', 'high') }])?.wysilek, 'low');
  assert.equal(ustalWybor([]), null);
});

test('do zlecenia idzie tylko model wybrany przez człowieka', () => {
  assert.equal(modelDoZlecenia(undefined, 'sonnet'), null);
  assert.equal(modelDoZlecenia({ model: null }, 'sonnet'), null); // zmieniony sam poziom „Thinking”
  assert.equal(modelDoZlecenia({ model: 'sonnet' }, 'sonnet'), 'sonnet'); // wybrany wprost, choć to też domyślny
  assert.equal(modelDoZlecenia({ model: 'zniknal' }, 'zniknal'), 'zniknal');
});
