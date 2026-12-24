/*
 * Podpowiedź o serwerze z prawdziwego zdarzenia: Kamil policzył prośby, które czekały, albo stałe zadania, które nie ruszyły
 * o czasie. O tym, czy i jak często ją pokazać, decyduje Kamil (GET /podpowiedz-serwera), tu powstaje tylko zdanie.
 */
import { LOKALIZACJA, T } from '../i18n/index.ts';

export type PodpowiedzSerweraApi = { pokaz: boolean; powod: 'czekaly_prosby' | 'spoznione_zadania' | null; liczba: number; od: string | null; do: string | null };

/** Kamil liczy tylko do tylu, więc przy tej liczbie mogło ich być więcej. */
const LICZY_DO = 10;

function kiedy(od: string | null, doKiedy: string | null): string | null {
  const [a, b] = [od, doKiedy ?? od].map((x) => new Date(x ?? NaN));
  if (isNaN(+a) || isNaN(+b) || +b < +a) return null;
  return new Intl.DateTimeFormat(LOKALIZACJA, { day: 'numeric', month: 'long' }).formatRange(a, b);
}

/** null = nic nie pokazujemy: Kamil tego nie chce, zna inny powód niż my albo nie ma czego policzyć. */
export function zdaniePodpowiedzi(p: PodpowiedzSerweraApi | null | undefined): string | null {
  if (!p?.pokaz || !Number.isInteger(p.liczba) || p.liczba < 1) return null;
  const P = T.serwer.podReka;
  const ile = p.liczba >= LICZY_DO ? P.coNajmniej(p.liczba) : String(p.liczba);
  if (p.powod === 'czekaly_prosby') return P.prosby(ile, p.liczba);
  return p.powod === 'spoznione_zadania' ? P.spoznione(ile, p.liczba, kiedy(p.od, p.do)) : null;
}
