// Komputer wyłączony: przekaźnik odpisuje raz w wątku Slacka „Kamil jest teraz wyłączony…”, a wiadomość czeka w kolejce.
// Uruchom: node --test deploy/przekaznik/wylaczony.test.mjs
// Bez Cloudflare i bez Slacka: Durable Objects udaje SQLite z Node, a sieć to atrapa `fetch`. Token bota jest zmyślony.
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { readFileSync, readdirSync } from 'node:fs';
import { register } from 'node:module';
import { DatabaseSync } from 'node:sqlite';
import { beforeEach, test } from 'node:test';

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

const P = await import('./przekaznik.js');
const { Przekaznik, WYLACZONY, WYLACZONY_KOLEGA, WYLACZONY_SERWER, WYLACZONY_SLACK, ZA_DUZA } = P;
const { jezykProgramu, jezykTekstu, wJezyku } = await import('./odpowiedzi.js');
const { BEZ_KOMPUTERA, BEZ_PODGLADOW, KOMENDA_SERWER, KOMENDA_WYLACZONY, MENU_SERWER, MENU_WYLACZONY, POLECENIE_NIEZNANE, POLECENIE_NIEZNANE_SERWER, SlackRejestr, doSlacka: doSlackaApi, prosbaZeSlacka, slack } = await import('./slack.js');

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

// --- atrapa Slacka ------------------------------------------------------------------------------------------------------
const TOKEN = 'xoxb-1-zmyslony-token-testowy';
const PODPIS = 'sekret-podpisu-testowy';
let doSlacka = [];
let klikajacemu = [];
let odpowiedzSlacka = { ok: true };
const POLSKA = { tz: 'Europe/Warsaw', locale: 'pl-PL' };
let profil = POLSKA;
let pytaniaOProfil = [];
globalThis.fetch = async (adres, opcje = {}) => {
  const a = String(adres);
  if (a === 'https://slack.com/api/chat.postMessage') {
    doSlacka.push({ autoryzacja: opcje.headers.authorization, ...JSON.parse(opcje.body) });
    return Response.json(odpowiedzSlacka);
  }
  if (a.startsWith('https://slack.com/api/users.info?')) {
    pytaniaOProfil.push({ autoryzacja: opcje.headers.authorization, ...Object.fromEntries(new URL(a).searchParams) });
    return Response.json(profil ? { ok: true, user: profil } : { ok: false, error: 'missing_scope' });
  }
  if (a.startsWith('https://hooks.slack.com/')) {
    klikajacemu.push(JSON.parse(opcje.body));
    return new Response('ok');
  }
  throw new Error(`nieoczekiwany adres ${a}`);
};

beforeEach(() => {
  doSlacka = [];
  klikajacemu = [];
  odpowiedzSlacka = { ok: true };
  profil = POLSKA;
  pytaniaOProfil = [];
});

const A = 'a'.repeat(32);
const ZESPOL = 'T0ZESPOL';
const BOT = 'UKAMIL';
const ANIA = 'UANIA';
const MAREK = 'UMAREK';

function centrala() {
  const env = { SLACK_CLIENT_ID: '1.2', SLACK_CLIENT_SECRET: 'sekret-klienta', SLACK_SIGNING_SECRET: PODPIS };
  const pokoje = new Map();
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
  const p = env.PRZEKAZNIK.get(A);
  // Komputer połączył się i dał pokojowi token bota; potem zasnął (ostatni znak życia 10 minut temu).
  const ws = gniazdo();
  p.ctx.acceptWebSocket(ws, ['komputer']);
  p.webSocketMessage(ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, dane: TOKEN }));
  p.sql("INSERT INTO ustawienia (k, v) VALUES ('polecenia', '1')"); // połączenie z umie=polecenia, jak dzisiejsza aplikacja
  const usnij = (minut = 10) => ws.serializeAttachment({ od: Date.now() - minut * 60 * 1000 });
  const obudz = () => ws.serializeAttachment({ od: Date.now() });
  usnij();
  /** Zdarzenie ze Slacka z poprawnym podpisem, jak na /slack/zdarzenia. */
  const zeSlacka = (zdarzenie) =>
    wyslij(JSON.stringify({ type: 'event_callback', team_id: ZESPOL, authorizations: [{ team_id: ZESPOL, user_id: BOT }], ...zdarzenie }), 'application/json');
  /** Kliknięcie (menu wiadomości, przycisk): Slack wysyła je jako formularz. */
  const klik = (dane) =>
    wyslij(new URLSearchParams({ payload: JSON.stringify({ team: { id: ZESPOL }, user: { id: ANIA }, ...dane }) }).toString(), 'application/x-www-form-urlencoded');
  /** `/kamil …`: zwykły formularz, bez `payload`. */
  const komenda = (pola) =>
    wyslij(
      new URLSearchParams({ command: '/kamil', text: '', team_id: ZESPOL, user_id: ANIA, channel_id: 'C1', trigger_id: '1.2', ...pola }).toString(),
      'application/x-www-form-urlencoded',
    );
  const wyslij = async (cialo, typ) => {
    const ts = String(Math.floor(Date.now() / 1000));
    const podpis = `v0=${createHmac('sha256', PODPIS).update(`v0:${ts}:${cialo}`).digest('hex')}`;
    const r = await slack(
      new Request('https://centrala.test/slack/zdarzenia', {
        method: 'POST',
        headers: { 'content-type': typ, 'x-slack-request-timestamp': ts, 'x-slack-signature': podpis },
        body: cialo,
      }),
      env,
    );
    assert.equal(r.status, 200);
  };
  const wKolejce = () => p.sql("SELECT COUNT(*) AS n FROM skrzynka WHERE do_kogo = 'komputer' AND od = 'slack'")[0].n;
  return { env, p, ws, usnij, obudz, zeSlacka, klik, komenda, wKolejce };
}

