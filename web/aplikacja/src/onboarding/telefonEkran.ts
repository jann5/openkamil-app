/*
 * Telefon jak aplikacja (ikona na ekranie początkowym): czysta logika bez przeglądarki, sprawdzana testem
 * (testy/telefonEkran.test.ts). Zmiany w stronie robi telefonPwa.ts.
 *
 * iPhone i iPad: aplikacja dodana do ekranu początkowego ma osobną pamięć od Safari, więc para z kodu QR zapisana
 * w Safari tam nie trafia. Ikona dostaje adres strony z chwili dodania, dlatego w Safari na iPhonie para zostaje
 * w adresie (`#para=…`, część po # nie trafia na żaden serwer). Android i komputery dzielą pamięć z przeglądarką,
 * więc tam adres czyścimy jak dotąd.
 */
import { T } from '../i18n/index.ts';

export type Urzadzenie = {
  /** navigator.userAgent */
  ua: string;
  /** navigator.maxTouchPoints (iPad z iPadOS przedstawia się jak Mac, ale ma ekran dotykowy) */
  dotyk: number;
  /** Otwarte z ikony na ekranie początkowym (display-mode: standalone albo navigator.standalone). */
  zEkranu: boolean;
};

/** iPhone, iPod albo iPad (także iPad, który przedstawia się jak Mac). */
export function naIos(u: Pick<Urzadzenie, 'ua' | 'dotyk'>): boolean {
  if (/iPhone|iPad|iPod/.test(u.ua)) return true;
  return /Macintosh/.test(u.ua) && u.dotyk > 1;
}

/** Czy zostawić parę w pasku adresu: tylko w Safari na iOS (nie w aplikacji z ekranu, bo ona już ma adres z parą). */
export const trzymacPareWAdresie = (u: Urzadzenie) => naIos(u) && !u.zEkranu;

/** Część adresu po # z parą: ten sam kształt co w kodzie QR z komputera. */
export const haszPary = (p: { pokoj: string; urz: string; klucz: string }) => `#para=${p.pokoj}.${p.urz}.${p.klucz}`;

/** Kolor paska stanu i paska przeglądarki: tło aplikacji w jasnym i ciemnym motywie. */
export const kolorPaska = (ciemny: boolean) => (ciemny ? '#212121' : '#ffffff');

/** Jak dodać ikonę: iOS nie ma przycisku instalacji, Android zwykle tak (beforeinstallprompt). */
export function jakDodacDoEkranu(u: Urzadzenie, jestPrzycisk: boolean): string | null {
  if (u.zEkranu) return null;
  if (naIos(u)) return T.telefon.ekran.ios;
  if (jestPrzycisk) return T.telefon.ekran.przycisk;
  return T.telefon.ekran.menu;
}
