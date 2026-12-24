import { useCallback, useEffect, useState } from 'react';
import { apiAi, type NowoscDoWyprobowania } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi';
import { T } from '../i18n';
import { BladWczytania } from './BladWczytania';
import { Przelacznik, UstGrupa, UstWiersz } from './czesci';

const D = T.komunikatory.doWyprobowania;

/** Nowe funkcje Kamila w komunikatorach, każda z własnym przełącznikiem (src/openkamil/nowosci.py). */
export function DoWyprobowania() {
  const [lista, setLista] = useState<NowoscDoWyprobowania[] | null>(null);
  const [zapis, setZapis] = useState<string[]>([]);
  const [blad, setBlad] = useState('');

  const wczytaj = useCallback(async () => {
    try {
      setLista(await apiAi.nowosci());
      setBlad('');
    } catch (e) {
      setBlad(trescBledu(e, D.nieWczytano));
    }
  }, []);
  useEffect(() => {
    void wczytaj();
  }, [wczytaj]);

  const zmien = async (id: string, wlaczona: boolean) => {
    if (zapis.includes(id)) return;
    const pokaz = (wl: boolean) => setLista((l) => l && l.map((n) => (n.id === id ? { ...n, wlaczona: wl } : n)));
    setZapis((z) => [...z, id]);
    setBlad('');
    pokaz(wlaczona);
    try {
      pokaz(await apiAi.ustawNowosc(id, wlaczona));
    } catch (e) {
      pokaz(!wlaczona);
      setBlad(trescBledu(e, D.nieZapisano));
    } finally {
      setZapis((z) => z.filter((x) => x !== id));
    }
  };

  return (
    <UstGrupa tytul={D.tytul} opis={D.opis}>
      {lista?.map((n) => (
        <UstWiersz key={n.id} nazwa={n.etykieta} opis={n.opis}>
          <Przelacznik wl={n.wlaczona} onZmien={(wl) => void zmien(n.id, wl)} etykieta={n.etykieta} />
        </UstWiersz>
      ))}
      {blad && (lista ? <p role="alert" className="kk-blad">{blad}</p> : <BladWczytania blad={blad} onPonow={wczytaj} />)}
    </UstGrupa>
  );
}
