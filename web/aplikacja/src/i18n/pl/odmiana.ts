/** Sam rzeczownik (albo czasownik) pasujący do liczby: 1 „czekała”, 3 „czekały”, 5 „czekało”. */
export function odmiana(n: number, jeden: string, kilka: string, wiele: string): string {
  const j = Math.abs(n) % 10;
  const d = Math.abs(n) % 100;
  return n === 1 ? jeden : j >= 2 && j <= 4 && (d < 12 || d > 14) ? kilka : wiele;
}

/** Liczba z rzeczownikiem po polsku: liczba(1, 'plik', 'pliki', 'plików') → „1 plik”, 3 → „3 pliki”, 5 → „5 plików”. */
export const liczba = (n: number, jeden: string, kilka: string, wiele: string): string => `${n} ${odmiana(n, jeden, kilka, wiele)}`;

/** To samo po angielsku: one/other. */
export const count = (n: number, one: string, other: string): string => `${n} ${n === 1 ? one : other}`;

/** „a.pdf, b.pdf, c.pdf i jeszcze 4”: kilka pierwszych nazw, a o reszcie sama liczba. */
export const kilkaNazw = (nazwy: string[], reszta: (ile: number) => string, ile = 3): string =>
  nazwy.slice(0, ile).join(', ') + (nazwy.length > ile ? ` ${reszta(nazwy.length - ile)}` : '');
