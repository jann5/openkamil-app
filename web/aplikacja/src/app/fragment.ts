/* Zaznaczony kawałek rozmowy albo pliku jako cytat do pola wpisu. Bez Reacta: testy w testy/fragment.test.ts. */

/** Dłuższy fragment skracamy w środku: Kamil ma całość w rozmowie albo w pliku, a w polu ma zostać miejsce na pytanie. */
const NAJDLUZSZY = 600;
const POCZATEK = 400;
const KONIEC = 150;

export function doCytatu(zaznaczone: string): string {
  const t = zaznaczone.replace(/\s+/g, ' ').replace(/ (?=[,;] )/g, '').trim();
  if (t.length <= NAJDLUZSZY) return t;
  const poczatek = t.slice(0, POCZATEK).replace(/\s+\S*$/, '');
  const koniec = t.slice(-KONIEC).replace(/^\S*\s+/, '');
  return `${poczatek} (…) ${koniec}`;
}
