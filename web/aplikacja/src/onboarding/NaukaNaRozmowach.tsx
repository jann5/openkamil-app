/*
 * Jedno zdanie przed logowaniem do AI: kto na planie osobistym może uczyć się na rozmowach, i link do wyłącznika.
 * O tym, przy kim się pokazuje, decyduje serwer (providers/policy.py: źródło u dostawcy i data sprawdzenia).
 */
import { T } from '../i18n';
import type { KontoAi } from './apiAi';

export function NaukaNaRozmowach({ nauka }: { nauka: KontoAi['nauka'] }) {
  if (!nauka) return null;
  return (
    <p>
      {T.polaczKonto.nauka(nauka.firma)}
      {nauka.wylacznik && (
        <>
          {' '}
          <a className="ok-link" href={nauka.wylacznik} target="_blank" rel="noopener noreferrer">
            {T.polaczKonto.wylaczNauke}
          </a>
        </>
      )}
    </p>
  );
}
