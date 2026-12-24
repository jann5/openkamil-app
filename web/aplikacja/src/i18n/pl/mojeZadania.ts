/** „Zapisz jako gotowe zadanie” w menu własnej wiadomości i własne zadania na ekranie głównym (app/ZapisaneZadania.tsx). */
export const mojeZadania = {
  tytul: 'Zapisz jako gotowe zadanie',
  opis: 'Następnym razem wystarczy jedno kliknięcie na ekranie głównym.',
  nazwa: 'Nazwa',
  tresc: 'Co Kamil ma zrobić',
  trescOpis: 'Usuń to, co było tylko na dziś, na przykład datę albo nazwisko. Dopiszesz je przy wysyłaniu.',
  kto: 'Kto ma z tego korzystać',
  nieZapisano: 'Nie udało się zapisać. Spróbuj jeszcze raz.',
  nazwaKamila: 'Pod tą nazwą Kamil ma już swoją umiejętność. Wpisz inną nazwę.',
  zajeta: (nazwa: string) => `Masz już „${nazwa}”. Zastąpić? Poprzednią wersję przywrócisz w Wiedzy.`,
  zastap: 'Zastąp',
  naglowek: 'Twoje gotowe zadania',
  wszystkie: (ile: number) => `Wszystkie (${ile})`,
  zmien: 'Zmień albo usuń',
  /** Początek wiadomości, który nie nadaje się na nazwę zadania. */
  powitanie: /^((hej|cześć|czesc|dzień dobry|dzien dobry|witaj)(?!\p{L}))?[\s,!]*(kamil(u|ie)?(?!\p{L}))?[\s,!.:]*((proszę|prosze|poproszę|poprosze)(?!\p{L}))?[\s,:]*/iu,
};
