'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { zAdresu, przyjmij, odbierz } = require('./teams-link');

const Z = 'a1'.repeat(32);

test('link z przycisku w Teams', () => {
  assert.equal(zAdresu(`openkamil://teams?z=${Z}`), Z);
  assert.equal(zAdresu(`openkamil://teams/?z=${Z}`), Z); // Windows dopisuje ukośnik
});

test('inny adres i niepoprawny link niczego nie niosą', () => {
  for (const a of ['openkamil://teams', `openkamil://otworz?z=${Z}`, `https://teams?z=${Z}`, `openkamil://teams?z=${Z}0`, `openkamil://teams?z=${Z.toUpperCase()}`, 'openkamil://teams?z=../x', 'nic'])
    assert.equal(zAdresu(a), null, a);
});

test('ekran odbiera link raz, nowszy zastępuje starszy, zły go nie kasuje', () => {
  const nowy = 'b2'.repeat(32);
  assert.equal(przyjmij(`openkamil://teams?z=${Z}`), true);
  assert.equal(przyjmij(`openkamil://teams?z=${nowy}`), true);
  assert.equal(przyjmij('openkamil://teams?z=x'), false);
  assert.equal(odbierz(), nowy);
  assert.equal(odbierz(), null);
});

test('moduł jest w paczce, a link dostaje tylko okno aplikacji', () => {
  assert.ok(require('./package.json').build.files.includes('teams-link.js'));
  const main = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  assert.match(main, /ipcMain\.handle\('teams-link-odbierz', \(e\) => \(zEkranu\(e\)/);
  assert.match(main, /akcja === 'teams'/);
});
