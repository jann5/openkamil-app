/*
 * Pliki dołączone do zlecenia w oknie aplikacji. Przed zleceniem każdy plik idzie na serwer Kamila do katalogu zlecenia
 * (ta sama droga co pliki z wątku w Slacku), więc Kamil czyta prawdziwą treść, a nie tylko nazwę.
 * Bez zależności od Reacta i przeglądarki: testy w testy/ uruchamia `npm test` (node --test).
 */
import { T } from '../i18n/index.ts';

/** Plik przy zleceniu: nazwa i rozmiar do pokazania, a w oknie aplikacji także sam plik do wysłania Kamilowi albo klucz pliku, który już u niego leży. `zadanie`: to plik stałego zadania o tym numerze („Uruchom teraz”). */
export type PlikZlecenia = { nazwa: string; rozmiar: number; plik?: File; klucz?: string; zadanie?: string };

/** Obrazy, które serwer umie pokazać (to samo co `obrazy.OBRAZY`). */
export const toObraz = (nazwa: string) => /\.(png|jpe?g|webp|gif|hei[cf])$/i.test(nazwa);

/** Do wiadomości i pamięci zlecenia idzie tylko nazwa i rozmiar (bez treści pliku), a przy pliku, który już leży u Kamila, także jego klucz. */
export const bezTresci = (pliki?: PlikZlecenia[]): PlikZlecenia[] | undefined => pliki?.map(({ nazwa, rozmiar, plik, klucz }) => (klucz && !plik ? { nazwa, rozmiar, klucz } : { nazwa, rozmiar }));

/**
 * Wysyła pliki zlecenia na serwer po kolei. Zwraca uwagi po ludzku dla plików, których Kamil nie dostał
 * (np. „Plik film.mov ma ponad 100 MB…”); te pliki pomija, a zlecenie idzie dalej z resztą.
 */
export async function wyslijPliki(
  zlecenie: string,
  pliki: PlikZlecenia[] | undefined,
  dolacz: (zlecenie: string, plik: File) => Promise<unknown>,
  /** Plik `ktory` już leży na komputerze, pod tym kluczem: od tej chwili da się go otworzyć z rozmowy. */
  dotarl?: (ktory: number, klucz: string) => void,
  /** Treść pliku, który leży już na komputerze (z „Plików” albo z wcześniejszej wiadomości): idzie do zlecenia tak jak nowy. */
  tresc?: (klucz: string, nazwa: string) => Promise<File>,
  /** Plik stałego zadania: serwer sam kopiuje go do zlecenia. */
  zZadania?: (zlecenie: string, zadanie: string, nazwa: string) => Promise<unknown>,
): Promise<string[]> {
  const uwagi: string[] = [];
  for (const [i, p] of (pliki ?? []).entries()) {
    try {
      if (p.zadanie && zZadania) {
        const w = (await zZadania(zlecenie, p.zadanie, p.nazwa)) as { klucz?: string | null } | undefined;
        if (w?.klucz) dotarl?.(i, w.klucz);
        continue;
      }
      const plik = p.plik ?? (p.klucz && tresc ? await tresc(p.klucz, p.nazwa) : undefined);
      if (!plik) continue;
      const w = (await dolacz(zlecenie, plik)) as { klucz?: string | null } | undefined;
      if (w?.klucz) dotarl?.(i, w.klucz);
    } catch (e) {
      const powod = e instanceof Error && e.message ? e.message : T.pliki.nieWyslano(p.nazwa);
      uwagi.push(powod.includes(p.nazwa) ? powod : `${p.nazwa}: ${powod}`);
    }
  }
  return uwagi;
}

/** Uwagi o pominiętych plikach pod odpowiedzią Kamila, tak jak w Slacku („Uwaga: …”). */
export const zUwagami = (tekst: string, uwagi: string[]) => (uwagi.length ? `${tekst}\n\n${uwagi.map((u) => T.pliki.uwaga(u)).join('\n')}` : tekst);

/* ---------- Ekran „Pliki” w prawdziwej aplikacji: tylko pliki z dysku, bez przykładów ---------- */