let nr = 0;
function wiadomosc(tekst, { osoba = ANIA, kanal = 'D0ANIA', typ = 'im', watek = null, ...reszta } = {}) {
  nr += 1;
  const ts = `1766000000.${String(nr).padStart(6, '0')}`;
  return { event: { type: 'message', channel: kanal, channel_type: typ, user: osoba, text: tekst, ts, ...(watek ? { thread_ts: watek } : {}), ...reszta } };
}

// --- testy --------------------------------------------------------------------------------------------------------------
test('skrót wiadomości: tylko nowe wiadomości osób, bez treści', () => {
  const z = { type: 'event_callback', team_id: ZESPOL, authorizations: [{ user_id: BOT }] };
  const p = prosbaZeSlacka({ ...z, ...wiadomosc(`<@${BOT}> policz faktury <@${MAREK}|marek>`, { kanal: 'C0OGOLNY', typ: 'channel' }) });
  assert.deepEqual(Object.keys(p).sort(), ['bot', 'jezyk', 'kanal', 'osoba', 'prywatna', 'w_watku', 'watek', 'wzmianki', 'zespol']);
  assert.deepEqual(p.wzmianki, [BOT, MAREK]);
  assert.equal(p.prywatna, false);
  assert.equal(p.w_watku, false);
  const wWatku = prosbaZeSlacka({ ...z, ...wiadomosc('dalej', { watek: '1766000000.000001' }) });
  assert.equal(wWatku.watek, '1766000000.000001');
  assert.equal(wWatku.w_watku, true);
  // Pomijane: wiadomość Kamila, innego bota, edycja, app_mention (ta sama wzmianka przychodzi jako message).
  assert.equal(prosbaZeSlacka({ ...z, ...wiadomosc('x', { osoba: BOT }) }), null);
  assert.equal(prosbaZeSlacka({ ...z, ...wiadomosc('x', { bot_id: 'B1' }) }), null);
  assert.equal(prosbaZeSlacka({ ...z, ...wiadomosc('x', { subtype: 'message_changed' }) }), null);
  assert.equal(prosbaZeSlacka({ ...z, event: { ...wiadomosc(`<@${BOT}>`).event, type: 'app_mention' } }), null);
  assert.equal(prosbaZeSlacka({ type: 'block_actions' }), null);
});

test('wyłączony komputer: wiadomość prywatna czeka w kolejce, a osoba raz słyszy, że Kamil jest wyłączony', async () => {
  const c = centrala();
  const pierwsza = wiadomosc('policz faktury');
  await c.zeSlacka(pierwsza);
  assert.equal(c.wKolejce(), 1);
  assert.deepEqual(doSlacka, [
    { autoryzacja: `Bearer ${TOKEN}`, channel: 'D0ANIA', thread_ts: pierwsza.event.ts, text: WYLACZONY_SLACK, ...BEZ_PODGLADOW },
  ]);
  // Kolejne wiadomości w tej samej rozmowie prywatnej: tylko kolejka.
  await c.zeSlacka(wiadomosc('i jeszcze jedno'));
  await c.zeSlacka(wiadomosc('halo?', { watek: pierwsza.event.ts }));
  assert.equal(c.wKolejce(), 3);
  assert.equal(doSlacka.length, 1);
});

test('kanał: odpisuje tylko na @wzmiankę, raz na wątek; zwykłe rozmowy na kanale i boty bez odpowiedzi', async () => {
  const c = centrala();
  const kanal = { kanal: 'C0OGOLNY', typ: 'channel' };
  await c.zeSlacka(wiadomosc('rozmowa bez Kamila', kanal));
  await c.zeSlacka(wiadomosc(`<@${BOT}> to od bota`, { ...kanal, osoba: 'UBOTA', bot_id: 'B1' }));
  assert.equal(doSlacka.length, 0);

  const prosba = wiadomosc(`<@${BOT}> zrób zestawienie`, kanal);
  await c.zeSlacka(prosba);
  assert.equal(doSlacka.length, 1);
  assert.equal(doSlacka[0].channel, 'C0OGOLNY');
  assert.equal(doSlacka[0].thread_ts, prosba.event.ts); // w wątku tej prośby, nie na kanale
  assert.equal(doSlacka[0].text, WYLACZONY_SLACK);

  // Ta sama osoba pisze dalej w wątku (bez wzmianki) i ktoś inny ją oznacza: nic więcej w tym wątku.
  await c.zeSlacka(wiadomosc('a jeszcze marzec', { ...kanal, watek: prosba.event.ts }));
  await c.zeSlacka(wiadomosc(`<@${BOT}> też prośba`, { ...kanal, osoba: MAREK, watek: prosba.event.ts }));
  assert.equal(doSlacka.length, 1);
  // Nowy wątek: znowu raz.
  await c.zeSlacka(wiadomosc(`<@${BOT}> inna sprawa`, kanal));
  assert.equal(doSlacka.length, 2);
  // Czekają tylko prośby do Kamila: pierwsza, dalsze zdanie zleceniodawcy w wątku, druga @wzmianka i nowy wątek.
  // Rozmowa bez Kamila i wiadomości botów nie zajmują kolejki.
  assert.equal(c.wKolejce(), 4);
});

