/*
 * Ustawienia jak w ChatGPT: panel obok kolumny ikon zamienia się w spis ustawień z wyszukiwarką,
 * a główna część pokazuje jedną stronę (tytuł, opis, grupy wierszy). Lista zleceń wtedy znika.
 * Strony są pod pracę w biurze: konta AI, Slack i Teams, aplikacje, automatyzacje, uprawnienia, zespół, dane.
 * Dane są przykładowe (dane.ts); kontrolki naprawdę zmieniają stan podglądu.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import type { Setup, UstawSetup } from '../onboarding/data';
import { AI_NAME, TEAMS_GOTOWY } from '../onboarding/data';
import { BrandColor, type BrandId } from '../ui/Brand';
import { tloZamyka, useOkno } from '../onboarding/parts';
import { apiAi, noweKonto, wAplikacji, type ApiAi, type DostawcaZLogowaniem, type OknoLimitu, type OsobaZespolu, type SkrzynkaPoczty, type StanZespolu } from '../onboarding/apiAi';
import { adresPolaczenia } from '../onboarding/serwery';
import { paraSerwera, paraWlasnego } from '../onboarding/serweryApi';
import { WLASNY_SERWER } from '../onboarding/wlasnyWlaczony';
import { pilotAktywny } from '../onboarding/telefon';
import { DoWyprobowania } from './DoWyprobowania';
import { idKonta, naKontoAplikacji, opisLimitu } from './kontaAi';
import { DostepWUstawieniach } from './DostepWUstawieniach';
import { DrugiKomputer } from './DrugiKomputer';
import { drugiKomputerJest, useDrugiKomputerJest } from './drugiKomputerJest';
import { mostZgod } from '../onboarding/zgodyMaca';
import { ModeleLokalne } from '../onboarding/ModeleLokalne';
import { Logowanie } from '../onboarding/PolaczKonto';
import { useDostawcyAi } from '../onboarding/dostawcyAi';
import { useLaczenie } from '../konto/laczenie';
import StronaKonta from '../konto/StronaKonta';
import { CalaDoba } from './CalaDoba';
import { slowaWejscia, useOtworzSerwer, WejscieSerwera } from './SerwerPodReka';
import { wyczyscProfilPrzegladarki } from './profilPrzegladarki';
import {
  Archiwum,
  Baza,
  CaretRight,
  Check,
  Desktop,
  Dom,
  DownloadSimple,
  Dzwonek,
  EnvelopeSimple,
  Gauge,
  GearSix,
  HardDrives,
  Iskry,
  Klawiatura,
  Klocki,
  Laptop,
  Lock,
  MagnifyingGlass,
  Osoba,
  Globus,
  Paleta,
  Piorun,
  Plus,
  Tarcza,
  Telefon,
  Trash,
  UserPlus,
  UsersThree,
  Wyloguj,
  X,
  Klucz,
  Udostepnij,
} from '../ui/ikony';
import { HaslaKamila } from './OknaKamila';
import { UdostepnioneZespolowi } from './Udostepnione';
import { ZaprosZespol, zdanieOWyniku } from './ZaprosZespol';
import { PodlaczoneAplikacje } from './PodlaczoneAplikacje';
import { KalendarzNaSerwerze } from './KalendarzNaSerwerze';
import { StanPolaczenia, useStanySkrzynek } from './StanPolaczenia';
import { najgorszy, opisSkrzynki, uslugaSkrzynki } from './opisStanu';
import { NaCoKamilMaZgode } from './Zgody';
import { PoleGlosem } from './PoleGlosem';
import { PocztaKamila } from './Poczta';
import { EmailKamila } from './Email';
import { bladPobierania, pobierzPamiec, pobranoPamiec } from './WiedzaKamila';
import { KATALOG, PAMIEC, ZESPOL, type Dostep } from './dane';
import { MenuElementu } from './MenuElementu';
import { MenuKomunikatora } from './MenuKomunikatora';
import { menuPolaczenia } from './menuElementow';
import { zIkonami } from './ikonyMenu';
import { Przelacznik, Segmenty, UstGrupa, UstStrona, UstWiersz, Wybor } from './czesci';
import { KOM, type KomId, type StanKom } from './Komunikatory';
import { skrot } from '../ui/klawiatura';
import { trescBledu } from '../onboarding/bledyApi';
import { useGdyKomputerWroci, useTuUstawiasz } from '../onboarding/powrotKomputera';
import { BladWczytania } from './BladWczytania';
import { ZdanieZEkranem } from './OtworzEkran';
import { pasujeDo } from '../ui/szukanie';
import { JEZYKI, jezyk, NAZWY_JEZYKOW, T, zmienJezyk } from '../i18n';
import { ROZMOWY_USUNIETE } from './historiaRozmow';
import { KLUCZ_NIEWYSLANYCH } from './niewyslane';
import { KLUCZ_KOLEJKI } from './wezZPowrotem';

const t = T.ustawienia;
/** Komunikator zespołu z przyimkiem, np. „w Slacku”. */
const wCzacie = (s: Setup) => KOM[s.chat === 'teams' ? 'teams' : 'slack'].w;

/* ---------- stan ustawień ---------- */

export type Motyw = 'jasny' | 'ciemny' | 'system';
export type Akcent = 'kobalt' | 'fiolet' | 'zielen' | 'grafit';
export type Kanal = 'slack' | 'email' | 'aplikacja' | 'wyl';
export type Zgoda = 'sam' | 'pytaj' | 'nigdy';
export type ZgodaApp = 'pytaj' | 'rutyny' | 'sam';

export interface Prefs {
  motyw: Motyw;
  akcent: Akcent;
  tekst: 'mniejszy' | 'standard' | 'wiekszy';
  gestosc: 'wygodna' | 'zwarta';
  enter: boolean;
  podpowiedzi: boolean;
  dzwiek: boolean;
  powiadamiaj: boolean;
  start: 'nowe' | 'ostatnie';
  styl: 'zwiezly' | 'standard' | 'szczegolowy';
  zwracanie: string;
  instrukcje: string;
  pamiec: boolean;
  pamiecZespolu: boolean;
  powiadomienia: Record<string, Kanal>;
  poLimicie: 'czekaj' | 'nastepne' | 'pytaj';
  kontoRutyn: string;
  raportRutyny: boolean;
  pauzaPoBledach: boolean;
  pytajPrzyZmianie: boolean;
  strefa: string;
  uprawnienia: Record<string, Zgoda>;
  zgodyApp: Record<string, ZgodaApp>;
  dwuetapowe: boolean;
}

export const PREFS_START: Prefs = {
  motyw: 'jasny',
  akcent: 'kobalt',
  tekst: 'standard',
  gestosc: 'wygodna',
  enter: true,
  podpowiedzi: true,
  dzwiek: false,
  powiadamiaj: true,
  start: 'nowe',
  styl: 'standard',
  zwracanie: '',
  instrukcje: '',
  pamiec: true,
  pamiecZespolu: true,
  powiadomienia: { gotowe: 'slack', czeka: 'slack', blad: 'slack', udostepnione: 'aplikacja', raport: 'email' },
  poLimicie: 'nastepne',
  kontoRutyn: '',
  raportRutyny: true,
  pauzaPoBledach: true,
  pytajPrzyZmianie: true,
  strefa: 'Europe/Warsaw',
  uprawnienia: { czytanie: 'sam', szkice: 'sam', zespol: 'pytaj', zewnatrz: 'pytaj', zmiany: 'pytaj', usuwanie: 'pytaj', platnosci: 'pytaj' },
  zgodyApp: {},
  dwuetapowe: false,
};

export type Dostawca = 'claude' | 'chatgpt' | 'gemini' | 'lokalny' | 'copilot' | 'grok';

export interface KontoAI {
  id: string;
  dostawca: Dostawca;
  nazwa: string;
  login: string;
  plan: string;
  /** Identyfikator konta na serwerze Kamila. Brak = konto przykładowe z podglądu. */
  kontoId?: string;
  /** Ile limitu zużyte, w procentach (wyższe z okien: tydzień albo 5 godzin); -1 = brak danych. */
  limit: number;
  /** Okna limitu z odczytu u dostawcy (brak = przykład albo brak danych). */
  okna?: OknoLimitu[];
}

export const DOSTAWCA: Record<Dostawca, { nazwa: string; opis: string }> = {
  claude: { nazwa: 'Claude', opis: T.ustawienia.dostawca.claude },
  chatgpt: { nazwa: 'ChatGPT', opis: T.ustawienia.dostawca.chatgpt },
  gemini: { nazwa: 'Gemini', opis: T.ustawienia.dostawca.gemini },
  copilot: { nazwa: 'GitHub Copilot', opis: T.ustawienia.dostawca.copilot },
  grok: { nazwa: 'Grok', opis: T.ustawienia.dostawca.grok },
  lokalny: { nazwa: T.konta.lokalny.nazwa, opis: T.konta.lokalny.opis },
};

export function IkonaKonta({ d, size = 20 }: { d: Dostawca; size?: number }) {
  if (d === 'lokalny') return <Laptop size={size} />;
  return <BrandColor id={d as BrandId} size={size} />;
}

export type StronaUst =
  | 'konto'
  | 'kontaai'
  | 'uzycie'
  | 'bezpieczenstwo'
  | 'ogolne'
  | 'wyglad'
  | 'powiadomienia'
  | 'personalizacja'
  | 'komunikatory'
  | 'aplikacje'
  | 'automatyzacje'
  | 'uprawnienia'
  | 'dostep'
  | 'urzadzenia'
  | 'hasla'
  | 'wiedza'
  | 'zespol'
  | 'udostepnione'
  | 'dane'
  | 'zgody'
  | 'poczta'
  | 'email'
  | 'pamiec'
  | 'ustalenia'
  | 'listy'
  | 'instrukcje'
  | 'firma';

