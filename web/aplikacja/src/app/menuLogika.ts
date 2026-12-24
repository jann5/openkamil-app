/* Układ menu elementu: co widać od razu, co idzie do „Więcej”. Bez Reacta: testy w testy/menuLogika.test.ts. */
import type { ReactNode } from 'react';

export type PozycjaMenu = {
  id: string;
  nazwa: string;
  ikona?: ReactNode;
  opis?: string;
  wybrane?: boolean;
  /** Usuwanie: na czerwono i zawsze na samym dole. */
  niebezpieczne?: boolean;
  /** Rzadziej potrzebne: od razu do „Więcej”. */
  wiecej?: boolean;
  onClick?: () => void;
  podmenu?: ListaMenu;
};
/** `'-'` to linia między grupami. `false` i `null` pomijamy, więc warunek można wpisać wprost na liście. */
export type ListaMenu = readonly (PozycjaMenu | '-' | false | null | undefined)[];
export type UlozoneMenu = (PozycjaMenu | '-')[];

export const WIDOCZNYCH = 8;
export const ID_WIECEJ = 'wiecej';

const jestPozycja = (x: ListaMenu[number]): x is PozycjaMenu => !!x && x !== '-';
/** Pozycja, która niczego nie robi (także puste podmenu), nie ma prawa się pokazać. */
const dziala = (p: PozycjaMenu): boolean => !!p.onClick || !!p.podmenu?.some((x) => jestPozycja(x) && dziala(x));

/** Bez linii na początku, na końcu i dwóch obok siebie. */
function bezZbednychLinii(lista: UlozoneMenu): UlozoneMenu {
  const w: UlozoneMenu = [];
  for (const x of lista) if (x !== '-' || (w.length && w[w.length - 1] !== '-')) w.push(x);
  if (w[w.length - 1] === '-') w.pop();
  return w;
}

export function ulozMenu(lista: ListaMenu, nazwaWiecej: string, widocznych = WIDOCZNYCH): UlozoneMenu {
  const zywe = lista.filter((x): x is PozycjaMenu | '-' => x === '-' || (jestPozycja(x) && dziala(x)));
  const grozne = zywe.filter((x) => x !== '-' && x.niebezpieczne);
  const zwykle = zywe.filter((x) => x === '-' || !x.niebezpieczne);
  const pozycji = zwykle.filter(jestPozycja);
  const odlozone = pozycji.filter((p) => p.wiecej);
  let ukryte = new Set<PozycjaMenu>(odlozone.length > 1 ? odlozone : []);
  const miejsca = widocznych - grozne.length;
  if (pozycji.length - ukryte.size + (ukryte.size ? 1 : 0) > miejsca) {
    // „Więcej” też zajmuje wiersz. Najpierw znikają rzadsze, potem te z końca listy.
    const kolejno = [...pozycji.filter((p) => !p.wiecej), ...odlozone];
    ukryte = new Set(kolejno.slice(Math.max(0, miejsca - 1)));
    for (const p of odlozone.length > 1 ? odlozone : []) ukryte.add(p);
  }
  const reszta = bezZbednychLinii(zwykle.filter((x) => x === '-' || ukryte.has(x)));
  return bezZbednychLinii([
    ...zwykle.filter((x) => x === '-' || !ukryte.has(x)),
    ...(ukryte.size ? (['-', { id: ID_WIECEJ, nazwa: nazwaWiecej, podmenu: reszta }] as UlozoneMenu) : []),
    '-',
    ...grozne,
  ]);
}

/** Otwarte podmenu po ścieżce identyfikatorów. Gdy pozycja zniknęła w trakcie, wracamy do listy głównej. */
export function wejdz(menu: UlozoneMenu, sciezka: readonly string[]): { tytul?: string; lista: UlozoneMenu } {
  let lista = menu;
  let tytul: string | undefined;
  for (const id of sciezka) {
    const p = lista.find((x): x is PozycjaMenu => x !== '-' && x.id === id);
    if (!p?.podmenu) return { lista: menu };
    tytul = p.nazwa;
    lista = bezZbednychLinii(p.podmenu.filter((x): x is PozycjaMenu | '-' => x === '-' || (jestPozycja(x) && dziala(x))));
  }
  return { tytul, lista };
}

type Prostokat = { left: number; top: number; right: number; bottom: number };
export type Kotwica = { x: number; y: number } | Prostokat;

/** Menu przy kursorze albo pod przyciskiem; gdy brakuje miejsca, nad nim. Zawsze całe w oknie. */
export function polozenie(k: Kotwica, menu: { w: number; h: number }, okno: { w: number; h: number }, margines = 8): { left: number; top: number } {
  const p: Prostokat = 'x' in k ? { left: k.x, right: k.x, top: k.y, bottom: k.y } : { left: k.left - 8, right: k.right, top: k.top - 4, bottom: k.bottom + 4 };
  const dol = p.bottom + menu.h + margines <= okno.h;
  const gora = p.top - menu.h >= margines;
  const top = dol ? p.bottom : gora ? p.top - menu.h : okno.h - margines - menu.h;
  return { left: Math.max(margines, Math.min(p.left, okno.w - margines - menu.w)), top: Math.max(margines, top) };
}