test('wątek zaczęty przy włączonym komputerze: osoba, która zleciła, dostaje informację bez wzmianki, inni nie', async () => {
  const c = centrala();
  const kanal = { kanal: 'C0OGOLNY', typ: 'channel' };
  c.obudz();
  const prosba = wiadomosc(`<@${BOT}> przygotuj ofertę`, kanal);
  await c.zeSlacka(prosba);
  assert.equal(c.ws.wyslane.length, 1); // komputer włączony: od razu do niego, bez kolejki i bez informacji
  assert.equal(c.wKolejce(), 0);
  c.usnij();
  await c.zeSlacka(wiadomosc('dopisz rabat', { ...kanal, osoba: MAREK, watek: prosba.event.ts }));
  assert.equal(doSlacka.length, 0);
  await c.zeSlacka(wiadomosc('i termin', { ...kanal, watek: prosba.event.ts }));
  assert.equal(doSlacka.length, 1);
  assert.equal(doSlacka[0].thread_ts, prosba.event.ts);
});

test('po powrocie komputer dostaje kolejkę z chwilą wyłączenia, a przy następnym wyłączeniu wątek znowu dostaje informację', async () => {
  const c = centrala();
  const pierwsza = wiadomosc('policz faktury');
  await c.zeSlacka(pierwsza);
  const widziany = c.ws.a.od;

  // Komputer łączy się na nowo (prawdziwe fetch przekaźnika; Response 101 udajemy, bo Node go nie tworzy).
  const para = [gniazdo(), gniazdo()];
  globalThis.WebSocketPair = class {
    constructor() {
      Object.assign(this, para);
    }
  };
  const Prawdziwy = globalThis.Response;
  globalThis.Response = class {
    constructor(_, init = {}) {
      this.status = init.status;
    }
  };
  let r;
  try {
    r = await c.p.fetch(new Request(`https://centrala.test/przekaznik/${A}?rola=komputer&token=${'k'.repeat(32)}`));
  } finally {
    globalThis.Response = Prawdziwy;
  }
  assert.equal(r.status, 101);
  const nowy = para[1];
  assert.equal(c.ws.readyState, 3); // stare połączenie zamknięte
  assert.equal(nowy.wyslane.length, 1);
  assert.equal(nowy.wyslane[0].od, 'slack');
  assert.equal(nowy.wyslane[0].wylaczony_od, widziany);
  assert.equal(JSON.parse(nowy.wyslane[0].dane).typ, 'zdarzenie');
  assert.equal(c.wKolejce(), 0);

  // Komputer znowu zasypia: ta sama rozmowa prywatna dostaje informację jeszcze raz (raz na każde wyłączenie).
  nowy.serializeAttachment({ od: Date.now() - 10 * 60 * 1000 });
  await c.zeSlacka(wiadomosc('jesteś?'));
  assert.equal(doSlacka.length, 2);
});

test('token bota: tylko od komputera, tylko token bota; „Odłącz”, błąd tokenu i usunięcie Kamila go kasują', async () => {
  const c = centrala();
  const zapisany = () => c.p.sql("SELECT v FROM ustawienia WHERE k = 'slack_token'").length;
  assert.equal(zapisany(), 1);
  // Token nie wraca do komputera, telefonu ani w stanie pokoju.
  assert.ok(!JSON.stringify(c.ws.wyslane).includes('xoxb'));
  assert.ok(!JSON.stringify(c.p.stan()).includes('xoxb'));

  // Token użytkownika (xoxp) albo zły workspace: odrzucone.
  await c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, dane: 'xoxp-1-uzytkownika-zmyslony' }));
  await c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', zespol: 'zly', dane: TOKEN }));
  assert.equal(c.p.tokenSlacka().token, TOKEN);
  // Telefon nie może podać tokenu.
  const telefon = gniazdo();
  c.p.ctx.acceptWebSocket(telefon, ['telefon', 't:0123456789abcdef']);
  await c.p.webSocketMessage(telefon, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, dane: '' }));
  assert.equal(zapisany(), 1);

  // „Odłącz” na komputerze.
  await c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', dane: '' }));
  assert.equal(zapisany(), 0);
  c.usnij();
  await c.zeSlacka(wiadomosc('policz faktury'));
  assert.equal(doSlacka.length, 0); // bez tokenu tylko kolejka
  assert.equal(c.wKolejce(), 1);

  // Slack odrzuca token: przekaźnik go zapomina.
  await c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, dane: TOKEN }));
  c.usnij();
  odpowiedzSlacka = { ok: false, error: 'token_revoked' };
  await c.zeSlacka(wiadomosc('policz', { kanal: 'D0INNA' }));
  assert.equal(doSlacka.length, 1);
  assert.equal(zapisany(), 0);

  // Kamil usunięty z workspace'u.
  await c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, dane: TOKEN }));
  await c.zeSlacka({ event: { type: 'app_uninstalled' } });
  assert.equal(zapisany(), 0);
});

