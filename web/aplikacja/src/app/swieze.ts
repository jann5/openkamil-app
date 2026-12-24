/*
 * Dane z serwera, które odświeżają się same: po powrocie do okna i co kilkanaście sekund, gdy nic nie przeszkadza.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { trescBledu } from '../onboarding/bledyApi';

const CO_ILE_MS = 15_000;

export function useSwieze<D>(
  pobierz: () => Promise<D>,
  nieWczytano: string,
  { wstrzymaj = false, coMs = CO_ILE_MS }: { wstrzymaj?: boolean; coMs?: number } = {},
): { dane: D | null; blad: string | null; odswiez: () => Promise<void>; wstaw: (d: D) => void } {
  const [dane, setDane] = useState<D | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const numer = useRef(0);
  const ostatnie = useRef(pobierz); // po chwili liczy się wybór z teraz, nie z chwili kliknięcia
  const wstaw = useCallback((d: D) => {
    numer.current++; // odpowiedź na wcześniejsze pytanie już tego nie nadpisze
    setDane(d);
    setBlad(null);
  }, []);
  const odswiez = useCallback(async () => {
    const n = ++numer.current;
    try {
      const d = await ostatnie.current();
      if (n === numer.current) wstaw(d);
    } catch (e) {
      if (n === numer.current) setBlad(trescBledu(e, nieWczytano));
    }
  }, [nieWczytano, wstaw]);
  useEffect(() => {
    ostatnie.current = pobierz;
    void odswiez();
    return () => void numer.current++;
  }, [pobierz, odswiez]);
  useEffect(() => {
    if (wstrzymaj) return;
    const teraz = () => document.visibilityState === 'visible' && void odswiez();
    const zegar = window.setInterval(teraz, coMs);
    window.addEventListener('focus', teraz);
    return () => {
      window.clearInterval(zegar);
      window.removeEventListener('focus', teraz);
    };
  }, [odswiez, wstrzymaj, coMs]);
  return { dane, blad, odswiez, wstaw };
}
