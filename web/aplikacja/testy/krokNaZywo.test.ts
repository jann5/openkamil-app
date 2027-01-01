import assert from 'node:assert/strict';
import { test } from 'node:test';

import { zKrokiem } from '../src/app/krokNaZywo.ts';

const ty = { id: 1, kto: 'ty', tekst: 'Zrób zestawienie' };
const praca = { id: 2, kto: 'pracuje', tekst: 'Czytam zlecenie' };

test('kroki na żywo dopisują się po kolei, a ten sam krok niczego nie zmienia', () => {
  const raz = zKrokiem([ty, praca], { wiadomosc: 2, tekst: 'Otwieram arkusz' });
  assert.deepEqual(raz, [ty, { ...praca, tekst: 'Otwieram arkusz', kroki: ['Otwieram arkusz'] }]);
  assert.equal(zKrokiem(raz!, { wiadomosc: 2, tekst: 'Otwieram arkusz ' }), null);
  const dwa = zKrokiem(raz!, { wiadomosc: 2, tekst: 'Liczę sumy' });
  assert.deepEqual(dwa![1].kroki, ['Otwieram arkusz', 'Liczę sumy']);
});

test('spóźniony krok nie zasłania odpowiedzi, a pusty nie kasuje poprzedniego', () => {
  const gotowe = { id: 2, kto: 'kamil', tekst: 'Gotowe' };
  assert.equal(zKrokiem([ty, gotowe], { wiadomosc: 2, tekst: 'Liczę sumy' }), null);
  assert.equal(zKrokiem([ty, gotowe], { wiadomosc: null, tekst: 'Liczę sumy' }), null);
  assert.equal(zKrokiem([ty, praca], { wiadomosc: 7, tekst: 'Krok z innej pracy' }), null);
  assert.equal(zKrokiem([ty, praca], { wiadomosc: 2, tekst: '' }), null);
});

test('komputer, który nie zna numeru wiadomości, dopisuje krok do trwającej pracy', () => {
  const po = zKrokiem([ty, praca, { id: 3, kto: 'ty', tekst: 'I jeszcze luty' }], { wiadomosc: null, tekst: 'Liczę sumy' });
  assert.equal(po![1].tekst, 'Liczę sumy');
});

test('stan planu to jedna linia na dole, a zdania idą nad nią', () => {
  const po = (m: typeof praca, tekst: string) => zKrokiem([ty, m], { wiadomosc: 2, tekst })![1] as typeof praca & { kroki: string[] };
  const raz = po(praca, '📋 Zrobione 0 z 2. Teraz: Kraków');
  const zdanie = po(raz, 'Sprawdzam Kraków.');
  assert.deepEqual(zdanie.kroki, ['Sprawdzam Kraków.', '📋 Zrobione 0 z 2. Teraz: Kraków']);
  assert.equal(zdanie.tekst, '📋 Zrobione 0 z 2. Teraz: Kraków');
  assert.deepEqual(po(zdanie, '📋 Zrobione 1 z 2. Teraz: Łódź').kroki, ['Sprawdzam Kraków.', '📋 Zrobione 1 z 2. Teraz: Łódź']);
  assert.equal(zKrokiem([ty, zdanie], { wiadomosc: 2, tekst: 'Sprawdzam Kraków.' }), null);
  assert.deepEqual(po(po(zdanie, '📋 Zrobione 2 z 2.'), 'Składam całość.').kroki, ['Sprawdzam Kraków.', 'Składam całość.']);
});
