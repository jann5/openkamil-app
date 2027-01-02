/*
 * Klient API serwera Kamila: łączenie konta AI (subskrypcji) przez oficjalne CLI dostawcy.
 * Serwer: `openkamil serwer` (src/openkamil/ai/api.py). W trybie dev Vite przekazuje /ai na serwer (vite.config.ts).
 * Kod z przeglądarki idzie tylko tutaj, w ciele jednego żądania. Nie zapisujemy go nigdzie po stronie aplikacji.
 */
import type { ProsbaNaKomputerze, UrzadzenieNaKomputerze } from './kontoUrzadzenia';
import type { Czynnosc } from '../app/czynnosci';
import type { Klatka, Ruch } from '../app/przejecieZdalnie';
import type { NieDodano } from '../app/dodajSlacka';
import type { PodpowiedzSerweraApi } from './podpowiedzSerwera';
import type { RozmowaDoZapisu, SpisRozmow, TrescRozmow, WynikZapisuRozmow } from '../app/synchronizacjaRozmow';
import type { PowrotLogowania } from './czytajPowrot';
import type { ParowanieLaptopa, StanDrugiegoKomputera, TrescZadania } from './drugiKomputer';
import { komunikatBledu } from './bledyApi';
import { T, naglowekJezyka, zrobToTam } from '../i18n';
import { mostAplikacji, PORT_APLIKACJI } from './gdzie';

export type ApiAi = 'claude' | 'chatgpt' | 'gemini' | 'lokalny' | 'copilot' | 'cursor' | 'grok';
/** Dostawcy, u których człowiek się loguje. `lokalny` (Ollama, LM Studio) nie ma konta ani logowania. */
export type DostawcaZLogowaniem = Exclude<ApiAi, 'lokalny'>;

export type KontoAi = {
  dostawca: ApiAi;
  nazwa: string;
  /** Identyfikator konta osoby u dostawcy (konto domyślne ma identyfikator osoby). */
  konto: string;
  etykieta: string | null;
  dostepny: boolean;
  powod: string | null;
  zalogowany: boolean;
  /** Konto jest, ale logowanie wygasło albo dostawca je odrzucił: potrzebne ponowne „Zezwól”. */
  wygaslo?: boolean;
  tozsamosc: string | null;
  metoda: string | null;
  wygasa: string | null;
  logowanie_w_toku: boolean;
  wymaga_kodu: boolean;
  kod_awaryjny: boolean;
  /** Logowanie przez aplikację OpenKamil: aplikacja odebrała już bilet i otworzyła stronę logowania. */
  aplikacja_odebrala?: boolean;
  /** Konto korzysta z logowania człowieka na tym komputerze (np. własny Claude Code), a nie z osobnego logowania Kamila. */
  z_komputera?: boolean;
  /** Aplikacja na komputer: oficjalny program dostawcy jeszcze niepobrany, pobiera się albo pobieranie się nie udało. */
  instalacja?: 'potrzebna' | 'trwa' | 'blad' | null;
  /** Gdy program się pobiera: ile bajtów już jest i ile ma być (null: dostawca nie podał rozmiaru). */
  pobrano?: number | null;
  rozmiar?: number | null;
  /** Ostatnio znane zużycie limitów subskrypcji (Claude, ChatGPT). Gemini limitu nie podaje. */
  limit?: LimitKonta | null;
  /** Konto jest, ale teraz nie może pracować: co się stało i co zrobić (np. program Ollama jest wyłączony). */
  wskazowka?: string | null;
  /** Na planie osobistym ta firma domyślnie uczy się na rozmowach; brak albo null: nic nie pokazujemy. */
  nauka?: { firma: string; wylacznik: string | null } | null;
};

/** Program z modelem na innym komputerze w sieci właściciela (własny serwer). */
export type AdresModelu = { serwer: string; nazwa: string; adres: string };
/** Program z modelem na tym komputerze (Ollama, LM Studio): Kamil pracuje na nim bez konta i bez limitu. */
export type ProgramLokalny = { serwer: string; nazwa: string; modele: number; polaczony: boolean; powod: string | null };

/** Okno limitu subskrypcji: „5h” (okno 5 godzin), „tydzien” albo inne okno dostawcy. Reset w sekundach unix. */
export type OknoLimitu = { nazwa: string; procent: number; reset: number | null };
export type LimitKonta = { okna: OknoLimitu[]; plan: string | null; odczytano: number };
export type LimitAi = { dostawca: ApiAi; konto: string; limit: LimitKonta | null };

/** Logowanie, które człowiek już ma na tym komputerze i które Kamil może wykorzystać jednym kliknięciem. */
export type KontoZKomputera = { dostawca: DostawcaZLogowaniem; nazwa: string; tozsamosc: string | null; metoda: string | null };

export type StartLogowania = {
  dostawca: DostawcaZLogowaniem;
  konto: string;
  adres: string;
  kod_urzadzenia: string | null;
  wymaga_kodu: boolean;
  kod_awaryjny: boolean;
  limit_s: number;
  /** Gdzie jest przeglądarka człowieka, wg serwera: lokalna (ten sam komputer co Kamil) albo zdalna. */
  przegladarka: 'lokalna' | 'zdalna';
  /** Co człowiek wkleja do Kamila: kod ze strony logowania, adres strony, na którą wrócił, albo nic. */
  wklej: 'kod' | 'adres' | null;
  /** ChatGPT z przeglądarką zdalną: „adres” (nic nie trzeba włączać) albo „kod” (kod jednorazowy; wymaga ustawienia w ChatGPT). */
  metoda: MetodaLogowania | null;
  /** Logowanie przez aplikację OpenKamil: jednorazowy bilet dla odnośnika openkamil://polacz (ważny krótko). */
  bilet?: string | null;
};

/** „aplikacja”: aplikacja OpenKamil na komputerze człowieka odbiera powrót przeglądarki i przekazuje go serwerowi. */
export type MetodaLogowania = 'adres' | 'kod' | 'aplikacja';
export type OpcjeStartu = { przegladarka?: 'lokalna' | 'zdalna'; metoda?: MetodaLogowania };

/** Czy przeglądarka człowieka jest na tym samym komputerze co serwer Kamila: otwarto aplikację przez localhost. Przez tunel
 *  albo adres serwera zespołu to nieprawda, nawet jeśli serwer widzi żądanie jako lokalne. */
export { PORT_APLIKACJI, wAplikacji, wOknie } from './gdzie';
export const ADRES_KAMILA_LOKALNIE = `http://127.0.0.1:${PORT_APLIKACJI}`;

const naLocalhost = () => ['localhost', '127.0.0.1', '::1', '[::1]'].includes(location.hostname);

/** Gdzie działa Kamil, z którym rozmawia strona. „komputer”: u użytkownika (strona z internetu łączy się z 127.0.0.1),
 *  „serwer”: na naszym serwerze w UE (to samo źródło co strona, /ai przez bramkę). Ustawia ekran konfiguracji. */
let gdzieKamil: 'komputer' | 'serwer' = 'serwer';
export function ustawGdzieKamil(g: 'komputer' | 'serwer') {
  gdzieKamil = g;
}
/** Strona otwarta z internetu, a Kamil ma działać na komputerze użytkownika. */
export const kamilNaKomputerze = () => gdzieKamil === 'komputer' && !naLocalhost();
const bazaApi = () => (kamilNaKomputerze() ? `${ADRES_KAMILA_LOKALNIE}/ai` : '/ai');

/** Aplikacja OpenKamil (Electron) wystawia oknu jedną funkcję: pokaż okno na wierzchu, np. po zalogowaniu w przeglądarce. */
export const naWierzch = () => mostAplikacji<{ naWierzch?: () => void }>()?.naWierzch?.();

export const przegladarkaLokalna = () => naLocalhost() || gdzieKamil === 'komputer';

/** zaloguj: hasło albo dostęp do poprawienia; poczekaj: usługa chwilowo milczy; serwery: człowiek musi podać adresy poczty.
 * Aplikacje (aplikacje/rdzen.py: krok_naprawy) mają też klucz, dane, konto, adres, inaczej i jest (już na liście). */
/** Kody błędów konta OpenKamil (web/konto-worker). „siec” jest już niżej. */
const KROKI_KONTA = ['email', 'zly', 'wygasl', 'proby', 'proba', 'poczta', 'wylaczone', 'wylogowano', 'nie_ma', 'za_duzo_prob', 'awaria'] as const;
const KROKI = ['zaloguj', 'wlacz', 'poczekaj', 'serwery', 'klucz', 'dane', 'konto', 'adres', 'inaczej', 'jest', 'wyglad', 'gdzie_indziej', 'siec', 'publiczny', 'kod_oauth', 'tresc', 'aktualizacja', 'okno', 'na_komputerze', ...KROKI_KONTA] as const;
export type KrokPolaczenia = (typeof KROKI)[number];
const krokZ = (krok: string | null) => KROKI.find((k) => k === krok);

export class BladApi extends Error {
  constructor(
    message: string,
    /** Kod HTTP odpowiedzi serwera (brak, gdy serwer w ogóle nie odpowiedział). */
    public readonly kod?: number,
    /** Co naprawi połączenie (nagłówek X-Krok): okno mówi o tym swoimi słowami, w swoim języku. */
    public readonly krok?: KrokPolaczenia,
  ) {
    super(message);
    this.name = 'BladApi';
  }
}

/** Krok z błędu, dla którego ten ekran ma swoje zdanie (`slowa`); inaczej nic i zostaje zwykły tekst błędu. */
export function krokBledu<K extends string>(e: unknown, slowa: Record<K, string>): K | undefined {
  const krok = e instanceof BladApi ? e.krok : undefined;
  return krok && krok in slowa ? (krok as string as K) : undefined;
}

/** Strona szuka Kamila na komputerze użytkownika, a tam nikt nie odpowiada (Kamil nie jest uruchomiony). */
export const brakKamila = (e: unknown) => e instanceof BladApi && e.kod === 0;

/** Bramka podglądu wpuszcza tylko zespół: przeglądarka bez przepustki dostaje 403 na każde żądanie /ai. */
export const brakDostepu = (e: unknown) => e instanceof BladApi && e.kod === 403;

/** Odpowiedź serwera Kamila, niezależnie od drogi: z tego komputera albo zaszyfrowana z telefonu. */
export type OdpowiedzSerwera = { status: number; tekst: string; krok: string | null };
type Droga = (metoda: string, sciezka: string, cialo: unknown) => Promise<OdpowiedzSerwera>;

/** Na sparowanym telefonie żądania ekranów jadą przez przekaźnik do komputera (telefon.ts podaje tę drogę). */
let drogaTelefonu: { aktywna: () => boolean; zapytaj: Droga } | null = null;
export function ustawDrogeTelefonu(d: { aktywna: () => boolean; zapytaj: Droga }) {
  drogaTelefonu = d;
}

async function zapytanie<T>(metoda: string, sciezka: string, cialo?: unknown): Promise<T> {
  const przezTelefon = drogaTelefonu?.aktywna() ? drogaTelefonu.zapytaj : null;
  return odbierz<T>(await (przezTelefon ?? prostoDoSerwera)(metoda, sciezka, cialo));
}

/** Prosto do programu na tym komputerze, także gdy okno pokazuje Kamila z innego: tylko sprawy konta i samego okna. */
const tutaj = async <T>(metoda: string, sciezka: string, cialo?: unknown): Promise<T> => odbierz<T>(await prostoDoSerwera(metoda, sciezka, cialo));

function odbierz<T>(r: OdpowiedzSerwera): T {
  if (r.status === 204) return undefined as T;
  let dane: { detail?: unknown } | null = null;
  try {
    dane = JSON.parse(r.tekst);
  } catch {
    /* odpowiedź nie jest JSON-em */
  }
  if (r.status < 200 || r.status > 299) {
    // „detail” po polsku z serwera pokazujemy, techniczne teksty („Not Found”, ślady wyjątków) zastępujemy zdaniem dla kodu.
    // Okno Kamila z innego komputera mówi, gdzie to zrobić, z nazwą tamtego komputera.
    throw new BladApi(r.krok === 'na_komputerze' && zrobToTam ? zrobToTam : komunikatBledu(r.status, dane?.detail), r.status, krokZ(r.krok));
  }
  if (dane === null) throw new BladApi(T.bledy.nieKamil);
  return dane as T;
}

const prostoDoSerwera: Droga = async (metoda, sciezka, cialo) => {
  let r: Response;
  // Plik (Blob) idzie na serwer surową treścią, bez JSON-a; reszta jako JSON.
  const surowe = cialo instanceof Blob;
  try {
    r = await fetch(`${bazaApi()}${sciezka}`, {
      method: metoda,
      headers: {
        'X-OpenKamil': '1',
        ...naglowekJezyka(),
        ...(cialo !== undefined ? { 'Content-Type': surowe ? 'application/octet-stream' : 'application/json' } : {}),
      },
      body: cialo === undefined ? undefined : surowe ? cialo : JSON.stringify(cialo),
    });
  } catch {
    if (kamilNaKomputerze()) throw new BladApi(T.bledy.nieWidze, 0);
    // Polecenie startu serwera ma sens tylko dla osoby, która uruchamia Kamila u siebie (tryb deweloperski).
    throw new BladApi(import.meta.env.DEV ? T.bledy.uruchomSerwer : T.bledy.serwerMilczy);
  }
  const krok = r.headers.get('X-Krok');
  if (r.status === 204) return { status: 204, tekst: '', krok };
  try {
    return { status: r.status, tekst: await r.text(), krok };
  } catch {
    throw new BladApi(T.bledy.urwane, r.status);
  }
};

/** Parametry zapytania: `konto` (bez niego działa konto domyślne), `etykieta` (nazwa do wyświetlania), `usun`. */
const q = (p: Record<string, string | boolean | undefined>) => {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== false && v !== '') u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : '';
};

/** Identyfikator konta z nazwy wpisanej przez człowieka: małe litery, cyfry, „-”, do 40 znaków, z losową końcówką. */
export function noweKonto(nazwa: string, dostawca: ApiAi): string {
  const baza = nazwa
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/ł/g, 'l') // i18n-pomin: polska litera w identyfikatorze konta, nie tekst
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 30);
  return `${baza || dostawca}-${Math.random().toString(36).slice(2, 6)}`;
}

/** polacz_ponownie: konto („dostawca/konto”), które straciło logowanie; przy odpowiedzi jest jeden przycisk „Połącz ponownie”.
 *  polacz_poczte: zlecenie o maile, a żadna skrzynka nie jest podłączona; przy odpowiedzi przycisk „Połącz Gmail / Outlook”. */
