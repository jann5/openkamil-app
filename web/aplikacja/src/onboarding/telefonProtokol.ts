/*
 * Wiadomości od Kamila na komputerze do telefonu: czysta logika bez przeglądarki, sprawdzana testem
 * (testy/telefonProtokol.test.ts). Połączenie i szyfrowanie są w telefon.ts, a druga strona w src/openkamil/telefon.py.
 */
import type { ApiAi, OdpowiedzSerwera, PlikNaDysku, ProsbaApi, SzkicApi, WynikZlecenia } from './apiAi';
import { czynnosc, tekstCzynnosci, type Czynnosc } from '../app/czynnosci.ts';
import { T, jezyk } from '../i18n/index.ts';

/** Co Kamil robi teraz z tym zleceniem: krótki opis kroku, miejsce w kolejce albo początek pracy (jak w oknie aplikacji). */
export type PostepZlecenia = { tekst: string } | { kolejka: number } | { zaczynam: true } | { teraz: Czynnosc };

/** Wiadomość `postep` / `kolejka` / `zaczynam` / `teraz` z komputera jako postęp. null: to nie postęp albo pusta treść. */
export function postepZWiadomosci(t: Record<string, unknown>): PostepZlecenia | null {
  if (t.typ === 'postep' && typeof t.tekst === 'string' && t.tekst.trim()) return { tekst: t.tekst.trim() };
  if (t.typ === 'kolejka' && typeof t.nr === 'number' && Number.isFinite(t.nr)) return { kolejka: Math.max(1, Math.round(t.nr)) };
  if (t.typ === 'zaczynam') return { zaczynam: true };
  if (t.typ === 'teraz') {
    const c = czynnosc(t);
    return c && { teraz: c };
  }
  return null;
}

/** Tekst w miejscu „Kamil pracuje…” w wątku na telefonie. */
export function tekstPostepu(p: PostepZlecenia): string {
  if ('tekst' in p) return p.tekst;
  if ('kolejka' in p) return T.telefon.kolejka(p.kolejka);
  if ('teraz' in p) return tekstCzynnosci(p.teraz, jezyk);
  return T.aplikacja.pracujeNaKomputerze;
}

/** Wynik zlecenia z wiadomości `wynik` (szkice do zgody i pliki tylko, gdy są). */
export function wynikZWiadomosci(t: Record<string, unknown>): WynikZlecenia {
  const w: WynikZlecenia = { tekst: String(t.tekst ?? ''), dostawca: (t.dostawca as ApiAi | null) ?? null, ok: t.ok === true };
  const szkice = Array.isArray(t.szkice) ? (t.szkice as SzkicApi[]).filter((s) => s && typeof s.id === 'number') : [];
  const pliki = Array.isArray(t.pliki) ? (t.pliki as PlikNaDysku[]).filter((p) => p && typeof p.klucz === 'string') : [];
  if (szkice.length) w.szkice = szkice;
  // Tylko od Kamila na serwerze: tam przeglądarkę przejmuje się stąd, a nie w jego oknie na komputerze.
  const prosby = Array.isArray(t.prosby) ? (t.prosby as ProsbaApi[]).filter((p) => p && typeof p.id === 'string') : [];
  if (pliki.length) w.pliki = pliki;
  if (prosby.length) w.prosby = prosby;
  const formularze = Array.isArray(t.formularze) ? t.formularze.filter((f): f is string => typeof f === 'string') : [];
  if (formularze.length) w.formularze = formularze;
  if (t.wraca === true) w.wraca = true;
  return w;
}

/* ---------- base64url (jak _b64 w telefon.py) ---------- */

export function b64(u8: Uint8Array): string {
  let s = '';
  for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode(...u8.subarray(i, i + 0x8000));
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}
export function zB64(s: string): Uint8Array<ArrayBuffer> {
  const t = atob(s.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (s.length % 4)) % 4));
  const u8 = new Uint8Array(t.length);
  for (let i = 0; i < t.length; i++) u8[i] = t.charCodeAt(i);
  return u8;
}

/* ---------- szyfrowanie (zgodne z telefon.py) ---------- */

