// Zdania konta. Wspólne (za dużo prób, zły adres, awaria) są w wspolne.js.

import { Odmowa, jezykZ } from './wspolne.js';

const TEKSTY = {
  pl: {
    wylaczone: 'Logowanie do konta jest jeszcze wyłączone. Kamil na tym komputerze działa bez niego.',
    proba: 'Trwa próba konta i wchodzą tylko osoby testujące. Kamil na tym komputerze działa bez konta.',
    poczta: 'Nie udało się wysłać maila z kodem. To nasza awaria. Spróbuj za chwilę.',
    zly: 'Ten kod się nie zgadza. Sprawdź w mailu i wpisz go jeszcze raz.',
    wygasl: 'Ten kod już nie działa. Wyślij nowy.',
    proby: 'Za dużo nieudanych prób. Wyślij nowy kod.',
    urzadzenie: 'Brakuje danych tego urządzenia. Zaktualizuj OpenKamila i spróbuj jeszcze raz.',
    zaloguj: 'Zaloguj się jeszcze raz.',
    wylogowano: 'To urządzenie zostało wylogowane z konta. Możesz zalogować się jeszcze raz.',
    na_komputerze: 'Zrobisz to tylko w aplikacji na tym komputerze, który założył konto.',
    zgoda: 'To potwierdzenie już nie działa. Spróbuj jeszcze raz.',
    ten_sam: 'To jest obecny adres konta. Wpisz nowy.',
    zajety: 'Ten adres ma już swoje konto OpenKamil. Podaj inny.',
    czeka: 'Na tym koncie czeka już inna zmiana. Najpierw ją odwołaj.',
    po_starcie: 'OpenKamila można już pobrać.',
    nazwy: { komputer: 'Komputer', serwer: 'Serwer', telefon: 'Telefon', przegladarka: 'Przeglądarka' },
  },
  en: {
    wylaczone: 'Signing in to an account is still switched off. Kamil on this computer works without it.',
    proba: 'This is a trial and only testers can sign in. Kamil on this computer works without an account.',
    poczta: 'We could not send the email with the code. It is our fault. Try again in a moment.',
    zly: 'This code does not match. Check the email and enter it again.',
    wygasl: 'This code no longer works. Send a new one.',
    proby: 'Too many failed attempts. Send a new code.',
    urzadzenie: 'The details of this device are missing. Update OpenKamil and try again.',
    zaloguj: 'Sign in again.',
    wylogowano: 'This device was signed out of the account. You can sign in again.',
    na_komputerze: 'You can only do this in the app on the computer that created the account.',
    zgoda: 'This confirmation no longer works. Try again.',
    ten_sam: 'This is the current address of the account. Enter a new one.',
    zajety: 'This address already has its own OpenKamil account. Use a different one.',
    czeka: 'Another change is already waiting on this account. Cancel it first.',
    po_starcie: 'OpenKamil is already available to download.',
    nazwy: { komputer: 'Computer', serwer: 'Server', telefon: 'Phone', przegladarka: 'Browser' },
  },
};

export const tekst = (jezyk, klucz) => TEKSTY[jezykZ(jezyk)][klucz];
export const stop = (status, klucz, jezyk, reszta) => new Odmowa(status, klucz, tekst(jezyk, klucz), reszta);

/** Wersja warunków konta (openkamil.com/pl/warunki-konta/). Po zmianie konto zapisze nową przy kolejnym logowaniu, nikogo nie wylogowując. */
export const WARUNKI = '2026-12-30';

/** Treść zatwierdzona 26.12.2026. Kodu nie ma w temacie, bo temat widać na zablokowanym telefonie. */
export const mailZKodem = {
  pl: kod => ({
    temat: 'Twój kod do OpenKamila',
    naglowek: 'Twój kod do OpenKamila',
    tekst: ['Wpisz ten kod w oknie, w którym się logujesz:'],
    kod,
    po: ['Kod działa 10 minut. Nikomu go nie podawaj, my też nigdy o niego nie zapytamy.', 'Jeśli to nie Ty się logujesz, nic nie rób. Bez tego kodu nikt nie wejdzie na Twoje konto.'],
  }),
  en: kod => ({
    temat: 'Your OpenKamil code',
    naglowek: 'Your OpenKamil code',
    tekst: ['Enter this code in the window where you are signing in:'],
    kod,
    po: ['The code works for 10 minutes. Do not share it with anyone, we will never ask you for it either.', 'If you are not signing in, do nothing. Nobody can get into your account without this code.'],
  }),
};

