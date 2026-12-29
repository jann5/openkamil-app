'use strict';
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { skrzynka, plikiZArgumentow } = require('./pliki-z-zewnatrz');

const katalog = () => fs.mkdtempSync(path.join(os.tmpdir(), 'pliki-z-zewnatrz-'));
const zapisz = (k, nazwa, tresc = 'abc') => {
  fs.mkdirSync(path.dirname(path.join(k, nazwa)), { recursive: true });
  fs.writeFileSync(path.join(k, nazwa), tresc);
  return path.join(k, nazwa);
};
function nowa(o = {}) {
  const s = { okno: 0, czeka: [] };
  s.s = skrzynka({ obudz: () => s.okno++, poczekaj: (f) => s.czeka.push(f), ...o });
  s.mija = () => s.czeka.splice(0).forEach((f) => f());
  return s;
}

test('pliki otwarte przed startem czekają, a kilka naraz pokazuje okno raz', async () => {
  const k = katalog();
  const n = nowa();
  n.s.dodaj([zapisz(k, 'umowa.pdf')]); // macOS podaje każdy plik osobno
  n.s.dodaj([zapisz(k, 'aneks.docx')]);
  n.mija();
  assert.equal(n.okno, 0);
  n.s.wlacz();
  n.mija();
  assert.equal(n.okno, 1);
  const w = await n.s.odbierz(30);
  assert.deepEqual(w.pliki.map((p) => [p.nazwa, p.dane.toString()]), [['umowa.pdf', 'abc'], ['aneks.docx', 'abc']]);
  assert.deepEqual([w.nieWeszly, w.pusto], [[], false]);
  assert.deepEqual(await n.s.odbierz(30), { pliki: [], nieWeszly: [], pusto: false }); // drugi raz tych samych nie oddaje
});

test('start bez plików nie wyciąga okna', () => {
  const n = nowa();
  n.s.wlacz();
  n.mija();
  assert.equal(n.okno, 0);
});

test('z folderu wchodzi to, co człowiek w nim widzi, najwyżej o jeden plik ponad limit', async () => {
  const k = katalog();
  for (const p of ['.DS_Store', '~$oferta.docx', 'f 10.txt', 'f 2.txt', 'skany/a.png']) zapisz(k, p);
  fs.symlinkSync(k, path.join(k, 'w kółko'));
  const n = nowa();
  n.s.dodaj([k]);
  assert.deepEqual((await n.s.odbierz(30)).pliki.map((p) => p.nazwa), ['f 2.txt', 'f 10.txt', 'a.png']);
  n.s.dodaj([k]);
  assert.equal((await n.s.odbierz(1)).pliki.length, 2);
});

test('pusty folder, brak pliku i za duży plik są nazwane, a reszta wchodzi', async () => {
  const k = katalog();
  fs.mkdirSync(path.join(k, 'pusty'));
  const n = nowa({ max: 5 });
  n.s.dodaj([path.join(k, 'pusty')]);
  assert.deepEqual(await n.s.odbierz(30), { pliki: [], nieWeszly: [], pusto: true });
  n.s.dodaj([path.join(k, 'nie ma.pdf'), zapisz(k, 'film.mov', '123456'), zapisz(k, 'notatka.txt')]);
  const w = await n.s.odbierz(30);
  assert.deepEqual(w.pliki.map((p) => p.nazwa), ['notatka.txt']);
  assert.deepEqual(w.nieWeszly, ['nie ma.pdf', 'film.mov']);
});

test('z argumentów programu biorę same pliki', () => {
  assert.deepEqual(plikiZArgumentow(['/Aplikacje/OpenKamil', '--w-tle', 'openkamil://otworz', '/tmp/a b.pdf', '.']), ['/tmp/a b.pdf']);
});

test('aplikacja pokazuje się przy dokumentach, ale nie zostaje ich domyślnym programem', () => {
  const typy = require('./package.json').build.mac.extendInfo.CFBundleDocumentTypes;
  assert.ok(typy.length);
  for (const t of typy) assert.deepEqual([t.CFBundleTypeRole, t.LSHandlerRank], ['Viewer', 'Alternate']);
  // „public.data” obejmuje też pliki bez żadnego programu: podwójne kliknięcie zaczęłoby otwierać Kamila.
  assert.ok(!typy.some((t) => t.LSItemContentTypes.some((x) => x === 'public.data' || x === 'public.item')));
});
