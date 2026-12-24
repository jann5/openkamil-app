/*
 * Aplikacja na komputerze po „Zamów serwer”: zapłata idzie w przeglądarce, a tu człowiek widzi prawdziwy stan z centrali,
 * od czekania na zapłatę, przez „Szykujemy”, do „Twój serwer”. Aplikacja zna tylko klucz swojego kliknięcia.
 */
import { useEffect, useRef, useState } from 'react';
import { odpytuj } from '../app/odpytuj';
import { T } from '../i18n';
import EtapySerwera from './EtapySerwera';
import { Spinner } from './PolaczKonto';
import Rama from './Rama';
import { krokZakupu, type StanSerwera } from './serwery';
import { linkDoSerwera, linkDoZaplaty, stanKlikniecia, zakupZAplikacji, zapiszZakupZAplikacji } from './serweryApi';
import { adresNapisz } from './TwojSerwer';
import { DaneSerwera } from './WyborPlanu';

type Odpowiedz = { stan: StanSerwera; dluzej: boolean };
const CO_MS = 4000;

export default function ZakupZAplikacji({ onPlan, onWroc }: { onPlan: () => void; onWroc: () => void }) {
  const W = T.serwer.wPrzegladarce;
  const Z = T.serwer.zamowienie;
  const [z] = useState(zakupZAplikacji);
  const [o, setO] = useState<Odpowiedz | null>(null);
  const [cisza, setCisza] = useState(false);
  const naPlan = useRef(onPlan);
  naPlan.current = onPlan;
  useEffect(() => {
    if (!z) return naPlan.current();
    let zywy = true;
    const pobierz = () =>
      stanKlikniecia(z.klik).then(
        (x) => {
          if (!zywy) return;
          setCisza(false);
          const krok = krokZakupu(z, x, Date.now());
          if (krok === 'od_nowa') {
            zapiszZakupZAplikacji(null);
            return naPlan.current();
          }
          if (krok !== 'placi') zapiszZakupZAplikacji({ ...z, oplacone: true });
          setO(x);
        },
        () => zywy && setCisza(true),
      );
    void pobierz();
    const stop = odpytuj({ coMs: CO_MS, pobierz, wynik: () => undefined });
    return () => {
      zywy = false;
      stop();
    };
  }, [z]);
  if (!z) return null;

  const nieSprawdzono = cisza && (
    <p role="status" className="ok-sr-drobne">
      {Z.nieSprawdzono}
    </p>
  );
  const doSerwera = (napis: string, klasa = 'ok-save ok-pobierz') => (
    <a className={klasa} href={linkDoSerwera()} target="_blank" rel="noopener noreferrer">
      {napis}
    </a>
  );
  const krok = o ? krokZakupu(z, o, Date.now()) : z.oplacone ? 'sprawdzam' : 'placi';

  if (krok === 'sprawdzam')
    return (
      <Rama ekran="serwer/moj" tytul={T.serwer.panel.tytul} intro={cisza ? undefined : T.serwer.panel.wczytuje} wstecz={onWroc} auto>
        {nieSprawdzono}
        <div className="ok-actions">{doSerwera(W.moj.przycisk)}</div>
      </Rama>
    );
  if (krok === 'szykujemy' && (o?.stan === 'oplacone' || o?.stan === 'uruchamianie'))
    return (
      <Rama ekran="serwer/szykujemy" tytul={Z.szykujemy.tytul} intro={Z.szykujemy.intro} wstecz={onWroc} auto>
        <EtapySerwera stan={o.stan} />
        {nieSprawdzono}
      </Rama>
    );
  if (krok === 'klopot') {
    const t = o?.stan === 'blad' ? Z.blad : Z.dluzej;
    return (
      <Rama ekran={`serwer/${o?.stan === 'blad' ? 'blad' : 'dluzej'}`} tytul={t.tytul} intro={t.intro} wstecz={onWroc} auto>
        <ul className="ok-serwer-punkty">
          {(o?.stan === 'blad' ? Z.bezpieczne : Z.bezpieczne.slice(0, 2)).map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
        {nieSprawdzono}
        <div className="ok-actions">
          {doSerwera(W.moj.zrezygnuj, 'ok-later')}
          <a className="ok-save ok-pobierz" href={adresNapisz()}>
            {T.serwer.napisz}
          </a>
        </div>
      </Rama>
    );
  }
  if (krok === 'moj' && o) {
    const S = T.serwer.panel.stan;
    const intro = o.stan === 'dziala' ? W.moj.dziala : o.stan === 'do_usuniecia' ? W.moj.koniec : S[o.stan === 'zalegla_platnosc' ? 'zalega' : (o.stan as keyof typeof S)]?.opis;
    return (
      <Rama ekran="serwer/moj" tytul={T.serwer.panel.tytul} intro={intro} wstecz={onWroc} auto>
        {z.sprzet && (
          <div className="ok-sr-dane">
            <DaneSerwera s={z.sprzet} />
          </div>
        )}
        {nieSprawdzono}
        <div className="ok-actions">{doSerwera(W.moj.przycisk)}</div>
      </Rama>
    );
  }
  return (
    <Rama ekran="serwer/przegladarka" tytul={W.czekam.tytul} intro={W.czekam.intro} wstecz={onWroc} auto>
      <p role="status" className="ok-sr-czekam">
        <Spinner /> {W.czekam.stan}
      </p>
      {nieSprawdzono}
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onPlan}>
          {W.czekam.wroc}
        </button>
        <a className="ok-save ok-pobierz" href={linkDoZaplaty(z.klik, z.plan)} target="_blank" rel="noopener noreferrer">
          {W.czekam.jeszczeRaz}
        </a>
      </div>
    </Rama>
  );
}
