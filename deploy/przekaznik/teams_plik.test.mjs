// Plik z Teams pobierany przez centralę z tokenem bota: przepustka, certyfikat i to, dokąd token nigdy nie idzie.
// Uruchom: node --test deploy/przekaznik/teams_plik.test.mjs
// Bez Cloudflare i bez Microsoftu: sieć to atrapa podana w argumencie.
import assert from 'node:assert/strict';
import { beforeEach, test } from 'node:test';
import { pobierzSurowo, trzebaSurowo } from './surowy_http.js';
import { adresObrazuDozwolony, adresPlikuDozwolony, plikDoTeams, plikZTeams, wyczyscTokenyPlikow, zPrzepustkami, zPrzepustkaWysylki } from './teams_plik.js';

const PLIK = 'application/vnd.microsoft.teams.file.download.info';
const ADRES = "https://firma-my.sharepoint.com/personal/ania/_layouts/15/download.aspx?UniqueId=1&n=1";
const ORG = 'org-pliku';
const pem = (nazwa, b) => `-----BEGIN ${nazwa}-----\n${Buffer.from(b).toString('base64').match(/.{1,64}/g).join('\n')}\n-----END ${nazwa}-----\n`;
const para = await crypto.subtle.generateKey(
  { name: 'RSA-PSS', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' },
  true,
  ['sign', 'verify'],
);
const DER = Buffer.from('udawany certyfikat');
const env = {
  TEAMS_APP_ID: 'app-1',
  TEAMS_APP_PASSWORD: 'haslo-bota',
  TEAMS_CERT: pem('CERTIFICATE', DER),
  TEAMS_CERT_KLUCZ: pem('PRIVATE KEY', await crypto.subtle.exportKey('pkcs8', para.privateKey)),
};

let siec = [];
beforeEach(() => {
  siec = [];
  wyczyscTokenyPlikow();
});

/** Atrapa sieci: Microsoft daje token, a pliki odpowiadają według `odp` (adres → Response). */
const siecZ = (odp, token = () => Response.json({ access_token: 'TOKEN-PLIKU', expires_in: 3600 })) => async (adres, opcje) => {
  siec.push({ adres, token: opcje.headers.authorization, ...opcje });
  return adres.startsWith('https://login.microsoftonline.com/') ? token() : odp(adres);
};
const doPlikow = () => siec.filter((r) => !r.adres.startsWith('https://login.'));
const dalej = (gdzie) => new Response(null, { status: 302, headers: { location: gdzie } });

const wiadomosc = (plik = {}, typ = 'personal') => ({
  type: 'message',
  conversation: { conversationType: typ },
  attachments: [{ contentType: PLIK, name: 'raport.csv', content: { downloadUrl: ADRES, tenantId: ORG }, ...plik }],
});
const przepustka = async (plik) => (await zPrzepustkami(wiadomosc(plik), env, 'org-rozmowy')).attachments[0].przepustka;
const tokenBota = async () => 'TOKEN-BOTA';
const prosba = (d, sieć, e = env) =>
  plikZTeams(new Request('https://centrala.test/teams/plik', { method: 'POST', body: typeof d === 'string' ? d : JSON.stringify(d) }), e, tokenBota, sieć);

test('przepustkę dostaje tylko plik z rozmowy prywatnej, na adres OneDrive albo SharePoint', async () => {
  assert.match(await przepustka(), /^org-pliku~\d+~[\w-]{43}$/);
  assert.match(await przepustka({ content: { downloadUrl: ADRES } }), /^org-rozmowy~/); // plik bez swojej organizacji
  const obca = { przepustka: 'podrzucona' };
  assert.equal(await przepustka({ ...obca, content: { downloadUrl: 'https://zly.pl/x' } }), undefined);
  assert.equal(await przepustka({ ...obca, contentType: 'image/*' }), undefined);
  assert.equal((await zPrzepustkami(wiadomosc(obca, 'channel'), env, 'o')).attachments[0].przepustka, undefined);
  const edycja = { type: 'messageUpdate' };
  assert.equal(await zPrzepustkami(edycja, env, 'o'), edycja);
});

test('dozwolone adresy plików', () => {
  assert.ok(adresPlikuDozwolony(ADRES));
  for (const zly of [
    'http://firma.sharepoint.com/x',
    'https://sharepoint.com.zly.pl/x',
    'https://zlysharepoint.com/x',
    'https://firma.sharepoint.com@zly.pl/x',
    'https://firma.sharepoint.com:8443/x',
    'nie adres',
    undefined,
  ])
    assert.ok(!adresPlikuDozwolony(zly), String(zly));
});

test('plik przychodzi z tokenem dla swojego hosta, a adres idzie bez zmian', async () => {
  const p = await przepustka();
  const siecOk = siecZ(() => new Response('a;b', { headers: { 'content-type': 'text/csv' } }));
  const r = await prosba({ adres: ADRES, przepustka: p }, siecOk);
  assert.equal(r.status, 200);
  assert.equal(await r.text(), 'a;b');
  assert.equal(r.headers.get('content-type'), 'text/csv');
  assert.deepEqual(doPlikow().map((x) => [x.adres, x.token, x.redirect]), [[ADRES, 'Bearer TOKEN-PLIKU', 'manual']]);

  const [t] = siec;
  assert.equal(t.adres, `https://login.microsoftonline.com/${ORG}/oauth2/v2.0/token`);
  assert.equal(t.body.get('scope'), 'https://firma-my.sharepoint.com/.default');
  assert.equal(t.body.get('client_secret'), null); // hasłem Microsoft od marca nie da tokenu pliku
  const [g, d, podpis] = t.body.get('client_assertion').split('.');
  const json = (x) => JSON.parse(Buffer.from(x, 'base64url'));
  const odcisk = Buffer.from(await crypto.subtle.digest('SHA-256', DER)).toString('base64url');
  assert.deepEqual(json(g), { alg: 'PS256', typ: 'JWT', 'x5t#S256': odcisk });
  assert.equal(json(d).aud, t.adres);
  assert.deepEqual([json(d).iss, json(d).sub], ['app-1', 'app-1']);
  const ok = await crypto.subtle.verify({ name: 'RSA-PSS', saltLength: 32 }, para.publicKey, Buffer.from(podpis, 'base64url'), Buffer.from(`${g}.${d}`));
  assert.ok(ok);

  await prosba({ adres: ADRES, przepustka: p }, siecOk);
  assert.equal(siec.length, 3); // drugi plik z tego samego miejsca: token z pamięci
});

test('token nie idzie do obcego hosta, także po przekierowaniu', async () => {
  const p = await przepustka();
  for (const obcy of ['https://zly.pl/x', 'http://firma-my.sharepoint.com/x', 'https://login.microsoftonline.com.zly.pl/']) {
    siec = [];
    const r = await prosba({ adres: ADRES, przepustka: p }, siecZ(() => dalej(obcy)));
    assert.equal(r.status, 403);
    assert.deepEqual(doPlikow().map((x) => x.adres), [ADRES]); // pod obcy adres nie poszło nic
  }
  siec = [];
  const inny = 'https://inna.sharepoint.com/x';
  const r = await prosba({ adres: ADRES, przepustka: p }, siecZ((a) => (a === ADRES ? dalej('/dalej') : a === inny ? new Response('x') : dalej(inny))));
  assert.equal(await r.text(), 'x');
  assert.deepEqual(doPlikow().map((x) => x.token), ['Bearer TOKEN-PLIKU', 'Bearer TOKEN-PLIKU', undefined]);
  siec = [];
  assert.equal((await prosba({ adres: ADRES, przepustka: p }, siecZ(() => dalej(ADRES)))).status, 403); // pętla
  assert.equal(doPlikow().length, 4);
});

test('bez naszej, ważnej przepustki na ten adres centrala nic nie pobiera', async () => {
  const p = await przepustka();
  const [org, do_, podpis] = p.split('~');
  const zle = [
    { adres: ADRES },
    { adres: ADRES, przepustka: `inna-org~${do_}~${podpis}` },
    { adres: ADRES, przepustka: `${org}~${Number(do_) + 1}~${podpis}` },
    { adres: ADRES, przepustka: `${p}~x` },
    { adres: 'https://firma-my.sharepoint.com/inny', przepustka: p },
    { adres: 'https://zly.pl/x', przepustka: p },
    { adres: [ADRES], przepustka: p },
    'null',
  ];
  for (const d of zle) assert.equal((await prosba(d, siecZ(() => new Response('x')))).status, 403, JSON.stringify(d));
  assert.equal((await prosba('nie json', siecZ(() => new Response('x')))).status, 400);
  assert.equal((await prosba({ adres: ADRES, przepustka: p }, siecZ(() => new Response('x')), { ...env, TEAMS_APP_PASSWORD: 'inne' })).status, 403);
  const zegar = Date.now;
  Date.now = () => zegar() + 31 * 24 * 3600 * 1000;
  try {
    assert.equal((await prosba({ adres: ADRES, przepustka: p }, siecZ(() => new Response('x')))).status, 403);
  } finally {
    Date.now = zegar;
  }
  assert.equal(siec.length, 0);
});

test('bez certyfikatu 503, odmowa Microsoftu 403, chwilowy kłopot 502', async () => {
  const d = { adres: ADRES, przepustka: await przepustka() };
  assert.equal((await prosba(d, siecZ(() => new Response('x')), { ...env, TEAMS_CERT: '' })).status, 503);
  assert.equal(siec.length, 0);
  const zapisy = [];
  const log = console.log;
  console.log = (x) => zapisy.push(x);
  try {
    for (const [ms, my] of [[401, 403], [404, 403], [410, 403], [429, 502], [500, 502]]) {
      assert.equal((await prosba(d, siecZ(() => new Response('', { status: ms })))).status, my);
      assert.equal(zapisy.pop(), `{"teams_plik":${ms}}`); // sam kod
    }
    wyczyscTokenyPlikow();
    assert.equal((await prosba(d, siecZ(() => new Response('x'), () => Response.json({ error: 'x' }, { status: 401 })))).status, 502);
  } finally {
    console.log = log;
  }
  assert.ok(zapisy.length === 1 && !zapisy[0].includes('sharepoint'));
});

// --- adres z apostrofem: fetch by go zmienił ----------------------------------------------------------------------------
const ADRES_Z_APOSTROFEM = "https://firma-my.sharepoint.com/_api/plik?guid='ab-1'&path='~tmp%2FO%27N%20x'";
/** Atrapa połączenia: zapisuje wysłane bajty i oddaje odpowiedź w porcjach po `po` bajtów. */
const gniazdo = (odpowiedz, po = 7) => {
  const g = { wyslane: '', hosty: [], zamkniete: 0 };
  g.polacz = async (host) => {
    g.hosty.push(host);
    const b = Buffer.from(odpowiedz);
    let i = 0;
    return {
      readable: new ReadableStream({
        pull(s) {
          if (i >= b.length) return s.close();
          s.enqueue(new Uint8Array(b.subarray(i, i + po)));
          i += po;
        },
      }),
      writable: new WritableStream({
        write(x) {
          g.wyslane += Buffer.from(x).toString();
        },
      }),
      close: async () => {
        g.zamkniete++;
      },
    };
  };
  return g;
};

test('adres z apostrofem dochodzi do Microsoftu bez zmian, z tokenem', async () => {
  assert.ok(trzebaSurowo(ADRES_Z_APOSTROFEM) && !trzebaSurowo(ADRES));
  const przepustka = (await zPrzepustkami(wiadomosc({ content: { downloadUrl: ADRES_Z_APOSTROFEM } }), env, 'o')).attachments[0].przepustka;
  const g = gniazdo('HTTP/1.1 200 OK\r\nContent-Type: text/csv\r\nTransfer-Encoding: chunked\r\n\r\n3\r\na;b\r\nA;x=1\r\n0123456789\r\n0\r\n\r\n');
  const d = new Request('https://c.test/teams/plik', { method: 'POST', body: JSON.stringify({ adres: ADRES_Z_APOSTROFEM, przepustka }) });
  const r = await plikZTeams(d, env, tokenBota, siecZ(() => assert.fail('nie przez fetch')), (a, n) => pobierzSurowo(a, n, g.polacz));
  assert.equal(r.status, 200);
  assert.equal(await r.text(), 'a;b0123456789');
  assert.deepEqual(g.hosty, ['firma-my.sharepoint.com']);
  const [pierwsza, ...naglowki] = g.wyslane.split('\r\n');
  assert.equal(pierwsza, "GET /_api/plik?guid='ab-1'&path='~tmp%2FO%27N%20x' HTTP/1.1");
  assert.ok(naglowki.includes('authorization: Bearer TOKEN-PLIKU') && naglowki.includes('host: firma-my.sharepoint.com'));
  assert.equal(g.zamkniete, 1);
});

test('przekierowanie na adres z apostrofem: token tylko do tego samego hosta', async () => {
  const p = await przepustka();
  for (const [cel, token] of [["https://firma-my.sharepoint.com/x?a='1'", 'Bearer TOKEN-PLIKU'], ["https://inna.sharepoint.com/x?a='1'", undefined]]) {
    const surowe = [];
    const d = new Request('https://c.test/teams/plik', { method: 'POST', body: JSON.stringify({ adres: ADRES, przepustka: p }) });
    const r = await plikZTeams(d, env, tokenBota, siecZ(() => dalej(cel)), async (a, n) => (surowe.push([a, n.authorization]), new Response('x')));
    assert.equal(await r.text(), 'x');
    assert.deepEqual(surowe, [[cel, token]]);
  }
});

test('surowe pobieranie: długość, przekierowanie, urwany plik i podstępny adres', async () => {
  const daj = (odp, adres = ADRES_Z_APOSTROFEM) => pobierzSurowo(adres, {}, gniazdo(odp).polacz);
  assert.equal(await (await daj('HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\nabcNADMIAR')).text(), 'abc');
  assert.equal(await (await daj('HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n')).text(), '');
  assert.equal(await (await daj('HTTP/1.1 200 OK\r\n\r\ndo końca')).text(), 'do końca');
  const p = await daj('HTTP/1.1 302 Found\r\nLocation: https://x.sharepoint.com/y\r\nContent-Length: 0\r\n\r\n');
  assert.deepEqual([p.status, p.headers.get('location')], [302, 'https://x.sharepoint.com/y']);
  await assert.rejects((await daj('HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nabc')).text());
  await assert.rejects((await daj('HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n9\r\nabc')).text());
  await assert.rejects(daj('śmieci'));
  for (const zly of ["https://firma.sharepoint.com/a\r\nx: y'", "https://firma.sharepoint.com\\@zly.pl/'", "https://a@firma.sharepoint.com/'", "http://firma.sharepoint.com/'"])
    await assert.rejects(daj('HTTP/1.1 200 OK\r\n\r\n', zly), /zły adres/);
});

// --- plik od Kamila do OneDrive osoby -----------------------------------------------------------------------------------
const zgoda = (info = {}, reszta = {}) => ({
  type: 'invoke',
  name: 'fileConsent/invoke',
  value: { action: 'accept', uploadInfo: { uploadUrl: ADRES_Z_APOSTROFEM, tenantId: ORG, ...info }, ...reszta },
});
const naWysylke = async (...x) => (await zPrzepustkaWysylki(zgoda(...x), env, 'org-rozmowy')).value.uploadInfo.przepustka;
const oddaj = (adres, przepustka, polacz, { tresc = '%PDF', e = env, siec: s = siecZ(() => assert.fail('nie przez fetch')) } = {}) =>
  plikDoTeams(
    new Request('https://c.test/teams/plik', {
      method: 'PUT',
      headers: { 'x-plik-adres': adres, 'x-plik-przepustka': przepustka || '', 'content-length': String(tresc.length) },
      body: tresc,
    }),
    e,
    s,
    (a, n, _, b) => pobierzSurowo(a, n, polacz, b),
  );

test('plik od Kamila idzie z tokenem tylko pod adres z kliknięcia „Zezwól”', async () => {
  const g = gniazdo('HTTP/1.1 201 Created\r\nContent-Length: 2\r\n\r\n{}');
  assert.equal((await oddaj(ADRES_Z_APOSTROFEM, await naWysylke(), g.polacz)).status, 200);
  const [glowa, tresc] = g.wyslane.split('\r\n\r\n');
  const linie = glowa.split('\r\n');
  assert.equal(linie[0], "PUT /_api/plik?guid='ab-1'&path='~tmp%2FO%27N%20x' HTTP/1.1");
  for (const l of ['authorization: Bearer TOKEN-PLIKU', 'content-length: 4', 'content-range: bytes 0-3/4']) assert.ok(linie.includes(l), l);
  assert.equal(tresc, '%PDF');
  assert.deepEqual(g.hosty, ['firma-my.sharepoint.com']);
});

test('wysyłka: przekierowania nie śledzi, a bez właściwej przepustki nic nie wysyła', async () => {
  const obcy = gniazdo('HTTP/1.1 302 Found\r\nLocation: https://zly.pl/x\r\n\r\n');
  assert.equal((await oddaj(ADRES_Z_APOSTROFEM, await naWysylke(), obcy.polacz)).status, 502);
  assert.deepEqual(obcy.hosty, ['firma-my.sharepoint.com']);
  assert.equal((await oddaj(ADRES_Z_APOSTROFEM, await naWysylke(), gniazdo('HTTP/1.1 401 Nie\r\n\r\n').polacz)).status, 403);

  const g = gniazdo('HTTP/1.1 201 Created\r\n\r\n');
  const p = await naWysylke();
  const doPobrania = await przepustka({ content: { downloadUrl: ADRES_Z_APOSTROFEM, tenantId: ORG } });
  assert.equal((await oddaj(ADRES_Z_APOSTROFEM, doPobrania, g.polacz)).status, 403); // przepustka na pobranie nie wysyła
  assert.equal((await prosba({ adres: ADRES_Z_APOSTROFEM, przepustka: p }, siecZ(() => new Response('x')))).status, 403); // i odwrotnie
  assert.equal((await oddaj(ADRES, p, g.polacz)).status, 403);
  assert.equal((await oddaj('https://zly.pl/x', p, g.polacz)).status, 403);
  assert.equal((await oddaj(ADRES_Z_APOSTROFEM, p, g.polacz, { e: { ...env, TEAMS_CERT_KLUCZ: '' } })).status, 503);
  assert.deepEqual(g.hosty, []);
  assert.equal(await naWysylke({ przepustka: 'podrzucona', uploadUrl: 'https://zly.pl/x' }), undefined);
  assert.equal(await naWysylke({ przepustka: 'podrzucona' }, { action: 'decline' }), undefined);
  const inne = { type: 'invoke', name: 'adaptiveCard/action' };
  assert.equal(await zPrzepustkaWysylki(inne, env, 'o'), inne);
});

// --- obraz wklejony do wiadomości -----------------------------------------------------------------------------------------
const OBRAZ = 'https://smba.trafficmanager.net/emea/v3/attachments/abc/views/original';
const wklejony = async (adres = OBRAZ, typ = 'personal') =>
  (await zPrzepustkami(wiadomosc({ contentType: 'image/*', content: undefined, contentUrl: adres }, typ), env, 'org-rozmowy')).attachments[0].przepustka;

test('wklejony obraz przychodzi z tokenem bota, bez certyfikatu, także z kanału', async () => {
  const bezCert = { ...env, TEAMS_CERT: '', TEAMS_CERT_KLUCZ: '' };
  for (const typ of ['personal', 'channel']) {
    siec = [];
    const r = await prosba({ adres: OBRAZ, przepustka: await wklejony(OBRAZ, typ) }, siecZ(() => new Response('png', { headers: { 'content-type': 'image/png' } })), bezCert);
    assert.deepEqual([r.status, await r.text(), r.headers.get('content-type')], [200, 'png', 'image/png']);
    assert.deepEqual(siec.map((x) => [x.adres, x.token]), [[OBRAZ, 'Bearer TOKEN-BOTA']]);
  }
});

test('token bota idzie tylko po obraz z Bot Connectora', async () => {
  for (const zly of [
    'https://zly.pl/v3/attachments/abc',
    'https://smba.trafficmanager.net.zly.pl/v3/attachments/abc',
    'https://xsmba.trafficmanager.net/v3/attachments/abc',
    'https://smba.trafficmanager.net/emea/v3/conversations/x',
    'http://smba.trafficmanager.net/emea/v3/attachments/abc',
  ]) {
    assert.ok(!adresObrazuDozwolony(zly), zly);
    assert.equal(await wklejony(zly), undefined);
  }
  const p = await wklejony();
  for (const obcy of ['https://zly.pl/x', ADRES, 'https://smba.trafficmanager.net/emea/v3/conversations/x']) {
    siec = [];
    assert.equal((await prosba({ adres: OBRAZ, przepustka: p }, siecZ(() => dalej(obcy)))).status, 403);
    assert.deepEqual(siec.map((x) => x.adres), [OBRAZ]);
  }
  siec = [];
  assert.equal((await prosba({ adres: OBRAZ, przepustka: await przepustka() }, siecZ(() => new Response('x')))).status, 403);
  assert.equal((await prosba({ adres: `${OBRAZ}?x`, przepustka: p }, siecZ(() => new Response('x')))).status, 403);
  assert.equal(siec.length, 0);
});
