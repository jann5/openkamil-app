/*
 * Modele na tym komputerze (Ollama, LM Studio): wiersze „użyj jednym kliknięciem” pod listą kont do zalogowania.
 * Serwer mówi, co teraz działa (GET /ai/lokalne). Człowiek może włączyć program przy otwartym oknie, więc po powrocie
 * do niego pytamy jeszcze raz. Gdy nic nie działa, zostaje jedno zdanie, co zrobić.
 */
import { useCallback, useEffect, useState } from 'react';
import { apiAi, type KontoAi, type ProgramLokalny } from './apiAi';
import { trescBledu } from './bledyApi';
import { Spinner } from './PolaczKonto';
import { Laptop } from '../ui/ikony';
import { T } from '../i18n';

const L = T.konta.lokalny;

export function ModeleLokalne({ klasa, ikona, kafel, onOk }: { klasa: string; ikona: number; /** Ikona w kafelku, jak na ekranie pierwszego konta. */ kafel?: boolean; onOk: (k: KontoAi) => void }) {
  const [programy, setProgramy] = useState<ProgramLokalny[] | null>(null);
  const [laczy, setLaczy] = useState<string | null>(null);
  const [blad, setBlad] = useState<string | null>(null);

  const wczytaj = useCallback(() => {
    apiAi
      .lokalne()
      .then(setProgramy)
      .catch(() => setProgramy(null)); // serwer zespołu albo starszy Kamil: nie ma o czym mówić
  }, []);
  useEffect(() => {
    wczytaj();
    window.addEventListener('focus', wczytaj);
    return () => window.removeEventListener('focus', wczytaj);
  }, [wczytaj]);

  const uzyj = (serwer: string) => {
    setLaczy(serwer);
    setBlad(null);
    apiAi
      .dodajLokalny(serwer)
      .then(onOk)
      .catch((e: unknown) => {
        setBlad(trescBledu(e));
        wczytaj();
      })
      .finally(() => setLaczy(null));
  };

  if (!programy) return null;
  const doDodania = programy.filter((p) => !p.polaczony);
  if (!programy.length) return <p className="ok-lokalne-info">{L.podpowiedz}</p>;
  return (
    <>
      {doDodania.map((p) => (
        <button key={p.serwer} type="button" className={klasa} onClick={() => uzyj(p.serwer)} disabled={laczy !== null}>
          {kafel ? <span className="ok-tile"><Laptop size={ikona} /></span> : <Laptop size={ikona} />}
          <span className="ok-row-id">
            <b>{L.uzyj(p.nazwa)}</b>
            <small>{p.powod ?? L.opis}</small>
          </span>
          {laczy === p.serwer && <Spinner />}
        </button>
      ))}
      {blad && <p role="alert">{blad}</p>}
    </>
  );
}
