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
