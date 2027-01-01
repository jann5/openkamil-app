'use strict';
// Napisy aplikacji na Macu (menu, menu ikony, okienka systemowe) po polsku i po angielsku. Język wybiera okno
// aplikacji (Ustawienia → Ogólne, web/aplikacja/src/i18n) i przekazuje go tu przez preload; do tego czasu język systemu.
// Wybór zostaje w pliku jezyk.json w danych aplikacji, więc menu od startu mówi tym samym językiem co okno.

const fs = require('node:fs');
const path = require('node:path');
const przegladarka = require('./teksty-przegladarki').SLOWNIKI;

const pl = {
  menu: {
    oAplikacji: 'O aplikacji OpenKamil',
    sprawdzAktualizacje: 'Sprawdź aktualizacje…',
    coNowego: 'Co nowego…',
    uslugi: 'Usługi',
    ukryj: 'Ukryj OpenKamil',
    ukryjPozostale: 'Ukryj pozostałe',
    pokazWszystkie: 'Pokaż wszystkie',
    zakoncz: 'Zakończ OpenKamil',
    plik: 'Plik',
    zamknijOkno: 'Zamknij okno',
    edycja: 'Edycja',
    cofnij: 'Cofnij',
    powtorz: 'Powtórz',
    wytnij: 'Wytnij',
    kopiuj: 'Kopiuj',
    kopiujOdnosnik: 'Kopiuj adres odnośnika',
    wklej: 'Wklej',
    wklejBezFormatu: 'Wklej bez formatowania',
    usun: 'Usuń',
    zaznaczWszystko: 'Zaznacz wszystko',
    znajdz: 'Znajdź…',
    widok: 'Widok',
    wczytajPonownie: 'Wczytaj ponownie',
    narzedziaDeweloperskie: 'Narzędzia deweloperskie',
    rzeczywistyRozmiar: 'Rzeczywisty rozmiar',
    powieksz: 'Powiększ',
    pomniejsz: 'Pomniejsz',
    pelnyEkran: 'Pełny ekran',
    okno: 'Okno',
    oknoInternetowe: 'Okno internetowe Kamila',
    hasla: 'Hasła Kamila',
    openkamil: 'OpenKamil',
    minimalizuj: 'Minimalizuj',
    powiekszOkno: 'Powiększ okno',
    wszystkoNaWierzch: 'Wszystko na wierzch',
    pomoc: 'Pomoc',
    zapiszRaport: 'Zapisz raport o problemie…',
    pokazDziennik: 'Pokaż plik z dziennikiem',
  },
  ikona: {
    otworz: 'Otwórz OpenKamil',
    czeka: (ile) => `Czeka na Ciebie: ${ile}`,
    kawalekEkranu: 'Zaznacz coś na ekranie dla Kamila…',
    oknoInternetowe: 'Okno internetowe Kamila',
    hasla: 'Hasła Kamila…',
    autostart: 'Uruchamiaj razem z komputerem',
    zapiszRaport: 'Zapisz raport o problemie…',
    zakoncz: 'Zakończ OpenKamil (Kamil przestanie pracować)',
    aktualizuj: 'Aktualizuj OpenKamil (jest nowa wersja)',
    pobieram: (postep) => `Pobieram nową wersję… ${postep}%`,
    instaluje: 'Instaluję nową wersję…',
    sprawdzAktualizacje: 'Sprawdź aktualizacje',
    coNowego: 'Co nowego…',
  },
  stan: {
    startuje: 'Uruchamiam Kamila…',
    zatrzymal: 'Kamil się zatrzymał, uruchamiam ponownie…',
    stoi: 'Kamil nie wystartował. Otwórz OpenKamil',
    dziala: 'Kamil działa',
  },
  ekran: {
    nazwaPliku: 'Kawałek ekranu',
    zgoda: 'Pozwól OpenKamil zobaczyć ekran',
    zgodaOpis:
      'macOS wymaga na to Twojej zgody. W Ustawieniach systemowych, na liście „Nagrywanie ekranu”, włącz OpenKamil i pozwól ' +
      'otworzyć aplikację ponownie. Jeśli jest już włączony, wystarczy zamknąć OpenKamil i otworzyć go jeszcze raz.\n\n' +
      'Do wiadomości trafi tylko kawałek, który zaznaczysz, a wyślesz ją dopiero Ty.',
    ustawienia: 'Otwórz ustawienia',
    nieTeraz: 'Nie teraz',
    blad: 'Nie udało się zapisać kawałka ekranu',
    bladOpis: 'Spróbuj jeszcze raz. Możesz też nacisnąć ⌃⇧⌘4, zaznaczyć fragment i wkleić go w wiadomość (⌘V).',
  },
  pliki: {
    zapiszOdKamila: 'Zapisz plik od Kamila',
    tytul: 'Pliki na Macu',
    bladZapisu: 'Nie udało się zapisać ustawień folderów.',
    anuluj: 'Anuluj',
    udostepnij: 'Udostępnij',
    pytanieDom: 'Udostępnić Kamilowi pliki w folderze domowym?',
    opisDom:
      'Obejmuje również nowe podfoldery. Kamil może czytać dokumenty w Twoich zleceniach, a ich treść może trafić do modelu AI. ' +
      'Zmiany wymagają zatwierdzenia. Nadal obowiązują uprawnienia macOS i wykluczenia m.in. dla Library oraz plików ukrytych. ' +
      'Wyłączenie pozostawi osobno wskazane foldery.',
    wyborTytul: 'Foldery dla Kamila',
    wyborPrzycisk: 'Udostępnij Kamilowi',
    wyborOpis:
      'Kamil będzie mógł wyszukiwać i czytać pliki w wybranych folderach oraz podfolderach. Treść może trafić do Twojego modelu AI. ' +
      'Zmiany wymagają zatwierdzenia.',
    zlyFolder: 'Wybierz folder użytkownika lub konkretny dysk zewnętrzny.',
    widziDom: 'Kamil widzi: folder domowy',
    widzi: (n) => {
      const j = n % 10;
      const d = n % 100;
      return `Kamil widzi: ${n} ${n === 1 ? 'folder' : j >= 2 && j <= 4 && (d < 12 || d > 14) ? 'foldery' : 'folderów'}`;
    },
    nieWidzi: 'Kamil nie widzi teraz plików na Macu',
    domIPodfoldery: 'Folder domowy i podfoldery',
    dodaj: 'Dodaj foldery…',
    usunOsobna: 'Usuń osobną zgodę (nadal w folderze domowym)',
    cofnijFolder: 'Cofnij dostęp do tego folderu',
    cofnijWszystko: 'Cofnij cały dostęp',
    brak: 'Brak udostępnionych folderów',
  },
  aktualizacje: {
    przejscie: 'Dostępna jest nowsza wersja publiczna. Po zmianie będziesz otrzymywać aktualizacje publiczne.',
    przejdz: 'Przejdź na publiczną',
    pozniej: 'Później',
    nowa: 'Jest nowa wersja OpenKamil.',
    aktualizuj: 'Aktualizuj',
    bezPodpisu:
      'Na stronie jest nowsza wersja OpenKamil, ale bez poprawnego podpisu, więc jej nie instaluję. Zostaje obecna wersja. ' +
      'Spróbuj jeszcze raz później.',
    najnowsza: (testowy, wydanie) => `Masz najnowszą wersję OpenKamil.\nKanał ${testowy ? 'testowy' : 'publiczny'} · ${wydanie}`,
    bladSprawdzania: 'Nie udało się sprawdzić aktualizacji. Sprawdź internet i spróbuj jeszcze raz.',
    pytanieTestowa: 'Przejść z wersji testowej na publiczną?',
    opisTestowa: 'Po aktualizacji będziesz otrzymywać wydania publiczne.',
    anuluj: 'Anuluj',
    bladPobrania: 'Nie udało się pobrać nowej wersji. Sprawdź internet i spróbuj jeszcze raz.',
    brakMiejsca: 'Na dysku brakuje miejsca na nową wersję. Zwolnij około 1 GB i kliknij „Aktualizuj” jeszcze raz.',
    uszkodzony: 'Pobrany plik jest uszkodzony. Spróbuj jeszcze raz.',
    przenies: 'Przeciągnij OpenKamil do folderu Aplikacje, zakończ go (⌘Q), otwórz stamtąd i kliknij „Aktualizuj” jeszcze raz.',
    brakAplikacji: 'W pobranym pliku nie ma aplikacji OpenKamil. Spróbuj jeszcze raz za chwilę.',
    czeka: 'Nowa wersja jest pobrana. Zainstaluję ją, gdy Kamil skończy pracę. Instalacja teraz przerwie to, co robi.',
    zainstalujTeraz: 'Zainstaluj teraz',
    poczekaj: 'Poczekaj',
    nieUdalo: 'Aktualizacja nie powiodła się. Zostaje obecna wersja. Spróbuj jeszcze raz.',
    cofnietaTytul: 'Wróciła poprzednia wersja OpenKamil',
    cofnieta: 'Nowa wersja nie uruchomiła się na tym komputerze, więc wróciła poprzednia. Twoje dane są na miejscu.',
  },
  raport: {
    tytul: 'Raport o problemie z OpenKamil',
    wstep:
      'Ten plik jest tylko na Twoim komputerze. Przejrzyj go i wyślij osobie, która Ci pomaga. ' +
      'Usunąłem z niego adresy, nazwy plików, teksty w cudzysłowach, długie numery i klucze.',
    pola: {
      czas: 'Zapisano',
      wersja: 'Wersja',
      system: 'System',
      pamiec: 'Pamięć',
      dysk: 'Wolne na dysku',
      stan: 'Stan',
      przyczyna: 'Przyczyna',
      bladAktualizacji: 'Aktualizacja',
    },
    dziennik: 'Ostatnie wpisy z dziennika:',
    pusty: '(dziennik jest pusty)',
    pominiete: (n) => `Pominięte linie, bo mogły zawierać treść Twoich spraw: ${n}.`,
    blad: 'Nie udało się zapisać raportu. Wybierz inny folder.',
  },
  start: {
    nieWstal: 'Kamil nie wystartował',
    nieWstalOpis:
      'Zwykle wystarczy spróbować jeszcze raz. Jeśli to się powtarza, uruchom ponownie komputer. ' +
      'Gdy dalej nie działa, kliknij „Zapisz raport” i wyślij nam ten plik.',
    przyczyny: {
      nowsze_dane: [
        'Ta wersja OpenKamil jest za stara',
        'Twoje dane zapisała nowsza wersja, a ta nie umie ich otworzyć. Zaktualizuj OpenKamil. Dane są na miejscu, nic w nich nie zmieniłem.',
      ],
      brak_miejsca: ['Na dysku brakuje miejsca', 'Kamil nie ma gdzie zapisywać pracy. Zwolnij około 1 GB i kliknij „Spróbuj ponownie”.'],
      brak_zapisu: [
        'Kamil nie może zapisywać w swoim folderze',
        'Kliknij ten folder prawym przyciskiem, otwórz informacje o nim i sprawdź, czy Twoje konto może w nim zapisywać. Potem kliknij „Spróbuj ponownie”. Nic w danych nie zmieniłem. Folder:',
      ],
      uszkodzone_dane: [
        'Kamil nie może otworzyć swoich danych',
        'Plik z danymi jest uszkodzony. Nie usuwaj aplikacji ani jej plików. Kliknij „Zapisz raport” i wyślij nam ten plik, a spróbujemy odzyskać dane.',
      ],
      zajety_port: [
        'OpenKamil działa już gdzie indziej na tym komputerze',
        'Najczęściej jest otwarty na innym koncie użytkownika. Zamknij go tam i kliknij „Spróbuj ponownie”. Gdy to nie pomoże, uruchom ponownie komputer.',
      ],
      brak_kopii: [
        'Aktualizacja czeka: nie udało się zapisać kopii danych',
        'Bez kopii nic nie zmieniam, więc Twoje dane są takie jak przed aktualizacją. Uruchom ponownie komputer i otwórz OpenKamil. Gdy to nie pomoże, kliknij „Zapisz raport” i wyślij nam ten plik.',
      ],
      migracja: [
        'Ta wersja nie otworzyła Twoich danych',
        'Próbowałem kilka razy i przestałem. Dane są na miejscu, takie jak przed zmianą wersji, a Kamil na razie nie pracuje. ' +
          'Zainstaluj wersję, której używałeś wcześniej, a otworzy je jak dotąd. Możesz też poszukać nowszej wersji przyciskiem „Zaktualizuj”. ' +
          'Kliknij „Zapisz raport” i wyślij nam ten plik, żebyśmy to naprawili.',
      ],
      migracja_wroc: [
        'Ta wersja nie otworzyła Twoich danych',
        'Próbowałem kilka razy i przestałem. Dane są na miejscu, takie jak przed aktualizacją, a Kamil na razie nie pracuje. ' +
          'Kliknij „Wróć do poprzedniej wersji”, a otworzy je jak dotąd. ' +
          'Wcześniej możesz kliknąć „Zapisz raport” i wysłać nam ten plik, żebyśmy to naprawili.',
      ],
    },
    bladZapisu: {
      EACCES: 'Twoje konto nie ma prawa zapisu w tym folderze.',
      EPERM: 'System nie pozwala zapisywać w tym folderze.',
      EROFS: 'Dysk z tym folderem jest tylko do odczytu.',
      inny: (kod) => `System odmówił zapisu (${kod}).`,
    },
    wroc: 'Wróć do poprzedniej wersji',
    zaktualizuj: 'Zaktualizuj',
    brakNowszej: 'Nie ma jeszcze nowszej wersji do pobrania. Zainstaluj tę, której używałeś ostatnio, albo spróbuj później.',
    sprobuj: 'Spróbuj ponownie',
    raport: 'Zapisz raport',
    zamknij: 'Zamknij okno',
    autostart: 'Uruchamiać Kamila razem z komputerem?',
    autostartOpis:
      'Kamil będzie pracował w tle od włączenia komputera: odpisze w Slacku i zrobi stałe zadania, nawet gdy nie otworzysz aplikacji. ' +
      'Zmienisz to w każdej chwili w menu ikony OpenKamil na pasku menu.',
    tak: 'Tak, uruchamiaj',
    nieTeraz: 'Nie teraz',
  },
  przekaznik: {
    polacz: 'Połącz',
    anuluj: 'Anuluj',
    pytanie: (host) => `Połączyć konto AI z Kamilem na serwerze ${host}?`,
    opis:
      'Kamil na tym serwerze będzie pracował na Twoim koncie AI. Kliknij „Połącz” tylko wtedy, gdy to serwer Twojego ' +
      'zespołu, a logowanie zaczęło się przed chwilą na jego stronie.',
    zapamietaj: 'Zapamiętaj ten serwer',
  },
  drugiKomputer: {
    jezyk: 'pl',
    robi: (laptop) => `Kamil robi zadanie z: ${laptop}`,
    pyta: (laptop) => `Prośba z: ${laptop}`,
    zacznij: 'Zacznij',
    zatrzymaj: 'Zatrzymaj',
    odrzuc: 'Odrzuć',
    pokaz: 'Pokaż prośbę',
    ukryj: 'Ukryj',
    zatrzymuje: 'Zatrzymuję, Kamil kończy bieżący krok.',
    nieUdaloSie: 'Nie udało się. Spróbuj jeszcze raz.',
    twojeSlowa: 'Twoje słowa',
    opisKamila: 'Opis od Kamila',
  },
  zgodyMaca: {
    jezyk: 'pl',
    nazwy: {
      sterowanie: 'Sterowanie Makiem',
      ekran: 'Widok ekranu',
      dysk: 'Wszystkie pliki',
      zaproszenia: 'Zaproszenia w Kalendarzu',
      pliki: 'Pliki i foldery',
      kalendarz: 'Kalendarz',
      kontakty: 'Kontakty',
      mikrofon: 'Mikrofon',
    },
    licznik: '{nr} z {ile}',
    przeciagnijGora: 'Przeciągnij tę ikonę na górną listę',
    przeciagnijBok: 'Przeciągnij tę ikonę obok, na górną listę',
    sprawdzPrzelacznik: 'Jest już na liście? Włącz przełącznik przy OpenKamil.',
    wlacz: 'Włącz przełącznik przy OpenKamil',
    wlaczOpis: 'Znajdziesz go na liście w Ustawieniach.',
    nieMaNaLiscie: 'Mac może poprosić o hasło. Nie ma OpenKamil na liście? Przeciągnij tam to okienko.',
    gotowe: 'Gotowe',
    odNowa: 'Gdy Mac zechce otworzyć OpenKamil od nowa, zgódź się. Dokończymy sami.',
    nieMaNaLiscieDysku: 'Nie ma go na liście? Przeciągnij tam to okienko. Zgódź się na otwarcie OpenKamil od nowa.',
    gdzie: 'Prywatność i ochrona › {miejsce}',
    miejsca: {
      sterowanie: 'Dostępność',
      dysk: 'Pełny dostęp do dysku',
      ekran: 'Nagrywanie ekranu',
      kalendarz: 'Kalendarze',
      kontakty: 'Kontakty',
      mikrofon: 'Mikrofon',
      zaproszenia: 'Automatyzacja',
      pliki: 'Pliki i foldery',
    },
    zamkniete: 'Ustawienia są zamknięte',
    otworzUstawienia: 'Otwórz Ustawienia',
    zamknij: 'Zamknij',
    zgubione: 'Po aktualizacji Mac wyłączył Kamilowi dostęp',
    zgubioneOpis: 'Kamil stracił: {lista}.',
    nowyPodpis: 'Po tej aktualizacji Mac potrzebuje Twojej zgody jeszcze raz',
    nowyPodpisOpis: 'Dotyczy: {lista}. Mac traktuje tę wersję OpenKamil jak nowy program i nie uznaje zgody danej poprzedniej. Przełącznik w Ustawieniach może nadal wyglądać na włączony.',
    krokUstawienia: 'Kliknij „Napraw teraz”: usuniemy stary wpis, otworzymy Ustawienia we właściwym miejscu, a okienko obok pokaże, co włączyć. Mac może poprosić o hasło.',
    krokOkienko: 'O kalendarz, kontakty i mikrofon Mac zapyta w swoim okienku. Wybierz tam zgodę.',
    naStale: 'Przy następnych aktualizacjach zgoda już zostanie.',
    napraw: 'Napraw teraz',
    pozniej: 'Później',
    przeniesTytul: 'Najpierw folder Aplikacje',
    przenies: 'Przeciągnij OpenKamil do folderu Aplikacje, zakończ go (⌘Q) i otwórz stamtąd. Inaczej Mac zapomni o zgodach.',
    nieDziala: 'Kamil nie może użyć zgody „{co}”?',
    nieDzialaOpis: 'Usuniemy stary wpis OpenKamil z listy w Ustawieniach i pokażemy, jak dodać nowy. Do tego czasu Kamil nie będzie miał tej zgody.',
  },
  doProgramow: {
    pytanie: 'Przenieść OpenKamila do Aplikacji?',
    opis: 'Stamtąd działają zgody i aktualizacje.',
    przenies: 'Przenieś',
    nieTeraz: 'Nie teraz',
    nieUdalo: 'Nie udało się przenieść OpenKamila',
    recznie: 'Możesz pracować dalej. Później zakończ go (⌘Q) i przeciągnij w Finderze do folderu Aplikacje.',
  },
  wybor: {
    folderZespolu: 'Folder udostępniony zespołowi',
    udostepnijFolder: 'Udostępnij ten folder',
    plikBazy: 'Plik bazy SQLite',
    wybierzBaze: 'Wybierz bazę',
    bazaSqlite: 'Baza SQLite',
    wszystkiePliki: 'Wszystkie pliki',
    folderObsidian: 'Folder sejfu Obsidian',
    wybierzSejf: 'Wybierz sejf',
    obserwowany: 'Plik albo folder do obserwowania',
    obserwuj: 'Obserwuj',
  },
};

