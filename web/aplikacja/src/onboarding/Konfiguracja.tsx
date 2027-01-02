/*
 * Konfiguracja OpenKamil:
 * gdzie działa → Slack → konto AI → gotowe. Wszystko na prawdziwym Kamilu (aplikacja na komputerze albo strona
 * połączona z nią). Serwer: gdy centrala sprzedaje, zakup i „Twój serwer” (Serwer.tsx), a po sparowaniu konto AI i Slack
 * na Kamilu na serwerze. Gdy sprzedaż jest wyłączona, o serwerze nie ma mowy.
 */
import { useEffect, useState, type ReactNode } from 'react';
import { ArrowRight, Check, Desktop } from '@phosphor-icons/react';
import { BrandColor } from '../ui/Brand';
import { Tile } from '../ui/Logo';
import { AI_NAME, EMPTY, TEAMS_GOTOWY, type Chat, type Path, type Setup, type UstawSetup } from './data';
import { apiAi, kamilNaKomputerze, ustawGdzieKamil, wAplikacji, wOknie, type ApiAi, type DostawcaZLogowaniem, type StanSlacka, type StanTeams } from './apiAi';
import { useDostawcyAi } from './dostawcyAi';
import { NadAplikacja } from './NadAplikacja';
import { TeamsWKroku, TeamsWOknie } from './PytanieTeams';
import { naLink, naTeams, czytajLink, odbierzLink, zapomnijLink } from './teamsLink';
import { adresAplikacji, czytajDolaczenie, naZaproszenie, odbierzZaproszenie, zapomnijDolaczenie, type Dolaczenie } from './dolaczenie';
import { naMacu, naTelefonie, SYSTEMY_APLIKACJI, UruchomKamila } from './kamilLokalnie';
import { POBIERZ_OD_RAZU } from './prostyStart';
import { para, pilot, pilotAktywny, przyjmijParowanie, type StanPilota } from './telefon';
import { ProsbaNaTelefonie } from '../app/ZalogujZTelefonu';
import { biletZHasza } from '../app/przejecieZdalnie';
import { przygotujTelefon } from './telefonPwa';
import { Logowanie, Spinner, Wylogowanie } from './PolaczKonto';
import { ModelWSieci } from './ModelWSieci';
import Rama from './Rama';
import { klientSerwera, Serwer } from './Serwer';
import { adresNapisz } from './TwojSerwer';
import { moje, paraPlatnego, paraSerwera, paraWlasnego, teraz, useOferta, zapiszPareSerwera, zapiszPareWlasnego } from './serweryApi';
import { czytajPolaczenie, czytajWejscie, mozeOdpowiedziec, nieOdpowiada, type Oferta } from './serwery';
import { LinkWlasny } from './LinkWlasny';
import { WLASNY_SERWER, wlasnyZAdresu } from './wlasnyWlaczony';
import WlasnySerwer, { Polecenie } from './WlasnySerwer';
import WyborMiejsca, { Route } from './WyborMiejsca';
import { PierwszeKonto } from './PierwszeKonto';
import { KafelekAi, KafleAi, PotrzebneKonto, TytulKont } from './KafelkiAi';
import { dostawcyDoWyboru, drogaStartu, krokiAplikacji, poKolei, type KrokDrogi } from '../app/pierwszeKonto';
import { DrogaStartu } from './ramaKontekst';
import { useKontoNaStart } from '../konto/KontoNaStart';
import Aplikacja, { IKONA_STARTU, type StartAplikacji } from '../app/Aplikacja';
import { pierwszeZadania, zapiszPierwsze } from '../app/pierwszeZadanie';
import { trescBledu } from './bledyApi';
import { odpytuj } from '../app/odpytuj';
import { pilnujPowrotu } from '../app/powrot';
import { etapDodawania, prosbaWyslana, zapamietajProsbe, zapomnijProsbe } from '../app/dodajSlacka';
import { T, zmienJezyk } from '../i18n';
import { WyborJezyka } from '../konto/Logowanie';

type StepId = 'gdzie' | 'pobierz' | 'serwer' | 'wlasny' | 'chat' | 'ai' | 'gotowe' | 'aplikacja';

function stepsFor(path: Path | null, zTeams = false): StepId[] {
  // W aplikacji na komputer: konto AI, komunikator i od razu praca (bez ekranu „Gotowe”). Udostępnianie zespołowi jest w Ustawieniach
  // (domyślnie nic nie wychodzi bez zgody), więc nie dokładamy go do pierwszego uruchomienia.
  if (wAplikacji()) return krokiAplikacji(zTeams);
  if (path === 'serwer') return ['gdzie', 'serwer', 'ai', 'chat', 'gotowe'];
  return ['gdzie', 'chat', 'ai', 'gotowe'];
}

/** Prawdziwy Kamil: aplikacja, strona połączona z Kamilem na komputerze albo przeglądarka sparowana z serwerem. */
const prawdziwyKamil = () => wAplikacji() || kamilNaKomputerze() || pilotAktywny();

/** Konfiguracja skończona w aplikacji na komputer: zapamiętana na tym komputerze (localStorage okna aplikacji). */
const KLUCZ_KONFIGURACJI = 'ok-konfiguracja';
function wczytajKonfiguracje(): Partial<Setup> | null {
  try {
    const v = localStorage.getItem(KLUCZ_KONFIGURACJI);
    return v ? (JSON.parse(v) as Partial<Setup>) : null;
  } catch {
    return null;
  }
}
function zapiszKonfiguracje(s: Setup) {
  try {
    localStorage.setItem(KLUCZ_KONFIGURACJI, JSON.stringify({ chat: s.chat, chatOk: s.chatOk, ai: s.ai, aiOk: s.aiOk }));
  } catch {
    /* brak miejsca albo zablokowane: przy następnym starcie konfiguracja pokaże się znowu */
  }
}

/** AI jest już wybrane albo odłożone. Okno zamknięte w połowie startu otwiera się dalej, a nie od początku. */
const KLUCZ_PO_AI = 'ok-start-po-ai';
const zapiszPoAi = (trwa: boolean) => {
  try {
    if (trwa) localStorage.setItem(KLUCZ_PO_AI, '1');
    else localStorage.removeItem(KLUCZ_PO_AI);
  } catch {
    /* bez pamięci okna start zacznie się od początku */
  }
};

/** Kroki z numerem „1 z 3”: bez wyboru miejsca, zakupu i „Gotowe”. */
const liczone = (path: Path | null, zTeams: boolean): StepId[] => stepsFor(path, zTeams).filter((k) => k === 'chat' || k === 'ai');
/** Tyle czekamy na ofertę z pustym tłem, zanim powiemy, że sprawdzamy. */
const CZEKAJ_NA_OFERTE_MS = 1200;

