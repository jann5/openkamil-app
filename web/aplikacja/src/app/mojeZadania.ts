/*
 * Własne gotowe zadania: „Zapisz jako gotowe zadanie” pod swoją wiadomością i lista na ekranie głównym.
 * To zwykłe umiejętności, więc widać je też w Wiedzy, w menu „+” i na Biurku w Slacku. Czysta logika: testy/mojeZadania.test.ts.
 */
import { T } from '../i18n/index.ts';

/** Tyle mieści umiejętność na serwerze (pamiec.MAX_PROCEDURA, umiejetnosci_api.NowaUmiejetnosc). */
export const MAX_TRESC = 20_000;
export const MAX_NAZWA = 80;
const MAX_OPIS = 160;
/** Krótsza wiadomość („tak, wyślij”) jest odpowiedzią, a nie zadaniem. */
const MIN_TRESC = 20;
/** Tyle widać na ekranie głównym; reszta w Wiedzy. */
export const ILE_MOICH = 4;
/** Do pola wpisu trafia sama treść, dopóki da się ją przeczytać i poprawić na miejscu. */
const DO_POLA = 600;

type Umiejetnosc = { nazwa: string; tresc: string; zakres: string; zmieniono: string; pliki: unknown[]; skrocona?: boolean };

const jednaLinia = (s: string) => s.replace(/\s+/g, ' ').trim();

/** Pierwsze słowa do granicy słowa, z wielokropkiem. */
function skrot(s: string, ile: number, koniec = '…'): string {
  if (s.length <= ile) return s;
  const c = s.slice(0, ile - 1);
  return `${c.slice(0, c.lastIndexOf(' ') > ile / 2 ? c.lastIndexOf(' ') : undefined).replace(/[\s,;:.]+$/, '')}${koniec}`;
}

export const nadajeSie = (tekst: string): boolean => tekst.trim().length >= MIN_TRESC && tekst.trim().length <= MAX_TRESC;

/** Tak samo zapisuje serwer (pamiec.czysta_nazwa): nazwa sama stoi w „…”. */
const bezCudzyslowow = (s: string) => jednaLinia(s.replace(/["„”“‟«»]/g, ''));

/** Nazwa na start: początek pierwszego zdania, bez powitania („Hej Kamil, …”). */
export function nazwaZTekstu(tekst: string): string {
  const zdanie = jednaLinia(tekst).replace(T.mojeZadania.powitanie, '');
  const pierwsze = (/^.*?[.!?](?=\s|$)/.exec(zdanie)?.[0] ?? zdanie).replace(/[.!?:,;]+$/, '');
  const cala = bezCudzyslowow(pierwsze.length >= 3 ? pierwsze : zdanie);
  const ucieta = skrot(cala, 50, '');
  const n = ucieta === cala ? cala : ucieta.replace(/(\s\S{1,2})+$/, ''); // „…tabelę z” bez urwanego „z”
  return n.charAt(0).toUpperCase() + n.slice(1);
}

export const opisZTekstu = (tekst: string): string => skrot(jednaLinia(tekst), MAX_OPIS);

const ta_sama = (a: string, b: string) => bezCudzyslowow(a).toLowerCase() === bezCudzyslowow(b).toLowerCase();

/** Co jest już pod tą nazwą: `gotowa` (umiejętność Kamila, wybierz inną), własna do zastąpienia albo nic. */
export function zajeta<U extends Umiejetnosc>(nazwa: string, zakres: string, wlasne: U[], gotowe: { nazwa: string }[]): 'gotowa' | U | null {
  const moja = wlasne.find((u) => u.zakres === zakres && ta_sama(u.nazwa, nazwa));
  if (moja) return moja;
  return gotowe.some((g) => ta_sama(g.nazwa, nazwa)) ? 'gotowa' : null;
}

/** Na ekran główny: ostatnio zapisane na początku. */
export const naStart = <U extends Umiejetnosc>(wlasne: U[]): U[] => [...wlasne].sort((a, b) => b.zmieniono.localeCompare(a.zmieniono));

/** Co wstawić do pola po kliknięciu: krótka prośba własnymi słowami, a spisane kroki, pliki i długi tekst po nazwie.
 * `skrocona`: serwer schował kod kanału, więc pełną treść niech Kamil przeczyta sam. */
export function doPola(u: Umiejetnosc): string {
  const kroki = /^\s*(#|[-*•]\s|\d+[.)]\s)/m.test(u.tresc);
  return u.skrocona || u.pliki.length || kroki || u.tresc.length > DO_POLA ? T.pole.umiejetnosc.samo(u.nazwa) : u.tresc;
}
