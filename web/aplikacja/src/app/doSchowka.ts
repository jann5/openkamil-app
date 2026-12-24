/*
 * Treść rozmowy albo pliku do schowka w dwóch postaciach naraz: z tabelą, pogrubieniem i listą dla Worda, Excela
 * i poczty oraz czysty tekst dla reszty. Bierzemy tylko treść: bez przycisków, kolorów i tła okna, żeby tekst
 * skopiowany z ciemnego ekranu nie wkleił się biały na szarym. Testy w testy/doSchowka.test.ts.
 */

/** To, co należy do okna, a nie do treści: przyciski, podpis nad odpowiedzią, przebieg pracy i propozycje pod nią. */
export const NIE_TRESC = 'button, svg, textarea, input, select, .ka-who, .ka-przebieg, .ka-md-akcje, .ka-dalej';

type Znacznik = { tag: string; dzieci: Wezel[]; href?: string; start?: number; prawa?: boolean };
export type Wezel = string | Znacznik;

const W_LINII = new Set(['strong', 'b', 'em', 'i', 'code', 'a', 'br']);
const BLOKOWE = new Set(['p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'pre', 'blockquote', 'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'hr']);
/** Zaznaczenie w środku listy albo tabeli zostaje listą albo tabelą. */
const POJEMNIKI = 'tr, tbody, thead, table, ul, ol';

const blok = (w: Wezel): w is Znacznik => typeof w !== 'string' && BLOKOWE.has(w.tag);
const pelny = (w: Wezel): boolean => (typeof w === 'string' ? !!w.trim() : ['td', 'th', 'hr'].includes(w.tag) || w.dzieci.some(pelny));

/** Wiersze tabeli, także z głowy i środka. */
const wiersze = (w: Wezel): Znacznik[] => (typeof w === 'string' ? [] : w.tag === 'tr' ? [w] : w.dzieci.flatMap(wiersze));

/** Drzewo strony bez napisów z przycisków i bez wyglądu. */
export function zDrzewa(n: Node): Wezel[] {
  if (n.nodeType === 3) return n.nodeValue ? [n.nodeValue] : [];
  const e = n.nodeType === 1 ? (n as Element) : null;
  if (e?.matches(NIE_TRESC)) return [];
  const dzieci = [...n.childNodes].flatMap(zDrzewa);
  const tag = e?.localName ?? '';
  if (!e || !(W_LINII.has(tag) || BLOKOWE.has(tag))) return dzieci;
  const w: Znacznik = { tag, dzieci };
  if (tag === 'a') w.href = e.getAttribute('href') ?? undefined;
  if (tag === 'ol') w.start = Number(e.getAttribute('start')) || 1;
  if (e.classList.contains('is-liczba')) w.prawa = true;
  return [w];
}

/** Zaznaczony fragment; gdy to kilka pozycji listy albo komórek, razem z listą albo tabelą, w której stoją. */
export function zZakresu(zakres: Range): Wezel[] {
  let tresc = zDrzewa(zakres.cloneContents());
  const wspolny = zakres.commonAncestorContainer;
  for (let e = wspolny.nodeType === 1 ? (wspolny as Element) : null; e?.matches(POJEMNIKI); e = e.parentElement) {
    tresc = [{ tag: e.localName, dzieci: tresc }];
    if (e.matches('table, ul, ol')) break;
  }
  // Zaznaczenie od środka wiersza: puste komórki z przodu, żeby kolumny się nie przesunęły.
  const wiersz = tresc.flatMap(wiersze);
  const od = zakres.startContainer.parentElement?.closest('td, th') as HTMLTableCellElement | null;
  if (od && wiersz.length > 1) wiersz[0].dzieci.unshift(...Array.from({ length: od.cellIndex }, () => ({ tag: 'td', dzieci: [] })));
  return tresc;
}

