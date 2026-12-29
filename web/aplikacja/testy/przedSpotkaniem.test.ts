import assert from 'node:assert/strict';
import { test } from 'node:test';

import { gotoweJuzJest, ileWczesniej, opcjeWczesniej, wczesniejDlaSerwera } from '../src/app/przedSpotkaniem.ts';
import { slownik } from '../src/i18n/index.ts';

test('ile wcześniej: zwykłe słowa zamiast samych minut', () => {
  assert.equal(ileWczesniej(30), '30 min');
  assert.equal(ileWczesniej(60), '1 godz.');
  assert.equal(ileWczesniej(90), '90 min');
  const en = slownik('en').zaplanowane.spotkania;
  assert.deepEqual([en.minut(15), en.godzin(1), en.godzin(2)], ['15 min', '1 hour', '2 hours']);
});

test('czas ustawiony w rozmowie zostaje na liście, w kolejności i bez powtórek', () => {
  assert.deepEqual(opcjeWczesniej(45).map((o) => o.id), ['10', '15', '30', '45', '60', '120']);
  assert.deepEqual(opcjeWczesniej(30).map((o) => o.id), ['10', '15', '30', '60', '120']);
  assert.equal(wczesniejDlaSerwera('45'), '45 minut przed');
});

test('gotowe zadanie: działające przed wstrzymanym, a wstrzymane nie udaje włączonego', () => {
  const lista = [
    { id: '1', on: false, opis: 'a' },
    { id: '2', on: true, opis: 'a' },
    { id: '3', on: false, opis: 'b' },
  ];
  assert.equal(gotoweJuzJest(lista, (z) => z.opis === 'a')?.id, '2');
  assert.equal(gotoweJuzJest(lista, (z) => z.opis === 'b')?.on, false);
  assert.equal(gotoweJuzJest(lista, (z) => z.opis === 'c'), undefined);
});
