/*
 * Stan połączenia telefonu z Kamilem na komputerze: czysta logika bez przeglądarki (testy/telefonStan.test.ts).
 * Połączenie i szyfrowanie są w telefon.ts, wygląd paska w app/PolaczTelefon.tsx.
 */
import { T } from '../i18n/index.ts';

/** Połączenie telefonu z przekaźnikiem (internet). */
export type Siec = 'laczy' | 'jest' | 'brak';
/** Kamil na komputerze. „nieznany”: komputer jeszcze nigdy nie połączył się z tym pokojem przekaźnika. */
export type Komputer = 'online' | 'offline' | 'nie-wiem' | 'nieznany';
/** Co dzieje się ze zleceniem, zanim przyjdzie wynik. */
export type EtapZlecenia = 'przyjete' | 'offline' | 'brak-sieci' | 'laczy';

/** Po tylu sekundach bez potwierdzenia od komputera mówimy wprost, co się dzieje (bez kręcenia w nieskończoność). */
export const CZEKAJ_NA_PRZYJECIE_MS = 15_000;
/** Co tyle pytamy przekaźnik o stan komputera; odpowiedź jest też dowodem, że połączenie żyje. */
export const STAN_CO_MS = 20_000;
/** Tyle czekamy na odpowiedź przekaźnika. Cisza: połączenie jest martwe (telefon spał, zmienił sieć), łączymy od nowa. */
export const ODPOWIEDZ_MS = 6_000;
export const PIERWSZA_PRZERWA_MS = 1_000;
const NAJDLUZSZA_PRZERWA_MS = 30_000;

/** Kody zamknięcia od przekaźnika (deploy/przekaznik/przekaznik.js). Przeglądarka nie widzi statusu HTTP odrzuconego
 *  połączenia, więc przekaźnik przyjmuje je i od razu zamyka z jednym z tych kodów. */
export const KOD_NIEZNANY_POKOJ = 4404;
export const KOD_LIMIT = 4429;

export const nastepnaPrzerwa = (ms: number) => Math.min(Math.max(ms, PIERWSZA_PRZERWA_MS) * 2, NAJDLUZSZA_PRZERWA_MS);

/** Po zamknięciu połączenia: jaki stan pokazać i za ile milisekund połączyć się znowu. */
export function poZamknieciu(kod: number, powod: string, przerwaMs: number, wSieci: boolean): { siec: Siec; komputer?: Komputer; zaMs: number } {
  if (kod === KOD_NIEZNANY_POKOJ) return { siec: 'jest', komputer: 'nieznany', zaMs: Math.max(przerwaMs, 5_000) };
  if (kod === KOD_LIMIT) {
    const s = Number(powod);
    return { siec: 'laczy', zaMs: (Number.isFinite(s) && s > 0 && s <= 3600 ? s : 60) * 1000 };
  }
  return { siec: wSieci ? 'laczy' : 'brak', zaMs: przerwaMs };
}

export type StanPolaczenia = { siec: Siec; komputer: Komputer; proby: number };

export type OpisStanu = { krotko: string; dlugo: string; klasa: '' | 'is-ok' | 'is-off'; plany: boolean };

/** Napis na pasku telefonu i dłuższe wyjaśnienie po stuknięciu. */
export function opisStanu(s: StanPolaczenia): OpisStanu {
  const P = T.telefon.pilot;
  if (s.siec === 'brak') return { ...P.brakSieci, klasa: 'is-off', plany: false };
  if (s.komputer === 'nieznany') return { ...P.nieznany, klasa: 'is-off', plany: true };
  if (s.siec === 'laczy' || s.komputer === 'nie-wiem')
    return { krotko: P.laczy.krotko, dlugo: s.proby >= 3 ? P.laczy.dluzej : P.laczy.dlugo, klasa: '', plany: false };
  if (s.komputer === 'online') return { ...P.online, klasa: 'is-ok', plany: false };
  return { ...P.offline, klasa: 'is-off', plany: true };
}

/** Zlecenie bez potwierdzenia od komputera po CZEKAJ_NA_PRZYJECIE_MS: co powiedzieć w wątku. */
export function etapBezPotwierdzenia(s: StanPolaczenia): Exclude<EtapZlecenia, 'przyjete'> {
  if (s.siec === 'brak') return 'brak-sieci';
  if (s.komputer === 'offline' || s.komputer === 'nieznany') return 'offline';
  return 'laczy'; // łączymy się albo komputer jeszcze nie potwierdził: wysyłamy jeszcze raz
}

/** Tekst w wątku, gdy zlecenie czeka: bez kręcącego się kółka. */
export const TEKST_ETAPU: Record<Exclude<EtapZlecenia, 'przyjete'>, string> = {
  offline: T.telefon.offline,
  'brak-sieci': T.telefon.brakSieci,
  laczy: T.telefon.laczyZlecenie,
};

/** Para odłączona na telefonie: adres z `#para=…` (iPhone trzyma go w pasku, ikona z ekranu ma go w adresie startowym) nie może jej połączyć znowu. */
export const MAX_ODLACZONYCH = 20;
export const idPary = (p: { pokoj: string; urz: string }) => `${p.pokoj}.${p.urz}`;
export const dopiszOdlaczona = (lista: string[], id: string): string[] => [id, ...lista.filter((x) => x !== id)].slice(0, MAX_ODLACZONYCH);

/** Co zrobić z linkiem `#para=…`. Telefon bez pary łączy się od razu, tak samo nowy kod z tego samego komputera. Przejście na inny
 *  komputer wymaga pytania. Ikona na iPhonie na zawsze pamięta adres z dnia dodania i kodu QR nie otworzy, więc po zmianie komputera jej adres jest tylko stary. */
export function coZLinkiem(nowa: { pokoj: string; urz: string }, t: { mam: { pokoj: string } | null; odlaczone: string[]; ikonaIos: boolean }): 'przyjmij' | 'pytaj' | 'stary' {
  if (t.odlaczone.includes(idPary(nowa))) return 'stary';
  if (!t.mam || t.mam.pokoj === nowa.pokoj) return 'przyjmij';
  return t.ikonaIos ? 'stary' : 'pytaj';
}
