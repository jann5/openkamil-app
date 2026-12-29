/*
 * Rozmowa z centralą o serwerach (/serwery/…) i to, co ta przeglądarka pamięta o zakupie.
 * Karty nie widzimy: płaci się na stronie Stripe. Klucz prywatny parowania powstaje tutaj i nie da się go wyjąć.
 */
import { useEffect, useState } from 'react';
import { jezyk, T } from '../i18n';
import { wOknie } from './apiAi';
import { czyKilkaMinut, poOdmowieZakupu } from './serwery';
import { detalDlaCzlowieka, wJezykuOkna } from './bledyApi';
import { para } from './telefon';
import { WLASNY_SERWER } from './wlasnyWlaczony';
import { b64, zB64 } from './telefonProtokol';
import { adresMojegoSerwera, adresSerwerow, adresStripe, adresZakupu, czytajOferte, czytajProbe, czytajSerwery, czytajStan, mozeKupowac, ofertaDla, OFERTA_WYLACZONA, poprawnaPara, type CoPolecenie, type Oferta, type Serwer, type StanSerwera, type ZakupZAplikacji } from './serwery';

const baza = () => adresSerwerow(wOknie(), location.origin);

/** Błąd z centrali: kod HTTP (0 = brak sieci) i nazwany powód, jeśli go podała. */
export class BladSerwerow extends Error {
  constructor(
    message: string,
    public readonly kod: number,
    public readonly powod: string | null = null,
    /** Poprzedni zakup z tej przeglądarki, o którym mówi odmowa. */
    public readonly zamowienie: string | null = null,
  ) {
    super(message);
    this.name = 'BladSerwerow';
  }
}
export const zamowienieZBledu = (e: unknown): string | null => (e instanceof BladSerwerow ? e.zamowienie : null);
export const powodBledu = (e: unknown): string | null => (e instanceof BladSerwerow ? e.powod : null);
export const kodBledu = (e: unknown): number => (e instanceof BladSerwerow ? e.kod : -1);
const nazwanyPowod = (e: unknown): boolean => e instanceof BladSerwerow && !!e.powod && Object.hasOwn(T.serwer.bledy.powody, e.powod);
export const tekstBledu = (e: unknown): string => (e instanceof BladSerwerow ? e.message : T.serwer.bledy.inny);

/** Zegar centrali z ostatniej odpowiedzi: komputer człowieka może mieć złą godzinę, a po niej liczymy ciszę serwera. */
let przesuniecie = 0;
export const teraz = () => Date.now() + przesuniecie;

/** Surowa odpowiedź, np. część paczki z danymi. */
export async function odpowiedz(sciezka: string, sygnal: AbortSignal): Promise<Response> {
  const r = await zapytaj(sciezka, { sygnal, bezLimitu: true });
  if (!r.ok) throw await odmowa(r);
  return r;
}

type Pytanie = { metoda?: 'GET' | 'POST'; cialo?: unknown; naglowki?: Record<string, string>; sygnal?: AbortSignal; bezLimitu?: boolean };
async function zapytaj(sciezka: string, o: Pytanie = {}): Promise<Response> {
  let r: Response;
  try {
    const sygnaly = [...(o.bezLimitu ? [] : [AbortSignal.timeout(15_000)]), ...(o.sygnal ? [o.sygnal] : [])];
    r = await fetch(`${baza()}${sciezka}`, {
      method: o.metoda ?? 'GET',
      cache: 'no-store',
      credentials: 'same-origin',
      // Z innego adresu (aplikacja na komputerze) własny nagłówek wywołałby pytanie wstępne, którego centrala nie obsługuje.
      headers: { ...(mozeKupowac(wOknie(), location.origin) ? { 'X-OpenKamil': '1' } : {}), 'Accept-Language': jezyk, ...(o.cialo === undefined ? {} : { 'Content-Type': 'application/json' }), ...o.naglowki },
      body: o.cialo === undefined ? undefined : JSON.stringify(o.cialo),
      signal: AbortSignal.any(sygnaly),
    });
  } catch {
    throw new BladSerwerow(T.serwer.bledy.siec, 0);
  }
  const zegar = Date.parse(r.headers.get('Date') ?? '');
  if (!Number.isNaN(zegar)) przesuniecie = zegar - Date.now();
  return r;
}

