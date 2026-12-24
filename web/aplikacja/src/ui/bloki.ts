/*
 * Podział odpowiedzi Kamila na bloki: akapity, nagłówki, listy (także zagnieżdżone), tabele i kod. Sam tekst, bez
 * HTML-a i bez Reacta, żeby dało się to sprawdzić testem. Wygląd składa TekstKamila.tsx.
 */
export type Blok =
  | { typ: 'akapit' | 'naglowek' | 'kod'; tekst: string }
  | { typ: 'linia' }
  /** `od`: numer pierwszego punktu; null to lista z kropkami. Punkt to bloki, bo może mieć własną listę. */
  | { typ: 'lista'; od: number | null; punkty: Blok[][] }
  | { typ: 'tabela'; naglowki: string[]; wiersze: string[][]; doPrawej: boolean[] };

const PUNKT = /^(\s*)(?:[-*•]|(\d{1,4})[.)])\s+(.*)$/;
const NAGLOWEK = /^\s{0,3}#{1,6}\s+(.*?)\s*#*$/;
const LINIA = /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/;
const PLOT = /^\s*```/;
const KRESKI_TABELI = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/;
/** Sama liczba albo z krótką jednostką: „1 230,00 zł”, „12%”, „3 szt.”. */
const LICZBA = /^[-+−]?\d[\d\s.,]*(?:%|\p{Sc}|\p{L}{1,3}\.?)?$/u;

const wciecie = (l: string) => l.length - l.trimStart().length;

function komorki(l: string): string[] {
  const t = l.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '');
  return t.split(/(?<!\\)\|/).map((k) => k.trim().replace(/\\\|/g, '|'));
}

const tabelaOd = (linie: string[], i: number) =>
  linie[i].includes('|') && i + 1 < linie.length && linie[i + 1].includes('-') && linie[i + 1].includes('|') && KRESKI_TABELI.test(linie[i + 1]);

export function bloki(tekst: string): Blok[] {
  return zLinii(tekst.replace(/\r\n?/g, '\n').split('\n'));
}

function zLinii(linie: string[]): Blok[] {
  const wynik: Blok[] = [];
  let akapit: string[] = [];
  const koniecAkapitu = () => {
    if (akapit.length) wynik.push({ typ: 'akapit', tekst: akapit.join('\n') });
    akapit = [];
  };
  let i = 0;
  while (i < linie.length) {
    const l = linie[i];
    if (!l.trim()) {
      koniecAkapitu();
      i++;
      continue;
    }
    if (PLOT.test(l)) {
      koniecAkapitu();
      let j = i + 1;
      while (j < linie.length && !PLOT.test(linie[j])) j++;
      wynik.push({ typ: 'kod', tekst: linie.slice(i + 1, j).join('\n') });
      i = j + 1;
      continue;
    }
    const naglowek = l.match(NAGLOWEK);
    if (naglowek) {
      koniecAkapitu();
      wynik.push({ typ: 'naglowek', tekst: naglowek[1] });
      i++;
      continue;
    }
    if (LINIA.test(l)) {
      koniecAkapitu();
      wynik.push({ typ: 'linia' });
      i++;
      continue;
    }
    if (tabelaOd(linie, i)) {
      koniecAkapitu();
      const [tabela, dalej] = tabelaZ(linie, i);
      wynik.push(tabela);
      i = dalej;
      continue;
    }
    const punkt = l.match(PUNKT);
    // W środku akapitu listę numerowaną zaczyna tylko „1.”, żeby „do\n12. grudnia” zostało zdaniem.
    if (punkt && (!akapit.length || !punkt[2] || punkt[2] === '1')) {
      koniecAkapitu();
      const [lista, dalej] = listaZ(linie, i);
      wynik.push(lista);
      i = dalej;
      continue;
    }
    akapit.push(l);
    i++;
  }
  koniecAkapitu();
  return wynik;
}

function tabelaZ(linie: string[], i: number): [Blok, number] {
  const naglowki = komorki(linie[i]);
  const kreski = komorki(linie[i + 1]);
  const wiersze: string[][] = [];
  let j = i + 2;
  for (; j < linie.length && linie[j].includes('|'); j++) {
    const w = komorki(linie[j]);
    wiersze.push(naglowki.map((_, k) => w[k] ?? ''));
  }
  // Kwoty i liczby do prawej także wtedy, gdy model nie zaznaczył tego w kreskach.
  const doPrawej = naglowki.map((_, k) => {
    if (/^:?-+:$/.test(kreski[k] ?? '')) return !kreski[k].startsWith(':');
    const pelne = wiersze.map((w) => w[k].replace(/\*\*/g, '')).filter(Boolean);
    return pelne.length > 0 && pelne.every((x) => LICZBA.test(x));
  });
  return [{ typ: 'tabela', naglowki, wiersze, doPrawej }, j];
}

function listaZ(linie: string[], i: number): [Blok, number] {
  const pierwszy = linie[i].match(PUNKT)!;
  const poziom = pierwszy[1].length;
  const numerowana = pierwszy[2] !== undefined;
  const punkty: Blok[][] = [];
  let j = i;
  while (j < linie.length) {
    const m = linie[j].match(PUNKT);
    if (!m || (m[2] !== undefined) !== numerowana || m[1].length !== poziom) break;
    const tresc = [m[3]];
    j++;
    // Dalszy ciąg punktu: linie wcięte głębiej (także po pustej linii).
    while (j < linie.length) {
      if (linie[j].trim()) {
        if (wciecie(linie[j]) <= poziom) break;
      } else {
        const nast = linie.findIndex((l, n) => n > j && !!l.trim());
        if (nast < 0 || wciecie(linie[nast]) <= poziom) break;
      }
      tresc.push(linie[j]);
      j++;
    }
    const reszta = tresc.slice(1);
    const min = Math.min(...reszta.filter((l) => l.trim()).map(wciecie));
    punkty.push(zLinii([m[3], ...reszta.map((l) => l.slice(Math.min(min, wciecie(l))))]));
    // Punkty rozdzielone pustą linią to dalej ta sama lista.
    const nast = linie.findIndex((l, n) => n >= j && !!l.trim());
    if (nast > j && PUNKT.test(linie[nast])) j = nast;
  }
  return [{ typ: 'lista', od: numerowana ? Number(pierwszy[2]) : null, punkty }, j];
}