/** Plik zlecenia na komputerze, tak jak podaje go serwer (GET /ai/pliki). */
export type PlikDysku = { klucz: string; nazwa: string; rozmiar: number; zmieniono: number; od: 'kamil' | 'ty'; zlecenie: string | null; zachowany?: boolean; zniknie?: number | null; folder?: string };
/** Wiersz ekranu „Pliki”. */
export type WpisPliku = { klucz: string; nazwa: string; rozmiar: number; skad: string; kiedy: string; od: 'kamil' | 'ty'; zlecenie?: string; zachowany?: boolean; znika?: number; folder?: string };
/** Zlecenie z okna aplikacji, jakie zna ten ekran: tytuł i klucze plików, które Kamil w nim oddał. */
export type ZlecenieZPlikami = { id: string; tytul: string; klucze: string[] };

/** Podpowiedź na pustym ekranie „Pliki”. */
export const PUSTE_PLIKI = T.pliki.puste;

const dwie = (n: number) => String(n).padStart(2, '0');

/** „dziś, 14:05”, „wczoraj”, „3 grudnia”, a z innego roku „3 grudnia 2025”. */
export function kiedy(sekundy: number, teraz: Date = new Date()): string {
  const d = new Date(sekundy * 1000);
  const dzien = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const roznica = Math.round((dzien(teraz) - dzien(d)) / 86_400_000);
  if (roznica === 0) return T.pliki.dzis(`${dwie(d.getHours())}:${dwie(d.getMinutes())}`);
  if (roznica === 1) return T.pliki.wczoraj;
  return T.pliki.data(d.getDate(), T.pliki.miesiace[d.getMonth()], d.getFullYear() === teraz.getFullYear() ? '' : String(d.getFullYear()));
}

/** Od tylu dni przed zniknięciem pliku ekran o tym mówi. */
export const NIEDLUGO_DNI = 7;

/** Pliki z dysku jako wiersze ekranu „Pliki”: przy pliku jest tytuł zlecenia, gdy to zlecenie jest otwarte w aplikacji. */
export function doBiblioteki(dysk: PlikDysku[], zlecenia: ZlecenieZPlikami[], teraz: Date = new Date()): WpisPliku[] {
  const poId = new Map(zlecenia.map((z) => [z.id, z]));
  const poKluczu = new Map(zlecenia.flatMap((z) => z.klucze.map((k) => [k, z] as const)));
  return dysk.map((p) => {
    const z = (p.zlecenie ? poId.get(p.zlecenie) : undefined) ?? poKluczu.get(p.klucz);
    const znika = p.zniknie ? dniDo(p.zniknie, teraz) : undefined;
    return {
      klucz: p.klucz,
      nazwa: p.nazwa,
      rozmiar: p.rozmiar,
      skad: z?.tytul ?? (p.od === 'kamil' ? T.pliki.zrobilKamil : T.pliki.dolaczone),
      kiedy: kiedy(p.zmieniono, teraz),
      od: p.od,
      zlecenie: z?.id,
      zachowany: !!p.zachowany,
      znika: znika !== undefined && znika <= NIEDLUGO_DNI ? znika : undefined,
      ...(p.folder ? { folder: p.folder } : {}),
    };
  });
}

/* ---------- filtry w Plikach ---------- */

/** „znikna”: pliki, które niedługo znikną same. „usuniete”: ostatnio usunięte, osobna lista z serwera (tylko w oknie aplikacji). */
export type FiltrPlikow = 'wszystkie' | 'kamil' | 'ty' | 'arkusze' | 'dokumenty' | 'pdf' | 'obrazy' | 'znikna' | 'usuniete' | `folder:${string}`;
export const FILTRY_PLIKOW: FiltrPlikow[] = ['wszystkie', 'kamil', 'ty', 'arkusze', 'dokumenty', 'pdf', 'obrazy', 'znikna'];

/** Folder wybrany w panelu Plików; pusty, gdy wybrany jest zwykły filtr. */
export const folderFiltra = (f: FiltrPlikow) => (f.startsWith('folder:') ? f.slice('folder:'.length) : '');

