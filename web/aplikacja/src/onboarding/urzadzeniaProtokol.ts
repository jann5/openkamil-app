/*
 * Wymiana kluczy między tym urządzeniem a komputerem z Kamilem: czysta kryptografia, bez sieci i ekranu.
 * Druga strona i opis, dlaczego to tak wygląda: src/openkamil/urzadzenia/protokol.py. Zgodność obu pilnują wspólne
 * wartości w testy/urzadzeniaWektory.json.
 */
import { b64, zB64 } from './telefonProtokol.ts';

export const WERSJA = 1;
type Bajty = Uint8Array<ArrayBuffer>;
type Czesc = Bajty | string;
export type Kierunek = 'u2k' | 'k2u';

/** Co to urządzenie mówi o sobie. */
export type Gosc = { chwilowy: Bajty; podpis: Bajty; nazwa: string; jezyk: 'pl' | 'en' };

const utf8 = (s: string) => new TextEncoder().encode(s) as Bajty;

export function zlacz(...czesci: Bajty[]): Bajty {
  const out = new Uint8Array(czesci.reduce((n, c) => n + c.length, 0));
  let od = 0;
  for (const c of czesci) {
    out.set(c, od);
    od += c.length;
  }
  return out;
}

/** Części z długościami, żeby dwie różne listy nigdy nie dały tych samych bajtów. */
export function rama(...czesci: Czesc[]): Bajty {
  return zlacz(
    ...czesci.flatMap((c) => {
      const b = typeof c === 'string' ? utf8(c) : c;
      const dl = new Uint8Array(4);
      new DataView(dl.buffer).setUint32(0, b.length);
      return [dl, b];
    }),
  );
}

export const skrot = async (...czesci: Czesc[]): Promise<Bajty> => new Uint8Array(await crypto.subtle.digest('SHA-256', rama(...czesci)));
export const losowe = (ile: number): Bajty => crypto.getRandomValues(new Uint8Array(ile));
export const hex = (b: Bajty) => Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
export const rowne = (a: Bajty, b: Bajty) => a.length === b.length && a.every((x, i) => x === b[i]);

/* ---------- klucze ---------- */

/** Klucz na jedną prośbę. Prywatnej części nie da się wyjąć z przeglądarki. */
export const nowyChwilowy = () => crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits']);
/** Klucz, którym to urządzenie podpisuje decyzje o innych. Też zostaje w przeglądarce. */
export const nowyPodpis = () => crypto.subtle.generateKey({ name: 'ECDSA', namedCurve: 'P-256' }, false, ['sign', 'verify']);
export const publiczny = async (k: CryptoKey): Promise<Bajty> => new Uint8Array(await crypto.subtle.exportKey('raw', k));

export const odcisk = (klucz: Bajty) => skrot('openkamil-komputer', klucz);
export const skrotGoscia = (g: Gosc) => skrot('openkamil-gosc', g.chwilowy, g.podpis, g.nazwa, g.jezyk);
export const polaGoscia = (g: Gosc) => ({ klucz: b64(g.chwilowy), podpis: b64(g.podpis), nazwa: g.nazwa, jezyk: g.jezyk });

async function wspolne(nasz: CryptoKey, ich: Bajty): Promise<Bajty> {
  const k = await crypto.subtle.importKey('raw', ich, { name: 'ECDH', namedCurve: 'P-256' }, false, []); // sprawdza, czy to punkt krzywej
  return new Uint8Array(await crypto.subtle.deriveBits({ name: 'ECDH', public: k }, nasz, 256));
}

async function hkdf(material: Bajty, salt: Bajty, info: Bajty): Promise<Bajty> {
  const k = await crypto.subtle.importKey('raw', material, 'HKDF', false, ['deriveBits']);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt, info }, k, 256));
}

/* ---------- szyfrowane wiadomości ---------- */

const aes = (klucz: Bajty) => crypto.subtle.importKey('raw', klucz, 'AES-GCM', false, ['encrypt', 'decrypt']);
const opcje = (iv: Bajty, kierunek: Kierunek) => ({ name: 'AES-GCM', iv, additionalData: utf8(`openkamil-poczekalnia|${kierunek}`) });

export async function zamknij(klucz: Bajty, kierunek: Kierunek, tresc: unknown): Promise<string> {
  const iv = losowe(12);
  const ct = await crypto.subtle.encrypt(opcje(iv, kierunek), await aes(klucz), utf8(JSON.stringify(tresc)));
  return b64(zlacz(iv, new Uint8Array(ct)));
}

