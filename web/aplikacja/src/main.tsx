import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './fonts.css';
import './styles.css';
import './ui/windows.css';
import Konfiguracja from './onboarding/Konfiguracja';
import PomocKamilowi from './onboarding/PomocKamilowi';
import StartStrony, { prostyStart } from './onboarding/StartStrony';
import TelefonBezPary from './onboarding/TelefonBezPary';
import { wAplikacji } from './onboarding/apiAi';
import PoLogowaniu from './onboarding/PoLogowaniu';
import { czytajPowrot } from './onboarding/czytajPowrot';
import { pomocZHasza } from './onboarding/pomoc';
import { odlaczonyNaKomputerze, pilotAktywny } from './onboarding/telefon';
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
// jak połączyć od nowa, zamiast „Pobierz aplikację”. Płatność, link z maila i „Twój serwer” mają pierwszeństwo.
const naTwojSerwer = () => {
  const w = czytajWejscie(location.search, location.hash);
  return !!(w.kod || w.moj || w.powrot);
};
const ikonaBezPary = () =>
  !wAplikacji() && (urzadzenie().zEkranu || odlaczonyNaKomputerze()) && !pilotAktywny() && !naTwojSerwer() && !/^#para=/.test(location.hash);

// Jednorazowe wejście osoby z zespołu ze Slacka: działa w każdej przeglądarce, także bez pary.
const pomoc = pomocZHasza(location.hash);

// Powrót z logowania do aplikacji podłączanej na serwerze. Kod od razu znika z paska adresu i historii.
const powrot = wAplikacji() ? null : czytajPowrot(location.search);
if (powrot) history.replaceState(null, '', location.pathname);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {/* Na stronie w internecie /start/ to prosty ekran „Pobierz albo otwórz aplikację”, bez makiety. */}
    {powrot ? <PoLogowaniu powrot={powrot} /> : pomoc ? <PomocKamilowi wejscie={pomoc} /> : ikonaBezPary() ? <TelefonBezPary /> : prostyStart() ? <StartStrony /> : <Konfiguracja />}
    <Aktualizacja />
    <Powitanie />
  </StrictMode>,
);
