'use strict';
// Bez prawdziwego pęku kluczy: /usr/bin/security udaje mapa w pamięci (testy nie budzą pęku kluczy systemu).
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { szyfrMac, USLUGA, KONTO } = require('./pek-mac');
const { kluczDanych, PLIK } = require('./klucz-danych');
const { utworz } = require('./sejf');

function udawanySecurity() {
  const pek = new Map();
  const wywolania = [];
  const blad = (status) => Object.assign(new Error(`security ${status}`), { status });
  const wykonaj = (a, wejscie) => {
    wywolania.push({ a, wejscie });
    if (a[0] === 'find-generic-password') {
      const k = `${a[a.indexOf('-s') + 1]}|${a[a.indexOf('-a') + 1]}`;
      if (!pek.has(k)) throw blad(44);
      return `${pek.get(k)}\n`;
    }
    if (a[0] === '-i') {
      const m = /add-generic-password -s "([^"]+)" -a "([^"]+)" .* -w "([^"]+)"\n$/.exec(wejscie);
      assert.ok(m, 'polecenie dodania wpisu');
      const k = `${m[1]}|${m[2]}`;
      if (pek.has(k)) throw blad(45);
      pek.set(k, m[3]);
      return '';
    }
    throw new Error(`nieznane polecenie ${a[0]}`);
  };
  return { pek, wywolania, wykonaj };
}

// Stary szyfr (jak safeStorage, „v10” na początku): v10 + odwrócone bajty.
const staryZaszyfruj = (t) => Buffer.concat([Buffer.from('v10'), Buffer.from(t, 'utf8').reverse()]);
const staryOdszyfruj = (b) => Buffer.from(b.subarray(3)).reverse().toString('utf8');
const katalog = () => fs.mkdtempSync(path.join(os.tmpdir(), 'ok-pek-'));

test('pierwszy raz tworzy klucz w pęku kluczy, potem czyta go raz na proces', () => {
  const s = udawanySecurity();
  const sz = szyfrMac({ wykonaj: s.wykonaj });
  assert.ok(sz.dziala());
  const b = sz.szyfruj('tajne hasło');
  assert.ok(b.subarray(0, 3).equals(Buffer.from('ok1')));
  assert.ok(!b.toString('utf8').includes('tajne'));
  assert.strictEqual(sz.odszyfruj(b), 'tajne hasło');
  assert.strictEqual(Buffer.from(s.pek.get(`${USLUGA}|${KONTO}`), 'base64').length, 32);
  const dodanie = s.wywolania.find((w) => w.a[0] === '-i');
  assert.ok(!dodanie.a.join(' ').includes(s.pek.get(`${USLUGA}|${KONTO}`)), 'klucz nie idzie w argumentach procesu');
  const ile = s.wywolania.length;
  sz.szyfruj('x');
  sz.odszyfruj(b);
  assert.strictEqual(s.wywolania.length, ile, 'bez kolejnych wywołań security');

  // Nowa wersja aplikacji (nowy proces): ten sam klucz z pęku kluczy, bez tworzenia nowego.
  const po = szyfrMac({ wykonaj: s.wykonaj });
  assert.strictEqual(po.odszyfruj(b), 'tajne hasło');
  assert.strictEqual(s.wywolania.filter((w) => w.a[0] === '-i').length, 1);
});

test('wyścig dwóch procesów: wygrywa klucz zapisany w pęku kluczy', () => {
  const s = udawanySecurity();
  const a = szyfrMac({ wykonaj: s.wykonaj });
  const b = szyfrMac({ wykonaj: s.wykonaj });
  const zA = a.szyfruj('1');
  assert.strictEqual(b.odszyfruj(zA), '1');
});

test('pęk kluczy niedostępny albo uszkodzony wpis: dziala() false, bez wyjątku', () => {
  const zablokowany = szyfrMac({
    wykonaj: () => {
      throw Object.assign(new Error('zablokowany'), { status: 36 });
    },
  });
  assert.strictEqual(zablokowany.dziala(), false);
  const s = udawanySecurity();
  s.pek.set(`${USLUGA}|${KONTO}`, 'krótki');
  assert.strictEqual(szyfrMac({ wykonaj: s.wykonaj }).dziala(), false);
});

