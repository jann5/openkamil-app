import assert from 'node:assert/strict';
import { test } from 'node:test';

import { etapDodawania, prosbaWyslana, zapamietajProsbe, zapomnijProsbe } from '../src/app/dodajSlacka.ts';

const czeka = { polaczony: false, czeka: true, sposob: null, nie_dodano: null };

test('okno wie, na czym stoi „Dodaj do Slacka”', () => {
  assert.equal(etapDodawania(czeka), 'czeka');
  assert.equal(etapDodawania({ polaczony: false, czeka: true }), 'czeka'); // starszy serwer bez nowego pola
  assert.equal(etapDodawania({ ...czeka, nie_dodano: 'anulowane' }), 'anulowane');
  assert.equal(etapDodawania({ ...czeka, czeka: false, nie_dodano: 'wygaslo' }), 'wygaslo');
  assert.equal(etapDodawania({ polaczony: true, czeka: false, sposob: 'przycisk' }), 'podlaczony');
});

test('odświeżanie zgody działającego Slacka: „Anuluj” ani koniec czasu nie wyglądają na sukces', () => {
  const dziala = { polaczony: true, sposob: 'przycisk' };
  assert.equal(etapDodawania({ ...dziala, czeka: true }), 'czeka');
  assert.equal(etapDodawania({ ...dziala, czeka: true, nie_dodano: 'anulowane' }), 'anulowane');
  assert.equal(etapDodawania({ ...dziala, czeka: false, nie_dodano: 'wygaslo' }), 'wygaslo');
  assert.equal(etapDodawania({ ...dziala, czeka: false, problem: 'inny_komputer' }), 'czeka');
  assert.equal(etapDodawania({ polaczony: true, czeka: false, sposob: 'tokeny' }), 'czeka');
});

test('prośba do administratora: wygrywa z „Anuluj”, ustępuje podłączeniu', () => {
  assert.equal(etapDodawania(czeka, true), 'zgoda_admina');
  assert.equal(etapDodawania({ ...czeka, nie_dodano: 'anulowane' }, true), 'zgoda_admina');
  assert.equal(etapDodawania({ polaczony: true, czeka: false, sposob: 'przycisk' }, true), 'podlaczony');
});

test('pamięć o prośbie: przeżywa zamknięcie okna, mija po dwóch tygodniach, nie psuje się bez pamięci', (t) => {
  const dane = new Map<string, string>();
  const pamiec = { getItem: (k: string) => dane.get(k) ?? null, setItem: (k: string, v: string) => void dane.set(k, v), removeItem: (k: string) => void dane.delete(k) };
  t.mock.timers.enable({ apis: ['Date'], now: 1_000_000 });
  assert.equal(prosbaWyslana(pamiec), false);
  zapamietajProsbe(pamiec);
  assert.equal(prosbaWyslana(pamiec), true);
  t.mock.timers.setTime(1_000_000 + 15 * 24 * 60 * 60 * 1000);
  assert.equal(prosbaWyslana(pamiec), false);
  zapamietajProsbe(pamiec);
  zapomnijProsbe(pamiec);
  assert.equal(prosbaWyslana(pamiec), false);
  const zablokowana = { getItem: () => { throw new Error('nie'); }, setItem: () => { throw new Error('nie'); }, removeItem: () => { throw new Error('nie'); } };
  zapamietajProsbe(zablokowana);
  zapomnijProsbe(zablokowana);
  assert.equal(prosbaWyslana(zablokowana), false);
});