async function odmowa(r: Response): Promise<BladSerwerow> {
  const B = T.serwer.bledy;
  const e = ((await r.json().catch(() => null)) ?? {}) as { detail?: unknown; kod?: unknown; za_minut?: unknown; zamowienie?: unknown };
  const powod = typeof e.kod === 'string' ? e.kod : null;
  const nazwany = powod && Object.hasOwn(B.powody, powod) ? B.powody[powod as keyof typeof B.powody] : null;
  // „Kilka minut” mówimy tylko wtedy, gdy to prawda. Odmowa z własną nazwą niesie własny czas czekania, więc zostaje jej zdanie.
  const detal = wJezykuOkna(detalDlaCzlowieka(e.detail));
  const zCzasem = typeof e.za_minut === 'number' ? detal : null;
  const swoj = nazwany ?? zCzasem ?? (czyKilkaMinut(r.status, powod) ? B.zaCzesto : r.status >= 500 ? B.unas : null);
  return new BladSerwerow(swoj ?? detal ?? B.inny, r.status, powod, typeof e.zamowienie === 'string' ? e.zamowienie : null);
}

export async function pytaj(sciezka: string, o: Pytanie = {}): Promise<unknown> {
  const r = await zapytaj(sciezka, o);
  if (r.status === 204) return null;
  if (!r.ok) throw await odmowa(r);
  const d = (await r.json().catch(() => undefined)) as unknown;
  if (d === undefined) throw new BladSerwerow(T.serwer.bledy.inny, r.status);
  return d;
}

const pole = (d: unknown, nazwa: string): unknown => (d && typeof d === 'object' ? (d as Record<string, unknown>)[nazwa] : undefined);
const stripe = (d: unknown): string => {
  const a = adresStripe(pole(d, 'adres'));
  if (!a) throw new BladSerwerow(T.serwer.bledy.inny, -1);
  return a;
};

/* ---------- pamięć tej przeglądarki ---------- */

/** Zamówienie w toku: po powrocie ze Stripe i po zamknięciu okna wiemy, o co pytać. */
export type Zamowienie = { id: string; klucz: string; plan: string; adres: string; /** Kiedy powstała strona płatności. */ kiedy?: number; /** Numer kliknięcia w aplikacji, z której przyszedł ten zakup. */ klik?: string };
type Proba = { klucz: string; plan: string };
/** Ta przeglądarka jest sparowana z Kamilem na serwerze (a nie na czyimś komputerze). `wlasny`: to serwer człowieka, a nie
 *  kupiony u nas, więc nie ma numeru w centrali (`id` puste) i niczego o nim centrali nie pytamy. */
export type ParaSerwera = { id: string; pokoj: string; gotowe: boolean; wlasny?: true; nazwa?: string };

const K_ZAMOWIENIE = 'ok-serwer-zamowienie';
/** Zamówienia porzucone na rzecz nowego. Płatność mogła jednak dojść, więc trzymamy je, aż nowy zakup się uda. */
const K_POPRZEDNIE = 'ok-serwer-poprzednie';
const K_PROBA = 'ok-serwer-proba';
const K_PARA = 'ok-serwer-para';
const K_CEL = 'ok-serwer-cel';
const K_NA_PROBE = 'ok-serwer-na-probe';
const K_Z_APLIKACJI = 'ok-serwer-z-aplikacji';
const K_KROTKO = 'ok-serwer-krotko';

function czytaj<W>(k: string): W | null {
  try {
    const v = localStorage.getItem(k);
    return v ? (JSON.parse(v) as W) : null;
  } catch {
    return null;
  }
}
function zapisz(k: string, v: unknown) {
  try {
    if (v === null) localStorage.removeItem(k);
    else localStorage.setItem(k, JSON.stringify(v));
  } catch {
    /* pamięć zablokowana: droga działa dalej, tylko po odświeżeniu poprosimy o link z maila */
  }
}
export const zamowienie = () => czytaj<Zamowienie>(K_ZAMOWIENIE);
export function zapomnijZamowienie() {
  zapisz(K_ZAMOWIENIE, null);
  zapisz(K_POPRZEDNIE, null);
}
/** Centrala mówi, że poprzedni zakup jest opłacony albo czeka na bank. true = wracamy do niego, bez drugiej płatności. */
export function wrocDoZamowienia(id: string | null): boolean {
  const z = [zamowienie(), ...(czytaj<Zamowienie[]>(K_POPRZEDNIE) ?? [])].find((x) => x && (!id || x.id === id));
  if (!z) return false;
  zapisz(K_ZAMOWIENIE, z);
  zapisz(K_PROBA, null);
  return true;
}

