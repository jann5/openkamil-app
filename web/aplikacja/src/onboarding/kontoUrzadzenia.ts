/*
 * To urządzenie na koncie OpenKamil (web/konto-worker) i jego klucz podpisu. Konto jest książką adresową: mówi, które
 * komputery są moje, a o dostępie decyduje komputer (noweUrzadzenie.ts).
 */
import { jezyk } from '../i18n';
import { apiAi, BladApi, wOknie, type DoUsuniecia, type KontoKomputera, type KontoZalozone, type PoUsunieciuKonta, type PoZmianieMaila } from './apiAi';
import { bladPilota, pilot, zapiszDostep } from './telefon';
import { losowe, hex, nowyPodpis, podpisz, publiczny, type Decyzja } from './urzadzeniaProtokol';
import { b64 } from './telefonProtokol';
import type { Dostep } from './noweUrzadzenie';

/** Ten sam adres co `konto_url` w config.py. */
export const KONTO = 'https://openkamil.com/konto/';
const KLUCZ_KONTA = 'ok-konto-openkamil'; // „ok-konto” to wybrane konto AI (app/kontaAi.ts)
const KLUCZ_ZNAKU = 'ok-urzadzenie-znak';

type Rodzaj = 'telefon' | 'przegladarka';
type Wejscie = { sesja: string; urzadzenie: string; mail: string };
export type KomputerNaKoncie = { id: string; nazwa: string; ostatnio: string; zalogowane: boolean; ten: boolean; serwer: boolean; odlaczony: boolean; adres: string | null };
export type UrzadzenieNaKoncie = { id: string; nazwa: string; rodzaj: string; ostatnio: string; zalogowane: boolean; ten: boolean; wejscie: string };

/** W aplikacji na komputerze sesję konta trzyma jej program. Okno wie tylko, czyje to konto i który to wpis na liście. */
let kontoOkna: Wejscie | null = null;
/** Oddaje prośby o usunięcie konta założonego na tym komputerze. */
export async function wczytajKontoOkna(): Promise<{ usuniecia: DoUsuniecia[]; zalozone: KontoZalozone | null }> {
  const s = await apiAi.okno.stan();
  kontoOkna = s.mail && s.urzadzenie ? { sesja: '', urzadzenie: s.urzadzenie, mail: s.mail } : null;
  return { usuniecia: s.usuniecia ?? [], zalozone: s.zalozone ?? null };
}

export function kontoTutaj(): Wejscie | null {
  if (wOknie()) return kontoOkna;
  try {
    return JSON.parse(localStorage.getItem(KLUCZ_KONTA) ?? 'null') as Wejscie | null;
  } catch {
    return null;
  }
}

/** Stały, losowy znak tej przeglądarki: po ponownym zalogowaniu wraca na swoje miejsce na liście. */
function znak(): string {
  let z = localStorage.getItem(KLUCZ_ZNAKU);
  if (!z) localStorage.setItem(KLUCZ_ZNAKU, (z = hex(losowe(32))));
  return z;
}

async function zapytaj<T>(metoda: 'GET' | 'POST', sciezka: string, cialo?: unknown): Promise<T> {
  if (wOknie())
    return apiAi.okno.konto<T>(metoda, sciezka, cialo).catch((e: unknown) => {
      // Koniec sesji: wylogowanie albo konto, którego już nie ma. Program też już o tym wie.
      if (e instanceof BladApi && (e.krok === 'wylogowano' || e.krok === 'zaloguj')) kontoOkna = null;
      throw e;
    });
  const sesja = kontoTutaj()?.sesja;
  let r: Response;
  try {
    r = await fetch(`${KONTO}${sciezka}?jezyk=${jezyk}`, {
      method: metoda,
      headers: { 'X-OpenKamil': '1', ...(cialo !== undefined ? { 'Content-Type': 'application/json' } : {}), ...(sesja ? { Authorization: `Bearer ${sesja}` } : {}) },
      body: cialo === undefined ? undefined : JSON.stringify(cialo),
    });
  } catch {
    throw Object.assign(new Error('siec'), { kod: 'siec' });
  }
  const d = (await r.json().catch(() => ({}))) as { detail?: string; kod?: string };
  if (r.ok) return d as T;
  if (r.status === 401) localStorage.removeItem(KLUCZ_KONTA); // klucza i rozmów z komputerem to nie rusza
  throw Object.assign(bladPilota(d.detail ?? ''), { kod: d.kod ?? 'awaria' });
}

