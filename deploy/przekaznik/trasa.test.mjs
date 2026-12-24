// Trasa Slacka: czy zdarzenia z workspace'u trafiają do pokoju komputera, który pokazuje „Slack połączony”.
// Uruchom: node --test deploy/przekaznik/trasa.test.mjs
// Bez Cloudflare i bez Slacka: Durable Objects udaje SQLite z Node, a sieć to atrapa `fetch`. Tokeny są zmyślone.
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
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

const { Przekaznik } = await import('./przekaznik.js');
const { SlackRejestr, slack } = await import('./slack.js');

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

const TOKEN = 'xoxb-1-zmyslony-token-testowy';
const SEKRET = 'sekret-klienta';
const PODPIS = 'sekret-podpisu-testowy';
let doSlacka = [];
globalThis.fetch = async (adres, opcje = {}) => {
  const a = String(adres);
  if (a === 'https://slack.com/api/chat.postMessage') {
    doSlacka.push(JSON.parse(opcje.body));
    return Response.json({ ok: true });
  }
  if (a === 'https://slack.com/api/oauth.v2.access') {
    if (globalThis.zgodaSlacka) return globalThis.zgodaSlacka();
    return Response.json({ ok: true, access_token: TOKEN, team: { id: ZESPOL, name: 'Atest' }, authed_user: { id: globalThis.kto }, bot_user_id: BOT, app_id: 'A1' });
  }
  throw new Error(`nieoczekiwany adres ${a}`);
};
beforeEach(() => {
  doSlacka = [];
  globalThis.zgodaSlacka = null;
});

const A = 'a'.repeat(32);
const B = 'b'.repeat(32);
const S = '5'.repeat(32); // stary pokój: po próbnym podłączeniu albo reinstalacji nikt się z nim już nie łączy
const ZESPOL = 'T0ATEST';
const BOT = 'UKAMIL';
const ANIA = 'UANIA';
const MAREK = 'UMAREK';

function centrala() {
  const pokoje = new Map();
  const env = { SLACK_CLIENT_ID: '1.2', SLACK_CLIENT_SECRET: SEKRET, SLACK_SIGNING_SECRET: PODPIS };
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
  const pokoj = (n) => env.PRZEKAZNIK.get(n);
  /** Komputer łączy się ze swoim pokojem (jak slack_centrala.py) i daje token bota z właścicielem. */
  const polacz = async (n, osoba = ANIA, { token = true } = {}) => {
    const p = pokoj(n);
    const ws = gniazdo();
    const para = [ws, ws];
    const Prawdziwy = globalThis.Response;
    globalThis.WebSocketPair = function () {
      return para;
    };
    globalThis.Response = class extends Prawdziwy {
      constructor(cialo, init = {}) {
        super(cialo, init.status === 101 ? { status: 200 } : init);
        if (init.status === 101) Object.defineProperty(this, 'status', { value: 101 });
      }
    };
    try {
      const r = await p.fetch(new Request(`https://centrala.test/przekaznik/${n}?rola=komputer&token=${n}`));
      assert.equal(r.status, 101);
    } finally {
      globalThis.Response = Prawdziwy;
    }
    if (token) await p.webSocketMessage(ws, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, osoba, dane: TOKEN }));
    return ws;
  };
  /** Pokój, z którym komputer kiedyś się łączył i dał token, a teraz milczy od godziny. */
  const uspij = (ws) => ws.serializeAttachment({ od: Date.now() - 3600 * 1000 });
  const trasy = () => ({ zespol: rej.pobierz(ZESPOL), ania: rej.pobierzOsobe(ZESPOL, ANIA), marek: rej.pobierzOsobe(ZESPOL, MAREK) });
  const wynik = (ws) => ws.wyslane.filter((m) => m.typ === 'slack_trasa').at(-1);
  /** „Dodaj do Slacka” z pokoju `n` przez osobę `kto` aż do powrotu ze Slacka (/slack/oauth). */
  const zgoda = async (n, kto, tryb = 'zespol', { jezyk, status = 200 } = {}) => {
    globalThis.kto = kto;
    const jednorazowy = 'e'.repeat(32);
    const do_ = Math.floor(Date.now() / 1000) + 600;
    const podpis = createHmac('sha256', SEKRET).update(`stan|${n}|${jednorazowy}|${do_}|${tryb}`).digest('hex');
    const stan = `${n}.${jednorazowy}.${do_}.${tryb}.${podpis}`;
    const r = await slack(new Request(`https://centrala.test/slack/oauth?code=k&state=${stan}`, { headers: jezyk ? { 'accept-language': jezyk } : {} }), env);
    assert.equal(r.status, status);
    return r.text();
  };
  /** Wiadomość prywatna osoby do Kamila, z podpisem Slacka jak na /slack/zdarzenia. */
  const napisz = async (osoba = ANIA) => {
    const cialo = JSON.stringify({
      type: 'event_callback',
      team_id: ZESPOL,
      authorizations: [{ team_id: ZESPOL, user_id: BOT }],
      event: { type: 'message', channel: 'D0ROZMOWA', channel_type: 'im', user: osoba, text: 'halo', ts: `1766000000.${Date.now() % 1e6}` },
    });
    const ts = String(Math.floor(Date.now() / 1000));
    const podpis = `v0=${createHmac('sha256', PODPIS).update(`v0:${ts}:${cialo}`).digest('hex')}`;
    await slack(
      new Request('https://centrala.test/slack/zdarzenia', {
        method: 'POST',
        headers: { 'content-type': 'application/json', 'x-slack-request-timestamp': ts, 'x-slack-signature': podpis },
        body: cialo,
      }),
      env,
    );
  };
  /** Powrót ze Slacka bez zgody; `podpis` pozwala podrobić stan. */
  const odmowa = async (n, blad, podpis) => {
    const kod = 'e'.repeat(32);
    const do_ = Math.floor(Date.now() / 1000) + 600;
    const dobry = createHmac('sha256', SEKRET).update(`stan|${n}|${kod}|${do_}|zespol`).digest('hex');
    return slack(new Request(`https://centrala.test/slack/oauth?error=${blad}&state=${n}.${kod}.${do_}.zespol.${podpis || dobry}`), env);
  };
  return { env, odmowa, rej, pokoj, polacz, uspij, trasy, wynik, zgoda, napisz };
}

