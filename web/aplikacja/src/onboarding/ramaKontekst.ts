/*
 * Ekrany serwera otwarte nad działającą aplikacją (app/SerwerPodReka.tsx) zamiast w konfiguracji: motyw biorą z aplikacji,
 * nie mają paska strony, a „wstecz” zawsze wraca tam, skąd człowiek przyszedł.
 */
import { createContext, useContext, useSyncExternalStore } from 'react';

export type Nad = {
  ciemny: boolean;
  /** null: z tego ekranu nie ma dokąd wrócić, więc nie ma też strzałki. */
  zamknij: (() => void) | null;
  /** Ostatni pokazany ekran: po zmianie fokus idzie na tytuł. */
  ekran: { current: string | null };
};
export const NadAplikacja = createContext<Nad | null>(null);

/** Kroki pierwszego uruchomienia nad tytułem karty. null: ekran poza startem. */
export const DrogaStartu = createContext<{ nazwa: string; stan: 'juz' | 'teraz' | 'potem' }[] | null>(null);

const systemowy = () => matchMedia('(prefers-color-scheme: dark)');
const sluchaj = (f: () => void) => {
  const m = systemowy();
  m.addEventListener('change', f);
  return () => m.removeEventListener('change', f);
};
/** Ciemny wygląd ekranów serwera: jak w aplikacji, a poza nią jak w systemie. */
export function useCiemny(): boolean {
  const nad = useContext(NadAplikacja);
  const system = useSyncExternalStore(sluchaj, () => systemowy().matches, () => false);
  return nad ? nad.ciemny : system;
}
