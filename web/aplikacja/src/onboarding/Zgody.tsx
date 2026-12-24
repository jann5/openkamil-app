/*
 * Dwie zgody przed płatnym zamówieniem, osobno i domyślnie puste (ekran planu i wznowienie zakończonego serwera).
 * Zdania przychodzą z oferty, bo zamówienie zapisuje dokładnie to, co człowiek przeczytał. Bez nich zostają robocze.
 */
import type { ReactNode } from 'react';
import { T } from '../i18n';
import { kawalkiZdania, ZGODY, type NazwaZgody, type Oferta, type ZaznaczoneZgody } from './serwery';

const Link = ({ adres, children }: { adres: string; children: ReactNode }) => (
  <a href={adres} target="_blank" rel="noopener noreferrer">
    {children}
  </a>
);

/** `data-pole` jest po to, żeby przycisk zamówienia umiał zaprowadzić do brakującej zgody. */
export default function Zgody({ oferta, zaznaczone, onZmiana, wskaz, opis }: { oferta: Oferta; zaznaczone: ZaznaczoneZgody; onZmiana: (z: NazwaZgody, jest: boolean) => void; wskaz: boolean; /** id zdania, które mówi, czego brakuje. */ opis?: string }) {
  const Z = T.serwer.plan.zgody;
  const zdanie = (z: NazwaZgody): ReactNode => {
    if (oferta.zgody) return kawalkiZdania(oferta.zgody[z]).map((k, i) => (k.adres ? <Link key={i} adres={k.adres}>{k.tekst}</Link> : k.tekst));
    if (z === 'od_razu') return Z.od_razu;
    return (
      <>
        {Z.akceptuje} {oferta.regulamin ? <Link adres={oferta.regulamin}>{Z.regulamin}</Link> : Z.regulamin}.
      </>
    );
  };
  return (
    <div className="ok-sr-zgody">
      {ZGODY.map((z) => {
        const brak = wskaz && !zaznaczone[z];
        return (
          <label key={z} className={`ok-zgoda${brak ? ' is-brak' : ''}`}>
            <input type="checkbox" data-pole={z} checked={zaznaczone[z]} aria-invalid={brak || undefined} aria-describedby={brak ? opis : undefined} onChange={(e) => onZmiana(z, e.target.checked)} />
            <span>{zdanie(z)}</span>
          </label>
        );
      })}
    </div>
  );
}
