/*
 * Stan podłączonej aplikacji po ludzku: znak, jedno zdanie i jeden przycisk, który to naprawia.
 * Serwer mówi tylko, jaki krok pomoże (aplikacje/rdzen.py: krok_naprawy), a zdanie jest stąd, w języku człowieka.
 * Czysta logika, sprawdzana testem (testy/opisAplikacji.test.ts).
 */
import { pasujeDo } from '../ui/szukanie.ts';
import { T } from '../i18n/index.ts';
import type { PodlaczonaAplikacja, PozycjaKataloguAplikacji } from '../onboarding/apiAi';
import type { Znak } from './opisStanu.ts';

const A = T.aplikacjePodlaczone;

/** Co zrobi przycisk przy aplikacji. „kamil”: poproś Kamila, bo sam poradzi sobie inną drogą. */
export type NaprawaAplikacji = 'zaloguj' | 'klucz' | 'sprawdz' | 'kamil' | null;
export type OpisAplikacji = { znak: Znak; zdanie: string; naprawa: NaprawaAplikacji };

type Aplikacja = Pick<PodlaczonaAplikacja, 'logowanie' | 'polaczona' | 'wylaczona' | 'wygaslo' | 'zespol' | 'test'>;

/** Wyłączona przez człowieka. Gdy logowanie wygasło, ważniejsze jest ono: samo włączenie nic by nie dało. */
export const jestWylaczona = (a: Pick<Aplikacja, 'polaczona' | 'wylaczona' | 'wygaslo'>): boolean => !!a.wylaczona && a.polaczona && !a.wygaslo;

export function opisAplikacji(a: Aplikacja, teraz?: 'loguje' | 'sprawdzam'): OpisAplikacji {
  if (teraz === 'loguje') return { znak: 'dokoncz', zdanie: A.stan.loguje, naprawa: 'zaloguj' };
  if (teraz === 'sprawdzam') return { znak: 'sprawdzam', zdanie: '', naprawa: null };
  if (jestWylaczona(a)) return { znak: 'wylaczone', zdanie: A.stan.wylaczona, naprawa: null };
  if (a.wygaslo) return { znak: 'nie', zdanie: A.stan.zaloguj, naprawa: 'zaloguj' };
  if (!a.polaczona) return a.logowanie === 'klucz' ? { znak: 'dokoncz', zdanie: A.stan.brakKlucza, naprawa: 'klucz' } : { znak: 'dokoncz', zdanie: A.stan.brakLogowania, naprawa: 'zaloguj' };
  if (!a.test) return { znak: 'podlaczone', zdanie: A.stan.nieznany, naprawa: 'sprawdz' };
  if (a.test.ok) return { znak: 'dziala', zdanie: a.zespol ? A.stan.dzialaZespol : A.stan.dziala, naprawa: null };
  const klucz = a.logowanie === 'klucz';
  switch (a.test.krok) {
    case 'zaloguj':
    case 'klucz':
    case 'konto':
      // Publiczna usługa, która nagle chce logowania: nie ma tu czym się zalogować, więc drogę znajdzie Kamil.
      if (a.logowanie === 'brak') return { znak: 'nie', zdanie: A.stan.inaczej, naprawa: 'kamil' };
      return { znak: 'nie', zdanie: a.test.krok === 'konto' ? A.stan.konto : klucz ? A.stan.klucz : A.stan.zaloguj, naprawa: klucz ? 'klucz' : 'zaloguj' };
    case 'inaczej':
      return { znak: 'nie', zdanie: A.stan.inaczej, naprawa: 'kamil' };
    case 'adres':
    case 'dane':
      return { znak: 'nie', zdanie: A.stan.adres, naprawa: 'kamil' };
    default:
      return { znak: 'nie', zdanie: A.stan.poczekaj, naprawa: 'sprawdz' };
  }
}

/** Ostatnie sprawdzenie starsze niż godzina (albo żadne): po otwarciu ekranu sprawdzamy jeszcze raz. */
export function doSprawdzenia(a: Aplikacja, teraz = Date.now()): boolean {
  if (!a.polaczona || a.wygaslo || a.wylaczona) return false;
  const kiedy = a.test?.kiedy ? Date.parse(a.test.kiedy) : NaN;
  return Number.isNaN(kiedy) || !a.test?.ok || teraz - kiedy > 3_600_000;
}

/** Lista do wyboru: najpierw to, co działa po jednym kliknięciu, potem to, do czego trzeba coś przynieść od usługi. */
export function grupyKatalogu(katalog: PozycjaKataloguAplikacji[], szukane: string) {
  const pasuje = katalog.filter((k) => pasujeDo(`${k.nazwa} ${coWNiej(k)}`, szukane));
  const grupa = (...jak: PozycjaKataloguAplikacji['logowanie'][]) => pasuje.filter((k) => jak.includes(k.logowanie));
  return { klik: grupa('oauth'), dane: grupa('klucz', 'oauth_klient'), wiedza: grupa('brak') };
}

/** Co jest w aplikacji: nasze zdanie, a dla usługi dodanej później to, co podał serwer. */
export const coWNiej = (k: Pick<PozycjaKataloguAplikacji, 'id' | 'opis'>): string => (A.uslugi as Record<string, string>)[k.id] ?? k.opis;
export const skadDane = (k: Pick<PozycjaKataloguAplikacji, 'id' | 'wskazowka'>): string => (A.skadDane as Record<string, string>)[k.id] ?? k.wskazowka;
