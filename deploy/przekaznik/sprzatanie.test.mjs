// Kolejka znika po terminie sama, stare pokoje dają się raz obudzić, a cudza zmieniona wiadomość z Teams nie czeka.
// Uruchom: node --test deploy/przekaznik/sprzatanie.test.mjs
// Bez Cloudflare: Durable Objects udaje SQLite z Node. Klucze i tokeny są zmyślone.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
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
globalThis.WebSocketPair = class {
  constructor() {
    this[0] = gniazdo();
    this[1] = gniazdo();
  }
};
// Odpowiedź 101 z gniazdem zna tylko Cloudflare; Node przyjmuje statusy od 200.
const Zwykla = globalThis.Response;
globalThis.Response = class extends Zwykla {
  constructor(tresc, o = {}) {
    super(tresc, o.status === 101 ? { status: 200 } : o);
    if (o.webSocket) this.ws = o.webSocket;
  }
};

const { Przekaznik, przekaznik } = await import('./przekaznik.js');
const { obiektyZDanymi, obudz } = await import('./obudz_pokoje.mjs');
const { prosbaZTeams, zmianaZTeams } = await import('./teams.js').then((m) => ({ zmianaZTeams: () => null, ...m }));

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

const DZIEN = 24 * 3600 * 1000;
const TOKEN = 't'.repeat(40);
const KLUCZ = 'k'.repeat(40);
const TAJNE = 'treść, której nikt poza Kamilem nie czyta';
const nr = (nazwa) => createHash('sha256').update(nazwa).digest('hex');
let teraz = 1_800_000_000_000;
Date.now = () => teraz;

/** Obiekty jak w Cloudflare: dane i budzik zostają na dysku, a obiekt w pamięci można uśpić. */
function chmura() {
  const dyski = new Map();
  const wPamieci = new Map();
  const wyslane = [];
  globalThis.fetch = async (adres, o) => {
    wyslane.push([String(adres), o]);
    return Response.json({ ok: true });
  };
  const env = { SPRZATANIE_KLUCZ: KLUCZ };
  const numer = (id, name) => ({ id, name, equals: (x) => x.id === id, toString: () => id });
  const przestrzen = (eu) => ({
    idFromName: (n) => numer(nr(`${eu}${n}`), n),
    idFromString: (id) => {
      if (!dyski.has(id)) throw new Error('obcy numer');
      return numer(id, undefined); // tak mówi dokumentacja: po numerze obiekt nie zna swojej nazwy
    },
    jurisdiction: () => przestrzen('eu:'),
    get: (id) => obiekt(id),
  });
  function obiekt(id) {
    if (!dyski.has(id.id)) dyski.set(id.id, { db: new DatabaseSync(':memory:'), budzik: null, gniazda: [] });
    const d = dyski.get(id.id);
    const czeka = { od: null };
    if (!wPamieci.has(id.id)) {
      const ctx = {
        id,
        storage: {
          getAlarm: async () => d.budzik,
          setAlarm: async (t) => {
            d.budzik = t;
          },
          deleteAll: async () => {
            d.db = new DatabaseSync(':memory:');
            d.budzik = null;
          },
          sql: {
            exec: (q, ...p) => {
              const w = d.db.prepare(q).all(...p);
              return { toArray: () => w };
            },
          },
        },
        blockConcurrencyWhile: (f) => {
          czeka.od = f();
        },
        setWebSocketAutoResponse: () => {},
        acceptWebSocket: (ws, tagi) => d.gniazda.push([ws, tagi]),
        getWebSockets: (tag) => d.gniazda.filter(([w, t]) => w.readyState === 1 && t.includes(tag)).map(([w]) => w),
        getTags: (ws) => d.gniazda.find(([w]) => w === ws)?.[1] || [],
        getWebSocketAutoResponseTimestamp: () => null,
      };
      const o = new Przekaznik(ctx, env);
      wPamieci.set(id.id, { o, gotowy: czeka.od });
    }
    const { o, gotowy } = wPamieci.get(id.id);
    return new Proxy(o, { get: (cel, k) => (typeof cel[k] === 'function' ? async (...a) => (await gotowy, cel[k](...a)) : k === 'then' ? undefined : cel[k]) });
  }
  env.PRZEKAZNIK = przestrzen('');
  return {
    env,
    dyski,
    wyslane,
    uspij: () => wPamieci.clear(),
    pokoj: (p, eu = true) => (eu ? env.PRZEKAZNIK.jurisdiction('eu') : env.PRZEKAZNIK).get(numer(nr(`${eu ? 'eu:' : ''}${p}`), p)),
    sql: (p, q, eu = true) => dyski.get(nr(`${eu ? 'eu:' : ''}${p}`)).db.prepare(q).all(),
    dysk: (p, eu = true) => dyski.get(nr(`${eu ? 'eu:' : ''}${p}`)),
    /** Czas płynie: budziki dzwonią w swojej chwili, w uśpionym obiekcie i bez znajomości nazwy. */
    async minelo(ms) {
      const koniec = teraz + ms;
      for (;;) {
        const [id, d] = [...dyski].filter(([, x]) => x.budzik !== null && x.budzik <= koniec).sort((a, b) => a[1].budzik - b[1].budzik)[0] || [];
        if (!id) break;
        teraz = Math.max(teraz, d.budzik);
        d.budzik = null;
        wPamieci.delete(id);
        await obiekt(numer(id, undefined)).alarm();
      }
      teraz = koniec;
    },
    /** Połączenie takie, jakie robi aplikacja 1798013162. */
    async polacz(p) {
      const r = await przekaznik(
        new Request(`https://x/przekaznik/${p}?rola=komputer&token=${TOKEN}&umie=polecenia`, { headers: { upgrade: 'websocket' } }),
        env,
      );
      assert.ok(r.ok, await r.clone().text());
      return this.dysk(p).gniazda.at(-1)[0];
    },
    async rozlacz(p) {
      for (const [ws] of this.dysk(p).gniazda) ws.close();
      this.uspij();
    },
    sprzatanie: (obiekty, klucz = KLUCZ) =>
      przekaznik(
        new Request('https://x/przekaznik/sprzatanie', { method: 'POST', headers: { authorization: `Bearer ${klucz}` }, body: JSON.stringify({ obiekty }) }),
        env,
      ),
  };
}

