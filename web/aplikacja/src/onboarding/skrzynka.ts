/*
 * Skrzynka na jednorazowy kod: tędy instalator własnego serwera mówi temu oknu, co się dzieje.
 *
 * Kod powstaje tutaj i zostaje tutaj. Do przekaźnika idzie tylko numer skrzynki wyliczony z kodu, a wpisy są
 * zaszyfrowane kodem, więc przekaźnik nie widzi ani kodu, ani adresu parowania. Format jest wspólny z instalatorem
 * (skrzynka.wektor.json); całe okno rozmawia ze skrzynką tylko przez ten plik.
 */
import { b64, zB64 } from './telefonProtokol.ts';

const ADRES = 'https://openkamil.com/przekaznik/skrzynka/';
const NONCE = 16;
const TRESC = 1024;
const ZNACZNIK = 32;
const LIMIT_MS = 10_000;

const bajty = (t: string) => new TextEncoder().encode(t);

export const POWODY = [
  'zly_system',
  'zla_architektura',
  'brak_programu',
  'brak_dockera',
  'docker_nie_dziala',
  'brak_miejsca',
  'malo_pamieci',
  'brak_sieci',
  'zly_podpis',
  'zajete',
  'brak_klucza',
  'nie_wstal',
  'bez_polaczenia',
  'przerwano',
  'inny',
] as const;
export type Powod = (typeof POWODY)[number];
export const KROKI = ['sprawdzam', 'docker', 'pobieram', 'wgrywam'] as const;
export type Krok = (typeof KROKI)[number];

/** Jeden wpis instalatora, już odszyfrowany i sprawdzony. */
export type Wpis = { nr: number; kiedy: number } & (
  | { stan: 'instaluje'; krok: Krok; procent: number | null }
  | { stan: 'uruchamia' }
  | { stan: 'polaczony'; nazwa: string; adres: string; wazneDo: number; wersja: string }
  | { stan: 'blad'; powod: Powod }
);

/** Co skrzynka mówi o sobie. Czas podaje jej zegar, nie nasz. */
export type Skrzynka = { teraz: number; kodDo: number; zajeta: boolean; nr: number; dane: string | null };

export class BladSkrzynki extends Error {
  /** 0 = brak odpowiedzi (internet). */
  kod: number;
  /** Po ilu sekundach wolno spróbować znowu. */
  zaIle: number;
  constructor(kod: number, zaIle = 0) {
    super(`skrzynka ${kod}`);
    this.kod = kod;
    this.zaIle = zaIle;
  }
}

/* ---------- kod ---------- */

export const nowyKod = (): string => b64(crypto.getRandomValues(new Uint8Array(32)));
export const poprawnyKod = (kod: unknown): kod is string => typeof kod === 'string' && /^[A-Za-z0-9_-]{43}$/.test(kod);

async function wylicz(kod: string, sol: Uint8Array<ArrayBuffer>, cel: string, ile: number): Promise<Uint8Array<ArrayBuffer>> {
  const k = await crypto.subtle.importKey('raw', zB64(kod), 'HKDF', false, ['deriveBits']);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt: sol, info: bajty(cel) }, k, ile * 8));
}

/** Numer skrzynki: tylko on wychodzi z tego okna. */
export async function idSkrzynki(kod: string): Promise<string> {
  const u8 = await wylicz(kod, new Uint8Array(0), 'openkamil/skrzynka/id/1', 32);
  return [...u8].map((b) => b.toString(16).padStart(2, '0')).join('');
}

/* ---------- wpis ---------- */

const liczba = (w: unknown): number => (typeof w === 'number' && Number.isFinite(w) ? w : 0);
const tekst = (w: unknown, ile: number): string => (typeof w === 'string' ? w.slice(0, ile) : '');

