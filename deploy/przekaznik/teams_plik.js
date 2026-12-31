// Plik wysłany Kamilowi w rozmowie prywatnej w Teams, gdy Microsoft nie da go już bez tokenu.
//
// Microsoft (bots-filesv4, zmiana ważna od 1 marca 2027): link do pliku działa tylko z tokenem aplikacji bota dla hosta
// tego pliku, a token wzięty hasłem bota jest odrzucany. Trzeba certyfikatu dodanego do rejestracji bota.
//
// Taki token otwiera pliki, które bot dostał od wszystkich osób w organizacji, więc nigdy nie idzie na komputer
// człowieka. Centrala bierze plik sama i od razu oddaje go dalej, niczego nie zapisując:
// 1. Do pliku w aktywności (sprawdzonej tokenem Microsoftu) dopisuje przepustkę: podpis adresu, organizacji i terminu.
// 2. Komputer najpierw pobiera plik prosto z Microsoftu. Dopiero gdy ten odmówi, wysyła tu adres z przepustką.
// 3. Token idzie tylko do hosta z podpisanego adresu. Przekierowanie na inny host dostaje zapytanie bez tokenu
//    i tylko wtedy, gdy to też OneDrive albo SharePoint.
//
// Tak samo w drugą stronę: gdy człowiek zezwoli na plik od Kamila, a OneDrive nie przyjmie go bez tokenu, komputer
// oddaje plik centrali (PUT), a ona wysyła go pod podpisany adres. Przepustka na pobranie nie pozwala wysłać i odwrotnie.
//
// Obraz wklejony do wiadomości (zrzut ekranu) leży w Bot Connectorze i wymaga zwykłego tokenu bota, tego od wysyłki
// wiadomości. Idzie tą samą drogą, ale bez certyfikatu, a jego token tylko do hosta Bot Connectora.
//
// Sekrety Workera: TEAMS_CERT (certyfikat, PEM) i TEAMS_CERT_KLUCZ (jego klucz prywatny, PEM „PRIVATE KEY”). Bez nich
// centrala nie pobiera plików i zostaje sam link od Teams.

import { pobierzSurowo, trzebaSurowo } from './surowy_http.js';

const PLIK_TEAMS = 'application/vnd.microsoft.teams.file.download.info';
const HOSTY_PLIKOW = ['.sharepoint.com', '.sharepoint-df.com', '.sharepoint.us', '.sharepoint.de'];
const HOSTY_OBRAZOW = ['smba.trafficmanager.net', '.botframework.com', '.teams.microsoft.com'];
const ORGANIZACJA = /^[0-9a-zA-Z._-]{1,64}$/;
const WAZNOSC_S = 30 * 24 * 3600; // tyle prośba może czekać w kolejce na włączenie komputera
const WAZNOSC_WYSYLKI_S = 3600; // komputer wysyła od razu po kliknięciu „Zezwól”
const MAX_WYSYLKA = 50 * 1024 * 1024; // tyle co MAX_WYSYLKA w kanaly/teams.py
const MAX_CIALO = 16 * 1024;
const MAX_PRZEKIEROWAN = 3;
const MAX_TOKENOW = 500;

const enc = new TextEncoder();
const b64url = (b) =>
  btoa(String.fromCharCode(...new Uint8Array(b)))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
const zB64url = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
const zPem = (s) => Uint8Array.from(atob(String(s).replace(/-----[^-]+-----/g, '').replace(/\s+/g, '')), (c) => c.charCodeAt(0));
const teraz = () => Math.floor(Date.now() / 1000);

/** Adres po https bez portu i bez danych logowania, albo null. */
function bezpieczny(adres) {
  try {
    const u = new URL(adres);
    return u.protocol === 'https:' && !u.port && !u.username && !u.password ? u : null;
  } catch {
    return null;
  }
}

export const adresPlikuDozwolony = (adres) => HOSTY_PLIKOW.some((h) => bezpieczny(adres)?.hostname.endsWith(h));

