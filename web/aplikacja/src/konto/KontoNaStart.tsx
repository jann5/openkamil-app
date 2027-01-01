/* Pierwszy start nowej instalacji: najpierw konto, potem wybór AI. Kto używał Kamila wcześniej, tego ekranu nie widzi. */
import { useEffect, useState, type ReactNode } from 'react';
import { apiAi } from '../onboarding/apiAi';
import Rama from '../onboarding/Rama';
import WejscieMailem from './WejscieMailem';
import LogowanieKonta, { drogaOkna } from './LogowanieKonta';
import { ekranNaStart } from './typy';

const POZNIEJ = 'ok-konto-pozniej';
/** Kamil na tym komputerze odpowiada od razu. Gdy milczy, konto nie może wstrzymać startu. */
const CZEKAJ_MS = 3000;

/** Czy ktoś już tu z Kamilem pracował. Pamięć okna bywa pusta także u niego, na przykład po jej wyczyszczeniu. */
const uzywany = () =>
  Promise.all([apiAi.wybrane().catch(() => null), apiAi.spisRozmow('', 1, '', '0').catch(() => null)]).then(([w, r]) => !!w || !!r?.rozmowy.length);

/** Ekran, który ma stać zamiast kreatora, albo null, gdy konto jest już załatwione lub nowe łączenie wyłączone. */
export function useKontoNaStart(nowaInstalacja: boolean): ReactNode {
  const [co, setCo] = useState<'sprawdza' | 'pyta' | 'gdzie' | 'nic'>(() => (nowaInstalacja && !localStorage.getItem(POZNIEJ) ? 'sprawdza' : 'nic'));
  useEffect(() => {
    if (co !== 'sprawdza') return;
    const t = window.setTimeout(() => setCo('nic'), CZEKAJ_MS);
    Promise.all([apiAi.urzadzenia.stan(), uzywany()]).then(
      ([s, u]) => setCo((byl) => (byl !== 'sprawdza' ? byl : ekranNaStart(s.wlaczone ? s : { wlaczone: false }, u))),
      () => setCo((byl) => (byl === 'sprawdza' ? 'nic' : byl)),
    );
    return () => clearTimeout(t);
  }, [co]);
  if (co === 'nic') return null;
  if (co === 'sprawdza') return <Rama ekran="konto/czekam" tytul="" pusta />;
  const pozniej = () => {
    localStorage.setItem(POZNIEJ, '1');
    setCo('nic');
  };
  if (co === 'gdzie') return <WejscieMailem okno={{ tylkoGdySa: true, onTen: () => setCo('nic') }} />;
  return <LogowanieKonta droga={drogaOkna} onGotowe={() => setCo('gdzie')} onPozniej={pozniej} />;
}
