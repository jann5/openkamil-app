/* Telefon jako pilot do Kamila (app/PolaczTelefon.tsx, onboarding/telefon.ts). */
export const telefon = {
  /** Nazwa nowego telefonu, gdy nikt jej nie podał. */
  domyslnaNazwa: 'Telefon',
  nazwaNumer: (n: number) => `Telefon ${n}`,
  bezWyniku: 'Nie mam wyniku tego zlecenia. Wyślij je jeszcze raz.',
  /** Teksty w wątku, gdy zlecenie czeka na komputer (onboarding/telefonStan.ts). */
  offline: 'Twój komputer jest offline. Kamil zrobi to po włączeniu, a wynik pojawi się tutaj.',
  brakSieci: 'Telefon nie ma teraz połączenia z internetem. Wyślę zlecenie, gdy połączenie wróci.',
  laczyZlecenie: 'Łączę z Twoim komputerem. Wyślę zlecenie, gdy tylko się połączę.',
  jeszczeNie: 'kod jeszcze niezeskanowany',
  dzis: 'dziś',
  ostatnio: (dzien: string, godzina: string) => `ostatnio ${dzien} ${godzina}`,
  tytul: 'Połącz telefon',
  podtytul: 'Zlecaj Kamilowi pracę z telefonu, także poza domem.',
  kodQr: 'Kod QR do zeskanowania telefonem',
  kroki: [
    'Otwórz aparat w telefonie i skieruj go na kod.',
    'Stuknij link, który się pokaże. Otworzy się OpenKamil w przeglądarce telefonu.',
    'Gotowe: zlecenie wpisane na telefonie zrobi Kamil na tym komputerze.',
  ],
  kluczUwaga:
    'Kod działa jak klucz do Twojego Kamila. Nie pokazuj go nikomu i nie wysyłaj go dalej. Link możesz też otworzyć na telefonie inaczej:',
  skopiowano: 'skopiowano',
  kopiujLink: 'kopiuj link',
  jakDziala:
    'Telefon łączy się z tym komputerem przez przekaźnik w UE. Wiadomości są zaszyfrowane kluczem z kodu QR, więc przekaźnik nie widzi treści. Konta AI zostają na tym komputerze.',
  kolejny: 'Połącz kolejny telefon',
  pokazKod: 'Pokaż kod QR',
  polaczone: 'Połączone telefony',
  zPrzekaznikiem: 'Kamil jest w sieci: telefon może dawać mu zlecenia.',
  czekaNaTelefon: 'Czekam, aż telefon zeskanuje kod.',
  laczePrzekaznik: 'Łączę z przekaźnikiem…',
  /** Pasek stanu na sparowanym telefonie. */
  pilot: {
    brakSieci: { krotko: 'Brak internetu', dlugo: 'Telefon nie ma internetu. Zlecenia wyślę, gdy połączenie wróci.' },
    /** Komputer jeszcze nigdy nie połączył się z przekaźnikiem (kod 4404). */
    nieznany: {
      krotko: 'Komputer wyłączony',
      dlugo: 'Twój komputer jeszcze nie połączył się z przekaźnikiem. Włącz na nim aplikację OpenKamil, a telefon połączy się sam.',
    },
    laczy: {
      krotko: 'Łączę…',
      dlugo: 'Łączę z Twoim komputerem przez przekaźnik w UE.',
      dluzej: 'Łączenie trwa dłużej niż zwykle. Próbuję dalej sam, nic nie musisz robić.',
    },
    online: { krotko: 'Połączono', dlugo: 'Kamil na Twoim komputerze odbiera zlecenia.' },
    offline: { krotko: 'Komputer wyłączony', dlugo: 'Komputer jest wyłączony albo uśpiony. Zlecenia poczekają, a Kamil zrobi je po włączeniu.' },
    planyPrzed: 'Żeby Kamil działał też przy wyłączonym komputerze, zobacz',
    planyLink: 'plany serwera',
    bezKonta: 'Na komputerze nie ma zalogowanego konta AI. Połącz je w aplikacji OpenKamil na komputerze.',
    odlaczPytanie:
      'Odłączyć ten telefon? Żeby znowu go połączyć, zeskanujesz nowy kod QR. Klucz usuniesz też na komputerze: Połącz telefon › Odłącz.',
    odlaczTen: 'Odłącz ten telefon',
  },
  /** Pytania telefonu do komputera przez przekaźnik (szkice, pliki, „Zatrzymaj”), gdy nie ma odpowiedzi. */
  pytanie: {
    bezOdpowiedzi: 'Komputer nie odpowiedział. Spróbuj jeszcze raz za chwilę.',
    niedostepny: 'Komputer z Kamilem jest teraz niedostępny (uśpiony albo bez internetu). Spróbuj, gdy wróci.',
    lacze: 'Łączę się z komputerem. Spróbuj jeszcze raz za chwilę.',
    wstrzymany: 'Dostęp tego urządzenia jest wstrzymany. Przywrócisz go na komputerze z Kamilem albo na innym zaufanym urządzeniu.',
    brakInternetu: 'Brak internetu na telefonie.',
    staraAplikacja: 'Zaktualizuj aplikację OpenKamil na komputerze, żeby używać tego na telefonie.',
    zaDuze: 'To jest za duże, żeby wysłać z telefonu. Zrób to w aplikacji OpenKamil na komputerze.',
  },
  /** Pliki w obie strony między telefonem a komputerem. */
  plik: {
    nieWyslany: (nazwa: string) => `Pliku ${nazwa} nie wysłałem: komputer z Kamilem jest teraz niedostępny.`,
    niePotwierdzony: (nazwa: string) => `Komputer nie potwierdził pliku ${nazwa}. Dołącz go jeszcze raz.`,
    zmienilSie: 'Plik zmienił się w trakcie pobierania. Pobierz go jeszcze raz.',
    wysylam: (nazwa: string, procent: number) => `Wysyłam ${nazwa} na komputer: ${procent}%`,
    naKomputerze: (rozmiar: string) => `${rozmiar}, na Twoim komputerze`,
    pobieram: (procent: number) => `Pobieram z komputera: ${procent}%`,
    naTelefonie: (rozmiar: string) => `${rozmiar}, na telefonie`,
    otworz: 'Otwórz',
    udostepnij: 'Udostępnij',
  },
  /** „Zatrzymaj” na telefonie dla zlecenia, nad którym Kamil pracuje na komputerze. */
  zatrzymaj: {
    przycisk: 'Zatrzymaj',
    wyslane: 'Zatrzymuję. Kamil zaraz napisze, co zdążył zrobić.',
    zaPozno: 'Kamil jeszcze nie zaczął albo już kończy. Wynik pojawi się tutaj.',
  },
  kolejka: (nr: number) => `W kolejce jako nr ${nr}. Kamil kończy wcześniejsze zlecenie i zacznie zaraz po nim.`,
  /** Ikona Kamila na ekranie początkowym telefonu. */
  ekran: {
    tytul: 'Kamil na ekranie początkowym',
    dodaj: 'Dodaj do ekranu',
    ios: 'W Safari stuknij Udostępnij (kwadrat ze strzałką), potem „Do ekranu początkowego”.',
    przycisk: 'Kamil będzie na ekranie jak zwykła aplikacja, na pełnym ekranie.',
    menu: 'W menu przeglądarki (trzy kropki) wybierz „Dodaj do ekranu głównego” albo „Zainstaluj aplikację”.',
  },
  /** Ikona z ekranu początkowego, która nie zna pary z komputerem. */
  bezPary: {
    tytul: 'Ten telefon nie jest jeszcze połączony z Kamilem',
    /** Komputer odłączył ten telefon (Połącz telefon › Odłącz w aplikacji na komputerze). */
    odlaczony: 'Ten telefon został odłączony na komputerze. Zeskanuj nowy kod QR.',
    zamknij: 'Zamknij',
    usunIkone: 'Usuń tę ikonę z ekranu początkowego (na iPhonie ma osobną pamięć i nie zna kodu z Safari).',
    otworzAplikacje: 'Na komputerze otwórz aplikację OpenKamil i kliknij Połącz telefon.',
    zeskanuj: 'Zeskanuj kod QR aparatem telefonu.',
    doEkranu: 'Gdy Kamil otworzy się w Safari, stuknij Udostępnij, potem „Do ekranu początkowego”.',
  },
  /** Powiadomienia na telefonie: krótka wiadomość od komputera, bez treści zlecenia (telefonPush.ts). */
  powiadomienia: {
    tytul: 'Powiadomienia',
    uspionyKomputer: 'Powiadomienie wyśle komputer z Kamilem, więc gdy śpi albo jest wyłączony, nic nie przyjdzie.',
    uwagaIos: 'Na iPhonie powiadomienia działają tylko z ikony Kamila na ekranie początkowym (iOS 16.4 lub nowszy), nie z karty w Safari.',
    dodajIOtworz: 'Dodaj Kamila do ekranu początkowego i otwórz go stamtąd.',
    mozeszIos: 'Włączone będą krótkie wiadomości: „Kamil skończył” albo „Kamil czeka na Twoją zgodę”.',
    mozesz: 'Dostaniesz krótką wiadomość: „Kamil skończył” albo „Kamil czeka na Twoją zgodę”. Szczegóły zobaczysz po otwarciu.',
    nieobslugiwaneIos: 'Ten iPhone nie obsługuje powiadomień ze stron. Potrzebny jest iOS 16.4 lub nowszy.',
    nieobslugiwane: 'Ta przeglądarka nie obsługuje powiadomień ze stron. Spróbuj w Chrome albo Firefoksie.',
    zablokowane: 'Powiadomienia są zablokowane w ustawieniach telefonu dla tej strony. Odblokuj je tam, a potem wróć i włącz.',
    wlaczone: 'Powiadomienia są włączone. Dostaniesz krótką wiadomość, gdy Kamil skończy albo będzie czekał na zgodę.',
    wlacz: 'Włącz powiadomienia',
    wlaczam: 'Włączam…',
    wylacz: 'Wyłącz powiadomienia',
    wylaczam: 'Wyłączam…',
    /** Gdy powiadomienie przyjdzie bez własnego tekstu. */
    domyslne: 'Kamil ma dla Ciebie wiadomość',
    bladBrakObslugi: 'Ta przeglądarka nie obsługuje powiadomień ze stron.',
    bladBezZgody: 'Bez zgody w telefonie powiadomienia nie przyjdą. Jeśli zablokowano je wcześniej, odblokuj je w ustawieniach telefonu.',
    bladBezPamieci: 'Strona nie ma jeszcze pamięci na telefonie. Odśwież ją i spróbuj jeszcze raz.',
    bladBezKlucza: 'Komputer nie podał klucza do powiadomień. Zaktualizuj aplikację OpenKamil na komputerze.',
  },
};
