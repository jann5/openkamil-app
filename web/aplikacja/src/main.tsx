import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './fonts.css';
import './styles.css';
import './ui/windows.css';
import Konfiguracja from './onboarding/Konfiguracja';
import PomocKamilowi from './onboarding/PomocKamilowi';
import StartStrony, { prostyStart } from './onboarding/StartStrony';
import KodZQr from './konto/KodZQr';
import ZmianaZLinku from './konto/ZmianaZLinku';
import WejscieMailem from './konto/WejscieMailem';
import { wejscieMailemTutaj } from './konto/drogaMaila';
import TelefonBezPary from './onboarding/TelefonBezPary';
import { wOknie } from './onboarding/apiAi';
import KamilWOknie, { ekranOkna } from './konto/KamilWOknie';
import { pilnujOkna } from './onboarding/okno';
import PoLogowaniu from './onboarding/PoLogowaniu';
import { czytajPowrot } from './onboarding/czytajPowrot';
import { pomocZHasza } from './onboarding/pomoc';
import { innyKomputerWLinku, odlaczonyNaKomputerze, pilotAktywny } from './onboarding/telefon';
import { wlasnyZAdresu } from './onboarding/wlasnyWlaczony';
import { czytajWejscie } from './onboarding/serwery';
import { urzadzenie } from './onboarding/telefonPwa';
import Aktualizacja from './ui/Aktualizacja';
import Powitanie from './ui/Powitanie';
import { wlaczKlawiature } from './ui/klawiatura';
import { NA_WINDOWS } from './ui/system';

if (NA_WINDOWS) document.documentElement.dataset.system = 'windows';

// ?ruch włącza animacje także przy ograniczonym ruchu (przeglądarka testowa ma go wyłączonego).
if (new URLSearchParams(location.search).has('ruch')) document.documentElement.classList.add('force-motion');

wlaczKlawiature();

// Ikona Kamila na ekranie początkowym telefonu bez pary z komputerem albo telefon, który komputer właśnie odłączył:
// jak połączyć od nowa, zamiast „Pobierz aplikację”. Płatność, link z maila, „Twój serwer” i „Własny serwer” mają pierwszeństwo.
const naTwojSerwer = () => {
  const w = czytajWejscie(location.search, location.hash);
  return !!(w.kod || w.moj || w.powrot) || wlasnyZAdresu(location.search);
};
const ikonaBezPary = () =>
  !wOknie() && (urzadzenie().zEkranu || odlaczonyNaKomputerze()) && !pilotAktywny() && !naTwojSerwer() && !/^#para=/.test(location.hash);

// Jednorazowe wejście osoby z zespołu ze Slacka: działa w każdej przeglądarce, także bez pary.
const pomoc = pomocZHasza(location.hash);

// Powrót z logowania do aplikacji podłączanej na serwerze. Kod od razu znika z paska adresu i historii.
const powrot = wOknie() ? null : czytajPowrot(location.search);
if (powrot) history.replaceState(null, '', location.pathname);

// Kod QR z „Dodaj telefon” na komputerze. Jest jednorazowy i wpuszcza do Kamila, więc z paska adresu i historii znika
// od razu, także zepsuty.
const kodQr = !wOknie() && location.hash.startsWith('#kod=') ? location.hash : null;
if (kodQr) history.replaceState(null, '', location.pathname + location.search);

// Stary link z parą na telefonie, który ma już inny komputer: bez zgody człowieka nic się nie przełącza.
const zmianaKomputera = !wOknie() && innyKomputerWLinku();

// Okno na komputerze: Kamil pracuje tutaj albo na innym komputerze z konta. Wybór ma własny ekran zamiast aplikacji.
const miejsceKamila = ekranOkna();
if (!miejsceKamila) void pilnujOkna();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {/* Na stronie w internecie /start/ to prosty ekran „Pobierz albo otwórz aplikację”, bez makiety. */}
    {miejsceKamila ? <KamilWOknie co={miejsceKamila} /> : kodQr ? <KodZQr kod={kodQr} /> : zmianaKomputera ? <ZmianaZLinku /> : powrot ? <PoLogowaniu powrot={powrot} /> : pomoc ? <PomocKamilowi wejscie={pomoc} /> : wejscieMailemTutaj() ? <WejscieMailem /> : ikonaBezPary() ? <TelefonBezPary /> : prostyStart() ? <StartStrony /> : <Konfiguracja />}
    <Aktualizacja />
    <Powitanie />
  </StrictMode>,
);
