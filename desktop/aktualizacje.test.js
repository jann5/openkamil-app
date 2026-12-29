require('./miejsce-testow');
const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const os = require('node:os');
const { execFileSync } = require('node:child_process');
const podpis = require('./podpis-aktualizacji');
const podpisMac = require('./podpis-mac');

// Klucz tylko do testów, tworzony przy każdym uruchomieniu (prawdziwy klucz wydań nigdy nie trafia do repozytorium).
const testowy = crypto.generateKeyPairSync('ed25519');
const obcy = crypto.generateKeyPairSync('ed25519');
const wpis = (wydanie, klucz = testowy.privateKey) => {
  const w = { wydanie, sha256: 'a'.repeat(64), url: '/plik' };
  return klucz ? { ...w, podpis: podpis.podpisz(klucz, 'mac', w) } : w;
};

function aplikacja(kanal, test, prod, { opis = wpis, pobieraj } = {}) {
  const adresy = [], pytania = [], module = {};
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'aktualizacje.js'), 'utf8'), {
    module, __dirname, URL, AbortSignal, Buffer, setInterval: () => ({ unref() {} }),
    setTimeout: (f, ms) => (ms > 10000 ? null : setTimeout(f, ms)), // bez pierwszego sprawdzenia po 20 s
    console: { ...console, warn: process.env.DBG ? console.log : () => {} }, process: { platform: 'darwin', env: {} },
    require(n) {
      if (n === 'electron') return { app: { isPackaged: true, getPath: () => path.join(__dirname, 'nie-ma-takiego') }, dialog: {
        showMessageBox: async o => { pytania.push(o); return { response: 1 }; }
      } };
      if (n === 'node:fs') return { ...fs, readFileSync: (p) => p.endsWith('klucze-aktualizacji.json')
        ? JSON.stringify({ klucze: [podpis.zapisKlucza(testowy.publicKey)] })
        : JSON.stringify({ kanal, wydanie: 50 }) };
      if (n === './podpis-aktualizacji') return podpis;
      return require(n);
    },
    fetch: pobieraj || (async url => {
      adresy.push(url.pathname);
      const wydanie = url.pathname.includes('/test/') ? test : prod;
      return { ok: !!wydanie, json: async () => ({ mac: opis(wydanie) }) };
    }),
  });
  return { api: module.exports, adresy, pytania };
}
test('Publiczna nie przechodzi na test', async () => {
  const { api, adresy } = aplikacja('', 90, 50);
  assert.equal((await api.sprawdz()).faza, 'brak');
  assert.deepEqual(adresy, ['/pobierz/wersja.json']);
});
test('Starszy kanał testowy widzi produkcję, anulowanie nie zaczyna pobierania', async () => {
  const { api, pytania } = aplikacja('test', 40, 60);
  const a = await api.sprawdz();
  assert.equal(a.nowe, 60);
  assert.equal(a.przejscie, true);
  assert.equal((await api.aktualizuj()).faza, 'dostepna');
  assert.equal(pytania.length, 1);
});
test('Nowsze testowe zachowuje kanał', async () => {
  const { api } = aplikacja('test', 70, 60);
  const a = await api.sprawdz();
  assert.equal(a.nowe, 70);
  assert.equal(a.przejscie, false);
});
test('Awaria sprawdzania produkcji nie oznacza najnowszej wersji', async () => {
  const { api } = aplikacja('test', 50, null);
  await api.sprawdz();
  assert.equal(api.udane(), false);
});
function blad(code) {
  return Object.assign(new Error(`spawn ${code}`), { code });
}
test('Zajęty instalator: ponawia, aż system go wypuści', async () => {
  const { api } = aplikacja('', 50, 50);
  const proby = [];
  await api.uruchomGdyWolny('i.exe', ['/S'], {
    coMs: 1,
    uruchom: async (plik) => { proby.push(plik); if (proby.length < 3) throw blad('EBUSY'); },
  });
  assert.equal(proby.length, 3);
});
test('Inny błąd uruchomienia nie jest ponawiany', async () => {
  const { api } = aplikacja('', 50, 50);
  let proby = 0;
  await assert.rejects(
    api.uruchomGdyWolny('i.exe', [], { coMs: 1, uruchom: async () => { proby++; throw blad('ENOENT'); } }),
    { code: 'ENOENT' },
  );
  assert.equal(proby, 1);
});
test('Plik zajęty dłużej niż limit: błąd, zostaje stara wersja', async () => {
  const { api } = aplikacja('', 50, 50);
  let proby = 0;
  await assert.rejects(
    api.uruchomGdyWolny('i.exe', [], { doMs: 30, coMs: 5, uruchom: async () => { proby++; throw blad('EBUSY'); } }),
    { code: 'EBUSY' },
  );
  assert.ok(proby >= 2);
});

