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

/** Wiersz pierwszego uruchomienia: jedna lista w Ustawieniach albo wszystkie okienka macOS razem. */
export type WierszStartu = { id: ZgodaMaca | 'okienka'; stan: StanZgody; ids: ZgodaMaca[] };
/** Pierwsze uruchomienie prosi od razu o wszystko, żeby Kamil nie przerywał potem pracy kolejnymi prośbami. */
export function naStart(d: StanDostepu): WierszStartu[] {
  const listy = NA_LISCIE.flatMap((id) => d.wiersze.filter((w) => w.id === id)).map((w) => ({ ...w, ids: [w.id] }));
  const okienka = d.wiersze.filter((w) => !NA_LISCIE.includes(w.id));
  const stan = (['pytaj', 'zablokowane', 'nieznane'] as const).find((s) => okienka.some((w) => w.stan === s)) ?? 'jest';
  const ids = okienka.filter((w) => w.stan === stan).map((w) => w.id);
  return okienka.length ? [...listy, { id: 'okienka', stan, ids }] : listy;
}

export const wszystkoJest = (d: StanDostepu) => d.wiersze.every((w) => w.stan === 'jest');
/** Czy jeden przycisk ma jeszcze co załatwić (bez zgód, na które człowiek już się nie zgodził). */
export const jestCoZalatwic = (d: StanDostepu) => !d.przenies && d.wiersze.some((w) => w.stan === 'pytaj');

/** macOS po włączeniu widoku ekranu albo dysku potrafi zamknąć i otworzyć aplikację: wtedy wracamy do tego samego kroku. */
const KLUCZ = 'ok-dostep-maca';
type Pamiec = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
export function zapamietajKrok(trwa: boolean, pamiec: Pamiec = localStorage) {
  try {
    if (trwa) pamiec.setItem(KLUCZ, 'trwa');
    else pamiec.removeItem(KLUCZ);
  } catch {
    /* zablokowana pamięć: po ponownym otwarciu aplikacja zacznie od zleceń, a dostęp jest w Ustawieniach */
  }
}
export function przerwanyKrok(pamiec: Pamiec = localStorage): boolean {
  try {
    return pamiec.getItem(KLUCZ) === 'trwa';
  } catch {
    return false;
  }
}
