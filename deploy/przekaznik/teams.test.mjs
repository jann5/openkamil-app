// Teams w centrali: token Microsoftu, parowanie kodem, przekazywanie do komputera i wysyłka do Teams.
// Uruchom: node --test deploy/przekaznik/teams.test.mjs
// Bez Cloudflare i bez Microsoftu: Durable Objects udaje SQLite z Node, a sieć to atrapa `fetch`.
import assert from 'node:assert/strict';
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
const { Przekaznik, WYLACZONY, WYLACZONY_SERWER, WYLACZONY_TEAMS, KLIK_SERWER, KLIK_WYLACZONY } = P;
const T = await import('./teams.js');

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

// --- klucze i tokeny jak od Microsoftu ---------------------------------------------------------------------------------
const APP = '11111111-2222-3333-4444-555555555555';
const SERWIS = 'https://smba.trafficmanager.net/emea/';
const TENANT = 'tenant-abc';
const b64 = (b) => Buffer.from(b).toString('base64url');
const para = await crypto.subtle.generateKey(
  { name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' },
  true,
  ['sign', 'verify'],
);
const obca = await crypto.subtle.generateKey(
  { name: 'RSASSA-PKCS1-v1_5', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' },
  true,
  ['sign', 'verify'],
);
const jwk = { ...(await crypto.subtle.exportKey('jwk', para.publicKey)), kid: 'k1', endorsements: ['msteams'] };

async function token(dane = {}, { kid = 'k1', klucz = para.privateKey } = {}) {
  const teraz = Math.floor(Date.now() / 1000);
  const g = b64(JSON.stringify({ alg: 'RS256', kid, typ: 'JWT' }));
  const d = b64(JSON.stringify({ iss: 'https://api.botframework.com', aud: APP, exp: teraz + 600, nbf: teraz - 10, serviceurl: SERWIS, ...dane }));
  const podpis = await crypto.subtle.sign('RSASSA-PKCS1-v1_5', klucz, new TextEncoder().encode(`${g}.${d}`));
  return `Bearer ${g}.${d}.${b64(podpis)}`;
}

// --- atrapa sieci -------------------------------------------------------------------------------------------------------
let siec = [];
let odpowiedzTeams = { status: 201, body: { id: 'akt-1' } };
let odmowaTokenu = null;
globalThis.fetch = async (adres, opcje = {}) => {
  const a = String(adres);
  siec.push({ adres: a, ...opcje });
  if (a === 'https://login.botframework.com/v1/.well-known/openidconfiguration') {
    return Response.json({ jwks_uri: 'https://login.botframework.com/v1/.well-known/keys' });
  }
  if (a === 'https://login.botframework.com/v1/.well-known/keys') return Response.json({ keys: [jwk] });
  if (a.startsWith('https://login.microsoftonline.com/') && odmowaTokenu) return Response.json(odmowaTokenu, { status: 401 });
  if (a.startsWith('https://login.microsoftonline.com/')) return Response.json({ access_token: 'TOKEN-BOTA', expires_in: 3600 });
  if (a.startsWith(SERWIS.replace(/\/$/, ''))) return Response.json(odpowiedzTeams.body, { status: odpowiedzTeams.status });
  throw new Error(`nieoczekiwany adres ${a}`);
};
const doTeamsWyslane = () => siec.filter((r) => r.adres.startsWith('https://smba.'));

beforeEach(() => {
  siec = [];
  odpowiedzTeams = { status: 201, body: { id: 'akt-1' } };
  odmowaTokenu = null;
  T.wyczyscKlucze();
  T.wyczyscTokenBota();
});

// --- centrala w pamięci ------------------------------------------------------------------------------------------------
function centrala() {
  const pokoje = new Map();
  const env = { TEAMS_APP_ID: APP, TEAMS_APP_PASSWORD: 'haslo-bota', TEAMS_TENANT: 'nasza-organizacja' };
  const rej = new T.TeamsRejestr(ctx(), env);
  env.TEAMS_REJESTR = { jurisdiction() { return this; }, idFromName: (n) => n, get: () => rej };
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
  const komputer = (pokoj, online = true) => {
    const p = env.PRZEKAZNIK.get(pokoj);
    const ws = gniazdo();
    if (online) {
      p.ctx.acceptWebSocket(ws, ['komputer']);
      ws.serializeAttachment({ od: Date.now() });
    }
    const wyslij = (m) => p.webSocketMessage(ws, JSON.stringify(m));
    return { p, ws, wyslij };
  };
  const zTeams = async (a, naglowek) =>
    T.teams(
      new Request('https://centrala.test/teams/api/messages', {
        method: 'POST',
        headers: { authorization: naglowek ?? (await token()), 'content-type': 'application/json' },
        body: JSON.stringify(a),
      }),
      env,
    );
  return { env, rej, komputer, zTeams };
}

function wiadomosc(tekst, { osoba = '29:ania', typ = 'personal', rozmowa = 'a:rozmowa-ani', tenant = TENANT } = {}) {
  return {
    type: 'message',
    id: 'w1',
    channelId: 'msteams',
    serviceUrl: SERWIS,
    text: tekst,
    from: { id: osoba, name: 'Ania Kowalska' },
    recipient: { id: `28:${APP}`, name: 'Kamil' },
    conversation: { id: rozmowa, conversationType: typ, tenantId: tenant },
    channelData: { tenant: { id: tenant } },
  };
}

const A = 'a'.repeat(32);
const B = 'b'.repeat(32);
const N = 'e'.repeat(32);

async function sparuj(c, pokoj, osoba = '29:ania') {
  const strona = await T.teams(new Request(`https://centrala.test/teams/dodaj?pokoj=${pokoj}&n=${N}`), c.env);
  const kod = (await strona.text()).match(/Połącz ([A-Z2-9]{4}-[A-Z2-9]{4})/)[1];
  const r = await c.zTeams(wiadomosc(`Połącz ${kod}`, { osoba }));
  assert.equal(r.status, 200);
  return kod;
}

// --- testy --------------------------------------------------------------------------------------------------------------
test('kod parowania: format bez mylących znaków i odczyt z wiadomości', () => {
  for (let i = 0; i < 50; i++) assert.match(T.nowyKod(), /^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$/);
  assert.equal(T.kodZWiadomosci(wiadomosc('Połącz ABCD-EFGH')), 'ABCD-EFGH');
  assert.equal(T.kodZWiadomosci(wiadomosc('polacz abcdefgh')), 'ABCD-EFGH');
  assert.equal(T.kodZWiadomosci(wiadomosc('<at>Kamil</at> Połącz: ABCD-EFGH.')), 'ABCD-EFGH');
  assert.equal(T.kodZWiadomosci(wiadomosc('Połącz ABCD-EFG0')), null); // zero nie występuje w kodach
  assert.equal(T.kodZWiadomosci(wiadomosc('Połącz ABCD-EFGH i coś jeszcze')), null);
  assert.equal(T.kodZWiadomosci(wiadomosc('Połącz ABCD-EFGH', { typ: 'channel' })), null); // tylko w rozmowie 1:1
});

test('adres serviceUrl tylko z Teams i bez wątku w rozmowie', () => {
  assert.ok(T.adresTeamsDozwolony('https://smba.trafficmanager.net/emea/'));
  assert.ok(T.adresTeamsDozwolony('https://api.botframework.com/'));
  assert.ok(!T.adresTeamsDozwolony('http://smba.trafficmanager.net/emea/'));
  assert.ok(!T.adresTeamsDozwolony('https://smba.trafficmanager.net.zly.pl/'));
  assert.ok(!T.adresTeamsDozwolony('https://zlybotframework.com/'));
  assert.ok(!T.adresTeamsDozwolony('nie adres'));
  assert.equal(T.bazaRozmowy('19:abc@thread.tacv2;messageid=123'), '19:abc@thread.tacv2');
});

test('token Bot Framework: ważny przechodzi, każdy błąd odrzuca', async () => {
  const env = { TEAMS_APP_ID: APP };
  const a = { channelId: 'msteams', serviceUrl: SERWIS };
  assert.equal(await T.sprawdzToken(await token(), env, a), true);
  assert.equal(await T.sprawdzToken(await token({ aud: 'inny-bot' }), env, a), false);
  assert.equal(await T.sprawdzToken(await token({ iss: 'https://zly.pl' }), env, a), false);
  assert.equal(await T.sprawdzToken(await token({ exp: Math.floor(Date.now() / 1000) - 3600 }), env, a), false);
  assert.equal(await T.sprawdzToken(await token({ serviceurl: 'https://smba.trafficmanager.net/inny/' }), env, a), false);
  assert.equal(await T.sprawdzToken(await token({}, { klucz: obca.privateKey }), env, a), false); // obcy podpis
  assert.equal(await T.sprawdzToken(await token({}, { kid: 'nieznany' }), env, a), false);
  assert.equal(await T.sprawdzToken(await token(), env, { ...a, channelId: 'webchat' }), false); // klucz nie dla tego kanału
  assert.equal(await T.sprawdzToken('Bearer x.y', env, a), false);
  assert.equal(await T.sprawdzToken('', env, a), false);
});

test('bez ważnego tokenu aktywność nie dochodzi do żadnego komputera', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  k.ws.wyslane = [];
  const r = await c.zTeams(wiadomosc('Cześć'), await token({ aud: 'inny-bot' }));
  assert.equal(r.status, 401);
  assert.equal(k.ws.wyslane.length, 0);
});

test('strona „Dodaj do Teams”: kod parowania i dwa przyciski, tylko z aplikacji', async () => {
  const c = centrala();
  const r = await T.teams(new Request(`https://centrala.test/teams/dodaj?pokoj=${A}&n=${N}`), c.env);
  assert.equal(r.status, 200);
  const html = await r.text();
  assert.match(html, /1\. Dodaj Kamila do Teams/);
  assert.match(html, new RegExp(`users=28%3A${APP}`));
  assert.match(html, /message=Po%C5%82%C4%85cz%20[A-Z2-9]{4}-[A-Z2-9]{4}/);
  const zle = await T.teams(new Request('https://centrala.test/teams/dodaj?pokoj=zly'), c.env);
  assert.equal(zle.status, 400);
  const bez = await T.teams(new Request(`https://centrala.test/teams/dodaj?pokoj=${A}&n=${N}`), { ...c.env, TEAMS_APP_PASSWORD: '' });
  assert.equal(bez.status, 503);
});

test('strony Teams: po polsku i angielsku, z tym samym przyciskiem powrotu co Slack', async () => {
  const c = centrala();
  const strona = async (adres, jezyk, env = c.env) => {
    const r = await T.teams(new Request(`https://centrala.test${adres}`, { headers: jezyk ? { 'accept-language': jezyk } : {} }), env);
    return { r, tekst: await r.text() };
  };
  const dodaj = `/teams/dodaj?pokoj=${A}&n=${N}`;
  for (const [jezyk, lang, krok1, krok2, slowo] of [
    ['pl-PL,pl;q=0.9,en;q=0.8', 'pl', '1. Dodaj Kamila do Teams', '2. Połącz z tym komputerem', 'Połącz'],
    ['en-US,en;q=0.9', 'en', '1. Add Kamil to Teams', '2. Connect to this computer', 'Connect'],
  ]) {
    const { r, tekst } = await strona(dodaj, jezyk);
    assert.equal(r.status, 200);
    assert.ok(tekst.includes(`<html lang="${lang}">`) && tekst.includes(krok1) && tekst.includes(krok2));
    // Wiadomość na stronie i w gotowym linku to ta sama treść, a Kamil w Teams ją rozumie.
    const kod = tekst.match(new RegExp(`<code>(${slowo} [A-Z2-9]{4}-[A-Z2-9]{4})</code>`))[1];
    assert.ok(tekst.includes(`message=${encodeURIComponent(kod)}`));
    assert.equal(T.kodZWiadomosci(wiadomosc(kod)), kod.split(' ')[1]);
  }
  assert.match((await strona(dodaj, '')).tekst, /<html lang="pl">/);

  for (const [jezyk, wzor, przycisk] of [['pl', /Otwórz z aplikacji/, 'Otwórz OpenKamil'], ['en', /Start from the app/, 'Open OpenKamil']]) {
    const { tekst } = await strona('/teams/dodaj?pokoj=zly', jezyk);
    assert.match(tekst, wzor);
    assert.ok(tekst.includes(`<a class="btn" href="openkamil://otworz">${przycisk}</a>`));
  }
  assert.match((await strona(dodaj, 'en', { ...c.env, TEAMS_APP_PASSWORD: '' })).tekst, /One moment/);

  let za; // limit prób: strona mówi, ile czekać, i daje to samo przeglądarce w nagłówku
  for (let i = 0; i <= T.KODY_NA_POKOJ; i++) za = await strona(dodaj, 'en');
  assert.equal(za.r.status, 429);
  assert.ok(Number(za.r.headers.get('retry-after')) > 0);
  assert.match(za.tekst, /Too many tries.*Try again in \d+\s(s|min)\./s);
});

test('„Dodaj do Teams” prowadzi do aplikacji z katalogu, a obca firma dostaje paczkę i kroki dla administratora', async () => {
  const c = centrala();
  const { APP_ID } = await import('./teams_paczka.js');
  const pobierz = (adres, env, jezyk = 'pl') => T.teams(new Request(`https://centrala.test${adres}`, { headers: { 'accept-language': jezyk } }), env);
  const dodaj = `/teams/dodaj?pokoj=${A}&n=${N}`;
  const katalog = 'https://teams.microsoft.com/l/app/25478d75-2d44-4207-8dfc-987c71ef1926';
  const nasza = { ...c.env, TEAMS_APP_ID: APP_ID };

  let html = await (await pobierz(dodaj, { ...nasza, TEAMS_LINK_APLIKACJI: katalog })).text();
  assert.ok(html.includes(`<a class="btn" href="${katalog}"`));
  assert.ok(!html.includes(`l/app/${APP_ID}`)); // identyfikator bota to nie identyfikator aplikacji w katalogu
  assert.ok(html.includes('<a href="/teams/firma">Teams nie znajduje Kamila?</a>'));
  html = await (await pobierz(dodaj, nasza)).text();
  assert.ok(html.includes('<a class="btn" href="/teams/firma"') && !html.includes('/l/app/')); // bez linku z katalogu nie ma martwego linku

  for (const [jezyk, lang, wzor] of [['pl', 'pl', /Przekaż nową aplikację/], ['en', 'en', /Upload new app/]]) {
    const r = await pobierz('/teams/firma', nasza, jezyk);
    html = await r.text();
    assert.equal(r.status, 200);
    assert.ok(html.includes(`<html lang="${lang}">`) && html.includes('href="/teams/kamil-teams.zip"'));
    assert.match(html, wzor);
    assert.ok(decodeURIComponent(html.match(/href="(mailto:[^"]+)"/)[1]).includes('https://centrala.test/teams/firma')); // list do administratora
    assert.ok(!/[A-Z2-9]{4}-[A-Z2-9]{4}/.test(html)); // stronę wysyła się dalej: bez kodu parowania
  }

  const zip = await pobierz('/teams/kamil-teams.zip', nasza);
  assert.equal(zip.headers.get('content-type'), 'application/zip');
  const bajty = Buffer.from(await zip.arrayBuffer());
  assert.equal(bajty.subarray(0, 2).toString(), 'PK');
  assert.ok(bajty.includes('manifest.json'));

  // Cudza centrala z własnym botem nie rozdaje naszej paczki.
  assert.equal((await pobierz('/teams/kamil-teams.zip', c.env)).status, 404);
  assert.equal((await pobierz('/teams/firma', c.env)).status, 404);
  assert.ok(!(await (await pobierz(dodaj, c.env)).text()).includes('/teams/firma'));
});

test('bez TEAMS_TENANT centrala nie udaje, że Teams działa', async () => {
  const c = centrala();
  const env = { ...c.env, TEAMS_TENANT: '' };
  assert.equal((await T.teams(new Request(`https://centrala.test/teams/dodaj?pokoj=${A}&n=${N}`), env)).status, 503);
  await assert.rejects(T.tokenTeams(env));
  assert.equal(siec.length, 0);
});

test('nieudana wysyłka do Teams zostawia sam kod, bez treści, rozmowy i osoby', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  const env = c.env;
  const zapisy = [];
  const log = console.log;
  console.log = (x) => zapisy.push(x);
  try {
    odpowiedzTeams = { status: 401, body: { message: 'Authorization has been denied for 29:ania' } };
    const przed = siec.length;
    await T.doTeams(env, SERWIS, 'a:rozmowa', 'POST', { type: 'message', text: 'tajna treść' });
    await T.doTeams(env, SERWIS, 'a:rozmowa', 'PUT', { type: 'message', text: 'tajna treść' }, '1');
    assert.equal(siec.slice(przed).filter((r) => r.adres.includes('login.microsoftonline.com/nasza-organizacja/')).length, 2); // po 401 świeży token
    odpowiedzTeams = { status: 403, body: { error: { message: 'tajna treść' } } };
    assert.equal(await T.obcyWTeams(env, SERWIS, 'a:rozmowa', TENANT), true);
    // Odpowiedź wprost z centrali (zły kod) i odpowiedź komputera idą tą samą drogą.
    await c.zTeams(wiadomosc('Połącz AAAA-BBBB'));
    await env.PRZEKAZNIK.get(A).wyslijDoTeams(k.ws, { id: '1', dane: JSON.stringify({ metoda: 'wyslij', rozmowa: wiadomosc('x').conversation.id, aktywnosc: { type: 'message', text: 'tajna treść' } }) });
    const spadl = async (a) => {
      if (String(a).startsWith('https://login.')) return Response.json({ access_token: 'T', expires_in: 3600 });
      throw new Error(`nie ma sieci do ${a}`);
    };
    await assert.rejects(T.doTeams(env, SERWIS, 'a:rozmowa', 'POST', { text: 'tajna treść' }, null, spadl));
    T.wyczyscTokenBota();
    odmowaTokenu = { error: 'invalid_client', error_codes: [7000229], error_description: 'AADSTS7000229: tenant 29:ania' };
    await assert.rejects(T.doTeams(env, SERWIS, 'a:rozmowa', 'POST', { text: 'tajna treść' }));
  } finally {
    console.log = log;
  }
  assert.deepEqual(zapisy.map((x) => JSON.parse(x)), [
    { teams_wysylka: 'wiadomosc', kod: 401 },
    { teams_wysylka: 'zmiana', kod: 401 },
    { teams_wysylka: 'osoby', kod: 403 },
    { teams_wysylka: 'wiadomosc', kod: 403 },
    { teams_wysylka: 'wiadomosc', kod: 403 },
    { teams_wysylka: 'wiadomosc', kod: 0 },
    { teams_token: 'odmowa', kod: 401, blad: 7000229 },
  ]);
  assert.equal(k.ws.wyslane.at(-1).kod, 403); // komputer dowiaduje się, że nie poszło
});

test('„Connect KOD” łączy tak samo jak „Połącz KOD”, a zły kod dostaje odpowiedź w tym samym języku', async () => {
  const c = centrala();
  const k = c.komputer(A);
  const s = await T.teams(new Request(`https://centrala.test/teams/dodaj?pokoj=${A}&n=${N}`, { headers: { 'accept-language': 'en' } }), c.env);
  const kod = (await s.text()).match(/Connect ([A-Z2-9]{4}-[A-Z2-9]{4})/)[1];
  await c.zTeams(wiadomosc(`Connect ${kod}`));
  assert.equal(JSON.parse(k.ws.wyslane[0].dane).jednorazowy, N);
  await c.zTeams(wiadomosc(`Connect ${kod}`));
  assert.equal(k.ws.wyslane.length, 1);
  assert.match(JSON.parse(doTeamsWyslane().at(-1).body).text, /This code doesn’t work or has expired/);
});

test('„Połącz KOD” łączy organizację z komputerem, a kod działa raz', async () => {
  const c = centrala();
  const k = c.komputer(A);
  const kod = await sparuj(c, A);
  assert.equal(k.ws.wyslane.length, 1);
  const m = k.ws.wyslane[0];
  assert.equal(m.od, 'teams');
  const d = JSON.parse(m.dane);
  assert.equal(d.typ, 'instalacja');
  assert.equal(d.jednorazowy, N);
  assert.equal(d.tenant, TENANT);
  assert.equal(d.osoba, '29:ania');
  assert.equal(d.tryb, 'zespol');
  assert.equal(c.rej.pobierz(TENANT), A);

  // Drugi raz ten sam kod nie działa: Kamil odpisuje wprost, a komputer nic nie dostaje.
  await c.zTeams(wiadomosc(`Połącz ${kod}`));
  assert.equal(k.ws.wyslane.length, 1);
  const odp = doTeamsWyslane().at(-1);
  assert.match(JSON.parse(odp.body).text, /nie działa albo wygasł/);
});

test('zwykła wiadomość idzie do komputera organizacji; obca organizacja dostaje grzeczną odpowiedź', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  k.ws.wyslane = [];
  await c.zTeams(wiadomosc('Zrób zestawienie faktur'));
  assert.equal(k.ws.wyslane.length, 1);
  assert.equal(JSON.parse(k.ws.wyslane[0].dane).aktywnosc.text, 'Zrób zestawienie faktur');

  siec = [];
  await c.zTeams(wiadomosc('Hej', { tenant: 'inna-firma', osoba: '29:obcy', rozmowa: 'a:obca' }));
  assert.equal(k.ws.wyslane.length, 1);
  assert.match(JSON.parse(doTeamsWyslane()[0].body).text, /Jeszcze nie jestem połączony/);
});

