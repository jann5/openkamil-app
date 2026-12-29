'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { kluczDanych, PLIK } = require('./klucz-danych');

// Udawane szyfrowanie: odwraca bajty (w aplikacji robi to safeStorage systemu).
const szyfruj = (t) => Buffer.from(t, 'utf8').reverse();
const odszyfruj = (b) => Buffer.from(b).reverse().toString('utf8');
const katalog = () => fs.mkdtempSync(path.join(os.tmpdir(), 'ok-klucz-'));

test('pierwszy raz: nowy klucz 32 bajty, zapisany zaszyfrowany, potem ten sam', () => {
  const k = katalog();
  const a = kluczDanych({ katalog: k, szyfruj, odszyfruj });
  assert.strictEqual(Buffer.from(a, 'base64').length, 32);
  const naDysku = fs.readFileSync(path.join(k, PLIK));
  assert.ok(!naDysku.toString('utf8').includes(a), 'klucz nie leży na dysku otwartym tekstem');
  if (process.platform !== 'win32') assert.strictEqual(fs.statSync(path.join(k, PLIK)).mode & 0o777, 0o600);
  assert.strictEqual(kluczDanych({ katalog: k, szyfruj, odszyfruj }), a);
});

test('bez pęku kluczy: null (Kamil trzyma klucz sam)', () => {
  assert.strictEqual(kluczDanych({ katalog: katalog(), szyfruj: null, odszyfruj }), null);
});

test('nieczytelny plik: null i plik zostaje nietknięty', () => {
  const k = katalog();
  fs.writeFileSync(path.join(k, PLIK), 'śmieci');
  const zle = () => {
    throw new Error('inny pęk kluczy');
  };
  assert.strictEqual(kluczDanych({ katalog: k, szyfruj, odszyfruj: zle }), null);
  assert.strictEqual(fs.readFileSync(path.join(k, PLIK), 'utf8'), 'śmieci');
});
