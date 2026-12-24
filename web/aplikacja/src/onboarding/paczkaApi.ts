/*
 * „Pobierz moje dane”: zamówienie paczki, jej stan i odbiór. Paczkę otwiera tylko klucz tej przeglądarki, która ją zamówiła.
 * Klucz prywatny leży w IndexedDB i nie da się go wyjąć. Bez IndexedDB (okno prywatne) żyje do zamknięcia strony.
 */
import { T } from '../i18n';
import { noweKlucze, pobierzPaczke } from './paczka.mjs';
import { czytajPaczke, type Paczka } from './serwery';
import { BladSerwerow, moj, odpowiedz, pytaj } from './serweryApi';

const KLUCZ_ZYJE_MS = 24 * 3600_000; // paczka znika najpóźniej po kilku godzinach
type Wpis = { prywatny: CryptoKey; kiedy: number };
const wPamieci = new Map<string, CryptoKey>();

function zBaza<W>(tryb: IDBTransactionMode, co: (s: IDBObjectStore) => IDBRequest<W>): Promise<W | null> {
  return new Promise((ok) => {
    try {
      const o = indexedDB.open('ok-serwer', 1);
      o.onupgradeneeded = () => void o.result.createObjectStore('klucze');
      o.onerror = () => ok(null);
      o.onblocked = () => ok(null);
      o.onsuccess = () => {
        try {
          const t = o.result.transaction('klucze', tryb);
          const r = co(t.objectStore('klucze'));
          t.oncomplete = () => (o.result.close(), ok(r.result));
          t.onabort = () => (o.result.close(), ok(null));
        } catch {
          ok(null);
        }
      };
    } catch {
      ok(null);
    }
  });
}
async function zapamietajKlucz(paczka: string, prywatny: CryptoKey) {
  wPamieci.set(paczka, prywatny);
  await zBaza('readwrite', (s) => {
    const stare = s.openCursor();
    stare.onsuccess = () => {
      const c = stare.result;
      if (!c) return;
      if (Date.now() - (c.value as Wpis).kiedy > KLUCZ_ZYJE_MS) c.delete();
      c.continue();
    };
    return s.put({ prywatny, kiedy: Date.now() } satisfies Wpis, paczka);
  });
}
/** null = tę paczkę zamówiono gdzie indziej. */
export const kluczPaczki = async (paczka: string): Promise<CryptoKey | null> => wPamieci.get(paczka) ?? (await zBaza<Wpis | undefined>('readonly', (s) => s.get(paczka)))?.prywatny ?? null;

export const stanPaczki = async (id: string): Promise<Paczka | null> => {
  const p = czytajPaczke(await pytaj(`${moj(id)}/paczka`));
  if (p === undefined) throw new BladSerwerow(T.serwer.bledy.inny, -1);
  return p;
};

export async function zamowPaczke(id: string): Promise<Paczka> {
  const { prywatny, publiczny } = await noweKlucze();
  const d = (await pytaj(`${moj(id)}/paczka`, { metoda: 'POST', cialo: { klucz_publiczny: publiczny } })) as { paczka_id?: unknown } | null;
  if (typeof d?.paczka_id !== 'string') throw new BladSerwerow(T.serwer.bledy.inny, -1);
  await zapamietajKlucz(d.paczka_id, prywatny);
  return { id: d.paczka_id, stan: 'przygotowuje' };
}

/** Pobiera i otwiera całość. Uszkodzona albo ucięta paczka rzuca `ZlaPaczka`, więc plik powstaje tylko cały. */
export function odbierzPaczke(id: string, p: Extract<Paczka, { stan: 'gotowa' }>, klucz: CryptoKey, postep: (ulamek: number) => void, sygnal: AbortSignal): Promise<Blob> {
  return pobierzPaczke(
    Array.from({ length: p.czesci }, (_, i) => i + 1),
    klucz,
    // Bez limitu czasu: część ma do pół gigabajta, a łącze bywa wolne. Przerywa zamknięcie okna.
    { pobierz: (nr) => odpowiedz(`${moj(id)}/paczka/${encodeURIComponent(p.id)}/czesc/${nr}`, sygnal), postep: (b) => postep(Math.min(1, b / p.rozmiar)) },
  );
}
/** Mamy plik, więc części mogą zniknąć od razu. Gdy to nie dojdzie, znikną same. */
export const odebrana = (id: string, paczka: string) => pytaj(`${moj(id)}/paczka/${encodeURIComponent(paczka)}/pobrana`, { metoda: 'POST' }).catch(() => null);
