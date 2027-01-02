/*
 * Telefon jako pilot do Kamila na komputerze w domu.
 *
 * Parowanie: aplikacja OpenKamil na komputerze pokazuje kod QR z adresem tej strony i `#para=<pokój>.<urządzenie>.<klucz>`.
 * Część po # nie trafia na żaden serwer. Strona zapisuje parę w pamięci przeglądarki telefonu i czyści adres.
 *
 * Rozmowa: telefon łączy się z przekaźnikiem w UE (WebSocket, ten sam pokój co komputer). Każda wiadomość jest szyfrowana
 * AES-GCM kluczem z kodu QR, z danymi powiązanymi `openkamil|pokój|urządzenie|kierunek`, tak samo jak w
 * src/openkamil/telefon.py. Przekaźnik widzi tylko szyfrogram. Gdy komputer śpi, zlecenie czeka w przekaźniku,
 * a wynik wraca, kiedy komputer się obudzi (także po ponownym otwarciu strony na telefonie).
 *
 * Połączenie musi przetrwać kartę uśpioną w tle, zmianę sieci i uśpiony komputer. Telefon co STAN_CO_MS pyta przekaźnik
 * o stan i czeka na odpowiedź ODPOWIEDZ_MS; cisza oznacza martwe połączenie (przeglądarka często jeszcze o tym nie wie),
 * więc łączy się od nowa. To samo robi od razu po powrocie karty na wierzch, po odzyskaniu sieci i po powrocie strony
 * z pamięci przeglądarki. Zlecenia bez potwierdzenia od komputera wysyła jeszcze raz (komputer odrzuca powtórzone id).
 */
import { ustawDrogeTelefonu, wAplikacji, type ApiAi, type CzyjeSlowa, type OdpowiedzSerwera, type PlikNaDysku, type RozstrzygniecieSzkicu, type SzkicApi, type WynikZlecenia } from './apiAi';
import { T, jezyk } from '../i18n';
import { ZerwanePolaczenie, odpowiedzOkna, type JakiObraz, type Klatka, type Ruch } from '../app/przejecieZdalnie';
import type { KanalLogowania, StanLogowania } from '../app/logowanieZdalnie';
import { Nasluch, ODNOW_CO_MS, type PiszeTeraz, type ZmianaRozmowy } from './naZywo';
import type { MostTutaj } from '../app/zalogujTutaj';
import { innyKomputer, mostAplikacji } from './gdzie';
import { schowaj, wyjmij, zmienKomputer } from './pamiecKomputera';
import { naIos, trzymacPareWAdresie } from './telefonEkran';
import { KAWALEK, MAKS_CIALO, b64, czyOdlaczony, kawalki, odpowiedzSerwera, odszyfruj, postepZWiadomosci, procent, szyfruj, typPliku, wynikZWiadomosci, zB64, zlecenieWLimicie, type PostepZlecenia } from './telefonProtokol';
import { urzadzenie } from './telefonPwa';
import {
  coZLinkiem,
  CZEKAJ_NA_PRZYJECIE_MS,
  dopiszOdlaczona,
  etapBezPotwierdzenia,
  idPary,
  nastepnaPrzerwa,
  ODPOWIEDZ_MS,
  PIERWSZA_PRZERWA_MS,
  poZamknieciu,
  STAN_CO_MS,
  type EtapZlecenia,
  type Komputer,
  type Siec,
} from './telefonStan';

export { TEKST_ETAPU, type EtapZlecenia } from './telefonStan';
export { tekstPostepu, type PostepZlecenia } from './telefonProtokol';

/** Przekaźnik w UE (Cloudflare, Durable Objects). Ten sam adres co `przekaznik_url` w config.py. */
export const PRZEKAZNIK = 'wss://openkamil.com/przekaznik';

type Para = { pokoj: string; urz: string; klucz: string; dodano: number };
const KLUCZ_PARY = 'ok-telefon-para';
const KLUCZ_CZEKA = 'ok-telefon-czeka';
const KLUCZ_WYNIKI = 'ok-telefon-wyniki';
const KLUCZ_ODLACZONE = 'ok-telefon-odlaczone';
/** Najnowsze rozmowy zapamiętane na telefonie, żeby były od razu po otwarciu i bez połączenia. */
export const KLUCZ_ZLECEN_TELEFONU = 'ok-telefon-zlecenia';
/** Komputer odłączył ten telefon (podpisana wiadomość `odlaczony`): ekran „Zeskanuj nowy kod QR” zamiast startu strony. */
const KLUCZ_ODLACZONY_NA_KOMPUTERZE = 'ok-telefon-odlaczony-na-komputerze';
/** Para, której dostęp jest wstrzymany. Komputer mówi o tym najwyżej raz na 10 s, więc po szybkim ponownym otwarciu
 *  milczałby, a ekran wyglądałby na działający. Kasuje ją dopiero `pong`. */
const KLUCZ_WSTRZYMANY = 'ok-telefon-wstrzymany';

/** Co tyle cykli stanu pytamy też sam komputer (odpowiedź mówi, czy konto AI jest nadal zalogowane). */
const PING_CO_CYKLI = 9;
/** Zlecenie bez potwierdzenia wysyłamy znowu najwcześniej po tylu milisekundach. */
const PONOW_ZLECENIE_MS = 10_000;

/* ---------- para (pamięć przeglądarki telefonu) ---------- */

function czytaj<T>(klucz: string, zapas: T): T {
  try {
    const v = localStorage.getItem(klucz);
    return v ? (JSON.parse(v) as T) : zapas;
  } catch {
    return zapas;
  }
}
function zapisz(klucz: string, v: unknown) {
  try {
    localStorage.setItem(klucz, JSON.stringify(v));
  } catch {
    /* pamięć zablokowana albo pełna */
  }
}