test('kolega z tej samej organizacji łączy swój komputer tylko dla siebie', async () => {
  const c = centrala();
  const ania = c.komputer(A);
  const marek = c.komputer(B);
  await sparuj(c, A, '29:ania');
  await sparuj(c, B, '29:marek');
  assert.equal(JSON.parse(marek.ws.wyslane[0].dane).tryb, 'osoba');
  assert.equal(c.rej.pobierz(TENANT), A); // organizacja zostaje przy Ani
  ania.ws.wyslane = [];
  marek.ws.wyslane = [];
  await c.zTeams(wiadomosc('Od Marka', { osoba: '29:marek', rozmowa: 'a:marek' }));
  await c.zTeams(wiadomosc('Od Oli', { osoba: '29:ola', rozmowa: 'a:ola' }));
  assert.equal(marek.ws.wyslane.length, 1);
  assert.equal(ania.ws.wyslane.length, 1);
  assert.equal(JSON.parse(ania.ws.wyslane[0].dane).aktywnosc.text, 'Od Oli');
});

test('śpiący komputer: wiadomość czeka w skrzynce, kliknięcie dostaje komunikat od razu', async () => {
  const c = centrala();
  await sparuj(c, A); // komputer offline: instalacja czeka
  const r = await c.zTeams({ ...wiadomosc(''), type: 'invoke', name: 'adaptiveCard/action', value: { action: { verb: 'tak' } } });
  const odp = await r.json();
  assert.match(odp.value, /wyłączony albo uśpiony/);
  assert.equal(odp.value, KLIK_WYLACZONY); // aplikacja na komputerze: kliknięcie nie czeka, więc bez „wiadomość czeka”
  const p = c.env.PRZEKAZNIK.get(A);
  assert.equal(p.sql("SELECT COUNT(*) AS n FROM skrzynka WHERE do_kogo = 'komputer' AND od = 'teams'")[0].n, 1);
});

