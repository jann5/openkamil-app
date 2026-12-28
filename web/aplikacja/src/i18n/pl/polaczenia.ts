/* Jeden język dla wszystkich połączeń (poczta, komunikatory, aplikacje): działa, nie działa, co zrobić (app/StanPolaczenia.tsx). */
export const polaczenia = {
  znak: {
    sprawdzam: 'Sprawdzam…',
    /** Prawie gotowe: człowiek ma jeszcze jeden krok. */
    dokoncz: 'Dokończ',
    dziala: 'Działa',
    czesciowo: 'Działa częściowo',
    nie: 'Nie działa',
    /** Podłączone, ale nie sprawdzaliśmy teraz: nie udajemy, że działa. */
    podlaczone: 'Podłączone',
    wylaczone: 'Wyłączone',
  },
  /** Co się dzieje i co zrobić, jednym zdaniem. */
  poczta: {
    dziala: 'Kamil czyta i wysyła maile z tej skrzynki.',
    bezCzytania: {
      zaloguj: 'Poczta nie wpuszcza już Kamila. Zaloguj się jeszcze raz.',
      wlacz: 'Ta poczta ma wyłączony dostęp dla innych programów, więc Kamil jej nie czyta. Włącz go w ustawieniach na stronie poczty albo poproś o to osobę, która prowadzi pocztę w firmie.',
      poczekaj: 'Poczta teraz nie odpowiada. Zwykle mija samo, sprawdź za kilka minut.',
    },
    bezWysylki: {
      zaloguj: 'Kamil czyta maile, ale nie może ich wysyłać. Zaloguj się jeszcze raz.',
      wlacz: 'Kamil czyta maile, ale ta poczta ma wyłączone wysyłanie z innych programów. Włączy je osoba, która prowadzi pocztę w firmie (w Microsoft 365: „Authenticated SMTP”).',
      poczekaj: 'Kamil czyta maile, ale wysyłanie teraz nie działa. Sprawdź za kilka minut.',
    },
    /** Druga droga, gdy wysyłanie z innych programów jest wyłączone: poczta w przeglądarce Kamila. */
    wysylajZPrzegladarki: 'Wysyłaj z przeglądarki Kamila',
    nieznany: 'Nie udało się teraz sprawdzić tej skrzynki.',
  },
  zalogujPonownie: 'Zaloguj ponownie',
  sprawdzPonownie: 'Sprawdź ponownie',
  /** Podłączanie się nie udało: co poprawić w formularzu. */
  formularz: {
    zaloguj: 'Poczta nie przyjęła tego adresu i hasła. Wpisz je jeszcze raz. Jeśli na pewno są dobre, wejdź na stronę swojej poczty i w jej ustawieniach włącz dostęp dla innych programów (bywa podpisany „IMAP”).',
    wlacz: 'Ta poczta ma wyłączony dostęp dla innych programów. Włącz go w ustawieniach na stronie poczty albo poproś o to osobę, która prowadzi pocztę w firmie, i połącz jeszcze raz.',
    zalogujGmail: 'Gmail nie przyjął tego hasła. Zrób nowe według kroków powyżej i wklej je tutaj.',
    poczekaj: 'Poczta teraz nie odpowiada. Spróbuj jeszcze raz za kilka minut.',
    serwery: 'Kamil nie znalazł sam ustawień tej poczty. Sprawdź, czy adres jest dobry. Jeśli tak, wpisz dwa adresy poniżej: poda je osoba, która zakładała Ci pocztę.',
  },
};
