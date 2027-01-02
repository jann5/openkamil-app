/* Ustawienia › Dostęp do Maca: zgody macOS, które Kamil ma na tym Macu, i włączenie brakujących. Tylko w aplikacji na Macu. */
import type { ReactNode } from 'react';
import { useDostepMaca } from '../onboarding/useDostepMaca';
import { jestCoZalatwic, NA_LISCIE, type ZgodaMaca } from '../onboarding/zgodyMaca';
import { Desktop, Folder, Kalendarz, Kursor, Mikrofon, Osoba } from '../ui/ikony';
import { T } from '../i18n';
import { UstGrupa, UstStrona, UstWiersz } from './czesci';

const IKONY_ZGOD: Record<ZgodaMaca, ReactNode> = {
  sterowanie: <Kursor size={20} />,
  dysk: <Folder size={20} />,
  ekran: <Desktop size={20} />,
  kalendarz: <Kalendarz size={20} />,
  kontakty: <Osoba size={20} />,
  mikrofon: <Mikrofon size={20} />,
};

export function DostepWUstawieniach() {
  const D = T.dostepMaca;
  const { stan, blad, zalatw, napraw } = useDostepMaca();
  const wiersze = stan?.wiersze ?? [];
  return (
    <UstStrona tytul={D.strona} opis={D.stronaOpis}>
      {(blad || stan?.przenies) && <p role="alert">{stan?.przenies ? D.przenies : stan ? D.blad : D.nieznane}</p>}
      {stan && (
        <UstGrupa>
          {wiersze.map((w) => (
            <UstWiersz key={w.id} ikona={IKONY_ZGOD[w.id]} nazwa={D.wiersze[w.id].nazwa} opis={D.wiersze[w.id].opis}>
              {w.stan === 'jest' || w.stan === 'nieznane' ? (
                <>
                  {w.stan === 'jest' && napraw && NA_LISCIE.includes(w.id) && (
                    <button type="button" className="ka-pill is-ghost is-sm" disabled={stan.trwa || stan.przenies} onClick={() => napraw(w.id)}>
                      {D.nieDziala}
                    </button>
                  )}
                  <span className="ks-val">{w.stan === 'jest' ? D.wlaczone : D.nieznane}</span>
                </>
              ) : (
                <button type="button" className="ka-pill is-ghost is-sm" disabled={stan.trwa || stan.przenies} onClick={() => zalatw([w.id])}>
                  {w.stan === 'pytaj' ? D.wlacz : D.wUstawieniach}
                </button>
              )}
            </UstWiersz>
          ))}
        </UstGrupa>
      )}
      {stan && wiersze.filter((w) => w.stan === 'pytaj').length > 1 && jestCoZalatwic(stan) && (
        <button type="button" className="ka-pill ok-dostep-wszystkie" disabled={stan.trwa} onClick={() => zalatw()}>
          {stan.trwa ? D.trwa : D.wszystkie}
        </button>
      )}
    </UstStrona>
  );
}