test('kliknięcie w karcie czeka na odpowiedź komputera i oddaje ją Teams', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  k.ws.wyslane = [];
  const karta = { statusCode: 200, type: 'application/vnd.microsoft.card.adaptive', value: { type: 'AdaptiveCard' } };
  const w = c.zTeams({ ...wiadomosc(''), type: 'invoke', name: 'adaptiveCard/action', value: { action: { verb: 'tak' } } });
  // Komputer dostaje aktywność z id i odpowiada.
  await new Promise((r) => setTimeout(r, 20));
  const m = k.ws.wyslane.at(-1);
  assert.ok(m.id);
  await k.wyslij({ typ: 'teams_odpowiedz', id: m.id, dane: JSON.stringify(karta) });
  assert.deepEqual(await (await w).json(), karta);
});

test('kliknięcie bez odpowiedzi komputera kończy się po czasie (null)', async () => {
  const c = centrala();
  const k = c.komputer(A);
  const p = c.env.PRZEKAZNIK.get(A);
  const odp = await p.odTeamsInvoke(JSON.stringify({ typ: 'aktywnosc' }), SERWIS, 'a:x', 30);
  assert.equal(odp, null);
  assert.equal(p.klikniecia.size, 0);
  assert.ok(k.ws.wyslane[0].id);
});

