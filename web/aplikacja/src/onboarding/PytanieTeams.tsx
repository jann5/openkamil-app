/*
 * „Połączyć z Teams?” po kliknięciu przycisku Kamila w Teams. Link mógł podsunąć ktoś obcy, dlatego okno zawsze pokazuje,
 * z kim łączy (imię i pełny login od Microsoftu, nie z linku), a gdy nikt nie zaczął tu dodawania, najpierw pyta, czy to na
 * pewno ten człowiek. Gość spoza firmy łączy się kodem, a zmianę istniejącego połączenia osoba potwierdza w Teams. W trakcie startu pytanie jest w karcie kroku „chat”, później w oknie na środku.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { X } from '@phosphor-icons/react';
import { odpytuj } from '../app/odpytuj';
import { T } from '../i18n';
import { apiAi, type LaczenieTeams, type StanTeams } from './apiAi';
import { useOkno } from './parts';
import { Spinner } from './PolaczKonto';
import { oglosTeams, wynikLaczenia, zapomnijLink } from './teamsLink';
import './pytanie-teams.css';

/** Po tylu sekundach bez połączenia mówimy, że dokończy się samo. */
const DLUGO_MS = 30_000;

type Etap =
  | { e: 'sprawdzam' | 'zacznij' | 'laczy' | 'dlugo' | 'potwierdz' | 'kod' | 'zostaje' | 'wygaslo' }
  | { e: 'kto'; nazwa: string; login: string; /** null: nikogo nie zastąpi, '': kogoś bez imienia. */ zastapi: string | null }
  | { e: 'odmowa'; powod: NonNullable<LaczenieTeams['powod']> }
  | { e: 'polaczono'; rozmowa: string };

const TEAMS = 'https://teams.microsoft.com';
/** Link zużyty, stary albo cudzy: nie ma czego ponawiać, potrzebny jest nowy przycisk. */
const koniecLinku = (p: LaczenieTeams['powod']) => p === 'link' || p === 'inna_osoba';
const doPonowienia = (p: LaczenieTeams['powod']) => !koniecLinku(p) && p !== 'gosc';
/** Człowiek już się zgodził: okno czeka, jak to się skończy. */
const CZEKA: Etap['e'][] = ['laczy', 'dlugo', 'potwierdz', 'kod'];

