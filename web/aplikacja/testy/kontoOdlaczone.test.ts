import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer, type ViteDevServer } from 'vite';

import { kontoKamila as pl } from '../src/i18n/pl/kontoKamila.ts';

/* Prawdziwy ekran konta, narysowany bez przeglądarki. Pilnuje, co widać na komputerze, który założył konto, a nie jest już na nim zalogowany. */
let vite: ViteDevServer;
let ekran: (zalozone: { mail: string; zmieni_mail: boolean } | null) => string;

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } });
  const { default: KontoUstawienia } = await vite.ssrLoadModule('/src/konto/KontoUstawienia.tsx');
  const nic = () => undefined;
  const reszta = { mail: null, poZmianieMaila: false, konto: null, komputery: null, urzadzenia: [], okno: true, zaufane: true, bezPolaczenia: false, prosby: [], pracuje: false };
  const klikniecia = Object.fromEntries(['onProsba', 'onZaloguj', 'onWyloguj', 'onWszedzie', 'onOdlaczKomputer', 'onOdlacz', 'onWstrzymaj', 'onWznow', 'onZaufaj', 'onNowyMail', 'onKodMaila', 'onUsun', 'onOdwolaj'].map((n) => [n, nic]));
  ekran = (zalozone) => renderToStaticMarkup(createElement(KontoUstawienia, { ...reszta, ...klikniecia, zalozone }));
});
after(() => vite?.close());

const ma = (html: string, napis: string) => html.includes(`>${napis}</button>`);

test('wylogowany pierwszy komputer: „Zmień mail” i „Usuń konto”', () => {
  const html = ekran({ mail: 'ja@example.com', zmieni_mail: true });
  assert.ok(html.includes('ja@example.com') && ma(html, pl.kod.innyMail) && ma(html, pl.ustawienia.usun));
});

test('odłączony pierwszy komputer: zostaje samo „Usuń konto” i logowanie', () => {
  const html = ekran({ mail: 'ja@example.com', zmieni_mail: false });
  assert.ok(html.includes('ja@example.com') && ma(html, pl.ustawienia.usun) && html.includes(pl.ustawienia.zaloguj));
  assert.ok(!ma(html, pl.kod.innyMail));
});

test('komputer, który konta nie założył: ani jednego, ani drugiego', () => {
  const html = ekran(null);
  assert.ok(!ma(html, pl.ustawienia.usun) && !ma(html, pl.kod.innyMail) && html.includes(pl.ustawienia.zaloguj));
});