/** Kod na nowy adres. Szkic: treść czeka na zatwierdzenie, tak jak wszystkie wiadomości poniżej. */
export const mailZKodemZmiany = {
  pl: kod => ({
    temat: 'Potwierdź nowy adres w OpenKamilu',
    naglowek: 'Potwierdź nowy adres',
    tekst: ['Wpisz ten kod w oknie, w którym zmieniasz mail konta:'],
    kod,
    po: ['Kod działa 10 minut. Nikomu go nie podawaj.', 'Jeśli to nie Ty zmieniasz adres, nic nie rób. Bez tego kodu nic się nie zmieni.'],
  }),
  en: kod => ({
    temat: 'Confirm your new address in OpenKamil',
    naglowek: 'Confirm your new address',
    tekst: ['Enter this code in the window where you are changing the account email:'],
    kod,
    po: ['The code works for 10 minutes. Do not share it with anyone.', 'If you are not changing your address, do nothing. Nothing will change without this code.'],
  }),
};

const NAPISZ = { pl: 'Jeśli to nie Ty, napisz do nas: contact@openkamil.com.', en: 'If this was not you, write to us: contact@openkamil.com.' };

/** Stary adres po zmianie. Nowego nie podajemy, bo starą skrzynkę może czytać ktoś inny. */
export const mailZmieniony = {
  pl: () => ({ temat: 'Mail Twojego konta OpenKamil został zmieniony', tekst: ['Na konto wchodzi się teraz innym adresem, a ten już do niego nie prowadzi.', NAPISZ.pl] }),
  en: () => ({ temat: 'The email of your OpenKamil account was changed', tekst: ['The account now uses a different address, and this one no longer opens it.', NAPISZ.en] }),
};

export const mailUsuniete = {
  pl: () => ({ temat: 'Twoje konto OpenKamil zostało usunięte', tekst: ['Usunęliśmy adres i listę urządzeń. Rozmowy i pliki zostały na Twoim komputerze, a Kamil działa tam dalej.', NAPISZ.pl] }),
  en: () => ({ temat: 'Your OpenKamil account was deleted', tekst: ['We deleted your address and the list of devices. Your conversations and files are still on your computer, and Kamil keeps working there.', NAPISZ.en] }),
};

const dzien = (jezyk, kiedy) => new Date(kiedy).toLocaleDateString(jezyk === 'en' ? 'en-GB' : 'pl-PL', { day: 'numeric', month: 'long', timeZone: 'Europe/Warsaw' });

/** Konto bez komputera, który by potwierdził: stary adres ma 7 dni na odwołanie. */
export const mailCzeka = {
  pl: { usun: (kiedy, link) => ({ temat: 'Za 7 dni usuniemy Twoje konto OpenKamil', tekst: [`Ktoś zalogowany na to konto poprosił o jego usunięcie. Zrobimy to ${dzien('pl', kiedy)}. Jeśli to Ty, nic nie rób.`], przycisk: ['Nie usuwaj konta', link], po: ['Jeśli to nie Ty, kliknij przycisk i zmień hasło do tej skrzynki.'] }),
    mail: (kiedy, link) => ({ temat: 'Za 7 dni zmienimy mail Twojego konta OpenKamil', tekst: [`Ktoś zalogowany na to konto poprosił o zmianę adresu. Zrobimy to ${dzien('pl', kiedy)}, a do tego czasu działa obecny. Jeśli to Ty, nic nie rób.`], przycisk: ['Nie zmieniaj adresu', link], po: ['Jeśli to nie Ty, kliknij przycisk i zmień hasło do tej skrzynki.'] }) },
  en: { usun: (kiedy, link) => ({ temat: 'We will delete your OpenKamil account in 7 days', tekst: [`Someone signed in to this account asked to delete it. We will do it on ${dzien('en', kiedy)}. If this was you, do nothing.`], przycisk: ['Keep the account', link], po: ['If this was not you, click the button and change the password to this mailbox.'] }),
    mail: (kiedy, link) => ({ temat: 'We will change the email of your OpenKamil account in 7 days', tekst: [`Someone signed in to this account asked to change its address. We will do it on ${dzien('en', kiedy)}, and the current one works until then. If this was you, do nothing.`], przycisk: ['Keep the address', link], po: ['If this was not you, click the button and change the password to this mailbox.'] }) },
};