/* Wejście z adresu: ?sciezka=serwer (zakup, powrót z płatności, link z maila),
   ?sciezka=wlasny (serwer na sprzęcie człowieka), ?sciezka=komputer. */
function fromUrl(): { s: Setup; step: StepId; /** Tylko ten jeden krok, potem z powrotem do Kamila. */ jeden?: boolean } {
  const q = new URLSearchParams(location.search);
  czytajDolaczenie(); // zaproszenie do zespołu zapamiętujemy od razu, zanim człowiek pójdzie pobrać aplikację
  // Telefon po zeskanowaniu kodu QR z aplikacji na komputerze (#para=…): od razu zlecenia dla Kamila w domu.
  if (!wOknie()) przyjmijParowanie();
  // Okno Kamila z innego komputera: od razu jego rozmowy. Konfigurację tego komputera zostawiamy na powrót.
  if (wOknie() && pilotAktywny()) return { s: { ...EMPTY, path: 'komputer', aiOk: true }, step: 'aplikacja' };
  if (pilotAktywny()) {
    const zSerwerem = paraSerwera();
    const wejscie = czytajWejscie(location.search, location.hash);
    // Płatność, „Twój serwer” i link z maila mają swój ekran także w przeglądarce, która już jest połączona.
    if (q.get('sciezka') === 'serwer' && (wejscie.kod || wejscie.moj || wejscie.powrot)) return { s: { ...EMPTY, path: 'serwer' }, step: 'serwer' };
    if (wlasnyZAdresu(location.search) && zSerwerem && !zSerwerem.gotowe) return { s: { ...EMPTY, path: 'serwer' }, step: 'wlasny' };
    // Świeżo połączona z serwerem: Kamil nie ma tam jeszcze konta AI, więc zaczynamy od niego.
    if (zSerwerem && !zSerwerem.gotowe) return { s: { ...EMPTY, path: 'serwer' }, step: 'ai' };
    // „Połącz konto AI” i „Połącz Slacka” z ustawień: na serwerze nie ma okna aplikacji, w którym dałoby się to zrobić.
    const polacz = zSerwerem && czytajPolaczenie(location.search);
    if (polacz) return { s: { ...EMPTY, path: 'serwer', aiOk: polacz === 'czat' }, step: polacz === 'ai' ? 'ai' : 'chat', jeden: true };
    otworzSerwerZLinku(q);
    przygotujTelefon(para()!); // ikona na ekranie początkowym, pełny ekran, otwieranie bez sieci
    return { s: { ...EMPTY, path: zSerwerem ? 'serwer' : 'komputer', aiOk: true }, step: 'aplikacja' };
  }
  if (wAplikacji()) {
    // Po skończonej konfiguracji aplikacja przy kolejnym starcie otwiera się od razu na zleceniach.
    const zapis = wczytajKonfiguracje();
    return zapis ? { s: { ...EMPTY, ...zapis, path: 'komputer' }, step: 'aplikacja' } : { s: { ...EMPTY, path: 'komputer' }, step: 'ai' };
  }
  const sciezka = q.get('sciezka');
  if (sciezka === 'serwer') return { s: { ...EMPTY, path: 'serwer' }, step: 'serwer' };
  if (wlasnyZAdresu(location.search)) return { s: EMPTY, step: 'wlasny' };
  // Kolega kliknął „Połącz swoje AI” w Slacku: zespół już wybrał, gdzie działa Kamil, więc od razu „Uruchom albo pobierz”.
  // Na stronie w internecie „Na tym komputerze” zawsze zaczyna od aplikacji: dalej idą tylko prawdziwe kroki.
  const lokalnyPodglad = ['localhost', '127.0.0.1'].includes(location.hostname);
  if (q.get('dolacz') && czytajDolaczenie() && !lokalnyPodglad) return { s: { ...EMPTY, path: 'komputer' }, step: 'pobierz' };
  if (sciezka === 'komputer') return { s: { ...EMPTY, path: 'komputer' }, step: lokalnyPodglad ? 'chat' : 'pobierz' };
  return { s: EMPTY, step: 'gdzie' };
}

/** Link `?sciezka=serwer` i `?sciezka=wlasny` w połączonej przeglądarce: ekrany serwera otwierają się nad aplikacją (SerwerPodReka.tsx), a „wstecz” ją odsłania. */
function otworzSerwerZLinku(q: URLSearchParams) {
  const co = q.get('sciezka');
  if (co !== 'serwer' && co !== 'wlasny') return;
  const poKonfiguracji = q.has('krok'); // adres po połączeniu AI, a nie prośba o plany
  q.delete('sciezka');
  q.delete('krok');
  history.replaceState(null, '', location.pathname + (q.size ? `?${q}` : '') + location.hash);
  if (!poKonfiguracji && (co === 'serwer' || WLASNY_SERWER)) history.pushState({ okSerwer: co === 'wlasny' ? 'wlasny' : true }, '');
}

/** „Przejmij przeglądarkę” z karty w Slacku, Teams albo mailu. Bilet jest jednorazowy, więc od razu znika z adresu. */
function biletZLinku(): string | null {
  const b = pilotAktywny() ? biletZHasza(location.hash) : null;
  if (b) history.replaceState(null, '', location.pathname + location.search);
  return b;
}