test('komputer pisze do Teams tylko do znanych rozmów, na zapamiętany adres, hasłem bota', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  k.ws.wyslane = [];
  siec = [];

  // Nieznana rozmowa: odmowa bez wysyłki.
  await k.wyslij({ typ: 'teams', id: 'w1', dane: JSON.stringify({ metoda: 'wyslij', rozmowa: 'a:obca', aktywnosc: { type: 'message', text: 'x' } }) });
  assert.deepEqual(k.ws.wyslane.at(-1), { typ: 'teams_wynik', id: 'w1', ok: false, kod: 403 });
  assert.equal(doTeamsWyslane().length, 0);

  // Znana rozmowa: POST na serviceUrl z tokenem bota.
  await k.wyslij({ typ: 'teams', id: 'w2', dane: JSON.stringify({ metoda: 'wyslij', rozmowa: 'a:rozmowa-ani', aktywnosc: { type: 'message', text: 'Gotowe' } }) });
  assert.deepEqual(k.ws.wyslane.at(-1), { typ: 'teams_wynik', id: 'w2', ok: true, kod: 201, nr: 'akt-1' });
  const r = doTeamsWyslane()[0];
  assert.equal(r.adres, 'https://smba.trafficmanager.net/emea/v3/conversations/a%3Arozmowa-ani/activities');
  assert.equal(r.method, 'POST');
  assert.equal(r.headers.authorization, 'Bearer TOKEN-BOTA');
  assert.equal(JSON.parse(r.body).text, 'Gotowe');

  // Zmiana wiadomości: PUT z numerem, wątek kanału liczy się jako ta sama rozmowa.
  await k.wyslij({ typ: 'teams', id: 'w3', dane: JSON.stringify({ metoda: 'zmien', rozmowa: 'a:rozmowa-ani;messageid=9', nr: 'akt-1', aktywnosc: { type: 'message', text: 'Zmienione' } }) });
  assert.equal(k.ws.wyslane.at(-1).ok, true);
  const put = doTeamsWyslane().at(-1);
  assert.equal(put.method, 'PUT');
  assert.match(put.adres, /a%3Arozmowa-ani%3Bmessageid%3D9\/activities\/akt-1$/);

  // Zmiana bez numeru i zła treść: 400.
  await k.wyslij({ typ: 'teams', id: 'w4', dane: JSON.stringify({ metoda: 'zmien', rozmowa: 'a:rozmowa-ani', aktywnosc: {} }) });
  assert.equal(k.ws.wyslane.at(-1).kod, 400);
  await k.wyslij({ typ: 'teams', id: 'w5', dane: 'nie json' });
  assert.equal(k.ws.wyslane.at(-1).kod, 400);

  // Token bota pobrany raz i trzymany w pamięci.
  assert.equal(siec.filter((x) => x.adres.startsWith('https://login.microsoftonline.com/')).length, 1);
});

