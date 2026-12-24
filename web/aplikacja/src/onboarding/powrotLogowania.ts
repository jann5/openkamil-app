/*
 * Logowanie do Notion, Linear i innych aplikacji z panelu serwera. Strona dostawcy otwiera się w nowej karcie i po
 * zgodzie wraca na /start/ z jednorazowym kodem. Kod oddajemy Kamilowi szyfrowanym połączeniem tej przeglądarki
 * (src/openkamil/powrot_logowania.py), a w oknie aplikacji na komputerze ta droga nie istnieje.
 */
import { pilotAktywny } from './telefon';

/** Karta na stronę logowania. W panelu trzeba ją otworzyć od razu w kliknięciu, inaczej przeglądarka ją zablokuje;
 *  w aplikacji na komputerze adres otwiera zwykła przeglądarka. */
export function kartaLogowania(): { idz: (adres: string) => void; zamknij: () => void } {
  const karta = pilotAktywny() ? window.open('', '_blank') : null;
  return {
    idz: (adres) => {
      if (!karta) return void window.open(adres, '_blank', 'noopener');
      karta.opener = null; // strona dostawcy nie ma dostępu do panelu
      karta.location.replace(adres);
    },
    zamknij: () => karta?.close(),
  };
}
