/* Surowe odpowiedzi konta i komputera zamienione na to, co człowiek widzi: zdania o błędach, nazwy i jedna lista urządzeń. */
import { kiedy } from '../app/plikiZlecenia.ts';
import { LOKALIZACJA, T } from '../i18n/index.ts';
import type { ZmianaKonta } from '../onboarding/apiAi';
import { trescBledu } from '../onboarding/bledyApi.ts';
import type { UrzadzenieNaKomputerze } from '../onboarding/kontoUrzadzenia';
import type { PowodKonca } from '../onboarding/noweUrzadzenie';
import { stanZmiany, type BladLogowania, type KomputerKonta, type Rodzaj } from './typy.ts';

/* ---------- błędy ---------- */

/** Kod błędu konta. Okno dostaje go od Kamila w `krok`, telefon prosto z konta w `kod`. */
export function kodBledu(e: unknown): string {
  const b = e as { krok?: unknown; kod?: unknown } | null;
  return typeof b?.krok === 'string' ? b.krok : typeof b?.kod === 'string' ? b.kod : 'awaria';
}

export function bladLogowania(e: unknown, ekran: 'mail' | 'kod'): BladLogowania {
  const { mail, kod, bledy } = T.kontoKamila;
  const k = kodBledu(e);
  if (k === 'siec' || k === 'poczta') return { kod: k, tekst: bledy[k] };
  // Tylko konto wie, za ile minut można znowu, więc zostaje jego zdanie.
  if (k === 'za_duzo_prob') return { kod: 'limit', tekst: (e as Error).message || bledy.awaria };
  if (ekran === 'mail') {
    if (k === 'email') return { kod: 'zly', tekst: mail.zly };
  } else {
    if (k === 'zly' || k === 'wygasl' || k === 'proby') return { kod: k, tekst: kod[k] };
    if (k === 'proba') return { kod: 'wygasl', tekst: kod.wygasl }; // konto nie zna już tej próby, pomoże tylko nowy kod
  }
  return { kod: 'awaria', tekst: bledy.awaria };
}

/** Zmiana maila albo usunięcie konta. Konto samo pisze, co się stało i gdzie to zrobić; okno dodaje tylko zdania o sieci i poczcie. */
export function bladZmiany(e: unknown): { martwy: boolean; tekst: string } {
  const { bledy, kod, ustawienia } = T.kontoKamila;
  const k = kodBledu(e);
  if (k === 'siec' || k === 'poczta') return { martwy: false, tekst: bledy[k] };
  // Po tych trzech kod z maila już nie zadziała i pomoże tylko nowy.
  if (k === 'wygasl' || k === 'proba') return { martwy: true, tekst: kod.wygasl };
  if (k === 'proby') return { martwy: true, tekst: kod.proby };
  if (k === 'zly') return { martwy: false, tekst: kod.zly };
  return { martwy: false, tekst: trescBledu(e, ustawienia.nieUdalo) };
}

/** Dlaczego nowe urządzenie nie weszło i co zrobić dalej. `droga`: skan kodu QR albo cztery cyfry. */
export function koniecDrogi(powod: PowodKonca, droga: 'qr' | 'cyfry'): { tytul: string; opis: string } {
  const { telefon: Q, potwierdz: P } = T.kontoKamila;
  if (droga === 'qr') {
    if (powod === 'kod' || powod === 'cisza' || powod === 'pelno' || powod === 'wersja' || powod === 'obcy') return Q.bledy[powod];
    return { tytul: Q.zuzyty, opis: Q.zuzytyIntro };
  }
  const K = P.koniec;
  switch (powod) {
    case 'odrzucona':
      return K.odmowa;
    case 'pomylki':
    case 'limit':
    case 'cisza':
    case 'wersja':
    case 'pelno':
    case 'konto':
      return K[powod];
    case 'zmiana':
    case 'obcy':
      return K.zmiana;
    default:
      return K.wygasla;
  }
}

/* ---------- nazwa tego urządzenia ---------- */

export function opisUrzadzenia(ua: string, dotyk: number): { nazwa: string; rodzaj: Exclude<Rodzaj, 'komputer'> } {
  const N = T.kontoKamila.nazwy;
  if (/iPhone|iPod/.test(ua)) return { nazwa: N.iphone, rodzaj: 'telefon' };
  // iPad przedstawia się jak Mac, zdradza go tylko ekran dotykowy.
  if (/iPad/.test(ua) || (/Macintosh/.test(ua) && dotyk > 1)) return { nazwa: N.ipad, rodzaj: 'telefon' };
  if (/Android.*Mobile/.test(ua)) return { nazwa: N.android, rodzaj: 'telefon' };
  const jaka = /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : N.inna;
  const system = /Windows/.test(ua) ? 'Windows' : /Macintosh/.test(ua) ? 'Mac' : /CrOS/.test(ua) ? 'ChromeOS' : /Android/.test(ua) ? 'Android' : /Linux/.test(ua) ? 'Linux' : '';
  return { nazwa: N.przegladarka(jaka, system), rodzaj: 'przegladarka' };
}
export const toUrzadzenie = () => opisUrzadzenia(navigator.userAgent, navigator.maxTouchPoints);

