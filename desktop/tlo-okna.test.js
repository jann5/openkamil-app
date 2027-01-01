'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { TLO_STARTU, TLO_CIEMNE, dzis, tloOkna } = require('./tlo-okna');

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

test('cały film na start tylko raz dziennie, kolejne starty są krótkie', async (t) => {
  const plik = nowyPlik(t);
  assert.strictEqual(tloOkna(plik).film('2026-12-31'), 'pelny'); // świeża instalacja: pliku jeszcze nie ma
  const drugi = tloOkna(plik);
  assert.strictEqual(drugi.film('2026-12-31'), 'krotki');
  assert.strictEqual(drugi.film('2026-12-31'), 'krotki'); // zasłona po raz drugi w tym samym oknie
  assert.strictEqual(tloOkna(plik).film('2027-01-01'), 'pelny');
  assert.strictEqual(tloOkna(plik).film('2027-01-01'), 'krotki');
});

test('dzień filmu i kolor okna nie kasują się nawzajem', async (t) => {
  const plik = nowyPlik(t);
  tloOkna(plik).odStrony(okno(), TLO_CIEMNE, false);
  const tlo = tloOkna(plik);
  assert.strictEqual(tlo.film('2026-12-31'), 'pelny');
  assert.strictEqual(tloOkna(plik).kolor(), TLO_CIEMNE);
  tlo.odStrony(okno(), TLO_STARTU, true);
  assert.strictEqual(tloOkna(plik).film('2026-12-31'), 'krotki');

  const swiezy = nowyPlik(t);
  const pierwszy = tloOkna(swiezy);
  pierwszy.film('2026-12-31');
  await pierwszy.przypomnij(async () => 'ciemny'); // film nie udaje, że motyw jest już znany
  assert.strictEqual(pierwszy.kolor(), TLO_CIEMNE);
  assert.strictEqual(pierwszy.film('2026-12-31'), 'krotki');
});

test('bez zapisu dnia aplikacja i tak startuje', () => {
  const tlo = tloOkna(() => '/nie/ma/takiego/katalogu/kolor.json');
  assert.strictEqual(tlo.film('2026-12-31'), 'pelny');
  assert.strictEqual(tlo.film('2026-12-31'), 'krotki');
});

test('wolny komputer: przez tydzień sama ikona, potem film jeszcze raz', (t) => {
  const plik = nowyPlik(t);
  const start = (wersja = '1.0.0/7') => tloOkna(plik, () => false, wersja);
  const pierwszy = start();
  assert.strictEqual(pierwszy.film('2026-12-31'), 'pelny');
  pierwszy.nieNadaza('2026-12-31');
  assert.strictEqual(pierwszy.film('2026-12-31'), 'ikona'); // okno otwarte od nowa bez wyłączania aplikacji
  assert.strictEqual(start().film('2026-12-31'), 'ikona');
  assert.strictEqual(start().film('2027-01-06'), 'ikona');
  assert.strictEqual(start().film('2027-01-07'), 'pelny');
  assert.strictEqual(start().film('2027-01-07'), 'krotki'); // tym razem nadążył
  start().nieNadaza('2027-01-07');
  assert.strictEqual(start().film('2027-01-08'), 'ikona');
  assert.strictEqual(start('1.0.0/8').film('2027-01-08'), 'pelny'); // po aktualizacji
});

test('zapis o wolnym komputerze nie psuje koloru, a zły zapis i cofnięty zegar nie wyłączają filmu', (t) => {
  const plik = nowyPlik(t);
  const tlo = tloOkna(plik);
  tlo.nieNadaza('2026-12-31');
  tlo.odStrony(okno(), TLO_CIEMNE, false);
  assert.strictEqual(tloOkna(plik).kolor(), TLO_CIEMNE);
  assert.strictEqual(tloOkna(plik).film('2027-01-01'), 'ikona');
  assert.strictEqual(tloOkna(plik).film('2026-12-01'), 'pelny');
  for (const wolny of [true, null, 'x', {}, { dzien: 'wczoraj', wersja: '' }]) {
    fs.writeFileSync(plik(), JSON.stringify({ kolor: TLO_CIEMNE, wolny }));
    assert.strictEqual(tloOkna(plik).film('2026-12-31'), 'pelny');
  }
});

test('dzień liczy się według zegara na tym komputerze', () => {
  assert.strictEqual(dzis(new Date(2027, 0, 5, 0, 1)), '2027-01-05');
  assert.strictEqual(dzis(new Date(2027, 0, 5, 23, 59)), '2027-01-05');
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
