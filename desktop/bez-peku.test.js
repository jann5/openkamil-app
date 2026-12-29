// Próby aplikacji nie sięgają do pęku logowania. Czy tak jest w zbudowanej aplikacji, sprawdza sprawdz_paczke_mac.sh.
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const { bezPeku, przelaczniki, argumenty } = require('./bez-peku');

const ZWYKLA = ['/Applications/OpenKamil.app/Contents/MacOS/OpenKamil'];
const PROBA = [...ZWYKLA, '--user-data-dir=/tmp/profil', '--sejf-plik', '--bez-autostartu', '--remote-debugging-port=9222'];

function dodane(argv, system) {
  const lista = [];
  przelaczniki({ commandLine: { appendSwitch: (...a) => lista.push(a) } }, argv, system);
  return lista;
}

test('Próbą jest --sejf-plik, także bez --przegladarka-sam, i sama przeglądarka Kamila; zwykła aplikacja nie', () => {
  assert.equal(bezPeku(ZWYKLA), false);
  assert.equal(bezPeku([...ZWYKLA, '--bez-autostartu']), false);
  assert.equal(bezPeku(PROBA), true);
  assert.equal(bezPeku([...ZWYKLA, '--przegladarka-sam']), true);
});

test('Silnik przeglądarki dostaje zastępczy pęk tylko w próbie', () => {
  for (const system of ['darwin', 'linux', 'win32']) assert.deepEqual(dodane(ZWYKLA, system), []);
  assert.deepEqual(dodane(PROBA, 'darwin'), [['use-mock-keychain']]);
  assert.deepEqual(dodane(PROBA, 'linux'), [['password-store', 'basic']]);
  assert.deepEqual(dodane(PROBA, 'win32'), []);
});

test('Ponowny start po aktualizacji: próba zostaje próbą na swoich danych, zwykła aplikacja startuje bez argumentów', () => {
  assert.deepEqual(argumenty(ZWYKLA), []);
  assert.deepEqual(argumenty([...ZWYKLA, '--user-data-dir=/tmp/x']), []);
  assert.deepEqual(argumenty(PROBA), ['--user-data-dir=/tmp/profil', '--sejf-plik', '--bez-autostartu']);
});

test('W próbie nie ma szyfru z pęku, więc nie ma go też żadna część aplikacji', () => {
  const pytaj = (...opcje) => {
    // Electron udawany: gdyby szyfr powstał, wzięłby z niego safeStorage.
    const kod = `require('node:module')._load = ((l) => (n, ...r) => (n === 'electron' ? { safeStorage: {} } : l(n, ...r)))(require('node:module')._load);
      process.stdout.write(String(require(${JSON.stringify(path.join(__dirname, 'pek-mac.js'))}).szyfrAplikacji() !== null));`;
    return spawnSync(process.execPath, ['-e', kod, '--', ...opcje], { encoding: 'utf8' }).stdout;
  };
  assert.equal(pytaj('--sejf-plik'), 'false');
  assert.equal(pytaj('--przegladarka-sam'), 'false');
  assert.equal(pytaj(), 'true');
});

test('Nowe miejsce, które sięga do pęku albo samo rozpoznaje próbę, trzeba dopisać świadomie', () => {
  const pliki = fs.readdirSync(__dirname).filter((p) => p.endsWith('.js') && !p.endsWith('.test.js'));
  const ktore = (wzor) => pliki.filter((p) => wzor.test(fs.readFileSync(path.join(__dirname, p), 'utf8').replace(/^\s*(\/\/|\*|\/\*).*$/gm, '')));
  assert.deepEqual(ktore(/\bsafeStorage\b/), ['main.js', 'pek-mac.js', 'sejf.js']); // każde pyta wcześniej bez-peku.js
  assert.deepEqual(ktore(/usr\/bin\/security|-generic-password/), ['pek-mac.js']);
  assert.deepEqual(ktore(/--sejf-plik/), ['bez-peku.js']);
});
