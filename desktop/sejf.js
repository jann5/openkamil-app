// Sejf haseł Kamila: loginy, hasła, klucze kodów 2FA i notatki do stron, zaszyfrowane kluczem systemu (pęk kluczy na Macu,
// DPAPI na Windows). Gdy szyfrowania systemu brak (np. Linux bez pęku kluczy), aplikacja szyfruje własnym kluczem
// z pliku w katalogu danych (AES-256-GCM): słabiej niż system, ale hasła nie leżą jawnym tekstem.
// Hasło zna tylko aplikacja. Kamil (model AI) widzi stronę, login i to, czy jest klucz 2FA. Hasło i kod wpisuje
// aplikacja prosto w pole na karcie przeglądarki Kamila, i to tylko na stronie, dla której je zapisano (ochrona przed
// podróbkami). Odpowiedzi mostu do Kamila przechodzą przez zakryjTajne(): gdyby strona pokazała hasło, Kamil go nie dostanie.
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { t } = require('./teksty-aplikacji');

// W języku aplikacji: błąd widzi człowiek w oknie, a Kamil w wyniku narzędzia.
const bledy = () => t().przegladarka.bledy;

const PLIK = 'sejf.json';
const PLIK_KLUCZA = 'sejf.klucz';
const NAJWIECEJ = 2000;
const NAJWIEKSZY_IMPORT = 4 * 1024 * 1024;
const ZAKRYTE = '[ukryte hasło]';