test('błąd Teams wraca do komputera z kodem', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  odpowiedzTeams = { status: 403, body: { error: { code: 'BotNotInConversationRoster' } } };
  await k.wyslij({ typ: 'teams', id: 'w1', dane: JSON.stringify({ metoda: 'wyslij', rozmowa: 'a:rozmowa-ani', aktywnosc: { type: 'message', text: 'x' } }) });
  assert.deepEqual(k.ws.wyslane.at(-1), { typ: 'teams_wynik', id: 'w1', ok: false, kod: 403, nr: null });
});

test('komputer pyta, czy w rozmowie są osoby spoza organizacji, i dostaje sam werdykt', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  const pytaj = async (status, body, rozmowa = 'a:rozmowa-ani') => {
    odpowiedzTeams = { status, body };
    await k.wyslij({ typ: 'teams', id: 'o1', dane: JSON.stringify({ metoda: 'obcy', rozmowa, nr: 'ORG', aktywnosc: null }) });
    return k.ws.wyslane.at(-1);
  };
  const nasz = { id: '29:a', tenantId: 'ORG', userRole: 'user' };
  siec = [];
  assert.deepEqual(await pytaj(200, { members: [nasz] }), { typ: 'teams_wynik', id: 'o1', ok: true, kod: 200, nr: 'nie' });
  const [r] = doTeamsWyslane();
  assert.match(r.adres, /a%3Arozmowa-ani\/pagedmembers\?pageSize=500$/);
  assert.equal(r.method, undefined);
  assert.equal(r.headers.authorization, 'Bearer TOKEN-BOTA');
  for (const [status, body] of [
    [200, { members: [nasz, { ...nasz, tenantId: 'INNA' }] }],
    [200, { members: [{ ...nasz, userRole: 'guest' }] }],
    [200, { members: [{ ...nasz, userPrincipalName: 'ewa#EXT#@org' }] }],
    [200, { members: [{ id: '29:a' }] }],
    [200, { members: [] }],
    [403, { error: {} }],
  ]) {
    assert.equal((await pytaj(status, body)).nr, 'tak', JSON.stringify(body));
  }
  // Rozmowa, której ten komputer nie zna: odmowa bez pytania Microsoftu.
  siec = [];
  assert.equal((await pytaj(200, { members: [nasz] }, 'a:obca')).kod, 403);
  assert.equal(doTeamsWyslane().length, 0);
});

