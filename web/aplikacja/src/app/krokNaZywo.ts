/*
 * Krok pracy, który komputer przysłał telefonowi sam (onboarding/naZywo.ts), w miejscu „Kamil pracuje…”. Czysta logika,
 * sprawdzana testem (testy/krokNaZywo.test.ts).
 */
import type { PiszeTeraz } from '../onboarding/naZywo.ts';

type Wiadomosc = { id: number; kto: string; tekst?: string; kroki?: string[] };

/** Wiadomości z nowym krokiem. null: nic nowego albo odpowiedź już jest, więc spóźniony krok jej nie zasłoni. */
export function zKrokiem<M extends Wiadomosc>(msgs: M[], p: Pick<PiszeTeraz, 'wiadomosc' | 'tekst'>): M[] | null {
  const i = p.wiadomosc === null ? msgs.map((m) => m.kto).lastIndexOf('pracuje') : msgs.findIndex((m) => m.id === p.wiadomosc);
  const m = msgs[i];
  const krok = p.tekst.trim();
  if (m?.kto !== 'pracuje' || !krok || m.tekst === krok) return null;
  const kroki = m.kroki ?? [];
  return msgs.map((x, j) => (j === i ? { ...m, tekst: krok, kroki: kroki[kroki.length - 1] === krok ? kroki : [...kroki, krok] } : x));
}