test('rejestr wskazuje pokój tego komputera: aplikacja słyszy „tutaj”, a zgoda zostaje zapisana na później', async () => {
  const c = centrala();
  c.rej.ustaw(ZESPOL, A);
  c.rej.ustawOsobe(ZESPOL, ANIA, A);
  const ws = await c.polacz(A);
  assert.deepEqual(c.wynik(ws), { typ: 'slack_trasa', zespol: ZESPOL, tutaj: true, zespol_tutaj: true, przejeto: false });
  assert.deepEqual(c.pokoj(A).zgodaSlacka(), { zespol: ZESPOL, osoba: ANIA, tryb: 'zespol' });
});

test('trasa została w starym pokoju bez komputera: pokój ze zgodą tej osoby sam ją odzyskuje i „wyłączony” znika', async () => {
  const c = centrala();
  await c.zgoda(A, ANIA); // właścicielka podłączyła Slacka z tego komputera
  c.uspij(await c.polacz(S)); // potem próbnie z innego katalogu danych, który już nie działa
  await c.zgoda(S, ANIA);
  assert.deepEqual(c.trasy(), { zespol: S, ania: S, marek: null });
  await c.napisz();
  assert.equal(doSlacka.length, 1); // dziś: „Kamil jest teraz wyłączony”, choć jej komputer działa

  const ws = await c.polacz(A);
  assert.deepEqual(c.wynik(ws), { typ: 'slack_trasa', zespol: ZESPOL, tutaj: true, zespol_tutaj: true, przejeto: true });
  assert.deepEqual(c.trasy(), { zespol: A, ania: A, marek: null });
  await c.napisz();
  assert.equal(doSlacka.length, 1); // nic więcej: zdarzenie poszło do włączonego komputera
  assert.equal(ws.wyslane.filter((m) => m.typ === 'wiadomosc' && m.od === 'slack').length, 2); // instalacja z kolejki i „halo”
});

test('bez zgody z tego pokoju (instalacja sprzed poprawki) nic się nie zmienia, ale aplikacja wie, że zdarzenia idą gdzie indziej', async () => {
  const c = centrala();
  c.rej.ustaw(ZESPOL, S);
  c.rej.ustawOsobe(ZESPOL, ANIA, S);
  c.uspij(await c.polacz(S));
  const ws = await c.polacz(A);
  assert.deepEqual(c.wynik(ws), { typ: 'slack_trasa', zespol: ZESPOL, tutaj: false, zespol_tutaj: false, przejeto: false });
  assert.deepEqual(c.trasy(), { zespol: S, ania: S, marek: null });
});

