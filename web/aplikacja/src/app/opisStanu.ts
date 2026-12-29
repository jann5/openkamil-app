/*
 * Stan połączenia po ludzku: znak (działa / nie działa), jedno zdanie i jeden przycisk, który to naprawia.
 * Czysta logika, sprawdzana testem (testy/opisStanu.test.ts); wygląd jest w StanPolaczenia.tsx.
 */
import { T } from '../i18n/index.ts';
import type { SkrzynkaPoczty, StanSkrzynki } from '../onboarding/apiAi';

const L = T.polaczenia;

export type Znak = keyof typeof L.znak;
/** Co zrobi przycisk: zaloguj ponownie albo sprawdź jeszcze raz; null, gdy nic nie trzeba. */
export type Naprawa = 'zaloguj' | 'sprawdz' | null;
export type OpisStanu = { znak: Znak; zdanie: string; naprawa: Naprawa };

/** Stan skrzynki z serwera; „sprawdzam” w trakcie, null, gdy samo sprawdzenie się nie udało. */
export function opisSkrzynki(s: StanSkrzynki | 'sprawdzam' | null): OpisStanu {
  if (s === 'sprawdzam') return { znak: 'sprawdzam', zdanie: '', naprawa: null };
  if (s === null) return { znak: 'podlaczone', zdanie: L.poczta.nieznany, naprawa: 'sprawdz' };
  if (s.czyta && s.wysyla) return { znak: 'dziala', zdanie: L.poczta.dziala, naprawa: null };
  const zdania = s.czyta ? L.poczta.bezWysylki : L.poczta.bezCzytania;
  // Bez znanego kroku mówimy to, co powiedział serwer, zamiast zgadywać „poczekaj”.
  return { znak: s.czyta ? 'czesciowo' : 'nie', zdanie: s.krok ? zdania[s.krok] : s.blad || L.poczta.nieznany, naprawa: s.krok === 'zaloguj' ? 'zaloguj' : 'sprawdz' };
}

/** Do której usługi należy skrzynka (wiersze Gmail i Outlook w „Aplikacje i poczta”). */
export function uslugaSkrzynki(s: Pick<SkrzynkaPoczty, 'auth' | 'imap_host'>): 'gmail' | 'outlook' | null {
  if (s.auth === 'google' || s.imap_host === 'imap.gmail.com') return 'gmail';
  return s.auth === 'microsoft' || /outlook|office365/.test(s.imap_host) ? 'outlook' : null;
}

/** Kilka kont w jednym wierszu: pokazujemy to, które najbardziej potrzebuje człowieka. */
const WAGA: Znak[] = ['nie', 'dokoncz', 'czesciowo', 'sprawdzam', 'podlaczone', 'dziala', 'wylaczone'];
export function najgorszy(znaki: Znak[]): Znak | null {
  return WAGA.find((w) => znaki.includes(w)) ?? null;
}