test('cofnięty token bota (tokens_revoked) znika z przekaźnika', async () => {
  const c = centrala();
  const zapisany = () => c.p.sql("SELECT v FROM ustawienia WHERE k = 'slack_token'").length;
  await c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, dane: TOKEN }));
  assert.equal(zapisany(), 1);
  await c.zeSlacka({ event: { type: 'tokens_revoked', tokens: { oauth: ['U0OSOBA1'] } } });
  assert.equal(zapisany(), 1); // cofnięty tylko token osoby: token bota zostaje
  await c.zeSlacka({ event: { type: 'tokens_revoked', tokens: { bot: [BOT] } } });
  assert.equal(zapisany(), 0);
});

test('błąd sieci przy informacji nie gubi wiadomości', async () => {
  const c = centrala();
  const fetch = globalThis.fetch;
  globalThis.fetch = async () => {
    throw new Error('brak sieci');
  };
  try {
    await c.zeSlacka(wiadomosc('policz faktury'));
  } finally {
    globalThis.fetch = fetch;
  }
  assert.equal(c.wKolejce(), 1);
});

/** Komputer łączy się z pokojem (prawdziwe fetch przekaźnika; Response 101 udajemy, bo Node go nie tworzy). */
async function polaczKomputer(c, zapytanie = '') {
  const para = [gniazdo(), gniazdo()];
  globalThis.WebSocketPair = class {
    constructor() {
      Object.assign(this, para);
    }
  };
  const Prawdziwy = globalThis.Response;
  globalThis.Response = class {
    constructor(_, init = {}) {
      this.status = init.status;
    }
  };
  try {
    const r = await c.p.fetch(new Request(`https://centrala.test/przekaznik/${A}?rola=komputer&token=${'k'.repeat(32)}${zapytanie}`));
    assert.equal(r.status, 101);
  } finally {
    globalThis.Response = Prawdziwy;
  }
  return para[1];
}

test('bez planów serwera: żadne zdanie o wyłączonym komputerze nie ma linku ani słowa o serwerze', async () => {
  const zdania = Object.entries(P).filter(([nazwa, t]) => /WYLACZONY/.test(nazwa) && typeof t === 'string');
  assert.ok(zdania.length >= 10);
  for (const [nazwa, t] of zdania) assert.doesNotMatch(t, /https?:|cennik|plan|serwer|server/i, nazwa);
  for (const t of [WYLACZONY_SLACK, WYLACZONY_KOLEGA]) assert.match(t, /Wiadomość czeka/);
  const c = centrala();
  const naSerwerze = await polaczKomputer(c, '&serwer=1');
  naSerwerze.serializeAttachment({ od: Date.now() - 10 * 60 * 1000 }); // serwer padł
  await c.zeSlacka(wiadomosc('policz faktury'));
  assert.deepEqual(doSlacka.map((d) => d.text), [WYLACZONY_SERWER]);

  // Ten sam pokój znowu z aplikacji na komputerze (bez serwer=1): rada znowu jest o komputerze.
  const komputer = await polaczKomputer(c);
  komputer.serializeAttachment({ od: Date.now() - 10 * 60 * 1000 });
  await c.zeSlacka(wiadomosc('jesteś?'));
  assert.deepEqual(doSlacka.map((d) => d.text), [WYLACZONY_SERWER, WYLACZONY_SLACK]);
});

test('Kamil na serwerze: `/kamil`, menu i skrót nie mówią o wyłączonym ani starym komputerze, a po powrocie na komputer mówią', async () => {
  const c = centrala();
  const odpowiedzi = async () => {
    [klikajacemu, doSlacka].forEach((t) => t.splice(0));
    await c.klik({ type: 'message_action', callback_id: 'oddaj_kamilowi', response_url: 'https://hooks.slack.com/app/T0/1/x' });
    await c.komenda({ text: 'policz faktury', response_url: 'https://hooks.slack.com/commands/T0/1/x' });
    await c.klik({ type: 'shortcut', callback_id: 'zlec_kamilowi', trigger_id: '1.2' });
    return [...klikajacemu, ...doSlacka].map((o) => o.text);
  };
  const padl = (ws) => ws.serializeAttachment({ od: Date.now() - 10 * 60 * 1000 });

  const serwer = await polaczKomputer(c, '&serwer=1');
  assert.deepEqual(await odpowiedzi(), Array(3).fill(POLECENIE_NIEZNANE_SERWER)); // działa, ale jest starszy
  padl(serwer);
  assert.deepEqual(await odpowiedzi(), [MENU_SERWER, KOMENDA_SERWER, KOMENDA_SERWER]);
  for (const t of [WYLACZONY_SERWER, MENU_SERWER, KOMENDA_SERWER, POLECENIE_NIEZNANE_SERWER]) {
    assert.doesNotMatch(t, /komputer|wyłącz|computer|asleep|openkamil\.com/i);
  }
  for (const t of [WYLACZONY_SERWER, MENU_SERWER, KOMENDA_SERWER]) assert.match(t, /chwilowo nie odpowiada.*gdy wróci.*Daj znać osobie, która dodała Kamila/);

  const komputer = await polaczKomputer(c);
  assert.deepEqual(await odpowiedzi(), Array(3).fill(POLECENIE_NIEZNANE));
  padl(komputer);
  assert.deepEqual(await odpowiedzi(), [MENU_WYLACZONY, KOMENDA_WYLACZONY, KOMENDA_WYLACZONY]);
  assert.equal(c.wKolejce(), 0);
});

