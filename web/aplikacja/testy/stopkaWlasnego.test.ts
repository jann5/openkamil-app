/* Stopka okna „Własny serwer”: czyj jest sprzęt mówimy raz, na wyborze, a do kupna zapraszamy tylko, gdy centrala sprzedaje. */
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer, type ViteDevServer } from 'vite';

import { wlasnySerwer } from '../src/i18n/pl/wlasnySerwer.ts';

const W = wlasnySerwer.wspolne;
const OFERTA = { sprzedaz: 'zywa', wolne: true, vat: 'zwolniony', plany: [{ id: 'm', nazwa: 'Co miesiąc', cena_netto: 12345, waluta: 'PLN', okres: 'miesiac' }] };
const zwykly = globalThis.fetch;
let vite: ViteDevServer;
let stopka: (wybor: boolean) => string;
let centrala: (oferta: object) => Promise<unknown>;

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } });
  const { Stopka } = await vite.ssrLoadModule('/src/onboarding/WlasnySerwer.tsx');
  const { odswiezOferte } = await vite.ssrLoadModule('/src/onboarding/serweryApi.ts');
  stopka = (wybor) => renderToStaticMarkup(createElement(Stopka, { onPlatny: () => undefined, wybor }));
  centrala = (oferta) => {
    Object.assign(globalThis, { location: { search: '', origin: 'https://openkamil.com', pathname: '/start/' } });
    globalThis.fetch = (async () => {
      if ('blad' in oferta) throw new TypeError('brak sieci');
      return Response.json(oferta);
    }) as typeof fetch;
    return odswiezOferte();
  };
});
after(async () => {
  globalThis.fetch = zwykly;
  Reflect.deleteProperty(globalThis, 'location');
  await vite.close();
});

const bezKupna = () => {
  assert.equal(stopka(false), '', 'na dalszych krokach nie zostaje nawet pusta kreska');
  const s = stopka(true);
  assert.ok(s.includes(W.odpowiedzialnosc));
  assert.ok(!s.includes(W.platny) && !s.includes(W.platnyLink) && !s.includes('<button'));
};

test('dopóki nie wiadomo, bez sieci, przy wyłączonej sprzedaży i w trybie próbnym nie ma drogi do kupna', async () => {
  bezKupna();
  for (const oferta of [{ sprzedaz: 'wylaczona' }, { blad: true }, { ...OFERTA, sprzedaz: 'test' }]) {
    await centrala(oferta);
    bezKupna();
  }
});

test('przy włączonej sprzedaży link do naszego serwera jest na każdym kroku', async () => {
  await centrala(OFERTA);
  for (const wybor of [true, false]) {
    const s = stopka(wybor);
    assert.ok(s.includes(W.platny) && s.includes(W.platnyLink));
    assert.equal(s.includes(W.odpowiedzialnosc), wybor);
  }
});

test('zdanie o sprzęcie i kopiach jest tylko na wyborze', () => {
  const okno = readFileSync(new URL('../src/onboarding/WlasnySerwer.tsx', import.meta.url), 'utf8');
  assert.equal(okno.match(/\.odpowiedzialnosc/g)?.length, 1);
  assert.equal(okno.match(/<Stopka wybor /g)?.length, 1);
});
