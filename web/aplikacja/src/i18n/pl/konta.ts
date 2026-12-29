/* Konta AI w aplikacji: nazwy, stan logowania i limity subskrypcji (app/kontaAi.ts). */
export const konta = {
  glowne: 'Główne',
  polaczone: 'Połączone',
  niezalogowano: 'Nie zalogowano',
  subskrypcja: 'Plan',
  polaczPonownie: 'Połącz ponownie',
  /** Okna limitu podawane przez dostawcę. */
  okna: { '5h': '5 godzin', tydzien: 'tydzień', miesiac: 'miesiąc' } as Record<string, string>,
  /** Kiedy limit się odnowi: „dziś o 17:40”, „jutro o 9:05”, „w poniedziałek o 8:00”, dalej data. */
  odnowi: {
    wkrotce: 'wkrótce',
    dni: ['w niedzielę', 'w poniedziałek', 'we wtorek', 'w środę', 'w czwartek', 'w piątek', 'w sobotę'],
    dzis: (godzina: string) => `dziś o ${godzina}`,
    jutro: (godzina: string) => `jutro o ${godzina}`,
    wDzien: (dzien: string, godzina: string) => `${dzien} o ${godzina}`,
    data: (dzien: number, miesiac: string, godzina: string) => `${dzien}.${miesiac} o ${godzina}`,
  },
  limitTygodnia: (procent: number) => `limit tygodnia ${procent}%`,
  geminiBezLimitu: 'Gemini nie podaje limitu',
  bezLimitu: 'limit nieznany',
  sprawdzamLimit: 'sprawdzam limit…',
  /** Własny serwer: model na innym komputerze w sieci właściciela (onboarding/ModelWSieci.tsx). */
  wSieci: {
    tytul: 'Mam własny model (Ollama albo LM Studio)',
    opis: 'Kamil może pracować na modelu z innego komputera w Twojej sieci. Bez konta i bez limitu, ale zwykle słabiej i wolniej niż na Claude i ChatGPT.',
    pole: 'Adres tego komputera',
    przyklad: '192.168.1.20:11434',
    odlacz: 'Odłącz',
    odlaczNazwe: (program: string) => `Odłącz ${program}`,
  },
  /** Model na komputerze człowieka (Ollama, LM Studio): bez konta, logowania i limitu. */
  lokalny: {
    nazwa: 'Model na komputerze',
    opis: 'Bez konta i bez limitu. Zwykle słabszy i wolniejszy niż Claude i ChatGPT, dobry na zapas.',
    uzyj: (program: string) => `Użyj modelu z programu ${program}`,
    pracuje: (program: string) => `Kamil pracuje teraz na modelu z programu ${program}.`,
    dodano: (program: string) => `Dodano: ${program}. Jako konto zapasowe ustawisz go w Ustawieniach › Komunikatory.`,
    podpowiedz: 'Masz Ollamę albo LM Studio? Włącz ten program, a pokaże się tutaj.',
    dziala: 'działa na komputerze',
    wylaczony: 'program jest wyłączony, włącz go na komputerze',
    bezPlanu: 'bez planu',
    bezLimitu: 'bez limitu',
    odlaczyc: (nazwa: string) => `Odłączyć „${nazwa}”? Model zostaje na komputerze, Kamil przestaje na nim pracować.`,
    uzycie: (program: string) => `${program} działa na Twoim komputerze i nie ma limitu. Tempo pracy zależy od komputera.`,
  },
};