const en = {
  menu: {
    oAplikacji: 'About OpenKamil',
    sprawdzAktualizacje: 'Check for Updates…',
    coNowego: 'What’s New…',
    uslugi: 'Services',
    ukryj: 'Hide OpenKamil',
    ukryjPozostale: 'Hide Others',
    pokazWszystkie: 'Show All',
    zakoncz: 'Quit OpenKamil',
    plik: 'File',
    zamknijOkno: 'Close Window',
    edycja: 'Edit',
    cofnij: 'Undo',
    powtorz: 'Redo',
    wytnij: 'Cut',
    kopiuj: 'Copy',
    wklej: 'Paste',
    wklejBezFormatu: 'Paste and Match Style',
    usun: 'Delete',
    zaznaczWszystko: 'Select All',
    kopiujOdnosnik: 'Copy Link',
    znajdz: 'Find…',
    widok: 'View',
    wczytajPonownie: 'Reload',
    narzedziaDeweloperskie: 'Developer Tools',
    rzeczywistyRozmiar: 'Actual Size',
    powieksz: 'Zoom In',
    pomniejsz: 'Zoom Out',
    pelnyEkran: 'Full Screen',
    okno: 'Window',
    oknoInternetowe: 'Kamil’s Browser Window',
    hasla: 'Kamil’s Passwords',
    openkamil: 'OpenKamil',
    minimalizuj: 'Minimize',
    powiekszOkno: 'Zoom',
    wszystkoNaWierzch: 'Bring All to Front',
    pomoc: 'Help',
    zapiszRaport: 'Save Problem Report…',
    pokazDziennik: 'Show Log File',
  },
  ikona: {
    otworz: 'Open OpenKamil',
    czeka: (ile) => `Waiting for you: ${ile}`,
    kawalekEkranu: 'Select Something on Screen for Kamil…',
    oknoInternetowe: 'Kamil’s Browser Window',
    hasla: 'Kamil’s Passwords…',
    autostart: 'Open at Login',
    zapiszRaport: 'Save Problem Report…',
    zakoncz: 'Quit OpenKamil (Kamil stops working)',
    aktualizuj: 'Update OpenKamil (new version)',
    pobieram: (postep) => `Downloading the new version… ${postep}%`,
    instaluje: 'Installing the new version…',
    sprawdzAktualizacje: 'Check for Updates',
    coNowego: 'What’s New…',
  },
  stan: {
    startuje: 'Starting Kamil…',
    zatrzymal: 'Kamil stopped, restarting…',
    stoi: 'Kamil didn’t start. Open OpenKamil',
    dziala: 'Kamil is running',
  },
  ekran: {
    nazwaPliku: 'Part of the screen',
    zgoda: 'Let OpenKamil see the screen',
    zgodaOpis:
      'macOS needs your permission for this. In System Settings, in the “Screen & System Audio Recording” list, turn on OpenKamil ' +
      'and let it reopen the app. If it is already on, quit OpenKamil and open it again.\n\n' +
      'Only the part you select goes into the message, and only you can send it.',
    ustawienia: 'Open Settings',
    nieTeraz: 'Not Now',
    blad: 'Couldn’t save that part of the screen',
    bladOpis: 'Try again. You can also press ⌃⇧⌘4, select an area and paste it into the message (⌘V).',
  },
  pliki: {
    zapiszOdKamila: 'Save File from Kamil',
    tytul: 'Files on This Mac',
    bladZapisu: 'Couldn’t save the folder settings.',
    anuluj: 'Cancel',
    udostepnij: 'Share',
    pytanieDom: 'Share the files in your home folder with Kamil?',
    opisDom:
      'This includes new subfolders. Kamil can read documents in your tasks, and their content may go to your AI model. ' +
      'Changes need your approval. macOS permissions still apply, and Library and hidden files stay excluded. ' +
      'Turning this off keeps the folders you added separately.',
    wyborTytul: 'Folders for Kamil',
    wyborPrzycisk: 'Share with Kamil',
    wyborOpis:
      'Kamil can search and read files in the folders you choose and their subfolders. Their content may go to your AI model. ' +
      'Changes need your approval.',
    zlyFolder: 'Choose a user folder or a specific external drive.',
    widziDom: 'Kamil sees: home folder',
    widzi: (n) => `Kamil sees: ${n} ${n === 1 ? 'folder' : 'folders'}`,
    nieWidzi: 'Kamil can’t see any files on this Mac',
    domIPodfoldery: 'Home Folder and Subfolders',
    dodaj: 'Add Folders…',
    usunOsobna: 'Remove Separate Access (still in home folder)',
    cofnijFolder: 'Remove Access to This Folder',
    cofnijWszystko: 'Remove All Access',
    brak: 'No shared folders',
  },
  aktualizacje: {
    przejscie: 'A newer public version is available. After switching, you’ll get public updates.',
    przejdz: 'Switch to Public',
    pozniej: 'Later',
    nowa: 'A new version of OpenKamil is available.',
    aktualizuj: 'Update',
    bezPodpisu:
      'There’s a newer OpenKamil version online, but it isn’t correctly signed, so it won’t be installed. ' +
      'You keep the current version. Try again later.',
    najnowsza: (testowy, wydanie) => `You have the latest OpenKamil.\n${testowy ? 'Test' : 'Public'} channel · ${wydanie}`,
    bladSprawdzania: 'Couldn’t check for updates. Check your internet connection and try again.',
    pytanieTestowa: 'Switch from the test version to the public one?',
    opisTestowa: 'After the update, you’ll get public releases.',
    anuluj: 'Cancel',
    bladPobrania: 'Couldn’t download the new version. Check your internet connection and try again.',
    brakMiejsca: 'There isn’t enough disk space for the new version. Free up about 1 GB and click “Update” again.',
    uszkodzony: 'The downloaded file is damaged. Try again.',
    przenies: 'Drag OpenKamil to the Applications folder, quit it (⌘Q), open it from there and click “Update” again.',
    brakAplikacji: 'The downloaded file doesn’t contain the OpenKamil app. Try again in a moment.',
    czeka: 'The new version is downloaded. It will install when Kamil finishes his work. Installing now interrupts what he’s doing.',
    zainstalujTeraz: 'Install Now',
    poczekaj: 'Wait',
    nieUdalo: 'The update didn’t work. You keep the current version. Try again.',
    cofnietaTytul: 'The previous OpenKamil version is back',
    cofnieta: 'The new version didn’t start on this computer, so the previous one is back. Your data is safe.',
  },
  raport: {
    tytul: 'OpenKamil problem report',
    wstep:
      'This file is only on your computer. Look it over and send it to the person helping you. ' +
      'Addresses, file names, quoted text, long numbers and keys have been removed.',
    pola: {
      czas: 'Saved',
      wersja: 'Version',
      system: 'System',
      pamiec: 'Memory',
      dysk: 'Free disk space',
      stan: 'Status',
      przyczyna: 'Cause',
      bladAktualizacji: 'Update',
    },
    dziennik: 'Latest log entries:',
    pusty: '(the log is empty)',
    pominiete: (n) => `Lines left out because they could contain your content: ${n}.`,
    blad: 'The report couldn’t be saved. Choose another folder.',
  },
  start: {
    nieWstal: 'Kamil didn’t start',
    nieWstalOpis:
      'Trying again usually fixes it. If it keeps happening, restart your computer. ' +
      'If it still doesn’t work, click “Save Report” and send us the file.',
    przyczyny: {
      nowsze_dane: [
        'This version of OpenKamil is too old',
        'A newer version saved your data, and this one can’t open it. Update OpenKamil. Your data is still there and nothing in it was changed.',
      ],
      brak_miejsca: ['Your disk is full', 'Kamil has nowhere to save his work. Free up about 1 GB and click “Try Again”.'],
      brak_zapisu: [
        'Kamil can’t save to his folder',
        'Right-click this folder, open its info and check that your account can write to it. Then click “Try Again”. Nothing in your data was changed. Folder:',
      ],
      uszkodzone_dane: [
        'Kamil can’t open his data',
        'The data file is damaged. Don’t delete the app or its files. Click “Save Report” and send us that file, and we’ll try to recover the data.',
      ],
      zajety_port: [
        'OpenKamil is already running elsewhere on this computer',
        'It’s usually open in another user account. Quit it there and click “Try Again”. If that doesn’t help, restart your computer.',
      ],
      brak_kopii: [
        'The update is waiting: your data couldn’t be backed up',
        'Nothing changes without a backup, so your data is just as it was before the update. Restart your computer and open OpenKamil. If that doesn’t help, click “Save Report” and send us that file.',
      ],
      migracja: [
        'This version couldn’t open your data',
        'I tried several times and stopped. Your data is still there, just as it was before the version changed, but Kamil isn’t working for now. ' +
          'Install the version you used before and it will open your data as usual. You can also look for a newer version with “Update”. ' +
          'Click “Save Report” and send us that file so we can fix this.',
      ],
      migracja_wroc: [
        'This version couldn’t open your data',
        'I tried several times and stopped. Your data is still there, just as it was before the update, but Kamil isn’t working for now. ' +
          'Click “Go Back to Previous Version” and it will open your data as usual. ' +
          'Before that, you can click “Save Report” and send us that file so we can fix this.',
      ],
    },
    bladZapisu: {
      EACCES: 'Your account isn’t allowed to write to this folder.',
      EPERM: 'The system doesn’t allow writing to this folder.',
      EROFS: 'The disk with this folder is read-only.',
      inny: (kod) => `The system refused to save (${kod}).`,
    },
    wroc: 'Go Back to Previous Version',
    zaktualizuj: 'Update',
    brakNowszej: 'There’s no newer version to download yet. Install the one you used last, or try again later.',
    sprobuj: 'Try Again',
    raport: 'Save Report',
    zamknij: 'Close Window',
    autostart: 'Start Kamil when your computer starts?',
    autostartOpis:
      'Kamil works in the background from the moment you turn on your computer: he replies in Slack and runs scheduled tasks, ' +
      'even when the app isn’t open. You can change this anytime in the OpenKamil icon menu in the menu bar.',
    tak: 'Yes, Start Kamil',
    nieTeraz: 'Not Now',
  },
  przekaznik: {
    polacz: 'Connect',
    anuluj: 'Cancel',
    pytanie: (host) => `Connect your AI account to Kamil on ${host}?`,
    opis:
      'Kamil on this server will work with your AI account. Click “Connect” only if this is your team’s server ' +
      'and you started signing in on its page a moment ago.',
    zapamietaj: 'Remember this server',
  },
  drugiKomputer: {
    jezyk: 'en',
    robi: (laptop) => `Kamil is doing a task from: ${laptop}`,
    pyta: (laptop) => `Request from: ${laptop}`,
    zacznij: 'Start',
    zatrzymaj: 'Stop',
    odrzuc: 'Decline',
    pokaz: 'Show request',
    ukryj: 'Hide',
    zatrzymuje: 'Stopping, Kamil is finishing the current step.',
    nieUdaloSie: 'That didn’t work. Try again.',
    twojeSlowa: 'Your words',
    opisKamila: 'Kamil’s description',
  },
  zgodyMaca: {
    jezyk: 'en',
    nazwy: {
      sterowanie: 'Control of this Mac',
      ekran: 'Screen view',
      dysk: 'All files',
      zaproszenia: 'Calendar invitations',
      pliki: 'Files and folders',
      kalendarz: 'Calendar',
      kontakty: 'Contacts',
      mikrofon: 'Microphone',
    },
    licznik: '{nr} of {ile}',
    przeciagnijGora: 'Drag this icon onto the top list',
    przeciagnijBok: 'Drag this icon across to the top list',
    sprawdzPrzelacznik: 'Already on the list? Turn on the switch next to OpenKamil.',
    wlacz: 'Turn on the switch next to OpenKamil',
    wlaczOpis: 'You will find it on the list in Settings.',
    nieMaNaLiscie: 'Your Mac may ask for your password. OpenKamil not on the list? Drag this window there.',
    gotowe: 'Done',
    odNowa: 'If your Mac wants to reopen OpenKamil, agree. We’ll finish the rest.',
    nieMaNaLiscieDysku: 'Not on the list? Drag this window there. If your Mac wants to reopen OpenKamil, agree.',
    gdzie: 'Privacy & Security › {miejsce}',
    miejsca: {
      sterowanie: 'Accessibility',
      dysk: 'Full Disk Access',
      ekran: 'Screen Recording',
      kalendarz: 'Calendars',
      kontakty: 'Contacts',
      mikrofon: 'Microphone',
      zaproszenia: 'Automation',
      pliki: 'Files and Folders',
    },
    zamkniete: 'Settings is closed',
    otworzUstawienia: 'Open Settings',
    zamknij: 'Close',
    zgubione: 'The update made your Mac turn off Kamil’s access',
    zgubioneOpis: 'Kamil lost: {lista}.',
    nowyPodpis: 'After this update, your Mac needs your permission once more',
    nowyPodpisOpis: 'This is about: {lista}. Your Mac treats this version of OpenKamil as a new app and doesn’t accept the permission you gave the previous one. The switch in Settings may still look turned on.',
    krokUstawienia: 'Click “Fix now”: we’ll remove the old entry and open Settings in the right place, and a small window next to it will show what to turn on. Your Mac may ask for your password.',
    krokOkienko: 'Your Mac will ask about the calendar, contacts and microphone in its own window. Allow it there.',
    naStale: 'After that, the permission will stay through future updates.',
    napraw: 'Fix now',
    pozniej: 'Later',
    przeniesTytul: 'First, the Applications folder',
    przenies: 'Drag OpenKamil to the Applications folder, quit it (⌘Q) and open it from there. Otherwise your Mac will forget the permissions.',
    nieDziala: 'Kamil can’t use “{co}”?',
    nieDzialaOpis: 'We’ll remove the old OpenKamil entry from the list in Settings and show you how to add a new one. Until then Kamil won’t have this permission.',
  },
  doProgramow: {
    pytanie: 'Move OpenKamil to Applications?',
    opis: 'Permissions and updates work from there.',
    przenies: 'Move',
    nieTeraz: 'Not Now',
    nieUdalo: 'OpenKamil couldn’t be moved',
    recznie: 'You can keep working. Later, quit it (⌘Q) and drag it to the Applications folder in Finder.',
  },
  wybor: {
    folderZespolu: 'Folder Shared with the Team',
    udostepnijFolder: 'Share This Folder',
    plikBazy: 'SQLite Database File',
    wybierzBaze: 'Choose Database',
    bazaSqlite: 'SQLite Database',
    wszystkiePliki: 'All Files',
    folderObsidian: 'Obsidian Vault Folder',
    wybierzSejf: 'Choose Vault',
    obserwowany: 'File or Folder to Watch',
    obserwuj: 'Watch',
  },
};

