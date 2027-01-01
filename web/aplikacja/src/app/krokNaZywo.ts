/*
 * Krok pracy, który komputer przysłał telefonowi sam (onboarding/naZywo.ts), w miejscu „Kamil pracuje…”. Czysta logika,
 * sprawdzana testem (testy/krokNaZywo.test.ts).
 */
import type { PiszeTeraz } from '../onboarding/naZywo.ts';

type Wiadomosc = { id: number; kto: string; tekst?: string; kroki?: string[] };

/** Linia stanu planu (serwer: rozmowa/postep.py): jedna, zawsze na dole, nad nią same zdania. */
const toPlan = (k: string) => k.startsWith('📋 ');
/** Jest jeszcze krok do zrobienia. Plan bez niego ustępuje nowemu zdaniu, jak na serwerze. */
const niedokonczony = (k: string) => k.includes(' Teraz: ') || k.includes(' Now: ');

/** Wiadomości z nowym krokiem. null: nic nowego albo odpowiedź już jest, więc spóźniony krok jej nie zasłoni. */
export function zKrokiem<M extends Wiadomosc>(msgs: M[], p: Pick<PiszeTeraz, 'wiadomosc' | 'tekst'>): M[] | null {
  const i = p.wiadomosc === null ? msgs.map((m) => m.kto).lastIndexOf('pracuje') : msgs.findIndex((m) => m.id === p.wiadomosc);
  const m = msgs[i];
  const krok = p.tekst.trim();
  const kroki = m?.kroki ?? [];
  const stan = kroki.find(toPlan);
  if (m?.kto !== 'pracuje' || !krok || m.tekst === krok || (stan && kroki.includes(krok))) return null;
  const zdania = kroki.filter((k) => !toPlan(k));
  const nowe = zdania[zdania.length - 1] === krok ? zdania : [...zdania, krok];
  const po = stan && niedokonczony(stan) && !toPlan(krok) ? [...nowe, stan] : nowe;
  return msgs.map((x, j) => (j === i ? { ...m, tekst: po[po.length - 1], kroki: po } : x));
}
