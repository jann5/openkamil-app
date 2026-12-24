/*
 * „Odstąp od umowy” przez pierwsze 14 dni: jedno potwierdzenie, a potem od razu „przyjęte”. Kwotę zwrotu liczy centrala.
 */
import { useState } from 'react';
import { T } from '../i18n';
import { Pytanie } from './TwojSerwer';
import { DNI_NA_POWROT, kwota, type Serwer } from './serwery';
import { kodBledu, odstap, tekstBledu } from './serweryApi';

export default function Odstapienie({ s, bezDanych, onWejscie, onZmiana, onClose }: { s: Serwer; bezDanych: boolean; onWejscie: () => void; onZmiana: () => void; onClose: () => void }) {
  const O = T.serwer.panel.pytanieOdstap;
  // To, co człowiek przeczytał przed kliknięciem, zostaje na ekranie, choć stan serwera już się zmienił.
  const [ruszyl] = useState(() => !!s.ostatniaKopia || (s.stan !== 'oplacone' && s.stan !== 'uruchamianie'));
  const [zwrot] = useState(() => s.odstapienieZwrot && kwota(s.odstapienieZwrot.kwota, s.odstapienieZwrot.waluta));
  const [spor] = useState(() => s.spor);
  const [bez] = useState(bezDanych);
  const [trwa, setTrwa] = useState(false);
  const [gotowe, setGotowe] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const tak = () => {
    if (trwa) return;
    setTrwa(true);
    setBlad(null);
    odstap(s.id).then(
      () => {
        setGotowe(true);
        onZmiana();
      },
      (e: unknown) => {
        if (kodBledu(e) === 401) return onWejscie();
        setTrwa(false);
        setBlad(tekstBledu(e));
      },
    );
  };
  const oZwrocie = spor ? T.serwer.panel.zwrot[spor === 'trwa' ? 'spor' : 'bank'] : O.zwrot(zwrot);
  const oDanych = ruszyl && !bez ? [O.dane(DNI_NA_POWROT)] : [];
  if (gotowe)
    return (
      <Pytanie tytul={O.gotowe} anuluj={T.wspolne.zamknij} onClose={onClose}>
        <p role="status">{O.mail}</p>
        <p>{oZwrocie}</p>
        {oDanych.map((p) => (
          <p key={p}>{p}</p>
        ))}
      </Pytanie>
    );
  return (
    <Pytanie tytul={O.tytul} przycisk={O.przycisk} grozne wyl={trwa} onTak={tak} onClose={onClose}>
      <ul className="ok-serwer-punkty">
        {[bez ? O.poUsunieciu : O.stop, oZwrocie, ...oDanych, O.potwierdzenie].map((p) => (
          <li key={p}>{p}</li>
        ))}
      </ul>
      {trwa && <p role="status">{O.wysylam}</p>}
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
    </Pytanie>
  );
}
