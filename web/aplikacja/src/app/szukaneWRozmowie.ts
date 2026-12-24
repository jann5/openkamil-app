/* Wynik szukania w otwartej rozmowie: przewija do znalezionego zdania i podświetla je, zamiast zostawiać na końcu. */

import { useEffect, useRef, type RefObject } from 'react';

import { bezZnakow } from '../ui/szukanie.ts';
import { NIE_TRESC } from './doSchowka.ts';

/** Nowy obiekt przy każdym wybraniu wyniku, więc to samo szukanie drugi raz też prowadzi do zdania. */
export type Szukane = { zlecenie: string; fraza: string };
export type Odcinek = [od: number, za: number];

const PODSWIETLENIE = 'ka-szukane';
/** Tyle okna zostaje nad znalezionym zdaniem, żeby było widać, czego dotyczy. */
const NAD_ZDANIEM = 0.25;

function wszystkie(tekst: string, co: string): Odcinek[] {
  const out: Odcinek[] = [];
  for (let i = tekst.indexOf(co); co && i >= 0; i = tekst.indexOf(co, i + co.length)) out.push([i, i + co.length]);
  return out;
}

/** Wpis z szukanym tekstem i miejsca do podświetlenia. Najpierw całość, potem wpis ze wszystkimi słowami osobno. */
export function znajdz(wpisy: string[], fraza: string): { wpis: number; miejsca: Odcinek[] } | null {
  const calosc = bezZnakow(fraza.trim());
  if (!calosc) return null;
  const teksty = wpisy.map(bezZnakow);
  const cale = teksty.findIndex((t) => t.includes(calosc));
  if (cale >= 0) return { wpis: cale, miejsca: wszystkie(teksty[cale], calosc) };
  const slowa = calosc.split(/\s+/);
  const wpis = teksty.findIndex((t) => slowa.every((s) => t.includes(s)));
  if (wpis < 0) return null;
  const miejsca = slowa.flatMap((s) => wszystkie(teksty[wpis], s)).sort((a, b) => a[0] - b[0]);
  return { wpis, miejsca };
}

/** Tekst gotowy do szukania. Twarda spacja z kwoty („1 200 zł”) jest zwykłą spacją, bo taką wpisuje człowiek. */
export const tekstDoSzukania = (t: string) => bezZnakow(t).replace(/\s/g, ' ');

/** Każde miejsce z szukanym tekstem, po kolei. `teksty` po `tekstDoSzukania`. */
export function trafienia(teksty: string[], fraza: string): { wpis: number; miejsce: Odcinek }[] {
  const co = tekstDoSzukania(fraza.trim());
  return teksty.flatMap((t, wpis) => wszystkie(t, co).map((miejsce) => ({ wpis, miejsce })));
}

/** Pierwsze trafienie od miejsca, które widać. Gdy niżej nic nie ma, ostatnie nad nim. `gory` rosną razem z rozmową. */
export function ktoreNajblizej(gory: number[], od: number): number {
  const i = gory.findIndex((g) => g >= od);
  return i >= 0 ? i : Math.max(0, gory.length - 1);
}

/** Tekst z różnych bloków nie łączy się w jedno słowo: kwoty z sąsiednich komórek to dwie kwoty. */
const BLOKI = 'p, li, td, th, pre, div, summary, blockquote, h1, h2, h3, h4, h5, h6';
export type Blok = { czesci: Text[]; dlugosci: number[]; tekst: string };

/** Treść bez napisów na przyciskach. Nazwa pliku też jest przyciskiem, ale plików się szuka. */
const doSzukania = (el: Element | null) => !!el && (!!el.closest('.ka-file-text, .ka-chipf-txt') || !el.closest(`${NIE_TRESC}, .ka-pill, style, script, title`));

/** Tekst obszaru podzielony na bloki, gotowy do szukania. */
export function blokiTekstu(obszar: Element): Blok[] {
  const out: Blok[] = [];
  let ostatni: Element | null = null;
  const chodz = obszar.ownerDocument.createTreeWalker(obszar, NodeFilter.SHOW_TEXT, (n) => (doSzukania(n.parentElement) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT));
  while (chodz.nextNode()) {
    const t = chodz.currentNode as Text;
    const blok = t.parentElement?.closest(BLOKI) ?? obszar;
    if (blok !== ostatni) out.push({ czesci: [], dlugosci: [], tekst: '' });
    ostatni = blok;
    out[out.length - 1].czesci.push(t);
    out[out.length - 1].dlugosci.push(t.length);
  }
  for (const b of out) b.tekst = tekstDoSzukania(b.czesci.map((t) => t.data).join(''));
  return out;
}

