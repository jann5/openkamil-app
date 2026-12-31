// Microsoft Teams przez centralę: jedna aplikacja Kamil w Teams, a praca dzieje się w aplikacji OpenKamil na komputerze
// klienta, na jego koncie AI. Tak samo jak w Slacku (slack.js), tylko Teams nie ma zgody OAuth z tokenem dla nas:
// bot ma jedno hasło (sekret centrali), a komputer łączymy z Teams kodem.
//
// 1. Aplikacja na komputerze otwiera /teams/dodaj?pokoj=<jej pokój w przekaźniku>&n=<jednorazowy kod komputera>.
//    Centrala zapisuje krótki kod parowania (8 znaków, 30 minut) i pokazuje dwa przyciski: „Dodaj Kamila do Teams”
//    (instalacja aplikacji) i „Połącz z tym komputerem” (link do rozmowy z Kamilem z gotową wiadomością „Połącz KOD”,
//    a na stronie po angielsku „Connect KOD”).
// 2. Wiadomość „Połącz KOD” przychodzi na /teams/api/messages. Zapisujemy „organizacja (tenant) → pokój” i „osoba →
//    pokój”, a do pokoju komputera wkładamy instalację z jego jednorazowym kodem `n` (bez niego komputer ją odrzuca).
// 3. Każda aktywność z Teams ma token Bot Framework (JWT, RS256). Sprawdzamy podpis kluczami Microsoftu, wydawcę,
//    odbiorcę (nasz bot), czas i adres serviceUrl, a potem przekazujemy treść do pokoju właściwego komputera.
// 4. Kliknięcia w kartach (`invoke`) czekają na odpowiedź komputera kilka sekund, bo Teams podmienia kartę odpowiedzią.
// 5. Komputer odpowiada przez przekaźnik (przekaznik.js), a przekaźnik wysyła do Teams hasłem bota, tylko do rozmów,
//    z których ten pokój dostał aktywność, i tylko na zapamiętany adres serviceUrl.
// 6. Komputer wyłączony: na wiadomość do Kamila (rozmowa 1:1 albo @wzmianka) przekaźnik odpisuje raz w wątku
//    „Kamil jest teraz wyłączony…”, a aktywność czeka w kolejce pokoju (przekaznik.js).
//
// 7. Limity: kod parowania najwyżej KODY_NA_IP razy na 10 minut z jednego adresu i KODY_NA_POKOJ razy na pokój,
//    a ważnych kodów naraz najwyżej MAX_KODOW (limity.js). Rejestr i pokoje są w UE (ue.js).
//
// 8. Plik z rozmowy prywatnej i wklejony obraz, których Microsoft nie da bez tokenu: /teams/plik (teams_plik.js).
//
// 9. Aplikację z katalogu naszej organizacji zainstaluje tylko nasza organizacja. Innej firmie strona z przyciskami daje
//    /teams/firma: paczkę (/teams/kamil-teams.zip) i kroki dla administratora Teams, a potem to samo „Połącz KOD”.
//
// 10. Każda nieudana wysyłka zostawia w logu (wrangler tail) sam kod: {teams_wysylka, kod} albo {teams_token, kod, blad}.
//     Bez treści, adresów, organizacji i osób.
//
// Bota zakłada się za darmo w Teams Developer Portal, bez Azure. Zmienne Workera: TEAMS_APP_ID (identyfikator aplikacji
// bota), TEAMS_TENANT (identyfikator organizacji, w której bot jest założony: tylko ona daje mu token, także do odpowiedzi
// w innych organizacjach; z „botframework.com” Teams odrzuca odpowiedzi kodem 401), TEAMS_LINK_APLIKACJI (link instalacji
// z katalogu Teams: identyfikator aplikacji z katalogu, nie TEAMS_APP_ID). Sekrety: TEAMS_APP_PASSWORD i, do plików,
// TEAMS_CERT z TEAMS_CERT_KLUCZ.
import { DurableObject } from 'cloudflare:workers';
import { adresIp, policz, zaIle } from './limity.js';
import { jezykTeams, wJezyku } from './odpowiedzi.js';
import { APP_ID, PACZKA } from './teams_paczka.js';
import { plikDoTeams, plikZTeams, zPrzepustkami, zPrzepustkaWysylki } from './teams_plik.js';
import { stronaBez, stronaFirmy, stronaKroki, zlyKod } from './teams_strony.js';
import { przeniesRejestr, stary, tabele, wUe } from './ue.js';

