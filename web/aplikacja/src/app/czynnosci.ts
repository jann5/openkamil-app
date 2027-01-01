/*
 * Co Kamil robi w tej chwili, wzięte z narzędzia, którego używa (serwer: src/openkamil/czynnosci.py). Widać to także
 * wtedy, gdy Kamil sam nic nie napisze. Czysta logika, sprawdzana testem (testy/czynnosci.test.ts).
 */
import { slownik } from '../i18n/index.ts';

export type Czynnosc = { pl: string; en: string; szczegol?: string; czesci?: [number, number] };

/** Czynność z odpowiedzi komputera. null: brak albo obcy kształt (np. starsza wersja po drugiej stronie). */
export function czynnosc(x: unknown): Czynnosc | null {
  const c = x as Partial<Czynnosc> | null | undefined;
  if (!c || typeof c.pl !== 'string' || typeof c.en !== 'string' || !c.pl || !c.en) return null;
  const ile = c.czesci as unknown;
  const czesci = Array.isArray(ile) && ile.length === 2 && ile.every((n) => typeof n === 'number') ? { czesci: [ile[0], ile[1]] as [number, number] } : {};
  return { pl: c.pl, en: c.en, szczegol: typeof c.szczegol === 'string' ? c.szczegol : '', ...czesci };
}

export function tekstCzynnosci(c: Czynnosc, jezyk: 'pl' | 'en'): string {
  const t = jezyk === 'en' ? c.en : c.pl;
  // Zlecenie idzie w częściach: ile już jest (serwer: pomocnicy_stan.py).
  const ile = c.czesci ? ` (${slownik(jezyk).wspolne.czesciGotowe(...c.czesci)})` : '';
  return c.szczegol ? `${t}${ile}: ${c.szczegol}` : `${t}${ile}`;
}

/**
 * Co stoi w miejscu „Kamil pracuje…”. Zdanie Kamila zostaje na górze, a bieżąca czynność pod nim drobniej. Gdy Kamil nic
 * nie napisał (stoi tam tylko ogólne „Czytam zlecenie”), czynność zajmuje jego miejsce. Linia planu („📋 ”) sama mówi,
 * co trwa, więc pod nią nie ma drugiego opisu.
 */
export function liniePracy(tekst: string, teraz: string, ogolne: readonly string[]): { glowna: string; drobna: string } {
  if (!teraz || tekst.startsWith('📋 ')) return { glowna: tekst || ogolne[0], drobna: '' };
  if (!tekst || ogolne.includes(tekst)) return { glowna: teraz, drobna: '' };
  return { glowna: tekst, drobna: teraz === tekst ? '' : teraz };
}

/** Lista pod „Jak pracował Kamil”: jego własne zdania, a bez nich to, co robił, w kolejności i bez powtórek. */
export function krokiPracy(p: { kroki: string[]; czynnosci?: Czynnosc[] | null }, jezyk: 'pl' | 'en'): string[] {
  if (p.kroki.length) return p.kroki;
  return [...new Set((p.czynnosci ?? []).map((c) => tekstCzynnosci({ ...c, czesci: undefined }, jezyk)))];
}
