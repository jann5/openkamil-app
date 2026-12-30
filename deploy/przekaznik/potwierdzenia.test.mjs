// Zerwane połączenie, o którym przekaźnik jeszcze nie wie (do 45 s): zdarzenie nie może przepaść.
// Uruchom: node --test deploy/przekaznik/potwierdzenia.test.mjs
// Bez Cloudflare i sieci: Durable Objects udaje SQLite z Node, sieć to atrapa `fetch`, a czas stoi i przesuwamy go sami.
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { register } from 'node:module';
import { DatabaseSync } from 'node:sqlite';
import { afterEach, beforeEach, mock, test } from 'node:test';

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

const { KLIK_WYLACZONY, Przekaznik, WYLACZONY_SLACK, przekaznik } = await import('./przekaznik.js');
const { KOMENDA_WYLACZONY, MENU_WYLACZONY, SlackRejestr, slack } = await import('./slack.js');

const A = 'a'.repeat(32);
const ZESPOL = 'T0ZESPOL';
const [BOT, ANIA, MAREK] = ['UKAMIL', 'UANIA', 'UMAREK'];
const TELEFON = '0123456789abcdef';
const PODPIS = 'sekret-podpisu-testowy';
const NOWA = 'polecenia,zmiany,potwierdzenia';
const START = Date.UTC(2026, 11, 29, 12);
const S = 1000;

let doSlacka = [];
let klikajacemu = [];
let doTeams = [];
globalThis.fetch = async (adres, opcje = {}) => {
  const a = String(adres);
  if (a === 'https://slack.com/api/chat.postMessage') {
    doSlacka.push(JSON.parse(opcje.body));
    return Response.json({ ok: true });
  }
  if (a.startsWith('https://slack.com/api/users.info?')) return Response.json({ ok: true, user: { tz: 'Europe/Warsaw', locale: 'pl-PL' } });
  if (a.startsWith('https://hooks.slack.com/')) {
    klikajacemu.push(JSON.parse(opcje.body).text);
    return new Response('ok');
  }
  if (a.includes('/oauth2/')) return Response.json({ access_token: 'zmyslony', expires_in: 3600 });
  if (a.includes('/v3/conversations/')) {
    doTeams.push(JSON.parse(opcje.body));
    return Response.json({ id: '1' });
  }
  throw new Error(`nieoczekiwany adres ${a}`);
};

beforeEach(() => {
  [doSlacka, klikajacemu, doTeams] = [[], [], []];
  mock.timers.enable({ apis: ['setTimeout', 'Date'], now: START });
});
afterEach(() => mock.timers.reset());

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

/** `martwe`: sieć zniknęła bez pożegnania. `send` się udaje, a do komputera nic nie dochodzi. */
function gniazdo() {
  return {
    readyState: 1,
    martwe: false,
    doszlo: [],
    send(x) {
      if (this.readyState !== 1) throw new Error('zamknięte');
      if (!this.martwe) this.doszlo.push(JSON.parse(x));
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
    zdarzenia() {
      return this.doszlo.filter((m) => m.typ === 'wiadomosc');
    },
  };
}

async function swiat() {
  const env = { SLACK_CLIENT_ID: '1.2', SLACK_CLIENT_SECRET: 'x', SLACK_SIGNING_SECRET: PODPIS, TEAMS_APP_ID: 'app', TEAMS_APP_PASSWORD: 'x', TEAMS_TENANT: 't' };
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

  const podlacz = async (zapytanie) => {
    const para = [gniazdo(), gniazdo()];
    const [Para, Odpowiedz] = [globalThis.WebSocketPair, globalThis.Response];
    globalThis.WebSocketPair = class {
      constructor() {
        Object.assign(this, para);
      }
    };
    globalThis.Response = class {
      constructor(_, init = {}) {
        this.status = init.status;
      }
    };
    try {
      const r = await p.fetch(new Request(`https://centrala.test/przekaznik/${A}?${zapytanie}`));
      assert.equal(r.status, 101);
    } finally {
      [globalThis.WebSocketPair, globalThis.Response] = [Para, Odpowiedz];
    }
    return para[1];
  };
  /** Aplikacja łączy się tak jak na komputerze i daje pokojowi token bota. */
  const komputer = async (umie = NOWA) => {
    const ws = await podlacz(`rola=komputer&token=${'k'.repeat(32)}${umie ? `&umie=${umie}` : ''}`);
    p.webSocketMessage(ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, dane: 'xoxb-1-zmyslony-token-testowy' }));
    return ws;
  };
  const telefon = () => podlacz(`rola=telefon&urzadzenie=${TELEFON}`);
  const odebrane = (ws, ...nr) => p.webSocketMessage(ws, JSON.stringify({ typ: 'odebrane', nr }));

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
  const zeSlacka = (event) =>
    wyslij(JSON.stringify({ type: 'event_callback', team_id: ZESPOL, authorizations: [{ team_id: ZESPOL, user_id: BOT }], event }), 'application/json');
  const klik = (dane) =>
    wyslij(new URLSearchParams({ payload: JSON.stringify({ team: { id: ZESPOL }, user: { id: ANIA }, response_url: 'https://hooks.slack.com/x', ...dane }) }).toString(), 'application/x-www-form-urlencoded');
  const komenda = () =>
    wyslij(
      new URLSearchParams({ command: '/kamil', text: 'policz', team_id: ZESPOL, user_id: ANIA, channel_id: 'C0KANAL', response_url: 'https://hooks.slack.com/x' }).toString(),
      'application/x-www-form-urlencoded',
    );
  const wKolejce = () => p.sql("SELECT od, dane, nr, czas FROM skrzynka WHERE do_kogo = 'komputer' ORDER BY id");
  return { p, env, komputer, telefon, odebrane, zeSlacka, klik, komenda, wKolejce };
}