/** „https://www.olx.pl/konto” albo „OLX.pl” → „olx.pl”. Pusty tekst, gdy to nie wygląda na stronę. */
function strona(tekst) {
  let t = String(tekst || '').trim().toLowerCase();
  if (!t) return '';
  if (!/^[a-z][a-z0-9+.-]*:\/\//.test(t)) t = `https://${t}`;
  let host = '';
  try {
    const u = new URL(t);
    if (u.protocol !== 'https:' && u.protocol !== 'http:') return '';
    host = u.hostname;
  } catch {
    return '';
  }
  host = host.replace(/^www\./, '').replace(/\.$/, '');
  // Co najmniej nazwa i domena (olx.pl) albo localhost do testów; bez spacji i dziwnych znaków.
  if (!(host === 'localhost' || /^([a-z0-9-]+\.)+[a-z0-9-]{2,}$/.test(host) || /^\d{1,3}(\.\d{1,3}){3}$/.test(host))) return '';
  return host;
}

// Końcówki, pod którymi różne osoby mają własne strony: domena główna ma wtedy jeden człon więcej
// (sklep.com.pl, ania.github.io). Bez zewnętrznej listy, więc tylko najczęstsze.
const DWUCZLONOWE = new Set([
  // Polska
  'com.pl', 'net.pl', 'org.pl', 'edu.pl', 'gov.pl', 'info.pl', 'biz.pl', 'waw.pl', 'krakow.pl', 'wroclaw.pl', 'poznan.pl',
  'gda.pl', 'lodz.pl', 'szczecin.pl', 'lublin.pl', 'katowice.pl', 'bialystok.pl', 'mil.pl', 'nom.pl', 'shop.pl', 'priv.pl',
  'media.pl', 'mazury.pl', 'slask.pl', 'pomorze.pl', 'olsztyn.pl', 'torun.pl', 'radom.pl', 'kielce.pl', 'rzeszow.pl',
  'opole.pl', 'gniezno.pl', 'zgora.pl', 'tm.pl', 'sos.pl', 'auto.pl', 'agro.pl', 'atm.pl', 'pc.pl', 'mail.pl',
  'realestate.pl', 'sklep.pl', 'targi.pl', 'turystyka.pl', 'travel.pl', 'gmina.pl', 'powiat.pl', 'starostwo.gov.pl',
  // świat
  'co.uk', 'org.uk', 'ac.uk', 'gov.uk', 'me.uk', 'ltd.uk', 'plc.uk', 'net.uk', 'sch.uk', 'nhs.uk',
  'com.au', 'net.au', 'org.au', 'edu.au', 'gov.au', 'co.nz', 'org.nz', 'net.nz', 'govt.nz',
  'co.jp', 'ne.jp', 'or.jp', 'ac.jp', 'go.jp', 'co.za', 'org.za', 'gov.za', 'co.in', 'net.in', 'org.in', 'gov.in',
  'co.kr', 'or.kr', 'go.kr', 'com.cn', 'net.cn', 'org.cn', 'gov.cn', 'com.hk', 'com.tw', 'com.sg', 'com.my',
  'com.br', 'net.br', 'org.br', 'gov.br', 'com.mx', 'com.ar', 'com.co', 'com.pe', 'com.tr', 'gov.tr',
  'com.ua', 'org.ua', 'gov.ua', 'co.il', 'org.il', 'co.id', 'or.id', 'com.ph', 'com.vn', 'co.th', 'in.th',
  'com.eg', 'com.sa', 'com.pk', 'com.ng', 'co.ke', 'com.es', 'com.pt', 'com.gr', 'com.ro', 'co.at', 'or.at', 'gv.at',
  'co.hu', 'com.cy', 'com.mt',
  // usługi, w których każdy ma własną poddomenę: hasło tylko dla tej jednej
  'github.io', 'gitlab.io', 'bitbucket.io', 'vercel.app', 'netlify.app', 'pages.dev', 'web.app', 'firebaseapp.com',
  'herokuapp.com', 'appspot.com', 'blogspot.com', 'azurewebsites.net', 'cloudfront.net', 'onrender.com', 'fly.dev',
  'workers.dev', 'wordpress.com', 'wixsite.com', 'myshopify.com', 'tumblr.com', 'glitch.me', 'ngrok-free.app',
  'ngrok.io', 'ngrok.app', 'surge.sh', 'readthedocs.io', 'webflow.io', 'squarespace.com', 'weebly.com', 'replit.app',
  'repl.co', 'deno.dev', 'railway.app', 'up.railway.app', 'azurestaticapps.net', 'cloudapp.net', 'amazonaws.com',
  'elasticbeanstalk.com', 'neocities.org', 'carrd.co', 'substack.com', 'framer.website', 'notion.site', 'codeberg.page',
]);

const toIp = (h) => /^\d{1,3}(\.\d{1,3}){3}$/.test(h);

/** Część adresu, pod którą zapisujemy hasło: login.otomoto.pl → otomoto.pl, sklep.com.pl → sklep.com.pl. */
function domenaGlowna(host) {
  const h = strona(host);
  if (!h || h === 'localhost' || toIp(h)) return h;
  const czlony = h.split('.');
  let ile = 2;
  while (ile < czlony.length && DWUCZLONOWE.has(czlony.slice(-ile).join('.'))) ile += 1;
  return czlony.slice(-ile).join('.');
}

/** Czy `host` to sama końcówka (co.uk, github.io), pod którą są strony różnych ludzi. */
const samaKoncowka = (host) => DWUCZLONOWE.has(host);

/**
 * Czy hasło zapisane dla `wpis` pasuje do hosta karty. Ta sama strona i jej poddomeny zawsze; przez https także
 * strony z tą samą domeną główną (hasło z login.olx.pl pasuje na www.olx.pl i odwrotnie), ale nigdy podróbki
 * (olx.pl.zlo.com, fakeolx.pl) ani sąsiedzi pod wspólną końcówką (ania.github.io i ola.github.io).
 */
function pasuje(wpis, hostKarty, protokol = 'https:') {
  const h = strona(hostKarty);
  if (!h || !wpis || samaKoncowka(wpis)) return false;
  if (h === wpis || h.endsWith(`.${wpis}`)) return true;
  if (protokol !== 'https:') return false;
  const g = domenaGlowna(h);
  return g === domenaGlowna(wpis) && g !== 'localhost' && !toIp(g);
}

// --- kody 2FA (TOTP, RFC 6238) ------------------------------------------------------------------------------------------
const ALFABET32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';

function zBase32(tekst) {
  const s = String(tekst || '').toUpperCase().replace(/[\s-]/g, '').replace(/=+$/, '');
  if (!s || /[^A-Z2-7]/.test(s)) return null;
  let bity = 0;
  let wart = 0;
  const bajty = [];
  for (const z of s) {
    wart = ((wart << 5) | ALFABET32.indexOf(z)) & 0xffff;
    bity += 5;
    if (bity >= 8) {
      bajty.push((wart >>> (bity - 8)) & 0xff);
      bity -= 8;
    }
  }
  return Buffer.from(bajty);
}

/** Klucz 2FA z tekstu: sam klucz (base32, jak pod kodem QR) albo adres otpauth://totp/… z kodu QR. Rzuca błąd. */
function ustawienia2fa(tekst) {
  const t = String(tekst || '').trim();
  let sekret = t;
  let cyfry = 6;
  let okres = 30;
  let algorytm = 'sha1';
  if (/^otpauth:/i.test(t)) {
    let u;
    try {
      u = new URL(t);
    } catch {
      throw new Error(bledy().otpauth);
    }
    if (u.hostname.toLowerCase() !== 'totp') throw new Error(bledy().tylkoTotp);
    sekret = u.searchParams.get('secret') || '';
    if (u.searchParams.has('digits')) cyfry = Number(u.searchParams.get('digits'));
    if (u.searchParams.has('period')) okres = Number(u.searchParams.get('period'));
    if (u.searchParams.has('algorithm')) algorytm = String(u.searchParams.get('algorithm')).toLowerCase();
  }
  const klucz = zBase32(sekret);
  if (!klucz || klucz.length < 10) throw new Error(bledy().klucz2fa);
  if (!Number.isInteger(cyfry) || cyfry < 6 || cyfry > 8) throw new Error(bledy().cyfry2fa);
  if (!Number.isInteger(okres) || okres < 10 || okres > 300) throw new Error(bledy().okres2fa);
  if (!['sha1', 'sha256', 'sha512'].includes(algorytm)) throw new Error(bledy().algorytm2fa);
  return { klucz, cyfry, okres, algorytm, sekret: sekret.toUpperCase().replace(/[\s-]/g, '').replace(/=+$/, '') };
}

/** Bieżący kod 2FA i ile sekund jeszcze ważny. */
function kod2fa(tekst, czasMs = Date.now()) {
  const u = ustawienia2fa(tekst);
  const t = Math.floor(czasMs / 1000);
  const licznik = Buffer.alloc(8);
  licznik.writeBigUInt64BE(BigInt(Math.floor(t / u.okres)));
  const h = crypto.createHmac(u.algorytm, u.klucz).update(licznik).digest();
  const o = h[h.length - 1] & 15;
  const n = (h.readUInt32BE(o) & 0x7fffffff) % 10 ** u.cyfry;
  return { kod: String(n).padStart(u.cyfry, '0'), zostalo: u.okres - (t % u.okres) };
}

// --- szyfr z pliku, gdy systemu brak ------------------------------------------------------------------------------------
function szyfrPlikowy(katalog) {
  const plik = path.join(katalog, PLIK_KLUCZA);
  let klucz = null;
  function wez(tworz) {
    if (klucz) return klucz;
    try {
      const b = fs.readFileSync(plik);
      if (b.length === 32) return (klucz = b);
      throw new Error('uszkodzony klucz sejfu');
    } catch (e) {
      if (e.code !== 'ENOENT') throw e;
    }
    if (!tworz) throw new Error('brak klucza sejfu');
    fs.mkdirSync(katalog, { recursive: true });
    try {
      fs.writeFileSync(plik, crypto.randomBytes(32), { mode: 0o600, flag: 'wx' });
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
    }
    return wez(false);
  }
  return {
    szyfruj(t) {
      const iv = crypto.randomBytes(12);
      const c = crypto.createCipheriv('aes-256-gcm', wez(true), iv);
      const ct = Buffer.concat([c.update(String(t), 'utf8'), c.final()]);
      return Buffer.concat([iv, c.getAuthTag(), ct]);
    },
    odszyfruj(b) {
      if (b.length < 28) throw new Error('uszkodzony wpis');
      const d = crypto.createDecipheriv('aes-256-gcm', wez(false), b.subarray(0, 12));
      d.setAuthTag(b.subarray(12, 28));
      return Buffer.concat([d.update(b.subarray(28)), d.final()]).toString('utf8');
    },
  };
}

// --- CSV (eksport haseł z Chrome, Firefoksa, Safari, Bitwardena, 1Password, Proton Pass) --------------------------------
function czytajCsv(tekst) {
  const t = String(tekst).replace(/^﻿/, '');
  const wiersze = [];
  let wiersz = [];
  let pole = '';
  let cudzyslow = false;
  for (let i = 0; i < t.length; i += 1) {
    const z = t[i];
    if (cudzyslow) {
      if (z === '"' && t[i + 1] === '"') {
        pole += '"';
        i += 1;
      } else if (z === '"') cudzyslow = false;
      else pole += z;
    } else if (z === '"' && pole === '') cudzyslow = true;
    else if (z === ',') {
      wiersz.push(pole);
      pole = '';
    } else if (z === '\n' || z === '\r') {
      if (z === '\r' && t[i + 1] === '\n') i += 1;
      wiersz.push(pole);
      wiersze.push(wiersz);
      wiersz = [];
      pole = '';
    } else pole += z;
  }
  if (pole !== '' || wiersz.length) {
    wiersz.push(pole);
    wiersze.push(wiersz);
  }
  return wiersze.filter((w) => w.some((p) => p.trim() !== ''));
}

// Hasło może należeć do wybranych przeglądarek Kamila (`przegladarki`: ich id). Bez tego pola działa w każdej. Dzięki temu
// ta sama strona ma w „Firma A” inne konto niż w „Firma B”, a hasło z prywatnej przeglądarki nie trafia do zespołu.
const ID_PRZEGLADARKI = /^(glowna|[0-9a-f]{32})$/;
const przypisanie = (idy) => [...new Set((Array.isArray(idy) ? idy : []).filter((x) => ID_PRZEGLADARKI.test(x)))].sort();
const wspolnaPrzegladarka = (a, b) => (a.length && b.length ? a.some((x) => b.includes(x)) : a.length === b.length);

const KOLUMNY = {
  strona: ['url', 'login_uri', 'website', 'web site', 'uri', 'urls', 'login url', 'adres', 'strona'],
  login: ['username', 'login_username', 'user name', 'login', 'user', 'email', 'e-mail', 'nazwa użytkownika'],
  haslo: ['password', 'login_password', 'hasło', 'haslo'],
  notatki: ['note', 'notes', 'notatki', 'extra', 'comments'],
  klucz2fa: ['totp', 'otpauth', 'login_totp', 'otp', 'one-time password', '2fa'],
  rodzaj: ['type'],
};

const wolnoW = (w, przegladarka) => !w.przegladarki?.length || w.przegladarki.includes(przegladarka);
const waga = (w, przegladarka) => (!przegladarka ? 0 : !wolnoW(w, przegladarka) ? 0 : w.przegladarki.length ? 2 : 1);

// --- sejf -------------------------------------------------------------------------------------------------------------
/**
 * Sejf w katalogu danych. `szyfruj(tekst) -> Buffer` i `odszyfruj(Buffer) -> tekst` daje aplikacja (szyfrowanie systemu);
 * testy podają własne. Bez szyfrowania systemu: z `zapasowy` własny klucz z pliku, bez niego sejf nic nie zapisze.
 */
function utworz({ katalog, szyfruj, odszyfruj, zapasowy = false }) {
  const plik = path.join(katalog, PLIK);
  const plikowy = szyfrPlikowy(katalog);
  const systemowy = typeof szyfruj === 'function';
  const rodzaj = systemowy ? 'system' : zapasowy ? 'plik' : null;

  // Zaszyfrowana wartość: base64 (system) albo „p1:” + base64 (klucz z pliku).
  const zaszyfruj = (t) => (systemowy ? szyfruj(t).toString('base64') : `p1:${plikowy.szyfruj(t).toString('base64')}`);
  const rozszyfruj = (w) => {
    if (w.startsWith('p1:')) return plikowy.odszyfruj(Buffer.from(w.slice(3), 'base64'));
    if (typeof odszyfruj !== 'function') throw new Error('szyfrowanie systemu jest niedostępne');
    return odszyfruj(Buffer.from(w, 'base64'));
  };

  let pamiec = null; // { znak, wpisy }: ostatnio przeczytany plik
  const jawne = new Map(); // zaszyfrowana wartość -> odszyfrowana (tylko do zakrywania w odpowiedziach mostu)

  function czytaj() {
    let znak = '';
    try {
      const st = fs.statSync(plik);
      znak = `${st.mtimeMs}:${st.size}`;
    } catch {
      return [];
    }
    if (pamiec?.znak === znak) return pamiec.wpisy;
    let wpisy = [];
    try {
      const d = JSON.parse(fs.readFileSync(plik, 'utf8'));
      const tekstLubNic = (v) => v === undefined || typeof v === 'string';
      wpisy = (Array.isArray(d?.wpisy) ? d.wpisy : []).filter(
        (w) =>
          w &&
          typeof w.id === 'string' &&
          strona(w.strona) === w.strona &&
          typeof w.login === 'string' &&
          typeof w.haslo === 'string' &&
          tekstLubNic(w.klucz2fa) &&
          tekstLubNic(w.notatki),
      );
    } catch {
      wpisy = [];
    }
    jawne.clear();
    pamiec = { znak, wpisy };
    return wpisy;
  }

  function zapisz(wpisy) {
    fs.mkdirSync(katalog, { recursive: true });
    const tymczasowy = `${plik}.${process.pid}.tmp`;
    fs.writeFileSync(tymczasowy, `${JSON.stringify({ wersja: 2, wpisy }, null, 1)}\n`, { mode: 0o600 });
    fs.renameSync(tymczasowy, plik);
    pamiec = null;
  }

  const jawnie = (wartosc) => {
    if (!wartosc) return '';
    if (!jawne.has(wartosc)) jawne.set(wartosc, rozszyfruj(wartosc));
    return jawne.get(wartosc);
  };

  const bezHasla = (w) => ({
    id: w.id,
    strona: w.strona,
    login: w.login,
    dodano: w.dodano || '',
    zmieniono: w.zmieniono || '',
    dwuetapowe: Boolean(w.klucz2fa),
    notatki: Boolean(w.notatki),
    przegladarki: przypisanie(w.przegladarki),
  });

  /** Zapisany wpis dla tej strony i loginu. Bez podanego przypisania: ten do każdej przeglądarki albo jedyny taki. */
  const taSama = (wpisy, host, login, idy) => {
    const takie = wpisy.filter((w) => w.strona === host && w.login === login);
    const ogolny = takie.find((w) => !przypisanie(w.przegladarki).length);
    if (idy?.length) return takie.find((w) => wspolnaPrzegladarka(przypisanie(w.przegladarki), idy)) || ogolny;
    return ogolny || (idy === undefined && takie.length === 1 ? takie[0] : undefined);
  };

  const czytelny = (w) => {
    try {
      rozszyfruj(w.haslo); // bez pamiętania: lista w oknie nie trzyma haseł w pamięci
      if (w.klucz2fa) rozszyfruj(w.klucz2fa);
      return true;
    } catch {
      return false;
    }
  };

  const dzisiaj = () => new Date().toISOString().slice(0, 10);

  function sprawdzDane({ strona: s, login, haslo, klucz2fa, notatki, przegladarki }, { wymagajHasla }) {
    if (!rodzaj) throw new Error(bledy().szyfrowanie);
    const host = strona(s);
    if (!host) throw new Error(bledy().podajAdres);
    if (samaKoncowka(host)) throw new Error(bledy().koncowka(host));
    const l = String(login ?? '').trim();
    const h = haslo === undefined || haslo === null ? '' : String(haslo);
    if (wymagajHasla && !h) throw new Error(bledy().podajHaslo);
    if (l.length > 300 || h.length > 1000) throw new Error(bledy().zaDlugie);
    let k;
    if (klucz2fa !== undefined && klucz2fa !== null) {
      k = String(klucz2fa).trim();
      if (k) ustawienia2fa(k);
    }
    let n;
    if (notatki !== undefined && notatki !== null) {
      n = String(notatki);
      if (n.length > 10000) throw new Error(bledy().dlugieNotatki);
    }
    const p = przegladarki === undefined || przegladarki === null ? undefined : przypisanie(przegladarki);
    if (p && Array.isArray(przegladarki) && przegladarki.length && !p.length) throw new Error(bledy().nieMaPrzegladarki);
    return { host, l, h, k, n, p };
  }

  function zastosuj(wpisy, dane, { id } = {}) {
    const { host, l, h, k, n, p } = sprawdzDane(dane, { wymagajHasla: !id });
    const stary = id ? wpisy.find((w) => w.id === id) : taSama(wpisy, host, l, p);
    if (id && !stary) throw new Error(bledy().nieMaWpisu);
    const wpis = {
      id: stary?.id || crypto.randomBytes(8).toString('hex'),
      strona: host,
      login: l,
      haslo: h ? zaszyfruj(h) : stary.haslo,
      dodano: stary?.dodano || dzisiaj(),
    };
    if (stary) wpis.zmieniono = dzisiaj();
    const klucz = k === undefined ? stary?.klucz2fa : k ? zaszyfruj(k) : undefined;
    if (klucz) wpis.klucz2fa = klucz;
    const notatki = n === undefined ? stary?.notatki : n ? zaszyfruj(n) : undefined;
    if (notatki) wpis.notatki = notatki;
    // Nowe hasło do konta zapisanego dla wszystkich zostaje dla wszystkich; przypisanie zmienia tylko edycja wpisu.
    const idy = p === undefined || (stary && !id) ? przypisanie(stary?.przegladarki) : p;
    if (idy.length) wpis.przegladarki = idy;
    // Zmiana strony albo loginu na już zapisane w tej samej przeglądarce: zostaje jeden wpis.
    const reszta = wpisy.filter(
      (w) => w !== stary && !(w.strona === host && w.login === l && wspolnaPrzegladarka(przypisanie(w.przegladarki), idy)),
    );
    if (reszta.length >= NAJWIECEJ) throw new Error(bledy().sejfPelny);
    return { wpis, wpisy: [wpis, ...reszta] };
  }

  const sejfObiekt = {
    dziala: () => Boolean(rodzaj),
    /** 'system' (pęk kluczy / DPAPI), 'plik' (własny klucz aplikacji) albo null (nie da się zapisać). */
    rodzaj: () => rodzaj,

    /** Lista bez haseł (okno sejfu, Kamil). */
    lista: () => czytaj().map(bezHasla),

    /** Dla okna „Hasła”: lista z oznaczeniem wpisów, których nie da się odszyfrować (np. po zmianie komputera). */
    stan() {
      const wpisy = czytaj().map((w) => ({ ...bezHasla(w), nieczytelny: !czytelny(w) }));
      return { dziala: Boolean(rodzaj), rodzaj, wpisy, nieczytelne: wpisy.filter((w) => w.nieczytelny).length };
    },

    /**
     * Wpisy pasujące do hosta karty, najpierw najdokładniejsze (login.olx.pl przed olx.pl). Z `przegladarka` (id) każdy
     * wpis ma `tutaj`: czy wolno go w niej użyć; te są pierwsze, a wśród nich przypisane wprost do niej.
     */
    doStrony(hostKarty, protokol = 'https:', przegladarka = null) {
      const h = strona(hostKarty);
      const dokladny = (w) => (h === w.strona ? 3 : h.endsWith(`.${w.strona}`) ? 2 : 1);
      return czytaj()
        .filter((w) => pasuje(w.strona, hostKarty, protokol))
        .sort((a, b) => dokladny(b) - dokladny(a) || b.strona.length - a.strona.length)
        .map(bezHasla)
        .map((w) => (przegladarka ? { ...w, tutaj: wolnoW(w, przegladarka) } : w))
        .sort((a, b) => waga(b, przegladarka) - waga(a, przegladarka));
    },

    /** Dodaje albo zmienia (ta sama strona i login). Zwraca wpis bez hasła. */
    dodaj(dane) {
      const { wpis, wpisy } = zastosuj(czytaj(), dane || {});
      zapisz(wpisy);
      return bezHasla(wpis);
    },

    /** Zmienia wpis `id`; puste hasło zostawia stare, pusty klucz 2FA albo notatki je usuwają. */
    zmien(id, dane) {
      const { wpis, wpisy } = zastosuj(czytaj(), dane || {}, { id: String(id) });
      zapisz(wpisy);
      return bezHasla(wpis);
    },

    usun(id) {
      const wpisy = czytaj();
      const zostaja = wpisy.filter((w) => w.id !== id);
      if (zostaja.length !== wpisy.length) zapisz(zostaja);
      return zostaja.length !== wpisy.length;
    },

    /** Usuwa wpisy, których nie da się odszyfrować (albo wszystkie). */
    usunNieczytelne({ wszystkie = false } = {}) {
      const wpisy = czytaj();
      const zostaja = wszystkie ? [] : wpisy.filter(czytelny);
      if (zostaja.length !== wpisy.length) zapisz(zostaja);
      return wpisy.length - zostaja.length;
    },

    /**
     * Szyfruje na nowo wartości zapisane starym szyfrem systemu (`czyStary(Buffer)`), np. po zmianie sposobu szyfrowania
     * na Macu. Nieczytelne zostają bez zmian. Zwraca liczbę przeszyfrowanych wartości.
     */
    przeszyfrujStare(czyStary) {
      if (!systemowy || typeof czyStary !== 'function') return 0;
      const wpisy = czytaj();
      let ile = 0;
      let nieczytelny = false;
      const nowa = (w) => {
        if (!w || w.startsWith('p1:') || nieczytelny || !czyStary(Buffer.from(w, 'base64'))) return w;
        try {
          const t = rozszyfruj(w);
          ile += 1;
          return zaszyfruj(t);
        } catch {
          nieczytelny = true; // jedna odmowa wystarczy: kolejne próby tylko pokazałyby następne okna systemu
          return w;
        }
      };
      const po = wpisy.map((w) => {
        const n = { ...w, haslo: nowa(w.haslo) };
        if (w.klucz2fa) n.klucz2fa = nowa(w.klucz2fa);
        if (w.notatki) n.notatki = nowa(w.notatki);
        return n;
      });
      if (ile) zapisz(po);
      return ile;
    },

    /** Notatki wpisu dla okna „Hasła” (nigdy dla Kamila). */
    notatki(id) {
      const w = czytaj().find((x) => x.id === id);
      return w?.notatki ? jawnie(w.notatki) : '';
    },

    /** Import z pliku CSV. Ta sama strona i login: hasło się aktualizuje. */
    importuj(tekst) {
      if (!rodzaj) throw new Error(bledy().szyfrowanie);
      const t = String(tekst || '');
      if (t.length > NAJWIEKSZY_IMPORT) throw new Error(bledy().duzyPlik);
      const wiersze = czytajCsv(t);
      if (wiersze.length < 2) throw new Error(bledy().pustyPlik);
      const naglowek = wiersze[0].map((p) => p.trim().toLowerCase());
      const kolumna = (nazwy) => {
        for (const n of nazwy) {
          const i = naglowek.indexOf(n);
          if (i >= 0) return i;
        }
        return -1;
      };
      const k = Object.fromEntries(Object.entries(KOLUMNY).map(([pole, nazwy]) => [pole, kolumna(nazwy)]));
      const kEmail = naglowek.indexOf('email');
      if (k.strona < 0 || k.haslo < 0) throw new Error(bledy().nieznanyPlik);
      let wpisy = czytaj();
      const wynik = { dodane: 0, zmienione: 0, bezZmian: 0, pominiete: 0 };
      for (const w of wiersze.slice(1)) {
        const pole = (i) => (i >= 0 ? String(w[i] ?? '') : '');
        if (k.rodzaj >= 0 && pole(k.rodzaj) && pole(k.rodzaj).toLowerCase() !== 'login') {
          wynik.pominiete += 1;
          continue;
        }
        const host = pole(k.strona)
          .split(/[,\n]\s*/)
          .map(strona)
          .find(Boolean);
        const haslo = pole(k.haslo);
        const login = pole(k.login).trim() || (kEmail >= 0 ? pole(kEmail).trim() : '');
        if (!host || !haslo || samaKoncowka(host) || haslo.length > 1000 || login.length > 300) {
          wynik.pominiete += 1;
          continue;
        }
        let klucz = pole(k.klucz2fa).trim();
        try {
          if (klucz) ustawienia2fa(klucz);
        } catch {
          klucz = '';
        }
        const notatki = pole(k.notatki).slice(0, 10000);
        const stary = taSama(wpisy, host, login);
        if (stary) {
          let takieSame = false;
          try {
            takieSame = jawnie(stary.haslo) === haslo && (!klucz || jawnie(stary.klucz2fa) === klucz);
          } catch {
            takieSame = false;
          }
          if (takieSame) {
            wynik.bezZmian += 1;
            continue;
          }
        }
        try {
          const dane = { strona: host, login, haslo };
          if (klucz) dane.klucz2fa = klucz;
          if (notatki) dane.notatki = notatki;
          ({ wpisy } = zastosuj(wpisy, dane));
          wynik[stary ? 'zmienione' : 'dodane'] += 1;
        } catch {
          wynik.pominiete += 1;
        }
      }
      if (wynik.dodane || wynik.zmienione) zapisz(wpisy);
      return wynik;
    },

    /** Tylko dla aplikacji (wpisanie w pole). Nigdy nie wychodzi do okna ani do Kamila. */
    wpis(id) {
      const w = czytaj().find((x) => x.id === id);
      if (!w) return null;
      return {
        ...bezHasla(w),
        haslo: () => jawnie(w.haslo),
        kod: (czasMs) => (w.klucz2fa ? kod2fa(jawnie(w.klucz2fa), czasMs) : null),
      };
    },

    /**
     * Tajne teksty do zakrycia w odpowiedziach dla Kamila: hasła i klucze 2FA wpisów `idy` oraz wpisów pasujących do `hosty`.
     * Krótsze niż 5 znaków pomijamy (zakrywałyby zwykłe słowa i liczby).
     */
    tajne({ hosty = [], idy = [] } = {}) {
      const chce = new Set(idy);
      const wynik = new Set();
      for (const w of czytaj()) {
        if (!chce.has(w.id) && !hosty.some((h) => pasuje(w.strona, h))) continue;
        try {
          const h = jawnie(w.haslo);
          if (h.length >= 5) {
            wynik.add(h);
            wynik.add(encodeURIComponent(h));
            wynik.add(JSON.stringify(h).slice(1, -1));
          }
          if (w.klucz2fa) {
            const { sekret } = ustawienia2fa(jawnie(w.klucz2fa));
            const grupy = sekret.match(/.{1,4}/g).join(' ');
            for (const v of [sekret, sekret.toLowerCase(), grupy, grupy.toLowerCase()]) wynik.add(v);
          }
        } catch {
          // nieczytelny wpis: nie ma czego zakrywać
        }
      }
      return [...wynik].filter((t) => t.length >= 5).sort((a, b) => b.length - a.length);
    },
  };
  return sejfObiekt;
}

/** Zastępuje tajne teksty w odpowiedzi (obiekty, tablice, teksty) napisem „[ukryte hasło]”. Zrzuty ekranu zostawia. */
function zakryjTajne(dane, tajne) {
  if (!tajne?.length) return dane;
  const zakryj = (v) => {
    if (typeof v === 'string') {
      if (v.length > 2000 && /^[A-Za-z0-9+/=\s]+$/.test(v.slice(0, 2000))) return v; // obraz w base64
      let t = v;
      for (const s of tajne) if (t.includes(s)) t = t.split(s).join(ZAKRYTE);
      return t;
    }
    if (Array.isArray(v)) return v.map(zakryj);
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, zakryj(x)]));
    return v;
  };
  return zakryj(dane);
}