export default function Konfiguracja() {
  const [start] = useState(fromUrl);
  const [s, setS] = useState<Setup>(start.s);
  // „Na tym komputerze”: konto AI łączymy z Kamilem u użytkownika, nie z naszym serwerem.
  ustawGdzieKamil(s.path === 'komputer' ? 'komputer' : 'serwer');
  const [wTrakcie] = useState(() => wAplikacji() && start.step === 'ai' && localStorage.getItem(KLUCZ_PO_AI) !== null);
  const [step, setStep] = useState<StepId>(wTrakcie ? 'chat' : start.step);
  const oferta = useOferta();
  const [klient] = useState(klientSerwera);
  const [odWejscia, setOdWejscia] = useState(false);
  const [bilet, setBilet] = useState(biletZLinku);
  const [startApp] = useState<StartAplikacji | undefined>(undefined);

  const set: UstawSetup = (patch) => setS((old) => ({ ...old, ...(typeof patch === 'function' ? patch(old) : patch) }));
  const go = (id: StepId) => setStep(id);
  // Przycisk „Połącz z tym komputerem” z Teams. W trakcie startu pytanie jest krokiem „chat”, potem oknem.
  const [linkTeams, setLinkTeams] = useState<string | null>(() => (wAplikacji() ? czytajLink() : null));
  const nowaInstalacja = wAplikacji() && start.step === 'ai';
  /** Start zaczęty z Teams: od razu „Połączyć z Teams?”, potem konto AI. Bez maila i kodu. */
  const [zTeams, setZTeams] = useState(false);
  const list = stepsFor(s.path, zTeams);
  const i = list.indexOf(step);
  useEffect(() => {
    if (!linkTeams || !nowaInstalacja || s.aiOk) return; // z kontem AI pytanie jest zwykłym krokiem „chat”
    setZTeams(true);
    setStep((st) => (st === 'ai' ? 'chat' : st));
  }, [linkTeams, nowaInstalacja]);
  const konto = useKontoNaStart(nowaInstalacja, zTeams || linkTeams !== null, wTrakcie, step === 'chat' ? () => setStep('ai') : undefined);
  /** Najpierw AI, konto zaraz po nim: wtedy znamy już mail, a człowiek nie zaczyna od formularza. */
  const kontoNaStart = step === 'ai' && !konto.sprawdza ? null : konto.ekran;
  useEffect(() => {
    if (nowaInstalacja && !zTeams && step === 'chat') zapiszPoAi(true);
  }, [nowaInstalacja, zTeams, step]);
  // Ekran główny aplikacji: konfiguracja skończona, zapamiętujemy ją na kolejne uruchomienia.
  useEffect(() => {
    if (kontoNaStart || !wAplikacji() || step !== 'aplikacja') return;
    zapiszKonfiguracje(s);
    zapiszPoAi(false);
  }, [step, s, kontoNaStart === null]);
  // Konto AI na serwerze połączone: od teraz ta przeglądarka otwiera się od razu na Kamilu. Zapis jest tutaj, a nie w kroku
  // z kontem, bo gdy konto było połączone wcześniej, tamten krok znika, zanim zdąży cokolwiek zapisać.
  useEffect(() => {
    const p = s.path === 'serwer' && s.aiOk ? paraSerwera() : null;
    if (p && !p.gotowe) zapiszPareSerwera({ ...p, gotowe: true });
  }, [s.path, s.aiOk]);
  // Para z kodu QR albo linku z terminala wygląda jak para z komputerem. Dopiero sam Kamil mówi, że stoi na własnym serwerze.
  useEffect(() => {
    if (!WLASNY_SERWER || wOknie() || !pilotAktywny() || paraSerwera()) return;
    const sprawdz = (p: StanPilota) => {
      if (!p.umie?.includes('wlasny') || paraSerwera()) return;
      zapiszPareWlasnego(p.konta?.some((k) => k.zalogowany) === true);
      if (paraWlasnego()) location.reload(); // teksty i wejścia dla serwera wybiera start strony
    };
    sprawdz(pilot.stan);
    return pilot.subskrybuj(sprawdz);
  }, []);
  // Aplikacja bez zapisanej konfiguracji, a Kamil ma już konto AI (np. połączone ze strony w przeglądarce): od razu praca.
  // Kto przyszedł z zaproszeniem od zespołu i nie ma jeszcze Slacka, trafia na „Dołącz do … w Slacku”.
  const [zaproszen, setZaproszen] = useState(0);
  useEffect(() => {
    if (!wAplikacji()) return;
    let zywy = true;
    const wejscie = async () => {
      const nowe = await odbierzZaproszenie();
      if (wczytajKonfiguracje() && !nowe) return;
      const [konta, slack] = await Promise.all([apiAi.konta(), apiAi.slack().catch(() => null)]);
      if (!zywy) return;
      if (slack?.polaczony) zapomnijDolaczenie();
      if (nowe) setZaproszen((n) => n + 1);
      const k = konta.find((x) => x.zalogowany);
      if (!k) return;
      if (!slack?.polaczony && czytajDolaczenie()) {
        set({ ...aiZKonta(k.dostawca), aiOk: true, chat: null, chatOk: false });
        setStep('chat');
        return;
      }
      set({ ...aiZKonta(k.dostawca), aiOk: true, ...(slack?.polaczony ? { chat: 'slack' as const, chatOk: true, firma: slack.nazwa_zespolu ?? '' } : {}) });
      setStep((st) => (st === 'gdzie' || st === 'ai' || (st === 'chat' && (!wTrakcie || slack?.polaczony)) ? 'aplikacja' : st));
    };
    const sprawdz = () => void wejscie().catch(() => {});
    sprawdz();
    const stop = naZaproszenie(sprawdz);
    return () => {
      zywy = false;
      stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    if (!wAplikacji()) return;
    let zywy = true;
    const pokaz = () => void odbierzLink().then((z) => zywy && z && setLinkTeams(z));
    pokaz();
    const stop = [naLink(pokaz), naTeams((co) => co === 'pokaz' && pokaz())];
    return () => {
      zywy = false;
      stop.forEach((f) => f());
    };
  }, []);
  // W oknie aplikacji ostatni krok prowadzi od razu do pracy: człowiek już w niej jest, ekran „Gotowe” byłby zbędny.
  const next = () => (start.jeden ? otworzKamilaNaSerwerze() : setStep(list[i + 1] ?? (wAplikacji() ? 'aplikacja' : list[list.length - 1])));
  const back = () => setStep(list[Math.max(i - 1, 0)]);

  const choosePath = (path: Path) => {
    // W aplikacji nie zmieniamy ścieżki (Kamil dalej pracuje na tym komputerze), tylko pokazujemy ekrany serwera.
    if (path === 'serwer') {
      if (!wAplikacji()) set({ path });
      return go('serwer');
    }
    if (path === 'komputer' && wAplikacji()) {
      set({ path });
      return go('chat');
    }
    // Strona w internecie, „Na tym komputerze”: najpierw aplikacja OpenKamil musi działać (uruchom albo pobierz), potem
    // strona łączy się z nią i dalsze kroki idą na prawdziwym Kamilu.
    if (path === 'komputer' && !wAplikacji() && !['localhost', '127.0.0.1'].includes(location.hostname)) {
      set({ path });
      return go('pobierz');
    }
    set({ path });
    go('chat');
  };

  const sprzedajemy = oferta !== null && oferta.sprzedaz !== 'wylaczona';
  // Połączona przeglądarka przyszła tu z „Twój serwer” albo ze Stripe: wraca do Kamila, nie na początek konfiguracji.
  const zSerwera = () => {
    if (pilotAktywny()) return otworzKamilaNaSerwerze();
    setOdWejscia(false);
    go(wAplikacji() ? 'ai' : 'gdzie');
  };
  const serwerDlaNowego = step === 'serwer' && !klient && paraPlatnego() === null;
  const czekaNaOferte = serwerDlaNowego && oferta === null;
  const [dlugo, setDlugo] = useState(false);
  useEffect(() => {
    if (!czekaNaOferte) return setDlugo(false);
    const t = window.setTimeout(() => setDlugo(true), CZEKAJ_NA_OFERTE_MS);
    return () => window.clearTimeout(t);
  }, [czekaNaOferte]);
  // Stary link do serwera, a sprzedaż wyłączona: pierwszy ekran, a nie zapowiedź ani zapis na listę.
  const bezSprzedazy = serwerDlaNowego && oferta !== null && !sprzedajemy;
  useEffect(() => {
    if (!bezSprzedazy) return;
    if (!wAplikacji()) set({ path: null });
    zSerwera();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bezSprzedazy]);

  /** Ta sama droga na ekranach konta i kreatora: ile zostało i co będzie dalej. */
  const wDrodze = (krok: KrokDrogi, ekran: ReactNode) => (
    <DrogaStartu.Provider
      value={drogaStartu(krok, konto.stan !== 'brak', zTeams).map((k) => ({
        // „Później” to nie połączone konto, a konto założone wcześniej zostaje założone także po cofnięciu do AI.
        stan: k.krok === 'ai' && k.stan === 'juz' && !s.aiOk ? 'potem' : k.krok === 'konto' && k.stan === 'potem' && konto.stan === 'jest' ? 'juz' : k.stan,
        nazwa: k.krok === 'ai' && k.stan === 'juz' && s.aiOk && s.ai ? AI_NAME[s.ai] : k.krok === 'chat' && zTeams ? T.kreator.doChat.teams : T.kreator.droga[k.krok],
      }))}
    >
      {ekran}
    </DrogaStartu.Provider>
  );
  if (kontoNaStart) return wDrodze('konto', kontoNaStart);
  if (step === 'aplikacja')
    return (
      <>
        <Aplikacja s={s} set={set} start={startApp} />
        {linkTeams && (
          <NadAplikacja>
            <TeamsWOknie key={linkTeams} z={linkTeams} onClose={() => setLinkTeams(null)} />
          </NadAplikacja>
        )}
        {bilet && (
          <NadAplikacja>
            <ProsbaNaTelefonie bilet={bilet} onKoniec={() => setBilet(null)} onClose={() => setBilet(null)} />
          </NadAplikacja>
        )}
      </>
    );

  const naSerwerze = !wAplikacji() && s.path === 'serwer' && paraSerwera() !== null;
  /** Dwie karty zamiast zwykłego kroku „gdzie”: tylko gdy serwer da się kupić. */
  const wybor = step === 'gdzie' && !naSerwerze && sprzedajemy ? oferta : null;
  if (step === 'wlasny') return <WlasnySerwer onWroc={zSerwera} onPlatny={() => choosePath('serwer')} />;
  if (step === 'serwer' && (!serwerDlaNowego || sprzedajemy))
    return (
      <Serwer
        oferta={oferta}
        odWejscia={odWejscia}
        onWroc={zSerwera}
        onWlasny={() => go('wlasny')}
        onAi={() => {
          // Pilot rusza ze świeżym wczytaniem strony; zaraz po parowaniu i tak przez nie przechodzimy.
          set({ path: 'serwer' });
          go('ai');
        }}
        onOtworz={otworzKamilaNaSerwerze}
      />
    );
  if (step === 'serwer') return <Rama ekran={dlugo ? 'serwer/sprawdzam' : 'serwer/czekam'} tytul={dlugo ? T.serwer.wejscia.sprawdzam : ''} pusta={!dlugo} />;

  const screen = naSerwerze ? krokNaSerwerze(step, s, set, next, start.jeden) : null;
  const pytanieTeams: Screen | null =
    step === 'chat' && linkTeams
      ? {
          title: T.teamsLink.tytul,
          body: (
            <TeamsWKroku
              key={linkTeams}
              z={linkTeams}
              onOk={() => {
                setLinkTeams(null);
                if (zTeams || konto.stan === 'krok') konto.odloz(); // w Teams konto nie jest potrzebne
                set({ chat: 'teams', chatOk: true });
                next();
              }}
              onDalej={() => {
                zapomnijLink(); // zgoda już jest, komputer połączy się sam
                setLinkTeams(null);
                if (zTeams || konto.stan === 'krok') konto.odloz(); // w Teams konto nie jest potrzebne
                next();
              }}
              onWroc={() => {
                setLinkTeams(null);
                if (!zTeams) return;
                setZTeams(false); // zwykły start: wybór AI, potem konto
                setStep('ai');
              }}
            />
          ),
        }
      : null;
  const { title, intro, body } =
    pytanieTeams ??
    screen ??
    (wybor
      ? wyborZeSprzedaza(wybor, choosePath, () => {
          setOdWejscia(true);
          choosePath('serwer');
        })
      : renderStep(step, s, set, next, go, choosePath, sprzedajemy));
  const numery = liczone(s.path, zTeams);
  const numer = numery.indexOf(step);

  const rama = (
    <Rama
      ekran={wybor ? 'konto/wybor' : `${step}/${zaproszen}`}
      tytul={title}
      intro={intro}
      wstecz={start.jeden ? otworzKamilaNaSerwerze : numer >= 0 && i > 0 ? back : null}
      rog={nowaInstalacja && step === 'ai' ? <WyborJezyka onZmien={zmienJezyk} /> : undefined}
      licznik={numer >= 0 && !start.jeden && !wAplikacji() ? T.kreator.krok(numer + 1, numery.length) : null}
      komputer={wybor !== null || s.path === 'komputer'}
      auto={naSerwerze || wybor !== null || nowaInstalacja} // start ma jeden wygląd od konta do komunikatora
    >
      {body}
    </Rama>
  );
  return nowaInstalacja && (step === 'ai' || step === 'chat') ? wDrodze(step, rama) : rama;
}

/** Pełne wczytanie strony: aplikacja startuje jako okno Kamila na serwerze. */
const otworzKamilaNaSerwerze = () => location.assign(location.pathname + location.hash);

type Screen = { title: ReactNode; intro?: ReactNode; body: ReactNode };

/** Na stronie karta komputera od razu pobiera aplikację. Podgląd na localhost idzie dalej krokami kreatora. */
const pobieramOdRazu = () => naMacu() && !['localhost', '127.0.0.1'].includes(location.hostname);
const wyborZeSprzedaza = (oferta: Oferta, wybierz: (p: Path) => void, onMam: () => void): Screen => ({
  title: T.kontoKamila.gdzie.tytul,
  body: <WyborMiejsca oferta={oferta} onKomputer={() => (pobieramOdRazu() ? location.assign(location.pathname + POBIERZ_OD_RAZU) : wybierz('komputer'))} onSerwer={() => wybierz('serwer')} onMam={onMam} />,
});

/** Konto AI, Slack i „Gotowe” na Kamilu na serwerze. null = ten krok wygląda tak samo jak na komputerze. */
function krokNaSerwerze(step: StepId, s: Setup, set: UstawSetup, next: () => void, jeden?: boolean): Screen | null {
  const K = T.kreator;
  if (step === 'ai') return { title: T.serwer.ai.tytul, body: <KontoAiNaSerwerze s={s} set={set} onDone={next} /> };
  if (step === 'chat' && jeden) return { title: K.chat.tytul, body: <Komunikator s={s} set={set} onDone={next} jeden /> };
  if (step !== 'gotowe') return null;
  return {
    title: K.gotowe.tytul,
    intro: K.gotowe.pierwszeZadanie,
    body: <Gotowe s={s} onOpen={otworzKamilaNaSerwerze} />,
  };
}

function renderStep(
  step: Exclude<StepId, 'serwer' | 'wlasny'>, // te dwa mają własne ekrany
  s: Setup,
  set: UstawSetup,
  next: () => void,
  go: (id: StepId) => void,
  choosePath: (p: Path) => void,
  sprzedajemy: boolean,
): Screen {
  const K = T.kreator;
  switch (step) {
    case 'gdzie':
      return {
        title: K.gdzie.tytul,
        body: (
          <>
            <ul className="ok-routes" aria-label={K.gdzie.miejsce}>
              <li>
                <Route
                  icon={<Desktop size={23} />}
                  title={naTelefonie() ? K.gdzie.mojKomputer : K.gdzie.komputer}
                  detail={
                    wAplikacji()
                      ? K.gdzie.komputerWAplikacji
                      : naTelefonie()
                        ? K.gdzie.komputerZTelefonu(SYSTEMY_APLIKACJI)
                        : K.gdzie.komputerOpis(SYSTEMY_APLIKACJI)
                  }
                  onClick={() => choosePath('komputer')}
                />
              </li>
            </ul>
            <LinkWlasny onWlasny={() => go('wlasny')} />
          </>
        ),
      };

    case 'pobierz': {
      const zaproszenie = czytajDolaczenie();
      return {
        title: zaproszenie
          ? K.pobierz.zaprasza(zaproszenie.nazwa || K.pobierz.twojZespol)
          : naTelefonie()
            ? K.pobierz.tytulTelefon
            : K.pobierz.tytul,
        body: <Pobierz onBack={() => go('gdzie')} onZnaleziony={() => go('chat')} onSerwer={() => choosePath('serwer')} sprzedajemy={sprzedajemy} />,
      };
    }

    case 'chat':
      return {
        title: K.chat.tytul,
        body: <Komunikator s={s} set={set} onDone={next} />,
      };

    case 'ai':
      if (wAplikacji() && !s.aiOk)
        return {
          title: <TytulKont />,
          body: (
            <PierwszeKonto
              onOk={(k) => {
                set({ ...aiZKonta(k.dostawca), aiOk: true });
                next();
              }}
              onPozniej={next}
            />
          ),
        };
      return {
        title: K.ai.tytul,
        body: <KontoAi s={s} set={set} onDone={next} />,
      };

    case 'aplikacja':
    case 'gotowe': {
      return {
        title: s.imie ? K.gotowe.tytulImie(s.imie) : K.gotowe.tytul,
        intro: kamilNaKomputerze() ? undefined : K.gotowe.pierwszeZadanie,
        body: (
          <Gotowe s={s} onOpen={() => go('aplikacja')} />
        ),
      };
    }
  }
}

/* ---------- klocki ---------- */

function Pobierz({ onBack, onZnaleziony, onSerwer, sprzedajemy }: { onBack: () => void; onZnaleziony: () => void; onSerwer: () => void; sprzedajemy: boolean }) {
  const [wAplikacjiDalej, setWAplikacjiDalej] = useState(false);
  if (naTelefonie()) return <UruchomKamila onSerwer={onSerwer} />;
  // Strona tylko widzi, że Kamil działa. Konto AI i komunikatory łączy się w oknie aplikacji, nie na stronie.
  const znaleziony = kamilNaKomputerze()
    ? () => {
        if (wAplikacjiDalej) return;
        setWAplikacjiDalej(true);
        location.href = adresAplikacji();
      }
    : onZnaleziony;
  if (wAplikacjiDalej)
    return (
      <div className="ok-inst">
        <p>{T.kreator.pobierz.dokonczWAplikacji}</p>
        <div className="ok-inst-akcje">
          <a className="ok-small ok-pobierz ok-inst-uruchom" href={adresAplikacji()}>
            {T.kreator.pobierz.otworzAplikacje}
          </a>
        </div>
      </div>
    );
  return (
    <>
      <UruchomKamila onZnaleziony={znaleziony} />
      {sprzedajemy && (
        <p className="ok-inst-alt">
          <button type="button" className="ok-link" onClick={onBack}>
            {T.kreator.pobierz.wybierzSerwer}
          </button>
        </p>
      )}
    </>
  );
}

function Actions({ children }: { children: ReactNode }) {
  return <div className="ok-actions">{children}</div>;
}

function Save({ disabled, children = T.wspolne.dalej, onClick }: { disabled?: boolean; children?: ReactNode; onClick?: () => void }) {
  return (
    <button type="button" className="ok-save" disabled={disabled} onClick={onClick}>
      {children}
    </button>
  );
}

function Done({ children }: { children: ReactNode }) {
  return (
    <span className="ok-done">
      <Check size={14} weight="bold" aria-hidden="true" />
      {children}
    </span>
  );
}

/* ---------- 1. komunikator ---------- */

const CHATS: { id: Chat; name: string }[] = [
  { id: 'slack', name: 'Slack' },
  { id: 'teams', name: 'Microsoft Teams' },
];

/* Główna ścieżka produktu: Kamil pracuje w Slacku albo Teams. Aplikacja jest dodatkiem, więc tylko o niej wspominamy. */
function Komunikator({ s, set, onDone, jeden }: { s: Setup; set: UstawSetup; onDone: () => void; jeden?: boolean }) {
  const [tryb, setTryb] = useState<null | 'czekam' | 'teams'>(null);
  const [karta, setKarta] = useState<Window | null>(null);
  const [dolacz] = useState(() => czytajDolaczenie());
  // Połączenie kończy ten krok samo: człowiek nie potwierdza drugi raz czegoś, co właśnie zrobił w Slacku albo Teams.
  const ok = (st: StanSlacka) => {
    set({ chat: 'slack', chatOk: true, firma: st.nazwa_zespolu ?? '' });
    zapomnijDolaczenie();
    onDone();
  };
  const okTeams = () => {
    set({ chat: 'teams', chatOk: true });
    onDone();
  };
  // Komunikator podłączony już wcześniej (np. ponowne przejście konfiguracji): nie ma o co pytać, idziemy dalej.
  useEffect(() => {
    if (s.chatOk) return;
    let zyje = true;
    apiAi
      .slack()
      .then((st) => {
        if (zyje && st.polaczony && !st.czeka) ok(st);
      })
      .catch(() => {});
    apiAi
      .teams()
      .then((st) => {
        if (zyje && st.polaczony) okTeams();
      })
      .catch(() => {});
    return () => {
      zyje = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (tryb && !s.chatOk) {
    if (tryb === 'teams') return <TeamsPrzycisk karta={karta} onOk={okTeams} onBack={() => setTryb(null)} />;
    return <SlackPrzycisk karta={karta} dolacz={dolacz} onOk={ok} onBack={() => setTryb(null)} onBez={onDone} />;
  }
  const dodajSlacka = () => {
    // W przeglądarce pustą kartę otwieramy od razu w kliknięciu (inaczej zostanie zablokowana), adres dostaje po chwili.
    // W oknie aplikacji link i tak otwiera się w zwykłej przeglądarce.
    setKarta(wAplikacji() ? null : window.open('', '_blank'));
    setTryb('czekam');
  };
  const dodajTeams = () => {
    setKarta(wAplikacji() ? null : window.open('', '_blank'));
    setTryb('teams');
  };
  return <KomunikatorWybor s={s} onDone={onDone} onSlack={dodajSlacka} onTeams={dodajTeams} dolacz={dolacz} jeden={jeden} />;
}

/** „Dodaj do Slacka” jednym przyciskiem: Slack otwiera się w przeglądarce, człowiek klika „Zezwól”, Kamil sam się podłącza.
 *  Gdy ktoś anuluje, minie czas albo potrzebny jest administrator, okno mówi to i daje następny krok (app/dodajSlacka.ts). */
function SlackPrzycisk({
  karta,
  dolacz,
  onOk,
  onBack,
  onBez,
}: {
  karta: Window | null;
  dolacz: Dolaczenie | null;
  onOk: (st: StanSlacka) => void;
  onBack: () => void;
  /** Praca w samej aplikacji, Slack później. */
  onBez: () => void;
}) {
  const [proba, setProba] = useState({ nr: 0, karta });
  const [adres, setAdres] = useState<string | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [st, setSt] = useState<StanSlacka | null>(null);
  const [prosba, setProsba] = useState(false);
  const [wrocil, setWrocil] = useState(false);
  const S = T.kreator.slack;
  useEffect(() => {
    let stop: (() => void) | undefined;
    let zyje = true;
    apiAi
      .dodajSlack(dolacz ?? undefined)
      .then(({ adres: a }) => {
        if (!zyje) return;
        setAdres(a);
        if (proba.karta && !proba.karta.closed) proba.karta.location.href = a;
        else window.open(a, '_blank');
        // Pytamy dopiero teraz: wcześniej serwer opowiadałby o poprzedniej próbie. Pytamy też po „Anuluj”, bo człowiek
        // może wrócić w przeglądarce i jednak kliknąć „Zezwól”.
        stop = odpytuj({
          coMs: 2000,
          pobierz: apiAi.slack,
          wynik: (nowy) => {
            if (etapDodawania(nowy) !== 'podlaczony') return setSt(nowy);
            stop?.();
            zapomnijProsbe();
            onOk(nowy);
          },
        });
      })
      .catch((e: Error) => {
        proba.karta?.close();
        if (zyje) setBlad(trescBledu(e));
      });
    const koniecPilnowania = pilnujPowrotu(window, () => setWrocil(true));
    return () => {
      zyje = false;
      stop?.();
      koniecPilnowania();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [proba]);
  const jeszczeRaz = () => {
    setAdres(null);
    setBlad(null);
    setSt(null);
    setProsba(false);
    setWrocil(false);
    setProba({ nr: proba.nr + 1, karta: wAplikacji() ? null : window.open('', '_blank') });
  };
  const etap = st || prosba ? etapDodawania(st ?? { polaczony: false }, prosba) : 'czeka';
  const powod = etap === 'czeka' || etap === 'podlaczony' ? null : etap;
  return (
    <div className="ok-slack-kroki">
      {blad ? (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      ) : (
        <p role="status" className="ok-slack-czekam">
          {!powod && <Spinner />}
          <span>
            <b>{powod ? S.nieDodano[powod].tytul : S.otworzyl}</b>
            {powod && <small>{S.nieDodano[powod].opis}</small>}
          </span>
        </p>
      )}
      {adres && !powod && (
        <p>
          <a className="ok-small" href={adres} target="_blank" rel="noopener noreferrer">
            {S.nieWidzisz}
          </a>
        </p>
      )}
      <Actions>
        <button type="button" className="ok-later" onClick={powod ? onBez : onBack}>
          {powod ? S.bezSlacka : T.wspolne.wroc}
        </button>
        {(powod || blad) && <Save onClick={jeszczeRaz}>{S.jeszczeRaz}</Save>}
      </Actions>
      {/* Rzadkie drogi pod „Nie działa?”. Otwiera się samo, gdy ktoś wrócił ze Slacka, a Kamila dalej tam nie ma. */}
      {!powod && (
        <details key={String(wrocil)} open={wrocil} className="ok-nie-dziala">
          <summary>{S.nieDziala}</summary>
          <p>
            {S.zgodaAdmina}{' '}
            <button
              type="button"
              className="ok-link"
              onClick={() => {
                zapamietajProsbe();
                setProsba(true);
              }}
            >
              {S.prosbaWyslana}
            </button>
          </p>
          <p>{S.wlasnaOpis}</p>
        </details>
      )}
    </div>
  );
}

/** „Dodaj do Teams”: w aplikacji łączy przycisk od Kamila w Teams, na serwerze i w przeglądarce wiadomość „Połącz KOD”. */
function TeamsPrzycisk({ karta, onOk, onBack }: { karta: Window | null; onOk: (st: StanTeams) => void; onBack: () => void }) {
  const [adres, setAdres] = useState<string | null>(null);
  const [blad, setBlad] = useState<string | null>(null);
  const [kod, setKod] = useState(!wAplikacji());
  const K = T.kreator.teams;
  useEffect(() => {
    let zyje = true;
    apiAi
      .dodajTeams(kod)
      .then(({ adres: a }) => {
        if (!zyje) return;
        setAdres(a);
        if (karta && !karta.closed) karta.location.href = a;
        else window.open(a, '_blank');
      })
      .catch((e: Error) => {
        karta?.close();
        if (zyje) setBlad(trescBledu(e));
      });
    const stop = odpytuj({
      coMs: 2000,
      pobierz: apiAi.teams,
      wynik: (st) => {
        if (st.polaczony) {
          stop();
          onOk(st);
        } else if (!st.czeka) setBlad(st.laczenie === 'odmowa' ? T.teamsLink.zostaje : K.kodWygasl);
      },
    });
    return () => {
      zyje = false;
      stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kod]);
  return (
    <div className="ok-slack-kroki">
      {blad ? (
        <p role="alert" className="ok-err">
          {blad}
        </p>
      ) : (
        <p role="status" className="ok-slack-czekam">
          <Spinner />
          <span>
            {kod ? (
              <>
                <b>{K.otworzyla}</b>
                <small>{K.dodajTam}</small>
              </>
            ) : (
              <b>{K.wTeams}</b>
            )}
          </span>
        </p>
      )}
      {adres && kod && (
        <p>
          <a className="ok-small" href={adres} target="_blank" rel="noopener noreferrer">
            {K.nieWidzisz}
          </a>
        </p>
      )}
      {adres && !kod && !blad && (
        <p className="ok-teams-zapas">
          <button type="button" className="ok-link" onClick={() => setKod(true)}>
            {K.niePrzycisk}
          </button>
          <a className="ok-link" href={new URL('firma', adres).href} target="_blank" rel="noopener noreferrer">
            {K.nieDodaj}
          </a>
        </p>
      )}
      <Actions>
        <button type="button" className="ok-later" onClick={onBack}>
          {T.wspolne.wroc}
        </button>
      </Actions>
    </div>
  );
}

function KomunikatorWybor({ s, onDone, onSlack, onTeams, dolacz, jeden }: { s: Setup; onDone: () => void; jeden?: boolean; onSlack: () => void; onTeams: () => void; dolacz?: Dolaczenie | null }) {
  const done = s.chatOk ? CHATS.find((c) => c.id === s.chat) : undefined;
  const K = T.kreator.chat;
  return (
    <>
      {done ? (
        <div className="ok-list">
          <div className="ok-row is-selected">
            <span className="ok-tile">
              <BrandColor id={done.id} size={22} />
            </span>
            <span className="ok-row-id">
              <b>{done.name}</b>
              <small>{s.firma ? K.polaczonoZ(s.firma) : K.polaczono}</small>
            </span>
            <Done>{K.polaczonoKrotko}</Done>
          </div>
        </div>
      ) : (
        <ul className="ok-routes" aria-label={K.komunikator}>
          {CHATS.filter((c) => TEAMS_GOTOWY || c.id !== 'teams').map((c) => (
            <li key={c.id}>
              <Route
                icon={<BrandColor id={c.id} size={26} />}
                znak
                title={dolacz && c.id === 'slack' ? K.dolacz(dolacz.nazwa || K.zespolu) : K.dodajDo(T.kreator.doChat[c.id])}
                detail={c.id === 'slack' && prosbaWyslana() ? T.kreator.slack.poZgodzie : undefined}
                onClick={c.id === 'slack' ? onSlack : onTeams}
              />
            </li>
          ))}
        </ul>
      )}
      <Actions>
        {done ? (
          <Save onClick={onDone} />
        ) : (
          <button type="button" className="ok-later" onClick={onDone}>
            {jeden ? T.serwer.polacz.wroc : K.bezKomunikatora}
          </button>
        )}
      </Actions>
    </>
  );
}

/* ---------- 2. konto AI ---------- */

/** Model na komputerze nie jest żadnym z kont do wyboru w kreatorze, więc nie zmienia zaznaczenia. */
const aiZKonta = (d: ApiAi) => (d === 'lokalny' ? {} : { ai: d });

const STAN_SERWERA = '?sciezka=serwer&widok=moj';
/** Po tylu minutach bez odpowiedzi mówimy, co można zrobić, zamiast kazać czekać dalej. */
const DLUGO_BEZ_ODPOWIEDZI_MS = 3 * 60_000;

/** Kamil na serwerze: listę dostawców daje on sam, więc najpierw czekamy na odpowiedź, zamiast pokazać coś, czego tam nie ma. */
function KontoAiNaSerwerze({ s, set, onDone }: { s: Setup; set: UstawSetup; onDone: () => void }) {
  const [dostawcy, setDostawcy] = useState<DostawcaZLogowaniem[] | null>(null);
  const [cisza, setCisza] = useState(false);
  const [dlugo, setDlugo] = useState(false);
  const [wlasny] = useState(() => paraWlasnego() !== null);
  // Póki Kamil milczy, pytamy też centralę: po końcu umowy nie ma na co czekać, a serwer cichy od dawna nie „jeszcze” milczy.
  useEffect(() => {
    if (dostawcy) return;
    let zywy = true;
    const id = paraSerwera()?.id;
    const wynik = (l: Awaited<ReturnType<typeof moje>>) => {
      const s = zywy && l.find((x) => x.id === id);
      if (!s) return;
      if (!mozeOdpowiedziec(s)) location.replace(STAN_SERWERA);
      else if (nieOdpowiada(s, teraz())) setDlugo(true);
    };
    // O serwerze człowieka centrala nic nie wie, więc zostaje sam zegar.
    if (!wlasny) void moje().then(wynik, () => undefined);
    const stop = wlasny ? () => undefined : odpytuj({ coMs: 15_000, pobierz: moje, wynik });
    const t = window.setTimeout(() => setDlugo(true), DLUGO_BEZ_ODPOWIEDZI_MS);
    return () => {
      zywy = false;
      stop();
      window.clearTimeout(t);
    };
  }, [dostawcy, wlasny]);
  useEffect(() => {
    let stop: (() => void) | undefined;
    let zywy = true;
    const przyjmij = (d: DostawcaZLogowaniem[]) => {
      if (!zywy || !d.length) return;
      stop?.();
      // Jeden dostawca = nie ma czego wybierać, od razu widać przycisk logowania.
      set((o) => (o.ai && d.includes(o.ai as DostawcaZLogowaniem) ? {} : d.length === 1 ? { ai: d[0], aiOk: false } : {}));
      setDostawcy(d);
      setCisza(false);
    };
    const pytaj = () => apiAi.lista().then((k) => dostawcyDoWyboru(k));
    void pytaj().then(przyjmij, () => zywy && setCisza(true));
    stop = odpytuj({ coMs: 4000, pobierz: pytaj, wynik: przyjmij, blad: () => setCisza(true) });
    return () => {
      zywy = false;
      stop?.();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!dostawcy)
    return (
      <>
        <p role="status" className="ok-sr-czekam">
          <Spinner /> {dlugo ? (wlasny ? T.wlasnySerwer.nieOdpowiada.opis : T.serwer.ai.dlugo) : cisza ? T.serwer.ai.cisza : T.serwer.ai.czekam}
        </p>
        {wlasny && dlugo && (
          <>
            <Polecenie tekst={T.wlasnySerwer.naSerwerze.status} />
            <Actions>
              <a className="ok-later" href="?sciezka=wlasny">
                {T.wlasnySerwer.nieOdpowiada.wiecej}
              </a>
            </Actions>
          </>
        )}
        {!wlasny && dlugo && (
          <Actions>
            <a className="ok-later" href={`${STAN_SERWERA}&milczy`}>
              {T.serwer.ai.zobaczStan}
            </a>
            <a className="ok-save ok-pobierz" href={adresNapisz()}>
              {T.serwer.napisz}
            </a>
          </Actions>
        )}
      </>
    );
  return <KontoAi s={s} set={set} onDone={onDone} dostawcy={dostawcy} />;
}

function KontoAi({ s, set, onDone, dostawcy }: { s: Setup; set: UstawSetup; onDone: () => void; dostawcy?: DostawcaZLogowaniem[] }) {
  // Dostawcy z serwera Kamila (wyłączonych w tym wydaniu nie ma na liście).
  const zListy = useDostawcyAi(!dostawcy);
  const AIS = poKolei(dostawcy ?? zListy);
  const wybrany = AIS.find((id) => id === s.ai) ?? null;
  // Jeśli człowiek jest już zalogowany u któregoś dostawcy, ten dostawca jest od razu wybrany i połączony.
  // Pierwszeństwo ma aktualnie wybrany, potem kolejność z listy.
  useEffect(() => {
    if (s.aiOk) return;
    let zywy = true;
    const kolejnosc = [s.ai, ...AIS.filter((id) => id !== s.ai)].filter((id) => AIS.some((a) => a === id)) as DostawcaZLogowaniem[];
    void Promise.all(kolejnosc.map((id) => apiAi.status(id).then((k) => (k.zalogowany ? id : null)).catch(() => null))).then((wyniki) => {
      const id = wyniki.find((w) => w !== null);
      // Tylko jeśli człowiek w międzyczasie nie wybrał sam innego dostawcy ani się nie połączył.
      if (zywy && id) set((o) => (o.ai === s.ai && !o.aiOk ? { ai: id, aiOk: true } : {}));
    });
    return () => {
      zywy = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <>
      {AIS.length > 1 && (
        <KafleAi>
          {AIS.map((id) => (
            <KafelekAi key={id} ai={id} wybrany={id === wybrany} onClick={() => id !== wybrany && set({ ai: id, aiOk: false })} />
          ))}
        </KafleAi>
      )}
      {!s.aiOk && <PotrzebneKonto />}
      {wybrany && (
        <div className="ok-ai-panel" key={wybrany}>
          {s.aiOk && <Done>{T.kreator.chat.polaczonoKrotko}</Done>}
          {s.aiOk ? <Wylogowanie ai={wybrany} onDone={() => set({ aiOk: false })} /> : <Logowanie ai={wybrany} onOk={() => (set({ aiOk: true }), dostawcy && onDone())} />}
        </div>
      )}
      {dostawcy && (
        <ModelWSieci
          onOk={() => (set({ ai: null, aiOk: true }), onDone())}
          onOdlaczono={(zostalo) => !s.ai && !zostalo && set({ aiOk: false })}
        />
      )}
      {/* Na serwerze logowanie samo prowadzi dalej, więc „Dalej” widać dopiero po powrocie do tego kroku. */}
      {(!dostawcy || s.aiOk) && (
        <Actions>
          <Save disabled={!s.aiOk} onClick={onDone} />
        </Actions>
      )}
    </>
  );
}

/* ---------- gotowe ---------- */

/* Prawdziwe adresy komunikatorów: otwierają się w nowej karcie. */
const CHAT_URL: Record<Chat, string> = { slack: 'https://app.slack.com/client', teams: 'https://teams.microsoft.com' };

function Gotowe({ s, onOpen }: { s: Setup; onOpen: () => void }) {
  const chat = s.chatOk ? s.chat : null;
  // Strona połączona z Kamilem na komputerze nie przekaże zadania do okna aplikacji, więc tylko ją otwiera.
  const zadania = kamilNaKomputerze() ? [] : pierwszeZadania(Object.values(s.tools).includes('ok'));
  return (
    <>
      {zadania.length > 0 && (
        <ul className="ok-pierwsze" aria-label={T.zadaniaStart.naglowek}>
          {zadania.map((z) => (
            <li key={z.id}>
              <button
                type="button"
                onClick={() => {
                  zapiszPierwsze(z.id);
                  onOpen();
                }}
              >
                <span aria-hidden="true">{IKONA_STARTU[z.id]}</span>
                <b>{z.nazwa}</b>
                <small>{z.wynik}</small>
                <ArrowRight size={18} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}
      <ul className={`ok-routes${zadania.length ? ' is-male' : ''}`}>
        {chat && (
          <li>
            <Route
              icon={<BrandColor id={chat} size={26} />}
              znak
              title={T.kreator.gotowe.otworzChat(T.kreator.doChat[chat])}
              onClick={() =>
                prawdziwyKamil() && chat === 'slack'
                  ? void apiAi
                      .slack()
                      .then((st) => window.open(st.link_rozmowy ?? CHAT_URL[chat], '_blank', 'noopener'))
                      .catch(() => window.open(CHAT_URL[chat], '_blank', 'noopener'))
                  : window.open(CHAT_URL[chat], '_blank', 'noopener')
              }
              main={!zadania.length}
            />
          </li>
        )}
        <li>
          <Route
            icon={<Tile size={46} />}
            title={T.kreator.gotowe.otworzAplikacje}
            // Strona połączona z Kamilem na komputerze: zlecenia dajesz w prawdziwej aplikacji, nie w makiecie na stronie.
            onClick={kamilNaKomputerze() ? () => (location.href = adresAplikacji()) : onOpen}
            main={!chat && !zadania.length}
          />
        </li>
      </ul>
    </>
  );
}