test('starsza aplikacja (bez umie=polecenia): na `/kamil`, menu i skrót odpowiada przekaźnik, komputer ich nie dostaje', async () => {
  const c = centrala();
  const dalej = (ws) => ws.wyslane.filter((w) => w.typ === 'wiadomosc' && w.od === 'slack').length;
  const wszystkie = async () => {
    await c.komenda({ text: 'policz faktury', response_url: 'https://hooks.slack.com/commands/T0/1/x' });
    await c.klik({ type: 'message_action', callback_id: 'oddaj_kamilowi', response_url: 'https://hooks.slack.com/app/T0/1/x' });
    await c.klik({ type: 'shortcut', callback_id: 'zlec_kamilowi', trigger_id: '1.2' });
  };
  const stara = await polaczKomputer(c);
  await wszystkie();
  assert.deepEqual(klikajacemu.map((k) => k.text), [POLECENIE_NIEZNANE, POLECENIE_NIEZNANE]);
  assert.deepEqual(doSlacka.map((d) => [d.channel, d.text]), [[ANIA, POLECENIE_NIEZNANE]]);
  assert.equal(dalej(stara), 0);
  assert.equal(c.wKolejce(), 0);

  // Przyciski na kartach i zwykłe wiadomości idą do niej jak zawsze.
  await c.klik({ type: 'block_actions', actions: [{ action_id: 'kamil_zatwierdz', value: '1' }] });
  await c.zeSlacka(wiadomosc('policz faktury'));
  assert.equal(dalej(stara), 2);

  // Wyłączona dalej mówi, że jest wyłączona, a po aktualizacji polecenia trafiają do komputera.
  stara.serializeAttachment({ od: Date.now() - 10 * 60 * 1000 });
  await c.komenda({ response_url: 'https://hooks.slack.com/commands/T0/1/x' });
  assert.equal(klikajacemu.at(-1).text, KOMENDA_WYLACZONY);
  const nowa = await polaczKomputer(c, '&umie=polecenia');
  await wszystkie();
  assert.equal(dalej(nowa), 3);
  assert.equal(klikajacemu.length, 3);

  // Powrót do starszej wersji: przekaźnik znowu odpowiada sam.
  const cofnieta = await polaczKomputer(c);
  await wszystkie();
  assert.equal(dalej(cofnieta), 0);
  assert.equal(klikajacemu.length, 5);
});

// --- kolejka próśb, za duże wiadomości, zespół bez komputera ------------------------------------------------------------
const zdarzenieTechniczne = (n) => ({ event: { type: 'channel_created', channel: { id: `C${n}` } } });

test('prośby do Kamila czekają osobno: limit na wątek, a zdarzenia techniczne ich nie wypychają', async () => {
  const c = centrala();
  const kanal = { kanal: 'C0OGOLNY', typ: 'channel' };
  const watek1 = wiadomosc(`<@${BOT}> pierwszy wątek`, kanal);
  await c.zeSlacka(watek1);
  for (let i = 0; i < 24; i++) await c.zeSlacka(wiadomosc(`dalej ${i}`, { ...kanal, watek: watek1.event.ts }));
  const watek2 = wiadomosc(`<@${BOT}> drugi wątek`, kanal);
  await c.zeSlacka(watek2);
  for (let i = 0; i < 80; i++) await c.zeSlacka(zdarzenieTechniczne(i));
  const w = (jak) => c.p.sql(`SELECT COUNT(*) AS n FROM skrzynka WHERE prosba = ${jak}`)[0].n;
  assert.equal(w(1), 21); // 20 z pierwszego wątku (najnowsze) + 1 z drugiego, nic nie wypchnięte przez 80 zdarzeń
  assert.equal(w(0), 50); // reszta nadal ma stary limit
  assert.equal(c.p.sql("SELECT COUNT(*) AS n FROM skrzynka WHERE watek = ?", `slack:C0OGOLNY:${watek2.event.ts}`)[0].n, 1);
});

test('prośba przeżywa 3 dni (zdarzenia techniczne nie), a komputer dostaje ją z `z_kolejki` i chwilą wyłączenia', async () => {
  const c = centrala();
  await c.zeSlacka(wiadomosc('napisałam w piątek'));
  await c.zeSlacka(zdarzenieTechniczne(1));
  const piec = Date.now() - 5 * 24 * 3600 * 1000;
  c.p.sql('UPDATE skrzynka SET czas = ?', piec);
  c.p.czyscSkrzynke();
  assert.deepEqual(c.p.sql('SELECT prosba FROM skrzynka').map((w) => w.prosba), [1]);
  const nowy = gniazdo();
  c.p.dostarcz(nowy, 'komputer', piec);
  assert.equal(nowy.wyslane.length, 1);
  assert.equal(nowy.wyslane[0].z_kolejki, true);
  assert.equal(nowy.wyslane[0].wylaczony_od, piec);
  // Po 30 dniach przepada i prośba.
  await c.zeSlacka(wiadomosc('bardzo stara'));
  c.p.sql('UPDATE skrzynka SET czas = ?', Date.now() - 31 * 24 * 3600 * 1000);
  c.p.czyscSkrzynke();
  assert.equal(c.wKolejce(), 0);
});

