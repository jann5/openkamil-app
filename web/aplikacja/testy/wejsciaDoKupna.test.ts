/* Do kupna serwera zapraszamy tylko wtedy, gdy centrala sprzedaje. Ekrany są prawdziwe, narysowane bez przeglądarki. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer, type ViteDevServer } from 'vite';

import { serwer as pl } from '../src/i18n/pl/serwer.ts';
import { wlasnySerwer as wl } from '../src/i18n/pl/wlasnySerwer.ts';

const zrodlo = (p: string) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');
const OFERTA = { sprzedaz: 'zywa', wolne: true, vat: 'zwolniony', plany: [{ id: 'm', nazwa: 'Co miesiąc', cena_netto: 12345, waluta: 'PLN', okres: 'miesiac' }] };
const zwykly = globalThis.fetch;
let vite: ViteDevServer;
let rysuj: () => { wlasny: string; pora: string };
let centrala: (oferta: object) => Promise<unknown>;

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } });
  const { Stopka } = await vite.ssrLoadModule('/src/onboarding/WlasnySerwer.tsx');
  const { ZdanieOPorze } = await vite.ssrLoadModule('/src/app/SerwerPodReka.tsx');
  const { odswiezOferte } = await vite.ssrLoadModule('/src/onboarding/serweryApi.ts');
  rysuj = () => ({
    wlasny: renderToStaticMarkup(createElement(Stopka, { onPlatny: () => undefined })),
    pora: renderToStaticMarkup(createElement(ZdanieOPorze)),
  });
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
  const { wlasny, pora } = rysuj();
  assert.ok(wlasny.includes(wl.wspolne.odpowiedzialnosc), 'kto za co odpowiada, zostaje zawsze');
  assert.ok(!wlasny.includes(wl.wspolne.platny) && !wlasny.includes(wl.wspolne.platnyLink));
  assert.ok(pora.includes(pl.podReka.pora.komputer));
  assert.ok(!pora.includes('<button'));
};

test('dopóki nie wiadomo i gdy sprzedaż jest wyłączona, nie ma drogi do kupna', async () => {
  bezKupna();
  await centrala({ sprzedaz: 'wylaczona' });
  bezKupna();
});

test('przy włączonej sprzedaży link do naszego serwera wraca', async () => {
  await centrala(OFERTA);
  const { wlasny, pora } = rysuj();
  assert.ok(wlasny.includes(wl.wspolne.platny) && wlasny.includes(wl.wspolne.platnyLink));
  assert.ok(pora.includes(pl.wejscia.calaDobe));
});

test('„Twój serwer” zaprasza do kupna tylko przy sprzedaży, a zaczętą płatność da się dokończyć zawsze', () => {
  const s = zrodlo('onboarding/Serwer.tsx');
  assert.match(s, /const doKupna = oferta && oferta\.sprzedaz !== 'wylaczona' \? /);
  assert.equal(s.match(/onPlan=\{doKupna\}/g)?.length, 2);
  const t = zrodlo('onboarding/TwojSerwer.tsx');
  assert.match(t, /\{onPlan && \(\s*<button[^>]*onClick=\{onPlan\}>\s*\{P\.glowny\.kup\}/);
  assert.match(t, /if \(s\.stan === 'czeka_na_platnosc' && onZamowienie\) return guzik\(T\.serwer\.zamowienie\.zaplac, onZamowienie\);\s*return onPlan && guzik\(/);
});