test('odinstalowanie w rozmowie 1:1 usuwa trasę osoby', async () => {
  const c = centrala();
  c.komputer(A);
  c.komputer(B);
  await sparuj(c, A, '29:ania');
  await sparuj(c, B, '29:marek');
  assert.equal(c.rej.pobierzOsobe(TENANT, '29:marek'), B);
  await c.zTeams({ ...wiadomosc('', { osoba: '29:marek', rozmowa: 'a:marek' }), type: 'installationUpdate', action: 'remove' });
  assert.equal(c.rej.pobierzOsobe(TENANT, '29:marek'), null);
});

test('za duża aktywność odrzucona przed sprawdzaniem tokenu', async () => {
  const c = centrala();
  const r = await c.zTeams({ ...wiadomosc('x'.repeat(210 * 1024)) });
  assert.equal(r.status, 413);
  assert.equal(siec.length, 0);
});

// --- komputer wyłączony -------------------------------------------------------------------------------------------------
const wKolejce = (c, pokoj) => c.env.PRZEKAZNIK.get(pokoj).sql("SELECT COUNT(*) AS n FROM skrzynka WHERE do_kogo = 'komputer' AND od = 'teams'")[0].n;
const wzmianka = (a) => ({ ...a, entities: [{ type: 'mention', mentioned: { id: a.recipient.id, name: 'Kamil' }, text: '<at>Kamil</at>' }] });
const informacje = () => doTeamsWyslane().map((r) => ({ adres: r.adres, tekst: JSON.parse(r.body).text }));

test('wyłączony komputer: rozmowa 1:1 dostaje raz informację, wiadomości czekają w kolejce', async () => {
  const c = centrala();
  await sparuj(c, A); // komputer wyłączony
  siec = [];
  await c.zTeams(wiadomosc('Policz faktury'));
  await c.zTeams(wiadomosc('Jesteś?'));
  assert.deepEqual(informacje(), [{ adres: `${SERWIS}v3/conversations/a%3Arozmowa-ani/activities`, tekst: WYLACZONY_TEAMS }]);
  assert.equal(wKolejce(c, A), 3); // instalacja i obie wiadomości
});

