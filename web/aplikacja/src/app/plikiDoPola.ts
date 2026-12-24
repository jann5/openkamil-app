/*
 * Pliki, które trafiają do pola wpisu inaczej niż przez „Dodaj pliki”: wklejone (zrzut ekranu, plik skopiowany
 * w Finderze) i upuszczone gdziekolwiek w oknie, także całe foldery. Bez Reacta: testy w testy/.
 */
import { T } from '../i18n/index.ts';

/** Tyle plików mieści jedno zlecenie (to samo co `slack.MAX_PLIKOW` na serwerze). */
export const MAX_PLIKOW = 30;

const Z_PAMIECI = /^image\.\w+$/i;

/**
 * Czy wklejenie to pliki, czy zwykły tekst. Excel i Word kładą do schowka i tekst, i obrazek tego samego: wtedy liczy
 * się tekst. Plik skopiowany w Finderze ma obok siebie tylko swoją nazwę, więc wchodzi jako plik.
 */
export function wklejonePliki(pliki: { name: string; type: string }[], tekst: string): boolean {
  if (!pliki.length) return false;
  const obrazZPamieci = pliki.every((p) => p.type.startsWith('image/') && Z_PAMIECI.test(p.name));
  const t = tekst.trim();
  return !obrazZPamieci || !t || t === pliki[0].name;
}

/** Dokłada pliki do listy; plik o tej samej nazwie podmienia poprzedni, tak jak potem na komputerze Kamila. */
export function zNowymi<P extends { name: string }>(byly: P[], nowe: P[]): P[] {
  const poNazwie = new Map([...byly, ...nowe].map((p) => [p.name, p]));
  return [...poNazwie.values()];
}

/** Pliki, które podała aplikacja na komputer: upuszczone na jej ikonę albo otwarte przez „Otwórz w programie”. */
export type PlikiZZewnatrz = { pliki: { nazwa: string; dane: Uint8Array<ArrayBuffer> }[]; nieWeszly: string[]; pusto: boolean };

/** Pliki gotowe do pola i zdanie o tych, które nie weszły. */
export function plikiZZewnatrz(w: PlikiZZewnatrz): { pliki: File[]; uwaga: string | null } {
  const uwaga = w.nieWeszly.length ? T.aplikacja.pole.nieWeszly(w.nieWeszly) : w.pusto ? T.aplikacja.pole.pustyFolder : null;
  return { pliki: w.pliki.map((p) => new File([p.dane], p.nazwa)), uwaga };
}

const dwie = (n: number) => String(n).padStart(2, '0');

/** Nazwa z datą i godziną: „Wklejony tekst 2026-12-22 09.05.07.txt”. */
export function nazwaZData(slowa: string, d: Date, koncowka: string): string {
  const dzien = `${d.getFullYear()}-${dwie(d.getMonth() + 1)}-${dwie(d.getDate())}`;
  return `${slowa} ${dzien} ${dwie(d.getHours())}.${dwie(d.getMinutes())}.${dwie(d.getSeconds())}${koncowka}`;
}

/** Wklejony obrazek nazywa się zawsze „image.png”: dostaje nazwę z datą i godziną, żeby dało się go potem znaleźć. */
export function nazwaWklejonego(nazwa: string, slowa: string, d: Date): string {
  if (!Z_PAMIECI.test(nazwa)) return nazwa;
  return nazwaZData(slowa, d, nazwa.slice(nazwa.lastIndexOf('.')));
}

/** Pliki systemu i ślady otwartych dokumentów, których człowiek w folderze nie widzi. */
const ukryty = (nazwa: string) => nazwa.startsWith('.') || nazwa.startsWith('~$') || /^(thumbs\.db|desktop\.ini)$/i.test(nazwa);

type Wpis = Pick<FileSystemEntry, 'name' | 'isDirectory'>;

async function zFolderu(folder: FileSystemDirectoryEntry, zebrane: File[], limit: number): Promise<void> {
  const czytnik = folder.createReader();
  const dzieci: FileSystemEntry[] = [];
  // Przeglądarka oddaje zawartość partiami (po 100), aż do pustej.
  for (;;) {
    const partia = await new Promise<FileSystemEntry[]>((ok, blad) => czytnik.readEntries(ok, blad));
    if (!partia.length) break;
    dzieci.push(...partia);
  }
  dzieci.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  for (const w of dzieci) {
    if (zebrane.length >= limit) return;
    await zWpisu(w, zebrane, limit);
  }
}

async function zWpisu(w: Wpis, zebrane: File[], limit: number): Promise<void> {
  if (ukryty(w.name)) return;
  if (w.isDirectory) await zFolderu(w as FileSystemDirectoryEntry, zebrane, limit);
  else zebrane.push(await new Promise<File>((ok, blad) => (w as FileSystemFileEntry).file(ok, blad)));
}

/**
 * Pliki z upuszczenia albo wklejenia, z folderów także to, co w środku. Zwraca najwyżej `limit` + 1 plików: ten jeden
 * ponad limit mówi, że czegoś nie zmieścimy, a wielkiego folderu nie czytamy do końca.
 * Wpisy trzeba odczytać od razu, w trakcie zdarzenia: potem przeglądarka je zabiera.
 */
export function plikiZPrzeniesienia(dt: Pick<DataTransfer, 'items' | 'files'>, limit: number): Promise<File[]> {
  const pliki = Array.from(dt.files);
  const wpisy = Array.from(dt.items ?? [])
    .filter((i) => i.kind === 'file')
    .map((i) => i.webkitGetAsEntry?.() ?? null);
  if (!wpisy.some((w) => w?.isDirectory)) return Promise.resolve(pliki);
  return (async () => {
    const zebrane: File[] = [];
    for (const w of wpisy) if (w && zebrane.length <= limit) await zWpisu(w, zebrane, limit + 1);
    return zebrane;
  })();
}
