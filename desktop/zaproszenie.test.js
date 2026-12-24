'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { zAdresu, przyjmij, odbierz } = require('./zaproszenie');

test('zaproszenie z adresu strony', () => {
  assert.deepEqual(zAdresu('openkamil://otworz?dolacz=T123ABC&zespol=Firma%20Przyk%C5%82ad'), { zespol: 'T123ABC', nazwa: 'Firma Przykład' });
  assert.deepEqual(zAdresu('openkamil://otworz?dolacz=T123ABC'), { zespol: 'T123ABC', nazwa: '' });
});

test('inny adres i niepoprawny zespół to nie zaproszenie', () => {
  for (const a of ['openkamil://otworz', 'openkamil://uruchom?dolacz=T123ABC', 'https://otworz?dolacz=T123ABC', 'openkamil://otworz?dolacz=../x', 'openkamil://otworz?dolacz=t123', 'nic'])
    assert.equal(zAdresu(a), null, a);
});

test('nazwa jest krótka i bez znaków sterujących', () => {
  const { nazwa } = zAdresu(`openkamil://otworz?dolacz=T123ABC&zespol=A%0A%E2%80%AEB${'x'.repeat(200)}`);
  assert.ok(nazwa.startsWith('A B') && nazwa.length === 80);
});

test('ekran odbiera zaproszenie raz, a zwykłe otwarcie go nie kasuje', () => {
  assert.equal(przyjmij('openkamil://otworz?dolacz=T123ABC&zespol=Firma'), true);
  assert.equal(przyjmij('openkamil://otworz'), false);
  assert.deepEqual(odbierz(), { zespol: 'T123ABC', nazwa: 'Firma' });
  assert.equal(odbierz(), null);
});

test('moduł jest w paczce aplikacji i w main.js', () => {
  assert.ok(require('./package.json').build.files.includes('zaproszenie.js'));
  const main = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  assert.match(main, /ipcMain\.handle\('zaproszenie-odbierz', \(e\) => \(zEkranu\(e\)/);
});
