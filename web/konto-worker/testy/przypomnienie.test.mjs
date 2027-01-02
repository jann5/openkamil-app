import test from 'node:test';
import assert from 'node:assert/strict';
import { coGodzine, obsluz } from '../worker.js';
import { KONIEC } from '../przypomnienie.js';
import { DOBA, MIN, Mac, Swiat } from './atrapy.mjs';

const GODZ = 60 * MIN;
const JA = 'ja@example.com';
const zapisz = (s, mail, d = {}, opcje) => s.zapytaj('POST', 'przypomnij', { mail, jezyk: 'pl', ...d }, opcje);
const wlacz = (env = {}) => new Swiat({ PRZYPOMNIENIE: 'wylaczone', ...env });
const wiersze = s => s.env.BAZA.db.prepare('SELECT * FROM przypomnienia ORDER BY zapisano, email').all();
async function zapisanych(ile, env) {
  const s = wlacz(env);
  for (let i = 0; i < ile; i++) assert.equal((await zapisz(s, `osoba${i}@example.com`, {}, { ip: `198.51.${i >> 8}.${i & 255}` })).status, 200);
  return s;
}
const start = s => { s.env.PRZYPOMNIENIE = 'wlaczone'; };
const godzina = async s => { await s.porzadki(); s.teraz += GODZ; };
/** Jak program pocztowy albo przeglądarka z maila: bez naszego nagłówka. */
async function zMaila(s, metoda, adres) {
  const r = await obsluz(new Request(adres, { method: metoda, headers: { 'cf-connecting-ip': '192.0.2.9' }, ...(metoda === 'POST' ? { body: new URLSearchParams({ 'List-Unsubscribe': 'One-Click' }) } : {}) }), s.env, s.teraz);
  return { status: r.status, html: await r.text() };
}
const link = m => /https:\S+przypomnienie\/usun\S+/.exec(m.text)[0];

test('zapis: tylko mail, język i data, a powtórka wygląda tak samo i niczego nie wysyła', async () => {
  const s = wlacz();
  const pierwszy = await zapisz(s, ' Ja@Example.com ');
  const drugi = await zapisz(s, JA, { jezyk: 'en' });
  assert.deepEqual(pierwszy, { status: 200, ok: true });
  assert.deepEqual(drugi, pierwszy);
  const w = wiersze(s);
  assert.equal(w.length, 1);
  assert.deepEqual(Object.keys(w[0]), ['znak', 'email', 'jezyk', 'zapisano', 'wyslano']);
  assert.deepEqual([w[0].email, w[0].jezyk, w[0].wyslano], [JA, 'en', null]);
  await zapisz(s, 'ja+1@example.com'); // ta sama skrzynka, więc nadal jeden mail
  assert.equal(s.ile('przypomnienia'), 1);
  assert.ok(!JSON.stringify(s.env.BAZA.db.prepare('SELECT * FROM limity').all()).match(/example|203\.0/));
  assert.equal(s.maile.length, 0);
});

test('zły adres, cudza strona i za duże żądanie', async () => {
  const s = wlacz();
  for (const mail of ['', 'ja', 'ja@example', 'a@b.pl, c@d.pl', null, { a: 1 }]) assert.equal((await zapisz(s, mail)).status, 400);
  assert.equal((await zapisz(s, JA, {}, { naglowki: { 'x-openkamil': '0' } })).status, 403);
  assert.equal((await zapisz(s, JA, {}, { naglowki: { origin: 'https://obca.example' } })).status, 403);
  assert.equal((await zapisz(s, JA, { x: 'a'.repeat(2000) })).status, 413);
  assert.equal(s.ile('przypomnienia'), 0);
});

test('limit: 20 prób na godzinę z jednej sieci, inni zapisują się dalej', async () => {
  const s = wlacz();
  for (let i = 0; i < 20; i++) assert.equal((await zapisz(s, `a${i}@example.com`)).status, 200);
  const stop = await zapisz(s, 'nowy@example.com');
  assert.deepEqual([stop.status, stop.kod], [429, 'za_duzo_prob']);
  assert.equal((await zapisz(s, 'nowy@example.com', {}, { ip: '198.51.100.7' })).status, 200);
  s.teraz += GODZ;
  assert.equal((await zapisz(s, 'jeszcze@example.com')).status, 200);
});

test('wysyłka jest domyślnie wyłączona i data jej nie włącza', async () => {
  const s = await zapisanych(3);
  s.teraz = Date.UTC(2027, 0, 26, 12);
  await godzina(s);
  delete s.env.PRZYPOMNIENIE;
  await godzina(s);
  assert.equal(s.maile.length, 0);
});