/** Rzuca, gdy szyfrogram nie jest dla nas. */
export async function otworz(klucz: Bajty, kierunek: Kierunek, dane: string): Promise<Record<string, unknown>> {
  const b = zB64(dane);
  const jawne = await crypto.subtle.decrypt(opcje(b.slice(0, 12), kierunek), await aes(klucz), b.slice(12));
  const t: unknown = JSON.parse(new TextDecoder().decode(jawne));
  if (!t || typeof t !== 'object' || Array.isArray(t)) throw new Error('tresc');
  return t as Record<string, unknown>;
}

/* ---------- kod QR ---------- */

export type Kod = { pokoj: string; sekret: Bajty; odcisk: Bajty };

export function czytajKod(hash: string): Kod | null {
  const m = hash.match(/^#kod=([0-9a-f]{32})\.([A-Za-z0-9_-]{43})\.([A-Za-z0-9_-]{43})$/);
  return m && { pokoj: m[1], sekret: zB64(m[2]), odcisk: zB64(m[3]) };
}

export const kluczKodu = (k: Kod) => hkdf(k.sekret, new Uint8Array(0), rama('openkamil-kod', String(WERSJA), k.pokoj));

export async function sesjaKodu(k: Kod, g: Gosc, nasz: CryptoKey, komputer: Bajty, chwilowy: Bajty): Promise<Bajty> {
  const material = zlacz(await wspolne(nasz, komputer), await wspolne(nasz, chwilowy));
  return hkdf(material, k.sekret, await skrot('openkamil-kod-sesja', String(WERSJA), k.pokoj, await skrotGoscia(g), komputer, chwilowy));
}

/* ---------- cztery cyfry ---------- */

/** Komputer z listy na koncie: pokój próśb, numer komputera i jego klucz publiczny. */
export type AdresKomputera = { pokoj: string; id: string; klucz: Bajty };

export function czytajAdres(adres: unknown): AdresKomputera | null {
  const m = typeof adres === 'string' ? adres.match(/^([0-9a-f]{32})\.([0-9a-f]{32})\.([A-Za-z0-9_-]{87})$/) : null;
  return m && { pokoj: m[1], id: m[2], klucz: zB64(m[3]) };
}

export const zobowiazanie = async (nr: string, k: AdresKomputera, g: Gosc, los: Bajty) =>
  skrot('openkamil-prosba', String(WERSJA), 'urzadzenie', nr, 'komputer', k.id, k.klucz, await skrotGoscia(g), los);

export async function uzgodnij(nr: string, k: AdresKomputera, g: Gosc, nasz: CryptoKey, los: Bajty, losKomputera: Bajty, chwilowy: Bajty): Promise<{ sesja: Bajty; cyfry: string }> {
  const material = zlacz(await wspolne(nasz, k.klucz), await wspolne(nasz, chwilowy));
  const rozmowa = await skrot('openkamil-prosba-sesja', String(WERSJA), nr, k.id, k.klucz, chwilowy, await skrotGoscia(g), await zobowiazanie(nr, k, g, los));
  const sol = zlacz(los, losKomputera);
  const liczba = new DataView((await hkdf(material, sol, rama('cyfry', rozmowa))).buffer).getBigUint64(0);
  return { sesja: await hkdf(material, sol, rama('sesja', rozmowa)), cyfry: String(liczba % 10_000n).padStart(4, '0') };
}

/* ---------- decyzje podpisane przez to urządzenie ---------- */

export type Decyzja = {
  co: 'wpusc' | 'odrzuc' | 'wstrzymaj' | 'wznow' | 'odlacz' | 'klucz';
  /** To urządzenie, urządzenie albo prośba, której dotyczy decyzja, i numer komputera. */
  kto: string;
  kogo: string;
  komputer: string;
  cyfry?: string;
  klucz?: string;
};

export async function podpisz(klucz: CryptoKey, d: Decyzja, czas = Date.now()): Promise<string> {
  const tresc = b64(utf8(JSON.stringify({ ...d, numer: hex(losowe(16)), czas })));
  const podpis = await crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, klucz, utf8(`openkamil-decyzja|1|${tresc}`));
  return `1.${tresc}.${b64(new Uint8Array(podpis))}`;
}
