/** Prosty ekran /start/ na stronie: pobierz albo otwórz aplikację. */
export const start = {
  tytulStrony: 'OpenKamil: pobierz albo otwórz aplikację',
  tytul: 'Kamil w aplikacji na Twoim Macu',
  wstep: 'Pobierz aplikację OpenKamil albo otwórz ją, jeśli już ją masz.',
  telefon: 'Aplikacja działa na Macu. Otwórz tę stronę na komputerze, żeby ją pobrać.',
  pobierz: 'Pobierz aplikację',
  wymagania: 'Mac z Apple Silicon (M1 i nowsze), macOS 13 lub nowszy.',
  przyciskPobierz: 'Pobierz na Maca',
  pierwszeOtwarcie: 'Pierwsze otwarcie',
  bezPodpisu: 'Wersja testowa nie ma jeszcze podpisu Apple, więc za pierwszym razem trzeba ją odblokować:',
  kroki: [
    'Otwórz pobrany plik i przeciągnij OpenKamil do folderu Programy.',
    'Otwórz OpenKamil z folderu Programy. Mac pokaże ostrzeżenie, że nie może sprawdzić aplikacji. Zamknij je, nie przenoś aplikacji do Kosza.',
    'Otwórz Ustawienia systemowe › Prywatność i ochrona, przewiń w dół i kliknij „Otwórz mimo to” przy OpenKamil.',
    'Mac zapyta o hasło administratora tego komputera. Jeśli go nie znasz, poproś o pomoc osobę od IT w firmie.',
  ],
  otworz: 'Otwórz aplikację',
  masz: 'Masz już aplikację? Otwórz OpenKamil z Launchpada lub folderu Programy albo tym przyciskiem.',
  przyciskOtworz: 'Otwórz OpenKamil',
  pytanie: 'Jeśli przeglądarka zapyta, czy otworzyć OpenKamil, kliknij „Otwórz”.',
  windows: 'Wersja na Windows będzie później.',
  serwer: 'Wolisz Kamila na serwerze w UE?',
  serwerLink: 'Serwer w UE wkrótce: zapisz się',
  /** Karta po zalogowaniu do aplikacji podłączanej na serwerze (onboarding/PoLogowaniu.tsx). */
  poLogowaniu: {
    trwa: { tytul: 'Łączę…', wstep: 'Oddaję zgodę Kamilowi na Twoim serwerze. Nie zamykaj jeszcze tej karty.' },
    polaczono: (nazwa: string) => `Połączono: ${nazwa}`,
    wroc: 'Możesz zamknąć tę kartę i wrócić do Kamila.',
    nieUdalo: 'Nie udało się połączyć',
    sprobuj: 'Zamknij tę kartę i kliknij łączenie jeszcze raz.',
    innaPrzegladarka: { tytul: 'Ta przeglądarka nie jest połączona z Kamilem', wstep: 'Zacznij łączenie w tej przeglądarce, w której masz panel Kamila, i w niej się zaloguj.' },
  },
};

/** Pasek strony nad /start/ i konfiguracją w przeglądarce. */
export const pasekStrony = {
  aria: 'Strona OpenKamil',
  logo: 'OpenKamil, strona główna',
  pobierz: 'Pobierz',
  github: 'Kod OpenKamil na GitHubie',
};