/** Co Kamil zapamiętał w tym zleceniu: pod odpowiedzią „Cofnij” i, gdy poszło do zespołu, „Tylko dla mnie”. */
export type ZapamietaneApi = { id: number; tekst: string; zakres: 'osoba' | 'zespol' };
/** Program, który działa w tle na komputerze Kamila albo czeka na wolne miejsce. */
export type ProgramApi = { id: string; opis: string; kanal: string; prosba: string; od: string; czeka: boolean };
/** Przerwane zlecenie z komunikatora (restart aplikacji, limit konta AI): można je dokończyć z aplikacji. */
export type PrzerwaneApi = {
  id: number;
  kanal: string;
  zlecajacy: string;
  tekst: string;
  przerwano: string | null;
  /** Zamknięte po powrocie do kopii danych: coś mogło już wyjść albo na pewno nic. Klik to nowe zlecenie. */
  po_kopii?: 'moglo' | 'nic' | null;
};
export type WynikZlecenia = {
  tekst: string;
  dostawca: ApiAi | null;
  ok: boolean;
  polacz_ponownie?: string | null;
  /** Zabrakło połączonego konta AI: od kiedy prośba czeka (sekundy epoki). Po połączeniu rusza sama. */
  czeka_na_konto?: number | null;
  polacz_poczte?: boolean;
  /** Przeglądarka Kamila działa: zamiast kreatora przyciski „Zaloguj się do Gmaila / Outlooka”. */
  poczta_przegladarka?: boolean;
  szkice?: SzkicApi[];
  pamiec?: ZapamietaneApi[];
  pliki?: PlikNaDysku[];
  prosby?: ProsbaApi[];
  /** Formularze pod odpowiedzią: Kamil prosi o kilka rzeczy naraz (app/Formularz.tsx). */
  formularze?: string[];
  /** Co Kamil robił: kroki, czas i model (zwijane „Jak pracował Kamil” pod odpowiedzią). */
  przebieg?: PrzebiegZlecenia | null;
  /** Zatrzymane przyciskiem „Zatrzymaj” w oknie aplikacji. */
  zatrzymane?: boolean;
  /** Praca stanęła i ruszy sama: to jeszcze nie wynik, ten przyjdzie do rozmowy. */
  wraca?: boolean;
  /** Zadania, które Kamil robi od teraz sam: karta z „Zmień” i „Zatrzymaj”. */
  zadania?: number[];
};
/** Zadanie robione bez pytania o każdą rzecz. `aktualne`: numer obowiązującej zgody (po „Zmień” jest nowa). */
export type ZadanieApi = { id: number; aktualne: number; opis: string; dziala: boolean; zrobione: number };
export type WynikZadania = { ok: boolean; tekst: string; polecenie: string | null };
/** `czynnosci`: co robił, z użytych narzędzi (gdy sam nie napisał kroków). */
export type PrzebiegZlecenia = { kroki: string[]; czynnosci?: Czynnosc[]; sekundy: number; model: string | null; wysilek: string | null };
export type PostepZlecenia = { pracuje: boolean; kroki: string[]; sekundy: number; teraz?: Czynnosc | null; zadania?: number[]; /** Formularze, na które można odpisać już teraz: praca idzie dalej. */ formularze?: string[] };
/** `na_zewnatrz`: Kamil nie wybierze tego sam. `odpowiedz`: po wypełnieniu; null: puste albo zdecydował Kamil. */
export type PoleFormularza = { nazwa: string; rodzaj: string; opcje: string[]; propozycja: string; na_zewnatrz: boolean; /** Tylko „tajne”: do czego jest hasło albo klucz. */ cel?: string; /** Id usługi, gdy pole prosi o klucz, a nie o hasło do strony. */ aplikacja?: string; /** Hasło jest już w Hasłach Kamila. */ zapisane?: boolean; odpowiedz: string | null };
/** `zdaniem`: osoba odpisała zwykłą wiadomością zamiast wypełniać. */
export type FormularzApi = { id: string; tytul: string; stan: 'czeka' | 'gotowe' | 'wygaslo'; pola: PoleFormularza[]; zdaniem: boolean };
export type WynikFormularza = { ok: boolean; tekst: string; bledy: { pole: number; blad: string }[]; formularz: FormularzApi };
/** Prawdziwy plik zlecenia na tym komputerze: zrobiony przez Kamila („kamil”) albo dołączony w aplikacji („ty”). */
export type PlikNaDysku = { klucz: string; nazwa: string; rozmiar: number; zmieniono: number; od: 'kamil' | 'ty'; zlecenie: string | null; /** „Zachowaj”: nie zniknie sam. */ zachowany?: boolean; /** Kiedy zniknie sam (sekundy unix); null: nie zniknie. */ zniknie?: number | null; /** Folder na ekranie „Pliki”. */ folder?: string };
export type RodzajPlikuOdpowiedzi = 'docx' | 'pdf' | 'xlsx';
/** Plik w „Ostatnio usunięte”: `zniknie` to chwila, od której nie da się go przywrócić (sekundy unix). */
export type UsunietyPlik = { id: string; nazwa: string; rozmiar: number; usunieto: number; zniknie: number };
/** Pliki idą po jednym: `bledy` to zdania o tych, z którymi się nie udało. */
export type WynikUsuwania = { usuniete: UsunietyPlik[]; przywrocone: PlikNaDysku[]; bledy: string[] };
/** Kamil prosi o pomoc na stronie (logowanie, kod…): kafelek „Przejmij przeglądarkę”. adres: podgląd na żywo, póki czeka. */
export type ProsbaApi = { id: string; tytul: string; opis: string; stan: string; adres?: string | null; polecenie?: string | null; /** Po „Gotowe” okazało się, że poczta nadal nie jest zalogowana: zdanie dla człowieka. */ blad?: string | null; /** mozliwosc: Kamil prosi o włączenie możliwości (bez przeglądarki). */ rodzaj?: 'przegladarka' | 'mozliwosc'; /** Kolor przeglądarki Kamila, gdy jest ich kilka. */ barwa?: string | null; /** Kamil prosi o samo zalogowanie na stronie. */ logowanie?: boolean; /** Co podłączyć: kafelek ma „Połącz…”, a Kamil po podłączeniu sam wraca do zadania. */ usluga?: string; /** Nazwa własna usługi („Notion”); pusta dla poczty i bazy. */ nazwa?: string; /** Ekran ustawień, na którym się ją podłącza. */ ekran?: string; /** Gdzie wystarczy się zalogować. */ logowania?: { id: string; nazwa: string }[]; /** Kamil już wrócił do zadania (wie to tylko okno). */ wznowiona?: boolean };
/** Szkic czekający na zgodę (to samo co karta w Slacku): co, komu, gdzie, podgląd. Bez zgody nic się nie dzieje. */
export type StanSzkicu = 'czeka' | 'zatwierdzony' | 'wykonany' | 'odrzucony' | 'blad' | 'zastapiony' | 'wygasl';
export type SzkicApi = {
  id: number;
  /** „**tekst**” w podglądzie to pogrubienie. Brak: starszy komputer za telefonem. */
  pogrub?: boolean;
  /** Język całej karty: okna, a gdy karty w nim nie ma, jej własny. Brak: starszy komputer za telefonem. */
  jezyk?: 'pl' | 'en';
  tytul: string;
  co: string;
  komu: string | null;
  gdzie?: string | null;
  podglad: string;
  plik: string | null;
  stan: StanSzkicu;
  stan_opis: string;
  /** Karta zdjęta bez kliknięcia. */
  wycofana?: boolean;
  skad: 'slack' | 'teams' | 'telegram' | 'discord' | 'aplikacja';
  utworzono: string;
  wynik: string | null;
  /** Czego brakuje, żeby ta karta zadziałała (np. skrzynki), i co kliknąć. Tylko na karcie, która czeka. */
  brak?: string | null;
  /** Czekająca karta stoi już w podłączonym komunikatorze. Brak: starszy komputer za telefonem. */
  w_komunikatorze?: boolean;
  /** Przyciski zamiast „Zatwierdź” (np. „Tak, zawsze”, „Tylko teraz”). Ostatni jest najwęższy. */
  wybory?: { klucz: string; nazwa: string }[];
  /** Napis zamiast „Odrzuć” na karcie z wyborem. */
  odmowa?: string;
};
/** Stałe zadania i przypomnienia, które Kamil zaproponował sam. */
export type PropozycjeApi = { czekaja: SzkicApi[]; pominiete: SzkicApi[] };
export type RozstrzygniecieSzkicu = { ok: boolean; stan: StanSzkicu; tekst: string; szkic: SzkicApi | null };
/** zlecenie: nowa odpowiedź Kamila po „Popraw” szkicu z aplikacji; przy szkicu ze Slacka Kamil poprawia w tamtym wątku (null). */
export type WynikPoprawki = { rozstrzygniecie: RozstrzygniecieSzkicu; zlecenie: WynikZlecenia | null };
/** Poziom wysiłku myślowego tak, jak nazywa go CLI dostawcy (np. "high", "ultra"). */
export type PoziomWysilku = { id: string; opis: string | null };
/** Model z katalogu CLI dostawcy, pod prawdziwą nazwą. zalecany: model domyślny, z nim Kamil pracuje, gdy nic nie wybrano.
 *  poziom: wewnętrzny (mocny, zrownowazony…), nie pokazujemy go. zapisany: dawny skrót („opus”, „plan”), widoczny tylko, gdy ktoś go wybrał. */
export type ModelAi = { slug: string | null; nazwa: string; opis: string | null; domyslny_wysilek: string | null; wysilki: PoziomWysilku[]; poziom?: string | null; zalecany?: boolean; zapisany?: boolean };
export const MODEL_PLANU = 'plan';
export type ModeleKonta = { dostawca: ApiAi; konto: string; modele: ModelAi[] };
/** Na którym koncie, jakim modelem i z jakim wysiłkiem Kamil robi zlecenie. */
export type WyborKanalu = {
  wybor: WyborPracy;
  limit: 'pytaj' | 'stop' | 'zapasowe';
  zapasowe: WyborPracy | null;
};
export type WyborPracy = { dostawca: ApiAi; konto: string; model: string | null; wysilek: string | null };
export type UrzadzenieTelefonu = {
  id: string
  nazwa: string
  dodano: string
  ostatnio: string | null
  powiadomienia?: boolean
}
export type StanTelefonu = { polaczony: boolean; urzadzenia: UrzadzenieTelefonu[] };
export type ParowanieTelefonu = { id: string; adres: string; qr_svg: string };
export type StanSlacka = {
  polaczony: boolean;
  nazwa_zespolu: string | null;
  link_rozmowy: string | null;
  link_nowej_aplikacji: string;
  /** Otwarto „Dodaj do Slacka”, Kamil czeka na „Zezwól” w Slacku. */
  czeka?: boolean;
  sposob?: 'przycisk' | 'tokeny' | null;
  /** Czemu ostatnie „Dodaj do Slacka” się nie udało (null: czekamy, udało się albo nikt nie klikał). */
  nie_dodano?: NieDodano | null;
  /** Czemu wiadomości mogą tu nie docierać mimo podłączonego Slacka (null: wszystko w porządku). */
  problem?: 'inny_komputer' | 'przekaznik' | null;
};

/** Teams przez centralę: „Dodaj do Teams” otwiera stronę z instalacją aplikacji i wiadomością „Połącz KOD”. */
/** Telegram na tym komputerze: własny bot firmy z @BotFather (GET /ai/telegram). Tokenu serwer nie oddaje. */
export type StanTelegrama = {
  polaczony: boolean;
  /** Nazwa bota w Telegramie bez @. */
  bot: string | null;
  nazwa: string | null;
  /** Kto kliknął „Start” w linku z aplikacji; bez tego Kamil nikogo nie słucha. */
  wlasciciel: string | null;
  link_rozmowy: string | null;
  link_grupy: string | null;
  grupy: string[];
  /** W @BotFather wyłączono dodawanie bota do grup (/setjoingroups). */
  dolaczanie_do_grup: boolean;
  link_botfather: string;
  blad: string | null;
  /** Co naprawi połączenie (kanaly/naprawa.py): okno mówi o tym swoimi słowami, w swoim języku. */
  krok?: string | null;
};

/** Discord na tym komputerze: prywatny bot firmy z Developer Portal (GET /ai/discord). Tokenu serwer nie oddaje. */
export type StanDiscorda = {
  polaczony: boolean;
  /** Nazwa bota na Discordzie (bez @). */
  bot: string | null;
  nazwa: string | null;
  /** Właściciel aplikacji w Discordzie: na jego koncie AI pracuje Kamil. */
  wlasciciel: string | null;
  /** „Dodaj na serwer”: wybór serwera w Discordzie (prywatnego bota dodaje tylko właściciel). */
  link_dodania: string | null;
  link_portalu: string;
  link_rozmowy: string | null;
  serwery: string[];
  /** Włączony „Message Content Intent”: w wątku da się pisać do Kamila bez oznaczania. */
  tresc_wiadomosci: boolean;
  blad: string | null;
  krok?: string | null;
};

/** Podgląd pliku w oknie (serwer: podglad_okna.py). Powód braku jest kodem, słowa ma okno. */
export type ZnalezioneWPlikuApi = {
  /** Ramki w ułamkach strony: lewo, góra, szerokość, wysokość. */
  trafienia: { strona: number; ramki: [number, number, number, number][] }[];
  wiecej: boolean;
  /** Ile stron nie ma tekstu, bo to zdjęcie albo skan. */
  bez_tekstu: number;
};

/** Tekst strony PDF-a z miejscami: okno kładzie go niewidoczny na obrazie, żeby dało się zaznaczać i kopiować. */
export type TekstStronyApi = {
  /** `obrot`: w którą stronę biegnie tekst (0 w prawo, 90 w dół). `po`: koniec wiersza albo następna kolumna. */
  kawalki: { tekst: string; ramka: [number, number, number, number]; obrot: 0 | 90 | 180 | 270; po: '\n' | '\t' }[];
  /** Strona jest zdjęciem albo skanem. */
  skan: boolean;
};

export type PodgladPlikuApi = {
  rodzaj: 'strony' | 'dokument' | 'tekst' | 'brak';
  stron: number;
  /** Szerokość do wysokości pierwszej strony PDF-a; null przy zdjęciu. */
  proporcje: number | null;
  /** `urwana`: długa karta arkusza, pokazany jest sam początek. */
  karty: { nazwa: string; html: string; urwana: boolean }[];
  tekst: string;
  uciety: boolean;
  powod: 'nieznany' | 'nie_da_sie' | 'za_duzy' | null;
  otwiera: boolean;
};

/** Komunikatory z własnymi ustawieniami odpowiedzi (konto AI, model). */
export type KanalKom = 'slack' | 'teams' | 'telegram' | 'discord';

