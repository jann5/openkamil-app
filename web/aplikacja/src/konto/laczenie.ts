/* Jeden wspólny stan urządzeń dla całej aplikacji: okno prośby, „Dodaj telefon” i Ustawienia pytają komputer raz, nie trzy razy. */
import { useEffect, useSyncExternalStore } from 'react';
import { jezyk } from '../i18n';
import { apiAi, wOknie, type DoUsuniecia, type KontoKomputera, type KontoZalozone, type ZmianaKonta } from '../onboarding/apiAi';
import { kontoTutaj, wczytajKontoOkna } from '../onboarding/kontoUrzadzenia';
import { zostawione } from './poZmianieJezyka';
import { zrodlo, type StanLaczenia } from './zrodlo';

type Wspolne = {
  /** null: wyłączone albo jeszcze nie wiadomo. Wtedy wszystko wygląda jak bez tej funkcji. */
  dane: StanLaczenia | null;
  /** Prośba otwarta z listy w Ustawieniach, nawet jeśli człowiek wcześniej schował jej okno. */
  prosba: string | null;
  /** Logowanie mailem nad aplikacją. */
  logowanie: boolean;
  /** Mail konta tego urządzenia, znany też bez komputera. Okno na komputerze ma go w `dane`. */
  mail: string | null;
  /** Zmiana konta, która czeka na swój dzień albo na potwierdzenie. */
  zmiana: ZmianaKonta | null;
  /** Prośby, o których decyduje człowiek przy tym komputerze, bo tu założono konto. */
  usuniecia: DoUsuniecia[];
  zalozone: KontoZalozone | null;
};
let stan: Wspolne = { dane: null, prosba: null, logowanie: zostawione?.nad === true, mail: null, zmiana: null, usuniecia: [], zalozone: null };
const sluchaja = new Set<() => void>();
const subskrybuj = (f: () => void) => {
  sluchaja.add(f);
  return () => void sluchaja.delete(f);
};
function ustaw(zmiana: Partial<Wspolne>) {
  stan = { ...stan, ...zmiana };
  sluchaja.forEach((f) => f());
}
export const useLaczenie = () => useSyncExternalStore(subskrybuj, () => stan);
export const pokazProsbe = (nr: string | null) => ustaw({ prosba: nr });
export const pokazLogowanie = (tak: boolean) => ustaw({ logowanie: tak });

let ostatnie = 0;
let gotowe = 0;
/** Pyta teraz. false: ten Kamil nie ma tej funkcji. Gdy milczy, zostaje to, co wiadomo. */
export async function odswiez(): Promise<boolean> {
  const n = ++ostatnie;
  const dane = await zrodlo.stan().catch(() => undefined);
  if (dane === undefined || n < gotowe) return true;
  gotowe = n;
  ustaw(zrodlo.okno ? { dane, zmiana: dane?.zmiana ?? null, usuniecia: dane?.usuniecia ?? [], zalozone: dane?.zalozone ?? null } : { dane });
  return dane !== null;
}

/** Konto z listami. Przy okazji pasek nad aplikacją dowiaduje się, czy coś na nim czeka. */
export async function wczytajKonto(): Promise<KontoKomputera> {
  const konto = await zrodlo.konto();
  if (!zrodlo.okno) ustaw({ mail: konto.mail, zmiana: konto.zmiana ?? null });
  return konto;
}

let pytano = 0;
/** Czy na koncie coś czeka. Telefon pyta konto, a nie komputer, więc działa to także przy wyłączonym komputerze. */
export async function odswiezZmiane(): Promise<void> {
  if (zrodlo.okno) return void (await odswiez());
  pytano = Date.now();
  if (wOknie()) await wczytajKontoOkna().then(ustaw, () => undefined);
  if (kontoTutaj()) await wczytajKonto().catch(() => undefined); // milczy: zostaje to, co wiadomo
  const mail = kontoTutaj()?.mail ?? null;
  ustaw(mail ? { mail } : { mail, zmiana: null });
}

export const rozstrzygnijUsuniecie = (p: DoUsuniecia, usun: boolean) => apiAi.urzadzenia.rozstrzygnij(p, usun, jezyk);

const CO_ZMIANA_MS = 60 * 60_000;
const NIE_CZESCIEJ_MS = 60_000;
/** Raz na całą aplikację: na starcie, po powrocie do niej i co godzinę. Okno na komputerze pyta swój program i tak (niżej). */
export function usePilnujZmiany() {
  useEffect(() => {
    if (zrodlo.okno) return;
    const tik = () => void (!document.hidden && Date.now() - pytano > NIE_CZESCIEJ_MS && odswiezZmiane());
    tik();
    const t = window.setInterval(tik, CO_ZMIANA_MS);
    document.addEventListener('visibilitychange', tik);
    return () => {
      window.clearInterval(t);
      document.removeEventListener('visibilitychange', tik);
    };
  }, []);
}

const CO_OKNO_MS = 3_000;
const CO_TELEFON_MS = 15_000;
const CO_PATRZY_MS = 5_000;

/** Raz na całą aplikację. `dziala`: jest kogo pytać. Schowany telefon nie pyta, a po powrocie pyta od razu. */
export function useOdpytywanie(dziala: boolean) {
  useEffect(() => {
    if (!dziala) return;
    let t = 0;
    let trwa = false;
    let koniec = false;
    const tik = async () => {
      if (trwa || koniec || (!zrodlo.okno && document.hidden)) return;
      window.clearTimeout(t);
      trwa = true;
      const jest = await odswiez();
      trwa = false;
      if (jest && !koniec) t = window.setTimeout(tik, zrodlo.okno ? CO_OKNO_MS : CO_TELEFON_MS);
    };
    const wrocil = () => void (!document.hidden && tik());
    void tik();
    document.addEventListener('visibilitychange', wrocil);
    return () => {
      koniec = true;
      window.clearTimeout(t);
      document.removeEventListener('visibilitychange', wrocil);
    };
  }, [dziala]);
}

/** Lista urządzeń jest na ekranie: świeża od razu, a na telefonie także częściej. */
export function usePatrzy() {
  useEffect(() => {
    void odswiez();
    const t = zrodlo.okno ? 0 : window.setInterval(() => void (document.hidden || odswiez()), CO_PATRZY_MS);
    return () => window.clearInterval(t);
  }, []);
}
