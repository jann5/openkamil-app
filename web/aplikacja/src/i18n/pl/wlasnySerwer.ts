import { odmiana } from './odmiana.ts';

/** Okno „Własny serwer” (onboarding/WlasnySerwer.tsx) i „Ten Mac pracuje całą dobę” (app/CalaDoba.tsx). */
export const wlasnySerwer = {
  /** Krótkie nazwy wejść z innych ekranów. */
  wejscia: {
    nazwa: 'Własny serwer',
    link: 'Wolisz na własnym sprzęcie?',
    ustawienia: 'Linux, homelab albo drugi Mac',
    twojOpis: 'Polecenia do serwera',
    otworz: 'Otwórz',
    slowa: 'własny serwer homelab linux docker',
  },
  wspolne: {
    kopiuj: 'Kopiuj',
    skopiowano: 'Skopiowano',
    nieSkopiowano: 'Nie udało się skopiować. Zaznacz tekst i skopiuj go ręcznie.',
    platny: 'Wolisz, żebyśmy to my pilnowali serwera?',
    platnyLink: 'Zobacz nasz serwer',
    odpowiedzialnosc: 'Sprzęt i kopie zapasowe są po Twojej stronie.',
  },
  wybor: {
    tytul: 'Własny serwer',
    intro: 'Za darmo. Potrzebne własne konto AI.',
    nazwa: 'Na czym ma pracować Kamil?',
    linux: 'Linux albo homelab',
    linuxOpis: 'Mini PC, stary komputer albo wynajęta maszyna.',
    mac: 'Mac',
    macOpis: 'Mac, który zostaje włączony.',
  },
  linux: {
    /** Polecenie gotowe, czekamy na serwer. */
    czekam: {
      tytul: 'Wklej to polecenie na serwerze',
      intro: 'Otwórz na nim terminal, wklej i naciśnij Enter.',
      polecenie: 'Polecenie do wklejenia',
      kopiuj: 'Kopiuj polecenie',
      agent: 'Kopiuj dla agenta AI',
      wygasa: 'Działa raz. Wygasa za',
      nowe: 'Nowe polecenie',
      stan: 'Czekam, aż uruchomisz polecenie.',
      bezLacznosci: 'To okno nie ma teraz połączenia z openkamil.com. Próbuję dalej, polecenie pozostaje ważne.',
      coZrobi: {
        tytul: 'Co zrobi to polecenie',
        lista: [
          'Zainstaluje Dockera, jeśli go tam nie ma.',
          'Pobierze Kamila i sprawdzi, że plik jest od nas.',
          'Uruchomi go tak, żeby wstawał sam po restarcie serwera.',
          'Połączy go z tym oknem.',
        ],
        nie: 'Nie zmienia logowania, zapory ani innych programów na serwerze i nie otwiera go na internet.',
      },
      potrzeba: {
        tytul: 'Czego potrzebuje serwer',
        lista: ['Linux 64-bitowy z systemd, na przykład Ubuntu albo Debian', 'Co najmniej 2 GB pamięci', 'Połączenie z internetem', 'Konto z prawem do instalowania programów (sudo albo root)'],
      },
      nicSieNieDzieje: {
        tytul: 'Nic się nie dzieje?',
        lista: [
          'Zajrzyj do terminala. Polecenie może czekać na hasło do serwera.',
          'Jeśli terminal pisze o braku sudo, zaloguj się jako root i wklej polecenie jeszcze raz.',
          'Jeśli pisze o innym błędzie, popraw to, co podaje, i wklej to samo polecenie.',
          'Jeśli pisze, że kod już nie działa, weź nowe polecenie.',
        ],
      },
      docker: 'Wolisz Docker Compose?',
      dockerLink: 'Pokaż polecenia',
    },
    tworze: { tytul: 'Przygotowuję polecenie' },
    nieUtworzono: {
      tytul: 'Nie mogę teraz przygotować polecenia',
      siec: 'Nie ma połączenia z internetem. Sprawdź je i spróbuj jeszcze raz.',
      zaCzesto: (minuty: number): string => `Za dużo nowych poleceń naraz. Spróbuj znowu za ${minuty} ${odmiana(minuty, 'minutę', 'minuty', 'minut')}.`,
      inny: 'Nie udało się połączyć z openkamil.com. Spróbuj za chwilę.',
      inaczej: 'Możesz też wkleić na serwerze to polecenie. Postęp i link do Kamila pokaże wtedy sam terminal.',
    },
    /** Czas na uruchomienie minął, gdy okno spało: pytamy, czy ktoś zdążył. */
    sprawdzam: {
      tytul: 'Sprawdzam, co z instalacją',
      bezLacznosci: 'To okno nie ma teraz połączenia z openkamil.com. Próbuję dalej, a rozpoczęta instalacja trwa bez niego.',
    },
    wygaslo: {
      tytul: 'To polecenie wygasło',
      intro: 'Nikt go nie uruchomił na czas. Na serwerze nic się nie zmieniło.',
    },
    trwa: {
      tytul: 'Kamil instaluje się na Twoim serwerze',
      tytulUruchamia: 'Kamil się uruchamia',
      intro: 'Możesz zamknąć to okno, instalacja pójdzie dalej.',
      kroki: { sprawdzam: 'Sprawdzam serwer', docker: 'Przygotowuję Dockera', pobieram: 'Pobieram Kamila', wgrywam: 'Wgrywam Kamila', uruchamia: 'Uruchamiam i sprawdzam, czy odpowiada' },
      zrobione: 'zrobione',
      teraz: 'teraz',
      potem: 'jeszcze nie',
      otworz: 'Otwórz Kamila',
      cisza: (minuty: number): string => `Serwer nie odzywa się od ${minuty} ${odmiana(minuty, 'minuty', 'minut', 'minut')}. Zajrzyj do terminala, tam widać, na czym stanął.`,
      porzuc: 'Zacznij od nowa',
    },
    bezInternetu: 'To okno nie ma teraz połączenia. Instalacja na serwerze trwa dalej, a ja próbuję ponownie.',
    zgubiona: {
      tytul: 'Nie wiem, czy instalacja się skończyła',
      intro: 'Serwer długo się nie odzywał i to okno straciło z nim łączność. Sprawdź na serwerze, co z Kamilem.',
      status: 'Pokaże, czy Kamil działa',
      polacz: 'Jeśli działa, pokaże link i kod QR do otwarcia go',
    },
    polaczony: {
      tytul: 'Twój serwer działa',
      intro: (nazwa: string): string => (nazwa ? `Kamil pracuje na „${nazwa}”.` : ''),
      otworz: 'Otwórz Kamila',
      otworzWPrzegladarce: 'Link działa raz, przez 10 minut.',
      otwieram: 'Otwieram…',
      poCzasie: 'Link do otwarcia już wygasł. Wpisz na serwerze to polecenie, a dostaniesz nowy link i kod QR.',
      telefon: 'Kolejną przeglądarkę albo telefon połączysz na serwerze tym poleceniem:',
      nieOtwarto: 'Nie udało się połączyć tej przeglądarki. Weź nowy link poleceniem poniżej.',
      /** Okno otwarte dużo później: mówimy, co wiemy i z kiedy. */
      potem: {
        tytul: 'Twój własny serwer',
        intro: (nazwa: string, kiedy: string): string => `Kamil${nazwa ? ` na „${nazwa}”` : ''} połączył się z tym oknem ${kiedy}. Jak ma się teraz, sprawdzisz na serwerze.`,
      },
    },
    zamiana: {
      tytul: 'Ta przeglądarka jest już połączona z innym Kamilem',
      intro: 'Jeśli otworzysz tu nowy serwer, tamten Kamil dalej będzie działał, ale ta przeglądarka przestanie się z nim łączyć.',
      zostaw: 'Zostaw, jak jest',
      przelacz: 'Przełącz na nowy serwer',
    },
    blad: {
      tytul: 'Instalacja się zatrzymała',
      dalej: 'To polecenie już nie zadziała. Gdy poprawisz to na serwerze, weź nowe. Dane na serwerze są nietknięte.',
      /** Co się stało i co zrobić dalej. */
      powody: {
        zly_system: { co: 'Ten system jest za stary albo to nie jest Linux z systemd.', zrob: 'Użyj nowszego Linuksa, na przykład Ubuntu 22.04 lub Debiana 12. Na Macu wystarczy zwykła aplikacja OpenKamil.' },
        zla_architektura: { co: 'Kamil nie działa na tym procesorze.', zrob: 'Potrzebny jest komputer 64-bitowy: zwykły PC (x86_64) albo ARM (arm64), na przykład Raspberry Pi 4 lub 5 z systemem 64-bitowym.' },
        brak_programu: { co: 'Na serwerze brakuje programu, którego potrzebuje instalator.', zrob: 'Terminal pisze, którego. Doinstaluj go i weź nowe polecenie.' },
        brak_dockera: { co: 'Nie udało się zainstalować Dockera.', zrob: 'Zainstaluj go samodzielnie według instrukcji na docs.docker.com i weź nowe polecenie.' },
        docker_nie_dziala: { co: 'Docker nie odpowiada albo jest za stary.', zrob: 'Uruchom go ponownie poleceniem sudo systemctl restart docker albo zaktualizuj. Restart zatrzyma na chwilę inne programy w Dockerze.' },
        brak_miejsca: { co: 'Na serwerze jest za mało miejsca na dysku.', zrob: 'Terminal pisze, ile brakuje. Zwolnij miejsce i weź nowe polecenie.' },
        malo_pamieci: { co: 'Serwer ma za mało pamięci.', zrob: 'Kamil potrzebuje co najmniej 2 GB pamięci RAM.' },
        brak_sieci: { co: 'Serwer nie może pobrać Kamila.', zrob: 'Sprawdź, czy serwer ma internet i czy zapora przepuszcza openkamil.com.' },
        zly_podpis: { co: 'Pobrany plik nie miał naszego podpisu, więc go nie zainstalowałem.', zrob: 'Spróbuj jeszcze raz nowym poleceniem. Jeśli to się powtórzy, napisz do nas.' },
        zajete: { co: 'Na serwerze jest już coś o nazwie „openkamil”.', zrob: 'Terminal pisze, co to jest. Zmień temu nazwę albo to usuń, jeśli jest niepotrzebne.' },
        brak_klucza: { co: 'Są tu dane Kamila, ale brakuje klucza, który je otwiera.', zrob: 'Przywróć klucz z kopii zapasowej. Danych nie ruszyłem.' },
        nie_wstal: { co: 'Kamil się zainstalował, ale się nie uruchomił.', zrob: 'Zobacz powód na serwerze poleceniem sudo openkamil logi. Jeśli to była aktualizacja, wróciła poprzednia wersja.' },
        bez_polaczenia: { co: 'Kamil działa na serwerze, ale nie może połączyć się z openkamil.com.', zrob: 'Sprawdź, czy zapora przepuszcza ruch wychodzący na port 443. Potem wpisz na serwerze sudo openkamil polacz.' },
        przerwano: { co: 'Instalacja została przerwana na serwerze.', zrob: 'Weź nowe polecenie i uruchom je jeszcze raz. To, co już się pobrało, zostaje.' },
        inny: { co: 'Coś poszło nie tak na serwerze.', zrob: 'Terminal pokazuje szczegóły. Spróbuj jeszcze raz nowym poleceniem.' },
      },
    },
    /** Tekst do wklejenia agentowi AI z dostępem do serwera. */
    dlaAgenta: (polecenie: string): string =>
      [
        'Postaw OpenKamil (asystenta AI) na moim serwerze z Linuksem.',
        '',
        '1. Uruchom to polecenie na serwerze docelowym, a nie na moim komputerze:',
        '',
        polecenie,
        '',
        '2. W poleceniu jest jednorazowy kod, ważny 15 minut. Nie zapisuj go w plikach ani notatkach i nie wysyłaj nikomu.',
        '3. Skrypt poprosi o sudo, zainstaluje Dockera, jeśli go nie ma, a potem uruchomi Kamila. Nie zmienia SSH, zapory ani innych kontenerów. Ty też ich nie zmieniaj.',
        '4. Polecenie zakończone kodem 0 oznacza, że się udało. Przy błędzie przeczytaj, co pisze skrypt, i powiedz mi, co trzeba zrobić. Nie usuwaj niczego z serwera bez mojej zgody.',
        '5. Na koniec napisz mi, że mogę wrócić do okna OpenKamil. Tam otworzę Kamila.',
      ].join('\n'),
  },
  /** Polecenia na serwerze. Angielskie nazwy (connect, status, update, backup) zna to samo narzędzie. */
  naSerwerze: { polacz: 'sudo openkamil polacz', status: 'sudo openkamil status', aktualizuj: 'sudo openkamil aktualizuj', kopia: 'sudo openkamil kopia' },
  docker: {
    tytul: 'Własny serwer w Docker Compose',
    intro: 'Potrzebny jest Docker z Compose 2.20 lub nowszym.',
    ubuntu: 'Na Ubuntu 24.04 i nowszym wybierz jedno polecenie. Bez niego Ubuntu nie pozwoli Kamilowi uruchamiać programów.',
    start: 'Pobierz pliki i uruchom Kamila',
    polacz: 'Gdy wstanie, połącz przeglądarkę albo telefon',
    polaczOpis: 'Terminal pokaże link i kod QR. Otwórz link albo zeskanuj kod telefonem.',
    wroc: 'Wolę jedno polecenie',
  },
  mac: {
    tytul: 'Mac jako serwer',
    intro: 'Wystarczy aplikacja OpenKamil na Macu, który zostaje włączony.',
    kroki: {
      zainstaluj: { co: 'Zainstaluj OpenKamil na tamtym Macu', opis: 'Podłącz w nim swoje konto AI.' },
      wlacz: { co: 'Włącz „Ten Mac pracuje całą dobę”', opis: 'W aplikacji na tamtym Macu: Ustawienia, Dane i prywatność.' },
      wlaczTu: 'To ten Mac ma zostać włączony. Niech pracuje całą dobę.',
      polacz: { co: 'Połącz telefon albo przeglądarkę', opis: 'W aplikacji na tamtym Macu wybierz „Połącz telefon”. Zeskanuj kod albo skopiuj link i otwórz go w przeglądarce na innym komputerze.' },
    },
    pobierz: 'Pobierz na Maca',
    pamietaj: 'Czego aplikacja nie zrobi za Ciebie',
    granice: ['Po zaniku prądu Mac musi się sam włączyć, a ktoś musi się na nim zalogować.', 'MacBook z zamkniętą klapą i tak zaśnie. Zostaw go otwartego i podłączonego do prądu.'],
  },
  /** Ta przeglądarka jest już połączona z własnym serwerem. */
  moj: {
    tytul: 'Twój własny serwer',
    intro: 'Te polecenia wpisujesz w terminalu na serwerze.',
    docker: 'Kamil stoi w Docker Compose? Telefon albo przeglądarkę połączysz w jego folderze poleceniem:',
    polecenia: {
      status: 'Sprawdź, czy wszystko działa',
      polacz: 'Połącz kolejny telefon albo przeglądarkę',
      aktualizuj: 'Zaktualizuj Kamila',
      kopia: 'Zrób kopię zapasową',
    },
    kopie: 'Kopię trzymaj też poza tym serwerem. Gdy padnie dysk, nie odzyskamy Twoich danych.',
    wroc: 'Wróć do Kamila',
    kolejny: 'Postaw kolejny serwer',
  },
  /** Ta przeglądarka straciła połączenie z własnym serwerem. */
  odlaczone: {
    tytul: 'Ta przeglądarka nie jest już połączona z Twoim serwerem',
    opis: 'Kamil i jego dane zostają na serwerze. Wpisz na nim to polecenie i otwórz link albo zeskanuj kod.',
  },
  /** Długo nie ma odpowiedzi, gdy łączymy konto AI na własnym serwerze. */
  nieOdpowiada: { opis: 'Twój serwer nie odpowiada. Sprawdź, czy jest włączony i ma internet, a potem wpisz na nim:', wiecej: 'Pomoc do własnego serwera' },

  calaDoba: {
    tytul: 'Ten Mac pracuje całą dobę',
    opis: 'Dla Maca, który zostaje włączony. Kamil jest wtedy gotowy także nocą, a Ty łączysz się z nim z telefonu.',
    przelacznik: 'Pracuj całą dobę',
    przelacznikOpis: 'Kamil uruchamia się po zalogowaniu i nie pozwala Macowi zasnąć. Ekran nadal może zgasnąć.',
    nieZapisano: 'Nie udało się tego zmienić. Spróbuj jeszcze raz.',
    sprawdzam: 'Sprawdzam…',
    nieWiem: 'Nie da się sprawdzić',
    otworzUstawienia: 'Otwórz ustawienia Maca',
    sen: { nazwa: 'Usypianie', nieSpi: 'Mac nie zaśnie, dopóki Kamil jest otwarty', spi: 'Kamil nie zdołał zatrzymać usypiania. Wyłącz to i włącz jeszcze raz' },
    start: { nazwa: 'Start po zalogowaniu', tak: 'Kamil uruchomi się sam', nie: 'Kamil nie uruchomi się sam. Dodaj go w Ustawieniach systemowych: Ogólne, Rzeczy otwierane podczas logowania.', zgoda: 'macOS czeka na Twoją zgodę. Włącz OpenKamil w Rzeczach otwieranych podczas logowania.' },
    prad: {
      nazwa: 'Po zaniku prądu',
      tak: 'Mac włączy się sam',
      nie: 'Mac zostanie wyłączony. W Ustawieniach systemowych, w części Energia, włącz „Uruchamiaj automatycznie po awarii zasilania”.',
      nieWiem: 'Sprawdź w Ustawieniach systemowych, w części Energia, czy Mac ma się włączać po awarii zasilania.',
      laptop: 'MacBook przejdzie na baterię. Gdy ją rozładuje, trzeba go włączyć ręcznie.',
    },
    logowanie: {
      nazwa: 'Po ponownym uruchomieniu',
      sam: 'Mac zaloguje się sam',
      filevault: 'Ktoś musi wpisać hasło na tym Macu. Tego wymaga szyfrowanie dysku (FileVault) i lepiej go nie wyłączać.',
      recznie: 'Ktoś musi się zalogować na tym Macu. Automatyczne logowanie włączysz w Użytkownikach i grupach, ale wtedy każdy, kto włączy Maca, wejdzie na Twoje konto.',
    },
    klapa: { nazwa: 'Klapa i zasilanie', prad: 'Zostaw klapę otwartą. Po zamknięciu Mac zaśnie, a Kamil razem z nim.', bateria: 'Teraz działa na baterii. Podłącz zasilacz i zostaw klapę otwartą, bo po zamknięciu Mac zaśnie.' },
    dobrze: 'Gotowe',
    uwaga: 'Do sprawdzenia',
  },
};
