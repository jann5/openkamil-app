import { useCallback, useEffect, useState } from 'react';
import { apiAi, type EmotkaOddania } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';
import { BladWczytania } from './BladWczytania';
import { UstGrupa, UstWiersz, Wybor } from './czesci';

interface Props {
  /** Podłączony kluczami własnej aplikacji Slacka: uprawnienia zmienia się tam, a nie jednym przyciskiem. */
  reczny: boolean;
  czekam: boolean;
  /** Ponowne „Zezwól” w Slacku: starsza instalacja dostaje menu wiadomości, a Kamil cały czas działa. */
  onOdswiez: () => void;
}

const O = T.komunikatory.oddaj;
/** Nazwy emotek nie mają wielkich liter ani spacji, więc te dwa wybory nigdy nie zderzą się z emotką. */
const INNA = 'INNA';
const WYLACZONA = 'WYLACZONA';

/** Nowe uprawnienia w Slacku (gdy ich brak) i dwie drogi, którymi człowiek oddaje Kamilowi wiadomość w Slacku: menu wiadomości i emotka (src/openkamil/oddaj.py). */
export function OddajKamilowi({ reczny, czekam, onOdswiez }: Props) {
  const [dane, setDane] = useState<EmotkaOddania | null>(null);
  const [brakuje, setBrakuje] = useState<string[]>([]);
  const [menu, setMenu] = useState<boolean | null>(null);
  const [inna, setInna] = useState<string | null>(null);
  const [zapis, setZapis] = useState(false);
  const [blad, setBlad] = useState('');

  const wczytaj = useCallback(async () => {
    try {
      setDane(await apiAi.emotkaOddania());
      setBlad('');
    } catch (e) {
      setBlad(trescBledu(e, O.nieWczytano));
    }
  }, []);
  useEffect(() => {
    void wczytaj();
    // Gdy tego nie wiemy, zostają same emotki: podpowiedź o menu, którego może nie być, tylko myli.
    apiAi.nowosci().then((l) => setMenu(l.some((n) => n.id === 'menu' && n.wlaczona))).catch(() => undefined);
  }, [wczytaj]);
  useEffect(() => {
    if (czekam) return; // po „Allow” pytamy Slacka jeszcze raz i wiersz sam znika
    let aktualne = true;
    // Gdy tego nie wiemy, wiersza nie ma: nie prosimy o klikanie, które może nic nie dać.
    apiAi.uprawnieniaSlacka().then((u) => aktualne && setBrakuje(u.brakuje)).catch(() => undefined);
    return () => {
      aktualne = false;
    };
  }, [czekam]);

  const zapisz = async (emotka: string | null) => {
    setZapis(true);
    setBlad('');
    try {
      setDane(await apiAi.zapiszEmotkeOddania(emotka));
      setInna(null);
    } catch (e) {
      setBlad(trescBledu(e, O.nieZapisano));
    } finally {
      setZapis(false);
    }
  };

  const e = dane?.emotka ?? null;
  const znane = dane?.propozycje ?? [];
  const opcje = [
    ...znane.map((p) => ({ id: p.nazwa, nazwa: `${p.znak} :${p.nazwa}:` })),
    ...(e && !znane.some((p) => p.nazwa === e) ? [{ id: e, nazwa: `:${e}:` }] : []),
    { id: INNA, nazwa: O.inna },
    { id: WYLACZONA, nazwa: O.wylaczona },
  ];
  const zmien = (v: string) => {
    setBlad('');
    if (v === INNA) setInna('');
    else void zapisz(v === WYLACZONA ? null : v);
  };

  const odswiez = !reczny && (
    <button type="button" className="ka-pill is-ghost is-sm" disabled={czekam} onClick={onOdswiez}>
      {czekam ? O.czekam : O.odswiez}
    </button>
  );

  return (<>
    {brakuje.length > 0 && (
      <UstGrupa>
        <UstWiersz nazwa={O.wiecej} opis={reczny ? O.wiecejReczny(brakuje.join(', ')) : O.wiecejOpis}>{odswiez}</UstWiersz>
      </UstGrupa>
    )}
    <UstGrupa tytul={O.tytul}>
      {menu !== null && <UstWiersz nazwa={O.menu} opis={menu ? O.menuOpis : O.menuWylaczone} />}
      {menu && <UstWiersz nazwa={O.brakMenu} opis={reczny ? O.brakMenuReczny : O.brakMenuOpis}>{odswiez}</UstWiersz>}
      {dane && (
        <UstWiersz nazwa={O.nazwa} opis={e ? O.opis : O.opisWylaczona}>
          <Wybor wartosc={inna !== null ? INNA : (e ?? WYLACZONA)} opcje={opcje} onZmien={zmien} etykieta={O.nazwa} />
        </UstWiersz>
      )}
      {inna !== null && (
        <UstWiersz nazwa={O.nazwaInnej} opis={O.nazwaInnejOpis}>
          <form className="ka-oddaj" onSubmit={(z) => { z.preventDefault(); void zapisz(inna); }}>
            <input className="ks-input" value={inna} onChange={(z) => setInna(z.target.value)} placeholder=":tada:" aria-label={O.nazwaInnej} autoComplete="off" spellCheck={false} autoFocus required />
            <button type="submit" className="ka-pill is-sm" disabled={zapis || !inna.trim()}>{O.zapisz}</button>
          </form>
        </UstWiersz>
      )}
      {blad && (dane ? <p role="alert" className="kk-blad">{blad}</p> : <BladWczytania blad={blad} onPonow={wczytaj} />)}
    </UstGrupa>
  </>);
}