// --- sejf w aplikacji (Electron): okno „Hasła” jest częścią głównego ekranu aplikacji -----------------------------------
let sejfAplikacji = null;
let zEkranu = () => false; // czy wiadomość przyszła z ekranu aplikacji (ustawia main.js)
let listaPrzegladarek = () => []; // przeglądarki do wyboru przy haśle (ustawia przegladarka.js)
let doEkranu = null; // pokazuje okno aplikacji i wysyła do ekranu prośbę (ustawia main.js)

function sejf() {
  if (sejfAplikacji) return sejfAplikacji;
  const { app, safeStorage } = require('electron');
  // Testy aplikacji: własny klucz z pliku, żeby nie budzić pęku kluczy systemu.
  const testowy = process.argv.includes('--przegladarka-sam') && process.argv.includes('--sejf-plik');
  if (process.platform === 'darwin') {
    // Mac: klucz w pęku kluczy przez /usr/bin/security, bez okna z hasłem po aktualizacji (pek-mac.js).
    const sz = testowy ? null : require('./pek-mac').szyfrAplikacji();
    const naMacu = Boolean(sz?.dziala());
    sejfAplikacji = utworz({
      katalog: app.getPath('userData'),
      szyfruj: naMacu ? sz.szyfruj : null,
      odszyfruj: naMacu ? sz.odszyfruj : null,
      zapasowy: true,
    });
    if (naMacu) {
      try {
        sejfAplikacji.przeszyfrujStare(sz.czyStary);
      } catch (e) {
        console.error('przeszyfrowanie sejfu:', e?.message || e);
      }
    }
    return sejfAplikacji;
  }
  let dziala = !testowy && safeStorage.isEncryptionAvailable();
  // Linux bez pęku kluczy: Electron „szyfruje” stałym hasłem; wtedy lepszy własny losowy klucz.
  if (dziala && process.platform === 'linux' && safeStorage.getSelectedStorageBackend?.() === 'basic_text') dziala = false;
  sejfAplikacji = utworz({
    katalog: app.getPath('userData'),
    szyfruj: dziala ? (t) => safeStorage.encryptString(t) : null,
    odszyfruj: testowy ? null : (b) => safeStorage.decryptString(b),
    zapasowy: true,
  });
  return sejfAplikacji;
}

