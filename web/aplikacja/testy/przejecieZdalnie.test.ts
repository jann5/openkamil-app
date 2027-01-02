import assert from 'node:assert/strict';
import { test } from 'node:test';
import { BladPrzejecia, ZerwanePolaczenie, kolejkaRuchow, miernikLacza, zPonowieniem, type Ruch } from '../src/app/przejecieZdalnie.ts';

const obraz = (bajty: number) => 'A'.repeat(Math.round(bajty / 0.75));

test('na wolnym łączu Kamil dostaje prośbę o mniejszy obraz, a na szybkim o większy', () => {
  const wolne = miernikLacza();
  wolne.zmierz(1000 + 7000, { czekal: 7000 }); // sama droga: 1 s
  wolne.zmierz(1000 + 1000 + 300, { czekal: 300, obraz: obraz(40 * 1024) }); // 40 KB w sekundę
  assert.ok(wolne.najwyzej < 26 * 1024, String(wolne.najwyzej));

  const szybkie = miernikLacza();
  const start = szybkie.najwyzej;
  szybkie.zmierz(60, { czekal: 20 });
  for (let i = 0; i < 6; i++) szybkie.zmierz(90, { czekal: 10, obraz: obraz(50 * 1024) });
  assert.ok(szybkie.najwyzej > start && szybkie.najwyzej <= 105 * 1024);
  szybkie.zmierz(90_000, { czekal: 0, obraz: obraz(50 * 1024) });
  assert.equal(szybkie.najwyzej, 24 * 1024); // mniejszy byłby nieczytelny
});

test('litery i przewijanie, które czekały w kolejce, idą jednym ruchem, a kolejność zostaje', async () => {
  const poszly: Ruch[] = [];
  let pusc = () => {};
  const k = kolejkaRuchow(async (r) => {
    poszly.push(r);
    if (poszly.length === 1) await new Promise<void>((ok) => (pusc = ok));
  });
  k.dodaj({ rodzaj: 'klik', x: 0.1, y: 0.1 });
  for (const t of ['a', 'b', 'c']) k.dodaj({ rodzaj: 'tekst', tekst: t });
  k.dodaj({ rodzaj: 'klawisz', klawisz: 'Enter', shift: false });
  for (let i = 0; i < 30; i++) k.dodaj({ rodzaj: 'kolko', x: 0.5, y: 0.5, dy: 90 });
  for (let i = 0; i < 10; i++) k.dodaj({ rodzaj: 'kolko', x: 0.5, y: 0.5, dy: 90 });
  pusc();
  await k.pusta();
  assert.deepEqual(
    poszly.map((r) => (r.rodzaj === 'tekst' ? r.tekst : r.rodzaj === 'kolko' ? r.dy : r.rodzaj)),
    ['klik', 'abc', 'klawisz', 2970, 630],
  );
});

test('po zerwanym połączeniu ponawiamy, a odmowy Kamila nie', async () => {
  let razy = 0;
  const bledy: unknown[] = [];
  const o = { zyje: () => true, onBlad: (e: unknown) => void bledy.push(e), coMs: 1 };
  await zPonowieniem(async () => {
    if (++razy < 3) throw new ZerwanePolaczenie('zerwane');
  }, o);
  assert.equal(razy, 3);
  assert.equal(bledy.length, 2);
  razy = 0;
  await assert.rejects(zPonowieniem(async () => (razy++, Promise.reject(new BladPrzejecia('stary ruch', false))), o), /stary ruch/);
  assert.equal(razy, 1);
  razy = 0;
  await assert.rejects(zPonowieniem(async () => (razy++, Promise.reject(new ZerwanePolaczenie('x'))), { ...o, doMs: 0 }));
  await assert.rejects(zPonowieniem(async () => (razy++, Promise.reject(new ZerwanePolaczenie('x'))), { ...o, zyje: () => false }));
  assert.equal(razy, 2);
});
