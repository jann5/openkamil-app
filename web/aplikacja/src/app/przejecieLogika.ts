/* Logika kafelka „Przejmij przeglądarkę” bez Reacta (testy w testy/przejmij.test.ts). */
import { T } from '../i18n/index.ts';

/** Napis pod tytułem kafelka, gdy prośba już się skończyła. */
export const STAN_KAFELKA: Record<string, string> = T.przejmij.stany;

export const czyKoniec = (stan: string) => stan !== 'czeka';

/** Wiadomość ze strony podglądu w okienku: stan końca („zrobione”, „anulowane”), null przy innym końcu, undefined: obca. */
export function odpowiedzPodgladu(dane: unknown): string | null | undefined {
  if (!dane || typeof dane !== 'object' || !('podgladKamila' in dane)) return undefined;
  const s = (dane as { podgladKamila: unknown }).podgladKamila;
  if (s === 'zrobione' || s === 'anulowane') return s;
  return s === 'koniec' ? null : undefined;
}

/** Wiadomość człowieka w wątku po „Gotowe” (Kamil dostaje osobne polecenie wznowienia). */
export const WIADOMOSC_PO_GOTOWE = T.przejmij.poGotowe;