test('za duża wiadomość od komputera i telefonu: odrzucona z powodem, połączenie zostaje', async () => {
  const c = centrala();
  const wielka = JSON.stringify({ typ: 'kamil', dane: 'x'.repeat(300 * 1024) });
  await c.p.webSocketMessage(c.ws, wielka);
  assert.equal(c.ws.readyState, 1); // nie zamknięte
  const o = c.ws.wyslane.at(-1);
  assert.equal(o.typ, 'odrzucone');
  assert.equal(o.powod, 'za_duza');
  assert.ok(o.max >= 256 * 1024);
  await c.p.webSocketMessage(c.ws, new ArrayBuffer(8));
  assert.equal(c.ws.wyslane.at(-1).powod, 'nie_tekst');
  await c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'stan' }));
  assert.equal(c.ws.wyslane.at(-1).typ, 'stan'); // kolejne wiadomości działają
});

test('za duże zdarzenie do Kamila: osoba w wątku dostaje wyjaśnienie, nic nie ginie po cichu', async () => {
  const c = centrala();
  const p = wiadomosc('ogromna wiadomość');
  p.event.text = '\n'.repeat(90 * 1024); // ok. 180 KB w zdarzeniu (limit Workera 200 KB), ale po opakowaniu dla komputera ponad 256 KB
  await c.zeSlacka(p);
  assert.equal(c.wKolejce(), 0);
  assert.equal(doSlacka.at(-1)?.text, ZA_DUZA);
  assert.equal(doSlacka.at(-1)?.thread_ts, p.event.ts);
});

test('zespół bez komputera: kliknięcie w przycisk dostaje odpowiedź z drogą naprzód, a Slack dostaje 200', async () => {
  const c = centrala();
  const odpowiedzi = [];
  const poprzedni = globalThis.fetch;
  globalThis.fetch = async (adres, opcje = {}) => {
    if (String(adres).startsWith('https://hooks.slack.com/')) {
      odpowiedzi.push({ adres: String(adres), ...JSON.parse(opcje.body) });
      return Response.json({});
    }
    return poprzedni(adres, opcje);
  };
  try {
    const wyslij = async (obj) => {
      const cialo = new URLSearchParams({ payload: JSON.stringify(obj) }).toString();
      const ts = String(Math.floor(Date.now() / 1000));
      const podpis = `v0=${createHmac('sha256', PODPIS).update(`v0:${ts}:${cialo}`).digest('hex')}`;
      return slack(
        new Request('https://centrala.test/slack/zdarzenia', {
          method: 'POST',
          headers: { 'content-type': 'application/x-www-form-urlencoded', 'x-slack-request-timestamp': ts, 'x-slack-signature': podpis },
          body: cialo,
        }),
        c.env,
      );
    };
    const r = await wyslij({ type: 'block_actions', team: { id: 'T0NIKOGO' }, user: { id: ANIA }, response_url: 'https://hooks.slack.com/actions/T0NIKOGO/1/abc' });
    assert.equal(r.status, 200);
    assert.equal(odpowiedzi.length, 1);
    assert.equal(odpowiedzi[0].response_type, 'ephemeral');
    assert.equal(odpowiedzi[0].text, BEZ_KOMPUTERA);
    // Obcy adres odpowiedzi nie dostaje nic (podpis sprawdzony, ale adres musi być Slacka).
    await wyslij({ type: 'block_actions', team: { id: 'T0NIKOGO' }, user: { id: ANIA }, response_url: 'https://obcy.example/x' });
    assert.equal(odpowiedzi.length, 1);
  } finally {
    globalThis.fetch = poprzedni;
  }
});

test('kolega właściciela wyłączonego komputera słyszy, że wiadomość czeka i kogo poprosić; właściciel dostaje rady do swojej aplikacji', async () => {
  const c = centrala();
  c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, osoba: ANIA, dane: TOKEN }));
  c.usnij();
  await c.zeSlacka(wiadomosc('policz faktury', { osoba: MAREK, kanal: 'D0MAREK' }));
  await c.zeSlacka(wiadomosc('a moje?'));
  assert.deepEqual(doSlacka.map((d) => d.text), [WYLACZONY_KOLEGA, WYLACZONY_SLACK]);
  assert.match(WYLACZONY_KOLEGA, /Wiadomość czeka.*Poproś o włączenie komputera/);
});

