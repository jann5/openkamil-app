/* Menu wiadomości i zaznaczonego tekstu: to, co da się sprawdzić bez przeglądarki. Testy w testy/menuTresci.test.ts. */
import { bezZnacznikow } from './drobiazgi.ts';

type Wiadomosc = { id: number; kto: string; tekst?: string };
/** Plik, który leży już u Kamila: serwer dołączy go do zadania po kluczu. */
export type PlikZRozmowy = { klucz: string; nazwa: string };
type ZPlikami = Wiadomosc & { pliki?: readonly { nazwa: string; klucz?: string }[] };

/** Cudza treść jako cytat: każda linia po „>”, żeby żadna nie wyglądała jak polecenie człowieka. */
export const cytat = (tekst: string) =>
  tekst
    .trim()
    .split(/\r\n|[\n\r\u2028\u2029]/)
    .map((l) => `> ${l}`)
    .join('\n');

const KROTKO_ZNAKOW = 240;
const KROTKO_LINII = 3;
/** Początek odpowiedzi do pola wpisu: z podziałem na linie i punkty, a dłuższa kończy się na „(…)”. */
export function krotkiCytat(tekst: string): string {
  const linie = bezZnacznikow(tekst).split(/\r?\n/).map((l) => l.trimEnd()).filter((l) => l.trim() && !/^[\s|:-]*$/.test(l));
  const krotko: string[] = [];
  let znakow = 0;
  for (const l of linie) {
    const miejsce = KROTKO_ZNAKOW - znakow;
    // Linię urywamy tylko wtedy, gdy jest pierwsza: punkt ucięty w połowie zdania nic nie mówi.
    if (krotko.length === KROTKO_LINII || (krotko.length && l.length > miejsce)) break;
    krotko.push(l.length > miejsce ? l.slice(0, miejsce).replace(/\s+\S*$/, '') : l);
    znakow += l.length;
  }
  if (krotko.join('\n') !== linie.join('\n')) krotko.push('(…)');
  return cytat(krotko.join('\n'));
}

/** Wiadomość z „Wyślij komuś”: w polu stał krótki cytat, a do Kamila idzie cała odpowiedź, z punktami i tabelami.
 *  Zmieniony albo skasowany cytat zostaje taki, jaki zostawił go człowiek. */
export function zCalaOdpowiedzia(tekst: string, msgs: readonly Wiadomosc[], poczatek: (cytat: string) => string): string {
  for (const m of msgs) {
    if (m.kto !== 'kamil' || !m.tekst?.trim()) continue;
    const krotko = poczatek(krotkiCytat(m.tekst));
    const i = tekst.indexOf(krotko);
    // Za cytatem nie ma dalszych cytowanych linii: krótsza odpowiedź o tym samym początku to nie ta.
    if (i >= 0 && /^[^\S\n]*(\n(?!> )|$)/.test(tekst.slice(i + krotko.length))) return tekst.slice(0, i) + poczatek(cytat(m.tekst)) + tekst.slice(i + krotko.length);
  }
  return tekst;
}

/** Prośba, na którą Kamil odpowiedział: ostatnia własna wiadomość przed tą odpowiedzią. */
export function prosbaPrzed(msgs: readonly Wiadomosc[], id: number): string | null {
  const i = msgs.findIndex((m) => m.id === id);
  for (let j = i - 1; j >= 0; j--) if (msgs[j].kto === 'ty' && msgs[j].tekst?.trim()) return msgs[j].tekst!;
  return null;
}

/** Pliki do „Rób to regularnie”: wysłane z tą prośbą należą do zadania od razu, a gdy ich nie było, najbliższe wcześniejsze
 *  z rozmowy (także zrobione przez Kamila) są tylko propozycją. */
export function plikiProsby(msgs: readonly ZPlikami[], id: number): { zProsby: PlikZRozmowy[]; wczesniej: PlikZRozmowy[] } {
  const zKluczem = (lista: readonly ZPlikami[]) => {
    const poNazwie = new Map<string, PlikZRozmowy>();
    for (const m of lista) for (const p of m.pliki ?? []) if (p.klucz) poNazwie.set(p.nazwa, { klucz: p.klucz, nazwa: p.nazwa });
    return [...poNazwie.values()];
  };
  const i = msgs.findIndex((m) => m.id === id);
  let j = i - 1;
  while (j >= 0 && !(msgs[j].kto === 'ty' && msgs[j].tekst?.trim())) j--;
  if (j < 0) return { zProsby: [], wczesniej: [] };
  const zProsby = zKluczem(msgs.slice(j, i).filter((m) => m.kto === 'ty'));
  for (let k = j - 1; !zProsby.length && k >= 0; k--) {
    const wczesniej = zKluczem([msgs[k]]);
    if (wczesniej.length) return { zProsby, wczesniej };
  }
  return { zProsby, wczesniej: [] };
}

const DO_KOPII = ['kto', 'tekst', 'autor', 'pliki', 'plik', 'narzedzia', 'przebieg'];
/** Rozmowa do tej wiadomości włącznie. Karty zgody, prośby i „Dokończ” zostają w pierwszej: decyzja jest jedna. */
export function doMiejsca<M extends Wiadomosc>(msgs: readonly M[], id: number, noweId: () => number): M[] {
  const i = msgs.findIndex((m) => m.id === id);
  return msgs
    .slice(0, i + 1)
    .filter((m) => m.kto === 'ty' || m.kto === 'kamil' || m.kto === 'osoba')
    .map((m) => ({ ...Object.fromEntries(Object.entries(m).filter(([k]) => DO_KOPII.includes(k))), id: noweId() }) as M);
}

