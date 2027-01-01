/*
 * Gdzie pracuje Kamil, z którym rozmawia to okno. Aplikacja na komputerze może być oknem Kamila z innego komputera
 * (urzadzenia/okno.py): rozmawia z nim wtedy tą samą szyfrowaną drogą co telefon, a tutejszy Kamil nic nie robi.
 * Bez importów, bo czyta to też wybór słownika.
 */

/** Port serwera Kamila w aplikacji na komputer (OpenKamil.app). Ten sam adres podaje ekran konfiguracji i API. */
export const PORT_APLIKACJI = '47615';

export type InnyKomputer = { id: string; nazwa: string };
export const KLUCZ_OKNA = 'ok-okno';

/** Strona jest otwarta w aplikacji OpenKamil na komputerze, a nie w zwykłej przeglądarce. */
export const wOknie = () => {
  if (typeof location === 'undefined') return false;
  return new URLSearchParams(location.search).get('w') === 'aplikacja' || location.port === PORT_APLIKACJI;
};

export function czytajOkno(zapis: Pick<Storage, 'getItem'>): InnyKomputer | null {
  try {
    const d = JSON.parse(zapis.getItem(KLUCZ_OKNA) ?? 'null') as Partial<InnyKomputer> | null;
    return typeof d?.id === 'string' && typeof d.nazwa === 'string' ? { id: d.id, nazwa: d.nazwa } : null;
  } catch {
    return null;
  }
}

/** Komputer, którego oknem jest ta aplikacja, albo null, gdy Kamil pracuje tutaj. Zmiana wczytuje okno od nowa. */
export const innyKomputer: InnyKomputer | null = typeof localStorage !== 'undefined' && wOknie() ? czytajOkno(localStorage) : null;

/** Okno aplikacji z Kamilem pracującym na tym komputerze. */
export const wAplikacji = () => wOknie() && !innyKomputer;

/** To, co aplikacja robi z rzeczami tego komputera dla tutejszego Kamila. Oknu innego komputera nie wolno tego użyć. */
const TUTEJSZE = ['sejf', 'przegladarka', 'wspolne', 'wiedza', 'zgodyMaca', 'rutyny', 'zaproszenie', 'teamsLink', 'calaDobe'];

export function bezTutejszych<M extends object>(most: M | undefined, inny: InnyKomputer | null): M | undefined {
  if (!most || !inny) return most;
  return Object.fromEntries(Object.entries(most).filter(([k]) => !TUTEJSZE.includes(k))) as M;
}

/** Funkcje, które aplikacja OpenKamil (Electron) daje oknu; undefined w zwykłej przeglądarce. */
export const mostAplikacji = <M extends object>(): M | undefined => bezTutejszych((globalThis as unknown as { openkamil?: M }).openkamil, innyKomputer);
