/* Kopiowanie treści: przycisk pod odpowiedzią Kamila i zwykłe Cmd+C na zaznaczeniu. Co trafia do schowka: doSchowka.ts. */
import { useEffect, useState, type ReactNode, type RefObject } from 'react';
import { T } from '../i18n';
import { naHtml, naTekst, skopiuj, zDrzewa, zZakresu } from './doSchowka';

/** `children`: dalsze przyciski w tym samym rzędzie. */
export function KopiujOdpowiedz({ children }: { children?: ReactNode }) {
  const [stan, setStan] = useState<'' | 'ok' | 'blad'>('');
  const kopiuj = (przycisk: Element) => {
    const tresc = przycisk.closest('.ka-a')?.querySelector('.ka-md');
    if (!tresc) return setStan('blad');
    skopiuj(zDrzewa(tresc)).then(
      () => {
        setStan('ok');
        window.setTimeout(() => setStan(''), 2000);
      },
      () => setStan('blad'),
    );
  };
  return (
    <div className="ka-md-akcje">
      <button type="button" className="ka-pill is-ghost is-sm" onClick={(e) => kopiuj(e.currentTarget)}>
        {stan === 'ok' ? T.wspolne.skopiowano : T.wspolne.kopiuj}
      </button>
      {stan === 'blad' && <span role="alert">{T.ui.nieSkopiowano}</span>}
      {children}
    </div>
  );
}

/** Cmd+C w podanym obszarze daje samą treść, bez napisów z przycisków i bez kolorów okna. */
export function useCzystaKopia(obszar: RefObject<HTMLElement | null>) {
  useEffect(() => {
    const naKopie = (e: ClipboardEvent) => {
      const s = document.getSelection();
      if (e.defaultPrevented || !e.clipboardData || !s?.rangeCount || s.isCollapsed) return;
      if (e.target instanceof Element && e.target.matches('input, textarea, [contenteditable]')) return;
      const zakres = s.getRangeAt(0);
      if (!obszar.current?.contains(zakres.commonAncestorContainer)) return;
      const tresc = zZakresu(zakres);
      const tekst = naTekst(tresc);
      if (!tekst) return;
      e.preventDefault();
      e.clipboardData.setData('text/html', naHtml(tresc));
      e.clipboardData.setData('text/plain', tekst);
    };
    document.addEventListener('copy', naKopie);
    return () => document.removeEventListener('copy', naKopie);
  }, [obszar]);
}
