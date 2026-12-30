import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  bajtyKlucza,
  opisPowiadomien,
  stanPowiadomien,
  subskrypcjaDlaKomputera,
  tenSamKlucz,
  trescPowiadomienia,
  type Srodowisko,
} from '../src/onboarding/telefonPush.ts';

const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1';
const ANDROID = 'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36';
const s = (z: Partial<Srodowisko> & { ua?: string }): Srodowisko => {
  const { ua = ANDROID, ...reszta } = z;
  return { ios: ua === IPHONE, zEkranu: false, obsluga: true, zgoda: 'default', subskrybowany: false, ...reszta };
};

test('w karcie Safari na iPhonie trzeba najpierw dodać ikonę do ekranu, nawet gdy przeglądarka nic nie udostępnia', () => {
  assert.equal(stanPowiadomien(s({ ua: IPHONE, obsluga: false })), 'ios-z-ekranu');
  assert.equal(stanPowiadomien(s({ ua: IPHONE, obsluga: true })), 'ios-z-ekranu');
  assert.match(opisPowiadomien(s({ ua: IPHONE })), /tylko z ikony Kamila na ekranie początkowym \(iOS 16\.4/);
});

test('z ikony na iPhonie można włączyć; starszy iOS bez obsługi dostaje jasną informację', () => {
  assert.equal(stanPowiadomien(s({ ua: IPHONE, zEkranu: true })), 'mozna');
  assert.equal(stanPowiadomien(s({ ua: IPHONE, zEkranu: true, obsluga: false })), 'nieobslugiwane');
  assert.match(opisPowiadomien(s({ ua: IPHONE, zEkranu: true, obsluga: false })), /iOS 16\.4/);
  assert.match(opisPowiadomien(s({ ua: IPHONE, zEkranu: true })), /ekranie początkowym/);
});

test('Android: można, włączone, zablokowane, nieobsługiwane', () => {
  assert.equal(stanPowiadomien(s({})), 'mozna');
  assert.equal(stanPowiadomien(s({ zgoda: 'granted' })), 'mozna'); // zgoda jest, ale subskrypcji jeszcze nie ma
  assert.equal(stanPowiadomien(s({ zgoda: 'granted', subskrybowany: true })), 'wlaczone');
  assert.equal(stanPowiadomien(s({ zgoda: 'denied' })), 'zablokowane');
  assert.equal(stanPowiadomien(s({ obsluga: false })), 'nieobslugiwane');
  assert.equal(stanPowiadomien(s({ zgoda: 'denied', subskrybowany: true })), 'zablokowane');
});

test('gdy powiadomienia można po prostu włączyć, mówi to sam przycisk, a na iPhonie zostaje uwaga', () => {
  assert.equal(opisPowiadomien(s({})), '');
  assert.notEqual(opisPowiadomien(s({ ios: true, zEkranu: true })), '');
});

test('klucz serwera: base64url na bajty i porównanie z kluczem istniejącej subskrypcji', () => {
  const klucz = 'BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8';
  const b = bajtyKlucza(klucz);
  assert.equal(b.length, 65);
  assert.equal(b[0], 4);
  assert.equal(tenSamKlucz(b.buffer, klucz), true);
  assert.equal(tenSamKlucz(bajtyKlucza('BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4').buffer, klucz), false);
  assert.equal(tenSamKlucz(null, klucz), false);
});

test('do komputera idzie tylko adres i dwa klucze', () => {
  const w = subskrypcjaDlaKomputera({ endpoint: 'https://x', keys: { p256dh: 'a', auth: 'b' }, expirationTime: null, ciastko: 'x' } as never);
  assert.deepEqual(w, { endpoint: 'https://x', keys: { p256dh: 'a', auth: 'b' } });
  assert.deepEqual(subskrypcjaDlaKomputera({}), { endpoint: '', keys: { p256dh: '', auth: '' } });
});

test('treść powiadomienia ze śmieciowych danych: krótkie teksty albo domyślne', () => {
  assert.deepEqual(trescPowiadomienia({ tytul: 'OpenKamil', tekst: 'Kamil skończył', tag: 'z1' }), { tytul: 'OpenKamil', tekst: 'Kamil skończył', tag: 'z1' });
  assert.deepEqual(trescPowiadomienia(null), { tytul: 'OpenKamil', tekst: 'Kamil ma dla Ciebie wiadomość', tag: 'kamil' });
  assert.equal(trescPowiadomienia({ tekst: 'x'.repeat(500) }).tekst.length, 80);
  assert.equal(trescPowiadomienia({ tekst: 12 }).tekst, 'Kamil ma dla Ciebie wiadomość');
});
