/*
 * /start/ na stronie w internecie: jeden prosty ekran zamiast makiety. Pobierz aplikację na Maca albo otwórz ją, jeśli
 * już jest na tym komputerze. Bez przykładowych danych. Po polsku albo po angielsku (?lang=pl|en, inaczej język
 * przeglądarki; src/i18n), bo prowadzą tu obie wersje strony.
 *
 * Prawdziwe drogi przez /start/ zostają bez zmian (pokazuje je Konfiguracja): telefon z kodem QR (#para=…, sparowany
 * telefon), zaproszenie do zespołu (?dolacz=…), serwer w UE (?sciezka=serwer), aplikacja OpenKamil na komputerze
 * (?w=aplikacja albo port aplikacji) i podgląd na localhost dla programistów.
 *
 * Gdy serwer da się kupić (oferta z centrali), najpierw jest wybór: ten komputer albo serwer. Pobieranie jest pod
 * „Na tym komputerze” (?sciezka=komputer). Gdy sprzedaż jest wyłączona, wyboru nie ma i od razu widać pobieranie.
 */
import { useEffect, useState, type ReactNode } from 'react';
import { AppleLogo, DownloadSimple, Play } from '@phosphor-icons/react';
import tloGory from '../assets/tlo-gory.webp';
import { Mark } from '../ui/Logo';
import { wOknie } from './apiAi';
import { adresAplikacji } from './dolaczenie';
import { naMacu, naTelefonie, naWindows, PobierzMacaLink, PobierzWindows, PobierzWindowsLink, WINDOWS_GOTOWY } from './kamilLokalnie';
import { KrokiWindows } from './NaWindows';
import { pilotAktywny } from './telefon';
import { LinkWlasny } from './LinkWlasny';
import PasekStrony from './PasekStrony';
import Rama from './Rama';
import { useOferta } from './serweryApi';
import WyborMiejsca from './WyborMiejsca';
import { jezyk, T } from '../i18n';
import { ADRES_WEJSCIA_MAILEM, WEJSCIE_MAILEM } from '../konto/drogaMaila';
import { pobieraOdRazu, POBIERZ_OD_RAZU, pokazacProstyStart } from './prostyStart';
import { biletZHasza } from '../app/przejecieZdalnie';

/** Instalator na Maca: ten sam adres, którego używa strona (Worker serwuje go spod /pobierz/). */
export const POBIERZ_MAC_ZE_STRONY = '/pobierz/OpenKamil-mac.dmg';

/** Czy pokazać prosty ekran zamiast konfiguracji (zasady w prostyStart.ts). */
export const prostyStart = () =>
  pokazacProstyStart({
    host: location.hostname,
    szukaj: location.search,
    hasz: location.hash,
    wAplikacji: wOknie(),
    sparowany: pilotAktywny(),
  });

/** Tyle najwyżej czekamy na ofertę z pustym tłem. Później zostaje pobieranie, bez podmiany ekranu pod palcami. */
const CZEKAJ_NA_OFERTE_MS = 600;
const przejdz = (szukaj: string) => location.assign(`${location.pathname}?${szukaj}`);
/** Raz na wybór: znacznik znika z adresu, więc odświeżenie strony nie pobiera drugi raz. */
function pobierzRaz() {
  if (!pobieraOdRazu(location.search)) return;
  const u = new URL(location.href);
  u.searchParams.delete('pobierz');
  history.replaceState(history.state, '', u);
  if (!naMacu()) return;
  const a = document.createElement('a');
  a.href = POBIERZ_MAC_ZE_STRONY;
  a.download = '';
  a.click();
}

export default function StartStrony() {
  // „Przejmij przeglądarkę” otwarte tam, gdzie Kamil nie jest połączony: o aplikacji na Maca nie ma co mówić.
  return biletZHasza(location.hash) ? <PrzejmijGdzieIndziej /> : <PobierzAplikacje />;
}

function PrzejmijGdzieIndziej() {
  const t = T.przejmij.zdalnie;
  return <ProstyEkran tytul={t.bezParyTytul} wstep={t.bezPary} />;
}

export function ProstyEkran({ tytul, wstep, children }: { tytul: string; wstep: string; children?: ReactNode }) {
  return (
    <main className="ok-screen">
      <div className="ok-bg is-on" style={{ backgroundImage: `url(${tloGory})` }} aria-hidden="true" />
      <PasekStrony jezyk={jezyk} />
      <section className="ok-setup" aria-labelledby="ok-title">
        <header className="ok-header">
          <div className="ok-account-row">
            <Mark size={30} />
          </div>
          <h1 id="ok-title">{tytul}</h1>
          <p className="ok-intro">{wstep}</p>
        </header>
        {children}
      </section>
    </main>
  );
}

