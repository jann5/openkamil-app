/* Wspólny stan dla pola wpisu i menu: konta AI, model, wysiłek, połączone aplikacje, preferencje. */
import { createContext, useContext } from 'react';
import type { Dostawca, KontoAI, Prefs, StronaUst } from './Ustawienia';
import type { ModelAi } from '../onboarding/apiAi';
import type { WyborModelu } from './kontaAi';
import { T } from '../i18n';

export type Wysilek = 'niski' | 'sredni' | 'wysoki' | 'bardzo';
export const WYSILEK: { id: Wysilek; nazwa: string }[] = (['niski', 'sredni', 'wysoki', 'bardzo'] as const).map((id) => ({ id, nazwa: T.pole.wysilekPodgladu[id] }));

export interface PlikBiblioteki {
  nazwa: string;
  rozmiar: number;
  skad: string;
  kiedy: string;
  od: 'kamil' | 'ty';
  zlecenie?: string;
  /** Prawdziwy plik na tym komputerze (okno aplikacji): po nim „Pobierz” i „Pokaż w folderze”. */
  klucz?: string;
  /** „Zachowaj”: nie zniknie sam. */
  zachowany?: boolean;
  /** Za ile dni zniknie sam, tylko gdy to już niedługo. */
  znika?: number;
  /** Folder na ekranie „Pliki”. */
  folder?: string;
}

export interface KamilCtx {
  prefs: Prefs;
  konta: KontoAI[];
  aktywneKonto: string;
  setAktywneKonto: (id: string) => void;
  wysilek: Wysilek;
  setWysilek: (w: Wysilek) => void;
  aplikacje: Record<string, string[]>;
  pliki: PlikBiblioteki[];
  dodajKonto: () => void;
  /** „Pokaż Kamilowi”; brak tam, gdzie nie da się pokazać przeglądarki Kamila. */
  pokazKamilowi?: () => void;
  idzUstawienia: (s: StronaUst) => void;
  /** Prawdziwy Kamil w aplikacji: modele konta z katalogu CLI (null: jeszcze się wczytują albo brak serwera). */
  katalog?: (kontoId: string) => ModelAi[] | null;
  wybor?: (kontoId: string) => WyborModelu | undefined;
  setWybor?: (kontoId: string, w: WyborModelu) => void;
  /** Prawdziwy Kamil bez żadnego połączonego konta AI: pulpit pokazuje „Połącz swoje konto Claude albo ChatGPT”. */
  bezKonta?: boolean;
  /** Konto połączone z ekranu na pulpicie: odśwież listę i pracuj na nim. */
  polaczono?: (dostawca: string, konto: string) => void;
  /** „Daj Kamilowi”: plik z tego komputera trafia do pola otwartej rozmowy, a spoza rozmowy do nowego zlecenia.
   * `zdanie`: cytat zaznaczony w tym pliku, wstawiany do pola razem z nim. */
  dajPlik?: (p: { klucz: string; nazwa: string; rozmiar: number }, zdanie?: string) => void;
  /** Wybrane konto odłączono albo wylogowano: pole wpisu mówi to wprost i proponuje, co dalej. */
  klopotKonta?: { rodzaj: 'brak' | 'wylogowane'; dostawca: Dostawca; konto?: KontoAI; inne: KontoAI[]; polacz: () => void } | null;
  /** „Napraw” przy rozłączonej rzeczy (cel z naprawy.ts): okno w miejscu, gdzie się ją łączy. */
  napraw?: (cel: string) => void;
}

export const Kontekst = createContext<KamilCtx | null>(null);

export function useKamil(): KamilCtx {
  const c = useContext(Kontekst);
  if (!c) throw new Error('useKamil used outside the app');
  return c;
}
