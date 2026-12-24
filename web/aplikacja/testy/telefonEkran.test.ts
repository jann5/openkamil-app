import assert from 'node:assert/strict';
import { test } from 'node:test';

import { haszPary, jakDodacDoEkranu, kolorPaska, naIos, trzymacPareWAdresie } from '../src/onboarding/telefonEkran.ts';

const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';
const IPAD_JAK_MAC = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15';
const ANDROID = 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36';

test('iPhone i iPad (także przedstawiający się jak Mac) to iOS; Mac bez dotyku i Android nie', () => {
  assert.equal(naIos({ ua: IPHONE, dotyk: 5 }), true);
  assert.equal(naIos({ ua: IPAD_JAK_MAC, dotyk: 5 }), true);
  assert.equal(naIos({ ua: IPAD_JAK_MAC, dotyk: 0 }), false);
  assert.equal(naIos({ ua: ANDROID, dotyk: 5 }), false);
});

test('para zostaje w adresie tylko w Safari na iOS, nie w ikonie z ekranu i nie na Androidzie', () => {
  assert.equal(trzymacPareWAdresie({ ua: IPHONE, dotyk: 5, zEkranu: false }), true);
  assert.equal(trzymacPareWAdresie({ ua: IPHONE, dotyk: 5, zEkranu: true }), false);
  assert.equal(trzymacPareWAdresie({ ua: ANDROID, dotyk: 5, zEkranu: false }), false);
});

test('hasz pary ma ten sam kształt co adres z kodu QR (telefon.py paruj)', () => {
  const p = { pokoj: 'a'.repeat(32), urz: 'b'.repeat(16), klucz: 'c'.repeat(43) };
  assert.match(haszPary(p), /^#para=([0-9a-f]{32})\.([0-9a-f]{16})\.([A-Za-z0-9_-]{43})$/);
});

test('podpowiedź dodania do ekranu: brak w ikonie, instrukcja na iOS, przycisk albo menu na Androidzie', () => {
  assert.equal(jakDodacDoEkranu({ ua: IPHONE, dotyk: 5, zEkranu: true }, false), null);
  assert.match(jakDodacDoEkranu({ ua: IPHONE, dotyk: 5, zEkranu: false }, false) ?? '', /Do ekranu początkowego/);
  assert.match(jakDodacDoEkranu({ ua: ANDROID, dotyk: 5, zEkranu: false }, true) ?? '', /pełnym ekranie/);
  assert.match(jakDodacDoEkranu({ ua: ANDROID, dotyk: 5, zEkranu: false }, false) ?? '', /trzy kropki/);
});

test('kolor paska stanu jak tło aplikacji', () => {
  assert.equal(kolorPaska(false), '#ffffff');
  assert.equal(kolorPaska(true), '#212121');
});