function PobierzAplikacje() {
  const t = T.start;
  const windows = naWindows();
  const oferta = useOferta();
  const [bezWyboru, setBezWyboru] = useState(() => new URLSearchParams(location.search).get('sciezka') === 'komputer');
  const [samo] = useState(() => pobieraOdRazu(location.search) && naMacu());
  useEffect(pobierzRaz, []);
  const czeka = !bezWyboru && oferta === null;
  useEffect(() => {
    if (!czeka) return;
    const x = window.setTimeout(() => setBezWyboru(true), CZEKAJ_NA_OFERTE_MS);
    return () => window.clearTimeout(x);
  }, [czeka]);
  const sprzedajemy = oferta !== null && oferta.sprzedaz !== 'wylaczona';
  useEffect(() => {
    document.title = t.tytulStrony;
  }, [t.tytulStrony]);

  if (czeka) return <Rama ekran="start/czekam" tytul="" pusta />;
  if (sprzedajemy && !bezWyboru)
    return (
      <Rama ekran="konto/wybor" tytul={T.kontoKamila.gdzie.tytul} komputer auto>
        <WyborMiejsca oferta={oferta} onKomputer={() => przejdz(naMacu() ? POBIERZ_OD_RAZU.slice(1) : 'sciezka=komputer')} onSerwer={() => przejdz('sciezka=serwer')} onMam={() => przejdz('sciezka=serwer&widok=moj')} />
      </Rama>
    );
  return (
    <main className="ok-screen">
      <div className="ok-bg is-on" style={{ backgroundImage: `url(${tloGory})` }} aria-hidden="true" />
      <PasekStrony jezyk={jezyk} />
      <section className="ok-setup" aria-labelledby="ok-title">
        <header className="ok-header">
          <div className="ok-account-row">
            <Mark size={30} />
          </div>
          <h1 id="ok-title">{WINDOWS_GOTOWY ? t.naWindows.tytul : t.tytul}</h1>
        </header>
        <div className="ok-inst">
          {naTelefonie() && <p className="ok-inst-stan">{WINDOWS_GOTOWY ? t.naWindows.telefon : t.telefon}</p>}
          {WEJSCIE_MAILEM && (
            <p className="ok-inst-drobne">
              {T.kontoKamila.telefon.maszKamila}{' '}
              <a className="ok-inst-inny" href={ADRES_WEJSCIA_MAILEM}>
                {T.kontoKamila.telefon.mailem}
              </a>
            </p>
          )}
          <ol className="ok-inst-kroki">
            <li className="ok-inst-krok">
              <span className="ok-inst-nr" aria-hidden="true">1</span>
              <div className="ok-inst-tresc">
                <h2>{t.pobierz}</h2>
                <p>{windows ? T.kreator.lokalnie.wymaganiaWindows : t.wymagania}</p>
                <div className="ok-inst-akcje">
                  {windows ? (
                    <PobierzWindows />
                  ) : (
                    <a className="ok-save ok-pobierz" href={POBIERZ_MAC_ZE_STRONY} download>
                      <AppleLogo size={17} weight="fill" aria-hidden="true" /> {t.przyciskPobierz}{' '}
                      <DownloadSimple size={16} aria-hidden="true" />
                    </a>
                  )}
                  {windows ? <PobierzMacaLink /> : WINDOWS_GOTOWY && <PobierzWindowsLink />}
                </div>
                {samo && <p className="ok-start-samo" role="status">{t.samo}</p>}
                <h3 className="ok-start-h">{t.pierwszeOtwarcie}</h3>
                {windows ? (
                  <KrokiWindows />
                ) : (
                  <>
                    <p>{t.bezPodpisu}</p>
                    <ol className="ok-kroki-pobierania ok-start-kroki">
                      {t.kroki.map((k) => (
                        <li key={k}>{k}</li>
                      ))}
                    </ol>
                  </>
                )}
              </div>
            </li>
            <li className="ok-inst-krok">
              <span className="ok-inst-nr" aria-hidden="true">2</span>
              <div className="ok-inst-tresc">
                <h2>{t.otworz}</h2>
                <div className="ok-inst-akcje">
                  <a className="ok-small ok-pobierz ok-inst-uruchom" href={adresAplikacji()}>
                    <Play size={14} weight="fill" aria-hidden="true" /> {t.przyciskOtworz}
                  </a>
                </div>
              </div>
            </li>
          </ol>
          <p className="ok-inst-drobne">
            {!WINDOWS_GOTOWY && t.windows}
            {sprzedajemy && (
              <>
                {' '}
                <a className="ok-inst-inny" href="?sciezka=serwer">
                  {T.serwer.wejscia.zobacz}
                </a>
              </>
            )}
          </p>
          {!sprzedajemy && <LinkWlasny onWlasny={() => przejdz('sciezka=wlasny')} />}
        </div>
      </section>
    </main>
  );
}