/** Rozmowa o linku z Teams: `zacznij` (nikt tu nie zaczął dodawania), `kto` (pytanie), `laczy` albo `odmowa`. */
export type LaczenieTeams = {
  etap: 'zacznij' | 'kto' | 'laczy' | 'odmowa';
  nazwa?: string | null;
  /** Pełny login z Teams: samo imię może mieć każdy. Tylko do pokazania. */
  login?: string | null;
  /** Dodawanie zaczęło się od linku, nie od „Dodaj do Teams” w aplikacji. */
  od_linku?: boolean;
  /** Na tym komputerze jest teraz połączona inna osoba; `obecnie`: jej imię, jeśli je znamy. */
  zastapi?: boolean;
  obecnie?: string | null;
  /** Osoba musi jeszcze potwierdzić zmianę komputera w Teams. */
  potwierdz?: boolean;
  powod?: 'link' | 'za_duzo' | 'teams' | 'inna_osoba' | 'siec' | 'gosc' | null;
};

export type StanTeams = {
  polaczony: boolean;
  /** Otwarto „Dodaj do Teams”, Kamil czeka na wiadomość z kodem w Teams (kod ważny ok. pół godziny). */
  czeka: boolean;
  /** Co z łączeniem zaczętym tu ostatnio. `polaczony` mówi też o starym połączeniu, więc o wyniku łączenia mówi tylko to. */
  laczenie: 'trwa' | 'gotowe' | 'odmowa' | 'wygaslo' | null;
  /** Kto połączył (imię z Teams). */
  nazwa: string | null;
  /** zespol: cała organizacja, osoba: tylko ta osoba. */
  tryb: 'zespol' | 'osoba' | null;
  link_rozmowy: string | null;
  przekaznik: boolean;
  /** Czemu wiadomości teraz tu nie docierają (null: wszystko w porządku). */
  problem?: 'przekaznik' | null;
};

/** Osoba, która pisała do Kamila w Slacku: właściciel (Kamil pracuje na jego koncie AI) albo bez swojego konta. */
export type OsobaZespolu = { id: string; kanal: string; zespol: string; nazwa: string | null; rola: 'wlasciciel' | 'bez_konta' };
export type StanZespolu = { osoby: OsobaZespolu[]; wlasciciel_znany: boolean; adres_zaproszenia: string; nazwa_zespolu: string | null; slack: boolean };

/** Osoba z tego Slacka na liście „Zaproś zespół”. */
export type OsobaDoZaproszenia = { id: string; nazwa: string; stan: 'nowa' | 'zaproszona' | 'ma_kamila' };
export type WynikZaproszenia = { wyslane: string[]; wczesniej: string[]; spoza: string[]; nie_wyszlo: string[] };

/* ---------- Udostępnione zespołowi (Kamil–Kamil) ---------- */
export type TrybPuli = 'bez_pytania' | 'za_zgoda' | 'nigdy';
export type RodzajZrodla = 'folder' | 'pliki_kamila' | 'pamiec';
export type ZrodloPuli = {
  id?: string | null;
  rodzaj: RodzajZrodla;
  tryb: TrybPuli;
  sciezka?: string | null;
  /** Rodzaje plików (pdf, word, excel…); brak: wszystkie. */
  typy?: string[] | null;
  nazwa?: string | null;
  /** Ile rzeczy z tego źródła jest teraz w puli. */
  ile?: number | null;
};
export type UstawieniaPuli = { opis: string; zrodla: ZrodloPuli[]; wykluczone: string[] };
export type StanPuli = UstawieniaPuli & { typy: Record<string, string>; dostepne: boolean };
export type RzeczWPuli = { id: string; zrodlo: string; rodzaj: string; nazwa: string; tryb: TrybPuli; rozmiar: number; wykluczona: boolean };
export type WpisDziennikaPuli = { czas: string; kto: string; nazwa: string; elementy: { id: string; nazwa: string; rodzaj: string }[]; po_co: string; jak: 'bez_pytania' | 'po_zgodzie' };
/** Zgoda stała: co Kamil robi bez pytania, dla kogo i skąd ta zgoda (słowa osoby, przycisk, rutyna). */
export type ZgodaStala = {
  id: number;
  kto: string;
  osoba: string;
  rodzaj: string;
  opis: string;
  odbiorcy: string[];
  zrodlo: 'slowa' | 'przycisk' | 'rutyna' | 'pamiec';
  cytat: string | null;
  rutyna: string | null;
  utworzono: string;
  wazna_do: string | null;
  cofnieto: string | null;
};
export type StanZgod = { zgody: ZgodaStala[]; podsumowanie: string | null };
/** Zatwierdzona wcześniej wiadomość, która mimo cofniętej zgody wyjdzie sama o swojej porze. */
export type CzekajacaWysylka = { id: number; co: string; kiedy: string };
export type SwobodaKamila = { mail: boolean; wiadomosci: boolean; wpisy: boolean };
export type WpisBezPytania = { id: number; kto: string; osoba: string; rodzaj: string; tytul: string; odbiorcy: string[]; powod: string; zgoda: number | null; rutyna: string | null; kiedy: string };

/* ---------- Wiedza i dane: sejf Obsidian ---------- */
/** Aplikacja podłączona przez adres serwera (Ustawienia → Aplikacje i poczta). Sekrety nigdy nie wracają do okna. */
export type LogowanieAplikacji = 'oauth' | 'oauth_klient' | 'klucz' | 'brak';
export type PodlaczonaAplikacja = {
  id: string;
  nazwa: string;
  adres: string;
  rodzaj?: 'mcp' | 'api';
  logowanie: LogowanieAplikacji;
  polaczona: boolean;
  /** Człowiek ją wyłączył: logowanie zostaje, a Kamil z niej nie korzysta. */
  wylaczona?: boolean;
  wygaslo: boolean;
  zespol: boolean;
  dodano: string | null;
  polaczono: string | null;
  narzedzi: number;
  test: { ok: boolean; tekst: string; kiedy: string | null; krok?: KrokPolaczenia | null } | null;
  katalog: string | null;
  /** Podłączyła ją inna osoba z zespołu: klucz i logowanie działają dla niej, nie dla właściciela. */
  cudza?: boolean;
  kto?: string | null;
};
export type PozycjaKataloguAplikacji = { id: string; nazwa: string; adres: string; logowanie: LogowanieAplikacji; opis: string; wskazowka: string; podlaczona: boolean };
export type StanAplikacji = { aplikacje: PodlaczonaAplikacja[]; katalog: PozycjaKataloguAplikacji[]; powrot: string };
export type NowaAplikacja = { katalog?: string; adres?: string; nazwa?: string; zespol?: boolean; klucz?: string; naglowek?: string; rodzaj?: 'mcp' | 'api'; opis?: string; sprawdz?: string; klient_id?: string; klient_sekret?: string };

export type IdUslugiWiedzy = 'notion' | 'confluence';
export type StanUslugiWiedzy = { id: IdUslugiWiedzy; nazwa: string; polaczona: boolean; wygaslo: boolean; konto: string | null; zespol: boolean; polaczono: string | null };
export type StanObsidian = { folder: string | null; zespol: boolean; notatek: number | null; obciete: boolean; sejf_obsidian: boolean };

/* ---------- Wiedza i dane: bazy danych firmy ---------- */
export type TypBazy = 'postgres' | 'mysql' | 'sqlite';
export type SslBazy = '' | 'disable' | 'prefer' | 'require' | 'verify-ca' | 'verify-full';
/** Baza zapisana u Kamila. Hasło nigdy nie wraca do okna: tylko `haslo_zapisane`. */
export type BazaDanych = {
  id: string;
  nazwa: string;
  typ: TypBazy;
  opis: string;
  zespol: boolean;
  tylko_odczyt: boolean;
  usuwanie_tabel: boolean;
  host: string;
  port: number | null;
  baza: string;
  uzytkownik: string;
  ssl: SslBazy;
  plik: string;
  haslo_zapisane: boolean;
};
/** Dane połączenia: albo `adres` (postgresql://…, mysql://…), albo pola osobno; dla SQLite sam `plik`. */
export type DanePolaczenia = { typ?: TypBazy; adres?: string; host?: string; port?: number | null; baza?: string; uzytkownik?: string; haslo?: string; ssl?: SslBazy; plik?: string };
export type NowaBazaDanych = DanePolaczenia & { nazwa: string; opis?: string; zespol?: boolean; tylko_odczyt?: boolean; usuwanie_tabel?: boolean };
export type ZmianaBazyDanych = Partial<NowaBazaDanych> & { zmien_dane?: boolean };
export type SprawdzenieBazy = { ok: boolean; wersja: string | null; tabel: number | null; administrator: boolean; moze_zmieniac: boolean; rada: string | null; blad: string | null };

/** Strona w internecie, nowe maile (nadawca, temat) albo plik czy folder na komputerze Kamila. */
export type ObserwujApi = { rodzaj: 'strona' | 'poczta' | 'plik'; adres?: string | null; od?: string | null; temat?: string | null; sciezka?: string | null };
/** Rutyna o stałej porze z serwera (src/openkamil/rutyny_api.py). Pora to słowa, np. „w dni robocze o 8:30”. */
export type RutynaApi = {
  id: number;
  nazwa: string;
  kiedy: string;
  tresc: string;
  kanal: string;
  prywatna: boolean;
  wlasciciel: string;
  strefa: string;
  aktywna: boolean;
  nastepna: string | null;
  /** Do trzech najbliższych pór (ISO); puste, gdy o uruchomieniu nie decyduje pora. */
  terminy?: string[];
  ostatnio: string | null;
  /** Jak skończyło się uruchomienie z `ostatnio`; null, dopóki trwa. */
  wynik: 'ok' | 'blad' | 'bez_zmian' | 'zatrzymane' | null;
  bledy: number;
  /** Rusza tylko po zmianie: co Kamil obserwuje. */
  obserwuje: ObserwujApi | null;
  potwierdzenie: string | null;
  mail: string[];
  /** Jeden raz (np. „jutro o 10”), nie co jakiś czas. */
  jednorazowe?: boolean;
  /** Samo przypomnienie: tekst przychodzi o czasie, bez pracy Kamila. */
  przypomnienie?: boolean;
  /** Jednorazowe już się odbyło (zostaje na liście przez tydzień). */
  zrobione?: boolean;
  /** Nazwy plików, które dostaje każde uruchomienie. */
  pliki?: string[];
  /** Oddane poprzednim razem: następne uruchomienie pracuje dalej na nich. */
  ostatnie_pliki?: PlikNaDysku[];
  /** Prowadzi je program, a nie model: `zbieranie` to „Pytanie do osób” (`odpowiedziOsob`), `zadania_z_listy` to terminy z listy (`przypominanie`); treści i pory się nie zmienia. `wysylka` to zatwierdzona wiadomość na później: zmienia się tylko pora. */
  program?: string | null;
  /** Funkcja, która je prowadzi, gdy jest wyłączona w Ustawieniach (`nowosci`): zadanie zostaje, ale nic nie wysyła. */
  wylaczone?: string | null;
  /** Da się zrobić kopię (nie: zadanie programu, czekanie na jedną odpowiedź, sygnał, zrobione). */
  kopiowalne?: boolean;
  /** Rusza tyle minut przed każdym spotkaniem z Kalendarza na Macu. */
  minut_przed?: number | null;
};
export type OsobaPytania = {
  imie: string;
  stan: 'nowa' | 'czeka' | 'odpowiedz' | 'odmowa' | 'nie_doszlo';
  /** Kliknięta gotowa odpowiedź. */
  wybor: string | null;
  slowa: string;
  kiedy: string | null;
  /** Dlaczego pytanie nie doszło. */
  powod: string | null;
};
/** Jedno zadanie pytania wszystkim osobom; stałe pytanie ma ich wiele. */
export type RundaPytania = { id: number; poczatek: string; termin: string; stan: 'zbiera' | 'wysyla' | 'wyslane' | 'nieudane' };
export type OdpowiedziOsob = {
  pytanie: string;
  opcje: string[];
  /** Kanał na podsumowanie; null: prywatnie do osoby, która pytała. */
  dokad: string | null;
  /** Cudze pytanie pokazuje same liczby: `osoby` są wtedy puste. */
  moje: boolean;
  pytam_ja: boolean;
  osob: number;
  odpowiedzialo: number;
  osoby: OsobaPytania[];
  runda: RundaPytania | null;
  rundy: RundaPytania[];
};
/** Osoba, której Kamil przypomina o terminach z listy. */
export type PrzypominanaOsoba = {
  imie: string;
  ja: boolean;
  /** Dzisiejsza wiadomość. */
  stan: 'wyslane' | 'wysyla' | 'nie_doszlo' | 'wylaczone' | 'nic';
  zadan: number;
  pilne: number;
  /** Dlaczego wiadomość nie doszła. */
  powod: string | null;
};
export type PrzypominanieZListy = {
  lista: string;
  /** null: okno nie może otworzyć tej listy. */
  lista_id: number | null;
  /** Dlaczego Kamil nie może przypominać z tej listy. */
  powod: string | null;
  /** Cudze przypominanie pokazuje same liczby: `osoby` są wtedy puste. */
  moje: boolean;
  dni: number;
  kolumny: string[];
  osob: number;
  osoby: PrzypominanaOsoba[];
  bez_osoby: number;
  /** Imiona z listy, których nie było na karcie zgody. */
  obce: string[];
};
/** gdzie: bez podania serwer wybiera sam (Slack, gdy jest właściciel, inaczej „W aplikacji”). */
/** Która to wiadomość w rozmowie i co w niej wpisała osoba, gdy resztę ułożył program (pusto: samo kliknięcie). Zgodą są
 *  tylko słowa osoby. Bez `wlasne`: cały tekst jest jej. */
export type CzyjeSlowa = { wiadomosc?: number; wlasne?: string };
export type NowaRutynaApi = { /** Rozmowa, z której pochodzi treść. */ zlecenie?: string; tresc: string; kiedy: string; /** Zamiast pory: tyle minut przed każdym spotkaniem. */ minut_przed?: number; nazwa?: string; gdzie?: 'dm' | 'kanal' | 'mail' | 'aplikacja'; kanal?: string; przypomnienie?: boolean; obserwuj?: ObserwujApi; /** Klucze plików z rozmowy, do każdego uruchomienia. */ pliki?: string[] };
/** Kanał Slacka, na którym jest Kamil. */
export type KanalRutynyApi = { id: string; nazwa: string };
/** Wynik stałego zadania albo przypomnienie, które czeka na pokazanie w aplikacji. */
export type WiadomoscRutynyApi = {
  id: number;
  utworzono: string;
  /** Zlecenie w aplikacji, w którym o to proszono (null: nowe zlecenie). */
  zlecenie: string | null;
  rutyna: number | null;
  tytul: string;
  tekst: string;
  pliki: PlikNaDysku[];
  szkice: SzkicApi[];
  /** Kamil czeka na pomoc przy stałym zadaniu: kafelek z „Gotowe”. */
  prosby?: ProsbaApi[];
  formularze?: string[];
  zadania?: number[];
};
export type ZmianaRutynyApi = { nazwa?: string; tresc?: string; kiedy?: string };

