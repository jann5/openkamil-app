import assert from 'node:assert/strict';
import { test } from 'node:test';
import { litera, najblizszy, polozenie } from '../src/app/miejsceNaStronie.ts';

const r = (left: number, top: number, right: number, bottom: number) => ({ left, top, right, bottom });

test('kawałek tekstu wypełnia swoją ramkę, także obrócony', () => {
  // Strona dwa razy wyższa niż szersza: połowa szerokości to ćwierć wysokości, czyli 10 wysokości litery 0,025.
  assert.deepEqual(polozenie({ ramka: [0.1, 0.2, 0.5, 0.025], obrot: 0 }, 5, 0.5), { left: '10%', top: '20%', fontSize: '2.5cqh', transform: 'scaleX(2)' });
  const pion = { ramka: [0.1, 0.2, 0.05, 0.25] as [number, number, number, number] };
  assert.deepEqual(polozenie({ ...pion, obrot: 90 }, 10, 0.5), { left: '15%', top: '20%', fontSize: '2.5cqh', transform: 'rotate(90deg) scaleX(1)' });
  assert.deepEqual(polozenie({ ...pion, obrot: 270 }, 10, 0.5), { left: '10%', top: '45%', fontSize: '2.5cqh', transform: 'rotate(270deg) scaleX(1)' });
  assert.equal(polozenie({ ramka: [0, 0, 0, 0], obrot: 0 }, 0, 1).transform, 'scaleX(1)');
});

test('obok tekstu zaznacza się wiersz, na którego wysokości jest mysz', () => {
  const strona = [r(50, 100, 500, 120), r(50, 128, 120, 148), r(50, 156, 500, 176)];
  assert.equal(najblizszy(450, 138, strona), 1); // za krótkim wierszem
  assert.equal(najblizszy(10, 138, strona), 1); // na lewym marginesie
  assert.equal(najblizszy(200, 122, strona), 0); // między wierszami
  assert.equal(najblizszy(200, 900, strona), 2); // pod tekstem
  assert.equal(najblizszy(200, 900, []), -1);
});

test('w odstępie między akapitami nie przeskakuje do sąsiedniej kolumny', () => {
  const kolumny = [r(50, 100, 250, 120), r(50, 160, 250, 180), r(400, 130, 600, 150)];
  assert.equal(najblizszy(150, 138, kolumny), 0);
});

test('kursor staje przy bliższej krawędzi litery', () => {
  const dlugosc = (n: number) => n * 10;
  assert.equal(litera(-5, 4, dlugosc), 0);
  assert.equal(litera(14, 4, dlugosc), 1);
  assert.equal(litera(16, 4, dlugosc), 2);
  assert.equal(litera(400, 4, dlugosc), 4);
  assert.equal(litera(3, 0, dlugosc), 0);
});
