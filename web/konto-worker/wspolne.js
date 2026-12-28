// Wspólne kawałki: odpowiedzi, teksty, losowe klucze, skróty i limity.

export const MINUTA = 60_000;
export const GODZINA = 60 * MINUTA;
export const DOBA = 24 * GODZINA;

/** Błąd z jasnym tekstem dla człowieka. Wszystko inne to awaria i człowiek dostaje ogólny tekst. */
export class Odmowa extends Error {
  constructor(status, kod, detail, reszta = {}, naglowki = {}) {
    super(kod);
    this.status = status;
    this.dane = { detail, kod, ...reszta };
    this.naglowki = naglowki;
  }
}

const TEKSTY = {
  pl: {
    json: 'Nieprawidłowe żądanie.',
    duze: 'Za duże żądanie.',
    nie_ma: 'Nie znaleziono.',
    cudza_strona: 'To żądanie nie przyszło z naszej strony.',
    awaria: 'Coś poszło nie tak po naszej stronie. Spróbuj za chwilę.',
    email: 'Wpisz poprawny adres e-mail.',
    za_duzo_prob: 'Za dużo prób naraz. Spróbuj za {za}.',
  },
  en: {
    json: 'Invalid request.',
    duze: 'The request is too large.',
    nie_ma: 'Not found.',
    cudza_strona: 'This request did not come from our page.',
    awaria: 'Something went wrong on our side. Try again in a moment.',
    email: 'Enter a valid email address.',
    za_duzo_prob: 'Too many attempts. Try again in {za}.',
  },
};

export const jezykZ = v => (v === 'en' ? 'en' : 'pl');
export const tekst = (jezyk, klucz) => TEKSTY[jezykZ(jezyk)][klucz];
export const odmowa = (status, klucz, jezyk, reszta) => new Odmowa(status, klucz, tekst(jezyk, klucz), reszta);
/** „Spróbuj za …” z prawdziwym czasem: w zdaniu, w polu `za_minut` i w Retry-After. */
export function zaCzas(kod, jezyk, ms) {
  const n = Math.max(1, Math.ceil(ms / MINUTA));
  const pl = n === 1 ? 'minutę' : [2, 3, 4].includes(n % 10) && ![12, 13, 14].includes(n % 100) ? 'minuty' : 'minut';
  const za = jezykZ(jezyk) === 'en' ? `${n} ${n === 1 ? 'minute' : 'minutes'}` : `${n === 1 ? '' : `${n} `}${pl}`;
  return new Odmowa(429, kod, tekst(jezyk, kod).replace('{za}', za), { za_minut: n }, { 'retry-after': String(n * 60) });
}
export const iso = ms => (ms ? new Date(ms).toISOString() : null);

const NAGLOWKI = { 'cache-control': 'no-store', 'x-robots-tag': 'noindex', 'x-content-type-options': 'nosniff' };

export function json(status, dane, extra = {}) {
  return new Response(JSON.stringify(dane), {
    status,
    headers: { ...NAGLOWKI, 'content-type': 'application/json; charset=utf-8', ...extra },
  });
}

/** Nasza strona, z www albo bez. Wszystko inne traktujemy jak cudzą. */
export function naszeStrony(env) {
  const { origin, protocol, host } = new URL(env.STRONA_URL || 'https://openkamil.com');
  return [origin, `${protocol}//www.${host}`];
}

/** Żądania człowieka idą tylko z naszej strony: własny nagłówek, a pochodzenie, gdy przeglądarka je podaje, jest nasze. */
export function tylkoNaszaStrona(env, req) {
  const skad = req.headers.get('origin');
  if (req.headers.get('x-openkamil') !== '1' || (skad && !naszeStrony(env).includes(skad))) throw odmowa(403, 'cudza_strona');
}

/** Treść żądania jako tekst, z twardym limitem bajtów także wtedy, gdy nagłówek z długością kłamie. */
export async function trescZadania(req, max) {
  if (Number(req.headers.get('content-length')) > max) throw odmowa(413, 'duze');
  if (!req.body) return '';
  const czesci = [];
  let razem = 0;
  for await (const kawalek of req.body) {
    razem += kawalek.byteLength;
    if (razem > max) throw odmowa(413, 'duze');
    czesci.push(kawalek);
  }
  const calosc = new Uint8Array(razem);
  let gdzie = 0;
  for (const k of czesci) {
    calosc.set(k, gdzie);
    gdzie += k.byteLength;
  }
  return new TextDecoder('utf-8', { ignoreBOM: true }).decode(calosc);
}

