/*
 * Dostęp Kamila do tego Maca (zgody macOS). Czysta logika bez Reacta; okienka, Ustawienia i ikonę do przeciągnięcia
 * robi aplikacja na komputer (desktop/zgody-maca.js), a strona tylko pokazuje stan i mówi, co załatwić.
 */
import { mostAplikacji } from './gdzie.ts';
export type ZgodaMaca = 'sterowanie' | 'dysk' | 'ekran' | 'kalendarz' | 'kontakty' | 'mikrofon';
/** `nieznane`: Mac nie odpowiedział, więc nie udajemy ani zgody, ani jej braku. */
export type StanZgody = 'jest' | 'pytaj' | 'zablokowane' | 'nieznane';
export type StanDostepu = {
  wiersze: { id: ZgodaMaca; stan: StanZgody }[];
  /** Aplikacja działa prosto z pobranego obrazu dysku: najpierw folder Aplikacje, inaczej zgody przepadną. */
  przenies: boolean;
  trwa: boolean;
};
export type MostZgod = {
  stan: () => Promise<StanDostepu>;
  zalatw: (lista?: ZgodaMaca[]) => Promise<StanDostepu>;
  /** Włączona zgoda, która nie działa: aplikacja pyta i dodaje ją na listę od nowa. Starsza aplikacja tego nie umie. */
  napraw?: (id: ZgodaMaca) => Promise<StanDostepu>;
  naZmiane: (f: () => void) => () => void;
};

/** Jest tylko w aplikacji OpenKamil na Macu. */
export const mostZgod = (): MostZgod | undefined => mostAplikacji<{ zgodyMaca?: MostZgod }>()?.zgodyMaca;

/** Zgody z listą w Ustawieniach: zgoda bywa tam włączona, a nie działać. O resztę macOS pyta okienkiem „Zezwól”. */
export const NA_LISCIE: readonly ZgodaMaca[] = ['sterowanie', 'dysk', 'ekran'];

/** Czy jeden przycisk ma jeszcze co załatwić (bez zgód, na które człowiek już się nie zgodził). */
export const jestCoZalatwic = (d: StanDostepu) => !d.przenies && d.wiersze.some((w) => w.stan === 'pytaj');
