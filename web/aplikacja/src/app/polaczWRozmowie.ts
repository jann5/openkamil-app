/* Podłączanie w trakcie rozmowy, bez Reacta (testy w testy/polaczWRozmowie.test.ts): które rozmowy czekają na usługę albo
   na konto AI i którą Kamil ma sam dokończyć. Każda rusza raz. */
import type { ProsbaApi } from '../onboarding/apiAi.ts';

type Wiadomosc = { id: number; kto: string; prosby?: ProsbaApi[]; polacz?: string; dokoncz?: boolean; czekaNaKonto?: number };
type Watek<M extends Wiadomosc = Wiadomosc> = { id: string; status: string; archiwum?: boolean; kolejka?: unknown[]; msgs: M[] };

/** Prośba z „Połącz…”, której stan trzeba jeszcze sprawdzać: czeka albo już podłączona, a Kamil jeszcze nie ruszył. */
const otwarta = (p: ProsbaApi) => !!p.usluga && (p.stan === 'czeka' || (p.stan === 'zrobione' && !p.wznowiona));

/** Prośby do sprawdzania. Rozmowa, w której Kamil teraz pracuje, poczeka: jego praca nie może zginąć w kolejce. */
export function doSprawdzenia(watki: Watek[]): { zid: string; id: string }[] {
  return watki
    .filter((z) => z.status !== 'w-toku' && !z.archiwum)
    .flatMap((z) => z.msgs.flatMap((m) => (m.kto === 'kamil' ? (m.prosby ?? []).filter(otwarta).map((p) => ({ zid: z.id, id: p.id })) : [])));
}

/** Rozmowa z nowym stanem prośby; znak „Kamil już ruszył” zostaje. */
export function zProsba<M extends Wiadomosc>(msgs: M[], nowa: ProsbaApi): M[] {
  return msgs.map((m) => (m.prosby?.some((p) => p.id === nowa.id) ? { ...m, prosby: m.prosby.map((p) => (p.id === nowa.id ? { ...nowa, wznowiona: nowa.wznowiona || p.wznowiona } : p)) } : m));
}

/**
 * Rozmowy, które stanęły, bo nie było połączonego konta AI. `konto` właśnie się połączyło: rusza to, co czekało na nie albo na
 * jakiekolwiek konto. Rozmowa z nową wiadomością po tamtej nie czeka już na nic.
 */
export function doDokonczenia(watki: Watek[], konto: string): { zid: string; od: number }[] {
  return watki.flatMap((z) => {
    const m = z.msgs[z.msgs.length - 1];
    if (z.status === 'w-toku' || z.archiwum || z.kolejka?.length || m?.kto !== 'kamil' || !m.dokoncz || !m.czekaNaKonto) return [];
    return !m.polacz || m.polacz === konto ? [{ zid: z.id, od: m.czekaNaKonto }] : [];
  });
}
