// Stały podpis aplikacji na Maca: budowa do publikacji nie zrobi po cichu podpisu ad hoc, a próbna i CI działają bez klucza.
require('./miejsce-testow');
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { CERTYFIKAT_WYDAN, wybierz, zWyniku, stale, czemuNieWydawac } = require('./podpis-mac');

const INNY = 'AB'.repeat(20);
const z = (odcisk, reszta = {}) => ({ OPENKAMIL_PODPIS_ODCISK: odcisk, OPENKAMIL_PODPIS_PEK: '/pek', ...reszta });

test('bez certyfikatu: próbna i CI ad hoc, a do publikacji budowa staje i mówi, co podać', () => {
  assert.equal(wybierz({ env: {} }), 'ad-hoc');
  assert.equal(wybierz({ env: { MAC_CERT_P12_BASE64: '', OPENKAMIL_PODPIS_ODCISK: '' } }), 'ad-hoc', 'puste sekrety w CI');
  assert.throws(() => wybierz({ env: {}, doPublikacji: true }), /zatrzymana.*OPENKAMIL_PODPIS_ODCISK/s);
});

test('podany certyfikat: próbna przyjmie każdy, do publikacji tylko certyfikat wydań', () => {
  assert.equal(wybierz({ env: z(INNY) }), 'staly');
  assert.throws(() => wybierz({ env: z(INNY), doPublikacji: true }), /to nie certyfikat wydań/);
  assert.equal(wybierz({ env: z(CERTYFIKAT_WYDAN), doPublikacji: true }), 'staly');
  assert.equal(wybierz({ env: z(CERTYFIKAT_WYDAN.toLowerCase()), doPublikacji: true }), 'staly');
  assert.equal(wybierz({ env: z(CERTYFIKAT_WYDAN), doPublikacji: true, developerId: true }), 'staly', 'podany wygrywa z pękiem');
});

test('źle podany certyfikat nigdy nie kończy się podpisem ad hoc', () => {
  assert.throws(() => wybierz({ env: z('') }), /odciskiem SHA-1/, 'sam pęk bez odcisku');
  assert.throws(() => wybierz({ env: z('OpenKamil') }), /odciskiem SHA-1/);
  assert.throws(() => wybierz({ env: z(INNY, { MAC_CERT_P12_BASE64: 'x' }) }), /dwa certyfikaty/);
});

test('certyfikat Apple wystarcza do publikacji', () => {
  assert.equal(wybierz({ env: { MAC_CERT_P12_BASE64: 'x' }, doPublikacji: true }), 'developer-id');
  assert.equal(wybierz({ env: {}, doPublikacji: true, developerId: true }), 'developer-id');
});

test('wydać wolno tylko paczkę ze stałym podpisem aplikacji', () => {
  const id = 'identifier "com.openkamil.komputer"';
  const zgodne = `Executable=/x\ndesignated => ${id} and certificate leaf = H"${CERTYFIKAT_WYDAN.toLowerCase()}"\n`;
  assert.equal(zWyniku(zgodne), stale(CERTYFIKAT_WYDAN));
  assert.equal(czemuNieWydawac(zWyniku(zgodne)), null);
  const apple = `${id} and anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] /* exists */ and certificate leaf[subject.OU] = ABCDE12345`;
  assert.equal(czemuNieWydawac(apple), null);
  const adhoc = zWyniku('Executable=/x\n# designated => cdhash H"d9a212c4"\n');
  assert.match(czemuNieWydawac(adhoc), /ad hoc.*--do-publikacji/);
  assert.match(czemuNieWydawac(''), /nie ma zapisanego podpisu/);
  assert.match(czemuNieWydawac(stale(INNY)), /inny podpis/);
  assert.match(czemuNieWydawac(stale(CERTYFIKAT_WYDAN).replace('komputer', 'inna')), /inny podpis/);
  assert.match(czemuNieWydawac(id), /inny podpis/, 'samo id spełni każdy program o tej nazwie');
});

test('buduj.sh staje, zanim skasuje poprzednią budowę', () => {
  // Kopia skryptu w osobnym katalogu: gdyby ruszył dalej, skasuje tylko pliki tego testu.
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-buduj-'));
  try {
    for (const p of ['buduj.sh', 'podpis-mac.js', 'package.json']) fs.copyFileSync(path.join(__dirname, p), path.join(k, p));
    fs.mkdirSync(path.join(k, 'dist'));
    fs.writeFileSync(path.join(k, 'dist', 'poprzednia'), '');
    const buduj = (args, env = {}) =>
      spawnSync('bash', [path.join(k, 'buduj.sh'), ...args], {
        env: { PATH: process.env.PATH, HOME: k, OPENKAMIL_UI_DIST: k, ...env },
        encoding: 'utf8',
      });
    const bez = buduj(['--do-publikacji']);
    assert.equal(bez.status, 1);
    assert.match(bez.stderr, /Budowa do publikacji zatrzymana: brakuje stałego certyfikatu/);
    const obcy = buduj(['--do-publikacji'], z(INNY));
    assert.equal(obcy.status, 1);
    assert.match(obcy.stderr, /nie certyfikat wydań/);
    assert.equal(buduj(['--do-publikaci']).status, 2, 'literówka w opcji nie robi zwykłej wersji próbnej');
    assert.ok(fs.existsSync(path.join(k, 'dist', 'poprzednia')));
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});
