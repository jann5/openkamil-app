// Telefon uśpiony: wyniki czekają w skrzynce, a „co Kamil robi teraz” znika od razu.
// Uruchom: node --test deploy/przekaznik/telefon.test.mjs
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
const { Przekaznik } = await import('./przekaznik.js');

const URZ = 'a'.repeat(16);

function pokoj() {
  const db = new DatabaseSync(':memory:');
  const gniazda = [];
  const exec = (q, ...p) => {
    const wiersze = db.prepare(q).all(...p);
    return { toArray: () => wiersze };
  };
  const ctx = {
    storage: { sql: { exec } },
    blockConcurrencyWhile: (f) => f(),
    setWebSocketAutoResponse: () => {},
    getWebSockets: (tag) => gniazda.filter(([, t]) => t.includes(tag)).map(([w]) => w),
    getTags: (ws) => gniazda.find(([w]) => w === ws)?.[1] || [],
    getWebSocketAutoResponseTimestamp: () => null,
  };
  const p = new Przekaznik(ctx, {});
  const polacz = (...tagi) => {
    const ws = { readyState: 1, wyslane: [], send: (x) => ws.wyslane.push(JSON.parse(x)), serializeAttachment: () => {}, deserializeAttachment: () => null };
    gniazda.push([ws, tagi]);
    return ws;
  };
  return { p, polacz };
}

test('uśpiony telefon: wynik czeka, kroki „teraz” nie zajmują skrzynki', async () => {
  const { p, polacz } = pokoj();
  const komputer = polacz('komputer');
  await p.webSocketMessage(komputer, JSON.stringify({ do: URZ, dane: 'wynik' }));
  for (let i = 0; i < 80; i++) await p.webSocketMessage(komputer, JSON.stringify({ do: URZ, dane: `krok ${i}`, tylko_teraz: true }));
  const telefon = polacz('telefon', `t:${URZ}`);
  p.dostarcz(telefon, URZ);
  assert.deepEqual(telefon.wyslane.map((w) => w.dane), ['wynik']);
});

test('telefon na ekranie dostaje kroki od razu', async () => {
  const { p, polacz } = pokoj();
  const telefon = polacz('telefon', `t:${URZ}`);
  await p.webSocketMessage(polacz('komputer'), JSON.stringify({ do: URZ, dane: 'krok', tylko_teraz: true }));
  assert.deepEqual(telefon.wyslane.map((w) => w.dane), ['krok']);
});