const POKOJ = /^[0-9a-f]{32}$/;
export const TENANT = /^[0-9a-zA-Z._-]{1,64}$/;
const OSOBA = /^[0-9a-zA-Z:._-]{1,200}$/;
const ALFABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'; // bez 0/O i 1/I, żeby kod dało się przepisać
const KOD = /^[A-HJ-NP-Z2-9]{4}-?[A-HJ-NP-Z2-9]{4}$/;
const WAZNOSC_KODU_S = 30 * 60;
const MAX_AKTYWNOSC = 200 * 1024;
const CZAS_KLIKNIECIA_MS = 4500; // Teams czeka na odpowiedź na kliknięcie ok. 5 s
const ROZJAZD_ZEGARA_S = 300;
const OPENID = 'https://login.botframework.com/v1/.well-known/openidconfiguration';
const WYDAWCA = 'https://api.botframework.com';
export const HOSTY_TEAMS = ['smba.trafficmanager.net', '.botframework.com', '.teams.microsoft.com'];
const NAZWA_REJESTRU = 'organizacje';
const TABELE_REJESTRU = ['organizacje', 'osoby', 'kody'];
const OKNO_KODOW_MS = 10 * 60 * 1000;
// Człowiek klika „Dodaj do Teams” raz, czasem kilka razy, gdy kod wygaśnie. Biuro za jednym adresem: kilka osób naraz.
export const KODY_NA_IP = 10;
export const KODY_NA_POKOJ = 5;
// Ważnych kodów (30 minut) naraz w całej centrali: zapas na tysiące parowań na godzinę, a granica dla zalewu z wielu adresów.
export const MAX_KODOW = 10000;

const enc = new TextEncoder();

export function skonfigurowany(env) {
  return Boolean(env.TEAMS_APP_ID && env.TEAMS_APP_PASSWORD && env.TEAMS_TENANT && env.TEAMS_REJESTR && env.PRZEKAZNIK);
}

export function rejestrTeams(env) {
  return wUe(env.TEAMS_REJESTR, NAZWA_REJESTRU);
}

function pokojKomputera(env, pokoj) {
  return wUe(env.PRZEKAZNIK, pokoj);
}

export function adresTeamsDozwolony(adres) {
  try {
    const u = new URL(adres);
    const host = u.hostname.toLowerCase();
    return u.protocol === 'https:' && HOSTY_TEAMS.some((h) => host === h.replace(/^\./, '') || host.endsWith(h));
  } catch {
    return false;
  }
}

/** Rozmowa bez `;messageid=` (wątek kanału to ta sama rozmowa). */
export function bazaRozmowy(id) {
  return String(id || '').split(';messageid=')[0];
}

export function nowyKod() {
  const b = crypto.getRandomValues(new Uint8Array(8));
  const z = [...b].map((x) => ALFABET[x % ALFABET.length]).join('');
  return `${z.slice(0, 4)}-${z.slice(4)}`;
}

export function kodZWiadomosci(a) {
  if (a?.type !== 'message' || a?.conversation?.conversationType !== 'personal') return null;
  const t = String(a.text || '')
    .replace(/<at>.*?<\/at>/gi, ' ')
    .replace(/<[^>]+>/g, ' ')
    .trim();
  const m = t.match(/^(?:połącz|polacz|connect)\s*:?\s*([A-Za-z0-9]{4}-?[A-Za-z0-9]{4})[.!]?$/i);
  if (!m || !KOD.test(m[1].toUpperCase())) return null;
  const k = m[1].toUpperCase().replace('-', '');
  return `${k.slice(0, 4)}-${k.slice(4)}`;
}

