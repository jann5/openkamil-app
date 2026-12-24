/* Zdanie od Kamila mówi, dokąd pójść („Ustawienia › Aplikacje i poczta”): tu zamieniamy je na ekran, żeby obok zdania
   mógł stać przycisk, który tam prowadzi. Nazwy ekranów są te same co w menu, z obu słowników. */
import type { StronaUst } from './Ustawienia';
import { en } from '../i18n/en/index.ts';
import { pl } from '../i18n/pl/index.ts';

const EKRANY: [nazwa: string, strona: StronaUst][] = [pl, en]
  .flatMap((t) => [
    ...Object.entries(t.ustawienia.nav.pozycje).map(([id, p]) => [p.nazwa, id] as [string, StronaUst]),
    ...Object.entries(t.wiedzaKamila.sekcja.strony).map(([id, p]) => [p.nazwa, id] as [string, StronaUst]),
  ])
  .sort((a, b) => b[0].length - a[0].length);

const DROGA = /(?<!System )(?:Ustawie\p{L}+|Settings|Wiedz\p{L}|Knowledge)\s*[›→>]\s*/gu;
const LITERA = /[\p{L}\p{N}]/u;

/** Pierwszy ekran aplikacji, do którego odsyła zdanie. Null: zdanie nikogo nigdzie nie wysyła albo ekranu nie ma. */
export function ekranZTekstu(tekst: string | null | undefined): StronaUst | null {
  for (const m of (tekst ?? '').matchAll(DROGA)) {
    const dalej = tekst!.slice(m.index + m[0].length);
    const e = EKRANY.find(([nazwa]) => dalej.startsWith(nazwa) && !LITERA.test(dalej[nazwa.length] ?? ''));
    if (e) return e[1];
  }
  return null;
}

/** Nazwa ekranu z menu w języku okna (napis na przycisku). */
export function nazwaEkranu(t: typeof pl, s: StronaUst): string {
  const nazwy: Record<string, { nazwa: string } | undefined> = { ...t.ustawienia.nav.pozycje, ...t.wiedzaKamila.sekcja.strony };
  return nazwy[s]?.nazwa ?? '';
}
