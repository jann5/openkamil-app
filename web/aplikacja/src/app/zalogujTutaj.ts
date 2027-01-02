/* Kamil pracuje na innym komputerze, a człowiek loguje się na prawdziwej stronie w okienku na tym (desktop/zaloguj-tutaj.js).
   Przez ten plik idzie tylko szyfrogram: zalogowanie czyta i szyfruje aplikacja, poza tym oknem. Bez Reacta. */
import type { KanalLogowania, Powod } from './logowanieZdalnie.ts';
import { ZerwanePolaczenie } from './przejecieZdalnie.ts';

export type KluczPaczki = { pokoj: string; urz: string; bilet: string; nr: string; klucz: string };
export type Zdarzenie = { id: string; co: 'udostepnij' } | { id: string; co: 'zamkniete'; udane: boolean };
/** `window.openkamil.zalogujTutaj` z desktop/preload.js. */
export type MostTutaj = {
  otworz: (strona: string) => Promise<{ id?: string; blad?: string }>;
  paczka: (id: string, klucz: KluczPaczki) => Promise<{ klucz?: string; czesci?: string[]; blad?: 'zamkniete' | 'klucz' | 'puste' }>;
  wynik: (id: string, w: { ok: boolean; tekst?: string }) => void;
  pokaz: (id: string) => void;
  zamknij: (id: string) => void;
  na: (f: (z: Zdarzenie) => void) => () => void;
};

export type WynikUdostepnienia = { ok: true } | { ok: false; powod: Powod | 'puste' | 'zamkniete' | 'nie_doszlo' };
const PROB = 3;

/** Zerwane połączenie: to samo jeszcze raz. Kamil rozpozna powtórkę, więc zalogowanie nie dojdzie dwa razy. */
async function doSkutku<W>(co: () => Promise<W>, zyje: () => boolean): Promise<W> {
  for (let proba = 1; ; proba++) {
    try {
      return await co();
    } catch (e) {
      if (!(e instanceof ZerwanePolaczenie) || proba >= PROB || !zyje()) throw e;
    }
  }
}

/** Jedno „Udostępnij Kamilowi”: nowy klucz, zaszyfrowane zalogowanie i wysyłka w częściach. `adres`: strona, którą otworzyło okienko. */
export async function udostepnij(kanal: KanalLogowania, most: MostTutaj, id: string, bilet: string, adres: string, zyje: () => boolean = () => true): Promise<WynikUdostepnienia> {
  const ich = await doSkutku(() => kanal.klucz(bilet, adres, 'zalogowanie'), zyje);
  const p = await most.paczka(id, { ...kanal.para(), bilet, nr: ich.nr, klucz: ich.klucz });
  if (!p.klucz || !p.czesci?.length) return { ok: false, powod: p.blad === 'puste' || p.blad === 'zamkniete' ? p.blad : 'nie_doszlo' };
  const { klucz, czesci } = p;
  for (const [czesc, dane] of czesci.entries()) {
    const o = await doSkutku(() => kanal.wyslij({ bilet, nr: ich.nr, klucz, dane, czesc, czesci: czesci.length }), zyje);
    if (!o.ok) return { ok: false, powod: o.powod ?? 'nie_doszlo' };
  }
  return { ok: true };
}
