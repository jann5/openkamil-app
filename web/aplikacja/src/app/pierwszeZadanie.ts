/*
 * Zadanie wybrane na ostatnim ekranie konfiguracji. Aplikacja startuje dopiero potem (na serwerze po pełnym wczytaniu
 * strony), więc wybór czeka w pamięci karty i Kamil dostaje go raz. Testy: testy/zadaniaStart.test.ts.
 */
import { zadaniaNaStart, type IdZadania, type ZadanieStartu } from './zadaniaStart.ts';

const KLUCZ = 'ok-pierwsze-zadanie';
type Schowek = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

/** Trzy zadania na koniec konfiguracji. Aplikacji (Linear, HubSpot…) nikt wtedy jeszcze nie podłączył. */
export const pierwszeZadania = (poczta: boolean): ZadanieStartu[] => zadaniaNaStart(poczta, []).slice(0, 3);

export function zapiszPierwsze(id: IdZadania, s: Schowek = sessionStorage) {
  try {
    s.setItem(KLUCZ, id);
  } catch {
    /* bez pamięci karty aplikacja po prostu się otworzy, a te same zadania są na jej ekranie głównym */
  }
}

/** Oddaje wybór i od razu go zapomina: odświeżenie strony nie zleca drugi raz. */
export function wezPierwsze(s: Schowek = sessionStorage): ZadanieStartu | null {
  try {
    const id = s.getItem(KLUCZ);
    if (id) s.removeItem(KLUCZ);
    return [...pierwszeZadania(true), ...pierwszeZadania(false)].find((z) => z.id === id) ?? null;
  } catch {
    return null;
  }
}
