/* Wybrane konto AI zniknęło albo jest wylogowane: mówimy to wprost i dajemy wybór. Kamil sam nie przechodzi na inne konto. */
import { Warning } from '@phosphor-icons/react';
import { DOSTAWCA, type KontoAI } from './Ustawienia';
import type { KamilCtx } from './kontekst';
import { T } from '../i18n';

export function KlopotKonta({ klopot, wybierz }: { klopot: NonNullable<KamilCtx['klopotKonta']>; wybierz: (id: string) => void }) {
  const K = T.aplikacja.klopotKonta;
  const { rodzaj, dostawca, konto, inne, polacz } = klopot;
  const nazwa = (k: KontoAI) => `${DOSTAWCA[k.dostawca].nazwa} · ${k.nazwa}`;
  // Model na komputerze nie ma logowania: człowiek włącza program, a po powrocie do okna komunikat sam znika.
  const wylaczony = rodzaj === 'wylogowane' && dostawca === 'lokalny';
  return (
    <div className="ka-klopot" role="alert">
      <Warning size={16} weight="bold" aria-hidden="true" />
      <div>
        <p>{rodzaj === 'wylogowane' && konto ? (wylaczony ? K.programWylaczony(konto.nazwa) : K.wylogowane(nazwa(konto))) : K.brak(DOSTAWCA[dostawca].nazwa)}</p>
        <div className="ka-klopot-akcje">
          {!wylaczony && (
            <button type="button" className="ka-pill is-sm" onClick={polacz}>
              {K.polacz(DOSTAWCA[dostawca].nazwa)}
            </button>
          )}
          {inne.map((k) => (
            <button key={k.id} type="button" className="ka-pill is-ghost is-sm" onClick={() => wybierz(k.id)}>
              {K.pracujNa(nazwa(k))}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
