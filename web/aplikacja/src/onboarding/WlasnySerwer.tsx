/*
 * „Własny serwer”: Kamil na sprzęcie człowieka. Linux jednym poleceniem (stan instalacji widać tu na żywo), Docker Compose
 * dla tych, którzy sami prowadzą kontenery, i Mac, na którym wystarcza zwykła aplikacja.
 *
 * Kod z polecenia powstaje w tym oknie i nie wychodzi z niego (skrzynka.ts). Próba jest zapisana w przeglądarce, więc
 * zamknięcie okna niczego nie przerywa. „Otwórz” działa dopiero, gdy instalator powie, że Kamil odpowiada.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { AppleLogo, ArrowRight, Check, CheckCircle, Circle, Copy, Desktop, HardDrives, Robot, Warning } from '@phosphor-icons/react';
import { LOKALIZACJA, T, jezyk } from '../i18n';
import { wOknie } from './apiAi';
import { jestCalaDoba, useCalaDoba } from './calaDoba';
import { Spinner } from './PolaczKonto';
import {
  DOCKER_POLACZ,
  DOCKER_START,
  K_PROBA_SERWERA,
  POLECENIE_BEZ_KODU,
  cisza,
  doOtwarcia,
  etap,
  nowaProba,
  polecenie,
  probaZPamieci,
  przyjmij,
  pytacDalej,
  wToku,
  zegar,
  type Proba,
} from './probaSerwera';
import Rama from './Rama';
import { paraWlasnego, useSprzedaz, zapiszPareWlasnego } from './serweryApi';
import { BladSkrzynki, KROKI, idSkrzynki, nowyKod, odczytaj, otworzSkrzynke, zajrzyj, zamknijSkrzynke } from './skrzynka';
import { adresNapisz } from './TwojSerwer';
import { para, pilot, pilotAktywny, przyjmijParowanie } from './telefon';
import { opisStanu } from './telefonStan';
import { Route } from './WyborMiejsca';

const PYTAJ_CO_MS = 3_000;

/* ---------- próba: zapis i rozmowa ze skrzynką ---------- */

const wczytaj = (): Proba | null => {
  try {
    return probaZPamieci(localStorage.getItem(K_PROBA_SERWERA));
  } catch {
    return null;
  }
};
const zapisz = (p: Proba | null) => {
  try {
    if (p) localStorage.setItem(K_PROBA_SERWERA, JSON.stringify(p));
    else localStorage.removeItem(K_PROBA_SERWERA);
  } catch {
    /* pamięć zablokowana: próba działa, dopóki okno jest otwarte */
  }
};

async function zaloz(): Promise<Proba> {
  for (let raz = 0; ; raz++) {
    const kod = nowyKod();
    const id = await idSkrzynki(kod);
    try {
      return nowaProba(kod, id, await otworzSkrzynke(id), Date.now());
    } catch (e) {
      if (raz === 0 && e instanceof BladSkrzynki && e.kod === 409) continue;
      throw e;
    }
  }
}
/** Podwójne kliknięcie i podwójny start efektu zakładają jedną skrzynkę, nie dwie. */
let zakladam: Promise<Proba> | null = null;

const odczytSkrzynki = async (p: Proba): Promise<Proba> => {
  const s = await zajrzyj(p.id);
  const wpis = s.dane ? await odczytaj(p.kod, s.dane) : null;
  return przyjmij(p, s, wpis, Date.now());
};

