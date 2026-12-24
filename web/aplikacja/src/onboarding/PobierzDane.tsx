/*
 * „Pobierz moje dane”: Kamil pakuje wszystko w jeden plik .zip, a otwiera go tylko ta przeglądarka, która o niego poprosiła.
 * Pakowanie trwa bez tego okna. Można je zamknąć i wrócić później.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { T } from '../i18n';
import { odpytuj } from '../app/odpytuj';
import { rozmiar } from '../app/Pliki';
import { Spinner } from './PolaczKonto';
import { Pytanie } from './TwojSerwer';
import { zapisz } from './paczka.mjs';
import { kluczPaczki, odbierzPaczke, odebrana, stanPaczki, zamowPaczke } from './paczkaApi';
import { dataZGodzina, type Paczka, type Serwer } from './serwery';
import { BladSerwerow, kodBledu, powodBledu, tekstBledu, teraz } from './serweryApi';

export default function PobierzDane({ s, onWejscie, onSwiezo, onClose }: { s: Serwer; onWejscie: () => void; /** Potrzebny świeży link z maila. */ onSwiezo: () => void; onClose: () => void }) {
  const D = T.serwer.panel.paczka;
  /** undefined = jeszcze nie wiemy, null = nigdy nie zamawiano. */
  const [paczka, setPaczka] = useState<Paczka | null | undefined>(undefined);
  const [klucz, setKlucz] = useState<CryptoKey | null>(null);
  const [swiezo, setSwiezo] = useState(false);
  const [zamawiam, setZamawiam] = useState(false);
  const [postep, setPostep] = useState<number | null>(null);
  const [plik, setPlik] = useState<Blob | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const przerwij = useRef(new AbortController());
  useEffect(() => {
    const p = new AbortController();
    przerwij.current = p;
    return () => p.abort();
  }, []);

  const nie = useCallback(
    (e: unknown) => {
      if (przerwij.current.signal.aborted) return;
      if (powodBledu(e) === 'zaloguj_mailem') return setSwiezo(true);
      if (kodBledu(e) === 401) return onWejscie();
      setBlad(e instanceof BladSerwerow ? tekstBledu(e) : D.niePobrano);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const przyjmij = useCallback(async (p: Paczka | null) => {
    setKlucz(p ? await kluczPaczki(p.id) : null);
    setPaczka(p);
  }, []);
  useEffect(() => void stanPaczki(s.id).then(przyjmij, nie), [s.id, przyjmij, nie]);
  const pakuje = paczka?.stan === 'przygotowuje';
  useEffect(() => (pakuje ? odpytuj({ coMs: 4000, pobierz: () => stanPaczki(s.id), wynik: przyjmij }) : undefined), [pakuje, s.id, przyjmij]);

  const zamow = () => {
    if (zamawiam) return;
    setBlad(null);
    setZamawiam(true);
    zamowPaczke(s.id)
      .then(przyjmij)
      .catch(nie)
      .finally(() => setZamawiam(false));
  };
  const nazwa = () => D.plik(new Date(teraz()).toLocaleDateString('sv-SE'));
  const pobierz = async (p: Extract<Paczka, { stan: 'gotowa' }>, k: CryptoKey) => {
    if (postep !== null) return;
    setBlad(null);
    setPostep(0);
    try {
      const b = await odbierzPaczke(s.id, p, k, (u) => setPostep(Math.floor(u * 100)), przerwij.current.signal);
      if (przerwij.current.signal.aborted) return;
      zapisz(b, nazwa());
      setPlik(b);
      void odebrana(s.id, p.id);
    } catch (e) {
      nie(e);
      // Mogła wygasnąć w trakcie: okno ma od razu proponować nową.
      void stanPaczki(s.id).then(przyjmij, () => {});
    } finally {
      setPostep(null);
    }
  };

  const alert = blad && (
    <p role="alert" className="ok-err">
      {blad}
    </p>
  );
  if (swiezo)
    return (
      <Pytanie tytul={D.tytul} przycisk={T.serwer.wejscie.wyslij} onTak={onSwiezo} onClose={onClose}>
        <p>{D.potwierdz}</p>
      </Pytanie>
    );
  if (plik)
    return (
      <Pytanie tytul={D.zapisane} anuluj={T.wspolne.zamknij} przycisk={D.jeszczeRaz} onTak={() => zapisz(plik, nazwa())} onClose={onClose}>
        <p role="status">{D.pilnuj}</p>
      </Pytanie>
    );
  if (postep !== null)
    return (
      <Pytanie tytul={D.tytul} anuluj={T.wspolne.anuluj} onClose={onClose}>
        <p role="status">{D.pobieram}</p>
        <progress className="ok-sr-postep" max={100} value={postep} aria-label={D.pobieram} />
      </Pytanie>
    );
  if (paczka === undefined)
    return (
      <Pytanie tytul={D.tytul} anuluj={T.wspolne.zamknij} onClose={onClose}>
        {alert || (
          <p role="status" className="ok-sr-czekam">
            <Spinner /> {D.sprawdzam}
          </p>
        )}
      </Pytanie>
    );
  if (paczka && (paczka.stan === 'przygotowuje' || paczka.stan === 'gotowa') && !klucz)
    return (
      <Pytanie tytul={D.tytul} przycisk={D.nowa} wyl={zamawiam} onTak={zamow} onClose={onClose}>
        <p>{D.gdzieIndziej}</p>
        {alert}
      </Pytanie>
    );
  if (paczka?.stan === 'przygotowuje')
    return (
      <Pytanie tytul={D.tytul} anuluj={T.wspolne.zamknij} onClose={onClose}>
        <p role="status" className="ok-sr-czekam">
          <Spinner /> {D.pakuje}
        </p>
        <p>{D.wroc}</p>
      </Pytanie>
    );
  if (paczka?.stan === 'gotowa' && klucz)
    return (
      <Pytanie tytul={D.gotowa} anuluj={T.wspolne.zamknij} przycisk={D.pobierz(rozmiar(paczka.rozmiar))} onTak={() => void pobierz(paczka, klucz)} onClose={onClose}>
        <p>{D.czeka(dataZGodzina(paczka.wygasa))}</p>
        {alert}
      </Pytanie>
    );
  return (
    <Pytanie tytul={D.tytul} przycisk={paczka?.stan === 'blad' ? T.wspolne.sprobujPonownie : D.przygotuj} wyl={zamawiam} onTak={zamow} onClose={onClose}>
      <p>{D.co}</p>
      <p>{D.tylkoTu}</p>
      {alert || (paczka?.stan === 'blad' && <p className="ok-err">{D.nieudana}</p>) || (paczka?.stan === 'wygasla' && <p>{D.wygasla}</p>)}
    </Pytanie>
  );
}
