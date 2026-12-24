// Limity przekaźnika (nowe pokoje na adres IP, połączenia na pokój, kody Teams) i przeniesienie obiektów do UE.
// Uruchom: node --test deploy/przekaznik/limity.test.mjs
// Bez Cloudflare: Durable Objects udaje SQLite z Node, a jurysdykcja to osobna mapa obiektów.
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
// Prawdziwy Response nie przyjmie statusu 101 (WebSocket), więc odpowiedzi to prosta atrapa ze statusem i nagłówkami.
globalThis.Response = class {
  constructor(tresc, init = {}) {
    this.status = init.status ?? 200;
    this.webSocket = init.webSocket ?? null;
    this.headers = new Headers(init.headers);
    this.tresc = tresc == null ? '' : String(tresc);
  }
  async text() {
    return this.tresc;
  }
};
globalThis.WebSocketPair = class {
  constructor() {
    this[0] = gniazdo();
    this[1] = gniazdo();
    this[0].druga = this[1]; // klient widzi zamknięcie od serwera
    this[1].druga = this[0];
  }
};
/** Kod, którym przekaźnik zamknął połączenie (odmowa telefonu przychodzi jako 101 i od razu zamknięcie). */
const zamkniecie = (r) => r.webSocket?.druga?.zamkniete ?? null;

const P = await import('./przekaznik.js');
const S = await import('./slack.js');
const T = await import('./teams.js');
const { adresIp, policz } = await import('./limity.js');

function gniazdo() {
  return {
    readyState: 1,
    wyslane: [],
    send(x) {
      this.wyslane.push(x);
    },
    zamkniete: null,
    accept() {
      this.przyjete = true;
    },
    close(kod, powod) {
      this.zamkniete ??= { kod, powod };
    },
    serializeAttachment(a) {
      this.a = a;
    },
    deserializeAttachment() {
      return this.a;
    },
  };
}

/** Identyfikator jak w Cloudflare: nazwa, jurysdykcja i porównanie. */
const ident = (nazwa, jurysdykcja) => ({
  name: nazwa,
  jurisdiction: jurysdykcja,
  equals: (inny) => inny.name === nazwa && inny.jurisdiction === jurysdykcja,
});

function ctx(id, db = new DatabaseSync(':memory:')) {
  const gniazda = [];
  const c = {
    id,
    db,
    storage: {
      sql: {
        exec: (q, ...p) => {
          const wiersze = db.prepare(q).all(...p);
          return { toArray: () => wiersze };
        },
      },
      deleteAll: async () => {
        for (const { name } of db.prepare("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").all()) {
          db.exec(`DROP TABLE ${name}`);
        }
      },
    },
    // Jak w Cloudflare: zanim konstruktor skończy (przeniesienie do UE), obiekt nie przyjmuje wywołań (patrz przestrzen).
    blockConcurrencyWhile: (f) => {
      c.czeka = Promise.resolve(f()).then(() => {
        c.gotowe = true;
      });
    },
    setWebSocketAutoResponse: () => {},
    acceptWebSocket: (ws, tagi) => gniazda.push([ws, tagi]),
    getWebSockets: (tag) => gniazda.filter(([, t]) => t.includes(tag)).map(([w]) => w),
    getTags: (ws) => gniazda.find(([w]) => w === ws)?.[1] || [],
    getWebSocketAutoResponseTimestamp: () => null,
  };
  return c;
}