test('po włączeniu każdy dostaje jeden mail w swoim języku, a zapisy się zamykają', async () => {
  const s = wlacz();
  await zapisz(s, JA);
  await zapisz(s, 'me@example.com', { jezyk: 'en' });
  start(s);
  for (let i = 0; i < 4; i++) await godzina(s);
  assert.deepEqual(s.maile.map(m => m.to).sort(), [JA, 'me@example.com']);
  const [pl, en] = [JA, 'me@example.com'].map(a => s.maile.find(m => m.to === a));
  assert.match(pl.text, /https:\/\/openkamil\.com\/pl\/#pobierz/);
  assert.match(en.text, /https:\/\/openkamil\.com\/#pobierz/);
  // Zatwierdzona treść: powitanie i mały druk są w obu wersjach maila.
  for (const [m, witaj, druk] of [[pl, 'Cześć, tu Kamil!', 'Piszę tylko ten jeden raz'], [en, 'Hi, Kamil here!', 'I am writing only this once']]) {
    assert.ok(m.text.startsWith(`${witaj}\n\n`));
    assert.ok(m.text.includes(druk) && m.html.includes(`>${witaj}</h1>`) && m.html.includes(druk));
  }
  assert.equal(pl.headers['List-Unsubscribe'], `<${link(pl)}>`);
  assert.ok(!link(pl).includes('example.com') && !link(pl).includes('@'));
  assert.equal((await zapisz(s, 'pozny@example.com')).status, 410);
  // Po skasowaniu listy i wyłączeniu przełącznika ten sam adres nadal nie dostanie drugiego maila.
  s.env.PRZYPOMNIENIE = 'wylaczone';
  s.teraz += 8 * DOBA;
  await s.porzadki();
  assert.equal(s.ile('przypomnienia'), 0);
  assert.equal((await zapisz(s, JA)).status, 410);
});

test('przerwanie w każdym miejscu i ponowienie: nikt nie dostaje dwóch maili', async () => {
  const s = await zapisanych(12);
  start(s);
  const wyslane = [];
  let nr = 0;
  // Co trzecia wysyłka wychodzi, ale Worker pada, zanim się o tym dowie.
  s.env.POCZTA.send = async m => { wyslane.push(m.to); nr += 1; if (nr % 3 === 0) throw new Error('przerwane'); };
  for (let i = 0; i < 5; i++) await godzina(s);
  assert.equal(wyslane.length, 12);
  assert.equal(new Set(wyslane).size, 12);

  // Baza pada zaraz po wpisaniu znaku: ten adres przepada, ale reszta idzie raz.
  const t = await zapisanych(3);
  start(t);
  const { prepare } = t.env.BAZA;
  let padlo = false;
  t.env.BAZA.prepare = q => { if (!padlo && q.includes("VALUES (?1, 1, ?2) ON CONFLICT (klucz) DO UPDATE SET ile = ile + 1")) { padlo = true; throw new Error('baza'); } return prepare(q); };
  for (let i = 0; i < 3; i++) await godzina(t);
  assert.ok(padlo);
  assert.equal(t.maile.length, 2);
  assert.equal(new Set(t.maile.map(m => m.to)).size, 2);
});

test('dwa przebiegi naraz nie biorą tego samego adresu', async () => {
  const s = await zapisanych(20);
  start(s);
  const { send } = s.env.POCZTA;
  s.env.POCZTA.send = async m => { await new Promise(r => setTimeout(r, 1)); return send(m); };
  await Promise.all([1, 2, 3].map(() => coGodzine({ ...s.env, BAZA: { ...s.env.BAZA, batch: async l => { for (const z of l) await z.run(); } } }, s.teraz)));
  assert.equal(s.maile.length, 20);
  assert.equal(new Set(s.maile.map(m => m.to)).size, 20);
});

test('pewna odmowa oddaje adres kolejce, skrzynka z błędem nie zatrzymuje innych, awaria kończy partię', async () => {
  const s = await zapisanych(6);
  start(s);
  const { send } = s.env.POCZTA;
  const blad = code => async () => { throw Object.assign(new Error('x'), { code }); };
  s.env.POCZTA.send = blad('E_DAILY_LIMIT_EXCEEDED');
  await godzina(s);
  assert.equal(s.ile('przypomnienia', 'wyslano IS NULL'), 6);
  s.env.PRZYPOMNIENIE = 'wylaczone'; // nic nie wyszło, więc zapisy znów są otwarte
  assert.equal((await zapisz(s, 'osoba0@example.com')).status, 200);
  start(s);
  let raz = true;
  s.env.POCZTA.send = m => (raz ? (raz = false, blad('E_RECIPIENT_SUPPRESSED')()) : send(m));
  s.env.PRZYPOMNIENIA_NA_GODZINE = '2';
  await godzina(s);
  assert.equal(s.maile.length, 1);
  s.env.PRZYPOMNIENIA_NA_GODZINE = '50';
  s.env.POCZTA.send = blad('E_INTERNAL_SERVER_ERROR');
  await godzina(s);
  assert.equal(s.ile('przypomnienia', 'wyslano IS NULL'), 1);
});

test('źle podłączona domena nadawcy nie zużywa całej partii', async () => {
  const s = await zapisanych(10);
  start(s);
  s.env.POCZTA.send = async () => { throw Object.assign(new Error('x'), { code: 'E_RECIPIENT_NOT_ALLOWED' }); };
  await godzina(s);
  assert.equal(s.ile('przypomnienia', 'wyslano IS NULL'), 7);
});

test('kody mają pierwszeństwo: z doby zostaje dla nich miejsce, a ich limit na godzinę się nie zmienia', async () => {
  const s = await zapisanych(60, { MAILE_NA_GODZINE: '60', POCZTA_NA_DOBE: '50', DLA_KODOW: '20', PRZYPOMNIENIA_NA_GODZINE: '10' });
  for (let i = 0; i < 5; i++) assert.equal((await s.kod(`k${i}@example.com`, { ip: `192.0.2.${i}` })).status, 200);
  start(s);
  for (let i = 0; i < 6; i++) await godzina(s);
  const przypomnienia = () => s.maile.filter(m => m.headers['List-Unsubscribe']).length;
  assert.equal(przypomnienia(), 25); // 50 - 20 dla kodów - 5 kodów, które już wyszły
  for (let i = 0; i < 60; i++) assert.equal((await s.kod(`n${i}@example.com`, { ip: `192.0.3.${i}` })).status, 200);
  assert.equal((await s.kod('za-duzo@example.com', { ip: '192.0.4.1' })).status, 503);
  await godzina(s);
  assert.equal(przypomnienia(), 25);
  s.teraz += 25 * GODZ;
  for (let i = 0; i < 4; i++) await godzina(s);
  assert.equal(przypomnienia(), 55);
});

test('próba wysyła tylko na adresy testowe i nie zamyka zapisów', async () => {
  const s = await zapisanych(3, { TEST_ADRESY: 'osoba1@example.com, nikt@example.com' });
  s.env.PRZYPOMNIENIE = 'proba';
  await godzina(s);
  await godzina(s);
  assert.deepEqual(s.maile.map(m => m.to), ['osoba1@example.com']);
  assert.equal((await zapisz(s, 'nowy@example.com')).status, 200);
  delete s.env.TEST_ADRESY;
  await godzina(s);
  assert.equal(s.maile.length, 1);
});

test('link z maila: wejście nic nie kasuje, kliknięcie usuwa, drugi raz mówi prawdę', async () => {
  const s = await zapisanych(2);
  start(s);
  await godzina(s);
  const adres = link(s.maile[0]);
  for (let i = 0; i < 3; i++) assert.match((await zMaila(s, 'GET', adres)).html, /<button>Usuń mój adres<\/button>/);
  assert.equal(s.ile('przypomnienia'), 2);
  assert.match((await zMaila(s, 'POST', adres)).html, /Usunięty/);
  assert.equal(s.ile('przypomnienia'), 1);
  for (const m of ['GET', 'POST']) assert.equal((await zMaila(s, m, adres)).status, 410);
  assert.equal((await zMaila(s, 'POST', 'https://openkamil.com/konto/przypomnienie/usun')).status, 410);
  assert.equal(s.ile('przypomnienia'), 1);
});

test('adresy znikają 7 dni po wysyłce, a bez wysyłki 28 lutego', async () => {
  const s = await zapisanych(2, { PRZYPOMNIENIA_NA_GODZINE: '1' });
  start(s);
  await s.porzadki();
  s.env.PRZYPOMNIENIE = 'wylaczone';
  s.teraz += 7 * DOBA - MIN;
  await s.porzadki();
  assert.equal(s.ile('przypomnienia'), 2);
  s.teraz += MIN;
  await s.porzadki();
  assert.equal(s.ile('przypomnienia'), 1);
  s.teraz = KONIEC - MIN;
  await s.porzadki();
  assert.equal(s.ile('przypomnienia'), 1);
  assert.equal(new Date(KONIEC).toLocaleString('sv-SE', { timeZone: 'Europe/Warsaw' }), '2027-02-28 00:00:00');
  s.teraz = KONIEC;
  start(s);
  await s.porzadki();
  assert.equal(s.ile('przypomnienia'), 0);
  assert.equal(s.maile.length, 1);
  s.env.PRZYPOMNIENIE = 'wylaczone';
  assert.equal((await zapisz(s, JA)).status, 410);
});

test('usunięcie konta kasuje też przypomnienie na ten adres, cudze zostaje', async () => {
  const s = wlacz();
  await zapisz(s, 'ja+lista@example.com');
  await zapisz(s, 'inny@example.com');
  const mac = await new Mac('Mac Studio').zaloguj(s, JA);
  assert.equal((await s.zapytaj('POST', 'usun-konto', { jezyk: 'pl', ...(await mac.zgoda(s, 'usun', JA)) }, { sesja: mac.sesja })).usuniete, true);
  assert.deepEqual(wiersze(s).map(w => w.email), ['inny@example.com']);
});
