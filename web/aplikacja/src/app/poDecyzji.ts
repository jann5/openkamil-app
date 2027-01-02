/*
 * Czy rozmowa jeszcze czeka na człowieka (testy w testy/poDecyzji.test.ts). Status „czeka” zapisuje się raz, razem z
 * odpowiedzią, a zdecydować można wszędzie: w oknie, w komunikatorze, na telefonie, słowem w rozmowie albo wcale. Dlatego
 * ekrany biorą status stąd, a o kartę pytają ją samą: żadna droga decyzji nie musi pamiętać o zdjęciu znaku.
 */
import type { Status } from './dane';

/** undefined: jeszcze nie wiadomo, więc zostaje to, co zapisano w rozmowie. */
export type Czeka = boolean | undefined;
type Prosba = { id: string; stan: string; blad?: string | null; usluga?: string };
type Wiadomosc = { kto: string; szkice?: number[]; formularze?: string[]; prosby?: Prosba[]; dokoncz?: boolean; polacz?: unknown; poczta?: unknown };
export type Rozmowa = { status: Status; msgs: readonly object[] };
export type Skad = { karta: (id: number) => Czeka; inna: (id: string) => Czeka };

const odpowiedzi = (z: Rozmowa) => (z.msgs as readonly Wiadomosc[]).filter((m) => m.kto === 'kamil');

/** Karta, która czeka w dowolnym miejscu rozmowy, trzyma znak. Gdy pod ostatnią odpowiedzią wszystko zdecydowane, znak znika. */
export function poDecyzji<Z extends Rozmowa>(z: Z, { karta, inna }: Skad): Z {
  if (z.status === 'w-toku') return z;
  if (odpowiedzi(z).some((m) => m.szkice?.some((id) => karta(id) === true))) return z.status === 'czeka' ? z : { ...z, status: 'czeka' };
  const ost = z.msgs.at(-1) as Wiadomosc | undefined;
  // „Dokończ”, konto AI i poczta czekają na człowieka bez karty.
  if (z.status !== 'czeka' || ost?.kto !== 'kamil' || ost.dokoncz || ost.polacz || ost.poczta) return z;
  if (odpowiedzi(z).some((m) => m.formularze?.some((id) => inna(id) === true))) return z;
  const stany = [
    ...(ost.szkice ?? []).map(karta),
    ...(ost.formularze ?? []).map(inna),
    ...(ost.prosby ?? []).map((p) => (p.blad ? true : p.stan === 'czeka' ? (inna(p.id) ?? true) : false)),
  ];
  return stany.length && stany.every((s) => s === false) ? { ...z, status: 'gotowe' } : z;
}

/** O co dopytać serwer: znak stoi, a nikt jeszcze nie powiedział, czy na pewno. Prośby o usługę sprawdza `usePolaczenia`. */
export function doDopytania(rozmowy: readonly (Rozmowa & { archiwum?: boolean })[], { karta, inna }: Skad): { karty: number[]; formularze: string[]; prosby: string[] } {
  const ostatnie = rozmowy.filter((z) => z.status === 'czeka' && !z.archiwum).flatMap((z) => (z.msgs.at(-1) as Wiadomosc | undefined) ?? []);
  return {
    karty: ostatnie.flatMap((m) => m.szkice ?? []).filter((id) => karta(id) === undefined),
    formularze: ostatnie.flatMap((m) => m.formularze ?? []).filter((id) => inna(id) !== false),
    prosby: ostatnie.flatMap((m) => m.prosby ?? []).filter((p) => !p.usluga && p.stan === 'czeka' && inna(p.id) !== false).map((p) => p.id),
  };
}

/* ---------- formularze i prośby: co o nich wiadomo ---------- */

/** Przerwana pomoc czeka dalej, także po 10 minutach. „Zrobione” z poleceniem: do zadania nikt jeszcze nie wrócił. */
export const prosbaCzeka = (p: { stan: string; blad?: string | null; polecenie?: string | null }) =>
  !!p.blad || p.stan === 'czeka' || p.stan === 'wygaslo' || (p.stan === 'zrobione' && !!p.polecenie);

const stany = new Map<string, boolean>();
const sluchacze = new Set<() => void>();
let wersja = 0;

/** Kafelek albo serwer powiedział, czy ten formularz (ta prośba) jeszcze czeka. */
export function zglosStan(id: string, czeka: boolean) {
  if (stany.get(id) === czeka) return;
  stany.set(id, czeka);
  wersja++;
  for (const f of sluchacze) f();
}
export const innaCzeka = (id: string): Czeka => stany.get(id);
export const wersjaStanow = () => wersja;
export const obserwujStany = (f: () => void) => {
  sluchacze.add(f);
  return () => void sluchacze.delete(f);
};