/** Przestrzeń obiektów jednej klasy: stare obiekty (bez jurysdykcji) i obiekty w UE, każde z własną bazą. */
function przestrzen(Klasa, env, bazy = new Map()) {
  const obiekty = new Map();
  const ns = (jurysdykcja) => ({
    jurisdiction: (j) => ns(j),
    idFromName: (n) => ident(n, jurysdykcja),
    get(id) {
      const k = `${id.jurisdiction || '-'}/${id.name}`;
      if (!obiekty.has(k)) {
        if (!bazy.has(k)) bazy.set(k, new DatabaseSync(':memory:'));
        const c = ctx(id, bazy.get(k));
        const o = new Klasa(c, env);
        // Wywołanie przed końcem konstruktora czeka na niego (jak blockConcurrencyWhile w Cloudflare).
        obiekty.set(
          k,
          new Proxy(o, {
            get(cel, nazwa) {
              const v = cel[nazwa];
              if (typeof v !== 'function' || c.gotowe) return typeof v === 'function' ? v.bind(cel) : v;
              return async (...a) => {
                await c.czeka;
                return v.apply(cel, a);
              };
            },
          }),
        );
      }
      return obiekty.get(k);
    },
    zapomnij: () => obiekty.clear(), // jak restart obiektów po wdrożeniu (dane w bazach zostają)
    bazy,
  });
  return ns(undefined);
}

function tabele(db) {
  return db
    .prepare("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")
    .all()
    .map((w) => w.name);
}

const pokoj = (i) => i.toString(16).padStart(32, '0');
const TOKEN = 't'.repeat(40);

function centrala() {
  const env = { TEAMS_APP_ID: 'app', TEAMS_APP_PASSWORD: 'haslo', SLACK_CLIENT_ID: '1.2', SLACK_CLIENT_SECRET: 's', SLACK_SIGNING_SECRET: 'p' };
  env.PRZEKAZNIK = przestrzen(P.Przekaznik, env);
  env.SLACK_REJESTR = przestrzen(S.SlackRejestr, env);
  env.TEAMS_REJESTR = przestrzen(T.TeamsRejestr, env);
  return env;
}

async function polacz(env, nr, { ip = '203.0.113.7', rola = 'komputer', token = TOKEN, urz = '0'.repeat(16) } = {}) {
  const q = rola === 'komputer' ? `rola=komputer&token=${token}` : `rola=telefon&urzadzenie=${urz}`;
  const req = new Request(`https://openkamil.com/przekaznik/${pokoj(nr)}?${q}`, {
    headers: { upgrade: 'websocket', 'cf-connecting-ip': ip },
  });
  return P.przekaznik(req, env);
}

const bazaPokoju = (env, nr, j = 'eu') => env.PRZEKAZNIK.bazy.get(`${j}/${pokoj(nr)}`);

// --- limity -------------------------------------------------------------------------------------------------------------
test('licznik: stałe okno, po przekroczeniu mówi, ile sekund czekać, a po oknie liczy od nowa', () => {
  const db = new DatabaseSync(':memory:');
  const sql = {
    exec: (q, ...p) => {
      const w = db.prepare(q).all(...p);
      return { toArray: () => w };
    },
  };
  const t0 = 1_000_000;
  for (let i = 0; i < 3; i++) assert.equal(policz(sql, 'k', 60_000, 3, t0 + i), 0);
  assert.equal(policz(sql, 'k', 60_000, 3, t0 + 30_000), 30);
  assert.equal(policz(sql, 'inny', 60_000, 3, t0 + 30_000), 0, 'inny klucz liczy osobno');
  assert.equal(policz(sql, 'k', 60_000, 3, t0 + 60_000), 0, 'nowe okno');
});

test('adres IP: IPv4 bez zmian, IPv6 liczony po sieci /64', () => {
  const r = (ip) => adresIp(new Request('https://x.test/', { headers: { 'cf-connecting-ip': ip } }));
  assert.equal(r('198.51.100.4'), '198.51.100.4');
  assert.equal(r('2001:db8:0:12:aaaa::1'), '2001:db8:0:12::/64');
  assert.equal(r('2001:0db8::1'), '2001:db8:0:0::/64');
  assert.equal(r('2001:db8:0:12:ffff:1:2:3'), r('2001:db8:0:12::9'), 'ta sama sieć /64');
  assert.equal(adresIp(new Request('https://x.test/')), 'nieznany');
});

