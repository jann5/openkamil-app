// Przypięte strony na ekranie „Nowa karta” przeglądarki Kamila: adres, nazwa i ikona, w kolejności, którą ustawi człowiek.
// Zapis lokalny w katalogu danych aplikacji (przypiete.json). Ikona to mały obrazek zapisany w pliku (data:), więc ekran
// startowy niczego sam nie pobiera z sieci, a strona nie podsunie mu obrazka spoza tej listy.
'use strict';

const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const { t } = require('./teksty-aplikacji');

// W języku aplikacji: błąd widzi człowiek w oknie, a Kamil w wyniku narzędzia.
const bledy = () => t().przegladarka.bledy;

const PLIK = 'przypiete.json';
const NAJWIECEJ = 30;
const NAZWA_MAX = 40;
const ADRES_MAX = 2048;
const IKONA_MAX = 96 * 1024; // bajtów obrazka; większe ikony pomijamy (kafelek dostaje literę)

/** „olx.pl”, „https://www.olx.pl/konto#x” → pełny adres https/http bez kotwicy. Pusty tekst, gdy to nie strona. */
function adres(tekst) {
  let t = String(tekst || '').trim();
  if (!t || t.length > ADRES_MAX || /\s/.test(t)) return '';
  if (!/^[a-z][a-z0-9+.-]*:/i.test(t)) t = `https://${t}`;
  let u;
  try {
    u = new URL(t);
  } catch {
    return '';
  }
  if (u.protocol !== 'https:' && u.protocol !== 'http:') return '';
  const host = u.hostname.toLowerCase();
  if (!(host === 'localhost' || /^([a-z0-9-]+\.)+[a-z0-9-]{2,}$/.test(host) || /^\d{1,3}(\.\d{1,3}){3}$/.test(host))) return '';
  if (u.username || u.password) return ''; // adres z loginem i hasłem w środku: nie zapisujemy
  u.hash = '';
  return u.href;
}

/** Do porównań: ten sam adres bez „www.” i końcowego ukośnika to ta sama przypięta strona. */
function klucz(tekst) {
  const a = adres(tekst);
  if (!a) return '';
  const u = new URL(a);
  return `${u.hostname.replace(/^www\./, '')}${u.port ? `:${u.port}` : ''}${u.pathname.replace(/\/+$/, '')}${u.search}`;
}

const host = (a) => {
  try {
    return new URL(a).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
};

/** Nazwa kafelka: podana przez człowieka albo tytuł strony, przycięta; inaczej sam host. */
function nazwa(tekst, adresStrony) {
  const n = String(tekst || '').replace(/\s+/g, ' ').trim();
  if (!n) return host(adresStrony);
  return n.length > NAZWA_MAX ? `${n.slice(0, NAZWA_MAX - 1).trimEnd()}…` : n;
}

/**
 * Krótka nazwa z tytułu karty (przypinanie bieżącej strony): nazwa serwisu zwykle stoi na końcu po „ - ” albo „ | ”
 * („Odebrane - Gmail” → „Gmail”), a w tytułach bez separatora na początku przed przecinkiem („Wikipedia, wolna…”).
 * Za długie albo puste: sam host.
 */
function krotkaNazwa(tytul, adresStrony) {
  const t = String(tytul || '').replace(/\s+/g, ' ').trim();
  const czesci = t.split(/\s[-–—|·•]\s/).map((x) => x.trim()).filter(Boolean);
  let n = czesci.length > 1 && czesci.at(-1).length <= 24 ? czesci.at(-1) : (czesci[0] || '').split(', ')[0];
  if (!n || n.length > 24 || /@/.test(n)) n = host(adresStrony);
  return nazwa(n, adresStrony);
}

/** Rozpoznaje obrazek po pierwszych bajtach (nie po nagłówku serwera). Zwraca typ MIME albo ''. */
function typObrazka(b) {
  if (!Buffer.isBuffer(b) || b.length < 8) return '';
  if (b.subarray(0, 8).equals(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]))) return 'image/png';
  if (b[0] === 0 && b[1] === 0 && b[2] === 1 && b[3] === 0) return 'image/x-icon';
  if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return 'image/jpeg';
  if (b.subarray(0, 4).toString('latin1') === 'GIF8') return 'image/gif';
  if (b.length >= 12 && b.subarray(0, 4).toString('latin1') === 'RIFF' && b.subarray(8, 12).toString('latin1') === 'WEBP') return 'image/webp';
  const poczatek = b.subarray(0, 512).toString('utf8').replace(/^﻿/, '').trimStart();
  if (/^(<\?xml[^>]*>\s*)?(<!--[\s\S]*?-->\s*)*(<!doctype svg[^>]*>\s*)?<svg[\s>]/i.test(poczatek)) return 'image/svg+xml';
  return '';
}

