/*
 * „Kamil całą dobę” zawsze pod ręką: stałe wejście w panelu, w Ustawieniach i w wyszukiwarkach, zdanie przy porze stałego
 * zadania i podpowiedź z prawdziwego zdarzenia przy liście zadań. Nigdy w rozmowie z Kamilem ani pod jego odpowiedzią.
 * Ekrany serwera otwierają się nad aplikacją, więc „wstecz” oddaje dokładnie to miejsce, z którego człowiek przyszedł.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { T } from '../i18n';
import { apiAi } from '../onboarding/apiAi';
import { useWarstwa } from '../onboarding/parts';
import { zdaniePodpowiedzi, type PodpowiedzSerweraApi } from '../onboarding/podpowiedzSerwera';
import Rama from '../onboarding/Rama';
import { NadAplikacja } from '../onboarding/ramaKontekst';
import { klientSerwera, Serwer } from '../onboarding/Serwer';
import { paraPlatnego, paraSerwera, paraWlasnego, serwerZAplikacji, useOferta, useSprzedaz } from '../onboarding/serweryApi';
import { pilotAktywny } from '../onboarding/telefon';
import { WLASNY_SERWER } from '../onboarding/wlasnyWlaczony';
import WlasnySerwer from '../onboarding/WlasnySerwer';
import { HardDrives, X } from '../ui/ikony';

const OtworzSerwer = createContext<(co?: unknown) => void>((co) => location.assign(`?sciezka=${co === 'wlasny' ? 'wlasny' : 'serwer'}`));
/** Otwiera ekrany serwera nad tym, co człowiek teraz robi. Z 'wlasny' od razu okno „Własny serwer”. */
export const useOtworzSerwer = () => useContext(OtworzSerwer);

/* ---------- ekrany serwera nad aplikacją ---------- */

type CoOtwarte = true | 'wlasny';
const wHistorii = () => (history.state as { okSerwer?: CoOtwarte } | null)?.okSerwer;
const stanHistorii = (wlasny: boolean): { okSerwer: CoOtwarte } => ({ okSerwer: wlasny ? 'wlasny' : true });

/** Osobny wpis w historii: „wstecz” w przeglądarce i gest na telefonie zamykają ekran, a powrót ze Stripe otwiera go znowu. */
export function useNakladkaSerwera() {
  const [otwarta, setOtwarta] = useState(() => !!wHistorii());
  const skad = useRef<HTMLElement | null>(null);
  useEffect(() => {
    const f = () => setOtwarta(!!wHistorii());
    window.addEventListener('popstate', f);
    return () => window.removeEventListener('popstate', f);
  }, []);
  // Podpięte też wprost pod kliknięcia, więc bywa tu zdarzenie zamiast nazwy.
  const otworz = useCallback((co?: unknown) => {
    if (wHistorii()) return;
    skad.current = document.activeElement as HTMLElement | null;
    history.pushState(stanHistorii(WLASNY_SERWER && (co === 'wlasny' || paraWlasnego() !== null)), '');
    setOtwarta(true);
  }, []);
  const zamknij = useCallback(() => {
    setOtwarta(false);
    if (wHistorii()) history.back();
  }, []);
  // Po zamknięciu fokus wraca na to, co człowiek kliknął, a gdy tego już nie ma (np. wynik szukania), na stałe wejście.
  const byla = useRef(otwarta);
  useEffect(() => {
    if (byla.current && !otwarta) {
      const cel = skad.current?.isConnected && skad.current !== document.body ? skad.current : document.querySelector<HTMLElement>('[data-wejscie-serwera]');
      cel?.focus({ preventScroll: true });
    }
    byla.current = otwarta;
  }, [otwarta]);
  return { otwarta, otworz, zamknij };
}

export function SerwerPodReka({ otworz, children }: { otworz: (co?: unknown) => void; children: ReactNode }) {
  return <OtworzSerwer.Provider value={otworz}>{children}</OtworzSerwer.Provider>;
}

export function EkranSerwera({ ciemny, zamknij }: { ciemny: boolean; zamknij: () => void }) {
  const ekran = useRef<string | null>(null);
  const nad = useMemo(() => ({ ciemny, zamknij, ekran }), [ciemny, zamknij]);
  useWarstwa();
  return (
    <div className="ok-nad">
      <NadAplikacja.Provider value={nad}>
        <Srodek zamknij={zamknij} />
      </NadAplikacja.Provider>
    </div>
  );
}

