/* Znak stanu przy każdym połączeniu: kropka i słowo „Działa”, „Nie działa”, „Sprawdzam…”. Znaczenie niesie słowo, nie kolor. */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiAi, type SkrzynkaPoczty, type StanSkrzynki } from '../onboarding/apiAi';
import { T } from '../i18n';
import type { Znak } from './opisStanu';
import './polaczenia.css';

export function StanPolaczenia({ znak }: { znak: Znak }) {
  return (
    <span className={`sp is-${znak}`} role="status">
      <i aria-hidden="true" />
      {T.polaczenia.znak[znak]}
    </span>
  );
}

export type StanySkrzynek = Record<string, StanSkrzynki | 'sprawdzam' | null>;

/** Prawdziwy stan każdej skrzynki, sprawdzany po otwarciu ekranu i na prośbę. Brak wpisu = jeszcze nie sprawdzona. */
export function useStanySkrzynek(skrzynki: SkrzynkaPoczty[] | null): [StanySkrzynek, (id: string) => Promise<void>] {
  const [stany, setStany] = useState<StanySkrzynek>({});
  const sprawdzane = useRef(new Set<string>());
  const sprawdz = useCallback(async (id: string) => {
    setStany((s) => ({ ...s, [id]: 'sprawdzam' }));
    const wynik = await apiAi.stanSkrzynki(id).catch(() => null);
    setStany((s) => ({ ...s, [id]: wynik }));
  }, []);
  useEffect(() => {
    for (const { id } of skrzynki ?? []) {
      if (sprawdzane.current.has(id)) continue;
      sprawdzane.current.add(id);
      void sprawdz(id);
    }
  }, [skrzynki, sprawdz]);
  return [stany, sprawdz];
}