const uplynelo = async (ms) => {
  mock.timers.tick(ms);
  for (let i = 0; i < 20; i += 1) await new Promise((r) => setImmediate(r)); // to, co ruszył budzik, kończy się tutaj
};

let ile = 0;
const wiadomosc = (text, reszta = {}) => {
  ile += 1;
  return { type: 'message', channel: 'D0ANIA', channel_type: 'im', user: ANIA, text, ts: `1798000000.${String(ile).padStart(6, '0')}`, ...reszta };
};
const ZATWIERDZ = { type: 'block_actions', actions: [{ action_id: 'zatwierdz', value: '7' }] };
const TEAMS = { serviceUrl: 'https://smba.trafficmanager.net/emea/', rozmowa: 'a:1' };
const zTeams = (id, tekst, type = 'message') => JSON.stringify({ typ: 'aktywnosc', aktywnosc: { type, id, text: tekst } });
const prosbaTeams = { klucz: 'a:1', rozmowa: 'a:1', jezyk: 'pl' };

const KLASA = {
  'kliknięcie „Zatwierdź”': (s) => s.klik(ZATWIERDZ),
  'wysłany formularz': (s) => s.klik({ type: 'view_submission', view: { callback_id: 'formularz' } }),
  'wiadomość prywatna': (s) => s.zeSlacka(wiadomosc('policz faktury')),
  'wzmianka na kanale': (s) => s.zeSlacka(wiadomosc(`<@${BOT}> policz`, { channel: 'C0KANAL', channel_type: 'channel' })),
  'komenda /kamil': (s) => s.komenda(),
  reakcja: (s) => s.zeSlacka({ type: 'reaction_added', user: ANIA, reaction: 'ok' }),
  'wiadomość z Teams': (s) => s.p.odTeams(zTeams('1', 'policz'), TEAMS.serviceUrl, TEAMS.rozmowa, prosbaTeams, true),
  'sygnał z innego programu': (s) => przekaznik(new Request(`https://x.test/przekaznik/${A}/zaczep/${'b'.repeat(32)}`, { method: 'POST', body: '{}' }), s.env),
  'prośba od innego Kamila': (s) => s.p.odKamila('{"od_osoba":"UMAREK"}'),
  'wiadomość z telefonu': async (s) => s.p.webSocketMessage(await s.telefon(), JSON.stringify({ dane: 'szyfrogram' })),
};

