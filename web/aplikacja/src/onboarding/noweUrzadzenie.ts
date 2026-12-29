/*
 * To urządzenie prosi Kamila na komputerze o dostęp: kodem QR (od razu) albo czterema cyframi, które człowiek wpisuje
 * na komputerze lub na innym zaufanym urządzeniu. Sama rozmowa, bez ekranu; ekrany słuchają `onStan`.
 */
import {
  WERSJA, czytajKod, hex, kluczKodu, losowe, nowyChwilowy, odcisk, otworz, polaGoscia, publiczny, rowne, sesjaKodu, uzgodnij, zamknij, zobowiazanie,
  type AdresKomputera, type Gosc,
} from './urzadzeniaProtokol.ts';
import { b64, zB64 } from './telefonProtokol.ts';

/** Co urządzenie dostaje od komputera: zwykła para, jak dawniej z kodu QR, i czasem jednorazowe wejście na konto. */
export type Dostep = { pokoj: string; urz: string; klucz: string; komputer: string; nazwa: string; wpust?: string };
export type PowodKonca =
  | 'kod' | 'zuzyty' | 'pelno' | 'wersja' | 'komputer' | 'limit' | 'konto' | 'wygasla' | 'zmiana' | 'pomylki' | 'odrzucona' | 'anulowana'
  /** Komputer nie odpowiedział na czas albo odpowiedział ktoś inny niż komputer z kodu. */
  | 'cisza' | 'obcy';
export type StanProsby = { etap: 'laczy' } | { etap: 'cyfry'; cyfry: string } | { etap: 'sprawdz'; dostep: Dostep } | { etap: 'koniec'; powod: PowodKonca };

type Kto = { podpis: CryptoKey; nazwa: string; jezyk: 'pl' | 'en' };
type Opcje = { przekaznik: string; Gniazdo?: typeof WebSocket; pytajCoMs?: number; najdluzejMs?: number };
const POWODY: PowodKonca[] = ['kod', 'zuzyty', 'pelno', 'wersja', 'komputer', 'limit', 'konto', 'wygasla', 'zmiana', 'pomylki', 'odrzucona', 'anulowana'];
const KOD_NAJDLUZEJ_MS = 60_000;
const PROSBA_NAJDLUZEJ_MS = 11 * 60_000; // komputer kończy prośbę po 10 minutach

export class NieWpuszczono extends Error {
  powod: PowodKonca;
  constructor(powod: PowodKonca) {
    super(powod);
    this.powod = powod;
  }
}

const powodZ = (v: unknown): PowodKonca => (POWODY.includes(v as PowodKonca) ? (v as PowodKonca) : 'wersja');
const gosc = async (kto: Kto, chwilowy: CryptoKey): Promise<Gosc> => ({ chwilowy: await publiczny(chwilowy), podpis: await publiczny(kto.podpis), nazwa: [...kto.nazwa].slice(0, 60).join(''), jezyk: kto.jezyk });

function jakoDostep(t: Record<string, unknown>): Dostep {
  const { pokoj, urz, klucz, komputer, nazwa, wpust } = t;
  if (!/^[0-9a-f]{32}$/.test(String(pokoj)) || !/^[0-9a-f]{16}$/.test(String(urz)) || !/^[A-Za-z0-9_-]{43}$/.test(String(klucz))) throw new NieWpuszczono('wersja');
  return { pokoj: String(pokoj), urz: String(urz), klucz: String(klucz), komputer: String(komputer), nazwa: String(nazwa ?? ''), ...(typeof wpust === 'string' ? { wpust } : {}) };
}

/** Pokój dla urządzeń, których komputer jeszcze nie zna. Łączy się od nowa i powtarza `co()`, dopóki nikt go nie zamknie. */
class Kanal {
  private ws: WebSocket | null = null;
  private timer: ReturnType<typeof setInterval>;
  private zamkniety = false;
  private kolej: Promise<unknown> = Promise.resolve();
  private adres: string;
  private Gniazdo: typeof WebSocket;
  private co: () => string | null;
  private odbierz: (dane: string) => Promise<void> | void;

