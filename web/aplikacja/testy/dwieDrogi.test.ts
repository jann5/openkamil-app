/* „Gdzie ma pracować Kamil?”: dwie równe karty, serwer pierwszy tylko przy włączonej sprzedaży, cena zawsze z oferty. */
import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer, type ViteDevServer } from 'vite';

import { kontoKamila } from '../src/i18n/pl/kontoKamila.ts';
import { serwer } from '../src/i18n/pl/serwer.ts';
import { pobieraOdRazu, POBIERZ_OD_RAZU, pokazacProstyStart } from '../src/onboarding/prostyStart.ts';
import { czytajOferte } from '../src/onboarding/serwery.ts';

const W = serwer.wybor;
const oferta = (co: object = {}) => czytajOferte({ sprzedaz: 'zywa', wolne: true, vat: 'zwolniony', plany: [{ id: 'm', nazwa: 'Co miesiąc', cena_netto: 12300, waluta: 'PLN', okres: 'miesiac' }], ...co });
const KOMPUTER = { id: 'a'.repeat(16), nazwa: 'MacBook Anny', rodzaj: 'komputer', ostatnio: null, zalogowane: true, ten: false, serwer: false, odlaczony: false, adres: 'https://openkamil.com/start/#adres=x' };
const nic = () => undefined;
let vite: ViteDevServer;
let rysuj: (dane: object) => string;

before(async () => {
  Object.assign(globalThis, { location: { search: '', origin: 'https://openkamil.com', pathname: '/start/', hostname: 'openkamil.com' } });
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } });
  const { default: Gdzie } = await vite.ssrLoadModule('/src/konto/GdziePracuje.tsx');
  rysuj = (dane) => renderToStaticMarkup(createElement(Gdzie, { komputery: [], oferta: null, onKomputer: nic, onTen: nic, onZainstaluj: nic, onSerwer: nic, onKonto: nic, ...dane })).replaceAll('&nbsp;', '\u00a0');
});
after(async () => {
  Reflect.deleteProperty(globalThis, 'location');
  await vite.close();
});

test('przy wyłączonej sprzedaży o serwerze nie ma mowy', () => {
  assert.equal(czytajOferte({ sprzedaz: 'wylaczona' }).sprzedaz, 'wylaczona');
  const strona = rysuj({});
  assert.ok(strona.includes(kontoKamila.gdzie.tytul));
  for (const t of [W.serwer, W.polecamy, W.serwerOpis]) assert.ok(!strona.includes(t), t);
});

test('przy włączonej serwer jest pierwszy i wyróżniony, z ceną z oferty, a komputer tuż za nim za darmo', () => {
  const strona = rysuj({ oferta: oferta() });
  const [, serwerem, komputerem, wiecej] = strona.split(/class="ok-droga(?=[" ])/);
  assert.equal(wiecej, undefined);
  assert.ok(serwerem.startsWith(' is-main"'));
  for (const t of [W.serwer, W.polecamy, W.serwerOpis, '123', W.wybieramSerwer]) assert.ok(serwerem.includes(t), t);
  assert.equal(strona.split(W.kontoAi).length, 2); // raz, pod obiema kartami
  assert.ok(!serwerem.includes('netto'));
  for (const t of [W.komputer, W.zaDarmo, W.wybieramKomputer]) assert.ok(komputerem.includes(t), t);
});

test('cena z doliczanym podatkiem mówi „netto”', () => assert.ok(rysuj({ oferta: oferta({ vat: 'doliczany' }) }).includes('netto')));

test('gdy wszystkie serwery są zajęte, wyróżniony jest komputer', () => {
  const [, serwerem, komputerem] = rysuj({ oferta: oferta({ wolne: false }) }).split(/class="ok-droga(?=[" ])/);
  assert.ok(!serwerem.startsWith(' is-main"') && !serwerem.includes(W.polecamy) && serwerem.includes(W.zobaczSerwer));
  assert.ok(komputerem.startsWith(' is-main"'));
});

test('kto ma już komputer, najpierw widzi swojego Kamila, a serwer z ceną niżej', () => {
  const strona = rysuj({ komputery: [KOMPUTER], oferta: oferta() });
  assert.ok(!strona.includes('ok-droga'));
  assert.ok(strona.indexOf(KOMPUTER.nazwa) < strona.indexOf(W.serwer) && strona.includes('123'));
  assert.ok(!rysuj({ komputery: [KOMPUTER] }).includes(W.serwer));
});

test('wybór komputera prowadzi na prosty ekran, który sam pobiera aplikację', () => {
  assert.ok(pobieraOdRazu(POBIERZ_OD_RAZU));
  assert.ok(!pobieraOdRazu('?sciezka=komputer'));
  assert.ok(pokazacProstyStart({ host: 'openkamil.com', szukaj: POBIERZ_OD_RAZU, hasz: '', wAplikacji: false, sparowany: false }));
});
