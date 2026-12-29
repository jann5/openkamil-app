/* „Gdzie ma pracować Kamil?”: na naszym serwerze całą dobę albo na tym komputerze za darmo. Tylko gdy serwer da się kupić.
   O własnym serwerze mówi dopiero mały link przy ofercie (LinkWlasny.tsx) i wiersz w Ustawieniach. */
import type { ReactNode } from 'react';
import { ArrowRight } from '@phosphor-icons/react';
import DwieDrogi from './DwieDrogi';
import { naTelefonie } from './kamilLokalnie';
import { MaszSerwer } from './Serwer';
import type { Oferta } from './serwery';

/** Duży przycisk wyboru: ikona, nazwa i jedno zdanie. `znak`: ikona to znak marki, więc leży na białym. */
export function Route({ icon, title, detail, onClick, main, znak }: { icon: ReactNode; title: string; detail?: ReactNode; znak?: boolean; onClick?: () => void; main?: boolean }) {
  return (
    <button type="button" className={`ok-route${main ? ' is-main' : ''}`} onClick={onClick}>
      <span className={`ok-route-icon${znak ? ' is-znak' : ''}`} aria-hidden="true">
        {icon}
      </span>
      <span className="ok-route-copy">
        <strong>{title}</strong>
        {detail && <small>{detail}</small>}
      </span>
      <ArrowRight size={19} className="ok-route-arrow" aria-hidden="true" />
    </button>
  );
}

export default function WyborMiejsca({ oferta, onKomputer, onSerwer, onMam }: { oferta: Oferta; onKomputer: () => void; onSerwer: () => void; onMam: () => void }) {
  return (
    <>
      <DwieDrogi oferta={oferta} telefon={naTelefonie()} onKomputer={onKomputer} onSerwer={onSerwer} />
      <MaszSerwer onMam={onMam} />
    </>
  );
}