  constructor(pokoj: string, o: Opcje, co: () => string | null, odbierz: (dane: string) => Promise<void> | void) {
    this.co = co;
    this.odbierz = odbierz;
    this.adres = `${o.przekaznik}/${pokoj}?rola=telefon&urzadzenie=${hex(losowe(8))}`;
    this.Gniazdo = o.Gniazdo ?? WebSocket;
    this.timer = setInterval(() => this.pytaj(), o.pytajCoMs ?? 4_000);
    this.polacz();
  }

  private polacz() {
    const ws = new this.Gniazdo(this.adres);
    this.ws = ws;
    ws.onopen = () => this.pytaj();
    ws.onclose = () => {
      if (this.ws === ws) this.ws = null;
    };
    ws.onmessage = (e) => {
      this.kolej = this.kolej
        .then(() => {
          const m = JSON.parse(String(e.data)) as { typ?: string; od?: string; dane?: unknown };
          if (!this.zamkniety && m.typ === 'wiadomosc' && m.od === 'komputer' && typeof m.dane === 'string') return this.odbierz(m.dane);
        })
        .catch(() => undefined); // wiadomość nie dla nas; czekamy na właściwą
    };
  }

  pytaj() {
    if (this.zamkniety) return;
    if (!this.ws) return this.polacz();
    const t = this.co();
    if (t !== null) this.wyslij(t);
  }

  wyslij(dane: string) {
    if (this.ws?.readyState === 1) this.ws.send(JSON.stringify({ dane }));
  }

  zamknij() {
    this.zamkniety = true;
    clearInterval(this.timer);
    this.ws?.close();
  }
}

/** Kod QR z adresu strony (`#kod=…`). Zwraca dostęp albo rzuca NieWpuszczono. */
export async function wejdzKodem(hash: string, kto: Kto, o: Opcje): Promise<Dostep> {
  const kod = czytajKod(hash);
  if (!kod) throw new NieWpuszczono('kod');
  const chwilowy = await nowyChwilowy();
  const g = await gosc(kto, chwilowy.publicKey);
  const klucz = await kluczKodu(kod);
  const powitanie = await zamknij(klucz, 'u2k', { typ: 'kod', wersja: WERSJA, ...polaGoscia(g) });
  return new Promise((gotowe, blad) => {
    const koniec = (f: () => void) => {
      clearTimeout(t);
      kanal.zamknij();
      f();
    };
    const t = setTimeout(() => koniec(() => blad(new NieWpuszczono('cisza'))), o.najdluzejMs ?? KOD_NAJDLUZEJ_MS);
    const kanal = new Kanal(kod.pokoj, o, () => powitanie, async (dane) => {
      if (dane.startsWith('{')) {
        const powod = powodZ((JSON.parse(dane) as { powod?: unknown }).powod);
        return koniec(() => blad(new NieWpuszczono(powod)));
      }
      const w = await otworz(klucz, 'k2u', dane);
      const komputer = zB64(String(w.komputer));
      if (!rowne(await odcisk(komputer), kod.odcisk)) return koniec(() => blad(new NieWpuszczono('obcy')));
      const d = jakoDostep(await otworz(await sesjaKodu(kod, g, chwilowy.privateKey, komputer, zB64(String(w.chwilowy))), 'k2u', String(w.dane)));
      koniec(() => gotowe(d));
    });
  });
}

/**
 * Prośba z czterema cyframi. `zglos` mówi kontu, że numer prośby jest nasz (bez tego komputer jej nie przyjmie).
 * Po wpuszczeniu stan to `sprawdz`: ekran pyta „Czy na komputerze widać, że się udało?”, a dostęp zapisujemy dopiero po
 * odpowiedzi. Gdyby ktoś w środku trafił cyfry, człowiek zobaczy, że na komputerze nic się nie stało.
 */
