/*
 * Języki aplikacji OpenKamil: polski i angielski. Każdy napis, który człowiek czyta, jest w słownikach
 * src/i18n/pl/*.ts i src/i18n/en/*.ts (zasady w src/i18n/README.md). W kodzie: `import { T } from '…/i18n'`,
 * potem `T.ustawienia.jezyk`. Teksty z liczbą albo nazwą są funkcjami: `T.kreator.krok(1, 2)`.
 *
 * Język wybieramy raz, przy starcie: ?lang=pl|en z adresu (link ze strony), potem wybór z Ustawień, potem język
 * systemu (w aplikacji na Macu przeglądarka okna podaje język systemu). Zmiana w Ustawieniach zapisuje wybór i
 * przeładowuje okno, więc `T` może być zwykłą stałą, także poza Reactem (komunikaty błędów, przykładowe dane).
 */
import { NA_WINDOWS } from '../ui/system.ts';
import { naWindows as naWindowsEn } from './en/naWindows.ts';
import { naWindows as naWindowsPl } from './pl/naWindows.ts';
import { en } from './en/index.ts';
import { naSerwerze as naSerwerzeEn } from './en/naSerwerze.ts';
import { pl, type Slownik } from './pl/index.ts';
import { naSerwerze as naSerwerzePl, type Nakladka } from './pl/naSerwerze.ts';

export type Jezyk = 'pl' | 'en';
export type { Slownik };

export const JEZYKI: readonly Jezyk[] = ['pl', 'en'];
export const NAZWY_JEZYKOW: Record<Jezyk, string> = { pl: 'Polski', en: 'English' };
const SLOWNIKI: Record<Jezyk, Slownik> = { pl, en };
const ZAPIS = 'ok-jezyk';

const jestJezykiem = (j: unknown): j is Jezyk => j === 'pl' || j === 'en';

/** Czysta logika wyboru języka (testy/jezyk.test.ts). Polski tylko dla polskiego systemu, inaczej angielski. */
export function wybierzJezyk(w: { szukaj: string; zapisany: string | null; systemowe: readonly string[] }): Jezyk {
  const zAdresu = new URLSearchParams(w.szukaj).get('lang');
  if (jestJezykiem(zAdresu)) return zAdresu;
  if (jestJezykiem(w.zapisany)) return w.zapisany;
  for (const s of w.systemowe) {
    const k = s.toLowerCase().slice(0, 2);
    if (jestJezykiem(k)) return k;
  }
  return 'en';
}

type MostJezyka = { ustaw?: (j: Jezyk) => void };
const most = (): MostJezyka | undefined =>
  (globalThis as unknown as { openkamil?: { jezyk?: MostJezyka } }).openkamil?.jezyk;

function wykryj(): Jezyk {
  // Poza przeglądarką (testy w Node) polski: w nim są pisane testy tekstów.
  if (typeof window === 'undefined' || typeof localStorage === 'undefined') return 'pl';
  let zapisany: string | null = null;
  try {
    zapisany = localStorage.getItem(ZAPIS);
  } catch {
    /* prywatne okno bez pamięci: zostaje język systemu */
  }
  const j = wybierzJezyk({
    szukaj: location.search,
    zapisany,
    systemowe: navigator.languages?.length ? navigator.languages : [navigator.language || ''],
  });
  // ?lang z linku ze strony zapamiętujemy, żeby kolejne ekrany i powrót do /start/ były w tym samym języku.
  if (j !== zapisany && new URLSearchParams(location.search).has('lang')) {
    try {
      localStorage.setItem(ZAPIS, j);
    } catch {
      /* jak wyżej */
    }
  }
  return j;
}

/** Język tego okna. */
export const jezyk: Jezyk = wykryj();

/** Teksty mówiące „Twój komputer” są nieprawdą, gdy Kamil pracuje na serwerze: te miejsca mają własne zdania (naSerwerze.ts). */
const NA_SERWERZE: Record<Jezyk, Nakladka> = { pl: naSerwerzePl, en: naSerwerzeEn };
type Galaz = { [k: string]: unknown };
const galaz = (w: unknown): w is Galaz => typeof w === 'object' && w !== null && !Array.isArray(w);
/** Okno na Windowsie: Eksplorator zamiast Findera, Ctrl zamiast ⌘ i ścieżki z C:\. Zdania o serwerze nakładają się na to. */
export const slownikNaWindows = (j: Jezyk): Slownik => naloz(SLOWNIKI[j], { pl: naWindowsPl, en: naWindowsEn }[j]) as unknown as Slownik;
if (typeof window !== 'undefined' && NA_WINDOWS) for (const j of JEZYKI) SLOWNIKI[j] = slownikNaWindows(j);
function naloz(na: Galaz, z: Galaz): Galaz {
  const w = { ...na };
  for (const [k, v] of Object.entries(z)) w[k] = galaz(v) && galaz(na[k]) ? naloz(na[k], v) : v;
  return w;
}
export const slownikNaSerwerze = (j: Jezyk): Slownik => naloz(SLOWNIKI[j], NA_SERWERZE[j]) as unknown as Slownik;

/** Czy ta przeglądarka jest połączona z Kamilem na serwerze: te same zapisy co para() i paraSerwera(). Połączenie i
 *  rozłączenie wczytują stronę od nowa, więc wystarczy sprawdzić raz, przy starcie. */
export function kamilNaSerwerze(zapis: Pick<Storage, 'getItem'>): boolean {
  try {
    const serwer = JSON.parse(zapis.getItem('ok-serwer-para') ?? 'null') as { pokoj?: string } | null;
    const para = JSON.parse(zapis.getItem('ok-telefon-para') ?? 'null') as { pokoj?: string } | null;
    return !!serwer?.pokoj && serwer.pokoj === para?.pokoj;
  } catch {
    return false;
  }
}

/** Słownik tego okna. */
export const T: Slownik =
  typeof window !== 'undefined' && typeof localStorage !== 'undefined' && kamilNaSerwerze(localStorage) ? slownikNaSerwerze(jezyk) : SLOWNIKI[jezyk];
/** Słownik dowolnego języka (testy, porównania). */
export const slownik = (j: Jezyk): Slownik => SLOWNIKI[j];

if (typeof document !== 'undefined') {
  document.documentElement.lang = jezyk;
  // Menu Maca i okna systemowe aplikacji mówią tym samym językiem co okno.
  most()?.ustaw?.(jezyk);
}

/** Zmiana języka z Ustawień: zapis, menu aplikacji, przeładowanie okna. */
export function zmienJezyk(j: Jezyk) {
  if (j === jezyk) return;
  try {
    localStorage.setItem(ZAPIS, j);
  } catch {
    /* bez pamięci zmiana działa do zamknięcia okna dzięki ?lang */
  }
  most()?.ustaw?.(j);
  const adres = new URL(location.href);
  if (adres.searchParams.has('lang')) adres.searchParams.set('lang', j);
  location.replace(adres.href);
}

/** Nagłówek dla serwera Kamila: w tym języku ma odpowiadać na komunikaty aplikacji. */
export const naglowekJezyka = (): Record<string, string> => ({ 'Accept-Language': jezyk });

/** Data i liczby w języku okna (pl-PL / en-GB: dzień przed miesiącem, jak w Europie). */
export const LOKALIZACJA = jezyk === 'pl' ? 'pl-PL' : 'en-GB';
