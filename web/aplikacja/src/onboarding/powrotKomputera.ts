/*
 * Telefon-pilot: ekran, którego nie udało się wczytać, bo komputer spał albo telefon dopiero się łączył,
 * wczytuje się sam, gdy komputer wróci. W oknie aplikacji na komputerze nic nie robi.
 */
import { useEffect, useRef, useSyncExternalStore } from 'react';
import { wAplikacji } from './apiAi';
import { pilot, pilotAktywny, serwerWlasciciela } from './telefon';

/** Woła `f`, gdy komputer z Kamilem znowu odpowiada. null: ekran już ma dane, więc niczego nie podmieniamy pod palcami. */
export function useGdyKomputerWroci(f: (() => unknown) | null) {
  const ostatnia = useRef(f);
  ostatnia.current = f;
  useEffect(() => {
    if (!pilotAktywny()) return;
    let byl: boolean | null = null;
    return pilot.subskrybuj((s) => {
      const jest = s.komputer === 'online' && s.umie !== null;
      if (jest && byl === false) void ostatnia.current?.();
      byl = jest;
    });
  }, []);
}

const obserwuj = (f: () => void) => (pilotAktywny() ? pilot.subskrybuj(f) : () => undefined);
const mozna = () => wAplikacji() || !pilotAktywny() ? wAplikacji() : pilot.stan.umie && serwerWlasciciela(pilot.stan.umie);

/** Czy tu ustawia się pocztę i zgody Kamila: w oknie aplikacji albo w panelu właściciela serwera, także z telefonu.
 * null: telefon jeszcze nie wie, z czym się połączył. */
export const useTuUstawiasz = (): boolean | null => useSyncExternalStore(obserwuj, mozna);
