'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { SLOWNIKI, zeSciezki } = require('./teksty-przegladarki');
const { ustawJezyk } = require('./teksty-aplikacji');

const STRONY = ['pasek.html', 'podpowiedz.html', 'http_logowanie.html', 'logowanie.html'];
const POLSKIE = /[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]/;
const czytaj = (plik) => fs.readFileSync(path.join(__dirname, plik), 'utf8');
const bezKomentarzy = (kod) => kod.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|\s)\/\/.*$/gm, '$1');
const poAngielsku = (t) => {
  ustawJezyk('en');
  t.after(() => ustawJezyk('pl'));
};

test('strony okna mają wszystkie napisy w słowniku, w obu językach', () => {
  for (const plik of STRONY) {
    const kod = bezKomentarzy(czytaj(plik));
    assert.deepStrictEqual(kod.split('\n').filter((l) => POLSKIE.test(l)), [], plik);
    assert.match(kod, /<script src="teksty-przegladarki\.js"><\/script>/, plik);
    const stale = [...kod.matchAll(/data-t(?:-[a-z]+)?="([^"]+)"/g)].map((m) => m[1]);
    const wKodzie = [...kod.matchAll(/\bT\.([a-zA-Z0-9]+(?:\.[a-zA-Z0-9]+)?)/g)].map((m) => m[1]);
    assert.ok(stale.length && wKodzie.length, plik);
    for (const j of ['pl', 'en']) {
      for (const k of stale) assert.strictEqual(typeof zeSciezki(SLOWNIKI[j], k), 'string', `${plik} ${j}: ${k}`);
      for (const k of wKodzie) assert.notStrictEqual(zeSciezki(SLOWNIKI[j], k), undefined, `${plik} ${j}: ${k}`);
    }
  }
});

test('napisy w kodzie okna są w słowniku', () => {
  for (const plik of fs.readdirSync(__dirname).filter((p) => p.endsWith('.js') && !p.endsWith('.test.js'))) {
    const kod = bezKomentarzy(czytaj(plik));
    for (const [, k] of kod.matchAll(/\b(?:napisy\(\)|t\(\)\.przegladarka|dlaKamila)\.([a-zA-Z0-9]+(?:\.[a-zA-Z0-9]+)?)/g)) {
      if (k.startsWith('przegladarka') && plik !== 'pasek-przegladarek.js') continue; // t().przegladarka z teksty-aplikacji
      assert.notStrictEqual(zeSciezki(SLOWNIKI.pl, k), undefined, `${plik}: ${k}`);
    }
    for (const [, k] of kod.matchAll(/\bbledy\(\)\.([a-zA-Z0-9]+)/g)) assert.ok(SLOWNIKI.pl.bledy[k], `${plik}: bledy.${k}`);
  }
});

test('strony i napisy trafiają do instalatora', () => {
  const { files } = JSON.parse(czytaj('package.json')).build;
  for (const plik of [...STRONY, 'teksty-przegladarki.js']) assert.ok(files.includes(plik), plik);
});

test('nazwa pierwszej przeglądarki idzie za językiem, a nazwa od człowieka zostaje', (t) => {
  const katalog = fs.mkdtempSync(path.join(os.tmpdir(), 'przegladarki-en-'));
  t.after(() => fs.rmSync(katalog, { recursive: true, force: true }));
  const p = require('./przegladarki').utworz({ katalog });
  p.dodaj({ nazwa: 'Firma A' });
  poAngielsku(t);
  assert.deepStrictEqual(p.lista().map((w) => w.nazwa), ['Main', 'Firma A']);
  for (const nazwa of ['main', 'Główna']) assert.throws(() => p.dodaj({ nazwa }), /already a browser “Main”/);
  p.zmien('glowna', { nazwa: 'Biuro' });
  ustawJezyk('pl');
  assert.deepStrictEqual(p.lista().map((w) => w.nazwa), ['Biuro', 'Firma A']);
  assert.ok(p.dodaj({ nazwa: 'Główna' }));
});

test('prośba strony i błędy są po angielsku, a notatka dla Kamila zostaje po polsku', (t) => {
  poAngielsku(t);
  const paski = [];
  const m = require('./uprawnienia_stron').utworz({ prosba: (p) => `p${paski.push(p)}`, koniecProsby: () => {}, zegary: false });
  const prosi = (co, szczegoly = {}) => m.obsluz('k1', 'https://meet.firma.pl/', co, szczegoly, () => {});
  prosi('media', { mediaTypes: ['audio'] });
  prosi('media', { mediaTypes: ['video'] });
  prosi('media', { mediaTypes: ['audio', 'video'] });
  prosi('clipboard-read');
  prosi('geolocation');
  const P = SLOWNIKI.en.prosby;
  assert.deepStrictEqual(paski.map((p) => p.tytul), [P.mikrofon, P.kamera, P.mikrofonIKamera, P.schowek, P.polozenie].map((co) => P.dostep('meet.firma.pl', co)));
  assert.deepStrictEqual(paski[0].przyciski.map((p) => p.etykieta), [P.pozwol, P.zawsze, P.nie]);
  assert.strictEqual(m.notatki()[0].co, 'mikrofonu');
  assert.throws(() => require('./przypiete').utworz({ katalog: os.tmpdir() }).dodaj({ adres: '' }), /page address/);
});
