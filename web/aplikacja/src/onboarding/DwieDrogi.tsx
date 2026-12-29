/*
 * „Gdzie ma pracować Kamil?”: serwer całą dobę albo ten komputer. Dwie karty tej samej wielkości i z tym samym jednym kliknięciem.
 * Serwer jest pierwszy i wyróżniony. Na karcie: nazwa, jedno zdanie, cena i przycisk. Cena zawsze z oferty centrali.
 * Pokazuje się tylko, gdy serwer da się kupić (ofertaSprzedazy).
 */
import { useId, type ReactNode } from 'react';
import { T } from '../i18n';
import { Desktop, HardDrives, Laptop } from '../ui/ikony';
import { wOknie } from './apiAi';
import { naMacu, WINDOWS_GOTOWY } from './kamilLokalnie';
import { kwota, type Oferta } from './serwery';
import './dwieDrogi.css';

/** „149 zł miesięcznie”, z dopiskiem „netto” tylko wtedy, gdy sprzedawca dolicza VAT. */
export function cenaNaKarcie(o: Oferta): string {
  const plan = o.plany[0];
  return `${kwota(plan.cenaNetto, plan.waluta)} ${T.serwer.plan.naOkres[o.vat][plan.okres]}`;
}

function Droga({ ikona, tytul, znaczek, korzysc, cena, dopisek, przycisk, glowna, onClick }: { ikona: ReactNode; tytul: string; znaczek?: string; korzysc: string; cena: string; /** Tylko to, bez czego człowiek wybrałby źle: brak miejsc na serwerze albo „tylko Mac”. */ dopisek?: string; przycisk: string; glowna?: boolean; onClick: () => void }) {
  const id = useId();
  return (
    <button type="button" className={`ok-droga${glowna ? ' is-main' : ''}`} onClick={onClick} aria-labelledby={`${id}t`} aria-describedby={`${id}o`}>
      <span className="ok-droga-gora" id={`${id}t`}>
        <span className="ok-route-icon" aria-hidden="true">
          {ikona}
        </span>
        <strong>{tytul}</strong>
        {znaczek && <em>{znaczek}</em>}
      </span>
      <span className="ok-droga-opis" id={`${id}o`}>
        <span>{korzysc}</span>
        <b>{cena}</b>
        {dopisek && <small>{dopisek}</small>}
      </span>
      <span className="ok-droga-dalej" aria-hidden="true">
        {przycisk}
      </span>
    </button>
  );
}

export default function DwieDrogi({ oferta, telefon, onSerwer, onKomputer }: { oferta: Oferta; telefon?: boolean; onSerwer: () => void; onKomputer: () => void }) {
  const W = T.serwer.wybor;
  return (
    <>
    <ul className="ok-drogi" aria-label={T.kontoKamila.gdzie.tytul}>
      <li>
        <Droga
          ikona={<HardDrives size={23} />}
          tytul={W.serwer}
          znaczek={oferta.wolne ? W.polecamy : undefined}
          korzysc={W.serwerOpis}
          cena={cenaNaKarcie(oferta)}
          dopisek={oferta.wolne ? undefined : (oferta.powod ?? T.serwer.plan.brakMaszyn)}
          przycisk={oferta.wolne ? W.wybieramSerwer : W.zobaczSerwer}
          glowna={oferta.wolne}
          onClick={onSerwer}
        />
      </li>
      <li>
        <Droga
          ikona={telefon ? <Desktop size={23} /> : <Laptop size={23} />}
          tytul={telefon ? W.komputerZTelefonu : W.komputer}
          korzysc={W.komputerOpis}
          cena={W.zaDarmo}
          dopisek={telefon || wOknie() || WINDOWS_GOTOWY || naMacu() ? undefined : W.komputerTylkoMac}
          przycisk={W.wybieramKomputer}
          glowna={!oferta.wolne}
          onClick={onKomputer}
        />
      </li>
    </ul>
    <p className="ok-drogi-konto">{W.kontoAi}</p>
    </>
  );
}
