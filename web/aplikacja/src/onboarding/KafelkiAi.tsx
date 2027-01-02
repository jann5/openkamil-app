/*
 * Wybór AI jako kafelki: znak i nazwa, bez opisów, od dwóch do sześciu pozycji na jednym ekranie. Listę daje serwer Kamila
 * (dostawcyAi.ts), kolejność poKolei() z app/pierwszeKonto.ts. O własnym koncie mówi jedno zdanie pod kafelkami.
 */
import { useSyncExternalStore, type ReactNode } from 'react';
import type { DostawcaZLogowaniem } from './apiAi';
import { AI_NAME } from './data';
import { Spinner } from './PolaczKonto';
import { BrandColor, type BrandId } from '../ui/Brand';
import { T } from '../i18n';
import './kafelkiAi.css';

/** Jedno zdanie o koncie, raz na ekranie wyboru AI. */
export const PotrzebneKonto = () => <p className="ok-ai-konto">{T.serwer.wybor.kontoAi}</p>;

/* Tytuł stoi w ramce ekranu, a logowanie w PierwszeKonto pod nią. W trakcie logowania tytuł mówi, co zrobić teraz. */
let tytulLogowania: string | null = null;
const sluchacze = new Set<() => void>();
export function ustawTytulLogowania(t: string | null) {
  tytulLogowania = t;
  sluchacze.forEach((f) => f());
}
const sluchajTytulu = (f: () => void) => {
  sluchacze.add(f);
  return () => void sluchacze.delete(f);
};

export function TytulKont() {
  return <>{useSyncExternalStore(sluchajTytulu, () => tytulLogowania) ?? T.kreator.ai.tytulAplikacja}</>;
}

export const KafleAi = ({ children }: { children: ReactNode }) => (
  <div className="ok-ai-kafle" role="group" aria-label={T.kreator.ai.kontoAi}>
    {children}
  </div>
);

type Kafelek = {
  ai: DostawcaZLogowaniem;
  /** Bez zaznaczenia tam, gdzie klik od razu łączy. */
  wybrany?: boolean;
  /** Druga linia, np. mail konta z tego komputera. */
  podpis?: string;
  trwa?: boolean;
  onClick: () => void;
  disabled?: boolean;
};

export function KafelekAi({ ai, wybrany, podpis, trwa, onClick, disabled }: Kafelek) {
  return (
    <button type="button" className="ok-ai-kafel" aria-pressed={wybrany} aria-busy={trwa} onClick={onClick} disabled={disabled}>
      <span className="ok-tile">
        {trwa ? <Spinner /> : <BrandColor id={ai as BrandId} size={26} />}
      </span>
      <b>{AI_NAME[ai]}</b>
      {podpis && <small title={podpis}>{podpis}</small>}
    </button>
  );
}
