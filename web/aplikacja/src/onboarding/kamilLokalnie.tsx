/*
 * „Na tym komputerze” na stronie w internecie: Kamil działa w aplikacji OpenKamil u człowieka, a strona rozmawia z nim
 * pod 127.0.0.1. Gdy strona go nie widzi, pokazuje jeden przycisk: uruchom aplikację (schemat openkamil://) albo ją pobierz.
 * Komenda z Terminala zostaje tylko zwinięta, dla programistów.
 */
import { useEffect, useRef, useState } from 'react';
import { AppleLogo, DownloadSimple, Play, WindowsLogo } from '@phosphor-icons/react';
import { apiAi, PORT_APLIKACJI } from './apiAi';
import { Spinner } from './PolaczKonto';
import { useOferta } from './serweryApi';
import { GITHUB } from './PasekStrony';
import { GITHUB } from './PasekStrony';
import { T } from '../i18n';
import { jestWindows } from '../ui/system';
import { KrokiWindows } from './NaWindows';

/** Instalator na Maca. Pełny adres, żeby przycisk działał z każdej strony (podgląd, bramka testowa, localhost). */
export const POBIERZ_MAC = 'https://openkamil.com/pobierz/OpenKamil-mac.dmg';
export const POBIERZ_WINDOWS = 'https://openkamil.com/pobierz/OpenKamil-windows.exe';
/** Wersja na Windows jest odłożona: na stronie nie proponujemy jej pobrania. Kod zostaje; gdy będzie gotowa, zmienić na true */
export const WINDOWS_GOTOWY = false;
/** Na jakich systemach jest aplikacja OpenKamil (do zdań na stronie). */
export const SYSTEMY_APLIKACJI = WINDOWS_GOTOWY ? T.kreator.lokalnie.macAlboWindows : 'Mac';

/** System człowieka z przeglądarki: najpierw pokazujemy jego wersję aplikacji. */
export const naWindows = () => WINDOWS_GOTOWY && jestWindows(navigator);
/** Telefon albo tablet: tam aplikacji OpenKamil nie ma, więc Kamil działa tylko na serwerze. iPad udaje Maca, ale ma dotyk. */
export const naTelefonie = () =>
  /iPhone|iPod|iPad|Android|Mobi/i.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
/** Serwer w UE jeszcze nie działa: strona z zapisem na listę oczekujących. */
const ADRES_SERWERA = () => `${location.pathname}?sciezka=serwer`;
/** Uruchamia aplikację w tle (bez okna): człowiek zostaje na stronie, a strona sama zauważa, że Kamil wstał. */
export const URUCHOM_APLIKACJE = 'openkamil://uruchom';

/** Po tylu sekundach od wejścia na stronę albo od kliknięcia „Uruchom” podpowiadamy, co zrobić, gdy aplikacji nie widać. */
export const CZEKAJ_NA_START_S = 12;

export function UruchomKamila({ onZnaleziony, onSerwer }: { onZnaleziony?: () => void; onSerwer?: () => void }) {
  if (naTelefonie()) return <NaTelefonie onSerwer={onSerwer} />;
  return <UruchomNaKomputerze onZnaleziony={onZnaleziony} />;
}

/** Telefon: aplikacji tu nie ma. Najpierw pilot do Kamila na komputerze w domu (kod QR), a serwer w UE jako druga droga. */
function NaTelefonie({ onSerwer }: { onSerwer?: () => void }) {
  const L = T.kreator.lokalnie;
  const oferta = useOferta();
  const W = oferta && oferta.sprzedaz !== 'wylaczona' ? T.serwer.wejscia : null;
  return (
    <div className="ok-uruchom ok-telefon">
      <h2 className="ok-telefon-tytul">{L.telefonTytul}</h2>
      <ol className="ok-telefon-kroki">
        <li>{L.telefonKrok1(SYSTEMY_APLIKACJI)}</li>
        <li>{L.telefonKrok2}</li>
        <li>{L.telefonKrok3}</li>
      </ol>
      <p>
        <small>{L.telefonOpis}</small>
      </p>
      <p className="ok-telefon-albo">{W ? W.bezKomputera : L.bezKomputera}</p>
      <div className="ok-uruchom-przyciski">
        {onSerwer ? (
          <button type="button" className="ok-small ok-pobierz" onClick={onSerwer}>
            {W ? W.naSerwerze : L.serwerZapisz}
          </button>
        ) : (
          <a className="ok-small ok-pobierz" href={ADRES_SERWERA()}>
            {W ? W.naSerwerze : L.serwerZapisz}
          </a>
        )}
      </div>
    </div>
  );
}