for (const [co, wyslij] of Object.entries(KLASA)) {
  test(`połączenie padło, a przekaźnik jeszcze nie wie: ${co} dochodzi po powrocie`, async () => {
    const s = await swiat();
    const stare = await s.komputer();
    stare.martwe = true; // przed chwilą był ping, więc dla przekaźnika komputer żyje
    await wyslij(s);
    await uplynelo(20 * S); // aplikacja zauważa ciszę i łączy się od nowa
    const nowe = await s.komputer();
    assert.equal(nowe.zdarzenia().length, 1);
    const [z] = nowe.zdarzenia();
    assert.equal(z.z_kolejki, true);
    // Potwierdzone: znika i nie przychodzi drugi raz.
    await s.odebrane(nowe, z.nr);
    assert.deepEqual(s.wKolejce(), []);
    assert.deepEqual((await s.komputer()).zdarzenia(), []);
    assert.deepEqual([doSlacka, klikajacemu, doTeams], [[], [], []]); // nikt nie usłyszał, że Kamil jest wyłączony
  });
}

test('kolejka wysłana na połączenie, które właśnie padło, też wraca', async () => {
  const s = await swiat();
  (await s.komputer()).close();
  await s.zeSlacka(wiadomosc('pierwsza'));
  await s.klik(ZATWIERDZ);
  const nieudane = await s.komputer();
  const numery = nieudane.zdarzenia().map((z) => z.nr);
  assert.equal(new Set(numery).size, 2);
  const nowe = await s.komputer(); // tamto padło, zanim komputer cokolwiek zapisał
  assert.deepEqual(nowe.zdarzenia().map((z) => z.nr), numery); // te same numery: po nich komputer pozna powtórkę
  await s.odebrane(nowe, numery[0]);
  assert.deepEqual((await s.komputer()).zdarzenia().map((z) => z.nr), [numery[1]]);
});

test('działające połączenie: zdarzenie nie zostaje w przekaźniku ani na chwilę na dysku', async () => {
  const s = await swiat();
  const ws = await s.komputer();
  await s.zeSlacka(wiadomosc('policz faktury'));
  await s.klik(ZATWIERDZ);
  assert.deepEqual(s.wKolejce(), []);
  await s.odebrane(ws, ...ws.zdarzenia().map((z) => z.nr));
  assert.equal(s.p.wDrodze.size, 0);
  await uplynelo(3600 * S);
  assert.deepEqual(s.wKolejce(), []);
  assert.equal(ws.zdarzenia().length, 2);
  assert.deepEqual((await s.komputer()).zdarzenia(), []);
});

test('starsza aplikacja: bez numerów, bez czekania na potwierdzenie i bez powtórek', async () => {
  const s = await swiat();
  const ws = await s.komputer('polecenia,zmiany');
  await s.klik(ZATWIERDZ);
  assert.deepEqual(Object.keys(ws.zdarzenia()[0]).sort(), ['dane', 'od', 'typ']);
  await uplynelo(60 * S);
  assert.deepEqual(s.wKolejce(), []);
  await s.klik(ZATWIERDZ); // komputer śpi: czeka w kolejce jak dotąd
  assert.equal(s.wKolejce().length, 1);
  const nowe = await s.komputer('polecenia,zmiany');
  assert.equal(nowe.zdarzenia().length, 1);
  assert.equal('nr' in nowe.zdarzenia()[0], false);
  assert.deepEqual(s.wKolejce(), []);
  assert.deepEqual((await s.komputer('polecenia,zmiany')).zdarzenia(), []);
});

test('powrót do starszej aplikacji: to, co czekało na potwierdzenie, przychodzi raz', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  await s.klik(ZATWIERDZ);
  const stara = await s.komputer('polecenia,zmiany');
  assert.equal(stara.zdarzenia().length, 1);
  assert.deepEqual((await s.komputer('polecenia,zmiany')).zdarzenia(), []);
});

test('rozmowa ludzi bez Kamila nie zostaje w przekaźniku także wtedy, gdy nikt jej nie potwierdził', async () => {
  const s = await swiat();
  const ws = await s.komputer();
  const kanal = { channel: 'C0KANAL', channel_type: 'channel' };
  await s.zeSlacka(wiadomosc('sprawy zespołu', kanal));
  await s.zeSlacka({ ...wiadomosc(`<@${BOT}> hej`, kanal), type: 'app_mention' });
  await s.p.odTeams(zTeams('1', 'sprawy zespołu'), TEAMS.serviceUrl, TEAMS.rozmowa, null, true);
  await s.p.odTeams(zTeams('1', 'inaczej', 'messageUpdate'), TEAMS.serviceUrl, TEAMS.rozmowa, null, false, { klucz: 'a:1', id: '1', doKamila: false });
  await s.p.odKamila('{"od_osoba":"UMAREK"}', true); // pytanie do wszystkich: później nikt nie czeka na odpowiedź
  assert.equal(ws.zdarzenia().length, 5);
  assert.ok(ws.zdarzenia().every((z) => !('nr' in z)));
  assert.equal(s.p.wDrodze.size, 0);
  await uplynelo(60 * S);
  assert.deepEqual(s.wKolejce(), []);
});

