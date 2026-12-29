import { wOknie } from '../onboarding/apiAi';

/** Pobrany plik: telefon otwiera go w nowej karcie, a okno na komputerze nie ma kart i samo pyta, gdzie go zapisać. */
export const NOWA_KARTA = wOknie() ? {} : ({ target: '_blank', rel: 'noopener' } as const);