type Poz = { id: StronaUst; nazwa: string; ikona: ReactNode; slowa: string };

/**
 * Spis ustawień. Pamięć, ustalenia, instrukcje, firma i źródła wiedzy mają własną sekcję „Wiedza” w kolumnie ikon
 * (app/Wiedza.tsx); stare odnośniki do nich (`idz('pamiec')` itd.) prowadzą tam. Poczta jest stroną w „Aplikacjach i poczcie”.
 */
export const UST_NAV: { grupa: string; pozycje: Poz[] }[] = [
  {
    grupa: T.ustawienia.nav.grupy.konto,
    pozycje: [
      { id: 'konto', ...T.ustawienia.nav.pozycje.konto, ikona: <Osoba size={18} /> },
      { id: 'kontaai', ...T.ustawienia.nav.pozycje.kontaai, ikona: <Iskry size={18} /> },
      { id: 'uzycie', ...T.ustawienia.nav.pozycje.uzycie, ikona: <Gauge size={18} /> },
      { id: 'bezpieczenstwo', ...T.ustawienia.nav.pozycje.bezpieczenstwo, ikona: <Tarcza size={18} /> },
      { id: 'dane', ...T.ustawienia.nav.pozycje.dane, ...(WLASNY_SERWER && { slowa: `${T.ustawienia.nav.pozycje.dane.slowa} ${T.wlasnySerwer.wejscia.slowa}` }), ikona: <Baza size={18} /> },
    ],
  },
  {
    grupa: T.ustawienia.nav.grupy.preferencje,
    pozycje: [
      { id: 'ogolne', ...T.ustawienia.nav.pozycje.ogolne, ikona: <GearSix size={18} /> },
      { id: 'wyglad', ...T.ustawienia.nav.pozycje.wyglad, ikona: <Paleta size={18} /> },
      { id: 'powiadomienia', ...T.ustawienia.nav.pozycje.powiadomienia, ikona: <Dzwonek size={18} /> },
    ],
  },
  {
    grupa: T.ustawienia.nav.grupy.praca,
    pozycje: [
      { id: 'komunikatory', ...T.ustawienia.nav.pozycje.komunikatory, ikona: <BrandColor id="slack" size={16} /> },
      { id: 'email', ...T.ustawienia.nav.pozycje.email, ikona: <EnvelopeSimple size={16} /> },
      { id: 'aplikacje', ...T.ustawienia.nav.pozycje.aplikacje, ikona: <Klocki size={18} /> },
      { id: 'hasla', ...T.ustawienia.nav.pozycje.hasla, ikona: <Klucz size={18} /> },
      { id: 'zgody', ...T.ustawienia.nav.pozycje.zgody, ikona: <Tarcza size={18} /> },
      ...(mostZgod() ? [{ id: 'dostep' as const, ...T.ustawienia.nav.pozycje.dostep, ikona: <Laptop size={18} /> }] : []),
      { id: 'urzadzenia', ...T.ustawienia.nav.pozycje.urzadzenia, ikona: <Desktop size={18} /> },
      { id: 'automatyzacje', ...T.ustawienia.nav.pozycje.automatyzacje, ikona: <Piorun size={18} /> },
      { id: 'uprawnienia', ...T.ustawienia.nav.pozycje.uprawnienia, ikona: <Lock size={18} /> },
    ],
  },
  {
    grupa: T.ustawienia.nav.grupy.wspolpraca,
    pozycje: [
      { id: 'zespol', ...T.ustawienia.nav.pozycje.zespol, ikona: <UsersThree size={18} /> },
      { id: 'udostepnione', ...T.ustawienia.nav.pozycje.udostepnione, ikona: <Udostepnij size={18} /> },
    ],
  },
];

/** Strony bez własnej pozycji w spisie: w spisie świeci się pozycja, w której są. */
const RODZIC: Partial<Record<StronaUst, StronaUst>> = { poczta: 'aplikacje' };

/** Prawdziwy Kamil (aplikacja na komputerze albo sparowany z nią telefon): zero danych przykładowych i makiet. */
export const naZywo = () => wAplikacji() || pilotAktywny();

/**
 * Strony, które są jeszcze tylko makietą (ustawienia, których Kamil nie czyta). Przy prawdziwym Kamilu ich nie ma w spisie,
 * a link do nich (np. „Zasady automatyzacji” w Zaplanowanych) otwiera prawdziwą stronę o tym samym.
 */
const MAKIETY: Partial<Record<StronaUst, StronaUst>> = {
  bezpieczenstwo: 'konto',
  powiadomienia: 'ogolne',
  automatyzacje: 'zgody',
  uprawnienia: 'zgody',
};

/** Strona, którą naprawdę pokazujemy (przy prawdziwym Kamilu makieta prowadzi do swojego prawdziwego odpowiednika). */
export const stronaUst = (s: StronaUst): StronaUst => (naZywo() ? (MAKIETY[s] ?? s) : s);

/** Spis ustawień bez makiet przy prawdziwym Kamilu (panel i wyszukiwarka). */
export const spisUst = () => {
  // „Urządzenia” dopiero, gdy ten Kamil ma włączony drugi komputer (drugiKomputerJest.ts).
  const jest = (p: Poz) => (p.id === 'urzadzenia' ? naZywo() && drugiKomputerJest() : !naZywo() || !MAKIETY[p.id]);
  return UST_NAV.map((g) => ({ ...g, pozycje: g.pozycje.filter(jest) })).filter((g) => g.pozycje.length);
};

/* ---------- spis w panelu ---------- */

