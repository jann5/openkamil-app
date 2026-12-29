/* „Panele” (Panele.tsx): jak pokazać liczbę, datę, okres i porównanie oraz co narysować na osi. Bez Reacta, z testami.
   Raport PDF (panele_raport.py) liczy to samo po swojej stronie: zmiana tutaj idzie też tam. */
import type { DaneTabeli, KafelekPanelu, OkresPanelu, PoleTabeli } from '../onboarding/apiAi.ts';
import { LOKALIZACJA, T } from '../i18n/index.ts';

const t = T.panele;
const NBSP = '\u00a0';
const DZIEN = /^(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2}))?/;
const MIESIAC = /^(\d{4})-(\d{2})$/;
const PIERWSZY = /^\d{4}-\d{2}-01(?:[ T]00:00.*)?$/;

// --- liczby ---

const WALUTY = ['zł', 'PLN', '€', 'EUR', '$', 'USD']; // i18n-pomin: jednostki z danych

/** Ile miejsc po przecinku ma cała kolumna. Kwota ma grosze zawsze: 1 650,00 obok 1 240,50. */
export function miejsc(liczby: (number | null | undefined)[], jednostka = '', typ = ''): number {
  if (typ === 'kwota' || WALUTY.includes(jednostka)) return 2;
  const ulamki = liczby.filter((v): v is number => typeof v === 'number' && !Number.isInteger(v));
  if (!ulamki.length) return 0;
  return ulamki.every((v) => Number(v.toFixed(1)) === v) ? 1 : 2;
}

export function liczba(v: number | null | undefined, ile = 0, jednostka = ''): string {
  if (v === null || v === undefined) return t.brakDanych;
  const n = v.toLocaleString(LOKALIZACJA, { minimumFractionDigits: ile, maximumFractionDigits: ile, useGrouping: true });
  return n + (jednostka ? (jednostka === '%' ? '%' : NBSP + jednostka) : '');
}

const MNOZNIKI = [1, 2, 2.5, 3, 4, 5, 10];

/** Okrągłe wartości osi, zawsze z zerem albo pod najmniejszą liczbą. */
export function podzialka(najmniej: number, najwiecej: number, calkowite = false, ile = 4): number[] {
  const dol = Math.min(0, najmniej);
  let gora = Math.max(0, najwiecej);
  if (dol === gora) gora = 1;
  let krok = (gora - dol) / ile;
  const rzad = 10 ** Math.floor(Math.log10(krok));
  krok = rzad * MNOZNIKI.find((m) => m * rzad >= krok * 0.999)!;
  if (calkowite) krok = Math.ceil(krok); // „2,5 zlecenia” na osi nic nie znaczy
  const od = Math.floor(dol / krok + 1e-9);
  const doIlu = Math.ceil(gora / krok - 1e-9);
  return Array.from({ length: doIlu - od + 1 }, (_, i) => Number(((od + i) * krok).toFixed(10)));
}

/** Podpisy osi w jednej skali: 0, 40 tys., 80 tys., 120 tys. */
export function podpisyOsi(os: number[]): string[] {
  const gora = Math.max(...os.map(Math.abs));
  const [dziel, dopisek] = gora >= 1e6 ? [1e6, t.mln] : gora >= 1e4 ? [1e3, t.tys] : [1, ''];
  const male = os.map((v) => v / dziel);
  let ile = 0;
  while (ile < 6 && !male.every((v) => Math.abs(Number(v.toFixed(ile)) - v) < 1e-9)) ile++;
  return male.map((v) => (v ? liczba(v, ile) + dopisek : '0'));
}

// --- daty i okresy ---

export const zTekstu = (s: string) => {
  const [r, m, d = 1] = s.split('-').map(Number);
  return new Date(r, m - 1, d);
};
export const naTekst = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
export const data = (d: Date, rok = true) => d.toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'short', ...(rok && { year: 'numeric' }) });
const godzina = (d: Date) => `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`;
const wielka = (s: string) => s.slice(0, 1).toUpperCase() + s.slice(1);

/** „dziś o 7:00”, „jutro o 7:00”, „24 lis o 7:00”. */
export function chwila(iso: string, teraz = new Date()): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const g = godzina(d);
  const dni = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime() - new Date(teraz.getFullYear(), teraz.getMonth(), teraz.getDate()).getTime()) / 86_400_000);
  if (dni === 0) return t.dzis(g);
  if (dni === -1) return t.wczoraj(g);
  if (dni === 1) return t.jutro(g);
  return t.dnia(data(d, d.getFullYear() !== teraz.getFullYear()), g);
}