/** Kolejka zostawiona przez przekaźnik bez budzika: tabele i wiersze są, budzika nie ma. */
async function staryPokoj(c, p, eu = true) {
  const o = c.pokoj(p, eu);
  await o.odloz('komputer', 'zaczep', TAJNE);
  c.sql(p, "INSERT INTO ustawienia (k, v) VALUES ('pokoj', '" + p + "')", eu);
  c.sql(p, `INSERT INTO ustawienia (k, v) VALUES ('token', '${createHash('sha256').update(TOKEN).digest('hex')}')`, eu);
  c.sql(p, 'DELETE FROM skrzynka', eu);
  for (const [prosba, wiek] of [[0, 4], [0, 2], [1, 31], [1, 20]]) {
    c.sql(p, `INSERT INTO skrzynka (do_kogo, od, dane, czas, prosba, watek) VALUES ('komputer', '${prosba ? 'slack' : 'zaczep'}', '${TAJNE} ${prosba}/${wiek}', ${teraz - wiek * DZIEN}, ${prosba}, '${prosba ? 'slack:D1' : ''}')`, eu);
  }
  c.dysk(p, eu).budzik = null;
  c.uspij();
}
const kolejka = (c, p, eu = true) => c.sql(p, 'SELECT dane FROM skrzynka ORDER BY id', eu).map((w) => w.dane.slice(TAJNE.length + 1));
const A = 'a'.repeat(32);
const B = 'b'.repeat(32);

test('komputer nie wraca: zwykłe zdarzenie znika po 3 dniach, prośba po 30', async () => {
  const c = chmura();
  await c.polacz(A);
  await c.rozlacz(A);
  await c.pokoj(A).odloz('komputer', 'zaczep', TAJNE);
  await c.pokoj(A).odloz('komputer', 'slack', TAJNE, 'slack:D1');
  const ile = () => c.sql(A, 'SELECT prosba FROM skrzynka').map((w) => w.prosba);
  await c.minelo(3 * DZIEN - 60000);
  assert.deepEqual(ile(), [0, 1]);
  await c.minelo(2 * 60000);
  assert.deepEqual(ile(), [1]);
  await c.minelo(27 * DZIEN - 3 * 60000);
  assert.deepEqual(ile(), [1]);
  await c.minelo(3 * 60000);
  assert.deepEqual(ile(), []);
  assert.equal(c.dysk(A).budzik, null); // pusta kolejka nikogo już nie budzi
});

test('stary pokój bez budzika: obudzony raz kasuje tylko to, co po terminie, resztę potem budzik', async () => {
  const c = chmura();
  await staryPokoj(c, A);
  const przed = c.wyslane.length;
  const r = await c.sprzatanie([nr(`eu:${A}`)]);
  const tekst = await r.text();
  assert.deepEqual(JSON.parse(tekst), { obiekty: 1, pokoje: 1, skasowane: 2, czeka: 2, bez_budzika: 0, bledy: 0 });
  assert.ok(!tekst.includes('treść'));
  assert.deepEqual(kolejka(c, A), ['0/2', '1/20']);
  assert.equal(c.wyslane.length, przed); // nic do ludzi
  assert.deepEqual((await (await c.sprzatanie([nr(`eu:${A}`)])).json()).skasowane, 0); // drugi raz: już czysto
  await c.minelo(2 * DZIEN);
  assert.deepEqual(kolejka(c, A), ['1/20']);
  await c.minelo(9 * DZIEN);
  assert.deepEqual(kolejka(c, A), []);
});

