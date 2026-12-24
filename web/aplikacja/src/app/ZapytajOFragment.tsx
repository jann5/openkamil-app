/*
 * „Zapytaj o to” przy zaznaczonym tekście: fragment trafia jako cytat do pola wpisu, a człowiek dopisuje tylko, o co mu
 * chodzi. Działa w każdym miejscu, które poda swój obszar (rozmowa, podgląd pliku). Na ekranach dotykowych go nie ma,
 * bo tam zaznaczenie ma już menu telefonu.
 */
import { useEffect, useRef, useState, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { Wiadomosc } from '../ui/ikony';
import { T } from '../i18n';
import { NIE_TRESC } from './doSchowka';
import { doCytatu } from './fragment';

const WYSOKOSC = 36;
const ODSTEP = 8;
const POL_SZEROKOSCI = 84;
/** Po tych elementach w tekście jest przerwa, choć w samym drzewie strony nie ma między nimi spacji. */
const BLOKI = 'p, li, td, th, tr, pre, br, div, h1, h2, h3, h4, h5, h6';

/** Kawałki listy i tabeli rozdzielone tak, żeby w jednej linii dalej było widać, gdzie się kończy pozycja. */
function rozdziel(x: Element) {
  const znak = x.matches('td, th') ? ',' : x.matches('tr, li') ? ';' : '';
  x.after(x.nextElementSibling && znak && !/[.,;:!?…]\s*$/.test(x.textContent ?? '') ? `${znak} ` : ' ');
}

/** Zaznaczony tekst bez napisów z przycisków, albo pusty napis, gdy zaznaczenie wychodzi poza obszar. */
export function zaznaczone(obszar: HTMLElement): { tekst: string; zakres: Range } | null {
  const s = document.getSelection();
  if (!s || s.isCollapsed || !s.rangeCount) return null;
  const zakres = s.getRangeAt(0);
  if (!obszar.contains(zakres.commonAncestorContainer)) return null;
  const kopia = zakres.cloneContents();
  for (const x of kopia.querySelectorAll(NIE_TRESC)) x.remove();
  for (const x of kopia.querySelectorAll(BLOKI)) rozdziel(x);
  const tekst = doCytatu(kopia.textContent ?? '');
  return tekst ? { tekst, zakres } : null;
}

/** Miejsce na przycisk: nad zaznaczeniem, a gdy nie ma tam miejsca, pod nim. Null: zaznaczenia nie widać. */
function miejsce(obszar: HTMLElement, zakres: Range): { x: number; y: number } | null {
  const okno = (obszar.closest('.ka-scroll') ?? obszar).getBoundingClientRect();
  const widac = [...zakres.getClientRects()].filter((r) => r.width > 0 && r.bottom > okno.top && r.top < okno.bottom);
  if (!widac.length) return null;
  const gora = widac.reduce((a, r) => (r.top < a.top ? r : a));
  const nad = gora.top - WYSOKOSC - ODSTEP;
  const pod = Math.max(...widac.map((r) => r.bottom)) + ODSTEP;
  const srodek = Math.max(gora.left, okno.left) / 2 + Math.min(gora.right, okno.right) / 2;
  return {
    x: Math.min(Math.max(srodek, okno.left + POL_SZEROKOSCI), okno.right - POL_SZEROKOSCI),
    y: nad >= okno.top ? nad : Math.min(pod, okno.bottom - WYSOKOSC - ODSTEP),
  };
}

export function ZapytajOFragment({
  obszar,
  onZapytaj,
  wiecej,
}: {
  obszar: RefObject<HTMLElement | null>;
  onZapytaj: (cytat: string) => void;
  /** „…” obok przycisku: reszta czynności na zaznaczeniu. */
  wiecej?: ReactNode;
}) {
  const [gdzie, setGdzie] = useState<{ x: number; y: number } | null>(null);
  const jest = useRef(false);
  jest.current = !!gdzie;
  useEffect(() => {
    if (window.matchMedia('(pointer: coarse)').matches) return;
    const policz = () => {
      const o = obszar.current;
      const z = o && zaznaczone(o);
      setGdzie(z ? miejsce(o, z.zakres) : null);
    };
    // Klik obok zdejmuje zaznaczenie dopiero po puszczeniu myszy, stąd chwila przerwy.
    const poMyszy = () => void window.setTimeout(policz, 0);
    const poKlawiszu = (e: KeyboardEvent) => (e.shiftKey || e.key === 'Shift' || e.metaKey || e.ctrlKey) && policz();
    const poZmianie = () => jest.current && document.getSelection()?.isCollapsed && setGdzie(null);
    const poPrzewinieciu = () => jest.current && policz();
    document.addEventListener('pointerup', poMyszy);
    document.addEventListener('keyup', poKlawiszu);
    document.addEventListener('selectionchange', poZmianie);
    document.addEventListener('scroll', poPrzewinieciu, { capture: true, passive: true });
    window.addEventListener('resize', poPrzewinieciu);
    return () => {
      document.removeEventListener('pointerup', poMyszy);
      document.removeEventListener('keyup', poKlawiszu);
      document.removeEventListener('selectionchange', poZmianie);
      document.removeEventListener('scroll', poPrzewinieciu, { capture: true });
      window.removeEventListener('resize', poPrzewinieciu);
    };
  }, [obszar]);
  if (!gdzie) return null;
  return createPortal(
    <div className="ka-fragment" style={{ left: gdzie.x, top: gdzie.y, height: WYSOKOSC }} onPointerDown={(e) => e.preventDefault()} onMouseDown={(e) => e.preventDefault()}>
      <button
        type="button"
        onClick={() => {
          const z = obszar.current && zaznaczone(obszar.current);
          setGdzie(null);
          if (!z) return;
          document.getSelection()?.removeAllRanges();
          onZapytaj(z.tekst);
        }}
      >
        <Wiadomosc size={16} aria-hidden="true" /> {T.fragment.zapytaj}
      </button>
      {wiecej}
    </div>,
    document.querySelector('.ka') ?? document.body,
  );
}
