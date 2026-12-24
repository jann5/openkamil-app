import assert from 'node:assert/strict';
import { test } from 'node:test';

import { pilnujPowrotu } from '../src/app/powrot.ts';

test('powrót z przeglądarki bez połączenia: dopiero po dłuższym wyjściu i chwili spokoju, a po końcu już nic', (t) => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] });
  const okno = new EventTarget() as unknown as Window;
  let ile = 0;
  const koniec = pilnujPowrotu(okno, () => (ile += 1));
  const wyjdz = () => okno.dispatchEvent(new Event('blur'));
  const wroc = () => okno.dispatchEvent(new Event('focus'));

  wroc(); // okno dostało fokus, choć nikt nie wychodził
  t.mock.timers.tick(10_000);
  wyjdz();
  t.mock.timers.tick(1000); // przeglądarka dopiero się otwiera
  wroc();
  t.mock.timers.tick(10_000);
  assert.equal(ile, 0);

  wyjdz();
  t.mock.timers.tick(4000);
  wroc();
  t.mock.timers.tick(4000);
  assert.equal(ile, 0); // jeszcze chwila na „połączono”
  wyjdz(); // wrócił do przeglądarki dokończyć
  t.mock.timers.tick(20_000);
  assert.equal(ile, 0);
  wroc();
  t.mock.timers.tick(5000);
  assert.equal(ile, 1);

  wyjdz();
  t.mock.timers.tick(4000);
  wroc();
  koniec();
  t.mock.timers.tick(10_000);
  assert.equal(ile, 1);
});
