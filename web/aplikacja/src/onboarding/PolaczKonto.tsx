/*
 * Prawdziwe łączenie konta AI (subskrypcji) przez oficjalny program dostawcy. Używane w kroku „Konto AI” onboardingu
 * i w oknie „Dodaj konto AI” w ustawieniach. Bez klucza API i bez wklejania tokenu.
 *
 * Na komputerze lokalnym: program dostawcy sam otwiera przeglądarkę, człowiek loguje się i zatwierdza, a Kamil zauważa,
 * że się udało. Żadnego kodu. Kod ze strony (tylko Claude) jest awaryjny, gdy przeglądarka nie wróci na adres lokalny.
 * Na serwerze zdalnym, ChatGPT i Gemini: najpierw przekaźnik „serwer z aplikacją”. Strona daje aplikacji OpenKamil na komputerze
 * człowieka jednorazowy bilet (odnośnik openkamil://polacz), aplikacja otwiera stronę logowania, odbiera powrót przeglądarki
 * na adresie lokalnym i przekazuje go serwerowi. Człowiek niczego nie kopiuje. Wklejanie zostaje pod „Nie działa?”.
 * Gdy to nie wchodzi w grę (Claude, telefon, „Nie działa?”): trzy kroki, w KrokiLogowania.tsx. Claude i
 * Gemini: kod ze strony logowania. ChatGPT: adres strony, na którą wróciła przeglądarka (nic nie trzeba włączać), albo kod
 * jednorazowy (wymaga ustawienia w ChatGPT). Tryb wybiera położenie przeglądarki (adres, pod którym otwarto aplikację),
 * a nie adres, z którego serwer widzi żądanie.
 * Serwer: src/openkamil/ai.
 */
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { CircleNotch } from '@phosphor-icons/react';
import { apiAi, brakDostepu, brakKamila, naWierzch, przegladarkaLokalna, type DostawcaZLogowaniem, type KontoAi, type KontoZKomputera, type MetodaLogowania, type StartLogowania } from './apiAi';
import { AI_NAME } from './data';
import { KrokiLogowania } from './KrokiLogowania';
import { naTelefonie, POBIERZ_MAC, POBIERZ_WINDOWS, UruchomKamila, WINDOWS_GOTOWY } from './kamilLokalnie';
import { trescBledu, wJezykuOkna } from './bledyApi';
import { pilotAktywny } from './telefon';
import { odpytuj } from '../app/odpytuj';
import { powodPrzerwania } from '../app/pierwszeKonto';
import { pilnujPowrotu } from '../app/powrot';
import { T } from '../i18n';

/** Ile sekund aplikacja ma na odebranie biletu (jak BILET_ODBIOR_S na serwerze, z małym zapasem). */
const BILET_ODBIOR_S = 115;

/** Odnośnik, który otwiera aplikację OpenKamil i przekazuje jej bilet tego jednego logowania na tym serwerze. */
export function odnosnikAplikacji(bilet: string): string {
  return `openkamil://polacz?serwer=${encodeURIComponent(location.origin)}&bilet=${encodeURIComponent(bilet)}`;
}

export function Spinner() {
  return <CircleNotch size={14} className="ok-spin" aria-hidden="true" />;
}

type PropsLogowania = Parameters<typeof KrokLogowania>[0];

const USTAWIENIA_COPILOTA = 'https://github.com/settings/copilot/features';

/** Logowanie u dostawcy razem z tym, co człowiek ma wiedzieć, zanim połączy konto (widoczne też, gdy czekamy na przeglądarkę). */
export function Logowanie(p: PropsLogowania) {
  const U = T.polaczKonto.uczenieCopilot;
  return (
    <>
      <KrokLogowania {...p} />
      {p.ai === 'copilot' && (
        <p className="ok-more">
          <small>
            {U.przed}{' '}
            <a href={USTAWIENIA_COPILOTA} target="_blank" rel="noopener noreferrer">
              {U.link}
            </a>{' '}
            {U.po} <span lang="en">“Allow GitHub to use my data for AI model training”</span>.
          </small>
        </p>
      )}
      {p.ai === 'grok' && (
        <p className="ok-more">
          <small>{T.polaczKonto.uczenieGrok}</small>
        </p>
      )}
    </>
  );
}