/** Bajty ikony → „data:image/…;base64,…” albo null (nie obrazek albo za duży). */
function ikonaZBajtow(b) {
  const typ = typObrazka(b);
  if (!typ || b.length > IKONA_MAX) return null;
  return `data:${typ};base64,${b.toString('base64')}`;
}

const TYPY = new Set(['image/png', 'image/x-icon', 'image/jpeg', 'image/gif', 'image/webp', 'image/svg+xml']);

/** Czy to ikona, którą wolno zapisać i pokazać (np. przy „Cofnij” po odpięciu ikona wraca z ekranu). */
function ikonaOk(d) {
  if (typeof d !== 'string') return false;
  const m = /^data:(image\/[a-z0-9.+-]+);base64,([A-Za-z0-9+/]+={0,2})$/.exec(d);
  if (!m || !TYPY.has(m[1])) return false;
  const b = Buffer.from(m[2], 'base64');
  return b.length <= IKONA_MAX && typObrazka(b) === m[1];
}

function utworz({ katalog }) {
  const plik = path.join(katalog, PLIK);

  function czytaj() {
    try {
      const d = JSON.parse(fs.readFileSync(plik, 'utf8'));
      return (Array.isArray(d?.strony) ? d.strony : [])
        .filter((s) => s && typeof s.id === 'string' && adres(s.adres) === s.adres && typeof s.nazwa === 'string')
        .map((s) => ({ id: s.id, adres: s.adres, nazwa: nazwa(s.nazwa, s.adres), ikona: ikonaOk(s.ikona) ? s.ikona : null }))
        .slice(0, NAJWIECEJ);
    } catch {
      return [];
    }
  }

  function zapisz(strony) {
    fs.mkdirSync(katalog, { recursive: true });
    const tymczasowy = `${plik}.${process.pid}.tmp`;
    fs.writeFileSync(tymczasowy, `${JSON.stringify({ wersja: 1, strony }, null, 1)}\n`, { mode: 0o600 });
    fs.renameSync(tymczasowy, plik);
  }

  const znajdz = (strony, a) => {
    const k = klucz(a);
    return k ? strony.find((s) => klucz(s.adres) === k) : undefined;
  };

  return {
    lista: czytaj,

    czyPrzypieta: (a) => Boolean(znajdz(czytaj(), a)),

    /** Przypina stronę na końcu listy. Ta sama strona drugi raz: zwraca istniejący wpis. */
    dodaj({ adres: a, nazwa: n, ikona } = {}) {
      const pelny = adres(a);
      if (!pelny) throw new Error(bledy().nieAdres);
      const strony = czytaj();
      const jest = znajdz(strony, pelny);
      if (jest) return jest;
      if (strony.length >= NAJWIECEJ) throw new Error(bledy().najwyzejStron(NAJWIECEJ));
      const wpis = { id: crypto.randomBytes(6).toString('hex'), adres: pelny, nazwa: nazwa(n, pelny), ikona: ikonaOk(ikona) ? ikona : null };
      strony.push(wpis);
      zapisz(strony);
      return wpis;
    },

    usun(id) {
      const strony = czytaj();
      const zostaja = strony.filter((s) => s.id !== id);
      if (zostaja.length !== strony.length) zapisz(zostaja);
      return zostaja.length !== strony.length;
    },

    /** Odpina stronę po adresie (przycisk „Przypnij tę stronę” na pasku działa jak przełącznik). */
    usunAdres(a) {
      const s = znajdz(czytaj(), a);
      return s ? this.usun(s.id) : false;
    },

    /** Nowa kolejność: podane id idą na początek w tej kolejności, reszta zostaje za nimi jak była. */
    kolejnosc(ids) {
      const strony = czytaj();
      const wg = new Map(strony.map((s) => [s.id, s]));
      const nowa = [];
      for (const id of Array.isArray(ids) ? ids : []) {
        const s = wg.get(String(id));
        if (s) {
          nowa.push(s);
          wg.delete(String(id));
        }
      }
      nowa.push(...wg.values());
      zapisz(nowa);
      return nowa;
    },

    zmienNazwe(id, n) {
      const strony = czytaj();
      const s = strony.find((x) => x.id === id);
      if (!s) return null;
      s.nazwa = nazwa(n, s.adres);
      zapisz(strony);
      return s;
    },

    /** Ikona dla wpisu (pobrana po przypięciu albo przy wizycie na stronie). */
    ustawIkone(id, ikona) {
      if (!ikonaOk(ikona)) return false;
      const strony = czytaj();
      const s = strony.find((x) => x.id === id);
      if (!s) return false;
      s.ikona = ikona;
      zapisz(strony);
      return true;
    },

    /** Wpisy bez ikony na tym samym hoście co `a` (żeby uzupełnić je ikoną odwiedzanej strony). */
    bezIkonyDla(a) {
      const h = host(adres(a));
      return h ? czytaj().filter((s) => !s.ikona && host(s.adres) === h) : [];
    },
  };
}

