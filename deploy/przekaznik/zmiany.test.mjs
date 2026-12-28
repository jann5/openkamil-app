// Usunięcia i edycje w Slacku przy wyłączonym komputerze: przekaźnik pamięta same numery, a komputer przerabia je po powrocie.
// Uruchom: node --test deploy/przekaznik/zmiany.test.mjs
// Bez Cloudflare i bez Slacka: Durable Objects udaje SQLite z Node. Podpis i tokeny są zmyślone.
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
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
const { SlackRejestr, slack } = await import('./slack.js');

function ctx() {
  const budzik = { na: null };
  const db = new DatabaseSync(':memory:');
  const gniazda = [];
  return {
    budzik,
    storage: {
      getAlarm: async () => budzik.na,
      setAlarm: async (t) => {
        budzik.na = t;
      },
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
    getWebSockets: (tag) => gniazda.filter(([w, t]) => w.readyState === 1 && t.includes(tag)).map(([w]) => w),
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
    close() {
      this.readyState = 3;
    },
    serializeAttachment(a) {
      this.a = a;
    },
    deserializeAttachment() {
      return this.a;
    },
  };
}

globalThis.fetch = async () => Response.json({ ok: true });

const DZIEN = 24 * 3600 * 1000;
const A = 'a'.repeat(32);
const B = 'b'.repeat(32);
const PODPIS = 'sekret-podpisu-testowy';
const ZESPOL = 'T0ATEST';
const BOT = 'UKAMIL';
const ANIA = 'UANIA';
const KANAL = 'C0OGOLNY';
const TAJNE = 'Premia Marka to 5000 zł';

function centrala() {
  const pokoje = new Map();
  const env = { SLACK_CLIENT_ID: '1.2', SLACK_CLIENT_SECRET: 'sekret-klienta', SLACK_SIGNING_SECRET: PODPIS };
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
  rej.ustaw(ZESPOL, A);
  /** Komputer łączy się ze swoim pokojem; `umie` jak w slack_centrala.py. */
  const polacz = async (n = A, umie = 'polecenia,zmiany') => {
    const ws = gniazdo();
    const Prawdziwy = globalThis.Response;
    globalThis.WebSocketPair = function () {
      return [ws, ws];
    };
    globalThis.Response = class extends Prawdziwy {
      constructor(cialo, init = {}) {
        super(cialo, init.status === 101 ? { status: 200 } : init);
        if (init.status === 101) Object.defineProperty(this, 'status', { value: 101 });
      }
    };
    try {
      const r = await env.PRZEKAZNIK.get(n).fetch(new Request(`https://centrala.test/przekaznik/${n}?rola=komputer&token=${n}&umie=${umie}`));
      assert.equal(r.status, 101);
    } finally {
      globalThis.Response = Prawdziwy;
    }
    return ws;
  };
  const wyslij = async (event, naglowki = {}, status = 200) => {
    const cialo = JSON.stringify({ type: 'event_callback', team_id: ZESPOL, authorizations: [{ team_id: ZESPOL, user_id: BOT }], event });
    const ts = String(Math.floor(Date.now() / 1000));
    const podpis = `v0=${createHmac('sha256', PODPIS).update(`v0:${ts}:${cialo}`).digest('hex')}`;
    const r = await slack(
      new Request('https://centrala.test/slack/zdarzenia', {
        method: 'POST',
        headers: { 'content-type': 'application/json', 'x-slack-request-timestamp': ts, 'x-slack-signature': podpis, ...naglowki },
        body: cialo,
      }),
      env,
    );
    assert.equal(r.status, status);
  };
  const p = (n = A) => env.PRZEKAZNIK.get(n);
  return { env, rej, polacz, wyslij, p };
}

const usuniecie = (ts, kanal = KANAL) => ({ type: 'message', subtype: 'message_deleted', channel: kanal, deleted_ts: ts, previous_message: { user: ANIA, text: TAJNE, ts } });
const edycja = (ts, tekst, stary = TAJNE, reszta = {}) => ({
  type: 'message',
  subtype: 'message_changed',
  channel: KANAL,
  message: { type: 'message', user: ANIA, text: tekst, ts, ...reszta },
  previous_message: { type: 'message', user: ANIA, text: stary, ts },
});
const zmiany = (ws) => ws.wyslane.filter((m) => m.typ === 'slack_zmiany');
const potwierdz = (p, ws) => p.webSocketMessage(ws, JSON.stringify({ typ: 'slack_zmiany', do: zmiany(ws).at(-1).do }));
/** Komputer, który już wszystko przerobił, a potem się wyłączył. */
async function wylaczony(c, n = A) {
  const ws = await c.polacz(n);
  potwierdz(c.p(n), ws);
  ws.close();
}
const wszystko = (p) => JSON.stringify(['skrzynka', 'slack_zmiany', 'ustawienia', 'slack_watki'].map((t) => p.sql(`SELECT * FROM ${t}`)));

test('wyłączony komputer: usunięcie i edycja czekają jako same numery, bez treści i osoby, aż je potwierdzi', async () => {
  const c = centrala();
  await wylaczony(c);
  await c.wyslij(usuniecie('1766000000.000001'));
  await c.wyslij(edycja('1766000000.000002', 'Premia Marka to 7000 zł'));
  const zapis = wszystko(c.p());
  assert.ok(!/Premia|zł|UANIA/.test(zapis), zapis);
  assert.deepEqual(Object.keys(c.p().sql('SELECT * FROM slack_zmiany')[0]).sort(), ['co', 'czas', 'id', 'kanal', 'ts', 'zespol']);

  const oczekiwane = [
    ['usuniete', ZESPOL, KANAL, '1766000000.000001'],
    ['zmienione', ZESPOL, KANAL, '1766000000.000002'],
  ];
  const ws = await c.polacz();
  assert.deepEqual(zmiany(ws)[0].zmiany, oczekiwane);
  assert.equal(zmiany(ws)[0].wszystkie, true);
  ws.close(); // zamknął się, zanim to przerobił: dostanie jeszcze raz
  const drugi = await c.polacz();
  assert.deepEqual(zmiany(drugi)[0].zmiany, oczekiwane);
  potwierdz(c.p(), drugi);
  drugi.close();
  assert.deepEqual(zmiany(await c.polacz())[0].zmiany, []);
});

test('znaczniki przychodzą przed prośbą z kolejki, a prośba usunięta albo poprawiona w Slacku nie czeka w starej wersji', async () => {
  const c = centrala();
  await wylaczony(c);
  const prosba = (ts, tekst) => ({ type: 'message', channel: 'D0ANIA', channel_type: 'im', user: ANIA, text: tekst, ts, event_ts: ts });
  await c.wyslij(prosba('1766000001.000001', 'wyślij ofertę'));
  await c.wyslij(prosba('1766000001.000002', 'policz styczeń'));
  await c.wyslij(usuniecie('1766000001.000001', 'D0ANIA'));
  await c.wyslij({ ...edycja('1766000001.000002', 'policz luty', 'policz styczeń'), channel: 'D0ANIA' });
  const ws = await c.polacz();
  assert.deepEqual(ws.wyslane.map((m) => m.typ), ['slack_zmiany', 'wiadomosc']);
  const e = JSON.parse(JSON.parse(ws.wyslane[1].dane).cialo).event;
  assert.equal(e.text, 'policz luty');
  assert.equal(e.type, 'message');
  assert.equal(e.subtype, undefined);
  assert.equal(e.channel_type, 'im');
});

test('wyjście z kanału i cofnięta zgoda też czekają, dłużej niż 3 dni i mimo tłoku innych zdarzeń', async (t) => {
  const c = centrala();
  await wylaczony(c);
  await c.wyslij({ type: 'channel_left', channel: KANAL, actor_id: ANIA });
  await c.wyslij({ type: 'group_left', channel: 'G0PRYWATNY', actor_id: ANIA });
  await c.wyslij({ type: 'member_left_channel', channel: 'C0INNY', user: BOT });
  await c.wyslij({ type: 'member_left_channel', channel: 'C0TRZECI', user: ANIA }); // wyszła osoba, nie Kamil
  await c.wyslij({ type: 'tokens_revoked', tokens: { oauth: [ANIA] } }); // zgoda osoby, nie bota
  await c.wyslij({ type: 'tokens_revoked', tokens: { bot: [BOT] } });
  for (let i = 0; i < 60; i += 1) await c.wyslij({ type: 'member_joined_channel', channel: KANAL, user: ANIA });
  const teraz = Date.now();
  t.mock.method(Date, 'now', () => teraz + 20 * DZIEN);
  assert.deepEqual(zmiany(await c.polacz())[0].zmiany, [
    ['wyszedl', ZESPOL, KANAL, ''],
    ['wyszedl', ZESPOL, 'G0PRYWATNY', ''],
    ['wyszedl', ZESPOL, 'C0INNY', ''],
    ['koniec', ZESPOL, '', ''],
  ]);
});

test('włączony komputer dostaje wyjście z kanału od razu, w całości i raz', async () => {
  const c = centrala();
  const ws = await c.polacz();
  for (const type of ['channel_left', 'group_left']) {
    await c.wyslij({ type, channel: KANAL, actor_id: ANIA });
    const zdarzenia = ws.wyslane.filter((m) => m.od === 'slack').map((m) => JSON.parse(JSON.parse(m.dane).cialo).event);
    assert.deepEqual(zdarzenia.filter((e) => e.type === type), [{ type, channel: KANAL, actor_id: ANIA }]);
  }
});

test('komputer, który nie wraca: po 30 dniach znaczniki i prośby znikają same', async (t) => {
  const c = centrala();
  await wylaczony(c);
  await c.wyslij({ type: 'message', channel: 'D0ANIA', channel_type: 'im', user: ANIA, text: TAJNE, ts: '1766000002.000001' });
  await c.wyslij(usuniecie('1766000002.000002'));
  const p = c.p();
  const teraz = Date.now();
  assert.ok(p.ctx.budzik.na > teraz + 29 * DZIEN && p.ctx.budzik.na < teraz + 31 * DZIEN);
  t.mock.method(Date, 'now', () => teraz + 30 * DZIEN + 60000);
  p.alarm();
  assert.equal(p.sql('SELECT COUNT(*) AS n FROM slack_zmiany')[0].n, 0);
  assert.equal(p.sql('SELECT COUNT(*) AS n FROM skrzynka')[0].n, 0);
});

test('starsza aplikacja (bez umie=zmiany) nic nowego nie dostaje i nic nowego nie czeka', async () => {
  const c = centrala();
  const ws = await c.polacz(A, 'polecenia');
  await c.wyslij(usuniecie('1766000003.000001'));
  assert.deepEqual(ws.wyslane.map((m) => m.typ), ['wiadomosc']); // samo zdarzenie, jak dotąd
  ws.close();
  await c.wyslij(usuniecie('1766000003.000002'));
  assert.equal(c.p().sql('SELECT COUNT(*) AS n FROM slack_zmiany')[0].n, 0);
  // Po aktualizacji: o wcześniejszych zmianach nikt nie wie, więc aplikacja zaczyna od pustego pliku. Raz.
  const nowa = await c.polacz();
  assert.deepEqual(zmiany(nowa)[0].zmiany, [['wszystko', '', '', '']]);
  potwierdz(c.p(), nowa);
  nowa.close();
  assert.deepEqual(zmiany(await c.polacz())[0].zmiany, []);
});

test('włączony komputer: najpierw znacznik, potem zdarzenie; po śnie dopyta sam, a własnych poprawek Kamila nikt nie odkłada', async () => {
  const c = centrala();
  const ws = await c.polacz();
  potwierdz(c.p(), ws);
  ws.wyslane.length = 0;
  await c.wyslij(edycja('1766000004.000001', 'nowe'));
  assert.deepEqual(ws.wyslane.map((m) => m.typ), ['slack_zmiany', 'wiadomosc']);
  assert.ok(ws.wyslane[0].do > 0);
  ws.wyslane.length = 0;
  await c.wyslij(edycja('1766000004.000002', 'pracuję…', 'myślę…', { user: BOT, bot_id: 'B1' }));
  assert.equal(ws.wyslane[0].do, 0);
  assert.equal(c.p().sql('SELECT COUNT(*) AS n FROM slack_zmiany')[0].n, 1);

  // Zasnął bez pożegnania: połączenie wisi, zdarzeń już nie dostaje.
  ws.serializeAttachment({ od: Date.now() - 3600 * 1000 });
  await c.wyslij(usuniecie('1766000004.000003'));
  ws.wyslane.length = 0;
  await c.p().webSocketMessage(ws, JSON.stringify({ typ: 'slack_zmiany' }));
  assert.deepEqual(zmiany(ws)[0].zmiany.map((x) => x[0]), ['zmienione', 'usuniete']);
});

test('kolega z Kamilem na własnym komputerze też słyszy o zmianach; znacznik z ponowienia Slacka nie ginie', async () => {
  const c = centrala();
  c.rej.ustawOsobe(ZESPOL, 'UMAREK', B);
  await wylaczony(c);
  await wylaczony(c, B);
  const zmianaSlacka = c.p(B).zmianaSlacka;
  c.p(B).zmianaSlacka = () => Promise.reject(new Error('chwilowo niedostępny'));
  await c.wyslij(usuniecie('1766000005.000001'), {}, 500); // Slack ponowi
  c.p(B).zmianaSlacka = zmianaSlacka;
  await c.wyslij(usuniecie('1766000005.000001'), { 'x-slack-retry-num': '1' });
  for (const n of [A, B]) assert.deepEqual(zmiany(await c.polacz(n))[0].zmiany, [['usuniete', ZESPOL, KANAL, '1766000005.000001']]);
});

test('podgląd linku to nie edycja, a tłok zmian zamienia się w jedno „zapomnij wszystko”', async () => {
  const c = centrala();
  await wylaczony(c);
  await c.wyslij(edycja('1766000006.000001', 'https://example.com', 'https://example.com', { attachments: [{ title: 'Przykład' }] }));
  const p = c.p();
  assert.equal(p.sql('SELECT COUNT(*) AS n FROM slack_zmiany')[0].n, 0);
  for (let i = 0; i < 3001; i += 1) p.zapiszZmiane({ co: 'usuniete', zespol: ZESPOL, kanal: KANAL, ts: `17660001.${i}` });
  const lista = zmiany(await c.polacz())[0].zmiany;
  assert.deepEqual(lista[0], ['wszystko', '', '', '']);
  assert.equal(lista.length, 2);
});
