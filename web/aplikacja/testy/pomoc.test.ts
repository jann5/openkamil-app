import { ZerwanePolaczenie } from '../src/app/przejecieZdalnie.ts';
import assert from 'node:assert/strict';
import { test } from 'node:test';

import { kluczSesji, nowaPara, Pomoc, pomocZHasza, publiczny } from '../src/onboarding/pomoc.ts';
import { b64, zB64 } from '../src/onboarding/telefonProtokol.ts';

const W = { pokoj: '0123456789abcdef'.repeat(2), urz: '0123456789abcdef', klucz: b64(new Uint8Array(32).fill(7)), bilet: 'AbC_-123456789012345678901234' };

test('jednorazowe wejście tylko z pełnego linku', () => {
  assert.deepEqual(pomocZHasza(`#pomoc=${W.pokoj}.${W.urz}.${W.klucz}.${W.bilet}`), W);
  for (const zly of ['', `#para=${W.pokoj}.${W.urz}.${W.klucz}`, `#pomoc=${W.pokoj}.${W.urz}.${W.klucz}`, `#pomoc=${W.pokoj}.${W.urz}.${W.klucz}.${W.bilet}&x=1`]) assert.equal(pomocZHasza(zly), null);
});

test('klucz sesji jest taki sam jak u Kamila (goscie.przywitaj)', async () => {
  const pkcs8 = zB64('MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAK2ehRANCAAQ-ZpU6lXjQfKxLl-_novGF0jRm1T2RLjTkeEW_SnSag0p5qzXh8H6UzRI5LZ89SXNLlILXvMdbW3CzSoFQRv1u');
  const privateKey = await crypto.subtle.importKey('pkcs8', pkcs8, { name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits']);
  const ich = 'BHnciGFietzQOHYrUI-yToS-WIprrs7gcGnuN1oEDDN-iZBHiSpJHKGFqLEYi5NYF27uhYQE1KIyx6YWUmmGmlo';
  assert.equal(await kluczSesji(W, { privateKey } as CryptoKeyPair, ich), 'V3uQ2Tmae1dN7bSs1TgBW_AEke9RbRTVexa0-knopCY');
});

/** Kamil po drugiej stronie przekaźnika (goscie.py): kto otworzy link drugi, dostaje „zajęte”. */
function kamil() {
  const aad = (k: string) => new TextEncoder().encode(`openkamil|${W.pokoj}|${W.urz}|${k}`);
  const aes = (k: string) => crypto.subtle.importKey('raw', zB64(k), 'AES-GCM', false, ['encrypt', 'decrypt']);
  const stan = { sesja: '', pierwszy: '', typy: [] as string[], gluchy: 0, polaczen: 0, zaszyfrowane: [] as string[], zerwij: () => {} };
  const odpowiedz = async (dane: string) => {
    const u8 = zB64(dane);
    for (const k of [stan.sesja, W.klucz].filter(Boolean)) {
      let t: Record<string, unknown>;
      try {
        t = JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: u8.subarray(0, 12), additionalData: aad('t2k') }, await aes(k), u8.subarray(12))));
      } catch {
        continue;
      }
      stan.typy.push(String(t.typ));
      if (stan.gluchy > 0) return void stan.gluchy--;
      let o: Record<string, unknown> = { id: t.id, nr: 1, obraz: 'x' };
      if (t.typ === 'gosc') {
        if (stan.pierwszy && stan.pierwszy !== t.klucz) o = { id: t.id, stan_okna: { koniec: true, tekst: 'Zajęte.' } };
        else {
          const moja = await nowaPara();
          stan.pierwszy = String(t.klucz);
          o = { id: t.id, klucz: await publiczny(moja) };
          stan.sesja = await kluczSesji(W, moja, stan.pierwszy);
        }
      }
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const ct = await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: aad('k2t') }, await aes(k), new TextEncoder().encode(JSON.stringify(o)));
      return b64(new Uint8Array([...iv, ...new Uint8Array(ct)]));
    }
  };
  class Gniazdo {
    onopen?: () => void;
    onmessage?: (e: { data: string }) => void;
    onclose?: () => void;
    constructor(adres: string) {
      assert.equal(adres, `wss://p/${W.pokoj}?rola=telefon&urzadzenie=${W.urz}`);
      stan.polaczen++;
      stan.zerwij = () => this.onclose?.();
      setTimeout(() => this.onopen?.());
    }
    send(t: string) {
      const { dane } = JSON.parse(t);
      stan.zaszyfrowane.push(dane);
      this.onmessage?.({ data: JSON.stringify({ typ: 'stan', komputer: 'online' }) });
      void odpowiedz(dane).then((d) => d && this.onmessage?.({ data: JSON.stringify({ typ: 'wiadomosc', od: 'komputer', dane: d }) }));
    }
    close() {
      this.onclose?.();
    }
  }
  (globalThis as { WebSocket: unknown }).WebSocket = Gniazdo;
  return stan;
}
const schowek = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v) };
};

test('wita się raz, a po odświeżeniu karty dalej ma swoje okno', async () => {
  const k = kamil();
  const karta = schowek();
  const p = new Pomoc(W, 'wss://p', karta);
  const [a, b] = await Promise.all([p.klatkaOkna(W.bilet, ''), p.klatkaOkna(W.bilet, '')]);
  assert.ok(a.obraz && b.obraz);
  await p.ruchOkna(W.bilet, 1, { rodzaj: 'tekst', tekst: 'x' });
  assert.deepEqual(k.typy, ['gosc', 'okno_klatka', 'okno_klatka', 'okno_ruch']);
  p.zamknij();
  await new Pomoc(W, 'wss://p', karta).klatkaOkna(W.bilet, '');
  assert.equal(k.typy.filter((t) => t === 'gosc').length, 1);
  await assert.rejects(new Pomoc(W, 'wss://p', schowek()).klatkaOkna(W.bilet, ''), (e: Error & { koniec?: boolean }) => e.koniec === true && e.message === 'Zajęte.');
});

test('cisza to zdanie, co zrobić, i nowe połączenie przy następnej próbie', async () => {
  const k = kamil();
  k.gluchy = 1;
  const p = new Pomoc(W, 'wss://p', null, 60);
  await assert.rejects(p.klatkaOkna(W.bilet, ''), (e: Error & { koniec?: boolean }) => e.koniec === false && e.message.length > 10);
  await new Promise((r) => setTimeout(r, 1000));
  k.gluchy = 0; // na wolnej maszynie cisza mija, zanim pierwsze pytanie w ogóle wyjdzie
  (p as unknown as { czekajMs: number }).czekajMs = 10_000; // krótka miała być tylko cisza, a to prawdziwe połączenie
  assert.ok((await p.klatkaOkna(W.bilet, '')).obraz);
  assert.equal(k.polaczen, 2);
});

test('zerwane połączenie kończy pytanie od razu, więc ruch można ponowić z tym samym znakiem', async () => {
  const k = kamil();
  const p = new Pomoc(W, 'wss://p', null);
  await p.klatkaOkna(W.bilet, '');
  k.gluchy = 1;
  const ruch = p.ruchOkna(W.bilet, 1, { rodzaj: 'tekst', tekst: 'x' }, 'znak');
  setTimeout(() => k.zerwij(), 20);
  const od = performance.now();
  await assert.rejects(ruch, ZerwanePolaczenie);
  assert.ok(performance.now() - od < 1000);
});
