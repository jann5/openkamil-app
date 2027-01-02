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
import { NaukaNaRozmowach } from './NaukaNaRozmowach';
import { naTelefonie, POBIERZ_MAC, POBIERZ_WINDOWS, UruchomKamila, WINDOWS_GOTOWY } from './kamilLokalnie';
import { trescBledu, wJezykuOkna } from './bledyApi';
import { pilotAktywny } from './telefon';
import { odpytuj } from '../app/odpytuj';
import { powodPrzerwania } from '../app/pierwszeKonto';
import { pobieranieZ, postepPobierania, type Pobieranie } from '../app/pobieranie';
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

/** Oficjalny program dostawcy się pobiera (setki MB): ile już jest. */
export function PostepProgramu({ nazwa, stan }: { nazwa: string; stan: Pobieranie }) {
  const { procent, napis } = postepPobierania(stan);
  const tekst = T.polaczKonto.pobieram(nazwa);
  return (
    <div className="ok-postep">
      <span>{tekst}</span>
      <span className="ok-postep-ile">{napis}</span>
      <progress className="ok-sr-postep" max={100} value={procent ?? undefined} aria-label={tekst} />
    </div>
  );
}

export function Logowanie({
  ai,
  konto,
  etykieta,
  bezKomputera,
  propozycja,
  odRazu,
  onCzeka,
  onAnuluj,
  onOk,
}: {
  ai: DostawcaZLogowaniem;
  konto?: string;
  etykieta?: string;
  /** Ekran już sam proponuje konto z tego komputera: tu zostaje tylko nowe logowanie. */
  bezKomputera?: boolean;
  /** Konto z tego komputera, które ekran już zna: propozycja stoi od razu, a nie dopiero po ponownym sprawdzeniu. */
  propozycja?: KontoZKomputera | null;
  /** Człowiek już kliknął „Połącz”: strona logowania otwiera się bez drugiego kliknięcia (tylko gdy Kamil jest na tym komputerze;
   *  zdalnie kartę musi otworzyć kliknięcie, inaczej zablokuje ją przeglądarka). */
  odRazu?: boolean;
  /** Strona logowania jest otwarta i czekamy na człowieka (`true`) albo już nie (`false`). */
  onCzeka?: (czeka: boolean) => void;
  onAnuluj?: () => void;
  onOk: (k: KontoAi) => void;
}) {
  const [stan, setStan] = useState<'ladowanie' | 'start' | 'czeka'>('ladowanie');
  const [info, setInfo] = useState<StartLogowania | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [val, setVal] = useState('');
  const [niedostepny, setNiedostepny] = useState<string | null>(null);
  const [zKomputera, setZKomputera] = useState<KontoZKomputera | null>(propozycja ?? null);
  // Bramka podglądu nie wpuściła tej przeglądarki: przycisk logowania nic by nie dał, więc go nie pokazujemy.
  const [zamkniete, setZamkniete] = useState(false);
  // „Na tym komputerze”, a Kamil jeszcze tam nie działa: pokazujemy, jak go uruchomić, i co chwilę sprawdzamy, czy już wstał.
  const [nieMaKamila, setNieMaKamila] = useState(false);
  const [proba, setProba] = useState(0);
  const [nauka, setNauka] = useState<KontoAi['nauka']>(null);
  // Aplikacja na komputer: oficjalny program dostawcy pobiera się dopiero po „Połącz” (serwer zaczyna przy logowaniu).
  const [pobieranie, setPobieranie] = useState<Pobieranie | null>(null);
  const brakProgramu = useRef(false);
  const [niePobrany, setNiePobrany] = useState(false);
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
  const czeka = stan === 'czeka';
  useEffect(() => onCzeka?.(czeka), [czeka, onCzeka]);
  const zacznijOdRazu = useRef(!!odRazu);
  const zaczete = useRef(0);
  // Logowanie zaczęte przez ten komponent i jeszcze niezakończone. Także wtedy, gdy program dostawcy dopiero się pobiera.
  const trwa = useRef(false);
  // Numer próby. Odpowiedź na próbę porzuconą (inna metoda, „Anuluj”, zamknięte okno) niczego już nie zmienia ani nie otwiera.
  const numer = useRef(0);
  // Zawsze najnowsze onOk (np. z nazwą konta wpisaną po kliknięciu „Zaloguj”) i najwyżej jedno wywołanie.
  const onOkRef = useRef(onOk);
  useEffect(() => {
    onOkRef.current = onOk;
  });
  const skonczone = useRef(false);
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
        setNauka(k.nauka);
        brakProgramu.current = !!k.instalacja;
        setPobieranie(pobieranieZ(k));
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
      numer.current += 1;
      zamknijKarte();
      if (trwa.current) void apiAi.anuluj(ai, konto).catch(() => {});
      trwa.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ai, konto, proba]);

  // Program dostawcy się pobiera: pokazujemy postęp. Gdy zaczął kto inny (np. to okno otwarte drugi raz), po końcu
  // odświeżamy stan, żeby od razu pokazać np. konto zalogowane na tym komputerze.
  const pobieraSie = pobieranie !== null;
  useEffect(() => {
    if (stan !== 'start' || (!pobieraSie && !(busy && brakProgramu.current))) return;
    return odpytuj({
      coMs: 1000,
      pobierz: () => apiAi.status(ai, konto),
      wynik: (k) => {
        brakProgramu.current = !!k.instalacja;
        const teraz = pobieranieZ(k);
        if (teraz || k.instalacja === 'potrzebna') return setPobieranie((p) => teraz ?? p);
        setPobieranie(null);
        if (busy) return;
        if (k.instalacja === 'blad') {
          setNiePobrany(true);
          setBlad(T.polaczKonto.niePobrano(nazwa));
        }
        setProba((p) => p + 1);
      },
    });
  }, [pobieraSie, busy, stan, ai, konto, nazwa]);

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
    setNiePobrany(false);
    if (brakProgramu.current) setPobieranie((p) => p ?? { pobrano: 0, rozmiar: null });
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
    const moja = (numer.current += 1);
    trwa.current = true;
    apiAi
      .start(ai, konto, etykieta, { przegladarka: zdalnie ? 'zdalna' : 'lokalna', metoda })
      .then((r) => {
        if (numer.current !== moja) return; // kto porzucił próbę, ten już ją anulował i zamknął jej kartę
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
        if (numer.current !== moja) return;
        trwa.current = false;
        zamknijKarte();
        if (brakKamila(e)) setNieMaKamila(true);
        else if (brakDostepu(e)) setZamkniete(true);
        else {
          setNiePobrany(brakProgramu.current);
          setBlad(trescBledu(e));
        }
      })
      .finally(() => {
        if (numer.current !== moja) return;
        setPobieranie(null);
        setBusy(false);
      });
  };
  const uzyjKomputera = () => {
    setBusy(true);
    setBlad(null);
    const moja = (numer.current += 1);
    trwa.current = true; // tu też może się najpierw pobierać program
    apiAi
      .uzyjKomputera(ai, konto, etykieta)
      .then((k) => numer.current === moja && gotowe(k))
      .catch((e: unknown) => numer.current === moja && setBlad(trescBledu(e)))
      .finally(() => {
        if (numer.current !== moja) return;
        trwa.current = false;
        setBusy(false);
      });
  };
  const anuluj = () => {
    zamknijKarte();
    numer.current += 1;
    trwa.current = false;
    setInfo(null);
    setVal('');
    setBlad(null);
    setBusy(false);
    void apiAi.anuluj(ai, konto).catch(() => {});
    setStan('start');
    onAnuluj?.();
  };
  /** Zmiana metody (przez aplikację, adres, kod): kończy bieżące logowanie i zaczyna od nowa wybraną metodą. */
  const zmienMetode = (m: MetodaLogowania) => {
    const moja = (numer.current += 1);
    trwa.current = false;
    setInfo(null);
    setVal('');
    // Nową kartę otwieramy teraz, w kliknięciu (po odpowiedzi serwera przeglądarka zablokowałaby okno).
    zamknijKarte();
    const nowa = przegladarkaLokalna() || m === 'aplikacja' ? null : window.open('', '_blank');
    kartaLogowania.current = nowa;
    void apiAi
      .anuluj(ai, konto)
      .catch(() => {})
      .then(() => {
        if (numer.current !== moja) return;
        kartaLogowania.current = null; // start() zamyka poprzednią kartę, a ta jest już dla nowego logowania
        start(m, nowa);
      });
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
    const alert = blad && (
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
    );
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
            <NaukaNaRozmowach nauka={nauka} />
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
            {niePobrany && alert}
            {pobieranie ? (
              <PostepProgramu nazwa={nazwa} stan={pobieranie} />
            ) : (
              <button type="button" className={`ok-small${zKomputera ? '' : ' is-dark'}`} onClick={() => start()} disabled={busy}>
                {busy ? (
                  <>
                    <Spinner /> {P.przygotowuje}
                  </>
                ) : niePobrany ? (
                  P.sprobujPonownie
                ) : (
                  P.kroki.zalogujW(nazwa)
                )}
              </button>
            )}
          </>
        )}
        {!niePobrany && alert}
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
        <NaukaNaRozmowach nauka={nauka} />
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
        <NaukaNaRozmowach nauka={nauka} />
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
      <NaukaNaRozmowach nauka={nauka} />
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
