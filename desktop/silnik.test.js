// Silnik przeglądarki Kamila: dość nowy dla stron, które sprawdzają wersję, i na systemie, który obiecujemy.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { glowna, wPaczce, zaStary } = require('./silnik');
const paczka = require('./package.json');

test('paczka ma Electrona z silnikiem Chromium 156, a nie 142', () => {
  // Slack od listopada 2026 chce Chrome 143, Electron 39 ma 142. Electron 45 to Chromium 156.
  assert.ok(glowna(wPaczce()) >= 45, wPaczce());
  assert.equal(glowna(paczka.devDependencies.electron), glowna(wPaczce()));
});

test('obietnica macOS 13 zostaje (Electron 44 i nowsze nie działają na 12)', () => {
  assert.equal(paczka.build.mac.minimumSystemVersion, '13.0');
});

test('budowanie staje, gdy Electron wypadł z trzech wspieranych wersji', () => {
  assert.equal(zaStary('45.8.2', '45.9.0'), '');
  assert.equal(zaStary('45.8.2', '47.0.1'), '');
  assert.match(zaStary('45.8.2', '48.0.0'), /za stary.*od 46/);
  assert.match(zaStary('39.8.10', '45.8.2'), /za stary.*od 43/);
  assert.throws(() => zaStary('45.8.2', undefined), /nie rozumiem/);
});

test('budowa Maca i Windowsa sprawdza silnik i żadna nie omija kontroli na stałe', () => {
  // W wydaniu 26-12 kontrola została w budowie z obejściem i stary silnik poszedł do ludzi.
  for (const plik of ['buduj.sh', 'buduj_windows.sh']) {
    const tresc = fs.readFileSync(path.join(__dirname, plik), 'utf8');
    assert.match(tresc, /^node silnik\.js$/m, plik);
    assert.doesNotMatch(tresc, /OPENKAMIL_STARY_SILNIK=/, plik);
  }
});

test('zadanie, które wymaga okna aplikacji, pobiera Electrona po npm ci', () => {
  // Od Electrona 42 samo npm ci nie pobiera programu, a próby okna szukają go na dysku.
  const praca = fs.readFileSync(path.join(__dirname, '..', '.github', 'workflows', 'aplikacja-windows.yml'), 'utf8');
  const zadanie = praca.slice(praca.indexOf('\n  przegladarka:'), praca.indexOf('\n  biblioteki:'));
  assert.match(zadanie, /OPENKAMIL_WYMAGAJ_OKNA/);
  assert.match(zadanie, /npm ci[\s\S]*npx --no install-electron[\s\S]*pytest/);
});
