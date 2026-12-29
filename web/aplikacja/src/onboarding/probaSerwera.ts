/*
 * Jedna próba postawienia własnego serwera: od skopiowania polecenia do połączenia. Czysta logika bez przeglądarki
 * (testy/probaSerwera.test.ts). Okno zapisuje próbę u siebie, więc jego zamknięcie nic nie przerywa, a po powrocie
 * widać prawdziwy stan.
 */
import type { Skrzynka, Wpis } from './skrzynka.ts';

export type Proba = {
  kod: string;
  id: string;
  /** Zegar skrzynki minus zegar tego okna (ms). */
  roznica: number;
  kodDo: number;
  /** Ktoś już uruchomił polecenie z tym kodem. */
  zajeta: boolean;
  wpis: Wpis | null;
  /** Kiedy (nasz zegar) przyszedł ostatni nowy wpis. */
  kiedy: number;
  /** Skrzynka powiedziała już po terminie, że nikt nie uruchomił polecenia. Od tej chwili nikt go nie uruchomi. */
  nieuzyta?: true;
  /** Skrzynki już nie ma, a serwer nie zdążył się odezwać do końca. */
  zgubiona?: true;
};

export const nowaProba = (kod: string, id: string, s: { teraz: number; kodDo: number }, teraz: number): Proba => ({
  kod,
  id,
  roznica: s.teraz - teraz,
  kodDo: s.kodDo,
  zajeta: false,
  wpis: null,
  kiedy: teraz,
});

/** Nowa odpowiedź skrzynki. Wpis o numerze nie większym od ostatniego pomijamy: nikt nie cofnie okna starym wpisem. */
export function przyjmij(p: Proba, s: Skrzynka, wpis: Wpis | null, teraz: number): Proba {
  const nowy = wpis !== null && wpis.nr > (p.wpis?.nr ?? 0);
  const zajeta = p.zajeta || s.zajeta || nowy;
  const kodDo = s.kodDo || p.kodDo;
  const nieuzyta = !zajeta && s.teraz >= kodDo;
  return { ...p, roznica: s.teraz - teraz, kodDo, zajeta, ...(nieuzyta && { nieuzyta }), wpis: nowy ? wpis : p.wpis, kiedy: nowy || zajeta !== p.zajeta ? teraz : p.kiedy };
}

export type Etap = 'czekam' | 'sprawdzam' | 'wygaslo' | 'instaluje' | 'uruchamia' | 'polaczony' | 'blad' | 'zgubiona';

const zostaloMs = (p: Proba, teraz: number) => p.kodDo - (teraz + p.roznica);

/** Co pokazać. „Połączony” jest tylko z wpisu serwera, nigdy z domysłu. „Wygasło” też nie z samego zegara: okno mogło spać,
 * gdy ktoś uruchomił polecenie, więc najpierw pyta skrzynkę. */
export function etap(p: Proba, teraz: number): Etap {
  if (p.wpis?.stan === 'polaczony' || p.wpis?.stan === 'blad') return p.wpis.stan;
  if (p.zgubiona) return p.zajeta ? 'zgubiona' : 'wygaslo';
  if (p.wpis) return p.wpis.stan;
  if (p.zajeta) return 'instaluje';
  if (p.nieuzyta) return 'wygaslo';
  return zostaloMs(p, teraz) <= 0 ? 'sprawdzam' : 'czekam';
}

/** Czy jest jeszcze o co pytać skrzynkę. */
export function pytacDalej(p: Proba, teraz: number): boolean {
  const e = etap(p, teraz);
  return e === 'czekam' || e === 'sprawdzam' || e === 'instaluje' || e === 'uruchamia';
}
/** Czy ta próba nadal trwa albo czeka na człowieka: wtedy okno otwiera się od razu na niej. */
export const wToku = (p: Proba | null, teraz: number): p is Proba => p !== null && etap(p, teraz) !== 'wygaslo';

/** „14:32” do końca ważności kodu. */
export function zegar(p: Proba, teraz: number): string {
  const s = Math.max(0, Math.ceil(zostaloMs(p, teraz) / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** Serwer powtarza stan co 20 s. Po tylu minutach ciszy mówimy, żeby zajrzeć do terminala. */
const CISZA_MS = 3 * 60_000;
/** Ile minut serwer milczy (0 = odzywa się). Liczymy tylko czas, w którym sami mieliśmy połączenie ze skrzynką. */
export function cisza(p: Proba, odKiedyPytamy: number, ostatniaOdpowiedz: number): number {
  if (!p.zajeta) return 0;
  const ms = ostatniaOdpowiedz - Math.max(p.kiedy, odKiedyPytamy);
  return ms >= CISZA_MS ? Math.floor(ms / 60_000) : 0;
}

/* ---------- parowanie ---------- */

const ADRES_PARY = /^https:\/\/openkamil\.com\/start\/#para=([0-9a-f]{32}\.[0-9a-f]{16}\.[A-Za-z0-9_-]{43})$/;
/** Dane pary z adresu, który przysłał serwer. Inny adres niż nasza strona: null, nie otwieramy go. */
export const paraZAdresu = (adres: string): string | null => ADRES_PARY.exec(adres)?.[1] ?? null;

/** Czy tym adresem da się jeszcze połączyć (niewykorzystane parowanie gaśnie po 10 minutach). */
export function doOtwarcia(p: Proba, teraz: number): { adres: string; para: string } | null {
  if (p.wpis?.stan !== 'polaczony') return null;
  const para = paraZAdresu(p.wpis.adres);
  return para && p.wpis.wazneDo * 1000 > teraz + p.roznica ? { adres: p.wpis.adres, para } : null;
}

/* ---------- polecenia ---------- */

const SKRYPT = 'curl -fsSL https://openkamil.com/serwer.sh';
/** Kod idzie do instalatora przez wejście, nie jako argument: nie widać go na liście programów serwera. Język: ten, w którym jest okno. */
export const polecenie = (kod: string, jezyk: 'pl' | 'en') => `{ echo OPENKAMIL_KOD=${kod} OPENKAMIL_JEZYK=${jezyk}; ${SKRYPT} || echo exit 1; } | bash`;
/** To samo bez kodu: link i kod QR pokaże terminal. */
export const POLECENIE_BEZ_KODU = `${SKRYPT} | bash`;
export const DOCKER_START = [
  'mkdir openkamil && cd openkamil',
  'curl -fsSLO https://openkamil.com/pobierz/serwer/compose.yml -O https://openkamil.com/pobierz/serwer/seccomp.json',
  'docker compose up -d',
].join('\n');
export const DOCKER_POLACZ = 'docker compose exec kamil openkamil polacz';

/* ---------- pamięć okna ---------- */

export const K_PROBA_SERWERA = 'ok-wlasny-proba';
/** Zapis z pamięci przeglądarki. Zepsuty albo z innej wersji: jakby go nie było. */
export function probaZPamieci(zapis: string | null): Proba | null {
  try {
    const p = JSON.parse(zapis ?? 'null') as Partial<Proba> | null;
    return p && typeof p.kod === 'string' && /^[0-9a-f]{64}$/.test(p.id ?? '') && typeof p.kodDo === 'number' && typeof p.roznica === 'number' ? (p as Proba) : null;
  } catch {
    return null;
  }
}
