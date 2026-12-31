/* Dane ekranów konta. Ekrany nic same nie wysyłają: dostają stan i wołają podane funkcje. */

/** Komputer albo serwer, na którym pracuje Kamil. */
export type KomputerKonta = {
  id: string;
  nazwa: string;
  serwer?: boolean;
  wlaczony: boolean;
  /** Gotowy opis, np. „wczoraj, 18:20”. */
  ostatnio: string;
  /** Na nim właśnie otwarto to okno. */
  ten?: boolean;
};

export type Rodzaj = 'telefon' | 'przegladarka' | 'komputer';

/** Telefon albo przeglądarka, z których człowiek pisze do Kamila. */
export type UrzadzenieKonta = { id: string; nazwa: string; rodzaj: Rodzaj; ostatnio: string };

export type KodBledu = 'zly' | 'wygasl' | 'proby' | 'siec' | 'poczta' | 'limit' | 'awaria';
/** Kod mówi ekranowi, jaki dać przycisk, a tekst jest gotowy do pokazania. */
export type BladLogowania = { kod: KodBledu; tekst: string };

/**
 * Konto przy pierwszym uruchomieniu jest obowiązkowe. „Dokończ później” zostaje na wypadek awarii: naszego serwera, sieci
 * albo poczty. Mail potrafi nie dojść bez żadnego błędu, więc liczy się też drugi kod, na który człowiek czekał na próżno.
 */
export const mozePozniej = (blad: BladLogowania | null | undefined, wyslane = 0, nowyZa = 0) =>
  blad ? !['zly', 'wygasl', 'proby'].includes(blad.kod) : wyslane > 1 && nowyZa <= 0;

/**
 * Wyjście z logowania. Okno, które pokazywało Kamila z innego komputera, ma zawsze drogę do własnych rozmów: dostęp mógł
 * zniknąć razem z kontem, więc logowanie nie może być jedynym wyjściem. Gdzie indziej zostaje tylko wyjście na czas awarii.
 */
export const wyjscieZLogowania = (d: { tutaj: boolean; pozniej: boolean }, blad?: BladLogowania | null, wyslane = 0, nowyZa = 0): 'tutaj' | 'pozniej' | null =>
  d.tutaj ? 'tutaj' : d.pozniej && mozePozniej(blad, wyslane, nowyZa) ? 'pozniej' : null;

/** Pierwszy ekran nowej instalacji. Kto już używał tu Kamila, pracuje dalej bez pytania o konto. */
export const ekranNaStart = (s: { wlaczone: boolean; konto?: string | null }, uzywany: boolean): 'pyta' | 'nic' => (s.wlaczone && !s.konto && !uzywany ? 'pyta' : 'nic');

/**
 * Gdzie zmienia się mail i usuwa konto. Potwierdza to komputer z Kamilem, a nie samo zalogowanie: do skrzynki może wejść ktoś obcy.
 * `czeka`: konto takiego komputera nie ma, więc zostaje 7 dni i wiadomość na stary adres. `gdzieindziej`: stąd da się tylko
 * poprosić o usunięcie, a ono czeka też na 21 dni ciszy tamtego komputera. `nic`: konto nie odpowiedziało.
 */
export function gdzieZmiana(konto: { potwierdza?: { nazwa: string; ten: boolean } | null; zmiana?: object | null } | null): 'tu' | 'czeka' | 'gdzieindziej' | 'trwa' | 'nic' {
  if (!konto || konto.potwierdza === undefined) return 'nic';
  // Czekająca prośba, być może cudza, nie zabiera decyzji komputerowi, który założył konto.
  if (konto.zmiana && !konto.potwierdza?.ten) return 'trwa';
  return konto.potwierdza === null ? 'czeka' : konto.potwierdza.ten ? 'tu' : 'gdzieindziej';
}

/** `cisza`: usunie się samo, chyba że odezwie się komputer, który założył konto. `potwierdz`: odezwał się, więc czeka na niego. */
export const stanZmiany = (z: { komputer?: string | null; odezwal?: boolean }): 'data' | 'cisza' | 'potwierdz' => (!z.komputer ? 'data' : z.odezwal ? 'potwierdz' : 'cisza');

/** Okno prośby tam, gdzie Kamil już jest. */
export type StanOknaProsby = 'pytanie' | 'sprawdza' | 'przerwana' | 'wpuszczone' | 'odrzucone' | 'pomylki' | 'wygasla';

export const CYFRY_PROSBY = 4;
export const PROBY_CYFR = 3;
export const cyfryProsby = (t: string) => t.replace(/\D/g, '').slice(0, CYFRY_PROSBY);

export const ZNAKI_KODU = 8;
/** Kod wklejony z maila bywa ze spacją, myślnikiem albo małymi literami. */
export const czystyKod = (t: string) => t.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, ZNAKI_KODU);

/** 95 → „1:35”. */
export const minuty = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

/** Co okno prośby pokazuje według komputera. Prośby, której już nie ma na liście, nikt nie wpuścił. */
export function stanOkna(p: { stan: 'czeka' | 'przerwana' | 'wpuszczone' | 'koniec'; powod: string } | undefined): StanOknaProsby {
  if (!p) return 'wygasla';
  if (p.stan === 'czeka') return 'pytanie';
  if (p.stan !== 'koniec') return p.stan;
  return p.powod === 'odrzucona' ? 'odrzucone' : p.powod === 'pomylki' ? 'pomylki' : 'wygasla';
}