export type KluczPary = { pokoj: string; urz: string; klucz: string };
const aad = (p: KluczPary, kierunek: 't2k' | 'k2t') => new TextEncoder().encode(`openkamil|${p.pokoj}|${p.urz}|${kierunek}`);
const kluczAes = (p: KluczPary) => crypto.subtle.importKey('raw', zB64(p.klucz), 'AES-GCM', false, ['encrypt', 'decrypt']);

export async function szyfruj(p: KluczPary, tresc: unknown): Promise<string> {
  const nonce = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv: nonce, additionalData: aad(p, 't2k') },
    await kluczAes(p),
    new TextEncoder().encode(JSON.stringify(tresc)),
  );
  const out = new Uint8Array(12 + ct.byteLength);
  out.set(nonce);
  out.set(new Uint8Array(ct), 12);
  return b64(out);
}

export async function odszyfruj(p: KluczPary, dane: string): Promise<Record<string, unknown>> {
  const surowe = zB64(dane);
  const jawne = await crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: surowe.subarray(0, 12), additionalData: aad(p, 'k2t') },
    await kluczAes(p),
    surowe.subarray(12),
  );
  return JSON.parse(new TextDecoder().decode(jawne));
}

/* ---------- „ten telefon został odłączony na komputerze” ---------- */

/** Klucz jedynej wiadomości `odlaczony` (klucz_odlaczenia w telefon.py): HMAC-SHA256 klucza pary. Wyliczy go tylko
 *  ktoś, kto zna klucz pary, czyli komputer, z którym ten telefon jest sparowany. */
