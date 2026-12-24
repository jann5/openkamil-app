/*
 * Wpis „Co nowego” (desktop/nowosci.json) i jego opis w języku okna. Osobno od OknaKamila.tsx, żeby dało się go
 * sprawdzić testem (testy/nowosciWpis.test.ts).
 */
import type { Jezyk } from '../i18n';

export const CZESCI_WPISU = ['nowe', 'ulepszone', 'naprawione'] as const;
export type OpisWpisu = Partial<Record<(typeof CZESCI_WPISU)[number], string[]>>;
/** `en`: ten sam opis po angielsku. Starsze wpisy go nie mają. */
export type Wpis = OpisWpisu & { id: string; data?: string; en?: OpisWpisu };

const poprawny = (o: unknown): o is OpisWpisu => {
  if (!o || typeof o !== 'object') return false;
  const c = CZESCI_WPISU.map((k) => (o as Record<string, unknown>)[k]);
  return c.every((l) => l === undefined || (Array.isArray(l) && l.every((t) => typeof t === 'string'))) && c.some((l) => (l as string[] | undefined)?.length);
};

/** W angielskim oknie opis z `en`, a gdy go nie ma albo jest zły, polski: wpis nigdy nie znika. */
export const opisWpisu = (w: Wpis, jezyk: Jezyk): OpisWpisu => (jezyk === 'en' && poprawny(w.en) ? w.en : w);
