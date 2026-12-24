// Sygnał z innego programu (webhook): POST /przekaznik/<pokoj>/zaczep/<klucz> trafia do komputera albo do skrzynki.
// Uruchom: node --test deploy/przekaznik/zaczep.test.mjs
import assert from 'node:assert/strict';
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
globalThis.WebSocket = { OPEN: 1 };

const { MAX_ZACZEP, ZACZEP_CZEKA, ZACZEPY, Przekaznik, przekaznik } = await import('./przekaznik.js');

function ctx() {
  const db = new DatabaseSync(':memory:');
  const gniazda = [];
  return {
    storage: {
      sql: {
        exec: (q, ...p) => {
          const wiersze = db.prepare(q).all(...p);
          return { toArray: () => wiersze };
        },
      },
    },
    blockConcurrencyWhile: (f) => f(),
    setWebSocketAutoResponse: () => {},
    acceptWebSocket: (ws, tagi) => gniazda.push([ws, tagi]),
    getWebSockets: (tag) => gniazda.filter(([, t]) => t.includes(tag)).map(([w]) => w),
    getTags: (ws) => gniazda.find(([w]) => w === ws)?.[1] || [],
    getWebSocketAutoResponseTimestamp: () => null,
  };
}

const A = 'a'.repeat(32);
const KLUCZ = 'b'.repeat(32);

function swiat({ zalozony = true } = {}) {
  const env = {};
  const pokoje = new Map();
  env.PRZEKAZNIK = {
    jurisdiction() {
      return this;
    },
    idFromName: (n) => n,
    get: (n) => {
      if (!pokoje.has(n)) pokoje.set(n, new Przekaznik(ctx(), env));
      return pokoje.get(n);
    },
  };
  const p = env.PRZEKAZNIK.get(A);
  if (zalozony) p.zaloz();
  const wyslane = [];
  const ws = {
    readyState: 1,
    send: (x) => wyslane.push(JSON.parse(x)),
    close() {},
    serializeAttachment(a) {
      this.a = a;
    },
    deserializeAttachment() {
      return this.a;
    },
  };
  const polacz = () => {
    ws.serializeAttachment({ od: Date.now() });
    p.ctx.acceptWebSocket(ws, ['komputer']);
  };
  const wyslij = (cialo, { metoda = 'POST', pokoj = A } = {}) =>
    przekaznik(new Request(`https://openkamil.test/przekaznik/${pokoj}/zaczep/${KLUCZ}`, { method: metoda, body: metoda === 'POST' ? cialo : undefined }), env);
  return { p, wyslane, polacz, wyslij };
}

const zSkrzynki = (p) => p.sql("SELECT od, dane FROM skrzynka WHERE do_kogo = 'komputer'");

test('włączony komputer dostaje sygnał od razu', async () => {
  const s = swiat();
  s.polacz();
  const r = await s.wyslij('{"imie":"Ola"}');
  assert.equal(r.status, 202);
  assert.deepEqual(s.wyslane, [{ typ: 'wiadomosc', od: 'zaczep', dane: JSON.stringify({ klucz: KLUCZ, tresc: '{"imie":"Ola"}' }) }]);
  assert.equal(zSkrzynki(s.p).length, 0);
});

test('wyłączony komputer: sygnał czeka w skrzynce, a nadawca to słyszy', async () => {
  const s = swiat();
  const r = await s.wyslij('hej');
  assert.equal(r.status, 202);
  // Ten pokój nie wie, na czym działa Kamil: zdanie nie mówi ani o komputerze, ani o serwerze, i ma obie wersje.
  const tekst = await r.text();
  assert.equal(tekst, ZACZEP_CZEKA);
  assert.match(tekst, /^Przyjęte\. .*zadanie ruszy.*\nAccepted\. .*task will start/);
  assert.doesNotMatch(tekst, /komputer|serwer|computer|server|wyłącz/i);
  assert.equal(zSkrzynki(s.p)[0].od, 'zaczep');
});

test('nieznany pokój, zła metoda i za duża treść', async () => {
  assert.equal((await swiat({ zalozony: false }).wyslij('x')).status, 404);
  assert.equal((await swiat().wyslij('x', { pokoj: 'zly' })).status, 404);
  assert.equal((await swiat().wyslij(undefined, { metoda: 'GET' })).status, 405);
  const s = swiat();
  assert.equal((await s.wyslij('x'.repeat(MAX_ZACZEP + 1))).status, 413);
  assert.equal(zSkrzynki(s.p).length, 0);
});

test('limit sygnałów na pokój', async () => {
  const s = swiat();
  s.polacz();
  for (let i = 0; i < ZACZEPY; i += 1) assert.equal((await s.wyslij('x')).status, 202);
  assert.equal((await s.wyslij('x')).status, 429);
});
