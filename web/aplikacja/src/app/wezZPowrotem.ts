/*
 * Wiadomość wzięta z powrotem do pola: wysłana („Popraw” pod dymkiem) albo jeszcze czekająca w kolejce. Tu też kolejka,
 * której Kamil nie zdążył przeczytać przed zamknięciem aplikacji: wraca do pola swojej rozmowy, a wysyła ją człowiek.
 * Bez Reacta: testy w testy/.
 */
import type { PlikZlecenia } from './plikiZlecenia.ts';

export type Czeka = { tekst: string; pliki?: PlikZlecenia[]; narzedzia?: string[] };
export const KLUCZ_KOLEJKI = 'ok-kolejka';

/**
 * Pliki, które da się dołączyć drugi raz: takie, które okno jeszcze trzyma, i takie, które leżą już u Kamila przy tej
 * rozmowie. `brak`: po tych została sama nazwa, więc trzeba je dodać jeszcze raz.
 */
export function plikiZPowrotem(pliki: PlikZlecenia[] | undefined): { pliki: PlikZlecenia[]; brak: string[] } {
  const sa = (pliki ?? []).filter((p) => p.plik || p.klucz);
  return { pliki: sa, brak: (pliki ?? []).filter((p) => !sa.includes(p)).map((p) => p.nazwa) };
}

/** Dokłada pliki do tych w polu: bez drugiego takiego samego i nie więcej niż `limit`. */
export function dolozPliki(obecne: PlikZlecenia[], nowe: PlikZlecenia[], limit: number): { pliki: PlikZlecenia[]; ponad: boolean } {
  const inne = nowe.filter((n) => !obecne.some((o) => (n.plik ? o.plik === n.plik : !!n.klucz && o.klucz === n.klucz)));
  return { pliki: [...obecne, ...inne].slice(0, limit), ponad: obecne.length + inne.length > limit };
}

/** Kolejki wszystkich rozmów jako zapis. Treści plików z komputera nie da się zapisać, zostaje nazwa. Pusty napis: nic nie czeka. */
export function kolejkiDoZapisu(rozmowy: { id: string; kolejka?: Czeka[] }[]): string {
  const l = rozmowy.filter((r) => r.kolejka?.length).map((r) => [r.id, r.kolejka!.map((k) => ({ ...k, pliki: k.pliki?.map(({ nazwa, rozmiar, klucz }) => ({ nazwa, rozmiar, klucz })) }))]);
  return l.length ? JSON.stringify(l) : '';
}

const czeka = (x: unknown): x is Czeka => !!x && typeof (x as Czeka).tekst === 'string';

/** Odczytuje zapis kolejek. Zepsuty zapis to po prostu pusta kolejka. */
export function kolejkiZZapisu(zapis: string | null): [string, Czeka[]][] {
  try {
    const v: unknown = JSON.parse(zapis || '[]');
    if (!Array.isArray(v)) return [];
    return v.flatMap((w): [string, Czeka[]][] => (Array.isArray(w) && typeof w[0] === 'string' && Array.isArray(w[1]) ? [[w[0], w[1].filter(czeka)]] : []));
  } catch {
    return [];
  }
}
