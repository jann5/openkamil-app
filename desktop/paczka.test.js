// Każdy plik, który aplikacja wczytuje, musi być na liście „files” w package.json. Bez tego testy z katalogu przechodzą,
// a zbudowana aplikacja nie wstaje („Cannot find module”).
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const FILES = require('./package.json').build.files;
const wPaczce = (plik) =>
  FILES.includes(plik) || FILES.some((f) => f.endsWith('/**') && !f.startsWith('!') && plik.startsWith(f.slice(0, -2)));

/**
 * Pliki z desktop/, które wczytuje dany plik: require('./x'), path.join(__dirname, 'x', …) (także preload i loadFile),
 * loadFile('x') oraz src, href i 'zasoby/x' w stronach .html.
 */
function wczytywane(plik) {
  const kod = fs.readFileSync(path.join(__dirname, plik), 'utf8');
  const wynik = [];
  if (plik.endsWith('.html')) {
    for (const [, n] of kod.matchAll(/<(?:script|img|link|source)\b[^>]*?\b(?:src|href)=["']([^"':#?]+)["']/g)) {
      wynik.push(path.posix.join(path.posix.dirname(plik), n));
    }
    for (const [, n] of kod.matchAll(/['"](zasoby\/[^'"]+)['"]/g)) wynik.push(n);
    return wynik;
  }
  for (const [, n] of kod.matchAll(/loadFile\(\s*['"]([^'"]+)['"]/g)) wynik.push(n);
  for (const [, nazwa] of kod.matchAll(/require\(\s*['"]\.\/([^'"]+)['"]\s*\)/g)) {
    wynik.push([nazwa, `${nazwa}.js`, `${nazwa}.json`].find((n) => fs.existsSync(path.join(__dirname, n))) || nazwa);
  }
  for (const [, czesci] of kod.matchAll(/path\.join\(__dirname,\s*((?:'[^']+'(?:,\s*)?)+)\)/g)) {
    const nazwa = [...czesci.matchAll(/'([^']+)'/g)].map((m) => m[1]).join('/');
    if (nazwa !== '..') wynik.push(nazwa);
  }
  return wynik;
}

test('wszystko, co wczytuje aplikacja, jest w paczce', () => {
  const braki = [];
  const widziane = new Set(['main.js']);
  for (const plik of widziane) {
    if (!wPaczce(plik)) braki.push(plik);
    if (!/\.(js|html)$/.test(plik)) continue;
    for (const n of wczytywane(plik)) widziane.add(n);
  }
  assert.ok(widziane.size > 25, `test widzi za mało plików: ${widziane.size}`);
  assert.deepStrictEqual(braki, [], 'dopisz te pliki do build.files w desktop/package.json');
});

test('filmy ekranu startu są w paczce i mają przezroczyste tło', () => {
  const filmy = wczytywane('ekran_startu.html').filter((n) => n.endsWith('.webm'));
  assert.deepStrictEqual([...new Set(filmy)].sort(), ['zasoby/raczka.webm', 'zasoby/raczki.webm']);
  for (const film of filmy) {
    assert.ok(wPaczce(film), film);
    const naglowek = fs.readFileSync(path.join(__dirname, film)).subarray(0, 4096).toString('hex');
    assert.match(naglowek, /53c0(81|0100000000000001)01/, `${film}: brak AlphaMode = 1`);
  }
});
