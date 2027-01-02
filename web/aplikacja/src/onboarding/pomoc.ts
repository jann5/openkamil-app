/*
 * Osoba z zespołu pomaga Kamilowi na serwerze bez parowania: jednorazowy link ze Slacka (`#pomoc=…`) otwiera tylko okno
 * z jej prośbą. Klucz z linku służy raz, do wymiany kluczy (ECDH P-256); obraz strony i wpisane hasło idą kluczem,
 * którego w linku nie ma. Druga strona: src/openkamil/przegladarka/goscie.py i telefon.py.
 */
import { ZerwanePolaczenie, odpowiedzOkna, type JakiObraz, type Klatka, type Ruch } from '../app/przejecieZdalnie.ts';
import { jezyk, T } from '../i18n/index.ts';
import { b64, odszyfruj, szyfruj, zB64, type KluczPary } from './telefonProtokol.ts';
import { CZEKAJ_NA_PRZYJECIE_MS, nastepnaPrzerwa, PIERWSZA_PRZERWA_MS } from './telefonStan.ts';

export type Wejscie = KluczPary & { bilet: string };
/** Tym rozmawia okno z przeglądarką Kamila: sparowany telefon (pilot) albo jednorazowe wejście. */
export type KanalOkna = {
  klatkaOkna: (bilet: string, mam: string, jaki?: JakiObraz) => Promise<Klatka>;
  /** `raz`: znak tego ruchu. Ponowiony po zerwanym połączeniu nie wykona się drugi raz. */
  ruchOkna: (bilet: string, nr: number, ruch: Ruch, raz?: string) => Promise<void>;
  koniecOkna: (bilet: string, stan: 'zrobione' | 'anulowane') => Promise<void>;
};