export type Szyfrowanie = 'ssl' | 'starttls' | 'brak';
/** Logowanie przyciskiem (OAuth) zamiast hasła do aplikacji; dostępne po rejestracji aplikacji u dostawcy. */
export type LogowaniePoczty = 'google' | 'microsoft';
export type UslugaPoczty = 'gmail' | 'outlook';
/** Skrzynka zalogowana w przeglądarce Kamila (bez haseł: logowanie zostaje w profilu przeglądarki). */
export type PocztaWPrzegladarce = { usluga: UslugaPoczty; nazwa: string; adres?: string | null; strona: string; kiedy: string };
/** Kalendarz podłączony tajnym adresem iCal; samego adresu serwer nie oddaje. */
export type KalendarzOsoby = { id: string; nazwa: string; usluga: 'google' | 'outlook' | 'icloud' | 'inny' };
/** Skrzynka pocztowa bez hasła (hasło tylko wchodzi przy dodawaniu i nigdy nie wraca). */
export type SkrzynkaPoczty = {
  id: string;
  adres: string;
  nazwa: string;
  imap_host: string;
  imap_port: number;
  smtp_host: string;
  smtp_port: number;
  login: string;
  tls: Szyfrowanie;
  smtp_tls: Szyfrowanie;
  podpis: string;
  foldery: string[];
  auth: 'haslo' | LogowaniePoczty;
  /** Nazwa przeglądarki tej samej firmy („Firma A”); tylko przy kilku skrzynkach. */
  firma?: string;
};
/** Czy skrzynka teraz naprawdę działa (logowanie do odbioru i wysyłki, bez czytania maili). */
export type StanSkrzynki = { czyta: boolean; wysyla: boolean; krok: KrokSkrzynki | null; blad?: string | null };
/** Kto naprawi skrzynkę: człowiek (zaloguj), ten, kto prowadzi pocztę (wlacz), albo czas (poczekaj). */
export type KrokSkrzynki = 'zaloguj' | 'wlacz' | 'poczekaj';
/** Puste serwery: Kamil znajduje je sam z adresu. */
export type NowaSkrzynka = Omit<SkrzynkaPoczty, 'id' | 'foldery' | 'podpis' | 'auth' | 'firma'> & { podpis?: string; haslo: string };

/** E-mail jako droga do Kamila (osobna skrzynka Kamila, lista osób, które mogą do niego pisać). */
export type StanEmail = {
  wlaczony: boolean;
  dziala: boolean;
  adres_kamila: string | null;
  wlasciciel: string | null;
  dozwoleni: string[];
  obcy: 'cisza' | 'info';
  ufam_serwerowi: boolean;
  blad: string | null;
  /** Bez kroku „blad” mówi sam, co się stało. */
  krok?: KrokSkrzynki | null;
  /** false: „blad” dotyczy czytania; true: Kamil czyta, ale nie wysyła odpowiedzi. */
  czyta?: boolean;
  sprawdzono: number | null;
  rozmowy: number;
  pominiete: { obcy: number; niepotwierdzony: number; automat: number; za_duzo: number; za_duzy?: number };
};
export type UstawieniaEmail = { wlasciciel: string; dozwoleni: string[]; obcy: 'cisza' | 'info'; ufam_serwerowi: boolean };

/** Ekran „Pamięć”: co Kamil pamięta (fakty, ustalenia, lekcje) i procedury zespołu. */
export type ZakresPamieci = 'osoba' | 'zespol' | 'ograniczony';
export type RodzajFaktu = 'fakt' | 'preferencja' | 'ustalenie' | 'lekcja';
export type FaktApi = {
  id: number;
  tekst: string;
  zakres: ZakresPamieci;
  rodzaj: RodzajFaktu | string;
  temat: string | null;
  kto_obiecal: string | null;
  termin: string | null;
  zrobione: boolean;
  stan: 'aktualny' | 'zastąpiony' | 'zapomniany' | string; // i18n-pomin: stan z serwera, nie tekst
  zmieniono: string;
  /** Co o wpisie o pytaniu przed działaniem mówi zapis zgód: wpis nie jest zgodą albo osoba dała ją później. */
  o_pytaniu?: 'bez_pytania' | 'pozniejsza_zgoda' | null;
  /** Kamil czyta go w każdym zleceniu, a nie tylko w pasujących. */
  przypiety?: boolean;
};
export type ProceduraApi = { nazwa: string; opis: string; tresc: string; wersja: number; zakres: ZakresPamieci };
export type StanPamieci = { fakty: FaktApi[]; procedury: ProceduraApi[] };
export type HistoriaFaktu = {
  id: number;
  tekst: string;
  stan: string;
  zakres: ZakresPamieci;
  wersje: { tekst: string; stan: string; powod_zmiany: string | null; kto: string | null; zapisano: string }[];
  zrodla: { kanal: string | null; miejsce: string | null; kto: string | null; opis: string | null; kiedy: string }[];
};
export type WersjaProcedury = { wersja: number; obecna: boolean; tresc: string | null; powod: string | null; zapisano: string };
export type Wynik = { opis: string };

/** Umiejętność: instrukcja krok po kroku i pliki obok niej (wzory, skrypty). Każdy zapis to nowa wersja. */
export type PlikUmiejetnosci = { sciezka: string; rozmiar: number; skrypt: boolean };
export type UmiejetnoscApi = { id: number; nazwa: string; opis: string; tresc: string; wersja: number; zakres: ZakresPamieci; zmieniono: string; pliki: PlikUmiejetnosci[]; skrocona?: boolean; /** Starszy serwer nie podaje: włączona. */ wlaczona?: boolean };
/** Gotowa umiejętność dla biura: Kamil zna ją od razu; `etykieta`: nazwa w języku okna; `zmieniona`: masz własną wersję pod tą samą nazwą. */
export type GotowaUmiejetnosc = { klucz: string; nazwa: string; etykieta: string; opis: string; tresc: string; pliki: PlikUmiejetnosci[]; wlaczona: boolean; zmieniona: boolean };
/** Specjalista: gotowa rola albo założony przez firmę (`klucz` „wlasny-12”). `nazwa` po włączeniu jest taka, jaką nadała firma; `proby` to pierwsze zlecenia do wysłania. */
export type GotowySpecjalista = {
  klucz: string;
  nazwa: string;
  opis: string;
  wlaczony: boolean;
  wspolny: boolean;
  instrukcja: string;
  wiedza: string[];
  proby: { nazwa: string; wynik: string; polecenie: string }[];
  /** Wyłączony: do kiedy „Włącz” przywróci go z tym, co miał. */
  wroci_do?: string | null;
};
export type ZapisUmiejetnosci = { nazwa: string; opis: string; tresc: string; zakres: 'osoba' | 'zespol'; pliki?: { sciezka: string; dane: string }[]; usun_pliki?: string[] };

/** Ekran „Listy”: tabele, które Kamil prowadzi na stałe. Liczby jako tekst z kropką, daty RRRR-MM-DD. */
export type KolumnaListy = { nazwa: string; typ: 'tekst' | 'liczba' | 'kwota' | 'data' | 'tak_nie' | 'wybor'; opcje: string[] };
export type PoleListy = string | boolean | null;
export type ListaApi = { id: number; nazwa: string; dopisek: string; zakres: 'osoba' | 'zespol' | 'rozmowa'; kolumny: KolumnaListy[]; klucz: string[]; wierszy: number; zmieniono: string };
export type WierszListy = { nr: number; pola: Record<string, PoleListy>; kto: string | null; dodano: string };
export type SpisList = { listy: ListaApi[]; usuniete: ListaApi[]; dni_cofania: number };
export type WierszeListy = { lista: ListaApi; wiersze: WierszListy[]; razem: number };
export type WidokListy = { szukaj: string; sortuj?: string; malejaco?: boolean };
/** `zmiana`: numer do „Cofnij”; null, gdy nic się nie zmieniło. */
export type ZmianaListy = { nr: number | null; zmiana: number | null };

/** Panele (Panele.tsx): liczby, wykresy i tabele, które Kamil ułożył na prośbę człowieka. */
export type PanelApi = { id: number; nazwa: string; dopisek: string; zakres: 'osoba' | 'zespol'; klopot: boolean; zmieniono: string };
export type SpisPaneli = { panele: PanelApi[]; usuniete: PanelApi[]; dni_cofania: number };
/** `do`: pierwszy dzień po okresie. */
export type OkresPanelu = { rodzaj: 'dzien' | 'tydzien' | 'miesiac' | 'kwartal' | 'rok'; od: string; do: string; trwa: boolean };
export type FiltrPanelu = { nazwa: string; jako: string; opcje: string[]; wybrane: string | null };
export type PoleTabeli = string | number | boolean | null;
export type KafelekPanelu = {
  nazwa: string;
  jednostka: string;
  porownanie: string;
  dobrze: 'wiecej' | 'mniej' | null;
  tekst: string;
  html: string;
  przycisk: { napis: string; prosba: string } | null;
  kiedy: string | null;
  blad: { rodzaj: 'baza' | 'lista' | 'zadanie' | 'zadanie_stoi' | 'odczyt' | 'zapytanie'; co: string; kiedy: string | null } | null;
  wykres: 'linia' | 'slupki' | 'paski' | null;
  /** `bez_kwoty`: suma albo średnia pominęła wpisy, przy których nikt nie podał kwoty. */
  dane: { bez_kwoty?: boolean } | null;
} & (
  | { rodzaj: 'liczba'; dane: { wartosc: number | null; porownanie?: number | null } | null }
  | { rodzaj: 'postep'; dane: { wartosc: number | null; cel: number | null } | null }
  | { rodzaj: 'wykres'; dane: { x: PoleTabeli[]; serie: { nazwa: string; y: (number | null)[] }[] } | null }
  | { rodzaj: 'tabela'; dane: DaneTabeli | null }
  | { rodzaj: 'widok'; dane: { kolumny: string[]; wiersze: PoleTabeli[][] } | null }
  | { rodzaj: 'tekst'; dane: null }
);
export type DaneTabeli = {
  kolumny: { nazwa: string; typ: string }[];
  wiersze: PoleTabeli[][];
  razem: number;
  wiecej?: boolean;
  suma?: Record<string, number>;
};
export type ObrazPanelu = {
  panel: PanelApi;
  okres: OkresPanelu | null;
  filtry: FiltrPanelu[];
  kafelki: KafelekPanelu[];
  /** Rzędy kolumn; szerokość w trzecich częściach, kafelki po numerach. */
  uklad: { szerokosc: number; kafelki: number[] }[][];
  odczytano: string;
  nastepna: string | null;
  z_bazy: boolean;
};
/** `dzien`: dowolny dzień szukanego okresu (brak: bieżący); `filtry`: jako → wartość. */
export type WyborPanelu = { dzien?: string; filtry: Record<string, string> };

const wyborPanelu = (w: WyborPanelu, reszta: Record<string, string> = {}) => {
  const u = new URLSearchParams(reszta);
  if (w.dzien) u.set('dzien', w.dzien);
  for (const [jako, v] of Object.entries(w.filtry)) u.append('filtr', `${jako}:${v}`);
  const s = u.toString();
  return s ? `?${s}` : '';
};

/** Karta klienta (KartaKlienta.tsx): złożona z pamięci i list, bez modelu. `nazwa` przy `lista`: nazwa tej listy. */
export type KlientApi = { nazwa: string; po_terminie: boolean };
export type SkadKlienta = { rodzaj: 'pamiec' | 'lista'; id: number; nazwa: string; wiersz: number | null; prywatne: boolean };
/** `kolumna`: czym odhaczyć na liście; pusta, gdy krok jest z pamięci albo lista nie ma takiej kolumny. */
export type KrokKlienta = { tekst: string; skad: SkadKlienta; termin: string | null; kto: string; zrobione: boolean; kolumna: string; gotowe: PoleListy; teraz: PoleListy };
/** `zostalo` null: lista nie mówi, czy to jest zapłacone. */
export type WplataKlienta = { nazwa: string; kwota: number; zostalo: number | null; termin: string | null; waluta: string; skad: SkadKlienta; spozniona: boolean };
export type SumaKlienta = { waluta: string; zostalo: number; po_terminie: number; zaplacono: number };
export type KontaktKlienta = { rodzaj: 'osoba' | 'email' | 'telefon' | 'nip' | 'adres'; wartosc: string };
/** Wpis z pliku, który Kamil niedawno czytał. Kilka pasujących zostaje osobno. */
export type KontaktZPliku = { pliki: string[]; wiersz: number | null; kontakt: KontaktKlienta[] };
export type KartaKlientaApi = {
  nazwa: string;
  tez: string[];
  opis: string;
  kontakt: KontaktKlienta[];
  z_plikow?: KontaktZPliku[];
  z_plikow_razem?: number;
  kroki: KrokKlienta[];
  zrobione: KrokKlienta[];
  wplaty: WplataKlienta[];
  wplat_razem: number;
  sumy: SumaKlienta[];
  bez_statusu: number;
  wiedza: { tekst: string; zmieniono: string; skad: SkadKlienta }[];
  inne: { skad: SkadKlienta; razem: number; wiersze: { nr: number; pola: { nazwa: string; typ: KolumnaListy['typ']; wartosc: PoleListy }[] }[] }[];
};

/** Ekran „Firma”: dane firmy (konto i NIP zmienia tylko człowiek tutaj) i cennik z pliku. */
export type DanaFirmy = { klucz: string; etykieta: string; wartosc: string | null; chroniona: boolean; uwagi: string[]; w_zespolach: { zespol: string; wartosc: string | null }[] };
export type PozycjaCennika = { nazwa: string; cena: string; jednostka: string | null; vat: string | null; kod: string | null };
export type CennikApi = { id: number; plik: string; ile: number; zapisano: string; pozycje: PozycjaCennika[] };
export type WersjaCennika = { id: number; plik: string; autor: string | null; cofniety: boolean; aktualny: boolean; zapisano: string };
export type StanFirmy = { dane: DanaFirmy[]; cennik: CennikApi | null; wersje_cennika: WersjaCennika[] };
export type ZmianaFirmy = { id: number; klucz: string; etykieta: string; stara: string | null; nowa: string | null; autor: string | null; zrodlo: string | null; zapisano: string };
export type WynikImportu = { opis: string; pominiete: string[]; cennik: CennikApi };
/** Pamięć w plikach .md (folder zgodny z Obsidianem): pobranie, wczytanie poprawek i kopia w folderze danych. */
export type EksportMd = { nazwa: string; zip: string; plikow: number };
export type KrokImportuMd = { rodzaj: 'fakt' | 'nowy' | 'zrobione' | 'firma' | 'procedura' | 'nowa_procedura'; id?: number; tekst?: string; zrobione?: boolean; klucz?: string; wersja?: number; nazwa?: string; zakres?: 'osoba' | 'zespol' };
export type WynikImportuMd = { opis: string; zmienione: number; dodane: number; bez_zmian: number; pominiete: string[]; uwagi: string[]; cofnij: KrokImportuMd[] };
export type StanKopii = { folder: string; zapisano: string | null; zmienione: string[] };

