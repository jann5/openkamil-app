import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { zaloguj, zaszyfruj, type KanalLogowania, type StanLogowania, type Wysylka } from '../src/app/logowanieZdalnie.ts';
import { BladPrzejecia, ZerwanePolaczenie } from '../src/app/przejecieZdalnie.ts';
import { nowaPara, publiczny } from '../src/onboarding/pomoc.ts';
import { zB64 } from '../src/onboarding/telefonProtokol.ts';

const PARA = { pokoj: 'a'.repeat(32), urz: 'b'.repeat(16) };
const BILET = 'AbC_-123456789012345678901234';
const S = { adres: 'https://sklep.example', krok: 'haslo' };
const TRESC = { login: 'ala@example.com', haslo: 'Zażółć-7', zapisz: false };
const utf8 = (t: string) => new TextEncoder().encode(t);

async function otworz(nasz: CryptoKeyPair, w: Wysylka, adres: string, krok: string) {
  const ich = await crypto.subtle.importKey('raw', zB64(w.klucz), { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  const sekret = await crypto.subtle.deriveBits({ name: 'ECDH', public: ich }, nasz.privateKey, 256);
  const hkdf = await crypto.subtle.importKey('raw', sekret, 'HKDF', false, ['deriveKey']);
  const klucz = await crypto.subtle.deriveKey(
    { name: 'HKDF', hash: 'SHA-256', salt: utf8(w.nr), info: utf8(`openkamil-logowanie|${PARA.pokoj}|${PARA.urz}|${w.bilet}`) },
    hkdf,
    { name: 'AES-GCM', length: 256 },
    false,
    ['decrypt'],
  );
  const d = zB64(w.dane);
  return JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: d.slice(0, 12), additionalData: utf8(`${w.nr}|${adres}|${krok}`) }, klucz, d.slice(12))));
}

/** Kamil na niby: `droga` mówi, co dzieje się z wysyłką. */
function kamil(droga: { wyslij: (w: Wysylka) => Promise<{ ok: boolean; powod?: 'pozno' | 'trwa' }>; stan?: () => Promise<Partial<StanLogowania>>; klucz?: () => void }) {
  const wyslane: Wysylka[] = [];
  const nasze: CryptoKeyPair[] = [];
  const kanal: KanalLogowania = {
    para: () => PARA,
    klucz: async () => {
      droga.klucz?.();
      const p = await nowaPara();
      nasze.push(p);
      return { nr: `nr${nasze.length}`, klucz: await publiczny(p) };
    },
    wyslij: (w) => {
      wyslane.push(w);
      return droga.wyslij(w);
    },
    stan: async () => ({ adres: S.adres, host: 'sklep.example', krok: 'czekam', ...(await droga.stan?.()) }) as StanLogowania,
  };
  return { kanal, wyslane, nasze };
}

test('hasło wychodzi raz, a na drodze nie widać ani jego, ani loginu', async () => {
  const k = kamil({ wyslij: async () => ({ ok: true }) });
  const kolejnosc: string[] = [];
  assert.deepEqual(await zaloguj(k.kanal, BILET, S, TRESC, { wychodzi: () => kolejnosc.push('pola puste') }), { ok: true });
  assert.deepEqual(kolejnosc, ['pola puste']);
  assert.equal(k.wyslane.length, 1);
  const droga = JSON.stringify(k.wyslane);
  for (const tajne of [TRESC.login, TRESC.haslo, Buffer.from(TRESC.haslo).toString('base64url')]) assert.ok(!droga.includes(tajne));
  assert.deepEqual(await otworz(k.nasze[0], k.wyslane[0], S.adres, S.krok), TRESC);
  await assert.rejects(otworz(k.nasze[0], k.wyslane[0], 'https://inny.example', S.krok)); // inny adres niż na karcie
  await assert.rejects(otworz(k.nasze[0], k.wyslane[0], S.adres, 'kod'));
});

test('komputer niedostępny: nic nie wychodzi, a pola zostają', async () => {
  const k = kamil({
    wyslij: async () => ({ ok: true }),
    klucz: () => {
      throw new Error('Komputer jest niedostępny.');
    },
  });
  let wyszlo = false;
  await assert.rejects(zaloguj(k.kanal, BILET, S, TRESC, { wychodzi: () => (wyszlo = true) }), /niedostępny/);
  assert.ok(!wyszlo && k.wyslane.length === 0);
});

