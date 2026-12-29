'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const u = require('./uprawnienia_stron');

/** Menedżer z udawanym paskiem okna: `paski` to pokazane prośby, `kliknij(wybor)` wybiera w ostatniej. */
function menedzer(opcje = {}) {
  const paski = new Map();
  let nr = 0;
  const m = u.utworz({
    prosba: (p) => {
      const id = `p${++nr}`;
      paski.set(id, p);
      return id;
    },
    koniecProsby: (id) => paski.delete(id),
    zegary: false,
    ...opcje,
  });
  const kliknij = (wybor) => [...paski.values()].at(-1).wybierz(wybor);
  return { m, paski, kliknij };
}
const czekaj = () => new Promise((r) => setImmediate(r));

test('schowek do zapisu, pełny ekran i ciasteczka osadzonej strony działają od razu, bez paska', () => {
  const { m, paski } = menedzer();
  for (const co of ['clipboard-sanitized-write', 'fullscreen', 'storage-access']) {
    let wynik = null;
    m.obsluz('k1', 'https://firma.pl/', co, {}, (t) => (wynik = t));
    assert.strictEqual(wynik, true, co);
  }
  assert.strictEqual(paski.size, 0);
  assert.deepStrictEqual(m.notatki(), []);
});

test('mikrofon czeka na Pozwól w pasku, a Kamil dostaje notatkę „czeka”, potem „pozwolono”', async () => {
  const { m, paski, kliknij } = menedzer();
  const wyniki = [];
  m.obsluz('k1', 'https://meet.firma.pl/pokoj', 'media', { mediaTypes: ['audio'] }, (t) => wyniki.push(t));
  assert.strictEqual(paski.size, 1);
  const [pasek] = paski.values();
  assert.match(pasek.tytul, /meet\.firma\.pl chce dostępu do mikrofonu/);
  assert.deepStrictEqual(pasek.przyciski.map((p) => p.etykieta), ['Pozwól', 'Zawsze na tej stronie', 'Nie']);
  assert.deepStrictEqual(m.czekajace('k1'), [{ co: 'mikrofonu' }]);
  assert.deepStrictEqual(m.notatki().map((n) => n.stan), ['czeka']);
  kliknij('raz');
  await czekaj();
  assert.deepStrictEqual(wyniki, [true]);
  assert.strictEqual(paski.size, 0);
  assert.deepStrictEqual(m.notatki().map((n) => n.stan), ['pozwolono']);
});

test('Nie: strona dostaje odmowę, a Kamil wie dlaczego', () => {
  const { m, kliknij } = menedzer();
  const wyniki = [];
  m.obsluz('k1', 'https://mapa.pl/', 'geolocation', {}, (t) => wyniki.push(t));
  kliknij('nie');
  assert.deepStrictEqual(wyniki, [false]);
  assert.deepStrictEqual(m.notatki().map((n) => n.stan), ['czeka', 'odmowa']);
});

test('druga taka sama prośba dokłada się do paska zamiast pokazywać drugi', async () => {
  const { m, paski, kliknij } = menedzer();
  const wyniki = [];
  m.obsluz('k1', 'https://firma.pl/', 'clipboard-read', {}, (t) => wyniki.push(t));
  m.obsluz('k1', 'https://firma.pl/', 'clipboard-read', {}, (t) => wyniki.push(t));
  assert.strictEqual(paski.size, 1);
  kliknij('raz');
  await czekaj();
  assert.deepStrictEqual(wyniki, [true, true]);
});

test('„Zawsze na tej stronie” zapamiętuje zgodę w pliku (tylko dla właściciela) i działa po restarcie', async () => {
  const plikZgod = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'uprawnienia-test-')), 'zgody.json');
  const { m, kliknij } = menedzer({ plikZgod });
  m.obsluz('k1', 'https://firma.pl/a', 'clipboard-read', {}, () => {});
  kliknij('zawsze');
  await czekaj();
  assert.deepStrictEqual(JSON.parse(fs.readFileSync(plikZgod, 'utf8')), { 'https://firma.pl': ['clipboard-read'] });
  if (process.platform !== 'win32') assert.strictEqual(fs.statSync(plikZgod).mode & 0o777, 0o600);
  const po = menedzer({ plikZgod });
  let wynik = null;
  po.m.obsluz('k2', 'https://firma.pl/b', 'clipboard-read', {}, (t) => (wynik = t));
  assert.strictEqual(wynik, true);
  assert.strictEqual(po.paski.size, 0);
  let inna = null;
  po.m.obsluz('k2', 'https://obca.pl/', 'clipboard-read', {}, (t) => (inna = t));
  assert.strictEqual(inna, null, 'inna strona nadal pyta');
  assert.strictEqual(po.paski.size, 1);
});

test('system macOS odmówił mikrofonu: notatka mówi o ustawieniach, nie o odmowie człowieka', async () => {
  const { m, kliknij } = menedzer({ dostepSystemu: async () => false });
  const wyniki = [];
  m.obsluz('k1', 'https://meet.firma.pl/', 'media', { mediaTypes: ['audio'] }, (t) => wyniki.push(t));
  kliknij('raz');
  await czekaj();
  assert.deepStrictEqual(wyniki, [false]);
  assert.deepStrictEqual(m.notatki().map((n) => n.stan), ['czeka', 'system_odmowil']);
});

test('aplikacja bez opisu kamery w Info.plist: odmowa z notatką zamiast zamknięcia aplikacji przez macOS', () => {
  const { m, paski } = menedzer({ moznaMedia: (typ) => typ !== 'camera' });
  let wynik = null;
  m.obsluz('k1', 'https://meet.firma.pl/', 'media', { mediaTypes: ['video'] }, (t) => (wynik = t));
  assert.strictEqual(wynik, false);
  assert.strictEqual(paski.size, 0);
  assert.deepStrictEqual(m.notatki().map((n) => [n.stan, n.co]), [['brak_w_aplikacji', 'kamery']]);
});

test('reszta zablokowana, ale nigdy po cichu: notatka z powodem i tym, co zrobić zamiast', () => {
  const { m } = menedzer();
  let wynik = null;
  m.obsluz('k1', 'https://firma.pl/', 'notifications', {}, (t) => (wynik = t));
  assert.strictEqual(wynik, false);
  const [n] = m.notatki();
  assert.strictEqual(n.stan, 'zablokowane');
  assert.strictEqual(n.strona, 'firma.pl');
  assert.match(n.zamiast, /odczytem/);
});

test('zamknięta karta: jej paski znikają, a strona dostaje odmowę', () => {
  const { m, paski } = menedzer();
  const wyniki = [];
  m.obsluz('k1', 'https://firma.pl/', 'geolocation', {}, (t) => wyniki.push(t));
  m.obsluz('k2', 'https://firma.pl/', 'geolocation', {}, () => {});
  m.zamknietaKarta('k1');
  assert.deepStrictEqual(wyniki, [false]);
  assert.strictEqual(paski.size, 1);
  assert.deepStrictEqual(m.czekajace('k1'), []);
});

test('opis: mikrofon i kamera w dopełniaczu', () => {
  assert.strictEqual(u.opis('media', { mediaTypes: ['audio', 'video'] }).co, 'mikrofonu i kamery');
  assert.deepStrictEqual(u.opis('media', { mediaTypes: ['video'] }).klucze, ['media:video']);
});