/** Rozpoznawanie mowy na komputerze: pobieranie to procent pierwszego pobrania modelu (null: nie pobiera). */
export type StanMowy = { gotowe: boolean; pobieranie: number | null; blad: string | null };

/** Gotowa odpowiedź, pod którą mają się pokazać następne kroki; konto to samo, co przy zleceniu. */
export type PytanieCoDalej = { zlecenie: string; prosba: string; odpowiedz: string; pliki: string[]; dostawca?: ApiAi; konto?: string };

export interface EmotkaOddania {
  emotka: string | null;
  domyslna: string;
  propozycje: { nazwa: string; znak: string }[];
}

/** Rzecz, która była połączona i przestała działać; `cel` idzie z powrotem w „Napraw”. */
export type Rozlaczone = { cel: string; nazwa: string; opis: string };

export interface NowoscDoWyprobowania {
  id: string;
  etykieta: string;
  opis: string;
  wlaczona: boolean;
}

export interface ProjektApi {
  id: string;
  nazwa: string;
  tytul: string;
  adres: string;
}

/** `wlaczone: false`: ta wersja albo ten komputer nie łączy urządzeń nowym sposobem i niczego więcej nie podaje. */
export type StanUrzadzen = { wlaczone: false } | { wlaczone: true; konto: string | null; urzadzenia: UrzadzenieNaKomputerze[]; prosby: ProsbaNaKomputerze[]; kod_s: number; zmiana?: ZmianaKonta | null; usuniecia?: DoUsuniecia[]; zalozone?: KontoZalozone | null };
/** Konto założone na tym komputerze, z którego go wylogowano. Usunie je dalej podpisem, bez logowania, a mail zmieni, dopóki nikt go nie odłączył. */
export type KontoZalozone = { mail: string; zmieni_mail: boolean };
export type WynikCyfr = { ok: boolean; kod?: '' | 'zle_cyfry' | 'nie_czeka' | 'pelno'; zostalo?: number };
/**
 * Zmiana konta bez komputera, który mógłby ją potwierdzić, czeka 7 dni. `komputer`: ten, który założył konto, gdy prośbę
 * złożono bez niego. `odezwal`: odezwał się po niej, więc `kiedy` już nie ma i decyduje człowiek przy tamtym komputerze.
 */
export type ZmianaKonta = { co: 'usun' | 'mail'; kiedy: string | null; komputer?: string | null; odezwal?: boolean };
/** Prośba z innego urządzenia o usunięcie konta, które założono na tym komputerze. */
export type DoUsuniecia = { konto: string; mail: string; od: number };
export type KontoKomputera = {
  mail: string;
  /** Komputer, w którego oknie zmienia się mail i usuwa konto. null: konto takiego nie ma i zostaje czekanie. */
  potwierdza?: { id: string; nazwa: string; ten: boolean } | null;
  zmiana?: ZmianaKonta | null;
  komputery: { id: string; nazwa: string; ostatnio: string | null; zalogowane: boolean; ten: boolean; serwer: boolean; odlaczony: boolean }[];
  urzadzenia: { id: string; nazwa: string; rodzaj: string; ostatnio: string; zalogowane: boolean; wejscie: string | null }[];
};

/** `czeka`: data, od której zmiana zadziała, gdy nie ma komputera do potwierdzenia. */
export type PoZmianieMaila = { mail?: string | null; czeka?: string | null };
export type PoUsunieciuKonta = { usuniete?: boolean; czeka?: string | null };

/** `gdzie`: komputer, którego oknem jest ta aplikacja. `uruchomienie` zmienia się z każdym startem programu. */
export type StanOkna = { wlaczone: boolean; uruchomienie: string; gdzie: { id: string; nazwa: string } | null; mail: string | null; urzadzenie: string | null; usuniecia?: DoUsuniecia[]; zalozone?: KontoZalozone | null };