test('zerwanie przed wysyłką: prośba o klucz idzie jeszcze raz, hasło dalej wychodzi raz', async () => {
  let ile = 0;
  const zrywa = (razy: number) => () => {
    if (++ile <= razy) throw new ZerwanePolaczenie('zerwane');
  };
  const k = kamil({ wyslij: async () => ({ ok: true }), klucz: zrywa(2) });
  assert.deepEqual(await zaloguj(k.kanal, BILET, S, TRESC), { ok: true });
  assert.equal(k.wyslane.length, 1);
  ile = 0;
  const nigdy = kamil({ wyslij: async () => ({ ok: true }), klucz: zrywa(99) });
  await assert.rejects(zaloguj(nigdy.kanal, BILET, S, TRESC), /zerwane/);
  assert.equal(nigdy.wyslane.length, 0);
});

test('wysyłka dochodzi chwilę po zerwaniu: telefon nie mówi, że przepadła', async () => {
  let pytan = 0;
  const k = kamil({
    wyslij: async () => {
      throw new ZerwanePolaczenie('zerwane');
    },
    stan: async () => (++pytan < 2 ? { krok: 'haslo' } : { ostatni: 'nr1' }),
  });
  assert.deepEqual(await zaloguj(k.kanal, BILET, S, TRESC, { coMs: 1 }), { ok: true });
  assert.equal(k.wyslane.length, 1);
});

test('zgubiona odpowiedź: telefon pyta, czy doszło, i nie wysyła drugi raz', async () => {
  const cisza = async () => {
    throw new Error('cisza');
  };
  let proby = 0;
  const doszlo = kamil({
    wyslij: cisza,
    stan: async () => {
      if (++proby < 3) throw new Error('nadal bez zasięgu');
      return { ostatni: 'nr1' };
    },
  });
  assert.deepEqual(await zaloguj(doszlo.kanal, BILET, S, TRESC, { coMs: 1 }), { ok: true });
  const nie = kamil({ wyslij: cisza, stan: async () => ({ krok: 'haslo', ostatni: 'nr0' }) });
  assert.deepEqual(await zaloguj(nie.kanal, BILET, S, TRESC, { coMs: 1 }), { ok: false, powod: 'nie_doszlo' });
  const zamkniete = kamil({ wyslij: cisza, stan: cisza as never });
  assert.deepEqual(await zaloguj(zamkniete.kanal, BILET, S, TRESC, { coMs: 1, zyje: () => false }), { ok: false, powod: 'nie_doszlo' });
  for (const k of [doszlo, nie, zamkniete]) assert.equal(k.wyslane.length, 1);
});

test('odmowy Kamila wracają do karty, a zamknięta prośba kończy od razu', async () => {
  assert.deepEqual(await zaloguj(kamil({ wyslij: async () => ({ ok: false, powod: 'pozno' }) }).kanal, BILET, S, TRESC), { ok: false, powod: 'pozno' });
  assert.deepEqual(await zaloguj(kamil({ wyslij: async () => ({ ok: false, powod: 'trwa' }) }).kanal, BILET, S, TRESC), { ok: true });
  const koniec = kamil({
    wyslij: async () => {
      throw new BladPrzejecia('Wygasło.', true);
    },
  });
  await assert.rejects(zaloguj(koniec.kanal, BILET, S, TRESC), /Wygasło/);
});

test('szyfruje kluczem, który zna też Kamil (ten sam zapis co w teście Pythona)', async () => {
  const w = JSON.parse(readFileSync(new URL('./logowanie.wektor.json', import.meta.url), 'utf8'));
  const klucz = await crypto.subtle.importKey('jwk', w.prywatny, { name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits']);
  assert.deepEqual(await otworz({ privateKey: klucz } as CryptoKeyPair, w.wysylka, w.adres, w.krok), w.tresc);
  const nowa = await zaszyfruj(PARA, w.wysylka.bilet, { nr: w.wysylka.nr, klucz: w.publiczny }, w.adres, w.krok, w.tresc);
  assert.deepEqual(await otworz({ privateKey: klucz } as CryptoKeyPair, nowa, w.adres, w.krok), w.tresc);
});