test('„Oddaj Kamilowi” z menu przy wyłączonym komputerze: od razu odpowiedź tylko dla klikającego, nic nie czeka w kolejce', async () => {
  const c = centrala();
  const menu = { type: 'message_action', callback_id: 'oddaj_kamilowi', trigger_id: '1.2', channel: { id: 'C1' }, message: { ts: '1.1' } };
  await c.klik({ ...menu, response_url: 'https://hooks.slack.com/app/T0/1/x' });
  assert.deepEqual(klikajacemu, [{ response_type: 'ephemeral', replace_original: false, text: MENU_WYLACZONY, ...BEZ_PODGLADOW }]);
  assert.equal(c.wKolejce(), 0);
  await c.klik({ ...menu, response_url: 'https://hooks.slack.com.zly.example/x' }); // obcy adres: atrapa rzuciłaby błąd
  assert.equal(klikajacemu.length, 1);

  c.obudz();
  await c.klik({ ...menu, response_url: 'https://hooks.slack.com/app/T0/1/y' });
  assert.equal(klikajacemu.length, 1);
  assert.equal(c.ws.wyslane.filter((w) => w.typ === 'wiadomosc' && w.od === 'slack').length, 1);
});

test('`/kamil` trafia do komputera, a przy wyłączonym osoba od razu to wie i nic nie czeka w kolejce', async () => {
  const c = centrala();
  const adres = 'https://hooks.slack.com/commands/T0/1/x';
  await c.komenda({ text: 'policz faktury', response_url: adres });
  assert.deepEqual(klikajacemu, [{ response_type: 'ephemeral', replace_original: false, text: KOMENDA_WYLACZONY, ...BEZ_PODGLADOW }]);
  await c.komenda({ response_url: 'https://hooks.slack.com.zly.example/x' }); // obcy adres: atrapa rzuciłaby błąd
  assert.equal(klikajacemu.length, 1);
  assert.equal(c.wKolejce(), 0);

  c.obudz();
  await c.komenda({ text: 'policz faktury', response_url: adres });
  assert.equal(klikajacemu.length, 1);
  const [w] = c.ws.wyslane.filter((x) => x.typ === 'wiadomosc' && x.od === 'slack').map((x) => JSON.parse(x.dane));
  assert.equal(new URLSearchParams(w.cialo).get('text'), 'policz faktury'); // komputer dostaje komendę bez zmian
  assert.ok(w.typ_tresci.includes('form-urlencoded'));
});

test('`/kamil` w zespole bez komputera i formularz, który nie jest komendą', async () => {
  const c = centrala();
  await c.komenda({ team_id: 'T0OBCY', response_url: 'https://hooks.slack.com/commands/T0/1/x' });
  assert.equal(klikajacemu[0].text, BEZ_KOMPUTERA);
  c.obudz();
  await c.komenda({ command: '' });
  assert.equal(c.ws.wyslane.filter((w) => w.typ === 'wiadomosc').length, 0);
});

test('skrót „Zleć Kamilowi” przy wyłączonym komputerze: wiadomość prywatna od bota, nic nie czeka', async () => {
  const c = centrala();
  const skrot = { type: 'shortcut', callback_id: 'zlec_kamilowi', trigger_id: '1.2' };
  await c.klik(skrot);
  assert.deepEqual(doSlacka, [{ autoryzacja: `Bearer ${TOKEN}`, channel: ANIA, text: KOMENDA_WYLACZONY, ...BEZ_PODGLADOW }]);
  await c.klik({ ...skrot, user: { id: 'zly' } });
  assert.equal(doSlacka.length, 1);
  assert.equal(c.wKolejce(), 0);
  c.obudz();
  await c.klik(skrot);
  assert.equal(doSlacka.length, 1);
  assert.equal(c.ws.wyslane.filter((w) => w.typ === 'wiadomosc' && w.od === 'slack').length, 1);
});

test('żadna wiadomość przekaźnika w Slacku nie ma podglądu strony z linku', async () => {
  const c = centrala();
  await c.zeSlacka(wiadomosc('policz faktury')); // komputer wyłączony
  const wielka = wiadomosc('x', { kanal: 'D0WIELKA' });
  wielka.event.text = '\n'.repeat(90 * 1024);
  await c.zeSlacka(wielka); // za duża
  await c.klik({ type: 'shortcut', callback_id: 'zlec_kamilowi', trigger_id: '1.2' }); // wiadomość prywatna od bota
  await c.komenda({ response_url: 'https://hooks.slack.com/commands/T0/1/x' }); // odpowiedź tylko dla klikającego
  await c.klik({ team: { id: 'T0NIKT' }, type: 'block_actions', response_url: 'https://hooks.slack.com/actions/T0/1/x' }); // zespół bez komputera
  assert.deepEqual(doSlacka.map((d) => d.text), [WYLACZONY_SLACK, ZA_DUZA, KOMENDA_WYLACZONY]);
  assert.deepEqual(klikajacemu.map((d) => d.text), [KOMENDA_WYLACZONY, BEZ_KOMPUTERA]);
  for (const d of [...doSlacka, ...klikajacemu]) assert.deepEqual([d.unfurl_links, d.unfurl_media], [false, false], d.text);

  // Wspólne miejsce dba też o wiadomości, które dopiero powstaną, i nie dokłada pól do innych wywołań.
  const wyslane = [];
  const siec = async (_, o) => (wyslane.push(JSON.parse(o.body)), Response.json({ ok: true }));
  for (const m of ['chat.postMessage', 'chat.scheduleMessage', 'auth.test']) await doSlackaApi(TOKEN, m, { text: 'https://openkamil.com' }, siec);
  assert.deepEqual(wyslane.map((w) => [w.unfurl_links, w.unfurl_media]), [[false, false], [false, false], [undefined, undefined]]);

  // Nikt nie pisze do Slacka z pominięciem tego miejsca.
  const katalog = new URL('.', import.meta.url);
  for (const plik of readdirSync(katalog).filter((n) => n.endsWith('.js'))) {
    assert.doesNotMatch(readFileSync(new URL(plik, katalog), 'utf8'), /slack\.com\/api\/chat\./, plik);
  }
});

