/*
 * Przycisk „Połącz z tym komputerem” od Kamila w Teams: strona centrali otwiera aplikację z jednorazowym linkiem
 * (desktop/teams-link.js), a okno pyta, z kim połączyć (PytanieTeams.tsx). Człowiek może być w połowie startu albo zamknąć
 * okno, więc link czeka na niego tak długo, jak jest ważny w centrali. Sam link niczego nie łączy.
 */
import type { StanTeams } from './apiAi.ts';
import { mostAplikacji } from './gdzie.ts';

const KLUCZ = 'ok-teams-link';
/** Centrala przyjmuje link przez 2 godziny od wysłania przycisku (WAZNOSC_LINKU_S w deploy/przekaznik/teams_polacz.js). */
export const WAZNY_MS = 2 * 60 * 60 * 1000;
const LINK = /^[0-9a-f]{64}$/;

type Most = { teamsLink?: { odbierz: () => Promise<unknown>; na: (f: () => void) => () => void } };
const most = () => mostAplikacji<Most>()?.teamsLink;

/** Link, który czeka na odpowiedź człowieka, albo null. */
export function czytajLink(teraz = Date.now()): string | null {
  try {
    const { z, od } = JSON.parse(localStorage.getItem(KLUCZ) || '{}') as { z?: unknown; od?: unknown };
    if (typeof z === 'string' && LINK.test(z) && typeof od === 'number' && teraz - od >= 0 && teraz - od < WAZNY_MS) return z;
  } catch {
    /* zepsuty zapis: jakby go nie było */
  }
  return null;
}

export function zapomnijLink() {
  try {
    localStorage.removeItem(KLUCZ);
  } catch {
    /* nic */
  }
}

/** Jak skończyło się łączenie z tego okna. null: jeszcze trwa. Samo `polaczony` mogłoby dotyczyć starego połączenia. */
export function wynikLaczenia(st: Pick<StanTeams, 'polaczony' | 'laczenie'>): 'polaczono' | 'zostaje' | 'wygaslo' | null {
  if (st.laczenie === 'trwa') return null;
  if (st.laczenie === 'gotowe' && st.polaczony) return 'polaczono';
  return st.laczenie === 'odmowa' ? 'zostaje' : 'wygaslo';
}

/** Link, z którym strona otworzyła aplikację, albo ten, który już czeka. */
export async function odbierzLink(teraz = Date.now()): Promise<string | null> {
  const z = await most()?.odbierz().catch(() => null);
  if (typeof z !== 'string' || !LINK.test(z)) return czytajLink(teraz);
  try {
    // Drugie kliknięcie tego samego przycisku nie przedłuża ważności.
    if (czytajLink(teraz) !== z) localStorage.setItem(KLUCZ, JSON.stringify({ z, od: teraz }));
  } catch {
    /* bez pamięci okna pytanie i tak się pokaże, tylko nie przetrwa zamknięcia */
  }
  return z;
}

/** Strona otworzyła działającą już aplikację z linkiem. Zwraca funkcję, która wyłącza nasłuch. */
export const naLink = (f: () => void): (() => void) => most()?.na(f) ?? (() => {});

/** Co człowiek zrobił w pytaniu (ustawienia Teams od razu to pokazują) albo prośba, żeby pokazać je jeszcze raz. */
export type ZdarzenieTeams = 'polaczono' | 'nie' | 'pokaz';
const ZDARZENIE = 'ok-teams-link';
export const oglosTeams = (co: ZdarzenieTeams) => window.dispatchEvent(new CustomEvent<ZdarzenieTeams>(ZDARZENIE, { detail: co }));
export function naTeams(f: (co: ZdarzenieTeams) => void): () => void {
  const g = (e: Event) => f((e as CustomEvent<ZdarzenieTeams>).detail);
  window.addEventListener(ZDARZENIE, g);
  return () => window.removeEventListener(ZDARZENIE, g);
}
