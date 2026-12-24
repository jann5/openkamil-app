/* Błędy serwera Kamila i połączenia z nim (onboarding/bledyApi.ts, onboarding/apiAi.ts). */
export const bledy = {
  /** Domyślny tekst, gdy nie wiemy nic lepszego. */
  inaczej: 'Nie udało się. Spróbuj jeszcze raz, a jeśli to nie pomoże, zamknij i otwórz aplikację OpenKamil.',
  niezrozumiane: 'Kamil nie mógł tego odczytać. Sprawdź, co wpisujesz, i spróbuj jeszcze raz.',
  bezDostepu: 'To okno nie ma dostępu do Kamila. Otwórz aplikację OpenKamil i spróbuj tam.',
  nieUmie: 'Twoja wersja Kamila jeszcze tego nie umie. Zaktualizuj aplikację OpenKamil.',
  zaDlugo: 'Kamil nie odpowiedział na czas. Spróbuj jeszcze raz.',
  konflikt: 'Coś zmieniło się w międzyczasie. Odśwież okno i spróbuj jeszcze raz.',
  zaDuzo: 'To za dużo naraz. Wyślij mniejszy plik albo podziel go na części.',
  zaCzesto: 'Za dużo prób naraz. Odczekaj chwilę i spróbuj jeszcze raz.',
  poStronieKamila: 'Kamil ma problem po swojej stronie. Spróbuj jeszcze raz za chwilę.',
  kod: (kod: number) => `Nie udało się. Spróbuj jeszcze raz, a jeśli to nie pomoże, zamknij i otwórz aplikację OpenKamil (kod ${kod}).`,
  nieWidze: 'Nie widzę Kamila na tym komputerze.',
  uruchomSerwer: 'Nie mogę połączyć się z serwerem Kamila. Uruchom go poleceniem: uv run openkamil serwer',
  serwerMilczy: 'Kamil nie odpowiada. Poczekaj chwilę, a jeśli to nie pomoże, zamknij i otwórz aplikację OpenKamil.',
  urwane: 'Połączenie z Kamilem urwało się w trakcie. Spróbuj jeszcze raz.',
  nieKamil: 'Pod tym adresem odpowiada coś innego niż Kamil. Uruchom ponownie aplikację OpenKamil.',
};
