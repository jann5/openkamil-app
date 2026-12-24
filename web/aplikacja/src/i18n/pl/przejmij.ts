/* Kafelek „Przejmij przeglądarkę”, gdy Kamil prosi o pomoc na stronie (app/Przejmij.tsx, app/przejecieLogika.ts). */
export const przejmij = {
  /** Napis pod tytułem kafelka, gdy prośba już się skończyła. */
  stany: {
    czeka: 'Wymaga uwagi',
    zrobione: 'Gotowe. Kamil dokańcza zlecenie.',
    anulowane: 'Anulowano. Kamil napisze, czego mu brakuje.',
    wygaslo: 'Prośba wygasła (minęło 10 minut). Gdy trzeba, Kamil poprosi jeszcze raz.',
    nie_ma: 'Tej prośby już nie ma. Jeśli to już zrobione, napisz „dokończ”.',
  } as Record<string, string>,
  /** Wiadomość człowieka w wątku po „Gotowe”. */
  poGotowe: 'Gotowe, zrobione w przeglądarce Kamila.',
  czeka: 'Wymaga uwagi · ważne 10 minut',
  jak: '„Przejmij przeglądarkę” pokaże tę stronę na żywo. Hasło wpisujesz Ty, Kamil go nie zobaczy. Potem kliknij „Gotowe”.',
  /** Prośba o możliwość (poczta, foldery, Notion…): bez przeglądarki. */
  jakMozliwosc: 'Gdy to włączysz, kliknij „Gotowe”: Kamil sprawdzi, czy już może, i dokończy zlecenie.',
  przejmij: 'Przejmij przeglądarkę',
  przegladarka: 'Przeglądarka Kamila',
  zamknijPodglad: 'Zamknij podgląd',
  strona: 'Strona w przeglądarce Kamila',
  /** Kamil na serwerze: okno z obrazem jego karty (app/PrzejmijZdalnie.tsx). */
  zdalnie: {
    jak: 'Klikaj i pisz jak na zwykłej stronie. Kamil w tym czasie nie patrzy i nie zapisuje hasła.',
    lacze: 'Łączę z przeglądarką Kamila…',
    wpisz: 'Wpisz tekst i kliknij „Wyślij”',
    tekst: 'Tekst do wpisania na stronie',
    wyslij: 'Wyślij',
    /** Rozwijana lista ze strony (app/ListaStrony.tsx). */
    lista: {
      wybierz: 'Wybierz z listy',
      szukaj: 'Szukaj na liście',
      zamknij: 'Zamknij listę',
      pusta: '(puste)',
      brak: 'Nie ma takiej pozycji.',
      wczytuje: 'Strona wczytuje listę…',
      dalej: 'Pokaż dalsze pozycje',
      odPoczatku: 'Wróć na początek listy',
    },
    wyjscie: 'Wyjść z tej strony? Niezapisane zmiany mogą przepaść.',
    tylkoTam: 'Ten Kamil działa na komputerze i tam pokazuje swoją przeglądarkę. Otwórz na nim aplikację OpenKamil i dokończ to w jej oknie.',
    cisza: 'Kamil na razie nie odpowiada. Próbuję dalej. Gdy to potrwa, wróć do wiadomości z prośbą i kliknij „Przejmij przeglądarkę” jeszcze raz.',
    /** Osoba z zespołu z jednorazowym linkiem ze Slacka (onboarding/PomocKamilowi.tsx). */
    pomoc: {
      tytulStrony: 'Przeglądarka Kamila',
      wroc: 'Wróć do przeglądarki',
      schowane: { tytul: 'Przeglądarka Kamila czeka', wstep: 'Kamil dalej prosi o pomoc na stronie. Wróć do niej i kliknij „Gotowe”, gdy skończysz.' },
      zrobione: { tytul: 'Gotowe, dziękuję', wstep: 'Możesz zamknąć tę kartę. Kamil dokończy zadanie i odpisze w Slacku.' },
      anulowane: { tytul: 'Anulowano', wstep: 'Możesz zamknąć tę kartę. Jeśli zadanie jest dalej potrzebne, napisz do Kamila w Slacku.' },
      koniec: { tytul: 'To okno jest już zamknięte', wstep: 'Wróć do Slacka. Jeśli Kamil dalej czeka, kliknij tam „Przejmij przeglądarkę”, a dostaniesz nowy link.' },
    },
    bezParyTytul: 'Otwórz to tam, gdzie masz Kamila',
    bezPary: 'Kamil prosi o pomoc na stronie, ale ta przeglądarka nie jest z nim połączona. Otwórz ten sam link na urządzeniu, na którym rozmawiasz z Kamilem, albo najpierw połącz to urządzenie: w Kamilu wybierz „Połącz telefon” i zeskanuj kod.',
  },
  /** Kafelek „Połącz…”: do zadania brakuje usługi. */
  polacz: {
    jak: 'Gdy to podłączysz, Kamil sam dokończy zadanie.',
    otwarte: 'Zaloguj się na stronie, która się otworzyła. Potem Kamil sam dokończy zadanie.',
    poczte: 'Połącz pocztę',
    baze: 'Połącz bazę',
    bezNazwy: 'Połącz',
    usluge: (nazwa: string) => `Połącz ${nazwa}`,
    /** Wiadomość w wątku, gdy Kamil sam wraca do zadania. */
    wznowienie: 'Gotowe, dokończ zadanie.',
  },
};
