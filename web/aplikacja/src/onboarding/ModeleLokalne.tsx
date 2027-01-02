/*
 * Modele na tym komputerze (Ollama, LM Studio): wiersze „użyj jednym kliknięciem” pod listą kont do zalogowania.
 * Serwer mówi, co teraz działa (GET /ai/lokalne). Człowiek może włączyć program przy otwartym oknie, więc po powrocie
 * do niego pytamy jeszcze raz. Gdy nic nie działa, nic tu nie widać.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiAi, type KontoAi, type ProgramLokalny } from './apiAi';
import { trescBledu } from './bledyApi';
import { PostepProgramu, Spinner } from './PolaczKonto';
import { odpytuj } from '../app/odpytuj';
import { pobieranieZ, type Pobieranie } from '../app/pobieranie';
import { Laptop } from '../ui/ikony';
import { T } from '../i18n';

const L = T.konta.lokalny;

type Props = {
  klasa: string;
  ikona: number;
  /** Kafelek z samą nazwą, jak na ekranie pierwszego konta. */
  kafel?: boolean;
  /** Na tym samym ekranie łączy się już inne konto. */
  zajete?: boolean;
  /** Zmienia się, gdy człowiek wybrał na tym samym ekranie inne AI: łączenie modelu jest wtedy porzucone. */
  innyWybor?: number;
  onStart?: () => void;
  onOk: (k: KontoAi) => void;
};

export function ModeleLokalne({ klasa, ikona, kafel, zajete, innyWybor, onStart, onOk }: Props) {
  const [programy, setProgramy] = useState<ProgramLokalny[] | null>(null);
  const [laczy, setLaczy] = useState<string | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [pobieranie, setPobieranie] = useState<Pobieranie | null>(null);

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

  // Model z komputera obsługuje Codex. Gdy go brakuje, serwer pobiera go przed połączeniem.
  useEffect(() => {
    if (laczy) return odpytuj({ coMs: 1000, pobierz: () => apiAi.status('lokalny', laczy), wynik: (k) => setPobieranie(pobieranieZ(k)) });
    setPobieranie(null);
  }, [laczy]);

  // Codex może się pobierać minutę. Wybór innego AI albo zamknięcie okna porzuca łączenie: wynik nie zmienia już ekranu.
  const wToku = useRef<string | null>(null);
  const numer = useRef(0);
  useEffect(
    () => () => {
      numer.current += 1;
      if (wToku.current) void apiAi.anuluj('lokalny', wToku.current).catch(() => {});
      wToku.current = null;
      setLaczy(null);
      setBlad(null);
    },
    [innyWybor],
  );

  const uzyj = (serwer: string) => {
    onStart?.();
    const moja = (numer.current += 1);
    wToku.current = serwer;
    setLaczy(serwer);
    setBlad(null);
    apiAi
      .dodajLokalny(serwer)
      .then((k) => numer.current === moja && onOk(k))
      .catch((e: unknown) => {
        if (numer.current !== moja) return;
        setBlad(trescBledu(e));
        wczytaj();
      })
      .finally(() => {
        if (numer.current !== moja) return;
        wToku.current = null;
        setLaczy(null);
      });
  };

  if (!programy) return null;
  const doDodania = programy.filter((p) => !p.polaczony);
  return (
    <>
      {doDodania.map((p) => (
        <button key={p.serwer} type="button" className={klasa} onClick={() => uzyj(p.serwer)} disabled={zajete || laczy !== null}>
          {kafel ? <span className="ok-tile"><Laptop size={ikona} /></span> : <Laptop size={ikona} />}
          <span className="ok-row-id">
            <b>{kafel ? p.nazwa : L.uzyj(p.nazwa)}</b>
            {p.powod ? <small>{p.powod}</small> : !kafel && <small>{L.opis}</small>}
          </span>
          {laczy === p.serwer && <Spinner />}
        </button>
      ))}
      {pobieranie && <PostepProgramu nazwa="Codex" stan={pobieranie} />}
      {blad && <p role="alert">{blad}</p>}
    </>
  );
}
