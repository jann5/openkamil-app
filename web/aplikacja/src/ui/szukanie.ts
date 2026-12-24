/*
 * Jedno dopasowanie dla wszystkich pól szukania: wielkość liter i polskie znaki nie mają znaczenia, a słowa mogą stać
 * w dowolnej kolejności („faktura gdynia” znajdzie „Gdynia, faktura 12”). Puste pole pasuje do wszystkiego.
 */

/** Tekst do porównania: małe litery bez ogonków. Ma tyle samo znaków co oryginał, więc miejsce trafienia się zgadza. */
export const bezZnakow = (t: string) =>
  Array.from(t, (z) => {
    const p = z.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace('\u0142', 'l');
    return p.length === z.length ? p : z;
  }).join('');

const slowa = (szukane: string) => bezZnakow(szukane).split(/\s+/).filter(Boolean);

export function pasujeDo(tekst: string, szukane: string): boolean {
  const t = bezZnakow(tekst);
  return slowa(szukane).every((s) => t.includes(s));
}

/** Gdzie w tekście jest szukane: całość, a gdy słowa stoją osobno, pierwsze z nich. Brak: -1. */
export function miejsce(tekst: string, szukane: string): number {
  const t = bezZnakow(tekst);
  const calosc = t.indexOf(bezZnakow(szukane.trim()));
  if (calosc >= 0) return calosc;
  const gdzie = slowa(szukane).map((s) => t.indexOf(s)).filter((i) => i >= 0);
  return gdzie.length ? Math.min(...gdzie) : -1;
}
