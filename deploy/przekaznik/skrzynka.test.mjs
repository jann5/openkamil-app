// Skrzynka na kod jednorazowy: kod działa raz, wygasa, ma limity, a przekaźnik widzi tylko skrót i szyfrogram.
// Uruchom: node --test deploy/przekaznik/skrzynka.test.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { register } from 'node:module';
import { DatabaseSync } from 'node:sqlite';
import { test } from 'node:test';

const atrapa = 'export class DurableObject { constructor(ctx, env) { this.ctx = ctx; this.env = env; } }';
register(
  `data:text/javascript,${encodeURIComponent(`
  export async function resolve(s, c, next) {
    if (s === 'cloudflare:workers') return { url: 'data:text/javascript,${encodeURIComponent(atrapa)}', shortCircuit: true };
    return next(s, c);
  }`)}`,
);
globalThis.WebSocketRequestResponsePair = class {};
const { Przekaznik, przekaznik } = await import('./przekaznik.js');
const K = await import('./skrzynka.js');
const wektor = JSON.parse(readFileSync(new URL('./skrzynka.wektor.json', import.meta.url), 'utf8'));

function centrala() {
  const obiekty = new Map();
  const ns = {
    jurisdiction: () => ns,
    idFromName: (name) => ({ name }),
    get({ name }) {
      if (!obiekty.has(name)) {
        const db = new DatabaseSync(':memory:');
        const sql = { exec: (q, ...p) => ((w) => ({ toArray: () => w }))(db.prepare(q).all(...p)) };
        const tabele = () => db.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all().map((w) => w.name);
        const storage = {
          sql,
          budzik: null,
          setAlarm: async (t) => {
            storage.budzik = t;
          },
          deleteAll: async () => tabele().forEach((n) => db.exec(`DROP TABLE ${n}`)),
        };
        const o = new Przekaznik({ id: {}, storage, blockConcurrencyWhile: (f) => f(), setWebSocketAutoResponse() {} }, { PRZEKAZNIK: ns });
        obiekty.set(name, Object.assign(o, { db, tabele, storage }));
      }
      return obiekty.get(name);
    },
  };
  const env = { PRZEKAZNIK: ns };
  const id = wektor.id;
  const pytaj = async (metoda, co = '', cialo, { ip = '203.0.113.7', skrzynka = id } = {}) => {
    const body = cialo === undefined ? undefined : typeof cialo === 'string' ? cialo : JSON.stringify(cialo);
    const r = await przekaznik(new Request(`https://openkamil.com/przekaznik/skrzynka/${skrzynka}${co}`, { method: metoda, body, headers: { 'cf-connecting-ip': ip } }), env);
    const tekst = await r.text();
    assert.equal(r.headers.get('access-control-allow-origin'), '*');
    assert.equal(r.headers.get('cache-control'), 'no-store');
    return { status: r.status, r, tekst, ...(tekst.startsWith('{') ? JSON.parse(tekst) : {}) };
  };
  return { pytaj, obiekt: () => obiekty.get(`skrzynka:${id}`), obiekty };
}

const A = 'a'.repeat(32);
const B = 'b'.repeat(32);
const wpis = (nr, proba = A, dane = wektor.dane) => ({ proba, nr, dane });
const zaMinut = (t, ile) => t.mock.timers.tick(ile * 60_000);

test('droga od polecenia do połączenia: okno zakłada, instalator pisze, okno czyta i zamyka', async () => {
  const { pytaj, obiekt } = centrala();
  const z = await pytaj('POST');
  assert.equal(z.status, 201);
  assert.equal(z.kod_do - z.teraz, K.KOD_MS);
  const puste = await pytaj('GET');
  assert.deepEqual([puste.status, puste.zajeta, puste.nr, puste.dane], [200, false, 0, null]);
  assert.equal((await pytaj('POST', '/stan', wpis(1))).status, 200);
  assert.equal((await pytaj('POST', '/stan', wpis(5))).status, 200);
  for (let i = 0; i < 2; i++) {
    const g = await pytaj('GET'); // odczyt niczego nie kasuje
    assert.deepEqual([g.zajeta, g.nr, g.dane], [true, 5, wektor.dane]);
  }
  assert.equal((await pytaj('POST', '/koniec')).status, 204);
  assert.equal((await pytaj('POST', '/koniec')).status, 204);
  assert.deepEqual([(await pytaj('GET')).status, (await pytaj('GET')).powod], [410, 'zamknieta']);
  assert.equal(obiekt().db.prepare('SELECT dane FROM kod').get().dane, null, 'po zamknięciu szyfrogramu już nie ma');
});

