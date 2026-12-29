'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const n = require('./nowosci');

const lista = ['e', 'd', 'c', 'b', 'a', 'z', 'y'].map((id) => ({ id, nowe: [id] }));
const ids = (l) => l.map((w) => w.id);

test('świeża instalacja: nic', () => {
  assert.deepStrictEqual(n.doPokazania(lista, null, false), []);
});

test('aktualizacja ze starszej wersji bez tego ekranu: najnowszy wpis', () => {
  assert.deepStrictEqual(ids(n.doPokazania(lista, null, true)), ['e']);
});

test('już widziane: nic', () => {
  assert.deepStrictEqual(n.doPokazania(lista, 'e', true), []);
});

test('nowsze wpisy od widzianego', () => {
  assert.deepStrictEqual(ids(n.doPokazania(lista, 'c', true)), ['e', 'd']);
});

test('nieznane id: tylko najnowszy', () => {
  assert.deepStrictEqual(ids(n.doPokazania(lista, 'nie-ma', true)), ['e']);
});

test('długa przerwa: najwyżej NAJWIECEJ', () => {
  assert.strictEqual(n.doPokazania(lista, 'y', true).length, n.NAJWIECEJ);
});

test('pusta lista: nic', () => {
  assert.deepStrictEqual(n.doPokazania([], null, true), []);
});

test('prawdziwy nowosci.json: poprawny, unikalne id, daty, każdy wpis niepusty', () => {
  const surowe = JSON.parse(fs.readFileSync(path.join(__dirname, 'nowosci.json'), 'utf8'));
  const w = n.wpisy();
  assert.ok(w.length >= 1);
  assert.strictEqual(w.length, surowe.length, 'każdy wpis w pliku musi przejść walidację');
  assert.strictEqual(new Set(ids(w)).size, w.length);
  for (const x of w) {
    assert.match(x.data, /^\d{4}-\d{2}-\d{2}$/);
    for (const c of ['nowe', 'ulepszone', 'naprawione']) {
      for (const t of [...(x[c] || []), ...(x.en?.[c] || [])]) assert.ok(t.trim().length > 5);
      if (x.en) assert.strictEqual(x.en[c]?.length, x[c]?.length, 'po angielsku tyle samo punktów co po polsku');
    }
    assert.strictEqual('en' in x, 'en' in surowe.find((s) => s.id === x.id), 'angielski opis w pliku musi być poprawny');
  }
  const daty = w.map((x) => x.data);
  assert.deepStrictEqual(daty, [...daty].sort().reverse(), 'najnowszy wpis na górze');
});

test('wpisy: zły plik nie psuje startu', () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'nowosci-'));
  try {
    const p = path.join(k, 'n.json');
    fs.writeFileSync(p, '{ to nie json');
    assert.deepStrictEqual(n.wpisy(p), []);
    fs.writeFileSync(p, JSON.stringify([{ id: 'ok', nowe: ['x'] }, { id: 'zle', nowe: 'tekst' }, { nowe: ['bez id'] }, { id: 'pusty' }]));
    assert.deepStrictEqual(ids(n.wpisy(p)), ['ok']);
    assert.deepStrictEqual(n.wpisy(path.join(k, 'brak.json')), []);
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});

test('wpisy: angielski opis zostaje, a zły albo pusty odpada bez utraty wpisu', () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'nowosci-'));
  try {
    const p = path.join(k, 'n.json');
    const en = { nowe: ['new'] };
    const zle = [null, 'tekst', 7, [], {}, { nowe: [] }, { nowe: 'new' }, { nowe: ['new', 1] }, { nowe: ['new'], ulepszone: {} }];
    fs.writeFileSync(p, JSON.stringify([{ id: 'ok', nowe: ['x'], en }, { id: 'bez', nowe: ['x'] }, ...zle.map((e, i) => ({ id: `z${i}`, nowe: ['x'], en: e })), { id: 'tylko-en', en }]));
    assert.deepStrictEqual(n.wpisy(p), [{ id: 'ok', nowe: ['x'], en }, { id: 'bez', nowe: ['x'] }, ...zle.map((_, i) => ({ id: `z${i}`, nowe: ['x'] }))]);
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});

test('widziane / zapamietaj', () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'nowosci-'));
  try {
    assert.strictEqual(n.widziane(k), null);
    n.zapamietaj(k, 'abc');
    assert.strictEqual(n.widziane(k), 'abc');
    fs.writeFileSync(path.join(k, 'nowosci-widziane.json'), 'zepsute');
    assert.strictEqual(n.widziane(k), null);
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});

test('okienko czeka, aż ekran startu zejdzie, i nie wraca, gdy ktoś przeczytał je w tym czasie', async (t) => {
  const Module = require('node:module');
  const wczytaj = Module._load;
  t.after(() => (Module._load = wczytaj));
  const ipc = {};
  const dodaj = (nazwa, f) => (ipc[nazwa] = f);
  Module._load = (id, ...reszta) => (id === 'electron' ? { ipcMain: { handle: dodaj, on: dodaj } } : wczytaj(id, ...reszta));
  const katalog = fs.mkdtempSync(path.join(os.tmpdir(), 'nowosci-'));
  n.poStarcie({ katalog, aktualizacja: true });
  let zejdz;
  const start = new Promise((r) => (zejdz = r));
  n.wlacz({ ekran: (e) => e !== 'obcy', poStarcieEkranu: () => start });
  assert.deepStrictEqual(await ipc['nowosci-stan']('obcy'), { wpisy: [] }); // obca strona nie czeka i nic nie dostaje
  let odpowiedz = null;
  const pytanie = ipc['nowosci-stan']('okno').then((o) => (odpowiedz = o));
  await new Promise((r) => setImmediate(r));
  assert.strictEqual(odpowiedz, null);
  zejdz();
  await pytanie;
  assert.strictEqual(odpowiedz.poAktualizacji, true);
  assert.ok(odpowiedz.wpisy.length);
  ipc['nowosci-przeczytane']('okno');
  assert.deepStrictEqual(await ipc['nowosci-stan']('okno'), { wpisy: [] });
});