/** Kawałki tekstu wpisu bez napisów na przyciskach: szukamy w treści rozmowy, a nie w tym, co da się kliknąć. */
function kawalki(wpis: Element): Text[] {
  const chodz = document.createTreeWalker(wpis, NodeFilter.SHOW_TEXT, (n) => (n.parentElement?.closest('button') ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT));
  const out: Text[] = [];
  while (chodz.nextNode()) out.push(chodz.currentNode as Text);
  return out;
}

/** Zakres w dokumencie dla znaków `od`..`za` złożonego tekstu. */
export function zakres(czesci: Text[], [od, za]: Odcinek): Range {
  const r = document.createRange();
  let przed = 0;
  let jest = false;
  for (const t of czesci) {
    const po = przed + t.length;
    if (!jest && od < po) {
      r.setStart(t, od - przed);
      jest = true;
    }
    if (jest && za <= po) {
      r.setEnd(t, za - przed);
      break;
    }
    przed = po;
  }
  return r;
}

/** Klasa akapitu, z którego widać tylko początek. */
export const ZWINIETY = 'is-zwiniety';
const ROZWIN = 'ka-rozwin';

/** Znalezione miejsce leży w zwiniętym akapicie: najpierw go rozwija, żeby było co pokazać. */
export const odslon = (z: Range) => z.startContainer.parentElement?.closest(`.${ZWINIETY}`)?.dispatchEvent(new Event(ROZWIN));

/** Zwinięty akapit rozwija się sam, gdy prowadzi do niego wynik wyszukiwania. */
export function useRozwinDlaSzukania(akapit: RefObject<HTMLElement | null>, rozwin: () => void) {
  const f = useRef(rozwin);
  f.current = rozwin;
  useEffect(() => {
    const el = akapit.current;
    if (!el) return;
    const g = () => {
      el.classList.remove(ZWINIETY); // od razu, bo zaraz mierzymy, gdzie stoi znalezione zdanie
      f.current();
    };
    el.addEventListener(ROZWIN, g);
    return () => el.removeEventListener(ROZWIN, g);
  }, [akapit]);
}

/** Podświetlenie znika przy pierwszym kliknięciu albo klawiszu: zdanie już znalezione, dalej to zwykła rozmowa. */
export function useSzukaneWRozmowie(okno: RefObject<HTMLElement | null>, watek: RefObject<HTMLElement | null>, szukane: Szukane | null, naPrzewin: () => void) {
  useEffect(() => {
    const el = okno.current;
    if (!szukane || !el || !watek.current) return;
    const wpisy = [...watek.current.children].map(kawalki);
    const jest = znajdz(wpisy.map((w) => w.map((t) => t.data).join('')), szukane.fraza);
    if (!jest) return; // trafiło tylko w tytuł: rozmowa otwiera się jak zwykle
    const zakresy = jest.miejsca.map((m) => zakres(wpisy[jest.wpis], m));
    odslon(zakresy[0]);
    el.scrollTop += zakresy[0].getBoundingClientRect().top - el.getBoundingClientRect().top - el.clientHeight * NAD_ZDANIEM;
    naPrzewin();
    if (typeof Highlight === 'undefined') return; // starsza przeglądarka: samo przewinięcie
    const znacznik = new Highlight(...zakresy);
    CSS.highlights.set(PODSWIETLENIE, znacznik);
    const od = performance.now();
    const zgas = () => {
      if (CSS.highlights.get(PODSWIETLENIE) === znacznik) CSS.highlights.delete(PODSWIETLENIE);
    };
    // Enter, którym wybrano wynik, dochodzi do okna już po otwarciu rozmowy: ten jeden nie gasi.
    const poRuchu = (e: Event) => {
      if (e.timeStamp > od) zgas();
    };
    window.addEventListener('pointerdown', poRuchu);
    window.addEventListener('keydown', poRuchu);
    return () => {
      zgas();
      window.removeEventListener('pointerdown', poRuchu);
      window.removeEventListener('keydown', poRuchu);
    };
  }, [okno, watek, szukane, naPrzewin]);
}
