/* Do kupna serwera zapraszamy tylko wtedy, gdy centrala sprzedaje. Ekrany są prawdziwe, narysowane bez przeglądarki. */
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer, type ViteDevServer } from 'vite';

import { serwer as pl } from '../src/i18n/pl/serwer.ts';

const zrodlo = (p: string) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');
const OFERTA = { sprzedaz: 'zywa', wolne: true, vat: 'zwolniony', plany: [{ id: 'm', nazwa: 'Co miesiąc', cena_netto: 12345, waluta: 'PLN', okres: 'miesiac' }] };
const zwykly = globalThis.fetch;
let vite: ViteDevServer;
let rysuj: () => string;
let wejscie: () => string;
let telefon: () => string;
let centrala: (oferta: object) => Promise<unknown>;

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } });
  const { WejscieSerwera, ZdanieOPorze } = await vite.ssrLoadModule('/src/app/SerwerPodReka.tsx');
  const { odswiezOferte } = await vite.ssrLoadModule('/src/onboarding/serweryApi.ts');
  const { UruchomKamila } = await vite.ssrLoadModule('/src/onboarding/kamilLokalnie.tsx');
  rysuj = () => renderToStaticMarkup(createElement(ZdanieOPorze));
  wejscie = () => renderToStaticMarkup(createElement(WejscieSerwera));
  telefon = () => {
    const nav = Object.getOwnPropertyDescriptor(globalThis, 'navigator')!;
    Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { userAgent: 'iPhone', maxTouchPoints: 5 } });
    try {
      return renderToStaticMarkup(createElement(UruchomKamila, { onSerwer: () => {} }));
    } finally {
      Object.defineProperty(globalThis, 'navigator', nav);
    }
  };
  centrala = (oferta) => {
    Object.assign(globalThis, { location: { search: '', origin: 'https://openkamil.com', pathname: '/start/' } });
    globalThis.fetch = (async () => Response.json(oferta)) as typeof fetch;
    return odswiezOferte();
  };
});
after(async () => {
  globalThis.fetch = zwykly;
  Reflect.deleteProperty(globalThis, 'location');
  await vite.close();
});

const bezKupna = () => {
  const pora = rysuj();
  assert.ok(pora.includes(pl.podReka.pora.komputer));
  assert.ok(!pora.includes('<button'));
  assert.equal(wejscie(), '', 'bez serwera i bez sprzedaży nie ma wejścia ani „Wkrótce”');
  const t = telefon();
  assert.match(t, /<ol/);
  assert.doesNotMatch(t, /<button|<a |[Ww]krótce|serwer/i);
};

test('dopóki nie wiadomo i gdy sprzedaż jest wyłączona, nie ma drogi do kupna', async () => {
  bezKupna();
  await centrala({ sprzedaz: 'wylaczona' });
  bezKupna();
});

test('przy włączonej sprzedaży zaproszenie do kupna wraca', async () => {
  await centrala(OFERTA);
  const pora = rysuj();
  assert.ok(pora.includes(pl.wejscia.calaDobe));
  assert.match(wejscie(), /<button/);
  assert.ok(telefon().includes(pl.wejscia.naSerwerze));
});

test('nigdzie nie ma listy oczekujących ani zapowiedzi serwera', () => {
  const src = new URL('../src', import.meta.url);
  for (const p of readdirSync(src, { recursive: true }) as string[])
    if (/\.tsx?$/.test(p)) assert.doesNotMatch(zrodlo(p), /SerwerWkrotce|\/zgloszenia|[Dd]amy znać, gdy ruszy|(Serwer w UE|EU server)[^'\n]*(wkrótce|coming soon)/, p);
});

test('stary link do serwera przy wyłączonej sprzedaży wraca na pierwszy ekran', () => {
  const k = zrodlo('onboarding/Konfiguracja.tsx');
  assert.match(k, /const bezSprzedazy = serwerDlaNowego && oferta !== null && !sprzedajemy;/);
  assert.match(k, /if \(!bezSprzedazy\) return;\s*if \(!wAplikacji\(\)\) set\(\{ path: null \}\);\s*zSerwera\(\);/);
  assert.match(zrodlo('onboarding/WyborPlanu.tsx'), /if \(bezSprzedazy\) wroc\.current\(\);/);
  assert.match(zrodlo('app/SerwerPodReka.tsx'), /if \(nicTuNieMa\) zamknij\(\);/);
});

test('„Twój serwer” zaprasza do kupna tylko przy sprzedaży, a zaczętą płatność da się dokończyć zawsze', () => {
  const s = zrodlo('onboarding/Serwer.tsx');
  assert.match(s, /const doKupna = oferta && oferta\.sprzedaz !== 'wylaczona' \? /);
  assert.equal(s.match(/onPlan=\{doKupna\}/g)?.length, 2);
  const t = zrodlo('onboarding/TwojSerwer.tsx');
  assert.match(t, /\{onPlan && \(\s*<button[^>]*onClick=\{onPlan\}>\s*\{P\.glowny\.kup\}/);
  assert.match(t, /if \(s\.stan === 'czeka_na_platnosc' && onZamowienie\) return guzik\(T\.serwer\.zamowienie\.zaplac, onZamowienie\);\s*return onPlan && guzik\(/);
});