test('obudzony pokój oddaje komputerowi wszystko, co było w terminie', async () => {
  const c = chmura();
  await staryPokoj(c, A);
  await c.sprzatanie([nr(`eu:${A}`)]);
  const ws = await c.polacz(A);
  const dostal = ws.wyslane.filter((m) => m.typ === 'wiadomosc');
  assert.deepEqual(dostal.map((m) => [m.od, m.dane.slice(TAJNE.length + 1), m.z_kolejki]), [['zaczep', '0/2', true], ['slack', '1/20', true]]);
  assert.deepEqual([...new Set(ws.wyslane.map((m) => m.typ))], ['wiadomosc']); // starsza aplikacja nie dostaje nic nowego
  assert.deepEqual(kolejka(c, A), []);
});

test('pokój sprzed UE obudzony po numerze nadal oddaje dane pokojowi w UE', async () => {
  const c = chmura();
  await staryPokoj(c, A, false);
  assert.equal((await (await c.sprzatanie([nr(A)])).json()).skasowane, 2);
  // Stary obiekt jest jeszcze w pamięci i nie zna swojej nazwy, a komputer właśnie wraca.
  const ws = await c.polacz(A);
  assert.deepEqual(ws.wyslane.filter((m) => m.typ === 'wiadomosc').map((m) => m.dane.slice(TAJNE.length + 1)), ['0/2', '1/20']);
  assert.equal(c.sql(A, "SELECT COUNT(*) AS n FROM sqlite_master WHERE name = 'skrzynka'", false)[0].n, 0);
});

test('budzenie nie zakłada pokoi, a obcy numer to tylko błąd w liczniku', async () => {
  const c = chmura();
  await c.pokoj('limity:0').policzLimit('x', 1000, 5);
  c.uspij();
  const o = await (await c.sprzatanie([nr('eu:limity:0'), 'f'.repeat(64)])).json();
  assert.deepEqual(o, { obiekty: 2, pokoje: 0, skasowane: 0, czeka: 0, bez_budzika: 0, bledy: 1 });
  assert.equal(c.sql('limity:0', "SELECT COUNT(*) AS n FROM sqlite_master WHERE name = 'skrzynka'")[0].n, 0);
});

test('budzenie bez właściwego klucza wygląda jak nieistniejący adres', async () => {
  const c = chmura();
  await staryPokoj(c, A);
  assert.equal((await c.sprzatanie([nr(`eu:${A}`)], 'z'.repeat(40))).status, 404);
  assert.equal((await przekaznik(new Request('https://x/przekaznik/sprzatanie'), c.env)).status, 404);
  for (const k of [undefined, '', 'krotki']) {
    c.env.SPRZATANIE_KLUCZ = k;
    assert.equal((await c.sprzatanie([nr(`eu:${A}`)], k || '')).status, 404);
  }
  assert.equal(kolejka(c, A).length, 4);
  c.env.SPRZATANIE_KLUCZ = KLUCZ;
  assert.equal((await c.sprzatanie(['../x'])).status, 400);
  assert.equal((await c.sprzatanie(Array(101).fill('0'.repeat(64)))).status, 400);
});

test('skrypt: lista ze stronami, tylko nasza klasa i tylko obiekty z danymi, wynik to liczby', async () => {
  const adresy = [];
  const paczki = [];
  const numery = Array.from({ length: 150 }, (_, i) => nr(`o${i}`));
  globalThis.fetch = async (adres, o) => {
    adresy.push(adres);
    if (o.method === 'POST') {
      paczki.push(JSON.parse(o.body).obiekty.length);
      return Response.json({ obiekty: paczki.at(-1), pokoje: 1, skasowane: 2, czeka: 3, bez_budzika: 0, bledy: 0 });
    }
    const ok = (result, cursor) => Response.json({ success: true, errors: [], result, result_info: { cursor } });
    if (adres.endsWith('/accounts')) return ok([{ id: 'konto' }]);
    if (adres.includes('namespaces?')) return ok([{ id: 'inne', script: 'openkamil-podglad', class: 'SlackRejestr' }, { id: 'nasze', script: 'openkamil-podglad', class: 'Przekaznik' }]);
    if (adres.includes('cursor=dalej')) return ok(numery.slice(100).map((id) => ({ id, hasStoredData: true })), '');
    return ok([...numery.slice(0, 100).map((id) => ({ id, hasStoredData: true })), { id: nr('pusty'), hasStoredData: false }], 'dalej');
  };
  const w = await obiektyZDanymi('token');
  assert.deepEqual(w, { wszystkie: 151, numery });
  assert.ok(adresy.filter((a) => a.includes('/objects')).every((a) => a.includes('/namespaces/nasze/')));
  assert.deepEqual(await obudz(w.numery, KLUCZ, 'https://x'), { obiekty: 150, pokoje: 2, skasowane: 4, czeka: 6, bez_budzika: 0, bledy: 0 });
  assert.deepEqual(paczki, [100, 50]);
});

