/*
 * Pierwsze uruchomienie prawdziwego Kamila: bez udawanego konta AI, z jednym ekranem „Połącz swoje konto Claude albo ChatGPT”.
 * Czysta logika (bez Reacta), żeby dało się ją sprawdzić testem: `npm test`.
 */
import { T } from '../i18n/index.ts';

/** Kroki konfiguracji w oknie aplikacji: najpierw konto AI (bez niego Kamil nic nie zrobi, także w Slacku i Teams), potem
 *  komunikator i od razu ekran główny z polem na zlecenie. Udostępnianie zespołowi jest w Ustawieniach (domyślnie nic nie wychodzi bez zgody), nie w pierwszym starcie. */
export const KROKI_APLIKACJI = ['ai', 'chat'] as const;
/** Kto zaczął w Teams, najpierw potwierdza połączenie, na które czeka tam jego zadanie, a dopiero potem wybiera konto AI.
 *  O dostęp do Maca Kamil prosi dopiero przy zadaniu, które go potrzebuje (backend: dostepy_mac.py). */
export const krokiAplikacji = (zTeams = false): ('ai' | 'chat')[] => (zTeams ? ['chat', 'ai'] : [...KROKI_APLIKACJI]);

export type KrokDrogi = 'konto' | 'ai' | 'chat' | 'zadanie';
/** Pasek drogi na górze startu: co już jest, gdzie teraz jesteśmy i co zostało. Bez konta, gdy tego kroku tu nie ma:
 *  jest odłożone, niedostępne albo start zaczął się w Teams. */
export function drogaStartu(teraz: KrokDrogi, zKontem: boolean, zTeams = false): { krok: KrokDrogi; stan: 'juz' | 'teraz' | 'potem' }[] {
  const kroki: KrokDrogi[] = [...krokiAplikacji(zTeams).flatMap((k) => (k === 'chat' && zKontem && !zTeams ? (['konto', k] as const) : [k])), 'zadanie'];
  const tu = kroki.indexOf(teraz);
  return kroki.map((krok, i) => ({ krok, stan: i < tu ? 'juz' : i === tu ? 'teraz' : 'potem' }));
}

/** Mail do konta OpenKamil z właśnie połączonego konta AI. Nie każdy dostawca go podaje, a bywa tam też sama nazwa. */
export function mailZKontaAi<K extends { zalogowany: boolean; tozsamosc: string | null }>(konta: K[]): { konto: K; mail: string } | null {
  for (const konto of konta) {
    const mail = konto.tozsamosc?.trim() ?? '';
    if (konto.zalogowany && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(mail)) return { konto, mail };
  }
  return null;
}

type Dostawca = 'claude' | 'chatgpt' | 'gemini' | 'copilot' | 'cursor' | 'grok';
type Konto = { id: string; kontoId?: string };
type LokalneKonto = { dostawca: Dostawca; tozsamosc: string | null };

/** Kolejność dostawców na ekranie powitania: Claude i ChatGPT na wierzchu, reszta niżej. */
const KOLEJNOSC: Dostawca[] = ['claude', 'chatgpt', 'gemini', 'copilot', 'cursor', 'grok'];

/** Dostawcy bez serwera Kamila (podgląd na stronie). Z serwerem lista przychodzi z GET /ai. */
export const DOSTAWCY_PODGLADU: Dostawca[] = ['claude', 'chatgpt'];

/** Dostawcy do wyboru z odpowiedzi serwera (po jednym, w jego kolejności, tylko znani). `null`: brak serwera. */
export function dostawcyDoWyboru(zSerwera: { dostawca: string }[] | null): Dostawca[] {
  if (!zSerwera) return DOSTAWCY_PODGLADU;
  const znani = new Set<string>(KOLEJNOSC);
  return [...new Set(zSerwera.map((k) => k.dostawca))].filter((d): d is Dostawca => znani.has(d));
}

/** Claude i ChatGPT pierwsze, bez względu na kolejność z serwera. */
export const poKolei = (dostawcy: Dostawca[]): Dostawca[] => KOLEJNOSC.filter((d) => dostawcy.includes(d));

/** Jeden przycisk na dostawcę: „Połącz Claude” używa konta z tego komputera, a gdy go nie ma, otwiera logowanie. */
export function przyciskiKont<T extends LokalneKonto>(dostawcy: Dostawca[], lokalne: T[]): { dostawca: Dostawca; lokalne: T | null }[] {
  return poKolei(dostawcy).map((d) => ({ dostawca: d, lokalne: lokalne.find((k) => k.dostawca === d) ?? null }));
}

/** Program dostawcy skończył bez połączenia: minął jego czas (serwer kończy go po `limitS`) albo ktoś przerwał logowanie. */
export function powodPrzerwania(trwaloMs: number, limitS: number): 'za_dlugo' | 'przerwane' {
  return trwaloMs >= (limitS - 5) * 1000 ? 'za_dlugo' : 'przerwane';
}

/**
 * Konta na starcie aplikacji. Prawdziwy Kamil zaczyna bez żadnego konta (przyjdą z serwera), a nie z udawanym
 * „Claude · Firmowe”. Konto przykładowe zostaje tylko w podglądzie na stronie.
 */
export function kontaNaStart<K>(prawdziwy: boolean, przyklad: K): K[] {
  return prawdziwy ? [] : [przyklad];
}

/** Ekran „Połącz swoje konto” na pulpicie: prawdziwy Kamil, konta już wczytane i żadnego połączonego. */
export function trzebaPolaczyc(prawdziwy: boolean, wczytane: boolean, konta: Konto[]): boolean {
  return prawdziwy && wczytane && !konta.some((k) => k.kontoId);
}

/** „Nazwa konta” tylko przy kolejnym koncie (np. Firmowe i Prywatne). Przy pierwszym nie pytamy o nic zbędnego. */
export function pytajONazwe(konta: Konto[], ponownie: boolean): boolean {
  return !ponownie && konta.some((k) => k.kontoId);
}

/**
 * Napis na przycisku modelu. Dopóki lista modeli się wczytuje, Kamil i tak pracuje na modelu z planu, więc nie straszymy
 * „Wczytuję modele…”, a wysyłanie działa od razu.
 */
export function napisModelu(wybrany: { nazwa: string } | null): string {
  return wybrany ? wybrany.nazwa : T.pole.modelZPlanu;
}
