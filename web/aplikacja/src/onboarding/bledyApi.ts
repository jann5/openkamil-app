/*
 * Komunikaty błędów serwera Kamila po ludzku. Serwer w odpowiedzi podaje zwykle „detail” po polsku i ten pokazujemy
 * (w wersji angielskiej polskiego „detail” nie pokazujemy: zamiast niego tekst dla kodu odpowiedzi).
 * Domyślnych, technicznych tekstów (FastAPI: „Not Found”, listy błędów walidacji, ślady wyjątków) nie pokazujemy:
 * zamiast nich krótki tekst dobrany do kodu odpowiedzi. Czysta logika, sprawdzana testem: `npm test`.
 */
import { T, jezyk } from '../i18n/index.ts';

/** Domyślne teksty Starlette/FastAPI i podobne: nic nie mówią człowiekowi. */
const TECHNICZNE = /^(not found|method not allowed|internal server error|bad request|unauthorized|forbidden|unprocessable (entity|content)|service unavailable|bad gateway|gateway timeout|too many requests|payload too large|request entity too large|conflict)\.?$/i;

/** Ślad wyjątku albo komunikat z biblioteki zamiast zdania dla człowieka. */
const WYJATEK = /Traceback|\b[A-Z][A-Za-z]*(Error|Exception)\b|errno|File "[^"]+", line \d+|\bat [\w.$]+ \(|<[a-z]+ object at 0x/;

/** Polskie litery: po nich poznajemy polskie zdanie z serwera albo z okna. */
const PO_POLSKU = /[\u0105\u0107\u0119\u0142\u0144\u00f3\u015b\u017a\u017c]/i;

/** „detail” z serwera, jeśli to zdanie dla człowieka; inaczej null. */
export function detalDlaCzlowieka(detail: unknown): string | null {
  if (typeof detail !== 'string') return null;
  const t = detail.trim();
  if (!t || t.length > 400 || TECHNICZNE.test(t) || WYJATEK.test(t)) return null;
  return t;
}

/** Tekst dla kodu odpowiedzi, gdy serwer nie podał nic sensownego. */
export function tekstKodu(kod: number): string {
  if (kod === 400 || kod === 422) return T.bledy.niezrozumiane;
  if (kod === 401 || kod === 403) return T.bledy.bezDostepu;
  if (kod === 404) return T.bledy.nieUmie;
  if (kod === 408 || kod === 504) return T.bledy.zaDlugo;
  if (kod === 409) return T.bledy.konflikt;
  if (kod === 413) return T.bledy.zaDuzo;
  if (kod === 429) return T.bledy.zaCzesto;
  if (kod >= 500) return T.bledy.poStronieKamila;
  return T.bledy.kod(kod);
}

/**
 * Komunikat błędu odpowiedzi serwera: najpierw „detail” dla człowieka, inaczej tekst dla kodu.
 * W wersji angielskiej polski „detail” (serwer mówi jeszcze tylko po polsku) zastępuje tekst dla kodu.
 */
export function komunikatBledu(kod: number, detail: unknown): string {
  const d = detalDlaCzlowieka(detail);
  if (d && jezyk !== 'pl' && PO_POLSKU.test(d)) return tekstKodu(kod);
  return d ?? tekstKodu(kod);
}

/** Zdanie z serwera, które można pokazać w języku okna; polskie zdanie w wersji angielskiej: null. */
export function wJezykuOkna(tekst: string | null | undefined): string | null {
  if (!tekst) return null;
  return jezyk !== 'pl' && PO_POLSKU.test(tekst) ? null : tekst;
}

/** Błąd z gotowym zdaniem dla człowieka (ze słownika): trescBledu pokaże je bez zmian. */
export function bladCzlowieka(tekst: string): Error {
  return Object.assign(new Error(tekst), { dlaCzlowieka: true });
}

/**
 * Tekst błędu do pokazania w oknie. Błędy serwera Kamila (BladApi) i bladCzlowieka mają już ludzki tekst; inne wyjątki
 * (np. błąd w kodzie okna) bywają po angielsku i techniczne, więc dostają tekst zastępczy.
 */
export function trescBledu(e: unknown, inaczej: string = T.bledy.inaczej): string {
  if (!(e instanceof Error) || !e.message) return inaczej;
  if ((e as Error & { dlaCzlowieka?: boolean }).dlaCzlowieka) return e.message;
  if (e.name === 'BladApi') return e.message;
  // Polskie zdanie spoza słownika (np. z serwera) pokazujemy tylko w polskiej wersji; techniczne teksty z przeglądarki
  // („Failed to fetch”, „Cannot read…”) zastępujemy.
  if (jezyk === 'pl' && PO_POLSKU.test(e.message)) return detalDlaCzlowieka(e.message) ?? inaczej;
  return inaczej;
}