test('nowe pokoje: najwyżej NOWE_POKOJE_NA_IP na godzinę z adresu, czytelne 429, odrzucona próba nic nie zapisuje', async () => {
  const env = centrala();
  for (let i = 1; i <= P.NOWE_POKOJE_NA_IP; i++) assert.equal((await polacz(env, i)).status, 101);
  const r = await polacz(env, 999);
  assert.equal(r.status, 429);
  assert.match(await r.text(), /za dużo pokoi przekaźnika\. Spróbuj ponownie za \d+ min\./);
  assert.ok(Number(r.headers.get('retry-after')) > 0);
  assert.deepEqual(tabele(bazaPokoju(env, 999)), [], 'pokój odrzucony limitem nie ma żadnych danych');
  assert.equal((await polacz(env, 1000, { ip: '198.51.100.9' })).status, 101, 'inny adres zakłada dalej');
  // Pokój, który już istnieje, łączy się z tego samego adresu mimo limitu (to nie jest nowy pokój).
  assert.equal((await polacz(env, 1)).status, 101);
});

test('pusty pokój: zły albo brakujący token, nieznana rola i telefon do nieistniejącego pokoju nie zakładają pokoju', async () => {
  const env = centrala();
  assert.equal((await polacz(env, 7, { token: 'krotki' })).status, 401);
  // Przeglądarka nie widzi statusu HTTP odrzuconego WebSocketu, więc telefon dostaje zamknięcie z kodem.
  const nieznany = await polacz(env, 7, { rola: 'telefon' });
  assert.equal(nieznany.status, 101);
  assert.deepEqual(zamkniecie(nieznany), { kod: P.KOD_NIEZNANY_POKOJ, powod: 'nieznany pokoj' });
  const r = await P.przekaznik(new Request(`https://openkamil.com/przekaznik/${pokoj(7)}?rola=inna`, { headers: { upgrade: 'websocket' } }), env);
  assert.equal(r.status, 400);
  assert.deepEqual(tabele(bazaPokoju(env, 7)), []);
  // Po założeniu przez komputer telefon już się łączy.
  assert.equal((await polacz(env, 7)).status, 101);
  const tel = await polacz(env, 7, { rola: 'telefon' });
  assert.equal(tel.status, 101);
  assert.equal(zamkniecie(tel), null);
  assert.equal((await polacz(env, 7, { token: 'z'.repeat(40) })).status, 403, 'obcy token do istniejącego pokoju');
});

test('jeden pokój: najwyżej POLACZENIA_KOMPUTERA i POLACZENIA_TELEFONU na 10 minut', async () => {
  const env = centrala();
  for (let i = 0; i < P.POLACZENIA_KOMPUTERA + 1; i++) assert.equal((await polacz(env, 3)).status, 101); // pierwsze zakłada pokój
  const r = await polacz(env, 3);
  assert.equal(r.status, 429);
  assert.match(await r.text(), /Za dużo połączeń komputera z tym pokojem przekaźnika\./);
  for (let i = 0; i < P.POLACZENIA_TELEFONU; i++) assert.equal(zamkniecie(await polacz(env, 3, { rola: 'telefon' })), null);
  const limit = zamkniecie(await polacz(env, 3, { rola: 'telefon' }));
  assert.equal(limit.kod, P.KOD_LIMIT);
  assert.ok(Number(limit.powod) > 0 && Number(limit.powod) <= 600, 'powód: za ile sekund spróbować znowu');
  assert.equal((await polacz(env, 4, { ip: '198.51.100.1' })).status, 101, 'inny pokój bez zmian');
});

const dodajTeams = (env, nr, ip = '203.0.113.7') =>
  T.teams(new Request(`https://openkamil.com/teams/dodaj?pokoj=${pokoj(nr)}&n=${'b'.repeat(32)}`, { headers: { 'cf-connecting-ip': ip } }), env);

