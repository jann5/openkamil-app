/* Układ wąskiego paska ikon: kolejność miejsc i to, które są ukryte. Bez Reacta: testy w testy/ukladPaska.test.ts.
   Ukryte miejsce traci tylko ikonę. Nadal działa i jest na liście pod „…”. */

export type Grupa = 'gora' | 'dol';
export type Uklad = { gora: string[]; dol: string[]; ukryte: string[] };

export const DOMYSLNY: Readonly<Uklad> = {
  gora: ['zlecenia', 'zaplanowane', 'panele', 'pliki', 'wiedza', 'okno', 'hasla'],
  dol: ['slack', 'teams', 'telegram', 'discord', 'telefon'],
  ukryte: [],
};
/** Zapis w przeglądarce, obok `ok-prefs` i `ok-panel`: zostaje po restarcie i po aktualizacji. */
export const KLUCZ_PASKA = 'ok-pasek';

const GRUPY: Grupa[] = ['gora', 'dol'];
const napisy = (x: unknown): x is string[] => Array.isArray(x) && x.every((e) => typeof e === 'string');
const bezPowtorzen = (l: string[]) => [...new Set(l)];

/** Miejsce, którego zapis nie zna (doszło w nowszej wersji), staje za swoim domyślnym sąsiadem. */
function dolozNowe(zapisane: string[], domyslne: readonly string[]): string[] {
  const w = [...zapisane];
  domyslne.forEach((id, i) => {
    if (w.includes(id)) return;
    const przed = domyslne.slice(0, i).reverse().find((x) => w.includes(x));
    w.splice(przed ? w.indexOf(przed) + 1 : 0, 0, id);
  });
  return w;
}

/** Odczyt zapisu. Uszkodzony wraca do domyślnego, a nieznane nazwy zostają (zna je nowsza wersja). */
export function czytajUklad(zapis: string | null, domyslny: Readonly<Uklad> = DOMYSLNY): Uklad {
  try {
    const z = JSON.parse(zapis ?? 'null') as Partial<Uklad> | null;
    if (z && napisy(z.gora) && napisy(z.dol) && napisy(z.ukryte)) {
      // Miejsce należy do jednej grupy, tej z tej wersji aplikacji.
      const swoje = (g: Grupa) => bezPowtorzen(z[g] as string[]).filter((id) => GRUPY.every((inna) => inna === g || !domyslny[inna].includes(id)));
      return { gora: dolozNowe(swoje('gora'), domyslny.gora), dol: dolozNowe(swoje('dol'), domyslny.dol), ukryte: bezPowtorzen(z.ukryte) };
    }
  } catch {
    /* zapis uszkodzony */
  }
  return { gora: [...domyslny.gora], dol: [...domyslny.dol], ukryte: [...domyslny.ukryte] };
}

export const ukryj = (u: Uklad, id: string): Uklad => (u.ukryte.includes(id) ? u : { ...u, ukryte: [...u.ukryte, id] });
export const pokaz = (u: Uklad, id: string): Uklad => (u.ukryte.includes(id) ? { ...u, ukryte: u.ukryte.filter((x) => x !== id) } : u);

/** Sąsiad, z którym miejsce zamieni się kolejnością: najbliższy widoczny w tej samej grupie. */
export function sasiad(u: Uklad, id: string, o: -1 | 1, naPasku: readonly string[]): string | undefined {
  const g = GRUPY.find((x) => u[x].includes(id));
  if (!g) return undefined;
  const widoczne = u[g].filter((x) => x === id || naPasku.includes(x));
  return widoczne[widoczne.indexOf(id) + o];
}

/** Wyżej (-1) albo niżej (1) o jedną ikonę, którą naprawdę widać: ukryte po drodze się nie liczą. */
export function przesun(u: Uklad, id: string, o: -1 | 1, naPasku: readonly string[]): Uklad {
  const obok = sasiad(u, id, o, naPasku);
  if (!obok) return u;
  const g: Grupa = u.gora.includes(id) ? 'gora' : 'dol';
  const bez = u[g].filter((x) => x !== id);
  bez.splice(bez.indexOf(obok) + (o > 0 ? 1 : 0), 0, id);
  return { ...u, [g]: bez };
}

/** Czy jest co przywracać. Nazwy nieznane tej wersji się nie liczą. */
export function zmieniony(u: Uklad, domyslny: Readonly<Uklad> = DOMYSLNY): boolean {
  const znane = [...domyslny.gora, ...domyslny.dol];
  return u.ukryte.some((id) => znane.includes(id)) || GRUPY.some((g) => u[g].filter((id) => znane.includes(id)).join() !== domyslny[g].join());
}

/** Kolejność z układu; miejsce spoza układu na końcu, żeby nigdy nie zginęło. */
export function ulozMiejsca<M extends { id: string }>(miejsca: readonly M[], kolejnosc: readonly string[]): M[] {
  const nr = (m: M) => (kolejnosc.includes(m.id) ? kolejnosc.indexOf(m.id) : kolejnosc.length);
  return [...miejsca].sort((a, b) => nr(a) - nr(b));
}

/** Niskie okno: które ikony zostają. Najpierw schodzą te o wyższej `waga` (najmniej potrzebne na oku), od końca.
 *  Zdjęte tylko z braku miejsca są pod „…” i wracają same, gdy okno urośnie. */
export function zmiesc(ikony: readonly { id: string; waga: number }[], miejsc: number): string[] {
  const zostaja = [...ikony];
  while (zostaja.length > Math.max(0, miejsc)) {
    const waga = Math.max(...zostaja.map((x) => x.waga));
    zostaja.splice(zostaja.map((x) => x.waga).lastIndexOf(waga), 1);
  }
  return zostaja.map((x) => x.id);
}