test('atak: zużyty kod. Drugi instalator, zamknięta skrzynka i ponowne założenie dostają odmowę i nic nie zmieniają', async () => {
  const { pytaj } = centrala();
  await pytaj('POST');
  await pytaj('POST', '/stan', wpis(1));
  const obcy = await pytaj('POST', '/stan', wpis(9, B));
  assert.deepEqual([obcy.status, obcy.powod], [409, 'zuzyty']);
  assert.equal((await pytaj('GET')).nr, 1);
  assert.deepEqual([(await pytaj('POST')).status, (await pytaj('GET')).nr], [409, 1], 'założenie drugi raz nie zeruje skrzynki');
  const cofniety = await pytaj('POST', '/stan', wpis(1));
  assert.deepEqual([cofniety.status, cofniety.powod], [409, 'stary']);
  await pytaj('POST', '/koniec');
  assert.equal((await pytaj('POST', '/stan', wpis(20))).status, 410);
  assert.equal((await pytaj('POST')).status, 409, 'zamkniętego kodu nie da się założyć od nowa');
});

test('atak: wygasły kod nie zaczyna instalacji, a zaczęta trwa dalej i ma 24 godziny od ostatniego wpisu', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 1_000_000_000 });
  const pozny = centrala();
  await pozny.pytaj('POST');
  zaMinut(t, 15);
  const r = await pozny.pytaj('POST', '/stan', wpis(1));
  assert.deepEqual([r.status, r.powod], [410, 'wygasl']);
  assert.equal((await pozny.pytaj('GET')).zajeta, false);

  const { pytaj, obiekt } = centrala();
  await pytaj('POST');
  zaMinut(t, 14);
  assert.equal((await pytaj('POST', '/stan', wpis(1))).status, 200);
  zaMinut(t, 23 * 60);
  assert.equal((await pytaj('POST', '/stan', wpis(2))).status, 200, 'kod wygasł dawno, ale instalacja już trwała');
  assert.equal(obiekt().storage.budzik, Date.now() + K.ZYCIE_MS);
  zaMinut(t, 24 * 60);
  assert.deepEqual([(await pytaj('GET')).status, (await pytaj('GET')).powod], [404, 'nieznana'], 'także zanim zadzwoni budzik');
  await obiekt().alarm();
  assert.deepEqual(obiekt().tabele(), [], 'po budziku nie zostaje nic');
});

test('wolne łącze: instalacja ruszona w 14. minucie trwa 5 godzin, a okno cały czas ją widzi i dostaje „połączony”', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 1_000_000_000 });
  // Rytm i limit wpisów z instalatora, żeby zmiana po jednej stronie nie przeszła bokiem.
  const py = readFileSync(new URL('../../src/openkamil/serwer_wlasny/skrzynka.py', import.meta.url), 'utf8');
  const pary = (wzor) => py.match(wzor).slice(1).map(Number);
  const [czesto, rzadko] = pary(/^CO_ILE_S, PO_CZASIE_CO_ILE_S = (\d+), (\d+)/m);
  const [czestych, najwyzej] = pary(/^CZESTE_WPISY, NAJWYZEJ_WPISOW = (\d+), (\d+)/m);

  const { pytaj } = centrala();
  const { kod_do } = await pytaj('POST');
  zaMinut(t, 14);
  const start = Date.now();
  let nr = 1;
  let nastepny = start;
  for (; Date.now() < start + 5 * 3600_000; t.mock.timers.tick(5_000)) {
    if (nr < najwyzej && Date.now() >= nastepny) {
      assert.equal((await pytaj('POST', '/stan', wpis(nr))).status, 200, `wpis ${nr}`);
      nr += 1;
      nastepny = Date.now() + (nr <= czestych ? czesto : rzadko) * 1000;
    }
    const g = await pytaj('GET');
    assert.deepEqual([g.status, g.zajeta, g.nr], [200, true, nr - 1]);
  }
  assert.ok(Date.now() > kod_do + 4 * 3600_000 && nr === najwyzej);
  assert.equal((await pytaj('POST', '/stan', wpis(nr))).status, 200, 'ostatnie słowo instalatora ma zapas w limicie');
  assert.equal((await pytaj('GET')).nr, nr);
  assert.deepEqual([(await pytaj('POST', '/stan', wpis(nr + 1, B))).powod], ['zuzyty'], 'kod dalej jest jednorazowy');
});

