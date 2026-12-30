'use strict';

/* Na co zgadza się okno aplikacji. Obsługa jest w main.js (Electron), więc test bierze ją stamtąd. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');

const kod = fs.readFileSync(path.join(__dirname, 'main.js'), 'utf8');
const od = kod.indexOf('session.defaultSession.setPermissionRequestHandler(');
const kawalek = kod.slice(od, kod.indexOf('\n  });\n', od) + 7);

function zapytaj(uprawnienie, szczegoly = {}) {
  const wc = {};
  let obsluga;
  new Function('session', 'okno', 'ADRES_EKRANU', 'process', 'systemPreferences', kawalek)(
    { defaultSession: { setPermissionRequestHandler: (f) => (obsluga = f) } },
    { webContents: wc }, 'http://127.0.0.1:8000/', { platform: 'win32' }, {},
  );
  let wynik;
  obsluga(wc, uprawnienie, (w) => (wynik = w), { requestingUrl: 'http://127.0.0.1:8000/?w=aplikacja', ...szczegoly });
  return wynik;
}

test('kamera i ekran nigdy, także pod nazwą z nowego silnika', () => {
  assert.equal(zapytaj('display-capture'), false);
  assert.equal(zapytaj('media', { mediaTypes: [] }), false);
  assert.equal(zapytaj('media', { mediaTypes: ['video'] }), false);
  assert.equal(zapytaj('media', { mediaTypes: ['audio', 'video'] }), false);
});

test('mikrofon dla ekranu aplikacji i kopiowanie jak dotąd', () => {
  assert.equal(zapytaj('media', { mediaTypes: ['audio'] }), true);
  assert.equal(zapytaj('media', { mediaTypes: ['audio'], requestingUrl: 'https://obca.example/' }), false);
  assert.equal(zapytaj('clipboard-sanitized-write'), true);
});
