/*
 * Własny serwer: model z Ollamy albo LM Studio na innym komputerze w sieci właściciela. Człowiek wpisuje jego adres,
 * a program rozpoznaje serwer. Na naszym hostingu serwer odmawia odpowiedzi i nic tu nie widać.
 */
import { useCallback, useEffect, useId, useState, type FormEvent } from 'react';
import { apiAi, type AdresModelu } from './apiAi';
import { trescBledu } from './bledyApi';
import { Spinner } from './PolaczKonto';
import { T } from '../i18n';

const L = T.konta.wSieci;

export function ModelWSieci({ onOk, onOdlaczono }: { onOk: () => void; onOdlaczono: (zostalo: number) => void }) {
  const [adresy, setAdresy] = useState<AdresModelu[] | null>(null);
  const [adres, setAdres] = useState('');
  const [zajety, setZajety] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  const id = useId();

  const wczytaj = useCallback(
    () =>
      apiAi.adresyModeli().then(
        (a) => (setAdresy(a), a.length),
        () => (setAdresy(null), 0),
      ),
    [],
  );
  useEffect(() => void wczytaj(), [wczytaj]);

  const zrob = (praca: () => Promise<unknown>, potem: (ile: number) => void) => {
    setZajety(true);
    setBlad(null);
    praca()
      .then(wczytaj)
      .then(potem)
      .catch((e: unknown) => setBlad(trescBledu(e)))
      .finally(() => setZajety(false));
  };
  const wyslij = (e: FormEvent) => {
    e.preventDefault();
    if (adres.trim() && !zajety) zrob(() => apiAi.dodajAdresModelu(adres.trim()), () => (setAdres(''), onOk()));
  };

  if (!adresy) return null;
  return (
    <details className="ok-nie-dziala" open={adresy.length > 0 || undefined}>
      <summary>{L.tytul}</summary>
      <p>{L.opis}</p>
      {adresy.map((a) => (
        <p key={a.serwer} className="ok-wsieci-wpis">
          <span>
            <b>{a.nazwa}</b> <small>{a.adres.replace('http://', '')}</small>
          </span>
          <button type="button" className="ok-small" disabled={zajety} aria-label={L.odlaczNazwe(a.nazwa)} onClick={() => zrob(() => apiAi.usunAdresModelu(a.serwer), onOdlaczono)}>
            {L.odlacz}
          </button>
        </p>
      ))}
      <form className="ok-field" onSubmit={wyslij}>
        <label htmlFor={id}>{L.pole}</label>
        <span className="ok-inline">
          <input id={id} type="text" inputMode="url" autoCapitalize="none" autoComplete="off" spellCheck={false} placeholder={L.przyklad} value={adres} onChange={(e) => setAdres(e.target.value)} />
          <button type="submit" className="ok-small" disabled={!adres.trim() || zajety}>
            {zajety ? <><Spinner /><span className="ok-sr">{T.wspolne.laczy}</span></> : T.wspolne.polacz}
          </button>
        </span>
      </form>
      {blad && <p role="alert">{blad}</p>}
    </details>
  );
}
