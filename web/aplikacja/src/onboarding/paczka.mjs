// „Pobierz moje dane” po stronie przeglądarki: klucze, otwieranie paczki i zapis pliku .zip. Bez bibliotek.
//
// Strona, która zamawia paczkę, woła noweKlucze() i trzyma parę u siebie (IndexedDB przyjmuje CryptoKey, a prywatnego
// nie da się z niej wyjąć). `publiczny` idzie do centrali, a gotową paczkę otwiera tylko ta para.
// Tego samego klucza używa parowanie.

const OAEP = { name: 'RSA-OAEP', hash: 'SHA-256' };
const ZNACZNIK = 16; // tyle AES-GCM dokłada do każdego kawałka

export class ZlaPaczka extends Error {}

export const zBase64url = (t) => Uint8Array.from(atob(t.replaceAll('-', '+').replaceAll('_', '/')), (c) => c.charCodeAt(0));
export const naBase64url = (b) =>
  btoa(String.fromCharCode(...new Uint8Array(b))).replaceAll('+', '-').replaceAll('/', '_').replaceAll('=', '');

/** Nowa para dla jednego zamówienia: `{ prywatny: CryptoKey, publiczny: string }`. */
export async function noweKlucze() {
  const para = await crypto.subtle.generateKey(
    { ...OAEP, modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]) },
    false,
    ['encrypt', 'decrypt'],
  );
  return { prywatny: para.privateKey, publiczny: naBase64url(await crypto.subtle.exportKey('spki', para.publicKey)) };
}

/** Bajty z kolejnych części jako jeden strumień: `czesci` to adresy albo funkcje, które dają ReadableStream. */
async function* bajty(czesci, pobierz) {
  for (const c of czesci) {
    const r = await pobierz(c);
    if (!r.ok || !r.body) throw new ZlaPaczka(`część paczki nie przyszła (${r.status})`);
    for await (const b of iteruj(r.body)) yield b;
  }
}

// Safari nie umie jeszcze `for await` po strumieniu.
async function* iteruj(strumien) {
  const czytnik = strumien.getReader();
  try {
    for (;;) {
      const { done, value } = await czytnik.read();
      if (done) return;
      yield value;
    }
  } finally {
    czytnik.releaseLock();
  }
}

/** Skleja wchodzące bajty i oddaje je po tyle, ile trzeba, bez przepisywania całości za każdym razem. */
class Kolejka {
  constructor() {
    this.kawalki = [];
    this.ile = 0;
  }
  dodaj(b) {
    if (b.length) this.kawalki.push(b);
    this.ile += b.length;
  }
  zdejmij(n) {
    const w = new Uint8Array(n);
    let jest = 0;
    while (jest < n) {
      const b = this.kawalki[0];
      const biore = Math.min(b.length, n - jest);
      w.set(b.subarray(0, biore), jest);
      jest += biore;
      if (biore === b.length) this.kawalki.shift();
      else this.kawalki[0] = b.subarray(biore);
    }
    this.ile -= n;
    return w;
  }
}

/** Otwarta paczka kawałek po kawałku. Ucięta, zamieniona albo cudza rzuca ZlaPaczka, więc nie zapisuj przed końcem. */
export async function* otworz(zrodlo, prywatny) {
  const k = new Kolejka();
  let naglowek = '';
  let aes = null;
  let kawalek = 0;
  let nr = 0n;
  const odszyfruj = async (dane, ostatni) => {
    const nonce = new Uint8Array(12);
    new DataView(nonce.buffer).setBigUint64(3, nr++);
    nonce[11] = ostatni ? 1 : 0;
    try {
      return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: nonce }, aes, dane));
    } catch {
      throw new ZlaPaczka('paczka jest niepełna albo uszkodzona');
    }
  };
  for await (let b of zrodlo) {
    if (!aes) {
      const koniec = b.indexOf(10);
      naglowek += new TextDecoder().decode(koniec < 0 ? b : b.subarray(0, koniec));
      if (naglowek.length > 2000) throw new ZlaPaczka('to nie jest paczka z danymi');
      if (koniec < 0) continue;
      ({ aes, kawalek } = await otworzNaglowek(naglowek, prywatny));
      b = b.subarray(koniec + 1);
    }
    k.dodaj(b);
    // Pełny kawałek czeka na następny bajt, bo może być ostatni.
    while (k.ile > kawalek + ZNACZNIK) yield await odszyfruj(k.zdejmij(kawalek + ZNACZNIK), false);
  }
  if (!aes) throw new ZlaPaczka('to nie jest paczka z danymi');
  yield await odszyfruj(k.zdejmij(k.ile), true);
}

async function otworzNaglowek(tekst, prywatny) {
  try {
    const n = JSON.parse(tekst);
    if (n.v !== 1 || !(n.kawalek > 0 && n.kawalek <= 16 * 1024 * 1024)) throw new Error('kształt');
    const klucz = new TextDecoder().decode(await crypto.subtle.decrypt(OAEP, prywatny, zBase64url(n.klucz)));
    const aes = await crypto.subtle.importKey('raw', zBase64url(klucz), 'AES-GCM', false, ['decrypt']);
    return { aes, kawalek: n.kawalek };
  } catch {
    throw new ZlaPaczka('ta przeglądarka nie ma klucza do tej paczki');
  }
}

/**
 * Pobiera części po kolei, otwiera je i oddaje jeden plik do zapisania. Przeglądarka trzyma Blob na dysku, więc duża paczka
 * nie zjada pamięci karty. `postep(bajty)` woła po każdym kawałku.
 */
export async function pobierzPaczke(adresy, prywatny, { pobierz = fetch, postep = () => {} } = {}) {
  let czesci = [];
  const gotowe = [];
  let ile = 0;
  for await (const b of otworz(bajty(adresy, pobierz), prywatny)) {
    czesci.push(b);
    ile += b.length;
    if (czesci.length >= 32) {
      gotowe.push(new Blob(czesci));
      czesci = [];
    }
    postep(ile);
  }
  return new Blob([...gotowe, ...czesci], { type: 'application/zip' });
}

/** Zwykłe „zapisz plik” w przeglądarce. */
export function zapisz(blob, nazwa = 'Moje dane z Kamila.zip') {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = nazwa;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60_000);
}
