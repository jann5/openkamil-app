// Kamil–Kamil w przekaźniku: kto do kogo może pisać. Uruchom: node --test deploy/przekaznik/kamile.test.mjs
// Bez Cloudflare: Durable Objects udaje tu SQLite z Node i atrapy połączeń WebSocket.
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
const { SlackRejestr } = await import('./slack.js');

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

function gniazdo() {
  return {
    readyState: 1,
    wyslane: [],
    send(x) {
      this.wyslane.push(JSON.parse(x));
    },
    serializeAttachment(a) {
      this.a = a;
    },
    deserializeAttachment() {
      return this.a;
    },
  };
}

function centrala() {
  const pokoje = new Map();
  const env = {};
  const rej = new SlackRejestr(ctx(), env);
  env.SLACK_REJESTR = { jurisdiction() { return this; }, idFromName: (n) => n, get: () => rej };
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
  /** Komputer osoby: pokój, wpis w rejestrze jak po „Dodaj do Slacka” i (gdy online) połączenie. */
  const komputer = (pokoj, zespol, osoba, online = true) => {
    rej.ustawOsobe(zespol, osoba, pokoj);
    const p = env.PRZEKAZNIK.get(pokoj);
    p.sql('INSERT OR REPLACE INTO ustawienia (k, v) VALUES (?, ?)', 'pokoj', pokoj);
    const ws = gniazdo();
    if (online) {
      p.ctx.acceptWebSocket(ws, ['komputer']);
      ws.serializeAttachment({ od: Date.now() });
    }
    const wyslij = (m) => p.webSocketMessage(ws, JSON.stringify({ dane: '', ...m }));
    return { p, ws, wyslij };
  };
  return { rej, komputer };
}

const A = 'a'.repeat(32);
const B = 'b'.repeat(32);
const C = 'c'.repeat(32);

test('Kamil pisze do Kamila osoby z tego samego zespołu, a nadawcę wpisuje przekaźnik', async () => {
  const { komputer } = centrala();
  const ania = komputer(A, 'T0TEAM1', 'UANIA');
  const marek = komputer(B, 'T0TEAM1', 'UMAREK');
  await ania.wyslij({ typ: 'kamil', zespol: 'T0TEAM1', osoba: 'UANIA', do: 'UMAREK', dane: '{"rodzaj":"pytanie"}' });
  assert.equal(marek.ws.wyslane.length, 1);
  const m = marek.ws.wyslane[0];
  assert.equal(m.od, 'kamil');
  assert.deepEqual(JSON.parse(m.dane), { od_zespol: 'T0TEAM1', od_osoba: 'UANIA', dane: '{"rodzaj":"pytanie"}' });
  assert.equal(ania.ws.wyslane.length, 0);
});

test('komputer nie podszyje się pod inną osobę i nie napisze do innego zespołu', async () => {
  const { komputer } = centrala();
  const ania = komputer(A, 'T0TEAM1', 'UANIA');
  const marek = komputer(B, 'T0TEAM1', 'UMAREK');
  const obcy = komputer(C, 'T0TEAM2', 'UOBCY');
  await ania.wyslij({ typ: 'kamil', zespol: 'T0TEAM1', osoba: 'UMAREK', do: 'UMAREK', dane: '{}' }); // nie jej osoba
  await ania.wyslij({ typ: 'kamil', zespol: 'T0TEAM2', osoba: 'UANIA', do: 'UOBCY', dane: '{}' }); // nie jej zespół
  await ania.wyslij({ typ: 'kamil', zespol: 'T0TEAM1', osoba: 'UANIA', do: 'UOBCY', dane: '{}' }); // obcy jest w T2
  await ania.wyslij({ typ: 'kamil', zespol: 'T0TEAM1', osoba: 'UANIA', do: '*', dane: '{}' });
  assert.equal(marek.ws.wyslane.length, 1); // tylko pytanie do wszystkich z jej zespołu
  assert.equal(obcy.ws.wyslane.length, 0);
});

test('katalog: imiona, opisy pul i kto jest online, bez siebie i bez innych zespołów', async () => {
  const { komputer } = centrala();
  const ania = komputer(A, 'T0TEAM1', 'UANIA');
  const marek = komputer(B, 'T0TEAM1', 'UMAREK');
  komputer(C, 'T0TEAM1', 'UOLA', false);
  komputer('d'.repeat(32), 'T0TEAM2', 'UOBCY');
  await marek.wyslij({ typ: 'pula', zespol: 'T0TEAM1', osoba: 'UMAREK', nazwa: 'Marek Nowak', opis: 'Oferty i umowy' });
  await ania.wyslij({ typ: 'katalog', id: 'k1', zespol: 'T0TEAM1', osoba: 'UANIA' });
  assert.deepEqual(ania.ws.wyslane, [
    {
      typ: 'katalog',
      id: 'k1',
      osoby: [
        { osoba: 'UMAREK', nazwa: 'Marek Nowak', opis: 'Oferty i umowy', online: true },
        { osoba: 'UOLA', nazwa: '', opis: '', online: false },
      ],
    },
  ]);
});

test('prośba do śpiącego komputera czeka w skrzynce, pytanie do wszystkich nie', async () => {
  const { komputer } = centrala();
  const ania = komputer(A, 'T0TEAM1', 'UANIA');
  const ola = komputer(B, 'T0TEAM1', 'UOLA', false);
  await ania.wyslij({ typ: 'kamil', zespol: 'T0TEAM1', osoba: 'UANIA', do: '*', dane: '{"rodzaj":"pytanie"}' });
  await ania.wyslij({ typ: 'kamil', zespol: 'T0TEAM1', osoba: 'UANIA', do: 'UOLA', dane: '{"rodzaj":"prosba"}' });
  const skrzynka = ola.p.sql("SELECT od, dane FROM skrzynka WHERE do_kogo = 'komputer'");
  assert.equal(skrzynka.length, 1);
  assert.equal(skrzynka[0].od, 'kamil');
  assert.equal(JSON.parse(JSON.parse(skrzynka[0].dane).dane).rodzaj, 'prosba');
});
