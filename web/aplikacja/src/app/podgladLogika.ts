/* Podgląd stron zrobionych przez Kamila: co wyjąć z odpowiedzi i co wolno stronie w ramce. Bez Reacta, żeby dało się testować. */

export interface ProjektWTekscie {
  id: string;
  tytul: string;
  /** Link z rozmowy: serwer OpenKamil przekierowuje z niego na stronę. */
  adres: string;
  /** Nazwa pliku z obrazem podglądu: widać go tam, gdzie strona się nie otworzy. */
  obraz?: string;
}

const LINK = /\[([^\]\n]+)\]\((http:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?\/projekt\/([a-z0-9-]{1,63}))(?:#([^\s)]+))?\)/g;

/** Linki do projektów (projekty/pokaz.py) zamieniamy na karty pod odpowiedzią, a z tekstu znikają. */
export function projektyZTekstu(tekst: string): { tekst: string; projekty: ProjektWTekscie[] } {
  if (!tekst.includes('/projekt/')) return { tekst, projekty: [] };
  const projekty: ProjektWTekscie[] = [];
  const zapisz = (m: RegExpMatchArray) => {
    const [, etykieta, adres, id, obraz] = m;
    if (!projekty.some((p) => p.id === id)) projekty.push({ id, adres, tytul: etykieta.replace(/^\p{L}+: /u, ''), ...(obraz && { obraz: decodeURIComponent(obraz) }) });
  };
  const linie = tekst.split('\n').filter((l) => {
    const linki = [...l.matchAll(LINK)];
    linki.forEach(zapisz);
    return !linki.length || l.replace(LINK, '').trim() !== '';
  });
  return projekty.length ? { tekst: linie.join('\n').trimEnd(), projekty } : { tekst, projekty };
}

/* Strona podana jako tekst nie ma sieci: ani skryptów z zewnątrz, ani obrazów, ani wysyłania formularzy. */
const CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:; form-action 'none'; base-uri 'none'";
const BLEDY =
  "<script>addEventListener('error',e=>parent.postMessage({typ:'blad',tekst:String(e.message||'<'+e.target.localName+'>')},'*'),true);addEventListener('unhandledrejection',e=>parent.postMessage({typ:'blad',tekst:String(e.reason)},'*'))</script>";

/** Zabezpieczenie idzie przed wszystkim, co jest na stronie, więc żaden jej skrypt nie ruszy wcześniej. */
export function zZabezpieczeniem(html: string): string {
  const bez = html.replace(/^\uFEFF?\s*<!doctype[^>]*>/i, '');
  return `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${CSP}">${BLEDY}${bez}`;
}

export type OdStrony = { typ: 'gotowa' } | { typ: 'blad'; tekst: string };

/** Wiadomość od strony w ramce. Wszystko poza umówionymi dwiema odpada. */
export function odStrony(d: unknown): OdStrony | null {
  if (typeof d !== 'object' || d === null) return null;
  const { typ, tekst } = d as { typ?: unknown; tekst?: unknown };
  if (typ === 'gotowa') return { typ };
  if (typ === 'blad' && typeof tekst === 'string') return { typ, tekst: tekst.slice(0, 1500) };
  return null;
}
