/* Gdzie stoi rozmowa: długa odpowiedź otwiera się od początku, a przeczytane miejsce czeka po przejściu do innego zlecenia. */

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';

/** Tyle zostaje nad początkiem odpowiedzi, żeby było widać, że wyżej jest reszta rozmowy. */
const ODDECH = 16;
/** Tyle od dołu nadal liczy się jako „czytam koniec”. */
const PRZY_DOLE = 160;

export type Widok = { gora: number; okno: number; calosc: number };
/** Zapamiętane miejsce: wpis na górze okna i ile jego już przewinięto. Same piksele od góry zmieniają się z szerokością okna. */
export type Miejsce = { koniec: true; ostatni: string } | { koniec: false; ostatni: string; wpis: number; ile: number };

export const przyDole = (w: Widok) => w.calosc - w.gora - w.okno < PRZY_DOLE;

/** Dokąd przewinąć, żeby zobaczyć ostatni wpis: krótki widać na końcu rozmowy, dłuższy niż okno zaczyna się od początku. */
export function doOstatniego(w: Widok, poczatekWpisu: number): number {
  const koniec = Math.max(0, w.calosc - w.okno);
  return Math.max(0, Math.min(koniec, poczatekWpisu - ODDECH));
}

/** Ktoś widział koniec rozmowy, a wczytany obraz ją wydłużył: idziemy za końcem, ale nie dalej niż początek odpowiedzi, chyba że był już za nim. */
export const poObrazie = (w: Widok, poczatekWpisu: number): number =>
  w.gora > poczatekWpisu - ODDECH + 1 ? Math.max(0, w.calosc - w.okno) : doOstatniego(w, poczatekWpisu);

/** Wpis widoczny na górze okna. `gory`: początki kolejnych wpisów, rosnąco. */
export function wpisNaGorze(gory: number[], gora: number): { wpis: number; ile: number } {
  let wpis = 0;
  for (let i = 0; i < gory.length && gory[i] <= gora; i++) wpis = i;
  return { wpis, ile: Math.max(0, gora - (gory[wpis] ?? 0)) };
}

/** Początek wpisu w treści okna. Bez `getBoundingClientRect`: wpis wjeżdża z animacją i byłby o parę pikseli za nisko. */
const poczatek = (okno: HTMLElement, wpis: Element) => (wpis as HTMLElement).offsetTop - okno.offsetTop;

/** Miejsca z tego uruchomienia aplikacji. Po starcie każda rozmowa otwiera się na ostatniej odpowiedzi. */
const miejsca = new Map<string, Miejsce>();

/**
 * @param zlecenie id rozmowy
 * @param ostatni co jest na końcu (id i autor wpisu); inna wartość to nowa treść
 * @param moja ostatnia wiadomość człowieka; po wysłaniu nowej zawsze pokazujemy koniec
 * @param pracuje na końcu jest praca w toku, a nie odpowiedź, więc nie ma o czym dawać znać
 * @param zmiana wszystko inne, po czym trzeba zostać na końcu (stan, zgoda, kolejny krok)
 */
export function useMiejsceCzytania(zlecenie: string, ostatni: string, moja: string, pracuje: boolean, zmiana: string) {
  const okno = useRef<HTMLDivElement>(null);
  const watek = useRef<HTMLDivElement>(null);
  const dol = useRef(true);
  const widziany = useRef<string | null>(null);
  const wyslana = useRef(moja);
  const [daleko, setDaleko] = useState(false);
  const [nowe, setNowe] = useState(false);

  const sprawdz = useCallback(() => {
    const el = okno.current;
    if (!el) return;
    dol.current = przyDole({ gora: el.scrollTop, okno: el.clientHeight, calosc: el.scrollHeight });
    setDaleko(!dol.current);
    if (dol.current) setNowe(false);
  }, []);

  const naKoniec = useCallback(() => {
    const el = okno.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
    sprawdz();
  }, [sprawdz]);

  const pokazOstatni = useCallback(() => {
    const el = okno.current;
    const wpis = watek.current?.lastElementChild;
    if (!el || !wpis) return;
    el.scrollTop = doOstatniego({ gora: el.scrollTop, okno: el.clientHeight, calosc: el.scrollHeight }, poczatek(el, wpis));
    setNowe(false);
    sprawdz();
  }, [sprawdz]);

  useLayoutEffect(() => {
    const el = okno.current;
    const w = watek.current;
    if (!el || !w) return;
    if (widziany.current === null) {
      // Wejście do rozmowy.
      const m = miejsca.get(zlecenie);
      const wpis = m && !m.koniec ? w.children[m.wpis] : undefined;
      if (!m || m.ostatni !== ostatni) pokazOstatni();
      else if (!m.koniec && wpis) {
        el.scrollTop = poczatek(el, wpis) + m.ile;
        sprawdz();
      } else naKoniec();
    } else if (wyslana.current !== moja) naKoniec();
    else if (widziany.current !== ostatni) {
      if (dol.current) pokazOstatni();
      else if (!pracuje) setNowe(true);
    } else if (dol.current) naKoniec();
    widziany.current = ostatni;
    wyslana.current = moja;
  }, [zlecenie, ostatni, moja, pracuje, zmiana, naKoniec, pokazOstatni, sprawdz]);

  // Pole wpisu urosło, doszła karta zgody albo zmieniło się okno: kto czytał koniec, dalej go widzi.
  useEffect(() => {
    const el = okno.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const o = new ResizeObserver(() => (dol.current ? naKoniec() : sprawdz()));
    o.observe(el);
    return () => o.disconnect();
  }, [naKoniec, sprawdz]);

  /** Ostatni wpis wydłużył się pod czytającym: doszedł obraz albo następne kroki. */
  const uroslo = useCallback(() => {
    const el = okno.current;
    if (!el) return;
    const wpis = watek.current?.lastElementChild;
    if (dol.current && wpis) el.scrollTop = poObrazie({ gora: el.scrollTop, okno: el.clientHeight, calosc: el.scrollHeight }, poczatek(el, wpis));
    sprawdz();
  }, [sprawdz]);

  // Obraz ma wysokość dopiero po wczytaniu. Zdarzenie `load` nie idzie w górę, więc łapiemy je po drodze w dół.
  useEffect(() => {
    const el = okno.current;
    if (!el) return;
    el.addEventListener('load', uroslo, true);
    return () => el.removeEventListener('load', uroslo, true);
  }, [uroslo]);

  // Wyjście z rozmowy: zapamiętujemy miejsce.
  useLayoutEffect(() => {
    const el = okno.current;
    const w = watek.current;
    if (!el || !w) return;
    return () => {
      const ost = widziany.current ?? '';
      if (dol.current) return void miejsca.set(zlecenie, { koniec: true, ostatni: ost });
      miejsca.set(zlecenie, { koniec: false, ostatni: ost, ...wpisNaGorze([...w.children].map((c) => poczatek(el, c)), el.scrollTop) });
    };
  }, [zlecenie]);

  return { okno, watek, naPrzewin: sprawdz, daleko, nowe, naKoniec, pokazOstatni, uroslo };
}