export function adresObrazuDozwolony(adres) {
  const u = bezpieczny(adres);
  return !!u && u.pathname.includes('/attachments/') && HOSTY_OBRAZOW.some((h) => (h[0] === '.' ? u.hostname.endsWith(h) : u.hostname === h));
}

// --- przepustki -------------------------------------------------------------------------------------------------------
const kluczPrzepustek = (env) =>
  crypto.subtle.importKey('raw', enc.encode(`plik-z-teams\n${env.TEAMS_APP_PASSWORD}`), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign', 'verify']);
const podpisywane = (co, adres, org, do_) => enc.encode(JSON.stringify([co, adres, org, do_]));

async function nowaPrzepustka(co, adres, org, waznosc, env) {
  const do_ = teraz() + waznosc;
  const podpis = await crypto.subtle.sign('HMAC', await kluczPrzepustek(env), podpisywane(co, adres, org, do_));
  return `${org}~${do_}~${b64url(podpis)}`;
}

const organizacja = (podana, rozmowy) => (ORGANIZACJA.test(String(podana || '')) ? String(podana) : rozmowy);

/** Kliknięcie „Zezwól” na karcie pliku z przepustką na wysłanie go do OneDrive. */
export async function zPrzepustkaWysylki(a, env, tenant) {
  if (a?.name !== 'fileConsent/invoke' || !a.value?.uploadInfo) return a;
  const { przepustka: _obca, ...info } = a.value.uploadInfo;
  if (a.value.action === 'accept' && adresPlikuDozwolony(info.uploadUrl))
    info.przepustka = await nowaPrzepustka('wyslij', info.uploadUrl, organizacja(info.tenantId, tenant), WAZNOSC_WYSYLKI_S, env);
  return { ...a, value: { ...a.value, uploadInfo: info } };
}

/** Aktywność z przepustkami do plików z rozmowy prywatnej i do wklejonych obrazów. `tenant`: organizacja rozmowy, gdy plik nie podaje swojej. */
export async function zPrzepustkami(a, env, tenant) {
  if (a?.type !== 'message' || !Array.isArray(a.attachments)) return a;
  const prywatna = a.conversation?.conversationType === 'personal';
  const attachments = [];
  for (const z of a.attachments) {
    const { przepustka: _obca, ...plik } = z || {};
    const adres = plik.content?.downloadUrl;
    if (prywatna && plik.contentType === PLIK_TEAMS && adresPlikuDozwolony(adres)) {
      plik.przepustka = await nowaPrzepustka('pobierz', adres, organizacja(plik.content.tenantId, tenant), WAZNOSC_S, env);
    } else if (String(plik.contentType || '').startsWith('image/') && adresObrazuDozwolony(plik.contentUrl)) {
      plik.przepustka = await nowaPrzepustka('obraz', plik.contentUrl, tenant, WAZNOSC_S, env);
    }
    attachments.push(plik);
  }
  return { ...a, attachments };
}

/** Organizacja pliku, gdy przepustka jest nasza, ważna i dla tego adresu. Inaczej null. */
async function organizacjaZ(co, przepustka, adres, env) {
  const [org, do_, podpis, reszta] = String(przepustka || '').split('~');
  if (!ORGANIZACJA.test(org || '') || !/^\d{1,12}$/.test(do_ || '') || !/^[\w-]{43}$/.test(podpis || '') || reszta !== undefined) return null;
  if (Number(do_) < teraz()) return null;
  const ok = await crypto.subtle.verify('HMAC', await kluczPrzepustek(env), zB64url(podpis), podpisywane(co, adres, org, Number(do_)));
  return ok ? org : null;
}

// --- token pliku ------------------------------------------------------------------------------------------------------
const tokeny = new Map(); // „organizacja host” → {wartosc, do_}

export function wyczyscTokenyPlikow() {
  tokeny.clear();
}

/** Podpisane certyfikatem potwierdzenie, że to nasz bot (client assertion, PS256). */
async function potwierdzenie(env, odbiorca) {
  const odcisk = await crypto.subtle.digest('SHA-256', zPem(env.TEAMS_CERT));
  const klucz = await crypto.subtle.importKey('pkcs8', zPem(env.TEAMS_CERT_KLUCZ), { name: 'RSA-PSS', hash: 'SHA-256' }, false, ['sign']);
  const t = teraz();
  const glowa = { alg: 'PS256', typ: 'JWT', 'x5t#S256': b64url(odcisk) };
  const dane = { aud: odbiorca, iss: env.TEAMS_APP_ID, sub: env.TEAMS_APP_ID, jti: crypto.randomUUID(), iat: t, nbf: t, exp: t + 300 };
  const tresc = [glowa, dane].map((x) => b64url(enc.encode(JSON.stringify(x)))).join('.');
  return `${tresc}.${b64url(await crypto.subtle.sign({ name: 'RSA-PSS', saltLength: 32 }, klucz, enc.encode(tresc)))}`;
}

async function tokenPliku(env, org, host, pobierz) {
  const nazwa = `${org} ${host}`;
  const jest = tokeny.get(nazwa);
  if (jest && jest.do_ - 300 > teraz()) return jest.wartosc;
  const adres = `https://login.microsoftonline.com/${encodeURIComponent(org)}/oauth2/v2.0/token`;
  const r = await pobierz(adres, {
    method: 'POST',
    redirect: 'manual',
    headers: { 'content-type': 'application/x-www-form-urlencoded' },
    body: new URLSearchParams({
      grant_type: 'client_credentials',
      client_id: env.TEAMS_APP_ID,
      client_assertion_type: 'urn:ietf:params:oauth:client-assertion-type:jwt-bearer',
      client_assertion: await potwierdzenie(env, adres),
      scope: `https://${host}/.default`,
    }),
  });
  const d = await r.json().catch(() => ({}));
  if (!d.access_token) throw new Error(`Microsoft nie dał tokenu pliku (${r.status})`);
  if (tokeny.size >= MAX_TOKENOW) tokeny.delete(tokeny.keys().next().value);
  tokeny.set(nazwa, { wartosc: d.access_token, do_: teraz() + Number(d.expires_in || 3600) });
  return d.access_token;
}

// --- plik -------------------------------------------------------------------------------------------------------------
const odpowiedz = (status, tekst) => new Response(tekst, { status, headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' } });

/** Microsoft nie dał albo nie przyjął pliku. W logu sam kod, bez adresu pliku, organizacji i osoby. */
function odmowa(co, kod) {
  console.log(JSON.stringify({ [co]: kod }));
  return [401, 403, 404, 410].includes(kod) ? odpowiedz(403, `Microsoft odmówił (${kod}).`) : odpowiedz(502, `Microsoft odpowiedział ${kod}.`);
}

/** POST /teams/plik {adres, przepustka}: treść pliku. 4xx i 503: tego pliku tędy nie będzie; 502: można ponowić. */
export async function plikZTeams(req, env, tokenBota, pobierz = fetch, surowo = pobierzSurowo) {
  const cialo = await req.text();
  if (cialo.length > MAX_CIALO) return odpowiedz(413, 'Za duże.');
  let d;
  try {
    d = JSON.parse(cialo);
  } catch {
    return odpowiedz(400, 'Zła treść.');
  }
  const adres = d?.adres;
  if (!env.TEAMS_APP_ID || !env.TEAMS_APP_PASSWORD) return odpowiedz(503, 'Nieskonfigurowane.');
  const obraz = adresObrazuDozwolony(adres);
  const dozwolony = obraz ? adresObrazuDozwolony : adresPlikuDozwolony;
  const org = typeof adres === 'string' && dozwolony(adres) ? await organizacjaZ(obraz ? 'obraz' : 'pobierz', d.przepustka, adres, env) : null;
  if (!org) return odpowiedz(403, 'Zła przepustka.');
  if (!obraz && (!env.TEAMS_CERT || !env.TEAMS_CERT_KLUCZ)) return odpowiedz(503, 'Nieskonfigurowane.');
  try {
    const host = new URL(adres).hostname;
    const token = await (obraz ? tokenBota(env, pobierz) : tokenPliku(env, org, host, pobierz));
    let cel = adres;
    for (let i = 0; i <= MAX_PRZEKIEROWAN; i++) {
      const zTokenem = new URL(cel).hostname === host;
      const headers = zTokenem ? { authorization: `Bearer ${token}` } : {};
      const r = await (trzebaSurowo(cel) ? surowo(cel, headers) : pobierz(cel, { redirect: 'manual', headers }));
      if (r.status >= 300 && r.status < 400) {
        const dokad = r.headers.get('location') || '';
        cel = /^https:\/\//i.test(dokad) ? dokad : new URL(dokad, cel).href;
        if (!dozwolony(cel)) {
          console.log(JSON.stringify({ teams_plik: 'przekierowanie', kod: r.status }));
          return odpowiedz(403, 'Przekierowanie poza pliki Microsoftu.'); // zwykle strona logowania
        }
        continue;
      }
      if (!r.ok) return odmowa('teams_plik', r.status);
      const naglowki = { 'content-type': r.headers.get('content-type') || 'application/octet-stream', 'cache-control': 'no-store' };
      return new Response(r.body, { headers: naglowki });
    }
    return odpowiedz(403, 'Za dużo przekierowań.');
  } catch (e) {
    console.log(JSON.stringify({ teams_plik: String(e?.message || e).slice(0, 80).replace(/https?:\S+/g, '') })); // bez adresu pliku
    return odpowiedz(502, 'Nie udało się pobrać pliku.');
  }
}

/** PUT /teams/plik, treść pliku w ciele, adres i przepustka w nagłówkach. Kody jak wyżej, 200: plik jest w OneDrive. */
export async function plikDoTeams(req, env, pobierz = fetch, surowo = pobierzSurowo) {
  const adres = req.headers.get('x-plik-adres') || '';
  if (!env.TEAMS_APP_ID || !env.TEAMS_APP_PASSWORD) return odpowiedz(503, 'Nieskonfigurowane.');
  const org = adresPlikuDozwolony(adres) ? await organizacjaZ('wyslij', req.headers.get('x-plik-przepustka'), adres, env) : null;
  if (!org) return odpowiedz(403, 'Zła przepustka.');
  const n = Number(req.headers.get('content-length'));
  if (!Number.isInteger(n) || n < 1 || !req.body) return odpowiedz(400, 'Pusty plik.');
  if (n > MAX_WYSYLKA) return odpowiedz(413, 'Za duże.');
  if (!env.TEAMS_CERT || !env.TEAMS_CERT_KLUCZ) return odpowiedz(503, 'Nieskonfigurowane.');
  try {
    const token = await tokenPliku(env, org, new URL(adres).hostname, pobierz);
    // Zawsze surowo: adresy wysyłki mają apostrofy, a przekierowania nie śledzimy, więc token i plik idą tylko tu.
    const naglowki = { authorization: `Bearer ${token}`, 'content-length': n, 'content-range': `bytes 0-${n - 1}/${n}` };
    const r = await surowo(adres, naglowki, undefined, req.body);
    await r.body?.cancel();
    return r.ok ? odpowiedz(200, 'Wysłane.') : odmowa('teams_plik_wysylka', r.status);
  } catch (e) {
    console.log(JSON.stringify({ teams_plik_wysylka: String(e?.message || e).slice(0, 80).replace(/https?:\S+/g, '') })); // bez adresu
    return odpowiedz(502, 'Nie udało się wysłać pliku.');
  }
}