test('komputer nie wrócił: prośba czeka jak przy wyłączonym komputerze, a osoba słyszy o tym raz', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  await s.zeSlacka(wiadomosc('policz faktury'));
  await s.p.odTeams(zTeams('1', 'policz'), TEAMS.serviceUrl, TEAMS.rozmowa, prosbaTeams, true);
  await uplynelo(11 * S);
  assert.equal(s.wKolejce().length, 2);
  assert.deepEqual(s.wKolejce().map((w) => w.czas), [START, START]); // termin liczy się od przyjęcia
  assert.deepEqual([doSlacka, doTeams], [[], []]); // jeszcze może wrócić za parę sekund
  await uplynelo(36 * S);
  assert.deepEqual(doSlacka.map((w) => w.text), [WYLACZONY_SLACK]);
  assert.equal(doTeams.length, 1);
  await s.zeSlacka(wiadomosc('i jeszcze jedno'));
  assert.equal(doSlacka.length, 1);
  assert.equal(s.wKolejce().length, 3);
});

test('telefon dowiaduje się, że jego wiadomość czeka na komputer', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  const t = await s.telefon();
  await s.p.webSocketMessage(t, JSON.stringify({ dane: 'szyfrogram' }));
  await uplynelo(11 * S);
  await uplynelo(36 * S);
  const ostatnia = t.doszlo.at(-1);
  assert.deepEqual([ostatnia.komputer, ostatnia.czeka, ostatnia.zakolejkowane], ['offline', 1, true]);
});

test('/kamil bez odbioru: osoba słyszy, że Kamil go nie przyjął, i zlecenie już nie rusza samo', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  await s.komenda();
  await uplynelo(11 * S);
  assert.deepEqual(klikajacemu, []);
  await uplynelo(36 * S);
  assert.deepEqual(klikajacemu, [KOMENDA_WYLACZONY]);
  assert.deepEqual(s.wKolejce(), []);
  assert.deepEqual((await s.komputer()).zdarzenia(), []);
});

test('okna z menu Slacka nie da się otworzyć później: od razu odmowa zamiast ciszy', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  await s.klik({ type: 'message_action', callback_id: 'oddaj' });
  await uplynelo(11 * S);
  assert.deepEqual(klikajacemu, [MENU_WYLACZONY]);
  await s.klik({ type: 'shortcut', callback_id: 'zlec' });
  await s.komputer(); // powrót przed upływem czasu: okno i tak już się nie otworzy
  await uplynelo(0);
  assert.deepEqual(doSlacka.map((w) => [w.channel, w.text]), [[ANIA, KOMENDA_WYLACZONY]]);
  assert.deepEqual(s.wKolejce(), []);
});

test('wiadomość usunięta albo poprawiona w Slacku, zanim komputer ją odebrał', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  const [usunieta, poprawiona] = [wiadomosc('pomyłka'), wiadomosc('stara treść')];
  await s.zeSlacka(usunieta);
  await s.zeSlacka(poprawiona);
  const zmiana = (reszta) => ({ type: 'message', channel: 'D0ANIA', channel_type: 'im', ts: '1798000001.000001', ...reszta });
  await s.zeSlacka(zmiana({ subtype: 'message_deleted', deleted_ts: usunieta.ts, previous_message: usunieta }));
  await s.zeSlacka(zmiana({ subtype: 'message_changed', message: { ...poprawiona, text: 'nowa treść', edited: { ts: '1798000001.000001' } }, previous_message: poprawiona }));
  const tresci = (await s.komputer()).zdarzenia().map((z) => JSON.parse(JSON.parse(z.dane).cialo).event.text);
  assert.deepEqual(tresci, ['nowa treść']);
});