/** Zostaje w adresie: gdy ktoś otworzy go jeszcze raz w innej przeglądarce, Kamil powie, jak dostać nowy. */
export function pomocZHasza(hasz: string): Wejscie | null {
  const m = hasz.match(/^#pomoc=([0-9a-f]{32})\.([0-9a-f]{16})\.([A-Za-z0-9_-]{43})\.([A-Za-z0-9_-]{20,64})$/);
  return m && { pokoj: m[1], urz: m[2], klucz: m[3], bilet: m[4] };
}

const ECDH = { name: 'ECDH', namedCurve: 'P-256' } as const;
export const nowaPara = () => crypto.subtle.generateKey(ECDH, false, ['deriveBits']);
export const publiczny = async (p: CryptoKeyPair) => b64(new Uint8Array(await crypto.subtle.exportKey('raw', p.publicKey)));

/** Klucz sesji, ten sam co w goscie.przywitaj: HKDF-SHA256 z uzgodnionego sekretu, solą jest klucz z linku. */
export async function kluczSesji(w: KluczPary, moja: CryptoKeyPair, ich: string): Promise<string> {
  const obcy = await crypto.subtle.importKey('raw', zB64(ich), ECDH, false, []);
  const sekret = await crypto.subtle.deriveBits({ name: 'ECDH', public: obcy }, moja.privateKey, 256);
  const hkdf = await crypto.subtle.importKey('raw', sekret, 'HKDF', false, ['deriveBits']);
  const info = new TextEncoder().encode(`openkamil-gosc|${w.pokoj}|${w.urz}`);
  return b64(new Uint8Array(await crypto.subtle.deriveBits({ name: 'HKDF', hash: 'SHA-256', salt: zB64(w.klucz), info }, hkdf, 256)));
}

/** Pamięć tej jednej karty: odświeżenie strony nie zużywa linku drugi raz. */
type Pamiec = Pick<Storage, 'getItem' | 'setItem'>;
type Czeka = { gotowe: (o: Record<string, unknown>) => void; zerwane?: () => void };
const noweId = () => b64(crypto.getRandomValues(new Uint8Array(12)));

export class Pomoc implements KanalOkna {
  private w: Wejscie;
  private adres: string;
  private pamiec: Pamiec | null;
  private czekajMs: number;
  private ws: WebSocket | null = null;
  private otwarte: Promise<WebSocket> | null = null;
  private moja = nowaPara();
  private sesja: string | null = null;
  private powitanie: Promise<string> | null = null;
  private czekaja = new Map<string, Czeka>();
  private przerwa = PIERWSZA_PRZERWA_MS;
  private nieWczesniej = 0;

  constructor(w: Wejscie, adres: string, pamiec: Pamiec | null, czekajMs = CZEKAJ_NA_PRZYJECIE_MS) {
    this.w = w;
    this.adres = adres;
    this.pamiec = pamiec;
    this.czekajMs = czekajMs;
    try {
      this.sesja = pamiec?.getItem(this.schowek) || null;
    } catch {
      /* pamięć zablokowana: link zadziała do odświeżenia */
    }
  }

  private get schowek() {
    return `ok-pomoc-${this.w.urz}`;
  }

  klatkaOkna = async (bilet: string, mam: string, jaki?: JakiObraz) => odpowiedzOkna<Klatka>(await this.zapytaj('okno_klatka', { bilet, mam, ...jaki }));
  ruchOkna = async (bilet: string, nr: number, ruch: Ruch, raz?: string) => void odpowiedzOkna(await this.zapytaj('okno_ruch', { bilet, nr, ruch, raz }));
  koniecOkna = async (bilet: string, stan: 'zrobione' | 'anulowane') => void odpowiedzOkna(await this.zapytaj('okno_koniec', { bilet, stan }));

  zamknij() {
    const ws = this.ws;
    this.ws = this.otwarte = null;
    ws?.close();
  }

  private polacz(): Promise<WebSocket> {
    if (this.otwarte) return this.otwarte;
    const otwarte = (async () => {
      const zaMs = this.nieWczesniej - Date.now();
      if (zaMs > 0) await new Promise((r) => setTimeout(r, zaMs));
      return new Promise<WebSocket>((ok, zle) => {
        const ws = new WebSocket(`${this.adres}/${this.w.pokoj}?rola=telefon&urzadzenie=${this.w.urz}`);
        this.ws = ws;
        ws.onopen = () => {
          this.przerwa = PIERWSZA_PRZERWA_MS;
          ok(ws);
        };
        ws.onmessage = (e) => void this.odbierz(String(e.data));
        ws.onclose = () => {
          if (this.ws === ws) {
            this.ws = this.otwarte = null;
            this.nieWczesniej = Date.now() + this.przerwa;
            this.przerwa = nastepnaPrzerwa(this.przerwa);
            for (const c of [...this.czekaja.values()]) c.zerwane?.();
          }
          zle(new Error('ws'));
        };
      });
    })();
    this.otwarte = otwarte;
    return otwarte;
  }

  private async odbierz(surowe: string) {
    try {
      const m = JSON.parse(surowe) as { typ?: string; od?: string; dane?: string };
      if (m.typ !== 'wiadomosc' || m.od !== 'komputer' || typeof m.dane !== 'string') return;
      for (const klucz of [this.sesja, this.w.klucz]) {
        if (!klucz) continue;
        const o = await odszyfruj({ ...this.w, klucz }, m.dane).catch(() => null);
        if (o) return this.czekaja.get(`${klucz === this.w.klucz ? 'link' : 'sesja'}:${String(o.id)}`)?.gotowe(o);
      }
    } catch {
      /* nie dla nas */
    }
  }

  private async wyslij(rodzaj: 'link' | 'sesja', klucz: string, tresc: Record<string, unknown>) {
    const id = noweId();
    const nr = `${rodzaj}:${id}`;
    let zegar: ReturnType<typeof setTimeout> | undefined;
    try {
      return await new Promise<Record<string, unknown>>((gotowe, zle) => {
        const zerwane = () => zle(new ZerwanePolaczenie(T.przejmij.zdalnie.cisza));
        zegar = setTimeout(() => {
          this.ws?.close(); // martwe połączenie wygląda jak cisza: następne pytanie otworzy nowe
          zerwane();
        }, this.czekajMs + (Number(tresc.czekaj) || 0));
        // Powitanie czeka do końca czasu: link działa raz, więc nie ponawiamy go od razu po zerwaniu.
        this.czekaja.set(nr, { gotowe, zerwane: rodzaj === 'sesja' ? zerwane : undefined });
        this.polacz()
          .then(async (ws) => ws.send(JSON.stringify({ dane: await szyfruj({ ...this.w, klucz }, { id, czas: Date.now(), jezyk, ...tresc }) })))
          .catch(zerwane);
      });
    } finally {
      clearTimeout(zegar);
      this.czekaja.delete(nr);
    }
  }

  private przywitaj(): Promise<string> {
    this.powitanie ??= (async () => {
      const moja = await this.moja;
      const o = odpowiedzOkna<{ klucz?: unknown }>(await this.wyslij('link', this.w.klucz, { typ: 'gosc', klucz: await publiczny(moja) }));
      const sesja = await kluczSesji(this.w, moja, String(o.klucz ?? ''));
      this.sesja = sesja;
      try {
        this.pamiec?.setItem(this.schowek, sesja);
      } catch {
        /* pamięć zablokowana */
      }
      return sesja;
    })().finally(() => (this.powitanie = null));
    return this.powitanie;
  }

  private async zapytaj(typ: string, pola: Record<string, unknown>) {
    const sesja = this.sesja ?? (await this.przywitaj());
    return this.wyslij('sesja', sesja, { typ, ...pola });
  }
}
