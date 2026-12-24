import assert from 'node:assert/strict';
import { test } from 'node:test';
import { kolejkaZapisu, type StanZapisu } from '../src/app/kolejkaZapisu.ts';

const zapis = () => {
  let ok!: () => void;
  let zle!: (e: unknown) => void;
  const p = new Promise<void>((a, b) => { ok = a; zle = b; });
  return { p, ok, zle };
};
const chwila = () => new Promise((r) => setTimeout(r, 0));

test('szybkie zmiany zapisują się po kolei, a „Zapisano” mówi dopiero ostatnia', async () => {
  const stany: StanZapisu['co'][] = [];
  const wyslane: string[] = [];
  const k = kolejkaZapisu((s) => stany.push(s.co));
  const [a, b] = [zapis(), zapis()];
  void k.zapisz(() => { wyslane.push('a'); return a.p; });
  const koniec = k.zapisz(() => { wyslane.push('b'); return b.p; });
  await chwila();
  assert.deepEqual(wyslane, ['a'], 'druga zmiana czeka na pierwszą');
  a.ok();
  await chwila();
  assert.deepEqual(wyslane, ['a', 'b']);
  assert.deepEqual(stany, ['trwa', 'trwa']);
  b.ok();
  await koniec;
  assert.deepEqual(stany, ['trwa', 'trwa', 'zapisano']);
});

test('nieudany zapis pokazuje błąd i nie blokuje następnego', async () => {
  const stany: StanZapisu[] = [];
  const k = kolejkaZapisu((s) => stany.push(s));
  await k.zapisz(() => Promise.reject(new Error('sieć')));
  assert.equal(stany.at(-1)?.co, 'blad');
  await k.zapisz(() => Promise.resolve());
  assert.equal(stany.at(-1)?.co, 'zapisano');
});

test('po wyjściu z ekranu zapis się kończy, ale nic już nie pokazuje', async () => {
  const stany: StanZapisu['co'][] = [];
  let zapisane = false;
  const k = kolejkaZapisu((s) => stany.push(s.co));
  const koniec = k.zapisz(async () => { await chwila(); zapisane = true; });
  k.wyczysc();
  await koniec;
  assert.equal(zapisane, true);
  assert.deepEqual(stany, ['trwa', 'nic']);
});
