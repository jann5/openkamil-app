// Silnik przeglądarki Kamila: dość nowy dla stron, które sprawdzają wersję, i na systemie, który obiecujemy.
const test = require('node:test');
const assert = require('node:assert/strict');
const { glowna, wPaczce, zaStary } = require('./silnik');
const paczka = require('./package.json');

test('package.json i package-lock.json mówią o tej samej wersji Electrona', () => {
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
