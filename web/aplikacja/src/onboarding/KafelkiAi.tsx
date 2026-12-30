/*
 * Wybór AI jako kafelki: znak i nazwa, bez opisów, od dwóch do sześciu pozycji na jednym ekranie. Listę daje serwer Kamila
 * (dostawcyAi.ts), kolejność poKolei() z app/pierwszeKonto.ts. O własnym koncie mówi jedno zdanie pod kafelkami.
 */
import type { ReactNode } from 'react';
import type { DostawcaZLogowaniem } from './apiAi';
import { AI_NAME } from './data';
import { useDostawcyAi } from './dostawcyAi';
import { BrandColor, type BrandId } from '../ui/Brand';
import { T } from '../i18n';
import './kafelkiAi.css';

/** Jedno zdanie o koncie, raz na ekranie wyboru AI. */
export const PotrzebneKonto = () => <p className="ok-ai-konto">{T.serwer.wybor.kontoAi}</p>;

/** „Claude albo ChatGPT” tylko wtedy, gdy to cały wybór. */
export function TytulKont() {
  const dostawcy = useDostawcyAi();
  const dwa = dostawcy.length === 2 && dostawcy.includes('claude') && dostawcy.includes('chatgpt');
  return <>{dwa ? T.kreator.ai.tytulDwa : T.kreator.ai.tytulAplikacja}</>;
}

export const KafleAi = ({ children }: { children: ReactNode }) => (
  <div className="ok-ai-kafle" role="group" aria-label={T.kreator.ai.kontoAi}>
    {children}
  </div>
);

export function KafelekAi({ ai, wybrany, onClick, disabled }: { ai: DostawcaZLogowaniem; wybrany: boolean; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" className="ok-ai-kafel" aria-pressed={wybrany} onClick={onClick} disabled={disabled}>
      <span className="ok-tile">
        <BrandColor id={ai as BrandId} size={26} />
      </span>
      <b>{AI_NAME[ai]}</b>
    </button>
  );
}
