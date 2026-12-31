import assert from 'node:assert/strict';
import { after, before, test } from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer, type ViteDevServer } from 'vite';

import { kontoKamila as pl } from '../src/i18n/pl/kontoKamila.ts';

/* Prawdziwe okno „Dodaj telefon”, narysowane bez przeglądarki. Wstrzymany telefon, który wrócił kodem, nie jest jeszcze połączony. */
let vite: ViteDevServer;
let okno: (stan: object) => string;

before(async () => {
  vite = await createServer({ server: { middlewareMode: true, ws: false, watch: null }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } });
  const { OknoDodajTelefon } = await vite.ssrLoadModule('/src/konto/TelefonZKodu.tsx');
  const nic = () => undefined;
  okno = (stan) => renderToStaticMarkup(createElement(OknoDodajTelefon, { qrSvg: '<svg/>', zostalo: 100, onNowyKod: nic, onPrzywroc: nic, onClose: nic, ...stan }));
});
after(() => vite?.close());

const przywroc = `>${pl.ustawienia.wznow}</button>`;

test('nowy telefon: połączony, bez pytania o powrót', () => {
  const html = okno({ polaczony: 'iPhone Anny' });
  assert.ok(html.includes(pl.telefon.polaczony('iPhone Anny')) && !html.includes(przywroc));
});

test('wstrzymany telefon: nie jest połączony, wpuszcza go dopiero „Przywróć dostęp”', () => {
  const html = okno({ wstrzymany: 'iPhone Anny' });
  assert.ok(html.includes('iPhone Anny') && html.includes(pl.ustawienia.prosi) && html.includes(przywroc));
  assert.ok(!html.includes(pl.telefon.polaczony('iPhone Anny')));
});

test('nieudane przywrócenie: błąd i dalej ten sam przycisk', () => {
  const html = okno({ wstrzymany: 'iPhone Anny', blad: 'Nie udało się.' });
  assert.ok(html.includes('Nie udało się.') && html.includes(przywroc));
});
