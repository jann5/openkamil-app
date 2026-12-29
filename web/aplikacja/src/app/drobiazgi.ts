/*
 * Drobiazgi pola wpisu i kolumny ikon (z testu z nietechniczną osobą). Czysta logika, sprawdzana testem: `npm test`.
 */
import { T } from '../i18n/index.ts';

/** Poziomy „Thinking” pod nazwami dostawców, te same w napisie obok modelu i w menu (słowniczek: Thinking). */
const NAZWY = T.pole.wysilek;

/**
 * Napis wysiłku obok modelu. Domyślny wysiłek nic nie mówi, a obok „Domyślny z planu” dawał „Domyślny z planu Domyślny”,
 * więc pokazujemy tylko wysiłek wybrany wprost.
 */
export function napisWysilku(wybor: { wysilek: string | null; model: { wysilki: unknown[] } } | null): string | null {
  if (!wybor || !wybor.model.wysilki.length || !wybor.wysilek) return null;
  return NAZWY[wybor.wysilek] ?? wybor.wysilek;
}

/**
 * Kółko limitu tylko, gdy dostawca podał zużycie. Bez liczby (jeszcze sprawdzamy albo dostawca nie podaje) stała ikona,
 * bo kreskowane kółko wyglądało jak ładowanie, które się nie kończy.
 */
/* ---------- model i poziom „Thinking”: domyślnie model oznaczony przez serwer, z poziomem Medium ---------- */

type ModelWyboru = { slug: string | null; nazwa?: string; zalecany?: boolean; domyslny_wysilek: string | null; wysilki: { id: string }[] };

/** Model domyślny (serwer oznacza go polem „zalecany”). Bez oznaczenia: pierwszy. */
export function modelZalecany<M extends ModelWyboru>(modele: M[]): M | undefined {
  return modele.find((m) => m.zalecany) ?? modele[0];
}

/** Poziom, gdy nic nie wybrano: Medium, gdy model go ma, inaczej domyślny modelu. */
export function dokladnoscZalecana(model: ModelWyboru): string | null {
  const ids = model.wysilki.map((w) => w.id);
  if (ids.includes('medium')) return 'medium';
  return model.domyslny_wysilek && ids.includes(model.domyslny_wysilek) ? model.domyslny_wysilek : null;
}

/** Zapisany model, którego katalog nie podaje: pod własnym identyfikatorem, z poziomami, które zna to konto. */
function spozaListy<M extends ModelWyboru>(modele: M[], wzor: M, slug: string): M {
  const najdluzsze = modele.reduce((a, m) => (m.wysilki.length > a.length ? m.wysilki : a), wzor.wysilki);
  return { ...wzor, slug, nazwa: slug, opis: null, poziom: null, zalecany: false, domyslny_wysilek: null, wysilki: najdluzsze };
}

/**
 * Wybór sprawdzony z katalogiem. Bez zapisu: model domyślny. Zapisany model, którego konto nie ma na liście, zostaje
 * wybrany pod swoją nazwą: Kamil nie podmienia go po cichu. Poziom spoza modelu albo niewybrany: domyślny modelu.
 * `zalecane`: wybór to dokładnie to, co Kamil bierze bez pytania.
 */
export function ustalWybor<M extends ModelWyboru>(
  modele: M[],
  zapis?: { model: string | null; wysilek: string | null },
): { model: M; wysilek: string | null; zalecane: boolean } | null {
  const domyslny = modelZalecany(modele);
  if (!domyslny) return null;
  const model = !zapis?.model ? domyslny : (modele.find((m) => m.slug === zapis.model) ?? spozaListy(modele, domyslny, zapis.model));
  const ids = model.wysilki.map((w) => w.id);
  const wysilek = zapis?.wysilek && ids.includes(zapis.wysilek) ? zapis.wysilek : dokladnoscZalecana(model);
  return { model, wysilek, zalecane: model === domyslny && wysilek === dokladnoscZalecana(domyslny) };
}

/** Model do zlecenia: tylko wybrany przez człowieka. Bez wyboru null: Kamil bierze zalecany a część, na której utknie, może dać mocniejszemu. */
export const modelDoZlecenia = (zapis: { model: string | null } | null | undefined, slug: string | null) => (zapis?.model ? slug : null);

export const limitZnany = (limit: number) => limit >= 0;

/** Tekst bez znaczników Markdown, do schowka (np. szkic maila wklejany do poczty). */
export function bezZnacznikow(tekst: string): string {
  return tekst
    .split('\n')
    .map((l) =>
      l
        .replace(/^#{1,4}\s+/, '')
        .replace(/^(\s*)[*]\s+/, '$1- ')
        .replace(/\*\*([^*\n]+?)\*\*/g, '$1')
        .replace(/__([^_\n]+?)__/g, '$1')
        .replace(/`([^`\n]+)`/g, '$1')
        .replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '$1 ($2)'),
    )
    .join('\n');
}

/**
 * Narzędzia z menu „+” pola wpisu. Kamil w aplikacji ma internet (wyszukiwanie i strony), więc wybór idzie do niego
 * jako dopisek do zlecenia. W wątku widać tylko nazwę narzędzia, dopisek dostaje Kamil.
 */
export const NARZEDZIA_PLUSA: Record<string, { nazwa: string; dopisek: string }> = T.pole.narzedzia;

/** Umiejętność wybrana w „+” albo przez „Użyj”: w wątku widać „Umiejętność: raport tygodniowy”. */
export const nazwaUmiejetnosci = (nazwa: string) => `${T.pole.umiejetnosc.przedrostek}${nazwa}`;
export const umiejetnoscZNazwy = (n: string) => (n.startsWith(T.pole.umiejetnosc.przedrostek) ? n.slice(T.pole.umiejetnosc.przedrostek.length) : null);
/** Sama umiejętność bez tekstu to też zlecenie („Użyj: raport tygodniowy”). */
export const tekstZUmiejetnosci = (nazwy: string[]) => nazwy.map(umiejetnoscZNazwy).filter((n) => n !== null).map((n) => T.pole.umiejetnosc.samo(n)).join('\n');

/** Zlecenie z dopiskami wybranych narzędzi i umiejętności (po nazwach z wątku). Nieznane nazwy pomijamy. */
export function zNarzedziami(tekst: string, nazwy?: string[]): string {
  const dopiski = Object.values(NARZEDZIA_PLUSA)
    .filter((n) => nazwy?.includes(n.nazwa))
    .map((n) => n.dopisek);
  for (const n of nazwy ?? []) {
    const u = umiejetnoscZNazwy(n);
    if (u) dopiski.push(T.pole.umiejetnosc.dopisek(u));
  }
  return dopiski.length ? `${tekst}\n\n${dopiski.join('\n')}` : tekst;
}
