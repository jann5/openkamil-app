/*
 * System tego okna: jedno miejsce, z którego biorą go skróty, napisy (i18n/naWindows.ts), menu plików i ekran pobrania.
 * Gdy systemu nie da się rozpoznać, zostają zdania jak na Macu.
 */
type Przegladarka = { userAgent?: string; platform?: string };

export const jestWindows = (n?: Przegladarka): boolean => /Windows/i.test(n?.userAgent ?? '');
export const jestMac = (n?: Przegladarka): boolean => /Mac/.test(n?.userAgent ?? '');
/** Klawisz ⌘ mają Mac, iPad i iPhone z klawiaturą. */
export const maKlawiszCmd = (n?: Przegladarka): boolean => /Mac|iPhone|iPad/.test(n?.platform || n?.userAgent || '');

const tu = typeof navigator !== 'undefined' ? navigator : undefined;
export const NA_WINDOWS = jestWindows(tu);
export const NA_MACU = jestMac(tu);