/* ---------- lista komputerów i urządzeń ---------- */

/** Komputer odzywa się do konta co kilka minut. */
const WLACZONY_MS = 7 * 60_000;
const czas = (iso: string | null | undefined) => (iso ? Date.parse(iso) || 0 : 0);
const opisCzasu = (ms: number, teraz: number) => (ms ? kiedy(ms / 1000, new Date(teraz)) : '');

type KomputerZKonta = { id: string; nazwa: string; ostatnio: string | null; ten: boolean; serwer: boolean; odlaczony: boolean };
export type UrzadzenieZKonta = { id: string; nazwa: string; rodzaj: string; ostatnio: string; zalogowane: boolean; wejscie: string | null };

export const komputeryKonta = (lista: KomputerZKonta[], teraz = Date.now()): KomputerKonta[] =>
  lista
    .filter((k) => !k.odlaczony)
    .map((k) => ({ id: k.id, nazwa: k.nazwa, serwer: k.serwer, ten: k.ten, wlaczony: k.ten || teraz - czas(k.ostatnio) < WLACZONY_MS, ostatnio: opisCzasu(czas(k.ostatnio), teraz) }));

/** Jedno urządzenie na liście. `id`: wpis na komputerze, `konto`: wpis na koncie; jedno z nich może być puste. */
export type Pozycja = {
  id: string | null;
  konto: string | null;
  nazwa: string;
  rodzaj: Rodzaj;
  ostatnio: string;
  wejscie: 'qr' | 'mail' | null;
  ten: boolean;
  wstrzymane: boolean;
  prosi: boolean;
  /** Klucz, który człowiek może potwierdzić na komputerze („To mój telefon”). */
  klucz: string | null;
};

/** Komputer wie, kto ma dostęp, a konto, skąd to urządzenie i kiedy było. To samo urządzenie ma być na liście raz. */
export function polaczListy(naKomputerze: UrzadzenieNaKomputerze[], naKoncie: UrzadzenieZKonta[], ten: { id?: string; konto?: string } = {}, teraz = Date.now(), /** Komputery z konta: jeden z nich może być oknem tego Kamila. */ komputery: { id: string; ostatnio: string | null }[] = []): Pozycja[] {
  const rodzaj = (r: string | undefined): Rodzaj => (r === 'przegladarka' ? 'przegladarka' : 'telefon');
  const wejscie = (w: string | null | undefined) => (w === 'qr' || w === 'mail' ? w : null);
  const zKonta = new Map(naKoncie.map((u) => [u.id, u]));
  const lista = naKomputerze.map((u): Pozycja => {
    const k = u.konto ? zKonta.get(u.konto) : undefined;
    if (k) zKonta.delete(k.id);
    const okno = k ? undefined : komputery.find((x) => x.id === u.konto);
    return {
      id: u.id,
      konto: u.konto,
      nazwa: u.nazwa || k?.nazwa || T.kontoKamila.nazwy.nowe,
      rodzaj: okno ? 'komputer' : rodzaj(k?.rodzaj),
      ostatnio: opisCzasu(Math.max(czas(u.ostatnio), czas((k ?? okno)?.ostatnio)), teraz),
      wejscie: okno ? 'mail' : wejscie(k?.wejscie),
      ten: u.id === ten.id,
      wstrzymane: u.wstrzymane,
      prosi: u.prosi,
      klucz: u.zaufane ? null : u.klucz_czeka,
    };
  });
  for (const k of zKonta.values())
    if (k.zalogowane)
      lista.push({ id: null, konto: k.id, nazwa: k.nazwa || T.kontoKamila.nazwy.nowe, rodzaj: rodzaj(k.rodzaj), ostatnio: opisCzasu(czas(k.ostatnio), teraz), wejscie: wejscie(k.wejscie), ten: k.id === ten.konto, wstrzymane: false, prosi: false, klucz: null });
  return lista;
}

/** Tytuł i skutek jednym zdaniem, te same w Ustawieniach, nad rozmową i po wejściu mailem. */
export function opisZmiany(z: ZmianaKonta): { tytul: string; opis: string } {
  const U = T.kontoKamila.ustawienia;
  const dzien = z.kiedy ? new Date(z.kiedy).toLocaleDateString(LOKALIZACJA, { day: 'numeric', month: 'long' }) : '';
  const stan = stanZmiany(z);
  if (stan === 'potwierdz') return { tytul: U.trwaPotwierdz, opis: U.trwaPotwierdzOpis(z.komputer!) };
  return { tytul: U.trwa[z.co](dzien), opis: stan === 'cisza' ? U.trwaCiszaOpis(z.komputer!) : U.trwaOpis[z.co] };
}
