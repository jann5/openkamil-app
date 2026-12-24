import assert from 'node:assert/strict';
import { test } from 'node:test';
import { miejsceNaPlik, pasujeDoPola, wybierzPliki } from '../src/app/upuszczonyPlik.ts';

class W {
  parentElement: W | null = null;
  dzieci: W[];
  constructor(...dzieci: W[]) {
    this.dzieci = dzieci;
    for (const d of dzieci) d.parentElement = this;
  }
  contains(x: unknown): boolean {
    return x === this || this.dzieci.some((d) => d.contains(x));
  }
}
const pliki = (...n: string[]) => n.map((name) => ({ name, type: name.endsWith('.png') ? 'image/png' : '' }));

test('jedno miejsce na ekranie: plik można upuścić gdziekolwiek', () => {
  const [pole, opis] = [new W(), new W()];
  const ekran = new W(new W(opis), new W(pole));
  assert.equal(miejsceNaPlik(opis, [pole]), pole);
  assert.equal(miejsceNaPlik(ekran, [pole]), pole);
  assert.equal(miejsceNaPlik(null, [pole]), pole);
  assert.equal(miejsceNaPlik(opis, []), null);
});

test('dwa miejsca: liczy się to, nad którym jest kursor, a pomiędzy nimi nie zgadujemy', () => {
  const [a, b, nadA] = [new W(), new W(), new W()];
  const [grupaA, grupaB] = [new W(nadA, a), new W(b)];
  const ekran = new W(grupaA, grupaB);
  assert.equal(miejsceNaPlik(nadA, [a, b]), a);
  assert.equal(miejsceNaPlik(grupaB, [a, b]), b);
  assert.equal(miejsceNaPlik(ekran, [a, b]), null);
});

test('formularz w grupie, która ma własny przycisk', () => {
  const [wczytaj, zalacz, tresc, tytul] = [new W(), new W(), new W(), new W()];
  const grupa = new W(tytul, wczytaj, new W(tresc, zalacz));
  assert.equal(miejsceNaPlik(tresc, [wczytaj, zalacz]), zalacz);
  assert.equal(miejsceNaPlik(tytul, [wczytaj, zalacz]), null);
  assert.ok(grupa);
});

test('rodzaj pliku: końcówka bez względu na wielkość liter, obrazki po typie, puste przyjmuje wszystko', () => {
  assert.equal(pasujeDoPola({ name: 'CENNIK.XLSX', type: '' }, '.csv, .xlsx'), true);
  assert.equal(pasujeDoPola({ name: 'cennik.pdf', type: 'application/pdf' }, '.csv,.xlsx'), false);
  assert.equal(pasujeDoPola({ name: 'a.png', type: 'image/png' }, 'image/*'), true);
  assert.equal(pasujeDoPola({ name: 'a.csv', type: 'text/csv' }, 'text/csv'), true);
  assert.equal(pasujeDoPola({ name: 'cokolwiek', type: '' }, ''), true);
});

test('co wchodzi i co mówimy o reszcie', () => {
  const wiele = { accept: '.md,.zip', multiple: true };
  const jeden = { accept: '.csv,.xlsx', multiple: false };
  assert.deepEqual(wybierzPliki(pliki('a.md', 'b.zip'), wiele), { biore: pliki('a.md', 'b.zip'), uwaga: null });
  const czesc = wybierzPliki(pliki('a.md', 'b.png'), wiele);
  assert.deepEqual(czesc.biore, pliki('a.md'));
  assert.match(czesc.uwaga!, /Pominięte pliki: 1\. .*\.md, \.zip/);
  const zly = wybierzPliki(pliki('umowa.pdf'), jeden);
  assert.deepEqual(zly.biore, []);
  assert.match(zly.uwaga!, /\.csv, \.xlsx/);
  assert.deepEqual(wybierzPliki(pliki('a.csv', 'b.csv'), jeden).biore, []);
  assert.deepEqual(wybierzPliki(pliki('a.csv', 'b.png'), jeden).biore, pliki('a.csv'));
  assert.ok(wybierzPliki([], wiele).uwaga);
  const duzo = wybierzPliki(pliki(...Array.from({ length: 31 }, (_, i) => `${i}.txt`)), { accept: '', multiple: true });
  assert.equal(duzo.biore.length, 30);
  assert.ok(duzo.uwaga);
});
