/*
 * Powiadomienia na telefonie („Kamil skończył”, „Kamil czeka na Twoją zgodę”): czysta logika bez przeglądarki,
 * sprawdzana testem (testy/telefonPush.test.ts). Wywołania przeglądarki są w telefonPowiadomienia.ts.
 *
 * Powiadomienie nie niesie treści zlecenia ani odpowiedzi: telefon pokazuje je dopiero po otwarciu Kamila.
 * Wysyła je komputer z Kamilem (bez nas pośrodku), więc gdy komputer śpi albo jest wyłączony, nic nie przyjdzie.
 */
import { T } from '../i18n/index.ts';

export type Srodowisko = {
  /** iPhone albo iPad (telefonEkran.ts: naIos). */
  ios: boolean;
  /** Otwarte z ikony na ekranie początkowym. */
  zEkranu: boolean;
  /** Przeglądarka ma Service Worker, PushManager i Notification. */
  obsluga: boolean;
  zgoda: 'default' | 'granted' | 'denied';
  /** Ta przeglądarka ma już subskrypcję powiadomień. */
  subskrybowany: boolean;
};

export type StanPowiadomien = 'nieobslugiwane' | 'ios-z-ekranu' | 'mozna' | 'wlaczone' | 'zablokowane';

export function stanPowiadomien(s: Srodowisko): StanPowiadomien {
  // W karcie Safari na iOS przeglądarka w ogóle nie udostępnia powiadomień: najpierw trzeba dodać ikonę do ekranu.
  if (s.ios && !s.zEkranu) return 'ios-z-ekranu';
  if (!s.obsluga) return 'nieobslugiwane';
  if (s.zgoda === 'denied') return 'zablokowane';
  if (s.zgoda === 'granted' && s.subskrybowany) return 'wlaczone';
  return 'mozna';
}

export function opisPowiadomien(s: Srodowisko): string {
  const t = T.telefon.powiadomienia;
  switch (stanPowiadomien(s)) {
    case 'ios-z-ekranu':
      return `${t.uwagaIos} ${t.dodajIOtworz}`;
    case 'nieobslugiwane':
      return s.ios ? t.nieobslugiwaneIos : t.nieobslugiwane;
    case 'zablokowane':
      return t.zablokowane;
    case 'wlaczone':
      return t.wlaczone;
    default:
      return s.ios ? `${t.uwagaIos} ${t.mozeszIos}` : t.mozesz;
  }
}

/** base64url (klucz serwera aplikacji z komputera) jako bajty dla `pushManager.subscribe`. */
export function bajtyKlucza(b64url: string): Uint8Array<ArrayBuffer> {
  const t = atob(b64url.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (b64url.length % 4)) % 4));
  const u8 = new Uint8Array(new ArrayBuffer(t.length));
  for (let i = 0; i < t.length; i++) u8[i] = t.charCodeAt(i);
  return u8;
}

/** Czy istniejąca subskrypcja jest na klucz tego komputera (inny komputer albo nowy klucz: trzeba ją zastąpić). */
export function tenSamKlucz(a: ArrayBuffer | null | undefined, b64url: string): boolean {
  if (!a) return false;
  const x = new Uint8Array(a);
  const y = bajtyKlucza(b64url);
  return x.length === y.length && x.every((v, i) => v === y[i]);
}

/** Treść wysyłana do komputera: tylko adres i dwa klucze z subskrypcji (nic więcej). */
export function subskrypcjaDlaKomputera(j: { endpoint?: string; keys?: { p256dh?: string; auth?: string } }) {
  return { endpoint: j.endpoint ?? '', keys: { p256dh: j.keys?.p256dh ?? '', auth: j.keys?.auth ?? '' } };
}

/** Treść powiadomienia z Service Workera: tylko krótkie teksty z komputera, z bezpiecznymi wartościami domyślnymi. */
export function trescPowiadomienia(dane: unknown): { tytul: string; tekst: string; tag: string } {
  const d = typeof dane === 'object' && dane !== null ? (dane as Record<string, unknown>) : {};
  const krotki = (v: unknown, domyslnie: string) => (typeof v === 'string' && v.trim() ? v.trim().slice(0, 80) : domyslnie);
  return { tytul: krotki(d.tytul, 'OpenKamil'), tekst: krotki(d.tekst, T.telefon.powiadomienia.domyslne), tag: krotki(d.tag, 'kamil') };
}