function Srodek({ zamknij }: { zamknij: () => void }) {
  const oferta = useOferta(true);
  const [wlasny, setWlasny] = useState(() => WLASNY_SERWER && wHistorii() === 'wlasny');
  /** Przyszedł z płatnego serwera, więc „wstecz” oddaje tamten ekran. */
  const [zPlatnego, setZPlatnego] = useState(false);
  const przejdz = (na: 'platny' | 'wlasny') => {
    history.replaceState(stanHistorii(na === 'wlasny'), '');
    setZPlatnego(na === 'wlasny');
    setWlasny(na === 'wlasny');
  };
  // Kto już wszedł do planów albo do swojego serwera, zostaje tam, nawet gdy sprzedaż zmieni się w trakcie.
  const [wszedl, setWszedl] = useState(klientSerwera);
  const sprzedajemy = oferta !== null && oferta.sprzedaz !== 'wylaczona';
  if (sprzedajemy && !wszedl) setWszedl(true);
  // Sprzedaż wyłączona, a człowiek nie ma serwera (np. stary link): nie ma tu nic do zrobienia, więc wraca do Kamila.
  const nicTuNieMa = !wlasny && !wszedl && oferta !== null && !sprzedajemy;
  useEffect(() => {
    if (nicTuNieMa) zamknij();
  }, [nicTuNieMa, zamknij]);
  const [dlugo, setDlugo] = useState(false);
  useEffect(() => {
    const t = window.setTimeout(() => setDlugo(true), 1200);
    return () => clearTimeout(t);
  }, []);
  if (wlasny) return <WlasnySerwer onWroc={zPlatnego && !paraWlasnego() ? () => przejdz('platny') : zamknij} onPlatny={() => przejdz('platny')} />;
  if (wszedl || sprzedajemy)
    return (
      <Serwer
        oferta={oferta}
        onWroc={zamknij}
        onWlasny={() => przejdz('wlasny')}
        onAi={() => {
          history.replaceState(null, '');
          location.reload();
        }}
        onOtworz={zamknij}
      />
    );
  const widac = dlugo && !nicTuNieMa;
  return <Rama ekran={widac ? 'serwer/sprawdzam' : 'serwer/czekam'} tytul={widac ? T.serwer.wejscia.sprawdzam : ''} pusta={!widac} />;
}

/* ---------- stałe wejście ---------- */

/** Serwer połączony z tą przeglądarką albo kupiony z tej aplikacji. */
const maSerwer = () => paraPlatnego() !== null || paraWlasnego() !== null || serwerZAplikacji();
/** Nazwa wejścia: kto ma serwer, wchodzi do „Twój serwer”. */
export const nazwaWejscia = () => (maSerwer() ? T.serwer.wejscia.twoj : T.serwer.wejscia.calaDobe);
export const slowaWejscia = () => `${T.serwer.wejscia.twoj} ${T.serwer.wejscia.calaDobe} ${T.serwer.wejscia.slowa}`;

/** Wejście jest dla tego, kto ma serwer albo może go kupić. Przy wyłączonej sprzedaży nie zapowiadamy go ani nie zbieramy maili. */
export function useWejscieSerwera(): boolean {
  const sprzedaz = useSprzedaz();
  return sprzedaz || maSerwer();
}

/** „Nie pokazuj” przy podpowiedzi go nie chowa. */
export function WejscieSerwera({ stale }: { /** To na dole panelu, nie w spisie Ustawień. */ stale?: boolean }) {
  const otworz = useOtworzSerwer();
  if (!useWejscieSerwera()) return null;
  return (
    <button type="button" className={`ka-chat${stale ? ' ka-serwer' : ''}`} onClick={otworz} data-wejscie-serwera>
      <span className="ka-chat-st">
        <HardDrives size={18} />
      </span>
      <span>{nazwaWejscia()}</span>
    </button>
  );
}

