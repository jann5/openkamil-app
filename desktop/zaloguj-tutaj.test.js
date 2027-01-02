'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { EventEmitter } = require('node:events');
const { utworz, adresStrony, zapakuj, zaszyfruj, MAKS_PACZKI, CZESC } = require('./zaloguj-tutaj');
const { przyjmij, doWyslania } = require('./logowanie_osobne');

const glowna = (h) => h.split('.').slice(-2).join('.');
const STRONA = 'https://konto.sklep.pl';
const ciastko = (z = {}) => ({ name: 'sid', value: 'tajne', domain: '.sklep.pl', path: '/', secure: true, httpOnly: true, hostOnly: false, session: true, ...z });
const chwila = () => new Promise((r) => setImmediate(r));

test('otwieramy tylko https w sieci, bez loginu w adresie', () => {
  assert.equal(adresStrony(`${STRONA}/login?a=1`).href, `${STRONA}/login?a=1`);
  for (const zly of ['http://sklep.pl/', 'https://localhost/x', 'https://127.0.0.1:47615/', 'https://[::1]/', 'https://a:b@sklep.pl/', 'file:///etc/passwd', 'javascript:1', '', null, {}])
    assert.equal(adresStrony(zly), null, String(zly));
});

test('wysyłamy tylko tę stronę, a odbiorca sprawdza wszystko od nowa', () => {
  const nasze = doWyslania([ciastko(), ciastko({ name: 'obce', domain: '.reklama.com' }), ciastko({ name: 'cf_clearance' })], 'konto.sklep.pl', glowna);
  assert.deepEqual(nasze.map((c) => c.name), ['sid']);
  const u = new URL(`${STRONA}/login`);
  const d = { ciastka: [ciastko(), ciastko({ domain: '.bank.pl' })], magazyn: { zrodlo: STRONA, wpisy: [['k', 'v']] }, cel: `${STRONA}/panel?token=tajne#x` };
  const w = przyjmij(d, u, glowna, 0);
  assert.deepEqual(w.ciastka.map((c) => [c.url, c.httpOnly, c.expirationDate]), [['https://sklep.pl/', true, 30 * 86400]]);
  assert.deepEqual(w.magazyn, [['k', 'v']]);
  assert.equal(w.cel, `${STRONA}/panel`);
  for (const zle of [
    null, {}, { ciastka: 'x' }, { ciastka: Array(151).fill(ciastko()) }, { ciastka: [ciastko({ domain: '.bank.pl' })] },
    { ciastka: [ciastko()], magazyn: { zrodlo: 'https://bank.pl', wpisy: [] } }, { ciastka: [ciastko()], magazyn: { zrodlo: STRONA, wpisy: [['k', 1]] } },
    { ciastka: [ciastko()], magazyn: { zrodlo: STRONA, wpisy: [['k', 'x'.repeat(262145)]] } },
  ]) assert.equal(przyjmij(zle, u, glowna), null);
  assert.equal(przyjmij({ ciastka: [ciastko()], cel: 'https://bank.pl/a' }, u, glowna).cel, '');
  assert.equal(przyjmij({ ciastka: [ciastko()], cel: `${STRONA}/` }, u, glowna).cel, '');
});

test('za duże zalogowanie traci największe wpisy, a nie ciasteczka', () => {
  const wpisy = [['maly', 'x'], ['wielki', 'ż'.repeat(MAKS_PACZKI)], ['sredni', 'y'.repeat(1000)]];
  const b = zapakuj({ ciastka: [ciastko()], magazyn: { zrodlo: STRONA, wpisy }, cel: '' }, 'konto.sklep.pl', glowna);
  const d = JSON.parse(b.toString());
  assert.deepEqual(d.magazyn.wpisy.map(([k]) => k), ['maly', 'sredni']);
  assert.equal(d.ciastka.length, 1);
  assert.equal(zapakuj({ ciastka: [], magazyn: null, cel: '' }, 'konto.sklep.pl', glowna), null);
});

function odszyfruj(ecdh, { pokoj, urz, bilet, nr }, adres, p) {
  const k = Buffer.from(crypto.hkdfSync('sha256', ecdh.computeSecret(Buffer.from(p.klucz, 'base64url')), nr, `openkamil-logowanie|${pokoj}|${urz}|${bilet}`, 32));
  const b = Buffer.from(p.czesci.join(''), 'base64url');
  const d = crypto.createDecipheriv('aes-256-gcm', k, b.subarray(0, 12));
  d.setAAD(Buffer.from(`${nr}|${adres}|zalogowanie`));
  d.setAuthTag(b.subarray(-16));
  return Buffer.concat([d.update(b.subarray(12, -16)), d.final()]).toString();
}