/** Otwiera „Hasła” w oknie aplikacji; `stronaKarty`: strona, którą formularz ma już wpisaną (np. z karty z logowaniem). */
function pokaz(stronaKarty = '') {
  if (doEkranu) doEkranu('sejf-pokaz', { strona: strona(stronaKarty) });
}

/** `ekran(e)`: wiadomość z ekranu aplikacji; `pokazNaEkranie(kanal, dane)`: okno aplikacji na wierzch + prośba do ekranu. */
function wlacz({ ekran, pokazNaEkranie } = {}) {
  const { ipcMain } = require('electron');
  if (ekran) zEkranu = ekran;
  if (pokazNaEkranie) doEkranu = pokazNaEkranie;
  const bezpiecznie = (f) => {
    try {
      return { ok: true, ...f() };
    } catch (e) {
      return { ok: false, blad: String(e?.message || e) };
    }
  };
  const obsluga = (kanal, f) => ipcMain.handle(kanal, (e, ...a) => (zEkranu(e) ? bezpiecznie(() => ({ ...f(...a), ...sejf().stan(), przegladarki: listaPrzegladarek() })) : null));
  obsluga('sejf-stan', () => ({}));
  obsluga('sejf-dodaj', (d) => ({ wpis: sejf().dodaj(d || {}) }));
  obsluga('sejf-zmien', (id, d) => ({ wpis: sejf().zmien(String(id), d || {}) }));
  obsluga('sejf-usun', (id) => ({ usunieto: sejf().usun(String(id)) }));
  obsluga('sejf-usun-nieczytelne', (wszystkie) => ({ usunieto: sejf().usunNieczytelne({ wszystkie: wszystkie === true }) }));
  obsluga('sejf-importuj', (tekst) => ({ import: sejf().importuj(String(tekst || '')) }));
  obsluga('sejf-notatki', (id) => ({ tresc: sejf().notatki(String(id)) }));
}

module.exports = {
  wolnoW,
  ustawPrzegladarki: (f) => {
    listaPrzegladarek = f;
  },
  strona,
  pasuje,
  domenaGlowna,
  ustawienia2fa,
  kod2fa,
  czytajCsv,
  utworz,
  zakryjTajne,
  sejf,
  pokaz,
  wlacz,
  ZAKRYTE,
};
