import { useCallback, useEffect, useRef, useState } from 'react';
import { mostZgod, type StanDostepu, type ZgodaMaca } from './zgodyMaca';

/** Stan zgód macOS, odświeżany po każdej zmianie w aplikacji i po powrocie do okna (człowiek mógł coś zmienić w Ustawieniach sam). */
export function useDostepMaca() {
  const [stan, setStan] = useState<StanDostepu | null>(null);
  const [blad, setBlad] = useState(false);
  const nr = useRef(0);
  const czytaj = useCallback(() => {
    const ja = ++nr.current; // liczy się tylko najnowsze pytanie: starsza odpowiedź mogłaby cofnąć ekran
    mostZgod()?.stan().then(
      (d) => ja === nr.current && (setStan(d), setBlad(false)),
      () => ja === nr.current && setBlad(true),
    );
  }, []);
  useEffect(() => {
    czytaj();
    const stop = mostZgod()?.naZmiane(czytaj);
    window.addEventListener('focus', czytaj);
    return () => {
      nr.current++;
      stop?.();
      window.removeEventListener('focus', czytaj);
    };
  }, [czytaj]);
  const zrob = (praca?: Promise<StanDostepu>) => {
    setBlad(false);
    setStan((d) => d && { ...d, trwa: true });
    praca?.then(czytaj, () => {
      czytaj();
      setBlad(true);
    });
  };
  const zalatw = (lista?: ZgodaMaca[]) => zrob(mostZgod()?.zalatw(lista));
  const napraw = mostZgod()?.napraw && ((id: ZgodaMaca) => zrob(mostZgod()?.napraw?.(id)));
  return { stan, blad, zalatw, napraw };
}
