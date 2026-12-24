const test = require('node:test');
const assert = require('node:assert');
const { sciezkaProgramow, zPowlokiLogowania, zWyjscia } = require('./sciezka-programow');

const Z = '__OPENKAMIL_PATH__';

test('bez Homebrew i bez powłoki zostają same katalogi systemowe', () => {
  assert.strictEqual(sciezkaProgramow({ istnieje: () => false, zPowloki: () => [], odNowa: true }), '/usr/bin:/bin:/usr/sbin:/sbin');
});

test('Homebrew i /usr/local przed systemowymi, tylko gdy istnieją', () => {
  const sa = new Set(['/opt/homebrew/bin', '/usr/local/bin']);
  assert.strictEqual(
    sciezkaProgramow({ istnieje: (k) => sa.has(k), zPowloki: () => [], odNowa: true }),
    '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin',
  );
});

test('PATH z powłoki logowania idzie pierwszy, bez powtórzeń', () => {
  const p = sciezkaProgramow({ istnieje: () => true, zPowloki: () => ['/Users/a/.nvm/bin', '/opt/homebrew/bin', '/usr/bin'], odNowa: true });
  assert.strictEqual(p.split(':')[0], '/Users/a/.nvm/bin');
  assert.strictEqual(new Set(p.split(':')).size, p.split(':').length);
});

test('wyjście powłoki: pomija śmieci z plików startowych i względne ścieżki', () => {
  assert.deepStrictEqual(zWyjscia(`Witaj!\n${Z}/a/bin:rel:/b/bin${Z}\n`), ['/a/bin', '/b/bin']);
  assert.deepStrictEqual(zWyjscia(`${Z}/a/bin /b/bin${Z}`), ['/a/bin', '/b/bin']);
  assert.deepStrictEqual(zWyjscia('nic'), []);
});

test('nieznana powłoka: używa /bin/zsh; błąd i przekroczony czas dają pusty wynik', () => {
  let uzyta;
  zPowlokiLogowania('/usr/bin/dziwna', (prog) => { uzyta = prog; return { stdout: '' }; });
  assert.strictEqual(uzyta, '/bin/zsh');
  assert.deepStrictEqual(zPowlokiLogowania('/bin/zsh', () => { throw new Error('x'); }), []);
  assert.deepStrictEqual(zPowlokiLogowania('/bin/zsh', () => ({ stdout: null, error: new Error('ETIMEDOUT') })), []);
});

test('prawdziwa powłoka na tym Macu zwraca PATH', { skip: process.platform !== 'darwin' }, () => {
  const p = zPowlokiLogowania();
  assert.ok(p.includes('/usr/bin'));
});
