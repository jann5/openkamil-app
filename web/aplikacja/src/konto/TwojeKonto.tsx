/*
 * Konto po wejściu samym mailem, gdy ta przeglądarka nie ma połączonego Kamila: prośba o usunięcie, jej stan i „Odwołaj”.
 * Z tego urządzenia nic nie dzieje się od razu: kto wszedł tylko przez skrzynkę, mógł wejść do cudzej.
 */
import { useState } from 'react';
import { T } from '../i18n';
import { odwolajZmiane, usunKonto, wyloguj, type MojeKonto } from '../onboarding/kontoUrzadzenia';
import Rama from '../onboarding/Rama';
import { bladZmiany, opisZmiany } from './dane';
import { gdzieZmiana } from './typy';
import './konto.css';

export default function TwojeKonto({ konto, onZmiana, onWylogowano, onWstecz }: { konto: MojeKonto; /** Konto trzeba wczytać od nowa. */ onZmiana: () => Promise<void>; onWylogowano: () => void; onWstecz: () => void }) {
  const U = T.kontoKamila.ustawienia;
  const [pytaBez, setPyta] = useState(false);
  const [pracuje, setPracuje] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const zmiana = gdzieZmiana(konto);
  const zrob = async (f: () => Promise<unknown>, potem: () => void | Promise<void>) => {
    if (pracuje) return;
    setPracuje(true);
    setBlad(null);
    try {
      await f();
      setPyta(false);
      await potem();
    } catch (e) {
      setBlad(bladZmiany(e).tekst);
    }
    setPracuje(false);
  };
  const usun = () => zrob(async () => (await usunKonto()).usuniete, onZmiana);
  const trwa = konto.zmiana ? opisZmiany(konto.zmiana) : null;
  const pyta = pytaBez && !trwa;
  return (
    <Rama ekran={pyta ? 'konto/usun' : 'konto/twoje'} tytul={pyta ? U.usunPytanie : U.twojeKonto} intro={konto.mail} wstecz={pyta ? () => setPyta(false) : onWstecz} komputer auto>
      {trwa && (
        <section className="kn-czeka" role="status">
          <h2>{trwa.tytul}</h2>
          <p>{trwa.opis}</p>
        </section>
      )}
      {!trwa && <p>{pyta ? (konto.potwierdza ? U.usunBezTamtego(konto.potwierdza.nazwa) : U.usunCzeka) : U.twojeKontoOpis}</p>}
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
      <div className="ok-actions">
        {pyta ? (
          <>
            <button type="button" className="ok-later" onClick={() => setPyta(false)}>
              {T.wspolne.anuluj}
            </button>
            <button type="button" className="ok-save" disabled={pracuje} onClick={() => void usun()}>
              {U.poprosUsun}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="ok-later" disabled={pracuje} onClick={() => void zrob(wyloguj, onWylogowano)}>
              {U.wyloguj}
            </button>
            {trwa ? (
              <button type="button" className="ok-save" disabled={pracuje} onClick={() => void zrob(odwolajZmiane, onZmiana)}>
                {U.odwolaj}
              </button>
            ) : (
              zmiana !== 'nic' && (
                <button type="button" className="ok-later" disabled={pracuje} onClick={() => setPyta(true)}>
                  {U.usun}
                </button>
              )
            )}
          </>
        )}
      </div>
    </Rama>
  );
}
