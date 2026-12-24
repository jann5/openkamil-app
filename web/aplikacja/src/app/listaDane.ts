/* „Listy” (Listy.tsx): jak pokazać wartość z listy w tabeli i w polu formularza. Bez Reacta, z testami. */
import type { KolumnaListy, PoleListy } from '../onboarding/apiAi.ts';
import { LOKALIZACJA, T } from '../i18n/index.ts';

const t = T.listy;
/** Znak ułamka w języku okna: przecinek po polsku, kropka po angielsku. */
const ULAMEK = LOKALIZACJA.startsWith('pl') ? ',' : '.'; // i18n-pomin: kod języka, nie tekst

/** Liczba z serwera („1230.5”) tak, jak czyta ją człowiek. Długich liczb (numery kont) nie zaokrąglamy. */
function liczba(v: string, kwota: boolean): string {
  if (v.replace(/\D/g, '').length > 15) return v.replace('.', ULAMEK);
  return Number(v).toLocaleString(LOKALIZACJA, { minimumFractionDigits: kwota ? 2 : 0, maximumFractionDigits: 12, useGrouping: true });
}

/** Wartość w tabeli. Puste pole to pusty tekst. */
export function pokazPole(k: KolumnaListy, v: PoleListy | undefined): string {
  if (v === null || v === undefined || v === '') return '';
  if (typeof v === 'boolean') return v ? t.tak : t.nie;
  if (k.typ === 'liczba' || k.typ === 'kwota') return liczba(v, k.typ === 'kwota');
  if (k.typ === 'data') {
    const [r, m, d] = v.split('-').map(Number);
    return d ? new Date(r, m - 1, d).toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'short', year: 'numeric' }) : v;
  }
  return v;
}

/** Wartość w polu formularza: zawsze tekst („tak”/„nie” dla przełączanych). */
export function doPola(k: KolumnaListy, v: PoleListy | undefined): string {
  if (v === null || v === undefined) return '';
  if (typeof v === 'boolean') return v ? 'tak' : 'nie';
  return k.typ === 'liczba' || k.typ === 'kwota' ? v.replace('.', ULAMEK) : v;
}

/** Tylko pola, które człowiek naprawdę zmienił, i to, co było w nich, gdy otworzył okno. */
export function zmienione(kolumny: KolumnaListy[], przed: Record<string, PoleListy>, pola: Record<string, string>): { pola: Record<string, PoleListy>; bylo: Record<string, PoleListy> } {
  const wynik = { pola: {} as Record<string, PoleListy>, bylo: {} as Record<string, PoleListy> };
  for (const k of kolumny) {
    const teraz = pola[k.nazwa] ?? '';
    if (teraz === doPola(k, przed[k.nazwa])) continue;
    wynik.pola[k.nazwa] = teraz.trim() ? teraz : null;
    wynik.bylo[k.nazwa] = przed[k.nazwa] ?? null;
  }
  return wynik;
}

export type Kolejnosc = { kolumna: string; malejaco: boolean } | null;
/** Kliknięcie w nagłówek: rosnąco, malejąco, z powrotem najnowsze na górze. */
export function poNaglowku(teraz: Kolejnosc, kolumna: string): Kolejnosc {
  if (teraz?.kolumna !== kolumna) return { kolumna, malejaco: false };
  return teraz.malejaco ? null : { kolumna, malejaco: true };
}
