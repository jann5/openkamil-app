/*
 * Aplikacja OpenKamil po onboardingu.
 * Baza: spokój obecnego ChatGPT (jasne tła, krój systemowy, wątek 768 px, Twoje wiadomości w dymku).
 * Kierunek po przeglądzie unslop: chrom cichy i szary, kobalt OpenKamil tylko na głównej akcji,
 * jeden własny znak: bursztynowa kropka „czeka na Ciebie”. Wzory z 21st.dev: Background Inbox (lista spraw),
 * Message Parts (co Kamil sprawdził), Tool Memory (zapisana rutyna z „Cofnij”), Approval Card (karta zgody).
 * Model: prywatna praca z Kamilem, a zlecenie można otworzyć dla zespołu (Tylko ja / Wybrane osoby / Zespół),
 * dołączyć do cudzego i przekazać swoje. Rozmowy ludzi między sobą zostają w Slacku i Teams.
 * Zużycie pokazujemy jako limit własnej subskrypcji AI i koszt każdego zlecenia.
 * Dane są przykładowe (src/app/dane.ts).
 */
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type CSSProperties,
  type DragEvent,
  type FormEvent,
  type KeyboardEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react';
import {
  Archiwum,
  ArrowsClockwise,
  ArrowsLeftRight,
  ArrowUp,
  Biblioteka,
  Brain,
  CaretUp,
  CaretDown,
  CaretRight,
  ChatsCircle,
  Check,
  CircleNotch,
  Clock,
  Desktop,
  DownloadSimple,
  Udostepnij,
  EnvelopeSimple,
  File as IkonaZwyklegoPliku,
  FilePdf,
  FileText,
  FileXls,
  Folder,
  FolderOpen,
  FolderPlus,
  Gauge,
  GearSix,
  HardDrives,
  Telefon,
  Globus,
  Iskry,
  Kalendarz,
  KawalekEkranu,
  Kropki,
  Ksiezyc,
  List,
  Lock,
  MagnifyingGlass,
  NotePencil,
  Osoba,
  Paperclip,
  Kopiuj,
  PencilSimple,
  Pin,
  PinOff,
  Plus,
  Pomoc,
  Rozdzka,
  SidebarSimple,
  Slonce,
  Teleskop,
  UserPlus,
  UsersThree,
  Dzwonek,
  DzwonekCisza,
  Nieprzeczytane,
  W_dol,
  Wyloguj,
  X,
  Trash,
  Klucz,
  Stop,
  Mikrofon,
  Przywroc,
  SunHorizon,
  Obraz,
  Oko,
  Paleta,
  Receipt,
  ListaKrokow,
  ChartBar,
} from '../ui/ikony';
import { TwojeZadania } from './ZapisaneZadania';
import { CoNowego, kawalekEkranu, useLiczbaNaIkonie, useProsbyAplikacji, usePrzegladarka } from './OknaKamila';
import { BrandColor, type BrandId } from '../ui/Brand';
import { Tile } from '../ui/Logo';
import { TekstKamila } from '../ui/TekstKamila';
import { KartaProjektu } from './KartaProjektu';
import { projektyZTekstu } from './podgladLogika';
import { AI_NAME, TASKS, TEAMS_GOTOWY, type Setup, type TaskId, type UstawSetup } from '../onboarding/data';
import { oknoOtwarte, tloZamyka, useLater, useOkno } from '../onboarding/parts';
import {
  KATALOG,
  KOSZTY,
  LIMIT,
  OFERTA,
  PLIKI,
  TYDZIEN,
  WYNIKI,
  ZESPOL,
  ZESPOLOWE,
  type Dostep,
  type PrzykladZlecenia,
  type Pytanie,
  type Status,
  type Wynik,
} from './dane';
import { MenuNaglowek, MenuPoz, MenuSep, Segmenty, useZamykanie } from './czesci';
import { MenuElementu } from './MenuElementu';
import { bezWiadomosci, doMiejsca, prosbaPrzed, zCalaOdpowiedzia, zWiadomoscia, plikiProsby, type PlikZRozmowy } from './menuTresci';
import { MenuKamila, MenuMojej, MenuZaznaczenia, type ModelDoWyboru, type Powiedz } from './MenuWiadomosci';
import { przestanCzytac } from './czytanieNaGlos';
import { czynnosciKomunikatora, MenuKomunikatora } from './MenuKomunikatora';
import type { ListaMenu } from './menuLogika';
import { IkonaPaska, PasekBoczny, pozPrzywroc, useUkladPaska, ZMenu, type Miejsce } from './PasekBoczny';
import { menuZadania } from './menuElementow';
import { skoczDo } from './ikonyMenu';
import { doPowiadomienia, ileNaCiebie, noweWyniki, obserwujNowe, odczytany, oznaczNowy, skonczone, zapomnijNowe } from './noweWyniki';
import { czekaNiewyslany, niewyslany, obserwujNiewyslane, wstawZdanie, zapiszNiewyslany } from './niewyslane';
import { dolozPliki, KLUCZ_KOLEJKI, kolejkiDoZapisu, kolejkiZZapisu, plikiZPowrotem } from './wezZPowrotem';
import { doZwiniecia, MAX_WIADOMOSC, MAX_ZADANIE, plikZTekstu } from './dlugiTekst';
import { MAX_PLIKOW, nazwaWklejonego, plikiZPrzeniesienia, wklejonePliki } from './plikiDoPola';
import { sluchajPlikow } from './upuszczonyPlik';
import { Miniatura } from './Miniatura';
import { KafelekFormularza } from './Formularz';
import { zFormularzami } from './formularzLogika';
import { bezTresci, doBiblioteki, folderFiltra, type PlikZlecenia, toObraz, wyslijPliki, zUwagami } from './plikiZlecenia';
import { Kontekst, useKamil, WYSILEK, type KamilCtx, type PlikBiblioteki, type Wysilek } from './kontekst';
import {
  DodajKonto,
  DOSTAWCA,
  IkonaKonta,
  naZywo,
  PREFS_START,
  UstawieniaNav,
  UstawieniaStrona,
  type Dostawca,
  type KontoAI,
  type Prefs,
  type StronaUst,
  type UstCtx,
} from './Ustawienia';
import { KlopotKonta } from './KlopotKonta';
import { Rozlaczone } from './Rozlaczone';
import { miejsceNaprawy, zacznijNaprawe } from './naprawy';
import { klopotKonta, kolejkaWyboru, kontoOkna, idWybranego } from './wyborKonta';
import { kontaNaStart, napisModelu, pytajONazwe, trzebaPolaczyc } from './pierwszeKonto';
import { PierwszeKonto } from '../onboarding/PierwszeKonto';
import { TytulKont } from '../onboarding/KafelkiAi';
import { idKonta, kiedyOdnowi, nazwaProgramu, nazwaWysilku, okno, opisLimitu, ustalWybor, wczytajKonta, wczytajLimity, zapamietajKonto, zapamietajWybory, zapamietaneKonto, zapamietaneWybory, type WyborModelu } from './kontaAi';
import { NOWA_KARTA } from './nowaKarta';
import { apiAi, BladApi, MODEL_PLANU, wAplikacji, wOknie, type ApiAi, type WyborPracy, type CzyjeSlowa, type ModelAi, type PlikNaDysku, type PodlaczonaAplikacja, type UsunietyPlik, type SzkicApi, type ProsbaApi, type PrzebiegZlecenia, type WynikZlecenia, type ZapamietaneApi } from '../onboarding/apiAi';
import { KafelekPolacz } from './KafelekPolacz';
import { zProsba } from './polaczWRozmowie';
import { mozeWznowic, stanUruchomienia, stanZlecenia, type StanZlecenia } from './stanZlecenia';
import { KafelekProsby } from './Przejmij';
import { PokazKamilowi } from './PokazKamilowi';
import { usePolaczenia } from './usePolaczenia';
import { EkranZOdpowiedzi, ZdanieZEkranem } from './OtworzEkran';
import { usePlikZKomputera } from './plikZKomputera';
import { ZalogujPoczte } from './ZalogujPoczte';
import { WIADOMOSC_PO_GOTOWE } from './przejecieLogika';
import { ZadanieSamo } from './ZadanieSamo';
import { bezZabieraniaFokusu, dyktowanieDostepne, naDyktowaniePoza, PasekDyktowania, useDyktowanie, UwagaDyktowania, type WynikPoza } from './Dyktowanie';
import { dolacz as dolaczTekst, wstawTekst } from './dyktowanieLogika';
import { CzekaNaDecyzje, KartaSzkicu, ZgodaKontekst, odswiezSzkice, useCzekajaceSzkice, useKartyWAplikacji, useOdswiezanieSzkicow, zapiszSzkice, type Poprawka } from './Zgoda';
import { adresPolaczenia } from '../onboarding/serwery';
import { paraSerwera } from '../onboarding/serweryApi';
import { KLUCZ_ZLECEN_TELEFONU, pilot, pilotAktywny, przejmieszStad, serwerWlasciciela, tekstPostepu, TEKST_ETAPU, type EtapZlecenia, type PostepZlecenia, type StanPilota, type WyborNaKomputerze } from '../onboarding/telefon';
import { OknoTelefonu, PasekPilota } from './PolaczTelefon';
import DodajTelefon from '../konto/DodajTelefon';
import { useLaczenie } from '../konto/laczenie';
import KartaZmiany from '../konto/KartaZmiany';
import { EkranLaczeniaNad, OknaLaczenia, useEkranLaczenia } from '../konto/OknaLaczenia';
import { KamilNaStarcie } from '../maskotka/KamilNaStarcie';
import { kolorPaska } from '../onboarding/telefonEkran';
import { ustawKolorPaska } from '../onboarding/telefonPwa';
import { powiedzOknu, tloAplikacji } from './tloOkna';
import { wlaczoneUmiejetnosci } from './Umiejetnosci';
import { MenuSpecjalistow, useProwadzi, ZnaczekProwadzi } from './SpecjalistaPola';
import { czySpecjalista, doSpecjalisty, idSpecjalisty, wybranySpecjalista } from './specjalistaWybor';
import { dokladnoscZalecana, limitZnany, modelDoZlecenia, modelZalecany, napisWysilku, nazwaUmiejetnosci, umiejetnoscZNazwy, NARZEDZIA_PLUSA, tekstZUmiejetnosci, zNarzedziami } from './drobiazgi';
import { KOM, Komunikator, type KomId, type StanKom } from './Komunikatory';
import { polaczenie, type Polaczenie } from './stanKomunikatora';
import { coObserwuje } from './obserwuj';
import { PROPOZYCJE } from './Propozycje';
import { ileWczesniej } from './przedSpotkaniem';
import { KIEDY, nazwaZadania, NOWE_OBSERWOWANIE, PanelRutyn, RutynaWidok, stoiNaZywo, zApi, type Rutyna, type ZmianaPlikow } from './Zaplanowane';
import { KolumnaPaneli, Panele, usePanele } from './Panele';
import { PANEL_Z_LINKU } from './panelZLinku';
import { IkonaRodzaju, PanelPlikow, PlikiWidok, rozmiar, UsunieteWidok, WyborPliku, type FiltrPlikow } from './Pliki';
import { PodgladPliku, type PlikDoPodgladu } from './PodgladPliku';
import { poUsunieciu, pytanieUsuniecia } from './zadanieProgramu';
import { ZapytajOFragment } from './ZapytajOFragment';
import { KopiujOdpowiedz, useCzystaKopia } from './KopiujOdpowiedz';
import { ZapiszOdpowiedz } from './ZapiszOdpowiedz';
import { ProgramyWTle } from './ProgramyWTle';
import { PrzerwaneZlecenia } from './PrzerwaneZlecenia';
import { Szukaj } from './Szukaj';
import { EkranSerwera, nazwaWejscia, PodpowiedzSerwera, SerwerPodReka, useNakladkaSerwera, useWejscieSerwera, WejscieSerwera } from './SerwerPodReka';
import { otworzZnajdz, Znajdz } from './Znajdz';
import { mozeDokonczyc, msgZPilota, odtworz, ROZMOWY_USUNIETE, szkiceWWatkach } from './historiaRozmow';
import type { PamiecSynchronizacji, SynchronizacjaRozmow } from './synchronizacjaRozmow';
import { corazMniej } from '../onboarding/pamiecKomputera';
import { ROZMOWY_NA_TELEFONIE, useWspolneRozmowy } from './wspolneRozmowy';
import { usePoDecyzji } from './usePoDecyzji';
import { IKONA_WIEDZY, stronaWiedzy, WIEDZA_NAV, WiedzaNav, WiedzaStrona, type StronaWiedzy } from './Wiedza';
import { CoDalej, zapamietajDoCoDalej, zapomnijCoDalej } from './CoDalej';
import { useMiejsceCzytania } from './miejsceCzytania';
import { useRozwinDlaSzukania, useSzukaneWRozmowie, ZWINIETY, type Szukane } from './szukaneWRozmowie';
import { bezStaregoDzis, opisSkad } from './skadZlecenie';
import { wezPierwsze } from './pierwszeZadanie';
import { ILE_ZADAN, zadaniaNaStart, type IdZadania } from './zadaniaStart';
import { T, jezyk } from '../i18n';
import { czynnosc, krokiPracy, liniePracy, tekstCzynnosci, type Czynnosc } from './czynnosci';
import { zKrokiem } from './krokNaZywo';
import { skrot } from '../ui/klawiatura';
import { trescBledu } from '../onboarding/bledyApi';
import './app.css';
import './telefon.css';

/* ---------- model zleceń ---------- */

/** Plik dołączony do wiadomości: nazwa i rozmiar w bajtach. */
type Plik = PlikZlecenia;
/** Wiadomość czekająca, aż Kamil skończy bieżącą pracę. */
type Kolejka = { tekst: string; pliki?: Plik[]; narzedzia?: string[] };
type Odpowiedz = { opcja: number; tekst: string };
type StanBledu = 'czeka' | 'trwa' | 'ok' | 'pominiete';

type Msg =
  | { id: number; kto: 'ty'; tekst: string; pliki?: Plik[]; /** Narzędzia wybrane w „+” (Sieć, Głębokie badanie…). */ narzedzia?: string[] }
  | { id: number; kto: 'kamil'; tekst: string; rutyna?: { id: string; kiedy: string }; plik?: { nazwa: string; rodzaj: string }; polacz?: string; /** Zlecenie o maile bez podłączonej skrzynki: przycisk „Połącz Gmail / Outlook” (true) albo, z przeglądarką Kamila, „Zaloguj się do Gmaila / Outlooka” ({ zadanie }). */ poczta?: boolean | { zadanie: string }; /** Szkice do zgody (karty Zatwierdź / Odrzuć / Popraw pod odpowiedzią). */ szkice?: number[]; /** Gotowe pliki Kamila na tym komputerze (kafelek „Pobierz” / „Pokaż w folderze”). */ pliki?: PlikNaDysku[]; /** Co Kamil zapamiętał w tym zleceniu („cofniete”: już cofnięte). */ pamiec?: (Omit<ZapamietaneApi, 'zakres'> & { zakres: ZapamietaneApi['zakres'] | 'cofniete'; przeniesiony?: boolean })[]; /** Kamil prosi o pomoc na stronie: kafelek „Przejmij przeglądarkę”. */ prosby?: ProsbaApi[]; /** Kamil prosi o kilka rzeczy naraz: formularz pod odpowiedzią. */ formularze?: string[]; /** Jak pracował Kamil: kroki, czas, model (zwijane pod odpowiedzią). */ przebieg?: PrzebiegZlecenia & { zatrzymane?: boolean }; /** Praca urwała się albo nie wyszła: przycisk „Dokończ” pod wiadomością. */ dokoncz?: boolean; /** Zabrakło połączonego konta AI: od kiedy prośba czeka (sekundy epoki). Po połączeniu Kamil sam ją kończy. */ czekaNaKonto?: number; /** Zadania, które Kamil robi od teraz sam: „Zmień” i „Zatrzymaj”. */ zadania?: number[] }
  | { id: number; kto: 'pracuje'; tekst: string; /** Kroki, które Kamil zgłosił po drodze (okno aplikacji). */ kroki?: string[]; /** Zadanie bez pytania, które właśnie ruszyło: „Zatrzymaj” działa w połowie pracy. */ zadania?: number[]; /** Formularze, na które można odpisać, zanim Kamil skończy. */ formularze?: string[] }
  | { id: number; kto: 'osoba'; autor: string; tekst: string }
  | { id: number; kto: 'blad'; stan: StanBledu };

type Kanal = 'slack' | 'teams' | 'telegram' | 'discord' | 'aplikacja' | 'rutyna';

/** Rozmowa w wątku (Ty i Kamil) jako historia dla Kamila. Po `id` komputer pomija to, co usunięto już po wysłaniu z telefonu. */
const historiaWatku = (z?: { msgs: Msg[] }) =>
  (z?.msgs ?? []).flatMap((m) => ((m.kto === 'ty' || m.kto === 'kamil') && m.tekst ? [{ id: m.id, kto: m.kto, tekst: String(m.tekst) }] : []));

interface Zlecenie {
  id: string;
  /** „Rozgałęź stąd”: z której rozmowy jest ta kopia. Serwer przenosi z niej, które słowa napisała osoba. */
  kopiaZ?: string;
  tytul: string;
  /** Skąd przyszło: kanał i opis („#sprzedaz · Ania, wczoraj 15:20”). */
  kanal: Kanal;
  skad: string;
  /** Chwila powstania (ms), gdy podpis kończy się dniem. Dzień liczy `opisSkad`. */
  powstalo?: number;
  status: Status;
  /** Kto widzi. Domyślnie tylko autor. */
  dostep: Dostep;
  /** Osoby w zleceniu: 'ty' albo id z ZESPOL. */
  osoby: string[];
  wlasciciel: string;
  /** Propozycja przekazania czeka na tę osobę. */
  oferta?: string;
  /** Ile tygodniowego limitu AI zużyło zlecenie, w procentach. */
  zuzycie?: number;
  msgs: Msg[];
  /** Numery wiadomości usuniętych przez człowieka (bez treści). */
  usuniete?: number[];
  /** Zlecenie z pierwszego zadania onboardingu: wynik z dane.ts i karta zgody. */
  pierwsze?: TaskId;
  /** Decyzja w karcie zgody, żeby przetrwała przełączenie zlecenia. */
  zgoda?: 'tak' | 'nie';
  /** Poprawiona treść szkicu, żeby nie ginęła przy przełączaniu zleceń. */
  szkic?: string;
  /** Niewysłany tekst w polu wpisu tego zlecenia. */
  wpis?: string;
  /** Odpowiedź na pytanie Kamila w pierwszym zadaniu. */
  odpowiedz?: Odpowiedz;
  /** Czy zostaje to, co Kamil zapamiętał po odpowiedzi. */
  pamiec?: boolean;
  /** Co blokuje zlecenie, do listy „Czeka na Ciebie”. */
  uwaga?: string;
  kolejka?: Kolejka[];
  /** Przypięte na górze listy. */
  przypiete?: boolean;
  /** Bez dźwięku i powiadomień z tej rozmowy (menu rozmowy); znak nowego wyniku zostaje. */
  wyciszone?: boolean;
  /** Projekt (folder) w panelu. */
  projekt?: string;
  /** Schowane z listy, nadal w wyszukiwarce. */
  archiwum?: boolean;
  /** Telefon jako pilot: zlecenie wysłane do komputera, wynik jeszcze nie wrócił (id wiadomości w przekaźniku). */
  pilot?: string;
}

/** Konto, model i poziom „Thinking” wybrane na tym komputerze (jeden wybór dla wszystkich okien, Slacka, Teams i telefonu). */
const wyborNaKomputerze = kolejkaWyboru({ czytaj: apiAi.wybrane, zapisz: apiAi.wybor });
const polaczoneKonto = (k: KontoAI) => k.plan !== T.konta.polaczPonownie;

/** Prawdziwy Kamil: okno aplikacji na komputerze albo telefon sparowany z nią (bez przykładowych zleceń). */
/** Początek nazwy pliku, w którym jest całość bardzo długiej odpowiedzi (wykonawca.py): w rozmowie jest wtedy tylko jej początek. */
const PLIK_CALOSCI = 'Cała odpowiedź'; // i18n-pomin: nazwa pliku z serwera, nie tekst dla człowieka
const prawdziwyKamil = () => wAplikacji() || pilotAktywny();

/** Telefon-pilot pamięta najnowsze rozmowy (są od razu, także bez połączenia) i to, które ich wersje zna już komputer.
 *  Jedno i drugie w jednym wpisie: zapisane osobno mogłyby się rozjechać, a zmiana bez zasięgu by przepadła. */
type PamiecTelefonu = { watki: Zlecenie[]; pamiec: PamiecSynchronizacji | null };
function pamiecTelefonu(): PamiecTelefonu {
  try {
    const v = JSON.parse(localStorage.getItem(KLUCZ_ZLECEN_TELEFONU) || '[]');
    // Sama lista: zapis sprzed wspólnych rozmów z komputerem.
    return Array.isArray(v) ? { watki: v as Zlecenie[], pamiec: null } : { watki: Array.isArray(v?.watki) ? v.watki : [], pamiec: v?.pamiec ?? null };
  } catch {
    return { watki: [], pamiec: null };
  }
}
/** Pamięć przeglądarki jest mała: gdy się nie mieści, zostaje połowa najnowszych i tak dalej, ale zawsze to, czego
 *  komputer jeszcze nie ma (pamiecKomputera.ts). */
function zapamietajNaTelefonie(watki: Zlecenie[], sync: SynchronizacjaRozmow<Zlecenie>) {
  for (const w of corazMniej(watki, ROZMOWY_NA_TELEFONIE, (z) => sync.niepotwierdzona(z))) {
    try {
      localStorage.setItem(KLUCZ_ZLECEN_TELEFONU, JSON.stringify({ watki: w, pamiec: sync.pamiec(w) }));
      return;
    } catch {
      /* pełna albo zablokowana */
    }
  }
}

/** Te same pory co w formularzu rutyny, żeby „Powtarzaj” i Zaplanowane mówiły jednym językiem. */
const POWTORZ = KIEDY;

const ta = T.aplikacja;
const TU = T.pliki.usuwanie;
const TZ = T.pliki.zachowywanie;
const TF = T.pliki.foldery;

const STATUS_TXT: Record<StanZlecenia, string> = { ...ta.status, zatrzymane: ta.watek.zatrzymane };

const DOSTEP: Record<Dostep, { nazwa: string; opis?: string }> = ta.dostep;

const osoba = (id: string, s: Setup) => (id === 'ty' ? s.imie || ta.ty : ZESPOL.find((o) => o.id === id)?.krotko ?? id);
const pelne = (id: string, s: Setup) => (id === 'ty' ? s.imie || ta.ty : ZESPOL.find((o) => o.id === id)?.imie ?? id);

/** Imię z profilu na tym komputerze (Ustawienia › Konto), wczytane raz na całą aplikację; puste, gdy go nie ma. */
let imieZKonta: Promise<string> | null = null;

/** Twoje imię: z ustawień aplikacji, a gdy go tam nie ma, z profilu na komputerze. Puste, gdy nikt go nie podał. */
function useTwojeImie(s: Setup): string {
  const [zKonta, setZKonta] = useState('');
  useEffect(() => {
    if (s.imie.trim() || !prawdziwyKamil()) return;
    imieZKonta ??= apiAi.konto().then(
      (k) => k.imie.trim(),
      () => {
        imieZKonta = null; // komputer nie odpowiedział: zapytamy przy następnym razie
        return '';
      },
    );
    let trwa = true;
    void imieZKonta.then((v) => trwa && setZKonta(v));
    return () => {
      trwa = false;
    };
  }, [s.imie]);
  return s.imie.trim() || zKonta;
}

/** Kółko z inicjałem osoby. Ty bez podanego imienia: ikona osoby, nie „T” od „Ty”. */
function Awatar({ id, s, size = 24 }: { id: string; s: Setup; size?: number }) {
  const imie = useTwojeImie(s);
  return (
    <span className="ka-av" style={{ width: size, height: size, fontSize: size * 0.46 }} aria-hidden="true">
      {id !== 'ty' ? osoba(id, s).slice(0, 1) : imie ? imie.slice(0, 1).toUpperCase() : <Osoba size={Math.round(size * 0.56)} />}
    </span>
  );
}

function KanalIkona({ k, size = 14 }: { k: Kanal; size?: number }) {
  if (k === 'slack' || k === 'teams' || k === 'telegram' || k === 'discord') return <BrandColor id={k} size={size} />;
  if (k === 'rutyna') return <ArrowsClockwise size={size} />;
  return <Tile size={size} />;
}

/** 1 osoba, 2 osoby, 5 osób. */
function osobyTxt(n: number) {
  return ta.osoby(n);
}

/** Przykładowe zlecenie zespołu jako zlecenie w aplikacji; Slack albo Teams zależnie od onboardingu. */
function zPrzykladu(p: PrzykladZlecenia, s: Setup, dolaczam = false): Zlecenie {
  const kanal: Kanal = p.kanal === 'aplikacja' ? 'aplikacja' : s.chat === 'teams' ? 'teams' : 'slack';
  return {
    id: p.id,
    tytul: p.tytul,
    kanal,
    // W Teams kanały nie mają „#” w nazwie.
    skad: ta.zPrzykladu(osoba(p.wlasciciel, s), kanal === 'aplikacja' ? null : p.gdzie, kanal === 'teams', p.kiedy),
    status: p.status,
    dostep: p.dostep,
    osoby: dolaczam ? [...p.osoby, 'ty'] : p.osoby,
    wlasciciel: p.wlasciciel,
    zuzycie: p.zuzycie,
    msgs: p.wiadomosci.map((w) =>
      w.autor === 'kamil' ? { id: msgId(), kto: 'kamil' as const, tekst: w.tekst, plik: w.plik } : { id: msgId(), kto: 'osoba' as const, autor: w.autor, tekst: w.tekst.replace(/^Ola,/, `${s.imie || 'Ola'},`) },
    ),
  };
}

function StatusIkona({ status, mnie = true, cicho }: { status: StanZlecenia; /** false: czeka na kogoś innego z zespołu */ mnie?: boolean; /** obok jest widoczny napis stanu, więc bez tekstu dla czytnika */ cicho?: boolean }) {
  if (status === 'w-toku')
    return (
      <>
        <CircleNotch size={16} className="ka-spin" aria-hidden="true" />
        {!cicho && <span className="ka-sr">{ta.sr.pracuje}</span>}
      </>
    );
  if (status === 'czeka')
    return (
      <>
        <i className={`ka-dot${mnie ? '' : ' is-inni'}`} aria-hidden="true" />
        {!cicho && <span className="ka-sr">{mnie ? ta.sr.mnie : ta.sr.decyzja}</span>}
      </>
    );
  if (status === 'zatrzymane')
    return (
      <>
        <Stop size={14} weight="fill" className="ka-stop-icon" aria-hidden="true" />
        {!cicho && <span className="ka-sr">{ta.sr.zatrzymane}</span>}
      </>
    );
  return (
    <>
      <Check size={16} className="ka-done-icon" aria-hidden="true" />
      {!cicho && <span className="ka-sr">{ta.sr.gotowe}</span>}
    </>
  );
}

/** Kamil pracuje na zlecenie z innego urządzenia, a pierwszego kroku jeszcze nie znamy. */
const pracujeBezKroku = () => (pilotAktywny() ? ta.pracujeNaKomputerze : ta.czytam);
/** Zdanie Kamila i jego bieżąca czynność w miejscu „Kamil pracuje…”. */
const coRobi = (tekst: string, teraz?: Czynnosc) => liniePracy(tekst, teraz ? tekstCzynnosci(teraz, jezyk) : '', [pracujeBezKroku(), ta.czytam, ta.czytamPliki, ta.pracujeNaKomputerze]);

/** Podpis Kamila nad jego odpowiedzią: pracownik, nie model. */
function Kamil() {
  return (
    <div className="ka-who">
      <Tile size={22} />
      <b>Kamil</b>
    </div>
  );
}

// Od czasu, żeby po ponownym otwarciu id się nie powtórzyły, i z losową końcówką, żeby okno i telefon nie dały tego samego.
let nextId = Date.now() * 1000 + Math.floor(Math.random() * 1000);
const msgId = () => nextId++;

const ODP_PODGLAD = ta.odpPodglad;

function startRutyny(s: Setup): Rutyna[] {
  const task = TASKS.find((t) => t.id === s.task);
  if (!task) return [];
  return [
    { id: task.id, nazwa: task.name, opis: task.what, kiedy: task.when[0].toUpperCase() + task.when.slice(1), on: true, ikona: task.id, gdzie: s.chatOk ? 'dm' : 'aplikacja', zlecenieId: 'pierwsze' },
    { id: KOSZTY.id, nazwa: KOSZTY.tytul, opis: KOSZTY.opis, kiedy: KOSZTY.kiedy, on: true, gdzie: s.chatOk ? 'dm' : 'aplikacja' },
  ];
}

function poczatek(s: Setup): Zlecenie[] {
  // Prawdziwa aplikacja na komputer (i telefon z nią sparowany): bez zleceń przykładowych, tylko to, co człowiek zleci.
  if (pilotAktywny()) return pamiecTelefonu().watki;
  if (wAplikacji()) return [];
  const task = TASKS.find((t) => t.id === s.task);
  if (!task) return [];
  const pierwsze: Zlecenie = {
    id: 'pierwsze',
    tytul: task.name,
    kanal: 'rutyna',
    skad: ta.staleZadanieKiedy(task.when),
    status: 'w-toku',
    dostep: 'ja',
    osoby: ['ty'],
    wlasciciel: 'ty',
    zuzycie: 2,
    msgs: [],
    pierwsze: task.id,
  };
  const koszty: Zlecenie = {
    id: KOSZTY.id,
    tytul: KOSZTY.tytul,
    kanal: 'rutyna',
    skad: KOSZTY.skad,
    status: 'czeka',
    dostep: 'ja',
    osoby: ['ty'],
    wlasciciel: 'ty',
    zuzycie: KOSZTY.zuzycie,
    uwaga: KOSZTY.blad.tytul,
    projekt: 'p-koszty',
    msgs: [{ id: msgId(), kto: 'blad', stan: 'czeka' }],
  };
  return [pierwsze, koszty, zPrzykladu(OFERTA, s)];
}

/** Zapis pracy do rozmowy. Zatrzymane, zanim Kamil zaczął, nie ma kroków, ale nadal jest zatrzymane. */
function przebiegWyniku(w: WynikZlecenia): (PrzebiegZlecenia & { zatrzymane?: boolean }) | undefined {
  if (!w.przebieg && !w.zatrzymane) return undefined;
  return { ...(w.przebieg ?? { kroki: [], sekundy: 0, model: null, wysilek: null }), zatrzymane: w.zatrzymane };
}

/** Zlecenie czeka na człowieka: pytanie, zgoda albo zerwane połączenie. */
function czekaNaCzlowieka(z: Zlecenie): boolean {
  if (z.msgs.some((m) => m.kto === 'blad' && m.stan === 'czeka')) return true;
  if (!z.pierwsze) return false;
  const w = WYNIKI[z.pierwsze];
  return (!!w.pytanie && !z.odpowiedz) || (!!w.zgoda && z.zgoda === undefined);
}

/** Czeka na Twoją decyzję: Twoje zlecenie albo cudze, w którym to Ty masz coś zrobić (nie np. Marek). */
function czekaNaMnie(z: Zlecenie): boolean {
  return z.status === 'czeka' && !z.archiwum && z.osoby.includes('ty') && (z.wlasciciel === 'ty' || czekaNaCzlowieka(z));
}

/**
 * Powiadomienie systemowe: w aplikacji na komputerze przez okno, w przeglądarce, gdy wolno. Kliknięcie otwiera tę
 * rozmowę (w aplikacji prośba wraca przez `useProsbyAplikacji`, w przeglądarce od razu przez `otworz`).
 */
function powiadom(tytul: string, tekst: string, zlecenie: string, otworz: (id: string) => void) {
  const okno = (window as unknown as { openkamil?: { powiadom?: (t: string, b: string, z?: string) => void } }).openkamil;
  const krotko = doPowiadomienia(tekst);
  if (okno?.powiadom) return okno.powiadom(tytul, krotko, zlecenie);
  if (!('Notification' in window) || Notification.permission !== 'granted') return;
  const n = new Notification(tytul, { body: krotko });
  n.onclick = () => {
    window.focus();
    otworz(zlecenie);
    n.close();
  };
}

/** Dwa ciche tony (jak powiadomienie), bez pliku dźwiękowego. Przeglądarka może je zablokować przed pierwszym kliknięciem. */
function sygnal() {
  try {
    const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!Ctx) return;
    const ac = new Ctx();
    [660, 880].forEach((hz, i) => {
      const o = ac.createOscillator();
      const g = ac.createGain();
      const t = ac.currentTime + i * 0.12;
      o.frequency.value = hz;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.08, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.25);
      o.connect(g).connect(ac.destination);
      o.start(t);
      o.stop(t + 0.26);
    });
    window.setTimeout(() => void ac.close(), 800);
  } catch {
    /* bez dźwięku */
  }
}

/** „1 źródło”, „2 źródła”, „5 źródeł”, „22 źródła”. */
function zrodlaTxt(n: number): string {
  return ta.zrodla(n);
}

/** Tytuł z wiadomości: pierwsza linia, przycięta do pełnego słowa. */
function tytulZ(tekst: string, max = 60): string {
  const linia = tekst.trim().split('\n')[0].trim();
  if (linia.length <= max) return linia;
  const cut = linia.slice(0, max - 1);
  const spacja = cut.lastIndexOf(' ');
  return `${(spacja > max * 0.6 ? cut.slice(0, spacja) : cut).trimEnd()}…`;
}

/* ---------- aplikacja ---------- */

/** Sekcje w kolumnie ikon. Każda ma swój panel; lista zleceń jest tylko w „Zleceniach”. */
type Sekcja = 'zlecenia' | 'zaplanowane' | 'panele' | 'pliki' | 'wiedza' | 'komunikator' | 'ustawienia';
interface Projekt {
  id: string;
  nazwa: string;
  otwarty: boolean;
}

const SEKCJE: { id: Exclude<Sekcja, 'komunikator' | 'ustawienia'>; nazwa: string; ikona: ReactNode }[] = [
  { id: 'zlecenia', nazwa: ta.sekcje.zlecenia, ikona: <ChatsCircle size={20} /> },
  { id: 'zaplanowane', nazwa: ta.sekcje.zaplanowane, ikona: <Kalendarz size={20} /> },
  { id: 'panele', nazwa: ta.sekcje.panele, ikona: <ChartBar size={20} /> },
  { id: 'pliki', nazwa: ta.sekcje.pliki, ikona: <Biblioteka size={20} /> },
  { id: 'wiedza', nazwa: ta.sekcje.wiedza, ikona: IKONA_WIEDZY },
];
/** ⌘1–⌘5 mają stałe miejsca, także gdy ktoś przestawi albo ukryje ikony na pasku (lista w Ustawienia › Ogólne › Skróty klawiszowe). */
const SKROTY_SEKCJI: Record<string, Sekcja> = { '1': 'zlecenia', '2': 'zaplanowane', '3': 'pliki', '4': 'wiedza', '5': 'ustawienia' };
const TYTUL: Record<Sekcja, string> = { zlecenia: 'OpenKamil', zaplanowane: ta.sekcje.zaplanowane, panele: ta.sekcje.panele, pliki: ta.sekcje.pliki, wiedza: ta.sekcje.wiedza, komunikator: ta.sekcje.komunikator, ustawienia: ta.sekcje.ustawienia };

const PANEL_MIN = 220;
const PANEL_MAX = 420;
const PANEL_START = 260;

/** Zapis w przeglądarce. Gdy magazyn jest zablokowany (tryb prywatny, polityka firmy), aplikacja działa dalej bez zapisu. */
function zapisz(klucz: string, wartosc: string) {
  try {
    localStorage.setItem(klucz, wartosc);
  } catch {
    /* bez zapisu */
  }
}

/** Wczytuje zapis i łączy go z domyślnymi wartościami także o jeden poziom głębiej (np. nowe przełączniki w powiadomieniach). */
/** Telefon-pilot zaczyna z motywem jak w systemie (ciemny wieczorem) i Enterem jako nową linią, jak w aplikacjach
 *  na telefon: wysyła się strzałką, a dyktowanie z klawiatury nie wyśle zlecenia w połowie. */
const prefsNaStart = (): Prefs => (pilotAktywny() && !wOknie() ? { ...PREFS_START, motyw: 'system', enter: false } : PREFS_START);

function wczytaj<T extends object>(klucz: string, start: T): T {
  try {
    const v = localStorage.getItem(klucz);
    if (!v) return start;
    const z = JSON.parse(v) as Record<string, unknown>;
    const out: Record<string, unknown> = { ...(start as unknown as Record<string, unknown>) };
    for (const [k, w] of Object.entries(z)) {
      const d = (start as unknown as Record<string, unknown>)[k];
      out[k] = d && typeof d === 'object' && !Array.isArray(d) && w && typeof w === 'object' && !Array.isArray(w) ? { ...d, ...w } : w;
    }
    return out as T;
  } catch {
    return start;
  }
}

const DOSTAWCA_Z_AI = (ai: Setup['ai']): Dostawca => (ai && ai in DOSTAWCA ? ai : 'claude');

/** Ekran, od którego aplikacja startuje (np. „Zaproś zespół” na końcu konfiguracji otwiera Ustawienia › Zespół). */
export type StartAplikacji = { sekcja: 'ustawienia'; strona: StronaUst };

export default function Aplikacja({ s, set, start }: { s: Setup; set: UstawSetup; start?: StartAplikacji }) {
  // Start na dawnej stronie Ustawień, która jest dziś w Wiedzy (np. pamięć), otwiera Wiedzę.
  const [sekcja, setSekcja] = useState<Sekcja>(PANEL_Z_LINKU ? 'panele' : start && stronaWiedzy(start.strona) ? 'wiedza' : (start?.sekcja ?? 'zlecenia'));
  const [glowny, setGlowny] = useState<'watek' | 'zespol' | 'uzycie'>('watek');
  const [strona, setStrona] = useState<StronaUst>(start?.strona ?? 'ogolne');
  const [stronaW, setStronaW] = useState<StronaWiedzy>((start && stronaWiedzy(start.strona)) || 'pamiec');
  const [listaW, setListaW] = useState<number | null>(null); // lista otwarta z odnośnika; zwykłe wejście do Wiedzy pokazuje spis
  const [kom, setKom] = useState<KomId>(s.chat ?? 'slack');
  const [komStan, setKomStan] = useState<Record<KomId, StanKom>>(() => ({
    slack: { polaczony: s.chat === 'slack' && s.chatOk, watek: true, wzmianka: true, reakcja: true },
    teams: { polaczony: s.chat === 'teams' && s.chatOk, watek: true, wzmianka: true, reakcja: true },
    telegram: { polaczony: false, watek: true, wzmianka: true, reakcja: true },
    discord: { polaczony: false, watek: true, wzmianka: true, reakcja: true },
  }));
  useEffect(() => {
    if (sekcja !== 'wiedza') setListaW(null);
  }, [sekcja]);
  // Prawdziwy stan komunikatorów od razu po wejściu i po powrocie do okna, żeby znaczki w pasku się zgadzały.
  useEffect(() => {
    const naSerwerze = pilotAktywny() && paraSerwera() !== null; // stamtąd wolno pytać tylko o Slacka i Teams
    if (!wAplikacji() && !naSerwerze) return;
    let zyje = true;
    const zapisz = (id: KomId, { polaczony, problem }: Polaczenie) => {
      if (!zyje) return;
      setKomStan((x) => (x[id].polaczony === polaczony && (x[id].problem ?? null) === problem ? x : { ...x, [id]: { ...x[id], polaczony, problem } }));
    };
    const sprawdz = () => {
      apiAi.slack().then((st) => zapisz('slack', polaczenie.slack(st))).catch(() => {});
      apiAi.teams().then((st) => zapisz('teams', polaczenie.teams(st))).catch(() => {});
      apiAi.telegram().then((st) => zapisz('telegram', polaczenie.telegram(st))).catch(() => {});
      apiAi.discord().then((st) => zapisz('discord', polaczenie.discord(st))).catch(() => {});
    };
    sprawdz();
    window.addEventListener('focus', sprawdz);
    const zegar = window.setInterval(sprawdz, 60_000); // zielony znaczek ma gasnąć, gdy wiadomości przestają tu docierać
    return () => {
      zyje = false;
      window.removeEventListener('focus', sprawdz);
      window.clearInterval(zegar);
    };
  }, []);
  const [zapisane, setZlecenia] = useState<Zlecenie[]>(() => {
    oddajKolejki();
    return poczatek(s);
  });
  // Decyzja w karcie, skądkolwiek przyszła, zdejmuje „Czeka na Ciebie”.
  const zlecenia = usePoDecyzji(zapisane);
  // Zaraz po konfiguracji widać pierwsze zadanie. Przy kolejnych wejściach decyduje ustawienie „Na start otwieraj”.
  const [aktywne, setAktywne] = useState<string | null>(() => {
    let pokazane = false;
    try {
      pokazane = sessionStorage.getItem('ok-pierwsze-pokazane') === '1';
    } catch {
      /* bez zapisu */
    }
    if (!pokazane && zlecenia.some((z) => z.pierwsze)) {
      try {
        sessionStorage.setItem('ok-pierwsze-pokazane', '1'); // na tę wizytę: odświeżenie strony też nie gubi wyniku
      } catch {
        /* bez zapisu */
      }
      return zlecenia.find((z) => z.pierwsze)?.id ?? null;
    }
    if (wczytaj('ok-prefs', PREFS_START).start !== 'ostatnie') return null;
    let ostatnie: string | null = null;
    try {
      ostatnie = localStorage.getItem('ok-ostatnie');
    } catch {
      /* bez zapisu */
    }
    return zlecenia.some((z) => z.id === ostatnie) ? ostatnie : (zlecenia[0]?.id ?? null);
  });
  const [boczny, setBoczny] = useState(true);
  const [szuflada, setSzuflada] = useState(false);
  const [szer, setSzer] = useState(() => {
    try {
      const v = Number(localStorage.getItem('ok-panel')) || PANEL_START;
      return Math.min(PANEL_MAX, Math.max(PANEL_MIN, v));
    } catch {
      return PANEL_START;
    }
  });
  // Przykładowe rutyny tylko w podglądzie; prawdziwy Kamil pokazuje tylko te, które naprawdę zapisano.
  const [rutyny, setRutyny] = useState<Rutyna[]>(() => (prawdziwyKamil() ? [] : startRutyny(s)));
  const [rutynaId, setRutynaId] = useState<string | null>(null);
  /** „Rób to regularnie” z menu odpowiedzi: formularz stałego zadania z gotową treścią, do pierwszego wyjścia z niego. */
  const [wzorZadania, setWzorZadania] = useState<{ opis: string; nazwa: string; n: number; zlecenie: string; zProsby: PlikZRozmowy[]; wczesniej: PlikZRozmowy[] } | null>(null);
  useEffect(() => {
    if (sekcja !== 'zaplanowane' || rutynaId) setWzorZadania(null);
  }, [sekcja, rutynaId]);
  const [podgladPliku, setPodgladPliku] = useState<(PlikDoPodgladu & { zlecenie?: string }) | null>(null);
  const [wybranyFiltr, setFiltrPlikow] = useState<FiltrPlikow>('wszystkie');
  // Projekt przykładowy tylko w podglądzie; prawdziwy Kamil (aplikacja, telefon) zaczyna bez niego.
  const [projekty, setProjekty] = useState<Projekt[]>(() => (prawdziwyKamil() ? [] : [{ id: 'p-koszty', nazwa: ta.projektPrzykladu, otwarty: true }]));
  const [filtr, setFiltr] = useState<'moje' | 'zespol'>('moje');
  const [okno, setOkno] = useState<string | null>(null);
  const [oknoTelefonu, setOknoTelefonu] = useState(false);
  const [stanPilota, setStanPilota] = useState<StanPilota | null>(null);
  const [projektNowego, setProjektNowego] = useState<string | null>(null);
  const [szukaj, setSzukaj] = useState(false);
  const [szukane, setSzukane] = useState<Szukane | null>(null);
  const szukajRef = useRef(false);
  useEffect(() => {
    szukajRef.current = szukaj;
  }, [szukaj]);
  const [domyslnie, setDomyslnie] = useState<Dostep>('ja');
  const [prefs, setPrefs] = useState<Prefs>(() => wczytaj('ok-prefs', prefsNaStart()));
  // Prawdziwy Kamil zaczyna bez konta (przyjdą z serwera), nigdy z udawanym „Claude · Firmowe”. Przykład tylko w podglądzie.
  const [konta, setKonta] = useState<KontoAI[]>(() =>
    kontaNaStart(prawdziwyKamil(), { id: 'k1', dostawca: DOSTAWCA_Z_AI(s.ai), nazwa: ta.kontoPrzykladu.nazwa, login: s.email || ta.kontoPrzykladu.login, plan: T.konta.subskrypcja, limit: LIMIT.tydzien }),
  );
  const [aktywneKonto, setAktywneKonto] = useState(() => (prawdziwyKamil() ? '' : 'k1'));
  const aktywneRef = useRef(aktywneKonto);
  aktywneRef.current = aktywneKonto;
  // Serwer już powiedział, jakie konta są połączone (do tej pory nie pokazujemy ekranu „Połącz swoje konto”).
  const [kontaWczytane, setKontaWczytane] = useState(false);
  // Prawdziwe konta z serwera Kamila zastępują przykładowe. Bez serwera zostaje przykładowe konto.
  const odswiezKonta = useCallback(async () => {
    if (pilotAktywny()) return; // telefon zna konta z odpowiedzi komputera (niżej)
    const zapisany = wAplikacji() ? await wyborNaKomputerze.czytaj() : undefined;
    const w = await wczytajKonta(zapisany ? idWybranego([], zapisany) : undefined);
    if (!w) return;
    setKontaWczytane(true);
    if (w.length === 0) {
      if (prawdziwyKamil()) setKonta([]);
      return;
    }
    setKonta(w);
    const teraz = kontoOkna(w, zapisany, aktywneRef.current, zapamietaneKonto(), polaczoneKonto);
    aktywneRef.current = teraz.id;
    setAktywneKonto(teraz.id);
    if (zapisany) wezWybor(teraz.id, zapisany);
    // Pierwszy wybór na tym komputerze (po instalacji albo po pierwszym koncie). Każdy następny tylko po kliknięciu człowieka.
    else if (teraz.zapisz) void zapiszWybor(teraz.id, zapamietaneWybory()[teraz.id]).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // Zużycie limitu subskrypcji z odczytu u dostawcy: po starcie, co 5 minut i po powrocie do okna (najwyżej raz na minutę).
  const ostatniLimit = useRef(0);
  const odswiezLimity = useCallback(async () => {
    if (!prawdziwyKamil() || (pilotAktywny() && !pilot.stan.umie?.includes('api')) || Date.now() - ostatniLimit.current < 60_000) return;
    ostatniLimit.current = Date.now();
    const l = await wczytajLimity();
    if (!l && pilotAktywny()) ostatniLimit.current = 0; // komputer zniknął w trakcie: następna próba od razu po jego powrocie
    if (l) setKonta((all) => all.map((k) => (l[k.id] ? { ...k, ...l[k.id] } : k)));
  }, []);
  useEffect(() => {
    void odswiezKonta().then(odswiezLimity);
    const co = setInterval(() => void odswiezLimity(), 5 * 60_000);
    const naPowrot = () => {
      if (document.visibilityState !== 'visible') return;
      void odswiezLimity();
      void odswiezWyborRef.current();
    };
    window.addEventListener('focus', naPowrot);
    document.addEventListener('visibilitychange', naPowrot);
    return () => {
      clearInterval(co);
      window.removeEventListener('focus', naPowrot);
      document.removeEventListener('visibilitychange', naPowrot);
    };
  }, [odswiezKonta, odswiezLimity]);
  useEffect(() => {
    if (aktywneKonto.includes('/')) zapamietajKonto(aktywneKonto); // tylko prawdziwe konta (przykładowe to „k1”)
  }, [aktywneKonto]);
  // Podgląd bez katalogu: domyślnie Medium, jak u prawdziwego Kamila.
  const [wysilek, setWysilek] = useState<Wysilek>('sredni');
  // Prawdziwy Kamil w aplikacji: modele i poziomy wysiłku z katalogu CLI dostawcy, wybór zapamiętany na koncie.
  const [katalogi, setKatalogi] = useState<Record<string, ModelAi[]>>({});
  const [wybory, setWybory] = useState<Record<string, WyborModelu>>(zapamietaneWybory);
  // Telefon-pilot: ten sam katalog, ale z komputera przez przekaźnik. Pusta odpowiedź (komputer śpi): spróbujemy po jego powrocie.
  const komputerPilota = stanPilota?.komputer;
  // Komputer odpowiada i umie podać ekrany aplikacji (pliki, zaplanowane, limity). Starsza aplikacja umie tylko rozmowę.
  const ekranyGotowe = komputerPilota === 'online' && !!stanPilota?.umie?.includes('api');
  useEffect(() => {
    if (!prawdziwyKamil() || !aktywneKonto.includes('/') || katalogi[aktywneKonto]) return;
    const k = konta.find((x) => x.id === aktywneKonto);
    if (!k?.kontoId) return;
    let zywy = true;
    if (pilotAktywny()) {
      if (komputerPilota !== 'online') return;
      void pilot.modele(k.dostawca as ApiAi, k.kontoId).then((m) => zywy && m.length > 0 && setKatalogi((x) => ({ ...x, [aktywneKonto]: m as ModelAi[] })));
    } else
      apiAi
        .modele(k.dostawca as ApiAi, k.kontoId)
        .then((r) => zywy && setKatalogi((x) => ({ ...x, [aktywneKonto]: r.modele })))
        .catch(() => zywy && setKatalogi((x) => ({ ...x, [aktywneKonto]: [] })));
    return () => {
      zywy = false;
    };
  }, [aktywneKonto, konta, katalogi, komputerPilota]);
  // Telefon: wybór zapamiętany w oknie aplikacji na komputerze, gdy dotyczy tego konta.
  const wyborZKomputera = (id: string): WyborModelu | undefined => {
    const w = stanPilota?.wybor;
    if (!pilotAktywny() || !w || `${w.dostawca}/${w.konto ?? 'komputer'}` !== id) return undefined;
    return { model: w.model ?? null, wysilek: w.wysilek ?? null };
  };
  const pamietajWybor = (kontoId: string, w: WyborModelu) =>
    setWybory((x) => {
      const nowe = { ...x, [kontoId]: w };
      zapamietajWybory(nowe);
      return nowe;
    });
  // Wybór z komputera pokazujemy tak, jak jest zapisany (mógł go zmienić człowiek w innym oknie).
  const wezWybor = (kontoId: string, z: WyborPracy) => pamietajWybor(kontoId, { model: z.model ?? null, wysilek: z.wysilek ?? null });
  const zapiszWybor = (kontoId: string, w?: WyborModelu) => {
    const [dostawca, konto] = kontoId.split('/');
    return wyborNaKomputerze.zapisz({ dostawca: dostawca as ApiAi, konto, model: w?.model ?? null, wysilek: w?.wysilek ?? null });
  };
  // Jedyne miejsce, w którym okno zmienia wybór na komputerze: człowiek kliknął konto, model albo poziom „Thinking”.
  const poKliknieciu = (kontoId: string, w?: WyborModelu) => {
    if (!wAplikacji() || pilotAktywny() || !kontoId.includes('/')) return;
    zapiszWybor(kontoId, w).catch((e: unknown) => {
      if (e instanceof BladApi && e.kod === 404) return; // Kamil na serwerze zespołu nie ma wyboru z komputera
      toast(ta.nieZapisanoKonta);
    });
  };
  const wybierzKonto = (id: string) => {
    setAktywneKonto(id);
    poKliknieciu(id, wybory[id]);
  };
  const ustawWybor = (kontoId: string, w: WyborModelu) => {
    // Poziom niewybrany wprost: zapisujemy ten, który okno pokazuje przy tym modelu.
    const pelny = w.model ? { ...w, wysilek: ustalWybor(katalogi[kontoId] ?? [], w)?.wysilek ?? w.wysilek } : w;
    pamietajWybor(kontoId, pelny);
    poKliknieciu(kontoId, pelny);
  };
  // Powrót do okna: w innym oknie człowiek mógł zmienić konto albo model.
  const klopot = wAplikacji() && !pilotAktywny() && kontaWczytane ? klopotKonta(konta, aktywneKonto, polaczoneKonto) : null;
  const odswiezWybor = async () => {
    if (!wAplikacji() || pilotAktywny() || !kontaWczytane) return;
    const z = await wyborNaKomputerze.czytaj();
    if (!z) return;
    const id = idWybranego(konta, z);
    if (klopot || !konta.some((k) => k.id === id)) return odswiezKonta();
    setAktywneKonto(id);
    if (wybory[id]?.model !== (z.model ?? null) || wybory[id]?.wysilek !== (z.wysilek ?? null)) wezWybor(id, z);
  };
  const odswiezWyborRef = useRef(odswiezWybor);
  odswiezWyborRef.current = odswiezWybor;
  // false: zamknięte, true: nowe konto, KontoAI: ponowne logowanie tego konta.
  const [pokazuje, setPokazuje] = useState(false);
  const [dodajKonto, setDodajKontoOkno] = useState<boolean | KontoAI>(false);
  // Kamil na serwerze: logowanie do konta AI ma własny ekran, który umie je przeprowadzić z połączonej przeglądarki.
  const setDodajKonto = (co: boolean | KontoAI) => {
    if (co && pilotAktywny() && paraSerwera()) location.assign(adresPolaczenia('ai'));
    else setDodajKontoOkno(co);
  };
  // „Połącz ponownie” przy odpowiedzi Kamila: od razu logowanie tego konta, to samo okno co w Ustawieniach › Konta AI.
  const polaczPonownieKonto = (id: string) => setDodajKonto(konta.find((k) => k.id === id) ?? true);
  // Połączenia z onboardingu to makieta: prawdziwy Kamil łączy pocztę i wiedzę w Ustawieniach, nie tutaj.
  const [aplikacje, setAplikacje] = useState<Record<string, string[]>>(() =>
    prawdziwyKamil() ? {} : Object.fromEntries(Object.entries(s.tools).filter(([id, v]) => v === 'ok' && id !== KOSZTY.blad.narzedzie).map(([id]) => [id, [s.email || ta.twojeKonto]])),
  );
  // Krótki komunikat na dole; przy usunięciu z przyciskiem „Cofnij”.
  const [komunikat, setKomunikat] = useState<{ tekst: string; cofnij?: () => void; n: number } | null>(null);
  // Stan połączenia trzymamy osobno od wiadomości w zleceniu: usunięcie zlecenia nie „naprawia” Dysku.
  const [wygasle, setWygasle] = useState(() => TASKS.some((t) => t.id === s.task));
  const [systemCiemny, setSystemCiemny] = useState(() => typeof matchMedia !== 'undefined' && matchMedia('(prefers-color-scheme: dark)').matches);
  const later = useLater();

  const ustawPrefs = useCallback((p: Partial<Prefs>) => setPrefs((x) => ({ ...x, ...p })), []);
  useEffect(() => zapisz('ok-prefs', JSON.stringify(prefs)), [prefs]);
  useEffect(() => zapisz('ok-panel', String(szer)), [szer]);
  useEffect(() => {
    if (aktywne) zapisz('ok-ostatnie', aktywne);
  }, [aktywne]);
  // Szuflada na telefonie: fokus wchodzi do niej, treść pod spodem jest wyłączona (inert), po zamknięciu fokus wraca na „Menu”.
  const nawigacja = useRef<HTMLDivElement>(null);
  const przyciskMenu = useRef<HTMLButtonElement>(null);
  const bylaSzuflada = useRef(false);
  useEffect(() => {
    if (szuflada) {
      // Szuflada jest ukryta (visibility) aż do startu animacji, więc próbujemy przez kilka klatek.
      let proby = 12;
      const sprobuj = () => {
        const el = nawigacja.current?.querySelector<HTMLElement>('.ka-rail button');
        el?.focus();
        if (document.activeElement !== el && proby-- > 0) requestAnimationFrame(sprobuj);
      };
      requestAnimationFrame(sprobuj);
    }
    else if (bylaSzuflada.current && !document.activeElement?.closest('.ka-main')) przyciskMenu.current?.focus();
    bylaSzuflada.current = szuflada;
  }, [szuflada]);

  // Okno poszerzone ponad widok telefonu: szuflada się zamyka, wraca zwykły panel.
  useEffect(() => {
    const m = matchMedia('(max-width: 768px)');
    const f = () => !m.matches && setSzuflada(false);
    m.addEventListener('change', f);
    return () => m.removeEventListener('change', f);
  }, []);

  // Motyw: jasny, ciemny albo jak system. Tło strony też, żeby przewijanie poza krawędź nie błyskało bielą.
  useEffect(() => {
    const m = matchMedia('(prefers-color-scheme: dark)');
    const f = () => setSystemCiemny(m.matches);
    m.addEventListener('change', f);
    return () => m.removeEventListener('change', f);
  }, []);
  const serwer = useNakladkaSerwera();
  const wejscieSerwera = useWejscieSerwera();
  const ekranLaczenia = useEkranLaczenia(stanPilota);
  const noweLaczenie = useLaczenie().dane !== null;
  const jakSystem = prefs.motyw === 'system';
  const ciemny = prefs.motyw === 'ciemny' || (jakSystem && systemCiemny);
  useEffect(() => {
    document.documentElement.style.colorScheme = ciemny ? 'dark' : 'light';
    ustawKolorPaska(ciemny); // pasek stanu na sparowanym telefonie
    const tlo = pilotAktywny() && !wOknie() ? kolorPaska(ciemny) : tloAplikacji(ciemny);
    document.body.style.background = tlo;
    document.documentElement.style.background = tlo;
    powiedzOknu(tlo, jakSystem);
    return () => {
      document.documentElement.style.colorScheme = '';
      document.body.style.background = '';
      document.documentElement.style.background = '';
    };
  }, [ciemny, jakSystem]);

  const toast = useCallback((tekst: string, cofnij?: () => void) => setKomunikat((k) => ({ tekst, cofnij, n: (k?.n ?? 0) + 1 })), []);
  const pasek = useUkladPaska(toast);
  useEffect(() => {
    if (!komunikat) return;
    const t = setTimeout(() => setKomunikat(null), komunikat.cofnij ? 6000 : 3200);
    return () => clearTimeout(t);
  }, [komunikat]);

  // Rozmowy są w bazie Kamila na komputerze: przeżywają zamknięcie okna, restart i aktualizację, a telefon ma te same.
  const zgloszone = useRef(new Set<string>());
  const bladZapisu = (tekst: string) => {
    if (zgloszone.current.has(tekst)) return;
    zgloszone.current.add(tekst);
    toast(tekst);
  };
  const rozmowyWspolne = wAplikacji() || (ekranyGotowe && !!stanPilota?.umie?.includes('rozmowy'));
  const [pamiecStartowa] = useState(() => (pilotAktywny() ? pamiecTelefonu().pamiec : null));
  const rozmowy = useWspolneRozmowy<Zlecenie>({
    watki: zapisane,
    ustaw: setZlecenia,
    telefon: !wAplikacji(),
    gotowe: rozmowyWspolne,
    pokaz: (z, przerwany) => bezStaregoDzis(przerwany ? odtworz(z, ta.przerwane) : z),
    pamiec: pamiecStartowa,
    poPobraniu: (watki) => {
      if (szkiceWWatkach(watki).length) void odswiezSzkice(); // nowa karta zgody; pozostałe pobierają swój stan same
    },
    poPierwszym: (watki) => {
      if (!wAplikacji()) return;
      const szkiceWatkow = szkiceWWatkach(watki).slice(-200);
      if (szkiceWatkow.length) void Promise.all(szkiceWatkow.map((id) => apiAi.szkic(id).catch(() => null))).then(zapiszSzkice);
      if (wczytaj('ok-prefs', PREFS_START).start !== 'ostatnie') return;
      let ostatnie: string | null = null;
      try {
        ostatnie = localStorage.getItem('ok-ostatnie');
      } catch {
        /* bez zapisu */
      }
      setAktywne((a) => a ?? (watki.some((z) => z.id === ostatnie) ? ostatnie : (watki[0]?.id ?? null)));
    },
    komunikat: bladZapisu,
    nieZapisano: () => bladZapisu(ta.nieZapisanoRozmowy),
    przerwane: ta.przerwane,
    poWyczyszczeniu: (kiedy, ids) => {
      for (const id of ids) {
        zapiszNiewyslany(id, null);
        DODATKI_POLA.delete(id);
      }
      setAktywne((a) => (a && ids.includes(a) ? null : a));
      zapomnijNowe();
      pilot.zapomnijSprzed(kiedy);
      if (ids.length) toast(ta.usunietoGdzieIndziej);
    },
    // Kroki własnego zlecenia telefon dostaje osobno (postepPilota).
    pisze: (p) => {
      if (p.rozmowa !== cudzaPraca) return;
      ustawTeraz(p.rozmowa, czynnosc(p.teraz));
      zmien(p.rozmowa, (z) => {
        const msgs = zKrokiem(z.msgs, p);
        return msgs ? { msgs } : {};
      });
    },
  });
  // Pusta lista przed pierwszą odpowiedzią Kamila nie znaczy, że zleceń nie ma.
  const czekaNaRozmowy = rozmowyWspolne && !rozmowy.wczytane && !zlecenia.length;
  // „Usuń moje dane” w Ustawieniach usunął też rozmowy w bazie: okno zapomina je bez zapisu.
  useEffect(() => {
    const f = () => {
      rozmowy.sync.zapomnij();
      setZlecenia([]);
      setAktywne(null);
      SZKIC_STARTU = '';
      DODATKI_POLA.clear();
      zapomnijNowe();
    };
    window.addEventListener(ROZMOWY_USUNIETE, f);
    return () => window.removeEventListener(ROZMOWY_USUNIETE, f);
  }, [rozmowy.sync]);

  const zmien = (id: string, f: (z: Zlecenie) => Partial<Zlecenie>) => setZlecenia((all) => all.map((z) => (z.id === id ? { ...z, ...f(z) } : z)));
  // Co Kamil robi w tej chwili w rozmowach w toku. Poza rozmową: zmienia się co chwilę i nikt nie musi tego zapisywać.
  const [teraz, setTeraz] = useState<Record<string, Czynnosc>>({});
  const ustawTeraz = (id: string, c?: Czynnosc | null) =>
    setTeraz((t) => {
      if (c ? t[id] && tekstCzynnosci(t[id], jezyk) === tekstCzynnosci(c, jezyk) : !t[id]) return t;
      const { [id]: _, ...reszta } = t;
      return c ? { ...reszta, [id]: c } : reszta;
    });

  /* ---------- zgoda na szkice (A1) ---------- */
  useOdswiezanieSzkicow();
  // „Popraw”: uwaga trafia do wątku zlecenia, w którym był szkic (albo do nowego), a Kamil przygotowuje nowy szkic.
  const zlecenieSzkicu = useRef(new Map<number, string>());
  /** Wątki, których kroki pracy i wynik i tak przyjdą do tego okna (reszta: zlecona na innym urządzeniu). */
  const praceStad = useRef(new Set<string>());
  const popraw: Poprawka = async (sz, uwaga) => {
    const ty: Msg = { id: msgId(), kto: 'ty', tekst: ta.poprawka.ty(uwaga) };
    const pracuje: Msg = { id: msgId(), kto: 'pracuje', tekst: ta.poprawka.pracuje };
    let gdzie = zlecenia.find((z) => z.msgs.some((m) => m.kto === 'kamil' && m.szkice?.includes(sz.id)))?.id ?? zlecenieSzkicu.current.get(sz.id);
    let doWatku: Zlecenie | undefined;
    if (gdzie) {
      const byl = zlecenia.find((z) => z.id === gdzie);
      doWatku = byl && { ...byl, msgs: [ty, pracuje] };
      zmien(gdzie, (z) => ({ status: 'w-toku', msgs: [...z.msgs, ty, pracuje] }));
    } else {
      gdzie = `z${msgId()}`;
      const nowe: Zlecenie = {
        id: gdzie,
        powstalo: Date.now(),
        tytul: ta.poprawka.tytul(sz.tytul).slice(0, 60),
        kanal: sz.skad === 'aplikacja' ? 'aplikacja' : sz.skad,
        skad:
          sz.skad === 'slack'
            ? ta.szkicZeSlackaDzis
            : sz.skad === 'teams'
              ? ta.szkicZTeamsDzis
              : sz.skad === 'telegram'
                ? ta.szkicZTelegramaDzis
                : sz.skad === 'discord'
                  ? ta.szkicZDiscordaDzis
                  : ta.zAplikacjiDzis,
        status: 'w-toku',
        dostep: 'ja',
        osoby: ['ty'],
        wlasciciel: 'ty',
        msgs: [ty, pracuje],
      };
      doWatku = nowe;
      setZlecenia((all) => [nowe, ...all]);
    }
    zlecenieSzkicu.current.set(sz.id, gdzie);
    const cel = gdzie;
    const oddaj = (m: Msg, czeka: boolean) =>
      zmien(cel, (z) => ({ status: czeka ? 'czeka' : 'gotowe', msgs: z.msgs.map((x) => (x.id === pracuje.id ? m : x)) }));
    try {
      if (pilotAktywny()) {
        // Telefon: komputer odrzuca szkic z uwagą, a nowe zlecenie dla Kamila idzie tą samą drogą co każde z telefonu.
        const r = await pilot.poprawSzkic(sz.id, uwaga);
        zapiszSzkice([r.rozstrzygniecie.szkic]);
        void odswiezSzkice();
        if (!r.rozstrzygniecie.ok) throw new Error(r.rozstrzygniecie.tekst);
        if (r.polecenie) zlecNaKomputerze(cel, pracuje.id, r.polecenie, historiaWatku(zlecenia.find((z) => z.id === cel)), doWatku);
        else oddaj({ id: pracuje.id, kto: 'kamil', tekst: ta.poprawka.wSlacku }, false);
        return;
      }
      praceStad.current.add(cel);
      const r = await apiAi.poprawSzkic(sz.id, uwaga, cel, ty.id).finally(() => praceStad.current.delete(cel));
      zapiszSzkice([r.rozstrzygniecie.szkic, ...(r.zlecenie?.szkice ?? [])]);
      void odswiezSzkice();
      // Szkic rozstrzygnięty już gdzie indziej (np. w Slacku): nic się nie zmienia, Kamil nie dostaje zadania.
      if (!r.rozstrzygniecie.ok) throw new Error(r.rozstrzygniecie.tekst);
      if (r.zlecenie) {
        const nowe = r.zlecenie.szkice ?? [];
        oddaj({ id: pracuje.id, kto: 'kamil', tekst: r.zlecenie.tekst, szkice: nowe.length ? nowe.map((x) => x.id) : undefined }, nowe.length > 0);
      } else {
        oddaj({ id: pracuje.id, kto: 'kamil', tekst: ta.poprawka.wSlacku }, false);
      }
    } catch (e) {
      if (!(e instanceof Error) || !e.message) throw e;
      zmien(cel, (z) => ({ status: 'czeka', msgs: z.msgs.map((x) => (x.id === pracuje.id ? { id: x.id, kto: 'kamil', tekst: ta.poprawka.blad(trescBledu(e)) } : x)) }));
      throw e;
    }
  };

  /* ---------- telefon jako pilot ---------- */
  // Komputer śpi albo telefon nie ma sieci: zamiast migającego „pracuje” mówimy wprost, co się stanie. „Przyjęte”: znowu pracuje.
  const etapPilota = (zid: string, mid: number, e: EtapZlecenia) =>
    zmien(zid, (z) => ({
      msgs: z.msgs.map((m) =>
        m.id !== mid || (m.kto !== 'pracuje' && m.kto !== 'kamil')
          ? m
          : e === 'przyjete'
            ? { id: m.id, kto: 'pracuje', tekst: ta.pracujeNaKomputerze }
            : { id: m.id, kto: 'kamil', tekst: TEKST_ETAPU[e] },
      ),
    }));
  // Co Kamil robi teraz na komputerze (ten sam opis kroku co w oknie aplikacji). Po wyniku (pilot już pusty) nic nie zmienia.
  const postepPilota = (zid: string, mid: number, p: PostepZlecenia) => {
    if ('teraz' in p) return ustawTeraz(zid, p.teraz);
    if (!('tekst' in p)) ustawTeraz(zid);
    zmien(zid, (z) =>
      z.pilot
        ? {
            msgs: z.msgs.map((m) =>
              m.id !== mid || (m.kto !== 'pracuje' && m.kto !== 'kamil')
                ? m
                : { id: m.id, kto: 'pracuje', tekst: tekstPostepu(p) },
            ),
          }
        : {},
    );
  };
  /** Kamil prosi o dane jeszcze w trakcie pracy: formularz staje pod „Kamil pracuje…”, a gdy okno jest w tle, przychodzi powiadomienie. */
  const formularzeWPracy = (zid: string, ids: string[] = []) => {
    const z = stanOkna.current.zlecenia.find((x) => x.id === zid);
    const nowe = ids.some((f) => !znaneFormularze.current.has(f));
    ids.forEach((f) => znaneFormularze.current.add(f));
    zmien(zid, (x) => {
      const msgs = zFormularzami(x.msgs, ids);
      return msgs ? { msgs } : {};
    });
    if (nowe && z && !z.wyciszone && !document.hasFocus() && prefsRef.current.powiadamiaj && (wOknie() || !pilotAktywny()))
      powiadom(T.formularz.powiadomienie(z.tytul), T.formularz.powiadomienieTresc, zid, otworzZPowiadomienia);
  };
  const znaneFormularze = useRef(new Set<string>());
  const wynikPilota = (zid: string, mid: number, w: WynikZlecenia, uwagi: string[] = []) => {
    ustawTeraz(zid);
    // Praca na komputerze stanęła i ruszy sama: dalej „pracuje”, a kroki i wynik przyjdą z rozmowy na komputerze.
    if (w.wraca) {
      zmien(zid, (z) => (z.pilot === `${zid}.${mid}` ? { pilot: undefined } : {}));
      return void rozmowy.teraz();
    }
    zapiszSzkice(w.szkice ?? []);
    void apiAi.pliki().then(setPlikiDysku, () => undefined); // nowy plik Kamila od razu na liście „Pliki”
    const id = `${zid}.${mid}`;
    // Odpowiedź mogła już przyjść razem z rozmową z komputera: wtedy nic nie nadpisujemy.
    zmien(zid, (z) =>
      z.pilot !== id && !z.msgs.some((m) => m.id === mid && m.kto === 'pracuje')
        ? {}
        : {
            pilot: z.pilot === id ? undefined : z.pilot,
            status: w.ok && !w.szkice?.length && !w.prosby?.length && !w.formularze?.length ? 'gotowe' : 'czeka',
            msgs: z.msgs.map((m) =>
              m.id === mid
                ? {
                    id: m.id,
                    kto: 'kamil',
                    tekst: zUwagami(w.tekst, uwagi),
                    szkice: w.szkice?.length ? w.szkice.map((x) => x.id) : undefined,
                    pliki: w.pliki?.length ? w.pliki : undefined,
                    prosby: w.prosby?.length ? w.prosby : undefined,
                    formularze: w.formularze?.length ? w.formularze : undefined,
                    przebieg: przebiegWyniku(w),
                    dokoncz: (!w.ok && !w.zatrzymane) || undefined,
                  }
                : m,
            ),
          },
    );
    void rozmowy.teraz(); // pełna odpowiedź (kroki pracy, zapamiętane fakty) jest w rozmowie na komputerze
  };
  /** Zlecenie z telefonu do Kamila na komputerze (zaszyfrowane, przez przekaźnik). Wynik wraca do wiadomości `pracujeId`.
   *  `watek`: rozmowa z samymi nowymi wiadomościami; komputer zapisuje ją u siebie, gdy przyjmie zlecenie. Kamil widzi pliki
   *  dołączone wcześniej w tym wątku; `uwagi`: pliki, które nie doszły (pod odpowiedzią, jak w oknie aplikacji). */
  const zlecNaKomputerze = (gdzie: string, pracujeId: number, polecenie: string, historia: { kto: 'ty' | 'kamil'; tekst: string }[], watek?: Zlecenie, uwagi: string[] = [], raz?: string, wlasne?: string) => {
    const mid = `${gdzie}.${pracujeId}`;
    zmien(gdzie, () => ({ pilot: mid }));
    const doZapisania = watek && { ...watek, status: 'w-toku', kolejka: undefined, pilot: undefined, wpis: undefined, msgs: watek.msgs.map((m) => (m.kto === 'pracuje' ? { ...m, tekst: '' } : m)) };
    void pilot
      .zlecenie(mid, polecenie, historia, (e) => etapPilota(gdzie, pracujeId, e), wyborDlaKomputera(raz), (p) => postepPilota(gdzie, pracujeId, p), gdzie, doZapisania, uwagi.map((u) => T.pliki.uwaga(u)).join('\n'), wlasne)
      .then((w) => wynikPilota(gdzie, pracujeId, w, uwagi));
  };
  /** Tekst w miejscu „Kamil pracuje…” przed wysłaniem zlecenia (np. pasek wysyłki pliku z telefonu). */
  const tekstPracy = (zid: string, mid: number, tekst: string) =>
    zmien(zid, (z) => ({ msgs: z.msgs.map((m) => (m.id === mid && m.kto === 'pracuje' ? { ...m, tekst } : m)) }));
  useEffect(() => {
    if (!pilotAktywny()) return;
    const odpnij = pilot.subskrybuj(setStanPilota);
    // Zlecenia wysłane przed zamknięciem strony: wynik mógł już przyjść albo przyjdzie, gdy komputer się obudzi.
    for (const z of zlecenia)
      if (z.pilot) {
        const mid = msgZPilota(z.pilot);
        void pilot
          .oczekuj(z.pilot, (e) => etapPilota(z.id, mid, e), (p) => postepPilota(z.id, mid, p))
          .then((w) => wynikPilota(z.id, mid, w));
      }
    return odpnij;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // Telefon pamięta rozmowy i wspólne wersje: po każdej zmianie na ekranie i po każdym uzgodnieniu z komputerem.
  useEffect(() => {
    if (!pilotAktywny()) return;
    pilot.epoka = rozmowy.sync.epoka;
    zapamietajNaTelefonie(zapisane, rozmowy.sync);
  }, [zapisane, rozmowy.uzgodnione, rozmowy.sync]);
  // Odpowiedź przyszła razem z rozmową z komputera: na osobny wynik z przekaźnika już nie czekamy.
  useEffect(() => {
    if (!pilotAktywny() || !rozmowyWspolne) return;
    for (const mid of pilot.czekaNa()) {
      const z = zlecenia.find((x) => mid.startsWith(`${x.id}.`));
      if (z && z.pilot !== mid && z.msgs.some((m) => m.id === msgZPilota(mid) && m.kto === 'kamil')) pilot.porzuc(mid);
    }
  }, [zlecenia, rozmowyWspolne]);
  // Otwarta rozmowa, w której Kamil pracuje na zlecenie z innego urządzenia: jego kroki, a po końcu od razu odpowiedź.
  const otwarta = zlecenia.find((z) => z.id === aktywne);
  const cudzaPraca = rozmowyWspolne && otwarta?.status === 'w-toku' && !otwarta.pilot && !praceStad.current.has(otwarta.id) && otwarta.msgs.some((m) => m.kto === 'pracuje') ? otwarta.id : null;
  // Telefon dostaje kroki swojej pracy z przekaźnika. O formularz, na który można odpisać już w trakcie, pyta komputer.
  const mojaZTelefonu = rozmowyWspolne && otwarta?.pilot && otwarta.msgs.some((m) => m.kto === 'pracuje') ? otwarta.id : null;
  useEffect(() => {
    if (!mojaZTelefonu) return;
    const co = window.setInterval(() => {
      if (document.visibilityState === 'visible') void apiAi.postepZlecenia(mojaZTelefonu).then((p) => p.pracuje && formularzeWPracy(mojaZTelefonu, p.formularze), () => undefined);
    }, 8000);
    return () => window.clearInterval(co);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mojaZTelefonu]);
  // Kroki na żywo przychodzą same, a pytanie przynosi resztę: formularze i zadania.
  const coIlePraca = wAplikacji() ? 2500 : rozmowy.naZywo ? 8000 : 4000;
  useEffect(() => {
    if (!cudzaPraca) return;
    let bezPracy = 0;
    const pytaj = () => {
      if (document.visibilityState !== 'visible' || praceStad.current.has(cudzaPraca)) return;
      void apiAi.postepZlecenia(cudzaPraca).then(
        (p) => {
          ustawTeraz(cudzaPraca, p.pracuje ? p.teraz : null);
          if (!p.pracuje) {
            // Zlecenie z telefonu, a Kamil uruchomił się w tym czasie od nowa: wynik nie przyjdzie, więc zamiast wiecznego
            // „pracuje” jest „Dokończ”. Tylko w oknie: telefon nie wie, czy okno nie wysyła jeszcze plików do zlecenia.
            if (wAplikacji() && ++bezPracy > 3) return zmien(cudzaPraca, (z) => (praceStad.current.has(z.id) ? {} : { ...odtworz(z, ta.przerwane), kolejka: z.kolejka }));
            return void rozmowy.teraz();
          }
          bezPracy = 0;
          formularzeWPracy(cudzaPraca, p.formularze);
          if (!p.kroki.length && !p.zadania?.length) return;
          zmien(cudzaPraca, (z) => {
            const i = z.msgs.map((m) => m.kto).lastIndexOf('pracuje');
            const m = z.msgs[i];
            if (m?.kto !== 'pracuje') return {};
            const krok = p.kroki.length ? p.kroki[p.kroki.length - 1] : m.tekst;
            if (m.tekst === krok && (m.kroki?.length ?? 0) === p.kroki.length && (m.zadania?.length ?? 0) === (p.zadania?.length ?? 0)) return {};
            return { msgs: z.msgs.map((x, j) => (j === i ? { ...m, tekst: krok, kroki: p.kroki, zadania: p.zadania } : x)) };
          });
        },
        () => undefined,
      );
    };
    pytaj();
    const t = window.setInterval(pytaj, coIlePraca);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cudzaPraca, coIlePraca]);
  // Odpowiedź na żywo wyprzedza pytanie o postęp: ostatnia czynność nie może wrócić przy następnym zleceniu.
  useEffect(() => {
    if (cudzaPraca) return () => ustawTeraz(cudzaPraca);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cudzaPraca]);
  // Konta AI na komputerze z odpowiedzi komputera (bez danych logowania).
  const kontaPilota = stanPilota?.konta;
  const wyborKomputera = stanPilota?.wybor ?? null;
  useEffect(() => {
    if (!kontaPilota?.length) return;
    const limitNieznany = !stanPilota?.umie?.includes('api');
    const w: KontoAI[] = kontaPilota.map((k) => ({
      id: `${k.dostawca}/${k.konto ?? 'komputer'}`,
      kontoId: k.konto ?? undefined,
      dostawca: k.dostawca,
      nazwa: k.dostawca === 'lokalny' ? nazwaProgramu(k.konto) : k.nazwa,
      login: k.zalogowany ? ta.naTwoimKomputerze : k.dostawca === 'lokalny' ? T.konta.lokalny.wylaczony : T.konta.niezalogowano,
      plan: k.dostawca === 'lokalny' ? (k.zalogowany ? T.konta.lokalny.bezPlanu : T.konta.polaczPonownie) : k.zalogowany ? T.konta.subskrypcja : ta.zalogujNaKomputerze,
      limit: -1,
      okna: limitNieznany ? [] : undefined, // starsza aplikacja na komputerze nie poda limitu telefonowi
    }));
    // Odpowiedź komputera przychodzi co chwilę: odczytany już limit zostaje na ekranie.
    setKonta((all) => w.map((k) => {
      const byl = all.find((x) => x.id === k.id);
      return byl?.okna?.length || (byl && byl.limit >= 0) ? { ...k, limit: byl.limit, okna: byl.okna } : k;
    }));
    // Domyślnie konto wybrane w oknie aplikacji na komputerze.
    const zKomputera = wyborKomputera ? w.find((k) => k.id === `${wyborKomputera.dostawca}/${wyborKomputera.konto ?? 'komputer'}`) : undefined;
    setAktywneKonto((cur) => (w.some((k) => k.id === cur) ? cur : (zKomputera ?? w.find((_, i) => kontaPilota[i].zalogowany) ?? w[0]).id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kontaPilota]);
  // Po efekcie wyżej, bo limity dopisują się do kont z komputera.
  useEffect(() => {
    if (ekranyGotowe) void odswiezLimity();
  }, [ekranyGotowe, odswiezLimity]);

  const otworz = useCallback((id: string | null, fraza = '') => {
    setSzukane(id && fraza ? { zlecenie: id, fraza } : null);
    setProjektNowego(null);
    setAktywne(id);
    setSekcja('zlecenia');
    setGlowny('watek');
    setSzuflada(false);
  }, []);

  // Rozmowa, którą człowiek ma przed oczami: otwarta, a okno Kamila jest na wierzchu.
  const widoczna = sekcja === 'zlecenia' && glowny === 'watek' ? aktywne : null;
  const { otwartaRozmowa } = rozmowy;
  useEffect(() => otwartaRozmowa(widoczna), [otwartaRozmowa, widoczna]);
  const stanOkna = useRef({ zlecenia, widoczna });
  stanOkna.current = { zlecenia, widoczna };
  const patrzy = (id: string) => document.hasFocus() && stanOkna.current.widoczna === id;
  useEffect(() => {
    if (!widoczna) return;
    const f = () => document.hasFocus() && odczytany(widoczna);
    f();
    window.addEventListener('focus', f);
    return () => window.removeEventListener('focus', f);
  }, [widoczna]);
  const nowe = useSyncExternalStore(obserwujNowe, () => noweWyniki());
  const jestNowy = nowe.size > 0 && zlecenia.some((z) => !z.archiwum && z.id !== widoczna && nowe.has(z.id));
  const karty = useKartyWAplikacji();
  useLiczbaNaIkonie(ileNaCiebie(zlecenia, czekaNaMnie, nowe, karty, (z) => z.msgs.flatMap((m) => (m.kto === 'kamil' && m.szkice) || [])));
  const otworzZPowiadomienia = (id: string) => stanOkna.current.zlecenia.some((z) => z.id === id) && otworz(id);

  // Pamięć, ustalenia, instrukcje, firma i źródła wiedzy są w sekcji Wiedza: stare odnośniki do Ustawień prowadzą tam.
  const idzUstawienia = useCallback((st: StronaUst) => {
    const w = stronaWiedzy(st);
    if (w) {
      setStronaW(w);
      setSekcja('wiedza');
    } else {
      setStrona(st);
      setSekcja('ustawienia');
    }
    setBoczny(true);
    setSzuflada(false);
  }, []);
  // „Napraw” w oknie i w komunikatorze: prosto do logowania. Konto AI czeka, aż wczyta się lista kont (okno dopiero wstało).
  const [doPolaczenia, setDoPolaczenia] = useState<{ konto: string | null } | null>(null);
  useEffect(() => {
    if (!doPolaczenia || !kontaWczytane) return;
    setDodajKonto((doPolaczenia.konto && konta.find((k) => k.id === doPolaczenia.konto)) || true);
    setDoPolaczenia(null);
  }, [doPolaczenia, kontaWczytane, konta]);
  const naprawPolaczenie = (cel: string) => {
    const m = miejsceNaprawy(cel);
    if (m?.gdzie === 'ai') setDoPolaczenia({ konto: m.konto });
    else if (m?.gdzie === 'komunikator') {
      setKom(m.id);
      setSekcja('komunikator');
      setSzuflada(false);
    } else if (m) {
      zacznijNaprawe(cel);
      idzUstawienia(m.strona);
    }
  };
  // Aplikacja na komputer: „Hasła Kamila” na prośbę z menu, z przeglądarki Kamila albo z linku od Kamila.
  // Prośba przychodzi z zewnątrz, więc ekran serwera ustępuje miejsca temu, co człowiek właśnie wybrał.
  const poSerwerze = <A extends unknown[]>(f: (...a: A) => void) => (...a: A) => {
    serwer.zamknij();
    f(...a);
  };
  useProsbyAplikacji({
    pokazHasla: poSerwerze(() => idzUstawienia('hasla')),
    otworzZlecenie: poSerwerze(otworzZPowiadomienia),
    znajdz: () => void (serwer.otwarta || otworzZnajdz() || oknoOtwarte() || setSzukaj(true)),
    napraw: poSerwerze(naprawPolaczenie),
    // Nazw ekranów pilnuje desktop/main.js.
    pokazEkran: poSerwerze((st, panel) => {
      if (st !== 'panele') return idzUstawienia(st as StronaUst);
      setSekcja('panele');
      if (panel) panele.wybierz(panel);
      void panele.odswiez(); // panel mógł powstać przed chwilą
    }),
    dajPliki: (pliki, uwaga) => {
      serwer.zamknij();
      doWidocznegoPola(pliki.map((f) => ({ nazwa: f.name, rozmiar: f.size, plik: f })), undefined, uwaga);
    },
  });
  const przegladarka = usePrzegladarka();

  // Konto, model i wysiłek wybrane w polu wpisu. Bez katalogu (np. Gemini) Kamil używa modelu z planu.
  // `raz`: model tylko do tego zlecenia („Zrób innym modelem”), zapisany wybór zostaje.
  const wyborPracy = (raz?: string) => {
    const k = konta.find((x) => x.id === aktywneKonto);
    if (!aktywneKonto.includes('/') || (!k?.kontoId && !klopot)) return undefined;
    const staly = wybory[aktywneKonto] ?? wyborZKomputera(aktywneKonto);
    const zapis = raz ? { model: raz, wysilek: staly?.wysilek ?? null } : staly;
    const w = ustalWybor(katalogi[aktywneKonto] ?? [], zapis) ?? { model: { slug: zapis?.model ?? null }, wysilek: zapis?.wysilek ?? null };
    // Konta, którego już nie ma, też nie podmieniamy: Kamil odpowie, że trzeba je połączyć.
    const [dostawca, konto] = aktywneKonto.split('/');
    return { dostawca: dostawca as ApiAi, konto, model: modelDoZlecenia(zapis, w.model.slug), wysilek: w.wysilek };
  };
  // Telefon: bez własnego wyboru i bez katalogu (komputer jeszcze nie odpowiedział) zostawiamy wybór komputerowi.
  const wyborDlaKomputera = (raz?: string): WyborNaKomputerze | undefined => {
    const k = konta.find((x) => x.id === aktywneKonto);
    if (!k?.kontoId) return undefined;
    if (!raz && !wybory[aktywneKonto] && !katalogi[aktywneKonto]?.length)
      return wyborZKomputera(aktywneKonto) ? undefined : { dostawca: k.dostawca as ApiAi, konto: k.kontoId, model: null, wysilek: null };
    return wyborPracy(raz);
  };
  // Ekran „Pliki”: prawdziwe pliki zleceń z dysku komputera (bez przykładów), także na telefonie. Odświeżamy po każdym zleceniu.
  const [plikiDysku, setPlikiDysku] = useState<PlikNaDysku[]>([]);
  // Folder znika z ostatnim plikiem (także gdy pliki przełożył Kamil): wtedy widać wszystkie pliki.
  const folderZnikl = folderFiltra(wybranyFiltr) !== '' && !plikiDysku.some((p) => p.folder === folderFiltra(wybranyFiltr));
  const filtrPlikow: FiltrPlikow = folderZnikl ? 'wszystkie' : wybranyFiltr;
  const odswiezPliki = useCallback(() => {
    if (wAplikacji() || ekranyGotowe) void apiAi.pliki().then(setPlikiDysku, () => undefined);
    if (wAplikacji() && !pilotAktywny()) void apiAi.usunietePliki().then(setUsunietePliki, () => undefined);
  }, [ekranyGotowe]);
  // „Usuń” w „Plikach”, tylko w oknie aplikacji: plik idzie do „Ostatnio usunięte”, a „Cofnij” oddaje go od razu.
  const [usunietePliki, setUsunietePliki] = useState<UsunietyPlik[]>([]);
  const poPlikach = async (praca: () => Promise<{ bledy: string[]; tekst?: string; cofnij?: () => void }>) => {
    try {
      const { tekst, bledy, cofnij } = await praca();
      if (tekst || bledy.length) toast([tekst, ...bledy].filter(Boolean).join(' '), cofnij);
    } catch (e) {
      toast(trescBledu(e));
    }
    odswiezPliki();
  };
  const przywrocPliki = (id: string[]) =>
    void poPlikach(async () => {
      const { przywrocone: p, bledy } = await apiAi.przywrocPliki(id);
      return { bledy, tekst: p.length > 1 ? TU.przywroconoKilka(p.length) : p[0] && TU.przywrocono(p[0].nazwa) };
    });
  const usunPliki = (klucze: string[]) =>
    void poPlikach(async () => {
      const { usuniete: p, bledy } = await apiAi.usunPliki(klucze);
      return { bledy, tekst: p.length > 1 ? TU.usunietoKilka(p.length) : p[0] && TU.usunieto(p[0].nazwa), cofnij: p.length ? () => przywrocPliki(p.map((x) => x.id)) : undefined };
    });
  const zachowajPliki = (klucze: string[], tak: boolean) =>
    void poPlikach(async () => {
      const { bledy } = await apiAi.zachowajPliki(klucze, tak);
      const n = klucze.length - bledy.length;
      const nazwa = plikiDysku.find((p) => p.klucz === klucze[0])?.nazwa ?? '';
      if (n < 1) return { bledy };
      const tekst = tak ? (n > 1 ? TZ.zachowanoKilka(n) : TZ.zachowano(nazwa)) : TZ.jakInne(n);
      return { bledy, tekst, cofnij: () => zachowajPliki(klucze, !tak) };
    });
  // `zFolderu`: ruch całego folderu („Zmień nazwę”, „Rozwiąż”), a nie pojedynczych plików.
  const przeniesPliki = (klucze: string[], folder: string, zFolderu?: string) =>
    void poPlikach(async () => {
      const { bledy, wczesniej } = await apiAi.plikiDoFolderow(Object.fromEntries(klucze.map((k) => [k, folder])));
      const zmienione = Object.keys(wczesniej);
      if (!zmienione.length) return { bledy };
      const co = zmienione.length > 1 ? TF.ile(zmienione.length) : (plikiDysku.find((p) => p.klucz === zmienione[0])?.nazwa ?? '');
      const tekst = zFolderu ? (folder ? TF.zmieniono(folder) : TF.rozwiazano(zFolderu)) : folder ? TF.przeniesiono(co, folder) : TF.wyjeto(co);
      if (zFolderu) setFiltrPlikow(folder ? `folder:${folder}` : 'wszystkie');
      const cofnij = () =>
        void poPlikach(async () => {
          const w = await apiAi.plikiDoFolderow(wczesniej);
          if (zFolderu) setFiltrPlikow(`folder:${zFolderu}`);
          return { bledy: w.bledy };
        });
      return { bledy, tekst, cofnij };
    });
  const usunPlikiNaZawsze = (id: string[]) =>
    void poPlikach(async () => {
      const { bledy } = await apiAi.usunPlikiNaZawsze(id);
      return { bledy, tekst: bledy.length ? undefined : TU.zniknelo(id.length) };
    });
  useEffect(odswiezPliki, [odswiezPliki]);
  // dlaKamila: inne polecenie dla Kamila niż wiadomość w wątku (wznowienie po „Gotowe” na kafelku prośby).
  // od: od kiedy prośba czekała na konto AI, gdy rusza sama po jego połączeniu.
  const wyslij = (tekst: string, powtarzaj?: string | null, pliki?: Plik[], doId: string | null = aktywne, projekt: string | null = projektNowego, narzedzia?: string[], dlaKamila?: string, raz?: string, od?: number, wpisane?: string) => {
    // Gdy część tekstu ułożył program, serwer dostaje osobno to, co wpisała osoba: tylko jej słowa są zgodą.
    const wlasne = wpisane ?? (dlaKamila !== undefined || narzedzia?.length ? tekst : undefined);
    const cel = doId ? zlecenia.find((z) => z.id === doId) : undefined;
    if (cel && cel.status === 'w-toku' && !powtarzaj) {
      // Kamil jeszcze pracuje: wiadomość trafia do zlecenia w toku i Kamil widzi ją przy najbliższym kroku.
      // Gdy już skończył (albo wiadomość ma pliki), czeka w kolejce i pójdzie jako następne zlecenie.
      const doKolejki = () => zmien(cel.id, (z) => ({ kolejka: [...(z.kolejka ?? []), { tekst, pliki, narzedzia }] }));
      const mid = cel.pilot;
      const dopisz = pliki?.length
        ? null
        : pilotAktywny() && mid
          ? (t: string, czyje: CzyjeSlowa) => pilot.dopisz(mid, t, czyje)
          : rozmowyWspolne // także praca zlecona na innym urządzeniu
            ? (t: string, czyje: CzyjeSlowa) => apiAi.dopisek(cel.id, t, czyje).then((o) => o.ok)
            : null;
      if (!dopisz) {
        doKolejki();
        return;
      }
      const ty: Msg = { id: msgId(), kto: 'ty', tekst, narzedzia: narzedzia?.length ? narzedzia : undefined };
      // Przed „Kamil pracuje…”: odpowiedź przyjdzie w tej wiadomości i weźmie dopisek pod uwagę.
      zmien(cel.id, (z) => {
        const i = z.msgs.map((m) => m.kto).lastIndexOf('pracuje');
        return { msgs: i < 0 ? [...z.msgs, ty] : [...z.msgs.slice(0, i), ty, ...z.msgs.slice(i)] };
      });
      const cofnij = () => {
        zmien(cel.id, (z) => ({ msgs: z.msgs.filter((m) => m.id !== ty.id) }));
        doKolejki();
      };
      dopisz(zNarzedziami(tekst, narzedzia), { wiadomosc: ty.id, wlasne: narzedzia?.length ? tekst : undefined }).then((ok) => (ok ? undefined : cofnij()), cofnij);
      return;
    }
    const pracuje: Msg = { id: msgId(), kto: 'pracuje', tekst: pliki?.length ? ta.czytamPliki : ta.czytam };
    const ty: Msg = { id: msgId(), kto: 'ty', tekst, pliki: bezTresci(pliki), narzedzia: narzedzia?.length ? narzedzia : undefined };
    const rutynaNowa = powtarzaj ? `r${msgId()}` : null;
    let zapiszPowtarzane: ((klucze?: string[]) => void) | undefined;
    if (powtarzaj && rutynyNaZywo) {
      // Prawdziwy Kamil: „Powtarzaj” zapisuje stałe zadanie na serwerze (tak jak w Zaplanowanych), a pierwszy raz robi teraz.
      const gdzieWynik = komStan.slack.polaczony || komStan.teams.polaczony || stanPilota?.slack ? 'dm' : 'aplikacja';
      // Pliki z tej wiadomości należą też do zadania, więc powstaje dopiero, gdy leżą na komputerze Kamila.
      zapiszPowtarzane = (klucze) =>
        void apiAi
          .nowaRutyna({ tresc: tekst, kiedy: powtarzaj, nazwa: tytulZ(tekst, 48), gdzie: gdzieWynik, pliki: klucze, zlecenie: cel?.id })
          .then((z) => {
            wstawRutyne(zApi(z));
            toast(z.potwierdzenie ?? ta.rutyny.zapisano);
          }, bladRutyn);
      if (!pliki?.length) zapiszPowtarzane();
    } else if (powtarzaj && rutynaNowa) {
      const nazwa = tytulZ(tekst, 48);
      setRutyny((r) => [...r, { id: rutynaNowa, nazwa, opis: tekst, kiedy: powtarzaj, on: true, sam: true, gdzie: 'dm' }]);
    }
    let id = doId;
    let doWatku: Zlecenie | undefined = cel && { ...cel, msgs: [ty, pracuje] };
    if (!id) {
      id = `z${msgId()}`;
      const nowe: Zlecenie = {
        id,
        powstalo: powtarzaj ? undefined : Date.now(),
        tytul: tytulZ(tekst) || pliki?.[0]?.nazwa || ta.noweZlecenie,
        kanal: powtarzaj ? 'rutyna' : 'aplikacja',
        skad: powtarzaj ? ta.staleZadanieKiedy(powtarzaj.toLowerCase()) : ta.zAplikacjiDzis,
        status: 'w-toku',
        dostep: domyslnie,
        osoby: ['ty'],
        wlasciciel: 'ty',
        zuzycie: 1,
        msgs: [ty, pracuje],
        projekt: projekt ?? undefined,
      };
      setProjektNowego(null);
      doWatku = nowe;
      setZlecenia((all) => [nowe, ...all]);
      setAktywne(id);
    } else {
      zmien(id, (z) => ({ status: 'w-toku', msgs: [...z.msgs, ty, pracuje] }));
    }
    const gdzie = id;
    // Wybór z „+” (Sieć, Głębokie badanie) idzie do Kamila jako dopisek; w wątku zostaje sama nazwa narzędzia.
    const polecenie = zNarzedziami(dlaKamila ?? tekst, narzedzia);
    const klucze: string[] = [];
    const dotarl = (ktory: number, klucz: string) => {
      klucze.push(klucz);
      zmien(gdzie, (z) => ({ msgs: z.msgs.map((m) => (m.id === ty.id && m.kto === 'ty' ? { ...m, pliki: m.pliki?.map((p, i) => (i === ktory ? { ...p, klucz } : p)) } : m)) }));
    };
    if (pilotAktywny()) {
      // Telefon: zlecenie idzie zaszyfrowane przez przekaźnik do Kamila na komputerze w domu. Pliki najpierw, do katalogu
      // tego wątku na komputerze (Kamil czyta ich treść); plik, który nie doszedł, zostaje uwagą pod odpowiedzią.
      void wyslijPliki(gdzie, pliki, (zid, f) => pilot.wyslijPlik(zid, f, (proc) => tekstPracy(gdzie, pracuje.id, T.telefon.plik.wysylam(f.name, proc))), dotarl, undefined, apiAi.plikRutynyDoZlecenia).then((uwagi) => {
        if (pliki?.length) zapiszPowtarzane?.(klucze);
        return zlecNaKomputerze(gdzie, pracuje.id, polecenie, historiaWatku(cel), doWatku, uwagi, raz, wlasne);
      });
      return;
    }
    if (wAplikacji()) {
      // Prawdziwy Kamil: zlecenie idzie na połączone konto AI, wynik wraca do tego wątku.
      const historia = historiaWatku(cel);
      praceStad.current.add(gdzie);
      // Co Kamil robi teraz: kroki z serwera co 2,5 s, póki pracuje. Po wyniku zostają w „Jak pracował Kamil”.
      const odpytuj = window.setInterval(() => {
        void apiAi.postepZlecenia(gdzie).then(
          (p) => {
            if (!praceStad.current.has(gdzie)) return; // wynik już przyszedł
            ustawTeraz(gdzie, p.pracuje ? p.teraz : null);
            if (p.pracuje) formularzeWPracy(gdzie, p.formularze);
            if (!p.pracuje || (!p.kroki.length && !p.zadania?.length)) return;
            zmien(gdzie, (z) => ({
              msgs: z.msgs.map((m) => (m.id === pracuje.id && m.kto === 'pracuje' ? { ...m, tekst: p.kroki.length ? p.kroki[p.kroki.length - 1] : m.tekst, kroki: p.kroki, zadania: p.zadania } : m)),
            }));
          },
          () => undefined,
        );
      }, 2500);
      const oddaj = (tekstWyniku: string, ok: boolean, polacz?: string | null, szkice?: SzkicApi[], poczta?: boolean | { zadanie: string }, plikiWyniku?: PlikNaDysku[], pamiec?: ZapamietaneApi[], prosby?: ProsbaApi[], przebieg?: PrzebiegZlecenia & { zatrzymane?: boolean }, zadania?: number[], czekaNaKonto?: number | null, formularze?: string[]) => {
        window.clearInterval(odpytuj);
        praceStad.current.delete(gdzie);
        ustawTeraz(gdzie);
        zapiszSzkice(szkice ?? []);
        odswiezPliki();
        // Gdy odpowiedź czeka na decyzję albo połączenie, następny krok już pod nią jest.
        if (ok && !polacz && !poczta && !szkice?.length && !prosby?.length && !formularze?.length && !przebieg?.zatrzymane && tekstWyniku.trim()) {
          const w = wyborPracy(raz);
          zapamietajDoCoDalej(gdzie, pracuje.id, { zlecenie: gdzie, prosba: tekst, odpowiedz: tekstWyniku, pliki: plikiWyniku?.map((p) => p.nazwa) ?? [], dostawca: w?.dostawca, konto: w?.konto });
        }
        // Serwer sam wpisał odpowiedź do rozmowy, więc mogła już przyjść stamtąd (a po niej następne zlecenie): nie ruszamy.
        zmien(gdzie, (z) => (!z.msgs.some((m) => m.id === pracuje.id && m.kto === 'pracuje') ? {} : {
          status: ok && !szkice?.length && !prosby?.length && !formularze?.length ? 'gotowe' : 'czeka',
          msgs: z.msgs.map((m) =>
            m.id === pracuje.id && m.kto === 'pracuje'
              ? {
                  id: m.id,
                  kto: 'kamil',
                  tekst: tekstWyniku,
                  polacz: polacz ?? undefined,
                  poczta: poczta || undefined,
                  szkice: szkice?.length ? szkice.map((x) => x.id) : undefined,
                  pliki: plikiWyniku?.length ? plikiWyniku : undefined,
                  pamiec: pamiec?.length ? pamiec : undefined,
                  prosby: prosby?.length ? prosby : undefined,
                  formularze: formularze?.length ? formularze : undefined,
                  przebieg,
                  zadania: zadania?.length ? zadania : undefined,
                  // Zatrzymane przez człowieka nie proponuje „Dokończ”: to była jego decyzja.
                  dokoncz: (!ok && !przebieg?.zatrzymane) || undefined,
                  czekaNaKonto: czekaNaKonto ?? undefined,
                }
              : m,
          ),
        }));
        if (szkice?.length) void odswiezSzkice();
      };
      // Wynik nie przyszedł tą drogą (praca ruszy sama albo program uruchamia się od nowa): wątek zostaje „w toku”, a o kroki
      // i wynik pyta ten sam odczyt, co przy zleceniu z telefonu. Gdy pracy nie ma i nie będzie, on proponuje „Dokończ”.
      const oddajKolejce = () => {
        window.clearInterval(odpytuj);
        praceStad.current.delete(gdzie);
        ustawTeraz(gdzie);
        zmien(gdzie, () => ({ status: 'w-toku' }));
        void rozmowy.teraz();
      };
      // Pliki najpierw na serwer, do katalogu tego zlecenia: Kamil czyta ich treść (jak pliki z wątku w Slacku).
      let uwagi: string[] = [];
      let wyslane = false;
      wyslijPliki(gdzie, pliki, apiAi.dolaczPlik, dotarl, apiAi.trescPliku, apiAi.plikRutynyDoZlecenia)
        .then((u) => {
          if (pliki?.length) zapiszPowtarzane?.(klucze);
          uwagi = u;
          wyslane = true;
          return apiAi.zlecenie(polecenie, historia, wyborPracy(raz), gdzie, pracuje.id, u.map((x) => T.pliki.uwaga(x)).join('\n'), od, { wiadomosc: ty.id, wlasne });
        })
        .then((w) => {
          if (w.wraca) return oddajKolejce();
          oddaj(zUwagami(w.tekst, uwagi), w.ok, w.polacz_ponownie, w.szkice, w.polacz_poczte && (w.poczta_przegladarka ? { zadanie: dlaKamila ?? tekst } : true), w.pliki, w.pamiec, w.prosby, przebiegWyniku(w), w.zadania, w.czeka_na_konto, w.formularze);
          if (w.polacz_ponownie) void odswiezKonta(); // konto pokaże „Sesja wygasła” także w Ustawieniach
        })
        // Zerwane połączenie po wysłaniu zlecenia to nie koniec pracy: komputer ma ją zapisaną i sam do niej wróci.
        .catch((e: unknown) => (wyslane && rozmowyWspolne && e instanceof BladApi && !e.kod ? oddajKolejce() : oddaj(ta.nieDokonczylem(trescBledu(e)), false)));
      return;
    }
    later(() => {
      zmien(gdzie, (z) => ({
        status: czekaNaCzlowieka(z) ? 'czeka' : 'gotowe',
        msgs: z.msgs.map((m) => (m.id === pracuje.id && m.kto === 'pracuje' ? { id: m.id, kto: 'kamil', tekst: ODP_PODGLAD, rutyna: powtarzaj && rutynaNowa ? { id: rutynaNowa, kiedy: powtarzaj } : undefined } : m)),
      }));
    }, 1600);
  };

  // „Połącz…” w rozmowie: po podłączeniu usługi albo konta AI Kamil sam wraca do zadania, które na to czekało.
  const zmienProsbe = (zid: string, nowa: ProsbaApi) => zmien(zid, (z) => ({ msgs: zProsba(z.msgs, nowa) }));
  const kontoPolaczone = usePolaczenia({
    watki: zlecenia,
    wylaczone: !prawdziwyKamil() || (pilotAktywny() && !serwerWlasciciela(pilot.stan.umie)),
    konto: konta.some((k) => k.id === aktywneKonto && k.kontoId && polaczoneKonto(k)) ? aktywneKonto : null,
    zmienProsbe,
    wznow: (zid, polecenie) => wyslij(T.przejmij.polacz.wznowienie, null, undefined, zid, null, undefined, polecenie),
    dokoncz: (zid, od) => wyslij(T.przejmij.polacz.wznowienie, null, undefined, zid, null, undefined, ta.watek.dokonczPolecenie, undefined, od),
  });

  /** Kamil skończył w tej rozmowie: znak w spisie, gdy nikt na nią nie patrzy, i powiadomienie, gdy otwarty jest inny program. */
  const poSkonczeniu = (id: string) => {
    const z = stanOkna.current.zlecenia.find((x) => x.id === id);
    const ost = z?.msgs.at(-1);
    // Kamil wziął już następną wiadomość z kolejki albo człowiek sam zatrzymał pracę: nie ma nowego wyniku.
    if (!z || z.archiwum || z.status === 'w-toku' || (ost?.kto === 'kamil' && ost.przebieg?.zatrzymane)) return;
    if (!patrzy(id)) oznaczNowy(id);
    if (z.wyciszone) return;
    if (document.hasFocus() || !prefsRef.current.powiadamiaj || (pilotAktywny() && !wOknie())) return;
    const kamil = ost?.kto === 'kamil' ? ost : undefined;
    const tytul = kamil?.dokoncz ? ta.powiadomienie.przerwane(z.tytul) : czekaNaMnie(z) ? ta.powiadomienie.czeka(z.tytul) : ta.powiadomienie.gotowe(z.tytul);
    powiadom(tytul, kamil?.tekst ?? '', id, otworzZPowiadomienia);
  };

  // Dźwięk po skończeniu (Ustawienia › Ogólne): krótki, cichy sygnał, gdy któreś zlecenie przestaje być „w toku”.
  const statusy = useRef<Record<string, Status>>({});
  useEffect(() => {
    const gotowe = skonczone(statusy.current, zlecenia);
    statusy.current = Object.fromEntries(zlecenia.map((z) => [z.id, z.status]));
    if (prefs.dzwiek && gotowe.some((id) => !zlecenia.find((z) => z.id === id)?.wyciszone)) sygnal();
    // Chwila przerwy, bo kolejka od razu bierze następną wiadomość.
    for (const id of gotowe) window.setTimeout(() => poSkonczeniu(id), 1500);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zlecenia, prefs.dzwiek]);

  // Pierwsze zadanie kończy się też wtedy, gdy patrzysz na inne zlecenie.
  useEffect(() => {
    const p = zlecenia.find((z) => z.pierwsze && z.status === 'w-toku' && !z.msgs.length);
    if (!p?.pierwsze) return;
    if (!STARTY_PIERWSZYCH.has(p.id)) STARTY_PIERWSZYCH.set(p.id, Date.now());
    later(() => zmien(p.id, (x) => (x.status === 'w-toku' && !x.msgs.length ? { status: czekaNaCzlowieka(x) ? 'czeka' : 'gotowe' } : {})), WYNIKI[p.pierwsze].kroki.length * 1000 + 50);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Kolejka zostaje po zamknięciu aplikacji (wraca do pola rozmowy: `oddajKolejki`).
  const kolejki = useMemo(() => kolejkiDoZapisu(zlecenia), [zlecenia]);
  useEffect(() => zapisz(KLUCZ_KOLEJKI, kolejki), [kolejki]);

  // Kolejka: gdy Kamil skończy, bierze następną wiadomość.
  useEffect(() => {
    const z = zlecenia.find((x) => x.status !== 'w-toku' && x.kolejka?.length);
    if (!z) return;
    const [nast, ...reszta] = z.kolejka!;
    zmien(z.id, () => ({ kolejka: reszta }));
    wyslij(nast.tekst, null, nast.pliki, z.id, null, nast.narzedzia);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zlecenia]);

  // Plik upuszczony albo wklejony poza polem rozmowy trafia do „Dodaj plik” na ekranie, a gdy go nie ma, nic nie psuje.
  useEffect(() => sluchajPlikow(toast), [toast]);

  // Skróty: ⌘K szukaj, ⌘F znajdź w rozmowie albo w pliku, ⌘⇧O nowe zlecenie.
  useEffect(() => {
    const f = (e: globalThis.KeyboardEvent) => {
      if (document.querySelector('.ok-nad')) return; // ekrany serwera zakrywają aplikację
      if (e.key === 'Escape' && !oknoOtwarte() && !document.querySelector('.km')) setSzuflada(false);
      if (!(e.metaKey || e.ctrlKey)) return;
      // Przy otwartym innym oknie skróty milczą. Wyszukiwarkę ⌘K może jednak zamknąć, a ⌘F szuka też w podglądzie pliku.
      const szukaWOknie = !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'f';
      if (oknoOtwarte() && !szukaWOknie && !(szukajRef.current && e.key.toLowerCase() === 'k')) return;
      if (e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSzukaj((v) => !v);
      } else if (szukaWOknie) {
        // Drugie ⌘F w pasku „Znajdź” oddajemy przeglądarce. Bez otwartej rozmowy szuka ona sama, a w aplikacji, która tego nie umie, wyszukiwarka.
        const wAplikacji = 'openkamil' in window;
        if (!wAplikacji && document.activeElement?.closest('.ka-znajdz')) return;
        if (otworzZnajdz()) e.preventDefault();
        else if (wAplikacji && !oknoOtwarte()) {
          e.preventDefault();
          setSzukaj(true);
        }
      } else if (e.shiftKey && e.key.toLowerCase() === 'o') {
        e.preventDefault();
        otworz(null);
      } else if (!e.shiftKey && !e.altKey && SKROTY_SEKCJI[e.key]) {
        // ⌘1–⌘5: Zlecenia, Zaplanowane, Pliki, Wiedza, Ustawienia (kolejność jak w kolumnie ikon).
        e.preventDefault();
        naRailRef.current(SKROTY_SEKCJI[e.key]);
      }
      // ⌘⇧M (model i Thinking) i ⌘. (Zatrzymaj) obsługuje pole wpisu, bo dotyczą otwartego zlecenia.
    };
    window.addEventListener('keydown', f);
    return () => window.removeEventListener('keydown', f);
  }, [otworz]);

  const polaczPonownie = () => {
    setWygasle(false);
    set((o) => ({ tools: { ...o.tools, [KOSZTY.blad.narzedzie]: 'ok' } }));
    setAplikacje((a) => ({ ...a, [KOSZTY.blad.narzedzie]: [s.email || ta.twojeKonto] }));
  };

  /** Karta błędu: połącz ponownie i dokończ albo pomiń dzisiejsze uruchomienie. */
  const napraw = (zid: string, mid: number, pomin: boolean) => {
    const ustaw = (stan: StanBledu) => (m: Msg): Msg => (m.id === mid && m.kto === 'blad' ? { ...m, stan } : m);
    if (pomin) {
      zmien(zid, (z) => ({ status: 'gotowe', uwaga: undefined, msgs: [...z.msgs.map(ustaw('pominiete')), { id: msgId(), kto: 'kamil', tekst: KOSZTY.pominiete }] }));
      return;
    }
    zmien(zid, (z) => ({ msgs: z.msgs.map(ustaw('trwa')) }));
    later(() => {
      const pracuje: Msg = { id: msgId(), kto: 'pracuje', tekst: KOSZTY.krok };
      zmien(zid, (z) => ({ status: 'w-toku', uwaga: undefined, msgs: [...z.msgs.map(ustaw('ok')), pracuje] }));
      polaczPonownie();
      later(() => {
        zmien(zid, (z) => ({ status: 'gotowe', msgs: z.msgs.map((m) => (m.id === pracuje.id && m.kto === 'pracuje' ? { id: m.id, kto: 'kamil', tekst: KOSZTY.potem } : m)) }));
      }, 1400);
    }, 1200);
  };

  // Podyktowany tekst, który przyszedł po wyjściu z rozmowy: czeka w jej polu, a po „Zakończ i wyślij” idzie do Kamila.
  const dyktowaniePoza = useRef<(klucz: string, w: WynikPoza) => void>(undefined);
  dyktowaniePoza.current = (klucz, w) => {
    const z = zlecenia.find((x) => x.id === klucz);
    if (!z && klucz !== 'start') return;
    if ('nieUdalo' in w) return toast(ta.dyktowanie.pozaBlad(z?.tytul ?? null));
    const calosc = dolaczTekst((z ? (niewyslany(klucz) ?? z.wpis) : SZKIC_STARTU) ?? '', w.tekst);
    if (z && w.zamiar === 'wyslij') {
      const d = DODATKI_POLA.get(klucz);
      DODATKI_POLA.delete(klucz);
      zapiszNiewyslany(klucz, '');
      zmien(klucz, () => ({ wpis: '' }));
      return wyslij(calosc, d?.powtarzaj, d?.pliki.length ? d.pliki : undefined, klucz, null, d?.narzedzia.map((n) => n.nazwa));
    }
    if (z) zmien(klucz, () => ({ wpis: calosc }));
    else SZKIC_STARTU = calosc;
    zapiszNiewyslany(klucz, calosc);
    toast(ta.dyktowanie.pozaTekst(z?.tytul ?? null));
  };
  useEffect(() => naDyktowaniePoza((klucz, w) => dyktowaniePoza.current?.(klucz, w)), []);

  const cofnijRutyne = (id: string) => setRutyny((r) => r.filter((x) => x.id !== id));
  // Zaplanowane w aplikacji i na telefonie: prawdziwe rutyny z serwera Kamila, odświeżane po wejściu i powrocie do okna.
  const rutynyNaZywo = prawdziwyKamil();
  const bladRutyn = (e: unknown) => toast(trescBledu(e, ta.rutyny.nieZmieniono));
  const wstawRutyne = (r: Rutyna) => setRutyny((all) => (all.some((x) => x.id === r.id) ? all.map((x) => (x.id === r.id ? r : x)) : [...all, r]));
  const [stanRutyn, setStanRutyn] = useState<'wczytuje' | 'gotowe' | { blad: string }>(rutynyNaZywo ? 'wczytuje' : 'gotowe');
  const odswiezRutyny = useCallback(async () => {
    if (!rutynyNaZywo) return;
    try {
      setRutyny((await apiAi.rutyny()).map(zApi));
      setStanRutyn('gotowe');
    } catch (e) {
      setStanRutyn((bylo) => (bylo === 'gotowe' ? bylo : { blad: trescBledu(e, ta.rutyny.nieWczytano) })); // wczytana wcześniej lista zostaje
    }
  }, [rutynyNaZywo]);
  useEffect(() => {
    if (sekcja !== 'zaplanowane') return;
    void odswiezRutyny();
    window.addEventListener('focus', odswiezRutyny);
    return () => window.removeEventListener('focus', odswiezRutyny);
  }, [sekcja, odswiezRutyny, ekranyGotowe]);
  const panele = usePanele(sekcja === 'panele');
  // „W toku” na otwartym ekranie samo zmienia się w wynik.
  const zadaniePracuje = sekcja === 'zaplanowane' && rutyny.some((r) => r.naZywo && stanUruchomienia(r.naZywo) === 'w-toku');
  useEffect(() => {
    if (!zadaniePracuje) return;
    const co = window.setInterval(() => document.visibilityState === 'visible' && void odswiezRutyny(), 10_000);
    return () => window.clearInterval(co);
  }, [zadaniePracuje, odswiezRutyny]);
  const zmienNaZywo = async (id: string, p: Partial<Rutyna>) => {
    const nr = Number(id);
    try {
      if (p.on !== undefined) wstawRutyne(zApi(await (p.on ? apiAi.wznowRutyne(nr) : apiAi.wstrzymajRutyne(nr))));
      if (p.kiedy !== undefined || p.opis !== undefined || p.nazwa !== undefined) {
        wstawRutyne(zApi(await apiAi.zmienRutyne(nr, { kiedy: p.kiedy, tresc: p.opis, nazwa: p.nazwa })));
        toast(rutyny.find((x) => x.id === id)?.naZywo?.program === 'wysylka' ? T.wysylkaOPorze.zmieniono : ta.rutyny.zapisanoZmiane);
      }
    } catch (e) {
      bladRutyn(e);
    }
  };
  /** Plik, którego Kamil nie przyjął, nie zatrzymuje pozostałych: jego powód wraca w `bledy`. */
  const dolozPlikiRutyny = async (nr: number, pliki: File[]) => {
    const dodane: string[] = [];
    const bledy = new Set<string>();
    for (const plik of pliki) {
      try {
        wstawRutyne(zApi(await apiAi.dodajPlikRutyny(nr, plik)));
        dodane.push(plik.name);
      } catch (e) {
        bledy.add(trescBledu(e));
      }
    }
    return { dodane, bledy: [...bledy] };
  };
  const plikiRutyny: ZmianaPlikow = async (id, z) => {
    const nr = Number(id);
    const TP = T.zaplanowane.pliki;
    if ('usun' in z) {
      try {
        wstawRutyne(zApi(await apiAi.usunPlikRutyny(nr, z.usun)));
        toast(TP.usunieto(z.usun));
      } catch (e) {
        bladRutyn(e);
      }
      return;
    }
    const { dodane, bledy } = await dolozPlikiRutyny(nr, z.dodaj);
    toast([dodane.length ? TP.dodano(dodane.join(', ')) : '', ...bledy].filter(Boolean).join(' '));
  };
  const usunNaZywo = async (id: string) => {
    const r = rutyny.find((x) => x.id === id);
    if (r?.naZywo?.program && !window.confirm(pytanieUsuniecia(r))) return; // tych nie da się cofnąć
    try {
      const { wycofane, cofnij } = await apiAi.usunRutyne(Number(id));
      setRutyny((all) => all.filter((x) => x.id !== id));
      setRutynaId((x) => (x === id ? null : x));
      const wroc = async (znak: string) => {
        try {
          const z = await apiAi.przywrocRutyne(znak);
          wstawRutyne(zApi(z));
          setRutynaId(String(z.id));
          toast(z.pyta_od_nowa ? T.menuElementow.zadanie.przywroconoPyta : T.menuElementow.zadanie.przywrocono);
        } catch (e) {
          bladRutyn(e);
        }
      };
      toast(poUsunieciu(r, wycofane), cofnij ? () => void wroc(cofnij) : undefined);
    } catch (e) {
      bladRutyn(e);
    }
  };
  const zmienRutyne = (id: string, p: Partial<Rutyna>) => (rutynyNaZywo ? void zmienNaZywo(id, p) : setRutyny((all) => all.map((r) => (r.id === id ? { ...r, ...p } : r))));
  const usunRutyne = (id: string) => {
    if (rutynyNaZywo) return void usunNaZywo(id);
    const i = rutyny.findIndex((r) => r.id === id);
    const stara = rutyny[i];
    setRutyny((all) => all.filter((r) => r.id !== id));
    setRutynaId((x) => (x === id ? null : x));
    toast(ta.rutyny.usunieto(0), () => {
      if (!stara) return;
      setRutyny((all) => (all.some((r) => r.id === id) ? all : [...all.slice(0, i), stara, ...all.slice(i)]));
      setRutynaId(id);
    });
  };
  const uruchomRutyne = (r: Rutyna) => {
    otworz(null);
    const jej = r.naZywo?.pliki?.map((nazwa) => ({ nazwa, rozmiar: 0, zadanie: r.id }));
    wyslij(r.opis ?? r.nazwa, null, jej?.length ? jej : undefined, null, null);
  };
  const skopiujRutyne = async (id: string) => {
    try {
      const z = await apiAi.kopiaRutyny(Number(id));
      wstawRutyne(zApi(z));
      setRutynaId(String(z.id));
      toast(T.menuElementow.zadanie.skopiowano);
    } catch (e) {
      bladRutyn(e);
    }
  };
  const naEkranie = (id: string, cel: 'pora' | 'wyniki') => () => {
    setRutynaId(id);
    setSzuflada(false);
    skoczDo(cel);
  };
  const czynnosciRutyny = (r: Rutyna) =>
    menuZadania(r, {
      uruchom: () => {
        setSzuflada(false);
        uruchomRutyne(r);
      },
      przelacz: () => zmienRutyne(r.id, { on: !r.on }),
      pora: rutynyNaZywo && naEkranie(r.id, 'pora'),
      wyniki: naEkranie(r.id, 'wyniki'),
      kopia: () => void skopiujRutyne(r.id),
      usun: () => usunRutyne(r.id),
    });
  const dodajNaZywo = async (r: Rutyna) => {
    const gdzie = r.gdzie === 'mail' || r.gdzie === 'aplikacja' || (r.gdzie === 'kanal' && r.kanalId) ? r.gdzie : 'dm';
    const z = await apiAi.nowaRutyna({ tresc: r.opis ?? r.nazwa, kiedy: r.kiedy, nazwa: r.nazwa, gdzie, kanal: r.kanalId, przypomnienie: r.przypomnienie || undefined, obserwuj: r.obserwuj, minut_przed: r.minutPrzed, zlecenie: r.zRozmowy, pliki: r.plikiZRozmowy?.length ? r.plikiZRozmowy : undefined });
    const nowa = zApi(z);
    wstawRutyne(nowa);
    // Zadanie już jest, więc plik, którego nie da się dołożyć, tylko o tym mówi: na ekranie zadania można dodać inny.
    const { bledy } = await dolozPlikiRutyny(z.id, r.nowePliki ?? []);
    setRutynaId(nowa.id);
    toast([z.obserwuje ? T.zaplanowane.obserwuje.zaczeto(coObserwuje(z.obserwuje)) : z.minut_przed ? T.zaplanowane.spotkania.wlaczono(ileWczesniej(z.minut_przed)) : (z.potwierdzenie ?? ta.rutyny.zapisano), ...bledy].join(' '));
  };
  // Wyniki stałych zadań i przypomnienia „W aplikacji”: serwer trzyma je, dopóki okno ich nie odbierze (także po
  // restarcie), więc nic nie ginie, gdy aplikacja była zamknięta. Trafiają do zlecenia, w którym o nie proszono,
  // a gdy go już nie ma (czaty aplikacji nie przeżywają restartu), do nowego zlecenia. Do tego dźwięk i powiadomienie.
  const pokazane = useRef(new Set<number>());
  const odbiera = useRef(false);
  const prefsRef = useRef(prefs);
  prefsRef.current = prefs;
  useEffect(() => {
    if (!wAplikacji()) return; // wyniki odbiera okno na komputerze: telefon zabrałby mu je z kolejki
    let zyje = true;
    const odbierz = async () => {
      if (odbiera.current) return;
      odbiera.current = true;
      try {
        const lista = (await apiAi.wiadomosciRutyn())
          .filter((w) => !pokazane.current.has(w.id))
          .map((w) => ({ ...w, zlecenie: w.zlecenie || `z${msgId()}` })); // bez zlecenia: wiadomość dostanie nowe
        if (!zyje || !lista.length) return;
        lista.forEach((w) => pokazane.current.add(w.id));
        zapiszSzkice(lista.flatMap((w) => w.szkice));
        setZlecenia((all) => {
          let wynik = all;
          for (const w of lista) {
            const msg: Msg = {
              id: msgId(),
              kto: 'kamil',
              tekst: w.tekst,
              szkice: w.szkice.length ? w.szkice.map((x) => x.id) : undefined,
              pliki: w.pliki.length ? w.pliki : undefined,
              prosby: w.prosby?.length ? w.prosby : undefined,
              formularze: w.formularze?.length ? w.formularze : undefined,
              zadania: w.zadania?.length ? w.zadania : undefined,
            };
            const status: Status = w.szkice.length || w.prosby?.length || w.formularze?.length ? 'czeka' : 'gotowe';
            if (w.zlecenie && wynik.some((z) => z.id === w.zlecenie)) {
              wynik = wynik.map((z) => (z.id === w.zlecenie ? { ...z, status: z.status === 'w-toku' ? z.status : status, archiwum: false, msgs: [...z.msgs, msg] } : z));
              continue;
            }
            const nowe: Zlecenie = {
              id: w.zlecenie,
              tytul: w.tytul || tytulZ(w.tekst) || ta.staleZadanie,
              kanal: 'rutyna',
              skad: `${w.tytul.startsWith(ta.poczatekPrzypomnienia) ? ta.przypomnienie : ta.staleZadanie}, ${ta.dzis}`,
              powstalo: Date.parse(w.utworzono) || Date.now(),
              status,
              dostep: 'ja',
              osoby: ['ty'],
              wlasciciel: 'ty',
              msgs: [msg],
            };
            wynik = [nowe, ...wynik];
          }
          return wynik;
        });
        for (const w of lista) if (!patrzy(w.zlecenie)) oznaczNowy(w.zlecenie);
        if (lista.some((w) => w.szkice.length)) void odswiezSzkice();
        if (lista.some((w) => w.pliki.length)) odswiezPliki();
        const glosne = lista.filter((w) => !stanOkna.current.zlecenia.find((z) => z.id === w.zlecenie)?.wyciszone);
        const pierwsza = glosne[0];
        if (pierwsza) {
          powiadom(glosne.length > 1 ? ta.rutyny.noweWiadomosci(glosne.length) : pierwsza.tytul || 'Kamil', pierwsza.tekst, pierwsza.zlecenie, otworzZPowiadomienia);
          if (prefsRef.current.dzwiek) sygnal();
          toast(glosne.length > 1 ? ta.rutyny.zostawil(glosne.length) : ta.rutyny.zobacz(pierwsza.tytul || 'Kamil'));
        }
        odswiezRutyny();
        await apiAi.odebraneRutyn(lista.map((w) => w.id));
      } catch {
        // Bez serwera spróbuje przy następnym razie; wiadomości czekają na serwerze.
      } finally {
        odbiera.current = false;
      }
    };
    void odbierz();
    const t = window.setInterval(() => void odbierz(), 15_000);
    const naFocus = () => void odbierz();
    window.addEventListener('focus', naFocus);
    return () => {
      zyje = false;
      window.clearInterval(t);
      window.removeEventListener('focus', naFocus);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rutynyNaZywo]);
  const dolacz = (p: PrzykladZlecenia) => {
    if (!zlecenia.some((z) => z.id === p.id)) setZlecenia((all) => [zPrzykladu(p, s, true), ...all]);
    otworz(p.id);
  };
  /** „Zatrzymaj” w polu wpisu: telefon prosi komputer, okno aplikacji prosi Kamila na tym komputerze. false: już skończył. */
  const zatrzymajPrace = async (zid: string): Promise<boolean> => {
    const z = zlecenia.find((x) => x.id === zid);
    if (!z || z.status !== 'w-toku') return false;
    let ok = false;
    try {
      if (pilotAktywny() && z.pilot) ok = await pilot.zatrzymaj(z.pilot);
      else if (rozmowyWspolne) ok = (await apiAi.zatrzymajZlecenie(zid)).ok;
    } catch (e) {
      toast(trescBledu(e));
      return false;
    }
    toast(ok ? ta.pole.zatrzymanoTost : ta.pole.zaPozno);
    return ok;
  };
  /** „Rozgałęź stąd”: druga rozmowa z tym, co było do tej wiadomości. Pierwsza zostaje, jak była. */
  const rozgalez = (z: Zlecenie, mid: number) => {
    const id = `z${msgId()}`;
    const kopia: Zlecenie = {
      id,
      powstalo: Date.now(),
      tytul: T.menuTresci.kopia(z.tytul),
      kanal: 'aplikacja',
      skad: ta.zAplikacjiDzis,
      status: 'gotowe',
      dostep: domyslnie,
      osoby: ['ty'],
      wlasciciel: 'ty',
      msgs: doMiejsca(z.msgs, mid, msgId),
      kopiaZ: z.id,
      projekt: z.projekt,
    };
    setZlecenia((all) => [kopia, ...all]);
    otworz(id);
    toast(T.menuTresci.rozgaleziono);
  };
  const modeleKonta = (): ModelDoWyboru[] => {
    const katalog = konta.find((x) => x.id === aktywneKonto)?.kontoId ? (katalogi[aktywneKonto] ?? []) : [];
    const teraz = ustalWybor(katalog, wybory[aktywneKonto] ?? wyborZKomputera(aktywneKonto))?.model.slug;
    return katalog.flatMap((m) => (m.slug ? [{ slug: m.slug, nazwa: nazwaZKatalogu(m), teraz: m.slug === teraz }] : []));
  };
  const usun = (id: string) => {
    const i = zlecenia.findIndex((z) => z.id === id);
    const stare = zlecenia[i];
    if (!stare) return;
    const bylo = aktywne === id;
    rozmowy.sync.usun(id);
    setZlecenia((all) => all.filter((z) => z.id !== id));
    if (bylo) setAktywne(null);
    zapiszNiewyslany(id, null);
    odczytany(id);
    const zPlikami = wAplikacji() && stare.msgs.some((m) => (m.kto === 'ty' || m.kto === 'kamil') && m.pliki?.some((p) => p.klucz));
    toast(zPlikami ? ta.usunietoZleceniePliki : ta.usunietoZlecenie, () => {
      rozmowy.sync.cofnij(id);
      setZlecenia((all) => (all.some((z) => z.id === id) ? all : [...all.slice(0, i), stare, ...all.slice(i)]));
      if (bylo) setAktywne(id);
    });
  };

  const aktualne = zlecenia.find((z) => z.id === aktywne) ?? null;
  const oknoZ = zlecenia.find((z) => z.id === okno) ?? null;
  const blad = zlecenia.find((z) => z.id === KOSZTY.id)?.msgs.find((m) => m.kto === 'blad');
  const wygaslo = wygasle
    ? {
        trwa: blad?.kto === 'blad' && blad.stan === 'trwa',
        onNapraw: () => (blad ? napraw(KOSZTY.id, blad.id, false) : (polaczPonownie(), toast(ta.polaczonoDysk))),
      }
    : undefined;
  const stoi: Record<string, string> = Object.fromEntries(zlecenia.filter((z) => z.uwaga).map((z) => [z.id, z.uwaga!]));
  if (wygasle) stoi[KOSZTY.id] = KOSZTY.blad.tytul;
  for (const r of rutyny) {
    const st = stoiNaZywo(r);
    if (st) stoi[r.id] = st;
  }
  const chatNazwa = ta.czatW(s.chat === 'teams');

  /** Kliknięty plik (Pliki, szukanie): prawdziwy pokazuje się w oknie, a bez pliku na dysku prowadzi do swojego zlecenia. */
  const plikNaPdf = (klucz: string) =>
    void poPlikach(async () => {
      const p = await apiAi.plikNaPdf(klucz);
      setPodgladPliku({ klucz: p.klucz, nazwa: p.nazwa, rozmiar: p.rozmiar });
      return { bledy: [], tekst: p.uproszczony ? T.menuElementow.plik.pdfUproszczony(p.nazwa) : T.menuElementow.plik.pdfGotowy(p.nazwa) };
    });
  const otworzPlik = (p: PlikBiblioteki) => {
    if (p.klucz && !pilotAktywny()) setPodgladPliku({ klucz: p.klucz, nazwa: p.nazwa, rozmiar: p.rozmiar, zlecenie: p.zlecenie });
    else if (p.zlecenie && zlecenia.some((z) => z.id === p.zlecenie)) otworz(p.zlecenie);
    else toast(prawdziwyKamil() ? ta.nieOtwarte : ta.niePodgladzie);
  };
  const pliki = useMemo<PlikBiblioteki[]>(
    () =>
      // Prawdziwy Kamil: tylko pliki z dysku. Przykłady (PLIKI, WYNIKI) zostają w podglądzie.
      prawdziwyKamil()
        ? doBiblioteki(
            plikiDysku,
            zlecenia.map((z) => ({ id: z.id, tytul: z.tytul, klucze: z.msgs.flatMap((m) => (m.kto === 'kamil' && m.pliki ? m.pliki.map((p) => p.klucz) : [])) })),
          )
        : [
      ...zlecenia.flatMap((z) => z.msgs.flatMap((m) => (m.kto === 'ty' && m.pliki ? m.pliki.map((p) => ({ ...p, skad: z.tytul, kiedy: ta.dzis, od: 'ty' as const, zlecenie: z.id })) : []))),
      // Plik z wyniku pierwszego zadania, gdy Kamil już go oddał. Rozmiar przykładowy.
      ...zlecenia.flatMap((z) => {
        const plik = z.pierwsze && z.status !== 'w-toku' ? WYNIKI[z.pierwsze].plik : undefined;
        return plik ? [{ nazwa: plik.nazwa, rozmiar: 24_576, skad: z.tytul, kiedy: ta.dzis, od: 'kamil' as const, zlecenie: z.id }] : [];
      }),
      ...PLIKI,
    ],
    [zlecenia, plikiDysku],
  );

  /** Pliki do pola, które człowiek ma przed sobą. Gdy żadnego nie widać, otwiera się nowe zlecenie. */
  const doWidocznegoPola = (pliki: Plik[], zdanie?: string, uwaga?: string | null) => {
    const wRozmowie = sekcja === 'zlecenia' && !!aktywne && POLA.has(aktywne);
    dajDoPola(wRozmowie ? aktywne : 'start', pliki, zdanie, uwaga);
    if (!wRozmowie && !POLA.has('start')) otworz(null);
  };
  const dajPlik = (p: PlikDoPodgladu, zdanie?: string) => doWidocznegoPola([{ nazwa: p.nazwa, rozmiar: p.rozmiar, klucz: p.klucz }], zdanie);

  // Sparowany telefon widzi przeglądarkę Kamila tylko wtedy, gdy Kamil działa na serwerze.
  const pokazKamilowi = prawdziwyKamil() && (!pilotAktywny() || przejmieszStad(pilot.stan.umie)) ? () => setPokazuje(true) : undefined;
  const ctx: KamilCtx = {
    pokazKamilowi,
    dajPlik: wAplikacji() && !pilotAktywny() ? dajPlik : undefined,
    prefs,
    konta,
    aktywneKonto,
    setAktywneKonto: wybierzKonto,
    klopotKonta: klopot && {
      rodzaj: klopot,
      dostawca: aktywneKonto.split('/')[0] as Dostawca,
      konto: konta.find((k) => k.id === aktywneKonto),
      inne: konta.filter((k) => k.id !== aktywneKonto && polaczoneKonto(k)),
      polacz: () => polaczPonownieKonto(aktywneKonto),
    },
    napraw: naprawPolaczenie,
    wysilek,
    setWysilek,
    katalog: (id) => katalogi[id] ?? null,
    wybor: (id) => wybory[id] ?? wyborZKomputera(id),
    setWybor: ustawWybor,
    aplikacje,
    pliki,
    dodajKonto: () => setDodajKonto(true),
    idzUstawienia,
    bezKonta: trzebaPolaczyc(prawdziwyKamil() && !pilotAktywny(), kontaWczytane, konta),
    polaczono: (dostawca, konto) => {
      wybierzKonto(idKonta(dostawca, konto));
      void odswiezKonta();
      kontoPolaczone(idKonta(dostawca, konto));
      toast(dostawca === 'lokalny' ? T.konta.lokalny.pracuje(nazwaProgramu(konto)) : ta.polaczonoKonto(DOSTAWCA[dostawca as Dostawca].nazwa));
    },
  };

  const ustawKom = (id: KomId, p: Partial<StanKom>) => setKomStan((x) => ({ ...x, [id]: { ...x[id], ...p } }));
  const ustCtx: UstCtx = {
    pokazKamilowi,
    ustawKom,
    s,
    set,
    prefs,
    ustaw: ustawPrefs,
    konta,
    setKonta,
    odswiezKonta,
    kontoPolaczone,
    aktywneKonto,
    setAktywneKonto: wybierzKonto,
    aplikacje,
    setAplikacje,
    wygaslo,
    kom: komStan,
    onKomunikator: (id) => {
      setKom(id);
      setSekcja('komunikator');
    },
    domyslnie,
    setDomyslnie,
    noweFakty: zapamietane(zlecenia),
    liczbaZlecen: zlecenia.filter((z) => z.wlasciciel === 'ty').length,
    zalogujPonownie: (k) => setDodajKonto(k),
    archiwum: zlecenia.filter((z) => z.archiwum).map((z) => ({ id: z.id, tytul: z.tytul })),
    przywroc: (id) => zmien(id, () => ({ archiwum: false })),
    otworzZlecenie: (id) => otworz(id),
    poprosKamila: (zdanie) => {
      SZKIC_STARTU = wstawZdanie(SZKIC_STARTU, zdanie);
      otworz(null);
    },
    zacznij: ({ tekst, umiejetnosc }) => {
      // To, co już jest w polu (tekst, pliki, „Powtarzaj”), zostaje.
      if (tekst) SZKIC_STARTU = wstawZdanie(SZKIC_STARTU, tekst);
      if (umiejetnosc) {
        const w = DODATKI_POLA.get('start') ?? { pliki: [], powtarzaj: null, narzedzia: [] };
        const chip = chipUmiejetnosci(umiejetnosc);
        DODATKI_POLA.set('start', { ...w, narzedzia: [...w.narzedzia.filter((n) => n.id !== chip.id), chip] });
      }
      otworz(null);
    },
    toast,
    idz: idzUstawienia,
  };

  const ciagnij = (e: ReactPointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const x0 = e.clientX;
    const w0 = szer;
    const ruch = (ev: PointerEvent) => setSzer(Math.min(PANEL_MAX, Math.max(PANEL_MIN, w0 + ev.clientX - x0)));
    const stop = () => {
      window.removeEventListener('pointermove', ruch);
      window.removeEventListener('pointerup', stop);
      window.removeEventListener('pointercancel', stop);
      document.body.classList.remove('ka-ciagne');
    };
    window.addEventListener('pointermove', ruch);
    window.addEventListener('pointerup', stop);
    window.addEventListener('pointercancel', stop);
    document.body.classList.add('ka-ciagne');
  };

  const naRail = (sek: Sekcja) => {
    setSekcja(sek);
    setBoczny(true);
    if (sek === 'zlecenia') setGlowny('watek');
  };
  const naRailRef = useRef(naRail);
  naRailRef.current = naRail;

  // Miejsca na pasku ikon. Tylko to, co tu naprawdę działa; układ i „…”: PasekBoczny.tsx.
  const pozOtworz = (onClick: () => void) => ({ id: 'otworz', nazwa: T.menuElementow.otworz, onClick });
  const noweZlecenie = { id: 'nowe', nazwa: ta.noweZlecenie, ikona: <NotePencil size={16} />, onClick: () => otworz(null) };
  const szukajWszedzie = { id: 'szukaj', nazwa: T.szukaj.szukaj, ikona: <MagnifyingGlass size={16} />, onClick: () => setSzukaj(true) };
  const doUstawien = (st: StronaUst, ikona: ReactNode, nazwa: string) => ({ id: st, nazwa, ikona, onClick: () => idzUstawienia(st) });
  const nazwyUst = T.ustawienia.nav.pozycje;
  const menuSekcji: Record<(typeof SEKCJE)[number]['id'], () => ListaMenu> = {
    zlecenia: () => [noweZlecenie, szukajWszedzie],
    zaplanowane: () => [
      {
        id: 'nowe',
        nazwa: T.zaplanowane.noweZadanie,
        ikona: <Plus size={16} />,
        onClick: () => {
          naRail('zaplanowane');
          setRutynaId(null);
          setSzuflada(false);
        },
      },
      rutynyNaZywo && {
        id: 'obserwuj',
        nazwa: T.zaplanowane.obserwuje.nowe,
        ikona: <Oko size={16} />,
        onClick: () => {
          naRail('zaplanowane');
          setRutynaId(NOWE_OBSERWOWANIE);
          setSzuflada(false);
        },
      },
    ],
    panele: () => [{ id: 'nowy', nazwa: T.panele.nowy, ikona: <Plus size={16} />, onClick: () => ustCtx.zacznij({ tekst: T.panele.nowyTekst }) }],
    pliki: () =>
      (['kamil', ...(usunietePliki.length ? ['usuniete' as const] : [])] as const).map((f) => ({
        id: f,
        nazwa: T.pliki.filtry[f],
        ikona: f === 'usuniete' ? <Trash size={16} /> : <Iskry size={16} />,
        onClick: () => {
          naRail('pliki');
          setFiltrPlikow(f);
          setSzuflada(false);
        },
      })),
    wiedza: () => WIEDZA_NAV.filter((w) => w.id === 'listy' || w.id === 'instrukcje').map((w) => doUstawien(w.id, w.ikona, w.nazwa)),
  };
  const miejsca: Miejsce[] = [
    ...SEKCJE.map((n): Miejsce => {
      // Spisu rozmów nie widać (inna sekcja albo zwinięty panel): kropka nowego wyniku przechodzi na jego ikonę.
      const nowy = n.id === 'zlecenia' && jestNowy && !(sekcja === 'zlecenia' && boczny);
      return {
        ...n,
        grupa: 'gora',
        otwarte: sekcja === n.id,
        otworz: () => naRail(n.id),
        znaczek: nowy && <i className="ka-rail-nowy" aria-hidden="true" />,
        wazne: nowy ? { rodzaj: 'nowe', opis: ta.menuZlecenia.nowyWynik } : undefined,
        menu: () => [pozOtworz(() => naRail(n.id)), ...menuSekcji[n.id]()],
        waga: 0,
      };
    }),
    ...(przegladarka.jest
      ? ([
          { id: 'okno', grupa: 'gora', nazwa: ta.rail.okno, ikona: <Globus size={20} />, otwarte: false, otworz: przegladarka.pokaz, menu: () => [pozOtworz(przegladarka.pokaz), doUstawien('hasla', <Klucz size={16} />, ta.rail.hasla)], waga: 1 },
          {
            id: 'hasla',
            grupa: 'gora',
            nazwa: ta.rail.hasla,
            ikona: <Klucz size={20} />,
            otwarte: sekcja === 'ustawienia' && strona === 'hasla',
            otworz: () => idzUstawienia('hasla'),
            menu: () => [
              pozOtworz(() => idzUstawienia('hasla')),
              {
                id: 'dodaj',
                nazwa: ta.pasek.dodajHaslo,
                onClick: () => {
                  idzUstawienia('hasla');
                  skoczDo('haslo', 120);
                },
              },
            ],
            waga: 1,
          },
        ] satisfies Miejsce[])
      : []),
    ...(['slack', 'teams', 'telegram', 'discord'] as KomId[])
      .filter((id) => id !== 'teams' || TEAMS_GOTOWY || komStan.teams.polaczony)
      .map((id): Miejsce => {
        const stan = komStan[id];
        const otworzKom = () => {
          setKom(id);
          naRail('komunikator');
        };
        return {
          id,
          grupa: 'dol',
          nazwa: KOM[id].nazwa,
          ikona: <BrandColor id={id} size={18} />,
          otwarte: sekcja === 'komunikator' && kom === id,
          otworz: otworzKom,
          znaczek: <i className={!stan.polaczony ? 'ka-rail-plus' : stan.problem ? 'ka-rail-uwaga' : 'ka-rail-ok'} aria-hidden="true" />,
          wazne: stan.polaczony && stan.problem ? { rodzaj: 'problem', opis: ta.rail.nieDociera } : undefined,
          menu: () =>
            czynnosciKomunikatora({
              id,
              stan,
              ustaw: (p) => ustawKom(id, p),
              toast,
              onOtworz: () => {
                otworzKom();
                setSzuflada(false);
              },
            }),
          waga: stan.polaczony ? 0 : 3,
        };
      }),
    ...(wAplikacji()
      ? ([{ id: 'telefon', grupa: 'dol', nazwa: ta.rail.telefon, ikona: <Telefon size={20} />, otwarte: oknoTelefonu, otworz: () => setOknoTelefonu(true), menu: () => [pozOtworz(() => setOknoTelefonu(true))], waga: 2 }] satisfies Miejsce[])
      : []),
  ];

  return (
    <Kontekst.Provider value={ctx}>
      <ZgodaKontekst.Provider value={{ popraw }}>
      <SerwerPodReka otworz={serwer.otworz}>
      <div
        inert={serwer.otwarta || ekranLaczenia !== null}
        className={`ka${boczny ? '' : ' is-narrow'}${szuflada ? ' is-drawer' : ''}${prefs.gestosc === 'zwarta' ? ' is-dense' : ''}`}
        data-motyw={ciemny ? 'ciemny' : 'jasny'}
        data-akcent={prefs.akcent}
        data-tekst={prefs.tekst}
        style={{ '--k-panel': `${szer}px` } as CSSProperties}
      >
        <div className="ka-nav" ref={nawigacja}>
          <PasekBoczny
            pasek={pasek}
            miejsca={miejsca}
            toast={toast}
            logo={
              <ZMenu nazwa="OpenKamil" menu={() => [noweZlecenie, szukajWszedzie, ...pozPrzywroc(pasek)]}>
                <button type="button" className="ka-rail-logo" onClick={() => otworz(null)} aria-label={ta.noweZlecenie} title={ta.noweZlecenie}>
                  <Tile size={28} />
                </button>
              </ZMenu>
            }
          >
            {!boczny && wejscieSerwera && (
              <ZMenu nazwa={nazwaWejscia()} menu={() => [pozOtworz(serwer.otworz), ...pozPrzywroc(pasek)]}>
                <IkonaPaska nazwa={nazwaWejscia()} onClick={serwer.otworz}>
                  <HardDrives size={20} />
                </IkonaPaska>
              </ZMenu>
            )}
            <ZMenu
              nazwa={ta.sekcje.ustawienia}
              menu={() => [
                pozOtworz(() => naRail('ustawienia')),
                doUstawien('wyglad', <Paleta size={16} />, nazwyUst.wyglad.nazwa),
                doUstawien('kontaai', <Iskry size={16} />, nazwyUst.kontaai.nazwa),
                doUstawien('zespol', <UsersThree size={16} />, nazwyUst.zespol.nazwa),
                ...pozPrzywroc(pasek),
              ]}
            >
              <IkonaPaska nazwa={ta.sekcje.ustawienia} otwarte={sekcja === 'ustawienia' && strona !== 'uzycie'} onClick={() => naRail('ustawienia')}>
                <GearSix size={20} />
              </IkonaPaska>
            </ZMenu>
            {konta.length > 0 && klopot !== 'brak' && (
              <ZMenu nazwa={nazwyUst.uzycie.nazwa} menu={() => [pozOtworz(() => idzUstawienia('uzycie')), doUstawien('kontaai', <Iskry size={16} />, nazwyUst.kontaai.nazwa), ...pozPrzywroc(pasek)]}>
                <Pierscien konto={konta.find((k) => k.id === aktywneKonto) ?? konta[0]} on={sekcja === 'ustawienia' && strona === 'uzycie'} onClick={() => idzUstawienia('uzycie')} />
              </ZMenu>
            )}
            <MenuProfilu s={s} prefs={prefs} ustaw={ustawPrefs} idz={idzUstawienia} toast={toast} />
          </PasekBoczny>

          <aside className="ka-side" aria-label={TYTUL[sekcja]}>
            <div className="ka-side-head">
              <span className="ka-brand">{TYTUL[sekcja]}</span>
              {sekcja === 'zlecenia' && (
                <button type="button" className="ka-ib" onClick={() => setSzukaj(true)} aria-label={ta.rail.szukaj(skrot('K'))} title={ta.rail.szukaj(skrot('K'))}>
                  <MagnifyingGlass size={19} />
                </button>
              )}
              <button type="button" className="ka-ib" onClick={() => (szuflada ? setSzuflada(false) : setBoczny(false))} aria-label={szuflada ? ta.rail.zamknijMenu : ta.rail.zwinPanel}>
                {szuflada ? <X size={19} /> : <SidebarSimple size={19} />}
              </button>
            </div>

            {sekcja === 'zlecenia' && (
              <PanelZlecen
              czekaNaRozmowy={czekaNaRozmowy}
              starsze={pilotAktywny() && rozmowy.razem > ROZMOWY_NA_TELEFONIE}
                s={s}
                zlecenia={zlecenia}
                aktywne={glowny === 'watek' ? aktywne : '—'}
                glowny={glowny}
                filtr={filtr}
                setFiltr={setFiltr}
                projekty={projekty}
                setProjekty={setProjekty}
                toast={toast}
                onPick={otworz}
                onZespol={() => {
                  setGlowny('zespol');
                  setSzuflada(false);
                }}
                onZapros={() => {
                  setSekcja('ustawienia');
                  setStrona('zespol');
                  setSzuflada(false);
                }}
                onDolacz={dolacz}
                zmien={zmien}
                onUsun={usun}
                onUdostepnij={setOkno}
                onNoweWProjekcie={(pid) => {
                  otworz(null);
                  setProjektNowego(pid);
                }}
              />
            )}
            {sekcja === 'zaplanowane' && (
              <PanelRutyn
                rutyny={rutyny}
                wybrana={rutynaId}
                stoi={stoi}
                naZywo={rutynyNaZywo}
                stan={stanRutyn}
                onPonow={odswiezRutyny}
                onWybierz={(id) => {
                  setRutynaId(id);
                  setSzuflada(false);
                }}
                menu={czynnosciRutyny}
              />
            )}
            {sekcja === 'panele' && <KolumnaPaneli stan={panele} onWybrany={() => setSzuflada(false)} toast={toast} zacznij={ustCtx.zacznij} />}
            {sekcja === 'pliki' && (
              <PanelPlikow
                filtr={filtrPlikow}
                pliki={pliki}
                usunietych={usunietePliki.length}
                onFiltr={(f) => {
                  setFiltrPlikow(f);
                  setSzuflada(false);
                }}
              />
            )}
            {sekcja === 'komunikator' && (
              <div className="ka-side-scroll">
                <ul>
                  {(['slack', 'teams', 'telegram', 'discord'] as KomId[]).filter((id) => id !== 'teams' || TEAMS_GOTOWY || komStan.teams.polaczony).map((id) => (
                    <li key={id} className="ka-item">
                      <button
                        type="button"
                        className={`ka-chat is-two${kom === id ? ' is-on' : ''}`}
                        onClick={() => {
                          setKom(id);
                          setSzuflada(false);
                        }}
                      >
                        <span className="ka-chat-st">
                          <BrandColor id={id} size={18} />
                        </span>
                        <span>
                          <b>{KOM[id].nazwa}</b>
                          <small>{komStan[id].polaczony ? (komStan[id].problem ? ta.rail.nieDociera : ta.rail.polaczono) : ta.rail.niePolaczono}</small>
                        </span>
                      </button>
                      <MenuKomunikatora
                        id={id}
                        stan={komStan[id]}
                        ustaw={(p) => ustawKom(id, p)}
                        toast={toast}
                        onOtworz={() => {
                          setKom(id);
                          setSzuflada(false);
                        }}
                      />
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {sekcja === 'wiedza' && (
              <WiedzaNav
                strona={stronaW}
                onStrona={(st) => {
                  setStronaW(st);
                  setListaW(null);
                  setSzuflada(false);
                }}
              />
            )}
            {sekcja === 'ustawienia' && (
              <UstawieniaNav
                s={s}
                strona={strona}
                onStrona={(st) => {
                  setStrona(st);
                  setSzuflada(false);
                }}
              />
            )}
            {(sekcja === 'zlecenia' || sekcja === 'zaplanowane') && naZywo() && <PodpowiedzSerwera />}
            {/* W Ustawieniach to samo wejście stoi na górze spisu i znajduje je wyszukiwarka. */}
            {sekcja !== 'ustawienia' && <WejscieSerwera stale />}
            <div
              className="ka-resize"
              role="separator"
              aria-orientation="vertical"
              aria-label={ta.rail.szerokosc}
              aria-valuemin={PANEL_MIN}
              aria-valuemax={PANEL_MAX}
              aria-valuenow={szer}
              tabIndex={0}
              onPointerDown={ciagnij}
              onDoubleClick={() => setSzer(PANEL_START)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowLeft') setSzer((w) => Math.max(PANEL_MIN, w - 16));
                if (e.key === 'ArrowRight') setSzer((w) => Math.min(PANEL_MAX, w + 16));
              }}
            />
          </aside>
        </div>
        {szuflada && <div className="ka-scrim" onClick={() => setSzuflada(false)} />}

        <main className="ka-main" inert={szuflada || undefined}>
          <header className="ka-top">
            <button type="button" className="ka-ib ka-only-phone" ref={przyciskMenu} onClick={() => setSzuflada(true)} aria-label={jestNowy ? `${ta.rail.menu}: ${ta.menuZlecenia.nowyWynik}` : ta.rail.menu} aria-expanded={szuflada}>
              <List size={20} />
              {jestNowy && <i className="ka-rail-nowy" aria-hidden="true" />}
            </button>
            {!boczny && (
              <button type="button" className="ka-ib ka-only-wide" onClick={() => setBoczny(true)} aria-label={ta.rail.pokazPanel}>
                <SidebarSimple size={20} />
              </button>
            )}
            {!boczny && sekcja === 'zlecenia' && (
              <button type="button" className="ka-ib ka-only-wide" onClick={() => otworz(null)} aria-label={ta.noweZlecenie}>
                <NotePencil size={20} />
              </button>
            )}
            <div className="ka-top-title">
              {sekcja === 'zlecenia' && glowny === 'watek' && aktualne ? (
                <>
                  {/* Nagłówek widoku rozmowy dla czytnika ekranu i nawigacji nagłówkami. */}
                  <h1 className="ka-top-h">{aktualne.tytul}</h1>
                  <span className={`ka-status is-${stanZlecenia(aktualne)}`}>
                    <StatusIkona status={stanZlecenia(aktualne)} mnie={aktualne.status !== 'czeka' || czekaNaMnie(aktualne)} cicho />
                    {stanZlecenia(aktualne) === 'czeka' && !czekaNaMnie(aktualne) ? ta.czekaNaDecyzje : STATUS_TXT[stanZlecenia(aktualne)]}
                  </span>
                </>
              ) : null}
            </div>
            <span className="ka-top-gap" />
            {stanPilota && <PasekPilota stan={stanPilota} />}
            {sekcja === 'zlecenia' && glowny === 'watek' && aktualne && (
              <button type="button" className="ka-ib" onClick={otworzZnajdz} aria-label={T.znajdz.lupa(skrot('F'))} title={T.znajdz.lupa(skrot('F'))}>
                <MagnifyingGlass size={19} />
              </button>
            )}
            {sekcja === 'zlecenia' && glowny === 'watek' && aktualne && (
              <button
                type="button"
                className={`ka-share${aktualne.dostep === 'ja' ? '' : ' is-shared'}`}
                onClick={() => setOkno(aktualne.id)}
                aria-haspopup="dialog"
                aria-label={aktualne.dostep === 'ja' ? ta.udostepnijZlecenie : ta.ktoWidzi(DOSTEP[aktualne.dostep].nazwa, osobyTxt(aktualne.osoby.length))}
              >
                {aktualne.dostep === 'ja' ? (
                  <>
                    <Lock size={16} />
                    <span className="ka-share-txt">{ta.udostepnij}</span>
                  </>
                ) : (
                  <>
                    <span className="ka-stack">
                      {aktualne.osoby.slice(0, 3).map((o) => (
                        <Awatar key={o} id={o} s={s} size={22} />
                      ))}
                    </span>
                    <span className="ka-share-txt">{aktualne.dostep === 'zespol' ? ta.zespol : aktualne.osoby.length}</span>
                  </>
                )}
              </button>
            )}
            {sekcja === 'zlecenia' && (
              <button type="button" className="ka-ib ka-only-phone" onClick={() => otworz(null)} aria-label={ta.noweZlecenie}>
                <NotePencil size={20} />
              </button>
            )}
          </header>
          {prawdziwyKamil() && <KartaZmiany wKoncie={sekcja === 'ustawienia' && strona === 'konto'} toast={toast} />}

          {sekcja === 'zlecenia' &&
            glowny === 'watek' &&
            (aktualne ? (
              <Watek key={aktualne.id} s={s} z={aktualne} teraz={teraz[aktualne.id]} szukane={szukane?.zlecenie === aktualne.id ? szukane : null} zmien={zmien} onZatrzymaj={prawdziwyKamil() ? () => zatrzymajPrace(aktualne.id) : undefined} onSend={(t, p, f, n) => wyslij(zCalaOdpowiedzia(t, aktualne.msgs, T.menuTresci.zdanie.doWyslania), p, f, aktualne.id, null, n)} rutyny={rutyny} onCofnij={cofnijRutyne} onNapraw={(mid, pomin) => napraw(aktualne.id, mid, pomin)} onPolacz={polaczPonownieKonto} onPoczta={() => idzUstawienia('poczta')} onZmienZadanie={(uwaga, polecenie) => wyslij(uwaga, null, undefined, aktualne.id, null, undefined, polecenie)} onWznow={(polecenie) => wyslij(WIADOMOSC_PO_GOTOWE, null, undefined, aktualne.id, null, undefined, polecenie)} onDokoncz={(zatrzymane) => wyslij(zatrzymane ? ta.watek.wznow : ta.watek.dokoncz, null, undefined, aktualne.id, null, undefined, zatrzymane ? ta.watek.wznowPolecenie : ta.watek.dokonczPolecenie)}
                toast={toast}
                modele={modeleKonta()}
                onJeszczeRaz={(t, p, n, model) => wyslij(t, null, p, aktualne.id, null, n, undefined, model)}
                onRegularnie={(prosba, mid) => {
                  setWzorZadania({ opis: prosba, nazwa: tytulZ(prosba, 48), n: msgId(), zlecenie: aktualne.id, ...plikiProsby(aktualne.msgs, mid) });
                  setRutynaId(null);
                  setSekcja('zaplanowane');
                }}
                onRozgalez={(mid) => rozgalez(aktualne, mid)}
                onFormularz={() => void rozmowy.teraz()}
              />
            ) : (
              <Pulpit
                s={s}
                zespol={[komStan.slack, komStan.teams].some((k) => k.polaczony && !k.problem)}
                zlecenia={zlecenia}
                teraz={teraz}
                onSend={(t, p, f, n) => wyslij(t, p, f, null, projektNowego, n)}
                onOpen={otworz}
                projekt={projekty.find((p) => p.id === projektNowego)?.nazwa}
                onBezProjektu={() => setProjektNowego(null)}
              />
            ))}
          {sekcja === 'zlecenia' && glowny === 'zespol' && <ZleceniaZespolu s={s} zlecenia={zlecenia} onDolacz={dolacz} onOtworz={otworz} />}
          {sekcja === 'zaplanowane' && (
            <RutynaWidok
              key={rutynaId ?? `nowa${wzorZadania?.n ?? ''}`}
              wzor={wzorZadania ?? undefined}
              rutyna={rutyny.find((r) => r.id === rutynaId) ?? null}
              stoi={rutynaId ? stoi[rutynaId] : undefined}
              chat={chatNazwa}
              naZywo={rutynyNaZywo}
              obserwowanie={rutynyNaZywo && rutynaId === NOWE_OBSERWOWANIE}
              propozycje={rutynaId === PROPOZYCJE}
              komunikator={pilotAktywny() ? !!stanPilota?.slack : komStan[s.chat === 'teams' ? 'teams' : 'slack'].polaczony}
              zadania={rutyny.filter((r) => r.naZywo && !r.naZywo.zrobione)}
              onZmien={zmienRutyne}
              onUsun={usunRutyne}
              onDodaj={(r) => {
                if (rutynyNaZywo) return dodajNaZywo(r);
                setRutyny((all) => [...all, r]);
                setRutynaId(r.id);
                toast(r.sam ? ta.rutyny.zapisanoSam(r.kiedy) : ta.rutyny.zapisano);
              }}
              onUruchom={uruchomRutyne}
              onOdswiez={odswiezRutyny}
              onLista={(id) => {
                setListaW(id);
                setStronaW('listy');
                setSekcja('wiedza');
              }}
              onPlik={wAplikacji() && !pilotAktywny() ? plikiRutyny : undefined}
              onPokazPlik={pilotAktywny() ? undefined : ({ klucz, nazwa, rozmiar }) => setPodgladPliku({ klucz, nazwa, rozmiar })}
              onNapraw={rutynyNaZywo ? undefined : (id) => otworz(rutyny.find((r) => r.id === id)?.zlecenieId ?? id)}
              onUstawienia={() => idzUstawienia('automatyzacje')}
            />
          )}
          {sekcja === 'panele' && (
            <Panele
              stan={panele}
              onLista={(id) => {
                setListaW(id);
                setStronaW('listy');
                setSekcja('wiedza');
              }}
              toast={toast}
              zacznij={ustCtx.zacznij}
              onPopros={(tekst, wpisane) => {
                wyslij(tekst, undefined, undefined, null, null, undefined, undefined, undefined, undefined, wpisane);
                setSekcja('zlecenia');
                setGlowny('watek');
              }}
            />
          )}
          {sekcja === 'pliki' && filtrPlikow === 'usuniete' && <UsunieteWidok pliki={usunietePliki} onPrzywroc={przywrocPliki} onNaZawsze={usunPlikiNaZawsze} />}
          {sekcja === 'pliki' && filtrPlikow !== 'usuniete' && <PlikiWidok
              filtr={filtrPlikow}
              pliki={pliki}
              onBlad={toast}
              onPlik={otworzPlik}
              onUsun={wAplikacji() && !pilotAktywny() ? usunPliki : undefined}
              onZachowaj={wAplikacji() && !pilotAktywny() ? zachowajPliki : undefined}
              onPrzenies={wAplikacji() && !pilotAktywny() ? przeniesPliki : undefined}
              onPdf={wAplikacji() && !pilotAktywny() ? plikNaPdf : undefined}
            />}
          {sekcja === 'komunikator' && (
            <Komunikator
              key={kom}
              id={kom}
              stan={komStan[kom]}
              ustaw={(p) => ustawKom(kom, p)}
              firma={s.firma}
              toast={toast}
            />
          )}
          {sekcja === 'wiedza' && <WiedzaStrona strona={stronaW} lista={listaW} c={ustCtx} />}
          {sekcja === 'ustawienia' && (strona === 'uzycie' ? <Uzycie s={s} zlecenia={zlecenia} onOpen={otworz} /> : <UstawieniaStrona strona={strona} c={ustCtx} />)}
        </main>
        {oknoZ && <OknoDostepu s={s} z={oknoZ} onZmien={(f) => zmien(oknoZ.id, f)} onClose={() => setOkno(null)} />}
        {oknoTelefonu && (noweLaczenie ? <DodajTelefon onClose={() => setOknoTelefonu(false)} /> : <OknoTelefonu onClose={() => setOknoTelefonu(false)} />)}
        {prawdziwyKamil() && <OknaLaczenia dziala={!pilotAktywny() || !!stanPilota?.umie?.includes('urzadzenia')} toast={toast} />}
        <CoNowego />
        {szukaj && (
          <Szukaj
            zlecenia={zlecenia.map((z) => ({ id: z.id, tytul: z.tytul, kiedy: opisSkad(z), tresc: z.msgs.map((m) => ('tekst' in m ? m.tekst : '')).join(' '), ikona: <KanalIkona k={z.kanal} size={16} /> }))}
            strony={SEKCJE}
            rutyny={rutyny}
            pliki={pliki}
            onStrona={naRail}
            onZlecenie={otworz}
            onNowe={() => otworz(null)}
            onSerwer={serwer.otworz}
            onRutyna={(id) => {
              setRutynaId(id);
              naRail('zaplanowane');
            }}
            onPlik={(p) => (p.klucz ? otworzPlik(p) : naRail('pliki'))}
            onUstawienia={idzUstawienia}
            onClose={() => setSzukaj(false)}
          />
        )}
        {podgladPliku && (
          <PodgladPliku
            p={podgladPliku}
            onZlecenie={
              podgladPliku.zlecenie && zlecenia.some((z) => z.id === podgladPliku.zlecenie)
                ? () => {
                    otworz(podgladPliku.zlecenie!);
                    setPodgladPliku(null);
                  }
                : undefined
            }
            onClose={() => setPodgladPliku(null)}
          />
        )}
        {pokazuje && (
          <PokazKamilowi
            onClose={() => setPokazuje(false)}
            onPolecenie={(polecenie) => {
              setPokazuje(false);
              otworz(null);
              wyslij(T.pokaz.wiadomosc, null, undefined, null, null, undefined, polecenie);
            }}
          />
        )}
        {dodajKonto && (
          <DodajKonto
            email={s.email}
            ponownie={typeof dodajKonto === 'object' ? dodajKonto : undefined}
            pytajONazwe={pytajONazwe(konta, typeof dodajKonto === 'object')}
            onClose={() => setDodajKonto(false)}
            onDodaj={(k) => {
              // Ponowne logowanie zostawia konto na jego miejscu na liście i nie zmienia domyślnego.
              setKonta((all) => (all.some((x) => x.id === k.id) ? all.map((x) => (x.id === k.id ? k : x)) : [...all, k]));
              // Kolejne konto nie odbiera pracy temu, które działa: na nowe człowiek przechodzi sam.
              const obecne = konta.find((x) => x.id === aktywneKonto && polaczoneKonto(x) && x.id !== k.id);
              if (typeof dodajKonto !== 'object' && !obecne) wybierzKonto(k.id);
              setDodajKonto(false);
              void odswiezKonta();
              kontoPolaczone(k.id);
              toast(typeof dodajKonto === 'object' ? ta.polaczonoPonownie(DOSTAWCA[k.dostawca].nazwa, k.nazwa) : ta.dodanoKonto(DOSTAWCA[k.dostawca].nazwa, k.nazwa, obecne ? `${DOSTAWCA[obecne.dostawca].nazwa} · ${obecne.nazwa}` : null));
            }}
          />
        )}
        {/* Kontener ogłoszeń jest zawsze w drzewie, żeby czytnik ekranu na pewno przeczytał nowy komunikat. */}
        <div className="ka-toast-live" role="status" aria-live="polite">
          {komunikat && (
            <div className="ka-toast" key={komunikat.n}>
              <span>{komunikat.tekst}</span>
              {komunikat.cofnij && (
                <button
                  type="button"
                  className="ka-toast-btn"
                  onClick={() => {
                    komunikat.cofnij?.();
                    setKomunikat(null);
                  }}
                >
                  {ta.cofnij}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      {serwer.otwarta && <EkranSerwera ciemny={ciemny} zamknij={serwer.zamknij} />}
      {ekranLaczenia && <EkranLaczeniaNad co={ekranLaczenia} ciemny={ciemny} />}
      </SerwerPodReka>
      </ZgodaKontekst.Provider>
    </Kontekst.Provider>
  );
}

/* ---------- kolumna ikon: limit i profil ---------- */

/** Kółko limitu jak w ChatGPT: ile limitu konta AI zużyte (wyższe z okien: tydzień albo 5 godzin). Klik otwiera Użycie. */
function Pierscien({ konto, on, onClick }: { konto: KontoAI; on: boolean; onClick: () => void }) {
  // Wskaźnik limitu, nie kółko ładowania: pełny tor, liczba w środku i bez obrotu.
  const r = 15.5;
  const obw = 2 * Math.PI * r;
  const p = konto.limit < 0 ? 0 : konto.limit;
  const opis = ta.rail.limit(DOSTAWCA[konto.dostawca].nazwa, opisLimitu(konto));
  if (!limitZnany(konto.limit))
    return (
      <button type="button" className={`ka-rail-btn${on ? ' is-on' : ''}`} onClick={onClick} aria-label={opis} data-tip={opis}>
        <Gauge size={20} aria-hidden="true" />
      </button>
    );
  return (
    // Procent limitu w większym kółku (pełna nazwa z „%” w etykiecie i podpowiedzi); im bliżej końca, tym cieplejszy kolor.
    <button type="button" className={`ka-rail-btn ka-ring${on ? ' is-on' : ''}${p >= 90 ? ' is-full' : p >= 70 ? ' is-high' : ''}${konto.limit < 0 ? ' is-empty' : ''}`} onClick={onClick} aria-label={opis} data-tip={opis}>
      <svg width="36" height="36" viewBox="0 0 36 36" aria-hidden="true">
        <circle cx="18" cy="18" r={r} className="ka-ring-track" />
        <circle cx="18" cy="18" r={r} className="ka-ring-fill" strokeDasharray={obw} strokeDashoffset={obw * (1 - p / 100)} />
      </svg>
      <span className="ka-ring-nr" aria-hidden="true">
        {Math.round(p)}
      </span>
    </button>
  );
}

function MenuProfilu({ s, prefs, ustaw, idz, toast }: { s: Setup; prefs: Prefs; ustaw: (p: Partial<Prefs>) => void; idz: (st: StronaUst) => void; toast: (t: string) => void }) {
  const [otw, setOtw] = useState(false);
  const zamknij = useCallback(() => setOtw(false), []);
  const ref = useZamykanie(otw, zamknij);
  const imie = useTwojeImie(s);
  const znak = imie ? imie.slice(0, 1).toUpperCase() : <Osoba size={14} aria-hidden="true" />;
  const pozycja = (ikona: ReactNode, nazwa: string, st: StronaUst, kotwica?: string) => (
    <MenuPoz
      ikona={ikona}
      nazwa={nazwa}
      onClick={() => {
        idz(st);
        setOtw(false);
        // „Pomoc i skróty” prowadzi od razu do skrótów, nie na górę ustawień.
        if (kotwica) window.setTimeout(() => document.getElementById(kotwica)?.scrollIntoView({ block: 'start' }), 60);
      }}
    />
  );
  return (
    <div className="ka-me-wrap" ref={ref}>
      <button type="button" className="ka-me" aria-label={ta.profil.etykieta(imie || ta.ty)} aria-haspopup="menu" aria-expanded={otw} onClick={() => setOtw(!otw)}
        // Prawy przycisk na profilu otwiera to samo menu co klik, jak przy reszcie ikon paska.
        onContextMenu={(e) => {
          e.preventDefault();
          setOtw(true);
        }}
        onKeyDown={(e) => {
          if (e.key !== 'ContextMenu' && !(e.key === 'F10' && e.shiftKey)) return;
          e.preventDefault();
          setOtw(true);
        }}
      >
        {znak}
      </button>
      {otw && (
        <div className="km is-profile" role="menu">
          <div className="km-who">
            <span className="ka-me is-lg">{znak}</span>
            <span>
              <b>{imie || ta.ty}</b>
              <small>{s.email || s.firma || ta.twojeKonto}</small>
            </span>
          </div>
          <MenuSep />
          {pozycja(<Iskry size={18} />, ta.profil.kontaAi, 'kontaai')}
          {pozycja(<Biblioteka size={18} />, ta.profil.personalizacja, 'personalizacja')}
          {pozycja(<GearSix size={18} />, ta.profil.ustawienia, 'ogolne')}
          <div className="km-row">
            <span className="km-ic">{prefs.motyw === 'ciemny' ? <Ksiezyc size={18} /> : <Slonce size={18} />}</span>
            <span className="km-txt">
              <b>{ta.profil.motyw}</b>
            </span>
            <Segmenty
              etykieta={ta.profil.motyw}
              wartosc={prefs.motyw}
              onZmien={(v) => ustaw({ motyw: v })}
              opcje={[
                { id: 'jasny', nazwa: <Slonce size={15} aria-label={ta.profil.jasny} /> },
                { id: 'ciemny', nazwa: <Ksiezyc size={15} aria-label={ta.profil.ciemny} /> },
                { id: 'system', nazwa: <Desktop size={15} aria-label={ta.profil.system} /> },
              ]}
            />
          </div>
          <MenuSep />
          {!pilotAktywny() && pozycja(<Pomoc size={18} />, ta.profil.pomoc, 'ogolne', 'skroty')}
          {!prawdziwyKamil() && (
            <MenuPoz
              ikona={<Wyloguj size={18} />}
              nazwa={ta.profil.wyloguj}
              onClick={() => {
                setOtw(false);
                toast(ta.profil.bezWylogowania);
              }}
            />
          )}
        </div>
      )}
    </div>
  );
}

/* ---------- panel zleceń: Moje i Zespół, przypięte, projekty, najnowsze ---------- */

/** W tej rozmowie (albo w zwiniętym projekcie) jest wynik, którego jeszcze nie było na ekranie. */
const KropkaNowego = () => (
  <span className="ka-chat-nowy" title={ta.menuZlecenia.nowyWynik}>
    <span className="ka-sr">{ta.menuZlecenia.nowyWynik}</span>
  </span>
);

/** Na dotyku długie przytrzymanie otwiera menu, a przeciąganie zaczyna się tym samym ruchem. „Przenieś” jest w menu. */
const DOTYK = window.matchMedia('(pointer: coarse)').matches;

function PozycjaZlecenia({
  z,
  on,
  zagniezdzone,
  projekty,
  onPick,
  zmien,
  onUsun,
  onUdostepnij,
  onNowyProjekt,
}: {
  z: Zlecenie;
  on: boolean;
  zagniezdzone?: boolean;
  projekty: Projekt[];
  onPick: (id: string) => void;
  zmien: (id: string, f: (z: Zlecenie) => Partial<Zlecenie>) => void;
  onUsun: (id: string) => void;
  onUdostepnij: (id: string) => void;
  onNowyProjekt: (zid: string) => void;
}) {
  const [edycja, setEdycja] = useState(false);
  const niedokonczone = useSyncExternalStore(obserwujNiewyslane, () => czekaNiewyslany(z.id));
  const nowy = useSyncExternalStore(obserwujNowe, () => noweWyniki().has(z.id));
  return (
    <li
      className="ka-item"
      draggable={!edycja && !DOTYK}
      onDragStart={(e) => {
        e.dataTransfer.setData('text/x-zlecenie', z.id);
        e.dataTransfer.effectAllowed = 'move';
      }}
    >
      {edycja ? (
        <input
          className={`ka-rename${zagniezdzone ? ' is-nested' : ''}`}
          autoFocus
          defaultValue={z.tytul}
          aria-label={ta.menuZlecenia.nowaNazwa}
          onFocus={(e) => e.currentTarget.select()}
          onBlur={(e) => {
            const t = e.currentTarget.value.trim();
            // Escape oznacza pole jako anulowane, więc blur przy znikaniu pola niczego nie zapisze.
            if (t && !e.currentTarget.dataset.anuluj) zmien(z.id, () => ({ tytul: t }));
            setEdycja(false);
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.currentTarget.blur();
            if (e.key === 'Escape') {
              e.stopPropagation(); // nie zamykaj przy okazji szuflady na telefonie
              e.currentTarget.dataset.anuluj = '1';
              e.currentTarget.blur();
            }
          }}
        />
      ) : (
        <button type="button" className={`ka-chat${on ? ' is-on' : ''}${zagniezdzone ? ' is-nested' : ''}${nowy ? ' is-nowy' : ''}`} onClick={() => onPick(z.id)}>
          <span className="ka-chat-st">{stanZlecenia(z) !== 'gotowe' ? <StatusIkona status={stanZlecenia(z)} mnie={z.status !== 'czeka' || czekaNaMnie(z)} /> : zagniezdzone ? null : <KanalIkona k={z.kanal} size={15} />}</span>
          <span title={z.tytul}>{z.tytul}</span>
          {niedokonczone && !on && (
            <span className="ka-chat-szkic" title={ta.menuZlecenia.niewyslane}>
              <PencilSimple size={14} aria-label={ta.menuZlecenia.niewyslane} />
            </span>
          )}
          {z.wyciszone && <DzwonekCisza size={14} className="ka-chat-shared" aria-label={ta.menuZlecenia.wyciszone} />}
          {z.dostep !== 'ja' && <UsersThree size={14} className="ka-chat-shared" aria-label={ta.menuZlecenia.udostepnione} />}
          {nowy && <KropkaNowego />}
        </button>
      )}
      {!edycja && (
        <MenuElementu
          etykieta={ta.menuZlecenia.wiecej(z.tytul)}
          pozycje={() => [
            {
              id: 'przypnij',
              ikona: z.przypiete ? <PinOff size={16} /> : <Pin size={16} />,
              nazwa: z.przypiete ? ta.menuZlecenia.odepnij : ta.menuZlecenia.przypnij,
              onClick: () => zmien(z.id, (x) => ({ przypiete: !x.przypiete })),
            },
            nowy
              ? { id: 'czytane', ikona: <Check size={16} />, nazwa: ta.menuZlecenia.przeczytane, onClick: () => odczytany(z.id) }
              : !on && { id: 'czytane', ikona: <Nieprzeczytane size={16} />, nazwa: ta.menuZlecenia.nieprzeczytane, onClick: () => oznaczNowy(z.id) },
            z.wyciszone
              ? { id: 'wycisz', ikona: <Dzwonek size={16} />, nazwa: ta.menuZlecenia.wlaczDzwiek, onClick: () => zmien(z.id, () => ({ wyciszone: undefined })) }
              : { id: 'wycisz', ikona: <DzwonekCisza size={16} />, nazwa: ta.menuZlecenia.wycisz, onClick: () => zmien(z.id, () => ({ wyciszone: true })) },
            { id: 'nazwa', ikona: <PencilSimple size={16} />, nazwa: ta.menuZlecenia.zmienNazwe, onClick: () => setEdycja(true) },
            {
              id: 'przenies',
              ikona: <Folder size={16} />,
              nazwa: ta.menuZlecenia.przenies,
              podmenu: [
                ...projekty.map((p) => ({
                  id: p.id,
                  ikona: <Folder size={16} />,
                  nazwa: p.nazwa,
                  wybrane: z.projekt === p.id,
                  onClick: () => zmien(z.id, () => ({ projekt: p.id, przypiete: false })),
                })),
                { id: 'nowy', ikona: <FolderPlus size={16} />, nazwa: ta.menuZlecenia.nowyProjekt, onClick: () => onNowyProjekt(z.id) },
                !!z.projekt && { id: 'wyjmij', ikona: <X size={16} />, nazwa: ta.menuZlecenia.wyjmij, onClick: () => zmien(z.id, () => ({ projekt: undefined })) },
              ],
            },
            { id: 'udostepnij', ikona: <UsersThree size={16} />, nazwa: ta.udostepnij, onClick: () => onUdostepnij(z.id) },
            '-',
            { id: 'archiwizuj', ikona: <Archiwum size={16} />, nazwa: ta.menuZlecenia.archiwizuj, onClick: () => zmien(z.id, () => ({ archiwum: true })) },
            { id: 'usun', ikona: <Trash size={16} />, nazwa: ta.menuZlecenia.usun, niebezpieczne: true, onClick: () => onUsun(z.id) },
          ]}
        />
      )}
    </li>
  );
}

function PanelZlecen({
  s,
  zlecenia,
  aktywne,
  glowny,
  filtr,
  setFiltr,
  projekty,
  setProjekty,
  toast,
  onPick,
  onZespol,
  onZapros,
  onDolacz,
  zmien,
  onUsun,
  onUdostepnij,
  onNoweWProjekcie,
  czekaNaRozmowy,
  starsze,
}: {
  s: Setup;
  zlecenia: Zlecenie[];
  /** Zleceń jeszcze nie wczytano, więc pusta lista nic nie znaczy. */
  czekaNaRozmowy: boolean;
  /** Telefon: na komputerze są jeszcze starsze rozmowy, niż widać tutaj. */
  starsze: boolean;
  aktywne: string | null;
  glowny: string;
  filtr: 'moje' | 'zespol';
  setFiltr: (f: 'moje' | 'zespol') => void;
  projekty: Projekt[];
  setProjekty: (f: (p: Projekt[]) => Projekt[]) => void;
  toast: Powiedz;
  onPick: (id: string | null) => void;
  onZespol: () => void;
  /** „Zaproś zespół”: Ustawienia › Zespół z linkiem do wklejenia w Slacku. */
  onZapros: () => void;
  onDolacz: (p: PrzykladZlecenia) => void;
  zmien: (id: string, f: (z: Zlecenie) => Partial<Zlecenie>) => void;
  onUsun: (id: string) => void;
  onUdostepnij: (id: string) => void;
  onNoweWProjekcie: (projektId: string) => void;
}) {
  const [nad, setNad] = useState<string | null>(null);
  const [edytowany, setEdytowany] = useState<string | null>(null);
  const nowe = useSyncExternalStore(obserwujNowe, () => noweWyniki());
  const moje = zlecenia.filter((z) => !z.archiwum && z.osoby.includes('ty'));
  const przypiete = moje.filter((z) => z.przypiete);
  const reszta = moje.filter((z) => !z.przypiete && !(z.projekt && projekty.some((p) => p.id === z.projekt)));
  // „Czeka na Ciebie” zbiera wszystko, co czeka, także z projektów i przypiętych. Po decyzji zlecenie zostaje tylko na swoim miejscu.
  const czeka = moje.filter(czekaNaMnie);
  const najnowsze = reszta.filter((z) => !czekaNaMnie(z));
  const zespolMoje = zlecenia.filter((z) => !z.archiwum && z.dostep !== 'ja');
  // Zlecenia zespołu z podglądu (przykładowe) nie pokazują się przy prawdziwym Kamilu.
  const doDolaczenia = prawdziwyKamil() ? [] : ZESPOLOWE.filter((p) => !zlecenia.some((z) => z.id === p.id) && p.dostep === 'zespol');
  const czekaN = czeka.length;

  const nowyProjekt = (zid?: string) => {
    const id = `p${msgId()}`;
    setProjekty((all) => [...all, { id, nazwa: ta.menuZlecenia.nowyProjekt, otwarty: true }]);
    if (zid) zmien(zid, () => ({ projekt: id, przypiete: false }));
    setEdytowany(id);
  };

  const upusc = (cel: { projekt?: string; przypiete?: boolean }) => ({
    onDragOver: (e: DragEvent<HTMLElement>) => {
      if (!e.dataTransfer.types.includes('text/x-zlecenie')) return;
      e.preventDefault();
      setNad(cel.projekt ?? (cel.przypiete ? 'przypiete' : 'najnowsze'));
    },
    onDragLeave: (e: DragEvent<HTMLElement>) => {
      if (!e.currentTarget.contains(e.relatedTarget as Node)) setNad(null);
    },
    onDrop: (e: DragEvent<HTMLElement>) => {
      const id = e.dataTransfer.getData('text/x-zlecenie');
      setNad(null);
      if (!id) return;
      // Przypięcie nie wyjmuje z projektu (tak samo jak „Przypnij” w menu). Upuszczenie na listę zdejmuje jedno i drugie.
      if (cel.przypiete) zmien(id, () => ({ przypiete: true }));
      else zmien(id, () => ({ projekt: cel.projekt, przypiete: false }));
    },
  });

  const poz = (z: Zlecenie, zagn = false) => (
    <PozycjaZlecenia
      key={z.id}
      z={z}
      on={z.id === aktywne}
      zagniezdzone={zagn}
      projekty={projekty}
      onPick={onPick}
      zmien={zmien}
      onUsun={onUsun}
      onUdostepnij={onUdostepnij}
      onNowyProjekt={nowyProjekt}
    />
  );

  return (
    <>
      <div className="ka-side-top">
        <button type="button" className={`ka-chat is-action${aktywne === null ? ' is-on' : ''}`} onClick={() => onPick(null)}>
          <span className="ka-chat-st">
            <NotePencil size={18} />
          </span>
          <span>{ta.noweZlecenie}</span>
          <kbd className="ka-kbd">{skrot('⇧', 'O')}</kbd>
        </button>
        <div className="ka-filter" role="group" aria-label={ta.panel.czyje}>
          <button type="button" aria-pressed={filtr === 'moje'} onClick={() => setFiltr('moje')}>
            <Osoba size={15} />
            {ta.panel.moje}
            {czekaN > 0 && (
              <i className="ka-filter-n is-wait">
                {czekaN}
                <span className="ka-sr">{ta.panel.czekaSr}</span>
              </i>
            )}
          </button>
          <button type="button" aria-pressed={filtr === 'zespol'} onClick={() => setFiltr('zespol')}>
            <UsersThree size={15} />
            {ta.panel.zespol}
            {zespolMoje.length + doDolaczenia.length > 0 && <i className="ka-filter-n">{zespolMoje.length + doDolaczenia.length}</i>}
          </button>
        </div>
      </div>

      <div className="ka-side-scroll">
        {filtr === 'moje' ? (
          <>
            {czeka.length > 0 && (
              <section className="ka-sec">
                <h2>{ta.panel.czeka}</h2>
                <ul>{czeka.map((z) => poz(z))}</ul>
              </section>
            )}
            <section className={`ka-sec${nad === 'przypiete' ? ' is-drop' : ''}`} {...upusc({ przypiete: true })}>
              <h2>{ta.panel.przypiete}</h2>
              {przypiete.length ? <ul>{przypiete.map((z) => poz(z))}</ul> : <p className="ka-side-empty">{ta.panel.przypnijPusto}</p>}
            </section>
            <section className="ka-sec">
              <h2 className="ka-sec-act">
                {ta.panel.projekty}
                <button type="button" className="ka-ib is-sm" onClick={() => nowyProjekt()} aria-label={ta.menuZlecenia.nowyProjekt} title={ta.menuZlecenia.nowyProjekt}>
                  <FolderPlus size={15} />
                </button>
              </h2>
              <ul>
                {projekty.map((p) => {
                  const w = moje.filter((z) => !z.przypiete && z.projekt === p.id);
                  return (
                    <li key={p.id} className={`ka-folder${nad === p.id ? ' is-drop' : ''}`} {...upusc({ projekt: p.id })}>
                      <div className="ka-item">
                        {edytowany === p.id ? (
                          <input
                            className="ka-rename"
                            autoFocus
                            defaultValue={p.nazwa}
                            aria-label={ta.panel.nazwaProjektu}
                            onFocus={(e) => e.currentTarget.select()}
                            onBlur={(e) => {
                              const t = e.currentTarget.value.trim();
                              if (t && !e.currentTarget.dataset.anuluj) setProjekty((all) => all.map((x) => (x.id === p.id ? { ...x, nazwa: t } : x)));
                              setEdytowany(null);
                            }}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') e.currentTarget.blur();
                              if (e.key === 'Escape') {
                                e.stopPropagation(); // nie zamykaj przy okazji szuflady na telefonie
                                e.currentTarget.dataset.anuluj = '1';
                                e.currentTarget.blur();
                              }
                            }}
                          />
                        ) : (
                          <button type="button" className="ka-chat" aria-expanded={p.otwarty} onClick={() => setProjekty((all) => all.map((x) => (x.id === p.id ? { ...x, otwarty: !x.otwarty } : x)))}>
                            <span className="ka-chat-st">{p.otwarty ? <FolderOpen size={17} /> : <Folder size={17} />}</span>
                            <span>{p.nazwa}</span>
                            {!p.otwarty && w.length > 0 && <small className="ka-count">{w.length}</small>}
                            {!p.otwarty && w.some((z) => nowe.has(z.id)) && <KropkaNowego />}
                          </button>
                        )}
                        <MenuElementu
                          etykieta={ta.menuZlecenia.wiecej(p.nazwa)}
                          pozycje={() => [
                            { id: 'nowe', ikona: <NotePencil size={16} />, nazwa: ta.panel.noweWProjekcie, onClick: () => onNoweWProjekcie(p.id) },
                            { id: 'nazwa', ikona: <PencilSimple size={16} />, nazwa: ta.menuZlecenia.zmienNazwe, onClick: () => setEdytowany(p.id) },
                            {
                              id: 'zwin',
                              ikona: p.otwarty ? <Folder size={16} /> : <FolderOpen size={16} />,
                              nazwa: p.otwarty ? ta.panel.zwin : ta.panel.rozwin,
                              onClick: () => setProjekty((all) => all.map((x) => (x.id === p.id ? { ...x, otwarty: !p.otwarty } : x))),
                            },
                            {
                              id: 'usun',
                              ikona: <Trash size={16} />,
                              nazwa: ta.panel.usunProjekt,
                              opis: ta.panel.usunProjektOpis,
                              niebezpieczne: true,
                              onClick: () => {
                                const byly = zlecenia.filter((z) => z.projekt === p.id).map((z) => z.id);
                                const i = projekty.findIndex((x) => x.id === p.id);
                                byly.forEach((id) => zmien(id, () => ({ projekt: undefined })));
                                setProjekty((all) => all.filter((x) => x.id !== p.id));
                                toast(ta.panel.usunietoProjekt(p.nazwa), () => {
                                  setProjekty((all) => (all.some((x) => x.id === p.id) ? all : [...all.slice(0, i), p, ...all.slice(i)]));
                                  // Rozmowa przeniesiona w międzyczasie gdzie indziej zostaje tam.
                                  byly.forEach((id) => zmien(id, (z) => (z.projekt ? {} : { projekt: p.id })));
                                });
                              },
                            },
                          ]}
                        />
                      </div>
                      {p.otwarty && (w.length ? <ul>{w.map((z) => poz(z, true))}</ul> : <p className="ka-side-empty is-nested">{ta.panel.przeciagnij}</p>)}
                    </li>
                  );
                })}
              </ul>
            </section>
            <section className={`ka-sec${nad === 'najnowsze' ? ' is-drop' : ''}`} {...upusc({})}>
              <h2>{ta.panel.najnowsze}</h2>
              {najnowsze.length ? <ul>{najnowsze.map((z) => poz(z))}</ul> : <p className="ka-side-empty">{czekaNaRozmowy ? ta.panel.wczytuje : zlecenia.some((z) => !z.archiwum) ? ta.panel.najnowszeReszta : ta.panel.najnowszePusto}</p>}
              {starsze && <p className="ka-side-empty">{ta.panel.starszeNaKomputerze}</p>}
            </section>
          </>
        ) : (
          <>
            <button type="button" className={`ka-chat is-action${glowny === 'zespol' ? ' is-on' : ''}`} onClick={onZespol}>
              <span className="ka-chat-st">
                <UsersThree size={17} />
              </span>
              <span>{ta.panel.wszystkieZespolu}</span>
            </button>
            <button type="button" className="ka-chat is-action" onClick={onZapros}>
              <span className="ka-chat-st">
                <UserPlus size={17} />
              </span>
              <span>{ta.panel.zapros}</span>
            </button>
            <section className="ka-sec">
              <h2>{ta.panel.wSrodku}</h2>
              {zespolMoje.length ? <ul>{zespolMoje.map((z) => poz(z))}</ul> : <p className="ka-side-empty">{czekaNaRozmowy ? ta.panel.wczytuje : ta.panel.brakWspolnych}</p>}
            </section>
            {doDolaczenia.length > 0 && (
              <section className="ka-sec">
                <h2>{ta.panel.mozeszDolaczyc}</h2>
                <ul>
                  {doDolaczenia.map((p) => (
                    <li key={p.id} className="ka-item">
                      <button type="button" className="ka-chat" onClick={() => onDolacz(p)} title={ta.panel.dolaczTytul(osoba(p.wlasciciel, s))}>
                        <span className="ka-chat-st">
                          <Awatar id={p.wlasciciel} s={s} size={18} />
                        </span>
                        <span>{p.tytul}</span>
                        <small className="ka-join">{ta.panel.dolacz}</small>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
    </>
  );
}

/* ---------- pole wpisu ---------- */

/** Załączniki, narzędzia i „Powtarzaj” w polu wpisu, zapamiętane per zlecenie do czasu wysłania. */
const DODATKI_POLA = new Map<string, { pliki: Plik[]; narzedzia: Narzedzie[]; powtarzaj: string | null; uwaga?: string }>();
/** Pola wpisu widoczne teraz na ekranie: dokładają do siebie plik i zdanie o nim. */
const POLA = new Map<string, (p: Plik[], zdanie?: string, uwaga?: string | null) => void>();
/** Pliki do pola tej rozmowy (albo „start”) i uwaga o tych, które nie weszły. Pole, którego nie ma na ekranie, znajdzie go po otwarciu. */
function dajDoPola(klucz: string, nowe: Plik[], zdanie?: string, uwaga?: string | null) {
  const pole = POLA.get(klucz);
  if (pole) return pole(nowe, zdanie, uwaga);
  if (zdanie && klucz === 'start') SZKIC_STARTU = wstawZdanie(SZKIC_STARTU, zdanie);
  const d = DODATKI_POLA.get(klucz) ?? { pliki: [], narzedzia: [], powtarzaj: null };
  const { pliki, ponad } = dolozPliki(d.pliki, nowe, MAX_PLIKOW);
  DODATKI_POLA.set(klucz, { ...d, pliki, uwaga: ponad ? ta.pole.zaDuzoPlikow(MAX_PLIKOW) : (uwaga ?? d.uwaga) });
}
/** Zdanie do pola wpisu; `poprzednie`: propozycja z kliknięcia przed nim, która może ustąpić miejsca. */
type Propozycja = {
  tekst: string;
  poprzednie?: string;
  /** Wiadomość tej osoby wzięta z powrotem do poprawienia, z plikami i narzędziami. Następna propozycja jej nie kasuje. */
  moja?: { pliki?: Plik[]; narzedzia?: string[] };
};
const nastepna = (p: Propozycja | undefined, tekst: string): Propozycja => ({ tekst, poprzednie: p?.moja ? undefined : p?.tekst });
/** Pliki do dołączenia drugi raz. Telefon i podgląd mają same nazwy, bo plik leży na komputerze. */
const plikiMojej = (pliki?: Plik[]) => (wAplikacji() && !pilotAktywny() ? plikiZPowrotem(pliki) : { pliki: pliki ?? [], brak: [] });

/** Wiadomości, które czekały w kolejce, gdy ktoś zamknął aplikację, wracają do pola swojej rozmowy. Wysyła je człowiek. */
function oddajKolejki() {
  let zapis: string | null = null;
  try {
    zapis = localStorage.getItem(KLUCZ_KOLEJKI);
    if (zapis) localStorage.removeItem(KLUCZ_KOLEJKI);
  } catch {
    return;
  }
  for (const [id, kolejka] of kolejkiZZapisu(zapis)) {
    zapiszNiewyslany(id, kolejka.reduce((t, k) => wstawZdanie(t, k.tekst), niewyslany(id) ?? ''));
    const { pliki, brak } = plikiMojej(kolejka.flatMap((k) => k.pliki ?? []));
    const narzedzia = narzedziaZNazw([...new Set(kolejka.flatMap((k) => k.narzedzia ?? []))]);
    if (pliki.length || narzedzia.length || brak.length) DODATKI_POLA.set(id, { pliki, narzedzia, powtarzaj: null, uwaga: brak.length ? ta.pole.dodajJeszczeRaz(brak) : undefined });
  }
}
/** Niewysłany tekst nowego zlecenia na ekranie startowym. */
let SZKIC_STARTU = niewyslany('start') ?? '';

type Wyslij = (tekst: string, powtarzaj?: string | null, pliki?: Plik[], narzedzia?: string[]) => void;

/** 2,4 MB albo 310 KB. */
const IkonaPliku = ({ nazwa, size = 18 }: { nazwa: string; size?: number }) => <IkonaRodzaju nazwa={nazwa} size={size} />;

/** Plik oddany przez Kamila: duża karta z ikoną rodzaju i pobieraniem. W podglądzie nic się nie pobiera. */
function PlikWyniku({ nazwa, rodzaj }: { nazwa: string; rodzaj: string }) {
  const ext = nazwa.split('.').pop()?.toLowerCase() ?? '';
  const typ = ext === 'pdf' ? 'is-pdf' : ['doc', 'docx'].includes(ext) ? 'is-doc' : '';
  return (
    <a className="ka-file" href="#plik" onClick={(e) => e.preventDefault()} aria-label={T.pliki.pobierzPlik(nazwa)}>
      <span className={`ka-file-icon ${typ}`}>
        {typ === 'is-pdf' ? <FilePdf size={22} weight="fill" /> : typ === 'is-doc' ? <FileText size={22} weight="fill" /> : <FileXls size={22} weight="fill" />}
      </span>
      <span className="ka-file-text">
        <b>{nazwa}</b>
        <small>{rodzaj}</small>
      </span>
      <span className="ka-file-go" aria-hidden="true">
        <DownloadSimple size={18} />
      </span>
    </a>
  );
}


/** Tyle obrazów z jednej odpowiedzi pokazujemy w całości; przy większej serii są miniatury, żeby nie przewijać bez końca. */
const DUZYCH_OBRAZOW = 3;

/** Kafelek z ikoną rodzaju pliku. Zdjęcie, prezentacja czy paczka nie udają arkusza. */
function KafelekRodzaju({ nazwa }: { nazwa: string }) {
  const e = nazwa.split('.').pop()?.toLowerCase() ?? '';
  const [typ, Ikona] =
    e === 'pdf'
      ? (['is-pdf', FilePdf] as const)
      : ['doc', 'docx', 'odt', 'rtf', 'txt', 'md'].includes(e)
        ? (['is-doc', FileText] as const)
        : ['xls', 'xlsx', 'xlsm', 'csv', 'ods'].includes(e)
          ? (['', FileXls] as const)
          : ['png', 'jpg', 'jpeg', 'webp', 'gif', 'heic', 'tif', 'tiff', 'bmp', 'svg'].includes(e)
            ? (['is-inny', Obraz] as const)
            : (['is-inny', IkonaZwyklegoPliku] as const);
  return (
    <span className={`ka-file-icon ${typ}`}>
      <Ikona size={22} weight="fill" />
    </span>
  );
}

/** Obraz podglądu strony ma swoje miejsce w jej karcie, więc nie powtarza się na liście plików. */
function bezObrazowProjektow<P extends { nazwa: string }>(pliki: P[] | undefined, tekst: string): P[] | undefined {
  const obrazy = new Set(projektyZTekstu(tekst).projekty.map((p) => p.obraz));
  return obrazy.size ? pliki?.filter((p) => !obrazy.has(p.nazwa)) : pliki;
}

/** Prawdziwy plik od Kamila w oknie aplikacji: kliknięcie albo „Zobacz” pokazuje go od razu, „Pobierz” zapisuje go, „Pokaż w folderze” otwiera Findera z zaznaczonym plikiem.
 *  Obraz widać od razu: `duzy` w całości, inaczej jako miniaturę.
 *  Na telefonie „Pobierz” ściąga go z komputera przez przekaźnik, a potem „Otwórz” i „Udostępnij” (zapis w Plikach, mail). */
export function PlikOdKamila({ p, duzy }: { p: { klucz: string; nazwa: string; rozmiar: number }; duzy?: boolean }) {
  const [blad, setBlad] = useState<string | null>(null);
  const [podglad, setPodglad] = useState(false);
  const ext = p.nazwa.split('.').pop()?.toLowerCase() ?? '';
  const typ = ext === 'pdf' ? 'is-pdf' : ['doc', 'docx', 'txt', 'md'].includes(ext) ? 'is-doc' : '';
  if (pilotAktywny()) return <PlikZKomputera p={p} typ={typ} />;
  return (
    <div className="ka-file is-akcje" role="group" aria-label={ta.plik(p.nazwa)}>
      {duzy && toObraz(p.nazwa) && (
        <button type="button" className="ka-file-obraz" onClick={() => setPodglad(true)} aria-label={T.pliki.zobaczPlik(p.nazwa)}>
          <Miniatura p={p} className="" zamiast={null} />
        </button>
      )}
      <button type="button" className="ka-file-podglad" onClick={() => setPodglad(true)} aria-label={T.pliki.zobaczPlik(p.nazwa)}>
        {duzy ? <KafelekRodzaju nazwa={p.nazwa} /> : <Miniatura p={p} className="ka-mini is-40" zamiast={<KafelekRodzaju nazwa={p.nazwa} />} />}
        <span className="ka-file-text">
          <b title={p.nazwa}>{p.nazwa}</b>
          <small className={blad ? 'is-blad' : undefined}>{blad ?? rozmiar(p.rozmiar)}</small>
        </span>
      </button>
      <span className="ka-file-akcje">
        <button type="button" className="ka-pill is-ghost" onClick={() => setPodglad(true)}>
          <Oko size={16} /> {T.pliki.zobacz}
        </button>
        <a className="ka-pill is-ghost" href={apiAi.adresPobrania(p.klucz)} download={p.nazwa}>
          <DownloadSimple size={16} /> {T.pliki.pobierz}
        </a>
        <button
          type="button"
          className="ka-pill is-ghost"
          onClick={() => {
            setBlad(null);
            apiAi.pokazPlik(p.klucz).catch((e: unknown) => setBlad(trescBledu(e)));
          }}
        >
          <FolderOpen size={16} /> {T.pliki.pokazWFolderze}
        </button>
      </span>
      {podglad && <PodgladPliku p={p} onClose={() => setPodglad(false)} />}
    </div>
  );
}

/** Plik Kamila na telefonie: leży na komputerze, więc „Pobierz” ściąga go przez przekaźnik (plikZKomputera.tsx). */
function PlikZKomputera({ p, typ }: { p: { klucz: string; nazwa: string; rozmiar: number }; typ: string }) {
  const { url, procent, blad, pobierz, udostepnij } = usePlikZKomputera(p.klucz);
  const opis = blad ?? (procent !== null ? T.telefon.plik.pobieram(procent) : url ? T.telefon.plik.naTelefonie(rozmiar(p.rozmiar)) : T.telefon.plik.naKomputerze(rozmiar(p.rozmiar)));
  return (
    <div className="ka-file is-akcje" role="group" aria-label={ta.plik(p.nazwa)}>
      <span className={`ka-file-icon ${typ}`}>
        {typ === 'is-pdf' ? <FilePdf size={22} weight="fill" /> : typ === 'is-doc' ? <FileText size={22} weight="fill" /> : <FileXls size={22} weight="fill" />}
      </span>
      <span className="ka-file-text">
        <b title={p.nazwa}>{p.nazwa}</b>
        <small className={blad ? 'is-blad' : undefined} aria-live="polite">{opis}</small>
      </span>
      <span className="ka-file-akcje">
        {url ? (
          <>
            <a className="ka-pill is-ghost" href={url} download={p.nazwa} {...NOWA_KARTA}>
              <DownloadSimple size={16} /> {T.telefon.plik.otworz}
            </a>
            {udostepnij && (
              <button type="button" className="ka-pill is-ghost" onClick={udostepnij}>
                <Udostepnij size={16} /> {T.telefon.plik.udostepnij}
              </button>
            )}
          </>
        ) : (
          <button type="button" className="ka-pill is-ghost" disabled={procent !== null} onClick={pobierz}>
            <DownloadSimple size={16} /> {blad ? T.wspolne.sprobujPonownie : T.pliki.pobierz}
          </button>
        )}
      </span>
    </div>
  );
}

/** Plik jako mały kafelek: miniatura albo ikona rodzaju, nazwa, rozmiar. Wysłany plik otwiera się po kliknięciu. Wzór: Attachments z 21st.dev. */
function KafelekPliku({ p, onUsun }: { p: Plik; onUsun?: () => void }) {
  const [podglad, setPodglad] = useState(false);
  const klucz = pilotAktywny() ? undefined : p.klucz; // na telefonie plik leży na komputerze, więc zostaje sama nazwa
  const srodek = (
    <>
      <Miniatura p={{ ...p, klucz }} className="ka-mini" zamiast={<IkonaPliku nazwa={p.nazwa} />} />
      <span className="ka-chipf-txt">
        <b title={p.nazwa}>{p.nazwa}</b>
        {p.rozmiar > 0 && <small>{rozmiar(p.rozmiar)}</small>}
      </span>
    </>
  );
  return (
    <li className="ka-chipf">
      {klucz ? (
        <button type="button" className="ka-chipf-otworz" onClick={() => setPodglad(true)} aria-label={T.pliki.zobaczPlik(p.nazwa)}>
          {srodek}
        </button>
      ) : (
        srodek
      )}
      {klucz && podglad && <PodgladPliku p={{ klucz, nazwa: p.nazwa, rozmiar: p.rozmiar }} onClose={() => setPodglad(false)} />}
      {onUsun && (
        <button type="button" className="ka-chipf-x" onClick={onUsun} aria-label={ta.usunPlik(p.nazwa)}>
          <X size={12} weight="bold" />
        </button>
      )}
    </li>
  );
}

/** Narzędzia dodane z menu „+”: sieć, głębokie badanie, umiejętność albo konkretna aplikacja. */
type Narzedzie = { id: string; nazwa: string; ikona: ReactNode };

/** Prawdziwa nazwa modelu z katalogu. Zapisany kiedyś „plan”, którego nazwy jeszcze nie znamy, ma nazwę w języku okna. */
const nazwaZKatalogu = (m: ModelAi) => (m.slug === MODEL_PLANU && m.nazwa === MODEL_PLANU ? T.pole.modelZPlanu : m.nazwa);

/** Poziomy w jednym rzędzie, a gdy jest ich więcej niż pięć, po cztery, żeby nazwy się nie ucinały. */
const kolumnyPoziomow = (ile: number) => (ile <= 5 ? ile : 4);

const chipUmiejetnosci = (nazwa: string): Narzedzie => ({ id: `um-${nazwa}`, nazwa: nazwaUmiejetnosci(nazwa), ikona: <Rozdzka size={15} /> });
const chipSpecjalisty = (nazwa: string): Narzedzie => ({ id: idSpecjalisty(nazwa), nazwa, ikona: <Osoba size={15} /> });
const chipSiec = (): Narzedzie => ({ id: 'siec', nazwa: NARZEDZIA_PLUSA.siec.nazwa, ikona: <Globus size={15} /> });
const chipBadanie = (): Narzedzie => ({ id: 'badanie', nazwa: NARZEDZIA_PLUSA.badanie.nazwa, ikona: <Teleskop size={15} /> });
/** Wiadomość pamięta tylko nazwy narzędzi: z nich wracają chipy do pola. */
const narzedziaZNazw = (nazwy: string[] = []): Narzedzie[] =>
  nazwy.flatMap((n) => {
    const um = umiejetnoscZNazwy(n);
    if (um) return chipUmiejetnosci(um);
    return [chipSiec(), chipBadanie()].find((x) => x.nazwa === n) ?? [];
  });

/** Menu „+” › Umiejętności: Twoje i gotowe, które Kamil ma włączone. Zawsze z drogą do ekranu Umiejętności. */
function MenuUmiejetnosci({ onWybierz, onWszystkie }: { onWybierz: (nazwa: string) => void; onWszystkie: () => void }) {
  const [lista, setLista] = useState<{ nazwa: string; opis: string }[] | 'blad' | null>(null);
  useEffect(() => {
    let trwa = true;
    void wlaczoneUmiejetnosci().then(
      (l) => trwa && setLista(l),
      () => trwa && setLista('blad'),
    );
    return () => {
      trwa = false;
    };
  }, []);
  if (lista === null) return <MenuNaglowek>{ta.pole.umiejetnosciWczytuje}</MenuNaglowek>;
  if (lista === 'blad') return <MenuPoz ikona={<Rozdzka size={18} />} nazwa={ta.pole.umiejetnosciBlad} onClick={onWszystkie} />;
  return (
    <>
      {lista.length ? (
        lista.map((u) => <MenuPoz key={u.nazwa} ikona={<Rozdzka size={18} />} nazwa={u.nazwa} opis={u.opis} onClick={() => onWybierz(u.nazwa)} />)
      ) : (
        <MenuNaglowek>{ta.pole.umiejetnosciBrak}</MenuNaglowek>
      )}
      <MenuSep />
      <MenuPoz ikona={<Plus size={18} />} nazwa={ta.pole.umiejetnosciWszystkie} onClick={onWszystkie} />
    </>
  );
}

/**
 * Pole wpisu w dwóch rzędach: tekst, pod nim narzędzia. „+” otwiera menu jak w ChatGPT (pliki, biblioteka,
 * sieć, głębokie badanie, umiejętności, połączone aplikacje). Po prawej konto AI i model z wyborem.
 * „Powtarzaj” zamienia zlecenie w rutynę, czego w zwykłym czacie nie ma.
 */
function Composer({
  onSend,
  autoFocus,
  wartosc,
  zajety,
  wWatku,
  szkic,
  onSzkic,
  klucz,
  onZatrzymaj,
}: {
  onSend: Wyslij;
  /** Id zlecenia (albo „start”): pliki, narzędzia i „Powtarzaj” zostają przy nim, gdy przechodzisz gdzie indziej. */
  klucz?: string;
  /** Niewysłany tekst zostaje w zleceniu, gdy przechodzisz do innego. */
  szkic?: string;
  onSzkic?: (t: string) => void;
  /** W otwartym zleceniu piszesz odpowiedź, nie nowe zlecenie. */
  wWatku?: boolean;
  autoFocus?: boolean;
  /** Podpowiedź do wstawienia; każde kliknięcie daje nowy obiekt, więc ta sama podpowiedź działa drugi raz. */
  wartosc?: Propozycja;
  /** Kamil pracuje: nowa wiadomość trafi do kolejki. */
  zajety?: boolean;
  /** „Zatrzymaj” pracę Kamila w tym zleceniu. true: zatrzymuje; false: Kamil już skończył. */
  onZatrzymaj?: () => Promise<boolean>;
}) {
  const c = useKamil();
  // Pole startu dostaje też gotowe zdania z innych ekranów, więc jego tekst trzyma `SZKIC_STARTU`.
  const [tekst, setTekst] = useState(() => (klucz && klucz !== 'start' ? niewyslany(klucz) : undefined) ?? szkic ?? '');
  const zapisany = klucz ? DODATKI_POLA.get(klucz) : undefined;
  const [pliki, setPliki] = useState<Plik[]>(zapisany?.pliki ?? []);
  // Zapis szkicu dopiero przy wyjściu z wątku, żeby nie przerysowywać aplikacji przy każdej literze.
  const tekstRef = useRef(tekst);
  const onSzkicRef = useRef(onSzkic);
  useEffect(() => {
    tekstRef.current = tekst;
    onSzkicRef.current = onSzkic;
  });
  useEffect(() => () => onSzkicRef.current?.(tekstRef.current), []);
  // Tekst zostaje też po zamknięciu aplikacji: zapis chwilę po ostatniej literze i przy wyjściu.
  const [zapisanyNaStart] = useState(() => (klucz === 'start' ? (niewyslany(klucz) ?? '') : tekst));
  const wPolu = useRef(zapisanyNaStart);
  useEffect(() => {
    if (!klucz) return;
    const zapis = () => {
      if (wPolu.current === tekstRef.current) return;
      wPolu.current = tekstRef.current;
      zapiszNiewyslany(klucz, tekstRef.current);
    };
    const id = window.setTimeout(zapis, 400);
    window.addEventListener('pagehide', zapis);
    return () => {
      window.clearTimeout(id);
      window.removeEventListener('pagehide', zapis);
      zapisRef.current = zapis;
    };
  }, [klucz, tekst]);
  const zapisRef = useRef<() => void>(undefined);
  useEffect(() => () => zapisRef.current?.(), []);
  const [narzedzia, setNarzedzia] = useState<Narzedzie[]>(zapisany?.narzedzia ?? []);
  const [upusc, setUpusc] = useState(false);
  /** Czego nie dało się dołączyć i co z tym zrobić; znika przy następnym pliku i po wysłaniu. */
  const [uwagaPlikow, setUwagaPlikow] = useState<string | null>(zapisany?.uwaga ?? null);
  const wybierz = useRef<HTMLInputElement>(null);
  const [powtarzaj, setPowtarzaj] = useState<string | null>(zapisany?.powtarzaj ?? null);
  const dodatkiRef = useRef({ pliki, narzedzia, powtarzaj });
  useEffect(() => {
    dodatkiRef.current = { pliki, narzedzia, powtarzaj };
  });
  useEffect(
    () => () => {
      if (!klucz) return;
      const d = dodatkiRef.current;
      if (d.pliki.length || d.narzedzia.length || d.powtarzaj) DODATKI_POLA.set(klucz, d);
      else DODATKI_POLA.delete(klucz);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const [menu, setMenu] = useState(false);
  const [plus, setPlus] = useState<null | 'glowne' | 'biblioteka' | 'umiejetnosci' | 'specjalista'>(null);
  const prowadzi = useProwadzi(wWatku && klucz && prawdziwyKamil() ? klucz : null, !!zajety);
  const specjalista = wybranySpecjalista(narzedzia);
  const [mod, setMod] = useState(false);
  // „Powtarzaj” › „Własna pora…”: pole na dowolną porę („we wtorki o 14:30”).
  const [wlasna, setWlasna] = useState<string | null>(null);
  const [stop, setStop] = useState(false);
  useEffect(() => {
    if (!zajety) setStop(false);
  }, [zajety]);
  const pole = useRef<HTMLTextAreaElement>(null);
  // Po powrocie do pola i po wstawieniu zdania kursor staje na końcu, bo tam się dopisuje dalej.
  const naKoniec = useRef(true);
  const modBtn = useRef<HTMLButtonElement>(null);
  // Na pustym ekranie pole jest na środku: menu nad nim wyszłoby poza okno, więc wtedy otwiera się w dół.
  const forma = useRef<HTMLFormElement>(null);
  const [wDol, setWDol] = useState(false);
  // Menu nie może wyjść poza okno: inaczej rozpycha stronę, pojawia się pasek przewijania i kolumna skacze o kilka px.
  // Wysokość menu ograniczamy do miejsca nad polem albo pod nim (dalej przewija się samo menu).
  const [miejsce, setMiejsce] = useState(520);
  const kierunek = () => {
    const r = forma.current?.getBoundingClientRect();
    const dol = (r?.top ?? 999) < 440;
    setWDol(dol);
    if (r) setMiejsce(Math.max(160, Math.min(520, (dol ? window.innerHeight - r.bottom : r.top) - 16)));
  };
  const km = wDol ? 'km is-down' : 'km is-up';
  const kmStyl = { maxHeight: miejsce } as CSSProperties;
  const menuRef = useZamykanie(menu, useCallback(() => setMenu(false), []));
  const plusRef = useZamykanie(!!plus, useCallback(() => setPlus(null), []));
  const modRef = useZamykanie(mod, useCallback(() => setMod(false), []));
  useEffect(() => {
    if (!menu) setWlasna(null);
  }, [menu]);
  // Długa lista modeli (ChatGPT) otwiera się na wybranym, a nie na początku.
  const listaModeli = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const l = mod ? listaModeli.current : null;
    const w = l?.querySelector<HTMLElement>('[aria-checked="true"]');
    if (l && w) l.scrollTop += Math.max(0, w.getBoundingClientRect().bottom - l.getBoundingClientRect().bottom);
  }, [mod]);
  const zatrzymaj = () => {
    if (!onZatrzymaj || stop) return;
    setStop(true);
    void onZatrzymaj().then(
      (ok) => {
        if (!ok) setStop(false);
      },
      () => setStop(false),
    );
  };
  // Skróty pola wpisu: ⌘⇧M model i Thinking, ⌘. zatrzymuje pracę Kamila (jak „Stop” w programach na Maca).
  const zatrzymajRef = useRef(zatrzymaj);
  zatrzymajRef.current = zatrzymaj;
  useEffect(() => {
    const f = (e: globalThis.KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || oknoOtwarte()) return;
      if (e.shiftKey && e.key.toLowerCase() === 'm') {
        e.preventDefault();
        kierunek();
        setMod((v) => !v);
        modBtn.current?.focus();
      } else if (e.shiftKey && e.key.toLowerCase() === 'd' && dyktujRef.current) {
        // ⌘⇧D: zacznij mówić; drugi raz kończy i wstawia tekst do pola.
        e.preventDefault();
        const d = dyktujRef.current;
        if (d.faza === 'nic') void d.zacznij();
        else d.zakoncz('wstaw');
      } else if (e.key === '.' && zajety) {
        e.preventDefault();
        zatrzymajRef.current();
      }
    };
    window.addEventListener('keydown', f);
    return () => window.removeEventListener('keydown', f);
  }, [zajety]);

  useEffect(() => {
    if (wartosc) {
      naKoniec.current = true;
      setTekst((t) => wstawZdanie(t, wartosc.tekst, wartosc.poprzednie));
      pole.current?.focus();
      const { moja } = wartosc;
      if (!moja) return;
      const { pliki: sa, brak } = plikiMojej(moja.pliki);
      const { pliki: razem, ponad } = dolozPliki(dodatkiRef.current.pliki, sa, MAX_PLIKOW);
      setPliki(razem);
      setUwagaPlikow(ponad ? ta.pole.zaDuzoPlikow(MAX_PLIKOW) : brak.length ? ta.pole.dodajJeszczeRaz(brak) : null);
      setNarzedzia((all) => [...all, ...narzedziaZNazw(moja.narzedzia).filter((n) => !all.some((x) => x.id === n.id))]);
    }
  }, [wartosc]);

  // Pole rośnie z tekstem, do sześciu linijek.
  useEffect(() => {
    const el = pole.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 168)}px`;
    if (naKoniec.current) {
      naKoniec.current = false;
      el.setSelectionRange(el.value.length, el.value.length);
      el.scrollTop = el.scrollHeight; // przy długim cytacie widać koniec zdania, które trzeba dokończyć
    }
  }, [tekst]);

  const submit = (e?: FormEvent, nadpisz?: string) => {
    e?.preventDefault();
    if (nadpisz === undefined && dykt.faza !== 'nic') return; // Enter w czasie nagrywania nie wysyła połowy wiadomości
    const t = (nadpisz ?? tekst).trim() || tekstZUmiejetnosci(narzedzia.map((n) => n.nazwa));
    if (!t && !pliki.length) return;
    if (powtarzaj && doSpecjalisty(t, specjalista).length > MAX_ZADANIE) return setUwagaPlikow(ta.pole.zaDlugieStale(MAX_ZADANIE));
    // Dłuższe niż jedna wiadomość: idzie w całości, jako dołączony plik.
    const zNazwa = (x: string) => doSpecjalisty(x, specjalista);
    const caly = zNazwa(t).length > MAX_WIADOMOSC ? plikZTekstu(t, ta.pole.dlugiTekst, new Date()) : null;
    const razem: Plik[] = caly ? [...pliki, { nazwa: caly.name, rozmiar: caly.size, plik: caly }] : pliki;
    if (razem.length > MAX_PLIKOW) return setUwagaPlikow(ta.pole.zaDuzoPlikow(MAX_PLIKOW));
    // Od razu czyścimy też zapisy: wysłanie z ekranu startowego zamyka to pole w tym samym kroku.
    tekstRef.current = '';
    dodatkiRef.current = { pliki: [], narzedzia: [], powtarzaj: null };
    onSend(zNazwa(caly ? ta.pole.calaWPliku(caly.name) : t), powtarzaj, razem.length ? razem : undefined, narzedzia.filter((n) => !czySpecjalista(n)).map((n) => n.nazwa));
    setTekst('');
    setPliki([]);
    setUwagaPlikow(null);
    setNarzedzia([]);
    setPowtarzaj(null);
  };
  const pusto = !tekst.trim() && !pliki.length && !narzedzia.some((n) => n.id.startsWith('um-'));
  // Dyktowanie: mikrofon w polu (tylko aplikacja na komputerze; rozpoznawanie mowy działa lokalnie).
  const mikrofon = dyktowanieDostepne();
  const dykt = useDyktowanie(klucz ?? '', (t, zamiar) => {
    const w = wstawTekst(tekstRef.current, t, pole.current);
    if (zamiar === 'wyslij') return submit(undefined, w.tekst);
    setTekst(w.tekst);
    window.setTimeout(() => {
      pole.current?.focus();
      pole.current?.setSelectionRange(w.kursor, w.kursor);
    });
  });
  const dyktujRef = useRef<typeof dykt | null>(null);
  dyktujRef.current = mikrofon ? dykt : null;
  const dodaj = (lista: ArrayLike<File> | null, dopisek: string | null = null) => {
    if (!lista?.length) return;
    const nowe = Array.from(lista, (f) => ({ nazwa: f.name, rozmiar: f.size, plik: f }));
    const wolne = Math.max(0, MAX_PLIKOW - dodatkiRef.current.pliki.length);
    setUwagaPlikow(nowe.length > wolne ? ta.pole.zaDuzoPlikow(MAX_PLIKOW) : dopisek);
    setPliki((p) => [...p, ...nowe.slice(0, wolne)]);
    pole.current?.focus();
    setPlus(null); // plik dodany (z menu, skrótem albo przeciągnięty): menu „+” się zamyka
  };
  // Pliki upuszczone gdziekolwiek w oknie i wklejone (zrzut ekranu, plik z Findera) trafiają do tego pola.
  const dodajRef = useRef(dodaj);
  dodajRef.current = dodaj;
  useEffect(() => {
    const zPrzeniesienia = (dt: DataTransfer, zmienNazwe = (f: File) => f) =>
      void plikiZPrzeniesienia(dt, MAX_PLIKOW).then(
        (l) => (l.length ? dodajRef.current(l.map(zmienNazwe)) : setUwagaPlikow(ta.pole.pustyFolder)),
        () => setUwagaPlikow(ta.pole.nieWczytano),
      );
    const saPliki = (e: globalThis.DragEvent) => !!e.dataTransfer?.types.includes('Files') && !oknoOtwarte();
    const nad = (e: globalThis.DragEvent) => {
      if (!saPliki(e)) return;
      e.preventDefault();
      e.dataTransfer!.dropEffect = 'copy';
      setUpusc(true);
    };
    const poza = (e: globalThis.DragEvent) => {
      if (!e.relatedTarget) setUpusc(false);
    };
    const upuszczone = (e: globalThis.DragEvent) => {
      setUpusc(false);
      if (!saPliki(e)) return;
      e.preventDefault();
      zPrzeniesienia(e.dataTransfer!);
    };
    const wklejone = (e: ClipboardEvent) => {
      const dt = e.clipboardData;
      if (!dt || oknoOtwarte() || e.defaultPrevented) return;
      const cel = e.target as HTMLElement | null;
      if (cel !== pole.current && cel?.closest('input, textarea, [contenteditable]')) return;
      const wklejony = dt.getData('text/plain');
      if (!wklejonePliki(Array.from(dt.files), wklejony)) {
        if (wklejony.length <= MAX_WIADOMOSC) return;
        e.preventDefault();
        dodajRef.current([plikZTekstu(wklejony, ta.pole.dlugiTekst, new Date())], ta.pole.wPliku);
        return;
      }
      e.preventDefault();
      const teraz = new Date();
      zPrzeniesienia(dt, (f) => {
        const nazwa = nazwaWklejonego(f.name, ta.pole.wklejonyObraz, teraz);
        return nazwa === f.name ? f : new File([f], nazwa, { type: f.type });
      });
    };
    window.addEventListener('dragover', nad);
    window.addEventListener('dragleave', poza);
    window.addEventListener('drop', upuszczone);
    window.addEventListener('paste', wklejone);
    return () => {
      window.removeEventListener('dragover', nad);
      window.removeEventListener('dragleave', poza);
      window.removeEventListener('drop', upuszczone);
      window.removeEventListener('paste', wklejone);
    };
  }, []);
  /** Pliki dane do pola z innego miejsca. Ten, który leży już u Kamila, ma sam klucz: treść dojdzie przy wysłaniu. */
  const dodajZDysku = (nowe: Plik[], zdanie?: string, uwaga: string | null = null) => {
    if (zdanie) {
      naKoniec.current = true;
      setTekst((t) => wstawZdanie(t, zdanie));
    }
    const { pliki: razem, ponad } = dolozPliki(dodatkiRef.current.pliki, nowe, MAX_PLIKOW);
    setPliki(razem);
    setUwagaPlikow(ponad ? ta.pole.zaDuzoPlikow(MAX_PLIKOW) : uwaga);
    window.setTimeout(() => pole.current?.focus(), 0); // po zamknięciu okna z plikiem, które oddaje kursor swojemu przyciskowi
  };
  const dodajZDyskuRef = useRef(dodajZDysku);
  dodajZDyskuRef.current = dodajZDysku;
  useEffect(() => {
    if (!klucz) return;
    const doloz = (p: Plik[], zdanie?: string, uwaga?: string | null) => dodajZDyskuRef.current(p, zdanie, uwaga);
    POLA.set(klucz, doloz);
    return () => {
      if (POLA.get(klucz) === doloz) POLA.delete(klucz);
    };
  }, [klucz]);
  const dodajN = (n: Narzedzie) => {
    setNarzedzia((all) => (all.some((x) => x.id === n.id) ? all : [...all, n]));
    setPlus(null);
    pole.current?.focus();
  };
  /** Jeden naraz. Kto już prowadzi rozmowę, nie potrzebuje znaczka; „Kamil” oddaje ją zwykłemu Kamilowi. */
  const wybierzSpecjaliste = (nazwa: string | null) => {
    const nowy = nazwa === prowadzi ? [] : [chipSpecjalisty(nazwa ?? T.specjalistaPola.kamil)];
    setNarzedzia((all) => [...all.filter((x) => !czySpecjalista(x)), ...nowy]);
    setPlus(null);
    pole.current?.focus();
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && (c.prefs.enter || e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      submit();
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'u') {
      e.preventDefault();
      wybierz.current?.click();
    }
  };

  // Prawdziwy Kamil bez połączonego konta: zamiast udawanego konta przycisk „Połącz konto AI”.
  // Wybrane konto zniknęło: pole mówi „Wybierz konto”, zamiast pokazywać inne, jakby to ono było wybrane.
  const znikloKonto = c.klopotKonta?.rodzaj === 'brak';
  const konto: KontoAI = znikloKonto ? KONTO_ZNIKLO : (c.konta.find((k) => k.id === c.aktywneKonto) ?? c.konta[0] ?? BEZ_KONTA);
  // Tamten komputer jeszcze nie odpowiedział: nie wiemy, jakie ma konta, więc nie namawiamy do łączenia nowego.
  const nieZnamyKont = konto === BEZ_KONTA && pilotAktywny() && pilot.stan.konta === null;
  const wysilek = WYSILEK.find((w) => w.id === c.wysilek)!;
  // Prawdziwy Kamil (okno aplikacji albo sparowany telefon): lista modeli i poziomów z katalogu CLI konta (Codex, Claude Code).
  const realny = prawdziwyKamil();
  const katalog = realny ? (c.katalog?.(konto.id) ?? null) : null;
  const wyb = katalog ? ustalWybor(katalog, c.wybor?.(konto.id)) : null;
  const nazwaModelu = realny
    ? konto === BEZ_KONTA
      ? ta.pole.polaczKonto
      : znikloKonto
        ? ta.pole.wybierzKonto
        : napisModelu(wyb ? { nazwa: nazwaZKatalogu(wyb.model) } : null)
    : DOSTAWCA[konto.dostawca].nazwa;
  const nazwaWys = realny ? napisWysilku(wyb) : wysilek.nazwa;
  const zalecany = katalog ? modelZalecany(katalog) : undefined;
  // Wszystkie modele konta. Dawny skrót („opus”, „plan”) widać tylko wtedy, gdy to on jest wybrany; tak samo model,
  // którego konto już nie podaje: zostaje wybrany, dopóki człowiek nie wskaże innego.
  const naLiscie = katalog ? katalog.filter((m) => !m.zapisany || m === wyb?.model) : [];
  const spozaListy = !!wyb && !!katalog && !katalog.includes(wyb.model);
  const widoczneModele = spozaListy ? [wyb.model, ...naLiscie] : naLiscie;
  // Konta w menu modelu: pod modelami, a gdy konta trzeba dopiero wybrać, na górze.
  const kontaWMenu = (
    <>
      <MenuNaglowek>{ta.pole.kontoAi}</MenuNaglowek>
      {c.konta.map((k) => (
        <MenuPoz
          key={k.id}
          rola="menuitemradio"
          ikona={<IkonaKonta d={k.dostawca} size={18} />}
          nazwa={`${DOSTAWCA[k.dostawca].nazwa} · ${k.nazwa}`}
          opis={k.limit < 0 ? k.login : `${k.login} · ${opisLimitu(k)}`}
          wybrane={k.id === konto.id}
          onClick={() => c.setAktywneKonto(k.id)}
        />
      ))}
      <MenuPoz
        ikona={<Plus size={18} />}
        nazwa={ta.pole.dodajKonto}
        onClick={() => {
          setMod(false);
          c.dodajKonto();
        }}
      />
    </>
  );
  const ustawPowtarzaj = (p: string | null) => {
    setPowtarzaj(p);
    setMenu(false);
    pole.current?.focus();
  };
  const polaczone = KATALOG.filter((k) => c.aplikacje[k.id]?.length);

  return (
    <form
      ref={forma}
      className={`ka-comp${upusc ? ' is-drop' : ''}`}
      onSubmit={submit}
    >
      {pliki.length > 0 && (
        <ul className="ka-cfiles" aria-label={ta.pole.dolaczone}>
          {pliki.map((p, i) => (
            <KafelekPliku key={`${p.nazwa}${i}`} p={p} onUsun={() => setPliki((all) => all.filter((_, j) => j !== i))} />
          ))}
        </ul>
      )}
      <textarea
        ref={pole}
        rows={1}
        value={tekst}
        autoFocus={autoFocus}
        onChange={(e) => setTekst(e.target.value)}
        onKeyDown={onKey}
        placeholder={upusc ? ta.pole.upusc : zajety ? ta.pole.dopisz : wWatku ? ta.pole.odpowiedz : ta.pole.napisz}
        aria-label={ta.pole.wiadomosc}
      />
      {c.klopotKonta && <KlopotKonta klopot={c.klopotKonta} wybierz={c.setAktywneKonto} />}
      {c.napraw && <Rozlaczone napraw={c.napraw} />}
      {uwagaPlikow && (
        <p className={`ka-dykt-blad${uwagaPlikow === ta.pole.wPliku ? ' is-info' : ''}`} role={uwagaPlikow === ta.pole.wPliku ? 'status' : 'alert'}>
          {uwagaPlikow}
          <button type="button" className="ka-dykt-zamknij" onClick={() => setUwagaPlikow(null)} aria-label={T.wspolne.zamknij}>
            <X size={14} />
          </button>
        </p>
      )}
      <UwagaDyktowania d={dykt} onPlik={(f) => dodaj([f])} />
      <PasekDyktowania d={dykt} />
      <div className="ka-ctools" hidden={dykt.faza !== 'nic'}>
        <input
          ref={wybierz}
          type="file"
          multiple
          hidden
          onChange={(e) => {
            dodaj(e.target.files);
            e.target.value = '';
          }}
        />
        <div className="ka-cmenu-wrap" ref={plusRef}>
          <button type="button" className={`ka-cbtn${plus ? ' is-on' : ''}`} aria-label={ta.pole.dodaj} title={ta.pole.dodajTytul} aria-haspopup="menu" aria-expanded={!!plus} onClick={() => {
              kierunek();
              setPlus(plus ? null : 'glowne');
            }}>
            <Plus size={20} />
          </button>
          {plus === 'glowne' && (
            <div className={`${km} is-wide`} style={kmStyl} role="menu" aria-label={ta.pole.dodaj}>
              <MenuPoz
                ikona={<Paperclip size={18} />}
                nazwa={ta.pole.dodajPliki}
                prawa={<kbd className="km-kbd">{skrot('U')}</kbd>}
                onClick={() => {
                  setPlus(null);
                  wybierz.current?.click();
                }}
              />
              <MenuPoz ikona={<Biblioteka size={18} />} nazwa={ta.pole.zPlikow} prawa={<CaretRight size={14} />} onClick={() => setPlus('biblioteka')} />
              {kawalekEkranu() && (
                <MenuPoz
                  ikona={<KawalekEkranu size={18} />}
                  nazwa={ta.pole.zEkranu}
                  onClick={() => {
                    setPlus(null);
                    kawalekEkranu()?.();
                  }}
                />
              )}
              <MenuSep />
              <MenuPoz ikona={<Globus size={18} />} nazwa={ta.pole.siec} onClick={() => dodajN(chipSiec())} />
              <MenuPoz ikona={<Teleskop size={18} />} nazwa={ta.pole.badanie} opis={ta.pole.badanieOpis} onClick={() => dodajN(chipBadanie())} />
              {prawdziwyKamil() && (
              <MenuPoz ikona={<Rozdzka size={18} />} nazwa={ta.pole.umiejetnosci} prawa={<CaretRight size={14} />} onClick={() => setPlus('umiejetnosci')} />
              )}
              {prawdziwyKamil() && (
              <MenuPoz ikona={<Osoba size={18} />} nazwa={T.specjalistaPola.pozycja} prawa={<CaretRight size={14} />} onClick={() => setPlus('specjalista')} />
              )}
              {c.pokazKamilowi && (
                <MenuPoz
                  ikona={<Oko size={18} />}
                  nazwa={T.pokaz.nazwa}
                  opis={T.pokaz.opis}
                  onClick={() => {
                    setPlus(null);
                    c.pokazKamilowi?.();
                  }}
                />
              )}
              {/* Aplikacje w tym menu to jeszcze makieta: prawdziwy Kamil ich nie pokazuje. */}
              {!prawdziwyKamil() && (
              <>
              <MenuSep />
              <MenuNaglowek>{ta.pole.aplikacje}</MenuNaglowek>
              {polaczone.map((k) => (
                <MenuPoz
                  key={k.id}
                  ikona={<BrandColor id={k.id as BrandId} size={18} />}
                  nazwa={k.nazwa}
                  opis={k.co}
                  onClick={() => dodajN({ id: `app-${k.id}`, nazwa: k.nazwa, ikona: <BrandColor id={k.id as BrandId} size={14} /> })}
                />
              ))}
              <MenuPoz
                ikona={<Plus size={18} />}
                nazwa={ta.pole.wiecejAplikacji}
                onClick={() => {
                  setPlus(null);
                  c.idzUstawienia('aplikacje');
                }}
              />
              </>
              )}
            </div>
          )}
          {plus === 'biblioteka' && (
            <div className={`${km} is-wide`} style={kmStyl} role="menu" aria-label={ta.pole.zPlikow}>
              <MenuPoz ikona={<CaretRight size={16} style={{ transform: 'scaleX(-1)' }} />} nazwa={ta.menu.wstecz} onClick={() => setPlus('glowne')} />
              <MenuSep />
              <WyborPliku
                pliki={c.pliki}
                onWybierz={(p) => {
                  setPlus(null);
                  if (!p.klucz || !pilotAktywny()) {
                    dodajZDysku([{ nazwa: p.nazwa, rozmiar: p.rozmiar, klucz: p.klucz }]);
                    return;
                  }
                  // Telefon: treść pliku przychodzi z komputera i idzie do zlecenia jak plik wybrany w telefonie.
                  pole.current?.focus();
                  pilot.pobierzPlik(p.klucz).then(
                    ({ plik: b }) => dodaj([new File([b], p.nazwa)]),
                    (e: unknown) => setUwagaPlikow(trescBledu(e)),
                  );
                }}
              />
            </div>
          )}
          {plus === 'umiejetnosci' && (
            <div className={`${km} is-wide`} style={kmStyl} role="menu" aria-label={ta.pole.umiejetnosci}>
              <MenuPoz ikona={<CaretRight size={16} style={{ transform: 'scaleX(-1)' }} />} nazwa={ta.menu.wstecz} onClick={() => setPlus('glowne')} />
              <MenuSep />
              <MenuUmiejetnosci
                onWybierz={(nazwa) => dodajN(chipUmiejetnosci(nazwa))}
                onWszystkie={() => {
                  setPlus(null);
                  c.idzUstawienia('instrukcje');
                }}
              />
            </div>
          )}
          {plus === 'specjalista' && (
            <div className={`${km} is-wide`} style={kmStyl} role="menu" aria-label={T.specjalistaPola.pozycja}>
              <MenuPoz ikona={<CaretRight size={16} style={{ transform: 'scaleX(-1)' }} />} nazwa={ta.menu.wstecz} onClick={() => setPlus('glowne')} />
              <MenuSep />
              <MenuSpecjalistow
                teraz={specjalista === null ? prowadzi : specjalista === T.specjalistaPola.kamil ? null : specjalista}
                onWybierz={wybierzSpecjaliste}
                onWszyscy={() => {
                  setPlus(null);
                  c.idzUstawienia('instrukcje');
                }}
              />
            </div>
          )}
        </div>
        <div className="ka-cmenu-wrap" ref={menuRef}>
          <button type="button" className={`ka-cchip${powtarzaj ? ' is-on' : ''}`} onClick={() => {
              kierunek();
              setMenu(!menu);
            }}
            aria-expanded={menu}
            aria-haspopup="menu"
            aria-label={powtarzaj ? ta.pole.powtarzajKiedy(powtarzaj) : ta.pole.powtarzaj}
          >
            <ArrowsClockwise size={16} weight={powtarzaj ? 'bold' : 'regular'} />
            <span className="ka-cchip-txt">{powtarzaj ?? ta.pole.powtarzaj}</span>
          </button>
          {menu && (
            <div className={km} style={kmStyl} role="menu" aria-label={ta.pole.jakCzesto}>
              <MenuNaglowek>{ta.pole.sam}</MenuNaglowek>
              {POWTORZ.map((p) => (
                <MenuPoz
                  key={p}
                  rola="menuitemradio"
                  nazwa={p}
                  wybrane={p === powtarzaj}
                  onClick={() => ustawPowtarzaj(p)}
                />
              ))}
              {powtarzaj && !POWTORZ.includes(powtarzaj) && <MenuPoz rola="menuitemradio" nazwa={powtarzaj} wybrane onClick={() => setMenu(false)} />}
              {wlasna === null ? (
                <MenuPoz nazwa={ta.pole.wlasnaPora} onClick={() => setWlasna(powtarzaj && !POWTORZ.includes(powtarzaj) ? powtarzaj : '')} />
              ) : (
                <div className="km-wlasna">
                  <input
                    autoFocus
                    value={wlasna}
                    onChange={(e) => setWlasna(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        if (wlasna.trim()) ustawPowtarzaj(wlasna.trim());
                      } else if (e.key === 'Escape') {
                        e.stopPropagation();
                        setWlasna(null);
                      }
                    }}
                    placeholder={ta.pole.wlasnaPoraPrzyklad}
                    aria-label={ta.pole.wlasnaPoraPole}
                    maxLength={80}
                  />
                  <button type="button" className="ka-pill is-sm" disabled={!wlasna.trim()} onClick={() => ustawPowtarzaj(wlasna.trim())}>
                    {ta.pole.ustaw}
                  </button>
                </div>
              )}
              {powtarzaj && <MenuPoz nazwa={ta.pole.raz} onClick={() => ustawPowtarzaj(null)} />}
            </div>
          )}
        </div>
        {prowadzi && !specjalista && (
          <ZnaczekProwadzi
            nazwa={prowadzi}
            otwarte={plus === 'specjalista'}
            onClick={() => {
              kierunek();
              setPlus('specjalista');
            }}
          />
        )}
        {narzedzia.map((n) => (
          <span key={n.id} className="ka-cchip is-on is-tool">
            {n.ikona}
            <span className="ka-cchip-txt">{n.nazwa}</span>
            <button type="button" className="ka-cchip-x" aria-label={ta.pole.usunNarzedzie(n.nazwa)} onClick={() => setNarzedzia((all) => all.filter((x) => x.id !== n.id))}>
              <X size={12} weight="bold" />
            </button>
          </span>
        ))}
        <span className="ka-cgap" />
        {/* Telefon jako pilot: ten sam katalog modeli, przychodzi z komputera; domyślnie wybór z okna aplikacji. */}
        <div className="ka-cmenu-wrap" ref={modRef} hidden={nieZnamyKont}>
          <button
            type="button"
            ref={modBtn}
            className={`ka-cmodel${mod ? ' is-on' : ''}`}
            title={konto === BEZ_KONTA ? undefined : ta.pole.otworzWybor(skrot('⇧', 'M'))}
            onClick={() => {
              if (konto === BEZ_KONTA) return c.dodajKonto();
              kierunek();
              setMod(!mod);
            }}
            aria-haspopup="menu"
            aria-expanded={mod}
            aria-label={
              konto === BEZ_KONTA ? ta.pole.polaczKonto : znikloKonto ? ta.pole.wybierzKonto : ta.pole.kontoIModelOpis(DOSTAWCA[konto.dostawca].nazwa, konto.nazwa, nazwaModelu, nazwaWys || null)
            }
          >
            {konto === BEZ_KONTA ? <Plus size={15} /> : znikloKonto ? null : <IkonaKonta d={konto.dostawca} size={15} />}
            <span>{nazwaModelu}</span>
            {nazwaWys && <span className="ka-cmodel-eff">{nazwaWys}</span>}
            <W_dol size={14} />
          </button>
          {mod && (
            <div className={`${km} is-right is-wide km-model`} style={kmStyl} role="menu" aria-label={ta.pole.kontoIModel}>
              {(!realny || znikloKonto) && (
                <>
                  {kontaWMenu}
                  {!znikloKonto && <MenuSep />}
                </>
              )}
              {!znikloKonto && <MenuNaglowek>{realny && c.konta.length > 1 ? `${ta.pole.model} · ${DOSTAWCA[konto.dostawca].nazwa} ${konto.nazwa}` : ta.pole.model}</MenuNaglowek>}
              {znikloKonto ? null : realny ? (
                katalog === null ? (
                  <MenuPoz nazwa={ta.pole.wczytujeModele} />
                ) : !katalog.length ? (
                  <MenuPoz rola="menuitemradio" wybrane nazwa={ta.pole.zPlanu} opis={ta.pole.bezListy} />
                ) : (
                  <div className="km-modele" ref={listaModeli}>
                    {widoczneModele.map((m) => (
                      <MenuPoz
                        key={m.slug ?? 'domyslny'}
                        rola="menuitemradio"
                        nazwa={
                          m === zalecany ? (
                            <>
                              {nazwaZKatalogu(m)} <span className="km-badge">{ta.pole.zalecany}</span>
                            </>
                          ) : (
                            nazwaZKatalogu(m)
                          )
                        }
                        opis={spozaListy && m === wyb.model ? ta.pole.spozaListy : undefined}
                        wybrane={m === wyb?.model}
                        onClick={() => c.setWybor?.(konto.id, { model: m.slug, wysilek: c.wybor?.(konto.id)?.wysilek ?? null })}
                      />
                    ))}
                  </div>
                )
              ) : (
                // Bez prawdziwego Kamila nie zgadujemy nazw modeli: listę podaje dopiero program dostawcy (GET /ai/{dostawca}/modele).
                <MenuPoz rola="menuitemradio" wybrane nazwa={ta.pole.zPlanu} opis={ta.pole.poPolaczeniu} />
              )}
              {realny ? (
                wyb &&
                wyb.model.wysilki.length > 0 && (
                  <>
                    <MenuSep />
                    <MenuNaglowek>{ta.pole.dokladnosc}</MenuNaglowek>
                    <div className="km-effort" role="group" aria-label={ta.pole.dokladnosc} style={{ gridTemplateColumns: `repeat(${kolumnyPoziomow(wyb.model.wysilki.length)}, 1fr)` }}>
                      {wyb.model.wysilki.map((w) => (
                        <button
                          key={w.id}
                          type="button"
                          role="menuitemradio"
                          aria-checked={w.id === wyb.wysilek}
                          onClick={() => c.setWybor?.(konto.id, { model: wyb.model.slug, wysilek: w.id })}
                        >
                          {nazwaWysilku(w.id)}
                        </button>
                      ))}
                    </div>
                  </>
                )
              ) : (
                <>
                  <MenuSep />
                  <MenuNaglowek>{ta.pole.dokladnosc}</MenuNaglowek>
                  <div className="km-effort" role="group" aria-label={ta.pole.dokladnosc} style={{ gridTemplateColumns: `repeat(${kolumnyPoziomow(WYSILEK.length)}, 1fr)` }}>
                    {WYSILEK.map((w) => (
                      <button key={w.id} type="button" role="menuitemradio" aria-checked={w.id === c.wysilek} onClick={() => c.setWysilek(w.id)}>
                        {w.nazwa}
                      </button>
                    ))}
                  </div>
                </>
              )}
              {realny && wyb && !wyb.zalecane && zalecany && (
                <MenuPoz
                  ikona={<Przywroc size={16} />}
                  nazwa={ta.pole.przywroc}
                  opis={ta.pole.przywrocOpis(nazwaZKatalogu(zalecany), napisWysilku({ wysilek: dokladnoscZalecana(zalecany), model: zalecany }))}
                  onClick={() => c.setWybor?.(konto.id, { model: null, wysilek: null })}
                />
              )}
              {!realny && c.wysilek !== 'sredni' && <MenuPoz ikona={<Przywroc size={16} />} nazwa={ta.pole.przywroc} onClick={() => c.setWysilek('sredni')} />}
              {realny && konto !== BEZ_KONTA && !znikloKonto && (
                <>
                  <MenuSep />
                  {kontaWMenu}
                </>
              )}
            </div>
          )}
        </div>
        <span className="ka-cwyslij">
        {mikrofon && (
          <button type="button" className="ka-cbtn ka-cmic" onMouseDown={bezZabieraniaFokusu} onClick={() => void dykt.zacznij()} aria-label={ta.dyktowanie.dyktuj} title={ta.dyktowanie.dyktujOpis(skrot('⇧', 'D'))}>
            <Mikrofon size={17} />
          </button>
        )}
        {zajety && onZatrzymaj && (
          <button type="button" className="ka-cstop" onClick={zatrzymaj} disabled={stop} aria-label={ta.pole.zatrzymajOpis(skrot('.'))} title={ta.pole.zatrzymajOpis(skrot('.'))}>
            {stop ? <CircleNotch size={15} className="ka-spin" /> : <Stop size={13} weight="fill" />}
            <span>{stop ? ta.pole.zatrzymuje : ta.pole.zatrzymaj}</span>
          </button>
        )}
        <button type="submit" className="ka-csend" aria-label={zajety ? ta.pole.doKolejki : ta.pole.wyslij} disabled={pusto} hidden={zajety && !!onZatrzymaj && pusto}>
          <ArrowUp size={18} weight="bold" />
        </button>
        </span>
      </div>
    </form>
  );
}


/** Miejsce na konto, zanim człowiek połączy pierwsze (tylko w polu wpisu prawdziwego Kamila, nigdy na liście kont). */
const KONTO_ZNIKLO: KontoAI = { id: '', dostawca: 'claude', nazwa: ta.bezKonta.nazwa, login: '', plan: T.konta.polaczPonownie, limit: -1 };
const BEZ_KONTA: KontoAI = { id: '', dostawca: 'claude', nazwa: ta.bezKonta.nazwa, login: ta.bezKonta.login, plan: T.konta.polaczPonownie, limit: -1 };

const STOPKA = ta.stopka;

/** Ogłasza zmianę stanu otwartego zlecenia (np. Pracuje → Gotowe). Przy otwarciu rozmowy nic nie mówi. */
function StanDlaCzytnika({ z }: { z: Zlecenie }) {
  const [tekst, setTekst] = useState('');
  const stan = stanZlecenia(z);
  const poprzedni = useRef(stan);
  useEffect(() => {
    if (poprzedni.current === stan) return;
    poprzedni.current = stan;
    setTekst(stan === 'gotowe' ? ta.watek.gotowe(z.tytul) : `${STATUS_TXT[stan]}: ${z.tytul}`);
  }, [stan, z.tytul]);
  return (
    <p className="ka-sr" role="status" aria-live="polite">
      {tekst}
    </p>
  );
}

/** „2 min 10 s”, „45 s”. */
function czasPracy(sekundy: number): string {
  const s = Math.max(1, Math.round(sekundy));
  return s < 60 ? ta.watek.sekund(s) : ta.watek.minut(Math.floor(s / 60), s % 60);
}

/** Pod odpowiedzią: zwinięty zapis tego, co Kamil robił (kroki, czas, model), zamiast śladu, który znikał po „Gotowe”. */
function PrzebiegPracy({ p }: { p: PrzebiegZlecenia & { zatrzymane?: boolean } }) {
  const dokladnosc = p.wysilek ? nazwaWysilku(p.wysilek) : null;
  const kroki = krokiPracy(p, jezyk);
  return (
    <details className="ka-przebieg">
      <summary>
        <span>{ta.watek.jakPracowal}</span>
        <small>
          {p.zatrzymane && `${ta.watek.zatrzymane} · `}
          {ta.watek.przebieg(czasPracy(p.sekundy), p.model ? (dokladnosc ? `${p.model}, ${dokladnosc}` : p.model) : null)}
          {kroki.length > 0 && ` · ${ta.watek.krokow(kroki.length)}`}
        </small>
      </summary>
      {kroki.length ? (
        <ol className="ka-kroki">
          {kroki.map((k, i) => (
            <li key={i}>
              <Check size={14} aria-hidden="true" />
              <span>{k}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="ka-przebieg-pusto">{ta.watek.bezKrokow}</p>
      )}
    </details>
  );
}

/* ---------- pulpit: start aplikacji i nowe zlecenie ---------- */

function Pulpit({
  s,
  zespol,
  zlecenia,
  teraz: czynnosci,
  onSend,
  onOpen,
  projekt,
  onBezProjektu,
}: {
  s: Setup;
  /** Slack albo Teams działa, więc Kamil widzi rozmowy zespołu. */
  zespol: boolean;
  zlecenia: Zlecenie[];
  /** Co Kamil robi w tej chwili w rozmowach w toku. */
  teraz: Record<string, Czynnosc>;
  onSend: Wyslij;
  onOpen: (id: string) => void;
  /** Nowe zlecenie trafi do tego projektu. */
  projekt?: string;
  onBezProjektu: () => void;
}) {
  const [propozycja, setPropozycja] = useState<Propozycja>();
  const [wszystkie, setWszystkie] = useState(false);
  const { prefs, bezKonta, polaczono, idzUstawienia } = useKamil();
  const zKarta = useCzekajaceSzkice();
  // Zlecenie, którego szkic czeka na decyzję, jest już w linijce wyżej, więc nie pojawia się drugi raz na liście pod nią.
  const czeka = zlecenia.filter((z) => czekaNaMnie(z) && !z.msgs.some((m) => m.kto === 'kamil' && m.szkice?.some((id) => zKarta.includes(id))));
  const wToku = zlecenia.filter((z) => z.status === 'w-toku' && !z.archiwum && z.osoby.includes('ty'));
  const { poczta, aplikacje, kalendarz } = usePodlaczone(s);
  // Gotowe zadania dopasowane do tego, co jest podłączone. Bez poczty zadania, które działają bez niej, i „Połącz pocztę”.
  const zadania = zadaniaNaStart(poczta === true, aplikacje, zespol, kalendarz);
  // Zadanie wybrane na ostatnim ekranie konfiguracji Kamil bierze od razu.
  useEffect(() => {
    const pierwsze = wezPierwsze();
    if (pierwsze) onSend(pierwsze.polecenie);
  }, []);

  return (
    <div className="ka-scroll ka-home-wrap">
      <div className="ka-home">
        {bezKonta && polaczono ? (
          <section className="ka-pierwsze" aria-labelledby="ka-pierwsze-t">
            <h1 id="ka-pierwsze-t">
              <TytulKont />
            </h1>
            <PierwszeKonto onOk={(k) => polaczono(k.dostawca, k.konto)} />
          </section>
        ) : (
          <>
            <KamilNaStarcie />
            <h1>{ta.pulpit.pytanie}</h1>
          </>
        )}
        {projekt && (
          <p className="ka-home-proj">
            <FolderOpen size={15} />
            {ta.pulpit.wProjekcie(projekt)}
            <button type="button" className="ka-ib is-sm" onClick={onBezProjektu} aria-label={ta.pulpit.bezProjektu}>
              <X size={13} />
            </button>
          </p>
        )}

        <Composer
          onSend={(...a) => {
            SZKIC_STARTU = '';
            onSend(...a);
          }}
          autoFocus
          wartosc={propozycja}
          klucz="start"
          szkic={SZKIC_STARTU}
          onSzkic={(t) => {
            SZKIC_STARTU = t;
          }}
        />

        <CzekaNaDecyzje rozmowy={zlecenia} onOpen={onOpen} />
        <ProgramyWTle />
        <PrzerwaneZlecenia />

        {czeka.length > 0 && (
          <section className="ka-inbox" aria-label={ta.pulpit.czeka}>
            <h2>{ta.panel.czeka}</h2>
            <ul>
              {czeka.map((z) => {
                const w = z.pierwsze ? dopasuj(WYNIKI[z.pierwsze], s) : undefined;
                const pyta = w?.pytanie && !z.odpowiedz ? w.pytanie : undefined;
                const zg = pyta ? undefined : w?.zgoda;
                return (
                  <li key={z.id}>
                    <button type="button" className="ka-inbox-row" onClick={() => onOpen(z.id)}>
                      <span className="ka-inbox-st">
                        <i className="ka-dot" aria-hidden="true" />
                      </span>
                      <span className="ka-inbox-text">
                        <b>{pyta?.tytul ?? zg?.tytul ?? z.tytul}</b>
                        <small>{pyta ? z.tytul : zg ? `${z.tytul}, ${zg.gdzie.split(' · ')[0]}` : (z.uwaga ?? opisSkad(z))}</small>
                      </span>
                      <span className="ka-inbox-go">
                        {pyta ? ta.pulpit.odpowiedz : zg?.przycisk ? ta.pulpit.sprawdzI(zg.przycisk) : z.uwaga ? ta.pulpit.napraw : ta.pulpit.otworz}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        {wToku.length > 0 && (
          <section className="ka-inbox" aria-label={T.zadaniaStart.wToku}>
            <h2>{T.zadaniaStart.wToku}</h2>
            <ul>
              {wToku.map((z) => {
                const teraz = z.msgs.filter((m) => m.kto === 'pracuje').at(-1);
                return (
                  <li key={z.id}>
                    <button type="button" className="ka-inbox-row" onClick={() => onOpen(z.id)}>
                      <span className="ka-inbox-st">
                        <StatusIkona status="w-toku" cicho />
                      </span>
                      <span className="ka-inbox-text">
                        <b>{z.tytul}</b>
                        <small>{teraz ? coRobi(teraz.tekst, czynnosci[z.id]).glowna : opisSkad(z)}</small>
                      </span>
                      <span className="ka-inbox-go">{T.zadaniaStart.zobacz}</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        {!(bezKonta && polaczono) && <TwojeZadania onWybierz={(t) => setPropozycja((p) => nastepna(p, t))} onWszystkie={() => idzUstawienia('instrukcje')} />}

        {prefs.podpowiedzi && !(bezKonta && polaczono) && (
          <section className="ka-start" aria-label={T.zadaniaStart.naglowek}>
            <h2>{T.zadaniaStart.naglowek}</h2>
            <div className="ka-start-lista">
              {(wszystkie ? zadania : zadania.slice(0, ILE_ZADAN)).map((t) => (
                <button key={t.id} type="button" onClick={() => onSend(t.polecenie)}>
                  {IKONA_STARTU[t.id]}
                  <span>
                    <b>{t.nazwa}</b>
                    <small>{t.wynik}</small>
                  </span>
                </button>
              ))}
            </div>
            <button type="button" className="ka-start-poczta" aria-expanded={wszystkie} onClick={() => setWszystkie((x) => !x)}>
              {wszystkie ? T.zadaniaStart.mniej : T.zadaniaStart.wiecej}
              {wszystkie ? <CaretUp size={14} /> : <CaretDown size={14} />}
            </button>
            {poczta === false && (
              <button type="button" className="ka-start-poczta" onClick={() => idzUstawienia('poczta')}>
                <EnvelopeSimple size={16} />
                {ta.pulpit.polaczPoczte}
                <CaretRight size={14} />
              </button>
            )}
          </section>
        )}
      </div>
    </div>
  );
}

export const IKONA_STARTU: Record<IdZadania, ReactNode> = {
  przeglad: <SunHorizon size={18} />,
  ominelo: <ChatsCircle size={18} />,
  spotkanie: <Kalendarz size={18} />,
  odpowiedzi: <EnvelopeSimple size={18} />,
  faktury: <Receipt size={18} />,
  zadania: <ListaKrokow size={18} />,
  klienci: <UsersThree size={18} />,
  wplaty: <ChartBar size={18} />,
  przypomnienie: <EnvelopeSimple size={18} />,
  porownanie: <FileXls size={18} />,
  przepisy: <Globus size={18} />,
  lista: <ListaKrokow size={18} />,
  oferta: <FileText size={18} />,
  budzet: <FileXls size={18} />,
  przekazanie: <ArrowsLeftRight size={18} />,
  nowaOsoba: <UserPlus size={18} />,
  wolne: <Kalendarz size={18} />,
};

/** Co Kamil ma podłączone. Poczta: skrzynka w Ustawieniach albo logowanie w jego oknie internetowym; w podglądzie
 *  z konfiguracji. null: jeszcze nie wiadomo (wtedy zadania bez poczty, bez przycisku „Połącz”). */
function usePodlaczone(s: Setup): { poczta: boolean | null; aplikacje: PodlaczonaAplikacja[]; kalendarz: boolean } {
  const zKonfiguracji = Object.values(s.tools).some((v) => v === 'ok');
  const [jest, setJest] = useState<boolean | null>(wAplikacji() ? null : zKonfiguracji);
  const [aplikacje, setAplikacje] = useState<PodlaczonaAplikacja[]>([]);
  const [kalendarz, setKalendarz] = useState(false);
  useEffect(() => {
    if (!wAplikacji()) return;
    let zyje = true;
    void Promise.all([apiAi.poczta().catch(() => []), apiAi.pocztaWPrzegladarce().catch(() => ({ zalogowane: [] }))]).then(
      ([skrzynki, okno]) => zyje && setJest(skrzynki.length > 0 || okno.zalogowane.length > 0),
    );
    apiAi.aplikacje().then((a) => zyje && setAplikacje(a.aplikacje), () => {});
    apiAi.mozliwosciRutyn().then((m) => zyje && setKalendarz(m.przed_spotkaniem), () => {});
    return () => {
      zyje = false;
    };
  }, []);
  return { poczta: jest, aplikacje, kalendarz };
}

/* ---------- wątek ---------- */

function Watek({
  s,
  z,
  teraz,
  szukane,
  zmien,
  onSend,
  rutyny,
  onCofnij,
  onNapraw,
  onPolacz,
  onPoczta,
  onWznow,
  onZmienZadanie,
  onDokoncz,
  onZatrzymaj,
  toast,
  modele,
  onJeszczeRaz,
  onRegularnie,
  onRozgalez,
  onFormularz,
}: {
  s: Setup;
  z: Zlecenie;
  /** Co Kamil robi w tej chwili (z użytego narzędzia), gdy pracuje w tej rozmowie. */
  teraz?: Czynnosc;
  /** Rozmowa otwarta z wyników szukania: do jakiego tekstu przewinąć. */
  szukane: Szukane | null;
  /** „Zatrzymaj” pracę Kamila (tylko prawdziwy Kamil: okno aplikacji albo sparowany telefon). */
  onZatrzymaj?: () => Promise<boolean>;
  zmien: (id: string, f: (z: Zlecenie) => Partial<Zlecenie>) => void;
  onSend: Wyslij;
  rutyny: Rutyna[];
  onCofnij: (id: string) => void;
  onNapraw: (msgId: number, pomin: boolean) => void;
  onPolacz: (idKonta: string) => void;
  onPoczta: () => void;
  onWznow: (polecenie: string) => void;
  /** „Zmień” przy zadaniu, które Kamil robi sam: słowa człowieka i to, co Kamil dostaje. */
  onZmienZadanie: (uwaga: string, polecenie: string) => void;
  /** Formularz wypełniony: serwer dopisał dane do rozmowy i Kamil pracuje dalej. */
  onFormularz: () => void;
  /** „Dokończ” pod przerwaną pracą: Kamil sprawdza, co już zrobił, i robi resztę. */
  /** true: praca, którą człowiek sam zatrzymał („Wznów”) */
  onDokoncz: (zatrzymane?: boolean) => void;
  toast: Powiedz;
  modele: ModelDoWyboru[];
  /** Ta sama wiadomość drugi raz; `model` tylko do tego zlecenia. */
  onJeszczeRaz: (tekst: string, pliki?: Plik[], narzedzia?: string[], model?: string) => void;
  /** „Rób to regularnie”: formularz stałego zadania z tą prośbą. */
  onRegularnie: (prosba: string, odpowiedz: number) => void;
  onRozgalez: (msgId: number) => void;
}) {
  const ostatni = z.msgs[z.msgs.length - 1];
  const kroki = ostatni?.kto === 'pracuje' ? (ostatni.kroki?.length ?? 0) : 0;
  const moja = z.msgs.reduce((id, x) => (x.kto === 'ty' ? String(x.id) : id), '');
  const miejsce = useMiejsceCzytania(z.id, ostatni ? `${ostatni.id}:${ostatni.kto}` : '', moja, ostatni?.kto === 'pracuje', `${z.msgs.length}|${z.status}|${z.odpowiedz ?? ''}|${z.zgoda ?? ''}|${kroki}`);
  useSzukaneWRozmowie(miejsce.okno, miejsce.watek, szukane, miejsce.naPrzewin);
  useCzystaKopia(miejsce.watek);
  const czekaNizej = z.status === 'czeka';
  const { prefs, bezKonta } = useKamil();
  const naSerwerze = serwerWlasciciela(pilot.stan.umie);
  const [propozycja, setPropozycja] = useState<Propozycja>();
  // Wynik stałego zadania przychodzi co dzień z tą samą zgodą: przyciski są tylko pod najnowszą wiadomością.
  const zadanieW = new Map(z.msgs.flatMap((m) => ((m.kto === 'kamil' || m.kto === 'pracuje') && m.zadania ? m.zadania.map((id) => [id, m.id] as const) : [])));
  const zadaniaPod = (m: { id: number; zadania?: number[] }, zmiana: boolean) =>
    m.zadania
      ?.filter((id) => zadanieW.get(id) === m.id)
      .map((id) => <ZadanieSamo key={`zadanie-${id}`} id={id} odswiez={z.msgs.length} onZmien={zmiana ? onZmienZadanie : undefined} />);
  const popraw = (m: Kolejka) => setPropozycja((p) => ({ ...nastepna(p, m.tekst), moja: { pliki: m.pliki, narzedzia: m.narzedzia } }));
  useEffect(() => przestanCzytac, []);
  const doPola = (tekst: string) => setPropozycja({ tekst, moja: {} });
  const zapytajO = (cytat: string) => doPola(T.fragment.zdanie(cytat));
  const ponow = (m: Kolejka, model?: string) => {
    const { pliki, brak } = plikiMojej(m.pliki);
    if (brak.length) return popraw(m); // plik trzeba dołączyć jeszcze raz, więc wysyła człowiek
    onJeszczeRaz(m.tekst, pliki.length ? pliki : undefined, m.narzedzia, model);
  };
  const dopiszPlik = (id: number, p: PlikNaDysku) =>
    zmien(z.id, (x) => ({
      msgs: x.msgs.map((y) => (y.id === id && y.kto === 'kamil' ? { ...y, pliki: [...(y.pliki ?? []).filter((q) => q.klucz !== p.klucz), p] } : y)),
    }));
  const usunWiadomosc = (id: number) => {
    const bylo = z;
    const zmiana = bezWiadomosci(z, id, tytulZ, ta.noweZlecenie);
    const m = z.msgs.find((x) => x.id === id);
    zmien(z.id, (x) => bezWiadomosci(x, id, tytulZ, ta.noweZlecenie) as Partial<Zlecenie>);
    zapomnijCoDalej(z.id);
    const zPlikami = prawdziwyKamil() && m?.kto === 'ty' && !!m.pliki?.some((p) => p.klucz);
    toast(zPlikami ? T.menuTresci.usunietoZPlikami : T.menuTresci.usunieto, () => zmien(z.id, (x) => zWiadomoscia(x, bylo, zmiana, id) as Partial<Zlecenie>));
  };
  /** Decyzja, na którą Kamil czeka, i prośba, nad którą pracuje, zostają w rozmowie. */
  const doUsuniecia = (m: Msg) =>
    z.msgs.length > 1 &&
    (m.kto === 'kamil'
      ? !m.prosby?.some((p) => p.stan === 'czeka') && !(m.szkice?.length && z.status !== 'gotowe')
      : !(z.status === 'w-toku' && String(m.id) === moja));
  const zKolejki = (ktora: number) => zmien(z.id, (x) => ({ kolejka: (x.kolejka ?? []).filter((_, j) => j !== ktora) }));

  return (
    <>
      <Znajdz okno={miejsce.okno} obszar={miejsce.watek} ostatnio={szukane?.fraza} />
      <div className="ka-scroll" ref={miejsce.okno} onScroll={miejsce.naPrzewin}>
        {/* Rozmowa jako dziennik: czytnik ekranu czyta nowe odpowiedzi Kamila, gdy się pojawią. */}
        <div className="ka-thread" ref={miejsce.watek} role="log" aria-label={ta.watek.rozmowa} aria-relevant="additions">
          {z.archiwum && (
            <p className="ka-archbar" role="status">
              <Archiwum size={15} />
              <span>{ta.watek.archiwum}</span>
              <button type="button" className="ka-pill is-ghost is-sm" onClick={() => zmien(z.id, () => ({ archiwum: false }))}>
                {ta.watek.przywroc}
              </button>
            </p>
          )}
          <p className="ka-src">
            <KanalIkona k={z.kanal} />
            <span>{opisSkad(z)}</span>
          </p>
          {z.pierwsze && <PierwszeZadanie s={s} task={z.pierwsze} z={z} zmien={zmien} />}
          {z.msgs.map((m) =>
            m.kto === 'osoba' ? (
              <div key={m.id} className="ka-a ka-p">
                <div className="ka-who">
                  <Awatar id={m.autor} s={s} size={22} />
                  <b>{osoba(m.autor, s)}</b>
                </div>
                <p>{m.tekst}</p>
              </div>
            ) : m.kto === 'ty' ? (
              <div key={m.id} className="ka-u">
                {m.pliki && (
                  <ul className="ka-u-files" aria-label={ta.watek.pliki}>
                    {m.pliki.map((p, i) => (
                      <KafelekPliku key={`${p.nazwa}${i}`} p={p} />
                    ))}
                  </ul>
                )}
                {m.tekst && <MojTekst tekst={m.tekst} />}
                {m.narzedzia && (
                  <p className="ka-u-tools">
                    {m.narzedzia.map((n) => (
                      <span key={n}>{n}</span>
                    ))}
                  </p>
                )}
                <AkcjeMojej tekst={m.tekst} onPopraw={() => popraw(m)}>
                  <MenuMojej
                    tekst={m.tekst}
                    modele={modele}
                    onPopraw={() => popraw(m)}
                    onPonow={z.status === 'w-toku' || (pilotAktywny() && m.pliki?.length) ? undefined : (model) => ponow(m, model)}
                    onUsun={doUsuniecia(m) ? () => usunWiadomosc(m.id) : undefined}
                    powiedz={toast}
                  />
                </AkcjeMojej>
              </div>
            ) : m.kto === 'blad' ? (
              <div key={m.id} className="ka-a">
                <Kamil />
                <KartaBledu stan={m.stan} onNapraw={(pomin) => onNapraw(m.id, pomin)} />
              </div>
            ) : m.kto === 'pracuje' ? (
              <div key={m.id} className="ka-a">
                <Kamil />
                {m.kroki && m.kroki.length > 1 && (
                  <ol className="ka-kroki">
                    {m.kroki.slice(0, -1).map((k, i) => (
                      <li key={i}>
                        <Check size={14} aria-hidden="true" />
                        <span>{k}</span>
                      </li>
                    ))}
                  </ol>
                )}
                <p className="ka-shimmer">{coRobi(m.tekst, teraz).glowna}</p>
                {coRobi(m.tekst, teraz).drobna && <p className="ka-teraz">{coRobi(m.tekst, teraz).drobna}</p>}
                {zadaniaPod(m, false)}
                {m.formularze?.map((f) => <KafelekFormularza key={f} id={f} zlecenie={z.id} onKoniec={onFormularz} />)}
                {/* „Zatrzymaj” jest w polu wpisu (także na telefonie); tu tylko to, co Kamil robi teraz. */}
              </div>
            ) : (
              <div key={m.id} className="ka-a">
                <Kamil />
                {m.rutyna && (
                  <ZapisanaRutyna kiedy={m.rutyna.kiedy} jest={rutyny.some((r) => r.id === m.rutyna!.id)} onCofnij={() => onCofnij(m.rutyna!.id)} />
                )}
                <div className="ka-md" data-tresc>
                  <TekstKamila tekst={projektyZTekstu(m.tekst).tekst} />
                </div>
                {projektyZTekstu(m.tekst).projekty.map((p, i, wszystkie) => {
                  const obraz = m.pliki?.find((x) => x.nazwa === p.obraz);
                  return <KartaProjektu key={p.id} p={p} odRazu={m.id === ostatni?.id && i === wszystkie.length - 1} obraz={obraz && <PlikOdKamila p={obraz} duzy />} />;
                })}
                {m.przebieg && <PrzebiegPracy p={m.przebieg} />}
                {m.tekst.trim() && (
                  <KopiujOdpowiedz>
                    {wAplikacji() && !m.pliki?.some((p) => p.nazwa.startsWith(PLIK_CALOSCI)) && (
                      <ZapiszOdpowiedz
                        zlecenie={z.id}
                        tytul={z.tytul}
                        tekst={m.tekst}
                        onPlik={(p) => dopiszPlik(m.id, p)}
                      />
                    )}
                    <MenuKamila
                      zlecenie={z.id}
                      tytul={z.tytul}
                      m={m}
                      prosba={prosbaPrzed(z.msgs, m.id)}
                      plikGotowy={m.pliki?.find((p) => p.nazwa.startsWith(PLIK_CALOSCI))?.nazwa}
                      onPlik={(p) => dopiszPlik(m.id, p)}
                      doPola={doPola}
                      onRegularnie={(prosba) => onRegularnie(prosba, m.id)}
                      onRozgalez={() => onRozgalez(m.id)}
                      onUsun={doUsuniecia(m) ? () => usunWiadomosc(m.id) : undefined}
                      powiedz={toast}
                    />
                  </KopiujOdpowiedz>
                )}
                {m.plik && <PlikWyniku nazwa={m.plik.nazwa} rodzaj={m.plik.rodzaj} />}
                {bezObrazowProjektow(m.pliki, m.tekst)?.map((p) => <PlikOdKamila key={p.klucz} p={p} duzy={m.pliki!.filter((x) => toObraz(x.nazwa)).length <= DUZYCH_OBRAZOW} />)}
                {m.szkice?.map((id) => <KartaSzkicu key={id} id={id} />)}
                {zadaniaPod(m, ostatni?.kto !== 'pracuje')}
                {m.pamiec?.map((f) => (
                  <ZapamietaneWZleceniu
                    key={f.id}
                    fakt={f}
                    onZmien={(zakres) =>
                      zmien(z.id, (x) => ({
                        msgs: x.msgs.map((y) =>
                          y.id === m.id && y.kto === 'kamil' ? { ...y, pamiec: y.pamiec?.map((p) => (p.id === f.id ? { ...p, zakres, przeniesiony: p.przeniesiony || zakres === 'osoba' } : p)) } : y,
                        ),
                      }))
                    }
                  />
                ))}
                {m.formularze?.map((f) => <KafelekFormularza key={f} id={f} zlecenie={z.id} onKoniec={onFormularz} />)}
                {(!pilotAktywny() || przejmieszStad(pilot.stan.umie)) && m.prosby?.filter((p) => !pilotAktywny() || naSerwerze || !p.usluga).map((p) => (p.usluga ? <KafelekPolacz key={p.id} prosba={p} onZmiana={(nowa) => zmien(z.id, (x) => ({ msgs: zProsba(x.msgs, nowa) }))} /> : <KafelekProsby key={p.id} prosba={p} onWznow={onWznow} onKoniec={onFormularz} />))}
                {pilotAktywny() && !naSerwerze && (m.polacz || m.poczta || m.prosby?.some((p) => p.stan === 'czeka' && (p.usluga || !przejmieszStad(pilot.stan.umie)))) && <p className="ka-side-empty">{ta.dokonczNaKomputerze}</p>}
                {mozeDokonczyc(z, m.id) && (
                  <div className="ka-ask-foot">
                    <span className="ka-ask-q" />
                    {/* Bez konta „Dokończ” nic nie da: przycisk łączy konto, a praca rusza potem sama. */}
                    <button type="button" className={`ka-pill${m.polacz ? ' is-ghost' : ''}`} onClick={() => (bezKonta && !m.polacz ? onPolacz('') : onDokoncz())}>
                      {bezKonta && !m.polacz ? ta.pole.polaczKonto : ta.watek.dokoncz}
                    </button>
                  </div>
                )}
                {mozeWznowic(z, m.id) && (
                  <div className="ka-ask-foot">
                    <span className="ka-ask-q" />
                    <button type="button" className="ka-pill is-ghost" onClick={() => onDokoncz(true)}>
                      {ta.watek.wznow}
                    </button>
                  </div>
                )}
                {m.polacz && (!pilotAktywny() || naSerwerze) && (
                  <div className="ka-ask-foot">
                    <span className="ka-ask-q" />
                    <button type="button" className="ka-pill" onClick={() => onPolacz(m.polacz!)}>
                      {ta.watek.polaczPonownie}
                    </button>
                  </div>
                )}
                {m.poczta === true && (!pilotAktywny() || naSerwerze) && (
                  <div className="ka-ask-foot">
                    <span className="ka-ask-q" />
                    <button type="button" className="ka-pill" onClick={onPoczta}>
                      <EnvelopeSimple size={16} /> {ta.watek.polaczPoczte}
                    </button>
                  </div>
                )}
                {typeof m.poczta === 'object' && (!pilotAktywny() || naSerwerze) && (
                  <div className="ka-ask-foot kp-zaloguj">
                    {(['gmail', 'outlook'] as const).map((u) => (
                      <ZalogujPoczte key={u} usluga={u} zadanie={(m.poczta as { zadanie: string }).zadanie} rozmowa={z.id} onWznow={onWznow} onKoniec={onFormularz} onOauth={onPoczta} />
                    ))}
                  </div>
                )}
                {m === ostatni && z.status === 'gotowe' && !m.polacz && !m.poczta && !m.prosby?.some((p) => p.stan === 'czeka' && p.usluga) && <EkranZOdpowiedzi tekst={m.tekst} />}
                {prefs.podpowiedzi && m === ostatni && z.status === 'gotowe' && !z.kolejka?.length && (
                  <CoDalej zlecenie={z.id} wpis={m.id} onPojawily={miejsce.uroslo} onWybierz={(t) => setPropozycja((p) => nastepna(p, t))} />
                )}
              </div>
            ),
          )}
        </div>
      </div>
      {/* Zmiana stanu „Pracuje → Gotowe / Czeka na Ciebie” ogłaszana czytnikowi ekranu (bez powtarzania przy wejściu). */}
      <StanDlaCzytnika z={z} />
      {/* `moja`: cytat jest częścią wiadomości, więc następna podpowiedź go nie zastępuje. */}
      <ZapytajOFragment obszar={miejsce.watek} onZapytaj={zapytajO} wiecej={<MenuZaznaczenia obszar={miejsce.watek} przycisk onZapytaj={zapytajO} onZlec={onSend} powiedz={toast} />} />
      <MenuZaznaczenia obszar={miejsce.watek} onZapytaj={zapytajO} onZlec={onSend} powiedz={toast} />
      <div className="ka-bottom">
        {miejsce.daleko && (
          <button
            type="button"
            className={`ka-nizej${czekaNizej || miejsce.nowe ? ' is-tekst' : ''}`}
            aria-label={czekaNizej || miejsce.nowe ? undefined : ta.watek.naKoniec}
            title={czekaNizej || miejsce.nowe ? undefined : ta.watek.naKoniec}
            onClick={miejsce.nowe && !czekaNizej ? miejsce.pokazOstatni : miejsce.naKoniec}
          >
            {czekaNizej ? ta.watek.czekaNizej : miejsce.nowe && ta.watek.nowaOdpowiedz}
            <W_dol size={18} aria-hidden="true" />
          </button>
        )}
        {z.kolejka && z.kolejka.length > 0 && (
          <section className="ka-queue" aria-label={ta.watek.kolejka}>
            <p className="ka-queue-head">
              <Clock size={14} />
              {wiadomosciCzeka(z.kolejka.length)}. {ta.watek.przeczyta}
            </p>
            <ul>
              {z.kolejka.map((k, i) => (
                <li key={i}>
                  {k.pliki && <Paperclip size={14} aria-label={ta.watek.zPlikami} />}
                  <span>{k.tekst || k.pliki?.map((p) => p.nazwa).join(', ')}</span>
                  <button
                    type="button"
                    className="ka-ib is-sm"
                    aria-label={ta.watek.poprawZKolejki}
                    title={ta.watek.poprawZKolejki}
                    onClick={() => {
                      zKolejki(i);
                      popraw(k);
                    }}
                  >
                    <PencilSimple size={14} />
                  </button>
                  <button type="button" className="ka-ib is-sm" aria-label={ta.watek.usunZKolejki} title={ta.watek.usunZKolejki} onClick={() => zKolejki(i)}>
                    <X size={14} />
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}
        <Composer onSend={onSend} wartosc={propozycja} zajety={z.status === 'w-toku'} onZatrzymaj={onZatrzymaj} wWatku klucz={z.id} szkic={z.wpis} onSzkic={(t) => (t !== (z.wpis ?? '') ? zmien(z.id, () => ({ wpis: t })) : undefined)} />
        <p className="ka-disc">
          {STOPKA}
        </p>
      </div>
    </>
  );
}

/** Własna wiadomość. Bardzo długa (wklejona umowa) pokazuje początek, żeby odpowiedź Kamila nie uciekła o kilka ekranów. */
function MojTekst({ tekst }: { tekst: string }) {
  const [cala, setCala] = useState(false);
  const dluga = useMemo(() => doZwiniecia(tekst), [tekst]);
  const akapit = useRef<HTMLParagraphElement>(null);
  useRozwinDlaSzukania(akapit, () => setCala(true));
  if (!dluga) return <p data-tresc>{tekst}</p>;
  const przelacz = () => {
    setCala(!cala);
    // Po zwinięciu widać początek wiadomości, a nie przypadkowe miejsce rozmowy.
    if (cala) requestAnimationFrame(() => akapit.current?.scrollIntoView({ block: 'nearest' }));
  };
  return (
    <>
      <p ref={akapit} data-tresc className={cala ? undefined : ZWINIETY}>
        {tekst}
      </p>
      <button type="button" className="ka-u-wiecej" aria-expanded={cala} onClick={przelacz}>
        {cala ? T.wspolne.zwin : T.wspolne.pokazWiecej}
      </button>
    </>
  );
}

/** Pod własną wiadomością: skopiuj ją albo weź z powrotem do pola, popraw i wyślij jeszcze raz. */
function AkcjeMojej({ tekst, onPopraw, children }: { tekst: string; onPopraw: () => void; children?: ReactNode }) {
  const [stan, setStan] = useState<'' | 'ok' | 'blad'>('');
  const kopiuj = () => {
    const nieWyszlo = () => setStan('blad');
    if (!navigator.clipboard) return nieWyszlo();
    void navigator.clipboard.writeText(tekst).then(() => {
      setStan('ok');
      window.setTimeout(() => setStan(''), 2000);
    }, nieWyszlo);
  };
  const napis = stan === 'ok' ? T.wspolne.skopiowano : T.wspolne.kopiuj;
  return (
    <div className={`ka-u-akcje${stan ? ' is-widac' : ''}`}>
      {stan === 'blad' && <span role="alert">{T.ui.nieSkopiowano}</span>}
      {tekst && (
        <button type="button" className="ka-ib is-sm" onClick={kopiuj} aria-label={napis} title={napis}>
          {stan === 'ok' ? <Check size={15} /> : <Kopiuj size={15} />}
        </button>
      )}
      <button type="button" className="ka-ib is-sm" onClick={onPopraw} aria-label={ta.watek.popraw} title={ta.watek.popraw}>
        <PencilSimple size={15} />
      </button>
      {children}
    </div>
  );
}

/** 1 wiadomość czeka, 3 wiadomości czekają, 5 wiadomości czeka. */
function wiadomosciCzeka(n: number): string {
  return ta.wiadomosciCzeka(n);
}

/** Co Kamil zapamiętał, z „Cofnij”. Wzór: Memory Chip z 21st.dev. */
function ZapisanyFakt({ tekst, jest, onCofnij }: { tekst: string; jest: boolean; onCofnij: () => void }) {
  return (
    <div className={`ka-tool${jest ? '' : ' is-off'}`}>
      <Brain size={16} />
      <b>{jest ? ta.pamiec.zapamietal : ta.pamiec.zapomnial}</b>
      <span className="ka-tool-detail" title={tekst}>
        {tekst}
      </span>
      {jest && (
        <button type="button" className="ka-tool-btn" onClick={onCofnij}>
          {ta.cofnij}
        </button>
      )}
    </div>
  );
}

/** Co Kamil zapamiętał w tym zleceniu, pod odpowiedzią: mówi wprost, kto to widzi, i daje „Cofnij” oraz, gdy
 *  poszło do całego zespołu, „Tylko dla mnie”. */
function ZapamietaneWZleceniu({
  fakt,
  onZmien,
}: {
  fakt: NonNullable<Extract<Msg, { kto: 'kamil' }>['pamiec']>[number];
  onZmien: (zakres: 'osoba' | 'zespol' | 'cofniete') => void;
}) {
  const [blad, setBlad] = useState('');
  const [czeka, setCzeka] = useState(false);
  const zrob = (akcja: () => Promise<unknown>, potem: 'osoba' | 'zespol' | 'cofniete') => {
    setCzeka(true);
    setBlad('');
    akcja()
      .then(() => onZmien(potem))
      .catch((e: unknown) => setBlad(trescBledu(e)))
      .finally(() => setCzeka(false));
  };
  const cofniete = fakt.zakres === 'cofniete';
  return (
    <div className={`ka-tool${cofniete ? ' is-off' : ''}`}>
      <Brain size={16} />
      <b>{cofniete ? ta.pamiec.zapomnial : fakt.zakres === 'zespol' ? ta.pamiec.dlaZespolu : ta.pamiec.dlaCiebie}</b>
      <span className="ka-tool-detail" title={fakt.tekst}>
        {fakt.tekst}
      </span>
      {!cofniete && fakt.zakres === 'zespol' && (
        <button type="button" className="ka-tool-btn" disabled={czeka} onClick={() => zrob(() => apiAi.przeniesFakt(fakt.id, 'osoba'), 'osoba')}>
          {ta.pamiec.tylkoDlaMnie}
        </button>
      )}
      {!cofniete && (
        <button
          type="button"
          className="ka-tool-btn"
          disabled={czeka}
          // Cofnięcie świeżego wpisu przywraca też to, co ten wpis zastąpił; po przeniesieniu po prostu zapominamy.
          onClick={() => zrob(() => (fakt.przeniesiony ? apiAi.zapomnijFakt(fakt.id) : apiAi.cofnijFakt(fakt.id)), 'cofniete')}
        >
          {ta.cofnij}
        </button>
      )}
      {blad && <span className="ka-tool-detail">{blad}</span>}
    </div>
  );
}

/** Zapisana rutyna nad odpowiedzią, z „Cofnij”. Wzór: Tool Memory z 21st.dev. */
function ZapisanaRutyna({ kiedy, jest, onCofnij }: { kiedy: string; jest: boolean; onCofnij: () => void }) {
  return (
    <div className={`ka-tool${jest ? '' : ' is-off'}`}>
      <ArrowsClockwise size={16} />
      <b>{jest ? ta.pamiec.rutyna : ta.pamiec.rutynaCofnieta}</b>
      <span className="ka-tool-detail">{jest ? ta.pamiec.robiSam(kiedy) : kiedy}</span>
      {jest && (
        <button type="button" className="ka-tool-btn" onClick={onCofnij}>
          {ta.cofnij}
        </button>
      )}
    </div>
  );
}

/** Źródło z wyniku („Poczta: 3 wątki”) jako wiersz z logo narzędzia. Wzór: Message Parts z 21st.dev. */
function zrodlo(tekst: string, s: Setup): { ikona: ReactNode; nazwa: string; szczegol: string } {
  const [glowa, ...reszta] = tekst.split(': ');
  const szczegol = reszta.join(': ');
  const poczta: BrandId = s.tools.outlook === 'ok' ? 'outlook' : 'gmail';
  if (glowa === ta.zrodlo.poczta) return { ikona: <BrandColor id={poczta} size={16} />, nazwa: poczta === 'outlook' ? 'Outlook' : 'Gmail', szczegol };
  if (glowa === ta.zrodlo.kalendarz) {
    const kal: BrandId = s.tools.outlook === 'ok' ? 'outlook' : 'googlecalendar';
    return { ikona: <BrandColor id={kal} size={16} />, nazwa: kal === 'outlook' ? 'Outlook' : ta.zrodlo.kalendarzGoogle, szczegol };
  }
  if (ta.zrodlo.arkusz(glowa)) return { ikona: <BrandColor id="googlesheets" size={16} />, nazwa: glowa, szczegol };
  if (glowa === 'HubSpot') return { ikona: <BrandColor id="hubspot" size={16} />, nazwa: 'HubSpot', szczegol };
  return { ikona: <FileText size={16} />, nazwa: glowa, szczegol };
}

/* Pierwsze zadanie z onboardingu: Kamil pracuje na oczach, oddaje wynik, a zapis czeka na zgodę. */
function PierwszeZadanie({
  s,
  task,
  z,
  zmien,
}: {
  s: Setup;
  task: TaskId;
  z: Zlecenie;
  zmien: (id: string, f: (z: Zlecenie) => Partial<Zlecenie>) => void;
}) {
  const w = useMemo(() => dopasuj(WYNIKI[task], s), [task, s]);
  // Krok liczony od startu zlecenia, nie od wejścia w wątek: po powrocie z innego zlecenia nie zaczyna od nowa.
  const pracuje = z.status === 'w-toku' && z.msgs.length === 0;
  if (pracuje && !STARTY_PIERWSZYCH.has(z.id)) STARTY_PIERWSZYCH.set(z.id, Date.now());
  const policz = () => (pracuje ? Math.min(w.kroki.length, Math.floor((Date.now() - (STARTY_PIERWSZYCH.get(z.id) ?? 0)) / 1000)) : w.kroki.length);
  const [, odswiez] = useState(0);
  const krok = policz();
  const later = useLater();

  useEffect(() => {
    if (krok >= w.kroki.length) return;
    const start = STARTY_PIERWSZYCH.get(z.id) ?? Date.now();
    later(() => {
      odswiez((n) => n + 1);
      if (krok + 1 >= w.kroki.length) zmien(z.id, (x) => (x.status === 'w-toku' ? { status: czekaNaCzlowieka(x) ? 'czeka' : 'gotowe' } : {}));
    }, Math.max(0, start + (krok + 1) * 1000 - Date.now()));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [krok]);

  if (krok < w.kroki.length) {
    return (
      <div className="ka-a">
        <Kamil />
        <p className="ka-shimmer">{w.kroki[krok]}</p>
      </div>
    );
  }

  const wynik = (
    <div className="ka-a">
      <Kamil />
      <details className="ka-trace">
        <summary>
          {ta.sprawdzil(zrodlaTxt(w.sprawdzil.length))}
          {z.zuzycie ? ta.limitu(z.zuzycie) : ''}
          <CaretRight size={13} weight="bold" />
        </summary>
        <ul>
          {w.sprawdzil.map((k) => {
            const z = zrodlo(k, s);
            return (
              <li key={k} className="ka-tool">
                {z.ikona}
                <b>{z.nazwa}</b>
                <span className="ka-tool-detail">{z.szczegol}</span>
              </li>
            );
          })}
        </ul>
      </details>
      <div className="ka-md">
        <p>{w.wstep}</p>
        {w.sekcje.map((sek) => (
          <section key={sek.tytul}>
            <h3>{sek.tytul}</h3>
            <ul>
              {sek.punkty.map((p) => (
                <li key={p}>{p}</li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      {w.plik && <PlikWyniku nazwa={w.plik.nazwa} rodzaj={w.plik.rodzaj} />}
      {w.pytanie && <PytanieKamila key={z.id} klucz={z.id} p={w.pytanie} odp={z.odpowiedz} onOdp={(o) => zmien(z.id, () => ({ odpowiedz: o, pamiec: !!w.pytanie!.opcje[o.opcja]?.pamiec }))} />}
      {w.zgoda && !w.pytanie && (
        <KartaZgody w={w} decyzja={z.zgoda} szkic={z.szkic} onSzkic={(t) => zmien(z.id, () => ({ szkic: t }))} onDone={(ok) => zmien(z.id, () => ({ status: 'gotowe', zgoda: ok ? 'tak' : 'nie' }))} onPrzywroc={() => zmien(z.id, () => ({ status: 'czeka', zgoda: undefined }))} />
      )}
    </div>
  );

  if (!w.pytanie || !z.odpowiedz) return wynik;
  const opcja = w.pytanie.opcje[z.odpowiedz.opcja];
  const ile = opcja?.ile ?? 0;
  return (
    <>
      {wynik}
      <div className="ka-a">
        <Kamil />
        {opcja?.pamiec && <ZapisanyFakt tekst={opcja.pamiec} jest={!!z.pamiec} onCofnij={() => zmien(z.id, () => ({ pamiec: false }))} />}
        <div className="ka-md">
          <p>
            {z.odpowiedz.opcja === -1
              ? ta.odpowiedzPoPytaniu.wlasna
              : ile === 1
                ? ta.odpowiedzPoPytaniu.jeden
                : ta.odpowiedzPoPytaniu.wiele}
          </p>
        </div>
        {w.zgoda && (
          <KartaZgody
            w={w}
            ktory={ile > 1 ? ta.ktory(ile) : undefined}
            decyzja={z.zgoda}
            szkic={z.szkic}
            onSzkic={(t) => zmien(z.id, () => ({ szkic: t }))}
            onDone={(ok) => zmien(z.id, () => ({ status: 'gotowe', zgoda: ok ? 'tak' : 'nie' }))}
            onPrzywroc={() => zmien(z.id, () => ({ status: 'czeka', zgoda: undefined }))}
          />
        )}
      </div>
    </>
  );
}

/** Nazwa poczty i kanału zgodnie z tym, co połączono w onboardingu. */
function dopasuj(w: Wynik, s: Setup): Wynik {
  if (!w.zgoda) return w;
  const poczta = s.tools.outlook === 'ok' ? 'Outlook' : 'Gmail';
  const gdzie = w.zgoda.gdzie.replace(ta.zrodlo.poczta, poczta).replace('Slack', s.chat === 'teams' ? 'Teams' : 'Slack');
  return { ...w, zgoda: { ...w.zgoda, gdzie } };
}

/**
 * Przycisk „przytrzymaj, żeby potwierdzić”: zwykłe kliknięcie nic nie wysyła, tylko podpowiada.
 * Chroni przed przypadkowym wysłaniem maila do klienta. Pomysł podejrzany w OpenBocie, kod własny.
 */
function Przytrzymaj({
  children,
  onHold,
  onTap,
  disabled,
  opis,
  ms = 700,
}: {
  children: ReactNode;
  onHold: () => void;
  onTap: () => void;
  disabled?: boolean;
  /** Id podpowiedzi, którą czytnik ekranu przeczyta przy przycisku. */
  opis?: string;
  ms?: number;
}) {
  const [trzyma, setTrzyma] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const zrobione = useRef(false);
  const stop = () => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
    setTrzyma(false);
  };
  const start = () => {
    if (disabled || timer.current) return;
    zrobione.current = false;
    setTrzyma(true);
    timer.current = window.setTimeout(() => {
      timer.current = undefined;
      zrobione.current = true;
      setTrzyma(false);
      onHold();
    }, ms);
  };
  useEffect(() => () => window.clearTimeout(timer.current), []);
  return (
    <button
      type="button"
      className={`ka-pill ka-hold${trzyma ? ' is-holding' : ''}`}
      aria-describedby={opis}
      style={{ '--hold': `${ms}ms` } as CSSProperties}
      disabled={disabled}
      onPointerDown={(e) => e.button === 0 && start()}
      onPointerUp={stop}
      onPointerLeave={stop}
      onPointerCancel={stop}
      onBlur={stop}
      onContextMenu={(e) => e.preventDefault()}
      onKeyDown={(e) => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        e.preventDefault();
        if (!e.repeat) start();
      }}
      onKeyUp={(e) => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        e.preventDefault(); // bez tego spacja dałaby jeszcze klik, czyli drugie onTap
        // Krótkie naciśnięcie z klawiatury działa jak klik: podpowiedź, a za drugim razem wysłanie.
        const krotko = !!timer.current && !zrobione.current;
        stop();
        if (krotko) onTap();
        zrobione.current = false;
      }}
      onClick={() => {
        if (!zrobione.current) onTap();
        zrobione.current = false;
      }}
    >
      <span className="ka-hold-fill" aria-hidden="true" />
      {children}
    </button>
  );
}


/*
 * Szkic do wysłania: do kogo, temat, załącznik, treść do poprawienia i dwie decyzje.
 * Wzory: Email Draft i Approval Card z 21st.dev (podgląd w ramce, status po decyzji).
 */
function KartaZgody({
  w,
  ktory,
  decyzja,
  szkic,
  onSzkic,
  onDone,
  onPrzywroc,
}: {
  w: Wynik;
  ktory?: string;
  decyzja?: 'tak' | 'nie';
  /** Treść trzyma zlecenie, więc poprawki zostają po przejściu do innego wątku. */
  szkic?: string;
  onSzkic: (t: string) => void;
  onDone: (ok: boolean) => void;
  onPrzywroc: () => void;
}) {
  const z = w.zgoda!;
  const [stan, setStan] = useState<'czeka' | 'trwa' | 'tak' | 'nie'>(decyzja ?? 'czeka');
  const [edytuj, setEdytuj] = useState(false);
  const tekst = szkic ?? z.tresc.join('\n\n');
  const setTekst = onSzkic;
  const hintId = useId();
  const [podpowiedz, setPodpowiedz] = useState(false);
  const later = useLater();
  const tid = useId();
  const kanal = z.gdzie.startsWith('Slack') ? 'slack' : z.gdzie.startsWith('Teams') ? 'teams' : null;
  const otwarte = stan === 'czeka' || stan === 'trwa';
  const wysyla = z.przycisk === ta.zgoda.wyslij;
  // Decyzja trafia do zlecenia od razu, więc przejście do innego wątku jej nie zgubi. Kręciołek jest tylko na oko.
  const wyslij = () => {
    setPodpowiedz(false);
    setEdytuj(false);
    setStan('trwa');
    onDone(true);
    later(() => setStan('tak'), 1100);
  };

  return (
    <section className={`ka-ask is-${stan}`} aria-labelledby={tid}>
      <div className="ka-ask-head">
        <span className="ka-ask-icon">{kanal ? <BrandColor id={kanal} size={18} /> : <EnvelopeSimple size={18} />}</span>
        <span className="ka-ask-title">
          <b id={tid}>{z.tytul}</b>
          <small>
            {z.gdzie}
            {ktory ? ta.zgoda.szkic(ktory) : ''}
          </small>
        </span>
        {stan === 'tak' && (
          <span className="ka-state is-ok">
            <Check size={14} weight="bold" />
            {ta.zgoda.zrobione(z.przycisk)}
          </span>
        )}
        {stan === 'nie' && <span className="ka-state">{ta.zgoda.odrzucone}</span>}
      </div>

      <dl className="ka-fields">
        {z.pola.map((p) => (
          <div key={p.nazwa}>
            <dt>{p.nazwa}</dt>
            <dd>{p.wartosc}</dd>
          </div>
        ))}
        {z.zalacznik && (
          <div>
            <dt>{ta.zgoda.zalacznik}</dt>
            <dd>
              <span className="ka-attach">
                <IkonaPliku nazwa={z.zalacznik} size={16} />
                {z.zalacznik}
              </span>
            </dd>
          </div>
        )}
      </dl>

      {edytuj ? (
        <textarea
          className="ka-ask-edit"
          value={tekst}
          onChange={(e) => setTekst(e.target.value)}
          rows={Math.max(4, tekst.split('\n').length + 1)}
          aria-label={ta.zgoda.tresc}
          autoFocus
        />
      ) : (
        <div className="ka-ask-body">
          {tekst
            .split(/\n{2,}/)
            .filter(Boolean)
            .map((t, i) => (
              <p key={i}>{t}</p>
            ))}
        </div>
      )}

      <div className="ka-ask-foot">
        {stan === 'tak' ? (
          <span className="ka-ask-done">{z.potem}</span>
        ) : stan === 'nie' ? (
          <>
            <span className="ka-ask-done">{ta.zgoda.nicNie(wysyla)}</span>
            <button
              type="button"
              className="ka-tool-btn"
              onClick={() => {
                setStan('czeka');
                onPrzywroc();
              }}
            >
              {ta.watek.przywroc}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="ka-tool-btn" onClick={() => setEdytuj(!edytuj)} disabled={stan === 'trwa'} aria-pressed={edytuj}>
              {edytuj ? <Check size={15} /> : <PencilSimple size={15} />}
              {edytuj ? ta.zgoda.zapisz : ta.zgoda.edytuj}
            </button>
            <span className="ka-ask-q" />
            <button
              type="button"
              className="ka-pill is-ghost"
              disabled={stan === 'trwa'}
              onClick={() => {
                setStan('nie');
                setEdytuj(false);
                onDone(false);
              }}
            >
              {ta.zgoda.odrzuc}
            </button>
            <Przytrzymaj
              disabled={stan === 'trwa' || !tekst.trim()}
              opis={hintId}
              onTap={() => {
                // Drugie kliknięcie po podpowiedzi też wysyła: dla sterowania głosem i czytników ekranu.
                if (podpowiedz) wyslij();
                else setPodpowiedz(true);
              }}
              onHold={wyslij}
            >
              {stan === 'trwa' && <CircleNotch size={14} className="ka-spin" />}
              {z.przycisk}
            </Przytrzymaj>
          </>
        )}
      </div>
      {otwarte && podpowiedz && (
        <p className="ka-ask-hint" id={hintId} role="status">
          {ta.zgoda.przytrzymaj(z.przycisk, wysyla)}
        </p>
      )}
    </section>
  );
}

/** Kiedy ruszyło pierwsze zlecenie (id → czas); wspólne dla wątku i licznika w tle. */
const STARTY_PIERWSZYCH = new Map<string, number>();

/** Pytanie Kamila: odpowiedzi z literami (klawisz wybiera), własna odpowiedź w ostatnim wierszu. */
const LITERY = 'ABCDEFGH';

/** Zaznaczona, jeszcze niewysłana odpowiedź zostaje przy zleceniu, gdy przejdziesz do innego i wrócisz. */
const WYBORY_PYTAN = new Map<string, { wybor: number | null; inne: string }>();

function PytanieKamila({ klucz, p, odp, onOdp }: { klucz: string; p: Pytanie; odp?: Odpowiedz; onOdp: (o: Odpowiedz) => void }) {
  const [wybor, setWyborStan] = useState<number | null>(() => WYBORY_PYTAN.get(klucz)?.wybor ?? null);
  const [inne, setInneStan] = useState(() => WYBORY_PYTAN.get(klucz)?.inne ?? '');
  const zapamietaj = (zmiana: Partial<{ wybor: number | null; inne: string }>) =>
    WYBORY_PYTAN.set(klucz, { wybor: null, inne: '', ...WYBORY_PYTAN.get(klucz), ...zmiana });
  const setWybor = (v: number | null) => {
    setWyborStan(v);
    zapamietaj({ wybor: v });
  };
  const setInne = (v: string) => {
    setInneStan(v);
    zapamietaj({ inne: v });
  };
  const inneRef = useRef<HTMLInputElement>(null);
  const grupa = useId();
  const n = p.opcje.length;
  const gotowe = wybor !== null && (wybor < n || !!inne.trim());
  const odpowiedz = () => {
    if (!gotowe || wybor === null) return;
    onOdp(wybor < n ? { opcja: wybor, tekst: p.opcje[wybor].nazwa } : { opcja: -1, tekst: inne.trim() });
  };
  const naKlawisz = (e: KeyboardEvent<HTMLElement>) => {
    if (e.target === inneRef.current || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === 'Enter' && gotowe) {
      e.preventDefault();
      odpowiedz();
      return;
    }
    const i = e.key.length === 1 ? LITERY.indexOf(e.key.toUpperCase()) : -1;
    if (i < 0 || i > n) return;
    e.preventDefault();
    setWybor(i);
    if (i === n) inneRef.current?.focus();
    else (e.currentTarget.querySelectorAll('input[type=radio]')[i] as HTMLInputElement | undefined)?.focus();
  };

  if (odp) {
    return (
      <section className="ka-ask ka-q is-done" aria-label={p.tytul}>
        <div className="ka-ask-head">
          <span className="ka-ask-title">
            <b>{p.tytul}</b>
          </span>
          <span className="ka-state is-ok">
            <Check size={14} weight="bold" />
            {ta.pytanie.odpowiedziano}
          </span>
        </div>
        <dl className="ka-answers">
          <div>
            <dt>{ta.pytanie.twoja}</dt>
            <dd>{odp.tekst}</dd>
          </div>
        </dl>
      </section>
    );
  }

  return (
    <section className="ka-ask ka-q" aria-labelledby={`${grupa}-t`} onKeyDown={naKlawisz}>
      <div className="ka-ask-head">
        <span className="ka-ask-title">
          <b id={`${grupa}-t`}>{p.tytul}</b>
          {p.opis && <small className="is-wrap">{p.opis}</small>}
        </span>
      </div>
      <fieldset className="ka-choices" aria-labelledby={`${grupa}-t`}>
        {p.opcje.map((o, i) => (
          <label key={o.nazwa} className={`ka-choice${wybor === i ? ' is-on' : ''}`}>
            <input type="radio" name={grupa} checked={wybor === i} onChange={() => setWybor(i)} />
            <kbd className="ka-key" aria-hidden="true">
              {LITERY[i]}
            </kbd>
            <span className="ka-choice-txt">{o.nazwa}</span>
            {o.meta && <span className="ka-choice-meta">{o.meta}</span>}
          </label>
        ))}
        <label className={`ka-choice is-other${wybor === n ? ' is-on' : ''}`}>
          <input
            type="radio"
            name={grupa}
            checked={wybor === n}
            onChange={() => {
              setWybor(n);
              inneRef.current?.focus();
            }}
            aria-label={ta.pytanie.inne}
          />
          <kbd className="ka-key" aria-hidden="true">
            {LITERY[n]}
          </kbd>
          <input
            ref={inneRef}
            type="text"
            className="ka-choice-input"
            value={inne}
            placeholder={ta.pytanie.innePole}
            aria-label={ta.pytanie.twoja}
            onFocus={() => setWybor(n)}
            onChange={(e) => {
              setInne(e.target.value);
              setWybor(n);
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                odpowiedz();
              }
            }}
          />
        </label>
      </fieldset>
      <div className="ka-ask-foot">
        <span className="ka-ask-q ka-only-keys">{ta.pytanie.litera}</span>
        <button type="button" className="ka-pill is-sm" disabled={!gotowe} onClick={odpowiedz}>
          {ta.pytanie.odpowiedz}
        </button>
      </div>
    </section>
  );
}

/** Zerwane połączenie: co nie działa, co Kamil przez to wstrzymał i jedna akcja naprawy. Wzór: Tool Error z 21st.dev. */
function KartaBledu({ stan, onNapraw }: { stan: StanBledu; onNapraw: (pomin: boolean) => void }) {
  const b = KOSZTY.blad;
  const tid = useId();
  return (
    <section className={`ka-ask ka-err is-${stan}`} aria-labelledby={tid}>
      <div className="ka-ask-head">
        <span className="ka-ask-icon">
          <BrandColor id={b.narzedzie} size={18} />
        </span>
        <span className="ka-ask-title">
          <b id={tid}>{b.tytul}</b>
          <small>
            {ta.blad.rutyna(KOSZTY.tytul, stan)}
          </small>
        </span>
        {stan === 'ok' && (
          <span className="ka-state is-ok">
            <Check size={14} weight="bold" />
            {ta.blad.polaczono}
          </span>
        )}
        {stan === 'pominiete' && <span className="ka-state">{ta.blad.pominiete}</span>}
      </div>
      {/* Po naprawie albo pominięciu karta zwija się do nagłówka: problem jest już załatwiony. */}
      {(stan === 'czeka' || stan === 'trwa') && (
        <>
          <p className="ka-err-text">{b.tekst}</p>
          <details className="ka-err-more">
            <summary>
              {ta.blad.szczegoly}
              <CaretRight size={12} weight="bold" />
            </summary>
            <code>{b.szczegol}</code>
          </details>
        </>
      )}
      {(stan === 'czeka' || stan === 'trwa') && (
        <div className="ka-ask-foot">
          <span className="ka-ask-q" />
          <button type="button" className="ka-pill is-ghost" disabled={stan === 'trwa'} onClick={() => onNapraw(true)}>
            {ta.blad.pomin}
          </button>
          <button type="button" className="ka-pill" disabled={stan === 'trwa'} onClick={() => onNapraw(false)}>
            {stan === 'trwa' && <CircleNotch size={14} className="ka-spin" />}
            {ta.watek.polaczPonownie}
          </button>
        </div>
      )}
    </section>
  );
}

/* ---------- strony ---------- */

function Strona({ tytul, opis, children }: { tytul: string; opis?: string; children: ReactNode }) {
  return (
    <div className="ka-scroll">
      <section className="ka-page">
        <h1>{tytul}</h1>
        {opis && <p className="ka-page-lead">{opis}</p>}
        {children}
      </section>
    </div>
  );
}

/** Fakty zapamiętane w tej sesji po odpowiedziach na pytania Kamila. */
function zapamietane(zlecenia: Zlecenie[]): string[] {
  return zlecenia.flatMap((z) => {
    const t = z.pierwsze && z.odpowiedz && z.pamiec ? WYNIKI[z.pierwsze].pytanie?.opcje[z.odpowiedz.opcja]?.pamiec : undefined;
    return t ? [t] : [];
  });
}

/* ---------- dostęp do zlecenia: kto widzi, kto jest w środku, przekazanie ---------- */

const DOSTEP_IKONA: Record<Dostep, ReactNode> = {
  ja: <Lock size={18} />,
  wybrane: <UserPlus size={18} />,
  zespol: <UsersThree size={18} />,
};

/**
 * Okno „Udostępnij zlecenie”. Układ jak w oknie udostępniania
 * z Dokumentów Google. Zmienia tylko właściciel. Domyślnie „Tylko ja”.
 */
function OknoDostepu({
  s,
  z,
  onZmien,
  onClose,
}: {
  s: Setup;
  z: Zlecenie;
  onZmien: (f: (z: Zlecenie) => Partial<Zlecenie>) => void;
  onClose: () => void;
}) {
  const [dodaje, setDodaje] = useState(false);
  const [przekazuje, setPrzekazuje] = useState(false);
  const okno = useOkno(onClose);
  const moje = z.wlasciciel === 'ty';
  // Ty z imieniem: „Jan (Ty)”; bez imienia samo „Ty”, nigdy „Ty (Ty)”.
  const twojeImie = useTwojeImie(s);
  const nazwaOsoby = (o: string) => (o !== 'ty' ? pelne(o, s) : twojeImie ? `${twojeImie}${ta.okno.ty}` : ta.ty);
  const pozaZleceniem = ZESPOL.filter((o) => !z.osoby.includes(o.id));

  const ustaw = (d: Dostep) => {
    setDodaje(false);
    // „Tylko ja” zamyka też przekazanie: osoba, która miała przyjąć, traci dostęp.
    onZmien((x) => ({ dostep: d, osoby: d === 'ja' ? [x.wlasciciel] : x.osoby, oferta: d === 'ja' ? undefined : x.oferta }));
  };

  return (
    <div className="ka-modal" {...tloZamyka(onClose)}>
      <div ref={okno} tabIndex={-1} className="ka-dlg" role="dialog" aria-modal="true" aria-labelledby="ka-dlg-t">
        <header className="ka-dlg-head">
          <div>
            <h2 id="ka-dlg-t">{ta.okno.tytul}</h2>
            <p>{z.tytul}</p>
          </div>
          <button type="button" className="ka-ib" onClick={onClose} aria-label={ta.okno.zamknij}>
            <X size={18} />
          </button>
        </header>

        {!moje && (
          <p className="ka-dlg-note">
            <Lock size={16} aria-hidden="true" />
            {ta.okno.wlasciciel(pelne(z.wlasciciel, s))}
          </p>
        )}

        <div className="ka-opts" role="radiogroup" aria-label={ta.okno.ktoWidzi}>
          {(Object.keys(DOSTEP) as Dostep[]).map((d) => (
            <button
              key={d}
              type="button"
              role="radio"
              aria-checked={z.dostep === d}
              tabIndex={z.dostep === d ? 0 : -1}
              className="ka-opt"
              disabled={!moje}
              onClick={() => ustaw(d)}
            >
              <span className="ka-opt-icon">{DOSTEP_IKONA[d]}</span>
              <span className="ka-opt-text">
                <b>{DOSTEP[d].nazwa}</b>
                {DOSTEP[d].opis && <small>{DOSTEP[d].opis}</small>}
              </span>
              <i className="ka-radio" aria-hidden="true" />
            </button>
          ))}
        </div>

        <section className="ka-dlg-sec" aria-labelledby="ka-dlg-os">
          <div className="ka-dlg-row">
            <h3 id="ka-dlg-os">{ta.okno.wZleceniu}</h3>
            <span className="ka-count">{z.osoby.length}</span>
            <span className="ka-cgap" />
            {moje && z.dostep === 'wybrane' && pozaZleceniem.length > 0 && (
              <button type="button" className="ka-link" aria-expanded={dodaje} onClick={() => setDodaje(!dodaje)}>
                <Plus size={14} weight="bold" /> {ta.okno.dodajOsobe}
              </button>
            )}
          </div>
          <ul className="ka-people">
            {z.osoby.map((o) => (
              <li key={o} className="ka-person">
                <Awatar id={o} s={s} size={32} />
                <span className="ka-person-name">
                  <b>{nazwaOsoby(o)}</b>
                  <small>{o === 'ty' ? AI_NAME[s.ai ?? 'claude'] : ZESPOL.find((x) => x.id === o)?.ai}</small>
                </span>
                {o === z.wlasciciel ? (
                  <span className="ka-tag">{ta.okno.wlascicielTag}</span>
                ) : z.oferta === o ? (
                  <span className="ka-tag">{ta.okno.czekaNaPrzekazanie}</span>
                ) : (
                  moje &&
                  z.dostep === 'wybrane' && (
                    <button
                      type="button"
                      className="ka-ib is-sm"
                      onClick={() => onZmien((x) => ({ osoby: x.osoby.filter((y) => y !== o) }))}
                      aria-label={ta.okno.usunOsobe(pelne(o, s))}
                    >
                      <X size={15} />
                    </button>
                  )
                )}
              </li>
            ))}
            {dodaje &&
              pozaZleceniem.map((o) => (
                <li key={o.id} className="ka-person is-add">
                  <Awatar id={o.id} s={s} size={32} />
                  <span className="ka-person-name">
                    <b>{o.imie}</b>
                    <small>{o.ai}</small>
                  </span>
                  <button
                    type="button"
                    className="ka-pill is-ghost is-sm"
                    onClick={() => {
                      onZmien((x) => ({ osoby: [...x.osoby, o.id] }));
                      if (pozaZleceniem.length === 1) setDodaje(false);
                    }}
                  >
                    {ta.okno.dodaj}
                  </button>
                </li>
              ))}
          </ul>
        </section>

        {moje && (
          <section className="ka-dlg-sec">
            {z.oferta ? (
              <div className="ka-handover">
                <ArrowsLeftRight size={16} aria-hidden="true" />
                <span>{ta.okno.czekaAz(osoba(z.oferta, s))}</span>
                <button type="button" className="ka-link" onClick={() => onZmien(() => ({ oferta: undefined }))}>
                  {ta.cofnij}
                </button>
              </div>
            ) : (
              <>
                <h3 className="ka-h-btn">
                  <button type="button" className="ka-dlg-row ka-expand" aria-expanded={przekazuje} onClick={() => setPrzekazuje(!przekazuje)}>
                    <ArrowsLeftRight size={16} aria-hidden="true" />
                    <span className="ka-expand-t">{ta.okno.przekaz}</span>
                    <span className="ka-cgap" />
                    <CaretRight size={14} weight="bold" className="ka-caret" />
                  </button>
                </h3>
                {przekazuje && (
                  <p className="ka-dlg-hint">{ta.okno.przekazOpis}</p>
                )}
                {przekazuje && (
                  <ul className="ka-people">
                    {ZESPOL.map((o) => (
                      <li key={o.id} className="ka-person">
                        <Awatar id={o.id} s={s} size={32} />
                        <span className="ka-person-name">
                          <b>{o.imie}</b>
                          <small>{o.ai}</small>
                        </span>
                        <button
                          type="button"
                          className="ka-pill is-ghost is-sm"
                          onClick={() => {
                            // Przy „Tylko ja” propozycja otwiera zlecenie tej jednej osobie (Wybrane osoby), inaczej nie mogłaby go przyjąć.
                            onZmien((x) => ({ oferta: o.id, dostep: x.dostep === 'ja' ? 'wybrane' : x.dostep, osoby: x.osoby.includes(o.id) ? x.osoby : [...x.osoby, o.id] }));
                            setPrzekazuje(false);
                          }}
                        >
                          {ta.okno.zaproponuj}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </section>
        )}

        <footer className="ka-dlg-foot">
          <button type="button" className="ka-pill" onClick={onClose}>
            {ta.okno.gotowe}
          </button>
        </footer>
      </div>
    </div>
  );
}

/* ---------- zlecenia zespołu: przeglądaj i dołącz ---------- */

function ZleceniaZespolu({ s, zlecenia, onDolacz, onOtworz }: { s: Setup; zlecenia: Zlecenie[]; onDolacz: (p: PrzykladZlecenia) => void; onOtworz: (id: string) => void }) {
  const moje = zlecenia.filter((z) => z.wlasciciel === 'ty' && z.dostep === 'zespol');
  const wiersz = (key: string, kanal: Kanal, tytul: string, wlasciciel: string, osoby: string[], status: StanZlecenia, akcja?: ReactNode) => (
    <li key={key} className="ka-team-row">
      <span className="ka-row-icon">
        <KanalIkona k={kanal} size={20} />
      </span>
      <span className="ka-row-text">
        <b>{tytul}</b>
        <small>
          {wlasciciel === 'ty' ? ta.zespolu.twoje : osoba(wlasciciel, s)}
          <span className={`ka-status is-${status}`}>
            <StatusIkona status={status} mnie={wlasciciel === 'ty'} cicho />
            {status === 'czeka' ? (wlasciciel === 'ty' ? ta.status.czeka : ta.czekaNaDecyzje) : STATUS_TXT[status]}
          </span>
        </small>
      </span>
      <span className="ka-stack" role="img" aria-label={osobyTxt(osoby.length)} title={osoby.map((o) => osoba(o, s)).join(', ')}>
        {osoby.slice(0, 3).map((o) => (
          <Awatar key={o} id={o} s={s} size={24} />
        ))}
      </span>
      {akcja}
    </li>
  );
  return (
    <Strona tytul={ta.zespolu.tytul}>
      <ul className="ka-team">
        {(prawdziwyKamil() ? [] : ZESPOLOWE).map((p) => {
          // Po dołączeniu pokazujemy prawdziwy stan zlecenia (tytuł, osoby, status), a nie dane z przykładu.
          const moja = zlecenia.find((z) => z.id === p.id);
          const jestem = !!moja;
          const kanal: Kanal = p.kanal === 'aplikacja' ? 'aplikacja' : s.chat === 'teams' ? 'teams' : 'slack';
          return wiersz(
            p.id,
            kanal,
            moja?.tytul ?? p.tytul,
            p.wlasciciel,
            moja?.osoby ?? p.osoby,
            moja ? stanZlecenia(moja) : p.status,
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onDolacz(p)}>
              {jestem ? ta.zespolu.otworz : ta.zespolu.dolacz}
            </button>,
          );
        })}
        {moje.map((z) =>
          wiersz(
            z.id,
            z.kanal,
            z.tytul,
            'ty',
            z.osoby,
            stanZlecenia(z),
            <button type="button" className="ka-pill is-ghost is-sm" onClick={() => onOtworz(z.id)}>
              {ta.zespolu.otworz}
            </button>,
          ),
        )}
      </ul>
    </Strona>
  );
}

/* ---------- użycie: limit subskrypcji AI i koszt zleceń ---------- */

/** Licznik limitu: liczba, pasek z torem w tym samym kolorze, odnowienie. Wzór: Meter z dataviz. */
function Licznik({
  nazwa,
  proc,
  kamil,
  reset,
  duzy,
  legenda,
}: {
  nazwa: string;
  proc: number;
  kamil?: number;
  reset: string;
  duzy?: boolean;
  legenda?: ReactNode;
}) {
  const wysoko = proc >= 80;
  return (
    <div className={`ka-meter${duzy ? ' is-big' : ''}`}>
      <span className="ka-meter-label">{nazwa}</span>
      <b className="ka-meter-val">{proc}%</b>
      <span
        className={`ka-track${wysoko ? ' is-high' : ''}`}
        role="meter"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={proc}
        aria-label={ta.licznik.etykieta(nazwa, proc, kamil)}
      >
        {kamil !== undefined && <i className="is-kamil" style={{ width: `${kamil}%` }} title={ta.licznik.kamil(kamil)} />}
        <i style={{ width: `${proc - (kamil ?? 0)}%` }} title={kamil !== undefined ? ta.licznik.pozaKamilem(proc - kamil) : `${proc}%`} />
      </span>
      {legenda}
      <span className="ka-meter-foot">
        {wysoko && (
          <span className="ka-warn">
            <Gauge size={14} weight="bold" aria-hidden="true" /> {ta.licznik.blisko}
          </span>
        )}
        {ta.licznik.odnowi(reset)}
      </span>
    </div>
  );
}

function Uzycie({ s, zlecenia, onOpen }: { s: Setup; zlecenia: Zlecenie[]; onOpen: (id: string) => void }) {
  const c = useKamil();
  const konto = c.konta.find((k) => k.id === c.aktywneKonto) ?? c.konta[0];
  const ai = konto ? DOSTAWCA[konto.dostawca].nazwa : AI_NAME[s.ai ?? 'claude'];
  // Prawdziwe konto: tylko liczby odczytane u dostawcy, nigdy przykładowe procenty.
  const prawdziwe = prawdziwyKamil() || !!konto?.kontoId;
  const brakLimitu = !!konto && konto.limit < 0;
  const tydzien = konto ? okno(konto, 'tydzien') : undefined;
  const piec = konto ? okno(konto, '5h') : undefined;
  const inne = konto?.okna?.filter((o) => o.nazwa !== 'tydzien' && o.nazwa !== '5h') ?? [];
  const wiersze = [
    ...zlecenia
      .filter((z) => z.wlasciciel === 'ty' && z.zuzycie)
      .map((z) => ({ key: z.id, tytul: z.tytul, kanal: z.kanal, kiedy: opisSkad(z), zuzycie: z.zuzycie ?? 0, id: z.id as string | undefined })),
    ...(prawdziwe ? [] : TYDZIEN).map((t) => ({
      key: t.tytul,
      tytul: t.tytul,
      kanal: (t.kanal === 'aplikacja' ? 'aplikacja' : s.chat === 'teams' ? 'teams' : 'slack') as Kanal,
      kiedy: t.kiedy[0].toUpperCase() + t.kiedy.slice(1),
      zuzycie: t.zuzycie,
      id: undefined,
    })),
  ].sort((a, b) => b.zuzycie - a.zuzycie);
  const kamil = Math.min(LIMIT.tydzien, wiersze.reduce((n, w) => n + w.zuzycie, 0));
  const max = Math.max(...wiersze.map((w) => w.zuzycie), 1);

  return (
    <Strona tytul={ta.uzycie.tytul} opis={ta.uzycie.opis(ai)}>
      {brakLimitu ? (
        <p className="ka-none">
          {konto!.dostawca === 'lokalny'
            ? T.konta.lokalny.uzycie(konto!.nazwa)
            : konto!.dostawca === 'gemini'
            ? ta.uzycie.gemini(konto!.nazwa)
            : konto!.okna
              ? ta.uzycie.niePodal(ai, konto!.nazwa)
              : ta.uzycie.sprawdzam(ai, konto!.nazwa)}
        </p>
      ) : prawdziwe && !tydzien && !piec && !inne.length ? (
        <ZdanieZEkranem klasa="ka-none" tekst={konto ? ta.uzycie.sprawdzam(ai, konto.nazwa) : ta.uzycie.polacz} />
      ) : prawdziwe ? (
        <div className="ka-limits">
          {tydzien && <Licznik nazwa={ta.uzycie.tydzien} proc={tydzien.procent} reset={kiedyOdnowi(tydzien.reset)} duzy />}
          {piec && <Licznik nazwa={ta.uzycie.piecGodzin} proc={piec.procent} reset={kiedyOdnowi(piec.reset)} duzy={!tydzien} />}
          {inne.map((o) => (
            <Licznik key={o.nazwa} nazwa={ta.uzycie.oknoNazwa(o.nazwa)} proc={o.procent} reset={kiedyOdnowi(o.reset)} />
          ))}
        </div>
      ) : (
      <div className="ka-limits">
            <Licznik
              nazwa={ta.uzycie.tydzien}
              proc={LIMIT.tydzien}
              kamil={kamil}
              reset={LIMIT.tydzienReset}
              duzy
              legenda={
                <ul className="ka-legend" aria-label={ta.uzycie.legenda}>
                  <li>
                    <i className="is-kamil" aria-hidden="true" />
                    {ta.uzycie.kamil(kamil)}
                  </li>
                  <li>
                    <i aria-hidden="true" />
                    {ta.uzycie.twojeRozmowy(ai, LIMIT.tydzien - kamil)}
                  </li>
                </ul>
              }
            />
            <Licznik nazwa={ta.uzycie.piecGodzin} proc={LIMIT.okno} reset={LIMIT.oknoReset} />
      </div>
      )}

      {wiersze.length > 0 && (
      <section className="ka-group">
        <h2>
          {ta.uzycie.wTymTygodniu} <span>{ta.uzycie.procentTygodnia}</span>
        </h2>
        <ul className="ka-bars">
          {wiersze.map((w) => (
            <li key={w.key} className="ka-bar-row">
              <span className="ka-row-icon">
                <KanalIkona k={w.kanal} size={18} />
              </span>
              {w.id ? (
                <button type="button" className="ka-bar-name ka-row-link" onClick={() => onOpen(w.id!)}>
                  <b>{w.tytul}</b>
                  <small>{w.kiedy}</small>
                </button>
              ) : (
                <span className="ka-bar-name">
                  <b>{w.tytul}</b>
                  <small>{w.kiedy}</small>
                </span>
              )}
              <span className="ka-hbar" title={ta.uzycie.procentTygodniaN(w.zuzycie)}>
                <i style={{ width: `${(w.zuzycie / max) * 100}%` }} />
              </span>
              <span className="ka-num">{w.zuzycie}%</span>
            </li>
          ))}
        </ul>
      </section>
      )}

      <p className="ka-page-note">
        <UsersThree size={16} aria-hidden="true" />
        {ta.uzycie.kazdy}
      </p>
      {!prawdziwe && <p className="ka-none">{ta.uzycie.przykladowe}</p>}
    </Strona>
  );
}
