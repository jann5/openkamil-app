// Teksty stron „Dodaj do Teams” (wygląd, język i przycisk powrotu: strony.js). Teams nie odsyła człowieka z powrotem na
// naszą stronę: kończy się wiadomością „Połącz KOD” do Kamila, więc nie ma tu stron „anulowane” ani „odmowa” jak w Slacku.
import { esc, poAngielsku, strona, zeSpisu } from './strony.js';

const STRONY = {
  uruchamiane: {
    status: 503,
    czekaj: true,
    pl: ['Chwilka', 'Dodawanie Kamila do Teams jest właśnie uruchamiane. Spróbuj za kilka minut.'],
    en: ['One moment', 'Adding Kamil to Teams is just being set up. Try again in a few minutes.'],
  },
  z_aplikacji: {
    status: 400,
    pl: ['Otwórz z aplikacji', 'Kamila dodaje się do Teams z aplikacji OpenKamil na komputerze: tam jest przycisk „Dodaj do Teams”.'],
    en: ['Start from the app', 'You add Kamil to Teams from the OpenKamil app on your computer, with the “Add to Teams” button.'],
  },
  za_duzo: {
    status: 429,
    czekaj: true,
    pl: ['Za dużo prób', 'Ostatnio było tu za dużo prób dodania Kamila do Teams. Spróbuj ponownie za {ile}.'],
    en: ['Too many tries', 'There have been too many tries to add Kamil to Teams from here. Try again in {ile}.'],
  },
};

/** Pierwsze słowo wiadomości, która łączy Teams z komputerem. Obie wersje przyjmuje `kodZWiadomosci` (teams.js). */
const POLACZ = { pl: 'Połącz', en: 'Connect' };

const ZLY_KOD = {
  pl: 'Ten kod nie działa albo wygasł. Otwórz aplikację OpenKamil i kliknij „Dodaj do Teams” jeszcze raz.',
  en: 'This code doesn’t work or has expired. Open the OpenKamil app and click “Add to Teams” again.',
};

/** Odpowiedź na zły kod w języku wiadomości, którą ktoś wysłał. */
export function zlyKod(tekst) {
  return /\bconnect\b/i.test(tekst || '') ? ZLY_KOD.en : ZLY_KOD.pl;
}

/** Strona bez kodu parowania. `co`: klucz z STRONY. */
export function stronaBez(req, co, opcje) {
  return zeSpisu(req, STRONY[co], opcje);
}

/** Dwa kroki: aplikacja Kamil do Teams, potem gotowa wiadomość z kodem do bota `bot`. */
export function stronaKroki(req, { kod, instaluj, bot }) {
  const en = poAngielsku(req);
  const wiadomosc = `${en ? POLACZ.en : POLACZ.pl} ${kod}`;
  const polacz = `https://teams.microsoft.com/l/chat/0/0?users=${encodeURIComponent(bot)}&message=${encodeURIComponent(wiadomosc)}`;
  const tresc = en
    ? `First add the Kamil app in Teams. Then connect it to this computer: the message <code>${esc(wiadomosc)}</code> is already written, just send it. The code works for 30 minutes.`
    : `Najpierw dodaj aplikację Kamil w Teams. Potem połącz ją z tym komputerem: wiadomość <code>${esc(wiadomosc)}</code> jest już napisana, wystarczy ją wysłać. Kod działa 30 minut.`;
  return strona(en, en ? 'Kamil in Teams' : 'Kamil w Teams', tresc, [
    { href: instaluj, tekst: en ? '1. Add Kamil to Teams' : '1. Dodaj Kamila do Teams' },
    { href: polacz, tekst: en ? '2. Connect to this computer' : '2. Połącz z tym komputerem' },
  ]);
}
