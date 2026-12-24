/*
 * Niewysłany tekst z pól wpisu. Zostaje w tym oknie po zamknięciu aplikacji i po aktualizacji, więc długie zlecenie
 * pisane do połowy nie ginie. Klucz to id zlecenia albo „start” (pole nowego zlecenia). Bez Reacta: testy w testy/.
 */
export const KLUCZ_NIEWYSLANYCH = 'ok-niewyslane';
const ILE = 40;

type Magazyn = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
const magazyn = (): Magazyn | null => {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null; // magazyn zablokowany (tryb prywatny, polityka firmy)
  }
};

function wszystkie(m: Magazyn): [string, string][] {
  try {
    const v: unknown = JSON.parse(m.getItem(KLUCZ_NIEWYSLANYCH) ?? '[]');
    return Array.isArray(v) ? v.filter((x): x is [string, string] => Array.isArray(x) && typeof x[0] === 'string' && typeof x[1] === 'string') : [];
  } catch {
    return [];
  }
}

/** Tekst z tego pola. Pusty napis: człowiek go wysłał albo skasował; undefined: nic o nim nie wiemy. */
export const niewyslany = (klucz: string, m = magazyn()): string | undefined => (m ? wszystkie(m).find(([k]) => k === klucz)?.[1] : undefined);

/** Zapisuje tekst pola (także pusty, żeby stary szkic z rozmowy nie wrócił po wysłaniu). `null` zapomina pole. */
export function zapiszNiewyslany(klucz: string, tekst: string | null, m = magazyn()) {
  if (!m) return;
  const reszta = wszystkie(m).filter(([k]) => k !== klucz);
  if (tekst !== null) reszta.unshift([klucz, tekst]);
  try {
    if (reszta.length) m.setItem(KLUCZ_NIEWYSLANYCH, JSON.stringify(reszta.slice(0, ILE)));
    else m.removeItem(KLUCZ_NIEWYSLANYCH);
  } catch {
    /* bez zapisu: pole działa dalej */
  }
  poZapisie();
}

/* ---------- w których rozmowach czeka niewysłany tekst (znak w spisie) ---------- */

let czekajace: Set<string> | null = null;
const sluchacze = new Set<() => void>();
export const obserwujNiewyslane = (f: () => void) => {
  sluchacze.add(f);
  return () => void sluchacze.delete(f);
};
/** Czy w polu tej rozmowy został niewysłany tekst. Spis pyta o każdą rozmowę, więc magazyn czytamy dopiero po zapisie. */
export function czekaNiewyslany(klucz: string, m = magazyn()): boolean {
  czekajace ??= new Set((m ? wszystkie(m) : []).filter(([, t]) => t.trim()).map(([k]) => k));
  return czekajace.has(klucz);
}
function poZapisie() {
  czekajace = null;
  for (const f of sluchacze) f();
}

/**
 * Gotowe zdanie wstawiane do pola, w którym ktoś już coś pisał: jego tekst zostaje, a zdanie idzie pod nim.
 * `poprzednie`: gotowe zdanie z poprzedniego kliknięcia. Nietknięte ustępuje nowemu, bo ktoś tylko przegląda propozycje.
 */
export function wstawZdanie(obecny: string, zdanie: string, poprzednie = ''): string {
  let moj = obecny.trimEnd();
  if (moj.endsWith(zdanie.trimEnd())) return obecny;
  const stare = poprzednie.trimEnd();
  if (stare && moj.endsWith(stare)) moj = moj.slice(0, -stare.length).trimEnd();
  return moj.trim() ? `${moj}\n\n${zdanie}` : zdanie;
}
