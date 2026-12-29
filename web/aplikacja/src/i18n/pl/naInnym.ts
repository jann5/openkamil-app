import type { Nakladka } from './naSerwerze.ts';

/* Zdania dla okna, w którym widać Kamila pracującego na innym komputerze (onboarding/gdzie.ts). „Ten komputer” to wtedy
 * laptop, przy którym człowiek siedzi, więc zdania o komputerze Kamila podają jego nazwę. */
export const naInnym = (n: string): Nakladka => {
  const zrob = `Zrób to na komputerze ${n}.`;
  const tam = `na komputerze ${n}, w aplikacji OpenKamil`;
  const wlacz = `Włącz komputer ${n} albo go obudź i sprawdź, czy ma internet.`;
  return {
    telefon: {
      offline: `Komputer ${n} jest wyłączony, uśpiony albo nie ma internetu. Włącz go albo obudź. Wiadomość poczeka i wyśle się sama.`,
      brakSieci: 'Ten komputer nie ma teraz internetu. Wiadomość poczeka i wyśle się sama, gdy połączenie wróci.',
      laczyZlecenie: `Łączę z komputerem ${n}. Wyślę wiadomość, gdy tylko się połączę.`,
      pilot: {
        brakSieci: { krotko: 'Brak internetu', dlugo: 'Ten komputer nie ma internetu. Napisane wiadomości wyślę, gdy połączenie wróci.' },
        nieznany: { krotko: 'Nie odpowiada', dlugo: `Komputer ${n} jeszcze się nie odezwał. ${wlacz} Okno połączy się samo.` },
        laczy: { dlugo: `Łączę z komputerem ${n}.` },
        online: { krotko: 'Połączono', dlugo: `Kamil pracuje na komputerze ${n}. Ten komputer tylko go pokazuje.` },
        offline: { krotko: 'Nie odpowiada', dlugo: `Komputer ${n} jest wyłączony, uśpiony albo nie ma internetu. Włącz go albo obudź. Napisane wiadomości poczekają i wyślą się same.` },
        bezKonta: `Na komputerze ${n} nie ma zalogowanego konta AI. Połącz je ${tam}.`,
      },
      pytanie: {
        bezOdpowiedzi: `Komputer ${n} nie odpowiedział. Spróbuj jeszcze raz za chwilę.`,
        niedostepny: `Komputer ${n} jest teraz niedostępny. ${wlacz}`,
        lacze: `Łączę się z komputerem ${n}. Spróbuj jeszcze raz za chwilę.`,
        wstrzymany: `Dostęp tego komputera jest wstrzymany. Przywrócisz go na komputerze ${n} albo na innym zaufanym urządzeniu.`,
        brakInternetu: 'Ten komputer nie ma internetu.',
        staraAplikacja: `Zaktualizuj aplikację OpenKamil na komputerze ${n}, żeby zrobić to stąd.`,
        zaDuze: `To jest za duże, żeby wysłać stąd. ${zrob}`,
      },
      plik: {
        nieWyslany: (nazwa) => `Pliku ${nazwa} nie wysłałem: komputer ${n} jest teraz niedostępny.`,
        niePotwierdzony: (nazwa) => `Komputer ${n} nie potwierdził pliku ${nazwa}. Dołącz go jeszcze raz.`,
        wysylam: (nazwa, procent) => `Wysyłam ${nazwa} na komputer ${n}: ${procent}%`,
        naKomputerze: (rozmiar) => `${rozmiar}, na komputerze ${n}`,
        pobieram: (procent) => `Pobieram z komputera ${n}: ${procent}%`,
        naTelefonie: (rozmiar) => `${rozmiar}, pobrany`,
        otworz: 'Zapisz',
      },
    },
    aplikacja: {
      naTwoimKomputerze: `Na komputerze ${n}`,
      zalogujNaKomputerze: `Zaloguj się na komputerze ${n}`,
      dokonczNaKomputerze: `Dokończ to ${tam}.`,
      pracujeNaKomputerze: `Kamil pracuje na komputerze ${n}`,
      klopotKonta: { programWylaczony: (program) => `${program} jest wyłączony, a Kamil pracuje na jego modelu. Włącz go na komputerze ${n} albo wybierz inne konto.` },
      panel: { starszeNaKomputerze: `Starsze zlecenia zobaczysz ${tam}.` },
      pole: { zaDlugieStale: (ile) => `Stałe zadanie mieści ${ile} tysięcy znaków, a to jest dłuższe. Zapisz tekst jako plik na komputerze ${n} i napisz Kamilowi, gdzie jest.` },
    },
    panele: { tylkoWAplikacji: `Panele zobaczysz ${tam}.` },
    zaplanowane: { wAplikacjiOpisBezSlacka: `Wpis w zleceniach i powiadomienie na komputerze ${n}. Działa bez Slacka.`, wAplikacjiOpis: `Wpis w zleceniach i powiadomienie na komputerze ${n}.` },
    przypomnieniaZListy: { naKomputerze: `Osoby i ich zadania zobaczysz ${tam}.` },
    pytanieDoOsob: { naKomputerze: `Odpowiedzi zobaczysz ${tam}, albo w podsumowaniu od Kamila.` },
    wysylkaOPorze: { poraOpis: `Czas na komputerze ${n}.` },
    formularz: {
      haslo: { tylkoTam: `Trafi do Haseł Kamila na komputerze ${n} i działa tylko na tej stronie. Kamil go nie zobaczy.`, wAplikacji: `Hasło zapiszesz ${tam}. Tutaj go nie wpisuj.` },
      klucz: { wAplikacji: `Klucz wpiszesz ${tam}. Tutaj go nie wpisuj.` },
    },
    listy: { tylkoWAplikacji: `Listy zobaczysz ${tam}.`, naKomputerze: `Listy otworzysz ${tam}. Stąd możesz zapytać o nie Kamila, na przykład „Ile mamy otwartych reklamacji?”.` },
    projekty: { podpis: `Strona zrobiona przez Kamila. Działa na komputerze ${n}.`, naKomputerze: `Ta strona działa na komputerze ${n}. Otwórz tę rozmowę tam, żeby jej użyć.` },
    aplikacjePodlaczone: { kluczDokad: (host) => `Klucz jest jak hasło: zostaje zaszyfrowany na komputerze ${n} i trafia tylko do ${host}. Kamil go nie widzi.` },
    udostepnione: { tylkoWAplikacji: `Udostępnianie ustawisz ${tam}.` },
    oknaKamila: { hasla: { tylkoWAplikacji: `Hasła Kamila ustawisz ${tam}. Tam pracuje jego okno internetowe.`, szyfrPlik: `Szyfrowane kluczem w plikach aplikacji, tylko na komputerze ${n}.`, szyfrSystem: `Szyfrowane przez system, tylko na komputerze ${n}.` } },
    zgody: { tylkoWAplikacji: `Zgody Kamila zobaczysz ${tam}.`, swoboda: { zmianaNaKomputerze: `Zmienisz to ${tam}.` } },
    poczta: { tylkoWAplikacji: `Skrzynki podłączysz ${tam}.` },
    email: { tylkoWAplikacji: `E-mail jako drogę do Kamila ustawisz ${tam}.` },
    przejmij: { zdalnie: { tylkoTam: `Kamil pokazuje swoją przeglądarkę na komputerze ${n}. Otwórz tam aplikację OpenKamil i dokończ to w jej oknie.` } },
    pliki: { juzNieMa: (nazwa) => `Pliku ${nazwa} nie ma już na komputerze ${n}.` },
    konta: { lokalny: { wylaczony: `program jest wyłączony, włącz go na komputerze ${n}` } },
    ustawienia: {
      zespol: { wAplikacji: `Zespół zaprosisz ${tam}.` },
      automatyzacje: { gdzieKomputer: `Na komputerze ${n}, gdy jest włączony. Przegapione uruchomienie Kamil nadrobi po włączeniu.` },
      dane: { komputer: { nazwa: `Na komputerze ${n}`, opis: 'Bezpłatnie. Kamil pracuje, gdy tamten komputer jest włączony.' } },
    },
    komunikatory: { naKomputerze: (nazwa) => `${nazwa} połączysz ${tam}.`, naKomputerzeOpis: (nazwa, dopelniacz) => `Otwórz OpenKamil na komputerze ${n} i wybierz ${nazwa} w pasku z boku. Kamil pracuje na tamtym komputerze, więc tam dodasz go do ${dopelniacz}.` },
    wiedzaIDane: {
      tylkoWAplikacji: `Notatki, Notion, Confluence i bazy danych podłączysz ${tam}.`,
      obsidian: { naSerwerze: `Kamil na komputerze ${n} nie widzi folderu z notatkami na tym komputerze. Dołącz mu pliki notatek w rozmowie.` },
      bazy: { haslo: `Hasło zostaje na komputerze ${n}, zaszyfrowane.` },
    },
    wiedzaKamila: { pamiec: { tylkoWAplikacji: `Pamięć Kamila przejrzysz i poprawisz ${tam}.` }, md: { kopia: `Kopia na komputerze ${n}` }, firma: { tylkoWAplikacji: `Dane firmy i cennik ustawisz ${tam}.` } },
    umiejetnosci: { tylkoWAplikacji: `Umiejętności ustawisz ${tam}.` },
  };
};

/** Ogólne „nie stąd”, gdy tamten komputer odmówił sprawy, którą załatwia się tylko przy nim. */
export const zrobToTam = (n: string) => `Zrób to na komputerze ${n}, w aplikacji OpenKamil.`;
