import type { Slownik } from './index.ts';

type Czesc<S> = { [K in keyof S]?: S[K] extends (...a: never[]) => unknown ? S[K] : S[K] extends readonly unknown[] ? S[K] : S[K] extends object ? Czesc<S[K]> : S[K] };
export type Nakladka = Czesc<Slownik>;

const NIE_MA = 'Na serwerze jeszcze tego nie ma.';

/* Zdania dla przeglądarki połączonej z Kamilem na serwerze, zamiast tych o komputerze (składa je i18n/index.ts). */
export const naSerwerze: Nakladka = {
  telefon: {
    offline: 'Serwer teraz nie odpowiada. Kamil zrobi to, gdy wróci, a wynik pojawi się tutaj.',
    brakSieci: 'Nie ma teraz połączenia z internetem. Wyślę zlecenie, gdy wróci.',
    laczyZlecenie: 'Łączę z serwerem. Wyślę zlecenie, gdy tylko się połączę.',
    pilot: {
      brakSieci: { krotko: 'Brak internetu', dlugo: 'To urządzenie nie ma internetu. Zlecenia wyślę, gdy połączenie wróci.' },
      nieznany: { krotko: 'Serwer nie odpowiada', dlugo: 'Serwer jeszcze się nie odezwał. Próbuję dalej sam. Jego stan zobaczysz w „Twój serwer”.' },
      laczy: { dlugo: 'Łączę z Twoim serwerem.' },
      online: { krotko: 'Połączono', dlugo: 'Kamil na Twoim serwerze odbiera zlecenia, całą dobę.' },
      offline: { krotko: 'Serwer nie odpowiada', dlugo: 'Zlecenia poczekają, a Kamil zrobi je, gdy serwer wróci. Jego stan zobaczysz w „Twój serwer”.' },
      bezKonta: 'Kamil na serwerze nie ma teraz połączonego konta AI, więc nie zrobi zlecenia.',
      odlaczPytanie: 'Odłączyć to urządzenie? Połączysz je znowu w „Twój serwer”.',
      odlaczTen: 'Odłącz to urządzenie',
    },
    pytanie: {
      bezOdpowiedzi: 'Serwer nie odpowiedział. Spróbuj jeszcze raz za chwilę.',
      niedostepny: 'Serwer jest teraz niedostępny. Spróbuj za chwilę albo zobacz jego stan w „Twój serwer”.',
      lacze: 'Łączę się z serwerem. Spróbuj jeszcze raz za chwilę.',
      brakInternetu: 'To urządzenie nie ma internetu.',
      staraAplikacja: 'Serwer ma jeszcze starszą wersję Kamila, która tego nie umie.',
      zaDuze: 'To jest za duże, żeby wysłać na serwer. Podziel to na mniejsze części.',
    },
    plik: {
      nieWyslany: (nazwa) => `Pliku ${nazwa} nie wysłałem: serwer jest teraz niedostępny.`,
      niePotwierdzony: (nazwa) => `Serwer nie potwierdził pliku ${nazwa}. Dołącz go jeszcze raz.`,
      wysylam: (nazwa, procent) => `Wysyłam ${nazwa} na serwer: ${procent}%`,
      naKomputerze: (rozmiar) => `${rozmiar}, na serwerze`,
      pobieram: (procent) => `Pobieram z serwera: ${procent}%`,
      naTelefonie: (rozmiar) => `${rozmiar}, na tym urządzeniu`,
    },
    powiadomienia: {
      uspionyKomputer: 'Powiadomienia wysyła Twój serwer, więc przychodzą także, gdy masz wyłączony komputer.',
      zablokowane: 'Powiadomienia są zablokowane dla tej strony. Odblokuj je w ustawieniach przeglądarki albo telefonu, a potem wróć i włącz.',
      bladBezKlucza: 'Serwer nie podał klucza do powiadomień. Spróbuj jeszcze raz za chwilę.',
    },
  },
  aplikacja: {
    naTwoimKomputerze: 'Na serwerze',
    zalogujNaKomputerze: 'Połącz ponownie',
    dokonczNaKomputerze: 'Tego nie da się jeszcze dokończyć na serwerze. Poproś Kamila, żeby zrobił resztę bez tego.',
    pracujeNaKomputerze: 'Kamil pracuje na Twoim serwerze',
    panel: { starszeNaKomputerze: 'Widać tu ostatnie zlecenia. O starsze zapytaj Kamila.' },
  },
  email: { tylkoWAplikacji: 'E-mail jako drogę do Kamila ustawia tu właściciel serwera. Jeśli to Twój serwer, połącz tę przeglądarkę w „Twój serwer”.' },
  listy: {
    tylkoWAplikacji: 'Listy otwiera tu właściciel serwera. O listy możesz zapytać Kamila w rozmowie.',
    naKomputerze: 'Listy otwiera tu właściciel serwera. Możesz za to zapytać o nie Kamila, na przykład „Ile mamy otwartych reklamacji?”.',
  },
  oknaKamila: { hasla: { tylkoWAplikacji: `${NIE_MA} Gdy strona wymaga logowania, Kamil poprosi Cię o nie w rozmowie, a Ty zalogujesz się w jego przeglądarce.` } },
  poczta: { tylkoWAplikacji: 'Skrzynki podłącza tu właściciel serwera. Jeśli to Twój serwer, połącz tę przeglądarkę w „Twój serwer”.' },
  przypomnieniaZListy: { naKomputerze: 'Osoby i ich zadania widzi tu właściciel serwera. Możesz zapytać o nie Kamila w rozmowie.' },
  pytanieDoOsob: { naKomputerze: 'Odpowiedzi zobaczysz w podsumowaniu od Kamila.' },
  udostepnione: { tylkoWAplikacji: NIE_MA },
  umiejetnosci: { tylkoWAplikacji: 'Łączę z serwerem. Umiejętności zobaczysz, gdy odpowie.' },
  aplikacjePodlaczone: { kluczDokad: (host) => `Klucz jest jak hasło: zostaje zaszyfrowany na Twoim serwerze i trafia tylko do ${host}. Kamil go nie widzi.` },
  wiedzaIDane: {
    tylkoWAplikacji: 'Notion, Confluence i bazy danych podłącza tu właściciel serwera. Jeśli to Twój serwer, połącz tę przeglądarkę w „Twój serwer”.',
    bazy: {
      haslo: 'Hasło zostaje na Twoim serwerze, zaszyfrowane.',
      dodajOpis: 'PostgreSQL, Supabase, MySQL albo MariaDB.',
    },
    formularz: { serwerPrzyklad: 'np. baza.firma.pl (musi być widoczna z internetu)' },
  },
  zgody: { swoboda: { zmianaNaKomputerze: 'Zmienia to właściciel serwera.' } },
  konta: {
    lokalny: {
      nazwa: 'Model w Twojej sieci',
      dziala: 'działa w Twojej sieci',
      wylaczony: 'nie odpowiada, sprawdź, czy jest włączony',
      odlaczyc: (nazwa) => `Odłączyć „${nazwa}”? Sam model zostaje na miejscu, Kamil przestaje na nim pracować.`,
      uzycie: (program) => `${program} działa w Twojej sieci i nie ma limitu. Tempo pracy zależy od sprzętu, na którym stoi.`,
    },
  },
  zaplanowane: {
    wAplikacjiOpisBezSlacka: 'Wpis w zleceniach. Działa bez Slacka.',
    wAplikacjiOpis: 'Wpis w zleceniach.',
  },
  komunikatory: {
    problem: {
      nieOdbiera: (w) => `Kamil na serwerze nie odbiera teraz wiadomości ${w}.`,
      siec: {
        opis: 'Twój serwer nie może się teraz połączyć. Nic nie musisz robić, Kamil próbuje dalej sam.',
        wFormie: 'Twój serwer nie może się teraz połączyć. Spróbuj jeszcze raz za kilka minut.',
      },
      zapis: {
        tytul: 'Na dysku serwera brakuje miejsca',
        opis: 'Wiadomości przychodzą normalnie. Poproś Kamila, żeby usunął niepotrzebne pliki, bo po ponownym uruchomieniu może nie pamiętać połączenia ani nowych grup.',
      },
      przekaznik: { tytul: 'Twój serwer nie ma teraz połączenia', opis: 'Kamil połączy się sam i odbierze wiadomości, które czekają.' },
      aktualizacja: { opis: 'Nowszą wersję wgrywamy na serwer my. Kamil połączy się sam po aktualizacji.' },
      slack: { inny_komputer: { tytul: 'Twoje wiadomości do Kamila trafiają teraz gdzie indziej', opis: 'Slack wysyła je tam, gdzie ostatnio dodano Kamila. Kliknij i zezwól w Slacku, a zaczną przychodzić na Twój serwer.' } },
    },
    telegram: {
      tokenPomoc: 'Kod zostaje na Twoim serwerze, zaszyfrowany. Nie pokazuj go nikomu: kto go ma, steruje botem.',
      odlaczOpis: 'Kamil z Twojego serwera przestanie odpisywać w Telegramie. Zlecenia i pamięć zostają. Samego bota usuniesz w @BotFather.',
    },
    discord: {
      krok3: 'Dodaj Kamila do zespołu na Discordzie',
      krok3Opis: 'Przycisk otworzy Discorda, a Ty wybierzesz tam serwer zespołu. Tak Kamil wie, że to Ty go podłączasz.',
      tokenPomoc: 'Kod zostaje na Twoim serwerze OpenKamil, zaszyfrowany. Nie pokazuj go nikomu: kto go ma, steruje botem.',
      serwerTytul: 'Ostatni krok: dodaj Kamila na serwer Discorda',
      dodajNaSerwer: 'Dodaj na serwer Discorda',
      czekamNaSerwer: 'Czekam, aż Kamil pojawi się na serwerze Discorda…',
      odlaczOpis: 'Kamil z Twojego serwera OpenKamil przestanie odpisywać na Discordzie. Zlecenia i pamięć zostają. Samego bota usuniesz na stronie Discorda.',
    },
    teams: { odlaczono: 'Odłączono Teams. Kamil przestał odpisywać w Teams.' },
  },
  ustawienia: {
    aplikacje: { prawieKazdaOpis: 'Panel sklepu, CRM, system faktur: Kamil otwiera je w swojej przeglądarce, a Ty logujesz się w niej raz.' },
    kontaAi: { brakOpis: 'Kliknij „Połącz konto AI”. Bez niego Kamil nie zrobi żadnego zlecenia.', wygaslo: 'Połączenie wygasło. Kliknij „Połącz konto AI”, żeby Kamil mógł na nim pracować.' },
    zespol: { wAplikacji: 'Zespołu nie da się jeszcze zaprosić z serwera. Osoba, która napisze do Kamila w Slacku, pojawi się tu sama.' },
  },
};