export const apiAi = {
  /** Zlecenie z okna aplikacji: Kamil robi je na połączonym koncie AI (może potrwać do kilku minut). `odpowiedz`: wiadomość
   *  „Kamil pracuje…” w zapisanej rozmowie, w której miejsce serwer sam wpisze wynik (także przy zamkniętym oknie). */
  zlecenie: (tekst: string, historia: { id?: number; kto: 'ty' | 'kamil'; tekst: string }[] = [], wybor?: WyborPracy, zlecenieId?: string, odpowiedz?: number, uwagi?: string, od?: number, czyje?: CzyjeSlowa) =>
    zapytanie<WynikZlecenia>('POST', '/zlecenie', { tekst, historia: historia.slice(-40), ...(wybor ?? {}), ...(zlecenieId ? { zlecenie: zlecenieId } : {}), odpowiedz, uwagi: uwagi || undefined, od, ...czyje }),
  /** Wiadomość w wątku, w którym Kamil pracuje: trafia do zlecenia w toku. ok false: już skończył, więc idzie jako nowe. */
  dopisek: (zlecenieId: string, tekst: string, czyje?: CzyjeSlowa) =>
    zapytanie<{ ok: boolean }>('POST', `/zlecenia/${encodeURIComponent(zlecenieId)}/dopisek`, { tekst, ...czyje }),
  /** Do trzech gotowych wiadomości, które człowiek może teraz wysłać; pusta lista: nic nie pokazujemy. */
  coDalej: (o: PytanieCoDalej) =>
    zapytanie<{ propozycje: string[] }>('POST', '/co-dalej', { ...o, prosba: o.prosba.slice(0, 8000), odpowiedz: o.odpowiedz.slice(0, 60_000), pliki: o.pliki.slice(0, 50).map((n) => n.slice(0, 300)) }),
  /** Co Kamil robi teraz w zleceniu z okna (kroki pracy); po końcu pracy: pracuje=false. */
  postepZlecenia: (zlecenieId: string) => zapytanie<PostepZlecenia>('GET', `/zlecenie/${encodeURIComponent(zlecenieId)}/postep`),
  /** „Zatrzymaj” w polu wpisu: Kamil kończy w kilka sekund i oddaje to, co zdążył zrobić. ok=false: już skończył. */
  zatrzymajZlecenie: (zlecenieId: string) => zapytanie<{ ok: boolean; tekst: string }>('POST', `/zlecenie/${encodeURIComponent(zlecenieId)}/zatrzymaj`),
  /** Przerwane zlecenia z komunikatorów (ostatnie dni) i „Dokończ”: to samo zlecenie wraca do kolejki, wynik idzie do jego wątku. */
  przerwane: () => zapytanie<PrzerwaneApi[]>('GET', '/zlecenia/przerwane'),
  programy: () => zapytanie<ProgramApi[]>('GET', '/zlecenia/programy'),
  zatrzymajProgram: (id: string) => zapytanie<{ ok: boolean; tekst: string }>('POST', `/zlecenia/programy/${encodeURIComponent(id)}/zatrzymaj`),
  dokonczZlecenie: (id: number) => zapytanie<{ ok: boolean; tekst: string }>('POST', `/zlecenia/${id}/dokoncz`),
  /** Dyktowanie: czy rozpoznawanie mowy na tym komputerze jest gotowe (przy pierwszym razie: postęp pobierania). */
  mowa: () => zapytanie<StanMowy>('GET', '/mowa'),
  /** Mikrofon włączony: Kamil zaczyna ładować model mowy, zanim skończysz mówić. */
  przygotujMowe: () => zapytanie<StanMowy>('POST', '/mowa/przygotuj'),
  /** Nagranie z mikrofonu zamienia się w tekst na tym komputerze (nic nie wychodzi do internetu). */
  przepisz: (nagranie: Blob, jezyk: string) => zapytanie<{ tekst: string }>('POST', `/mowa${q({ jezyk })}`, nagranie),
  /** Plik dołączony do zlecenia: leży na komputerze w katalogu zlecenia i Kamil go czyta (jak plik z wątku w Slacku). */
  dolaczPlik: (zlecenieId: string, plik: File) =>
    zapytanie<{ nazwa: string; rozmiar: number; klucz?: string | null }>('POST', `/zlecenia/${encodeURIComponent(zlecenieId)}/pliki${q({ nazwa: plik.name })}`, plik),
  /** „Zapisz jako” pod odpowiedzią: serwer robi z niej plik, bez pytania modelu. Drugi raz to samo: ten sam plik. */
  odpowiedzDoPliku: (zlecenieId: string, o: { tekst: string; rodzaj: RodzajPlikuOdpowiedzi; tytul: string }) =>
    zapytanie<PlikNaDysku>('POST', `/zlecenia/${encodeURIComponent(zlecenieId)}/odpowiedz-plik`, o),
  /** Ekran „Pliki”: prawdziwe pliki zleceń na tym komputerze, od najnowszych. */
  pliki: () => zapytanie<PlikNaDysku[]>('GET', '/pliki'),
  /** „Zachowaj” w „Plikach”: plik ze zlecenia nie zniknie sam. `tak: false` cofa. */
  zachowajPliki: (klucze: string[], tak: boolean) => zapytanie<{ bledy: string[] }>('POST', '/pliki/zachowaj', { klucze, tak }),
  /** Klucz pliku i folder na ekranie „Pliki”; pusty folder wyjmuje. `wczesniej` wysłane tą samą drogą cofa. */
  plikiDoFolderow: (zmiany: Record<string, string>) => zapytanie<{ wczesniej: Record<string, string>; bledy: string[] }>('POST', '/pliki/foldery', { zmiany }),
  /** „Usuń” w „Plikach”: przez 30 dni da się je przywrócić. */
  usunPliki: (klucze: string[]) => zapytanie<WynikUsuwania>('POST', '/pliki/usun', { klucze }),
  usunietePliki: () => zapytanie<UsunietyPlik[]>('GET', '/pliki/usuniete'),
  przywrocPliki: (id: string[]) => zapytanie<WynikUsuwania>('POST', '/pliki/przywroc', { id }),
  usunPlikiNaZawsze: (id: string[]) => zapytanie<WynikUsuwania>('POST', '/pliki/usun-na-zawsze', { id }),
  /** Adres „Pobierz” pliku zlecenia (serwer oddaje go jako załącznik). */
  adresPobrania: (klucz: string) => `${bazaApi()}/pliki/pobierz${q({ klucz })}`,
  /** Strona albo aplikacja zrobiona przez Kamila: adres do ramki w rozmowie (app/KartaProjektu.tsx). */
  projekt: (id: string) => zapytanie<ProjektApi>('GET', `/projekty/${encodeURIComponent(id)}`),
  /** Co pokazać po kliknięciu pliku (app/PodgladPliku.tsx). */
  podgladPliku: (klucz: string) => zapytanie<PodgladPlikuApi>('GET', `/pliki/podglad${q({ klucz })}`),
  /** Adres obrazu jednej strony PDF-a albo zdjęcia. */
  adresStrony: (klucz: string, nr: number) => `${bazaApi()}/pliki/podglad/strona${q({ klucz, nr: String(nr) })}`,
  /** „Znajdź” w PDF-ie: okno ma tylko obrazy stron, więc szuka serwer. */
  szukajWPliku: (klucz: string, fraza: string) => zapytanie<ZnalezioneWPlikuApi>('GET', `/pliki/podglad/szukaj${q({ klucz, q: fraza })}`),
  tekstStrony: (klucz: string, nr: number) => zapytanie<TekstStronyApi>('GET', `/pliki/podglad/tekst${q({ klucz, nr: String(nr) })}`),
  /** „Otwórz” w programie na komputerze. ok=false: nie ma tu programu do takich plików. */
  otworzPlik: (klucz: string) => zapytanie<{ ok: boolean }>('POST', '/pliki/otworz', { klucz }),
  /** Treść pliku z tego komputera, gotowa do dołączenia do wiadomości. */
  trescPliku: async (klucz: string, nazwa: string): Promise<File> => {
    const r = await fetch(apiAi.adresPobrania(klucz)).catch(() => null);
    if (!r?.ok) throw new Error(r?.status === 404 ? T.pliki.juzNieMa(nazwa) : r?.status === 410 ? T.pliki.usunietyNieWyslany(nazwa) : T.pliki.nieWyslano(nazwa));
    return new File([await r.blob()], nazwa);
  },
  /** „Pokaż w folderze”: Finder z zaznaczonym plikiem. */
  pokazPlik: (klucz: string) => zapytanie<void>('POST', '/pliki/pokaz', { klucz }),
  /** Nowy plik PDF obok dokumentu, arkusza albo prezentacji. uproszczony: bez programu biurowego na komputerze układ jest prostszy. */
  plikNaPdf: (klucz: string) => zapytanie<PlikNaDysku & { uproszczony: boolean }>('POST', '/pliki/pdf', { klucz }),
  /** Prośba Kamila o pomoc na stronie: stan (także po „Gotowe” w samym oknie) i polecenie wznowienia po „Gotowe”. */
  prosba: (id: string) => zapytanie<ProsbaApi>('GET', `/prosby/${encodeURIComponent(id)}`),
  zakonczProsbe: (id: string, stan: 'zrobione' | 'anulowane') => zapytanie<ProsbaApi>('POST', `/prosby/${encodeURIComponent(id)}/koniec`, { stan }),
  /** „Połącz…” na kafelku: adres logowania dostawcy, do otwarcia w przeglądarce człowieka. */
  polaczZProsby: (id: string, usluga: string) => zapytanie<{ adres: string }>('POST', `/prosby/${encodeURIComponent(id)}/polacz`, { usluga }),
  /** Usługa podłączona albo pomoc na stronie skończona: polecenie powrotu do zadania. Dostaje je tylko pierwsze okno, które zapyta. */
  wznowProsbe: (id: string) => zapytanie<{ polecenie: string | null }>('POST', `/prosby/${encodeURIComponent(id)}/wznow`),
  /** Formularz w rozmowie: stan, wysłanie („Zdecyduj sam”: decyduj) i znak, że ktoś właśnie wypełnia. */
  formularz: (id: string) => zapytanie<FormularzApi>('GET', `/formularze/${encodeURIComponent(id)}`),
  wyslijFormularz: (id: string, o: { wartosci?: Record<string, string>; decyduj?: boolean; zlecenie?: string }) => zapytanie<WynikFormularza>('POST', `/formularze/${encodeURIComponent(id)}`, o),
  wypelniamFormularz: (id: string) => zapytanie<{ ok: boolean }>('POST', `/formularze/${encodeURIComponent(id)}/wypelniam`),
  osobyDoFormularza: () => zapytanie<string[]>('GET', '/formularze/osoby'),
  /** Szkice, które czekają na decyzję, z aplikacji i z komunikatorów. Zatwierdź wykonuje dokładnie raz, Popraw = odrzuć z uwagą i nowe zadanie. */
  szkice: () => zapytanie<SzkicApi[]>('GET', '/szkice'),
  szkic: (id: number) => zapytanie<SzkicApi>('GET', `/szkice/${id}`),
  zatwierdzSzkic: (id: number, wybor?: string) => zapytanie<RozstrzygniecieSzkicu>('POST', `/szkice/${id}/zatwierdz${q({ wybor })}`),
  odrzucSzkic: (id: number) => zapytanie<RozstrzygniecieSzkicu>('POST', `/szkice/${id}/odrzuc`),
  /** „Propozycje Kamila” w „Zaplanowanych”. „Pokaż jeszcze raz” daje nową kartę z tą samą treścią. */
  propozycje: () => zapytanie<PropozycjeApi>('GET', '/propozycje'),
  propozycjaZnowu: (id: number) => zapytanie<SzkicApi>('POST', `/propozycje/${id}/pokaz`),
  /** `zlecenie` i `wiadomosc`: gdzie w rozmowie stoi ta uwaga, żeby Kamil wiedział, że to słowa osoby. */
  poprawSzkic: (id: number, uwaga: string, zlecenie?: string, wiadomosc?: number) => zapytanie<WynikPoprawki>('POST', `/szkice/${id}/popraw`, { uwaga, zlecenie, wiadomosc }),
  /** Zadanie, które Kamil robi sam: stan, „Zatrzymaj” (od razu, także w połowie pracy) i „Zmień” (polecenie do rozmowy). */
  zadanie: (id: number) => zapytanie<ZadanieApi>('GET', `/zadania/${id}`),
  zatrzymajZadanie: (id: number) => zapytanie<WynikZadania>('POST', `/zadania/${id}/zatrzymaj`),
  zmienZadanie: (id: number, uwaga: string) => zapytanie<WynikZadania>('POST', `/zadania/${id}/zmien`, { uwaga }),
  /** Modele i poziomy wysiłku konta, z katalogu CLI dostawcy (zmienia się razem z Codexem i Claude Code). */
  modele: (d: ApiAi, konto?: string) => zapytanie<ModeleKonta>('GET', `/${d}/modele${q({ konto })}`),
  /** Wybór z okna aplikacji zapamiętany na komputerze: z nim idą zlecenia z telefonu, który nie wybrał sam. */
  ustawieniaKanalu: (id: KanalKom) => zapytanie<{ ustawienia: WyborKanalu | null }>('GET', '/komunikatory/' + id),
  zapiszKanal: (id: KanalKom, dane: WyborKanalu) => zapytanie<WyborKanalu>('PUT', '/komunikatory/' + id, dane),
  /** Emotka „Oddaj Kamilowi” przy wiadomości na kanale; null: wyłączona (src/openkamil/oddaj.py). */
  emotkaOddania: () => zapytanie<EmotkaOddania>('GET', '/oddaj/slack'),
  zapiszEmotkeOddania: (emotka: string | null) => zapytanie<EmotkaOddania>('PUT', '/oddaj/slack', { emotka }),
  /** Nowości do wypróbowania: nazwy i opisy daje serwer, w języku okna (src/openkamil/nowosci.py). */
  nowosci: () => zapytanie<NowoscDoWyprobowania[]>('GET', '/nowosci'),
  ustawNowosc: (id: string, wlaczona: boolean) => zapytanie<{ wlaczona: boolean }>('PUT', '/nowosci/' + id, { wlaczona }).then((r) => r.wlaczona),
  wybrane: () => zapytanie<{ wybor: WyborPracy | null }>('GET', '/wybor').then((r) => r.wybor),
  wybor: (w: WyborPracy) => zapytanie<WyborPracy>('PUT', '/wybor', w),
  slack: () => zapytanie<StanSlacka>('GET', '/slack'),
  /** Czego Slack nie dał Kamilowi do prowadzenia kanałów (starsze dodanie do Slacka). Puste: ma wszystko. */
  uprawnieniaSlacka: () => zapytanie<{ brakuje: string[] }>('GET', '/slack/uprawnienia'),
  odlaczSlacka: () => zapytanie<StanSlacka>('DELETE', '/slack'),
  /** Adres „Dodaj do Slacka” w centrali: jedna zgoda w Slacku i Kamil sam się podłącza (token przychodzi na ten komputer). */
  dodajSlack: (osoba?: { zespol: string }) => zapytanie<{ adres: string }>('POST', '/slack/dodaj', osoba ? { tryb: 'osoba', zespol: osoba.zespol } : undefined),
  teams: () => zapytanie<StanTeams>('GET', '/teams'),
  /**
   * Adres „Dodaj do Teams” w centrali. `kod`: strona z wiadomością „Połącz KOD” (telefon, serwer, zapas). Bez kodu od razu
   * otwiera się Teams, a łączy przycisk od Kamila; działa to tylko w aplikacji na tym komputerze.
   */
  dodajTeams: (kod: boolean) => zapytanie<{ adres: string }>('POST', '/teams/dodaj', { kod }),
  /** Z kim łączy link z przycisku w Teams. Niczego nie łączy. */
  teamsKto: (z: string, zaczynam: boolean) => zapytanie<LaczenieTeams>('POST', '/teams/polacz/kto', { z, zaczynam }),
  /** „Połącz” w pytaniu: tylko osoba, którą okno właśnie pokazało. */
  teamsPolacz: (z: string) => zapytanie<LaczenieTeams>('POST', '/teams/polacz', { z }),
  /** „To nie ja”: koniec tego łączenia, obecne połączenie zostaje. */
  teamsNie: () => zapytanie<StanTeams>('DELETE', '/teams/polacz'),
  odlaczTeams: () => zapytanie<StanTeams>('DELETE', '/teams'),
  telegram: () => zapytanie<StanTelegrama>('GET', '/telegram'),
  /** Token bota z @BotFather: serwer sprawdza go w Telegramie, zapisuje zaszyfrowany i od razu uruchamia Kamila. */
  polaczTelegram: (token: string) => zapytanie<StanTelegrama>('POST', '/telegram', { token }),
  odlaczTelegram: () => zapytanie<StanTelegrama>('DELETE', '/telegram'),
  discord: () => zapytanie<StanDiscorda>('GET', '/discord'),
  /** Token prywatnego bota z Developer Portal: serwer sprawdza go w Discordzie, zapisuje zaszyfrowany i uruchamia Kamila. */
  polaczDiscord: (token: string) => zapytanie<StanDiscorda>('POST', '/discord', { token }),
  /** Po zmianie ustawień bota w Discordzie: ten sam bot łączy się od nowa, bez wklejania kodu. */
  ponowDiscord: () => zapytanie<StanDiscorda>('POST', '/discord/ponow'),
  odlaczDiscord: () => zapytanie<StanDiscorda>('DELETE', '/discord'),
  /** Telefon jako pilot (tylko w oknie aplikacji na komputerze): sparowane telefony, nowy kod QR, odłączenie. */
  telefon: () => zapytanie<StanTelefonu>('GET', '/telefon'),
  parujTelefon: (nazwa: string = T.telefon.domyslnaNazwa) => zapytanie<ParowanieTelefonu>('POST', '/telefon', { nazwa }),
  /** Telefony i przeglądarki dopuszczone do tego komputera i jego konto (Ustawienia › Konto). Tylko okno na komputerze. */
  urzadzenia: {
    stan: () => zapytanie<StanUrzadzen>('GET', '/urzadzenia'),
    kodQr: () => zapytanie<{ adres: string; qr_svg: string; wazny_s: number }>('POST', '/urzadzenia/kod'),
    schowajKod: () => zapytanie<void>('DELETE', '/urzadzenia/kod'),
    wpusc: (nr: string, cyfry: string) => zapytanie<WynikCyfr>('POST', `/urzadzenia/prosby/${nr}/wpusc`, { cyfry }),
    toNieJa: (nr: string) => zapytanie<{ wylogowane: boolean }>('POST', `/urzadzenia/prosby/${nr}/to-nie-ja`),
    wstrzymaj: (id: string) => zapytanie<void>('POST', `/urzadzenia/${id}/wstrzymaj`),
    wznow: (id: string) => zapytanie<void>('POST', `/urzadzenia/${id}/wznow`),
    zaufaj: (id: string, klucz: string) => zapytanie<void>('POST', `/urzadzenia/${id}/zaufaj`, { klucz }),
    odlacz: (id: string) => zapytanie<void>('DELETE', `/urzadzenia/${id}`),
    konto: () => zapytanie<KontoKomputera>('GET', '/urzadzenia/konto'),
    kodKonta: (mail: string, jezyk: string) => tutaj<{ wazny_s: number; nowy_za_s: number }>('POST', '/urzadzenia/konto/kod', { mail, jezyk }),
    wejscie: (kod: string, jezyk: string) => tutaj<{ mail: string }>('POST', '/urzadzenia/konto/wejscie', { kod, jezyk }),
    wyloguj: () => zapytanie<void>('POST', '/urzadzenia/konto/wyloguj'),
    wylogujWszedzie: () => zapytanie<void>('POST', '/urzadzenia/konto/wyloguj-wszedzie'),
    odlaczNaKoncie: (id: string) => zapytanie<void>('POST', `/urzadzenia/konto/${id}/odlacz`),
    // Podpisuje je program na tym komputerze, także gdy okno pokazuje Kamila z innego.
    zmienMail: (nowy: string, jezyk: string) => tutaj<{ wazny_s: number }>('POST', '/urzadzenia/konto/mail', { nowy, jezyk }),
    potwierdzMail: (kod: string, jezyk: string) => tutaj<PoZmianieMaila>('POST', '/urzadzenia/konto/mail/kod', { kod, jezyk }),
    /** `mail`: konto, które człowiek widział. Ten komputer może znać ich kilka. */
    usunKonto: (jezyk: string, mail = '') => tutaj<PoUsunieciuKonta>('POST', '/urzadzenia/konto/usun', { jezyk, mail }),
    odwolajZmiane: () => tutaj<void>('POST', '/urzadzenia/konto/odwolaj'),
    rozstrzygnij: (p: DoUsuniecia, usun: boolean, jezyk: string) => tutaj<PoUsunieciuKonta>('POST', '/urzadzenia/konto/decyzja', { konto: p.konto, od: p.od, usun, jezyk }),
  },
  /** Ta aplikacja jako okno Kamila z innego komputera (urzadzenia/okno_api.py). Konto pyta tu program, bo to on trzyma sesję. */
  okno: {
    stan: () => tutaj<StanOkna>('GET', '/okno'),
    konto: <T>(metoda: 'GET' | 'POST', sciezka: string, cialo?: unknown) => tutaj<T>('POST', '/okno/konto', { metoda, sciezka, cialo }),
    inny: (k: { id: string; nazwa: string }) => tutaj<void>('POST', '/okno/inny', k),
    ten: () => tutaj<void>('POST', '/okno/ten'),
  },
  /** Drugi komputer tej samej osoby (Ustawienia › Urządzenia). Z telefonu: stan, zatrzymanie, odłączenie i „To nadal mój”. */
  drugiKomputer: {
    stan: () => zapytanie<StanDrugiegoKomputera>('GET', '/drugi-komputer'),
    nowyKod: () => zapytanie<{ kod: string; wazny_s: number }>('POST', '/drugi-komputer/kod'),
    toMojLaptop: (cyfry: string, tak: boolean) => zapytanie<void>('POST', '/drugi-komputer/cyfry', { cyfry, tak }),
    pytajZawsze: (tak: boolean) => zapytanie<void>('PUT', '/drugi-komputer/pytaj', { tak }),
    odlaczLaptop: (id: string) => zapytanie<void>('DELETE', `/drugi-komputer/przyjmuje/${id}`),
    nadalMoj: (id: string) => zapytanie<void>('POST', `/drugi-komputer/przyjmuje/${id}/potwierdz`),
    zatrzymaj: (numer?: string) => zapytanie<void>('POST', '/drugi-komputer/zadania/zatrzymaj', { numer: numer ?? null }),
    zacznij: (numer: string) => zapytanie<void>('POST', `/drugi-komputer/zadania/${numer}/zacznij`),
    tresc: (numer: string) => zapytanie<TrescZadania>('GET', `/drugi-komputer/zadania/${numer}`),
    polacz: (kod: string) => zapytanie<ParowanieLaptopa>('POST', '/drugi-komputer/polacz', { kod }),
    cyfryTeSame: (cyfry: string, tak: boolean) => zapytanie<ParowanieLaptopa>('POST', '/drugi-komputer/polacz/cyfry', { cyfry, tak }),
    przerwijLaczenie: () => zapytanie<void>('DELETE', '/drugi-komputer/polacz'),
    odlaczDom: (id: string) => zapytanie<void>('DELETE', `/drugi-komputer/zleca/${id}`),
    zatrzymajZlecone: (numer: string) => zapytanie<void>('POST', `/drugi-komputer/zlecone/${numer}/zatrzymaj`),
  },
  odlaczTelefon: (id: string) => zapytanie<void>('DELETE', `/telefon/${encodeURIComponent(id)}`),
  polaczSlack: (token_bota: string, token_aplikacji: string) => zapytanie<StanSlacka>('POST', '/slack', { token_bota, token_aplikacji }),
  status: (d: ApiAi, konto?: string) => zapytanie<KontoAi>('GET', `/${d}/status${q({ konto })}`),
  /** Jedyne, o co strona OpenKamil może zapytać Kamila na komputerze: czy działa (bez żadnych danych). */
  obecnosc: () => zapytanie<{ dziala: boolean }>('GET', '/obecnosc'),
  konta: () => zapytanie<KontoAi[]>('GET', '/konta'),
  /** Zużycie limitów kont, odświeżone u dostawcy, gdy dane są stare (może potrwać kilka sekund). */
  limity: () => zapytanie<LimitAi[]>('GET', '/limity'),
  /** Konto domyślne u każdego włączonego dostawcy: z tej listy okno bierze dostawców do wyboru (wyłączonych tu nie ma). */
  lista: () => zapytanie<KontoAi[]>('GET', ''),
  komputer: () => zapytanie<KontoZKomputera[]>('GET', '/komputer'),
  uzyjKomputera: (d: ApiAi, konto?: string, etykieta?: string) => zapytanie<KontoAi>('POST', `/${d}/komputer${q({ konto, etykieta })}`),
  /** Programy z modelami, które działają na tym komputerze, i te już dodane. */
  lokalne: () => zapytanie<ProgramLokalny[]>('GET', '/lokalne'),
  dodajLokalny: (serwer: string) => zapytanie<KontoAi>('POST', `/lokalne/${encodeURIComponent(serwer)}`),
  /* Własny serwer: program z modelem na innym komputerze w sieci właściciela. Gdzie indziej serwer odmawia. */
  adresyModeli: () => zapytanie<AdresModelu[]>('GET', '/lokalne/adres'),
  dodajAdresModelu: (adres: string) => zapytanie<KontoAi>('POST', '/lokalne/adres', { adres }),
  usunAdresModelu: (serwer: string) => zapytanie<KontoAi>('DELETE', `/lokalne/adres/${encodeURIComponent(serwer)}`),
  start: (d: ApiAi, konto?: string, etykieta?: string, opcje?: OpcjeStartu) =>
    zapytanie<StartLogowania>('POST', `/${d}/logowanie${q({ konto, etykieta, przegladarka: opcje?.przegladarka, metoda: opcje?.metoda })}`),
  kod: (d: ApiAi, kod: string, konto?: string) => zapytanie<KontoAi>('POST', `/${d}/kod${q({ konto })}`, { kod }),
  anuluj: (d: ApiAi, konto?: string) => zapytanie<void>('DELETE', `/${d}/logowanie${q({ konto })}`),
  wyloguj: (d: ApiAi, konto?: string, usun?: boolean) => zapytanie<KontoAi>('DELETE', `/${d}${q({ konto, usun })}`),
  /** Zespół: kto pisze do Kamila w Slacku i link „Zaproś zespół” (kolega podłącza własne konto AI). */
  zespol: () => zapytanie<StanZespolu>('GET', '/zespol'),
  ludzieZespolu: () => zapytanie<OsobaDoZaproszenia[]>('GET', '/zespol/ludzie'),
  /** Kamil pisze do tych osób prywatnie na Slacku wiadomość z przyciskiem „Połącz swoje AI”. */
  zaprosZespol: (osoby: string[]) => zapytanie<WynikZaproszenia>('POST', '/zespol/zapros', { osoby }),
  /** Co Kamil tego komputera oddaje Kamilom innych osób z firmy i na jakich zasadach. */
  wspolne: () => zapytanie<StanPuli>('GET', '/wspolne'),
  zapiszWspolne: (u: UstawieniaPuli) => zapytanie<StanPuli>('PUT', '/wspolne', u),
  podgladWspolnych: (szukaj?: string) => zapytanie<RzeczWPuli[]>('GET', `/wspolne/podglad${q({ szukaj })}`),
  wykluczZWspolnych: (id: string, wyklucz = true) => zapytanie<StanPuli>('POST', '/wspolne/wyklucz', { id, wyklucz }),
  dziennikWspolnych: () => zapytanie<WpisDziennikaPuli[]>('GET', '/wspolne/dziennik'),
  bazy: () => zapytanie<BazaDanych[]>('GET', '/bazy'),
  dodajBaze: (b: NowaBazaDanych) => zapytanie<BazaDanych>('POST', '/bazy', b),
  /** Próba połączenia przed zapisaniem (nic nie zapisuje). */
  sprawdzNowaBaze: (b: NowaBazaDanych) => zapytanie<SprawdzenieBazy>('POST', '/bazy/sprawdz', b),
  sprawdzBaze: (id: string) => zapytanie<SprawdzenieBazy>('POST', `/bazy/${encodeURIComponent(id)}/sprawdz`),
  zmienBaze: (id: string, z: ZmianaBazyDanych) => zapytanie<BazaDanych>('PATCH', `/bazy/${encodeURIComponent(id)}`, z),
  usunBaze: (id: string) => zapytanie<void>('DELETE', `/bazy/${encodeURIComponent(id)}`),
  obsidian: () => zapytanie<StanObsidian>('GET', '/wiedza/obsidian'),
  ustawObsidian: (folder: string, zespol: boolean) => zapytanie<StanObsidian>('PUT', '/wiedza/obsidian', { folder, zespol }),
  odlaczObsidian: () => zapytanie<void>('DELETE', '/wiedza/obsidian'),
  uslugiWiedzy: () => zapytanie<StanUslugiWiedzy[]>('GET', '/wiedza/uslugi'),
  polaczUsluge: (id: IdUslugiWiedzy) => zapytanie<{ adres: string }>('POST', `/wiedza/uslugi/${id}/polacz`),
  ustawUsluge: (id: IdUslugiWiedzy, zespol: boolean) => zapytanie<StanUslugiWiedzy[]>('PUT', `/wiedza/uslugi/${id}`, { zespol }),
  odlaczUsluge: (id: IdUslugiWiedzy) => zapytanie<void>('DELETE', `/wiedza/uslugi/${id}`),
  /** Co się rozłączyło (komunikatory, poczta, aplikacje, konto AI) i próba naprawy bez człowieka. */
  naprawy: () => zapytanie<Rozlaczone[]>('GET', '/naprawy'),
  sprobujNaprawic: (cel: string) => zapytanie<{ dziala: boolean; tekst: string | null }>('POST', '/naprawy', { cel }),
  /** Czy pokazać przy liście zadań, co przepadło przy wyłączonym komputerze (SerwerPodReka.tsx). */
  podpowiedzSerwera: () => zapytanie<PodpowiedzSerweraApi>('GET', '/podpowiedz-serwera'),
  zapiszPodpowiedzSerwera: (co: 'pokazana' | 'nie_pokazuj' | 'pokazuj') => zapytanie<void>('POST', '/podpowiedz-serwera', { co }),
  aplikacje: () => zapytanie<StanAplikacji>('GET', '/aplikacje'),
  dodajAplikacje: (n: NowaAplikacja) => zapytanie<{ aplikacja: PodlaczonaAplikacja; tekst: string; zaloguj: boolean }>('POST', '/aplikacje', n),
  zalogujAplikacje: (id: string, dlaInnej = false) => zapytanie<{ adres: string }>('POST', `/aplikacje/${encodeURIComponent(id)}/zaloguj`, { dla_innej_osoby: dlaInnej }),
  /** Serwer: z czym dostawca odesłał przeglądarkę po zalogowaniu (powrotLogowania.ts). */
  dokonczLogowanie: (p: PowrotLogowania) => zapytanie<{ nazwa: string }>('POST', '/aplikacje/powrot', p),
  testujAplikacje: (id: string) => zapytanie<{ aplikacja: PodlaczonaAplikacja; ok: boolean; tekst: string }>('POST', `/aplikacje/${encodeURIComponent(id)}/testuj`),
  kluczAplikacji: (id: string, klucz: string, dlaInnej = false) => zapytanie<{ aplikacja: PodlaczonaAplikacja; ok: boolean; tekst: string }>('PUT', `/aplikacje/${encodeURIComponent(id)}/klucz`, { klucz, dla_innej_osoby: dlaInnej }),
  ustawAplikacje: (id: string, u: { zespol?: boolean; nazwa?: string; wlaczona?: boolean }) => zapytanie<PodlaczonaAplikacja>('PUT', `/aplikacje/${encodeURIComponent(id)}`, u),
  odlaczAplikacje: (id: string) => zapytanie<void>('DELETE', `/aplikacje/${encodeURIComponent(id)}`),
  /** „To ja”: osoba przy komputerze wskazuje swoje konto Slack, gdy Slack tego nie wie. */
  toJa: (zespol: string, osoba: string) => zapytanie<StanZespolu>('POST', '/zespol/wlasciciel', { kanal: 'slack', zespol, osoba }),
  /** „Na co Kamil ma zgodę”: zgody stałe, „Cofnij” (od razu wraca karta) i dziennik tego, co poszło bez pytania. */
  zgody: (cofniete = false) => zapytanie<StanZgod>('GET', `/zgody${q({ cofniete })}`),
  swoboda: () => zapytanie<SwobodaKamila>('GET', '/zgody/swoboda'),
  zapiszSwobode: (s: SwobodaKamila) => zapytanie<SwobodaKamila & { czekaja?: CzekajacaWysylka[] }>('PUT', '/zgody/swoboda', s),
  cofnijZgode: (id: number) => zapytanie<ZgodaStala & { czekaja?: CzekajacaWysylka[] }>('POST', `/zgody/${id}/cofnij`),
  dziennikZgod: (dni = 30) => zapytanie<WpisBezPytania[]>('GET', `/zgody/dziennik${q({ dni: String(dni) })}`),
  /** „Poczta”: skrzynki IMAP/SMTP. Dodanie najpierw loguje się na serwer; złe hasło wraca jako błąd. */
  poczta: () => zapytanie<SkrzynkaPoczty[]>('GET', '/poczta'),
  dodajSkrzynke: (s: NowaSkrzynka) => zapytanie<SkrzynkaPoczty>('POST', '/poczta', s),
  stanSkrzynki: (id: string) => zapytanie<StanSkrzynki>('GET', `/poczta/${encodeURIComponent(id)}/stan`),
  /** Podpis i nazwa w „Od” bez ponownego logowania; pusty tekst usuwa. */
  zmienSkrzynke: (id: string, zmiana: { podpis?: string; nazwa?: string; domyslna?: true }) => zapytanie<SkrzynkaPoczty>('PATCH', `/poczta/${encodeURIComponent(id)}`, zmiana),
  /** Podpis, który powtarza się pod wysłanymi mailami; pusty, gdy go nie ma. Niczego nie zapisuje. */
  znajdzPodpis: (id: string) => zapytanie<{ podpis: string }>('GET', `/poczta/${encodeURIComponent(id)}/podpis`),
  usunSkrzynke: (id: string) => zapytanie<{ ok: boolean }>('DELETE', `/poczta/${encodeURIComponent(id)}`),
  /** E-mail jako droga do Kamila: stan, skrzynka Kamila, ustawienia, wyłączenie. */
  email: () => zapytanie<StanEmail>('GET', '/email'),
  emailSkrzynka: (s: NowaSkrzynka) => zapytanie<StanEmail>('POST', '/email/skrzynka', s),
  emailZapisz: (u: UstawieniaEmail) => zapytanie<StanEmail>('PUT', '/email', u),
  emailWylacz: () => zapytanie<StanEmail>('POST', '/email/wylacz'),
  emailUsunSkrzynke: () => zapytanie<StanEmail>('DELETE', '/email/skrzynka'),
  /** Poczta w przeglądarce Kamila: logowanie jak zwykle (kod z telefonu, passkey), bez hasła do aplikacji. */
  pocztaWPrzegladarce: () => zapytanie<{ dostepna: boolean; zalogowane: PocztaWPrzegladarce[] }>('GET', '/poczta/przegladarka'),
  zalogujPoczteWPrzegladarce: (u: UslugaPoczty, zadanie = '', rozmowa = '') =>
    zapytanie<{ zalogowana?: PocztaWPrzegladarce | null; prosba?: ProsbaApi | null }>('POST', `/poczta/przegladarka/${u}`, { zadanie, rozmowa }),
  zapomnijPoczteWPrzegladarce: (u: UslugaPoczty) => zapytanie<{ ok: boolean }>('DELETE', `/poczta/przegladarka/${u}`),
  /** „Pokaż Kamilowi”: człowiek robi zadanie w przeglądarce Kamila, a `polecenie` zaczyna rozmowę, w której Kamil się go uczy. */
  zacznijPokaz: (adres: string) => zapytanie<{ id: string }>('POST', '/pokaz', { adres }),
  stronaPokazu: (id: string, adres: string) => zapytanie<{ ok: boolean }>('POST', `/pokaz/${id}/strona`, { adres }),
  obrazPokazu: (id: string, mam: string) => zapytanie<Klatka>('POST', `/pokaz/${id}/obraz`, { mam }),
  ruchPokazu: (id: string, nr: number, ruch: Ruch) => zapytanie<{ ok: boolean }>('POST', `/pokaz/${id}/ruch`, { nr, ruch }),
  koniecPokazu: (id: string, stan: 'zrobione' | 'anulowane') => zapytanie<{ pusty: boolean; polecenie: string | null }>('POST', `/pokaz/${id}/koniec`, { stan }),
  pocztaOauth: () => zapytanie<Record<LogowaniePoczty, boolean>>('GET', '/poczta/oauth'),
  polaczPoczte: (d: LogowaniePoczty, nazwa: string) => zapytanie<{ adres: string }>('POST', `/poczta/oauth/${d}`, { nazwa }),
  /** Kalendarz z adresu iCal: na serwerze zamiast programu Kalendarz z Maca (tam `dostepny` jest false). */
  kalendarze: () => zapytanie<{ dostepny: boolean; kalendarze: KalendarzOsoby[] }>('GET', '/kalendarz'),
  podlaczKalendarz: (adres: string) => zapytanie<KalendarzOsoby>('POST', '/kalendarz', { adres, strefa: Intl.DateTimeFormat().resolvedOptions().timeZone ?? '' }),
  odlaczKalendarz: (id: string) => zapytanie<{ ok: boolean }>('DELETE', `/kalendarz/${encodeURIComponent(id)}`),
  /** Pamięć Kamila (tylko w oknie aplikacji): każda zmiana da się cofnąć, poza „Usuń na zawsze”. */
  pamiec: (zapomniane = false) => zapytanie<StanPamieci>('GET', `/pamiec${q({ zapomniane })}`),
  dodajFakt: (tekst: string, zakres: 'osoba' | 'zespol' = 'osoba', rodzaj: 'fakt' | 'preferencja' | 'ustalenie' = 'fakt') =>
    zapytanie<FaktApi>('POST', '/pamiec/fakty', { tekst, zakres, rodzaj }),
  poprawFakt: (id: number, tekst: string) => zapytanie<Wynik>('POST', `/pamiec/fakty/${id}`, { tekst }),
  zapomnijFakt: (id: number) => zapytanie<Wynik>('POST', `/pamiec/fakty/${id}/zapomnij`),
  cofnijFakt: (id: number) => zapytanie<Wynik>('POST', `/pamiec/fakty/${id}/cofnij`),
  przeniesFakt: (id: number, zakres: 'osoba' | 'zespol') => zapytanie<Wynik>('POST', `/pamiec/fakty/${id}/zakres`, { zakres }),
  zrobione: (id: number, zrobione: boolean) => zapytanie<Wynik>('POST', `/pamiec/fakty/${id}/zrobione`, { zrobione }),
  przypnijFakt: (id: number, przypiety: boolean) => zapytanie<Wynik>('POST', `/pamiec/fakty/${id}/przypnij`, { przypiety }),
  historiaFaktu: (id: number) => zapytanie<HistoriaFaktu>('GET', `/pamiec/fakty/${id}/historia`),
  usunFakt: (id: number) => zapytanie<void>('DELETE', `/pamiec/fakty/${id}`),
  umiejetnosci: () => zapytanie<{ umiejetnosci: UmiejetnoscApi[] }>('GET', '/umiejetnosci').then((o) => o.umiejetnosci),
  zapiszUmiejetnosc: (u: ZapisUmiejetnosci) => zapytanie<Wynik & { id: number }>('POST', '/umiejetnosci', u),
  listy: () => zapytanie<SpisList>('GET', '/listy'),
  wierszeListy: (id: number, w: WidokListy, ile: number) => zapytanie<WierszeListy>('GET', `/listy/${id}${q({ ...w, ile: String(ile) })}`),
  adresExcelaListy: (id: number, w: WidokListy) => `${bazaApi()}/listy/${id}/excel${q(w)}`,
  /** Ten sam Excel w panelu serwera, gdzie zwykły adres pliku nie działa. */
  excelListy: (id: number, w: WidokListy) => zapytanie<{ nazwa: string; base64: string }>('GET', `/listy/${id}/plik${q(w)}`),
  zapiszWiersz: (id: number, z: { nr?: number; pola: Record<string, PoleListy>; bylo?: Record<string, PoleListy> }) => zapytanie<ZmianaListy>('POST', `/listy/${id}/wiersz`, z),
  usunWiersz: (id: number, nr: number) => zapytanie<ZmianaListy>('POST', `/listy/${id}/wiersz/usun`, { nr }),
  usunListe: (id: number) => zapytanie<ZmianaListy>('POST', `/listy/${id}/usun`),
  przywrocListe: (id: number) => zapytanie<ListaApi>('POST', `/listy/${id}/przywroc`),
  cofnijZmianeListy: (id: number, zmiana: number) => zapytanie<ZmianaListy>('POST', `/listy/${id}/cofnij`, { zmiana }),

  panele: () => zapytanie<SpisPaneli>('GET', '/panele'),
  panel: (id: number, w: WyborPanelu) => zapytanie<ObrazPanelu>('GET', `/panele/${id}${wyborPanelu(w)}`),
  /** Czyta wszystko od nowa, także bazy przed ich porą. */
  odswiezPanel: (id: number, w: WyborPanelu) => zapytanie<ObrazPanelu>('POST', `/panele/${id}/odswiez${wyborPanelu(w)}`),
  raportPanelu: (id: number, rodzaj: 'pdf' | 'obraz', w: WyborPanelu) => zapytanie<{ nazwa: string; base64: string }>('GET', `/panele/${id}/raport${wyborPanelu(w, { rodzaj })}`),
  usunPanel: (id: number) => zapytanie<PanelApi>('POST', `/panele/${id}/usun`),
  przywrocPanel: (id: number) => zapytanie<PanelApi>('POST', `/panele/${id}/przywroc`),
  /** `zmieniono`: stan, który człowiek ma przed oczami; nowszego nie cofamy. */
  cofnijPanel: (id: number, zmieniono: string) => zapytanie<PanelApi>('POST', `/panele/${id}/cofnij`, { zmieniono }),

  /** `dzis`: dzień u człowieka, od niego liczy się „po terminie”. */
  klienci: (dzis: string) => zapytanie<KlientApi[]>('GET', `/klienci?dzis=${dzis}`),
  klient: (nazwa: string, dzis: string) => zapytanie<KartaKlientaApi>('GET', `/klienci/karta?${new URLSearchParams({ nazwa, dzis })}`),

  /** cofnij: znak dla „Cofnij” (ważny godzinę). */
  usunUmiejetnosc: (id: number) => zapytanie<Wynik & { cofnij: string | null }>('DELETE', `/umiejetnosci/${id}`),
  przywrocUmiejetnosc: (znak: string) => zapytanie<Wynik>('POST', '/umiejetnosci/przywroc', { znak }),
  /** Paczka .zip (SKILL.md i pliki) albo sam .md. Zajęta nazwa: BladApi z kodem 409, ponów z `zastap`. */
  importUmiejetnosci: (nazwa_pliku: string, dane: string, zakres: 'osoba' | 'zespol', zastap = false) =>
    zapytanie<Wynik & { id: number }>('POST', '/umiejetnosci/import', { nazwa_pliku, dane, zakres, zastap }),
  adresPaczki: (id: number) => `${bazaApi()}/umiejetnosci/${id}/eksport`,
  adresPlikuUmiejetnosci: (id: number, sciezka: string) => `${bazaApi()}/umiejetnosci/${id}/plik${q({ sciezka })}`,
  gotoweUmiejetnosci: () => zapytanie<{ gotowe: GotowaUmiejetnosc[] }>('GET', '/umiejetnosci/gotowe').then((o) => o.gotowe),
  przelaczGotowa: (klucz: string, wlaczona: boolean) => zapytanie<unknown>('POST', `/umiejetnosci/gotowe/${encodeURIComponent(klucz)}`, { wlaczona }),
  przelaczUmiejetnosc: (id: number, wlaczona: boolean) => zapytanie<Wynik>('POST', `/umiejetnosci/${id}/wlaczona`, { wlaczona }),
  gotowiSpecjalisci: () => zapytanie<{ specjalisci: GotowySpecjalista[]; poczta: boolean }>('GET', '/specjalisci/gotowi'),
  /** Kto prowadzi rozmowę z okna: nazwa specjalisty albo null, gdy zwykły Kamil. */
  ktoProwadzi: (rozmowa: string) => zapytanie<{ nazwa: string | null }>('GET', `/specjalisci/prowadzi${q({ rozmowa })}`),
  wlaczSpecjaliste: (klucz: string) => zapytanie<GotowySpecjalista>('POST', `/specjalisci/gotowi/${encodeURIComponent(klucz)}`),
  wylaczSpecjaliste: (klucz: string) => zapytanie<GotowySpecjalista>('DELETE', `/specjalisci/gotowi/${encodeURIComponent(klucz)}`),
  historiaProcedury: (nazwa: string, id: number) => zapytanie<WersjaProcedury[]>('GET', `/pamiec/procedury/historia${q({ nazwa, id: String(id) })}`),
  przywrocProcedure: (nazwa: string, wersja: number, id: number) => zapytanie<Wynik>('POST', '/pamiec/procedury/przywroc', { nazwa, wersja, id }),
  firma: (szukaj?: string) => zapytanie<StanFirmy>('GET', `/firma${q({ szukaj })}`),
  zmienFirme: (zmiany: Record<string, string | null>) => zapytanie<StanFirmy>('POST', '/firma', { zmiany }),
  cofnijFirme: (klucz: string) => zapytanie<StanFirmy>('POST', '/firma/cofnij', { klucz }),
  historiaFirmy: (klucz?: string) => zapytanie<ZmianaFirmy[]>('GET', `/firma/historia${q({ klucz })}`),
  wgrajCennik: (nazwa: string, dane: string) => zapytanie<WynikImportu>('POST', '/firma/cennik', { nazwa, dane }),
  cofnijCennik: () => zapytanie<Wynik>('POST', '/firma/cennik/cofnij'),
  przywrocCennik: (id: number) => zapytanie<Wynik>('POST', `/firma/cennik/${id}/przywroc`),
  usunCennik: (id: number) => zapytanie<void>('DELETE', `/firma/cennik/${id}`),
  eksportPamieci: () => zapytanie<EksportMd>('GET', '/pamiec/pliki'),
  wczytajPlikiMd: (pliki: { nazwa: string; dane: string }[]) => zapytanie<WynikImportuMd>('POST', '/pamiec/pliki', { pliki }),
  cofnijPlikiMd: (kroki: KrokImportuMd[]) => zapytanie<Wynik>('POST', '/pamiec/pliki/cofnij', { kroki }),
  kopiaPamieci: () => zapytanie<StanKopii>('GET', '/pamiec/kopia'),
  wczytajKopie: () => zapytanie<WynikImportuMd>('POST', '/pamiec/kopia/wczytaj'),
  zostawKopieKamila: () => zapytanie<StanKopii>('POST', '/pamiec/kopia/odswiez'),
  /** „Zaplanowane”: rutyny tego Kamila (ze Slacka, Teams i z aplikacji). Zmiana przez POST, bo bramka nie zna PATCH. */
  rutyny: () => zapytanie<RutynaApi[]>('GET', '/rutyny'),
  nowaRutyna: (r: NowaRutynaApi) => zapytanie<RutynaApi>('POST', '/rutyny', r),
  /** Co da się włączyć na tym komputerze, np. zadanie przed spotkaniami (Kalendarz na Macu). */
  mozliwosciRutyn: () => zapytanie<{ przed_spotkaniem: boolean }>('GET', '/rutyny/mozliwosci'),
  kanalyRutyn: () => zapytanie<KanalRutynyApi[]>('GET', '/rutyny/kanaly'),
  wstrzymajRutyne: (id: number) => zapytanie<RutynaApi>('POST', `/rutyny/${id}/wstrzymaj`),
  wznowRutyne: (id: number) => zapytanie<RutynaApi>('POST', `/rutyny/${id}/wznow`),
  /** Zatwierdzona wiadomość (`program: 'wysylka'`) nie czeka na swoją porę. */
  wyslijTeraz: (id: number) => zapytanie<RutynaApi>('POST', `/rutyny/${id}/wyslij-teraz`),
  zmienRutyne: (id: number, z: ZmianaRutynyApi) => zapytanie<RutynaApi>('POST', `/rutyny/${id}/zmien`, z),
  /** Plik do każdego uruchomienia stałego zadania; ta sama nazwa podmienia poprzedni. */
  dodajPlikRutyny: (id: number, plik: File) => zapytanie<RutynaApi>('POST', `/rutyny/${id}/pliki${q({ nazwa: plik.name })}`, plik),
  usunPlikRutyny: (id: number, nazwa: string) => zapytanie<RutynaApi>('POST', `/rutyny/${id}/pliki/usun${q({ nazwa })}`),
  /** „Uruchom teraz”: kopia pliku stałego zadania w rozmowie, w której Kamil je zaraz zrobi. */
  plikRutynyDoZlecenia: (zlecenie: string, id: string, nazwa: string) => zapytanie<{ nazwa: string; rozmiar: number; klucz?: string | null }>('POST', `/rutyny/${encodeURIComponent(id)}/pliki/do-zlecenia${q({ nazwa, zlecenie })}`),
  odpowiedziOsob: (id: number, runda?: number) => zapytanie<OdpowiedziOsob>('GET', `/rutyny/${id}/odpowiedzi${q({ runda: runda === undefined ? undefined : String(runda) })}`),
  /** Podsumowanie od razu, z tego, co już jest. */
  zakonczPytanie: (id: number) => zapytanie<OdpowiedziOsob>('POST', `/rutyny/${id}/odpowiedzi/zakoncz`),
  /** Komu Kamil przypomina o terminach z listy i do kogo wiadomość nie doszła. */
  przypominanie: (id: number) => zapytanie<PrzypominanieZListy>('GET', `/rutyny/${id}/przypominanie`),
  /** wycofane: ile kart tego zadania czekało na zgodę i zniknęło razem z nim. cofnij: znak dla „Cofnij” (ważny godzinę), null przy zadaniach programu. */
  usunRutyne: (id: number) => zapytanie<{ ok: boolean; wycofane: number; cofnij: string | null }>('DELETE', `/rutyny/${id}`),
  przywrocRutyne: (znak: string) => zapytanie<RutynaApi & { pyta_od_nowa: boolean }>('POST', '/rutyny/przywroc', { znak }),
  /** Kopia jest wstrzymana i bez zgody poprzedniczki. */
  kopiaRutyny: (id: number) => zapytanie<RutynaApi>('POST', `/rutyny/${id}/kopia`),
  /** Wyniki i przypomnienia „W aplikacji”, które czekają na pokazanie (przeżywają restart). */
  wiadomosciRutyn: () => zapytanie<WiadomoscRutynyApi[]>('GET', '/rutyny/wiadomosci'),
  odebraneRutyn: (ids: number[]) => zapytanie<{ ok: boolean }>('POST', '/rutyny/wiadomosci/odebrane', { ids }),
  /** Rozmowy z listy, zapisane w bazie Kamila: te same w oknie aplikacji i na telefonie (app/synchronizacjaRozmow.ts). */
  spisRozmow: (stan: string, ile: number, epoka: string, widziane: string) =>
    zapytanie<SpisRozmow>('GET', `/rozmowy/spis?${new URLSearchParams({ stan, ile: String(ile), epoka, widziane })}`),
  /** Odpowiada, gdy zmieni się któraś rozmowa (inny `nr`), a bez zmian po 25 s. Tylko okno na tym komputerze. */
  czekajNaRozmowy: (nr: string) => zapytanie<{ nr: string }>('GET', `/rozmowy/czekaj?od=${encodeURIComponent(nr)}`),
  trescRozmow: (ids: string[]) => zapytanie<TrescRozmow>('GET', `/rozmowy/tresc?${ids.map((id) => `id=${encodeURIComponent(id)}`).join('&')}`),
  zapiszRozmowy: (rozmowy: RozmowaDoZapisu[], epoka?: string) => zapytanie<WynikZapisuRozmow>('POST', '/rozmowy', { rozmowy, epoka }),
  usunRozmowe: (id: string) => zapytanie<{ ok: boolean }>('DELETE', `/rozmowy/${encodeURIComponent(id)}`),
  /** Ustawienia › Konto: profil osoby zapisany na tym komputerze. */
  konto: () => zapytanie<KontoApi>('GET', '/dane/konto'),
  zapiszKonto: (k: Partial<KontoApi>) => zapytanie<KontoApi>('PUT', '/dane/konto', k),
  /** Wylogowuje konta AI na tym komputerze; pamięć i rozmowy zostają. */
  wylogujNaKomputerze: () => zapytanie<{ konta_ai: number; nie_udalo_sie: string[] }>('POST', '/dane/wyloguj'),
  /** Usuwa dane tej osoby (prywatną pamięć, rozmowy, zlecenia, konta, sejf). Wiedza zespołu zostaje. */
  usunMojeDane: () => zapytanie<{ nie_udalo_sie: string[] }>('POST', '/dane/usun-moje', { potwierdzam: true }),
};
export type KontoApi = { imie: string; email: string; firma: string };
