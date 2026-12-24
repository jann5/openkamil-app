/* „Gdzie ma działać Kamil?”: na tym komputerze za darmo albo na serwerze całą dobę. Tylko gdy serwer da się kupić. */
import type { ReactNode } from 'react';
import { ArrowRight, Desktop, HardDrives } from '@phosphor-icons/react';
import { T } from '../i18n';
import { wAplikacji } from './apiAi';
import { naTelefonie, SYSTEMY_APLIKACJI } from './kamilLokalnie';
import { MaszSerwer } from './Serwer';

/** Duży przycisk wyboru: ikona, nazwa i jedno zdanie. */
export function Route({ icon, title, detail, onClick, main }: { icon: ReactNode; title: string; detail: string; onClick?: () => void; main?: boolean }) {
  return (
    <button type="button" className={`ok-route${main ? ' is-main' : ''}`} onClick={onClick}>
      <span className="ok-route-icon" aria-hidden="true">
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
            detail={wAplikacji() ? T.kreator.gdzie.komputerWAplikacji : telefon ? T.kreator.gdzie.komputerZTelefonu(SYSTEMY_APLIKACJI) : W.komputerOpis(SYSTEMY_APLIKACJI)}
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