test('limity: nowe skrzynki na adres, odczyty, wpisy, rozmiar i zły wpis', async () => {
  const { pytaj, obiekty } = centrala();
  await pytaj('POST');
  for (let i = 1; i < K.NOWE_NA_IP; i++) await pytaj('POST', '', undefined, { skrzynka: i.toString(16).padStart(64, '0') });
  const za = 'f'.repeat(64);
  const r = await pytaj('POST', '', undefined, { skrzynka: za });
  assert.equal(r.status, 429);
  assert.ok(Number(r.r.headers.get('retry-after')) > 0);
  assert.equal(obiekty.has(`skrzynka:${za}`), false, 'odrzucona skrzynka nie powstaje');
  assert.equal((await pytaj('POST', '', undefined, { skrzynka: za, ip: '198.51.100.9' })).status, 201);

  assert.equal((await pytaj('POST', '/stan', 'x'.repeat(K.MAX_WPIS + 1))).status, 413);
  for (const zly of ['{', '[]', 'null', wpis(0), wpis(1.5), wpis(1, 'krotka'), wpis(1, A, 'nie base64!'.repeat(10)), wpis(1, A, 'A'.repeat(2001))])
    assert.equal((await pytaj('POST', '/stan', zly)).status, 400);
  assert.equal((await pytaj('GET')).zajeta, false, 'zły wpis nie zużywa kodu');
  for (let i = 1; i <= K.WPISY; i++) assert.equal((await pytaj('POST', '/stan', wpis(i))).status, 200);
  assert.equal((await pytaj('POST', '/stan', wpis(999))).status, 429);
  for (let i = 1; i < K.ODCZYTY; i++) await pytaj('GET');
  assert.equal((await pytaj('GET')).status, 429);
});

test('nieznane adresy i metody; czytanie nieistniejącej skrzynki niczego nie zapisuje', async () => {
  const { pytaj, obiekt } = centrala();
  assert.deepEqual([(await pytaj('GET')).status, (await pytaj('POST', '/stan', wpis(1))).status, (await pytaj('POST', '/koniec')).status], [404, 404, 404]);
  assert.deepEqual(obiekt().tabele(), []);
  assert.equal((await pytaj('GET', '/stan')).status, 405);
  assert.equal((await pytaj('DELETE')).status, 405);
  for (const zla of ['abc', wektor.id.toUpperCase(), `${wektor.id}0`]) assert.equal((await pytaj('POST', '', undefined, { skrzynka: zla })).status, 404);
});

test('wektor: id i treść liczą się w przeglądarce tak samo jak w instalatorze, a zmieniony bajt odpada', async () => {
  const bajty = (s) => new Uint8Array(Buffer.from(s, 'base64url'));
  const klucz = await crypto.subtle.importKey('raw', bajty(wektor.kod), 'HKDF', false, ['deriveBits']);
  const hkdf = async (salt, info, ile) =>
    new Uint8Array(await crypto.subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt, info: new TextEncoder().encode(info) }, klucz, ile * 8));
  assert.equal(Buffer.from(await hkdf(new Uint8Array(0), 'openkamil/skrzynka/id/1', 32)).toString('hex'), wektor.id);
  const d = bajty(wektor.dane);
  const k = await hkdf(d.slice(0, 16), 'openkamil/skrzynka/tresc/1', 1056);
  const mac = await crypto.subtle.importKey('raw', k.slice(1024), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
  const dobry = (x) => crypto.subtle.verify('HMAC', mac, x.slice(1040), x.slice(0, 1040));
  assert.equal(await dobry(d), true);
  assert.equal(new TextDecoder().decode(d.slice(16, 1040).map((x, i) => x ^ k[i])).trimEnd(), wektor.jawne);
  d[500] ^= 1;
  assert.equal(await dobry(d), false);
});