// --- język odpowiedzi ---------------------------------------------------------------------------------------------------
test('język ze słów osoby: polski znak, częste słowa, krótkie „ok” i nazwy własne', () => {
  for (const t of ['Policz proszę faktury', 'wyslij mi to jutro', `<@${BOT}> zrób raport`, '<at>Kamil</at> co z tego jest?', 'polacz']) assert.equal(jezykTekstu(t), 'pl', t);
  for (const t of ['Can you check the invoices?', 'please send it to Łukasz in Łódź', `<@${BOT}> what is my balance, 200 zł?`, 'Connect ABC']) assert.equal(jezykTekstu(t), 'en', t);
  for (const t of ['ok', '', null, 'x', `<@${BOT}|the and of>`, 'https://example.com/the-and-of-this']) assert.equal(jezykTekstu(t), null, String(t));
});

test('język z programu: angielski poza Polską, a w Polsce nic nie mówi o osobie', () => {
  assert.equal(jezykProgramu('pl-PL', 'America/New_York'), 'pl');
  assert.equal(jezykProgramu('en-US', 'America/New_York'), 'en');
  assert.equal(jezykProgramu('de-DE', 'Europe/Berlin'), 'en');
  assert.equal(jezykProgramu('en-US', 'Europe/Warsaw'), null);
  assert.equal(jezykProgramu('', 'America/New_York'), null);
  assert.equal(wJezyku(null, 'Tak.', 'Yes.'), 'Tak.\n\nYes.');
});

const bezPolskiego = (t) => assert.doesNotMatch(t, /[ąćęłńóśźż„]|Kamil jest|komputer /i);

test('angielska osoba w Slacku: każda odpowiedź przekaźnika o wyłączonym komputerze i za dużej wiadomości po angielsku', async () => {
  const c = centrala();
  c.p.webSocketMessage(c.ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, osoba: ANIA, dane: TOKEN }));
  c.usnij();
  await c.zeSlacka(wiadomosc('Can you check the invoices?'));
  await c.zeSlacka(wiadomosc('Please count the invoices', { osoba: MAREK, kanal: 'D0MAREK' }));
  assert.equal(pytaniaOProfil.length, 0); // słowa wystarczyły
  profil = { tz: 'America/New_York', locale: 'en-US' };
  await c.zeSlacka(wiadomosc('hi', { kanal: 'D0NOWA' })); // za krótkie: liczy się profil
  assert.deepEqual(pytaniaOProfil, [{ autoryzacja: `Bearer ${TOKEN}`, include_locale: 'true', user: ANIA }]);
  await c.zeSlacka(wiadomosc('jeszcze raz hi', { kanal: 'D0NOWA' }));
  assert.equal(pytaniaOProfil.length, 1); // drugi raz nie odpisuje, więc i nie pyta
  c.p.sql("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('serwer', '1')");
  await c.zeSlacka(wiadomosc('hello', { kanal: 'D0SERWER' }));
  const wielka = wiadomosc('x');
  wielka.event.text = '\n'.repeat(90 * 1024);
  await c.zeSlacka(wielka);
  const teksty = doSlacka.map((d) => d.text);
  assert.deepEqual(teksty, [P.WYLACZONY_SLACK_EN, P.WYLACZONY_KOLEGA_EN, P.WYLACZONY_SLACK_EN, P.WYLACZONY_SERWER_EN, P.ZA_DUZA_EN]);
  teksty.forEach(bezPolskiego);
});

test('język nieznany (angielski Slack w Polsce, brak profilu): odpowiedź w obu językach', async () => {
  const c = centrala();
  profil = { tz: 'Europe/Warsaw', locale: 'en-US' };
  await c.zeSlacka(wiadomosc('ok'));
  profil = null;
  await c.zeSlacka(wiadomosc('ok', { kanal: 'D0INNA' }));
  const oba = `${WYLACZONY_SLACK}\n\n${P.WYLACZONY_SLACK_EN}`;
  assert.deepEqual(doSlacka.map((d) => d.text), [oba, oba]);
  await c.zeSlacka(wiadomosc('Policz mi to jutro', { kanal: 'D0TRZECIA' })); // słowa ważniejsze niż profil
  assert.equal(doSlacka.at(-1).text, WYLACZONY_SLACK);
});

test('odpowiedzi widoczne tylko dla klikającego mają obie wersje', () => {
  for (const t of [BEZ_KOMPUTERA, MENU_WYLACZONY, MENU_SERWER, KOMENDA_WYLACZONY, KOMENDA_SERWER, POLECENIE_NIEZNANE, POLECENIE_NIEZNANE_SERWER]) {
    const linie = t.split('\n');
    assert.equal(linie.length, 2, t);
    bezPolskiego(linie[1]);
  }
});
