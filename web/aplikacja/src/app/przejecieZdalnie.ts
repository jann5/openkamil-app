/* Przejęta przeglądarka Kamila, gdy Kamil działa na serwerze (zdalnie.py): co przychodzi i co wysyłamy. Bez Reacta. */

import { pasujeDo } from '../ui/szukanie.ts';

export type OpcjaListy = { nr: number; tekst: string; grupa?: string; nie?: boolean; jest?: boolean };
/** Rozwijana lista na stronie. `opcje: null`: bez zmian od poprzedniego obrazu. `dalej`: bardzo długa, idzie po kawałku. */
export type ListaStrony = { id: string; typ: 'lista'; tekst: string; opcje: OpcjaListy[] | null; od: number; dalej: number | null };
export type OkienkoStrony = { id: string; typ: string; tekst: string; domyslny: string; strona: string };

/** Obraz karty Kamila. `obraz` (JPEG w base64) jest tylko wtedy, gdy się zmienił. */
export type Klatka = {
  nr: number;
  tytul: string;
  opis: string;
  barwa?: string | null;
  okienko?: OkienkoStrony | ListaStrony;
  strona?: string;
  /** „Pokaż Kamilowi”: ile kroków już zapisał. */
  krokow?: number;
  skrot?: string;
  obraz?: string;
  szerokosc?: number;
  wysokosc?: number;
};
export type Ruch =
  | { rodzaj: 'klik'; x: number; y: number }
  | { rodzaj: 'kolko'; x: number; y: number; dy: number }
  | { rodzaj: 'tekst'; tekst: string }
  | { rodzaj: 'klawisz'; klawisz: string; shift: boolean }
  | { rodzaj: 'okienko'; okienko: string; ok: boolean; tekst: string };

/** Przejęcia nie ma co ponawiać (`koniec`) albo tylko ten jeden krok nie wyszedł. */
export class BladPrzejecia extends Error {
  koniec: boolean;
  constructor(tekst: string, koniec: boolean) {
    super(tekst);
    this.koniec = koniec;
    this.name = 'BladApi'; // zdanie dla człowieka, od Kamila już w języku tej strony (trescBledu)
  }
}

/** Ta sama lista co KLAWISZE w na_zywo.py, bez Escape: on zamyka okienko z podglądem. */
export const KLAWISZE = ['Enter', 'Tab', 'Backspace', 'Delete', 'ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown', 'Home', 'End', 'PageUp', 'PageDown'];
export const NAJDLUZSZY_TEKST = 2000;

/** Bilet z adresu podglądu, który Kamil podaje w prośbie. */
export const biletZAdresu = (adres: string | null | undefined) => adres?.match(/\/na-zywo\/([A-Za-z0-9_-]{20,64})$/)?.[1] ?? null;

/** Bilet z linku na karcie w Slacku, Teams albo mailu (`#przejmij=…`; część po # nie trafia na żaden serwer). */
export const biletZHasza = (hasz: string) => hasz.match(/^#przejmij=([A-Za-z0-9_-]{20,64})$/)?.[1] ?? null;

/** Odmowa z Kamila jest osobnym polem, żeby okno wiedziało, czy próbować dalej. */
export function odpowiedzOkna<T>(o: Record<string, unknown>): T {
  const s = o.stan_okna as { koniec?: boolean; tekst?: string } | undefined;
  if (s) throw new BladPrzejecia(String(s.tekst ?? ''), s.koniec === true);
  return o as T;
}

export const czyLista = (o: OkienkoStrony | ListaStrony): o is ListaStrony => o.typ === 'lista';

/** Pozycje pasujące do szukania, w kolejności ze strony, zebrane pod nazwami grup. */
export function grupyListy(opcje: OpcjaListy[], szukane: string) {
  const grupy: { nazwa?: string; opcje: OpcjaListy[] }[] = [];
  for (const o of opcje) {
    if (!pasujeDo(`${o.grupa ?? ''} ${o.tekst}`, szukane)) continue;
    const g = grupy[grupy.length - 1];
    if (g && g.nazwa === o.grupa) g.opcje.push(o);
    else grupy.push({ nazwa: o.grupa, opcje: [o] });
  }
  return grupy;
}

const ulamek = (n: number) => Math.min(1, Math.max(0, n));
/** Miejsce na obrazie jako część jego szerokości i wysokości: obraz bywa pomniejszony. */
export const miejsce = (p: { clientX: number; clientY: number }, r: { left: number; top: number; width: number; height: number }) => ({
  x: ulamek((p.clientX - r.left) / (r.width || 1)),
  y: ulamek((p.clientY - r.top) / (r.height || 1)),
});

/** Wpisywane litery idą po kilka naraz, a klik i klawisz zawsze po nich. */
export function zbierajLitery(wyslij: (r: Ruch) => void, czekajMs = 60) {
  let bufor = '';
  let zegar: ReturnType<typeof setTimeout> | undefined;
  const oproznij = () => {
    clearTimeout(zegar);
    for (; bufor; bufor = bufor.slice(NAJDLUZSZY_TEKST)) wyslij({ rodzaj: 'tekst', tekst: bufor.slice(0, NAJDLUZSZY_TEKST) });
  };
  return {
    litera: (z: string) => {
      bufor += z;
      clearTimeout(zegar);
      zegar = setTimeout(oproznij, czekajMs);
    },
    ruch: (r: Ruch) => {
      oproznij();
      wyslij(r);
    },
    oproznij,
  };
}