const opis = (nazwa: string, rodzaj: Rodzaj) => ({ znak: znak(), rodzaj, nazwa });
async function wejdz(sciezka: string, cialo: unknown): Promise<Wejscie> {
  const w = await zapytaj<Wejscie>('POST', sciezka, cialo);
  localStorage.setItem(KLUCZ_KONTA, JSON.stringify({ sesja: w.sesja, urzadzenie: w.urzadzenie, mail: w.mail }));
  return w;
}

/** `warunki`: pod przyciskiem jest zdanie o warunkach konta. Konto zapisze przyjętą wersję i czas dopiero po udanym wejściu. */
export const wyslijKod = (email: string) => zapytaj<{ proba: string; wazny_s: number; nowy_za_s: number }>('POST', 'kod', { email, jezyk, warunki: true });
export const wejdzKodemZMaila = (proba: string, kod: string, nazwa: string, rodzaj: Rodzaj) => wejdz('wejscie', { proba, kod, urzadzenie: opis(nazwa, rodzaj) });
export type MojeKonto = { mail: string; komputery: KomputerNaKoncie[]; urzadzenia: UrzadzenieNaKoncie[] } & Pick<KontoKomputera, 'potwierdza' | 'zmiana'>;
export async function moje(): Promise<MojeKonto> {
  const m = await zapytaj<MojeKonto>('GET', 'moje');
  zapamietajMail(m.mail); // mail mógł się zmienić na innym urządzeniu
  return m;
}
function zapamietajMail(mail: string) {
  const k = kontoTutaj();
  if (!k || !mail || k.mail === mail) return;
  if (wOknie()) kontoOkna = { ...k, mail };
  else localStorage.setItem(KLUCZ_KONTA, JSON.stringify({ ...k, mail }));
}

/* Zmiana maila i usunięcie konta. W aplikacji podpisuje je jej program. Telefon podpisu nie ma, więc zadziała to z niego
 * od razu nigdy: konto czeka 7 dni, a z komputerem, który je założył, także na 21 dni jego ciszy (tylko usunięcie). */
export const zmienMail = (nowy: string) => (wOknie() ? apiAi.urzadzenia.zmienMail(nowy, jezyk) : zapytaj<{ wazny_s: number }>('POST', 'mail', { nowy, jezyk }));
export async function potwierdzMail(kod: string): Promise<PoZmianieMaila> {
  const w = wOknie() ? await apiAi.urzadzenia.potwierdzMail(kod, jezyk) : await zapytaj<PoZmianieMaila>('POST', 'mail/kod', { kod });
  if (w.mail) zapamietajMail(w.mail);
  return w;
}
export async function usunKonto(): Promise<PoUsunieciuKonta> {
  const w = wOknie() ? await apiAi.urzadzenia.usunKonto(jezyk) : await zapytaj<PoUsunieciuKonta>('POST', 'usun-konto', { jezyk });
  if (w.usuniete) zapomnijKonto();
  return w;
}
export const odwolajZmiane = () => (wOknie() ? apiAi.urzadzenia.odwolajZmiane() : zapytaj<unknown>('POST', 'zmiana/odwolaj', {}));
export const zglosProsbe = (komputer: string) => async (nr: string) => void (await zapytaj('POST', 'prosba', { komputer, nr }));
export const wylogujWszedzie = () => zapytaj('POST', 'wyloguj-wszedzie', {});
export const odlaczNaKoncie = (id: string) => zapytaj('POST', `urzadzenia/${id}/odlacz`, {});
export async function wyloguj(): Promise<void> {
  await zapytaj('POST', 'wyloguj', {});
  zapomnijKonto();
}
/** Ta przeglądarka przestaje znać konto. Dostępu do komputera to nie rusza. */
export const zapomnijKonto = () => {
  kontoOkna = null;
  localStorage.removeItem(KLUCZ_KONTA);
};

/** Zapisuje dostęp z kodu QR albo z cyfr (tu dopiero po „Tak, widać”) i wchodzi na konto, jeśli komputer dał wejście. */
export async function przyjmijDostep(d: Dostep, nazwa: string, rodzaj: Rodzaj): Promise<void> {
  zapiszDostep(d);
  if (d.wpust && !kontoTutaj()) await wejdz('wejscie-qr', { wpust: d.wpust, urzadzenie: opis(nazwa, rodzaj) }).catch(() => undefined); // bez konta telefon też działa
}

