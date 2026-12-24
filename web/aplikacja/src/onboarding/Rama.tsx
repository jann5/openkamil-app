/*
 * Wspólna rama ekranów konfiguracji i serwera: zdjęcie w tle, pasek strony, karta z tytułem i jednym zdaniem.
 * Po zmianie ekranu czytnik ekranu i klawiatura zaczynają od tytułu.
 */
import { useContext, useEffect, useRef, type ReactNode } from 'react';
import { CaretLeft } from '@phosphor-icons/react';
import tloGory from '../assets/tlo-gory.webp';
import tloWydmy from '../assets/tlo-wydmy.webp';
import { Tile } from '../ui/Logo';
import { T } from '../i18n';
import { wAplikacji } from './apiAi';
import PasekStrony from './PasekStrony';
import { NadAplikacja, useCiemny } from './ramaKontekst';

let ostatniEkran: string | null = null;

export type OpisRamy = {
  /** Nazwa ekranu: zmiana przenosi fokus na tytuł i przewija do góry. */
  ekran: string;
  tytul: ReactNode;
  intro?: ReactNode;
  children?: ReactNode;
  wstecz?: (() => void) | null;
  licznik?: string | null;
  /** Tło: komputer = wydmy, serwer i start = góry. */
  komputer?: boolean;
  /** Ekran umie ciemny wygląd (serwer i wybór, styles.css: .ok-auto). */
  auto?: boolean;
  /** Jeszcze nie wiemy, który ekran pokazać: samo tło, bez mignięcia niewłaściwego tekstu. */
  pusta?: boolean;
  /** Okno z pytaniem: obok karty, nie w niej (karta ma własne tło i ruch). */
  okno?: ReactNode;
};

/** Tytuł ekranu: po zmianie ekranu przejmuje fokus, a strona wraca na górę. */
export function useTytul(ekran: string, pusta = false) {
  const h = useRef<HTMLHeadingElement>(null);
  const slad = useContext(NadAplikacja)?.ekran;
  useEffect(() => {
    const poprzedni = slad ? slad.current : ostatniEkran;
    if (pusta || poprzedni === ekran) return;
    if (slad) slad.current = ekran;
    else ostatniEkran = ekran;
    // Strona dopiero się wczytała: fokus zostaje na początku. Ekran otwarty nad aplikacją bierze go od razu.
    if (poprzedni === null && !slad) return;
    h.current?.focus({ preventScroll: true });
    (h.current?.closest('.ok-nad') ?? window).scrollTo({ top: 0 });
  }, [ekran, pusta, slad]);
  return h;
}

/** Prawdziwe zdjęcia (Unsplash) w jednym kolorze; zmiana ścieżki płynnie je przenika. */
export const Tlo = ({ komputer = false }: { komputer?: boolean }) => (
  <>
    <div className={`ok-bg${komputer ? '' : ' is-on'}`} style={{ backgroundImage: `url(${tloGory})` }} aria-hidden="true" />
    <div className={`ok-bg${komputer ? ' is-on' : ''}`} style={{ backgroundImage: `url(${tloWydmy})` }} aria-hidden="true" />
  </>
);

export default function Rama({ ekran, tytul, intro, children, wstecz, licznik, komputer, auto, pusta, okno }: OpisRamy) {
  const h = useTytul(ekran, pusta);
  const nad = useContext(NadAplikacja);
  const ciemny = useCiemny();
  const cofnij = wstecz ?? nad?.zamknij;
  return (
    <main className={`ok-screen${auto || nad ? ` ok-auto${ciemny ? ' ok-ciemny' : ''}` : ''}`}>
      <Tlo komputer={komputer} />
      {!nad && !wAplikacji() && <PasekStrony />}
      {!pusta && (
        <section className="ok-setup" key={ekran} aria-labelledby="ok-title">
          <header className="ok-header">
            <div className="ok-account-row">
              {cofnij ? (
                <button type="button" className="ok-back" onClick={cofnij} aria-label={T.kreator.wrocKrok}>
                  <CaretLeft size={18} />
                </button>
              ) : (
                <Tile size={22} />
              )}
              {licznik && <span className="ok-count">{licznik}</span>}
            </div>
            <h1 id="ok-title" ref={h} tabIndex={-1}>
              {tytul}
            </h1>
            {intro && <p className="ok-intro">{intro}</p>}
          </header>
          {children}
        </section>
      )}
      {okno}
    </main>
  );
}
