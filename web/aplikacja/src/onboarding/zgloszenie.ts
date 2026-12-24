/*
 * Lista oczekujących na Serwer w UE: zapis adresu e-mail w centrali (/zgloszenia).
 * Zapisy włącza jeden przełącznik w centrali (dopiero z polityką prywatności), więc aplikacji nie trzeba przebudowywać.
 * Czysta logika bez Reacta, żeby dało się ją sprawdzić testem (testy/zgloszenie.test.ts).
 */
import { T } from '../i18n/index.ts';
import { wJezykuOkna } from './bledyApi.ts';

/** Stan zapisów z GET /zgloszenia. Wyłączone albo brak sieci: „Zapisy ruszą wkrótce”. */
export type StanZgloszen = { wlaczone: boolean; polityka: string | null; turnstile: string | null };

export const ZAPISY_WYLACZONE: StanZgloszen = { wlaczone: false, polityka: null, turnstile: null };

/** Strona w internecie pyta swoją centralę (ten sam adres), aplikacja na komputerze pyta openkamil.com. */
export function adresZgloszen(wAplikacji: boolean, origin: string): string {
  const lokalnie = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/.test(origin);
  return wAplikacji || lokalnie ? 'https://openkamil.com/zgloszenia' : `${origin}/zgloszenia`;
}

/** Odpowiedź GET sprawdzona pole po polu: cokolwiek dziwnego znaczy „zapisy wyłączone”. */
export function czytajStan(d: unknown): StanZgloszen {
  if (!d || typeof d !== 'object') return ZAPISY_WYLACZONE;
  const o = d as Record<string, unknown>;
  const polityka = typeof o.polityka === 'string' && /^https:\/\//.test(o.polityka) ? o.polityka : null;
  const turnstile = typeof o.turnstile === 'string' && o.turnstile.trim() ? o.turnstile.trim() : null;
  // Bez polityki prywatności nie zbieramy adresów, nawet gdyby przełącznik był włączony.
  return { wlaczone: o.wlaczone === true && polityka !== null, polityka, turnstile };
}

/** Prosta kontrola przed wysłaniem; dokładną robi centrala. */
export function poprawnyEmail(email: string): boolean {
  const e = email.trim();
  return e.length > 3 && e.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(e);
}

export type Zgloszenie = { email: string; zgoda: true; zrodlo: 'serwer-ue'; jezyk: 'pl'; www: string; turnstile?: string };

export function trescZgloszenia(email: string, pulapka: string, turnstile?: string | null): Zgloszenie {
  return { email: email.trim(), zgoda: true, zrodlo: 'serwer-ue', jezyk: 'pl', www: pulapka, ...(turnstile ? { turnstile } : {}) };
}

/** Komunikat dla człowieka po odpowiedzi centrali: najpierw jej własne „detail”, inaczej prosty tekst wg kodu. */
export function komunikatZapisu(status: number, detail?: unknown): { ok: boolean; tekst: string } {
  const z = T.kreator.zapis;
  if (status === 201 || status === 200) return { ok: true, tekst: z.zapisane };
  // Centrala odpowiada po polsku: w wersji angielskiej jej „detail” zastępuje tekst wg kodu.
  const d = wJezykuOkna(typeof detail === 'string' && detail.trim() ? detail.trim().slice(0, 300) : '');
  if (d) return { ok: false, tekst: d };
  const zwykle: Record<number, string> = { 400: z.sprawdzAdres, 403: z.automat, 413: z.zaDlugi, 429: z.zaDuzoProb, 503: z.wkrotce };
  return { ok: false, tekst: zwykle[status] ?? z.nieUdalo };
}