test('dane sprzed aktualizacji: stary szyfr raz, po odmowie bez kolejnych prób', () => {
  const s = udawanySecurity();
  let proby = 0;
  const sz = szyfrMac({ wykonaj: s.wykonaj, stary: (b) => (proby++, staryOdszyfruj(b)) });
  const stary = staryZaszyfruj('hasło');
  assert.ok(sz.czyStary(stary));
  assert.ok(!sz.czyStary(sz.szyfruj('x')));
  assert.strictEqual(sz.odszyfruj(stary), 'hasło');
  assert.strictEqual(proby, 1);

  let odmowy = 0;
  const odmowa = szyfrMac({
    wykonaj: s.wykonaj,
    stary: () => {
      odmowy += 1;
      throw new Error('człowiek odmówił');
    },
  });
  assert.throws(() => odmowa.odszyfruj(stary));
  assert.throws(() => odmowa.odszyfruj(stary));
  assert.strictEqual(odmowy, 1, 'jedno okno systemu na uruchomienie');
});

test('sejf: stare wpisy przeszyfrowane raz, potem bez starego szyfru', () => {
  const k = katalog();
  const przed = utworz({ katalog: k, szyfruj: staryZaszyfruj, odszyfruj: staryOdszyfruj });
  const { id } = przed.dodaj({ strona: 'olx.pl', login: 'ania', haslo: 'Tajne-123', klucz2fa: 'JBSWY3DPEHPK3PXP', notatki: 'pin 1234' });
  przed.dodaj({ strona: 'allegro.pl', login: 'ola', haslo: 'Inne-456' });

  const s = udawanySecurity();
  let proby = 0;
  const sz = szyfrMac({ wykonaj: s.wykonaj, stary: (b) => (proby++, staryOdszyfruj(b)) });
  const po = utworz({ katalog: k, szyfruj: sz.szyfruj, odszyfruj: sz.odszyfruj });
  assert.strictEqual(po.przeszyfrujStare(sz.czyStary), 4);
  assert.strictEqual(proby, 4);
  assert.strictEqual(po.wpis(id).haslo(), 'Tajne-123');
  assert.strictEqual(po.notatki(id), 'pin 1234');
  assert.ok(po.wpis(id).kod(0).kod);
  assert.strictEqual(po.stan().nieczytelne, 0);
  assert.strictEqual(proby, 4, 'po przeszyfrowaniu stary szyfr nie jest już potrzebny');
  assert.strictEqual(po.przeszyfrujStare(sz.czyStary), 0);
  const zapis = JSON.parse(fs.readFileSync(path.join(k, 'sejf.json'), 'utf8'));
  for (const w of zapis.wpisy) assert.ok(!sz.czyStary(Buffer.from(w.haslo, 'base64')));
});

test('sejf: odmowa przy przeszyfrowaniu zostawia dane nietknięte i pyta tylko raz', () => {
  const k = katalog();
  const przed = utworz({ katalog: k, szyfruj: staryZaszyfruj, odszyfruj: staryOdszyfruj });
  przed.dodaj({ strona: 'olx.pl', login: 'ania', haslo: 'Tajne-123' });
  przed.dodaj({ strona: 'allegro.pl', login: 'ola', haslo: 'Inne-456' });
  const plik = fs.readFileSync(path.join(k, 'sejf.json'), 'utf8');

  let odmowy = 0;
  const sz = szyfrMac({
    wykonaj: udawanySecurity().wykonaj,
    stary: () => {
      odmowy += 1;
      throw new Error('odmowa');
    },
  });
  const po = utworz({ katalog: k, szyfruj: sz.szyfruj, odszyfruj: sz.odszyfruj });
  assert.strictEqual(po.przeszyfrujStare(sz.czyStary), 0);
  assert.strictEqual(po.stan().nieczytelne, 2);
  assert.strictEqual(odmowy, 1);
  assert.strictEqual(fs.readFileSync(path.join(k, 'sejf.json'), 'utf8'), plik);
});

test('klucz baz danych: stary plik przepisany nowym szyfrem, ten sam klucz', () => {
  const k = katalog();
  const a = kluczDanych({ katalog: k, szyfruj: staryZaszyfruj, odszyfruj: staryOdszyfruj });
  const sz = szyfrMac({ wykonaj: udawanySecurity().wykonaj, stary: staryOdszyfruj });
  assert.strictEqual(kluczDanych({ katalog: k, szyfruj: sz.szyfruj, odszyfruj: sz.odszyfruj, czyStary: sz.czyStary }), a);
  assert.ok(!sz.czyStary(fs.readFileSync(path.join(k, PLIK))));
  const bezStarego = { ...sz, odszyfruj: (b) => (sz.czyStary(b) ? assert.fail('stary szyfr') : sz.odszyfruj(b)) };
  assert.strictEqual(kluczDanych({ katalog: k, ...bezStarego }), a);
  if (process.platform !== 'win32') assert.strictEqual(fs.statSync(path.join(k, PLIK)).mode & 0o777, 0o600);
});
