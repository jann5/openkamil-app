/*
 * „Napraw”: gdzie w oknie łączy się to, co się rozłączyło. Cel przychodzi z serwera (openkamil/naprawy.py), np.
 * „ai:claude/default”, „slack”, „poczta:ab12”, „aplikacja:github”, i jest ten sam w oknie i w komunikatorach.
 * Czysta logika, sprawdzana testem (testy/naprawy.test.ts).
 */
export type KomunikatorNaprawy = 'slack' | 'teams' | 'telegram' | 'discord';
export type MiejsceNaprawy =
  | { gdzie: 'ai'; konto: string | null }
  | { gdzie: 'komunikator'; id: KomunikatorNaprawy }
  | { gdzie: 'ustawienia'; strona: 'poczta' | 'aplikacje' | 'wiedza' };

const KOMUNIKATORY: readonly string[] = ['slack', 'teams', 'telegram', 'discord'];
const WIEDZA: readonly string[] = ['notion', 'confluence', 'obsidian', 'baza'];

/** „poczta:ab:1” → [„poczta”, „ab:1”]. */
export function rozbijCel(cel: string): [rodzaj: string, id: string] {
  const i = cel.indexOf(':');
  return i < 0 ? [cel, ''] : [cel.slice(0, i), cel.slice(i + 1)];
}

/** null: nie ma takiego miejsca w oknie (np. przycisk z nowszej wersji). */
export function miejsceNaprawy(cel: string): MiejsceNaprawy | null {
  const [rodzaj, id] = rozbijCel(cel);
  if (rodzaj === 'ai') return { gdzie: 'ai', konto: id || null };
  if (KOMUNIKATORY.includes(rodzaj)) return { gdzie: 'komunikator', id: rodzaj as KomunikatorNaprawy };
  if (rodzaj === 'poczta') return { gdzie: 'ustawienia', strona: 'poczta' };
  if (rodzaj === 'aplikacja') return { gdzie: 'ustawienia', strona: 'aplikacje' };
  if (WIEDZA.includes(rodzaj)) return { gdzie: 'ustawienia', strona: 'wiedza' };
  return null;
}

/* Naprawa, którą ma zacząć strona, na którą właśnie przechodzimy: loguje się od razu, bez szukania przycisku. */
let czeka: string | null = null;
const sluchacze = new Set<() => void>();

export function zacznijNaprawe(cel: string | null): void {
  czeka = cel;
  for (const f of sluchacze) f();
}
export const czekajacaNaprawa = (): string | null => czeka;
export function obserwujNaprawe(f: () => void): () => void {
  sluchacze.add(f);
  return () => sluchacze.delete(f);
}

/** Bierze czekającą naprawę tego rodzaju i zwraca jej id; drugi raz już jej nie ma. */
export function wezNaprawe(rodzaje: readonly string[]): [rodzaj: string, id: string] | null {
  if (!czeka) return null;
  const cel = rozbijCel(czeka);
  if (!rodzaje.includes(cel[0])) return null;
  zacznijNaprawe(null);
  return cel;
}