function useProba() {
  const [p, setP] = useState(wczytaj);
  const [teraz, setTeraz] = useState(Date.now);
  const [bezSieci, setBezSieci] = useState(false);
  const [blad, setBlad] = useState<BladSkrzynki | null>(null);
  const [tworze, setTworze] = useState(false);
  /** Kiedy zaczęliśmy pytać i kiedy skrzynka odpowiedziała ostatnio: cisza liczy się tylko, gdy sami mamy połączenie. */
  const [lacznosc, setLacznosc] = useState<{ od: number; do: number } | null>(null);
  const ostatnia = useRef(p);

  const ustaw = useCallback((n: Proba | null) => {
    ostatnia.current = n;
    zapisz(n);
    setP(n);
  }, []);

  // To samo okno w drugiej karcie: obie pokazują jedną próbę.
  useEffect(() => {
    const f = (e: StorageEvent) => {
      if (e.key !== K_PROBA_SERWERA) return;
      ostatnia.current = probaZPamieci(e.newValue);
      setP(ostatnia.current);
    };
    window.addEventListener('storage', f);
    return () => window.removeEventListener('storage', f);
  }, []);

  const id = p?.id ?? null;
  const pytac = p !== null && pytacDalej(p, teraz);
  useEffect(() => {
    if (!id || !pytac) return;
    let zywy = true;
    let t = 0;
    let pytam = false;
    const raz = async () => {
      window.clearTimeout(t);
      const przed = ostatnia.current;
      if (pytam || !przed || przed.id !== id) return;
      pytam = true;
      let zaMs = PYTAJ_CO_MS;
      try {
        const po = await odczytSkrzynki(przed);
        if (!zywy || ostatnia.current?.id !== id) return;
        const kiedy = Date.now();
        setLacznosc((l) => ({ od: l?.od ?? kiedy, do: kiedy }));
        setBezSieci(false);
        ustaw(po);
        // Wynik jest już u nas, skrzynka niepotrzebna.
        if (po.wpis?.stan === 'polaczony') void zamknijSkrzynke(id);
      } catch (e) {
        if (!zywy || ostatnia.current?.id !== id) return;
        const kod = e instanceof BladSkrzynki ? e.kod : 0;
        if (kod === 404 || kod === 410) return ustaw({ ...przed, zgubiona: true });
        if (e instanceof BladSkrzynki && e.kod === 429) zaMs = Math.max(PYTAJ_CO_MS, e.zaIle * 1000);
        else setBezSieci(true);
      } finally {
        pytam = false;
        if (zywy) t = window.setTimeout(raz, zaMs);
      }
    };
    void raz();
    // Przeglądarka spowalnia karty w tle: po powrocie od razu pytamy o prawdziwy stan.
    const wrocil = () => document.visibilityState === 'visible' && void raz();
    document.addEventListener('visibilitychange', wrocil);
    window.addEventListener('online', wrocil);
    return () => {
      zywy = false;
      window.clearTimeout(t);
      document.removeEventListener('visibilitychange', wrocil);
      window.removeEventListener('online', wrocil);
    };
  }, [id, pytac, ustaw]);

  useEffect(() => {
    if (!p) return;
    setTeraz(Date.now());
    const t = window.setInterval(() => setTeraz(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [p]);

  /** Nowe polecenie. Stare unieważniamy, chyba że właśnie ktoś je uruchomił: wtedy pokazujemy tamtą instalację. */
  const nowa = useCallback(
    async (porzucTrwajaca = false) => {
      if (zakladam) return;
      setTworze(true);
      setBlad(null);
      const stara = ostatnia.current;
      try {
        if (stara && !porzucTrwajaca && !stara.zajeta && !stara.zgubiona) {
          const po = await odczytSkrzynki(stara).catch(() => stara);
          if (po.zajeta) return ustaw(po);
        }
        zakladam = zaloz();
        const n = await zakladam;
        if (stara) void zamknijSkrzynke(stara.id);
        setLacznosc(null);
        setBezSieci(false);
        ustaw(n);
        setTeraz(Date.now());
      } catch (e) {
        setBlad(e instanceof BladSkrzynki ? e : new BladSkrzynki(-1));
      } finally {
        zakladam = null;
        setTworze(false);
      }
    },
    [ustaw],
  );

  return { p, teraz, nowa, tworze, blad, bezSieci, zapomnij: () => ustaw(null), cisza: p && lacznosc ? cisza(p, lacznosc.od, lacznosc.do) : 0 };
}
type ZywaProba = ReturnType<typeof useProba>;

/* ---------- drobne części ---------- */

/** „Kopiuj” z odpowiedzią na przycisku i dla czytnika ekranu. */
function PrzyciskKopiuj({ tekst, nazwa, opis, klasa = 'ok-small', ikona }: { tekst: string; nazwa: string; opis?: string; klasa?: string; ikona?: ReactNode }) {
  const [stan, setStan] = useState<'' | 'tak' | 'nie'>('');
  useEffect(() => {
    if (stan !== 'tak') return;
    const t = window.setTimeout(() => setStan(''), 2500);
    return () => window.clearTimeout(t);
  }, [stan]);
  const W = T.wlasnySerwer.wspolne;
  const kopiuj = () => {
    const schowek = navigator.clipboard as Clipboard | undefined;
    if (!schowek) return setStan('nie');
    schowek.writeText(tekst).then(
      () => setStan('tak'),
      () => setStan('nie'),
    );
  };
  return (
    <>
      <button type="button" className={klasa} onClick={kopiuj} aria-label={stan === 'tak' ? undefined : opis}>
        {stan === 'tak' ? <Check size={16} weight="bold" aria-hidden="true" /> : (ikona ?? <Copy size={16} aria-hidden="true" />)}
        {stan === 'tak' ? W.skopiowano : nazwa}
      </button>
      <span className={stan === 'nie' ? 'ok-wl-blad' : 'ok-sr'} role="status">
        {stan === 'tak' ? W.skopiowano : stan === 'nie' ? W.nieSkopiowano : ''}
      </span>
    </>
  );
}

const Kod = ({ tekst, nazwa }: { tekst: string; nazwa: string }) => (
  <pre className="ok-wl-kod" tabIndex={0} role="group" aria-label={nazwa}>
    <code>{tekst}</code>
  </pre>
);

/** Polecenie do wpisania na serwerze: po co, treść i „Kopiuj”. */
export function Polecenie({ tekst, opis }: { tekst: string; opis?: string }) {
  return (
    <div className="ok-wl-polecenie">
      {opis && <p>{opis}</p>}
      <div>
        <Kod tekst={tekst} nazwa={opis ?? tekst} />
        <PrzyciskKopiuj tekst={tekst} nazwa={T.wlasnySerwer.wspolne.kopiuj} opis={`${T.wlasnySerwer.wspolne.kopiuj}: ${opis ?? tekst}`} />
      </div>
    </div>
  );
}

function PoleceniaSerwera() {
  const M = T.wlasnySerwer.moj;
  return (
    <>
      <div className="ok-wl-polecenia">
        {(['status', 'polacz', 'aktualizuj', 'kopia'] as const).map((k) => (
          <Polecenie key={k} tekst={T.wlasnySerwer.naSerwerze[k]} opis={M.polecenia[k]} />
        ))}
      </div>
      <p className="ok-sr-uwaga">{M.kopie}</p>
      <details className="ok-wl-wiecej">
        <summary>Docker Compose</summary>
        <Polecenie tekst={DOCKER_POLACZ} opis={M.docker} />
      </details>
    </>
  );
}

const Wiecej = ({ tytul, lista, dodatek }: { tytul: string; lista: readonly string[]; dodatek?: string }) => (
  <details className="ok-wl-wiecej">
    <summary>{tytul}</summary>
    <ul>
      {lista.map((x) => (
        <li key={x}>{x}</li>
      ))}
    </ul>
    {dodatek && <p>{dodatek}</p>}
  </details>
);

/** Uczciwie o tym, kto za co odpowiada, i droga do serwera, który prowadzimy my, gdy da się go kupić. */
export function Stopka({ onPlatny }: { onPlatny: () => void }) {
  const W = T.wlasnySerwer.wspolne;
  const sprzedaz = useSprzedaz();
  return (
    <div className="ok-wl-stopka">
      <p>{W.odpowiedzialnosc}</p>
      {sprzedaz && (
        <p>
          {W.platny}{' '}
          <button type="button" className="ok-link" onClick={onPlatny}>
            {W.platnyLink}
          </button>
        </p>
      )}
    </div>
  );
}

/* ---------- okno ---------- */

type Widok = 'wybor' | 'linux' | 'docker' | 'mac' | 'moj';

export default function WlasnySerwer({ onWroc, onPlatny }: { onWroc: () => void; onPlatny: () => void }) {
  const proba = useProba();
  // Trwająca instalacja jest ważniejsza niż wybór: człowiek wraca prosto do niej.
  const [widok, setWidok] = useState<Widok>(() => (wToku(proba.p, Date.now()) ? 'linux' : paraWlasnego() ? 'moj' : 'wybor'));
  const wybor = () => setWidok('wybor');
  const linux = () => {
    setWidok('linux');
    if (!wToku(proba.p, Date.now())) void proba.nowa();
  };
  const W = T.wlasnySerwer.wybor;
  if (widok === 'linux') return <Linux proba={proba} onWroc={wybor} onDocker={() => setWidok('docker')} onPlatny={onPlatny} />;
  if (widok === 'docker') return <Docker onWroc={linux} onPlatny={onPlatny} />;
  if (widok === 'mac') return <Mac onWroc={wybor} onPlatny={onPlatny} />;
  if (widok === 'moj') return <Moj onWroc={onWroc} onKolejny={wybor} />;
  return (
    <Rama ekran="wlasny/wybor" tytul={W.tytul} intro={W.intro} wstecz={onWroc} auto>
      <ul className="ok-routes" aria-label={W.nazwa}>
        <li>
          <Route icon={<HardDrives size={23} />} title={W.linux} detail={W.linuxOpis} onClick={linux} />
        </li>
        <li>
          <Route icon={<Desktop size={23} />} title={W.mac} detail={W.macOpis} onClick={() => setWidok('mac')} />
        </li>
      </ul>
      <Stopka onPlatny={onPlatny} />
    </Rama>
  );
}

/* ---------- Linux ---------- */

function Linux({ proba, onWroc, onDocker, onPlatny }: { proba: ZywaProba; onWroc: () => void; onDocker: () => void; onPlatny: () => void }) {
  const L = T.wlasnySerwer.linux;
  const { p, teraz } = proba;
  const e = p ? etap(p, teraz) : null;
  const nowe = (porzuc = false) => () => void proba.nowa(porzuc);
  const wspolne = { ekran: 'wlasny/linux', wstecz: onWroc, auto: true };

  if (proba.blad) {
    const N = L.nieUtworzono;
    const { kod, zaIle } = proba.blad;
    return (
      <Rama {...wspolne} tytul={N.tytul} intro={kod === 429 ? N.zaCzesto(Math.max(1, Math.ceil(zaIle / 60))) : kod === 0 && !navigator.onLine ? N.siec : N.inny}>
        <div className="ok-actions ok-wl-lewo">
          <button type="button" className="ok-save" onClick={nowe()}>
            {T.wspolne.sprobujPonownie}
          </button>
        </div>
        <Polecenie tekst={POLECENIE_BEZ_KODU} opis={N.inaczej} />
        <Stopka onPlatny={onPlatny} />
      </Rama>
    );
  }
  if (!p || !e || proba.tworze)
    return (
      <Rama {...wspolne} tytul={L.tworze.tytul} intro={L.tworze.intro}>
        <p role="status" className="ok-sr-czekam">
          <Spinner /> <span className="ok-sr">{L.tworze.tytul}</span>
        </p>
      </Rama>
    );

  if (e === 'sprawdzam')
    return (
      <Rama {...wspolne} tytul={L.sprawdzam.tytul} intro={L.sprawdzam.intro}>
        <p role="status" className="ok-sr-czekam">
          <Spinner /> <span className={proba.bezSieci ? undefined : 'ok-sr'}>{proba.bezSieci ? L.sprawdzam.bezLacznosci : L.sprawdzam.tytul}</span>
        </p>
      </Rama>
    );

  if (e === 'czekam') {
    const C = L.czekam;
    const tekst = polecenie(p.kod, jezyk);
    return (
      <Rama {...wspolne} tytul={C.tytul} intro={C.intro}>
        <div className="ok-wl-glowne">
          <Kod tekst={tekst} nazwa={C.polecenie} />
          <div className="ok-wl-przyciski">
            <PrzyciskKopiuj tekst={tekst} nazwa={C.kopiuj} klasa="ok-save" />
            <PrzyciskKopiuj tekst={L.dlaAgenta(tekst)} nazwa={C.agent} klasa="ok-later" ikona={<Robot size={17} aria-hidden="true" />} />
          </div>
          <p className="ok-sr-drobne">{C.agentOpis}</p>
          <p className="ok-wl-czas">
            <span>
              {C.wygasa} <time>{zegar(p, teraz)}</time>
            </span>
            <button type="button" className="ok-link" onClick={nowe()}>
              {C.nowe}
            </button>
          </p>
        </div>
        <p role="status" className="ok-sr-czekam">
          <Spinner />
          <span>{proba.bezSieci ? C.bezLacznosci : C.stan}</span>
        </p>
        <div className="ok-wl-szczegoly">
          <Wiecej tytul={C.coZrobi.tytul} lista={C.coZrobi.lista} dodatek={C.coZrobi.nie} />
          <Wiecej tytul={C.potrzeba.tytul} lista={C.potrzeba.lista} />
          <Wiecej tytul={C.nicSieNieDzieje.tytul} lista={C.nicSieNieDzieje.lista} />
        </div>
        <p className="ok-sr-drobne">
          {C.docker}{' '}
          <button type="button" className="ok-link" onClick={onDocker}>
            {C.dockerLink}
          </button>
        </p>
        <Stopka onPlatny={onPlatny} />
      </Rama>
    );
  }

  if (e === 'instaluje' || e === 'uruchamia') {
    const R = L.trwa;
    const etapy = [...KROKI, 'uruchamia'] as const;
    const krok = e === 'uruchamia' ? 'uruchamia' : p.wpis?.stan === 'instaluje' ? p.wpis.krok : 'sprawdzam';
    const nr = etapy.indexOf(krok);
    const procent = p.wpis?.stan === 'instaluje' ? p.wpis.procent : null;
    return (
      <Rama {...wspolne} tytul={e === 'uruchamia' ? R.tytulUruchamia : R.tytul} intro={R.intro}>
        {/* Czytnik ekranu słyszy zmianę etapu, a nie każdy procent. */}
        <p className="ok-sr" role="status">
          {R.kroki[krok]}
        </p>
        <ol className="ok-sr-etapy">
          {etapy.map((k, i) => (
            <li key={k} className={i < nr ? 'is-gotowy' : i === nr ? 'is-teraz' : ''} aria-current={i === nr ? 'step' : undefined}>
              {i < nr ? <CheckCircle size={20} weight="fill" aria-hidden="true" /> : i === nr ? <Spinner /> : <Circle size={20} aria-hidden="true" />}
              <span>
                {R.kroki[k]}
                {i === nr && procent !== null && <span className="ok-wl-procent"> {procent}%</span>}
                {i === nr && procent !== null && (
                  <span className="ok-wl-pasek" aria-hidden="true">
                    <i style={{ transform: `scaleX(${procent / 100})` }} />
                  </span>
                )}
              </span>
              <span className="ok-sr">{i < nr ? R.zrobione : i === nr ? R.teraz : R.potem}</span>
            </li>
          ))}
        </ol>
        {proba.bezSieci ? (
          <p role="status" className="ok-wl-uwaga">
            <Warning size={18} aria-hidden="true" /> <span>{L.bezInternetu}</span>
          </p>
        ) : (
          proba.cisza > 0 && (
            <p className="ok-wl-uwaga">
              <Warning size={18} aria-hidden="true" /> <span>{R.cisza(proba.cisza)}</span>
            </p>
          )
        )}
        <div className="ok-actions">
          {proba.cisza > 0 && !proba.bezSieci && (
            <button type="button" className="ok-later" onClick={nowe(true)}>
              {R.porzuc}
            </button>
          )}
          <button type="button" className="ok-save" disabled aria-describedby="ok-wl-potem">
            {R.otworz}
          </button>
        </div>
        <p id="ok-wl-potem" className="ok-sr-drobne ok-wl-prawo">
          {R.otworzPotem}
        </p>
      </Rama>
    );
  }

  if (e === 'polaczony' && p.wpis?.stan === 'polaczony') return <Polaczony p={p} teraz={teraz} nowe={nowe(true)} onOtwarte={proba.zapomnij} onWroc={onWroc} />;

  if (e === 'blad' && p.wpis?.stan === 'blad') {
    const B = L.blad;
    const powod = B.powody[p.wpis.powod];
    return (
      <Rama {...wspolne} tytul={B.tytul} intro={<span role="status">{powod.co}</span>}>
        <p className="ok-wl-uwaga">
          <Warning size={18} aria-hidden="true" /> <span>{powod.zrob}</span>
        </p>
        <p className="ok-sr-opis">{B.dalej}</p>
        <div className="ok-actions">
          {p.wpis.powod === 'zly_podpis' && (
            <a className="ok-later" href={adresNapisz()}>
              {T.serwer.napisz}
            </a>
          )}
          <button type="button" className="ok-save" onClick={nowe(true)}>
            {L.czekam.nowe}
          </button>
        </div>
        <Stopka onPlatny={onPlatny} />
      </Rama>
    );
  }

  if (e === 'zgubiona')
    return (
      <Rama {...wspolne} tytul={L.zgubiona.tytul} intro={<span role="status">{L.zgubiona.intro}</span>}>
        <div className="ok-wl-polecenia">
          <Polecenie tekst={T.wlasnySerwer.naSerwerze.status} opis={L.zgubiona.status} />
          <Polecenie tekst={T.wlasnySerwer.naSerwerze.polacz} opis={L.zgubiona.polacz} />
        </div>
        <div className="ok-actions">
          <button type="button" className="ok-later" onClick={nowe(true)}>
            {L.czekam.nowe}
          </button>
        </div>
      </Rama>
    );

  return (
    <Rama {...wspolne} tytul={L.wygaslo.tytul} intro={<span role="status">{L.wygaslo.intro}</span>}>
      <div className="ok-actions ok-wl-lewo">
        <button type="button" className="ok-save" onClick={nowe()}>
          {L.czekam.nowe}
        </button>
      </div>
      <Stopka onPlatny={onPlatny} />
    </Rama>
  );
}

function Polaczony({ p, teraz, nowe, onOtwarte, onWroc }: { p: Proba; teraz: number; nowe: () => void; onOtwarte: () => void; onWroc: () => void }) {
  const O = T.wlasnySerwer.linux.polaczony;
  const Z = T.wlasnySerwer.linux.zamiana;
  const nazwa = p.wpis?.stan === 'polaczony' ? p.wpis.nazwa : '';
  const cel = doOtwarcia(p, teraz);
  const [pytam, setPytam] = useState(false);
  const [stan, setStan] = useState<'' | 'otwieram' | 'blad'>('');
  const wspolne = { ekran: `wlasny/${pytam ? 'zamiana' : 'linux'}`, auto: true };

  const otworz = () => {
    if (!cel) return;
    setStan('otwieram');
    // Ten sam adres co po połączeniu z kupionym serwerem: najpierw konto AI, potem praca.
    history.replaceState(null, '', `${location.pathname}?sciezka=serwer&krok=ai#para=${cel.para}`);
    if (!przyjmijParowanie()) {
      setPytam(false);
      return setStan('blad');
    }
    zapiszPareWlasnego(false, nazwa);
    onOtwarte();
    // Pełne wczytanie strony: pilot łączy się od nowa, już z tym Kamilem.
    location.reload();
  };

  if (pytam)
    return (
      <Rama {...wspolne} tytul={Z.tytul} intro={Z.intro} wstecz={() => setPytam(false)}>
        <div className="ok-actions">
          <button type="button" className="ok-later" onClick={() => setPytam(false)}>
            {Z.zostaw}
          </button>
          <button type="button" className="ok-save" onClick={otworz} disabled={stan === 'otwieram'}>
            {Z.przelacz}
          </button>
        </div>
      </Rama>
    );
  if (!cel || stan === 'blad') {
    const kiedy = new Date(p.kiedy).toLocaleString(LOKALIZACJA, { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
    return (
      <Rama {...wspolne} tytul={O.potem.tytul} intro={O.potem.intro(nazwa, kiedy)} wstecz={onWroc}>
        <p role="status" className="ok-wl-uwaga">
          <Warning size={18} aria-hidden="true" /> <span>{stan === 'blad' ? O.nieOtwarto : O.poCzasie}</span>
        </p>
        <PoleceniaSerwera />
        <div className="ok-actions">
          <button type="button" className="ok-later" onClick={nowe}>
            {T.wlasnySerwer.moj.kolejny}
          </button>
        </div>
      </Rama>
    );
  }
  return (
    <Rama {...wspolne} tytul={O.tytul} intro={<span role="status">{O.intro(nazwa)}</span>} wstecz={onWroc}>
      <p className="ok-wl-dobrze">
        <CheckCircle size={20} weight="fill" aria-hidden="true" /> <span>{O.dalej}</span>
      </p>
      <div className="ok-actions ok-wl-lewo">
        {wOknie() ? (
          <a className="ok-save" href={cel.adres} target="_blank" rel="noopener noreferrer">
            {O.otworz} <ArrowRight size={17} aria-hidden="true" />
          </a>
        ) : (
          <button type="button" className="ok-save" disabled={stan === 'otwieram'} onClick={() => (para() ? setPytam(true) : otworz())}>
            {stan === 'otwieram' ? O.otwieram : O.otworz}
          </button>
        )}
      </div>
      {wOknie() && <p className="ok-sr-drobne">{O.otworzWPrzegladarce}</p>}
      <Polecenie tekst={T.wlasnySerwer.naSerwerze.polacz} opis={O.telefon} />
      <div className="ok-wl-stopka">
        <p>{T.wlasnySerwer.wspolne.odpowiedzialnosc}</p>
      </div>
    </Rama>
  );
}

/* ---------- Docker Compose, Mac, połączony ---------- */

function Docker({ onWroc, onPlatny }: { onWroc: () => void; onPlatny: () => void }) {
  const D = T.wlasnySerwer.docker;
  return (
    <Rama ekran="wlasny/docker" tytul={D.tytul} intro={D.intro} wstecz={onWroc} auto>
      <p className="ok-sr-uwaga">{D.ubuntu}</p>
      <div className="ok-wl-polecenia">
        <Polecenie tekst={DOCKER_START} opis={D.start} />
        <Polecenie tekst={DOCKER_POLACZ} opis={D.polacz} />
      </div>
      <p className="ok-sr-uwaga">{D.polaczOpis}</p>
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onWroc}>
          {D.wroc}
        </button>
      </div>
      <Stopka onPlatny={onPlatny} />
    </Rama>
  );
}

const PLIK_MAC = 'pobierz/OpenKamil-mac.dmg';

function Mac({ onWroc, onPlatny }: { onWroc: () => void; onPlatny: () => void }) {
  const M = T.wlasnySerwer.mac;
  const plik = wOknie() ? { href: `https://openkamil.com/${PLIK_MAC}`, target: '_blank', rel: 'noopener noreferrer' } : { href: `/${PLIK_MAC}`, download: true };
  const kroki = [
    {
      ...M.kroki.zainstaluj,
      pod: (
        <a className="ok-small ok-pobierz" {...plik}>
          <AppleLogo size={15} weight="fill" aria-hidden="true" /> {M.pobierz}
        </a>
      ),
    },
    { ...M.kroki.wlacz, pod: jestCalaDoba() && <WlaczTutaj /> },
    { ...M.kroki.polacz, pod: null },
  ];
  return (
    <Rama ekran="wlasny/mac" tytul={M.tytul} intro={M.intro} wstecz={onWroc} auto>
      <ol className="ok-wl-kroki">
        {kroki.map((k, i) => (
          <li key={k.co}>
            <span aria-hidden="true">{i + 1}</span>
            <div>
              <h2>{k.co}</h2>
              <p>{k.opis}</p>
              {k.pod}
            </div>
          </li>
        ))}
      </ol>
      <section className="ok-wl-granice">
        <h2>{M.pamietaj}</h2>
        <ul>
          {M.granice.map((g) => (
            <li key={g}>{g}</li>
          ))}
        </ul>
      </section>
      <Stopka onPlatny={onPlatny} />
    </Rama>
  );
}

/** Okno otwarte w aplikacji na Macu: ten sam przełącznik co w Ustawieniach, z prawdziwym stanem. */
function WlaczTutaj() {
  const { stan, ustaw, blad } = useCalaDoba();
  const C = T.wlasnySerwer.calaDoba;
  return (
    <>
      <label className="ok-zgoda ok-wl-tutaj">
        <input type="checkbox" checked={stan?.wlaczone ?? false} disabled={!stan} onChange={(e) => ustaw(e.target.checked)} />
        <span>
          {T.wlasnySerwer.mac.kroki.wlaczTu}
          {stan?.wlaczone && ` ${stan.nieZasypia ? C.sen.nieSpi : C.sen.spi}.`}
        </span>
      </label>
      {blad && (
        <p role="alert" className="ok-err">
          {C.nieZapisano}
        </p>
      )}
    </>
  );
}

function Moj({ onWroc, onKolejny }: { onWroc: () => void; onKolejny: () => void }) {
  const M = T.wlasnySerwer.moj;
  const [s, setS] = useState(pilot.stan);
  useEffect(() => (pilotAktywny() ? pilot.subskrybuj(setS) : undefined), []);
  const opis = opisStanu(s);
  const nazwa = paraWlasnego()?.nazwa;
  return (
    <Rama ekran="wlasny/moj" tytul={M.tytul} intro={M.intro} wstecz={onWroc} auto>
      <div className={`ok-sr-stan${opis.klasa === 'is-ok' ? ' is-dobrze' : opis.klasa === 'is-off' ? ' is-zle' : ''}`} role="status">
        <b>
          <i aria-hidden="true" /> {nazwa ? `${nazwa}: ${opis.krotko.toLowerCase()}` : opis.krotko}
        </b>
        <span>{opis.dlugo}</span>
      </div>
      <PoleceniaSerwera />
      <div className="ok-actions">
        <button type="button" className="ok-later" onClick={onKolejny}>
          {M.kolejny}
        </button>
        <button type="button" className="ok-save" onClick={onWroc}>
          {M.wroc}
        </button>
      </div>
    </Rama>
  );
}