test('drugi włączony komputer tej samej osoby nie zabiera trasy; ten, który ją stracił przez nową zgodę, od razu o tym wie', async () => {
  const c = centrala();
  await c.zgoda(A, ANIA);
  const wsA = await c.polacz(A);
  assert.equal(c.wynik(wsA).tutaj, true);
  const wsB = await c.polacz(B);
  await c.zgoda(B, ANIA); // „Dodaj do Slacka” na drugim komputerze: trasa idzie tam
  assert.deepEqual(c.trasy(), { zespol: B, ania: B, marek: null });
  assert.deepEqual(c.wynik(wsA), { typ: 'slack_trasa', zespol: ZESPOL, tutaj: false, zespol_tutaj: false, przejeto: false });
  // A łączy się ponownie, B dalej działa: A nie zabiera trasy z powrotem.
  const wsA2 = await c.polacz(A);
  assert.equal(c.wynik(wsA2).tutaj, false);
  assert.deepEqual(c.trasy(), { zespol: B, ania: B, marek: null });
  // B po przyjęciu instalacji daje token bota jeszcze raz (slack_centrala.py) i słyszy „tutaj”.
  await c.pokoj(B).webSocketMessage(wsB, JSON.stringify({ typ: 'slack_token', zespol: ZESPOL, bot: BOT, osoba: ANIA, dane: TOKEN }));
  assert.equal(c.wynik(wsB).tutaj, true);
});

test('kolega odzyskuje tylko swoją trasę, nigdy trasy zespołu ani cudzej', async () => {
  const c = centrala();
  await c.zgoda(A, ANIA);
  c.uspij(await c.polacz(A, ANIA)); // komputer właścicielki śpi
  await c.zgoda(B, MAREK); // Marek dołącza: tryb osoby, bo workspace ma już właścicielkę
  c.uspij(await c.polacz(S, MAREK));
  await c.zgoda(S, MAREK); // Marek próbnie z innego katalogu danych
  assert.deepEqual(c.trasy(), { zespol: A, ania: A, marek: S });

  const ws = await c.polacz(B, MAREK);
  assert.deepEqual(c.wynik(ws), { typ: 'slack_trasa', zespol: ZESPOL, tutaj: true, zespol_tutaj: false, przejeto: true });
  assert.deepEqual(c.trasy(), { zespol: A, ania: A, marek: B });
  // Komputer Marka twierdzi, że jest Anią: bez jej zgody z tego pokoju nic nie przejmie.
  const podszyty = await c.polacz(B, ANIA);
  assert.equal(c.wynik(podszyty).przejeto, false);
  assert.deepEqual(c.trasy(), { zespol: A, ania: A, marek: B });
});

test('komputer może zapytać o trasę jeszcze raz; starsza aplikacja bez właściciela w tokenie dostaje tylko stan', async () => {
  const c = centrala();
  c.rej.ustaw(ZESPOL, S);
  const ws = await c.polacz(A, '');
  assert.deepEqual(c.wynik(ws), { typ: 'slack_trasa', zespol: ZESPOL, tutaj: false, zespol_tutaj: false, przejeto: false });
  c.rej.ustaw(ZESPOL, A);
  await c.pokoj(A).webSocketMessage(ws, JSON.stringify({ typ: 'slack_trasa', dane: '' }));
  assert.equal(c.wynik(ws).tutaj, true);
});

test('„Anuluj” w Slacku: okno aplikacji dowiaduje się od razu, podrobiony stan nic nie wysyła', async () => {
  const c = centrala();
  const ws = await c.polacz(A, ANIA, { token: false });
  const przerwane = () => ws.wyslane.filter((m) => m.od === 'slack').map((m) => JSON.parse(m.dane));
  assert.match(await (await c.odmowa(A, 'access_denied', '0'.repeat(64))).text(), /Nie dodano Kamila/);
  assert.deepEqual(przerwane(), []);
  assert.match(await (await c.odmowa(A, 'access_denied')).text(), /Nie dodano Kamila/);
  assert.match(await (await c.odmowa(A, 'app_not_approved')).text(), /zgoda administratora/);
  await c.odmowa(A, 'server_error');
  assert.deepEqual(przerwane().map((d) => [d.typ, d.jednorazowy, d.powod]), [
    ['instalacja_przerwana', 'e'.repeat(32), 'anulowane'],
    ['instalacja_przerwana', 'e'.repeat(32), 'zgoda_admina'],
    ['instalacja_przerwana', 'e'.repeat(32), 'blad'],
  ]);
  assert.deepEqual(c.trasy(), { zespol: null, ania: null, marek: null }); // bez zgody trasa się nie zmienia
});

