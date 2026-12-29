/*
 * Dostęp Kamila do tego Maca (zgody macOS). Czysta logika bez Reacta; okienka, Ustawienia i ikonę do przeciągnięcia
 * robi aplikacja na komputer (desktop/zgody-maca.js), a strona tylko pokazuje stan i mówi, co załatwić.
 */
import { mostAplikacji } from './gdzie.ts';
export type ZgodaMaca = 'sterowanie' | 'ekran' | 'pliki' | 'kalendarz' | 'kontakty' | 'mikrofon';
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

/** Pierwsze uruchomienie prosi tylko o to, bez czego Kamil nie obsłuży programów. O resztę macOS pyta przy pierwszym użyciu. */
export const NA_START = ['sterowanie', 'ekran'] as const satisfies readonly ZgodaMaca[];
export const naStart = (d: StanDostepu): StanDostepu => ({ ...d, wiersze: d.wiersze.filter((w) => (NA_START as readonly ZgodaMaca[]).includes(w.id)) });

export const wszystkoJest = (d: StanDostepu) => d.wiersze.every((w) => w.stan === 'jest');
/** Czy jeden przycisk ma jeszcze co załatwić (bez zgód, na które człowiek już się nie zgodził). */
export const jestCoZalatwic = (d: StanDostepu) => !d.przenies && d.wiersze.some((w) => w.stan === 'pytaj');

/** macOS po włączeniu widoku ekranu potrafi zamknąć i otworzyć aplikację: wtedy wracamy do tego samego kroku. */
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
