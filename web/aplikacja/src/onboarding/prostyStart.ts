/*
 * Kiedy /start/ pokazuje prosty ekran „Pobierz albo otwórz aplikację” (StartStrony.tsx), a kiedy dotychczasową
 * konfigurację. Czysta logika bez przeglądarki, żeby dało się ją sprawdzić testem (testy/prostyStart.test.ts).
 */

import { wlasnyZAdresu } from './wlasnyWlaczony.ts';

const LOKALNIE = ['localhost', '127.0.0.1', '::1', '[::1]'];

export type Wejscie = {
  /** location.hostname */
  host: string;
  /** location.search */
  szukaj: string;
  /** location.hash */
  hasz: string;
  /** Ekran otwarty w aplikacji OpenKamil na komputerze. */
  wAplikacji: boolean;
  /** Ta przeglądarka jest już sparowanym telefonem (pilot do Kamila na komputerze). */
  sparowany: boolean;
};

/** Prosty ekran wszędzie na stronie w internecie, poza prawdziwymi drogami: telefon z kodem QR, zaproszenie do zespołu,
 *  serwer w UE, własny serwer (gdy włączony). W aplikacji na komputer nigdy. Na localhost (programiści, testy) tylko z ?krok=start. */
export function pokazacProstyStart(w: Wejscie): boolean {
  if (w.wAplikacji) return false;
  const q = new URLSearchParams(w.szukaj);
  if (LOKALNIE.includes(w.host)) return q.get('krok') === 'start';
  if (/^#para=/.test(w.hasz) || w.sparowany) return false;
  if (q.get('dolacz')) return false;
  if (q.get('sciezka') === 'serwer' || wlasnyZAdresu(w.szukaj)) return false;
  return true;
}

/** Kto właśnie wybrał „Na tym komputerze”, nie klika drugi raz „Pobierz”: na Macu pobieranie rusza samo (StartStrony.tsx). */
export const POBIERZ_OD_RAZU = '?sciezka=komputer&pobierz=1';
export const pobieraOdRazu = (szukaj: string): boolean => new URLSearchParams(szukaj).get('pobierz') === '1';
