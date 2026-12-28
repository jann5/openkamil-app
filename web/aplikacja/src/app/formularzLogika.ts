/*
 * Formularz Kamila w rozmowie: co wpisać w pole na starcie, co wysłać i co powiedzieć po wypełnieniu. Bez Reacta,
 * sprawdzane testem (testy/formularz.test.ts). Kafelek jest w Formularz.tsx, a druga strona w formularze_api.py.
 */
import type { FormularzApi, PoleFormularza } from '../onboarding/apiAi';

/** Między kilkoma odpowiedziami w jednym polu, tak jak zapisuje je serwer. */
export const KILKA = '; ';
export const czesci = (wartosc: string) => wartosc.split(KILKA).filter(Boolean);

/** Dzień z godziną: serwer pisze „2026-12-31 14:30”, a pole w oknie „2026-12-31T14:30”. */
export const naPole = (rodzaj: string, wartosc: string) => (rodzaj === 'data_godzina' ? wartosc.replace(' ', 'T') : wartosc);

/** Wartości na starcie: to, co Kamil już wie. */
export const naStart = (pola: readonly PoleFormularza[]) => pola.map((p) => naPole(p.rodzaj, p.propozycja));

/** Zaznaczone jeszcze raz odznacza się. Przy jednej odpowiedzi nowa zastępuje poprzednią, przy kilku kolejność jest z listy. */
export function przelacz(p: Pick<PoleFormularza, 'rodzaj' | 'opcje'>, wartosc: string, opcja: string): string {
  if (p.rodzaj !== 'wybor_kilka') return wartosc === opcja ? '' : opcja;
  const teraz = czesci(wartosc);
  return p.opcje.filter((o) => (o === opcja ? !teraz.includes(o) : teraz.includes(o))).join(KILKA);
}

/** Do wysłania: numer pola i wartość, bez pustych. */
export const doWyslania = (wartosci: readonly string[]): Record<string, string> =>
  Object.fromEntries(wartosci.flatMap((w, i) => (w.trim() ? [[String(i), w.trim()]] : [])));

/** Samo hasło: Kamil nie ma tu czego zdecydować, można je tylko podać albo nie. */
export const samoHaslo = (pola: readonly PoleFormularza[]) => pola.every((p) => p.rodzaj === 'tajne');

export type Koniec = 'bezHasla' | 'bezKlucza' | 'wypelnione' | 'zdaniem' | 'kamil' | 'wygaslo';
/** Jak skończył się formularz. null: jeszcze czeka. */
export function koniec(f: Pick<FormularzApi, 'stan' | 'pola' | 'zdaniem'>): Koniec | null {
  if (f.stan === 'czeka') return null;
  if (f.zdaniem) return 'zdaniem';
  if (f.stan === 'wygaslo') return 'wygaslo';
  if (f.pola.some((p) => p.odpowiedz)) return 'wypelnione';
  if (!samoHaslo(f.pola)) return 'kamil';
  return f.pola.some((p) => p.aplikacja) ? 'bezKlucza' : 'bezHasla';
}

type Wiadomosc = { id: number; kto: string; formularze?: string[] };
const teSame = (a: readonly string[], b: readonly string[]) => a.length === b.length && a.every((x, i) => x === b[i]);

/** Formularze, o które Kamil prosi w trakcie pracy: widać je pod „Kamil pracuje…”, zanim skończy. null: bez zmian. */
export function zFormularzami<M extends Wiadomosc>(msgs: M[], ids: readonly string[] = []): M[] | null {
  const i = msgs.map((m) => m.kto).lastIndexOf('pracuje');
  if (i < 0 || teSame(msgs[i].formularze ?? [], ids)) return null;
  return msgs.map((m, j) => (j === i ? { ...m, formularze: ids.length ? [...ids] : undefined } : m));
}
