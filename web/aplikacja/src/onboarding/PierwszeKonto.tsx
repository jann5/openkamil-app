/*
 * Ekran „Którego AI używasz?” przy pierwszym uruchomieniu aplikacji (i na pulpicie, dopóki żadne konto nie jest połączone).
 * Kafelek na dostawcę i jedno kliknięcie: konto już zalogowane na tym komputerze łączy się od razu, ale tylko gdy jego mail
 * było widać na kafelku. Bez maila najpierw pytamy, a gdy konta nie ma, otwiera się logowanie w przeglądarce.
 * Bez pola „Nazwa konta”: przy pierwszym koncie nie ma czego odróżniać.
 */
import { useEffect, useRef, useState } from 'react';
import { apiAi, type DostawcaZLogowaniem, type KontoAi, type KontoZKomputera } from './apiAi';
import { AI_NAME } from './data';
import { ModeleLokalne } from './ModeleLokalne';
import { Logowanie } from './PolaczKonto';
import { KafelekAi, KafleAi, PotrzebneKonto, ustawTytulLogowania } from './KafelkiAi';
import { przyciskiKont } from '../app/pierwszeKonto';
import { useDostawcyAi } from './dostawcyAi';
import { T } from '../i18n';

export function PierwszeKonto({ onOk, onPozniej }: { onOk: (k: KontoAi) => void; onPozniej?: () => void }) {
  const [lokalne, setLokalne] = useState<KontoZKomputera[] | null>(null);
  const [laczy, setLaczy] = useState<DostawcaZLogowaniem | null>(null);
  // Konto z komputera łączy się na serwerze i nie da się tego przerwać: do wyniku nie ma innego wyboru.
  const [zajete, setZajete] = useState(false);
  const [nieUdalo, setNieUdalo] = useState(false);
  const [logowanie, setLogowanie] = useState<DostawcaZLogowaniem | null>(null);
  const [czeka, setCzeka] = useState(false);
  // Konto z tego komputera, którego maila człowiek nie widział, gdy klikał: logowanie proponuje je osobnym przyciskiem.
  const [propozycja, setPropozycja] = useState<KontoZKomputera | null>(null);
  // „Zaloguj się innym kontem”: kafelki pomijają konta zalogowane na tym komputerze.
  const [inne, setInne] = useState(false);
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
    setZajete(false);
    setLogowanie(null);
    setCzeka(false);
    setPropozycja(null);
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

  const polacz = async (d: DostawcaZLogowaniem) => {
    porzuc(); // poprzedni kafelek, jeśli jeszcze się łączył
    const moj = (wybory.current += 1);
    const aktualny = () => zywy.current && wybory.current === moj;
    setInnyWybor((n) => n + 1);
    setLaczy(d);
    const zMailem = lokalne?.some((k) => k.dostawca === d && k.tozsamosc);
    const jest = inne ? undefined : (await sprawdzenie.current)?.find((k) => k.dostawca === d);
    if (!aktualny()) return;
    if (jest && !zMailem) {
      setLaczy(null);
      setPropozycja(jest);
      setLogowanie(d);
      return;
    }
    try {
      if (jest) {
        setZajete(true);
        const konto = await apiAi.uzyjKomputera(d);
        if (aktualny()) onOk(konto);
        return;
      }
    } catch {
      // Konto z komputera nie działa (np. wygasło): nie zostawiamy człowieka z błędem, tylko otwieramy zwykłe logowanie.
      if (aktualny()) setNieUdalo(true);
    } finally {
      if (aktualny()) {
        setLaczy(null);
        setZajete(false);
      }
    }
    if (aktualny()) setLogowanie(d);
  };

  const P = T.kreator.pierwsze;
  const przyciski = przyciskiKont(dostawcy, lokalne ?? []);
  const maLokalne = przyciski.some((p) => p.lokalne);
  const tytul = logowanie ? (czeka ? P.potwierdz : P.polacz(AI_NAME[logowanie])) : null;
  useEffect(() => {
    ustawTytulLogowania(tytul);
    return () => ustawTytulLogowania(null);
  }, [tytul]);
  const pozniej = onPozniej && (
    <button
      type="button"
      className="ok-later"
      onClick={() => {
        porzuc();
        onPozniej();
      }}
    >
      {P.pozniej}
    </button>
  );

  if (logowanie)
    return (
      <div className="ok-pierwsze">
        <div className="ok-ai-panel">
          {nieUdalo && <p role="status">{P.nieUdaloZKomputera}</p>}
          <Logowanie key={logowanie} ai={logowanie} bezKomputera={!propozycja} propozycja={propozycja} odRazu={!propozycja} onCzeka={setCzeka} onAnuluj={porzuc} onOk={onOk} />
        </div>
        {/* Gdy strona logowania jest otwarta, wraca się stąd przez „Anuluj”. */}
        {!czeka && (
          <div className="ok-ai-obok">
            <button type="button" className="ok-link" onClick={porzuc}>
              {P.inneAi}
            </button>
            {pozniej}
          </div>
        )}
      </div>
    );

  return (
    <div className="ok-pierwsze">
      <KafleAi>
        {przyciski.map(({ dostawca: d, lokalne: konto }) => (
          <KafelekAi
            key={d}
            ai={d}
            podpis={konto && !inne ? (konto.tozsamosc ?? P.zTegoKomputera) : undefined}
            trwa={laczy === d}
            disabled={zajete || laczy === d}
            onClick={() => void polacz(d)}
          />
        ))}
        <ModeleLokalne klasa="ok-ai-kafel" ikona={26} kafel zajete={zajete} innyWybor={innyWybor} onStart={porzuc} onOk={onOk} />
      </KafleAi>
      {/* Dopiero po sprawdzeniu komputera, żeby zdanie nie mignęło komuś, kto ma już konto. */}
      {lokalne !== null && (!maLokalne || inne) && <PotrzebneKonto />}
      {lokalne !== null && !maLokalne && (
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
      {(maLokalne || pozniej) && (
        <div className="ok-ai-obok">
          {maLokalne && (
            <button
              type="button"
              className="ok-link"
              disabled={laczy !== null}
              onClick={() => {
                porzuc();
                setInne(!inne);
              }}
            >
              {inne ? P.zTegoKomputera : P.inneKonto}
            </button>
          )}
          {pozniej}
        </div>
      )}
    </div>
  );
}