// --- Teams: zmieniona wiadomość ---
const BOT = '28:bot';
const aktywnosc = (o = {}) => ({
  type: 'message',
  id: '1',
  text: TAJNE,
  from: { id: '29:ania' },
  recipient: { id: BOT },
  conversation: { id: '19:kanal@thread.tacv2;messageid=1', conversationType: 'channel' },
  ...o,
});
const WZMIANKA = { entities: [{ type: 'mention', mentioned: { id: BOT } }] };
const PRYWATNA = { conversation: { id: 'a:ania', conversationType: 'personal' } };
const doTeams = (c, a) =>
  c.pokoj(B).odTeams(JSON.stringify({ typ: 'aktywnosc', aktywnosc: a }), 'https://smba.trafficmanager.net/emea/', a.conversation.id.split(';')[0], prosbaZTeams(a), a.type === 'message', zmianaZTeams(a));
async function teamsWylaczony() {
  const c = chmura();
  await c.polacz(B);
  await c.rozlacz(B);
  return c;
}
const wKolejceTeams = (c) => c.sql(B, 'SELECT dane, prosba FROM skrzynka ORDER BY id').map((w) => [JSON.parse(w.dane).aktywnosc.type, JSON.parse(w.dane).aktywnosc.text, w.prosba]);

test('Teams: zmieniona cudza wiadomość nie zostawia treści w przekaźniku', async () => {
  const c = await teamsWylaczony();
  for (const conversationType of ['channel', 'groupChat']) {
    await doTeams(c, aktywnosc({ conversation: { id: '19:x@thread.v2', conversationType } }));
    await doTeams(c, aktywnosc({ type: 'messageUpdate', conversation: { id: '19:x@thread.v2', conversationType } }));
  }
  await doTeams(c, aktywnosc({ type: 'messageUpdate', from: { id: BOT }, ...PRYWATNA })); // własna poprawka Kamila
  assert.deepEqual(wKolejceTeams(c), []);
});

test('Teams: zmieniona wiadomość do Kamila czeka jak prośba, tylko w ostatniej wersji', async () => {
  const c = await teamsWylaczony();
  await doTeams(c, aktywnosc(PRYWATNA));
  for (let i = 0; i < 30; i += 1) await doTeams(c, aktywnosc({ type: 'messageUpdate', text: `wersja ${i}`, ...PRYWATNA }));
  assert.deepEqual(wKolejceTeams(c), [['message', TAJNE, 1], ['messageUpdate', 'wersja 29', 1]]);
  await c.minelo(10 * DZIEN);
  assert.equal(wKolejceTeams(c).length, 2); // poprawka nie znika przed prośbą, bo Kamil zrobiłby starą wersję
});

test('Teams: poprawka bez wzmianki czeka, gdy prośba, którą poprawia, jeszcze tu leży', async () => {
  const c = await teamsWylaczony();
  await doTeams(c, aktywnosc(WZMIANKA));
  await doTeams(c, aktywnosc({ type: 'messageUpdate', text: 'jednak nie' }));
  await doTeams(c, aktywnosc({ type: 'messageUpdate', id: '2', text: 'inna osoba w tym wątku' }));
  assert.deepEqual(wKolejceTeams(c), [['message', TAJNE, 1], ['messageUpdate', 'jednak nie', 1]]);
});

test('Teams: włączony komputer dostaje każdą zmianę jak dotąd, a usunięcia i instalacje czekają', async () => {
  const c = await teamsWylaczony();
  const ws = await c.polacz(B);
  await doTeams(c, aktywnosc({ type: 'messageUpdate' }));
  assert.equal(ws.wyslane.filter((m) => m.od === 'teams').length, 1);
  await c.rozlacz(B);
  await doTeams(c, aktywnosc({ type: 'messageDelete', text: undefined }));
  await doTeams(c, aktywnosc({ type: 'installationUpdate', action: 'add', text: undefined, ...PRYWATNA }));
  assert.deepEqual(wKolejceTeams(c).map((w) => w[0]), ['messageDelete', 'installationUpdate']);
});
