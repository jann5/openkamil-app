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
  /** Tyle Kamil czekał, aż strona się zmieni. Bez tego pola (starszy Kamil) odpowiada od razu i trzeba pytać co chwilę. */
  czekal?: number;
};
/** Jak pytać o obraz: `czekaj` na zmianę na stronie (ms) i `najwyzej` tyle bajtów, ile udźwignie łącze. */
export type JakiObraz = { czekaj: number; najwyzej: number };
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

/** Połączenie padło, zanim Kamil odpowiedział: nie wiadomo, czy pytanie doszło. Można je ponowić. */
export class ZerwanePolaczenie extends BladPrzejecia {
  constructor(tekst: string) {
    super(tekst, false);
  }
}

/** Kamil odpowiedział „nie” (wtedy nie ponawiamy), czy tylko nie było jak go zapytać. */
const odmowa = (e: unknown) => e instanceof BladPrzejecia && !(e instanceof ZerwanePolaczenie);

/** Powtarza to samo pytanie, aż Kamil odpowie. Tylko dla pytań ze znakiem `raz`, których on nie wykona drugi raz. */
export async function zPonowieniem(pytaj: () => Promise<void>, o: { zyje: () => boolean; onBlad: (e: unknown) => void; coMs?: number; doMs?: number }) {
  const koniec = Date.now() + (o.doMs ?? 45_000);
  for (;;) {
    try {
      return await pytaj();
    } catch (e) {
      if (odmowa(e) || !o.zyje() || Date.now() >= koniec) throw e;
      o.onBlad(e);
      await new Promise((r) => setTimeout(r, o.coMs ?? 500));
      if (!o.zyje()) throw e;
    }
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

const NAJMNIEJ = 24 * 1024; // jak MIN_KLATKA w zdalnie.py: mniejszy obraz przestaje być czytelny
const NAJWIECEJ = 105 * 1024;
const OBRAZ_MA_ISC_MS = 500;

/** Ile bajtów obrazu udźwignie łącze. Liczy z czasu odpowiedzi: bez obrazu to sama droga, z obrazem droga i pobieranie. */
export function miernikLacza(zacznij = 48 * 1024) {
  let najwyzej = zacznij;
  let droga = Infinity;
  return {
    get najwyzej() {
      return Math.round(najwyzej);
    },
    zmierz(trwaloMs: number, k: Pick<Klatka, 'czekal' | 'obraz'>) {
      const ms = Math.max(1, trwaloMs - (k.czekal ?? 0));
      if (!k.obraz) {
        droga = droga === Infinity ? ms : Math.min(ms, droga * 1.2); // łącze bywa z czasem gorsze
        return;
      }
      const bajty = k.obraz.length * 0.75;
      if (bajty < 8 * 1024) return; // za mało, żeby coś z tego wynikało
      const pobieranie = Math.max(20, ms - (droga === Infinity ? ms / 2 : droga));
      const cel = Math.min(NAJWIECEJ, Math.max(NAJMNIEJ, (bajty / pobieranie) * OBRAZ_MA_ISC_MS));
      najwyzej = cel < najwyzej ? cel : (najwyzej + cel) / 2; // w dół od razu, w górę ostrożnie
    },
  };
}

/**
 * Ruchy idą po kolei, następny po potwierdzeniu poprzedniego. To, co w tym czasie dopisano albo przewinięto, łączymy w
 * jeden ruch: przy sekundzie opóźnienia trzydzieści ruchów kółka szłoby inaczej pół minuty.
 */
export function kolejkaRuchow(wykonaj: (r: Ruch) => Promise<void>) {
  const czeka: Ruch[] = [];
  let praca: Promise<void> | null = null;
  const pracuj = async () => {
    for (let r = czeka.shift(); r; r = czeka.shift()) await wykonaj(r);
    praca = null;
  };
  return {
    dodaj(r: Ruch) {
      const o = czeka[czeka.length - 1];
      if (r.rodzaj === 'tekst' && o?.rodzaj === 'tekst' && o.tekst.length + r.tekst.length <= NAJDLUZSZY_TEKST) o.tekst += r.tekst;
      else if (r.rodzaj === 'kolko' && o?.rodzaj === 'kolko' && Math.abs(o.dy + r.dy) <= 3000) o.dy += r.dy;
      else czeka.push({ ...r });
      praca ??= pracuj();
    },
    wyczysc: () => void (czeka.length = 0),
    /** Gotowe, gdy wszystko, co człowiek zrobił, doszło do Kamila. */
    pusta: async () => {
      while (praca) await praca;
    },
  };
}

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