export function UstawieniaNav({ strona: chciana, onStrona, s }: { strona: StronaUst; onStrona: (s: StronaUst) => void; s: Setup }) {
  const [q, setQ] = useState('');
  const strona = RODZIC[stronaUst(chciana)] ?? stronaUst(chciana);
  useDrugiKomputerJest(naZywo());
  const spis = spisUst();
  const szukam = q.trim();
  const pasuje = (p: Poz) => pasujeDo(`${p.nazwa} ${p.slowa}`, q);
  const serwer = !szukam || pasujeDo(slowaWejscia(), q);
  return (
    <>
      <label className="ka-find is-nav">
        <MagnifyingGlass size={16} />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t.nav.szukaj} aria-label={t.nav.szukaj} />
        {q && (
          <button type="button" className="ka-ib is-sm" onClick={() => setQ('')} aria-label={t.nav.wyczysc}>
            <X size={14} />
          </button>
        )}
      </label>
      <div className="ka-side-scroll">
        {!szukam && (
          <button type="button" className={`kp-profile${strona === 'konto' ? ' is-on' : ''}`} onClick={() => onStrona('konto')}>
            <span className="ka-me is-lg">{(s.imie || t.nav.ty).slice(0, 1)}</span>
            <span>
              <b>{s.imie || t.nav.ty}</b>
              <small>{s.firma || t.nav.twojaFirma}</small>
            </span>
          </button>
        )}
        {/* Kamil na serwerze ma osobne ekrany, bo „Twój serwer” działa także wtedy, gdy Kamil milczy. */}
        {serwer && (
          <section className="ka-sec">
            <WejscieSerwera />
          </section>
        )}
        {spis.map((g) => {
          const poz = g.pozycje.filter(pasuje);
          if (!poz.length) return null;
          return (
            <section key={g.grupa} className="ka-sec">
              <h2>{g.grupa}</h2>
              <ul>
                {poz.map((p) => (
                  <li key={p.id}>
                    <button type="button" className={`ka-chat${strona === p.id ? ' is-on' : ''}`} aria-current={strona === p.id ? 'page' : undefined} onClick={() => onStrona(p.id)}>
                      <span className="ka-chat-st">{p.ikona}</span>
                      <span>{p.nazwa}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
        {!serwer && spis.every((g) => !g.pozycje.some(pasuje)) && <p className="ka-side-empty ka-sec">{t.nav.brak}</p>}
      </div>
    </>
  );
}

/* ---------- strony ---------- */

export interface UstCtx {
  s: Setup;
  set: UstawSetup;
  prefs: Prefs;
  ustaw: (p: Partial<Prefs>) => void;
  konta: KontoAI[];
  setKonta: (f: (k: KontoAI[]) => KontoAI[]) => void;
  /** Wczytuje konta z serwera Kamila (bez serwera nic nie zmienia). */
  odswiezKonta: () => Promise<void>;
  /** Konto właśnie się połączyło: rozmowy, które na nie czekały, ruszają same. */
  kontoPolaczone: (id: string) => void;
  aktywneKonto: string;
  setAktywneKonto: (id: string) => void;
  aplikacje: Record<string, string[]>;
  setAplikacje: (f: (a: Record<string, string[]>) => Record<string, string[]>) => void;
  wygaslo?: { trwa: boolean; onNapraw: () => void };
  kom: Record<KomId, StanKom>;
  onKomunikator: (id: KomId) => void;
  ustawKom: (id: KomId, p: Partial<StanKom>) => void;
  domyslnie: Dostep;
  setDomyslnie: (d: Dostep) => void;
  noweFakty: string[];
  liczbaZlecen: number;
  /** Okno logowania dla konta, które straciło sesję. */
  zalogujPonownie: (k: KontoAI) => void;
  /** Zarchiwizowane zlecenia: lista z przywracaniem. */
  archiwum: { id: string; tytul: string }[];
  przywroc: (id: string) => void;
  otworzZlecenie: (id: string) => void;
  /** Nowe zlecenie z gotowym zdaniem w polu: człowiek je czyta, poprawia i sam wysyła. */
  poprosKamila: (zdanie: string) => void;
  /** Nowe zlecenie z gotowym tekstem albo z wybraną umiejętnością; wysyła je dopiero człowiek. */
  zacznij: (z: { tekst?: string; umiejetnosc?: string }) => void;
  /** „Pokaż Kamilowi”; brak tam, gdzie nie da się pokazać przeglądarki Kamila. */
  pokazKamilowi?: () => void;
  toast: (t: string, cofnij?: () => void) => void;
  idz: (s: StronaUst) => void;
}

export function UstawieniaStrona({ strona, c }: { strona: StronaUst; c: UstCtx }) {
  switch (stronaUst(strona)) {
    case 'konto':
      return <Konto c={c} />;
    case 'kontaai':
      return <KontaAI c={c} />;
    case 'bezpieczenstwo':
      return <Bezpieczenstwo c={c} />;
    case 'ogolne':
      return <Ogolne c={c} />;
    case 'wyglad':
      return <Wyglad c={c} />;
    case 'powiadomienia':
      return <Powiadomienia c={c} />;
    case 'komunikatory':
      return <Komunikatory c={c} />;
    case 'aplikacje':
      return <Aplikacje c={c} />;
    case 'automatyzacje':
      return <Automatyzacje c={c} />;
    case 'uprawnienia':
      return <Uprawnienia c={c} />;
    case 'dostep':
      return <DostepWUstawieniach />;
    case 'urzadzenia':
      return <DrugiKomputer toast={(tekst) => c.toast(tekst)} />;
    case 'hasla':
      return <HaslaKamila toast={c.toast} />;
    case 'zespol':
      return <Zespol c={c} />;
    case 'udostepnione':
      return (
        <UstStrona tytul={t.strony.udostepnione.tytul} opis={t.strony.udostepnione.opis}>
          <UdostepnioneZespolowi toast={(tekst) => c.toast(tekst)} />
        </UstStrona>
      );
    case 'dane':
      return <Dane c={c} />;
    case 'poczta':
      return (
        <UstStrona tytul={t.strony.poczta.tytul} opis={t.strony.poczta.opis}>
          <PocztaKamila toast={(tekst) => c.toast(tekst)} />
        </UstStrona>
      );
    case 'email':
      return (
        <UstStrona tytul={t.strony.email.tytul} opis={t.strony.email.opis}>
          <EmailKamila toast={(tekst) => c.toast(tekst)} />
        </UstStrona>
      );
    case 'zgody':
      return (
        <UstStrona tytul={t.strony.zgody.tytul} opis={t.strony.zgody.opis}>
          <NaCoKamilMaZgode toast={(tekst) => c.toast(tekst)} />
        </UstStrona>
      );
    default:
      return null;
  }
}

function Pole({ wartosc, onZmien, etykieta, typ = 'text', placeholder }: { wartosc: string; onZmien: (v: string) => void; etykieta: string; typ?: string; placeholder?: string }) {
  return <input className="ks-input" type={typ} value={wartosc} placeholder={placeholder} aria-label={etykieta} onChange={(e) => onZmien(e.target.value)} />;
}

function Konto({ c }: { c: UstCtx }) {
  const { s, set, toast } = c;
  const zywo = naZywo();
  const [pyta, setPyta] = useState<'wyloguj' | 'usun' | null>(null);
  const [trwa, setTrwa] = useState(false);
  const laczenie = useLaczenie().dane !== null;
  const zapis = useRef<ReturnType<typeof setTimeout>>(undefined);
  // Przy prawdziwym Kamilu profil leży na komputerze: wczytaj go raz, a zmiany zapisuj chwilę po pisaniu.
  useEffect(() => {
    if (!zywo) return;
    apiAi.konto().then((k) => set({ imie: k.imie || s.imie, email: k.email || s.email, firma: k.firma || s.firma })).catch(() => {});
    return () => clearTimeout(zapis.current);
  }, [zywo]);
  const zmien = (pole: 'imie' | 'email' | 'firma', v: string) => {
    set({ [pole]: v });
    if (!zywo) return;
    clearTimeout(zapis.current);
    zapis.current = setTimeout(() => apiAi.zapiszKonto({ [pole]: v }).catch(() => toast(t.konto.nieZapisano)), 600);
  };
  const wykonaj = async (co: 'wyloguj' | 'usun') => {
    if (!zywo) return toast(co === 'usun' ? t.konto.nicNieUsuwamy : t.konto.wylogujPodglad);
    if (pyta !== co) return setPyta(co);
    setTrwa(true);
    try {
      const w = co === 'usun' ? await apiAi.usunMojeDane() : await apiAi.wylogujNaKomputerze();
      const braki = [...w.nie_udalo_sie];
      let dopisek = '';
      if (co === 'usun') {
        // Profil przeglądarki Kamila leży w aplikacji na Macu, nie na serwerze: czyścimy go tutaj i dopisujemy wynik.
        const p = await wyczyscProfilPrzegladarki();
        dopisek = p.dopisek;
        braki.push(...p.braki);
        set({ imie: '', email: '', firma: '' });
        try {
          for (const k of ['ok-telefon-zlecenia', 'ok-ostatnie', KLUCZ_NIEWYSLANYCH, KLUCZ_KOLEJKI]) localStorage.removeItem(k); // ślady rozmów w tym oknie
        } catch {
          /* magazyn zablokowany: nic w nim nie ma */
        }
        window.dispatchEvent(new Event(ROZMOWY_USUNIETE)); // rozmowy z listy: w bazie już ich nie ma, okno też je zapomina
      }
      toast((co === 'usun' ? t.konto.usunieto : t.konto.wylogowano) + dopisek + (braki.length ? t.konto.nieUdaloSie(braki.join(', ')) : ''));
    } catch {
      toast(t.zespol.nieUdalo);
    } finally {
      setTrwa(false);
      setPyta(null);
    }
  };
  return (
    <UstStrona tytul={t.konto.tytul}>
      {zywo && <StronaKonta toast={toast} />}
      <UstGrupa tytul={laczenie ? T.kontoKamila.ustawienia.profil : undefined}>
        <UstWiersz nazwa={t.konto.imie} opis={t.konto.imieOpis}>
          <Pole wartosc={s.imie} onZmien={(v) => zmien('imie', v)} etykieta={t.konto.imie} placeholder={t.konto.imiePrzyklad} />
        </UstWiersz>
        <UstWiersz nazwa={t.konto.email} opis={zywo ? undefined : t.konto.emailOpis}>
          <Pole wartosc={s.email} onZmien={(v) => zmien('email', v)} etykieta={t.konto.email} typ="email" placeholder={t.konto.emailPrzyklad} />
        </UstWiersz>
        <UstWiersz nazwa={t.konto.firma} opis={t.konto.firmaOpis}>
          <Pole wartosc={s.firma} onZmien={(v) => zmien('firma', v)} etykieta={t.konto.firma} placeholder={t.konto.firmaPrzyklad} />
        </UstWiersz>
        {!zywo && (
          <UstWiersz nazwa={t.konto.rola} opis={t.konto.rolaOpis}>
            <span className="ks-val">{t.konto.administrator}</span>
          </UstWiersz>
        )}
      </UstGrupa>
      {/* Wylogowanie i usunięcie danych dotyczą komputera, więc robi się je tam. Telefon odłącza się w „Połącz telefon”. */}
      {!pilotAktywny() && (
      <UstGrupa>
        <UstWiersz ikona={<Wyloguj size={18} />} nazwa={pyta === 'wyloguj' ? t.konto.wylogujPewnie : t.konto.wyloguj} opis={t.konto.wylogujOpis}>
          <button type="button" className="ka-pill is-ghost is-sm" disabled={trwa} onClick={() => wykonaj('wyloguj')}>
            {pyta === 'wyloguj' ? t.konto.wylogujTak : t.konto.wylogujPrzycisk}
          </button>
        </UstWiersz>
        <UstWiersz
          ikona={<Trash size={18} />}
          nazwa={pyta === 'usun' ? t.konto.usunPewnie : t.konto.usun}
          opis={t.konto.usunOpis}
        >
          <button type="button" className="ka-pill is-danger is-sm" disabled={trwa} onClick={() => wykonaj('usun')}>
            {pyta === 'usun' ? t.konto.usunTak : T.wspolne.usun}
          </button>
        </UstWiersz>
      </UstGrupa>
      )}
    </UstStrona>
  );
}

/* ---------- konta AI ---------- */

function KontoMenu({ k, c }: { k: KontoAI; c: UstCtx }) {
  // Odłączenie kasuje logowanie na serwerze, więc pytamy drugi raz i blokujemy podwójne kliknięcie.
  const trwa = useRef(false);
  const odlacz = () => {
    if (c.konta.length === 1) return c.toast(t.kontaAi.menu.jedyne);
    if (trwa.current || !window.confirm((k.dostawca === 'lokalny' ? T.konta.lokalny.odlaczyc : T.menuElementow.polaczenie.odlaczyc)(k.nazwa))) return;
    trwa.current = true;
    const usun = () => {
      trwa.current = false;
      c.setKonta((all) => all.filter((x) => x.id !== k.id));
      // Prawdziwe konto: Kamil nie przechodzi sam na inne, pole wpisu poprosi o wybór.
      if (c.aktywneKonto === k.id && !k.kontoId) c.setAktywneKonto(c.konta.find((x) => x.id !== k.id)!.id);
      c.toast(t.kontaAi.menu.odlaczono(k.nazwa));
      if (k.kontoId) void c.odswiezKonta();
    };
    // Prawdziwe konto: wylogowanie przez program dostawcy i skasowanie katalogu konta na serwerze.
    if (!k.kontoId) return usun();
    apiAi
      .wyloguj(k.dostawca as ApiAi, k.kontoId, true)
      .then(usun)
      .catch((e: unknown) => {
        trwa.current = false;
        c.toast(t.kontaAi.menu.nieOdlaczono(trescBledu(e)));
      });
  };
  const naKomputerze = !pilotAktywny();
  return (
    <MenuElementu
      etykieta={t.kontaAi.menu.wiecej(k.nazwa)}
      obszar=".ks-row"
      klasa="ka-wiecej"
      pozycje={() =>
        zIkonami(
          menuPolaczenia({
            sprawdz: !!k.kontoId && naKomputerze && (() => void sprawdzKonto(k, c)),
            ponownie: !!k.kontoId && naKomputerze && (() => c.zalogujPonownie(k)),
            domyslne: c.aktywneKonto !== k.id && (() => c.setAktywneKonto(k.id)),
            odlacz: naKomputerze && odlacz,
          }),
        )
      }
    />
  );
}

/** Pyta program dostawcy jeszcze raz i mówi wprost, czy konto działa. */
async function sprawdzKonto(k: KontoAI, c: UstCtx) {
  try {
    const konto = (await apiAi.konta()).find((x) => x.dostawca === k.dostawca && x.konto === k.kontoId);
    c.toast(konto?.zalogowany ? T.menuElementow.polaczenie.dziala(k.nazwa) : T.menuElementow.polaczenie.nieDziala(k.nazwa));
    void c.odswiezKonta();
  } catch (e) {
    c.toast(trescBledu(e));
  }
}

/** Dodawanie konta AI: wybór dostawcy, nazwa, prawdziwe logowanie subskrypcją przez program dostawcy (bez klucza API i bez kodu). */
export function DodajKonto({
  onClose,
  onDodaj,
  email,
  ponownie,
  pytajONazwe = true,
}: {
  onClose: () => void;
  onDodaj: (k: KontoAI) => void;
  email: string;
  ponownie?: KontoAI;
  /** „Nazwa konta” tylko przy kolejnym koncie. Pierwsze konto dostaje nazwę dostawcy, bez pytania. */
  pytajONazwe?: boolean;
}) {
  // „Zaloguj” przy koncie z wygasłą sesją: od razu logowanie tego konta, z jego nazwą.
  const [d, setD] = useState<DostawcaZLogowaniem | null>(ponownie && ponownie.dostawca !== 'lokalny' ? ponownie.dostawca : null);
  const [nazwa, setNazwa] = useState(ponownie?.nazwa ?? '');
  const [kontoId, setKontoId] = useState(ponownie?.kontoId ?? '');
  // Dostawcy z serwera Kamila: wyłączonych w tym wydaniu (np. Gemini) nie ma na liście.
  const dostawcy = useDostawcyAi(naZywo());
  const ref = useOkno(onClose);
  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div className="ka-dlg ks-dlg" role="dialog" aria-modal="true" aria-label={t.kontaAi.dodawanie.tytul} ref={ref} tabIndex={-1}>
        <header className="ka-dlg-head">
          <h2>{ponownie && d ? t.kontaAi.dodawanie.ponownie(DOSTAWCA[ponownie.dostawca].nazwa, ponownie.nazwa) : d ? t.kontaAi.dodawanie.dodajKonto(DOSTAWCA[d].nazwa) : t.kontaAi.dodawanie.tytul}</h2>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={T.wspolne.zamknij}>
            <X size={18} />
          </button>
        </header>
        <div className="ks-dlg-body">
          {!d ? (
            <>
              <p className="ks-lead">{t.kontaAi.dodawanie.lead}</p>
              <div className="ks-pick">
                {dostawcy.map((x) => (
                    <button key={x} type="button" className="ks-pick-i" onClick={() => {
                        setD(x);
                        setKontoId(noweKonto('', x));
                      }}>
                      <IkonaKonta d={x} size={24} />
                      <span>
                        <b>{DOSTAWCA[x].nazwa}</b>
                        <small>{DOSTAWCA[x].opis}</small>
                      </span>
                      <CaretRight size={16} />
                    </button>
                  ))}
                {naZywo() && <ModeleLokalne klasa="ks-pick-i" ikona={24} onOk={(k) => onDodaj(naKontoAplikacji(k))} />}
              </div>
            </>
          ) : (
            <>
              {pytajONazwe && (
                <label className="ks-label">
                  {t.kontaAi.dodawanie.nazwa}
                  <input className="ks-input is-wide" autoFocus value={nazwa} onChange={(e) => setNazwa(e.target.value)} placeholder={t.kontaAi.dodawanie.nazwaPrzyklad} />
                </label>
              )}
              <Logowanie
                key={d}
                ai={d}
                konto={kontoId || undefined}
                etykieta={nazwa.trim() || undefined}
                onOk={(k) =>
                  onDodaj({
                    id: idKonta(d, k.konto),
                    kontoId: k.konto,
                    dostawca: d,
                    nazwa: nazwa.trim() || DOSTAWCA[d].nazwa,
                    login: k.tozsamosc || email || t.kontaAi.dodawanie.login,
                    plan: t.kontaAi.dodawanie.plan,
                    limit: -1, // limit przyjdzie z odczytu u dostawcy (GET /ai/limity)
                  })
                }
              />
            </>
          )}
        </div>
        {d && !ponownie && (
          <footer className="ka-dlg-foot">
            <button type="button" className="ka-pill is-ghost" onClick={() => setD(null)}>
              {T.wspolne.wroc}
            </button>
          </footer>
        )}
      </div>
    </div>
  );
}

function KontaAI({ c }: { c: UstCtx }) {
  const [dodaj, setDodaj] = useState(false);
  const { konta, prefs, ustaw } = c;
  return (
    <UstStrona tytul={t.kontaAi.tytul} opis={t.kontaAi.opis}>
      <UstGrupa
        tytul={t.kontaAi.twoje}
        akcja={
          // Logowanie u dostawcy otwiera się na komputerze, więc z telefonu konta się nie dodaje.
          pilotAktywny() ? paraSerwera() && (
            <a className="ka-pill is-ghost is-sm" href={adresPolaczenia('ai')}>
              {T.serwer.polacz.ai}
            </a>
          ) : (
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => setDodaj(true)}>
              <Plus size={14} /> {t.kontaAi.dodaj}
            </button>
          )
        }
      >
        {konta.length === 0 && <UstWiersz nazwa={t.kontaAi.brak} opis={t.kontaAi.brakOpis} />}
        {konta.map((k) => (
          <UstWiersz
            key={k.id}
            ikona={<IkonaKonta d={k.dostawca} />}
            nazwa={
              <>
                {DOSTAWCA[k.dostawca].nazwa} · {k.nazwa}
                {c.aktywneKonto === k.id && <span className="ks-badge">{t.kontaAi.domyslne}</span>}
              </>
            }
            opis={k.login === T.konta.niezalogowano ? t.kontaAi.wygaslo : k.dostawca !== 'lokalny' ? `${k.login} · ${k.plan} · ${opisLimitu(k)}` : k.plan === T.konta.polaczPonownie ? k.login : `${k.login} · ${opisLimitu(k)}`}
          >
            {k.kontoId && k.login === T.konta.niezalogowano && !pilotAktywny() && (
              <button type="button" className="ka-pill is-sm" onClick={() => c.zalogujPonownie(k)}>
                {t.kontaAi.polaczPonownie}
              </button>
            )}
            {(!pilotAktywny() || c.aktywneKonto !== k.id) && <KontoMenu k={k} c={c} />}
          </UstWiersz>
        ))}
      </UstGrupa>
      {/* Tych dwóch ustawień Kamil jeszcze nie czyta, więc przy prawdziwym Kamilu ich nie pokazujemy. */}
      {!naZywo() && (
      <UstGrupa tytul={t.kontaAi.limit.tytul}>
        <UstWiersz nazwa={t.kontaAi.limit.coRobi} opis={t.kontaAi.limit.coRobiOpis}>
          <Wybor
            etykieta={t.kontaAi.limit.tytul}
            wartosc={prefs.poLimicie}
            onZmien={(v) => ustaw({ poLimicie: v })}
            opcje={[
              { id: 'nastepne', nazwa: t.kontaAi.limit.nastepne, opis: t.kontaAi.limit.nastepneOpis },
              { id: 'czekaj', nazwa: t.kontaAi.limit.czekaj, opis: t.kontaAi.limit.czekajOpis },
              { id: 'pytaj', nazwa: t.kontaAi.limit.pytaj, opis: t.kontaAi.limit.pytajOpis(wCzacie(c.s)) },
            ]}
          />
        </UstWiersz>
        <UstWiersz nazwa={t.kontaAi.limit.kontoRutyn} opis={t.kontaAi.limit.kontoRutynOpis}>
          <Wybor etykieta={t.kontaAi.limit.kontoRutyn} wartosc={konta.some((k) => k.id === prefs.kontoRutyn) ? prefs.kontoRutyn : c.aktywneKonto} onZmien={(v) => ustaw({ kontoRutyn: v })} opcje={konta.map((k) => ({ id: k.id, nazwa: `${DOSTAWCA[k.dostawca].nazwa} · ${k.nazwa}` }))} />
        </UstWiersz>
      </UstGrupa>
      )}
      {dodaj && (
        <DodajKonto
          email={c.s.email}
          onClose={() => setDodaj(false)}
          onDodaj={(k) => {
            c.setKonta((all) => [...all.filter((x) => x.id !== k.id), k]);
            void c.odswiezKonta();
            c.kontoPolaczone(k.id);
            setDodaj(false);
            c.toast(k.dostawca === 'lokalny' ? T.konta.lokalny.dodano(k.nazwa) : t.kontaAi.dodano(`${DOSTAWCA[k.dostawca].nazwa} · ${k.nazwa}`));
          }}
        />
      )}
    </UstStrona>
  );
}

function Bezpieczenstwo({ c }: { c: UstCtx }) {
  const { prefs, ustaw, toast } = c;
  return (
    <UstStrona tytul={t.bezpieczenstwo.tytul}>
      <UstGrupa tytul={t.bezpieczenstwo.logowanie}>
        <UstWiersz nazwa={t.bezpieczenstwo.logowaniePrzez} opis={t.bezpieczenstwo.logowaniePrzezOpis}>
          <span className="ks-val">{c.s.email || t.bezpieczenstwo.kontoFirmowe}</span>
        </UstWiersz>
        <UstWiersz nazwa={t.bezpieczenstwo.dwuetapowe} opis={t.bezpieczenstwo.dwuetapoweOpis}>
          <Przelacznik wl={prefs.dwuetapowe} onZmien={(v) => ustaw({ dwuetapowe: v })} etykieta={t.bezpieczenstwo.dwuetapowe} />
        </UstWiersz>
      </UstGrupa>
      <UstGrupa tytul={t.bezpieczenstwo.sesje} opis={t.bezpieczenstwo.przyklad}>
        <UstWiersz ikona={<Laptop size={18} />} nazwa={t.bezpieczenstwo.tenKomputer} opis={t.bezpieczenstwo.tenKomputerOpis}>
          <span className="ks-val">{t.bezpieczenstwo.toUrzadzenie}</span>
        </UstWiersz>
        <UstWiersz ikona={<Telefon size={18} />} nazwa={t.bezpieczenstwo.telefon} opis={t.bezpieczenstwo.telefonOpis}>
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => toast(t.bezpieczenstwo.wylogowanoTelefon)}>
            {t.bezpieczenstwo.wyloguj}
          </button>
        </UstWiersz>
      </UstGrupa>
      <UstGrupa>
        <UstWiersz nazwa={t.bezpieczenstwo.wszedzie} opis={t.bezpieczenstwo.wszedzieOpis}>
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => toast(t.bezpieczenstwo.wylogowanoWszedzie)}>
            {t.bezpieczenstwo.wszedziePrzycisk}
          </button>
        </UstWiersz>
      </UstGrupa>
    </UstStrona>
  );
}

function Ogolne({ c }: { c: UstCtx }) {
  const { prefs, ustaw } = c;
  return (
    <UstStrona tytul={t.ogolne.tytul}>
      <UstGrupa>
        <UstWiersz nazwa={T.ustawienia.jezyk} opis={T.ustawienia.jezykOpis}>
          <Wybor
            etykieta={T.ustawienia.jezyk}
            wartosc={jezyk}
            onZmien={zmienJezyk}
            opcje={JEZYKI.map((j) => ({ id: j, nazwa: NAZWY_JEZYKOW[j] }))}
          />
        </UstWiersz>
        <UstWiersz nazwa={t.ogolne.naStart} opis={t.ogolne.naStartOpis}>
          <Wybor
            etykieta={t.ogolne.naStart}
            wartosc={prefs.start}
            onZmien={(v) => ustaw({ start: v })}
            opcje={[
              { id: 'nowe', nazwa: t.ogolne.nowe },
              { id: 'ostatnie', nazwa: t.ogolne.ostatnie },
            ]}
          />
        </UstWiersz>
        <UstWiersz nazwa={t.ogolne.enter} opis={prefs.enter ? t.ogolne.enterNowaLinia : t.ogolne.enterPrzycisk(skrot('Enter').replace('⌘Enter', '⌘ + Enter'))}>
          <Przelacznik wl={prefs.enter} onZmien={(v) => ustaw({ enter: v })} etykieta={t.ogolne.enterEtykieta} />
        </UstWiersz>
        <UstWiersz nazwa={t.ogolne.podpowiedzi} opis={t.ogolne.podpowiedziOpis}>
          <Przelacznik wl={prefs.podpowiedzi} onZmien={(v) => ustaw({ podpowiedzi: v })} etykieta={t.ogolne.podpowiedzi} />
        </UstWiersz>
        {/* Na telefonie powiadomienia włącza się przy parowaniu. */}
        {!pilotAktywny() && (
          <UstWiersz nazwa={t.ogolne.powiadamiaj} opis={t.ogolne.powiadamiajOpis}>
            <Przelacznik wl={prefs.powiadamiaj} onZmien={(v) => ustaw({ powiadamiaj: v })} etykieta={t.ogolne.powiadamiaj} />
          </UstWiersz>
        )}
        <UstWiersz nazwa={t.ogolne.dzwiek} opis={t.ogolne.dzwiekOpis}>
          <Przelacznik wl={prefs.dzwiek} onZmien={(v) => ustaw({ dzwiek: v })} etykieta={t.ogolne.dzwiek} />
        </UstWiersz>
      </UstGrupa>
      {/* Telefon nie ma klawiatury ze skrótami. */}
      {!pilotAktywny() && (
        <UstGrupa tytul={t.ogolne.skroty} id="skroty">
          <UstWiersz ikona={<Klawiatura size={18} />} nazwa={t.ogolne.szukaj}>
            <kbd className="ks-kbd">{skrot('K')}</kbd>
          </UstWiersz>
          <UstWiersz ikona={<Klawiatura size={18} />} nazwa={t.ogolne.nowe}>
            <kbd className="ks-kbd">{skrot('⇧', 'O')}</kbd>
          </UstWiersz>
          <UstWiersz ikona={<Klawiatura size={18} />} nazwa={t.ogolne.dodajPlik}>
            <kbd className="ks-kbd">{skrot('U')}</kbd>
          </UstWiersz>
          <UstWiersz ikona={<Klawiatura size={18} />} nazwa={t.ogolne.dyktuj}>
            <kbd className="ks-kbd">{skrot('⇧', 'D')}</kbd>
          </UstWiersz>
          <UstWiersz ikona={<Klawiatura size={18} />} nazwa={t.ogolne.model}>
            <kbd className="ks-kbd">{skrot('⇧', 'M')}</kbd>
          </UstWiersz>
          <UstWiersz ikona={<Klawiatura size={18} />} nazwa={t.ogolne.zatrzymaj}>
            <kbd className="ks-kbd">{skrot('.')}</kbd>
          </UstWiersz>
          <UstWiersz ikona={<Klawiatura size={18} />} nazwa={t.ogolne.sekcje}>
            <kbd className="ks-kbd">
              {skrot('1')} – {skrot('5')}
            </kbd>
          </UstWiersz>
        </UstGrupa>
      )}
    </UstStrona>
  );
}

const AKCENTY: { id: Akcent; nazwa: string; kolor: string }[] = [
  { id: 'kobalt', nazwa: t.wyglad.akcenty.kobalt, kolor: '#2340e8' },
  { id: 'fiolet', nazwa: t.wyglad.akcenty.fiolet, kolor: '#7c3aed' },
  { id: 'zielen', nazwa: t.wyglad.akcenty.zielen, kolor: '#0f8a5f' },
  { id: 'grafit', nazwa: t.wyglad.akcenty.grafit, kolor: '#3f3f46' },
];

function Wyglad({ c }: { c: UstCtx }) {
  const { prefs, ustaw } = c;
  const motywy: { id: Motyw; nazwa: string }[] = [
    { id: 'jasny', nazwa: t.wyglad.motywy.jasny },
    { id: 'ciemny', nazwa: t.wyglad.motywy.ciemny },
    { id: 'system', nazwa: t.wyglad.motywy.system },
  ];
  return (
    <UstStrona tytul={t.wyglad.tytul}>
      <UstGrupa tytul={t.wyglad.motyw}>
        <div className="ks-themes" role="radiogroup" aria-label={t.wyglad.motyw}>
          {motywy.map((m) => (
            <button key={m.id} type="button" role="radio" aria-checked={prefs.motyw === m.id} tabIndex={prefs.motyw === m.id ? 0 : -1} className="ks-theme" onClick={() => ustaw({ motyw: m.id })}>
              <span className={`ks-theme-art is-${m.id}`} aria-hidden="true">
                <i />
                <i />
                <i />
              </span>
              <span className="ks-theme-name">
                {prefs.motyw === m.id && <Check size={14} weight="bold" />}
                {m.nazwa}
              </span>
            </button>
          ))}
        </div>
      </UstGrupa>
      <UstGrupa>
        <UstWiersz nazwa={t.wyglad.akcent} opis={t.wyglad.akcentOpis}>
          <span className="ks-swatches" role="radiogroup" aria-label={t.wyglad.akcent}>
            {AKCENTY.map((a) => (
              <button key={a.id} type="button" role="radio" aria-checked={prefs.akcent === a.id} tabIndex={prefs.akcent === a.id ? 0 : -1} aria-label={a.nazwa} title={a.nazwa} className="ks-swatch" style={{ background: a.kolor }} onClick={() => ustaw({ akcent: a.id })}>
                {prefs.akcent === a.id && <Check size={14} weight="bold" />}
              </button>
            ))}
          </span>
        </UstWiersz>
        <UstWiersz nazwa={t.wyglad.rozmiar}>
          <Segmenty
            etykieta={t.wyglad.rozmiarEtykieta}
            wartosc={prefs.tekst}
            onZmien={(v) => ustaw({ tekst: v })}
            opcje={[
              { id: 'mniejszy', nazwa: t.wyglad.rozmiary.mniejszy },
              { id: 'standard', nazwa: t.wyglad.rozmiary.standard },
              { id: 'wiekszy', nazwa: t.wyglad.rozmiary.wiekszy },
            ]}
          />
        </UstWiersz>
        <UstWiersz nazwa={t.wyglad.gestosc} opis={t.wyglad.gestoscOpis}>
          <Segmenty
            etykieta={t.wyglad.gestosc}
            wartosc={prefs.gestosc}
            onZmien={(v) => ustaw({ gestosc: v })}
            opcje={[
              { id: 'wygodna', nazwa: t.wyglad.gestosci.wygodna },
              { id: 'zwarta', nazwa: t.wyglad.gestosci.zwarta },
            ]}
          />
        </UstWiersz>
      </UstGrupa>
    </UstStrona>
  );
}

const KANALY_POW = (s: Setup): { id: Kanal; nazwa: string }[] => [
  { id: 'slack', nazwa: s.chat === 'teams' ? 'Teams' : 'Slack' },
  { id: 'email', nazwa: T.ustawienia.powiadomienia.kanaly.email },
  { id: 'aplikacja', nazwa: T.ustawienia.powiadomienia.kanaly.aplikacja },
  { id: 'wyl', nazwa: T.ustawienia.powiadomienia.kanaly.wyl },
];

function Powiadomienia({ c }: { c: UstCtx }) {
  const { prefs, ustaw, s } = c;
  const rodzaje: { id: string; nazwa: string; opis: string }[] = [
    { id: 'gotowe', ...t.powiadomienia.rodzaje.gotowe },
    { id: 'czeka', ...t.powiadomienia.rodzaje.czeka },
    { id: 'blad', ...t.powiadomienia.rodzaje.blad },
    { id: 'udostepnione', ...t.powiadomienia.rodzaje.udostepnione },
    { id: 'raport', ...t.powiadomienia.rodzaje.raport },
  ];
  return (
    <UstStrona tytul={t.powiadomienia.tytul} opis={t.powiadomienia.opis}>
      <UstGrupa>
        {rodzaje.map((r) => (
          <UstWiersz key={r.id} nazwa={r.nazwa} opis={r.opis}>
            <Wybor etykieta={r.nazwa} wartosc={prefs.powiadomienia[r.id]} onZmien={(v) => ustaw({ powiadomienia: { ...prefs.powiadomienia, [r.id]: v } })} opcje={KANALY_POW(s)} />
          </UstWiersz>
        ))}
      </UstGrupa>
    </UstStrona>
  );
}

/** Usunięte wpisy pamięci (tekst i źródło). Żyją dłużej niż strona ustawień, więc usunięty wpis nie wraca po przejściu dalej. */
const USUNIETA_PAMIEC = new Set<string>();
const kluczWpisu = (w: { tekst: string; skad: string }) => `${w.skad}|${w.tekst}`;

/**
 * Pamięć w podglądzie bez prawdziwego Kamila (Wiedza › Pamięć): przykładowe wpisy, styl i instrukcje.
 * Przy prawdziwym Kamilu tę stronę zastępuje jego prawdziwa pamięć (WiedzaKamila.tsx).
 */
export function Personalizacja({ c }: { c: UstCtx }) {
  const { prefs, ustaw } = c;
  const [, odswiez] = useState(0);
  const wpisy = [...c.noweFakty.map((tekst) => ({ kto: 'twoje' as const, tekst, skad: t.personalizacja.zeZlecenia })), ...PAMIEC].filter((w) => !USUNIETA_PAMIEC.has(kluczWpisu(w)));
  const grupa = (kto: 'twoje' | 'zespol', tytul: string, opis: string) => {
    const lista = wpisy.filter((w) => w.kto === kto);
    return (
      <UstGrupa tytul={tytul} opis={opis}>
        {lista.length ? (
          lista.map((w) => (
            <UstWiersz key={kluczWpisu(w)} nazwa={<span className="is-plain">{w.tekst}</span>} opis={w.skad}>
              <button
                type="button"
                className="ka-ib"
                onClick={() => {
                  USUNIETA_PAMIEC.add(kluczWpisu(w));
                  odswiez((n) => n + 1);
                  c.toast(t.personalizacja.zapomnial);
                }}
                aria-label={t.personalizacja.usun(w.tekst)}
              >
                <Trash size={17} />
              </button>
            </UstWiersz>
          ))
        ) : (
          <p className="ka-none">{t.personalizacja.pusto}</p>
        )}
      </UstGrupa>
    );
  };
  return (
    <UstStrona tytul={t.personalizacja.tytul}>
      <UstGrupa tytul={t.personalizacja.odpisuje}>
        <UstWiersz nazwa={t.personalizacja.styl}>
          <Wybor
            etykieta={t.personalizacja.styl}
            wartosc={prefs.styl}
            onZmien={(v) => ustaw({ styl: v })}
            opcje={[
              { id: 'zwiezly', ...t.personalizacja.style.zwiezly },
              { id: 'standard', ...t.personalizacja.style.standard },
              { id: 'szczegolowy', ...t.personalizacja.style.szczegolowy },
            ]}
          />
        </UstWiersz>
        <UstWiersz nazwa={t.personalizacja.zwracanie}>
          <Pole wartosc={prefs.zwracanie} onZmien={(v) => ustaw({ zwracanie: v })} etykieta={t.personalizacja.zwracanie} placeholder={c.s.imie || t.personalizacja.imie} />
        </UstWiersz>
      </UstGrupa>
      <UstGrupa tytul={t.personalizacja.instrukcje} opis={t.personalizacja.instrukcjeOpis}>
        <PoleGlosem
          className="ks-textarea"
          rows={4}
          value={prefs.instrukcje}
          onTekst={(instrukcje) => ustaw({ instrukcje })}
          placeholder={t.personalizacja.instrukcjePrzyklad}
          aria-label={t.personalizacja.instrukcje}
        />
      </UstGrupa>
      <UstGrupa tytul={t.personalizacja.pamiec}>
        <UstWiersz nazwa={t.personalizacja.zapamietuj} opis={t.personalizacja.zapamietujOpis}>
          <Przelacznik wl={prefs.pamiec} onZmien={(v) => ustaw({ pamiec: v })} etykieta={t.personalizacja.zapamietuj} />
        </UstWiersz>
        <UstWiersz nazwa={t.personalizacja.pamiecZespolu} opis={t.personalizacja.pamiecZespoluOpis}>
          <Przelacznik wl={prefs.pamiecZespolu} onZmien={(v) => ustaw({ pamiecZespolu: v })} etykieta={t.personalizacja.pamiecZespolu} />
        </UstWiersz>
      </UstGrupa>
      {grupa('twoje', t.personalizacja.twojeWpisy, t.personalizacja.twojeWpisyOpis)}
      {grupa('zespol', t.personalizacja.wpisyZespolu, t.personalizacja.wpisyZespoluOpis)}
    </UstStrona>
  );
}

function Komunikatory({ c }: { c: UstCtx }) {
  return (
    <UstStrona tytul={t.komunikatory.tytul} opis={t.komunikatory.opis}>
      <UstGrupa>
        {/* Teams pokazujemy dopiero, gdy działa (albo gdy ktoś już go podłączył), bez „Wkrótce” na liście. */}
        {(['slack', 'teams', 'telegram', 'discord'] as KomId[]).filter((id) => id !== 'teams' || TEAMS_GOTOWY || c.kom.teams.polaczony).map((id) => (
          <UstWiersz key={id} ikona={<BrandColor id={id} size={22} />} nazwa={KOM[id].nazwa} opis={c.kom[id].polaczony ? t.komunikatory.polaczono(c.s.firma) : t.komunikatory.niePolaczono} onClick={() => c.onKomunikator(id)} menu={<MenuKomunikatora id={id} stan={c.kom[id]} ustaw={(p) => c.ustawKom(id, p)} toast={c.toast} onOtworz={() => c.onKomunikator(id)} />}>
            <CaretRight size={16} />
          </UstWiersz>
        ))}
      </UstGrupa>
      {wAplikacji() && <DoWyprobowania />}
    </UstStrona>
  );
}

/* ---------- aplikacje: tylko to, co Kamil naprawdę umie ---------- */

/**
 * Poczta (strona Poczta), aplikacje z własnym serwerem dla asystentów AI (PodlaczoneAplikacje, katalog z
 * src/openkamil/aplikacje/katalog.py), wiedza firmy i strony w przeglądarce Kamila. Bez udawanych połączeń.
 */
function Aplikacje({ c }: { c: UstCtx }) {
  const { aplikacje, setAplikacje, toast } = c;
  const tu = useTuUstawiasz();
  const [skrzynki, setSkrzynki] = useState<SkrzynkaPoczty[] | null>(null);
  const [stany] = useStanySkrzynek(skrzynki);
  const [blad, setBlad] = useState<string | null>(null);
  const wczytaj = useCallback(async () => {
    if (!tu) return;
    // Skrzynki podłączone (IMAP/OAuth) i poczta zalogowana w przeglądarce Kamila.
    await Promise.all([apiAi.poczta(), apiAi.pocztaWPrzegladarce().catch(() => ({ dostepna: false, zalogowane: [] }))]).then(
      ([lista, { zalogowane }]) => {
        setSkrzynki(lista);
        setBlad(null);
        const wPrzegl = (u: string) => zalogowane.filter((z) => z.usluga === u).map((z) => z.adres || t.aplikacje.wPrzegladarce(z.nazwa));
        setAplikacje((a) => ({
          ...a,
          gmail: [...lista.filter((s) => uslugaSkrzynki(s) === 'gmail').map((s) => s.adres), ...wPrzegl('gmail')],
          outlook: [...lista.filter((s) => uslugaSkrzynki(s) === 'outlook').map((s) => s.adres), ...wPrzegl('outlook')],
        }));
      },
      (e) => setBlad(trescBledu(e, t.aplikacje.nieWczytano)),
    );
  }, [setAplikacje, tu]);
  useEffect(() => void wczytaj(), [wczytaj]);
  useGdyKomputerWroci(skrzynki ? null : wczytaj);
  // Zanim lista skrzynek przyjdzie (albo gdy nie przyszła), nie twierdzimy, że poczty nie podłączono.
  const stanKonta = (n: number) => (n ? t.aplikacje.konta(n) : skrzynki || tu === false ? t.aplikacje.polaczNaPoczcie : null);
  return (
    <UstStrona tytul={t.aplikacje.tytul} opis={t.aplikacje.opis}>
      <UstGrupa
        tytul={t.aplikacje.poczta}
        akcja={
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => c.idz('poczta')}>
            <EnvelopeSimple size={14} /> {t.aplikacje.wszystkieSkrzynki}
          </button>
        }
      >
        {blad && <BladWczytania blad={blad} onPonow={wczytaj} />}
        {KATALOG.map((k) => {
          const n = aplikacje[k.id]?.length ?? 0;
          const swoje = (skrzynki ?? []).filter((s) => uslugaSkrzynki(s) === k.id);
          // Skrzynka w przeglądarce Kamila nie ma sprawdzenia: „Podłączone”, bez udawania, że działa.
          const znak = n ? (najgorszy(swoje.map((s) => opisSkrzynki(stany[s.id] === undefined ? 'sprawdzam' : stany[s.id]).znak)) ?? 'podlaczone') : null;
          return (
            <UstWiersz key={k.id} ikona={<BrandColor id={k.id as BrandId} size={22} />} nazwa={<>{k.nazwa} {znak && <StanPolaczenia znak={znak} />}</>} opis={[k.co, stanKonta(n)].filter(Boolean).join(' · ')} onClick={() => c.idz('poczta')}>
              <CaretRight size={16} />
            </UstWiersz>
          );
        })}
        {/* Inny dostawca (WP, Onet, własny serwer firmy) nie ma swojego wiersza wyżej, a bez tego wyglądał na niepodłączony. */}
        {(skrzynki ?? [])
          .filter((s) => !uslugaSkrzynki(s))
          .map((s) => {
            const stan = opisSkrzynki(stany[s.id] === undefined ? 'sprawdzam' : stany[s.id]);
            return (
              <UstWiersz key={s.id} ikona={<EnvelopeSimple size={20} />} nazwa={<>{s.adres} <StanPolaczenia znak={stan.znak} /></>} opis={stan.zdanie} onClick={() => c.idz('poczta')}>
                <CaretRight size={16} />
              </UstWiersz>
            );
          })}
      </UstGrupa>
      {tu && <PodlaczoneAplikacje toast={(tekst) => toast(tekst)} poprosKamila={c.poprosKamila} />}
      {tu && <KalendarzNaSerwerze toast={(tekst) => toast(tekst)} poprosKamila={c.poprosKamila} />}
      <UstGrupa tytul={t.aplikacje.strony}>
        <UstWiersz
          ikona={<Klucz size={18} />}
          nazwa={t.aplikacje.prawieKazda}
          opis={t.aplikacje.prawieKazdaOpis}
          onClick={() => c.idz('hasla')}
        >
          <CaretRight size={16} />
        </UstWiersz>
      </UstGrupa>
    </UstStrona>
  );
}

/* ---------- automatyzacje i uprawnienia ---------- */

function Automatyzacje({ c }: { c: UstCtx }) {
  const { prefs, ustaw } = c;
  return (
    <UstStrona tytul={t.automatyzacje.tytul} opis={t.automatyzacje.opis}>
      <div className="ks-explain">
        <Piorun size={18} />
        <p>{t.automatyzacje.przyklad}</p>
      </div>
      <UstGrupa tytul={t.automatyzacje.gdyDziala}>
        <UstWiersz nazwa={t.automatyzacje.pytaj} opis={t.automatyzacje.pytajOpis}>
          <Przelacznik wl={prefs.pytajPrzyZmianie} onZmien={(v) => ustaw({ pytajPrzyZmianie: v })} etykieta={t.automatyzacje.pytaj} />
        </UstWiersz>
        <UstWiersz nazwa={t.automatyzacje.raport} opis={t.automatyzacje.raportOpis(wCzacie(c.s))}>
          <Przelacznik wl={prefs.raportRutyny} onZmien={(v) => ustaw({ raportRutyny: v })} etykieta={t.automatyzacje.raportEtykieta} />
        </UstWiersz>
        <UstWiersz nazwa={t.automatyzacje.wstrzymaj} opis={t.automatyzacje.wstrzymajOpis}>
          <Przelacznik wl={prefs.pauzaPoBledach} onZmien={(v) => ustaw({ pauzaPoBledach: v })} etykieta={t.automatyzacje.wstrzymajEtykieta} />
        </UstWiersz>
      </UstGrupa>
      <UstGrupa tytul={t.automatyzacje.czas}>
        <UstWiersz nazwa={t.automatyzacje.strefa} opis={t.automatyzacje.strefaOpis}>
          <Wybor
            etykieta={t.automatyzacje.strefa}
            wartosc={prefs.strefa}
            onZmien={(v) => ustaw({ strefa: v })}
            opcje={[
              { id: 'Europe/Warsaw', nazwa: t.automatyzacje.strefy.warszawa },
              { id: 'Europe/London', nazwa: t.automatyzacje.strefy.londyn },
              { id: 'Europe/Berlin', nazwa: t.automatyzacje.strefy.berlin },
            ]}
          />
        </UstWiersz>
        <UstWiersz nazwa={t.automatyzacje.gdzie} opis={c.s.path === 'serwer' ? t.automatyzacje.gdzieSerwer : t.automatyzacje.gdzieKomputer}>
          <button type="button" className="ka-pill is-ghost is-sm" onClick={() => c.idz('dane')}>
            {t.automatyzacje.zmien}
          </button>
        </UstWiersz>
      </UstGrupa>
    </UstStrona>
  );
}

function Uprawnienia({ c }: { c: UstCtx }) {
  const { prefs, ustaw } = c;
  const rzeczy: { id: string; nazwa: string; opis: string; bezNigdy?: boolean }[] = [
    { id: 'czytanie', ...t.uprawnienia.rzeczy.czytanie },
    { id: 'szkice', ...t.uprawnienia.rzeczy.szkice },
    { id: 'zespol', ...t.uprawnienia.rzeczy.zespol, opis: t.uprawnienia.zespolOpis(wCzacie(c.s)) },
    { id: 'zewnatrz', ...t.uprawnienia.rzeczy.zewnatrz },
    { id: 'zmiany', ...t.uprawnienia.rzeczy.zmiany },
    { id: 'usuwanie', ...t.uprawnienia.rzeczy.usuwanie },
    { id: 'platnosci', ...t.uprawnienia.rzeczy.platnosci },
  ];
  return (
    <UstStrona tytul={t.uprawnienia.tytul} opis={t.uprawnienia.opis}>
      <UstGrupa>
        {rzeczy.map((r) =>
          r.id === 'platnosci' ? (
            <UstWiersz key={r.id} nazwa={r.nazwa} opis={r.opis}>
              <span className="ks-val">{t.uprawnienia.pytaj}</span>
            </UstWiersz>
          ) : (
            <UstWiersz key={r.id} nazwa={r.nazwa} opis={r.opis}>
              <Wybor
                etykieta={r.nazwa}
                wartosc={r.id !== 'czytanie' && r.id !== 'szkice' && prefs.uprawnienia[r.id] === 'sam' ? 'pytaj' : prefs.uprawnienia[r.id]}
                onZmien={(v) => ustaw({ uprawnienia: { ...prefs.uprawnienia, [r.id]: v } })}
                // W jednorazowym zleceniu wysyłanie i zmiany zawsze czekają na zgodę: „Bez pytania” jest tylko dla czytania i szkiców.
                opcje={[
                  ...(r.id === 'czytanie' || r.id === 'szkice' ? [{ id: 'sam' as const, nazwa: t.uprawnienia.bezPytania }] : []),
                  { id: 'pytaj' as const, nazwa: t.uprawnienia.pytaj },
                  { id: 'nigdy' as const, nazwa: t.uprawnienia.nigdy },
                ]}
              />
            </UstWiersz>
          ),
        )}
      </UstGrupa>
    </UstStrona>
  );
}

/* ---------- zespół i dane ---------- */

function Zespol({ c }: { c: UstCtx }) {
  const [zaprasza, setZaprasza] = useState(false);
  const [wysylam, setWysylam] = useState<string | null>(null);
  const [stan, setStan] = useState<StanZespolu | null>(null);
  const [blad, setBlad] = useState(false);
  const { s } = c;
  const prawdziwy = wAplikacji();

  useEffect(() => {
    if (!prawdziwy) return;
    let zyje = true;
    const wczytaj = () =>
      apiAi.zespol().then(
        (z) => zyje && (setStan(z), setBlad(false)),
        () => zyje && setBlad(true),
      );
    wczytaj();
    const zegar = window.setInterval(wczytaj, 15000); // nowe osoby pojawiają się, gdy napiszą do Kamila w Slacku
    return () => {
      zyje = false;
      window.clearInterval(zegar);
    };
  }, [prawdziwy]);

  const zapros = (o: OsobaZespolu) => {
    setWysylam(o.id);
    apiAi
      .zaprosZespol([o.id])
      .then((w) => c.toast(zdanieOWyniku(w)), (e: Error) => c.toast(trescBledu(e)))
      .finally(() => setWysylam(null));
  };

  const toJa = (o: OsobaZespolu) =>
    apiAi.toJa(o.zespol, o.id).then(
      (z) => {
        setStan(z);
        c.toast(t.zespol.toJaGotowe);
      },
      () => c.toast(t.zespol.nieUdalo),
    );

  const przycisk = (
    <button type="button" className="ka-pill is-sm" onClick={() => (prawdziwy ? setZaprasza(true) : c.toast(t.zespol.wAplikacji))}>
      <UserPlus size={14} /> {t.zespol.zapros}
    </button>
  );

  const nazwaOsoby = (o: OsobaZespolu) => o.nazwa || t.zespol.osobaZeSlacka(o.id);

  return (
    <UstStrona tytul={t.zespol.tytul} opis={t.zespol.opis}>
      <UstGrupa tytul={t.zespol.prywatnosc}>
        <UstWiersz nazwa={t.zespol.noweWidzi} opis={c.domyslnie === 'ja' ? t.zespol.tylkoAutor : t.zespol.calyZespol}>
          <Segmenty
            etykieta={t.zespol.noweWidzi}
            wartosc={c.domyslnie === 'zespol' ? 'zespol' : 'ja'}
            onZmien={(v) => c.setDomyslnie(v)}
            opcje={[
              { id: 'ja', nazwa: t.zespol.tylkoJa },
              { id: 'zespol', nazwa: t.zespol.zespol },
            ]}
          />
        </UstWiersz>
      </UstGrupa>
      {prawdziwy ? (
        <UstGrupa
          tytul={t.zespol.czlonkowie}
          opis={t.zespol.czlonkowieOpis}
          akcja={!stan?.slack || !stan.wlasciciel_znany || zaprasza ? undefined : przycisk}
        >
          {zaprasza && <ZaprosZespol onKoniec={() => setZaprasza(false)} toast={c.toast} />}
          {stan && !stan.wlasciciel_znany && stan.osoby.length > 0 && (
            <p className="ka-none">{t.zespol.nieWie}</p>
          )}
          {stan?.osoby.map((o) => (
            <UstWiersz
              key={`${o.zespol}/${o.id}`}
              ikona={<span className="ka-av is-28">{nazwaOsoby(o).slice(0, 1)}</span>}
              nazwa={o.rola === 'wlasciciel' ? t.zespol.ty(nazwaOsoby(o)) : nazwaOsoby(o)}
              opis={o.rola === 'wlasciciel' ? t.zespol.naTwoimKoncie(AI_NAME[s.ai ?? 'claude']) : t.zespol.bezKonta}
            >
              {!stan.wlasciciel_znany ? (
                <button type="button" className="ka-pill is-ghost is-sm" onClick={() => toJa(o)}>
                  {t.zespol.toJa}
                </button>
              ) : o.rola !== 'wlasciciel' && stan.slack ? (
                <button type="button" className="ka-pill is-ghost is-sm" disabled={wysylam === o.id} onClick={() => zapros(o)}>
                  {t.zespol.zaprosOsobe}
                </button>
              ) : null}
            </UstWiersz>
          ))}
          {/* Bez Slacka nie ma kogo zaprosić: najpierw prowadzimy do podłączenia. */}
          {stan && !stan.slack && <ZdanieZEkranem klasa="ka-none" tekst={t.zespol.bezSlacka} />}
          {stan?.slack && stan.osoby.length === 0 && <p className="ka-none">{stan.wlasciciel_znany ? t.zespol.nikt : t.zespol.najpierwNapisz}</p>}
          {!stan && <p className="ka-none">{blad ? t.zespol.nieWczytano : T.wspolne.wczytuje}</p>}
        </UstGrupa>
      ) : (
        <UstGrupa tytul={t.zespol.czlonkowie} opis={t.zespol.przykladOpis} akcja={przycisk}>
          <UstWiersz ikona={<span className="ka-av is-28">{(s.imie || t.nav.ty).slice(0, 1)}</span>} nazwa={t.zespol.ty(s.imie || t.nav.ty)} opis={t.zespol.administrator(AI_NAME[s.ai ?? 'claude'])} />
          {ZESPOL.map((o) => (
            <UstWiersz key={o.id} ikona={<span className="ka-av is-28">{o.krotko.slice(0, 1)}</span>} nazwa={o.imie} opis={t.zespol.czlonek(o.ai)} />
          ))}
        </UstGrupa>
      )}
    </UstStrona>
  );
}

function Dane({ c }: { c: UstCtx }) {
  const { s, set, toast } = c;
  const tu = s.path ?? 'komputer';
  const zywy = naZywo();
  const wszystkie = [
    { id: 'komputer' as const, ...t.dane.komputer, ikona: <Desktop size={18} /> },
    { id: 'serwer' as const, ...t.dane.serwer, ikona: <HardDrives size={18} /> },
  ];
  // Przeprowadzki na serwer jeszcze nie ma: prawdziwy Kamil pokazuje tylko, gdzie działa teraz.
  const miejsca = zywy ? wszystkie.filter((m) => m.id === tu) : wszystkie;
  const otworzSerwer = useOtworzSerwer();
  const [pobieram, setPobieram] = useState(false);
  const pobierz = async () => {
    setPobieram(true);
    try {
      toast(pobranoPamiec(await pobierzPamiec()));
    } catch (e) {
      toast(bladPobierania(e));
    } finally {
      setPobieram(false);
    }
  };
  return (
    <UstStrona tytul={t.dane.tytul}>
      <UstGrupa tytul={t.dane.gdzie} opis={zywy ? undefined : t.dane.gdzieOpis}>
        {miejsca.map((m) => (
          <UstWiersz key={m.id} ikona={m.ikona} nazwa={m.nazwa} opis={m.opis}>
            {tu === m.id ? (
              <span className="ka-ok">
                <Check size={14} weight="bold" /> {t.dane.teraz}
              </span>
            ) : m.id === 'serwer' ? (
              <span className="ks-val">{t.dane.wkrotce}</span>
            ) : (
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => set({ path: m.id })}>
                {t.dane.przenies}
              </button>
            )}
          </UstWiersz>
        ))}
        {WLASNY_SERWER && (
          <UstWiersz ikona={<Dom size={18} />} nazwa={T.wlasnySerwer.wejscia.nazwa} opis={paraWlasnego() ? T.wlasnySerwer.wejscia.twojOpis : T.wlasnySerwer.wejscia.ustawienia}>
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => otworzSerwer('wlasny')}>
              {T.wlasnySerwer.wejscia.otworz}
            </button>
          </UstWiersz>
        )}
      </UstGrupa>
      <CalaDoba />
      <UstGrupa tytul={t.dane.twoje}>
        {zywy ? (
          <UstWiersz ikona={<DownloadSimple size={18} />} nazwa={t.dane.pobierz} opis={t.dane.pobierzOpis}>
            <button type="button" className="ka-pill is-ghost is-sm" disabled={pobieram} aria-busy={pobieram} onClick={() => void pobierz()}>
              <DownloadSimple size={14} /> {t.dane.pobierzPrzycisk}
            </button>
          </UstWiersz>
        ) : (
          <UstWiersz ikona={<DownloadSimple size={18} />} nazwa={t.dane.eksportuj} opis={t.dane.eksportujOpis}>
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => toast(t.dane.przygotowuje)}>
              {t.dane.eksportujPrzycisk}
            </button>
          </UstWiersz>
        )}
        <UstWiersz ikona={<Archiwum size={18} />} nazwa={t.dane.archiwum} opis={t.dane.archiwumOpis}>
          <span className="ks-val">{c.archiwum.length}</span>
        </UstWiersz>
        {c.archiwum.map((z) => (
          <UstWiersz key={z.id} nazwa={z.tytul} wciecie>
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => c.otworzZlecenie(z.id)}>
              {T.wspolne.otworz}
            </button>
            <button
              type="button"
              className="ka-pill is-ghost is-sm"
              onClick={() => {
                c.przywroc(z.id);
                toast(t.dane.przywrocono(z.tytul));
              }}
            >
              {t.dane.przywroc}
            </button>
          </UstWiersz>
        ))}
        {!zywy && (
          <UstWiersz ikona={<Trash size={18} />} nazwa={t.dane.usunWszystkie} opis={t.dane.usunWszystkieOpis(c.liczbaZlecen)}>
            <button type="button" className="ka-pill is-danger is-sm" onClick={() => toast(t.konto.nicNieUsuwamy)}>
              {T.wspolne.usun}
            </button>
          </UstWiersz>
        )}
      </UstGrupa>
    </UstStrona>
  );
}