test('kody Teams: najwyżej KODY_NA_IP z adresu i KODY_NA_POKOJ na pokój w 10 minut, strona 429 mówi, kiedy ponowić', async () => {
  const env = centrala();
  for (let i = 0; i < T.KODY_NA_IP; i++) assert.equal((await dodajTeams(env, 100 + i)).status, 200);
  const r = await dodajTeams(env, 200);
  assert.equal(r.status, 429);
  assert.match(await r.text(), /Za dużo prób.*Spróbuj ponownie za \d+\smin\./s);
  assert.ok(Number(r.headers.get('retry-after')) > 0);
  for (let i = 0; i < T.KODY_NA_POKOJ; i++) assert.equal((await dodajTeams(env, 300, `198.51.100.${i}`)).status, 200);
  assert.equal((await dodajTeams(env, 300, '198.51.100.99')).status, 429, 'ten sam pokój z innego adresu');
  const kody = env.TEAMS_REJESTR.bazy.get('eu/organizacje').prepare('SELECT COUNT(*) AS n FROM kody').get().n;
  assert.equal(kody, T.KODY_NA_IP + 1, 'jeden ważny kod na pokój');
});

test('kody Teams: przy MAX_KODOW ważnych kodach centrala odmawia do wygaśnięcia najstarszego', async () => {
  const env = centrala();
  const rej = env.TEAMS_REJESTR.jurisdiction('eu').get(env.TEAMS_REJESTR.jurisdiction('eu').idFromName('organizacje'));
  const db = env.TEAMS_REJESTR.bazy.get('eu/organizacje');
  const do_ = Math.floor(Date.now() / 1000) + 600;
  const wstaw = db.prepare('INSERT INTO kody (kod, pokoj, jednorazowy, do_) VALUES (?, ?, ?, ?)');
  db.exec('BEGIN');
  for (let i = 0; i < T.MAX_KODOW; i++) wstaw.run(`K${i}`, pokoj(i), 'n', do_);
  db.exec('COMMIT');
  const w = await rej.nowyKod(pokoj(T.MAX_KODOW + 5), 'n', do_ + 1800, '192.0.2.1');
  assert.equal(w.kod, undefined);
  assert.ok(w.czekaj > 500 && w.czekaj <= 600);
});

// --- UE -------------------------------------------------------------------------------------------------------------
test('Worker kieruje pokoje i rejestry do obiektów w UE', async () => {
  const env = centrala();
  assert.equal((await polacz(env, 1)).status, 101);
  assert.ok(bazaPokoju(env, 1), 'pokój w UE');
  assert.equal(env.PRZEKAZNIK.bazy.has(`-/${pokoj(1)}`), true, 'stary pokój tylko zapytany (pusty)');
  assert.deepEqual(tabele(env.PRZEKAZNIK.bazy.get(`-/${pokoj(1)}`)), []);
  await dodajTeams(env, 1);
  assert.ok(env.TEAMS_REJESTR.bazy.get('eu/organizacje'));
  await S.rejestr(env).ustaw('T0ZESPOL', pokoj(1));
  assert.equal(await S.rejestr(env).pobierz('T0ZESPOL'), pokoj(1));
  assert.equal(S.pokojKomputera(env, pokoj(1)).ctx.id.jurisdiction, 'eu');
});

