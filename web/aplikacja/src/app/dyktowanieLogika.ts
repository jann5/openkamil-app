/* Dyktowanie w polu wiadomości: czysta logika bez Reacta i bez mikrofonu (testy/dyktowanie.test.ts). */
import { T } from '../i18n/index.ts';

const D = T.aplikacja.dyktowanie;

/** Najdłuższe nagranie: tyle przyjmuje Kamil (mowa.py, MAX_SEKUND). Potem nagrywanie kończy się samo. */
export const MAX_SEKUND = 15 * 60;

/** Format, który przeglądarka nagra i który Kamil odczyta. Opus w WebM: małe pliki, dobra jakość mowy. */
export function typNagrania(obslugiwany: (typ: string) => boolean): string | undefined {
  return ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'].find(obslugiwany);
}

/** 0:07, 1:42, 12:05. */
export function czasNagrania(sekundy: number): string {
  const s = Math.max(0, Math.floor(sekundy));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

/** Na pasku nagrywania; w ostatniej minucie widać, ile jeszcze zostało. */
export function napisCzasu(sekundy: number): string {
  const zostalo = MAX_SEKUND - sekundy;
  return zostalo <= 60 ? D.zostalo(czasNagrania(zostalo)) : czasNagrania(sekundy);
}

/** „Nagranie 2026-12-22 05.31.webm”: plik, który Kamil sam wysłucha (nagrania.py zna te końcówki). */
export function nazwaNagrania(typ: string, kiedy: Date): string {
  const dwie = (n: number) => String(n).padStart(2, '0');
  const koncowka = typ.includes('mp4') ? 'm4a' : typ.includes('ogg') ? 'ogg' : 'webm';
  return `${D.nagranie} ${kiedy.getFullYear()}-${dwie(kiedy.getMonth() + 1)}-${dwie(kiedy.getDate())} ${dwie(kiedy.getHours())}.${dwie(kiedy.getMinutes())}.${koncowka}`;
}

/** Głuchy mikrofon oddaje same zera; nawet w cichym pokoju działający lekko szumi. */
export const jestDzwiek = (glosnosc: number) => glosnosc > 0.005;

export type Mikrofony = { teraz: string; inne: { id: string; nazwa: string }[] };

/**
 * Mikrofon, który teraz słucha, i pozostałe do wyboru. `slad`: nazwa z nagrania. Dla domyślnego przeglądarka dokleja
 * przed nazwą „Default - ”, a na liście powtarza go pod osobnym wpisem.
 */
export function mikrofony(urzadzenia: readonly Pick<MediaDeviceInfo, 'kind' | 'deviceId' | 'label'>[], slad: string): Mikrofony {
  const prawdziwe = urzadzenia.filter((u) => u.kind === 'audioinput' && u.label && u.deviceId && !['default', 'communications'].includes(u.deviceId));
  const teraz = prawdziwe.find((u) => slad.endsWith(u.label));
  return {
    teraz: teraz?.label ?? slad.replace(/^\S+ - /, ''),
    inne: prawdziwe.filter((u) => u !== teraz).map((u) => ({ id: u.deviceId, nazwa: u.label })),
  };
}

/**
 * Podyktowany tekst wchodzi w miejsce kursora, a zaznaczony fragment zastępuje, jak przy pisaniu. Gdy kursora nie ma
 * w polu, dochodzi na koniec. Odstępy przed i po dokładają się same.
 */
export function wstawTekst(pole: string, tekst: string, el: Pick<HTMLTextAreaElement, 'selectionStart' | 'selectionEnd' | 'ownerDocument'> | null = null): { tekst: string; kursor: number } {
  const wPolu = !!el && (el.ownerDocument.activeElement as unknown) === el;
  const od = wPolu ? el.selectionStart : pole.length;
  const przed = pole.slice(0, od);
  const po = pole.slice(wPolu ? el.selectionEnd : pole.length);
  const t = tekst.trim();
  if (!t) return { tekst: pole, kursor: od };
  if (!pole.trim()) return { tekst: t, kursor: t.length };
  const poczatek = `${przed}${!przed || /[\s(„“]$/.test(przed) ? '' : ' '}${t}`;
  return { tekst: `${poczatek}${!po || /^[\s.,;:!?)”"]/.test(po) ? '' : ' '}${po}`, kursor: poczatek.length };
}

/** To samo dla pola, którego nie ma na ekranie: zawsze na koniec. */
export const dolacz = (pole: string, tekst: string) => wstawTekst(pole, tekst).tekst;

/** Głośność z próbek analizatora (0–255, środek 128) jako słupek 0–1. Cicha mowa też ma być widoczna. */
export function poziom(probki: ArrayLike<number>): number {
  if (!probki.length) return 0;
  let suma = 0;
  for (let i = 0; i < probki.length; i++) {
    const v = (probki[i] - 128) / 128;
    suma += v * v;
  }
  return Math.min(1, Math.sqrt(suma / probki.length) * 4);
}

/** Zdanie dla człowieka, gdy przeglądarka nie dała mikrofonu (nazwy błędów z getUserMedia). */
export function bladMikrofonu(e: unknown): string {
  const nazwa = e instanceof Error || (typeof e === 'object' && e && 'name' in e) ? String((e as { name: unknown }).name) : '';
  if (nazwa === 'NotAllowedError' || nazwa === 'SecurityError') return D.brakZgody;
  if (nazwa === 'NotFoundError' || nazwa === 'OverconstrainedError') return D.brakMikrofonu;
  if (nazwa === 'NotReadableError' || nazwa === 'AbortError') return D.zajety;
  return D.nieNagrywa;
}

/** Co widać, gdy Kamil przepisuje: przy pierwszym razie postęp pobierania modelu mowy. */
/** `wroci`: czy tekst trafi do pola także wtedy, gdy człowiek pójdzie w tym czasie gdzie indziej. */
export function napisPrzepisywania(stan: { gotowe: boolean; pobieranie?: number | null } | null, wroci = true): string {
  if (!stan || stan.gotowe || stan.pobieranie == null) return D.przepisuje;
  return stan.pobieranie >= 99 ? D.uruchamia : D.pobiera(stan.pobieranie, wroci);
}