/** Data i miesiąc z danych tak, jak pisze człowiek, reszta bez zmian. */
export function pole(v: PoleTabeli | undefined, rok = true): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'boolean') return v ? t.tak : t.nie;
  if (typeof v === 'number') return liczba(v, miejsc([v]));
  const d = DZIEN.exec(v);
  if (d && !Number.isNaN(zTekstu(d[1]).getTime())) return data(zTekstu(d[1]), rok) + (d[2] && d[2] !== '00:00' ? `, ${d[2]}` : '');
  if (MIESIAC.test(v)) return zTekstu(v).toLocaleDateString(LOKALIZACJA, { month: 'short', year: 'numeric' });
  return v;
}

/** Podpisy wykresu: rok tylko wtedy, gdy dane przechodzą przez jego koniec, a dzień tylko wtedy, gdy coś mówi. */
export function podpisy(x: PoleTabeli[]): string[] {
  const teksty = x.filter((v): v is string => typeof v === 'string');
  const rok = new Set(teksty.filter((v) => DZIEN.test(v)).map((v) => v.slice(0, 4))).size > 1;
  // Same pierwsze dni miesięcy to zestawienie miesiąc po miesiącu, a nie dane z tych dni.
  if (teksty.length === x.length && new Set(teksty).size > 1 && teksty.every((v) => PIERWSZY.test(v)))
    return teksty.map((v) => zTekstu(v.slice(0, 7)).toLocaleDateString(LOKALIZACJA, { month: 'short', ...(rok && { year: 'numeric' }) }));
  return x.map((v) => pole(v, rok));
}

type RodzajOkresu = OkresPanelu['rodzaj'];

/** Pierwszy dzień okresu, w którym jest `d`, przesuniętego o `o` okresów. */
function poczatek(rodzaj: RodzajOkresu, d: Date, o = 0): Date {
  const [r, m, dz] = [d.getFullYear(), d.getMonth(), d.getDate()];
  if (rodzaj === 'dzien') return new Date(r, m, dz + o);
  if (rodzaj === 'tydzien') return new Date(r, m, dz - ((d.getDay() + 6) % 7) + 7 * o);
  if (rodzaj === 'miesiac') return new Date(r, m + o, 1);
  if (rodzaj === 'kwartal') return new Date(r, m - (m % 3) + 3 * o, 1);
  return new Date(r + o, 0, 1);
}

export function okresSlowem(rodzaj: RodzajOkresu, od: string): string {
  const d = zTekstu(od);
  const rok = d.getFullYear();
  if (rodzaj === 'miesiac') return wielka(d.toLocaleDateString(LOKALIZACJA, { month: 'long', year: 'numeric' }));
  if (rodzaj === 'rok') return String(rok);
  if (rodzaj === 'kwartal') return t.kwartal(Math.floor(d.getMonth() / 3) + 1, rok);
  if (rodzaj === 'dzien') return data(d);
  const ostatni = new Date(rok, d.getMonth(), d.getDate() + 6);
  return `${data(d, rok !== ostatni.getFullYear())} – ${data(ostatni)}`;
}

const ILE_OKRESOW: Record<RodzajOkresu, number> = { dzien: 14, tydzien: 12, miesiac: 13, kwartal: 9, rok: 6 };

/** Okresy do wyboru, od bieżącego wstecz. Bieżący ma puste `dzien`: jutro też będzie bieżący. */
export function okresy(o: OkresPanelu, teraz = new Date()): { dzien: string; nazwa: string }[] {
  // Dzień może się już zacząć tam, gdzie pracuje Kamil, a tu jeszcze nie: bieżący okres mówi serwer.
  const dzis = o.trwa ? zTekstu(o.od) : teraz;
  const lista = Array.from({ length: ILE_OKRESOW[o.rodzaj] }, (_, i) => {
    const od = naTekst(poczatek(o.rodzaj, dzis, -i));
    return { dzien: i ? od : '', nazwa: okresSlowem(o.rodzaj, od) };
  });
  if (!o.trwa && !lista.some((x) => x.dzien === o.od)) lista.push({ dzien: o.od, nazwa: okresSlowem(o.rodzaj, o.od) });
  return lista;
}

// --- zdania ---

/** „O 12% więcej” i „niż w listopadzie do tego dnia (55 900 zł)”. Bez pierwszej części, gdy procent nic by nie mówił. */
export function porownanie(k: Pick<KafelekPanelu, 'jednostka' | 'porownanie'>, v: number | null, przedtem: number | null): [string, string] {
  const j = k.jednostka;
  const zCzym = k.porownanie || t.poprzednio;
  const ile = liczba(przedtem, miejsc([przedtem], j), j);
  if (v === null || v < 0 || !przedtem || przedtem < 0) return ['', t.bylo(wielka(zCzym), ile)];
  if (v === przedtem) return [t.tyleSamo, t.tyleSamoCo(zCzym, ile)];
  const roznica = Math.abs(v - przedtem);
  let o: string;
  if (j === '%') {
    const r = Number(roznica.toFixed(1));
    o = liczba(r, miejsc([r])) + t.punkty;
  } else {
    const procent = (roznica / przedtem) * 100;
    o = procent < 1 ? '<1%' : liczba(Math.round(procent), 0, '%');
  }
  return [v > przedtem ? t.wiecej(o) : t.mniejO(o), t.niz(zCzym, ile)];
}

