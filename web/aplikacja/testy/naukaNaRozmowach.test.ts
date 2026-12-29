import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer, type ViteDevServer } from 'vite';

import { polaczKonto as en } from '../src/i18n/en/polaczKonto.ts';
import { polaczKonto as pl } from '../src/i18n/pl/polaczKonto.ts';

let vite: ViteDevServer;
let zdanie: (nauka: { firma: string; wylacznik: string | null } | null) => string;

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } });
  const { NaukaNaRozmowach } = await vite.ssrLoadModule('/src/onboarding/NaukaNaRozmowach.tsx');
  zdanie = (nauka) => renderToStaticMarkup(createElement(NaukaNaRozmowach, { nauka }));
});
after(() => vite?.close());

test('zdanie o nauce: tylko gdy serwer je poda, link tylko gdy jest wyłącznik', () => {
  assert.equal(zdanie(null), '');
  assert.equal(zdanie({ firma: 'Firma', wylacznik: null }), `<p>${pl.nauka('Firma')}</p>`);
  const html = zdanie({ firma: 'Firma', wylacznik: 'https://example.com/ustawienia' });
  assert.ok(html.includes('href="https://example.com/ustawienia"') && html.includes(`>${pl.wylaczNauke}</a>`));
});

test('teksty zdania po polsku i po angielsku', () => {
  assert.equal(`${pl.nauka('GitHub')} ${pl.wylaczNauke}`, 'Na planie osobistym GitHub może uczyć się na Twoich rozmowach. Wyłącz to');
  assert.equal(`${en.nauka('GitHub')} ${en.wylaczNauke}`, 'On a personal plan, GitHub may train on your chats. Turn it off');
});

test('zdanie stoi w każdym widoku logowania, a na listach kafelków go nie ma', () => {
  const plik = (p: string) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8');
  assert.equal(plik('onboarding/PolaczKonto.tsx').split('<NaukaNaRozmowach nauka={nauka} />').length - 1, 4);
  for (const p of ['onboarding/PierwszeKonto.tsx', 'onboarding/Konfiguracja.tsx', 'app/Ustawienia.tsx']) assert.ok(!plik(p).includes('NaukaNaRozmowach'), p);
});
