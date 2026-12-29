/*
 * „Przygotuj mnie przed każdym spotkaniem”: ile wcześniej Kamil rusza (serwer: src/openkamil/spotkania_okno.py),
 * i czy gotowe zadanie z ekranu „Zaplanowane” jest już włączone, wstrzymane, czy trzeba je dopiero założyć.
 */
import { T } from '../i18n/index.ts';

const ILE_WCZESNIEJ = [10, 15, 30, 60, 120];
export const DOMYSLNIE_WCZESNIEJ = 30;

export const ileWczesniej = (min: number): string =>
  min % 60 === 0 ? T.zaplanowane.spotkania.godzin(min / 60) : T.zaplanowane.spotkania.minut(min);

/** Wybór dla człowieka; czas ustawiony w rozmowie (np. 45 minut) też jest na liście, zamiast zniknąć. */
export const opcjeWczesniej = (teraz?: number | null): { id: string; nazwa: string }[] =>
  [...new Set([...ILE_WCZESNIEJ, ...(teraz ? [teraz] : [])])].sort((a, b) => a - b).map((m) => ({ id: String(m), nazwa: ileWczesniej(m) }));

/** Pora dla serwera: rozumie ją tylko po polsku (rutyny/przed_spotkaniem.py). */
export const wczesniejDlaSerwera = (min: string): string => `${min} minut przed`; // i18n-pomin: słowa dla serwera

type Zadanie = { id: string; on: boolean };

/** Które z istniejących zadań odpowiada gotowemu. Działające ma pierwszeństwo przed wstrzymanym. */
export function gotoweJuzJest<Z extends Zadanie>(zadania: Z[], pasuje: (z: Z) => boolean): Z | undefined {
  const te = zadania.filter(pasuje);
  return te.find((z) => z.on) ?? te[0];
}
