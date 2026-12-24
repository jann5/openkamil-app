'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { SLOWNIKI, wybierzJezyk, t } = require('./teksty-aplikacji');

/** Kształt słownika: klucze, a dla funkcji liczba argumentów. */
const ksztalt = (o) =>
  Object.fromEntries(
    Object.entries(o)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([k, v]) => [k, typeof v === 'function' ? `f${v.length}` : typeof v === 'object' ? ksztalt(v) : typeof v]),
  );

const napisy = (o) => Object.values(o).flatMap((v) => (typeof v === 'object' ? napisy(v) : [v]));

test('polski i angielski mają te same napisy', () => {
  assert.deepStrictEqual(ksztalt(SLOWNIKI.en), ksztalt(SLOWNIKI.pl));
  for (const s of [...napisy(SLOWNIKI.pl), ...napisy(SLOWNIKI.en)]) {
    if (typeof s === 'string') assert.ok(s.trim().length > 0);
  }
});

test('angielski bez polskich liter', () => {
  const przyklady = napisy(SLOWNIKI.en).map((s) => (typeof s === 'function' ? s(...Array(s.length).fill(2)) : s));
  for (const s of przyklady) assert.doesNotMatch(s, /[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]/, s);
});

test('wybór języka: zapisany, potem system, inaczej angielski', () => {
  assert.strictEqual(wybierzJezyk('en', ['pl-PL']), 'en');
  assert.strictEqual(wybierzJezyk(null, ['pl-PL', 'en-US']), 'pl');
  assert.strictEqual(wybierzJezyk(undefined, ['de-DE', 'en-GB']), 'en');
  assert.strictEqual(wybierzJezyk('xx', ['de-DE']), 'en');
  assert.strictEqual(wybierzJezyk(null, []), 'en');
});

test('odmiana folderów po polsku i po angielsku', () => {
  const pl = SLOWNIKI.pl.pliki.widzi;
  assert.deepStrictEqual([1, 2, 5, 12, 22, 25].map(pl), [
    'Kamil widzi: 1 folder', 'Kamil widzi: 2 foldery', 'Kamil widzi: 5 folderów',
    'Kamil widzi: 12 folderów', 'Kamil widzi: 22 foldery', 'Kamil widzi: 25 folderów',
  ]);
  assert.deepStrictEqual([1, 3].map(SLOWNIKI.en.pliki.widzi), ['Kamil sees: 1 folder', 'Kamil sees: 3 folders']);
});

test('poza Electronem (testy) napisy są po polsku', () => {
  assert.strictEqual(t(), SLOWNIKI.pl);
});

test('main.js nie ma już polskich napisów w menu i okienkach', () => {
  const kod = require('node:fs').readFileSync(require('node:path').join(__dirname, 'main.js'), 'utf8');
  const bezKomentarzy = kod.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '').replace(/console\.\w+\([^;]*;/g, '');
  const polskie = bezKomentarzy.split('\n').filter((l) => /['`"][^'`"]*[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]/.test(l));
  assert.deepStrictEqual(polskie, []);
});
