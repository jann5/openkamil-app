/*
 * Jedno miejsce, które mówi, w jakim stanie jest praca Kamila: zlecenie (nagłówek, spis, czytnik ekranu) i ostatnie
 * uruchomienie stałego zadania (lista, szczegóły). Ekrany nie zgadują same, więc praca zatrzymana przez człowieka
 * nigdzie nie wygląda na gotową, a trwająca nie pokazuje wyniku z poprzedniego razu.
 */
import type { RutynaApi } from '../onboarding/apiAi';
import type { Status } from './dane';

export type StanZlecenia = Status | 'zatrzymane';
type Wiadomosc = { kto: string; przebieg?: { zatrzymane?: boolean }; szkice?: unknown[]; prosby?: unknown[]; formularze?: unknown[] };

/** Zatrzymane: ostatnia odpowiedź to praca przerwana przyciskiem i nie czeka pod nią żadna karta (zdecydowana już nie czeka). */
export function stanZlecenia(z: { status: Status; msgs: readonly object[] }): StanZlecenia {
  if (z.status === 'w-toku') return z.status;
  const ost = z.msgs.at(-1) as Wiadomosc | undefined;
  const zatrzymane = ost?.kto === 'kamil' && ost.przebieg?.zatrzymane;
  const karty = ost?.szkice?.length || ost?.prosby?.length || ost?.formularze?.length;
  return zatrzymane && (z.status === 'gotowe' || !karty) ? 'zatrzymane' : z.status;
}

/** „Wznów” pod pracą zatrzymaną przyciskiem: tylko pod ostatnią odpowiedzią i gdy nic nie czeka w kolejce. */
export function mozeWznowic(z: { status: Status; kolejka?: unknown[]; msgs: readonly { id: number }[] }, id: number): boolean {
  return !z.kolejka?.length && z.msgs.at(-1)?.id === id && stanZlecenia(z) === 'zatrzymane';
}

export type StanUruchomienia = 'w-toku' | NonNullable<RutynaApi['wynik']>;

/** Ostatnie uruchomienie stałego zadania. Serwer oddaje pusty wynik, dopóki ono trwa. null: jeszcze nie ruszyło. */
export const stanUruchomienia = (z: Pick<RutynaApi, 'ostatnio' | 'wynik'>): StanUruchomienia | null => (z.ostatnio ? (z.wynik ?? 'w-toku') : null);