/** Para z serwerem, o ile nadal jest tą, z którą rozmawia pilot (telefon mógł od tego czasu zeskanować kod z komputera). */
export function paraSerwera(): ParaSerwera | null {
  const p = czytaj<ParaSerwera>(K_PARA);
  return p && para()?.pokoj === p.pokoj ? p : null;
}
/** Serwer kupiony u nas: tylko o nim centrala coś wie. */
export function paraPlatnego(): ParaSerwera | null {
  const p = paraSerwera();
  return p?.wlasny ? null : p;
}
/** Serwer na sprzęcie człowieka. */
export function paraWlasnego(): ParaSerwera | null {
  const p = paraSerwera();
  return WLASNY_SERWER && p?.wlasny ? p : null;
}
/** Po sparowaniu z własnym serwerem: ta przeglądarka wie, że Kamil jest na serwerze i że nie na naszym. */
export function zapiszPareWlasnego(gotowe: boolean, nazwa?: string) {
  const p = para();
  if (p) zapiszPareSerwera({ id: '', pokoj: p.pokoj, gotowe, wlasny: true, ...(nazwa && { nazwa }) });
}
/** Ta przeglądarka była połączona z własnym serwerem, a teraz nie ma żadnej pary. */
export const odlaczonaOdWlasnego = () => WLASNY_SERWER && odlaczonaOdSerwera() && czytaj<ParaSerwera>(K_PARA)?.wlasny === true;
/** Ta przeglądarka była połączona z serwerem, a teraz nie ma żadnej pary: do Kamila wraca się przez „Twój serwer”, nie kodem z komputera. */
export const odlaczonaOdSerwera = () => para() === null && czytaj<ParaSerwera>(K_PARA) !== null;
/** Łączenie z serwerem albo pobieranie danych przerwane prośbą o link z maila: po kliknięciu linku wracamy dokładnie tam. */
const CEL_WAZNY_MS = 20 * 60_000;
export type Cel = { id: string; /** Brak = łączenie przeglądarki. */ co?: 'dane' };
export const zapamietajCel = (cel: Cel) => zapisz(K_CEL, { ...cel, kiedy: Date.now() });
export function wezCel(): Cel | null {
  const c = czytaj<Cel & { kiedy: number }>(K_CEL);
  zapisz(K_CEL, null);
  return c && Date.now() - c.kiedy < CEL_WAZNY_MS ? c : null;
}
export const zapiszPareSerwera = (p: ParaSerwera | null) => zapisz(K_PARA, p);

/* ---------- oferta ---------- */

let pytanieOOferte: Promise<Oferta> | null = null;
let ostatnia: Oferta | null = null;
let kiedyOferta = 0;
/** Zapamiętane, bo ?proba=1 ginie z adresu po powrocie ze Stripe. */
function naProbe(): boolean {
  const p = czytajProbe(location.search);
  if (p !== null) zapisz(K_NA_PROBE, p || null);
  return p ?? czytaj<boolean>(K_NA_PROBE) === true;
}
/** Oferta raz na wczytanie strony. Brak odpowiedzi = sprzedaż wyłączona, czyli dzisiejszy zapis na listę. */
function oferta(): Promise<Oferta> {
  pytanieOOferte ??= pytaj(`/oferta?jezyk=${jezyk}`)
    .then((d) => ofertaDla(czytajOferte(d), naProbe()))
    .catch(() => OFERTA_WYLACZONA)
    .then((o) => {
      kiedyOferta = Date.now();
      return (ostatnia = o);
    });
  return pytanieOOferte;
}
/** Pytamy od nowa, np. gdy zmieniły się dokumenty. */
export function odswiezOferte(): Promise<Oferta> {
  pytanieOOferte = null;
  return oferta();
}
/** Aplikacja bywa otwarta całymi dniami: przy wejściu do planów stara odpowiedź i „wyłączona” (także brak sieci) to za mało. */
const nieaktualna = () => ostatnia !== null && (ostatnia.sprzedaz === 'wylaczona' || Date.now() - kiedyOferta > 5 * 60_000);
/** null = jeszcze nie wiadomo. `swieza` = człowiek właśnie wchodzi do planów. */
export function useOferta(swieza = false): Oferta | null {
  const [o, setO] = useState<Oferta | null>(ostatnia);
  useEffect(() => {
    let zywy = true;
    void (swieza && nieaktualna() ? odswiezOferte() : oferta()).then((x) => zywy && setO(x));
    return () => {
      zywy = false;
    };
  }, [swieza]);
  return o;
}
/** Czy da się teraz kupić serwer. Dopóki nie wiadomo, nie zapraszamy do kupna. */
export function useSprzedaz(): boolean {
  const o = useOferta();
  return o !== null && o.sprzedaz !== 'wylaczona';
}