/**
 * Ikony, których nie da się znaleźć zwykłą drogą: strona bez /favicon.ico, a niezalogowanego przekierowuje na logowanie
 * (z cudzą ikoną). Ścieżka na tym samym hoście, sprawdzona ręcznie.
 */
const ZNANE_IKONY = {
  'calendar.google.com': '/googlecalendar/images/favicons_2020q4/calendar_31.ico',
};

/** Adres ikony znanej strony albo null. */
function znanaIkona(adresStrony) {
  try {
    const u = new URL(adresStrony);
    const sciezka = ZNANE_IKONY[u.hostname.replace(/^www\./, '')];
    return sciezka ? new URL(sciezka, u.origin).href : null;
  } catch {
    return null;
  }
}

/**
 * Adresy ikon z kodu strony (<link rel="icon" | "shortcut icon" | "apple-touch-icon">), względem adresu strony.
 * Najpierw apple-touch-icon (większa), potem zwykłe; tylko http(s), najwyżej 4.
 */
function ikonyZHtml(html, adresStrony) {
  const duze = [];
  const male = [];
  const atr = (tag, nazwa) => {
    const m = tag.match(new RegExp(`\\s${nazwa}\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+))`, 'i'));
    return m ? (m[1] ?? m[2] ?? m[3] ?? '').trim() : '';
  };
  for (const tag of String(html || '').slice(0, 300000).match(/<link\b[^>]*>/gi) || []) {
    const rel = atr(tag, 'rel').toLowerCase().split(/\s+/);
    const href = atr(tag, 'href').replace(/&amp;/g, '&');
    if (!href || !rel.some((r) => r === 'icon' || r === 'apple-touch-icon')) continue;
    let pelny;
    try {
      pelny = new URL(href, adresStrony);
    } catch {
      continue;
    }
    if (!/^https?:$/.test(pelny.protocol)) continue;
    (rel.includes('apple-touch-icon') ? duze : male).push(pelny.href);
  }
  return [...new Set([...duze, ...male])].slice(0, 4);
}

module.exports = { utworz, adres, klucz, nazwa, krotkaNazwa, znanaIkona, ikonyZHtml, typObrazka, ikonaZBajtow, ikonaOk, NAJWIECEJ, IKONA_MAX };
