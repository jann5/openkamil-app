'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const { pozycjeMenu, pikseleKropki, kartaDoPokazania } = require('./pasek-przegladarek');
const { BARWY, KOLORY, GLOWNA } = require('./przegladarki');

const A = { id: 'a', nazwa: 'Nowak & Syn', kolor: 'zielony' };
const LISTA = [{ id: GLOWNA, nazwa: 'Główna', kolor: 'niebieski' }, A, { id: 'b', nazwa: 'Prywatne', kolor: 'rozowy', prywatna: true }];

function menu(biezaca) {
  const kroki = [];
  const krok = (co) => (id) => kroki.push([co, id]);
  const akcje = { wybierz: krok('wybierz'), dodaj: krok('dodaj'), zmien: krok('zmien'), usun: krok('usun') };
  return { kroki, pozycje: pozycjeMenu({ lista: LISTA, biezaca, akcje, ikona: (k) => k }) };
}

test('menu: przeglądarki z kolorem i znakiem wyboru, dodawanie, zmiana i usuwanie tej, w której jest człowiek', () => {
  const { pozycje, kroki } = menu('a');
  assert.deepStrictEqual(
    pozycje.map((p) => p.label || '-'),
    ['Główna', 'Nowak && Syn', 'Prywatne (tylko Ty)', '-', 'Dodaj przeglądarkę…', 'Zmień „Nowak && Syn”…', 'Usuń „Nowak && Syn”…'],
  );
  assert.deepStrictEqual(pozycje.slice(0, 3).map((p) => [p.checked, p.icon]), [[false, 'niebieski'], [true, 'zielony'], [false, 'rozowy']]);
  for (const i of [2, 4, 5, 6]) pozycje[i].click();
  assert.deepStrictEqual(kroki, [['wybierz', 'b'], ['dodaj', undefined], ['zmien', 'a'], ['usun', 'a']]);
});

test('pierwszej przeglądarki nie da się usunąć, więc menu tego nie proponuje', () => {
  assert.ok(!menu(GLOWNA).pozycje.some((p) => /^Usuń/.test(p.label || '')));
});

test('po zamknięciu karty zostajemy w tej samej przeglądarce, a wybór nigdy nie pokazuje karty z innej', () => {
  const karty = [{ id: 'k1', przegladarka: 'a' }, { id: 'k2', przegladarka: 'a' }, { id: 'k3', przegladarka: 'b' }];
  assert.strictEqual(kartaDoPokazania(karty, 'a', 'k1'), 'k1');
  assert.strictEqual(kartaDoPokazania(karty, 'a', 'k9'), 'k2');
  assert.strictEqual(kartaDoPokazania(karty, 'c', undefined), 'k3');
  assert.strictEqual(kartaDoPokazania(karty, 'c', undefined, { tylkoTa: true }), null);
  assert.strictEqual(kartaDoPokazania([], 'a', 'k1'), null);
});

test('kropka: pełny kolor w środku, przezroczyste rogi', () => {
  const bok = 32;
  const d = pikseleKropki('zielony', bok);
  const srodek = (16 * bok + 16) * 4;
  assert.strictEqual(`#${[2, 1, 0].map((i) => d[srodek + i].toString(16).padStart(2, '0')).join('')}`, BARWY.zielony);
  assert.strictEqual(d[srodek + 3], 255);
  assert.strictEqual(d[3], 0);
});

test('Kamil i aplikacja znają te same kolory', () => {
  const py = fs.readFileSync(path.join(__dirname, '../src/openkamil/przegladarka/przegladarki.py'), 'utf8');
  const wPy = [...py.matchAll(/^ {4}"(\w+)": "(#[0-9a-f]{6})",$/gm)].map((m) => [m[1], m[2]]);
  assert.deepStrictEqual(wPy, Object.entries(BARWY));
  assert.strictEqual(KOLORY.length, 8);
});