// --- token Bot Framework (Teams → centrala) ---------------------------------------------------------------------------
const b64url = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));
const jsonZ = (s) => JSON.parse(new TextDecoder().decode(b64url(s)));

let klucze = { czas: 0, lista: [] };

async function kluczeMicrosoftu(pobierz, odswiez = false) {
  if (!odswiez && klucze.lista.length && Date.now() - klucze.czas < 24 * 3600 * 1000) return klucze.lista;
  const cfg = await (await pobierz(OPENID)).json();
  if (!String(cfg.jwks_uri || '').startsWith('https://login.botframework.com/')) throw new Error('zły adres kluczy');
  const jwks = await (await pobierz(cfg.jwks_uri)).json();
  klucze = { czas: Date.now(), lista: Array.isArray(jwks.keys) ? jwks.keys : [] };
  return klucze.lista;
}

export function wyczyscKlucze() {
  klucze = { czas: 0, lista: [] };
}

/** Czy nagłówek Authorization to ważny token Bot Framework dla naszego bota i tej aktywności. */
export async function sprawdzToken(naglowek, env, aktywnosc, pobierz = fetch) {
  const m = String(naglowek || '').match(/^Bearer ([\w-]+)\.([\w-]+)\.([\w-]+)$/);
  if (!m) return false;
  let glowa, dane;
  try {
    glowa = jsonZ(m[1]);
    dane = jsonZ(m[2]);
  } catch {
    return false;
  }
  if (glowa.alg !== 'RS256' || !glowa.kid) return false;
  let lista = await kluczeMicrosoftu(pobierz);
  let jwk = lista.find((k) => k.kid === glowa.kid);
  if (!jwk) {
    lista = await kluczeMicrosoftu(pobierz, true); // Microsoft obraca klucze
    jwk = lista.find((k) => k.kid === glowa.kid);
  }
  if (!jwk || jwk.kty !== 'RSA') return false;
  // Klucz musi być „poświadczony” dla kanału aktywności (msteams).
  if (Array.isArray(jwk.endorsements) && aktywnosc?.channelId && !jwk.endorsements.includes(aktywnosc.channelId)) return false;
  const klucz = await crypto.subtle.importKey('jwk', { kty: 'RSA', n: jwk.n, e: jwk.e, alg: 'RS256', ext: true }, { name: 'RSASSA-PKCS1-v1_5', hash: 'SHA-256' }, false, ['verify']);
  const ok = await crypto.subtle.verify('RSASSA-PKCS1-v1_5', klucz, b64url(m[3]), enc.encode(`${m[1]}.${m[2]}`));
  if (!ok) return false;
  const teraz = Date.now() / 1000;
  if (dane.iss !== WYDAWCA || dane.aud !== env.TEAMS_APP_ID) return false;
  if (typeof dane.exp !== 'number' || dane.exp < teraz - ROZJAZD_ZEGARA_S) return false;
  if (typeof dane.nbf === 'number' && dane.nbf > teraz + ROZJAZD_ZEGARA_S) return false;
  if (dane.serviceurl && dane.serviceurl !== aktywnosc?.serviceUrl) return false;
  return true;
}

// --- token bota (centrala → Teams) ------------------------------------------------------------------------------------
let tokenBota = { wartosc: '', do_: 0 };

/** Ślad nieudanej wysyłki: co i kod HTTP (0: brak odpowiedzi). Nic o treści, rozmowie, organizacji ani osobie. */
function nieudane(co, kod) {
  if (kod === 401) wyczyscTokenBota(); // Teams nie uznał tokenu: następna wysyłka weźmie świeży
  console.log(JSON.stringify({ teams_wysylka: co, kod }));
}

/** `fetch`, po którym zostaje ślad także wtedy, gdy Microsoft w ogóle nie odpowiedział. */
async function zapytaj(co, pobierz, adres, opcje) {
  let r;
  try {
    r = await pobierz(adres, opcje);
  } catch (e) {
    nieudane(co, 0);
    throw e;
  }
  if (!r.ok) nieudane(co, r.status);
  return r;
}