/* ---------- zakup i logowanie ---------- */

/** Adres e-mail zbiera dopiero strona Stripe, tutaj go nie znamy. Woła to dopiero ekran z obiema zaznaczonymi zgodami. `wersja` = dokumenty, które człowiek widział. */
export async function zamow(plan: string, wersja: string | null, czlowiek: string | null = null): Promise<Zamowienie> {
  try {
    return await zamowRaz(plan, wersja, czlowiek);
  } catch (e) {
    // Ten sam plan, ale inny język: centrala nie przyjmie starego klucza. Nowy bierzemy tylko, gdy tamto nie jest opłacone.
    // Zamówienie, któremu minął czas, na stary klucz odpowiada tak już zawsze: ponawiamy raz z nowym.
    const dalej = poOdmowieZakupu(powodBledu(e));
    if (!dalej) throw e;
    if (dalej === 'sprawdz' && !(await nieoplacone())) throw new BladSerwerow(T.serwer.bledy.inny, 409, 'zaplacone');
    zacznijOdNowa();
    // Odmowa ze starym kluczem przychodzi przed sprawdzeniem człowieka, więc ten sam żeton jest jeszcze nieużyty.
    return zamowRaz(plan, wersja, czlowiek);
  }
}
async function nieoplacone(): Promise<boolean> {
  const z = zamowienie();
  if (!z) return true; // strona płatności nigdy się tu nie otworzyła
  try {
    return (await stanZamowienia(z)).stan === 'czeka_na_platnosc';
  } catch (e) {
    if (kodBledu(e) === 404) return true;
    throw e;
  }
}
async function zamowRaz(plan: string, wersja: string | null, czlowiek: string | null): Promise<Zamowienie> {
  // Ten sam plan po zerwanym połączeniu to nadal to samo zamówienie: drugi klik nie zrobi drugiego zakupu.
  const stara = czytaj<Proba>(K_PROBA);
  const proba: Proba = stara?.plan === plan ? stara : { klucz: crypto.randomUUID(), plan };
  zapisz(K_PROBA, proba);
  const klik = zAplikacji()?.plan === plan ? zAplikacji()!.klik : undefined;
  const d = await pytaj('/zamowienia', { metoda: 'POST', cialo: { plan, jezyk, zgody: { regulamin: true, od_razu: true, ...(wersja ? { wersja } : {}) }, ...(czlowiek ? { sprawdzenie: czlowiek } : {}) }, naglowki: { 'Idempotency-Key': proba.klucz, ...(klik ? { 'X-Klikniecie': klik } : {}) } });
  const id = pole(d, 'id');
  const klucz = pole(d, 'klucz');
  if (typeof id !== 'string' || typeof klucz !== 'string') throw new BladSerwerow(T.serwer.bledy.inny, -1);
  const z: Zamowienie = { id, klucz, plan, adres: stripe(d), kiedy: Date.now(), ...(klik ? { klik } : {}) };
  zapisz(K_ZAMOWIENIE, z);
  return z;
}
/** Nowe zamówienie zamiast poprzedniego (zmiana planu, wygasłe zamówienie). */
export function zacznijOdNowa() {
  const z = zamowienie();
  zapisz(K_PROBA, null);
  zapisz(K_ZAMOWIENIE, null);
  if (z) zapisz(K_POPRZEDNIE, [z, ...(czytaj<Zamowienie[]>(K_POPRZEDNIE) ?? []).filter((x) => x.id !== z.id)].slice(0, 5));
}
export async function stanZamowienia(z: Zamowienie): Promise<{ stan: StanSerwera; dluzej: boolean }> {
  const d = await pytaj(`/zamowienia/${encodeURIComponent(z.id)}`, { naglowki: { 'X-Klucz': z.klucz } });
  const s = czytajStan(pole(d, 'stan'));
  if (!s) throw new BladSerwerow(T.serwer.bledy.inny, -1);
  if (s !== 'czeka_na_platnosc') zapisz(K_PROBA, null); // zapłacone: następne „Kup” to już nowy zakup
  return { stan: s, dluzej: pole(d, 'dluzej') === true };
}
export const wejdzZZamowienia = (z: Zamowienie) => pytaj(`/zamowienia/${encodeURIComponent(z.id)}/wejscie`, { metoda: 'POST', naglowki: { 'X-Klucz': z.klucz } });
export const poprosOLink = (email: string) => pytaj('/logowanie', { metoda: 'POST', cialo: { email, jezyk } });
export const wejdzKodem = (kod: string) => pytaj('/wejscie', { metoda: 'POST', cialo: { kod } });
export const wyjdz = () => pytaj('/wyjscie', { metoda: 'POST' });

