/*
 * „Ten Mac pracuje całą dobę”: most do aplikacji na Maca (desktop/cala-dobe.js). Tylko odczyt prawdziwego stanu i jeden
 * przełącznik. Ustawień systemu nie zmieniamy, najwyżej otwieramy ich okno.
 */
import { mostAplikacji } from './gdzie.ts';
import { useCallback, useEffect, useState } from 'react';

export type StanCalaDoba = {
  wlaczone: boolean;
  nieZasypia: boolean;
  startPrzyLogowaniu: 'tak' | 'nie' | 'zgoda';
  /** null = system nie odpowiedział. */
  laptop: boolean | null;
  naBaterii: boolean | null;
  wstajePoAwarii: boolean | null;
  filevault: boolean | null;
  logujeSam: boolean | null;
};
export type UstawieniaMaca = 'energia' | 'logowanie' | 'uzytkownicy';
type Most = { stan: () => Promise<StanCalaDoba>; ustaw: (wl: boolean) => Promise<StanCalaDoba>; ustawienia: (co: UstawieniaMaca) => void };

const most = () => mostAplikacji<{ calaDobe?: Most }>()?.calaDobe;
export const jestCalaDoba = () => most() !== undefined;
export const otworzUstawieniaMaca = (co: UstawieniaMaca) => most()?.ustawienia(co);

export function useCalaDoba() {
  const [stan, setStan] = useState<StanCalaDoba | null>(null);
  const [blad, setBlad] = useState(false);
  useEffect(() => {
    let zywy = true;
    const czytaj = () => {
      if (document.visibilityState !== 'visible') return;
      most()
        ?.stan()
        .then((s) => zywy && setStan(s))
        .catch(() => undefined);
    };
    czytaj();
    // Człowiek wraca z ustawień Maca albo odłącza zasilacz: stan ma być prawdziwy bez odświeżania.
    const t = window.setInterval(czytaj, 15_000);
    window.addEventListener('focus', czytaj);
    document.addEventListener('visibilitychange', czytaj);
    return () => {
      zywy = false;
      window.clearInterval(t);
      window.removeEventListener('focus', czytaj);
      document.removeEventListener('visibilitychange', czytaj);
    };
  }, []);
  const ustaw = useCallback((wl: boolean) => {
    setBlad(false);
    most()
      ?.ustaw(wl)
      .then((s) => {
        setStan(s);
        setBlad(s.wlaczone !== wl);
      })
      .catch(() => setBlad(true));
  }, []);
  return { stan, blad, ustaw };
}

export type Wiersz = { id: 'sen' | 'start' | 'prad' | 'logowanie' | 'klapa'; stan: 'dobrze' | 'uwaga' | 'nieznane'; tekst: string; ustawienia?: UstawieniaMaca };
type Slowa = {
  sen: { nieSpi: string; spi: string };
  start: { tak: string; nie: string; zgoda: string };
  prad: { tak: string; nie: string; nieWiem: string; laptop: string };
  logowanie: { sam: string; filevault: string; recznie: string };
  klapa: { prad: string; bateria: string };
};
/** Co działa, a czego człowiek musi dopilnować sam. Czysta logika (testy/calaDoba.test.ts). */
export function wiersze(s: StanCalaDoba, C: Slowa): Wiersz[] {
  const w: Wiersz[] = [
    s.nieZasypia ? { id: 'sen', stan: 'dobrze', tekst: C.sen.nieSpi } : { id: 'sen', stan: 'uwaga', tekst: C.sen.spi },
    s.startPrzyLogowaniu === 'tak' ? { id: 'start', stan: 'dobrze', tekst: C.start.tak } : { id: 'start', stan: 'uwaga', tekst: C.start[s.startPrzyLogowaniu], ustawienia: 'logowanie' },
  ];
  if (s.laptop) {
    w.push({ id: 'klapa', stan: 'uwaga', tekst: s.naBaterii ? C.klapa.bateria : C.klapa.prad });
    w.push({ id: 'prad', stan: 'uwaga', tekst: C.prad.laptop });
  } else if (s.wstajePoAwarii === true) w.push({ id: 'prad', stan: 'dobrze', tekst: C.prad.tak });
  else w.push({ id: 'prad', stan: s.wstajePoAwarii === null ? 'nieznane' : 'uwaga', tekst: s.wstajePoAwarii === null ? C.prad.nieWiem : C.prad.nie, ustawienia: 'energia' });
  if (s.logujeSam) w.push({ id: 'logowanie', stan: 'dobrze', tekst: C.logowanie.sam });
  else if (s.filevault) w.push({ id: 'logowanie', stan: 'uwaga', tekst: C.logowanie.filevault });
  else w.push({ id: 'logowanie', stan: s.logujeSam === null ? 'nieznane' : 'uwaga', tekst: C.logowanie.recznie, ustawienia: 'uzytkownicy' });
  return w;
}
