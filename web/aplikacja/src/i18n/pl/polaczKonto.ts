/* Łączenie konta AI (onboarding/PolaczKonto.tsx, KrokiLogowania.tsx, okno zgody w parts.tsx). */
export const polaczKonto = {
  bedzieMogl: 'Kamil będzie mógł:',
  zezwol: 'Zezwól',
  niedostepne: 'Tego konta nie da się teraz połączyć na tym komputerze. Spróbuj jeszcze raz za chwilę, wybierz drugie konto albo zajrzyj do Ustawienia › Konta AI.',
  poprzednieTrwa: 'Poprzednie logowanie jeszcze trwa. Anuluj je i zacznij od nowa.',
  zaDlugo: 'Logowanie trwało za długo i wygasło. Zacznij od początku.',
  przerwane: 'Logowanie nie zostało dokończone. Spróbuj jeszcze raz.',
  nieDokonczone: 'Konto jeszcze się nie połączyło. Strona logowania zamknięta?',
  serwerMilczy: 'Kamil nie odpowiada. Zamknij aplikację OpenKamil, otwórz ją ponownie i spróbuj jeszcze raz.',
  sprawdzam: 'Łączę się z Kamilem',
  tylkoZespol:
    'Łączenie konta AI na tym podglądzie jest na razie tylko dla zespołu OpenKamil. Otwórz raz w tej przeglądarce link zespołu od nas i wróć tutaj.',
  jestKonto: (konto: string) =>
    `Na tym komputerze jest już zalogowane konto ${konto}. Kamil może pracować na tym koncie, bez nowego logowania. Nie kopiuje ani nie czyta Twoich haseł.`,
  /** Copilot: jedno zdanie o uczeniu AI na danych i odnośnik, gdzie to wyłączyć (nazwa pola jak na stronie GitHuba). */
  uczenieCopilot: { przed: 'W planie osobistym GitHub może uczyć AI na tym, co Kamil tam wysyła; wyłączysz to w', link: 'ustawieniach Copilota', po: 'przy pozycji' },
  /** Grok: jedno zdanie o uczeniu AI na danych. Bez odnośnika: miejsca, w którym to się wyłącza na stronie, nie potwierdziliśmy. */
  uczenieGrok: 'W planie osobistym Grok może uczyć się na tym, co Kamil tam wysyła; zależy to od ustawień Twojego konta Grok.',
  zalogujeszSie: (ai: string) =>
    `Zalogujesz się swoim kontem ${ai} w przeglądarce. Kamil nie zobaczy hasła, a jego praca liczy się w limicie Twojego planu.`,
  pobieram: (ai: string) => `Pobieram program ${ai}, to chwila (tylko za pierwszym razem)`,
  przygotowuje: 'Przygotowuję logowanie',
  anulujPoprzednie: 'Anuluj poprzednie',
  aplikacjaOtworzyla: (ai: string) =>
    `Aplikacja OpenKamil otworzyła stronę logowania ${ai} w Twojej przeglądarce. Zaloguj się, jeśli trzeba, i kliknij „Zezwól”. Kamil sam zauważy, że się udało.`,
  biletWygasl: 'Aplikacja OpenKamil nie otworzyła się na czas, a ten odnośnik jest ważny tylko chwilę. Spróbuj jeszcze raz.',
  otwieramAplikacje:
    'Otwieram aplikację OpenKamil na Twoim komputerze. Jeśli przeglądarka zapyta, czy ją otworzyć, kliknij „Otwórz”, a w aplikacji „Połącz”.',
  nieMaszAplikacji: 'Nie masz aplikacji? Pobierz ją dla',
  maca: 'Maca',
  albo: 'albo',
  zainstalujIKliknij: ', zainstaluj i kliknij „Otwórz aplikację OpenKamil”.',
  nieDziala: 'Nie działa?',
  bezAplikacjiOpis: (ai: string) =>
    `Możesz zalogować się bez aplikacji. Wtedy skopiujesz jedną rzecz ze strony logowania ${ai} i wkleisz ją tutaj.`,
  bezAplikacji: 'Zaloguj się bez aplikacji',
  otworzylemKod: (ai: string) => `Otworzyłem stronę logowania ${ai} w nowej karcie. Nie widać jej?`,
  kliknijTutaj: 'Kliknij tutaj',
  wpiszKod: 'Wpisz na niej ten jednorazowy kod, już jest w schowku:',
  otworzylem: (ai: string) =>
    `Otworzyłem stronę logowania ${ai} w przeglądarce. Zaloguj się, jeśli trzeba, i kliknij „Zezwól”. Kamil sam zauważy, że się udało.`,
  otworzPonownie: 'Otwórz stronę logowania jeszcze raz',
  kodZamiast: (ai: string) => `Strona ${ai} pokazała kod zamiast potwierdzenia? Wklej go tutaj.`,
  wylogowuje: 'Wylogowuję…',
  wyloguj: (ai: string) => `Wyloguj ${ai}`,
  /** Logowanie w trzech krokach, gdy przeglądarka jest gdzie indziej niż Kamil (KrokiLogowania.tsx). */
  kroki: {
    obrazekKod: 'Strona logowania pokazuje kod z przyciskiem Kopiuj',
    obrazekAdres: 'Pasek adresu u góry przeglądarki, który trzeba skopiować',
    nieMoznaPolaczyc: 'Nie można połączyć się z witryną',
    toNormalne: 'To normalne. Skopiuj adres z paska u góry.',
    bezSchowka: 'Przeglądarka nie dała dostępu do schowka. Wklej kod w pole poniżej.',
    schowekBezAdresu: 'W schowku nie ma adresu z tej karty logowania. Skopiuj go jeszcze raz.',
    schowekBezKodu: 'W schowku nie ma kodu z tej karty logowania. Kliknij „Kopiuj” na stronie logowania.',
    zalogujW: (ai: string) => `Zaloguj się w ${ai}`,
    otworzylaSie: 'Strona logowania otworzyła się w nowej karcie (poprzednie karty zamknęliśmy). Nie widać jej?',
    otworzTutaj: 'Otwórz ją tutaj',
    skopiujKod: 'Skopiuj kod',
    kodWSchowku: 'Kod jest już w schowku. Gdyby zniknął, użyj przycisku „Kopiuj”.',
    wklejNaStronie: (ai: string) => `Wklej go na stronie ${ai}`,
    wklejKodOpis: 'Wklej kod na otwartej stronie (Ctrl+V albo ⌘V) i zatwierdź. Kamil sam zauważy, że się udało.',
    skopiujAdres: 'Skopiuj adres strony',
    skopiujAdresOpis:
      'Po zatwierdzeniu dostępu zobaczysz stronę z komunikatem, że nie da się jej otworzyć. To normalne, tak ma być. Kliknij pasek adresu u góry przeglądarki i skopiuj cały adres. Użyj adresu z karty otwartej teraz, nie ze starszej.',
    skopiujKodOpis:
      'Po zatwierdzeniu dostępu strona pokaże kod. Kliknij „Kopiuj” obok niego albo zaznacz go i skopiuj. Użyj kodu z karty otwartej teraz, nie ze starszej.',
    wrocDoKarty: 'Wróć do tej karty',
    samWezmieAdres:
      'Kamil sam weźmie adres ze schowka i połączy konto. Przeglądarka może raz zapytać o dostęp do schowka: zezwól. Kamil wysyła tylko adres z tej karty logowania, nic innego.',
    samWezmieKod:
      'Kamil sam weźmie kod ze schowka i połączy konto. Przeglądarka może raz zapytać o dostęp do schowka: zezwól. Kamil wysyła tylko kod z tej karty logowania, nic innego.',
    wklejAdresZeSchowka: 'Wklej adres ze schowka',
    wklejKodZeSchowka: 'Wklej kod ze schowka',
    alboRecznie: 'Albo wklej ręcznie:',
    skopiowanyAdres: 'Skopiowany adres strony',
    kodZeStrony: 'Kod ze strony logowania',
    wklejAdresPole: 'Wklej adres (Ctrl+V albo ⌘V)',
    wklejKodPole: 'Wklej kod (Ctrl+V albo ⌘V)',
    poWklejeniu: 'Po wklejeniu Kamil połączy konto sam.',
    kodWylaczony: 'Strona pisze, że logowanie kodem jest wyłączone?',
    kodWylaczonyOpis:
      'Ta metoda wymaga włączenia logowania kodem w ustawieniach ChatGPT: na koncie osobistym w ustawieniach bezpieczeństwa, na koncie firmowym (Team, Enterprise) administrator robi to w ustawieniach przestrzeni roboczej. Prościej:',
    zAdresem: 'zaloguj się z adresem strony',
    nicWlaczac: ', nic nie trzeba włączać.',
    woliszKod: 'Wolisz kod jednorazowy?',
    zalogujKodem: 'Zaloguj się kodem',
    trzebaWlaczyc: '(trzeba go najpierw włączyć w ustawieniach ChatGPT).',
  },
};