test('szyfrogram otwiera tylko tamten Kamil i tylko dla tej strony', () => {
  const kamil = crypto.createECDH('prime256v1');
  kamil.generateKeys();
  const k = { pokoj: 'p', urz: 'u', bilet: 'b', nr: 'n', klucz: kamil.getPublicKey('base64url') };
  const p = zaszyfruj(k, STRONA, Buffer.from('tajne'.repeat(60000)));
  assert.ok(p.czesci.length > 1 && p.czesci.every((c) => c.length <= CZESC));
  // Samo „tajne” trafia się w 400 tys. losowych znaków raz na ok. 2000 prób, więc szukamy długiego kawałka.
  const jawne = 'tajne'.repeat(10);
  const razem = p.czesci.join('');
  assert.ok(!razem.includes(jawne) && !Buffer.from(razem, 'base64url').includes(jawne));
  assert.equal(odszyfruj(kamil, k, STRONA, p), 'tajne'.repeat(60000));
  assert.throws(() => odszyfruj(kamil, k, 'https://inna.pl', p));
  assert.throws(() => odszyfruj(kamil, { ...k, urz: 'obce' }, STRONA, p));
});

function scena(opcje = {}) {
  const s = { zdarzenia: [], zamkniete: 0, pokazane: 0 };
  const wc = new EventEmitter();
  wc.isDestroyed = () => Boolean(s.zniszczone);
  wc.send = (_k, d) => s.zdarzenia.push(d);
  const otworz = (o) => {
    let koniec;
    const wynik = new Promise((r) => (koniec = r));
    s.okno = o;
    s.udostepnij = () => o.udostepnij(async () => ({ ciastka: [ciastko()], magazyn: null, cel: '' }));
    s.sukces = () => koniec({ ok: true });
    return { wynik, pokaz: () => (s.pokazane += 1), zamknij: () => ((s.zamkniete += 1), koniec({ ok: false, anulowano: true })) };
  };
  return { s, wc, t: utworz({ otworz, domenaGlowna: glowna, ...opcje }) };
}
const KLUCZ = () => {
  const e = crypto.createECDH('prime256v1');
  return { pokoj: 'p', urz: 'u', bilet: 'b', nr: 'n', klucz: e.generateKeys('base64url') };
};

test('zalogowanie wychodzi dopiero po kliknięciu, jako szyfrogram; nieudana wysyłka zostawia okno', async () => {
  const { s, wc, t } = scena();
  const { id } = t.zacznij(wc, `${STRONA}/login`);
  assert.deepEqual(await t.paczka(id, KLUCZ()), { blad: 'zamkniete' });
  const pierwsza = s.udostepnij();
  assert.deepEqual(s.zdarzenia, [{ id, co: 'udostepnij' }]);
  assert.deepEqual(await t.paczka('inne', KLUCZ()), { blad: 'zamkniete' });
  assert.deepEqual(await t.paczka(id, { ...KLUCZ(), klucz: 'zly' }), { blad: 'klucz' });
  const p = await t.paczka(id, KLUCZ());
  assert.ok(p.czesci.length === 1 && !JSON.stringify(p).includes('tajne'));
  t.wynik(id, { ok: false, tekst: 'nie' });
  assert.deepEqual(await pierwsza, { ok: false, tekst: 'nie' });
  assert.equal(s.zamkniete, 0);
  const druga = s.udostepnij();
  t.wynik(id, { ok: true });
  assert.equal((await druga).ok, true);
  s.sukces();
  await chwila();
  assert.deepEqual(s.zdarzenia.at(-1), { id, co: 'zamkniete', udane: true });
  assert.equal(wc.eventNames().length, 0);
});

test('okno znika, gdy aplikacja się zamyka, pada, wczytuje od nowa albo minie czas', async () => {
  for (const zd of [['destroyed'], ['render-process-gone'], ['did-start-navigation', {}, 'x', false, true]]) {
    const { s, wc, t } = scena();
    t.zacznij(wc, STRONA);
    wc.emit('did-start-navigation', {}, 'x', true, true); // zwykłe przejście w aplikacji
    assert.equal(s.zamkniete, 0);
    wc.emit(...zd);
    assert.equal(s.zamkniete, 1);
    await chwila();
  }
  const { s, wc, t } = scena({ najdluzejMs: 5 });
  t.zacznij(wc, STRONA);
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(s.zamkniete, 1);
});

test('wysyłka bez odpowiedzi kończy się błędem, a nowe okno zamyka poprzednie', async () => {
  const { s, wc, t } = scena({ naUdostepnijMs: 5 });
  const a = t.zacznij(wc, STRONA);
  assert.equal((await s.udostepnij()).ok, false);
  const b = t.zacznij(wc, STRONA);
  assert.notEqual(a.id, b.id);
  assert.equal(s.zamkniete, 1);
  await chwila();
  t.pokaz(b.id);
  t.pokaz(a.id);
  assert.equal(s.pokazane, 1);
  t.zamknij('undefined');
  assert.equal(s.zamkniete, 1);
});
