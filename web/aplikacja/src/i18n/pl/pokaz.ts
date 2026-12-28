/* „Pokaż Kamilowi” (app/PokazKamilowi.tsx): człowiek raz robi zadanie w przeglądarce Kamila, a Kamil się go uczy. */
export const pokaz = {
  nazwa: 'Pokaż Kamilowi',
  opis: 'Zrób zadanie raz w jego przeglądarce',
  wstep: 'Zrób zadanie raz, jak zwykle. Kamil patrzy, zapisuje kroki i potem robi to za Ciebie.',
  zapisuje: 'Zapisuje strony, nazwy klikniętych przycisków i wybory z list. Nie zapisuje tego, co wpisujesz, ani haseł, kodów i danych karty.',
  prawdziwe: 'To prawdziwa strona: co na niej wyślesz albo usuniesz, stanie się naprawdę.',
  adres: 'Od jakiej strony zaczynasz?',
  adresWzor: 'np. moja-firma.pl/panel',
  zacznij: 'Zacznij pokaz',
  otwieram: 'Otwieram stronę…',
  patrzy: 'Kamil patrzy',
  kroki: (n: number) => `Zapisane kroki: ${n}`,
  jak: 'Klikaj i pisz jak na zwykłej stronie. Na koniec kliknij „Zakończ pokaz”.',
  zakoncz: 'Zakończ pokaz',
  innaStrona: 'Przejdź na inną stronę',
  przejdz: 'Przejdź',
  porzucic: 'Przerwać pokaz? Kamil niczego się z niego nie nauczy.',
  pusty: 'Kamil nie zobaczył żadnego kroku, więc niczego nie zapisano ani nie wysłano.',
  jeszczeRaz: 'Pokaż jeszcze raz',
  /** Wiadomość człowieka w nowej rozmowie po pokazie. */
  wiadomosc: 'Naucz się zadania z mojego pokazu w przeglądarce.',
};
