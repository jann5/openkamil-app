/*
 * Którzy dostawcy AI są do wyboru. Listę daje serwer Kamila (GET /ai: po jednym wpisie na włączonego dostawcę), tak jak
 * modele. Wyłączonych w tym wydaniu (np. Gemini) serwer nie zwraca, więc okno ich nie pokazuje i nie trzyma własnej listy.
 */
import { useEffect, useState } from 'react';
import { apiAi, type DostawcaZLogowaniem } from './apiAi';
import { dostawcyDoWyboru } from '../app/pierwszeKonto';

let zSerwera: DostawcaZLogowaniem[] | null = null;

/** Dostawcy do wyboru. Bez serwera (`pytaj` = false, podgląd na stronie) albo zanim odpowie: Claude i ChatGPT. */
export function useDostawcyAi(pytaj = true): DostawcaZLogowaniem[] {
  const [lista, setLista] = useState<DostawcaZLogowaniem[]>(() => zSerwera ?? dostawcyDoWyboru(null));
  useEffect(() => {
    if (!pytaj) return;
    let zywy = true;
    apiAi
      .lista()
      .then((k) => {
        zSerwera = dostawcyDoWyboru(k);
        if (zywy) setLista(zSerwera);
      })
      .catch(() => {});
    return () => {
      zywy = false;
    };
  }, [pytaj]);
  return lista;
}