export async function tokenTeams(env, pobierz = fetch) {
  if (tokenBota.wartosc && tokenBota.do_ - 300 > Date.now() / 1000) return tokenBota.wartosc;
  if (!env.TEAMS_TENANT) throw new Error('brak TEAMS_TENANT');
  const adres = `https://login.microsoftonline.com/${encodeURIComponent(env.TEAMS_TENANT)}/oauth2/v2.0/token`;
  const r = await pobierz(adres, {
    method: 'POST',
    headers: { 'content-type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'client_credentials',
      client_id: env.TEAMS_APP_ID,
      client_secret: env.TEAMS_APP_PASSWORD,
      scope: 'https://api.botframework.com/.default',
    }),
  });
  const d = await r.json().catch(() => ({}));
  if (!d.access_token) {
    // Numer błędu Microsoftu (AADSTS…) mówi, co poprawić; opisu nie zapisujemy, bo bywają w nim identyfikatory.
    console.log(JSON.stringify({ teams_token: 'odmowa', kod: r.status, blad: Number(d.error_codes?.[0]) || 0 }));
    throw new Error('Microsoft nie dał tokenu bota');
  }
  tokenBota = { wartosc: d.access_token, do_: Date.now() / 1000 + Number(d.expires_in || 3600) };
  return tokenBota.wartosc;
}

export function wyczyscTokenBota() {
  tokenBota = { wartosc: '', do_: 0 };
}

/** Wysyłka do Bot Connectora hasłem bota. metoda: POST (nowa wiadomość) albo PUT (zmiana wiadomości `id`). */
export async function doTeams(env, serviceUrl, rozmowa, metoda, aktywnosc, id = null, pobierz = fetch) {
  if (!adresTeamsDozwolony(serviceUrl)) throw new Error('adres spoza Teams');
  let sciezka = `/v3/conversations/${encodeURIComponent(rozmowa)}/activities`;
  if (metoda === 'PUT') sciezka += `/${encodeURIComponent(id || '')}`;
  const token = await tokenTeams(env, pobierz);
  const r = await zapytaj(metoda === 'PUT' ? 'zmiana' : 'wiadomosc', pobierz, serviceUrl.replace(/\/$/, '') + sciezka, {
    method: metoda,
    headers: { 'content-type': 'application/json; charset=utf-8', authorization: `Bearer ${token}` },
    body: JSON.stringify(metoda === 'PUT' ? { ...aktywnosc, id } : aktywnosc),
  });
  const d = await r.json().catch(() => ({}));
  return { ok: r.ok, kod: r.status, id: d.id || null };
}

/** Czy w rozmowie jest ktoś spoza organizacji `tenant` (gość, inna firma). Tylko werdykt, bez listy osób.
 * Błąd albo lista, której nie da się doczytać: true, bo wtedy Kamil nie pokazuje tam wiedzy zespołu. */
