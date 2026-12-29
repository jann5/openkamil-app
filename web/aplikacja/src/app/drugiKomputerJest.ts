/* Czy „Urządzenia” mają być w spisie ustawień: funkcja drugiego komputera bywa wyłączona, a serwer mówi to dopiero po pytaniu. */
import { useEffect, useSyncExternalStore } from 'react';
import { apiAi } from '../onboarding/apiAi';

let jest = false;
const sluchaja = new Set<() => void>();

export const drugiKomputerJest = () => jest;

export function ustawDrugiKomputer(teraz: boolean) {
  if (teraz === jest) return;
  jest = teraz;
  sluchaja.forEach((f) => f());
}

const subskrybuj = (f: () => void) => {
  sluchaja.add(f);
  return () => void sluchaja.delete(f);
};

/** Spis ustawień pyta raz przy otwarciu; dopóki nie wie albo Kamil milczy, zostaje to, co wiadomo. */
export function useDrugiKomputerJest(pytaj: boolean) {
  useEffect(() => {
    if (pytaj) void apiAi.drugiKomputer.stan().then((s) => ustawDrugiKomputer(s.wlaczone), () => undefined);
  }, [pytaj]);
  return useSyncExternalStore(subskrybuj, drugiKomputerJest);
}