const ZNAKI: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
const bezpieczny = (t: string) => t.replace(/[&<>"]/g, (z) => ZNAKI[z]);
const adres = (h?: string) => (h && /^(https?:|mailto:)/i.test(h) ? h : '');

const STYL: Record<string, string> = {
  table: 'border-collapse:collapse',
  th: 'border:1px solid #bfbfbf;padding:4px 8px',
  td: 'border:1px solid #bfbfbf;padding:4px 8px',
};

const akapit = (w: Wezel): w is Znacznik => typeof w !== 'string' && w.tag === 'p';
const bezAkapitu = (d: Wezel[]) => (d.filter(akapit).length === 1 ? d.flatMap((x) => (akapit(x) ? x.dzieci : [x])) : d);

/** Postać z wyglądem: znaczniki piszemy sami z krótkiej listy, a cały tekst wchodzi jako tekst. */
export function naHtml(wezly: Wezel[], wKodzie = false): string {
  return wezly
    .map((w) => {
      if (typeof w === 'string') return wKodzie ? bezpieczny(w) : bezpieczny(w).replace(/\n/g, '<br>');
      if (w.tag === 'br' || w.tag === 'hr') return `<${w.tag}>`;
      if (!pelny(w)) return BLOKOWE.has(w.tag) ? '' : naHtml(w.dzieci, wKodzie);
      // Punkt z jednym akapitem bez akapitu w środku: inaczej Word rozsuwa listę pustymi liniami.
      const dzieci = w.tag === 'li' ? bezAkapitu(w.dzieci) : w.dzieci;
      const srodek = naHtml(dzieci, wKodzie || w.tag === 'pre');
      if (w.tag === 'a' && !adres(w.href)) return srodek;
      const cechy = [
        w.tag === 'a' && ` href="${bezpieczny(adres(w.href))}"`,
        w.tag === 'ol' && (w.start ?? 1) !== 1 && ` start="${w.start}"`,
        STYL[w.tag] && ` style="${STYL[w.tag]}${w.tag === 'table' ? '' : `;text-align:${w.prawa ? 'right' : 'left'}`}"`,
      ];
      return `<${w.tag}${cechy.filter(Boolean).join('')}>${srodek}</${w.tag}>`;
    })
    .join('');
}

const jednaLinia = (t: string) => t.replace(/\s+/g, ' ').trim();

function wLinii(w: Wezel): string {
  if (typeof w === 'string') return w;
  if (w.tag === 'br') return '\n';
  const t = w.dzieci.map(wLinii).join('');
  const h = adres(w.href).replace(/^mailto:/i, '');
  return w.tag === 'a' && h && h !== t.trim() ? `${t} (${h})` : t;
}

/** Wiersz tabeli w wiadomości do Kamila: z kreskami widzi kolumny także przy pustych komórkach i oddaje tabelę. */
const zKreskami = (komorki: string[]) => `| ${komorki.map((k) => k.replaceAll('|', '\\|')).join(' | ')} |`;

/** Czysty tekst: akapity z pustą linią, punkty z myślnikiem albo numerem, komórki rozdzielone tabulatorem (do Kamila: kreskami). */
export function naTekst(wezly: Wezel[], doKamila = false): string {
  const kawalki: { t: string; lista?: boolean }[] = [];
  let linia = '';
  const koniec = () => {
    if (linia.trim()) kawalki.push({ t: linia.trim() });
    linia = '';
  };
  for (const w of wezly) {
    if (!blok(w)) {
      linia += wLinii(w);
      continue;
    }
    koniec();
    if (!pelny(w)) continue;
    if (w.tag === 'hr') kawalki.push({ t: '---' });
    else if (w.tag === 'pre') kawalki.push({ t: w.dzieci.map(wLinii).join('').replace(/\n+$/, '') });
    else if (w.tag === 'table') {
      const linie = wiersze(w).flatMap((r) => {
        const k = r.dzieci.filter(blok);
        const t = k.map((x) => jednaLinia(naTekst(x.dzieci)));
        if (!doKamila) return [t.join('\t')];
        return k.length && k.every((x) => typeof x !== 'string' && x.tag === 'th') ? [zKreskami(t), zKreskami(t.map(() => '---'))] : [zKreskami(t)];
      });
      kawalki.push({ t: linie.join('\n') });
    } else if (w.tag === 'ul' || w.tag === 'ol') {
      const punkty = w.dzieci.filter(blok).filter(pelny);
      const linie = punkty.map((p, i) => {
        const znak = w.tag === 'ol' ? `${(w.start ?? 1) + i}. ` : '- ';
        return znak + naTekst(p.dzieci, doKamila).replace(/\n(?=[^\n])/g, `\n${' '.repeat(znak.length)}`);
      });
      kawalki.push({ t: linie.join('\n'), lista: true });
    } else kawalki.push({ t: naTekst(w.dzieci, doKamila) });
  }
  koniec();
  // Lista stoi zaraz pod zdaniem, które ją zapowiada.
  return kawalki.map((k, i) => (i ? (k.lista ? '\n' : '\n\n') : '') + k.t).join('');
}

/** Do schowka obie postacie; starsza przeglądarka dostaje sam tekst. */
export async function skopiuj(wezly: Wezel[]): Promise<void> {
  const tekst = naTekst(wezly);
  if (!navigator.clipboard) throw new Error('schowek');
  if (typeof ClipboardItem !== 'undefined' && navigator.clipboard.write) {
    const jako = (typ: string, t: string) => new Blob([t], { type: typ });
    try {
      return await navigator.clipboard.write([new ClipboardItem({ 'text/html': jako('text/html', naHtml(wezly)), 'text/plain': jako('text/plain', tekst) })]);
    } catch {
      /* niżej sam tekst */
    }
  }
  await navigator.clipboard.writeText(tekst);
}
