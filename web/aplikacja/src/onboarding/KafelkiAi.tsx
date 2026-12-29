/*
 * Wybór AI jako kafelki: znak i nazwa, bez opisów, od dwóch do sześciu pozycji na jednym ekranie. Listę daje serwer Kamila
 * (dostawcyAi.ts), kolejność poKolei() z app/pierwszeKonto.ts. Jaki plan jest potrzebny, widać dopiero po wybraniu kafelka.
 */
import type { ReactNode } from 'react';
import type { DostawcaZLogowaniem } from './apiAi';
import { AI_NAME } from './data';
import { useDostawcyAi } from './dostawcyAi';
import { BrandColor, type BrandId } from '../ui/Brand';
import { T } from '../i18n';
import './kafelkiAi.css';

export const PLAN_AI: Record<DostawcaZLogowaniem, string> = {
  claude: T.kreator.pierwsze.subClaude,
  chatgpt: T.kreator.pierwsze.subChatgpt,
  gemini: T.kreator.ai.subGemini,
  copilot: T.kreator.ai.subCopilot,
  cursor: T.kreator.ai.subCursor,
  grok: T.kreator.ai.subGrok,
};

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