test('wyłączony komputer: na kanale tylko @wzmianka, raz na wątek; wiadomości bota i bez wzmianki bez informacji', async () => {
  const c = centrala();
  await sparuj(c, A);
  siec = [];
  const watek = '19:kanal@thread.tacv2;messageid=111';
  const naKanale = (tekst, rozmowa = watek, osoba = '29:ania') => wiadomosc(tekst, { typ: 'channel', rozmowa, osoba });
  await c.zTeams(naKanale('bez wzmianki'));
  await c.zTeams(wzmianka(naKanale('od innego bota', watek, `28:${'9'.repeat(8)}`)));
  assert.equal(doTeamsWyslane().length, 0);
  await c.zTeams(wzmianka(naKanale('<at>Kamil</at> zrób raport')));
  await c.zTeams(wzmianka(naKanale('<at>Kamil</at> i jeszcze to', watek, '29:marek')));
  assert.deepEqual(informacje(), [{ adres: `${SERWIS}v3/conversations/${encodeURIComponent(watek)}/activities`, tekst: WYLACZONY_TEAMS }]);
  await c.zTeams(wzmianka(naKanale('<at>Kamil</at> inna sprawa', '19:kanal@thread.tacv2;messageid=222')));
  assert.equal(doTeamsWyslane().length, 2);
});

test('włączony komputer: bez informacji o wyłączeniu', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  siec = [];
  await c.zTeams(wiadomosc('Policz faktury'));
  assert.equal(doTeamsWyslane().length, 0);
  assert.equal(JSON.parse(k.ws.wyslane.at(-1).dane).aktywnosc.text, 'Policz faktury');
});

test('błąd Teams przy informacji nie gubi wiadomości', async () => {
  const c = centrala();
  await sparuj(c, A);
  odpowiedzTeams = { status: 500, body: {} };
  const r = await c.zTeams(wiadomosc('Policz faktury'));
  assert.equal(r.status, 200);
  assert.equal(doTeamsWyslane().length, 1);
  assert.equal(wKolejce(c, A), 2);
});

test('skrót wiadomości Teams: 1:1 i wzmianka tak, reszta nie', () => {
  const kanal = '19:kanal@thread.tacv2;messageid=111';
  assert.deepEqual(T.prosbaZTeams(wiadomosc('x')), { klucz: 'a:rozmowa-ani', rozmowa: 'a:rozmowa-ani', jezyk: 'pl' });
  assert.deepEqual(T.prosbaZTeams(wzmianka(wiadomosc('x', { typ: 'channel', rozmowa: kanal }))), { klucz: kanal, rozmowa: kanal, jezyk: 'pl' });
  assert.equal(T.prosbaZTeams({ ...wiadomosc('Can you check the invoices?'), locale: 'pl-PL' }).jezyk, 'en'); // słowa ważniejsze
  assert.equal(T.prosbaZTeams(wiadomosc('x', { typ: 'channel', rozmowa: kanal })), null);
  assert.equal(T.prosbaZTeams(wiadomosc('x', { typ: 'groupChat', rozmowa: '19:czat@thread.v2' })), null);
  assert.equal(T.prosbaZTeams({ ...wiadomosc('x'), type: 'conversationUpdate' }), null);
  assert.equal(T.prosbaZTeams(wiadomosc('x', { osoba: `28:${APP}` })), null);
});

test('Teams: komputer człowieka i Kamil na serwerze (serwer=1) mają różne rady, obie bez planów serwera', async () => {
  assert.ok(WYLACZONY_TEAMS.startsWith(`${WYLACZONY} Wiadomość czeka`) && /Pilne\?/.test(WYLACZONY_TEAMS));
  assert.doesNotMatch(WYLACZONY_TEAMS, /https?:|plany serwera/);
  const c = centrala();
  await sparuj(c, A);
  c.env.PRZEKAZNIK.get(A).sql("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('serwer', '1')"); // połączenie z serwer=1
  siec = [];
  await c.zTeams(wiadomosc('Policz faktury'));
  assert.deepEqual(informacje(), [{ adres: `${SERWIS}v3/conversations/a%3Arozmowa-ani/activities`, tekst: WYLACZONY_SERWER }]);
  const r = await c.zTeams({ ...wiadomosc(''), type: 'invoke', name: 'adaptiveCard/action', value: { action: { verb: 'tak' } } });
  assert.equal((await r.json()).value, KLIK_SERWER);
  for (const t of [WYLACZONY_SERWER, KLIK_SERWER, P.WYLACZONY_SERWER_EN, P.KLIK_SERWER_EN]) assert.doesNotMatch(t, /komputer|wyłącz|computer|asleep|openkamil\.com/i);
});

test('organizacja bez komputera: @wzmianka na kanale i kliknięcie mówią, co zrobić; reszta rozmów w ciszy', async () => {
  const c = centrala();
  const kanal = { typ: 'channel', rozmowa: '19:x@thread.tacv2;messageid=1' };
  await c.zTeams(wiadomosc('Rozmowa bez Kamila', kanal));
  assert.equal(doTeamsWyslane().length, 0);
  await c.zTeams(wzmianka(wiadomosc('<at>Kamil</at> zrób zestawienie', kanal)));
  assert.deepEqual(informacje(), [{ adres: `${SERWIS}v3/conversations/${encodeURIComponent(kanal.rozmowa)}/activities`, tekst: T.BEZ_KOMPUTERA_TEAMS }]);
  const r = await c.zTeams({ ...wiadomosc(''), type: 'invoke', name: 'adaptiveCard/action', value: { action: { verb: 'tak' } } });
  assert.equal((await r.json()).value, T.BEZ_KOMPUTERA_TEAMS);
});

