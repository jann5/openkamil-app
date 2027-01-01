'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { zapytaj, zwyklaKopia, przeszkoda } = require('./do-programow');
const { SLOWNIKI } = require('./teksty-aplikacji');

const zwykla = { system: 'darwin', spakowana: true, nazwa: 'OpenKamil', kanal: '', argv: ['OpenKamil'] };
const wolno = { zapis: () => {}, jest: () => false, numer: () => 0 };

/** Aplikacja uruchomiona z obrazu dysku. `przenies` udaje system: zwraca wynik, rzuca albo pyta o konflikt. */
function proba({ odpowiedz = 0, przenies = () => true, wProgramach = false, zLogowaniem = false, katalog, ...reszta } = {}) {
  const dane = katalog || fs.mkdtempSync(path.join(os.tmpdir(), 'do-programow-'));
  const okna = [];
  let przeniesienia = 0;
  const app = {
    isPackaged: true,
    getName: () => 'OpenKamil',
    getPath: () => '/Volumes/OpenKamil/OpenKamil.app/Contents/MacOS/OpenKamil',
    isInApplicationsFolder: () => wProgramach,
    getLoginItemSettings: () => ({ wasOpenedAtLogin: zLogowaniem }),
    focus() {},
    moveToApplicationsFolder({ conflictHandler }) {
      przeniesienia += 1;
      return przenies(conflictHandler);
    },
  };
  const dialog = { showMessageBox: async (o) => (okna.push(o), { response: odpowiedz }) };
  const start = () => zapytaj({ app, dialog, dane, argv: [], system: 'darwin', kanal: '', moje: 5, teksty: SLOWNIKI.pl.doProgramow, dysk: wolno, ...reszta });
  return { start, okna, dane, ile: () => przeniesienia };
}

test('pyta tylko zwykła wydana kopia na Macu', () => {
  assert.equal(zwyklaKopia(zwykla), true);
  for (const inna of [
    { system: 'win32' },
    { spakowana: false },
    { nazwa: 'OpenKamil Proba Zgod' },
    { kanal: 'test' },
    { argv: ['x', '--sejf-plik'] },
    { argv: ['x', '--bez-autostartu'] },
    { argv: ['x', '--user-data-dir=/tmp/x'] },
    { argv: ['x', '--w-tle'] },
  ]) assert.equal(zwyklaKopia({ ...zwykla, ...inna }), false, JSON.stringify(inna));
});

test('„Przenieś”: start się przerywa, bo aplikacja otworzy się z Aplikacji', async () => {
  const p = proba();
  assert.equal(await p.start(), true);
  assert.equal(p.okna.length, 1);
  assert.equal(p.okna[0].message, 'Przenieść OpenKamila do Aplikacji?');
  assert.deepEqual(p.okna[0].buttons, ['Przenieś', 'Nie teraz']);
  assert.equal(p.okna[0].detail, 'Stamtąd działają zgody i aktualizacje.');
});

test('„Nie teraz”: start idzie dalej i następne uruchomienie nie pyta', async () => {
  const p = proba({ odpowiedz: 1 });
  assert.equal(await p.start(), false);
  assert.equal(await p.start(), false);
  assert.equal(p.okna.length, 1);
  assert.equal(p.ile(), 0);
});

test('błąd systemu: jedno zdanie, co zrobić, start idzie dalej i nie pyta drugi raz', async () => {
  for (const przenies of [() => { throw new Error('Failed to copy'); }, () => false]) {
    const p = proba({ przenies });
    assert.equal(await p.start(), false);
    assert.equal(p.okna.length, 2);
    assert.match(p.okna[1].detail, /folderu Aplikacje/);
    assert.equal(await p.start(), false);
    assert.equal(p.okna.length, 2);
  }
});

test('starsza kopia w Aplikacjach idzie do Kosza, działającej nie ruszamy', async () => {
  const pytania = [];
  const p = proba({
    dysk: { ...wolno, jest: () => true, numer: () => 4 },
    przenies: (konflikt) => (pytania.push(konflikt('exists'), konflikt('existsAndRunning')), true),
  });
  assert.equal(await p.start(), true);
  assert.deepEqual(pytania, [true, false]);
});

test('bez prawa zapisu i przy nowszej kopii w Aplikacjach: bez pytania, a przeszkoda może kiedyś zniknąć', async () => {
  const cel = '/Applications/OpenKamil.app';
  // Windows składa tę samą ścieżkę z „\”, więc porównujemy po ujednoliceniu.
  const zakaz = (gdzie) => (p) => { if (path.normalize(p) === path.normalize(gdzie)) throw new Error('EACCES'); };
  const jest = () => true;
  assert.equal(przeszkoda(cel, 5, { ...wolno, zapis: zakaz('/Applications') }), 'prawa');
  assert.equal(przeszkoda(cel, 5, { ...wolno, jest, zapis: zakaz(cel) }), 'prawa');
  assert.equal(przeszkoda(cel, 5, { ...wolno, jest, numer: () => 6 }), 'nowsza');
  assert.equal(przeszkoda(cel, 5, { ...wolno, jest, numer: () => 5 }), '');
  assert.equal(przeszkoda(cel, 5, wolno), '');

  const p = proba({ dysk: { ...wolno, zapis: zakaz('/Applications') } });
  assert.equal(await p.start(), false);
  assert.equal(p.okna.length, 0);
  assert.equal(await proba({ katalog: p.dane }).start(), true);
});

test('start z linku albo z logowaniem nie pyta; w Aplikacjach pytanie jest zbędne i licznik wraca na zero', async () => {
  for (const o of [{ zLinku: true }, { zLogowaniem: true }]) {
    const p = proba(o);
    assert.equal(await p.start(), false);
    assert.equal(p.okna.length, 0);
  }
  const p = proba({ odpowiedz: 1 });
  await p.start();
  assert.equal(await proba({ katalog: p.dane, wProgramach: true }).start(), false);
  assert.equal(await proba({ katalog: p.dane }).start(), true);
});

test('kłopot z folderem danych nie zatrzymuje startu', async () => {
  // Folder danych „w środku” zwykłego pliku nie powstanie na żadnym systemie.
  const plik = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'do-programow-')), 'plik');
  fs.writeFileSync(plik, '');
  const p = proba({ dane: path.join(plik, 'nie-ma') });
  assert.equal(await p.start(), false);
  assert.equal(p.okna.length, 0);
});

test('main.js: pytanie przed openkamil://, pękiem kluczy i Kamilem, a okno czeka na odpowiedź', () => {
  const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
  const start = kod.slice(kod.indexOf("ratunek.potwierdz(dane(), 'laduje');\n  // Przed pękiem"));
  const gdzie = start.indexOf('doProgramow.zapytaj');
  for (const pozniej of ['setAsDefaultProtocolClient', 'kluczBazDanych()', 'uruchomKamila()']) assert.ok(start.indexOf(pozniej) > gdzie && gdzie > 0, pozniej);
  assert.match(kod, /async function pokazOkno\(\) \{\n {2}if \(pytaOProgramy\) return;/);
});