function UruchomNaKomputerze({ onZnaleziony }: { onZnaleziony?: () => void }) {
  const [klik, setKlik] = useState(0);
  const [nieWstal, setNieWstal] = useState(false);
  const windows = naWindows();
  const znaleziony = useRef(onZnaleziony);
  znaleziony.current = onZnaleziony;
  const szukaj = onZnaleziony !== undefined;

  // Szukamy Kamila co 3 s (gdy rodzic nie robi tego sam): po starcie aplikacji strona idzie dalej bez klikania.
  useEffect(() => {
    if (!szukaj) return;
    let zywy = true;
    const sprawdz = () =>
      apiAi
        .obecnosc()
        .then(() => zywy && znaleziony.current?.())
        .catch(() => {});
    sprawdz();
    const t = window.setInterval(sprawdz, 3000);
    return () => {
      zywy = false;
      window.clearInterval(t);
    };
  }, [szukaj]);

  // Bez kliknięcia też: po ~12 s szukania człowiek dostaje przycisk, zamiast patrzeć na wieczne „Szukam…”.
  useEffect(() => {
    if (!szukaj && !klik) return;
    setNieWstal(false);
    const t = window.setTimeout(() => setNieWstal(true), CZEKAJ_NA_START_S * 1000);
    return () => window.clearTimeout(t);
  }, [klik, szukaj]);

  const L = T.kreator.lokalnie;
  const PobierzTwoj = windows ? PobierzWindows : PobierzMaca;
  const PobierzInny = windows ? PobierzMacaLink : WINDOWS_GOTOWY ? PobierzWindowsLink : null;
  return (
    <div className="ok-inst">
      <ol className="ok-inst-kroki">
        <li className="ok-inst-krok">
          <span className="ok-inst-nr" aria-hidden="true">1</span>
          <div className="ok-inst-tresc">
            <h2>{L.pobierzTytul}</h2>
            <p>{windows ? L.wymaganiaWindows : L.wymaganiaMac}</p>
            <div className="ok-inst-akcje">
              <PobierzTwoj />
              {PobierzInny && <PobierzInny />}
            </div>
          </div>
        </li>
        <li className="ok-inst-krok">
          <span className="ok-inst-nr" aria-hidden="true">2</span>
          <div className="ok-inst-tresc">
            <h2>{L.zainstalujTytul}</h2>
            {windows ? (
              <KrokiWindows />
            ) : (
              <>
                <p>{L.zainstalujMac}</p>
                <details className="ok-inst-pomoc">
                  <summary>{L.blokujeMac}</summary>
                  <p>{L.pomocMac}</p>
                </details>
              </>
            )}
          </div>
        </li>
        <li className={`ok-inst-krok${klik ? ' is-teraz' : ''}`}>
          <span className="ok-inst-nr" aria-hidden="true">3</span>
          <div className="ok-inst-tresc">
            <h2>{L.uruchomTytul}</h2>
            <p>{windows ? L.czekaWindows : L.czekaMac}</p>
            <div className="ok-inst-akcje">
              <a className="ok-small ok-pobierz ok-inst-uruchom" href={URUCHOM_APLIKACJE} onClick={() => setKlik((k) => k + 1)}>
                <Play size={14} weight="fill" aria-hidden="true" /> {L.uruchomPrzycisk}
              </a>
            </div>
            {klik > 0 && !nieWstal && (
              <p className="ok-inst-uwaga">{L.przegladarkaZapyta}</p>
            )}
          </div>
        </li>
      </ol>

      <p className="ok-inst-stan" role="status">
        <Spinner />
        {klik ? L.uruchamiam : L.szukam}
      </p>
      {nieWstal && (
        <div className="ok-inst-blad" role="alert">
          <p>
            {klik ? L.nadalNieWidze : L.nieWidzeJeszcze}
          </p>
          <a className="ok-small ok-pobierz ok-inst-otworz" href={URUCHOM_APLIKACJE} onClick={() => setKlik((k) => k + 1)}>
            <Play size={14} weight="fill" aria-hidden="true" /> {L.otworzPrzycisk}
          </a>
        </div>
      )}
      <p className="ok-inst-drobne">
        {L.siecLokalna}
      </p>
      <details className="ok-dla-programistow">
        <summary>{L.dlaProgramistow}</summary>
        <span className="ok-code">
          <code>
            git clone {GITHUB} openkamil && cd openkamil && uv run openkamil serwer --port {PORT_APLIKACJI}
          </code>
        </span>
      </details>
    </div>
  );
}

function PobierzMaca() {
  return (
    <a className="ok-save ok-pobierz" href={POBIERZ_MAC} download>
      <AppleLogo size={17} weight="fill" aria-hidden="true" /> {T.kreator.lokalnie.pobierzMac} <DownloadSimple size={16} aria-hidden="true" />
    </a>
  );
}

export function PobierzWindows() {
  return (
    <a className="ok-save ok-pobierz" href={POBIERZ_WINDOWS} download>
      <WindowsLogo size={17} weight="fill" aria-hidden="true" /> {T.kreator.lokalnie.pobierzWindows} <DownloadSimple size={16} aria-hidden="true" />
    </a>
  );
}

export function PobierzMacaLink() {
  return (
    <a className="ok-inst-inny" href={POBIERZ_MAC} download>
      {T.kreator.lokalnie.alboMac}
    </a>
  );
}

export function PobierzWindowsLink() {
  return (
    <a className="ok-inst-inny" href={POBIERZ_WINDOWS} download>
      {T.kreator.lokalnie.alboWindows}
    </a>
  );
}