test('istniejący pokój przechodzi do UE sam: token, kolejka i rozmowy Teams zostają, stary pokój się czyści', async () => {
  const env = centrala();
  // Stary pokój sprzed zmiany (bez jurysdykcji), z komputerem, kolejką i rozmową Teams.
  const staryNs = env.PRZEKAZNIK;
  const st = staryNs.get(staryNs.idFromName(pokoj(5)));
  await st.ctx.czeka;
  const r0 = await st.fetch(new Request(`https://openkamil.com/przekaznik/${pokoj(5)}?rola=komputer&token=${TOKEN}`));
  assert.equal(r0.status, 101);
  st.odloz('komputer', 'slack', 'zdarzenie-1');
  st.zapamietajRozmowe('https://smba.trafficmanager.net/emea/', 'a:rozmowa');
  staryNs.zapomnij(); // wdrożenie: obiekty startują od nowa

  // Komputer łączy się po wdrożeniu: Worker kieruje do UE, pokój bierze dane starego przed sprawdzeniem tokenu.
  assert.equal((await polacz(env, 5, { token: 'z'.repeat(40) })).status, 403, 'obcy token nie przejmie przeniesionego pokoju');
  const eu = S.pokojKomputera(env, pokoj(5));
  assert.equal(eu.sql("SELECT COUNT(*) AS n FROM skrzynka WHERE dane = 'zdarzenie-1'")[0].n, 1);
  assert.equal(eu.sql('SELECT service_url FROM teams_rozmowy')[0].service_url, 'https://smba.trafficmanager.net/emea/');
  assert.equal(eu.sql("SELECT v FROM ustawienia WHERE k = 'ue'")[0].v, '1');
  assert.deepEqual(tabele(staryNs.bazy.get(`-/${pokoj(5)}`)), [], 'stary pokój bez danych');
  const r = await polacz(env, 5);
  assert.equal(r.status, 101, 'ten sam komputer, ten sam token');
  // Przeniesienie liczy się jako istniejący pokój, nie jako nowy z tego adresu.
  const limit = env.PRZEKAZNIK.bazy.get(`eu/limity:${(await sha('203.0.113.7'))[0]}`);
  const wpis = limit && tabele(limit).includes('limity') && limit.prepare("SELECT 1 FROM limity WHERE klucz = 'pokoj:203.0.113.7'").get();
  assert.ok(!wpis, 'licznik nowych pokoi z tego adresu nietknięty');
});

test('rejestr Slacka i Teams: kopia do UE raz, stara kopia zostaje jako zapas', async () => {
  const env = centrala();
  const st = env.SLACK_REJESTR.get(env.SLACK_REJESTR.idFromName('zespoly'));
  await st.ctx.czeka;
  st.ustaw('T0ZESPOL', pokoj(1));
  st.ustawOsobe('T0ZESPOL', 'UANIA', pokoj(2));
  const tst = env.TEAMS_REJESTR.get(env.TEAMS_REJESTR.idFromName('organizacje'));
  await tst.ctx.czeka;
  tst.ustaw('tenant-abc', pokoj(3));
  env.SLACK_REJESTR.zapomnij();
  env.TEAMS_REJESTR.zapomnij();

  const rej = S.rejestr(env);
  await rej.ctx.czeka;
  assert.equal(rej.pobierz('T0ZESPOL'), pokoj(1));
  assert.equal(rej.pobierzOsobe('T0ZESPOL', 'UANIA'), pokoj(2));
  const trej = T.rejestrTeams(env);
  await trej.ctx.czeka;
  assert.equal(trej.pobierz('tenant-abc'), pokoj(3));
  assert.equal(env.SLACK_REJESTR.bazy.get('-/zespoly').prepare('SELECT COUNT(*) AS n FROM zespoly').get().n, 1, 'zapas zostaje');

  // Zmiana w UE po przeniesieniu nie jest nadpisywana starą kopią przy kolejnym starcie.
  rej.ustaw('T0ZESPOL', pokoj(9));
  env.SLACK_REJESTR.zapomnij();
  const znowu = S.rejestr(env);
  await znowu.ctx.czeka;
  assert.equal(znowu.pobierz('T0ZESPOL'), pokoj(9));
  // Obiekt w UE nie oddaje swoich danych.
  assert.equal(znowu.kopiaDoUe(), null);
  assert.equal(await S.pokojKomputera(env, pokoj(1)).oddajDoUe(), null);
});

async function sha(t) {
  const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(t));
  return [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, '0')).join('');
}