function KrokLogowania({
  ai,
  konto,
  etykieta,
  bezKomputera,
  odRazu,
  onAnuluj,
  onOk,
}: {
  ai: DostawcaZLogowaniem;
  konto?: string;
  etykieta?: string;
  /** Ekran już sam proponuje konto z tego komputera: tu zostaje tylko nowe logowanie. */
  bezKomputera?: boolean;
  /** Człowiek już kliknął „Połącz”: strona logowania otwiera się bez drugiego kliknięcia (tylko gdy Kamil jest na tym komputerze;
   *  zdalnie kartę musi otworzyć kliknięcie, inaczej zablokuje ją przeglądarka). */
  odRazu?: boolean;
  onAnuluj?: () => void;
  onOk: (k: KontoAi) => void;
}) {
  const [stan, setStan] = useState<'ladowanie' | 'start' | 'czeka'>('ladowanie');
  const [info, setInfo] = useState<StartLogowania | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [val, setVal] = useState('');
  const [niedostepny, setNiedostepny] = useState<string | null>(null);
  const [zKomputera, setZKomputera] = useState<KontoZKomputera | null>(null);
  // Bramka podglądu nie wpuściła tej przeglądarki: przycisk logowania nic by nie dał, więc go nie pokazujemy.
  const [zamkniete, setZamkniete] = useState(false);
  // „Na tym komputerze”, a Kamil jeszcze tam nie działa: pokazujemy, jak go uruchomić, i co chwilę sprawdzamy, czy już wstał.
  const [nieMaKamila, setNieMaKamila] = useState(false);
  const [proba, setProba] = useState(0);
  // Aplikacja na komputer: oficjalny program dostawcy jeszcze się pobiera (serwer zaczyna, gdy człowiek wybierze dostawcę).
  const [pobieranie, setPobieranie] = useState(false);
  // Logowanie przez aplikację OpenKamil: czy aplikacja już odebrała bilet, czy pokazać „Pobierz aplikację”, czy bilet wygasł.
  const [odebrala, setOdebrala] = useState(false);
  const [podpowiedz, setPodpowiedz] = useState(false);
  const [biletWygasl, setBiletWygasl] = useState(false);
  useEffect(() => {
    if (!nieMaKamila) return;
    const t = window.setTimeout(() => setProba((p) => p + 1), 3000);
    return () => window.clearTimeout(t);
  }, [nieMaKamila, proba]);
  // Wrócił z przeglądarki, a konta dalej nie ma: „Otwórz stronę jeszcze raz” wychodzi spod „Nie działa?”.
  const [wrocil, setWrocil] = useState(false);
  const zacznijOdRazu = useRef(!!odRazu);
  const zaczete = useRef(0);
  const trwa = useRef(false); // logowanie rozpoczęte przez ten komponent i jeszcze niezakończone
  // Zawsze najnowsze onOk (np. z nazwą konta wpisaną po kliknięciu „Zaloguj”) i najwyżej jedno wywołanie.
  const onOkRef = useRef(onOk);
  useEffect(() => {
    onOkRef.current = onOk;
  });
  const skonczone = useRef(false);
  // Okno logowania jeszcze otwarte. Odpowiedź serwera, która przyjdzie po zamknięciu, nie może już niczego zmieniać.
  const otwarte = useRef(true);
  useEffect(() => {
    otwarte.current = true;
    return () => {
      otwarte.current = false;
    };
  }, []);
  // Karta logowania otwarta przez nas. Kod ze starej karty (z poprzedniej próby) nie pasuje do nowego logowania, więc przy
  // każdym starcie, anulowaniu i po sukcesie zamykamy poprzednią kartę.
  const kartaLogowania = useRef<Window | null>(null);
  const zamknijKarte = () => {
    try {
      kartaLogowania.current?.close();
    } catch {
      /* przeglądarka nie pozwala zamknąć karty: trudno */
    }
    kartaLogowania.current = null;
  };
  const gotowe = (k: KontoAi) => {
    if (skonczone.current) return;
    skonczone.current = true;
    zamknijKarte();
    onOkRef.current(k);
  };
  const nazwa = AI_NAME[ai];
  const P = T.polaczKonto;

  // Stan na wejściu: może już być połączone (np. po odświeżeniu strony) albo trwać poprzednie logowanie.
  useEffect(() => {
    let zywy = true;
    apiAi
      .status(ai, konto)
      .then((k) => {
        if (!zywy) return;
        setNieMaKamila(false);
        setPobieranie(k.instalacja === 'trwa' || k.instalacja === 'potrzebna');
        if (k.zalogowany) return gotowe(k);
        if (!k.dostepny) setNiedostepny(wJezykuOkna(k.powod) ?? T.polaczKonto.niedostepne);
        else if (zacznijOdRazu.current && przegladarkaLokalna()) {
          zacznijOdRazu.current = false;
          setBusy(true);
          // Porzucona wcześniejsza próba nie może zatrzymać tej, o którą człowiek właśnie poprosił.
          const wolne = k.logowanie_w_toku ? apiAi.anuluj(ai, konto).catch(() => {}) : Promise.resolve();
          void wolne.then(() => zywy && start());
        } else if (k.logowanie_w_toku) setBlad(T.polaczKonto.poprzednieTrwa);
        setStan('start');
        // Człowiek może już mieć to logowanie na tym komputerze (np. własny Claude Code): proponujemy użycie go jednym kliknięciem.
        // Tylko gdy otwarto Kamila bezpośrednio na tym komputerze. Serwer i tak odrzuca takie żądanie przez tunel lub bramkę.
        if (!bezKomputera && przegladarkaLokalna() && k.dostepny) {
          apiAi
            .komputer()
            .then((l) => zywy && setZKomputera(l.find((x) => x.dostawca === ai) ?? null))
            .catch(() => {});
        }
      })
      .catch((e: Error) => {
        if (!zywy) return;
        if (brakKamila(e)) setNieMaKamila(true);
        else if (brakDostepu(e)) setZamkniete(true);
        else setBlad(trescBledu(e));
        setStan('start');
      });
    return () => {
      zywy = false;
      zamknijKarte();
      if (trwa.current) void apiAi.anuluj(ai, konto).catch(() => {});
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ai, konto, proba]);

  // Program dostawcy się pobiera: gdy skończy, odświeżamy stan, żeby od razu pokazać np. konto zalogowane na tym komputerze.
  useEffect(() => {
    if (!pobieranie || busy || stan === 'czeka') return;
    return odpytuj({
      coMs: 2000,
      pobierz: () => apiAi.status(ai, konto),
      wynik: (k) => {
        if (k.instalacja === 'trwa' || k.instalacja === 'potrzebna') return;
        setPobieranie(false);
        setProba((p) => p + 1);
      },
    });
  }, [pobieranie, busy, stan, ai, konto]);

  // Dopóki czekamy na człowieka, pytamy serwer o stan: program dostawcy kończy sam po zatwierdzeniu w przeglądarce.
  useEffect(() => {
    if (stan !== 'czeka') return;
    // Nie kręcimy się bez końca: po czasie logowania albo po kilku nieudanych pytaniach z rzędu mówimy, co się stało.
    let bledy = 0;
    const przerwij = (tekst: string) => {
      stop();
      trwa.current = false;
      setInfo(null);
      setBlad(tekst);
      setStan('start');
    };
    const stop = odpytuj({
      coMs: 2000,
      pobierz: () => apiAi.status(ai, konto),
      wynik: (k) => {
        bledy = 0;
        if (k.aplikacja_odebrala) setOdebrala(true);
        if (k.zalogowany) {
          stop();
          trwa.current = false;
          naWierzch(); // logowanie było w przeglądarce: wracamy do okna aplikacji
          gotowe(k);
        } else if (!k.logowanie_w_toku)
          przerwij(powodPrzerwania(Date.now() - zaczete.current, info?.limit_s ?? 600) === 'za_dlugo' ? T.polaczKonto.zaDlugo : T.polaczKonto.przerwane);
      },
      blad: () => {
        bledy += 1;
        if (bledy >= 5) przerwij(T.polaczKonto.serwerMilczy);
      },
      najdluzejMs: ((info?.limit_s ?? 600) + 15) * 1000,
      poCzasie: () => przerwij(T.polaczKonto.zaDlugo),
    });
    const koniecPilnowania = pilnujPowrotu(window, () => setWrocil(true));
    return () => {
      stop();
      koniecPilnowania();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stan, ai, konto]);

  // Przez aplikację OpenKamil: tylko Kamil na serwerze (zdalnie), ChatGPT i Gemini, i nie na telefonie (tam nie ma aplikacji).
  // W panelu sparowanego serwera też nie: aplikacja nie ma do niego adresu, więc człowiek wkleja adres strony po logowaniu.
  const przezAplikacje = !przegladarkaLokalna() && (ai === 'chatgpt' || ai === 'gemini') && !naTelefonie() && !pilotAktywny();

  // Bilet ważny krótko: najpierw podpowiedź „Nie masz aplikacji?”, a po czasie odbioru propozycja nowego odnośnika.
  useEffect(() => {
    if (stan !== 'czeka' || info?.metoda !== 'aplikacja' || odebrala) return;
    const t1 = window.setTimeout(() => setPodpowiedz(true), 6000);
    const t2 = window.setTimeout(() => setBiletWygasl(true), BILET_ODBIOR_S * 1000);
    return () => {
      window.clearTimeout(t1);
      window.clearTimeout(t2);
    };
  }, [stan, info, odebrala]);

  const start = (wybrana?: MetodaLogowania, otwarta?: Window | null) => {
    setBusy(true);
    setBlad(null);
    setOdebrala(false);
    setPodpowiedz(false);
    setBiletWygasl(false);
    setWrocil(false);
    // Kamil zdalnie (nie na tym komputerze): CLI nie otworzy przeglądarki u człowieka, więc otwieramy kartę sami.
    // Pustą kartę otwieramy od razu w kliknięciu (inaczej przeglądarka zablokuje okno), adres ustawiamy po odpowiedzi.
    // Serwer dostaje położenie przeglądarki, bo tylko my je znamy (tunel sprawia, że serwer widzi każde żądanie jako lokalne).
    // Przez aplikację karty nie otwieramy: stronę logowania otworzy aplikacja OpenKamil.
    const zdalnie = !przegladarkaLokalna();
    const metoda = wybrana ?? (przezAplikacje ? 'aplikacja' : undefined);
    zamknijKarte();
    const okno = otwarta ?? (zdalnie && metoda !== 'aplikacja' ? window.open('', '_blank') : null);
    kartaLogowania.current = okno;
    apiAi
      .start(ai, konto, etykieta, { przegladarka: zdalnie ? 'zdalna' : 'lokalna', metoda })
      .then((r) => {
        if (!otwarte.current) {
          // Zamknięto okno, zanim serwer odpowiedział: logowanie po cichu przerywamy.
          try {
            okno?.close();
          } catch {
            /* trudno */
          }
          void apiAi.anuluj(ai, konto).catch(() => {});
          return;
        }
        trwa.current = true;
        zaczete.current = Date.now();
        setInfo(r);
        setStan('czeka');
        if (r.kod_urzadzenia) void navigator.clipboard?.writeText(r.kod_urzadzenia).catch(() => {});
        if (r.metoda === 'aplikacja' && r.bilet) {
          // Otwieramy aplikację od razu. Przeglądarka może o to zapytać albo zablokować (zbyt długo od kliknięcia),
          // dlatego na ekranie jest też przycisk z tym samym odnośnikiem.
          window.location.href = odnosnikAplikacji(r.bilet);
        } else if (okno && r.adres) okno.location.href = r.adres;
        else zamknijKarte();
      })
      .catch((e: Error) => {
        if (!otwarte.current) return;
        zamknijKarte();
        if (brakKamila(e)) setNieMaKamila(true);
        else if (brakDostepu(e)) setZamkniete(true);
        else setBlad(trescBledu(e));
      })
      .finally(() => otwarte.current && setBusy(false));
  };
  const uzyjKomputera = () => {
    setBusy(true);
    setBlad(null);
    apiAi
      .uzyjKomputera(ai, konto, etykieta)
      .then(gotowe)
      .catch((e: unknown) => setBlad(trescBledu(e)))
      .finally(() => setBusy(false));
  };
  const anuluj = () => {
    zamknijKarte();
    trwa.current = false;
    setInfo(null);
    setVal('');
    setBlad(null);
    void apiAi.anuluj(ai, konto).catch(() => {});
    setStan('start');
    onAnuluj?.();
  };
  /** Zmiana metody (przez aplikację, adres, kod): kończy bieżące logowanie i zaczyna od nowa wybraną metodą. */
  const zmienMetode = (m: MetodaLogowania) => {
    trwa.current = false;
    setInfo(null);
    setVal('');
    // Nową kartę otwieramy teraz, w kliknięciu (po odpowiedzi serwera przeglądarka zablokowałaby okno).
    zamknijKarte();
    const nowa = przegladarkaLokalna() || m === 'aplikacja' ? null : window.open('', '_blank');
    void apiAi
      .anuluj(ai, konto)
      .catch(() => {})
      .then(() => start(m, nowa));
  };
  const wyslij = (e: FormEvent) => {
    e.preventDefault();
    wyslijTekst(val.trim());
  };
  const wyslijTekst = (kod: string) => {
    if (!kod) return;
    setBusy(true);
    setBlad(null);
    setVal(''); // kod znika z pola od razu po wysłaniu
    apiAi
      .kod(ai, kod, konto)
      .then((k) => {
        trwa.current = false;
        gotowe(k);
      })
      .catch(async (e: Error) => {
        setBlad(trescBledu(e));
        // Claude po złym kodzie czeka na kolejny: wtedy zostawiamy pole. Gdy sesja się skończyła, wracamy na początek.
        const k = await apiAi.status(ai, konto).catch(() => null);
        if (!k?.logowanie_w_toku) {
          trwa.current = false;
          setInfo(null);
          setStan('start');
        }
      })
      .finally(() => setBusy(false));
  };

  if (stan === 'ladowanie') {
    return (
      <div className="ok-more">
        <p>
          <Spinner /> {P.sprawdzam}
        </p>
      </div>
    );
  }

  if (stan === 'start') {
    return (
      <div className="ok-more">
        {nieMaKamila ? (
          <UruchomKamila />
        ) : zamkniete ? (
          <p role="alert">{P.tylkoZespol}</p>
        ) : niedostepny ? (
          <p role="alert">{niedostepny}</p>
        ) : (
          <>
            {zKomputera && (
              <>
                <p>{P.jestKonto(zKomputera.tozsamosc ? `${nazwa} (${zKomputera.tozsamosc})` : nazwa)}</p>
                <button type="button" className="ok-small is-dark" onClick={uzyjKomputera} disabled={busy}>
                  {busy ? <><Spinner /><span className="ok-sr">{T.wspolne.laczy}</span></> : T.kreator.pierwsze.uzyj(nazwa)}
                </button>
                <p>
                  <small>{T.kreator.pierwsze.alboInne}</small>
                </p>
              </>
            )}
            {!zKomputera && (
              <p>{P.zalogujeszSie(nazwa)}</p>
            )}
            <button type="button" className={`ok-small${zKomputera ? '' : ' is-dark'}`} onClick={() => start()} disabled={busy}>
              {busy ? (
                <>
                  <Spinner /> {pobieranie ? P.pobieram(nazwa) : P.przygotowuje}
                </>
              ) : (
                T.polaczKonto.kroki.zalogujW(nazwa)
              )}
            </button>
          </>
        )}
        {blad && (
          <p role="alert" className="ok-err">
            {blad}
            {blad === P.poprzednieTrwa && (
              <>
                {' '}
                <button type="button" className="ok-small" onClick={anuluj}>
                  {P.anulujPoprzednie}
                </button>
              </>
            )}
          </p>
        )}
      </div>
    );
  }

  const link = (txt: string) => (
    <a href={info?.adres} target="_blank" rel="noopener noreferrer">
      {txt}
    </a>
  );
  const poleKodu = (
    <div className="ok-field">
      <label htmlFor="ok-secret">{P.kroki.kodZeStrony}</label>
      <span className="ok-inline">
        <input id="ok-secret" type="password" autoComplete="off" spellCheck={false} value={val} onChange={(e) => setVal(e.target.value)} />
        <button type="submit" className="ok-small" disabled={!val.trim() || busy}>
          {busy ? <><Spinner /><span className="ok-sr">{T.wspolne.laczy}</span></> : T.wspolne.polacz}
        </button>
      </span>
    </div>
  );

  if (info?.metoda === 'aplikacja' && info.bilet) {
    const odnosnik = odnosnikAplikacji(info.bilet);
    return (
      <div className="ok-more">
        {odebrala ? (
          <p>
            <Spinner /> {P.aplikacjaOtworzyla(nazwa)}
          </p>
        ) : biletWygasl ? (
          <>
            <p>{P.biletWygasl}</p>
            <button type="button" className="ok-small is-dark" onClick={() => zmienMetode('aplikacja')} disabled={busy}>
              {T.wspolne.sprobujPonownie}
            </button>
          </>
        ) : (
          <>
            <p>
              <Spinner /> {P.otwieramAplikacje}
            </p>
            <a className="ok-small is-dark" href={odnosnik}>
              {T.kreator.gotowe.otworzAplikacje}
            </a>
            {podpowiedz && (
              <p>
                <small>
                  {P.nieMaszAplikacji}{' '}
                  <a href={POBIERZ_MAC} rel="noopener noreferrer">
                    {P.maca}
                  </a>
                  {WINDOWS_GOTOWY && (
                    <>
                      {' '}
                      {P.albo}{' '}
                      <a href={POBIERZ_WINDOWS} rel="noopener noreferrer">
                        Windows
                      </a>
                    </>
                  )}
                  {P.zainstalujIKliknij}
                </small>
              </p>
            )}
          </>
        )}
        <details>
          <summary>{P.nieDziala}</summary>
          <p>{P.bezAplikacjiOpis(nazwa)}</p>
          <button type="button" className="ok-small" onClick={() => zmienMetode(ai === 'chatgpt' ? 'adres' : 'kod')} disabled={busy}>
            {P.bezAplikacji}
          </button>
        </details>
        <button type="button" className="ok-small" onClick={anuluj}>
          {T.wspolne.anuluj}
        </button>
        {blad && (
          <p role="alert" className="ok-err">
            {blad}
          </p>
        )}
      </div>
    );
  }

  if (info?.przegladarka === 'zdalna') {
    return (
      <div className="ok-more">
        <KrokiLogowania nazwa={nazwa} info={info} val={val} setVal={setVal} busy={busy} onWyslij={wyslijTekst} onMetoda={zmienMetode} link={link} />
        <button type="button" className="ok-small" onClick={anuluj}>
          {T.wspolne.anuluj}
        </button>
        {blad && (
          <p role="alert" className="ok-err">
            {blad}
          </p>
        )}
      </div>
    );
  }

  return (
    <form className="ok-more" onSubmit={wyslij}>
      {info?.kod_urzadzenia ? (
        <p>{P.otworzylemKod(nazwa)} {link(P.kliknijTutaj)}. {P.wpiszKod}</p>
      ) : (
        <p>
          <Spinner /> {P.otworzylem(nazwa)}
        </p>
      )}
      {info?.kod_urzadzenia && (
        <span className="ok-code is-big">
          <code>{info.kod_urzadzenia}</code>
        </span>
      )}
      {wrocil && !info?.kod_urzadzenia && <p>{P.nieDokonczone} {link(P.otworzPonownie)}.</p>}
      {!info?.kod_urzadzenia && (
        // Główny widok bez kodów. Awaryjna droga (strona nie otworzyła się, a Claude czasem pokazuje kod zamiast
        // „Gotowe”) jest schowana pod „Nie działa?”.
        <details>
          <summary>{P.nieDziala}</summary>
          {!wrocil && <p>{link(P.otworzPonownie)}.</p>}
          {info?.kod_awaryjny && (
            <>
              <p>{P.kodZamiast(nazwa)}</p>
              {poleKodu}
            </>
          )}
        </details>
      )}
      <button type="button" className="ok-small" onClick={anuluj}>
        {T.wspolne.anuluj}
      </button>
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
    </form>
  );
}

export function Wylogowanie({ ai, konto, onDone }: { ai: DostawcaZLogowaniem; konto?: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [blad, setBlad] = useState<string | null>(null);
  return (
    <div className="ok-more">
      <button
        type="button"
        className="ok-small"
        disabled={busy}
        onClick={() => {
          setBusy(true);
          apiAi
            .wyloguj(ai, konto)
            .then(onDone)
            .catch((e: unknown) => setBlad(trescBledu(e)))
            .finally(() => setBusy(false));
        }}
      >
        {busy ? <><Spinner /><span className="ok-sr">{T.polaczKonto.wylogowuje}</span></> : T.polaczKonto.wyloguj(AI_NAME[ai])}
      </button>
      {blad && (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      )}
    </div>
  );
}
