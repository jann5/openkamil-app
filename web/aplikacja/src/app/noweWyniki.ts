/*
 * Wyniki, których człowiek jeszcze nie widział: Kamil skończył albo czeka na decyzję, a na ekranie była inna rozmowa
 * lub inny program. Znak w spisie zostaje do otwarcia rozmowy, także po restarcie. Bez Reacta: testy w testy/.
 */
import { bezZnacznikow } from './drobiazgi.ts';

export const KLUCZ_NOWYCH = 'ok-nowe-wyniki';
const ILE = 200;

type Magazyn = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
const magazyn = (): Magazyn | null => {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null; // magazyn zablokowany: znak działa do zamknięcia okna
  }
};

let nowe: ReadonlySet<string> | null = null;
const sluchacze = new Set<() => void>();

function wczytane(m: Magazyn | null): ReadonlySet<string> {
  try {
    const v: unknown = JSON.parse(m?.getItem(KLUCZ_NOWYCH) ?? '[]');
    return new Set(Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []);
  } catch {
    return new Set();
  }
}

/** Rozmowy z nowym wynikiem. Ten sam zbiór, dopóki nic się nie zmieni (useSyncExternalStore). */
export const noweWyniki = (m = magazyn()): ReadonlySet<string> => (nowe ??= wczytane(m));

export const obserwujNowe = (f: () => void) => {
  sluchacze.add(f);
  return () => void sluchacze.delete(f);
};

function ustaw(ids: string[], m: Magazyn | null) {
  nowe = new Set(ids);
  try {
    if (ids.length) m?.setItem(KLUCZ_NOWYCH, JSON.stringify(ids));
    else m?.removeItem(KLUCZ_NOWYCH);
  } catch {
    /* bez zapisu: znak zostaje do zamknięcia okna */
  }
  for (const f of sluchacze) f();
}

export function oznaczNowy(id: string, m = magazyn()) {
  const s = noweWyniki(m);
  if (!s.has(id)) ustaw([...s, id].slice(-ILE), m);
}
export function odczytany(id: string, m = magazyn()) {
  const s = noweWyniki(m);
  if (s.has(id)) ustaw([...s].filter((x) => x !== id), m);
}
/** „Usuń moje dane”: razem z rozmowami znikają też znaki. */
export const zapomnijNowe = (m = magazyn()) => ustaw([], m);

/** Które rozmowy właśnie przestały być „w toku”. Rozmowa widziana pierwszy raz nie jest nowym wynikiem. */
export const skonczone = (przedtem: Readonly<Record<string, string>>, teraz: readonly { id: string; status: string }[]): string[] =>
  teraz.filter((z) => przedtem[z.id] === 'w-toku' && z.status !== 'w-toku').map((z) => z.id);

/**
 * Ile rzeczy czeka na człowieka: rozmowy z pytaniem albo z nowym wynikiem i karty zgody spoza nich, których nie ma w komunikatorze.
 * Karta w policzonej rozmowie to ta sama sprawa, więc nie liczy się drugi raz.
 */
export function ileNaCiebie<R extends { id: string; archiwum?: boolean }>(rozmowy: readonly R[], czeka: (r: R) => boolean, noweIds: ReadonlySet<string>, karty: readonly number[], kartyW: (r: R) => number[]): number {
  const sprawy = rozmowy.filter((r) => !r.archiwum && (czeka(r) || noweIds.has(r.id)));
  const wSprawach = new Set(sprawy.flatMap(kartyW));
  return sprawy.length + karty.filter((k) => !wSprawach.has(k)).length;
}

/** Początek odpowiedzi do powiadomienia: jedno zdanie po drugim, bez tabel, kodu, adresów i znaczników. */
export function doPowiadomienia(tekst: string, ile = 200): string {
  const proza = tekst.replace(/```[\s\S]*?(```|$)/g, '\n').replace(/\[([^\]\n]+)\]\([^\s)]+\)/g, '$1');
  const zdania = bezZnacznikow(proza)
    .split('\n')
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('|') && !/^[-*_=]{3,}$/.test(l))
    .join(' ');
  return zdania.length > ile ? `${zdania.slice(0, ile - 1).trimEnd()}…` : zdania;
}