/** Dobra albo zła zmiana; null, gdy Kamil nie wie, co lepsze, albo nie ma z czym porównać. */
export function ocena(dobrze: KafelekPanelu['dobrze'], v: number | null, przedtem: number | null | undefined): 'dobrze' | 'zle' | null {
  if (!dobrze || v === null || !przedtem || przedtem < 0 || v < 0 || v === przedtem) return null;
  return v > przedtem === (dobrze === 'wiecej') ? 'dobrze' : 'zle';
}

/** Czemu te dane nie są świeże i z kiedy są. */
export function czemu(k: Pick<KafelekPanelu, 'blad' | 'kiedy'> & { dane: unknown }, teraz = new Date()): string {
  const b = k.blad;
  if (!b) return '';
  let zdanie = b.rodzaj === 'odczyt' ? b.co.trim() : b.rodzaj === 'zapytanie' ? t.blad.zapytanie : t.blad[b.rodzaj](b.co);
  if (!/[.!?…]$/.test(zdanie)) zdanie += '.';
  if (k.dane === null || k.dane === undefined) return `${zdanie} ${t.bezDanych}`;
  return k.kiedy ? `${zdanie} ${t.daneZ(chwila(k.kiedy, teraz))}` : zdanie;
}

// --- tabela ---

export type KolumnaTabeli = { nazwa: string; liczbowa: boolean; kwota: boolean };
export type Tabela = { kolumny: KolumnaTabeli[]; wiersze: string[][]; suma: string[] | null };

/** Tabela gotowa do narysowania: liczby z tyloma miejscami po przecinku, ile ma cała kolumna. */
export function tabela(d: Pick<DaneTabeli, 'kolumny' | 'wiersze' | 'suma'>, jednostka: string): Tabela {
  const suma = d.suma && Object.keys(d.suma).length ? d.suma : null;
  const opis = d.kolumny.map((k, nr) => {
    const pola = d.wiersze.map((w) => w[nr]).filter((v) => v !== null && v !== undefined);
    const znane = pola.filter((v): v is number => typeof v === 'number');
    const kwota = k.typ === 'kwota';
    const liczby = kwota || (k.typ === 'liczba' && pola.length > 0 && znane.length === pola.length);
    return { nazwa: k.nazwa, liczbowa: liczby, kwota, ile: liczby ? miejsc([...znane, suma?.[k.nazwa]], '', k.typ) : 0, jednostka: kwota && WALUTY.includes(jednostka) && !k.nazwa.includes(jednostka) ? jednostka : '' };
  });
  const jeden = (v: PoleTabeli | undefined, nr: number) => {
    if (opis[nr].kwota && (v === null || v === undefined)) return t.brakDanych;
    return opis[nr].liczbowa && typeof v === 'number' ? liczba(v, opis[nr].ile, opis[nr].jednostka) : pole(v);
  };
  const stopka = suma && opis.map((k, nr) => (k.nazwa in suma ? jeden(suma[k.nazwa], nr) : ''));
  if (stopka && !stopka[0]) stopka[0] = t.razem;
  return { kolumny: opis.map(({ nazwa, liczbowa, kwota }) => ({ nazwa, liczbowa, kwota })), wiersze: d.wiersze.map((w) => opis.map((_, nr) => jeden(w[nr], nr))), suma: stopka };
}

/** Co jest tytułem wiersza w spisie na wąskim ekranie: pierwsza kolumna, a gdy się powtarza („rozmowa”, „rozmowa”), nazwa, która rozróżnia wiersze. */
export function kolumnaTytulu(k: KolumnaTabeli[], typy: string[], wiersze: string[][]): number {
  const rozne = (nr: number) => new Set(wiersze.map((w) => w[nr])).size === wiersze.length && wiersze.every((w) => w[nr]);
  if (wiersze.length < 4 || rozne(0)) return 0; // w kilku wierszach różnić się może przypadkiem każda kolumna
  return Math.max(0, k.findIndex((x, nr) => nr > 0 && !x.liczbowa && typy[nr] !== 'data' && rozne(nr)));
}

/** Która liczba stoi po prawej, gdy tabela na wąskim ekranie zmienia się w spis: ostatnia kwota, a bez niej ostatnia liczba. */
export function glownaKolumna(k: KolumnaTabeli[]): number {
  const ostatnia = (pasuje: (x: KolumnaTabeli, nr: number) => boolean) => k.reduce((bylo, x, nr) => (nr > 0 && pasuje(x, nr) ? nr : bylo), -1);
  const kwota = ostatnia((x) => x.liczbowa && x.kwota);
  return kwota > 0 ? kwota : ostatnia((x) => x.liczbowa);
}
