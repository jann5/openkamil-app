// node --test desktop/przekaznik.test.js  (uruchamia też tests/test_przekaznik_aplikacji.py)
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
require('./miejsce-testow');
const test = require('node:test');

const { polacz, parsujPolacz, sprawdzBilet } = require('./przekaznik');

const BILET = 'b'.repeat(43);

const wolnyPort = () =>
  new Promise((ok) => {
    const s = net.createServer().listen(0, '127.0.0.1', () => {
      const { port } = s.address();
      s.close(() => ok(port));
    });
  });

const get = (adres) =>
  new Promise((ok, blad) => {
    http
      .get(adres, (r) => {
        let t = '';
        r.on('data', (k) => (t += k));
        r.on('end', () => ok({ status: r.statusCode, tekst: t }));
      })
      .on('error', blad);
  });

/** Atrapa Kamila na serwerze (na pętli zwrotnej, więc wolno po http). */
async function atrapaSerwera(info, przyjmij) {
  const zapisane = { get: 0, post: [] };
  const s = http.createServer((req, res) => {
    let cialo = '';
    req.on('data', (k) => (cialo += k));
    req.on('end', () => {
      assert.equal(req.url, `/ai/przekaznik/${BILET}`);
      assert.equal(req.headers['x-openkamil'], '1');
      if (req.method === 'GET') {
        zapisane.get += 1;
        res.writeHead(200, { 'Content-Type': 'application/json' }).end(JSON.stringify(info));
        return;
      }
      const z = JSON.parse(cialo).zapytanie;
      zapisane.post.push(z);
      const ok = przyjmij(z);
      res
        .writeHead(ok ? 200 : 422, { 'Content-Type': 'application/json' })
        .end(JSON.stringify(ok ? { zalogowany: true } : { detail: 'Ten powrót nie pasuje do tego logowania.' }));
    });
  });
  await new Promise((ok) => s.listen(0, '127.0.0.1', ok));
  return { serwer: `http://127.0.0.1:${s.address().port}`, zapisane, zamknij: () => s.close() };
}

const info = (port, host = '127.0.0.1', dostawca = 'chatgpt', strona = 'https://auth.openai.com/oauth/authorize') => ({
  dostawca,
  nazwa: dostawca === 'chatgpt' ? 'ChatGPT' : 'Gemini',
  adres: `${strona}?redirect_uri=${encodeURIComponent(`http://${host}:${port}/auth/callback`)}&state=ST1`,
  host,
  port,
  sciezka: '/auth/callback',
  limit_s: 30,
});

const katalog = () => fs.mkdtempSync(path.join(os.tmpdir(), 'ok-przekaznik-'));

test('link: tylko https (albo ten komputer) i poprawny bilet', () => {
  assert.deepEqual(parsujPolacz(`openkamil://polacz?serwer=https://kamil.firma.pl/start/&bilet=${BILET}`), {
    serwer: 'https://kamil.firma.pl',
    bilet: BILET,
  });
  assert.throws(() => parsujPolacz(`openkamil://polacz?serwer=http://kamil.firma.pl&bilet=${BILET}`));
  assert.throws(() => parsujPolacz(`openkamil://polacz?serwer=https://a:b@kamil.firma.pl&bilet=${BILET}`));
  assert.throws(() => parsujPolacz('openkamil://polacz?serwer=https://kamil.firma.pl&bilet=krotki'));
  assert.throws(() => parsujPolacz(`openkamil://otworz?serwer=https://kamil.firma.pl&bilet=${BILET}`));
  assert.equal(parsujPolacz(`openkamil://polacz?serwer=http://localhost:8000&bilet=${BILET}`).serwer, 'http://localhost:8000');
});

test('bilet: tylko znani dostawcy, ich strony logowania i powrót na pętlę zwrotną', () => {
  assert.equal(sprawdzBilet(info(1455)).port, 1455);
  assert.equal(sprawdzBilet(info(41491, 'localhost', 'gemini', 'https://accounts.google.com/o/oauth2/auth')).host, 'localhost');
  assert.throws(() => sprawdzBilet(info(1455, '127.0.0.1', 'chatgpt', 'https://zly.example/oauth')));
  assert.throws(() => sprawdzBilet(info(1455, '127.0.0.1', 'gemini')));  // strona OpenAI nie dla Gemini
  assert.throws(() => sprawdzBilet({ ...info(1455), dostawca: 'claude' }));
  assert.throws(() => sprawdzBilet({ ...info(1455), port: 22 }));
  assert.throws(() => sprawdzBilet({ ...info(1455), host: '10.0.0.1' }));
  const obcyPowrot = info(1455);
  obcyPowrot.adres = obcyPowrot.adres.replace(encodeURIComponent('http://127.0.0.1'), encodeURIComponent('http://zly.example'));
  assert.throws(() => sprawdzBilet(obcyPowrot));
});