export async function kluczOdlaczenia(klucz: string, pokoj: string, urz: string): Promise<Uint8Array<ArrayBuffer>> {
  const k = await crypto.subtle.importKey('raw', zB64(klucz), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  return new Uint8Array(await crypto.subtle.sign('HMAC', k, new TextEncoder().encode(`openkamil|odlaczony|${pokoj}|${urz}`)));
}

/** Czy ta wiadomość od komputera mówi, że komputer odłączył ten telefon. Tylko szyfrogram kluczem odłączenia tej pary
 *  (z kierunkiem `odl`) z typem `odlaczony`: obcy, przekaźnik ani inny telefon nie odłączą nim cudzego telefonu. */
export async function czyOdlaczony(p: { pokoj: string; urz: string; klucz: string }, dane: string): Promise<boolean> {
  try {
    const surowe = zB64(dane);
    const k = await crypto.subtle.importKey('raw', await kluczOdlaczenia(p.klucz, p.pokoj, p.urz), 'AES-GCM', false, ['decrypt']);
    const jawne = await crypto.subtle.decrypt(
      { name: 'AES-GCM', iv: surowe.subarray(0, 12), additionalData: new TextEncoder().encode(`openkamil|${p.pokoj}|${p.urz}|odl`) },
      k,
      surowe.subarray(12),
    );
    return JSON.parse(new TextDecoder().decode(jawne))?.typ === 'odlaczony';
  } catch {
    return false;
  }
}

/* ---------- pliki w obie strony (kawałkami, bo przekaźnik ma limit wielkości wiadomości) ---------- */

/** Bajty pliku w jednej wiadomości, tyle samo co MAX_KAWALEK w telefon.py. */
export const KAWALEK = 96 * 1024;

/** Kolejne początki kawałków pliku o tym rozmiarze (pusty plik: jeden pusty kawałek, komputer wyjaśni, że pusty). */
export const kawalki = (rozmiar: number): number[] =>
  rozmiar <= 0 ? [0] : Array.from({ length: Math.ceil(rozmiar / KAWALEK) }, (_, i) => i * KAWALEK);

/** Procent przesłanych bajtów do paska w wątku (100 dopiero, gdy wszystko doszło). */
export const procent = (gotowe: number, rozmiar: number) => (rozmiar <= 0 ? 100 : Math.min(gotowe >= rozmiar ? 100 : 99, Math.floor((gotowe / rozmiar) * 100)));

/* ---------- ekrany aplikacji (odpowiedzi serwera Kamila z komputera, zob. telefon_api.py) ---------- */

/** Największa treść żądania w jednej wiadomości (przekaźnik przyjmuje 256 KB, a szyfrogram w base64 rośnie o jedną trzecią). */
export const MAKS_CIALO = 180_000;

/** Skrócony wpis historii ma co najmniej tyle znaków: komputer dalej widzi po długości, że to wklejona treść, a nie słowa
 *  osoby (`przytoczone.MAX_WLASNE`), i bierze za nie tylko pierwszy akapit. */
const MIN_SKROCONY = 9000;
const bajty = (x: unknown) => new TextEncoder().encode(JSON.stringify(x)).length;

/** Najnowsze wiadomości rozmowy, które zmieszczą się w tylu bajtach. Bardzo długa traci środek, a starsze od niej odpadają,
 *  bo przekaźnik odrzuca za dużą wiadomość w całości i zlecenie nigdy by nie doszło. */
export function historiaWLimicie<W extends { tekst: string }>(historia: W[], limit: number): W[] {
  const zostaja: W[] = [];
  let wolne = limit;
  for (const w of [...historia].reverse()) {
    const ile = bajty(w) + 1; // z przecinkiem
    if (ile <= wolne) {
      zostaja.push(w);
      wolne -= ile;
      continue;
    }
    const znakow = Math.floor((w.tekst.length * (wolne - 300)) / ile);
    if (znakow >= MIN_SKROCONY) {
      const koniec = Math.floor(znakow / 3);
      const skrocony = `${w.tekst.slice(0, znakow - koniec)}\n[…]\n${w.tekst.slice(-koniec)}`;
      const nowy = { ...w, tekst: skrocony };
      if (bajty(nowy) < wolne) zostaja.push(nowy);
    }
    break;
  }
  return zostaja.reverse();
}

/** Zlecenie dla komputera, które przejdzie przez przekaźnik: najpierw odpada kopia rozmowy (wróci przy uzgadnianiu), potem
 *  najstarsza historia. Treść zlecenia zostaje cała. */
export function zlecenieWLimicie<Z extends { historia: { tekst: string }[]; watek?: unknown }>(z: Z, limit = MAKS_CIALO): Z {
  if (bajty(z) <= limit) return z;
  const bezKopii = bajty({ ...z, historia: [] }) > limit / 2 ? { ...z, watek: undefined } : z;
  return { ...bezKopii, historia: historiaWLimicie(z.historia, limit - bajty({ ...bezKopii, historia: [] })) };
}

/** Składa odpowiedź serwera: mała przychodzi cała w `tresc`, duża kawałkami, o które prosi `dalej`.
 *  null: kawałki do siebie nie pasują albo to nie jest odpowiedź serwera. */
export async function odpowiedzSerwera(
  o: Record<string, unknown>,
  dalej: (od: number) => Promise<Record<string, unknown>>,
): Promise<OdpowiedzSerwera | null> {
  if (typeof o.status !== 'number') return null;
  const krok = typeof o.krok === 'string' ? o.krok : null;
  if (typeof o.tresc === 'string') return { status: o.status, tekst: o.tresc, krok };
  const rozmiar = o.rozmiar;
  if (typeof rozmiar !== 'number' || !(rozmiar > 0)) return null;
  const calosc = new Uint8Array(rozmiar);
  for (let od = 0, c = o; ; c = await dalej(od)) {
    const kawalek = zB64(String(c.kawalek ?? ''));
    if (c.od !== od || c.rozmiar !== rozmiar || !kawalek.length || od + kawalek.length > rozmiar) return null;
    calosc.set(kawalek, od);
    od += kawalek.length;
    if (od === rozmiar) return { status: o.status, tekst: new TextDecoder().decode(calosc), krok };
  }
}

const TYPY: Record<string, string> = {
  pdf: 'application/pdf',
  csv: 'text/csv',
  txt: 'text/plain',
  md: 'text/markdown',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  xlsm: 'application/vnd.ms-excel.sheet.macroEnabled.12',
  pptx: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  zip: 'application/zip',
  json: 'application/json',
  html: 'text/html',
};

/** Rodzaj pliku po rozszerzeniu, żeby telefon otworzył go właściwą aplikacją (nieznany: zwykłe bajty). */
export const typPliku = (nazwa: string) => TYPY[nazwa.split('.').pop()?.toLowerCase() ?? ''] ?? 'application/octet-stream';