// Napisy okna internetowego są w osobnym pliku, bo czytają je też jego strony (pasek, okienka logowania).
const SLOWNIKI = { pl: { ...pl, przegladarka: przegladarka.pl }, en: { ...en, przegladarka: przegladarka.en } };

// Na Windowsie te same napisy z kilkoma podmianami: inne są nazwy, skróty i miejsce ikony. Mac zostaje bez zmian.
const WINDOWS = {
  pl: {
    ikona: {
      wTle: ['Kamil pracuje dalej', 'Zamknięcie okna go nie wyłącza. Ikona jest obok zegara, czasem pod strzałką „^”. Tam też go wyłączysz.'],
    },
    ekran: {
      wskazowka: 'Zaznacz fragment ekranu. Enter: cały ekran, Esc: rezygnacja',
      bladOpis: 'Spróbuj jeszcze raz. Możesz też nacisnąć Windows + Shift + S, zaznaczyć fragment i wkleić go w wiadomość (Ctrl+V).',
    },
    pliki: {
      tytul: 'Pliki na komputerze',
      pytanieDom: 'Udostępnić Kamilowi Twoje pliki na tym komputerze?',
      opisDom:
        'Obejmuje również nowe podfoldery. Kamil może czytać dokumenty w Twoich zleceniach, a ich treść może trafić do modelu AI. ' +
        'Zmiany wymagają zatwierdzenia. Folder AppData i pliki ukryte zostają poza jego zasięgiem. ' +
        'Wyłączenie pozostawi osobno wskazane foldery.',
      zlyFolder: 'Wybierz swój folder albo inny dysk. Całego dysku z Windowsem i folderów systemu Kamil nie dostanie.',
      nieWidzi: 'Kamil nie widzi teraz plików na tym komputerze',
    },
    start: {
      przyczyny: {
        brak_zapisu: [
          'Kamil nie może zapisywać w swoim folderze',
          'Kliknij ten folder prawym przyciskiem, wybierz „Właściwości”, a potem „Zabezpieczenia”, i sprawdź, czy Twoje konto może w nim zapisywać. Potem kliknij „Spróbuj ponownie”. Nic w danych nie zmieniłem. Folder:',
        ],
      },
      autostartOpis:
        'Kamil będzie pracował w tle od zalogowania do Windowsa: odpisze w Slacku i zrobi stałe zadania, nawet gdy nie otworzysz aplikacji. ' +
        'Zmienisz to w każdej chwili w menu ikony OpenKamil obok zegara (prawy przycisk myszy).',
    },
    wybor: { plikCzyFolder: 'Co Kamil ma obserwować?', plik: 'Plik', folder: 'Folder', anuluj: 'Anuluj' },
  },
  en: {
    ikona: {
      wTle: ['Kamil keeps working', 'Closing the window doesn’t stop him. His icon is next to the clock, sometimes under the “^” arrow. You can quit him there too.'],
    },
    ekran: {
      wskazowka: 'Select part of the screen. Enter: whole screen, Esc: cancel',
      bladOpis: 'Try again. You can also press Windows + Shift + S, select an area and paste it into the message (Ctrl+V).',
    },
    pliki: {
      tytul: 'Files on This Computer',
      pytanieDom: 'Share your files on this computer with Kamil?',
      opisDom:
        'This includes new subfolders. Kamil can read documents in your tasks, and their content may go to your AI model. ' +
        'Changes need your approval. The AppData folder and hidden files stay out of his reach. ' +
        'Turning this off keeps the folders you added separately.',
      zlyFolder: 'Choose your own folder or another drive. Kamil doesn’t get the whole Windows drive or system folders.',
      nieWidzi: 'Kamil can’t see any files on this computer',
    },
    start: {
      przyczyny: {
        brak_zapisu: [
          'Kamil can’t save to his folder',
          'Right-click this folder, choose “Properties”, then “Security”, and check that your account can write to it. Then click “Try Again”. Nothing in your data was changed. Folder:',
        ],
      },
      autostartOpis:
        'Kamil works in the background from the moment you sign in to Windows: he replies in Slack and runs scheduled tasks, ' +
        'even when the app isn’t open. You can change this anytime in the OpenKamil icon menu next to the clock (right-click).',
    },
    wybor: { plikCzyFolder: 'What should Kamil watch?', plik: 'File', folder: 'Folder', anuluj: 'Cancel' },
  },
};
const naloz = (baza, zmiany) =>
  Object.fromEntries(
    [...new Set([...Object.keys(baza), ...Object.keys(zmiany)])].map((k) => {
      const z = zmiany[k];
      return [k, z === undefined ? baza[k] : typeof z === 'object' && !Array.isArray(z) ? naloz(baza[k] ?? {}, z) : z];
    }),
  );