const rozszerzenie = (n: string) => n.split('.').pop()?.toLowerCase() ?? '';

/** Czy plik pasuje do filtra w Plikach. */
export function pasujeDoFiltra(p: { nazwa: string; od: 'kamil' | 'ty'; znika?: number; folder?: string }, f: FiltrPlikow): boolean {
  const folder = folderFiltra(f);
  if (folder) return p.folder === folder;
  const e = rozszerzenie(p.nazwa);
  if (f === 'kamil' || f === 'ty') return p.od === f;
  if (f === 'arkusze') return ['xls', 'xlsx', 'csv'].includes(e);
  if (f === 'dokumenty') return ['doc', 'docx', 'txt', 'md'].includes(e);
  if (f === 'pdf') return e === 'pdf';
  if (f === 'obrazy') return toObraz(p.nazwa);
  if (f === 'znikna') return p.znika !== undefined;
  if (f === 'usuniete') return false;
  return true;
}

/**
 * Filtry do pokazania w panelu Plików, z liczbą plików. „Wszystkie” jest zawsze; inne tylko wtedy, gdy coś w nich jest
 * (albo są właśnie wybrane). Liczba tylko, gdy jest większa od zera (słowniczek: bez „0”).
 */
export function widoczneFiltry(pliki: { nazwa: string; od: 'kamil' | 'ty'; znika?: number }[], wybrany: FiltrPlikow, usunietych = 0): { id: FiltrPlikow; ile: number | null }[] {
  return [...FILTRY_PLIKOW.map((id) => ({ id, ile: pliki.filter((p) => pasujeDoFiltra(p, id)).length })), { id: 'usuniete' as const, ile: usunietych }]
    .filter((f) => f.id === 'wszystkie' || f.ile > 0 || f.id === wybrany)
    .map((f) => ({ id: f.id, ile: f.ile > 0 ? f.ile : null }));
}

/* ---------- foldery ---------- */

export type FolderPlikow = { nazwa: string; ile: number };
/** Tyle znaków przyjmuje serwer (`pliki_foldery.MAX_NAZWA`). */
export const MAX_NAZWA_FOLDERU = 60;

/** Foldery z liczbą plików, alfabetycznie. Folder jest tam, gdzie jest w nim plik. */
export function folderyPlikow(pliki: { folder?: string }[], jezyk = 'pl'): FolderPlikow[] {
  const ile = new Map<string, number>();
  for (const { folder } of pliki) if (folder) ile.set(folder, (ile.get(folder) ?? 0) + 1);
  return [...ile].map(([nazwa, n]) => ({ nazwa, ile: n })).sort((a, b) => a.nazwa.localeCompare(b.nazwa, jezyk, { numeric: true }));
}

/** Nazwa wpisana przez człowieka: bez zbędnych odstępów, a gdy taki folder już jest (także inną wielkością liter), to właśnie on. */
export function nazwaFolderu(tekst: string, foldery: FolderPlikow[]): string {
  const n = tekst.trim().replace(/\s+/g, ' ');
  return foldery.find((f) => f.nazwa.toLowerCase() === n.toLowerCase())?.nazwa ?? n;
}

/* ---------- zaznaczanie wielu plików ---------- */

/** Zaznaczone po kliknięciu pozycji `i`. Z Shiftem dochodzi wszystko od ostatnio klikniętej, jak w folderze na komputerze. */
export function poKliknieciu(ids: string[], zaznaczone: ReadonlySet<string>, i: number, ostatnia: number | null, shift: boolean): Set<string> {
  const nowe = new Set(zaznaczone);
  if (shift && ostatnia !== null && ostatnia < ids.length) {
    for (let k = Math.min(i, ostatnia); k <= Math.max(i, ostatnia); k++) nowe.add(ids[k]);
    return nowe;
  }
  if (!nowe.delete(ids[i])) nowe.add(ids[i]);
  return nowe;
}

/** Za ile dni plik zniknie z ostatnio usuniętych (dziś: 0). */
export const dniDo = (sekundy: number, teraz: Date = new Date()) => Math.max(0, Math.ceil((sekundy * 1000 - teraz.getTime()) / 86_400_000));