/* ---------- klucz podpisu tej przeglądarki ---------- */

const baza = () =>
  new Promise<IDBDatabase>((gotowe, blad) => {
    const z = indexedDB.open('ok-urzadzenie', 1);
    z.onupgradeneeded = () => z.result.createObjectStore('klucze');
    z.onsuccess = () => gotowe(z.result);
    z.onerror = () => blad(z.error);
  });

const wBazie = <T,>(b: IDBDatabase, tryb: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest<T>) =>
  new Promise<T>((gotowe, blad) => {
    const t = b.transaction('klucze', tryb);
    const z = f(t.objectStore('klucze'));
    t.oncomplete = () => gotowe(z.result);
    t.onerror = t.onabort = () => blad(t.error);
  });

let para: Promise<CryptoKeyPair> | null = null;
/** Klucz, którym ta przeglądarka podpisuje decyzje. Prywatnej części nie da się z niej wyjąć. */
export function kluczPodpisu(): Promise<CryptoKeyPair> {
  para ??= (async () => {
    const nowa = await nowyPodpis();
    try {
      const b = await baza();
      // Druga karta mogła zapisać swój chwilę wcześniej: wtedy obie używają tamtego.
      await wBazie(b, 'readwrite', (s) => s.add(nowa, 'podpis')).catch(() => undefined);
      return (await wBazie<CryptoKeyPair | undefined>(b, 'readonly', (s) => s.get('podpis'))) ?? nowa;
    } catch {
      return nowa; // pamięć zablokowana: dostęp zadziała, tylko o innych urządzeniach stąd nie zdecydujesz
    }
  })();
  return para;
}

/* ---------- rozmowa z komputerem o urządzeniach ---------- */

export type UrzadzenieNaKomputerze = { id: string; nazwa: string; dodano: string; ostatnio: string | null; zaufane: boolean; wstrzymane: boolean; prosi: boolean; klucz_czeka: string | null; konto: string | null };
export type ProsbaNaKomputerze = { nr: string; nazwa: string; stan: 'czeka' | 'przerwana' | 'wpuszczone' | 'koniec'; powod: string; zostalo_prob: number; zostalo_s: number };
export type ListaKomputera = { komputer: string; ten: string; zaufane: boolean; urzadzenia?: UrzadzenieNaKomputerze[]; prosby?: ProsbaNaKomputerze[] };

export const listaUrzadzen = () => pilot.urzadzenia('lista') as unknown as Promise<ListaKomputera>;

/** Podpisana decyzja o prośbie albo innym urządzeniu. Każde wywołanie to nowy, jednorazowy numer. */
export async function zdecyduj(co: Decyzja['co'], kogo: string, dodatek: { cyfry?: string; klucz?: string } = {}) {
  const l = await listaUrzadzen();
  const d: Decyzja = { co, kto: l.ten, kogo, komputer: l.komputer, ...dodatek };
  const { privateKey } = await kluczPodpisu();
  const wynik = () => podpisz(privateKey, d).then((decyzja) => pilot.urzadzenia('decyzja', { decyzja }));
  const naKoncie = co === 'odlacz' ? l.urzadzenia?.find((u) => u.id === kogo)?.konto : null;
  // Odłączenie idzie też przez konto, osobnym podpisem, bo tam kończy się sesja tamtego urządzenia.
  if (naKoncie && kontoTutaj()) await zapytaj('POST', `urzadzenia/${naKoncie}/odlacz`, { podpis: await podpisz(privateKey, d) }).catch(() => undefined);
  const w = await wynik();
  // Konto mogło powiedzieć komputerowi pierwsze i wpisu już nie ma. Człowiek chciał odłączyć, więc się udało.
  return co === 'odlacz' && (w as { kod?: string }).kod === 'nie_ma' ? { ok: true } : w;
}

let zgloszone = false;
/** Mówi komputerowi, jakim kluczem podpisuje ten telefon i którym wpisem jest na koncie. Raz na otwarcie strony. */
export async function zglosSie(): Promise<void> {
  if (zgloszone) return;
  zgloszone = true;
  try {
    if (wOknie()) await wczytajKontoOkna();
    await pilot.urzadzenia('klucz', { klucz: b64(await publiczny((await kluczPodpisu()).publicKey)) });
    const k = kontoTutaj();
    if (k) await pilot.urzadzenia('konto', { konto: k.urzadzenie });
  } catch {
    zgloszone = false; // przy następnym połączeniu
  }
}
