require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const { obiecany, porownaj, sprawdz, wymaga } = require('./wymagany-system.js');

const u32 = (...liczby) => {
  const b = Buffer.alloc(liczby.length * 4);
  liczby.forEach((n, i) => b.writeUInt32LE(n >>> 0, i * 4));
  return b;
};
const be32 = (...liczby) => u32(...liczby).swap32();
const ARM64 = 0x0100000c;
const X86 = 0x01000007;
const kod = (w) => w.split('.').reduce((s, n, i) => s + Number(n) * [65536, 256, 1][i], 0);

function macho(polecenia, procesor = ARM64) {
  const tresc = Buffer.concat(polecenia);
  return Buffer.concat([u32(0xfeedfacf, procesor, 0, 6, polecenia.length, tresc.length, 0, 0), tresc]);
}
const inne = u32(0x1b, 24, 1, 2, 3, 4);
const nowe = (w) => u32(0x32, 24, 1, kod(w), kod('26.0'), 0);
const stare = (w) => u32(0x24, 16, kod(w), kod('26.0'));

function fat(czesci) {
  let od = 8 + czesci.length * 20;
  const spis = [be32(0xcafebabe, czesci.length)];
  for (const [procesor, b] of czesci) {
    spis.push(be32(procesor, 0, od, b.length, 0));
    od += b.length;
  }
  return Buffer.concat([...spis, ...czesci.map(([, b]) => b)]);
}

function katalog(t, pliki) {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-system-'));
  t.after(() => fs.rmSync(k, { recursive: true, force: true }));
  for (const [nazwa, tresc] of Object.entries(pliki)) {
    fs.mkdirSync(path.dirname(path.join(k, nazwa)), { recursive: true });
    fs.writeFileSync(path.join(k, nazwa), tresc);
  }
  return k;
}

test('czyta wymagany system z obu rodzajów nagłówka i z pliku na dwa procesory', (t) => {
  const k = katalog(t, {
    nowy: macho([inne, nowe('14.0')]),
    stary: macho([inne, stare('10.15.4')]),
    dwa: fat([[X86, macho([nowe('10.13')], X86)], [ARM64, macho([nowe('13.3')])]]),
    intel: macho([nowe('15.0')], X86),
    tekst: 'to nie jest program',
    pusty: '',
  });
  const wynik = Object.fromEntries(fs.readdirSync(k).map((n) => [n, wymaga(path.join(k, n))]));
  assert.deepStrictEqual(wynik, { nowy: '14.0', stary: '10.15.4', dwa: '13.3', intel: null, tekst: null, pusty: null });
});

test('program bez informacji o systemie to błąd, a nie zgoda', (t) => {
  const k = katalog(t, { dziwny: macho([inne]) });
  assert.throws(() => wymaga(path.join(k, 'dziwny')), /nie da się odczytać/);
});

test('wskazuje tylko pliki, które wymagają nowszego systemu', (t) => {
  const k = katalog(t, {
    'a/dobra.so': macho([nowe('11.0')]),
    'a/rowna.so': macho([nowe('13.0')]),
    'b/c/za-nowa.so': macho([nowe('14.0')]),
    'b/dane.txt': 'x',
  });
  fs.symlinkSync(path.join(k, 'b/c/za-nowa.so'), path.join(k, 'a/dowiazanie.so'));
  assert.deepStrictEqual(sprawdz(k, '13.0'), { sprawdzone: 3, zaNowe: [{ plik: 'b/c/za-nowa.so', system: '14.0' }] });
});

test('wersje porównuje jak liczby', () => {
  assert.ok(porownaj('9.0', '13.0') < 0);
  assert.ok(porownaj('13.3', '13.0') > 0);
  assert.strictEqual(porownaj('13', '13.0.0'), 0);
});

// Ten sam błąd wcześniej i bez Maca: biblioteka z uv.lock musi mieć odmianę dla obiecanego systemu.
test('każda biblioteka z uv.lock ma wersję na obiecany macOS', () => {
  const lock = fs.readFileSync(path.join(__dirname, '..', 'uv.lock'), 'utf8');
  const braki = [];
  let zMaca = 0;
  for (const wpis of lock.split('[[package]]').slice(1)) {
    const systemy = [...wpis.matchAll(/-(?:cp312-cp312|cp3(\d+)-abi3|(?:py2\.)?py3-none)-macosx_(\d+)_(\d+)_(?:arm64|universal2)[^"]*\.whl/g)]
      .filter(([, abi]) => !abi || Number(abi) <= 12)
      .map(([, , a, b]) => `${a}.${b}`)
      .sort(porownaj);
    if (!systemy.length) continue;
    zMaca += 1;
    if (porownaj(systemy[0], obiecany()) > 0) braki.push(`${wpis.match(/name = "([^"]+)"/)[1]}: macOS ${systemy[0]}`);
  }
  assert.ok(zMaca > 20, `test widzi za mało bibliotek: ${zMaca}`);
  assert.deepStrictEqual(braki, [], `aplikacja obiecuje macOS ${obiecany()}`);
});
