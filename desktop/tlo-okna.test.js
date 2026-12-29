'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { TLO_STARTU, TLO_CIEMNE, tloOkna } = require('./tlo-okna');

const okno = () => ({ kolor: null, isDestroyed: () => false, setBackgroundColor(k) { this.kolor = k; } });
const nowyPlik = (t) => {
  const katalog = fs.mkdtempSync(path.join(os.tmpdir(), 'tlo-okna-'));
  t.after(() => fs.rmSync(katalog, { recursive: true }));
  return () => path.join(katalog, 'kolor.json');
};

test('okno ma kolor aplikacji, a następny start zaczyna od tego samego', (t) => {
  const plik = nowyPlik(t);
  const w = okno();
  const pierwszy = tloOkna(plik);
  assert.strictEqual(pierwszy.kolor(), TLO_STARTU);
  pierwszy.odStrony(w, '#0f0f0f');
  assert.strictEqual(w.kolor, '#0f0f0f');
  assert.strictEqual(tloOkna(plik).kolor(), '#0f0f0f');
  pierwszy.odStrony(w, '#f3f3f3'); // zmiana motywu przy otwartym oknie
  assert.strictEqual(w.kolor, '#f3f3f3');
  assert.strictEqual(tloOkna(plik).kolor(), '#f3f3f3');
});

test('zły kolor, zepsuty plik i zamknięte okno niczego nie psują', (t) => {
  const plik = nowyPlik(t);
  const w = okno();
  const tlo = tloOkna(plik);
  tlo.odStrony(w, '#0f0f0f');
  for (const zly of [null, 7, 'red', '#fff', 'url(x)']) tlo.odStrony(w, zly);
  assert.strictEqual(w.kolor, '#0f0f0f');
  tlo.odStrony({ isDestroyed: () => true }, '#f3f3f3');
  tlo.odStrony(null, '#0f0f0f');
  for (const zepsuty of ['', '{', 'null', '{"kolor":"red"}']) {
    fs.writeFileSync(plik(), zepsuty);
    assert.strictEqual(tloOkna(plik).kolor(), TLO_STARTU);
  }
  tloOkna(() => '/nie/ma/takiego/katalogu/kolor.json').odStrony(w, '#0f0f0f'); // brak zapisu nie zatrzymuje aplikacji
});

test('motyw „Jak system”: następny start patrzy, co system ma teraz, a nie co miał ostatnio', (t) => {
  const plik = nowyPlik(t);
  tloOkna(plik).odStrony(okno(), '#0f0f0f', true); // wieczorem system był ciemny
  assert.strictEqual(tloOkna(plik, () => false).kolor(), TLO_STARTU);
  assert.strictEqual(tloOkna(plik, () => true).kolor(), TLO_CIEMNE);
  tloOkna(plik).odStrony(okno(), '#0f0f0f', false); // ten sam kolor, ale teraz wybrany na stałe
  assert.strictEqual(tloOkna(plik, () => false).kolor(), TLO_CIEMNE);
});

test('pierwszy start po aktualizacji ma od razu kolor wybrany w aplikacji', async (t) => {
  for (const zapis of [null, '{"kolor":"#f3f3f3"}', '{"kolor":"#0f0f0f"}']) {
    const plik = nowyPlik(t);
    if (zapis) fs.writeFileSync(plik(), zapis);
    const dotad = tloOkna(plik).kolor();
    for (const [motyw, systemCiemny, kolor] of [
      ['ciemny', false, TLO_CIEMNE],
      ['jasny', true, TLO_STARTU],
      ['system', true, TLO_CIEMNE],
      ['system', false, TLO_STARTU],
      [null, true, dotad], // świeża instalacja albo brak odpowiedzi
      ['inny', true, dotad],
    ]) {
      const tlo = tloOkna(plik, () => systemCiemny);
      await tlo.przypomnij(async () => motyw);
      assert.strictEqual(tlo.kolor(), kolor, `${zapis} ${motyw} ${systemCiemny}`);
    }
  }
});

test('o motyw pytamy tylko raz: potem wystarcza zapis', async (t) => {
  const plik = nowyPlik(t);
  let pytania = 0;
  const zapytaj = async () => (pytania++, 'jasny');
  const pierwszy = tloOkna(plik);
  await pierwszy.przypomnij(zapytaj);
  pierwszy.odStrony(okno(), TLO_STARTU, false); // kolor bez zmian, a i tak trzeba zapisać
  await tloOkna(plik).przypomnij(zapytaj);
  assert.strictEqual(pytania, 1);
});

const ekran = fs.readFileSync(path.join(__dirname, 'ekran_startu.html'), 'utf8');

test('kolor startu jest ten sam, co na ekranie startu', () => {
  assert.ok(ekran.includes(`--tlo: ${TLO_STARTU};`));
  const strona = fs.readFileSync(path.join(__dirname, '..', 'web', 'aplikacja', 'src', 'app', 'tloOkna.ts'), 'utf8');
  assert.ok(strona.includes(`TLO_CIEMNE = '${TLO_CIEMNE}'`));
});

test('ekran startu nie liczy nic co klatkę: bez masek, rozmycia i cieni', () => {
  const styl = ekran.slice(ekran.indexOf('<style>'), ekran.indexOf('</style>'));
  assert.doesNotMatch(styl, /mask|filter|box-shadow|gradient/);
  assert.doesNotMatch(ekran, /<mask|<filter/);
});