const SLOWNIKI_WINDOWS = { pl: naloz(SLOWNIKI.pl, WINDOWS.pl), en: naloz(SLOWNIKI.en, WINDOWS.en) };

const jestJezykiem = (j) => j === 'pl' || j === 'en';

/** Ten sam wybór co w oknie: zapisany, potem język systemu (polski tylko dla polskiego systemu), inaczej angielski. */
function wybierzJezyk(zapisany, systemowe = []) {
  if (jestJezykiem(zapisany)) return zapisany;
  for (const s of systemowe) {
    const k = String(s).toLowerCase().slice(0, 2);
    if (jestJezykiem(k)) return k;
  }
  return 'en';
}

let biezacy = null;
const plikJezyka = (app) => path.join(app.getPath('userData'), 'jezyk.json');
const electronApp = () => {
  try {
    return require('electron').app || null; // poza Electronem (testy) require daje ścieżkę, nie moduł
  } catch {
    return null;
  }
};

function jezyk() {
  if (biezacy) return biezacy;
  const app = electronApp();
  if (!app) return 'pl'; // testy w Node: po polsku, jak okno w testach
  let zapisany = null;
  try {
    zapisany = JSON.parse(fs.readFileSync(plikJezyka(app), 'utf8')).jezyk;
  } catch { /* pierwszy start */ }
  const systemowe = app.getPreferredSystemLanguages?.() || [];
  biezacy = wybierzJezyk(zapisany, systemowe.length ? systemowe : [app.getLocale?.() || '']);
  return biezacy;
}

/** Wybór z okna. Zwraca true, gdy język się zmienił (trzeba przebudować menu). */
function ustawJezyk(j) {
  if (!jestJezykiem(j)) return false;
  const app = electronApp();
  if (app) {
    try {
      fs.writeFileSync(plikJezyka(app), JSON.stringify({ jezyk: j }));
    } catch { /* bez zapisu działa do końca tej sesji */ }
  }
  const zmiana = j !== jezyk();
  biezacy = j;
  return zmiana;
}

/** Napisy w bieżącym języku. */
const t = () => (process.platform === 'win32' && electronApp() ? SLOWNIKI_WINDOWS : SLOWNIKI)[jezyk()];

module.exports = { SLOWNIKI, SLOWNIKI_WINDOWS, wybierzJezyk, jezyk, ustawJezyk, t };