/** Treść wpisu w znanym kształcie. Czego nie znamy, tego nie pokazujemy (null), a nieznany powód to „inny”. */
export function czytajWpis(d: unknown): Wpis | null {
  if (typeof d !== 'object' || d === null) return null;
  const w = d as Record<string, unknown>;
  if (w.v !== 1) return null;
  const nr = liczba(w.nr);
  if (nr < 1) return null;
  const wspolne = { nr, kiedy: liczba(w.kiedy) };
  if (w.stan === 'instaluje') {
    const krok = KROKI.find((k) => k === w.krok);
    if (!krok) return null;
    const p = krok === 'pobieram' && typeof w.procent === 'number' ? Math.min(100, Math.max(0, Math.floor(w.procent))) : null;
    return { ...wspolne, stan: 'instaluje', krok, procent: p };
  }
  if (w.stan === 'uruchamia') return { ...wspolne, stan: 'uruchamia' };
  if (w.stan === 'polaczony') return { ...wspolne, stan: 'polaczony', nazwa: tekst(w.nazwa, 40), adres: tekst(w.adres, 400), wazneDo: liczba(w.wazne_do), wersja: tekst(w.wersja, 40) };
  if (w.stan === 'blad') return { ...wspolne, stan: 'blad', powod: POWODY.find((p) => p === w.powod) ?? 'inny' };
  return null;
}

/** Odszyfrowany wpis albo null. Najpierw znacznik, potem treść: wpisu z cudzym albo zepsutym znacznikiem nie czytamy. */
export async function odczytaj(kod: string, dane: string): Promise<Wpis | null> {
  try {
    const u8 = zB64(dane);
    if (u8.length !== NONCE + TRESC + ZNACZNIK) return null;
    const nonce = u8.slice(0, NONCE);
    const szyfr = u8.slice(NONCE, NONCE + TRESC);
    const k = await wylicz(kod, nonce, 'openkamil/skrzynka/tresc/1', TRESC + ZNACZNIK);
    const klucz = await crypto.subtle.importKey('raw', k.slice(TRESC), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
    if (!(await crypto.subtle.verify('HMAC', klucz, u8.slice(NONCE + TRESC), u8.slice(0, NONCE + TRESC)))) return null;
    return czytajWpis(JSON.parse(new TextDecoder().decode(szyfr.map((b, i) => b ^ k[i]))));
  } catch {
    return null;
  }
}

/* ---------- przekaźnik ---------- */

async function pytaj(sciezka: string, metoda: 'GET' | 'POST'): Promise<Record<string, unknown>> {
  let r: Response;
  try {
    // Bez własnych nagłówków i ciasteczek: przeglądarka nie wysyła wtedy pytania wstępnego, a my nic o sobie.
    r = await fetch(ADRES + sciezka, { method: metoda, cache: 'no-store', credentials: 'omit', referrerPolicy: 'no-referrer', signal: AbortSignal.timeout(LIMIT_MS) });
  } catch {
    throw new BladSkrzynki(0);
  }
  if (!r.ok) throw new BladSkrzynki(r.status, Number(r.headers.get('Retry-After')) || 0);
  if (r.status === 204) return {};
  const d: unknown = await r.json().catch(() => null);
  // Zamiast skrzynki odpowiedziała zwykła strona: tej drogi tu jeszcze nie ma.
  if (typeof d !== 'object' || d === null) throw new BladSkrzynki(-1);
  return d as Record<string, unknown>;
}

/** Zakłada skrzynkę. Od tej chwili kod jest ważny. */
export async function otworzSkrzynke(id: string): Promise<{ teraz: number; kodDo: number }> {
  const d = await pytaj(id, 'POST');
  const [teraz, kodDo] = [liczba(d.teraz), liczba(d.kod_do)];
  if (!teraz || !kodDo) throw new BladSkrzynki(-1);
  return { teraz, kodDo };
}

export async function zajrzyj(id: string): Promise<Skrzynka> {
  const d = await pytaj(id, 'GET');
  if (!liczba(d.teraz)) throw new BladSkrzynki(-1);
  return { teraz: liczba(d.teraz), kodDo: liczba(d.kod_do), zajeta: d.zajeta === true, nr: liczba(d.nr), dane: typeof d.dane === 'string' ? d.dane : null };
}

/** Skrzynka już niepotrzebna. Nieudane sprzątanie niczego nie psuje: skrzynka i tak znika sama. */
export const zamknijSkrzynke = (id: string): Promise<void> =>
  pytaj(`${id}/koniec`, 'POST').then(
    () => undefined,
    () => undefined,
  );