/** Pod godziną stałego zadania: kiedy to naprawdę zadziała, i link do serwera, gdy da się go kupić. Na serwerze zbędne. */
export function ZdanieOPorze() {
  const otworz = useOtworzSerwer();
  const sprzedaz = useSprzedaz();
  if (paraSerwera()) return null;
  return (
    <>
      {pilotAktywny() ? T.serwer.podReka.pora.telefon : T.serwer.podReka.pora.komputer}
      {sprzedaz && (
        <>
          {' '}
          <button type="button" className="ks-link" onClick={otworz}>
            {T.serwer.wejscia.calaDobe}
          </button>
        </>
      )}
    </>
  );
}

/* ---------- podpowiedź z prawdziwego zdarzenia ---------- */

let pamiec: { kiedy: number; p: PodpowiedzSerweraApi; pokazana: boolean } | null = null;
/** Widoczna zostaje do końca wizyty (Kamil po „pokazana” milczy tydzień), inaczej pytamy najwyżej co 5 minut. */
const swieza = () => pamiec !== null && Date.now() - pamiec.kiedy < (pamiec.pokazana ? 3_600_000 : 300_000);

/** Jedno zdanie z liczbą, link i „Nie pokazuj”. Montuje ją tylko lista zadań (Aplikacja.tsx). */
export function PodpowiedzSerwera() {
  const otworz = useOtworzSerwer();
  const oferta = useOferta();
  const [p, setP] = useState(() => (swieza() ? pamiec!.p : null));
  const [stan, setStan] = useState<'widac' | 'zapisuje' | 'schowana' | 'blad'>('widac');
  const ref = useRef<HTMLDivElement>(null);
  const wolno = !maSerwer() && oferta !== null && oferta.sprzedaz !== 'wylaczona' && oferta.wolne;
  useEffect(() => {
    if (!wolno || swieza()) return;
    let zywy = true;
    apiAi.podpowiedzSerwera().then(
      (x) => {
        pamiec = { kiedy: Date.now(), p: x, pokazana: false };
        if (zywy) setP(x);
      },
      () => undefined, // starszy Kamil albo brak połączenia: bez podpowiedzi
    );
    return () => {
      zywy = false;
    };
  }, [wolno]);
  const zdanie = wolno ? zdaniePodpowiedzi(p) : null;
  // „Pokazana” dopiero, gdy człowiek ją widzi: panel na telefonie bywa schowany.
  useEffect(() => {
    if (!zdanie || !ref.current || pamiec?.pokazana) return;
    const o = new IntersectionObserver(
      ([w]) => {
        if (!w.isIntersecting || !pamiec || pamiec.pokazana) return;
        pamiec.pokazana = true;
        o.disconnect();
        void apiAi.zapiszPodpowiedzSerwera('pokazana').catch(() => undefined);
      },
      { threshold: 0.6 },
    );
    o.observe(ref.current);
    return () => o.disconnect();
  }, [zdanie]);
  if (!zdanie) return null;

  const P = T.serwer.podReka;
  const zapisz = (co: 'nie_pokazuj' | 'pokazuj') => {
    setStan('zapisuje');
    apiAi.zapiszPodpowiedzSerwera(co).then(
      () => {
        if (co === 'nie_pokazuj') pamiec = { kiedy: Date.now(), p: { ...p!, pokaz: false }, pokazana: true };
        else pamiec = { kiedy: Date.now(), p: p!, pokazana: true };
        setStan(co === 'nie_pokazuj' ? 'schowana' : 'widac');
      },
      () => setStan('blad'),
    );
  };
  return (
    <div className="ka-podp" ref={ref}>
      <p role={stan === 'schowana' ? 'status' : undefined}>{stan === 'schowana' ? P.schowane : zdanie}</p>
      {stan === 'blad' && <p role="alert">{P.nieZapisano}</p>}
      <div>
        {stan === 'schowana' ? (
          <button type="button" className="ks-link" onClick={() => zapisz('pokazuj')} autoFocus>
            {P.cofnij}
          </button>
        ) : (
          <>
            <button type="button" className="ks-link" onClick={otworz}>
              {P.zobacz}
            </button>
            <button type="button" className="ka-podp-nie" onClick={() => zapisz('nie_pokazuj')} disabled={stan === 'zapisuje'}>
              <X size={13} />
              {P.niePokazuj}
            </button>
          </>
        )}
      </div>
    </div>
  );
}
