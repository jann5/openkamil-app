import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ID_WIECEJ, polozenie, ulozMenu, wejdz, type PozycjaMenu, type UlozoneMenu } from '../src/app/menuLogika.ts';

const nic = () => {};
const p = (id: string, x: Partial<PozycjaMenu> = {}): PozycjaMenu => ({ id, nazwa: id, onClick: nic, ...x });
const ids = (m: UlozoneMenu) => m.map((x) => (x === '-' ? '-' : x.id)).join(' ');

test('martwe pozycje, puste podmenu i zbędne linie znikają', () => {
  const m = ulozMenu(['-', p('a'), false, '-', null, '-', { id: 'martwa', nazwa: 'x' }, { id: 'puste', nazwa: 'x', podmenu: [false, '-'] }, p('b'), '-'], 'Więcej');
  assert.equal(ids(m), 'a - b');
});

test('usuwanie zawsze na dole, za linią', () => {
  assert.equal(ids(ulozMenu([p('usun', { niebezpieczne: true }), p('a'), p('b')], 'Więcej')), 'a b - usun');
});

test('najwyżej osiem wierszy, reszta w „Więcej”, usuwanie nadal widać', () => {
  const m = ulozMenu([...'abcdefghi'].map((x) => p(x)).concat(p('usun', { niebezpieczne: true })), 'Więcej');
  assert.equal(ids(m), 'a b c d e f - wiecej - usun');
  assert.equal(m.filter((x) => x !== '-').length, 8);
  assert.equal(ids(wejdz(m, [ID_WIECEJ]).lista), 'g h i');
  assert.equal(wejdz(m, [ID_WIECEJ]).tytul, 'Więcej');
});

test('osiem pozycji mieści się bez „Więcej”; rzadsze chowają się pierwsze', () => {
  assert.equal(ids(ulozMenu([...'abcdefgh'].map((x) => p(x)), 'Więcej')), 'a b c d e f g h');
  assert.equal(ids(ulozMenu([p('a', { wiecej: true }), p('b'), p('c', { wiecej: true })], 'Więcej')), 'b - wiecej');
  assert.equal(ids(ulozMenu([p('a'), p('b', { wiecej: true })], 'Więcej')), 'a b'); // dla jednej nie warto
});

test('podmenu, którego pozycja zniknęła, wraca do listy głównej', () => {
  const m = ulozMenu([p('a')], 'Więcej');
  assert.equal(wejdz(m, ['nie-ma']).lista, m);
});

test('menu mieści się w oknie przy każdej krawędzi', () => {
  const okno = { w: 400, h: 600 };
  const menu = { w: 240, h: 300 };
  assert.deepEqual(polozenie({ x: 50, y: 60 }, menu, okno), { left: 50, top: 60 });
  assert.deepEqual(polozenie({ x: 390, y: 590 }, menu, okno), { left: 152, top: 290 });
  assert.deepEqual(polozenie({ x: 10, y: 299 }, { w: 240, h: 500 }, okno), { left: 10, top: 92 });
  assert.deepEqual(polozenie({ left: 100, right: 128, top: 500, bottom: 528 }, menu, okno), { left: 92, top: 196 });
  assert.deepEqual(polozenie({ x: 0, y: 0 }, { w: 500, h: 700 }, okno), { left: 8, top: 8 });
});
