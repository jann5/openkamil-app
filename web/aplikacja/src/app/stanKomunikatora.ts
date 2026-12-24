/*
 * Czy wiadomości z komunikatora docierają do Kamila i co zrobić, gdy nie. Jedno miejsce dla Slacka, Teams, Telegrama i Discorda:
 * z tego korzysta strona komunikatora i znaczek na pasku bocznym, więc mówią zawsze to samo.
 */
import type { StanDiscorda, StanSlacka, StanTeams, StanTelegrama } from '../onboarding/apiAi';
import { T } from '../i18n/index.ts';

export type KomId = 'slack' | 'teams' | 'telegram' | 'discord';

/** `problem`: podłączony, ale wiadomości teraz tu nie docierają. */
export type Polaczenie = { polaczony: boolean; problem: string | null };

/** Kamil dalej odbiera wiadomości: „tresc” to brak jednego ustawienia bota, „zapis” to pełny dysk tego komputera. */
export const BEZ_PRZERWY: readonly string[] = ['tresc', 'zapis'];
const problemBota = (s: { krok?: string | null; blad: string | null }) => (s.krok && BEZ_PRZERWY.includes(s.krok) ? null : (s.krok ?? (s.blad ? 'poczekaj' : null)));

export const polaczenie = {
  slack: (s: StanSlacka): Polaczenie => ({ polaczony: s.polaczony, problem: s.polaczony ? (s.problem ?? null) : null }),
  teams: (s: StanTeams): Polaczenie => ({ polaczony: s.polaczony, problem: s.polaczony ? (s.problem ?? null) : null }),
  // Telegram liczy się jako połączony dopiero po „Start” właściciela: wcześniej Kamil nikogo nie słucha.
  telegram: (s: StanTelegrama): Polaczenie => {
    const problem = problemBota(s);
    return { polaczony: (s.polaczony || !!problem) && !!s.wlasciciel, problem };
  },
  // Discord liczy się jako połączony, gdy bot jest już na serwerze właściciela.
  discord: (s: StanDiscorda): Polaczenie => {
    const problem = problemBota(s);
    return { polaczony: (s.polaczony || !!problem) && s.serwery.length > 0, problem };
  },
};

/** Kroki, które naprawia nowy kod bota; przy tych, które naprawia ustawienie bota, wystarczy „Sprawdź ponownie”. */
export const NOWY_KOD: readonly string[] = ['klucz', 'wyglad', 'gdzie_indziej'];
export const USTAWIENIE_BOTA: readonly string[] = ['publiczny', 'kod_oauth', 'tresc'];

type Opis = { tytul: string; opis: string };

/** Co się stało i jeden następny krok. `wFormie`: człowiek właśnie wkleja kod, więc sam klika „Połącz”. */
export function opisProblemu(id: KomId, problem: string, wFormie = false): Opis {
  const p = T.komunikatory.problem;
  const { nazwa, z } = T.komunikatory.kom[id];
  const wlasne: Record<string, Opis> = id === 'slack' ? p.slack : id === 'telegram' ? p.telegram : id === 'discord' ? p.discord : {};
  if (Object.hasOwn(wlasne, problem)) {
    const { tytul, opis } = wlasne[problem];
    if (USTAWIENIE_BOTA.includes(problem)) return { tytul, opis: `${opis} ${wFormie ? p.potemPolacz : p.potemSprawdz}` };
    return { tytul, opis: problem === 'klucz' && !wFormie ? `${opis} ${p.zostaje}` : opis };
  }
  if (problem === 'przekaznik') return p.przekaznik;
  if (problem === 'zapis') return p.zapis;
  if (problem === 'aktualizacja') return { tytul: p.aktualizacja.tytul(nazwa), opis: p.aktualizacja.opis };
  if (problem === 'siec') return { tytul: p.siec.tytul(z), opis: wFormie ? p.siec.wFormie : p.siec.opis };
  return { tytul: p.poczekaj.tytul(nazwa), opis: wFormie ? p.poczekaj.wFormie : p.poczekaj.opis };
}