export async function obiektJson(req, max = 8192) {
  let d;
  try {
    d = JSON.parse(await trescZadania(req, max));
  } catch (e) {
    if (e instanceof Odmowa) throw e;
    throw odmowa(400, 'json');
  }
  if (!d || typeof d !== 'object' || Array.isArray(d)) throw odmowa(400, 'json');
  return d;
}

const hex = b => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');
const bajty = t => new TextEncoder().encode(t);

export async function skrot(t) {
  return hex(await crypto.subtle.digest('SHA-256', bajty(t)));
}

export async function hmac(sekret, t) {
  const k = await crypto.subtle.importKey('raw', bajty(sekret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return hex(await crypto.subtle.sign('HMAC', k, bajty(t)));
}

/** Porównanie, którego czas nie zdradza, ile znaków się zgadza. */
export function rowne(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
  let r = 0;
  for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return r === 0;
}

export const losowy = (ile = 32) => hex(crypto.getRandomValues(new Uint8Array(ile)));
export const nowyId = przedrostek => `${przedrostek}_${losowy(12)}`;

export const bearer = req => (req.headers.get('authorization') || '').replace(/^Bearer\s+/i, '').trim();

/** Jeden człowiek ma zwykle całą sieć IPv6 /64 i dowolnie wiele adresów w niej, więc liczymy sieć: pierwsze `grup` grup. IPv4 bez zmian. */
export function siec(ip, grup = 4) {
  const v4 = /^(?:::ffff:)?(\d{1,3}(?:\.\d{1,3}){3})$/i.exec(ip);
  if (v4 || !ip.includes(':')) return v4 ? v4[1] : ip;
  const [przed, po] = ip.toLowerCase().split('::').map(x => x.split(':').filter(Boolean));
  const ile = po ? 8 - przed.length - po.length - (po.at(-1)?.includes('.') ? 1 : 0) : 0;
  return [...przed, ...Array(Math.max(ile, 0)).fill('0'), ...(po || [])].slice(0, grup).map(x => x.replace(/^0+(?=.)/, '')).join(':');
}

/** Adres IP zostaje tylko jako skrót z sekretem. */
export const ipSkrot = (env, req, grup) => hmac(env.SEKRET, `ip:${siec(req.headers.get('cf-connecting-ip') || '', grup)}`);

export async function pierwszy(env, sql, ...p) {
  return env.BAZA.prepare(sql).bind(...p).first();
}
export async function wszystkie(env, sql, ...p) {
  return (await env.BAZA.prepare(sql).bind(...p).all()).results;
}
/** Zwraca liczbę zmienionych wierszy. */
export async function zmien(env, sql, ...p) {
  return (await env.BAZA.prepare(sql).bind(...p).run()).meta.changes;
}

/** Zlicza próbę i odmawia po przekroczeniu. Jedno zapytanie, więc równoległe próby też się liczą. */
export async function limit(env, klucz, max, okno, teraz, jezyk, kod = 'za_duzo_prob') {
  const w = await pierwszy(
    env,
    `INSERT INTO limity (klucz, ile, koniec) VALUES (?1, 1, ?2)
     ON CONFLICT (klucz) DO UPDATE SET
       ile = CASE WHEN koniec <= ?3 THEN 1 ELSE ile + 1 END,
       koniec = CASE WHEN koniec <= ?3 THEN ?2 ELSE koniec END
     RETURNING ile, koniec`,
    klucz, teraz + okno, teraz,
  );
  if (w.ile > max) throw zaCzas(kod, jezyk, w.koniec - teraz);
}

/** Zapytanie do paczki `BAZA.batch`: cała paczka zapisuje się razem albo wcale. */
export const sql = (env, zapytanie, ...p) => env.BAZA.prepare(zapytanie).bind(...p);
