/*
 * Ekran „Połącz swoje konto…” przy pierwszym uruchomieniu aplikacji (i na pulpicie, dopóki żadne konto nie jest połączone).
 * Kafelek na dostawcę, a pod nimi jeden przycisk: konto już zalogowane na tym komputerze łączy się od razu, a gdy go nie
 * ma, ten sam przycisk otwiera logowanie w przeglądarce. Bez pola „Nazwa konta”: przy pierwszym koncie nie ma czego odróżniać.
 */
import { useEffect, useRef, useState } from 'react';
import { apiAi, type DostawcaZLogowaniem, type KontoAi, type KontoZKomputera } from './apiAi';
import { AI_NAME } from './data';
import { ModeleLokalne } from './ModeleLokalne';
import { Logowanie, Spinner } from './PolaczKonto';
import { KafelekAi, KafleAi, PotrzebneKonto } from './KafelkiAi';
import { przyciskiKont } from '../app/pierwszeKonto';
import { useDostawcyAi } from './dostawcyAi';
import { T } from '../i18n';

export function PierwszeKonto({ onOk }: { onOk: (k: KontoAi) => void }) {
  const [lokalne, setLokalne] = useState<KontoZKomputera[] | null>(null);
  const [laczy, setLaczy] = useState<DostawcaZLogowaniem | null>(null);
  const [wybor, setWybor] = useState<DostawcaZLogowaniem | null>(null);
  const [nieUdalo, setNieUdalo] = useState(false);
  const [logowanie, setLogowanie] = useState<DostawcaZLogowaniem | null>(null);
  const dostawcy = useDostawcyAi();
  // Kliknięcie, zanim Kamil sprawdzi komputer, czeka na wynik, a nie otwiera niepotrzebnego logowania.
  const sprawdzenie = useRef<Promise<KontoZKomputera[]> | null>(null);
  const zywy = useRef(true);
  // Liczy się tylko ostatni wybór: łączenie porzucone dla innego kafelka nie otwiera strony ani nie zmienia ekranu.
  const wybory = useRef(0);
  const [innyWybor, setInnyWybor] = useState(0);
  const porzuc = () => {
    wybory.current += 1;
    if (laczy) void apiAi.anuluj(laczy).catch(() => {});
    setLaczy(null);
    setLogowanie(null);
    setNieUdalo(false);
  };

  useEffect(() => {
    zywy.current = true;
    sprawdzenie.current ??= apiAi.komputer().catch(() => []);
    void sprawdzenie.current.then((l) => zywy.current && setLokalne(l));
    return () => {
      zywy.current = false;
    };
  }, []);

  const zaloguj = (d: DostawcaZLogowaniem) => {
    setInnyWybor((n) => n + 1);
    setNieUdalo(false);
    setLogowanie(d);
  };
  const polacz = async (d: DostawcaZLogowaniem) => {
    const moj = (wybory.current += 1);
    const aktualny = () => zywy.current && wybory.current === moj;
    setInnyWybor((n) => n + 1);
    setLogowanie(null);
    setNieUdalo(false);
    setLaczy(d);
    const jest = (await sprawdzenie.current)?.some((k) => k.dostawca === d);
    if (!aktualny()) return;
    try {
      if (jest) {
        const konto = await apiAi.uzyjKomputera(d);
        if (aktualny()) onOk(konto);
        return;
      }
    } catch {
      // Konto z komputera nie działa (np. wygasło): nie zostawiamy człowieka z błędem, tylko otwieramy zwykłe logowanie.
      if (aktualny()) setNieUdalo(true);
    } finally {
      if (aktualny()) setLaczy(null);
    }
    if (aktualny()) setLogowanie(d);
  };

  const P = T.kreator.pierwsze;
  const przyciski = przyciskiKont(dostawcy, lokalne ?? []);
  // Kto ma już konto na tym komputerze, ma je od razu zaznaczone i łączy jednym kliknięciem.
  const wybrany = przyciski.find((p) => p.dostawca === wybor) ?? (wybor ? null : przyciski.find((p) => p.lokalne)) ?? null;
  const wybierz = (d: DostawcaZLogowaniem) => {
    if (wybrany?.dostawca !== d) porzuc();
    setInnyWybor((n) => n + 1);
    setNieUdalo(false);
    setWybor(d);
  };
  return (
    <div className="ok-pierwsze">
      <KafleAi>
        {przyciski.map(({ dostawca: d }) => (
          <KafelekAi key={d} ai={d} wybrany={wybrany?.dostawca === d} onClick={() => wybierz(d)} />
        ))}
        <ModeleLokalne klasa="ok-ai-kafel" ikona={26} kafel innyWybor={innyWybor} onStart={porzuc} onOk={onOk} />
      </KafleAi>
      {/* Dopiero po sprawdzeniu komputera, żeby zdanie nie mignęło komuś, kto ma już konto. */}
      {lokalne !== null && !wybrany?.lokalne && !logowanie && <PotrzebneKonto />}
      {wybrany && (
        <div className="ok-ai-panel" key={wybrany.dostawca}>
          {logowanie === wybrany.dostawca ? (
            <>
              {nieUdalo && <p role="status">{P.nieUdaloZKomputera}</p>}
              <Logowanie ai={wybrany.dostawca} bezKomputera odRazu onAnuluj={() => setLogowanie(null)} onOk={onOk} />
            </>
          ) : (
            <>
              {wybrany.lokalne && <p>{P.bezLogowania(wybrany.lokalne.tozsamosc)}</p>}
              <button type="button" className="ok-small is-dark" onClick={() => void polacz(wybrany.dostawca)} disabled={laczy !== null}>
                {laczy ? <Spinner /> : null} {P.polacz(AI_NAME[wybrany.dostawca])}
              </button>
              {wybrany.lokalne && laczy === null && (
                <button type="button" className="ok-link" onClick={() => zaloguj(wybrany.dostawca)}>
                  {P.inneKonto(AI_NAME[wybrany.dostawca])}
                </button>
              )}
            </>
          )}
        </div>
      )}
      {lokalne !== null && !przyciski.some((p) => p.lokalne) && (
        <details className="ok-nie-dziala">
          <summary>{P.nieMam}</summary>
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