function useLaczenie(z: string, onPolaczono: (st: StanTeams) => void) {
  const [etap, setEtap] = useState<Etap>({ e: 'sprawdzam' });
  const zyje = useRef(true);
  const gotowe = useRef(false);

  const polaczono = (st: StanTeams) => {
    if (gotowe.current || !zyje.current) return;
    gotowe.current = true;
    zapomnijLink();
    oglosTeams('polaczono');
    setEtap({ e: 'polaczono', rozmowa: st.link_rozmowy ?? TEAMS });
    window.open(st.link_rozmowy ?? TEAMS, '_blank'); // Kamil już tam czeka z propozycjami zadań
    onPolaczono(st);
  };
  const przyjmij = (d: LaczenieTeams) => {
    if (!zyje.current || gotowe.current) return;
    if (d.etap === 'odmowa') {
      if (!doPonowienia(d.powod ?? 'link')) zapomnijLink();
      setEtap({ e: 'odmowa', powod: d.powod ?? 'link' });
    } else if (d.etap === 'kto') setEtap({ e: 'kto', nazwa: d.nazwa ?? '', login: d.login ?? '', zastapi: d.zastapi ? (d.obecnie ?? '') : null });
    else setEtap({ e: d.etap === 'laczy' && d.potwierdz ? 'potwierdz' : d.etap });
  };
  const nieWyszlo = () => przyjmij({ etap: 'odmowa', powod: 'siec' });

  const pokazKto = (zaczynam: boolean) => {
    setEtap({ e: 'sprawdzam' });
    apiAi.teamsKto(z, zaczynam).then(przyjmij, nieWyszlo);
  };
  useEffect(() => {
    zyje.current = true;
    pokazKto(false);
    return () => {
      zyje.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [z]);

  const laczy = CZEKA.includes(etap.e);
  useEffect(() => {
    if (!laczy) return;
    const stop = odpytuj({
      coMs: 1000,
      pobierz: apiAi.teams,
      wynik: (st) => {
        const w = wynikLaczenia(st);
        if (w === 'polaczono') polaczono(st);
        else if (w && zyje.current && !gotowe.current) {
          zapomnijLink();
          setEtap({ e: w });
        }
      },
    });
    const pozno = window.setTimeout(() => setEtap((s) => (s.e === 'laczy' ? { e: 'dlugo' } : s)), DLUGO_MS);
    return () => {
      stop();
      window.clearTimeout(pozno);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [laczy]);

  return {
    etap,
    pokazKto,
    polacz: () => {
      setEtap({ e: 'laczy' });
      apiAi.teamsPolacz(z).then(przyjmij, nieWyszlo);
    },
    /** Gość: strona z wiadomością „Połącz KOD”, ta sama co pod „Przycisk nie działa?”. */
    kodem: () => {
      setEtap({ e: 'sprawdzam' });
      apiAi.dodajTeams(true).then(({ adres }) => {
        if (!zyje.current) return;
        window.open(adres, '_blank');
        setEtap({ e: 'kod' });
      }, nieWyszlo);
    },
    /** „To nie ja”: koniec tego łączenia, obecne połączenie z Teams zostaje. */
    nie: () => {
      zapomnijLink();
      void apiAi.teamsNie().catch(() => {});
      oglosTeams('nie');
    },
  };
}

type Laczenie = ReturnType<typeof useLaczenie>;

function Tresc({ l, wOknie, przycisk }: { l: Laczenie; wOknie?: boolean; przycisk: (tekst: string, onClick: () => void, cichy?: boolean) => ReactNode }) {
  const P = T.teamsLink;
  const { etap } = l;
  if (etap.e === 'zacznij') return <p className="pt-zdanie">{wOknie ? P.zacznijOkno : P.zacznijKarta}</p>;
  if (etap.e === 'kto')
    return (
      <>
        <p className="pt-kto">
          <b>{etap.nazwa || P.bezNazwy}</b>
          <span>{etap.login}</span>
        </p>
        <p className="pt-zdanie">{P.bedzieZlecac}</p>
        {etap.zastapi !== null && <p className="pt-zdanie">{P.zastapi(etap.zastapi)}</p>}
      </>
    );
  if (etap.e === 'odmowa')
    return (
      <p className="pt-zdanie" role="alert">
        {koniecLinku(etap.powod) ? P.linkNieDziala : etap.powod === 'gosc' ? P.gosc : P.odmowa[etap.powod as 'siec' | 'teams' | 'za_duzo']}
      </p>
    );
  if (etap.e === 'zostaje' || etap.e === 'wygaslo') return <p className="pt-zdanie">{P[etap.e]}</p>;
  if (etap.e === 'polaczono') return <div className="pt-przyciski">{przycisk(P.otworzTeams, () => window.open(etap.rozmowa, '_blank'))}</div>;
  return (
    <p className="pt-czekam" role="status">
      <Spinner />
      {etap.e === 'sprawdzam' ? P.sprawdzam : etap.e === 'laczy' ? P.lacze : etap.e === 'kod' ? P.wyslijKod : P[etap.e as 'dlugo' | 'potwierdz']}
    </p>
  );
}

/** Krok „chat” w trakcie startu: ta sama karta, tytuł daje kreator. `onWroc`: z powrotem do wyboru Slack albo Teams. */
export function TeamsWKroku({ z, onOk, onDalej, onWroc }: { z: string; onOk: () => void; /** Zgoda jest, a połączenie się spóźnia. */ onDalej: () => void; onWroc: () => void }) {
  const l = useLaczenie(z, onOk);
  const P = T.teamsLink;
  const przycisk = (tekst: string, onClick: () => void, cichy?: boolean) => (
    <button type="button" className={cichy ? 'ok-later' : 'ok-save'} onClick={onClick}>
      {tekst}
    </button>
  );
  const nie = () => {
    l.nie();
    onWroc();
  };
  const e = l.etap.e;
  const ponow = l.etap.e === 'odmowa' && doPonowienia(l.etap.powod);
  const gosc = l.etap.e === 'odmowa' && l.etap.powod === 'gosc';
  return (
    <div className="pt-karta" aria-live="polite">
      <Tresc l={l} przycisk={przycisk} />
      {e !== 'polaczono' && e !== 'sprawdzam' && e !== 'laczy' && (
        <div className="ok-actions pt-przyciski">
          {e === 'kto' ? przycisk(P.toNieJa, nie, true) : e === 'zacznij' || e === 'odmowa' || e === 'zostaje' || e === 'wygaslo' ? przycisk(T.wspolne.wroc, nie, true) : przycisk(T.wspolne.dalej, onDalej)}
          {e === 'kto' && przycisk(P.polacz, l.polacz)}
          {e === 'zacznij' && przycisk(P.pokazKto, () => l.pokazKto(true))}
          {ponow && przycisk(P.jeszczeRaz, () => l.pokazKto(false))}
          {gosc && przycisk(P.polaczKodem, l.kodem)}
        </div>
      )}
    </div>
  );
}

/** Po starcie: okno na środku. Zamknięcie znaczy „później”: link czeka, aż straci ważność. */
export function TeamsWOknie({ z, onClose }: { z: string; onClose: () => void }) {
  const l = useLaczenie(z, () => {});
  const P = T.teamsLink;
  const okno = useOkno(onClose);
  const przycisk = (tekst: string, onClick: () => void, cichy?: boolean) => (
    <button type="button" className={`ka-pill${cichy ? ' is-ghost' : ''}`} onClick={onClick}>
      {tekst}
    </button>
  );
  const nie = () => {
    l.nie();
    onClose();
  };
  const e = l.etap.e;
  const ponow = l.etap.e === 'odmowa' && doPonowienia(l.etap.powod);
  const gosc = l.etap.e === 'odmowa' && l.etap.powod === 'gosc';
  return (
    <div className="ka-modal">
      <div ref={okno} tabIndex={-1} className="ka-dlg pt-okno" role="dialog" aria-modal="true" aria-labelledby="pt-tytul">
        <header className="ka-dlg-head">
          <div>
            <h2 id="pt-tytul">{e === 'polaczono' ? P.polaczono : P.tytul}</h2>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        <div className="ks-dlg-body" aria-live="polite">
          <Tresc l={l} wOknie przycisk={przycisk} />
          {e === 'kto' && (
            <div className="pt-przyciski">
              {przycisk(P.toNieJa, nie, true)}
              {przycisk(P.polacz, l.polacz)}
            </div>
          )}
          {e === 'zacznij' && <div className="pt-przyciski">{przycisk(P.pokazKto, () => l.pokazKto(true))}</div>}
          {ponow && <div className="pt-przyciski">{przycisk(P.jeszczeRaz, () => l.pokazKto(false))}</div>}
          {gosc && <div className="pt-przyciski">{przycisk(P.polaczKodem, l.kodem)}</div>}
          {e === 'potwierdz' && <div className="pt-przyciski">{przycisk(P.otworzTeams, () => window.open(TEAMS, '_blank'))}</div>}
        </div>
      </div>
    </div>
  );
}
