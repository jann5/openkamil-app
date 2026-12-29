require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const { sprawdz } = require('./bez-gpl.js');

const MACHO = Buffer.from([0xcf, 0xfa, 0xed, 0xfe]);
const program = (napis = '') => Buffer.concat([MACHO, Buffer.from(`\0\0${napis}\0`)]);

function paczka(t, pliki) {
  const katalog = fs.mkdtempSync(path.join(os.tmpdir(), 'bez-gpl-'));
  t.after(() => fs.rmSync(katalog, { recursive: true, force: true }));
  for (const [nazwa, dane] of Object.entries(pliki)) {
    fs.mkdirSync(path.dirname(path.join(katalog, nazwa)), { recursive: true });
    fs.writeFileSync(path.join(katalog, nazwa), dane);
  }
  return katalog;
}

test('czysta paczka przechodzi, także z dekoderem, który rozpoznaje filmy z x264', (t) => {
  const k = paczka(t, { 'av/.dylibs/libavcodec.61.dylib': program('x264 - core %d --disable-autodetect'), 'max265.txt': 'x' });
  assert.deepStrictEqual(sprawdz(k), { klopoty: [], programy: 1 });
});

test('zatrzymuje biblioteki po nazwie, także z sumą w nazwie i jako dowiązanie', (t) => {
  const k = paczka(t, { 'av/.dylibs/libx264.165.dylib': program(), 'a/libx265-0f3c.215.dylib': program() });
  fs.symlinkSync('nie/ma', path.join(k, 'libx265.dylib'));
  assert.deepStrictEqual(sprawdz(k).klopoty.sort(), [
    `${path.join('a', 'libx265-0f3c.215.dylib')}: nazwa`,
    `${path.join('av', '.dylibs', 'libx264.165.dylib')}: nazwa`,
    'libx265.dylib: nazwa',
  ]);
});

test('zatrzymuje koder wbudowany w inną bibliotekę i FFmpeg zbudowany z nim', (t) => {
  for (const [napis, co] of [
    ['x264_encoder_open_165', 'x264'],
    ['_x265_api_get_217', 'x265'],
    ['--enable-libx264', 'FFmpeg z x264'],
    ['--enable-gpl', 'FFmpeg na licencji GPL'],
  ]) {
    assert.deepStrictEqual(sprawdz(paczka(t, { 'cos.so': program(napis) })).klopoty, [`cos.so: ${co}`]);
  }
});

test('polecenie kończy się błędem, gdy coś znajdzie albo gdy nie ma czego sprawdzać', (t) => {
  const uruchom = (k) => spawnSync(process.execPath, [path.join(__dirname, 'bez-gpl.js'), k]).status;
  assert.strictEqual(uruchom(paczka(t, { 'a.so': program() })), 0);
  assert.strictEqual(uruchom(paczka(t, { 'a.so': program('x265_api_get') })), 1);
  assert.strictEqual(uruchom(paczka(t, { 'a.txt': 'tekst' })), 1);
});

test('poznaje też programy Windowsa i Linuksa oraz sprawdza kilka folderów naraz', (t) => {
  for (const naglowek of [[0x4d, 0x5a, 0x90, 0], [0x7f, 0x45, 0x4c, 0x46]]) {
    const plik = (napis) => Buffer.concat([Buffer.from(naglowek), Buffer.from(`\0${napis}\0`)]);
    assert.deepStrictEqual(sprawdz(paczka(t, { 'a.dll': plik('x265_api_get_217') })).klopoty, ['a.dll: x265']);
    const czysta = paczka(t, { 'a.dll': plik('') });
    const zla = paczka(t, { 'b.dll': plik('--enable-libx265') });
    const uruchom = (...k) => spawnSync(process.execPath, [path.join(__dirname, 'bez-gpl.js'), ...k], { encoding: 'utf8' });
    assert.strictEqual(uruchom(czysta).status, 0);
    const { status, stderr } = uruchom(czysta, zla);
    assert.strictEqual(status, 1);
    assert.ok(stderr.includes(path.join(zla, 'b.dll')));
  }
});