function paraZLinku(): Para | null {
  const m = location.hash.match(/^#para=([0-9a-f]{32})\.([0-9a-f]{16})\.([A-Za-z0-9_-]{43})$/);
  return m && { pokoj: m[1], urz: m[2], klucz: m[3], dodano: Date.now() };
}
const oLinku = (nowa: Para) =>
  coZLinkiem(nowa, { mam: czytaj<Para | null>(KLUCZ_PARY, null), odlaczone: czytaj<string[]>(KLUCZ_ODLACZONE, []), ikonaIos: naIos(urzadzenie()) && urzadzenie().zEkranu });
/** Link `#para=…` przełączyłby ten sparowany telefon na inny komputer: najpierw pytanie (konto/ZmianaZLinku.tsx). */
export function innyKomputerWLinku(): boolean {
  const p = paraZLinku();
  return !!p && oLinku(p) === 'pytaj';
}

/** Czyta `#para=…` z adresu (link z kodu QR), zapisuje parę i usuwa ją z paska adresu (w Safari na iPhonie zostawia,
 *  bo ikona na ekranie początkowym ma osobną pamięć i bierze parę z adresu, zob. telefonEkran.ts). Zwraca, czy coś przyjął. */
export function przyjmijParowanie(): boolean {
  const nowa = paraZLinku();
  if (!nowa) return false;
  if (oLinku(nowa) === 'stary') {
    // Ten telefon ją odłączył albo zmienił komputer: stary adres (pasek Safari, ikona z ekranu) nie łączy jej z powrotem.
    // Nowy kod QR ma nową parę.
    history.replaceState(null, '', location.pathname + location.search);
    return false;
  }
  try {
    zapiszPare(nowa);
  } catch {
    return false; // brakuje pamięci na odłożenie niewysłanych wiadomości: telefon zostaje przy tamtym komputerze
  }
  if (!trzymacPareWAdresie(urzadzenie())) history.replaceState(null, '', location.pathname + location.search);
  return true;
}

function zapiszPare(nowa: Para) {
  const stara = czytaj<Para | null>(KLUCZ_PARY, null);
  if (stara && (stara.pokoj !== nowa.pokoj || stara.urz !== nowa.urz)) {
    // Inny komputer to inne rozmowy: tamte nie trafiają na ten. To, czego tamten jeszcze nie dostał, czeka na powrót do niego.
    if (stara.pokoj !== nowa.pokoj) zmienKomputer(localStorage, KLUCZ_ZLECEN_TELEFONU, stara.pokoj, nowa.pokoj);
    localStorage.removeItem(KLUCZ_CZEKA);
    localStorage.removeItem(KLUCZ_WYNIKI);
  }
  zapisz(KLUCZ_PARY, nowa);
  localStorage.removeItem(KLUCZ_ODLACZONY_NA_KOMPUTERZE);
}

/** Dostęp od komputera, który nas wpuścił kodem albo cyframi (noweUrzadzenie.ts). Od teraz to zwykła para. */
export function zapiszDostep(d: { pokoj: string; urz: string; klucz: string }) {
  zapiszPare({ pokoj: d.pokoj, urz: d.urz, klucz: d.klucz, dodano: Date.now() });
}

/** To samo w oknie: rozmowy tamtego komputera wracają na miejsce razem z nowym dostępem. */
export function zapiszDostepOkna(d: { pokoj: string; urz: string; klucz: string }, komputer: string) {
  wyjmij(localStorage, KLUCZE_ROZMOW, komputer);
  zapisz(KLUCZ_PARY, { pokoj: d.pokoj, urz: d.urz, klucz: d.klucz, dodano: Date.now() } satisfies Para);
  localStorage.removeItem(KLUCZ_ODLACZONY_NA_KOMPUTERZE);
}

export const para = () => czytaj<Para | null>(KLUCZ_PARY, null);
function wstrzymanaPara(): boolean {
  const p = para();
  return !!p && czytaj<string | null>(KLUCZ_WSTRZYMANY, null) === idPary(p);
}

/** Ta strona jest pilotem sparowanym z Kamilem na komputerze (a nie oknem samej aplikacji). */
export const pilotAktywny = () => !wAplikacji() && para() !== null;

/** Rozmowy z tamtym komputerem i to, czego jeszcze nie dostał. Znikają z oczu razem z połączeniem i wracają razem z nim. */
export const KLUCZE_ROZMOW = [KLUCZ_CZEKA, KLUCZ_WYNIKI, KLUCZ_ZLECEN_TELEFONU];

/** Zapomina parę na tym telefonie. Na komputerze telefon odłącza się osobno (Połącz telefon › Odłącz). */
export function zapomnijParowanie() {
  const stara = para();
  if (stara) zapisz(KLUCZ_ODLACZONE, dopiszOdlaczona(czytaj<string[]>(KLUCZ_ODLACZONE, []), idPary(stara)));
  history.replaceState(null, '', location.pathname + location.search);
  pilot.zamknij();
  // Okno wraca do tego samego komputera po nowych cyfrach, więc niewysłane wiadomości czekają.
  localStorage.removeItem(KLUCZ_PARY);
  if (!innyKomputer) return KLUCZE_ROZMOW.forEach((k) => localStorage.removeItem(k));
  try {
    schowaj(localStorage, KLUCZE_ROZMOW, innyKomputer.id);
  } catch {
    /* brakuje pamięci: zostają na miejscu i tak doczekają powrotu */
  }
}

/** Komputer odłączył ten telefon, a nowej pary jeszcze nie ma. */
export const odlaczonyNaKomputerze = () => para() === null && czytaj<number | null>(KLUCZ_ODLACZONY_NA_KOMPUTERZE, null) !== null;

/** Człowiek przeczytał „Ten telefon został odłączony” i chce dalej na zwykłą stronę. */
export const zamknijOdlaczenie = () => localStorage.removeItem(KLUCZ_ODLACZONY_NA_KOMPUTERZE);

/* ---------- połączenie z przekaźnikiem ---------- */

export type KontoNaKomputerze = { dostawca: ApiAi; nazwa: string; zalogowany: boolean; konto?: string | null };
/** Konto, model i wysiłek. Bez tego komputer bierze wybór zapamiętany w oknie aplikacji. */
export type WyborNaKomputerze = { dostawca: ApiAi; konto?: string | null; model?: string | null; wysilek?: string | null };
export type ModelNaKomputerze = {
  slug: string | null;
  nazwa: string;
  opis?: string | null;
  domyslny_wysilek?: string | null;
  wysilki: { id: string; opis?: string | null }[];
};
export type StanPilota = {
  /** Połączenie telefonu z przekaźnikiem (internet). */
  siec: Siec;
  /** Czy Kamil na komputerze jest teraz osiągalny. */
  komputer: Komputer;
  /** Nieudane próby połączenia z rzędu (po kilku pasek mówi, że to trwa dłużej niż zwykle). */
  proby: number;
  /** Konta AI na komputerze (z ostatniej odpowiedzi komputera), bez żadnych danych logowania. */
  konta: KontoNaKomputerze[] | null;
  /** Wybór zapamiętany w oknie aplikacji na komputerze (domyślny dla zleceń z telefonu). */
  wybor: WyborNaKomputerze | null;
  /** Co aplikacja na komputerze umie poza rozmową (`api`: ekrany plików, pamięci, zaplanowanych…). null: jeszcze nie wiemy. */
  umie: string[] | null;
  /** Kamil na komputerze może pisać do Ciebie w Slacku (wynik stałego zadania „do Ciebie”). */
  slack: boolean;
  /** Dostęp tego telefonu jest wstrzymany. Klucz i niewysłane wiadomości zostają, bo inne urządzenie może go przywrócić. */
  wstrzymany: boolean;
};
type Czekajace = {
  tekst: string;
  historia: { kto: 'ty' | 'kamil'; tekst: string }[];
  czas: number;
  przyjete?: boolean;
  wybor?: WyborNaKomputerze | null;
  /** Wątek na telefonie: Kamil dostaje pliki dołączone do niego (wyslijPlik z tym samym id). */
  zlecenie?: string;
  /** Rozmowa z nową wiadomością i miejscem na odpowiedź: komputer zapisuje ją u siebie, gdy przyjmie zlecenie. */
  watek?: unknown;
  /** Co w tekście wpisała osoba, gdy resztę ułożył program (`CzyjeSlowa`). */
  wlasne?: string;
  /** Uwagi o plikach, które nie doszły (komputer dopisuje je pod odpowiedzią). */
  uwagi?: string;
  /** Epoka rozmów z chwili wysłania: po „Usuń moje dane” komputer nie bierze z tej wiadomości dawnej historii. */
  epoka?: string;
};
type Sluchacz = { onEtap?: (e: EtapZlecenia) => void; onPostep?: (p: PostepZlecenia) => void; gotowe: (w: WynikZlecenia) => void };
type Odpowiedz = Record<string, unknown>;
type OdbiorcaZmian = { zmiana: (z: ZmianaRozmowy) => void; pisze: (p: PiszeTeraz) => void; niepewne: () => void; stan: (naZywo: boolean) => void };

/** Tyle czekamy na odpowiedź komputera o szkic. Zatwierdzenie może chwilę trwać (wysyłka maila, wpis w Slacku). */
const ODPOWIEDZ_ZGODY_MS = 45_000;
/** Tyle ekran czeka na połączenie z komputerem, zanim powie, że się nie udało (strona dopiero się otwiera). */
const CZEKAJ_NA_POLACZENIE_MS = 12_000;

/** Błąd z prostym zdaniem dla człowieka (trescBledu pokazuje go tak jak błąd z serwera aplikacji). */
export const bladPilota = (tekst: string) => Object.assign(new Error(tekst), { name: 'BladApi' });

const noweId = () => b64(crypto.getRandomValues(new Uint8Array(9)));

/** Kamil działa na serwerze i pokaże tu swoją przeglądarkę (`umie` w odpowiedzi na ping). */
export const przejmieszStad = (umie: string[] | null | undefined) => pilotAktywny() && umie?.includes('okno') === true;

/** Panel właściciela Kamila na serwerze: nie ma tam okna aplikacji, więc pocztę i zgody ustawia się stąd. */
export const serwerWlasciciela = (umie: string[] | null | undefined) => pilotAktywny() && umie?.includes('serwer') === true;

/** Kamil przyjmie z telefonu login, hasło i kod (jego przeglądarka jest w aplikacji na Macu albo Windowsie). */
export const zalogujeszStad = (umie: string[] | null | undefined) => pilotAktywny() && umie?.includes('logowanie') === true;
/** Kamil na innym komputerze przyjmie gotowe zalogowanie, a to okno umie otworzyć stronę tutaj (desktop/zaloguj-tutaj.js). */
export const oknoLogowania = (umie: string[] | null | undefined): MostTutaj | undefined => (pilotAktywny() && innyKomputer && umie?.includes('zalogowanie') ? mostAplikacji<{ zalogujTutaj?: MostTutaj }>()?.zalogujTutaj : undefined);
/** Wpisywanie na stronie trwa dłużej niż zwykłe pytanie. */
const CZEKAJ_NA_WPISANIE_MS = 30_000;
const CISZA_OKNA_MS = 4_000;

class Pilot {
  stan: StanPilota = {
    siec: typeof navigator !== 'undefined' && navigator.onLine === false ? 'brak' : 'laczy',
    komputer: 'nie-wiem',
    proby: 0,
    konta: null,
    wybor: null,
    umie: null,
    slack: false,
    wstrzymany: wstrzymanaPara(),
  };
  /** Ostatnia epoka wspólnych rozmów (synchronizacjaRozmow.ts). */
  epoka = '';
  private ws: WebSocket | null = null;
  private zmiany = new Set<(s: StanPilota) => void>();
  private sluchacze = new Map<string, Sluchacz>();
  private timery = new Map<string, number>();
  private wyslane = new Map<string, number>(); // kiedy ostatnio wysłaliśmy zlecenie bez potwierdzenia
  private przerwa = PIERWSZA_PRZERWA_MS;
  private ponow = 0;
  private cykl = 0;
  private czujnik = 0; // czeka na odpowiedź przekaźnika; bez niej połączenie jest martwe
  private zamkniety = false;
  private sluchaWidoku = false;
  private katalogi = new Map<string, (m: ModelNaKomputerze[]) => void>();
  private pytania = new Map<string, (o: Odpowiedz) => void>();
  private naZerwanie = new Set<() => void>(); // pytania o okno przeglądarki: po zerwaniu ponawiamy od razu
  private odbior: Promise<void> = Promise.resolve();
  private odbiorca: OdbiorcaZmian | null = null;
  /** Zmiany w rozmowach od razu po zapisie na komputerze. */
  readonly nasluch = new Nasluch({
    karta: Array.from(crypto.getRandomValues(new Uint8Array(8)), (x) => x.toString(16)).join(''),
    wyslij: (t) => void this.wyslij({ id: noweId(), czas: Date.now(), ...t }),
    zmiana: (z) => this.odbiorca?.zmiana(z),
    pisze: (p) => this.odbiorca?.pisze(p),
    niepewne: () => this.odbiorca?.niepewne(),
    stan: (naZywo) => this.odbiorca?.stan(naZywo),
  });

  /** Wspólne rozmowy (wspolneRozmowy.ts) dostają zmiany, dopóki nie wywołają zwróconej funkcji. */
  sluchajZmian(o: OdbiorcaZmian) {
    this.odbiorca = o;
    o.stan(this.nasluch.naZywo);
    const t = window.setInterval(() => this.nasluch.odnow(), ODNOW_CO_MS);
    this.nasluch.polaczony(!!this.stan.umie?.includes('na_zywo') && this.stan.komputer === 'online');
    return () => {
      window.clearInterval(t);
      if (this.odbiorca === o) this.odbiorca = null;
    };
  }

  subskrybuj(f: (s: StanPilota) => void) {
    if (!this.zmiany.size && !this.sluchaWidoku) {
      this.sluchaWidoku = true;
      // Telefon usypia kartę w tle i zrywa połączenie, często po cichu: po powrocie od razu sprawdzamy, czy żyje.
      document.addEventListener('visibilitychange', () => {
        this.nasluch.widoczna(document.visibilityState === 'visible');
        if (document.visibilityState === 'visible') this.ozyw();
      });
      window.addEventListener('pageshow', (e) => {
        if (e.persisted) this.ozyw(); // strona wróciła z pamięci przeglądarki (wstecz, przełączenie aplikacji)
      });
      window.addEventListener('online', () => this.ozyw());
      // Bez sieci stare połączenie i tak jest martwe: zamykamy je od razu, a po powrocie sieci łączymy się od nowa.
      window.addEventListener('offline', () => (this.ws ? this.zerwij(this.ws) : this.ustaw({ siec: 'brak' })));
    }
    this.zmiany.add(f);
    f(this.stan);
    this.polacz();
    return () => void this.zmiany.delete(f);
  }

  private ustaw(z: Partial<StanPilota>) {
    this.stan = { ...this.stan, ...z };
    this.zmiany.forEach((f) => f(this.stan));
  }

  /** Telefon wrócił (karta na wierzchu, sieć, strona z pamięci): sprawdzamy połączenie albo łączymy od razu. */
  private ozyw() {
    if (this.zamkniety) return;
    this.przerwa = PIERWSZA_PRZERWA_MS;
    if (this.ws?.readyState === WebSocket.OPEN) this.sprawdz();
    else {
      window.clearTimeout(this.ponow);
      this.polacz();
    }
  }

  /** Pyta przekaźnik o stan. Jeśli w ODPOWIEDZ_MS nic nie przyjdzie, połączenie jest martwe: zrywamy i łączymy od nowa. */
  private sprawdz() {
    const ws = this.ws;
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    try {
      ws.send(JSON.stringify({ typ: 'stan' }));
    } catch {
      this.zerwij(ws);
      return;
    }
    if (!this.czujnik) this.czujnik = window.setTimeout(() => this.zerwij(ws), ODPOWIEDZ_MS);
  }

  polacz() {
    const p = para();
    if (!p || this.zamkniety) return;
    if (this.ws && (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)) return;
    window.clearTimeout(this.ponow);
    if (this.stan.siec === 'brak' && navigator.onLine) this.ustaw({ siec: 'laczy' });
    const ws = new WebSocket(`${PRZEKAZNIK}/${p.pokoj}?rola=telefon&urzadzenie=${p.urz}`);
    this.ws = ws;
    // Bez odpowiedzi na otwarcie (sieć bez internetu, portal Wi-Fi) też nie czekamy w nieskończoność.
    this.czujnik = window.setTimeout(() => this.zerwij(ws), ODPOWIEDZ_MS + 4_000);
    ws.onopen = () => {
      this.przerwa = PIERWSZA_PRZERWA_MS;
      this.ustaw({ siec: 'jest', proby: 0 });
      void this.wyslij({ id: noweId(), czas: Date.now(), typ: 'ping' });
      this.wyslijOczekujace(0);
      window.clearInterval(this.cykl);
      let ile = 0;
      this.cykl = window.setInterval(() => {
        this.sprawdz();
        if (++ile % PING_CO_CYKLI === 0 && this.stan.komputer === 'online') void this.wyslij({ id: noweId(), czas: Date.now(), typ: 'ping' });
      }, STAN_CO_MS);
    };
    ws.onmessage = (e) => {
      // Każda wiadomość od przekaźnika dowodzi, że połączenie żyje (pierwsza to zawsze stan komputera).
      window.clearTimeout(this.czujnik);
      this.czujnik = 0;
      if (this.stan.siec !== 'jest') this.ustaw({ siec: 'jest', proby: 0 });
      // Po kolei: odszyfrowanie krótszej wiadomości mogłoby skończyć się przed dłuższą, która przyszła wcześniej.
      this.odbior = this.odbior.then(() => this.odbierz(String(e.data))).catch(() => undefined);
    };
    ws.onclose = (e) => this.zerwij(ws, e.code, e.reason);
  }

  /** Koniec połączenia (zamknięte albo martwe): pokazujemy, co się dzieje, i łączymy znowu po przerwie. */
  private zerwij(ws: WebSocket, kod = 1006, powod = '') {
    if (this.ws !== ws) return;
    this.ws = null;
    window.clearInterval(this.cykl);
    window.clearTimeout(this.czujnik);
    this.czujnik = 0;
    ws.onopen = ws.onmessage = ws.onclose = null;
    try {
      ws.close();
    } catch {
      /* już zamknięte */
    }
    this.nasluch.rozlaczony();
    for (const zerwane of [...this.naZerwanie]) zerwane();
    const po = poZamknieciu(kod, powod, this.przerwa, navigator.onLine);
    this.ustaw({ siec: po.siec, komputer: po.komputer ?? 'nie-wiem', proby: this.stan.proby + 1 });
    if (po.siec === 'brak') for (const [mid, s] of this.sluchacze) if (!this.czekajace()[mid]?.przyjete) s.onEtap?.('brak-sieci');
    if (this.zamkniety) return;
    window.clearTimeout(this.ponow);
    this.ponow = window.setTimeout(() => this.polacz(), po.zaMs);
    this.przerwa = nastepnaPrzerwa(this.przerwa);
  }

  zamknij() {
    this.zamkniety = true;
    window.clearInterval(this.cykl);
    window.clearTimeout(this.ponow);
    window.clearTimeout(this.czujnik);
    this.ws?.close();
    this.ws = null;
  }

  private czekajace = () => czytaj<Record<string, Czekajace>>(KLUCZ_CZEKA, {});

  private async wyslij(tresc: Record<string, unknown>) {
    const p = para();
    const ws = this.ws;
    if (!p || !ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify({ dane: await szyfruj(p, tresc) }));
    return true;
  }

  /** Zlecenia bez potwierdzenia od komputera wysyłamy jeszcze raz (komputer odrzuca powtórzone id).
   *  `starszeNizMs`: tylko te, które wysłaliśmy co najmniej tyle temu (żeby nie dublować tuż po wysłaniu). */
  private wyslijOczekujace(starszeNizMs: number) {
    for (const [mid, c] of Object.entries(this.czekajace())) {
      if (c.przyjete || Date.now() - (this.wyslane.get(mid) ?? 0) < starszeNizMs) continue;
      this.wyslijZlecenie(mid, c);
      this.pilnuj(mid);
    }
  }

  private wyslijZlecenie(mid: string, c: Czekajace) {
    this.wyslane.set(mid, Date.now());
    return this.wyslij(zlecenieWLimicie({ id: mid, czas: c.czas, typ: 'zlecenie', tekst: c.tekst, historia: c.historia, wybor: c.wybor ?? undefined, zlecenie: c.zlecenie, watek: c.watek, wlasne: c.wlasne, uwagi: c.uwagi || undefined, epoka: c.epoka || undefined, jezyk }));
  }

  /** Co CZEKAJ_NA_PRZYJECIE_MS, dopóki komputer nie potwierdzi: mówi w wątku, co się dzieje, i wysyła jeszcze raz,
   *  gdy komputer jest osiągalny (pierwsza wiadomość mogła zginąć w połączeniu, które właśnie umierało). */
  private pilnuj(mid: string) {
    window.clearTimeout(this.timery.get(mid));
    this.timery.set(
      mid,
      window.setTimeout(() => {
        const c = this.czekajace()[mid];
        if (!c || c.przyjete) return;
        this.sluchacze.get(mid)?.onEtap?.(etapBezPotwierdzenia(this.stan));
        if (this.stan.komputer === 'online') void this.wyslijZlecenie(mid, c);
        this.pilnuj(mid);
      }, CZEKAJ_NA_PRZYJECIE_MS),
    );
  }

  private async odbierz(surowa: string) {
    let m: { typ?: string; komputer?: string; zakolejkowane?: boolean; od?: string; dane?: string };
    try {
      m = JSON.parse(surowa);
    } catch {
      return;
    }
    if (m.typ === 'stan') {
      const byl = this.stan.komputer;
      const komputer = m.komputer === 'online' ? 'online' : 'offline';
      this.ustaw({ komputer });
      if (komputer === 'offline') this.nasluch.rozlaczony();
      if (komputer === 'offline' || m.zakolejkowane)
        for (const [mid, s] of this.sluchacze) if (!this.czekajace()[mid]?.przyjete) s.onEtap?.('offline');
      // Komputer wrócił: pytamy o konta i dosyłamy to, czego nie potwierdził (zakolejkowane i tak do niego dojdzie).
      // Gdy komputer był cały czas online, dosyła pilnuj() (co CZEKAJ_NA_PRZYJECIE_MS), żeby nie dublować.
      if (komputer === 'online' && byl !== 'online') {
        void this.wyslij({ id: noweId(), czas: Date.now(), typ: 'ping' });
        this.wyslijOczekujace(PONOW_ZLECENIE_MS);
      }
      return;
    }
    if (m.typ !== 'wiadomosc' || m.od !== 'komputer' || typeof m.dane !== 'string') return;
    const p = para();
    if (!p) return;
    let t: Record<string, unknown>;
    try {
      t = await odszyfruj(p, m.dane);
    } catch {
      // Komputer odłączył ten telefon: zapominamy parę i mówimy, że trzeba zeskanować nowy kod QR.
      if (await czyOdlaczony(p, m.dane)) this.odlaczonyNaKomputerze();
      return; // inaczej: nie od naszego komputera albo stary klucz
    }
    const mid = String(t.id ?? '');
    if (this.stan.komputer !== 'online') this.ustaw({ komputer: 'online' });
    if (t.typ === 'pong') {
      localStorage.removeItem(KLUCZ_WSTRZYMANY);
      const w = t.wybor as WyborNaKomputerze | null | undefined;
      this.ustaw({ konta: Array.isArray(t.konta) ? (t.konta as KontoNaKomputerze[]) : [], wybor: w && w.dostawca ? w : null, umie: Array.isArray(t.umie) ? t.umie.map(String) : [], slack: t.slack === true, wstrzymany: false });
      if (this.stan.umie?.includes('urzadzenia')) void import('./kontoUrzadzenia').then((m) => m.zglosSie());
      if (this.odbiorca) this.nasluch.polaczony(!!this.stan.umie?.includes('na_zywo'));
    } else if (t.typ === 'wstrzymany') {
      // `koniec`: ktoś właśnie przywrócił dostęp. Ekran zmieni dopiero `pong`, bo to on mówi, co komputer umie.
      if (t.koniec === true) return void this.wyslij({ id: noweId(), czas: Date.now(), typ: 'ping' });
      this.nasluch.rozlaczony();
      zapisz(KLUCZ_WSTRZYMANY, idPary(p));
      this.ustaw({ wstrzymany: true, umie: null });
    } else if (this.nasluch.odbierz(t)) {
      return;
    } else if (t.typ === 'modele') {
      const f = this.katalogi.get(mid);
      this.katalogi.delete(mid);
      f?.(Array.isArray(t.modele) ? (t.modele as ModelNaKomputerze[]) : []);
    } else if (t.typ === 'odpowiedz') {
      const f = this.pytania.get(mid);
      this.pytania.delete(mid);
      f?.(t);
    } else if (t.typ === 'postep' || t.typ === 'kolejka' || t.typ === 'zaczynam' || t.typ === 'teraz') {
      const p = postepZWiadomosci(t);
      if (p) this.sluchacze.get(mid)?.onPostep?.(p);
    } else if (t.typ === 'przyjete') {
      const c = this.czekajace();
      if (c[mid]) {
        c[mid].przyjete = true;
        zapisz(KLUCZ_CZEKA, c);
      }
      window.clearTimeout(this.timery.get(mid));
      this.sluchacze.get(mid)?.onEtap?.('przyjete');
    } else if (t.typ === 'wynik') {
      const w = wynikZWiadomosci(t);
      const c = this.czekajace();
      const czekal = mid in c;
      delete c[mid];
      zapisz(KLUCZ_CZEKA, c);
      window.clearTimeout(this.timery.get(mid));
      const s = this.sluchacze.get(mid);
      if (s) {
        this.sluchacze.delete(mid);
        s.gotowe(w);
      } else if (czekal) {
        // Nikt teraz nie czeka (strona otwarta na nowo): wynik zostaje, aż wątek go odbierze.
        zapisz(KLUCZ_WYNIKI, { ...czytaj<Record<string, WynikZlecenia>>(KLUCZ_WYNIKI, {}), [mid]: w });
      }
    }
  }

  private odlaczonyNaKomputerze() {
    if (!para()) return;
    zapomnijParowanie();
    zapisz(KLUCZ_ODLACZONY_NA_KOMPUTERZE, Date.now());
    location.reload();
  }

  /** Nowe zlecenie dla Kamila na komputerze. `mid` wybiera wątek (żeby po ponownym otwarciu odebrać wynik). */
  zlecenie(
    mid: string,
    tekst: string,
    historia: Czekajace['historia'],
    onEtap?: (e: EtapZlecenia) => void,
    wybor?: WyborNaKomputerze | null,
    onPostep?: (p: PostepZlecenia) => void,
    zlecenie?: string,
    watek?: unknown,
    uwagi?: string,
    wlasne?: string,
  ): Promise<WynikZlecenia> {
    const c: Czekajace = { tekst, historia: historia.slice(-40), czas: Date.now(), wybor: wybor ?? null, zlecenie, watek, uwagi, wlasne, epoka: this.epoka };
    zapisz(KLUCZ_CZEKA, { ...this.czekajace(), [mid]: c });
    const w = this.oczekuj(mid, onEtap, onPostep);
    this.polacz();
    // Bez połączenia zlecenie wyjdzie zaraz po połączeniu (wyslijOczekujace); w wątku mówimy, co się dzieje.
    void this.wyslijZlecenie(mid, c).then((ok) => {
      if (!navigator.onLine) onEtap?.('brak-sieci');
      else if (!ok) onEtap?.('laczy');
    });
    this.pilnuj(mid);
    return w;
  }

  /** Id zleceń, na których wynik telefon jeszcze czeka. */
  czekaNa = () => Object.keys(this.czekajace());
  /** Odpowiedź jest już w rozmowie wspólnej z komputerem: na osobny wynik nie czekamy. */
  porzuc(mid: string) {
    const c = this.czekajace();
    delete c[mid];
    zapisz(KLUCZ_CZEKA, c);
    window.clearTimeout(this.timery.get(mid));
    this.timery.delete(mid);
    this.sluchacze.delete(mid);
  }

  /** „Usuń moje dane” na komputerze: dawne zlecenia i wyniki nie czekają już tutaj. Późniejsze zostają. */
  zapomnijSprzed(kiedy: number) {
    for (const [mid, c] of Object.entries(this.czekajace())) if (c.czas < kiedy) this.porzuc(mid);
    localStorage.removeItem(KLUCZ_WYNIKI);
  }

  /** Katalog modeli konta prosto z komputera (ten sam co w oknie aplikacji). Pusta lista, gdy komputer nie odpowie. */
  modele(dostawca: ApiAi, konto?: string | null): Promise<ModelNaKomputerze[]> {
    const mid = noweId();
    return new Promise((gotowe) => {
      const t = window.setTimeout(() => {
        this.katalogi.delete(mid);
        gotowe([]);
      }, CZEKAJ_NA_PRZYJECIE_MS);
      this.katalogi.set(mid, (m) => {
        window.clearTimeout(t);
        gotowe(m);
      });
      this.polacz();
      void this.wyslij({ id: mid, czas: Date.now(), typ: 'modele', dostawca, konto: konto ?? null }).then((ok) => {
        if (ok) return;
        window.clearTimeout(t);
        this.katalogi.delete(mid);
        gotowe([]);
      });
    });
  }

  /** Czeka na wynik zlecenia wysłanego wcześniej (także przed odświeżeniem strony). */
  oczekuj(mid: string, onEtap?: (e: EtapZlecenia) => void, onPostep?: (p: PostepZlecenia) => void): Promise<WynikZlecenia> {
    const gotowy = czytaj<Record<string, WynikZlecenia>>(KLUCZ_WYNIKI, {});
    if (gotowy[mid]) {
      const w = gotowy[mid];
      delete gotowy[mid];
      zapisz(KLUCZ_WYNIKI, gotowy);
      return Promise.resolve(w);
    }
    this.polacz();
    if (!this.czekajace()[mid]) {
      // Ani wyniku, ani wpisu: zlecenie przepadło (np. inna przeglądarka albo wyczyszczona pamięć).
      return Promise.resolve({ tekst: T.telefon.bezWyniku, dostawca: null, ok: false });
    }
    return new Promise((gotowe) => this.sluchacze.set(mid, { onEtap, onPostep, gotowe }));
  }

  /** Pytanie do komputera z odpowiedzią (`typ: 'odpowiedz'`). Błąd z komputera albo cisza kończą się wyjątkiem
   *  z prostym zdaniem, które aplikacja pokazuje tak samo jak błąd z okna aplikacji. */
  private zapytaj(typ: string, dane: Record<string, unknown> = {}, czekajMs = ODPOWIEDZ_ZGODY_MS, mid = noweId()): Promise<Odpowiedz> {
    return new Promise((gotowe, blad) => {
      const koniec = (tekst: string) => {
        window.clearTimeout(t);
        this.pytania.delete(mid);
        blad(bladPilota(tekst));
      };
      const t = window.setTimeout(
        () =>
          koniec(
            this.stan.komputer === 'online'
              ? T.telefon.pytanie.bezOdpowiedzi
              : T.telefon.pytanie.niedostepny,
          ),
        czekajMs,
      );
      this.pytania.set(mid, (o) => {
        window.clearTimeout(t);
        if (typeof o.blad === 'string') blad(bladPilota(o.blad));
        else gotowe(o);
      });
      this.polacz();
      void this.wyslij({ id: mid, czas: Date.now(), typ, ...dane }).then((ok) => {
        if (!ok) koniec(navigator.onLine ? T.telefon.pytanie.lacze : T.telefon.pytanie.brakInternetu);
      });
    });
  }

  /** Pytanie albo decyzja o urządzeniach (kontoUrzadzenia.ts). Odmowa wraca w polu `kod`. */
  async urzadzenia(co: 'lista' | 'klucz' | 'konto' | 'decyzja', dane: Record<string, unknown> = {}): Promise<Odpowiedz> {
    await this.naPolaczenie();
    if (!this.stan.umie?.includes('urzadzenia')) throw bladPilota(T.telefon.pytanie.staraAplikacja);
    return this.zapytaj('urzadzenia', { co, ...dane });
  }

  /** Wstrzymany telefon prosi inne zaufane urządzenie o przywrócenie dostępu. */
  popros = () => this.wyslij({ id: noweId(), czas: Date.now(), typ: 'popros' });

  /** Czeka, aż komputer się odezwie i powie, co umie. Gdy wiadomo, że go nie ma, mówi to od razu. */
  private naPolaczenie(): Promise<void> {
    return new Promise((gotowe, blad) => {
      let koniec = false;
      let odsubskrybuj = () => {};
      const skoncz = (tekst?: string) => {
        if (koniec) return;
        koniec = true;
        window.clearTimeout(t);
        queueMicrotask(() => odsubskrybuj());
        if (tekst) blad(bladPilota(tekst));
        else gotowe();
      };
      const t = window.setTimeout(() => skoncz(T.telefon.pytanie.lacze), CZEKAJ_NA_POLACZENIE_MS);
      odsubskrybuj = this.subskrybuj((s) => {
        if (s.siec === 'brak') skoncz(T.telefon.pytanie.brakInternetu);
        else if (s.komputer === 'offline' || s.komputer === 'nieznany') skoncz(T.telefon.pytanie.niedostepny);
        else if (s.wstrzymany) skoncz(T.telefon.pytanie.wstrzymany);
        else if (s.komputer === 'online' && s.umie) skoncz();
      });
    });
  }

  /** Żądanie ekranu aplikacji (pliki, pamięć, zaplanowane…) do Kamila na komputerze. Komputer przyjmuje tylko adresy
   *  ze swojej listy (telefon_api.py). Duża odpowiedź przychodzi kawałkami. */
  api = async (metoda: string, sciezka: string, cialo: unknown): Promise<OdpowiedzSerwera> => {
    if (cialo instanceof Blob || (cialo !== undefined && new TextEncoder().encode(JSON.stringify(cialo)).length > MAKS_CIALO))
      throw bladPilota(T.telefon.pytanie.zaDuze);
    await this.naPolaczenie();
    if (!this.stan.umie?.includes('api')) throw bladPilota(T.telefon.pytanie.staraAplikacja);
    const mid = noweId();
    const o = await this.zapytaj('api', { metoda, sciezka, cialo, jezyk }, ODPOWIEDZ_ZGODY_MS, mid);
    const r = await odpowiedzSerwera(o, (od) => this.zapytaj('api_dalej', { czesc: mid, od, jezyk }, CZEKAJ_NA_PRZYJECIE_MS));
    if (!r) throw bladPilota(T.telefon.pytanie.bezOdpowiedzi);
    return r;
  };

  /* Szkice czekające na zgodę, prosto z komputera. Te same kształty co apiAi (Zgoda.tsx używa obu tak samo). */
  /** Pytanie o okno przeglądarki. Gdy połączenie padnie, kończy się od razu, a nie po czasie na odpowiedź.
   *  `odzewMs`: gdy tyle trwa cisza, sprawdzamy, czy połączenie w ogóle żyje (telefon zmienił sieć). */
  private async zapytajOkno(typ: string, dane: Record<string, unknown>, czekajMs: number, odzewMs: number): Promise<Odpowiedz> {
    await this.naPolaczenie();
    return new Promise((gotowe, zle) => {
      const zerwane = () => zle(new ZerwanePolaczenie(T.telefon.pytanie.lacze));
      const t = window.setTimeout(() => this.sprawdz(), odzewMs);
      this.naZerwanie.add(zerwane);
      void this.zapytaj(typ, dane, czekajMs)
        .then(gotowe, zle)
        .finally(() => {
          window.clearTimeout(t);
          this.naZerwanie.delete(zerwane);
        });
    });
  }
  /** Przeglądarka Kamila (zdalnie.py): obraz karty. `mam`: skrót obrazu, który już widać. */
  klatkaOkna = async (bilet: string, mam: string, jaki?: JakiObraz): Promise<Klatka> => {
    await this.naPolaczenie();
    if (!this.stan.umie?.includes('okno')) throw bladPilota(T.przejmij.zdalnie.tylkoTam);
    const czekaj = jaki?.czekaj ?? 0;
    return odpowiedzOkna<Klatka>(await this.zapytajOkno('okno_klatka', { bilet, mam, jezyk, ...jaki }, czekaj + CZEKAJ_NA_PRZYJECIE_MS, czekaj + CISZA_OKNA_MS));
  };
  /** Klik, tekst albo klawisz. `nr`: obraz, na który patrzy człowiek; Kamil nie wykona ruchu do dawno nieaktualnego. */
  ruchOkna = async (bilet: string, nr: number, ruch: Ruch, raz?: string): Promise<void> => {
    odpowiedzOkna(await this.zapytajOkno('okno_ruch', { bilet, nr, ruch, raz, jezyk }, CZEKAJ_NA_PRZYJECIE_MS, CISZA_OKNA_MS));
  };
  koniecOkna = async (bilet: string, stan: 'zrobione' | 'anulowane'): Promise<void> => {
    odpowiedzOkna(await this.zapytaj('okno_koniec', { bilet, stan, jezyk }));
  };
  /** Login, hasło i kod wpisane na tym telefonie (app/ZalogujZTelefonu.tsx). Nic z tego nie zapisujemy i nie ponawiamy. */
  logowanie: KanalLogowania = {
    stan: async (bilet) => odpowiedzOkna<{ logowanie: StanLogowania }>(await this.zapytajOkno('login_stan', { bilet, jezyk }, CZEKAJ_NA_PRZYJECIE_MS, CISZA_OKNA_MS)).logowanie,
    strona: async (bilet) => odpowiedzOkna(await this.zapytajOkno('login_strona', { bilet, jezyk }, CZEKAJ_NA_PRZYJECIE_MS, CISZA_OKNA_MS)),
    klucz: async (bilet, adres, krok) => odpowiedzOkna(await this.zapytajOkno('login_klucz', { bilet, adres, krok, jezyk }, CZEKAJ_NA_PRZYJECIE_MS, CISZA_OKNA_MS)),
    wyslij: async (w) => odpowiedzOkna(await this.zapytajOkno('login_wyslij', { ...w, jezyk }, CZEKAJ_NA_WPISANIE_MS, CISZA_OKNA_MS)),
    para: () => para()!,
  };
  szkice = async (): Promise<SzkicApi[]> => {
    const o = await this.zapytaj('szkice', {}, CZEKAJ_NA_PRZYJECIE_MS);
    return Array.isArray(o.szkice) ? (o.szkice as SzkicApi[]) : [];
  };
  szkic = async (id: number): Promise<SzkicApi> => (await this.zapytaj('szkic', { szkic: id }, CZEKAJ_NA_PRZYJECIE_MS)).szkic as SzkicApi;
  zatwierdzSzkic = async (id: number, wybor?: string): Promise<RozstrzygniecieSzkicu> =>
    (await this.zapytaj('zatwierdz', { szkic: id, ...(wybor ? { wybor } : {}) })).rozstrzygniecie as RozstrzygniecieSzkicu;
  odrzucSzkic = async (id: number): Promise<RozstrzygniecieSzkicu> =>
    (await this.zapytaj('odrzuc', { szkic: id })).rozstrzygniecie as RozstrzygniecieSzkicu;
  /** Popraw: komputer odrzuca szkic z uwagą. `polecenie`: nowe zlecenie dla Kamila (szkic z aplikacji albo telefonu);
   *  null, gdy szkic był ze Slacka i Kamil poprawia go w tamtym wątku. */
  async poprawSzkic(id: number, uwaga: string): Promise<{ rozstrzygniecie: RozstrzygniecieSzkicu; polecenie: string | null }> {
    const o = await this.zapytaj('popraw', { szkic: id, uwaga });
    return { rozstrzygniecie: o.rozstrzygniecie as RozstrzygniecieSzkicu, polecenie: typeof o.polecenie === 'string' ? o.polecenie : null };
  }
  /** Plik z telefonu do zlecenia `zlecenie` na komputerze: kawałek po kawałku, każdy dopiero po potwierdzeniu
   *  poprzedniego (przekaźnik ma limit wiadomości i skrzynki). Komputer odmawia od razu, gdy Kamil pliku nie przeczyta. */
  async wyslijPlik(zlecenie: string, plik: File, onPostep?: (procent: number) => void): Promise<PlikNaDysku> {
    if (this.stan.komputer === 'offline') throw bladPilota(T.telefon.plik.nieWyslany(plik.name));
    const dane = new Uint8Array(await plik.arrayBuffer());
    const wysylka = noweId();
    for (const od of kawalki(dane.length)) {
      const o = await this.zapytaj('plik', { zlecenie, wysylka, nazwa: plik.name, rozmiar: dane.length, od, kawalek: b64(dane.subarray(od, od + KAWALEK)) });
      onPostep?.(procent(od + KAWALEK, dane.length));
      if (o.plik && typeof (o.plik as PlikNaDysku).klucz === 'string') return o.plik as PlikNaDysku;
    }
    throw bladPilota(T.telefon.plik.niePotwierdzony(plik.name));
  }
  /** Gotowy plik Kamila z komputera, kawałek po kawałku. */
  async pobierzPlik(klucz: string, onPostep?: (procent: number) => void): Promise<{ nazwa: string; plik: Blob }> {
    const czesci: Uint8Array<ArrayBuffer>[] = [];
    let od = 0;
    let rozmiar = -1;
    let nazwa = '';
    do {
      const o = await this.zapytaj('pobierz', { klucz, od }, CZEKAJ_NA_PRZYJECIE_MS);
      const kawalek = zB64(String(o.kawalek ?? ''));
      if ((rozmiar >= 0 && o.rozmiar !== rozmiar) || o.od !== od || (!kawalek.length && od < Number(o.rozmiar)))
        throw bladPilota(T.telefon.plik.zmienilSie);
      rozmiar = Number(o.rozmiar);
      nazwa = String(o.nazwa ?? 'plik');
      czesci.push(kawalek);
      od += kawalek.length;
      onPostep?.(procent(od, rozmiar));
    } while (od < rozmiar);
    return { nazwa, plik: new Blob(czesci, { type: typPliku(nazwa) }) };
  }
  /* Powiadomienia (Web Push): klucz komputera dla przeglądarki, zapis i usunięcie subskrypcji telefonu na komputerze. */
  pushKlucz = async (): Promise<string> => {
    const k = (await this.zapytaj('push_klucz', {}, CZEKAJ_NA_PRZYJECIE_MS)).klucz;
    if (typeof k !== 'string' || !k) throw bladPilota(T.telefon.powiadomienia.bladBezKlucza);
    return k;
  };
  pushWlacz = async (subskrypcja: unknown): Promise<void> => {
    await this.zapytaj('push_wlacz', { subskrypcja, jezyk });
  };
  pushWylacz = async (): Promise<void> => {
    await this.zapytaj('push_wylacz', {});
  };

  /** Zatrzymuje zlecenie, nad którym Kamil teraz pracuje. false: komputer już go nie robi (skończył albo nie zaczął). */
  async zatrzymaj(mid: string): Promise<boolean> {
    return (await this.zapytaj('zatrzymaj', { zlecenie: mid }, CZEKAJ_NA_PRZYJECIE_MS)).ok === true;
  }

  /** Wiadomość do zlecenia, nad którym Kamil teraz pracuje. false: już go nie robi, więc idzie jako nowe zlecenie. */
  async dopisz(mid: string, tekst: string, czyje?: CzyjeSlowa): Promise<boolean> {
    return (await this.zapytaj('dopisek', { zlecenie: mid, tekst, ...czyje }, CZEKAJ_NA_PRZYJECIE_MS)).ok === true;
  }
}

export const pilot = new Pilot();
ustawDrogeTelefonu({ aktywna: pilotAktywny, zapytaj: pilot.api });