test('Podpisana nowa wersja: przycisk „Aktualizuj”', async () => {
  const { api } = aplikacja('', null, 60);
  const a = await api.sprawdz();
  assert.equal(a.faza, 'dostepna');
  assert.equal(a.nowe, 60);
  assert.equal(a.odrzucone, null);
});
for (const [nazwa, opis] of [
  ['bez podpisu', (w) => wpis(w, null)],
  ['podpisana obcym kluczem', (w) => wpis(w, obcy.privateKey)],
  ['z podmienioną sumą', (w) => ({ ...wpis(w), sha256: 'b'.repeat(64) })],
  ['z podmienionym adresem', (w) => ({ ...wpis(w), url: '/inny-plik' })],
  ['z podbitym numerem', (w) => ({ ...wpis(w), wydanie: w + 1 })],
  ['z podpisem dla Windows', (w) => { const x = { wydanie: w, sha256: 'a'.repeat(64), url: '/plik' }; return { ...x, podpis: podpis.podpisz(testowy.privateKey, 'windows', x) }; }],
]) {
  test(`Nowa wersja ${nazwa}: nic się nie pobiera, zostaje obecna`, async () => {
    const { api } = aplikacja('', null, 60, { opis });
    const a = await api.sprawdz();
    assert.equal(a.faza, 'brak');
    assert.equal(a.nowe, null);
    assert.ok(a.odrzucone >= 60);
    assert.equal(api.udane(), true);
    assert.equal((await api.aktualizuj(60)).faza, 'brak');
  });
}
test('Wersja testowa: niepodpisana produkcja nie wygrywa z podpisanym kanałem testowym', async () => {
  const { api } = aplikacja('test', 70, 90, { opis: (w) => wpis(w, w === 90 ? null : testowy.privateKey) });
  const a = await api.sprawdz();
  assert.equal(a.nowe, 70);
  assert.equal(a.przejscie, false);
  assert.equal(a.odrzucone, 90);
});
/** Aplikacja, której Kamil odpowiada po kolei `odpowiedzi` (ostatnia powtarza się bez końca). */
function pracujaca(odpowiedzi) {
  const { api } = aplikacja('', 50, 50);
  const fazy = [];
  let pytan = 0;
  api.wlacz({
    naZmiane: (s) => fazy.push(s.faza),
    czyPracuje: async () => odpowiedzi[Math.min(pytan++, odpowiedzi.length - 1)],
  });
  return { api, fazy, pytan: () => pytan };
}
test('Kamil nic nie robi: aktualizacja nie czeka', async () => {
  const { api, fazy, pytan } = pracujaca([false]);
  await api.czekajNaKoniecPracy(1);
  assert.equal(pytan(), 1);
  assert.deepEqual(fazy, []);
});
test('Kamil pracuje: aktualizacja czeka do końca pracy, a chwilowy brak odpowiedzi jej nie przyspiesza', async () => {
  const { api, fazy, pytan } = pracujaca([true, null, null, true, false]);
  await api.czekajNaKoniecPracy(1);
  assert.equal(pytan(), 5);
  assert.deepEqual(fazy, ['czeka']);
});
test('„Zainstaluj teraz” kończy czekanie, a sprawdzanie w tym czasie nie zmienia stanu', async () => {
  const { api } = pracujaca([true]);
  const czekanie = api.czekajNaKoniecPracy(1);
  await new Promise((ok) => setTimeout(ok, 20));
  assert.equal((await api.sprawdz()).faza, 'czeka');
  await api.aktualizuj();
  await czekanie;
});
test('Kamil nie odpowiada: aktualizacja nie czeka bez końca', async () => {
  const { api, pytan } = pracujaca([null]);
  await api.czekajNaKoniecPracy(1);
  assert.equal(pytan(), 5);
});
const teksty = require('./teksty-aplikacji').t().aktualizacje;
/** Prawdziwe pobieranie (`pobierz`) z serwera na tym komputerze: `tresc` zapisywana do pliku `cel`. */
async function pobieranie(tresc, cel, sha256) {
  const serwer = require('node:http').createServer((_z, o) => o.end(tresc));
  await new Promise((ok) => serwer.listen(0, '127.0.0.1', ok));
  const { api } = aplikacja('', 50, 50, { pobieraj: fetch });
  try {
    await api.pobierz(`http://127.0.0.1:${serwer.address().port}/`, cel, sha256);
    return null;
  } catch (e) {
    return api.komunikatBledu(e);
  } finally {
    serwer.closeAllConnections();
    serwer.close();
  }
}
const tresc = crypto.randomBytes(6 * 1024 * 1024);
const suma = crypto.createHash('sha256').update(tresc).digest('hex');
test('Pobieranie: cały plik na dysku, a zła suma i błąd zapisu kończą się komunikatem', async () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-pobieranie-'));
  try {
    assert.equal(await pobieranie(tresc, path.join(k, 'a'), suma), null);
    assert.ok(fs.readFileSync(path.join(k, 'a')).equals(tresc));
    assert.equal(await pobieranie(tresc, path.join(k, 'b'), 'a'.repeat(64)), teksty.uszkodzony);
    assert.equal(await pobieranie(tresc, path.join(k, 'nie-ma', 'c'), suma), teksty.nieUdalo);
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});
test('Pełny dysk: człowiek wie, że brakuje miejsca', { skip: process.platform !== 'darwin' }, async () => {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-maly-dysk-'));
  const punkt = path.join(k, 'dysk');
  execFileSync('hdiutil', ['create', '-quiet', '-size', '3m', '-fs', 'HFS+', '-volname', 'ok-maly', path.join(k, 'maly.dmg')]);
  execFileSync('hdiutil', ['attach', '-quiet', '-nobrowse', '-mountpoint', punkt, path.join(k, 'maly.dmg')]);
  try {
    assert.equal(await pobieranie(tresc, path.join(punkt, 'a'), suma), teksty.brakMiejsca);
  } finally {
    execFileSync('hdiutil', ['detach', '-quiet', '-force', punkt]);
    fs.rmSync(k, { recursive: true, force: true });
  }
});
test('Bez internetu i pełny dysk przy kopiowaniu: osobne komunikaty', async () => {
  const { api } = aplikacja('', 50, 50);
  assert.equal(api.komunikatBledu(await fetch('http://127.0.0.1:1/').catch((e) => e)), teksty.bladPobrania);
  assert.equal(api.komunikatBledu(new Error('Command failed: ditto\nditto: a: No space left on device')), teksty.brakMiejsca);
});
test('Aplikacja ma klucz wydań, a pakiet zawiera moduł podpisu i klucze', () => {
  const { klucze } = JSON.parse(fs.readFileSync(path.join(__dirname, 'klucze-aktualizacji.json'), 'utf8'));
  assert.equal(podpis.kluczePubliczne(klucze).length, klucze.length);
  assert.ok(klucze.length >= 1);
  const pliki = JSON.parse(fs.readFileSync(path.join(__dirname, 'package.json'), 'utf8')).build.files;
  for (const p of ['aktualizacje.js', 'podpis-aktualizacji.js', 'klucze-aktualizacji.json']) assert.ok(pliki.includes(p), p);
});

