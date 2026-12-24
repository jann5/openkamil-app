import assert from 'node:assert/strict';
import { test } from 'node:test';
import { czekaNiewyslany, KLUCZ_NIEWYSLANYCH, niewyslany, obserwujNiewyslane, wstawZdanie, zapiszNiewyslany } from '../src/app/niewyslane.ts';

const magazyn = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
};

test('niewysłany tekst wraca do swojego pola, a pusty zapis nie pozwala wrócić staremu szkicowi', () => {
  const m = magazyn();
  zapiszNiewyslany('start', 'Zrób zestawienie', m);
  zapiszNiewyslany('z1', 'Dopisz jeszcze', m);
  assert.equal(niewyslany('start', m), 'Zrób zestawienie');
  zapiszNiewyslany('z1', '', m);
  assert.equal(niewyslany('z1', m), '');
  assert.equal(niewyslany('z2', m), undefined);
});

test('usunięte zlecenie nie zostawia śladu, a stare pola znikają same', () => {
  const m = magazyn();
  zapiszNiewyslany('z1', 'tekst', m);
  zapiszNiewyslany('z1', null, m);
  assert.equal(m.getItem(KLUCZ_NIEWYSLANYCH), null);
  for (let i = 0; i < 60; i++) zapiszNiewyslany(`z${i}`, 'x', m);
  assert.equal(niewyslany('z0', m), undefined);
  assert.equal(niewyslany('z59', m), 'x');
});

test('zepsuty albo pełny magazyn nie psuje pola', () => {
  assert.equal(niewyslany('start', { ...magazyn(), getItem: () => '{zepsute' }), undefined);
  zapiszNiewyslany('start', 'x', {
    ...magazyn(),
    setItem: () => {
      throw new Error('pełny');
    },
  });
});

test('gotowe zdanie nie kasuje tego, co ktoś napisał, a przeglądane propozycje się wymieniają', () => {
  assert.equal(wstawZdanie('', 'Zrób ofertę'), 'Zrób ofertę');
  assert.equal(wstawZdanie('Mój tekst ', 'Zrób ofertę'), 'Mój tekst\n\nZrób ofertę');
  assert.equal(wstawZdanie('Mój tekst\n\nZrób ofertę', 'Zrób raport', 'Zrób ofertę'), 'Mój tekst\n\nZrób raport');
  assert.equal(wstawZdanie('Zrób ofertę', 'Zrób raport', 'Zrób ofertę'), 'Zrób raport');
  assert.equal(wstawZdanie('Zrób ofertę dla Anny', 'Zrób raport', 'Zrób ofertę'), 'Zrób ofertę dla Anny\n\nZrób raport');
  assert.equal(wstawZdanie('Naucz się. Zadanie: ', 'Naucz się. Zadanie: '), 'Naucz się. Zadanie: ');
});

test('spis rozmów wie, gdzie został niewysłany tekst, i dowiaduje się o wysłaniu', () => {
  const m = magazyn();
  let zmian = 0;
  const koniec = obserwujNiewyslane(() => zmian++);
  zapiszNiewyslany('z1', 'Dopisz', m);
  zapiszNiewyslany('z2', '  ', m);
  assert.deepEqual([czekaNiewyslany('z1', m), czekaNiewyslany('z2', m), czekaNiewyslany('z3', m)], [true, false, false]);
  zapiszNiewyslany('z1', '', m);
  assert.equal(czekaNiewyslany('z1', m), false);
  koniec();
  zapiszNiewyslany('z1', 'Znowu', m);
  assert.equal(zmian, 3);
});
