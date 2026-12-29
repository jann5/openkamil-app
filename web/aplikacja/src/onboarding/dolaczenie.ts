/*
 * Zaproszenie od kolegi: /start/?dolacz=<team_id>&zespol=<nazwa>. Człowiek po drodze pobiera i uruchamia aplikację,
 * więc strona pamięta je w przeglądarce, a „Otwórz aplikację” niesie je dalej do okna aplikacji (desktop/zaproszenie.js).
 * Samo zaproszenie niczego nie łączy: podpowiada zespół, a „Dołącz” i „Zezwól” klika człowiek.
 */
import { mostAplikacji } from './gdzie.ts';
export type Dolaczenie = { zespol: string; nazwa: string };

const KLUCZ = 'ok-dolacz';
const ZESPOL_SLACKA = /^[TE][A-Z0-9]{2,20}$/;
/** Otwiera okno aplikacji OpenKamil. */
const OTWORZ = 'openkamil://otworz';

type Most = { zaproszenie?: { odbierz: () => Promise<unknown>; na: (f: () => void) => () => void } };
const most = () => mostAplikacji<Most>()?.zaproszenie;

/** Zaproszenie z niepewnego źródła (adres, pamięć przeglądarki, aplikacja) albo null. */
export function poprawne(d: unknown): Dolaczenie | null {
  const { zespol, nazwa } = (d ?? {}) as Partial<Dolaczenie>;
  if (typeof zespol !== 'string' || !ZESPOL_SLACKA.test(zespol)) return null;
  return { zespol, nazwa: typeof nazwa === 'string' ? nazwa.trim().slice(0, 80) : '' };
}

function zapamietaj(d: Dolaczenie) {
  try {
    localStorage.setItem(KLUCZ, JSON.stringify(d));
  } catch {
    /* zablokowana pamięć przeglądarki: zaproszenie działa do zamknięcia strony */
  }
}

export function czytajDolaczenie(): Dolaczenie | null {
  const q = new URLSearchParams(location.search);
  const z = poprawne({ zespol: q.get('dolacz'), nazwa: q.get('zespol') ?? '' });
  if (z) {
    zapamietaj(z);
    return z;
  }
  try {
    return poprawne(JSON.parse(localStorage.getItem(KLUCZ) || 'null'));
  } catch {
    return null;
  }
}

export function zapomnijDolaczenie() {
  try {
    localStorage.removeItem(KLUCZ);
  } catch {
    /* nic */
  }
}

/** „Otwórz aplikację OpenKamil”, z zaproszeniem, jeśli człowiek z nim przyszedł. */
export function adresAplikacji(d: Dolaczenie | null = czytajDolaczenie()): string {
  return d ? `${OTWORZ}?${new URLSearchParams({ dolacz: d.zespol, ...(d.nazwa ? { zespol: d.nazwa } : {}) })}` : OTWORZ;
}

/** Zaproszenie, z którym strona otworzyła aplikację (raz). Poza aplikacją i bez zaproszenia: null. */
export async function odbierzZaproszenie(): Promise<Dolaczenie | null> {
  const d = poprawne(await most()?.odbierz().catch(() => null));
  if (d) zapamietaj(d);
  return d;
}

/** Strona otworzyła działającą już aplikację z zaproszeniem. Zwraca funkcję, która wyłącza nasłuch. */
export const naZaproszenie = (f: () => void): (() => void) => most()?.na(f) ?? (() => {});