export class Prosba {
  readonly nr = hex(losowe(16));
  private kanal: Kanal | null = null;
  private los = losowe(32);
  private wymiana: { los: string; chwilowy: string; sesja: Uint8Array<ArrayBuffer> } | null = null;
  private odslon = '';
  private otwarcie = '';
  private koniecTimer: ReturnType<typeof setTimeout> | undefined;
  private skonczona = false;
  private komputer: AdresKomputera;
  private kto: Kto;
  private o: Opcje;
  private onStan: (s: StanProsby) => void;

  constructor(komputer: AdresKomputera, kto: Kto, o: Opcje, onStan: (s: StanProsby) => void) {
    this.komputer = komputer;
    this.kto = kto;
    this.o = o;
    this.onStan = onStan;
  }

  async zacznij(zglos: (nr: string) => Promise<void>): Promise<void> {
    this.onStan({ etap: 'laczy' });
    const chwilowy = await nowyChwilowy();
    const g = await gosc(this.kto, chwilowy.publicKey);
    const { nr, komputer } = this;
    this.otwarcie = JSON.stringify({ typ: 'prosba', nr, komputer: komputer.id, wersja: WERSJA, zobowiazanie: b64(await zobowiazanie(nr, komputer, g, this.los)), ...polaGoscia(g) });
    await zglos(nr);
    if (this.skonczona) return;
    this.koniecTimer = setTimeout(() => this.zakoncz({ etap: 'koniec', powod: this.wymiana ? 'wygasla' : 'cisza' }), this.o.najdluzejMs ?? PROSBA_NAJDLUZEJ_MS);
    this.kanal = new Kanal(komputer.pokoj, this.o, () => (this.wymiana ? this.odslon || JSON.stringify({ typ: 'stan', nr }) : this.otwarcie), (d) => this.odbierz(d, g, chwilowy.privateKey));
  }

  private async odbierz(dane: string, g: Gosc, nasz: CryptoKey) {
    const t = JSON.parse(dane) as Record<string, unknown>;
    if (this.skonczona || t.nr !== this.nr) return;
    if (t.typ === 'los') {
      const los = String(t.los);
      const chwilowy = String(t.chwilowy);
      // Klucz inny niż na koncie albo druga wartość do tej samej prośby: ktoś jest w środku.
      if (t.komputer !== b64(this.komputer.klucz) || (this.wymiana && (this.wymiana.los !== los || this.wymiana.chwilowy !== chwilowy))) return this.przerwij('zmiana');
      if (this.wymiana) return this.kanal?.wyslij(this.odslon);
      const losK = zB64(los);
      if (losK.length !== 32) return this.przerwij('zmiana');
      const u = await uzgodnij(this.nr, this.komputer, g, nasz, this.los, losK, zB64(chwilowy));
      this.wymiana = { los, chwilowy, sesja: u.sesja };
      this.odslon = JSON.stringify({ typ: 'odslon', nr: this.nr, los: b64(this.los) });
      this.kanal?.wyslij(this.odslon);
      this.onStan({ etap: 'cyfry', cyfry: u.cyfry });
    } else if (t.typ === 'czeka') {
      this.odslon = ''; // doszło; odtąd tylko pytamy o stan
    } else if (t.typ === 'dostep' && this.wymiana) {
      this.zakoncz({ etap: 'sprawdz', dostep: jakoDostep(await otworz(this.wymiana.sesja, 'k2u', String(t.dane))) });
    } else if (t.typ === 'koniec') this.zakoncz({ etap: 'koniec', powod: powodZ(t.powod) });
  }

  private przerwij(powod: PowodKonca) {
    this.kanal?.wyslij(JSON.stringify({ typ: 'anuluj', nr: this.nr }));
    this.zakoncz({ etap: 'koniec', powod });
  }

  /** Człowiek zrezygnował albo zamyka ekran. */
  anuluj() {
    if (!this.skonczona) this.przerwij('anulowana');
  }

  private zakoncz(s: StanProsby) {
    if (this.skonczona) return;
    this.skonczona = true;
    clearTimeout(this.koniecTimer);
    this.kanal?.zamknij();
    this.onStan(s);
  }
}