export async function obcyWTeams(env, serviceUrl, rozmowa, tenant, pobierz = fetch) {
  if (!adresTeamsDozwolony(serviceUrl)) throw new Error('adres spoza Teams');
  const adres = `${serviceUrl.replace(/\/$/, '')}/v3/conversations/${encodeURIComponent(rozmowa)}/pagedmembers?pageSize=500`;
  let dalej = '';
  for (let i = 0; i < 20; i++) {
    const token = await tokenTeams(env, pobierz);
    const r = await zapytaj('osoby', pobierz, adres + dalej, { headers: { authorization: `Bearer ${token}` } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok || !Array.isArray(d.members) || (!d.members.length && !dalej)) return true;
    const obcy = (o) =>
      ['guest', 'anonymous'].includes(String(o?.userRole || '').toLowerCase()) ||
      String(o?.userPrincipalName || '').toLowerCase().includes('#ext#') ||
      o?.tenantId !== tenant;
    if (d.members.some(obcy)) return true;
    if (!d.continuationToken) return false;
    dalej = `&continuationToken=${encodeURIComponent(d.continuationToken)}`;
  }
  return true;
}

/** Wiadomość do Kamila (rozmowa 1:1 albo @wzmianka bota), na którą przy wyłączonym komputerze warto odpisać, że jest
 * wyłączony: `klucz` wątku (raz na wątek), rozmowa do odpowiedzi i język osoby (odpowiedzi.js). null: inna aktywność, wiadomość bota albo bez wzmianki. */
export function prosbaZTeams(a) {
  if (a?.type !== 'message' || !doKamila(a)) return null;
  const id = String(a.conversation.id);
  return { klucz: kluczRozmowy(a), rozmowa: id, jezyk: jezykTeams(a) };
}

/** Człowiek mówi do Kamila: rozmowa 1:1 albo @wzmianka. */
function doKamila(a) {
  const bot = String(a?.recipient?.id || '');
  const osoba = String(a?.from?.id || '');
  if (!bot || !osoba || !a?.conversation?.id || osoba === bot || osoba.startsWith('28:')) return false;
  if (a.conversation.conversationType === 'personal') return true;
  return (a.entities || []).some((e) => e?.type === 'mention' && e.mentioned?.id === bot);
}

/** Kanał: wątek to `;messageid=` w rozmowie. Rozmowa 1:1 i czat grupowy: jedna informacja na całą rozmowę. */
function kluczRozmowy(a) {
  const id = String(a?.conversation?.id || '');
  return a?.conversation?.conversationType === 'channel' ? id : bazaRozmowy(id);
}

/** Zmieniona wiadomość: która i czy jest do Kamila (przekaznik.js zmianaWTeams). Inna aktywność: null. */
export function zmianaZTeams(a) {
  return a?.type === 'messageUpdate' ? { klucz: kluczRozmowy(a), id: String(a.id || ''), doKamila: doKamila(a) } : null;
}

// Organizacja bez komputera: nie ma gdzie odłożyć wiadomości, więc mówimy, co zrobić i że trzeba napisać jeszcze raz.
export const BEZ_KOMPUTERA_TEAMS =
  'Jeszcze nie jestem połączony z komputerem, więc tej wiadomości nie zrobię. Otwórz aplikację OpenKamil i kliknij „Dodaj do Teams” (albo poproś o to osobę, która dodała Kamila), a potem napisz do mnie jeszcze raz.';
export const BEZ_KOMPUTERA_TEAMS_EN =
  'I’m not connected to a computer yet, so I can’t do this one. Open the OpenKamil app and click “Add to Teams” (or ask the person who added Kamil to do it), then write to me again.';
// Kliknięcie doszło do komputera, a nowa karta jeszcze nie jest gotowa.
export const PRZYJETE = 'Przyjąłem. Wynik pojawi się w rozmowie za chwilę.';
export const PRZYJETE_EN = 'Got it. The result will show up in this chat in a moment.';

async function odpiszWprost(env, a, tekst) {
  try {
    await doTeams(env, a.serviceUrl, a.conversation.id, 'POST', { type: 'message', text: tekst });
  } catch {
    /* odpowiedź jest grzecznością, a aktywność jest przyjęta; kod błędu zapisało `doTeams` */
  }
}

// --- obsługa /teams/* -------------------------------------------------------------------------------------------------
/** Obsługa /teams/* w Workerze. Zwraca null dla innych adresów. */
export async function teams(req, env) {
  const url = new URL(req.url);
  if (!url.pathname.startsWith('/teams/')) return null;
  const sciezka = url.pathname.slice('/teams'.length);
  if (sciezka === '/api/messages' && req.method === 'POST') return aktywnosc(req, env);
  if (sciezka === '/plik' && req.method === 'POST') return plikZTeams(req, env, tokenTeams);
  if (sciezka === '/plik' && req.method === 'PUT') return plikDoTeams(req, env);
  if (!['GET', 'HEAD'].includes(req.method)) return new Response('Niedozwolona metoda.', { status: 405 });
  const nasz = String(env.TEAMS_APP_ID || '').toLowerCase() === APP_ID; // paczka jest dla naszego bota, nie dla cudzej centrali
  if (nasz && sciezka === '/firma') return stronaFirmy(req, { paczka: '/teams/kamil-teams.zip', adres: `${url.origin}/teams/firma` });
  if (nasz && sciezka === '/kamil-teams.zip') return paczkaTeams();
  if (sciezka !== '/dodaj') return new Response('Nie znaleziono.', { status: 404 });
  if (!skonfigurowany(env)) return stronaBez(req, 'uruchamiane');
  const pokoj = url.searchParams.get('pokoj') || '';
  const jednorazowy = url.searchParams.get('n') || '';
  if (!POKOJ.test(pokoj) || !POKOJ.test(jednorazowy)) return stronaBez(req, 'z_aplikacji');
  const { kod, czekaj } = await rejestrTeams(env).nowyKod(pokoj, jednorazowy, Math.floor(Date.now() / 1000) + WAZNOSC_KODU_S, adresIp(req));
  if (!kod) return stronaBez(req, 'za_duzo', { ile: zaIle(czekaj), naglowki: { 'retry-after': String(czekaj) } });
  // Link z identyfikatorem bota działa tylko dla aplikacji ze Sklepu, więc bez linku z katalogu prowadzimy do instrukcji.
  const firma = nasz ? '/teams/firma' : '';
  const instaluj = env.TEAMS_LINK_APLIKACJI || firma || `https://teams.microsoft.com/l/app/${encodeURIComponent(env.TEAMS_APP_ID)}`;
  return stronaKroki(req, { kod, instaluj, bot: `28:${env.TEAMS_APP_ID}`, firma });
}

function paczkaTeams() {
  return new Response(Uint8Array.from(atob(PACZKA), (c) => c.charCodeAt(0)), {
    headers: {
      'content-type': 'application/zip',
      'content-disposition': 'attachment; filename="kamil-teams.zip"',
      'cache-control': 'no-cache',
      'x-robots-tag': 'noindex',
    },
  });
}

async function aktywnosc(req, env) {
  const cialo = await req.text();
  if (cialo.length > MAX_AKTYWNOSC) {
    console.log(JSON.stringify({ teams_za_duze: true, bajty: cialo.length, max: MAX_AKTYWNOSC })); // bez treści
    return new Response('Za duże.', { status: 413 });
  }
  if (!skonfigurowany(env)) return new Response('Nieskonfigurowane.', { status: 503 });
  let a;
  try {
    a = JSON.parse(cialo);
  } catch {
    return new Response('Zła treść.', { status: 400 });
  }
  if (!a || typeof a !== 'object') return new Response('Zła treść.', { status: 400 });
  let ok = false;
  try {
    ok = await sprawdzToken(req.headers.get('authorization'), env, a);
  } catch {
    return new Response('Nie mogę sprawdzić tokenu.', { status: 503 }); // brak kluczy Microsoftu: Teams ponowi
  }
  if (!ok) return new Response('Zły token.', { status: 401 });
  if (!adresTeamsDozwolony(a.serviceUrl || '')) return new Response('Zły adres.', { status: 400 });

  const tenant = String(a.channelData?.tenant?.id || a.conversation?.tenantId || '');
  const osoba = String(a.from?.id || '');
  if (!TENANT.test(tenant)) return Response.json({});
  const rej = rejestrTeams(env);

  const kod = kodZWiadomosci(a);
  if (kod) {
    const para = await rej.uzyjKodu(kod, Math.floor(Date.now() / 1000));
    if (!para) {
      await odpiszWprost(env, a, zlyKod(a.text));
      return Response.json({});
    }
    const obecny = await rej.pobierz(tenant);
    const wlasciciel = await rej.wlasciciel(tenant);
    // Kolega z tej samej organizacji nie zabiera Kamila właścicielowi: zapisuje tylko siebie (tryb osoby).
    const tryb = obecny && obecny !== para.pokoj && wlasciciel && wlasciciel !== osoba ? 'osoba' : 'zespol';
    if (tryb === 'zespol') await rej.ustaw(tenant, para.pokoj);
    if (OSOBA.test(osoba)) await rej.ustawOsobe(tenant, osoba, para.pokoj);
    await pokojKomputera(env, para.pokoj).odTeams(
      JSON.stringify({
        typ: 'instalacja',
        jednorazowy: para.jednorazowy,
        tenant,
        osoba,
        nazwa: String(a.from?.name || '').slice(0, 80),
        bot: String(a.recipient?.id || ''),
        tryb,
        aktywnosc: a,
      }),
      a.serviceUrl,
      bazaRozmowy(a.conversation?.id),
    );
    return Response.json({});
  }

  const pokoj = (OSOBA.test(osoba) && (await rej.pobierzOsobe(tenant, osoba))) || (await rej.pobierz(tenant));
  const jezyk = jezykTeams(a);
  if (!pokoj) {
    const bezKomputera = wJezyku(jezyk, BEZ_KOMPUTERA_TEAMS, BEZ_KOMPUTERA_TEAMS_EN);
    if (prosbaZTeams(a)) await odpiszWprost(env, a, bezKomputera); // rozmowa 1:1 i @wzmianka na kanale lub w czacie
    if (a.type === 'invoke') return Response.json({ statusCode: 200, type: 'application/vnd.microsoft.activity.message', value: bezKomputera });
    return Response.json({});
  }
  const komputer = pokojKomputera(env, pokoj);
  if (a.type === 'invoke') {
    const odp = await komputer.odTeamsInvoke(JSON.stringify({ typ: 'aktywnosc', aktywnosc: await zPrzepustkaWysylki(a, env, tenant) }), a.serviceUrl, bazaRozmowy(a.conversation?.id), CZAS_KLIKNIECIA_MS, jezyk);
    return Response.json(odp ?? { statusCode: 200, type: 'application/vnd.microsoft.activity.message', value: wJezyku(jezyk, PRZYJETE, PRZYJETE_EN) });
  }
  await komputer.odTeams(
    JSON.stringify({ typ: 'aktywnosc', aktywnosc: await zPrzepustkami(a, env, tenant) }),
    a.serviceUrl,
    bazaRozmowy(a.conversation?.id),
    prosbaZTeams(a),
    a.type === 'message',
    zmianaZTeams(a),
  );
  if (a.type === 'installationUpdate' && String(a.action || '').startsWith('remove') && a.conversation?.conversationType === 'personal') {
    await rej.usunOsobe(tenant, osoba);
  }
  return Response.json({});
}

/** Która organizacja Teams (i osoba) idzie do którego komputera, oraz kody parowania. Bez treści i bez sekretów. */
export class TeamsRejestr extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    ctx.blockConcurrencyWhile(async () => {
      this.ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS organizacje (tenant TEXT PRIMARY KEY, pokoj TEXT NOT NULL, czas INTEGER NOT NULL)');
      this.ctx.storage.sql.exec(
        'CREATE TABLE IF NOT EXISTS osoby (tenant TEXT NOT NULL, osoba TEXT NOT NULL, pokoj TEXT NOT NULL, czas INTEGER NOT NULL, PRIMARY KEY (tenant, osoba))',
      );
      this.ctx.storage.sql.exec('CREATE TABLE IF NOT EXISTS kody (kod TEXT PRIMARY KEY, pokoj TEXT NOT NULL, jednorazowy TEXT NOT NULL, do_ INTEGER NOT NULL)');
      await przeniesRejestr(ctx, env?.TEAMS_REJESTR, NAZWA_REJESTRU, TABELE_REJESTRU);
    });
  }

  /** Stary rejestr (bez jurysdykcji) daje kopię rejestrowi w UE. Rejestr w UE nie daje nic. */
  kopiaDoUe() {
    return stary(this.ctx, this.env?.TEAMS_REJESTR, NAZWA_REJESTRU) ? tabele(this.ctx.storage.sql, TABELE_REJESTRU) : null;
  }

  async usunPoPrzeniesieniu() {
    if (stary(this.ctx, this.env?.TEAMS_REJESTR, NAZWA_REJESTRU)) await this.ctx.storage.deleteAll();
  }

  sql(q, ...p) {
    return this.ctx.storage.sql.exec(q, ...p).toArray();
  }

  /** Nowy kod parowania: {kod} albo {czekaj: sekundy}, gdy ten adres, ten pokój albo cała centrala ma ich za dużo. */
  nowyKod(pokoj, jednorazowy, do_, ip = 'nieznany') {
    const teraz = Math.floor(Date.now() / 1000);
    this.sql('DELETE FROM kody WHERE do_ < ?', teraz);
    const sql = this.ctx.storage.sql;
    const czekaj =
      policz(sql, `kod:ip:${String(ip).slice(0, 64)}`, OKNO_KODOW_MS, KODY_NA_IP) || policz(sql, `kod:pokoj:${pokoj}`, OKNO_KODOW_MS, KODY_NA_POKOJ);
    if (czekaj) return { czekaj }; // odrzucona próba nie kasuje ważnego kodu tego komputera
    this.sql('DELETE FROM kody WHERE pokoj = ?', pokoj); // jeden ważny kod na komputer
    if (this.sql('SELECT COUNT(*) AS n FROM kody')[0].n >= MAX_KODOW) {
      const najblizszy = this.sql('SELECT MIN(do_) AS d FROM kody')[0].d;
      return { czekaj: Math.max(1, najblizszy - teraz) };
    }
    for (let i = 0; i < 5; i++) {
      const kod = nowyKod();
      if (this.sql('SELECT 1 FROM kody WHERE kod = ?', kod).length) continue;
      this.sql('INSERT INTO kody (kod, pokoj, jednorazowy, do_) VALUES (?, ?, ?, ?)', kod, pokoj, jednorazowy, do_);
      return { kod };
    }
    throw new Error('brak wolnego kodu');
  }

  /** Kod działa raz. Zwraca {pokoj, jednorazowy} albo null (nie ma, wygasł). */
  uzyjKodu(kod, teraz) {
    const w = this.sql('SELECT pokoj, jednorazowy, do_ FROM kody WHERE kod = ?', kod)[0];
    if (!w) return null;
    this.sql('DELETE FROM kody WHERE kod = ?', kod);
    return w.do_ >= teraz ? { pokoj: w.pokoj, jednorazowy: w.jednorazowy } : null;
  }

  ustaw(tenant, pokoj) {
    this.sql(
      'INSERT INTO organizacje (tenant, pokoj, czas) VALUES (?, ?, ?) ON CONFLICT(tenant) DO UPDATE SET pokoj = excluded.pokoj, czas = excluded.czas',
      tenant,
      pokoj,
      Date.now(),
    );
  }

  pobierz(tenant) {
    return this.sql('SELECT pokoj FROM organizacje WHERE tenant = ?', tenant)[0]?.pokoj || null;
  }

  ustawOsobe(tenant, osoba, pokoj) {
    this.sql(
      'INSERT INTO osoby (tenant, osoba, pokoj, czas) VALUES (?, ?, ?, ?) ON CONFLICT(tenant, osoba) DO UPDATE SET pokoj = excluded.pokoj, czas = excluded.czas',
      tenant,
      osoba,
      pokoj,
      Date.now(),
    );
  }

  pobierzOsobe(tenant, osoba) {
    return this.sql('SELECT pokoj FROM osoby WHERE tenant = ? AND osoba = ?', tenant, osoba)[0]?.pokoj || null;
  }

  usunOsobe(tenant, osoba) {
    this.sql('DELETE FROM osoby WHERE tenant = ? AND osoba = ?', tenant, osoba);
  }

  /** Osoba, która połączyła organizację: jej trasa prowadzi do pokoju całej organizacji. */
  wlasciciel(tenant) {
    return (
      this.sql('SELECT o.osoba FROM osoby o JOIN organizacje g ON o.tenant = g.tenant AND o.pokoj = g.pokoj WHERE g.tenant = ? LIMIT 1', tenant)[0]
        ?.osoba || null
    );
  }
}