test('poprawka wiadomości z Teams w drodze: czeka tylko z prośbą, do której należy, i tylko ostatnia', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  await s.p.odTeams(zTeams('1', 'policz'), TEAMS.serviceUrl, TEAMS.rozmowa, prosbaTeams, true);
  for (const tekst of ['policz maj', 'policz czerwiec']) {
    await s.p.odTeams(zTeams('1', tekst, 'messageUpdate'), TEAMS.serviceUrl, TEAMS.rozmowa, null, false, { klucz: 'a:1', id: '1', doKamila: false });
  }
  const teksty = (await s.komputer()).zdarzenia().map((z) => JSON.parse(z.dane).aktywnosc.text);
  assert.deepEqual(teksty, ['policz', 'policz czerwiec']);
});

test('kolejność: to, co było w drodze, wraca przed tym, co przyszło po nim', async () => {
  const s = await swiat();
  const ws = await s.komputer();
  ws.martwe = true;
  for (const t of ['1', '2']) await s.zeSlacka(wiadomosc(t));
  await uplynelo(11 * S);
  await s.zeSlacka(wiadomosc('3')); // przekaźnik wciąż uważa, że komputer żyje
  ws.close();
  await s.p.webSocketClose(ws);
  await s.zeSlacka(wiadomosc('4'));
  const teksty = (await s.komputer()).zdarzenia().map((z) => JSON.parse(JSON.parse(z.dane).cialo).event.text);
  assert.deepEqual(teksty, ['1', '2', '3', '4']);
});

test('potwierdza tylko komputer; obcy numer i śmieci nic nie robią', async () => {
  const s = await swiat();
  (await s.komputer()).close();
  await s.klik(ZATWIERDZ);
  const ws = await s.komputer();
  const [{ nr }] = ws.zdarzenia();
  await s.odebrane(await s.telefon(), nr);
  await s.odebrane(ws, 'nie-ma', null, 7, {});
  await s.p.webSocketMessage(ws, JSON.stringify({ typ: 'odebrane' }));
  assert.equal(s.wKolejce().length, 1);
  await s.p.webSocketMessage(ws, JSON.stringify({ typ: 'odebrane', nr }));
  assert.equal(s.wKolejce().length, 0);
});

test('dużo niepotwierdzonych zdarzeń nie zajmuje pamięci bez końca, a limity kolejki działają', async () => {
  const s = await swiat();
  (await s.komputer()).martwe = true;
  for (let i = 0; i < 130; i += 1) await s.klik(ZATWIERDZ);
  assert.equal(s.p.wDrodze.size, 100);
  await uplynelo(11 * S);
  assert.equal(s.p.wDrodze.size, 0);
  assert.equal(s.wKolejce().length, 50);
});

test('kliknięcie w karcie Teams bez odbioru: prawda zamiast „Przyjąłem”', async () => {
  const s = await swiat();
  const ws = await s.komputer();
  const klik = () => s.p.odTeamsInvoke(zTeams('1', '', 'invoke'), TEAMS.serviceUrl, TEAMS.rozmowa, 4500);
  const wolne = klik();
  await s.odebrane(ws, ws.zdarzenia()[0].nr);
  await uplynelo(5 * S);
  assert.equal(await wolne, null); // odebrane, tylko praca trwa: teams.js odpowie „Przyjąłem”
  ws.martwe = true;
  const zgubione = klik();
  await uplynelo(5 * S);
  assert.equal((await zgubione).value, KLIK_WYLACZONY);
  assert.deepEqual((await s.komputer()).zdarzenia(), []); // nie ruszy samo później
  const stara = await s.komputer('polecenia,zmiany');
  const wStarej = klik();
  await uplynelo(5 * S);
  assert.equal(await wStarej, null);
  assert.equal('nr' in stara.zdarzenia()[0], false);
});

test(`inna osoba na kanale: komputer potwierdza, przekaźnik niczego nie pokazuje`, async () => {
  const s = await swiat();
  const ws = await s.komputer();
  await s.zeSlacka(wiadomosc(`<@${BOT}> policz`, { user: MAREK, channel: 'C0KANAL', channel_type: 'channel' }));
  await s.odebrane(ws, ws.zdarzenia()[0].nr);
  await uplynelo(60 * S);
  assert.deepEqual([doSlacka, s.wKolejce()], [[], []]);
});