for (const host of ['127.0.0.1', 'localhost']) {
  test(`pełne logowanie przez aplikację (powrót na ${host})`, async () => {
    const port = await wolnyPort();
    const k = await atrapaSerwera(info(port, host), (z) => z === 'code=C0D&state=ST1');
    const powiadomienia = [];
    let strona = null;
    let przegladarka = null;
    const wynik = await polacz(
      `openkamil://polacz?serwer=${k.serwer}&bilet=${BILET}`,
      {
        zapytaj: async () => ({ zgoda: true, zapamietaj: true }),
        otworz: (adres) => (przegladarka = (async () => {
          assert.ok(adres.startsWith('https://auth.openai.com/'));
          // przeglądarka po „Zezwól”: obca ścieżka nic nie daje, właściwy powrót kończy logowanie
          assert.equal((await get(`http://${host}:${port}/inne`)).status, 404);
          strona = await get(`http://${host}:${port}/auth/callback?code=C0D&state=ST1`);
        })()),
        powiadom: (t, b) => powiadomienia.push([t, b]),
      },
      katalog(),
    );
    await przegladarka;
    k.zamknij();
    assert.equal(wynik.ok, true);
    assert.deepEqual(k.zapisane.post, ['code=C0D&state=ST1']);
    assert.equal(strona.status, 200);
    assert.match(strona.tekst, /połączone/);
    assert.equal(powiadomienia[0][0], 'Konto połączone');
    await assert.rejects(get(`http://127.0.0.1:${port}/auth/callback?code=x`));  // nasłuch zamknięty
  });
}

test('bez zgody na serwer nic nie idzie do serwera; zgoda zapamiętana pyta tylko raz', async () => {
  const port = await wolnyPort();
  const k = await atrapaSerwera(info(port), () => true);
  const dir = katalog();
  let pytania = 0;
  const ui = (zgoda) => ({
    zapytaj: async () => {
      pytania += 1;
      return { zgoda, zapamietaj: true };
    },
    otworz: () => get(`http://127.0.0.1:${port}/auth/callback?code=C&state=ST1`),
    powiadom: () => {},
  });
  assert.equal((await polacz(`openkamil://polacz?serwer=${k.serwer}&bilet=${BILET}`, ui(false), dir)).ok, false);
  assert.equal(k.zapisane.get, 0);
  assert.equal((await polacz(`openkamil://polacz?serwer=${k.serwer}&bilet=${BILET}`, ui(true), dir)).ok, true);
  assert.equal((await polacz(`openkamil://polacz?serwer=${k.serwer}&bilet=${BILET}`, ui(true), dir)).ok, true);
  assert.equal(pytania, 2);
  k.zamknij();
});

test('serwer odrzuca powrót: strona i powiadomienie mówią, co dalej', async () => {
  const port = await wolnyPort();
  const k = await atrapaSerwera(info(port), () => false);
  let strona = null;
  let przegladarka = null;
  const powiadomienia = [];
  const wynik = await polacz(
    `openkamil://polacz?serwer=${k.serwer}&bilet=${BILET}`,
    {
      zapytaj: async () => ({ zgoda: true, zapamietaj: false }),
      otworz: () => (przegladarka = (async () => {
        strona = await get(`http://127.0.0.1:${port}/auth/callback?code=ZLY&state=ST1`);
      })()),
      powiadom: (t, b) => powiadomienia.push([t, b]),
    },
    katalog(),
  );
  await przegladarka;
  k.zamknij();
  assert.equal(wynik.ok, false);
  assert.equal(strona.status, 502);
  assert.match(strona.tekst, /nie pasuje/);
  assert.equal(powiadomienia[0][0], 'Nie udało się połączyć konta');
});

test('zajęty port: czytelny komunikat, przeglądarka się nie otwiera', async () => {
  const port = await wolnyPort();
  const zajety = http.createServer().listen(port, '127.0.0.1');
  await new Promise((ok) => zajety.once('listening', ok));
  const k = await atrapaSerwera(info(port), () => true);
  const powiadomienia = [];
  let otwarte = false;
  const wynik = await polacz(
    `openkamil://polacz?serwer=${k.serwer}&bilet=${BILET}`,
    { zapytaj: async () => ({ zgoda: true }), otworz: () => (otwarte = true), powiadom: (t, b) => powiadomienia.push(b) },
    katalog(),
  );
  zajety.close();
  k.zamknij();
  assert.equal(wynik.ok, false);
  assert.equal(otwarte, false);
  assert.match(powiadomienia[0], /zajęty/);
});