type Rozmowa<M> = { tytul: string; status: string; msgs: M[]; usuniete?: number[] };
type Slady = { poczta?: unknown; prosby?: unknown; formularze?: unknown };
/**
 * „Usuń” przy wiadomości. Z prośbą znika to, co ją powtarza: zadanie zapisane pod odpowiedzią na nią („Zaloguj się”,
 * prośby Kamila) i tytuł wzięty z jej słów. `usuniete` to same numery: po nich komputer odkłada załączniki tej
 * wiadomości i pomija ją w historii z telefonu, który jeszcze o usunięciu nie wie.
 */
export function bezWiadomosci<M extends Wiadomosc, R extends Rozmowa<M>>(r: R, id: number, tytulZ: (tekst: string) => string, bezTytulu: string): Partial<Rozmowa<M>> {
  const i = r.msgs.findIndex((m) => m.id === id);
  if (i < 0) return {};
  const m = r.msgs[i];
  const nastepna = r.msgs.findIndex((x, j) => j > i && x.kto === 'ty');
  const msgs = r.msgs.flatMap((x, j) => {
    if (j === i) return [];
    const s = x as Slady;
    if (m.kto !== 'ty' || x.kto !== 'kamil' || j < i || (nastepna > 0 && j > nastepna) || (typeof s.poczta !== 'object' && !s.prosby && !s.formularze)) return [x];
    return [{ ...x, poczta: typeof s.poczta === 'object' ? undefined : s.poczta, prosby: undefined, ...(s.formularze ? { formularze: undefined } : {}) }];
  });
  const zTresci = m.kto === 'ty' && !!m.tekst?.trim() && r.tytul === tytulZ(m.tekst);
  const inna = msgs.find((x) => x.kto === 'ty' && x.tekst?.trim())?.tekst;
  const ost = msgs.at(-1) as (M & { szkice?: unknown[] }) | undefined;
  const koniec = r.status === 'czeka' && !ost?.szkice?.length && (i === r.msgs.length - 1 || msgs.some((x, j) => x !== r.msgs[j < i ? j : j + 1]));
  return { msgs, usuniete: [...(r.usuniete ?? []).filter((x) => x !== id), id], ...(zTresci ? { tytul: inna ? tytulZ(inna) : bezTytulu } : {}), ...(koniec ? { status: 'gotowe' } : {}) };
}

/** „Cofnij”: wraca wiadomość i wszystko, co zniknęło razem z nią, a to, co doszło w międzyczasie, zostaje. */
export function zWiadomoscia<M extends Wiadomosc, R extends Rozmowa<M>>(teraz: R, bylo: R, zmiana: Partial<Rozmowa<M>>, id: number): Partial<Rozmowa<M>> {
  const dawne = new Map(bylo.msgs.map((m) => [m.id, m]));
  const zmienione = new Set((zmiana.msgs ?? []).filter((m) => dawne.get(m.id) !== m).map((m) => m.id));
  const reszta = teraz.usuniete?.filter((x) => x !== id);
  return {
    msgs: przywroc(teraz.msgs, bylo.msgs, id).map((m) => {
      const s = dawne.get(m.id) as (M & Slady) | undefined;
      return s && zmienione.has(m.id) ? { ...m, poczta: s.poczta, prosby: s.prosby, ...(s.formularze ? { formularze: s.formularze } : {}) } : m;
    }),
    usuniete: reszta?.length ? reszta : undefined,
    ...(zmiana.tytul !== undefined && teraz.tytul === zmiana.tytul ? { tytul: bylo.tytul } : {}),
    ...(zmiana.status !== undefined && teraz.status === zmiana.status ? { status: bylo.status } : {}),
  };
}

/** „Cofnij” po usunięciu: wiadomość wraca za tę, za którą stała, także gdy w międzyczasie przyszły następne. */
export function przywroc<M extends Wiadomosc>(teraz: readonly M[], bylo: readonly M[], id: number): M[] {
  const i = bylo.findIndex((m) => m.id === id);
  if (i < 0 || teraz.some((m) => m.id === id)) return [...teraz];
  const przed = new Set(bylo.slice(0, i).map((m) => m.id));
  const za = teraz.reduce((n, m, j) => (przed.has(m.id) ? j + 1 : n), 0);
  return [...teraz.slice(0, za), bylo[i], ...teraz.slice(za)];
}

/** Kawałki do czytania na głos: same zdania, bez kodu, adresów, kresek tabel i znaczników. */
export function doCzytania(tekst: string): string[] {
  const proza = tekst.replace(/```[\s\S]*?(```|$)/g, '\n').replace(/\[([^\]\n]+)\]\([^\s)]+\)/g, '$1').replace(/https?:\/\/\S+/g, '');
  return bezZnacznikow(proza)
    .split('\n')
    .filter((l) => !/^[\s|:*_=-]*$/.test(l))
    .map((l) => l.replace(/^\s*[-•>]\s+/, '').replace(/^\s*\||\|\s*$/g, '').replace(/\s*\|\s*/g, ', ').trim())
    .filter(Boolean);
}

/** Język, w którym czytać: polskie znaki znaczą polski, dłuższy tekst bez nich to nie polski. */
export const jezykTekstu = (tekst: string, okno: 'pl' | 'en'): 'pl' | 'en' =>
  /[ąćęłńśźż]/i.test(tekst) ? 'pl' : tekst.length > 120 ? 'en' : okno; // i18n-pomin: litery do rozpoznania języka
