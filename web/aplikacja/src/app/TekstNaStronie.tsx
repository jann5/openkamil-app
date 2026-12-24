/*
 * Zaznaczanie i kopiowanie na stronie PDF-a. Okno pokazuje strony jako obrazy, więc na każdym leży niewidoczny tekst tej
 * strony, kawałek po kawałku w swoim miejscu. Zaznaczanie myszą prowadzimy sami: przeglądarka, gdy kursor trafi między
 * wiersze, zaznacza przy takim układzie nagle pół strony.
 */
import { memo, useEffect, useState, type RefObject } from 'react';
import { apiAi, type TekstStronyApi } from '../onboarding/apiAi';
import { litera, najblizszy, polozenie } from './miejsceNaStronie';

let plotno: CanvasRenderingContext2D | null | undefined;

/** Szerokość tekstu przy wysokości litery 1. Krój ten sam co w `.pp-pismo span`. */
function szerokosc(tekst: string): number {
  plotno ??= document.createElement('canvas').getContext('2d');
  if (!plotno) return 0;
  plotno.font = '100px Arial, Helvetica, sans-serif';
  return plotno.measureText(tekst).width / 100;
}

export const TekstNaStronie = memo(function TekstNaStronie({ klucz, nr, ksztalt }: { klucz: string; nr: number; ksztalt: number }) {
  const [dane, setDane] = useState<TekstStronyApi | null>(null);
  useEffect(() => {
    let aktualne = true;
    // Bez tekstu strona dalej jest czytelna, tylko nie da się na niej zaznaczać: „Otwórz” i „Pobierz” są w nagłówku.
    apiAi.tekstStrony(klucz, nr).then((d) => aktualne && setDane(d), () => undefined);
    return () => {
      aktualne = false;
    };
  }, [klucz, nr]);
  if (!dane) return null;
  return (
    <div className="pp-pismo" data-skan={dane.skan || undefined}>
      {dane.kawalki.flatMap((k, i) => [
        <span key={i} style={polozenie(k, szerokosc(k.tekst), ksztalt)} data-obrot={k.obrot}>
          {k.tekst}
        </span>,
        k.po === '\t' ? k.po : <br key={`po${i}`} />,
      ])}
    </div>
  );
});

type Miejsce = { wezel: Node; gdzie: number };

/** Miejsce w tekście najbliżej punktu, także gdy punkt jest obok tekstu albo już poza oknem. */
function miejsce(okno: HTMLElement, x: number, y: number): Miejsce | null {
  let pismo: Element | null = null;
  let ile = Infinity;
  for (const p of okno.querySelectorAll('.pp-pismo')) {
    if (!p.firstElementChild) continue;
    const r = p.getBoundingClientRect();
    const d = Math.max(r.top - y, y - r.bottom, 0);
    if (d < ile) [pismo, ile] = [p, d];
  }
  if (!pismo) return null;
  const kawalki = [...pismo.querySelectorAll('span')];
  const ramki = kawalki.map((k) => k.getBoundingClientRect());
  const i = najblizszy(x, y, ramki);
  const wezel = kawalki[i]?.firstChild;
  if (!wezel) return null;
  const r = ramki[i];
  const obrot = kawalki[i].dataset.obrot;
  const pion = obrot === '90' || obrot === '270';
  const zakres = document.createRange();
  zakres.setStart(wezel, 0);
  const dlugosc = (n: number) => {
    zakres.setEnd(wezel, n);
    const b = zakres.getBoundingClientRect();
    return n ? (pion ? b.height : b.width) : 0;
  };
  const od = { 0: x - r.left, 90: y - r.top, 180: r.right - x, 270: r.bottom - y }[obrot ?? 0] ?? 0;
  return { wezel, gdzie: litera(od, wezel.nodeValue?.length ?? 0, dlugosc) };
}

/** Tyle myszą, żeby było jasne, że ktoś chce zaznaczyć, a nie tylko kliknął. */
const RUCH = 24;
const BRZEG = 24;

/** `onSkan`: ktoś próbuje zaznaczyć tekst na stronie, która jest zdjęciem. */
export function useZaznaczanieStron(obszar: RefObject<HTMLElement | null>, onSkan: (nr: number) => void) {
  useEffect(() => {
    const okno = obszar.current;
    if (!okno) return;
    let puszcza: (() => void) | undefined;
    const chwyta = (e: MouseEvent) => {
      const strona = e.target instanceof Element ? e.target.closest<HTMLElement>('.pp-strona') : null;
      const zaznaczenie = document.getSelection();
      // Drugie kliknięcie zaznacza słowo, trzecie wiersz: to przeglądarka robi dobrze. Ctrl z kliknięciem to na Macu menu.
      if (!strona || !zaznaczenie || e.button !== 0 || e.ctrlKey || e.detail > 1) return;
      puszcza?.();
      let [x, y] = [e.clientX, e.clientY];
      const [x0, y0] = [x, y];
      if (strona.querySelector('.pp-pismo[data-skan]')) {
        const nr = Number(strona.dataset.strona);
        const ruch = (m: MouseEvent) => {
          if (Math.hypot(m.clientX - x0, m.clientY - y0) < RUCH) return;
          puszcza?.();
          onSkan(nr);
        };
        puszcza = sluchaj(ruch, () => puszcza?.());
        return;
      }
      if (!strona.querySelector('.pp-pismo span')) return;
      const poczatek = miejsce(okno, x, y);
      if (!poczatek) return;
      e.preventDefault();
      okno.focus({ preventScroll: true });
      if (e.shiftKey && zaznaczenie.anchorNode && okno.contains(zaznaczenie.anchorNode)) zaznaczenie.extend(poczatek.wezel, poczatek.gdzie);
      else zaznaczenie.collapse(poczatek.wezel, poczatek.gdzie);
      const rozciagnij = () => {
        const m = miejsce(okno, x, y);
        if (m && zaznaczenie.anchorNode) zaznaczenie.extend(m.wezel, m.gdzie);
      };
      // Przy brzegu okna strony jadą dalej same, także gdy mysz stoi.
      const zegar = window.setInterval(() => {
        const r = okno.getBoundingClientRect();
        const poza = y < r.top + BRZEG ? y - r.top - BRZEG : y > r.bottom - BRZEG ? y - r.bottom + BRZEG : 0;
        if (!poza) return;
        const przed = okno.scrollTop;
        okno.scrollTop += Math.max(-40, Math.min(40, poza));
        if (okno.scrollTop !== przed) rozciagnij();
      }, 30);
      const koniec = sluchaj(
        (m) => {
          [x, y] = [m.clientX, m.clientY];
          rozciagnij();
        },
        () => puszcza?.(),
      );
      puszcza = () => {
        puszcza = undefined;
        window.clearInterval(zegar);
        koniec();
      };
    };
    okno.addEventListener('mousedown', chwyta);
    return () => {
      okno.removeEventListener('mousedown', chwyta);
      puszcza?.();
    };
  }, [obszar, onSkan]);
}

/** Ruch myszy do puszczenia przycisku, także gdy puszczono go poza oknem. Zwraca zdjęcie nasłuchu. */
function sluchaj(ruch: (e: MouseEvent) => void, koniec: () => void) {
  const przyRuchu = (e: MouseEvent) => (e.buttons & 1 ? ruch(e) : koniec());
  document.addEventListener('mousemove', przyRuchu);
  document.addEventListener('mouseup', koniec);
  return () => {
    document.removeEventListener('mousemove', przyRuchu);
    document.removeEventListener('mouseup', koniec);
  };
}
