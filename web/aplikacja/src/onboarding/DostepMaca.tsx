/*
 * Ostatni krok w aplikacji na Macu: sterowanie i widok ekranu, dwie listy jedna po drugiej. Ustawienia systemowe
 * i okienko z podpowiedzią otwiera aplikacja (desktop/zgody-maca.js). Reszta zgód jest w Ustawieniach.
 */
import { useEffect, useRef, type ReactNode } from 'react';
import { Check, Desktop, Folder, Kalendarz, Kursor, Mikrofon, Osoba } from '../ui/ikony';
import { T } from '../i18n';
import { Spinner } from './PolaczKonto';
import { useDostepMaca } from './useDostepMaca';
import { jestCoZalatwic, NA_START, naStart, wszystkoJest, type ZgodaMaca } from './zgodyMaca';

export const IKONY_ZGOD: Record<ZgodaMaca, ReactNode> = {
  sterowanie: <Kursor size={20} />,
  ekran: <Desktop size={20} />,
  pliki: <Folder size={20} />,
  kalendarz: <Kalendarz size={20} />,
  kontakty: <Osoba size={20} />,
  mikrofon: <Mikrofon size={20} />,
};
/** Tyle widać komplet „Gotowe”, zanim przejdziemy dalej. */
const BRAWO_MS = 900;

/** Zapowiedź list w Ustawieniach znika, gdy aplikacja działa z obrazu dysku: wtedy jest tylko jeden krok, pod listą. */
export function WstepDostepu() {
  return useDostepMaca().stan?.przenies ? null : <>{T.dostepMaca.intro}</>;
}

export function DostepMaca({ onDone }: { onDone: () => void }) {
  const D = T.dostepMaca;
  const { stan: calosc, blad, zalatw } = useDostepMaca();
  const stan = calosc && naStart(calosc);
  const probowal = useRef(false);
  const komplet = stan !== null && !stan.trwa && wszystkoJest(stan);
  const dalej = useRef(onDone);
  dalej.current = onDone;
  useEffect(() => {
    if (!komplet) return;
    // Wszystko było już wcześniej (np. ponowna konfiguracja): nie ma o co prosić.
    const t = window.setTimeout(() => dalej.current(), probowal.current ? BRAWO_MS : 0);
    return () => window.clearTimeout(t);
  }, [komplet]);

  const start = (lista: ZgodaMaca[] = [...NA_START]) => {
    probowal.current = true;
    zalatw(lista);
  };
  const trwa = Boolean(stan?.trwa);
  const zalatwi = stan !== null && jestCoZalatwic(stan);
  return (
    <>
      <ul className="ok-list ok-dostep">
        {(stan?.wiersze ?? NA_START.map((id) => ({ id, stan: null }))).map((w) => (
          <li key={w.id} className="ok-row">
            <span className="ok-tile" aria-hidden="true">
              {IKONY_ZGOD[w.id]}
            </span>
            <span className="ok-row-id">
              <b>{D.wiersze[w.id].nazwa}</b>
              <small>{D.wiersze[w.id].opis}</small>
            </span>
            {w.stan === 'jest' ? (
              <span className="ok-done">
                <Check size={14} aria-hidden="true" />
                {D.jest}
              </span>
            ) : w.stan === 'zablokowane' && !stan?.przenies ? (
              <button type="button" className="ok-later" disabled={trwa} onClick={() => start([w.id])}>
                {D.wUstawieniach}
              </button>
            ) : w.stan === 'nieznane' ? (
              <small className="ok-dostep-nie">{D.nieznane}</small>
            ) : null}
          </li>
        ))}
      </ul>
      <p className={stan?.przenies ? 'ok-dostep-info is-wazne' : 'ok-dostep-info'} role={stan?.przenies ? 'alert' : undefined}>
        {stan?.przenies ? D.przenies : D.pyta}
      </p>
      {blad && <p role="alert">{D.blad}</p>}
      <div className="ok-actions">
        {(trwa || zalatwi || (stan === null && !blad)) && (
          <button type="button" className="ok-later" onClick={onDone}>
            {D.pozniej}
          </button>
        )}
        {trwa ? (
          <button type="button" className="ok-save" disabled>
            <Spinner /> {D.trwa}
          </button>
        ) : zalatwi || (stan === null && !blad) ? (
          <button type="button" className="ok-save" disabled={!stan} onClick={() => start()}>
            {probowal.current ? D.dokoncz : D.daj}
          </button>
        ) : (
          <button type="button" className="ok-save" onClick={onDone}>
            {T.wspolne.dalej}
          </button>
        )}
      </div>
    </>
  );
}