/** wydanie.js w osobnym katalogu z testowym kluczem publicznym (prawdziwego prywatnego nie używamy w testach). */
function katalogWydania() {
  const k = fs.mkdtempSync(path.join(os.tmpdir(), 'ok-wydanie-'));
  for (const p of ['wydanie.js', 'podpis-aktualizacji.js', 'podpis-mac.js', 'package.json']) fs.copyFileSync(path.join(__dirname, p), path.join(k, p));
  fs.writeFileSync(path.join(k, 'klucze-aktualizacji.json'), JSON.stringify({ klucze: [podpis.zapisKlucza(testowy.publicKey)] }));
  fs.writeFileSync(path.join(k, 'wydanie.json'), JSON.stringify({ wydanie: 1765500000 }));
  fs.writeFileSync(path.join(k, 'OpenKamil-mac.dmg'), 'dmg');
  return k;
}
// Wymaganie podpisu, z którym wolno wydać paczkę na Maca (podpis-mac.js).
const STALY = podpisMac.stale(podpisMac.CERTYFIKAT_WYDAN);
const wydanie = (k, args, env = {}) => {
  try {
    return { kod: 0, out: execFileSync(process.execPath, [path.join(k, 'wydanie.js'), ...args], { cwd: k, env: { PATH: process.env.PATH, ...env }, encoding: 'utf8', stdio: 'pipe' }) };
  } catch (e) {
    return { kod: e.status, out: `${e.stdout}${e.stderr}` };
  }
};
test('Wydanie: scal odmawia bez podpisu, podpisz + scal daje wpis, który aplikacja przyjmie', () => {
  const k = katalogWydania();
  try {
    assert.equal(wydanie(k, ['opisz', 'mac', path.join(k, 'OpenKamil-mac.dmg')]).kod, 0);
    const opis = path.join(k, 'OpenKamil-mac.json');
    const cel = path.join(k, 'wersja.json');
    fs.writeFileSync(cel, JSON.stringify({ windows: { wydanie: 1, sha256: 'c'.repeat(64), url: '/pobierz/OpenKamil-windows.exe' } }));
    const bez = wydanie(k, ['scal', cel, opis]);
    assert.equal(bez.kod, 1);
    assert.match(bez.out, /bez poprawnego podpisu/);
    assert.equal(wydanie(k, ['podpisz', opis]).kod, 1, 'bez klucza nie podpisuje');
    const pem = path.join(k, 'obcy.pem');
    fs.writeFileSync(pem, obcy.privateKey.export({ format: 'pem', type: 'pkcs8' }));
    assert.match(wydanie(k, ['podpisz', opis], { OPENKAMIL_KLUCZ_PODPISU: pem }).out, /nie ma w klucze-aktualizacji/);
    fs.writeFileSync(pem, testowy.privateKey.export({ format: 'pem', type: 'pkcs8' }));
    // Paczki, której nikt nie uruchomił, nie da się podpisać ani wydać; dowód jest ważny tylko dla tej samej sumy.
    const dmg = path.join(k, 'OpenKamil-mac.dmg');
    assert.match(wydanie(k, ['podpisz', opis], { OPENKAMIL_KLUCZ_PODPISU: pem }).out, /nie była uruchomiona/);
    assert.equal(wydanie(k, ['wolno-wydac', dmg]).kod, 1);
    fs.writeFileSync(dmg, 'inna paczka');
    assert.equal(wydanie(k, ['sprawdzone', dmg, STALY]).kod, 0);
    fs.writeFileSync(dmg, 'dmg');
    assert.equal(wydanie(k, ['wolno-wydac', dmg]).kod, 1);
    assert.equal(wydanie(k, ['podpisz', opis], { OPENKAMIL_KLUCZ_PODPISU: pem }).kod, 1);
    // Uruchomiona, ale z podpisem ad hoc albo nieznanym: po takiej aktualizacji ludzie traciliby zgody w macOS.
    for (const zle of ['', 'cdhash H"00"', podpisMac.stale('A'.repeat(40))]) {
      assert.equal(wydanie(k, ['sprawdzone', dmg, zle]).kod, 0);
      assert.match(wydanie(k, ['wolno-wydac', dmg]).out, /straciliby zgody.*--do-publikacji/);
      assert.equal(wydanie(k, ['podpisz', opis], { OPENKAMIL_KLUCZ_PODPISU: pem }).kod, 1);
    }
    assert.equal(wydanie(k, ['sprawdzone', dmg, STALY]).kod, 0);
    assert.equal(wydanie(k, ['wolno-wydac', dmg]).kod, 0);
    assert.equal(wydanie(k, ['podpisz', opis], { OPENKAMIL_KLUCZ_PODPISU: pem }).kod, 0);
    assert.equal(wydanie(k, ['scal', cel, opis]).kod, 0);
    const wynik = JSON.parse(fs.readFileSync(cel, 'utf8'));
    assert.ok(wynik.windows, 'inne platformy zostają');
    assert.equal(wynik.mac.url, '/pobierz/OpenKamil-mac.dmg');
    assert.ok(podpis.sprawdz([testowy.publicKey], 'mac', wynik.mac));
    assert.ok(!fs.readFileSync(cel, 'utf8').includes('PRIVATE'), 'klucz prywatny nie trafia do opisu');
    // Wycofanie na kod, który nie zna bazy już wydanej wersji, zatrzymałoby aplikację u wszystkich.
    fs.writeFileSync(cel, JSON.stringify({ mac: { ...wynik.mac, baza: 23 } }));
    const starsza = wydanie(k, ['scal', cel, opis]);
    assert.equal(starsza.kod, 1);
    assert.match(starsza.out, /dołóż brakujące migracje/);
    assert.equal(JSON.parse(fs.readFileSync(cel, 'utf8')).mac.baza, 23, 'opis wydania zostaje bez zmian');
    for (const wydana of [22, 23]) {
      fs.writeFileSync(cel, JSON.stringify({ mac: { ...wynik.mac, baza: wydana } }));
      fs.writeFileSync(opis, JSON.stringify({ mac: { ...wynik.mac, baza: 23 } }));
      assert.equal(wydanie(k, ['scal', cel, opis]).kod, 0);
    }
  } finally {
    fs.rmSync(k, { recursive: true, force: true });
  }
});

test('Powrót poprzedniej wersji: komunikat raz i dopiero przy oknie, więc nie zatrzymuje startu Kamila', () => {
  const okienka = [], module = {};
  const cofniete = [777, null];
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'aktualizacje.js'), 'utf8'), {
    module, __dirname, URL, console, process: { platform: 'darwin', env: {} }, setTimeout: () => {}, setInterval: () => ({ unref() {} }),
    require(n) {
      if (n === 'electron') return { app: { isPackaged: true, getPath: () => '/dane' }, dialog: { showMessageBox: async (...a) => { okienka.push(a); return { response: 0 }; } } };
      if (n === './ratunek-aktualizacji') return { odczytajCofniete: () => cofniete.shift() };
      return require(n);
    },
  });
  module.exports.wlacz({});
  assert.equal(okienka.length, 0, 'przy starcie nic nie zatrzymuje aplikacji');
  const okno = {};
  module.exports.powiedzOCofnietej(okno);
  module.exports.powiedzOCofnietej(okno);
  assert.equal(okienka.length, 1);
  assert.equal(okienka[0][0], okno);
  assert.match(okienka[0][1].message, /poprzednia wersja/);
});