/* ---------- „Zamów serwer” w aplikacji, zapłata w przeglądarce ---------- */

/** Aplikacja: zakup, który stąd wyszedł do przeglądarki. */
export const zakupZAplikacji = () => czytaj<ZakupZAplikacji>(K_Z_APLIKACJI);
export const zapiszZakupZAplikacji = (z: ZakupZAplikacji | null) => zapisz(K_Z_APLIKACJI, z);
export const serwerZAplikacji = (): boolean => zakupZAplikacji()?.oplacone === true;
export const linkDoZaplaty = (klik: string, plan: string) => adresZakupu(klik, plan, jezyk, naProbe());
export const linkDoSerwera = () => adresMojegoSerwera(jezyk);
/** null = w przeglądarce nikt jeszcze nie zamówił. */
export async function stanKlikniecia(klik: string): Promise<{ stan: StanSerwera; dluzej: boolean } | null> {
  try {
    const d = await pytaj('/zamowienia/klikniecie', { naglowki: { 'X-Klikniecie': klik } });
    const s = czytajStan(pole(d, 'stan'));
    if (!s) throw new BladSerwerow(T.serwer.bledy.inny, -1);
    return { stan: s, dluzej: pole(d, 'dluzej') === true };
  } catch (e) {
    if (kodBledu(e) === 404) return null;
    throw e;
  }
}

/** Przeglądarka: plan wybrany już w aplikacji. Tylko dla tej karty, bo w innych człowiek ogląda ofertę od początku. */
function zAplikacji(): { klik: string; plan: string } | null {
  try {
    return JSON.parse(sessionStorage.getItem(K_KROTKO) ?? 'null');
  } catch {
    return null;
  }
}
export const planZAplikacji = (): string | null => zAplikacji()?.plan ?? null;
/** Numer pójdzie razem z zamówieniem, więc aplikacja zapyta o nie tym samym numerem. Sam numer nie otwiera zamówienia: jest w linku. true = ten zakup już tu trwa. */
export function przyjmijKlik(klik: string, plan: string): boolean {
  try {
    sessionStorage.setItem(K_KROTKO, JSON.stringify({ klik, plan }));
  } catch {
    /* bez pamięci karty człowiek zobaczy pełny ekran zakupu */
  }
  if (zamowienie()?.klik === klik) return true;
  zacznijOdNowa();
  return false;
}

/* ---------- „Twój serwer” ---------- */

