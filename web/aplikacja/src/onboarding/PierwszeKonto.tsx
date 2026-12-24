/*
 * Ekran „Połącz swoje konto Claude albo ChatGPT” przy pierwszym uruchomieniu aplikacji (i na pulpicie, dopóki żadne konto
 * nie jest połączone). Jeden przycisk na dostawcę: konto już zalogowane na tym komputerze łączy się od razu, a gdy go nie
 * ma, ten sam przycisk otwiera logowanie w przeglądarce. Bez pola „Nazwa konta”: przy pierwszym koncie nie ma czego odróżniać.
 */
import { useEffect, useRef, useState } from 'react';
import { apiAi, type DostawcaZLogowaniem, type KontoAi, type KontoZKomputera } from './apiAi';
import { AI_NAME } from './data';
import { ModeleLokalne } from './ModeleLokalne';
import { Logowanie, Spinner } from './PolaczKonto';
import { BrandColor, type BrandId } from '../ui/Brand';
import { przyciskiKont } from '../app/pierwszeKonto';
import { useDostawcyAi } from './dostawcyAi';
import { T } from '../i18n';

const OPIS: Record<DostawcaZLogowaniem, string> = {
  claude: T.kreator.pierwsze.subClaude,
  chatgpt: T.kreator.pierwsze.subChatgpt,
  gemini: T.kreator.ai.subGemini,
  copilot: T.kreator.ai.subCopilot,
  grok: T.kreator.ai.subGrok,
};

export function PierwszeKonto({ onOk }: { onOk: (k: KontoAi) => void }) {
  const [lokalne, setLokalne] = useState<KontoZKomputera[] | null>(null);
  const [laczy, setLaczy] = useState<DostawcaZLogowaniem | null>(null);
  const [nieUdalo, setNieUdalo] = useState(false);
  const [logowanie, setLogowanie] = useState<DostawcaZLogowaniem | null>(null);
  const dostawcy = useDostawcyAi();
  // Kliknięcie, zanim Kamil sprawdzi komputer, czeka na wynik, a nie otwiera niepotrzebnego logowania.
  const sprawdzenie = useRef<Promise<KontoZKomputera[]> | null>(null);
  const zywy = useRef(true);

  useEffect(() => {
    zywy.current = true;
    sprawdzenie.current ??= apiAi.komputer().catch(() => []);
    void sprawdzenie.current.then((l) => zywy.current && setLokalne(l));
    return () => {
      zywy.current = false;
    };
  }, []);

  const zaloguj = (d: DostawcaZLogowaniem) => {
    setNieUdalo(false);
    setLogowanie(d);
  };
  const polacz = async (d: DostawcaZLogowaniem) => {
    setLogowanie(null);
    setNieUdalo(false);
    setLaczy(d);
    const jest = (await sprawdzenie.current)?.some((k) => k.dostawca === d);
    try {
      if (jest) {
        const konto = await apiAi.uzyjKomputera(d);
        if (zywy.current) onOk(konto);
        return;
      }
    } catch {
      // Konto z komputera nie działa (np. wygasło): nie zostawiamy człowieka z błędem, tylko otwieramy zwykłe logowanie.
      if (zywy.current) setNieUdalo(true);
    } finally {
      if (zywy.current) setLaczy(null);
    }
    if (zywy.current) setLogowanie(d);
  };

  const P = T.kreator.pierwsze;
  const przyciski = przyciskiKont(dostawcy, lokalne ?? []);
  return (
    <div className="ok-pierwsze">
      <p className="ok-pierwsze-lead">{P.lead}</p>
      <section className="ok-pierwsze-lokalne" aria-label={T.kreator.ai.kontoAi}>
        {przyciski.map(({ dostawca: d, lokalne: k }) => (
          <div key={d} className="ok-pierwsze-inne">
            <button type="button" className={`ok-pierwsze-btn${k ? ' is-glowny' : ''}`} onClick={() => void polacz(d)} disabled={laczy !== null || logowanie === d}>
              <span className="ok-tile">
                <BrandColor id={d as BrandId} size={22} />
              </span>
              <span className="ok-row-id">
                <b>{P.polacz(AI_NAME[d])}</b>
                <small>{k ? P.bezLogowania(k.tozsamosc) : OPIS[d]}</small>
              </span>
              {laczy === d && <Spinner />}
            </button>
            {logowanie === d && (
              <>
                {nieUdalo && <p role="status">{P.nieUdaloZKomputera}</p>}
                <Logowanie ai={d} bezKomputera odRazu onAnuluj={() => setLogowanie(null)} onOk={onOk} />
              </>
            )}
            {k && logowanie !== d && laczy === null && (
              <small>
                <button type="button" className="ok-link" onClick={() => zaloguj(d)}>
                  {P.inneKonto(AI_NAME[d])}
                </button>
              </small>
            )}
          </div>
        ))}
        <ModeleLokalne klasa="ok-pierwsze-btn" ikona={22} kafel onOk={onOk} />
      </section>
      {lokalne !== null && !przyciski.some((p) => p.lokalne) && (
        <details className="ok-nie-dziala">
          <summary>{P.nieMam}</summary>
          <p>{P.nieMamOpis}</p>
          <p>
            <a className="ok-small" href="https://claude.ai/upgrade" target="_blank" rel="noopener noreferrer">
              {P.zalozClaude}
            </a>{' '}
            <a className="ok-small" href="https://chatgpt.com" target="_blank" rel="noopener noreferrer">
              {P.zalozChatgpt}
            </a>
          </p>
        </details>
      )}
    </div>
  );
}