test('plik z rozmowy prywatnej dochodzi do komputera z przepustką, którą centrala rozpoznaje', async () => {
  const c = centrala();
  const k = c.komputer(A);
  await sparuj(c, A);
  k.ws.wyslane = [];
  const adres = 'https://firma-my.sharepoint.com/raport?x=1';
  const plik = { contentType: 'application/vnd.microsoft.teams.file.download.info', name: 'raport.csv', content: { downloadUrl: adres } };
  assert.equal((await c.zTeams({ ...wiadomosc('Podsumuj'), attachments: [plik] })).status, 200);
  const [m] = k.ws.wyslane.filter((x) => x.dane).map((x) => JSON.parse(x.dane));
  const [z] = m.aktywnosc.attachments;
  assert.equal(z.content.downloadUrl, adres);
  const prosba = (przepustka) =>
    T.teams(new Request('https://centrala.test/teams/plik', { method: 'POST', body: JSON.stringify({ adres, przepustka }) }), c.env);
  assert.equal((await prosba(z.przepustka)).status, 503); // rozpoznana, ale centrala nie ma jeszcze certyfikatu
  assert.equal((await prosba('obca')).status, 403);
});

// --- język odpowiedzi ---------------------------------------------------------------------------------------------------
const EN = { locale: 'en-US', localTimezone: 'America/New_York' };
const klik = { type: 'invoke', name: 'adaptiveCard/action', value: { action: { verb: 'tak' } } };
const bezPolskiego = (t) => assert.doesNotMatch(t, /[ąćęłńóśźż„]|Kamil jest|komputer /i);

test('angielska osoba w Teams: każda odpowiedź przekaźnika po angielsku', async () => {
  const c = centrala();
  const teksty = [];
  const zbierz = async (a) => {
    siec = [];
    const r = await c.zTeams(a);
    teksty.push(a.type === 'invoke' ? (await r.json()).value : JSON.parse(doTeamsWyslane()[0].body).text);
  };
  await zbierz({ ...wiadomosc('hi'), ...EN }); // organizacja bez komputera
  await zbierz({ ...wiadomosc(''), ...EN, ...klik });
  await sparuj(c, A); // komputer wyłączony
  await zbierz({ ...wiadomosc('hi'), ...EN });
  await zbierz({ ...wiadomosc(''), ...EN, ...klik });
  await zbierz({ ...wiadomosc('Can you check the invoices?', { rozmowa: 'a:druga' }) }); // bez locale: słowa
  c.env.PRZEKAZNIK.get(A).sql("INSERT OR REPLACE INTO ustawienia (k, v) VALUES ('serwer', '1')");
  await zbierz({ ...wiadomosc('hi', { rozmowa: 'a:trzecia' }), entities: [{ type: 'clientInfo', locale: 'en-GB', timezone: 'Europe/London' }] });
  await zbierz({ ...wiadomosc(''), ...EN, ...klik });
  // Za duża dla przekaźnika (ponad 256 KB): wprost do pokoju, bo Worker sam odcina aktywność powyżej 200 KB.
  siec = [];
  await c.env.PRZEKAZNIK.get(A).odTeams('x'.repeat(300 * 1024), SERWIS, 'a:czwarta', T.prosbaZTeams({ ...wiadomosc('hi', { rozmowa: 'a:czwarta' }), ...EN }), true);
  teksty.push(JSON.parse(doTeamsWyslane()[0].body).text);
  assert.deepEqual(teksty, [
    T.BEZ_KOMPUTERA_TEAMS_EN,
    T.BEZ_KOMPUTERA_TEAMS_EN,
    P.WYLACZONY_TEAMS_EN,
    P.KLIK_WYLACZONY_EN,
    P.WYLACZONY_TEAMS_EN,
    P.WYLACZONY_SERWER_EN,
    P.KLIK_SERWER_EN,
    P.ZA_DUZA_EN,
  ]);
  teksty.forEach(bezPolskiego);
});

test('kliknięcie, na które komputer nie zdążył odpowiedzieć: potwierdzenie w języku osoby', async () => {
  const c = centrala();
  const komputer = { odTeamsInvoke: async () => null };
  c.rej.ustaw(TENANT, A);
  c.env.PRZEKAZNIK.get = () => komputer;
  const powiedzial = async (jezyk) => (await (await c.zTeams({ ...wiadomosc(''), ...klik, ...jezyk })).json()).value;
  assert.equal(await powiedzial(EN), T.PRZYJETE_EN);
  assert.equal(await powiedzial({ locale: 'pl-PL' }), T.PRZYJETE);
  assert.equal(await powiedzial({}), T.PRZYJETE); // bez języka: polski
});

test('angielskie Teams w Polsce: krótka wiadomość dostaje oba języki, polskie zdanie polski', async () => {
  const c = centrala();
  await sparuj(c, A);
  const wPolsce = { locale: 'en-US', localTimezone: 'Europe/Warsaw' };
  siec = [];
  await c.zTeams({ ...wiadomosc('ok'), ...wPolsce });
  await c.zTeams({ ...wiadomosc('Policz mi to jutro', { rozmowa: 'a:druga' }), ...wPolsce });
  assert.deepEqual(informacje().map((i) => i.tekst), [`${WYLACZONY_TEAMS}\n\n${P.WYLACZONY_TEAMS_EN}`, WYLACZONY_TEAMS]);
});
