'use strict';
const { test } = require('node:test');
require('./miejsce-testow');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const podpis = require('./podpis-aktualizacji');
const { przygotuj } = require('./sprawdz_podmiana');

test('próbne wydanie pasuje tylko do podmienionej kopii, a reszta archiwum zostaje bez zmian', () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), 'podmiana ą '));
  try {
    const prawdziwy = JSON.parse(fs.readFileSync(path.join(__dirname, 'klucze-aktualizacji.json'), 'utf8')).klucze[0];
    const [asar, exe, opis] = ['app.asar', 'OpenKamil-windows.exe', 'opis.json'].map((n) => path.join(d, n));
    fs.writeFileSync(asar, `\u0000przed["${prawdziwy}"]po\u0000`);
    fs.writeFileSync(exe, 'instalator');
    fs.writeFileSync(opis, JSON.stringify({ windows: { wydanie: 10, sha256: 'a'.repeat(64), url: '/pobierz/x.exe', baza: 23 } }));
    przygotuj(asar, exe, opis, path.join(d, 'wydania'));
    const po = fs.readFileSync(asar, 'utf8');
    const nowy = /przed\["([^"]+)"\]po/.exec(po)[1];
    assert.notEqual(nowy, prawdziwy);
    assert.equal(nowy.length, prawdziwy.length);
    const { windows } = JSON.parse(fs.readFileSync(path.join(d, 'wydania', 'wersja.json'), 'utf8'));
    assert.equal(windows.wydanie, 11);
    assert.equal(windows.url, '/OpenKamil-windows.exe');
    assert.ok(podpis.sprawdz(podpis.kluczePubliczne([nowy]), 'windows', windows));
    assert.ok(!podpis.sprawdz(podpis.kluczePubliczne([prawdziwy]), 'windows', windows));
    assert.equal(fs.readFileSync(path.join(d, 'wydania', 'OpenKamil-windows.exe'), 'utf8'), 'instalator');
    assert.throws(() => przygotuj(asar, exe, opis, d), /nie ma klucza/);
  } finally {
    fs.rmSync(d, { recursive: true, force: true });
  }
});