export async function moje(): Promise<Serwer[]> {
  const l = czytajSerwery(await pytaj('/moje'));
  if (!l) throw new BladSerwerow(T.serwer.bledy.inny, -1);
  return l;
}
export const moj = (id: string) => `/moje/${encodeURIComponent(id)}`;
export const adresPlatnosci = async (id: string) => stripe(await pytaj(`${moj(id)}/portal`, { metoda: 'POST' }));
/** Ta sama strona Stripe, ale od razu na pytaniu o rezygnację. */
export const adresRezygnacji = async (id: string) => stripe(await pytaj(`${moj(id)}/portal`, { metoda: 'POST', cialo: { co: 'rezygnacja' } }));
/** Strona płatności wznowienia. Po końcu abonamentu to nowa umowa, więc centrala chce tych samych zgód co przy zakupie. `wersja` = dokumenty, które człowiek widział. */
export const adresWznowienia = async (id: string, wersja: string | null = null) => {
  const adres = stripe(await pytaj(`${moj(id)}/wznow`, { metoda: 'POST', ...(wersja ? { cialo: { zgody: { regulamin: true, od_razu: true, wersja } } } : {}) }));
  // Po tej płatności człowiek wraca do „Twój serwer”, a nie na ekran pierwszego zakupu.
  zapomnijZamowienie();
  return adres;
};
/** Zdania zgód i cena do wznowienia, zawsze świeże. Obecny klient wznawia też wtedy, gdy nowym nie sprzedajemy, więc nie patrzymy na próbę. */
export const ofertaWznowienia = async (): Promise<Oferta> => czytajOferte(await pytaj(`/oferta?jezyk=${jezyk}`));
/** Nowy adres przy zamówieniu. Centrala od razu wysyła na niego link do serwera. */
export const zmienAdres = (id: string, email: string) => pytaj(`${moj(id)}/adres`, { metoda: 'POST', cialo: { email } });
export const wyslijPolecenie = (id: string, co: CoPolecenie) => pytaj(`${moj(id)}/polecenie`, { metoda: 'POST', cialo: { co } });

/** Odstąpienie od umowy w pierwszych 14 dniach. Drugie kliknięcie niczego nie powtarza. */
export const odstap = (id: string) => pytaj(`${moj(id)}/odstap`, { metoda: 'POST', cialo: {} });

/* ---------- parowanie z serwerem ---------- */

const PYTAJ_CO_MS = 2000;
const NAJDLUZEJ_MS = 3 * 60_000;
const czekaj = (ms: number, sygnal: AbortSignal) =>
  new Promise<void>((ok, nie) => {
    const t = setTimeout(ok, ms);
    sygnal.addEventListener('abort', () => (clearTimeout(t), nie(new BladSerwerow('', -1))), { once: true });
  });

/** Dane pary od serwera, zaszyfrowane kluczem tej przeglądarki. Zwraca tekst taki jak po „#para=” w kodzie QR. */
export async function sparujZSerwerem(id: string, sygnal: AbortSignal): Promise<string> {
  const klucze = await crypto.subtle.generateKey({ name: 'RSA-OAEP', modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: 'SHA-256' }, false, ['encrypt', 'decrypt']);
  const publiczny = b64(new Uint8Array(await crypto.subtle.exportKey('spki', klucze.publicKey)));
  const numer = pole(await pytaj(`${moj(id)}/parowanie`, { metoda: 'POST', cialo: { klucz_publiczny: publiczny }, sygnal }), 'numer');
  if (typeof numer !== 'string' || !numer) throw new BladSerwerow(T.serwer.bledy.inny, -1);
  const koniec = Date.now() + NAJDLUZEJ_MS;
  for (;;) {
    await czekaj(PYTAJ_CO_MS, sygnal);
    let dane: unknown = null;
    try {
      dane = pole(await pytaj(`${moj(id)}/parowanie/${encodeURIComponent(numer)}`, { sygnal }), 'dane');
    } catch (e) {
      // Chwilowy brak sieci albo kłopot po stronie centrali: pytamy dalej do końca czasu. Reszta to odpowiedź „nie”.
      // Nazwany powód (za dużo urządzeń, serwer wstrzymany albo milczy) kończy czekanie, bo samo się nie zmieni.
      if (nazwanyPowod(e) || (kodBledu(e) > 0 && kodBledu(e) < 500 && kodBledu(e) !== 429)) throw e;
    }
    if (typeof dane === 'string' && dane) {
      const jawne = await crypto.subtle.decrypt({ name: 'RSA-OAEP' }, klucze.privateKey, zB64(dane)).catch(() => null);
      const t = jawne ? new TextDecoder().decode(jawne) : '';
      if (!poprawnaPara(t)) throw new BladSerwerow(T.serwer.bledy.inny, -1);
      return t;
    }
    if (Date.now() > koniec) throw new BladSerwerow(T.serwer.parowanie.zaDlugo, 408);
  }
}