test('po „Zezwól” rozmowa z Kamilem otwiera się sama, w języku przeglądarki i bez komend do wpisania', async () => {
  const c = centrala();
  await c.polacz(A, ANIA, { token: false });
  const adres = 'https://slack.com/app_redirect?app=A1&#38;team=T0ATEST';
  const pl = await c.zgoda(A, ANIA, 'zespol', { jezyk: 'pl-PL,pl;q=0.9,en;q=0.8' });
  assert.match(pl, /<html lang="pl">.*Kamil jest w Slacku.*<b>Atest<\/b>.*Otwórz Slacka/s);
  assert.ok(pl.includes(`<meta http-equiv="refresh" content="3;url=${adres}">`) && pl.includes(`href="${adres}"`));
  const en = await c.zgoda(A, ANIA, 'zespol', { jezyk: 'en-US,en;q=0.9' });
  assert.match(en, /<html lang="en">.*Kamil is in Slack.*<b>Atest<\/b>.*Open Slack/s);
  assert.match(await c.zgoda(B, MAREK, 'osoba', { jezyk: 'de-DE' }), /works for you, on your own AI account/);
  assert.match(await c.zgoda(B, MAREK, 'osoba'), /pracuje teraz dla Ciebie, na Twoim koncie AI/);
  for (const s of [pl, en]) assert.doesNotMatch(s, /\/invite|<code>/);
});

test('nazwa workspace nie wstawi niczego do strony', async () => {
  const c = centrala();
  await c.polacz(A, ANIA, { token: false });
  globalThis.zgodaSlacka = () =>
    Response.json({ ok: true, access_token: TOKEN, team: { id: ZESPOL, name: '<img src=x>' }, authed_user: { id: ANIA }, bot_user_id: BOT, app_id: 'A1' });
  const s = await c.zgoda(A, ANIA);
  assert.ok(!s.includes('<img') && s.includes('&#60;img'));
});

test('każda strona bez dodania ma następny krok w obu językach', async () => {
  const c = centrala();
  const ws = await c.polacz(A, ANIA, { token: false });
  const strona = async (adres, jezyk, env = c.env) => {
    const r = await slack(new Request(`https://centrala.test${adres}`, { headers: { 'accept-language': jezyk } }), env);
    return [r.status, await r.text()];
  };
  for (const [adres, status, pl, en] of [
    ['/slack/dodaj', 400, /Otwórz z aplikacji/, /Start from the app/],
    ['/slack/oauth?code=k&state=stare', 400, /Link wygasł/, /This link has expired/],
    ['/slack/oauth?error=access_denied', 200, /Nie dodano Kamila/, /Kamil wasn’t added/],
    ['/slack/oauth?error=app_not_approved', 200, /Potrzebna zgoda administratora/, /An admin needs to approve this/],
    ['/slack/oauth?error=server_error', 502, /Slack odmówił/, /Slack said no/],
  ]) {
    for (const [jezyk, wzor, przycisk] of [['pl', pl, 'Otwórz OpenKamil'], ['en-GB', en, 'Open OpenKamil']]) {
      const [s, tekst] = await strona(adres, jezyk);
      assert.equal(s, status);
      assert.match(tekst, wzor);
      assert.ok(tekst.includes(`<a class="btn" href="openkamil://otworz">${przycisk}</a>`), adres);
    }
  }
  assert.deepEqual((await strona('/slack/dodaj', 'en', {}))[0], 503);

  // Slack nie odpowiada: strona z następnym krokiem zamiast błędu serwera, a okno aplikacji przestaje czekać.
  const przerwane = () => ws.wyslane.filter((m) => m.od === 'slack').length;
  globalThis.zgodaSlacka = () => Promise.reject(new Error('sieć'));
  assert.match(await c.zgoda(A, ANIA, 'zespol', { status: 502 }), /Slack odmówił/);
  assert.equal(przerwane(), 1);
  // Odświeżona strona powrotu to nie błąd: Kamil już jest w Slacku i okno aplikacji nie słyszy o przerwaniu.
  globalThis.zgodaSlacka = () => Response.json({ ok: false, error: 'code_already_used' });
  assert.match(await c.zgoda(A, ANIA), /Ten krok jest już zrobiony/);
  assert.equal(przerwane(), 1);
});
