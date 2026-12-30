/*
 * Zmiana języka wczytuje okno od nowa. Otwarte logowanie i wpisany mail przechodzą na drugą stronę, raz: następne
 * odświeżenie zaczyna już zwyczajnie.
 */
export type Zostawione = { mail: string; /** Logowanie było otwarte nad aplikacją. */ nad: boolean };
type Schowek = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
const KLUCZ = 'ok-logowanie-jezyk';

export function zostawNaPotem(z: Zostawione, s: Schowek = sessionStorage): void {
  try {
    s.setItem(KLUCZ, JSON.stringify(z));
  } catch {
    /* bez pamięci okna język i tak się zmieni, tylko logowanie trzeba otworzyć jeszcze raz */
  }
}

export function wezZostawione(s?: Schowek): Zostawione | null {
  try {
    s ??= sessionStorage;
    const z = JSON.parse(s.getItem(KLUCZ) ?? 'null') as Partial<Zostawione> | null;
    s.removeItem(KLUCZ);
    return z ? { mail: String(z.mail ?? ''), nad: z.nad === true } : null;
  } catch {
    return null;
  }
}

export const zostawione = wezZostawione();