/** Usunięcie bez komputera, który założył konto. Data jest najwcześniejsza, bo gdy tamten się odezwie, sama nic nie zrobi. */
export const mailCzekaNaCisze = {
  pl: (kiedy, link, komputer) => ({ temat: 'Prośba o usunięcie Twojego konta OpenKamil', tekst: [`Ktoś zalogowany na to konto poprosił o jego usunięcie. Zrobimy to ${dzien('pl', kiedy)}, jeśli do tego dnia nie odezwie się komputer, który założył konto: ${komputer}. Gdy się odezwie, usunięcie trzeba będzie potwierdzić na nim. Jeśli to Ty i nie masz już tego komputera, nic nie rób.`], przycisk: ['Nie usuwaj konta', link], po: ['Jeśli to nie Ty, kliknij przycisk i zmień hasło do tej skrzynki.'] }),
  en: (kiedy, link, komputer) => ({ temat: 'A request to delete your OpenKamil account', tekst: [`Someone signed in to this account asked to delete it. We will do it on ${dzien('en', kiedy)}, unless the computer that created the account is in contact by then: ${komputer}. If it is, the deletion will have to be confirmed on it. If this was you and you no longer have that computer, do nothing.`], przycisk: ['Keep the account', link], po: ['If this was not you, click the button and change the password to this mailbox.'] }),
};

/** Strona, na którą prowadzi link z maila. Sam link niczego nie robi, bo otwierają go też skanery poczty. */
export const STRONA_ODWOLANIA = {
  pl: { tytul: 'Odwołać zmianę na koncie?', opis: 'Konto i adres zostaną takie, jak są.', przycisk: 'Odwołaj', gotowe: 'Odwołane', gotoweOpis: 'Konto i adres zostają bez zmian. Zmień jeszcze hasło do swojej skrzynki, jeśli prosił o to ktoś inny.', nie: 'Tu nie ma już czego odwołać', nieOpis: 'Ten link był użyty albo stracił ważność.' },
  en: { tytul: 'Cancel the change to the account?', opis: 'The account and the address will stay as they are.', przycisk: 'Cancel the change', gotowe: 'Cancelled', gotoweOpis: 'The account and the address stay the same. If someone else asked for this, change the password to your mailbox too.', nie: 'There is nothing left to cancel', nieOpis: 'This link was already used or has expired.' },
};

/** Jedyna wiadomość dla kogoś, kto kliknął „Przypomnij mi”. Treść zatwierdził właściciel 1.01.2027. */
export const mailPrzypomnienie = {
  pl: (pobierz, usun) => ({ temat: 'OpenKamila można już pobrać', powitanie: 'Cześć, tu Kamil!', tekst: ['Obiecałem dać znać, więc jestem. Możesz mnie już pobrać na Maca i Windowsa.', 'Podłącz swoje konto AI i daj mi pierwsze zadanie.'], przycisk: ['Pobierz OpenKamila', pobierz], drugi: ['Usuń mój adres', usun, 'Piszę tylko ten jeden raz, bo na openkamil.com kliknięto „Przypomnij mi”. Twój adres skasujemy za 7 dni.'] }),
  en: (pobierz, usun) => ({ temat: 'OpenKamil is ready to download', powitanie: 'Hi, Kamil here!', tekst: ['I promised to let you know, so here I am. You can now download me for Mac and Windows.', 'Connect your AI account and give me my first task.'], przycisk: ['Download OpenKamil', pobierz], drugi: ['Delete my address', usun, 'I am writing only this once, because someone clicked “Remind me” on openkamil.com with this address. We will delete your address in 7 days.'] }),
};

export const STRONA_PRZYPOMNIENIA = {
  pl: { tytul: 'Usunąć Twój adres?', opis: 'Skasujemy go z listy przypomnień.', przycisk: 'Usuń mój adres', gotowe: 'Usunięty', gotoweOpis: 'Twojego adresu nie ma już na liście przypomnień.', nie: 'Tego adresu już nie mamy', nieOpis: 'Nie ma go na liście przypomnień.' },
  en: { tytul: 'Delete your address?', opis: 'We will remove it from the reminder list.', przycisk: 'Delete my address', gotowe: 'Deleted', gotoweOpis: 'Your address is no longer on the reminder list.', nie: 'We no longer have this address', nieOpis: 'It is not on the reminder list.' },
};
