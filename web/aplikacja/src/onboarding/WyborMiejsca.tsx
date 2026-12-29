/* „Gdzie ma działać Kamil?”: na tym komputerze za darmo albo na naszym serwerze całą dobę. Tylko gdy serwer da się kupić.
   O własnym serwerze mówi dopiero mały link przy ofercie (LinkWlasny.tsx) i wiersz w Ustawieniach. */
import type { ReactNode } from 'react';
import { ArrowRight, Desktop, HardDrives } from '@phosphor-icons/react';
import { T } from '../i18n';
import { wOknie } from './apiAi';
import { naTelefonie, SYSTEMY_APLIKACJI } from './kamilLokalnie';
import { MaszSerwer } from './Serwer';

/** Duży przycisk wyboru: ikona, nazwa i jedno zdanie. `znak`: ikona to znak marki, więc leży na białym. */
export function Route({ icon, title, detail, onClick, main, znak }: { icon: ReactNode; title: string; detail: ReactNode; znak?: boolean; onClick?: () => void; main?: boolean }) {
  return (
    <button type="button" className={`ok-route${main ? ' is-main' : ''}`} onClick={onClick}>
      <span className={`ok-route-icon${znak ? ' is-znak' : ''}`} aria-hidden="true">
        {icon}
      </span>
      <span className="ok-route-copy">
        <strong>{title}</strong>
        <small>{detail}</small>
      </span>
      <ArrowRight size={19} className="ok-route-arrow" aria-hidden="true" />
    </button>
  );
}

export default function WyborMiejsca({ onKomputer, onSerwer, onMam }: { onKomputer: () => void; onSerwer: () => void; onMam: () => void }) {
  const W = T.serwer.wybor;
  const telefon = naTelefonie();
  return (
    <>
      <ul className="ok-routes" aria-label={T.kreator.gdzie.miejsce}>
        <li>
          <Route
            icon={<Desktop size={23} />}
            title={telefon ? W.komputerZTelefonu : W.komputer}
            detail={wOknie() ? T.kreator.gdzie.komputerWAplikacji : telefon ? T.kreator.gdzie.komputerZTelefonu(SYSTEMY_APLIKACJI) : W.komputerOpis(SYSTEMY_APLIKACJI)}
            onClick={onKomputer}
          />
        </li>
        <li>
          <Route icon={<HardDrives size={23} />} title={W.serwer} detail={W.serwerOpis} onClick={onSerwer} />
        </li>
      </ul>
      <MaszSerwer onMam={onMam} />
    </>
  );
}
