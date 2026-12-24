/*
 * Wznowienie serwera po końcu abonamentu. To nowa umowa, więc tak jak przy zakupie: cena, dwie zgody i przycisk z obowiązkiem zapłaty.
 */
import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { T } from '../i18n';
import { Spinner } from './PolaczKonto';
import { Pytanie } from './TwojSerwer';
import Zgody from './Zgody';
import { BEZ_ZGOD, brakujaceZgody, dzienPlatnosci, kwota, nastepnaPoZakupie, type Oferta, type Serwer } from './serwery';
import { adresWznowienia, kodBledu, ofertaWznowienia, powodBledu, tekstBledu } from './serweryApi';

/** Odmowy, po których ten sam przycisk nic nie da: zostaje droga do człowieka. */
const NIE_DA_SIE = ['nie_teraz', 'wylaczona', 'brak_maszyn'];

export default function Wznowienie({ s, onWejscie, onNieDaSie, onClose }: { s: Serwer; onWejscie: () => void; onNieDaSie: () => void; onClose: () => void }) {
  const P = T.serwer.plan;
  const W = T.serwer.panel.wznowienie;
  const komunikat = useId();
  const pola = useRef<HTMLDivElement>(null);
  const [oferta, setOferta] = useState<Oferta | null>(null);
  const [zgody, setZgody] = useState(BEZ_ZGOD);
  const [wskaz, setWskaz] = useState(false);
  const [trwa, setTrwa] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const wczytaj = useCallback(
    () =>
      ofertaWznowienia().then(
        // Bez zdań zgód centrala nie przyjmie wznowienia, więc nie udajemy, że się da.
        (o) => (o.zgody ? setOferta(o) : onNieDaSie()),
        (e: unknown) => setBlad(tekstBledu(e)),
      ),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  useEffect(() => void wczytaj(), [wczytaj]);

  const plan = oferta?.plany[0] ?? null;
  const cena = plan && kwota(plan.cenaNetto, plan.waluta);
  const braki = brakujaceZgody(zgody);
  const wznow = () => {
    if (trwa) return;
    setBlad(null);
    if (!oferta?.zgody) return void wczytaj();
    if (braki.length) {
      setWskaz(true);
      pola.current?.querySelector<HTMLInputElement>(`[data-pole="${braki[0]}"]`)?.focus();
      return;
    }
    setTrwa(true);
    adresWznowienia(s.id, oferta.zgody.wersja).then(
      (adres) => location.assign(adres),
      async (e: unknown) => {
        const powod = powodBledu(e);
        if (kodBledu(e) === 401) return onWejscie();
        if (powod && NIE_DA_SIE.includes(powod)) return onNieDaSie();
        if (powod === 'nowe_dokumenty') {
          setZgody(BEZ_ZGOD);
          setWskaz(false);
          await wczytaj();
        }
        setBlad(powod === 'nowe_dokumenty' ? tekstBledu(e) : `${tekstBledu(e)} ${P.nicNiePobrano}`);
        setTrwa(false);
      },
    );
  };
  const powod = wskaz && braki.length ? P.brakZgody[braki.length > 1 ? 'obie' : braki[0]] : blad;

  return (
    <Pytanie tytul={W.tytul} przycisk={oferta || !blad ? P.przycisk : T.wspolne.sprobujPonownie} wyl={trwa || (!oferta && !blad)} onTak={wznow} onClose={onClose}>
      <p>{W.opis}</p>
      {!oferta && !blad && (
        <p role="status" className="ok-sr-czekam">
          <Spinner /> {W.wczytuje}
        </p>
      )}
      {oferta && plan && cena && (
        <>
          <p className="ok-zakup-razem">
            <span>{P.dzis[oferta.vat]}</span> <b>{cena}</b>
          </p>
          <p>
            {oferta.vat === 'doliczany' && `${P.doliczamyVat} `}
            {P.potem[plan.okres](cena, dzienPlatnosci(plan.nastepna ? new Date(plan.nastepna) : nastepnaPoZakupie(plan.okres, new Date()), plan.okres))} {P.rezygnacja}
            {oferta.zwrot && ` ${oferta.zwrot}`}
          </p>
        </>
      )}
      {oferta && (
        <div ref={pola}>
          <Zgody oferta={oferta} zaznaczone={zgody} wskaz={wskaz} opis={komunikat} onZmiana={(z, jest) => setZgody((x) => ({ ...x, [z]: jest }))} />
        </div>
      )}
      {trwa ? (
        <p role="status">{P.otwieram}</p>
      ) : (
        powod && (
          <p id={komunikat} role="alert" className="ok-err">
            {powod}
          </p>
        )
      )}
    </Pytanie>
  );
}
