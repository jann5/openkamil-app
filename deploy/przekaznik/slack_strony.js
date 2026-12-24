// Teksty stron „Dodaj do Slacka” (wygląd, język i przycisk powrotu: strony.js).
import { esc, poAngielsku, strona, zeSpisu } from './strony.js';

const DO_SLACKA_S = 3; // po tylu sekundach strona sama otwiera rozmowę z Kamilem

const STRONY = {
  uruchamiane: {
    status: 503,
    czekaj: true,
    pl: ['Chwilka', 'Dodawanie Kamila do Slacka jest właśnie uruchamiane. Spróbuj za kilka minut.'],
    en: ['One moment', 'Adding Kamil to Slack is just being set up. Try again in a few minutes.'],
  },
  z_aplikacji: {
    status: 400,
    pl: ['Otwórz z aplikacji', 'Kamila dodaje się do Slacka z aplikacji OpenKamil na komputerze: tam jest przycisk „Dodaj do Slacka”.'],
    en: ['Start from the app', 'You add Kamil to Slack from the OpenKamil app on your computer, with the “Add to Slack” button.'],
  },
  anulowane: {
    pl: ['Nie dodano Kamila', 'Zgoda w Slacku została anulowana. Możesz wrócić do aplikacji OpenKamil i kliknąć „Dodaj do Slacka” jeszcze raz.'],
    en: ['Kamil wasn’t added', 'You cancelled in Slack. You can go back to the OpenKamil app and click “Add to Slack” again.'],
  },
  zgoda_admina: {
    pl: [
      'Potrzebna zgoda administratora',
      'Wyślij prośbę w Slacku. Gdy administrator się zgodzi, wróć do aplikacji OpenKamil i kliknij „Dodaj do Slacka” jeszcze raz.',
    ],
    en: ['An admin needs to approve this', 'Send the request in Slack. Once an admin approves, go back to the OpenKamil app and click “Add to Slack” again.'],
  },
  wygasl: {
    status: 400,
    pl: ['Link wygasł', 'Wróć do aplikacji OpenKamil i kliknij „Dodaj do Slacka” jeszcze raz.'],
    en: ['This link has expired', 'Go back to the OpenKamil app and click “Add to Slack” again.'],
  },
  odmowa: {
    status: 502,
    pl: ['Slack odmówił', 'Nie udało się dokończyć dodawania. Wróć do aplikacji OpenKamil i kliknij „Dodaj do Slacka” jeszcze raz.'],
    en: ['Slack said no', 'Adding Kamil didn’t go through. Go back to the OpenKamil app and click “Add to Slack” again.'],
  },
  // Odświeżona strona powrotu: Slack przyjmuje kod tylko raz.
  juz_zrobione: {
    pl: ['Ten krok jest już zrobiony', 'Zajrzyj do Slacka: Kamil powinien już tam być. Jeśli go nie ma, wróć do aplikacji OpenKamil i kliknij „Dodaj do Slacka” jeszcze raz.'],
    en: ['This step is already done', 'Check Slack: Kamil should already be there. If he isn’t, go back to the OpenKamil app and click “Add to Slack” again.'],
  },
};

/** Strona bez dodania Kamila. `co`: klucz z STRONY. */
export function stronaBez(req, co) {
  return zeSpisu(req, STRONY[co]);
}

/** Kamil jest w Slacku. Rozmowa z nim otwiera się sama, a przycisk zostaje, gdyby przeglądarka tego nie zrobiła. */
export function stronaGotowe(req, { nazwa, tylkoOsoba, adres }) {
  const en = poAngielsku(req);
  const n = `<b>${esc(nazwa || (en ? 'your Slack' : 'Waszym Slacku'))}</b>`;
  const tresc = tylkoOsoba
    ? en
      ? `In ${n} Kamil now works for you, on your own AI account. We’re opening your chat with him.`
      : `W ${n} Kamil pracuje teraz dla Ciebie, na Twoim koncie AI. Otwieramy rozmowę z nim.`
    : en
      ? `Kamil is now in ${n} and waiting for you in a direct message. We’re opening your chat with him.`
      : `Kamil jest już w ${n} i czeka na Ciebie w wiadomości prywatnej. Otwieramy rozmowę z nim.`;
  const przycisk = { href: adres, tekst: en ? 'Open Slack' : 'Otwórz Slacka' };
  return strona(en, en ? 'Kamil is in Slack' : 'Kamil jest w Slacku', tresc, [przycisk], { samaPoS: DO_SLACKA_S });
}
